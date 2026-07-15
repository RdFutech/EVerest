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

from .slac_messages import (
    Defs, parse_frame, ParsedFrame, A9_BASE_MMTYPES, base_mmtype,
)

logger = logging.getLogger(__name__)


class UnexpectedSlacMessage(AssertionError):
    """An ISO 15118-3 A.9-set frame arrived that the current strict window
    neither expects nor explicitly ignores.

    Mirrors the ATS catch-all `[] pt_SLAC_Port.receive { setverdict(...,
    "Invalid message type or content was received."); }` which is present in
    the alt blocks of the Annex E behavior functions this suite implements.
    The verdict mapping follows the ATS's parameterized verdict: `fail` when
    the window belongs to the TC's expected behavior, INCONCLUSIVE when it
    belongs to a precondition (see ConformanceTestEv / the tests, which wrap
    precondition phases accordingly)."""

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

    def _next_relevant(self, remaining_s: float, dst_mac: bytes = None):
        """Receive the next frame relevant to this observer, or None on
        timeout.

        Irrelevant (never failed on, never returned, mirroring what the -5
        SLAC codec / ATS altsteps keep away from the behavior functions):
        - our own loopback frames;
        - vendor-category MMEs (mmtype >= MMTYPE_VENDOR_MIN) and anything
          outside the ISO 15118-3 A.9 base-mmtype set;
        - frames addressed to neither ``dst_mac`` nor broadcast when
          ``dst_mac`` is given (they belong to another parallel virtual EV
          session, i.e. another tester component's port in ATS terms).
        """
        deadline = time.monotonic() + remaining_s
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            try:
                self.sock.settimeout(remaining)
                raw = self.sock.recv(2048)
            except (socket.timeout, TimeoutError):
                return None
            except BlockingIOError:
                continue
            rx_time = time.monotonic()
            frame = parse_frame(raw)
            if frame.src_mac == self.src_mac:
                continue
            if self.evse_mac is None:
                self.evse_mac = frame.src_mac
            if (frame.mmtype >= Defs.MMTYPE_VENDOR_MIN
                    or base_mmtype(frame.mmtype) not in A9_BASE_MMTYPES):
                logger.debug("ignore non-A.9 frame 0x%04X", frame.mmtype)
                continue
            if dst_mac is not None and frame.dst_mac not in (
                    bytes(dst_mac), Defs.BROADCAST_MAC):
                logger.debug("frame 0x%04X for other session dst %s, skipping",
                             frame.mmtype, frame.dst_mac.hex())
                continue
            self._rx_log.append(frame)
            return frame, rx_time

    def expect(self, mm_type: int, timeout_s: float, predicate=None,
               dst_mac: bytes = None, strict: bool = False, ignore=()):
        """Wait for a frame with the given mmtype (and optional predicate).

        Returns (ParsedFrame, rx_monotonic_time). Raises TimeoutError on
        timeout.

        ``dst_mac`` (optional): only accept frames addressed to this MAC or to
        the broadcast MAC. Used to demux several parallel virtual EV sessions
        that share one socket (each has its own spoofed source MAC).

        ``strict`` implements the ATS catch-all of the Annex E alt blocks:
        any A.9-set frame (addressed to us) that is not the awaited message —
        wrong mmtype not in ``ignore``, or right mmtype failing ``predicate``
        (= TTCN template mismatch) — raises UnexpectedSlacMessage. Use it in
        windows whose Annex E behavior function carries the catch-all; leave
        it off where the standard's alt has no catch-all (TTCN then ignores
        unmatched messages). ``ignore`` lists base mmtypes tolerated by the
        window's explicit `repeat` branches (e.g. late CM_ATTEN_CHAR.IND).
        """
        deadline = time.monotonic() + timeout_s
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(
                    f"expect(mmtype=0x{mm_type:04X}) timed out after "
                    f"{timeout_s}s. Seen: {[hex(f.mmtype) for f in self._rx_log]}")
            got = self._next_relevant(remaining, dst_mac)
            if got is None:
                raise TimeoutError(
                    f"expect(mmtype=0x{mm_type:04X}) timed out after "
                    f"{timeout_s}s. Seen: {[hex(f.mmtype) for f in self._rx_log]}")
            frame, rx_time = got
            if frame.mmtype != mm_type:
                if strict and base_mmtype(frame.mmtype) not in ignore:
                    raise UnexpectedSlacMessage(
                        f"Invalid message type or content was received: "
                        f"0x{frame.mmtype:04X} while awaiting 0x{mm_type:04X}")
                logger.debug("skip frame 0x%04X while waiting for 0x%04X",
                             frame.mmtype, mm_type)
                continue
            if predicate is not None and not predicate(frame):
                if strict:
                    raise UnexpectedSlacMessage(
                        f"Invalid message type or content was received: "
                        f"0x{frame.mmtype:04X} failed the expected template")
                logger.debug("frame 0x%04X failed predicate, skipping",
                             frame.mmtype)
                continue
            return frame, rx_time

    def expect_silence(self, window_s: float, dst_mac: bytes = None,
                       ignore=()) -> bool:
        """ATS negative window: no A.9-set frame (addressed to us) may arrive
        within ``window_s``; any that does raises UnexpectedSlacMessage.
        ``ignore`` lists tolerated base mmtypes (explicit `repeat` branches of
        the mirrored Annex E function). Returns True when the window elapsed
        silently."""
        deadline = time.monotonic() + window_s
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return True
            got = self._next_relevant(remaining, dst_mac)
            if got is None:
                return True
            frame, _ = got
            if base_mmtype(frame.mmtype) in ignore:
                logger.debug("tolerated frame 0x%04X in silence window",
                             frame.mmtype)
                continue
            raise UnexpectedSlacMessage(
                f"Invalid message type or content was received: unexpected "
                f"frame 0x{frame.mmtype:04X} within the {window_s}s window")

    def expect_none(self, mm_type: int, window_s: float) -> bool:
        """Assert no frame of ``mm_type`` arrives within ``window_s``.

        NOTE: prefer expect_silence() in windows whose Annex E function has
        the any-message catch-all; expect_none() matches windows where the
        standard only forbids one specific message. Returns True if none
        seen; raises AssertionError if one is received.
        """
        deadline = time.monotonic() + window_s
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return True
            got = self._next_relevant(remaining)
            if got is None:
                return True
            frame, _ = got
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
