<a name="cautious--professional"></a>

<a name="cautious--professional-mode"></a>

<a name="assessment-modes"></a>

# ![Assessment modes](../assets/docs/headings/h1-assessment-modes.svg)

Choose **Cautious & Professional Mode** from `/Modes` for an assessment that needs
operator review before execution and a persistent activity record. Choose
**Emergency Response Mode** for continuous sequential execution with a reactive
scope sentinel and the same identity, isolation and recordkeeping requirements.
Normal mode keeps the existing workflow.

<a name="emergency-response-mode"></a>

## ![Emergency Response Mode](../assets/docs/headings/h2-emergency-response-mode.svg)

Select an eligible coding model first, then `/Modes → Emergency Response`.
Eligible choices are **MOG** (both context profiles), **Cyber-Frost-35B**, **SAGE**,
**Ergo**, and the Pi **Qwen3.5-35B-A3B IQK**. These are reviewed MoE choices plus
**MOG, an explicit dense-model exception**. Hardware requirements and loading times
remain those in [model details](models.md); inclusion does not guarantee low latency.
API coding models are unavailable in this mode; CyberSeek is the scope sentinel.

Setup suggests `SEC-YYYYMMDD` from the **current UTC date** and the **current UTC
start time**. Both are editable. Enter the authorized end time, company, contact,
source IPs and environment; these are never inferred from a previous assessment.
Review the complete scope and identity before confirming. The date-based reference
can repeat for multiple assessments that day; each saved session has its own ID.

After confirmation, a single neon-pink frame identifies the mode. The coding model
supplies a short purpose and one full executable at a time, receives its result,
and continues **without per-action approval**. CyberSeek observes executable actions
asynchronously and can stop the task. It is not an automatic execution approver.
An action may complete before a verdict; stopping cannot undo it. Missing, failed
or overloaded observation stops the run instead of silently disabling Sentinel.
Ask the operator when required facts or authorization are missing.

The sandbox stays closed and locked. Identity headers, UTC window and target
verification below still apply. `/Modes → Verify target` remains an operator step;
ordinary HTTP traffic cannot reach an unverified origin/IP. Already verified
requests proceed through the broker without another approval prompt. Confirming
the initial named-exception list authorizes repeated use of those exact endpoints
and purposes within the scope/window, with each use recorded. New exceptions cannot
be added during automatic execution: start a new assessment to authorize them.
Direct DNS/SSH/raw TCP remain blocked outside those brokered exceptions.

The journal is mandatory and records purposes, exact-call references, results,
identity, approved scope and the operator's continuous-execution policy. Journal
OFF/CLEAR, alternate sentinels and Sentinel OFF are locked. Existing collection and
upload permissions cover the separate sentinel records; journals remain local.
`/resume` labels the mode and assessment reference, restores records and starts
CyberSeek. It never replays an interrupted command; inspect actual effects before
continuing. Scope or window changes require a new assessment. Esc/Ctrl+X stops work.

