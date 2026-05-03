#!/usr/bin/env python3
"""Generate operation skills from gitops-mcp tool definitions in server.py.

Reads @mcp.tool() decorated functions from server.py, extracts docstrings,
and emits one SKILL.md per non-upgrade, non-jira, non-docs tool under
``--out`` (default ``build/skills``). The gitops-plugins repo consumes
this output during release packaging.

Idempotent — re-running overwrites generated files. Override mechanism:
if ``.claude/skills/_overrides/<skill-name>.override.md`` exists at the
repo root, its body is appended to the generated SKILL.md instead of
the default 3-step procedure.

Usage:
    python scripts/gen-operation-skills.py [--out PATH] [--dry-run]
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

# --- Configuration ---

REPO_ROOT = Path(__file__).resolve().parent.parent
SERVER_PY = REPO_ROOT / "gitops_mcp" / "server.py"
DEFAULT_SKILLS_OUT = REPO_ROOT / "build" / "skills"
OVERRIDES_DIR = REPO_ROOT / ".claude" / "skills" / "_overrides"

# Tools to skip (handled by Polaris's Atlassian/Glean MCPs or out of scope)
SKIP_PREFIXES = ("jira_", "docs_", "upgrade_")

# Honor the same feature gate the server uses — categories listed in
# GITOPS_DISABLED_CATEGORIES are skipped at generation time too, so they don't
# appear as skills in the plugin.
import os as _os

_DISABLED_CATEGORIES = {
    c.strip()
    for c in _os.getenv("GITOPS_DISABLED_CATEGORIES", "").split(",")
    if c.strip()
}
SKIP_PREFIXES = SKIP_PREFIXES + tuple(f"{cat}_" for cat in _DISABLED_CATEGORIES)

# Also skip non-operational helpers
SKIP_EXACT = {"org_query"}

DEFAULT_PROCEDURE = """\
## What To Do

1. Call `mcp__gitops__{tool_name}({params})`.
2. Show the structured result to the user in a readable format.
3. Suggest next steps if applicable (e.g., related tools to call, follow-up actions).
"""

SKILL_TEMPLATE = """\
---
name: gitops:{skill_name}
description: {description}
when_to_use: |
  Use this skill to invoke the `{tool_name}` operation directly.
  Trigger when the user asks specifically about {topic} or when a workflow skill
  delegates this specific operation.
---

# /gitops:{skill_name}

{description}

**MCP tool:** `mcp__gitops__{tool_name}`

{procedure}
"""


def snake_to_kebab(name: str) -> str:
    return name.replace("_", "-")


def extract_tools(server_path: Path) -> list[dict]:
    """Parse server.py and extract @mcp.tool() decorated functions."""
    source = server_path.read_text()
    tree = ast.parse(source)
    tools = []

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue

        # Check if decorated with @mcp.tool() OR @register_if_enabled("<category>")
        # (the latter is the gated registration helper that wraps mcp.tool() at
        # runtime when the category is enabled). Either form indicates an MCP tool.
        # If gated by a disabled category, skip — the tool won't exist at runtime
        # so a skill referencing it would dead-end.
        has_mcp_tool = False
        gated_category = None
        for decorator in node.decorator_list:
            # @mcp.tool() — direct registration
            if (
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and decorator.func.attr == "tool"
            ):
                has_mcp_tool = True
                break
            # @register_if_enabled("<category>") — gated registration
            if (
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Name)
                and decorator.func.id == "register_if_enabled"
                and decorator.args
                and isinstance(decorator.args[0], ast.Constant)
            ):
                has_mcp_tool = True
                gated_category = decorator.args[0].value
                break

        if not has_mcp_tool:
            continue
        if gated_category and gated_category in _DISABLED_CATEGORIES:
            continue

        name = node.name
        if name in SKIP_EXACT:
            continue
        if any(name.startswith(prefix) for prefix in SKIP_PREFIXES):
            continue

        # Extract docstring
        docstring = ast.get_docstring(node) or f"Run the {name} operation."

        # Extract parameter names (excluding self)
        params = []
        for arg in node.args.args:
            if arg.arg != "self":
                params.append(arg.arg)

        tools.append({"name": name, "docstring": docstring, "params": params})

    return tools


def first_sentence(text: str) -> str:
    """Extract the first sentence from a docstring for the description field."""
    # Take first line that isn't empty
    for line in text.strip().splitlines():
        line = line.strip()
        if line:
            # Trim at sentence boundary
            match = re.match(r"([^.!?]+[.!?])", line)
            if match:
                return match.group(1).strip()
            return line[:120]
    return text[:120]


def generate_skill(tool: dict, out_dir: Path, dry_run: bool = False) -> Path:
    """Generate a SKILL.md for the given tool. Returns the output path."""
    tool_name = tool["name"]
    skill_name = snake_to_kebab(tool_name)
    docstring = tool["docstring"]
    params = tool["params"]

    description = first_sentence(docstring)
    topic = skill_name.replace("-", " ")
    params_str = ", ".join(params)

    override_path = OVERRIDES_DIR / f"{skill_name}.override.md"
    if override_path.exists():
        procedure = override_path.read_text().strip()
    else:
        procedure = DEFAULT_PROCEDURE.format(tool_name=tool_name, params=params_str)

    content = SKILL_TEMPLATE.format(
        skill_name=skill_name,
        tool_name=tool_name,
        description=description,
        topic=topic,
        procedure=procedure,
    )

    skill_dir = out_dir / skill_name
    skill_path = skill_dir / "SKILL.md"

    if dry_run:
        print(f"  [dry-run] Would write: {skill_path}")
        return skill_path

    skill_dir.mkdir(parents=True, exist_ok=True)
    skill_path.write_text(content)
    return skill_path


def _parse_args(argv: list[str]) -> tuple[Path, bool]:
    import argparse

    parser = argparse.ArgumentParser(description="Regenerate operation skills.")
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_SKILLS_OUT,
        help=f"Output directory (default: {DEFAULT_SKILLS_OUT.relative_to(REPO_ROOT)})",
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    return args.out, args.dry_run


def main(argv: list[str] | None = None) -> None:
    out_dir, dry_run = _parse_args(argv if argv is not None else sys.argv[1:])

    if not SERVER_PY.exists():
        print(f"ERROR: {SERVER_PY} not found", file=sys.stderr)
        sys.exit(1)

    out_dir.mkdir(parents=True, exist_ok=True)
    OVERRIDES_DIR.mkdir(parents=True, exist_ok=True)

    tools = extract_tools(SERVER_PY)
    print(f"Found {len(tools)} operation tools to generate skills for:")

    generated = []
    for tool in sorted(tools, key=lambda t: t["name"]):
        path = generate_skill(tool, out_dir, dry_run=dry_run)
        skill_name = snake_to_kebab(tool["name"])
        try:
            rel = path.relative_to(REPO_ROOT)
        except ValueError:
            rel = path
        print(f"  {'[dry-run] ' if dry_run else ''}gitops:{skill_name} -> {rel}")
        generated.append(skill_name)

    print(f"\n{'[dry-run] ' if dry_run else ''}Generated {len(generated)} operation skills.")
    if generated:
        print("Skills: " + ", ".join(generated))


if __name__ == "__main__":
    main()
