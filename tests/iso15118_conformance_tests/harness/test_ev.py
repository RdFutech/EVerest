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
import logging
import threading
import time

from .plc_link import PlcLink
from .slac_messages import (
    Defs,
    CmSetKeyReq, CmSetKeyCnf,
    CmSlacParmReq, CmSlacParmCnf,
    CmStartAttenCharInd,
    CmMnbcSoundInd,
    CmAttenProfileInd,
    CmAttenCharInd, CmAttenCharRsp,
    CmSlacMatchReq, CmSlacMatchCnf,
    build_frame, derive_nid_from_nmk,
)

logger = logging.getLogger(__name__)

DEFAULT_RUN_ID = bytes([0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08])


class ConformanceTestEv:
    """EV side of the SLAC conformance harness."""

    def __init__(self, probe_module, link: PlcLink, connection_ids=None):
        self.probe = probe_module
        self.link = link
        self.mac = link.src_mac
        ids = connection_ids or {}
        self._ev_bsp = ids.get("ev_bsp", "ev_bsp")
        self._slac = ids.get("slac", "slac")
        self._evse_manager = ids.get("evse_manager", "evse_manager")

        self._lock = threading.Lock()
        self._duty = None
        self.slac_states = []
        self.session_events = []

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
    }

    def record_measurement(self, name, value_s, budget_name=None):
        """Record a latency measurement against an optional -3 timer budget.

        value_s is seconds (as computed in the harness); it is reported in ms.
        passed = value <= budget when a budget is set, else True.
        """
        value_ms = value_s * 1000.0
        budget_ms = self._BUDGET_MS.get(budget_name) if budget_name else None
        passed = (value_ms <= budget_ms) if budget_ms is not None else True
        self.measurements.append({
            "name": name,
            "value_ms": round(value_ms, 1),
            "budget_ms": budget_ms,
            "budget_name": budget_name,
            "passed": passed,
        })

    # -- probe subscriptions (register BEFORE probe.start()) ---------------
    def setup_subscriptions(self):
        self.probe.subscribe_variable(self._ev_bsp, "bsp_measurement",
                                      self._on_bsp_measurement)
        self.probe.subscribe_variable(self._slac, "state", self._on_slac_state)
        self.probe.subscribe_variable(self._evse_manager, "session_event",
                                      self._on_session_event)

    def _on_bsp_measurement(self, msg):
        try:
            duty = msg.get("cp_pwm_duty_cycle")
        except AttributeError:
            duty = None
        if duty is not None:
            with self._lock:
                self._duty = duty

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
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            with self._lock:
                if state in self.slac_states:
                    return
            await asyncio.sleep(0.1)
        raise TimeoutError(
            f"SECC slac state '{state}' not reached within {timeout_s}s; "
            f"observed {self.slac_states}")

    async def _wait_for_duty(self, target=5.0, tol=1.5, timeout_s=15.0):
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            d = self.duty
            if d is not None and abs(d - target) <= tol:
                return d
            await asyncio.sleep(0.1)
        raise TimeoutError(
            f"CP PWM duty ~{target}% not observed within {timeout_s}s "
            f"(last={self.duty})")

    # -- low level frame TX ------------------------------------------------
    def _dst(self):
        return self.link.evse_mac if self.link.evse_mac else Defs.BROADCAST_MAC

    def _send(self, msg):
        frame = build_frame(self._dst(), self.mac, msg.MMTYPE, msg.pack())
        self.link.send(frame)

    async def _expect(self, mm_type, timeout_s, predicate=None):
        return await asyncio.to_thread(self.link.expect, mm_type, timeout_s,
                                       predicate)

    # -- pre-conditions / behaviours --------------------------------------
    async def plug_in(self, cp_state: str = "B", duty_timeout_s: float = 30.0,
                      wait_matching: bool = True):
        """f_SECC_CMN_PR_StateB_001: enable EV BSP, apply CP state B, wait
        until the SECC applies ~5% PWM (DC HLC). Optionally step to C/D.

        The 5% duty check alone is not a reliable gate: the sim's CP wire may
        still report the previous test's 5% while the fresh SUT instance is
        still booting (its EvseManager takes several seconds to reach "ready"
        and only then processes CP B and starts SLAC). The SECC slac state
        (probe-observed, strictly per-instance) reaching MATCHING is the
        authoritative signal that ENTER_BCD happened and CM_SLAC_PARM.REQ
        will be answered."""
        await self.probe.call_command(self._ev_bsp, "enable", {"value": True})
        await self.probe.call_command(self._ev_bsp, "set_cp_state",
                                      {"cp_state": "B"})
        if wait_matching:
            await self.wait_for_slac_state("MATCHING",
                                           timeout_s=duty_timeout_s)
        await self._wait_for_duty(target=5.0, timeout_s=duty_timeout_s)
        if cp_state != "B":
            await self.probe.call_command(self._ev_bsp, "set_cp_state",
                                          {"cp_state": cp_state})
            await asyncio.sleep(0.3)

    async def unplug(self):
        try:
            await self.probe.call_command(self._ev_bsp, "set_cp_state",
                                          {"cp_state": "A"})
            await self.probe.call_command(self._ev_bsp, "enable",
                                          {"value": False})
        finally:
            self.link.drain()

    async def slac_parm(self, run_id=DEFAULT_RUN_ID, application_type=0,
                        security_type=0, wait=True,
                        timeout_s=1.0, **overrides):
        """f_SECC_CMN_PR_CmSlacParm_001: send CM_SLAC_PARM.REQ, optionally
        wait for CM_SLAC_PARM.CNF. Returns (CmSlacParmCnf|None, latency_s)."""
        req = CmSlacParmReq(application_type=application_type,
                            security_type=security_type, run_id=run_id,
                            **overrides)
        t0 = time.monotonic()
        self._send(req)
        if not wait:
            return None, None
        frame, rx = await self._expect(
            CmSlacParmCnf.MMTYPE, timeout_s,
            predicate=lambda f: f.decode().run_id == run_id)
        latency = rx - t0
        self.record_measurement("CM_SLAC_PARM.CNF response time", latency,
                                "TT_match_response")
        return frame.decode(), latency

    async def start_atten_char(self, run_id=DEFAULT_RUN_ID,
                              num_sounds=Defs.CM_SLAC_PARM_CNF_NUM_SOUNDS,
                              timeout=Defs.CM_SLAC_PARM_CNF_TIMEOUT,
                              resp_type=Defs.CM_SLAC_PARM_CNF_RESP_TYPE,
                              **overrides):
        msg = CmStartAttenCharInd(num_sounds=num_sounds, timeout=timeout,
                                  resp_type=resp_type,
                                  forwarding_sta=self.mac, run_id=run_id,
                                  **overrides)
        self._send(msg)

    async def mnbc_sound(self, run_id=DEFAULT_RUN_ID, remaining_sound_count=0,
                        inject_profile=False, profile_db=25, **overrides):
        msg = CmMnbcSoundInd(remaining_sound_count=remaining_sound_count,
                             run_id=run_id, **overrides)
        self._send(msg)
        if inject_profile:
            # SIL-only: synthesize the CM_ATTEN_PROFILE.IND toward the EVSE
            # (normally produced by the sim's virtual modem).
            prof = CmAttenProfileInd(pev_mac=self.mac,
                                     num_groups=Defs.AAG_LIST_LEN,
                                     aag=bytes([profile_db]) * Defs.AAG_LIST_LEN)
            self._send(prof)

    async def atten_char_rsp(self, run_id=DEFAULT_RUN_ID, **overrides):
        msg = CmAttenCharRsp(source_address=self.mac, run_id=run_id,
                             result=Defs.CM_ATTEN_CHAR_RSP_RESULT, **overrides)
        self._send(msg)

    async def sounding(self, run_id=DEFAULT_RUN_ID,
                      n_start_atten=Defs.C_EV_START_ATTEN_CHAR_INDS,
                      n_sounds=Defs.CM_SLAC_PARM_CNF_NUM_SOUNDS,
                      inject_profiles=False, profile_db=25,
                      atten_char_timeout_s=3.0):
        """f_SECC_CMN_PR_AttenuationCharacterization_001: 3x START_ATTEN_CHAR
        + N x MNBC_SOUND (decrementing countdown), then wait for the SECC's
        CM_ATTEN_CHAR.IND. Returns (CmAttenCharInd, latency_s)."""
        interval = Defs.TP_EV_BATCH_MSG_INTERVAL_MS / 1000.0
        t0 = time.monotonic()
        for _ in range(n_start_atten):
            await self.start_atten_char(run_id=run_id, num_sounds=n_sounds)
            await asyncio.sleep(interval)
        for i in range(n_sounds):
            remaining = n_sounds - 1 - i
            await self.mnbc_sound(run_id=run_id, remaining_sound_count=remaining,
                                  inject_profile=inject_profiles,
                                  profile_db=profile_db)
            await asyncio.sleep(interval)
        frame, rx = await self._expect(
            CmAttenCharInd.MMTYPE, atten_char_timeout_s,
            predicate=lambda f: f.decode().run_id == run_id)
        latency = rx - t0
        # The tests assert this latency against TT_EV_atten_results (+SIL
        # margin); report the pure -3 timer as the budget.
        self.record_measurement("CM_ATTEN_CHAR.IND after sounding", latency,
                                "TT_EV_atten_results")
        return frame.decode(), latency

    async def slac_match(self, run_id=DEFAULT_RUN_ID, wait=True,
                        timeout_s=1.0, **overrides):
        """f_SECC_CMN_PR_CmSlacMatch: send CM_SLAC_MATCH.REQ, optionally wait
        for CM_SLAC_MATCH.CNF. Returns (CmSlacMatchCnf|None, latency_s)."""
        evse_mac = overrides.pop("evse_mac", self.link.evse_mac)
        assert evse_mac is not None, (
            "EVSE MAC unknown: no EVSE frame observed yet to learn it from")
        req = CmSlacMatchReq(pev_id=b"\x00" * Defs.STATION_ID_LEN,
                             pev_mac=self.mac,
                             evse_id=b"\x00" * Defs.STATION_ID_LEN,
                             evse_mac=evse_mac, run_id=run_id, **overrides)
        t0 = time.monotonic()
        self._send(req)
        if not wait:
            return None, None
        frame, rx = await self._expect(
            CmSlacMatchCnf.MMTYPE, timeout_s,
            predicate=lambda f: f.decode().run_id == run_id)
        latency = rx - t0
        self.record_measurement("CM_SLAC_MATCH.CNF response time", latency,
                                "TT_match_response")
        return frame.decode(), latency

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

    # -- composite good-case procedure ------------------------------------
    async def good_case(self, up_to: str, run_id=DEFAULT_RUN_ID,
                       cp_state="B"):
        """Run the -5 GoodCase procedure up to a given phase.

        Phases (cumulative): "state_b", "slac_parm", "atten_char", "matched".
        Returns a dict of the artifacts produced along the way.
        """
        result = {}
        await self.plug_in(cp_state=cp_state)
        if up_to == "state_b":
            return result

        cnf, latency = await self.slac_parm(run_id=run_id)
        result["parm_cnf"] = cnf
        result["parm_latency"] = latency
        if up_to == "slac_parm":
            return result

        atten, atten_latency = await self.sounding(run_id=run_id)
        result["atten_char"] = atten
        result["atten_latency"] = atten_latency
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
        return result
