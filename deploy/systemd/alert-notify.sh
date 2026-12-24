#!/usr/bin/env bash
# astra stack alerting — posts to the Discord ops channel. Two callers:
#   - host systemd `OnFailure=` handlers (Class C: craig-sync / linguist-commit unit
#     failures, which emit ZERO telemetry — SigNoz never sees them);
#   - the astra-watchdog.timer (Class B: liveness — Drive FUSE mount responsive + the
#     pipeline timers active & armed; a wedged FUSE mount is auto-remediated, see
#     remediate_mount below; plus freshness — the newest backup snapshot, the last passing
#     restore test, and the live entity.kdl against a fresh seed; and drift between the
#     live SigNoz alert rules and deploy/signoz/rules).
# Deliberately curls Discord DIRECTLY (not via SigNoz/the collector) so a paging path
# survives even when SigNoz itself is down. The webhook is decrypted from SOPS at runtime
# — never baked into a unit, an image, or the environment.
#
# NB: `set -u` + pipefail but deliberately NO `-e`. An alerter must never abort half-way
# and silently swallow the page; every step degrades gracefully and logs to stderr (the
# journal) instead of exiting.
set -uo pipefail

# Two roots: CODE_ROOT is the checkout this script runs from (the deploy checkout,
# /ruby/data/astra-deploy, when the units run it), used for the committed SOPS file;
# DATA_ROOT is the one data root where all live state lives (config.kdl data.root; the same
# ASTRA_DATA_ROOT variable overrides both).
CODE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"
DATA_ROOT="${ASTRA_DATA_ROOT:-/ruby/data/astra-state}"
OPENBAO_CREDS="${ASTRA_OPENBAO_CREDS:-$HOME/.config/astra/openbao-read.json}"
HOST="$(hostname 2>/dev/null || echo host)"
STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/astra-watchdog"

# The pipeline's front door (same default + override as `just craig-sync`).
DRIVE_MOUNT="${CRAIG_DROP_DIR:-/ruby/data/home/drive/Craig}"
# The uplink NIC (the 2026-08-10 incident: a marginal gigabit cable corrupted frames —
# 20% LAN loss, rx_crc_errors +75/s — presenting as bulk-transfer stalls while small
# requests squeaked through on TCP retransmits).
NIC_IFACE="${WATCHDOG_NIC_IFACE:-enp4s0}"
# Timers whose health == the pipeline is armed. (The watchdog can't meaningfully check
# its OWN timer — if that died, this script wouldn't be running.)
WATCHED_TIMERS=(craig-sync.timer linguist-commit.timer heartwood-request.timer
  astra-backup.timer astra-restore-test.timer astra-metrics.timer astra-vellum-parity.timer)
# Nomad periodic batch jobs watched when ASTRA_PERIODIC_RUNTIME=nomad (or running inside a
# Nomad allocation). Mirrors WATCHED_TIMERS plus astra-smoke.
WATCHED_NOMAD_PERIODIC=(craig-sync linguist-commit heartwood-request
  astra-backup astra-restore-test astra-metrics astra-smoke astra-vellum-parity)
# Event-driven path units: a .path unit has no next-elapse, so check_timer would call
# it "not armed" — these get check_path_unit (is-active only).
WATCHED_PATHS=(linguist-commit.path heartwood-request.path)
# Runtime selection for periodic schedule checks: `nomad` when running under Nomad
# (NOMAD_ALLOC_ID set) or explicitly requested via ASTRA_PERIODIC_RUNTIME=nomad, else `systemd`.
PERIODIC_RUNTIME="${ASTRA_PERIODIC_RUNTIME:-}"
if [ -z "$PERIODIC_RUNTIME" ]; then
  if [ -n "${NOMAD_ALLOC_ID:-}" ]; then PERIODIC_RUNTIME=nomad
  else PERIODIC_RUNTIME=systemd; fi
fi
NOMAD_NAMESPACE="${ASTRA_NOMAD_NAMESPACE:-astra}"
# `just heartwood-backfill` deliberately stops linguist-commit.{timer,path} for
# the whole run and holds this lock; while it exists the checks of every unit it stops
# (BACKFILL_SUPPRESSED) are skipped (journal-only), so a planned suppression never pages. A hard-killed backfill
# leaves the lock behind: `just heartwood-backfill-reset` re-arms the units + removes it.
# (= config.kdl heartwood.artifacts-path + /backfill.lock)
HEARTWOOD_BACKFILL_LOCK="${HEARTWOOD_BACKFILL_LOCK:-$DATA_ROOT/heartwood/backfill.lock}"
BACKFILL_SUPPRESSED=" linguist-commit.timer linguist-commit.path heartwood-request.timer heartwood-request.path linguist-commit heartwood-request "

# Confirmation window. The watchdog runs on *:0/15 — the SAME wall-clock ticks the watched
# timers fire on (craig-sync *:0/5, linguist-commit hourly). So a naive single sample
# routinely catches a timer mid-fire, when systemd legitimately reports no next-elapse
# ('Trigger: n/a') until the triggered run finishes, or momentarily re-arming. Those blips
# clear in ~1s; a genuine wedge/disarm persists for minutes. We re-probe a bad reading a
# few times over a short window and only page if it stays bad across ALL of them.
# Freshness checks. The backup runs nightly at 03:30, so a newest snapshot older
# than 36 h means at least one night was missed. The restore test runs weekly, so its last pass
# may be 7 days old; 9 days leaves room for one late run. Both read the same BACKUP_ROOT as
# astra-backup.sh, which writes the restore-test stamp only on a PASS.
BACKUP_ROOT="${ASTRA_BACKUP_ROOT:-/ruby/data/plex/data/astra-backups}"
BACKUP_MAX_AGE_H="${WATCHDOG_BACKUP_MAX_AGE_H:-36}"
RESTORE_TEST_STAMP="$BACKUP_ROOT/.restore-test-pass.json"
RESTORE_TEST_MAX_AGE_D="${WATCHDOG_RESTORE_TEST_MAX_AGE_D:-9}"
# Entity drift: `astra-ontology-entity-seed --check` in this checkout, read-only against the
# astra-data clone's entity/entity.kdl. It runs under a shared git-publish lock (so a publisher
# is never mid-write) and a shared host-tooling lock (so a deploy never swaps the venv under it).
UV_BIN="${UV_BIN:-$HOME/.local/bin/uv}"
GIT_PUBLISH_LOCK="${GIT_PUBLISH_LOCK:-$DATA_ROOT/locks/git-publish.lock}"
HOST_TOOLING_LOCK="${HOST_TOOLING_LOCK:-$DATA_ROOT/locks/host-tooling.lock}"
# WATCHDOG_ENTITY_CHECK_CMD replaces the seed command (tests only).
ENTITY_CHECK_CMD="${WATCHDOG_ENTITY_CHECK_CMD:-}"
# SigNoz rule drift: `astra-ops signoz-rules-check`, read-only against the SigNoz
# API with ops.signoz-api-key from SOPS. WATCHDOG_RULES_CHECK_CMD replaces it (tests only).
RULES_CHECK_CMD="${WATCHDOG_RULES_CHECK_CMD:-}"

