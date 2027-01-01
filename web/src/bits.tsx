// Small pieces both the desk and the locker are made of.

import { Component, createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import type { Backend } from "./api";
import { http } from "./api";
import { WAX, waxPaths } from "./wax";

export const BackendContext = createContext<Backend>(http);
export const useBackend = () => useContext(BackendContext);

export const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
export const said = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function Problem({ children }: { children: ReactNode }) {
  return children ? (
    <p className="problem" role="alert">
      {children}
    </p>
  ) : null;
}

/** The last resort: says what happened instead of leaving an empty page. Nothing that was kept can be lost here. */
export class Fallen extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <main className="fallen paper">
        <h1>This page stopped working.</h1>
        <p>What you kept is safe in the evidence locker. Reload the page to go on.</p>
        <p>
          <code>{this.state.error.message}</code>
        </p>
        <button type="button" className="btn solid" onClick={() => location.reload()}>
          Reload
        </button>
      </main>
    );
  }
}

export function Wax({ hash, size = 92 }: { hash: string; size?: number }) {
  const { edge, marks } = waxPaths(hash);
  return (
    <svg className="wax" width={size} height={size} viewBox="0 0 100 100" aria-hidden="true">
      <path d={edge} fill={WAX.rim} stroke={WAX.rim} strokeWidth="4" strokeLinejoin="round" />
      <circle cx="50" cy="50" r="34" fill={WAX.face} stroke={WAX.groove} strokeWidth="2.5" />
      <path d={WAX.shineAt} fill="none" stroke={WAX.shine} strokeWidth="3" strokeLinecap="round" opacity=".7" />
      <path d={marks} stroke={WAX.mark} strokeWidth="1.5" />
    </svg>
  );
}

export function CopyButton({ text, children, className = "btn" }: { text: string; children: ReactNode; className?: string }) {
  const [done, setDone] = useState(false);
  useEffect(() => {
    if (!done) return;
    const t = setTimeout(() => setDone(false), 1800);
    return () => clearTimeout(t);
  }, [done]);
  return (
    <button type="button" className={className} onClick={() => navigator.clipboard.writeText(text).then(() => setDone(true), () => undefined)}>
      {done ? "Copied" : children}
    </button>
  );
}

/** The part of the address after "#", so the back button closes the locker. */
export function useHash(): [string, (to: string) => void] {
  const [hash, setHash] = useState(() => location.hash.slice(1));
  useEffect(() => {
    const read = () => setHash(location.hash.slice(1));
    addEventListener("hashchange", read);
    return () => removeEventListener("hashchange", read);
  }, []);
  return [hash, useCallback((to: string) => void (location.hash = to), [])];
}

/** Asks for one or more pictures. Render `input` anywhere and call `choose`. */
export function usePicker(onFiles: (files: File[]) => void, multiple = false) {
  const [input, setInput] = useState<HTMLInputElement | null>(null);
  return {
    choose: () => input?.click(),
    input: (
      <input
        ref={setInput}
        type="file"
        accept="image/*"
        multiple={multiple}
        hidden
        onChange={(e) => {
          const files = [...(e.target.files ?? [])];
          e.target.value = "";
          if (files.length) onFiles(files);
        }}
      />
    ),
  };
}

export function KeyForm({ onSaved }: { onSaved: () => void }) {
  const api = useBackend();
  const [key, setKey] = useState("");
  const [problem, setProblem] = useState("");
  return (
    <form
      className="keyform"
      onSubmit={(e) => {
        e.preventDefault();
        setProblem("");
        api.saveSearchKey(key).then(onSaved, (x) => setProblem(said(x)));
      }}
    >
      <label htmlFor="searchkey">SerpApi key</label>
      <div>
        <input id="searchkey" type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} />
        <button className="btn" disabled={!key.trim()}>
          Save
        </button>
      </div>
      <p>
        Get one at{" "}
        <a href="https://serpapi.com/manage-api-key" target="_blank" rel="noreferrer">
          serpapi.com
        </a>
        . It is stored on this computer only.
      </p>
      <Problem>{problem}</Problem>
    </form>
  );
}
