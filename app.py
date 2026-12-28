"""Internship dashboard: run `python app.py`, then open http://127.0.0.1:5000"""
import os
import re
import socket
import subprocess
import sys
import threading
import time
from collections import Counter
from urllib.parse import quote_plus, urlsplit

import requests
from flask import Flask, jsonify, request, send_file

import autofill
import bridge
import browser
import matcher
import places
import resume
import sources
import store

PORT = int(os.environ.get("PORT", 5000))
REFRESH_AFTER = 3600      # don't re-download listings more than hourly
TABS_AT_ONCE = 20
DESCRIBE_PER_SCAN = 300   # best candidates that get their full description read

app = Flask(__name__, static_folder="static", static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024
app.json.sort_keys = False

_scan_lock = threading.Lock()
_cache_lock = threading.Lock()
_cache = None
_scores = ("", {})
scan = {"running": False, "message": "", "errors": []}


@app.before_request
def local_only():
    """The resume is private: refuse other websites reaching in through the browser."""
    if urlsplit("//" + request.host).hostname not in ("127.0.0.1", "localhost"):
        return jsonify(error="Local access only."), 403
    origin = request.headers.get("Origin")
    if request.method != "GET" and origin and urlsplit(origin).netloc != request.host:
        return jsonify(error="Cross-site request blocked."), 403


@app.errorhandler(413)
def too_big(_):
    return jsonify(error="That file is over 10 MB."), 413


# ---------- profile and matches ----------

def get_profile():
    saved = store.get("resume")
    return resume.build_profile(saved) if saved else None


def invalidate():
    global _cache
    with _cache_lock:
        _cache = None


_SCORED_ON = ("title", "description", "category", "degrees", "terms", "locations", "company")


def _score_all(jobs, profile):
    """Score every job, reusing the last result for those that haven't changed (scoring is the slow part)."""
    global _scores
    who = repr(sorted(profile.items()))
    old = _scores[1] if _scores[0] == who else {}
    new = {}
    for j in jobs:
        key = hash(tuple(str(j[k]) for k in _SCORED_ON))
        kept = old.get(j["id"])
        new[j["id"]] = kept if kept and kept[0] == key else (key, {**matcher.score(j, profile), "countries": places.countries(j["locations"])})
    _scores = (who, new)
    return [{**j, **new[j["id"]][1]} for j in jobs]


def matches():
    global _cache
    if bridge.sync():
        invalidate()
    with _cache_lock:
        if _cache is None:
            profile = get_profile()
            _cache = _score_all(store.load_jobs(), profile) if profile else []
        return _cache


_CITY = {"san francisco": "sf", "sf": "san francisco", "new york": "nyc", "nyc": "new york",
         "new york city": "nyc"}
_LA = [r"\blos angeles\b", r"^\s*la\s*(?:$|,\s*ca\b)"]  # "LA" alone is the city; "Baton Rouge, LA" isn't


def in_country(j, want):
    """Listings that don't say where they are stay in: "Remote" may well be yours."""
    return not want or not j["countries"] or want in j["countries"]


def location_filter(query):
    """'California, NYC, remote' -> predicate; any one place is enough."""
    tests = []
    for want in filter(None, (w.strip().lower() for w in query.split(","))):
        if want.upper() in places.STATES.values():
            tests.append(rf"(?:^|,\s*){want}(?=\s*(?:$|[,;()\d]))")
            tests += _LA if want == "la" else []
            continue
        if want == "los angeles":
            tests += _LA
            continue
        tests.append(rf"\b{re.escape(want)}")
        if want in _CITY:
            tests.append(rf"\b{_CITY[want]}\b")
        if want.replace(" ", "_") in places.STATES:
            tests.append(rf",\s*{places.STATES[want.replace(' ', '_')]}\b")
    rx = re.compile("|".join(tests), re.I) if tests else None
    return lambda j: rx is None or any(rx.search(l) for l in j["locations"])


# ---------- scanning ----------

def enabled_sources():
    """Your choice, plus any on-by-default source added to the app since you made it."""
    saved = store.get("sources")
    if saved is None:
        return sources.DEFAULT_SOURCES
    known = store.get("sources_known", ["simplify", "greenhouse", "vansh", "jobicy", "arbeitnow"])
    return saved + [s for s in sources.DEFAULT_SOURCES if s not in known]


def run_scan(force):
    try:
        scan["errors"] = []
        enabled = enabled_sources()
        last = store.get("last_fetch", {"at": 0, "sources": []})
        fresh = time.time() - last["at"] < REFRESH_AFTER and set(enabled) <= set(last["sources"])
        if force or not fresh:
            fetch_listings(enabled)
        describe_best()
        store.put("last_scan", time.time())
        scan["message"] = "Done"
    except Exception as e:
        app.logger.exception("scan failed")
        scan["errors"].append(f"Scan stopped early: {type(e).__name__}: {e}")
        scan["message"] = "Failed"
    finally:
        bridge.reset()  # new listings may match postings in the job-search folder
        invalidate()
        scan["running"] = False
        _scan_lock.release()


def fetch_listings(enabled):
    fetched, failed_boards, ok = {}, {}, []
    stored = store.load_jobs()  # companies already known, in case a list is down today
    # The ones that build on other listings go last.
    for name in sorted((s for s in sources.SOURCES if s in enabled), key=lambda s: s in sources.NEED_STORED):
        label, fetch = sources.SOURCES[name]
        scan["message"] = f"Fetching {label}…"
        try:
            fetched[name], failed_boards[name] = fetch(
                [j for js in fetched.values() for j in js] + (stored if name in sources.NEED_STORED else []))
            ok.append(name)
        except Exception as e:  # one broken source must not sink the rest
            app.logger.warning("%s failed: %r", name, e)
            scan["errors"].append(f"{label} couldn't be reached ({type(e).__name__}); showing its earlier listings.")
    scan["message"] = "Saving listings…"
    for name, jobs in sources.dedupe(fetched).items():
        store.replace_listings(name, jobs, failed_boards[name])
    for name in sources.SOURCES:
        if name not in enabled:
            store.replace_listings(name, [])
    if ok:
        store.put("last_fetch", {"at": time.time(), "sources": ok})
    invalidate()


def describe_best():
    if not get_profile():
        return
    everything, country = matches(), store.get("country", places.US)
    todo = [j for j in everything if sources.can_describe(j) and j["desc_state"] in ("", "error") and j["degree_ok"] and j["status"] != "hidden"
            and in_country(j, country)]
    todo.sort(key=lambda j: (-j["score"], -j["posted"]))
    # Workday is slow to read, so it gets its own quota instead of crowding out the rest.
    workday = [j for j in todo if ".myworkdayjobs.com/" in j["url"]][:sources.WORKDAY_PER_SCAN]
    todo = [j for j in todo if ".myworkdayjobs.com/" not in j["url"]][:DESCRIBE_PER_SCAN] + workday

    def progress(n):
        scan["message"] = f"Reading full descriptions: {n} of {len(todo)}"

    progress(0)
    store.set_descriptions(list(
        sources.describe(todo, progress, known={j["id"] for j in everything})))


def start_scan(force=False):
    if not _scan_lock.acquire(blocking=False):
        return False
    scan.update(running=True, message="Starting…")
    threading.Thread(target=run_scan, args=(force,), daemon=True).start()
    return True


def auto_scan():
    """Scan at startup and then hourly, so the newest listings are there when you look."""
    tried = 0
    while True:
        time.sleep(5)
        try:
            last = max(tried, store.get("last_fetch", {"at": 0})["at"])
            if time.time() - last >= REFRESH_AFTER and store.get("auto_scan", True) and store.get("resume"):
                tried = time.time()
                start_scan()
        except Exception:
            app.logger.exception("automatic scan failed to start")
        time.sleep(25)


# ---------- routes ----------

@app.get("/")
def index():
    return app.send_static_file("index.html")


@app.get("/api/state")
def state():
    if bridge.sync():
        invalidate()
    folder = bridge.folder()
    profile = get_profile()
    links = []
    if profile:
        role = matcher.FAMILIES[profile["top_roles"][0]].split(" / ")[0] if profile["top_roles"] else ""
        q = quote_plus(f"{role} internship".strip())
        links = [["LinkedIn", f"https://www.linkedin.com/jobs/search/?keywords={q}"],
                 ["Indeed", f"https://www.indeed.com/jobs?q={q}"],
                 ["Handshake", "https://app.joinhandshake.com/"]]
        profile.pop("affinity")
    enabled = enabled_sources()
    apply = {"folder": str(folder) if folder else "", "version": bridge.version, "problem": bridge.problem,
             "can_autofill": bool(autofill.claude()), "autofilling": autofill.running(),
             "browser": (browser.find() or [""])[0], "tabs_at_once": TABS_AT_ONCE,
             "hint": bridge.profile_hint(folder) if folder else ""}
    return jsonify(boot=BOOT, profile=profile, scan=scan, apply=apply, last_scan=store.get("last_scan"), links=links,
                   auto_scan=store.get("auto_scan", True),
                   families=matcher.FAMILIES, skills=sorted(matcher.SKILLS, key=str.lower),
                   sources=[{"id": k, "label": v[0], "on": k in enabled, "home": sources.HOMES.get(k)} for k, v in sources.SOURCES.items()])


@app.post("/api/resume")
def upload():
    f = request.files.get("file")
    try:
        if f and f.filename:
            name, data = f.filename, f.read()
        else:
            name, data = "pasted-resume.txt", (request.form.get("text") or "").encode()
        text = resume.extract_text(name, data)
    except resume.ResumeError as e:
        return jsonify(error=str(e)), 400
    folder = store.DATA / "resumes"
    folder.mkdir(parents=True, exist_ok=True)
    stem, ext = name.replace("\\", "/").split("/")[-1].rsplit(".", 1)
    safe = re.sub(r"[^\w-]+", "_", stem)[:60] + "." + ext.lower()
    path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}_{safe}"
    path.write_bytes(data)
    old = store.get("resume") or {}
    store.put("resume", {"filename": name, "path": path.name, "text": text, "saved_at": time.time(),
                         **{k: old[k] for k in ("added", "removed", "roles", "degree") if k in old}})
    invalidate()
    start_scan()
    return jsonify(ok=True)


