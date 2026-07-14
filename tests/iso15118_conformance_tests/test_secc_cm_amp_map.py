# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-5 SECC conformance tests, section 8.3.6 -- CmAmpMap.

Test System is the pytest process; the SUT is a full EVerest DC charger.
See conftest.py for the environment / probe / PLC-link fixtures.

The optional CM_AMP_MAP exchange is NOT implemented by this SUT
(PIXIT_CMN_CMN_CmAmpMap := false -- EvseSlac has no CM_AMP_MAP handler). Rather
than skip the whole group NOT APPLICABLE, each TC whose observable behaviour does
NOT require RF/carrier transmission-power measurement is RUN against the real SUT
and asserts the ATS-expected behaviour:

  * _002/_003/_004 : the SUT is expected to TRANSMIT CM_AMP_MAP.REQ (to reduce
    carrier TX power). EvseSlac never does -> the sequence is absent -> xfail.
  * _005 : send an INVALID CM_AMP_MAP.REQ (amLen=0); the SUT must not answer with
    a CM_AMP_MAP.CNF. EvseSlac ignores the unhandled MME -> no CNF -> PASSES.
  * _006/_007 : send a valid CM_AMP_MAP.REQ and expect CM_AMP_MAP.CNF. EvseSlac
    does not answer -> xfail.
  * _001 : same CM_AMP_MAP.CNF observation as _006/_007 (valid REQ -> CNF result
    00) -> xfail (EvseSlac sends no CNF). The additional RF/carrier
    transmission-power MEASUREMENT is not asserted (no SIL PSD measurement).
  * _008 : the SDP-layer part IS driven (send the amp-map REQ, then a valid SDP
    request, assert a valid SDP response); the allocatable-carrier bandwidth RF
    measurement after the amp-map process is not asserted (no SIL PLC measurement).
"""

import asyncio
import struct

import pytest

from everest.testing.core_utils.common import Requirement

from harness.pics import Timers
from harness.slac_messages import build_frame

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

RUN_ID = bytes([0x2A, 0x3B, 0x4C, 0x5D, 0x6E, 0x7F, 0x80, 0x91])
SIL_TIMING_MARGIN_S = 0.8
TT_MATCH_RESPONSE_S = Timers.TT_MATCH_RESPONSE_MS / 1000.0
TT_AMP_MAP_EXCHANGE_S = Timers.TT_AMP_MAP_EXCHANGE_MS / 1000.0

# HomePlug GP CM_AMP_MAP message MMTYPEs (base | mode): REQ=0x601C, CNF=0x601D.
CM_AMP_MAP_REQ_MMTYPE = 0x601C
CM_AMP_MAP_CNF_MMTYPE = 0x601D

_AMP_MAP_ABSENT_XFAIL = (
    "EvseSlac does not implement the optional CM_AMP_MAP feature "
    "(PIXIT_CMN_CMN_CmAmpMap := false): it never transmits a CM_AMP_MAP.REQ to "
    "reduce carrier transmission power, so the SUT-initiated amp-map sequence "
    "this TC observes is absent on the wire.")
_AMP_MAP_NO_CNF_XFAIL = (
    "EvseSlac does not implement CM_AMP_MAP: the CM_AMP_MAP.REQ MME is unhandled, "
    "so the SUT never answers with the CM_AMP_MAP.CNF this TC requires.")


# TCs whose observable behaviour requires the CM_AMP_MAP feature. EvseSlacNeo
# implements it (transmit-power limitation, ISO 15118-3 A.9.6) and runs the real
# assertions; the legacy EvseSlac stack has no CM_AMP_MAP handler
# (PIXIT_CMN_CMN_CmAmpMap := false) and records the deviation. 002/003/004 observe
# a SUT-initiated CM_AMP_MAP.REQ; 001/006/007 require a CM_AMP_MAP.CNF answer.
_AMP_MAP_INITIATOR_TCS = ("002", "003", "004")
_AMP_MAP_RESPONDER_TCS = ("001", "006", "007")


@pytest.fixture(autouse=True)
def _amp_map_xfail_for_evseslac(request, slac_impl):
    if slac_impl == "EvseSlacNeo":
        return
    name = request.node.name
    for tc in _AMP_MAP_INITIATOR_TCS:
        if f"cm_amp_map_{tc}" in name:
            pytest.xfail(_AMP_MAP_ABSENT_XFAIL)
    for tc in _AMP_MAP_RESPONDER_TCS:
        if f"cm_amp_map_{tc}" in name:
            pytest.xfail(_AMP_MAP_NO_CNF_XFAIL)


def _amp_map_req_frame(ev, amlen, amdata=b""):
    """Build a CM_AMP_MAP.REQ ethernet frame (AMLEN[2, little-endian] + AMDATA)
    addressed to the learned SUT MAC. AMDATA carries packed 4-bit amplitude
    values; its exact content is irrelevant here because the SUT does not
    implement the MME -- we only exercise the SUT's handling of the request."""
    dst = ev.link.evse_mac
    assert dst is not None, "EVSE MAC unknown (no SUT frame observed yet)"
    payload = struct.pack("<H", amlen) + bytes(amdata)
    return build_frame(dst, ev.mac, CM_AMP_MAP_REQ_MMTYPE, payload)


