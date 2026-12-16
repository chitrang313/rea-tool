"""Run on the target OS after installing the dev dependencies."""
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parent
icon = root / "src/apk_extractor/rea.ico"
guide = root / "src/apk_extractor/core/Agent.md"
entry = root / "build/rea_entry.py"
entry.parent.mkdir(exist_ok=True)
entry.write_text("""import sys
from apk_extractor.ui.qt_window import launch, W, Window
if "--self-test" in sys.argv:
    from io import BytesIO
    from zipfile import ZipFile
    from apk_extractor.core.extractor import write_agent_guide
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        write_agent_guide(archive)
    with ZipFile(buffer) as archive:
        if "Game-Inspection.md" not in archive.read("Agent.md").decode("utf-8"):
            sys.exit(1)
    app = W.QApplication([])
    window = Window()
    window.timer.stop()
    window.show()
    app.processEvents()
    sys.exit(0 if window.isVisible() else 1)
raise SystemExit(launch())
""", encoding="utf-8")
cmd = [sys.executable, "-m", "PyInstaller", "--windowed", "--clean", "--noconfirm",
       "--name", "REA", "--paths", str(root / "src"), "--add-data", f"{icon}:apk_extractor",
       "--add-data", f"{guide}:apk_extractor/core",
       "--exclude-module", "tkinter"]
if sys.platform == "win32":
    cmd.extend(["--onefile", "--icon", str(icon)])
subprocess.run([*cmd, str(entry)], cwd=root, check=True)
if sys.platform == "darwin":
    import shutil
    staging = root / "build/dmg"
    staging.mkdir(exist_ok=True)
    shutil.copytree(root / "dist/REA.app", staging / "REA.app", symlinks=True, dirs_exist_ok=True)
    subprocess.run(["hdiutil", "create", "-ov", "-volname", "REA", "-srcfolder", str(staging),
                    "-format", "UDZO", "dist/REA.dmg"], cwd=root, check=True)
