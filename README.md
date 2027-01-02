# RoleRadar

RoleRadar is a job-hunting agent for one person that runs on your own computer. Give it your resume, and it finds
jobs that fit, scores each one with evidence, applies where it can, and keeps track of your applications.

It is set up mainly for jobs in India, and remote jobs.

> [!WARNING]
> **If you allow it, the agent sends real applications without asking first.** It is off until you choose it on the welcome page,
> and you can change it in Settings, under **Apply to jobs without asking me**. Never allow it if you try the app with a sample
> resume.

## What it does

Two agents work side by side. The **job agent** finds, scores and applies to jobs. The **email agent** only reads your email, if
you allow it: it updates your applications, and gives the jobs in job alerts to the job agent.

- **Reads your resume** (PDF or DOCX) for your job titles, city, experience and skills. You can change them in Settings.
- **Finds jobs every hour** while the app is open, from official job APIs, and lists the newest first. Jobs posted more
  than 30 days ago are left out. Job alert emails are read every hour too, if you allow it.
- **Opens searches on other sites** in your browser: Naukri, LinkedIn, Indeed and Instahyre, already filtered by the
  roles and places you tick and, where the site takes it, your experience. The agent may not search these sites itself.
- **Scores each job from 0 to 100** with fixed rules. You see the resume line behind each match, and what is missing.
  An LLM may read the job text, but it never sets the score.
- **Applies by itself** on public forms that need no account. All other jobs are listed for you, with the reason.
  Where it can, it opens the form with your resume attached and your details filled in. It checks and corrects what the site
  read from your resume, and outlines what is left for you. You press Submit.
- **Answers form questions** from your resume and your saved answers. If you use Claude, it also answers questions that need
  reading, and each answer must be backed by words from your details. General questions are looked up on the web.
- **Looks up salaries** on the web when a posting leaves them out, with a link to the source. This needs Claude.
- **Tracks applications** by date and status. If you allow it, it reads the Gmail inbox of the address in your resume once
  a week, and updates the status from the emails you got.

## Install it

