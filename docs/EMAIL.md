# Email

RoleRadar reads two kinds of email:

- **Application news**: received, interview, offer or rejected. This works for any job site,
  including those you applied on yourself, without giving the app a password for them.
- **Job alerts** from Naukri, LinkedIn, Indeed, Cutshort, Instahyre, Foundit, Hirist and Wellfound. These
  sites are never visited or scraped. An alert holds only a title, a company and a place, so its job is
  listed without a score. Alerts whose title, place or experience does not fit your preferences are left out.

The readers for LinkedIn and Naukri were tested with made-up emails in those sites' style. For the other sites only
the form of their job links is known, not the layout of their emails. If the agent says it could not read a site's
emails, add one as an `.eml` file so the reader can be fixed.

## Without connecting Gmail

Open an alert or an answer in Gmail, choose **⋮ > Download message**, and add the
`.eml` file in **Settings**. This needs no setup.

## Connecting Gmail

This is a one-time setup in your own Google account. Google's page names may change.

1. Turn on job alerts on Naukri, LinkedIn, Indeed, Cutshort and any other site above, sent to your Gmail address.
   Set each alert to your job titles, cities and experience, daily.
2. In [Google Cloud Console](https://console.cloud.google.com/), create a project.
3. Search for **Gmail API** and turn it on.
4. Set up the OAuth consent screen: audience **External**, and add your own address as a test user.
5. Create an OAuth client of type **Desktop app**.
6. Put its two values in `.env`. Never commit this file.

   ```
   ROLERADAR_GOOGLE_CLIENT_ID=...
   ROLERADAR_GOOGLE_CLIENT_SECRET=...
   ```

7. Restart `uv run roleradar serve`, open **Settings** and choose **Connect Gmail**.

While the Google project is in **Testing**, Google ends the access after 7 days and
you connect again. Publishing the project removes that limit, but Google then
shows an "unverified app" warning when you sign in.

## What it can and cannot do

- You sign in on Google's page. RoleRadar never sees your password.
- The access is `gmail.readonly`. Google refuses any attempt to send, change or delete.
  Google has no narrower permission for reading only some senders, so the limit
  below is kept by RoleRadar's code.
- For alerts it opens only email from the sites above, last 14 days. The list of senders is in `mail/alerts.py`.
- For application news it opens emails from the last 30 days whose subject mentions an application, interview,
  offer letter or similar. Some will be unrelated. They are ignored, and only their Gmail number is kept.
- Application news is read by plain rules on this computer. It is never sent to an LLM.
- An alert is used only if Gmail confirmed that its sender is genuine (DMARC).
- Links are never opened. They are cut down to the job's public address, because
  the originals can contain codes that identify you or sign you in.
- Emails are not stored, only the job lines and the sentence behind a status. If you use Claude, those lines are sent to it for scoring.
- The access token is in `data/gmail_token.json`, readable only by your user account.
  **Disconnect** deletes it and tells Google to cancel it.
