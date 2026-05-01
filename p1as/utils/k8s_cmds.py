""" K8s commands """
from enum import Enum

class K8sCmds(Enum):
    """ K8s (kubectl) commands """

    # List failed pods, nodes status and argocd status
    ENVIRONMENT_STATUS=[
        "kubectl get configmap pingcommon-environment-variables --namespace ping-cloud -o=jsonpath='{.data.K8S_GIT_BRANCH}'",
        'kubectl version --short',
        'kubectl get app --namespace argocd',
        'kubectl get pods --all-namespaces --field-selector status.phase!=Running',
        'kubectl get nodes --sort-by=.metadata.creationTimestamp --label-columns eks.amazonaws.com/nodegroup,topology.kubernetes.io/zone,node.kubernetes.io/instance-type',
        'kubectl exec es-cluster-hot-0 --namespace elastic-stack-logging -- curl --silent localhost:9200/_cat/health?v',
        'kubectl exec pingdirectory-0 -c pingdirectory --namespace ping-cloud -- dsreplication status --showAll'
    ]

    # List directory server status
    DIRECTORY_STATUS=[
        'kubectl exec pingdirectory-0 -c pingdirectory --namespace ping-cloud -- dsreplication status --displayServerTable --showAll',
        'kubectl exec pingdirectory-0 -c pingdirectory --namespace ping-cloud -- status --summary'
    ]

    # List ELK status
    ELK_STATUS=[
        'kubectl exec es-cluster-hot-0 -n elastic-stack-logging -- curl --silent localhost:9200/_cat/health?v',
        'kubectl exec es-cluster-hot-0 -n elastic-stack-logging -- curl --silent localhost:9200/_cat/nodes?v',
        'kubectl exec es-cluster-hot-0 -n elastic-stack-logging -- curl --silent localhost:9200/_cat/indices?v'
    ]

    @staticmethod
    def get_cmd(name: str)-> list[str]:
        """ Get cmd by name """
        for item in K8sCmds:
            if item.name.replace('_', ' ').casefold() == name.casefold():
                return item.value

        return None

    @staticmethod
    def get_cmd_names()-> list[str]:
        """ Get commands name list """
        return list(map(lambda item: item.name.replace('_', ' ').lower().title(), K8sCmds))