[Releases](https://github.com/rohan-hulage/RoleRadar/releases) has one line to paste for Mac and one for Windows. It installs RoleRadar with everything it needs except
Google Chrome, which fills in application forms. No person has used it on Windows yet, only GitHub's test computers.

## Run it from its code

You need:

- [uv](https://docs.astral.sh/uv/getting-started/installation/), which also installs Python if you don't have 3.12 or newer
- [Node.js](https://nodejs.org/) 22.22 or newer
- Google Chrome, only for filling in application forms

1. Get the code and build the web pages:

   ```bash
   git clone https://github.com/rohan-hulage/RoleRadar.git
   cd RoleRadar
   npm --prefix frontend ci
   npm --prefix frontend run build
   ```

2. Start the app:

   ```bash
   uv run roleradar serve
   ```

3. Open <http://localhost:8000>. The welcome page asks for your resume, shows what was read from it, and lets you choose
   whether the agent may apply by itself. Then the first search starts.

No keys or accounts are needed to start. Press Ctrl+C to stop. If port 8000 is in use, add `--port 8001`.

### Commands

| Command | What it does |
|---|---|
| `roleradar start` | Runs it without a window and opens its page. You can close the terminal |
| `roleradar stop` | Stops it, once it has finished what it is doing |
| `roleradar status` | Says if it is running, and where your data is |
| `roleradar at-login on` | Starts it whenever you log in. `off` ends that |
| `roleradar update` | Installs the newest release, after copying your data. Only for an installed copy |
| `roleradar remove` | Removes an installed copy. It asks if your data should be deleted too |

Put `uv run` in front when you run it from its code, as above. Only one copy can use the same data at a time.

GitHub tries the installers and these commands on its own Windows and Mac computers after each push. [INSTALLER_PLAN.md](docs/INSTALLER_PLAN.md)
says what was tried, and what was not.

## Optional setup

Copy `.env.example` to `.env` for keys and settings, and never commit `.env`.

| To get | Set up | Guide |
|---|---|---|
| Salaries looked up on the web, and more form questions answered | Claude Code with a paid Claude plan, or the Claude API | [CLAUDE_SETUP.md](docs/CLAUDE_SETUP.md) |
| Jobs read by Claude, for more accurate scores | The Claude API, which is billed by use | [CLAUDE_SETUP.md](docs/CLAUDE_SETUP.md) |
| Jobs from Naukri, LinkedIn, Indeed, Cutshort and similar sites | Their job alert emails, and Gmail or `.eml` files | [EMAIL.md](docs/EMAIL.md) |
| Application status from your emails | Gmail, read-only | [EMAIL.md](docs/EMAIL.md) |
| More jobs in Indian cities | A free Adzuna key | [SOURCES.md](docs/SOURCES.md) |
| An agent that works while your computer is off | A small Linux server. Prepared, not tried on a real one yet | [SERVER.md](docs/SERVER.md) |

Without Claude, jobs are read with simple rules, so scores are rougher.

## Where jobs come from

You do not choose job sources. The agent has a list to start with, and finds more by itself.

- **Company job boards** on Greenhouse, Lever, Ashby, Keka, Zoho Recruit and Teamtailor. A built-in list covers companies hiring in India. The agent also
  checks each company it comes across, for example in a job alert, for a job list of its own.
- **Foundit** (formerly Monster India), from the index of open jobs that it publishes for programs. It gives the title, company
  and city, but no description, so these jobs have no score.
- **Job APIs:** Himalayas, Jobicy, Arbeitnow, Remote OK, and Adzuna if you add its key.
- **Job alert emails** from Naukri, LinkedIn, Indeed, Cutshort, Instahyre, Foundit, Hirist and Wellfound. RoleRadar never
  visits or scrapes these sites.

[SOURCES.md](docs/SOURCES.md) lists what each source allows, and which ones were left out.

## Limits

- Most jobs are left for you to send. When 46 companies' forms were opened on 25 December 2026, 44 had a bot check, and
  the agent never answers one. Keka forms have one too. Those on Zoho Recruit and Teamtailor that were tried did not.
- Forms on Keka, Zoho Recruit and Teamtailor were tried with a made-up resume, and none was sent. The first real application there
  may show something new. The Activity page says so if a site did not confirm it.
- It never signs in to job sites, asks for a job site password, or messages recruiters.
- It answers a form only from your resume, settings and answers you saved. Agreements, salary, your right to work and
  personal questions are yours to answer once, and are then reused.
- Job alert emails do not say when a job was posted, so those jobs are sorted by the day the email came. An older
  job can be among them, unless the company's own job list shows its date.
- Claude's answers on forms, and its web searches for general questions, have been tested only with made-up replies.
- Adzuna has been tested only with made-up data. Reading email was tried on one real Gmail inbox. It uses fixed rules, so an
  email with unusual wording can be missed.
- A salary found on the web is an estimate, often for a similar role.

## Your data

Your resume, jobs, applications and saved answers stay in `data/` on your computer, which Git ignores. An installed copy keeps
them in your own user folder, and `roleradar status` shows where. The app has no
login, so it accepts connections from your computer only. These things leave it:

- **Job searches:** your job titles, country and level, to Himalayas, Jobicy and Adzuna only.
- **Finding job sources:** names of companies from job alerts and job boards, to Greenhouse, Lever, Ashby, Keka, Zoho Recruit and Teamtailor. Companies you applied to are not looked up for that reason.
- **Applications:** your resume, contact details and saved answers, to the company you apply to. The resume is uploaded first, so
  a company can have it even if the agent then finds a question it cannot answer and leaves the form to you.
- **Gmail, if you allow it:** requests to read your own inbox, to Google only.
- **Claude, if you set it up:** the text of jobs, and the company, role, place and experience for salaries. If you allow it in
  Settings, form questions, the text of your resume and your saved answers too, without your name, contact details or salary. A web
  search for a general question gets only the company's name and the question.

## Development

Built with Python, FastAPI, LangGraph, Pydantic and SQLite, and React, TypeScript and Tailwind.

```bash
uv run pytest                           # tests; the form tests need Google Chrome
npm --prefix frontend run typecheck
npm --prefix frontend run dev           # http://localhost:5180, with the app running on port 8000
```

| Folder | Contents |
|---|---|
| `src/roleradar/` | The two agents and the web API |
| `frontend/` | The web pages |
| `config/` | Example preferences |
| `samples/` | Fictional resumes, jobs and alert emails |
| `tests/` | Tests, which need no keys |
| `docs/` | Design and setup guides |

[DESIGN.md](docs/DESIGN.md) explains how jobs are found, scored and applied to.

## Licence

[MIT](LICENSE). You may use, change and share the code if you keep the copyright notice. It comes without any warranty.
