# Source reference

This page lists supported formats, command requirements and limits. For tested hosts
and installation status, use [qualification and availability](qualification.md).

Start with [using saved sources](usage.md) for everyday requests, or
[source setup](setup.md) for service configuration and the registered identifiers
required by the commands below.

## Representations and coverage

| Input | Preserved representation | Reading limits |
| --- | --- | --- |
| Local text, Markdown, code | Selected UTF-8 bytes or justified whole file | Byte offsets are half-open: start included, end excluded; code is not executed |
| PDF | Exact whole original | Bounded text/page readings with visual review; no acquisition-time page exclusion |
| DOCX, XLSX, PPTX | Exact whole OOXML original | Partial structured readings; optional separate layout rendering |
| Embedded Office images | Images inside the preserved document | Restricted PNG, JPEG, WEBP, AVIF, GIF and BMP when the reader has the required codecs; review every animation frame |
| Standalone images | Exact whole original, including permitted metadata | Separate reviewed PNG views; format, constituent, detail and resource limits below |
| Google API | Version-bound structured REST observation | Partial Docs/Sheets/Slides content, with current-access checks |
| Owner-confirmed Google export | Exact exported DOCX/XLSX/PPTX bytes | Owner-confirmed origin/account; provider revision and current access are unknown |
| Selected web text | Exact supplied text observation | No automatic whole-page acquisition or browsing-history collection |
| Saved email | Single-part `text/plain` | No multipart, HTML or attachment extraction |
| Qualified chat acquisition | Direct export or selected-view observation | Preserve attribution and gaps; no universal live-support connector |

Standalone image support does not expand the embedded Office format set.
Legacy DOC/XLS/PPT and unsafe or uninspectable packages
remain unsupported. A supported extension alone does not guarantee that a file
will pass screening.

Spreadsheet readings preserve formulas and saved cached values without
recalculation. A selected-sheet export is a separate route limited to one literal
sheet without formulas or defined names. Optional LibreOffice rendering is a
derivative: fonts, pagination and calculated cells can differ from Microsoft Office.
Neither a rendering nor extracted text replaces the acquired original.

### Supported image formats

Standalone images use the `image` source kind. These format names describe
bounded readers, not support for every codec variant or file with that extension.

| Format | Retained parts and useful limits |
| --- | --- |
| PNG / APNG | Still image, or animation frames and any separate poster; review every retained part |
| JPEG | Still image; encoded bytes are not exhaustively inspected |
| WebP / GIF | Still images or animation frames as applicable; every retained frame needs review, and previews do not reproduce timing |
| BMP | Restricted uncompressed `BITMAPINFOHEADER` / `BI_RGB` files; private driver and profile extensions are refused |
| TIFF | Bounded classic TIFF pages; unknown tags, private blobs, SubIFD trees and unsupported compression are refused |
| AVIF | Supported still items, auxiliary images and bounded sequences; requires the qualified strict AV1 helper, and unsupported or over-budget sequences can be refused |
| HEIC / HEIF | Supported image items and auxiliary planes through the qualified HEIF reader; encoded HEVC bytes are not exhaustively inspected |
| ICO | Each icon variant, including variants with the same dimensions, is a separate review unit |
| Static SVG | Restricted inert SVG with a fixed approved font; active content, external resources and unsupported constructs are refused |

Exact originals stay in the private archive. Metadata-free PNG views support
overviews and native detail after orientation is applied. Removing metadata from
a view does not remove it from the original. Declared description, identifying
and location metadata must satisfy the source's sensitivity policy before saving;
pixel review does not override that check. These views do not create an OCR or
vector-search index.

Every retained constituent and required uncropped view needs a separate review
receipt; decoding or displaying it is not approval. Image positions use one-based
`--image-unit` values. Native detail uses `--image-rectangle left top right bottom`
in the oriented image's zero-based coordinates, including left/top and excluding
right/bottom. For a saved image, pass the four coordinates in the
`image_rectangle`<!-- mcp:source.render_image --> array, for example `[10, 20, 110, 220]`.
When using the older `argv`<!-- mcp:source.render_image --> form, send four separate strings after the flag.
Use `--image-view reconstruction` for a required uncropped container view.