CONFIRM_TRIES="${WATCHDOG_CONFIRM_TRIES:-3}"
CONFIRM_GAP_S="${WATCHDOG_CONFIRM_GAP_S:-5}"

# Wedged-mount auto-remediation (the 2026-07-08 incident, automated): the ocamlfuse
# daemon wedged/died leaving the kernel FUSE connection holding 130 unanswered requests,
# so every toucher of the mount piled up in uninterruptible D state for hours. The manual
# fix that worked: abort the kernel connection (fails all pending requests, frees the
# D-state waiters), lazy-unmount the corpse, and let gdrive.service (system scope,
# Restart=always — the abort kills the daemon's /dev/fuse read, systemd respawns it)
# remount. Debounced so a systematically-broken mount doesn't get abort-thrashed every
# 15-min tick; WATCHDOG_REMEDIATE=0 disables the whole path (detect-and-page only).
REMEDIATE_DEBOUNCE_S="${WATCHDOG_REMEDIATE_DEBOUNCE_S:-3600}"
REMOUNT_WAIT_S="${WATCHDOG_REMOUNT_WAIT_S:-45}"

# The VANISHED-mount case (2026-07-20) is a DIFFERENT failure than the wedge above: the
# ocamlfuse daemon stays alive but its FUSE mount detaches, so it drops out of mountinfo
# entirely. Restart=always never fires (the process never died) and the abort/unmount path
# has nothing to target (no connection, no mountpoint) — it sat page-only for days. The fix
# is to force gdrive.service to re-establish the mount. `systemctl restart` on this
# system-scope unit needs root, so the primary path is a narrowly-scoped NOPASSWD sudoers
# drop-in (deploy/systemd/sudoers.d/astra-gdrive → `just alert-sudoers-install`, a one-time
# root step); the fallback signals the live daemon by MainPID (a same-uid kill the watchdog
# CAN send unprivileged → Restart=always respawns it), so the common alive-daemon case
# self-heals even before that rule is installed.
GDRIVE_UNIT="${WATCHDOG_GDRIVE_UNIT:-gdrive.service}"

# Class C `failure` debounce window. A wedged host dependency (e.g. the Drive FUSE mount)
# makes a 5-min timer's unit fail every tick forever — 610 pages in the incident that
# prompted this. Unlike transition() below, a persistent hard failure never "changes
# state" (it's bad->bad every tick), so the edge-trigger debounce doesn't help here; instead
# we page once, then suppress repeats of the SAME unit for this many seconds, then re-page
# once (with the accumulated count) if it's still failing.
FAILURE_DEBOUNCE_S="${FAILURE_DEBOUNCE_S:-3600}"

log() { echo "alert-notify: $*" >&2; }

# Resolve the Discord webhook URL. Prefers OpenBao-injected file/env when running under
# Nomad (ALERT_DISCORD_WEBHOOK_FILE rendered by Nomad vault template, or
# ALERT_DISCORD_WEBHOOK_URL), falling back to OpenBao AppRole login via
# ~/.config/astra/openbao-read.json for manual/systemd-path runs. Never echoed.
webhook() {
  if [ -n "${ALERT_DISCORD_WEBHOOK_FILE:-}" ] && [ -r "$ALERT_DISCORD_WEBHOOK_FILE" ]; then
    tr -d '[:space:]' <"$ALERT_DISCORD_WEBHOOK_FILE"
    return 0
  fi
  if [ -n "${ALERT_DISCORD_WEBHOOK_URL:-}" ]; then
    printf '%s' "$ALERT_DISCORD_WEBHOOK_URL"
    return 0
  fi
  [ -r "$OPENBAO_CREDS" ] || return 1
  local addr tok
  addr="$(jq -r '.addr // "http://127.0.0.1:8200"' "$OPENBAO_CREDS" 2>/dev/null)"
  addr="${addr%/}"
  tok="$(jq -r '.token // empty' "$OPENBAO_CREDS" 2>/dev/null)"
  if [ -z "$tok" ]; then
    tok="$(curl -fsS --max-time 10 -X POST -H 'Content-Type: application/json' \
      -d @"$OPENBAO_CREDS" "${addr}/v1/auth/approle/login" 2>/dev/null | jq -r '.auth.client_token // empty')"
  fi
  [ -n "$tok" ] || return 1
  curl -fsS --max-time 10 -H "X-Vault-Token: $tok" \
    "${addr}/v1/secret/data/astra/shared/alerts" 2>/dev/null \
    | jq -r '.data.data.alert_discord_webhook_url // empty'
}

# Bound a mount access WITHOUT ever `wait`-ing on it — a process blocked on a wedged FUSE
# mount sits in uninterruptible D state, so `timeout`/SIGKILL can't reap it and would hang
# us too. Poll with `kill -0` (never touches the mount); on timeout abandon the child and
# return non-zero. (Lifted verbatim from `just craig-sync`.)
run_bounded() {
  local limit="$1"; shift
  "$@" & local pid=$! waited=0
  while kill -0 "$pid" 2>/dev/null; do
    if [ "$waited" -ge "$limit" ]; then
      kill -KILL "$pid" 2>/dev/null || true   # best-effort; D-state ignores it, fine
      return 124
    fi
    sleep 1; waited=$((waited + 1))
  done
  wait "$pid"
}

