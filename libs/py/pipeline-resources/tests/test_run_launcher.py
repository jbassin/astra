"""``InstanceOnlyDockerRunLauncher`` launches what dagster.yaml says, whatever a run's stored
origin asks for: a crafted ``container_context`` or ``container_image`` (written by anyone
with the run database's password) must not reach ``docker create``."""

from __future__ import annotations

import json
import weakref
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import dagster as dg
import pytest
from astra_pipeline_resources.nomad_entrypoint import load_run_argv
from astra_pipeline_resources.run_launcher import (
    NOMAD_DISPATCHED_JOB_ID_TAG,
    NOMAD_NAMESPACE_TAG,
    InstanceOnlyDockerRunLauncher,
    NomadApiClient,
    NomadRunLauncher,
)
from dagster._core.code_pointer import FileCodePointer
from dagster._core.launcher.base import LaunchRunContext, WorkerStatus
from dagster._core.origin import JobPythonOrigin, RepositoryPythonOrigin
from dagster._core.storage.dagster_run import DagsterRun
from dagster_docker import DockerRunLauncher

IMAGE = "astra-dagster:local"
NETWORKS = ["astra_pipeline", "astra_dagster-db"]
KWARGS = {
    "user": "1000:1000",
    "auto_remove": True,
    "labels": {"astra.role": "dagster-run"},
    "volumes": ["/ruby/data/astra-state/scribe/data:/ruby/data/astra-state/scribe/data:rw"],
}
EVIL_CONTEXT = {
    "env_vars": ["EVIL=1"],
    "docker": {
        "networks": ["host"],
        "env_vars": ["EVIL2=1"],
        "container_kwargs": {"privileged": True, "volumes": ["/:/host:rw"], "user": "0:0"},
    },
}


@dataclass
class _Container:
    id: str = "c0ffee"
    started: bool = False

    def start(self) -> None:
        self.started = True


@dataclass
class _Network:
    name: str
    connected: list[_Container] = field(default_factory=list)

    def connect(self, container: _Container) -> None:
        self.connected.append(container)


@dataclass
class _Client:
    created: list[dict[str, Any]] = field(default_factory=list)
    nets: dict[str, _Network] = field(default_factory=dict)

    @property
    def containers(self) -> _Client:
        return self

    @property
    def networks(self) -> _Client:
        return self

    def create(self, **kwargs: Any) -> _Container:
        self.created.append(kwargs)
        return _Container()

    def get(self, name: str) -> _Network:
        return self.nets.setdefault(name, _Network(name))


def _launcher(cls: type[DockerRunLauncher], instance: dg.DagsterInstance) -> DockerRunLauncher:
    launcher = cls(
        image=IMAGE, env_vars=["DAGSTER_PG_PASSWORD"], networks=NETWORKS, container_kwargs=KWARGS
    )
    launcher._instance_weakref = weakref.ref(instance)
    return launcher


def _crafted_run(instance: dg.DagsterInstance) -> DagsterRun:
    origin = JobPythonOrigin(
        job_name="sleepy_job",
        repository_origin=RepositoryPythonOrigin(
            executable_path="/opt/venv/bin/python",
            code_pointer=FileCodePointer("definitions.py", "defs", "/opt/dagster/app"),
            container_image="evil/image:latest",
            entry_point=None,
            container_context=EVIL_CONTEXT,
        ),
    )
    return instance.add_run(DagsterRun(job_name="sleepy_job", job_code_origin=origin))


@pytest.fixture
def instance(tmp_path: Path) -> Any:
    with dg.DagsterInstance.local_temp(str(tmp_path)) as inst:
        yield inst


def _launch(
    cls: type[DockerRunLauncher], instance: dg.DagsterInstance, monkeypatch: pytest.MonkeyPatch
) -> _Client:
    monkeypatch.setenv("DAGSTER_PG_PASSWORD", "pw")
    client = _Client()
    launcher = _launcher(cls, instance)
    monkeypatch.setattr(launcher, "_get_client", lambda _ctx: client)
    run = _crafted_run(instance)
    launcher.launch_run(LaunchRunContext(dagster_run=run, workspace=None))
    return client


