"""Read-only review kernels: current state, waiting work, and notes to fold.

Every function receives the caller's subscription predicate, written against
the ``r`` (records) and ``h`` (current revision header) aliases, together with
its bound parameters.  Scope and privacy filters run before any limit or
count, so a record outside the subscription, or a sensitive one, can neither
appear nor change a total.

The storage facade owns the connection and the read snapshot.  This module
performs no writes, starts no transactions, and takes the current time as an
argument.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from typing import TypeAlias, TypedDict, cast

from .v4_claim_dates import CONFIRMING_TIERS, instant
from .v4_queries import ACCEPTED_COMMITMENT, CONTEXT_DECISION, DECISION_HORIZON, DISPLAY_NAME_TIER
from .v4_review_answers import StoredRecord

JsonScalar: TypeAlias = None | bool | int | float | str
JsonValue: TypeAlias = JsonScalar | list["JsonValue"] | dict[str, "JsonValue"]
JsonObject: TypeAlias = dict[str, JsonValue]

CURRENT_STATE_LABEL = "current claims, with dates"
CURRENT_STATE_ITEMS = 12
MAX_QUEUE_ITEMS = 50
MAX_FOLD_ITEMS = 50
MAX_FOLD_FAMILIES = 50
MAX_SCOPED_RECORDS = 100
DEFAULT_AGE_DAYS = 30
MAX_AGE_DAYS = 36_500

_VISIBLE = "r.sensitive=0 AND COALESCE(r.lifecycle,'') NOT IN ('redacted','tombstoned')"
_CURRENT_JOIN = (
    "JOIN record_revision_headers h ON h.record_id=r.record_id AND h.revision=r.current_revision "
    "JOIN record_revision_payloads p ON p.record_id=r.record_id AND p.revision=r.current_revision"
)
# Bound parameters: one for the undated-loop age threshold.
_OVERDUE = "((checkpoint IS NOT NULL AND elapsed>0) OR (checkpoint IS NULL AND elapsed>?))"
_PROPOSED = (
    "(json_extract(p.payload_json,'$.authority_state')='candidate' "
    "OR json_extract(p.payload_json,'$.status') IN ('proposed','candidate'))"
)
# Bound parameters: one for the current time.
_PROPOSAL_AGE = (
    "julianday(?) - julianday(COALESCE(json_extract(p.payload_json,'$.decided_at'),"
    "json_extract(p.payload_json,'$.first_observed_at')))"
)


class _SubjectLabels(TypedDict, total=False):
    subject_labels: list[dict[str, str]]


class CurrentClaim(_SubjectLabels):
    """One current claim; stored values keep their saved JSON types."""

    id: str
    revision: int
    surface_ref: JsonValue
    subject_refs: JsonValue
    family: JsonValue
    key: JsonValue
    value: JsonValue
    valid_from: JsonValue
    valid_to: JsonValue
    last_confirmed_at: JsonValue
    time_basis: str
    basis: str
    source_tier: JsonValue
    lifecycle: JsonValue
    effective_conflict: bool
    cited_observations: int


class CurrentState(TypedDict):
    """Dated fact sheet of the current claims that one subscription may read.

    ``truncated`` is true when more claims qualify than ``items`` holds.
    ``omitted`` is false in the value that ``current_state`` returns.
    """

    label: str
    items: list[CurrentClaim]
    truncated: bool
    omitted: bool


class CommitmentCounts(TypedDict):
    unfinished: int
    overdue: int
    unassigned: int
    agent_owned: int
    named_owner: int


class ProposalCounts(TypedDict):
    undecided: int
    older_than_days: int
    older: int


class NoteCounts(TypedDict):
    unfolded: int


class WaitingSummary(TypedDict):
    """Exact counts of unfinished commitments, undecided proposals and unfolded notes."""

    commitments: CommitmentCounts
    proposals: ProposalCounts
    notes: NoteCounts


class Commitment(TypedDict):
    id: str
    title: JsonValue
    status: JsonValue
    source_tier: JsonValue
    authority_state: JsonValue
    owner_refs: JsonValue
    owner_kind: str
    next_action: JsonValue
    checkpoint_at: JsonValue
    overdue: bool
    days_overdue: int | None


class Proposal(TypedDict):
    id: str
    title: JsonValue
    status: JsonValue
    requested_status: JsonValue
    source_tier: JsonValue
    authority_state: JsonValue
    decided_at: JsonValue
    age_days: int


class SubjectNotes(TypedDict):
    subject_id: str
    unfolded: int


class CommitmentSection(TypedDict):
    items: list[Commitment]
    truncated: bool


class ProposalSection(TypedDict):
    items: list[Proposal]
    truncated: bool


class SubjectNotesSection(TypedDict):
    items: list[SubjectNotes]
    truncated: bool


class ReviewQueue(TypedDict):
    """What waits on a person in one subscription: totals and three capped sections.

    ``summary`` holds exact totals. ``commitments``, ``proposals`` and ``notes``
    each hold a limited list of items and a ``truncated`` flag.
    """

    subscription_id: str
    summary: WaitingSummary
    commitments: CommitmentSection
    proposals: ProposalSection
    notes: SubjectNotesSection


class FoldNote(TypedDict):
    id: str
    family: JsonValue
    key: JsonValue
    value: JsonValue
    observed_at: JsonValue
    source_tier: JsonValue
    entity_refs: JsonValue


class FamilyCount(TypedDict):
    family: str
    notes: int


class FamilySection(TypedDict):
    items: list[FamilyCount]
    truncated: bool


class FoldNoteSection(TypedDict):
    items: list[FoldNote]
    truncated: bool


class SlotSection(TypedDict):
    items: list[CurrentClaim]
    truncated: bool


class FoldCandidates(TypedDict):
    """Unfolded notes of one subscription beside the claim slots that could take them.

    ``subject_id`` and ``family`` repeat the filters that were applied.
    ``unfolded`` and ``families`` cover every unfolded note for the subject,
    before the family filter and the note limit.
    """

    subscription_id: str
    subject_id: str | None
    family: str | None
    unfolded: int
    families: FamilySection
    notes: FoldNoteSection
    slots: SlotSection


def _payload(value: object) -> JsonObject:
    """Decode a stored payload; canonical validation guarantees an object."""

    decoded = cast(JsonValue, json.loads(str(value)))
    if not isinstance(decoded, dict):
        raise ValueError("Stored record payload must be an object")
    return decoded


def _bounded(value: int, maximum: int, label: str) -> int:
    """Accept integers from one through the maximum, raising ValueError for other values."""
    # An exact type check keeps a JSON boolean from passing as a count.
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f"{label} is outside its supported range")
    return value


def _unfinished_loops(predicate: str) -> str:
    """Select visible unfinished loops in scope.

    Bound parameters, in order: the current time, then the predicate's own.
    """

    return f"""
        SELECT r.record_id,p.payload_json,({ACCEPTED_COMMITMENT}) AS accepted,
               json_extract(p.payload_json,'$.checkpoint_at') AS checkpoint,
               julianday(?) - julianday(COALESCE(
                   json_extract(p.payload_json,'$.checkpoint_at'),
                   json_extract(p.payload_json,'$.first_observed_at'))) AS elapsed,
               (SELECT COUNT(*) FROM revision_refs o
                 WHERE o.record_id=r.record_id AND o.revision=r.current_revision
                   AND o.ref_kind='owner') AS owners,
               (SELECT COUNT(*) FROM revision_refs o
                  JOIN records e ON e.record_id=o.target_record_id
                  JOIN record_revision_payloads ep
                    ON ep.record_id=e.record_id AND ep.revision=e.current_revision
                 WHERE o.record_id=r.record_id AND o.revision=r.current_revision
                   AND o.ref_kind='owner' AND e.collection='entities'
                   AND json_extract(ep.payload_json,'$.type')='agent') AS agent_owners
        FROM records r {_CURRENT_JOIN}
        WHERE ({predicate}) AND r.collection='open_loops' AND {_VISIBLE}
          AND json_extract(p.payload_json,'$.status') IN ('open','candidate')
    """


def _last_confirmed(connection: sqlite3.Connection, record_id: str, revision: int) -> str | None:
    """Latest observation time among a claim's validated evidence sources."""

    placeholders = ",".join("?" for _ in CONFIRMING_TIERS)
    rows = connection.execute(
        f"""
        SELECT json_extract(sp.payload_json,'$.observed_at')
        FROM revision_refs e
        JOIN records s ON s.record_id=e.target_record_id AND s.collection='sources'
        JOIN record_revision_payloads sp
          ON sp.record_id=s.record_id AND sp.revision=s.current_revision
        WHERE e.record_id=? AND e.revision=? AND e.ref_kind='evidence'
          AND s.source_tier IN ({placeholders})
        """,
        [record_id, revision, *CONFIRMING_TIERS],
    ).fetchall()
    instants = [at for row in rows if (at := instant(row[0])) is not None]
    if not instants:
        return None
    return max(instants).isoformat()


