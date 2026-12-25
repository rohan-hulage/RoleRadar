import { Fragment, type ReactNode, useState } from "react";
import { type AnswersView, api, BOARDS, type Every, type Settings as Data, type SettingsView, WORK_MODES } from "../api";
import { useAction, useApi, useStartRun } from "../hooks";
import { Button, Empty, ErrorNote, Loading, Notice, Page, plural, Section, words } from "../ui";

export function Settings() {
  const { data, error, reload } = useApi<SettingsView>("/settings");
  return (
    <Page title="Settings">
      <ErrorNote>{error}</ErrorNote>
      {!data && !error && <Loading />}
      {data && (
        <>
          {data.llm === "mock" && (
            <Notice>
              Scores are rough, because jobs are read with simple rules and not by Claude.{" "}
              {!data.looks_up_pay && "The agent cannot look up salaries for new jobs until Claude Code is installed. "}
              See docs/CLAUDE_SETUP.md.
            </Notice>
          )}
          <Resumes resumes={data.resumes} onChange={reload} />
          <Details key={data.resumes.map((resume) => resume.name).join()} />
          <EmailAlerts state={data.email} problem={data.email_problem} onChange={reload} />
          <Form saved={data.settings} fromResume={data.from_resume} adzuna={data.adzuna} onSaved={reload} />
        </>
      )}
    </Page>
  );
}

function Resumes({ resumes, onChange }: { resumes: SettingsView["resumes"]; onChange: () => void }) {
  const { busy, error, run } = useAction();
  const search = useStartRun();
  const upload = (files: FileList) =>
    run(async () => {
      try {
        for (const file of files) await api("PUT", `/resumes/${encodeURIComponent(file.name)}`, file);
      } finally {
        onChange(); // Some files may have been saved before one failed.
      }
      await search.start("/search");
    });
  const remove = (name: string) =>
    run(async () => {
      if (!window.confirm(`Remove ${name} from RoleRadar? Your own file is not affected.`)) return;
      await api("DELETE", `/resumes/${encodeURIComponent(name)}`);
      onChange();
      if (resumes.length > 1) await search.start("/search"); // Score jobs again with the resumes that are left.
    });
  return (
    <Section title="Resumes" note="Adding or removing one starts a job search. PDF, DOCX or TXT, up to 5 MB. It is kept on this computer. The agent then applies to jobs with it, unless you turn that off below.">
      {!resumes.length && <Empty>No resumes yet.</Empty>}
      <ul className="mb-4 divide-y divide-line">
        {resumes.map((resume) => (
          <li key={resume.name} className="flex items-center justify-between gap-3 py-2">
            <span className="min-w-0 wrap-anywhere">
              {resume.name} <span className="text-sm text-muted">
                {resume.has_file ? plural(resume.lines, "line") : "Add this file again, so the agent can attach it to applications."}
              </span>
            </span>
            <Button disabled={busy} onClick={() => remove(resume.name)} aria-label={`Remove ${resume.name}`}>
              Remove
            </Button>
          </li>
        ))}
      </ul>
      <label className="block text-sm">
        <span className="mb-1.5 block font-medium">Add resumes</span>
        <input
          type="file"
          multiple
          accept=".pdf,.docx,.txt"
          disabled={busy}
          onChange={(event) => {
            const input = event.target;
            if (input.files?.length) upload(input.files).then(() => (input.value = ""));
          }}
          className="field"
        />
      </label>
      <div className="mt-3">
        <ErrorNote>{error ?? search.error}</ErrorNote>
      </div>
    </Section>
  );
}

/** What the agent types into forms: contact details from the resume, unless you change them, and saved answers. */
function Details() {
  const { data, error: problem, reload } = useApi<AnswersView>("/answers");
  const [changes, setChanges] = useState<Record<string, string>>({});
  const { busy, error, run } = useAction();
  if (!data) return <ErrorNote>{problem}</ErrorNote>;
  const others = Object.keys(data.saved).filter((name) => !(name in data.details));
  const box = (name: string) => (
    <Field key={name} label={name}>
      <input
        value={changes[name] ?? data.saved[name] ?? data.details[name] ?? ""}
        onChange={(e) => setChanges({ ...changes, [name]: e.target.value })}
        className="field"
      />
    </Field>
  );
  return (
    <Section title="Your details for application forms" note="Read from your resume where it states them. Fill in the empty boxes, because many forms ask for them. The agent never guesses.">
      <form
        className="space-y-5"
        onSubmit={(event) => {
          event.preventDefault();
          run(async () => {
            await api("PUT", "/answers", changes);
            setChanges({});
            reload();
          });
        }}
      >
        <div className="grid gap-4 sm:grid-cols-2">{Object.keys(data.details).map(box)}</div>
        {others.length > 0 && (
          <fieldset className="space-y-4">
            <legend className="mb-3 font-medium">Your saved answers</legend>
            {others.map(box)}
          </fieldset>
        )}
        <ErrorNote>{error}</ErrorNote>
        <Button type="submit" disabled={busy || !Object.keys(changes).length}>
          Save details
        </Button>
      </form>
    </Section>
  );
}

