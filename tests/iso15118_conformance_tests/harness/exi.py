# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
Python wrapper around the ``exi_codec_bridge`` C++ helper.

The bridge (applications/exi_codec_bridge) links the SAME cbexigen-generated
codec the SUT stacks use, so the EXI bytes it produces/accepts are byte-identical
to what EvseV2G / libiso15118 emit. We drive it as a long-lived subprocess over a
line-delimited JSON stdin/stdout pipe (see design_v2g_test_ev.md section 2.1):

    encode:  {"op":"encode","proto":"iso2","msg":{...}}   -> {"ok":true,"hex":"..."}
    decode:  {"op":"decode","proto":"iso2","hex":"..."}   -> {"ok":true,"name":...,"msg":{...}}

The message tree is a plain dict, which is exactly where per-field overrides for
negative TCs live. Message set: supportedAppProtocolReq/Res, SessionSetupReq/Res
(wave 2); ServiceDiscoveryReq/Res, ServiceDetailReq/Res,
PaymentServiceSelectionReq/Res, PaymentDetailsReq/Res, AuthorizationReq/Res
(wave 3); ChargeParameterDiscoveryReq/Res (DC_EV/EVSE charge parameter +
SAScheduleList), CableCheckReq/Res, PreChargeReq/Res (wave 4). PhysicalValue is
the compact {"value": int, "multiplier": int, "unit": "V"} object.
"""

import json
import logging
import os
import shutil
import subprocess
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

# Environment override for the bridge binary path (else it is resolved from the
# EVerest prefix / build tree, see resolve_bridge_binary()).
BRIDGE_ENV = "EXI_CODEC_BRIDGE"
BRIDGE_NAME = "exi_codec_bridge"


class ExiCodecError(RuntimeError):
    """The bridge reported {"ok": false, ...} for a request."""


def resolve_bridge_binary(everest_prefix=None):
    """Locate the exi_codec_bridge binary.

    Resolution order: the EXI_CODEC_BRIDGE env var, then the everest prefix
    (bin/ and libexec, like the installed tools), then the in-tree CMake build
    output, then $PATH. Returns a Path or None if not found.
    """
    env = os.environ.get(BRIDGE_ENV)
    if env and Path(env).is_file():
        return Path(env)

    candidates = []
    if everest_prefix:
        prefix = Path(everest_prefix)
        candidates += [prefix / "bin" / BRIDGE_NAME, prefix / BRIDGE_NAME]

    # The suite lives in tests/iso15118_conformance_tests; the repo build tree
    # holds the CMake target output next to cb_tandem_sim.
    repo_root = Path(__file__).resolve().parents[3]
    candidates += [
        repo_root / "build" / "applications" / "exi_codec_bridge" / BRIDGE_NAME,
        repo_root / "build" / "dist" / "bin" / BRIDGE_NAME,
    ]

    for cand in candidates:
        if cand.is_file() and os.access(cand, os.X_OK):
            return cand

    found = shutil.which(BRIDGE_NAME)
    return Path(found) if found else None


class ExiCodec:
    """Long-lived exi_codec_bridge subprocess with synchronous JSON request/response.

    Use as a context manager or call close() at teardown. Thread-safe: a single
    lock serializes the request/response exchanges over the pipe (the suite runs
    strictly serially, but expect() may be called from asyncio.to_thread)."""

    def __init__(self, binary):
        self.binary = str(binary)
        self._lock = threading.Lock()
        self._proc = subprocess.Popen(
            [self.binary],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,  # line-buffered
        )
        # A startup roundtrip self-test: fail fast if the codec is broken.
        self.selftest()

    def close(self):
        if self._proc is None:
            return
        try:
            if self._proc.stdin:
                self._proc.stdin.close()
            self._proc.wait(timeout=5)
        except Exception:
            self._proc.kill()
        finally:
            self._proc = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- raw request/response ---------------------------------------------
    def _request(self, req: dict) -> dict:
        line = json.dumps(req)
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                raise ExiCodecError("exi_codec_bridge subprocess is not running")
            self._proc.stdin.write(line + "\n")
            self._proc.stdin.flush()
            out = self._proc.stdout.readline()
        if not out:
            stderr = self._proc.stderr.read() if self._proc.stderr else ""
            raise ExiCodecError(
                f"exi_codec_bridge produced no response (crashed?); stderr: {stderr}")
        return json.loads(out)

    def _checked(self, req: dict) -> dict:
        resp = self._request(req)
        if not resp.get("ok"):
            raise ExiCodecError(
                f"bridge error for {req.get('op')}/{req.get('proto')}: "
                f"{resp.get('error')} (rc={resp.get('rc')})")
        return resp

    # -- codec operations --------------------------------------------------
    def encode(self, proto: str, msg: dict) -> bytes:
        """Encode a message dict to EXI bytes. proto in {"apphand","iso2"}."""
        resp = self._checked({"op": "encode", "proto": proto, "msg": msg})
        return bytes.fromhex(resp["hex"])

    def decode(self, proto: str, payload: bytes) -> dict:
        """Decode EXI bytes to the bridge's JSON tree (name/msg/session_id)."""
        return self._checked(
            {"op": "decode", "proto": proto, "hex": payload.hex()})

    def selftest(self):
        """Roundtrip ping + representative messages via the running subprocess.

        Mirrors the bridge's --selftest, but exercises the live pipe so a broken
        pipe/codec is caught at fixture setup, not mid-test."""
        pong = self._request({"op": "ping"})
        if not pong.get("ok"):
            raise ExiCodecError(f"bridge ping failed: {pong}")

        # supportedAppProtocolReq roundtrip
        sap = self.encode("apphand", {"supportedAppProtocolReq": {
            "AppProtocol": [{
                "ProtocolNamespace": "urn:iso:15118:2:2013:MsgDef",
                "VersionNumberMajor": 2, "VersionNumberMinor": 0,
                "SchemaID": 1, "Priority": 1}]}})
        dec = self.decode("apphand", sap)
        if dec.get("name") != "supportedAppProtocolReq":
            raise ExiCodecError(f"apphand selftest roundtrip failed: {dec}")

        # SessionSetupReq roundtrip
        ss = self.encode("iso2", {
            "Header": {"SessionID": "0000000000000000"},
            "Body": {"SessionSetupReq": {"EVCCID": "0a1b2c3d4e5f"}}})
        dec = self.decode("iso2", ss)
        if dec.get("name") != "SessionSetupReq":
            raise ExiCodecError(f"iso2 selftest roundtrip failed: {dec}")

        logger.info("exi_codec_bridge selftest OK (%s)", self.binary)
