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

from harness import pics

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
    "is out of sequence and unreachable. See DC_001 for the empirical evidence.")


def _require_v2g(ev):
    if not ev.has_v2g():
        pics.skip_not_implemented(
            "exi_codec_bridge unavailable (build the exi_codec_bridge target)")


# ---------------------------------------------------------------------------
# DC 001 -- empirical discovery: the SUT never requests a receipt (N/A)
# ---------------------------------------------------------------------------
async def test_tc_secc_dc_vtb_metering_receipt_001(conformance_ev):
    """TC_SECC_DC_VTB_MeteringReceipt_001.

    Test objective: GoodCase; MeteringReceiptReq carrying a valid signature, the
    current SessionID, a valid SAScheduleTupleID and MeterInfo -> MeteringReceiptRes
    OK. Only reachable when the SUT set ReceiptRequired=true in a prior
    CurrentDemandRes. This test drives the DC charge loop and checks whether this
    eIM free-service SUT ever requests a receipt; it does not, so the case is
    gated N/A with that evidence.
    """
    ev = conformance_ev
    _require_v2g(ev)
    await ev.good_case(up_to="power_delivery_start")

    # Drive several CurrentDemand exchanges and watch for ReceiptRequired.
    _decoded, _latency, loops, receipt_seen = await ev.current_demand_loop(loops=5)
    if not receipt_seen:
        pics.skip_not_applicable(
            f"empirically confirmed: the SUT set ReceiptRequired=false in all "
            f"{loops} CurrentDemandRes of the charge loop -- it never requests a "
            f"metering receipt (eIM free service, no pnC). {_PNC_NOTE}")
        return
    # If the SUT unexpectedly requested a receipt, send an (unsigned, eIM)
    # MeteringReceiptReq and check the response is accepted or a signature error.
    decoded, latency = await ev.metering_receipt()
    assert decoded.get("name") == "MeteringReceiptRes", \
        f"expected MeteringReceiptRes, got {decoded.get('name')}: {decoded}"
    assert decoded["msg"]["ResponseCode"] in (
        "OK", "FAILED_MeteringSignatureNotValid"), \
        f"unexpected MeteringReceiptRes ResponseCode ({latency:.1f}s): {decoded}"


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


# ---------------------------------------------------------------------------
# AC 001-007 -- AC-config + pnC/ReceiptRequired (N/A)
# ---------------------------------------------------------------------------
_AC_NOTE = ("AC MeteringReceipt: needs config-test-conformance-ac.yaml AND "
            "pnC/ReceiptRequired (AC-config-wave-later + pnC N/A)")


@pytest.mark.parametrize("n", [f"{i:03d}" for i in range(1, 8)])
async def test_tc_secc_ac_vtb_metering_receipt(n):
    """TC_SECC_AC_VTB_MeteringReceipt_0NN.

    Test objective: AC MeteringReceipt (signed receipt in the AC charge loop,
    happy + sequence/unknown-session/signature negatives). Requires the AC SUT
    config and pnC/ReceiptRequired; AC-config-wave-later + N/A on this eIM SUT.
    """
    pics.skip_not_applicable(f"{_AC_NOTE} [_{n}]")
