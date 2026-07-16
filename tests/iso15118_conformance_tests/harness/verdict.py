# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
Conformance verdict primitives shared across the harness.

Kept dependency-light (no raw-socket / MQTT / ProbeModule imports) so both
``harness/test_ev.py`` and ``harness/operator.py`` can import it without an
import cycle: operator.py raises ``PreconditionInconclusive`` and test_ev.py
re-exports it, so the TC files keep their historical import path
(``from harness.test_ev import PreconditionInconclusive``).
"""


class PreconditionInconclusive(Exception):
    """A GoodCase/precondition phase failed or saw invalid traffic.

    Maps the ATS's parameterized verdict: behavior functions invoked from a
    precondition chain set `inconc`, not `fail`, on such events. pytest has no
    inconclusive outcome, so this surfaces as a test ERROR whose message makes
    the INCONCLUSIVE nature explicit (never a PASS, distinguishable from a
    genuine behavior FAIL). The report generator (and the live event log)
    both map a failed/error longrepr containing ``"INCONCLUSIVE ("`` to the
    INCONCLUSIVE verdict."""
