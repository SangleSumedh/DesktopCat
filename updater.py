"""Looks at GitHub Releases for a newer DesktopCat.exe and swaps it in.

Nothing is installed without the person saying yes (cat.pyw asks). A download is
kept only if its size and SHA-256 match what GitHub reports for the release.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

from version import VERSION

REPO = "SangleSumedh/DesktopCat"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
PAGE = f"https://github.com/{REPO}/releases/latest"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"
ASSET = "DesktopCat.exe"
HEADERS = {"User-Agent": "DesktopCat"}          # GitHub insists on one; nothing personal


def parse(tag):
    """"v1.2" -> (1, 2, 0); None if it isn't a plain version number."""
    match = re.fullmatch(r"[vV]?(\d+(?:\.\d+){0,2})", str(tag).strip())
    if not match:
        return None
    parts = [int(n) for n in match.group(1).split(".")]
    return tuple(parts + [0] * (3 - len(parts)))


def newer(release, current=VERSION):
    """dict(version, url, size, sha256) for a newer release, else None.
    url is None when it can't be verified, so only the web page is offered."""
    found = parse(release.get("tag_name", ""))
    if not found or found <= parse(current):
        return None
    info = dict(version=".".join(map(str, found)), url=None, size=0, sha256=None)
    for asset in release.get("assets", []):
        digest = asset.get("digest") or ""
        url = asset.get("browser_download_url", "")
        if asset.get("name") == ASSET and digest.startswith("sha256:") and url.startswith(DOWNLOADS):
            info.update(url=url, size=asset["size"], sha256=digest[7:].lower())
    return info


def check(current=VERSION):
    """Ask GitHub. Raises OSError/ValueError if it can't be reached or understood."""
    request = urllib.request.Request(API, headers=HEADERS)
    try:
        with urllib.request.urlopen(request, timeout=15) as reply:
            return newer(json.load(reply), current)
    except urllib.error.HTTPError as error:
        if error.code == 404:                   # no releases yet
            return None
        raise


def download(info, target):
    """Fetch the new .exe to `target`, keeping it only if it checks out."""
    target = Path(target)
    digest, size = hashlib.sha256(), 0
    request = urllib.request.Request(info["url"], headers=HEADERS)
    try:
        with urllib.request.urlopen(request, timeout=60) as reply, target.open("wb") as out:
            while chunk := reply.read(1 << 16):
                size += len(chunk)
                if size > info["size"]:
                    break
                digest.update(chunk)
                out.write(chunk)
        if size != info["size"] or digest.hexdigest() != info["sha256"]:
            raise ValueError("the download does not match the release")
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return target


def install(new, exe):
    """Put `new` where `exe` is. Windows lets a running program be renamed."""
    exe = Path(exe)
    old = exe.with_suffix(".old")
    old.unlink(missing_ok=True)
    os.replace(exe, old)
    try:
        shutil.move(str(new), str(exe))
    except OSError:
        exe.unlink(missing_ok=True)
        os.replace(old, exe)                    # put things back as they were
        raise


def cleanup(exe):
    """Remove the previous version left behind by an update."""
    try:
        Path(exe).with_suffix(".old").unlink(missing_ok=True)
    except OSError:
        pass                                    # still closing; next time


def restart(exe):
    # without this a one-file .exe would reuse our temporary folder
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    subprocess.Popen([str(exe)], env=env, close_fds=True)
