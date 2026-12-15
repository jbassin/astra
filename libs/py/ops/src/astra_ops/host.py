"""Host installs: the systemd user units, the watchdog's sudoers drop-ins and the Foundry
module fallback (moved from the justfile).

**units-install [GROUP...]** links each group's units (``deploy/systemd/units.txt``; no group =
all of them) from the deploy checkout into ``~/.config/systemd/user``, runs daemon-reload,
then enables (``--now``) the group's timer and path units. Idempotent: a unit already linked
to the same file is left alone; a regular-file copy from the old ``cp`` installs (which
``systemctl link`` refuses to overwrite) or a link into another tree is removed first. The
units' files change whenever a deploy checks out a new commit: re-run this (or daemon-reload)
after a deploy that edits a unit, or systemd keeps running the old one. While a heartwood
backfill runs (its ``backfill.lock`` exists or ``heartwood-backfill.service`` is active) it
refuses, exit 1, any selection that includes ``linguist-commit`` or ``heartwood-request`` (the
no-group default does): enabling them would re-arm the units the backfill paused. Lingering
(``loginctl enable-linger``) lets the timers run without a login; it is already on.

**alert-sudoers-install** is a one-time ROOT step: it installs the NOPASSWD sudoers drop-ins
the watchdog's auto-remediations need (``astra-gdrive``: restart gdrive.service when the Drive
mount vanishes; ``astra-ethtool``: retrain or renegotiate a frame-corrupting NIC link). Each file
passes ``visudo -c`` before it is installed, so a bad file can never lock sudo. The check
afterwards is non-destructive (``sudo -n -l <cmd>`` never runs the command).

**portal-module-install** is the file-drop FALLBACK for the Foundry module (the primary install path
is the Manifest URL, which Foundry fetches itself): build the module, then copy module.json and
dist/main.js into ``/data/Data/modules/portal/`` inside the Foundry container
(``FOUNDRY_CONTAINER``, default ``foundry_faerrin``). The copy goes through the Docker daemon
(``docker cp``, which writes as root), so the operator needs no sudo even though Foundry has left
that directory root-owned. It then hands the directory to the owner of ``Data/modules`` (the
container's Foundry user), so Foundry's own Manifest-URL update can overwrite it again.

**arms-module-install** does the same for the ik-arms module (``apps/portal/arms``, installed
as ``/data/Data/modules/ik-arms/``), which has no Manifest URL.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from .backfill import UNIT as BACKFILL_UNIT
from .backfill import heartwood_dir
from .context import Ctx, Fail, Runner, deploy

#: Printed after a group installs (what the old install recipes printed).
NOTES = {
    "alert": [
        "smoke-test a Discord page with: {deploy_root}/deploy/systemd/alert-notify.sh test",
        "one-time root step for vanished-mount auto-remediation: just alert-sudoers-install",
    ],
}
#: Groups that need the data root's dirs first (heartwood-request.path watches one).
NEEDS_DATA_DIRS = frozenset({"heartwood-request"})
#: Groups whose timer and path units a running heartwood backfill has stopped on purpose;
#: installing them (`enable --now`) would re-arm them under it.
BACKFILL_PAUSED = frozenset({"linguist-commit", "heartwood-request"})

SUDOERS = ("astra-gdrive", "astra-ethtool")
SUDO_CHECKS = (
    (["/usr/bin/systemctl", "restart", "gdrive.service"], "gdrive restart"),
    (["/usr/sbin/ethtool", "-r", "enp4s0"], "NIC retrain"),
    (
        ["/usr/sbin/ethtool", "-s", "enp4s0", "advertise", "0x008"],
        "NIC 100FD fallback — watchdog can now self-heal the link",
    ),
)

DEFAULT_FOUNDRY_CONTAINER = "foundry_faerrin"
#: Foundry's module tree inside its container (the host's foundry data dir is mounted at /data).
FOUNDRY_MODULES = "/data/Data/modules"


def unit_groups(repo_root: Path) -> dict[str, list[str]]:
    """``deploy/systemd/units.txt``: group -> units, in file order."""
    groups: dict[str, list[str]] = {}
    for line in (repo_root / "deploy" / "systemd" / "units.txt").read_text().splitlines():
        words = line.split()
        if words and not words[0].startswith("#"):
            groups[words[0]] = words[1:]
    return groups


def systemctl(*args: str) -> list[str]:
    return ["systemctl", "--user", *args]


def unit_link(ctx: Ctx, units: list[str]) -> None:
    """Link ``units`` from the deploy checkout, then daemon-reload (module docstring)."""
    unit_dir = ctx.home / ".config" / "systemd" / "user"
    unit_dir.mkdir(parents=True, exist_ok=True)
    for name in units:
        src = ctx.deploy_root / "deploy" / "systemd" / name
        dst = unit_dir / name
        if not src.is_file():
            ctx.err(f"unit-link: {src} missing — deploy a commit that has it first (just deploy)")
            raise Fail(1)
        if dst.is_symlink() and str(dst.readlink()) == str(src):
            continue
        if dst.is_symlink() or dst.exists():
            dst.unlink()
            ctx.out(f"unit-link: replaced old {dst}")
        ctx.check(systemctl("link", str(src)))
    ctx.check(systemctl("daemon-reload"))


def install_group(ctx: Ctx, group: str, units: list[str]) -> None:
    if group in NEEDS_DATA_DIRS:
        rc = deploy(ctx, "--init-artifacts")  # `just artifacts-init`
        if rc != 0:
            raise Fail(rc)
    unit_link(ctx, units)
    timers = [u for u in units if u.endswith(".timer")]
    triggers = [u for u in units if u.endswith((".timer", ".path"))]
    if triggers:
        ctx.check(systemctl("enable", "--now", *triggers))
    ctx.out(f"units-install {group}: linked {' '.join(units)}")
    if timers:
        ctx.out("timer schedule:")
        ctx.check(systemctl("list-timers", *timers, "--no-pager"))
    for path_unit in (u for u in units if u.endswith(".path")):
        ctx.out(f"path unit {path_unit}: {ctx.output(systemctl('is-active', path_unit))}")
    for note in NOTES.get(group, []):
        ctx.out(note.format(deploy_root=ctx.deploy_root))


def backfill_running(ctx: Ctx) -> str:
    """Why a heartwood backfill counts as running ("" when it does not): its watchdog lock
    file exists, or its transient unit is active."""
    lock = heartwood_dir(ctx) / "backfill.lock"
    if lock.exists():
        return f"{lock} exists"
    if ctx.run(systemctl("is-active", "--quiet", f"{BACKFILL_UNIT}.service")) == 0:
        return f"{BACKFILL_UNIT}.service is active"
    return ""


def units_install(ctx: Ctx, args: list[str]) -> int:
    groups = unit_groups(ctx.repo_root)
    unknown = [g for g in args if g not in groups]
    if unknown:
        ctx.err(f"units-install: unknown group(s) {' '.join(unknown)} (groups: {' '.join(groups)})")
        return 64
    selected = args or list(groups)
    paused = [g for g in selected if g in BACKFILL_PAUSED]
    if paused and (why := backfill_running(ctx)):
        ctx.err(
            f"units-install: refusing — a heartwood backfill is running ({why}). Installing "
            f"{' '.join(paused)} would re-arm the units it paused. Nothing done. Let it finish "
            "(or stop it: systemctl --user stop heartwood-backfill; after a hard kill: just "
            "heartwood-backfill-reset), or name only other groups."
        )
        return 1
    for group in selected:
        install_group(ctx, group, groups[group])
    return 0


def alert_sudoers_install(ctx: Ctx) -> int:
    """Install and check the watchdog's sudoers drop-ins (module docstring). Exit 1 when a
    check shows a command is still not allowed without a password."""
    for name in SUDOERS:
        src = f"deploy/systemd/sudoers.d/{name}"
        ctx.check(["sudo", "visudo", "-cf", src])  # syntax-check BEFORE touching /etc
        dst = f"/etc/sudoers.d/{name}"
        ctx.check(["sudo", "install", "-o", "root", "-g", "root", "-m", "0440", src, dst])
        ctx.out(f"installed /etc/sudoers.d/{name}")
    ctx.out("verifying passwordless commands are allowed:")
    failed = 0
    for cmd, label in SUDO_CHECKS:
        if ctx.run(["sudo", "-n", "-l", *cmd], out="null") == 0:
            ctx.out(f"  OK — {label}")
        else:
            ctx.err(f"  NOT allowed — {' '.join(cmd)}")
            failed += 1
    return 1 if failed else 0


def portal_module_install(ctx: Ctx) -> int:
    """Build the Foundry module and copy it into the Foundry container (module docstring).
    Foundry re-reads module.json on the next world launch or module refresh."""
    return _foundry_module_install(
        ctx, "portal-module-install", "@astra/portal-module", "module", "portal"
    )


def arms_module_install(ctx: Ctx) -> int:
    """Build the ik-arms Foundry module (apps/portal/arms) and copy it into the Foundry
    container the same way. It has no Manifest URL, so this is its only install path; Foundry
    lists a new module only after the world is relaunched from setup."""
    return _foundry_module_install(
        ctx, "arms-module-install", "@astra/portal-arms", "arms", "ik-arms"
    )


def _resolve_foundry_container(ctx: Ctx) -> str:
    env = os.environ.get("FOUNDRY_CONTAINER")
    if env:
        return env
    if type(ctx.runner) is Runner:
        try:
            proc = subprocess.run(
                [
                    "docker",
                    "ps",
                    "-q",
                    "--filter",
                    "status=running",
                    "--filter",
                    "label=astra.service=foundry_faerrin",
                ],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            cid = (
                proc.stdout.strip().splitlines()[0]
                if proc.returncode == 0 and proc.stdout.strip()
                else ""
            )
            if cid:
                return cid
        except (OSError, subprocess.TimeoutExpired):
            pass
    return DEFAULT_FOUNDRY_CONTAINER


def _foundry_module_install(ctx: Ctx, command: str, package: str, part: str, module_id: str) -> int:
    """Build pnpm ``package`` (``apps/portal/<part>``) and drop its module.json and dist/main.js
    into ``Data/modules/<module_id>`` in the Foundry container."""
    ctx.check(["pnpm", "--filter", package, "build"])
    container = _resolve_foundry_container(ctx)
    dest = f"{FOUNDRY_MODULES}/{module_id}"
    module = ctx.repo_root / "apps" / "portal" / part
    for name in ("module.json", "dist/main.js"):
        if not (module / name).is_file():
            ctx.err(f"{command}: the build did not produce {module / name}")
            return 1
    as_root = ["docker", "exec", "--user", "0", container]
    ctx.check([*as_root, "mkdir", "-p", f"{dest}/dist"])
    for name in ("module.json", "dist/main.js"):
        ctx.check(["docker", "cp", str(module / name), f"{container}:{dest}/{name}"])
    # Hand the copy to whoever owns Data/modules (Foundry's own user), not root.
    chown = f'chown -R "$(stat -c %u:%g {FOUNDRY_MODULES})" {dest}'
    ctx.check([*as_root, "sh", "-c", chown])
    ctx.out(f"installed {module_id} module -> {container}:{dest} (refresh Foundry to load it)")
    return 0