function EmailAlerts(props: { state: SettingsView["email"]; problem: string | null; onChange: () => void }) {
  const { state, problem, onChange } = props;
  const { busy, error, run } = useAction();
  const upload = useStartRun();
  const [note, setNote] = useState<string>();
  const connect = () =>
    run(async () => {
      const { url } = await api<{ url: string }>("POST", "/email/connect");
      window.location.assign(url);
    });
  const disconnect = () =>
    run(async () => {
      const { problems } = await api<{ problems: string[] }>("POST", "/email/disconnect");
      setNote(problems[0] ?? "Disconnected.");
      onChange();
    });
  return (
    <Section
      title="Email"
      note="Gmail tells the agent two things: what happened to your applications, and new jobs from your alerts on Naukri, LinkedIn, Indeed, Cutshort, Instahyre, Foundit, Hirist and Wellfound. Those sites do not let an app search them, so their alert emails are the way in."
    >
      <div className="space-y-4">
        {state === "not set up" && (
          <p className="text-sm">To connect Gmail, follow the one-time setup in docs/EMAIL.md.</p>
        )}
        {state === "ready" && (
          <div className="space-y-2">
            <Button kind="main" disabled={busy} onClick={connect}>
              Connect Gmail
            </Button>
            <p className="max-w-prose text-sm text-muted">
              You sign in on Google's page, so your password is never seen here. The access is read-only. Only job alerts
              and emails that look like application news are opened.
            </p>
          </div>
        )}
        {state === "connected" && (
          <div className="flex flex-wrap items-center gap-3">
            <p className="text-sm">Gmail is connected, read-only.</p>
            <Button disabled={busy} onClick={disconnect}>
              Disconnect
            </Button>
          </div>
        )}
        <p aria-live="polite" className="text-sm text-muted">
          {note}
        </p>
        <ErrorNote>{error ?? upload.error ?? problem}</ErrorNote>
        <label className="block text-sm">
          <span className="mb-1.5 block font-medium">Or add one job alert or application email, saved as an .eml file</span>
          <input
            type="file"
            accept=".eml"
            disabled={upload.busy}
            onChange={(event) => {
              const input = event.target;
              if (input.files?.[0]) upload.start("/emails", input.files[0]).then(() => (input.value = ""));
            }}
            className="field"
          />
        </label>
      </div>
    </Section>
  );
}