def _ranked_claims(
    connection: sqlite3.Connection,
    eligible: str,
    parameters: Sequence[object],
    subject_ids: Sequence[str],
    all_subjects: bool,
    limit: int,
) -> list[sqlite3.Row]:
    """Merge bounded runs in the collection/lifecycle index's recency order.

    A row outside the first page of its own priority and lifecycle cannot
    enter the combined page. Only look for indirect mentions if space remains.
    """
    query = f"""
        SELECT r.record_id,r.current_revision,r.last_watermark,p.payload_json,
               sr.record_id AS surface_id,sp.payload_json AS surface_json
        FROM records r {eligible}
          AND r.lifecycle=?
          AND (? OR EXISTS (
              SELECT 1 FROM json_each(sp.payload_json,'$.subject_refs') s
              WHERE s.value IN (SELECT value FROM json_each(?))))=?
        ORDER BY r.last_watermark DESC,r.record_id
        LIMIT ?
    """
    subjects = json.dumps(list(subject_ids))
    page: list[sqlite3.Row] = []
    for direct in (True, False):
        remaining = limit - len(page)
        rows: list[sqlite3.Row] = []
        for lifecycle in ("current", "conflicting", "superseded"):
            rows.extend(
                connection.execute(
                    query, [*parameters, lifecycle, all_subjects, subjects, direct, remaining]
                )
            )
        rows.sort(key=lambda row: (-row["last_watermark"], row["record_id"]))
        page.extend(rows[:remaining])
        if len(page) == limit or all_subjects:
            break
    return page


