"""Fetches internship listings from public feeds, and descriptions from hiring platforms.

LinkedIn, Indeed, Glassdoor and Handshake are deliberately absent: they forbid or block
scraping. The dashboard links to a ready-made search on those instead.
"""
import html
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, unquote, urlsplit

import requests

AGENT = "internship-dashboard/1.0 (personal use)"
WORKERS = 8
WORKDAY_PER_SCAN = 60   # Workday rate-limits across all employers, so go gently
WORKDAY_DELAY = 1.0
INTERN = re.compile(r"\b(?:intern|interns|internship|internships|co-?op|summer analyst|"
                    r"working student|werkstudent\w*|praktikant\w*|praktikum)\b", re.I)


class NotFound(Exception):
    pass


def get(url, tries=2, text=False, timeout=(10, 45), **params):
    """GET with one retry. A missing page raises NotFound; other failures raise."""
    for attempt in range(tries):
        try:
            r = requests.get(url, params=params or None, headers={"User-Agent": AGENT}, timeout=timeout)
            if r.status_code in (404, 410):
                raise NotFound(url)
            r.raise_for_status()
            return r.text if text else r.json()
        except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as e:
            code = getattr(getattr(e, "response", None), "status_code", None)
            if attempt == tries - 1 or (code and code != 429 and code < 500):
                raise
            time.sleep(2)


def to_text(markup):
    if "<" not in markup:  # Greenhouse escapes its HTML
        markup = html.unescape(markup)
    markup = re.sub(r"(?is)<(script|style).*?</\1>", " ", markup)
    markup = re.sub(r"(?i)<(?:br|/p|/li|/h\d|/div|/tr)[^>]*>", "\n", markup)
    text = html.unescape(re.sub(r"<[^>]+>", " ", markup)).replace("\u00a0", " ")
    return re.sub(r"\s*\n\s*", "\n", re.sub(r"[ \t]+", " ", text)).strip()


