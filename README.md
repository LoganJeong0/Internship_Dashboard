# Internship Dashboard

Upload a resume; the dashboard saves it, collects internship listings, and ranks them by fit.

**Start:** double-click `run.bat` (first run takes a minute to set up), or:

    pip install -r requirements.txt
    python app.py            # then open http://127.0.0.1:5000

**Stop or restart:** use the buttons at the top right of the page. Running `run.bat` again also
replaces a copy that is already open.

**Tests:** `python -m unittest discover tests`

## Where listings come from

| Source | What it adds |
|---|---|
| SimplifyJobs, vanshb03, speedyapply and Zapply GitHub lists | Thousands of tech, data, hardware, quant and product internships |
| Greenhouse, Ashby, Lever and SmartRecruiters company boards | Every internship, in any field, at companies seen in those lists |
| [Himalayas](https://himalayas.app/jobs) and Jobicy | Remote roles, in any field |
| [intern-list.com](https://www.intern-list.com/) | Its owner, Jobright, publishes its lists on GitHub every hour, in 17 fields. The newest roles come from here |
| Canadian tech list (off by default) | Canada |
| Arbeitnow (off by default) | Germany |

The dashboard scans at startup and then every hour while it's running (turn that off under **Sources**).
Each Jobright list shows only its newest 100 jobs, so a scan also reads the versions published since the
last one, up to about six days back. Jobs are kept for 14 days after they were posted. Their links open
the job on Jobright, where **Apply** leads to the company. Jobright gives only the day a job was
posted, so its times are estimated from when the job first appeared on the list.

**Country** (United States by default) hides listings that are only in other countries. Ones that don't
name a place, such as "Remote", stay in. **Posted** and **Newest first** use each listing's posting date.

LinkedIn, Indeed, Glassdoor and Handshake forbid or block scraping, so the sidebar links to them instead.
(Handshake's terms rule out collecting job descriptions with scripts, even from its public pages.)

The numbers at the top of the page are shortcuts: click one to see the listings it counts.

## How fit is scored

Each scan reads the full description of the most promising listings (up to 300, plus 60 on
Workday, which limits request rates). Later scans continue down the list.

- With a description: 50% skills in common, 40% how well the role matches your field, 10% baseline.
- Title only: an estimate shown as `~52`, never above 65.
- Listings that ask for a different degree level are halved.

Skills come from a fixed list in `matcher.py`; add to `_S` there to teach it new ones.

## Applying with AutoInternshipClaude

The dashboard works with [AutoInternshipClaude](https://github.com/pqthangv/AutoInternshipClaude)
through its job-search folder (found automatically if it's `Documents/Job-Search`; otherwise set it
in the sidebar).

1. Press **Queue to apply** on a listing. Its link goes to the top of `jobs.txt`.
2. In the **Queue** tab, pick one way to fill the forms. Both give each job its own tab:
   - *Claude fills them:* check the request and press **Start Claude**. Claude Code opens in its own
     window, tailors a resume for each job, fills the forms and stops before Submit. "Before you walk
     away" on the page lists the choices that let it run without you.
   - *You fill them:* press **Open all forms in tabs**, then Alt+Shift+F in each tab.

   The request tells Claude to click **Fill with AutoInternship** first, fill in what's
   still blank afterwards, and attach the resume PDF. Turn off other autofill extensions such as
   Jobright: its sidebar covers that button.

   Forms open in the Chrome (or Edge) profile that has the AutoInternship extension.
3. The **Queue** tab shows each one as Ready to submit or Needs you. Submit it, then press
   **I submitted it**. It moves to **Applied** and `tracker.xlsx` is updated.

   **View resume** shows the one Claude tailored (making the PDF if it's missing), **Open folder** shows
   everything it saved, and **Delete** gives up on an application: it's marked Skipped in the tracker and
   its listing goes to Hidden. The saved files are kept.

If you ask Claude to submit for you, jobs move to Applied on their own. Later changes in the tracker
(interviews, offers) show up there too. Jobs you hid or already applied to are taken out of
the live part of `jobs.txt`, and applications missing from the tracker are added to it. **Remove from queue** and **Clear queue** move jobs below `# done`, and mark any Claude had started
as Skipped in the tracker; **Queue to apply** puts them back. Nothing is deleted, and the
previous `jobs.txt` is kept as `data/jobs.txt.bak`.

LaTeX resumes need a compiler to become PDFs. `run.bat` downloads
[Tectonic](https://tectonic-typesetting.github.io/) once to `%LOCALAPPDATA%\InternshipDashboard\tectonic`,
and **Start Claude** makes it available to Claude. It isn't on your system PATH, so Claude started any
other way won't find it. If a tailored PDF can't be made, Claude attaches the copy of your saved resume
that the dashboard keeps in `Untailored resume` in the job-search folder.

`vendor/tracker.py` and `vendor/build_resume.py` are AutoInternshipClaude's own scripts (MIT license), used so
both programs lock the spreadsheet and build resumes the same way.

## Appearance

**Appearance** at the top right has six themes, light and dark mode, and pickers for your own colors.
The choice is remembered by the browser you make it in.

## Your data

Everything stays in `data/` (resumes and `dashboard.db`). The dashboard never sends your resume anywhere;
AutoInternshipClaude does give it to Claude and to the employers you apply to.
Note that if this folder is inside OneDrive, `data/` syncs to your OneDrive too. Set the
`DASHBOARD_DATA` environment variable to keep it elsewhere.
