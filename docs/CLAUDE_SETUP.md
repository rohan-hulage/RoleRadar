# Set up Claude

The app works without Claude, but then it cannot look up salaries, and it reads jobs with simple rules.
There are two separate parts. You can use either one.

## 1. Salaries, with your Claude plan

You need a paid Claude plan (Pro, Max, Ultra, Team or Enterprise). There is no extra bill: lookups count toward your
plan's usage limits, which you share with your other Claude use.

1. Install [Claude Code](https://code.claude.com/docs/en/setup), in a terminal:

   ```bash
   curl -fsSL https://claude.ai/install.sh | bash
   ```
2. Run it once, and sign in with your Claude account when it asks:

   ```bash
   claude
   ```
3. Press **Find new jobs**. From then on, each search for jobs also looks up the salaries that postings leave out, for up to
   40 roles and best matches first. Change the number in **Settings**.

The app runs Claude Code with web search as its only tool, in an empty folder. If you are signed out or reach your
plan's limit, the lookups stop, the activity list says why, and they go on after the next search.

## 2. More accurate scores, with the Claude API

This is billed separately, by use. You need a [Claude Console](https://platform.claude.com) account.

1. Sign in, in a terminal. This needs no API key:

   ```bash
   curl -fsSL https://platform.claude.com/install/ant.sh | sh
   ant auth login
   ```

   Or create an API key in the Console instead, and add it to `.env` in step 3 as `ANTHROPIC_API_KEY=your-key`.
2. In the `roleradar` folder, copy `.env.example` to `.env` if you have no `.env` yet. Never share or commit it.
3. In `.env`, set `ROLERADAR_LLM=anthropic`.
4. Restart the app, then press **Find new jobs**. Every job is read again.

You pay for each job read. Salaries are then looked up with the API too: $10 per 1,000 web searches, with up to 3 for
each role, plus the text Claude reads. Costs were not measured, so start small: in **Settings**, lower
**Most jobs to add in one search** and **Salaries to look up per search**, run one search, and check the cost in
the Console. You can also set a monthly spend limit there.

## What is sent to Claude

- To read a job: the job's text. Your resume is never sent.
- To look up a salary: the company, job title, place and experience asked for. Nothing about you.

## How far to trust a salary

It is what other people reported, often for a similar role and not this exact one. The card says whose pay it is and
links to the source. The app shows an amount only if the search results state it. Otherwise it says that there is no
reliable figure.
