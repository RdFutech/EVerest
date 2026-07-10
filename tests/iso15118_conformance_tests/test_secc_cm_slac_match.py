# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-5 SECC conformance tests, section 8.3.4 -- CmSlacMatch.
"""

import asyncio

import pytest

from everest.testing.core_utils.common import Requirement

from harness.slac_messages import Defs, CmSlacMatchCnf, derive_nid_from_nmk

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

RUN_ID = bytes([0x0F, 0x1E, 0x2D, 0x3C, 0x4B, 0x5A, 0x69, 0x78])
SIL_TIMING_MARGIN_S = 0.8
TT_MATCH_RESPONSE_S = Defs.TT_MATCH_RESPONSE_MS / 1000.0


def _assert_valid_match_cnf(cnf, ev_mac, evse_mac, run_id):
    assert cnf is not None, "no CM_SLAC_MATCH.CNF received"
    assert cnf.run_id == run_id, \
        f"run_id mismatch: cnf={cnf.run_id.hex()} req={run_id.hex()}"
    assert cnf.application_type == Defs.COMMON_APPLICATION_TYPE
    assert cnf.security_type == Defs.COMMON_SECURITY_TYPE
    assert cnf.mvf_length == Defs.CM_SLAC_MATCH_CNF_MVF_LENGTH
    assert cnf.pev_mac == ev_mac, \
        f"pev_mac mismatch: {cnf.pev_mac.hex()} != {ev_mac.hex()}"
    assert cnf.evse_mac == evse_mac, \
        f"evse_mac mismatch: {cnf.evse_mac.hex()} != {evse_mac.hex()}"
    # NMK: 16 bytes, non-zero.
    assert len(cnf.nmk) == Defs.NMK_LEN
    assert cnf.nmk != b"\x00" * Defs.NMK_LEN, "NMK must be non-zero"
    # NID: 7 bytes, consistent with the NMK (SHA-256 x5 derivation).
    assert len(cnf.nid) == Defs.NID_LEN
    assert cnf.nid == derive_nid_from_nmk(cnf.nmk), \
        f"NID {cnf.nid.hex()} not consistent with NMK {cnf.nmk.hex()}"


async def test_tc_secc_cmn_vtb_cm_slac_match_001(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacMatch_001.

    Test objective: Test System executes GoodCase procedure without SLAC
    validation process, sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters and waits for
    CM_SLAC_MATCH.CNF message. Test System then checks that a CM_SLAC_MATCH.CNF
    message with the current runID, valid NID and NMK, EV MAC, EVSE MAC and all
    additional valid parameter is sent by the SUT.
    """
    ev = conformance_ev
    # Pre-condition f_SECC_CMN_PR_AttenuationCharacterization_001: state B,
    # CM_SLAC_PARM exchange, sounding and CM_ATTEN_CHAR.RSP.
    await ev.good_case(up_to="atten_char", run_id=RUN_ID)

    cnf, latency = await ev.slac_match(
        run_id=RUN_ID, timeout_s=TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)

    _assert_valid_match_cnf(cnf, ev.mac, ev.link.evse_mac, RUN_ID)
    assert latency <= TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S

    # Program the EV-side modem with the matched NMK so the simulated HPGP link
    # comes up (link_status_detection is enabled): the SECC only leaves
    # WaitForLinkState for MATCHED once the link is reported up.
    await ev.set_key(nmk=cnf.nmk)

    # After a successful match the SECC SLAC state must be MATCHED.
    await ev.wait_for_slac_state("MATCHED", timeout_s=5.0)


async def test_tc_secc_cmn_vtb_cm_slac_match_003(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacMatch_003.

    Test objective: Test System executes GoodCase procedure without SLAC
    validation process, sends a CM_SLAC_MATCH.REQ (current runID, EV MAC, EVSE
    MAC) and ignores the received CM_SLAC_MATCH.CNF. After 'TT_match_response'
    timeout, Test System sends another CM_SLAC_MATCH.REQ and waits for the
    repetition of a valid CM_SLAC_MATCH.CNF. Test System then checks that a
    CM_SLAC_MATCH.CNF with the current runID, valid NID and NMK, EV MAC, EVSE
    MAC and all additional valid parameters is retransmitted by the SUT.

    Requires ``link_status_detection: true`` in the SUT config: only then does
    the SECC park in WaitForLinkState after the first CNF (the HPGP link is not
    yet up because the EV has deliberately not programmed its modem) and
    retransmit CM_SLAC_MATCH.CNF on the repeated REQ. We must therefore NOT
    call set_key before re-sending the REQ.
    """
    ev = conformance_ev
    await ev.good_case(up_to="atten_char", run_id=RUN_ID)

    # First REQ -> receive and ignore the CNF. Do NOT set_key: the SECC stays in
    # WaitForLinkState (link down) so it can answer a repeated MATCH.REQ.
    cnf1, _ = await ev.slac_match(
        run_id=RUN_ID, timeout_s=TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    assert cnf1 is not None

    # Wait past TT_match_response, then re-send the REQ and expect a retransmit.
    await asyncio.sleep(TT_MATCH_RESPONSE_S + 0.1)
    cnf2, _ = await ev.slac_match(
        run_id=RUN_ID, timeout_s=TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    _assert_valid_match_cnf(cnf2, ev.mac, ev.link.evse_mac, RUN_ID)

    # Completion (optional): now bring the link up and confirm the SECC reaches
    # MATCHED, exercising the WaitForLinkState -> MatchedState transition.
    await ev.set_key(nmk=cnf2.nmk)
    await ev.wait_for_slac_state("MATCHED", timeout_s=5.0)


async def test_tc_secc_cmn_vtb_cm_slac_match_005(conformance_ev):
    """TC_SECC_CMN_VTB_CmSlacMatch_005.

    Test objective: Test System executes GoodCase procedure without SLAC
    validation process and sends a CM_SLAC_MATCH.REQ message with the current
    runID, EV MAC, EVSE MAC and all additional valid parameters after
    TT_EVSE_match_session timer has expired. Test System then checks that no
    CM_SLAC_MATCH.CNF message is sent by the SUT until the TT_match_response
    timer has expired.
    """
    ev = conformance_ev
    await ev.good_case(up_to="atten_char", run_id=RUN_ID)

    # Let the TT_EVSE_match_session timer (10 s) expire before matching.
    await asyncio.sleep(Defs.TT_EVSE_MATCH_SESSION_MS / 1000.0 + 1.0)
    ev.link.drain()

    await ev.slac_match(run_id=RUN_ID, wait=False)
    # No CM_SLAC_MATCH.CNF must be produced (the session has timed out).
    await asyncio.to_thread(ev.link.expect_none, CmSlacMatchCnf.MMTYPE,
                            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
