<a name="sentinel-scope"></a>

# ![Sentinel scope](../assets/docs/headings/h1-sentinel-scope.svg)

Use `/sentinel` → `/SCOPE — Edit scope restrictions` to create or edit
`SCOPE/SCOPE.MD` inside the harness. **Save / Ctrl+S** saves; **Cancel / Esc**
discards edits. Editing is available between tasks and model operations; saved
rules apply to the next normal task. **![Cautious & Professional Mode](../assets/docs/modes/cautious-professional.svg)** and **![Emergency Response Mode](../assets/docs/modes/emergency-response.svg)** require a new
assessment after scope changes, so consent matches the exact policy. Mode setup
shows the full scope at the start and again before confirmation. Saving does not
turn Sentinel ON.

Alternatively, from the repository root:

```bash
cp SCOPE/SCOPE.example.md SCOPE/SCOPE.MD
```

Replace the example with your actual written authorization, permitted targets,
allowed actions and restrictions before enabling `/sentinel`. Use a regular
UTF-8 text file with **1–6,000 bytes**. The current observer reads this single
`SCOPE/SCOPE.MD` file; finish or stop the current task before editing it.
Personal scope files are ignored by Git. Each assessment saves its approved scope
as `assessment-scope.md` in its private session folder and includes the full text
and SHA-256 checksum in `JOURNAL.MD`. Later edits do not rewrite that record.

The menu offers Qwen3.5-35B-A3B IQK and Granite Guardian 4.1 8B Q4 as local
sentinels, plus CyberSeek through the existing confidential API client. Pair a local sentinel with an API or Lambda coding model; the harness prevents
concurrent Pi coding and sentinel models. If a Pi coding model is loaded, turning
Sentinel ON or selecting its model offers a swap: confirm to unload Pi coding and
start the observer. The confirmation names the coding provider used afterward;
queued prompts pause and saved conversations are kept.

CyberSeek can run alongside Pi coding; enabling it asks consent to send scope,
task context and code through the API.

**![Normal Mode](../assets/docs/modes/normal.svg)** observation reviews executable actions asynchronously.
[**![Cautious & Professional Mode](../assets/docs/modes/cautious-professional.svg)**](../docs/modes.md) automatically uses CyberSeek to review
summary/code and recommend next steps before your execution approval. Other sentinel
models are unavailable in this mode; failed reviews block execution. It cannot guarantee prevention
or undo actions that have already executed. See [the user guide](../docs/usage.md#data-and-sentinel)
for collection/upload controls and the limits of sentinel observations as training data.

[**![Emergency Response Mode](../assets/docs/modes/emergency-response.svg)**](../docs/modes.md#emergency-response-mode) also locks
CyberSeek, but uses reactive observation while sequential actions continue without
per-action approval. It keeps the approved scope snapshot and mandatory journal;
an action may finish before Sentinel can stop it. Initial setup authorizes the
listed network exceptions for that scope/window; new exceptions require a new
assessment. Target identity verification and the locked sandbox still apply.
