"""Host-side, operator-approved GitHub source snapshots for an active assessment."""

import asyncio
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

import httpx

from velocicyber.cautious.identity import MODE
from velocicyber.config import read_assignments
from velocicyber.engine.isolation import validate_workspace

SOURCE_TOKEN_KEY = "GITHUB_SOURCE_TOKEN"
ARCHIVE_LIMIT = 128 * 1024**2
SOURCE_LIMIT = 512 * 1024**2
FILE_LIMIT = 20000


def repository(value):
    value = value.strip()
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9_.-]{1,100}", value):
        raise ValueError("Enter the GitHub repository as owner/repo.")
    if value.split("/")[1] in {".", ".."}:
        raise ValueError("Invalid GitHub repository name.")
    return value


def folder_parts(value):
    if not value:
        return ()
    parts = value.split("/")
    if any(p in {"", ".", ".."} or p.rstrip(" .").casefold() == ".git"
           or p.endswith((" ", ".")) or "\\" in p or ":" in p or not p.isprintable() for p in parts):
        raise ValueError("Unsafe source path. Use a relative folder within the repository.")
    return tuple(parts)


@dataclass(frozen=True)
class SourceImport:
    repo: str
    folder: str

    @classmethod
    def selected(cls, repo, folder):
        repo, folder = repo.strip(), folder.strip()
        if not repo and not folder:
            return None
        folder_parts(folder)
        return cls(repository(repo), folder)

    async def stage(self, scratch, token, require_live):
        staged = Path(scratch) / "source"
        staged.mkdir(mode=0o700)
        archive = staged.parent / "snapshot.zip"
        sha = await download_snapshot(self.repo, token, archive, require_live)
        count = await extract_snapshot(archive, staged, self.folder, require_live)
        return staged, sha, count


def validate_source_token(token):
    if not re.fullmatch(r"github_pat_[A-Za-z0-9_]{1,255}", token):
        raise ValueError("Use a fine-grained GitHub token for source imports. Set GITHUB_SOURCE_TOKEN through /setup or in .env.")
    return token


def source_token(settings):
    # Read on use so a token rotated or removed after launching the UI takes effect.
    return validate_source_token(read_assignments(settings.root / ".env").get(SOURCE_TOKEN_KEY, ""))


async def download_snapshot(repo, token, archive, require_live, *, transport=None):
    api = "https://api.github.com/repos/" + repository(repo)
    headers = {"Authorization": "Bearer " + token}
    try:
        async with asyncio.timeout(180), httpx.AsyncClient(
            transport=transport, trust_env=False, follow_redirects=False, timeout=30,
        ) as client:
            # The default branch may change between requests. Pin the audited snapshot.
            require_live()
            async with client.stream("GET", api + "/commits/HEAD",
                                     headers={**headers, "Accept": "application/vnd.github.sha"}) as ref:
                if ref.status_code != 200:
                    raise ValueError(f"GitHub could not read the source revision (HTTP {ref.status_code}). "
                                     "Check repository selection, Contents read access and organization approval.")
                data = bytearray()
                async for chunk in ref.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > 128:
                        raise ValueError("Unexpected GitHub revision response.")
            sha = data.decode("ascii", errors="replace").strip()
            if not re.fullmatch("[0-9a-f]{40}", sha):
                raise ValueError("GitHub did not return a valid source revision.")
            require_live()
            async with client.stream("GET", api + "/zipball/" + sha, headers=headers) as redirect:
                if redirect.status_code != 302:
                    raise ValueError(f"GitHub archive unavailable (HTTP {redirect.status_code}).")
                url = redirect.headers.get("location", "")
                dest = urlsplit(url)
                if (dest.scheme != "https" or dest.netloc != "codeload.github.com"
                        or dest.path.lower() != f"/{repo}/legacy.zip/{sha}".lower()):
                    raise ValueError("GitHub returned an unexpected archive destination.")
            # Signed download URL. The repository credential stays on api.github.com.
            require_live()
            async with client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response:
                if response.status_code != 200 or response.headers.get("content-encoding", "identity") != "identity":
                    raise ValueError("GitHub archive download failed.")
                size = 0
                with archive.open("xb") as output:
                    async for chunk in response.aiter_bytes(65536):
                        require_live()
                        size += len(chunk)
                        if size > ARCHIVE_LIMIT:
                            raise ValueError("GitHub archive exceeds the 128 MiB download limit.")
                        output.write(chunk)
            return sha
    except (httpx.HTTPError, TimeoutError):
        # Exceptions may contain a signed URL. Never send them to the UI or journal.
        raise ValueError("GitHub source download was interrupted.") from None


