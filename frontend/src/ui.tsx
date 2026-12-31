import { type ButtonHTMLAttributes, type ReactNode, useEffect, useRef, useState } from "react";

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

/** Moves a list left if it would run past the right edge. */
function keepOnScreen(list: HTMLElement | null) {
  if (!list) return;
  list.style.left = "0px";
  const space = document.documentElement.clientWidth - 8 - list.getBoundingClientRect().right;
  list.style.left = `${Math.min(0, space)}px`;
}

/** A list to tick several things in. It opens below its button, and closes with Escape or when you go elsewhere. */
export function Choices(props: {
  name: string;
  /** What the first tick, for everything, says. */
  all: string;
  options: string[];
  /** An option that already covers the others, so it is ticked alone. */
  whole?: string;
  chosen: string[];
  onChange: (chosen: string[]) => void;
}) {
  const { name, all, options, whole, chosen, onChange } = props;
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const leave = ({ target }: Event) => {
      if (!box.current?.contains(target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", leave);
    document.addEventListener("focusin", leave);
    return () => {
      document.removeEventListener("pointerdown", leave);
      document.removeEventListener("focusin", leave);
    };
  }, [open]);

  const single = options.filter((option) => option !== whole);
  const hasAll = single.every((option) => chosen.includes(option));
  const toggle = (option: string) => {
    const next = option === whole ? [whole] : single.filter((one) => (one === option) !== chosen.includes(one));
    onChange(option === whole && chosen.includes(whole) ? [] : next);
  };
  const text = chosen.length === 1 ? chosen[0] : hasAll ? all : chosen.length ? `${chosen.length} ${name.toLowerCase()}` : `Choose ${name.toLowerCase()}`;
  const row = "flex cursor-pointer items-center gap-2.5 px-3 py-2 hover:bg-page";
  return (
    <div
      ref={box}
      className="relative"
      onKeyDown={(event) => {
        if (event.key !== "Escape" || !open) return;
        setOpen(false);
        button.current?.focus();
      }}
    >
      <button
        ref={button}
        type="button"
        aria-expanded={open}
        aria-label={`${name}: ${text}`}
        onClick={() => setOpen(!open)}
        className="field flex items-center gap-2 text-left"
      >
        {text}
        <svg aria-hidden viewBox="0 0 12 12" className="size-3 shrink-0" fill="none" stroke="currentColor" strokeWidth="1.5">
          <path d="m2 4 4 4 4-4" />
        </svg>
      </button>
      {open && (
        <fieldset ref={keepOnScreen} className="absolute z-10 mt-1 max-h-80 w-max max-w-[calc(100vw-1rem)] min-w-full overflow-y-auto rounded-md border border-control bg-surface py-1 shadow-lg">
          <legend className="sr-only">{name}</legend>
          {single.length > 1 && (
            <label className={`${row} border-b border-line`}>
              <input type="checkbox" checked={hasAll} onChange={() => onChange(hasAll ? [] : single)} className="size-4 accent-accent" />
              {all}
            </label>
          )}
          {options.map((option) => (
            <label key={option} className={`${row} ${option === whole ? "border-t border-line" : ""}`}>
              <input
                type="checkbox"
                checked={chosen.includes(option)}
                onChange={() => toggle(option)}
                className="size-4 accent-accent"
              />
              {option === whole ? `All of ${option}` : option}
            </label>
          ))}
        </fieldset>
      )}
    </div>
  );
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
