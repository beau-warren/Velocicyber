<a name="cautious--professional"></a>

# ![Cautious & Professional](../assets/docs/headings/h1-cautious--professional.svg)

Choose **`/Modes` → `/Cautious & Professional`** for an assessment that needs
operator review before execution and a persistent activity record. Normal mode
keeps the existing workflow.

<a name="start-an-assessment"></a>

## ![Start an assessment](../assets/docs/headings/h2-start-an-assessment.svg)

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
workspace. Blue, pink and green borders show **CAUTIOUS & PROFESSIONAL** and the
assessment reference.

<a name="optional-sentinel-reviewer"></a>

## ![Optional sentinel reviewer](../assets/docs/headings/h2-optional-sentinel-reviewer.svg)

During setup, choose **YES** to use the sentinel already selected and running in
`/sentinel`, or **NO** (default) to review every action yourself. Provide a valid
`SCOPE/SCOPE.MD` first. The confirmation names the reviewer and scope checksum;
the assessment saves that exact scope and reviewer for recovery.

The UI shows **Sentinel Reviewing...**, then **Approved**, **Denied**, or a request
for your input. It reviews the full proposed executable and the main model's
summary together. A local sentinel can approve clearly permitted actions only
with a complete decision, explanation and exact scope quotes. Timeouts, malformed
answers, insufficient context and ambiguity require human review, never automatic
approval. A score-only response is insufficient for delegated approval.

**CyberSeek gives recommendations with final human confirmation.** Its API receives
scope, task context and proposed code; provider charges apply. This preserves human
review under [Adverserial's published terms, section 6](https://adverserial.ai/terms).
Network requests/exceptions, identity verification, and interactive executable input
remain operator-controlled with every reviewer. Sentinel review cannot loosen the
sandbox, identity checks, UTC window or named-exception requirements.

A denial withholds the executable and explains why to both you and the coding
model. The model may propose a different in-scope action; three consecutive denied
proposals pause for operator input. Human rejection stops the task. An approval
belongs only to that exact invocation. Current code/summary and verdict appear in
the session, and review records stay in the assessment audit trail.

Resume requires the same reviewer to be enabled and the approved scope unchanged.
After editing scope, start a new assessment to consent to it. Normal observation
is not run a second time for actions already using delegated review. With collection
enabled, reviewer predictions also use the existing separate sentinel dataset and
shared upload permissions; they are not verified training labels. Coding exchanges
containing withheld/revised proposals are conservatively excluded from complete
main-agent training examples. Model review remains fallible and cannot prove the
future effects of arbitrary scripts, unseen files, or changing external systems.

<a name="review-each-action"></a>

## ![Review each action](../assets/docs/headings/h2-review-each-action.svg)

The model must provide a short purpose beside one complete tool invocation.
The review screen shows that explanation, the exact arguments and a digest.
**Approve once** permits only that invocation; **Reject / stop**, Esc or Ctrl+X
does not approve it. Missing explanations, parallel tool calls, unsupported tools
and sandbox escalation are blocked. A running execution must be polled before
another action can begin.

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

`/resume` labels assessment sessions **CAUTIOUS & PROFESSIONAL · SEC-YYYYMMDD**,
including assessments saved before the first model turn. It restores the fixed
identity, verified target records, named exception catalog and locked sandbox.
Every new action still requires fresh approval. If initial setup itself is interrupted,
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

Journal summaries still use the selected coding model. Assessment metadata and
network evidence are not included in those summary requests. Tool outputs may
independently contain sensitive target/identity data and can enter normal model
context or collected training records when collection is enabled.

The UTC window is enforced before actions and requests. Start a new assessment
with an authorized window when it expires. Normal shutdown stops the task and
terminates the tracked Lambda instance; after a crash, check Lambda separately.
