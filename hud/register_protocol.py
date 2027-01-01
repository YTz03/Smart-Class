"""Register the `smartclass-hud://` custom URL protocol (Windows & Linux).

Run once on the lecturer's machine so clicking the "Launch HUD" button in the
browser launches the native always-on-top PySide6 HUD overlay directly:

    python hud/register_protocol.py
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

SCHEME = "smartclass-hud"


def _launcher_command() -> tuple[str, str]:
    project_root = Path(__file__).resolve().parent.parent
    launcher_path = project_root / "hud" / "launcher.py"
    python_exe = sys.executable
    if sys.platform == "win32":
        # Prefer pythonw.exe if available so no console window flashes
        pythonw = Path(python_exe).with_name("pythonw.exe")
        if pythonw.exists():
            python_exe = str(pythonw)
    return python_exe, str(launcher_path)


def register_windows() -> None:
    import winreg

    python_exe, launcher_path = _launcher_command()
    command = f'"{python_exe}" "{launcher_path}" --uri "%1"'

    base_key = rf"Software\Classes\{SCHEME}"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base_key) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "URL:Smart-Class Lecturer HUD")
        winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")

    with winreg.CreateKey(
        winreg.HKEY_CURRENT_USER, rf"{base_key}\shell\open\command"
    ) as cmd_key:
        winreg.SetValueEx(cmd_key, "", 0, winreg.REG_SZ, command)

    print(f"Registered {SCHEME}:// protocol for current Windows user.")
    print(f"Command: {command}")


def register_linux() -> None:
    python_exe, launcher_path = _launcher_command()
    apps_dir = Path.home() / ".local" / "share" / "applications"
    apps_dir.mkdir(parents=True, exist_ok=True)
    desktop_file = apps_dir / f"{SCHEME}.desktop"

    content = (
        "[Desktop Entry]\n"
        "Name=Smart-Class Lecturer HUD\n"
        f'Exec="{python_exe}" "{launcher_path}" --uri %u\n'
        "Type=Application\n"
        "Terminal=false\n"
        f"MimeType=x-scheme-handler/{SCHEME};\n"
    )
    desktop_file.write_text(content, encoding="utf-8")
    os.chmod(desktop_file, 0o755)

    subprocess.run(
        ["xdg-mime", "default", desktop_file.name, f"x-scheme-handler/{SCHEME}"],
        check=False,
    )
    print(f"Registered {SCHEME}:// protocol in {desktop_file}")


def main() -> int:
    if sys.platform == "win32":
        register_windows()
        return 0
    if sys.platform.startswith("linux"):
        register_linux()
        return 0
    print(f"Unsupported OS for automatic registration: {sys.platform}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
