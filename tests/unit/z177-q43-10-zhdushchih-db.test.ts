import { execFileSync } from "node:child_process";
import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { validPng as png } from "./_trial-helpers";

// Z177-q43 · Z152 шаг 4 — сценарий «10 ждущих заданий» на НАСТОЯЩЕЙ Postgres и настоящем коде приёма/расчёта (ручка POST /api/partner/v1/plans,
// claim/acceptResult/failJob воркера, «История» /lk/istoriya — ledgerOf, «Лимит» — lkLimit). Данные — только тест-набор q31
// (`tools/ops/stend_testovyj_nabor.py`: компании test-nabor-1230 и -b), ничего выдуманного сверх ключа API (ключи набор не кладёт — «кнопками»).
//   А: 10 заданий ждут разом — резерв по каждому, 11-е → 429 queue_full, без резерва.
//   Б: остаток 8 — 8 приняты, 9-е и 10-е → 402 limit_exhausted, без резерва; отказ одного (не план) → возврат → 9-е со второй попытки принято.
//   Итог: остаток «Лимита» = остаток «Истории» = сумма журнала; у каждого задания сценария строки резерв → итог; откат набора снимает всё, чужое цело.
// Гоняется только при TEST_DATABASE_URL (пустая база; CI — job с postgres), иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `z177-q43-${process.pid}`);
const PA = "test-nabor-1230";
const PB = "test-nabor-1230-b";
const CHUZHOJ = "q43-chuzhoj";

/** SQL набора q31 — из того же скрипта, что кладёт его на стенд (один источник). */
function naborSql(fn: "sql_vstavit" | "sql_otkat"): string {
  const code = `import sys; sys.path.insert(0, 'tools/ops'); import stend_testovyj_nabor as t; sys.stdout.write(t.${fn}())`;
  return execFileSync("python3", ["-I", "-c", code], { cwd: process.cwd(), encoding: "utf8" });
}

