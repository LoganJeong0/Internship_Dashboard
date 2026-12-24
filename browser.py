"""Opens application forms in the browser profile that has the AutoInternship extension.

The default browser is often a different one, where forms can't be filled.
"""
import json
import os
import re
import subprocess
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

EXTENSION = "cdfkbdkmandhnmaejaknimdhepipbpin"  # AutoInternship in the Chrome Web Store
BROWSERS = (("Chrome", "Google/Chrome"), ("Edge", "Microsoft/Edge"))
EXE = {"Chrome": "chrome.exe", "Edge": "msedge.exe"}


def find():
    """(browser name, program, profile folder) that has the extension, or None."""
    local = os.environ.get("LOCALAPPDATA", "")
    for name, vendor in BROWSERS:
        data = Path(local) / vendor / "User Data"
        profiles = [p.parent.parent.name for p in data.glob(f"*/Extensions/{EXTENSION}")]
        roots = (os.environ.get(v) for v in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"))
        exe = next((p for r in roots if r and (p := Path(r) / vendor / "Application" / EXE[name]).is_file()), None)
        if not profiles or not exe:
            continue
        try:  # with several, prefer the one used last
            last = json.loads((data / "Local State").read_text(encoding="utf-8"))["profile"]["last_used"]
        except (OSError, ValueError, KeyError):
            last = None
        return name, str(exe), last if last in profiles else sorted(profiles)[0]
    return None


def form_url(url):
    """The address of the application form itself, where the site has a fixed one."""
    u = urlsplit(url)
    host, path = (u.hostname or "").lower(), u.path.rstrip("/")
    ending = None
    if host in ("jobs.lever.co", "jobs.eu.lever.co") and re.fullmatch(r"/[^/]+/[^/]+", path):
        ending = "/apply"
    elif host == "jobs.ashbyhq.com" and re.fullmatch(r"/[^/]+/[^/]+(/application)?", path):
        path, ending = path.removesuffix("/application"), "/application"
    elif host == "apply.workable.com" and re.search(r"/j/[^/]+$", path):
        ending = "/apply"
    elif host.endswith(".breezy.hr") and re.fullmatch(r"/p/[^/]+", path):
        ending = "/apply"
    if ending:
        return f"https://{host}{path}{ending}"
    if u.scheme == "http" and host.endswith((".greenhouse.io", ".lever.co", ".ashbyhq.com", ".workable.com",
                                             ".smartrecruiters.com", ".myworkdayjobs.com", ".bamboohr.com", ".icims.com")):
        return "https" + url[4:]  # the extension only runs on https pages
    return url


def open_tabs(urls, new_window=False):
    """Open each address in its own tab."""
    urls = [u for u in urls if re.match(r"https?://", u)]  # so nothing can pass as a command-line flag
    found = find()
    if found and urls:
        _, exe, profile = found
        subprocess.Popen([exe, f"--profile-directory={profile}", *(["--new-window"] if new_window else []), *urls])
    else:
        for u in urls:
            webbrowser.open_new_tab(u)
