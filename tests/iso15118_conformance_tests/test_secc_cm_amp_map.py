# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-5 SECC conformance tests, section 8.3.6 -- CmAmpMap (Tables 127-134,
Annex C.1.6 test cases, Annex E.1.7 behavior functions, Annex F.1.8 templates).

Test System is the pytest process; the SUT is a full EVerest DC charger.
See conftest.py for the environment / probe / PLC-link fixtures.

Applicability (Annex B control part, per SLAC variant -- see harness/pics.py):

  * Every §8.3.6 execute() guard in the Annex B control part requires
    PIXIT_CMN_CMN_CmAmpMap. EvseSlac declares it false (no CM_AMP_MAP
    handler), so ALL EIGHT TCs are NOT APPLICABLE on that variant and skip at
    runtime via pics.skip_unless_pics(). EvseSlacNeo declares it true
    (responder + SECC-initiated exchange, conftest `initiate_amp_map: true`)
    and runs all eight with the real ATS assertions.

  * PICS_CMN_CMN_InitiateCmAmpMap splits the group: the TC tables select
    001/005/006/007/008 under PICS := true and 002/003/004 under
    PICS := false; a single ATS campaign would execute only one half. The -5
    text is additionally INTERNALLY INCONSISTENT for 007/008: Tables 133/134
    declare "PICS selection: PICS_CMN_CMN_InitiateCmAmpMap := true", but the
    Annex B control part executes both under `not
    PICS_CMN_CMN_InitiateCmAmpMap and PIXIT_CMN_CMN_CmAmpMap`. This SUT
    (EvseSlacNeo) both initiates the exchange and responds to one, so all
    eight TCs are exercised here and the ambiguity is documented (mirroring
    harness/pics.py) rather than deselecting either half.

Because the Neo SUT initiates its own CM_AMP_MAP.REQ right after the AVLN is
up, the responder TCs (001/005/006/007/008) complete that SUT-initiated
exchange inside the precondition phase: per [V2G3-A09-119] the data link is
not valid to higher layers until an initiated amplitude-map exchange is
confirmed, so answering it belongs to establishing the PLC-link precondition
(f_SECC_CMN_PR_PLCLinkStatus_001), and an unanswered SUT REQ would otherwise
retransmit into the behavior windows whose ATS catch-all fails on any
unexpected A.9 message.

Acceptance windows are the pure ISO 15118-3 Annex A timer values plus
par_CMN_Transmission_Delay (0.25 s), the only latency allowance the -5 ATS
folds on top of the -3 timers -- no extra SIL margin.

