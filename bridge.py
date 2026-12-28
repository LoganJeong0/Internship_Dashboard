"""Connects the dashboard to AutoInternshipClaude through its job-search folder.

  dashboard --> jobs.txt      links to apply to; Claude works from the top down to "# done"
  dashboard <-- tracker.xlsx  what happened to each application

The tracker is only touched through AutoInternshipClaude's own tracker.py (in vendor/), which
locks the file, so this is safe while Claude is filling applications.
"""
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import get_tectonic
import sources
import store
from vendor.tracker import canonical_status, same_posting

TRACKER = Path(__file__).parent / "vendor" / "tracker.py"
BUILD_RESUME = Path(__file__).parent / "vendor" / "build_resume.py"
SENT = {"Submitted", "Online assessment", "Interviewing", "Offer", "Rejected", "Withdrawn"}
YOUR_TURN = {"Ready to submit", "Needs you"}
_lock = threading.RLock()
_seen = None        # signature of the files at the last sync
version = 0         # goes up whenever a sync changes something, so the page knows to reload
info = {}           # job id -> {label, next_step, tracker_id}
problem = ""


class BridgeError(Exception):
    pass


# ---------- folder ----------

def folder():
    """The connected job-search folder, or None."""
    chosen = os.environ.get("JOB_SEARCH_DIR", store.get("job_folder"))
    if chosen is None:  # never set: look for Documents/Job-Search near this project
        for parent in Path(__file__).resolve().parents:
            d = parent / "Job-Search"
            if (d / "jobs.txt").is_file() or (d / "tracker.xlsx").is_file():
                return d
        return None
    return Path(chosen) if chosen and Path(chosen).is_dir() else None


def set_folder(path):
    path = path.strip().strip('"')
    if path and not (Path(path).is_absolute() and Path(path).is_dir()):
        raise BridgeError("That folder doesn't exist. Paste its full path.")
    store.put("job_folder", path)
    reset()


_PICKER = """
import sys, tkinter
from tkinter import filedialog
root = tkinter.Tk()
root.withdraw()
root.attributes("-topmost", True)
print(filedialog.askdirectory(parent=root, initialdir=sys.argv[1], mustexist=True,
                              title="Choose your job-search folder"))
"""
_picking = threading.Lock()
_building = threading.Lock()


def pick_folder():
    """Open the system's folder chooser on this computer. Returns "" if cancelled.
    (A web page can't see a folder's full path, so the server has to ask.)"""
    if not _picking.acquire(blocking=False):
        raise BridgeError("The folder window is already open. Look behind this one.")
    try:
        r = subprocess.run([sys.executable, "-c", _PICKER, str(folder() or Path.home())],
                           capture_output=True, text=True, encoding="utf-8", timeout=600,
                           env={**os.environ, "PYTHONUTF8": "1"})
    except subprocess.TimeoutExpired:
        return ""
    finally:
        _picking.release()
    if r.returncode:
        raise BridgeError("Couldn't open the folder window. Paste the folder's path instead.")
    return r.stdout.strip()


def reset():
    global _seen
    _seen = None


def profile_hint(d):
    if not (d / "jobs.txt").is_file() and not (d / "tracker.xlsx").is_file():
        return "This folder has no jobs.txt or tracker.xlsx yet. Check that it's the right one."
    if (d / "profile.json").is_file():
        try:
            profile = json.loads((d / "profile.json").read_text(encoding="utf-8-sig"))
            if not str(profile.get("needsSponsorship") or "").strip():
                return ("Your profile.json doesn't say whether you need visa sponsorship, so forms that ask will be left "
                        "unfinished. Set it on the AutoInternship profile page, then save a new backup over profile.json.")
        except (OSError, ValueError, AttributeError):
            return "profile.json can't be read. Download a new backup from the AutoInternship profile page."
        return ""
    other = next(iter(sorted(d.glob("profile*.json"))), None)
    return (f'AutoInternshipClaude looks for "profile.json", but the file is named "{other.name}". Rename it.'
            if other else "")


