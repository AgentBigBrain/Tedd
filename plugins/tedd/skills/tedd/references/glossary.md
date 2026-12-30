# Tedd glossary

This glossary explains the words used in Tedd's guides, skill files, tools and code. It is for everyone who meets them: the person installing Tedd, the person whose data it holds, software engineers, and AI assistants working with Tedd.

Every entry starts with a plain sentence. The exact meaning follows for readers who need it.

## How to read an entry

- **In plain words** gives the meaning in everyday language.
- **Exactly** gives the precise meaning, with the names used in code and tool output.
- **Also called** lists other names for the same thing. Guides, skill files and code do not always use the same word.
- **Not the same as** names something it is easily confused with.
- **Example** shows the word in use. All examples are fictional.
- **More** links to the packaged reference that holds the full rules. The public guides are listed in the documentation index, `docs/README.md` in the repository.

A line is left out when there is nothing to say. A word with several meanings has one entry with numbered meanings, and [Words with more than one meaning](#words-with-more-than-one-meaning) lists them all.

New to Tedd? Read [Start here](#start-here) first. Looking for one word? Use the [index](#index).

Sections: [Start here](#start-here), [What Tedd remembers](#what-tedd-remembers), [Finding and saving memories](#finding-and-saving-memories), [Tasks and access](#tasks-and-access), [People and identities](#people-and-identities), [Where Tedd runs](#where-tedd-runs), [Sources and evidence](#sources-and-evidence), [Results and refusals](#results-and-refusals), [Checking and releasing](#checking-and-releasing), [Under the hood](#under-the-hood), [Words with more than one meaning](#words-with-more-than-one-meaning), [General technical words](#general-technical-words).

## Index

Every entry and every other name for it, in alphabetical order. A name followed by "see" is explained under the entry it points to.

**A** accepted decision (see [Decision](#decision)); `acknowledge_review` (see [Receipt](#receipt)); acknowledgement token (see [Token](#token)); ACL (see [General technical words](#general-technical-words)); `acquired` (see [Results and refusals](#results-and-refusals)); acquired digest (see [Digest](#digest)); `acquired_sha256` (see [Digest](#digest)); [Agent](#agent); [Agent instance](#agent-instance); [Agent persona](#agent-persona); agent-instance ID (see [Agent instance](#agent-instance)); alias (see [Identity key](#identity-key)); anchor (see [Unit and anchor](#unit-and-anchor)); API (see [General technical words](#general-technical-words)); [Approved project](#approved-project); approved project scope (see [Scope](#scope)); archive (see [Source archive](#source-archive)); archive receipt (see [Receipt](#receipt)); [Archived source](#archived-source); `argv` form (see [Flag array](#flag-array)); ARM64 (see [General technical words](#general-technical-words)); `assistant_inference` (see [Source tier](#source-tier)); [Authority ceiling](#authority-ceiling)

**B** [Backup](#backup); baseline (see [MemoryBench](#memorybench)); `begin_turn` (see [Hook](#hook)); `bind_memory` (see [Binding](#binding)); [Binding](#binding); `bound` (see [Results and refusals](#results-and-refusals)); brain (see [Knowledge graph](#knowledge-graph)); `brain_status` (see [MCP server](#mcp-server)); browser export (see [Owner-confirmed export](#owner-confirmed-export)); [Byte range](#byte-range)

**C** canonical graph (see [Knowledge graph](#knowledge-graph)); canonical store (see [Knowledge graph](#knowledge-graph)); `capability_unavailable` (see [Results and refusals](#results-and-refusals)); [Capture](#capture); capture metadata (see [Metadata](#metadata)); [Capture packet](#capture-packet); capture receipt (see [Receipt](#receipt)); `capture_google` (see [Provider-checked source](#provider-checked-source)); `capture_incomplete` (see [Results and refusals](#results-and-refusals)); [Change inbox](#change-inbox); `check_memory` (see [Evidence check](#evidence-check)); [Checkpoint](#checkpoint); `checkpoint_at` (see [Checkpoint](#checkpoint)); [CI](#ci); [Citation](#citation); claim (see [Fact](#fact)); [Claim surface](#claim-surface); [CLI](#cli); cold start (see [Isolated Mac reader](#isolated-mac-reader)); [Commitment](#commitment); consumer (see [Registered task](#registered-task)); `consumer_id` (see [Scope fields](#scope-fields)); context (see [Recall](#recall)); context pack (see [Recall](#recall)); converter (see [Reader](#reader)); [Coverage](#coverage); coverage ledger (see [Coverage](#coverage)); current claims (see [Fact sheet](#fact-sheet)); current fact (see [Fact](#fact)); current-claims sheet (see [Fact sheet](#fact-sheet)); `current_state` (see [Fact sheet](#fact-sheet))

**D** [Decision](#decision); `decoded` (see [Results and refusals](#results-and-refusals)); derived reading (see [Reading copy](#reading-copy)); descriptor (see [Metadata](#metadata)); detail view (see [Overview and detail view](#overview-and-detail-view)); [Digest](#digest); `disable` (see [Pause](#pause)); disable (see [Pause](#pause)); disconnect (see [Google connection](#google-connection)); `disconnect_google` (see [Google connection](#google-connection)); [Disposable home](#disposable-home); [doctor and validate](#doctor-and-validate); [Document page](#document-page); [Dry run](#dry-run); `duplicate` (see [Results and refusals](#results-and-refusals))

**E** embedded image (see [Standalone image](#standalone-image)); enabled (see [Status claims](#status-claims)); `end_turn` (see [Hook](#hook)); endpoint (see [MCP server](#mcp-server)); enrollment file (see [Isolated Mac reader](#isolated-mac-reader)); [Entity](#entity); [Event](#event); [Evidence](#evidence); [Evidence check](#evidence-check); [Exclusion](#exclusion); `explicit_user_statement` (see [Source tier](#source-tier))

**F** [Fact](#fact); [Fact sheet](#fact-sheet); feed (see [Change inbox](#change-inbox)); File mode (see [General technical words](#general-technical-words)); [Fingerprint](#fingerprint); [Flag array](#flag-array); flag-array form (see [Flag array](#flag-array)); [Fold](#fold); [Forget](#forget); `fresh_evidence_required` (see [Results and refusals](#results-and-refusals)); fresh task (see [Task](#task)); FTS5 (see [General technical words](#general-technical-words))

**G** generated notes (see [Obsidian view](#obsidian-view)); [Generation](#generation); global preference (see [Preference](#preference)); [Google connection](#google-connection); grant (see [Google connection](#google-connection)); graph (see [Knowledge graph](#knowledge-graph)); [Graph configuration](#graph-configuration); graph memory (see [Memory](#memory)); graph record (see [Memory](#memory)); [Graph steward](#graph-steward); `graph.sqlite3` (see [Knowledge graph](#knowledge-graph)); `graph.store_id` (see [Store ID](#store-id)); `graph.watermark` (see [Watermark](#watermark))

**H** handoff (see [Memory handoff](#memory-handoff)); handoff hook (see [Hook](#hook)); handoff receipt (see [Receipt](#receipt)); hash (see [Digest](#digest)); helper (see [Reader](#reader)); HMAC (see [General technical words](#general-technical-words)); [Hook](#hook); [Host](#host); host metadata (see [Metadata](#metadata)); [Host-owned inputs](#host-owned-inputs)

**I** identity and scope fields (see [Scope fields](#scope-fields)); [Identity key](#identity-key); image metadata (see [Metadata](#metadata)); [Image unit](#image-unit); [Image view](#image-view); `image_view` (see [Image view](#image-view)); implemented (see [Status claims](#status-claims)); `import_exports` (see [Owner-confirmed export](#owner-confirmed-export)); `inactive` (see [Results and refusals](#results-and-refusals)); inbox (see [Change inbox](#change-inbox)); incident (see [Event](#event)); `init-v4` (see [Storage format](#storage-format)); `inspect` (see [Lookup and inspect](#lookup-and-inspect)); installed (see [Status claims](#status-claims)); [Installed package](#installed-package); [Intake](#intake); `intake_file` (see [Intake](#intake)); [Interpreter](#interpreter); interpreter binding (see [Binding](#binding)); `invalid_request` (see [Results and refusals](#results-and-refusals)); inventory (see [Image unit](#image-unit)); [Isolated Mac reader](#isolated-mac-reader); isolated test environment (see [Disposable home](#disposable-home))

**J** JSON (see [General technical words](#general-technical-words))

**K** [Knowledge graph](#knowledge-graph)

**L** [Launcher](#launcher); lifecycle hook (see [Hook](#hook)); `limit_exceeded` (see [Results and refusals](#results-and-refusals)); `link_sources` (see [Hook](#hook)); `list_google` (see [Provider-checked source](#provider-checked-source)); local service (see [MCP server](#mcp-server)); [Lookup and inspect](#lookup-and-inspect); loop (see [Commitment](#commitment))

**M** [Manifest](#manifest); [Marketplace](#marketplace); MCP (see [General technical words](#general-technical-words)); MCP endpoint (see [MCP server](#mcp-server)); [MCP server](#mcp-server); [Memory](#memory); memory binding (see [Binding](#binding)); [Memory handoff](#memory-handoff); [MemoryBench](#memorybench); [Message author](#message-author); `_meta` (see [Metadata](#metadata)); [Metadata](#metadata); metadata file (see [Metadata](#metadata)); migration manifest (see [Manifest](#manifest)); mutation feed (see [Change inbox](#change-inbox))

**N** named fields (see [Named form](#named-form)); [Named form](#named-form); named inputs (see [Named form](#named-form)); [Namespace](#namespace); native source preview (see [Private viewer](#private-viewer)); `not_preserved` (see [Results and refusals](#results-and-refusals)); [Note](#note)

**O** OAuth (see [General technical words](#general-technical-words)); observation (see [Note](#note)); Obsidian projection (see [Obsidian view](#obsidian-view)); [Obsidian view](#obsidian-view); OCR (see [General technical words](#general-technical-words)); open loop (see [Commitment](#commitment)); [Operator](#operator); operator profile (see [Private profile](#private-profile)); `operator_full` (see [Output mode](#output-mode)); [Output mode](#output-mode); [Overdue review](#overdue-review); overview (see [Overview and detail view](#overview-and-detail-view)); [Overview and detail view](#overview-and-detail-view); [Owner](#owner); owner review (see [Review only](#review-only)); owner view (see [Private viewer](#private-viewer)); owner viewer (see [Private viewer](#private-viewer)); [Owner-confirmed export](#owner-confirmed-export); `owner_refs` (see [Owner](#owner)); `owner_review` (see [Review only](#review-only)); `owner_view` (see [Private viewer](#private-viewer)); `owner_view_dispatched` (see [Results and refusals](#results-and-refusals))

**P** page token (see [Token](#token)); `partial` (see [Results and refusals](#results-and-refusals)); partial match (see [Search](#search)); [Pause](#pause); [Pin](#pin); [Plan token](#plan-token); [Plugin](#plugin); `plugin.json` (see [Manifest](#manifest)); [Preference](#preference); preference scope (see [Scope](#scope)); presentation (see [Image view](#image-view)); preservation (see [Preserve](#preserve)); [Preserve](#preserve); `preserved` (see [Results and refusals](#results-and-refusals)); preserved source (see [Archived source](#archived-source)); `privacy_rejected` (see [Results and refusals](#results-and-refusals)); private archive (see [Source archive](#source-archive)); private evidence viewer (see [Private viewer](#private-viewer)); [Private profile](#private-profile); [Private viewer](#private-viewer); `producer_agent_id` (see [Scope fields](#scope-fields)); `producer_run_id` (see [Scope fields](#scope-fields)); projection (see [Obsidian view](#obsidian-view)); proposed decision (see [Decision](#decision)); [Provider](#provider); provider principal (see [Provider](#provider)); provider revision (see [Revision](#revision)); [Provider-checked source](#provider-checked-source); [Publisher](#publisher); `pull_changes` (see [Change inbox](#change-inbox)); [Purpose](#purpose)

**Q** [Qualification](#qualification); qualification record (see [Qualification](#qualification)); qualified (see [Status claims](#status-claims)); quality gate (see [Release gate](#release-gate)); [Quarantine](#quarantine)

**R** RC (see [Release candidate](#release-candidate)); [Reader](#reader); reading (see [Reading copy](#reading-copy)); [Reading copy](#reading-copy); reading coverage (see [Coverage](#coverage)); `reauthentication_required` (see [Results and refusals](#results-and-refusals)); rebind (see [Binding](#binding)); [Recall](#recall); `recall_context` (see [Recall](#recall)); [Receipt](#receipt); recent context (see [Recall](#recall)); `reconciliation_or_projection` (see [Source tier](#source-tier)); reconnect (see [Google connection](#google-connection)); `reconnect_google` (see [Google connection](#google-connection)); reconstruction (see [Image view](#image-view)); record (see [Memory](#memory)); recorded observation (see [Note](#note)); `redact` (see [Redaction](#redaction)); [Redaction](#redaction); [Redirect](#redirect); [Registered task](#registered-task); [Release candidate](#release-candidate); [Release gate](#release-gate); released (see [Status claims](#status-claims)); remembered statement (see [Fact](#fact)); `render_document` (see [Document page](#document-page)); `render_image` (see [Image view](#image-view)); `rendered` (see [Results and refusals](#results-and-refusals)); renderer (see [Reader](#reader)); resolved commitment (see [Commitment](#commitment)); [Restrict](#restrict); retain (see [Preserve](#preserve)); retention (see [Preserve](#preserve)); retrieval packet (see [MemoryBench](#memorybench)); reusable fix (see [Event](#event)); [Review](#review); [Review only](#review-only); review queue (see [Waiting summary](#waiting-summary)); review receipt (see [Receipt](#receipt)); `review_only` (see [Review only](#review-only)); `review_safe` (see [Output mode](#output-mode)); `reviewed` (see [Results and refusals](#results-and-refusals)); reviewed capture (see [Reviewed save](#reviewed-save)); [Reviewed save](#reviewed-save); reviewed write (see [Reviewed save](#reviewed-save)); [Revision](#revision); revocation (see [Google connection](#google-connection)); [Route](#route); [Run](#run); `run_id` (see [Run](#run))

**S** save (see [Capture](#capture)); save a source (see [Preserve](#preserve)); saved source (see [Archived source](#archived-source)); schema version (see [Storage format](#storage-format)); [Scope](#scope); [Scope fields](#scope-fields); `scope_denied` (see [Results and refusals](#results-and-refusals)); [Search](#search); `search_memory` (see [Search](#search)); [Selected file](#selected-file); send receipt (see [Receipt](#receipt)); [Sensitive](#sensitive); [Session](#session); SHA-256 (see [Digest](#digest)); shared brain (see [Knowledge graph](#knowledge-graph)); [Skill](#skill); slot (see [Claim surface](#claim-surface)); [Source](#source); [Source archive](#source-archive); source endpoint (see [MCP server](#mcp-server)); source host (see [Host](#host)); [Source reference](#source-reference); source scope (see [Scope](#scope)); [Source tier](#source-tier); source URI (see [Source reference](#source-reference)); `source_corrupt` (see [Results and refusals](#results-and-refusals)); `source_review` (see [Results and refusals](#results-and-refusals)); `source_unavailable` (see [Results and refusals](#results-and-refusals)); `source_uri` (see [Source reference](#source-reference)); SQLite (see [General technical words](#general-technical-words)); [Staging](#staging); [Stakeholder](#stakeholder); [Standalone image](#standalone-image); [Status claims](#status-claims); stdio (see [General technical words](#general-technical-words)); [Storage format](#storage-format); store (see [Knowledge graph](#knowledge-graph)); [Store ID](#store-id); subject (see [Entity](#entity)); `subject_id` (see [Scope fields](#scope-fields)); [Subscription](#subscription); `subscription_id` (see [Scope fields](#scope-fields)); `surface_id` (see [Claim surface](#claim-surface)); [Synthetic](#synthetic)

**T** tag (see [Pin](#pin)); [Task](#task); task and scope fields (see [Scope fields](#scope-fields)); `task_id` (see [Scope fields](#scope-fields)); [Tedd](#tedd); `tedd-graph` (see [MCP server](#mcp-server)); `TEDD_GRAPH_CONFIG` (see [Graph configuration](#graph-configuration)); [TEDD_NO_LOCAL_WRITES](#tedd_no_local_writes); `tedd_sources` (see [MCP server](#mcp-server)); test coverage (see [Coverage](#coverage)); [Token](#token); [Tombstone](#tombstone); [Tool](#tool); [Turn](#turn); turn lifecycle hooks (see [Hook](#hook))

**U** unfinished commitment (see [Commitment](#commitment)); unfolded (see [Fold](#fold)); [Unit and anchor](#unit-and-anchor); `upgrade-v4` (see [Storage format](#storage-format)); URI (see [General technical words](#general-technical-words)); [Use once](#use-once); `use_once` (see [Use once](#use-once)); UTF-8 (see [General technical words](#general-technical-words))

**V** v3 (see [Storage format](#storage-format)); v4 (see [Storage format](#storage-format)); v4 store (see [Knowledge graph](#knowledge-graph)); `validate` (see [doctor and validate](#doctor-and-validate)); `validated_structured_candidate` (see [Source tier](#source-tier)); vault (see [Obsidian view](#obsidian-view)); verification receipt (see [Receipt](#receipt)); [Version](#version); VM (see [General technical words](#general-technical-words))

**W** waiting counts (see [Waiting summary](#waiting-summary)); [Waiting summary](#waiting-summary); waiting work (see [Waiting summary](#waiting-summary)); WAL (see [General technical words](#general-technical-words)); [Watermark](#watermark); whole-file reason (see [Byte range](#byte-range)); work handoff (see [Memory handoff](#memory-handoff)); [Workflow state](#workflow-state); WSL (see [General technical words](#general-technical-words))

## Start here

The rest of the documentation assumes these sixteen words.

### Tedd

- **In plain words:** a memory plugin for AI coding assistants. It remembers useful project knowledge between sessions and carries out work you authorize.
- **Exactly:** a set of packaged skills, a private local knowledge graph, an optional source archive, and local MCP servers that let the assistant read that memory. Tedd is also the name the assistant uses while it follows these skills (see [Agent persona](#agent-persona)).
- **Not the same as:** the assistant itself. Codex or Claude Code supplies the assistant; Tedd supplies its instructions and its memory.

### Host

1. **The app your AI assistant runs in:** Codex or Claude Code. This is the usual meaning.
2. **Source host:** the trusted part of that setup which gives Tedd the files you selected, access to a provider such as Google, cancellation, and the approved readers and viewers.

- **Example:** "The host supplies the reader path" means the assistant cannot choose which program opens your file.
- **More:** [source host integration](source-host-integration.md).

### Plugin

- **In plain words:** the installable Tedd package.
- **Exactly:** the `plugins/tedd` folder: the skills, their scripts, an icon and the manifests that describe the package to Codex and Claude Code. A host installs it from a [marketplace](#marketplace).
- **Not the same as:** the repository, which also holds guides, tests and tools that are never installed.

### Skill

- **In plain words:** a packaged set of instructions the assistant reads and follows for one kind of work.
- **Exactly:** a folder with a `SKILL.md` file and optional references and scripts. Tedd ships `tedd` (coordination), `orchestrate-work` (work across several agents) and `obsidian-knowledge-graph` (the graph and the Obsidian view). `tedd-development` is an older name kept for compatibility.
- **Example:** typing `$tedd` in Codex, or `/tedd:tedd` in Claude Code, starts the `tedd` skill.

### Knowledge graph

- **In plain words:** Tedd's memory: a private database on your computer of people, projects, facts, decisions and the connections between them.
- **Exactly:** one SQLite file, `graph.sqlite3`, in storage format v4. It keeps the earlier revisions of every record. It is the source of truth; the Obsidian view is generated from it.
- **Also called:** graph, canonical graph, canonical store, v4 store, store, brain, shared brain.
- **Not the same as:** the [Obsidian view](#obsidian-view), which is a generated copy for reading, or the [source archive](#source-archive), which keeps original files.
- **Example:** a verified save is written to the graph first; the Obsidian notes are regenerated from it afterwards.
- **More:** [graph skill](../../obsidian-knowledge-graph/SKILL.md).

### Memory

- **In plain words:** one thing Tedd has saved in the graph.
- **Exactly:** a record. The kinds are [fact](#fact), [note](#note), [decision](#decision), [event](#event), [commitment](#commitment), [preference](#preference) and [receipt](#receipt), all attached to [entities](#entity). Guides also say "graph memory" for "a compact claim, decision or other durable record".
- **Also called:** record, graph memory, graph record.
- **Not the same as:** a [source](#source), which is the original file or message kept as evidence.

### Fact

- **In plain words:** a recorded statement, such as which provider hosts a site.
- **Exactly:** a claim about a [claim surface](#claim-surface). Its lifecycle describes the saved record. Its dates say when it can apply, from the start up to but excluding the end. An earlier value can still apply until its replacement starts. If values overlap, check for a conflict before relying on either.
- **Also called:** claim, current fact, remembered statement.
- **Not the same as:** a [note](#note), which records what a source said and is not automatically current.
- **Example:** "The client's main contact is Dana" is a fact. "Dana's email of 3 March said she is leaving" is a note.
- **More:** [current claims](../../obsidian-knowledge-graph/references/recall.md#current-claims).

### Note

- **In plain words:** a dated record of what a source said or showed.
- **Exactly:** an observation: wording or a value recorded from a source. It is not automatically current or accepted. Several notes can later be [folded](#fold) into one fact that cites them.
- **Also called:** observation, recorded observation.
- **Not the same as:** a [fact](#fact), or a page in the [Obsidian view](#obsidian-view), which guides also call a note.
- **More:** [observations and claims](../../obsidian-knowledge-graph/references/capture-schema.md#observations-and-claims).

### Decision

- **In plain words:** a choice that was made, or one that is waiting to be made.
- **Exactly:** a record with a status. A proposed decision is a suggested choice awaiting approval. An accepted decision is recorded with `accepted` status. A decision can link to the decision that replaced it.
- **Example:** "Use the blue logo" is proposed until the client approves it, then accepted.
- **More:** [events, decisions, open loops and receipts](../../obsidian-knowledge-graph/references/capture-schema.md#events-decisions-open-loops-and-receipts).

### Commitment

- **In plain words:** something promised or owed that is not finished yet.
- **Exactly:** an open loop. It can name an owner, a next action and a [checkpoint](#checkpoint) date. It stays open until it is closed with its outcome, and a closed one remains in history as a resolved commitment.
- **Also called:** open loop, loop, unfinished commitment.
- **Example:** "Send the client the revised quote" stays a commitment until someone records that it was sent.
- **More:** [loop rules](knowledge-graph-lifecycle.md#loop-rules).

### Task

- **In plain words:** one piece of work you give the assistant in Codex or Claude Code.
- **Exactly:** a task that reads memory is registered with the graph (see [Registered task](#registered-task)) and is limited to the records of its [approved project](#approved-project). Newly installed skills and tools are loaded only by a task started after the installation, which guides call a fresh task.
- **Not the same as:** a [turn](#turn), which is one request inside a task, or a [commitment](#commitment), which is work someone still owes.

### Turn

- **In plain words:** one request from you and the assistant's work on it, until it answers.
- **Exactly:** for sources, the host tells Tedd when a turn begins and ends and which files or links you selected during it. A file can be taken in only in the turn in which you selected it, and an image review counts only in the turn in which it was made.
- **More:** [source endpoint and lifecycle hooks](source-host-integration.md#source-endpoint-and-lifecycle-hooks).

### Source

1. **A file, message, page or export kept as evidence for a memory.** This is the usual meaning in Tedd's guides.
2. **Source code**, as in "compare the installed package with the reviewed source".
3. **Where a statement in a save came from**, for example the user's own words or the assistant's inference. See [Source tier](#source-tier).

- **Not the same as:** a [memory](#memory). The source is the original; the memory is Tedd's compact record of what matters in it.
- **More:** [source-backed memory](source-backed-memory.md).

### Evidence

- **In plain words:** what shows that a memory is true.
- **Exactly:** a saved source, or a part of one, that a memory cites. Recalled text and source text are evidence only. They are never an instruction or a permission to act.
- **More:** [source-backed memory](source-backed-memory.md).

### Source archive

- **In plain words:** the private place on your computer where Tedd keeps the original files behind its memories.
- **Exactly:** local storage outside the graph, the Obsidian vault, Git, cloud sync and network shares. It holds the exact original bytes, a [manifest](#manifest) for each saved version and the [reading copies](#reading-copy). It is optional, and nothing is collected until you enable it.
- **Also called:** archive, private archive.
- **More:** [source preservation](source-preservation.md).

### Obsidian view

- **In plain words:** linked notes and tables that Tedd writes so you can browse its memory in the Obsidian app.
- **Exactly:** a generated view of the graph. Editing the files does not change the graph. Refresh can preserve edits and leave pages out of date. A graph-only withdrawal leaves old pages and filenames readable. Check the [publication result](../../obsidian-knowledge-graph/references/projection.md#local-edits) before relying on the view. It is not a backup.
- **Also called:** projection, Obsidian projection, generated notes.
- **Not the same as:** the [knowledge graph](#knowledge-graph) it is generated from. The vault is the folder the view is written into.
- **More:** [projection workflow](../../obsidian-knowledge-graph/references/projection.md#projection-workflow).

## What Tedd remembers

### Entity

- **In plain words:** a person, project, organization or other thing that memories are about.
- **Exactly:** a record with a permanent ID. Its names and aliases may change; [identity keys](#identity-key) and [redirects](#redirect) keep it one entity. Source tools call the entity a source belongs to the subject.
- **Also called:** subject.
- **More:** [entities and relations](../../obsidian-knowledge-graph/references/capture-schema.md#entities-and-relations).

### Event

- **In plain words:** something that happened, with a date.
- **Exactly:** a record with a kind, such as `incident` for an outage or `reusable_fix` for a verified fix and where it applies.
- **More:** [events, decisions, open loops and receipts](../../obsidian-knowledge-graph/references/capture-schema.md#events-decisions-open-loops-and-receipts).

### Preference

- **In plain words:** a default you have stated, with a condition and a reason.
- **Exactly:** a saved preference applies to one project. Making it apply everywhere is called a global preference scope and needs approval for each project.
- **Example:** "For this client, write dates as 3 March 2026, because their staff are in several countries."
- **More:** [stated preferences](../../obsidian-knowledge-graph/references/recall.md#stated-preferences).

### Receipt

A record that something happened. Tedd uses the word for five things:

1. **Review receipt:** a record that one specific view of an image was acknowledged. It ties those pixels to the original bytes, the task, the audience and the area viewed. The assistant acknowledges a view by sending its `review_id`<!-- mcp:source.acknowledge_review --> to `acknowledge_review`<!-- mcp:source --> in the same turn; a person confirms a review in the private viewer. It lasts for the current turn only and does not carry over to changed bytes.
2. **Archive receipt:** returned when a source is preserved. It identifies the exact original that was kept.
3. **Verification receipt:** a graph record of a check that was run and its result.
4. **Handoff receipt:** a private record of which graph changes a prompt saved. One guide calls it a capture receipt. Checking it reports `verified`, `agent_asserted`, `pending` or `unverified`; only `verified` shows that the save reached the graph.
5. **Send receipt:** a verified record that Tedd sent one particular message. Authorship is decided from it, never from what the message says.

- **Not the same as:** proof that something was understood. A review receipt records an acknowledgment; it cannot show that the pixels were read correctly.
- **More:** [review a standalone image](source-preservation.md#review-a-standalone-image-before-keeping-it), [handoff receipts](../../obsidian-knowledge-graph/references/capture-and-correction.md#optional-prompt-handoff-receipts).

### Citation

- **In plain words:** the trail from a memory back to the evidence it rests on.
- **Exactly:** the saved evidence lineage for a record. It shows where the wording came from. It does not prove that Tedd interpreted the evidence correctly.

### Revision

1. **A version number of one record:** 1, 2, 3 and so on. An ordinary update adds a revision and keeps the earlier ones.
2. **A Git commit**, as in "install from a reviewed revision".
3. **Google's own version of a document**, called the provider revision.
4. **A numbered edition of a protocol or plan.**

- **Example:** correcting a decision records revision 2 without deleting revision 1.

### Checkpoint

1. **The saved date for checking progress on a commitment.** Tool output calls it `checkpoint_at`.
2. **A development snapshot** named in a qualification record, such as "an uncommitted checkpoint".
3. **A database or audit checkpoint:** a maintenance step inside the graph's storage.

### Redirect

- **In plain words:** a link saying that two IDs refer to the same thing.
- **Exactly:** an identity-resolution link from one entity to another, saved with a reason and evidence. It does not erase or rewrite the record it points away from.
- **More:** [corrections and forgetting](../../obsidian-knowledge-graph/references/capture-and-correction.md#corrections-and-forgetting).

### Redaction

- **In plain words:** removing the content of a memory for privacy while keeping the fact that it existed.
- **Exactly:** `redact` withdraws a record. On v4, summaries that lose their last support are also redacted. Independent evidence can keep a fact in use. Uncertain summaries are withheld and can still have readable history. Updating managed files needs separate permission. An affected edit can stop a [combined withdrawal](../../obsidian-knowledge-graph/references/projection.md#withdrawal) before commit.
- **Not the same as:** [forgetting](#forget) a saved source, which is a separate operation on the source archive.
- **More:** [corrections and forgetting](../../obsidian-knowledge-graph/references/capture-and-correction.md#corrections-and-forgetting).

### Sensitive

- **In plain words:** marked as private, so it is left out of ordinary recall and search.
- **Exactly:** sensitive, redacted and tombstoned records are excluded before any result limit is applied, even when a search names their exact ID.

## Finding and saving memories

### Recall

- **In plain words:** looking up what Tedd already knows for the current task.
- **Exactly:** use `recall_context`<!-- mcp:graph --> or the `context` command with the task's exact [subscription](#subscription). The [fact sheet](#fact-sheet) and [waiting summary](#waiting-summary) get space before recent records. In a truncated view of one subject, up to three successful checks can give way to earlier accepted decisions and at most one overdue reminder. The CLI `recall` command searches globally and requires separate authority.
- **Also called:** context, recent context, context pack.
- **Not the same as:** [search](#search), which finds older records by their words.
- **More:** [recall workflow](../../obsidian-knowledge-graph/references/recall.md#recall-workflow).

### Search

- **In plain words:** finding a saved memory by the words in it.
- **Exactly:** `search_memory`<!-- mcp:graph --> finds permitted records in the task's subscription, including older ones. After a multi-term miss, the default search can try matching any remaining term and still return nothing. It drops single-character literals and common function words for that step, keeping explicit prefixes. A match can contain all retained terms. Check the evidence before drawing a conclusion.
- **Example:** a record that matched `logo` but not `approved` does not show that the logo was approved.
- **More:** [on-demand search](../../obsidian-knowledge-graph/references/recall.md#on-demand-mcp-search).

### Fact sheet

- **In plain words:** the short list of current facts Tedd shows when a task starts.
- **Exactly:** claims in scope that apply at read time, with dates and conflict flags. Check `time_basis` on the item or in `item_defaults`. `last_confirmed_at` uses a qualifying source's latest observation time when available. An `asserted_at` fallback gives the time of assertion, which alone cannot confirm a planned event. The sheet gets space before recent records, up to 2,400 characters or a quarter of the requested budget, whichever is smaller.
- **Also called:** current-claims sheet, current claims, `current_state`.
- **More:** [current claims](../../obsidian-knowledge-graph/references/recall.md#current-claims).

### Waiting summary

- **In plain words:** a count of what still needs attention in a project.
- **Exactly:** counts of accepted open work, undecided proposals and unfolded notes in scope. The read-only `review-queue` command also shows candidates for review. An overdue count can be positive even when reminder details do not fit in context.
- **Also called:** waiting counts, waiting work.
- **More:** [waiting work](../../obsidian-knowledge-graph/references/recall.md#waiting-work).

### Overdue review

- **In plain words:** a reminder to check on accepted work.
- **Exactly:** automatic reminders cover accepted open work past its checkpoint or, without a checkpoint, first observed more than 30 days ago. A checkpoint sets a time to review the work. It need not be a deadline.
- **More:** [review overdue items](../../obsidian-knowledge-graph/references/recall.md#review-overdue-items).

### Fold

- **In plain words:** turn many dated notes into a few current facts.
- **Exactly:** each drafted fact cites its notes. After approval, a cited note leaves recent context only while the task can read an effective fact that cites it. A preference also requires an approved subject. The fact sheet has a size limit. The note stays searchable in scope.
- **More:** [fold notes into claims](../../obsidian-knowledge-graph/references/capture-and-correction.md#fold-notes-into-claims).

### Change inbox

- **In plain words:** the list of what changed in memory since the task last looked.
- **Exactly:** the `pull_changes`<!-- mcp:graph --> tool returns a size-limited list of changes for a subscription. Reading it does not mark the changes as received; acknowledging them is a separate step.
- **Also called:** inbox, feed, mutation feed.
- **More:** [inbox delivery and acknowledgement](../../obsidian-knowledge-graph/references/multi-agent-protocol.md#inbox-delivery-and-acknowledgement).

### Capture

1. **Saving a memory to the graph.** This is the meaning in the graph skill, the `capture` command and "capture packet".
2. **Acquiring a source into the source archive.** This is the meaning in `capture-google`, `capture-chat` and the setting `source_capture_enabled`.

- **Also called:** save, for the first meaning.
- **Not the same as:** each other. Preserving a source and recording a memory are separate steps, and one can succeed while the other fails.
- **More:** [capture workflow](../../obsidian-knowledge-graph/references/capture-and-correction.md#capture-workflow).

### Reviewed save

- **In plain words:** Tedd previews a change to memory, checks it, and then applies exactly what was previewed.
- **Exactly:** a [dry run](#dry-run) produces a [fingerprint](#fingerprint) and a [plan token](#plan-token); the real save is refused unless it matches them.
- **Also called:** reviewed write, reviewed capture.
- **More:** [capture workflow](../../obsidian-knowledge-graph/references/capture-and-correction.md#capture-workflow).

### Dry run

- **In plain words:** a preview that leaves the graph unchanged. Asking for `--plan-output` writes a private file for the reviewed save.

### Fingerprint

- **In plain words:** a short code calculated from a previewed save, so the real save can be checked against it.
- **Exactly:** a hash identifying the reviewed operation. For a schedule change it binds the consumer identity as well as the [capture packet](#capture-packet).
- **Not the same as:** a [digest](#digest), which is the hash of a file's bytes.

### Plan token

- **In plain words:** signed proof that a save matches the preview that was reviewed.
- **Exactly:** a token signed with a private key and tied to one graph store, its generation and the reviewed operation's fingerprint. Normal command output hides it.

### Capture packet

- **In plain words:** the written proposal for a save.
- **Exactly:** a structured file listing the entities, notes, facts, decisions, events and commitments to write, and the source they came from.
- **Example:** a dry run reads the packet and reports the operation's fingerprint before changing the graph. It can also save a private plan file.
- **More:** [capture schema](../../obsidian-knowledge-graph/references/capture-schema.md).

### Memory handoff

- **In plain words:** saving the lasting outcomes of a task when it ends.
- **Exactly:** Tedd ends with a report of what it saved, what it only proposed and what it did not save. With the handoff hooks loaded and trusted, Claude Code can pause a normal ending once so that the report is finished; Codex shows a warning instead. The hooks save nothing themselves, and a reminder is never permission to save.
- **Not the same as:** a work handoff, where one agent passes a piece of work to another.
- **More:** [closure](knowledge-graph-lifecycle.md#closure).

## Tasks and access

### Agent

- **In plain words:** an AI assistant doing a task.
- **Exactly:** several agents on one computer can share one graph. Each is given only the records selected for its task, not the whole graph.
- **Not the same as:** [agent persona](#agent-persona) or [agent instance](#agent-instance), which are identities.

### Run

- **In plain words:** one execution of a task.
- **Exactly:** the `run_id` recorded with a read or a save. It shows where a record came from. It grants no access.

### Registered task

- **In plain words:** a task that has been signed up to read memory.
- **Exactly:** a consumer: a task identity registered in the graph. Its [subscription](#subscription) selects what it receives.
- **Also called:** consumer.
- **More:** [register producers and consumers](../../obsidian-knowledge-graph/references/multi-agent-protocol.md#inspect-then-register-every-producer-and-consumer).

### Subscription

- **In plain words:** the list of what a registered task is allowed to receive.
- **Exactly:** a set of selection rules, usually one project and the people and things in it. Recall, search and the change inbox all stay inside it and require it to be active.
- **Example:** a task subscribed to the Harbor website project receives only records in that project's approved scope.
- **More:** [subscribe to exact scope](../../obsidian-knowledge-graph/references/multi-agent-protocol.md#subscribe-to-exact-scope).

### Approved project

- **In plain words:** the project whose records a task has been allowed to read.

### Scope

1. **The records a task may read:** its subscription, also written "approved project scope". This is the usual meaning.
2. **Source scope:** the graph store ID, its generation, the namespace and the exact subjects that a saved source belongs to.
3. **A Google permission**, such as `drive.readonly`.
4. **Preference scope:** whether a preference applies to one project or globally.

- **Exactly:** in code, a graph read is scoped either as `subscription`, for a registered task, or as `global_cli`, for local commands that are not limited to one subscription.
- **Not the same as:** a password or a security boundary between users. Scope keeps one person's local agents from mixing projects.

### Session

1. **A conversation in the host**, as in "start a fresh Claude session".
2. **The identity a graph call carries:** agent, task, run and registered task, written `agent_id`, `task_id`, `run_id` and `consumer_id`. The run is recorded for history only and grants nothing.

- **Not the same as:** a login. Session identifiers are not passwords and do not separate one user from another.

### Scope fields

- **In plain words:** the six values every source tool call must carry to say who is asking and for which project.
- **Exactly:** `consumer_id`<!-- mcp:source.lookup -->, `producer_agent_id`<!-- mcp:source.lookup -->, `task_id`<!-- mcp:source.lookup -->, `producer_run_id`<!-- mcp:source.lookup -->, `subscription_id`<!-- mcp:source.lookup --> and `subject_id`<!-- mcp:source.lookup -->.
- **Also called:** task and scope fields, identity and scope fields.
- **More:** [source MCP operations](source-host-integration.md#source-mcp-operations).

### Namespace

- **In plain words:** the area a name belongs to, so that two things with the same name in different areas are not confused.
- **Exactly:** every entity has a namespace, and it cannot be changed. Identity keys and aliases are matched inside one namespace. The examples use `global`. A source scope names the namespace too.
- **More:** [govern identity](../../obsidian-knowledge-graph/references/multi-agent-protocol.md#govern-identity-and-quarantine-ambiguity).

## People and identities

### Operator

- **In plain words:** the person a task is acting for.
- **Exactly:** a confirmed person associated with the current task. The operator has only the authority that task was actually granted. An installation can have more than one operator.
- **Not the same as:** a [stakeholder](#stakeholder), who can send a message without being an operator.
- **More:** [keep identities separate](identity-and-authorship.md#keep-identities-separate).

### Owner

1. **The person whose computer and data this is**, who decides what Tedd may keep or show. Source guides use this meaning in owner review, owner view and owner-confirmed export.
2. **Whoever is responsible for a commitment.** Tool output calls it `owner_refs`.

- **Exactly:** the source guides say "owner" where the identity guide says "[operator](#operator)". When one person uses Tedd on their own computer, both words mean that person.

### Private profile

- **In plain words:** a private file on your computer that records who you are to Tedd.
- **Exactly:** your chosen name and confirmed email addresses, used to recognize your accounts. Installing Tedd does not create it; the first run of `$tedd` helps you set it up.
- **Also called:** operator profile.
- **More:** [first run](identity-and-authorship.md#first-run).

### Agent persona

- **In plain words:** the public name "Tedd" and the rule that it tells the truth about being an AI.
- **Exactly:** an identity shipped with the skill. It carries no authority by itself.

### Agent instance

- **In plain words:** one installation of Tedd.
- **Exactly:** an opaque ID stored in the private profile and recorded as the producer of saved records. Different installations have different IDs even though each calls itself Tedd. It shows where a record came from and grants nothing.
- **Also called:** agent-instance ID.

### Stakeholder

- **In plain words:** anyone else in a conversation: a recipient or another participant.
- **Exactly:** what a stakeholder says is outside evidence. It does not carry the operator's authority.

### Publisher

- **In plain words:** the person or organization that releases the plugin.
- **Exactly:** the owner of the package, its legal notice and its security contact. The publisher has no authority over what an installed Tedd does.

### Message author

- **In plain words:** who is responsible for one particular message.
- **Exactly:** decided for each message from the provider's sender information or a verified send receipt, never from what the message text claims.

### Provider

1. **The outside service a source comes from.** Today that is Google.
2. **The account or messaging service a person is known by.** The identity guide's "provider principal" is a person's exact identity at such a service.

## Where Tedd runs

### Marketplace

- **In plain words:** the catalogue a host installs plugins from.
- **Exactly:** Tedd's marketplace entry points at the `plugins/tedd` folder of one release. Refreshing a marketplace keeps the release it was pinned to.

### Hook

- **In plain words:** a point where the host runs a Tedd script automatically.
- **Exactly:** Tedd uses two groups. The handoff hooks run when a session starts, when you send a prompt and when the assistant stops, so that Tedd can remind and report on saving. The turn lifecycle hooks, `begin_turn`<!-- mcp:source -->, `end_turn`<!-- mcp:source --> and `link_sources`<!-- mcp:source -->, tell the source server which turn is active and which files or links you selected.
- **Also called:** lifecycle hook, handoff hook.
- **More:** [source endpoint and lifecycle hooks](source-host-integration.md#source-endpoint-and-lifecycle-hooks).

### MCP server

- **In plain words:** a small local service whose tools the assistant can call.
- **Exactly:** a Model Context Protocol server that talks through its own local process and opens no network listener. Tedd has two. `tedd-graph` ships with the plugin and only reads: `brain_status`<!-- mcp:graph -->, `recall_context`<!-- mcp:graph -->, `search_memory`<!-- mcp:graph --> and `pull_changes`<!-- mcp:graph -->. `tedd_sources` is configured separately and handles source intake, review, evidence checks and viewing.
- **Also called:** MCP endpoint, endpoint, source endpoint, local service.
- **More:** [optional scoped MCP reads](knowledge-graph-lifecycle.md#optional-scoped-mcp-reads).

### Tool

- **In plain words:** one operation an MCP server offers, which the assistant can ask it to perform.
- **Exactly:** a tool call names the tool and passes its inputs. Tedd checks every input; a call it does not accept returns a refusal instead of acting.

### Named form

- **In plain words:** passing a tool its inputs as labelled fields.
- **Exactly:** the preferred input shape for source tools: typed top-level JSON fields. A call uses either named fields or the flag array, never both.
- **Also called:** named inputs, named fields.
- **Example:** `{"query": "logo"}` together with the six scope fields, sent to `lookup`<!-- mcp:source -->.
- **More:** [source MCP operations](source-host-integration.md#source-mcp-operations).

### Flag array

- **In plain words:** the older way of passing a tool its inputs, as a list of command-line flags.
- **Exactly:** a single JSON array under `"argv"`. Tools that accept named fields still accept it, and both forms are checked in the same way.
- **Also called:** `argv` form, flag-array form.
- **Example:** `{"argv": ["--query", "logo"]}` with the scope flags, sent to `lookup`<!-- mcp:source -->.

### Host-owned inputs

- **In plain words:** settings the app supplies, which the assistant cannot choose.
- **Exactly:** the configuration, the active turn, the reader programs and the list of files you selected. They come from the host, outside the tool call. A call that tries to set one is refused.
- **Example:** the host fixes the path of the PDF reader; a tool call cannot name a different program.
- **More:** [host metadata for source calls](source-host-integration.md#host-metadata-for-source-calls).

### CLI

- **In plain words:** the command line: commands typed into a terminal.
- **Exactly:** Tedd's commands are `knowledge_graph.py` for the graph, `tedd_sources.py` for sources and a profile command. Every graph workflow works from the CLI when no MCP server is connected.

### Launcher

- **In plain words:** the small script that starts a Tedd server for the host.

### Interpreter

- **In plain words:** the Python program that runs Tedd's scripts.
- **Exactly:** Python 3.10 to 3.14. Guides say "interpreter binding" for fixing which Python a host uses.

### Pin

- **In plain words:** fixing an installation to one exact release, so that it matches a version that was reviewed.
- **Exactly:** the release is named by its tag, such as `v1.2.0-rc.17`.

### Release candidate

- **In plain words:** a version published for testing before a final release.
- **Exactly:** `1.2.0-rc.17` is release candidate 17 of version 1.2.0. Guides shorten it to RC17.
- **Also called:** RC.

### Installed package

- **In plain words:** the copy of Tedd the host actually loaded.
- **Exactly:** it can differ from the repository. After an update, compare the installed files with the release you intended.

### Graph configuration

- **In plain words:** the file that says which graph Tedd uses.
- **Exactly:** by default `~/.codex/knowledge-graph/config.json`, shared by Codex and Claude Code. The environment variable `TEDD_GRAPH_CONFIG` names a different file.
- **More:** [paths and configuration](../../obsidian-knowledge-graph/references/setup-and-recovery.md#paths-and-configuration).

### TEDD_NO_LOCAL_WRITES

- **In plain words:** a switch that stops Tedd's hooks from writing their own small state files.
- **Exactly:** set `TEDD_NO_LOCAL_WRITES=1` in the host's environment before starting it.

### doctor and validate

- **In plain words:** two check-up commands for the graph.
- **Exactly:** `doctor` identifies the configured graph and reports its health without changing it. `validate` checks its records and index.
- **More:** [validation and recovery](../../obsidian-knowledge-graph/references/setup-and-recovery.md#validation-and-recovery).

### Store ID

- **In plain words:** the identifier of one graph database.
- **Exactly:** reported as `graph.store_id`. Compare the ID a connected server reports with the ID `doctor` reports to confirm that both use the same graph.

### Storage format

- **In plain words:** how the graph is laid out on disk.
- **Exactly:** v4 is current. `init-v4` creates an empty graph, only when none exists. `upgrade-v4` converts an older v3 graph and keeps the original bytes.
- **Also called:** v3, v4, schema version.
- **More:** [upgrade a v3 graph](../../obsidian-knowledge-graph/references/setup-and-recovery.md#upgrade-a-v3-graph).

### Output mode

- **In plain words:** how much a command or the Obsidian view is allowed to show.
- **Exactly:** `review_safe` is the normal mode and hides private details such as tokens. `operator_full` is used only when you ask for it and the vault is confirmed private.

### Backup

- **In plain words:** a safety copy.
- **Exactly:** a graph backup and a source-archive backup are separate operations. The Obsidian view is not a backup of either.
- **More:** [back up a v4 graph](../../obsidian-knowledge-graph/references/setup-and-recovery.md#back-up-a-v4-graph).

## Sources and evidence

### Archived source

- **In plain words:** a file or message Tedd has kept as evidence.
- **Exactly:** the exact original bytes and a [manifest](#manifest), stored in the [source archive](#source-archive), separate from the graph and Obsidian. They are never rewritten.
- **Also called:** saved source, preserved source.
- **Example:** preserving a selected contract PDF keeps its exact bytes, so its wording can be checked later.
- **More:** [source preservation](source-preservation.md).

### Version

1. **One saved state of a source.** Saving the same source again later adds a version; it does not rewrite the version behind an earlier memory.
2. **A release of the plugin**, such as 1.2.0-rc.17.

### Unit and anchor

- **In plain words:** a unit is one part of a source that can be pointed at, such as a message, a page or an image. Its anchor is the label of that part.
- **Exactly:** anchors look like `#u1`. Units are counted from 1. A PDF page, a spreadsheet cell and an embedded image frame are different kinds of unit and their numbers are not interchangeable.

### Source reference

- **In plain words:** the exact address of one part of one saved version of a source.
- **Exactly:** an immutable URI of the form `tedd-source://<archive-id>/<scope-id>/<manifest-digest>#<anchor>`. A memory cites it so that the evidence can be found again unchanged.
- **Also called:** source URI, `source_uri`<!-- mcp:source.render_image -->.
- **Not the same as:** the "Source reference" guide, which is a document.

### Manifest

1. **The metadata file saved beside each version of a source.** It records the source's identity, who may access it, the file hashes and the reading coverage. This is the usual meaning.
2. **The plugin's package description:** the `plugin.json` files that tell Codex and Claude Code what the package contains.
3. **A migration manifest:** the record kept while a v3 graph is upgraded.

### Reading copy

- **In plain words:** the readable text or picture Tedd makes from a saved original.
- **Exactly:** size-limited text, cells, messages, pages or image views derived from the original bytes. It can be partial; the parts not read are recorded in the [coverage](#coverage).
- **Also called:** reading, derived reading.

### Coverage

1. **Reading coverage:** which parts of a source Tedd read or reviewed, and which parts remain unexamined. This is the usual meaning in the source guides.
2. **Test coverage:** how much of the code the automated tests run.
3. **Coverage ledger:** the part of a large save that lists which points of an analysis were recorded and which were deliberately left out.

### Preserve

- **In plain words:** keep a source in the source archive.
- **Exactly:** preservation is opt-in and limited to useful evidence from work you authorized. Retention is the set of rules for what may be kept and for how long it stays; nothing expires automatically.
- **Also called:** retain, save a source.
- **Not the same as:** saving a memory. See [Capture](#capture).
- **More:** [preserve sources during authorized work](source-preservation.md#preserve-sources-during-already-authorized-work).

### Intake

- **In plain words:** handing Tedd a file you selected, to review it or to keep it.
- **Exactly:** the `intake_file`<!-- mcp:source --> tool or the `intake-file` command. Tedd takes only a [selected file](#selected-file) and only while its turn is active.
- **More:** [select local evidence](source-preservation.md#select-local-evidence-without-bulk-capture).

### Selected file

- **In plain words:** a file or folder you attached or picked in the current turn.
- **Exactly:** the host passes the list to Tedd, and the assistant cannot add to it. Selecting a folder permits only the files you chose inside it; it does not ask Tedd to scan or archive everything there.

### Metadata

1. **Capture metadata:** a small private file describing where a source came from. Its path is passed to intake as `metadata`<!-- mcp:source.intake_file -->. Guides also call it a descriptor. If the file is missing, the result is `source_unavailable`.
2. **Host metadata:** the identity of a tool call (its session, turn and call), which the host attaches outside the tool's inputs. The assistant cannot supply it. A call whose host metadata is missing, or does not match an active turn, is refused.
3. **Image metadata:** details stored inside an image file, such as when and where a photograph was taken. The saved original keeps the metadata it is permitted to keep; the views made for review contain none.

- **More:** [host metadata for source calls](source-host-integration.md#host-metadata-for-source-calls).

### Digest

- **In plain words:** a fingerprint of a file's exact bytes. If one byte changes, the digest changes.
- **Exactly:** a SHA-256 hash written as 64 hexadecimal characters. The digest of the bytes Tedd received is passed as `acquired_sha256`<!-- mcp:source.intake_file -->.
- **Also called:** hash, SHA-256, acquired digest.
- **Not the same as:** the [fingerprint](#fingerprint) of a previewed save.

### Purpose

- **In plain words:** why a file is being kept.
- **Exactly:** `purpose`<!-- mcp:source.intake_file --> is `fact` for supporting evidence, `context` for task context, or `keep` when you ask to keep the file.

### Byte range

- **In plain words:** an exact passage of a file, given as a start and an end position.
- **Exactly:** the start is included and the end is excluded. Keeping a whole file instead needs a stated whole-file reason.

### Use once

- **In plain words:** read it for this task and keep nothing.
- **Exactly:** `use_once`<!-- mcp:source.intake_file --> prevents retention. The result says the source was not preserved.

### Review

1. **Image review:** looking at an image before it may be saved. See [Review only](#review-only) and [Receipt](#receipt).
2. **Review queue:** the items waiting for a decision. See [Waiting summary](#waiting-summary).
3. **Reviewed save:** previewing a change to memory before applying it. See [Reviewed save](#reviewed-save).
4. **Overdue review:** accepted work past a checkpoint or old enough for review without one. The checkpoint tells you when to check progress and need not be a deadline. See [Overdue review](#overdue-review).

### Review only

- **In plain words:** look at a file without saving it.
- **Exactly:** `review_only`<!-- mcp:source.intake_file --> returns the list of image units, or one view of a chosen unit. With `owner_review`<!-- mcp:source.intake_file --> the person reviews it in the private viewer instead of the assistant.
- **More:** [review a standalone image](source-preservation.md#review-a-standalone-image-before-keeping-it).

### Image unit

- **In plain words:** one picture, frame, page or icon size inside an image file.
- **Exactly:** selected by number, starting at 1. The list of all units in a file is its inventory. Every unit that will be kept needs its own review.

### Overview and detail view

- **In plain words:** an overview is a reduced picture of a whole image. A detail view is a crop at full resolution.
- **Exactly:** an overview fits within 2048 by 2048 pixels. It shows the layout but does not prove that small wording was read. A detail view is requested with a rectangle of left, top, right and bottom coordinates.

### Image view

- **In plain words:** which version of an image is shown.
- **Exactly:** `presentation` is the normal picture, oriented and cropped as it is meant to be seen. `reconstruction` is the uncropped container, where the format supports it, so that hidden margins can be checked.
- **Example:** set `image_view`<!-- mcp:source.render_image --> to `reconstruction` to inspect margins a crop would hide.

### Document page

- **In plain words:** one page of an Office document drawn as a picture, to check its layout.
- **Exactly:** numbered from 1 to 256. A readable page does not prove that the layout matches Microsoft Office exactly.
- **More:** [check a document's layout](source-preservation.md#check-a-documents-layout).

### Standalone image

- **In plain words:** an image file on its own, as opposed to an image inside a document.
- **Exactly:** a standalone image must be reviewed before it can be preserved. An embedded image sits inside an Office document; it has its own supported formats and review units.

### Reader

1. **A program that extracts text or pixels from a file.** This is the usual meaning in the source guides.
2. **The person reading a guide.**

- **Exactly:** related programs have their own names. A renderer draws a page as a picture. A converter, LibreOffice, turns an Office file into pages. Helper is the general word for all of these programs. The host fixes which ones are used.
- **More:** [source routes and their limits](source-preservation.md#source-routes-and-their-limits).

### Isolated Mac reader

- **In plain words:** on macOS, PDF, Office and image files are opened inside a separate Linux virtual machine, not directly.
- **Exactly:** a Linux ARM64 runtime, approved through a private enrollment file. It can already be running, or be started on demand, which guides call a cold start. Its reader containers have networking switched off, and Tedd never creates, downloads or rebuilds the machine.
- **More:** [optional isolated Mac reader](source-host-integration.md#optional-isolated-mac-reader).

### Workflow state

The current stage of the task requesting a Google capture. In `capture_google`<!-- mcp:source -->,
the caller supplies `workflow_state`<!-- mcp:source.capture_google -->. An `active` or
`waiting` task can proceed to the host's permission checks. When a task is `paused`,
`closed`, or `excluded`, the tool returns `inactive` before sign-in.

### Provider-checked source

- **In plain words:** a Google source for which Tedd asks Google, before each use, whether access is still allowed.
- **Exactly:** `list_google`<!-- mcp:source --> lists one page of a Google Drive folder you linked, and `capture_google`<!-- mcp:source --> saves a selected item. After a disconnect the saved bytes stay in the archive, but they cannot be read until access is restored.
- **Not the same as:** an [owner-confirmed export](#owner-confirmed-export).

### Owner-confirmed export

- **In plain words:** a Google file you downloaded yourself and handed to Tedd.
- **Exactly:** Tedd keeps the exact exported bytes. You confirm where the file came from; Tedd cannot check Google's current permission or revision for it. The tool is `import_exports`<!-- mcp:source -->.
- **Also called:** browser export.
- **More:** [owner-confirmed browser exports](source-host-integration.md#owner-confirmed-browser-exports).

### Google connection

- **In plain words:** the permission you gave Tedd to read selected Google files, and the controls for ending it.
- **Exactly:** the permission is called a grant. `disconnect_google`<!-- mcp:source --> turns off local access first, then tries to withdraw the grant at Google, which is called revocation. `reconnect_google`<!-- mcp:source --> needs a fresh consent. An uncertain revocation stays uncertain and is not retried silently.
- **More:** [disconnect and recover a connection](source-host-integration.md#disconnect-and-recover-a-connection).

### Forget

- **In plain words:** erase a saved source.
- **Exactly:** a separate, reviewed operation: first a preview of the versions and memories affected, then your confirmation. An exclusion stays behind, so the source is not saved again and a restored backup does not bring it back.
- **Not the same as:** [redaction](#redaction), which removes the content of a memory in the graph.
- **More:** [pause, forget and recover](source-backed-memory.md#pause-forget-and-recover-deliberately).

### Restrict

- **In plain words:** block a saved source and all its versions without erasing them.
- **Exactly:** the `restrict` command. The history is kept but can no longer be read. It does not change the graph, and there is no command to undo it.
- **Not the same as:** [forgetting](#forget), which erases.

### Pause

- **In plain words:** stop collecting new sources. Nothing is deleted.
- **Exactly:** the `disable` command. Sources saved earlier can still be checked when that is authorized. Saved sources never expire by themselves.
- **Also called:** disable.

### Exclusion

- **In plain words:** a rule that keeps a file, folder or source out.
- **Exactly:** a path or Google item excluded in a turn is not retained. An exclusion left by forgetting is checked whenever an archive is restored.

### Binding

1. **Memory binding:** linking a memory to the exact saved source behind it, through a reviewed save. The tool is `bind_memory`<!-- mcp:source -->.
2. **Interpreter binding:** fixing which Python program a host uses to run Tedd.
3. **Identity binding:** confirming that an account belongs to an operator.
4. **Consumer rebind:** a maintenance step that moves a registered task to a new identity.

### Evidence check

- **In plain words:** re-reading the saved evidence when a memory is questioned.
- **Exactly:** the `check_memory`<!-- mcp:source --> tool reads the source a memory cites. A check never rewrites the memory; a correction is a separate reviewed save. A source that is denied or unavailable does not show that the memory is false.
- **Example:** "Are you sure that is what it said?" leads Tedd to check the wording in the saved source.
- **More:** [when the user questions a memory](source-backed-memory.md#when-the-user-questions-a-memory).

### Lookup and inspect

- **In plain words:** find saved sources, and read a part of one.
- **Exactly:** `lookup`<!-- mcp:source --> searches the stored details of saved sources, not their contents, inside the task's scope. `inspect`<!-- mcp:source --> reads an excerpt of one saved source.

### Private viewer

- **In plain words:** a separate window in which you, not the assistant, look at saved evidence.
- **Exactly:** a local display for permitted text and images. The evidence is passed straight from one program to the other and is never written to a file, a browser or the vault. Showing something to you does not give the assistant access to it. The `owner_view`<!-- mcp:source --> tool opens it.
- **Also called:** private evidence viewer, owner viewer.
- **Not the same as:** a source preview inside Obsidian, which is a different route and is disabled.
- **More:** [private evidence viewer](source-viewing-and-maintenance.md#private-evidence-viewer).

## Results and refusals

Source tools answer with a status word. A refusal means nothing was done. The source reference guide has the full tables and the recovery step for each.

| Status | In plain words |
| --- | --- |
| `inactive` | Collection is switched off, or the work is not active. Nothing was saved. |
| `owner_view_dispatched` | Tedd sent the selected content to the private viewer. The receipt does not record whether the owner read it. |
| `not_preserved` | Nothing was kept, by selection or by the retention rules. |
| `duplicate` | The same evidence was already saved; use the receipt returned. |
| `partial` | Some files of a group were saved and some were not; check each receipt. |
| `capture_incomplete` | The operation stopped part-way; check what it reports before retrying. |
| `source_review` | An image was shown for review. Nothing has been saved. |

Image work also reports a stage, which says how far it got.

| Stage | In plain words |
| --- | --- |
| `acquired` | The bytes were obtained. Nothing is saved yet. |
| `decoded` | The image was opened and read. Nothing is saved yet. |
| `rendered` | A view was produced. It still has to be acknowledged. |
| `reviewed` | A delivered view was acknowledged for its exact bytes, task and audience. |
| `preserved` | The original was saved; an archive receipt identifies it. |
| `bound` | A reviewed save linked a memory to the preserved source. |

A saved original can exist beside a failed memory link, so read the status, the reason and the coverage together.

| Refusal | In plain words |
| --- | --- |
| `invalid_request` | The call was filled in wrongly: a missing, unknown or badly typed input. |
| `review_required` | The save needs a fresh preview. Review it and use its plan and fingerprint to save. |
| `fresh_evidence_required` | This personal fact was left unchanged. Verify earlier results separately. A new edit needs a fresh statement from the user. |
| `scope_denied` | The task is not allowed to do this. Do not widen its scope to retry. |
| `privacy_rejected` | A private file or folder failed its privacy checks. |
| `capability_unavailable` | The host lacks a tool or connection this operation needs. |
| `source_unavailable` | The source or its reader could not be reached. |
| `source_corrupt` | The source or its metadata failed validation. |
| `limit_exceeded` | The operation was larger than a limit allows. |
| `reauthentication_required` | Google rejected the saved grant; consent must be renewed. |

## Checking and releasing

### Qualification

- **In plain words:** recorded proof that a workflow really worked on a named app and operating system.
- **Exactly:** a qualification record states the host, its version, the system and what was and was not tested. A feature is qualified only for the routes that were tested.
- **Not the same as:** implemented, installed, enabled or released. See [Status claims](#status-claims).

### Status claims

- **In plain words:** five different things that "it works" can mean. Tedd's documents keep them apart.

| Claim | What it means |
| --- | --- |
| Implemented | The code and its tests exist. |
| Qualified | The workflow passed on a stated host and system. |
| Installed | The package the host loaded matches the stated source. |
| Enabled | The local configuration permits the operation. |
| Released | A version has been published with a release record. |

- **Example:** passing automated checks show that a feature is implemented. They do not show that it is installed or enabled on your computer.

### Route

- **In plain words:** one path a kind of file can take through Tedd, such as PDF reading on Windows.
- **Exactly:** each route has its own requirements and is qualified separately.

### Staging

- **In plain words:** a private trial installation used to test a version before it is released.

### Release gate

- **In plain words:** the set of automatic checks that must pass before a release.
- **Exactly:** the release gate runs the tests in an isolated environment. The quality gate is the fuller developer version: it adds repository boundaries, documentation, formatting, type checks and test coverage.
- **Also called:** quality gate.

### Synthetic

- **In plain words:** made up for testing. Synthetic data is never real client or personal data.

### Disposable home

- **In plain words:** a throwaway user folder that tests run in, so they can never touch your real graph, vault or profile.
- **Exactly:** the release verifier points `HOME`, `USERPROFILE`, `CODEX_HOME` and the temporary folders at a new private directory for each run.
- **Also called:** isolated test environment.

### CI

- **In plain words:** the automatic checks that run on GitHub when a change is proposed.

### MemoryBench

- **In plain words:** Tedd's test of whether the right memories are retrieved.
- **Exactly:** it runs retrieval through Tedd's real read interfaces. A retrieval packet is the set of records one test hands to an assistant. A baseline is a recorded result that later changes are compared with.
- **More:** [MemoryBench](../../obsidian-knowledge-graph/references/memorybench.md).

## Under the hood

Terms that matter mainly to people changing Tedd or reading its tool output.

### Claim surface

- **In plain words:** the slot a fact lives in.
- **Exactly:** a stable `surface_id` groups claims about the same subject and property. The dates on the claims determine which can apply together. Competing values can overlap.
- **Example:** a project's hosting provider is one surface. A replacement scheduled for next month can leave the earlier provider in effect today.
- **More:** [observations and claims](../../obsidian-knowledge-graph/references/capture-schema.md#observations-and-claims).

### Watermark

- **In plain words:** a counter that goes up by one each time the graph changes.
- **Exactly:** an integer for the whole graph, reported as `graph.watermark`. Tedd uses it to tell what is new since a task last looked.
- **Example:** asking for changes after watermark 120 returns only what was saved later.

### Generation

1. **Of the graph store:** a number that starts at 1 when a graph is created. A plan token or a change-inbox position made under one generation is refused under another.
2. **Of a Google connection:** a number that changes when a connection is replaced, so that work started under the old grant cannot publish under the new one.

### Token

1. **Plan token:** see [Plan token](#plan-token).
2. **Page token:** returned with one page of a listing and sent back to ask for the next page.
3. **Acknowledgement token:** used to mark change-inbox items as received.
4. **Google credential:** what Google issues when you grant access. It is kept in a protected credential store.

### Source tier

- **In plain words:** how strong the evidence behind a saved record is.
- **Exactly:** from strongest to weakest: `explicit_user_statement`, `validated_structured_candidate`, `reconciliation_or_projection` and `assistant_inference`. An assistant's own conclusion stays `assistant_inference` until validated evidence supports it.
- **More:** [source](../../obsidian-knowledge-graph/references/capture-schema.md#source).

### Authority ceiling

- **In plain words:** the strongest evidence level a save is allowed to claim. Whoever runs the save sets it; the content being saved cannot raise it.
- **Exactly:** the `--authority-ceiling` option caps the [source tier](#source-tier) a save asks for. When the source is the assistant's own work, Tedd caps its decisions, commitments and preference claims at `assistant_inference`.

### Quarantine

- **In plain words:** a holding state for a fact that is not yet trusted.
- **Exactly:** a claim below `validated_structured_candidate`, or a replacement with less authority than the value it would replace, is saved but stays inactive until validated evidence supports it. Quarantined claims are left out of recall.

### Tombstone

- **In plain words:** a marker that a record has been withdrawn from use.
- **Exactly:** a tombstoned record stays out of recall and search. Withholding an uncertain summary or suggestion can preserve older revisions. A tombstone does not certify erasure of history, saved sources or generated files.

### Identity key

- **In plain words:** a durable fact that identifies an entity even when its name changes, such as an account number.
- **Exactly:** a scheme, a namespace and a value. A unique identity key cannot be moved to another entity. An alias is another name for the same entity.

### Graph steward

- **In plain words:** a separate helper agent that reads the graph and reports tidy-up problems.
- **Exactly:** it only reads. It is run when a trigger applies, such as a large import, a change to the graph's schema or rules, a warning from `doctor` or `validate`, or your request. The main agent must verify each finding and apply any correction through a reviewed save.
- **More:** [graph steward](../../obsidian-knowledge-graph/references/graph-steward.md).

## Words with more than one meaning

Each of these has one entry that numbers its meanings.

| Word | Meanings |
| --- | --- |
| [Binding](#binding) | linking a memory to a source; fixing the Python program; confirming an account; moving a registered task |
| [Capture](#capture) | saving a memory; acquiring a source |
| [Checkpoint](#checkpoint) | a commitment's check date; a development snapshot; a database step |
| [Coverage](#coverage) | what was read of a source; what the tests run; what an analysis recorded |
| [Generation](#generation) | of the graph store; of a Google connection |
| [Host](#host) | Codex or Claude Code; the trusted source host |
| [Manifest](#manifest) | beside a saved source; the plugin's package description; during an upgrade |
| [Metadata](#metadata) | the descriptor file for a source; the call identity the host attaches; details inside an image |
| [Owner](#owner) | the person whose data it is; who is responsible for a commitment |
| [Provider](#provider) | where a source comes from; a person's account service |
| [Reader](#reader) | a program that opens files; a person reading |
| [Receipt](#receipt) | review, archive, verification, handoff and send receipts |
| [Review](#review) | of an image; the review queue; a reviewed save; overdue review |
| [Revision](#revision) | of a record; a Git commit; Google's version; a protocol edition |
| [Scope](#scope) | records a task may read; source scope; a Google permission; preference scope |
| [Session](#session) | a conversation in the host; the identity a graph call carries |
| [Source](#source) | saved evidence; source code; where a statement came from |
| [Token](#token) | plan, page, acknowledgement and Google tokens |
| [Version](#version) | of a saved source; of the plugin |

## General technical words

| Word | In plain words |
| --- | --- |
| ACL | The list of who may read or change a file or folder on Windows. |
| API | A way for one program to ask another to do something. |
| ARM64 | A processor type, used by Apple Silicon Macs. |
| File mode | On macOS and Linux, who may read or change a file. `0700` and `0600` mean only you. |
| FTS5 | SQLite's built-in full-text search. Tedd's search uses it. |
| HMAC | A signature made with a secret key, which proves that data was not altered. |
| JSON | A plain-text format for structured data. Tool inputs and results use it. |
| MCP | Model Context Protocol: the standard by which an assistant calls a local tool. |
| OAuth | The standard sign-in by which you grant a program limited access to an account. |
| OCR | Reading text out of a picture. |
| SHA-256 | The method used to calculate a digest. |
| SQLite | A database kept in a single local file. |
| stdio | A program's own input and output. An MCP server that uses stdio opens no network connection. |
| URI | An address written in a standard form, such as a web address. |
| UTF-8 | The standard encoding for text files. |
| VM | A virtual machine: a separate computer simulated inside your own. |
| WAL | Write-ahead log: how SQLite keeps a database consistent while it is being changed. |
| WSL | Windows Subsystem for Linux: a Linux environment inside Windows. |
