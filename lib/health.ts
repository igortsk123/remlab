// Health-ответ (regression-net §12.1; план b2b-09, ADR-0266): кроме версии — живые проверки. База
// недоступна → `ok:false` и 503 (сайт без базы не работает: деплой-смоук откатит такой выпуск, сторож
// на сервере пришлёт тревогу). Витрина демо — состояние «degraded», не провал: страница живёт со старыми данными.
// Витрина — две строки: `showcase` — данные витрины, как их берёт сайт (файл `/srv/demo`, нет файла — запрос);
// `showcasePublic` — тот же файл запросом через Caddy по публичному адресу (APP_URL), как его видит браузер. Адрес сайта
// в локальной сети (тестовый стенд, закрытый контур без выхода наружу) — `showcasePublic` «skipped»: идти некуда.

import { sql } from "drizzle-orm";
import { db } from "@/lib/db";
import { absoluteUrl, fetchDemoRaw, loadDemoRaw } from "@/lib/partners/demo-data";
import { traceWriteFailures } from "@/lib/trace/failures";

export type Check = "ok" | "fail" | "skipped";
export type Health = {
  ok: boolean;
  service: "remlab";
  version: string;
  ts: string;
  traceWriteFailures: number;
  checks: { db: Check; showcase: Check; showcasePublic: Check };
};

export function buildHealth(now: Date = new Date(), checks: Health["checks"] = { db: "skipped", showcase: "skipped", showcasePublic: "skipped" }): Health {
  return {
    ok: checks.db !== "fail",
    service: "remlab",
    version: process.env.APP_VERSION ?? "dev",
    ts: now.toISOString(),
    traceWriteFailures: traceWriteFailures(),
    checks,
  };
}

const withTimeout = <T,>(p: Promise<T>, ms: number) =>
  Promise.race([p, new Promise<never>((_, rej) => setTimeout(() => rej(new Error("timeout")), ms))]);

export async function dbCheck(): Promise<Check> {
  if (!process.env.DATABASE_URL) return "skipped";
  try {
    await withTimeout(db().execute(sql`select 1`), 2_000);
    return "ok";
  } catch {
    return "fail";
  }
}

const isShowcase = (raw: unknown) => !!raw && Array.isArray((raw as { variants?: unknown }).variants);

export async function showcaseCheck(src = "/demo/demo-data.json"): Promise<Check> {
  if (!process.env.DATABASE_URL) return "skipped"; // локально и в тестах витрины нет
  return isShowcase(await loadDemoRaw(src).catch(() => null)) ? "ok" : "fail";
}

/** Z177-q25: «стенд пустой» — сторож без ключа видит не только коды, но и числа. Включает только тест-сайт (`STEND_SOSTOYANIE=1`); на проде выкл — поля нет. Числа без имён и ключей. */
/** `shopsAgeH` (Z3475) — возраст файла снимка магазинов в часах (с десятыми): сторож отличает «старый, но непустой» от «пусто» и «не читается» (-1). Поля нет — читатель возраста не задан (прежний ответ). */
export type StendSignal = { labItems: number; shops: number; shopsAgeH?: number };
export type StendReaders = { labItems: () => Promise<number>; shops: () => Promise<number>; shopsAgeH?: () => Promise<number> };

/** Возраст в часах с одной цифрой после запятой; время файла в будущем (часы разошлись) — 0. */
export const ageHours = (mtimeMs: number, nowMs: number): number => Math.max(0, Math.round((nowMs - mtimeMs) / 360_000) / 10);
const realReaders: StendReaders = {
  labItems: async () => {
    const { count } = await import("drizzle-orm");
    const { meshAuditItems } = await import("@/db/schema");
    return (await db().select({ n: count() }).from(meshAuditItems))[0]?.n ?? 0;
  },
  shops: async () => {
    const { readMagaziny } = await import("@/lib/admin/magaziny/snimok");
    return (await readMagaziny())?.magaziny.length ?? 0;
  },
  shopsAgeH: async () => {
    const { promises: fs } = await import("node:fs");
    const path = await import("node:path");
    const { MAGAZINY_FILE, snapshotDir } = await import("@/lib/admin/magaziny/snimok");
    return ageHours((await fs.stat(path.join(snapshotDir(), MAGAZINY_FILE))).mtimeMs, Date.now());
  },
};
/** `undefined` — сигнал выключен. Не прочиталось — `-1` (сторож скажет «не читается», а не «пусто»). */
export async function stendSignal(env: Record<string, string | undefined> = process.env, r: StendReaders = realReaders): Promise<StendSignal | undefined> {
  if (env.STEND_SOSTOYANIE !== "1") return undefined;
  const one = (f: () => Promise<number>) => withTimeout(f(), 2_000).catch(() => -1);
  const [labItems, shops, shopsAgeH] = await Promise.all([one(r.labItems), one(r.shops), r.shopsAgeH ? one(r.shopsAgeH) : Promise.resolve(undefined)]);
  return shopsAgeH === undefined ? { labItems, shops } : { labItems, shops, shopsAgeH };
}

/** Адрес в локальной сети или на этой машине (127/8, 10/8, 172.16/12, 192.168/16, 169.254/16, localhost, ::1, fc00::/7): наружу не публичный. */
export function isLocalAddress(url: string): boolean {
  let h: string;
  try {
    h = new URL(url).hostname.replace(/^\[|\]$/g, "").toLowerCase();
  } catch {
    return false;
  }
  if (h === "localhost" || h.endsWith(".localhost") || h === "::1" || /^f[cd][0-9a-f]{2}:/.test(h)) return true;
  const m = h.match(/^(\d+)\.(\d+)\.\d+\.\d+$/);
  if (!m) return false;
  const [a, b] = [Number(m[1]), Number(m[2])];
  return a === 127 || a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168) || (a === 169 && b === 254);
}

/** Путь через Caddy: витрина запросом по публичному адресу. На проде падает при сбое Caddy/сети, как прежняя проверка. */
export async function showcasePublicCheck(src = "/demo/demo-data.json"): Promise<Check> {
  if (!process.env.DATABASE_URL) return "skipped";
  if (isLocalAddress(absoluteUrl(src))) return "skipped"; // стенд: адрес в локальной сети, внешнего адреса нет
  return isShowcase(await fetchDemoRaw(src).catch(() => null)) ? "ok" : "fail";
}