def share_resume(d, saved):
    """Keep a copy of your saved resume where Claude can attach it. Returns its path in the folder, or ""."""
    if not d or not saved or not saved["path"].lower().endswith((".pdf", ".docx")):
        return ""
    stem, ext = saved["filename"].replace("\\", "/").split("/")[-1].rsplit(".", 1)
    stem = re.sub(r"\s*\(\d+\)$", "", stem)  # employers see this name: no "(5)" from repeated downloads
    copy = d / "Untailored resume" / f"{re.sub(r'[^\w -]+', '_', stem).strip() or 'Resume'}.{ext.lower()}"
    try:
        data = (store.DATA / "resumes" / saved["path"]).read_bytes()
        if not copy.is_file() or copy.read_bytes() != data:
            copy.parent.mkdir(exist_ok=True)
            copy.write_bytes(data)
    except OSError:
        return ""
    return str(copy.relative_to(d))


# ---------- jobs.txt ----------

def _key(job_id):
    return re.sub(r"/(?:apply|application)$", "", job_id)


def _url(line):
    # Only at the start of a line, as AutoInternshipClaude reads it: "# https://..." is switched off.
    m = re.match(r"\s*(https?://\S+)", line)
    return m.group(1) if m else None


def _line_key(line):
    url = _url(line)
    try:
        return _key(sources.job_id(url)) if url else None
    except ValueError:  # not a real address
        return None


def _noted(line, why):
    return line.rstrip() + (" | " if "#" in line.split(_url(line), 1)[1] else "  # ") + why


def _read_lines(d):
    p = d / "jobs.txt"
    return p.read_text(encoding="utf-8-sig").splitlines() if p.exists() else []


def _split(lines):
    at = next((i for i, l in enumerate(lines) if l.strip().lower() == "# done"), len(lines))
    return lines[:at], lines[at + 1:]


def _write(d, top, done):
    p = d / "jobs.txt"
    if p.exists():
        store.DATA.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, store.DATA / "jobs.txt.bak")
    while top and not top[-1].strip():
        top.pop()
    lines = top + (["", "# done"] + done if done else [])
    try:
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except PermissionError as e:
        raise BridgeError("jobs.txt is open in another program. Close it and try again.") from e


def _keys_for(job):
    aliases = {k for k, v in store.get("aliases", {}).items() if v == job["id"]}
    return {_key(job["id"])} | aliases


def same_link(url, jobs):
    """The job in `jobs` that this link leads to, or None."""
    key = _key(sources.job_id(url))
    known = store.get("aliases", {}).get(key)
    return next((j for j in jobs if j["id"] == known or _key(j["id"]) == key), None)


def enqueue(job):
    d = _need_folder()
    if not re.match(r"https?://", job["url"]):
        raise BridgeError("This listing has no usable link.")
    with _lock:
        url = job["url"]
        if urlsplit(url).hostname == "go.vansh.nyc":  # queue the real posting, not the short link
            try:
                url = sources._resolve(url)
            except sources.requests.RequestException as e:
                raise BridgeError("Couldn't look up this listing's real link. Try again.") from e
            store.put("aliases", {**store.get("aliases", {}), _key(sources.job_id(url)): job["id"]})
        keys = _keys_for(job)
        top, done = _split(_read_lines(d))
        if any(_line_key(l) in keys for l in top):
            return
        done = [l for l in done if _line_key(l) not in keys]
        while top and not top[-1].strip():
            top.pop()
        # A bare link means "picked by hand": AutoInternshipClaude keeps those above the ones it found.
        at = next((i for i, l in enumerate(top) if _url(l) and "#" in l.split(_url(l), 1)[1]), len(top))
        top.insert(at, url)
        _write(d, top, done)
        reset()


def dequeue(job, why):
    """Move a job's line below "# done", so Claude won't apply to it. Nothing is deleted."""
    d = folder()
    if d:
        with _lock:
            _drop([job], why, d)


def _drop(jobs, why, d):
    keys = set().union(*(_keys_for(j) for j in jobs))
    top, done = _split(_read_lines(d))
    hit = [l for l in top if _line_key(l) in keys]
    if hit:
        _write(d, [l for l in top if l not in hit], [_noted(l, why) for l in hit] + done)
        reset()


def remove(jobs):
    """Take jobs out of the queue. One Claude has started is marked Skipped in the tracker, which
    would otherwise put it back; what it said before is kept so restore() can undo this."""
    d = folder()
    if not d or not jobs:
        return
    with _lock:
        ids = {j["id"]: info.get(j["id"], {}).get("tracker_id") for j in jobs}
        if any(ids.values()):
            rows = {str(r["id"]): r for r in _tracker("find", d)["rows"]}
            for job_id, row_id in ids.items():
                row = rows.get(str(row_id))
                if not row or _status(row["status"]) not in YOUR_TURN:  # sent meanwhile: leave it
                    continue
                store.put("removed_rows", {**store.get("removed_rows", {}), job_id: {
                    "folder": str(d), "row": str(row_id), "status": row["status"], "next_step": row["next_step"]}})
                _tracker("update", d, "--id", str(row_id), "--set", "status=Skipped",
                         "--set", "next_step=removed in the dashboard")
                reset()
        _drop(jobs, "skipped: removed in the dashboard", d)


