"""Pydantic schema for the gitops-mcp user-facing config.

This is the single source of truth for every org-specific value the tool
needs at runtime. All adapters and tools resolve their settings through
``load_config()`` (see ``loader.py``) — no module-level constants for org
data live elsewhere.

Schema deliberately groups fields by backend so a fresh fork can configure
only the backends they actually use (the rest accept ``"none"`` providers
and short-circuit).
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

GitProvider = Literal["github", "gitlab", "bitbucket"]
CDProvider = Literal["argocd", "flux", "none"]
IdentityProvider = Literal["teleport", "none"]
TicketProvider = Literal["jira", "github_issues", "none"]
DocsProvider = Literal["confluence", "markdown", "none"]
ArtifactProvider = Literal["s3", "gcs", "none"]


class _Strict(BaseModel):
    """Common base — forbid unknown keys so typos surface at load time."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class OrgConfig(_Strict):
    name: str = "MyOrg"
    product_prefix: str = Field(
        default="platform",
        description="Used in branch slugs, log namespaces, and the rendered Claude skill prefix.",
    )


class ConfigRepoSpec(_Strict):
    org_or_group: str = ""
    name_pattern: str = "{tenant}-config"
    fallbacks: list[str] = Field(default_factory=list)


class ProfileRepoSpec(_Strict):
    enabled: bool = False
    host: str | None = None
    name_pattern: str | None = None


class GitHostConfig(_Strict):
    provider: GitProvider = "github"
    base_url: str = "https://github.com"
    config_repo: ConfigRepoSpec = Field(default_factory=ConfigRepoSpec)
    profile_repo: ProfileRepoSpec = Field(default_factory=ProfileRepoSpec)
    branch_map: dict[str, str] = Field(
        default_factory=lambda: {
            "dev": "dev",
            "test": "test",
            "stage": "stage",
            "prod": "main",
        }
    )
    protected_branches: list[str] = Field(
        default_factory=lambda: ["dev", "test", "stage", "main", "master"]
    )

    @field_validator("base_url")
    @classmethod
    def _no_trailing_slash(cls, v: str) -> str:
        return v.rstrip("/")


class CDConfig(_Strict):
    provider: CDProvider = "none"
    api_url: str | None = None


class IdentityConfig(_Strict):
    provider: IdentityProvider = "none"
    proxy_host: str | None = None
    auth_method: str | None = None  # "sso" | "local" | etc.


class TicketInstance(_Strict):
    name: str
    base_url: str
    projects: list[str] = Field(default_factory=list)


class TicketsConfig(_Strict):
    provider: TicketProvider = "none"
    instances: list[TicketInstance] = Field(default_factory=list)


class DocsConfig(_Strict):
    provider: DocsProvider = "none"
    base_url: str | None = None
    space_keys: list[str] = Field(default_factory=list)
    local_root: str | None = None


class KnowledgeConfig(_Strict):
    tickets: TicketsConfig = Field(default_factory=TicketsConfig)
    docs: DocsConfig = Field(default_factory=DocsConfig)


class ArtifactBuckets(_Strict):
    primary: str | None = None
    binary: str | None = None


class ArtifactsConfig(_Strict):
    provider: ArtifactProvider = "none"
    buckets: ArtifactBuckets = Field(default_factory=ArtifactBuckets)


class ClusterAccessConfig(_Strict):
    workspace_root: str = "~/gitops/tenants"
    disabled_categories: list[str] = Field(default_factory=lambda: ["cluster"])


class LoggingConfig(_Strict):
    product_loggers: list[str] = Field(default_factory=list)


class FixturesConfig(_Strict):
    gotchas_file: str | None = None


class Config(_Strict):
    """Top-level user-facing config.

    Every adapter and tool consumes this via ``load_config()``. Defaults
    yield a minimal config a fresh fork can start from without writing
    any YAML — though most useful workflows require pointing at a git
    host and at least one knowledge backend.
    """

    org: OrgConfig = Field(default_factory=OrgConfig)
    git_host: GitHostConfig = Field(default_factory=GitHostConfig)
    cd_system: CDConfig = Field(default_factory=CDConfig)
    identity: IdentityConfig = Field(default_factory=IdentityConfig)
    knowledge: KnowledgeConfig = Field(default_factory=KnowledgeConfig)
    artifacts: ArtifactsConfig = Field(default_factory=ArtifactsConfig)
    cluster_access: ClusterAccessConfig = Field(default_factory=ClusterAccessConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    fixtures: FixturesConfig = Field(default_factory=FixturesConfig)