function Form(props: { saved: Data; fromResume: SettingsView["from_resume"]; adzuna: boolean; onSaved: () => void }) {
  const { saved, fromResume, adzuna, onSaved } = props;
  const [settings, setSettings] = useState(saved);
  const [justSaved, setJustSaved] = useState(false);
  const { busy, error, run } = useAction();
  const { preferences, scoring, sources } = settings;
  const total = Object.values(scoring.weights).reduce((sum, weight) => sum + weight, 0);
  const totalIsRight = Math.abs(total - 100) < 0.01;

  const change = (changes: Partial<Data>) => {
    setJustSaved(false);
    setSettings({ ...settings, ...changes });
  };
  const prefer = (changes: Partial<Data["preferences"]>) => change({ preferences: { ...preferences, ...changes } });
  const source = (changes: Partial<Data["sources"]>) => change({ sources: { ...sources, ...changes } });

  return (
    <form
      className="space-y-6"
      onSubmit={(event) => {
        event.preventDefault();
        run(async () => {
          const { settings: stored } = await api<SettingsView>("PUT", "/settings", settings);
          setSettings(stored); // The server tidies some values, such as 12 lakh.
          setJustSaved(true);
          onSaved();
        });
      }}
    >
      <Section title="What the agent does by itself" note="Only while this app is open. Work it missed starts when you open it.">
        <div className="flex flex-wrap gap-5">
          <Often label="Look for new jobs" value={settings.search_every} onChange={(search_every) => change({ search_every })} />
          <Often label="Check email for updates" value={settings.updates_every} onChange={(updates_every) => change({ updates_every })} />
        </div>
        <div className="mt-5">
          <Check
            label="Apply to jobs without asking me"
            checked={settings.apply_alone}
            onChange={(apply_alone) => change({ apply_alone })}
          />
          <p className="mt-1 ml-6 max-w-prose text-sm text-muted">
            Only if the form needs no account, has no bot check, and asks nothing the agent cannot answer. Further jobs at
            a company after 3 in 30 days are left to you.
          </p>
        </div>
        <div className="mt-5 grid max-w-2xl gap-5 sm:grid-cols-3">
          <Count
            label="Lowest score to apply to"
            max={100}
            value={settings.apply_min_score}
            onChange={(apply_min_score) => change({ apply_min_score })}
          />
          <Count
            label="Most applications a day"
            min={1}
            max={200}
            value={settings.applications_per_day}
            onChange={(applications_per_day) => change({ applications_per_day })}
          />
          <Count
            label="Salaries to look up per search"
            max={100}
            value={settings.pay_lookups}
            onChange={(pay_lookups) => change({ pay_lookups })}
          />
        </div>
        <p className="mt-2 max-w-prose text-sm text-muted">
          The agent searches the web for salaries that a posting leaves out, using your Claude plan. Your best jobs come
          first, and a role is looked up once in 60 days.
        </p>
      </Section>

      <Section title="Job preferences" note="Read from your resume, as shown here. Fill in a box only to change it. Jobs with related titles are found too: a Cloud Engineer also sees DevOps and site reliability jobs. Jobs that ask for over a year more experience than you have are left out.">
        <dl className="mb-5 grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[6rem_1fr]">
          {(["titles", "locations", "skills"] as const).map((name) => (
            <Fragment key={name}>
              <dt className="text-muted">{{ titles: "Titles", locations: "Places", skills: "Skills" }[name]}</dt>
              <dd>{fromResume[name].join(", ") || "None found"}</dd>
            </Fragment>
          ))}
        </dl>
        <div className="grid gap-5 sm:grid-cols-2">
          <Lines label="Job titles, one per line" value={preferences.titles} onChange={(titles) => prefer({ titles })} />
          <Lines label="Places, one per line" value={preferences.locations} onChange={(locations) => prefer({ locations })} />
          <fieldset>
            <legend className="mb-1.5 text-sm font-medium">Work mode</legend>
            <div className="flex flex-wrap gap-4">
              {WORK_MODES.map((mode) => (
                <Check
                  key={mode}
                  label={mode}
                  checked={preferences.work_modes.includes(mode)}
                  onChange={(on) =>
                    prefer({
                      work_modes: on ? [...preferences.work_modes, mode] : preferences.work_modes.filter((m) => m !== mode),
                    })
                  }
                />
              ))}
            </div>
          </fieldset>
          <div className="grid grid-cols-[1fr_6rem] gap-3">
            <Field label="Lowest yearly salary">
              <input
                type="number"
                min={1}
                step="any"
                value={preferences.min_salary ?? ""}
                onChange={(e) => prefer({ min_salary: e.target.value ? Number(e.target.value) : null })}
                className="field"
              />
              {preferences.currency === "INR" && (
                <span className="mt-1 block text-muted">
                  {preferences.min_salary
                    ? `₹${Number((preferences.min_salary / (preferences.min_salary < 1000 ? 1 : 100_000)).toFixed(2))} lakh a year`
                    : "12 means 12 lakh"}
                </span>
              )}
            </Field>
            <Field label="Currency">
              <input
                required
                pattern="[A-Za-z]{3}"
                title="A three-letter code such as INR or USD"
                value={preferences.currency}
                onChange={(e) => prefer({ currency: e.target.value.toUpperCase() })}
                className="field"
              />
            </Field>
          </div>
        </div>
      </Section>

      <Section title="Scoring weights" note="Points for each part of the score. They must add up to 100.">
        <div className="grid gap-4 sm:grid-cols-3">
          {Object.entries(scoring.weights).map(([name, weight]) => (
            <Field key={name} label={words(name)}>
              <input
                type="number"
                required
                min={0}
                max={100}
                step="any"
                value={Number.isNaN(weight) ? "" : weight}
                onChange={(e) =>
                  change({ scoring: { ...scoring, weights: { ...scoring.weights, [name]: e.target.valueAsNumber } } })
                }
                className="field"
              />
            </Field>
          ))}
        </div>
        <p aria-live="polite" className={`mt-4 text-sm ${totalIsRight ? "text-muted" : "font-medium text-bad"}`}>
          Total: {Number.isNaN(total) ? "fill in every box" : `${total}${totalIsRight ? "" : ", which must be 100"}`}
        </p>
      </Section>

      <Section title="Job sources" note="With nothing chosen, the agent searches Himalayas, Arbeitnow, Remote OK and, if you are in India, 67 companies hiring there. Choosing any replaces that list.">
        <div className="flex flex-wrap gap-x-6 gap-y-3">
          <Check label="Himalayas (remote jobs, searched by title)" checked={sources.himalayas} onChange={(himalayas) => source({ himalayas })} />
          <Check label="Arbeitnow (mostly Europe)" checked={sources.arbeitnow} onChange={(arbeitnow) => source({ arbeitnow })} />
          <Check label="Remote OK (remote jobs)" checked={sources.remoteok} onChange={(remoteok) => source({ remoteok })} />
        </div>
        <p className="mt-3 max-w-prose text-sm text-muted">
          {adzuna
            ? "Adzuna is on. It is searched for jobs in India."
            : "Adzuna, a job search engine that covers India, is off until you add its free key. See docs/SOURCES.md."}
        </p>
        <div className="mt-5 space-y-5">
          {BOARDS.map((board) => (
            <Companies key={board} board={board} companies={sources[board]} onChange={(list) => source({ [board]: list })} />
          ))}
          <div className="max-w-56">
            <Count
              label="Most jobs to add in one search"
              min={1}
              max={300}
              value={sources.jobs_per_search}
              onChange={(jobs_per_search) => source({ jobs_per_search })}
            />
          </div>
        </div>
      </Section>

      <ErrorNote>{error}</ErrorNote>
      <div className="flex flex-wrap items-center gap-4">
        <Button kind="main" type="submit" disabled={busy || !totalIsRight}>
          Save settings
        </Button>
        <p aria-live="polite" className="text-sm text-muted">
          {justSaved && "Saved. If your preferences or sources changed, the agent is now looking for jobs that fit."}
        </p>
      </div>
    </form>
  );
}

