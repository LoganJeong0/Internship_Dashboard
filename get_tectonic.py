"""Downloads Tectonic, the program that turns a LaTeX resume into a PDF, on the first start.

Without it Claude can tailor a LaTeX resume but has no PDF to attach to the application.
It goes next to the virtual environment, outside OneDrive, and isn't added to your system PATH.
"""
import hashlib
import io
import os
import sys
import zipfile
from pathlib import Path

import requests

HOME = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "InternshipDashboard" / "tectonic"
URL = ("https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%400.17.0/"
       "tectonic-0.17.0-x86_64-pc-windows-msvc.zip")
SHA256 = "f61ce51f0b0ade1015b7de7ef368541c5424e9756ecbd0d7af97d6d48030845f"


def installed():
    return (HOME / "tectonic.exe").is_file()


def env():
    """The environment for a program that needs Tectonic, and this Python with its packages."""
    return {**os.environ, "PATH": os.pathsep.join([str(HOME), os.path.dirname(sys.executable), os.environ.get("PATH", "")])}


def install():
    r = requests.get(URL, timeout=60)
    r.raise_for_status()
    if hashlib.sha256(r.content).hexdigest() != SHA256:
        raise ValueError("the download doesn't match the official release")
    program = zipfile.ZipFile(io.BytesIO(r.content)).read("tectonic.exe")
    HOME.mkdir(parents=True, exist_ok=True)
    part = HOME / "tectonic.part"
    part.write_bytes(program)
    part.replace(HOME / "tectonic.exe")


if __name__ == "__main__" and not installed():
    print("Getting the resume PDF maker (Tectonic, 21 MB)...")
    try:
        install()
    except (requests.RequestException, OSError, ValueError, KeyError, zipfile.BadZipFile) as e:
        print(f"  Skipped: {e}. The dashboard still works; it tries again next time you start it.")
