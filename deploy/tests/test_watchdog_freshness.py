"""The watchdog's freshness checks (alert-notify.sh): backup snapshot age, restore-test age and
entity.kdl drift, run against a scratch backup root and lock dir. Nothing pages (ALERT_DRY_RUN).
"""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "systemd" / "alert-notify.sh"


def _check(tmp_path: Path, fn: str, **env: str) -> subprocess.CompletedProcess[str]:
    """Source the alerter (its `test` command only logs under dry-run), then call one check."""
    base = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("ASTRA_", "WATCHDOG_", "XDG_STATE_HOME"))
    }
    locks = tmp_path / "locks"
    locks.mkdir(exist_ok=True)
    full = {
        **base,
        "ALERT_DRY_RUN": "1",
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "ASTRA_BACKUP_ROOT": str(tmp_path / "backups"),
        "GIT_PUBLISH_LOCK": str(locks / "git-publish.lock"),
        "HOST_TOOLING_LOCK": str(locks / "host-tooling.lock"),
        **env,
    }
    return subprocess.run(
        ["bash", "-c", f'source "$0" test 2>/dev/null; {fn}', str(SCRIPT)],
        check=False,
        capture_output=True,
        text=True,
        env=full,
    )


def _snapshot(root: Path, age: timedelta, *, manifest: bool = True) -> str:
    name = (datetime.now(UTC) - age).strftime("%Y-%m-%dT%H%M%SZ")
    d = root / name
    d.mkdir(parents=True)
    if manifest:
        (d / "manifest.json").write_text("{}")
    return name


def test_backup_age_fails_without_any_snapshot(tmp_path: Path) -> None:
    r = _check(tmp_path, "check_backup_age")
    assert r.returncode == 1
    assert "no complete backup snapshot" in r.stdout


def test_backup_age_passes_for_a_fresh_snapshot(tmp_path: Path) -> None:
    _snapshot(tmp_path / "backups", timedelta(hours=40))
    _snapshot(tmp_path / "backups", timedelta(hours=2))
    assert _check(tmp_path, "check_backup_age").returncode == 0


def test_backup_age_fails_for_a_stale_snapshot_and_ignores_incomplete_ones(tmp_path: Path) -> None:
    name = _snapshot(tmp_path / "backups", timedelta(hours=40))
    _snapshot(tmp_path / "backups", timedelta(hours=1), manifest=False)
    r = _check(tmp_path, "check_backup_age")
    assert r.returncode == 1
    assert f"{name} is 40h old (limit 36h)" in r.stdout


def _stamp(root: Path, age: timedelta) -> None:
    root.mkdir(parents=True, exist_ok=True)
    epoch = int(time.time() - age.total_seconds())
    (root / ".restore-test-pass.json").write_text(
        json.dumps({"snapshot": "2026-10-20T073000Z", "finished_epoch": epoch})
    )


def test_restore_test_age_fails_when_it_never_passed(tmp_path: Path) -> None:
    r = _check(tmp_path, "check_restore_test_age")
    assert r.returncode == 1
    assert "never passed" in r.stdout


@pytest.mark.parametrize(("days", "rc"), [(3, 0), (10, 1)])
def test_restore_test_age_limit(tmp_path: Path, days: int, rc: int) -> None:
    _stamp(tmp_path / "backups", timedelta(days=days))
    r = _check(tmp_path, "check_restore_test_age")
    assert r.returncode == rc
    if rc:
        assert "is 10 days old (limit 9)" in r.stdout


@pytest.mark.parametrize(
    ("cmd", "rc", "text"),
    [
        ("exit 0", 0, ""),
        ("echo 'DRIFT: entity.kdl is stale' >&2; exit 1", 1, "has drifted from a fresh seed"),
        ("echo boom; exit 3", 1, "could not run (exit 3): boom"),
    ],
)
def test_entity_drift(tmp_path: Path, cmd: str, rc: int, text: str) -> None:
    r = _check(tmp_path, "check_entity_drift", WATCHDOG_ENTITY_CHECK_CMD=cmd)
    assert r.returncode == rc
    assert text in r.stdout


