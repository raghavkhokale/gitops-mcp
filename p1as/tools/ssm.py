"""SSM tools — AWS Systems Manager Parameter Store queries."""

from __future__ import annotations


def ssm_get_parameter(name: str, profile: str | None = None) -> dict:
    """Get an AWS SSM parameter by name.

    Args:
        name: Full SSM parameter name (e.g. /pcpt/customer-hub/config/...)
        profile: AWS config profile name (optional)
    """
    try:
        from ..utils.aws_session import AwsSession
        from ..ssm.ssm_param import SsmParameter

        session = AwsSession(profile_name=profile)
        param = SsmParameter(ssm_client=session.client("ssm"))
        value = param.get_parameter_by_name(name)
        return {"name": name, "value": value}
    except Exception as e:
        return {"name": name, "error": str(e)}


def ssm_get_by_path(path: str, profile: str | None = None) -> dict:
    """Get all AWS SSM parameters under a path.

    Args:
        path: SSM parameter path prefix (e.g. /pcpt/customer-hub/config/fluxcd/)
        profile: AWS config profile name (optional)
    """
    try:
        from ..utils.aws_session import AwsSession
        from ..ssm.ssm_param import SsmParameter

        session = AwsSession(profile_name=profile)
        param = SsmParameter(ssm_client=session.client("ssm"))
        results = list(param.get_ssm_parameters_by_path(path))
        parameters = [{"name": name, "value": value} for name, value in results]
        return {"path": path, "parameters": parameters, "count": len(parameters)}
    except Exception as e:
        return {"path": path, "error": str(e)}


def ssm_eks_parameters(environment: list[str] | None = None, profile: str | None = None) -> dict:
    """Get EKS/FluxCD SSM parameters from customer-hub.

    Retrieves argo-application.yaml and kustomization.yaml params from
    the /pcpt/customer-hub/config/fluxcd/ path.

    Args:
        environment: List of environments to query (default: all)
        profile: AWS config profile name (must be a customer-hub profile)
    """
    try:
        from ..utils.aws_session import AwsSession
        from ..ssm.ssm_param import SsmParameter

        session = AwsSession(profile_name=profile)

        if session.profile.environment_type != "customer-hub":
            return {"error": "Wrong environment. You need to use a 'customer-hub' AWS profile."}

        param = SsmParameter(ssm_client=session.client("ssm"))

        envs = environment or ["dev", "test", "stage", "prod"]
        results = {}
        for env in envs:
            env_params = []
            for name, value in param.get_ssm_parameters_by_path(f"/pcpt/customer-hub/config/fluxcd/{env}"):
                param_name = name.split("/")[-1]
                if param_name in ("argo-application.yaml", "kustomization.yaml"):
                    env_params.append({"name": name, "param_name": param_name, "value": value})
            results[env] = env_params

        return {"profile": session.profile.profile_name, "environments": results}
    except Exception as e:
        return {"error": str(e)}
