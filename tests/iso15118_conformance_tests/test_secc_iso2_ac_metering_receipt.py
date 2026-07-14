# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-4 SECC conformance tests, section 10.2.2.13.1 -- MeteringReceipt (AC).

Test System is the pytest process driving a scripted EV over the V2G TCP/EXI
wire; the SUT is a full EVerest AC charger, run against BOTH SECC HLC stacks
(Evse15118D20 and EvseV2G). See doc/tc_catalog_iso4_wave7.md for the per-TC
objectives (Tables 346-352).

Every MeteringReceipt TC requires Plug-and-Charge (a signed AuthorizationReq
over a contract leaf) AND the SUT requesting a signed receipt via
ReceiptRequired. EvseManager's ev_receipt_required config drives that: with a
PnC/Contract session it sets ReceiptRequired=true in the AC ChargingStatusRes,
which puts a MeteringReceiptReq in sequence. These tests therefore boot the SUT
with config-test-conformance-ac-pnc.yaml and ev_receipt_required=true, run a
full PnC AC session to the ChargingStatus loop, wait for ReceiptRequired, then
drive the (positive or negative) MeteringReceiptReq. No NOT-RUN skips: if the
SUT does not request a receipt the TC fails honestly.
"""

import pytest

from everest.testing.core_utils.common import Requirement

from copy import deepcopy

from everest.testing.core_utils._configuration.everest_configuration_strategies.everest_configuration_strategy import \
    EverestConfigAdjustmentStrategy

from harness.v2g import ConnectionClosed


class _ReceiptRequiredStrategy(EverestConfigAdjustmentStrategy):
    """Set EvseManager's ev_receipt_required=true so the SUT requests a signed MeteringReceipt
    (ReceiptRequired in the charge loop). Only effective for PnC/Contract sessions."""

    def adjust_everest_configuration(self, everest_config: dict) -> dict:
        cfg = deepcopy(everest_config)
        cfg["active_modules"]["connector_1"]["config_module"]["ev_receipt_required"] = True
        return cfg


pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.xdist_group(name="iso15118_5_slac_conformance"),
    pytest.mark.everest_core_config("config-test-conformance-ac-pnc.yaml"),
    pytest.mark.everest_config_adaptions(_ReceiptRequiredStrategy()),
    pytest.mark.probe_module(connections={
        "ev_bsp": [Requirement("ev_bsp", "main")],
        "slac": [Requirement("slac", "main")],
        "evse_manager": [Requirement("connector_1", "evse")],
    }),
]


def _require_v2g(ev):
    if not ev.has_v2g():
        pytest.fail("exi_codec_bridge unavailable (build the exi_codec_bridge target): "
                    "the MeteringReceipt TCs need it to encode/sign the request.")


async def _drive_to_receipt(ev, pki, loops=5):
    """Run a full Plug-and-Charge AC session to the ChargingStatus loop and wait until the SUT
    sets ReceiptRequired=true (so a MeteringReceiptReq is in sequence). Fails honestly if the SUT
    never requests a receipt (rather than skipping)."""
    await ev.good_case(up_to="power_delivery_start", ac=True, tls=True,
                       tls_root=pki.v2g_root_pem, pnc=True, pki=pki)
    _res, _latency, n_loops, receipt_seen = await ev.charging_status_loop(loops=loops)
    assert receipt_seen, (
        f"SUT did not set ReceiptRequired in any of {n_loops} ChargingStatusRes -- a signed "
        "MeteringReceipt is never in sequence. Requires PnC (Contract) + EvseManager "
        "ev_receipt_required=true; Evse15118D20 threads it into the session config and sets "
        "ReceiptRequired, EvseV2G honours it when the Contract payment option is selected.")


# ---------------------------------------------------------------------------
# AC 001 -- GoodCase: valid signed MeteringReceiptReq -> OK
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_metering_receipt_001(conformance_ev, pki, iso_stack):
    """TC_SECC_AC_VTB_MeteringReceipt_001.

    GoodCase; MeteringReceiptReq carrying a valid signature, the current SessionID, a valid
    SAScheduleTupleID and MeterInfo -> MeteringReceiptRes OK.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await _drive_to_receipt(ev, pki)
    decoded, _ = await ev.metering_receipt(
        sign_key=pki.leaf_key_path, sign_password=pki.leaf_key_password)
    assert decoded.get("name") == "MeteringReceiptRes", \
        f"expected MeteringReceiptRes, got {decoded.get('name')}: {decoded}"
    assert decoded["msg"]["ResponseCode"] == "OK", \
        f"expected MeteringReceiptRes OK, got {decoded['msg']['ResponseCode']}: {decoded}"


# ---------------------------------------------------------------------------
# AC 002 -- wrong message (ServiceDiscoveryReq) instead of MeteringReceiptReq
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_metering_receipt_002(conformance_ev, pki, iso_stack):
    """TC_SECC_AC_VTB_MeteringReceipt_002.

    A valid ServiceDiscoveryReq instead of the expected MeteringReceiptReq -> the SUT answers the
    received-type response with FAILED_SequenceError and closes the TCP connection [V2G2-539].
    """
    ev = conformance_ev
    _require_v2g(ev)
    await _drive_to_receipt(ev, pki)
    try:
        decoded, _ = await ev.service_discovery()
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError) as exc:
        assert False, f"SUT dropped the connection without a FAILED_SequenceError response: {exc!r}"
    assert decoded["msg"]["ResponseCode"] == "FAILED_SequenceError", \
        f"expected FAILED_SequenceError for an out-of-sequence request, got {decoded['msg']['ResponseCode']}: {decoded}"
    await ev.v2g_wait_closed(timeout_s=5.0)


