# Security policy

## Reporting a vulnerability

If you find a security issue in `gitops-mcp` — credentials being
logged, an adapter executing untrusted input as a shell command, an
auth-token leak, etc. — **please do not open a public GitHub issue
for it.**

Open a **private security advisory** on this repository
(GitHub → Security → Advisories → "Report a vulnerability") with:

- A description of the issue.
- Steps to reproduce (or a proof-of-concept where it's safe to share).
- The version (`pip show gitops-mcp | grep Version`) and OS.
- Any suggested fix, if you've worked one out.

Acknowledgment within 5 business days; initial assessment within
14 days. Where a fix is needed, disclosure timing is coordinated
with the reporter.

## Supported versions

`gitops-mcp` is pre-1.0 and ships from `main`. The latest tagged
release is the supported version; older tags do not receive backports.

## Threat model — non-goals

A few things are out of scope by design:

- **Live cluster mutations.** The tool refuses them permanently. If
  you find a way to make the tool issue a mutating kubectl/helm/
  argocd command, that's a security bug — please report it.
- **Secret values in audit logs.** Sealed-secret payloads pass
  through the tool as opaque blobs; the audit logger redacts known
  sensitive keys. If you find an unredacted-secret leak in the
  audit log, please report it.
- **Bypassing Workflow B's per-turn approval gate.** Same — if you
  find a tool path that mutates external state (commit, push, PR
  create, ticket comment) without an explicit user approval in the
  current turn, that's a bug.

## What's NOT a vulnerability

- Adapters that need a real auth token (`GH_TOKEN`, `GITLAB_TOKEN`,
  `JIRA_TOKEN`, …) failing without one. That's expected.
- The tool refusing to run mutating cluster commands. That's the
  permanent design.
- Output that contains URLs / paths the user configured in
  `gitops.yaml`. Configuration is local — the tool doesn't try to
  hide the user's own config from the user.
