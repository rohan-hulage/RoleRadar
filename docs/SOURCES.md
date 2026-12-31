# Job sources and their terms

Checked on 25, 28 and 29 December 2026 by reading each source's own pages. Terms change, so
check again before relying on this. This is a reading of the terms, not legal advice.

## Used

| Source | What its pages say | How RoleRadar follows it |
|---|---|---|
| [Lever](https://github.com/lever/postings-api) | Published postings are public, and the docs say third parties may scrape them. robots.txt asks for 1 second between requests | Official API, 1 second gap |
| [Himalayas](https://himalayas.app/api) | Free public API with no key. Its [terms](https://himalayas.app/terms) allow using it as documented. Use its own link unchanged, name it as the source, remove closed jobs | Official API, searched by job title, country and level. Link unchanged, closed jobs removed |
| [Foundit](https://www.foundit.in/info/terms-of-use), formerly Monster India | Its [robots.txt](https://www.foundit.in/robots.txt) lists an index of all open jobs for programs. Its terms allow personal, non-commercial use, and object to crawling only if it is not for a "bonafide Purpose". **They do not name programs like this one** | Only the index is read, 11 files at most twice a day. Its job pages refuse programs, so they are never opened, and its jobs have no score. Personal use only |
| [Jobicy](https://jobicy.com/jobs-rss-feed) | Free public API with no key, for remote jobs of the last 7 days. Name Jobicy as the source and keep its own link | Official API, searched by job title. In India, only jobs open to Asia-Pacific or anywhere are kept |
| [Adzuna](https://developer.adzuna.com/docs/terms_of_service) | Personal job search is allowed with a free key. Full descriptions need a licence, and its label must be shown | Official API, off until you add your key. Only its short extract is used, so its jobs have no score |
| [Arbeitnow](https://www.arbeitnow.com/terms) | Free public API with no key. Link back to Arbeitnow. Commercial use needs an agreement | Official API, link always shown, personal use only |
| [Remote OK](https://remoteok.com/legal) | API use needs a link back and a mention of Remote OK as the source. No logo use | Official API, source and link always shown |
| [Greenhouse](https://developers.greenhouse.io/job-board.html) | Official public API. Reading jobs needs no key. **Written for a company's own site: it neither grants nor forbids other uses** | Personal use, one request per company per search, and a board that has not changed is not downloaded again. On by default for companies hiring in India |
| [Ashby](https://developers.ashbyhq.com/docs/public-job-posting-api) | Same position as Greenhouse | Same as Greenhouse |
| [Teamtailor](https://support.teamtailor.com/en/articles/11171756-rss-feed-how-to-guide) | Its help page describes a feed of each company's jobs, and says that all of its data is public | The feed only, one request per company per search, 1 second gap |
| [Zoho Recruit](https://www.zoho.com/terms.html) | Its [robots.txt](https://zoho.zohorecruit.in/robots.txt) allows the pages and feeds of career sites, and its terms say that public content may be crawled | The feed only, which career sites link to themselves. Same limits |
| Keka | Its [robots.txt](https://keka.keka.com/robots.txt) closes everything except the careers pages, which it opens to all programs. Its [terms](https://www.keka.com/terms-of-services) are for customers and do not mention reading those pages. **It does not document the address of the job list** | The careers page, and the list that this page loads. Same limits |

## Not used

| Source | Reason |
|---|---|
| [Naukri](https://www.naukri.com/termsconditions) | Its terms prohibit automated crawling, and its robots.txt blocks AI agents. Alert emails instead |
| [LinkedIn](https://www.linkedin.com/legal/user-agreement) | Its user agreement prohibits scraping. Alert emails instead |
| [Indeed](https://www.indeed.com/legal) | Its terms prohibit automated access without written permission. Alert emails instead. Indeed has an official [connector](https://docs.indeed.com/mcp) for use inside Claude's own apps, which RoleRadar cannot use |
| [Cutshort](https://cutshort.io/terms) | Its terms forbid scraping, and its API is only for companies that hire. Alert emails instead |
| [Hirist](https://www.hirist.tech/terms), [iimjobs](https://www.iimjobs.com/terms) | Their terms forbid getting around what they use to keep robots out. Alert emails from Hirist instead |
| [Wellfound](https://wellfound.com/terms) | Its terms forbid automated collection. Alert emails instead |
| [Instahyre](https://www.instahyre.com/terms/) | Its terms forbid crawling and scraping, and it refuses programs. Alert emails instead |
| [Apna](https://apna.co/terms-and-conditions), [Weekday](https://www.weekday.works/terms-of-service-candidates-and-referrers), [Arc](https://arc.dev/terms), [Work at a Startup](https://www.ycombinator.com/legal/) | Their terms forbid robots, or automated access without permission |
| Internshala, Glassdoor | Their robots.txt blocks AI agents, or their search pages |
| Shine, TimesJobs | They block automated tools |
| [National Career Service](https://www.ncs.gov.in) | The Government of India's portal does not forbid it, but on 28 December 2026 its newest jobs were mostly adverts with a phone number as the company's name |
| Careerjet, Jooble, Talent.com | Their search pages are closed to robots, and their APIs need a partner account |
| [SmartRecruiters](https://www.smartrecruiters.com/legal/terms-of-use/) | Its terms forbid automatic access, and the [robots.txt](https://api.smartrecruiters.com/robots.txt) of its API disallows robots |
| [Remotive](https://remotive.com/terms-of-use) | Its API page invites use, but its Terms of Use prohibit automated access without written permission. Ask them first |
| [Workable](https://workable.readme.io/reference/jobs-1) | It allows reading a company's public jobs, but refused this program after about 25 requests, one a second, and still did 20 minutes later. That is too few to search many companies |
| [Recruitee](https://docs.recruitee.com/reference/authentication-1) | From 10 February 2027 each company's own key is needed |
| [BambooHR](https://www.bamboohr.com/legal/terms-of-service) | Its terms forbid robots that copy its content |
| [Pinpoint](https://pinpoint.pinpointhq.com/robots.txt) | Its robots.txt disallows robots |
| Darwinbox, Breezy | They refuse programs |
| We Work Remotely | Its terms forbid storing its jobs |
| Rippling | No description in the list of jobs, and it refuses programs |
| [Personio](https://developer.personio.de/docs/retrieving-open-job-positions) | It allows reading its feed, but none of 484 companies that the agent knew had their jobs there |
| The Muse, Working Nomads | Their terms could not be read automatically, so they were not approved |

Alert emails are explained in [EMAIL.md](EMAIL.md). If you apply on one of these sites, add the job on the Applied page.

## Searches that you open yourself

On the Jobs page you tick roles and places, and get links to Naukri, LinkedIn, Indeed and Instahyre. They are plain links that open
the site's own search in your browser. The app does not open them or read the results, so these jobs are not added to your list.

| Site | Filters in the link | Links you get |
|---|---|---|
| Naukri | Role, place, experience, last 30 days, newest first | One for all roles and cities, and one for remote |
| LinkedIn | Role, place, last 7 days. It ignores experience, and does not strictly sort by date | One for all roles and cities, and one for remote |
| Indeed | Role, place, last 14 days, newest first. It has no filter for years | One for each place, with all roles |
| Instahyre | Role, place, experience. No filter by date was found | One for everything |

Checked in a browser on 30 and 31 December 2026. The sites do not document these links, so they can change.

## Adding Adzuna

Adzuna collects jobs from many Indian sites, so it adds the most jobs in your own cities.

1. Register at [developer.adzuna.com](https://developer.adzuna.com/). The key is free and is shown at once.
2. Put its two values in `.env`. Never commit this file.

   ```
   ROLERADAR_ADZUNA_APP_ID=...
   ROLERADAR_ADZUNA_KEY=...
   ```

3. Restart `uv run roleradar serve`. The next hourly search uses it.

This source was tested only with made-up replies in the form that Adzuna documents, because it needs your key.

## How the agent finds sources

You never choose sources. The agent searches all of those above, and company job lists from two places:

- **A list to start with.** If your resume shows a city in India, the companies in `sources/companies.py` are searched. Each had
  jobs in India when it was added.
- **Companies it comes across** in job alerts and general job boards. It makes a likely address from the company's name, such as
  `sigmoid` for Sigmoid Labs Pvt Ltd, and asks Greenhouse, Lever, Ashby, Keka, Zoho Recruit and Teamtailor whether it exists.
  Most companies have none there.

A list is used only if it is that company's. Most say whose they are. On Lever and Ashby, and where the name is a wholly different
one, such as the legal name of the company, at least half of the jobs must name the company. It must also have a job in your country.
At most 25 companies are checked after a search, one request a second to each system, and again after 30 days. Only the company's
name is sent.

## Application forms

Greenhouse, Lever, Ashby, Keka, Zoho Recruit and Teamtailor forms are public and need no account. Their terms on automated
form filling were **not** checked. The agent applies by itself only where a form has no bot check, and never answers one.

On 25 December 2026 one form was opened at each of 46 companies, without typing or sending anything. **44 had a bot
check.** The other two, Coinbase and Stripe, ask many questions of their own. So for now nearly every job is left for
you, with your resume attached and the form filled in as far as your details go.

On 29 December 2026 one form was filled in on each of Keka, Zoho Recruit and Teamtailor, with a made-up resume and without
sending it. Keka's has a picture with a code to copy, so it is always left for you. The other two had no bot check, so the agent can
send those by itself. What these sites show after an application is sent has not been seen yet.

## Salaries

Salaries are looked up with Claude's web search, never by collecting pages from salary sites. The search contains the
company, role, place and experience, and nothing about you.

## Rules in the code

- Only public job lists and feeds, and Foundit's index for programs. On Keka, the careers page is also opened, only to find the
  address of its list. Redirects are never followed.
- One request per source per run, at least 1 second apart for the same site. All companies on one hiring system share that gap. No source is asked again within 45 minutes,
  Adzuna, whose free key has a daily limit, within 6 hours, and Foundit, whose index changes once a day, within 12 hours.
- Greenhouse, Lever and Ashby are asked only for what changed: a board without changes answers with an empty reply.
  Himalayas says its replies are up to an hour old or more, so asking more than hourly would gain nothing.
- Requests contain no name, email or resume. Himalayas, Jobicy and Adzuna are sent job titles, the country India if you are
  there, and a level such as "Mid-level". No other source is sent anything about you.
- Remote OK adds a line to each job that contains your own IP address in encoded
  form. It is removed before anything is stored or sent to an LLM. That line also
  asks applicants to mention a certain word, so you are reminded to read the
  original posting before applying.
