# MCP tool rename map (refactor/oss → public)

Source of truth for the tool-name cascade into the plugin marketplace. Frozen as the boundary between Phase 3 (rename) and Phase 7 (plugin regeneration).

**Total tools**: 32 (counted via `grep -rE "@mcp\.tool\(\)" p1as/`).

| Old name | New name | Reason |
|---|---|---|
| `p1as_query` | `org_query` | drops product-prefix; LLM-backed org search tool, not P1AS-specific |
| `p1as_references` | `references` | drops product-prefix; reference data lookup |
| `customer_info` | `tenant_info` | concept rename |
| `customer_list` | `tenant_list` | concept rename |
| `customer_envs` | `tenant_envs` | concept rename |
| `customer_gotchas` | `tenant_gotchas` | concept rename |
| `csr_read` | `config_read` | "CSR" (cluster-state-repo) is P1AS jargon; generalize to "config repo" |
| `csr_list` | `config_list` | concept rename |
| `csr_render` | `config_render` | concept rename |
| `csr_render_resource` | `config_render_resource` | concept rename |
| `upgrade_analyze` | `upgrade_analyze` | unchanged — upgrade analysis is a generic concept |
| `ssm_get_parameter` | `ssm_get_parameter` | unchanged — AWS SSM is a public service name |
| `ssm_get_by_path` | `ssm_get_by_path` | unchanged |
| `ssm_eks_parameters` | `ssm_eks_parameters` | unchanged — AWS EKS is a public service name |
| `repo_clone` | `repo_clone` | unchanged |
| `repo_diff` | `repo_diff` | unchanged |
| `repo_search` | `repo_search` | unchanged |
| `repo_changelog` | `repo_changelog` | unchanged |
| `artifact_download` | `artifact_download` | unchanged |
| `artifact_list` | `artifact_list` | unchanged |
| `artifact_upload` | `artifact_upload` | unchanged |
| `artifact_upload_confirm` | `artifact_upload_confirm` | unchanged |
| `secret_list` | `secret_list` | unchanged |
| `secret_cert_host` | `secret_cert_host` | unchanged |
| `secret_custom` | `secret_custom` | unchanged |
| `secret_cert_host_confirm` | `secret_cert_host_confirm` | unchanged |
| `secret_custom_confirm` | `secret_custom_confirm` | unchanged |
| `patch_list` | `patch_list` | unchanged |
| `patch_kust` | `patch_kust` | unchanged |
| `patch_kust_confirm` | `patch_kust_confirm` | unchanged |
| `patch_custom` | `patch_custom` | unchanged |
| `patch_custom_confirm` | `patch_custom_confirm` | unchanged |

## Cascade impact

Every renamed tool flows through:

1. **`p1as/server.py`** — `@mcp.tool()` decorator + function definition
2. **`p1as/tools/*.py`** — implementation file (function may live here, called from server.py)
3. **`p1as/cli.py`** — CLI subcommand wiring (Click groups)
4. **Skill regeneration** (`scripts/gen-operation-skills.py`) — auto-generates `.claude/skills/<tool-name>/SKILL.md` from each tool's docstring
5. **Plugin marketplace** (`gitops-plugins`) — skills referenced as `mcp__gitops__<tool_name>` (after `.mcp.json` server name is renamed from `"server"` to `"gitops"`)

## Compatibility shim

For one minor release after rename, keep deprecation aliases in `gitops_mcp/_compat.py` that re-register old tool names with `DeprecationWarning`. Specifically:

- `customer_*` → wrap `tenant_*` and emit `DeprecationWarning("customer_* tools renamed to tenant_*; will be removed in vNEXT")`
- `csr_*` → wrap `config_*` similarly
- `p1as_query`, `p1as_references` → can drop without shim (rare external use)

External users (if any) get one release cycle to migrate.

## Server prefix

Plugin `.mcp.json` registers the MCP server under the name `"server"` today, producing tool names `mcp__server__<tool>`. Rename to `"gitops"` so plugin skills become `mcp__gitops__<tool>`. This is a cascade-required change — done in Phase 7.
