"""A blank secret (empty or ASCII-whitespace-only) counts as UNSET.

These tests pin that a blank value behaves exactly like an absent one at both resolution
steps (env override, then OpenBao KV v2).

Hermetic: spins up a local mock OpenBao HTTP server on 127.0.0.1:0, so the full AppRole
login + KV v2 read path runs in CI without a live OpenBao instance. The TS twin
(`libs/ts/config/src/secrets.test.ts`) runs the same cases.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from astra_config import (
    SecretRef,
    SecretUnsetError,
    clear_secret_cache,
    find_repo_root,
    is_blank_secret,
    load_config,
    load_whole_config,
    resolve_secret_ref,
)
from astra_config.secrets import SecretsUnavailableError

REF = "bao:astra/test#astra_blank_test_secret"
ENV = "ASTRA_BLANK_TEST_SECRET"
BLANKS = ["", " ", "\t", "\n", " \t\r\n\f\v "]


class _MockOpenBao:
    def __init__(self) -> None:
        self.kv: dict[str, dict[str, object] | None] = {}
        self.fail_status: int | None = None
        self.raw_body: str | None = None
        self.login_calls = 0
        self.client_hdr = "mock-client-hdr"
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                if self.path == "/v1/auth/approle/login":
                    outer.login_calls += 1
                    if (
                        body.get("role_id") == "good-role"
                        and body.get("secret_id") == "good-secret"
                    ):
                        payload = json.dumps(
                            {"auth": {"client_token": outer.client_hdr, "lease_duration": 300}}
                        ).encode("utf-8")
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(payload)))
                        self.end_headers()
                        self.wfile.write(payload)
                        return
                    self.send_response(400)
                    self.end_headers()
                    return
                self.send_response(404)
                self.end_headers()

            def do_GET(self) -> None:
                if outer.fail_status is not None:
                    self.send_response(outer.fail_status)
                    self.end_headers()
                    return
                if self.headers.get("X-Vault-Token") != outer.client_hdr:
                    self.send_response(403)
                    self.end_headers()
                    return
                if outer.raw_body is not None:
                    raw = outer.raw_body.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                prefix = "/v1/secret/data/"
                if self.path.startswith(prefix):
                    secret_path = self.path[len(prefix) :]
                    if secret_path in outer.kv:
                        payload = json.dumps({"data": {"data": outer.kv[secret_path]}}).encode(
                            "utf-8"
                        )
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(payload)))
                        self.end_headers()
                        self.wfile.write(payload)
                        return
                self.send_response(404)
                self.end_headers()

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addr = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


type CredsWriter = Callable[[dict[str, object]], Path]


@pytest.fixture
def mock_bao(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[_MockOpenBao, CredsWriter]]:
    clear_secret_cache()
    monkeypatch.delenv(ENV, raising=False)
    server = _MockOpenBao()
    seq = 0

    def write(kv_data: dict[str, object]) -> Path:
        nonlocal seq
        seq += 1
        server.kv["astra/test"] = kv_data
        creds = tmp_path / f"creds-{seq}.json"
        creds.write_text(
            json.dumps({"addr": server.addr, "role_id": "good-role", "secret_id": "good-secret"}),
            encoding="utf-8",
        )
        return creds

    try:
        yield server, write
    finally:
        clear_secret_cache()
        server.close()


@pytest.mark.parametrize(
    ("value", "blank"),
    [
        (None, True),
        *[(b, True) for b in BLANKS],
        ("x", False),
        (" x ", False),
        (" ", False),
        ("﻿", False),
    ],
)
def test_is_blank_secret(value: str | None, blank: bool) -> None:
    assert is_blank_secret(value) is blank


def test_missing_env_falls_through_to_openbao(mock_bao: tuple[_MockOpenBao, CredsWriter]) -> None:
    server, write = mock_bao
    creds = write({"astra_blank_test_secret": "from-bao"})
    assert resolve_secret_ref(REF, creds_file=creds) == "from-bao"
    assert server.login_calls == 1


def test_missing_env_and_missing_key_raises(mock_bao: tuple[_MockOpenBao, CredsWriter]) -> None:
    _, write = mock_bao
    creds = write({"other_key": "x"})
    with pytest.raises(KeyError, match="astra_blank_test_secret"):
        resolve_secret_ref(REF, creds_file=creds)


@pytest.mark.parametrize("blank", BLANKS)
def test_blank_env_falls_through_like_missing(
    mock_bao: tuple[_MockOpenBao, CredsWriter], monkeypatch: pytest.MonkeyPatch, blank: str
) -> None:
    _, write = mock_bao
    creds = write({"astra_blank_test_secret": "from-bao"})
    monkeypatch.setenv(ENV, blank)
    assert resolve_secret_ref(REF, creds_file=creds) == "from-bao"


@pytest.mark.parametrize("blank", BLANKS)
def test_blank_env_and_missing_key_raises_like_missing(
    mock_bao: tuple[_MockOpenBao, CredsWriter], monkeypatch: pytest.MonkeyPatch, blank: str
) -> None:
    _, write = mock_bao
    creds = write({"other_key": "x"})
    monkeypatch.setenv(ENV, blank)
    with pytest.raises(KeyError, match="astra_blank_test_secret"):
        resolve_secret_ref(REF, creds_file=creds)


def test_blank_env_without_creds_file_raises_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The in-container / CI case: no CLI creds file, blank env var."""
    monkeypatch.setenv(ENV, "")
    with pytest.raises(SecretsUnavailableError):
        resolve_secret_ref(REF, creds_file=tmp_path / "absent.json")


