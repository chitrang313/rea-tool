# REA — APK & IL2CPP Extractor

REA exports an Android app installed on a USB-connected phone to a single ZIP on your computer. Use it to check which APK splits a device received, inspect a Unity build, or compare two versions using SHA-256 hashes.

Use REA only with apps you own or have permission to inspect. Extraction runs locally. REA reads the installed APKs and leaves the app on your phone unchanged.

## Download REA

1. Open **Actions → Build REA** in this repository.
2. Select a successful run for the main branch. Scroll down to **Artifacts**.
3. Download and unzip **REA-Windows-x64** or **REA-macOS-arm64**.
4. On Windows, run REA.exe. On an Apple silicon Mac, open REA.dmg and drag REA.app to Applications.

These builds are unsigned and have no Apple notarization. Your operating system may prompt you or block launch. GitHub requires you to sign in to download build artifacts.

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
| README.md | App version, engine, permissions, files and warnings |
| report.json | The same information in a format scripts can read |
| extras/splits/ | Base APK and installed splits, included by default |
| libil2cpp.so and global-metadata.dat | Unity IL2CPP files when available |
| Assembly-CSharp.dll | The main managed assembly when detected in a Mono build |

The split set is specific to the installed device. REA does not merge it into a universal APK or recover the original Unity project. If an IL2CPP file is missing, read the warning in the report. Certificate details are for inspection only. REA does not verify signatures.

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

Every push to **main** starts two GitHub Actions jobs. Each job runs the tests, checks the Qt interface, builds the app and checks that it starts before uploading the artifact. Downloads are retained for 30 days, subject to repository settings. Use **Actions → Build REA → Run workflow** to rebuild manually.
