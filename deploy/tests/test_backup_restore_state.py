"""astra-backup.sh's restore-test state check (rt_state) against a scratch data root and
snapshot. Sources the script for its functions; nothing touches Docker or the real backup root.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "systemd" / "astra-backup.sh"


def _rig(tmp_path: Path, rel: str, files: dict[str, str]) -> tuple[Path, Path]:
    """A data root and a snapshot that both hold `files` under `rel`, with matching mtimes."""
    data, snap = tmp_path / "data", tmp_path / "backups" / "2026-10-23T073000Z"
    for root in (data / rel, snap / "state" / rel):
        for name, body in files.items():
            p = root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body)
            os.utime(p, (1_790_000_000, 1_790_000_000))
    manifest = {"state": [{"path": rel, "files": len(files), "excludes": ["*.lock"]}]}
    (snap / "manifest.json").write_text(json.dumps(manifest))
    return data, snap


def _rt_state(tmp_path: Path, data: Path, snap: Path, rel: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("ASTRA_")}
    env |= {"ASTRA_DATA_ROOT": str(data), "ASTRA_BACKUP_ROOT": str(tmp_path / "backups")}
    return subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"; rt_state "$2" "$3"; echo "fails=$RT_FAILS"',
            "rt-test",
            SCRIPT,
            snap,
            rel,
        ],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )


def _touch_all(root: Path) -> None:
    """Rewrite every file at the source, as a deploy does."""
    for p in root.rglob("*"):
        if p.is_file():
            p.write_text(p.read_text() + "\n")


def test_unchanged_files_are_checksummed(tmp_path: Path) -> None:
    data, snap = _rig(tmp_path, "heartwood", {"a.kdl": "a", "b/c.kdl": "c"})
    r = _rt_state(tmp_path, data, snap, "heartwood")
    assert "fails=0" in r.stdout, r.stderr
    assert "sha256 sample 2 of 2 unchanged matched" in r.stderr


def test_a_mostly_changed_dir_still_samples_its_unchanged_files(tmp_path: Path) -> None:
    files = {f"f{i}.json": str(i) for i in range(30)}
    data, snap = _rig(tmp_path, "heartwood", files)
    for i in range(29):
        (data / "heartwood" / f"f{i}.json").write_text("changed")
    r = _rt_state(tmp_path, data, snap, "heartwood")
    assert "fails=0" in r.stdout, r.stderr
    assert "sha256 sample 1 of 1 unchanged matched" in r.stderr


def test_a_checksum_mismatch_fails(tmp_path: Path) -> None:
    data, snap = _rig(tmp_path, "audio", {"x.flac": "good"})
    bad = snap / "state" / "audio" / "x.flac"
    bad.write_text("evil")  # same size, mtime restored: only the checksum can tell
    os.utime(bad, (1_790_000_000, 1_790_000_000))
    r = _rt_state(tmp_path, data, snap, "audio")
    assert "fails=1" in r.stdout
    assert "1 of 1 sampled files differ from the source" in r.stderr


def test_all_changed_in_a_volatile_dir_warns(tmp_path: Path) -> None:
    data, snap = _rig(tmp_path, "deploy", {"history.jsonl": "{}", "live/akasha": "sha"})
    _touch_all(data / "deploy")
    r = _rt_state(tmp_path, data, snap, "deploy")
    assert "fails=0" in r.stdout, r.stderr
    assert "warn: state deploy: all 2 files changed at the source" in r.stderr


def test_all_changed_in_a_stable_dir_fails(tmp_path: Path) -> None:
    data, snap = _rig(tmp_path, "audio", {"s1.flac": "1", "s2.flac": "2"})
    _touch_all(data / "audio")
    r = _rt_state(tmp_path, data, snap, "audio")
    assert "fails=1" in r.stdout
    assert "none of its 2 files is unchanged at the source" in r.stderr


def _pg_snap(tmp_path: Path) -> Path:
    snap = tmp_path / "backups" / "2026-12-20T083000Z"
    pg = snap / "postgres"
    pg.mkdir(parents=True)
    (pg / "weal.meta.json").write_text(
        json.dumps(
            {
                "service": "weal",
                "container": "astra-weal-postgres",
                "image": "postgres:16-alpine",
                "server_version": "16.14",
                "database": "weal",
                "user": "weal",
                "tables": 1,
                "rows": 42,
                "dump_bytes": 10,
            }
        )
    )
    (pg / "weal.dump").write_bytes(b"PGDMP")
    (pg / "weal.counts.tsv").write_text("public.entries\t42\n")
    return snap


def test_rt_postgres_resolves_nomad_live_container_by_label(tmp_path: Path) -> None:
    snap = _pg_snap(tmp_path)
    rt_tmp = tmp_path / "rt-tmp"
    rt_tmp.mkdir()
    script = r"""
