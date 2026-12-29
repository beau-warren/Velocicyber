"""Install the pinned official Linux bundle into this workspace only."""

import hashlib
import sys
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from velocicyber.engine.installation import pinned_engine, verify_package  # noqa: E402

lock = pinned_engine(ROOT)
runtime = ROOT / ".runtime"
runtime.mkdir(exist_ok=True, mode=0o700)
archive = runtime / lock["asset"]
if not archive.exists():
    partial = archive.with_suffix(".partial")
    print(f"Downloading {lock['asset']}", flush=True)
    urllib.request.urlretrieve(lock["url"], partial)
    archive = partial
with archive.open("rb") as f:
    digest = hashlib.file_digest(f, "sha256").hexdigest()
if archive.stat().st_size != lock["size"] or digest != lock["sha256"]:
    raise SystemExit("SHA256 mismatch; refusing to install. Remove the archive and try again.")
if archive.name != lock["asset"]:
    archive = archive.replace(runtime / lock["asset"])
destination = runtime / "engine"
destination.mkdir(exist_ok=True)
with tarfile.open(archive) as bundle:
    bundle.extractall(destination, filter="data")
verify_package(destination, lock["tag"])
print(f"Verified and installed the Velocicyber execution engine ({lock['tag']}) into {destination}")
for p in destination.rglob("interpreter"):
    if p.is_file():
        print(f"Entrypoint: {p}")