# POST a Discord message. $1 = content (truncated < the 2000-char hard cap, margin kept).
# ALERT_DRY_RUN=1 prints the message to stderr instead of decrypting + curling Discord —
# lets the watchdog/transition logic be exercised without paging or touching the secret.
post() {
  local content="$1" url payload
  content="${content:0:1900}"
  if [ "${ALERT_DRY_RUN:-}" = "1" ]; then log "[dry-run] would post: ${content%%$'\n'*}"; return 0; fi
  url="$(webhook)"
  if [ -z "$url" ]; then log "ERROR: could not decrypt webhook — cannot page"; return 1; fi
  payload="$(jq -nc --arg u "astra-alert ($HOST)" --arg c "$content" '{username:$u, content:$c}')"
  if curl -fsS -m 15 -X POST -H 'Content-Type: application/json' -d "$payload" "$url" >/dev/null; then
    log "posted to Discord"
  else
    log "ERROR: curl to Discord failed"   # never fatal — already failing if we got here
  fi
}

# Debounced state transition. Alerts only on ok->bad and bad->ok (a 15-min timer must not
# re-page every tick). First-ever run: prev defaults to ok, so a healthy first run is
# silent and a broken first run pages once.
transition() {
  local key="$1" status="$2" msg="$3" prev="ok"
  local f="$STATE_DIR/$key.state"
  mkdir -p "$STATE_DIR"
  [ -f "$f" ] && prev="$(cat "$f" 2>/dev/null || echo ok)"
  if [ "$status" != "$prev" ]; then
    if [ "$status" = "bad" ]; then post "🔴 **astra watchdog** — $msg"
    else post "🟢 **astra watchdog recovered** — $msg"; fi
  fi
  printf '%s' "$status" >"$f"
}

# Debounced page decision for a Class C `failure` event (per unit). State is 3 lines —
# first_ts / last_page_ts / count — in `$STATE_DIR/failure-<unit>.state` (same dotted-key
# idiom as transition()'s `$key.state`). First-ever failure: no file, pages immediately.
# Repeat failures within FAILURE_DEBOUNCE_S of the last page: suppressed (journal-only).
# Once the window elapses with the unit still failing: pages again, count included.
# Echoes the running count on stdout when it decides to page; returns 1 (nothing echoed,
# already logged) when suppressed — caller gates the actual post() on the return code.
failure_gate() {
  local unit="$1" f now first_ts last_ts count elapsed page=1
  f="$STATE_DIR/failure-$unit.state"
  mkdir -p "$STATE_DIR"
  now="$(date +%s)"
  first_ts="$now" last_ts="$now" count=1
  if [ -f "$f" ]; then
    { read -r first_ts; read -r last_ts; read -r count; } <"$f" 2>/dev/null
    first_ts="${first_ts:-$now}"; last_ts="${last_ts:-$now}"; count="${count:-0}"
    count=$((count + 1))
    elapsed=$((now - last_ts))
    if [ "$elapsed" -lt "$FAILURE_DEBOUNCE_S" ]; then
      page=0
    else
      last_ts="$now"
    fi
  fi
  printf '%s\n%s\n%s\n' "$first_ts" "$last_ts" "$count" >"$f"
  if [ "$page" -eq 0 ]; then
    log "suppressed repeat failure page for $unit ($count failures since first page)"
    return 1
  fi
  printf '%s' "$count"
}

# Class C recovery cleanup, run every watchdog tick (15 min): a failure-debounce state file
# whose unit is no longer failed means the incident resolved — drop the state so a FUTURE,
# unrelated failure of the same unit pages immediately instead of inheriting the old
# window. Silent on purpose: Class B's transition() already announces recoveries for the
# checks it owns; this is just clearing stale debounce bookkeeping, not a health signal.
clear_recovered_failures() {
  local f unit
  for f in "$STATE_DIR"/failure-*.state; do
    [ -e "$f" ] || continue
    unit="$(basename "$f")"; unit="${unit#failure-}"; unit="${unit%.state}"
    # Nomad periodic jobs clear their own failure-<job>.state on exit 0 in nomad-periodic-run.sh;
    # only systemd units are checked via `systemctl --user is-failed`.
    if [[ "$unit" == *.service ]]; then
      if [ "$(systemctl --user is-failed "$unit" 2>/dev/null)" != "failed" ]; then
        rm -f "$f"
      fi
    fi
  done
}

# --- liveness checks (each echoes a reason on failure, returns non-zero) ---

check_mount() {
  # A vanished mount is invisible to the responsiveness probe: `ls` on the bare (empty)
  # underlying directory succeeds instantly, so the 2026-07-13 incident — daemon alive but
  # mount gone — kept every signal green while ingest was blind and craig-sync nullglobbed
  # "0 new" forever. Require an actual fuse-fstype mount above DRIVE_MOUNT first (mountinfo
  # read — never stats the path, safe even when wedged).
  if [ -z "$(find_fuse_mount)" ]; then
    echo "no FUSE mount above '$DRIVE_MOUNT' — Drive is unmounted, pipeline ingest is blind (fix: sudo systemctl restart gdrive.service)"
    return 1
  fi
  # shellcheck disable=SC2016 # $1 expands in the inner bash, which gets the mount as its arg
  if run_bounded 20 bash -c 'ls "$1" >/dev/null 2>&1' _ "$DRIVE_MOUNT"; then return 0; fi
  echo "Drive mount '$DRIVE_MOUNT' unresponsive (>20s) — FUSE front door may be wedged (pipeline ingest stalled)"
  return 1
}

