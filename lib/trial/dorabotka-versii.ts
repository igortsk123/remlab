// Версии плана «Поправить рамкой» для листалки (Z44, К4б): 0 — исходная, 1 — после первой удавшейся правки, 2 — после второй. Чистый вывод из фактов
// (удавшиеся правки + журнал выбора `trial_dorabotka_vybor` + текущий номер тура) и снимки байтов, которых больше нет среди `bundle-<N>.json`
// (на публикации `pruneBundles` держит две последние версии — исходная ушла бы после второй правки).
//
// Номера тура только растут. «События» — номера, с которых версия плана стала текущей: база первой удавшейся правки (версия 0), результат каждой
// удавшейся правки (версии 1, 2), каждый выбор (версия → её новый номер). Версия плана любого номера тура V — та, чьё событие последнее среди ≤ V:
// так ручные правки («Сохранить», К9; они публикуют обычный новый номер) достаются той версии, что была текущей. Последний номер версии — наибольший из
// её событий, баз следующих правок, номеров «покинутой версии» из журнала и текущего номера (если он её). Он не равен событию — значит, её правили руками; выбор версии с ручными правками переносит признак на свой номер (`ruchnaya` строки журнала).

import { randomBytes } from "node:crypto";
import { constants, promises as fs } from "node:fs";
import path from "node:path";
import type { DorabotkaVersiya } from "@/contracts/trial-dorabotka";
import { bundleDir, readBundle } from "@/lib/trial/bundle";

export type EditFact = { baza: number; result: number };
export type VyborFact = { nomer: number; versiya: number; izNomer: number | null; izVersiya: number | null; ruchnaya: boolean };

const PODPIS = ["iskhodnaya", "pervaya", "vtoraya"] as const;

type Event = { v: number; nomer: number };

function eventsOf(edits: readonly EditFact[], vybory: readonly VyborFact[]): Event[] {
  if (edits.length === 0) return [];
  const events: Event[] = [{ v: edits[0]!.baza, nomer: 0 }];
  edits.forEach((e, i) => events.push({ v: e.result, nomer: i + 1 }));
  vybory.forEach((x) => events.push({ v: x.versiya, nomer: x.nomer }));
  return events.sort((a, b) => a.v - b.v);
}

const slotIn = (events: readonly Event[], v: number): number | null => {
  let s: number | null = null;
  for (const e of events) if (e.v <= v) s = e.nomer;
  return s;
};

/** Версия плана (0, 1, 2), к которой относится номер тура `v`; null — правок ещё нет или номер старше исходной. */
export const slotOfVersion = (edits: readonly EditFact[], vybory: readonly VyborFact[], v: number): number | null => slotIn(eventsOf(edits, vybory), v);

/** Удавшиеся правки по порядку номеров (не больше двух) + выборы по порядку → версии для листалки и номер текущей версии плана (null — не определить). */
export function deriveVersii(edits: readonly EditFact[], vybory: readonly VyborFact[], current: number): { versii: DorabotkaVersiya[]; tekushchaya: number | null } {
  if (edits.length === 0) return { versii: [], tekushchaya: null };
  const events = eventsOf(edits, vybory);
  const slotAt = (v: number): number | null => slotIn(events, v);
  const latest = new Map<number, number>();
  const own = new Map<number, Set<number>>();
  const seen = (nomer: number, v: number, isEvent: boolean): void => {
    latest.set(nomer, Math.max(latest.get(nomer) ?? 0, v));
    if (isEvent) own.set(nomer, (own.get(nomer) ?? new Set<number>()).add(v));
  };
  const hand = new Set(vybory.filter((x) => x.ruchnaya).map((x) => x.versiya));   // выбор версии с ручными правками: признак едет на новый номер
  events.forEach((e) => seen(e.nomer, e.v, true));
  edits.slice(1).forEach((e) => { const s = slotAt(e.baza); if (s !== null) seen(s, e.baza, false); });
  vybory.forEach((x) => { if (x.izNomer !== null && x.izVersiya !== null) seen(x.izNomer, x.izVersiya, false); });
  const tekushchaya = slotAt(current);
  if (tekushchaya !== null) seen(tekushchaya, current, false);
  const versii: DorabotkaVersiya[] = [];
  for (let n = 0; n <= Math.min(edits.length, 2); n++) {
    const v = latest.get(n);
    if (v === undefined) continue;
    const ruchnaya = !(own.get(n)?.has(v) ?? false) || hand.has(v);
    versii.push({ nomer: n, podpis: PODPIS[n]!, versiya_tura: v, tekushchaya: n === tekushchaya, ...(ruchnaya ? { ruchnaya: true } : {}) });
  }
  return { versii, tekushchaya };
}

const snapName = (version: number): string => `v${version}.json`;

async function snapDir(dir: string, id: string, create: boolean): Promise<string | null> {
  const d = bundleDir(dir, id);
  if (!d) return null;
  const s = path.join(d, "versii");
  if (create) await fs.mkdir(s, { recursive: true });
  const st = await fs.lstat(s).catch(() => null);
  const root = await fs.lstat(d).catch(() => null);
  return st?.isDirectory() && root?.isDirectory() ? s : null;
}

/** Снимок байтов номера тура в `<папка задания>/versii/v<N>.json` (рядом с `bundle-<N>.json`, но `pruneBundles` его не трогает). Номер неизменяем: есть — не пишем. */
export async function writeSnapshot(dir: string, id: string, version: number, text: string): Promise<void> {
  const s = await snapDir(dir, id, true);
  if (!s) throw new Error("snapshot_dir_not_a_directory");
  const target = path.join(s, snapName(version));
  if (await fs.lstat(target).then(() => true, () => false)) return;
  const tmp = path.join(s, `.v${version}.${randomBytes(6).toString("hex")}.tmp`);
  const h = await fs.open(tmp, constants.O_WRONLY | constants.O_CREAT | constants.O_EXCL | constants.O_NOFOLLOW, 0o640);
  try {
    await h.writeFile(text, "utf8");
    await h.sync();
  } finally {
    await h.close();
  }
  await fs.rename(tmp, target);
}

async function readSnapshot(dir: string, id: string, version: number): Promise<string | null> {
  const s = await snapDir(dir, id, false);
  if (!s || !Number.isInteger(version) || version <= 0) return null;
  let h: fs.FileHandle;
  try {
    h = await fs.open(path.join(s, snapName(version)), constants.O_RDONLY | constants.O_NOFOLLOW);
  } catch {
    return null;
  }
  try {
    return (await h.stat()).isFile() ? await h.readFile("utf8") : null;
  } finally {
    await h.close();
  }
}

/** Байты номера тура: файл версии, а если его уже убрали — снимок. */
export async function readVersionBytes(dir: string, id: string, version: number): Promise<string | null> {
  return (await readBundle(dir, id, version)) ?? (await readSnapshot(dir, id, version));
}
