import { type ReactNode, useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { api, type Application, type EmailView, type Every } from "./api";
import { useAction, useApi, useStartRun } from "./hooks";
import { Button, daysSince, ErrorNote, Notice, Section, showDate, showTime } from "./ui";

const NEWS_DAYS = 14;
const HOW_OFTEN: Record<Every, string> = {
  hour: "every hour",
  day: "every day",
  week: "every week",
  never: "when you ask",
};

function useEmail() {
  const { data, reload } = useApi<EmailView>("/email");
  const { busy, error, run } = useAction();
  const navigate = useNavigate();
  const allow = () =>
    run(async () => {
      if (data?.state === "not set up") return navigate("/settings#email");
      const { url } = await api<{ url: string }>("POST", "/email/connect");
      window.location.assign(url); // Google's own page, which asks for the permission.
    });
  return { data, reload, busy, error, run, allow };
}

/** The agent asks before it reads your inbox. Nothing is read until you also allow it on Google's page. */
export function EmailPermission() {
  const { data, reload, busy, error, run, allow } = useEmail();
  if (!data?.ask) return null;
  const decline = () =>
    run(async () => {
      await api("POST", "/email/decline");
      reload();
    });
  return (
    <section aria-labelledby="email-question" className="rounded-lg border border-accent bg-surface p-5">
      <h2 id="email-question" className="font-semibold">
        May the email agent read your email?
      </h2>
      <div className="mt-2 max-w-prose space-y-2 text-sm">
        <p className="wrap-anywhere">
          It looks in <strong className="font-semibold">{data.address}</strong>, the address on your applications.{" "}
          {capital(HOW_OFTEN[data.alerts_every])} it reads new job alert emails and lists the jobs that fit you. Once a week
          it looks for news about your applications: received, interview, offer or rejected.
        </p>
        <p className="text-muted">
          It can only read. It cannot send, change or delete email, and never sees your password. You can stop it at any
          time in Settings.
        </p>
        {data.state === "not set up" && (
          <p className="text-muted">Google needs a one-time setup first. Choose Allow to see the steps.</p>
        )}
      </div>
      <div className="mt-4 flex flex-wrap gap-2">
        <Button kind="main" disabled={busy} onClick={allow}>
          Allow
        </Button>
        <Button disabled={busy} onClick={decline}>
          Not now
        </Button>
      </div>
      {(error ?? data.problem) && (
        <div className="mt-3">
          <ErrorNote>{error ?? data.problem}</ErrorNote>
        </div>
      )}
    </section>
  );
}

const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** When your email was last read, with a button to do it now. */
export function EmailStatus() {
  const { data } = useApi<EmailView>("/email");
  const updates = useStartRun();
  if (data?.state !== "connected") return null;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
        <p className="wrap-anywhere text-muted">
          The email agent reads {data.address}. New job alerts: {HOW_OFTEN[data.alerts_every]}
          {data.last_alerts && `, last at ${showTime(data.last_alerts)}`}. Application status:{" "}
          {data.next_check ? "once a week" : "when you ask"}
          {data.last_checked && `, last on ${showDate(data.last_checked)}`}
          {data.next_check && `, next on ${showDate(data.next_check)}`}.
        </p>
        <Button disabled={updates.busy} onClick={() => updates.start("/updates")}>
          Check now
        </Button>
      </div>
      <ErrorNote>{updates.error}</ErrorNote>
    </div>
  );
}

/** Tells you on the home page when an email changed an application. */
export function EmailNews() {
  const { data } = useApi<Application[]>("/applications");
  const news = (data ?? []).filter(
    (item) => item.from_email && item.state !== "applied" && daysSince(item.updated_on) <= NEWS_DAYS,
  );
  if (!news.length) return null;
  return (
    <Notice>
      <strong className="font-semibold">News about your applications:</strong>{" "}
      {news.map((item) => `${item.company} (${item.state})`).join(", ")}.{" "}
      <Link to="/applications" className="underline underline-offset-2">
        See applied jobs
      </Link>
    </Notice>
  );
}

