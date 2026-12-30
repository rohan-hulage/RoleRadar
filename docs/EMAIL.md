# Email

The **email agent** is separate from the agent that finds jobs and applies. If you allow it, it reads the Gmail inbox of the
address in your resume. It looks for two things:

- **Application news**, once a week: received, interview, offer or rejected. This works for any job site,
  including those you applied on yourself, without giving the app a password for them.
- **Job alerts**, every hour, from Naukri, LinkedIn, Indeed, Cutshort, Instahyre, Foundit, Hirist and Wellfound. These
  sites are never visited or scraped. An alert holds only a title, a company and a place, so its job is
  listed without a score. Alerts whose title, place or experience does not fit your preferences are left out.

The readers for LinkedIn, Naukri and Indeed were tried on real emails from one inbox. For the other sites only
the form of their job links is known, not the layout of their emails. If the agent says it could not read a site's
emails, add one as an `.eml` file so the reader can be fixed.

## Your permission

After the one-time setup in Settings, the agent asks on the Jobs and Applied pages: **May the email agent read your email?**

- **Allow** takes you to Google's page, where you give the permission. The first check starts right after that.
- **Not now** hides the question. You can still allow it later in **Settings**.

Only the inbox you were asked about is read. If you choose another account on Google's page, the permission is given
back and no email is read. To use another address, change **Email** under **Your details** in Settings.

After that, while the app is open:

- **Every hour** it opens only new emails from the job sites above. Each one is opened once, unless you change your
  resume or the jobs you want. Then the last 14 days are read again, because other jobs may fit now.
- **Once a week** it looks for application news.
- **Check now** does both at once.

You can change how often in **Settings**. Work missed while the app was closed is done when you open it. If it fails,
alerts are tried again after an hour, and application news after 6 hours. Without a connection, for example just after the
Mac wakes up, it first keeps trying for about 30 seconds.

## One-time setup

Google needs to know which app is asking, so you register your own copy once. It is free. The steps are also in
**Settings**, under **Email agent**. Google's page names may change.

1. [Create a project](https://console.cloud.google.com/projectcreate), with any name.
2. [Open the Gmail API](https://console.cloud.google.com/apis/library/gmail.googleapis.com) and choose **Enable**.
3. [Open the Google Auth platform](https://console.cloud.google.com/auth/overview) and choose **Get started**. Enter any
   app name and your email address, and choose **External** as the audience.
4. [Open Audience](https://console.cloud.google.com/auth/audience), choose **Add users**, and add the same Gmail address.
5. [Open Clients](https://console.cloud.google.com/auth/clients) and choose **Create client**. Choose **Desktop app** as
   the type, create it, then choose **Download JSON**.
6. Add that file in **Settings**, under **Email agent**, and choose **Allow on Google's page**.

Google then warns that it has not verified the app, because it is your own. Choose **Continue**. If you do not see that,
choose **Advanced**, then the link to go on.

### Allowing it again each week

While the project is in **Testing**, Google
[ends the permission after 7 days](https://developers.google.com/identity/protocols/oauth2#expiration). The agent then
asks you again on the Jobs page, and checks your email as soon as you allow it.

To avoid this, choose **Publish app** on the Audience page. Google turns that button on only after you add links to a home
page and a privacy policy on the [Branding page](https://console.cloud.google.com/auth/branding). They
[must be on a website of your own](https://support.google.com/cloud/answer/15549049). Without a review by Google, the
warning stays, which is [allowed](https://support.google.com/cloud/answer/13464323) for apps with fewer than 100 users.
Publishing was not tried here.

Instead of adding the file, you can put `ROLERADAR_GOOGLE_CLIENT_ID` and `ROLERADAR_GOOGLE_CLIENT_SECRET` in `.env`.

To get job alerts too, turn them on at Naukri, LinkedIn and the other sites above, sent to the same address.

## Without Gmail

Open an alert or an answer in your email, save it as an `.eml` file (in Gmail: **⋮ > Download message**), and add it in
**Settings**. This needs no setup.

## What it can and cannot do

- You sign in on Google's page. RoleRadar never sees your password.
- The access is `gmail.readonly`. Google refuses any attempt to send, change or delete.
  Google has no narrower permission for reading only some senders, so the limit
  below is kept by RoleRadar's code.
- For alerts it opens only email from the sites above, last 14 days. The list of senders is in `mail/alerts.py`. Some
  sites send other email from the same address, such as newsletters. Those are opened too, but only job links are used.
- For application news it opens emails from the last 60 days that mention an application, an interview, an
  offer letter or similar. Some will be unrelated. They are ignored, and only their Gmail number is kept.
  It does not open emails you sent.
- A calendar invitation counts as an interview if its title says so. A cancelled one is ignored.
- Application news is read by plain rules on this computer. It is never sent to an LLM.
- An alert is used only if Gmail confirmed that its sender is genuine (DMARC).
- Links are never opened. They are cut down to the job's public address, because
  the originals can contain codes that identify you or sign you in. Indeed's emails with a single job hold only
  such codes, so for those the link is a search on Indeed for the same title and company.
- Emails are not stored, only the job lines and the sentence behind a status. If you use Claude, those lines are sent to it for scoring.
- The permission and the file from the setup are in `data/`, readable only by your user account.
  **Stop reading my email** deletes the permission and tells Google to cancel it.
