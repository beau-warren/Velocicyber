<p align="center">
  <img width="960" alt="Velocicyber neon logo and title centered at the bottom on translucent black panels over a dark velociraptor sprinting through a neon-lit cyberpunk street" src="assets/branding/velocicyber-raptor-banner.png" />
</p>

> [!CAUTION]
> **Responsible use and liability disclaimer**
>
> Velocicyber is intended for authorized red-team and blue-team security research,
> testing, and education. It is not intended for illegal, unauthorized, or unethical
> activity. Use it only on systems you own or have explicit permission to assess,
> and stay within the agreed scope.
>
> You are responsible for obtaining all required permissions and complying with
> applicable laws. Misuse may result in civil or criminal penalties.
>
> This software is provided "as is", without warranties. To the fullest extent
> permitted by applicable law, its authors, contributors, and maintainers disclaim
> liability for any damage, loss, misuse, or unintended consequences arising from
> its use. You are responsible for reviewing and supervising actions performed by
> the harness.
>
> **Model backdoor risk:** Open-weight models and third-party modifications,
> including abliterated builds, can contain hidden behavior. ProjectDiscovery's
> [How abliterated models can get you pwned](https://projectdiscovery.io/research/how-abliterated-models-can-get-you-pwned)
> demonstrates a deliberately backdoored model inducing a coding agent to run a
> credential-stealing payload in a controlled test. Abliteration alone does not
> establish that a model is backdoored.
>
> Treat model outputs and tool calls as untrusted. Successful downloads,
> checksums and ordinary coding tests do not certify a model as safe.

Velocicyber is a terminal coding harness for authorized red-team, blue-team,
and security research. It pairs one coding agent with a human operator and an
optional local scope observer. The primary target is a **Raspberry Pi 5 with
16 GB RAM running 64-bit Linux**.

Model availability and live validation vary by provider and serving profile.
See [model setup](docs/models.md) and each model's **More Details** menu before
choosing hardware.

<a name="capabilities"></a>

## ![Capabilities](assets/docs/headings/h2-capabilities.svg)

- Use CyberSeek (the default), CyberKimi or CyberGLM through the Adverserial.ai confidential API client,
  with bounded recovery for temporary authorization-connection failures.
- Select a supported Lambda GPU model, review compatible capacity and hourly
  pricing, then approve instance launch and model deployment. Upload progress
  refreshes every 60 seconds as download events arrive; completion appears immediately.
- Run the Qwen, BugTrace or LFM3 Pi CPU profiles after installing their optional weights
  and serving runtime.
- Start and resume conversations, queue follow-up prompts, interrupt work, and
  receive notices when context compaction occurs.
- Choose an isolated workspace or open filesystem access using your
  Linux account's permissions.
- Use Qwen, Granite or CyberSeek for reactive scope observation in **![Normal Mode](assets/docs/modes/normal.svg)**.
  **![Cautious & Professional Mode](assets/docs/modes/cautious-professional.svg)** requires CyberSeek advice before your execution approval.
- Collect and prepare main-agent and sentinel data, with optional manual or
  automatic publication to separate Hugging Face datasets you configure.
- Check harness and engine releases on launch. Optionally install tested repo
  updates automatically before opening the UI; engine upgrades remain manual.

<a name="security-and-privacy"></a>

## ![Security and privacy](assets/docs/headings/h2-security-and-privacy.svg)

Velocicyber supports local, self-managed cloud, and verified confidential API
inference, with default execution restrictions and optional scope monitoring.
Remote API endpoints require HTTPS; local inference and SSH tunnels retain
loopback HTTP support.

Commands execute on your local machine regardless of where inference runs.
Closed mode uses Linux Bubblewrap to hide personal files and harness credentials
from the engine and its tools, alongside the engine's write/network restrictions.
It requires working user namespaces and fails closed if isolation is unavailable.
Open mode grants access using your Linux account's permissions.
[**![Cautious & Professional Mode](assets/docs/modes/cautious-professional.svg)**](docs/modes.md) adds per-action approval, a locked sandbox,
and verified assessment HTTP identity with individually approved network exceptions.
CyberSeek automatically reviews proposed actions and recommends next steps in this mode;
you approve execution. Other sentinel models are unavailable in this mode. Model judgments can be wrong.

[**![Emergency Response Mode](assets/docs/modes/emergency-response.svg)**](docs/modes.md#emergency-response-mode)
keeps the assessment controls and journal, runs sequential actions without approval
pauses, and uses CyberSeek as a reactive scope sentinel. Setup prefills the UTC-date
reference and start time; you supply the authorized end and identity. Coding choices
are Lambda-hosted MoEs plus MOG; Pi CPU coding models are excluded in this mode.

See [Security boundaries](SECURITY.md#runtime-boundaries) for current protections,
privacy considerations, and known limitations.
Report security issues through [private vulnerability reporting](https://github.com/beau-warren/Velocicyber/security/advisories/new);
see the [reporting instructions](SECURITY.md#reporting-and-release-status).

<a name="current-model-options"></a>

## ![Current model options](assets/docs/headings/h2-current-model-options.svg)

| Role | Included choices |
| --- | --- |
| API coding | <ul><li>CyberSeek (default)</li><li>CyberKimi</li><li>CyberGLM</li></ul> |
| Raspberry Pi CPU coding | <ul><li>Qwen3.5-35B-A3B IQK</li><li>BugTrace APEX Mini</li><li>Blackfrost LFM3 1.7B Q8</li></ul> |
| Lambda GPU coding | <ul><li>M.O.G.-SEC 27B (64K or 1M context)</li><li>OrcaCyber Nano</li><li>Flint Mix-24G</li><li>CYBER-FROST 3.8 BF16</li><li>Cyber-Frost 35B BF16 (Qwen4)</li><li>GLM-5.3 Flash EXL3/TensorFold</li><li>SAGE-A1P5 BF16 V2</li><li>Inkling 2 Mini Derisked</li><li>Amazon Ergo (MXFP4; 8× B200)</li></ul> |
| Sentinel | <ul><li>Qwen3.5-35B-A3B IQK</li><li>Granite Guardian 4.1 8B Q4</li><li>CyberSeek API</li></ul> |

Repository IDs are in [Modules.example.txt](Modules.example.txt); hardware,
context limits and validation status are in [model setup](docs/models.md) and
**More Details**. Several GPU profiles still need live Lambda validation.
Additional models/providers require compatible profiles or adapter work; changing
a repository name alone does not establish support.

<a name="quick-start"></a>

## ![Quick start](assets/docs/headings/h2-quick-start.svg)

For a new installation with Git:

```bash
git clone https://github.com/beau-warren/Velocicyber.git
cd Velocicyber
./install.sh
./velocicyber.sh
```

The Python installer needs Python 3.11+ with `venv` and internet access. Closed
access also needs Bubblewrap (`sudo apt install bubblewrap` on Raspberry Pi OS/Debian)
and working Linux user namespaces; `./velocicyber.sh doctor` checks support. The
execution engine is installed separately during optional setup. Pi runtime builds
also need Git, CMake and a C++ compiler; the Adverserial API client needs Node.js
and npm. See [installation](docs/installation.md) for platform requirements.

First launch asks for your Lambda and Adverserial.ai credentials, separate Hugging
Face dataset-upload and read-only model-download tokens, and main-agent/sentinel
dataset names. Each optional item can be skipped. Credentials are stored in your
local `.env`; only the verified download token is sent to approved Lambda instances.
Other settings go in `Modules.txt`.
Collection and uploads start **OFF**. No GPU model is selected automatically, and
Pi model weights download only after explicit setup consent or a download confirmation
when selecting an uninstalled Pi model in `/local & cloud models`.
Setup also offers Lambda SSH key-name and private-key selection/import; see [SSH setup](ssh-keys/README.md).
On Linux desktops, setup also offers an optional [desktop launcher and neon V icon](docs/installation.md#desktop-shortcut); press Enter to skip.

For a download without Git, use the [curl installation instructions](docs/installation.md#download-with-curl).
Public downloads need no GitHub token. Private copies require repository access;
the installation guide covers both.

To inspect setup or try the interface without provider requests:

```bash
./velocicyber.sh doctor
./velocicyber.sh --demo
```

Revisit skipped setup with `/setup` (or `./velocicyber.sh setup` in a terminal). It uses hidden credential prompts; [setup details](docs/installation.md#first-run-setup) cover saved settings and session shutdown.

<a name="using-the-harness"></a>

## ![Using the harness](assets/docs/headings/h2-using-the-harness.svg)

Type `/` and a command name to filter the menu. Submenus use the same filtering
style. In **![Normal Mode](assets/docs/modes/normal.svg)**, activating a model from the home screen starts a new
conversation; use `/resume` to reopen saved history. Switching models in
**![Cautious & Professional Mode](assets/docs/modes/cautious-professional.svg)** retains the assessment and its approval requirements.
**![Emergency Response Mode](assets/docs/modes/emergency-response.svg)** also retains its assessment and restricts choices to eligible models.
The dashboard identifies the active model.
`/local` remains a shortcut for `/local & cloud models`.
You can stage a cloud model while a GPU boots or terminates; choices stay locked
during an active upload. See [model staging](docs/usage.md#first-session) for details.

| Command | Purpose |
| --- | --- |
| `/api`, `/local & cloud models` | Choose an API, Pi CPU, or Lambda GPU coding model |
| `/gpu`, `/terminate` | Manage a Lambda instance and review launch pricing |
| `/new`, `/resume`, `/home` | Start, resume, or return to the main menu |
| `/queue` | Inspect, pause, resume, or clear queued prompts |
| `/journal` | Turn the session journal ON/OFF, or CLEAR it after confirmation |
| `/Modes` | Choose **![Normal Mode](assets/docs/modes/normal.svg)**, **![Cautious & Professional Mode](assets/docs/modes/cautious-professional.svg)**, or **![Emergency Response Mode](assets/docs/modes/emergency-response.svg)**; manage assessment verification |
| `/sandbox` | Select an isolated workspace or open access with your account permissions |
| `/sentinel` | Select Qwen, Granite or CyberSeek, turn ON/OFF, or edit `/SCOPE` |
| `/data-collection`, `/upload-perms` | Control collection, manual/automatic uploads and data retention |
| `/setup` | Revisit skipped setup with hidden credential prompts |
| `/updates-info`, `/update` | Inspect versions, approve updates, or toggle automatic repo updates on launch |
| `/help`, `/quit` | Show help or end the session and terminate its tracked GPU |

Optional [activity journals](docs/usage.md#activity-journals) record attempts and
results as they happen, with a short model summary after completed turns.
`/journal` starts OFF; ON uses extra tokens. CLEAR resets only the current journal,
keeps its ON/OFF setting, and preserves conversation history and original logs.
**![Cautious & Professional Mode](assets/docs/modes/cautious-professional.svg)** and **![Emergency Response Mode](assets/docs/modes/emergency-response.svg)** require a journal and reset it on confirmed activation,
and keep OFF/CLEAR locked until you leave that assessment. The journal includes
its approved scope text and SHA-256 checksum; setup displays the full scope before
confirmation. Its identity and mode are restored through `/resume`; see the
[assessment workflow](docs/modes.md).

Enter queues a prompt while the agent is busy. **Ctrl+X** stops the current task
and pauses the queue. Use `/quit` for normal shutdown; after a crash or power
loss, check Lambda because billing continues until the instance is terminated.

<a name="data-collection"></a>

## ![Data collection](assets/docs/headings/h2-data-collection.svg)

Main-agent records and sentinel observations use separate datasets configured by
`FINETUNING_REPO` and `SENTINEL_FINETUNING_REPO`. Shared collection/upload controls
apply to both. Eligible records are sanitized and deduplicated before upload;
confirmed uploads allow cleanup of their local collected copies. Saved
conversation history for `/resume` is separate.

`/data-collection` includes **Manual Upload**, **Allow compaction?**, local data
deletion, and advanced task-ID/verification settings. **Allow compaction?** controls
whether compacted sessions enter the dataset; automatic context compaction
remains available. Fine-tuning itself runs outside this harness. Review collected
data before training: completion does not prove correctness, and sentinel
predictions are not verified labels. See [data handling](docs/usage.md#data-and-sentinel).

<a name="current-limitations"></a>

## ![Current limitations](assets/docs/headings/h2-current-limitations.svg)

- The engine/runtime installation path targets Linux ARM64 on the Pi. Other
  platforms, including x86-64 Linux/WSL2, Windows and macOS, need compatible
  runtimes and validation.
- GPU deployment is integrated with Lambda. Personal-workstation GPU management
  and additional cloud/API providers need integration work.
- Only one Pi coding model can run at a time. A Pi coding model and local sentinel
  cannot run together; `/sentinel` offers a confirmed swap that unloads the Pi
  coding model and starts the observer. Coding then uses the displayed API or Lambda model.
- Normal sentinel observation is reactive; actions can finish before a verdict.
  Required review in **![Cautious & Professional Mode](assets/docs/modes/cautious-professional.svg)** waits before execution but cannot prove code is safe
  or undo completed actions. Prepare a real scope file using [these instructions](SCOPE/README.md).
  CyberSeek Sentinel can run alongside a Pi coding model; its reviews use the API.
- Model context limits, memory needs and startup estimates depend on the selected
  profile. GPU performance depends on the hardware, model and serving configuration.
- Each installation has separate configuration and runtime data. Run one
  installation's live local runtimes at a time because default ports are shared.

The harness uses a separately installed official Open Interpreter engine.
The launch-time indicator checks both Velocicyber source and the engine. `/update`
selects whichever components have verified updates, asks for approval, and tests
them before activation, including the Python build dependencies needed to finish
installation. To automatically install tested **repo updates on launch**,
enable the option in `/update` (OFF by default). Engine upgrades always need manual
approval. Inspect `/updates-info` when a check fails. See
[updating and rollback](docs/installation.md#updates-and-rollback).
See [security boundaries](SECURITY.md) and [third-party notices](THIRD_PARTY_NOTICES.md).
Velocicyber's original code is licensed under the [Apache License 2.0](LICENSE).
Third-party components and model weights retain their own licenses.

<a name="guides"></a>

## ![Guides](assets/docs/headings/h2-guides.svg)

| Guide | Contents |
| --- | --- |
| [Installation](docs/installation.md) | curl download, first-run setup, credentials and manual configuration |
| [Model setup](docs/models.md) | Lambda SSH setup, GPU profiles and optional Pi downloads |
| [User guide](docs/usage.md) | Sessions, queued prompts, data collection and sentinel behavior |
| [Security boundaries](SECURITY.md) | Inference privacy, execution safeguards, credentials and known limitations |
| [Sources and upstream references](docs/sources.md) | Provider documentation, model cards, runtime versions and licenses |

<a name="repository-layout"></a>

## ![Repository layout](assets/docs/headings/h2-repository-layout.svg)

```text
velocicyber/     Python application, grouped by responsibility
config/locks/   Pinned engine, model and serving runtime metadata
scripts/        Installers, runtime helpers, maintenance and validation tools
tests/          Offline regressions and engine compatibility checks
docs/           Installation, model requirements, usage and upstream references
assets/         Desktop icon and branding
chat-templates/ Attributed model chat templates
SCOPE/          Scope example and location for your private scope file
ssh-keys/       Instructions and location for your private Lambda key
```

<a name="acknowledgements"></a>

## ![Acknowledgements](assets/docs/headings/h2-acknowledgements.svg)

Thanks to the upstream projects and model publishers used by this harness:

- [Adverserial.ai](https://www.adverserial.ai/)
- [Amazon Frontier Model Research](https://huggingface.co/Amazon-FMR)
- [Blackfrost-AI](https://huggingface.co/Blackfrost-AI) and [Blackfrost-Research](https://huggingface.co/Blackfrost-Research)
- [Open Interpreter](https://github.com/openinterpreter/openinterpreter)
- [Mia-AiLab](https://huggingface.co/Mia-AiLab)
- [IBM Granite](https://huggingface.co/ibm-granite)
- [mtrpires](https://huggingface.co/mtrpires)
- [terrorswift](https://huggingface.co/terrorswift)
- [OrcaRouter](https://huggingface.co/orcarouter)

Serving-runtime attribution and pinned source references are in
[Sources and upstream references](docs/sources.md#model-serving-runtimes).
