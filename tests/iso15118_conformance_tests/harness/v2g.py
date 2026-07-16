# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
SDP / V2GTP / TCP layer for the ISO 15118-4 conformance test EV, hand-rolled in
Python (design_v2g_test_ev.md section 3). Plain TCP only; TLS is a later phase.

Three classes:
  - SdpClient: IPv6 link-local SDP multicast discovery of the SECC TCP endpoint.
  - V2gtpConnection: scoped TCP client that frames messages in the 8-byte V2GTP
    header, with byte-level fault injection for negative TCs.
  - Iso2Session: the -2 message driver -- SupportedAppProtocol handshake +
    ISO-2 application messages via the exi_codec_bridge, with SessionID
    bookkeeping and per-field override hooks.

Wire details confirmed against libiso15118 (io/sdp*.hpp, sdp_client.cpp) and the
cbv2g V2GTP constants (cbv2g/exi_v2gtp.h). All ISO-2 (and DIN) application
messages, including the SupportedAppProtocol handshake, use V2GTP payload type
0x8001.
"""

import logging
import socket
import ssl
import struct
import time

logger = logging.getLogger(__name__)

# -- V2GTP framing (exi_v2gtp.h) --------------------------------------------
V2GTP_VERSION = 0x01
V2GTP_INVERSE_VERSION = 0xFE
V2GTP_HEADER_LENGTH = 8

# Payload type IDs. All ISO-2/DIN V2G application messages (incl. the SAP
# handshake) use SAP; SDP request/response have their own ids.
PT_SAP = 0x8001
PT_SDP_REQUEST = 0x9000
PT_SDP_RESPONSE = 0x9001

# -- PhysicalValue helpers (ISO 15118-2 DC messages) ------------------------
# The exi_codec_bridge PhysicalValue JSON convention is a compact object
# {"value": int, "multiplier": int, "unit": "V"}; the real value is
# value * 10**multiplier of the given unit.
def pv(value: int, unit: str, multiplier: int = 0) -> dict:
    """Build a PhysicalValue dict {"value","multiplier","unit"}."""
    return {"value": int(value), "multiplier": int(multiplier), "unit": unit}


def pv_value(physical_value: dict) -> float:
    """Decode a PhysicalValue dict to its scalar value (value * 10**multiplier)."""
    return physical_value["value"] * (10.0 ** physical_value["multiplier"])


# -- SDP (io/sdp.hpp) --------------------------------------------------------
SDP_SERVER_PORT = 15118
LINK_LOCAL_MULTICAST = "ff02::1"

# Security byte
SECURITY_TLS = 0x00
SECURITY_NO_TRANSPORT = 0x10
# Transport byte
TRANSPORT_TCP = 0x00
TRANSPORT_UDP_RESERVED = 0x10


def iface_mac(ifname: str) -> bytes:
    """Read an interface's MAC address (6 bytes) from sysfs."""
    with open(f"/sys/class/net/{ifname}/address") as f:
        return bytes.fromhex(f.read().strip().replace(":", ""))


def build_v2gtp(payload_type: int, payload: bytes, *,
                version=V2GTP_VERSION, inverse_version=V2GTP_INVERSE_VERSION,
                declared_length=None) -> bytes:
    """Build a V2GTP frame. The declared length defaults to len(payload) but can
    be overridden (declared_length=) for V2GTP-length negative TCs."""
    length = len(payload) if declared_length is None else declared_length
    header = struct.pack(">BBHI", version, inverse_version, payload_type, length)
    return header + payload


def parse_v2gtp_header(header: bytes):
    """Parse an 8-byte V2GTP header -> (version, inverse_version, payload_type,
    payload_length)."""
    if len(header) < V2GTP_HEADER_LENGTH:
        raise ValueError(f"short V2GTP header: {len(header)} bytes")
    version, inverse, payload_type, length = struct.unpack(
        ">BBHI", header[:V2GTP_HEADER_LENGTH])
    return version, inverse, payload_type, length


class SdpResponse:
    def __init__(self, addr, port, security, transport,
                 version=None, inverse_version=None, payload_type=None,
                 payload_length=None):
        self.addr = addr            # str, IPv6 textual
        self.port = port            # int
        self.security = security    # int
        self.transport = transport  # int
        # V2GTP response-header fields, captured so the V2GTPSDP framing TCs can
        # assert the SUT echoes protocolVersion 0x01 / invProtocolVersion 0xFE /
        # payloadType 0x9001 / payloadLength 0x14.
        self.version = version
        self.inverse_version = inverse_version
        self.payload_type = payload_type
        self.payload_length = payload_length

    def __repr__(self):
        return (f"SdpResponse(addr={self.addr}, port={self.port}, "
                f"security=0x{self.security:02x}, transport=0x{self.transport:02x}, "
                f"header=0x{(self.version or 0):02x}/0x{(self.inverse_version or 0):02x}/"
                f"0x{(self.payload_type or 0):04x}, len={self.payload_length})")