source "$1"
RT_TMP="$3"
docker() {
  case "$1" in
    run) echo "throwaway-id" ;;
    logs) echo "PostgreSQL init process complete" ;;
    inspect) return 1 ;;
    ps)
      if [[ "$*" == *"label=astra.service=weal-postgres"* ]]; then
        echo "nomad-weal-ctr-id"
      fi
      ;;
    rm) return 0 ;;
    exec)
      shift
      [[ "$1" == "-i" ]] && shift
      local ctr="$1"; shift
      if [[ "$1" == "pg_isready" ]]; then return 0; fi
      if [[ "$*" == *"show server_version"* ]]; then echo "16.14"; return 0; fi
      if [[ "$*" == *"pg_restore"* ]]; then cat >/dev/null; return 0; fi
      if [[ "$*" == *"psql"* ]]; then
        cat >/dev/null
        if [[ "$ctr" == astra-restoretest-weal-* || "$ctr" == "nomad-weal-ctr-id" ]]; then
          printf 'public.entries\t42\n'
          return 0
        fi
        echo "unexpected container: $ctr" >&2
        return 1
      fi
      ;;
  esac
}
rt_postgres "$2" weal
echo "fails=$RT_FAILS"
"""
    r = subprocess.run(
        ["bash", "-c", script, "rt-pg-test", SCRIPT, snap, rt_tmp],
        check=False,
        capture_output=True,
        text=True,
    )
    assert "fails=0" in r.stdout, r.stderr
    assert "postgres weal: 1 tables restored with exactly the dump-time row counts" in r.stderr


def test_rt_postgres_fails_clearly_when_live_container_missing(tmp_path: Path) -> None:
    snap = _pg_snap(tmp_path)
    rt_tmp = tmp_path / "rt-tmp"
    rt_tmp.mkdir()
    script = r"""
source "$1"
RT_TMP="$3"
docker() {
  case "$1" in
    run) echo "throwaway-id" ;;
    logs) echo "PostgreSQL init process complete" ;;
    inspect) return 1 ;;
    ps) return 0 ;;
    rm) return 0 ;;
    exec)
      shift
      [[ "$1" == "-i" ]] && shift
      shift
      if [[ "$1" == "pg_isready" ]]; then return 0; fi
      if [[ "$*" == *"show server_version"* ]]; then echo "16.14"; return 0; fi
      if [[ "$*" == *"pg_restore"* ]]; then cat >/dev/null; return 0; fi
      if [[ "$*" == *"psql"* ]]; then
        cat >/dev/null
        printf 'public.entries\t42\n'
        return 0
      fi
      ;;
  esac
}
rt_postgres "$2" weal
echo "fails=$RT_FAILS"
"""
    r = subprocess.run(
        ["bash", "-c", script, "rt-pg-test", SCRIPT, snap, rt_tmp],
        check=False,
        capture_output=True,
        text=True,
    )
    assert "fails=1" in r.stdout, r.stderr
    assert "postgres weal: live container astra-weal-postgres is not running" in r.stderr
