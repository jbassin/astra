"""Lazy OpenBao secret-ref resolution.

KDL config never holds plaintext secrets — only `ref="bao:<path>#<key>"` pointers
(e.g. `ref="bao:astra/dagster#openrouter_api_key"`). Values live in OpenBao's KV v2
engine at `secret/data/<path>`, fetched at *access* time, not at load.

Resolution order for `bao:<path>#<key>`:
1. an env var named `KEY` upper-cased (Nomad OpenBao template injection / CI) — wins;
2. else OpenBao KV v2 (`GET <addr>/v1/secret/data/<path>`), authenticated via the
   least-privilege AppRole (or token) in `$ASTRA_OPENBAO_CREDS` or
   `~/.config/astra/openbao-read.json` (cached per credentials file + path).

A BLANK value — empty, or only ASCII whitespace — counts as UNSET at both steps.
So `resolve()` returns a non-blank value or raises, never `""`. The TS twin
(`libs/ts/config/src/secrets.ts`) applies the same rule with the same character set.

Read a secret through `SecretRef.require()` (load-bearing: raises a `SecretUnsetError`
naming the config key) or `SecretRef.optional()` (feature switch: unset → `None`). App
code doesn't wrap `resolve()` itself.
"""

from __future__ import annotations

import functools
import http.client
import json
import os
import time
import urllib.parse
from pathlib import Path

BAO_SCHEME = "bao:"
DEFAULT_OPENBAO_ADDR = "http://127.0.0.1:8200"
_HTTP_TIMEOUT_S = 10.0

# The characters a blank secret may consist of. An explicit ASCII set rather than bare
# `str.strip()`: Python's and JS's `trim()` Unicode whitespace sets differ, and the TS twin
# must classify every value identically. A real value is returned verbatim (never stripped).
_BLANK_CHARS = " \t\n\r\f\v"

# Cached AppRole tokens: (addr, role_id) -> (client_token, expiry_monotonic)
_TOKEN_CACHE: dict[tuple[str, str], tuple[str, float]] = {}


def is_blank_secret(value: str | None) -> bool:
    """True when a secret value is absent, empty, or only ASCII whitespace (= unset)."""
    return value is None or value.strip(_BLANK_CHARS) == ""


class SecretsUnavailableError(FileNotFoundError):
    """OpenBao CLI credentials file is absent (the in-container / CI case): `optional()`
    reads it as unset."""


def parse_bao_ref(ref: str) -> tuple[str, str]:
    """Parse ``bao:<path>#<key>`` into ``(path, key)``."""
    if not ref.startswith(BAO_SCHEME):
        raise ValueError(f"not an OpenBao ref: {ref!r} (expected '{BAO_SCHEME}<path>#<key>')")
    body = ref[len(BAO_SCHEME) :]
    path, sep, key = body.partition("#")
    path = path.strip("/")
    if not sep or not path or not key:
        raise ValueError(f"invalid OpenBao ref: {ref!r} (expected '{BAO_SCHEME}<path>#<key>')")
    return path, key


def default_creds_file() -> Path:
    """`$ASTRA_OPENBAO_CREDS` or `~/.config/astra/openbao-read.json`."""
    override = os.environ.get("ASTRA_OPENBAO_CREDS")
    if override:
        return Path(override)
    return Path.home() / ".config" / "astra" / "openbao-read.json"


def _http_json(
    addr: str,
    method: str,
    path: str,
    *,
    token: str | None = None,
    body: dict[str, str] | None = None,
) -> tuple[int, object]:
    parsed = urllib.parse.urlparse(addr)
    host = parsed.hostname or "127.0.0.1"
    prefix = parsed.path.rstrip("/")
    if parsed.scheme == "https":
        conn: http.client.HTTPConnection = http.client.HTTPSConnection(
            host, parsed.port or 443, timeout=_HTTP_TIMEOUT_S
        )
    else:
        conn = http.client.HTTPConnection(host, parsed.port or 8200, timeout=_HTTP_TIMEOUT_S)
    headers: dict[str, str] = {"Accept": "application/json"}
    if token:
        headers["X-Vault-Token"] = token
    encoded: bytes | None = None
    if body is not None:
        encoded = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    try:
        conn.request(method, f"{prefix}{path}", body=encoded, headers=headers)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        status = resp.status
    except OSError as exc:
        raise RuntimeError(f"OpenBao request to {addr}{path} failed: {exc}") from exc
    finally:
        conn.close()
    if not raw.strip():
        return status, None
    try:
        data = json.loads(raw)
    except ValueError:
        # Never quote raw response bodies in error messages (could contain secrets).
        raise RuntimeError(
            f"OpenBao response from {path} (HTTP {status}) is not valid JSON"
        ) from None
    return status, data


