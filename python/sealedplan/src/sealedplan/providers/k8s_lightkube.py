"""A :class:`~sealedplan.providers.k8s.KubeApi` backed by lightkube.

Needs the ``k8s`` extra. Name the kubeconfig context to use::

    from lightkube import KubeConfig

    api = LightkubeApi(KubeConfig.from_file("~/.kube/config"), context="prod")
    rt.register(ScaleDeployment(api, cluster="prod"))

In a pod, use ``KubeConfig.from_service_account()`` with ``context="default"``.

The context is required, so changing kubectl's current context cannot send an approved
plan to another cluster. The lightkube client is built here rather than passed in,
because its options could break the contract: a client-wide ``dry_run`` would report a
change that was never made, and a custom transport could resend writes. lightkube
repeats a request only after a 401, when the API server has refused the first one.
Connection errors are not translated, so a write whose response is lost becomes
``UNKNOWN``.

Sign-in is lightkube's: client certificates, tokens, basic auth, and exec plugins that use
``client.authentication.k8s.io/v1beta1`` or ``v1alpha1`` and return a token. It does not
support exec plugins that use ``v1`` or return certificates, or ``auth-provider``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from lightkube import ApiError, Client, KubeConfig
from lightkube.models.autoscaling_v1 import ScaleSpec
from lightkube.models.meta_v1 import ObjectMeta
from lightkube.resources.apps_v1 import Deployment, DeploymentScale

from sealedplan.providers.k8s import KubeApiError


def _translated(exc: ApiError) -> KubeApiError:
    return KubeApiError(exc.response.status_code, exc.status.message or "")


class LightkubeApi:
    def __init__(self, config: KubeConfig, context: str) -> None:
        if not context:  # lightkube would use the kubeconfig's current context
            raise ValueError("name the kubeconfig context to use")
        self._client = Client(config.get(context), field_manager="sealedplan")

    def close(self) -> None:
        self._client.close()

    def read_deployment(self, namespace: str, name: str) -> Mapping[str, Any]:
        try:
            return self._client.get(Deployment, name, namespace=namespace).to_dict()
        except ApiError as exc:
            raise _translated(exc) from exc

    def replace_scale(
        self, namespace: str, name: str, replicas: int, *, resource_version: str, dry_run: bool
    ) -> Mapping[str, Any]:
        scale = DeploymentScale(
            metadata=ObjectMeta(name=name, namespace=namespace, resourceVersion=resource_version),
            spec=ScaleSpec(replicas=replicas),
        )
        try:
            return self._client.replace(scale, name, namespace=namespace, dry_run=dry_run).to_dict()
        except ApiError as exc:
            raise _translated(exc) from exc
