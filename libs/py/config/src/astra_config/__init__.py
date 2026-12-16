"""astra-config — KDL config loader + lazy OpenBao secret resolution.

    from astra_config import load_config
    cfg = load_config()
    model = cfg.llm.default_model                 # plaintext
    key = cfg.llm.openrouter_api_key.require()    # env or OpenBao on demand; raises if unset

Parse-at-edge: KDL is read here and validated straight into the typed
`Config`; secrets stay as `SecretRef` until `.require()` / `.optional()`.

`load_config()` validates only the namespaces Python reads; `load_whole_config()`
validates every namespace and exists for the one CI test that guards the whole file.
`models.py` records which language reads which namespace.
"""

from __future__ import annotations

from pathlib import Path

from .kdl import KdlDecodeError, decode, load_kdl
from .models import (
    Config,
    DataConfig,
    LinguistConfig,
    LlmConfig,
    MouthpieceConfig,
    OratorConfig,
    ScribeConfig,
    TelemetryConfig,
    WealConfig,
    WholeConfig,
)
from .root import find_repo_root
from .secrets import (
    SecretRef,
    SecretUnsetError,
    clear_secret_cache,
    default_creds_file,
    is_blank_secret,
    parse_bao_ref,
    resolve_secret_ref,
)

__all__ = [
    "Config",
    "DataConfig",
    "KdlDecodeError",
    "LinguistConfig",
    "LlmConfig",
    "MouthpieceConfig",
    "OratorConfig",
    "ScribeConfig",
    "SecretRef",
    "SecretUnsetError",
    "TelemetryConfig",
    "WealConfig",
    "WholeConfig",
    "clear_secret_cache",
    "default_config_file",
    "default_creds_file",
    "find_repo_root",
    "is_blank_secret",
    "load_config",
    "load_whole_config",
    "parse_bao_ref",
    "resolve_secret_ref",
]


def default_config_file() -> Path:
    """`<repo-root>/ontology/ontology-config/config.kdl` (raises outside a checkout)."""
    return find_repo_root() / "ontology" / "ontology-config" / "config.kdl"


def load_config(path: str | Path | None = None, *, creds_file: Path | None = None) -> Config:
    """Parse `config.kdl` → validated `Config`: the Python-read namespaces (secrets lazy)."""
    config_path = Path(path) if path is not None else default_config_file()
    return decode(Config, load_kdl(config_path), creds_file=creds_file)


def load_whole_config(
    path: str | Path | None = None, *, creds_file: Path | None = None
) -> WholeConfig:
    """Parse `config.kdl` → `WholeConfig`, validating every namespace (the CI guard)."""
    config_path = Path(path) if path is not None else default_config_file()
    return decode(WholeConfig, load_kdl(config_path), creds_file=creds_file)
