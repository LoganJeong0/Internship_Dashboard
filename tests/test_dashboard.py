"""Run with: python -m unittest discover tests   (no network needed)"""
import io
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

os.environ["DASHBOARD_DATA"] = tempfile.mkdtemp()
os.environ["JOB_SEARCH_DIR"] = ""  # never touch the real job-search folder
sys.path.insert(0, str(Path(__file__).parent.parent))
import app, autofill, bridge, browser, matcher, places, resume, sources, store  # noqa: E402

CS = """Jane Doe
Education: State University, B.S. in Computer Science, expected May 2028
Skills: Python, Java, C, C++, React, SQL, Git, Docker
Built REST APIs with Flask and PostgreSQL. Machine learning coursework with PyTorch."""
FIN = """Sam Roe
State University, Bachelor of Science in Finance, 2028
Excel, financial modeling, valuation, Bloomberg Terminal, accounting"""


def mk(title="Software Engineer Intern", url="https://x.com/1", **kw):
    args = dict(source="simplify", url=url, company="Acme", title=title, posted=time.time())
    return sources.job(**{**args, **kw})


def profile(text, **kw):
    return resume.build_profile({"text": text, "filename": "r.txt", "saved_at": 0, **kw})


class Skills(unittest.TestCase):
    def test_lookalikes(self):
        self.assertEqual(matcher.extract_skills("JavaScript and C++, C#"), {"JavaScript", "C++", "C#"})
        self.assertEqual(matcher.extract_skills("You will react quickly and excel in R&D. Excel at work. Go to market."), set())
        self.assertEqual(matcher.extract_skills("Python, C, R, Go, or Rust."), {"Python", "C", "R", "Go", "Rust"})
        self.assertIn("SQL", matcher.extract_skills("We use SQL."))

    def test_resume_ignores_case(self):
        self.assertIn("React", matcher.extract_skills("react, git", is_resume=True))

    def test_profile_edits(self):
        p = profile(CS, added=["Rust"], removed=["Java"])
        self.assertIn("Rust", p["skills"]); self.assertNotIn("Java", p["skills"])

    def test_degree(self):
        self.assertEqual(matcher.detect_degree(CS), "Bachelor's")
        self.assertEqual(matcher.detect_degree("Master of Science in CS"), "Master's")
        self.assertEqual(matcher.detect_degree("Ph.D. candidate"), "PhD")


class Scoring(unittest.TestCase):
    def test_right_field_wins(self):
        swe, fin = mk(), mk("Finance Intern")
        for text, good, bad in ((CS, swe, fin), (FIN, fin, swe)):
            p = profile(text)
            self.assertGreater(matcher.score(good, p)["score"], matcher.score(bad, p)["score"] + 20)

    def test_description_and_estimate(self):
        p = profile(CS)
        full = matcher.score(mk(description="Python, SQL, Docker and Kubernetes"), p)
        self.assertFalse(full["estimated"]); self.assertGreaterEqual(full["score"], 80)
        self.assertEqual(full["missing"], ["Kubernetes"])
        guess = matcher.score(mk(), p)
        self.assertTrue(guess["estimated"]); self.assertLessEqual(guess["score"], 65)

    def test_other_peoples_degrees(self):
        for extra in ("Research assistant to a PhD candidate", "Scrum Master of a 5-person team", "Worked with Ph.D. students",
                      "Mentored by a Master's student"):
            self.assertEqual(matcher.detect_degree(CS + "\n" + extra), "Bachelor's", extra)
        self.assertEqual(matcher.detect_degree("EDUCATION\nMIT, B.S. in Physics\nEXPERIENCE\nPhD-level research tools"), "Bachelor's")
        self.assertEqual(matcher.detect_degree("Education\nMIT, Ph.D. in Physics\nMIT, B.S.\nExperience\nTA"), "PhD")
        self.assertEqual(matcher.detect_degree("PhD candidate in Biology, Yale University"), "PhD")

    def test_mississippi_is_not_a_degree(self):
        for title, ok in (("Marketing Intern - Jackson, MS", True), ("MS Office Support Intern", True), ("Intern, MS/PhD", False),
                          ("Research Intern (MS)", False), ("BS/MS Intern", True), ("Master's Intern", False)):
            self.assertEqual(matcher.degree_fits("Bachelor's", mk(title)), ok, title)

    def test_degree_mismatch(self):
        p = profile(CS)
        self.assertFalse(matcher.score(mk("Research Intern, PhD"), p)["degree_ok"])
        self.assertTrue(matcher.score(mk(degrees=["Bachelor's", "PhD"]), p)["degree_ok"])


