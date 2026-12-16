"""Every `ref="bao:<path>#<key>"` in config.kdl is well-formed and no legacy `sops:` refs remain."""

from __future__ import annotations

import re
from pathlib import Path

from astra_config import parse_bao_ref

REPO = Path(__file__).resolve().parents[2]
CONFIG = REPO / "ontology" / "ontology-config" / "config.kdl"
FIXTURE = REPO / "fixtures" / "config" / "config.kdl"

REF_RE = re.compile(r'ref="([^"]+)"')


def test_config_secret_refs_are_valid_openbao_pointers() -> None:
    for path in (CONFIG, FIXTURE):
        refs = REF_RE.findall(path.read_text(encoding="utf-8"))
        assert refs, f"{path} should declare at least one secret ref"
        for ref in refs:
            if ref.startswith(("bao:<", "sops:")):
                assert not ref.startswith("sops:"), f"legacy sops ref left in {path}: {ref}"
                continue
            secret_path, key = parse_bao_ref(ref)
            assert secret_path.startswith("astra/"), f"unexpected OpenBao namespace in {ref}"
            assert re.fullmatch(r"[a-z0-9_]+", key), f"invalid secret key name in {ref}"
