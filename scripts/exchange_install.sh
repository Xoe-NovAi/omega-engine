#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Xoe-NovAi
# SPDX-License-Identifier: Apache-2.0
#
# exchange_install.sh — install the Exchange origin on ANY node, in one command.
#
# WHY THIS EXISTS
#   The Exchange diverged because each node built its own thing. A guide that says
#   "copy these files and write a unit" reproduces that divergence with extra
#   steps. This script is the install: it creates the root, the venv, the unit,
#   the ledger baseline, and then PROVES the result with the acceptance checks
#   before it prints success.
#
# DESIGN RULES
#   * Idempotent. Running it twice is a no-op, not a second install.
#   * Fails loudly. Every step either succeeds or stops with the exact command to
#     fix it. It never reports success it has not measured.
#   * Dry-runnable. `--dry-run` prints every mutation and touches nothing.
#   * Checkable. `--check` runs only the acceptance checks (safe on production).
#   * No network egress, no cloud, no GPU. stdlib + three Python packages.
#
# USAGE
#   ./exchange_install.sh                       # install for the current user
#   ./exchange_install.sh --dry-run             # show what would happen
#   ./exchange_install.sh --check               # acceptance checks only (localhost)
#   ./exchange_install.sh --check --url https://peer.ts.net:8019   # parity against a peer
#   ./exchange_install.sh --with-writes         # generate a write token (mode 600)
#   ./exchange_install.sh --no-service          # files only (containers, tests)
#   ./exchange_install.sh --root /srv/exchange --node-name n0 \
#                         --node-host n0.tailnet.ts.net --port 8019
#
# WHAT IT DOES NOT DO
#   It does not run `tailscale serve` (that is a node-topology decision and needs
#   the operator's ACL), and it does not open a firewall. It prints the exact
#   command to run for each, and `--check` tells you whether they are in place.

set -euo pipefail

# ── Defaults (every one is overridable by env or flag) ───────────────────────
ROOT="${OMEGA_EXCHANGE_ROOT:-$HOME/exchange}"
NODE_NAME="${OMEGA_NODE_NAME:-$(hostname -s 2>/dev/null || echo node)}"
NODE_HOST="${OMEGA_NODE_HOST:-}"
NODE_IP="${OMEGA_NODE_IP:-}"
PORT="${OMEGA_EXCHANGE_PORT:-8019}"
VENV="${OMEGA_EXCHANGE_VENV:-$HOME/.local/share/omega-exchange/venv}"
UNIT_NAME="omega-exchange"
UNIT_DIR="$HOME/.config/systemd/user"
SERVER_SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/omega_exchange_server.py"

DRY_RUN=0
CHECK_ONLY=0
NO_SERVICE=0
WITH_WRITES=0
SKIP_VENV=0
UNINSTALL=0
CHECK_URL=""   # --url: run the acceptance checks against a PEER, not localhost

C_OK=$'\033[32m'; C_ERR=$'\033[31m'; C_WARN=$'\033[33m'; C_DIM=$'\033[2m'; C_OFF=$'\033[0m'

say()  { printf '%s\n' "$*"; }
ok()   { printf '%s  ✓%s %s\n' "$C_OK" "$C_OFF" "$*"; }
warn() { printf '%s  !%s %s\n' "$C_WARN" "$C_OFF" "$*"; }
die()  { printf '%s  ✗%s %s\n' "$C_ERR" "$C_OFF" "$*" >&2; exit 1; }
step() { printf '\n%s── %s ──%s\n' "$C_DIM" "$*" "$C_OFF"; }

run() {
    if [ "$DRY_RUN" -eq 1 ]; then
        printf '%s  would run:%s %s\n' "$C_DIM" "$C_OFF" "$*"
    else
        "$@"
    fi
}

usage() {
    awk 'NR>1 && /^# exchange_install\.sh/ {found=1}
         found && /^#/ {sub(/^# ?/, ""); print; next}
         found && !/^#/ {exit}' "${BASH_SOURCE[0]}"
    exit 0
}

