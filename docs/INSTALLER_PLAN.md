# Installer plan

Status: steps 1 to 7 are done. Version 0.1.0 was [released](https://github.com/rohan-hulage/RoleRadar/releases) on 31 December 2026. Next is step 8.

**Goal:** a few people you know, **on Mac or Windows**, can each run their own private copy of RoleRadar, without Git, Node.js or a code editor. There is
no website, no shared server, and nobody can see another person's data, including you.

## What the person does

1. Pastes one line into Terminal (Mac) or PowerShell (Windows).
2. Answers one question: should RoleRadar start when the computer starts?
3. Adds a resume in the page that opens, checks the details read from it, and chooses whether the agent may apply by itself.

They need a Mac or a Windows computer and, for filling in forms, Google Chrome. They do not need any account or key.

## What was missing

On 30 December 2026, before these steps, the app was built as a package and installed in an empty folder:

| Found | What is needed |
|---|---|
| The page does not open, because the web pages are not in the package | Put the built pages inside |
| Every request fails, because `config/scoring.toml` is not in the package | Put the scoring rules inside |
| Resume and jobs are saved in whatever folder it was started from | One fixed place for each person |
| **Applying by itself was on from the start** | Off until the person says yes |
| Nothing starts it at login, updates it or removes it | One command for each |

With the scoring rules added, the installed copy answered normally. It takes about 250 MB.

### Windows

Before anything was run on Windows, the code and the libraries were searched for problems:

| Checked | Result |
|---|---|
| Commands or folders that exist only on a Mac | None found |
| Libraries with parts made for each system | The ones checked have a Windows version |
| Files with your Google permission | A Mac hides them from other users of the computer by file rights, which Windows ignores. The data folder must be inside the person's own Windows profile, which is private to them |
| Start at login | Works differently, so it needs its own code |
| The Chrome window for forms | All form tests passed in Chrome on Windows |

## Which kind of installer

| | One pasted line (recommended) | App with an icon |
|---|---|---|
| Cost | None | About $99 a year for an Apple developer account, and a paid certificate for Windows. Without them, both systems warn people not to open it |
| Work | Small | Much larger, and separate for Mac and Windows |
| Feels like | A technical step, once | A normal app |

There is one line for Mac and one for Windows. Each downloads the installer from this
project's GitHub page. The installer gets Python by itself, with [uv](https://docs.astral.sh/uv/).

Mac, in Terminal:

```bash
curl -LsSf https://github.com/rohan-hulage/RoleRadar/releases/latest/download/install.sh | sh
```

Windows, in PowerShell:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://github.com/rohan-hulage/RoleRadar/releases/latest/download/install.ps1 | iex"
```

Pasting the line again repairs the program and keeps the data. The installer needs no administrator password. It takes about 700 MB, of
which 260 MB are uv's saved downloads. `uv run python scripts/build_release.py` builds every file of a release in `dist/release` and
publishes nothing.

## Steps

Each step ends with something to check, and the plan can stop after any of them.

| # | Step | Who |
|---|---|---|
| 1, done | **Complete package.** Pages and scoring rules inside, and one fixed data folder for each system. Your own copy keeps its data where it is | Agent |
| 2, done | **Safe first start.** Applying by itself is off until the person turns it on. A short welcome page asks for the resume and the choice | Agent |
| 3, done | **Commands** to start at login, stop, update and remove it, on Mac and Windows. Removing asks before it deletes any data | Agent |
| 4, done | **Tests on both systems.** GitHub runs all tests on its own Mac and Windows computers after every push, which is [free for public projects](https://docs.github.com/en/billing/concepts/product-billing/github-actions). It also installs, updates and removes a copy there | Agent |
| 5, done | **The two installer lines,** tested in an empty folder with made-up resumes, also for jobs outside IT. GitHub tries both lines after every push. They install the exact library versions that were tested, from a file `libraries.txt` in the release, and the Python version that was tested | Agent |
| 6, done | **Licence:** [MIT](../LICENSE). Others may use, change and share the code if they keep the copyright notice | You chose |
| 7, done | **Release on GitHub.** Once every test had passed, the version mark `v0.1.0` published version 0.1.0. The two lines now work for everyone who has them | Agent, after your OK |
| 8 | **Two friends try it,** one on Mac and one on Windows, while you watch. Fix what confuses them before you send it to more people | You |

**Tried on 30 December 2026** on a Mac, in an empty home folder with a made-up resume: install, welcome page, a real job search, start,
stop, start at login (the file only, without logging in again), update, a broken update, and removal.

**Tried by GitHub the same day** on Windows: the same steps without a job search, and the command that Windows runs at login. The first run
stopped near the end, and passed after removing was made to wait until Windows lets go of the files. Not tried on Windows: a real login, a real
job search, an antivirus program, and a person using it.

**Step 5, tried the same day** on a Mac: the line was pasted into a terminal with an empty home folder and no uv. It took half a minute.
Pasting it again kept the resume and the jobs. Five made-up people outside IT (an accountant, a nurse, a marketing manager, a teacher and a
mechanical engineer) each had their titles and places read from the resume, and got jobs from real searches. Nothing was sent. In the last
run, all 100 jobs belonged to one of their fields. This led to four repairs:

| Found | Now |
|---|---|
| A new terminal window did not know the command `roleradar` | The installer adds it |
| Titles such as Staff Nurse, or a company written before the title, were not read | They are read |
| A marketing manager was offered any manager's job, such as Audit Manager | The kind of work has to match too |
| The page asked for email access before Google was set up | It asks only after the setup, which stays in Settings |

The Windows line ran the same day on GitHub's Windows computer, and passed the first time: without uv, with the question about logging in
answered, and a second time over the first, which kept the resume. A person has not used it on their own Windows computer yet.

Skills are still recognized only for IT. Other people's jobs are therefore chosen by title and place, and most get the same score.

**Step 7, prepared the same day.** The package holds only the code, the scoring rules, the web pages and licence texts. The web pages contain
parts of React, React Router, Scheduler and Tailwind CSS, all under the MIT licence, and their texts are now included. The script that builds a
release stops if one of these texts is missing, or if any other kind of file gets in. The files were also compared with the
owner's own resume and saved answers, and held no private detail.

GitHub publishes it, in [release.yml](../.github/workflows/release.yml). Only a pushed version mark such as `v0.1.0` starts that job. It stops
if the mark differs from the version in the code, or if the tests have not passed for that commit. Then it builds the files again and checks them.

**Released on 31 December 2026,** after all tests passed on Windows and Mac. The published package is identical to one built on the owner's Mac.
The Mac line was then used from its real address, in an empty home folder without uv: it took 37 seconds, the welcome page opened,
`roleradar update` found nothing newer, and `roleradar remove` removed it. The Windows line has not been used from its real address yet.
GitHub's Windows computer tried the same installer before the release, with files from its own disk.

## Email

Reading job alerts needs Google's permission, which is the hardest part of the setup. **Leave it out of the first version.** The app
works without it, and alert emails can still be added as files. The
Jobs page does not ask a new person for it. Later there are two ways:

| | You add friends to your Google app | Each person makes their own |
|---|---|---|
| Setup for them | Sign in and accept a warning | About 6 steps in Google's console |
| Setup for you | Add each address by hand, and share your app's file | None |
| Limits | [100 people in total, ever](https://support.google.com/cloud/answer/15549945), and a new permission every 7 days | A new permission every 7 days |

Google [allows this without a review](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification)
for a few people whom you know personally. Its security assessment is for apps that can reach the email through a server, and
these copies have none.

## What to tell people

- It works only while their computer is awake and RoleRadar is running. Missed work is done afterwards.
- It finds most in IT jobs in India, because that is what its sources and company list were chosen for.
- LinkedIn, Naukri, Indeed and Instahyre are opened by the person, not searched by the agent.
- They answer for what is sent in their name, so they should read the first few applications before turning on automatic applying.
- It is for their own job search. Some job sites allow only personal use, so it must not be sold or offered as a service.

## What could go wrong

- **Something works in GitHub's tests but not on a friend's Windows computer,** such as an antivirus program blocking it. Step 8 is there to
  find this.
- **An update breaks someone's copy.** Updates are never installed without asking, and the data is copied first.
- **A company changes its form.** Then the agent leaves the form to the person, as now.
- **People ask you for help.** The app should write a report without personal data that they can send you.
- **Many copies ask the same job sites.** Fine for a few people. For many, the sites' limits have to be checked again.
