# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
Live event-log pytest plugin for the ISO 15118 conformance suite.

Emits a newline-delimited JSON event stream (``events.jsonl``) that the
interactive web UI tails for live progress, console output and operator
prompts. Enabled only when ``--event-log <path>`` is passed; a plain
``run.sh`` invocation never constructs it, so SIL behaviour is unchanged.

events.jsonl schema (every event carries ``ts`` = epoch float; FIXED CONTRACT
with the web layer -- do not rename fields):

    {"event":"run_start","mode","transfer_mode","auth","argv":[...]}
    {"event":"collection","tests":[{"nodeid","tc_id","group","modes":[...],
                                     "title","family","slow"}]}
    {"event":"test_start","nodeid","tc_id"}
    {"event":"log","nodeid","level","line"}
    {"event":"phase","nodeid","when","outcome"}
    {"event":"test_end","nodeid","outcome":"passed|failed|skipped|xfailed|
              xpassed|inconclusive","duration","longrepr"(<=4k)}
    {"event":"prompt","id","text","timeout_s"}          (harness.operator)
    {"event":"prompt_answered","id","answer"}           (harness.operator)
    {"event":"run_end","exitstatus"}

``collection.tests[*]``: ``group`` = procedure token from the TC id
(e.g. CmSlacParm); ``modes`` derived from the transfer-mode token
(CMN -> ["ac","dc"], AC -> ["ac"], DC -> ["dc"]); ``title`` = objective /
first docstring body line; ``family`` = "slac" (SLAC groups) or "v2g".
"""

import inspect
import json
import logging
import re
import threading
import time

logger = logging.getLogger(__name__)

# longrepr cap in test_end (bytes/chars) -- keep the event stream bounded.
_LONGREPR_MAX = 4000

# First docstring line of a conformance test: "<TC id>." (mirrors conftest).
_TC_ID_DOC_RE = re.compile(r"^(TC_[A-Za-z0-9_]+)\.")

# TC id = TC_<SECC>_<MODE>_<VTB>_<Group>_<NNN>; MODE is the second field.
_TC_RE = re.compile(r"^TC_[A-Z0-9]+_(?P<mode>[A-Z]+)_[A-Z0-9]+_"
                    r"(?P<group>.+?)_(?P<num>\d+)$")

# SLAC (ISO 15118-5) procedure groups; anything else is a -2 message-level TC.
_SLAC_GROUPS = {
    "CmSlacParm", "AttenuationCharacterization", "CmValidate",
    "CmSlacMatch", "PLCLinkStatus", "CmAmpMap",
}

_MODE_MAP = {
    "CMN": ["ac", "dc"],
    "AC": ["ac"],
    "DC": ["dc"],
}


# ---------------------------------------------------------------------------
# Thread-safe JSON-lines writer + a module-level active-writer handle so
# harness.operator can emit prompt/prompt_answered events into the same file.
# ---------------------------------------------------------------------------
class EventLogWriter:
    """Append JSON events (one per line, flushed) to ``path``, thread-safely."""

    def __init__(self, path):
        self._lock = threading.Lock()
        # line-buffered append; the tailer on the web side is partial-line safe.
        self._fh = open(path, "a", encoding="utf-8", buffering=1)

    def emit(self, event: dict):
        payload = {"ts": time.time()}
        payload.update(event)
        line = json.dumps(payload, default=str)
        with self._lock:
            self._fh.write(line + "\n")
            self._fh.flush()

    def close(self):
        with self._lock:
            try:
                self._fh.close()
            except Exception:  # best-effort
                pass


_ACTIVE_WRITER = None


def set_active_writer(writer):
    global _ACTIVE_WRITER
    _ACTIVE_WRITER = writer


def emit_event(event: dict) -> bool:
    """Emit an event through the active writer (used by harness.operator).
    Returns True if an event log is active, False otherwise."""
    writer = _ACTIVE_WRITER
    if writer is None:
        return False
    writer.emit(event)
    return True


# ---------------------------------------------------------------------------
# collection metadata derivation
# ---------------------------------------------------------------------------
def _tc_id_for(item) -> str:
    """The TC id for a collected item: first the docstring "<TC id>." line,
    else reconstructed from the snake-case function name."""
    func = getattr(item, "function", None)
    doc = inspect.getdoc(func) if func is not None else None
    if doc:
        m = _TC_ID_DOC_RE.match(doc.strip().splitlines()[0])
        if m:
            return m.group(1)
    return _tc_id_from_nodeid(item.nodeid)


_NODEID_TC_RE = re.compile(
    r"^test_tc_([a-z0-9]+)_([a-z0-9]+)_([a-z0-9]+)_(.+)_(\d+)$")
_GROUPS_BY_FLAT = {g.lower(): g for g in _SLAC_GROUPS}


def _tc_id_from_nodeid(nodeid: str) -> str:
    """Fallback TC id from the canonical test-function name (SLAC groups only,
    matching report.generate_report.derive_tc_id_from_nodeid)."""
    name = nodeid.rsplit("::", 1)[-1].split("[", 1)[0]
    m = _NODEID_TC_RE.match(name)
    if not m:
        return ""
    group = _GROUPS_BY_FLAT.get(m.group(4).replace("_", ""))
    if not group:
        return ""
    return (f"TC_{m.group(1).upper()}_{m.group(2).upper()}_"
            f"{m.group(3).upper()}_{group}_{m.group(5)}")


def _title_for(item) -> str:
    """Objective / first docstring body line (the TC id line stripped)."""
    func = getattr(item, "function", None)
    doc = inspect.getdoc(func) if func is not None else None
    if not doc:
        return ""
    body = doc.strip().splitlines()[1:]
    text = " ".join(line.strip() for line in body if line.strip())
    text = re.sub(r"\s+", " ", text).strip()
    # Drop the recurring "Test objective:" lead-in for a cleaner UI title.
    return re.sub(r"^Test objective:\s*", "", text)


def _test_meta(item) -> dict:
    tc_id = _tc_id_for(item)
    group = ""
    modes = []
    m = _TC_RE.match(tc_id) if tc_id else None
    if m:
        group = m.group("group")
        modes = _MODE_MAP.get(m.group("mode"), [])
    family = "slac" if group in _SLAC_GROUPS else "v2g"
    return {
        "nodeid": item.nodeid,
        "tc_id": tc_id,
        "group": group,
        "modes": modes,
        "title": _title_for(item),
        "family": family,
        "slow": item.get_closest_marker("slow") is not None,
    }


# ---------------------------------------------------------------------------
# per-test root-logger handler -> {"event":"log", ...}
# ---------------------------------------------------------------------------
class _EventLogHandler(logging.Handler):
    """Forward log records (>= INFO) of the currently-running test to the event
    stream. Attached at logstart, detached at logfinish -- the suite runs
    strictly serially, so exactly one nodeid is live at a time."""

    def __init__(self, writer: EventLogWriter, nodeid: str):
        super().__init__(level=logging.INFO)
        self._writer = writer
        self._nodeid = nodeid

    def emit(self, record):
        try:
            line = record.getMessage()
        except Exception:  # pragma: no cover - defensive formatting guard
            return
        self._writer.emit({
            "event": "log",
            "nodeid": self._nodeid,
            "level": record.levelname,
            "line": line,
        })


# ---------------------------------------------------------------------------
# the pytest plugin
# ---------------------------------------------------------------------------
class EventLogPlugin:
    """Registered from conftest.pytest_configure iff --event-log is set."""

    def __init__(self, config, path):
        self._config = config
        self._writer = EventLogWriter(path)
        set_active_writer(self._writer)
        self._meta = {}          # nodeid -> collection metadata dict
        self._handler = None     # active per-test log handler
        self._ended = set()      # nodeids already given a test_end

    # -- run lifecycle -----------------------------------------------------
    def pytest_sessionstart(self, session):
        opt = self._config.option
        self._writer.emit({
            "event": "run_start",
            "mode": getattr(opt, "conformance_mode", None),
            "transfer_mode": getattr(opt, "dut_transfer_mode", None),
            "auth": getattr(opt, "dut_auth", None),
            "argv": list(self._config.invocation_params.args),
        })

    def pytest_collection_finish(self, session):
        tests = []
        for item in session.items:
            meta = _test_meta(item)
            self._meta[item.nodeid] = meta
            tests.append(meta)
        self._writer.emit({"event": "collection", "tests": tests})

    def pytest_sessionfinish(self, session, exitstatus):
        self._writer.emit({
            "event": "run_end",
            "exitstatus": int(exitstatus),
        })
        set_active_writer(None)
        self._writer.close()

    # -- per-test log capture ---------------------------------------------
    def pytest_runtest_logstart(self, nodeid, location):
        self._ended.discard(nodeid)
        meta = self._meta.get(nodeid, {})
        self._writer.emit({
            "event": "test_start",
            "nodeid": nodeid,
            "tc_id": meta.get("tc_id", ""),
        })
        self._handler = _EventLogHandler(self._writer, nodeid)
        logging.getLogger().addHandler(self._handler)

    def pytest_runtest_logfinish(self, nodeid, location):
        if self._handler is not None:
            logging.getLogger().removeHandler(self._handler)
            self._handler = None

    # -- per-phase / verdict ----------------------------------------------
    def pytest_runtest_logreport(self, report):
        self._writer.emit({
            "event": "phase",
            "nodeid": report.nodeid,
            "when": report.when,
            "outcome": report.outcome,
        })
        outcome = self._end_outcome(report)
        if outcome is None or report.nodeid in self._ended:
            return
        self._ended.add(report.nodeid)
        longrepr = ""
        if report.longrepr is not None:
            longrepr = str(report.longrepr)[:_LONGREPR_MAX]
        self._writer.emit({
            "event": "test_end",
            "nodeid": report.nodeid,
            "outcome": outcome,
            "duration": float(getattr(report, "duration", 0.0) or 0.0),
            "longrepr": longrepr,
        })

    @staticmethod
    def _end_outcome(report):
        """Final conformance outcome for a report, or None if this phase does
        not conclude the test. Mirrors pytest-json-report's collapsing and the
        report generator's INCONCLUSIVE rule (a failed/error longrepr carrying
        "INCONCLUSIVE (" -> "inconclusive"); "error" is folded into "failed" so
        the outcome stays within the fixed schema set."""
        when = report.when
        if when == "call":
            if hasattr(report, "wasxfail"):
                outcome = "xpassed" if report.passed else "xfailed"
            elif report.passed:
                outcome = "passed"
            elif report.skipped:
                outcome = "skipped"
            else:
                outcome = "failed"
        elif when == "setup":
            # A passed setup just waits for the call phase.
            if report.skipped:
                outcome = "xfailed" if hasattr(report, "wasxfail") else "skipped"
            elif report.failed:
                outcome = "failed"   # setup error -> FAIL (never green)
            else:
                return None
        elif when == "teardown":
            # Only a teardown *crash* concludes anything the call phase didn't.
            if report.failed:
                outcome = "failed"
            else:
                return None
        else:
            return None

        if outcome == "failed" and "INCONCLUSIVE (" in (str(report.longrepr) or ""):
            outcome = "inconclusive"
        return outcome
