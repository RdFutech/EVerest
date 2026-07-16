#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
#
# Runner for the ISO 15118-5 SLAC conformance suite (SIL).
#
# Usage:
#   ./run.sh                 # full suite (codec self-tests + all TCs, d20+v2g)
#   ./run.sh -k "d20"        # extra args are passed to pytest verbatim
#   ./run.sh test_secc_cm_slac_parm.py --log-cli-level=DEBUG
#
# Environment overrides:
#   SLAC_CONFORMANCE_EVSE_IFACE / SLAC_CONFORMANCE_EV_IFACE  tap names
#   MQTT_SERVER_PORT                                          broker port
#   REPORT_DIR                                                where report.json,
#                                                             sut_info.json and the
#                                                             generated HTML/PDF land
#                                                             (default build/conformance-report)
#
# Flags handled by this wrapper (everything else is passed to pytest verbatim):
#   --no-report      skip JSON capture and HTML/PDF report generation
#
# Prerequisites (checked below):
#   - the system MQTT broker (mosquitto on 1883). If something else shares it
#     (e.g. a real chargebridge rig), run an isolated broker instead:
#     /usr/sbin/mosquitto -p 1884 -d   and   MQTT_SERVER_PORT=1884 ./run.sh
#   - sim tool as root:      sudo <build>/applications/cb_tandem_sim/cb_tandem_sim \
#                                 --tap-evse <evse> --tap-ev <ev>
#     (--mqtt-port must match MQTT_SERVER_PORT; default 1883)
#   - CAP_NET_RAW on the venv python and the EvseSlac module binary
#     (re-apply after reinstall; see README.md, "Known pitfall").
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TESTS_DIR="$(dirname "$SCRIPT_DIR")"
REPO_ROOT="$(dirname "$TESTS_DIR")"

: "${SLAC_CONFORMANCE_EVSE_IFACE:=cb_plc}"
: "${SLAC_CONFORMANCE_EV_IFACE:=cb_plc_ev}"
: "${MQTT_SERVER_ADDRESS:=127.0.0.1}"
: "${MQTT_SERVER_PORT:=1883}"
: "${EVEREST_PREFIX:=$REPO_ROOT/build/dist}"

PYTHON="$REPO_ROOT/build/venv/bin/python"
if [ ! -x "$PYTHON" ]; then
    echo "WARNING: venv python not found at $PYTHON, falling back to python3" >&2
    PYTHON=python3
fi

fail=0

# --- isolated broker -------------------------------------------------------
if ! ss -tln | grep -q ":$MQTT_SERVER_PORT "; then
    echo "ERROR: no MQTT broker on port $MQTT_SERVER_PORT." >&2
    echo "       Start the system broker (systemctl start mosquitto) or run" >&2
    echo "       an isolated one:  /usr/sbin/mosquitto -p $MQTT_SERVER_PORT -d" >&2
    echo "       NOTE: if a real chargebridge rig is attached to the system" >&2
    echo "       broker, use an isolated port: MQTT_SERVER_PORT=1884 $0" >&2
    fail=1
fi

# --- tap devices / sim tool -------------------------------------------------
for iface in "$SLAC_CONFORMANCE_EVSE_IFACE" "$SLAC_CONFORMANCE_EV_IFACE"; do
    if [ ! -d "/sys/class/net/$iface" ]; then
        echo "ERROR: TAP device '$iface' does not exist. Start the sim tool:" >&2
        echo "       sudo $REPO_ROOT/build/applications/cb_tandem_sim/cb_tandem_sim \\" >&2
        echo "            --mqtt-port $MQTT_SERVER_PORT \\" >&2
        echo "            --tap-evse $SLAC_CONFORMANCE_EVSE_IFACE --tap-ev $SLAC_CONFORMANCE_EV_IFACE" >&2
        fail=1
        break
    fi
done

