# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
Raw AF_PACKET socket wrapper for the EV side of the virtual PLC wire
(``cb_plc_ev``). Filters EtherType 0x88E1 (HomePlug GreenPHY) and provides
blocking send / expect / expect_none / drain primitives with monotonic
receive timestamps for timing assertions.

A single reader thread owns the socket and routes every relevant frame into
per-destination-MAC queues (mirroring the ATS, where each parallel tester
component has its own port): unicast frames go to the queue registered for
their destination MAC (or a default queue when none is registered), broadcast
frames fan out to every queue. Concurrent ``expect`` calls of parallel
virtual EV sessions therefore never steal each other's frames, and receive
timestamps are stamped at frame arrival, not at consumption.
"""

import contextlib
import logging
import socket
import threading
import time
from collections import deque

from .slac_messages import (
    Defs, parse_frame, A9_BASE_MMTYPES, base_mmtype,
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
        # Last EVSE (peer) source MAC observed on the wire; learned from the
        # first received frame. Used as the unicast destination / evse_mac.
        self.evse_mac = None
        self._rx_log = []
        # Frame router state (all guarded by _cond's lock).
        self._cond = threading.Condition()
        self._queues = {}          # dst MAC (bytes) -> deque of (frame, rx_time)
        self._default = deque()    # frames for unregistered destinations
        self._local_macs = {self.src_mac}
        self._closing = False
        self._reader = threading.Thread(
            target=self._reader_loop, name=f"plc-rx-{ifname}", daemon=True)
        self._reader.start()

    def close(self):
        self._closing = True
        try:
            self.sock.close()
        except OSError:
            pass
        self._reader.join(timeout=1.0)

    # -- sending -----------------------------------------------------------
    def send_raw(self, frame: bytes):
        self.sock.send(frame)

    def send(self, frame: bytes):
        """Alias for send_raw; ``frame`` is a fully built ethernet frame."""
        self.sock.send(frame)

    # -- session routing -----------------------------------------------------
    def register_mac(self, mac: bytes):
        """Register a virtual EV session's MAC: frames addressed to it (plus
        broadcasts) are routed into a dedicated queue so parallel sessions'
        expects never consume each other's frames. The MAC is also treated as
        local (its loopbacked transmissions are dropped). Idempotent."""
        mac = bytes(mac)
        with self._cond:
            self._local_macs.add(mac)
            if mac not in self._queues:
                q = deque()
                # Unicast frames for this MAC that arrived before registration
                # were parked in the default queue; claim them (arrival order
                # is preserved within the queue).
                remaining = deque()
                for entry in self._default:
                    frame = entry[0]
                    if frame.dst_mac == mac:
                        q.append(entry)
                    else:
                        remaining.append(entry)
                self._default = remaining
                self._queues[mac] = q
        return mac

    def unregister_mac(self, mac: bytes):
        mac = bytes(mac)
        with self._cond:
            self._queues.pop(mac, None)
            self._local_macs.discard(mac)

    # -- receiving ---------------------------------------------------------
    def _reader_loop(self):
        self.sock.settimeout(0.2)
        while not self._closing:
            try:
                raw, addr = self.sock.recvfrom(2048)
            except (socket.timeout, TimeoutError):
                continue
            except OSError:
                return          # socket closed
            rx_time = time.monotonic()
            # addr = (ifname, proto, pkttype, hatype, hwaddr): skip our own
            # transmissions echoed back by the kernel.
            if len(addr) >= 3 and addr[2] == socket.PACKET_OUTGOING:
                continue
            try:
                frame = parse_frame(raw)
            except Exception:   # malformed frame must not kill the reader
                logger.warning("unparseable frame on %s: %s",
                               self.ifname, raw.hex())
                continue
            with self._cond:
                if frame.src_mac in self._local_macs:
                    continue
                if self.evse_mac is None:
                    self.evse_mac = frame.src_mac
                if (frame.mmtype >= Defs.MMTYPE_VENDOR_MIN
                        or base_mmtype(frame.mmtype) not in A9_BASE_MMTYPES):
                    # Never failed on, never delivered — mirroring what the -5
                    # SLAC codec / ATS altsteps keep away from the behavior
                    # functions (vendor MMEs / modem telemetry).
                    logger.debug("ignore non-A.9 frame 0x%04X", frame.mmtype)
                    continue
                self._rx_log.append(frame)
                entry = (frame, rx_time)
                if frame.dst_mac == Defs.BROADCAST_MAC:
                    self._default.append(entry)
                    for q in self._queues.values():
                        q.append(entry)
                else:
                    q = self._queues.get(frame.dst_mac)
                    if q is not None:
                        q.append(entry)
                    else:
                        self._default.append(entry)
                self._cond.notify_all()

    def _pop_next(self, dst_mac, deadline: float):
        """Pop the next (frame, rx_time) routed to ``dst_mac`` (its registered
        queue, or the default queue when ``dst_mac`` is None/unregistered
        until ``register_mac`` runs), or None once ``deadline`` passes."""
        with self._cond:
            if dst_mac is None:
                q = self._default
            else:
                dst = bytes(dst_mac)
                if dst not in self._queues:
                    # Lazy registration keeps the old expect(dst_mac=...) API
                    # working for callers that never registered explicitly
                    # (Condition's lock is an RLock, so this nests safely).
                    self.register_mac(dst)
                q = self._queues[dst]
            while True:
                if q:
                    return q.popleft()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._cond.wait(remaining)

    def expect(self, mm_type: int, timeout_s: float, predicate=None,
               dst_mac: bytes = None, strict: bool = False, ignore=(),
               on_ignored=None, restart_on_ignored: bool = False):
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

        ``on_ignored`` (optional callable(frame)): invoked for every tolerated
        frame — used to ANSWER it like the ATS's repeat branches do (e.g. a
        fresh CM_ATTEN_CHAR.RSP to a late IND retransmission).
        ``restart_on_ignored``: also restart the wait window, mirroring the
        branches' `tc_TT_match_response.stop; ...start(...)` before `repeat`.
        """
        deadline = time.monotonic() + timeout_s
        while True:
            got = self._pop_next(dst_mac, deadline)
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
                if base_mmtype(frame.mmtype) in ignore:
                    if on_ignored is not None:
                        on_ignored(frame)
                    if restart_on_ignored:
                        deadline = time.monotonic() + timeout_s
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
            got = self._pop_next(dst_mac, deadline)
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
            got = self._pop_next(None, deadline)
            if got is None:
                return True
            frame, _ = got
            if frame.mmtype == mm_type:
                raise AssertionError(
                    f"expect_none: unexpected frame 0x{mm_type:04X} received "
                    f"within {window_s}s")

    @contextlib.contextmanager
    def silence_monitor(self, ignore=(), dst_mac: bytes = None):
        """Background ATS catch-all for long CP-only phases: while the block
        runs, any A.9-set frame (not in ``ignore``) routed to ``dst_mac``
        (default queue when None) is recorded, and UnexpectedSlacMessage is
        raised when the block exits. The verdict is identical to the ATS's
        immediate setverdict(fail) — the TC cannot pass — only the abort
        point moves to the end of the monitored phase.

        Usage::

            with ev.link.silence_monitor():
                ...  # drive CP-only stimulus; no SLAC traffic may arrive
        """
        stop = threading.Event()
        seen = []

        def _watch():
            while not stop.is_set():
                got = self._pop_next(dst_mac, time.monotonic() + 0.2)
                if got is None:
                    continue
                frame, _rx = got
                if base_mmtype(frame.mmtype) in ignore:
                    logger.debug("silence_monitor tolerates 0x%04X",
                                 frame.mmtype)
                    continue
                seen.append(frame)

        watcher = threading.Thread(target=_watch, daemon=True,
                                   name="plc-silence-monitor")
        watcher.start()
        try:
            yield
        finally:
            stop.set()
            watcher.join(timeout=1.0)
        if seen:
            raise UnexpectedSlacMessage(
                "Invalid message type or content was received: unexpected "
                f"frame(s) during the monitored CP-only phase: "
                f"{[hex(f.mmtype) for f in seen]}")

    def drain(self):
        """Discard any buffered/pending frames (all routed queues)."""
        with self._cond:
            self._default.clear()
            for q in self._queues.values():
                q.clear()
            self._rx_log.clear()
