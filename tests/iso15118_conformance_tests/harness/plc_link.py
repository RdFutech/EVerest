# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
Raw AF_PACKET socket wrapper for the EV side of the virtual PLC wire
(``cb_plc_ev``). Filters EtherType 0x88E1 (HomePlug GreenPHY) and provides
blocking send / expect / expect_none / drain primitives with monotonic
receive timestamps for timing assertions.
"""

import logging
import socket
import time

from .slac_messages import Defs, parse_frame, ParsedFrame

logger = logging.getLogger(__name__)

# A fixed locally-administered unicast MAC for the test EV host. Deterministic
# by design (bit 1 of the first octet set => locally administered, bit 0 clear
# => unicast).
EV_TEST_MAC = b"\x02\x00\x5e\x00\xca\xfe"

ETH_P_ALL = 0x0003


class PlcLink:
    """AF_PACKET raw socket bound to an interface, filtering HomePlug frames."""

    def __init__(self, ifname: str = "cb_plc_ev", src_mac: bytes = EV_TEST_MAC):
        self.ifname = ifname
        self.src_mac = bytes(src_mac)
        # Bind to the specific EtherType so the kernel only delivers HomePlug
        # GreenPHY frames to us.
        self.sock = socket.socket(
            socket.AF_PACKET, socket.SOCK_RAW,
            socket.htons(Defs.ETH_P_HOMEPLUG_GREENPHY))
        self.sock.bind((ifname, Defs.ETH_P_HOMEPLUG_GREENPHY))
        self.sock.setblocking(False)
        # Last EVSE (peer) source MAC observed on the wire; learned from the
        # first received frame. Used as the unicast destination / evse_mac.
        self.evse_mac = None
        self._rx_log = []

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    # -- sending -----------------------------------------------------------
    def send_raw(self, frame: bytes):
        self.sock.send(frame)

    def send(self, frame: bytes):
        """Alias for send_raw; ``frame`` is a fully built ethernet frame."""
        self.sock.send(frame)

    # -- receiving ---------------------------------------------------------
    def _recv_one(self) -> ParsedFrame:
        raw = self.sock.recv(2048)
        frame = parse_frame(raw)
        if frame.src_mac != self.src_mac and self.evse_mac is None:
            self.evse_mac = frame.src_mac
        return frame

    def expect(self, mm_type: int, timeout_s: float, predicate=None,
               dst_mac: bytes = None):
        """Wait for a frame with the given mmtype (and optional predicate).

        Returns (ParsedFrame, rx_monotonic_time). Non-matching frames are
        buffered/logged and skipped. Raises TimeoutError on timeout.

        ``dst_mac`` (optional): only accept frames addressed to this MAC or to
        the broadcast MAC. Used to demux several parallel virtual EV sessions
        that share one socket (each has its own spoofed source MAC).
        """
        want_dst = bytes(dst_mac) if dst_mac is not None else None
        deadline = time.monotonic() + timeout_s
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(
                    f"expect(mmtype=0x{mm_type:04X}) timed out after "
                    f"{timeout_s}s. Seen: {[hex(f.mmtype) for f in self._rx_log]}")
            try:
                self.sock.settimeout(remaining)
                raw = self.sock.recv(2048)
            except (socket.timeout, TimeoutError):
                raise TimeoutError(
                    f"expect(mmtype=0x{mm_type:04X}) timed out after "
                    f"{timeout_s}s. Seen: {[hex(f.mmtype) for f in self._rx_log]}")
            except BlockingIOError:
                continue
            rx_time = time.monotonic()
            frame = parse_frame(raw)
            # ignore frames we sent ourselves (loopback of our own src mac)
            if frame.src_mac == self.src_mac:
                continue
            if self.evse_mac is None:
                self.evse_mac = frame.src_mac
            self._rx_log.append(frame)
            if frame.mmtype != mm_type:
                logger.debug("skip frame 0x%04X while waiting for 0x%04X",
                             frame.mmtype, mm_type)
                continue
            if want_dst is not None and frame.dst_mac not in (
                    want_dst, Defs.BROADCAST_MAC):
                logger.debug("frame 0x%04X dst %s != %s, skipping",
                             frame.mmtype, frame.dst_mac.hex(), want_dst.hex())
                continue
            if predicate is not None and not predicate(frame):
                logger.debug("frame 0x%04X failed predicate, skipping",
                             frame.mmtype)
                continue
            return frame, rx_time

    def expect_none(self, mm_type: int, window_s: float) -> bool:
        """Assert no frame of ``mm_type`` arrives within ``window_s``.

        Returns True if none seen; raises AssertionError if one is received.
        """
        deadline = time.monotonic() + window_s
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return True
            try:
                self.sock.settimeout(remaining)
                raw = self.sock.recv(2048)
            except (socket.timeout, TimeoutError):
                return True
            except BlockingIOError:
                continue
            frame = parse_frame(raw)
            if frame.src_mac == self.src_mac:
                continue
            if self.evse_mac is None:
                self.evse_mac = frame.src_mac
            self._rx_log.append(frame)
            if frame.mmtype == mm_type:
                raise AssertionError(
                    f"expect_none: unexpected frame 0x{mm_type:04X} received "
                    f"within {window_s}s")

    def drain(self):
        """Discard any buffered/pending frames."""
        self.sock.setblocking(False)
        while True:
            try:
                self.sock.recv(2048)
            except (BlockingIOError, socket.timeout, TimeoutError):
                break
            except OSError:
                break
        self._rx_log.clear()
