"""Host-only llama.cpp serving for a user-selected GGUF on a Quadro P6000."""

import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path

from velocicyber.models.pi_profiles import P6000_CONTEXT, P6000_MODEL
from velocicyber.providers.gguf import metadata_from_prefix


def probe(runtime):
    """Use llama.cpp's Vulkan device IDs, which can differ from NVIDIA indices."""
    env = {key: os.environ[key] for key in (
        "HOME", "PATH", "LANG", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR"
    ) if key in os.environ}
    prefix = runtime / "p6000/runtime/usr"
    binary = prefix / "bin/llama-server"
    if binary.is_file():
        env["LD_LIBRARY_PATH"] = str(prefix / "lib")
        env["GGML_BACKEND_PATH"] = str(prefix / "lib/ggml/libggml-vulkan.so")
    elif server := shutil.which("llama-server"):
        binary = Path(server).resolve()
    else:
        raise RuntimeError("Install llama-server with the Vulkan backend (llama-cpp and ggml-vulkan).")
    result = subprocess.run(
        [str(binary), "--list-devices"], env=env, text=True, timeout=30, check=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    devices = re.findall(
        r"^\s*(Vulkan\d+):\s+(?:NVIDIA )?Quadro P6000\s+"
        r"\(\d+ MiB,\s*(\d+) MiB free\)",
        result.stdout, flags=re.MULTILINE,
    )
    if not devices:
        raise RuntimeError("Quadro P6000 unavailable. Check llama-server --list-devices and Vulkan.")
    device, free = max(devices, key=lambda item: int(item[1]))
    return str(binary), env, device, int(free)


def model_file(value):
    if not value:
        raise ValueError("Register a GGUF first with ./velocicyber.sh p6000 /path/to/model.gguf")
    path = Path(value).expanduser().resolve(strict=True)
    if not path.is_file() or path.suffix.lower() != ".gguf":
        raise ValueError("Choose a local GGUF file.")
    if re.search(r"-\d{5}-of-\d{5}\.gguf$", path.name, re.IGNORECASE):
        raise ValueError("Choose a single-file GGUF model.")
    with path.open("rb") as stream:
        header = stream.read(65536)
    if len(header) < 24:
        raise ValueError("Incomplete GGUF header.")
    meta = metadata_from_prefix(header)
    if not isinstance(meta["general.architecture"], str):
        raise ValueError("Invalid GGUF architecture.")
    if meta.get("split.count", 1) != 1:
        raise ValueError("Choose a single-file GGUF model.")
    length = meta.get(meta["general.architecture"] + ".context_length", P6000_CONTEXT)
    if not isinstance(length, int) or length < P6000_CONTEXT:
        raise ValueError("This profile requires at least 8192 tokens of context.")
    return path


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def register(settings, path, expected=None):
    from velocicyber.onboarding import private_assignments

    model = model_file(path)
    digest = checksum(model)
    if expected is not None and digest != expected.lower():
        raise ValueError("GGUF checksum mismatch. The previous selection was preserved.")
    private_assignments(settings.root / "Modules.txt", {
        "P6000_ENABLED": "ON", "P6000_GGUF": str(model), "P6000_SHA256": digest,
    })
    return digest


def launch(settings, port):
    model = model_file(settings.options.get("P6000_GGUF"))
    binary, env, device, free = probe(settings.runtime)
    if model.stat().st_size + 3072 * 1024**2 > free * 1024**2:
        raise RuntimeError("Insufficient free P6000 memory. Choose a smaller GGUF.")
    if checksum(model) != settings.options.get("P6000_SHA256"):
        raise ValueError("GGUF changed. Check its source and register it again with ./velocicyber.sh p6000.")
    env["LLAMA_API_KEY"] = settings.pi_key
    command = [
        binary, "--offline", "--no-webui", "--host", "127.0.0.1", "--port", str(port),
        "--model", str(model), "--alias", P6000_MODEL,
        "--device", device, "--gpu-layers", "all", "--ctx-size", str(P6000_CONTEXT),
        "--parallel", "1", "--jinja",
    ]
    return command, env
