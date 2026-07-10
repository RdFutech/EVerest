# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
ISO 15118-5 SECC conformance tests, section 8.3.6 -- CmAmpMap.

Test System is the pytest process; the SUT is a full EVerest DC charger.
See conftest.py for the environment / probe / PLC-link fixtures.

The optional CM_AMP_MAP exchange is NOT supported by this SUT
(PIXIT_CMN_CMN_CmAmpMap := false -- EvseSlac does not implement CM_AMP_MAP), so
all eight TCs are NOT APPLICABLE. Each is runtime-gated (skip_unless as the
first statement, no conformance_ev fixture) so it still appears as a NOT RUN row
in the conformance report with its verbatim objective.
"""

import pytest

from everest.testing.core_utils.common import Requirement

from harness.pics import skip_unless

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


async def test_tc_secc_cmn_vtb_cm_amp_map_001():
    """TC_SECC_CMN_VTB_CmAmpMap_001.

    Test objective: Test System executes GoodCase procedure, establishes a new
    AVLN and sends CM_AMP_MAP.REQ message with a new amplitude map and all
    additional valid parameters. Test System then checks that a CM_AMP_MAP.CNF
    message with 'result' equals to '00'H is sent by the SUT. Furthermore the
    reduction of the transmission power of the requested carriers will be checked
    with additional equipment.

    Beyond the CM_AMP_MAP support gate, this TC also requires RF/carrier
    transmission-power measurement equipment ("checked with additional
    equipment") that a SIL rig does not provide.
    """
    skip_unless("cm_amp_map", True)


async def test_tc_secc_cmn_vtb_cm_amp_map_002():
    """TC_SECC_CMN_VTB_CmAmpMap_002.

    Test objective: Test System executes GoodCase procedure and establishes a
    new AVLN. Test System then checks that CM_AMP_MAP.REQ message with a new
    amplitude map and all additional valid parameters is sent by the SUT until
    'par_TT_amp_map_exchange' has expired.
    """
    skip_unless("cm_amp_map", True)


async def test_tc_secc_cmn_vtb_cm_amp_map_003():
    """TC_SECC_CMN_VTB_CmAmpMap_003.

    Test objective: Test System executes GoodCase procedure and counts the
    number of CM_AMP_MAP.REQ repetitions including a new amplitude map and all
    additional valid parameter without sending a CM_AMP_MAP.CNF message until
    the TT_match_response timer has expired. Test System then checks the
    repetition of CM_AMP_MAP.REQ messages and whether it is limited to 2 retries
    by the SUT.
    """
    skip_unless("cm_amp_map", True)


async def test_tc_secc_cmn_vtb_cm_amp_map_004():
    """TC_SECC_CMN_VTB_CmAmpMap_004.

    Test objective: Test System executes GoodCase procedure and counts the
    number of CM_AMP_MAP.REQ repetitions including a new amplitude map and all
    additional valid parameter after sending an invalid 'result' equals to 'FF'H
    in the CM_AMP_MAP.CNF messages. Test System then checks the repetition of
    CM_AMP_MAP.REQ messages and whether it is limited to 2 retries by the SUT.
    """
    skip_unless("cm_amp_map", True)


async def test_tc_secc_cmn_vtb_cm_amp_map_005():
    """TC_SECC_CMN_VTB_CmAmpMap_005.

    Test objective: Test System executes GoodCase procedure, establishes a new
    AVLN and sends an invalid CM_AMP_MAP.REQ message with 'amLen' equals to '00'H
    and all additional valid parameters. Test System then checks that no
    CM_AMP_MAP.CNF message is sent by the SUT until TT_match_response timer has
    expired. This sequence will be repeated for 2 retries.
    """
    skip_unless("cm_amp_map", True)


async def test_tc_secc_cmn_vtb_cm_amp_map_006():
    """TC_SECC_CMN_VTB_CmAmpMap_006.

    Test objective: Test System executes GoodCase procedure, establishes a new
    AVLN, sends a CM_AMP_MAP.REQ message with a new amplitude map and all
    additional valid parameters and waits for a valid CM_AMP_MAP.CNF message.
    Test System then sends another valid CM_AMP_MAP.REQ message and checks that a
    CM_AMP_MAP.CNF message with 'result' equals to '00'H and all additional valid
    parameters is sent by the SUT again.
    """
    skip_unless("cm_amp_map", True)


async def test_tc_secc_cmn_vtb_cm_amp_map_007():
    """TC_SECC_CMN_VTB_CmAmpMap_007.

    Test objective: Test System executes GoodCase procedure, establishes a new
    AVLN and sends a burst of 3 CM_AMP_MAP.REQ messages with a new amplitude map
    and all additional valid parameters. Test System then checks that a
    CM_AMP_MAP.CNF message with 'result' equals to '00'H and all additional valid
    parameters is sent by the SUT for each request message.
    """
    skip_unless("cm_amp_map", True)


async def test_tc_secc_cmn_vtb_cm_amp_map_008():
    """TC_SECC_CMN_VTB_CmAmpMap_008.

    Test objective: Test System executes GoodCase procedure, initiates an
    amplitude map process with transmission power limitation check and sends a
    valid SDP request message. Test System then checks that the SUT sends a valid
    SDP response message. Furthermore the usability of the matched bandwidth
    (number of allocatable carriers) will be checked after amplitude map process.

    Beyond the CM_AMP_MAP support gate, this TC also requires SDP-layer exchange
    plus carrier/bandwidth (allocatable-carrier) RF measurement equipment that a
    SIL rig does not provide.
    """
    skip_unless("cm_amp_map", True)
