<a name="using-velocicyber"></a>

# ![Using Velocicyber](../assets/docs/headings/h1-using-velocicyber.svg)

<a name="first-session"></a>

## ![First session](../assets/docs/headings/h2-first-session.svg)

- `/api`: select CyberSeek (the default), CyberKimi or CyberGLM.
- `/local & cloud models` (shortcut `/local`): select a Pi CPU or Lambda GPU model,
  then confirm it or view its hardware/download details.
  MOG first offers **64K** or **1 million** context; each has its own GPU requirements.
  While a GPU boots, you can stage a different model for that instance; during
  termination, you can stage one for the next launch. Uploads already in progress
  keep cloud choices locked. The staged model must fit the approved GPU; selecting
  it never resizes or relaunches an instance. Staging lasts until the harness closes.
  An uninstalled Pi model asks for download approval; No or Esc cancels without
  changing your current model or session.
- `/gpu`: choose available GPU capacity and review price before launching a paid instance.
- `/new` and `/resume`: start or resume a conversation.
- `/journal`: ON/OFF for the activity journal; CLEAR resets it after confirmation.
- `/Modes`: choose [**Cautious & Professional Mode**](modes.md) for manual approval or [assistance with four local checks](modes.md#execution-approval), required assessment identity, a locked sandbox, verified HTTP requests and named network exceptions. Choose [**Emergency Response Mode**](modes.md#emergency-response-mode) for continuous execution, mandatory journals and reactive CyberSeek observation; its UTC-date reference/start are prefilled and editable.
- `/sandbox`: choose an isolated workspace or access using your Linux account permissions.
- `/sentinel`: choose Qwen, Granite or CyberSeek as the optional sentinel; use `/SCOPE — Edit scope restrictions` to edit `SCOPE/SCOPE.MD`.
- `/data-collection`: enable collection, control compacted-session eligibility, or manually upload.
- `/upload-perms`: approve uploads; collection and upload permission start **OFF**.
- `/queue`: view, pause, resume, or clear queued prompts. Enter queues a prompt while the model is busy; Ctrl+X interrupts and pauses the queue.

Switching coding models in **Cautious & Professional Mode** keeps the assessment,
conversation, journal and approval requirements. Leave it explicitly through
`/Modes → Normal` or `/new` when a normal session is intended.

For Adverserial coding, sentinel and journal requests, a temporary connection failure
while obtaining billing authorization gets up to **two retries**, after **2 and 5 seconds**.
These attempts happen before model generation; this recovery never replays
dispatched inference or commands. Authorization denials, rate limits, certificate
or attestation failures, and invalid responses still stop. After three failed
authorization attempts, the request stops with an explanation. An interrupted
authorization can leave a temporary allowance reservation at the provider.

Closed access shares exactly the selected workspace. Copy required files into it
before a task, and select the project root with `--workspace` when the agent needs
its parent files or `AGENTS.md`. The harness root and private storage cannot be
used as a closed workspace. Symlinks pointing outside the shared project do not
expose those host files. Install project dependencies inside the workspace (for
example, in its `.venv`); host home tools, shell startup files and credentials are
not inherited. System tools in `/usr` remain available, and API/Lambda/Pi model
connections stay managed by the harness. Agent home and `/tmp` are disposable.
Background commands in closed mode stop when the agent turn ends; start services
that must outlive a turn manually or through Open mode.

Use `/sandbox > Open` deliberately for host administration, home-installed tools,
or device access. It bypasses this isolation, uses your account permissions, and
resets on restart. Switching back does not undo previous actions or erase context.
Both **Cautious & Professional Mode** and **Emergency Response Mode** lock this configuration; leave the active mode to change it.
See [security boundaries](../SECURITY.md#runtime-boundaries) for networking limits.

Menus filter as you type `/` and the command name. Activating a model from the main menu begins a new session. The dashboard identifies the active model and runtime states.

Use the harness's shutdown flow to terminate a tracked Lambda instance. After an unexpected crash or power loss, check your Lambda account: provider billing can continue until termination is confirmed.

<a name="activity-journals"></a>

## ![Activity journals](../assets/docs/headings/h2-activity-journals.svg)

`/journal` uses the same filterable menu: **ON**, **OFF**, **CLEAR**. It starts OFF
when the harness opens. ON records new activity; OFF keeps previous entries and
stops recording and summary requests. `/new` keeps your current preference;
**Cautious & Professional Mode** and **Emergency Response Mode** reset/enable the journal on confirmation and lock OFF/CLEAR
while the assessment is active.
`/resume` restores that conversation's saved journal setting. Change these
settings between tasks, or use Ctrl+X to stop the current task first.

The menu shows the file location:
`.runtime/conversations/<session-id>/JOURNAL.MD`. Open it in a text editor to review
it. In a file manager, enable hidden files (usually Ctrl+H) to see `.runtime`.
Resume an older conversation and open `/journal` to find its saved path.
The accompanying `journal-events.jsonl` is the authoritative journal record;
Markdown is rebuilt from it when the journal reopens. Both files are private and excluded from Git.
Copy the Markdown and relevant original evidence when preparing a report.
In **Cautious & Professional Mode** and **Emergency Response Mode**, the journal also includes the full approved
scope snapshot and its SHA-256 checksum. Recording this section uses no extra
model tokens and does not add it to journal-summary requests or dataset uploads.
Use [`/Modes → Verify target`](modes.md#verify-before-assessment-traffic) to enter
server evidence for the latest request. Choose a **Partial** record when the
server logged no identity headers. The journal references the private record.
Partial records grant no network access.

Under **Admin email**, review a pasted reply or a plain-text `.eml` file before
saving it. `JOURNAL.MD` records the request reference, reported sender and date
when available, your response classification, edited comment and a SHA-256
digest of the input. The harness skips identical imports within the session.
Keep original messages separately.

Entries include UTC timestamps, model/workspace/scope-version context, proposed
tools, observed command/file results, interruptions, compaction and sentinel
notices. References point to the session transcript using event hashes and
available item/call IDs. Output excerpts are bounded and sanitized, including
host/IP masking; retain separately authorized evidence needed for client reports.
A proposed tool call is not proof of execution, and exit code 0 is not proof of
a confirmed vulnerability. Model reports and summaries are marked unverified.

ON requests at most one tool-free summary after a successful turn, from the
selected coding model. Each request covers only a bounded tail of that turn's
new journal records (up to 6,000 characters), with a 256-token output budget and
a 60-second request deadline. Ergo uses a 2,048-token budget to allow for its
always-on reasoning before the same short summary. Cyber-Frost 35B disables reasoning
for this bounded summary request. Long turns still retain earlier activity entries;
the summary identifies the entries it covers. Summary failure or cancellation
keeps the activity records and does not fail completed coding work. OFF makes
no journal-summary requests. Journaling does not require fine-tuning collection.

**CLEAR requires confirmation and cannot be undone.** It replaces only the
current session's journal and journal event records, preserves ON/OFF, and starts
recording from that point. It does not erase conversation history, engine logs,
scope files or datasets. Earlier entries are not imported again on resume.
Clearing does not remove copies you exported previously.

Journals and summary calls are outside the Hugging Face upload/cleanup pipeline.
Summary requests send sanitized excerpts to the currently selected inference
provider. Automatic sanitization is not a confidentiality guarantee. Review
findings and supporting evidence before using a journal in a client report;
local editable files are not tamper-proof evidence storage.

<a name="data-and-sentinel"></a>

## ![Data and sentinel](../assets/docs/headings/h2-data-and-sentinel.svg)

Data destinations belong to the person installing the harness. Main-agent data uses `FINETUNING_REPO`; sentinel observations use `SENTINEL_FINETUNING_REPO`. Set full `account/dataset-name` IDs, with write permission for your `HUGGINGFACE_API` dataset-upload token. The separate `HUGGINGFACE_READ_API` token is only for model downloads. The destinations must be different.

The shared collection/upload controls govern both pipelines. Raw local records may contain confidential task content. Derived data is scrubbed and deduplicated before append-style publication, but automated scrubbing is not a guarantee: review your data and authorization before enabling uploads. Local published records are cleaned up only after a confirmed remote commit and a durable receipt; unconfirmed/pending records are retained. Conversation history for `/resume` is stored separately.

When a Pi coding model is loaded, enabling a **local** sentinel offers
a confirmation to unload it and start the observer. Scope validation happens
before unloading. The confirmation names the coding provider used next: an
already selected API/GPU provider is kept; Pi coding switches to a ready GPU
model if available, otherwise the selected API model. Queued prompts pause
until resumed through `/queue`. Cancel keeps the Pi model running. If Sentinel
fails to start after unloading, retry it or explicitly turn it OFF before coding.

Edit scope between tasks with `/sentinel` → `/SCOPE`. Save with Ctrl+S or the
Save button; Esc/Cancel discards edits. Saved rules apply to the next **Normal Mode**
task; both assessment modes require a new assessment to confirm a changed scope.
Mode setup shows the full scope and its file path before you confirm.
The editor preserves outside changes instead of overwriting them; reopen if
another editor changed the file. Personal scope stays outside Git.

CyberSeek Sentinel uses the existing confidential API connection and can run alongside
Pi coding. Its enable prompt explains API usage charges and sharing of scope, task
context and executable code. No local sentinel model is loaded for this option.

In normal mode, the sentinel is a **reactive monitor**: actions can finish before
its verdict. [**Cautious & Professional Mode**](modes.md) automatically starts CyberSeek as
the required reviewer; there is no reviewer toggle or local-reviewer option.
CyberSeek reviews the code and suggests next steps. **Manual** waits for you.
Under `/Modes → Execution approval`, **Assisted** can approve four preapproved
local checks. Failed or incomplete reviews block actions. Network uses and
interactive input remain human-controlled. Neither mode guarantees correct scope
judgment. Sentinel records use the same collection/upload controls
and separate dataset; predictions are not verified labels. Review and correct them
before fine-tuning.
