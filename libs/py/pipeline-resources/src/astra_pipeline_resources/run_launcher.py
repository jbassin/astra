"""Run launchers for the astra Dagster instance.

- `InstanceOnlyDockerRunLauncher` (Docker Compose / scratch stacks, ADR 0030): Dagster's
  ``DockerRunLauncher`` minus per-run overrides from a run's stored code origin.
- `NomadRunLauncher` (Nomad production runtime): dispatches each run as a parameterized Nomad
  batch job via Nomad's local Task API (``/secrets/api.sock``) authenticated by the task's
  rotating Workload Identity JWT (``/secrets/nomad_token``). Neither the daemon nor the
  webserver needs ``/var/run/docker.sock``, and the parameterized job spec owns the image,
  user, volumes, network, and OpenBao secrets — nothing in a run's stored code origin can
  override them.
"""

from __future__ import annotations

import base64
import http.client
import json
import socket
import urllib.parse
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Self

import dagster._check as check
from dagster import Field, IntSource, StringSource
from dagster._core.launcher.base import (
    CheckRunHealthResult,
    LaunchRunContext,
    ResumeRunContext,
    RunLauncher,
    WorkerStatus,
)
from dagster._core.origin import JobPythonOrigin
from dagster._core.storage.dagster_run import DagsterRun
from dagster._grpc.types import ExecuteRunArgs, ResumeRunArgs
from dagster._serdes import ConfigurableClass
from dagster._serdes.config_class import ConfigurableClassData
from dagster_docker import DockerRunLauncher
from dagster_docker.container_context import DockerContainerContext
from dagster_docker.utils import validate_docker_image

NOMAD_DISPATCHED_JOB_ID_TAG = "nomad/dispatched_job_id"
NOMAD_NAMESPACE_TAG = "nomad/namespace"
DEFAULT_NOMAD_ADDR = "http://127.0.0.1:4646"


class InstanceOnlyDockerRunLauncher(DockerRunLauncher):
    """``DockerRunLauncher`` that never takes container settings from a run's code origin."""

    def get_container_context(self, dagster_run: DagsterRun) -> DockerContainerContext:  # noqa: ARG002 -- the run is deliberately ignored
        return DockerContainerContext().merge(
            DockerContainerContext(
                registry=self.registry,
                env_vars=self.env_vars,
                networks=self.networks,
                container_kwargs=self.container_kwargs,
            )
        )

    def _get_docker_image(self, job_code_origin: JobPythonOrigin) -> str:  # noqa: ARG002 -- the origin's image is deliberately ignored
        if not self.image:
            raise RuntimeError("the run launcher has no image (dagster.yaml run_launcher.image)")
        validate_docker_image(self.image)
        return self.image


class NomadApiError(RuntimeError):
    """Non-2xx HTTP response from the Nomad API."""

    def __init__(self, status: int, body: str) -> None:
        super().__init__(f"Nomad API error ({status}): {body}")
        self.status = status
        self.body = body


class _UnixHTTPConnection(http.client.HTTPConnection):
    """``http.client.HTTPConnection`` speaking over a local Unix domain socket."""

    def __init__(self, socket_path: str, timeout: float = 30.0) -> None:
        super().__init__("localhost", timeout=timeout)
        self._socket_path = socket_path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._socket_path)
        self.sock = sock


