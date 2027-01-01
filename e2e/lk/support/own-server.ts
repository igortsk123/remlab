import { spawn, type ChildProcess } from "node:child_process";
import { randomBytes } from "node:crypto";
import fs from "node:fs/promises";
import { createRequire } from "node:module";
import net from "node:net";
import path from "node:path";
import { test } from "@playwright/test";
import postgres from "postgres";
import { ADMIN_COOKIE } from "../../../lib/admin/session";

// Z4330: общий помощник для e2e-спек кабинета, которым нужен СВОЙ сервер со входом Админа и СВОЕЙ пустой базой.
// Зачем: новые спеки (Z3298, Z3320, Z4216, Z4223, Z3308, Z3151…) возвращали из-за одного и того же — без тестового сервера они падали в CI, а не пропускались,
// каждая заново писала запуск сервера, вход и уборку. Образец — e2e/lk/vhod/postoyannyj.spec.ts (Z3159).
//
// Что делает `startOwnServer()`:
//   1. в сервере Postgres из `TEST_DATABASE_URL` создаёт НОВУЮ пустую базу со случайным именем `own_<метка>_<hex>` и накатывает в неё `db/init` (рабочая база не трогается);
//   2. поднимает свой сервер Next на свободном порту: `next start`, если есть готовая сборка (`.next/BUILD_ID`, как в CI и на боевой сборке), иначе `next dev`;
//      в env сервера — только ВЫДУМАННЫЕ значения: TRIAL_OWN_KEY, пара Админа ADMIN_PHONES / ADMIN_CODES, DATABASE_URL своей базы;
//   3. входит в Админ этой парой настоящей ручкой `/admin/enter` и отдаёт baseURL и куку (`cookie`, готовую для заголовка: кука входа помечена Secure и по http сама не уходит);
//   4. `stop()` гасит свой сервер и удаляет свою базу (со всеми строками), закрывает соединения.
// Вызывать: `skipWithoutDb()` в начале файла (без `TEST_DATABASE_URL` весь файл пропускается), `startOwnServer()` — в beforeAll, `stop()` — в afterAll.

export const ADMIN_PHONE_DIGITS = "79005550199";   // выдуманные, только для своего сервера спеки
export const ADMIN_CODE = "482916";
const OWN_KEY = "own-server-test-only-owner-key-0123456789abcdef";   // ≥ 32 знаков

/** Пропустить весь файл, если нет тестовой базы. Вызывать на верхнем уровне файла (или в describe). */
export function skipWithoutDb(): void {
  test.skip(!process.env.TEST_DATABASE_URL, "нужна пустая тестовая база со схемой db/init в TEST_DATABASE_URL");
}

const freePort = (): Promise<number> => new Promise((res, rej) => {
  const s = net.createServer();
  s.once("error", rej);
  s.listen(0, "127.0.0.1", () => { const p = (s.address() as net.AddressInfo).port; s.close(() => res(p)); });
});

/** Адрес сервера Postgres из TEST_DATABASE_URL, но с другим именем базы. */
export function urlOfDb(baseUrl: string, dbName: string): string {
  const u = new URL(baseUrl);
  u.pathname = `/${dbName}`;
  return u.toString();
}

/** Есть ли в сервере Postgres (из TEST_DATABASE_URL) база с таким именем — для проверки уборки. */
export async function dbExists(name: string): Promise<boolean> {
  const adminUrl = process.env.TEST_DATABASE_URL;
  if (!adminUrl) throw new Error("own-server: нет TEST_DATABASE_URL — вызовите skipWithoutDb() в начале файла");
  const a = postgres(adminUrl, { max: 1, onnotice: () => undefined });
  try { return (await a`select 1 from pg_database where datname = ${name}`).length === 1; } finally { await a.end(); }
}

export type OwnDb = { name: string; url: string; sql: ReturnType<typeof postgres>; drop: () => Promise<void> };

/** Создаёт свою пустую базу со схемой `db/init`. `drop()` — удаляет её (со всеми строками) и закрывает соединения. */
export async function createOwnDb(tag = "e2e"): Promise<OwnDb> {
  const adminUrl = process.env.TEST_DATABASE_URL;
  if (!adminUrl) throw new Error("own-server: нет TEST_DATABASE_URL — вызовите skipWithoutDb() в начале файла");
  const name = `own_${tag.toLowerCase().replace(/[^a-z0-9]/g, "").slice(0, 16) || "e2e"}_${randomBytes(4).toString("hex")}`;   // только строчные буквы, цифры и «_»: имя идёт в SQL как идентификатор
  const admin = postgres(adminUrl, { max: 1, onnotice: () => undefined });
  await admin.unsafe(`create database "${name}"`);
  await admin.end();
  const url = urlOfDb(adminUrl, name);
  const sql = postgres(url, { max: 4, onnotice: () => undefined });
  const dir = path.join(process.cwd(), "db/init");
  await sql.begin(async (tx) => {
    for (const f of (await fs.readdir(dir)).filter((n) => /^\d{3}-.*\.sql$/.test(n)).sort()) await tx.unsafe(await fs.readFile(path.join(dir, f), "utf8"));
  });
  return {
    name, url, sql,
    drop: async () => {
      await sql.end({ timeout: 5 });
      const a = postgres(adminUrl, { max: 1, onnotice: () => undefined });
      try { await a.unsafe(`drop database if exists "${name}" with (force)`); } finally { await a.end(); }
    },
  };
}

