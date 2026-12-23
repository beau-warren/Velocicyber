<a name="assessment-modes"></a>

# ![Assessment modes](../assets/docs/headings/h1-assessment-modes.svg)

Choose a mode from `/Modes` to match the pace and oversight your assessment needs:

- [**Emergency Response Mode**](#emergency-response-mode): fast, continuous action with scope monitoring, enforced safeguards and a mandatory journal.
- [**Cautious & Professional Mode**](#cautious--professional-mode): CyberSeek review before execution, manual approval by default and a persistent assessment record.

**Normal Mode** keeps the existing workflow.

Both assessment modes require a plain-text purpose alongside each tool call. If
a proposal fails this check, that call is blocked before execution. The journal
shows which earlier actions ran and their reported results.

<a name="emergency-response-mode"></a>

## ![Emergency Response Mode](../assets/docs/headings/h2-emergency-response-mode.svg)

Use **Emergency Response Mode** during a live incident when **speed, safeguards
and a clear record of actions** all matter. A single neon-pink frame identifies
the mode.

<a name="fast-incident-response"></a>

### ![Fast incident response](../assets/docs/headings/h3-fast-incident-response.svg)

The coding model explains each executable, runs one at a time, checks its result,
and continues **without pausing for per-action approval**. CyberSeek monitors
executable actions asynchronously against the approved `SCOPE.MD` and can stop
a task that appears out of scope. Missing, failed or overloaded observation
stops the run instead of silently disabling Sentinel.

An action may complete before a verdict; stopping cannot undo it. CyberSeek is a
reactive scope keeper, not an automatic execution approver. The operator supplies
clarification when required facts or authorization are missing.

In `/local & cloud models`, search for `MOG` or `M.O.G.` to find both context profiles.
Enter `/Modes → Emergency Response` once an eligible Lambda model is active as the
coding model. Staging a model for a future GPU launch leaves the current coding model active.
Eligible choices are **MOG** (both context profiles), **Cyber-Frost-35B**, **SAGE**,
and **Ergo**, all served on Lambda GPUs. These are reviewed MoE choices plus
**MOG, an explicit dense-model exception**. Hardware requirements and loading times
remain those in [model details](models.md); inclusion does not guarantee low latency.
Pi CPU and API coding models are unavailable in this mode; CyberSeek is the scope
sentinel. Pi Qwen remains available in **Normal Mode** and **Cautious & Professional Mode**.

<a name="safeguards"></a>

### ![Safeguards](../assets/docs/headings/h3-safeguards.svg)

Confirm the authorized scope, assessment identity, UTC window and named network
exceptions before starting. The filesystem and network sandbox remain closed
and locked. Identity headers and the authorization window stay enforced.

[Target identity verification](#verify-before-assessment-traffic) remains an operator
step through `/Modes → Verify target`. Ordinary HTTP traffic cannot reach an
unverified origin/IP. Already verified requests proceed through the broker without
another approval prompt. The initial named-exception list authorizes repeated use
of those exact endpoints and purposes within the scope/window, with each use
recorded. New exceptions require a new assessment. Direct DNS/SSH/raw TCP remain
blocked outside those brokered exceptions.

CyberSeek remains locked as the sentinel; Sentinel OFF is unavailable. Esc/Ctrl+X
stops work. Scope or authorization-window changes require a new assessment.

<a name="journal-and-recovery"></a>

### ![Journal and recovery](../assets/docs/headings/h3-journal-and-recovery.svg)

The mandatory journal records action purposes, exact-call references, results,
assessment identity, approved scope and the operator's continuous-execution policy.
Journal OFF/CLEAR are locked. Records are written as work progresses; a journal
write failure stops execution. Existing collection/upload permissions cover the
separate sentinel records; journals remain local.

`/resume` labels the mode and assessment reference, restores records and starts
CyberSeek. It never replays an interrupted command: inspect actual effects before
continuing. See [record locations and retention](#records-and-recovery) for the
session files shared by both assessment modes.

CyberSeek remains subject to [Adverserial's terms](https://adverserial.ai/terms),
which describe it as an assistant, not an emergency-response system. The mode is
a harness workflow, not a provider endorsement or a replacement for an incident
responder's judgment.

<a name="cautious--professional"></a>

<a name="cautious--professional-mode"></a>

## ![Cautious & Professional Mode](../assets/docs/headings/h2-cautious--professional-mode.svg)

Use **Cautious & Professional Mode** to review each action before execution.
CyberSeek checks the summary and code against your scope. A blue, pink and
green frame identifies the assessment. The journal stays on and the sandbox stays locked.

<a name="execution-approval"></a>

**Execution approval** is available during setup and under `/Modes → Execution approval`
while this assessment is idle.

- **Manual** (default) waits for you to approve each action.
- **Assisted** lets you review and preapprove four fixed checks for the current
  workspace. `pwd` shows its path, `date -u` shows UTC time, and `ls` or `ls -1`
  lists visible top-level names. Results can reach the coding model, so check
  whether paths and names may be shared before choosing this option.

For every use, CyberSeek must allow the exact check and explain why it fits
the approved scope. The frame shows **ASSISTED**. Extra arguments, changes of
directory, file contents, edits, scripts, network operations and other actions
still need your individual approval. The journal records the choice, decision,
approver and reason. Switch back to **Manual** at any time between tasks.
Leaving or resuming the assessment clears preapproval.

<a name="start-an-assessment"></a>

### ![Start an assessment](../assets/docs/headings/h3-start-an-assessment.svg)

Review the complete `SCOPE/SCOPE.MD` contents shown at the start of setup and again
on the confirmation screen. The file path is displayed; cancel and use
`/sentinel → /SCOPE` to edit it before starting. Specify permitted directories or
targets, allowed operations and restrictions explicitly.

Enter the company name, contact email, assessment reference (`SEC-YYYYMMDD`),
source IP addresses, duplicate environment name, and UTC start/end window.
The suggested window starts now in UTC and ends at the same time 14 days later.
Edit the dates to match your authorization before confirming.
Use `YYYY-MM-DDTHH:MMZ / YYYY-MM-DDTHH:MMZ` for the window. All six fields are
required. Source IPs are declarations; the harness cannot change your actual
network egress address.

**Working with GitHub source.** If the files are already in the workspace, tell
the agent where to find them. This requires no GitHub credential.

To fetch a private repository, enter a fine-grained token at the hidden **GitHub source token**
prompt in `/setup`, or set `GITHUB_SOURCE_TOKEN` in the installation’s private `.env`. Select the source organization,
the single repository and **Contents → Read-only** when creating the token.
[GitHub’s fine-grained token guide](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens#creating-a-fine-grained-personal-access-token).

At setup, with the sandbox closed, enter **Source repo** (for example,
`example-org/production`)
and optionally **Source folder** (such as `addons`). Confirm the summary to import
directly into a new directory under your assessment workspace. Leave both blank
to start without importing. Later you can ask in chat, “Copy the addons folder
from example-org/production into this workspace,” and approve the proposed import.
The host reads the credential on demand.
The journal records the default-branch commit and the new local directory. You can
edit the copy and resume later. Publishing edits is a separate operator action.

The host fetches a whole-repository archive (up to 128 MiB), even when you request
one folder. The selected files can total up to 512 MiB and 20,000 files. The
import rejects links and special files and excludes Git history and submodule
contents. The workspace and runtime must share a filesystem.

Supply a small named exception list up front. `[]` means no exceptions. For example:

```json
[
  {
    "name": "qa-ssh",
    "protocol": "ssh",
    "ip": "192.0.2.10",
    "port": 22,
    "purpose": "Inspect the authorized duplicate QA environment"
  }
]
```

Replace documentation addresses with authorized target addresses. At most 16
unique names are supported. Each entry identifies a numeric IP, port, protocol
(`ssh`, `tcp`, or `dns`) and purpose. DNS also requires an exact `query` and
`query_type` (`A` or `AAAA`); it uses TCP to the named resolver.

Review the generated **User-Agent** and **X-Velocicyber-Assessment** header before
confirming. Both encode all six identity fields, preserve the company identity,
and remain fixed for that assessment. Confirmation resets the current journal,
turns recording ON, and locks the filesystem and network sandbox. Original
conversation logs remain. An external Open-mode workspace returns to the default
workspace. A compact blue, pink and green frame identifies **Cautious & Professional Mode**
and shows the assessment reference. The color bands sit flush together and occupy
two terminal cells on each edge.

<a name="optional-sentinel-reviewer"></a>

<a name="required-cyberseek-reviewer"></a>

### ![Required CyberSeek reviewer](../assets/docs/headings/h3-required-cyberseek-reviewer.svg)

**Cautious & Professional Mode** automatically assigns and starts **CyberSeek** when you
confirm the mode. There is no YES/NO reviewer toggle. Supply a valid
`SCOPE/SCOPE.MD`, your Adverserial API key and the confidential API client first.
The setup confirmation discloses API usage charges and sharing of scope, task
context and proposed code. The assessment saves the exact scope version.
**Loading Mode...** replaces the previous screen while CyberSeek starts and its
checks finish, including on resume. Esc or Ctrl+X cancels startup; if it fails,
the previous screen returns with the error.

CyberSeek reviews the main model's complete summary and executable, explains its
verdict with scope quotes, and recommends 1–4 concrete next steps: checks before
approval, ways to verify results, or an in-scope alternative after a denial.
The UI shows **Sentinel Reviewing...** followed by the verdict and reason.
In **Assisted**, **Approved** releases an eligible check. **Human Review Required**
opens the usual dialog when the action needs you or the reviewer is unsure.
**Denied** blocks the action in either setting.

Qwen, Granite and other sentinel models cannot replace CyberSeek in this mode;
Sentinel OFF is also locked. Leave the mode to change these settings. The main
coding model can still use Pi, Lambda or API inference. Switching coding models
preserves the active assessment, conversation, approved scope, identity, journal
and approval setting. Use `/Modes → Normal` or `/new` to leave it explicitly.
**Normal Mode** retains its existing sentinel choices and reactive observation.

Review commands, assumptions, targets and likely consequences before granting
permission, including preapproval. See [Adverserial’s terms, section 6](https://adverserial.ai/terms).
Network requests/exceptions, identity verification and interactive executable
input remain operator-controlled. The reviewer cannot loosen the sandbox,
identity checks, UTC window or named-exception requirements.

A denial withholds the executable and sends the reason and suggested next steps
to both you and the coding model. The model may propose a different in-scope
action, which gets a fresh review. Three consecutive
denied proposals pause for operator input. Human rejection stops the task.
Unavailable, malformed or incomplete CyberSeek reviews block execution; there is
no fallback to another reviewer or to unreviewed execution. Retry when review is
available. An approval belongs only to the exact displayed invocation.

On `/resume`, CyberSeek starts automatically for assessments using this policy.
Older assessments ask once to confirm the required CyberSeek policy and displayed
scope; their identity, conversation and journal are preserved. After changing an
already approved scope, start a new assessment to confirm the new policy. Reviews
and recommendations are recorded in the assessment audit trail. With collection
enabled, predictions also use the existing separate sentinel dataset and shared
upload permissions; they are not verified training labels. Coding exchanges with
withheld/revised proposals remain excluded from complete main-agent examples.
Model review cannot prove the future effects of arbitrary scripts, unseen files,
or changing external systems.

<a name="review-each-action"></a>

### ![Review each action](../assets/docs/headings/h3-review-each-action.svg)

The model must provide a short purpose beside one complete tool invocation.
If the model describes a proposed call and asks for approval in chat, the harness
can request a structured call once before the first action of the turn. This
uses one additional model request. Chat messages cannot grant approval.
If the model repeats the chat request, the harness pauses and tells you why.
The approval screen shows **CyberSeek summary** in bold white for actions reviewed
by CyberSeek. It explains what the call would do, which files or targets it would
affect, and any uncertainty. The coding model’s stated purpose and CyberSeek’s
advice appear in separate paragraphs above the exact arguments. Network uses and
interactive input go directly to the operator for review.

Press **Enter** or click **Approve once** to run that invocation. To reject it,
press **Esc** or choose **Reject / stop**. If you focus **Reject / stop** with the
keyboard, Enter activates that button. **Ctrl+X** stops the task. Missing
explanations, parallel tool calls, unsupported tools and sandbox escalation are
blocked. A running execution must be polled before another action can begin.

Temporary Adverserial billing-connection failures get at most two short retries
before generation starts. This applies to the coding model and CyberSeek reviewer;
it never repeats a dispatched generation or approves an executable. Other review
failures still stop for the operator.

A failure before the first approval does not release the proposed executable.
Keep the saved assessment; after resolving the reported error, retry the request
or use `/resume` to continue. Its scope and authorization window still apply.

An invocation can contain a multi-command script: review all of it. This is not
static proof of a script's effects or a limit of one operating-system process.
Do not approve detached/background jobs or unattended loops. Automatic task
verifiers are disabled in this mode; ask the model to propose each check for review.

`/sandbox` configuration and journal OFF/CLEAR are locked. Use `/Modes → Normal`
to leave the assessment, or `/new` to choose a fresh assessment or a normal
session. Existing assessments remain available through `/resume`.

<a name="verify-before-assessment-traffic"></a>

### ![Verify before assessment traffic](../assets/docs/headings/h3-verify-before-assessment-traffic.svg)

Direct agent networking is isolated; an inherited socket filter also blocks host
Unix sockets and other socket families outside IPv4/IPv6. This mode requires Linux
ARM64 or x86-64 with working user/network namespaces and seccomp. Local software
that needs pathname Unix sockets or io_uring will not work here; leave the mode when that
access is intended. Assessment HTTP(S) uses the controlled
`velocicyber-net` helper; ordinary requests to an unverified target are blocked.
Model-provider, GPU-management and dataset services retain their separate harness
connections and do not receive your assessment identity headers.

Open **`/Modes → Verify target`** for both the request and its evidence.
Only one request at a time can receive evidence. If one is pending, the form
opens it directly without sending traffic. **New request** lets you review
a replacement. Approving a new GET makes the previous exchange read-only.
Canceling before approval keeps the existing exchange active.

1. Select **Server log** or **Header echo**, enter the authorized verification
   URL and pinned IP, then review the single verification GET. It carries the
   saved identity and requires explicit approval.
2. With **Server log**, enter the exact **URL**, **Datetime (UTC)** of receipt,
   **User-Agent** and **X-Velocicyber-Assessment** observed by the server.
   Use `YYYY-MM-DDTHH:MM:SSZ`. Review the fields, edit if needed, then choose
   **Confirm evidence**. Only use actual server observations.
3. With **Header echo**, the harness checks the endpoint response directly.
   A successful JSON response must contain a `headers` object echoing both
   exact identity values. There is no JSON to paste into the form.

**`/Modes → Assessment identity, targets & named exceptions`** shows the saved
identity and overall status for each HTTP(S) origin and pinned IP.

- 🔴 **UNVERIFIED** means no matching evidence is on file.
- 🟡 **PARTIALLY VERIFIED** means a server record matches a verification GET,
  but receipt of the identity headers is unconfirmed. Assessment traffic stays blocked.
  The agent sees that the log was saved and is instructed to pause live work.
  Approving a command or repeating the request cannot change the verification status.
- 🟢 **VERIFIED** means a full echo or log matched both identity headers.
  The assessment window and mode rules still apply.

If the server logs no headers, choose **Partial · Logged**, **Partial · Completed**
or **Partial · Received** to match its timestamp. Enter the UTC datetime, method,
path and HTTP status. Include the URL only if known. Partial timestamps can include
fractional seconds. The timestamp must be within the exchange, allowing five seconds
on either side. Choose **Review evidence → Save partial log**.

Saving a partial record sends no request. The session retains the entered fields
privately. The journal references the file and its digest. You can add full evidence
while that exchange is current. The current exchange and history survive `/resume`.
Other origins or addresses require their own verification.
TLS certificate checks remain enabled. Redirects are returned without following
them. Hostnames need a pinned IP; there is no implicit DNS resolution.
Verification exchanges and ordinary HTTP requests have a 60-second total deadline
and a 2 MiB response limit. Ctrl+X also stops a pending verification.

The helper attaches the fixed identity to every assessment HTTP request and asks
for a separate approval of the actual request. For example, an agent can propose:

```sh
velocicyber-net http --url https://qa.example.invalid/status \
  --connect-ip 192.0.2.10 --summary 'Read the verified QA status endpoint.'
```

Additional options are `--method`, `--headers` (JSON) and `--body-file`. Identity,
Host and HTTP framing headers cannot be overridden. Stored, dispatched, verified,
failed and interrupted states are recorded separately. A local send or HTTP 200
alone is not target-side identity verification. Plain HTTP echoes and operator
logs have the assurance of their source; these records are not cryptographic
attestation or proof of authorization to test.

**Administrator correspondence**

Once the latest verification GET has a response, open
**`/Modes → Verify target → Admin email`**. This works in both assessment modes.
Opening the form sends no traffic.

1. Choose **Email draft → Copy draft** to prepare a message with the assessment
   and request references. Check the contents and send it from your mail app.
   The draft omits identity headers and URL query values.
2. Choose **Paste reply** or **Import .eml**. For pasted replies, include From,
   Date and Subject if available. For a file, browse or enter its path. Files
   must include plain text and be at most 1 MiB. For HTML-only messages, paste
   the visible reply instead.
3. Choose **Review reply**. Check the reported sender, timestamp, references
   and response. Choose **Confirmed**, **Inconclusive** or **Denied** if the
   wording is unclear. Remove sensitive material from the journal comment.
4. Choose **Save to journal**. A conflicting reference blocks the import.
   When the request reference is missing, independently match the reply to
   the displayed request before choosing **Link & save**.

The entry records your interpretation of receipt. It cannot verify the sender,
change technical verification or authorize traffic. Keep the original email
for your records. See [activity journals](usage.md#activity-journals).

<a name="named-exceptions"></a>

### ![Named exceptions](../assets/docs/headings/h3-named-exceptions.svg)

DNS, SSH and raw TCP are blocked by default. A saved name describes a use case;
**it never grants reusable permission**. When the agent requests an exception,
the review shows the exact endpoint, purpose, associated executable and the
explicit exemption from HTTP identity tagging. Each connection/query waits for
**Approve once**. The in-memory approval controls the action; the journal only
records it.

A newly proposed name is added to the assessment's exception list only after that
specific use is approved. Later uses still need approval. A name cannot silently
change its endpoint or purpose. The helper accepts an existing name or a complete
new entry as JSON in `--exception`:

```sh
velocicyber-net dns --exception qa-dns --summary 'Resolve the approved QA AAAA record.'
ssh -o 'ProxyCommand=velocicyber-net tunnel --exception qa-ssh --summary "Open the approved QA SSH connection"' user@192.0.2.10
```

Tunnels expose only the approved numeric endpoint, for that use, and close when
the task stops or its UTC window ends. Their encrypted/application payloads are
not interpreted by the harness: review the executable and remote commands.
This is an explicit untagged exception, including any HTTP carried inside it.
There is no general “open networking” switch within this mode.

<a name="records-and-recovery"></a>

### ![Records and recovery](../assets/docs/headings/h3-records-and-recovery.svg)

`/resume` identifies **Cautious & Professional Mode** sessions by the mode name and
assessment reference (`SEC-YYYYMMDD`), including assessments saved before the first
model turn. It restores the fixed identity, verified target records, named exception catalog and locked sandbox.
Execution approval returns to **Manual**. If initial setup itself is interrupted,
that entry is marked SETUP INCOMPLETE and cannot execute; start a new assessment.
After an interruption, inspect
actual effects before repeating a command: it may have completed before the crash.
Approvals themselves are never restored or automatically replayed.

The private conversation folder contains `JOURNAL.MD`, `journal-events.jsonl`,
`cautious-actions.jsonl`, `assessment-traffic.jsonl`, identity/policy files and any
operator-supplied target-log evidence. Assessment inputs accompany action records.
Writes are flushed as work progresses; the journal is rebuilt from its ledger.
Records remain separate from dataset uploads and cleanup. They are not tamper-proof
against the host account or root. Keep an independently protected copy for official
reporting, and apply your organization's retention policy.

`JOURNAL.MD` includes the full approved scope from `assessment-scope.md`, with
its SHA-256 checksum and the time it was added to the journal. This section is
recorded once per scope snapshot; older assessments receive it on their next
successful resume without clearing prior entries. It uses the saved approval
snapshot, so later edits to the shared scope do not rewrite the record. Control
characters are displayed as escapes; the checksum covers the original snapshot.

Journal summaries still use the selected coding model. Assessment metadata,
scope snapshots and network evidence are not included in those summary requests.
The separate sentinel-review dataset can still include scope under the existing
collection/upload permissions. Tool outputs may independently contain sensitive
target/identity data and enter normal model context or collected training records
when collection is enabled.

The UTC window is enforced before actions and requests. Start a new assessment
with an authorized window when it expires. Normal shutdown stops the task and
terminates the tracked Lambda instance; after a crash, check Lambda separately.
