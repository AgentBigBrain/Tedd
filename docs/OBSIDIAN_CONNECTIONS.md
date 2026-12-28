# Follow Tedd's saved connections in Obsidian

Tedd stores memory in a local database called the knowledge graph. Its Obsidian
view is a generated copy of permitted records, called a projection. Start with
a person or project, follow its linked records, and inspect the evidence
behind them. Changes to memory go through Tedd; editing these generated notes
does not change the database.

The [RC20 prerelease](../CHANGELOG.md#120-rc20-2026-12-25) adds dated views and
preserves local edits. Check the
projector version before refreshing. If a date boundary has passed, refresh
with the compatible projector even if no one has changed the graph. Saved
pages do not update as the clock advances.

If an ordinary refresh reports `projection_incomplete`, it preserved local
changes and refreshed the other pages. An edited page may still be readable
even after its record was removed. Links from an older page can be stale.
Find the affected files in the private projection manifest under `preserved_edit_files`.
Keep a private copy of your changes and follow the
[recovery steps](../plugins/tedd/skills/obsidian-knowledge-graph/references/projection.md#local-edits)
before relying on the refreshed view.

Up to 7,500 records, the projection includes the full current graph under
the selected privacy mode. Above that size Tedd starts with up to 1,500
records, giving unfinished work and current decisions priority over resolved
items. It includes the records those entries reference and reduces the starting
set if needed to stay within the limit. Older items remain in the graph.

## Start with a person or project

After Tedd has [generated the view](../plugins/tedd/skills/obsidian-knowledge-graph/references/projection.md#projection-workflow),
open its configured Obsidian vault, the folder that holds your notes. Open
`00 Dashboard.md` inside the generated folder, then choose
**People and projects**. New configuration defaults to `Tedd Knowledge`; use your
configured folder if it differs.

Existing `Codex Knowledge` and custom folder names remain unchanged on upgrade.
Setup does not move generated notes or rename your live folder.

Look for **At a glance** on refreshed v4 entity pages, including people,
clients, projects, sites and repositories. Only rows with something to show
appear. Collapse **Properties** if you need more space.

- **Role** shows a relationship in its recorded direction, with its status.
- **Now** links to the first **Current** fact about this subject. Check its
  source and dates. **Upcoming**, **Contested** and historical facts stay
  separate. **Mentioned here** points to facts about a different subject.
- **Last recorded** links to a recent event, decision, observation or
  commitment. A plan can remain unconfirmed after its proposed date.
- **Agreed** shows an accepted decision. See **Decisions** for proposals.
- **Open** shows a follow-up and its recorded owners when visible. Follow
  each person's link to check their identity, especially for namesakes.
  If you see **more owners**, open the follow-up for the remaining names.

For example, **Now** (2 more in this view) on a site page means the row
shows one of three visible current facts. Open **What Tedd remembers**
to see the list. Counts use distinct records before folding or shortening
the lists. A decision can also be the latest activity, so read counts
row by row. On a partial page, search the graph for omitted records.

For namesakes, the dashboard shows visible context when available. If you
see **Check identity**, confirm who the evidence describes before acting.
On a statement, **About** lists the subjects and **Also mentioned** keeps
context separate. A **Canceled** statement remains available as history.

**Details by topic** previews up to five relationships, decisions and open
follow-ups per table. **Timeline** groups up to five recent activities by
date. The status beside an activity reflects this snapshot, so a plan can
appear under the day it was reported with a later cancellation. Use the
sections below for more history. The previews work without enabling Bases.
Copy a Base outside the generated folder before sorting or filtering it.
Sorting a shared table can change the file and affect every note using it.

Below the overview, follow these links to inspect the records.

- **What Tedd remembers** separates current statements, items that need checking,
  and historical or replaced statements. If none are selected, the page says so
  without implying that the subject has no other saved records.
- **Relationships** explains the direction and status of each saved connection,
  how it was recorded, and its evidence. Tedd does not infer the reverse connection.
- **Decisions** groups choices by status. A `candidate` authority flag always
  puts a choice under **Proposed or needs checking**, even when its status is
  `accepted`. A decision saved without a status gets `recorded` and also
  appears there, along with proposals and unfamiliar statuses. Rejected,
  superseded, withdrawn, and historical decisions appear in history.
- **Open commitments** shows the recorded owner and next action for active work,
  a proposed action for candidate work, and the outcome and completion date for
  resolved work. Earlier actions remain in the technical details as history.
- **Recorded observations** links directly to wording captured about the subject.
  An observation records what was reported; it does not automatically become a
  current claim.
- **Recent activity** links events and verification receipts.
- **Evidence used** links the compact evidence notes permitted in this view.

Follow a linked statement, decision, commitment, event, receipt, or observation.
Each note links back to the saved people, projects and other subjects, and to the
evidence available under the current privacy mode. Tables of these notes are
called **Bases** in Obsidian.

The dashboard links to people and projects, active work, proposals that need
attention, recent decisions, and recently recorded evidence. Expand the details
below those sections for snapshot information and record counts. Active and
completed work open the commitment table.

### A short example

Suppose the selected snapshot records that Mira is working on Harbor. Harbor's
page can link to the exact observation “Mira will review the draft,” an accepted
decision to review it, a still-open review task, and an earlier task whose recorded
outcome says the draft was archived. The proposal to add another reviewer remains
under **Proposed or needs checking**. These links make the history inspectable;
they do not turn the proposal into approval or prove that the observation is true.

## Read the record type before trusting the wording

For dated statements, start with the dashboard. The saved revision tells you
when the graph last changed. The refresh date tells you when the next recorded
value could take effect. A January 1 contract change can alter the **Current**
section even if nobody has saved anything since December. Ask Tedd to refresh
the view after that boundary. Offline notes keep their last generated values.

Open the Claims table and check **Applies**, **Since**, and **Until**. A
contract can be effective while a newer one is upcoming. If two supported
statements overlap, check the contested entries and follow their evidence.
For a planned move, look for confirmation that the person moved.

When a large graph is only partly shown, the dashboard, entity
notes, and Claims table say **partial view**. Search the graph before
concluding that a missing fact has no supporting evidence.

The notes preserve distinctions that matter:

| Record | What it means |
| --- | --- |
| Observation | Wording or a value recorded from a source; it is not automatically current or accepted. |
| Remembered statement | A saved claim. Its lifecycle tracks replacements. Its dates tell you which interval it describes. |
| Citation | The saved evidence lineage for a record; it does not prove Tedd interpreted it correctly. |
| Proposed decision | A suggested choice awaiting approval. |
| Accepted decision | A choice recorded with `accepted` status. |
| Resolved commitment | A closed loop with its recorded resolution; it remains part of history. |

The [glossary](../plugins/tedd/skills/tedd/references/glossary.md#what-tedd-remembers)
explains each record type and the other names it goes by.

When wording matters, ask Tedd, “Are you sure that is what the source says?” Tedd
should check the selected memory and its exact saved evidence. A challenge does
not silently rewrite memory; a supported correction uses the normal reviewed
capture workflow.

## Understand what may be absent

`review_safe` is the normal projection mode. It withholds or redacts sensitive
content. A hidden record cannot gain a new link or table entry through a visible
person, project or relationship. Existing sanitized notes may remain, and the
dashboard's totals can still count records that are not displayed.

The dashboard reports the saved database revision, snapshot date, privacy mode,
and whether selection was complete or bounded. A bounded snapshot includes the
selected records and the permitted records they reference. Other records that
point back to them are not automatically added.

Entity note summaries show at most 25 permitted linked notes per section. When a
summary has more than five selected rows, expand its **More…** callout to see the
rest. A notice tells you when a summary is shortened. Backlinks and the local
graph still lead to the permitted child notes, including receipts. Matching
entities, claims, observations, decisions, and open loops also appear in their
Bases. The events Base lists notes in `12 Incidents and Events`. For release
and deployment notes, open `15 Releases` or follow a link from the entity's
**Recent activity** or backlinks. Selected relationships are shown in full.

## Use the tables as questions

Each Base starts with a clickable entry. The dated v4 Claims table shows a
statement with five details — About, Applies, Since, Until and Source. For
people and projects, check Name, Kind, Context and State. For commitments,
look for Owner, Next step, Check-in, Due or Outcome. Source describes how
the record was saved and cannot establish truth on its own.
Candidate authority and conflicts continue to say that they need checking.

Two people can have the same displayed name and still remain separate linked
notes. Context is shown only when it is ordinary text or a selected, permitted
entity. Otherwise the table says **Context not shown** instead of exposing an
internal identifier or guessing.

Captured wording that looks like an Obsidian `[[link]]` or `![[embed]]` is shown
with spaces in table display fields so it cannot create an unrelated graph edge.
The note body keeps the permitted recorded wording, and canonical memory is
unchanged.

## Optional quieter Reading view

Generated notes carry the `tedd-reading` class. Their content and metadata remain
usable without styling. The packaged
[projection procedure](../plugins/tedd/skills/obsidian-knowledge-graph/references/projection.md#optional-local-reading-style)
contains a small, optional CSS starting point that hides only the redundant inline
filename and properties block in Reading view. Enable or disable snippets through
Obsidian's normal **Appearance → CSS snippets** control. Tedd does not write
`.obsidian`, install the snippet, or change your theme. Source mode and the
Properties sidebar remain available.

The selector was checked in a disposable vault on Windows with Obsidian 1.13.7,
its built-in dark appearance and an approximately 1024 × 800 window. Other themes
and hosts may differ; the notes and tables work without the snippet.

## Focus the native graph without changing memory

On the v4 dashboard, go to **Graph views**. Copy the filter under **People**,
**Active work**, **Timeline** or **Evidence**. Open Graph view, expand
**Filters** and paste the query in the search field. The query already uses
your configured folder. Replace the search text to switch views or clear it
to undo the filter. The links next to the queries open related tables.

To add colors, create one group per filter under **Color key** in the
graph's **Groups** panel. Pick a contrasting color for each group in your
theme. Remove the groups to undo this setup. Names, roles and status stay
readable as text. Check the search field after switching workspaces or
restarting. In a Windows walkthrough, loading a saved layout kept the last
filter in the search field. Paste the desired query again if needed.

For a quieter visual graph, open a person or project note and choose Obsidian's
local graph. Start at depth 1. If receipts or the dashboard dominate
that particular view, add filters like these and replace `<generated root>` with
the folder shown by your configured dashboard:

```text
-path:"<generated root>/00 Dashboard.md" -path:"<generated root>/21 Receipts"
```

Those filters hide nodes only from the chosen Obsidian graph view. They do not
delete records, alter recall, change privacy rules, or rewrite Tedd's generated
files. Tedd does not modify `.obsidian` settings, saved groups, or plugins when it
refreshes the projection.

## Troubleshoot the right layer

If expected knowledge is missing, identify the failing layer before changing
anything:

1. **Capture:** Ask Tedd whether the person, relationship, decision, or milestone
   exists in canonical memory. Projection cannot display a record that was never
   saved. If someone is repeatedly involved, check that their contribution was
   recorded without importing a transcript or inferring their role.
2. **Projection:** Confirm the dashboard revision matches the intended graph and
   refresh through Tedd's normal `review_safe` projection procedure. A bounded
   selection or privacy rule can intentionally omit a record.
3. **Obsidian:** Clear filters and open the generated note or Base again. Before a
   refresh, navigate away from generated `.base` tabs so Obsidian cannot write a
   stale in-memory view over the new file.

Generated notes may be rebuilt. Editing them does not correct canonical memory;
make corrections through Tedd. Native source previews are a separate capability
and are not enabled by these links. Evidence notes contain only the compact graph
evidence permitted in the generated view. They do not contain private archive originals.