def restore(job):
    """Undo remove() for a job Claude had started. False if there's nothing to undo."""
    d = folder()
    old = store.get("removed_rows", {}).get(job["id"])
    if not d or not old or not info.get(job["id"], {}).get("removed"):
        return False
    with _lock:
        _tracker("update", d, "--id", old["row"], "--set", f"status={old['status']}", "--set", f"next_step={old['next_step']}")
        reset()
    return True


# ---------- tracker.xlsx ----------

def _need_folder():
    d = folder()
    if not d:
        raise BridgeError("Connect your job-search folder in the sidebar first.")
    return d


def _tracker(command, d, *args):
    try:
        r = subprocess.run([sys.executable, str(TRACKER), command, str(d / "tracker.xlsx"), *args],
                           capture_output=True, text=True, encoding="utf-8", timeout=75,
                           env={**os.environ, "PYTHONUTF8": "1"})
        reply = json.loads(r.stdout)
    except (subprocess.TimeoutExpired, ValueError) as e:
        raise BridgeError("Couldn't use tracker.xlsx. Try again in a moment.") from e
    if not reply.get("ok"):
        raise BridgeError(reply.get("error", "tracker.xlsx couldn't be updated."))
    return reply


def mark_submitted(job):
    """Record in the tracker that you submitted this, so Claude never applies to it again."""
    d = folder()
    if not d:
        return
    with _lock:
        _record(job, d, info.get(job["id"], {}).get("tracker_id"))
        reset()
        dequeue(job, "submitted")


def _record(job, d, known=None):
    """Give a job a Submitted row. A row already past that point (Interviewing...) is left alone."""
    if known:
        rows = _tracker("find", d, "--id", known)["rows"]
        row = rows[0] if rows else None
    else:
        row = None
    if not row:
        # A leading "=" would become an Excel formula; listings come from public lists.
        safe = lambda s: s.lstrip("=+-@ ")
        sets = {"company": safe(job["company"]), "role": safe(job["title"]), "status": "Submitted",
                "location": safe("; ".join(job["locations"][:3])), "posting_url": _posting_url(job),
                "notes": "Marked as submitted in the dashboard"}
        if len(job["terms"]) == 1 and re.search(r"\d{4}", job["terms"][0]):
            sets["term"] = job["terms"][0]
        row = _tracker("add", d, *(a for k, v in sets.items() for a in ("--set", f"{k}={v}")))["row"]
    if _status(row["status"]) not in SENT:
        _tracker("update", d, "--id", str(row["id"]), "--set", "status=Submitted", "--set", "next_step=")


def files_folder(job):
    """The folder with the tailored resume Claude made for this job, or None."""
    d, name = folder(), info.get(job["id"], {}).get("folder")
    if not d or not name:
        return None
    path = (d / name).resolve()
    return path if path.is_dir() and path.is_relative_to(d.resolve()) else None


def tailored_resume(job):
    """The resume Claude made for this job. If it only left the LaTeX, the PDF is built next to it."""
    d = files_folder(job)
    if not d:
        raise BridgeError("Claude hasn't made a resume for this job.")
    made = [p for p in d.iterdir() if p.suffix.lower() in (".pdf", ".docx") and "resume" in p.name.lower()]
    if made:
        return max(made, key=lambda p: (p.suffix.lower() == ".pdf", p.stat().st_mtime))
    tex = d / "resume-src" / "main.tex"
    if not tex.is_file():
        tex = next((p for p in sorted((d / "resume-src").glob("*.tex")) if "\\documentclass" in p.read_text("utf-8", "replace")), None)
    if not tex:
        raise BridgeError("There's no tailored resume in this job's folder.")
    if not get_tectonic.installed():
        raise BridgeError("The resume PDF maker isn't installed yet. Close the dashboard and start run.bat again.")
    zipped = next(iter(d.glob("*_Resume_*_Overleaf.zip")), None)  # Claude's own naming
    out = d / ((zipped.stem.removesuffix("_Overleaf") if zipped else "Resume") + ".pdf")
    with _building:
        if not out.is_file():
            try:
                r = subprocess.run([sys.executable, str(BUILD_RESUME), str(tex), "--out", str(out)], capture_output=True,
                                   text=True, encoding="utf-8", timeout=150, env={**get_tectonic.env(), "PYTHONUTF8": "1"})
            except subprocess.TimeoutExpired as e:
                raise BridgeError("Making the PDF took too long. Try again.") from e
            if not out.is_file():
                logging.warning("resume build failed: %s", (r.stdout + r.stderr)[-1500:])
                raise BridgeError("This resume couldn't be turned into a PDF. Its LaTeX is in the job's folder.")
    return out


