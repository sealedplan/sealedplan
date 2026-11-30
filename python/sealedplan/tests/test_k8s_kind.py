"""End to end against a real API server in a throwaway kind cluster.

Skipped unless ``SEALEDPLAN_KIND_CONTEXT`` names a kubeconfig context. Only ``kind-``
contexts are accepted, so the test cannot run against another cluster by mistake::

    kind create cluster --name sealedplan-e2e
    export SEALEDPLAN_KIND_CONTEXT=kind-sealedplan-e2e
    uv run pytest python/sealedplan/tests/test_k8s_kind.py
"""

from __future__ import annotations

import os
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from lightkube import Client, KubeConfig
from lightkube.models.apps_v1 import DeploymentSpec
from lightkube.models.core_v1 import Container, PodSpec, PodTemplateSpec
from lightkube.models.meta_v1 import LabelSelector, ObjectMeta
from lightkube.resources.apps_v1 import Deployment
from lightkube.resources.core_v1 import Namespace

from conftest import T0
from sealedplan.providers.k8s import KubeApiError, ScaleDeployment
from sealedplan.providers.k8s_lightkube import LightkubeApi
from sealedplan.runtime import Runtime
from sealedplan.state import State
from sealedplan.store import SqliteStore
from test_runtime import AGENT, ALICE, BOB, RUNTIME, Clock, approval

CONTEXT = os.environ.get("SEALEDPLAN_KIND_CONTEXT", "")
NAME = "checkout"

pytestmark = pytest.mark.skipif(not CONTEXT, reason="SEALEDPLAN_KIND_CONTEXT is not set")


@dataclass
class Cluster:
    admin: Client  # someone else acting on the cluster
    api: LightkubeApi
    rt: Runtime
    namespace: str

    def approved(self, replicas: int) -> str:
        self.settle()
        plan = self.rt.propose(
            "k8s.scale_deployment",
            {"namespace": self.namespace, "name": NAME, "replicas": replicas},
            agent=AGENT,
            sponsor=ALICE,
            idempotency_key=f"scale-{replicas}",
        ).plan
        assert self.rt.submit_approval(approval(plan, BOB)) is State.APPROVED
        self.settle()
        return plan.plan_hash

    @property
    def replicas(self) -> int:
        return int(self.api.read_deployment(self.namespace, NAME)["spec"]["replicas"])

    @property
    def resource_version(self) -> str:
        return str(self.api.read_deployment(self.namespace, NAME)["metadata"]["resourceVersion"])

    def scale_by_someone_else(self, replicas: int) -> None:
        patch = {"spec": {"replicas": replicas}}
        self.admin.patch(Deployment, NAME, patch, namespace=self.namespace)

    def settle(self) -> None:
        """Wait for status updates to stop, so none lands between a read and a write."""
        deadline = time.monotonic() + 60
        last, since = "", time.monotonic()
        while time.monotonic() < deadline:
            dep = self.api.read_deployment(self.namespace, NAME)
            version = dep["metadata"]["resourceVersion"]
            seen = dep.get("status", {}).get("observedGeneration")
            if version != last or seen != dep["metadata"]["generation"]:
                last, since = version, time.monotonic()
            elif time.monotonic() - since >= 2:
                return
            time.sleep(0.2)
        pytest.fail("the Deployment did not settle within 60 seconds")


@pytest.fixture
def cluster() -> Iterator[Cluster]:
    if not CONTEXT.startswith("kind-"):
        pytest.fail(f"refusing to run against {CONTEXT!r}: not a kind context")
    config = KubeConfig.from_file(os.environ.get("KUBECONFIG", "~/.kube/config"))
    admin = Client(config.get(CONTEXT))
    namespace = f"sealedplan-{uuid.uuid4().hex[:8]}"
    admin.create(Namespace(metadata=ObjectMeta(name=namespace)))
    api = LightkubeApi(config, context=CONTEXT)
    try:
        labels = {"app": NAME}
        pod = PodSpec(
            # No node matches, so pods stay pending and no image is pulled.
            nodeSelector={"sealedplan.invalid/none": "true"},
            containers=[Container(name="app", image="registry.k8s.io/pause:3.10")],
        )
        spec = DeploymentSpec(
            replicas=3,
            selector=LabelSelector(matchLabels=labels),
            template=PodTemplateSpec(metadata=ObjectMeta(labels=labels), spec=pod),
        )
        admin.create(
            Deployment(metadata=ObjectMeta(name=NAME, namespace=namespace), spec=spec),
            namespace=namespace,
        )
        rt = Runtime(SqliteStore(), RUNTIME, clock=Clock(T0))
        rt.register(ScaleDeployment(api, CONTEXT))
        yield Cluster(admin, api, rt, namespace)
    finally:
        admin.delete(Namespace, namespace)
        api.close()
        admin.close()


@pytest.mark.parametrize("replicas", [5, 0])
def test_apply_and_undo(cluster: Cluster, replicas: int) -> None:
    plan_hash = cluster.approved(replicas)
    assert cluster.replicas == 3  # planning only did a dry run
    result = cluster.rt.execute(plan_hash)
    assert (result.state, result.deviation, result.unchecked) == (State.APPLIED, (), ())
    assert result.applied is not None
    assert result.applied.result == {"replicas": replicas}
    assert cluster.replicas == replicas
    cluster.settle()
    assert cluster.rt.compensate(plan_hash).outcome == "succeeded"
    assert cluster.replicas == 3


def test_drift_refuses_apply(cluster: Cluster) -> None:
    plan_hash = cluster.approved(5)
    cluster.scale_by_someone_else(4)
    assert cluster.rt.execute(plan_hash).state is State.DRIFTED
    assert cluster.replicas == 4


def test_undo_does_not_overwrite_a_later_change(cluster: Cluster) -> None:
    plan_hash = cluster.approved(5)
    assert cluster.rt.execute(plan_hash).state is State.APPLIED
    cluster.scale_by_someone_else(7)
    assert cluster.rt.compensate(plan_hash).outcome == "conflict"
    assert cluster.replicas == 7


def test_stale_write_is_refused_by_the_server(cluster: Cluster) -> None:
    cluster.settle()
    stale = cluster.resource_version
    cluster.scale_by_someone_else(4)
    with pytest.raises(KubeApiError) as caught:
        cluster.api.replace_scale(cluster.namespace, NAME, 5, resource_version=stale, dry_run=False)
    assert caught.value.status == 409
    assert cluster.replicas == 4
