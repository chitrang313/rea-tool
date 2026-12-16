# REA — APK & IL2CPP Extractor

| [**↓ Download for Windows**](https://github.com/chitrang313/rea-tool/releases/latest/download/REA.exe) | [**↓ Download for macOS**](https://github.com/chitrang313/rea-tool/releases/latest/download/REA.dmg) |
| :---: | :---: |
| Windows x64 · EXE | Apple silicon · DMG |

[Latest version and release date](https://github.com/chitrang313/rea-tool/releases/latest) · [Previous releases](https://github.com/chitrang313/rea-tool/releases) · [SHA-256 checksums](https://github.com/chitrang313/rea-tool/releases/latest/download/SHA256SUMS.txt) · [Build status](https://github.com/chitrang313/rea-tool/actions/workflows/build.yml)

Sign in with a GitHub account that has access to this private repository. On Windows, open **REA.exe**. On macOS, open **REA.dmg** and drag **REA.app** to Applications. The builds are unsigned and the Mac app is not notarized.

REA exports an Android app installed on a USB-connected phone to a single ZIP on your computer. Use it to check which APK splits a device received, inspect a Unity build, or compare two versions using SHA-256 hashes.

Use REA only with apps you own or have permission to inspect. Extraction runs locally. REA reads the installed APKs and leaves the app on your phone unchanged.

## Connect your phone

1. Enable **Developer options → USB debugging** on Android.
2. Connect the unlocked phone with a USB data cable. Allow debugging on your own computer when prompted.
3. Open REA and look for the green connection indicator. Select your phone if several are connected.

REA looks for ADB in your Android SDK, system PATH and Unity Hub installation. If it cannot find ADB, install [Android SDK Platform-Tools](https://developer.android.com/tools/releases/platform-tools) and use **Settings → Locate ADB** to select adb.exe on Windows or adb on macOS.

## Export an app

1. Click **Pick app** to search installed apps, or open the app on your phone and click **Detect open app**.
2. Click **Browse** to choose an output folder.
3. Leave **Base APK and all installed splits** selected for a complete copy of the installed APK set. Expand **Export options** for additional native libraries, DEX files, Unity data or local symbols.
4. Click **Extract package**. When it finishes, click **Open output folder**.

For example, exporting com.example.game creates `com.example.game.zip`.

| Inside the ZIP | What it contains |
| --- | --- |
| Agent.md | Instructions for an AI agent to inspect the exported app with REA |
| README.md | App version, engine, permissions, files and warnings |
| report.json | The same information in a format scripts can read |
| extras/splits/ | Base APK and installed splits, included by default |
| libil2cpp.so and global-metadata.dat | Unity IL2CPP files when available |
| Assembly-CSharp.dll | The main managed assembly when detected in a Mono build |

The split set is specific to the installed device. REA does not merge it into a universal APK or recover the original Unity project. If an IL2CPP file is missing, read the warning in the report. Certificate details are for inspection only. REA does not verify signatures.

## Inspect the export with an AI agent

Every new export includes `Agent.md` at the ZIP root. Unzip it, open the folder in an agent with [REA](https://rea.tools/get-started/) connected, and paste this prompt.

```text
Read Agent.md in this export and follow it. Use REA to inspect the app and trace how its systems work.
Save Game-Inspection.md with evidence for each finding, separating verified behavior, inferences and unknowns.
```

## Troubleshooting

- **Disconnected or offline** — Unlock the phone, reconnect the cable and check the USB debugging prompt.
- **App missing** — The picker lists third-party packages. Try entering the package ID directly.
- **Export failed** — Check free space for the temporary files and final ZIP. Open **Activity log** and **Technical details** for the failing step.
- **Sharing an export** — The device serial is masked by default. Review APK contents, paths and attached symbols before sharing.

## Run from source in VS Code

Install Python 3.11 or newer. Open the project folder in VS Code. Run these commands once in the Windows PowerShell terminal.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\start.bat
```

For later launches, run `.\start.bat`. On macOS, use Terminal from the project folder.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
python -m apk_extractor.main
```

## Test and build

With your virtual environment active, run `python -m pytest -q` for the test suite. Tests use simulated phones and a signed, code-free APK fixture. No physical device is required.

Run `python build.py` on the target operating system to create `dist/REA.exe` on Windows or `dist/REA.dmg` on macOS.

## Automatic releases

Every push to **main** starts Windows and macOS builds. GitHub publishes a new patch release only after both platforms pass the tests, startup checks and packaging steps. Each release includes both downloads, SHA-256 checksums and a list of changes from Git commits.

The buttons above always point to the latest published release. Older releases stay available for rollback. The intermediate Actions artifacts expire after 30 days. A manual rebuild of an already released commit does not create a duplicate release.
