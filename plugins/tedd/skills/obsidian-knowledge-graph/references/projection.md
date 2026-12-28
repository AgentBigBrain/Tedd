# Project the graph into Obsidian

Use this after an authorized capture/correction when a vault is configured, or for an explicitly requested projection/recovery. Routine reads do not require projection. Source previews are a separate disabled route; this procedure projects compact graph records.

Read the [graph skill](../SKILL.md) for the shared invariants. Run command examples from the `obsidian-knowledge-graph` skill directory, using its configured store and a supported interpreter; `scripts/` paths are relative to that directory. On Windows, use `py -3 -B` or the configured Python executable with `-B` and native paths.

## Projection workflow

Project after successful capture or correction when a vault is configured.
The first example uses default discovery. For a custom graph, use the same
absolute `--config` path as `doctor`, before `project`. Confirm the selected
store and vault before updating files.

For v4 dated claims, compare the dashboard interval to the current UTC time.
Offer a refresh on the next authorized use if the next change has passed or
the clock moved before the stated interval, even with the same watermark.
Use one updated projector. Verify the signed digest and all generated files.
An older projector may label a future value current or overwrite a local
edit. After rollback, keep refresh disabled on older builds. Verify dates
against stored evidence and resume refresh only with a compatible writer.

Use the v4 entity overview and timeline to find a record. Each overview row
counts additional distinct records visible in that row before folding. On
partial pages, search the graph for omissions. Follow links to check the
subject, date, status and evidence. **Current** concerns the subject.
**Mentioned here** supplies context only. Keep canceled statements in
history and check the recorded owner of open work.
Leave an unconfirmed plan separate from a promise. For a focused view,
suggest the dashboard's **Graph views** filters or a depth-one local graph.
Leave settings to the owner. Sort a separate copy of a Base outside the
generated folder to keep the signed file intact.

```bash
python3 -B scripts/knowledge_graph.py project --mode review_safe
```

When Obsidian is running, navigate away from any generated `.base` view (or
close that tab) before projecting. An active Base can retain stale in-memory
configuration and write it back after an external projection. After projection,
verify the authenticated manifest hashes once the app has settled. The
projector emits Obsidian-stable Base serialization; reopening a freshly
projected Base must not change its managed-file hash. Treat any such change as
a projector compatibility defect, not an acceptable normalization step.

Use `review_safe` by default. It hides values marked sensitive and source-lineage identifiers, omits sensitive relationship edges, and applies the same sanitizer to note bodies, relation labels, filenames, URIs, and user-controlled frontmatter. It scrubs recognized credentials plus common absolute local paths. Non-sensitive evidence remains readable. Use `operator_full` only when the user explicitly requests it and the vault is confirmed private.