# --- file capabilities (security.capability xattr; getcap is not installed) -
check_caps() {
    "$PYTHON" - "$1" <<'EOF'
import os, sys
try:
    os.getxattr(sys.argv[1], "security.capability")
except OSError:
    sys.exit(1)
EOF
}
EVSESLAC_BIN="$EVEREST_PREFIX/libexec/everest/modules/EvseSlac/EvseSlac"
EVSESLACNEO_BIN="$EVEREST_PREFIX/libexec/everest/modules/EvseSlacNeo/EvseSlacNeo"
for bin in "$REPO_ROOT/build/venv/bin/python3.13" "$EVSESLAC_BIN" "$EVSESLACNEO_BIN"; do
    if [ -f "$bin" ] && ! check_caps "$bin"; then
        echo "ERROR: $bin has no file capabilities (lost after reinstall?)." >&2
        echo "       Re-apply with setcap, or if libcap-progs is not installed:" >&2
        echo "       gcc -O2 -o /tmp/mini_setcap $SCRIPT_DIR/tools/mini_setcap.c -lcap" >&2
        echo "       sudo /tmp/mini_setcap cap_net_raw+eip $bin" >&2
        fail=1
    fi
done

[ "$fail" -ne 0 ] && exit 1

# ----------------------------------------------------------------------------
export SLAC_CONFORMANCE_EVSE_IFACE SLAC_CONFORMANCE_EV_IFACE
export MQTT_SERVER_ADDRESS MQTT_SERVER_PORT

# Default target: the whole suite. If the first user arg is a test file or
# node id, prefix it with the suite directory so the script works from
# anywhere; everything else is passed to pytest verbatim.
args=()
target_given=0
no_report=0
for a in "$@"; do
    case "$a" in
        --no-report) no_report=1 ;;
        test_*.py*) args+=("iso15118_conformance_tests/$a"); target_given=1 ;;
        *) args+=("$a") ;;
    esac
done
[ "$target_given" -eq 0 ] && args=("iso15118_conformance_tests" "${args[@]}")

# --- report capture / generation -------------------------------------------
# REPORT_DIR receives report.json (pytest-json-report), the suite's
# sut_info.json (written by conftest, if present) and the generated HTML/PDF.
: "${REPORT_DIR:=$REPO_ROOT/build/conformance-report}"
export REPORT_DIR

report_args=()
if [ "$no_report" -eq 0 ]; then
    # Only add --json-report if the plugin is importable in the venv.
    if "$PYTHON" -c "import pytest_jsonreport" >/dev/null 2>&1; then
        mkdir -p "$REPORT_DIR"
        report_args+=(--json-report --json-report-file "$REPORT_DIR/report.json")
    else
        echo "NOTE: pytest-json-report not importable; skipping report capture." >&2
        echo "      (install it into $PYTHON's venv to enable HTML/PDF reports)" >&2
        no_report=1
    fi
fi

cd "$TESTS_DIR"
# The suite owns the global TAP devices: two concurrent runs corrupt each
# other (observed as sporadic single-TC failures). Serialize via flock.
LOCK_FILE="/tmp/iso15118_conformance_suite.lock"
# Run pytest under the lock and capture its exit code -- it must be the exit
# code of this script (report generation below must never mask it).
set +e
flock --verbose "$LOCK_FILE" \
    "$PYTHON" -m pytest "${args[@]}" ${report_args[@]+"${report_args[@]}"} \
    --everest-prefix "$EVEREST_PREFIX" -rA
pytest_rc=$?
set -e

# Generate the HTML/PDF conformance report best-effort (never fatal, never
# masks the pytest exit code) once results are captured.
if [ "$no_report" -eq 0 ] && [ -f "$REPORT_DIR/report.json" ]; then
    echo "--- generating conformance report in $REPORT_DIR ---"
    "$PYTHON" "$SCRIPT_DIR/report/generate_report.py" --report-dir "$REPORT_DIR" \
        || echo "WARNING: conformance report generation failed (see above)." >&2
fi

exit "$pytest_rc"
