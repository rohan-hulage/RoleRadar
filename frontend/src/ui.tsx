import type { ButtonHTMLAttributes, ReactNode } from "react";

export function Page({ title, actions, children }: { title: string; actions?: ReactNode; children: ReactNode }) {
  return (
    <main className="mx-auto w-full max-w-5xl px-4 py-6 sm:px-8 sm:py-10">
      <title>{`${title} - RoleRadar`}</title>
      <header className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold tracking-tight text-balance">{title}</h1>
        {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
      </header>
      <div className="space-y-6">{children}</div>
    </main>
  );
}

export function Section({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section className="rounded-lg border border-line bg-surface p-5">
      <h2 className="font-semibold">{title}</h2>
      {note && <p className="mt-1 max-w-prose text-sm text-muted">{note}</p>}
      <div className="mt-4">{children}</div>
    </section>
  );
}

const BUTTONS = {
  main: "bg-accent text-surface hover:opacity-90",
  plain: "border border-control hover:bg-page",
  danger: "border border-control text-bad hover:bg-page",
};
export const buttonStyle = (kind: keyof typeof BUTTONS = "plain") =>
  `inline-flex items-center justify-center rounded-md px-3.5 py-2 text-sm font-medium disabled:opacity-50 ${BUTTONS[kind]}`;

export function Button({
  kind,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { kind?: keyof typeof BUTTONS }) {
  return <button type="button" {...props} className={buttonStyle(kind)} />;
}

export function ErrorNote({ children }: { children?: ReactNode }) {
  if (!children) return null;
  return (
    <p role="alert" className="rounded-md border border-bad px-4 py-3 text-sm wrap-anywhere">
      <span className="font-semibold text-bad">Problem: </span>
      {children}
    </p>
  );
}

export function Notice({ children }: { children: ReactNode }) {
  return <div className="rounded-md bg-warn px-4 py-3 text-sm wrap-anywhere">{children}</div>;
}

/** A guide on the project's page, because an installed copy does not have the files. */
export function Guide({ name, children }: { name: string; children: ReactNode }) {
  const url = `https://github.com/rohan-hulage/RoleRadar/blob/main/docs/${name}.md`;
  return (
    <a href={url} target="_blank" rel="noopener noreferrer" className="underline underline-offset-2">
      {children}
    </a>
  );
}

export const Loading = () => <p className="text-muted">Loading…</p>;
export const Empty = ({ children }: { children: ReactNode }) => <p className="text-sm text-muted">{children}</p>;

/** Links come from job boards, so only ordinary web addresses are made clickable. */
export function SourceLink({ source, url }: { source: string; url: string | null }) {
  if (!url || !/^https?:\/\//i.test(url)) return <span>{source}</span>;
  return (
    <a href={url} target="_blank" rel="noopener" className="text-accent underline underline-offset-2">
      View on {source}
    </a>
  );
}

/** One horizontal bar with its value at the end. */
export function Bar({ value, max, track = false }: { value: number; max: number; track?: boolean }) {
  return (
    <span aria-hidden className={`block h-3 w-full rounded-r ${track ? "bg-track" : ""}`}>
      <span className="block h-full rounded-r bg-bar" style={{ width: `${max ? (100 * value) / max : 0}%` }} />
    </span>
  );
}

export const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? "" : "s"}`;
export const words = (name: string) => name.replaceAll("_", " ");
export const daysSince = (day: string) => Math.floor((Date.now() - new Date(`${day}T00:00`).getTime()) / 86_400_000);
export const showTime = (iso: string) => {
  const at = new Date(iso);
  const today = at.toDateString() === new Date().toDateString();
  return at.toLocaleString(undefined, today ? { timeStyle: "short" } : { dateStyle: "medium", timeStyle: "short" });
};
export const showDate = (iso: string) =>
  new Date(iso.length === 10 ? `${iso}T00:00` : iso).toLocaleDateString(undefined, { dateStyle: "medium" });
