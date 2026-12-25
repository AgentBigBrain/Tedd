"""Transient graph for one bounded capture through the shared normalizer."""

from __future__ import annotations


class CaptureSlice(dict[str, object]):
    """Carry per-item evidence alongside the graph, outside its serialized journal."""

    def __init__(self, graph: dict[str, object]) -> None:
        super().__init__(graph)
        self.input_basis: dict[str, str] = {}
