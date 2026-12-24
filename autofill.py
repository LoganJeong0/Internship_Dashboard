"""Opens Claude Code on the job-search folder with your request, to fill queued applications.

Claude runs in its own visible window with your normal permission settings; how much it may do
without asking is chosen by you, in that window. Run as a script, this file is that window: it
keeps the PC awake, holds a lock so only one run happens at a time, and starts Claude.
"""
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import get_tectonic
import store

AWAKE_HOURS = 4  # Claude's window stays open after it finishes, so don't hold off sleep forever


def claude():
    """The Claude Code program: installed on its own, or the one inside the VS Code extension."""
    found = shutil.which("claude.exe")
    if found:
        return found
    home = Path.home()
    if (home / ".local/bin/claude.exe").is_file():
        return str(home / ".local/bin/claude.exe")
    version = lambda p: [int(n) for n in re.findall(r"\d+", p.parents[2].name)[:3]]
    bundled = (home / ".vscode/extensions").glob("anthropic.claude-code-*/resources/native-binary/claude.exe")
    return str(max(bundled, key=version, default="")) or None


def suggested(count, spare=""):
    """A starting point for the request; the page lets you edit it before it's sent."""
    jobs = "1 job" if count == 1 else f"{count} jobs"
    return (f"Apply to {jobs} from jobs.txt. Don't submit any of them: leave each form open in its own tab, ready for "
            "me to submit. If a form needs something from me, carry on with the others and list what's left at the end.\n\n"
            "On every form, and on each page of it, click the green \"Fill with AutoInternship\" button first and read its "
            "report. Keep what it filled, and answer from my profile whatever is still blank, including questions the "
            "report doesn't mention (it can miss Yes/No buttons). If the report doesn't appear, something is covering the "
            "button (Jobright's sidebar does this): close or minimize that, then click again. Don't use Jobright's own "
            "autofill. Fill a whole form by hand only if the button still fails, and tell me which forms those were.\n\n"
            "Attach my resume to every form, using Claude in Chrome's file upload: the tailored PDF "
            + (f", or \"{spare}\" if that PDF can't be made" if spare else "") +
            ". Check that the form shows the file's name before you move on. For any free response"
            "questions, fill the field with a draft, do not ask for permission.")


def _lock():
    """An open, locked file, or None if a run holds it. Windows lets go of it if the window is closed."""
    import msvcrt
    store.DATA.mkdir(parents=True, exist_ok=True)
    f = open(store.DATA / "autofill.lock", "a+")
    try:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        return f
    except OSError:
        f.close()
        return None


def running():
    f = _lock()
    if f:
        f.close()
    return f is None


def start(folder, text):
    # get_tectonic.env() lets Claude build resume PDFs and check them (this Python has pypdf and openpyxl).
    env = {k: v for k, v in get_tectonic.env().items() if k not in ("DASHBOARD_SERVE", "CLAUDECODE")}
    env["DASHBOARD_DATA"] = str(store.DATA.resolve())
    subprocess.Popen([sys.executable, os.path.abspath(__file__), claude(), text], cwd=folder, env=env,
                     creationflags=subprocess.CREATE_NEW_CONSOLE)
    for _ in range(50):  # until the new window holds the lock, so a double click can't start two
        if running():
            return True
        time.sleep(0.1)
    return False


def keep_awake(on):
    import ctypes
    CONTINUOUS, SYSTEM, DISPLAY = 0x80000000, 1, 2
    ctypes.windll.kernel32.SetThreadExecutionState(CONTINUOUS | ((SYSTEM | DISPLAY) if on else 0))


def main(program, text):
    held = _lock()
    if not held:
        return "Autofill is already running in another window."
    keep_awake(True)
    child = subprocess.Popen([program, "--chrome", "--name", "Internship autofill", text])
    end = time.time() + AWAKE_HOURS * 3600
    while True:
        try:
            child.wait(max(0, end - time.time()) if end else None)
            break
        except subprocess.TimeoutExpired:
            keep_awake(False)
            end = None
        except KeyboardInterrupt:  # Ctrl+C is Claude's to handle
            pass
    keep_awake(False)
    held.close()
    return child.returncode


if __name__ == "__main__":
    result = main(*sys.argv[1:3])
    if result:
        print(f"\n  Claude stopped: {result}")
        input("  Press Enter to close this window. ")