@app.get("/api/resume/file")
def resume_file():
    saved = store.get("resume")
    path = store.DATA / "resumes" / saved["path"] if saved else None
    if not path or not path.exists():
        return jsonify(error="No saved resume."), 404
    return send_file(path.resolve(), as_attachment=True, download_name=saved["filename"])


@app.patch("/api/profile")
def edit_profile():
    saved, body = store.get("resume"), request.get_json()
    if not saved:
        return jsonify(error="Upload a resume first."), 400
    added, removed = set(saved.get("added", [])), set(saved.get("removed", []))
    if (s := body.get("add_skill")) in matcher.SKILLS:
        added.add(s); removed.discard(s)
    if (s := body.get("remove_skill")) in matcher.SKILLS:
        removed.add(s); added.discard(s)
    saved.update(added=sorted(added), removed=sorted(removed))
    if "roles" in body:
        saved["roles"] = [r for r in body["roles"] if r in matcher.FAMILIES]
    if body.get("degree") in ("Associate's", "Bachelor's", "Master's", "MBA", "PhD"):
        saved["degree"] = body["degree"]
    store.put("resume", saved)
    invalidate()
    return jsonify(ok=True)


@app.put("/api/sources")
def set_sources():
    store.put("sources_known", list(sources.SOURCES))
    store.put("sources", [s for s in request.get_json()["sources"] if s in sources.SOURCES])
    return jsonify(ok=True)


