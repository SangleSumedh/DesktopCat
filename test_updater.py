"""Checks for the updater, with no network: python test_updater.py"""
import hashlib
import io
import tempfile
from pathlib import Path

import updater


def release(tag, data=b"new", **changes):
    asset = dict(name="DesktopCat.exe", size=len(data),
                 digest="sha256:" + hashlib.sha256(data).hexdigest(),
                 browser_download_url=updater.DOWNLOADS + tag + "/DesktopCat.exe")
    asset.update(changes)
    return dict(tag_name=tag, assets=[asset])


def main():
    assert updater.parse("v1.2") == (1, 2, 0) and updater.parse("1.10.3") == (1, 10, 3)
    assert updater.parse("nightly") is None
    assert updater.newer(release("v1.0.0"), "1.1.0") is None
    assert updater.newer(release("v1.1.0"), "1.1.0") is None
    assert updater.newer(release("v1.10.0"), "1.9.0")["version"] == "1.10.0"
    assert updater.newer(release("v2.0.0"), "1.1.0")["url"]
    # anything unverifiable, or from somewhere else, is never downloaded
    assert updater.newer(release("v2.0.0", digest=None), "1.1.0")["url"] is None
    assert updater.newer(release("v2.0.0", browser_download_url="https://example.com/x.exe"),
                         "1.1.0")["url"] is None

    real = updater.urllib.request.urlopen
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        info = updater.newer(release("v2.0.0", b"the new cat"), "1.1.0")
        try:
            for body, good in ((b"the new cat", True), (b"tampered!!!", False), (b"short", False),
                               (b"far too long to be right", False)):
                updater.urllib.request.urlopen = lambda *a, b=body, **k: io.BytesIO(b)
                try:
                    updater.download(info, tmp / "update.exe")
                    assert good, body
                except ValueError:
                    assert not good and not (tmp / "update.exe").exists(), body
                if good:
                    exe = tmp / "DesktopCat.exe"
                    exe.write_bytes(b"the old cat")
                    updater.install(tmp / "update.exe", exe)
                    assert exe.read_bytes() == b"the new cat"
                    assert exe.with_suffix(".old").read_bytes() == b"the old cat"
                    # a failed install leaves the working program in place
                    try:
                        updater.install(tmp / "missing.exe", exe)
                        raise AssertionError("should have failed")
                    except OSError:
                        assert exe.read_bytes() == b"the new cat"
                    updater.cleanup(exe)
                    assert not exe.with_suffix(".old").exists()
        finally:
            updater.urllib.request.urlopen = real
    print("updater checks passed")


if __name__ == "__main__":
    main()