class Sources(unittest.TestCase):
    def test_links(self):
        r = sources.ats_ref
        self.assertEqual(r("https://jobs.lever.co/a/b/apply"), ("lever", "api.lever.co", "a", "b"))
        self.assertEqual(r("https://x.wd1.myworkdayjobs.com/en-US/Site/job/NYC/Dev_1/apply"),
                         ("workday", "x.wd1.myworkdayjobs.com", "Site", "job/NYC/Dev_1"))
        self.assertIsNone(r("https://evil.com/boards.greenhouse.io/a/jobs/1"))
        self.assertEqual(sources.job_id("https://job-boards.greenhouse.io/a/jobs/12?utm_source=x"),
                         sources.job_id("https://a.com/careers?gh_jid=12"))

    def test_form_urls(self):
        for url, want in (("http://jobs.ashbyhq.com/a/b/application?embed=true", "https://jobs.ashbyhq.com/a/b/application"),
                          ("https://jobs.lever.co/a/b", "https://jobs.lever.co/a/b/apply"),
                          ("https://jobs.lever.co/a/b/apply", "https://jobs.lever.co/a/b/apply"),
                          ("https://apply.workable.com/a/j/X1/", "https://apply.workable.com/a/j/X1/apply"),
                          ("https://a.breezy.hr/p/12-x", "https://a.breezy.hr/p/12-x/apply"),
                          ("https://job-boards.greenhouse.io/a/jobs/1", "https://job-boards.greenhouse.io/a/jobs/1"),
                          ("http://boards.greenhouse.io/a/jobs/1", "https://boards.greenhouse.io/a/jobs/1")):
            self.assertEqual(browser.form_url(url), want)

    def test_only_web_links_open(self):
        with mock.patch.object(browser, "find", return_value=("Chrome", "c.exe", "P")), mock.patch.object(browser.subprocess, "Popen") as p:
            browser.open_tabs(["--load-extension=x", "file:///c:/x"])
        p.assert_not_called()

    def test_intern_words(self):
        for t, want in (("SWE Intern", 1), ("Co-op, Fall", 1), ("Internal Tools Engineer", 0), ("International Sales", 0)):
            self.assertEqual(bool(sources.INTERN.search(t)), bool(want), t)

    def test_stale(self):
        now = datetime(2026, 12, 23)
        for terms, want in ((["Summer 2026"], True), (["Summer 2027"], False), (["Fall 2026", "Spring 2027"], False),
                            (["Winter 2026"], False), ([], False)):
            self.assertEqual(sources.is_stale({"terms": terms, "posted": now.timestamp()}, now), want, terms)

    def test_terms_from_title(self):
        for title, want in (("SWE Intern, Summer 2027", ["Summer 2027"]), ("2027 Summer Intern", ["Summer 2027"]),
                            ("Co-op (Fall 2026 / Spring 2027)", ["Fall 2026", "Spring 2027"]), ("Autumn 2027 Intern", ["Fall 2027"]),
                            ("Intern", []), ("Offspring 2027 Intern", [])):
            self.assertEqual(mk(title)["terms"], want, title)
        self.assertEqual(mk("Intern Summer 2027", terms=["Fall 2027"])["terms"], ["Fall 2027"])  # the list knows better

    def test_look_up(self):
        page = """<script type="application/ld+json">{"@graph": [{"@type": "Organization"}, {"@type": "JobPosting", "title": "R&amp;D Intern",
          "hiringOrganization": {"name": "Acme"}, "description": "<p>Use Python</p>",
          "jobLocation": {"address": {"addressLocality": "Austin", "addressRegion": "TX", "addressCountry": {"name": "US"}}}}]}</script>"""
        with mock.patch.object(sources, "get", return_value=page) as get:
            self.assertEqual(sources.look_up("https://acme.com/jobs/1"),
                             {"company": "Acme", "title": "R&D Intern", "locations": ["Austin, TX, US"], "description": "Use Python"})
            get.return_value = "<title>Hi</title>"
            self.assertEqual(sources.look_up("https://acme.com/jobs/1"), {})
            for page, want in (("<title>Data &amp; AI Intern Job Details | Cintas</title>", ("Cintas", "Data & AI Intern")),
                               ("<title>Tyler Careers - Web Intern</title>", ("Tyler", "Web Intern")),
                               ('<title>x</title><meta property="og:title" content="Bob\'s Lab Intern">', ("", "Bob's Lab Intern"))):
                get.return_value = page
                got = sources.look_up("https://acme.com/jobs/1")
                self.assertEqual((got["company"], got["title"]), want)
            get.side_effect = sources.NotFound
            self.assertEqual(sources.look_up("https://jobs.lever.co/acme/1"), {})
            get.reset_mock()
            self.assertEqual(sources.look_up("https://www.linkedin.com/jobs/view/1"), {})
            get.assert_not_called()

    def test_readme_tables(self):
        md = """# Jobs
| Company | Position | Location | Salary | Posting | Age |
|---|---|---|---|---|---|
| <a href="https://acme.com"><strong>Acme &amp; Co</strong></a> | SWE Intern | Austin, TX +2 | $50/hr | <a href="https://x.com/1?a=1&amp;b=2"><img src="https://i.com/a.png"/></a> | 4d |
| ↳ | Data Intern | NYC | | [![Apply](https://img.io/b)](https://x.com/2) | 1mo |
| Acme | Senior Engineer | NYC | | <a href="https://x.com/3">a</a> | 1d |
| Broken | row |

text
| Company | Role | Location | Apply | Date Posted |
|---|---|---|---|---|
| **Zed** | Web Co-op | Toronto, ON | [Apply](https://x.com/4) | Dec 18, 2026 |
"""
        got = sources.table_jobs("s", md)
        self.assertEqual([(j["company"], j["title"], j["url"], j["locations"]) for j in got], [
            ("Acme & Co", "SWE Intern", "https://x.com/1?a=1&b=2", ["Austin, TX"]),
            ("Acme & Co", "Data Intern", "https://x.com/2", ["NYC"]), ("Zed", "Web Co-op", "https://x.com/4", ["Toronto, ON"])])
        days = [round((time.time() - j["posted"]) / 86400) for j in got[:2]]
        self.assertEqual(days, [4, 30]); self.assertEqual(datetime.fromtimestamp(got[2]["posted"]).day, 18)
        with mock.patch.object(sources, "get", return_value="# a new layout"), self.assertRaises(ValueError):
            sources.SOURCES["zapply"][1]([])      # an unreadable list must not look like an empty one

    def test_company_boards(self):
        U = "11111111-1111-1111-1111-111111111111"
        def fake(url, **kw):
            if "down" in url: raise sources.requests.ConnectionError
            if "ashby" in url:
                p = dict(id=U, title="Design Intern", location="NYC", secondaryLocations=[{"location": "SF"}], publishedAt="2026-12-01T00:00:00Z", descriptionPlain="Do it")
                return {"jobs": [p, {**p, "id": "2", "title": "Manager"}, {**p, "id": "3", "title": "2L Associate", "employmentType": "Intern"}, {**p, "id": "4", "isListed": False}]}
            if "lever" in url:
                return [dict(hostedUrl="https://jobs.lever.co/lev/" + U, text="Ops", categories={"commitment": "Internship", "location": "LA"}, createdAt=1.79e12, descriptionPlain="Hi", lists=[])]
            return {"content": [dict(id="77", name="HR Intern", company={"name": "Smart Co"}, location={"fullLocation": "Austin, TX"}, releasedDate="2026-12-01T00:00:00Z")]}
        found = [mk(url="https://jobs.ashbyhq.com/Ash/9", company="Ash Inc"), mk(url="https://jobs.ashbyhq.com/ash/8"), mk(url="https://jobs.ashbyhq.com/down/7"),
                 mk(url="https://jobs.lever.co/lev/6", company="Lev"), mk(url="https://jobs.smartrecruiters.com/SmartCo/5-x")]
        with mock.patch.object(sources, "get", side_effect=fake):
            got, failed = sources.boards(found)
        self.assertEqual({(j["company"], j["title"]) for j in got}, {("Ash Inc", "Design Intern"), ("Ash Inc", "2L Associate"), ("Lev", "Ops"), ("Smart Co", "HR Intern")})
        self.assertEqual(failed, {"ashby:down"}); self.assertEqual(len(got), 4)
        self.assertIn(f"ashby:Ash:{U}", {j["id"] for j in got})     # the id the lists give the same posting

    def test_new_sources_join_an_old_choice(self):
        self.addCleanup(store.put, "sources", None)
        store.put("sources", ["simplify"]); store.put("sources_known", ["simplify", "greenhouse", "vansh", "jobicy", "arbeitnow"])
        self.assertEqual(app.enabled_sources(), ["simplify", "boards", "speedyapply", "zapply", "himalayas", "jobright"])
        app.app.test_client().put("/api/sources", json={"sources": ["vansh"]})
        self.assertEqual(app.enabled_sources(), ["vansh"])          # turned off on purpose stays off

    def test_jobright_history(self):
        row = "| {} | **[{}](https://jobright.ai/jobs/info/{}?utm_source=git)** | {} | {} | {} |"
        now = datetime(2026, 12, 23, 15).timestamp()
        new = "\n".join(["| Company | Job Title | Location | Work Model | Date Posted |", "| --- | --- | --- | --- | --- |",
                         row.format("**[Acme](http://a.com)**", "SWE Intern [2027]", "a1", "Austin, TX, United States", "On Site", "Dec 23"),
                         row.format("↳", "Summer Analyst", "a2", "United States", "Remote", "Dec 20")])
        got = sources.jobright_rows(new, "Account", now)
        self.assertEqual([(j["company"], j["title"], j["locations"]) for j in got],
                         [("Acme", "SWE Intern [2027]", ["Austin, TX, United States"]), ("Acme", "Summer Analyst", ["United States", "Remote"])])
        self.assertEqual(got[0]["posted"], now)
        self.assertEqual(datetime.fromtimestamp(got[1]["posted"]).day, 20)
        jan = sources.jobright_rows(new, "", datetime(2027, 1, 2).timestamp())[0]["posted"]
        self.assertEqual(datetime.fromtimestamp(jan).year, 2026)

        t = time.time(); iso = lambda ago: datetime.fromtimestamp(t - ago, sources.timezone.utc).isoformat()
        day = datetime.fromtimestamp(t).strftime("%b %d")
        pages = {"sha0": row.format("**[A](http://a)**", "X Intern", "n1", "NYC", "On Site", day),
                 "sha2": "\n".join(row.format("**[A](http://a)**", "X Intern", i, "NYC", "On Site", day) for i in ("n1", "n2"))}
        def get(url, text=False, **kw):
            if "/repos?" in url or url.endswith("/repos"):
                return [{"name": "2026-Legal-Internship", "pushed_at": iso(60)}, {"name": "2025-Legal-Internship", "pushed_at": iso(9e6)},
                        {"name": "2026-Legal-New-Grad", "pushed_at": iso(60)}]
            if "/commits" in url:
                self.assertIn("2026-Legal-Internship", url)
                return [{"sha": f"sha{n}", "commit": {"committer": {"date": iso(60 + n * 60)}}} for n in range(3)]
            return pages[url.split("/")[-2]]
        old = {**mk(url="https://jobright.ai/jobs/info/k1", source="jobright"), "active": 1, "first_seen": t - 7200}
        with mock.patch.object(sources, "get", get):
            jobs, _ = sources.jobright([old, {**old, "id": "gone", "posted": t - 15 * 86400}])
        self.assertEqual({j["id"][-2:] for j in jobs}, {"k1", "n1", "n2"})     # history, plus what we had
        self.assertAlmostEqual(next(j for j in jobs if j["id"].endswith("n1"))["posted"], t - 180, delta=2)  # first sighting

    def test_countries(self):
        for place, want in (("Austin, TX", "US"), ("NYC", "US"), ("Remote in USA", "US"), ("San Jose, CA 95110", "US"), ("Lebanon, PA, United States", "US"),
                            ("Albuquerque, New Mexico", "US"), ("Atlanta, Georgia", "US"), ("Vancouver, WA", "US"), ("Cambridge, MA", "US"), ("Paris, TX", "US"),
                            ("Hybrid (Silver Spring, MD)", "US"), ("Washington, DC, United States", "US"), ("Ontario, CA", "US"), ("Birmingham, AL", "US"),
                            ("Toronto, ON, Canada", "Canada"), ("Mississauga, ON", "Canada"), ("Toronto, Ontario", "Canada"), ("London, ON", "Canada"), ("CA-Ontario-Toronto", "Canada"),
                            ("London, UK", "United Kingdom"), ("Perth, WA, Australia", "Australia"), ("Milano, MI, Italy", "Italy"), ("Berlin, DE", "Germany"),
                            ("Bengaluru, IN", "India"), ("Madrid, ESP", "Spain"), ("Germany Munich", "Germany"), ("Dubai - United Arab Emirates", "United Arab Emirates"),
                            ("Remote (Europe)", "Other regions"), ("Guadalajara, Jal., Mexico", "Mexico"),
                            ("Remote", ""), ("3 Locations", ""), ("Remote (Anywhere)", ""), ("", "")):
            self.assertEqual(places.countries([place]), [w.replace("US", places.US) for w in [want] if w], place)
        self.assertEqual(places.countries(["Remote (United States, Canada)"]), ["Canada", places.US])
        self.assertEqual(places.countries(["Hong Kong, Singapore, Japan"]), ["Hong Kong", "Japan", "Singapore"])

    def test_dedupe(self):
        a, b = mk(url="https://x.com/1"), mk(url="https://x.com/2")
        out = sources.dedupe({"vansh": [mk(url="https://y.com/9")], "simplify": [a, b]})
        self.assertEqual((len(out["simplify"]), len(out["vansh"])), (2, 0))
        out = sources.dedupe({"simplify": [a], "jobright": [mk(url="https://y.com/9", company="Acme, Inc.")]})
        self.assertEqual(out["jobright"], [])

    def test_text(self):
        self.assertEqual(sources.to_text("&lt;p&gt;Hi &amp;amp; bye&lt;/p&gt;"), "Hi & bye")

    def test_describe_states(self):
        def fake(url, **_):
            if "gone" in url: raise sources.NotFound
            if "bad" in url: raise sources.requests.ConnectionError
            return {"content": "&lt;b&gt;Python&lt;/b&gt;"}
        js = [mk(url=f"https://boards.greenhouse.io/{b}/jobs/{i}") for i, b in enumerate(("ok", "gone", "bad"))] + [mk()]
        with mock.patch.object(sources, "get", fake):
            got = {i: s for i, s, _ in sources.describe(js)}
        self.assertEqual([got[j["id"]] for j in js], ["ok", "gone", "error", "unsupported"])


    def test_workday_backs_off(self):
        calls = []
        def fake(url, **_):
            calls.append(url)
            raise sources.requests.HTTPError(response=mock.Mock(status_code=429))
        js = [mk(url=f"https://a.wd1.myworkdayjobs.com/S/job/X/{i}") for i in range(5)]
        with mock.patch.object(sources, "get", fake), mock.patch.object(sources, "WORKDAY_DELAY", 0):
            got = list(sources.describe(js))
        self.assertEqual((len(calls), {s for _, s, _ in got}, len(got)), (1, {"error"}, 5))

    def test_short_link_duplicate(self):
        real = mk(url="https://jobs.lever.co/a/b")
        with mock.patch.object(sources, "_resolve", lambda u: real["url"]):
            got = list(sources.describe([mk(url="https://go.vansh.nyc/1")], known={real["id"]}))
        self.assertEqual(got[0][1], "dup")