@app.put("/api/settings")
def set_settings():
    body = request.get_json()
    if isinstance(body.get("country"), str):
        store.put("country", body["country"])
    if isinstance(body.get("auto_scan"), bool):
        store.put("auto_scan", body["auto_scan"])
    return jsonify(ok=True)


@app.put("/api/folder")
def set_folder():
    try:
        bridge.set_folder(str(request.get_json().get("path", "")))
    except bridge.BridgeError as e:
        return jsonify(error=str(e)), 400
    return jsonify(ok=True)


@app.post("/api/folder/pick")
def pick_folder():
    try:
        path = bridge.pick_folder()
        if path:
            bridge.set_folder(path)
    except bridge.BridgeError as e:
        return jsonify(error=str(e)), 400
    return jsonify(chosen=bool(path))


@app.post("/api/scan")
def scan_now():
    if not store.get("resume"):
        return jsonify(error="Upload a resume first."), 400
    return jsonify(started=start_scan(force=True))


@app.get("/api/jobs")
def list_jobs():
    a = request.args
    everything = matches()
    tab = a.get("tab", "matches")
    text = a.get("q", "").lower().split()
    here = location_filter(a.get("location", ""))
    term, role = a.get("term", ""), a.get("role", "")
    low = a.get("min", 0, type=int)
    closed = a.get("closed") == "1"
    now, days = time.time(), a.get("days", 0, type=int)
    country = store.get("country", places.US)
    anywhere = [j for j in everything if j["active"] and j["desc_state"] != "gone"]
    open_ = [j for j in anywhere if in_country(j, country)]
    found = Counter(c for j in anywhere for c in j["countries"])

    def keep(j):
        if tab == "matches":
            if not in_country(j, country) or days and j["posted"] < now - days * 86400:
                return False
            if j["status"] or j["score"] < low or not j["active"] or (j["desc_state"] == "gone" and not closed):
                return False
        elif j["status"] != tab:
            return False
        hay = f"{j['company']} {j['title']} {' '.join(j['matched'])}".lower()
        return (all(w in hay for w in text) and here(j) and (not role or role in j["families"])
                and (not term or any(term == t or term.split()[0] == t for t in j["terms"])))

    rows = [j for j in everything if keep(j)]
    newest = a.get("sort") == "new"
    rows.sort(key=lambda j: (-j["posted"], -j["score"]) if newest else (-j["score"], -j["posted"]))
    if tab == "queued":  # what needs you comes first
        rows.sort(key=lambda j: not bridge.info.get(j["id"], {}).get("your_turn"))
    queued = [j for j in everything if j["status"] == "queued"]
    your_turn = sum(bool(bridge.info.get(j["id"], {}).get("your_turn")) for j in queued)
    start = max(0, a.get("offset", 0, type=int))
    terms = {t for j in open_ for t in j["terms"] if re.fullmatch(r"\w+ \d{4}", t) and not sources.term_over(t)}
    order = {"Winter": 0, "Spring": 1, "Summer": 2, "Fall": 3}
    n = min(TABS_AT_ONCE, len(queued) - your_turn)
    return jsonify(
        total=len(rows), ask=autofill.suggested(n, bridge.share_resume(bridge.folder(), store.get("resume"))) if n and tab == "queued" else "",
        jobs=[{**{k: v for k, v in j.items() if k != "description"}, "has_description": bool(j["description"]),
               "apply": bridge.info.get(j["id"])}
              for j in rows[start:start + 50]],
        terms=sorted(terms, key=lambda t: (t.split()[1], order.get(t.split()[0], 9))),
        country=country, countries=sorted({*found, *filter(None, [country])}, key=lambda c: (c != places.US, c == places.OTHER, -found[c], c)),
        counts={"open": len(open_), "strong": sum(j["score"] >= 70 for j in open_),
                "day": sum(j["posted"] >= now - 86400 for j in open_), "week": sum(j["posted"] >= now - 7 * 86400 for j in open_),
                **{s: sum(j["status"] == s for j in everything) for s in ("saved", "queued", "applied", "hidden")},
                "your_turn": your_turn, "waiting": len(queued) - your_turn})


