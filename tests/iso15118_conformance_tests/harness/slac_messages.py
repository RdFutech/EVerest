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
    # [V2G3-M09-01]: the EVSE shall handle at least this many parallel
    # matching processes (ISO 15118-3 Table A.1).
    C_EVSE_MATCH_PARALLEL = 5
    # BCB-toggle validation (ISO 15118-3 Table A.1 / ISO 15118-5 Annex E):
    # C_EV_vald_nb_toggles is 1..3 in -3; the -5 ATS uses 2 (the E.1.3 sanity
    # check `C_vald_nb_toggles * TP_EV_vald_state_duration * 3.0 <
    # TP_EV_vald_toggle` only holds for 2 with the Annex A timer values).
    C_VALD_NB_TOGGLES = 2

    # timers (ms)
    # par_TP_EV_batch_msg_interval := 0.03 (ISO 15118-5 Annex A; -3 range
    # 20..50 ms). The ATS stimulus value, used by sounding().
    TP_EV_BATCH_MSG_INTERVAL_MS = 30
    TT_EV_ATTEN_RESULTS_MS = 1200
    TT_EVSE_MATCH_MNBC_MS = 600
    TT_MATCH_SEQUENCE_MS = 400
    TT_MATCH_RESPONSE_MS = 200
    TT_EVSE_MATCH_SESSION_MS = 10000
    TT_MATCH_JOIN_MS = 12000
    TT_MATCHING_REPETITION_MS = 10000
    T_STEP_EF_MS = 4000
    # par_CMN_Transmission_Delay := 0.25 s: the ONLY latency allowance the
    # -5 ATS folds on top of the -3 timers. Tests must not add more slack on
    # acceptance windows than this.
    TRANSMISSION_DELAY_MS = 250
    # BCB-toggle validation timers (-3 Table A.1 / -5 Annex A)
    TP_EV_VALD_STATE_DURATION_MS = 300   # par_TP_EV_vald_state_duration
    TP_EV_VALD_TOGGLE_MS = 2000          # par_TP_EV_vald_toggle
    TT_EVSE_VALD_TOGGLE_MS = 3500        # TT_EVSE_vald_toggle
    # par_TT_link_status_response := 5.0 (-5 Annex A): acceptance window for
    # the CM_NW_STATS.CNF from the Test System's own PLC node.
    TT_LINK_STATUS_RESPONSE_MS = 5000

    # base MMTYPEs (category STA<->STA, 0x6xxx)
    MMTYPE_CM_SET_KEY = 0x6008
    MMTYPE_CM_NW_STATS = 0x6048
    MMTYPE_CM_SLAC_PARAM = 0x6064
    MMTYPE_CM_START_ATTEN_CHAR = 0x6068
    MMTYPE_CM_ATTEN_CHAR = 0x606C
    MMTYPE_CM_MNBC_SOUND = 0x6074
    MMTYPE_CM_VALIDATE = 0x6078
    MMTYPE_CM_SLAC_MATCH = 0x607C
    MMTYPE_CM_ATTEN_PROFILE = 0x6084
    MMTYPE_CM_AMP_MAP = 0x601C

    # First MMTYPE of the HPGP vendor-specific category. Vendor MMEs (e.g.
    # Qualcomm OP_ATTR / LINK_STATUS telemetry) are NOT part of the ISO
    # 15118-3 A.9 message set: the -5 SLAC codec does not deliver them to
    # pt_SLAC_Port and the ATS additionally consumes link notifications via
    # the a_SECC_processPLCLinkNotifications_001 altstep. The strict-window
    # watch therefore always ignores them.
    MMTYPE_VENDOR_MIN = 0xA000

    # mode bits
    MMTYPE_MODE_REQ = 0x0000
    MMTYPE_MODE_CNF = 0x0001
    MMTYPE_MODE_IND = 0x0002
    MMTYPE_MODE_RSP = 0x0003
    MMTYPE_MODE_MASK = 0x0003

    COMMON_APPLICATION_TYPE = 0x00
    COMMON_SECURITY_TYPE = 0x00

    CM_VALIDATE_REQ_SIGNAL_TYPE = 0x00
    # CM_VALIDATE result codes (ISO 15118-3 Table A.5)
    CM_VALIDATE_RESULT_NOT_READY = 0x00
    CM_VALIDATE_REQ_RESULT_READY = 0x01
    CM_VALIDATE_RESULT_SUCCESS = 0x02
    CM_VALIDATE_REQ_RESULT_FAILURE = 0x03
    CM_VALIDATE_RESULT_NOT_REQUIRED = 0x04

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


# The ISO 15118-3 A.9 SLAC message set (base MMTYPEs). This is what the -5
# SLAC codec delivers to pt_SLAC_Port, i.e. the scope of the ATS catch-all
# `[] pt_SLAC_Port.receive { setverdict(fail/inconc, "Invalid message type or
# content was received."); }`. Frames outside this set (vendor MMEs, other
# HPGP management traffic) are never failed on.
A9_BASE_MMTYPES = frozenset({
    Defs.MMTYPE_CM_SET_KEY,
    Defs.MMTYPE_CM_NW_STATS,
    Defs.MMTYPE_CM_SLAC_PARAM,
    Defs.MMTYPE_CM_START_ATTEN_CHAR,
    Defs.MMTYPE_CM_ATTEN_CHAR,
    Defs.MMTYPE_CM_MNBC_SOUND,
    Defs.MMTYPE_CM_VALIDATE,
    Defs.MMTYPE_CM_SLAC_MATCH,
    Defs.MMTYPE_CM_ATTEN_PROFILE,
    Defs.MMTYPE_CM_AMP_MAP,
})