# Locate the FUSE mount serving DRIVE_MOUNT WITHOUT ever stat()ing the path (that's what
# hangs on a wedged mount) — /proc/self/mountinfo is safe to read. Prints "maj:min mountpoint"
# for the longest fuse-fstype mountpoint that is a path-prefix of DRIVE_MOUNT; the device
# MINOR is the kernel connection id under /sys/fs/fuse/connections/.
find_fuse_mount() {
  awk -v target="$DRIVE_MOUNT/" '
    { fstype=""
      for (i = 7; i < NF; i++) if ($i == "-") { fstype = $(i + 1); break }
      if (fstype ~ /^fuse/ && index(target, $5 "/") == 1 && length($5) > length(best_mp)) {
        best_mp = $5; best_dev = $3
      }
    }
    END { if (best_mp != "") print best_dev, best_mp }' /proc/self/mountinfo
}

# Force gdrive.service to re-establish a VANISHED mount (see the GDRIVE_UNIT note above).
# Echoes the method it used and returns 0 if it kicked a restart, 1 if it couldn't do
# anything. Does NOT wait for the mount — the caller polls mountinfo. Prefers a clean
# `systemctl restart` (also revives a fully-dead/inactive unit, which an unprivileged kill
# can't) via the NOPASSWD drop-in; falls back to signalling the live daemon's MainPID so
# the alive-but-mountless case self-heals without that rule.
restart_gdrive() {
  if run_bounded 30 sudo -n /usr/bin/systemctl restart "$GDRIVE_UNIT" >/dev/null 2>&1; then
    echo "sudo systemctl restart $GDRIVE_UNIT"; return 0
  fi
  local pid; pid="$(systemctl show "$GDRIVE_UNIT" -p MainPID --value 2>/dev/null)"
  if [ -n "$pid" ] && [ "$pid" != "0" ] && kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null || true
    echo "signalled $GDRIVE_UNIT MainPID $pid (Restart=always respawns it)"; return 0
  fi
  return 1
}

# Attempt to heal a wedged Drive FUSE mount. Echoes a human summary either way; returns 0
# only when the mount came back AND answers a bounded probe. Ordering matters: the abort
# is what frees existing D-state waiters and makes the daemon exit so Restart= respawns it;
# the lazy unmount just detaches the corpse so the fresh mount can take the mountpoint.
remediate_mount() {
  local f="$STATE_DIR/remediate-mount.ts" now last dev mp minor
  mkdir -p "$STATE_DIR"
  now="$(date +%s)"
  last="$(cat "$f" 2>/dev/null || echo 0)"
  if [ "${WATCHDOG_REMEDIATE:-1}" = "0" ]; then
    echo "disabled (WATCHDOG_REMEDIATE=0)"; return 1
  fi
  if [ $((now - last)) -lt "$REMEDIATE_DEBOUNCE_S" ]; then
    echo "already attempted $((now - last))s ago (debounce ${REMEDIATE_DEBOUNCE_S}s) — not retrying"
    return 1
  fi
  read -r dev mp <<<"$(find_fuse_mount)" || true
  if [ -z "${mp:-}" ]; then
    # VANISHED mount (daemon alive, mount gone from mountinfo): no connection to abort and
    # no mountpoint to unmount — force gdrive.service to remount instead.
    if [ "${ALERT_DRY_RUN:-}" = "1" ]; then
      echo "[dry-run] would force-restart $GDRIVE_UNIT (mount vanished from mountinfo)"; return 1
    fi
    printf '%s' "$now" >"$f"
    log "mount vanished from mountinfo — forcing $GDRIVE_UNIT restart"
    local how waited=0
    if ! how="$(restart_gdrive)"; then
      echo "mount vanished but could not restart $GDRIVE_UNIT (no passwordless sudo + no live daemon to signal) — run: sudo systemctl restart $GDRIVE_UNIT"
      return 1
    fi
    while [ "$waited" -lt "$REMOUNT_WAIT_S" ]; do
      [ -n "$(find_fuse_mount)" ] && break
      sleep 3; waited=$((waited + 3))
    done
    if [ -z "$(find_fuse_mount)" ]; then
      echo "$how, but no FUSE mount reappeared above '$DRIVE_MOUNT' in ${REMOUNT_WAIT_S}s — check $GDRIVE_UNIT"
      return 1
    fi
    # shellcheck disable=SC2016 # $1 expands in the inner bash, which gets the mount as its arg
    if run_bounded 20 bash -c 'ls "$1" >/dev/null 2>&1' _ "$DRIVE_MOUNT"; then
      echo "Drive mount had vanished (daemon alive, Restart= never fired); $how; remounted and '$DRIVE_MOUNT' answers again"
      return 0
    fi
    echo "$how; a mount reappeared but '$DRIVE_MOUNT' is still unresponsive"
    return 1
  fi
  minor="${dev#*:}"
  if [ "${ALERT_DRY_RUN:-}" = "1" ]; then
    echo "[dry-run] would abort FUSE conn $minor + lazy-unmount '$mp'"; return 1
  fi
  printf '%s' "$now" >"$f"
  log "remediating wedged FUSE mount '$mp' (conn $minor)"
  if [ -e "/sys/fs/fuse/connections/$minor/abort" ]; then
    echo 1 >"/sys/fs/fuse/connections/$minor/abort" 2>/dev/null \
      || log "WARN: could not write conn $minor abort (continuing)"
  fi
  run_bounded 15 fusermount -uz "$mp" >/dev/null 2>&1 \
    || log "WARN: fusermount -uz '$mp' failed (continuing)"
  # Wait for the respawned daemon's FRESH mount (a new device id at the same mountpoint).
  local waited=0 newdev=""
  while [ "$waited" -lt "$REMOUNT_WAIT_S" ]; do
    newdev="$(awk -v mp="$mp" '$5 == mp { dev = $3 } END { print dev }' /proc/self/mountinfo)"
    if [ -n "$newdev" ] && [ "$newdev" != "$dev" ]; then break; fi
    sleep 3; waited=$((waited + 3))
  done
  if [ -z "$newdev" ] || [ "$newdev" = "$dev" ]; then
    echo "aborted stale FUSE conn $minor + lazy-unmounted '$mp', but no fresh mount appeared in ${REMOUNT_WAIT_S}s — check gdrive.service (sudo systemctl restart gdrive.service)"
    return 1
  fi
  # shellcheck disable=SC2016 # $1 expands in the inner bash, which gets the mount as its arg
  if run_bounded 20 bash -c 'ls "$1" >/dev/null 2>&1' _ "$DRIVE_MOUNT"; then
    echo "aborted stale FUSE conn $minor (freed D-state waiters), lazy-unmounted '$mp'; gdrive.service remounted (conn ${newdev#*:}) and '$DRIVE_MOUNT' answers again"
    return 0
  fi
  echo "remounted (conn ${newdev#*:}) but '$DRIVE_MOUNT' is still unresponsive"
  return 1
}

