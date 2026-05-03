from pathlib import Path
from re import compile as re_compile
from shlex import quote
from random import randint
from collections import defaultdict
from json import loads, JSONDecodeError
from iterfzf import iterfzf
from click import echo, secho, style, Abort
from gitops_mcp.utils.common import run_cmd, run_management_server_command, PORT_FWD_CMD, INTERACTIVE_CMD

class PortForward:
    """ Class to handle port forwarding to the management server. """
    def __init__(self, service: str=None, local_port: int=8443, namespace: str="default", debug: bool=False):
        self.service = service
        self.local_port = local_port
        self.namespace = namespace
        self.debug = debug

    ### Port-forward to Kube (teleport) cluster ###
    def port_forward_to_kube_cluster(self, cluster_name: str) -> None:
        """ Port forward from laptop → Kube (teleport) cluster → Kubernetes service. """
        try:
            # Step 1: Run kubectl cmd in kube cluster to get all ingresses
            echo(f"\n🔍 Fetching services from ingresses in namespace {style(self.namespace, fg='cyan')} for Kube cluster {style(cluster_name, fg='green')} ...\n")
            kubectl_cmd = f"kubectl get ingress --namespace {self.namespace} --output json"
            ingresses = run_cmd(kubectl_cmd, debug=self.debug)

            # Get service info from available ingresses
            service = self._select_service(ingresses)

            # Step 2: Map hosts to localhost
            self._add_entry_to_etc_hosts(service['name'], service['host'])

            # Step 3: Set up local redirection (macOS only)
            self._add_pfctl_rule()

            # Step 4: Port-forward inside the cluster from service to pod
            port_forward_str = f"{self.local_port} ➜ {service['port']}"
            echo(f"\n🚀 Port-forwarding (Kubernetes): svc/{service['name']} {style(port_forward_str, fg='cyan')} ...")
            kubectl_cmd = f"kubectl port-forward -n {self.namespace} svc/{service['name']} {self.local_port}:{service['port']}"
            run_cmd(command=kubectl_cmd, shell=True, debug=self.debug)

        except KeyboardInterrupt:
            echo(style("\n⏹️ Port forwarding interrupted by user (Ctrl+C). Cleaning up...", fg='yellow'))
        finally:
            self._cleanup()


    ### Port-forward to AWS management server ###
    def port_forward_to_management_server(self, profile_name: str, management_server_id: str) -> None:
        """Start port forwarding from laptop → management server → Kubernetes service."""

        try:
            # Step 1: Run kubectl cmd in management server to fetch all ingresses
            echo(f"\n🔍 Fetching services from ingresses in namespace {style(self.namespace, fg='cyan')} for profile {style(profile_name, fg='green')} ...\n")
            kubectl_cmd = f"kubectl get ingress --namespace {self.namespace} --output json"
            ingresses = run_management_server_command(profile_name, management_server_id, kubectl_cmd, debug=self.debug)

            # Get service info from available ingresses
            service = self._select_service(ingresses)

            # Step 2: Map hosts to localhost
            self._add_entry_to_etc_hosts(service['name'], service['host'])

            # Step 3: Set up local redirection (MacOS only - 443 -> local_port)
            self._add_pfctl_rule()

            # Step 4: Forward traffic from laptop to management server
            remote_port = randint(49152, 65535)
            echo(f"\n🔁 Forwarding from laptop to management server: {style(f'localhost:{self.local_port} ➜ {remote_port}', fg='cyan')} ...")
            cmd = PORT_FWD_CMD.format(profile_name=profile_name, instance_id=management_server_id, local_port=self.local_port, remote_port=remote_port)
            run_cmd(command=f"{cmd} &", shell=True, debug=self.debug)

            # Step 5: Port-forward inside the cluster from service to pod
            port_forward_str = f"{remote_port} ➜ {service['port']}"
            echo(f"\n🚀 Port-forwarding inside management server (Kubernetes): svc/{service['name']} {style(port_forward_str, fg='cyan')} ...")
            kubectl_cmd = f"source ~/.bashrc && kubectl port-forward -n {self.namespace} svc/{service['name']} {remote_port}:{service['port']}"
            cmd = INTERACTIVE_CMD.format(profile_name=profile_name, instance_id=management_server_id, command=kubectl_cmd)
            run_cmd(command=cmd, shell=True, debug=self.debug)

        except KeyboardInterrupt:
            echo(style("\n⏹️ Port forwarding interrupted by user (Ctrl+C). Cleaning up...", fg='yellow'))
        finally:
            self._cleanup()

    def _select_service(self, ingresses: str) -> dict[str, dict]:
        """ Select a service from the provided ingresses JSON."""

        # Parse the ingress JSON
        try:
            ingresses = loads(ingresses)
        except JSONDecodeError as err:
            secho(f"❌ Error: Failed to parse ingress JSON in namespace '{self.namespace}'!", fg='red')
            raise Abort() from err

        # Pick a service: either passed in or prompted
        sorted_result = self._format_services(ingresses, self.namespace)
        selected_service = sorted_result.get(self.service) or iterfzf(sorted_result.keys(), prompt="🎯 Select the service to port-forward: ")

        echo(f"\n✅ Selected service: {style(selected_service, fg='green')}, Port: {sorted_result[selected_service]['port']}")
        return {"name": selected_service, **sorted_result[selected_service]}

    def _format_services(self, ingresses: dict, namespace: str) -> dict[str, dict]:
        """ Format service information for display and further processing. """

        items = ingresses.get("items", [])
        if not items:
            secho(f"⚠️ No ingress resources found in namespace '{namespace}'", fg='yellow')
            raise Abort()

        # Extract services and host mappings from ingresses
        result = defaultdict(lambda: {"port": None, "host": set()})
        for item in items:
            rules = item.get("spec", {}).get("rules", [])
            for rule in rules:
                host = rule.get("host")
                paths = rule.get("http", {}).get("paths", [])
                for path in paths:
                    backend = path.get("backend", {}).get("service", {})
                    name = backend.get("name")
                    port_info = backend.get("port", {})
                    port = port_info.get("number") or port_info.get("name")

                    if name and host and port:
                        result[name]["port"] = port
                        result[name]["host"].add(host)

        if not result:
            secho("⚠️ No valid service entries found in ingress definitions.", fg='yellow')
            raise Abort()

        # Sort services alphabetically and hosts per service
        return {
            svc_name: {"port": svc_info["port"], "host": sorted(svc_info["host"])}
            for svc_name, svc_info in sorted(result.items())
        }

    def _add_entry_to_etc_hosts(self, service: str, hosts: list):
        """Update /etc/hosts file with the given action and hosts."""

        urls = ['https://' + host for host in hosts]
        echo(f"\n📌 Mapping 127.0.0.1 to hosts for service {style(service, fg='green')} in /etc/hosts:\n  " + "\n  ".join(urls))
        self._update_etc_hosts(action="add", hosts=hosts)

    def _add_pfctl_rule(self, src_port: int=443):
        """Add a pfctl rule to forward traffic from src_port 443 to self.local_port (default: 8443)."""

        port_redirect_str = f"{src_port} ➜ {self.local_port}"
        echo(f"\n🛡️ Adding pfctl rule to redirect traffic from port {style(port_redirect_str, fg='cyan')} ...")
        self._update_pfctl_rule(action='add', src_port=src_port, dst_port=self.local_port)

    def _cleanup(self):
        """Cleanup method to revert any changes made during port forwarding."""

        echo("\n🧹 Reverting pfctl rule ...")
        self._update_pfctl_rule(action='remove')

        echo("🧽 Removing /etc/hosts entry ...")
        self._update_etc_hosts(action="remove")

        echo("🔥 Cleaning up residual port forwarding processes...")
        run_cmd(command="ps aux | grep AWS-StartPortForwardingSession | grep -v grep | awk '{print $2}' | xargs kill -9", shell=True, debug=self.debug)

        echo(style("\n✅ Cleanup complete.\n", fg='green'))

    def _update_etc_hosts(self, action: str, hosts: list[str]=None) -> None:
        """ Add or remove a localhost hostname entry from /etc/hosts """

        # Add the entry at the top of /etc/hosts
        if action == 'add':
            if not hosts:
                secho("❌ Error: Please provide a list of hostnames to add to /etc/hosts", fg='red')
                raise Abort()

            entry = f"127.0.0.1 {' '.join(hosts)}"
            sed_expr = f"1i\\\n{entry}"
            cmd = f"sudo sed -i.bak -e {quote(sed_expr)} /etc/hosts"
            run_cmd(command=cmd, shell=True, debug=self.debug)

        # Delete the entry at the top from /etc/hosts (only if it's
        # the localhost-mapped entry this method previously added).
        elif action == 'remove':
            lines = Path("/etc/hosts").read_text(encoding='utf-8').splitlines()
            if lines and lines[0].lstrip().startswith("127.0.0.1"):
                run_cmd(command="sudo sed -i.bak '1d' /etc/hosts", shell=True, debug=self.debug)

    def _update_pfctl_rule(self, action: str, src_port: int=443, dst_port: int=8443, anchor: str="gitops-mcp") -> None:
        """ Add a pfctl rule to redirect traffic from port src to dst port on localhost. """

        if action == 'add':
            cmd = f'echo "rdr pass on lo0 inet proto tcp from any to any port {src_port} -> 127.0.0.1 port {dst_port}" | sudo /sbin/pfctl -a {anchor} -f - 2>/dev/null'
            run_cmd(command=cmd, shell=True, debug=self.debug)
        elif action == 'remove':
            run_cmd(command=f"sudo /sbin/pfctl -a {anchor} -F all 2>/dev/null", shell=True, debug=self.debug)
        else:
            run_cmd(command=f"sudo /sbin/pfctl -a {anchor} -sn", shell=True, debug=self.debug)