CyberSeek remains subject to [Adverserial's terms](https://adverserial.ai/terms),
which describe it as an assistant, not an emergency-response system. This mode
name is a harness workflow, not a provider endorsement or a replacement for an
incident responder's judgment. The following detailed per-action review instructions
apply to **Cautious & Professional Mode**; shared identity, verification and
recordkeeping controls also apply to **Emergency Response Mode**.

<a name="start-an-assessment"></a>

## ![Start an assessment](../assets/docs/headings/h2-start-an-assessment.svg)

Review the complete `SCOPE/SCOPE.MD` contents shown at the start of setup and again
on the confirmation screen. The file path is displayed; cancel and use
`/sentinel → /SCOPE` to edit it before starting. Specify permitted directories or
targets, allowed operations and restrictions explicitly.

Enter the company name, contact email, assessment reference (`SEC-YYYYMMDD`),
source IP addresses, duplicate environment name, and UTC start/end window.
Use `YYYY-MM-DDTHH:MMZ / YYYY-MM-DDTHH:MMZ` for the window. All six fields are
required. Source IPs are declarations; the harness cannot change your actual
network egress address.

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

## ![Required CyberSeek reviewer](../assets/docs/headings/h2-required-cyberseek-reviewer.svg)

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
The session and approval screen show this advice. **Recommendations never execute
anything. You remain the execution approver.** The UI shows **Sentinel Reviewing...**,
then an approval recommendation, **Denied**, or a request for your judgment.

Qwen, Granite and other sentinel models cannot replace CyberSeek in this mode;
Sentinel OFF is also locked. Leave the mode to change these settings. The main
coding model can still use Pi, Lambda or API inference. Switching coding models
preserves the active assessment, conversation, approved scope, identity, journal
and per-action approval. Use `/Modes → Normal` or `/new` to leave it explicitly.
Normal mode retains its existing sentinel choices and reactive observation.

CyberSeek recommendations retain human confirmation under
[Adverserial's published terms, section 6](https://adverserial.ai/terms).
Network requests/exceptions, identity verification and interactive executable
input remain operator-controlled. The reviewer cannot loosen the sandbox,
identity checks, UTC window or named-exception requirements.

A denial withholds the executable and sends the reason and suggested next steps
to both you and the coding model. The model may propose a different in-scope
action, which is reviewed again and still needs your approval. Three consecutive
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

## ![Review each action](../assets/docs/headings/h2-review-each-action.svg)

The model must provide a short purpose beside one complete tool invocation.
The review screen shows that explanation, the exact arguments and a digest.
**Approve once** permits only that invocation; **Reject / stop**, Esc or Ctrl+X
does not approve it. Missing explanations, parallel tool calls, unsupported tools
and sandbox escalation are blocked. A running execution must be polled before
another action can begin.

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

## ![Verify before assessment traffic](../assets/docs/headings/h2-verify-before-assessment-traffic.svg)

Direct agent networking is isolated; an inherited socket filter also blocks host
Unix sockets and other socket families outside IPv4/IPv6. This mode requires Linux
ARM64 or x86-64 with working user/network namespaces and seccomp. Local software
that needs pathname Unix sockets or io_uring will not work here; leave the mode when that
access is intended. Assessment HTTP(S) uses the controlled
`velocicyber-net` helper; ordinary requests to an unverified target are blocked.
Model-provider, GPU-management and dataset services retain their separate harness
connections and do not receive your assessment identity headers.

First prepare an authorized header-echo endpoint or accessible target log. Choose
**`/Modes → Verify target`**, enter its URL and pinned numeric IP, and review the
exact verification-only GET before approving it. This bootstrap exchange carries
the stored identity; it does not authorize ordinary assessment requests.

- **Header echo:** a successful JSON response must contain a `headers` object
  echoing both exact identity values. Missing/mismatched values leave the target blocked.
- **Target log:** after the verification exchange, choose **Target log** and select
  that recorded exchange. Supply actual target-log evidence as JSON with `url`,
  `received_at` (UTC ending in `Z`) and `headers`. The URL, timestamp and both identity
  values must match. Confirm only evidence obtained from the target; model-generated
  text is not evidence. The record labels this as operator-supplied verification.

Verification is recorded for the exact HTTP(S) origin and pinned IP, for this
assessment identity. Other origins/addresses require their own verification.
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

<a name="named-exceptions"></a>

## ![Named exceptions](../assets/docs/headings/h2-named-exceptions.svg)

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

## ![Records and recovery](../assets/docs/headings/h2-records-and-recovery.svg)

`/resume` identifies **Cautious & Professional Mode** sessions by the mode name and
assessment reference (`SEC-YYYYMMDD`), including assessments saved before the first
model turn. It restores the fixed identity, verified target records, named exception catalog and locked sandbox.
Every new action still requires fresh human approval after CyberSeek review. If initial setup itself is interrupted,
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
