import subprocess
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from pocketbridge.desktop_style import app_mark


def main() -> None:
    if sys.platform != "win32":
        raise SystemExit("Run this build on Windows.")
    root = Path(__file__).resolve().parent
    build = root / "build"
    build.mkdir(exist_ok=True)
    app = QApplication(["PocketBridge build", "-platform", "offscreen"])
    logo = build / "PocketBridge.png"
    if not app_mark(256).save(str(logo)):
        raise SystemExit("Couldn’t create the launcher icon.")
    subprocess.run([
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--windowed", "--noupx",
        "--name", "PocketBridge", "--icon", str(logo), "--specpath", str(build),
        "--add-data", f"{root / 'pocketbridge' / 'mobile'}:pocketbridge/mobile",
        "--hidden-import", "uvicorn.protocols.http.h11_impl",
        "--hidden-import", "uvicorn.protocols.websockets.websockets_sansio_impl",
        "--hidden-import", "uvicorn.lifespan.on",
        "--hidden-import", "uvicorn.loops.asyncio",
        "--exclude-module", "IPython", "--hidden-import", "PIL.ImageGrab", "--exclude-module", "numpy",
        "main.py",
    ], cwd=root, check=True)


if __name__ == "__main__":
    main()