while [ $# -gt 0 ]; do
    case "$1" in
        --root)        ROOT="$2"; shift 2 ;;
        --node-name)   NODE_NAME="$2"; shift 2 ;;
        --node-host)   NODE_HOST="$2"; shift 2 ;;
        --node-ip)     NODE_IP="$2"; shift 2 ;;
        --port)        PORT="$2"; shift 2 ;;
        --url)         CHECK_URL="$2"; shift 2 ;;
        --venv)        VENV="$2"; shift 2 ;;
        --dry-run)     DRY_RUN=1; shift ;;
        --check)       CHECK_ONLY=1; shift ;;
        --no-service)  NO_SERVICE=1; shift ;;
        --skip-venv)   SKIP_VENV=1; shift ;;
        --with-writes) WITH_WRITES=1; shift ;;
        --uninstall)   UNINSTALL=1; shift ;;
        -h|--help)     usage ;;
        *) die "unknown argument: $1 (try --help)" ;;
    esac
done

ROOT="${ROOT/#\~/$HOME}"
VENV="${VENV/#\~/$HOME}"

# ── Preflight ────────────────────────────────────────────────────────────────
preflight() {
    step "Preflight"

    local py
    py="$(command -v python3 || true)"
    [ -n "$py" ] || die "python3 not found on PATH"
    local ver
    ver="$("$py" -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
    case "$ver" in
        3.1[0-9]|3.[2-9][0-9]) ok "python3 $ver ($py)" ;;
        *) die "python3 $ver is too old; need 3.10+ (server uses PEP 604 unions)" ;;
    esac

    if [ -z "$NODE_HOST" ]; then
        # Prefer the tailnet DNS name from tailscale's own JSON (stable, no awk
        # column guessing). Reject whitespace/control chars — a hostname with a
        # newline would poison the unit file and the manifest.
        NODE_HOST="$(tailscale status --json 2>/dev/null | python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
    name = (d.get("Self", {}) or {}).get("DNSName", "") or ""
    print(name.rstrip("."))
except Exception:
    pass
' 2>/dev/null || true)"
        if [ -n "$NODE_HOST" ]; then
            ok "node host auto-detected from tailscale: $NODE_HOST"
        else
            warn "OMEGA_NODE_HOST not set — manifests will advertise a placeholder URL."
            warn "  fix: --node-host \$(tailscale status --json | python3 -c \"import sys,json; print(json.load(sys.stdin)['Self']['DNSName'].rstrip('.'))\")"
            NODE_HOST="${NODE_NAME}.tailnet.ts.net"
        fi
    fi
    # Hard stop on a poisoned hostname (newline/whitespace/control chars would
    # break the unit and the manifest). This is the class of bug N0 caught.
    if printf '%s' "$NODE_HOST" | LC_ALL=C grep -q '[[:space:][:cntrl:]]'; then
        die "OMEGA_NODE_HOST contains whitespace/control characters: $(printf '%q' "$NODE_HOST")"
    fi

    if [ -z "$NODE_IP" ]; then
        NODE_IP="$(tailscale ip -4 2>/dev/null | head -1 || true)"
        [ -n "$NODE_IP" ] || { NODE_IP="127.0.0.1"; warn "no tailscale IPv4 found; using 127.0.0.1"; }
    fi
    ok "node=$NODE_NAME host=$NODE_HOST ip=$NODE_IP port=$PORT"

    [ -f "$SERVER_SRC" ] || die "omega_exchange_server.py not found beside this script ($SERVER_SRC)"
    ok "server source: $SERVER_SRC"

    if [ "$NO_SERVICE" -eq 0 ] && [ "$CHECK_ONLY" -eq 0 ]; then
        command -v systemctl >/dev/null || die "systemctl not found; use --no-service for containers"
        systemctl --user show-environment >/dev/null 2>&1 \
            || die "systemd --user is not available for this account; use --no-service"
        ok "systemd --user available"
    fi
}

