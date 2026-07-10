# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-5 SECC conformance tests, section 8.3.1 -- CmSlacParm.

Test System is the pytest process; the SUT is a full EVerest DC charger.
See conftest.py for the environment / probe / PLC-link fixtures.
"""

import pytest

from everest.testing.core_utils.common import Requirement

from harness.slac_messages import Defs

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.xdist_group(name="iso15118_5_slac_conformance"),
    pytest.mark.everest_core_config("config-test-conformance-dc.yaml"),
    pytest.mark.probe_module(connections={
        "ev_bsp": [Requirement("ev_bsp", "main")],
        "slac": [Requirement("slac", "main")],
        "evse_manager": [Requirement("connector_1", "evse")],
    }),
]

RUN_ID = bytes([0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88])
# Response time budget: TT_match_response (200 ms) plus a generous SIL margin
# (MQTT round trips + python), per the "-3 timer + small margin" guidance.
SIL_TIMING_MARGIN_S = 0.8
TT_MATCH_RESPONSE_S = Defs.TT_MATCH_RESPONSE_MS / 1000.0


def _assert_valid_parm_cnf(cnf, ev_mac, run_id):
    assert cnf is not None, "no CM_SLAC_PARM.CNF received"
    assert cnf.run_id == run_id, \
        f"run_id mismatch: cnf={cnf.run_id.hex()} req={run_id.hex()}"
    assert cnf.application_type == Defs.COMMON_APPLICATION_TYPE
    assert cnf.security_type == Defs.COMMON_SECURITY_TYPE
    assert cnf.m_sound_target == Defs.BROADCAST_MAC, \
        f"m_sound_target must be broadcast, got {cnf.m_sound_target.hex()}"
    assert cnf.num_sounds == Defs.CM_SLAC_PARM_CNF_NUM_SOUNDS
    assert cnf.timeout == Defs.CM_SLAC_PARM_CNF_TIMEOUT
    assert cnf.resp_type == Defs.CM_SLAC_PARM_CNF_RESP_TYPE
    assert cnf.forwarding_sta == ev_mac, \
        f"forwarding_sta must be EV MAC, got {cnf.forwarding_sta.hex()}"


async def _run_cm_slac_parm(ev, cp_state):
    await ev.plug_in(cp_state=cp_state)
    cnf, latency = await ev.slac_parm(run_id=RUN_ID,
                                      timeout_s=TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    _assert_valid_parm_cnf(cnf, ev.mac, RUN_ID)
    assert latency <= TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S, \
        f"CM_SLAC_PARM.CNF latency {latency:.3f}s exceeds TT_match_response budget"
    # The SECC must have entered the SLAC MATCHING state.
    await ev.wait_for_slac_state("MATCHING", timeout_s=2.0)


async def test_tc_secc_cmn_vtb_cm_slac_parm_001(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacParm_001.

    Test objective: Test System executes GoodCase procedure, indicates the
    initial CP State B transition independent of duty cycle. Test System then
    sends a CM_SLAC_PARM.REQ message with a valid runID and all additional
    valid parameters and waits for the CM_SLAC_PARM.CNF message. Test System
    then checks that a CM_SLAC_PARM.CNF message with the current runID, EV MAC
    and all additional valid parameters is sent by the SUT.
    """
    await _run_cm_slac_parm(conformance_ev, cp_state="B")


async def test_tc_secc_cmn_vtb_cm_slac_parm_002(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacParm_002.

    Test objective: as _001 but Test System indicates the initial CP State C
    transition independent of duty cycle before sending CM_SLAC_PARM.REQ, and
    checks the CM_SLAC_PARM.CNF with the current runID, EV MAC and all
    additional valid parameters is sent by the SUT.
    """
    await _run_cm_slac_parm(conformance_ev, cp_state="C")


async def test_tc_secc_cmn_vtb_cm_slac_parm_003(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacParm_003.

    Test objective: as _001 but Test System indicates the initial CP State D
    transition independent of duty cycle before sending CM_SLAC_PARM.REQ, and
    checks the CM_SLAC_PARM.CNF with the current runID, EV MAC and all
    additional valid parameters is sent by the SUT.
    """
    await _run_cm_slac_parm(conformance_ev, cp_state="D")
