import { type ReactNode, useState } from "react";
import { useNavigate } from "react-router";
import { type AnswersView, api, type SettingsView } from "../api";
import { useAction, useApi, useStartRun } from "../hooks";
import { Button, ErrorNote, Loading, Section } from "../ui";
import { Lines } from "./Settings";

const FROM_RESUME = ["Full name", "Email", "Phone", "City"];

/** What a new person sees first. Nothing is searched or sent until they press the button at the end. */
export function Welcome() {
  const { data, error, reload } = useApi<SettingsView>("/settings");
  if (!data) return error ? <ErrorNote>{error}</ErrorNote> : <Loading />;
  return (
    <>
      <p className="-mt-4 max-w-prose text-muted">
        RoleRadar looks for jobs that fit your resume, every hour while it runs. Your resume stays on this computer until you
        apply to a job, or until the agent does, if you allow that. Job sites are only told your job titles, country and level.
      </p>
      <AddResume names={data.resumes.map((resume) => resume.name)} onChange={reload} />
      {data.resumes.length > 0 && <Choices key={data.resumes.map((r) => r.name).join()} view={data} />}
    </>
  );
}

function AddResume({ names, onChange }: { names: string[]; onChange: () => void }) {
  const { busy, error, run } = useAction();
  return (
    <Section title="1. Add your resume" note="PDF, DOCX or TXT, up to 5 MB.">
      <ul className="space-y-2 not-empty:mb-4">
        {names.map((name) => (
          <li key={name} className="flex items-center justify-between gap-3 text-sm">
            <span className="min-w-0 wrap-anywhere">{name}</span>
            <Button
              disabled={busy}
              aria-label={`Remove ${name}`}
              onClick={() =>
                run(async () => {
                  await api("DELETE", `/resumes/${encodeURIComponent(name)}`);
                  onChange();
                })
              }
            >
              Remove
            </Button>
          </li>
        ))}
      </ul>
      <input
        type="file"
        aria-label="Your resume"
        accept=".pdf,.docx,.txt"
        disabled={busy}
        onChange={(event) => {
          const input = event.target;
          const [file] = input.files ?? [];
          if (!file) return;
          run(async () => {
            await api("PUT", `/resumes/${encodeURIComponent(file.name)}`, file);
            onChange();
          }).then(() => (input.value = ""));
        }}
        className="field"
      />
      <div className="mt-3">
        <ErrorNote>{error}</ErrorNote>
      </div>
    </Section>
  );
}

const filled = (lines: string[]) => lines.map((line) => line.trim()).filter(Boolean);

function Choices({ view }: { view: SettingsView }) {
  const { settings, from_resume: read } = view;
  const { data: answers } = useApi<AnswersView>("/answers");
  const wanted = settings.preferences;
  const [titles, setTitles] = useState(wanted.titles.length ? wanted.titles : read.titles);
  const [locations, setLocations] = useState(wanted.locations.length ? wanted.locations : read.locations);
  const [alone, setAlone] = useState<boolean>();
  const { busy, error, run } = useAction();
  const search = useStartRun();
  const navigate = useNavigate();

  const begin = () =>
    run(async () => {
      // What you did not change stays empty in Settings, so it follows your resume when you add a new one.
      const own = (now: string[], found: string[]) => (filled(now).join("\n") === found.join("\n") ? [] : filled(now));
      const preferences = { ...wanted, titles: own(titles, read.titles), locations: own(locations, read.locations) };
      await api("PUT", "/settings", { ...settings, preferences, apply_alone: alone });
      // Changed titles or places start a search by themselves.
      if (JSON.stringify(preferences) === JSON.stringify(wanted)) await search.start("/search");
      else navigate("/activity");
    });

  return (
    <>
      <Section title="2. Check what was read from it" note="Correct the titles and places here if they are wrong. Everything else can be changed in Settings.">
        <dl className="mb-5 grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[8rem_1fr]">
          {FROM_RESUME.map((name) => (
            <Pair key={name} name={name}>
              {answers?.saved[name] ?? answers?.details[name] ?? "Not found"}
            </Pair>
          ))}
          <Pair name="Skills">{read.skills.join(", ") || "Not found"}</Pair>
        </dl>
        <div className="grid gap-5 sm:grid-cols-2">
          <Lines label="Job titles, one per line" value={titles} onChange={setTitles} />
          <Lines label="Places, one per line" value={locations} onChange={setLocations} />
        </div>
        {!filled(titles).length && <p className="mt-2 text-sm">Add at least one job title, so the agent knows what to look for.</p>}
      </Section>
      <Section title="3. Who sends your applications?" note="You can change this in Settings at any time.">
        <fieldset className="space-y-4">
          <legend className="sr-only">Who sends your applications?</legend>
          <Choice name="I send every application myself" chosen={alone === false} onChoose={() => setAlone(false)}>
            The agent finds jobs and fills in forms for you to check. You press Submit. A good choice to start with.
          </Choice>
          <Choice name="The agent may also send some by itself" chosen={alone === true} onChoose={() => setAlone(true)}>
            It sends real applications in your name <strong className="font-semibold">without asking you first</strong>, but only
            on forms that need no account, have no bot check, and ask nothing it cannot answer from your details.
          </Choice>
        </fieldset>
      </Section>
      <ErrorNote>{error ?? search.error}</ErrorNote>
      <Button kind="main" disabled={busy || search.busy || alone === undefined || !filled(titles).length} onClick={begin}>
        Start looking for jobs
      </Button>
    </>
  );
}

const Pair = ({ name, children }: { name: string; children: ReactNode }) => (
  <>
    <dt className="text-muted">{name}</dt>
    <dd className="mb-2 wrap-anywhere sm:mb-0">{children}</dd>
  </>
);

function Choice(props: { name: string; chosen: boolean; onChoose: () => void; children: ReactNode }) {
  return (
    <label className="flex gap-3 text-sm">
      <input type="radio" name="who-sends" checked={props.chosen} onChange={props.onChoose} className="mt-1 size-4 shrink-0" />
      <span className="max-w-prose">
        <span className="font-medium">{props.name}</span>
        <span className="mt-0.5 block text-muted">{props.children}</span>
      </span>
    </label>
  );
}