@app.get("/api/jobs/description")
def description():
    j = next((j for j in matches() if j["id"] == request.args.get("id")), None)
    return jsonify(text=j["description"]) if j else (jsonify(error="Not found."), 404)


@app.post("/api/open")
def open_forms():
    """Open one job's form ({"id": ...}), or every queued job Claude hasn't started ({"queue": true})."""
    body = request.get_json()
    if body.get("queue"):
        jobs = [j for j in matches() if j["status"] == "queued"
                and not bridge.info.get(j["id"], {}).get("tracker_id")]
        jobs.sort(key=lambda j: (-j["score"], -j["posted"]))  # the order shown in the Queue tab
        jobs = jobs[:TABS_AT_ONCE]
    else:
        jobs = [j for j in matches() if j["id"] == body.get("id")]
    urls = [browser.form_url(bridge.posting_url(j)) for j in jobs]
    urls = [u for u in urls if u.startswith(("http://", "https://"))]
    if not urls:
        return jsonify(error="There's no form to open."), 404
    browser.open_tabs(urls, new_window=bool(body.get("queue")))
    return jsonify(opened=len(urls))


@app.post("/api/queue/clear")
def clear_queue():
    jobs = [j for j in matches() if j["status"] == "queued"]
    try:
        bridge.remove(jobs)
    except bridge.BridgeError as e:
        bridge.reset()
        return jsonify(error=str(e)), 409
    for j in jobs:
        store.set_status(j["id"], "")
    bridge.reset()  # anything submitted meanwhile goes to Applied
    invalidate()
    return jsonify(removed=len(jobs))


