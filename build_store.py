"""Build the Microsoft Store package:  python build_store.py

Needs PyInstaller, Pillow, numpy and the Windows SDK (for makeappx). The result
in dist/store/ is unsigned on purpose: upload it to Partner Center, and the Store
signs it.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

import PyInstaller.__main__
from PIL import Image

from build import ROOT, face, make_icon
from version import VERSION

# from Partner Center > Product management > Product identity
IDENTITY = "SumedhSangle.SherryDesk"
PUBLISHER = "CN=376DC500-3523-44D1-9BCF-B10B7E9E2529"
PUBLISHER_NAME = "Sumedh Sangle"
NAME = "SherryDesk"          # must be exactly the name reserved in Partner Center
EXE = "SherryDesk"
DESCRIPTION = "Sherry, a cat who lives on your desktop."

LOGOS = {"StoreLogo.png": 50, "Square44x44Logo.png": 44, "Square150x150Logo.png": 150}
# unplated copies, so the taskbar and Start show the cat without a coloured tile
LOGOS.update({f"Square44x44Logo.targetsize-{s}_altform-unplated.png": s
              for s in (16, 24, 32, 48, 256)})

MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<Package
  xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
  xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10"
  xmlns:uap10="http://schemas.microsoft.com/appx/manifest/uap/windows10/10"
  xmlns:desktop="http://schemas.microsoft.com/appx/manifest/desktop/windows10"
  xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities"
  IgnorableNamespaces="uap uap10 desktop rescap">
  <Identity Name="{identity}" Publisher="{publisher}" Version="{version}"
            ProcessorArchitecture="x64" />
  <Properties>
    <DisplayName>{name}</DisplayName>
    <PublisherDisplayName>{publisher_name}</PublisherDisplayName>
    <Logo>images\\StoreLogo.png</Logo>
  </Properties>
  <Resources>
    <Resource Language="en-us" />
  </Resources>
  <Dependencies>
    <TargetDeviceFamily Name="Windows.Desktop" MinVersion="10.0.19041.0"
                        MaxVersionTested="10.0.26100.0" />
  </Dependencies>
  <Capabilities>
    <rescap:Capability Name="runFullTrust" />
  </Capabilities>
  <Applications>
    <Application Id="SherryDesk" Executable="{exe}.exe"
                 uap10:RuntimeBehavior="packagedClassicApp" uap10:TrustLevel="mediumIL">
      <uap:VisualElements DisplayName="{name}" Description="{description}"
                          Square150x150Logo="images\\Square150x150Logo.png"
                          Square44x44Logo="images\\Square44x44Logo.png"
                          BackgroundColor="transparent" />
      <Extensions>
        <desktop:Extension Category="windows.startupTask" Executable="{exe}.exe"
                           EntryPoint="Windows.FullTrustApplication">
          <desktop:StartupTask TaskId="SherryDeskStartup" Enabled="false" DisplayName="{name}" />
        </desktop:Extension>
      </Extensions>
    </Application>
  </Applications>
</Package>
"""


def sdk_tool(name):
    kits = Path(r"C:\Program Files (x86)\Windows Kits\10\bin")
    found = sorted(kits.glob(f"10.*/x64/{name}"),
                   key=lambda p: [int(n) for n in p.parts[-3].split(".")])
    if not found:
        sys.exit(f"{name} not found: install the Windows SDK")
    return found[-1]


def main():
    version = VERSION + ".0"                # the Store keeps the fourth number for itself
    out = ROOT / "dist" / "store"
    package = out / f"{EXE}_{version}_x64.msix"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        icon = tmp / "cat.ico"
        make_icon(icon)
        frames = tmp / "frames"
        shutil.copytree(ROOT / "frames", frames, ignore=shutil.ignore_patterns("_*"))
        # a folder rather than one file: nothing to unpack at every start
        PyInstaller.__main__.run([
            str(ROOT / "cat.pyw"),
            "--name", EXE, "--onedir", "--noconsole", "--noconfirm", "--clean",
            "--icon", str(icon),
            "--paths", str(ROOT),
            "--add-data", f"{frames};frames",
            "--add-data", f"{ROOT / 'sounds'};sounds",
            "--exclude-module", "tkinter",
            "--distpath", str(tmp / "dist"),
            "--workpath", str(tmp / "work"),
            "--specpath", str(tmp),
        ])
        layout = tmp / "dist" / EXE
        (layout / "images").mkdir()
        picture = face()
        for filename, size in LOGOS.items():
            picture.resize((size, size), Image.LANCZOS).save(layout / "images" / filename)
        (layout / "AppxManifest.xml").write_text(MANIFEST.format(
            identity=IDENTITY, publisher=PUBLISHER, publisher_name=escape(PUBLISHER_NAME),
            name=escape(NAME), description=escape(DESCRIPTION), version=version, exe=EXE),
            encoding="utf-8")
        # indexes the logo variants so Windows can pick the right one
        config = tmp / "priconfig.xml"
        subprocess.run([sdk_tool("makepri.exe"), "createconfig", "/cf", config, "/dq", "en-US",
                        "/o"], check=True)
        subprocess.run([sdk_tool("makepri.exe"), "new", "/pr", layout, "/cf", config,
                        "/mn", layout / "AppxManifest.xml", "/of", layout / "resources.pri", "/o"],
                       check=True)
        out.mkdir(parents=True, exist_ok=True)
        subprocess.run([sdk_tool("makeappx.exe"), "pack", "/o", "/d", layout, "/p", package],
                       check=True)
    print(f"built {package} ({package.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
