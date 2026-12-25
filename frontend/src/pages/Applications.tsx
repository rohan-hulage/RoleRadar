import { useState } from "react";
import { Link } from "react-router";
import { api, type Application, type State, STATES } from "../api";
import { useAction, useApi, useStartRun } from "../hooks";
import { Button, Empty, ErrorNote, Loading, Page, plural, Section, showDate, SourceLink } from "../ui";

const NAMES: Record<State, string> = {
  applied: "Applied",
  interview: "Interview",
  offer: "Offer",
  rejected: "Rejected",
};
type Group = State | "all" | "quiet";
const QUIET_DAYS = 14;
const daysSince = (iso: string) => Math.floor((Date.now() - new Date(`${iso}T00:00`).getTime()) / 86_400_000);
const isQuiet = (item: Application) => item.state === "applied" && daysSince(item.updated_on) >= QUIET_DAYS;
const isDue = (item: Application) => Boolean(item.follow_up_on && daysSince(item.follow_up_on) >= 0);

export function Applications() {
  const { data, error, reload } = useApi<Application[]>("/applications");
  const updates = useStartRun();
  const [adding, setAdding] = useState(false);
  return (
    <Page
      title="Applied jobs"
      actions={
        <>
          <Button onClick={() => setAdding(!adding)} aria-expanded={adding}>
            Add a job I applied to
          </Button>
          <Button kind="main" disabled={updates.busy} onClick={() => updates.start("/updates")}>
            Check email for updates
          </Button>
        </>
      }
    >
      <ErrorNote>{error ?? updates.error}</ErrorNote>
      {adding && (
        <AddApplication
          onDone={() => {
            setAdding(false);
            reload();
          }}
        />
      )}
      {!data && !error && <Loading />}
      {data && <List items={data} onChange={reload} />}
    </Page>
  );
}

function List({ items, onChange }: { items: Application[]; onChange: () => void }) {
  const [show, setShow] = useState<Group>("all");
  const [text, setText] = useState("");
  const wanted = text.trim().toLowerCase();
  const inGroup = (group: Group) =>
    items.filter((item) => (group === "all" ? true : group === "quiet" ? isQuiet(item) : item.state === group));
  const shown = inGroup(show).filter((item) => `${item.title ?? ""} ${item.company}`.toLowerCase().includes(wanted));
  const days = Map.groupBy(shown, (item) => item.applied_on ?? "");
  const groups: [Group, string][] = [
    ["all", "All"],
    ...STATES.map((state): [Group, string] => [state, NAMES[state]]),
    ["quiet", "No reply"],
  ];
  return (
    <>
      <div role="group" aria-label="Show applications" className="grid grid-cols-3 gap-2 sm:grid-cols-6">
        {groups.map(([group, name]) => (
          <button
            key={group}
            type="button"
            aria-pressed={show === group}
            title={group === "quiet" ? `Applied, with no news for ${QUIET_DAYS} days` : undefined}
            onClick={() => setShow(group)}
            className={`rounded-lg border bg-surface px-3 py-3 text-left ${show === group ? "border-accent" : "border-line hover:border-control"}`}
          >
            <span className="block text-2xl font-semibold tabular-nums">{inGroup(group).length}</span>
            <span className="text-sm text-muted">{name}</span>
          </button>
        ))}
      </div>
      <section aria-label="Applied jobs" className="rounded-lg border border-line bg-surface">
        <div className="border-b border-line px-5 py-4 text-sm">
          <input
            type="search"
            aria-label="Search applied jobs"
            placeholder="Title or company"
            value={text}
            onChange={(e) => setText(e.target.value)}
            className="field sm:w-64"
          />
        </div>
        {!shown.length && (
          <div className="p-5">
            <Empty>
              {items.length
                ? "None here."
                : "No applied jobs yet. Jobs the agent applies to, jobs you mark as applied, and jobs found in your email appear here with their date."}
            </Empty>
          </div>
        )}
        {[...days].map(([day, applied]) => (
          <div key={day} className="border-b border-line px-5 last:border-0">
            <h2 className="pt-5 font-semibold">
              {day ? `Applied ${showDate(day)}` : "Date not known"}{" "}
              <span className="font-normal text-muted">({plural(applied.length, "job")})</span>
            </h2>
            <ul className="divide-y divide-line">
              {applied.map((item) => (
                <Row key={item.id} item={item} onChange={onChange} />
              ))}
            </ul>
          </div>
        ))}
      </section>
    </>
  );
}