class SdpClient:
    """IPv6 link-local SDP discovery on a given interface.

    Uses IPV6_MULTICAST_IF + scope id (not SO_BINDTODEVICE) so SDP works without
    CAP_NET_RAW. Accepts **overrides to corrupt the request for negative TCs."""

    def __init__(self, ifname="cb_plc_ev"):
        self.ifname = ifname
        self.ifindex = socket.if_nametoindex(ifname)

    def discover(self, security=SECURITY_NO_TRANSPORT, transport=TRANSPORT_TCP,
                 timeout_s=2.0, retries=3, **overrides) -> SdpResponse:
        """Send the SDP request and return the parsed SDP response.

        overrides (all optional, for negative SDP TCs): payload_type,
        version, inverse_version, declared_length, security, transport,
        raw_payload (replaces the 2-byte [security, transport] body)."""
        payload = overrides.pop("raw_payload", bytes([security, transport]))
        request = build_v2gtp(
            overrides.pop("payload_type", PT_SDP_REQUEST), payload,
            version=overrides.pop("version", V2GTP_VERSION),
            inverse_version=overrides.pop("inverse_version", V2GTP_INVERSE_VERSION),
            declared_length=overrides.pop("declared_length", None))
        assert not overrides, f"unknown SdpClient.discover overrides: {list(overrides)}"

        sock = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_MULTICAST_IF,
                            struct.pack("I", self.ifindex))
            dest = (LINK_LOCAL_MULTICAST, SDP_SERVER_PORT, 0, self.ifindex)
            deadline = time.monotonic() + timeout_s * max(retries, 1)
            last_exc = None
            for _ in range(max(retries, 1)):
                sock.sendto(request, dest)
                sock.settimeout(timeout_s)
                try:
                    data, _src = sock.recvfrom(2048)
                except socket.timeout as exc:
                    last_exc = exc
                    if time.monotonic() >= deadline:
                        break
                    continue
                return self._parse_response(data)
            raise TimeoutError(
                f"no SDP response on {self.ifname} within "
                f"{timeout_s * max(retries, 1):.1f}s") from last_exc
        finally:
            sock.close()

    @staticmethod
    def _parse_response(data: bytes) -> SdpResponse:
        version, inverse, payload_type, length = parse_v2gtp_header(data)
        if payload_type != PT_SDP_RESPONSE:
            raise ValueError(
                f"unexpected SDP payload type 0x{payload_type:04x}")
        payload = data[V2GTP_HEADER_LENGTH:V2GTP_HEADER_LENGTH + length]
        if len(payload) < 20:
            raise ValueError(f"short SDP response payload: {len(payload)} bytes")
        addr_bytes = payload[0:16]
        port = struct.unpack(">H", payload[16:18])[0]
        security = payload[18]
        transport = payload[19]
        addr = socket.inet_ntop(socket.AF_INET6, addr_bytes)
        return SdpResponse(addr, port, security, transport,
                           version=version, inverse_version=inverse,
                           payload_type=payload_type, payload_length=length)


class V2gtpConnection:
    """Scoped TCP client that frames messages in the 8-byte V2GTP header."""

    def __init__(self, addr, port, ifname="cb_plc_ev"):
        self.addr = addr
        self.port = port
        self.ifname = ifname
        self.ifindex = socket.if_nametoindex(ifname)
        self.sock = None

    def connect(self, timeout_s=5.0, tls=False, tls_root=None, tls_retries=3):
        """Open the scoped TCP connection to the SECC endpoint.

        When tls=True the TCP socket is wrapped in a TLS 1.2 client session that
        matches the EvseV2G SECC server (cipher ECDHE-ECDSA-AES128-SHA256, TLS
        1.3 disabled, server-auth only -- the contract certificate is handled
        in-band in ISO 15118-2, so no TLS client certificate is presented). The
        server certificate is verified against tls_root (the V2G root CA);
        hostname verification is disabled (the SECC leaf CN is not the IPv6
        link-local literal we connect to, as is normal for ISO 15118 TLS).

        The TLS handshake over the cb_plc TAP occasionally aborts with an
        UNEXPECTED_EOF before any V2G bytes are exchanged (virtual-wire GSO /
        timing jitter). Since no session state exists yet, the whole connect is
        retried up to tls_retries times on such a transient handshake failure."""
        last_exc = None
        for attempt in range(max(tls_retries, 1) if tls else 1):
            try:
                return self._connect_once(timeout_s, tls, tls_root)
            except (ssl.SSLError, ConnectionError, TimeoutError) as exc:
                last_exc = exc
                logger.warning("TLS connect attempt %d/%d failed: %s",
                               attempt + 1, tls_retries, exc)
                self.close()
                time.sleep(0.5)
        raise last_exc

    def _connect_once(self, timeout_s=5.0, tls=False, tls_root=None):
        sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        sock.settimeout(timeout_s)
        if tls:
            # The TLS ServerHello/Certificate flight is the first >~1.4 kB TCP
            # transfer in the suite. Full-MSS (~1432 B) server->client segments
            # are dropped by the receiver on these cb_plc TAP devices (GSO/offload
            # on the virtual wire), so the handshake stalls with the server
            # retransmitting an unacked segment forever. Clamp our advertised MSS
            # so the SECC sends smaller segments that traverse the TAP intact.
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG, 1000)
            except OSError as exc:
                logger.warning("could not set TCP_MAXSEG: %s", exc)
        # Link-local addresses require the scope id (sockaddr_in6.sin6_scope_id).
        sock.connect((self.addr, self.port, 0, self.ifindex))
        if tls:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_REQUIRED if tls_root else ssl.CERT_NONE
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            ctx.maximum_version = ssl.TLSVersion.TLSv1_2
            if tls_root:
                ctx.load_verify_locations(tls_root)
            # The ISO 15118-2 cipher suite falls below the default OpenSSL
            # security level, so lower it for this test client.
            try:
                ctx.set_ciphers("ECDHE-ECDSA-AES128-SHA256:@SECLEVEL=0")
            except ssl.SSLError:
                ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
            # The SECC drives the handshake with second-scale internal waits; give
            # it headroom (the per-message timeout is restored afterwards).
            sock.settimeout(max(timeout_s, 20.0))
            sock = ctx.wrap_socket(sock, server_hostname=None)
            sock.settimeout(timeout_s)
        self.sock = sock
        return self

    def send(self, payload_type: int, payload: bytes, **overrides):
        """Frame payload in V2GTP and send. overrides forwarded to build_v2gtp
        (version, inverse_version, declared_length) for header negative TCs."""
        self.sock.sendall(build_v2gtp(payload_type, payload, **overrides))

    def send_raw(self, data: bytes):
        """Send raw bytes (byte-level fault injection: truncated/garbage frames)."""
        self.sock.sendall(data)

    def recv(self, timeout_s=5.0):
        """Read one V2GTP frame -> (payload_type, payload_bytes, rx_monotonic).

        Raises TimeoutError on timeout and ConnectionClosed (see below) if the
        SECC closed the connection."""
        _v, _iv, payload_type, payload, rx = self.recv_full(timeout_s)
        return payload_type, payload, rx

    def recv_full(self, timeout_s=5.0):
        """Like recv() but also returns the V2GTP header fields ->
        (version, inverse_version, payload_type, payload_bytes, rx_monotonic).

        Used by the V2GTPSessionSetup framing TCs to assert the SUT echoes
        protocolVersion 0x01 / invProtocolVersion 0xFE / payloadType 0x8001 in
        its SessionSetupRes frame."""
        self.sock.settimeout(timeout_s)
        header = self._recv_exactly(V2GTP_HEADER_LENGTH)
        rx = time.monotonic()
        version, inverse, payload_type, length = parse_v2gtp_header(header)
        payload = self._recv_exactly(length) if length else b""
        return version, inverse, payload_type, payload, rx

    def _recv_exactly(self, n: int) -> bytes:
        chunks = []
        remaining = n
        while remaining > 0:
            try:
                chunk = self.sock.recv(remaining)
            except socket.timeout as exc:
                raise TimeoutError("V2GTP recv timed out") from exc
            if not chunk:
                raise ConnectionClosed(
                    "SECC closed the TCP connection during recv")
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def wait_closed(self, timeout_s: float) -> float:
        """Block until the peer closes the TCP connection (EOF) or the timeout
        expires. Returns the monotonic time the close was observed; raises
        TimeoutError if the connection stayed open for the whole window.

        Used by the negative/timeout TCs that assert the SECC terminates the
        session (closes TCP) within par_CMN_TCP_Connection_Termination_Timeout."""
        deadline = time.monotonic() + timeout_s
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(
                    f"TCP connection stayed open for {timeout_s:.1f}s "
                    "(SECC did not close it)")
            self.sock.settimeout(remaining)
            try:
                data = self.sock.recv(4096)
            except socket.timeout:
                raise TimeoutError(
                    f"TCP connection stayed open for {timeout_s:.1f}s "
                    "(SECC did not close it)")
            if not data:
                return time.monotonic()  # EOF: peer closed
            # Any late payload before the close is discarded (we only care that
            # the connection is terminated).

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None


