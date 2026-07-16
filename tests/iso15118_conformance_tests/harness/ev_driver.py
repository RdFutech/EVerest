# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
EV board-support driver abstraction for the ISO 15118 conformance harness.

ConformanceTestEv drives the EV-side control pilot (enable / set_cp_state /
allow_power_on / diode_fail) and observes the SUT-driven CP (bsp_measurement,
bsp_event). In SIL mode this goes through the everest-testing ProbeModule into
the SUT's ev_bsp (ev_board_support_API) module; in HW mode there is NO EVerest
at all -- the driver talks the identical external ev_board_support MQTT API
(everest_api/1/ev_board_support/<module_id>/{e2m,m2e}/...) straight to the
ChargeBridge HW (or, for a fake-DUT bring-up, to cb_tandem_sim's bsp_bridge).

Both back-ends deliver the SAME payload shapes to the bsp_measurement /
bsp_event callbacks, so ConformanceTestEv._on_bsp_* handlers are shared
unmodified:
  - bsp_measurement -> {"proximity_pilot": {"ampacity": ...},
                        "cp_pwm_duty_cycle": <float>}
  - bsp_event       -> {"event": "A".."F"}

Only the SIL driver exposes SUT-internal observations (slac/state,
session_event, the forwarded CertificateInstallationReq) via subscribe_internal
and the raw .probe handle; the MQTT driver reports supports_internal_state=False
and those observations degrade to wire-level evidence in the harness.
"""

import json
import logging
import threading
import time

logger = logging.getLogger(__name__)


class EvBspDriver:
    """Interface every EV BSP driver implements.

    Command methods are async so both back-ends share ConformanceTestEv's
    ``await`` call sites (the ProbeModule command path is genuinely async; the
    MQTT publish is synchronous but wrapped async for a uniform surface)."""

    #: True only for the SIL ProbeModule back-end, which can observe SUT
    #: internal MQTT variables (slac state, session events, forwarded PnC
    #: requests). The MQTT/HW back-end sees wire-level evidence only.
    supports_internal_state = False

    async def start(self, timeout: float = 10.0):
        raise NotImplementedError

    def stop(self):
        raise NotImplementedError

    # -- EV control-pilot commands ----------------------------------------
    async def enable(self, value: bool):
        raise NotImplementedError

    async def set_cp_state(self, state: str):
        raise NotImplementedError

    async def allow_power_on(self, value: bool):
        raise NotImplementedError

    async def diode_fail(self, value: bool):
        raise NotImplementedError

    # -- SUT-driven CP observations (register BEFORE start) ----------------
    def subscribe_bsp_measurement(self, handler):
        raise NotImplementedError

    def subscribe_bsp_event(self, handler):
        raise NotImplementedError

    # -- SIL-only SUT-internal observations --------------------------------
    def subscribe_internal(self, connection_id: str, variable: str, handler):
        """Subscribe to a SUT-internal EVerest variable (SIL only). The HW
        driver has no such visibility and raises -- callers must gate on
        ``supports_internal_state`` first (ConformanceTestEv does)."""
        raise NotImplementedError(
            "internal-state observation is not available in HW mode")

    @property
    def probe(self):
        """The underlying ProbeModule (SIL only), else None. The PnC
        provisioning responder needs it; it is absent in HW mode."""
        return None


class ProbeEvDriver(EvBspDriver):
    """SIL back-end: pure delegation to today's ProbeModule calls.

    Behaviourally identical to the pre-driver harness -- commands go through
    ``probe.call_command`` and observations through ``probe.subscribe_variable``
    on the module ids resolved by ConformanceTestEv (default "ev_bsp")."""

    supports_internal_state = True

    def __init__(self, probe_module, ev_bsp_id: str = "ev_bsp"):
        self._probe = probe_module
        self._ev_bsp = ev_bsp_id

    async def start(self, timeout: float = 10.0):
        # Subscriptions/implementations must already be registered (the fixture
        # calls setup_subscriptions before start), exactly as before.
        self._probe.start()
        await self._probe.wait_to_be_ready(timeout=timeout)

    def stop(self):
        # The ProbeModule lifetime is owned by everest_core teardown; nothing
        # extra to stop here (kept for interface symmetry).
        pass

    async def enable(self, value: bool):
        await self._probe.call_command(self._ev_bsp, "enable", {"value": value})

    async def set_cp_state(self, state: str):
        await self._probe.call_command(self._ev_bsp, "set_cp_state",
                                       {"cp_state": state})

    async def allow_power_on(self, value: bool):
        await self._probe.call_command(self._ev_bsp, "allow_power_on",
                                       {"value": value})

    async def diode_fail(self, value: bool):
        await self._probe.call_command(self._ev_bsp, "diode_fail",
                                       {"value": value})

    def subscribe_bsp_measurement(self, handler):
        self._probe.subscribe_variable(self._ev_bsp, "bsp_measurement", handler)

    def subscribe_bsp_event(self, handler):
        self._probe.subscribe_variable(self._ev_bsp, "bsp_event", handler)

    def subscribe_internal(self, connection_id: str, variable: str, handler):
        self._probe.subscribe_variable(connection_id, variable, handler)

    @property
    def probe(self):
        return self._probe


class MqttEvDriver(EvBspDriver):
    """HW back-end: the external ev_board_support MQTT API, no EVerest.

    Publishes bare-JSON command payloads on ``e2m/`` (enable/allow_power_on/
    diode_fail = bare bool, set_cp_state = bare string, heartbeat = bare int)
    and subscribes ``m2e/{bsp_measurement,bsp_event,communication_check}`` on a
    single long-lived paho client (qos=1). See Topics.cpp / ev_bsp_api.cpp /
    bsp_bridge.cpp for the wire format.

    The real ChargeBridge forces the CP to state A if the EVerest-side heartbeat
    goes stale for >2 s (ev_bsp_api.cpp check_everest_heartbeat), so a 1 s
    heartbeat thread runs for the whole session -- it is mandatory, not
    cosmetic. The real CB reports a CpState_E as bsp_event "Disconnected"; that
    is normalized back to "E" here so the harness sees the same alphabet as SIL.
    """

    #: base heartbeat id; incremented every tick (delta must stay <= 1 or the
    #: firmware logs a mismatch -- see ev_bsp_api::receive_heartbeat).
    _HEARTBEAT_PERIOD_S = 1.0

    def __init__(self, host: str = "127.0.0.1", port: int = 1883,
                 module_id: str = "ev_bsp", api_version: int = 1,
                 client_id: str = None):
        self._host = host
        self._port = int(port)
        base = "everest_api/%d/ev_board_support/%s" % (api_version, module_id)
        self._e2m = base + "/e2m/"
        self._m2e = base + "/m2e/"
        self._client_id = client_id or ("conformance-ev-%d" % (time.time_ns() % 100000))

        self._bsp_measurement_cb = None
        self._bsp_event_cb = None

        self._client = None
        self._comm_check_event = threading.Event()
        self._hb_stop = threading.Event()
        self._hb_thread = None
        self._hb_id = 0

    # -- lifecycle ---------------------------------------------------------
    async def start(self, timeout: float = 10.0):
        import paho.mqtt.client as mqtt

        # paho v2 changed the CallbackAPIVersion signature; support both.
        try:
            self._client = mqtt.Client(
                mqtt.CallbackAPIVersion.VERSION1, client_id=self._client_id)
        except (AttributeError, TypeError):
            self._client = mqtt.Client(client_id=self._client_id)

        self._client.on_message = self._on_message
        self._client.connect(self._host, self._port, keepalive=30)
        for var in ("bsp_measurement", "bsp_event", "communication_check"):
            self._client.subscribe(self._m2e + var, qos=1)
        self._client.loop_start()

        # Start the mandatory heartbeat immediately so a real CB never trips its
        # >2 s staleness watchdog while we wait for the first communication_check.
        self._hb_thread = threading.Thread(
            target=self._heartbeat_loop, name="ev-bsp-heartbeat", daemon=True)
        self._hb_thread.start()

        # Liveness gate: one communication_check proves the DUT-side API bridge
        # (real CB firmware or cb_tandem_sim) is alive on this broker.
        if not self._comm_check_event.wait(timeout=timeout):
            self.stop()
            raise TimeoutError(
                "no ev_board_support communication_check on %s within %.1fs "
                "(DUT not reachable on %s:%d?)"
                % (self._m2e + "communication_check", timeout,
                   self._host, self._port))

    def stop(self):
        self._hb_stop.set()
        if self._hb_thread is not None:
            self._hb_thread.join(timeout=2.0)
            self._hb_thread = None
        if self._client is not None:
            try:
                self._client.loop_stop()
                self._client.disconnect()
            except Exception:  # best-effort teardown
                pass
            self._client = None

    # -- command publish (bare-JSON payloads) ------------------------------
    def _publish(self, var: str, value):
        payload = json.dumps(value)
        self._client.publish(self._e2m + var, payload=payload, qos=1)

    async def enable(self, value: bool):
        self._publish("enable", bool(value))

    async def set_cp_state(self, state: str):
        self._publish("set_cp_state", str(state))

    async def allow_power_on(self, value: bool):
        self._publish("allow_power_on", bool(value))

    async def diode_fail(self, value: bool):
        self._publish("diode_fail", bool(value))

    # -- observation subscriptions -----------------------------------------
    def subscribe_bsp_measurement(self, handler):
        self._bsp_measurement_cb = handler

    def subscribe_bsp_event(self, handler):
        self._bsp_event_cb = handler

    # -- internals ---------------------------------------------------------
    def _heartbeat_loop(self):
        while not self._hb_stop.is_set():
            try:
                self._hb_id += 1
                self._publish("heartbeat", self._hb_id)
            except Exception as exc:  # transient publish failure: keep going
                logger.debug("heartbeat publish failed: %s", exc)
            self._hb_stop.wait(self._HEARTBEAT_PERIOD_S)

    def _on_message(self, _client, _userdata, msg):
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            logger.debug("undecodable m2e payload on %s", msg.topic)
            return
        topic = msg.topic
        if topic.endswith("/communication_check"):
            self._comm_check_event.set()
            return
        if topic.endswith("/bsp_measurement"):
            if self._bsp_measurement_cb is not None:
                self._bsp_measurement_cb(payload)
            return
        if topic.endswith("/bsp_event"):
            # Normalize the real-CB "Disconnected" (CpState_E) back to "E" so the
            # harness sees the SIL/probe alphabet ({A..F}).
            if isinstance(payload, dict) and payload.get("event") == "Disconnected":
                payload = dict(payload, event="E")
            if self._bsp_event_cb is not None:
                self._bsp_event_cb(payload)
            return
