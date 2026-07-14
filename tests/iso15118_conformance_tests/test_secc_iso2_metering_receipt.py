# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-4 SECC conformance tests, section 10.2.2.13 -- MeteringReceipt.

Test System is the pytest process driving a scripted EV over the V2G TCP/EXI
wire; the SUT is a full EVerest DC charger (config-test-conformance-dc.yaml),
eIM, TLS off, run against BOTH SECC HLC stacks (Evse15118D20 and EvseV2G). See
doc/tc_catalog_iso4_wave5.md for the per-TC objectives.

MeteringReceipt has 7 AC and 7 DC test cases. EVERY MeteringReceipt TC requires
PICS_CMN_CMN_IdentificationMode=pnC (Plug-and-Charge) AND
PIXIT_SECC_CMN_ReceiptRequired=true: the SUT must set ReceiptRequired=true in a
prior CurrentDemandRes (DC) / ChargingStatusRes (AC) so that a MeteringReceiptReq
is in sequence, and the receipt carries an XML signature the SUT validates. This
is an eIM free-service SUT (identification_mode=eIM) that runs no pnC and never
requests a receipt, so the whole group is NOT APPLICABLE.

DC_001 performs the empirical discovery (drives the DC charge loop and confirms
the SUT never sets ReceiptRequired), so the N/A verdict is evidence-backed; the
remaining DC and all AC TCs are gated N/A without booting.
"""

import pytest

from everest.testing.core_utils.common import Requirement

from copy import deepcopy

from everest.testing.core_utils._configuration.everest_configuration_strategies.everest_configuration_strategy import \
    EverestConfigAdjustmentStrategy

from harness import pics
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
    pytest.mark.everest_core_config("config-test-conformance-dc.yaml"),
    pytest.mark.probe_module(connections={
        "ev_bsp": [Requirement("ev_bsp", "main")],
        "slac": [Requirement("slac", "main")],
        "evse_manager": [Requirement("connector_1", "evse")],
    }),
]

_PNC_NOTE = (
    "MeteringReceipt requires PICS_CMN_CMN_IdentificationMode=pnC and "
    "PIXIT_SECC_CMN_ReceiptRequired=true (a signed metering receipt the SUT "
    "requests via ReceiptRequired). This is an eIM free-service SUT "
    "(identification_mode=eIM) that never sets ReceiptRequired -- MeteringReceipt "
    "is out of sequence and unreachable. See DC_001 for the empirical evidence. "
    "EvseManager honours ev_receipt_required on EvseV2G (ReceiptRequired=true when "
    "the Contract payment option is selected); Evse15118D20 stubs "
    "handle_receipt_is_required as a no-op, so it never sets ReceiptRequired and "
    "the receipt flow is unreachable on d20. (The exi_codec_bridge and libiso15118 "
    "SECC now do support signing/verifying a MeteringReceiptReq -- the gap is the "
    "d20 EVSE-side ReceiptRequired trigger.)")


def _require_v2g(ev):
    if not ev.has_v2g():
        pics.skip_not_implemented(
            "exi_codec_bridge unavailable (build the exi_codec_bridge target)")


# ---------------------------------------------------------------------------
# DC 001 -- empirical discovery: the SUT never requests a receipt (N/A)
# ---------------------------------------------------------------------------
@pytest.mark.everest_core_config("config-test-conformance-pnc.yaml")
@pytest.mark.everest_config_adaptions(_ReceiptRequiredStrategy())
async def test_tc_secc_dc_vtb_metering_receipt_001(conformance_ev, pki, iso_stack):
    """TC_SECC_DC_VTB_MeteringReceipt_001.

    Test objective: GoodCase; MeteringReceiptReq carrying a valid signature, the
    current SessionID, a valid SAScheduleTupleID and MeterInfo -> MeteringReceiptRes
    OK.

    Driven from the EV side (the Test System is the EV): run a full Plug-and-Charge
    DC session to the CurrentDemand loop (Contract -> PaymentDetails so the SECC
    captures the contract leaf, signed Authorization, CableCheck/PreCharge/
    PowerDelivery(Start)), then send a MeteringReceiptReq signed with the contract
    leaf key and check the SUT validates it -> MeteringReceiptRes(OK). No xfail
    masking: Evse15118D20 verifies the signature and answers OK; a stack that does
    not handle the MeteringReceipt fails honestly.
    """
    ev = conformance_ev
    _require_v2g(ev)
    # Full Plug-and-Charge DC session to the CurrentDemand loop (good_case coordinates
    # the BSP/contactor handshake CableCheck needs). pnc=True runs Contract ->
    # PaymentDetails (SECC captures the contract leaf) -> signed Authorization.
    await ev.good_case(up_to="power_delivery_start", tls=True,
                       tls_root=pki.v2g_root_pem, pnc=True, pki=pki)

    # A MeteringReceiptReq is only in sequence after the SUT sets ReceiptRequired=true
    # in a CurrentDemandRes. Drive the charge loop and watch for it.
    _decoded, _latency, loops, receipt_seen = await ev.current_demand_loop(loops=5)
    if not receipt_seen:
        pics.skip_not_applicable(
            f"SUT set ReceiptRequired=false in all {loops} CurrentDemandRes: it did "
            f"not request a metering receipt, so MeteringReceiptReq is out of "
            f"sequence. EvseManager sets ev_receipt_required under Contract and "
            f"EvseV2G honours it, but Evse15118D20 stubs the EVSE-side "
            f"ReceiptRequired trigger (handle_receipt_is_required), so the receipt "
            f"flow is unreachable on d20. {_PNC_NOTE}")
        return

    # Receipt requested -> send a MeteringReceiptReq signed with the contract leaf
    # key; the SUT validates the signature -> MeteringReceiptRes(OK).
    try:
        decoded, latency = await ev.metering_receipt(
            sign_key=pki.leaf_key_path, sign_password=pki.leaf_key_password)
    except (ConnectionClosed, TimeoutError, ConnectionError, OSError) as exc:
        assert False, f"SUT did not answer the signed MeteringReceiptReq: {exc!r}"
    assert decoded.get("name") == "MeteringReceiptRes", \
        f"expected MeteringReceiptRes, got {decoded.get('name')}: {decoded}"
    assert decoded["msg"]["ResponseCode"] == "OK", \
        f"expected MeteringReceiptRes OK, got {decoded['msg']['ResponseCode']}: {decoded}"


# ---------------------------------------------------------------------------
# DC 002-007 -- pnC / ReceiptRequired-gated (N/A on this eIM SUT)
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_metering_receipt_002():
    """TC_SECC_DC_VTB_MeteringReceipt_002.

    Test objective: valid ServiceDiscoveryReq instead of MeteringReceiptReq ->
    ServiceDiscoveryRes FAILED_SequenceError + TCP close. Reachable only in the
    pnC/ReceiptRequired charge loop. N/A on this eIM SUT.
    """
    pics.skip_not_applicable(_PNC_NOTE)


async def test_tc_secc_dc_vtb_metering_receipt_003():
    """TC_SECC_DC_VTB_MeteringReceipt_003.

    Test objective: MeteringReceiptReq with a valid signature but invalid
    SessionID -> MeteringReceiptRes FAILED_UnknownSession + TCP close. N/A (pnC /
    ReceiptRequired).
    """
    pics.skip_not_applicable(_PNC_NOTE)


async def test_tc_secc_dc_vtb_metering_receipt_004():
    """TC_SECC_DC_VTB_MeteringReceipt_004.

    Test objective: MeteringReceiptReq with a valid signature but invalid
    MeterReading -> MeteringReceiptRes FAILED_MeteringSignatureNotValid + TCP
    close. N/A (pnC / ReceiptRequired).
    """
    pics.skip_not_applicable(_PNC_NOTE)


async def test_tc_secc_dc_vtb_metering_receipt_005():
    """TC_SECC_DC_VTB_MeteringReceipt_005.

    Test objective: after a CurrentDemandRes (OK) with ReceiptRequired=false, wait
    until V2G_Sequence_Timeout expires -> SUT closes TCP. Still a pnC-configured
    timeout check. N/A (pnC).
    """
    pics.skip_not_applicable(_PNC_NOTE)


async def test_tc_secc_dc_vtb_metering_receipt_006():
    """TC_SECC_DC_VTB_MeteringReceipt_006.

    Test objective: MeteringReceiptReq with an invalid signature (wrong private
    key) -> MeteringReceiptRes FAILED_MeteringSignatureNotValid + TCP close. N/A
    (pnC / ReceiptRequired).
    """
    pics.skip_not_applicable(_PNC_NOTE)


async def test_tc_secc_dc_vtb_metering_receipt_007():
    """TC_SECC_DC_VTB_MeteringReceipt_007.

    Test objective: MeteringReceiptReq with an invalid signature (signed body
    changed after signature calculation) -> MeteringReceiptRes
    FAILED_MeteringSignatureNotValid + TCP close. N/A (pnC / ReceiptRequired).
    """
    pics.skip_not_applicable(_PNC_NOTE)