| Image boundary | Hard maximum |
| --- | --- |
| Encoded original | 64 MiB; a lower configured document byte limit still applies |
| Dimension | 131,072 pixels |
| One constituent | 128 million pixels |
| Total image inventory | 256 million pixels and 256 constituents |
| Overview or native-detail output | 2,048 pixels per dimension; larger detail regions need separate selections |
| Rendered PNG | 8 MiB before transport encoding |
| Source MCP response | 8 MiB including the encoded image and response fields |
| Combined worker/helper operation | 2 GiB memory budget and one 30-second deadline |

These are ceilings, not promises that every file below them can be processed.
Format checks or helper/resource requirements can refuse an input earlier.
An overview may be reduced below 2,048 pixels to meet the PNG budget; read its
returned `output_size`. A native-detail selection is never silently rescaled.
It can exceed a byte or response limit even within the dimension ceiling, in
which case choose a smaller relevant region. A PNG that fits its own byte limit
can still exceed the encoded MCP response budget.

The Linux native-helper route requires a non-root process, an unreadable sealed
in-memory executable, and the existing kernel `suid_dumpable` policy set to zero.
Unknown or incompatible prerequisites cause a refusal; the helper leaves system
settings unchanged. The shared budget reserves memory for the executable copy,
the worker and the native child. These limits are not a security sandbox.