SIL limitations (documented, not asserted -- no physical PLC PSD measurement
on a virtual wire):
  * 001: f_SECC_CMN_checkTXPowerLimitation (reduction of the requested
    carriers' transmission power "checked with additional equipment").
  * 008: usability of the matched bandwidth (number of allocatable carriers)
    after the amplitude map process.
"""

import asyncio

import pytest

from everest.testing.core_utils.common import Requirement

from harness import pics
from harness.pics import Timers
from harness.slac_messages import (
    Defs, build_frame, mmtype, CmAmpMapReq, CmAmpMapCnf,
)
from harness.v2g import SECURITY_NO_TRANSPORT, TRANSPORT_TCP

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

# Acceptance windows: -3 Annex A timer + par_CMN_Transmission_Delay (0.25 s).
TT_MATCH_RESPONSE_WINDOW_S = (
    Timers.TT_MATCH_RESPONSE_MS + Defs.TRANSMISSION_DELAY_MS) / 1000.0
TT_AMP_MAP_EXCHANGE_WINDOW_S = (
    Timers.TT_AMP_MAP_EXCHANGE_MS + Defs.TRANSMISSION_DELAY_MS) / 1000.0

# HomePlug GP CM_AMP_MAP MMTYPEs (base | mode): REQ=0x601C, CNF=0x601D.
CM_AMP_MAP_REQ_MMTYPE = mmtype(Defs.MMTYPE_CM_AMP_MAP, Defs.MMTYPE_MODE_REQ)
CM_AMP_MAP_CNF_MMTYPE = mmtype(Defs.MMTYPE_CM_AMP_MAP, Defs.MMTYPE_MODE_CNF)

# CM_AMP_MAP.CNF result codes (ISO 15118-3 Table A.9).
CNF_RESULT_SUCCESS = 0x00
CNF_RESULT_FAILURE = 0x01
CNF_RESULT_INVALID = 0xFF  # reserved value: the CmAmpMap_004 invalid stimulus

# The Annex F "valid CM_AMP_MAP.REQ" template m_CMN_CMN_CmAmpMapReq_001:
# amlen = '0395'H = 917 amplitude-map entries (4-bit values), i.e.
# ceil(917/2) = 459 AMDATA octets. The SIZE is the fixed Table A.9 map ("Fixed
# value to indicate the number of carriers used"); the per-entry amplitude
# VALUES are the Test System's choice (the Annex F template ships a mixed
# C0/BC/AA/8F/A1/00 pattern), so any full-size map is a valid stimulus.
# AMDATA resolution (ISO 15118-3 A.9.6.1): each 4-bit value is the requested
# transmission-power reduction relative to the -50 dBm/Hz reference in
# -2 dB steps -- 0x0 = no reduction (full transmission power), 0xF = -30 dB =
# maximum power reduction. We request no reduction on any carrier.
TEMPLATE_AMLEN = 0x0395
TEMPLATE_AMDATA = b"\x00" * 459


def _amp_map_req_frame(ev, amlen, amdata):
    """Build a CM_AMP_MAP.REQ ethernet frame (typed CmAmpMapReq: AMLEN[2,
    little-endian] + AMDATA packed 4-bit amplitude values) addressed to the
    learned SUT MAC, with the -5 MME common header (mmv '01'H + fragmentation
    part, Annex F md_CMN_CMN_SlacMmeCmnHeader_001)."""
    dst = ev.link.evse_mac
    assert dst is not None, "EVSE MAC unknown (no SUT frame observed yet)"
    req = CmAmpMapReq(amlen=amlen, amdata=amdata)
    return build_frame(dst, ev.mac, req.MMTYPE, req.pack())


def _template_req_frame(ev):
    """The Annex F m_CMN_CMN_CmAmpMapReq_001 'valid CM_AMP_MAP.REQ'."""
    return _amp_map_req_frame(ev, TEMPLATE_AMLEN, TEMPLATE_AMDATA)


def _amp_map_cnf_frame(ev, result):
    """Build a CM_AMP_MAP.CNF (md_CMN_CMN_CmAmpMapCnf_001(result))."""
    dst = ev.link.evse_mac
    assert dst is not None, "EVSE MAC unknown (no SUT frame observed yet)"
    cnf = CmAmpMapCnf(result=result)
    return build_frame(dst, ev.mac, cnf.MMTYPE, cnf.pack())


def _cnf_result(frame):
    """Decode the CM_AMP_MAP.CNF 'result' octet (Table A.9 ResType)."""
    return frame.decode().result


def _decode_req(frame, validate=False):
    """Decode a received CM_AMP_MAP.REQ -> (amlen, amdata).

    ``validate`` additionally checks the decoded record is a well-formed
    Table A.9 amplitude map: amlen > 0 and exactly ceil(amlen/2) AMDATA
    octets on the wire. Trailing zero bytes inside an ethernet/MME
    minimum-length (60 byte) frame are link padding, not AMDATA, and are
    tolerated as such.
    """
    req = frame.decode()
    amlen, amdata = req.amlen, req.amdata
    if validate:
        assert amlen > 0, (
            "SUT CM_AMP_MAP.REQ declares AMLEN=0: an amplitude map with no "
            "entries deviates from Table A.9 ([V2G3-A09-113] invalid content)")
        expected_octets = (amlen + 1) // 2
        assert len(amdata) >= expected_octets, (
            f"SUT CM_AMP_MAP.REQ declares AMLEN={amlen} "
            f"({expected_octets} AMDATA octets) but carries only "
            f"{len(amdata)}")
        trailing = amdata[expected_octets:]
        assert len(frame.raw) <= Defs.MME_MIN_LENGTH or not trailing, (
            f"SUT CM_AMP_MAP.REQ carries {len(trailing)} octets beyond the "
            f"declared AMLEN={amlen} amplitude map")
        assert not any(trailing), (
            "non-zero bytes after the declared AMDATA are not ethernet "
            "padding: the REQ content deviates from Table A.9")
        amdata = amdata[:expected_octets]
    return amlen, amdata


async def _expect_cnf(ev, window_s):
    """Await a CM_AMP_MAP.CNF in a strict (ATS catch-all) window and return
    its result octet. Raises TimeoutError on window expiry and
    UnexpectedSlacMessage on any other A.9-set frame."""
    frame, _ = await asyncio.to_thread(
        ev.link.expect, CM_AMP_MAP_CNF_MMTYPE, window_s, strict=True)
    return _cnf_result(frame)


def _check_cnf_success(result, context=""):
    """The f_..._001/006/007 CNF alt: '00'H pass, '01'H the dedicated failure
    branch, anything else the 'invalid content' catch-all."""
    suffix = f" ({context})" if context else ""
    assert result != CNF_RESULT_FAILURE, (
        f"The SUT could not perform the Amplitude map exchange: "
        f"CM_AMP_MAP.CNF result = '01'H{suffix}")
    assert result == CNF_RESULT_SUCCESS, (
        f"Invalid CM_AMP_MAP.CNF content: result {result:#04x} != '00'H"
        f"{suffix}")


async def _settle_sut_initiated_exchange(ev):
    """Complete the SUT-initiated amplitude-map exchange (precondition phase).

    EvseSlacNeo (PICS_CMN_CMN_InitiateCmAmpMap := true, conftest
    `initiate_amp_map: true`) sends its own CM_AMP_MAP.REQ as soon as the AVLN
    is up ([V2G3-A09-106]). Per [V2G3-A09-119] the link is only valid to
    higher layers once that exchange is confirmed, so the PLC-link
    precondition answers each REQ with CM_AMP_MAP.CNF result '00'H until a
    full TT_match_response(+delay) window passes without a further REQ (the
    SUT accepted a CNF and stopped retransmitting). No-op within one window
    if the SUT does not initiate."""
    window = TT_AMP_MAP_EXCHANGE_WINDOW_S
    while True:
        try:
            await asyncio.to_thread(
                ev.link.expect, CM_AMP_MAP_REQ_MMTYPE, window)
        except TimeoutError:
            return
        ev.link.send(_amp_map_cnf_frame(ev, CNF_RESULT_SUCCESS))
        window = TT_MATCH_RESPONSE_WINDOW_S


async def _plc_link_precondition(ev, settle_sut_exchange=True):
    """f_SECC_CMN_PR_PLCLinkStatus_001 analog: GoodCase up to an established
    AVLN. Failures map to INCONCLUSIVE (the ATS invokes preconditions with the
    `inconc` verdict).

    good_case("matched") programs the NMK but returns before the SECC finishes
    WaitForLink -> MATCHED, so wait for the matched state before exercising
    the amp-map exchange. ``settle_sut_exchange`` completes the SUT-initiated
    exchange (see _settle_sut_initiated_exchange); the TCs that OBSERVE the
    SUT-initiated REQ (002/003/004) pass False."""
    with ev.precondition("f_SECC_CMN_PR_PLCLinkStatus_001 (GoodCase to "
                         "MATCHED)"):
        await ev.good_case(up_to="matched", run_id=RUN_ID)
        await ev.wait_for_slac_state("MATCHED", timeout_s=5.0)
        if settle_sut_exchange:
            await _settle_sut_initiated_exchange(ev)


async def _good_amp_map_exchange(ev):
    """f_SECC_CMN_TB_VTB_CmAmpMap_001 behavior: send the Annex F template REQ
    and await a CM_AMP_MAP.CNF result '00'H within TT_match_response(+delay)
    in a strict window. On window expiry, retransmit the REQ -- the timer
    restarts with each retry, at most C_EV_match_retry retransmissions; if
    the retries are exhausted without a valid response, the matching process
    is considered FAILED ([V2G3-A09-112])."""
    for _attempt in range(1 + Defs.C_EV_MATCH_RETRY):
        ev.link.send(_template_req_frame(ev))
        try:
            result = await _expect_cnf(ev, TT_MATCH_RESPONSE_WINDOW_S)
        except TimeoutError:
            continue  # retransmit, timer restarted ([V2G3-A09-112])
        _check_cnf_success(result)
        return result
    raise AssertionError(
        f"The SUT did not respond to the CM_AMP_MAP.REQ within "
        f"TT_match_response after {Defs.C_EV_MATCH_RETRY} retransmissions: "
        f"the matching process shall be considered as FAILED "
        f"([V2G3-A09-112])")


@pics.requires_pics("cm_amp_map", True, "PIXIT_CMN_CMN_CmAmpMap")
async def test_tc_secc_cmn_vtb_cm_amp_map_001(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmAmpMap_001.

    Test objective: Test System executes GoodCase procedure, establishes a new
    AVLN and sends CM_AMP_MAP.REQ message with a new amplitude map and all
    additional valid parameters. Test System then checks that a CM_AMP_MAP.CNF
    message with 'result' equals to '00'H is sent by the SUT. Furthermore the
    reduction of the transmission power of the requested carriers will be checked
    with additional equipment.

    The RF part (f_SECC_CMN_checkTXPowerLimitation -- reduction of the
    requested carriers' TX power "checked with additional equipment") needs a
    physical PLC PSD measurement a SIL rig cannot provide; it is documented,
    not asserted (see the module docstring).
    """
    pics.skip_unless_pics(slac_impl, "cm_amp_map", True,
                          annex_b="PIXIT_CMN_CMN_CmAmpMap")
    ev = conformance_ev
    await _plc_link_precondition(ev)
    result = await _good_amp_map_exchange(ev)
    ev.record_value("CM_AMP_MAP.CNF result", result, "",
                    expected=CNF_RESULT_SUCCESS)


@pics.requires_pics("cm_amp_map", True, "PIXIT_CMN_CMN_CmAmpMap")
async def test_tc_secc_cmn_vtb_cm_amp_map_002(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmAmpMap_002.

    Test objective: Test System executes GoodCase procedure and establishes a
    new AVLN. Test System then checks that CM_AMP_MAP.REQ message with a new
    amplitude map and all additional valid parameters is sent by the SUT until
    'par_TT_amp_map_exchange' has expired.
    """
    pics.skip_unless_pics(slac_impl, "cm_amp_map", True,
                          annex_b="PIXIT_CMN_CMN_CmAmpMap")
    ev = conformance_ev
    await _plc_link_precondition(ev, settle_sut_exchange=False)
    # f_SECC_CMN_TB_VTB_CmAmpMap_002 starts tc_TT_amp_map_exchange on entry,
    # i.e. immediately after the PLCLinkStatus precondition returns. This rig
    # can only anchor at the MQTT MATCHED observation, which LAGS the -3
    # anchor ([V2G3-A09-111]: detection of other stations in the AVLN after
    # the SLAC_MATCH exchange) by the probe latency -- the window position is
    # imprecise, its VALUE is the ATS one (TT_amp_map_exchange + 0.25 s
    # transmission delay). A REQ the SUT sent before the anchor is buffered
    # by the raw socket and still observed. Strict window: f_..._002 carries
    # the any-message catch-all.
    frame, _ = await asyncio.to_thread(
        ev.link.expect, CM_AMP_MAP_REQ_MMTYPE, TT_AMP_MAP_EXCHANGE_WINDOW_S,
        strict=True)
    # Answer like the ATS (md_CMN_CMN_CmAmpMapCnf_001('00'H)), then decode
    # amlen/listAmdata as f_..._002 does. The ATS receive template is the
    # wildcard md_CMN_CMN_CmAmpMapReq_002(?,?); the decode itself requires a
    # well-formed Table A.9 record (amlen present, AMDATA matching it), and
    # an SUT amplitude map with zero entries would be invalid content per
    # [V2G3-A09-113].
    ev.link.send(_amp_map_cnf_frame(ev, CNF_RESULT_SUCCESS))
    amlen, _amdata = _decode_req(frame, validate=True)
    ev.record_value("SUT CM_AMP_MAP.REQ amlen", amlen, "entries")


async def _observe_req_repetitions(ev, answer_result=None):
    """Shared f_SECC_CMN_TB_VTB_CmAmpMap_003/004 behavior.

    Awaits the SUT-initiated CM_AMP_MAP.REQ within TT_amp_map_exchange
    (+delay), then exactly C_EV_match_retry (= 2) retransmissions, each within
    TT_match_response(+delay) of the previous (a gap timeout is the ATS
    tc_TT_match_response.timeout FAIL "did not retransmit"), then a final
    TT_match_response(+delay) silence window (any further REQ would exceed
    the retry limit). All windows carry the ATS catch-all.

    ``answer_result`` (CmAmpMap_004): answer EACH received REQ with a
    CM_AMP_MAP.CNF carrying that (invalid) result; the SUT must ignore it
    ([V2G3-A09-114]) and keep retransmitting.

    Window positions are measured at the observer: REQs the SUT sent before
    a window opened sit buffered in the raw socket and are read instantly,
    so the per-gap bound can only be violated by a genuinely LATE (or
    missing) retransmission -- never falsely by observation lag. The
    repetition count and the final silence window are exact either way.
    """
    frame, _ = await asyncio.to_thread(
        ev.link.expect, CM_AMP_MAP_REQ_MMTYPE, TT_AMP_MAP_EXCHANGE_WINDOW_S,
        strict=True)
    _decode_req(frame)
    if answer_result is not None:
        ev.link.send(_amp_map_cnf_frame(ev, answer_result))
    for retry in range(1, Defs.C_EV_MATCH_RETRY + 1):
        try:
            frame, _ = await asyncio.to_thread(
                ev.link.expect, CM_AMP_MAP_REQ_MMTYPE,
                TT_MATCH_RESPONSE_WINDOW_S, strict=True)
        except TimeoutError:
            raise AssertionError(
                f"The SUT did not retransmit the CM_AMP_MAP.REQ message "
                f"(retransmission {retry} of {Defs.C_EV_MATCH_RETRY} missing "
                f"within TT_match_response)") from None
        _decode_req(frame)
        if answer_result is not None:
            ev.link.send(_amp_map_cnf_frame(ev, answer_result))
    # v_count > par_C_EV_match_retry: a further REQ within TT_match_response
    # would exceed the retry limit ([V2G3-A09-112]).
    await asyncio.to_thread(ev.link.expect_silence,
                            TT_MATCH_RESPONSE_WINDOW_S)


@pics.requires_pics("cm_amp_map", True, "PIXIT_CMN_CMN_CmAmpMap")
async def test_tc_secc_cmn_vtb_cm_amp_map_003(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmAmpMap_003.

    Test objective: Test System executes GoodCase procedure and counts the
    number of CM_AMP_MAP.REQ repetitions including a new amplitude map and all
    additional valid parameter without sending a CM_AMP_MAP.CNF message until
    the TT_match_response timer has expired. Test System then checks the
    repetition of CM_AMP_MAP.REQ messages and whether it is limited to 2 retries
    by the SUT.
    """
    pics.skip_unless_pics(slac_impl, "cm_amp_map", True,
                          annex_b="PIXIT_CMN_CMN_CmAmpMap")
    ev = conformance_ev
    await _plc_link_precondition(ev, settle_sut_exchange=False)
    await _observe_req_repetitions(ev)


@pics.requires_pics("cm_amp_map", True, "PIXIT_CMN_CMN_CmAmpMap")
async def test_tc_secc_cmn_vtb_cm_amp_map_004(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmAmpMap_004.

    Test objective: Test System executes GoodCase procedure and counts the
    number of CM_AMP_MAP.REQ repetitions including a new amplitude map and all
    additional valid parameter after sending an invalid 'result' equals to 'FF'H
    in the CM_AMP_MAP.CNF messages. Test System then checks the repetition of
    CM_AMP_MAP.REQ messages and whether it is limited to 2 retries by the SUT.
    """
    pics.skip_unless_pics(slac_impl, "cm_amp_map", True,
                          annex_b="PIXIT_CMN_CMN_CmAmpMap")
    ev = conformance_ev
    await _plc_link_precondition(ev, settle_sut_exchange=False)
    # Each REQ is answered with the invalid CM_AMP_MAP.CNF result 'FF'H; the
    # SUT must ignore it ([V2G3-A09-114]) and retransmit as in 003.
    await _observe_req_repetitions(ev, answer_result=CNF_RESULT_INVALID)


@pics.requires_pics("cm_amp_map", True, "PIXIT_CMN_CMN_CmAmpMap")
async def test_tc_secc_cmn_vtb_cm_amp_map_005(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmAmpMap_005.

    Test objective: Test System executes GoodCase procedure, establishes a new
    AVLN and sends an invalid CM_AMP_MAP.REQ message with 'amLen' equals to '00'H
    and all additional valid parameters. Test System then checks that no
    CM_AMP_MAP.CNF message is sent by the SUT until TT_match_response timer has
    expired. This sequence will be repeated for 2 retries.
    """
    pics.skip_unless_pics(slac_impl, "cm_amp_map", True,
                          annex_b="PIXIT_CMN_CMN_CmAmpMap")
    ev = conformance_ev
    await _plc_link_precondition(ev)
    # The invalid REQ per Annex F md_CMN_CMN_CmAmpMapReq_003('0000'H):
    # amlen = 0 WITH the full-size (459 octet) AMDATA -- "all additional valid
    # parameters". Sent 3 times total (the ATS while loop runs v_counter
    # 1..par_C_EV_match_retry+1), each followed by a TT_match_response(+delay)
    # window in which ANY A.9 frame fails (the f_..._005 alt fails both on a
    # CM_AMP_MAP.CNF and on the any-message catch-all; only the timeout
    # passes -- [V2G3-A09-113]: invalid content shall be ignored).
    for _ in range(1 + Defs.C_EV_MATCH_RETRY):
        ev.link.send(_amp_map_req_frame(ev, amlen=0x0000,
                                        amdata=TEMPLATE_AMDATA))
        await asyncio.to_thread(ev.link.expect_silence,
                                TT_MATCH_RESPONSE_WINDOW_S)


@pics.requires_pics("cm_amp_map", True, "PIXIT_CMN_CMN_CmAmpMap")
async def test_tc_secc_cmn_vtb_cm_amp_map_006(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmAmpMap_006.

    Test objective: Test System executes GoodCase procedure, establishes a new
    AVLN, sends a CM_AMP_MAP.REQ message with a new amplitude map and all
    additional valid parameters and waits for a valid CM_AMP_MAP.CNF message.
    Test System then sends another valid CM_AMP_MAP.REQ message and checks that a
    CM_AMP_MAP.CNF message with 'result' equals to '00'H and all additional valid
    parameters is sent by the SUT again.
    """
    pics.skip_unless_pics(slac_impl, "cm_amp_map", True,
                          annex_b="PIXIT_CMN_CMN_CmAmpMap")
    ev = conformance_ev
    await _plc_link_precondition(ev)
    # Two full exchanges: the SUT must answer the SECOND valid REQ again
    # ([V2G3-A09-116]). NOTE: unlike f_..._001, the f_..._006 loop FAILS
    # directly on a TT_match_response timeout (no retransmission retries).
    for exchange in (1, 2):
        ev.link.send(_template_req_frame(ev))
        try:
            result = await _expect_cnf(ev, TT_MATCH_RESPONSE_WINDOW_S)
        except TimeoutError:
            raise AssertionError(
                f"The SUT did not respond to CM_AMP_MAP.REQ message "
                f"{exchange}/2 within TT_match_response") from None
        _check_cnf_success(result, context=f"exchange {exchange}/2")


@pics.requires_pics("cm_amp_map", True, "PIXIT_CMN_CMN_CmAmpMap")
async def test_tc_secc_cmn_vtb_cm_amp_map_007(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmAmpMap_007.

    Test objective: Test System executes GoodCase procedure, establishes a new
    AVLN and sends a burst of 3 CM_AMP_MAP.REQ messages with a new amplitude map
    and all additional valid parameters. Test System then checks that a
    CM_AMP_MAP.CNF message with 'result' equals to '00'H and all additional valid
    parameters is sent by the SUT for each request message.
    """
    pics.skip_unless_pics(slac_impl, "cm_amp_map", True,
                          annex_b="PIXIT_CMN_CMN_CmAmpMap")
    ev = conformance_ev
    await _plc_link_precondition(ev)
    # Burst of 3 valid template REQs (the f_..._007 for loop), then one CNF
    # result '00'H per request, EACH within its own TT_match_response(+delay)
    # window (the ATS restarts tc_TT_match_response after every received CNF).
    for _ in range(3):
        ev.link.send(_template_req_frame(ev))
    for i in range(3):
        try:
            result = await _expect_cnf(ev, TT_MATCH_RESPONSE_WINDOW_S)
        except TimeoutError:
            raise AssertionError(
                f"The SUT did not respond to the CM_AMP_MAP.REQ burst: "
                f"CNF {i + 1}/3 missing within TT_match_response") from None
        _check_cnf_success(result, context=f"CNF {i + 1}/3")


@pics.requires_pics("cm_amp_map", True, "PIXIT_CMN_CMN_CmAmpMap")
async def test_tc_secc_cmn_vtb_cm_amp_map_008(conformance_ev, slac_impl):
    """TC_SECC_CMN_VTB_CmAmpMap_008.

    Test objective: Test System executes GoodCase procedure, initiates an
    amplitude map process with transmission power limitation check and sends a
    valid SDP request message. Test System then checks that the SUT sends a valid
    SDP response message. Furthermore the usability of the matched bandwidth
    (number of allocatable carriers) will be checked after amplitude map process.

    The allocatable-carrier bandwidth measurement after the amplitude-map
    process needs a physical PLC measurement a SIL rig cannot provide; it is
    documented, not asserted (see the module docstring).
    """
    pics.skip_unless_pics(slac_impl, "cm_amp_map", True,
                          annex_b="PIXIT_CMN_CMN_CmAmpMap")
    ev = conformance_ev
    # Precondition f_SECC_CMN_PR_CmAmpMap_001: an established AVLN plus a
    # COMPLETED, CONFIRMED amplitude-map exchange (the 001 behavior body);
    # any failure here is INCONCLUSIVE, not FAIL.
    with ev.precondition("f_SECC_CMN_PR_CmAmpMap_001 (confirmed amplitude-map "
                         "exchange)"):
        await ev.good_case(up_to="matched", run_id=RUN_ID)
        await ev.wait_for_slac_state("MATCHED", timeout_s=5.0)
        await _settle_sut_initiated_exchange(ev)
        await _good_amp_map_exchange(ev)
    # Behavior f_SECC_CMN_TB_VTB_SDP_001(v_security, fail): with
    # PICS_CMN_CMN_IdentificationMode == eIM and PIXIT_SECC_CMN_TLS == false
    # (this SUT's eIM configuration) the expected SDP security byte is
    # cc_hexTcp = 'No transport security' ('10'H); transport = TCP ('00'H).
    sdp = await ev.sdp_discover(security=SECURITY_NO_TRANSPORT,
                                transport=TRANSPORT_TCP)
    assert sdp is not None, "SUT did not answer the SDP request"
    assert sdp.security == SECURITY_NO_TRANSPORT, (
        f"SDP response security byte {sdp.security:#04x} != "
        f"{SECURITY_NO_TRANSPORT:#04x} (No transport security, the eIM / "
        f"PIXIT_SECC_CMN_TLS=false selection of f_SECC_CMN_TB_VTB_SDP_001)")
    assert sdp.transport == TRANSPORT_TCP, (
        f"SDP response transport byte {sdp.transport:#04x} != "
        f"{TRANSPORT_TCP:#04x} (TCP)")
    assert sdp.addr and sdp.port, (
        f"SDP response endpoint invalid: {sdp!r}")
