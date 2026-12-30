# RoleRadar design

An app for one job hunter, on their own computer. It finds jobs that fit their resume,
applies by itself where it can, and keeps track of every application.

```mermaid
flowchart LR
    R[Your resume] --> F[Find and score jobs, every hour]
    F --> J[Jobs page]
    F --> A{Can the agent finish the form?}
    A -->|yes| C[Agent applies]
    A -->|no| Y[Listed for you, with the reason and a filled-in form]
    C --> T[Applied jobs, by date]
    Y -->|you send it| T
    F --> P[Salary search on the web, with Claude]
    P --> J
    M[Your Gmail, read-only, if you allow it] --> E[Email agent]
    E -->|once a week: received, interview, offer, rejected| T
    E -->|every hour: jobs in alerts from Naukri, LinkedIn and others| F
```

There are two agents, each with its own queue and schedule, so neither waits for the other:

- The **job agent** finds and scores jobs, applies, and fills in forms for you.
- The **email agent** only reads email. It updates your applications, and gives the jobs in alerts to the job agent.

Both follow fixed steps in code. No LLM decides what they do next.

## Code

| Part of `src/roleradar/` | What it does |
|---|---|
| `profile.py`, `places.py`, `roles.py` | Reads titles, city, education and skills from the resume, and decides whether a place or a kind of work suits you |
| `sources/` | Official job APIs, with retries and a cache. `companies.py` lists companies hiring in India |
| `email_agent.py`, `mail/` | The email agent, with its read-only Gmail connection, job alert reader and application update reader |
| `intake.py`, `graph.py` | The LangGraph workflow: duplicates, shortlist, extraction, evidence, score |
| `evidence.py`, `scoring.py` | The resume line behind each requirement, and the score. Plain Python, no LLM |
| `safety.py`, `grounding.py` | Withhold hidden instructions, and drop job facts the text does not support |
| `experience.py`, `pay.py` | The experience a job asks for, and what it pays: stated, or reported on the web |
| `llm/` | The Claude API, Claude Code for salaries, form questions and look-ups, and the free mock |
| `autopilot.py` | Decides which jobs the agent applies to, and gives the reason for the others |
| `applicant.py`, `choices.py` | Answers for forms by rules, and the offered choice that says the same |
| `assistant.py` | Asks Claude about the other questions, and checks each answer against your details |
| `apply.py` | The agent that opens a form, attaches the resume and fills it in |
| `applications.py`, `matches.py` | Your applications and saved answers, and the scored jobs |
| `workflow.py`, `activity.py`, `schedule.py` | Runs the work in the background, records each step, starts regular work |
| `api.py`, `settings.py`, `cli.py` | Web API, settings, and the commands |
| `background.py`, `upkeep.py` | Running without a window, starting at login, updating and removing |

`frontend/` is the React app.

## Finding jobs

The agent chooses the sources, never you. After each search it checks up to 25 companies that it came across in job alerts and
general job boards for a job list of their own (`sources/finder.py`). A list is used only if it belongs to that company and has
a job in your country. The agent then searches it at once, and in every later search. Companies are looked up again after 30
days. The run is on the Activity page if it found something, and Settings shows every source.

1. Collect from every source. Different hosts are asked at the same time, one request at a time each.
2. Skip jobs already seen, applied to, hidden, repeated or expired, and those posted more than 30 days ago.
3. Shortlist in plain Python (`roles.py`, `places.py`).
   - **Title:** the same kind of work as one of yours. A Cloud Engineer also gets DevOps, site reliability and
     platform jobs, but not sales, testing, audit or frontend jobs that only mention the cloud. Managing alone is no
     kind of work: a Marketing Manager does not get Audit Manager jobs. Unless you set titles yourself, 4 shared
     skills are also enough.
   - **Place:** jobs tied to another country are left out. If you set places yourself, so are jobs tied to another
     city. Remote jobs stay. Misspelled cities are understood.
4. Leave out jobs that ask for over 1 year more experience than the resume shows, and traineeships if you have worked
   for a year. With no number in the posting, senior counts as 4 years, lead as 6, and staff or principal as 7.

The same rules are applied again whenever the list is shown, so a changed setting takes effect at once. It also starts
a new search.
5. Score the best `jobs_per_search`. The rest wait for the next search.

## Job cards

Each card shows the experience asked for next to yours, salary, place, posting date, skills you have and miss,
and who applies. Salary comes from the posting if it states one. Otherwise the agent searches the web for the
company, role, place and experience, 3 roles at a time. It uses the Claude API if `ROLERADAR_LLM=anthropic`, or else
Claude Code with your Claude plan, if installed. An amount is kept only if the search results state it, and the card
says whose pay it is and links to the source. It is an estimate, often for a similar role. Results are kept for 60
days, and you are never asked to search yourself. See [CLAUDE_SETUP.md](CLAUDE_SETUP.md).