# How long to wait for carrier after a forced renegotiation (a retrain blips ~2-3s).
NIC_RELINK_WAIT_S="${WATCHDOG_NIC_RELINK_WAIT_S:-20}"

nic_crc_now() { cat "/sys/class/net/$NIC_IFACE/statistics/rx_crc_errors" 2>/dev/null || echo 0; }

# NIC link integrity: page when the interface's rx CRC counter GREW since the previous
# tick — a healthy wired link stays at literally +0 for days, so any growth is physical
# corruption (cable/port/NIC). Reads /sys (no root, unlike `ethtool -S`). Counter-delta
# semantics: each call consumes the window by rewriting the baseline, so this must NOT
# be wrapped in confirm() (an immediate re-probe would always read +0 and mask a fault);
# run_watchdog calls it exactly once per tick. First-ever run seeds the baseline
# silently (the incident left ~1.5M historical errors on the counter).
check_nic() {
  local stats="/sys/class/net/$NIC_IFACE/statistics/rx_crc_errors"
  [ -r "$stats" ] || return 0   # interface gone/renamed — not this check's concern
  local f="$STATE_DIR/nic-crc.last" now prev delta speed
  now="$(nic_crc_now)"
  mkdir -p "$STATE_DIR"
  prev="$(cat "$f" 2>/dev/null || true)"
  printf '%s' "$now" >"$f"
  [ -n "$prev" ] || return 0
  delta=$((now - prev))
  [ "$delta" -le 0 ] && return 0
  speed="$(cat "/sys/class/net/$NIC_IFACE/speed" 2>/dev/null || echo '?')"
  echo "NIC $NIC_IFACE is corrupting frames: +$delta rx CRC errors since the last tick (total $now, link ${speed}Mb/s) — bad cable/port/NIC (stopgap: sudo ethtool -s $NIC_IFACE advertise 0x008 forces clean 100FD; fix: swap the cable/port)"
  return 1
}

# After a forced renegotiation: wait for carrier, then push ~36 KB of large pings at the
# default gateway and re-read the CRC counter — errors only accrue with inbound traffic,
# so an idle link proving "+0" proves nothing. Echoes the delta; returns 1 if the link
# never came back within NIC_RELINK_WAIT_S.
nic_probe_delta() {
  local waited=0 before after gw
  while [ "$(cat "/sys/class/net/$NIC_IFACE/carrier" 2>/dev/null || echo 0)" != "1" ]; do
    if [ "$waited" -ge "$NIC_RELINK_WAIT_S" ]; then return 1; fi
    sleep 1; waited=$((waited + 1))
  done
  sleep 2   # let the PHY settle post-training before judging it
  before="$(nic_crc_now)"
  gw="$(ip route show default 2>/dev/null | awk '/default/ {print $3; exit}')"
  if [ -n "$gw" ]; then ping -c 30 -i 0.1 -q -s 1200 "$gw" >/dev/null 2>&1 || true
  else sleep 3; fi
  after="$(nic_crc_now)"
  echo $((after - before))
}

# Attempt to heal a corrupting NIC link (the 2026-08-10 incident, automated). The root
# cause there was MARGINAL 1000BASE-T LINK TRAINING, not the copper — training only
# re-runs on a link event, so a bad settle corrupts indefinitely, and a forced
# renegotiation fixed it with the same cable. Rung 1 retrains at full speed
# (`ethtool -r`, ~2-3s blip — the proven fix); rung 2 renegotiates down to 100FD
# (`advertise 0x008`, autoneg stays ON — never `autoneg off`, that's the
# duplex-mismatch trap), which marginal copper runs clean at the cost of bandwidth.
# Un-degrading is deliberately NOT automated: once clean there is no corruption signal
# to distinguish "cable swapped" from "still marginal", and probing gigabit would blip
# the link every attempt — restoring is the human's move (advertise 0x03f). Needs the
# astra-ethtool NOPASSWD drop-in (`just alert-sudoers-install`); without it sudo -n
# fails fast → page-only. Shares the WATCHDOG_REMEDIATE kill-switch + debounce window.
remediate_nic() {
  local f="$STATE_DIR/remediate-nic.ts" now last delta speed
  mkdir -p "$STATE_DIR"
  now="$(date +%s)"; last="$(cat "$f" 2>/dev/null || echo 0)"
  if [ "${WATCHDOG_REMEDIATE:-1}" = "0" ]; then
    echo "disabled (WATCHDOG_REMEDIATE=0)"; return 1
  fi
  if [ $((now - last)) -lt "$REMEDIATE_DEBOUNCE_S" ]; then
    echo "already attempted $((now - last))s ago (debounce ${REMEDIATE_DEBOUNCE_S}s) — not retrying"
    return 1
  fi
  if [ "${ALERT_DRY_RUN:-}" = "1" ]; then
    echo "[dry-run] would retrain $NIC_IFACE (ethtool -r), then fall back to 100FD"; return 1
  fi
  printf '%s' "$now" >"$f"
  log "remediating corrupting NIC link on $NIC_IFACE — rung 1: PHY retrain at full speed"
  if ! sudo -n /usr/sbin/ethtool -r "$NIC_IFACE" >/dev/null 2>&1; then
    echo "no passwordless ethtool (one-time root step: just alert-sudoers-install) — cannot self-heal"
    return 1
  fi
  if delta="$(nic_probe_delta)" && [ "$delta" -le 0 ]; then
    speed="$(cat "/sys/class/net/$NIC_IFACE/speed" 2>/dev/null || echo '?')"
    printf '%s' "$(nic_crc_now)" >"$STATE_DIR/nic-crc.last"
    echo "PHY retrain (ethtool -r) cleaned it — link at ${speed}Mb/s, +0 CRC over a large-ping probe. Marginal training settle; if this keeps recurring, swap the cable/port."
    return 0
  fi
  log "retrain insufficient (delta ${delta:-link-down}) — rung 2: renegotiate to 100FD"
  if ! sudo -n /usr/sbin/ethtool -s "$NIC_IFACE" advertise 0x008 >/dev/null 2>&1; then
    echo "retrain did not clean the link (+${delta:-link-down}) and the 100FD fallback sudo failed"
    return 1
  fi
  if delta="$(nic_probe_delta)" && [ "$delta" -le 0 ]; then
    printf '%s' "$(nic_crc_now)" >"$STATE_DIR/nic-crc.last"
    echo "retrain was not enough; DEGRADED to clean 100FD. Swap the cable/port, then restore gigabit: sudo ethtool -s $NIC_IFACE advertise 0x03f"
    return 0
  fi
  echo "still corrupting even at 100FD (+${delta:-link-down}) — hardware is failing; left at 100FD (restore attempt: sudo ethtool -s $NIC_IFACE advertise 0x03f)"
  return 1
}