@pytest.mark.parametrize(
    "entry",
    [
        {"astra_blank_test_secret": ""},
        {"astra_blank_test_secret": "  \t "},
        {"astra_blank_test_secret": None},
    ],
    ids=["empty", "whitespace", "null"],
)
def test_blank_openbao_entry_raises_like_missing(
    mock_bao: tuple[_MockOpenBao, CredsWriter], entry: dict[str, object]
) -> None:
    _, write = mock_bao
    creds = write(entry)
    with pytest.raises(KeyError, match="astra_blank_test_secret"):
        resolve_secret_ref(REF, creds_file=creds)


@pytest.mark.parametrize("value", ["real-value", "  padded value  "])
def test_real_env_value_wins_verbatim(
    mock_bao: tuple[_MockOpenBao, CredsWriter], monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    _, write = mock_bao
    creds = write({"astra_blank_test_secret": "from-bao"})
    monkeypatch.setenv(ENV, value)
    assert resolve_secret_ref(REF, creds_file=creds) == value


def test_secret_ref_resolve_applies_the_same_rule(
    mock_bao: tuple[_MockOpenBao, CredsWriter], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, write = mock_bao
    ref = SecretRef(REF, creds_file=write({"other_key": "x"}))
    monkeypatch.setenv(ENV, "")
    with pytest.raises(KeyError):
        ref.resolve()
    monkeypatch.setenv(ENV, "real-value")
    assert ref.resolve() == "real-value"


@pytest.mark.parametrize("blank", [None, *BLANKS])
def test_require_refuses_unset_or_blank_env_and_names_config_key(
    mock_bao: tuple[_MockOpenBao, CredsWriter],
    monkeypatch: pytest.MonkeyPatch,
    blank: str | None,
) -> None:
    _, write = mock_bao
    if blank is not None:
        monkeypatch.setenv(ENV, blank)
    ref = SecretRef(REF, creds_file=write({"other_key": "x"}), config_key="test.blank-secret")
    with pytest.raises(SecretUnsetError, match=r"test\.blank-secret .*\$ASTRA_BLANK_TEST_SECRET"):
        ref.require()


def test_require_refuses_when_creds_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(ENV, raising=False)
    ref = SecretRef(REF, creds_file=tmp_path / "absent.json", config_key="test.blank-secret")
    with pytest.raises(SecretUnsetError, match="unset, blank or unresolvable"):
        ref.require()


def test_optional_reads_missing_or_blank_as_none(
    mock_bao: tuple[_MockOpenBao, CredsWriter], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, write = mock_bao
    monkeypatch.delenv(ENV, raising=False)
    assert SecretRef(REF, creds_file=write({"other_key": "x"})).optional() is None
    assert SecretRef(REF, creds_file=tmp_path / "absent.json").optional() is None


def test_optional_still_raises_on_openbao_error(
    mock_bao: tuple[_MockOpenBao, CredsWriter], monkeypatch: pytest.MonkeyPatch
) -> None:
    server, write = mock_bao
    monkeypatch.delenv(ENV, raising=False)
    creds = write({"astra_blank_test_secret": "from-bao"})
    server.fail_status = 503
    with pytest.raises(RuntimeError, match="HTTP 503"):
        SecretRef(REF, creds_file=creds).optional()


def test_malformed_json_response_never_echoes_plaintext(
    mock_bao: tuple[_MockOpenBao, CredsWriter], monkeypatch: pytest.MonkeyPatch
) -> None:
    server, write = mock_bao
    monkeypatch.delenv(ENV, raising=False)
    creds = write({})
    server.raw_body = "PLANTED-SECRET-123 not-json"
    with pytest.raises(SecretUnsetError) as exc_info:
        SecretRef(REF, creds_file=creds, config_key="test.blank-secret").require()
    text = f"{exc_info.value} {exc_info.value.__cause__}"
    assert "not valid JSON" in text
    assert "PLANTED" not in text


def test_loaded_refs_carry_their_config_key() -> None:
    fixture = find_repo_root() / "fixtures" / "config" / "config.kdl"
    key = load_config(fixture).llm.openrouter_api_key
    assert key is not None
    assert key.config_key == "llm.openrouter-api-key"
    whole = load_whole_config(fixture)
    assert whole.orator.session_secret is not None
    assert whole.orator.session_secret.config_key == "orator.session-secret"
