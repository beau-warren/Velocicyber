<a name="model-setup"></a>

# ![Model setup](../assets/docs/headings/h1-model-setup.svg)

The tables below describe the profiles registered in this release. A menu entry
is not a claim that every model or hardware combination has passed live testing.
Choose `/local & cloud models` → **More Details** for the matching in-app requirements.

<a name="api-coding-models"></a>

## ![API coding models](../assets/docs/headings/h2-api-coding-models.svg)

| Model | Provider model ID | Selection |
| --- | --- | --- |
| CyberSeek (default) | `adverserial/cyberseek` | `/api` → **CyberSeek** |
| CyberKimi | `lordx64/cyberkimi` | `/api` → **CyberKimi** |
| CyberGLM | `lordx64/cyberglm` | `/api` → **CyberGLM** |

CyberSeek is the startup default. An explicit `API_MODEL` in your own `Modules.txt`
still takes precedence. CyberKimi/CyberGLM remain manual choices; their availability
is controlled by the provider.

All use the Adverserial.ai confidential API client. Supply your own
`ADVERSARIAL_API` key during [setup](installation.md#first-run-setup) or in `.env`;
the client requires Node.js/npm and its separately installed SDK. API coding
requires no Lambda instance or local model weights. Provider availability,
account access and usage charges still apply. CyberSeek is also available in `/sentinel`, independently of the coding model.

[CyberSeek](https://adverserial.ai/cyberseek) uses the provider's currently served
**1,048,576-token context** and a **16,384-token maximum per response** in this
harness. Override the latter with `CYBERSEEK_MAX_OUTPUT_TOKENS` (1–65,536) in
`Modules.txt`; actual provider/account limits still apply. This context setting
comes from the provider's `/v1/models` catalog, not a long-context validation run.
A streamed file-creation/read-back task passed through the real engine and
verified confidential client on 2026-11-19; long-context runs remain unvalidated.
Existing installations must refresh the confidential client through `/setup`
before using CyberSeek. A model requires a matching active production policy;
an unavailable model is never silently routed to another one.

<a name="lambda-gpu-setup"></a>

## ![Lambda GPU setup](../assets/docs/headings/h2-lambda-gpu-setup.svg)

Use `/setup` to enter your registered Lambda SSH key name and select/import its
private key with `0600` permissions. Register the matching public key with Lambda
first. See [SSH setup](../ssh-keys/README.md) for details and manual configuration.
Leave `LAMBDA_REGION` blank in `Modules.txt` to select according to availability,
or set your preferred region.

Review requirements and startup estimates under `/local & cloud models` → **More Details**,
then choose compatible capacity through `/gpu`. Launch confirmation
shows current Lambda pricing and availability and requires consent. Selecting a
model alone does not launch an instance or download its weights to the Pi.

<a name="gpu-capacity-and-startup-overview"></a>

### ![GPU capacity and startup overview](../assets/docs/headings/h3-gpu-capacity-and-startup-overview.svg)

Capacity choices use the menu's GB labels; profile floors, host RAM and disk
requirements below are in GiB. Floors are configured planning allowances, not
measured universal minimums. GPU architecture and count must also match the
profile: total VRAM alone does not establish compatibility. Profiles use **32K context**,
except Flint, Inkling, Ergo and Cyber-Frost 35B at **64K** and MOG at **64K or 1M**, with text/coding tools
and one request at a time.

| Model | Lambda capacity choice | Profile VRAM floor | Host RAM minimum | Disk minimum | Serving backend |
| --- | --- | --- | --- | --- | --- |
| [M.O.G.-SEC 27B — 64K](#mog-sec-27b-bf16) | Single 80 GB H100; 180 GB B200 also supported | 72 GiB | 128 GiB | 256 GiB | vLLM |
| [M.O.G.-SEC 27B — 1M](#mog-sec-27b-bf16) | Single 180 GB B200; 2× B200 for more headroom | 160 GiB | 256 GiB | 256 GiB | vLLM |
| [OrcaCyber Nano](#orcacyber-nano-mix-157g) | Single 24 GB A10; 48 GB A6000 recommended for headroom | 24 GiB | 32 GiB | 64 GiB | llama.cpp |
| [Flint Mix-24G](#flint-mix-24g) | Single 40 GB A100 minimum menu choice; 48 GB A6000 recommended | 32 GiB | 64 GiB | 96 GiB | llama.cpp |
| [Cyber-Frost 35B BF16](#cyber-frost-35b-bf16) | Single 180 GB B200 recommended; compatible B200/B300 clusters also supported | 144 GiB; Blackwell required | 192 GiB | 256 GiB | Dedicated vLLM Qwen4 build |
| [CYBER-FROST 3.8 BF16](#cyber-frost-38-bf16) | Cluster 720 GB, 4× B200 recommended for first test | 480 GiB | 512 GiB | 512 GiB | vLLM |
| [GLM-5.3 Flash TensorFold](#glm-53-flash-exl3tensorfold) | Cluster 360 GB, 2× B200; experimental | 256 GiB | 256 GiB | 512 GiB | TensorFold |
| [Inkling 2 Mini Derisked](#inkling-2-mini-derisked) | Single 80 GB H100 recommended; 180 GB B200 also supported | 32 GiB; Hopper/Blackwell required | 64 GiB | 128 GiB | Dedicated vLLM Inkling build |
| [SAGE A1P5 BF16 V2](#sage-a1p5-bf16-v2) | Single 180 GB B200 recommended | 96 GiB | 128 GiB | 256 GiB | vLLM |
| [Amazon Ergo MXFP4](#amazon-ergo-mxfp4) | Cluster 1440 GB, 8× B200 on one host | 1024 GiB; eight B200s required | 1024 GiB | 1536 GiB | Dedicated vLLM Ergo build |

Fresh startup includes GPU boot, model download/checksums, serving-image setup,
loading and readiness checks. Cached startup assumes weights and the serving
image remain on an **already-running compatible GPU**; it does not imply that
terminating an instance preserves its cache. Capacity waits, slow networks,
image downloads or compilation can exceed these ranges.

| Model | Fresh startup | Cached startup | Estimate basis |
| --- | --- | --- | --- |
| M.O.G.-SEC 27B — 64K | 10–20 min | 2–4 min | Projected from an earlier 32K H100 run |
| M.O.G.-SEC 27B — 1M | 15–35 min | 4–10 min | Projected; full-context Lambda validation pending |
| OrcaCyber Nano | 25–50 min | 2–5 min | Projected; unmeasured on Lambda |
| Flint Mix-24G | 35–70 min | 3–6 min | Projected; unmeasured on Lambda |
| Cyber-Frost 35B BF16 | 20–45 min | 4–10 min | Projected; assumes 100–300 MB/s transfer; unmeasured on Lambda |
| CYBER-FROST 3.8 BF16 | 6–14 hours | 10–30 min | Projected; unmeasured on Lambda |
| GLM-5.3 Flash TensorFold | 25–60 min | 5–15 min | Projected; unmeasured on Lambda |
| Inkling 2 Mini Derisked | 10–25 min | 3–8 min | Projected from earlier M.O.G. transfer; unmeasured on Lambda |
| SAGE A1P5 BF16 V2 | 15–30 min | 3–8 min | Projected; unmeasured on Lambda |
| Amazon Ergo MXFP4 | 1–3 hours | 10–30 min | Projected; assumes 100–300 MB/s transfer; unmeasured on Lambda |

These are the harness's current estimates, not timing guarantees. The differences
include download formats and serving backends, not just weight size.

The inference container is published on the GPU host's loopback address and accessed through an SSH tunnel. SSH accepts a new host key on first connection and rejects changed keys using a per-installation known-hosts file. Validate first-use fingerprints independently for stronger assurance. Restrict public SSH access in your cloud account where practical.

<a name="mog-sec-27b-bf16"></a>

### ![M.O.G.-SEC 27B BF16](../assets/docs/headings/h3-mog-sec-27b-bf16.svg)

[Blackfrost-Research/M.O.G.-SEC-27B-1M-CTX-BF16](https://huggingface.co/Blackfrost-Research/M.O.G.-SEC-27B-1M-CTX-BF16)
uses about **55.6 GB of BF16 weights**. In `/local & cloud models`, choose MOG, then choose a
context window before **Confirm selected model choice** or **More Details**:

- **64K (65,536 tokens):** lighter profile; start with **Single 80 GB H100**.
  Uses BF16 KV cache and float32 recurrent state, with a 72 GiB VRAM planning floor.
- **1 million (1,000,000 tokens):** first-test recommendation is
  **Single 180 GB B200**; **2× B200 (360 GB)** provides more headroom. Uses FP8
  KV cache, float32 recurrent state, chunked prefill and prefix caching. The
  planning floor is 160 GiB VRAM; a single 80 GB instance is rejected.

Both profiles permit compatible H100/H200/B200/B300 hardware with 1, 2, 4 or 8
GPUs, subject to their capacity, host RAM and disk requirements. They reuse the
same checkpoint and cached weight files; changing context restarts inference.
The server must report the selected context before the harness marks it ready.
A running older 32K server needs reloading through `/local & cloud models`.

The window covers input, reasoning, tool results and output. Automatic compaction
starts at 75%: **49,152 tokens for 64K**, **750,000 for 1M**. The 1M profile allows
at least **60 minutes of response inactivity** for long prompt processing; Ctrl+X
still interrupts. A full-context prompt can take many minutes before output,
beyond the startup estimates above. Vision and speculative drafting stay disabled.

The earlier **32K** coding/tool check on one H100 SXM5 transferred the weights in
about **2 min 13 sec**, followed by **2 min 18 sec** of server initialization.
The new 64K limit and the 1M profile have **not been live-validated on Lambda**;
full-context memory, speed, accuracy and tool reliability still require testing.
The publisher's SGLang deployment is separate from this harness's pinned vLLM
profile. A small successful readiness probe does not establish 1M quality.

Optional `MOG_CONTEXT_PROFILE=64k` or `1m` in `Modules.txt` sets the profile for
programmatic selection; the `/local & cloud models` choice takes effect for the current harness
run. No model uploads automatically at startup. This explicit profile takes
precedence over a legacy MOG entry in `LOCAL_MODEL_CONTEXT_WINDOWS`.

<a name="orcacyber-nano-mix-157g"></a>

### ![OrcaCyber Nano Mix-15.7G](../assets/docs/headings/h3-orcacyber-nano-mix-157g.svg)

[orcarouter/OrcaCyber-Nano-1.0](https://huggingface.co/orcarouter/OrcaCyber-Nano-1.0)
uses only **`OrcaCyber-Nano-1.0-AI-Defense-Mix-15.7G.gguf`** from that repository:
about **15.70 GB / 14.62 GiB**. The current profile runs on a single
A10/A6000/A100/H100/H200/B200/B300 with sufficient memory. A10 24 GB is the
configured minimum; A6000 48 GB provides more headroom.

Transfer alone is projected at **15–35 minutes** from prior GGUF transfer rates;
it has not been measured for this model on Lambda. The Pi coordinates inference,
while the weights and llama.cpp server run on Lambda. Vision, speculative
decoding and the advertised 262K context are not enabled. **Live Lambda
inference and tool use remain unvalidated.**

<a name="flint-mix-24g"></a>

### ![Flint Mix-24G](../assets/docs/headings/h3-flint-mix-24g.svg)

[orcarouter/Flint-abliterated-GGUF](https://huggingface.co/orcarouter/Flint-abliterated-GGUF)
uses **`Flint-abliterated-Mix-24G.gguf`**: **23.99 GB / 22.35 GiB**. The publisher
recommends this higher-fidelity variant over Mix-12G and specifies a 32 GB GPU.
The harness's smallest compatible menu choice is **Single 40 GB A100**;
**Single 48 GB A6000** is recommended for headroom. A 24 GB GPU is too small
for this profile. Allow at least **64 GiB host RAM and 96 GiB free disk**.
Only the selected GGUF downloads to Lambda; no calibration data, second variant
or BF16 checkpoint is downloaded to either machine.

**Model access is required.** Request access on the Hugging Face model page
using the account associated with your configured token. Access/header checks
run before a paid GPU launch. Each user needs access through their own account;
access granted to another user does not carry over to a fresh installation.

The profile uses a pinned llama.cpp **b12124** CUDA image, the embedded tool
template, **64K context** and always-on reasoning. The advertised 262K context
is not enabled. Flint runs on Lambda; it is not a Pi CPU model choice.

Transfer alone is projected at **25–50 minutes** using earlier GGUF rates of
8–19 MB/s; fresh startup at **35–70 minutes**, or **3–6 minutes** with cached
weights/image on a running GPU. Faster transfers are possible; slow boots or
networks can exceed the range. **These estimates and live Lambda inference/tool
use remain unvalidated.**

<a name="cyber-frost-35b-bf16"></a>

### ![Cyber-Frost 35B BF16](../assets/docs/headings/h3-cyber-frost-35b-bf16.svg)

[Blackfrost-AI/Cyber-Frost-35B](https://huggingface.co/Blackfrost-AI/Cyber-Frost-35B)
is a Qwen4-based model, separate from the larger CYBER-FROST 3.8 entry.
Select it in `/local & cloud models`, then confirm or open **More Details**.

- **Recommended: Single 180 GB B200.** This profile allows B200/B300 hosts with
  1, 2, 4 or 8 GPUs, at least **144 GiB total VRAM**, **192 GiB host RAM** and
  **256 GiB disk**. These are conservative planning allowances, not measured
  minimums. 80 GB GPUs and non-Blackwell instances are not enabled.
- **113.65 GB / 105.84 GiB BF16 download, 33 shards.** The 35B/3B-active MoE
  also includes substantial embedding and MTP weights. The publisher reports
  about 67 GiB of GPU-resident weights and 40.96 GB of embeddings automatically
  offloaded to host RAM. The Pi coordinates deployment; weights download to Lambda.
- **64K context**, one text/coding request, native Qwen4 tool/reasoning parsers,
  NVFP4 KV cache and FP8 indexer cache. Model weights remain BF16. Coding uses
  default `high` reasoning; readiness and short journal summaries disable reasoning.
  Vision, speculative MTP, the advertised 1M window and separate quantized weight
  repositories are not enabled. All indexed weights are retained.
- The dedicated vLLM image is pinned by Linux AMD64 digest and uses CUDA **13.2.1**.
  The model revision and custom tokenizer/processor Python are pinned and
  checksum-verified. That code loads in the GPU container, with no download token
  in the serving process. A compatible driver is required; runtime checks run
  before weight download and do not update drivers automatically.
- **Projected transfer: 6–19 minutes** at 100–300 MB/s; **20–45 minutes fresh
  startup**, **4–10 minutes cached** on a running instance. Boot, checksums,
  the ~9.7 GB compressed image and compilation can add time. Launch confirmation
  shows current Lambda price/capacity and requires approval.

**Live Lambda inference/tool use remains unvalidated.** The publisher tested a
four-B300 configuration; those results are not speed measurements for this
single-B200 profile. Readiness requires text, a parsed tool call and a simulated
result round trip without executing a tool. Model license: Apache-2.0.

Sources: [publisher deployment guide](https://huggingface.co/Blackfrost-AI/Cyber-Frost-35B/blob/main/deployment-kit/SERVE.md)
and [official Qwen4 serving recipe](https://recipes.vllm.ai/Qwen/Qwen4-35B-A3B?hardware=b200&variant=bf16&features=tool_calling%2Creasoning%2Ctext_only).

<a name="cyber-frost-38-bf16"></a>

### ![CYBER-FROST 3.8 BF16](../assets/docs/headings/h3-cyber-frost-38-bf16.svg)

[Blackfrost-AI/CYBER-FROST-3.8-BF16](https://huggingface.co/Blackfrost-AI/CYBER-FROST-3.8-BF16)
has about **360 GB of BF16 weights**. The profile requires **4 or 8 GPUs** from
the H100/H200/B200/B300 families, meeting the resource floors above. The
recommended first test is **4× B200 / 720 GB**; listed alternatives are
**8× H100 / 640 GB** and **8× B200 / 1440 GB**.

The **6–14 hour** fresh-start allowance is a conservative projection in the
current menu, not a measured download time. **Live Lambda inference and tool use
remain unvalidated.** This is a text/coding profile with a 32K context window.

<a name="glm-53-flash-exl3tensorfold"></a>

### ![GLM-5.3 Flash EXL3/TensorFold](../assets/docs/headings/h3-glm-53-flash-exl3tensorfold.svg)

[Mia-AiLab/GLM-5.3-Flash-EXL3-4bpw-TensorFold](https://huggingface.co/Mia-AiLab/GLM-5.3-Flash-EXL3-4bpw-TensorFold)
uses about **175.6 GB / 163.6 GiB of EXL3/BF16 weights**. The experimental profile
requires **exactly 2× B200 / 360 GB**; a single 180 GB GPU is unsupported.

This model uses TensorFold with two CUDA ranks, not vLLM. Initial startup includes
the NVIDIA image, TensorFold installation and CUDA compilation. Transfer alone
is projected at **7–20 minutes** on a fast GPU-host connection; slow links and
build delays can take hours. The profile uses BF16 dense weights/KV and disables
speculative drafts; no extra drafter is downloaded. The advertised 1M context
is not enabled. **Live Lambda validation remains pending.**

<a name="sage-a1p5-bf16-v2"></a>

### ![SAGE A1P5 BF16 V2](../assets/docs/headings/h3-sage-a1p5-bf16-v2.svg)

[Blackfrost-AI/SAGE-A1P5-DERISKED-BF16-V2](https://huggingface.co/Blackfrost-AI/SAGE-A1P5-DERISKED-BF16-V2)
is available through `/local & cloud models` → **More Details** / **Confirm selected model choice**.

- **Recommended Lambda choice: Single 180 GB (B200).** The conservative profile
  floor is 96 GiB total GPU VRAM, with 128 GiB host RAM and 256 GiB disk. The 80 GB
  option is disabled for this profile; this is a planning allowance, not a
  measured minimum or a claim that every 80 GB configuration is impossible.
- About **71.9 GB / 67.0 GiB** of BF16 weights, including all 17 indexed weight
  files. This is a Qwen3.5 MoE architecture with roughly 36B total parameters.
- Initial serving: **32K context**, one request at a time, text and coding tools;
  vLLM uses the `qwen3_coder` tool parser and `qwen3` reasoning parser. Vision,
  speculative decoding, verification mode and the advertised 262K context are
  not enabled. The indexed MTP file stays in the download/checksum manifest.
- Projected startup: **15–30 minutes fresh**, **3–8 minutes cached**; transfer
  alone on a running GPU is projected at **3–10 minutes** on a fast connection.
  These estimates extrapolate earlier M.O.G. measurements and are unmeasured
  for SAGE. Capacity waits, image downloads and slow links can add time.
- The pinned vLLM source supports this architecture, but **live Lambda inference
  and tool use remain unvalidated**. A text and parsed-tool readiness probe must
  pass before the harness enables inference. Launch confirmation shows current
  pricing and requires consent.

<a name="inkling-2-mini-derisked"></a>

### ![Inkling 2 Mini Derisked](../assets/docs/headings/h3-inkling-2-mini-derisked.svg)

[Blackfrost-AI/Inkling-2-Mini-Derisked](https://huggingface.co/Blackfrost-AI/Inkling-2-Mini-Derisked)
is a Lambda option under `/local & cloud models`.

- **Recommended minimum menu choice: Single 80 GB H100.** Single 180 GB B200 also
  fits the profile; no cluster is needed. The planning floor is **32 GiB VRAM**,
  **64 GiB host RAM**, and **128 GiB disk**. A10, A6000 and A100 are not enabled:
  the native mixed NVFP4/MXFP8 runtime needs a supported GPU architecture, not
  just sufficient memory. These are projected requirements, not measured minima.
- **20.16 GB / 18.78 GiB of weights**, including the unchanged MTP draft module.
  The remote download also includes quantization metadata and the nested tokenizer.
  Allow space for the **~10 GB compressed serving image**, extraction and caches.
  This is not a Raspberry Pi CPU model; weights stay on the Lambda instance.
- **64K context**, one text/coding request at a time, native `inkling` tool and
  reasoning parsers, and DSpark with seven draft tokens. The dedicated CUDA 13
  image is pinned by digest; use a compatible NVIDIA driver (R580+ recommended).
  Runtime checks precede weight downloads; the harness does not update host drivers.
  Vision and longer context are not enabled in this initial profile.
- **Projected transfer: 2–6 minutes** on a fast GPU-host connection;
  **10–25 minutes fresh startup**, **3–8 minutes cached**. Image downloads, CUDA
  graph capture, slow networks and capacity waits can add time.
- **Live Lambda inference/tool use is unvalidated.** Readiness requires text,
  a parsed tool call and a simulated tool-result follow-up; no tool is executed
  by these probes. Launch still requires approval and shows current pricing.

Sources: [publisher deployment kit](https://huggingface.co/Blackfrost-AI/Inkling-2-Mini-Derisked/tree/main/deployment-kit),
[upstream hardware guidance](https://huggingface.co/thinkingmachines/Inkling-2-Mini#required-hardware),
and [vLLM runtime support](https://vllm.ai/blog/2026-11-20-inkling2-mini).
Review the publisher's model terms before use.

<a name="amazon-ergo-mxfp4"></a>

### ![Amazon Ergo MXFP4](../assets/docs/headings/h3-amazon-ergo-mxfp4.svg)

[Amazon-FMR/Ergo](https://huggingface.co/Amazon-FMR/Ergo) is an open-weights
**1.1T-parameter MoE with 55B active parameters**, available under
`/local & cloud models` → **Confirm selected model choice** or **More Details**.

- **Recommended and smallest enabled Lambda option: Cluster 1440 GB (8× B200)**
  on one NVLink-connected host. The profile requires **1024 GiB total VRAM** as a
  planning floor, **1024 GiB host RAM** and **1536 GiB disk**. Single GPUs, 4× B200,
  and H100/A100 clusters are not enabled. These are conservative deployment
  requirements, not measured universal minimums; 55B active does not mean only
  55B parameters need to be stored.
- **626.06 GB / 583.07 GiB of weights across 65 shards** in the reviewed checkpoint.
  The native MXFP4 quantization applies to routed experts; other tensors retain
  their published precision. Weights download directly to Lambda. The Pi only
  coordinates the job. Allow additional space for the **~10 GB compressed image**,
  extraction and runtime caches.
- **64K context**, one text/coding request at a time, TP8/expert parallelism and
  native Ergo tool/reasoning parsers. The dedicated Linux AMD64 vLLM image is
  pinned by digest and uses CUDA **13.2.1** with the Rust frontend. A compatible
  NVIDIA driver is required; the harness checks the runtime before downloading
  weights and does not update drivers automatically. Fixed reasoning stays on;
  the server response cap is **16K tokens**. Readiness and optional journal summaries
  allow 2,048 output tokens for reasoning plus their short answer. The advertised 1M context and the
  separate DSpark draft are not enabled in this profile.
- **Projected transfer: 35–105 minutes** at an assumed 100–300 MB/s;
  **1–3 hours fresh startup**, **10–30 minutes cached** on a running instance.
  Capacity waits, slow transfers, checksum verification and compilation may add time.
- Lambda's published 8× B200 rate on **2026-12-03** is approximately
  **$61.52/hour before tax** ($7.69 per GPU). The launch confirmation uses live
  account pricing and capacity and still requires approval.
- **Live Lambda inference/tool use remains unvalidated.** Readiness requires
  text, a parsed tool call and a simulated tool-result follow-up. These checks
  do not execute tools. The model uses the
  [Amazon Ergo Open-Weights License](https://huggingface.co/Amazon-FMR/Ergo/blob/main/LICENSE.md)
  and its acceptable-use terms; model weights are not covered by the harness's Apache license.

Sources: [official model card](https://huggingface.co/Amazon-FMR/Ergo),
[vLLM serving recipe](https://recipes.vllm.ai/Amazon-FMR/Ergo),
[SGLang hardware guidance](https://docs.sglang.io/cookbook/autoregressive/Amazon/Ergo),
and [Lambda pricing](https://lambda.com/pricing).

<a name="configuring-the-gpu-model-menu"></a>

### ![Configuring the GPU model menu](../assets/docs/headings/h3-configuring-the-gpu-model-menu.svg)

New installations receive all supported GPU entries from `Modules.example.txt`. If an
existing installation overrides `LOCAL_MODEL_OPTIONS` in its own `Modules.txt`,
append any missing repository IDs there. Adding an arbitrary repository ID does
not create a compatible serving profile; unsupported models need an adapter and
validation. No GPU model is selected automatically at launch.

## Quadro P6000

On the Linux x86-64 workstation branch, use a trusted, single-file GGUF chat
model with a tool-capable template and at least 8,192 tokens of context. Start
with a small quantized model. The Lambda and Pi profiles use their own serving
runtimes and are not automatically compatible with this option.

Use a Vulkan build of [llama.cpp](https://github.com/ggml-org/llama.cpp).
On Omarchy the packages are `llama-cpp` and `ggml-vulkan`. A local installation
under `.runtime/p6000/runtime/usr` takes precedence over `llama-server` on PATH.
Check the device and register your model from the installation directory.

```bash
./velocicyber.sh p6000
./velocicyber.sh p6000 "$HOME/models/example.gguf"
./velocicyber.sh
```

Replace the example path with your file. Add `--sha256 DIGEST` to compare with
a publisher checksum before registration. Without that flag the harness records
the local digest. Either way, it rechecks the file before loading. The private
`Modules.txt` stores the path and digest. No model weights are copied or downloaded.
Close the harness before registering a different file.

Open `/local`, select **local/Quadro-P6000-GGUF** and confirm. The harness
requests all layers on the P6000, reserves an estimated 3 GiB beyond the file
size for buffers and context, and serves one request at a time. If loading
fails, check `.runtime/p6000/server.log` and available VRAM. Use **Stop on-device
model** to release memory. The `/gpu` controls are for paid Lambda instances.

The host starts an authenticated loopback server with the web UI disabled.
The execution engine retains its usual sandbox. Tool compatibility depends on
the model and template. A synthetic model verified Vulkan offload and token
generation on a 24 GiB P6000. Full-size coding performance remains unmeasured.

<a name="optional-pi-models"></a>

## ![Optional Pi models](../assets/docs/headings/h2-optional-pi-models.svg)

Model weights are **not included in Git**. First-time setup and `/setup` offer optional installation of these models:

| Model | Pinned weight size | Available RAM needed | Coding context | Notes |
| --- | --- | --- | --- | --- |
| [Qwen3.5-35B-A3B IQK](https://huggingface.co/mtrpires/Qwen3.5-35B-A3B-IQK-RPi5-16GB) | 12.23 GB | 13 GiB | 16K | Pi 5 CPU profile; also available as a sentinel |
| [BugTrace APEX Mini](https://huggingface.co/terrorswift/BugTraceAI-Apex-G4-26B-APEX-GGUF) | 12.26 GB | 13 GiB | 8K | APEX Mini file from this repository; Q8 KV cache |
| [Blackfrost LFM3 1.7B](https://huggingface.co/Blackfrost-AI/LFM3-1.7B-DERISKED) | 3.46 GB BF16 source → estimated 1.8–2.0 GB Q8 | 4 GiB serving; 6 GiB conversion | 16K | Converts this exact checkpoint locally; newer pinned ARM64 CPU runtime |

**No GPUs Needed! Can run locally without GPUs.** These profiles target the
16 GB Raspberry Pi 5. They do not launch Lambda instances or change GPU status.
Selecting a Pi model that is not installed asks whether to download it first.
**Yes — Download now** installs and loads it; **No — Cancel** or **Esc** preserves
your current model and session. Installed models load without this extra prompt.
Switching between them unloads the previous Pi model after any download approval.

Use one Pi coding model at a time. A Pi coding model and a Pi sentinel cannot run concurrently in this harness. Pair a local sentinel with an API or Lambda coding model instead.

For Qwen/BugTrace, allow at least **25 GiB free for one installation**, or about **40 GiB for both plus build space**. The installer downloads pinned revisions, verifies SHA-256 checksums and builds the pinned local serving runtime. Existing validated files can be reused. Review each publisher's model license before download or redistribution. Downloads can be lengthy and are never silently started by cloning or launching the menu.

For **LFM3**, setup option **4** downloads the source (about **3.48 GB** including
tokenizer/configuration) and converts it to Q8_0 GGUF in an isolated environment.
Allow **12 GiB free temporarily** and approximately **3 GB installed**; converted
weight size is projected until a full conversion is measured. Successful setup
removes its temporary BF16 files and converter dependencies, retaining the Q8
model, serving runtime, original chat template, licenses and provenance receipt.
Failed attempts retain their inputs for retry. Option **5** installs all three Pi
models; existing choices 1–3 remain Qwen, BugTrace and Qwen+BugTrace.

LFM3 uses official llama.cpp b12124 with thinking enabled and a 16K coding context.
The ARM64 server executable has been checked on the Pi; full checkpoint
conversion, inference speed and coding/tool reliability remain unvalidated.
Its publisher provides BF16 weights and custom Transformers code; this pipeline
uses pinned llama.cpp conversion and does not execute that model repository's
Python code. Review the publisher's **LFM Open License v1.0** before use or
redistribution. Pins are in [`pi-lfm3.lock.json`](../config/locks/pi-lfm3.lock.json).

To install later, use `/setup`, or run the relevant command:

```bash
.venv/bin/python scripts/install/install_pi_model.py --model mtrpires/Qwen3.5-35B-A3B-IQK-RPi5-16GB
.venv/bin/python scripts/install/install_pi_model.py --model terrorswift/BugTraceAI-Apex-G4-26B-APEX-GGUF
.venv/bin/python scripts/install/install_pi_model.py --model Blackfrost-AI/LFM3-1.7B-DERISKED
```

<a name="optional-local-sentinel-models"></a>

<a name="optional-sentinel-models"></a>

## ![Optional sentinel models](../assets/docs/headings/h2-optional-sentinel-models.svg)

Place your scope in [`SCOPE/SCOPE.MD`](../SCOPE/README.md), then choose `/sentinel`
→ model. Local choices use the Pi CPU with a **4K review context**; they require
an API or Lambda coding model. If Pi coding is loaded, confirm the offered swap.
CyberSeek uses the existing confidential API client, needs no model download or
GPU, and can run alongside Pi, Lambda or API coding. Confirm scope/code sharing
and provider usage charges when enabling it.

| Sentinel | Weight source | Weight size | Available RAM needed | Installation |
| --- | --- | --- | --- | --- |
| CyberSeek | `adverserial/cyberseek` API | No weights | No local model RAM | Existing Adverserial.ai key/client; checks permitted and denied examples before READY |
| Qwen3.5-35B-A3B IQK | Same Qwen repository listed above | 12.23 GB, shared with the Pi coding profile | 13 GiB | Reuses a verified Qwen installation; install or repair it through `/local & cloud models` or the Pi installer first |
| Granite Guardian 4.1 8B Q4 | [ibm-granite/granite-guardian-4.1-8b-GGUF](https://huggingface.co/ibm-granite/granite-guardian-4.1-8b-GGUF) | 5.12 GB | 7 GiB | Downloads the pinned `granite-guardian-4.1-8b-Q4_K_M.gguf` and runtime on first enable if needed; reuses validated files afterward |

Granite's logical model ID is `ibm-granite/granite-guardian-4.1-8b`; its deployed
weights come from the GGUF repository above. Pins and checksums are in
[`sentinel-model.lock.json`](../config/locks/sentinel-model.lock.json). The Qwen
sentinel shares [`pi-model.lock.json`](../config/locks/pi-model.lock.json) with
the coding profile but uses the smaller review context.

Normal sentinel observation reviews executable actions asynchronously and can stop
an ongoing task. [**Cautious & Professional Mode**](modes.md) automatically starts CyberSeek
as its required reviewer; local sentinels are unavailable in that mode. CyberSeek
reviews each proposed action and recommends next steps. You approve each action
unless you preapprove the [four local checks](modes.md#execution-approval) in
**Assisted**. Review failure blocks the action. Neither mode makes model
judgments reliable or replaces the sandbox. See [data and sentinel behavior](usage.md#data-and-sentinel) for shared
collection/upload permissions and the separate sentinel dataset.

<a name="emergency-response-choices"></a>

### ![Emergency Response choices](../assets/docs/headings/h3-emergency-response-choices.svg)

[**Emergency Response Mode**](modes.md#emergency-response-mode) permits Cyber-Frost-35B,
SAGE and Ergo (MoEs), plus MOG as an explicit dense-model exception, all on Lambda
GPUs. Pi CPU coding profiles are excluded for response speed; they remain available
in **Normal Mode** and **Cautious & Professional Mode**. Both MOG context profiles remain available. It filters other coding
models and locks CyberSeek as the reactive sentinel. The GPU/RAM requirements and
cold-start estimates above are unchanged; this policy does not make larger models
load faster or replace target authorization.