Source-note and page-image previews have separate owner-display approval. The
feature branch can configure or revoke it, but publication remains disabled
until native qualification; saved approval is not proof of a working viewer.
Neither `operator_full` nor the `20 Evidence/` directory grants permission to copy
archive originals into the vault. Read the [owner-navigation boundary](../../tedd/references/source-backed-memory.md#owner-navigation-and-privacy)
before discussing preview support. Ordinary projection and recall remain source-body-free.

At v4 scale, projection is a bounded review cockpit rather than one Markdown file per historical revision. It includes the complete current state through 7,500 records. Above that boundary, it selects up to 1,500 priority roots by collection, conflict state, recency, and stable ID, adds their forward-reference closure, and reduces the root set as needed to remain within the 7,500-record bound. It renders one dashboard plus bounded record notes and Bases. Historical revisions remain available through exact `history` or revisioned `get` commands; `export` contains current state only.

The generated vault subtree contains:

```text
00 Dashboard.md
10 Entities/
11 Claims/
12 Incidents and Events/
13 Open Loops/
14 Decisions/
15 Releases/
20 Evidence/
21 Receipts/
22 Observations/
30 Bases/
40 Review Actions/
```

The dashboard links the generated Bases and explains how to read the view. Start
with an entity note. For permitted records, it puts relationships, decisions and
commitments before recorded observations, while keeping remembered statements,
recent activity and evidence distinct. Observation
notes preserve what was recorded without presenting it as an accepted current
claim. Claims can link through their recorded observation to compact evidence;
decisions, events, loops, receipts, and entities link directly to their permitted
evidence. Missing or hidden references remain plain unavailable text, never a
dangling or guessed link.

Entity note-backed summaries are limited to 25 rows per section and say when they
are shortened. When a selected section has more than five rows, the first five
remain visible and the rest appear in one collapsed native callout. Expanding the
callout does not select new records or alter links. Every omitted permitted child note still links to the entity, so
backlinks and the local graph can reach it. Matching claims, observations,
decisions, open loops, and entities appear in their Bases. The events Base
lists notes from `12 Incidents and Events`. Release and deployment notes appear
in `15 Releases` and are reachable through a related entity's recent activity
or backlinks. Receipts are reachable through backlinks and the local graph.
Selected relationships are not shortened; their
complete selected set remains in the note, with rows after the first five folded
rather than discarded. Their wording preserves stored
direction, predicate, status, source level, and evidence; the projector never
infers an inverse relationship or unstored approval or ownership.

Every new navigation surface uses one privacy predicate for the record,
relationship, endpoints, owner/about references, reverse indexes, note path, and
Base row. Content unavailable in `review_safe` cannot create a new backlink,
filename, relationship, owner/about link, observation artifact, or
navigation-specific count. Existing aggregate dashboard totals can still reflect
canonical collection counts. This presentation rule does not replace canonical
scope checks.

The canonical `open_loops` collection stores complete loop episodes across their lifecycle. The `open_loops.base` projection separates them into Active, Candidates, and Resolved views, while the dashboard reports each count and routes readers to the commitments table; choose Resolved there to review completed work. A resolved loop stays in the same canonical collection with `status: resolved`, `resolved_at`, and its evidence-backed resolution; do not create a separate truth store for closed loops.

The native tables use one clickable wording column and at most four supporting
columns. Their headings describe the question a reader is answering (such as Name,
Context, State, Source, Next step and Outcome) rather than exposing internal field
names. Source labels describe how a record was saved; they do not prove its truth.
Candidate authority and conflicts remain visibly unresolved even when a stored
status resembles acceptance.

## Local edits

Close active editors before refreshing. A generated marker proves which root
owns a file. An ordinary refresh also checks the bytes against the signed
inventory. It accepts exact intended output left by an interrupted refresh.
Pages with local edits stay in place, even when due for removal. Other
verified pages can advance. A line-ending or column-width change counts as
an edit. A held page can show old or private information and stale links.
Keep the view private. Resolve edits before changing disclosure mode.

The standalone `project` command prints a structured result and exits with
code 1 for `projection_incomplete` or an older graph skipped while that hold
remains. Check `publication_complete: false` in either case. A combined
command can still commit a graph change. Read its nested `projection` result
separately and never repeat the save to fix a refresh.

1. Open `.codex-projection-manifest.json` locally in the configured projection
   root. Its signed `preserved_edit_files` list gives relative paths. Keep
   names out of shared logs. The command reports SHA-256 hashes of the UTF-8
   paths with forward slashes.
2. Save private copies and move the affected files outside the managed areas,
   or restore their known generated originals. Use `40 Review Actions` for
   your own notes.
3. Run `project` on the latest graph and verify `projected`. While edits are
   held, each held hash describes the last generated original. The watermark
   guards against older writers. The selected record count and graph digest
   do not certify the files on disk.

Stop if ownership or the prior generated baseline cannot be verified. Older
publishers cannot authenticate the incomplete inventory. Do not force a
refresh or fall back to an older writer to bypass it.
If a `.tedd-pending-page` folder remains after interruption, preserve it and
compare its copy with the destination before resolving the interruption.
Source previews retain their separate protection and recovery rules.

## Withdrawal

On a v4 graph, `redact` alone has no permission to touch the vault. Old pages
and filenames remain readable. When the owner also authorizes updating the
configured ordinary projection, add `--project --mode review_safe` to the
[redaction command](capture-and-correction.md). Check the signed inventory
and close editors first. Use the separate procedure for saved source previews.

The combined operation checks the proposed pages under the vault lock. It
retires changed or obsolete generated files and replaces the old inventory
before the graph commits. Replacement pages are written only after commit.
A signed `withdrawal_pending` inventory records intended hashes for recovery.
It certifies neither the graph outcome nor a complete vault.

- **Redaction not committed.** The graph still contains the old information.
  An edited page due for a change requires a local decision. Match its reported
  path hash against the private inventory, save the edit privately and move the
  page outside the managed folders, or restore its verified original. Check
  ownership, permissions and any interrupted writes before retrying the
  authorized withdrawal. A refresh before withdrawal can restore old text.
- **Committed or already applied.** If the refresh failed, run
  `project --mode review_safe` again on the current store with the same
  configuration. Do not repeat the graph change. Unrelated edits can leave
  the refresh incomplete with exit code 1. Follow [Local edits](#local-edits).
- **Uncertain outcome.** Check the current graph, history and actual files
  before acting. Use a current writer. A pending inventory requires a fresh
  selection from that store. Never clear it to bypass a refusal.

Verify the resulting graph and the signed files, including filenames.
Independent facts can remain. Human files, separately saved copies, open
documents, backups and other vaults are outside this cleanup. A warning
alone cannot protect someone reading an old copy.

## Optional local reading style

Generated Markdown notes carry the constant `tedd-reading` class. Content remains
complete without styling. An owner may experiment with the following Reading-view
snippet to hide Obsidian's redundant inline filename and properties block while
leaving the Markdown title and body visible:

```css
.markdown-preview-view.tedd-reading .metadata-container,
.markdown-preview-view.tedd-reading .inline-title {
  display: none;
}
```

This repository does not install or enable the snippet, write `.obsidian`, or
change a theme. Enable or disable it through Obsidian's normal CSS-snippet control.
Source mode and the Properties sidebar keep the metadata accessible. The selectors
were checked in a disposable Windows vault with Obsidian 1.13.7, its built-in dark
appearance and an approximately 1024 × 800 window. Other themes and hosts remain
unverified; disable the snippet if it does not suit the local view.

## Refresh after an intentional restore

Ordinary refresh reads the selected graph records and their references through
one read-only SQLite connection. It holds a projection lock during publication
without keeping a graph write transaction open. [Combined withdrawal](#withdrawal)
also holds the graph write lock while retiring affected files before commit.

The signed inventory records the snapshot watermark, projection digest, mode,
generated paths and file hashes. `canonical_store_schema_version` identifies the
store format and `projection_payload_schema_version` the format passed to the
renderer. Ordinary refresh skips older snapshots to protect newer files.

Before **any** restored-graph refresh, check the current graph and the private
inventory. Stop for a pending withdrawal or incomplete publication. Recover on
the current graph using [Withdrawal](#withdrawal) or [Local edits](#local-edits)
before reconsidering the restore. Never use an older graph to clear a hold.

For an authorized restore to a lower watermark, keep the restored graph
isolated until you have reconciled subsequent withdrawals and restrictions.
Run `validate --full` on the restored graph and confirm the intended vault,
root and disclosure mode. With permission to refresh, run only the ordinary
command first.

```bash
python3 -B scripts/knowledge_graph.py --config "<restored-config>" project --mode review_safe
```

If the result says `projected`, verify the files and finish. Consider an
override only if the command exited **0**, returned `status: stale_projection_skipped`
and did **not** report `publication_complete: false`. A skipped result with
held edits can include a digest even on exit 1. Resolve any hold on the current
graph and reassess the restore from the beginning.

Only for the reviewed, intentional rollback, copy `projection_digest` from
that successful skip. It identifies the bounded payload, distinct from the
database hash and the `doctor` result. Use it once with the same configuration.

```bash
python3 -B scripts/knowledge_graph.py --config "<restored-config>" project --mode review_safe --force-current-digest "<reviewed-payload-digest>"
```

A mismatched digest stops the operation. Verify the result and signed files.
Never use this override to resolve competing refreshes.