def posting_url(job):
    return _posting_url(job) if folder() else job["url"]


def _posting_url(job):
    """The link Claude knows the job by: its jobs.txt line, else the listing's own."""
    keys = _keys_for(job)
    return next((_url(l) for l in _read_lines(folder()) if _line_key(l) in keys), job["url"])


# ---------- sync ----------

def _signature(d):
    def stamp(name):
        try:
            s = (d / name).stat()
            return s.st_mtime_ns, s.st_size
        except OSError:
            return None
    return str(d), stamp("jobs.txt"), stamp("tracker.xlsx")


def sync():
    """Bring the dashboard in line with the folder. Cheap when nothing changed.
    Returns True if anything was updated."""
    global _seen, version, problem
    if not _lock.acquire(blocking=False):  # another request is already syncing
        return False
    try:
        d = folder()
        if not d:
            changed = bool(info)
            info.clear()
            problem = ""
            _seen = None  # so the folder is read again if it comes back unchanged
            version += changed
            return changed
        now = _signature(d)
        if now == _seen:
            return False
        try:
            rows = _tracker("find", d)["rows"] if (d / "tracker.xlsx").exists() else []
            top, done = _split(_read_lines(d))
        except (BridgeError, OSError, UnicodeDecodeError) as e:
            problem = f"Couldn't read your job-search folder: {e}"
            return False
        problem = ""
        _seen = now
        version += 1
        try:
            bad, sweep, unrecorded = _apply(rows, top, done, str(d))
            if bad:
                problem = f"Skipped {len(bad)} unreadable {'entry' if len(bad) == 1 else 'entries'}, such as {bad[0]}"
            if now[1] or now[2]:  # never start files in a folder that has neither: it may be the wrong one
                _protect(d, sweep, unrecorded)
        except BridgeError as e:
            problem = str(e)
        except Exception as e:  # one odd file must not take the whole dashboard down
            logging.getLogger(__name__).exception("sync failed")
            problem = f"Couldn't make sense of your job-search folder ({type(e).__name__})."
        return True
    finally:
        _lock.release()


def _protect(d, sweep, unrecorded):
    """Keep Claude away from jobs you hid or already applied to: move their lines below "# done",
    and give applications the tracker doesn't know about a row."""
    if sweep:
        top, done = _split(_read_lines(d))
        moved = [_noted(l, sweep[l]) for l in top if l in sweep]
        if moved:
            _write(d, [l for l in top if l not in sweep], moved + done)
            reset()
    if unrecorded:
        jobs = {j["id"]: j for j in store.load_jobs()}
        for i in unrecorded:
            _record(jobs[i], d)
            reset()


def _status(value):
    """The tracker's own spelling of a status, however it was typed."""
    return canonical_status(value) or str(value or "")


