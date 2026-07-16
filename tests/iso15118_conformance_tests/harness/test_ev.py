# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ConformanceTestEv -- the ISO 15118-5 "Test System" EV behaviour model.

Owns the probe-module handle (to drive the EV control pilot via the ev_bsp
module and observe SECC state) and a PlcLink (to send/receive raw SLAC
HomePlug frames on cb_plc_ev). It deliberately does NOT use EvManager, so
malformed / mis-sequenced packets can be produced for negative tests.

Note: this file is named test_ev.py per the suite spec but contains no pytest
test items (its only class does not start with "Test"), so pytest collects
nothing from it.
"""

import asyncio
import base64
import contextlib
import logging
import os
import threading
import time

from .plc_link import PlcLink, UnexpectedSlacMessage
from .v2g import (
    SdpClient, V2gtpConnection, Iso2Session, iface_mac,
    SECURITY_NO_TRANSPORT, SECURITY_TLS, TRANSPORT_TCP,
)
from .slac_messages import (
    Defs,
    CmSetKeyReq, CmSetKeyCnf,
    CmSlacParmReq, CmSlacParmCnf,
    CmStartAttenCharInd,
    CmMnbcSoundInd,
    CmAttenProfileInd,
    CmAttenCharInd, CmAttenCharRsp,
    CmSlacMatchReq, CmSlacMatchCnf,
    CmValidateReq, CmValidateCnf,
    CmNwStatsReq, CmNwStatsCnf,
    build_frame, derive_nid_from_nmk,
    MESSAGE_BY_MMTYPE,
)
from . import pics
# Re-exported so the TC files keep `from harness.test_ev import
# PreconditionInconclusive`; the class itself lives in the dependency-light
# harness.verdict module so harness.operator can raise it without an import
# cycle back through this raw-socket-heavy module.
from .verdict import PreconditionInconclusive  # noqa: F401 (re-export)
from .operator import prompt_operator

logger = logging.getLogger(__name__)

DEFAULT_RUN_ID = bytes([0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08])

# Per-attempt acceptance window for REQ->CNF exchanges: the -3 EV-side wait
# timer plus the ONLY latency allowance the -5 ATS grants
# (par_CMN_Transmission_Delay = 0.25 s). The SECC's response time is enforced
# procedurally, exactly as the ATS does: initial REQ + C_EV_match_retry
# retries, each with this window; exhaustion => "matching FAILED".
ATTEMPT_WINDOW_S = (Defs.TT_MATCH_RESPONSE_MS
                    + Defs.TRANSMISSION_DELAY_MS) / 1000.0


# cb_tandem_sim runtime attenuation control topic (SIL-only). The sim's
# bsp_bridge subscribes to this unprefixed topic and forwards the integer dB
# value to the virtual PLC modem. See applications/cb_tandem_sim.
SIM_CTL_ATTENUATION_TOPIC = "cb_tandem_sim/ctl/attenuation_db"

# DummyTokenProviderManual injectable-token topic (SIL-only). When the AC SUT's
# token_provider module is DummyTokenProviderManual (module_id "token_provider",
# empty mqtt_topic -> default) it subscribes to this unprefixed external-MQTT
# topic and republishes the posted ProvidedIdToken on its auth_token_provider
# interface. The conformance suite forces mqtt_external_prefix="" (see conftest
# _neutralize_external_mqtt_prefix) so the topic is unprefixed. Used by the AC
# EIM-timing TCs (CmSlacParm_004 beforePlugin, PLCLinkStatus_001/_009 duringSlac)
# together with the ManualTokenProviderStrategy config adaption.
EIM_TOKEN_PROVIDER_TOPIC = "everest_api/token_provider/cmd/provide"

# ProvidedIdToken mirroring exactly what DummyTokenProvider auto-publishes (token
# "DEADBEEF", ISO14443, RFID = external identification means) so Auth /
# DummyTokenValidator accept it identically to the afterPlugin auto-auth path.
EIM_TOKEN_PAYLOAD = {
    "id_token": {"value": "DEADBEEF", "type": "ISO14443"},
    "authorization_type": "RFID",
    "parent_id_token": {"value": "DEADBEEF", "type": "ISO14443"},
}


def inject_eim_token(token: dict = None, topic: str = EIM_TOKEN_PROVIDER_TOPIC):
    """Publish a ProvidedIdToken on the DummyTokenProviderManual inject topic so
    an EIM authorization completes at a probe-chosen moment (before plug-in or
    during SLAC), instead of the DummyTokenProvider's automatic SessionStarted
    (afterPlugin) authorization. Uses a short-lived paho client on
    MQTT_SERVER_ADDRESS/MQTT_SERVER_PORT (defaults 127.0.0.1:1883), like
    set_sim_attenuation.

    HW mode has no injectable token provider inside the black-box DUT:
      - ``--dut-auth=free``: a timed EIM injection is impossible and a no-op
        would silently change the TC objective -> PreconditionInconclusive.
      - ``--dut-auth=operator``: surface a web-UI prompt asking the operator to
        authorize the session at the DUT now (best-effort timing)."""
    if os.environ.get("CONFORMANCE_MODE", "sil") == "hw":
        if os.environ.get("CONFORMANCE_DUT_AUTH", "free") == "operator":
            prompt_operator(
                "Authorize the charging session at the DUT NOW "
                "(present the RFID card / trigger the free-charging start).",
                timeout_s=120)
            return
        raise PreconditionInconclusive(
            "INCONCLUSIVE (EIM injection): a timed external-identification "
            "token injection is not possible against a free-charging black-box "
            "DUT; a no-op would silently change the TC objective. Re-run with "
            "--dut-auth=operator to authorize manually.")
    import json
    import paho.mqtt.publish as publish

    host = os.environ.get("MQTT_SERVER_ADDRESS", "127.0.0.1")
    port = int(os.environ.get("MQTT_SERVER_PORT", "1883"))
    payload = json.dumps(token if token is not None else EIM_TOKEN_PAYLOAD)
    publish.single(topic, payload=payload, hostname=host, port=port)
    logger.info("injected EIM ProvidedIdToken -> topic %s", topic)


def set_sim_attenuation(db: int):
    """SIL-only: set the cb_tandem_sim virtual PLC attenuation base at runtime.

    Publishes the plain-integer dB value (0..255) on SIM_CTL_ATTENUATION_TOPIC
    via a short-lived paho client, using MQTT_SERVER_ADDRESS/MQTT_SERVER_PORT
    from the environment (defaults 127.0.0.1:1883, like conftest). The sim
    clamps the range and updates the base attenuation used to synthesize
    CM_ATTEN_PROFILE.IND. Used by AttenChar_020.

    HW mode has no virtual attenuator: the physical PLC path attenuation is
    fixed, so AttenChar_020's par_SECC_attenuationDeviation objective (a
    resolvable increase of the mean attenuation) cannot be established ->
    PreconditionInconclusive.
    """
    if os.environ.get("CONFORMANCE_MODE", "sil") == "hw":
        raise PreconditionInconclusive(
            "INCONCLUSIVE (attenuation control): the virtual PLC attenuator is "
            "SIL-only for now; AttenChar_020's par_SECC_attenuationDeviation "
            "objective cannot be met with a fixed physical PLC path as of now "
            "and needs HW support to insert a 10dB attenuator in the CP signal "
            "path.")
    import paho.mqtt.publish as publish

    host = os.environ.get("MQTT_SERVER_ADDRESS", "127.0.0.1")
    port = int(os.environ.get("MQTT_SERVER_PORT", "1883"))
    publish.single(SIM_CTL_ATTENUATION_TOPIC, payload=str(int(db)),
                   hostname=host, port=port)
    logger.info("set sim attenuation base -> %d dB (topic %s)", int(db),
                SIM_CTL_ATTENUATION_TOPIC)


class ConformanceTestEv:
    """EV side of the SLAC conformance harness."""

    def __init__(self, driver, link: PlcLink, connection_ids=None,
                 exi_codec=None, ev_iface="cb_plc_ev"):
        # EV BSP driver (ProbeEvDriver in SIL, MqttEvDriver in HW). The raw
        # ProbeModule is exposed as .probe for the SIL-only PnC responder; it is
        # None on the MQTT driver (getattr fallback).
        self.driver = driver
        self.probe = getattr(driver, "probe", None)
        self.link = link
        self.mac = link.src_mac
        ids = connection_ids or {}
        self._ev_bsp = ids.get("ev_bsp", "ev_bsp")
        self._slac = ids.get("slac", "slac")
        self._evse_manager = ids.get("evse_manager", "evse_manager")

        # V2G layer (ISO 15118-4): populated once SLAC has matched and the HPGP
        # link is up. exi_codec is the exi_codec_bridge wrapper (may be None if
        # the bridge is unavailable, in which case the -4 tests skip).
        self._exi = exi_codec
        self._ev_iface = ev_iface
        self.sdp_response = None
        self.v2g_conn = None
        self.iso2 = None
        # Data-link readiness latch for SDP (see _ensure_dlink_ready): False
        # until the tester has observed the AVLN up AND dwelled the settle
        # margin; reset on set_key (re-key -> AVLN re-forms) and unplug.
        self._dlink_ready = False
        self._sdp_link_settle_s = float(
            os.environ.get("CONFORMANCE_SDP_LINK_SETTLE_S", "1.0"))

        # PnC provisioning responder state (see enable_pnc_provisioning): the
        # connection id of the SECC extensions interface and the PKI to answer with.
        self._pnc_connection_id = "iso15118_extensions"
        self._pnc_pki = None

        self._lock = threading.Lock()
        self._duty = None
        self.slac_states = []
        self.session_events = []

        # Timestamped control-pilot history: an append-only log of SUT-driven CP
        # changes, used by the AC TCs to measure duty-cycle sequences over time
        # (T_step_EF, 5%/nominal/X1 transitions, 5%-fallback counting). Each
        # entry is a 4-tuple (t_monotonic, kind, value, prev):
        #   kind "duty":  value = new cp_pwm_duty_cycle (%), prev = previous duty
        #                 (only appended when the duty actually CHANGES);
        #   kind "event": value = bsp_event state string (e.g. "F"), prev = None.
        # CP-state semantics as the cb_tandem_sim CP-wire model exposes them on
        # the EV side (see applications/cb_tandem_sim/src/bsp_bridge.cpp):
        #   duty == 100  -> X1 (static +12V, no PWM / oscillator "off");
        #   duty ~= 5    -> X2 5% HLC digital signal;
        #   8 <= duty <= 97 -> X2 nominal PWM;
        #   duty == 0    -> CP State E or F step. Only cp_state_F additionally
        #                   emits a bsp_event "F"; cp_state_E is observable ONLY
        #                   as duty 0 (the sim publishes no EV bsp_event for E).
        self.cp_history = []

        # Timing measurements recorded during the test, harvested by the
        # conformance-metadata fixture in conftest.py. Each entry is the dict
        # shape the report generator consumes (see suite README contract).
        self.measurements = []

    # -- conformance measurement recording --------------------------------
    # Map a -3 timer budget name to its value in milliseconds. NOTE: only the
    # pure ISO 15118-3 timer value goes here; the SIL margin the tests fold into
    # their assertion budgets must NOT be reported (the generator compares the
    # measured value against the standard budget).
    _BUDGET_MS = {
        "TT_match_response": Defs.TT_MATCH_RESPONSE_MS,
        "TT_EV_atten_results": Defs.TT_EV_ATTEN_RESULTS_MS,
        "TT_EVSE_match_MNBC": Defs.TT_EVSE_MATCH_MNBC_MS,
        "TT_match_join": Defs.TT_MATCH_JOIN_MS,
        "T_conn_max_comm": 8000,   # par_T_conn_max_comm = 8.0 s
        "T_conn_resume": 6000,     # par_T_conn_resume = 6.0 s
        "TP_match_leave": 1000,    # -3: max time to leave the logical network
        # ISO 15118-2/-4 V2G timers (Annex A.1). Standard budget values only; the
        # TCs fold their own SIL margin into their assertions but report the pure
        # value against these budgets.
        "V2G_SECC_Sequence_Timeout": 60000,
        "V2G_SECC_CommunicationSetup_Timeout": 20000,
        "CMN_TCP_Connection_Termination_Timeout": 5000,
        # Per-message EVCC send timeout (par_V2G_EVCC_Msg_Timeout_*, 2.0 s typical).
        "V2G_EVCC_Msg_Timeout": 2000,
        # SECC message-sequence performance time (Annex A.1). No fixed budget in
        # the ATS for a single PowerDelivery contactor round trip -- recorded for
        # visibility (no pass/fail gate).
        "V2G_SECC_Sequence_Performance_Time": None,
    }

    @staticmethod
    def _target_text(unit, target_min, target_max, expected, tolerance):
        """Human-readable target/range string for the report (unit appended)."""
        u = (" " + unit) if unit else ""
        if expected is not None and tolerance is not None:
            return f"{expected} ± {tolerance}{u}"
        if expected is not None:
            return f"= {expected}{u}"
        if target_min is not None and target_max is not None:
            return f"[{target_min}, {target_max}]{u}"
        if target_max is not None:
            return f"≤ {target_max}{u}"
        if target_min is not None:
            return f"≥ {target_min}{u}"
        return None

    def record_value(self, name, value, unit="", *, target_min=None,
                     target_max=None, expected=None, tolerance=None,
                     passed=None):
        """Record ANY quantity the test checks against a target/range.

        This is the general measurement API: `value` is the measured number
        (or string), `unit` its unit ("dB", "A", "V", "", ...). Provide the
        target as a range (`target_min`/`target_max`), an exact `expected`
        value, or `expected` with a `tolerance`. `passed` is derived from the
        target if not given explicitly (None target => informational, passed
        defaults True). Reported by the conformance PDF as a measurement row
        alongside the timing measurements. See record_measurement for timings.
        """
        if expected is not None and tolerance is not None:
            lo, hi = expected - tolerance, expected + tolerance
        else:
            lo, hi = target_min, target_max
        if passed is None:
            passed = True
            if isinstance(value, (int, float)):
                if lo is not None and value < lo:
                    passed = False
                if hi is not None and value > hi:
                    passed = False
                if expected is not None and tolerance is None and value != expected:
                    passed = False
        self.measurements.append({
            "name": name,
            "value": value,
            "unit": unit,
            "target": self._target_text(unit, target_min, target_max,
                                        expected, tolerance),
            "passed": passed,
        })

    def record_measurement(self, name, value_s, budget_name=None):
        """Record a latency measurement against an optional -3 timer budget.

        value_s is seconds (as computed in the harness); it is reported in ms.
        passed = value <= budget when a budget is set, else True. Emits the same
        unified measurement shape as record_value (value/unit/target/passed)
        plus the legacy value_ms/budget_ms keys for backward compatibility.
        """
        value_ms = round(value_s * 1000.0, 1)
        budget_ms = self._BUDGET_MS.get(budget_name) if budget_name else None
        passed = (value_ms <= budget_ms) if budget_ms is not None else True
        logger.info("MEAS    %s = %s ms%s", name, value_ms,
                    "" if budget_ms is None else
                    f" (budget {budget_ms} ms: {'OK' if passed else 'EXCEEDED'})")
        target = None
        if budget_ms is not None:
            label = f" ({budget_name})" if budget_name else ""
            target = f"≤ {budget_ms} ms{label}"
        elif budget_name:
            target = f"{budget_name} (informational)"
        self.measurements.append({
            "name": name,
            "value": value_ms,
            "unit": "ms",
            "target": target,
            "passed": passed,
            # legacy keys (kept for older report.json consumers):
            "value_ms": value_ms,
            "budget_ms": budget_ms,
            "budget_name": budget_name,
        })

    # -- driver subscriptions (register BEFORE driver.start()) -------------
    def setup_subscriptions(self):
        # SUT-driven CP observations: available on both back-ends (wire/MQTT).
        self.driver.subscribe_bsp_measurement(self._on_bsp_measurement)
        self.driver.subscribe_bsp_event(self._on_bsp_event)
        # SUT-internal MQTT observations (slac state, session events, forwarded
        # PnC requests) exist only in SIL. In HW mode they degrade to wire-level
        # evidence: slac_state is inferred (see wait_for_slac_state / plug_in),
        # session_event is unused by any TC, and the DUT answers CertInstall
        # via its own backend.
        if not self.driver.supports_internal_state:
            return
        self.driver.subscribe_internal(self._slac, "state", self._on_slac_state)
        self.driver.subscribe_internal(self._evse_manager, "session_event",
                                       self._on_session_event)
        # PnC provisioning responder: subscribe to the SECC's forwarded
        # CertificateInstallationReq iff the test wired the extensions connection.
        # The subscription MUST be registered here (pre-start); the actual PKI is
        # supplied later by enable_pnc_provisioning(). Handler is a no-op until then.
        if self._pnc_connection_id in getattr(self.probe, "_setup").connections:
            self.driver.subscribe_internal(
                self._pnc_connection_id, "iso15118_certificate_request",
                self._on_iso15118_certificate_request)

    # Duty deltas below this (%) are treated as float noise, not a real change.
    _DUTY_EPS = 0.01

    def _on_bsp_measurement(self, msg):
        try:
            duty = msg.get("cp_pwm_duty_cycle")
        except AttributeError:
            duty = None
        if duty is not None:
            with self._lock:
                prev = self._duty
                if prev is None or abs(duty - prev) > self._DUTY_EPS:
                    self.cp_history.append(
                        (time.monotonic(), "duty", duty, prev))
                self._duty = duty

    def _on_bsp_event(self, msg):
        # var type is /board_support_common#/BspEvent -> {"event": "<A..F>"}.
        try:
            event = msg.get("event")
        except AttributeError:
            event = msg if isinstance(msg, str) else None
        if event is not None:
            with self._lock:
                self.cp_history.append((time.monotonic(), "event", event, None))
            logger.info("EV-side CP bsp_event -> %s", event)

    def _on_slac_state(self, msg):
        # var type is a plain string enum (UNMATCHED/MATCHING/MATCHED)
        state = msg if isinstance(msg, str) else msg.get("state", msg)
        with self._lock:
            self.slac_states.append(state)
        logger.info("SECC slac state -> %s", state)

    def _on_session_event(self, msg):
        try:
            event = msg.get("event")
        except AttributeError:
            event = None
        if event is not None:
            with self._lock:
                self.session_events.append(event)

    # -- observation helpers ----------------------------------------------
    @property
    def duty(self):
        with self._lock:
            return self._duty

    def slac_state(self):
        with self._lock:
            return self.slac_states[-1] if self.slac_states else None

    def session_event_types(self):
        with self._lock:
            return list(self.session_events)

    async def wait_for_slac_state(self, state: str, timeout_s: float = 15.0):
        if self.driver.supports_internal_state:
            # SIL: the probe-observed SECC slac state is authoritative and
            # strictly per-instance (unchanged behaviour).
            deadline = time.monotonic() + timeout_s
            while time.monotonic() < deadline:
                with self._lock:
                    if state in self.slac_states:
                        return
                await asyncio.sleep(0.1)
            raise TimeoutError(
                f"SECC slac state '{state}' not reached within {timeout_s}s; "
                f"observed {self.slac_states}")
        # HW: no SUT-internal state. Infer it from the same wire-level
        # observables the -5 ATS uses at the tester's PLC node:
        #   MATCHED   -> the SUT's node joined the logical network (CM_NW_STATS);
        #   UNMATCHED -> it left it;
        #   MATCHING  -> the CP-level entering-matching signal (5%/nominal duty)
        #                the caller already gates on -- nothing further to await.
        if state == "MATCHED":
            await self.wait_until_in_network(timeout_s)
        elif state == "UNMATCHED":
            await self.wait_until_left_network(timeout_s)
        with self._lock:
            self.slac_states.append(state)

    def clear_cp_history(self):
        """Discard the accumulated CP history (and the last-seen duty used for
        change detection). Call at the start of an AC observation window so the
        subsequent duty_periods()/wait_for_* only see fresh SUT-driven CP
        activity."""
        with self._lock:
            self.cp_history = []
            self._duty = None

    def duty_periods(self):
        """Derived list of (duty_value, t_start, t_end) periods from the CP
        history, one per distinct duty level, in order. t_end is the monotonic
        time of the next duty change; the final (ongoing) period has t_end=None.

        Lets a test measure a period's length (e.g. a duty==0 CP E/F step must
        last T_step_EF = 4..8 s) and count 5%-fallback sequences (AC_CmSlacParm
        _002: number of 5% duty periods limited to 2, then oscillator shutdown =
        a final duty 100% (X1) or 0). bsp_event entries are ignored here; use
        wait_for_cp_event()/cp_history for those."""
        with self._lock:
            duty_log = [(t, v) for (t, kind, v, _prev) in self.cp_history
                        if kind == "duty"]
        periods = []
        for i, (t, v) in enumerate(duty_log):
            t_end = duty_log[i + 1][0] if i + 1 < len(duty_log) else None
            periods.append((v, t, t_end))
        return periods

    async def wait_for_duty(self, target_pct, tol=1.5, timeout_s=15.0):
        """Wait until the SUT-driven CP PWM duty is within +/-tol of target_pct.
        Returns the observed duty. Public generalization of _wait_for_duty:
        target 5 (X2 5%), 100 (X1), 0 (E/F step); for the nominal RANGE use
        wait_for_nominal_duty()."""
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            d = self.duty
            if d is not None and abs(d - target_pct) <= tol:
                return d
            await asyncio.sleep(0.1)
        raise TimeoutError(
            f"CP PWM duty ~{target_pct}% (tol {tol}) not observed within "
            f"{timeout_s}s (last={self.duty})")

    async def wait_for_nominal_duty(self, timeout_s=15.0, lo=8.0, hi=97.0):
        """Wait until the SUT applies a NOMINAL CP PWM duty, i.e. in the IEC
        61851 nominal range [lo, hi] (default 8..97 %), which excludes the 5%
        HLC signal and 100% X1. Returns the observed duty."""
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            d = self.duty
            if d is not None and lo <= d <= hi:
                return d
            await asyncio.sleep(0.1)
        raise TimeoutError(
            f"nominal CP PWM duty in [{lo},{hi}]% not observed within "
            f"{timeout_s}s (last={self.duty})")

    async def wait_for_cp_event(self, state, timeout_s=15.0):
        """Wait for a SUT-driven CP bsp_event equal to ``state`` (e.g. "F").
        Returns the monotonic time it was observed.

        NOTE: the cb_tandem_sim CP-wire model only emits an EV-side bsp_event
        for cp_state_F; a CP State E step is observable only as a duty==0 period
        (use wait_for_duty(0)/duty_periods()), not as an event."""
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            with self._lock:
                for (t, kind, value, _prev) in self.cp_history:
                    if kind == "event" and value == state:
                        return t
            await asyncio.sleep(0.1)
        with self._lock:
            seen = [v for (_t, kind, v, _p) in self.cp_history
                    if kind == "event"]
        raise TimeoutError(
            f"CP bsp_event '{state}' not observed within {timeout_s}s "
            f"(events seen: {seen})")

    async def _wait_for_duty(self, target=5.0, tol=1.5, timeout_s=15.0):
        # Backward-compatible thin wrapper over wait_for_duty (used by plug_in).
        return await self.wait_for_duty(target, tol=tol, timeout_s=timeout_s)

    # -- continuous CP monitoring (ATS HAL_61851_Listener analog) ----------
    def cp_activity(self, t_from, t_to=None):
        """Snapshot of cp_history entries with t_from <= t <= t_to (now if
        None). The EV-side board support (cb_tandem_sim and real hardware
        alike) samples the CP continuously (~1 ms) and publishes a
        measurement/event on EVERY change, so the timestamped history is a
        complete record of the window — scanning it post-hoc is equivalent
        to the ATS's live IEC 61851 listener."""
        t_to = time.monotonic() if t_to is None else t_to
        with self._lock:
            return [e for e in self.cp_history if t_from <= e[0] <= t_to]

    def assert_cp_supply_held(self, t_from, t_to=None, phase="sleep phase"):
        """'The SUT shall not turn off the +12 V supply during the sleeping
        phase': a supply drop surfaces on the EV side as a CP state change —
        E (0 V; observable as a duty-0 measurement), F (-12 V; bsp_event
        "F"), or A. No such entry in the window == the +12 V supply stayed
        up, exactly how a real EV-side test board detects it."""
        bad = [(round(e[0] - t_from, 3), e[1], e[2])
               for e in self.cp_activity(t_from, t_to)
               if (e[1] == "event" and e[2] in ("E", "F", "A"))
               or (e[1] == "duty" and e[2] is not None and abs(e[2]) < 0.5)]
        assert not bad, \
            (f"+12 V supply not held during the {phase}: EV-side CP reported "
             f"a drop-consistent state change {bad} (offsets in s)")

    def assert_cp_duty_within(self, t_from, valid, t_to=None, phase=""):
        """Continuous per-phase CP validity (the ATS runs a persistent
        IEC 61851 listener with per-phase valid duty ranges; any invalid duty
        at any instant fails). ``valid`` is a predicate over the duty (%).
        Scans every duty measurement in the window — see cp_activity for why
        this equals a live listener on this rig."""
        bad = [(round(e[0] - t_from, 3), e[2])
               for e in self.cp_activity(t_from, t_to)
               if e[1] == "duty" and e[2] is not None and not valid(e[2])]
        assert not bad, \
            (f"invalid CP duty during {phase or 'the observation window'}: "
             f"{bad} (offset s, duty %)")

    # -- low level frame TX ------------------------------------------------
    def _dst(self):
        return self.link.evse_mac if self.link.evse_mac else Defs.BROADCAST_MAC

    def _src_mac(self, session=None):
        """Source MAC to send from: a VirtualEvSession's spoofed MAC, or this
        EV's own MAC when session is None."""
        return session.mac if session is not None else self.mac

    def _send(self, msg, session=None):
        # NW-stats polls run at 10 Hz during link waits -- keep them out of
        # the INFO narration.
        level = (logging.DEBUG if isinstance(msg, CmNwStatsReq)
                 else logging.INFO)
        logger.log(level, "SLAC --> %s", type(msg).__name__)
        frame = build_frame(self._dst(), self._src_mac(session), msg.MMTYPE,
                            msg.pack())
        self.link.send(frame)

    async def _expect(self, mm_type, timeout_s, predicate=None, dst_mac=None,
                      strict=False, ignore=(), on_ignored=None,
                      restart_on_ignored=False):
        result = await asyncio.to_thread(self.link.expect, mm_type, timeout_s,
                                         predicate, dst_mac, strict, ignore,
                                         on_ignored, restart_on_ignored)
        frame = result[0] if isinstance(result, tuple) else result
        if frame is not None:
            cls = MESSAGE_BY_MMTYPE.get(frame.mmtype)
            level = (logging.DEBUG if cls is CmNwStatsCnf else logging.INFO)
            logger.log(level, "SLAC <-- %s",
                       cls.__name__ if cls else f"mmtype 0x{frame.mmtype:04X}")
        return result

    def _late_atten_char_ind_answer(self, run_id, session=None):
        """The ATS's explicit repeat branch for a late CM_ATTEN_CHAR.IND
        retransmission while awaiting a CNF (CmSlacMatch/CmValidate Annex E
        functions): answer it with a fresh CM_ATTEN_CHAR.RSP (Acvarfield with
        the tester MAC + current runID) — the caller also restarts the
        TT_match_response window (tc_TT_match_response.stop/.start before
        `repeat`). Returns a callback for expect(on_ignored=...)."""
        src = self._src_mac(session)

        def _answer(frame):
            logger.info("late CM_ATTEN_CHAR.IND retransmission -> fresh RSP "
                        "(ATS repeat branch)")
            rsp = CmAttenCharRsp(run_id=run_id, source_address=src,
                                 result=Defs.CM_ATTEN_CHAR_RSP_RESULT)
            self._send(rsp, session=session)

        return _answer

    # -- pre-conditions / behaviours --------------------------------------
    async def plug_in(self, cp_state: str = "B", duty_timeout_s: float = 30.0,
                      wait_matching: bool = True, wait_five_percent: bool = True):
        """f_SECC_CMN_PR_StateB_001: enable EV BSP, apply CP state B, wait
        until the SECC applies ~5% PWM (DC HLC). Optionally step to C/D.

        The 5% duty check alone is not a reliable gate: the sim's CP wire may
        still report the previous test's 5% while the fresh SUT instance is
        still booting (its EvseManager takes several seconds to reach "ready"
        and only then processes CP B and starts SLAC). The SECC slac state
        (probe-observed, strictly per-instance) reaching MATCHING is the
        authoritative signal that ENTER_BCD happened and CM_SLAC_PARM.REQ
        will be answered.

        ``wait_five_percent=False`` skips the 5% duty gate (and the MATCHING
        gate): used when an EIM authorization is already present at plug-in
        (EIMDone := beforePlugin), where the SUT steps CP E/F straight to a
        nominal (basic-charging) duty instead of settling at the 5% HLC duty."""
        await self.bsp_enable(True)
        await self.set_cp_state("B")
        # SIL: the probe-observed MATCHING gate (strictly per-instance) absorbs
        # SUT boot before the 5% duty check. HW has no such signal; the 5% duty
        # wait below is the authoritative CP-level precondition instead.
        if (wait_matching and wait_five_percent
                and self.driver.supports_internal_state):
            await self.wait_for_slac_state("MATCHING",
                                           timeout_s=duty_timeout_s)
        if wait_five_percent:
            await self._wait_for_duty(target=5.0, timeout_s=duty_timeout_s)
            if not self.driver.supports_internal_state:
                # HW: the 5% HLC duty is the entering-matching observable; record
                # the inferred state so wait_for_slac_state("MATCHING") is met.
                with self._lock:
                    self.slac_states.append("MATCHING")
        if cp_state != "B":
            await self.set_cp_state(cp_state)
            await asyncio.sleep(0.3)

    async def bsp_enable(self, value: bool):
        """Public passthrough to the ev_bsp ``enable`` command. Enables (or
        disables) the EV board support before/after applying a CP state,
        independently of plug_in()/unplug()."""
        await self.driver.enable(value)

    async def unplug(self):
        self._dlink_ready = False
        try:
            await self.driver.set_cp_state("A")
            await self.driver.enable(False)
            if not self.driver.supports_internal_state:
                # HW: unplug drops the SUT out of the logical network; record the
                # inferred UNMATCHED so wait_for_slac_state("UNMATCHED") is met.
                with self._lock:
                    self.slac_states.append("UNMATCHED")
        finally:
            self.link.drain()

    async def set_cp_state(self, state: str):
        """Public passthrough to the ev_bsp ``set_cp_state`` command (states
        A..E). Lets a test drop the control pilot to a given state mid-sequence
        (e.g. CP A to unplug), independently of plug_in()/unplug()."""
        logger.info("CP  --> state %s", state)
        await self.driver.set_cp_state(state)

    # -- Annex F receive-template predicates (field-exact) ------------------
    @staticmethod
    def parm_cnf_matches(cnf, run_id, forwarding_sta) -> bool:
        """md_CMN_CMN_CmSlacParmCnf_001: every fixed field of the template.
        A CNF failing this is a TTCN template mismatch -> ATS catch-all."""
        return (cnf is not None
                and cnf.application_type == Defs.COMMON_APPLICATION_TYPE
                and cnf.security_type == Defs.COMMON_SECURITY_TYPE
                and bytes(cnf.run_id) == bytes(run_id)
                and bytes(cnf.m_sound_target) == b"\xff" * 6
                and cnf.num_sounds == Defs.CM_SLAC_PARM_CNF_NUM_SOUNDS
                and cnf.timeout == Defs.CM_SLAC_PARM_CNF_TIMEOUT
                and cnf.resp_type == Defs.CM_SLAC_PARM_CNF_RESP_TYPE
                and bytes(cnf.forwarding_sta) == bytes(forwarding_sta))

    @staticmethod
    def match_cnf_matches(cnf, run_id, pev_mac, evse_mac) -> bool:
        """md_CMN_CMN_CmSlacMatchCnf_001: fixed fields incl. the zero pevid/
        evseid/res0/res1 the template pins; NID/NMK are template wildcards."""
        return (cnf is not None
                and cnf.application_type == Defs.COMMON_APPLICATION_TYPE
                and cnf.security_type == Defs.COMMON_SECURITY_TYPE
                and cnf.mvf_length == Defs.CM_SLAC_MATCH_CNF_MVF_LENGTH
                and bytes(cnf.pev_id) == b"\x00" * Defs.STATION_ID_LEN
                and bytes(cnf.evse_id) == b"\x00" * Defs.STATION_ID_LEN
                and bytes(cnf.pev_mac) == bytes(pev_mac)
                and bytes(cnf.evse_mac) == bytes(evse_mac)
                and bytes(cnf.run_id) == bytes(run_id)
                and bytes(cnf._reserved) == b"\x00" * 8
                and cnf._reserved2 == 0x00)

    @staticmethod
    def atten_char_ind_matches(ind, run_id, source_address) -> bool:
        """mdw_SECC_CMN_CmAttenCharInd_001: fixed fields (appheader 00/00,
        17-byte zero SOURCE_ID/RESP_ID, num_groups '3A'H); num_sounds is a
        template wildcard in the -5 invocations."""
        return (ind is not None
                and ind.application_type == Defs.COMMON_APPLICATION_TYPE
                and ind.security_type == Defs.COMMON_SECURITY_TYPE
                and bytes(ind.source_address) == bytes(source_address)
                and bytes(ind.run_id) == bytes(run_id)
                and bytes(ind.source_id) == b"\x00" * Defs.STATION_ID_LEN
                and bytes(ind.resp_id) == b"\x00" * Defs.STATION_ID_LEN
                and ind.num_groups == Defs.AAG_LIST_LEN)

    # -- precondition verdict mapping ----------------------------------------
    @contextlib.contextmanager
    def precondition(self, phase: str = "GoodCase precondition"):
        """Map failures inside a precondition phase to INCONCLUSIVE.

        The ATS invokes behavior functions from precondition chains with the
        `inconc` verdict parameter: invalid traffic or timeouts there make the
        TC inconclusive, not failed. Wrap precondition phases (`good_case`
        calls etc.) so pytest reports them as errors marked INCONCLUSIVE
        instead of behavior FAILs (never a PASS either way)."""
        try:
            yield
        except (UnexpectedSlacMessage, TimeoutError, AssertionError) as exc:
            raise PreconditionInconclusive(
                f"INCONCLUSIVE ({phase}): {exc}") from exc

    async def slac_parm(self, run_id=DEFAULT_RUN_ID, application_type=0,
                        security_type=0, wait=True,
                        timeout_s=None, session=None, retries=None,
                        strict=True, **overrides):
        """CM_SLAC_PARM exchange per the ATS procedure.

        Sends CM_SLAC_PARM.REQ and (with ``wait``) awaits a CNF matching the
        full Annex F template within TT_match_response +
        par_CMN_Transmission_Delay; on expiry the REQ is retransmitted, up to
        C_EV_match_retry times (``retries``); exhaustion raises TimeoutError
        ("matching FAILED"), exactly like the ATS retry loop. ``strict``
        applies the Annex E catch-all to the wait window (any other A.9-set
        frame, or a CNF failing the template, is a failure). Returns
        (CmSlacParmCnf, latency_of_answered_attempt_s).

        Pass ``session`` (a VirtualEvSession) to send from a spoofed EV MAC
        and demux the CNF addressed back to it (parallel-session tests)."""
        src = self._src_mac(session)
        window = ATTEMPT_WINDOW_S if timeout_s is None else timeout_s
        attempts = 1 + (Defs.C_EV_MATCH_RETRY if retries is None else retries)
        req = CmSlacParmReq(application_type=application_type,
                            security_type=security_type, run_id=run_id,
                            **overrides)
        last_exc = None
        for _ in range(attempts):
            t0 = time.monotonic()
            self._send(req, session=session)
            if not wait:
                return None, None
            try:
                frame, rx = await self._expect(
                    CmSlacParmCnf.MMTYPE, window,
                    predicate=lambda f: self.parm_cnf_matches(
                        f.decode(), run_id, src),
                    dst_mac=src if session is not None else None,
                    strict=strict)
            except TimeoutError as exc:
                last_exc = exc
                continue
            latency = rx - t0
            self.record_measurement("CM_SLAC_PARM.CNF response time", latency,
                                    "TT_match_response")
            return frame.decode(), latency
        raise TimeoutError(
            f"no valid CM_SLAC_PARM.CNF after {attempts} attempts of "
            f"{window:.2f}s (TT_match_response + transmission delay): "
            f"matching FAILED") from last_exc

    async def slac_parm_until_ready(self, run_id=DEFAULT_RUN_ID,
                                    deadline_s=None, session=None,
                                    **overrides):
        """f_SECC_CMN_TB_VTB_CmSlacParm_001's outer loop: keep sending
        CM_SLAC_PARM.REQ attempts until a valid CNF arrives or
        TT_matching_repetition (10 s + transmission delay) expires — the ATS
        bound on SUT readiness after CP state B. Used as the SLAC-parameter
        precondition instead of gating on SUT-internal (MQTT) state."""
        deadline = (Defs.TT_MATCHING_REPETITION_MS
                    + Defs.TRANSMISSION_DELAY_MS) / 1000.0 \
            if deadline_s is None else deadline_s
        t_end = time.monotonic() + deadline
        last_exc = None
        while time.monotonic() < t_end:
            try:
                return await self.slac_parm(run_id=run_id, session=session,
                                            **overrides)
            except TimeoutError as exc:
                last_exc = exc
                continue
        raise TimeoutError(
            f"TT_matching_repetition ({deadline:.2f}s) expired without a "
            f"valid CM_SLAC_PARM.CNF") from last_exc

    async def start_atten_char(self, run_id=DEFAULT_RUN_ID,
                              num_sounds=Defs.CM_SLAC_PARM_CNF_NUM_SOUNDS,
                              timeout=Defs.CM_SLAC_PARM_CNF_TIMEOUT,
                              resp_type=Defs.CM_SLAC_PARM_CNF_RESP_TYPE,
                              session=None, **overrides):
        src_mac = self._src_mac(session)
        overrides.setdefault("forwarding_sta", src_mac)
        msg = CmStartAttenCharInd(num_sounds=num_sounds, timeout=timeout,
                                  resp_type=resp_type, run_id=run_id,
                                  **overrides)
        self._send(msg, session=session)

    async def mnbc_sound(self, run_id=DEFAULT_RUN_ID, remaining_sound_count=0,
                        inject_profile=False, profile_db=25, session=None,
                        **overrides):
        src_mac = self._src_mac(session)
        msg = CmMnbcSoundInd(remaining_sound_count=remaining_sound_count,
                             run_id=run_id, **overrides)
        self._send(msg, session=session)
        if inject_profile:
            # SIL-only: synthesize the CM_ATTEN_PROFILE.IND toward the EVSE
            # (normally produced by the sim's virtual modem).
            prof = CmAttenProfileInd(pev_mac=src_mac,
                                     num_groups=Defs.AAG_LIST_LEN,
                                     aag=bytes([profile_db]) * Defs.AAG_LIST_LEN)
            self._send(prof, session=session)

    async def atten_char_rsp(self, run_id=DEFAULT_RUN_ID, session=None,
                             **overrides):
        overrides.setdefault("source_address", self._src_mac(session))
        overrides.setdefault("result", Defs.CM_ATTEN_CHAR_RSP_RESULT)
        msg = CmAttenCharRsp(run_id=run_id, **overrides)
        self._send(msg, session=session)

    async def sounding(self, run_id=DEFAULT_RUN_ID,
                      n_start_atten=Defs.C_EV_START_ATTEN_CHAR_INDS,
                      n_sounds=Defs.CM_SLAC_PARM_CNF_NUM_SOUNDS,
                      inject_profiles=False, profile_db=25,
                      atten_char_timeout_s=None, session=None):
        """f_SECC_CMN_PR_AttenuationCharacterization_001: 3x START_ATTEN_CHAR
        + N x MNBC_SOUND (decrementing countdown), then wait for the SECC's
        CM_ATTEN_CHAR.IND matching the full Annex F template, within
        TT_EV_atten_results (+ transmission delay) measured from the FIRST
        START_ATTEN_CHAR — a TimeoutError is the -3 conformance failure.
        Returns (CmAttenCharInd, latency_s).

        Pass ``session`` (a VirtualEvSession) to run the sounding from a
        spoofed EV MAC and demux the CM_ATTEN_CHAR.IND addressed to it."""
        src = self._src_mac(session)
        interval = Defs.TP_EV_BATCH_MSG_INTERVAL_MS / 1000.0
        # tc_TT_EV_atten_results is started before the FIRST
        # CM_START_ATTEN_CHAR.IND (Annex E f_..._001); the IND must arrive
        # within 1.2 s + the transmission-delay allowance of that instant.
        budget_s = ((Defs.TT_EV_ATTEN_RESULTS_MS + Defs.TRANSMISSION_DELAY_MS)
                    / 1000.0 if atten_char_timeout_s is None
                    else atten_char_timeout_s)
        t0 = time.monotonic()
        for _ in range(n_start_atten):
            await self.start_atten_char(run_id=run_id, num_sounds=n_sounds,
                                        session=session)
            await asyncio.sleep(interval)
        for i in range(n_sounds):
            remaining = n_sounds - 1 - i
            await self.mnbc_sound(run_id=run_id, remaining_sound_count=remaining,
                                  inject_profile=inject_profiles,
                                  profile_db=profile_db, session=session)
            await asyncio.sleep(interval)
        remaining_s = max(0.0, budget_s - (time.monotonic() - t0))
        # The mirrored Annex E alts explicitly `repeat` on late
        # CM_SLAC_PARM.CNF and CM_ATTEN_PROFILE.IND while awaiting the
        # CM_ATTEN_CHAR.IND — tolerate exactly those.
        frame, rx = await self._expect(
            CmAttenCharInd.MMTYPE, remaining_s,
            predicate=lambda f: self.atten_char_ind_matches(
                f.decode(), run_id, src),
            dst_mac=src if session is not None else None,
            strict=True,
            ignore=(Defs.MMTYPE_CM_SLAC_PARAM, Defs.MMTYPE_CM_ATTEN_PROFILE))
        latency = rx - t0
        self.record_measurement("CM_ATTEN_CHAR.IND after sounding", latency,
                                "TT_EV_atten_results")
        return frame.decode(), latency

    async def slac_match(self, run_id=DEFAULT_RUN_ID, wait=True,
                        timeout_s=None, session=None, retries=None,
                        strict=True, **overrides):
        """CM_SLAC_MATCH exchange per the ATS procedure.

        Sends CM_SLAC_MATCH.REQ and (with ``wait``) awaits a CNF matching the
        full Annex F template within TT_match_response + transmission delay,
        retransmitting up to C_EV_match_retry times; exhaustion raises
        TimeoutError ("matching FAILED"). A late CM_ATTEN_CHAR.IND
        retransmission is ANSWERED with a fresh RSP and the response window
        restarts, exactly like the Annex E functions' explicit repeat branch.
        Returns (CmSlacMatchCnf, latency_s).

        Pass ``session`` (a VirtualEvSession) to match from a spoofed EV MAC."""
        src_mac = self._src_mac(session)
        evse_mac = overrides.pop("evse_mac", self.link.evse_mac)
        assert evse_mac is not None, (
            "EVSE MAC unknown: no EVSE frame observed yet to learn it from")
        overrides.setdefault("pev_mac", src_mac)
        overrides.setdefault("pev_id", b"\x00" * Defs.STATION_ID_LEN)
        overrides.setdefault("evse_id", b"\x00" * Defs.STATION_ID_LEN)
        req = CmSlacMatchReq(evse_mac=evse_mac, run_id=run_id, **overrides)
        window = ATTEMPT_WINDOW_S if timeout_s is None else timeout_s
        attempts = 1 + (Defs.C_EV_MATCH_RETRY if retries is None else retries)
        pev_mac = overrides.get("pev_mac", src_mac)
        last_exc = None
        for _ in range(attempts):
            t0 = time.monotonic()
            self._send(req, session=session)
            if not wait:
                return None, None
            try:
                frame, rx = await self._expect(
                    CmSlacMatchCnf.MMTYPE, window,
                    predicate=lambda f: self.match_cnf_matches(
                        f.decode(), run_id, pev_mac, evse_mac),
                    dst_mac=src_mac if session is not None else None,
                    strict=strict,
                    ignore=(Defs.MMTYPE_CM_ATTEN_CHAR,),
                    on_ignored=self._late_atten_char_ind_answer(run_id,
                                                                session),
                    restart_on_ignored=True)
            except TimeoutError as exc:
                last_exc = exc
                continue
            latency = rx - t0
            self.record_measurement("CM_SLAC_MATCH.CNF response time", latency,
                                    "TT_match_response")
            return frame.decode(), latency
        raise TimeoutError(
            f"no valid CM_SLAC_MATCH.CNF after {attempts} attempts of "
            f"{window:.2f}s: matching FAILED") from last_exc

    async def set_key(self, nmk, timeout_s=1.0, **overrides):
        """Program the EV-side virtual PLC modem with the session NMK.

        Emulates the real EV host reacting to CM_SLAC_MATCH.CNF: it sends a
        CM_SET_KEY.REQ to its own modem chip (same field layout as the EVSE
        FSM's create_cm_set_key_req) and waits for the CM_SET_KEY.CNF from the
        virtual modem. Programming both modems with the same NMK is what brings
        the simulated HPGP logical-network link up, which the SECC now requires
        (link_status_detection) before transitioning to MATCHED.

        Returns the CmSetKeyCnf.
        """
        nmk = bytes(nmk)
        # Re-keying the modem tears down / re-forms the AVLN: any prior
        # link-readiness observation is stale.
        self._dlink_ready = False
        # Field layout mirrors slac::fsm::evse::create_cm_set_key_req: key_type
        # NMK, pid HLE, new_eks NMK_KNOWN_TO_STA (all CmSetKeyReq defaults),
        # nonces/prn/pmn/cco_capability unused (0, the codec defaults), NID
        # derived from the NMK.
        req = CmSetKeyReq(new_key=nmk, nid=derive_nid_from_nmk(nmk), **overrides)
        t0 = time.monotonic()
        self._send(req)
        frame, rx = await self._expect(CmSetKeyCnf.MMTYPE, timeout_s)
        self.record_measurement("CM_SET_KEY.CNF response time", rx - t0)
        return frame.decode()

    # -- logical-network observation at the Test System's PLC node ----------
    async def nw_stats(self, timeout_s=None, strict=False):
        """CM_NW_STATS.REQ to the Test System's OWN PLC node
        (par_testSystem_plc_node_mac) -> CmNwStatsCnf within
        par_TT_link_status_response (5 s).

        The -5 observable for logical-network membership at the tester's node
        (f_SECC_CMN_TB_VTB_PLCLinkStatus_008 / Annex F F.1.9): the CNF lists
        the OTHER stations sharing the node's AVLN — non-empty (template _001)
        while the SUT's node is joined, empty (template _002) once it has
        left. Wire-level; works identically with real PLC chips. ``strict``
        applies the _008 alt-block catch-all to the wait window."""
        window = (Defs.TT_LINK_STATUS_RESPONSE_MS / 1000.0
                  if timeout_s is None else timeout_s)
        req = CmNwStatsReq()
        self.link.send(build_frame(pics.TEST_SYSTEM_PLC_NODE_MAC, self.mac,
                                   req.MMTYPE, req.pack()))
        frame, _rx = await self._expect(CmNwStatsCnf.MMTYPE, window,
                                        strict=strict)
        return frame.decode()

    async def wait_until_in_network(self, observe_s, poll_s=0.1):
        """Poll the tester-node membership until the SUT's node appears
        (f_SECC_getPLCLinkEstablishment analog: the tester's node sees the
        data link up). Returns the elapsed seconds; the caller asserts it
        against the standard's bound (e.g. TT_match_join). Raises
        TimeoutError after ``observe_s``."""
        t0 = time.monotonic()
        deadline = t0 + observe_s
        while time.monotonic() < deadline:
            cnf = await self.nw_stats()
            if cnf.num_stas > 0:
                return time.monotonic() - t0
            await asyncio.sleep(poll_s)
        raise TimeoutError(
            f"tester-node logical network still empty after {observe_s}s "
            f"(CM_NW_STATS numStas == 0): data link never established")

    async def wait_until_left_network(self, observe_s=10.0, poll_s=0.1):
        """Poll the tester-node membership until the SUT's node is gone
        (f_SECC_getPLCLinkTermination analog). Returns the elapsed seconds;
        the caller asserts it against the standard's bound (TP_match_leave +
        transmission delay). The observation window is longer than the bound
        only so a too-slow leave is reported with its real number."""
        t0 = time.monotonic()
        deadline = t0 + observe_s
        while time.monotonic() < deadline:
            cnf = await self.nw_stats()
            if cnf.num_stas == 0:
                return time.monotonic() - t0
            await asyncio.sleep(poll_s)
        raise TimeoutError(
            f"the SUT's node is still in the tester-node logical network "
            f"after {observe_s}s (CM_NW_STATS numStas > 0)")

    async def check_leaving_logical_network(self, ignore=()):
        """f_SECC_CMN_TB_VTB_PLCLinkStatus_008 (= the standard's
        f_SECC_checkLeavingLogicalNetwork sequence), to the word:

        1. SLAC silence for par_TP_match_leave (the function's first alt
           carries the ATS catch-all — any A.9-set frame fails);
        2. ONE CM_NW_STATS.REQ to the Test System's own PLC node, CNF within
           par_TT_link_status_response (strict window, same catch-all);
        3. the CNF must be the empty template _002 ("The SUTs node has left
           the current logical network"); a station list (_001) fails
           ("The SUTs node was detected in the current logical network")."""
        await asyncio.to_thread(
            self.link.expect_silence,
            pics.Timers.TP_MATCH_LEAVE_MS / 1000.0, None, ignore)
        cnf = await self.nw_stats(strict=True)
        assert cnf.num_stas == 0 and not cnf.stations, \
            ("The SUTs node was detected in the current logical network "
             f"(CM_NW_STATS: {cnf!r})")

    async def cm_validate(self, signal_type=Defs.CM_VALIDATE_REQ_SIGNAL_TYPE,
                          timer=0x00,
                          result=Defs.CM_VALIDATE_REQ_RESULT_READY,
                          wait=True, timeout_s=None, session=None,
                          retries=None, strict=True, run_id=None,
                          re_poll_not_ready=0, **overrides):
        """Send CM_VALIDATE.REQ; with ``wait``, await the CNF within
        TT_match_response + transmission delay, retransmitting up to
        C_EV_match_retry times per the ATS ([V2G3-A09-62]); exhaustion raises
        TimeoutError. Returns (CmValidateCnf, latency_s). Which result code
        the CNF must carry depends on the SUT's PIXIT_SECC_CMN_CmValidate
        declaration (per-variant, see harness/pics.py) — callers assert it.

        A late CM_ATTEN_CHAR.IND retransmission during the wait is ANSWERED
        with a fresh RSP (carrying ``run_id``; the session's run_id when a
        session is given) and the window restarts — the Annex E functions'
        explicit repeat branch.

        ``re_poll_not_ready`` (int): the ATS's f_checkResultFieldStep1
        repetition — on a CNF with result 0x00 (notReady), sleep 0.5 s and
        re-send the REQ, up to this many times, before returning the last
        CNF (the caller still asserts the final result).
        """
        if run_id is None:
            run_id = session.run_id if session is not None else DEFAULT_RUN_ID
        req = CmValidateReq(signal_type=signal_type, timer=timer, result=result,
                            **overrides)
        window = ATTEMPT_WINDOW_S if timeout_s is None else timeout_s
        attempts = 1 + (Defs.C_EV_MATCH_RETRY if retries is None else retries)
        # CM_VALIDATE.CNF carries no run_id, so when several parallel instances
        # validate at once (CmValidate_009) demux the reply by the requester's
        # MAC: the SECC answers each CM_VALIDATE.REQ to its own source MAC.
        dst = session.mac if session is not None else None

        async def _one_exchange():
            last_exc = None
            for _ in range(attempts):
                t0 = time.monotonic()
                self._send(req, session=session)
                if not wait:
                    return None, None
                try:
                    frame, rx = await self._expect(
                        CmValidateCnf.MMTYPE, window,
                        predicate=lambda f: f.decode().signal_type
                        == Defs.CM_VALIDATE_REQ_SIGNAL_TYPE,
                        dst_mac=dst, strict=strict,
                        ignore=(Defs.MMTYPE_CM_ATTEN_CHAR,),
                        on_ignored=self._late_atten_char_ind_answer(run_id,
                                                                    session),
                        restart_on_ignored=True)
                except TimeoutError as exc:
                    last_exc = exc
                    continue
                return frame.decode(), rx - t0
            raise TimeoutError(
                f"no CM_VALIDATE.CNF after {attempts} attempts of "
                f"{window:.2f}s") from last_exc

        cnf, latency = await _one_exchange()
        # f_checkResultFieldStep1: notReady -> sleep(0.5) and repeat.
        polls = 0
        while (wait and cnf is not None
               and cnf.result == Defs.CM_VALIDATE_RESULT_NOT_READY
               and polls < re_poll_not_ready):
            polls += 1
            logger.info("CM_VALIDATE.CNF result notReady (0x00): re-polling "
                        "(%d/%d) per f_checkResultFieldStep1", polls,
                        re_poll_not_ready)
            await asyncio.sleep(0.5)
            cnf, latency = await _one_exchange()
        return cnf, latency

    async def validation_step2_with_toggles(self, session=None,
                                            n_toggles=Defs.C_VALD_NB_TOGGLES,
                                            timeout_s=None, **overrides):
        """The step-2 half of the -5 validation procedure (Annex E
        f_SECC_CMN_TB_VTB_CmValidate_001 after a passed step 1):

        - send CM_VALIDATE.REQ (step 2) with pilotTimer encoding
          par_TP_EV_vald_toggle: int(TP_EV_vald_toggle * 10) - 1 (100 ms
          units), result 'ready';
        - perform ``n_toggles`` B-C-B control-pilot toggles, each state held
          for TP_EV_vald_state_duration (0.3 s);
        - wait out the remainder of TP_EV_vald_toggle, then await the step-2
          CM_VALIDATE.CNF within TT_match_response (+ transmission delay).

        Returns (CmValidateCnf, latency_s). The caller asserts result == 0x02
        (success) and toggle_num == n_toggles per the TC's expected behavior.
        """
        pilot_timer = int((Defs.TP_EV_VALD_TOGGLE_MS / 1000.0) * 10.0) - 1
        req = CmValidateReq(signal_type=Defs.CM_VALIDATE_REQ_SIGNAL_TYPE,
                            timer=pilot_timer,
                            result=Defs.CM_VALIDATE_REQ_RESULT_READY,
                            **overrides)
        t_req = time.monotonic()
        self._send(req, session=session)
        # BCB toggle sequence: B -> C -> B per toggle, 0.3 s per state.
        state_s = Defs.TP_EV_VALD_STATE_DURATION_MS / 1000.0
        for _ in range(n_toggles):
            await self.set_cp_state("B")
            await asyncio.sleep(state_s)
            await self.set_cp_state("C")
            await asyncio.sleep(state_s)
            await self.set_cp_state("B")
            await asyncio.sleep(state_s)
        # Dwell until TP_EV_vald_toggle has elapsed since the step-2 REQ.
        toggle_window = Defs.TP_EV_VALD_TOGGLE_MS / 1000.0
        elapsed = time.monotonic() - t_req
        if elapsed < toggle_window:
            await asyncio.sleep(toggle_window - elapsed)
        window = ATTEMPT_WINDOW_S if timeout_s is None else timeout_s
        dst = session.mac if session is not None else None
        run_id = session.run_id if session is not None else DEFAULT_RUN_ID
        frame, rx = await self._expect(
            CmValidateCnf.MMTYPE, window,
            predicate=lambda f: f.decode().signal_type
            == Defs.CM_VALIDATE_REQ_SIGNAL_TYPE,
            dst_mac=dst, strict=True,
            ignore=(Defs.MMTYPE_CM_ATTEN_CHAR,),
            on_ignored=self._late_atten_char_ind_answer(run_id, session),
            restart_on_ignored=True)
        return frame.decode(), rx - t_req

    # -- V2G layer primitives (ISO 15118-4: SDP -> TCP -> SAP -> SessionSetup) --
    def has_v2g(self) -> bool:
        """True if the exi_codec_bridge is available (else the -4 tests skip)."""
        return self._exi is not None

    async def _ensure_dlink_ready(self):
        """SDP precondition: the -4 ATS only sends SDP on an ESTABLISHED data
        link (V2G_SECC_CommunicationSetup starts at D-LINK_READY). Two-step
        gate, latched until the next set_key()/unplug():

        1. Wait until the SUT's node appears in the tester-node logical
           network (CM_NW_STATS -- wire-level, identical on the simulated and
           real PLC chips). Right after set_key() the AVLN is still forming;
           an SDP request sent immediately either never crosses the link or
           reaches the SECC before ITS link is up.
        2. Dwell a settle margin on top: the SUT host observes link-up by
           POLLING its modem (EvseSlac "Waiting for Link to be ready...",
           ~100 ms cycle) and discards SDP until then ("Ignoring SDP request
           because dlink is not ready") -- the tester-side CM_NW_STATS view
           leads the SUT-side D-LINK_READY by up to that poll interval, more
           on a black-box DUT. Override via CONFORMANCE_SDP_LINK_SETTLE_S.

        Without this gate the first SDP request is silently discarded: the
        good-case path recovers 2 s later via a retry, but single-shot SDP
        TCs (retries=1, expecting silence) false-pass, and on real PLC
        hardware AVLN formation can outlast the whole retry window."""
        if self._dlink_ready:
            return
        # Precondition window, not a measurement: TT_match_join plus margin.
        await self.wait_until_in_network(
            pics.Timers.TT_MATCH_JOIN_MS / 1000.0 + 2.0)
        await asyncio.sleep(self._sdp_link_settle_s)
        self._dlink_ready = True

    async def sdp_discover(self, security=SECURITY_NO_TRANSPORT,
                           transport=TRANSPORT_TCP, timeout_s=2.0, retries=3,
                           **overrides):
        """SDP-discover the SECC TCP endpoint on the EV interface. Returns the
        SdpResponse (also stored on self.sdp_response). **overrides corrupt the
        SDP request for negative SDP TCs (see SdpClient.discover).

        Gates on _ensure_dlink_ready() first -- SDP on a still-forming link is
        discarded by the SECC and would invalidate the verdict either way."""
        await self._ensure_dlink_ready()
        client = SdpClient(self._ev_iface)
        self.sdp_response = await asyncio.to_thread(
            client.discover, security, transport, timeout_s, retries, **overrides)
        logger.info("SDP response: %s", self.sdp_response)
        return self.sdp_response

    async def v2g_connect(self, timeout_s=5.0, tls=False, tls_root=None):
        """Open the scoped TCP connection to the discovered SECC endpoint and
        create the Iso2Session. Requires a prior sdp_discover(). When tls=True
        the connection is a TLS 1.2 session (server verified against tls_root);
        PnC requires TLS -- EvseV2G only offers the Contract payment option on a
        TLS connection."""
        assert self.sdp_response is not None, "call sdp_discover() first"
        conn = V2gtpConnection(self.sdp_response.addr, self.sdp_response.port,
                               self._ev_iface)
        await asyncio.to_thread(conn.connect, timeout_s, tls, tls_root)
        self.v2g_conn = conn
        evcc_id = iface_mac(self._ev_iface)
        self.iso2 = Iso2Session(conn, self._exi, evcc_id)
        return conn

    async def supported_app_protocol(self, protocols=None, timeout_s=5.0,
                                     **overrides):
        """Send supportedAppProtocolReq -> (decoded_res, latency_s). Records the
        response latency against the per-message V2G budget."""
        decoded, latency = await asyncio.to_thread(
            self.iso2.supported_app_protocol, protocols, timeout_s, **overrides)
        self.record_measurement("supportedAppProtocolRes response time",
                                latency, "V2G_EVCC_Msg_Timeout")
        return decoded, latency

    async def session_setup(self, evcc_id=None, session_id=None, timeout_s=5.0,
                            **overrides):
        """Send SessionSetupReq -> (decoded_res, latency_s)."""
        decoded, latency = await asyncio.to_thread(
            self.iso2.session_setup, evcc_id, session_id, timeout_s, **overrides)
        self.record_measurement("SessionSetupRes response time", latency,
                                "V2G_EVCC_Msg_Timeout")
        return decoded, latency

    async def send_session_setup_framed(self, evcc_id=None, session_id=None,
                                        payload_type=None, version=None,
                                        inverse_version=None,
                                        declared_length=None, **overrides):
        """Send a SessionSetupReq with explicit V2GTP header field values and do
        NOT wait for a response (the V2GTPSessionSetup framing TCs). Any of
        payload_type / version / inverse_version / declared_length left None uses
        the valid default. Returns the encoded EXI payload."""
        from .v2g import PT_SAP, V2GTP_VERSION, V2GTP_INVERSE_VERSION
        kwargs = dict(
            evcc_id=evcc_id, session_id=session_id,
            payload_type=PT_SAP if payload_type is None else payload_type,
            version=V2GTP_VERSION if version is None else version,
            inverse_version=(V2GTP_INVERSE_VERSION if inverse_version is None
                             else inverse_version),
            declared_length=declared_length, **overrides)
        return await asyncio.to_thread(
            self.iso2.send_session_setup_framed, **kwargs)

    async def recv_v2gtp(self, timeout_s=5.0):
        """Read one raw V2GTP frame -> (version, inverse_version, payload_type,
        payload_bytes, rx_monotonic). Used by the transport framing TCs to
        inspect the SUT's response header (or assert no response on timeout)."""
        return await asyncio.to_thread(self.iso2.recv_v2gtp, timeout_s)

    async def service_discovery(self, session_id=None, timeout_s=5.0,
                                **overrides):
        """Send ServiceDiscoveryReq -> (decoded_res, latency_s). Used both as a
        good-case step and out of sequence (before SessionSetup) by
        SessionSetup_002. Caches the offered services on the Iso2Session."""
        decoded, latency = await asyncio.to_thread(
            self.iso2.service_discovery, session_id, timeout_s, **overrides)
        self.record_measurement("ServiceDiscoveryRes response time", latency,
                                "V2G_EVCC_Msg_Timeout")
        return decoded, latency

    async def service_detail(self, service_id, session_id=None, timeout_s=5.0,
                             **overrides):
        """Send ServiceDetailReq(ServiceID) -> (decoded_res, latency_s)."""
        decoded, latency = await asyncio.to_thread(
            self.iso2.service_detail, service_id, session_id, timeout_s,
            **overrides)
        self.record_measurement("ServiceDetailRes response time", latency,
                                "V2G_EVCC_Msg_Timeout")
        return decoded, latency

    async def payment_service_selection(self, payment_option="ExternalPayment",
                                        selected_services=None, service_id=None,
                                        session_id=None, timeout_s=5.0,
                                        **overrides):
        """Send PaymentServiceSelectionReq -> (decoded_res, latency_s)."""
        decoded, latency = await asyncio.to_thread(
            self.iso2.payment_service_selection, payment_option,
            selected_services, service_id, session_id, timeout_s, **overrides)
        self.record_measurement("PaymentServiceSelectionRes response time",
                                latency, "V2G_EVCC_Msg_Timeout")
        return decoded, latency

    async def payment_details(self, emaid="DE0ABC1234567890",
                              certificate="3082", sub_certificates=None,
                              session_id=None, timeout_s=5.0, **overrides):
        """Send PaymentDetailsReq (PnC) -> (decoded_res, latency_s)."""
        return await asyncio.to_thread(
            self.iso2.payment_details, emaid, certificate, sub_certificates,
            session_id, timeout_s, **overrides)

    # -- PnC CertificateInstallation (provisioning) -----------------------
    def enable_pnc_provisioning(self, pki):
        """Arm the SIL provisioning responder with the PKI to answer with.

        The subscription to the SECC's iso15118_certificate_request (published by
        the HLC module when it receives a CertificateInstallationReq) is registered
        pre-start in setup_subscriptions(); this stands in for the CSMS/CPS backend
        that a production SECC forwards the provisioning request to (the SECC itself
        only relays the EXI stream). The test's probe_module marker must declare a
        connection ``iso15118_extensions`` -> iso15118_charger:extensions.

        HW mode has no probe and no SUT-internal forwarding hook: a real DUT
        answers CertificateInstallationReq via its own CSMS/CPS backend, so this
        is a no-op (the web UI deselects PnC TCs by default in HW mode)."""
        if not self.driver.supports_internal_state:
            logger.info("HW mode: PnC provisioning responder is a no-op (the "
                        "DUT answers CertificateInstallationReq via its own "
                        "backend)")
            return
        self._pnc_pki = pki

    def _on_iso15118_certificate_request(self, request):
        """Handler (runs in a ProbeModule thread) for a forwarded
        CertificateInstallationReq/CertificateUpdateReq. Builds the response EXI
        and hands it back to the SECC via set_get_certificate_response."""
        if self._pnc_pki is None:
            logger.warning("iso15118_certificate_request received but PnC "
                           "provisioning responder not armed; answering Failed")
            try:
                self._send_certificate_response(status="Failed", action="Install")
            except Exception:
                pass
            return
        try:
            action = (request or {}).get("certificate_action", "Install")
            logger.info("PnC provisioning responder: certificate_request action=%s", action)
            if action == "Update":
                body = self._pnc_pki.certificate_update_response()
            elif action == "Install":
                body = self._pnc_pki.certificate_installation_response()
            else:
                self._send_certificate_response(status="Failed", action=action)
                return
            sid = None
            if self.iso2 is not None and self.iso2.session_id:
                sid = bytes(self.iso2.session_id).hex()
            msg = {"Header": {"SessionID": sid or "00" * 8}, "Body": body}
            exi = self._exi.encode("iso2", msg)
            self._send_certificate_response(
                status="Accepted", action=action,
                exi_response=base64.b64encode(exi).decode("ascii"))
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("PnC provisioning responder failed: %s", exc)
            try:
                self._send_certificate_response(status="Failed", action="Install")
            except Exception:
                pass

    def _send_certificate_response(self, *, status, action, exi_response=None):
        cert_response = {"status": status, "certificate_action": action}
        if exi_response is not None:
            cert_response["exi_response"] = exi_response
        interface = self.probe._setup.connections[self._pnc_connection_id][0]
        self.probe._mod.call_command(
            interface, "set_get_certificate_response",
            {"certificate_response": cert_response})

    async def certificate_installation(self, oem_cert, oem_key_path,
                                       oem_key_password="", timeout_s=10.0,
                                       **overrides):
        """Send a CertificateInstallationReq (PnC provisioning) -> (decoded_res,
        latency_s). Requires enable_pnc_provisioning() to have registered the SIL
        provisioning responder so the SECC can be answered."""
        decoded, latency = await asyncio.to_thread(
            self.iso2.certificate_installation, oem_cert, oem_key_path,
            oem_key_password, None, "id1", None, timeout_s, **overrides)
        self.record_measurement("CertificateInstallationRes response time",
                                latency, "V2G_EVCC_Msg_Timeout")
        return decoded, latency

    async def certificate_update(self, contract_cert, emaid, contract_key_path,
                                 contract_key_password="", timeout_s=10.0,
                                 **overrides):
        """Send a CertificateUpdateReq (PnC contract renewal) -> (decoded_res,
        latency_s). Requires enable_pnc_provisioning() to have armed the SIL
        provisioning responder so the SECC can be answered."""
        decoded, latency = await asyncio.to_thread(
            self.iso2.certificate_update, contract_cert, emaid, contract_key_path,
            contract_key_password, timeout_s=timeout_s, **overrides)
        self.record_measurement("CertificateUpdateRes response time",
                                latency, "V2G_EVCC_Msg_Timeout")
        return decoded, latency

    async def authorization(self, session_id=None, timeout_s=5.0, **overrides):
        """Send a single AuthorizationReq -> (decoded_res, latency_s). PnC:
        pass gen_challenge=/sign_key=/sign_password=/auth_id= (forwarded to the
        Iso2Session) so the bridge signs the AuthorizationReq."""
        decoded, latency = await asyncio.to_thread(
            self.iso2.authorization, session_id, timeout_s, **overrides)
        self.record_measurement("AuthorizationRes response time", latency,
                                "V2G_EVCC_Msg_Timeout")
        return decoded, latency

    async def authorization_until_finished(self, session_id=None, timeout_s=5.0,
                                           max_polls=30, poll_interval_s=0.5,
                                           **overrides):
        """Drive the AuthorizationReq/Res EVSEProcessing loop until Finished
        -> (final_decoded_res, total_latency_s, n_polls)."""
        return await asyncio.to_thread(
            self.iso2.authorization_until_finished, session_id, timeout_s,
            max_polls, poll_interval_s, **overrides)

    async def charge_parameter_discovery(self, energy_transfer_mode="DC_extended",
                                         session_id=None, timeout_s=5.0,
                                         **overrides):
        """Send a DC ChargeParameterDiscoveryReq -> (decoded_res, latency_s)."""
        decoded, latency = await asyncio.to_thread(
            self.iso2.charge_parameter_discovery, energy_transfer_mode,
            session_id, timeout_s, **overrides)
        self.record_measurement("ChargeParameterDiscoveryRes response time",
                                latency, "V2G_EVCC_Msg_Timeout")
        return decoded, latency

    async def charge_parameter_discovery_until_finished(
            self, energy_transfer_mode="DC_extended", session_id=None,
            timeout_s=5.0, max_polls=30, poll_interval_s=0.5, **overrides):
        """Drive the ChargeParameterDiscovery EVSEProcessing loop to Finished
        -> (final_decoded_res, total_latency_s, n_polls)."""
        return await asyncio.to_thread(
            self.iso2.charge_parameter_discovery_until_finished,
            energy_transfer_mode, session_id, timeout_s, max_polls,
            poll_interval_s, **overrides)

    async def cable_check(self, session_id=None, timeout_s=5.0, **overrides):
        """Send a DC CableCheckReq -> (decoded_res, latency_s)."""
        decoded, latency = await asyncio.to_thread(
            self.iso2.cable_check, session_id, timeout_s, **overrides)
        self.record_measurement("CableCheckRes response time", latency,
                                "V2G_EVCC_Msg_Timeout")
        return decoded, latency

    async def cable_check_until_finished(self, session_id=None, timeout_s=5.0,
                                         max_polls=120, poll_interval_s=0.25,
                                         **overrides):
        """Drive the CableCheck EVSEProcessing loop to Finished (the SUT runs its
        IMD self-test against the IMDSimulator) -> (final_decoded_res,
        total_latency_s, n_polls)."""
        return await asyncio.to_thread(
            self.iso2.cable_check_until_finished, session_id, timeout_s,
            max_polls, poll_interval_s, **overrides)

    async def pre_charge(self, target_voltage=400, target_current=10,
                         session_id=None, timeout_s=5.0, **overrides):
        """Send a DC PreChargeReq -> (decoded_res, latency_s)."""
        decoded, latency = await asyncio.to_thread(
            self.iso2.pre_charge, target_voltage, target_current, session_id,
            timeout_s, **overrides)
        self.record_measurement("PreChargeRes response time", latency,
                                "V2G_EVCC_Msg_Timeout")
        return decoded, latency

    async def pre_charge_until_target(self, target_voltage=400,
                                      target_current=10, tolerance_v=20.0,
                                      session_id=None, timeout_s=5.0,
                                      max_polls=60, poll_interval_s=0.2,
                                      **overrides):
        """Drive the PreCharge loop toward the target voltage against the
        DCSupplySimulator -> (final_decoded_res, total_latency_s, n_polls)."""
        return await asyncio.to_thread(
            self.iso2.pre_charge_until_target, target_voltage, target_current,
            tolerance_v, session_id, timeout_s, max_polls, poll_interval_s,
            **overrides)

    async def power_delivery(self, progress="Start", timeout_s=10.0, **overrides):
        """Send a DC PowerDeliveryReq -> (decoded_res, latency_s). Records the
        response latency against the V2G sequence-performance budget (a
        PowerDeliveryReq(Start) makes the SUT close its contactors)."""
        decoded, latency = await asyncio.to_thread(
            self.iso2.power_delivery, progress, timeout_s=timeout_s, **overrides)
        self.record_measurement(
            "PowerDeliveryRes(%s) response time" % progress, latency,
            "V2G_SECC_Sequence_Performance_Time")
        return decoded, latency

    async def current_demand(self, target_voltage=400, target_current=10,
                             timeout_s=5.0, **overrides):
        """Send a single DC CurrentDemandReq -> (decoded_res, latency_s)."""
        decoded, latency = await asyncio.to_thread(
            self.iso2.current_demand, target_voltage, target_current,
            timeout_s=timeout_s, **overrides)
        self.record_measurement("CurrentDemandRes response time", latency,
                                "V2G_EVCC_Msg_Timeout")
        return decoded, latency

    async def current_demand_loop(self, loops=3, target_voltage=400,
                                  target_current=10, timeout_s=5.0, **overrides):
        """Drive several CurrentDemandReq/Res exchanges against the
        DCSupplySimulator -> (last_res, total_latency_s, n_loops, receipt_seen)."""
        return await asyncio.to_thread(
            self.iso2.current_demand_loop, loops, target_voltage, target_current,
            timeout_s=timeout_s, **overrides)

    async def welding_detection(self, timeout_s=5.0, **overrides):
        """Send a DC WeldingDetectionReq -> (decoded_res, latency_s)."""
        decoded, latency = await asyncio.to_thread(
            self.iso2.welding_detection, timeout_s=timeout_s, **overrides)
        self.record_measurement("WeldingDetectionRes response time", latency,
                                "V2G_EVCC_Msg_Timeout")
        return decoded, latency

    async def charging_status(self, timeout_s=5.0, **overrides):
        """Send an AC ChargingStatusReq -> (decoded_res, latency_s)."""
        decoded, latency = await asyncio.to_thread(
            self.iso2.charging_status, timeout_s=timeout_s, **overrides)
        self.record_measurement("ChargingStatusRes response time", latency,
                                "V2G_EVCC_Msg_Timeout")
        return decoded, latency

    async def charging_status_loop(self, loops=3, timeout_s=5.0, **overrides):
        """Drive several AC ChargingStatusReq/Res exchanges (the AC charge loop)
        -> (last_res, total_latency_s, n_loops, receipt_seen)."""
        return await asyncio.to_thread(
            self.iso2.charging_status_loop, loops, timeout_s=timeout_s,
            **overrides)

    async def session_stop(self, action="Terminate", timeout_s=5.0, **overrides):
        """Send a SessionStopReq(Terminate|Pause) -> (decoded_res, latency_s)."""
        decoded, latency = await asyncio.to_thread(
            self.iso2.session_stop, action, timeout_s=timeout_s, **overrides)
        self.record_measurement("SessionStopRes response time", latency,
                                "V2G_EVCC_Msg_Timeout")
        return decoded, latency

    async def metering_receipt(self, timeout_s=5.0, **overrides):
        """Send a MeteringReceiptReq -> (decoded_res, latency_s)."""
        return await asyncio.to_thread(
            self.iso2.metering_receipt, timeout_s=timeout_s, **overrides)

    async def v2g_wait_closed(self, timeout_s):
        """Wait for the SECC to close the TCP connection; return the observed
        latency (seconds). Records it against the TCP-termination budget."""
        t0 = time.monotonic()
        closed_at = await asyncio.to_thread(self.v2g_conn.wait_closed, timeout_s)
        latency = closed_at - t0
        self.record_measurement("TCP connection close after failure/timeout",
                                latency, "CMN_TCP_Connection_Termination_Timeout")
        return latency

    def v2g_close(self):
        """Tear down the V2G TCP connection (best effort)."""
        if self.v2g_conn is not None:
            self.v2g_conn.close()
            self.v2g_conn = None
        self.iso2 = None

    # -- composite good-case procedure ------------------------------------
    async def good_case(self, up_to: str, run_id=DEFAULT_RUN_ID,
                       cp_state="B", ac=False, ac_energy_transfer_mode="AC_three_phase_core",
                       tls=False, tls_root=None, pnc=False, pki=None,
                       send_atten_rsp=True):
        """Run the GoodCase procedure up to a given phase.

        Phases (cumulative): the -5 SLAC phases "state_b", "slac_parm",
        "atten_char", "matched", then the -4 V2G phases "sdp", "connected",
        "app_proto", "session", "service_discovery", "payment_selection",
        "authorization", then the charge phases.

        For DC (ac=False, default): "charge_parameters", "cable_check",
        "pre_charge", "power_delivery_start", "current_demand",
        "power_delivery_stop", "welding_detection", "session_stop".

        For AC (ac=True): "charge_parameters" (AC energy transfer mode),
        "power_delivery_start" (contactors close, no CableCheck/PreCharge on AC),
        "charging_status" (the AC charge loop), "power_delivery_stop",
        "session_stop". Returns a dict of the artifacts produced.
        """
        result = {}
        await self.plug_in(cp_state=cp_state)
        if up_to == "state_b":
            return result

        # ATS readiness semantics: REQ attempts until TT_matching_repetition
        # (10 s) instead of gating on SUT-internal state (plug_in already
        # waited for the 5% duty as the CP-level precondition).
        cnf, latency = await self.slac_parm_until_ready(run_id=run_id)
        result["parm_cnf"] = cnf
        result["parm_latency"] = latency
        if up_to == "slac_parm":
            return result

        atten, atten_latency = await self.sounding(run_id=run_id)
        result["atten_char"] = atten
        result["atten_latency"] = atten_latency
        if send_atten_rsp:
            await self.atten_char_rsp(run_id=run_id)
        if up_to == "atten_char":
            return result

        match_cnf, match_latency = await self.slac_match(run_id=run_id)
        result["match_cnf"] = match_cnf
        result["match_latency"] = match_latency
        # Program the EV-side modem with the NMK from the CNF so the simulated
        # HPGP link comes up: with link_status_detection on, the SECC only
        # leaves WaitForLinkState for MATCHED once the link is reported up.
        if match_cnf is not None:
            result["set_key_cnf"] = await self.set_key(nmk=match_cnf.nmk)
        if up_to == "matched":
            return result

        # -- V2G phases (ISO 15118-4) --
        # PnC (tls=True): request the TLS SDP endpoint (security byte 0x00) so the
        # SECC advertises its TLS port, then connect over TLS. eIM stays plain TCP.
        result["sdp"] = await self.sdp_discover(
            security=SECURITY_TLS if tls else SECURITY_NO_TRANSPORT)
        if up_to == "sdp":
            return result

        await self.v2g_connect(tls=tls, tls_root=tls_root)
        if up_to == "connected":
            return result

        sap_res, sap_latency = await self.supported_app_protocol()
        result["sap_res"] = sap_res
        result["sap_latency"] = sap_latency
        if up_to == "app_proto":
            return result

        ss_res, ss_latency = await self.session_setup()
        result["session_res"] = ss_res
        result["session_latency"] = ss_latency
        if up_to == "session":
            return result

        # -- session-negotiation phases (ISO 15118-2 §10.2.3+) --
        sd_res, sd_latency = await self.service_discovery()
        result["service_discovery_res"] = sd_res
        result["service_discovery_latency"] = sd_latency
        if up_to == "service_discovery":
            return result

        if pnc:
            # Plug-and-Charge: select Contract for the offered ChargeService.
            ps_res, ps_latency = await self.payment_service_selection(
                payment_option="Contract", selected_services=[{"ServiceID": 1}])
        else:
            # eIM: select ExternalPayment for the offered ChargeService.
            ps_res, ps_latency = await self.payment_service_selection()
        result["payment_selection_res"] = ps_res
        result["payment_selection_latency"] = ps_latency
        if up_to == "payment_selection":
            return result

        if pnc:
            # Plug-and-Charge: present the contract chain in PaymentDetails, then a
            # signed AuthorizationReq (signed with the contract leaf key).
            pd_res, _ = await self.payment_details(
                emaid=pki.emaid, certificate=pki.leaf_der_hex,
                sub_certificates=pki.sub_ca_der_hex)
            result["payment_details_res"] = pd_res
            auth_res, auth_latency, auth_polls = await self.authorization_until_finished(
                gen_challenge=pd_res["msg"]["GenChallenge"], sign_key=pki.leaf_key_path,
                sign_password=pki.leaf_key_password, auth_id="ID1")
        else:
            # eIM auto-authorization: drive the EVSEProcessing loop to Finished.
            auth_res, auth_latency, auth_polls = \
                await self.authorization_until_finished()
        result["authorization_res"] = auth_res
        result["authorization_latency"] = auth_latency
        result["authorization_polls"] = auth_polls
        if up_to == "authorization":
            return result

        # -- AC charge flow (ISO 15118-2 §10.2.2.7 AC / PowerDelivery / ChargingStatus) --
        # No CableCheck/PreCharge on AC: ChargeParameterDiscovery(AC) ->
        # PowerDelivery(Start) closes the contactors -> ChargingStatus loop ->
        # PowerDelivery(Stop) -> SessionStop.
        if ac:
            cpd_res, cpd_latency, cpd_polls = \
                await self.charge_parameter_discovery_until_finished(
                    energy_transfer_mode=ac_energy_transfer_mode)
            result["charge_parameters_res"] = cpd_res
            result["charge_parameters_latency"] = cpd_latency
            result["charge_parameters_polls"] = cpd_polls
            if up_to == "charge_parameters":
                return result

            # Signal a charging CP state (C) before energy transfer, then
            # PowerDeliveryReq(Start): the SUT closes its contactors (EvseManager
            # AC allow_power_on round trip).
            await self.set_cp_state("C")
            await asyncio.sleep(0.5)
            pds_res, pds_latency = await self.power_delivery("Start", dc=False)
            result["power_delivery_start_res"] = pds_res
            result["power_delivery_start_latency"] = pds_latency
            if up_to == "power_delivery_start":
                return result

            # ChargingStatus: the AC charge loop (analogue of CurrentDemand).
            cs_res, cs_latency, cs_loops, receipt_seen = \
                await self.charging_status_loop(loops=3)
            result["charging_status_res"] = cs_res
            result["charging_status_latency"] = cs_latency
            result["charging_status_loops"] = cs_loops
            result["receipt_required_seen"] = receipt_seen
            if up_to == "charging_status":
                return result

            # PowerDelivery(Stop); then signal CP State B (end of energy transfer).
            pdt_res, pdt_latency = await self.power_delivery(
                "Stop", dc=False, dc_ev_ready=False, charging_complete=True)
            result["power_delivery_stop_res"] = pdt_res
            result["power_delivery_stop_latency"] = pdt_latency
            await self.set_cp_state("B")
            await asyncio.sleep(0.3)
            if up_to == "power_delivery_stop":
                return result

            # SessionStop(Terminate): end the session cleanly (no WeldingDetection on AC).
            ss_res, ss_latency = await self.session_stop("Terminate")
            result["session_stop_res"] = ss_res
            result["session_stop_latency"] = ss_latency
            return result

        # -- DC charge-setup phases (ISO 15118-2 §10.2.2.7 / CableCheck / PreCharge) --
        cpd_res, cpd_latency, cpd_polls = \
            await self.charge_parameter_discovery_until_finished()
        result["charge_parameters_res"] = cpd_res
        result["charge_parameters_latency"] = cpd_latency
        result["charge_parameters_polls"] = cpd_polls
        if up_to == "charge_parameters":
            return result

        # CableCheck: the SUT runs its IMD isolation self-test against the
        # IMDSimulator (Ongoing until Valid, then Finished). The EV signals a
        # charging CP state (C) first, as in the DC energy-transfer flow.
        await self.set_cp_state("C")
        await asyncio.sleep(0.5)
        cc_res, cc_latency, cc_polls = await self.cable_check_until_finished()
        result["cable_check_res"] = cc_res
        result["cable_check_latency"] = cc_latency
        result["cable_check_polls"] = cc_polls
        if up_to == "cable_check":
            return result

        # PreCharge: ramp the DCSupplySimulator toward the EV target voltage.
        pc_res, pc_latency, pc_polls = await self.pre_charge_until_target()
        result["pre_charge_res"] = pc_res
        result["pre_charge_latency"] = pc_latency
        result["pre_charge_polls"] = pc_polls
        if up_to == "pre_charge":
            return result

        # -- DC charge loop + teardown (ISO 15118-2 §10.2.2.8/.16/.17/.11) --
        # PowerDelivery(Start): the SUT closes its contactors (EvseManager
        # allow_power_on round trip) -- allow a generous timeout.
        pds_res, pds_latency = await self.power_delivery("Start")
        result["power_delivery_start_res"] = pds_res
        result["power_delivery_start_latency"] = pds_latency
        if up_to == "power_delivery_start":
            return result

        # CurrentDemand: draw current from the DCSupplySimulator for a few loops.
        cd_res, cd_latency, cd_loops, receipt_seen = \
            await self.current_demand_loop(loops=3)
        result["current_demand_res"] = cd_res
        result["current_demand_latency"] = cd_latency
        result["current_demand_loops"] = cd_loops
        result["receipt_required_seen"] = receipt_seen
        if up_to == "current_demand":
            return result

        # PowerDelivery(Stop): EVReady=false, ChargingComplete; then signal CP B.
        pdt_res, pdt_latency = await self.power_delivery(
            "Stop", dc_ev_ready=False, charging_complete=True)
        result["power_delivery_stop_res"] = pdt_res
        result["power_delivery_stop_latency"] = pdt_latency
        await self.set_cp_state("B")
        await asyncio.sleep(0.3)
        if up_to == "power_delivery_stop":
            return result

        # WeldingDetection: post-charge weld check against the DCSupplySimulator.
        wd_res, wd_latency = await self.welding_detection()
        result["welding_detection_res"] = wd_res
        result["welding_detection_latency"] = wd_latency
        if up_to == "welding_detection":
            return result

        # SessionStop(Terminate): end the session cleanly.
        ss_res, ss_latency = await self.session_stop("Terminate")
        result["session_stop_res"] = ss_res
        result["session_stop_latency"] = ss_latency
        return result

    # -- pause / resume (ISO 15118-2/-5 sleep-mode) -----------------------
    async def pause(self, timeout_s=5.0, close_timeout_s=10.0, assert_ok=True):
        """Send SessionStopReq(ChargingSession=Pause) at the current V2G state,
        (optionally) assert SessionStopRes(OK), and observe the SUT tear down the
        V2G session (TCP close). Returns (decoded_res, retained_session_id_bytes).

        The SUT retains the SessionID of the paused session: libiso15118's d2
        keeps the pause context by reference across the Session recreation, and
        a later SessionSetupReq carrying this SessionID gets OK_OldSessionJoined.
        The connection is closed here; call wake_and_resume() to re-join.

        assert_ok=False returns the response without asserting OK so the caller
        can gate a known deviation (the legacy EvseV2G stack rejects the pause
        with ResponseCode FAILED). Even on a non-OK response the connection is
        still torn down on our side.
        """
        retained = bytes(self.iso2.session_id)
        decoded, _ = await self.session_stop(action="Pause", timeout_s=timeout_s)
        ok = (decoded.get("name") == "SessionStopRes"
              and decoded.get("msg", {}).get("ResponseCode") == "OK")
        if assert_ok:
            assert decoded.get("name") == "SessionStopRes", \
                f"expected SessionStopRes, got {decoded.get('name')}: {decoded}"
            assert decoded["msg"]["ResponseCode"] == "OK", \
                f"SessionStop(Pause) not OK: {decoded['msg']['ResponseCode']}"
        # On pause the SUT ends the V2G TCP session (oscillator off / logical
        # network torn down). Observe the close best-effort, then drop our end.
        if ok:
            try:
                await self.v2g_wait_closed(close_timeout_s)
            except (TimeoutError, ConnectionError, OSError, ValueError):
                pass
        self.v2g_close()
        return decoded, retained

    async def wake(self, mode="bcb", sleep_s=3.0, pulses=3, pulse_ms=300,
                   duty_timeout_s=30.0):
        """Emulate the EV waking the paused SUT from its sleep phase.

        ISO 15118-3 defines two EV-initiated wake mechanisms, distinguished by
        the -4 pause TCs:
          - "bcb"  : BCB toggle (PICS_CMN_CMN_WakeUp);
          - "b1b2" : a CP B1<->B2 transition (PIXIT_CMN_CMN_WakeUp).
        In this SIL the EVerest SUT implements only ONE wake path (EvseManager
        ChargingPausedEV -> PrepareCharging on bcb_toggle_detected(), Charger.cpp)
        and there is no true HomePlug BCB signalling path -- the EV's only
        control-pilot actuator is ev_bsp set_cp_state, and cb_tandem_sim maps EV
        CP state directly to the SECC BSP event. A BCB toggle and a B1/B2
        transition are therefore both realised here as EV-initiated CP B<->C
        pulses (B->C = CarRequestedPower, counted as a BCB pulse while the SECC
        PWM is off). The virtual CP wire cannot physically distinguish the two
        wake modes, but the observable V2G-layer resume (a fresh SDP/SessionSetup
        joining the retained SessionID -> OK_OldSessionJoined) -- which is what
        these SECC pause TCs assert -- is identical for both, so ``mode`` is
        accepted for TC provenance and documented rather than behaviourally split.

        On Pause the SUT keeps the PLC link MATCHED (EvseSlac handle_dlink_pause
        is a no-op) and drops the CP PWM to X1 for the sleep phase; no fresh SLAC
        match is needed. We wait out ``sleep_s`` (oscillator off), then apply
        ``pulses`` B->C->B toggles (>=3 => bcb_toggle_detected fires immediately),
        which returns EvseManager to PrepareCharging and re-applies the 5% HLC
        PWM. Waits for that 5% PWM to reappear before returning.
        """
        # Sleep phase: the SUT has already dropped PWM to X1 (oscillator off) on
        # entering ChargingPausedEV; the EV stays plugged at CP B. Just dwell.
        await asyncio.sleep(sleep_s)
        # Wake: BCB toggle -- pulse CP B->C->B while the SECC PWM is off. The
        # EvseManager counts >=3 pulses (or a >=3.7 s train) as a wake.
        step = pulse_ms / 1000.0
        for _ in range(pulses):
            await self.set_cp_state("C")
            await asyncio.sleep(step)
            await self.set_cp_state("B")
            await asyncio.sleep(step)
        # SUT re-arms PWM once it re-enters PrepareCharging: the 5% HLC signal on
        # DC (and AC-HLC) or, on some AC configs, a nominal PWM. Accept any active
        # PWM (excludes X1=100% and the E/F 0% step) as "awake".
        await self._wait_for_pwm_active(timeout_s=duty_timeout_s)

    async def _wait_for_pwm_active(self, timeout_s=30.0, lo=4.0, hi=97.0):
        """Wait until the SUT drives an ACTIVE CP PWM duty (in [lo, hi] %),
        i.e. it has left X1 (100%) / the sleep phase and re-armed HLC signalling.
        Returns the observed duty."""
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            d = self.duty
            if d is not None and lo <= d <= hi:
                return d
            await asyncio.sleep(0.1)
        raise TimeoutError(
            f"active CP PWM duty in [{lo},{hi}]% not observed within "
            f"{timeout_s}s (last={self.duty})")

    async def wake_and_resume(self, previous_session_id, wake="bcb",
                              tls=False, tls_root=None, sleep_s=3.0,
                              timeout_s=5.0):
        """Resume a paused session end-to-end: wake the SUT (BCB toggle / B1-B2
        CP transition), then a fresh SDP -> TCP -> SupportedAppProtocol ->
        SessionSetup carrying ``previous_session_id`` (no fresh SLAC match -- the
        PLC link stays MATCHED across a Pause). Returns the decoded
        SessionSetupRes. The caller asserts the ResponseCode (OK_OldSessionJoined
        when previous_session_id is the retained id; OK_NewSessionEstablished for
        a new or zero id) and may then continue the sequence on the resumed
        session (service_discovery / charge_parameter_discovery / ...).

        ``wake`` selects the emulated wake mechanism ("bcb" | "b1b2"), see wake().
        """
        await self.wake(mode=wake, sleep_s=sleep_s)
        await self.sdp_discover(
            security=SECURITY_TLS if tls else SECURITY_NO_TRANSPORT)
        await self.v2g_connect(tls=tls, tls_root=tls_root)
        await self.supported_app_protocol()
        decoded, _ = await self.session_setup(session_id=previous_session_id,
                                              timeout_s=timeout_s)
        return decoded

    # -- PnC (Plug-and-Charge) preconditions ------------------------------
    async def pnc_contract_selected(self, pki):
        """PnC precondition: run the GoodCase up to ServiceDiscovery over TLS,
        then select the Contract payment option (asserting OK). Leaves the
        session positioned to send a PaymentDetailsReq. Returns the
        PaymentServiceSelectionRes."""
        await self.good_case(up_to="service_discovery", tls=True,
                             tls_root=pki.v2g_root_pem)
        ps, _ = await self.payment_service_selection(
            payment_option="Contract", selected_services=[{"ServiceID": 1}])
        assert ps["msg"]["ResponseCode"] == "OK", \
            f"PaymentServiceSelection(Contract) not OK: {ps}"
        return ps

    async def pnc_payment_details_ok(self, pki):
        """PnC precondition: pnc_contract_selected() + a valid PaymentDetailsReq
        with the MO contract chain. Asserts PaymentDetailsRes(OK) and returns its
        GenChallenge (hex). Leaves the session positioned to send an
        AuthorizationReq."""
        await self.pnc_contract_selected(pki)
        pd, _ = await self.payment_details(
            emaid=pki.emaid, certificate=pki.leaf_der_hex,
            sub_certificates=pki.sub_ca_der_hex)
        assert pd.get("name") == "PaymentDetailsRes" and \
            pd["msg"]["ResponseCode"] == "OK", f"PaymentDetails not OK: {pd}"
        return pd["msg"]["GenChallenge"]

    # -- multi-EV spoofing --------------------------------------------------
    def session(self, mac: bytes, run_id=DEFAULT_RUN_ID):
        """Create a VirtualEvSession sharing this EV's PlcLink but with its own
        source MAC and run_id. Convenience factory for the parallel-session
        tests (PLCLinkStatus_CMN_004)."""
        return VirtualEvSession(self, mac, run_id)