check_nomad_periodic() {
  local job="$1" out status stop enabled token=""
  local -a curl_args=(-fsS --max-time 10)
  if [ -n "${WATCHDOG_NOMAD_JOB_CMD:-}" ]; then
    out="$(bash -c "$WATCHDOG_NOMAD_JOB_CMD" _ "$job" 2>/dev/null)" || {
      echo "Nomad periodic job $job could not be queried"
      return 1
    }
  else
    if [ -n "${NOMAD_SECRETS_DIR:-}" ] && [ -r "$NOMAD_SECRETS_DIR/nomad_token" ]; then
      token="$(tr -d '[:space:]' <"$NOMAD_SECRETS_DIR/nomad_token")"
    elif [ -n "${NOMAD_TOKEN:-}" ]; then
      token="$NOMAD_TOKEN"
    fi
    if [ -n "$token" ]; then
      curl_args+=(-H "Authorization: Bearer $token")
    fi
    if [ -n "${NOMAD_SECRETS_DIR:-}" ] && [ -S "$NOMAD_SECRETS_DIR/api.sock" ]; then
      out="$(curl "${curl_args[@]}" --unix-socket "$NOMAD_SECRETS_DIR/api.sock" \
        "http://localhost/v1/job/${job}?namespace=${NOMAD_NAMESPACE}" 2>/dev/null)" || {
        echo "Nomad periodic job $job not found or Nomad Task API unreachable"
        return 1
      }
    else
      local addr="${NOMAD_ADDR:-http://127.0.0.1:4646}"
      out="$(curl "${curl_args[@]}" \
        "${addr%/}/v1/job/${job}?namespace=${NOMAD_NAMESPACE}" 2>/dev/null)" || {
        echo "Nomad periodic job $job not found or Nomad API ($addr) unreachable"
        return 1
      }
    fi
  fi
  status="$(jq -r '.Status // ""' <<<"$out" 2>/dev/null)"
  stop="$(jq -r 'if .Stop == null then false else .Stop end' <<<"$out" 2>/dev/null)"
  enabled="$(jq -r '.Periodic.Enabled // false' <<<"$out" 2>/dev/null)"
  if [ "$status" != "running" ]; then
    echo "Nomad periodic job $job has status '${status:-unknown}' (expected running)"
    return 1
  fi
  if [ "$stop" = "true" ]; then
    echo "Nomad periodic job $job is stopped"
    return 1
  fi
  if [ "$enabled" != "true" ]; then
    echo "Nomad periodic job $job periodic schedule is not enabled"
    return 1
  fi
  return 0
}

check_path_unit() {
  local p="$1"
  if [ "$(systemctl --user is-active "$p" 2>/dev/null)" != "active" ]; then
    echo "path unit $p is not active"; return 1
  fi
  return 0
}

check_timer() {
  local t="$1"
  if [ "$(systemctl --user is-active "$t" 2>/dev/null)" != "active" ]; then
    echo "timer $t is not active"; return 1
  fi
  # An armed OnCalendar timer reports a real next-elapse; a wedged/disarmed one is empty
  # or 'n/a' (the 'Trigger: n/a' symptom from the craig-sync FUSE-wedge incident).
  local next; next="$(systemctl --user show "$t" -p NextElapseUSecRealtime --value 2>/dev/null)"
  if [ -z "$next" ] || [ "$next" = "n/a" ]; then
    # But a timer whose OWN service is mid-run legitimately shows no next-elapse until that
    # run finishes — that's normal, not a wedge. Only flag it when the service is idle.
    local svc svcstate
    svc="$(systemctl --user show "$t" -p Unit --value 2>/dev/null)"
    svcstate="$(systemctl --user is-active "$svc" 2>/dev/null)"
    if [ "$svcstate" = "active" ] || [ "$svcstate" = "activating" ]; then return 0; fi
    echo "timer $t is active but not armed (no scheduled next run — 'Trigger: n/a')"; return 1
  fi
  return 0
}

# --- freshness checks. Not wrapped in confirm(): files on a local disk and a
# lock-guarded seed run do not flap, so one reading per tick is the truth. ---

# Seconds since an epoch timestamp, as whole hours.
age_hours() { echo $((($(date +%s) - $1) / 3600)); }

