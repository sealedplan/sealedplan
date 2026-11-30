"""LightkubeApi against a local HTTP server that behaves like the API server."""

from __future__ import annotations

import json
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from lightkube import KubeConfig
from lightkube.core.exceptions import ConfigError

from conftest import T0
from sealedplan.providers.k8s import KubeApi, KubeApiError, ScaleDeployment
from sealedplan.providers.k8s_lightkube import LightkubeApi
from sealedplan.runtime import Runtime
from sealedplan.state import State
from sealedplan.store import SqliteStore
from test_runtime import AGENT, ALICE, BOB, RUNTIME, Clock, approval

DEPLOY_PATH = "/apis/apps/v1/namespaces/shop/deployments/checkout"


class Server(ThreadingHTTPServer):
    """One Deployment. Writes to its scale need the current resourceVersion."""

    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        self.replicas, self.generation, self.rv = 3, 7, 100
        self.puts: list[tuple[str, dict[str, list[str]], dict[str, Any]]] = []
        self.fail: int | None = None  # HTTP status for the next real write
        self.drop_response = False  # make the next change, then drop the connection


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: Server

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def _send(self, status: int, body: dict[str, Any]) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Retry-After", "0")
        self.end_headers()
        self.wfile.write(data)

    def _error(self, status: int) -> None:
        self._send(status, {"kind": "Status", "apiVersion": "v1", "message": f"error {status}"})

    def do_GET(self) -> None:
        s = self.server
        if self.path != DEPLOY_PATH:
            return self._error(404)
        meta = {
            "name": "checkout",
            "namespace": "shop",
            "generation": s.generation,
            "resourceVersion": str(s.rv),
            "creationTimestamp": "2026-01-02T03:04:05Z",
        }
        template = {"metadata": {}, "spec": {"containers": [{"name": "app", "image": "app"}]}}
        spec = {"replicas": s.replicas, "selector": {}, "template": template}
        self._send(
            200, {"kind": "Deployment", "apiVersion": "apps/v1", "metadata": meta, "spec": spec}
        )

    def do_PUT(self) -> None:
        s = self.server
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        s.puts.append((url.path, query, body))
        dry_run = query.get("dryRun") == ["All"]
        if s.fail and not dry_run:
            return self._error(s.fail)
        if body["metadata"]["resourceVersion"] != str(s.rv):
            return self._error(409)
        replicas = body["spec"]["replicas"]
        if not dry_run:
            s.replicas, s.generation, s.rv = replicas, s.generation + 1, s.rv + 1
            if s.drop_response:
                s.drop_response, self.close_connection = False, True
                self.connection.shutdown(socket.SHUT_RDWR)
                return
        meta = {**body["metadata"], "creationTimestamp": "2026-01-02T03:04:05Z"}
        spec = {"replicas": replicas} if replicas else {}  # the API omits zero
        self._send(
            200, {"kind": "Scale", "apiVersion": "autoscaling/v1", "metadata": meta, "spec": spec}
        )


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    with Server() as s:
        threading.Thread(target=s.serve_forever, daemon=True).start()
        yield s
        s.shutdown()


def kubeconfig(server: Server) -> KubeConfig:
    """Two contexts; the current one points at a port nothing listens on."""
    return KubeConfig.from_dict(
        {
            "current-context": "other",
            "clusters": [
                {"name": "test", "cluster": {"server": f"http://127.0.0.1:{server.server_port}"}},
                {"name": "other", "cluster": {"server": "http://127.0.0.1:1"}},
            ],
            "contexts": [
                {"name": "test", "context": {"cluster": "test", "user": "me"}},
                {"name": "other", "context": {"cluster": "other", "user": "me"}},
            ],
            "users": [{"name": "me", "user": {}}],
        }
    )


@pytest.fixture
def api(server: Server) -> Iterator[LightkubeApi]:
    api = LightkubeApi(kubeconfig(server), context="test")
    yield api
    api.close()


def runtime(api: KubeApi) -> Runtime:
    rt = Runtime(SqliteStore(), RUNTIME, clock=Clock(T0))
    rt.register(ScaleDeployment(api, "test"))
    return rt


def approved(rt: Runtime, replicas: int) -> str:
    plan = rt.propose(
        "k8s.scale_deployment",
        {"namespace": "shop", "name": "checkout", "replicas": replicas},
        agent=AGENT,
        sponsor=ALICE,
        idempotency_key=f"scale-{replicas}",
    ).plan
    assert rt.submit_approval(approval(plan, BOB)) is State.APPROVED
    return plan.plan_hash


def test_context_must_be_named(server: Server) -> None:
    with pytest.raises(ValueError, match="context"):
        LightkubeApi(kubeconfig(server), context="")
    with pytest.raises(ConfigError, match="not found"):
        LightkubeApi(kubeconfig(server), context="missing")


def test_read(api: LightkubeApi, server: Server) -> None:
    server.replicas = 0
    dep = api.read_deployment("shop", "checkout")
    assert dep["metadata"]["generation"] == 7
    assert dep["metadata"]["resourceVersion"] == "100"
    assert dep["spec"]["replicas"] == 0


def test_read_missing(api: LightkubeApi) -> None:
    with pytest.raises(KubeApiError) as caught:
        api.read_deployment("shop", "other")
    assert caught.value.status == 404


def test_dry_run_is_sent_to_the_server(api: LightkubeApi, server: Server) -> None:
    api.replace_scale("shop", "checkout", 6, resource_version="100", dry_run=True)
    [(path, query, body)] = server.puts
    assert path == f"{DEPLOY_PATH}/scale"
    assert query == {"dryRun": ["All"], "fieldManager": ["sealedplan"]}
    assert body["metadata"]["resourceVersion"] == "100"
    assert body["spec"] == {"replicas": 6}
    assert server.replicas == 3


def test_stale_resource_version_is_409(api: LightkubeApi, server: Server) -> None:
    with pytest.raises(KubeApiError) as caught:
        api.replace_scale("shop", "checkout", 6, resource_version="99", dry_run=False)
    assert caught.value.status == 409
    assert "error 409" in str(caught.value)
    assert (server.replicas, len(server.puts)) == (3, 1)


@pytest.mark.parametrize("status", [401, 403, 429, 500, 503])
def test_refused_write_is_sent_once(api: LightkubeApi, server: Server, status: int) -> None:
    server.fail = status
    with pytest.raises(KubeApiError) as caught:
        api.replace_scale("shop", "checkout", 6, resource_version="100", dry_run=False)
    assert caught.value.status == status
    assert len(server.puts) == 1


@pytest.mark.parametrize("replicas", [6, 0])
def test_apply_and_undo(api: LightkubeApi, server: Server, replicas: int) -> None:
    rt = runtime(api)
    plan_hash = approved(rt, replicas)
    assert server.replicas == 3  # planning only did a dry run
    result = rt.execute(plan_hash)
    assert (result.state, result.deviation, result.unchecked) == (State.APPLIED, (), ())
    assert server.replicas == replicas
    assert rt.compensate(plan_hash).outcome == "succeeded"
    assert server.replicas == 3


def test_lost_response_is_not_resent_and_reconciles(api: LightkubeApi, server: Server) -> None:
    rt = runtime(api)
    plan_hash = approved(rt, 6)
    server.puts.clear()
    server.drop_response = True
    assert rt.execute(plan_hash).state is State.UNKNOWN
    assert (server.replicas, len(server.puts)) == (6, 1)
    assert rt.reconcile(plan_hash) is State.APPLIED
    assert len(server.puts) == 1