export type OwnServer = {
  baseURL: string;
  /** Заголовок `cookie` со входом Админа — для `request.get(url, { headers: server.cookieHeader })`. */
  cookieHeader: Record<string, string>;
  /** Кука входа целиком, как в заголовке: `lk_admin=<значение>`. */
  cookieValue: string;
  phone: string;
  code: string;
  db: OwnDb;
  /** Как сервер запущен: `start` (готовая сборка) или `dev`. */
  mode: "start" | "dev";
  /** Последние строки вывода сервера — для сообщений об ошибках. */
  log: () => string;
  /** Погасить сервер и удалить свою базу. */
  stop: () => Promise<void>;
};

export async function startOwnServer(o: { tag?: string; env?: Record<string, string> } = {}): Promise<OwnServer> {
  test.setTimeout(300_000);
  const db = await createOwnDb(o.tag ?? "srv");
  let child: ChildProcess | null = null;
  let vyvod = "";
  const stop = async (): Promise<void> => {
    if (child && child.exitCode === null) {
      const done = new Promise<void>((r) => child!.once("exit", () => r()));
      child.kill();
      await Promise.race([done, new Promise<void>((r) => setTimeout(r, 10_000))]);
    }
    await db.drop();
  };
  try {
    const port = await freePort();
    const baseURL = `http://127.0.0.1:${port}`;
    const next = createRequire(path.join(process.cwd(), "package.json")).resolve("next/dist/bin/next");
    const built = await fs.access(path.join(process.cwd(), ".next/BUILD_ID")).then(() => true, () => false);
    const mode = built ? "start" : "dev";
    child = spawn(process.execPath, [next, mode, "-p", String(port), "-H", "127.0.0.1"], {
      cwd: process.cwd(),
      env: {
        ...process.env,
        DATABASE_URL: db.url,
        TRIAL_OWN_KEY: OWN_KEY,
        ADMIN_PHONES: ADMIN_PHONE_DIGITS,
        ADMIN_CODES: `${ADMIN_PHONE_DIGITS}:${ADMIN_CODE}`,
        NEXT_TELEMETRY_DISABLED: "1",
        ...o.env,
      },
      stdio: ["ignore", "pipe", "pipe"],
    });
    const grab = (d: Buffer) => { vyvod = (vyvod + d.toString()).slice(-4000); };
    child.stdout?.on("data", grab);
    child.stderr?.on("data", grab);
    const until = Date.now() + 150_000;
    for (;;) {
      if (child.exitCode !== null) throw new Error(`own-server: сервер остановился (код ${child.exitCode}):\n${vyvod.slice(-1500)}`);
      try { await fetch(`${baseURL}/admin/vhod`, { redirect: "manual" }); break; } catch { /* ещё не слушает */ }
      if (Date.now() > until) throw new Error(`own-server: сервер не ответил за 150 с:\n${vyvod.slice(-1500)}`);
      await new Promise((r) => setTimeout(r, 700));
    }
    if (mode === "dev") for (const u of ["/admin/vhod", "/admin/enter", "/admin/partners"]) await fetch(`${baseURL}${u}`, { redirect: "manual" });   // прогрев: первая сборка страниц в dev — десятки секунд
    const phone = `+${ADMIN_PHONE_DIGITS}`;
    const r = await fetch(`${baseURL}/admin/enter`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: baseURL },
      body: JSON.stringify({ action: "verify", phone, code: ADMIN_CODE, kind: "perm" }),
    });
    if (r.status !== 200) throw new Error(`own-server: вход выдуманной парой дал ${r.status}:\n${vyvod.slice(-800)}`);
    const set = r.headers.getSetCookie().find((c) => c.startsWith(`${ADMIN_COOKIE}=`));
    if (!set) throw new Error("own-server: вход прошёл, но кука входа не выдана");
    const cookieValue = set.split(";")[0]!;
    return { baseURL, cookieHeader: { cookie: cookieValue }, cookieValue, phone, code: ADMIN_CODE, db, mode, log: () => vyvod, stop };
  } catch (e) {
    await stop().catch(() => undefined);
    throw e;
  }
}