async def extract_snapshot(archive, target, folder, require_live):
    selected = folder_parts(folder)
    root = None
    count = size = 0
    try:
        with ZipFile(archive) as files:
            for index, member in enumerate(files.infolist()):
                if index % 256 == 0:
                    require_live()
                    await asyncio.sleep(0)
                parts = folder_parts(member.orig_filename.removesuffix("/"))
                if not parts or (root and parts[0] != root):
                    raise ValueError("GitHub archive has an unexpected layout.")
                root = parts[0]
                path = parts[1:]
                if member.is_dir() or path[:len(selected)] != selected:
                    continue
                relative = path[len(selected):]
                if not relative:
                    raise ValueError("Select a source folder, not a single file.")
                mode = member.external_attr >> 16
                if stat.S_IFMT(mode) not in (0, stat.S_IFREG):
                    raise ValueError("The selected source contains a link or special file.")
                count += 1
                size += member.file_size
                if count > FILE_LIMIT or size > SOURCE_LIMIT:
                    raise ValueError("Source exceeds 20,000 files or 512 MiB. Choose a smaller folder.")
                destination = target.joinpath(*relative)
                destination.parent.mkdir(parents=True, exist_ok=True)
                with files.open(member) as source, destination.open("xb") as out:
                    while chunk := source.read(256 * 1024):
                        require_live()
                        out.write(chunk)
                        await asyncio.sleep(0)
                destination.chmod(0o700 if mode & 0o111 else 0o600)
    except (BadZipFile, NotImplementedError, OSError):
        raise ValueError("Source archive could not be safely unpacked.") from None
    if not count:
        raise ValueError("The selected folder contains no files in this snapshot.")
    return count


def publish_snapshot(staged, checkout, name, expected):
    """Install the snapshot relative to the exact directory the operator selected."""
    if len(folder_parts(name)) != 1:
        raise ValueError("Invalid source copy name.")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(checkout.anchor, flags)
    try:
        for part in checkout.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        if not os.path.samestat(expected, os.fstat(fd)):
            raise ValueError("Destination checkout changed during import.")
        os.mkdir(name, mode=0o700, dir_fd=fd)
        try:
            os.replace(staged, name, dst_dir_fd=fd)
        except OSError:
            os.rmdir(name, dir_fd=fd)
            raise ValueError("Could not install the copy. Choose a checkout on the same filesystem as the harness runtime.") from None
    finally:
        os.close(fd)
    return checkout / name


def import_snapshot(policy, value, approve, *, settings, workspace):
    """Called by the host broker. Request fields cannot choose a credential or URL."""
    if policy.session.metadata.get("mode") != MODE:
        raise PermissionError("GitHub source imports require an active Cautious & Professional assessment.")
    policy.require_live()
    if value.keys() - {"operation", "repo", "folder", "summary"}:
        raise ValueError("Unsupported GitHub import options.")
    if not isinstance(value.get("repo"), str) or not isinstance(value.get("folder", ""), str):
        raise ValueError("Specify a GitHub owner/repository and optional source folder.")
    selection = SourceImport.selected(value["repo"], value.get("folder", ""))
    if selection is None:
        raise ValueError("Specify the GitHub repository to copy.")
    repo, folder = selection.repo, selection.folder
    validate_workspace(settings.root, workspace)
    expected = workspace.stat()
    name = f"source-{repo.split('/')[1]}-{uuid4().hex[:12]}"
    details = {"operation": "github-import", "repository": repo, "folder": folder,
               "destination": str(workspace / name)}
    summary = (f"Download the default-branch archive of {repo} from GitHub and copy "
               f"{folder or 'the full repository'} into the workspace at {name}.")
    if not policy.lock.acquire(blocking=False):
        raise RuntimeError("Another assessment network action is active.")
    try:
        token = source_token(settings)
        approve(summary, details)
        policy.require_live()
        policy.audit("source import approved", details)
        with TemporaryDirectory(prefix="github-import-", dir=settings.runtime) as scratch:
            staged, sha, count = asyncio.run(selection.stage(scratch, token, policy.require_live))
            receipt = {**details, "commit": sha, "files": count}
            policy.audit("installing source snapshot", receipt)
            policy.require_live()
            publish_snapshot(staged, workspace, name, expected)
            policy.audit("source imported", receipt)
            return receipt
    finally:
        policy.lock.release()