def _load_creds(creds_file: Path) -> tuple[str, str]:
    """Return ``(addr, token)`` from ``creds_file`` (AppRole login or direct token)."""
    if not creds_file.is_file():
        raise SecretsUnavailableError(f"OpenBao credentials file not found: {creds_file}")
    try:
        raw = json.loads(creds_file.read_text(encoding="utf-8"))
    except ValueError:
        raise RuntimeError(f"OpenBao credentials file is not valid JSON: {creds_file}") from None
    if not isinstance(raw, dict):
        raise TypeError(f"OpenBao credentials file must be a JSON object: {creds_file}")

    addr = str(raw.get("addr") or os.environ.get("BAO_ADDR") or DEFAULT_OPENBAO_ADDR).rstrip("/")
    direct_token = raw.get("token")
    if isinstance(direct_token, str) and not is_blank_secret(direct_token):
        return addr, direct_token

    role_id = raw.get("role_id")
    secret_id = raw.get("secret_id")
    if (
        not isinstance(role_id, str)
        or not isinstance(secret_id, str)
        or not role_id
        or not secret_id
    ):
        raise RuntimeError(
            f"OpenBao credentials file {creds_file} needs 'role_id'+'secret_id' or 'token'"
        )

    cache_key = (addr, role_id)
    now = time.monotonic()
    cached = _TOKEN_CACHE.get(cache_key)
    if cached is not None and cached[1] > now:
        return addr, cached[0]

    status, payload = _http_json(
        addr,
        "POST",
        "/v1/auth/approle/login",
        body={"role_id": role_id, "secret_id": secret_id},
    )
    if status != 200 or not isinstance(payload, dict):
        raise RuntimeError(f"OpenBao AppRole login failed (HTTP {status})")
    auth = payload.get("auth")
    client_token = auth.get("client_token") if isinstance(auth, dict) else None
    lease = auth.get("lease_duration", 300) if isinstance(auth, dict) else 300
    if not isinstance(client_token, str) or not client_token:
        raise RuntimeError("OpenBao AppRole login response missing auth.client_token")
    ttl = max(10, int(lease) - 30) if isinstance(lease, int | float) else 60
    _TOKEN_CACHE[cache_key] = (client_token, now + ttl)
    return addr, client_token


@functools.lru_cache(maxsize=64)
def _fetch_kv2_path(creds_file: str, secret_path: str) -> dict[str, str]:
    """Read one OpenBao KV v2 secret path (cached by creds file + path)."""
    addr, token = _load_creds(Path(creds_file))
    status, payload = _http_json(addr, "GET", f"/v1/secret/data/{secret_path}", token=token)
    if status == 404:
        return {}
    if status != 200 or not isinstance(payload, dict):
        raise RuntimeError(f"OpenBao read of secret/data/{secret_path} failed (HTTP {status})")
    outer = payload.get("data")
    inner = outer.get("data") if isinstance(outer, dict) else None
    if inner is None:
        return {}
    if not isinstance(inner, dict):
        raise TypeError(f"OpenBao secret/data/{secret_path} returned non-object data")
    return {str(k): "" if v is None else str(v) for k, v in inner.items()}


def clear_secret_cache() -> None:
    """Clear in-process OpenBao secret and AppRole token caches (tests)."""
    _fetch_kv2_path.cache_clear()
    _TOKEN_CACHE.clear()


def resolve_secret_ref(ref: str, *, creds_file: Path | None = None) -> str:
    """Resolve a `bao:<path>#<key>` pointer (env override → OpenBao KV v2).

    A blank env var or OpenBao entry counts as unset (see module docstring), so this
    returns a non-blank value or raises.
    """
    secret_path, key = parse_bao_ref(ref)

    env_value = os.environ.get(key.upper())
    if env_value is not None and not is_blank_secret(env_value):
        return env_value

    creds = creds_file or default_creds_file()
    values = _fetch_kv2_path(str(creds), secret_path)
    value = values.get(key)
    if value is None or is_blank_secret(value):
        raise KeyError(
            f"secret {key!r} is missing or blank at OpenBao secret/data/{secret_path} "
            f"(and ${key.upper()} is unset or blank)."
        )
    return value


class SecretUnsetError(RuntimeError):
    """A required secret is unset, blank or unresolvable. The message never holds a value."""


class SecretRef:
    """A deferred secret pointer parsed from KDL (`ref="bao:<path>#<key>"`).

    Holds only the ref string (and the config key it was read from, e.g.
    `orator.session-secret`); `.require()` / `.optional()` fetch on demand.
    `repr`/`str` never leak the value, so a secret can't be logged by accident.
    """

    __slots__ = ("_creds_file", "config_key", "ref")

    def __init__(
        self, ref: str, *, creds_file: Path | None = None, config_key: str | None = None
    ) -> None:
        self.ref = ref
        self._creds_file = creds_file
        self.config_key = config_key

    def resolve(self) -> str:
        """Fetch + return the secret value (raises loud if absent or blank)."""
        return resolve_secret_ref(self.ref, creds_file=self._creds_file)

    def require(self) -> str:
        """The secret's value, or `SecretUnsetError` naming the config key and env var.

        Every resolution failure (unset, blank, missing creds, OpenBao error) raises,
        so a caller can never proceed with an empty secret.
        """
        try:
            return self.resolve()
        except (KeyError, OSError, RuntimeError, ValueError) as exc:
            try:
                path, key = parse_bao_ref(self.ref)
            except ValueError:
                path, key = "?", self.ref
            name = f"config key {self.config_key} ({self.ref})" if self.config_key else self.ref
            raise SecretUnsetError(
                f"{name} is unset, blank or unresolvable: store {key!r} in OpenBao at "
                f"secret/data/{path} (injected as ${key.upper()} in Nomad) or set "
                f"${key.upper()} ({exc})"
            ) from exc

    def optional(self) -> str | None:
        """The secret's value, or `None` when it is unset or blank (missing creds count).

        An OpenBao auth/network/parse failure still raises: a broken OpenBao setup is
        not an unset secret.
        """
        try:
            return self.resolve()
        except (KeyError, SecretsUnavailableError):
            return None

    def __repr__(self) -> str:
        return f"SecretRef({self.ref!r})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, SecretRef) and other.ref == self.ref

    def __hash__(self) -> int:
        return hash(self.ref)