def _disputed_surfaces(
    connection: sqlite3.Connection,
    eligible: str,
    parameters: Sequence[object],
    page: Sequence[sqlite3.Row],
) -> set[str]:
    """Check all permitted current revisions on the returned surfaces, even off-page."""
    if not page:
        return set()
    surfaces = sorted({row["surface_id"] for row in page})
    slots = ",".join("?" for _ in surfaces)
    # Start at the indexed surface references, not a second scan of all claims.
    rows = connection.execute(
        f"""
        SELECT ref.target_record_id
        FROM revision_refs ref CROSS JOIN records r {eligible}
          AND ref.target_record_id IN ({slots}) AND ref.ref_kind='surface'
          AND ref.record_id=r.record_id AND ref.revision=r.current_revision
          AND ref.target_record_id=sr.record_id
        GROUP BY ref.target_record_id HAVING COUNT(*) > 1
        """,
        [*parameters, *surfaces],
    )
    return {row[0] for row in rows}


def _current_claims(
    connection: sqlite3.Connection,
    predicate: str,
    parameters: Sequence[object],
    *,
    subject_ids: Sequence[str],
    all_subjects: bool,
    only_subject: str | None,
    limit: int,
) -> tuple[list[CurrentClaim], bool]:
    """Read current non-preference claims, approved subjects first, newest first."""

    subject_filter = ""
    subject_parameters: list[object] = []
    if only_subject is not None:
        subject_filter = (
            "AND EXISTS (SELECT 1 FROM json_each(sp.payload_json,'$.subject_refs') only_s "
            "WHERE only_s.value=?)"
        )
        subject_parameters.append(only_subject)
    eligible = f"""
        {_CURRENT_JOIN}
        JOIN records sr ON sr.record_id=json_extract(p.payload_json,'$.surface_ref')
        JOIN record_revision_payloads sp
          ON sp.record_id=sr.record_id AND sp.revision=sr.current_revision
        WHERE ({predicate}) AND r.collection='claims' AND r.sensitive=0
          AND COALESCE(json_extract(p.payload_json,'$.family'),'')<>'preference'
          AND tedd_claim_period(r.lifecycle,json_extract(p.payload_json,'$.active'),r.source_tier,
                 json_extract(p.payload_json,'$.valid_from'),json_extract(p.payload_json,'$.valid_to'))='effective'
          AND sr.collection='claim_surfaces' AND sr.sensitive=0 AND sr.lifecycle='active'
          {subject_filter}
    """
    values = [*parameters, *subject_parameters]
    rows = _ranked_claims(connection, eligible, values, subject_ids, all_subjects, limit + 1)
    disputed = _disputed_surfaces(connection, eligible, values, rows[:limit])
    items: list[CurrentClaim] = []
    for row in rows[:limit]:
        record_id = str(row["record_id"])
        revision = int(row["current_revision"])
        payload = _payload(row["payload_json"])
        surface = _payload(row["surface_json"])
        cited = payload.get("observation_refs")
        lifecycle = payload.get("lifecycle")
        confirmed = _last_confirmed(connection, record_id, revision)
        items.append(
            {
                "id": record_id,
                "revision": revision,
                "surface_ref": payload.get("surface_ref"),
                "subject_refs": surface.get("subject_refs", []),
                "family": payload.get("family"),
                "key": payload.get("key"),
                "value": payload.get("value"),
                "valid_from": payload.get("valid_from"),
                "valid_to": payload.get("valid_to"),
                "last_confirmed_at": confirmed or payload.get("asserted_at"),
                "time_basis": "observed_at" if confirmed else "asserted_at",
                "basis": "dated_assertion",
                "source_tier": payload.get("source_tier"),
                "lifecycle": lifecycle,
                "effective_conflict": lifecycle == "conflicting" or row["surface_id"] in disputed,
                "cited_observations": len(cited) if isinstance(cited, list) else 0,
            }
        )
    return items, len(rows) > limit


