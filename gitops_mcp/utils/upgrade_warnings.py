# gitops-mcp Utilities Module
from . import colors as color


class UpgradeWarnings:
    """Upgrade Warnings"""

    def __init__(self):
        self.warnings = {}

    def add_warning(self, key: str, warning: dict):
        self.warnings[key] = warning

    def get_warnings(self) -> dict:
        return self.warnings

    def print_warnings(self):
        """Print upgrade warnings if any"""
        if self.warnings:
            print(f"\n⚠️ {color.yellow}Upgrade Warnings{color.reset}⚠️\n")
            print("👉Please review the following warnings:")
            print("#######################################\n")
            for key, value in self.get_warnings().items():
                print(f"{color.red}{key}{color.reset}:")
                for sub_key, sub_value in value.items():
                    print(f"  {color.yellow}{sub_key}{color.reset}: {sub_value}")
            print("#######################################\n")
        else:
            print("\nNo upgrade warnings found")


# Shared instance of the class at the module level
# This allows us to access the same instance across different modules
UPGRADE_WARNINGS = UpgradeWarnings()