def test_entity_drift_skips_while_a_publisher_holds_the_lock(tmp_path: Path) -> None:
    (tmp_path / "locks").mkdir()
    with (tmp_path / "locks" / "git-publish.lock").open("w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        r = _check(tmp_path, "check_entity_drift", WATCHDOG_ENTITY_CHECK_CMD="exit 1")
    assert r.returncode == 2
    assert "holds the git-publish" in r.stdout


@pytest.mark.parametrize(
    ("cmd", "rc", "text"),
    [
        ("echo '  same     a'; exit 0", 0, ""),
        (
            "printf '  same     a\\n  update   b (id)\\n  live only c (no file)\\n'; exit 1",
            1,
            "differ from deploy/signoz/rules in git — update   b (id);live only c (no file).",
        ),
        ("echo 'cannot compare: SigNoz down'; exit 2", 2, "could not run (exit 2): cannot compare"),
        ("exit 124", 2, "could not run (exit 124)"),
    ],
)
def test_signoz_rules_drift(tmp_path: Path, cmd: str, rc: int, text: str) -> None:
    r = _check(tmp_path, "check_signoz_rules", WATCHDOG_RULES_CHECK_CMD=cmd)
    assert r.returncode == rc
    assert text in r.stdout


def test_signoz_rules_without_a_key_skip_silently_and_log_once_a_day(tmp_path: Path) -> None:
    env = {"WATCHDOG_RULES_CHECK_CMD": "exit 3", "WATCHDOG_RULES_UNREACHABLE_TICKS": "2"}
    runs = [_check(tmp_path, "check_signoz_rules", **env) for _ in range(3)]
    assert [r.returncode for r in runs] == [3, 3, 3]  # never 1: no page, however long
    assert all(r.stdout == "" for r in runs)
    assert ["no signoz_api_key" in r.stderr for r in runs] == [True, False, False]


def test_signoz_rules_unreachable_pages_only_when_it_persists(tmp_path: Path) -> None:
    env = {"WATCHDOG_RULES_CHECK_CMD": "echo down; exit 2", "WATCHDOG_RULES_UNREACHABLE_TICKS": "3"}
    assert [_check(tmp_path, "check_signoz_rules", **env).returncode for _ in range(3)] == [2, 2, 1]
    assert "failed 4 ticks in a row" in _check(tmp_path, "check_signoz_rules", **env).stdout
    assert _check(tmp_path, "check_signoz_rules", WATCHDOG_RULES_CHECK_CMD="exit 0").returncode == 0
    assert _check(tmp_path, "check_signoz_rules", **env).returncode == 2  # the count restarted


@pytest.mark.parametrize(
    ("payload", "rc", "text"),
    [
        ('{"Status":"running","Stop":false,"Periodic":{"Enabled":true}}', 0, ""),
        ('{"Status":"dead","Stop":false,"Periodic":{"Enabled":true}}', 1, "status 'dead'"),
        ('{"Status":"running","Stop":true,"Periodic":{"Enabled":true}}', 1, "is stopped"),
        ('{"Status":"running","Stop":false,"Periodic":{"Enabled":false}}', 1, "not enabled"),
    ],
)
def test_check_nomad_periodic(tmp_path: Path, payload: str, rc: int, text: str) -> None:
    r = _check(
        tmp_path,
        "check_nomad_periodic astra-metrics",
        WATCHDOG_NOMAD_JOB_CMD=f"printf '%s' '{payload}'",
    )
    assert r.returncode == rc
    assert text in r.stdout


def test_nomad_periodic_wrapper_skips_on_lock_and_alerts_on_failure(tmp_path: Path) -> None:
    wrapper = Path(__file__).resolve().parents[1] / "nomad-periodic-run.sh"
    lock = tmp_path / "backfill.lock"
    lock.write_text("")
    env = {
        **os.environ,
        "ALERT_DRY_RUN": "1",
        "XDG_STATE_HOME": str(tmp_path / "state"),
    }
    skipped = subprocess.run(
        [str(wrapper), "--job", "linguist-commit", "--skip-if-lock", str(lock), "--", "false"],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert skipped.returncode == 0
    assert "skipping because" in skipped.stdout

    failed = subprocess.run(
        [str(wrapper), "--job", "craig-sync", "--", "bash", "-c", "echo boom >&2; exit 7"],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert failed.returncode == 7
    assert "boom" in failed.stdout
    assert "astra job FAILED" in failed.stderr
    state_file = tmp_path / "state" / "astra-watchdog" / "failure-craig-sync.state"
    assert state_file.is_file()

    recovered = subprocess.run(
        [str(wrapper), "--job", "craig-sync", "--", "true"],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert recovered.returncode == 0
    assert not state_file.exists()


def test_webhook_prefers_openbao_rendered_file_over_sops(tmp_path: Path) -> None:
    wh = tmp_path / "alert-webhook.url"
    wh.write_text("https://discord.example/api/webhooks/123/abc\n", encoding="utf-8")
    r = _check(tmp_path, "webhook", ALERT_DISCORD_WEBHOOK_FILE=str(wh))
    assert r.returncode == 0
    assert r.stdout == "https://discord.example/api/webhooks/123/abc"