def base_mmtype(mm_type: int) -> int:
    """Strip the REQ/CNF/IND/RSP mode bits off a full mmtype."""
    return mm_type & ~Defs.MMTYPE_MODE_MASK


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


class CmAmpMapReq(PackedMessage):
    """CM_AMP_MAP.REQ (ISO 15118-3 Table A.9 / -5 Annex F CM_AMP_MAP_REQ):
    AMLEN (uint16 LE: the number of 4-bit amplitude-map entries) + AMDATA
    (ceil(amlen/2) packed octets, two entries per octet). Variable-length,
    so pack/unpack are custom. ``amdata`` holds the raw packed octets;
    ``amlen`` defaults to two entries per amdata octet and is overridable
    for negative stimuli (e.g. Annex F Req_003: amlen='0000'H with the full
    valid AMDATA)."""
    MMTYPE = mmtype(Defs.MMTYPE_CM_AMP_MAP, Defs.MMTYPE_MODE_REQ)
    _LAYOUT = [("amlen", "H")]   # + variable AMDATA, see pack/unpack

    def __init__(self, amlen=None, amdata=b""):
        self.amdata = bytes(amdata)
        self.amlen = (len(self.amdata) * 2) if amlen is None else amlen

    def pack(self) -> bytes:
        return struct.pack("<H", self.amlen & 0xFFFF) + self.amdata

    @classmethod
    def unpack(cls, data: bytes):
        if len(data) < 2:
            raise ValueError(
                f"CmAmpMapReq: need at least 2 bytes, got {len(data)}")
        (amlen,) = struct.unpack("<H", data[:2])
        obj = cls.__new__(cls)
        obj.amlen = amlen
        # Keep everything after AMLEN: link-layer padding beyond the declared
        # map is the caller's business to validate (see the CmAmpMap TCs).
        obj.amdata = bytes(data[2:])
        return obj

    def __repr__(self):
        return (f"CmAmpMapReq(amlen={self.amlen}, "
                f"amdata={len(self.amdata)}B)")


class CmAmpMapCnf(PackedMessage):
    """CM_AMP_MAP.CNF: a single result octet (Table A.9 ResType: '00'H
    success, '01'H failure)."""
    MMTYPE = mmtype(Defs.MMTYPE_CM_AMP_MAP, Defs.MMTYPE_MODE_CNF)
    _LAYOUT = [("result", "B")]


class CmNwStatsReq(PackedMessage):
    """CM_NW_STATS.REQ — empty payload (-5 Annex F ``type record
    CM_NW_STATS_REQ{}`` / template md_CMN_CMN_CmNwStatsReq_001).

    The ATS sends it to the Test System's OWN PLC node
    (``par_testSystem_plc_node_mac``) to enumerate the stations currently
    sharing that node's logical network — the -5 observable for "the SUT's
    node has left the logical network" (f_SECC_CMN_TB_VTB_PLCLinkStatus_008).
    """
    MMTYPE = mmtype(Defs.MMTYPE_CM_NW_STATS, Defs.MMTYPE_MODE_REQ)
    _LAYOUT = []


class CmNwStatsCnf(PackedMessage):
    """CM_NW_STATS.CNF (-5 Annex F ``CM_NW_STATS_CNF``):
    ``numStas`` (1 byte) + optional list of 1..8 station records, each
    ``{macAddress(6), avgPHYDR_tx(1), avgPHYDR_rx(1)}``. The list is omitted
    when numStas == 0 (template md_CMN_CMN_CmNwStatsCnf_002 = "the SUT's node
    has left the logical network"; _001 with numStas/list present = "was
    detected"). Variable-length, so pack/unpack are custom.

    ``stations`` is a list of (mac: bytes, avg_phydr_tx: int,
    avg_phydr_rx: int) tuples.
    """
    MMTYPE = mmtype(Defs.MMTYPE_CM_NW_STATS, Defs.MMTYPE_MODE_CNF)
    _LAYOUT = [("num_stas", "B")]   # + variable station list, see pack/unpack

    def __init__(self, num_stas=None, stations=()):
        self.stations = [(bytes(mac), int(tx), int(rx))
                         for mac, tx, rx in stations]
        # num_stas normally follows the list; overridable for negative tests.
        self.num_stas = len(self.stations) if num_stas is None else num_stas

    def pack(self) -> bytes:
        out = struct.pack("<B", self.num_stas & 0xFF)
        for mac, tx, rx in self.stations:
            out += (bytes(mac).ljust(6, b"\x00")[:6]
                    + struct.pack("<BB", tx & 0xFF, rx & 0xFF))
        return out

    @classmethod
    def unpack(cls, data: bytes):
        if len(data) < 1:
            raise ValueError("CmNwStatsCnf: need at least 1 byte")
        num = data[0]
        stations = []
        offset = 1
        for _ in range(num):
            if offset + 8 > len(data):
                raise ValueError(
                    f"CmNwStatsCnf: numStas={num} but payload truncated "
                    f"({len(data)} bytes)")
            stations.append((data[offset:offset + 6],
                             data[offset + 6], data[offset + 7]))
            offset += 8
        obj = cls.__new__(cls)
        obj.num_stas = num
        obj.stations = stations
        return obj

    def __repr__(self):
        stas = ", ".join(f"{m.hex()}(tx={tx},rx={rx})"
                         for m, tx, rx in self.stations)
        return f"CmNwStatsCnf(num_stas={self.num_stas}, stations=[{stas}])"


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
        CmNwStatsReq, CmNwStatsCnf,
        CmAmpMapReq, CmAmpMapCnf,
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