# ── Files ────────────────────────────────────────────────────────────────────
install_files() {
    step "Exchange root + server"
    run mkdir -p "$ROOT/scripts" "$ROOT/.exchange"
    if [ "$DRY_RUN" -eq 1 ]; then
        say "  would install: $ROOT/scripts/omega_exchange_server.py"
    else
        install -m 0644 "$SERVER_SRC" "$ROOT/scripts/omega_exchange_server.py"
        chmod 0700 "$ROOT/.exchange"
        ok "$ROOT/scripts/omega_exchange_server.py"
    fi

    # A channel directory is a name, not a configuration. Create the two this
    # node will use so a peer's first pull finds a real manifest.
    run mkdir -p "$ROOT/inbound" "$ROOT/outbound"
    ok "root ready: $ROOT"

    if [ "$WITH_WRITES" -eq 1 ]; then
        local envfile="$ROOT/.exchange/exchange.env"
        if [ -f "$envfile" ] && grep -q '^OMEGA_EXCHANGE_WRITE_TOKEN=' "$envfile" 2>/dev/null; then
            ok "write token already present ($envfile)"
        elif [ "$DRY_RUN" -eq 1 ]; then
            say "  would generate: $envfile (mode 600)"
        else
            local tok
            tok="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
            umask 077
            printf 'OMEGA_EXCHANGE_WRITE_TOKEN=%s\n' "$tok" > "$envfile"
            chmod 0600 "$envfile"
            ok "write token generated: $envfile (mode 600)"
            say "  share it out-of-band with the peer that will publish here."
        fi
    fi
}

# ── Python environment ───────────────────────────────────────────────────────
require_deps() {
    # A traceback from deep inside the server is not an error message. Probe the
    # three imports first and say exactly what is missing and how to fix it.
    local py="$1" missing
    missing="$("$py" - <<'PY' 2>/dev/null || true
import sys
missing = []
for name in ("anyio", "starlette", "uvicorn"):
    try:
        __import__(name)
    except ImportError:
        missing.append(name)
print(",".join(missing))
PY
)"
    if [ -n "$missing" ]; then
        die "$py is missing: $missing
     fix: $py -m pip install anyio starlette uvicorn
     or:  rerun without --skip-venv (the installer creates its own venv)"
    fi
}

install_venv() {
    step "Python environment"
    if [ "$SKIP_VENV" -eq 1 ]; then
        local py="${PYTHON:-python3}"
        require_deps "$py"
        ok "--skip-venv: using $py (anyio, starlette, uvicorn present)"
        return 0
    fi
    if [ -x "$VENV/bin/python3" ]; then
        ok "venv exists: $VENV"
    elif [ "$DRY_RUN" -eq 1 ]; then
        say "  would create venv: $VENV"
        say "  would install: anyio starlette uvicorn"
        return 0
    else
        python3 -m venv "$VENV" || die "could not create venv at $VENV (apt install python3-venv?)"
        ok "created venv: $VENV"
    fi

    if [ "$DRY_RUN" -eq 0 ]; then
        "$VENV/bin/python3" -m pip install --quiet --upgrade pip >/dev/null 2>&1 || true
        "$VENV/bin/python3" -m pip install --quiet 'anyio>=4.2' 'starlette>=0.37' 'uvicorn>=0.29' \
            || die "pip install failed (offline? use --skip-venv with a prepared interpreter)"
        ok "deps: anyio starlette uvicorn"
    fi
}