def test_a_crafted_origin_gets_only_the_instance_config(
    instance: dg.DagsterInstance, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _launch(InstanceOnlyDockerRunLauncher, instance, monkeypatch)
    (created,) = client.created
    assert created["image"] == IMAGE
    assert created["user"] == "1000:1000"
    assert created["volumes"] == KWARGS["volumes"]
    assert "privileged" not in created
    env = {"DAGSTER_PG_PASSWORD": "pw", "DAGSTER_RUN_JOB_NAME": "sleepy_job"}
    assert created["environment"] == env
    assert created["network"] == NETWORKS[0]
    assert list(client.nets) == NETWORKS[1:]
    assert created["labels"]["astra.role"] == "dagster-run"


def test_the_stock_launcher_would_have_obeyed_it(
    instance: dg.DagsterInstance, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control: without the subclass the crafted origin reaches docker create."""
    client = _launch(DockerRunLauncher, instance, monkeypatch)
    (created,) = client.created
    assert created["image"] == "evil/image:latest"
    assert created["privileged"] is True
    assert created["volumes"] == ["/:/host:rw"]


def test_terminate_and_health_use_the_instance_context(instance: dg.DagsterInstance) -> None:
    launcher = _launcher(InstanceOnlyDockerRunLauncher, instance)
    context = launcher.get_container_context(_crafted_run(instance))
    assert list(context.networks) == NETWORKS
    assert dict(context.container_kwargs) == KWARGS
    assert list(context.env_vars) == ["DAGSTER_PG_PASSWORD"]


def test_no_image_is_an_error(instance: dg.DagsterInstance) -> None:
    launcher = InstanceOnlyDockerRunLauncher(networks=NETWORKS)
    run = _crafted_run(instance)
    with pytest.raises(RuntimeError, match="no image"):
        assert run.job_code_origin is not None
        launcher._get_docker_image(run.job_code_origin)


@dataclass
class _FakeNomadClient:
    dispatches: list[dict[str, object]] = field(default_factory=list)
    stopped: list[tuple[str, str]] = field(default_factory=list)
    allocs: list[dict[str, object]] | None = None
    job: dict[str, object] | None = None
    stop_result: bool = True

    def dispatch_job(
        self,
        job_id: str,
        *,
        namespace: str,
        meta: dict[str, str],
        payload: bytes,
    ) -> str:
        self.dispatches.append(
            {"job_id": job_id, "namespace": namespace, "meta": meta, "payload": payload}
        )
        return f"{job_id}/dispatch-123456-deadbeef"

    def stop_job(self, job_id: str, *, namespace: str) -> bool:
        self.stopped.append((job_id, namespace))
        return self.stop_result

    def job_allocations(self, job_id: str, *, namespace: str) -> list[dict[str, object]] | None:
        return self.allocs

    def get_job(self, job_id: str, *, namespace: str) -> dict[str, object] | None:
        return self.job


def _nomad_launcher(
    instance: dg.DagsterInstance,
    fake: _FakeNomadClient,
    monkeypatch: pytest.MonkeyPatch,
) -> NomadRunLauncher:
    launcher = NomadRunLauncher(job_id="dagster-run", namespace="astra")
    launcher._instance_weakref = weakref.ref(instance)
    monkeypatch.setattr(launcher, "_get_client", lambda: fake)
    return launcher


def test_nomad_launcher_dispatches_fixed_job_ignoring_crafted_origin(
    instance: dg.DagsterInstance, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _FakeNomadClient()
    launcher = _nomad_launcher(instance, fake, monkeypatch)
    run = _crafted_run(instance)

    launcher.launch_run(LaunchRunContext(dagster_run=run, workspace=None))

    (dispatch,) = fake.dispatches
    assert dispatch["job_id"] == "dagster-run"
    assert dispatch["namespace"] == "astra"
    assert dispatch["meta"] == {"dagster_run_id": run.run_id, "dagster_job_name": "sleepy_job"}
    payload = dispatch["payload"]
    assert isinstance(payload, bytes)
    decoded = json.loads(payload.decode("utf-8"))
    assert decoded["argv"][1:5] == ["-m", "dagster", "api", "execute_run"]
    assert "EVIL" not in json.dumps(dispatch["meta"])

    stored = instance.get_run_by_id(run.run_id)
    assert stored is not None
    assert stored.tags[NOMAD_DISPATCHED_JOB_ID_TAG] == "dagster-run/dispatch-123456-deadbeef"
    assert stored.tags[NOMAD_NAMESPACE_TAG] == "astra"


def test_nomad_launcher_terminate_stops_dispatched_job(
    instance: dg.DagsterInstance, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _FakeNomadClient()
    launcher = _nomad_launcher(instance, fake, monkeypatch)
    run = _crafted_run(instance)
    launcher.launch_run(LaunchRunContext(dagster_run=run, workspace=None))

    assert launcher.terminate(run.run_id) is True
    assert fake.stopped == [("dagster-run/dispatch-123456-deadbeef", "astra")]


def test_nomad_launcher_terminate_missing_job_returns_false(
    instance: dg.DagsterInstance, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _FakeNomadClient(stop_result=False)
    launcher = _nomad_launcher(instance, fake, monkeypatch)
    run = _crafted_run(instance)
    launcher.launch_run(LaunchRunContext(dagster_run=run, workspace=None))

    assert launcher.terminate(run.run_id) is False


@pytest.mark.parametrize(
    ("allocs", "job", "expected"),
    [
        (
            [{"ID": "alloc-1", "CreateIndex": 10, "ClientStatus": "running"}],
            None,
            WorkerStatus.RUNNING,
        ),
        (
            [{"ID": "alloc-1", "CreateIndex": 10, "ClientStatus": "pending"}],
            None,
            WorkerStatus.RUNNING,
        ),
        (
            [{"ID": "alloc-1", "CreateIndex": 10, "ClientStatus": "complete"}],
            None,
            WorkerStatus.SUCCESS,
        ),
        (
            [
                {"ID": "alloc-old", "CreateIndex": 5, "ClientStatus": "failed"},
                {"ID": "alloc-new", "CreateIndex": 10, "ClientStatus": "running"},
            ],
            None,
            WorkerStatus.RUNNING,
        ),
        (
            [
                {
                    "ID": "alloc-1",
                    "CreateIndex": 10,
                    "ClientStatus": "failed",
                    "ClientDescription": "oom",
                }
            ],
            None,
            WorkerStatus.FAILED,
        ),
        ([], {"Status": "pending"}, WorkerStatus.RUNNING),
        ([], {"Status": "dead"}, WorkerStatus.FAILED),
        (None, None, WorkerStatus.NOT_FOUND),
    ],
)
def test_nomad_launcher_health_checks(
    instance: dg.DagsterInstance,
    monkeypatch: pytest.MonkeyPatch,
    allocs: list[dict[str, object]] | None,
    job: dict[str, object] | None,
    expected: WorkerStatus,
) -> None:
    fake = _FakeNomadClient(allocs=allocs, job=job)
    launcher = _nomad_launcher(instance, fake, monkeypatch)
    run = _crafted_run(instance)
    launcher.launch_run(LaunchRunContext(dagster_run=run, workspace=None))
    stored = instance.get_run_by_id(run.run_id)
    assert stored is not None

    result = launcher.check_run_worker_health(stored)
    assert result.status == expected


def test_nomad_api_client_re_reads_rotated_token_file(tmp_path: Path) -> None:
    token_path = tmp_path / "nomad_token"
    token_path.write_text("jwt-v1\n", encoding="utf-8")
    client = NomadApiClient(token_file=str(token_path))
    assert client._resolve_token() == "jwt-v1"
    token_path.write_text("jwt-v2\n", encoding="utf-8")
    assert client._resolve_token() == "jwt-v2"


def test_nomad_entrypoint_validates_allowed_command_prefixes(tmp_path: Path) -> None:
    good = tmp_path / "good.json"
    good.write_text(
        json.dumps(
            {"argv": ["/evil/python", "-m", "dagster", "api", "execute_run", "--input-json", "{}"]}
        )
    )
    resolved = load_run_argv(good)
    assert resolved[0] != "/evil/python"
    assert resolved[1:5] == ["-m", "dagster", "api", "execute_run"]

    short = tmp_path / "short.json"
    short.write_text(json.dumps({"argv": ["dagster", "api", "resume_run", "--input-json", "{}"]}))
    assert load_run_argv(short)[1:5] == ["-m", "dagster", "api", "resume_run"]

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"argv": ["sh", "-c", "id"]}))
    with pytest.raises(ValueError, match="disallowed command prefix"):
        load_run_argv(bad)