# ---------------------------------------------------------------------------
# AC 003 -- valid signature, invalid SessionID -> FAILED_UnknownSession
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_metering_receipt_003(conformance_ev, pki, iso_stack):
    """TC_SECC_AC_VTB_MeteringReceipt_003.

    MeteringReceiptReq with a valid signature but an invalid SessionID -> MeteringReceiptRes
    FAILED_UnknownSession + TCP close [V2G2-388].
    """
    ev = conformance_ev
    _require_v2g(ev)
    await _drive_to_receipt(ev, pki)
    try:
        decoded, _ = await ev.metering_receipt(
            sign_key=pki.leaf_key_path, sign_password=pki.leaf_key_password,
            session_id=bytes.fromhex("DEADBEEFDEADBEEF"))
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError) as exc:
        assert False, f"SUT dropped the connection without a FAILED_UnknownSession response: {exc!r}"
    assert decoded["msg"]["ResponseCode"] == "FAILED_UnknownSession", \
        f"expected FAILED_UnknownSession, got {decoded['msg']['ResponseCode']}: {decoded}"
    await ev.v2g_wait_closed(timeout_s=5.0)


# ---------------------------------------------------------------------------
# AC 004 -- valid-looking signature over a tampered MeterReading
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_metering_receipt_004(conformance_ev, pki, iso_stack):
    """TC_SECC_AC_VTB_MeteringReceipt_004.

    MeteringReceiptReq whose signed content no longer matches the transmitted MeterReading (the
    receipt body was altered after the signature was calculated) -> MeteringReceiptRes
    FAILED_MeteringSignatureNotValid + TCP close.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await _drive_to_receipt(ev, pki)
    try:
        decoded, _ = await ev.metering_receipt(
            sign_key=pki.leaf_key_path, sign_password=pki.leaf_key_password,
            meter_reading=4242, corrupt_sig=True)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError) as exc:
        assert False, f"SUT dropped the connection without a FAILED_MeteringSignatureNotValid response: {exc!r}"
    assert decoded["msg"]["ResponseCode"] == "FAILED_MeteringSignatureNotValid", \
        f"expected FAILED_MeteringSignatureNotValid, got {decoded['msg']['ResponseCode']}: {decoded}"
    await ev.v2g_wait_closed(timeout_s=5.0)


# ---------------------------------------------------------------------------
# AC 005 -- EV never sends the receipt -> V2G sequence timeout closes the TCP
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_metering_receipt_005(conformance_ev, pki, iso_stack):
    """TC_SECC_AC_VTB_MeteringReceipt_005.

    After a ChargingStatusRes(OK) that requested a receipt, the EV sends nothing further; once
    V2G_SECC_Sequence_Timeout expires the SUT closes the TCP connection.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await _drive_to_receipt(ev, pki)
    # Send nothing more; the SUT must terminate the session on the sequence timeout (~60 s).
    await ev.v2g_wait_closed(timeout_s=75.0)


# ---------------------------------------------------------------------------
# AC 006 -- signature with the wrong private key -> FAILED_MeteringSignatureNotValid
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_metering_receipt_006(conformance_ev, pki, iso_stack):
    """TC_SECC_AC_VTB_MeteringReceipt_006.

    MeteringReceiptReq signed with a private key that does not belong to the contract leaf ->
    MeteringReceiptRes FAILED_MeteringSignatureNotValid + TCP close.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await _drive_to_receipt(ev, pki)
    try:
        decoded, _ = await ev.metering_receipt(
            sign_key=pki.wrong_leaf_key_path)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError) as exc:
        assert False, f"SUT dropped the connection without a FAILED_MeteringSignatureNotValid response: {exc!r}"
    assert decoded["msg"]["ResponseCode"] == "FAILED_MeteringSignatureNotValid", \
        f"expected FAILED_MeteringSignatureNotValid, got {decoded['msg']['ResponseCode']}: {decoded}"
    await ev.v2g_wait_closed(timeout_s=5.0)


# ---------------------------------------------------------------------------
# AC 007 -- signed body changed after the signature was calculated
# ---------------------------------------------------------------------------
async def test_tc_secc_ac_vtb_metering_receipt_007(conformance_ev, pki, iso_stack):
    """TC_SECC_AC_VTB_MeteringReceipt_007.

    MeteringReceiptReq whose body was changed after the signature calculation (the SignedInfo
    Reference digest no longer matches the transmitted element) -> MeteringReceiptRes
    FAILED_MeteringSignatureNotValid + TCP close.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await _drive_to_receipt(ev, pki)
    try:
        decoded, _ = await ev.metering_receipt(
            sign_key=pki.leaf_key_path, sign_password=pki.leaf_key_password,
            corrupt_sig=True)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError) as exc:
        assert False, f"SUT dropped the connection without a FAILED_MeteringSignatureNotValid response: {exc!r}"
    assert decoded["msg"]["ResponseCode"] == "FAILED_MeteringSignatureNotValid", \
        f"expected FAILED_MeteringSignatureNotValid, got {decoded['msg']['ResponseCode']}: {decoded}"
    await ev.v2g_wait_closed(timeout_s=5.0)
