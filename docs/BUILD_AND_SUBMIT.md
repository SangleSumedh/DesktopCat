# Building the .exe and submitting to the Microsoft Store

Run all commands from the repository root, on Windows.

## Before either build

1. Install the tools:
   ```powershell
   pip install pyinstaller pillow numpy
   ```
2. Raise `VERSION` in `version.py` if this is a new release.
3. Run the tests:
   ```powershell
   python test_cat.py
   python test_updater.py
   ```

## Standalone .exe (GitHub Releases)

1. Build:
   ```powershell
   python build.py
   ```
   The result is `dist/DesktopCat.exe`, a single file.
2. Double-click it and check that the cat appears, the menu works and sounds play.
3. On GitHub, create a release tagged `v<VERSION>` (for example `v1.2.0`) and attach the file.
   Keep the name `DesktopCat.exe`: the in-app updater looks for exactly that name.

## Microsoft Store package

### Build

1. Install the Windows SDK (it provides `makeappx.exe` and `makepri.exe`).
2. Build:
   ```powershell
   python build_store.py
   ```
   The result is `dist/store/SherryDesk_<VERSION>.0_x64.msix`. It is unsigned on purpose:
   the Store signs it.

The package identity (`IDENTITY`, `PUBLISHER`, `PUBLISHER_NAME`, `NAME` at the top of
`build_store.py`) must match Partner Center > Product management > Product identity.

### Test locally (optional)

An unsigned `.msix` cannot be installed by double-clicking. With Developer Mode on
(Settings > System > For developers), unpack it and register the folder. `makeappx.exe` is in
`C:\Program Files (x86)\Windows Kits\10\bin\<sdk version>\x64\`.

```powershell
& "<path to>\makeappx.exe" unpack /o /p dist\store\SherryDesk_<VERSION>.0_x64.msix /d dist\store\unpacked
Add-AppxPackage -Register dist\store\unpacked\AppxManifest.xml
```

Start SherryDesk from the Start menu. Remove it afterwards:

```powershell
Get-AppxPackage *SherryDesk* | Remove-AppxPackage
```

### Submit in Partner Center

The listing text is in [`STORE_LISTING.md`](../STORE_LISTING.md).

1. Push `PRIVACY.md` to `main`, so the privacy policy URL shows the current text.
2. Sign in to [Partner Center](https://partner.microsoft.com/dashboard), open **SherryDesk** and
   start a submission (for a later release, an update to the existing one).
3. Fill in each section:

   | Section | What to enter |
   |---|---|
   | Pricing and availability | markets and price |
   | Properties | category **Entertainment**, privacy policy URL |
   | Age ratings | answer the questionnaire |
   | Packages | upload the `.msix` |
   | Store listings | description, features, search terms and at least one screenshot (1366 x 768 or larger) |
   | Submission options | why the app needs `runFullTrust`, and the notes for certification |

4. Submit for certification. It usually takes a few business days. If it fails, read the report,
   fix the problem, rebuild and upload again.

Each update needs a higher `VERSION` than the one already in the Store. The Store version updates
itself through the Store, not through GitHub.