def _iso(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


# ---------- recognising hiring platforms ----------

def ats_ref(url):
    """(platform, *ids) for links whose platform has a public JSON endpoint, else None."""
    u = urlsplit(url)
    host, parts = (u.hostname or "").lower(), [p for p in u.path.split("/") if p]
    if host in ("boards.greenhouse.io", "job-boards.greenhouse.io"):
        if len(parts) >= 3 and parts[1] == "jobs" and parts[2].isdigit():
            return ("greenhouse", parts[0].lower(), parts[2])
    elif host in ("jobs.lever.co", "jobs.eu.lever.co") and len(parts) >= 2:
        return ("lever", "api.eu.lever.co" if ".eu." in host else "api.lever.co", parts[0], parts[1])
    elif host == "jobs.ashbyhq.com" and len(parts) >= 2:
        return ("ashby", parts[0], parts[1])
    elif host == "jobs.smartrecruiters.com" and len(parts) >= 2:
        m = re.match(r"\d+", parts[1])
        return ("smartrecruiters", parts[0], m.group()) if m else None
    elif host.endswith(".myworkdayjobs.com") and "job" in parts:
        i = parts.index("job")
        if i >= 1:
            tail = parts[i:-1] if parts[-1] == "apply" else parts[i:]
            return ("workday", host, parts[i - 1], "/".join(tail))
    return None


def job_id(url):
    """Stable id, so the same posting found through two sources is stored once."""
    ref = ats_ref(url)
    if ref:
        return "gh:" + ref[2] if ref[0] == "greenhouse" else ":".join(ref)
    u = urlsplit(url)
    gh = parse_qs(u.query).get("gh_jid")
    if gh:
        return "gh:" + gh[0]
    q = "&".join(p for p in u.query.split("&") if p and not re.match(r"utm_|ref=|source=|src=", p))
    # Some career pages name the job only after the "#".
    frag = f"#{u.fragment}" if re.search(r"\d", u.fragment) else ""
    return f"{u.netloc.lower()}{u.path.rstrip('/')}" + (f"?{q}" if q else "") + frag


def title_terms(title):
    """["Summer 2027"] from "Intern, Summer 2027" or "2027 Summer Intern"."""
    found = re.findall(r"\b(winter|spring|summer|fall|autumn)[ ,'-]*(20\d\d)\b", title, re.I)
    found += [(s, y) for y, s in re.findall(r"\b(20\d\d)[ -]*(winter|spring|summer|fall|autumn)\b(?![ ,'-]*20\d\d)", title, re.I)]
    return list(dict.fromkeys(f"{s.capitalize().replace('Autumn', 'Fall')} {y}" for s, y in found))


def job(source, url, company, title, locations=(), terms=(), degrees=(), category="",
        posted=0, board="", description=""):
    return {"id": job_id(url), "source": source, "board": board, "url": url,
            "company": company.strip() or "Unknown", "title": html.unescape(title).strip(),
            "locations": [l for l in locations if l], "terms": [t for t in terms if t and t != "N/A"] or title_terms(title),
            "degrees": list(degrees), "category": category or "", "posted": float(posted),
            "description": description, "desc_state": "ok" if description else ""}


# ---------- listing feeds: each returns (jobs, boards that failed) ----------

RAW = "https://raw.githubusercontent.com/{}/dev/.github/scripts/listings.json"


def _github(repo):
    """The lists roll over to a new repo each cycle; try next summer, then this one."""
    y = datetime.now().year
    for year in (y + 1, y):
        try:
            return get(RAW.format(f"{repo}/Summer{year}-Internships"))
        except NotFound:
            continue
    raise NotFound(repo)


def simplify(_):
    return [job("simplify", j["url"], j["company_name"], j["title"], j.get("locations", []),
                j.get("terms", []), j.get("degrees", []), j.get("category"), j["date_posted"])
            for j in _github("SimplifyJobs") if j.get("active") and j.get("is_visible", True)], ()


def vansh(_):
    return [job("vansh", j["url"], j["company_name"], j["title"], j.get("locations", []),
                [j.get("season")], posted=j["date_posted"])
            for j in _github("vanshb03") if j.get("active") and j.get("is_visible", True)], ()


def _lever_text(d):
    return "\n".join([d.get("descriptionPlain") or ""] + [f"{l['text']}\n{to_text(l['content'])}" for l in d.get("lists") or []]
                     + [d.get("additionalPlain") or ""])


def greenhouse(found):
    """All internships at companies seen in the other lists. This is where the
    marketing, finance, and other non-engineering roles come from."""
    boards = sorted({ref[1] for j in found if (ref := ats_ref(j["url"])) and ref[0] == "greenhouse"})

    def one(board):
        try:
            data = get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs")
        except NotFound:
            return board, []
        except (requests.RequestException, ValueError):
            return board, None
        out = []
        for j in data["jobs"]:
            if INTERN.search(j["title"]):
                loc = (j.get("location") or {}).get("name") or ""
                # Use the hosted URL: company-site links hide which board it came from.
                out.append(job("greenhouse", f"https://job-boards.greenhouse.io/{board}/jobs/{j['id']}",
                               j.get("company_name") or board, j["title"], re.split(r"\s*[;|]\s*", loc),
                               posted=_iso(j.get("first_published") or j["updated_at"]), board=board))
        return board, out

    with ThreadPoolExecutor(WORKERS) as pool:
        results = list(pool.map(one, boards))
    failed = {b for b, r in results if r is None}
    if boards and len(failed) == len(boards):
        raise requests.ConnectionError("every board failed")
    return [j for _, r in results if r for j in r], failed


def boards(found):
    """The same for companies on Ashby, Lever and SmartRecruiters."""
    todo = {}
    for j in found:
        ref = ats_ref(j["url"])
        if ref and ref[0] in ("ashby", "lever", "smartrecruiters"):
            key = ref[:3] if ref[0] == "lever" else ref[:2]
            todo.setdefault(tuple(k.lower() for k in key), (key, j["company"]))

    def one(item):
        (kind, *where), company = item
        board = ":".join([kind, *where])
        try:
            if kind == "ashby":
                rows = [(f"https://jobs.ashbyhq.com/{where[0]}/{p['id']}", company, p["title"], p.get("employmentType"),
                         [p.get("location"), *(x.get("location") for x in p.get("secondaryLocations") or [])],
                         _iso(p["publishedAt"]), p.get("descriptionPlain") or "")
                        for p in get(f"https://api.ashbyhq.com/posting-api/job-board/{where[0]}")["jobs"] if p.get("isListed", True)]
            elif kind == "lever":
                rows = [(p["hostedUrl"], company, p["text"], p["categories"].get("commitment"),
                         p["categories"].get("allLocations") or [p["categories"].get("location")],
                         p["createdAt"] / 1000, _lever_text(p))
                        for p in get(f"https://{where[0]}/v0/postings/{where[1]}", mode="json")]
            else:
                data = get(f"https://api.smartrecruiters.com/v1/companies/{where[0]}/postings", q="intern", limit=100)
                rows = [(f"https://jobs.smartrecruiters.com/{where[0]}/{p['id']}", p["company"]["name"], p["name"],
                         (p.get("typeOfEmployment") or {}).get("label"), [(p.get("location") or {}).get("fullLocation")],
                         _iso(p["releasedDate"]), "") for p in data["content"]]
        except NotFound:
            return board, []
        except (requests.RequestException, ValueError, KeyError, TypeError):
            return board, None
        return board, [job("boards", url, name, title, places, posted=posted, board=board, description=text.strip())
                       for url, name, title, kind_of, places, posted, text in rows
                       if INTERN.search(title) or re.fullmatch(r"intern(ship)?s?", (kind_of or "").strip(), re.I)]

    with ThreadPoolExecutor(WORKERS) as pool:
        results = list(pool.map(one, todo.values()))
    failed = {b for b, r in results if r is None}
    if todo and len(failed) == len(todo):
        raise requests.ConnectionError("every board failed")
    return [j for _, r in results if r for j in r], failed


def _posted(text, now=None):
    """When "4d", "51m", "2mo" ago or "Dec 18, 2026" was, as a timestamp; 0 if it's neither."""
    m = re.fullmatch(r"(\d+)\s*(mo|[mhdwy])\w*", text.strip(), re.I)
    if m:
        size = {"m": 60, "h": 3600, "d": 86400, "w": 7 * 86400, "mo": 30 * 86400, "y": 365 * 86400}[m[2].lower()]
        return (now or time.time()) - int(m[1]) * size
    try:
        return datetime.strptime(text.strip(), "%b %d, %Y").timestamp()
    except ValueError:
        return 0


def table_jobs(source, markdown):
    """Internships from a README's tables, whichever order its columns are in."""
    out, cols, company = [], {}, ""
    for line in markdown.splitlines():
        if not line.lstrip().startswith("|"):
            cols = {}
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        plain = [html.unescape(re.sub(r"<[^>]+>|\*\*", "", c)).strip() for c in cells]
        if not cols:
            names = {"company": "company", "position": "title", "role": "title", "location": "place", "posting": "link",
                     "apply": "link", "age": "age", "posted": "age", "date posted": "age"}
            cols = {names[p.lower()]: i for i, p in enumerate(plain) if p.lower() in names}
            continue
        if not {"company", "title", "link"} <= cols.keys() or len(cells) <= max(cols.values()):
            continue
        company = company if plain[cols["company"]] == "↳" else plain[cols["company"]]  # "same as above"
        # The posting is the last link: badges and logos come before it.
        links = re.findall(r'href="(https?://[^"]+)"|\]\((https?://[^\s)]+)\)', cells[cols["link"]])
        if links and INTERN.search(plain[cols["title"]]):
            place = re.sub(r"\s*\+\d+$", "", plain[cols["place"]]) if "place" in cols else ""
            out.append(job(source, html.unescape(links[-1][0] or links[-1][1]), company, plain[cols["title"]], [place],
                           posted=_posted(plain[cols["age"]]) if "age" in cols else 0))
    return out


def _readme_lists(source, *repos):
    """A fetcher for lists kept as README tables, in repos named after the year."""
    def fetch(_):
        out, y = [], datetime.now().year
        for repo in repos:
            for year in (y + 1, y):
                try:
                    rows = table_jobs(source, get(f"https://raw.githubusercontent.com/{repo.format(year)}/main/README.md", text=True))
                    break
                except NotFound:
                    continue
            else:
                raise NotFound(repo)
            if not rows:  # its layout changed: say so rather than drop every listing
                raise ValueError(f"no listings found in {repo}")
            out += rows
        return out, ()
    return fetch


def himalayas(_):
    """Remote internships in the US. Their terms: use their link, and credit them (the page links to them)."""
    out, seen = [], 0
    for page in range(1, 61):
        data = get("https://himalayas.app/jobs/api/search", employment_type="Intern", country="US", page=page)
        seen += len(data["jobs"])
        for j in data["jobs"]:
            if INTERN.search(j["title"]):
                out.append(job("himalayas", j["applicationLink"], j["companyName"], j["title"],
                               [f"Remote ({', '.join(j.get('locationRestrictions') or []) or 'Anywhere'})"],
                               posted=float(j["pubDate"]), description=to_text(j.get("description") or "")))
        if not data["jobs"] or seen >= data["totalCount"]:
            break
        time.sleep(0.2)
    return out, ()


JOBRIGHT = "https://raw.githubusercontent.com/jobright-ai/{}/{}/README.md"
JOBRIGHT_ROW = re.compile(r"^\|\s*(?:\*\*\[(?P<company>.+?)\]\(.*?\)\*\*|\S+)\s*\|\s*\*\*\[(?P<title>.+)\]\((?P<url>https://jobright\.ai/jobs/info/\w+)[^)]*\)\*\*\s*"
                          r"\|\s*(?P<place>[^|]*?)\s*\|\s*(?P<model>[^|]*?)\s*\|\s*(?P<day>\w{3} \d{1,2})\s*\|\s*$")
JOBRIGHT_DAYS = 14  # how long a listing is kept after it scrolls off their lists


def jobright_rows(markdown, category, seen_at):
    """Jobs in one version of a list. It gives only the day, so a job counts as posted when it was
    first seen on the list, or at the end of its stated day if that is earlier."""
    out, company = [], ""
    for line in markdown.splitlines():
        m = JOBRIGHT_ROW.match(line)
        if not m:
            continue
        company = m["company"] or company  # an arrow means "same as above"
        seen = datetime.fromtimestamp(seen_at)
        try:
            day = datetime.strptime(f"{m['day']} {seen.year} 23:59", "%b %d %Y %H:%M")
            if day > seen + timedelta(days=2):
                day = day.replace(year=seen.year - 1)
        except ValueError:  # Feb 29
            day = seen
        places = [html.unescape(m["place"])] + (["Remote"] if m["model"] == "Remote" else [])
        out.append(job("jobright", m["url"], html.unescape(company), m["title"], places, category=category,
                       posted=min(seen_at, day.timestamp())))
    return out


def jobright(found):
    """The hourly lists behind intern-list.com, which its owner Jobright publishes on GitHub. Each shows
    only its newest 100 jobs, so read the versions published since the last scan (or the last few days)."""
    now = time.time()
    kept = {j["id"]: j for j in found if j["source"] == "jobright" and j["active"]}
    since = max([j["first_seen"] for j in kept.values()] + [now - 6 * 86400]) - 600
    lists = {}
    for r in get("https://api.github.com/orgs/jobright-ai/repos", per_page=100, sort="pushed"):
        m = re.fullmatch(r"20\d\d-(.+)-Internship", r["name"])
        if m and (m[1] not in lists or r["pushed_at"] > lists[m[1]]["pushed_at"]):  # last year's list may linger
            lists[m[1]] = r
    if not lists:
        raise ValueError("no Jobright lists found")

    def versions(item):
        category, r = item
        if _iso(r["pushed_at"]) < since:
            return []
        start = datetime.fromtimestamp(since, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        commits = get(f"https://api.github.com/repos/jobright-ai/{r['name']}/commits", per_page=100, since=start)
        return [(category, r["name"], c["sha"], _iso(c["commit"]["committer"]["date"]), i == 0) for i, c in enumerate(commits) if i % 2 == 0]

    def read(version):
        category, repo, sha, at, newest = version
        rows = jobright_rows(get(JOBRIGHT.format(repo, sha), text=True), category.replace("-", " "), at)
        if newest and not rows:  # its layout changed: say so rather than go quiet
            raise ValueError(f"no listings found in {repo}")
        return rows

    with ThreadPoolExecutor(WORKERS) as pool:
        todo = [v for vs in pool.map(versions, lists.items()) for v in vs]
        for rows in pool.map(read, todo):
            for j in rows:
                old = kept.get(j["id"])
                if old:
                    j["posted"] = min(j["posted"], old["posted"])
                kept[j["id"]] = j
    return [j for j in kept.values() if now - j["posted"] < JOBRIGHT_DAYS * 86400], ()


def jobicy(_):
    rows = get("https://jobicy.com/api/v2/remote-jobs", count=100, tag="intern").get("jobs", [])
    return [job("jobicy", j["url"], j["companyName"], j["jobTitle"], [f"Remote ({j.get('jobGeo') or 'Anywhere'})"],
                posted=_iso(j["pubDate"]), description=to_text(j.get("jobDescription", "")))
            for j in rows if INTERN.search(j["jobTitle"])], ()


def arbeitnow(_):
    out = []
    for page in (1, 2, 3):
        for j in get("https://www.arbeitnow.com/api/job-board-api", page=page)["data"]:
            if INTERN.search(j["title"]):
                locs = [j.get("location", "") + ", Germany"] + (["Remote"] if j.get("remote") else [])
                out.append(job("arbeitnow", j["url"], j["company_name"], j["title"], locs,
                               posted=float(j["created_at"]), description=to_text(j["description"])))
    return out, ()


# Order matters: earlier sources win when two list the same posting.
SOURCES = {
    "simplify": ("SimplifyJobs list", simplify), "greenhouse": ("Greenhouse company boards", greenhouse),
    "boards": ("Ashby, Lever and SmartRecruiters company boards", boards),
    "vansh": ("vanshb03 list", vansh),
    "speedyapply": ("speedyapply lists", _readme_lists("speedyapply", "speedyapply/{}-SWE-College-Jobs", "speedyapply/{}-AI-College-Jobs")),
    "zapply": ("Zapply list", _readme_lists("zapply", "zapplyjobs/Internships-{}")),
    "jobicy": ("Jobicy (remote)", jobicy), "himalayas": ("Himalayas (remote)", himalayas),
    "jobright": ("intern-list.com (Jobright)", jobright),
    "canada": ("Canadian tech list", _readme_lists("canada", "negarprh/Canadian-Tech-Internships-{}")),
    "arbeitnow": ("Arbeitnow (Germany)", arbeitnow),
}
DEFAULT_SOURCES = ["simplify", "greenhouse", "boards", "vansh", "speedyapply", "zapply", "jobicy", "himalayas", "jobright"]
NEED_STORED = ("greenhouse", "boards", "jobright")  # these build on the listings already found
HOMES = {"jobright": "https://www.intern-list.com/", "himalayas": "https://himalayas.app/jobs"}

_ENDS = {"Winter": (1, 2), "Spring": (0, 3), "Summer": (0, 7), "Fall": (0, 10)}


def term_over(term, now=None):
    """True for "Summer 2026" once that summer's hiring is done. Undated terms never are."""
    now = now or datetime.now()
    m = re.fullmatch(r"(Winter|Spring|Summer|Fall) (\d{4})", term)
    return bool(m) and (int(m[2]) + _ENDS[m[1]][0], _ENDS[m[1]][1]) < (now.year, now.month)


def is_stale(j, now=None):
    """True if every listed term has already started, or it's undated and very old."""
    now = now or datetime.now()
    if any(re.search(r"\d{4}", t) for t in j["terms"]):
        return all(term_over(t, now) for t in j["terms"])
    return now.timestamp() - j["posted"] > 270 * 86400


def _same(j):
    company = re.sub(r"[\s,]+(?:inc|llc|ltd|corp|corporation|co)\.?$", "", j["company"].lower())
    return re.sub(r"\W+", "", company), re.sub(r"\W+", "", j["title"].lower())


def dedupe(by_source):
    """Drop repeats across sources by id, or by company + title. Within one source,
    the same title in several cities is kept."""
    ids, names, out = set(), set(), {}
    for name in SOURCES:
        if name not in by_source:
            continue
        kept = []
        for j in by_source[name]:
            if j["id"] not in ids and _same(j) not in names and not is_stale(j):
                ids.add(j["id"])
                kept.append(j)
        names |= {_same(j) for j in kept}
        out[name] = kept
    return out


# ---------- full descriptions ----------

def _resolve(url):
    """vanshb03 links go through a shortener; follow that one hop only."""
    if urlsplit(url).hostname == "go.vansh.nyc":
        r = requests.get(url, headers={"User-Agent": AGENT}, timeout=20, allow_redirects=False)
        return r.headers.get("Location", url)
    return url


def _fetch_group(group):
    """Descriptions for [(job id, ref), ...]; Ashby jobs on one board share a request."""
    try:
        ref = group[0][1]
        kind = ref[0]
        if kind == "ashby":
            try:
                rows = get(f"https://api.ashbyhq.com/posting-api/job-board/{ref[1]}")["jobs"]
            except NotFound:  # board has its public API off; says nothing about the job
                return [(i, "unsupported", "") for i, _ in group]
            posts = {p["id"]: p.get("descriptionPlain") or to_text(p.get("descriptionHtml", "")) for p in rows}
            return [(i, "ok", posts[r[2]]) if posts.get(r[2]) else (i, "gone", "") for i, r in group]
        if kind == "greenhouse":
            text = to_text(get(f"https://boards-api.greenhouse.io/v1/boards/{ref[1]}/jobs/{ref[2]}")["content"])
        elif kind == "lever":
            d = get(f"https://{ref[1]}/v0/postings/{ref[2]}/{ref[3]}")
            text = _lever_text(d)
        elif kind == "smartrecruiters":
            d = get(f"https://api.smartrecruiters.com/v1/companies/{ref[1]}/postings/{ref[2]}")
            if d.get("active") is False:
                raise NotFound
            text = "\n".join(to_text(s.get("text") or "") for k, s in d["jobAd"]["sections"].items()
                             if k != "companyDescription")
        return [(i, "ok" if text.strip() else "unsupported", text.strip()) for i, _ in group]
    except NotFound:
        return [(i, "gone", "") for i, _ in group]
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return [(i, "error", "") for i, _ in group]


def _workday(group):
    """One at a time, stopping at the first sign of rate limiting. Skipped jobs are left
    as errors, which the next scan retries."""
    out, blocked = [], False
    for n, (i, (_, host, site, path)) in enumerate(group):
        if blocked or n >= WORKDAY_PER_SCAN:
            out.append((i, "error", ""))
            continue
        time.sleep(WORKDAY_DELAY if n else 0)
        try:
            d = get(f"https://{host}/wday/cxs/{host.split('.')[0]}/{site}/{path}", tries=1)
            out.append((i, "ok", to_text(d["jobPostingInfo"]["jobDescription"])))
        except NotFound:
            out.append((i, "gone", ""))
        except (requests.RequestException, ValueError, KeyError, TypeError) as e:
            code = getattr(getattr(e, "response", None), "status_code", None)
            blocked = code == 429
            out.append((i, "unsupported" if code == 403 else "error", ""))
    return out


# ---------- one posting, from a link you paste ----------

NO_READING = ("linkedin.com", "indeed.com", "glassdoor.com", "joinhandshake.com", "jobright.ai")  # they don't want scripts


def _posting_in(page):
    """The schema.org JobPosting that most career pages include for search engines, or None."""
    for block in re.findall(r'(?is)<script[^>]*application/ld\+json[^>]*>(.*?)</script>', page):
        try:
            todo = [json.loads(block, strict=False)]
        except ValueError:
            continue
        while todo:
            x = todo.pop()
            if isinstance(x, list):
                todo += x
            elif isinstance(x, dict):
                if "JobPosting" in str(x.get("@type")):
                    return x
                todo += x.get("@graph") or []
    return None


def _from_title(page):
    """(company, title) from the page's title tags, if it's clearly one job's page. Company may be ""."""
    t = re.search(r"(?is)<title[^>]*>(.*?)</title>", page)
    text = html.unescape(t[1]).strip() if t else ""
    m = re.fullmatch(r"(?s)(?P<title>.+?) Job Details \| (?P<company>.+)|(?P<company2>.+?) Careers - (?P<title2>.+)", text)
    if m:
        return m["company"] or m["company2"], m["title"] or m["title2"]
    og = re.search(r"""(?i)<meta[^>]+og:title["'][^>]*content=(["'])(.*?)\1""", page)
    text = html.unescape(og[2]).strip() if og else text
    return ("", text) if INTERN.search(text) else None


def _look_up(url):
    ref, once = ats_ref(url), {"tries": 1, "timeout": (5, 15)}
    name = lambda slug: re.sub(r"[-_]+", " ", unquote(slug)).title()
    if ref and ref[0] == "greenhouse":
        d = get(f"https://boards-api.greenhouse.io/v1/boards/{ref[1]}/jobs/{ref[2]}", **once)
        return d.get("company_name") or name(ref[1]), d["title"], [(d.get("location") or {}).get("name")], to_text(d.get("content") or "")
    if ref and ref[0] == "lever":
        d = get(f"https://{ref[1]}/v0/postings/{ref[2]}/{ref[3]}", **once)
        return name(ref[2]), d["text"], [d["categories"].get("location")], _lever_text(d)
    if ref and ref[0] == "ashby":
        d = next(p for p in get(f"https://api.ashbyhq.com/posting-api/job-board/{ref[1]}", **once)["jobs"] if p["id"] == ref[2])
        return name(ref[1]), d["title"], [d.get("location")], d.get("descriptionPlain") or ""
    if ref and ref[0] == "smartrecruiters":
        d = get(f"https://api.smartrecruiters.com/v1/companies/{ref[1]}/postings/{ref[2]}", **once)
        return (d["company"]["name"], d["name"], [(d.get("location") or {}).get("fullLocation")],
                "\n".join(to_text(s.get("text") or "") for k, s in d["jobAd"]["sections"].items() if k != "companyDescription"))
    if ref and ref[0] == "workday":
        d = get(f"https://{ref[1]}/wday/cxs/{ref[1].split('.')[0]}/{ref[2]}/{ref[3]}", **once)
        info = d["jobPostingInfo"]
        return name(ref[1].split(".")[0]), info["title"], [info.get("location")], to_text(info.get("jobDescription") or "")
    page = get(url, text=True, **once)
    p = _posting_in(page)
    if not p:
        named = _from_title(page)
        return (*named, [], "") if named else None
    org, places = p.get("hiringOrganization"), p.get("jobLocation") or []
    spots = []
    for x in places if isinstance(places, list) else [places]:
        a = x.get("address") if isinstance(x, dict) else None
        bits = [a.get(k) for k in ("addressLocality", "addressRegion", "addressCountry")] if isinstance(a, dict) else [a]
        spots.append(", ".join(b.get("name", "") if isinstance(b, dict) else str(b) for b in bits if b))
    return (org.get("name") if isinstance(org, dict) else org) or "", p.get("title") or "", spots, to_text(p.get("description") or "")


def look_up(url):
    """{company, title, locations, description} read from a posting; empty if it can't be read."""
    host = (urlsplit(url).hostname or "").lower()
    if any(host == h or host.endswith("." + h) for h in NO_READING):
        return {}
    try:
        found = _look_up(url)
        return {"company": html.unescape(str(found[0])).strip(), "title": html.unescape(str(found[1])).strip(),
                "locations": [p for p in found[2] if p], "description": found[3].strip()} if found else {}
    except (NotFound, StopIteration, requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
        return {}


def can_describe(j):
    return ats_ref(j["url"]) is not None or urlsplit(j["url"]).hostname == "go.vansh.nyc"


def describe(jobs, on_progress=lambda n: None, known=()):
    """Yield (job id, state, text) for each job. State is "dup" when a short link turns
    out to point at a posting already in `known`."""
    def ref(j):
        try:
            url = _resolve(j["url"])
            if url != j["url"] and job_id(url) in known:
                return j["id"], "dup"
            return j["id"], ats_ref(url)
        except requests.RequestException:
            return j["id"], "error"

    with ThreadPoolExecutor(WORKERS) as pool:
        groups, done = {}, 0
        for i, r in pool.map(ref, jobs):
            if r is None or isinstance(r, str):
                done += 1
                yield i, r or "unsupported", ""
            else:
                key = r[:2] if r[0] == "ashby" else "workday" if r[0] == "workday" else i
                groups.setdefault(key, []).append((i, r))
        on_progress(done)
        workday = pool.submit(_workday, groups.pop("workday", []))
        for results in pool.map(_fetch_group, groups.values()):
            done += len(results)
            on_progress(done)
            yield from results
        yield from workday.result()