class VirtualEvSession:
    """A spoofed EV identity (own source MAC + run_id) sharing the main
    ConformanceTestEv's single PlcLink socket.

    Used to drive several independent SLAC processes in parallel over one
    virtual PLC wire (PLCLinkStatus_CMN_004). Its send helpers delegate to the
    parent ConformanceTestEv with ``session=self`` (so all frames carry this
    session's MAC/run_id), and its ``expect`` demuxes frames addressed to this
    session's MAC and matching its run_id.

    Usage::

        s = ev.session(mac=b"\\x02\\x00\\x5e\\x00\\x00\\x01", run_id=run_id_1)
        await s.slac_parm()
        await s.sounding()
        cnf, _ = await s.slac_match()
        # or observe any frame addressed to this session's MAC:
        frame, rx = await s.expect(CmAttenCharInd.MMTYPE, 3.0)
    """

    def __init__(self, ev: "ConformanceTestEv", mac: bytes,
                 run_id=DEFAULT_RUN_ID):
        self._ev = ev
        self.mac = bytes(mac)
        self.run_id = bytes(run_id)
        # Register with the link's frame router: frames addressed to this
        # session get their own queue, so parallel sessions' expects never
        # consume (and drop) each other's frames.
        ev.link.register_mac(self.mac)

    async def slac_parm(self, wait=True, timeout_s=None, **overrides):
        return await self._ev.slac_parm(run_id=self.run_id, wait=wait,
                                        timeout_s=timeout_s, session=self,
                                        **overrides)

    async def start_atten_char(self, **overrides):
        return await self._ev.start_atten_char(run_id=self.run_id,
                                               session=self, **overrides)

    async def mnbc_sound(self, **overrides):
        return await self._ev.mnbc_sound(run_id=self.run_id, session=self,
                                         **overrides)

    async def sounding(self, **overrides):
        return await self._ev.sounding(run_id=self.run_id, session=self,
                                       **overrides)

    async def atten_char_rsp(self, **overrides):
        return await self._ev.atten_char_rsp(run_id=self.run_id, session=self,
                                             **overrides)

    async def slac_match(self, wait=True, timeout_s=None, **overrides):
        return await self._ev.slac_match(run_id=self.run_id, wait=wait,
                                         timeout_s=timeout_s, session=self,
                                         **overrides)

    async def cm_validate(self, wait=True, timeout_s=None, **overrides):
        """Send CM_VALIDATE.REQ from this session's spoofed MAC and (by default)
        wait for the CM_VALIDATE.CNF addressed back to it. Used by CmValidate_009
        to present a concurrent second instance's validation request."""
        return await self._ev.cm_validate(wait=wait, timeout_s=timeout_s,
                                          session=self, **overrides)

    async def expect(self, mm_type, timeout_s, predicate=None):
        """Wait for a frame of ``mm_type`` addressed to this session's MAC (or
        broadcast) whose payload run_id matches this session. Returns
        (ParsedFrame, rx_monotonic_time); raises TimeoutError on timeout."""
        def _match(frame):
            decoded = frame.decode()
            if decoded is not None and hasattr(decoded, "run_id"):
                if bytes(decoded.run_id) != self.run_id:
                    return False
            return predicate(frame) if predicate is not None else True
        return await asyncio.to_thread(self._ev.link.expect, mm_type,
                                       timeout_s, _match, self.mac)