# The newest complete snapshot (a <UTC stamp> dir holding manifest.json, the same rule as
# astra-backup.sh list_snapshots) must be younger than BACKUP_MAX_AGE_H. A snapshot exists only
# after a run succeeded, so this is the backup's last-success age.
check_backup_age() {
  local d n newest="" ts h
  for d in "$BACKUP_ROOT"/*/; do
    n="$(basename "$d")"
    if [[ $n =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{6}Z$ ]] && [ -f "$d/manifest.json" ] && [ ! -L "${d%/}" ]; then
      newest="$n"   # the glob sorts by name, which is chronological
    fi
  done
  if [ -z "$newest" ]; then
    echo "no complete backup snapshot under $BACKUP_ROOT — is the sda disk mounted? (check: systemctl --user status astra-backup.service)"
    return 1
  fi
  ts="$(date -u -d "${newest:0:10} ${newest:11:2}:${newest:13:2}:${newest:15:2}" +%s 2>/dev/null)" || ts=0
  h="$(age_hours "$ts")"
  if [ "$h" -ge "$BACKUP_MAX_AGE_H" ]; then
    echo "newest backup snapshot $newest is ${h}h old (limit ${BACKUP_MAX_AGE_H}h) — the nightly backup has not succeeded since (check: systemctl --user status astra-backup.service)"
    return 1
  fi
  return 0
}

# The last PASS of `astra-backup.sh restore-test` (timer or manual) must be younger than
# RESTORE_TEST_MAX_AGE_D days. A missing stamp means it has never passed.
check_restore_test_age() {
  local ts snap h
  if [ ! -f "$RESTORE_TEST_STAMP" ]; then
    echo "the backup restore test has never passed (no $RESTORE_TEST_STAMP) — run: just backup-restore-test"
    return 1
  fi
  ts="$(jq -r '.finished_epoch // 0' "$RESTORE_TEST_STAMP" 2>/dev/null)" || ts=0
  [[ $ts =~ ^[0-9]+$ ]] || ts=0
  snap="$(jq -r '.snapshot // "?"' "$RESTORE_TEST_STAMP" 2>/dev/null)" || snap="?"
  h="$(age_hours "$ts")"
  if [ "$h" -ge $((RESTORE_TEST_MAX_AGE_D * 24)) ]; then
    echo "the last passing backup restore test (snapshot $snap) is $((h / 24)) days old (limit ${RESTORE_TEST_MAX_AGE_D}) — check: systemctl --user status astra-restore-test.service"
    return 1
  fi
  return 0
}

# Run the entity seed's drift check. Returns 0 = in sync, 1 = drift or the check could not run
# (both page, with different reasons), 2 = skipped this tick because a publisher holds the
# git-publish lock (it may be mid-write to the clone; the next tick decides).
check_entity_drift() {
  local out rc=0
  out="$(
    exec 8>>"$GIT_PUBLISH_LOCK" 9>>"$HOST_TOOLING_LOCK" || exit 91
    flock -s -n 8 || exit 90
    flock -s -w 30 9 || exit 90
    cd "$CODE_ROOT" || exit 91
    if [ -n "$ENTITY_CHECK_CMD" ]; then
      bash -c "$ENTITY_CHECK_CMD" 2>&1
    else
      OTEL_SDK_DISABLED=true timeout 60 "$UV_BIN" run --frozen --no-sync astra-ontology-entity-seed --check 2>&1
    fi
  )" || rc=$?
  case "$rc" in
    0) return 0 ;;
    90) echo "a publisher holds the git-publish or host-tooling lock"; return 2 ;;
  esac
  if [ "$rc" -eq 1 ] && [[ $out == *DRIFT:* ]]; then
    echo "entity.kdl in the astra-data clone has drifted from a fresh seed (defs.kdl, being.kdl or the akasha snapshot changed) — reseed with astra-ontology-entity-seed from $CODE_ROOT, then commit entity/entity.kdl in $DATA_ROOT/astra-data"
  else
    echo "the entity drift check could not run (exit $rc): $(printf '%s' "$out" | tail -n 1)"
  fi
  return 1
}

# Compare the live SigNoz alert rules with deploy/signoz/rules in this checkout. Returns 0 = in
# sync; 1 = page: drift (a rule edited, added or deleted in the UI, or a merged rule change never
# applied) or the comparison failing RULES_UNREACHABLE_TICKS ticks in a row (SigNoz down for an
# hour pages nothing else); 2 = could not compare this tick (SigNoz restarting in a deploy, a
# deploy holding the venv): journal only; 3 = no signoz_api_key in SOPS yet: skipped silently
# (one INFO journal line a day), so nothing pages until the key exists.
RULES_UNREACHABLE_TICKS="${WATCHDOG_RULES_UNREACHABLE_TICKS:-4}"
check_signoz_rules() {
  local out rc=0 f="$STATE_DIR/signoz-rules-unreachable.count" n
  mkdir -p "$STATE_DIR"
  out="$(
    cd "$CODE_ROOT" || exit 91
    if [ -n "$RULES_CHECK_CMD" ]; then
      bash -c "$RULES_CHECK_CMD" 2>&1
    else
      OTEL_SDK_DISABLED=true timeout 90 \
        "$UV_BIN" run --frozen --no-sync astra-ops signoz-rules-check 2>&1
    fi
  )" || rc=$?
  case "$rc" in 0 | 1 | 3) rm -f "$f" ;; esac
  case "$rc" in
    0) return 0 ;;
    1)
      echo "SigNoz alert rules differ from deploy/signoz/rules in git — $(printf '%s' "$out" | grep -E '^  (create|update|live only|duplicate)' | sed 's/^ *//' | paste -sd ';' - | cut -c1-600). Fix: just signoz-rules-apply --yes (or export a UI change with just signoz-rules-export and commit it)"
      return 1 ;;
    3)
      # Not configured yet (the key is added later): skip without paging, and say so in the
      # journal at most once a day. `just doctor` warns about it.
      local stamp="$STATE_DIR/signoz-rules-nokey.day" today
      today="$(date -u +%F)"
      if [ "$(cat "$stamp" 2>/dev/null)" != "$today" ]; then
        printf '%s' "$today" >"$stamp"
        log "INFO: SigNoz rules check skipped — no signoz_api_key in OpenBao yet (logged once a day)"
      fi
      return 3 ;;
    *)
      n=$(($(cat "$f" 2>/dev/null || echo 0) + 1))
      printf '%s' "$n" >"$f"
      if [ "$n" -ge "$RULES_UNREACHABLE_TICKS" ]; then
        echo "the SigNoz rules check has failed $n ticks in a row (is SigNoz up? https://signoz.iridi.cc): $(printf '%s' "$out" | tail -n 1)"
        return 1
      fi ;;
  esac
  echo "the SigNoz rules check could not run (exit $rc): $(printf '%s' "$out" | tail -n 1)"
  return 2
}

