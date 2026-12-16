#!/usr/bin/env bash
# Wrapper for Nomad `raw_exec` periodic batch jobs in namespace `astra`.
#
# Preserves the exact host semantics of the systemd user units it replaces:
#   - runs from /ruby/data/astra-deploy with jbassin's PATH, HOME, and systemd user bus
#   - optional --skip-if-lock <path> (clean exit 0 while heartwood-backfill holds backfill.lock)
#   - optional --umask <mode>, --nice <n>, --ionice (best-effort prio 7), --timeout <duration>
#   - streams stdout/stderr to Nomad allocation logs while teeing to a bounded temp log
#   - on non-zero exit, pages Discord via alert-notify.sh failure <job-name> <logfile>
#     (debounced Class C alerting, independent of SigNoz) and propagates the exit code
#   - on exit 0, clears any prior failure debounce state for <job-name> so future incidents
#     page immediately
set -uo pipefail

CODE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/astra-watchdog"

job_name=""
skip_lock=""
umask_val=""
nice_val=""
use_ionice=0
timeout_val=""

while [ "$#" -gt 0 ]; do
  case "$1" in
    --job)
      job_name="${2:?--job requires a name}"
      shift 2
      ;;
    --skip-if-lock)
      skip_lock="${2:?--skip-if-lock requires a path}"
      shift 2
      ;;
    --umask)
      umask_val="${2:?--umask requires an octal mode}"
      shift 2
      ;;
    --nice)
      nice_val="${2:?--nice requires an increment}"
      shift 2
      ;;
    --ionice)
      use_ionice=1
      shift
      ;;
    --timeout)
      timeout_val="${2:?--timeout requires a duration}"
      shift 2
      ;;
    --)
      shift
      break
      ;;
    *)
      echo "nomad-periodic-run: unknown option: $1" >&2
      exit 64
      ;;
  esac
done

if [ -z "$job_name" ] || [ "$#" -eq 0 ]; then
  echo "usage: nomad-periodic-run.sh --job <name> [options] -- <cmd> [args...]" >&2
  exit 64
fi

# Standard host environment for user jbassin (Nomad raw_exec inherits root's HOME=/root
# unless overridden in the job spec, so resolve the invoking uid's real home dir).
if [ -z "${HOME:-}" ] || [ "$HOME" = "/root" ] && [ "$(id -u)" -ne 0 ]; then
  HOME="$(getent passwd "$(id -u)" | cut -d: -f6)"
fi
export HOME="${HOME:-/home/jbassin}"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=${XDG_RUNTIME_DIR}/bus}"
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$HOME/.nvm/versions/node/v24.3.0/bin:$HOME/.deno/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
export ASTRA_PERIODIC_RUNTIME="${ASTRA_PERIODIC_RUNTIME:-nomad}"

if [ -n "$skip_lock" ] && [ -e "$skip_lock" ]; then
  echo "nomad-periodic-run [$job_name]: skipping because $skip_lock exists"
  exit 0
fi

if [ -n "$umask_val" ]; then
  umask "$umask_val"
fi

cd "$CODE_ROOT" || exit 1

cmd=("$@")
if [ "$use_ionice" -eq 1 ] && command -v ionice >/dev/null 2>&1; then
  cmd=(ionice -c 2 -n 7 "${cmd[@]}")
fi
if [ -n "$nice_val" ]; then
  cmd=(nice -n "$nice_val" "${cmd[@]}")
fi
if [ -n "$timeout_val" ]; then
  cmd=(timeout --signal=TERM --kill-after=30s "$timeout_val" "${cmd[@]}")
fi

logfile="$(mktemp -t "astra-periodic-${job_name}.XXXXXX.log")"
trap 'rm -f "$logfile"' EXIT

# Stream to Nomad allocation logs AND capture into $logfile for Class C failure alerts.
# A synchronous pipeline guarantees tee has flushed $logfile before alert-notify reads it.
rc=0
"${cmd[@]}" 2>&1 | tee "$logfile" || rc="${PIPESTATUS[0]}"

if [ "$rc" -eq 0 ]; then
  rm -f "$STATE_DIR/failure-${job_name}.state"
  exit 0
fi

# Page Discord (debounced) unless this IS the watchdog itself and alerting failed;
# alert-notify.sh failure never loops and is safe to call even for astra-watchdog.
"$CODE_ROOT/deploy/systemd/alert-notify.sh" failure "$job_name" "$logfile" || true
exit "$rc"
