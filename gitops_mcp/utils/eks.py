from boto3 import client

class EksCluster:
    """EKS cluster metadata and associated node group details."""

    def __init__(self, eks_client: client, environment_type: str):
        self.eks_client = eks_client
        self.environment_type: str = environment_type

        self.cluster: dict = self.eks_client.describe_cluster(name=self.environment_type)['cluster']
        self.created_at: str = self.cluster['createdAt'].strftime('%b %d, %Y')
        self.cluster_version: str = f"v{self.cluster['version']}"

        self.nodegroups: dict[str, dict] = self._get_nodegroup_details()

        self.nodegroup_version: str = self._get_nodegroup_version()
        self.instance_type_cpu: str = self._get_node_attribute('CpuNodeGroupA', 'instanceTypes')
        self.instance_type_memory: str = self._get_node_attribute('MemoryNodeGroupA', 'instanceTypes')
        self.arch: str = self._get_architecture('CpuNodeGroupA')

    def __str__(self) -> str:
        if self.cluster_version == self.nodegroup_version:
            return self.cluster_version

        return f'{self.cluster_version} (nodegroups: {self.nodegroup_version})'

    def _get_nodegroup_details(self) -> dict[str, dict]:
        """Fetch and cache all nodegroup metadata for the cluster."""

        nodegroups = self.eks_client.list_nodegroups(clusterName=self.environment_type).get("nodegroups", [])
        return {name: self.eks_client.describe_nodegroup(clusterName=self.environment_type, nodegroupName=name)["nodegroup"] for name in nodegroups}

    def _get_nodegroup_version(self) -> str:
        """Get the minimum version across all nodegroups."""

        versions = [ng['version'] for ng in self.nodegroups.values()]
        return min(versions) if versions else "NA"

    def _get_node_attribute(self, nodegroup_prefix: str, attribute: str) -> str:
        """Fetch a specific attribute from the first matching nodegroup."""

        for name, ng in self.nodegroups.items():
            if name.startswith(nodegroup_prefix):
                values = ng.get(attribute)
                return values[0] if isinstance(values, list) and values else str(values or "NA")

        return "NA"

    def _get_architecture(self, nodegroup_prefix: str) -> str:
        """Get kubernetes nodes architecture based on AMI type."""

        ami_type = self._get_node_attribute(nodegroup_prefix, 'amiType')
        if 'x86_64' in ami_type:
            return 'amd64'
        elif 'ARM_64' in ami_type:
            return 'arm64'
        else:
            return ami_type

class EksClusterException(Exception):
    """ EKS cluster exception"""
