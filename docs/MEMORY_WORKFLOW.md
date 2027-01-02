# Keep project memory current

Tedd saves project knowledge in a private database called the graph. Agents can
look up those records in later tasks, and an optional Obsidian view displays them
as linked notes. Saving a record is called capture; looking it up is recall.

Installing the plugin does not turn every conversation into shared memory. A task
can know a person from its chat history while other tasks know nothing about
them. Start with [Codex setup](../README.md#quick-start) or
[Claude Code setup](CLAUDE_CODE_SETUP.md), then choose when Tedd should save useful
knowledge. Both hosts can use the same private profile and graph on one computer.
Each task still needs its own approved project scope and reading position.

Except where marked, this guide describes the [RC20 prerelease](../CHANGELOG.md#120-rc20-2026-12-25).
Check that your host loads `1.2.0-rc.20` before
relying on dated summaries, scheduled edits or the new reminder behavior.

## Ask about an existing project

The **unreleased** [first scoped read](../plugins/tedd/skills/tedd/SKILL.md#use-relevant-memory)
starts with an already connected project. Ask a question such as “Which ink
passed the print proof?” Tedd should check the project’s saved evidence
and give the recorded result and date. A missing detail stays unknown.

This requires a current, verified session and an approved subscription.
If either is unclear, reopen the connected project or
[review its setup](../plugins/tedd/skills/obsidian-knowledge-graph/references/setup-and-recovery.md#check-an-existing-session).
You should never have to copy internal identifiers into chat. The new check
does not authenticate a host, create a registration or expand access.
With this workflow in Codex or Claude Code, Tedd checks project access,
health and the change inbox together. It reviews pending changes before
recall. It can reuse tools the host has already shown. If recent context
leaves a question open, Tedd can request one matching record. A mention of
a survey alone cannot tell you who agreed to deliver it. Ask for the
recorded owner, review date and deadline. Each can be unknown.

This procedure depends on the host and assistant following it. The same
connection still offers global diagnostics for maintenance. It does not lock
every call to one project or guarantee a lookup. A host that loads every
tool description and input schema can exceed the reading budget even with
the shorter instructions.

## What a task can see

A task following a subject can read the subject's own record and records
that refer directly to it. For example, if two projects use the same
provider, a task following the provider can see both project IDs in the
links. Each project can see the provider ID in its own link. The link alone
gives neither project access to the provider's separate billing notes.

A decision or note about two subjects can appear for either one, including
both IDs and the saved text. Keep details meant for only one audience in a
separate record for that audience. If the connection itself is private,
leave it out of shared records. See [how task scope works](../plugins/tedd/skills/obsidian-knowledge-graph/references/multi-agent-protocol.md#subscribe-to-exact-scope).

## Make Tedd part of everyday work

Invoke Tedd in the host you use, then ask it to save relevant project knowledge
when something lasting happens, such as a decision, completed fix, or new
obligation. To make that your default, add a standing instruction to the
appropriate file:

| Host | Start Tedd | Personal instructions | Project instructions |
| --- | --- | --- | --- |
| Codex | `$tedd` | `~/.codex/AGENTS.md` | `AGENTS.md` in the project |
| Claude Code CLI or the Claude desktop app's Code tab in Local mode | Type `/tedd:tedd` directly | `~/.claude/CLAUDE.md` | `CLAUDE.md` or `.claude/CLAUDE.md` in the project |

Here `~` is your home directory: `/Users/<you>` on macOS or
`C:\Users\<you>` on Windows. A custom `CODEX_HOME` or `CLAUDE_CONFIG_DIR` changes
the respective personal location. Use personal instructions for defaults across
your projects, or project instructions for that repository alone. This is an
explicit choice; installation does not add it. Merge with existing instructions
rather than replacing them.

For example:

```text
Use the installed Tedd skill by default for local project work, including follow-up
turns. Use the existing shared graph with exact project scope. Save concise,
evidence-backed milestones: relevant people and relationships, decisions and labeled proposals,
material constraints, verified outcomes, and concrete obligations. Follow Tedd's
reviewed capture procedure, verify the saved records, and refresh the configured
review-safe Obsidian view. At handoff, say if important knowledge remains unsaved.
Honor read-only, no-capture, use-once, and don't-save instructions. Do not save full
chats or secrets, collect unrelated history, or enable source retention. If Tedd
is unavailable, report it instead of pretending memory is working.
```

Start a fresh session after editing instructions and check that the intended
files loaded. Existing sessions need the instruction supplied explicitly; a file
edit alone does not establish that they adopted it. Codex override files and more
specific project instructions can affect the result. See the official
[Codex instruction guide](https://learn.chatgpt.com/docs/agent-configuration/agents-md)
and [Claude instruction guide](https://code.claude.com/docs/en/memory#where-claudemd-files-live).

In Claude, enter `/tedd:tedd` directly at the start and after a fork, clear, or
compaction so Tedd can check the current session's identity and approved binding.
Standing instructions do not replace that check. A task with an unresolved
identity or project scope should report memory as pending.

In both hosts, Tedd previews the proposed records, reviews them against the
evidence, and applies the changes within your saving instructions. Each change
retains its author, task, and revision history. If you use both hosts, put your
chosen saving policy in both instruction files. Neither file grants access to
unrelated projects or authorizes new source retention.

This remains an agent workflow, not an automatic transcript collector or a
guarantee that every model will follow it. Tedd's optional graph tool connection
provides reads only. The separate source service controls access to selected
evidence; it does not extract people, decisions, or obligations from every
conversation and save them as memories.

## Review unfinished work at task start

RC10's overdue-review feature helps you notice unfinished commitments in
the task's approved project scope. Check [current availability](sources/qualification.md#current-availability)
before relying on it in your installation.

At task start, Tedd can show accepted open commitments whose next
checkpoint has passed. A checkpoint is the saved date for checking progress.
Items without one become eligible more than 30 days after they were first
observed. Editing a note does not reset that age. Missing owners or dates
stay unknown.

Tedd gives one short summary, such as "3 overdue items for this project", then
continues your request. It asks what to do only when an item affects the work.
For example, an overdue request for a QA receipt can affect a release decision;
it need not interrupt an unrelated copy edit. You can choose to resolve the item,
reschedule it, hand it off, withdraw it, or record a blocker. Tedd may recommend
a choice from the evidence, but reading the list does not change any commitment.

The reminder list holds up to five items and 1,500 characters. A task can
report seven overdue commitments and show just one, or none. Use the exact
waiting count when available. If you have only a shortened list, say
"at least" with the number shown. If both are omitted, the count is unknown.

If a host shows only part of a reply, check the waiting counts, overdue
details, relevant preferences and current claims alongside the history you
need. Keep conflict and omission warnings visible. A receipt can confirm a
past check without settling an open commitment.

For a more focused check, ask: "Review overdue commitments in this task's
existing scope. Show their recorded status and next action without changing
anything." The read-only `loops-review` command returns up to 20 items in that
same scope, including suggestions that meet the same timing rule.
The [command reference](../plugins/tedd/skills/obsidian-knowledge-graph/references/recall.md#review-overdue-items)
explains its inputs, result fields, and limits.

When saving a new commitment, include its next checkpoint if one is known.
An unknown date is allowed; Tedd flags the missing checkpoint for review
instead of inventing one.

## See which recorded values apply now

The three sections that follow describe features newer than the 1.2.0-rc.12
package. Check [current availability](sources/qualification.md#current-availability)
before relying on them in your installation.

At task start, Tedd can show a short fact sheet for the task's approved project
scope. It shows which recorded values apply at the time you ask. For example,
if a hosting contract takes effect on January 1, the previous provider stays
on the sheet through December 31 when the evidence supports that interval.
The new provider appears at the start of the contract, even without another save.

When two people come up in the same conversation, look for a name next to
each fact. Maya's usual drink might be iced chai and Kim's lemonade.
Each name stays paired with its subject ID, even if two people share a
name. Tedd fits names after the initial facts, recent records, overdue
details and preferences. It keeps those names when trying to fit another
fact. A name can be absent when space is tight, the name is over
128 characters or the task cannot verify it. To look up a later nickname
on a supported connection, use [subject search](../plugins/tedd/skills/obsidian-knowledge-graph/references/recall.md#on-demand-mcp-search)
in the same scope. Ask for clarification when identity is uncertain.

Check the meaning of the date. If someone plans to move to Denver, January 1
can come and go without evidence of a move. Treat a dated address as an
assertion. Confirm the move before saying it happened. Recent records and
search can still show earlier and upcoming values.

The sheet includes the effective dates and the latest supporting evidence
time, falling back to the assertion time when needed. Recheck anything that
may have changed before acting on it. When two values for one fact both
apply, the sheet flags the conflict.

When space is tight, the sheet can describe the source of several dates
once. If the sheet uses observation times and one fact uses the time it
was asserted, that fact says so. Each fact keeps its own dates, subject
IDs and conflict warning. Sharing this detail can make room for another
complete fact without dropping recent work or reminders.

Tedd considers up to <!-- sheet: candidates -->12 eligible facts for the sheet.
The whole section, including record IDs, dates, and JSON fields, must fit
within <!-- sheet: characters -->2,400 characters or <!-- sheet: percent -->25%
of the requested context limit, whichever is smaller. Even a
two-word fact can be left out. Use a scoped search to check for a particular
fact that is missing from the sheet.

Facts are not only for code. Ask Tedd to save a person's role, how someone
prefers to be contacted, what a client agreed to, or a renewal date. Tedd saves
only what your statement or the evidence supports, and leaves an unknown role
or date unsaved.

### Did the move happen?

In December, Maya says she plans to move from Austin to Denver on January 1.
Her signed Denver lease starts that day. On January 2, the lease is in force
and the move still appears under **Awaiting confirmation** on Maya's page.
Austin remains her last confirmed home if the evidence still supports it.

When Maya later confirms she moved on January 3, record the move with
that date. Keep the date she told you and the original proposal so readers
can see why the dates differ. A reminder requires a separate commitment.

## Answer what is waiting

Beside the fact sheet, Tedd reports how many accepted commitments are open,
how many of those are overdue, and how many proposals nobody has ruled on. Ask:
"Show me what is waiting in this project."

An optional follow-up such as asking how an interview went stays out of
the count and automatic reminders. You can still review suggestions.
Accepting one, setting its next checkpoint or handing it off confirms it
as open work when you save the decision.

Tedd lists commitments with overdue ones first, then proposals with the oldest
first. Each commitment is marked as unassigned, held by an agent, or held by a
named person, so you can tell what waits on you from what waits on someone else.

Answer in plain words, several at once. For example: "The report is done, it
went out Tuesday. Drop the audit, the client cancelled. Move the renewal to
Friday. Hand the contract to Sam. Accept the caching proposal and reject the
rewrite."

| Your answer | What Tedd saves |
| --- | --- |
| Done, with what happened | The commitment, closed with that outcome |
| Drop it, with a reason | The commitment, closed as withdrawn with your reason |
| Later, with a date | A new checkpoint for the commitment |
| Hand it to someone | That person as the commitment's owner |
| Accept | The proposal as an accepted decision or an open commitment |
| Reject | The proposal as a rejected decision |
| Replaced by another decision | The earlier decision marked replaced and linked to the later one |

A decision can only be replaced by one that has been accepted. You can accept
the later one in the same answer. Tedd refuses to replace a decision with a
proposal nobody ruled on, or with one that was rejected.

Tedd reviews the batch and saves it as one change, with your statement as its
evidence. Only your answer settles an item: Tedd does not answer for you or
read agreement into silence. Nothing is deleted, and each record keeps its
history. The
[agent procedure](../plugins/tedd/skills/obsidian-knowledge-graph/references/capture-and-correction.md#answer-the-review-queue)
lists the exact answers and limits.

## Fold old notes into current facts

A long-running project collects many dated notes. Ask: "Fold this project's
notes into current facts." Tedd lists unfolded notes by topic. It drafts
a small set of facts, each citing the notes it rests on,
and shows you one batch at a time.

After you approve a batch, the saved facts can appear on the fact sheet
when they apply and there is room. A cited note leaves the recent-records
list only while the task can read an effective fact that cites it. A future
fact leaves the note available until its start. A preference also needs an
approved subject. The notes stay unchanged and searchable in scope.

A summary can drop a condition. Check that each drafted fact keeps words such
as "not" and "only when" from its notes. When notes disagree, Tedd records the
disagreement instead of choosing a winner. A note that is uncertain, or that no
fact fully states, stays unfolded. A summary Tedd only inferred cannot fold
notes: that save is refused and hides nothing.

## Keep preferences scoped and current

A saved preference is a default you have stated, with a condition and a reason.
It can apply to one project, one client, or be a personal default shared across
projects you choose. That last option is called a global preference scope and
requires approval for each project. Tedd does not infer preferences from your
habits. A suggestion in an assistant's report cannot set or replace your
default, even when other facts in the report are verified. If you adopt the
suggestion, Tedd can save your statement separately.
Check [current availability](sources/qualification.md#current-availability)
before using this feature in your installation.

To save a default, name the project or client and when it should start, then
give all three parts. For example, ask Tedd to save this for the Alpha project
from today:

```text
Prefer: short bullet lists.
When: writing project status updates.
Because: they make next actions easier to scan.
```

`Prefer` says what to do, `When` limits where it applies, and `Because` records
your reason. Tedd reviews and saves the statement with its subject and date.
A task can use it only when that subject is in its approved memory scope.
A preference for one client does not become a default for other clients.

Your current request takes precedence. "Use numbered steps for this task only"
overrides a saved bullet-list default without changing that preference. Tedd can explain
the difference and offer a standing update. Only when you confirm that update
does it save a replacement and retain the earlier value in history.

Dates determine which value applies. If you ask for a new default from
2026-11-01, the earlier default remains effective until then. When multiple
values for the same preference are effective at once in the approved scope,
the summary flags the conflict. Even when the summary cannot fit, each recent
record that shows a disputed value carries its own warning. Tedd follows your
current request and asks which default should stand when needed.

Missing detail does not mean no preference exists or that a dispute is settled.
The [recall reference](../plugins/tedd/skills/obsidian-knowledge-graph/references/recall.md#stated-preferences)
explains the fields and limits.

To share a personal default with another project, ask Tedd to preview adding
your global preference scope there. The [setup procedure](../plugins/tedd/skills/obsidian-knowledge-graph/references/setup-and-recovery.md#optional-global-preferences)
checks whether that scope exists. If it is missing, you review and approve
the proposed scope record before Tedd saves it through the capture workflow.
Setup itself never saves graph records. You then approve the project's updated
memory settings. Existing tasks keep their subscriptions, and client knowledge
keeps its own scope.

To postpone a scheduled change, say which change and give the new date
and time. For example, “Keep using bullets in January. Switch to paragraphs
on February 1 at midnight UTC.” Ask Tedd to [preview the revised schedule](../plugins/tedd/skills/obsidian-knowledge-graph/references/capture-schema.md#change-one-pending-schedule).
Check which setting applies before and after the change. You can also cancel
a pending instruction. If the previous setting expired independently,
Tedd leaves the gap open.

If Tedd flags a pending change as conflicting, review the competing
versions and their dates. Confirm which version should apply and when
before requesting a correction. A refused preview leaves the saved
versions in place.

After you settle a dispute, check the actual start. Repeating a setting
with a later date can leave both versions in effect for part of the wait.
Suppose cards were due to give way to letters in March. You could say,
“Move letters to April 1, 2099 at midnight UTC. End cards on March 1,
2099 at midnight UTC. Leave March unset.”
Check the [preview of earlier cutoffs](../plugins/tedd/skills/obsidian-knowledge-graph/references/capture-schema.md#editing-a-confirmed-change-after-a-dispute).
If the preview still shows cards in March, stop and clarify the cutoff
before applying. If cards expire before March, the gap starts at expiry.
Review any overlap that undo would bring back.

In a refreshed v4 Obsidian view, **Current** and **Upcoming** use the same
effective dates as task context. The saved lifecycle still records which
statement replaced another. Check the dashboard's next refresh date before
using an offline page. Older versions can show a replacement as current early.

## Finish with a memory handoff

RC9.2 adds checked receipts and reminders to the saving
workflow below. See [host qualification](CLAUDE_CODE_QUALIFICATION.md#rc92-selective-saving)
before relying on reminders in your installation. Codex needs explicit trusted
hooks: follow the [Windows setup](WINDOWS_SETUP.md#check-handoff-hooks-in-a-test-installation)
or [Mac test setup](MACOS_TESTING.md#check-selective-saving-and-reminders).
Installing the portable plugin alone does not enable these reminders.

Before finishing work that used memory, Tedd selects lasting outcomes:

- Decisions, marked accepted or proposed.
- Approvals, attributed to the person who gave them.
- Verified results.
- Reusable fixes, with the symptom, cause, fix, verification, and when to use it.
- Concrete obligations with a known owner or date.
- Corrected facts, retaining the earlier record's history.

Tedd saves compatible outcomes together after reviewing the proposed records.
Your standing saving instruction covers ordinary milestones; it does not require
another approval each time. Uncertain items stay in the supported candidate
categories, with their uncertainty visible. Routine edits, repeated tests, and
conversation do not need saving.

The closing report uses this form:

```text
Memory: saved N (ids), candidates M (ids), not saved: <reason or none>
```

The counts refer to meaningful outcomes, not every supporting record created
alongside them. A saved proposal is still a proposal. "Nothing durable to save"
is a valid result; a failed or unverified save must be reported as pending.

When the handoff hooks are loaded and trusted, Claude can pause a normal ending
once so Tedd can finish that report. An honest pending result can end the turn;
the reminder cannot require a forbidden write. Codex warns without forcing a
continuation. Neither hook saves knowledge or reads a transcript.

An interrupted turn can leave one reminder for the next request. Tedd handles
the new request first and honors any new limits on saving. Resume and compaction
retain pending reminders; a fork or clear starts without the parent's reminder
and needs its own checked scope. A reminder is never permission to save.

### Choose what may be saved

You can set these limits in your request; no configuration flag is needed for
Tedd to honor them.

| Your instruction | What Tedd does |
| --- | --- |
| "Save useful project milestones." | Reviews and saves supported outcomes within the approved project scope, then checks them. |
| "Don't save this" or "use this once." | Excludes that content from memory. A private receipt may record that nothing was saved, without repeating the excluded detail. |
| "Keep this task read-only." | Reads approved records without changing graph memory. A private operational receipt or task tally is still permitted. |
| "Do not write any files." | Writes no memories, receipts, tally entries, or session state itself. Reports the missing receipt as pending because of your instruction. |

Hooks run before Tedd reads your prompt. To also prevent their automatic local
state writes, set `TEDD_NO_LOCAL_WRITES=1` in the host's environment before
starting it. For a terminal session on macOS or Linux:

```bash
TEDD_NO_LOCAL_WRITES=1 codex
```

Use `claude` instead of `codex` for Claude Code. In PowerShell, set the variable
first, then start either host from that window:

```powershell
$env:TEDD_NO_LOCAL_WRITES = '1'
codex
```

The PowerShell setting lasts for that window. Close it, or remove the variable
before starting a later session with `Remove-Item Env:TEDD_NO_LOCAL_WRITES`.
An already running desktop app needs to be restarted with the intended environment.
This opt-out silences Tedd's handoff hooks and disables its receipt commands;
it is not a filesystem restriction on the host or other tools.

## Find an older memory

Use the optional graph connection for memory search. Check that the connected
server advertises `search_memory`<!-- mcp:graph --> before following this procedure.

A long stream of successful checks can hide earlier decisions. If the
summary is cut short, Tedd can replace up to three checks with accepted
decisions and their recorded reasons. This applies when the subscription
selects one subject, alone or with that subject's own record ID. Any
other selector, including a named task, keeps the usual order. Always
use the approved selection unchanged.

If the count shows overdue work and neither reminders nor history identify
any of it, Tedd tries to show the first complete reminder. It uses spare
space first. One of the three checks above can give way if a decision has
not already used that space. The first six fitted records, first two
successful checks, shared checks and other summary sections stay.
If no reminder fits, use [focused review](../plugins/tedd/skills/obsidian-knowledge-graph/references/recall.md#review-what-is-waiting).
Search for a specific check or a decision you still need.

For a specific question about project history, ask
"Find the recorded logo approval for this project." Tedd can
search for `logo approved` within the task's existing subscription, which selects
the records that task may read. Search does not expand that selection; a
deliberately broad subscription remains broad.

Text searches match saved words without regard to case; similar meaning alone
is not a match. Search first looks for records that contain every word. For
`logo approved`, a record with both words is a full match. An exact record ID
takes priority. When updates repeat the same wording, Tedd can make room
for distinct evidence while keeping the newest updates in view. Reports
with different titles or wording can still fill the page. Try a more
specific search or continue to the next page.

If you learned a nickname later, search for it on its own. For example,
search for `Josie`, check which person it identifies, then try
`Josephine boarding passes` to find the original conversation. If two people
share the nickname, ask which one the user means.

When recent messages bury a commitment, a current topic search can bring one
open item near the top. Check who agreed to do what and whether it is still
open before acting.

For "Which logo do we use today?", Tedd favors current evidence among equally
close matches. For "Which logo did this replace?", ask for a history search.
On servers that offer `order`<!-- mcp:graph.search_memory -->, choose `history`
to bring earlier decisions and expired facts forward. Both searches can show
old and new records together. Check their dates and status. A planned change
alone cannot confirm that it happened.

After a multi-term search finds no full match, Tedd can try the remaining
terms individually. It drops single-character words and common words such as
`what` and `the` but keeps explicit prefixes. The list can still be empty.
In `match_mode: any_terms`, each hit lists its matched terms. Records matching
more distinct terms come first. Among equally close matches, an accepted
decision or open commitment with confirmed evidence can move up.
Treat a partial match as a lead to check: a record that matched `logo` but not
`approved` does not show that the logo was approved. To accept full matches
only, ask Tedd to search with `match`<!-- mcp:graph.search_memory --> set to `all`.

Partial matches are newer than the 1.2.0-rc.12 package, which returns an empty
list when a word is missing. Check [current availability](sources/qualification.md#current-availability)
before relying on them in your installation.

Search covers compact fields such as names, titles, aliases, summaries, and
values. It does not read archived documents or entire conversations. Only the
latest saved revision of an eligible record is searched.

Words are compared whole, so `approved` does not match `approval`. If word
endings explain a missing match, Tedd can retry once with an explicit prefix:
`logo approv*` finds both `logo approved` and `logo approval`. Use at least four
ASCII letters or digits after normalizing case, followed by one `*`, without
quotes or punctuation in that prefix. A full match still needs every other
word. `harbor*` could find both `harborstudio` and `harborside`; that does not
make them the same client. Try another relevant literal query if needed, while
preserving the project's scope and the meaning of the question.

If a page contains records and more evidence is needed, ask Tedd to
continue the same search. On servers that
offer `offset`<!-- mcp:graph.search_memory -->, Tedd can skip up to 100 results already shown.
For a change of plan, check the original decision and its replacement,
including their dates and reasons. If the record only says what changed,
leave the reason open.

Check each result's status and evidence before acting. A record can reliably
describe a proposed decision without establishing that anyone approved it.
The search result preserves that distinction. Sensitive records, records removed
by privacy controls, and records whose current content is unavailable are excluded;
the remaining output follows the graph's review-safe disclosure rules.

The server defaults to at most 10 records and 12,000 characters of
result-list JSON. The unreleased first scoped search requests one record
with up to 1,500 characters for that list. `result_count` counts records
returned. If `truncated: true`, a limit withheld matches. When this leaves
the list empty, Tedd should report that the match did not fit and stop
without retrying. An empty, untruncated result only tells you what this
search found. Even a match on every word may mention the topic without
answering the question.

Search does not save memories or mark inbox changes as read. The
[agent search reference](../plugins/tedd/skills/obsidian-knowledge-graph/references/recall.md#on-demand-mcp-search)
contains the request example, exact limits and result fields. Use
[saved-source checks](sources/usage.md#check-a-disputed-memory) when a
remembered claim is disputed.

## Check that memory reached the graph

After a milestone, ask Tedd to show which records it saved and to recall a
distinctive person, decision, or outcome from a separate task. A useful check
verifies the record's meaning and evidence, not just a successful command.

If the record is missing, distinguish these cases:

| What you find | What to check next |
| --- | --- |
| Present in chat, absent from saved memory | Was Tedd active? Was a capture attempted, refused, or left pending? Recover only supported facts from the relevant evidence. |
| Present in saved memory, absent from the Obsidian view | Check the selected vault, the graph revision used for the view, and whether privacy rules or the selected records exclude it. Ask Tedd to refresh the view if needed. |
| Present in notes, absent from Obsidian's graph display | Check the open vault, Obsidian search and graph filters, and note links. |

Check that the saved records contain the outcome itself, including important
conclusions. An archived source, an up-to-date Obsidian view, or a delivery
receipt can help you check those records, but does not replace them.

### Check a capture receipt

A handoff receipt is a private record of which graph changes a prompt saved.
It lives in `~/.codex/tedd/handoffs/`, outside the graph and Obsidian, and contains
identifiers and revisions rather than conversation text. Tedd creates it from
the capture journal, the graph's history of committed changes.

Ask Tedd to check the receipt for the current task and prompt:

| Result | Meaning |
| --- | --- |
| `verified` | The saved revisions and their original authorship match the graph's journal. Read the records too, to check that the important knowledge is there. |
| `agent_asserted` | Tedd reported nothing to save. This is an explanation, not proof of a graph write. |
| `pending` | The receipt is missing or could not be published. Check whether the memory itself was saved before attempting recovery. |
| `unverified` | The receipt does not match the journal or its ownership. Do not report it as proof of saving. |

If memory was saved but the receipt failed, repair the receipt from the existing
journal entry. Do not save the same knowledge again just to create a receipt.
A duplicate retry retains the original saving run and does not count as another
save. Receipt checking does not prove that Tedd selected every important outcome.

For manual checks, use the [receipt command reference](../plugins/tedd/skills/obsidian-knowledge-graph/references/capture-and-correction.md#optional-prompt-handoff-receipts).
It explains `capture --handoff`, `handoff --check`, and explicit reconstruction,
including the exact session, prompt, consumer, and agent identifiers they need.

## Recover a missed milestone

Ask Tedd to review the affected task and save the missing durable context. It should
reuse existing project and person identities, retain source references, distinguish
reported facts from independently verified state, and keep proposals separate from
accepted decisions. Repeated mentions alone do not establish a person's job title
or authority. Do not import an entire transcript or silently close old obligations.

Tedd should review the proposed capture before applying it, verify exact saved
records, validate the graph, and refresh the configured Obsidian view. Close or
navigate away from generated Obsidian tables, called Bases, before a refresh so
an open table cannot overwrite the new file with an older version. Larger
recoveries also require the independent review defined in the graph skill.

The exact procedures live in the [graph skill](../plugins/tedd/skills/obsidian-knowledge-graph/SKILL.md)
and [memory lifecycle](../plugins/tedd/skills/tedd/references/knowledge-graph-lifecycle.md).