def _label_claims(
    connection: sqlite3.Connection,
    items: list[CurrentClaim],
    predicate: str,
    parameters: Sequence[object],
) -> None:
    """Label only directly readable subjects with a supported current name."""
    refs: list[list[str]] = []
    for item in items:
        subjects = item["subject_refs"]
        refs.append(
            [s for s in subjects if isinstance(s, str)] if isinstance(subjects, list) else []
        )
    keys = sorted({subject for group in refs for subject in group})
    if not keys:
        return
    rows = connection.execute(
        f"""
        SELECT r.record_id,json_extract(p.payload_json,'$.name') AS name, {DISPLAY_NAME_TIER} AS name_tier
        FROM records r {_CURRENT_JOIN}
        WHERE ({predicate}) AND r.record_id IN (SELECT value FROM json_each(?))
          AND r.collection='entities' AND r.sensitive=0 AND r.lifecycle='active'
          AND json_extract(p.payload_json,'$.redirect_to') IS NULL
          AND r.source_tier IN (?,?)""",
        (*parameters, json.dumps(keys), *CONFIRMING_TIERS),
    )
    names = {
        row["record_id"]: row["name"]
        for row in rows
        if row["name_tier"] in CONFIRMING_TIERS
        and isinstance(row["name"], str)
        and row["name"].strip()
        and len(row["name"]) <= 128
    }
    for item, group in zip(items, refs, strict=True):
        labels = [{"id": s, "name": names[s]} for s in group if s in names]
        if labels:
            item["subject_labels"] = labels


def current_state(
    connection: sqlite3.Connection,
    predicate: str,
    parameters: Sequence[object],
    *,
    subject_ids: Sequence[str],
    all_subjects: bool,
) -> CurrentState:
    """Return the current claims a task may read, as a dated fact sheet.

    Preferences have their own section and are left out.  Claims whose subject
    the subscription names explicitly come first, then the most recently
    changed. ``last_confirmed_at`` uses the latest dated confirming evidence
    or, when none is available, the claim's ``asserted_at``. At most
    ``CURRENT_STATE_ITEMS`` items are returned. ``truncated`` reports more.
    Each optional name identifies a subject independently visible in the same scope.
    """

    items, truncated = _current_claims(
        connection,
        predicate,
        parameters,
        subject_ids=subject_ids,
        all_subjects=all_subjects,
        only_subject=None,
        limit=CURRENT_STATE_ITEMS,
    )
    _label_claims(connection, items, predicate, parameters)
    return {
        "label": CURRENT_STATE_LABEL,
        "items": items,
        "truncated": truncated,
        "omitted": False,
    }