JPEG/HEVC can preserve bytes that a decoder ignores inside encoded image data.
The response discloses `encoded_bytes_not_exhaustively_inspected` rather than
claiming those bytes were reviewed. Declared metadata, structural, native-warning
and every-constituent checks remain required; AV1 keeps its qualified strict
validation. Color, HDR, timing and auxiliary-plane interpretation also have
explicit limits: previews use 8-bit color without calibration or HDR reproduction,
and auxiliary-plane values are not calibrated measurements. The [image procedure](../../plugins/tedd/skills/tedd/references/source-preservation.md#review-a-standalone-image-before-keeping-it)
defines review and separate owner/model permissions. Check the [archive compatibility and rollback requirements](setup.md#choose-the-build-and-preserve-a-rollback-path)
before enabling image preservation.

## Identity and scope

An immutable source reference has the shape
`tedd-source://<archive-id>/<scope-id>/<manifest-digest>#<anchor>`. Use returned
identifiers and anchors. A PDF page, spreadsheet cell and embedded frame are not
interchangeable anchor numbers.

The source scope includes the graph store ID and generation, namespace and exact
authorized subject IDs. Commands also bind the registered consumer, producer agent,
task, run and subscription. A remembered title, email address or source-supplied
identifier cannot replace those bindings.

Local intake derives source identity from the normalized selected path and version
from acquired bytes. It does not infer that a renamed file is the same logical
source. Google identities and owner-confirmed exports have separate provenance
rules. Known excerpt relationships group exclusions and forgetting; they do not
turn owner assertions into independently verified provider identity.

## Limits

| Boundary | Default / hard maximum |
| --- | --- |
| Initial total archive quota | 5 GiB; optionally lower at initialization |
| Text/chat-like acquired input | 8 MiB |
| PDF or Office acquired input | 64 MiB |
| PDF page count | 256 |
| Manifest | 1 MiB |
| Derived reading | 32 MiB and at most 4,096 units |
| Browser export batch | At most 8 files, also bounded by the document acquisition ceiling in aggregate |
| Evidence response | 12,000 characters by default; at most 48,000 and 5 versions |
| Metadata lookup | Up to 5 results per snapshot-bound page |

Acquisition byte ceilings can be lowered without deleting history. The total quota
is set through `init --max-bytes`; that interface cannot change an existing quota.
An operation that exceeds a limit is refused; existing history is kept. Complex
documents may reach a format or safety limit before reaching the byte ceiling.

Capture also enforces a 100,000-file inventory bound, with a 200,000-file
maintenance reserve. These file limits do not guarantee response times. Checks
for excluded sources still need work as archives grow; the
[graph benchmarks](../SCALE.md) do not measure source-archive performance.

## Commands and tools

The CLI requires `--config` before its subcommand. Scoped commands require
`--consumer-id`, `--producer-agent-id`, `--task-id`, `--producer-run-id`,
`--subscription-id` and one or more `--subject-id` flags. `status` and `disable`
omit those session flags. Connection-level Google controls instead
bind the explicitly selected account, client and private credential root.

For `capture_google`<!-- mcp:source -->, send the task scope, the private
`metadata`<!-- mcp:source.capture_google --> file path, and the current
`workflow_state`<!-- mcp:source.capture_google -->. Active and waiting workflows can capture a
linked source. For a paused, closed, or excluded workflow, the tool returns `inactive`
before Google sign-in. The host checks retention and provider access before saving. To verify the downloaded bytes against an
expected digest, include `acquired_sha256`<!-- mcp:source.capture_google -->.
The existing Google capture flags also work in a single argument array.

If an export batch descriptor or Google metadata file is missing or cannot be opened,
the tool returns `source_unavailable`. Check the descriptor path and file access before retrying.

Source MCP command tools accept an `argv`<!-- mcp:source.intake_file,import_exports,list_google,capture_google,inspect,render_image,render_document,lookup,owner_view,bind_memory,check_memory --> array
of operation flags. On endpoints that advertise named inputs for
`lookup`<!-- mcp:source -->, you can search saved source metadata directly.
Use the identifiers from your registered task. For example:

```json
{
  "consumer_id": "consumer-example",
  "producer_agent_id": "agent-example",
  "task_id": "task-example",
  "producer_run_id": "run-example",
  "subscription_id": "subscription-example",
  "subject_id": ["project-example"],
  "query": "logo"
}
```

The six identity and scope fields are required. The subject list can contain
multiple authorized subjects. Add a query, source ID (`source_id`<!-- mcp:source.lookup -->),
or version (`source_version`<!-- mcp:source.lookup -->) to narrow results. To continue,
send the returned page offset as `offset`<!-- mcp:source.lookup --> and its snapshot digest as
`snapshot_sha256`<!-- mcp:source.lookup -->. Older endpoints accept the flag array.
Send one input form per call.

For a local file selected in the current Codex turn, call `intake_file`<!-- mcp:source -->
with the six scope fields above, the selected file path in `input`<!-- mcp:source.intake_file -->,
the private descriptor path in `metadata`<!-- mcp:source.intake_file -->,
and the digest of the selected bytes in `acquired_sha256`<!-- mcp:source.intake_file -->.
Named file intake calls omit workflow state. Codex uses its active turn, selected files and
retention permissions. The older flag array still requires `--workflow-state`
for compatibility. The standalone CLI uses that flag to determine whether to collect.

Set `purpose`<!-- mcp:source.intake_file --> to `fact` for supporting evidence,
`context` for task context, or `keep` when the user asks to keep the file.
For a whole file, give a nonblank `whole_file_reason`<!-- mcp:source.intake_file -->
of up to 512 characters. To select a byte range instead, give both
`byte_start`<!-- mcp:source.intake_file --> (zero-based, inclusive) and
`byte_end`<!-- mcp:source.intake_file --> (exclusive and greater than the start).
The end must fit in a signed 64-bit integer. A missing endpoint, negative start,
or end outside those bounds returns `invalid_request`. An empty path or one
containing a NUL character also returns `invalid_request`.
For a relevant excerpt from generated or dependency files, also set
`relevant_generated`<!-- mcp:source.intake_file --> to true. An optional
`input_root`<!-- mcp:source.intake_file --> confines the selection to files
inside that absolute directory. Set `use_once`<!-- mcp:source.intake_file -->
to true to skip preservation.

To review an image, set `review_only`<!-- mcp:source.intake_file --> to true and
pass its one-based `image_unit`<!-- mcp:source.intake_file -->. Use
`image_rectangle`<!-- mcp:source.intake_file --> for a crop in full-resolution
coordinates. Negative origins, empty or reversed rectangles, and crops extending
outside the oriented image return `invalid_request`. Review and acknowledgment
are separate from permission to preserve the file. The older flag array also works.
For private image review by the owner, use `owner_review`<!-- mcp:source.intake_file -->
with review-only mode on a host with the private viewer. To inspect Office layout,
set `document_page`<!-- mcp:source.intake_file --> to the one-based page number in
review-only mode. For PDF intake, `visual_pages`<!-- mcp:source.intake_file --> is
the number of pages visually reviewed and must match the reader's count. Both
page fields accept integers from 1 to 256. An image unit below 1 or a page value
outside those bounds returns `invalid_request` before Tedd reads the file.

To read an excerpt, call `inspect`<!-- mcp:source --> on an endpoint that offers it.
Use the same six task and scope fields and pass the exact saved
`source_uri`<!-- mcp:source.inspect --> from a lookup result. You can set
`max_chars`<!-- mcp:source.inspect --> to a whole number from 1 to 48,000.
The default is 12,000 characters. If the reply exceeds your budget, inspection
returns `limit_exceeded`. A malformed URI or a budget outside that range returns
`invalid_request`. The flag-array form also remains available.

To verify a saved memory, call `check_memory`<!-- mcp:source --> with the same
six scope fields and the memory's `id`<!-- mcp:source.check_memory -->. To check
an earlier revision, include its positive `revision`<!-- mcp:source.check_memory -->.
Use `max_chars`<!-- mcp:source.check_memory --> to set the total reply budget
from 201 to 48,000 characters. The default is 12,000. By default Tedd checks
up to five source versions. To check fewer, set
`max_versions`<!-- mcp:source.check_memory --> to a number from one to four.
A malformed memory ID or revision returns `invalid_request`. Values outside
the character or source-version budgets return `limit_exceeded`.

To list a Google Drive folder, call `list_google`<!-- mcp:source --> on a
Codex endpoint configured for a reusable read-only Google connection. The user
must have linked the folder in this task. When the tool advertises named inputs,
pass the same six task and scope fields and the `folder_id`<!-- mcp:source.list_google -->
of the linked folder or one of its descendants. Use the ID after `/folders/`
in the URL. It accepts 1 to 256 ASCII letters, digits, underscores, or hyphens.
A full URL or malformed ID returns `invalid_request` before Google sign-in.
Omit `page_token`<!-- mcp:source.list_google -->
for the first page. If the response has a nonempty `next_page`, pass that value
as the page token for the same folder. Each page contains metadata for up to
100 entries. Listing creates no archived copy. The host may open browser consent.
The standalone CLI returns `capability_unavailable` for a valid listing request
because the Google connection comes from the host.

To render a saved image unit, send `render_image`<!-- mcp:source --> the six task and scope
fields and its exact `source_uri`<!-- mcp:source.render_image -->. The default view is
`presentation`. Use `image_view`<!-- mcp:source.render_image --> set to `reconstruction` for a
supported uncropped container view. Omit the rectangle for an overview. A successful
call returns a PNG image block and its metadata. A malformed URI or a rectangle with
negative coordinates, zero area, reversed edges, or edges outside the oriented image
returns `invalid_request`. An in-bounds crop wider or taller than 2,048 pixels
returns `limit_exceeded`.

To read a page from a saved Office document, call `render_document`<!-- mcp:source -->
with the six task and scope fields, the saved `source_uri`<!-- mcp:source.render_document -->
and an integer `document_page`<!-- mcp:source.render_document --> from 1 to 256.
The host supplies the Office reader and returns the page as a PNG. An invalid URI
or a page outside this range returns `invalid_request`. A valid page number beyond
the end of the document returns `source_unavailable` on the conversion route.

To link a memory to an archived source, call `bind_memory`<!-- mcp:source --> with the
following nine required fields. The packet must cite the exact archived source URI.

| Field | What to send |
| --- | --- |
| `input`<!-- mcp:source.bind_memory --> | Path to the private graph capture packet. |
| `consumer_id`<!-- mcp:source.bind_memory --> | The task's registered graph consumer. |
| `producer_agent_id`<!-- mcp:source.bind_memory --> | The agent instance registered for that consumer. |
| `task_id`<!-- mcp:source.bind_memory --> | The task registered for that consumer. |
| `producer_run_id`<!-- mcp:source.bind_memory --> | The run that produced the capture. |
| `discovery_kind`<!-- mcp:source.bind_memory --> | The kind of discovery, such as `verification` or `decision`. |
| `based_on_watermark`<!-- mcp:source.bind_memory --> | The graph watermark the producer read before preparing the packet. |
| `source_subscription_id`<!-- mcp:source.bind_memory --> | The active subscription that grants access to the source. |
| `source_subject_id`<!-- mcp:source.bind_memory --> | A nonempty array containing the exact entity IDs in that subscription's scope. |

For a preview, set `dry_run`<!-- mcp:source.bind_memory --> to true and give
`plan_output`<!-- mcp:source.bind_memory --> a new private file path. Review the
proposed changes. To apply them, send the same packet and scope, pass the returned
`fingerprint` as `expect_fingerprint`<!-- mcp:source.bind_memory -->, and put the
signed plan's path in `expect_plan_file`<!-- mcp:source.bind_memory -->. Omit the two
preview fields. The endpoint uses `review_safe` mode. Existing callers can still
send the graph capture flags in `argv`<!-- mcp:source.bind_memory --> alone.

If the tool returns `review_required`, refresh the task's graph context, preview the
packet again, and review the new plan before applying it. For `invalid_request`,
check the capture fields and the records in the packet. For `source_unavailable`,
check the packet and signed plan paths. A preview needs a **new** plan output
filename in a private directory. Keep any existing plan file intact. A
`scope_denied` response means the task lacks access to perform the binding.

If an apply reports an I/O or internal error, check whether the memory was saved.
Replaying the same reviewed packet and plan returns `duplicate` if it already committed.

Configuration and helper executables are fixed
by the host. `acknowledge_review`<!-- mcp:source --> instead takes a
`review_id`<!-- mcp:source.acknowledge_review -->; `disconnect_google`<!-- mcp:source --> and `reconnect_google`<!-- mcp:source --> take empty objects and
request host confirmation. Check the loaded endpoint's tool list before use.

| Task | Source MCP | CLI equivalent |
| --- | --- | --- |
| Preserve selected local evidence | `intake_file`<!-- mcp:source --> | `tedd_sources.py intake-file` |
| Import an owner-reviewed export batch | `import_exports`<!-- mcp:source --> | Use the configured endpoint. Send the batch path in `input`<!-- mcp:source.import_exports --> and the six scope fields, or use the existing flag array. The standalone CLI has no owner-confirmation adapter. |
| Find / inspect saved evidence | `lookup`<!-- mcp:source -->, `inspect`<!-- mcp:source --> | `tedd_sources.py lookup`, `inspect` |
| Link evidence to a reviewed graph memory | `bind_memory`<!-- mcp:source --> | `knowledge_graph.py capture` with source bindings |
| Check a memory's evidence | `check_memory`<!-- mcp:source --> | `knowledge_graph.py source-evidence` |
| Open the owner viewer | `owner_view`<!-- mcp:source --> | `tedd_sources.py owner-view --private-viewer` |
| Review a standalone image | `intake_file`<!-- mcp:source --> with review flags, then `acknowledge_review`<!-- mcp:source --> | The qualified source endpoint owns review delivery and acknowledgment; a standalone CLI render is not a review receipt |
| Read saved image pixels | `render_image`<!-- mcp:source --> | `tedd_sources.py render-image`; format helpers and access checks still apply |
| Read a saved Office page | `render_document`<!-- mcp:source --> | `tedd_sources.py render-document`; requires qualified Office layout helpers |
| Disconnect / prepare Google recovery | `disconnect_google`<!-- mcp:source -->, `reconnect_google`<!-- mcp:source --> | `tedd_sources.py disconnect-google`, `reconnect-google`; explicit account/client/credential bindings and owner confirmation |
| Restrict / forget / recover | No public MCP tools | `tedd_sources.py restrict`, `forget`, `recover` |

To open text in the private viewer, send the six scope fields and the exact
`source_uri`<!-- mcp:source.owner_view -->. Flag arrays still require `--private-viewer`.
For another display mode, choose a PDF `page`<!-- mcp:source.owner_view -->,
an Office `document_page`<!-- mcp:source.owner_view -->, or set
`image`<!-- mcp:source.owner_view --> to true. Pages are numbered 1 to 256.
Only image mode accepts `image_rectangle`<!-- mcp:source.owner_view --> for a crop
or `image_view`<!-- mcp:source.owner_view --> to select `presentation` (the default)
or `reconstruction`. The same rule applies to `--image-rectangle` and `--image-view`.
The `max_chars`<!-- mcp:source.owner_view --> budget is 1 to 48,000 (default 12,000).
It counts the whole encoded source unit, including its metadata. If the selected
unit cannot fit, the viewer receives no content and the tool returns `limit_exceeded`.
The model receives a dispatch receipt, with geometry or page details for
rendered views. Source text and pixels go only to the private window.
If an authorized request returns `invalid_request` for the URI, copy the exact
URI from the lookup result and retry.

The table shows command names. Use each command's `--help` for complete syntax,
[setup](setup.md) for a first capture, and the
[packaged procedures](../../plugins/tedd/skills/tedd/references/source-backed-memory.md)
for binding, viewing and maintenance. The local CLI runs under the operator's
authority and does not exercise Codex's task-selection or cancellation hooks.
Do not use it to bypass a source operation that those hooks denied. Acquiring
Google content through the API or reading provider-checked evidence requires the
configured source endpoint and its provider session.

## Results and recovery

The [glossary](../../plugins/tedd/skills/tedd/references/glossary.md#results-and-refusals)
gives each result in plain words; the tables below add the next action.

| Result | Meaning / next action |
| --- | --- |
| `inactive` | Collection is disabled or the workflow does not permit capture; nothing was saved by this attempt |
| `not_preserved` | Selection or retention policy did not produce a saved source |
| `duplicate` | Exact evidence already exists; use the returned receipt |
| `partial` | Inspect individual export receipts: earlier files may have committed |
| `capture_incomplete` | Check the [operation that returned it](#when-an-operation-returns-capture_incomplete) before retrying. |
| `review_required` | Refresh the task context, preview the packet again, and apply using the new reviewed plan and fingerprint. |
| `scope_denied` | Scope or authority does not permit the operation; do not widen it to retry |
| `privacy_rejected` | A private file, directory or source fails its privacy checks; correct only the intended approved input or work-file setup |
| `capability_unavailable` | The operation needs a host tool or connection that is missing, unconfigured or unqualified |
| `source_unavailable` | The selected source or reader is unavailable; check source access and reader recovery state before retrying, without substituting different evidence |
| `invalid_request` | Check the loaded tool's required fields and their types. When using `argv`<!-- mcp:source.intake_file,import_exports,list_google,capture_google,inspect,render_image,render_document,lookup,owner_view,bind_memory,check_memory -->, send only that field, with up to 64 strings of at most 8,192 characters each. |
| `source_corrupt` | The source or its metadata failed validation. For direct local file capture, check that `--acquired-sha256` is valid and matches the bytes actually acquired. |
| `owner_view_dispatched` | The private viewer received the selected content. Reading or approving it is a separate action. |
| `limit_exceeded` | The operation exceeded a limit; check which one before choosing a smaller permitted operation |
| `reauthentication_required` | The provider rejected the saved grant; renew consent through the configured route |

On macOS, direct native PDF, Office and image reader calls can return
`capability_unavailable` with `reason: macos_worker_boundary_unqualified`.
The native worker's resource/crash-privacy boundary is not qualified; installing
more codecs or retrying unchanged cannot resolve it. No worker parsing or native
launch takes place through that boundary. The parent may already hold approved
source bytes. Composite import results retain their existing `not_preserved`
shape with a capability reason. The [optional isolated Mac reader](setup.md#optional-isolated-mac-reader)
provides a separate route for supported operations; it does not enable the native
worker. Check [current qualification](qualification.md#current-availability)
before configuring it.

Always inspect coverage, warnings and cleanup/recovery fields as well as status.
Successful capture can coexist with incomplete export cleanup. Keep edited files
and pending recovery intact; do not repeat an unchanged blocker or report deletion
until verified. See [viewing and maintenance](../../plugins/tedd/skills/tedd/references/source-viewing-and-maintenance.md).

### When an operation returns `capture_incomplete`

| Operation | Next step |
| --- | --- |
| File or document capture | Supply both bounds for a byte range. For text, check that the reader obtained readable content. For a PDF, complete the required page inspection. |
| Tool result | Use the output actually delivered to the task, with `capture_method` set to `delivered_output`. |
| Google capture | If the fetched bytes differ from the acquired digest, obtain and review the current version through the authorized provider route before capturing it. Keep the earlier version's digest with its own evidence. |
| Paginated `lookup` | Use the same scope and search arguments. Pass the previous page's `next_offset` as `--offset` and its `snapshot_sha256` as `--snapshot-sha256`. If the snapshot changed, restart at the first page. |
| `forget` | Preview the exact source without `--expect-impact` or `--confirm-forget`. Review the affected versions and memories. After approval, confirm with `--confirm-forget --expect-impact <reviewed digest>` using that preview's `impact_sha256`. If the impact changed, review a fresh preview before confirming. |
| Interrupted archive write | Preserve existing receipts and follow [archive recovery](../../plugins/tedd/skills/tedd/references/source-viewing-and-maintenance.md#pause-forget-and-recover-deliberately) to determine what was saved. |

### Image review and preservation results

Image progress uses `stage` in addition to the operation's `status`:

| Stage | Meaning |
| --- | --- |
| `acquired` / `decoded` | Bytes were obtained or decoded; no preservation claim |
| `rendered` | A selected view was produced; acknowledgment is still separate |
| `reviewed` | The delivered view was acknowledged for its exact bytes, task and audience |
| `preserved` | A durable archive receipt identifies the saved original |
| `bound` | A reviewed graph write linked a memory to the preserved source |

`source_review` with `preserved: false` is a review response. For model review,
inspect the returned image before sending its `review_id`<!-- mcp:source.acknowledge_review --> to `acknowledge_review`<!-- mcp:source -->.
Human-only review uses the private viewer's confirmation instead. Receipts expire
with the active turn and cannot authorize changed bytes. Read status, reason and
coverage together; a saved original can coexist with a failed memory binding.
Keep its valid source receipt in that case.

### Google connection results

Disconnect reports the local and provider outcomes separately:

| Field | Meaning |
| --- | --- |
| `local_access_disabled` | Whether this connection is locally disabled |
| `credentials_removed` | Whether its saved credential was removed |
| `provider_revocation` | `not_started`, `sending`, `confirmed`, `proven_not_sent` or `uncertain`; local disable does not prove provider revocation |
| `sender_retired` | Whether that local revocation sender can no longer send |
| `replacement_generation_active` | Whether a newer connection is active when the earlier result is reconciled |

`google_disconnect_cancelled` leaves the connection unchanged.
`google_disconnect_incomplete` can mean local access was disabled while credential
removal remains incomplete. Reconciling the same operation ID returns its existing
outcome; it does not silently retry an uncertain revocation against a replacement
grant.

`google_recovery_awaiting_consent` means the owner approved preparation for fresh
consent, not that access has resumed. `earlier_revocation_uncertain` preserves
that uncertainty. After consent, inspect the saved source through the configured
endpoint to check restored access; no new capture is needed. `source_corrupt`
during a separate capture is not proof of failed sign-in and must not be bypassed
by rewriting source identities. Follow [disconnect and recovery](usage.md#disconnect-and-recover-google-access)
for the warning and owner steps.
