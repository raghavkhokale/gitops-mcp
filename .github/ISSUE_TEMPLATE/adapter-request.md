---
name: New backend adapter
about: Request (or propose) support for a new git host, CD system, identity provider, or knowledge backend
title: "[adapter] "
labels: enhancement, adapter
---

## Adapter category

- [ ] Git host (alongside GitHub / GitLab / Bitbucket)
- [ ] CD system (alongside ArgoCD / Flux / none)
- [ ] Identity (alongside Teleport / none)
- [ ] Tickets (alongside Jira / GitHub Issues / none)
- [ ] Docs (alongside Confluence / Markdown / none)
- [ ] Artifacts (alongside S3 / GCS / none)

## Provider

<!-- Which one? Codeberg, Gitea, Spinnaker, AzureDevOps, Notion, Linear, etc. -->

## Auth model

<!-- How does the user authenticate? OAuth + a CLI tool? PAT in an
env var? Service account? Anonymous? -->

## Read shape

<!-- Sketch the responses to the ABC's read methods. For a git host:
URL conventions for clone + web links, how `search` would work, how
`list_prs` returns. For CD: how to query "what's deployed for tenant
X env Y". For tickets: ticket-ID format. -->

## Write shape (if any)

<!-- Anything that mutates external state (e.g. `create_pr`,
`create_ticket`). Note: cluster mutations are forbidden, period. -->

## Existing CLI / library?

<!-- Is there a maintained CLI (`gh`, `glab`, `tsh`, …) the adapter
can shell out to? A maintained Python library? Or would the adapter
need to hit REST directly? -->