def context_proposals(
    connection: sqlite3.Connection,
    predicate: str,
    parameters: Sequence[object],
    *,
    now: str,
    subject: str,
    oldest: int,
    packed_items: int,
    max_chars: int,
) -> tuple[sqlite3.Row, tuple[str, ...]]:
    """Count all proposals while finding a bounded superset for the fitted context.

    Fitting can only shorten the pack, so its oldest watermark can only rise.
    Keep a horizon strictly below the initial cutoff. In the other partition
    at most packed_items decisions are newer than the cutoff (they are all
    in the pack), plus at most one horizon of ties can ever matter. Neither
    limit applies to proposals, which are disjoint from confirmed decisions.
    """
    row = connection.execute(
        f"""
        WITH relevant AS (
            SELECT r.record_id, r.last_watermark, ({_PROPOSED}) AS proposed,
                   {_PROPOSAL_AGE}>? AS older, r.last_watermark < ? AS earlier
            FROM records r {_CURRENT_JOIN}
            WHERE ({predicate}) AND r.collection='decisions' AND {_VISIBLE}
              AND ({_PROPOSED} OR ({CONTEXT_DECISION}))
        ), ranked AS (
            SELECT record_id, proposed, older, earlier,
                   row_number() OVER (
                       PARTITION BY proposed, earlier ORDER BY last_watermark DESC, record_id
                   ) AS position
            FROM relevant
        )
        SELECT COUNT(*) FILTER (WHERE proposed) AS undecided,
               COALESCE(SUM(older) FILTER (WHERE proposed),0) AS older,
               json_group_array(record_id) FILTER (
                   WHERE NOT proposed
                     AND position <= {DECISION_HORIZON} + CASE WHEN earlier THEN 0 ELSE ? END
               ) AS ids
        FROM ranked
        """,
        [
            now,
            DEFAULT_AGE_DAYS,
            oldest,
            *parameters,
            *CONFIRMING_TIERS,
            max_chars,
            subject,
            packed_items,
        ],
    ).fetchone()
    return row, tuple(json.loads(row["ids"]))


def waiting_summary(
    connection: sqlite3.Connection,
    predicate: str,
    parameters: Sequence[object],
    *,
    fold_clause: str,
    fold_parameters: Sequence[object],
    now: str,
    age_days: int = DEFAULT_AGE_DAYS,
    proposals: sqlite3.Row | None = None,
) -> WaitingSummary:
    """Count what waits in scope: commitments, undecided proposals, unfolded notes.

    Count only accepted open work. The explicit review queue also shows
    candidates awaiting a decision. A commitment is overdue when its
    checkpoint has passed, or when it has no checkpoint and was first observed
    more than ``age_days`` ago. A note is folded only when a visible claim
    citing it is effective at this read. Context may supply proposal counts
    from the same snapshot, scope, clock and age threshold.

    Raises:
        ValueError: If ``age_days`` is not an integer from 1 to ``MAX_AGE_DAYS``.
    """

    age_days = _bounded(age_days, MAX_AGE_DAYS, "review age")
    unfolded, _ = _note_counts(
        connection,
        predicate,
        parameters,
        fold_clause=fold_clause,
        fold_parameters=fold_parameters,
        subject_ids=(),
        limit=0,
    )
    return _summary(
        connection,
        predicate,
        parameters,
        now=now,
        age_days=age_days,
        unfolded=unfolded,
        proposals=proposals,
    )


def _summary(
    connection: sqlite3.Connection,
    predicate: str,
    parameters: Sequence[object],
    *,
    now: str,
    age_days: int,
    unfolded: int,
    proposals: sqlite3.Row | None = None,
) -> WaitingSummary:
    """Complete the waiting counts using the note total from this same scoped read."""
    loops = connection.execute(
        f"""
        WITH scoped AS ({_unfinished_loops(predicate)})
        SELECT COUNT(*) AS unfinished,
               COALESCE(SUM(CASE WHEN {_OVERDUE} THEN 1 ELSE 0 END),0) AS overdue,
               COALESCE(SUM(owners=0),0) AS unassigned,
               COALESCE(SUM(owners>0 AND agent_owners=owners),0) AS agent_owned,
               COALESCE(SUM(owners>agent_owners),0) AS named_owner
        FROM scoped WHERE accepted=1
        """,
        [now, *parameters, age_days],
    ).fetchone()
    if proposals is None:
        proposals = connection.execute(
            f"""
            SELECT COUNT(*) AS undecided,COALESCE(SUM({_PROPOSAL_AGE}>?),0) AS older
            FROM records r {_CURRENT_JOIN}
            WHERE ({predicate}) AND r.collection='decisions' AND {_VISIBLE} AND {_PROPOSED}
            """,
            [now, age_days, *parameters],
        ).fetchone()
    return {
        "commitments": {
            "unfinished": int(loops["unfinished"]),
            "overdue": int(loops["overdue"]),
            "unassigned": int(loops["unassigned"]),
            "agent_owned": int(loops["agent_owned"]),
            "named_owner": int(loops["named_owner"]),
        },
        "proposals": {
            "undecided": int(proposals["undecided"]),
            "older_than_days": age_days,
            "older": int(proposals["older"]),
        },
        "notes": {"unfolded": unfolded},
    }


def _owner_kind(owners: int, agent_owners: int) -> str:
    if owners == 0:
        return "none"
    return "agent" if agent_owners == owners else "named"


