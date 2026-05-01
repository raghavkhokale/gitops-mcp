"""Invoke the GitHub Copilot CLI with the generated prompt.

Streams stdout/stderr line-by-line so the user sees progress (shell
commands, tool calls, intermediate messages) as Copilot works, and
saves the full output to disk for later review.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from rich.console import Console
from rich.live import Live
from rich.text import Text


def _format_timing(elapsed_int: int) -> str:
    """Format elapsed seconds as a compact timing string (e.g. '42s' or '1m 05s')."""
    if elapsed_int < 60:
        return f"{elapsed_int:>4d}s"
    return f"{elapsed_int // 60:>2d}m {elapsed_int % 60:>2d}s"


class _Progress:
    """Live-rendered status line (handles cursor movement across terminals).

    The renderable is queried by ``Live`` at ``refresh_per_second`` so the
    elapsed time keeps moving even when the underlying step doesn't change.
    """

    def __init__(self, start: float):
        """Initialize progress tracker with the given start timestamp."""
        self._start = start
        self._step = 0
        self._desc = ""
        self._lock = threading.Lock()

    def update(self, step: int, desc: str) -> None:
        """Update the current step number and description."""
        with self._lock:
            self._step = step
            self._desc = desc

    def __rich__(self) -> Text:
        """Return a Rich Text renderable showing elapsed time and current step."""
        with self._lock:
            if self._step == 0:
                return Text("")
            elapsed = int(time.time() - self._start)
            timing = _format_timing(elapsed)
            return Text(f"  [{timing}] Step {self._step}: {self._desc}", style="dim")

log = logging.getLogger(__name__)

_DEFAULT_WORKSPACE = Path.home() / "pingcloud"


@dataclass
class CopilotResult:
    """Output of a Copilot CLI run."""
    returncode: int
    report_text: str
    session_path: Path | None
    execution_log_path: Path | None
    report_path: Path | None
    output_log_path: Path | None
    duration_sec: float
    # Token stats parsed from Copilot CLI output
    tokens_in: str = ""
    tokens_out: str = ""
    tokens_cached: str = ""
    requests: str = ""


def run_copilot(
    *,
    prompt: str,
    run_dir: Path,
    model: str | None = None,
    timeout_sec: int = 3600,
    add_dirs: list[Path] | None = None,
    report_filename: str = "report.md",
    execution_log_filename: str = "execution-log.md",
    session_filename: str = "copilot-session.md",
    output_log_filename: str = "copilot-output.log",
    prompt_filename: str = "copilot-prompt.md",
) -> CopilotResult:
    """Run the ``copilot`` CLI and stream its output in real time.

    The ``*_filename`` args let callers produce multiple artifact sets
    (e.g. a ``report.md`` pass and an ``instructions.md`` pass) in the
    same run directory without clobbering each other.
    """
    if shutil.which("copilot") is None:
        raise RuntimeError(
            "GitHub Copilot CLI not found on PATH. Install it from "
            "https://github.com/github/copilot-cli and run `copilot login`."
        )

    run_dir.mkdir(parents=True, exist_ok=True)

    session_path = run_dir / session_filename
    report_path = run_dir / report_filename
    execution_log_path = run_dir / execution_log_filename
    output_log_path = run_dir / output_log_filename
    prompt_path = run_dir / prompt_filename
    prompt_path.write_text(prompt)

    # Stream output instead of suppressing with --silent so the user can see
    # tool calls, intermediate messages, and other progress from Copilot.
    cmd = [
        "copilot",
        "--prompt", prompt,
        "--allow-all-tools",
        "--no-ask-user",
        "--output-format", "text",
        "--share", str(session_path),
    ]

    if model:
        cmd.extend(["--model", model])

    seen_dirs: set[Path] = set()
    for d in (add_dirs or [_DEFAULT_WORKSPACE, run_dir.parent]):
        d = d.resolve()
        if d in seen_dirs:
            continue
        seen_dirs.add(d)
        cmd.extend(["--add-dir", str(d)])

    log.info("Invoking Copilot CLI: %s", " ".join(cmd[:3]) + f" ... ({len(cmd)} args)")

    env = {**os.environ, "COPILOT_ALLOW_ALL": "1"}
    start = time.time()
    collected_output: list[str] = []

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,  # merge stderr into stdout so nothing is lost
        text=True,
        bufsize=1,  # line-buffered
        env=env,
    )

    # Live-updating single status line (handled by rich.Live, which
    # auto-detects terminal capability and falls back gracefully).
    progress = _Progress(start)
    live_console = Console()

    try:
        with Live(progress, console=live_console, refresh_per_second=2,
                  transient=True) as _live:
            with open(output_log_path, "w", encoding="utf-8") as logf:
                assert proc.stdout is not None
                deadline = start + timeout_sec
                tool_count = 0
                for line in proc.stdout:
                    logf.write(line)
                    logf.flush()
                    collected_output.append(line)

                    # Detect tool-call lines (Copilot prefixes them with ● or similar)
                    stripped = line.strip()
                    if stripped.startswith("●") or stripped.startswith("⏺"):
                        tool_count += 1
                        desc = stripped.lstrip("●⏺ ").split("(")[0].strip()[:60]
                        progress.update(tool_count, desc)

                    if time.time() > deadline:
                        proc.kill()
                        raise subprocess.TimeoutExpired(cmd, timeout_sec)

        returncode = proc.wait(timeout=max(1, deadline - time.time()))
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        duration = time.time() - start
        log.error("Copilot CLI timed out after %.0fs", duration)
        raise

    duration = time.time() - start
    full_output = "".join(collected_output)

    if returncode != 0:
        log.warning("Copilot CLI exited with code %d", returncode)

    # Copilot prints the final report to stdout. If the prompt asked Copilot
    # to save it explicitly (we do), ``report_path`` will already exist.
    # Otherwise save the streamed output as the report.
    if not report_path.exists() and full_output.strip():
        report_path.write_text(full_output)

    # Parse token/request stats from the Copilot CLI output.
    # Format: "Tokens    ↑ 1.1m • ↓ 21.5k • 940.4k (cached)"
    #         "Requests  3 Premium (7m 53s)"
    tokens_in = tokens_out = tokens_cached = requests_info = ""
    for line in collected_output:
        stripped = line.strip()
        if stripped.startswith("Tokens"):
            parts = stripped.split("•")
            for p in parts:
                p = p.strip()
                if "↑" in p:
                    tokens_in = p.split("↑")[-1].strip()
                elif "↓" in p:
                    tokens_out = p.split("↓")[-1].strip()
                elif "cached" in p.lower():
                    tokens_cached = p.replace("(cached)", "").strip()
        elif stripped.startswith("Requests"):
            requests_info = stripped.replace("Requests", "").strip()

    return CopilotResult(
        returncode=returncode,
        report_text=full_output.strip(),
        session_path=session_path if session_path.exists() else None,
        execution_log_path=execution_log_path if execution_log_path.exists() else None,
        report_path=report_path if report_path.exists() else None,
        output_log_path=output_log_path if output_log_path.exists() else None,
        duration_sec=duration,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        tokens_cached=tokens_cached,
        requests=requests_info,
    )