# Re-probe a check until it passes or the confirmation window is exhausted. Returns 0 as
# soon as ANY probe is healthy (a transient blip); returns 1 echoing the last reason only
# if EVERY probe stayed bad (a persistent fault worth paging). $@ = check fn + its args.
confirm() {
  local reason i=0
  while :; do
    if reason="$("$@")"; then return 0; fi
    i=$((i + 1))
    if [ "$i" -ge "$CONFIRM_TRIES" ]; then printf '%s' "$reason"; return 1; fi
    sleep "$CONFIRM_GAP_S"
  done
}

run_watchdog() {
  local reason fix
  if reason="$(confirm check_mount)"; then transition mount ok "Drive mount '$DRIVE_MOUNT' responsive again"
  elif fix="$(remediate_mount)"; then
    # Healed within one tick. Post the orange remediation notice and record state ok
    # directly (skipping transition() so a wedge-then-fix inside one tick doesn't also
    # emit a confusing red/green pair).
    post "🟠 **astra watchdog auto-remediated** — Drive mount was down: $fix"
    mkdir -p "$STATE_DIR"; printf 'ok' >"$STATE_DIR/mount.state"
  else
    transition mount bad "$reason — auto-remediation: $fix"
  fi
  if reason="$(check_nic)"; then transition nic ok "NIC $NIC_IFACE link clean again (no new rx CRC errors this tick)"
  elif fix="$(remediate_nic)"; then
    post "🟠 **astra watchdog auto-remediated** — NIC $NIC_IFACE was corrupting frames: $fix"
    mkdir -p "$STATE_DIR"; printf 'ok' >"$STATE_DIR/nic.state"
  else
    transition nic bad "$reason — auto-remediation: $fix"
  fi
  local t
  if [ "$PERIODIC_RUNTIME" = "nomad" ]; then
    for t in "${WATCHED_NOMAD_PERIODIC[@]}"; do
      if [[ "$BACKFILL_SUPPRESSED" == *" $t "* ]] && [ -e "$HEARTWOOD_BACKFILL_LOCK" ]; then
        log "Nomad job $t check suppressed — heartwood backfill holds $HEARTWOOD_BACKFILL_LOCK"
        continue
      fi
      if reason="$(confirm check_nomad_periodic "$t")"; then
        transition "nomad-$t" ok "Nomad periodic job $t healthy again"
      else
        transition "nomad-$t" bad "$reason"
      fi
    done
    for t in "${WATCHED_PATHS[@]}"; do
      if [[ "$BACKFILL_SUPPRESSED" == *" $t "* ]] && [ -e "$HEARTWOOD_BACKFILL_LOCK" ]; then
        log "unit $t check suppressed — heartwood backfill holds $HEARTWOOD_BACKFILL_LOCK"
        continue
      fi
      if reason="$(confirm check_path_unit "$t")"; then transition "timer-$t" ok  "unit $t healthy again"
      else                                             transition "timer-$t" bad "$reason"; fi
    done
  else
    for t in "${WATCHED_TIMERS[@]}" "${WATCHED_PATHS[@]}"; do
      if [[ "$BACKFILL_SUPPRESSED" == *" $t "* ]] && [ -e "$HEARTWOOD_BACKFILL_LOCK" ]; then
        log "unit $t check suppressed — heartwood backfill holds $HEARTWOOD_BACKFILL_LOCK"
        continue
      fi
      local check=check_timer
      [[ "$t" == *.path ]] && check=check_path_unit
      if reason="$(confirm "$check" "$t")"; then transition "timer-$t" ok  "unit $t healthy again"
      else                                       transition "timer-$t" bad "$reason"; fi
    done
  fi
  if reason="$(check_backup_age)"; then transition backup-age ok "a fresh backup snapshot exists again"
  else                                   transition backup-age bad "$reason"; fi
  if reason="$(check_restore_test_age)"; then transition restore-test-age ok "the backup restore test passed recently again"
  else                                         transition restore-test-age bad "$reason"; fi
  local rc=0
  reason="$(check_entity_drift)" || rc=$?
  case "$rc" in
    0) transition entity-drift ok "entity.kdl matches a fresh seed again" ;;
    2) log "entity drift check skipped this tick — $reason" ;;
    *) transition entity-drift bad "$reason" ;;
  esac
  rc=0
  reason="$(check_signoz_rules)" || rc=$?
  case "$rc" in
    0) transition signoz-rules ok "SigNoz alert rules match deploy/signoz/rules again" ;;
    1) transition signoz-rules bad "$reason" ;;
    3) ;;  # no key yet: check_signoz_rules logged it (once a day)
    *) log "SigNoz rules check skipped this tick — $reason" ;;
  esac
  clear_recovered_failures
}

cmd="${1:-}"; [ "$#" -gt 0 ] && shift
case "$cmd" in
  failure)
    unit="${1:-unknown.unit}"
    logfile="${2:-}"
    if count="$(failure_gate "$unit")"; then
      if [ -n "$logfile" ] && [ -r "$logfile" ]; then
        logs="$(tail -n 25 "$logfile" 2>/dev/null | tail -c 1200)"
      else
        # Compact tail of the failed unit's journal (user-scope units). Trimmed for Discord.
        logs="$(journalctl --user -u "$unit" -n 25 --no-pager -o cat 2>/dev/null | tail -c 1200)"
      fi
      recur=""
      [ "$count" -gt 1 ] && recur=" — still failing ($count failures since first page)"
      if [[ "$unit" == *.service ]]; then
        inspect="systemctl --user status $unit"
        label="astra unit FAILED"
      else
        inspect="nomad job status -namespace=$NOMAD_NAMESPACE $unit"
        label="astra job FAILED"
      fi
      post "🔴 **${label}**$recur — \`$unit\` on $HOST
\`\`\`
${logs:-<no output captured>}
\`\`\`
Inspect: ${inspect}"
    fi
    ;;
  watchdog) run_watchdog ;;
  test)     post "✅ astra alerting test from $HOST — $(date -u '+%Y-%m-%dT%H:%M:%SZ')" ;;
  *) log "usage: alert-notify.sh {failure <unit>|watchdog|test}"; exit 2 ;;
esac
