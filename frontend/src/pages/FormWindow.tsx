import { useEffect, useRef, useState } from "react";
import { useParams } from "react-router";
import { api } from "../api";
import { useAction } from "../hooks";
import { Button, buttonStyle, ErrorNote } from "../ui";

/** The part of noVNC that is used here. It comes with the server, and not with these pages. */
interface Screen extends EventTarget {
  scaleViewport: boolean;
  focus(): void;
  disconnect(): void;
  sendKey(key: number, code: string, down?: boolean): void;
  clipboardPasteFrom(text: string): void;
}
const CONTROL = 0xffe3;
const SHORTCUTS = ["a", "c", "v", "x", "z"];

/** The Chrome window with an application form, when the agent runs on a computer without a screen. */
export function FormWindow() {
  const { id } = useParams();
  const place = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<"opening" | "open" | "closed">("opening");
  const [canPaste, setCanPaste] = useState(true);
  const closing = useAction();

  useEffect(() => {
    let screen: Screen | undefined;
    let left = false;
    const connect = async () => {
      const program = "/novnc/core/rfb.js";
      const { default: RFB } = await import(/* @vite-ignore */ program);
      if (left || !place.current) return;
      const address = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/jobs/${id}/form/screen`;
      const opened: Screen = new RFB(place.current, address);
      opened.scaleViewport = true;
      opened.addEventListener("connect", () => {
        setState("open");
        opened.focus();
      });
      opened.addEventListener("disconnect", () => setState("closed"));
      opened.addEventListener("clipboard", (event) => {
        navigator.clipboard?.writeText((event as CustomEvent<{ text: string }>).detail.text).catch(() => {});
      });
      screen = opened;
    };
    connect().catch(() => setState("closed"));

    // Copy and paste work with the keys of your own computer, so Command on a Mac becomes Control here.
    const onKey = async (event: KeyboardEvent) => {
      const key = event.key.toLowerCase();
      if (!screen || !(event.metaKey || event.ctrlKey) || event.altKey || !SHORTCUTS.includes(key)) return;
      if (!place.current?.contains(event.target as Node)) return;
      event.preventDefault();
      event.stopPropagation();
      if (key === "v") {
        const text = await navigator.clipboard.readText().catch(() => null);
        setCanPaste(text !== null);
        if (!text) return;
        screen.clipboardPasteFrom(text);
      }
      screen.sendKey(CONTROL, "ControlLeft", true);
      screen.sendKey(key.charCodeAt(0), `Key${key.toUpperCase()}`);
      screen.sendKey(CONTROL, "ControlLeft", false);
    };
    window.addEventListener("keydown", onKey, true);
    return () => {
      left = true;
      window.removeEventListener("keydown", onKey, true);
      screen?.disconnect();
    };
  }, [id]);

  return (
    <div className="flex h-dvh flex-col bg-page">
      <header className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-b border-line bg-surface px-4 py-2.5">
        <p aria-live="polite" className="text-sm">
          {state === "opening" && "Opening the form…"}
          {state === "open" && "Answer what is left, check the answers, then press Submit in the form. What you type is saved."}
          {state === "closed" && "The form is closed. If you sent it, the job is on your Applied page."}
        </p>
        {state === "closed" ? (
          <a href="/" className={buttonStyle()}>
            See your jobs
          </a>
        ) : (
          <Button disabled={closing.busy} onClick={() => closing.run(() => api("DELETE", `/jobs/${id}/form`))}>
            Finish later
          </Button>
        )}
        <ErrorNote>{closing.error ?? (canPaste ? undefined : "Your browser did not let this page paste. Allow the clipboard for it, or type the text.")}</ErrorNote>
      </header>
      <div ref={place} className={`min-h-0 flex-1 ${state === "closed" ? "hidden" : ""}`} />
    </div>
  );
}
