<a name="third-party-components"></a>

# ![Third-party components](assets/docs/headings/h1-third-party-components.svg)

Velocicyber is a custom UI and orchestration layer. Its execution engine is
Open Interpreter, downloaded separately from the official release pinned in
`config/locks/upstream.lock.json`. Upstream branding, provenance, copyright, and license
notices must remain intact in downloaded engine bundles.

Qwen/BugTrace Pi serving and the Qwen sentinel use ik_llama.cpp. LFM3 Pi
serving, the Granite sentinel and the optional Quadro P6000 profile use llama.cpp. Lambda profiles use llama.cpp
(OrcaCyber/Flint), vLLM (M.O.G./SAGE/CYBER-FROST/Inkling/Ergo), or TensorFold (GLM EXL3).
Their source and revisions are recorded in the model and serving lock files.
Model weights are downloaded
from their publishers, are never included in this repository, and have their
own licenses. Review each publisher's model card before downloading or using it.
Cyber-Frost 35B downloads pinned Qwen4 tokenizer/processor Python under the model's
Apache-2.0 license; it executes only in its Lambda serving container.
Amazon Ergo uses the [Amazon Ergo Open-Weights License](https://huggingface.co/Amazon-FMR/Ergo/blob/main/LICENSE.md),
including its acceptable-use terms.

Closed-mode isolation uses the operating system's separately installed
[Bubblewrap](https://github.com/containers/bubblewrap) executable. Its upstream
licenses and notices remain applicable; its source/binary is not bundled here.

The Gemma chat template has its own attribution and retained license in
`chat-templates/README.md` and `chat-templates/LICENSE.ik_llama.cpp`.
The Adverserial confidential SDK is downloaded separately from its pinned
upstream commit and retains its upstream notices.

Velocicyber's original code is licensed under the [Apache License 2.0](LICENSE);
see [NOTICE](NOTICE) for attribution. Separately licensed third-party material
retains its own terms. This release does not grant rights to third-party weights
or trademarks.

Documentation, source repositories and recorded versions are indexed in
[Sources and upstream references](docs/sources.md).