# ── systemd unit ─────────────────────────────────────────────────────────────
write_unit() {
    [ "$NO_SERVICE" -eq 1 ] && { warn "--no-service: skipping unit"; return 0; }
    step "systemd user unit"

    local py="$VENV/bin/python3"
    [ "$SKIP_VENV" -eq 1 ] && py="${PYTHON:-python3}"

    # EnvironmentFile is `-` prefixed: a missing token file must not stop the
    # service from starting. Writes are default-deny, so an absent token simply
    # means read-only — which is the correct posture, not a failure.
    local unit
    unit="$(cat <<UNIT
[Unit]
Description=Omega Exchange origin ($NODE_NAME)
Documentation=file://$ROOT/scripts/omega_exchange_server.py
After=network-online.target tailscaled.service
Wants=network-online.target

[Service]
Type=exec
WorkingDirectory=$HOME
Environment=OMEGA_EXCHANGE_ROOT=$ROOT
Environment=OMEGA_NODE_NAME=$NODE_NAME
Environment=OMEGA_NODE_HOST=$NODE_HOST
Environment=OMEGA_NODE_IP=$NODE_IP
Environment=OMEGA_EXCHANGE_PORT=$PORT
Environment=PYTHONDONTWRITEBYTECODE=1
EnvironmentFile=-$ROOT/.exchange/exchange.env
ExecStart=$py -m uvicorn --app-dir $ROOT/scripts omega_exchange_server:app --host 127.0.0.1 --port $PORT
StandardOutput=journal
StandardError=journal
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
UNIT
)"

    # A unit file is the one artifact a user cannot review after the fact without
    # knowing systemd. --dry-run prints it verbatim so the file can be read before
    # anything is installed, and so the guide's copy can be checked against reality.
    if [ "$DRY_RUN" -eq 1 ]; then
        say "  would write: $UNIT_DIR/$UNIT_NAME.service"
        printf '%s\n' "$unit" | sed 's/^/    /'
        return 0
    fi

    run mkdir -p "$UNIT_DIR"
    printf '%s\n' "$unit" > "$UNIT_DIR/$UNIT_NAME.service"
    chmod 0644 "$UNIT_DIR/$UNIT_NAME.service"
    ok "wrote $UNIT_DIR/$UNIT_NAME.service"

    systemctl --user daemon-reload
    systemctl --user enable --now "$UNIT_NAME.service" >/dev/null
    sleep 2
    systemctl --user is-active --quiet "$UNIT_NAME.service" \
        || die "service did not stay active; inspect: journalctl --user -u $UNIT_NAME -n 40"
    ok "service active: $UNIT_NAME"
}

# ── Ledger baseline ──────────────────────────────────────────────────────────
bootstrap_ledger() {
    step "Publish ledger baseline"
    local py="$VENV/bin/python3"
    [ "$SKIP_VENV" -eq 1 ] && py="${PYTHON:-python3}"
    [ "$DRY_RUN" -eq 1 ] && { say "  would run: ledger-bootstrap + dir-manifests"; return 0; }

    OMEGA_EXCHANGE_ROOT="$ROOT" OMEGA_NODE_NAME="$NODE_NAME" \
    OMEGA_NODE_HOST="$NODE_HOST" OMEGA_NODE_IP="$NODE_IP" OMEGA_EXCHANGE_PORT="$PORT" \
        "$py" "$ROOT/scripts/omega_exchange_server.py" ledger-bootstrap | sed 's/^/  /'
    OMEGA_EXCHANGE_ROOT="$ROOT" OMEGA_NODE_NAME="$NODE_NAME" \
    OMEGA_NODE_HOST="$NODE_HOST" OMEGA_NODE_IP="$NODE_IP" OMEGA_EXCHANGE_PORT="$PORT" \
        "$py" "$ROOT/scripts/omega_exchange_server.py" dir-manifests | sed 's/^/  /'
}

