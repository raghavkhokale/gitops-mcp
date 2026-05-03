""" Enable/Disable ping product debug logging. """

from re import escape, sub, DOTALL
from click import echo, secho, style
from gitops_mcp.utils.environment import Environment
from gitops_mcp.utils.common import get_config, delete_prop

class ProductLogging:
    """ Product logging class """
    def __init__(self, enable: bool, customer_dir: str, environment: str, product: str, ticket: str=None):
        self.enable: bool = enable
        self.product: str = product
        self.environment: Environment = Environment(customer_dir, environment, new_branch=ticket)

    def _get_git_message(self)-> str:
        """ Get update reason message. """
        message = 'Enable' if self.enable else 'Disable'
        return f'{message} {self.product} debug logging for {self.environment.environment_type}'

    def _delete_csr_key(self)-> str:
        """ Delete *_LOG_LEVEL key from env_vars in CSR repo """
        # Delete *_LOG_LEVEL key from env_vars
        prop = f"{get_config('ProductTypes', key=self.product).upper()}_LOG_LEVEL"
        for region in self.environment.aws_regions:
            for node in ['admin', 'engine']:
                delete_prop(filepath=self.environment.csr_path.joinpath(f'k8s-configs/{region}/{self.product}/{node}/env_vars'), prop=prop)

    def _modify_pf_logging(self)-> None:
        """ Enable or Disable PF logging """
        filepath = self.environment.pr_path.joinpath('profiles/pingfederate/instance/server/default/conf/log4j2.xml.subst')
        log4j_xml = filepath.read_text(encoding='utf-8')

        # Replace the level attribute value for the general loggers
        level = 'DEBUG' if self.enable else 'INFO'
        logger_names = ('org.sourceid', 'org.sourceid.saml20.util.SystemUtil', 'com.pingidentity', 'com.pingidentity.common.util.ErrorHandler')
        logger_names_pattern = '|'.join(escape(name) for name in logger_names)
        pattern_general = rf'(<Logger\s+name="(?:{logger_names_pattern})".*?level=")([^"]+)(".*?>)'
        log4j_xml = sub(pattern_general, rf"\1{level}\3", log4j_xml, flags=DOTALL)

        # Replace the level attribute value for the PingFederateInit logger
        jetty_level = 'INFO' if self.enable else 'ERROR'
        pattern_jetty = r'(<Logger\s+name="com\.pingidentity\.appserver\.jetty\.PingFederateInit".*?level=")([^"]+)(".*?>)'
        log4j_xml = sub(pattern_jetty, rf'\1{jetty_level}\3', log4j_xml, flags=DOTALL)

        # Save the updated file
        filepath.write_text(log4j_xml, encoding='utf-8')

    def _modify_pa_logging(self)-> None:
        """ Enable or Disable PA logging """
        filepath = self.environment.pr_path.joinpath('profiles/pingaccess/instance/conf/log4j2.xml.subst')
        log4j_xml = filepath.read_text(encoding='utf-8')

        # Replace the level attribute value the logger
        level = 'DEBUG' if self.enable else 'INFO'
        pattern = r'(<AsyncLogger\s+name="com\.pingidentity".*?level=")([^"]+)(".*?>)'
        log4j_xml = sub(pattern, rf'\1{level}\3', log4j_xml, flags=DOTALL)

        # Save the updated file
        filepath.write_text(log4j_xml, encoding='utf-8')

    def update_logging(self)-> None:
        """ Enable or Disable PF or PA logging """
        echo(f"\n{style('Enable' if self.enable else 'Disable', fg='green')} {self.product} logging for {style(self.environment, fg='green')} environment...\n")

        # Delete PF_LOG_LEVEL or PA_LOG_LEVEL property from env_vars in CSR repo
        self._delete_csr_key()

        # Enable or Disable PF or PA logging
        if self.product == 'pingfederate':
            self._modify_pf_logging()
        elif self.product == 'pingaccess':
            self._modify_pa_logging()

        # Create MR
        csr_mr = self.environment.create_merge_request(self.environment.csr_path, message='Log level change from CSR to PR')
        pr_mr = self.environment.create_merge_request(self.environment.pr_path, message=self._get_git_message())
        secho('\nMerge requests:', fg='green')
        echo(f'{pr_mr}\n{csr_mr}')
