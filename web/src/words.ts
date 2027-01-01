// Numbers and dates, said the same way everywhere.

import type { Aim, CaseView, Exhibit } from "./api";

/** A score with two decimals and a real minus sign; never "-0.00". */
export function score(n: number): string {
  const text = Math.abs(n).toFixed(2);
  return (n < 0 && Number(text) ? "\u2212" : "") + text;
}

const DAY = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric" });
const MINUTE = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "UTC" });
export const day = (seconds: number) => DAY.format(seconds * 1000);
export const utc = (seconds: number) => `${MINUTE.format(seconds * 1000)} UTC`;
export const number = (n: number) => n.toLocaleString("en-GB");

/** "1 in 7", rounded so that it never sounds more exact than it is. */
export function oneIn(chance: number): string {
  if (chance >= 0.5) return "better than even";
  if (chance < 1e-4) return "less than 1 in 10,000";
  const n = 1 / chance;
  const step = 10 ** Math.max(0, Math.floor(Math.log10(n)) - 1);
  return `about 1 in ${number(Math.round(n / step) * step)}`;
}

export function size(bytes: number): string {
  if (bytes < 1024 * 1024) return `${number(Math.max(1, Math.round(bytes / 1024)))} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export const matched = (e: Pick<Exhibit, "outcome">) => e.outcome === "same_face" || e.outcome === "same_photo";
export const plural = (n: number, one: string, many = `${one}s`) => `${number(n)} ${n === 1 ? one : many}`;

/** What the desk is about: whose face, or which photo. Before a search it goes by who was recognised. */
export const aimOf = (view: CaseView | null): Aim => (view?.example ? "famous" : (view?.search?.aim ?? (view?.person ? "famous" : view?.live_ok ? "me" : "photo")));
/** What to write under the portrait. */
export const nameOf = (view: CaseView | null): string => ({ photo: "On file", famous: view?.person?.name ?? "On file", me: "You" })[aimOf(view)];

const LAST = "Other websites";
/** The pages that matched and were not turned down, under their platform: the one with most pages first, the rest of the web last. */
export function byPlatform(exhibits: Exhibit[]): [string, Exhibit[]][] {
  const groups = new Map<string, Exhibit[]>();
  for (const e of exhibits)
    if (e.origin === "web" && matched(e) && e.answer !== "not_me") groups.set(e.platform, [...(groups.get(e.platform) ?? []), e]);
  for (const found of groups.values()) found.sort(closest);
  return [...groups].sort(([a, x], [b, y]) => Number(a === LAST) - Number(b === LAST) || y.length - x.length || a.localeCompare(b));
}
/** The surest match first. A copy of the photo is as sure as it gets. */
export const closest = (a: Exhibit, b: Exhibit) => rank(b) - rank(a) || b.score - a.score;
/** What to pin up: the closest page of each different picture, and only then pictures that are up already. */
export function pins(mine: Exhibit[], room: number): { best: Exhibit[]; different: number } {
  const up = new Set<number>();
  const fresh: Exhibit[] = [];
  const again: Exhibit[] = [];
  for (const e of [...mine].sort(closest)) {
    (e.picture && up.has(e.picture) ? again : fresh).push(e);
    up.add(e.picture);
  }
  return { best: [...fresh, ...again].slice(0, room), different: fresh.length };
}
const rank = (e: Exhibit) => (e.outcome === "same_photo" ? 2 : e.standing === "strong" ? 1 : 0);