class App(unittest.TestCase):
    def setUp(self):
        self.c = app.app.test_client()
        with store.db() as con:
            con.execute("DELETE FROM jobs"); con.execute("DELETE FROM kv")
        app.invalidate()

    def upload(self, name="r.txt", data=CS.encode()):
        with mock.patch.object(app, "start_scan"):
            return self.c.post("/api/resume", data={"file": (io.BytesIO(data), name)})

    def test_upload_saves_and_downloads(self):
        self.assertEqual(self.upload("..\\..\\my cv.txt").status_code, 200)
        got = self.c.get("/api/resume/file")
        self.assertEqual(got.data, CS.encode()); got.close()
        self.assertTrue(all(p.parent.name == "resumes" for p in store.DATA.rglob("*.txt")))

    def test_docx_with_table(self):
        import docx
        d = docx.Document(); d.add_paragraph(CS); d.add_table(1, 1).cell(0, 0).text = "Kubernetes"
        buf = io.BytesIO(); d.save(buf)
        self.assertIn("Kubernetes", resume.extract_text("r.docx", buf.getvalue()))

    def test_bad_uploads(self):
        for name, data in (("r.exe", b"x" * 200), ("noext", b"x" * 200), ("r.pdf", b"junk" * 50), ("r.txt", b"hi")):
            r = self.upload(name, data)
            self.assertEqual(r.status_code, 400, name); self.assertTrue(r.json["error"])

    def test_status_survives_rescan_and_closing(self):
        self.upload()
        a, b = mk(url="https://x.com/1"), mk("Data Intern", "https://x.com/2")
        store.replace_listings("simplify", [a, b])
        self.c.post("/api/jobs/status", json={"id": a["id"], "status": "applied"})
        store.replace_listings("simplify", [b]); app.invalidate()
        self.assertEqual([j["id"] for j in self.c.get("/api/jobs?tab=applied").json["jobs"]], [a["id"]])
        self.assertEqual([j["id"] for j in self.c.get("/api/jobs").json["jobs"]], [b["id"]])

    def test_failed_board_keeps_listings(self):
        store.replace_listings("greenhouse", [mk(source="greenhouse", board="acme")])
        store.replace_listings("greenhouse", [], {"acme"})
        self.assertEqual(len(store.load_jobs()), 1)

    def test_only_changed_jobs_are_scored_again(self):
        self.upload()
        a, b = mk(), mk("Data Intern", "https://x.com/2")
        store.replace_listings("simplify", [a, b]); app.invalidate(); app.matches()
        with mock.patch.object(app.matcher, "score", wraps=matcher.score) as score:
            store.set_status(a["id"], "saved"); app.invalidate()
            self.assertEqual({j["id"]: j["status"] for j in app.matches()}[a["id"]], "saved")
            self.assertEqual(score.call_count, 0)
            store.set_descriptions([(b["id"], "ok", "Python and SQL")]); app.invalidate()
            self.assertIn("Python", {j["id"]: j["matched"] for j in app.matches()}[b["id"]])
            self.assertEqual(score.call_count, 1)
            app.app.test_client().patch("/api/profile", json={"remove_skill": "Python"})
            self.assertNotIn("Python", {j["id"]: j["matched"] for j in app.matches()}[b["id"]])
            self.assertEqual(score.call_count, 3)       # a new profile re-scores everything

    def test_country_and_posted(self):
        self.upload()
        day = 86400
        jobs = [mk(url=f"https://x.com/{n}", locations=[p], posted=time.time() - d * day)
                for n, p, d in ((1, "Austin, TX", 5), (2, "London, UK", 0), (3, "Remote", 2), (4, "Toronto, Canada", 0))]
        store.replace_listings("simplify", jobs); app.invalidate()
        self.addCleanup(store.put, "country", places.US)
        ids = lambda q="": [j["id"][-1] for j in self.c.get("/api/jobs?sort=new" + q).json["jobs"]]
        self.assertEqual(ids(), ["3", "1"])                    # the US, plus the one that doesn't say
        self.assertEqual(ids("&days=3"), ["3"])
        r = self.c.get("/api/jobs").json
        self.assertEqual((r["country"], r["countries"][0], r["counts"]["open"], r["counts"]["day"]), (places.US, places.US, 2, 0))
        self.c.post("/api/jobs/status", json={"id": jobs[1]["id"], "status": "saved"})
        self.assertEqual(ids("&tab=saved&days=1"), ["2"])      # your own lists aren't filtered by country
        self.c.put("/api/settings", json={"country": ""})
        self.assertEqual(sorted(ids()), ["1", "3", "4"])
        self.c.put("/api/settings", json={"country": "Canada"})
        self.assertEqual(ids(), ["4", "3"])

    def test_hourly_scan(self):
        self.upload()
        class Stop(BaseException): pass
        def runs(at, on=True):
            store.put("last_fetch", {"at": at, "sources": []}); store.put("auto_scan", on)
            with mock.patch.object(app, "start_scan") as go, mock.patch.object(app.time, "sleep", side_effect=[None, None, None, Stop]):
                self.assertRaises(Stop, app.auto_scan)
            return go.call_count
        self.addCleanup(store.put, "auto_scan", True)
        self.assertEqual([runs(0), runs(time.time()), runs(0, False)], [1, 0, 0])  # one try an hour, even if it fails

    def test_one_source_down(self):
        self.upload()
        def boom(_): raise sources.requests.ConnectionError
        with mock.patch.dict(sources.SOURCES, {"simplify": ("S", boom), "vansh": ("V", lambda _: ([mk(source="vansh")], ()))}):
            app.scan["errors"] = []
            app.fetch_listings(["simplify", "vansh"])
        self.assertEqual(len(app.scan["errors"]), 1); self.assertEqual(len(store.load_jobs()), 1)

    def test_lists_down_keeps_greenhouse(self):
        self.upload()
        store.replace_listings("greenhouse", [mk(url="https://job-boards.greenhouse.io/acme/jobs/1", source="greenhouse", board="acme")])
        def boom(_): raise sources.requests.ConnectionError
        row = {"id": 1, "title": "SWE Intern", "company_name": "Acme", "updated_at": "2026-12-01T00:00:00Z"}
        with mock.patch.dict(sources.SOURCES, {"simplify": ("S", boom), "vansh": ("V", boom)}), \
                mock.patch.object(sources, "get", return_value={"jobs": [row]}):
            app.fetch_listings(["simplify", "greenhouse", "vansh"])
        self.assertEqual([j["id"] for j in store.load_jobs()], ["gh:1"])

    def test_los_angeles_is_not_louisiana(self):
        for q in ("Los Angeles", "LA"):
            for loc, want in (("Los Angeles, CA", 1), ("LA", 1), ("LA, CA", 1), ("La Crosse, WI", 0)):
                self.assertEqual(app.location_filter(q)({"locations": [loc]}), bool(want), (q, loc))
        self.assertFalse(app.location_filter("Los Angeles")({"locations": ["New Orleans, LA"]}))
        self.assertTrue(app.location_filter("Louisiana")({"locations": ["New Orleans, LA"]}))
        self.assertTrue(app.location_filter("CA")({"locations": ["San Jose, CA 95110"]}))

    def test_location(self):
        for q, loc, want in (("California", "San Diego, CA", 1), ("NYC", "New York, NY", 1), ("CA", "Toronto, Canada", 0),
                             ("remote", "Remote in USA", 1), ("Texas, NYC", "Austin, TX", 1), ("", "x", 1)):
            self.assertEqual(app.location_filter(q)({"locations": [loc]}), bool(want), (q, loc))

    def test_shutdown_and_restart(self):
        for body, code in (({}, 0), ({"restart": True}, app.RESTART)):
            with mock.patch.object(app.threading, "Thread") as t:
                self.assertEqual(self.c.post("/api/shutdown", json=body).status_code, 200)
            self.assertEqual(t.call_args.kwargs["args"], (code,))
        with mock.patch.object(app.threading, "Thread") as t:
            self.assertEqual(self.c.post("/api/shutdown", headers={"Origin": "https://evil.com"}).status_code, 403)
        t.assert_not_called()

    def test_other_programs_left_alone(self):
        with mock.patch.object(app, "port_busy", return_value=True), mock.patch.object(app.requests, "post") as post, \
                mock.patch.object(app.requests, "get", return_value=mock.Mock(json=lambda: {"hello": 1})):
            self.assertFalse(app.replace_running_copy())
        post.assert_not_called()

    def test_other_sites_blocked(self):
        self.assertEqual(self.c.get("/api/state", headers={"Host": "evil.com"}).status_code, 403)
        self.assertEqual(self.c.post("/api/scan", headers={"Origin": "https://evil.com"}).status_code, 403)