def _apply(rows, top, done, where):
    """Update statuses from the files. Returns (entries that couldn't be read,
    {jobs.txt line to move below "# done": why}, applied jobs missing from the tracker)."""
    with store.db() as con:
        jobs = {r["id"]: dict(r) for r in con.execute("SELECT id, company, title, status, url FROM jobs")}
    aliases = store.get("aliases", {})
    by_key = {_key(i): i for i in jobs}
    for k, i in aliases.items():
        if i in jobs:
            by_key.setdefault(k, i)
    by_name = {}
    for i, j in jobs.items():
        by_name.setdefault(sources._same(j), []).append(i)
    new, want, notes, bad, line_job, learned = [], {}, {}, [], {}, {}

    def find(url, company, title, add, **extra):
        """The dashboard's id for a posting, adding the posting if it's unknown."""
        key = _key(sources.job_id(url)) if url else None
        if key in by_key:
            return by_key[key]
        named = by_name.get(sources._same({"company": company, "title": title}), []) if company and title else []
        # Companies reuse titles, so a shared name only counts if the links don't say otherwise.
        same = [i for i in named if same_posting(jobs[i]["url"], url)]
        if len(same) == 1:
            if key:  # remember this link, so Remove and Hide can find the job's line
                by_key[key] = learned[key] = same[0]
            return same[0]
        if not add or not (url or company):
            return None
        host = urlsplit(url).hostname if url else ""
        j = sources.job("tracker", url or f"tracker://{company}/{title}", company or host, title or "Internship",
                        posted=extra.pop("posted", None) or time.time(), **extra)
        new.append(j)
        by_key[_key(j["id"])] = j["id"]
        jobs[j["id"]] = {"status": "", "url": j["url"]}
        return j["id"]

    for line in top:
        try:
            if not _url(line):
                continue
            note = line.split(_url(line), 1)[1].partition("#")[2]
            parts = [p.strip() for p in note.split("|")]
            if len(parts) < 2 or re.match(r"(picked|held|posted|skipped)\b", parts[0]):
                parts = ["", ""]
            place = parts[2] if len(parts) > 2 and not re.match(r"(posted|fame|picked|held)\b", parts[2]) else ""
            when = re.search(r"posted (\d{4}-\d\d-\d\d)", note)
            i = find(_url(line), parts[0], parts[1], True, locations=[place], posted=_date(when[1]) if when else None)
        except (ValueError, TypeError, AttributeError):
            bad.append(f"this line in jobs.txt: {line.strip()[:80]}")
            continue
        want[i], notes[i] = "queued", {"label": "Waiting for Claude"}
        line_job[line] = i
    for line in done:
        try:
            why = re.search(r"\b(?:skipped: .*|not in the U\.S\.)", line)
            i = find(_url(line), "", "", False) if _url(line) and why else None
        except (ValueError, TypeError, AttributeError):
            continue  # finished anyway
        if i and i not in want:
            notes[i] = {"label": "Passed over", "next_step": why[0].removeprefix("skipped: ")}
    ranks, removed = {}, store.get("removed_rows", {})
    for r in rows:
        try:
            r = {k: "" if v is None else str(v).strip() for k, v in r.items()}
            status = _status(r["status"])
            i = find(r["posting_url"], r["company"], r["role"], status != "Skipped", locations=[r["location"]],
                     terms=[r["term"]], posted=_date(r["date_added"]))
        except (ValueError, TypeError, AttributeError, KeyError):
            bad.append(f"tracker row {r.get('id') or '?'}")
            continue
        rank = 2 if status in SENT else 1 if status in YOUR_TURN else 0
        if not i or rank < ranks.get(i, 0):  # a later Skipped row can't undo an application
            continue
        ranks[i] = rank
        notes[i] = {"label": status, "next_step": r["next_step"], "tracker_id": r["id"], "folder": r["folder"],
                    "since": r["status_updated"][:10], "your_turn": status in YOUR_TURN,
                    "removed": status == "Skipped" and (o := removed.get(i, {})).get("row") == r["id"]
                    and o.get("folder") == where}
        want[i] = ("", "queued", "applied")[rank]

    updates, final = [], {}
    for i, j in jobs.items():
        have = final[i] = j["status"]
        if i in want:
            target = want[i]
            if have == "hidden" and target != "applied" or have == "saved" and not target:
                continue
            # You marked it applied: only a row saying it's still unsent can change that.
            if have == "applied" and ("tracker_id" not in notes[i] or not target):
                continue
        elif have == "queued":  # its line is gone or below "# done", and it was never applied to
            target = ""
        else:
            continue
        if target != have:
            updates.append((target, i))
            final[i] = target
    store.add_tracked(new)
    with store.db() as con:
        con.executemany("UPDATE jobs SET status=? WHERE id=?", updates)
    if learned:
        store.put("aliases", {**aliases, **learned})
    info.clear()
    info.update(notes)

    why = {"hidden": "skipped: hidden in the dashboard", "applied": "submitted"}
    sweep = {line: why[final[i]] for line, i in line_job.items() if final[i] in why}
    # A row that existed and is gone was deleted on purpose, so it isn't written again.
    had = store.get("had_rows", {})
    before = set(had.get(where, []))
    tracked = {i for i, n in notes.items() if "tracker_id" in n}
    if tracked - before:
        store.put("had_rows", {**had, where: sorted(before | tracked)})
    return bad, sweep, [i for i, s in final.items() if s == "applied" and i not in tracked | before]


def _date(v):
    try:
        return sources._iso(str(v)[:10])
    except ValueError:
        return None