type Lib = {
  keys: typeof import("@/lib/partner-api/keys");
  repo: typeof import("@/lib/trial/repo-worker");
  plans: typeof import("@/app/api/partner/v1/plans/route");
  lim: typeof import("@/app/api/partner/v1/limit/route");
  ledger: typeof import("@/lib/lk/ledger");
  lk: typeof import("@/lib/lk/limit");
  view: typeof import("@/lib/lk/ledger-view");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let ip = 0;

type Shag = { co: string; ref: string; http: number; error?: string; id?: string };
const zhurnal: Shag[] = [];
const tablica: string[] = [];

async function klyuch(pid: string): Promise<string> {
  const k = L.keys.newApiKey("test");
  await pg`insert into partner_keys (key_hash, partner_id, scopes) values (${k.hash}, ${pid}, ${["api"]})`;
  return k.key;
}

async function post(co: string, key: string, ref: string, n: number): Promise<Shag> {
  const fd = new FormData();
  fd.append("externalRef", ref);
  fd.append("file", new Blob([new Uint8Array(png(2048 + n))]), "plan.png");
  const headers = { "x-forwarded-for": `10.43.${Math.floor(++ip / 200)}.${ip % 200}`, authorization: `Bearer ${key}` };
  const r = await L.plans.POST(new Request("http://app/api/partner/v1/plans", { method: "POST", body: fd, headers }));
  const b = (await r.json().catch(() => ({}))) as { id?: string; error?: string };
  const s: Shag = { co, ref, http: r.status, error: b.error, id: b.id };
  zhurnal.push(s);
  return s;
}

const ostatokApi = async (key: string) =>
  ((await (await L.lim.GET(new Request("http://app/x", { headers: { authorization: `Bearer ${key}` } }))).json()) as { remaining: number }).remaining;
const summa = async (pid: string) => (await pg<{ s: number }[]>`select coalesce(sum(qty), 0)::int as s from partner_limit_ledger where partner_id = ${pid}`)[0]?.s ?? NaN;
const zhdut = async (pid: string) => (await pg<{ n: number }[]>`select count(*)::int as n from trial_jobs where partner_id = ${pid} and status = 'queued'`)[0]?.n ?? NaN;
const stroki = (jobId: string) => pg<{ id: number; kind: string; qty: number }[]>`select id::int, kind, qty from partner_limit_ledger where job_id = ${jobId} order by id`;

/** Воркер берёт ИМЕННО это задание (чужие откладывает, как в partner-api-db.test.ts). */
async function vzyat(id: string) {
  await pg`update trial_jobs set next_run_at = now() where id = ${id}`;
  for (;;) {
    const c = await L.repo.claim("q43-w", "partner");
    if (!c) throw new Error(`нет задания ${id}`);
    if (c.id === id) return { id: c.id, attempt: c.attempt, leaseToken: c.leaseToken };
    await L.repo.failJob({ id: c.id, attempt: c.attempt, leaseToken: c.leaseToken, code: "waiting_capacity", retryable: true, retryAfterSec: 600 });
  }
}
const gotovo = async (id: string) => expect(await L.repo.acceptResult({ ...(await vzyat(id)), furniture: true }, JSON.stringify({ version: 1 }), "c".repeat(64))).toBe("ok");
const neplan = async (id: string) =>
  expect(await L.repo.failJob({ ...(await vzyat(id)), code: "not_plan", retryable: false, detail: "q43: не план" })).toBe("failed");

describe.skipIf(!URL)("Z177-q43 · 10 ждущих заданий партнёра на наборе q31 (real postgres)", () => {
  let kA = "";
  let kB = "";
  let doA = 0;
  let doB = 0;

  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.PARTNER_API = "1";
    delete process.env.PARTNER_QUEUE_MAX;
    delete process.env.PARTNER_QUEUE_PER_PARTNER;                                           // предел — как в проде (10 своих, 50 общих)
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) {
        await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
      }
    });
    await fs.mkdir(DIR, { recursive: true });
    L = {
      keys: await import("@/lib/partner-api/keys"),
      repo: await import("@/lib/trial/repo-worker"),
      plans: await import("@/app/api/partner/v1/plans/route"),
      lim: await import("@/app/api/partner/v1/limit/route"),
      ledger: await import("@/lib/lk/ledger"),
      lk: await import("@/lib/lk/limit"),
      view: await import("@/lib/lk/ledger-view"),
    };
    await pg.unsafe(naborSql("sql_otkat"));                                                // база пустая; на всякий случай — как --vypolnit: снять и положить
    await pg.unsafe(naborSql("sql_vstavit"));
    await pg`insert into partners (id, name) values (${CHUZHOJ}, ${CHUZHOJ})`;              // (±) контроль отката: чужая компания
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, note) values (${CHUZHOJ}, 'test', 3, 'q43 контроль')`;
    kA = await klyuch(PA);
    kB = await klyuch(PB);
    doA = await ostatokApi(kA);
    doB = await ostatokApi(kB);
  }, TRIAL_DB_LOCK_WAIT_MS);

  afterAll(async () => {
    if (zhurnal.length) console.log(`Z177-q43 сценарий:\n${zhurnal.map((s) => `${s.co} ${s.ref} → ${s.http}${s.error ? ` ${s.error}` : ""}`).join("\n")}`);
    if (tablica.length) console.log(`Z177-q43 таблица:\n${tablica.join("\n")}`);
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true });
    delete process.env.DATABASE_URL;
    delete process.env.PARTNER_API;
  });

  it("набор q31 на месте: остаток API = сумма журнала, у А в очереди нет ждущих", async () => {
    expect(doA).toBe(await summa(PA));
    expect(doB).toBe(await summa(PB));
    expect(await zhdut(PA)).toBe(0);
    expect(doA).toBeGreaterThanOrEqual(11);                                                // хватает на 10 — значит 11-е упрётся в очередь, а не в остаток
    expect(doB).toBeLessThan(10);                                                          // у Б остатка меньше 10 — нехватка на последних
  });

  it("А: 10 заданий ждут разом — резерв по каждому; 11-е → 429 queue_full без резерва", async () => {
    const sh: Shag[] = [];
    for (let i = 1; i <= 11; i++) sh.push(await post("А", kA, `q43-a-${String(i).padStart(2, "0")}`, i));
    expect(sh.slice(0, 10).map((s) => s.http)).toEqual(Array(10).fill(201));
    expect(sh[10]).toMatchObject({ http: 429, error: "queue_full" });
    expect(await zhdut(PA)).toBe(10);
    for (const s of sh.slice(0, 10)) expect(await stroki(s.id!)).toEqual([expect.objectContaining({ kind: "reserve", qty: -1 })]);
    expect(await pg`select 1 from trial_jobs where partner_id = ${PA} and partner_ref = 'q43-a-11'`).toHaveLength(0);
    expect(await ostatokApi(kA)).toBe(doA - 10);
  });

  it("Б: остаток кончается — последние → 402 limit_exhausted без резерва; отказ (не план) возвращает, 9-е со второй попытки принято", async () => {
    const sh: Shag[] = [];
    for (let i = 1; i <= 10; i++) sh.push(await post("Б", kB, `q43-b-${String(i).padStart(2, "0")}`, 100 + i));
    const prinyato = sh.filter((s) => s.http === 201);
    expect(prinyato).toHaveLength(doB);
    for (const s of sh.slice(doB)) expect(s).toMatchObject({ http: 402, error: "limit_exhausted" });
    expect(await ostatokApi(kB)).toBe(0);
    await neplan(prinyato[0]!.id!);                                                          // отказ → возврат
    expect(await stroki(prinyato[0]!.id!)).toEqual([expect.objectContaining({ kind: "reserve", qty: -1 }), expect.objectContaining({ kind: "refund", qty: 1 })]);
    expect(await ostatokApi(kB)).toBe(1);
    const povtor = await post("Б", kB, `q43-b-${String(doB + 1).padStart(2, "0")}`, 100 + doB + 1);
    expect(povtor.http).toBe(201);
    expect(await ostatokApi(kB)).toBe(0);
  });

  it("А: итоги — 4 готово с мебелью (списано), 3 «не план» (возврат), 3 ждут (резерв); повтор расчёта баланс не меняет", async () => {
    const ids = zhurnal.filter((s) => s.co === "А" && s.http === 201).map((s) => s.id!);
    for (const id of ids.slice(0, 4)) await gotovo(id);
    for (const id of ids.slice(4, 7)) await neplan(id);
    const pered = await summa(PA);
    const { settleAll } = await import("@/lib/partner-api/limit");
    expect(await settleAll()).toBe(0);                                                     // всё уже рассчитано — второй раз ничего
    expect(await summa(PA)).toBe(pered);
    expect(pered).toBe(doA - 10 + 3);                                                       // 10 резервов, 3 возврата; списание (charge) — ноль, резерв уже снят
    for (const id of ids.slice(0, 4)) expect((await stroki(id)).map((r) => r.kind)).toEqual(["reserve", "charge"]);
    for (const id of ids.slice(4, 7)) expect((await stroki(id)).map((r) => r.kind)).toEqual(["reserve", "refund"]);
    for (const id of ids.slice(7)) expect((await stroki(id)).map((r) => r.kind)).toEqual(["reserve"]);
    expect(await zhdut(PA)).toBe(3);
  });

  it("сходится: «Лимит» = «История» = сумма журнала = API; каждая строка задания сценария есть в «Истории» с тем же ±", async () => {
    for (const [pid, key] of [[PA, kA], [PB, kB]] as const) {
      const h = await L.ledger.ledgerOf(pid, { ...L.view.DEFAULT_LEDGER_QUERY, limit: L.view.PAGE_MAX });
      const lim = await L.lk.lkLimit(pid);
      const s = await summa(pid);
      expect({ istoriya: h.balance, limit: lim?.remaining, api: await ostatokApi(key) }).toEqual({ istoriya: s, limit: s, api: s });
      const byId = new Map(h.rows.map((r) => [r.id, r]));
      const prinyatye = zhurnal.filter((x) => x.co === (pid === PA ? "А" : "Б") && x.http === 201);
      let vidno = 0;
      for (const x of prinyatye) {
        const rs = await stroki(x.id!);
        const itog = rs.find((r) => r.kind !== "reserve")?.kind ?? "ждёт";
        const ist: string[] = [];
        for (const r of rs) {
          if (r.kind === "charge") { expect(byId.has(r.id)).toBe(false); continue; }        // charge (ноль) «История» не показывает — так и задумано
          const h1 = byId.get(r.id);
          expect(h1).toMatchObject({ kind: r.kind, qty: r.qty });
          ist.push(`«${h1!.title}» ${L.view.signed(h1!.qty)} → ${h1!.balance}`);
          vidno++;
        }
        tablica.push(`${x.co} ${x.ref} | резерв ${rs[0]?.qty} | итог ${itog} | история: ${ist.join("; ")}`);
      }
      tablica.push(`${pid === PA ? "А" : "Б"} итого: Лимит ${lim?.remaining} = История ${h.balance} = журнал ${s}`);
      expect(vidno).toBeGreaterThan(0);
      const top = h.rows[0];                                                                 // новые первыми: остаток последней строки = остаток сейчас
      expect(top?.balance).toBe(s);
    }
  });

  it("откат набора (--otkat того же скрипта) снимает обе компании вместе с заданиями сценария; чужая компания цела", async () => {
    await pg.unsafe(naborSql("sql_otkat"));
    for (const t of ["partners", "partner_keys", "partner_limit_ledger", "trial_jobs"]) {
      const col = t === "partners" ? "id" : "partner_id";
      const n = (await pg.unsafe<{ n: number }[]>(`select count(*)::int as n from ${t} where ${col} in ('${PA}', '${PB}')`))[0]?.n;
      expect({ t, n }).toEqual({ t, n: 0 });
    }
    expect(await summa(CHUZHOJ)).toBe(3);
    expect(await pg`select 1 from partners where id = ${CHUZHOJ}`).toHaveLength(1);
  });
});