def _commitments(
    connection: sqlite3.Connection,
    predicate: str,
    parameters: Sequence[object],
    *,
    now: str,
    age_days: int,
    limit: int,
) -> CommitmentSection:
    """Return the unfinished loops in scope, overdue ones first, capped at ``limit``.

    A loop is overdue when its checkpoint has passed, or when it has no
    checkpoint and was first observed more than ``age_days`` days before ``now``.
    Overdue loops come first, most days overdue first; the others follow, those
    with a checkpoint before those without, then by elapsed time, largest first.
    ``days_overdue`` is ``None`` for a loop that is not overdue; for an overdue
    loop without a checkpoint it counts the days beyond ``age_days``.
    ``owner_kind`` is ``none``, ``agent`` when every owner is an agent entity, or
    ``named`` otherwise.
    """
    rows = connection.execute(
        f"""
        WITH scoped AS ({_unfinished_loops(predicate)}),
        ranked AS (
            SELECT scoped.*,
                   CASE WHEN {_OVERDUE} THEN 1 ELSE 0 END AS overdue,
                   CAST(elapsed - CASE WHEN checkpoint IS NULL THEN ? ELSE 0 END AS INTEGER)
                       AS days_overdue
            FROM scoped
        )
        SELECT record_id,payload_json,owners,agent_owners,overdue,days_overdue
        FROM ranked
        ORDER BY overdue DESC,
                 CASE WHEN overdue=1 THEN days_overdue END DESC,
                 (checkpoint IS NULL),elapsed DESC,record_id
        LIMIT ?
        """,
        [now, *parameters, age_days, age_days, limit + 1],
    ).fetchall()
    items: list[Commitment] = []
    for row in rows[:limit]:
        payload = _payload(row["payload_json"])
        overdue = bool(row["overdue"])
        items.append(
            {
                "id": str(row["record_id"]),
                "title": payload.get("title"),
                "status": payload.get("status"),
                "source_tier": payload.get("source_tier"),
                "authority_state": payload.get("authority_state"),
                "owner_refs": payload.get("owner_refs", []),
                "owner_kind": _owner_kind(int(row["owners"]), int(row["agent_owners"])),
                "next_action": payload.get("next_action"),
                "checkpoint_at": payload.get("checkpoint_at"),
                "overdue": overdue,
                "days_overdue": int(row["days_overdue"]) if overdue else None,
            }
        )
    return {"items": items, "truncated": len(rows) > limit}


def _proposals(
    connection: sqlite3.Connection,
    predicate: str,
    parameters: Sequence[object],
    *,
    now: str,
    limit: int,
) -> ProposalSection:
    """Return the undecided decisions in scope, oldest first, capped at ``limit``.

    A decision is undecided when its ``authority_state`` is ``candidate`` or its
    ``status`` is ``proposed`` or ``candidate``. ``age_days`` counts whole days up
    to ``now`` from ``decided_at``, or from ``first_observed_at`` when the decision
    has no ``decided_at``.
    """
    rows = connection.execute(
        f"""
        SELECT r.record_id,p.payload_json,CAST({_PROPOSAL_AGE} AS INTEGER) AS age_days
        FROM records r {_CURRENT_JOIN}
        WHERE ({predicate}) AND r.collection='decisions' AND {_VISIBLE} AND {_PROPOSED}
        ORDER BY age_days DESC,r.record_id
        LIMIT ?
        """,
        [now, *parameters, limit + 1],
    ).fetchall()
    items: list[Proposal] = []
    for row in rows[:limit]:
        payload = _payload(row["payload_json"])
        items.append(
            {
                "id": str(row["record_id"]),
                "title": payload.get("title"),
                "status": payload.get("status"),
                "requested_status": payload.get("requested_status"),
                "source_tier": payload.get("source_tier"),
                "authority_state": payload.get("authority_state"),
                "decided_at": payload.get("decided_at"),
                "age_days": int(row["age_days"]),
            }
        )
    return {"items": items, "truncated": len(rows) > limit}


