# Configure and recover the graph

Read this for setup, launcher/configuration changes, backup, migration, index repair, or full validation. Routine reads use [recall](recall.md).

Read the [graph skill](../SKILL.md) for the shared invariants. Run command examples from the `obsidian-knowledge-graph` skill directory, using its configured store and a supported interpreter; `scripts/` paths are relative to that directory. On Windows, use `py -3 -B` or the configured Python executable with `-B` and native paths.

## Paths and configuration

### Guided existing-brain setup

The implementation candidate includes `tedd_setup.py` in the sibling Tedd skill.
Run it with a qualified Python interpreter. It previews one host, an existing
private profile/brain and exact approved project selectors. It does not initialize
a brain, collect sources, change credentials, project notes or rename a vault root.

From the `tedd` skill directory, preview your selected configuration and IDs:

```bash
python3 -B scripts/tedd_setup.py --host codex --graph-config "/private/graph/config.json" --project "/work/example-project" --entity-id "entity_example_project"
```

Review the directory, graph identity, selectors and host command. Re-run the same
command with `--apply --fingerprint PREVIEW_FINGERPRINT` only when those changes
are approved. `--include-descendants` expands coverage only when explicitly
previewed and approved. The default profile and binding file are
`~/.codex/tedd/profile.json` and `~/.codex/tedd/project-bindings.json`.
Use `--operator-id` if the existing profile has more than one operator.
With a custom `CODEX_HOME`, pass its absolute path as `--host-home` on
both Codex calls. A separate private profile needs its own `--profile` path.

Claude and Codex using the same profile share the directory's binding. Reuse
a matching binding. Replacement drops omitted selectors. Check all record and
entity IDs, operator, `--include-preferences` and `--include-descendants` before
apply. Verify scope from a fresh session in each connected host afterward.

Codex writes its own configuration in a private temporary copy before apply.
The final replacement preserves other settings and server arguments, but Codex
can normalize TOML formatting and comments. Private rollback copies precede any
replacement. A partial failure reports possibly changed components and that backup;
inspect current settings before recovery, rather than restoring over unrelated edits.
Configuration drift requires a fresh preview. Repeating unchanged setup writes no
configuration or binding bytes. The packaged duplicate must remain disabled when
an explicit Codex endpoint is active; inspect the host's plugin settings separately.

For Claude, `--host claude` saves only the approved project binding. The candidate
plugin's `userConfig` owns the interpreter and graph-config file selections; setup
does not write Claude settings. Neither route reports connected from a configuration
check. `host_discovery` and `direct_protocol` remain `not_run` until separately
verified. Host discovery must include a scoped native read and another after restart.

Windows Desktop's tested Claude Code 2.1.288 loader uses `tedd@inline` for the
same plugin whose installer stores options as `tedd@tedd`. If normal CLI health
connects but loading the cached directory fails with a missing `python` option,
review a backup of the user's `~/.claude/settings.json`. A compatibility entry
under `pluginConfigs["tedd@inline"].options` can use exactly the existing reviewed
`python` and `graph_config` paths. Preserve the original entry, project enablement
and all other settings; do not replace conflicting values or add another server.
Project settings do not supply these options. This is a host-specific path lookup
repair, not a setup-helper write or proof of native scoped reads. Reverify the
fresh Desktop session, keep both path entries consistent on later changes, and
remove only the added alias for rollback. Do not generalize this check to untested
hosts or enable sources or broader memory scope. Tool loading alone does not
establish scoped reads, lifecycle behavior or interactive permission handling;
verify each required path in the actual host.

### Check an existing session