Whatever you leave empty in Settings comes from the resume: titles from dated jobs (intern titles only if
there are no others), the city near your name or in your latest job, and skills with evidence.

Searches start by themselves, so **Find new jobs** only shows if you turn that off in Settings.

Jobs are listed by posting date, the newest first. An alert email does not give that date, so its jobs are placed by the day the
email came, and the card says so. If the company's own list has the same job, only that one is shown.
Foundit does not give a posting date either, but its job numbers go up with time. The latest day that a job can have been posted
is shown as "about". Jobs with neither date come last. You can choose the order, and it is remembered:

- **Forms to finish first** puts the forms that wait for you on top, and the rest newest first. This is the order at the start.
- **Newest first** goes by date only.
- **Best match first** goes by score only. Jobs from an alert email or Adzuna come last, because without a full description they
  have no score.

Jobs also leave the list once they were posted more than 30 days ago (`MAX_AGE_DAYS` in `intake.py`), except a form that you
started. If no posting date is known, the day the agent found the job counts. A job from an alert email or a job board gets the
date of the company's own list, if that has the same job. So an old job does not come back because it was advertised again.

## Closed jobs

Every search also looks at the jobs already on your list, and takes closed ones off. The run on the Activity page says which.

| Job from | How the agent knows that it has closed |
|---|---|
| Greenhouse, Lever, Ashby, Keka, Zoho Recruit and Teamtailor | The company's own list, which has every open job, no longer has its link. If the list comes back with the job, so does the job |
| An alert email, at a company whose own list is read | No open job there has all the words of its title |
| Foundit | Its index, which has every open job, no longer has it, or the job is over 3 weeks old |
| Another alert email | It cannot know, because sites such as LinkedIn do not allow programs to read their pages. The job leaves the list 21 days after the email, or when you choose **It's closed** |
| Himalayas, Jobicy, Remote OK, Arbeitnow, Adzuna | The closing date, if the source gives one. Otherwise it leaves with the 30-day limit |

A list that could not be read, or came back empty, never closes a job.

## Applying

After each search the agent applies by itself, without asking. You can turn this off in Settings. It works on
Greenhouse, Lever, Ashby, Keka, Zoho Recruit and Teamtailor forms, which need no account, in a Chrome with none of your sign-ins.

The resume is uploaded first. If a site promises to fill in the form from it, the agent waits until it has. After filling in the
form it looks again, because a slow site can drop what was typed. Only what the page has kept is reported as filled in.

A job is left for you if any of these is true. The card says which:

- the site has its own way to apply, or only a short extract of the job was given
- it scores below your minimum (60)
- the form has a bot check. Other forms of that company are then not opened for 30 days
- the form requires an answer the agent does not have. It tries again once you have answered
- the agent already sent 3 applications to that company in 30 days

It also stops at a daily limit (50). **Open filled-in form** opens the form in Chrome with your resume attached and
your details filled in, and you press Submit.

You can take as long as you like. With **Forms to finish first**, forms that you started come first, then those that stopped the agent at a
question, then the others it can fill in for you. The job's card shows the questions that are left. Answer them there, or in
Chrome:

- In Chrome, what is left for you has an orange outline. A blue one means "check this": a text that the agent wrote for you, or
  something the site read from your resume that your resume does not say. A note in the corner counts both.
- What you type in Chrome is saved within a second, and filled in again when you choose **Continue form**. That also holds
  if you close the window, or if the app or the computer stops.
- Not saved: boxes you tick, because that often means you agree to something, files you attach yourself, passwords, and
  codes that a site sends you, because they work once.
- A window that you do not touch for 3 hours is closed. Up to 3 can be open at once.
- A form that you opened is never sent by the agent. Its job stays listed until you send it, or say **I applied**,
  **Not for me** or **It's closed**, which also deletes what you typed. It leaves the list too if the job closes.
- A short answer is also used on other forms: at once if you give it on the card, and otherwise once you have sent the
  form. A long text is for its own job only.

- The resume counts as attached only once the page shows it. A page that is still starting can drop the file, so the agent
  waits for the page and tries up to 3 times.
- The resume is attached first, because many sites read it and fill in fields by themselves. The agent then compares each of
  those fields with your details. It keeps what is right, corrects what is wrong, and shows you what it cannot confirm.
- A question is answered by the first of these that can:
  1. your saved answer to the same question, or to the same thing in other words ("Current CTC", "Current salary")
  2. rules in `applicant.py`, from your resume and settings. For example your state from your city, years with a skill from
     dated jobs, or "No" to having worked at a company your resume does not name
  3. Claude, if you use it. It must quote your details, and an answer is dropped if the quote or a number is not in them
  4. Claude with a web search, for general questions that your details do not settle, at most 3 for each form. The search gets
     only the company's name and the questions. A fact is kept only if its quote is in the search results, and it can never
     answer a question about you
