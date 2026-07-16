#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
#
# Interactive HW-mode runner for the ISO 15118 conformance suite.
#
# Boots NO EVerest: it launches the web backend (webui/server.py) which drives a
# real black-box charging station (the DUT) over the ChargeBridge cb_plc_ev TAP
# and the everest_api/1/ev_board_support/<id>/... MQTT API. Tests are selected
# and monitored from the browser UI. SIL mode (run.sh) is unaffected.
#
# Usage:
#   ./run_interactive.sh              # start the web UI, print the URL
#
# Environment overrides (defaults mirror run.sh):
#   SLAC_CONFORMANCE_EV_IFACE   EV-side TAP name          (default cb_plc_ev)
#   MQTT_SERVER_ADDRESS         broker host               (default 127.0.0.1)
#   MQTT_SERVER_PORT            broker port               (default 1883)
#   WEBUI_HOST / WEBUI_PORT     bind address              (default 127.0.0.1:15118)
#   EVEREST_PREFIX              exi codec / pki fixtures   (default build/dist)
#   CONFORMANCE_EV_BSP_MODULE   ev_board_support module id (default ev_bsp)
#
# NOTE: the per-run flock (/tmp/iso15118_conformance_suite.lock) is taken by the
# server per run, NOT here -- an idle server never blocks a SIL run.
#
# Prerequisites (checked below):
#   - the venv python
#   - an MQTT broker (mosquitto). If a real chargebridge rig shares the system
#     broker on 1883, use an isolated one: MQTT_SERVER_PORT=1884 ./run_interactive.sh
#   - the EV-side TAP device (created by the real ChargeBridge HW; there is no
#     EVSE TAP and no cb_tandem_sim in HW mode)
#   - CAP_NET_RAW on the venv python (raw SLAC over the TAP)
#   - EVEREST_PREFIX exists (the exi codec bridge / pki fixtures live there)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TESTS_DIR="$(dirname "$SCRIPT_DIR")"
REPO_ROOT="$(dirname "$TESTS_DIR")"

: "${SLAC_CONFORMANCE_EV_IFACE:=cb_plc_ev}"
: "${MQTT_SERVER_ADDRESS:=127.0.0.1}"
: "${MQTT_SERVER_PORT:=1883}"
: "${WEBUI_HOST:=127.0.0.1}"
: "${WEBUI_PORT:=15118}"
: "${EVEREST_PREFIX:=$REPO_ROOT/build/dist}"
: "${CONFORMANCE_EV_BSP_MODULE:=ev_bsp}"

PYTHON="$REPO_ROOT/build/venv/bin/python"
if [ ! -x "$PYTHON" ]; then
    echo "WARNING: venv python not found at $PYTHON, falling back to python3" >&2
    PYTHON=python3
fi

fail=0

# --- broker listening -------------------------------------------------------
if ! ss -tln | grep -q ":$MQTT_SERVER_PORT "; then
    echo "ERROR: no MQTT broker on port $MQTT_SERVER_PORT." >&2
    echo "       Start the system broker (systemctl start mosquitto) or run" >&2
    echo "       an isolated one:  /usr/sbin/mosquitto -p $MQTT_SERVER_PORT -d" >&2
    echo "       NOTE: if a real chargebridge rig is attached to the system" >&2
    echo "       broker, use an isolated port: MQTT_SERVER_PORT=1884 $0" >&2
    fail=1
fi

# --- EV TAP device ----------------------------------------------------------
# HW mode: only the EV-side TAP exists (the EVSE wire is inside the DUT). No
# cb_tandem_sim, no EVSE TAP.
if [ ! -d "/sys/class/net/$SLAC_CONFORMANCE_EV_IFACE" ]; then
    echo "ERROR: EV TAP device '$SLAC_CONFORMANCE_EV_IFACE' does not exist." >&2
    echo "       In HW mode this TAP is exposed by the real ChargeBridge HW." >&2
    echo "       Attach the ChargeBridge, or override SLAC_CONFORMANCE_EV_IFACE." >&2
    fail=1
fi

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
PYTHON313="$REPO_ROOT/build/venv/bin/python3.13"
if [ -f "$PYTHON313" ] && ! check_caps "$PYTHON313"; then
    echo "ERROR: $PYTHON313 has no file capabilities (lost after reinstall?)." >&2
    echo "       Re-apply with setcap, or if libcap-progs is not installed:" >&2
    echo "       gcc -O2 -o /tmp/mini_setcap $SCRIPT_DIR/tools/mini_setcap.c -lcap" >&2
    echo "       sudo /tmp/mini_setcap cap_net_raw+eip $PYTHON313" >&2
    fail=1
fi

# --- everest prefix (exi codec bridge / pki fixtures) -----------------------
if [ ! -d "$EVEREST_PREFIX" ]; then
    echo "ERROR: EVEREST_PREFIX '$EVEREST_PREFIX' does not exist." >&2
    echo "       The exi codec bridge and pki fixtures live under the install" >&2
    echo "       prefix. Build/install EVerest or set EVEREST_PREFIX." >&2
    fail=1
fi

[ "$fail" -ne 0 ] && exit 1

# ----------------------------------------------------------------------------
export SLAC_CONFORMANCE_EV_IFACE
export MQTT_SERVER_ADDRESS MQTT_SERVER_PORT
export WEBUI_HOST WEBUI_PORT
export EVEREST_PREFIX
export CONFORMANCE_EV_BSP_MODULE

echo "----------------------------------------------------------------------"
echo " ISO 15118 conformance interactive runner (HW mode)"
echo "   open:   http://$WEBUI_HOST:$WEBUI_PORT/"
echo "   broker: $MQTT_SERVER_ADDRESS:$MQTT_SERVER_PORT   EV TAP: $SLAC_CONFORMANCE_EV_IFACE"
echo "   prefix: $EVEREST_PREFIX"
echo "----------------------------------------------------------------------"

cd "$TESTS_DIR"
exec "$PYTHON" "$SCRIPT_DIR/webui/server.py"