class Bridge(unittest.TestCase):
    """Against a temporary job-search folder, using the real tracker.py."""

    def setUp(self):
        self.c = app.app.test_client()
        with store.db() as con:
            con.execute("DELETE FROM jobs"); con.execute("DELETE FROM kv")
        store.put("resume", {"text": CS, "filename": "r.txt", "path": "x", "saved_at": 0})
        self.dir = Path(tempfile.mkdtemp())
        p = mock.patch.dict(os.environ, {"JOB_SEARCH_DIR": str(self.dir)}); p.start(); self.addCleanup(p.stop)
        bridge.reset(); bridge.info.clear(); app.invalidate()
        self.a = mk(url="https://jobs.lever.co/a/11111111-1111-1111-1111-111111111111")
        self.b = mk("Data Intern", "https://x.com/jobs/2222")
        store.replace_listings("simplify", [self.a, self.b])

    def set(self, j, status):
        return self.c.post("/api/jobs/status", json={"id": j["id"], "status": status})

    def tab(self, name):
        return {j["id"]: j for j in self.c.get(f"/api/jobs?tab={name}").json["jobs"]}

    def lines(self):
        return (self.dir / "jobs.txt").read_text(encoding="utf-8").splitlines()

    def track(self, cmd, *args):
        return bridge._tracker(cmd, self.dir, *args)

    def test_whole_trip(self):
        (self.dir / "jobs.txt").write_text("https://z.com/9  # Zed | Web Intern | NYC | posted 2026-12-01 | fame 4\n\n# done\nhttps://old.com/1\n")
        self.assertEqual(self.set(self.a, "queued").status_code, 200)
        self.assertEqual(self.lines()[0], self.a["url"])                # hand-picked goes first
        self.assertEqual(self.lines()[-1], "https://old.com/1")
        self.assertEqual(len(self.tab("queued")), 2)                    # includes the one Claude found
        row = self.track("add", "--set", "company=Acme Inc", "--set", "role=SWE", "--set", "status=Ready to submit",
                         "--set", "posting_url=" + self.a["url"] + "/apply")["row"]
        got = self.tab("queued")[self.a["id"]]
        self.assertEqual((got["apply"]["label"], got["apply"]["your_turn"]), ("Ready to submit", True))
        self.track("update", "--id", row["id"], "--set", "status=Submitted")
        self.assertIn(self.a["id"], self.tab("applied"))
        self.assertNotIn(self.a["id"], self.tab("queued"))

    def test_add_by_link(self):
        add = lambda url, **kw: self.c.post("/api/queue/add", json={"url": url, **kw})
        found = {"company": "Zed", "title": "Robotics Intern", "locations": ["Austin, TX"], "description": "Python and C++"}
        with mock.patch.object(sources, "look_up", return_value=found) as look:
            r = add(" zed.com/careers/77/apply?utm_source=x ")
            self.assertEqual((r.status_code, r.json), (200, {"company": "Zed", "title": "Robotics Intern", "read": True}))
            self.assertIn("https://zed.com/careers/77/apply?utm_source=x", self.lines())
            j, = self.tab("queued").values()
            self.assertEqual((j["title"], j["estimated"], j["apply"]["label"]), ("Robotics Intern", False, "Waiting for Claude"))
            self.assertEqual(add("https://zed.com/careers/77").status_code, 200)        # the same job, not a second one
            self.assertEqual((len(self.tab("queued")), look.call_count), (1, 1))
            self.assertEqual(add(self.a["url"] + "/apply").json["company"], "Acme")     # already listed: no lookup
            self.assertEqual((set(self.tab("queued")), look.call_count), ({j["id"], self.a["id"]}, 1))
            look.return_value = {}
            self.assertEqual(add("https://www.plain.org/x1").json, {"company": "plain.org", "title": "Internship", "read": False})
            self.assertEqual(add("https://www.plain.org/x1", company="Plain", title="Lab Intern").json["title"], "Lab Intern")
        self.set(self.a, "applied")
        self.assertIn("already applied", add(self.a["url"]).json["error"])
        before = self.lines()
        for bad in ("", "hello", "javascript:alert(1)", "file:///c:/x.y", "https://a.com/1\nhttps://b.com/2", "http://[bad"):
            self.assertEqual(add(bad).status_code, 400, bad)
        self.assertEqual(self.lines(), before)
        self.set(j, "")                                                                 # and it can be taken out again
        self.assertNotIn(j["id"], self.tab("queued"))

    def test_add_by_link_needs_folder(self):
        with mock.patch.dict(os.environ, {"JOB_SEARCH_DIR": ""}), mock.patch.object(sources, "look_up") as look:
            self.assertEqual(self.c.post("/api/queue/add", json={"url": "https://z.com/1"}).status_code, 409)
        look.assert_not_called()

    def test_submitting_yourself_updates_tracker(self):
        self.set(self.a, "queued")
        self.track("add", "--set", "company=Acme", "--set", "role=SWE", "--set", "status=Needs you",
                   "--set", "next_step=sign in", "--set", "posting_url=" + self.a["url"])
        self.tab("queued")
        self.assertEqual(self.set(self.a, "applied").status_code, 200)
        self.assertEqual(self.set(self.b, "applied").status_code, 200)   # never queued: gets a row
        rows = self.track("find")["rows"]
        self.assertEqual([(r["status"], r["next_step"]) for r in rows], [("Submitted", "")] * 2)
        self.assertEqual(set(self.tab("applied")), {self.a["id"], self.b["id"]})
        self.assertEqual(self.tab("queued"), {})
        self.assertLess(self.lines().index("# done"), len(self.lines()) - 1)

    def test_remove_and_requeue(self):
        self.set(self.a, "queued"); self.set(self.a, "")
        self.assertIn("# done", self.lines()); self.assertEqual(self.tab("queued"), {})
        self.set(self.a, "queued"); self.set(self.a, "queued")
        self.assertEqual(self.lines(), [self.a["url"]])

    def test_hidden_is_never_applied_to(self):
        self.set(self.a, "queued"); self.set(self.a, "hidden")
        self.assertIn("removed in the dashboard", self.lines()[-1])
        self.assertIn(self.a["id"], self.tab("hidden"))

    def test_skipped_returns_with_reason(self):
        self.set(self.b, "queued")
        (self.dir / "jobs.txt").write_text(f"\n# done\n{self.b['url']}  # x | y | skipped: not a hardware role\n")
        self.assertEqual(self.tab("matches")[self.b["id"]]["apply"]["next_step"], "not a hardware role")

    def test_locked_tracker_changes_nothing(self):
        self.set(self.a, "queued"); before = self.lines()
        with mock.patch.object(bridge, "_tracker", side_effect=bridge.BridgeError("Close it in Excel")):
            r = self.set(self.a, "applied")
        self.assertEqual((r.status_code, r.json["error"]), (409, "Close it in Excel"))
        self.assertEqual(self.lines(), before); self.assertIn(self.a["id"], self.tab("queued"))

    def test_short_link(self):
        v = mk("ML Intern", "https://go.vansh.nyc/1", source="vansh"); store.replace_listings("vansh", [v]); app.invalidate()
        with mock.patch.object(sources, "_resolve", lambda u: "https://real.com/jobs/77"):
            self.set(v, "queued")
        self.assertEqual(self.lines(), ["https://real.com/jobs/77"]); self.assertEqual(set(self.tab("queued")), {v["id"]})

    def test_no_formula_injection(self):
        bad = mk('=HYPERLINK("http://evil")', "https://x.com/jobs/3333"); store.replace_listings("jobicy", [bad]); app.invalidate()
        self.set(bad, "applied")
        self.assertFalse(self.track("find")["rows"][0]["role"].startswith("="))

    def write(self, text):
        (self.dir / "jobs.txt").write_text(text, encoding="utf-8")

    def live(self):
        return bridge._split(self.lines())[0]

    def test_remove_works_when_matched_by_name(self):          # findings 1
        for status in ("", "hidden", "applied"):
            self.setUp()
            self.write("https://acme.com/careers/55  # Acme | Data Intern | NYC\n")
            self.assertIn(self.b["id"], self.tab("queued"))
            self.assertEqual(self.set(self.b, status).status_code, 200)
            self.assertEqual([l for l in self.live() if l.strip()], [], status)
            self.assertEqual(self.tab("queued"), {})

    def test_same_title_other_posting(self):                   # finding 2
        self.set(self.b, "applied")
        self.track("add", "--set", "company=Acme", "--set", "role=Data Intern", "--set", "status=Skipped",
                   "--set", "posting_url=https://x.com/jobs/9999")
        got = self.tab("applied")
        self.assertEqual(got[self.b["id"]]["apply"]["label"], "Submitted")
        # even with the very same link, a later Skipped row can't undo it
        self.track("add", "--set", "company=Acme Corp", "--set", "role=Data Intern", "--set", "status=Skipped",
                   "--set", "posting_url=" + self.b["url"])
        self.assertIn(self.b["id"], self.tab("applied"))

    def test_applied_or_hidden_before_connecting(self):        # finding 3
        store.set_status(self.a["id"], "applied"); store.set_status(self.b["id"], "hidden"); app.invalidate()
        self.write(f"{self.a['url']}\n{self.b['url']}\nhttps://z.com/9\n")
        self.tab("queued"); self.tab("queued")
        self.assertEqual([l for l in self.live() if l], ["https://z.com/9"])
        rows = self.track("find")["rows"]
        self.assertEqual([(r["posting_url"], r["status"]) for r in rows], [(self.a["url"], "Submitted")])
        self.assertIn(self.a["id"], self.tab("applied")); self.assertIn(self.b["id"], self.tab("hidden"))

    def test_wrong_folder_is_left_empty(self):
        store.set_status(self.a["id"], "applied"); app.invalidate()
        self.tab("applied")
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_link_with_fragment(self):                         # finding 4
        h, other = mk("H", "https://x.com/careers#job-12"), mk("I", "https://x.com/careers#job-13")
        self.assertNotEqual(h["id"], other["id"])
        store.replace_listings("jobicy", [h, other]); app.invalidate()
        self.set(h, "queued")
        self.assertEqual(self.lines(), ["https://x.com/careers#job-12"]); self.assertEqual(set(self.tab("queued")), {h["id"]})

    def test_odd_values_are_skipped(self):                     # finding 5
        self.track("add", "--set", "company=Acme", "--set", "role=Data Intern", "--set", "posting_url=" + self.b["url"])
        import openpyxl
        wb = openpyxl.load_workbook(self.dir / "tracker.xlsx"); ws = wb["Applications"]
        ws["C3"], ws["D3"], ws["A3"], ws["L4"], ws["C4"], ws["D4"] = 1234, 55, "A0009", "https://[abc", "Q", "R"
        wb.save(self.dir / "tracker.xlsx")
        self.write("https://[abc\nhttps://z.com/8  # Z | T | NYC | posted 2026-13-01\n")
        state = self.c.get("/api/state")
        self.assertEqual(state.status_code, 200); self.assertIn("unreadable", state.json["apply"]["problem"])
        self.assertIn(self.b["id"], self.tab("queued")); self.assertIn("z.com/8", self.tab("queued"))

    def test_folder_comes_back(self):                          # finding 7
        self.track("add", "--set", "company=Acme", "--set", "role=SWE", "--set", "posting_url=" + self.a["url"])
        self.tab("queued")
        with mock.patch.object(bridge, "folder", return_value=None):
            self.tab("queued")
        self.assertEqual(self.tab("queued")[self.a["id"]]["apply"]["label"], "Ready to submit")

    def test_hide_and_unhide_tracked(self):                    # findings 8, 9
        self.track("add", "--set", "company=New Co", "--set", "role=SWE", "--set", "posting_url=https://new.co/jobs/7777")
        i = next(iter(self.tab("queued")))
        self.set({"id": i}, "hidden")
        self.assertIn(i, self.tab("hidden"))
        self.set({"id": i}, "")
        self.assertIn(i, self.tab("queued"))

    def test_late_click_keeps_later_status(self):              # finding 10
        row = self.track("add", "--set", "company=Acme", "--set", "role=SWE", "--set", "posting_url=" + self.a["url"])["row"]
        self.tab("queued")
        self.track("update", "--id", row["id"], "--set", "status=Online assessment", "--set", "next_step=due Friday")
        j = next(j for j in app._cache or app.matches() if j["id"] == self.a["id"])
        bridge.info[j["id"]] = {"tracker_id": row["id"]}
        bridge.mark_submitted(j)
        got = self.track("find")["rows"][0]
        self.assertEqual((got["status"], got["next_step"]), ("Online assessment", "due Friday"))

    def test_commented_link_is_off(self):                      # finding 11
        self.write(f"# {self.a['url']}\n")
        self.assertEqual(self.tab("queued"), {})
        self.set(self.a, "queued")
        self.assertEqual(self.lines(), [f"# {self.a['url']}", self.a["url"]])

    def started(self, j, status="Needs you"):
        return self.track("add", "--set", "company=Acme", "--set", "role=" + j["title"], "--set", "status=" + status,
                          "--set", "next_step=sign in", "--set", "posting_url=" + j["url"])["row"]

    def test_remove_started_job_and_undo(self):
        self.started(self.a)
        self.assertIn(self.a["id"], self.tab("queued"))
        self.assertEqual(self.set(self.a, "").status_code, 200)
        self.assertEqual(self.tab("queued"), {})
        self.assertEqual(self.track("find")["rows"][0]["status"], "Skipped")
        self.assertTrue(self.tab("matches")[self.a["id"]]["apply"]["removed"])
        self.assertEqual(self.set(self.a, "queued").status_code, 200)
        self.assertEqual(self.tab("queued")[self.a["id"]]["apply"]["next_step"], "sign in")

    def test_clear_queue(self):
        self.started(self.a); self.set(self.b, "queued")
        lines = self.lines() + ["https://z.com/9  # Zed | Web Intern | NYC", "", "# done", "https://old.com/1"]
        self.write("\n".join(lines) + "\n")
        self.assertEqual(len(self.tab("queued")), 3)
        # Claude submits one after the page was loaded: clearing must not undo that
        sent = self.started(mk("Sent Intern", "https://s.com/jobs/8888"), "Ready to submit"); self.tab("queued")
        app.matches(); jobs = [j for j in app.matches() if j["status"] == "queued"]
        self.track("update", "--id", sent["id"], "--set", "status=Submitted")
        bridge.remove(jobs)
        self.assertEqual(next(r for r in self.track("find")["rows"] if r["id"] == sent["id"])["status"], "Submitted")
        self.assertEqual(self.c.post("/api/queue/clear").status_code, 200)
        self.assertEqual(self.tab("queued"), {}); self.assertEqual(len(self.tab("applied")), 1)
        self.assertEqual([l for l in self.live() if l], []); self.assertEqual(self.lines()[-1], "https://old.com/1")
        self.set(self.b, "queued"); self.assertEqual(set(self.tab("queued")), {self.b["id"]})

    def test_clear_with_tracker_locked(self):
        self.started(self.a); self.set(self.b, "queued"); self.tab("queued"); before = self.lines()
        with mock.patch.object(bridge, "_tracker", side_effect=bridge.BridgeError("Close it in Excel")):
            self.assertEqual(self.c.post("/api/queue/clear").status_code, 409)
        self.assertEqual(self.lines(), before); self.assertEqual(len(self.tab("queued")), 2)

    def test_autofill(self):
        go = lambda text: self.c.post("/api/autofill", json={"text": text}).status_code
        with mock.patch.object(autofill, "start", return_value=True) as start, mock.patch.object(autofill, "claude", return_value="c.exe"):
            self.assertEqual(self.c.get("/api/jobs?tab=queued").json["ask"], "")
            self.set(self.a, "queued")
            ask = self.c.get("/api/jobs?tab=queued").json["ask"]
            self.assertIn("Apply to 1 job from jobs.txt", ask); self.assertIn("Don't submit", ask)
            self.assertEqual(go("my own words"), 200)
            self.assertEqual(start.call_args.args, (self.dir, "my own words"))      # sent as written
            self.assertEqual([go(""), go("--dangerous-flag")], [400, 400])
            held = autofill._lock()
            self.assertTrue(self.c.get("/api/state").json["apply"]["autofilling"])
            self.assertEqual(go("again"), 409)
            held.close(); self.assertFalse(autofill.running())

    def test_request_uses_the_extension_and_attaches_a_resume(self):
        (store.DATA / "resumes").mkdir(exist_ok=True)
        (store.DATA / "resumes" / "x.pdf").write_bytes(b"%PDF one")
        saved = {"path": "x.pdf", "filename": "My_Resume (5).pdf"}
        spare = bridge.share_resume(self.dir, saved)
        self.assertEqual((self.dir / spare).name, "My_Resume.pdf")
        (store.DATA / "resumes" / "x.pdf").write_bytes(b"%PDF two")
        bridge.share_resume(self.dir, saved)
        self.assertEqual((self.dir / spare).read_bytes(), b"%PDF two")              # follows your latest resume
        self.assertEqual(bridge.share_resume(self.dir, {"path": "x.txt", "filename": "x.txt"}), "")
        self.assertEqual(bridge.share_resume(self.dir, {"path": "gone.pdf", "filename": "g.pdf"}), "")
        ask = autofill.suggested(20, spare)
        for part in ("Fill with AutoInternship", "whatever is still blank", spare, "file upload"):
            self.assertIn(part, ask)
        self.assertLess(len(ask), 2000)                                             # the page's limit
        self.assertNotRegex(ask.lower(), r"\bfill all\b|\bauto\b")                  # those words change what Claude may do

    def test_claude_can_build_resume_pdfs(self):
        with mock.patch.object(autofill, "subprocess") as sp, mock.patch.object(autofill, "running", return_value=True):
            autofill.start(self.dir, "hello")
        path = sp.Popen.call_args.kwargs["env"]["PATH"].split(os.pathsep)
        self.assertEqual(path[:2], [str(autofill.get_tectonic.HOME), os.path.dirname(sys.executable)])

    def test_tectonic_download_is_verified(self):
        gt = autofill.get_tectonic
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gt, "HOME", Path(t) / "tt"), mock.patch.object(gt.requests, "get") as get:
            get.return_value.content = b"not the real file"
            with self.assertRaises(ValueError):
                gt.install()
            self.assertFalse(gt.installed())

    def test_claude_keeps_your_permission_mode(self):
        with mock.patch.object(autofill.subprocess, "Popen") as p, mock.patch.object(autofill, "keep_awake") as awake:
            p.return_value.returncode = 0
            autofill.main("c.exe", "hello")
        self.assertEqual(p.call_args.args[0], ["c.exe", "--chrome", "--name", "Internship autofill", "hello"])
        self.assertEqual([c.args for c in awake.call_args_list], [(True,), (False,)])
        self.assertFalse(autofill.running())

    def test_sponsorship_warning(self):
        for text, want in (('{"needsSponsorship": ""}', "sponsorship"), ('{"needsSponsorship": "No"}', ""), ("{", "can't be read")):
            (self.dir / "jobs.txt").write_text(""); (self.dir / "profile.json").write_text(text)
            hint = bridge.profile_hint(self.dir)
            self.assertTrue(want in hint if want else not hint, hint)

    def test_open_tabs(self):
        self.set(self.a, "queued"); self.set(self.b, "queued")
        found = ("Chrome", "chrome.exe", "Profile 1")
        with mock.patch.object(browser, "find", return_value=found), mock.patch.object(browser, "subprocess") as sp:
            p = sp.Popen
            self.assertEqual(self.c.post("/api/open", json={"queue": True}).json, {"opened": 2})
            cmd = p.call_args.args[0]
            self.assertEqual(cmd[:3], ["chrome.exe", "--profile-directory=Profile 1", "--new-window"])
            self.assertEqual(set(cmd[3:]), {self.a["url"] + "/apply", self.b["url"]})
            # Claude already filled this one in a tab: a second, blank form would only confuse
            self.track("add", "--set", "company=Acme", "--set", "role=SWE", "--set", "status=Ready to submit",
                       "--set", "posting_url=" + self.a["url"], "--set", "folder=Applications/x")
            self.assertEqual(self.c.post("/api/open", json={"queue": True}).json, {"opened": 1})
            self.assertEqual(self.c.post("/api/open", json={"id": self.a["id"]}).json, {"opened": 1})
            self.assertEqual(self.c.post("/api/open", json={"id": "nope"}).status_code, 404)
        (self.dir / "Applications/x").mkdir(parents=True)
        self.assertEqual(bridge.files_folder(self.a), (self.dir / "Applications/x").resolve())
        bridge.info[self.a["id"]]["folder"] = "../.."
        self.assertIsNone(bridge.files_folder(self.a))

    def begun(self, j, **kw):
        self.set(j, "queued")
        row = {"company": j["company"], "role": j["title"], "status": "Needs you", "posting_url": j["url"], **kw}
        out = self.track("add", *[x for k, v in row.items() for x in ("--set", f"{k}={v}")])["row"]
        self.tab("queued")
        return out

    def test_delete_unfinished_applications(self):
        post = lambda **kw: self.c.post("/api/queue/delete", json=kw)
        c = mk("Web Intern", "https://x.com/jobs/3333"); store.replace_listings("simplify", [self.a, self.b, c]); app.invalidate()
        row = self.begun(self.a); self.begun(self.b); self.set(c, "queued")
        self.assertEqual(post(id=c["id"]).status_code, 404)                         # Claude hasn't started it
        self.assertEqual(post(id=self.a["id"]).json, {"deleted": 1})
        self.assertEqual(set(self.tab("queued")), {self.b["id"], c["id"]})
        self.assertIn(self.a["id"], self.tab("hidden")); self.assertNotIn(self.a["id"], self.tab("matches"))
        self.assertEqual(self.track("find", "--id", row["id"])["rows"][0]["status"], "Skipped")
        self.assertEqual(post().json, {"deleted": 1})                               # all of them; the waiting one stays
        self.assertEqual(set(self.tab("queued")), {c["id"]})
        self.assertEqual(post().status_code, 404)
        self.set(self.a, "queued")                                                  # and it can be undone
        self.assertEqual(self.tab("queued")[self.a["id"]]["apply"]["label"], "Needs you")

    def test_delete_never_hides_one_you_submitted(self):
        row = self.begun(self.a)
        jobs = app.matches()
        self.track("update", "--id", row["id"], "--set", "status=Submitted")
        with mock.patch.object(app, "matches", return_value=jobs):
            self.c.post("/api/queue/delete", json={"id": self.a["id"]})
        self.assertIn(self.a["id"], self.tab("applied"))

    def test_view_tailored_resume(self):
        url = "/api/jobs/resume?id=" + self.a["id"]
        self.assertEqual(self.c.get(url).status_code, 404)
        self.begun(self.a, folder="Applications/x")
        d = self.dir / "Applications/x"; (d / "resume-src").mkdir(parents=True)
        self.assertEqual(self.c.post(url).status_code, 404)
        (d / "resume-src/main.tex").write_text("\\documentclass{article}"); (d / "Jo_Resume_Acme_Overleaf.zip").write_bytes(b"")
        def build(cmd, **kw):
            Path(cmd[cmd.index("--out") + 1]).write_bytes(b"%PDF made"); return mock.Mock(stdout="", stderr="")
        with mock.patch.object(bridge.get_tectonic, "installed", return_value=True), mock.patch.object(bridge.subprocess, "run", side_effect=build) as run:
            self.assertEqual(self.c.post(url).json, {"name": "Jo_Resume_Acme.pdf"})
            got = self.c.get(url); self.assertEqual((got.data, got.mimetype), (b"%PDF made", "application/pdf")); got.close()
            self.assertEqual(run.call_count, 1)                                     # built once, then reused
        (d / "Jo_Resume_Acme.pdf").unlink()
        with mock.patch.object(bridge.get_tectonic, "installed", return_value=True), mock.patch.object(bridge.subprocess, "run", return_value=mock.Mock(stdout="", stderr="bad")):
            self.assertIn("couldn't be turned into a PDF", self.c.post(url).json["error"])

    def test_folder_button(self):
        pick = lambda out, code=0: mock.patch.object(bridge.subprocess, "run", return_value=mock.Mock(stdout=out, returncode=code))
        with mock.patch.dict(os.environ):
            del os.environ["JOB_SEARCH_DIR"]
            store.put("job_folder", str(self.dir))
            other = tempfile.mkdtemp()
            with pick(""):                                   # cancelled: keeps the current folder
                self.assertEqual(self.c.post("/api/folder/pick").json, {"chosen": False})
            self.assertEqual(bridge.folder(), self.dir)
            with pick(other + "\n"):
                self.assertEqual(self.c.post("/api/folder/pick").json, {"chosen": True})
            self.assertEqual(bridge.folder(), Path(other))
            self.assertIn("Check that it's the right one", bridge.profile_hint(bridge.folder()))
            with pick("", 1):
                self.assertEqual(self.c.post("/api/folder/pick").status_code, 400)

    def test_folder_must_exist(self):
        self.assertEqual(self.c.put("/api/folder", json={"path": "C:/nope/nope"}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
