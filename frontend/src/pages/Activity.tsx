import { Link, useParams } from "react-router";
import { isActive, type Run } from "../api";
import { useApi } from "../hooks";
import { buttonStyle, Empty, ErrorNote, Loading, Page, Section, words } from "../ui";

const INTAKE = ["collect", "remove_duplicates_and_expired", "shortlist"];
const SCORING = ["extract", "find_evidence", "score", "recommend"];
const STEPS: Record<string, string[]> = {
  search: [...INTAKE, ...SCORING],
  import: [...INTAKE, ...SCORING],
  form: ["open form", "attach resume", "fill in form", "wait for you"],
};
const STATUS = { queued: "Waiting for its turn", running: "Running", done: "Finished", failed: "Failed" };

export function Activity() {
  const { id } = useParams();
  const runs = useApi<Run[]>("/runs", (list) => list.some(isActive));
  const selected = id ?? runs.data?.[0]?.run_id ?? null;
  return (
    <Page title="Agent activity">
      <ErrorNote>{runs.error}</ErrorNote>
      {!runs.data && !runs.error && <Loading />}
      {runs.data?.length === 0 && <Empty>Nothing has run yet. Add your resume to start.</Empty>}
      {selected && (
        <div className="grid items-start gap-6 lg:grid-cols-[1fr_16rem]">
          <RunView key={selected} id={selected} />
          <nav aria-label="Recent work">
            <h2 className="mb-2 font-semibold">Recent work</h2>
            <ul className="space-y-1">
              {runs.data?.map((run) => (
                <li key={run.run_id}>
                  <Link
                    to={`/activity/${run.run_id}`}
                    aria-current={run.run_id === selected ? "true" : undefined}
                    className="block rounded-md border border-transparent px-3 py-2 text-sm hover:bg-surface aria-[current]:border-line aria-[current]:bg-surface"
                  >
                    <span className="block truncate">{run.title}</span>
                    <span className="text-muted">
                      {STATUS[run.status]}, {new Date(run.started_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
        </div>
      )}
    </Page>
  );
}

function RunView({ id }: { id: string }) {
  const { data: run, error } = useApi<Run>(`/runs/${id}`, isActive);
  if (!run) return error ? <ErrorNote>{error}</ErrorNote> : <Loading />;
  return (
    <div className="min-w-0 space-y-6">
      <Section title={run.title}>
        <div aria-live="polite">
          <p className={run.status === "failed" ? "text-bad" : ""}>
            <strong className="font-semibold">{STATUS[run.status]}.</strong>{" "}
            <span className="text-ink wrap-anywhere">{run.summary}</span>
          </p>
        </div>
        {STEPS[run.kind] && <StepList run={run} />}
        {run.status === "done" && (
          <div className="mt-5 flex flex-wrap gap-2">
            {["search", "alerts", "import", "apply", "form"].includes(run.kind) && (
              <Link to="/" className={buttonStyle()}>
                See your jobs
              </Link>
            )}
            {!["search", "alerts", "import"].includes(run.kind) && (
              <Link to="/applications" className={buttonStyle()}>
                See applied jobs
              </Link>
            )}
          </div>
        )}
      </Section>
      <Section title="Log">
        {!run.events.length && <Empty>No steps yet.</Empty>}
        <ol className="space-y-2 text-sm">
          {run.events.map((event, index) => (
            <li key={index} className="grid gap-x-3 sm:grid-cols-[5.5rem_1fr]">
              <time dateTime={event.at} className="text-muted tabular-nums">
                {new Date(event.at).toLocaleTimeString()}
              </time>
              <p className="wrap-anywhere">
                <span className="inline-block font-medium first-letter:uppercase">{words(event.step)}</span>
                {event.job && <span className="text-muted"> ({event.job})</span>}: {event.detail}
              </p>
            </li>
          ))}
        </ol>
      </Section>
    </div>
  );
}

/** The workflow steps, with the one in progress marked. When many jobs run, it follows the current job. */
function StepList({ run }: { run: Run }) {
  const steps = STEPS[run.kind] ?? [];
  const last = run.events.findLast((event) => steps.includes(event.step)); // Some events are only notes.
  const position = last ? steps.indexOf(last.step) : -1;
  const nextJob = ["search", "alerts"].includes(run.kind) && isActive(run) && position === steps.length - 1;
  const doneUpTo = nextJob ? INTAKE.length - 1 : position;
  return (
    <ol className="mt-5 space-y-2">
      {steps.map((step, index) => {
        // The form is open in Chrome until the person presses Submit there.
        const waiting = step === "wait for you" && index <= doneUpTo && run.status !== "done";
        const done = index <= doneUpTo && !waiting;
        const now = run.status === "running" && index === doneUpTo + 1;
        const failed = run.status === "failed" && index === doneUpTo + 1;
        const label = waiting ? "waiting for you" : done ? "done" : now ? "in progress" : failed ? "stopped here" : "not started";
        return (
          <li key={step} className={`flex items-center gap-3 ${done || now || failed || waiting ? "" : "text-muted"}`}>
            <span
              aria-hidden
              className={`grid size-5 place-items-center rounded-full border text-xs ${done ? "border-good text-good" : failed ? "border-bad text-bad" : now ? "animate-pulse border-accent bg-track" : waiting ? "border-accent" : "border-line"}`}
            >
              {done ? "✓" : failed ? "×" : ""}
            </span>
            <span className="first-letter:uppercase">{words(step)}</span>
            <span className={now || waiting ? "text-sm text-muted" : "sr-only"}>{label}</span>
          </li>
        );
      })}
    </ol>
  );
}