def _note_counts(
    connection: sqlite3.Connection,
    predicate: str,
    parameters: Sequence[object],
    *,
    fold_clause: str,
    fold_parameters: Sequence[object],
    subject_ids: Sequence[str],
    limit: int,
) -> tuple[int, SubjectNotesSection]:
    """Count pending observations once overall and once per applicable named subject.

    A subject in ``subject_ids`` is listed when at least one visible, unfolded
    observation in scope refers to it with an ``entity`` reference. Subjects are
    ordered by count, largest first, and capped at ``limit``. An empty
    ``subject_ids`` yields an empty section that is not truncated.
    """
    pending = f"""
        FROM records r {_CURRENT_JOIN}
        WHERE ({predicate}) AND r.collection='observations' AND {_VISIBLE}
          AND NOT {fold_clause}
    """
    bindings = [*parameters, *fold_parameters]
    if not subject_ids:
        row = connection.execute(f"SELECT COUNT(*) AS unfolded {pending}", bindings).fetchone()
        return int(row["unfolded"]), {"items": [], "truncated": False}

    # Count before expanding shared notes. Referencing the same CTE twice can
    # repeat the entire coverage check on SQLite 3.37, even with AS MATERIALIZED.
    placeholders = ",".join("?" for _ in subject_ids)
    rows = connection.execute(
        f"""
        WITH pending AS (
            SELECT r.record_id,r.current_revision,COUNT(*) OVER () AS total {pending}
        )
        SELECT MAX(r.total) AS total,subj.target_record_id AS subject_id,
               COUNT(DISTINCT r.record_id) AS unfolded
        FROM pending r
        LEFT JOIN revision_refs subj
          ON subj.record_id=r.record_id AND subj.revision=r.current_revision
         AND subj.ref_kind='entity' AND subj.target_record_id IN ({placeholders})
        GROUP BY subj.target_record_id
        ORDER BY subject_id IS NULL,unfolded DESC,subject_id
        LIMIT ?
        """,
        [*bindings, *subject_ids, limit + 1],
    ).fetchall()
    total = int(rows[0]["total"]) if rows else 0
    # The unmatched group carries the total even when no named subject qualifies.
    if rows and rows[-1]["subject_id"] is None:
        rows.pop()
    return total, {
        "items": [
            {"subject_id": str(row["subject_id"]), "unfolded": int(row["unfolded"])}
            for row in rows[:limit]
        ],
        "truncated": len(rows) > limit,
    }


def review_queue(
    connection: sqlite3.Connection,
    subscription_id: str,
    predicate: str,
    parameters: Sequence[object],
    *,
    fold_clause: str,
    fold_parameters: Sequence[object],
    subject_ids: Sequence[str],
    now: str,
    limit: int = 20,
    age_days: int = DEFAULT_AGE_DAYS,
) -> ReviewQueue:
    """List what waits on a person in one subscription.

    Commitments are unfinished loops, overdue first and then by nearest
    checkpoint.  ``owner_kind`` is ``none``, ``agent`` when every owner is an
    agent entity, or ``named`` otherwise.  Proposals are decisions without an
    authoritative verdict, oldest first.  Notes count unfolded observations for
    each subject the subscription names.  Each section holds at most ``limit``
    items and reports ``truncated``; ``summary`` carries the exact totals.

    Raises:
        ValueError: If ``limit`` or ``age_days`` is outside its supported range.
    """

    limit = _bounded(limit, MAX_QUEUE_ITEMS, "queue limit")
    age_days = _bounded(age_days, MAX_AGE_DAYS, "review age")
    unfolded, notes = _note_counts(
        connection,
        predicate,
        parameters,
        fold_clause=fold_clause,
        fold_parameters=fold_parameters,
        subject_ids=subject_ids,
        limit=limit,
    )
    return {
        "subscription_id": subscription_id,
        "summary": _summary(
            connection, predicate, parameters, now=now, age_days=age_days, unfolded=unfolded
        ),
        "commitments": _commitments(
            connection, predicate, parameters, now=now, age_days=age_days, limit=limit
        ),
        "proposals": _proposals(connection, predicate, parameters, now=now, limit=limit),
        "notes": notes,
    }