- Nothing is guessed. That your resume does not mention a skill is never a "No". Agreements, salary, the right to work and
  questions about you as a person are only answered with what you saved. If a form insists on a personal question and offers
  "prefer not to say", the agent chooses that.
- If a list of schools does not have your college, the agent looks for your university, also under its older names. A resume
  often names only the college, so add the university in Settings.
- Privacy notices are accepted only if you allowed that once in Settings. Other agreements, such as arbitration, marketing or
  a video recording, are always yours.
- Texts in your own voice are drafted only in forms that you send yourself. "Why do you want to join?" gets a short draft from
  the job's title, the skills you share with it and your current job, also without Claude.
- When the agent applies alone, it checks the form before it types or uploads anything. A form with a bot check, or with a
  choice that only you can make, never gets your resume. If only a text is left, the resume is uploaded, because the site may
  fill that text in from it. If it does not, the resume was uploaded but the application is not sent.
- Submit is pressed once. If the site then confirms nothing, the job is left for you to check, and never retried.
- It never answers a bot check and does not hide that it is automated.
- "Applied" is recorded only after the site shows a confirmation.

It never signs in to job sites, and never asks for or stores a password.

## Tracking

An application is added when the agent sends one, when you mark a job **I applied**, when you add it yourself,
or when an email shows it. Each has the date you applied and one status: applied, interview, offer or rejected.

An email changes a status only if one sentence clearly states it and the company is named. That sentence is
shown. "If you are selected" does not count, a status never goes backwards, and if you have several
applications at the company and the role is not named, nothing changes and the log says so.

## Regular work

While the app is open it searches for jobs every hour, and the Jobs page updates by itself. Work it missed while closed starts
when it opens. The activity list keeps only the last of the hourly runs that found nothing new.

The email agent opens your email for two things, each in its own run: new job alerts every hour, and application news once a
week. An alert counts as read only once the job agent has scored its jobs, so a failure loses none. It asks first, and reads only the inbox
of the address your applications are sent with. If Google ends the permission, it asks again. You can turn each of these off in Settings. See [EMAIL.md](EMAIL.md).

## Scoring

Weights start from `src/roleradar/scoring.toml`, can be changed in Settings, and must total 100.

| Part | Weight | Rule |
|---|---|---|
| Must-have skills | 40 | share of must-haves with a quoted resume line. A job that names fewer than 3 cannot earn all the points |
| Experience | 20 | resume years / required years, at most 1 |
| Nice-to-have skills | 10 | share with a quoted resume line |
| Title | 10 | 100% for every word of a preferred title, 70% for the same kind of work under another name |
| Location | 10 | half work mode, half place |
| Salary | 10 | full if the top of the range meets your minimum, zero at 20% below |

Each part has one of three states:

- **scored**: there was something to compare.
- **unknown**: the job does not say. It earns half the points (`unknown_credit`),
  so a vague job lands mid-table instead of at the top or bottom.
- **not applicable**: you set no preference, or the job has must-haves but lists
  no nice-to-haves. The part is removed and the others scale up to 100.

If less than half of the score rests on stated facts, the verdict is
"not enough information" whatever the number is.

## Storage

Everything is in `data/`, which git ignores: `jobs.db`, `applications.db` (with your saved answers), `app.db`
(settings, resume text, activity), `progress.db` (LangGraph), `resumes/` (your files), and `gmail_token.json` and
`google_client.json` (the permission to read your email).

## Trust boundaries

| Risk | Control |
|---|---|
| Instructions hidden in a job or resume | Matching sentences are withheld from the LLM and from evidence, and shown to you |
| LLM invents a job fact | Titles, places, numbers and quotes must appear in the job text, or they are dropped |
| LLM influences the score | Its output has no score field, and scoring never calls it |
| A false answer in an application | Only your resume, settings and saved answers are used. Claude's answers need a quote from them |
| Instructions hidden in a form's question | The question is not given to Claude, which has no tools and only returns answers |
| Instructions or false facts on a web page | Facts with such sentences are dropped. The others need a quote from the page, and are never used for a question about you |
| A site misreads your resume | Every field it fills in is compared with your details, and nothing doubtful is sent without you |
| Sending the same application twice | Each attempt is saved before Submit is pressed, also if the app is closed halfway |
| A made-up salary | Dropped unless its numbers, quote and link are in the search results. The source is linked |
| A form on an unknown site | The agent opens only forms on Greenhouse, Lever, Ashby, Keka, Zoho Recruit and Teamtailor. Some companies show their Teamtailor forms on their own site, which is opened only if Teamtailor's list links to it |
| Another inbox is read by mistake | The account chosen on Google's page must be the one that was asked for |
| An email with a false status | The sentence behind it is shown, and you can change the status |
| An application you did not agree to | The agent sends nothing until you allow it on the welcome page or in Settings |
| Two copies apply to the same job | Only one copy can run with the same data. The lock ends by itself if the app crashes |
| Another website uses the local app | Requests from other addresses are refused. There is no login, so it listens on this computer only |
