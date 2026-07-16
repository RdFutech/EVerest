# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
Operator-in-the-loop prompt for HW-mode conformance runs.

Some preconditions cannot be automated against a black-box DUT -- most
notably starting an authorization at the station (``--dut-auth=operator``).
``prompt_operator`` surfaces such a step to the web UI as a ``prompt`` event
on the live event stream and blocks the test until the operator answers by
writing an answer file (the web server's POST /api/prompt handler), then maps
the answer to a verdict:

  - ``continue`` -> return normally (the operator performed the action);
  - ``abort`` or a timeout -> ``PreconditionInconclusive`` (the ATS ``inconc``
    verdict: the objective could not be established, never a PASS or FAIL).

With no event log configured there is no channel to reach an operator, so the
prompt is inconclusive by construction (this also guards a stray operator-auth
selection under a plain SIL run).
"""

import logging
import os
import threading
import time
from pathlib import Path

from . import event_log
from .verdict import PreconditionInconclusive

logger = logging.getLogger(__name__)

# Monotonic per-process prompt counter -> stable, filesystem-safe prompt ids
# (prompt-1.answer, prompt-2.answer, ...). The suite runs serially, but guard
# it anyway.
_counter_lock = threading.Lock()
_counter = 0

# How often to poll for the answer file.
_POLL_INTERVAL_S = 0.25


def _next_id() -> str:
    global _counter
    with _counter_lock:
        _counter += 1
        return str(_counter)


def prompt_operator(text: str, timeout_s: float = 300.0) -> None:
    """Ask the human operator to perform ``text`` at the DUT and wait.

    Returns None on ``continue``; raises PreconditionInconclusive on ``abort``,
    timeout, or when no event log (hence no UI) is configured."""
    log_path = os.environ.get("CONFORMANCE_EVENT_LOG")
    if not log_path:
        raise PreconditionInconclusive(
            f"INCONCLUSIVE (operator prompt): {text!r} requires the "
            "interactive event log (no CONFORMANCE_EVENT_LOG configured)")

    prompt_id = _next_id()
    answer_file = Path(log_path).resolve().parent / f"prompt-{prompt_id}.answer"
    # A stale answer from a previous run of the same id would be read as an
    # instant reply -- clear it first.
    try:
        answer_file.unlink()
    except FileNotFoundError:
        pass

    if not event_log.emit_event({
            "event": "prompt", "id": prompt_id,
            "text": text, "timeout_s": timeout_s}):
        raise PreconditionInconclusive(
            f"INCONCLUSIVE (operator prompt): {text!r} could not be delivered "
            "(no active event log writer)")
    logger.info("OPERATOR PROMPT [%s]: %s", prompt_id, text)

    answer = _await_answer(answer_file, timeout_s)
    event_log.emit_event({
        "event": "prompt_answered", "id": prompt_id, "answer": answer})

    if answer == "continue":
        logger.info("operator prompt [%s] answered: continue", prompt_id)
        return
    if answer == "timeout":
        raise PreconditionInconclusive(
            f"INCONCLUSIVE (operator prompt): no answer within {timeout_s:.0f}s "
            f"-- {text!r}")
    raise PreconditionInconclusive(
        f"INCONCLUSIVE (operator prompt): aborted by operator -- {text!r}")


def _await_answer(answer_file: Path, timeout_s: float) -> str:
    """Poll for the answer file; return the answer ("continue"/"abort"/...) or
    "timeout" if none appears in time."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            raw = answer_file.read_text(encoding="utf-8").strip()
        except (FileNotFoundError, OSError):
            raw = ""
        if raw:
            try:
                answer_file.unlink()
            except OSError:
                pass
            return raw.lower()
        time.sleep(_POLL_INTERVAL_S)
    return "timeout"
