# Windows installation and verification

Tedd's supported Python versions are 3.10 through 3.14. Its optional
packaged MCP server uses `python3`; on some Windows computers that name is a
Microsoft Store shortcut, not Python. A successful plugin installation does
not prove that the memory server can start.

## Install the reviewed package

Use the [install](../README.md#install) or [update](../README.md#update)
commands for the [RC20 prerelease](https://github.com/AgentBigBrain/Tedd/releases/tag/v1.2.0-rc.20).
Check that `v1.2.0-rc.20` resolves to
`9c0894ab0ae9693d8b41074744142c9004a1f7d0`.
Do not install from a working folder containing developer dependencies or
caches. Preserve the previous package and its source commit before an upgrade;
never replace an already distributed version with different bytes.

If `codex plugin add` is unavailable, check the CLI PowerShell is using:

```powershell
codex --version
codex plugin --help
Get-Command codex -All
```

The help output must list `add`. `Get-Command` lists matching commands in the
order PowerShell resolves them; an older CLI can take precedence even when the
Codex desktop app is newer. [Update the CLI](https://learn.chatgpt.com/docs/codex/cli),
open a new terminal, and repeat these checks.

Use the `installedPath` from `codex plugin add tedd@tedd --json`. The
loaded Tedd skill path points inside that directory. A marketplace source path
or repository checkout is not proof of the installed location.

From a clean checkout of the selected source commit, compare the complete
package, including unexpected files:

```powershell
py -3 -B scripts/verify_plugin_install.py --source plugins/tedd --installed 'C:\path\to\installed\tedd'
```

Exit code 0 means every file and hash matches; 1 means differences; 2 means the
comparison could not be performed. Stop concurrent updates during comparison.
The command is read-only and checks bytes, not the trustworthiness of the chosen
source. It does not ignore bytecode, old `node_modules`, or type-checker caches.
If differences appear, preserve the exact old installation privately and use
Codex's supported reinstall workflow. Do not delete a broad cache directory.

## Bind a working Windows interpreter

Guided setup can preview and apply a connection to an existing graph through
Codex's own configuration writer. For a custom `CODEX_HOME`, include
`--host-home "<absolute-Codex-home>"` in both the preview and the approved
apply command. From the selected package's `skills/tedd` directory, use the
absolute path to a supported Python interpreter with SQLite FTS5.

```powershell
& 'C:\path\to\python.exe' -B scripts/tedd_setup.py --host codex --graph-config 'C:\private\graph\config.json' --project 'C:\work\example-project' --entity-id entity_example_project
```

If Claude and Codex use the same profile, they share this directory's binding.
Reuse a matching binding. Applying a replacement drops omitted selectors.
Review every record and entity ID, operator, preference scope and descendant
setting, then check both hosts after the change.

Review the directory, selectors and command, then repeat with `--apply
--fingerprint PREVIEW_FINGERPRINT` for the approved change. The procedure keeps
other server arguments and settings, including a separately configured source
endpoint. Codex can normalize TOML formatting and comments. Setup keeps private
backups and refuses changed configuration; it does not create a brain or turn on
sources. See the
[packaged setup reference](../plugins/tedd/skills/obsidian-knowledge-graph/references/setup-and-recovery.md#guided-existing-brain-setup)
for prerequisites and recovery. Host discovery and a scoped native read after
restart remain separate checks. After guided setup, go to
[Check for duplicate servers](#check-for-duplicate-servers).

### Manual server replacement

First inspect the existing `tedd-graph` entry with `codex mcp get tedd-graph
--json`. Keep any existing configuration privately for rollback. If this is a
different server or an unexpected customization, stop and review it before
replacement.

Keep the approved absolute graph configuration path when replacing a server.
Omitting `--config` permits default discovery and can select a different graph.
Check the interpreter and graph first. If the launcher selects a newer
unsupported version, choose a supported one explicitly, such as `-3.14`.

```powershell
$teddLauncher = (Get-Command py -CommandType Application -ErrorAction Stop).Source
$teddPython = & $teddLauncher -3 -I -S -B -c @'
import sqlite3
import sys
if not (3, 10) <= sys.version_info[:2] <= (3, 14):
    raise SystemExit('Select Python 3.10 through 3.14.')
with sqlite3.connect(':memory:') as db:
    db.execute('CREATE VIRTUAL TABLE check_fts USING fts5(body)')
print(sys.executable)
'@
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($teddPython)) { throw 'Select supported Python with SQLite FTS5.' }
$teddPluginRoot = (Resolve-Path -LiteralPath 'C:\path\to\installed\tedd' -ErrorAction Stop).Path
$teddGraphConfig = (Resolve-Path -LiteralPath 'C:\private\graph\config.json' -ErrorAction Stop).Path
$teddServer = Join-Path $teddPluginRoot 'skills\obsidian-knowledge-graph\scripts\tedd_graph_mcp.py'
$teddCli = Join-Path $teddPluginRoot 'skills\obsidian-knowledge-graph\scripts\knowledge_graph.py'
& $teddPython -B $teddCli --config $teddGraphConfig doctor
if ($LASTEXITCODE -ne 0) { throw 'Check the approved graph configuration.' }
```

Confirm the store identity, permissions and health before changing the host.
If the result is missing or unexpected, stop. With the same PowerShell session
and an approved replacement, register the server and inspect the saved command.

```powershell
if (-not (Test-Path -LiteralPath $teddServer -PathType Leaf)) { throw 'The installed Tedd server is missing.' }
codex mcp add tedd-graph -- $teddPython -B $teddServer --config $teddGraphConfig
if ($LASTEXITCODE -ne 0) { throw 'Codex could not save the server configuration.' }
codex mcp get tedd-graph --json
```

### Check for duplicate servers

Both guided setup and manual replacement create an explicit user-level server
binding and leave the packaged transport declaration intact. `codex mcp get`
shows the saved binding alone. Disable the bundled server through Codex's
plugin MCP settings so the host does not also start the `python3` declaration;
keep the plugin and its skills enabled. The corresponding setting in the
private Codex configuration is:

```toml
[plugins."tedd@tedd".mcp_servers.tedd-graph]
enabled = false
```

Do not disable `[mcp_servers.tedd-graph]`, which is the explicit binding above.
See the official [Codex MCP configuration guide](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)
for the distinction between user servers and plugin-server settings. These
commands were checked against Codex CLI 0.153.1; inspect `codex mcp --help` if
your version differs.

Confirm that the saved arguments include `--config` and the approved absolute
path. Start a fresh Codex task, request `brain_status`<!-- mcp:graph --> through
the native tool and compare `graph.store_id` with the `doctor` result.
Confirm that only one intended Tedd server is available. Tool discovery alone
is not a successful call; running the Python server directly is not desktop
integration proof. Test scoped reads only with an existing, authorized
subscription; never invent scope identifiers or broaden access to make a test pass.

## Check handoff hooks in a test installation

Handoff receipts and reminders first shipped in RC9.2. In the recorded RC9.2
test, Codex CLI 0.163.0 needed explicit hook configuration. Check `/hooks` in
your host first. If Tedd's handlers are missing, configure the three below at
user level or for the test project. See the [qualification record](CLAUDE_CODE_QUALIFICATION.md#codex-hook-setup)
for the package and host versions that were tested.

First verify the installed package and complete a scoped graph read in
the approved test project. The test profile and project binding must already
exist in the selected process home. Selecting a graph file alone does not
isolate profile, binding, or receipt storage.
Use only an isolated test profile for user-level hooks pointing at a test graph.
If your Codex user home also serves real projects, choose the project-only file
for this test instead. This guide prints definitions; it does not enable hooks.

Use PowerShell 5.1 or later. The packaged adapter uses `py.exe -3`, so check
that exact interpreter for Python 3.10–3.14 and SQLite FTS5 support:

```powershell
$teddLauncher = (Get-Command py.exe -CommandType Application -ErrorAction Stop).Source
& $teddLauncher -3 -B -c @'
import sqlite3
import sys
if not (3, 10) <= sys.version_info[:2] <= (3, 14):
    raise SystemExit('Select Python 3.10 through 3.14 for py.exe -3.')
with sqlite3.connect(':memory:') as db:
    db.execute('CREATE VIRTUAL TABLE check_fts USING fts5(body)')
print(sys.executable)
'@
if ($LASTEXITCODE -ne 0) { throw 'The hook interpreter check failed.' }
```

In the same window, enter the installed package directory and the approved
test graph's configuration file when prompted. This prints JSON for review;
it does not change Codex settings.

```powershell
$teddPluginRoot = (Resolve-Path -LiteralPath (Read-Host 'Absolute installed Tedd directory') -ErrorAction Stop).Path
$teddGraphConfig = (Resolve-Path -LiteralPath (Read-Host 'Absolute approved test graph config.json') -ErrorAction Stop).Path
$teddAdapter = Join-Path $teddPluginRoot 'hooks/codex_handoff.ps1'
$teddChecker = Join-Path $teddPluginRoot 'skills/tedd/scripts/tedd_handoff_hook.py'
if (-not (Test-Path -LiteralPath $teddAdapter -PathType Leaf) -or
    -not (Test-Path -LiteralPath $teddChecker -PathType Leaf)) {
    throw 'The selected installation is missing the Tedd handoff files.'
}
$teddConfigLiteral = $teddGraphConfig.Replace("'", "''")
$teddAdapterLiteral = $teddAdapter.Replace("'", "''")
$teddHookCommand = '$env:TEDD_GRAPH_CONFIG = ''{0}''; & ''{1}''' -f $teddConfigLiteral, $teddAdapterLiteral
$teddHook = @{ type = 'command'; command = $teddHookCommand; timeout = 10 }
$teddHookEvents = [ordered]@{}
foreach ($teddEvent in @('SessionStart', 'UserPromptSubmit', 'Stop')) {
    $teddHookEvents[$teddEvent] = @(@{ hooks = @($teddHook) })
}
@{ hooks = $teddHookEvents } | ConvertTo-Json -Depth 8
```

The command selects the graph for each hook process and calls the installed
adapter directly. It needs no `CLAUDE_PLUGIN_ROOT` setting. The adapter preserves
Codex's input pipe when starting Python. Custom Windows command shells need a
separate check.

Choose the user hook file for the selected Codex profile:

```powershell
$teddCodexHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$teddHookFile = Join-Path $teddCodexHome 'hooks.json'
```

For project-only setup, start from the approved project root and use
`$teddHookFile = '.codex/hooks.json'` instead. Choose one location; hooks in
both locations would run twice. From that project:

1. Review the printed paths. If the selected hook file does not exist, create its
   parent directory and save the JSON there. If it exists, keep a private backup
   and merge the three handlers into its existing event lists. Preserve other
   fields and handlers, including source hooks. Update an existing Tedd handoff
   handler instead of adding a duplicate; check user and project hook files and
   inline hooks in `config.toml` too.
2. Keep these machine-specific paths local. Validate the saved JSON with
   `py -3 -B -m json.tool $teddHookFile`, then start `codex` from this project
   in the same PowerShell window. Follow normal project trust, then use `/hooks`
   to review and trust each definition. Do not write trust hashes yourself.
3. Confirm SessionStart, UserPromptSubmit, and Stop each appear once for Tedd
   as enabled, trusted hooks from the chosen user or project source. In the
   approved test scope, ask Tedd to
   save a synthetic decision, check the closing memory report and receipt, and
   recall the decision in a fresh task. A hook listing alone does not prove saving.

[Codex's hook guide](https://learn.chatgpt.com/docs/hooks) explains project files,
merged configuration, and trust. After an upgrade changes the installed path,
update these commands, restart Codex, and review the definitions again.

Use the [receipt reference](../plugins/tedd/skills/obsidian-knowledge-graph/references/capture-and-correction.md#optional-prompt-handoff-receipts)
for exact checks and [saving limits](MEMORY_WORKFLOW.md#choose-what-may-be-saved)
for read-only or no-file work. `TEDD_NO_LOCAL_WRITES=1` must be set before
starting Codex to silence these hooks and prevent their local state writes.
An unbound task is silent; do not expand its scope to trigger a reminder.
Handoff hooks do not enable source retention.

## Optional source operations

The `tedd-graph` binding above supplies graph reads only. Source acquisition,
reviewed memory binding and private evidence viewing use the separately configured
`tedd_sources` endpoint and trusted task/turn hooks.

Follow [source setup](sources/setup.md) for its graph configuration, scoped
permissions, endpoint arguments and first-use check. Local text needs no Google
sign-in or Office converter. Add qualified document helpers only for the formats
that need them. If Codex uses a non-default `CODEX_HOME`, explicitly pass the same
value to the source server so it can recognize selected managed attachments.

Confirm that the source endpoint is connected before supplying a source
selection. The [qualification page](sources/qualification.md) lists the
recorded Windows checks and their limits.

## Verify an update

Before switching builds, [check rollback limits](KNOWLEDGE_GRAPH_COMPATIBILITY.md#upgrading-from-rc19),
stop older writers and automatic refreshes and verify a graph backup. Include a
separately pinned source endpoint if it can write through `bind_memory`<!-- mcp:source -->.

1. [Compare the installed files](#install-the-reviewed-package) with the
   selected source commit. Use the actual installed directory reported by Codex.
   When running Python commands from that package, use `-B` so Python leaves
   its bytecode cache out of the installed tree.
2. If you configured `tedd-graph` explicitly, inspect `codex mcp get tedd-graph
   --json`. Check the interpreter, server script and exact `--config` argument.
   Follow [interpreter binding](#bind-a-working-windows-interpreter) to replace a
   stale path from the new package while keeping the same approved configuration.
   [Check for duplicate servers](#check-for-duplicate-servers) after either route.
3. If you use sources, inspect `codex mcp get tedd_sources --json` separately.
   Check its interpreter, package path, graph configuration, and source task/turn
   hooks against the version selected for sources. Keep a deliberate source
   version pin. Use [source setup](sources/setup.md) to correct a stale path.
4. If you use handoff reminders, check each handler's path. After a path change,
   restart Codex, review the definitions in `/hooks`, and confirm each intended
   handler appears once and is trusted. See the [handoff hook checks](#check-handoff-hooks-in-a-test-installation).
5. In a fresh task in the approved project, call native `brain_status`<!-- mcp:graph -->. Compare
   `graph.store_id` with `doctor` from the installed CLI. For a custom graph use
   `--config "<absolute-config-path>"` before `doctor` and `validate --full`.
   Retrieve a familiar decision or project record by ID within
   the task's subscription. If sources are enabled, confirm that `tedd_sources`
   is connected and offers `intake_file`<!-- mcp:source --> before selecting a file.

## Keep installation separate from graph maintenance

Run the installed graph CLI's `doctor` with the same interpreter and `-B`.
For an explicitly configured endpoint, pass its absolute `--config` path
before each diagnostic command.
An existing graph must not be reinitialized to fix a launcher problem. An
internal schema-version refusal needs its own verified backup and upgrade
rehearsal. Do not confuse SQLite's internal schema version with Tedd's canonical
v4 graph format, and do not run the v3-to-v4 migration against an existing v4
database. Installation never upgrades graph state automatically.

For rollback, restore the recorded previous binding and bundled-server setting;
removing the explicit entry with `codex mcp remove tedd-graph` does not restore
the old settings for you. Keep configuration backups private.
