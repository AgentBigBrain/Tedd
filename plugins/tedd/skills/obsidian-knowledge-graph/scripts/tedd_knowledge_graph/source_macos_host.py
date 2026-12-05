"""Qualification gate for native source workers on macOS.

Darwin can reject RLIMIT_AS below the interpreter's existing Mach mappings.
Adding that startup size to the budget would bound additional mappings, not the
documented total worker/helper memory. RLIMIT_RSS aliases RLIMIT_AS, and a zero
RLIMIT_CORE does not establish suppression of macOS crash diagnostics.

Until an execution boundary enforces both contracts, refuse before reading input
or launching a native helper. Do not probe privileged APIs, alter system crash
policy, or silently replace this gate with a weaker memory/privacy contract.
The separately configured isolated reader handles its supported operations
outside this native worker path.
"""

from __future__ import annotations

import sys
from typing import Literal

from .source_contracts import SourceArchiveError


class MacOSWorkerUnavailable(SourceArchiveError):
    """A fixed, content-free capability diagnostic, never a parser rejection."""

    reason: Literal["macos_worker_boundary_unqualified"] = "macos_worker_boundary_unqualified"

    def __init__(self) -> None:
        super().__init__("capability_unavailable")

    def response(self) -> dict[str, object]:
        """Return the public capability status and reason for the unqualified worker boundary."""
        return {"status": self.code, "reason": self.reason}


def require_worker_boundary() -> None:
    """Raise MacOSWorkerUnavailable for the native worker path on macOS."""
    if sys.platform == "darwin":
        raise MacOSWorkerUnavailable()
