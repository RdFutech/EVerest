# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
Environment-free self-test for the SLAC codec harness.

These tests do NOT require the cb_plc/cb_plc_ev TAP devices, CAP_NET_RAW or a
running EVerest instance: they only exercise the pure-python message codec
(pack/unpack roundtrip, framing, sizes, constants). They run unconditionally so
the codec can be validated in any environment.
"""

import struct

import pytest

from harness import slac_messages as sm
from harness.slac_messages import (
    Defs, build_frame, parse_frame, derive_nid_from_nmk, mmtype,
    CmSetKeyReq, CmSetKeyCnf,
    CmSlacParmReq, CmSlacParmCnf,
    CmStartAttenCharInd,
    CmAttenCharInd, CmAttenCharRsp,
    CmMnbcSoundInd, CmAttenProfileInd,
    CmSlacMatchReq, CmSlacMatchCnf,
    CmValidateReq, CmValidateCnf,
)

ALL_MESSAGES = [
    CmSetKeyReq, CmSetKeyCnf,
    CmSlacParmReq, CmSlacParmCnf,
    CmStartAttenCharInd,
    CmAttenCharInd, CmAttenCharRsp,
    CmMnbcSoundInd, CmAttenProfileInd,
    CmSlacMatchReq, CmSlacMatchCnf,
    CmValidateReq, CmValidateCnf,
]

# Sizes computed from the packed C structs in slac.hpp.
EXPECTED_SIZES = {
    CmSetKeyReq: 38,
    CmSetKeyCnf: 14,
    CmSlacParmReq: 10,
    CmSlacParmCnf: 25,
    CmStartAttenCharInd: 19,
    CmAttenCharInd: 110,
    CmAttenCharRsp: 51,
    CmMnbcSoundInd: 52,
    CmAttenProfileInd: 66,
    CmSlacMatchReq: 66,
    CmSlacMatchCnf: 90,
    CmValidateReq: 3,
    CmValidateCnf: 3,
}


def _fill_value(code, i):
    """Produce a distinctive test value for a struct field code."""
    if code.endswith("s"):
        width = int(code[:-1])
        return bytes((j + i) & 0xFF for j in range(width))
    if code == "B":
        return (0xA0 + i) & 0xFF
    if code == "H":
        return (0x1000 + i) & 0xFFFF
    if code == "I":
        return (0x01020300 + i) & 0xFFFFFFFF
    raise AssertionError(f"unhandled struct code {code}")


@pytest.mark.parametrize("cls", ALL_MESSAGES, ids=lambda c: c.__name__)
def test_message_size_matches_c_struct(cls):
    assert cls.size() == EXPECTED_SIZES[cls], (
        f"{cls.__name__} packs to {cls.size()} bytes, "
        f"expected {EXPECTED_SIZES[cls]}")


@pytest.mark.parametrize("cls", ALL_MESSAGES, ids=lambda c: c.__name__)
def test_pack_unpack_roundtrip(cls):
    kwargs = {name: _fill_value(code, i)
              for i, (name, code) in enumerate(cls._LAYOUT)}
    msg = cls(**kwargs)
    data = msg.pack()
    assert len(data) == cls.size()
    decoded = cls.unpack(data)
    for name, _ in cls._LAYOUT:
        assert getattr(decoded, name) == kwargs[name], (
            f"{cls.__name__}.{name} roundtrip mismatch")


@pytest.mark.parametrize("cls", ALL_MESSAGES, ids=lambda c: c.__name__)
def test_defaults_pack(cls):
    # Default-constructed messages must pack to the correct size.
    assert len(cls().pack()) == cls.size()


def test_field_overridable_for_negative_tests():
    # Any single field can be overridden via kwargs and via attribute set.
    req = CmSlacParmReq(application_type=0xFF)
    assert req.application_type == 0xFF
    assert req.pack()[0] == 0xFF
    req.security_type = 0xEE
    assert req.pack()[1] == 0xEE
    # Unknown fields are rejected.
    with pytest.raises(TypeError):
        CmSlacParmReq(does_not_exist=1)


def test_mmtype_mode_bits():
    assert CmSlacParmReq.MMTYPE == 0x6064
    assert CmSlacParmCnf.MMTYPE == 0x6065
    assert CmStartAttenCharInd.MMTYPE == 0x606A
    assert CmAttenCharInd.MMTYPE == 0x606E
    assert CmAttenCharRsp.MMTYPE == 0x606F
    assert CmMnbcSoundInd.MMTYPE == 0x6076
    assert CmValidateReq.MMTYPE == 0x6078
    assert CmSlacMatchReq.MMTYPE == 0x607C
    assert CmSlacMatchCnf.MMTYPE == 0x607D
    assert CmAttenProfileInd.MMTYPE == 0x6086
    assert CmSetKeyReq.MMTYPE == 0x6008
    assert mmtype(Defs.MMTYPE_CM_ATTEN_CHAR, Defs.MMTYPE_MODE_IND) == 0x606E


def test_message_by_mmtype_lookup():
    assert sm.MESSAGE_BY_MMTYPE[CmSlacParmCnf.MMTYPE] is CmSlacParmCnf
    assert sm.MESSAGE_BY_MMTYPE[CmSlacMatchCnf.MMTYPE] is CmSlacMatchCnf


def test_build_and_parse_frame_av11():
    dst = b"\xaa\xbb\xcc\xdd\xee\xff"
    src = b"\x02\x00\x5e\x00\xca\xfe"
    run_id = bytes([1, 2, 3, 4, 5, 6, 7, 8])
    req = CmSlacParmReq(run_id=run_id)
    frame = build_frame(dst, src, req.MMTYPE, req.pack())

    # Zero-padded to MME_MIN_LENGTH.
    assert len(frame) == Defs.MME_MIN_LENGTH
    # Ethernet: dst, src, ethertype (big-endian).
    assert frame[0:6] == dst
    assert frame[6:12] == src
    assert struct.unpack(">H", frame[12:14])[0] == Defs.ETH_P_HOMEPLUG_GREENPHY
    # HomePlug header: mmv, mmtype (little-endian).
    assert frame[14] == Defs.MMV_AV_1_1
    assert struct.unpack("<H", frame[15:17])[0] == req.MMTYPE
    # Fragmentation part present for AV_1_1.
    assert frame[17] == 0 and frame[18] == 0

    parsed = parse_frame(frame)
    assert parsed.dst_mac == dst
    assert parsed.src_mac == src
    assert parsed.ethertype == Defs.ETH_P_HOMEPLUG_GREENPHY
    assert parsed.mmv == Defs.MMV_AV_1_1
    assert parsed.mmtype == req.MMTYPE
    decoded = parsed.decode()
    assert isinstance(decoded, CmSlacParmReq)
    assert decoded.run_id == run_id


def test_build_and_parse_frame_av10_no_fragmentation():
    dst = Defs.BROADCAST_MAC
    src = b"\x02\x00\x5e\x00\xca\xfe"
    req = CmSlacParmReq(run_id=bytes(range(8)))
    frame = build_frame(dst, src, req.MMTYPE, req.pack(), mmv=Defs.MMV_AV_1_0)
    parsed = parse_frame(frame)
    # No fragmentation part: payload begins directly after mmtype.
    assert parsed.mmv == Defs.MMV_AV_1_0
    assert parsed.decode().run_id == bytes(range(8))


def test_atten_char_ind_profile_layout():
    # num_groups + 58 aag bytes are packed contiguously after num_sounds.
    aag = bytes([25]) * Defs.AAG_LIST_LEN
    msg = CmAttenCharInd(num_sounds=10, num_groups=Defs.AAG_LIST_LEN, aag=aag,
                         run_id=bytes(range(8)),
                         source_address=b"\x02\x00\x5e\x00\xca\xfe")
    decoded = CmAttenCharInd.unpack(msg.pack())
    assert decoded.num_sounds == 10
    assert decoded.num_groups == Defs.AAG_LIST_LEN
    assert decoded.aag == aag


def test_cm_set_key_req_defaults_match_evse_fsm():
    # The harness set_key() relies on CmSetKeyReq defaults matching
    # slac::fsm::evse::create_cm_set_key_req: key_type NMK, pid HLE,
    # new_eks NMK_KNOWN_TO_STA; nonces/prn/pmn/cco_capability default to 0.
    req = CmSetKeyReq()
    assert req.key_type == Defs.CM_SET_KEY_REQ_KEY_TYPE_NMK
    assert req.pid == Defs.CM_SET_KEY_REQ_PID_HLE
    assert req.new_eks == 0x01  # CM_SET_KEY_REQ_PEKS_NMK_KNOWN_TO_STA
    assert req.my_nonce == 0
    assert req.your_nonce == 0
    assert req.prn == 0
    assert req.pmn == 0
    assert req.cco_capability == 0


def test_cm_set_key_req_roundtrip_with_derived_nid():
    # Mirror how the harness builds the message: NID derived from the NMK.
    nmk = bytes(range(16))
    nid = derive_nid_from_nmk(nmk)
    req = CmSetKeyReq(new_key=nmk, nid=nid)
    decoded = CmSetKeyReq.unpack(req.pack())
    assert decoded.new_key == nmk
    assert decoded.nid == nid
    assert decoded.nid == derive_nid_from_nmk(decoded.new_key)


def test_derive_nid_from_nmk():
    nmk = bytes(range(16))
    nid = derive_nid_from_nmk(nmk)
    assert len(nid) == Defs.NID_LEN
    # Deterministic.
    assert nid == derive_nid_from_nmk(nmk)
    # Security-level nibble (top 4 bits of last byte) is SIMPLE_CONNECT (0).
    assert (nid[6] >> 4) == Defs.NID_SECURITY_LEVEL_SIMPLE_CONNECT


# ---------------------------------------------------------------------------
# Standard-derived assertions (ISO 15118-3 A.9 / -5 Annex A/F), independent
# of slac.hpp. The struct-size table above mirrors the C headers (useful, but
# circular by construction — review finding H-7); the values below are
# transcribed from the PDFs, so a header and the codec drifting together
# away from the standard is caught here.
# ---------------------------------------------------------------------------
def test_a9_mmtype_set_matches_iso15118_3():
    """The A.9 message set (base MMTYPEs) per ISO 15118-3 Table A.9 / the -5
    DataStructure_SLAC MMTYPE enumeration — the exact scope of the ATS
    pt_SLAC_Port catch-all."""
    assert sm.A9_BASE_MMTYPES == {
        0x6008,  # CM_SET_KEY
        0x601C,  # CM_AMP_MAP
        0x6048,  # CM_NW_STATS
        0x6064,  # CM_SLAC_PARM
        0x6068,  # CM_START_ATTEN_CHAR
        0x606C,  # CM_ATTEN_CHAR
        0x6074,  # CM_MNBC_SOUND
        0x6078,  # CM_VALIDATE
        0x607C,  # CM_SLAC_MATCH
        0x6084,  # CM_ATTEN_PROFILE
    }


def test_mvf_lengths_and_match_sizes_match_standard():
    """MVFLength values from ISO 15118-3 Table A.9 ('3E'H REQ / '56'H CNF)
    and the resulting payload sizes (4 header bytes + MVF)."""
    assert Defs.CM_SLAC_MATCH_REQ_MVF_LENGTH == 0x3E
    assert Defs.CM_SLAC_MATCH_CNF_MVF_LENGTH == 0x56
    assert CmSlacMatchReq.size() == 4 + 0x3E
    assert CmSlacMatchCnf.size() == 4 + 0x56


def test_ats_stimulus_constants_match_annex_a():
    """-5 Annex A modulepars / -3 Table A.1 constants the Test System's own
    stimulus timing is built from."""
    assert Defs.TP_EV_BATCH_MSG_INTERVAL_MS == 30      # 0.03 s (Annex A)
    assert Defs.TRANSMISSION_DELAY_MS == 250           # par_CMN_Transmission_Delay
    assert Defs.TT_LINK_STATUS_RESPONSE_MS == 5000     # par_TT_link_status_response
    assert Defs.C_EV_START_ATTEN_CHAR_INDS == 3        # C_EV_start_atten_char_inds
    assert Defs.C_EV_MATCH_RETRY == 2                  # C_EV_match_retry
    assert Defs.CM_SLAC_PARM_CNF_NUM_SOUNDS == 10      # C_EV_match_MNBC
    assert Defs.C_EVSE_MATCH_PARALLEL == 5             # [V2G3-M09-01]
    assert Defs.TP_EV_VALD_STATE_DURATION_MS == 300    # par_TP_EV_vald_state_duration
    assert Defs.TP_EV_VALD_TOGGLE_MS == 2000           # par_TP_EV_vald_toggle
    assert Defs.TT_EVSE_MATCH_SESSION_MS == 10000      # TT_EVSE_match_session
    assert Defs.TT_MATCH_RESPONSE_MS == 200            # TT_match_response


def test_cm_nw_stats_codec_matches_annex_f():
    """-5 Annex F CM_NW_STATS records: empty REQ; CNF = NumStas(1) +
    NumStas x {mac(6), avgPHYDR_tx(1), avgPHYDR_rx(1)}, list omitted when
    NumStas == 0 (template md_CMN_CMN_CmNwStatsCnf_002)."""
    assert sm.CmNwStatsReq.MMTYPE == 0x6048
    assert sm.CmNwStatsCnf.MMTYPE == 0x6049
    assert sm.CmNwStatsReq().pack() == b""
    sta_mac = bytes.fromhex("00b052000001")
    packed = sm.CmNwStatsCnf(stations=[(sta_mac, 10, 11)]).pack()
    assert packed == b"\x01" + sta_mac + b"\x0a\x0b"
    # Link-layer padding after the declared list is tolerated on unpack.
    rt = sm.CmNwStatsCnf.unpack(packed + b"\x00" * 20)
    assert rt.num_stas == 1
    assert rt.stations == [(sta_mac, 10, 11)]
    empty = sm.CmNwStatsCnf.unpack(b"\x00" + b"\x00" * 40)
    assert empty.num_stas == 0 and not empty.stations
    assert sm.MESSAGE_BY_MMTYPE[sm.CmNwStatsCnf.MMTYPE] is sm.CmNwStatsCnf


def test_cm_amp_map_codec_matches_annex_f():
    """CM_AMP_MAP records (Table A.9 / Annex F): REQ = AMLEN(2, LE, entry
    count) + AMDATA(ceil(amlen/2) octets); template Req_001 carries
    amlen '0395'H = 917 entries in 459 octets. CNF = one result octet."""
    req = sm.CmAmpMapReq(amlen=0x0395, amdata=b"\x00" * 459)
    packed = req.pack()
    assert packed[:2] == b"\x95\x03"
    assert len(packed) == 2 + 459
    rt = sm.CmAmpMapReq.unpack(packed)
    assert rt.amlen == 917 and len(rt.amdata) == 459
    # amlen defaults to two entries per AMDATA octet.
    assert sm.CmAmpMapReq(amdata=b"\x00" * 459).amlen == 918
    assert sm.CmAmpMapCnf(result=0x00).pack() == b"\x00"
    assert sm.MESSAGE_BY_MMTYPE[sm.CmAmpMapReq.MMTYPE] is sm.CmAmpMapReq