export function EmailSettings() {
  const { data, reload, busy, error, run, allow } = useEmail();
  const { hash } = useLocation();
  const upload = useStartRun();
  const [note, setNote] = useState<string>();
  const loaded = data !== undefined;
  useEffect(() => {
    if (loaded && hash === "#email") document.getElementById("email")?.scrollIntoView();
  }, [loaded, hash]);
  if (!data) return null;

  const addClient = (file: File) =>
    run(async () => {
      await api("PUT", "/email/client", file);
      setNote("The setup is done. Now choose Allow on Google's page.");
      reload();
    });
  const disconnect = () =>
    run(async () => {
      const { problems } = await api<{ problems: string[] }>("POST", "/email/disconnect");
      setNote(problems[0] ?? "Disconnected. The email agent no longer reads your email.");
      reload();
    });
  return (
    <div id="email" className="scroll-mt-6">
      <Section
        title="Email agent"
        note="If you allow it, this agent reads two things in your Gmail. Every hour: new job alerts from Naukri, LinkedIn, Indeed, Cutshort, Instahyre, Foundit, Hirist and Wellfound, because those sites do not let an app search them. Once a week: news about your applications. You can change how often below, under What the agents do by themselves."
      >
        <div className="space-y-4">
          {data.state === "not set up" && <Setup address={data.address} busy={busy} onFile={addClient} />}
          {data.state === "ready" && (
            <div className="space-y-2">
              <Button kind="main" disabled={busy} onClick={allow}>
                Allow on Google's page
              </Button>
              <p className="max-w-prose text-sm wrap-anywhere text-muted">
                Choose {data.address ?? "your account"}, and tick the box to read your email if there is one. Google first
                warns that it has not verified this app, because it is your own. Choose Continue. If you do not see that,
                choose Advanced, then the link to go on.
              </p>
            </div>
          )}
          {data.state === "connected" && (
            <>
              <EmailStatus />
              <Button disabled={busy} onClick={disconnect}>
                Stop reading my email
              </Button>
            </>
          )}
          <p aria-live="polite" className="text-sm text-muted">
            {note}
          </p>
          <ErrorNote>{error ?? upload.error ?? data.problem}</ErrorNote>
          <FileBox
            label="Or add one job alert or application email, saved as an .eml file"
            accept=".eml"
            busy={upload.busy}
            onFile={(file) => upload.start("/emails", file)}
          />
        </div>
      </Section>
    </div>
  );
}

function Setup(props: { address: string | null; busy: boolean; onFile: (file: File) => Promise<void> }) {
  return (
    <div className="max-w-prose space-y-3 text-sm">
      <p className="wrap-anywhere">
        Google needs this setup once, before it can ask for your permission. Sign in there with{" "}
        {props.address ?? "your Gmail address"}. It is free.
      </p>
      <ol className="list-decimal space-y-2 pl-5">
        <li>
          <Google path="projectcreate">Create a project</Google>, with any name.
        </li>
        <li>
          <Google path="apis/library/gmail.googleapis.com">Open the Gmail API</Google> and choose Enable.
        </li>
        <li>
          <Google path="auth/overview">Open the Google Auth platform</Google> and choose Get started. Enter any app name
          and your email address, and choose External as the audience.
        </li>
        <li>
          <Google path="auth/audience">Open Audience</Google>, choose Add users, and add the same Gmail address. Google
          then ends the permission after 7 days, so the agent asks you again each week. docs/EMAIL.md says how to avoid
          that.
        </li>
        <li>
          <Google path="auth/clients">Open Clients</Google> and choose Create client. Choose Desktop app as the type, create it, then choose
          Download JSON.
        </li>
      </ol>
      <FileBox label="6. Add that file here" accept=".json" busy={props.busy} onFile={props.onFile} />
      <p className="text-muted">The file stays on this computer. Do not share it.</p>
    </div>
  );
}

function Google({ path, children }: { path: string; children: ReactNode }) {
  return (
    <a
      href={`https://console.cloud.google.com/${path}`}
      target="_blank"
      rel="noopener"
      className="text-accent underline underline-offset-2"
    >
      {children}
    </a>
  );
}

function FileBox(props: { label: string; accept: string; busy: boolean; onFile: (file: File) => Promise<void> }) {
  return (
    <label className="block text-sm">
      <span className="mb-1.5 block font-medium">{props.label}</span>
      <input
        type="file"
        accept={props.accept}
        disabled={props.busy}
        onChange={(event) => {
          const input = event.target;
          if (input.files?.[0]) props.onFile(input.files[0]).then(() => (input.value = ""));
        }}
        className="field"
      />
    </label>
  );
}
