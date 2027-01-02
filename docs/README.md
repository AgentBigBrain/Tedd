# Tedd documentation

Start with the [project README](../README.md) for installation and an overview of
Tedd, including a [visual tour](../README.md#see-tedd-in-use). The guides below
help you set up and use Tedd; the later sections collect
development guidance and historical evidence.

## Use and understand Tedd

| Document | Purpose |
| --- | --- |
| [Keep project memory current](MEMORY_WORKFLOW.md) | Saving choices, finding earlier decisions in crowded summaries, dated facts in short summaries, subject names and nicknames, schedule changes and conflict review, visibility of shared links and notes, reminders for accepted work, reviewing suggestions, scoped preferences and conflict warnings, handoffs, receipts, searching for current and historical evidence, and recovery |
| [Follow saved connections in Obsidian](OBSIDIAN_CONNECTIONS.md) | Read entity overviews and counts, distinguish facts from mentions, trace roles and promises to evidence, switch graph views and protect local edits |
| [Source-backed memory](sources/README.md) | How preserved evidence relates to compact memories |
| [Using saved sources](sources/usage.md) | Preserve and check documents or images, control access, and disconnect Google |
| [Source setup](sources/setup.md) | Open a private archive, authorize local documents, connect Codex, and find the host call metadata and reader settings |
| [Local source walkthrough](sources/local-example.md) | Try metadata, preservation, reviewed memory binding, and evidence checking on disposable state |
| [Source reference](sources/reference.md) | Supported formats and limits, selected file intake, inputs for reading saved sources and linking them to memory, and how to respond to each result |
| [Source qualification](sources/qualification.md) | Current versions, source and installation status, verified routes, and platform limits |
| [Architecture](ARCHITECTURE.md) | How agent instructions, identity, memory, graph format detection, scoped search ranking, source storage, and generated views fit together |
| [Glossary](../plugins/tedd/skills/tedd/references/glossary.md) | Plain-language definitions of Tedd's terms, the other names each one goes by, and an A-Z index; it ships inside the plugin so an installed assistant can read it |
| [Identity and private profile](IDENTITY.md) | Operator setup, authorship, and account matching |
| [Windows setup](WINDOWS_SETUP.md) | Verify the installed files, graph and source connections, and hooks after an update |
| [Claude Code setup](CLAUDE_CODE_SETUP.md) | Connect a project, retrieve a known memory, and optionally look up saved source metadata |
| [Codex and Claude qualification](CLAUDE_CODE_QUALIFICATION.md) | Host checks for shared memory, preferences, overdue review, and saving |
| [Testing on macOS](MACOS_TESTING.md) | Isolated installation checks, source tests, and optional reader prerequisites |
| [Knowledge-graph scale](SCALE.md) | Measured graph bounds and growth guidance |
| [Memory research](MEMORY_RESEARCH.md) | Retrieval and agent-task measurements, public evaluation tools, and archived study limits |
| [Security policy](../SECURITY.md) | Data boundaries and private vulnerability reporting |

## Develop and maintain Tedd

| Document | Purpose |
| --- | --- |
| [The idea behind Tedd](../IDEA.md) | How to decide which changes belong in Tedd |
| [Coding agent instructions](../AGENTS.md) and [Claude Code import](../CLAUDE.md) | How coding agents find Tedd's design and contribution guidance |
| [Contributing](../CONTRIBUTING.md) | Engineering workflow, cross-platform requirements, testing, commit messages, and squash pull requests |
| [Maintaining documentation](DOCUMENTATION.md) | Document ownership, writing standards, and verification |
| [Release process](RELEASING.md) | Versioning, MemoryBench and backup/restore requirements, source verification, and installation checks |
| [Changelog](../CHANGELOG.md) | Notable changes by version |
| [Python development skill](../.agents/skills/python-development/SKILL.md) | Repository-only Python guidance: typed transport boundaries, failure categories, bounded parsing and focused rule cards |
| [Graph storage compatibility](KNOWLEDGE_GRAPH_COMPATIBILITY.md) | Share a v4 graph across versions, understand search ranking and limits, upgrade a v3 graph, resume an interrupted upgrade, or roll back |
| [Memory evaluation protocol](../research/memory-eval-lab/PROTOCOL-V2.md) | Current public retrieval-evaluation method |
| [Project recall protocol](../research/project-recall-lab/PROTOCOL.md) | Synthetic evaluation of reads from projects larger than one context, with its [recorded baseline](../research/project-recall-lab/BASELINE.md) |

The [Tedd skill](../plugins/tedd/skills/tedd/SKILL.md) starts with
[a scoped read](MEMORY_WORKFLOW.md#ask-about-an-existing-project) for questions
about project records and commitments. The
[operating guide](../plugins/tedd/skills/tedd/references/operating-guide.md)
links identity, development, provider, browser and communication procedures.
The [graph skill](../plugins/tedd/skills/obsidian-knowledge-graph/SKILL.md)
owns graph initialization, scope, capture, recall, projection, and recovery.
Its [operations guide](../plugins/tedd/skills/obsidian-knowledge-graph/references/operations.md)
links separate procedures for setup and recovery, recall, capture and
correction, and projection, keeping each operation's prerequisites with its steps.
The [scoped search guide](../plugins/tedd/skills/obsidian-knowledge-graph/references/recall.md#request-and-matching)
explains the compact first request, how to recognize an omitted match
and when a whole name or title can rank ahead of newer mentions.
The [capture schema](../plugins/tedd/skills/obsidian-knowledge-graph/references/capture-schema.md)
includes a [complete packet](../plugins/tedd/skills/obsidian-knowledge-graph/references/capture-schema.md#complete-example)
and explains how to [correct a fact attributed to the wrong person](../plugins/tedd/skills/obsidian-knowledge-graph/references/capture-schema.md#correct-the-person-on-one-fact).
It also covers how [preference claims](../plugins/tedd/skills/obsidian-knowledge-graph/references/capture-schema.md#preferences)
from assistant reports are handled. See [corrections and forgetting](../plugins/tedd/skills/obsidian-knowledge-graph/references/capture-and-correction.md#corrections-and-forgetting)
for how withdrawing a note affects saved summaries and pending suggestions.
The [managed-page withdrawal guide](../plugins/tedd/skills/obsidian-knowledge-graph/references/projection.md#withdrawal)
explains file permissions, local edits and recovery after interruption.
The [coordination protocol](../plugins/tedd/skills/obsidian-knowledge-graph/references/multi-agent-protocol.md#inbox-delivery-and-acknowledgement)
explains how to read a scoped inbox, recognize a pending acknowledgement, and confirm a reconciled delivery privately. The
[source procedure](../plugins/tedd/skills/tedd/references/source-backed-memory.md)
routes agents to source acquisition, host setup, viewing, and maintenance.
The [orchestration skill](../plugins/tedd/skills/orchestrate-work/SKILL.md)
owns bounded handoffs and coordination. These package references instruct agents; the guides above explain how you can
use and configure Tedd.

## Historical records

The [routing baseline](evaluations/2026-09-03-tedd-routing-baseline.md) records a
synthetic orchestration check. The
[original memory-evaluation protocol](../research/memory-eval-lab/PROTOCOL.md)
remains available for interpreting older studies. Historical findings keep their
original candidates and limitations; they are not proof about a later build.

The dated qualification records, design plans, and evaluation evidence behind
the summaries in these guides are retained in the maintainers' private archive.
They are not part of the public repository.