For an ordinary question with verified inputs use
[the first scoped read](../../tedd/SKILL.md#use-relevant-memory). On a build
offering `--intake`, give it the already approved subscription ID along with
the session and run. Do not add setup selectors or apply anything. Use the
verified operator for a shared profile. The session check validates the
profile, binding, graph identity, ownership and exact selectors. It cannot
authenticate a host or recover missing identity.

In one read-only snapshot the intake also checks store path safety, state
and fast validation as in v4 `doctor`. It checks the first inbox page with
a one-change limit and returns no records, cursors or tokens. A complete
signed page with no changes returns `intake.inbox` of `current`. Compare
`intake.since` (the last acknowledgement) with the returned watermark.
For `review`, use [ordinary inbox paging](multi-agent-protocol.md#inbox-delivery-and-acknowledgement)
from the start. Nothing was acknowledged. Stop the lookup on refusal.
For a health warning, inspect `doctor` privately before continuing.

The existing session check without intake remains available for setup and
older builds. Run it from the Tedd skill directory with verified inputs.
It does not replace `doctor` or inbox review.

```bash
python3 -B scripts/tedd_setup.py --host claude --graph-config "/private/graph/config.json" --project "/work/example-project" --session-id "CURRENT_NATIVE_ID" --run-id "CURRENT_RUN_ID"
```

Use the freshly resolved ID from Claude skill invocation, not the literal example
or a parent's rendered ID. The check returns the profile's agent ID, task consumer,
approved selectors and current subscription IDs, without registering, subscribing,
acknowledging or saving. If registration/subscription is required, follow the existing
reviewed CLI lifecycle using those exact identities and selectors. A wrong owner,
different scope, no unique active subscription or changed brain identity requires explicit
review or a new session; no broader fallback is permitted.

For separately authorized setup of a fresh session, register and subscribe
using the returned approved inputs, then repeat the read-only check before
recall. Never register just to complete a lookup. An already registered consumer
with no active subscription cannot establish its prior project scope. It refuses
automatic reuse, including after deactivation; review that coordination explicitly
or start a new native session. Do not attach a different client simply because its
directory also has an approval.

New projection configuration defaults to `Tedd Knowledge`. Existing explicit,
custom and legacy implicit `Codex Knowledge` roots remain unchanged. A live rename
is a separately reviewed projection operation, never an installer/setup side effect.

Use `scripts/knowledge_graph.py` for deterministic operations.

The command examples use `python3` and POSIX paths on macOS and Linux. On native Windows, use `py -3` or the configured Python 3.10+ `python`, Windows absolute paths, and PowerShell-native temporary-directory commands. Do not translate `chmod` literally; the runtime applies and validates the platform's private-file controls.

Defaults:

- Config: `~/.codex/knowledge-graph/config.json`
- Canonical store: `~/.codex/knowledge-graph/graph.sqlite3`
- Private capture-plan key: `~/.codex/knowledge-graph/graph.sqlite3.plan.key`
- Migration-generated backup artifacts: `<canonical-store parent>/backups/`; manual `backup` requires an explicit new `--output` path, preferably in that private directory
- Projection root: `<vault>/<configured root name>`

Keep the config and canonical store outside the Obsidian vault. The CLI rejects vault-backed state so projection rebuilds, synchronization, and human note edits cannot mutate canonical knowledge.

Run `doctor` first. If you supplied `--config` and see `config_missing`, check
the reported configuration path and retry with the intended file. The command
stopped before selecting a graph. If this happened during capture, tell the
user the memory was not saved. On a first installation, `configure` can create
a configuration at the chosen path. Omitting the flag uses normal discovery.

When `doctor` reports `store_state: missing`, compare the reported
store and configuration paths with the graph the user intended to open. If a
capture returns `store_missing`, tell the user the memory was not saved. If
they already have a graph, help them check the path and restore or sync the
existing file before retrying the save.

Only the user should start a new graph. On a first installation, have them
explicitly run `init-v4` to create the empty SQLite graph and its private plan
key. For an existing v3 graph, follow the reviewed `upgrade-v4` procedure.

Saving and recall work before a vault is configured. When the user wants to
view memories in Obsidian and no vault is configured, ask for their vault path.
The vault must be owned by the current user and neither it nor its non-sticky ancestry may be group/world writable.

### Optional global preferences

Global preferences need a dedicated scope for the selected profile operator.
Each project must explicitly approve that extra subject. Setup does not create
the scope or subscribe every task to it.

1. Reuse the setup preview above with **all** of the project's approved
   `--entity-id` and `--record-id` selectors, adding `--include-preferences`.
   Setup builds a complete proposed binding from these arguments; omitting an
   existing selector can remove it from the proposal. Review the full selection.
2. If `preference_scope.status` is `capture_required`, its `entity` is a proposed
   record. Save it through the [reviewed capture workflow](capture-and-correction.md#capture-workflow)
   using the actual owner-approved source and date. Setup apply refuses until
   this record exists; it never creates graph records itself.
3. Rerun the preview after capture. A `ready` result means the expected scope
   identity and references were checked. Review the new fingerprint, then use
   the normal approved apply step. It does not prove a host connection.
4. For a fresh task, complete the existing registration/subscription procedure
   and read-only session check using the approved selection. Do not silently
   broaden an already-running task.

`--include-preferences` belongs to setup preview/apply, not the read-only
`--session-id` check. Without it, setup retains its ordinary selector behavior.
The opaque scope ID is stable for the private profile operator and contains no
name or email; it is not the person's entity. Use the preview's exact ID, never
an example or another operator's ID. The [preference schema](capture-schema.md#preferences)
reserves that scope for stated global preferences; client and project knowledge
keep their own subjects.

## Optional MCP and CLI fallback

Codex may discover the packaged local stdio `tedd-graph` MCP server when its
`python3` launcher is available. It exposes four read-only tools:

- `brain_status`<!-- mcp:graph --> is for explicit maintenance. It returns global health and store metadata, plus the state of an exact consumer if requested. Skip it during ordinary recall.
- `recall_context`<!-- mcp:graph --> returns the bounded `context_pack` for one existing exact subscription.
- `search_memory`<!-- mcp:graph --> finds matching current memories within that subscription without replacing recent context.
- `pull_changes`<!-- mcp:graph --> returns the bounded inbox for one existing exact subscription and never acknowledges delivery.

Check the connected server's tool list before using `search_memory`<!-- mcp:graph -->; the RC6
package does not include it. Its absence does not authorize installation or a
configuration change. See the
[search reference](recall.md#on-demand-mcp-search) for arguments and result limits.

`recall_context`<!-- mcp:graph -->, `search_memory`<!-- mcp:graph --> and `pull_changes`<!-- mcp:graph --> require the exact active
subscription and matching consumer, agent and task identifiers.
They cannot request a global CLI read and never infer a
consumer, project, client, graph, or working-directory scope. MCP is local
stdio only, contains no telemetry or network listener, and never registers a
consumer, creates a subscription, initializes/migrates a graph, projects, or
captures automatically. Read-only means no durable graph, config, WAL, or
logical-state writes. An existing SQLite `-shm` coordination file can change in
contents or metadata while its file set, size, and mode remain stable; do not
promise an absolute absence of filesystem writes.

The deterministic CLI remains authoritative when MCP is unavailable; use a
working supported interpreter if `python3` is unavailable. When a graph MCP
tool returns `unavailable_capability`, run `doctor` with the same `--config`
path the host used to start the endpoint. Omit `--config` only if the host
also omitted it.

To disable the bundled server while preserving installed skills, use the user's Codex plugin
MCP settings, not edits to the immutable installed package. In the user's
`~/.codex/config.toml` (or `$CODEX_HOME/config.toml` for a custom Codex home),
merge this setting into any existing matching table; do not duplicate the table
or replace unrelated configuration:

```toml
[plugins."tedd@tedd".mcp_servers.tedd-graph]
enabled = false
```

This affects only the bundled server. A separately configured
`[mcp_servers.tedd-graph]` entry is independent; inspect both before claiming
all Tedd MCP access is disabled. Apply configuration changes only when authorized,
then start a new task and verify the intended server list. See the official
[Codex MCP configuration guide](https://learn.chatgpt.com/docs/extend/mcp?surface=cli).
Renaming `.mcp.json` demonstrates CLI independence only, not host discovery or
deactivation.
Native Windows uses `py -3` (or the configured Python) with the CLI until a
native MCP launcher is qualified. MCP and adaptive routing are optional; neither
makes subagents mandatory.

The next four commands use default discovery. For a nondefault graph, put
`--config "<absolute-config-path>"` before each subcommand instead. Keep the
same approved configuration throughout setup and recovery. Check the default
store before initializing a graph.

<!-- procedure: diagnose-store -->

```bash
python3 -B scripts/knowledge_graph.py doctor
```

If the user confirms this is a first installation, give them this command to run.

```bash
python3 -B scripts/knowledge_graph.py init-v4
```

Once the intended graph is available, validate it.

```bash
python3 -B scripts/knowledge_graph.py validate --full
```

To configure Obsidian, substitute the vault path the user supplied.

```bash
python3 -B scripts/knowledge_graph.py configure --vault "/absolute/path/to/vault" --root-name "Tedd Knowledge"
```

`init-v4` is idempotent for an already configured v4 store and can recover only an unbound, fully empty v4 store left by an interrupted first run; it refuses to adopt unbound canonical or coordination data.

Every configuration mutation uses the same local config lock. An operation that must also lock canonical state always acquires locks in `config -> store` order; do not add a path that reverses that order or writes configuration outside the shared lock.

`--vault` chooses the Obsidian folder. New custom configurations require
`--store`. Confirm the store and vault together. Choose the same store path
only when the user intends to share memory. Ordinary default setup and
existing configurations keep their previous store selection.
For an isolated test or migration rehearsal, put the global `--config` option before
the subcommand and pass `--store` to `configure` to select a separate graph.
Production agents use their configured store. Once v4 is active, graph commands
reject ad hoc store overrides.

```bash
KG_SANDBOX="$(mktemp -d "${TMPDIR:-/tmp}/codex-kg.XXXXXX")"
chmod 700 "$KG_SANDBOX"
mkdir "$KG_SANDBOX/vault"
python3 -B scripts/knowledge_graph.py --config "$KG_SANDBOX/config.json" configure --vault "$KG_SANDBOX/vault" --store "$KG_SANDBOX/graph.sqlite3"
python3 -B scripts/knowledge_graph.py --config "$KG_SANDBOX/config.json" init-v4
python3 -B scripts/knowledge_graph.py --config "$KG_SANDBOX/config.json" doctor
python3 -B scripts/knowledge_graph.py --config "$KG_SANDBOX/config.json" validate --full
```

Never guess a destructive target. Use a new or empty projection root for the first build. The projector only removes files proven to belong to the configured root by its authenticated manifest and root-bound per-file ownership marker. It rejects symlinks, unowned files in managed directories, and non-generated paths, while preserving `40 Review Actions/`. Reconfiguring to another vault or root rotates the projection identity and manifest key.

## Validation and recovery

Select the existing graph configuration by absolute path. An omitted
`--config` can silently select a different, healthy graph. For these Bash
examples, replace the sample path and keep `graph_config` set in the same
shell. In PowerShell, use the approved absolute path after `--config`.

```bash
graph_config="/absolute/private/path/config.json"
python3 -B scripts/knowledge_graph.py --config "$graph_config" doctor
python3 -B scripts/knowledge_graph.py --config "$graph_config" validate
python3 -B scripts/knowledge_graph.py --config "$graph_config" index-status
```

Check the store path and identity in `doctor`. Search checks the first and
last eight records and up to three IDs across the interior of the rowid
range. A missing or stale entry can go unnoticed. For an incomplete index
warning or a missing known record, check the exact ID and run `validate --full`
with the same configuration to compare every indexed document to the graph.

If validation reports that the v4 full-text index is out of sync with current records, rebuild it once and validate again. `reindex` repopulates the entire derived index and reports `rebuilt` on success. For an empty search result on a healthy index, check the query and task scope first.

```bash
python3 -B scripts/knowledge_graph.py --config "$graph_config" reindex
python3 -B scripts/knowledge_graph.py --config "$graph_config" validate
```

Run the private deterministic suite after changes to FTS, recall ranking,
scoping, review-safe sanitization or the canonical read boundary. Use only
an authorized suite and its approved graph. The example below assumes the
standard paths. Change all paths together for a different fixture. Follow
[MemoryBench](memorybench.md) before curating or changing cases. Never
accept current rankings as ground truth without independent review.

```bash
python3 -B scripts/memorybench_knowledge_graph.py \
  --config ~/.codex/knowledge-graph/config.json \
  --suite ~/.codex/knowledge-graph/memorybench/cases.json \
  --repeat 2 \
  --output ~/.codex/knowledge-graph/memorybench/reports/production-recall.json
```

Fast validation checks SQLite integrity, foreign keys, current-revision pointers, typed identity/surface registries, current FTS membership, and the journal head. `validate --full` streams every revision payload hash, mutation-chain link, semantic registry, and current-state root; use it after migration, architecture changes, bulk work, restore, or on a maintenance cadence rather than inside every packet commit. FTS and projection are rebuildable from canonical revisions. Neither is a backup.

### Back up a v4 graph

Confirm the intended graph before backing it up. Set `graph_config` to its
existing absolute configuration path, including for a custom graph. Omitting
`--config` can produce a valid backup of the wrong graph.

```bash
graph_config="/absolute/private/path/config.json"
python3 -B scripts/knowledge_graph.py --config "$graph_config" doctor
```

Check `store.path`, `graph.store_id` and `graph.generation` against the
intended store. Stop on a mismatch or a failed check. Keep that configuration
and choose a new private destination for each backup.

```bash
python3 -B scripts/knowledge_graph.py --config "$graph_config" backup --output "/absolute/private/path/graph-YYYYMMDD.sqlite3"
```

Open the manifest named by `manifest_path`. Compare `source_path`, `store_id`
and `generation` with the checked path, ID and generation. Check `backup_path`
against the chosen destination. A successful exit alone cannot establish that
you backed up the intended graph.

`backup` uses SQLite's online backup API. Keep the backup and its matching
manifest together. Copying a live database file alone can lose changes
while WAL is active. The manifest marks a completed backup and reports
SQLite and index checks. It leaves `canonical_validation` at `not_checked`
and `restore_rehearsal` at `not_run`. The backup excludes the plan signing
key. Restoring it grants no authority to write or reuse an old preview.
For a later authorized change, generate and review a fresh preview.

Verify `sha256` and `bytes` before restoring to a new, private sandbox path.
Use the isolated restore's own `--config` for every check. Compare its store
ID, generation, watermark and journal head with the manifest. Run
`validate --full` and repeat known scoped reads there. A copy with
`index_documents` set to `mismatch` can still rescue data. For index-only
damage, run `reindex` on the isolated copy and repeat validation and reads.
Rebuilding the index cannot repair canonical records.

Keep the pre-migration snapshot and recent daily and weekly backups within
your retention budget. Rehearse restoration periodically. Include backups
in a redaction report. They can still contain withdrawn records or old
access grants. Keep them isolated until later restrictions are accounted for.

### Upgrade a v3 graph

Start with a verified backup of the v3 graph. Set `graph_config` to its existing configuration. Run the preview with the build you intend to use for the upgrade.

<!-- procedure: upgrade-preview -->

```bash
python3 -B scripts/knowledge_graph.py --config "$graph_config" upgrade-v4 --dry-run
```

For `would_upgrade`, check `plan.source_path` and `plan.target_path`. Save `source_sha256`, `plan_fingerprint`, and `plan.source_watermark` from that preview. Use them below with the actual agent, task, and run IDs. Include `--parent-task-id` when the task has a parent. If you select a custom `--backup-output`, keep that path with the reviewed command.

<!-- procedure: upgrade-apply -->

```bash
python3 -B scripts/knowledge_graph.py --config "$graph_config" upgrade-v4 --apply \
  --expect-source-sha256 "$source_sha256" \
  --expect-plan-fingerprint "$plan_fingerprint" \
  --producer-agent-id "$agent_id" --task-id "$task_id" \
  --producer-run-id "$run_id" --based-on-watermark "$source_watermark"
```

Tedd preserves the exact v3 bytes, builds v4 alongside them, and verifies that the current records match before switching the configuration. It marks the old v3 path to prevent stale writers from using it. Expect `upgraded_and_activated` and `config_switched: true`. Check that the same configuration opens a healthy v4 graph.

<!-- procedure: verify-upgrade -->

```bash
python3 -B scripts/knowledge_graph.py --config "$graph_config" doctor
python3 -B scripts/knowledge_graph.py --config "$graph_config" validate --full
```

Keep the v3 backup, migration manifest, and rollback export. Before any further v4 write, rollback can restore the exact v3 generation. Later writes require a validated current-state export or explicit acceptance of the changes a rollback would lose.

### Resume an interrupted upgrade

If the apply was interrupted, the configuration may already point to the target SQLite database. In that case, `canonical_store_format` is `sqlite_v4_wal` and the configuration names the `v4_migration_manifest` and `legacy_v3_backup_path`. Keep the configuration, database, signing key, v3 backup, rollback export, manifest, and any staging files in place.

Rerun the **same `upgrade-v4 --apply` command** from [Upgrade a v3 graph](#upgrade-a-v3-graph) with the same build and configuration. Reuse the original digest, fingerprint, source watermark, agent, task, parent (if supplied), run ID, and backup location. The CLI reads the saved manifest and checks the original source, target, and published files before completing the switch. A new preview on an activated v4 store cannot recreate those inputs.

Successful recovery reports `upgraded_and_activated`, `config_switched: true`, and `cutover_recovered: true`. Run `doctor` and `validate --full` on the same configuration. If the reviewed inputs are missing, a file or digest differs, or the database has changed since publication, stop and preserve the files for review. Manually repointing the configuration or editing the manifest would discard the evidence needed for recovery.

### Storage and growth

SQLite WAL is the supported same-machine growth architecture for hundreds of thousands to low millions of records when transactions remain packet-sized. Keep global watermarks for total audit order, per-record revisions for concurrency, exact historical payloads for feeds, and hash/root-bound audit checkpoints for verification. Do not compact merely because a count threshold was reached. Introduce immutable archive segments only after measured history size makes backup or full verification miss its service objective, and preserve chain boundaries plus transparent lookup. The moment concurrent writers move to another machine, replace direct file access with one authenticated service (normally PostgreSQL); never add a distributed lock around SQLite.