async def test_tc_secc_cmn_vtb_cm_amp_map_001(conformance_ev):
    """TC_SECC_CMN_VTB_CmAmpMap_001.

    Test objective: Test System executes GoodCase procedure, establishes a new
    AVLN and sends CM_AMP_MAP.REQ message with a new amplitude map and all
    additional valid parameters. Test System then checks that a CM_AMP_MAP.CNF
    message with 'result' equals to '00'H is sent by the SUT. Furthermore the
    reduction of the transmission power of the requested carriers will be checked
    with additional equipment.

    The observable behaviour (a CM_AMP_MAP.CNF result=00 for a valid REQ) is
    driven and asserted here exactly as _006/_007. EvseSlac does not implement
    CM_AMP_MAP -> no CNF -> xfail. The additional RF/carrier transmission-power
    MEASUREMENT ("checked with additional equipment" -- reduction of the requested
    carriers' TX power) is not achievable on a SIL rig (no physical PLC PSD
    measurement) and is not asserted here.
    """
    ev = conformance_ev
    await ev.good_case(up_to="matched", run_id=RUN_ID)
    # The CM_AMP_MAP precondition (f_SECC_CMN_PR_PLCLinkStatus_001) is an
    # established AVLN. good_case("matched") programs the NMK but returns before
    # the SECC finishes WaitForLink -> MATCHED, so wait for the matched state
    # before exercising the amp-map exchange (otherwise a REQ can race in during
    # WaitForLink, where the SECC does not yet answer it).
    await ev.wait_for_slac_state("MATCHED", timeout_s=5.0)
    # Valid CM_AMP_MAP.REQ (amLen=2 nibbles at max amplitude); expect a CM_AMP_MAP
    # .CNF result=00. EvseSlac does not answer -> expect() raises TimeoutError -> xfail.
    ev.link.send(_amp_map_req_frame(ev, amlen=0x0002, amdata=b"\xff"))
    frame, _ = await asyncio.to_thread(
        ev.link.expect, CM_AMP_MAP_CNF_MMTYPE,
        TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    assert frame is not None


async def test_tc_secc_cmn_vtb_cm_amp_map_002(conformance_ev):
    """TC_SECC_CMN_VTB_CmAmpMap_002.

    Test objective: Test System executes GoodCase procedure and establishes a
    new AVLN. Test System then checks that CM_AMP_MAP.REQ message with a new
    amplitude map and all additional valid parameters is sent by the SUT until
    'par_TT_amp_map_exchange' has expired.
    """
    ev = conformance_ev
    await ev.good_case(up_to="matched", run_id=RUN_ID)
    # The CM_AMP_MAP precondition (f_SECC_CMN_PR_PLCLinkStatus_001) is an
    # established AVLN. good_case("matched") programs the NMK but returns before
    # the SECC finishes WaitForLink -> MATCHED, so wait for the matched state
    # before exercising the amp-map exchange (otherwise a REQ can race in during
    # WaitForLink, where the SECC does not yet answer it).
    await ev.wait_for_slac_state("MATCHED", timeout_s=5.0)
    # ATS: the SUT transmits CM_AMP_MAP.REQ after establishing the AVLN. EvseSlac
    # does not -> expect() raises TimeoutError -> xfail (see _AMP_MAP_ABSENT_XFAIL).
    frame, _ = await asyncio.to_thread(
        ev.link.expect, CM_AMP_MAP_REQ_MMTYPE,
        TT_AMP_MAP_EXCHANGE_S + SIL_TIMING_MARGIN_S)
    assert frame is not None


async def test_tc_secc_cmn_vtb_cm_amp_map_003(conformance_ev):
    """TC_SECC_CMN_VTB_CmAmpMap_003.

    Test objective: Test System executes GoodCase procedure and counts the
    number of CM_AMP_MAP.REQ repetitions including a new amplitude map and all
    additional valid parameter without sending a CM_AMP_MAP.CNF message until
    the TT_match_response timer has expired. Test System then checks the
    repetition of CM_AMP_MAP.REQ messages and whether it is limited to 2 retries
    by the SUT.
    """
    ev = conformance_ev
    await ev.good_case(up_to="matched", run_id=RUN_ID)
    # The CM_AMP_MAP precondition (f_SECC_CMN_PR_PLCLinkStatus_001) is an
    # established AVLN. good_case("matched") programs the NMK but returns before
    # the SECC finishes WaitForLink -> MATCHED, so wait for the matched state
    # before exercising the amp-map exchange (otherwise a REQ can race in during
    # WaitForLink, where the SECC does not yet answer it).
    await ev.wait_for_slac_state("MATCHED", timeout_s=5.0)
    # ATS: the SUT repeats CM_AMP_MAP.REQ (limited to 2). EvseSlac sends none.
    frame, _ = await asyncio.to_thread(
        ev.link.expect, CM_AMP_MAP_REQ_MMTYPE,
        TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    assert frame is not None


async def test_tc_secc_cmn_vtb_cm_amp_map_004(conformance_ev):
    """TC_SECC_CMN_VTB_CmAmpMap_004.

    Test objective: Test System executes GoodCase procedure and counts the
    number of CM_AMP_MAP.REQ repetitions including a new amplitude map and all
    additional valid parameter after sending an invalid 'result' equals to 'FF'H
    in the CM_AMP_MAP.CNF messages. Test System then checks the repetition of
    CM_AMP_MAP.REQ messages and whether it is limited to 2 retries by the SUT.
    """
    ev = conformance_ev
    await ev.good_case(up_to="matched", run_id=RUN_ID)
    # The CM_AMP_MAP precondition (f_SECC_CMN_PR_PLCLinkStatus_001) is an
    # established AVLN. good_case("matched") programs the NMK but returns before
    # the SECC finishes WaitForLink -> MATCHED, so wait for the matched state
    # before exercising the amp-map exchange (otherwise a REQ can race in during
    # WaitForLink, where the SECC does not yet answer it).
    await ev.wait_for_slac_state("MATCHED", timeout_s=5.0)
    # ATS: the SUT (re)transmits CM_AMP_MAP.REQ after an invalid CNF; EvseSlac
    # never sends a CM_AMP_MAP.REQ in the first place.
    frame, _ = await asyncio.to_thread(
        ev.link.expect, CM_AMP_MAP_REQ_MMTYPE,
        TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    assert frame is not None


async def test_tc_secc_cmn_vtb_cm_amp_map_005(conformance_ev):
    """TC_SECC_CMN_VTB_CmAmpMap_005.

    Test objective: Test System executes GoodCase procedure, establishes a new
    AVLN and sends an invalid CM_AMP_MAP.REQ message with 'amLen' equals to '00'H
    and all additional valid parameters. Test System then checks that no
    CM_AMP_MAP.CNF message is sent by the SUT until TT_match_response timer has
    expired. This sequence will be repeated for 2 retries.

    The required behaviour is the ABSENCE of a CM_AMP_MAP.CNF for an invalid
    request; this SUT (no CM_AMP_MAP handler) ignores the MME entirely, so no CNF
    is produced and the TC RUNS and PASSES.
    """
    ev = conformance_ev
    await ev.good_case(up_to="matched", run_id=RUN_ID)
    # The CM_AMP_MAP precondition (f_SECC_CMN_PR_PLCLinkStatus_001) is an
    # established AVLN. good_case("matched") programs the NMK but returns before
    # the SECC finishes WaitForLink -> MATCHED, so wait for the matched state
    # before exercising the amp-map exchange (otherwise a REQ can race in during
    # WaitForLink, where the SECC does not yet answer it).
    await ev.wait_for_slac_state("MATCHED", timeout_s=5.0)
    # Two retries of the invalid (amLen=0) CM_AMP_MAP.REQ; no CNF must follow.
    for _ in range(2):
        ev.link.send(_amp_map_req_frame(ev, amlen=0x0000))
        await asyncio.to_thread(
            ev.link.expect_none, CM_AMP_MAP_CNF_MMTYPE,
            TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)


async def test_tc_secc_cmn_vtb_cm_amp_map_006(conformance_ev):
    """TC_SECC_CMN_VTB_CmAmpMap_006.

    Test objective: Test System executes GoodCase procedure, establishes a new
    AVLN, sends a CM_AMP_MAP.REQ message with a new amplitude map and all
    additional valid parameters and waits for a valid CM_AMP_MAP.CNF message.
    Test System then sends another valid CM_AMP_MAP.REQ message and checks that a
    CM_AMP_MAP.CNF message with 'result' equals to '00'H and all additional valid
    parameters is sent by the SUT again.
    """
    ev = conformance_ev
    await ev.good_case(up_to="matched", run_id=RUN_ID)
    # The CM_AMP_MAP precondition (f_SECC_CMN_PR_PLCLinkStatus_001) is an
    # established AVLN. good_case("matched") programs the NMK but returns before
    # the SECC finishes WaitForLink -> MATCHED, so wait for the matched state
    # before exercising the amp-map exchange (otherwise a REQ can race in during
    # WaitForLink, where the SECC does not yet answer it).
    await ev.wait_for_slac_state("MATCHED", timeout_s=5.0)
    # Valid CM_AMP_MAP.REQ (amLen=2 nibbles at max amplitude); expect a CNF.
    # EvseSlac does not answer -> expect() raises TimeoutError -> xfail.
    ev.link.send(_amp_map_req_frame(ev, amlen=0x0002, amdata=b"\xff"))
    frame, _ = await asyncio.to_thread(
        ev.link.expect, CM_AMP_MAP_CNF_MMTYPE,
        TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    assert frame is not None


async def test_tc_secc_cmn_vtb_cm_amp_map_007(conformance_ev):
    """TC_SECC_CMN_VTB_CmAmpMap_007.

    Test objective: Test System executes GoodCase procedure, establishes a new
    AVLN and sends a burst of 3 CM_AMP_MAP.REQ messages with a new amplitude map
    and all additional valid parameters. Test System then checks that a
    CM_AMP_MAP.CNF message with 'result' equals to '00'H and all additional valid
    parameters is sent by the SUT for each request message.
    """
    ev = conformance_ev
    await ev.good_case(up_to="matched", run_id=RUN_ID)
    # The CM_AMP_MAP precondition (f_SECC_CMN_PR_PLCLinkStatus_001) is an
    # established AVLN. good_case("matched") programs the NMK but returns before
    # the SECC finishes WaitForLink -> MATCHED, so wait for the matched state
    # before exercising the amp-map exchange (otherwise a REQ can race in during
    # WaitForLink, where the SECC does not yet answer it).
    await ev.wait_for_slac_state("MATCHED", timeout_s=5.0)
    # Burst of 3 valid CM_AMP_MAP.REQ; expect a CM_AMP_MAP.CNF for each. EvseSlac
    # answers none -> expect() raises TimeoutError -> xfail on the first CNF.
    for _ in range(3):
        ev.link.send(_amp_map_req_frame(ev, amlen=0x0002, amdata=b"\xff"))
    frame, _ = await asyncio.to_thread(
        ev.link.expect, CM_AMP_MAP_CNF_MMTYPE,
        TT_MATCH_RESPONSE_S + SIL_TIMING_MARGIN_S)
    assert frame is not None


async def test_tc_secc_cmn_vtb_cm_amp_map_008(conformance_ev):
    """TC_SECC_CMN_VTB_CmAmpMap_008.

    Test objective: Test System executes GoodCase procedure, initiates an
    amplitude map process with transmission power limitation check and sends a
    valid SDP request message. Test System then checks that the SUT sends a valid
    SDP response message. Furthermore the usability of the matched bandwidth
    (number of allocatable carriers) will be checked after amplitude map process.

    The SDP-layer observation IS driven here: after the AVLN is up we send the
    (unhandled, ignored) CM_AMP_MAP.REQ amplitude-map process and then a valid SDP
    request, asserting the SUT answers with a valid SDP response (endpoint). The
    additional carrier/bandwidth (allocatable-carrier) RF measurement after the
    amplitude-map process ("usability of the matched bandwidth") requires physical
    PLC measurement a SIL rig cannot provide and is not asserted.
    """
    ev = conformance_ev
    await ev.good_case(up_to="matched", run_id=RUN_ID)
    # The CM_AMP_MAP precondition (f_SECC_CMN_PR_PLCLinkStatus_001) is an
    # established AVLN. good_case("matched") programs the NMK but returns before
    # the SECC finishes WaitForLink -> MATCHED, so wait for the matched state
    # before exercising the amp-map exchange (otherwise a REQ can race in during
    # WaitForLink, where the SECC does not yet answer it).
    await ev.wait_for_slac_state("MATCHED", timeout_s=5.0)
    # Initiate the amplitude-map process (SUT ignores CM_AMP_MAP -- see the module
    # docstring), then send a valid SDP request and require a valid SDP response.
    ev.link.send(_amp_map_req_frame(ev, amlen=0x0002, amdata=b"\xff"))
    sdp = await ev.sdp_discover()
    assert sdp is not None and getattr(sdp, "addr", None) and getattr(sdp, "port", None), \
        f"SUT did not answer the SDP request with a valid endpoint: {sdp!r}"
