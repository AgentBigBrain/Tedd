"""Build literal ranked and subscription FTS5 queries for the existing unicode61 index."""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from bisect import bisect_left
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from itertools import chain

MAX_SCOPED_SEARCH_CHARS = 2_000
# The FTS label is unindexed. A hit belongs to the canonical row only when
# the indexed document in that row's slot is still its complete projection.
INDEX_DOCUMENT_MATCH = (
    "records_fts.collection=r.collection AND records_fts.search_text=r.search_text"
)
_MAX_UNPROBED_FOLD_ALTERNATIVES = 4
_MAX_FOLD_PROBES = 512
_MAX_FOLD_SPELLINGS = 64
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def _multi_letter_folds() -> dict[str, list[tuple[str, str]]]:
    """Group single-character spellings by the first letter of their query token."""
    by_initial: dict[str, list[tuple[str, str]]] = {}
    # All alphanumeric multi-character case folds in the supported Unicode
    # databases occur below U+2000 or in Alphabetic Presentation Forms.
    for point in chain(range(0x2000), range(0xFB00, 0xFB18)):
        character = chr(point)
        folded = character.casefold()
        if len(folded) > 1 and folded.isalnum() and character == character.lower():
            by_initial.setdefault(folded[0], []).append((folded, character))
    return by_initial


_FOLDS_BY_INITIAL = _multi_letter_folds()


@dataclass
class _FoldBudget:
    """Remaining optional prefix checks and extra spellings for the entire query."""

    probes: int
    spellings: int


def _literal_words(text: str) -> Iterator[str]:
    """Keep combining marks with their base and preserve literal phrase punctuation."""
    start: int | None = None
    for index, character in enumerate(text):
        if character.isalnum() or character == "_":
            if start is None:
                start = index
        elif (
            start is not None
            and character not in ".:-"
            and not unicodedata.category(character).startswith("M")
        ):
            yield text[start:index]
            start = None
    if start is not None:
        yield text[start:]


def _scoped_words(query: str, normalize: Callable[[object], str]) -> Iterator[str]:
    """Reject malformed or quoted prefixes before building any MATCH expression."""
    quote: str | None = None
    for word in query.split():
        if "*" in word:
            if quote is not None or re.fullmatch(r"[a-z0-9]{4,}\*", normalize(word)) is None:
                raise ValueError(
                    "A search prefix must be an unquoted word of at least four ASCII letters or digits followed by one star"
                )
            yield word
        else:
            yield from _literal_words(word)
        # Quotes remain ordinary literal punctuation, but cannot enclose a
        # prefix or let a partially quoted phrase widen its search silently.
        for index, character in enumerate(word):
            if character in {"'", '"'}:
                # Apostrophes inside or after words are literal punctuation,
                # not the start/end of a single-quoted phrase.
                if quote is None and (character == '"' or index == 0):
                    quote = character
                elif character == quote and (character == '"' or index == len(word) - 1):
                    quote = None


def _extra_spellings(
    term: str,
    native: set[str],
    budget: _FoldBudget,
    prefix_exists: Callable[[str], bool],
    *,
    allow_probes: bool,
) -> list[str]:
    """Generate folded alternatives, discarding partial guesses when either budget runs out."""
    if not budget.spellings:
        return []
    prefix = term.endswith("*")
    literal = term[1:-2] if prefix else term[1:-1]
    alternatives: dict[int, list[tuple[str, int]]] = {}
    count = 0
    for position, character in enumerate(literal):
        for folded, spelling in _FOLDS_BY_INITIAL.get(character, ()):
            end = position + len(folded)
            # A prefix may end inside a fold, e.g. "stras*" at the ß in "Straße".
            if literal.startswith(folded, position) or (
                prefix and end > len(literal) and folded.startswith(literal[position:])
            ):
                count += 1
                if not allow_probes and count > _MAX_UNPROBED_FOLD_ALTERNATIVES:
                    return []
                alternatives.setdefault(position, []).append((spelling, end))
    if not alternatives:
        return []
    positions = list(alternatives)
    pending = [("", 0)]
    extra: list[str] = []
    while pending:
        head, start = pending.pop()
        next_position = bisect_left(positions, start)
        if next_position == len(positions):
            candidate = f'"{head}{literal[start:]}"' + ("*" if prefix else "")
            if candidate not in native:
                if not budget.spellings:
                    return []
                budget.spellings -= 1
                extra.append(candidate)
            continue
        position = positions[next_position]
        head += literal[start:position]
        for extension, end in [(literal[position], position + 1), *alternatives[position]]:
            candidate = head + extension
            if count > _MAX_UNPROBED_FOLD_ALTERNATIVES:
                if not budget.probes:
                    return []
                budget.probes -= 1
                if not prefix_exists(f'"{candidate}"*'):
                    continue
            pending.append((candidate, end))
    return extra


def _query_terms(
    query: str, normalize: Callable[[object], str], *, scoped: bool
) -> list[tuple[str, set[str]]]:
    """Group scoped spellings by normalized term; retain ranked occurrences for BM25."""
    words = _scoped_words(query, normalize) if scoped else _literal_words(query)
    distinct: dict[str, set[str]] = {}
    ranked: list[tuple[str, set[str]]] = []
    for word in words:
        prefix = word.endswith("*")
        raw = word[:-1] if prefix else word
        folded = normalize(raw)
        suffix = '"*' if prefix else '"'
        term = f'"{folded}{suffix}'
        # unicode61 already ignores ASCII case. Preserve every other as-typed character.
        original = f'"{raw.translate(_ASCII_LOWER)}{suffix}'
        if scoped:
            distinct.setdefault(term, {term}).add(original)
        elif len(folded) >= 2:
            ranked.append((term, {term, original}))
            if len(ranked) == 32:
                break
    if scoped and not 1 <= len(distinct) <= 32:
        raise ValueError("Search query must contain 1 to 32 terms")
    return list(distinct.items()) if scoped else ranked


def compile_query(
    connection: sqlite3.Connection,
    query: str,
    normalize: Callable[[object], str],
    eligibility_sql: str,
    parameters: Sequence[object],
    *,
    scoped: bool,
    collection_scope: bool = False,
) -> list[tuple[str, str]]:
    """Pair each logical term with its MATCH expression, using eligible records for probes.

    Scoped terms are distinct. Ranked lookup retains repeated terms for BM25.
    Both always include the as-typed and normalized literals, even after the
    shared optional expansion budget runs out.
    """

    # A collection index can restart MATCH for every row, even in a union
    # or with a subject filter. Keep record-only lookups free to seek by ID.
    join = "CROSS JOIN" if collection_scope else "JOIN"

    def prefix_exists(prefix: str) -> bool:
        return (
            connection.execute(
                f"SELECT 1 FROM records_fts {join} records r ON r.rowid=records_fts.rowid "
                f"AND {INDEX_DOCUMENT_MATCH} "
                f"{eligibility_sql} AND records_fts MATCH ? LIMIT 1",
                (*parameters, prefix),
            ).fetchone()
            is not None
        )

    budget = _FoldBudget(_MAX_FOLD_PROBES, _MAX_FOLD_SPELLINGS)
    expressions: list[tuple[str, str]] = []
    for term, native in _query_terms(query, normalize, scoped=scoped):
        extra = _extra_spellings(
            term,
            native,
            budget,
            prefix_exists,
            allow_probes=scoped or len(term) - 2 <= MAX_SCOPED_SEARCH_CHARS,
        )
        spellings = [*sorted(native), *extra]
        expression = spellings[0] if len(spellings) == 1 else "(" + " OR ".join(spellings) + ")"
        expressions.append((term, expression))
    return expressions