# ── Acceptance checks (the part that stops us lying) ─────────────────────────
check() {
    step "Acceptance checks"
    local base="${CHECK_URL:-http://127.0.0.1:$PORT}"
    local fails=0

    _c() { # _c <label> <expected> <actual>
        if [ "$2" = "$3" ]; then ok "$1 ($3)"; else warn "$1: expected $2, got $3"; fails=$((fails+1)); fi
    }

    local hz
    hz="$(curl -s -o /dev/null -w '%{http_code}' -m 5 "$base/healthz" || true)"
    _c "healthz 200" 200 "$hz"

    local state
    state="$(curl -s -m 5 "$base/state" || echo '{}')"
    local total published unlisted
    total="$(printf '%s' "$state" | python3 -c 'import sys,json;print(json.load(sys.stdin).get("total_files",-1))' 2>/dev/null || echo -1)"
    published="$(printf '%s' "$state" | python3 -c 'import sys,json;print(json.load(sys.stdin).get("published_files",-1))' 2>/dev/null || echo -1)"
    unlisted="$(printf '%s' "$state" | python3 -c 'import sys,json;print(json.load(sys.stdin).get("unlisted_on_disk",-1))' 2>/dev/null || echo -1)"
    _c "state published == total" "$total" "$published"
    _c "state unlisted == 0" 0 "$unlisted"

    local man
    man="$(curl -s -o /dev/null -w '%{http_code}' -m 5 "$base/manifest.json" || true)"
    _c "manifest 200" 200 "$man"

    # I3: verify must distinguish missing from match.
    local miss
    miss="$(curl -s -m 5 "$base/verify/__nonexistent__" | python3 -c 'import sys,json;print(json.load(sys.stdin).get("status"))' 2>/dev/null || echo '?')"
    _c "verify missing -> missing" missing "$miss"

    # I2/I6: writes are default-deny unless a token exists. Ask the server what it
    # actually thinks instead of inferring from a token file on disk — the file can
    # exist while the running service still started without it, and then the check
    # would demand 401 from a server correctly answering 503.
    local writable put
    writable="$(printf '%s' "$state" | python3 -c 'import sys,json;print(json.load(sys.stdin).get("writable"))' 2>/dev/null || echo unknown)"
    put="$(curl -s -o /dev/null -w '%{http_code}' -m 5 -X POST --data-binary x "$base/put/__probe__.md" || true)"
    if [ "$writable" = "True" ]; then
        _c "put without token -> 401" 401 "$put"
    else
        _c "put disabled -> 503" 503 "$put"
    fi

    # The ledger is service state and must never be served.
    local led
    led="$(curl -s -o /dev/null -w '%{http_code}' -m 5 "$base/.exchange/publish-ledger.jsonl" || true)"
    _c "ledger not served -> 404" 404 "$led"

    if [ "$fails" -eq 0 ]; then
        printf '\n%sRESULT: PASS%s — %s serving %s artifact(s) on %s\n' "$C_OK" "$C_OFF" "$NODE_NAME" "$total" "$base"
        return 0
    fi
    printf '\n%sRESULT: FAIL%s — %s check(s) failed\n' "$C_ERR" "$C_OFF" "$fails" >&2
    return 1
}

uninstall() {
    step "Uninstall"
    if [ "$NO_SERVICE" -eq 0 ]; then
        run systemctl --user disable --now "$UNIT_NAME.service" || true
        run rm -f "$UNIT_DIR/$UNIT_NAME.service"
        run systemctl --user daemon-reload || true
    fi
    warn "root kept at $ROOT (delete it yourself if you mean it): rm -rf $ROOT"
    ok "uninstalled service; artifacts untouched"
}

next_steps() {
    step "Next steps (not automated on purpose)"
    cat <<NEXT
  1. Expose it on the tailnet (TLS is terminated by Tailscale):

       tailscale serve --bg --https=$PORT http://127.0.0.1:$PORT
       tailscale serve status

  2. Allow the peer's node to reach this port (Tailscale ACL), e.g.:

       { "grants": [ { "src": ["tag:devices"], "dst": ["$NODE_NAME"], "ip": ["tcp:$PORT"] } ] }

  3. Prove reachability FROM THE PEER (not from here):

       curl -sS https://$NODE_HOST:$PORT/healthz

  4. Read the contract before changing anything:

       docs/operations/EXCHANGE_V3.md

  Plain HTTP against the tailnet IP returns a 48-byte ASCII body from
  Tailscale's TLS terminator that `curl -o` writes to disk like a successful
  download. Always use https:// and the tailnet DNS name, and verify with the
  manifest — never trust an exit code alone.
NEXT
}

# ── Main ─────────────────────────────────────────────────────────────────────
say "omega-exchange installer"
say "  root      $ROOT"
say "  node      $NODE_NAME"
say "  port      $PORT"

if [ "$UNINSTALL" -eq 1 ]; then uninstall; exit 0; fi

preflight
if [ "$CHECK_ONLY" -eq 1 ]; then check; exit $?; fi

install_files
install_venv
write_unit
bootstrap_ledger

if [ "$NO_SERVICE" -eq 1 ]; then
    warn "--no-service: skipping HTTP acceptance checks (nothing is listening)"
    exit 0
fi

check || exit 1
next_steps