@app.post("/api/autofill")
def start_autofill():
    """Open Claude Code with the request exactly as you wrote it on the page."""
    text = str(request.get_json().get("text", "")).strip()
    folder = bridge.folder()
    if not folder:
        return jsonify(error="Connect your job-search folder first."), 400
    if not text or text.startswith("-") or len(text) > 2000:
        return jsonify(error="Write what Claude should do."), 400
    if not autofill.claude():
        return jsonify(error="Claude Code isn't installed on this computer."), 400
    if autofill.running():
        return jsonify(error="Claude's window is already open. Close it to start another."), 409
    if not autofill.start(folder, text):
        return jsonify(error="Claude's window didn't start. Try again."), 500
    return jsonify(ok=True)


@app.post("/api/queue/delete")
def delete_unfinished():
    """Give up on applications Claude started: one, or all of them. They won't come back to Matches."""
    only = request.get_json().get("id")
    jobs = [j for j in matches() if j["status"] == "queued" and bridge.info.get(j["id"], {}).get("your_turn")
            and only in (None, j["id"])]
    if not jobs:
        return jsonify(error="That application isn't waiting for you any more."), 404
    try:
        bridge.remove(jobs)
    except bridge.BridgeError as e:
        bridge.reset()
        return jsonify(error=str(e)), 409
    for j in jobs:
        store.set_status(j["id"], "hidden")
    bridge.reset()  # anything submitted meanwhile goes to Applied
    invalidate()
    return jsonify(deleted=len(jobs))


@app.route("/api/jobs/resume", methods=["GET", "POST"])
def tailored_resume():
    """POST makes sure the tailored resume exists (building the PDF can take a moment); GET shows it."""
    job_id = request.args.get("id")
    j = next((j for j in matches() if j["id"] == job_id), None)
    if not j:
        return jsonify(error="Not found."), 404
    try:
        path = bridge.tailored_resume(j)
    except (bridge.BridgeError, OSError) as e:
        return jsonify(error=str(e)), 404
    if request.method == "POST":
        return jsonify(name=path.name)
    return send_file(path, download_name=path.name, as_attachment=path.suffix.lower() != ".pdf", max_age=0)


@app.post("/api/files")
def open_files():
    j = next((j for j in matches() if j["id"] == request.get_json().get("id")), None)
    path = bridge.files_folder(j) if j else None
    if not path:
        return jsonify(error="Claude hasn't made files for this job."), 404
    os.startfile(path)
    return jsonify(ok=True)


def put_in_queue(j):
    if not bridge.info.get(j["id"], {}).get("tracker_id"):
        bridge.enqueue(j)
    elif not bridge.restore(j):
        raise bridge.BridgeError("This job is already in your tracker.")


@app.post("/api/queue/add")
def add_by_link():
    """Queue any application by its address. The names are optional: the page is read for them."""
    body = request.get_json()
    url, company, title = (str(body.get(k) or "").strip() for k in ("url", "company", "title"))
    company, title = (" ".join(x.split())[:200] for x in (company, title))
    if url and not re.match(r"[a-z][a-z0-9+.-]*:", url, re.I):
        url = "https://" + url
    try:
        host = (urlsplit(url).hostname or "") if re.match(r"https?://\S+$", url, re.I) else ""
        sources.job_id(url)
    except ValueError:
        host = ""
    if "." not in host:
        return jsonify(error="That doesn't look like a web address. Copy the whole link from your browser."), 400
    if not store.get("resume"):
        return jsonify(error="Upload a resume first."), 400
    if not bridge.folder():
        return jsonify(error="Connect your job-search folder in the sidebar first."), 409
    j, read = bridge.same_link(url, matches()), True
    if j and j["status"] == "applied":
        return jsonify(error=f"You've already applied to this one: {j['title']} at {j['company']}."), 409
    try:
        if j and j["status"] == "queued":
            store.rename(j["id"], company, title)
        else:
            if not j:
                found = sources.look_up(url)
                read = bool(found.get("title") or title)
                j = sources.job("tracker", url, company or found.get("company") or host.removeprefix("www."),
                                title or found.get("title") or "Internship", found.get("locations", ()),
                                posted=time.time(), description=found.get("description", ""))
                store.add_tracked([j])
            put_in_queue(j)
            store.set_status(j["id"], "queued")
    except bridge.BridgeError as e:
        return jsonify(error=str(e)), 409
    invalidate()
    j = next((x for x in matches() if x["id"] == j["id"]), j)
    return jsonify(company=j["company"], title=j["title"], read=read)


