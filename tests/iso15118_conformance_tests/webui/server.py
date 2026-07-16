#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Web backend for the ISO 15118 conformance suite interactive (HW-mode) runner.

Single-file, stdlib-only backend (http.server.ThreadingHTTPServer + Server-Sent
Events). ``paho-mqtt`` is imported optionally and only powers the EV-BSP
heartbeat LED of the connection monitor; if it is unavailable the ev_bsp status
degrades to "unknown" and everything else keeps working.

Runtime state lives under ``build/conformance-webui/`` (gitignored). The server
never boots EVerest itself: a run is one ``pytest --conformance-mode=hw`` child
process driven against a black-box DUT, launched under the same flock as
``run.sh`` (``/tmp/iso15118_conformance_suite.lock``) so a SIL run and an
interactive run never fight over the shared TAP devices.

Bind address / port and MQTT defaults come from the environment (set by
``run_interactive.sh``); nothing is hardcoded that a deployment cannot override.

The pytest command is injectable via ``CONFORMANCE_WEBUI_PYTEST_CMD`` (a shell
command line, e.g. a fake pytest for testing) which overrides the default
``<venv>/bin/python -m pytest``.
"""
from __future__ import annotations

import collections
import errno
import fcntl
import json
import os
import re
import shlex
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# --- optional paho-mqtt (heartbeat LED only) -------------------------------
try:
    import paho.mqtt.client as mqtt  # type: ignore
    HAVE_PAHO = True
except Exception:  # noqa: BLE001 - any import failure degrades gracefully
    mqtt = None
    HAVE_PAHO = False


# --- path resolution -------------------------------------------------------
WEBUI_DIR = Path(__file__).resolve().parent
SUITE_DIR = WEBUI_DIR.parent                       # tests/iso15118_conformance_tests
TESTS_DIR = SUITE_DIR.parent                       # tests
REPO_ROOT = TESTS_DIR.parent                       # repo root
STATIC_DIR = WEBUI_DIR / "static"
STATE_DIR = REPO_ROOT / "build" / "conformance-webui"
RUNS_DIR = STATE_DIR / "runs"
TESTS_CACHE = STATE_DIR / "tests-cache.json"
# Shared with run.sh: two concurrent suite runs corrupt the global TAP devices.
# CONFORMANCE_LOCK_FILE exists ONLY to isolate automated tests of this server;
# production always uses the canonical path that run.sh also flocks.
LOCK_FILE = os.environ.get("CONFORMANCE_LOCK_FILE",
                           "/tmp/iso15118_conformance_suite.lock")
GENERATE_REPORT = SUITE_DIR / "report" / "generate_report.py"
VENV_PYTHON = REPO_ROOT / "build" / "venv" / "bin" / "python"
EVEREST_PREFIX = os.environ.get("EVEREST_PREFIX", str(REPO_ROOT / "build" / "dist"))

# --- config from environment (with deployment defaults) --------------------
BIND_HOST = os.environ.get("WEBUI_HOST", "127.0.0.1")
BIND_PORT = int(os.environ.get("WEBUI_PORT", "15118"))
DEFAULT_MQTT_HOST = os.environ.get("MQTT_SERVER_ADDRESS", "127.0.0.1")
DEFAULT_MQTT_PORT = int(os.environ.get("MQTT_SERVER_PORT", "1883"))
DEFAULT_EV_IFACE = os.environ.get("SLAC_CONFORMANCE_EV_IFACE", "cb_plc_ev")
DEFAULT_EV_BSP_MODULE = os.environ.get("CONFORMANCE_EV_BSP_MODULE", "ev_bsp")
# Dwell between TCs (passed as --dut-settle-s): real charging stations need a
# grace period between unplug and the next plug-in to return to idle.
DEFAULT_SETTLE_S = float(os.environ.get("CONFORMANCE_DUT_SETTLE_S", "3.0"))

RING_MAXLEN = 20000
KEEPALIVE_S = 15.0

# --- TC grouping mirror (source of truth: report/generate_report.py) -------
# Imported when available so the group ordering stays DRY; the local copy is a
# resilient fallback if generate_report (or its jinja2 dep) cannot be imported.
_FALLBACK_GROUP_ORDER = [
    "CmSlacParm", "AttenuationCharacterization", "CmValidate", "CmSlacMatch",
    "PLCLinkStatus", "CmAmpMap",
    "SupportedAppProtocol", "SessionSetup", "ServiceDiscovery", "ServiceDetail",
    "PaymentServiceSelection", "PaymentDetails", "Authorization",
    "ChargeParameterDiscovery", "CableCheck", "PreCharge", "PowerDelivery",
    "CurrentDemand", "ChargingStatus", "MeteringReceipt", "WeldingDetection",
    "SessionStop", "Transport",
]
_FALLBACK_SLAC_GROUPS = {
    "CmSlacParm", "AttenuationCharacterization", "CmValidate", "CmSlacMatch",
    "PLCLinkStatus", "CmAmpMap",
}


def _load_group_metadata():
    try:
        sys.path.insert(0, str(SUITE_DIR / "report"))
        import generate_report as gr  # type: ignore
        return list(gr.GROUP_ORDER), set(gr._SLAC_GROUPS)
    except Exception:  # noqa: BLE001 - fall back to the local copy
        return list(_FALLBACK_GROUP_ORDER), set(_FALLBACK_SLAC_GROUPS)


GROUP_ORDER, SLAC_GROUPS = _load_group_metadata()


def _load_applicability():
    """The SUT capability profile engine (fields + rules) from the harness.

    Optional: an older checkout without the module just serves a catalog
    without the "applicability" bundle and the frontend falls back to
    everything-applicable."""
    try:
        sys.path.insert(0, str(SUITE_DIR))
        from harness import applicability  # type: ignore
        return applicability
    except Exception:  # noqa: BLE001
        return None


APPLICABILITY = _load_applicability()

SECTION_5 = "ISO 15118-5 — SLAC"
SECTION_4 = "ISO 15118-4 — V2G MESSAGES"


def build_sections():
    """Return [{family, label}] section descriptor for the frontend.

    The frontend keys tree sections by ``family`` (slac / v2g) and orders the
    groups inside each section by their index in the flat ``group_order`` list.
    """
    return [
        {"family": "slac", "label": SECTION_5},
        {"family": "v2g", "label": SECTION_4},
    ]


# --- run states ------------------------------------------------------------
IDLE = "idle"
STARTING = "starting"
RUNNING = "running"
STOPPING = "stopping"
REPORTING = "reporting"


# --- small helpers ---------------------------------------------------------
def now() -> float:
    return time.time()


def utc_run_id() -> str:
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())


def atomic_write(path: Path, data: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(data, encoding="utf-8")
    os.replace(tmp, path)


def write_json(path: Path, obj) -> None:
    atomic_write(path, json.dumps(obj, indent=2))


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


# ===========================================================================
# EventBus: ring buffer + SSE fan-out
# ===========================================================================
class EventBus:
    """Server-lifetime monotonic-seq ring buffer with a condition for waiters.

    Every published event is annotated with ``seq`` and ``run_id`` and stored
    in a bounded ring. SSE subscribers replay from a ``since`` cursor and then
    block on the condition for new events -> refresh-safe via Last-Event-ID.
    """

    def __init__(self, maxlen: int = RING_MAXLEN):
        self._cond = threading.Condition()
        self._ring = collections.deque(maxlen=maxlen)
        self._seq = 0

    def publish(self, event: dict, run_id=None) -> int:
        with self._cond:
            self._seq += 1
            rec = dict(event)
            rec["seq"] = self._seq
            rec["run_id"] = run_id
            self._ring.append(rec)
            self._cond.notify_all()
            return self._seq

    def since(self, cursor: int):
        with self._cond:
            return [e for e in self._ring if e["seq"] > cursor]

    def wait(self, cursor: int, timeout: float):
        """Block up to ``timeout`` for events with seq > cursor; return them."""
        with self._cond:
            newer = [e for e in self._ring if e["seq"] > cursor]
            if newer:
                return newer
            self._cond.wait(timeout)
            return [e for e in self._ring if e["seq"] > cursor]

    def current_seq(self) -> int:
        with self._cond:
            return self._seq


# ===========================================================================
# ConnectionMonitor: broker TCP / TAP presence / EV-BSP heartbeat
# ===========================================================================
class ConnectionMonitor(threading.Thread):
    def __init__(self, bus: EventBus, config: dict, stop_evt: threading.Event):
        super().__init__(name="conn-monitor", daemon=True)
        self._bus = bus
        self._config = config          # shared dict {mqtt_host, mqtt_port, ev_iface, ev_bsp_module}
        self._stop = stop_evt
        self._last = None              # last published status dict
        self._hb_seen = 0.0            # last communication_check timestamp
        self._client = None
        self._client_key = None        # (host, port, module) the client is bound to
        self._lock = threading.Lock()

    # --- paho heartbeat client ------------------------------------------
    def _hb_topic(self, module):
        return "everest_api/1/ev_board_support/%s/m2e/communication_check" % module

    def _ensure_client(self, host, port, module):
        if not HAVE_PAHO:
            return
        key = (host, port, module)
        if self._client_key == key and self._client is not None:
            return
        # rebind: tear down the old client
        self._teardown_client()
        try:
            try:
                # paho >= 2.0 requires an explicit callback API version
                c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
            except (AttributeError, TypeError):
                c = mqtt.Client()
            c.on_connect = lambda cl, ud, fl, rc, *a: cl.subscribe(self._hb_topic(module))
            c.on_message = self._on_hb
            c.reconnect_delay_set(min_delay=1, max_delay=5)
            c.connect_async(host, port, keepalive=10)
            c.loop_start()
            self._client = c
            self._client_key = key
            self._hb_seen = 0.0
        except Exception:  # noqa: BLE001
            self._teardown_client()

    def _on_hb(self, *_a):
        with self._lock:
            self._hb_seen = now()

    def _teardown_client(self):
        if self._client is not None:
            try:
                self._client.loop_stop()
                self._client.disconnect()
            except Exception:  # noqa: BLE001
                pass
        self._client = None
        self._client_key = None

    # --- checks ----------------------------------------------------------
    @staticmethod
    def _broker_up(host, port) -> bool:
        try:
            with socket.create_connection((host, int(port)), timeout=1.0):
                return True
        except OSError:
            return False

    @staticmethod
    def _tap_up(iface) -> bool:
        return Path("/sys/class/net/%s" % iface).exists()

    def _ev_bsp_up(self):
        if not HAVE_PAHO:
            return None
        with self._lock:
            seen = self._hb_seen
        if seen <= 0:
            return False
        return (now() - seen) < 5.0

    def snapshot(self) -> dict:
        cfg = dict(self._config)
        self._ensure_client(cfg["mqtt_host"], cfg["mqtt_port"], cfg["ev_bsp_module"])
        tap = self._tap_up(cfg["ev_iface"])
        return {
            "event": "conn_status",
            "broker": self._broker_up(cfg["mqtt_host"], cfg["mqtt_port"]),
            # "plc_tap" is the key the frontend LED cluster reads; "tap" kept as
            # an alias for any other consumer.
            "tap": tap,
            "plc_tap": tap,
            "ev_bsp": self._ev_bsp_up(),
        }

    def run(self):
        while not self._stop.is_set():
            st = self.snapshot()
            changed = (
                self._last is None
                or st["broker"] != self._last["broker"]
                or st["tap"] != self._last["tap"]
                or st["ev_bsp"] != self._last["ev_bsp"]
            )
            if changed:
                st["ts"] = now()
                self._bus.publish(dict(st))
                self._last = st
            self._stop.wait(2.0)
        self._teardown_client()

    def latest(self) -> dict:
        src = self._last if self._last is not None else self.snapshot()
        return {k: src[k] for k in ("broker", "tap", "plc_tap", "ev_bsp")}


# ===========================================================================
# Discovery: pytest --collect-only -> catalog
# ===========================================================================
class Discovery:
    def __init__(self, pytest_cmd):
        self._pytest_cmd = pytest_cmd
        self._lock = threading.Lock()

    def _run_collect(self) -> dict:
        RUNS_DIR.mkdir(parents=True, exist_ok=True)
        tmp_log = STATE_DIR / "discovery-events.jsonl"
        try:
            tmp_log.unlink()
        except OSError:
            pass
        cmd = list(self._pytest_cmd) + [
            "iso15118_conformance_tests",
            "--conformance-mode=hw",
            "--collect-only", "-q",
            "--event-log", str(tmp_log),
        ]
        env = dict(os.environ)
        proc = subprocess.run(
            cmd, cwd=str(TESTS_DIR), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120,
        )
        tests = []
        if tmp_log.exists():
            for line in tmp_log.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if ev.get("event") == "collection":
                    # Codec self-tests carry no TC id — they are not
                    # conformance TCs and never run against a DUT.
                    tests = [t for t in (ev.get("tests", []) or [])
                             if t.get("tc_id")]
        if not tests:
            raise RuntimeError(
                "no collection event produced (rc=%s):\n%s"
                % (proc.returncode, proc.stdout.decode("utf-8", "replace")[-2000:]))
        return {
            "tests": tests,
            "group_order": list(GROUP_ORDER),
            "sections": build_sections(),
            "generated_at": now(),
        }

    def get(self, refresh: bool) -> dict:
        with self._lock:
            if not refresh:
                cached = read_json(TESTS_CACHE)
                if cached:
                    cached["stale"] = False
                    return cached
            try:
                catalog = self._run_collect()
                write_json(TESTS_CACHE, catalog)
                catalog["stale"] = False
                return catalog
            except Exception as exc:  # noqa: BLE001
                cached = read_json(TESTS_CACHE)
                if cached:
                    cached["stale"] = True
                    cached["error"] = str(exc)
                    return cached
                return {"tests": [], "group_order": list(GROUP_ORDER),
                        "sections": build_sections(),
                        "stale": True, "error": str(exc)}

    def refresh_async(self):
        threading.Thread(target=lambda: self.get(True),
                         name="discovery", daemon=True).start()


# ===========================================================================
# RunManager
# ===========================================================================
class RunManager:
    def __init__(self, bus: EventBus, monitor_config: dict, pytest_cmd):
        self._bus = bus
        self._monitor_config = monitor_config    # updated with run settings
        self._pytest_cmd = pytest_cmd
        self._lock = threading.RLock()
        self._state = IDLE
        self._run_id = None
        self._rundir = None
        self._proc = None
        self._lock_fd = None
        self._log_fh = None
        self._pending_prompts = set()
        self._counters = self._empty_counters()
        self._events_started = False

    @staticmethod
    def _empty_counters():
        return {"passed": 0, "failed": 0, "inconclusive": 0,
                "not_run": 0, "queued": 0, "total": 0}

    # --- introspection ---------------------------------------------------
    @property
    def state(self):
        with self._lock:
            return self._state

    def status(self) -> dict:
        with self._lock:
            return {
                "state": self._state,
                "run_id": self._run_id,
                "counters": dict(self._counters),
                "pending_prompts": sorted(self._pending_prompts),
            }

    # --- flock -----------------------------------------------------------
    def _acquire_lock(self) -> bool:
        fd = os.open(LOCK_FILE, os.O_CREAT | os.O_RDWR, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            os.close(fd)
            if exc.errno in (errno.EACCES, errno.EAGAIN):
                return False
            raise
        self._lock_fd = fd
        return True

    def _release_lock(self):
        if self._lock_fd is not None:
            try:
                fcntl.flock(self._lock_fd, fcntl.LOCK_UN)
                os.close(self._lock_fd)
            except OSError:
                pass
            self._lock_fd = None

    # --- start -----------------------------------------------------------
    def start(self, nodeids, transfer_mode, auth, settings) -> tuple[int, dict]:
        with self._lock:
            if self._state != IDLE:
                return 409, {"error": "a run is already in progress",
                             "state": self._state}
            if not self._acquire_lock():
                return 409, {"error": "conformance suite lock is held "
                             "(a SIL run may be active)"}
            try:
                return self._launch(nodeids, transfer_mode, auth, settings)
            except Exception as exc:  # noqa: BLE001
                self._release_lock()
                self._state = IDLE
                return 500, {"error": "failed to launch: %s" % exc}

    def _launch(self, nodeids, transfer_mode, auth, settings):
        run_id = utc_run_id()
        rundir = RUNS_DIR / run_id
        i = 1
        while rundir.exists():
            run_id = "%s-%d" % (utc_run_id(), i)
            rundir = RUNS_DIR / run_id
            i += 1
        rundir.mkdir(parents=True)

        mqtt_host = settings.get("mqtt_host") or DEFAULT_MQTT_HOST
        mqtt_port = int(settings.get("mqtt_port") or DEFAULT_MQTT_PORT)
        ev_iface = settings.get("ev_iface") or DEFAULT_EV_IFACE
        ev_bsp = settings.get("ev_bsp_module") or DEFAULT_EV_BSP_MODULE
        try:
            settle_s = float(settings.get("settle_s", DEFAULT_SETTLE_S))
        except (TypeError, ValueError):
            settle_s = DEFAULT_SETTLE_S
        settle_s = min(max(settle_s, 0.0), 600.0)

        # Operator-entered SUT identification (the DUT is a black box): free
        # strings for the report's "System Under Test" section, forwarded to
        # the harness via --dut-info-file.
        sut_raw = settings.get("sut") or {}
        sut_desc = {}
        if isinstance(sut_raw, dict):
            for key in ("manufacturer", "model", "software_version",
                        "serial", "notes"):
                val = str(sut_raw.get(key) or "").strip()
                if val:
                    sut_desc[key] = val[:400]

        # Declared capability profile (PICS/PIXIT): normalized server-side so
        # the audit trail (run-meta, dut-profile.json, sut_info) always holds
        # a well-formed profile even from an out-of-date frontend.
        profile_raw = settings.get("profile")
        profile = None
        if APPLICABILITY is not None and isinstance(profile_raw, dict):
            profile = APPLICABILITY.normalize_profile(profile_raw)

        # point the connection monitor at this run's endpoints
        self._monitor_config.update({
            "mqtt_host": mqtt_host, "mqtt_port": mqtt_port,
            "ev_iface": ev_iface, "ev_bsp_module": ev_bsp,
        })

        events_path = rundir / "events.jsonl"
        report_json = rundir / "report.json"
        log_path = rundir / "pytest.log"

        cmd = list(self._pytest_cmd) + list(nodeids) + [
            "--conformance-mode=hw",
            "--dut-transfer-mode=%s" % transfer_mode,
            "--dut-auth=%s" % auth,
            "--dut-settle-s=%g" % settle_s,
            "--event-log", str(events_path),
            "--json-report", "--json-report-file", str(report_json),
            "--everest-prefix", EVEREST_PREFIX,
            "-rA",
        ]
        if sut_desc:
            dut_info_path = rundir / "dut-info.json"
            write_json(dut_info_path, sut_desc)
            cmd += ["--dut-info-file", str(dut_info_path)]
        if profile is not None:
            profile_path = rundir / "dut-profile.json"
            write_json(profile_path, profile)
            cmd += ["--dut-profile-file", str(profile_path)]

        env = dict(os.environ)
        env["MQTT_SERVER_ADDRESS"] = mqtt_host
        env["MQTT_SERVER_PORT"] = str(mqtt_port)
        env["SLAC_CONFORMANCE_EV_IFACE"] = ev_iface
        env["CONFORMANCE_EV_BSP_MODULE"] = ev_bsp
        env["CONFORMANCE_EVENT_LOG"] = str(events_path)

        meta = {
            "run_id": run_id,
            "state": STARTING,
            "started_at": now(),
            "finished_at": None,
            "exit_code": None,
            "nodeids": list(nodeids),
            "transfer_mode": transfer_mode,
            "auth": auth,
            "settings": {"mqtt_host": mqtt_host, "mqtt_port": mqtt_port,
                         "ev_iface": ev_iface, "ev_bsp_module": ev_bsp,
                         "settle_s": settle_s, "sut": sut_desc,
                         "profile": profile},
            "cmd": cmd,
            "counters": self._empty_counters(),
        }
        write_json(rundir / "run-meta.json", meta)

        self._log_fh = open(log_path, "wb")
        self._proc = subprocess.Popen(
            cmd, cwd=str(TESTS_DIR), env=env,
            stdout=self._log_fh, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        self._run_id = run_id
        self._rundir = rundir
        self._pending_prompts = set()
        self._counters = self._empty_counters()
        self._events_started = False
        self._ev_pos = 0
        self._state = RUNNING

        threading.Thread(target=self._tailer, name="tailer-%s" % run_id,
                         daemon=True).start()
        threading.Thread(target=self._waiter, name="waiter-%s" % run_id,
                         daemon=True).start()

        return 200, {"run_id": run_id, "state": RUNNING}

    # --- tailer ----------------------------------------------------------
    def _tailer(self):
        rundir = self._rundir
        run_id = self._run_id
        proc = self._proc          # local ref: waiter may null self._proc on finish
        events_path = rundir / "events.jsonl"
        log_path = rundir / "pytest.log"
        buf = ""
        log_pos = 0
        while True:
            produced = False
            if events_path.exists():
                self._events_started = True
                try:
                    with events_path.open("r", encoding="utf-8") as fh:
                        fh.seek(self._ev_pos)
                        chunk = fh.read()
                        self._ev_pos = fh.tell()
                except OSError:
                    chunk = ""
                if chunk:
                    produced = True
                    buf += chunk
                    while "\n" in buf:
                        line, buf = buf.split("\n", 1)
                        line = line.strip()
                        if line:
                            self._handle_event_line(line, run_id)
            elif not self._events_started:
                # forward early pytest.log chatter as runner_log events
                if log_path.exists():
                    try:
                        with log_path.open("r", encoding="utf-8", errors="replace") as fh:
                            fh.seek(log_pos)
                            text = fh.read()
                            log_pos = fh.tell()
                    except OSError:
                        text = ""
                    for ln in text.splitlines():
                        if ln.strip():
                            produced = True
                            self._bus.publish(
                                {"event": "runner_log", "line": ln, "ts": now()},
                                run_id)

            done = proc.poll() is not None
            if done:
                # final drain of events.jsonl
                if events_path.exists():
                    self._events_started = True
                    try:
                        with events_path.open("r", encoding="utf-8") as fh:
                            fh.seek(self._ev_pos)
                            chunk = fh.read()
                            self._ev_pos = fh.tell()
                    except OSError:
                        chunk = ""
                    buf += chunk
                    while "\n" in buf:
                        line, buf = buf.split("\n", 1)
                        line = line.strip()
                        if line:
                            self._handle_event_line(line, run_id)
                elif not self._events_started:
                    # pytest died before producing events.jsonl -> forward the
                    # rest of pytest.log so the operator sees why.
                    if log_path.exists():
                        try:
                            with log_path.open("r", encoding="utf-8", errors="replace") as fh:
                                fh.seek(log_pos)
                                text = fh.read()
                        except OSError:
                            text = ""
                        for ln in text.splitlines():
                            if ln.strip():
                                self._bus.publish(
                                    {"event": "runner_log", "line": ln, "ts": now()},
                                    run_id)
                break
            if not produced:
                time.sleep(0.2)

    def _handle_event_line(self, line: str, run_id):
        try:
            ev = json.loads(line)
        except ValueError:
            return
        self._bus.publish(dict(ev), run_id)
        etype = ev.get("event")
        with self._lock:
            if etype == "collection":
                self._counters["total"] = len(ev.get("tests", []) or [])
                self._recompute_queued()
            elif etype == "test_end":
                self._bump(ev.get("outcome", ""))
                self._recompute_queued()
            elif etype == "prompt":
                pid = ev.get("id")
                if pid is not None:
                    self._pending_prompts.add(str(pid))
            elif etype == "prompt_answered":
                self._pending_prompts.discard(str(ev.get("id")))
        if etype in ("collection", "test_end"):
            self._persist_counters()

    def _bump(self, outcome):
        c = self._counters
        if outcome in ("passed", "xpassed"):
            c["passed"] += 1
        elif outcome in ("failed", "error", "xfailed"):
            c["failed"] += 1
        elif outcome == "inconclusive":
            c["inconclusive"] += 1
        elif outcome == "skipped":
            c["not_run"] += 1
        else:
            c["not_run"] += 1

    def _recompute_queued(self):
        c = self._counters
        executed = c["passed"] + c["failed"] + c["inconclusive"] + c["not_run"]
        c["queued"] = max(0, c["total"] - executed)

    def _persist_counters(self):
        if not self._rundir:
            return
        meta = read_json(self._rundir / "run-meta.json") or {}
        meta["counters"] = dict(self._counters)
        write_json(self._rundir / "run-meta.json", meta)

    # --- waiter ----------------------------------------------------------
    def _waiter(self):
        rundir = self._rundir
        run_id = self._run_id
        proc = self._proc
        exit_code = proc.wait()

        # let the tailer drain the final events before we finalize
        for _ in range(50):
            if proc.poll() is not None and self._events_started:
                break
            time.sleep(0.1)
        time.sleep(0.3)

        with self._lock:
            self._state = REPORTING
            self._log_fh_close()
        self._bus.publish({"event": "run_finished", "exit_code": exit_code,
                           "ts": now()}, run_id)

        # best-effort report generation
        report_json = rundir / "report.json"
        if report_json.exists():
            self._generate_report(rundir, run_id)
        else:
            msg = "no report.json produced by pytest"
            self._bus.publish(
                {"event": "report_error", "message": msg, "error": msg,
                 "ts": now()}, run_id)

        # finalize meta + release lock
        meta = read_json(rundir / "run-meta.json") or {}
        meta["state"] = IDLE
        meta["finished_at"] = now()
        meta["exit_code"] = exit_code
        meta["counters"] = dict(self._counters)
        write_json(rundir / "run-meta.json", meta)

        with self._lock:
            self._release_lock()
            self._proc = None
            self._state = IDLE
            run_ended = self._run_id
            self._run_id = None
            self._rundir = None
        self._bus.publish({"event": "run_state", "state": IDLE, "ts": now()},
                          run_ended)

    def _generate_report(self, rundir, run_id):
        cmd = [str(VENV_PYTHON) if VENV_PYTHON.exists() else sys.executable,
               str(GENERATE_REPORT), "--report-dir", str(rundir)]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=180)
        except Exception as exc:  # noqa: BLE001
            self._bus.publish({"event": "report_error", "message": str(exc),
                               "error": str(exc), "ts": now()}, run_id)
            return
        html = rundir / "conformance-report.html"
        pdf = rundir / "conformance-report.pdf"
        if html.exists() or pdf.exists():
            payload = {"event": "report_ready", "ts": now()}
            if html.exists():
                payload["html"] = "/api/runs/%s/report.html" % run_id
            if pdf.exists():
                payload["pdf"] = "/api/runs/%s/report.pdf" % run_id
            self._bus.publish(payload, run_id)
        else:
            msg = proc.stderr.decode("utf-8", "replace")[-1500:] or "unknown error"
            self._bus.publish({"event": "report_error", "message": msg,
                               "error": msg, "ts": now()}, run_id)

    def _log_fh_close(self):
        if self._log_fh is not None:
            try:
                self._log_fh.flush()
                self._log_fh.close()
            except OSError:
                pass
            self._log_fh = None

    # --- stop ------------------------------------------------------------
    def stop(self) -> tuple[int, dict]:
        with self._lock:
            if self._state not in (RUNNING, STARTING, REPORTING):
                return 409, {"error": "no run to stop", "state": self._state}
            if self._proc is None or self._proc.poll() is not None:
                return 409, {"error": "run already finishing", "state": self._state}
            self._state = STOPPING
            proc = self._proc
            run_id = self._run_id
            rundir = self._rundir
            pending = list(self._pending_prompts)
        self._bus.publish({"event": "run_state", "state": STOPPING, "ts": now()},
                          run_id)

        # auto-answer any pending prompt with "abort" so pytest can unwind
        for pid in pending:
            self._write_answer(rundir, pid, "abort")
            self._bus.publish({"event": "prompt_answered", "id": pid,
                               "answer": "abort", "ts": now()}, run_id)

        threading.Thread(target=self._escalate, args=(proc,),
                         name="stop-escalate", daemon=True).start()
        return 200, {"state": STOPPING}

    def _escalate(self, proc):
        try:
            pgid = os.getpgid(proc.pid)
        except OSError:
            return
        for sig, wait_s in ((signal.SIGINT, 15.0),
                            (signal.SIGTERM, 5.0),
                            (signal.SIGKILL, None)):
            try:
                os.killpg(pgid, sig)
            except OSError:
                return
            if wait_s is None:
                return
            try:
                proc.wait(timeout=wait_s)
                return
            except subprocess.TimeoutExpired:
                continue

    # --- prompts ---------------------------------------------------------
    @staticmethod
    def _write_answer(rundir, pid, answer):
        if not rundir:
            return
        atomic_write(Path(rundir) / ("prompt-%s.answer" % pid), answer)

    def answer_prompt(self, pid, answer) -> tuple[int, dict]:
        if answer not in ("continue", "abort"):
            return 400, {"error": "answer must be 'continue' or 'abort'"}
        with self._lock:
            rundir = self._rundir
            run_id = self._run_id
            known = pid in self._pending_prompts
            if rundir is None:
                return 409, {"error": "no active run"}
            self._pending_prompts.discard(pid)
        self._write_answer(rundir, pid, answer)
        self._bus.publish({"event": "prompt_answered", "id": pid,
                           "answer": answer, "ts": now()}, run_id)
        return 200, {"id": pid, "answer": answer, "known": known}

    def regenerate(self, run_id) -> tuple[int, dict]:
        rundir = RUNS_DIR / run_id
        if not (rundir.is_dir() and (rundir / "report.json").exists()):
            return 404, {"error": "no report.json for run %s" % run_id}
        threading.Thread(target=self._generate_report, args=(rundir, run_id),
                         name="regen-%s" % run_id, daemon=True).start()
        return 200, {"run_id": run_id, "state": "regenerating"}


# ===========================================================================
# run history
# ===========================================================================
DOWNLOAD_WHITELIST = {
    "report.pdf": ("conformance-report.pdf", "application/pdf"),
    "report.html": ("conformance-report.html", "text/html; charset=utf-8"),
    "report.json": ("report.json", "application/json"),
    "events.jsonl": ("events.jsonl", "application/x-ndjson"),
    "pytest.log": ("pytest.log", "text/plain; charset=utf-8"),
}

_RUN_ID_RE = re.compile(r"^[0-9A-Za-z:_.\-]+$")


def list_runs() -> list:
    out = []
    if not RUNS_DIR.exists():
        return out
    for d in sorted(RUNS_DIR.iterdir(), reverse=True):
        if not d.is_dir():
            continue
        meta = read_json(d / "run-meta.json") or {"run_id": d.name}
        files = {}
        present = {}
        for name, (real, _ct) in DOWNLOAD_WHITELIST.items():
            exists = (d / real).exists()
            present[name] = exists
            if exists:
                files[name] = "/api/runs/%s/%s" % (d.name, name)
        meta["files"] = files
        # frontend-facing aliases (app.js reads run.id + has_* + counters.notrun)
        meta["id"] = meta.get("run_id", d.name)
        meta["has_pdf"] = present.get("report.pdf", False)
        meta["has_html"] = present.get("report.html", False)
        meta["has_events"] = present.get("events.jsonl", False)
        counters = dict(meta.get("counters") or {})
        if "not_run" in counters and "notrun" not in counters:
            counters["notrun"] = counters["not_run"]
        meta["counters"] = counters
        out.append(meta)
    return out


# ===========================================================================
# HTTP handler
# ===========================================================================
_PLACEHOLDER = (
    "<!doctype html><meta charset=utf-8><title>conformance webui</title>"
    "<h1>ISO 15118 Conformance Tester</h1>"
    "<p>Backend is up. The frontend (static/index.html) has not been "
    "deployed yet.</p>"
).encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "conformance-webui/1.0"

    # quieter logging
    def log_message(self, fmt, *args):
        sys.stderr.write("[web] %s - %s\n" % (self.address_string(), fmt % args))

    # --- response helpers ------------------------------------------------
    def _json(self, code, obj):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _bytes(self, code, body, content_type, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _read_body_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8"))

    # --- routing ---------------------------------------------------------
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        try:
            if path == "/" or path == "/index.html":
                return self._serve_index()
            if path.startswith("/static/"):
                return self._serve_static(path[len("/static/"):])
            if path == "/api/status":
                return self._api_status()
            if path == "/api/tests":
                return self._api_tests(qs)
            if path == "/api/events":
                return self._api_events(qs)
            if path == "/api/runs":
                return self._json(200, {"runs": list_runs()})
            m = re.match(r"^/api/runs/([^/]+)/([^/]+)$", path)
            if m:
                return self._api_download(m.group(1), m.group(2))
            return self._json(404, {"error": "not found"})
        except BrokenPipeError:
            return
        except Exception as exc:  # noqa: BLE001
            try:
                self._json(500, {"error": str(exc)})
            except Exception:  # noqa: BLE001
                pass

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/run":
                return self._api_run()
            if path == "/api/stop":
                code, obj = self.server.runmgr.stop()
                return self._json(code, obj)
            m = re.match(r"^/api/prompt/([^/]+)$", path)
            if m:
                return self._api_prompt(m.group(1))
            m = re.match(r"^/api/runs/([^/]+)/generate-report$", path)
            if m:
                return self._api_generate_report(m.group(1))
            return self._json(404, {"error": "not found"})
        except BrokenPipeError:
            return
        except json.JSONDecodeError:
            return self._json(400, {"error": "invalid JSON body"})
        except Exception as exc:  # noqa: BLE001
            try:
                self._json(500, {"error": str(exc)})
            except Exception:  # noqa: BLE001
                pass

    # --- static ----------------------------------------------------------
    def _serve_index(self):
        idx = STATIC_DIR / "index.html"
        if idx.exists():
            return self._bytes(200, idx.read_bytes(), "text/html; charset=utf-8",
                               {"Cache-Control": "no-store"})
        return self._bytes(200, _PLACEHOLDER, "text/html; charset=utf-8",
                           {"Cache-Control": "no-store"})

    _CT_BY_EXT = {
        ".html": "text/html; charset=utf-8",
        ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".json": "application/json",
        ".svg": "image/svg+xml",
        ".png": "image/png",
        ".ico": "image/x-icon",
        ".woff2": "font/woff2",
    }

    def _serve_static(self, rel):
        # prevent traversal: resolve and confirm the file stays under STATIC_DIR
        rel = urllib.parse.unquote(rel)
        target = (STATIC_DIR / rel).resolve()
        try:
            target.relative_to(STATIC_DIR.resolve())
        except ValueError:
            return self._json(403, {"error": "forbidden"})
        if not target.is_file():
            return self._json(404, {"error": "not found"})
        ct = self._CT_BY_EXT.get(target.suffix.lower(), "application/octet-stream")
        return self._bytes(200, target.read_bytes(), ct,
                           {"Cache-Control": "no-store"})

    # --- API: status/tests ----------------------------------------------
    def _api_status(self):
        st = self.server.runmgr.status()
        st["conn"] = self.server.monitor.latest()
        st["seq"] = self.server.bus.current_seq()
        st["have_paho"] = HAVE_PAHO
        return self._json(200, st)

    def _api_tests(self, qs):
        refresh = qs.get("refresh", ["0"])[0] in ("1", "true", "yes")
        catalog = self.server.discovery.get(refresh)
        # Attach the capability-profile bundle at request time (never cached
        # in tests-cache.json) so the served rules always match the code.
        if APPLICABILITY is not None:
            catalog = dict(catalog)
            catalog["applicability"] = APPLICABILITY.as_catalog_meta()
        return self._json(200, catalog)

    # --- API: run/stop/prompt --------------------------------------------
    def _api_run(self):
        body = self._read_body_json()
        nodeids = body.get("nodeids") or []
        if not isinstance(nodeids, list) or not nodeids:
            return self._json(400, {"error": "nodeids (non-empty list) required"})
        transfer_mode = body.get("transfer_mode", "dc")
        if transfer_mode not in ("ac", "dc"):
            return self._json(400, {"error": "transfer_mode must be ac|dc"})
        auth = body.get("auth", "free")
        if auth not in ("free", "operator"):
            return self._json(400, {"error": "auth must be free|operator"})
        settings = body.get("settings") or {}

        # validate submitted nodeids against the catalog (best-effort: only if a
        # catalog is available and not stale)
        catalog = self.server.discovery.get(False)
        known = {t.get("nodeid") for t in catalog.get("tests", [])}
        if known and not catalog.get("stale"):
            unknown = [n for n in nodeids if n not in known]
            if unknown:
                return self._json(400, {"error": "unknown nodeids",
                                        "nodeids": unknown})

        code, obj = self.server.runmgr.start(nodeids, transfer_mode, auth, settings)
        return self._json(code, obj)

    def _api_prompt(self, pid):
        body = self._read_body_json()
        answer = body.get("answer")
        code, obj = self.server.runmgr.answer_prompt(pid, answer)
        return self._json(code, obj)

    def _api_generate_report(self, run_id):
        if not _RUN_ID_RE.match(run_id):
            return self._json(400, {"error": "bad run id"})
        code, obj = self.server.runmgr.regenerate(run_id)
        return self._json(code, obj)

    # --- API: downloads --------------------------------------------------
    def _api_download(self, run_id, name):
        if not _RUN_ID_RE.match(run_id) or ".." in run_id or "/" in run_id:
            return self._json(400, {"error": "bad run id"})
        if name not in DOWNLOAD_WHITELIST:
            return self._json(404, {"error": "not a downloadable artifact"})
        rundir = (RUNS_DIR / run_id).resolve()
        try:
            rundir.relative_to(RUNS_DIR.resolve())
        except ValueError:
            return self._json(403, {"error": "forbidden"})
        if not rundir.is_dir():
            return self._json(404, {"error": "no such run"})
        real, ct = DOWNLOAD_WHITELIST[name]
        target = (rundir / real).resolve()
        try:
            target.relative_to(rundir)
        except ValueError:
            return self._json(403, {"error": "forbidden"})
        if not target.is_file():
            return self._json(404, {"error": "artifact not present"})
        disp = "attachment" if name in ("report.pdf",) else "inline"
        return self._bytes(200, target.read_bytes(), ct, {
            "Content-Disposition": '%s; filename="%s"' % (disp, real),
            "Cache-Control": "no-store",
        })

    # --- API: SSE --------------------------------------------------------
    def _api_events(self, qs):
        # determine replay cursor: ?since= wins, else Last-Event-ID, else 0
        since = None
        if "since" in qs:
            try:
                since = int(qs["since"][0])
            except (ValueError, IndexError):
                since = None
        if since is None:
            leid = self.headers.get("Last-Event-ID")
            if leid is not None:
                try:
                    since = int(leid)
                except ValueError:
                    since = 0
        if since is None:
            since = 0

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

        bus = self.server.bus
        stop_evt = self.server.stop_evt
        cursor = since
        last_keepalive = now()
        # prime with a comment so proxies/clients see the stream open
        try:
            self.wfile.write(b": stream open\n\n")
            self.wfile.flush()
        except (BrokenPipeError, OSError):
            return

        try:
            while not stop_evt.is_set():
                remaining = KEEPALIVE_S - (now() - last_keepalive)
                if remaining <= 0:
                    remaining = 0.01
                events = bus.wait(cursor, timeout=min(remaining, KEEPALIVE_S))
                if events:
                    chunks = []
                    for ev in events:
                        cursor = ev["seq"]
                        chunks.append("id: %d\ndata: %s\n\n"
                                      % (ev["seq"], json.dumps(ev)))
                    self.wfile.write("".join(chunks).encode("utf-8"))
                    self.wfile.flush()
                if (now() - last_keepalive) >= KEEPALIVE_S:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
                    last_keepalive = now()
        except (BrokenPipeError, OSError):
            return


# ===========================================================================
# main
# ===========================================================================
def resolve_pytest_cmd():
    override = os.environ.get("CONFORMANCE_WEBUI_PYTEST_CMD")
    if override:
        return shlex.split(override)
    py = str(VENV_PYTHON) if VENV_PYTHON.exists() else sys.executable
    return [py, "-m", "pytest"]


def main():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)

    bus = EventBus()
    stop_evt = threading.Event()
    monitor_config = {
        "mqtt_host": DEFAULT_MQTT_HOST, "mqtt_port": DEFAULT_MQTT_PORT,
        "ev_iface": DEFAULT_EV_IFACE, "ev_bsp_module": DEFAULT_EV_BSP_MODULE,
    }
    pytest_cmd = resolve_pytest_cmd()

    monitor = ConnectionMonitor(bus, monitor_config, stop_evt)
    discovery = Discovery(pytest_cmd)
    runmgr = RunManager(bus, monitor_config, pytest_cmd)

    httpd = ThreadingHTTPServer((BIND_HOST, BIND_PORT), Handler)
    httpd.daemon_threads = True
    httpd.bus = bus
    httpd.monitor = monitor
    httpd.discovery = discovery
    httpd.runmgr = runmgr
    httpd.stop_evt = stop_evt

    monitor.start()
    discovery.refresh_async()

    url = "http://%s:%d/" % (BIND_HOST, BIND_PORT)
    sys.stderr.write("=" * 68 + "\n")
    sys.stderr.write("ISO 15118 conformance interactive runner\n")
    sys.stderr.write("  URL:        %s\n" % url)
    sys.stderr.write("  pytest cmd: %s\n" % " ".join(pytest_cmd))
    sys.stderr.write("  state dir:  %s\n" % STATE_DIR)
    sys.stderr.write("  paho-mqtt:  %s\n" % ("available" if HAVE_PAHO else "NOT available (EV-BSP LED disabled)"))
    sys.stderr.write("=" * 68 + "\n")
    sys.stderr.flush()

    def _shutdown(*_a):
        stop_evt.set()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    try:
        httpd.serve_forever(poll_interval=0.5)
    finally:
        stop_evt.set()
        httpd.server_close()


if __name__ == "__main__":
    main()
