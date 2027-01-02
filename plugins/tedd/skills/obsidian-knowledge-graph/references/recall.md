# Recall scoped graph context

[The first scoped read](../../tedd/SKILL.md#use-relevant-memory) covers an
ordinary connected question. Reuse verified intake and current evidence.
Review pending changes first. Keep the same subscription, consumer, agent,
task and run. Preserve exclusions and report gaps. An empty result or
refusal never permits global recall.

For a stale or unclear session, leave recall pending and
[review the connection](setup-and-recovery.md#guided-existing-brain-setup).
Use the coordination procedure only for authorized coordination. A read
requires no new registration or closing write.

See the [shared invariants](operations.md#core-invariants) before other graph
operations. Run examples from the `obsidian-knowledge-graph` skill directory
with the configured store and a supported interpreter. On Windows use
`py -3 -X utf8 -B` or the configured executable with `-X utf8 -B` and native paths.

## Recall workflow

For a commitment, check the specific task and its accepted owner. If Nia
reports that Cal agreed to deliver a survey, attribute the report to Nia
and the commitment to Cal. A review on March 8 and a deadline on March 12
answer different questions. Leave an unassigned task or an unknown date
open, even when a similar task has both. Check for a completion receipt
before saying the work is done. Repeating a report adds no independent
support. If the visible evidence cannot establish who witnessed the event,
say so.

For an event of kind `intention`, read the title and summary together.
`occurred_at` dates the original statement. The proposed date can be
approximate. Treat `planned` as awaiting confirmation even after that
date. A later observation can add evidence without reaffirming the plan.
Check its source, the revisions of the specific plan and the separate
outcome before saying what happened. A lease can be in force while a
move remains unconfirmed.

When a user questions a remembered statement, read [source-backed memory](../../tedd/references/source-backed-memory.md) and check the specific memory and saved source. Use the exact existing subscription, start with the bounded `source-evidence` command, and inspect relevant context before answering. Source integrity is not a truth verdict. A challenge does not authorize a durable correction or a wider client search.

Use recall before working on an established client, site, repository, incident, release, or provider when prior decisions or unresolved work could affect the result.

1. Query with the most specific stable names and aliases available. When a name can repeat across clients, use `<namespace> <name>` or the stable entity ID.
2. Review current claims, decisions, open loops, receipts, historical records, and evidence separately.
3. Follow entity links for at most one additional hop unless the user asks for a broader investigation.
4. State conflicts or gaps. Do not force an answer from weak evidence.
5. Reverify current production state when it may have changed.

For a task, use `recall_context`<!-- mcp:graph --> or
[`context` with the exact approved subscription](multi-agent-protocol.md#start-work-with-a-bounded-inbox-and-context-pack).
Use [scoped search](#on-demand-mcp-search) to find a specific record.
The following CLI examples require separate permission for their scope.
In particular, `recall` searches globally.

```bash
python3 -B scripts/knowledge_graph.py recall "Test Client Alpha hosting incident" --limit 10
python3 -B scripts/knowledge_graph.py changes --since-watermark 42 --limit 100
python3 -B scripts/knowledge_graph.py changes --since-watermark 42 --through-watermark 57 --cursor '<cursor-from-prior-page>' --limit 100
python3 -B scripts/knowledge_graph.py get --id claim_...
python3 -B scripts/knowledge_graph.py history --id claim_... --limit 25
```

On v4, `recall` searches current records and returns a ranked `results` list with stable record IDs. `--section` filters the collections searched. Read each result's record to interpret the match. V4 supplies neither a separate ranking explanation nor grouped sections. Use `get --id` for the current record or a specific revision, and `history --id` for its revision history. Keep `review_safe` as the default. Use `--mode operator_full` only when the user explicitly authorizes it in a private local environment.

For a lossless global audit catch-up, use `changes --since-watermark`. The first page returns `snapshot_watermark`, an authenticated continuation, `complete`, and `advance_to_watermark`; continue only with its cursor. Each change embeds the exact record revision written at that mutation, so paging remains historically stable while current records advance. Normal task awareness should use persistent exact-scope `inbox` subscriptions instead of repeatedly ingesting this global feed.

## Stated preferences

Subscription `recall_context`<!-- mcp:graph --> and CLI `context` put a `preferences` section first,
labeled "stated preferences, with dates". It contains currently effective
preference claims whose single subject is explicitly approved in the task's
subscription. Project
subjects come first, clients next, and the optional operator-global scope last;
each group is newest first, then stable ID. This order controls display and
truncation, not which preference takes precedence. Context references alone do
not make a subject eligible. Quarantined, ended, not-yet-effective, sensitive, redacted, and
redirected subjects or claims are excluded.

Check for `lifecycle: conflicting` or `effective_conflict: true` before using a
default. Tedd compares effective values visible on the same claim surface
before applying display limits. In `records`, a disputed effective preference
carries `effective_conflict: true` beside its `payload` even if the preference
section omits it. If the record and warning cannot fit together, Tedd drops
the record and sets `truncated`. A missing flag does not establish agreement
outside this check, including across different subjects.

Read the condition and reason along with `value`, `valid_from`, `valid_to`, `source_tier`,
`revision`, and the stable claim and subject IDs. A preference is evidence of
what someone stated, not authority over the current task. On a conflict, state it
in one sentence, follow the current request, and offer to update the default.
Only an owner-confirmed standing change goes through reviewed supersession;
neither a one-off exception nor observed behavior changes the saved preference.

Dates determine when a replacement takes effect. If a successor starts in the
future, the old value remains in this section until its `valid_to`, even though
its saved lifecycle already says `superseded`. At that boundary, the successor
appears. Historical values whose ending date has passed stay out of the summary.

The section holds at most 12 items and 2,000 characters after sanitization. It
uses spare space after recent records and the existing overdue summary, inside
the caller's complete `max_chars`<!-- mcp:graph.recall_context --> budget. Read `truncated`, `omitted`, and
`reason: budget_exhausted` together; missing details are not evidence that no
preference exists. An optional context plan covers only disclosed preference
claims, alongside the other returned records. Reading never subscribes to global
preferences or changes any saved default. The
[setup option](setup-and-recovery.md#optional-global-preferences) adds that scope
only after approval; the [capture schema](capture-schema.md#preferences) describes
the record shape.

## Current claims

Subscription `recall_context`<!-- mcp:graph --> and CLI `context` return a `current_state`
section after `preferences`, labeled "current claims, with dates". This fact
sheet shows the recorded values that apply within the task's scope at read
time. A value can be disputed even when only one side fits on the sheet.

A visible claim applies from its start up to but excluding its end. The sheet
uses one UTC instant for the whole read. It includes active `current` and
`conflicting` values and a `superseded` predecessor only during its supported,
bounded interval. Preferences keep their separate subject rules. Quarantined,
withdrawn, sensitive and redacted claims, and claims on a sensitive or
inactive surface, are excluded before the item limit. Claims whose
surface subject the subscription names explicitly come first, then the most
recently changed, then stable ID. This order controls display and truncation,
not which claim is more reliable.

| Field | Meaning |
| --- | --- |
| `id`, `revision` | The claim record and its current revision |
| `surface_ref`, `subject_refs` | The claim surface and the entities that surface is about |
| `subject_labels` | Optional list of `id` and `name` pairs for subjects whose current names the task can read independently |
| `family`, `key`, `value` | The saved claim |
| `valid_from`, `valid_to` | Inclusive start and exclusive end of the saved assertion |
| `basis` | `dated_assertion` describes a recorded value. Completion of an event requires separate evidence. |
| `last_confirmed_at`, `time_basis` | Latest qualifying `observed_at` time from validated evidence or an explicit statement, falling back to `asserted_at` |
| `source_tier`, `lifecycle` | The claim's authority and lifecycle |
| `effective_conflict` | True for a conflict or multiple visible values applying to the same surface. Leave the choice open. |
| `cited_observations` | How many observations the claim cites as [folded notes](#find-notes-to-fold) |

In a short context, `current_state.item_defaults` can supply `basis` and
`time_basis` once for the displayed items. Read each field on the item
first. If absent, use that field from this sheet's defaults. For example,
when the default is `observed_at`, a fact marked `asserted_at` uses the
assertion time. Without either source, leave the date's origin unknown.
The defaults apply only to this sheet. The full store read and older
contexts keep those fields on each item when available.

For recent records and search hits, `claim_period` describes the recorded
interval as `effective`, `upcoming`, `historical`, or `unavailable`. Use the
fact sheet for the current supported answer. A dated assertion alone leaves
completion unconfirmed. If a move was planned, ask for evidence it happened
before treating it as completed. Refresh time-dependent advice before acting,
even at the same watermark. A signed read set protects record revisions.
It cannot freeze time.

Tedd considers up to 12 eligible claims. The serialized, sanitized section,
including IDs and dates, must fit within `min(2400, max_chars // 4)`. Even short
claims can be omitted. This space is reserved before recent records. Tedd adds
display names using space left after the other sections fit. It shares date
metadata only if another whole claim fits without displacing those names
or other evidence. A missing
name tells you nothing about which person the ID represents.
Read `truncated`, `omitted` and
`reason: budget_exhausted` together: an omitted section is missing
information, not evidence that no claim exists. An optional context plan covers
the disclosed claims and the revisions behind displayed names. Review the
context again after a rename. A build that returns no `current_state` section predates
this feature.

## Waiting work

The same context returns a `waiting` section with exact counts for the
subscription. No item limit applies, so the counts stay exact when the detailed
lists are shortened.

| Field | Meaning |
| --- | --- |
| `commitments.unfinished` | Open loops with accepted authority |
| `commitments.overdue` | Unfinished loops that meet the [overdue rule](#review-overdue-items) |
| `commitments.unassigned` | Unfinished loops with no owner |
| `commitments.agent_owned` | Unfinished loops whose every owner is an agent entity |
| `commitments.named_owner` | Unfinished loops with any other owner |
| `proposals.undecided` | Decisions that are proposed or still candidates |
| `proposals.older`, `proposals.older_than_days` | Undecided proposals older than the stated number of days |
| `notes.unfolded` | Observations with no [effective citation in scope](#find-notes-to-fold) |

Sensitive, redacted and out-of-scope records are not counted. When the budget
cannot fit the counts, the section is
`{"truncated": true, "omitted": true, "reason": "budget_exhausted"}`. Follow the
[intake rule](../../tedd/references/knowledge-graph-lifecycle.md#intake): report
one line, and offer a review only when the operator asks or an item affects the
task.

## Review what is waiting

`review-queue` also lists suggestions for explicit review. Keep candidates
separate from the accepted totals. Use the consumer and
active subscription from the task's verified registration, as for
[overdue review](#review-overdue-items). The command reads only.

```bash
python3 -B scripts/knowledge_graph.py --config '<approved-graph-config-path>' review-queue \
  --consumer-id '<registered-consumer-id>' \
  --subscription-id '<active-subscription-id>' --limit 20 --mode review_safe
```

On Windows, use `py -3 -B` and enter the command on one line. If the CLI does
not recognize `review-queue`, the loaded build lacks this command.

| Section | Contents and order |
| --- | --- |
| `summary` | The [waiting counts](#waiting-work) |
| `commitments` | Open work and candidates for review, overdue first by days overdue, then by nearest checkpoint, undated last. Only accepted open work counts toward `summary.commitments`. |
| `proposals` | Undecided decisions, oldest first |
| `notes` | Count of unfolded observations for each named subject with at least one. A shared note can count for several subjects but counts once in the summary. |

Each commitment carries `id`, `title`, `status`, `source_tier`,
`authority_state`, `owner_refs`, `owner_kind`, `next_action`, `checkpoint_at`,
`overdue` and `days_overdue`. `owner_kind` is `none`, `agent` when every owner
is an agent entity, or `named`. For accepted work, present `none` and `agent`
items as awaiting the operator's review. An unassigned item has no recorded
owner. A checkpoint sets a review date and does not establish a work deadline.
Present accepted `named` items as waiting on the recorded owner, unless the
verified profile shows the owner is the operator. A name on a candidate
identifies a proposed handoff that still needs confirmation.

Each proposal carries `id`,
`title`, `status`, `requested_status`, `source_tier`, `authority_state`,
`decided_at` and `age_days`.

`--limit` accepts 1 to 50 and applies to each section; `truncated: true` means
more matched within scope. There is no pagination cursor. A candidate remains
a proposal and a listed item is not an instruction: the queue shows what waits,
and only the operator's answer settles it. To save those answers, follow
[answer the review queue](capture-and-correction.md#answer-the-review-queue).

## Find notes to fold

An observation is folded for a task when a claim cites it in `observation_refs`,
the task can read the claim and the claim applies at the read time. It then
leaves the task's `records` list. A future citation alone leaves the observation
available until the start of the claim. A preference must
also apply to an approved subject. Other tasks keep seeing their original
observation. Folded observations stay in search results, exact `get`
lookups and history.

`fold-candidates` lists the observations still unfolded, beside the claim
slots that could absorb them:

```bash
python3 -B scripts/knowledge_graph.py --config '<approved-graph-config-path>' fold-candidates \
  --consumer-id '<registered-consumer-id>' \
  --subscription-id '<active-subscription-id>' \
  --subject-id '<entity-id>' --family '<family>' --limit 20 --mode review_safe
```

`--subject-id` and `--family` are optional. A subject narrows notes and slots
to one entity; a family narrows the notes to one family. `--limit` accepts 1
to 50 notes.

| Field | Contents |
| --- | --- |
| `unfolded` | Every unfolded observation for the subject, before the family filter and limit |
| `families` | Up to 50 families with their note counts, largest first |
| `notes` | Unfolded observations ordered by family, key and ID, with `id`, `family`, `key`, `value`, `observed_at`, `source_tier` and `entity_refs` |
| `slots` | Up to 50 [current claims](#current-claims) for the subject |

The command reads only and proposes nothing. Folding is a reviewed capture;
follow [fold notes into claims](capture-and-correction.md#fold-notes-into-claims).

## Review overdue items

Subscription `recall_context`<!-- mcp:graph --> and CLI `context` include an `overdue` section
for accepted `open` loops. A loop qualifies when its checkpoint
is in the past, or when it has no checkpoint and was first observed more than
30 days ago. Updating it does not reset that age. Scope, privacy and acceptance
checks run before the item limit. Explicit `loops-review` also shows candidates.

### Read the context summary

The section holds at most five items and 1,500 characters. The caller's
`max_chars`<!-- mcp:graph.recall_context --> covers the complete disclosed context, including metadata and any
requested plan token. The [waiting counts](#waiting-work) and the bounded
[current claims](#current-claims) are reserved first. Fitting recent records
and their plan read set come next. Overdue details use what remains, and
stated preferences follow. A positive count can coexist with no overdue
detail rows. Check the history separately for a particular loop. Oversized
records can be omitted with `truncated: true`. A budget too small for required metadata
returns `invalid_request`.

When a subscription selects one subject, alone or with that subject's
own record ID, a truncated context can show earlier accepted decisions
with recorded reasons. Up to three successful verification receipts
for that subject alone can give way. The six newest fitted records,
the two newest successful checks and checks with shared or uncertain
subjects stay in place. Tedd favors distinctive titles among up to 128
eligible decisions and presents the selected records newest first. The
exchange preserves the fitted sections.

If the count shows overdue work but neither history nor the reminder list
identifies any, Tedd tries the first complete reminder in the existing order.
It uses spare space first. In the single-subject case above, one unused
check slot can make room, still within the total of three replacements.
An overdue item already in history counts even if it falls outside the
first five reminders. A suggestion or a future checkpoint does not count.
If the first reminder cannot fit safely, the omission stays visible.
A signed plan covers the final records and supporting revisions.

Any additional selector keeps the ordinary order. For example, the
manual subscription below also selects a loop, so it keeps that order.
Use the approved binding unchanged. The summary has no access to the
question. Search for a specific check or a missing part of the history.

Read `items`, `truncated`, and `omitted` together. `reason: budget_exhausted`
means details did not fit. A shortened list is not a total, and an empty list
with truncation or omission does not establish that nothing is overdue. Follow
the [intake rule](../../tedd/references/knowledge-graph-lifecycle.md#intake): one
summary line, with questions only for items relevant to the task.

### Run a focused review

Use the consumer and active subscription from the task's verified registration.
Do not infer them from the directory or create a broader subscription for this
read. From this installed skill's directory, replace the placeholders with the
approved graph configuration path and those existing identifiers:

```bash
python3 -B scripts/knowledge_graph.py --config '<approved-graph-config-path>' loops-review \
  --consumer-id '<registered-consumer-id>' \
  --subscription-id '<active-subscription-id>' --limit 20 --mode review_safe
```

On Windows, use `py -3 -B` in place of `python3 -B` and enter the command on one
line in PowerShell; the backslashes above are Bash continuations. If the CLI
does not recognize `loops-review`, the loaded build lacks this command. A scope
or consumer refusal requires checking the existing binding, not widening it.

The result contains `items` and `truncated`. Each item includes its `id`,
`title`, `status`, `source_tier`, `authority_state`, `owner_refs`, `next_action`,
`checkpoint_at`, and `days_overdue`. Empty owner references and a null checkpoint
remain unknown. Owner references are saved IDs, not resolved names; a candidate
is not an accepted obligation. Items are ordered by whole days overdue,
descending, then ID. For an undated item, `days_overdue`
counts whole days beyond the age threshold, not its entire age. A newly eligible
item can therefore have `days_overdue: 0`.

| Option | Default | Allowed range and meaning |
| --- | --- | --- |
| `--limit` | 20 | 1–20 returned items; `truncated: true` means more matched within scope. |
| `--overdue-days` | 0 | 0–36,500; the checkpoint must be strictly more than this many days in the past. |
| `--age-days` | 30 | 1–36,500; an undated item must be strictly older than this many days since first observation. |

For example, add `--overdue-days 7 --age-days 60` to review checkpoints more
than seven days past and undated commitments older than 60 days. These flags
affect this command only, not the defaults of later context summaries. There is
no character-budget flag or pagination cursor for this command; a truncated
result is not a complete backlog.

Reading does not acknowledge changes or create, capture, resolve, or reschedule
records. The four MCP tools are unchanged; `loops-review`, `review-queue` and
`fold-candidates` are CLI commands.

## On-demand MCP search

Use the advertised `search_memory`<!-- mcp:graph --> directly. If necessary,
look up just that tool where the host allows. Avoid repeated catalog scans.
If it is missing, follow the [MCP and CLI fallback procedure](setup-and-recovery.md#optional-mcp-and-cli-fallback).
Absence does not authorize installing a new build or using global CLI search to
bypass task scope.

Use search alongside recent context when a specific older record could change
the task. Reuse the exact existing active subscription and its consumer, agent
and task. Obtain those identifiers from the verified task registration and
subscription; do not infer them from names or the working directory. A request
cannot change the subscription's selection rules or create another subscription.

### Request and matching

Use the [connected examples](../../tedd/SKILL.md#first-read-in-a-connected-project)
with verified identifiers. Keep the current `run_id`<!-- mcp:graph.search_memory -->
for provenance even though the tool accepts requests without it. It grants
no authority. The first search requests one result with a 1,500-character
list budget. The table below gives the server defaults. Allow separately
for metadata and both response forms.

Start with literal words or an exact canonical record ID. Text matching is
case-insensitive and uses SQLite's Unicode word tokenizer. Quotes do not enable
a query language, and `logo OR approved` treats `OR` as a word.

Search first looks for records that contain every term. An eligible exact-ID
match comes first. A whole nickname confirmed for one permitted entity can
also surface that entity, even if the nickname arrived after the original
conversation. This lookup does not expand individual words in a longer query.

In a current search for a whole name or title, one matching record can move
ahead of newer mentions. The name must identify one confirmed entity in
scope, or the title must identify a recorded event or accepted work from a
confirming source. Exact IDs and confirmed nicknames keep priority. A matching
title alone never confirms a suggestion. Check the record, its source and its
status before acting.

After a multi-term miss, the default search can try individual terms. It
sets aside single-character literals and common English function words such
as `what`, `the` and `before`, keeping explicit prefixes. With no usable terms
or no eligible matches, the result can still be empty. A single-term miss
has no automatic fallback.

In `match_mode: any_terms`, compare `considered_terms` with each record's
`matched_terms`. Hits contain at least one considered term and may contain
them all. More distinct matches come first.

Among equally close matches, Tedd normally favors current records. Check
`claim_period` on facts. An older value can still apply until its replacement
starts. Repeated updates can move behind distinct evidence. Current full
matches can bring one open item and an accepted decision near the top.
Check the source, status and authority of each. Confirm an open item without
an authority state before acting.

For earlier decisions, set `order`<!-- mcp:graph.search_memory -->
to `history` when offered. This favors expired facts, superseded records and
resolved commitments among equally close matches. Either order can return
both periods. Compare the dates and evidence for each change.

A partial match is a lead, not an answer. A record that matched `logo` but not
`approved` does not show that anything was approved. Compare `matched_terms`
with `considered_terms` and read the record's status. Report what the
evidence leaves open.

The optional `match`<!-- mcp:graph.search_memory --> argument selects this behavior:

| `match`<!-- mcp:graph.search_memory --> | Returns |
| --- | --- |
| `auto` | Full matches first. A multi-term miss can trigger partial matching. This is the default. |
| `all` | Records containing every term, an exact record ID or an entity with an exact, confirmed nickname. |
| `any` | Any retained term, including hits that contain them all. More distinct matches come first. |
| `subject` | One permitted entity by exact current name or alias, or its effective non-preference claims for one exact fact key. |

For a nickname learned after the original conversation, check that the server
offers `subject` first. Use the same session and subscription identifiers as
above. Set `match`<!-- mcp:graph.search_memory --> to `subject` and
`query`<!-- mcp:graph.search_memory --> to the full label, for example
`Mimi`. To look up a specific fact, also set
`facet`<!-- mcp:graph.search_memory --> to its complete key, for example
`drink`. Case and whitespace can vary. Keep accents. This mode uses exact
labels and keys without word expansion or partial matching. The fact needs
to be effective now. Use the separate preferences section for instructions.
Check for conflicts and truncation before relying on a single returned value.
Even a limit of one can hide another effective answer. If the difference
matters, check the current claims and ask when the evidence is inconclusive.

Check `matched_subject` for the ID, revision, current name and whether the
name or an alias matched. Confirm it is the person you meant. If two readable
people share a label, `ambiguous_subject` returns no records even with a
limit of one. If the current entity or the first record of the label lacks
confirming evidence, `unconfirmed_subject` withholds the match. Confirm
the identity independently when it matters. An empty result may mean
the person, fact or spelling is unavailable in this scope. Do not expand
the subscription. Ordinary text searches can still match words copied to
an older index when a claim was saved. Those words alone cannot identify
the person.

If a truncated page is empty, a match did not fit. Report the limit and
stop without retrying or skipping the match. End the ordinary connected
read after one search. A separate investigation can use the following
paging and prefix options within its approved scope and budget.

If a nonempty page leaves evidence missing, check that the tool offers
`offset`<!-- mcp:graph.search_memory -->. Repeat the same query, matching mode
and order, skipping the cumulative number of results actually shown. If four
records fit and then three more fit, the next offset is seven. Stop on a
changed watermark or when a fact crosses its effective date. Recheck before
starting a fresh lookup. A date can pass
unseen between pages, so a result can move, repeat or be missed. For a
time-sensitive decision, recheck the applicable facts together in one read.
Stop paging if the next offset exceeds 100. Reset the offset when the
query, mode or order changes.

Check that the connected `search_memory`<!-- mcp:graph --> tool lists `match`<!-- mcp:graph.search_memory --> before relying on
partial matches or sending the argument. A build without it requires every term,
returns an empty list when one is missing, and refuses `match`<!-- mcp:graph.search_memory --> as
`invalid_request`.

Matching compares whole words, so `approved` does not match `approval` in either
pass. If an untruncated miss or partial match suggests a different word ending,
the remaining budget may allow one deliberate prefix search in the same
subscription. For example, try
`logo approved` as `logo approv*`, keeping the other terms. A prefix is an
unquoted word that normalizes to at least four ASCII letters or digits, followed
by one trailing `*`. `approv*` matches `approved` and `approval`; `approved*`
does not match `approval`. `harbor*` can match both `harborstudio` and
`harborside`, so it cannot establish that two names identify the same project.
A prefix counts as one term in both passes. Short, quoted, punctuated, leading,
embedded or repeated wildcards return `invalid_request`, not broader results.

Keep any further literal queries within the same scope and budget.
Never repeatedly shorten prefixes, drop constraints or change scope
to force a match.

| Argument | Default | Accepted range |
| --- | --- | --- |
| `query`<!-- mcp:graph.search_memory --> | Required | Nonblank text up to 2,000 characters. For word searches use at most 32 distinct terms and include more than punctuation. |
| `limit`<!-- mcp:graph.search_memory --> | 10 | 1 to 100 records |
| `offset`<!-- mcp:graph.search_memory --> | 0 | Skip 0 to 100 ranked matches. |
| `max_chars`<!-- mcp:graph.search_memory --> | 12,000 | 2 to 100,000 characters of disclosed result-list JSON |
| `match`<!-- mcp:graph.search_memory --> | `auto` | `auto`, `all`, `any` or `subject` |
| `facet`<!-- mcp:graph.search_memory --> | Omitted | Only with `subject`. A nonblank fact key of at most 512 characters. |
| `order`<!-- mcp:graph.search_memory --> | `current` | Set to `history` for past evidence in a word search. Subject lookup only supports `current`. |

The character cap applies after review-safe sanitization and includes the list
brackets, separators and first record. Metadata is outside that cap. Search
returns only the latest saved revisions of compact graph records. It searches
indexed fields such as names, aliases, titles, summaries and values, not archived
source bytes. Sensitive, redacted, tombstoned and unavailable current payloads
are excluded before result limits, including for exact-ID requests. Previous
revisions require the separately authorized CLI history workflow.

### Interpret the result

`match_mode` says which pass produced the list. In word search,
`all_terms` includes exact IDs and verified nickname matches.
`any_terms` identifies a pass that accepts one or more retained terms.
Compare `matched_terms` with `considered_terms` and the original query.
Report any missing terms when describing a partial match.

`result_count` counts returned records only. `truncated: true` means a count or
character limit withheld matching results. An empty untruncated list means
no result was returned for that request. Even a full word match can be a
passing mention. Verify the subject, date, status and source before using
the record. Leave unsupported details unknown. On a scope or ownership
refusal, stop and review the connection without widening the read.

Results retain record IDs, revisions, watermarks and their disclosed payloads.
An incomplete-index warning means search coverage is uncertain. Tedd can
recover a match with a damaged index label when the indexed text and
collection still agree with the record. Validate the graph before relying on
the results. Searching leaves the index unchanged.

A watermark is the graph's mutation sequence number; it is not an event date or
an authority score. Respect lifecycle, decision status, authority and source
tier separately. A decision with `status: proposed` is still a proposal even
when its `authority_state` is `accepted`.

Search never advances inbox acknowledgement. Reconcile the inbox independently
before a consequential action. Use the
[source-evidence workflow](../../tedd/references/source-backed-memory.md) when a
memory is challenged; neither search nor a challenge authorizes a durable correction.

## Multi-agent coordination

Read and follow [references/multi-agent-protocol.md](multi-agent-protocol.md) whenever more than one task, child agent, monitor, or email worker can touch the shared brain. Point every production agent at the same configured store. SQLite WAL permits concurrent local readers and serializes short packet-sized write transactions; a timeout is a reconciliation/retry signal, never permission to bypass the store.

Each committed mutation receives a global watermark and hash-chain link for complete audit order. Each changed record receives its own immutable revision for relevant optimistic concurrency. An unrelated client mutation may advance the watermark without invalidating a reviewed plan; a changed entity, claim surface, current claim, decision, or loop in the plan read set rejects the write and requires re-recall.

Inspect a stable task consumer with `consumer-status` before registration. Resume an exact existing owner and active subscription. Use the shared private profile's agent-instance ID only for a genuinely new consumer.

Copy the saved project binding exactly. Its `entity_ids` become `--subject-id`, and only its `record_ids` become `--record-id`. An empty record list stays empty. For [separately approved manual scope](multi-agent-protocol.md#subscribe-to-exact-scope), select one record with `--record-id` or an entity and records referring directly to it with `--subject-id`. A shared record can include other subjects' IDs and names.

Pull the bounded inbox and context pack at task start and before an important decision or handoff. Acknowledge only a complete authenticated delivery. Pulls do not wake an agent. Push requires separate Codex or runtime integration.

For every v4 command that exposes the collaboration envelope, pass the required caller-controlled agent, task, run, and based-on-watermark provenance; include the optional parent task when one exists. A genuinely new Tedd consumer uses the stable opaque agent-instance ID from the shared private profile, not its display name, an operator name, or an email address. An existing consumer keeps the exact owner returned by `consumer-status` until an optional coordinated `consumer-rebind`:

```bash
python3 -B scripts/knowledge_graph.py consumer-status --consumer-id codex_task_123
python3 -B scripts/knowledge_graph.py consumer-register --consumer-id codex_task_123 \
  --producer-agent-id '<configured-agent-id>' --task-id task_123 --parent-task-id task_parent \
  --producer-run-id run_456 --based-on-watermark 42
python3 -B scripts/knowledge_graph.py subscribe --consumer-id codex_task_123 \
  --record-id entity_client_alpha --subject-id entity_client_alpha \
  --record-id loop_client_alpha_review
python3 -B scripts/knowledge_graph.py inbox --subscription-id '<returned subscription_id>' --limit 100
python3 -B scripts/knowledge_graph.py context --subscription-id '<returned subscription_id>' --max-chars 12000
```

`--producer-agent-id`, `--task-id`, `--parent-task-id`, `--producer-run-id`, `--discovery-kind`, and `--based-on-watermark` describe the caller, durable outcome, and snapshot it actually used. Captured source text cannot populate or raise these fields. Use the dry-run fingerprint plus v4 plan token to protect reviewed writes. The mutation feed and record history retain provenance so another agent can audit who wrote a change and which snapshot informed it.

Never auto-rebind during installation or profile setup. If an explicit rebind is later approved, quiesce the exact task, discard in-flight pages and plans, preserve its subscriptions and cursors, then re-pull inbox/context and rerun capture dry runs. See `multi-agent-protocol.md`.
