# Internship Dashboard

A personal dashboard that runs on your own computer. Give it your resume and it collects internship
listings, scores how well each one fits you, and keeps track of what you've saved and applied to.

It can also work with [AutoInternshipClaude](https://github.com/pqthangv/AutoInternshipClaude), so that
Claude tailors your resume and fills in the application forms, and you check and submit them.

- [Set up the dashboard](#set-up-the-dashboard)
- [Find internships](#find-internships)
- [Set up form filling (optional)](#set-up-form-filling-optional)
- [Apply to your queue](#apply-to-your-queue)
- [Problems and fixes](#problems-and-fixes)
- [How it works](#how-it-works)
- [Your data](#your-data)

## Set up the dashboard

You need Windows and Python 3.12 or newer.

1. **Install Python** from [python.org](https://www.python.org/downloads/). In the installer, tick
   **Add python.exe to PATH**.
2. **Get the project.** On GitHub, choose **Code > Download ZIP** and extract it, or run:

       git clone https://github.com/LoganJeong0/Internship_dashboard.git

3. **Double-click `run.bat`.** The first start takes a minute or so while it installs what it needs. The
   dashboard then opens at http://127.0.0.1:5000. Keep the black window open while you use it.
4. **Upload your resume** (PDF, DOCX, TXT or MD, up to 10 MB), or paste its text. The first scan starts by
   itself and takes a few minutes.
5. **Check the sidebar.** Correct your skills, degree and target roles if the dashboard misread them.
   They decide your scores.

From then on, double-click `run.bat` to start. Use **Restart** and **Shut down** at the top right of the page.
If a copy is already running, `run.bat` replaces it.

## Find internships

1. **Start with the big numbers** at the top. Click one to see the listings it counts, such as everything
   posted in the past 24 hours. This replaces your current filters.
2. **Narrow the list:**
   - **Posted** and **Sort by > Newest first** show the latest roles, grouped by day.
   - **Country** starts on United States. Listings that don't name a place, such as "Remote", still show.
   - **City or state** takes several places separated by commas: `California, NYC, remote`.
   - **Minimum fit** starts at 40+. Set it to **Any** to see every new listing.
3. **Read the score.** The ring shows fit out of 100. A paler ring with `~` is a guess from the job title alone.
   Ticked skills are on your resume; outlined ones are in the listing but not on your resume.
4. **Sort what you find:** **Save** it for later, **Hide** it, or press **Applied** if you applied yourself.
   Each has its own tab, and **Move back** undoes a choice.

The dashboard scans when it starts and then every hour while it's running. **Scan for new listings** does it
now. To change where listings come from or turn off hourly scans, open **Sources** in the sidebar.

**Appearance** at the top right has six themes, light and dark modes, and pickers for your own colors.

## Set up form filling (optional)

Skip this section if you only want to find and track internships.

You need Google Chrome, a paid Claude plan, and
[Claude Code](https://code.claude.com/docs/en/overview) (the VS Code extension is enough). Claude Code is only
for having Claude fill the forms. You can also fill them yourself with the browser extension alone.

1. **Install the AutoInternship extension** from the
   [Chrome Web Store](https://chromewebstore.google.com/detail/autointernship/cdfkbdkmandhnmaejaknimdhepipbpin).
   On its profile page, fill in your details, answer the visa sponsorship question and save your resume.
2. **Install Claude in Chrome** from the Chrome Web Store, in the same Chrome profile, and sign in
   ([help](https://support.claude.com/en/articles/12012173-get-started-with-claude-in-chrome)).
3. **Add the two AutoInternshipClaude skills**, `internship-application` and `internship-tracker`, by
   following [its install steps](https://github.com/pqthangv/AutoInternshipClaude#install).
4. **Make a job-search folder**, for example `Documents\Job-Search`, containing:
   - `resume\`: your Word resume, or your Overleaf project downloaded as **Source** and unzipped.
   - `profile.json`: press **Download backup** on the extension's profile page. The name must be exactly
     `profile.json`, not `profile (1).json`.
   - `jobs.txt`: an empty text file. The dashboard adds links to it.
5. **Connect the folder.** In the dashboard's sidebar, under **AutoInternshipClaude**, press
   **Choose folder…** and pick it. If something is missing, a message appears there. Listings now have a
   **Queue to apply** button.
6. **Turn off other autofill extensions**, such as Jobright, at `chrome://extensions`. Jobright's sidebar
   covers the button Claude needs to click.

## Apply to your queue

Try one or two jobs first, and watch them through.

1. Press **Queue to apply** on each listing you want.

   For a job the dashboard didn't find, open the **Queue** tab and paste its address under **Add an application
   by link**. The company and job title are read from the page where possible. If they can't be, type them in and
   add the link again.
2. Open the **Queue** tab and choose one way to fill the forms. Each job gets its own browser tab.

   **Claude fills them**
   1. Read the request in the box and edit it if you like. As written, Claude fills up to 20 forms, drafts
      answers to written questions and doesn't submit anything.
   2. Press **Start Claude**. It opens in its own window and may ask permission for some steps.
   3. To leave it running, open **Before you walk away** and follow the list there.

   **You fill them**
   1. Press **Open all forms in tabs**.
   2. Press **Alt+Shift+F** in each tab. The extension fills in your saved answers and attaches the resume
      saved in it. This uses no Claude, and the resume isn't tailored.

3. **Check every form before you submit it.** Look at the attached resume, any written answers, and the work
   authorization and sponsorship questions. Sign-ins and CAPTCHAs are left to you.
4. Submit it on the company's site, then press **I submitted it**. The job moves to **Applied** and your
   `tracker.xlsx` is updated.

Buttons for jobs in the queue:

| Button | What it does |
|---|---|
| **Open form** | Opens the application |
| **View resume** | Shows the resume Claude tailored, making the PDF if it's missing |
| **Open folder** | Shows everything Claude saved for that application |
| **Remove from queue** | Puts the listing back in Matches |
| **Delete** | Gives up on an application Claude started: it's marked Skipped in the tracker, and the listing goes to Hidden. Its files are kept |
| **Clear queue** | Removes every job from the queue |

## Problems and fixes

| Problem | Fix |
|---|---|
| `run.bat` says setup failed | Check that `python --version` shows 3.12 or newer. If you've just installed Python, close the window and try again |
| There's no **Queue to apply** button | Connect your job-search folder in the sidebar |
| An action fails because `jobs.txt` or `tracker.xlsx` is open | Close the file, then try again |
| **Start Claude** is disabled | Claude Code wasn't found, or Claude's window from an earlier run is still open |
| Forms open but don't fill | Use the Chrome profile that has the AutoInternship extension, and turn off other autofill extensions |
| Few new listings show up | Set **Minimum fit** to **Any** and **Posted** to a longer time |
| A source couldn't be reached | Its earlier listings are kept. The next scan tries again |
| The page is slow just after starting | Scoring thousands of listings can take 15 seconds or so. After that it's quick |

## How it works

### Where listings come from

| Source | What it adds |
|---|---|
| [intern-list.com](https://www.intern-list.com/) (Jobright's GitHub lists) | The newest roles, updated about every hour, in 17 fields |
| SimplifyJobs, vanshb03, speedyapply and Zapply GitHub lists | Tech, data, hardware, quant and product internships |
| Greenhouse, Ashby, Lever and SmartRecruiters company boards | Internships in any field, at companies found in the other lists |
| [Himalayas](https://himalayas.app/jobs) and Jobicy | Remote roles |
| Canadian tech list (off by default) | Canada |
| Arbeitnow (off by default) | Germany |

- **Jobright listings** open on Jobright first, and you continue to the company from there. They're kept for 14
  days after posting, so some may have closed. Their posting times are estimates, because the lists give only
  the day.
- **LinkedIn, Indeed, Glassdoor and Handshake** aren't collected, because they forbid or block scraping. The
  sidebar links to all of them except Glassdoor.

### How fit is scored

- **With a full description:** 50% skills in common, 40% how well the role matches your field, and a 10% baseline.
- **From the title only:** an estimate shown with `~`, never above 65.
- **A different degree level** halves the score.

Each scan reads up to 300 full descriptions, plus 60 on Workday, starting with your most promising listings.
Later scans continue down the list. Jobright listings come without descriptions, so they stay estimates.

Skills come from a fixed list. To teach it a new one, add it to `_S` in `matcher.py`.

### How it works with AutoInternshipClaude

The two programs share your job-search folder. The dashboard adds queued links to the top of `jobs.txt`, and
reads progress from `tracker.xlsx`. It also makes some changes by itself:

- Jobs you've hidden or already applied to move below `# done` in `jobs.txt`, so Claude skips them.
- Applications missing from the tracker are added to it.
- A copy of your saved resume goes in `Untailored resume`, for Claude to attach if a tailored PDF can't be made.

It doesn't delete links, and the previous `jobs.txt` is kept as `data\jobs.txt.bak`.

LaTeX resumes need [Tectonic](https://tectonic-typesetting.github.io/) to become PDFs. `run.bat` downloads it
for you. Only the dashboard and **Start Claude** can find that copy, so a Claude window you open yourself may not
be able to make PDFs.

### For developers

Run the tests from the project folder. They don't need the internet:

    "%LOCALAPPDATA%\InternshipDashboard\venv\Scripts\python.exe" -m unittest discover tests

That's for Command Prompt. In PowerShell, start the line with `&` and use `$env:LOCALAPPDATA` in place of
`%LOCALAPPDATA%`.

| Setting (environment variable) | What it changes |
|---|---|
| `DASHBOARD_DATA` | Where your data is kept (default: `data` in this folder) |
| `JOB_SEARCH_DIR` | The job-search folder, overriding the one chosen on the page |
| `PORT` | The port the page runs on (default: 5000) |

`vendor/` holds two scripts from AutoInternshipClaude, used under its
[MIT license](vendor/LICENSE-AutoInternshipClaude).

## Your data

- Your resume, listings and choices are stored in `data\`. Git ignores that folder, so they aren't uploaded with
  the code.
- The dashboard never sends your resume to a job site. If you use form filling, Claude reads your resume and
  profile, and employers receive what you submit.
- If this project is inside OneDrive, `data\` syncs there too. Set `DASHBOARD_DATA` to another folder to avoid that.