class NomadApiClient:
    """Minimal Nomad HTTP client supporting Task API Unix sockets and TCP addresses.

    Reads ``token_file`` fresh on every request so long-lived tasks (``dagster-daemon`` and
    ``dagster-webserver``) automatically pick up rotated Workload Identity JWTs.
    """

    def __init__(
        self,
        *,
        socket_path: str | None = None,
        address: str | None = None,
        token_file: str | None = None,
        token: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._socket_path = socket_path
        self._address = address
        self._token_file = token_file
        self._token = token
        self._timeout = timeout

    def _resolve_token(self) -> str | None:
        if self._token_file:
            p = Path(self._token_file)
            if p.is_file():
                text = p.read_text(encoding="utf-8").strip()
                if text:
                    return text
        return self._token

    def _open_connection(self) -> tuple[http.client.HTTPConnection, str]:
        if self._socket_path:
            return _UnixHTTPConnection(self._socket_path, timeout=self._timeout), ""
        addr = self._address or DEFAULT_NOMAD_ADDR
        parsed = urllib.parse.urlparse(addr)
        host = parsed.hostname or "127.0.0.1"
        if parsed.scheme == "https":
            conn: http.client.HTTPConnection = http.client.HTTPSConnection(
                host, parsed.port or 443, timeout=self._timeout
            )
        else:
            conn = http.client.HTTPConnection(host, parsed.port or 4646, timeout=self._timeout)
        return conn, parsed.path.rstrip("/")

    def request(
        self,
        method: str,
        path: str,
        *,
        namespace: str | None = None,
        body: Mapping[str, object] | None = None,
    ) -> object:
        conn, prefix = self._open_connection()
        query = f"?{urllib.parse.urlencode({'namespace': namespace})}" if namespace else ""
        url_path = f"{prefix}{path}{query}"
        headers: dict[str, str] = {"Accept": "application/json"}
        if token := self._resolve_token():
            headers["Authorization"] = f"Bearer {token}"
        encoded: bytes | None = None
        if body is not None:
            encoded = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            conn.request(method, url_path, body=encoded, headers=headers)
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8", errors="replace")
        finally:
            conn.close()
        if resp.status >= 400:
            raise NomadApiError(resp.status, raw.strip())
        return json.loads(raw) if raw.strip() else None

    def dispatch_job(
        self,
        job_id: str,
        *,
        namespace: str,
        meta: Mapping[str, str],
        payload: bytes,
    ) -> str:
        quoted = urllib.parse.quote(job_id, safe="")
        data = self.request(
            "POST",
            f"/v1/job/{quoted}/dispatch",
            namespace=namespace,
            body={
                "Meta": dict(meta),
                "Payload": base64.b64encode(payload).decode("ascii"),
            },
        )
        dispatched = data.get("DispatchedJobID") if isinstance(data, dict) else None
        if not isinstance(dispatched, str) or not dispatched:
            raise RuntimeError(f"Nomad dispatch did not return DispatchedJobID: {data!r}")
        return dispatched

    def stop_job(self, job_id: str, *, namespace: str) -> bool:
        quoted = urllib.parse.quote(job_id, safe="")
        try:
            self.request("DELETE", f"/v1/job/{quoted}", namespace=namespace)
        except NomadApiError as err:
            if err.status == 404:
                return False
            raise
        return True

    def job_allocations(self, job_id: str, *, namespace: str) -> list[dict[str, object]] | None:
        quoted = urllib.parse.quote(job_id, safe="")
        try:
            data = self.request("GET", f"/v1/job/{quoted}/allocations", namespace=namespace)
        except NomadApiError as err:
            if err.status == 404:
                return None
            raise
        if not isinstance(data, list):
            return []
        return [{str(k): v for k, v in item.items()} for item in data if isinstance(item, dict)]

    def get_job(self, job_id: str, *, namespace: str) -> dict[str, object] | None:
        quoted = urllib.parse.quote(job_id, safe="")
        try:
            data = self.request("GET", f"/v1/job/{quoted}", namespace=namespace)
        except NomadApiError as err:
            if err.status == 404:
                return None
            raise
        if not isinstance(data, dict):
            return None
        return {str(k): v for k, v in data.items()}


def _opt_str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _as_int(value: object, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return default


class NomadRunLauncher(RunLauncher, ConfigurableClass):
    """Dispatches Dagster runs to a fixed parameterized Nomad batch job.

    Ignores per-run ``container_context`` and ``container_image`` from stored code origins:
    all container configuration (image, mounts, user, network, OpenBao secrets) lives in the
    Nomad job spec.
    """

    def __init__(
        self,
        inst_data: ConfigurableClassData | None = None,
        job_id: str = "dagster-run",
        namespace: str = "astra",
        socket_path: str | None = None,
        address: str | None = None,
        token_file: str | None = None,
        token: str | None = None,
        timeout_seconds: int = 30,
    ) -> None:
        self._inst_data = inst_data
        self.job_id = job_id
        self.namespace = namespace
        self.socket_path = socket_path
        self.address = address
        self.token_file = token_file
        self.token = token
        self.timeout_seconds = timeout_seconds
        super().__init__()

    @property
    def inst_data(self) -> ConfigurableClassData | None:
        return self._inst_data

    @classmethod
    def config_type(cls) -> Mapping[str, Field]:
        return {
            "job_id": Field(StringSource, is_required=False, default_value="dagster-run"),
            "namespace": Field(StringSource, is_required=False, default_value="astra"),
            "socket_path": Field(StringSource, is_required=False),
            "address": Field(StringSource, is_required=False),
            "token_file": Field(StringSource, is_required=False),
            "token": Field(StringSource, is_required=False),
            "timeout_seconds": Field(IntSource, is_required=False, default_value=30),
        }

    @classmethod
    def from_config_value(
        cls, inst_data: ConfigurableClassData, config_value: Mapping[str, object]
    ) -> Self:
        return cls(
            inst_data=inst_data,
            job_id=_opt_str(config_value.get("job_id")) or "dagster-run",
            namespace=_opt_str(config_value.get("namespace")) or "astra",
            socket_path=_opt_str(config_value.get("socket_path")),
            address=_opt_str(config_value.get("address")),
            token_file=_opt_str(config_value.get("token_file")),
            token=_opt_str(config_value.get("token")),
            timeout_seconds=_as_int(config_value.get("timeout_seconds"), default=30),
        )

    def _get_client(self) -> NomadApiClient:
        return NomadApiClient(
            socket_path=self.socket_path,
            address=self.address,
            token_file=self.token_file,
            token=self.token,
            timeout=float(self.timeout_seconds),
        )

    def _dispatch_command(self, run: DagsterRun, command: Sequence[str]) -> None:
        payload = json.dumps({"argv": list(command)}).encode("utf-8")
        meta = {
            "dagster_run_id": run.run_id,
            "dagster_job_name": run.job_name,
        }
        dispatched_job_id = self._get_client().dispatch_job(
            self.job_id,
            namespace=self.namespace,
            meta=meta,
            payload=payload,
        )
        self._instance.report_engine_event(
            message=(
                f"Dispatched Nomad job {dispatched_job_id} "
                f"(template {self.job_id}, namespace {self.namespace})"
            ),
            dagster_run=run,
            cls=self.__class__,
        )
        self._instance.add_run_tags(
            run.run_id,
            {
                NOMAD_DISPATCHED_JOB_ID_TAG: dispatched_job_id,
                NOMAD_NAMESPACE_TAG: self.namespace,
            },
        )

    def launch_run(self, context: LaunchRunContext) -> None:
        run = context.dagster_run
        job_code_origin = check.not_none(context.job_code_origin)
        command = ExecuteRunArgs(
            job_origin=job_code_origin,
            run_id=run.run_id,
            instance_ref=self._instance.get_ref(),
        ).get_command_args()
        self._dispatch_command(run, command)

    @property
    def supports_resume_run(self) -> bool:
        return True

    def resume_run(self, context: ResumeRunContext) -> None:
        run = context.dagster_run
        job_code_origin = check.not_none(context.job_code_origin)
        command = ResumeRunArgs(
            job_origin=job_code_origin,
            run_id=run.run_id,
            instance_ref=self._instance.get_ref(),
        ).get_command_args()
        self._dispatch_command(run, command)

    def terminate(self, run_id: str) -> bool:
        run = self._instance.get_run_by_id(run_id)
        if not run or run.is_finished:
            return False

        self._instance.report_run_canceling(run)

        dispatched_job_id = run.tags.get(NOMAD_DISPATCHED_JOB_ID_TAG)
        if not dispatched_job_id:
            self._instance.report_engine_event(
                message="Unable to terminate run: no Nomad dispatched job ID tag found.",
                dagster_run=run,
                cls=self.__class__,
            )
            return False

        namespace = run.tags.get(NOMAD_NAMESPACE_TAG) or self.namespace
        stopped = self._get_client().stop_job(dispatched_job_id, namespace=namespace)
        if not stopped:
            self._instance.report_engine_event(
                message=f"Nomad job {dispatched_job_id} was not found when terminating.",
                dagster_run=run,
                cls=self.__class__,
            )
            return False
        self._instance.report_engine_event(
            message=f"Stopped Nomad job {dispatched_job_id}.",
            dagster_run=run,
            cls=self.__class__,
        )
        return True

    @property
    def supports_check_run_worker_health(self) -> bool:
        return True

    def check_run_worker_health(self, run: DagsterRun) -> CheckRunHealthResult:
        dispatched_job_id = run.tags.get(NOMAD_DISPATCHED_JOB_ID_TAG)
        if not dispatched_job_id:
            return CheckRunHealthResult(
                WorkerStatus.NOT_FOUND, msg="No Nomad dispatched job ID tag for run."
            )

        namespace = run.tags.get(NOMAD_NAMESPACE_TAG) or self.namespace
        client = self._get_client()
        allocs = client.job_allocations(dispatched_job_id, namespace=namespace)
        if not allocs:
            job = client.get_job(dispatched_job_id, namespace=namespace)
            if job is None:
                return CheckRunHealthResult(
                    WorkerStatus.NOT_FOUND,
                    msg=f"Could not find Nomad job {dispatched_job_id}.",
                )
            job_status = str(job.get("Status") or "")
            if job_status in ("pending", "running"):
                return CheckRunHealthResult(
                    WorkerStatus.RUNNING,
                    msg=f"Nomad job {dispatched_job_id} is {job_status} (awaiting allocation).",
                    run_worker_id=dispatched_job_id,
                )
            return CheckRunHealthResult(
                WorkerStatus.FAILED,
                msg=f"Nomad job {dispatched_job_id} has status {job_status} with no allocations.",
                run_worker_id=dispatched_job_id,
            )

        latest = max(allocs, key=lambda a: _as_int(a.get("CreateIndex"), default=0))
        alloc_id = str(latest.get("ID") or dispatched_job_id)
        status = str(latest.get("ClientStatus") or "")
        if status in ("pending", "running"):
            return CheckRunHealthResult(WorkerStatus.RUNNING, run_worker_id=alloc_id)
        if status == "complete":
            return CheckRunHealthResult(WorkerStatus.SUCCESS, run_worker_id=alloc_id)
        detail = str(latest.get("ClientDescription") or "")
        msg = f"Nomad allocation {alloc_id} status is {status}."
        if detail:
            msg = f"{msg} {detail}"
        return CheckRunHealthResult(WorkerStatus.FAILED, msg=msg, run_worker_id=alloc_id)
