# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
Pure-python HomePlug GreenPHY / SLAC codec.

Mirrors ``lib/everest/slac/include/slac/slac.hpp`` exactly (packed structs).
Every message field is an ordinary attribute, so negative test cases can
override any single field before packing.

Frame layout (see slac.cpp ``setup_payload`` / ``setup_ethernet_header``)::

    ether_header      : dst[6] src[6] ethertype[2]   (ethertype big-endian)
    homeplug_header   : mmv[1] mmtype[2]             (mmtype little-endian)
    fragmentation     : fmni[1] fmsn[1]              (only if mmv != AV_1_0)
    payload           : ...
    padding           : 0x00 up to MME_MIN_LENGTH (60) bytes total

Multi-byte payload integers are little-endian (native x86 layout of the raw
packed structs; mvf_length is written with htole16 in the C++ code).
"""

import hashlib
import struct


def derive_nid_from_nmk(nmk: bytes) -> bytes:
    """Reproduce slac::utils::generate_nid_from_nmk (SHA-256 iterated 5x).

    Used to verify NID/NMK consistency in CM_SLAC_MATCH.CNF: the leftmost 6
    bytes of the digest form nid[0..5]; nid[6] = (security_level << 4) |
    (digest[6] >> 4), with NID_SECURITY_LEVEL_SIMPLE_CONNECT (0b00).
    """
    digest = bytes(nmk)
    for _ in range(5):
        digest = hashlib.sha256(digest).digest()
    return digest[:6] + bytes([(digest[6] >> 4) & 0x0F])


# ---------------------------------------------------------------------------
# slac::defs constants
# ---------------------------------------------------------------------------
class Defs:
    ETH_P_HOMEPLUG_GREENPHY = 0x88E1

    MME_MIN_LENGTH = 60
    ETH_ALEN = 6

    STATION_ID_LEN = 17
    NID_LEN = 7
    NID_SECURITY_LEVEL_SIMPLE_CONNECT = 0b00
    NMK_LEN = 16
    AAG_LIST_LEN = 58
    RUN_ID_LEN = 8

    # MMV (management message version)
    MMV_AV_1_0 = 0x00
    MMV_AV_1_1 = 0x01
    MMV_AV_2_0 = 0x02

    # ISO15118-3 / SLAC constants
    C_EV_START_ATTEN_CHAR_INDS = 3
    C_EV_MATCH_RETRY = 2
    C_EV_MATCH_MNBC = 10

    # timers (ms)
    TP_EV_BATCH_MSG_INTERVAL_MS = 40
    TT_EV_ATTEN_RESULTS_MS = 1200
    TT_EVSE_MATCH_MNBC_MS = 600
    TT_MATCH_SEQUENCE_MS = 400
    TT_MATCH_RESPONSE_MS = 200
    TT_EVSE_MATCH_SESSION_MS = 10000
    TT_EVSE_SLAC_INIT_MS = 40000
    TT_MATCH_JOIN_MS = 12000
    T_STEP_EF_MS = 4000

    # base MMTYPEs (category STA<->STA, 0x6xxx)
    MMTYPE_CM_SET_KEY = 0x6008
    MMTYPE_CM_SLAC_PARAM = 0x6064
    MMTYPE_CM_START_ATTEN_CHAR = 0x6068
    MMTYPE_CM_ATTEN_CHAR = 0x606C
    MMTYPE_CM_MNBC_SOUND = 0x6074
    MMTYPE_CM_VALIDATE = 0x6078
    MMTYPE_CM_SLAC_MATCH = 0x607C
    MMTYPE_CM_ATTEN_PROFILE = 0x6084

    # mode bits
    MMTYPE_MODE_REQ = 0x0000
    MMTYPE_MODE_CNF = 0x0001
    MMTYPE_MODE_IND = 0x0002
    MMTYPE_MODE_RSP = 0x0003
    MMTYPE_MODE_MASK = 0x0003

    COMMON_APPLICATION_TYPE = 0x00
    COMMON_SECURITY_TYPE = 0x00

    CM_VALIDATE_REQ_SIGNAL_TYPE = 0x00
    CM_VALIDATE_REQ_RESULT_READY = 0x01
    CM_VALIDATE_REQ_RESULT_FAILURE = 0x03

    CM_SLAC_MATCH_REQ_MVF_LENGTH = 0x3E
    CM_SLAC_MATCH_CNF_MVF_LENGTH = 0x56

    CM_SLAC_PARM_CNF_RESP_TYPE = 0x01
    CM_SLAC_PARM_CNF_NUM_SOUNDS = 10
    CM_SLAC_PARM_CNF_TIMEOUT = 0x06

    CM_SET_KEY_REQ_KEY_TYPE_NMK = 0x01
    CM_SET_KEY_REQ_PID_HLE = 0x04
    CM_SET_KEY_CNF_RESULT_SUCCESS = 0x00

    CM_ATTEN_CHAR_RSP_RESULT = 0x00

    BROADCAST_MAC = b"\xff\xff\xff\xff\xff\xff"


def mmtype(base: int, mode: int) -> int:
    return base | mode


# ---------------------------------------------------------------------------
# Packed message base
# ---------------------------------------------------------------------------
class PackedMessage:
    """Base for all SLAC payload structs.

    Subclasses set ``MMTYPE`` (base | mode) and ``_LAYOUT`` (ordered list of
    ``(field_name, struct_code)`` tuples). ``DEFAULTS`` provides non-zero
    defaults. All fields are plain instance attributes and may be overridden
    via keyword arguments or by direct assignment for negative testing.
    """

    MMTYPE: int = 0
    _LAYOUT: list = []
    DEFAULTS: dict = {}

    def __init__(self, **kwargs):
        for name, code in self._LAYOUT:
            if name in kwargs:
                setattr(self, name, kwargs[name])
            elif name in self.DEFAULTS:
                setattr(self, name, self.DEFAULTS[name])
            else:
                setattr(self, name, self._default(code))
        unknown = set(kwargs) - {name for name, _ in self._LAYOUT}
        if unknown:
            raise TypeError(f"{type(self).__name__}: unknown fields {sorted(unknown)}")

    @staticmethod
    def _default(code):
        if code.endswith("s"):
            return b"\x00" * int(code[:-1])
        return 0

    @classmethod
    def fmt(cls) -> str:
        return "<" + "".join(code for _, code in cls._LAYOUT)

    @classmethod
    def size(cls) -> int:
        return struct.calcsize(cls.fmt())

    def pack(self) -> bytes:
        vals = []
        for name, code in self._LAYOUT:
            v = getattr(self, name)
            if code.endswith("s") and isinstance(v, (bytes, bytearray)):
                width = int(code[:-1])
                v = bytes(v).ljust(width, b"\x00")[:width]
            vals.append(v)
        return struct.pack(self.fmt(), *vals)

    @classmethod
    def unpack(cls, data: bytes):
        size = cls.size()
        if len(data) < size:
            raise ValueError(
                f"{cls.__name__}: need {size} bytes, got {len(data)}")
        vals = struct.unpack(cls.fmt(), data[:size])
        obj = cls.__new__(cls)
        for (name, _), v in zip(cls._LAYOUT, vals):
            setattr(obj, name, v)
        return obj

    def __repr__(self):
        parts = []
        for name, _ in self._LAYOUT:
            v = getattr(self, name)
            if isinstance(v, (bytes, bytearray)):
                parts.append(f"{name}={bytes(v).hex()}")
            else:
                parts.append(f"{name}={v}")
        return f"{type(self).__name__}({', '.join(parts)})"


# ---------------------------------------------------------------------------
# Message definitions (mirror slac.hpp messages)
# ---------------------------------------------------------------------------
class CmSetKeyReq(PackedMessage):
    MMTYPE = mmtype(Defs.MMTYPE_CM_SET_KEY, Defs.MMTYPE_MODE_REQ)
    _LAYOUT = [
        ("key_type", "B"),
        ("my_nonce", "I"),
        ("your_nonce", "I"),
        ("pid", "B"),
        ("prn", "H"),
        ("pmn", "B"),
        ("cco_capability", "B"),
        ("nid", "7s"),
        ("new_eks", "B"),
        ("new_key", "16s"),
    ]
    DEFAULTS = {
        "key_type": Defs.CM_SET_KEY_REQ_KEY_TYPE_NMK,
        "pid": Defs.CM_SET_KEY_REQ_PID_HLE,
        "new_eks": 0x01,
    }


class CmSetKeyCnf(PackedMessage):
    MMTYPE = mmtype(Defs.MMTYPE_CM_SET_KEY, Defs.MMTYPE_MODE_CNF)
    _LAYOUT = [
        ("result", "B"),
        ("my_nonce", "I"),
        ("your_nonce", "I"),
        ("pid", "B"),
        ("prn", "H"),
        ("pmn", "B"),
        ("cco_capability", "B"),
    ]


class CmSlacParmReq(PackedMessage):
    MMTYPE = mmtype(Defs.MMTYPE_CM_SLAC_PARAM, Defs.MMTYPE_MODE_REQ)
    _LAYOUT = [
        ("application_type", "B"),
        ("security_type", "B"),
        ("run_id", "8s"),
    ]


class CmSlacParmCnf(PackedMessage):
    MMTYPE = mmtype(Defs.MMTYPE_CM_SLAC_PARAM, Defs.MMTYPE_MODE_CNF)
    _LAYOUT = [
        ("m_sound_target", "6s"),
        ("num_sounds", "B"),
        ("timeout", "B"),
        ("resp_type", "B"),
        ("forwarding_sta", "6s"),
        ("application_type", "B"),
        ("security_type", "B"),
        ("run_id", "8s"),
    ]


class CmStartAttenCharInd(PackedMessage):
    MMTYPE = mmtype(Defs.MMTYPE_CM_START_ATTEN_CHAR, Defs.MMTYPE_MODE_IND)
    _LAYOUT = [
        ("application_type", "B"),
        ("security_type", "B"),
        ("num_sounds", "B"),
        ("timeout", "B"),
        ("resp_type", "B"),
        ("forwarding_sta", "6s"),
        ("run_id", "8s"),
    ]
    DEFAULTS = {
        "num_sounds": Defs.CM_SLAC_PARM_CNF_NUM_SOUNDS,
        "timeout": Defs.CM_SLAC_PARM_CNF_TIMEOUT,
        "resp_type": Defs.CM_SLAC_PARM_CNF_RESP_TYPE,
    }


class CmAttenCharInd(PackedMessage):
    MMTYPE = mmtype(Defs.MMTYPE_CM_ATTEN_CHAR, Defs.MMTYPE_MODE_IND)
    # attenuation_profile (num_groups + aag[58]) is packed inline
    _LAYOUT = [
        ("application_type", "B"),
        ("security_type", "B"),
        ("source_address", "6s"),
        ("run_id", "8s"),
        ("source_id", "17s"),
        ("resp_id", "17s"),
        ("num_sounds", "B"),
        ("num_groups", "B"),
        ("aag", "58s"),
    ]


class CmAttenCharRsp(PackedMessage):
    MMTYPE = mmtype(Defs.MMTYPE_CM_ATTEN_CHAR, Defs.MMTYPE_MODE_RSP)
    _LAYOUT = [
        ("application_type", "B"),
        ("security_type", "B"),
        ("source_address", "6s"),
        ("run_id", "8s"),
        ("source_id", "17s"),
        ("resp_id", "17s"),
        ("result", "B"),
    ]
    DEFAULTS = {"result": Defs.CM_ATTEN_CHAR_RSP_RESULT}


class CmMnbcSoundInd(PackedMessage):
    MMTYPE = mmtype(Defs.MMTYPE_CM_MNBC_SOUND, Defs.MMTYPE_MODE_IND)
    _LAYOUT = [
        ("application_type", "B"),
        ("security_type", "B"),
        ("sender_id", "17s"),
        ("remaining_sound_count", "B"),
        ("run_id", "8s"),
        ("_reserved", "8s"),
        ("random", "16s"),
    ]


class CmAttenProfileInd(PackedMessage):
    # Note: not part of hpgp, defined in ISO15118-3. Synthesized by the sim's
    # virtual modem; included here for SIL-only negative tests.
    MMTYPE = mmtype(Defs.MMTYPE_CM_ATTEN_PROFILE, Defs.MMTYPE_MODE_IND)
    _LAYOUT = [
        ("pev_mac", "6s"),
        ("num_groups", "B"),
        ("_reserved", "B"),
        ("aag", "58s"),
    ]
    DEFAULTS = {"num_groups": Defs.AAG_LIST_LEN}


class CmSlacMatchReq(PackedMessage):
    MMTYPE = mmtype(Defs.MMTYPE_CM_SLAC_MATCH, Defs.MMTYPE_MODE_REQ)
    _LAYOUT = [
        ("application_type", "B"),
        ("security_type", "B"),
        ("mvf_length", "H"),
        ("pev_id", "17s"),
        ("pev_mac", "6s"),
        ("evse_id", "17s"),
        ("evse_mac", "6s"),
        ("run_id", "8s"),
        ("_reserved", "8s"),
    ]
    DEFAULTS = {"mvf_length": Defs.CM_SLAC_MATCH_REQ_MVF_LENGTH}


class CmSlacMatchCnf(PackedMessage):
    MMTYPE = mmtype(Defs.MMTYPE_CM_SLAC_MATCH, Defs.MMTYPE_MODE_CNF)
    _LAYOUT = [
        ("application_type", "B"),
        ("security_type", "B"),
        ("mvf_length", "H"),
        ("pev_id", "17s"),
        ("pev_mac", "6s"),
        ("evse_id", "17s"),
        ("evse_mac", "6s"),
        ("run_id", "8s"),
        ("_reserved", "8s"),
        ("nid", "7s"),
        ("_reserved2", "B"),
        ("nmk", "16s"),
    ]
    DEFAULTS = {"mvf_length": Defs.CM_SLAC_MATCH_CNF_MVF_LENGTH}


class CmValidateReq(PackedMessage):
    MMTYPE = mmtype(Defs.MMTYPE_CM_VALIDATE, Defs.MMTYPE_MODE_REQ)
    _LAYOUT = [
        ("signal_type", "B"),
        ("timer", "B"),
        ("result", "B"),
    ]
    DEFAULTS = {"result": Defs.CM_VALIDATE_REQ_RESULT_READY}


class CmValidateCnf(PackedMessage):
    MMTYPE = mmtype(Defs.MMTYPE_CM_VALIDATE, Defs.MMTYPE_MODE_CNF)
    _LAYOUT = [
        ("signal_type", "B"),
        ("toggle_num", "B"),
        ("result", "B"),
    ]


# Map (mmtype) -> message class, for decoding received payloads.
MESSAGE_BY_MMTYPE = {
    cls.MMTYPE: cls
    for cls in [
        CmSetKeyReq, CmSetKeyCnf,
        CmSlacParmReq, CmSlacParmCnf,
        CmStartAttenCharInd,
        CmAttenCharInd, CmAttenCharRsp,
        CmMnbcSoundInd,
        CmAttenProfileInd,
        CmSlacMatchReq, CmSlacMatchCnf,
        CmValidateReq, CmValidateCnf,
    ]
}


# ---------------------------------------------------------------------------
# Ethernet / HomePlug framing
# ---------------------------------------------------------------------------
class ParsedFrame:
    """A decoded HomePlug frame received off the wire."""

    __slots__ = ("dst_mac", "src_mac", "ethertype", "mmv", "mmtype",
                 "payload", "raw")

    def __init__(self, dst_mac, src_mac, ethertype, mmv, mmtype, payload, raw):
        self.dst_mac = dst_mac
        self.src_mac = src_mac
        self.ethertype = ethertype
        self.mmv = mmv
        self.mmtype = mmtype
        self.payload = payload
        self.raw = raw

    def decode(self):
        """Return a typed PackedMessage for the payload, or None if unknown."""
        cls = MESSAGE_BY_MMTYPE.get(self.mmtype)
        if cls is None:
            return None
        return cls.unpack(self.payload)

    def __repr__(self):
        return (f"ParsedFrame(mmtype=0x{self.mmtype:04X}, "
                f"src={self.src_mac.hex()}, dst={self.dst_mac.hex()}, "
                f"mmv={self.mmv}, payload={len(self.payload)}B)")


def build_frame(dst_mac: bytes, src_mac: bytes, mm_type: int,
                payload: bytes, mmv: int = Defs.MMV_AV_1_1,
                fmni: int = 0, fmsn: int = 0,
                pad: bool = True) -> bytes:
    """Build a raw HomePlug GreenPHY ethernet frame.

    Mirrors ``HomeplugMessage::setup_payload`` / ``setup_ethernet_header``:
    ethertype and dst/src in the ethernet header, then mmv[1] + mmtype[2]
    (little-endian), then (for mmv != AV_1_0) the 2-byte fragmentation part,
    then payload, zero-padded to ``MME_MIN_LENGTH`` bytes.
    """
    eth = (bytes(dst_mac).ljust(6, b"\x00")[:6]
           + bytes(src_mac).ljust(6, b"\x00")[:6]
           + struct.pack(">H", Defs.ETH_P_HOMEPLUG_GREENPHY))
    hp = struct.pack("<BH", mmv & 0xFF, mm_type & 0xFFFF)
    frag = b"" if mmv == Defs.MMV_AV_1_0 else struct.pack("<BB", fmni, fmsn)
    frame = eth + hp + frag + bytes(payload)
    if pad and len(frame) < Defs.MME_MIN_LENGTH:
        frame = frame + b"\x00" * (Defs.MME_MIN_LENGTH - len(frame))
    return frame


def parse_frame(raw: bytes) -> ParsedFrame:
    """Parse a raw ethernet frame into a ParsedFrame.

    Handles the AV_1_0 vs AV_1_1 fragmentation-part offset via the mmv byte.
    """
    if len(raw) < 17:
        raise ValueError(f"frame too short: {len(raw)} bytes")
    dst_mac = raw[0:6]
    src_mac = raw[6:12]
    ethertype = struct.unpack(">H", raw[12:14])[0]
    mmv = raw[14]
    mm_type = struct.unpack("<H", raw[15:17])[0]
    offset = 17
    if mmv != Defs.MMV_AV_1_0:
        offset += 2  # fragmentation part (fmni, fmsn)
    payload = raw[offset:]
    return ParsedFrame(dst_mac, src_mac, ethertype, mmv, mm_type, payload, raw)