function Often({ label, value, onChange }: { label: string; value: Every; onChange: (value: Every) => void }) {
  return (
    <Field label={label}>
      <select value={value} onChange={(e) => onChange(e.target.value as Every)} className="field w-auto">
        <option value="day">Every day</option>
        <option value="week">Every week</option>
        <option value="never">Only when I ask</option>
      </select>
    </Field>
  );
}

function Count(props: { label: string; min?: number; max: number; value: number; onChange: (value: number) => void }) {
  const { label, min = 0, max, value, onChange } = props;
  return (
    <Field label={label}>
      <input
        type="number"
        required
        min={min}
        max={max}
        value={Number.isNaN(value) ? "" : value}
        onChange={(e) => onChange(e.target.valueAsNumber)}
        className="field"
      />
    </Field>
  );
}

const PLACES = {
  greenhouse: "job-boards.greenhouse.io/BOARD",
  lever: "jobs.lever.co/BOARD",
  ashby: "jobs.ashbyhq.com/BOARD",
};

function Companies(props: {
  board: (typeof BOARDS)[number];
  companies: Record<string, string>;
  onChange: (companies: Record<string, string>) => void;
}) {
  const { board, companies, onChange } = props;
  const [name, setName] = useState("");
  const [id, setId] = useState("");
  const add = () => {
    onChange({ ...companies, [name.trim()]: id.trim() });
    setName("");
    setId("");
  };
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-medium">
        Companies on <span className="capitalize">{board}</span>
      </legend>
      <ul className="flex flex-wrap gap-2">
        {Object.entries(companies).map(([company, boardName]) => (
          <li key={company} className="flex items-center gap-2 rounded-md border border-line px-2 py-1 text-sm">
            {company} <span className="text-muted">{boardName}</span>
            <button
              type="button"
              aria-label={`Remove ${company}`}
              onClick={() => onChange(Object.fromEntries(Object.entries(companies).filter(([key]) => key !== company)))}
              className="px-1 text-muted hover:text-ink"
            >
              ×
            </button>
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap gap-2 text-sm">
        <input
          aria-label={`Company name on ${board}`}
          placeholder="Company name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          className="field sm:w-48"
        />
        <input
          aria-label={`Board name on ${board}`}
          placeholder={PLACES[board]}
          value={id}
          onChange={(e) => setId(e.target.value)}
          className="field sm:w-72"
        />
        <Button disabled={!name.trim() || !id.trim()} onClick={add}>
          Add
        </Button>
      </div>
    </fieldset>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block text-sm">
      <span className="mb-1.5 block font-medium first-letter:uppercase">{label}</span>
      {children}
    </label>
  );
}

function Check(props: { label: string; checked: boolean; onChange: (on: boolean) => void }) {
  return (
    <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" checked={props.checked} onChange={(e) => props.onChange(e.target.checked)} className="size-4 accent-accent" />
      <span className="first-letter:uppercase">{props.label}</span>
    </label>
  );
}

/** A list edited as lines of text. The server drops blank lines. */
function Lines({ label, value, onChange }: { label: string; value: string[]; onChange: (value: string[]) => void }) {
  return (
    <Field label={label}>
      <textarea rows={4} value={value.join("\n")} onChange={(e) => onChange(e.target.value.split("\n"))} className="field" />
    </Field>
  );
}