@app.post("/api/jobs/status")
def status():
    body = request.get_json()
    new = body.get("status")
    if new not in ("", "saved", "queued", "applied", "hidden"):
        return jsonify(error="Unknown status."), 400
    j = next((j for j in matches() if j["id"] == body.get("id")), None)
    if not j:
        return jsonify(error="Not found."), 404
    tracked = bridge.info.get(j["id"], {}).get("tracker_id")
    try:
        # The files change first, so a failure leaves the dashboard as it was.
        if new == "queued":
            put_in_queue(j)
        elif new == "applied":
            bridge.mark_submitted(j)
        elif j["status"] == "queued" and not new:
            bridge.remove([j])
        elif j["status"] == "queued" or new == "hidden":
            bridge.dequeue(j, "skipped: removed in the dashboard")
    except bridge.BridgeError as e:
        return jsonify(error=str(e)), 409
    store.set_status(j["id"], new)
    if tracked:
        bridge.reset()  # let the tracker decide where an un-hidden job belongs
    invalidate()
    return jsonify(ok=True)


# ---------- starting, restarting and stopping ----------
# `python app.py` is a small supervisor that runs the real server as a child process and
# starts it again when it exits with RESTART.

RESTART = 42
BOOT = time.time()


def _exit(code):
    time.sleep(0.3)  # let the reply reach the browser
    with bridge._lock:  # never stop halfway through writing jobs.txt or the tracker
        os._exit(code)


@app.post("/api/shutdown")
def shutdown():
    restart = bool((request.get_json(silent=True) or {}).get("restart"))
    threading.Thread(target=_exit, args=(RESTART if restart else 0,)).start()
    return jsonify(ok=True)


def port_busy():
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def wait_for_port(busy, seconds, child=None):
    end = time.time() + seconds
    while time.time() < end and not (child and child.poll() is not None):
        if port_busy() == busy:
            return True
        time.sleep(0.2)
    return False


def replace_running_copy():
    """Windows lets two servers share a port, and the older one keeps answering. So if a
    dashboard is already running, stop it first. True if the port is free."""
    if not port_busy():
        return True
    base = f"http://127.0.0.1:{PORT}"
    try:
        # Only dashboards that report "boot" can be stopped this way; leave other programs alone.
        if "boot" not in requests.get(base + "/api/state", timeout=30).json():
            return False
        print("  Closing the copy that was already running...")
        requests.post(base + "/api/shutdown", json={}, timeout=10).raise_for_status()
    except (requests.RequestException, ValueError):
        return False
    return wait_for_port(False, 90)


def pause():
    try:
        input("  Press Enter to close this window. ")
    except EOFError:
        pass


def supervise():
    if not replace_running_copy():
        print(f"\n  Port {PORT} is in use by an older dashboard or another program."
              "\n  Close its window first, then start this again.\n")
        pause()
        return 1
    print(f"\n  Internship dashboard: http://127.0.0.1:{PORT}"
          "\n  Use Restart or Shut down on the page, or press Ctrl+C here.\n")
    open_page = os.environ.get("OPEN_BROWSER") == "1"
    while True:
        child = subprocess.Popen([sys.executable, os.path.abspath(__file__)],
                                 env={**os.environ, "DASHBOARD_SERVE": "1"})
        try:
            if open_page and wait_for_port(True, 60, child):
                browser.open_tabs([f"http://127.0.0.1:{PORT}"])
            open_page = False  # after a restart the open page reloads itself
            code = child.wait()
        except KeyboardInterrupt:
            child.wait()
            return 0
        if code == RESTART:
            print("  Restarting...")
            continue
        if code:
            print(f"\n  The dashboard stopped unexpectedly (code {code}). See the message above.")
            pause()
        return code


if __name__ == "__main__":
    if os.environ.get("DASHBOARD_SERVE") == "1":
        threading.Thread(target=auto_scan, daemon=True).start()
        app.run("127.0.0.1", PORT, threaded=True)
    else:
        raise SystemExit(supervise())
