"""gitops-mcp — CLI + MCP Server."""
from setuptools import setup, find_packages

setup(
    name="gitops-mcp",
    version="0.1.24",
    description="gitops-mcp — CLI + MCP server for approval-gated GitOps workflows.",
    packages=find_packages(),
    include_package_data=True,
    package_data={
        "gitops_mcp": [
            "config/*.yaml",
            "config/templates/init/*",
            "config/templates/init/.*",
            "config/templates/claude/*",
            "data/*.json",
            "data/*.md",
            "templates/*",
            "scripts/*",
        ],
    },
    install_requires=[
        "click==8.2.1",
        "rich",
        "questionary",
        "mcp",
        "pydantic>=2",
        "gitpython",
        "boto3==1.38.43",
        "botocore==1.38.46",
        "aws-requests-auth==0.4.3",
        "kubernetes",
        "ruamel.yaml==0.18.14",
        "pyyaml",
        "requests==2.32.4",
        "cryptography==45.0.4",
        "jinja2==3.1.6",
        "tabulate==0.9.0",
        "iterfzf==1.8.0.62.0",
        "python-dotenv",
        "packaging==23.2",
        "pandas",
    ],
    extras_require={
        # Developer dependencies — install with `pip install -e ".[dev]"`.
        # End users (pipx install) do NOT need these.
        "dev": [
            "pytest",
            "ruff",
            "black",
            "isort",
        ],
    },
    entry_points={
        "console_scripts": [
            "gitops-mcp=gitops_mcp.main:cli",
            "gitops-mcp-ops=gitops_mcp.cli:ops",
            "gitops-mcp-server=gitops_mcp.server:main",
        ],
    },
    python_requires=">=3.11",
)