const BY = { you: "You applied", agent: "The agent applied", email: "Found in your email" };

function Row({ item, onChange }: { item: Application; onChange: () => void }) {
  const { busy, error, run } = useAction();
  const save = (changes: Partial<Application>) =>
    run(async () => {
      const { state, follow_up_on } = { ...item, ...changes };
      await api("PATCH", `/applications/${item.id}`, { state, follow_up_on });
      onChange();
    });
  const remove = () =>
    run(async () => {
      if (!window.confirm(`Remove ${item.title ?? "this application"} at ${item.company} from the list?`)) return;
      await api("DELETE", `/applications/${item.id}`);
      onChange();
    });
  const title = item.title ?? "Role not named";
  return (
    <li className="grid gap-x-4 gap-y-3 py-4 md:grid-cols-[1fr_auto]">
      <div className="min-w-0">
        <p className="font-medium wrap-anywhere">
          {item.job_id ? (
            <Link to={`/jobs/${item.job_id}`} className="underline-offset-2 hover:underline">
              {title}
            </Link>
          ) : (
            title
          )}{" "}
          <span className="font-normal text-muted">at {item.company}</span>
        </p>
        <p className="text-sm text-muted">
          {BY[item.applied_by]}
          {item.applied_on && ` on ${showDate(item.applied_on)}`}
          {item.url && (
            <>
              {" "}
              · <SourceLink source={item.source ?? "site"} url={item.url} />
            </>
          )}
        </p>
        {item.note && (
          <p className="mt-1 text-sm wrap-anywhere">
            {item.from_email ? `Email, ${showDate(item.updated_on)}: “${item.note}”` : item.note}
          </p>
        )}
        {isQuiet(item) && <p className="mt-1 text-sm">No reply for {daysSince(item.updated_on)} days.</p>}
        {isDue(item) && <p className="mt-1 text-sm font-medium">Follow up now.</p>}
        <ErrorNote>{error}</ErrorNote>
      </div>
      <div className="flex flex-wrap items-end gap-2 text-sm">
        <label>
          <span className="mb-1 block text-muted">Status</span>
          <select
            value={item.state}
            disabled={busy}
            onChange={(e) => save({ state: e.target.value as State })}
            className="field w-auto"
          >
            {STATES.map((state) => (
              <option key={state} value={state}>
                {NAMES[state]}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span className="mb-1 block text-muted">Follow up on</span>
          <input
            type="date"
            value={item.follow_up_on ?? ""}
            disabled={busy}
            onChange={(e) => save({ follow_up_on: e.target.value || null })}
            className="field w-auto"
          />
        </label>
        <Button disabled={busy} onClick={remove} aria-label={`Remove ${title} at ${item.company}`}>
          Remove
        </Button>
      </div>
    </li>
  );
}

function AddApplication({ onDone }: { onDone: () => void }) {
  const [form, setForm] = useState({ title: "", company: "", url: "", applied_on: "" });
  const { busy, error, run } = useAction();
  const input = (name: keyof typeof form, label: string, type = "text") => (
    <label className="block text-sm">
      <span className="mb-1.5 block font-medium">{label}</span>
      <input
        type={type}
        required={name === "title" || name === "company"}
        value={form[name]}
        onChange={(e) => setForm({ ...form, [name]: e.target.value })}
        className="field"
      />
    </label>
  );
  return (
    <Section title="Add a job you applied to" note="For a job you applied to somewhere else.">
      <form
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          run(async () => {
            await api("POST", "/applications", { ...form, url: form.url || null, applied_on: form.applied_on || null });
            onDone();
          });
        }}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          {input("title", "Job title")}
          {input("company", "Company")}
          {input("url", "Link (optional)", "url")}
          {input("applied_on", "Date you applied (today if empty)", "date")}
        </div>
        <ErrorNote>{error}</ErrorNote>
        <Button kind="main" type="submit" disabled={busy}>
          Add
        </Button>
      </form>
    </Section>
  );
}