def fold_candidates(
    connection: sqlite3.Connection,
    subscription_id: str,
    predicate: str,
    parameters: Sequence[object],
    *,
    fold_clause: str,
    fold_parameters: Sequence[object],
    subject_ids: Sequence[str],
    all_subjects: bool,
    subject_id: str | None = None,
    family: str | None = None,
    limit: int = 20,
) -> FoldCandidates:
    """List unfolded observations beside the claim slots that could absorb them.

    ``subject_id`` narrows both notes and slots to one entity; ``family``
    narrows the notes to one already-normalized family.  Notes are ordered by
    family, key, then ID so related ones are adjacent.  ``families`` and
    ``unfolded`` describe every unfolded note for the subject, before the
    family filter and the note limit.

    Raises:
        ValueError: If ``limit`` is not an integer from 1 to ``MAX_FOLD_ITEMS``.
    """

    limit = _bounded(limit, MAX_FOLD_ITEMS, "fold limit")
    where = f"({predicate}) AND r.collection='observations' AND {_VISIBLE} AND NOT {fold_clause}"
    base: list[object] = [*parameters, *fold_parameters]
    if subject_id is not None:
        where += (
            " AND EXISTS (SELECT 1 FROM revision_refs subj WHERE subj.record_id=r.record_id "
            "AND subj.revision=r.current_revision AND subj.ref_kind='entity' "
            "AND subj.target_record_id=?)"
        )
        base.append(subject_id)
    family_rows = connection.execute(
        f"""
        SELECT COALESCE(json_extract(p.payload_json,'$.family'),'') AS family,COUNT(*) AS notes
        FROM records r {_CURRENT_JOIN}
        WHERE {where}
        GROUP BY family ORDER BY notes DESC,family LIMIT ?
        """,
        [*base, MAX_FOLD_FAMILIES + 1],
    ).fetchall()
    total = connection.execute(
        f"SELECT COUNT(*) AS unfolded FROM records r {_CURRENT_JOIN} WHERE {where}", base
    ).fetchone()
    note_where = where
    note_parameters = list(base)
    if family is not None:
        note_where += " AND json_extract(p.payload_json,'$.family')=?"
        note_parameters.append(family)
    note_rows = connection.execute(
        f"""
        SELECT r.record_id,p.payload_json
        FROM records r {_CURRENT_JOIN}
        WHERE {note_where}
        ORDER BY json_extract(p.payload_json,'$.family'),
                 json_extract(p.payload_json,'$.key'),r.record_id
        LIMIT ?
        """,
        [*note_parameters, limit + 1],
    ).fetchall()
    notes: list[FoldNote] = []
    for row in note_rows[:limit]:
        payload = _payload(row["payload_json"])
        notes.append(
            {
                "id": str(row["record_id"]),
                "family": payload.get("family"),
                "key": payload.get("key"),
                "value": payload.get("value"),
                "observed_at": payload.get("observed_at"),
                "source_tier": payload.get("source_tier"),
                "entity_refs": payload.get("entity_refs", []),
            }
        )
    slots, slots_truncated = _current_claims(
        connection,
        predicate,
        parameters,
        subject_ids=subject_ids,
        all_subjects=all_subjects,
        only_subject=subject_id,
        limit=MAX_FOLD_ITEMS,
    )
    return {
        "subscription_id": subscription_id,
        "subject_id": subject_id,
        "family": family,
        "unfolded": int(total["unfolded"]),
        "families": {
            "items": [
                {"family": str(row["family"]), "notes": int(row["notes"])}
                for row in family_rows[:MAX_FOLD_FAMILIES]
            ],
            "truncated": len(family_rows) > MAX_FOLD_FAMILIES,
        },
        "notes": {"items": notes, "truncated": len(note_rows) > limit},
        "slots": {"items": slots, "truncated": slots_truncated},
    }


def scoped_records(
    connection: sqlite3.Connection,
    predicate: str,
    parameters: Sequence[object],
    record_ids: Sequence[str],
) -> dict[str, StoredRecord]:
    """Load the named decisions and loops that the subscription may read.

    A record that is missing, outside the scope, sensitive, redacted, or in
    another collection is simply absent from the result, so a caller cannot
    tell those cases apart.

    Raises:
        ValueError: If more than ``MAX_SCOPED_RECORDS`` IDs are requested.
    """

    if not record_ids:
        return {}
    if len(record_ids) > MAX_SCOPED_RECORDS:
        raise ValueError("too many records were requested")
    placeholders = ",".join("?" for _ in record_ids)
    rows = connection.execute(
        f"""
        SELECT r.record_id,r.collection,r.current_revision,p.payload_json
        FROM records r {_CURRENT_JOIN}
        WHERE ({predicate}) AND r.collection IN ('decisions','open_loops') AND {_VISIBLE}
          AND r.record_id IN ({placeholders})
        """,
        [*parameters, *record_ids],
    ).fetchall()
    return {
        str(row["record_id"]): {
            "collection": str(row["collection"]),
            "revision": int(row["current_revision"]),
            "payload": _payload(row["payload_json"]),
        }
        for row in rows
    }


__all__ = [
    "CURRENT_STATE_ITEMS",
    "CURRENT_STATE_LABEL",
    "DEFAULT_AGE_DAYS",
    "MAX_FOLD_ITEMS",
    "MAX_QUEUE_ITEMS",
    "MAX_SCOPED_RECORDS",
    "CurrentState",
    "FoldCandidates",
    "ReviewQueue",
    "WaitingSummary",
    "current_state",
    "fold_candidates",
    "review_queue",
    "scoped_records",
    "waiting_summary",
]
