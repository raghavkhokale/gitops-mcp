""" Aws cli commands """
from enum import Enum

class AwsCliCmds(Enum):
    """ AWS Cli commands """

    # List latest three backups of ping products
    BACKUP_LIST = "BUCKET=$(aws ssm get-parameter --query 'Parameter.Value' --name /pcpt/service/storage/backup/bucketname --output text --profile {profile_name}); " + \
        "for product in pingdirectory pingfederate pingaccess pingaccess-was; do echo \"\\n$product:\"; " + \
        "aws s3api list-objects-v2 --bucket $BUCKET --prefix $product/ --output table " + \
        "--query 'sort_by(Contents[?StorageClass==`STANDARD`], &LastModified)[-4:].{{Name: Key, Date: LastModified, Size: Size}}' --profile {profile_name}; done"

    # List ec2 instances in a customer environment
    EC2_LIST = "aws ec2 describe-instances --filters Name=instance-state-name,Values=running --output table --profile {profile_name} " + \
        " --query 'reverse(sort_by(Reservations[*].Instances[*].{{AvailabilityZone: Placement.AvailabilityZone, Id: InstanceId, LaunchTime: LaunchTime, Name: PrivateDnsName, InstanceType: InstanceType, Nodegroup:Tags[?Key==`eks:nodegroup-name`] | [0].Value}}[], &LaunchTime))'"

    # List private IPs and Cidr for subnets
    IP_COUNT = "aws ec2 describe-subnets --output table --profile {profile_name} --filters 'Name=tag:Name,Values=*-private-*' " + \
        "--query 'Subnets[].{{SubnetId: SubnetId, Cidr: CidrBlock, AvailableIPs: AvailableIpAddressCount, AvailabilityZone: AvailabilityZone, Name: Tags[?Key == `Name`].Value | [0]}}'"

    # Get Auto Scaling groups size
    ASG_LIST = "aws autoscaling describe-auto-scaling-groups --output table --profile {profile_name} " + \
        "--query 'AutoScalingGroups[].{{Name: AutoScalingGroupName, Current: DesiredCapacity, Min: MinSize, Max: MaxSize}}'"

    # Print last commit id of CSR codecommit repo
    CODECOMMIT_CSR_REPO_LAST_COMMIT_ID = "for br in customer-hub master stage test dev; do echo \"$br:\t " + \
        "$(aws codecommit get-branch --repository-name cluster-state-repo --branch-name $br --query 'branch.commitId' --output text --profile {profile_name} | cut -c1-7)\"; done"

    # Get EKS cluster (control plane) version
    CLUSTER_VERSION = "aws eks describe-cluster --name $(aws eks list-clusters --query 'clusters[]' --output text --profile {profile_name}) " + \
        "--query 'cluster.{{Name: name, Version: version, CreationDate: createdAt, Status: status}}' --output table --profile {profile_name}"

    # Find out who is logged into management-server
    MANAGEMENT_SERVER_LOGGED_IN_USERS = "sessions=$(aws ssm describe-sessions --state Active --query 'Sessions[].Owner' --output text --profile {profile_name}); " + \
        "if [ -z \"$sessions\" ]; then echo '\\nNo one is logged into Management server!\\n'; " + \
        "else echo '\\nManagement server logged in users:'; " + \
        "for session in $sessions; do " + \
        "aws cloudtrail lookup-events --region us-east-1 --query 'Events[0].CloudTrailEvent' --output text --profile {profile_name} " + \
        "--lookup-attributes AttributeKey=ResourceName,AttributeValue=$session | jq -r '.userIdentity.principalId' | cut -d':' -f2 | sed 's/^/- /'; " + \
        "done; fi"

    # Route 53 records list
    ROUTE53_LIST = "aws route53 list-resource-record-sets --hosted-zone-id $(aws ssm get-parameter --query 'Parameter.Value' --name /pcpt/regional-hosted-zone-id --output text --profile {profile_name}) " + \
        "--output json --query 'ResourceRecordSets[?Type == `A`].{{Name: Name, ELB: AliasTarget.DNSName, IP: ResourceRecords[0].Value}}' --output table --profile {profile_name}"

    @staticmethod
    def get_cmd_names()-> list[str]:
        """ Get cmds name list """
        return list(map(lambda item: item.name.replace('_', ' ').lower().title(), AwsCliCmds))

    @staticmethod
    def get_cmd(name: str) -> str:
        """ Get cmd by name """
        for item in AwsCliCmds:
            if item.name.replace('_', ' ').casefold() == name.casefold():
                return item.value

        return None