class ConnectionClosed(RuntimeError):
    """The SECC closed the TCP connection while we were reading a frame."""


class Iso2Session:
    """ISO 15118-2 message driver over a V2gtpConnection and the exi_codec_bridge.

    Wraps the SupportedAppProtocol handshake and the ISO-2 Header/Body envelope,
    plus SessionID bookkeeping (all-zero on SessionSetupReq, then echoed). Every
    send primitive accepts a message dict (per-field overrides live there); a
    generic send/expect pair handles messages without a dedicated helper."""

    ISO2_NAMESPACE = "urn:iso:15118:2:2013:MsgDef"
    # ISO 15118-2 uses schema major version 2.
    ISO2_VERSION_MAJOR = 2
    ISO2_VERSION_MINOR = 0

    def __init__(self, conn: V2gtpConnection, exi_codec, evcc_id: bytes):
        self.conn = conn
        self.exi = exi_codec
        self.evcc_id = bytes(evcc_id)
        # SessionID is 8 bytes; the EV sends all-zero on SessionSetupReq and
        # echoes whatever the SECC assigns in SessionSetupRes thereafter.
        self.session_id = b"\x00" * 8
        # Offers learned from ServiceDiscoveryRes (populated by service_discovery).
        self.charge_service = None
        self.service_list = []
        self.payment_options = []
        # SASchedule negotiated in ChargeParameterDiscoveryRes: the tuple the EV
        # selects on PowerDeliveryReq(Start) and its PMax (used to build a valid
        # ChargingProfile). Defaults are safe fallbacks if no schedule was cached.
        self.sa_schedule_tuple_id = 1
        self.sa_pmax = None  # PhysicalValue dict of the tuple's first PMax entry

    # -- SupportedAppProtocol handshake -----------------------------------
    def supported_app_protocol(self, protocols=None, timeout_s=5.0, **overrides):
        """Send supportedAppProtocolReq and return (decoded_res, latency_s).

        protocols: list of AppProtocol dicts. Defaults to a single valid ISO-2
        entry. overrides deep-merge into the message dict (negative TCs)."""
        if protocols is None:
            protocols = [{
                "ProtocolNamespace": self.ISO2_NAMESPACE,
                "VersionNumberMajor": self.ISO2_VERSION_MAJOR,
                "VersionNumberMinor": self.ISO2_VERSION_MINOR,
                "SchemaID": 1,
                "Priority": 1,
            }]
        msg = {"supportedAppProtocolReq": {"AppProtocol": protocols}}
        _deep_merge(msg, overrides)
        payload = self.exi.encode("apphand", msg)
        t0 = time.monotonic()
        logger.info("V2G --> supportedAppProtocolReq")
        self.conn.send(PT_SAP, payload)
        payload_type, res_payload, rx = self.conn.recv(timeout_s)
        decoded = self.exi.decode("apphand", res_payload)
        logger.info("V2G <-- %s (%.0f ms)",
                    decoded.get("name", "supportedAppProtocolRes"),
                    (rx - t0) * 1000.0)
        return decoded, rx - t0

    # -- ISO-2 message envelope -------------------------------------------
    def _envelope(self, body: dict, session_id=None) -> dict:
        sid = self.session_id if session_id is None else session_id
        return {"Header": {"SessionID": bytes(sid).hex()}, "Body": body}

    def send_message(self, body: dict, session_id=None, payload_type=PT_SAP,
                     **v2gtp_overrides):
        """Encode an ISO-2 Header/Body dict and send it framed as V2GTP.

        payload_type defaults to the SAP id (0x8001) but can be overridden for
        the V2GTP framing negative TCs (e.g. 0x7001). v2gtp_overrides forward to
        build_v2gtp (version, inverse_version, declared_length)."""
        msg = self._envelope(body, session_id=session_id)
        payload = self.exi.encode("iso2", msg)
        logger.info("V2G --> %s", next(iter(body), "?"))
        self.conn.send(payload_type, payload, **v2gtp_overrides)
        return payload

    def encode_session_setup(self, evcc_id=None, session_id=None,
                             **overrides) -> bytes:
        """Encode a SessionSetupReq to EXI bytes without sending it (the wire
        payload the V2GTP framing TCs wrap in a tampered header)."""
        evcc = self.evcc_id if evcc_id is None else bytes(evcc_id)
        body = {"SessionSetupReq": {"EVCCID": evcc.hex()}}
        _deep_merge(body, overrides)
        msg = self._envelope(body, session_id=session_id)
        return self.exi.encode("iso2", msg)

    def send_session_setup_framed(self, evcc_id=None, session_id=None,
                                  payload_type=PT_SAP, version=V2GTP_VERSION,
                                  inverse_version=V2GTP_INVERSE_VERSION,
                                  declared_length=None, **overrides):
        """Send a SessionSetupReq with explicit control over every V2GTP header
        field (protocolVersion, invProtocolVersion, payloadType, payloadLength)
        and DO NOT wait for a response. Returns the encoded EXI payload.

        This is the first-class primitive for the TC_SECC_CMN_VTB_V2GTPSessionSetup
        group: _001 sends the valid header (0x01/0xFE/0x8001) and the caller then
        reads the response; _002.._005 tamper payloadLength/payloadType/version/
        inverse and the caller asserts the SUT ignores the frame."""
        payload = self.encode_session_setup(evcc_id=evcc_id,
                                             session_id=session_id, **overrides)
        self.conn.send(payload_type, payload, version=version,
                       inverse_version=inverse_version,
                       declared_length=declared_length)
        return payload

    def recv_v2gtp(self, timeout_s=5.0):
        """Read one raw V2GTP frame -> (version, inverse_version, payload_type,
        payload_bytes, rx_monotonic). Thin passthrough to the connection so the
        transport TCs can inspect the response header."""
        return self.conn.recv_full(timeout_s)

    def send_raw(self, data: bytes):
        """Send raw bytes over the V2GTP connection (structural fault injection)."""
        self.conn.send_raw(data)

    def expect(self, timeout_s=5.0):
        """Receive one ISO-2 message and return (decoded_dict, latency_s).

        decoded_dict is the bridge's tree: {name, msg, session_id, ...}. The
        caller measures latency from its own send timestamp; here we return the
        rx time relative to the call for convenience."""
        t0 = time.monotonic()
        payload_type, payload, rx = self.conn.recv(timeout_s)
        decoded = self.exi.decode("iso2", payload)
        logger.info("V2G <-- %s (%.0f ms)",
                    decoded.get("name", "?"), (rx - t0) * 1000.0)
        return decoded, rx - t0

    # -- SessionSetup ------------------------------------------------------
    def session_setup(self, evcc_id=None, session_id=None, timeout_s=5.0,
                       **overrides):
        """Send SessionSetupReq and return (decoded_res, latency_s).

        SessionID defaults to all-zero (new-session request, TC_..._001). On a
        successful response the learned SessionID is stored for later requests."""
        evcc = self.evcc_id if evcc_id is None else bytes(evcc_id)
        body = {"SessionSetupReq": {"EVCCID": evcc.hex()}}
        _deep_merge(body, overrides)
        t0 = time.monotonic()
        self.send_message(body, session_id=session_id)
        decoded, _ = self.expect(timeout_s)
        latency = time.monotonic() - t0
        # Learn the SECC-assigned SessionID from a successful response.
        if decoded.get("name") == "SessionSetupRes":
            sid = decoded.get("session_id")
            if sid:
                self.session_id = bytes.fromhex(sid)
        return decoded, latency

    def service_discovery(self, session_id=None, timeout_s=5.0, **overrides):
        """Send ServiceDiscoveryReq and return (decoded_res, latency_s). Used both
        as a good-case step and out-of-sequence (before SessionSetupReq) by
        SessionSetup_002. On a successful ServiceDiscoveryRes the offered
        ChargeService / ServiceList / PaymentOptionList are cached on the session
        (self.charge_service, self.service_list, self.payment_options) so later
        steps can select an offered service empirically."""
        body = {"ServiceDiscoveryReq": {}}
        _deep_merge(body, overrides)
        t0 = time.monotonic()
        self.send_message(body, session_id=session_id)
        decoded, _ = self.expect(timeout_s)
        if decoded.get("name") == "ServiceDiscoveryRes":
            msg = decoded.get("msg", {})
            self.charge_service = msg.get("ChargeService")
            self.service_list = msg.get("ServiceList", [])
            self.payment_options = msg.get("PaymentOptionList", [])
        return decoded, time.monotonic() - t0

    def service_detail(self, service_id, session_id=None, timeout_s=5.0,
                       **overrides):
        """Send ServiceDetailReq(ServiceID) and return (decoded_res, latency_s)."""
        body = {"ServiceDetailReq": {"ServiceID": int(service_id)}}
        _deep_merge(body, overrides)
        t0 = time.monotonic()
        self.send_message(body, session_id=session_id)
        decoded, _ = self.expect(timeout_s)
        return decoded, time.monotonic() - t0

    def payment_service_selection(self, payment_option="ExternalPayment",
                                  selected_services=None, service_id=None,
                                  session_id=None, timeout_s=5.0, **overrides):
        """Send PaymentServiceSelectionReq and return (decoded_res, latency_s).

        Defaults to eIM: SelectedPaymentOption ExternalPayment and a single
        SelectedService for the offered ChargeService id (or service_id=, or an
        explicit selected_services=[{ServiceID, ParameterSetID?}, ...])."""
        if selected_services is None:
            if service_id is None:
                # Default to the ChargeService the SUT offered (id 1 fallback).
                cs = getattr(self, "charge_service", None)
                service_id = cs.get("ServiceID") if cs else 1
            selected_services = [{"ServiceID": int(service_id)}]
        body = {"PaymentServiceSelectionReq": {
            "SelectedPaymentOption": payment_option,
            "SelectedServiceList": selected_services,
        }}
        _deep_merge(body, overrides)
        t0 = time.monotonic()
        self.send_message(body, session_id=session_id)
        decoded, _ = self.expect(timeout_s)
        return decoded, time.monotonic() - t0

    def payment_details(self, emaid="DE0ABC1234567890", certificate="3082",
                        sub_certificates=None, session_id=None, timeout_s=5.0,
                        **overrides):
        """Send PaymentDetailsReq (PnC) and return (decoded_res, latency_s).

        certificate is the contract leaf certificate as DER hex; sub_certificates
        is a list of DER-hex intermediate (MO sub-CA) certificates, leaf-nearest
        first, populating ContractSignatureCertChain.SubCertificates. On a valid
        chain the SECC replies PaymentDetailsRes(OK) with a GenChallenge."""
        req = {"eMAID": emaid, "Certificate": certificate}
        if sub_certificates:
            req["SubCertificates"] = list(sub_certificates)
        body = {"PaymentDetailsReq": req}
        _deep_merge(body, overrides)
        t0 = time.monotonic()
        self.send_message(body, session_id=session_id)
        decoded, _ = self.expect(timeout_s)
        return decoded, time.monotonic() - t0

    def certificate_installation(self, oem_cert, oem_key_path, oem_key_password="",
                                 root_certificate_ids=None, cert_id="id1",
                                 session_id=None, timeout_s=5.0, **overrides):
        """Send a CertificateInstallationReq (PnC provisioning) and return
        (decoded_res, latency_s).

        oem_cert is the OEM provisioning leaf certificate as DER hex; the request
        is signed over its EXI fragment with the OEM provisioning leaf key
        (oem_key_path/oem_key_password). The SECC relays the request to its
        provisioning backend (a CPS/CSMS) and relays the CertificateInstallationRes
        back verbatim; on success the EV sees CertificateInstallationRes(OK)."""
        req = {
            "Id": cert_id,
            "OEMProvisioningCert": oem_cert,
            "ListOfRootCertificateIDs": root_certificate_ids
            or [{"X509IssuerName": "CN=V2G Root CA", "X509SerialNumber": 0}],
            "Sign": {"key_path": str(oem_key_path), "key_password": oem_key_password},
        }
        body = {"CertificateInstallationReq": req}
        _deep_merge(body, overrides)
        t0 = time.monotonic()
        self.send_message(body, session_id=session_id)
        decoded, _ = self.expect(timeout_s)
        return decoded, time.monotonic() - t0

    def authorization(self, session_id=None, timeout_s=5.0, auth_id=None,
                      gen_challenge=None, sign_key=None, sign_password="",
                      corrupt_sig=False, **overrides):
        """Send a single AuthorizationReq and return (decoded_res, latency_s).

        eIM: an empty AuthorizationReq (no Id, no GenChallenge). PnC: pass
        gen_challenge (the GenChallenge echoed from PaymentDetailsRes, hex str or
        bytes) and sign_key (the contract leaf key path) + sign_password, so the
        bridge fills Header.Signature over the AuthorizationReq. auth_id is the
        signed element Id (defaults to "ID1" when signing). corrupt_sig=True
        models an AuthorizationReq whose body was changed after the signature was
        calculated: after computing the correct signature the bridge flips a digest
        byte so the SignedInfo Reference no longer matches the transmitted element,
        so the SECC's signature verification fails (FAILED_SignatureError)."""
        req = {}
        if auth_id is not None:
            req["Id"] = auth_id
        if gen_challenge is not None:
            req["GenChallenge"] = (gen_challenge if isinstance(gen_challenge, str)
                                   else bytes(gen_challenge).hex())
        if sign_key is not None:
            req.setdefault("Id", "ID1")
            req["Sign"] = {"key_path": str(sign_key), "key_password": sign_password}
            if corrupt_sig:
                req["Sign"]["corrupt_digest"] = True
        body = {"AuthorizationReq": req}
        _deep_merge(body, overrides)
        t0 = time.monotonic()
        self.send_message(body, session_id=session_id)
        decoded, _ = self.expect(timeout_s)
        return decoded, time.monotonic() - t0

    def authorization_until_finished(self, session_id=None, timeout_s=5.0,
                                     max_polls=30, poll_interval_s=0.5,
                                     **overrides):
        """Drive the AuthorizationReq/Res EVSEProcessing loop until the SUT
        reports Finished (eIM auto-authorization via the DummyTokenProvider
        should settle quickly). Returns (final_decoded_res, total_latency_s,
        n_polls). Raises if a non-OK ResponseCode or a non-AuthorizationRes is
        seen, or if it never Finishes within max_polls."""
        t0 = time.monotonic()
        polls = 0
        while polls < max_polls:
            decoded, _ = self.authorization(session_id=session_id,
                                            timeout_s=timeout_s, **overrides)
            polls += 1
            if decoded.get("name") != "AuthorizationRes":
                return decoded, time.monotonic() - t0, polls
            processing = decoded["msg"].get("EVSEProcessing")
            if processing == "Finished":
                return decoded, time.monotonic() - t0, polls
            time.sleep(poll_interval_s)
        return decoded, time.monotonic() - t0, polls

    # -- ChargeParameterDiscovery (DC / AC) -------------------------------
    def charge_parameter_discovery(self, energy_transfer_mode="DC_extended",
                                   session_id=None, timeout_s=5.0, **overrides):
        """Send a ChargeParameterDiscoveryReq and return (decoded_res, latency_s).

        DC modes carry a valid DC_EVChargeParameter (EVMaximumVoltageLimit 900 V,
        EVMaximumCurrentLimit 300 A); AC modes (AC_single_phase_core /
        AC_three_phase_core) carry a valid AC_EVChargeParameter (EAmount 20 kWh,
        EVMaxVoltage 230 V, EVMaxCurrent 16 A, EVMinCurrent 2 A) instead. The
        variant is chosen from ``energy_transfer_mode``. A negative TC deep-merges
        overrides, e.g. ``{"ChargeParameterDiscoveryReq":
        {"AC_EVChargeParameter": {"EVMaxCurrent": pv(-100, "A")}}}``
        (FAILED_WrongChargeParameter) or a wrong RequestedEnergyTransferMode
        (FAILED_WrongEnergyTransferMode)."""
        if energy_transfer_mode.startswith("AC"):
            charge_param = {"AC_EVChargeParameter": {
                "EAmount": pv(20000, "Wh"),
                "EVMaxVoltage": pv(230, "V"),
                "EVMaxCurrent": pv(16, "A"),
                "EVMinCurrent": pv(2, "A"),
            }}
        else:
            charge_param = {"DC_EVChargeParameter": {
                "EVMaximumVoltageLimit": pv(900, "V"),
                "EVMaximumCurrentLimit": pv(300, "A"),
            }}
        body = {"ChargeParameterDiscoveryReq": {
            "RequestedEnergyTransferMode": energy_transfer_mode,
            **charge_param,
        }}
        _deep_merge(body, overrides)
        t0 = time.monotonic()
        self.send_message(body, session_id=session_id)
        decoded, _ = self.expect(timeout_s)
        # Cache the negotiated SAScheduleTuple id + PMax so PowerDeliveryReq(Start)
        # can select a valid tuple and build a matching ChargingProfile.
        if decoded.get("name") == "ChargeParameterDiscoveryRes":
            tuples = decoded.get("msg", {}).get("SAScheduleList") or []
            if tuples:
                self.sa_schedule_tuple_id = tuples[0].get("SAScheduleTupleID", 1)
                entries = tuples[0].get("PMaxScheduleEntry") or []
                if entries:
                    self.sa_pmax = entries[0].get("PMax")
        return decoded, time.monotonic() - t0

    def charge_parameter_discovery_until_finished(
            self, energy_transfer_mode="DC_extended", session_id=None,
            timeout_s=5.0, max_polls=30, poll_interval_s=0.5, **overrides):
        """Drive the ChargeParameterDiscoveryReq/Res EVSEProcessing loop until
        the SUT reports Finished (SASchedule negotiation complete). Returns
        (final_decoded_res, total_latency_s, n_polls). Stops early on a non-OK
        ResponseCode or a non-ChargeParameterDiscoveryRes."""
        t0 = time.monotonic()
        polls = 0
        decoded = None
        while polls < max_polls:
            decoded, _ = self.charge_parameter_discovery(
                energy_transfer_mode=energy_transfer_mode,
                session_id=session_id, timeout_s=timeout_s, **overrides)
            polls += 1
            if decoded.get("name") != "ChargeParameterDiscoveryRes":
                return decoded, time.monotonic() - t0, polls
            if decoded["msg"].get("ResponseCode") != "OK":
                return decoded, time.monotonic() - t0, polls
            if decoded["msg"].get("EVSEProcessing") == "Finished":
                return decoded, time.monotonic() - t0, polls
            time.sleep(poll_interval_s)
        return decoded, time.monotonic() - t0, polls

    # -- CableCheck (DC) ---------------------------------------------------
    def cable_check(self, session_id=None, timeout_s=5.0, **overrides):
        """Send a DC CableCheckReq and return (decoded_res, latency_s). The
        request carries only a valid DC_EVStatus (default)."""
        body = {"CableCheckReq": {}}
        _deep_merge(body, overrides)
        t0 = time.monotonic()
        self.send_message(body, session_id=session_id)
        decoded, _ = self.expect(timeout_s)
        return decoded, time.monotonic() - t0

    def cable_check_until_finished(self, session_id=None, timeout_s=5.0,
                                   max_polls=120, poll_interval_s=0.25,
                                   **overrides):
        """Drive the CableCheckReq/Res EVSEProcessing loop until the SUT reports
        Finished. The SUT runs its IMD insulation self-test against the
        IMDSimulator, replying EVSEProcessing Ongoing while it runs; the EV must
        keep sending CableCheckReq. Bounded by V2G_EVCC_CableCheck_Timeout (40 s)
        -- max_polls*poll_interval_s should cover that. Returns
        (final_decoded_res, total_latency_s, n_polls)."""
        t0 = time.monotonic()
        polls = 0
        decoded = None
        while polls < max_polls:
            decoded, _ = self.cable_check(session_id=session_id,
                                          timeout_s=timeout_s, **overrides)
            polls += 1
            if decoded.get("name") != "CableCheckRes":
                return decoded, time.monotonic() - t0, polls
            if decoded["msg"].get("ResponseCode") != "OK":
                return decoded, time.monotonic() - t0, polls
            if decoded["msg"].get("EVSEProcessing") == "Finished":
                return decoded, time.monotonic() - t0, polls
            time.sleep(poll_interval_s)
        return decoded, time.monotonic() - t0, polls

    # -- PreCharge (DC) ----------------------------------------------------
    def pre_charge(self, target_voltage=400, target_current=10, session_id=None,
                   timeout_s=5.0, **overrides):
        """Send a DC PreChargeReq (EVTargetVoltage/EVTargetCurrent) and return
        (decoded_res, latency_s)."""
        body = {"PreChargeReq": {
            "EVTargetVoltage": pv(target_voltage, "V"),
            "EVTargetCurrent": pv(target_current, "A"),
        }}
        _deep_merge(body, overrides)
        t0 = time.monotonic()
        self.send_message(body, session_id=session_id)
        decoded, _ = self.expect(timeout_s)
        return decoded, time.monotonic() - t0

    def pre_charge_until_target(self, target_voltage=400, target_current=10,
                                tolerance_v=20.0, session_id=None, timeout_s=5.0,
                                max_polls=60, poll_interval_s=0.2, **overrides):
        """Drive the PreChargeReq/Res loop toward the target voltage against the
        DCSupplySimulator: the SUT ramps EVSEPresentVoltage toward EVTargetVoltage
        and the EV keeps sending PreChargeReq until |present - target| <=
        tolerance_v. Bounded by V2G_SECC_PreCharge_Timer (~7 s) -- keep
        max_polls*poll_interval_s modest. Returns (final_decoded_res,
        total_latency_s, n_polls)."""
        t0 = time.monotonic()
        polls = 0
        decoded = None
        while polls < max_polls:
            decoded, _ = self.pre_charge(
                target_voltage=target_voltage, target_current=target_current,
                session_id=session_id, timeout_s=timeout_s, **overrides)
            polls += 1
            if decoded.get("name") != "PreChargeRes":
                return decoded, time.monotonic() - t0, polls
            if decoded["msg"].get("ResponseCode") != "OK":
                return decoded, time.monotonic() - t0, polls
            present = decoded["msg"].get("EVSEPresentVoltage")
            if present is not None and \
                    abs(pv_value(present) - target_voltage) <= tolerance_v:
                return decoded, time.monotonic() - t0, polls
            time.sleep(poll_interval_s)
        return decoded, time.monotonic() - t0, polls

    # -- PowerDelivery (DC) ------------------------------------------------
    def power_delivery(self, progress="Start", sa_schedule_tuple_id=None,
                       charging_profile=None, dc_ev_ready=None,
                       charging_complete=False, bulk_charging_complete=None,
                       with_charging_profile=True, dc=True, session_id=None,
                       timeout_s=10.0, **overrides):
        """Send a PowerDeliveryReq and return (decoded_res, latency_s).

        progress in {"Start","Stop","Renegotiate"}. On Start the request carries
        a ChargingProfile (built from the negotiated SAScheduleTuple PMax unless a
        charging_profile dict is passed, or with_charging_profile=False to omit it
        for the FAILED_ChargingProfileInvalid negatives) and the selected
        SAScheduleTupleID. For DC (dc=True) a DC_EVPowerDeliveryParameter
        (DC_EVStatus + ChargingComplete) is included; for AC (dc=False) no
        energy-transfer-specific power-delivery parameter is added (ISO 15118-2 AC
        PowerDeliveryReq has none). timeout_s is generous because a
        PowerDeliveryReq(Start) makes the SUT close its contactors (EvseManager
        allow_power_on round trip)."""
        tuple_id = (self.sa_schedule_tuple_id if sa_schedule_tuple_id is None
                    else sa_schedule_tuple_id)
        # EVReady defaults: true on Start/Renegotiate, false on Stop.
        if dc_ev_ready is None:
            dc_ev_ready = (progress != "Stop")
        pd = {
            "ChargeProgress": progress,
            "SAScheduleTupleID": int(tuple_id),
        }
        if dc:
            pd["DC_EVPowerDeliveryParameter"] = {
                "DC_EVStatus": {"EVReady": bool(dc_ev_ready)},
                "ChargingComplete": bool(charging_complete),
            }
            if bulk_charging_complete is not None:
                pd["DC_EVPowerDeliveryParameter"]["BulkChargingComplete"] = \
                    bool(bulk_charging_complete)
        if progress == "Start" and with_charging_profile:
            if charging_profile is None:
                # A single profile entry at the negotiated PMax (fallback 50 kW).
                pmax = self.sa_pmax or pv(50000, "W")
                charging_profile = {"ProfileEntry": [{
                    "ChargingProfileEntryStart": 0,
                    "ChargingProfileEntryMaxPower": pmax,
                }]}
            pd["ChargingProfile"] = charging_profile
        body = {"PowerDeliveryReq": pd}
        _deep_merge(body, overrides)
        t0 = time.monotonic()
        self.send_message(body, session_id=session_id)
        decoded, _ = self.expect(timeout_s)
        return decoded, time.monotonic() - t0

    # -- CurrentDemand (DC charge loop) ------------------------------------
    def current_demand(self, target_voltage=400, target_current=10,
                       charging_complete=False, ev_max_voltage=None,
                       ev_max_current=None, ev_max_power=None, session_id=None,
                       timeout_s=5.0, **overrides):
        """Send a DC CurrentDemandReq and return (decoded_res, latency_s)."""
        cd = {
            "EVTargetVoltage": pv(target_voltage, "V"),
            "EVTargetCurrent": pv(target_current, "A"),
            "ChargingComplete": bool(charging_complete),
        }
        if ev_max_voltage is not None:
            cd["EVMaximumVoltageLimit"] = pv(ev_max_voltage, "V")
        if ev_max_current is not None:
            cd["EVMaximumCurrentLimit"] = pv(ev_max_current, "A")
        if ev_max_power is not None:
            cd["EVMaximumPowerLimit"] = pv(ev_max_power, "W")
        body = {"CurrentDemandReq": cd}
        _deep_merge(body, overrides)
        t0 = time.monotonic()
        self.send_message(body, session_id=session_id)
        decoded, _ = self.expect(timeout_s)
        return decoded, time.monotonic() - t0

    def current_demand_loop(self, loops=3, target_voltage=400, target_current=10,
                            poll_interval_s=0.25, session_id=None, timeout_s=5.0,
                            **overrides):
        """Drive several CurrentDemandReq/Res exchanges (the SUT sources current
        from the DCSupplySimulator). Returns (last_decoded_res, total_latency_s,
        n_loops, receipt_required_seen) where receipt_required_seen is True if any
        CurrentDemandRes carried ReceiptRequired=true."""
        t0 = time.monotonic()
        decoded = None
        receipt_seen = False
        n = 0
        for _ in range(loops):
            decoded, _ = self.current_demand(
                target_voltage=target_voltage, target_current=target_current,
                session_id=session_id, timeout_s=timeout_s, **overrides)
            n += 1
            if decoded.get("name") != "CurrentDemandRes":
                break
            if decoded["msg"].get("ResponseCode") != "OK":
                break
            if decoded["msg"].get("ReceiptRequired"):
                receipt_seen = True
            time.sleep(poll_interval_s)
        return decoded, time.monotonic() - t0, n, receipt_seen

    # -- WeldingDetection (DC) ---------------------------------------------
    def welding_detection(self, session_id=None, timeout_s=5.0, **overrides):
        """Send a DC WeldingDetectionReq and return (decoded_res, latency_s)."""
        body = {"WeldingDetectionReq": {}}
        _deep_merge(body, overrides)
        t0 = time.monotonic()
        self.send_message(body, session_id=session_id)
        decoded, _ = self.expect(timeout_s)
        return decoded, time.monotonic() - t0

    # -- ChargingStatus (AC charge loop) -----------------------------------
    def charging_status(self, session_id=None, timeout_s=5.0, **overrides):
        """Send an AC ChargingStatusReq (empty body) and return (decoded_res,
        latency_s). The AC analogue of CurrentDemandReq."""
        body = {"ChargingStatusReq": {}}
        _deep_merge(body, overrides)
        t0 = time.monotonic()
        self.send_message(body, session_id=session_id)
        decoded, _ = self.expect(timeout_s)
        return decoded, time.monotonic() - t0

    def charging_status_loop(self, loops=3, poll_interval_s=0.25, session_id=None,
                             timeout_s=5.0, **overrides):
        """Drive several AC ChargingStatusReq/Res exchanges (the SUT charge loop).
        Returns (last_decoded_res, total_latency_s, n_loops, receipt_required_seen)
        where receipt_required_seen is True if any ChargingStatusRes carried
        ReceiptRequired=true."""
        t0 = time.monotonic()
        decoded = None
        receipt_seen = False
        n = 0
        for _ in range(loops):
            decoded, _ = self.charging_status(
                session_id=session_id, timeout_s=timeout_s, **overrides)
            n += 1
            if decoded.get("name") != "ChargingStatusRes":
                break
            if decoded["msg"].get("ResponseCode") != "OK":
                break
            if decoded["msg"].get("ReceiptRequired"):
                receipt_seen = True
            time.sleep(poll_interval_s)
        return decoded, time.monotonic() - t0, n, receipt_seen

    # -- SessionStop -------------------------------------------------------
    def session_stop(self, action="Terminate", session_id=None, timeout_s=5.0,
                     **overrides):
        """Send a SessionStopReq(ChargingSession=Terminate|Pause) and return
        (decoded_res, latency_s)."""
        body = {"SessionStopReq": {"ChargingSession": action}}
        _deep_merge(body, overrides)
        t0 = time.monotonic()
        self.send_message(body, session_id=session_id)
        decoded, _ = self.expect(timeout_s)
        return decoded, time.monotonic() - t0

    # -- MeteringReceipt (PnC / ReceiptRequired) ---------------------------
    def certificate_update(self, contract_cert, emaid, contract_key_path,
                           contract_key_password="", sub_certificates=None,
                           root_certificate_ids=None, cert_id="id1",
                           session_id=None, timeout_s=5.0, **overrides):
        """Send a CertificateUpdateReq (PnC contract renewal) and return
        (decoded_res, latency_s).

        Mirrors certificate_installation but carries the EV's existing contract
        certificate chain (contract_cert DER hex + optional sub_certificates) and
        eMAID, signed over its EXI fragment with the contract leaf key
        (contract_key_path/password). The SECC relays the request to its backend
        and relays the CertificateUpdateRes back verbatim."""
        chain = {"Certificate": contract_cert}
        if sub_certificates:
            chain["SubCertificates"] = sub_certificates
        req = {
            "Id": cert_id,
            "eMAID": emaid,
            "ContractSignatureCertChain": chain,
            "ListOfRootCertificateIDs": root_certificate_ids
            or [{"X509IssuerName": "CN=V2G Root CA", "X509SerialNumber": 0}],
            "Sign": {"key_path": str(contract_key_path), "key_password": contract_key_password},
        }
        body = {"CertificateUpdateReq": req}
        _deep_merge(body, overrides)
        t0 = time.monotonic()
        self.send_message(body, session_id=session_id)
        decoded, _ = self.expect(timeout_s)
        return decoded, time.monotonic() - t0

    def metering_receipt(self, meter_reading=1234, sa_schedule_tuple_id=None,
                         session_id=None, sign_key=None, sign_password="",
                         receipt_id="id1", corrupt_sig=False, timeout_s=5.0, **overrides):
        """Send a MeteringReceiptReq and return (decoded_res, latency_s).

        Carries its own SessionID (the current session's), the selected
        SAScheduleTupleID and a MeterInfo. When sign_key is given (Plug-and-Charge)
        the whole MeteringReceiptReq element is signed over its EXI fragment with
        that key (the contract leaf key), referenced by receipt_id; the SUT
        validates the signature. Without sign_key it is unsigned (eIM)."""
        tuple_id = (self.sa_schedule_tuple_id if sa_schedule_tuple_id is None
                    else sa_schedule_tuple_id)
        sid = self.session_id if session_id is None else session_id
        req = {
            "Id": receipt_id,
            "SessionID": bytes(sid).hex(),
            "SAScheduleTupleID": int(tuple_id),
            "MeterInfo": {"MeterID": "DEPNX0000000001",
                          "MeterReading": int(meter_reading)},
        }
        if sign_key is not None:
            req["Sign"] = {"key_path": str(sign_key), "key_password": sign_password}
            if corrupt_sig:
                # Model a receipt whose signed content was tampered after signing (invalid
                # MeterReading / body changed): the SECC's digest recompute fails the signature.
                req["Sign"]["corrupt_digest"] = True
        body = {"MeteringReceiptReq": req}
        _deep_merge(body, overrides)
        t0 = time.monotonic()
        self.send_message(body, session_id=session_id)
        decoded, _ = self.expect(timeout_s)
        return decoded, time.monotonic() - t0


def _deep_merge(base: dict, overrides: dict):
    """Recursively merge overrides into base (in place). A value of the OMIT
    sentinel deletes the key. Lists and scalars replace wholesale."""
    for key, value in overrides.items():
        if value is OMIT:
            base.pop(key, None)
        elif isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value


class _Omit:
    """Sentinel: assign to a field to delete it from a message dict."""

    def __repr__(self):
        return "OMIT"


OMIT = _Omit()
