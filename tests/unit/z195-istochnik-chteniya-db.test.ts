import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { validPng as png } from "./_trial-helpers";

// Z195-Э2, допол. по слову владельца (TG 611): «если настоящего чтения нет — это не считается и не должно списываться; списываться только если было
// настоящее чтение, прошло распознавание планировки». Источник ответа — у каждого задания: `subscription` | `api` | `api_home_down` («дом не отвечает → API»)
// — настоящее чтение; `record` (повтор записи стенда) | `cache` (тот же лист из кэша) — НЕ чтение: резерв возвращается тем же refund, в журнале причина,
// задание «Готово (из записи)». Замер a6 на стенде: 10 → 5 после 5 «готовых» из записи — этого быть не должно.
// Воркер кладёт `readSource` рядом с `spentUsd` в тело `POST /api/trial/worker/result`; сервер пишет в `trial_jobs.read_source` (миграция 101) и считает по ней.
// Нет поля (старый воркер, воркер /try) — чтение настоящее; списание решает отметка мебели (Z152-n1: тут воркер сдаёт furniture:true). Деньги: журнал не терять и не удваивать.
// Гоняется только при TEST_DATABASE_URL.

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `z195-istochnik-${process.pid}`);

type Lib = {
  keys: typeof import("@/lib/partner-api/keys");
  limit: typeof import("@/lib/partner-api/limit");
  repo: typeof import("@/lib/trial/repo-worker");
  plans: typeof import("@/app/api/partner/v1/plans/route");
  plan: typeof import("@/app/api/partner/v1/plans/[id]/route");
  lim: typeof import("@/app/api/partner/v1/limit/route");
  uploads: typeof import("@/lib/admin/uploads");
  view: typeof import("@/lib/admin/uploads-view");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let ip = 0;

async function partner(id: string, test = 10): Promise<string> {
  await pg`insert into partners (id, name, speed) values (${id}, ${id}, 'online')`;
  const k = L.keys.newApiKey("test");
  await pg`insert into partner_keys (key_hash, partner_id, scopes) values (${k.hash}, ${id}, ${["api"]})`;
  if (test > 0) await L.limit.topup(id, "test", test);
  return k.key;
}
function post(key: string, ref: string): Promise<Response> {
  const fd = new FormData();
  fd.append("externalRef", ref);
  fd.append("file", new Blob([new Uint8Array(png(2048))]), "plan.png");
  return L.plans.POST(new Request("http://app/api/partner/v1/plans", {
    method: "POST", body: fd, headers: { authorization: `Bearer ${key}`, "x-forwarded-for": `10.2.${Math.floor(++ip / 200)}.${ip % 200}` },
  }));
}
const limit = async (key: string) => (await (await L.lim.GET(new Request("http://app/x", { headers: { authorization: `Bearer ${key}` } }))).json()) as { remaining: number; reserved: number };
const ledger = (jobId: string) => pg`select kind, qty, note from partner_limit_ledger where job_id = ${jobId} order by id`;
const kinds = async (jobId: string) => (await ledger(jobId)).map((r) => `${r.kind}:${r.qty}`);

async function take(ref: string, key: string) {
  const { id } = (await (await post(key, ref)).json()) as { id: string };
  for (;;) {
    const c = await L.repo.claim("papi-w", "partner");
    if (!c) throw new Error("нет задания");
    if (c.id === id) return { id: c.id, attempt: c.attempt, leaseToken: c.leaseToken };
    await L.repo.failJob({ id: c.id, attempt: c.attempt, leaseToken: c.leaseToken, code: "waiting_capacity", retryable: true, retryAfterSec: 600 });
  }
}
const R = JSON.stringify({ version: 1 });
type Lease = { id: string; attempt: number; leaseToken: string };
const accept = (l: Lease, readSource?: string, hash = "a".repeat(64)) =>
  L.repo.acceptResult({ ...l, furniture: true, ...(readSource ? { readSource } : {}) } as Parameters<typeof L.repo.acceptResult>[0], R, hash);

describe.skipIf(!URL)("Z195-Э2 · пакет партнёра списывается только за настоящее чтение (TG 611)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      keys: await import("@/lib/partner-api/keys"), limit: await import("@/lib/partner-api/limit"), repo: await import("@/lib/trial/repo-worker"),
      plans: await import("@/app/api/partner/v1/plans/route"), plan: await import("@/app/api/partner/v1/plans/[id]/route"),
      lim: await import("@/app/api/partner/v1/limit/route"), uploads: await import("@/lib/admin/uploads"), view: await import("@/lib/admin/uploads-view"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  beforeEach(async () => {
    await pg`delete from partner_webhook_outbox`;
    await pg`delete from partner_limit_ledger`;
    await pg`delete from trial_jobs`;
    await pg`delete from partner_keys where 'api' = any(scopes)`;
    await pg`delete from partners`;
    await pg`delete from rate_limits where key like 'partner-api%'`;
    await fs.rm(DIR, { recursive: true, force: true });
    await fs.mkdir(DIR, { recursive: true });
  });

  afterAll(async () => {
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true });
    delete process.env.DATABASE_URL;
    delete process.env.PARTNER_API;
  });

  it("источник «запись»: задание готово, а пакет НЕ списан — резерв возвращён refund, в журнале причина «запись»; замер a6 (10 → 5) невозможен", async () => {
    const key = await partner("p-rec", 10);
    const jobs = [];
    for (let i = 0; i < 5; i++) jobs.push(await take(`rec-${i}`, key));
    expect((await limit(key)).remaining).toBe(5);                                       // пять резервов под пять заданий
    for (const [i, j] of jobs.entries()) expect(await accept(j, "record", String(i).repeat(64).slice(0, 64))).toBe("ok");
    expect((await limit(key)).remaining).toBe(10);                                      // ВСЕ вернулись: настоящего чтения не было
    expect((await limit(key)).reserved).toBe(0);
    for (const j of jobs) {
      expect(await kinds(j.id)).toEqual(["reserve:-1", "refund:1"]);
      expect((await ledger(j.id))[1]!.note).toBe("record");                              // причина — в журнале (канон: слово источника)
    }
    expect((await pg`select status, read_source from trial_jobs where id = ${jobs[0]!.id}`)[0]).toEqual({ status: "done", read_source: "record" });
  });

  it("источник «кэш» (тот же лист читали раньше) — как запись: не списано, причина «cache»", async () => {
    const key = await partner("p-cache", 3);
    const j = await take("c1", key);
    expect(await accept(j, "cache")).toBe("ok");
    expect(await kinds(j.id)).toEqual(["reserve:-1", "refund:1"]);
    expect((await ledger(j.id))[1]!.note).toBe("cache");
    expect((await limit(key)).remaining).toBe(3);
  });

  it("настоящее чтение — подписка, API, «дом не отвечает → API»: списано РОВНО один раз (charge), остаток −1; источник виден в задании", async () => {
    const key = await partner("p-real", 10);
    for (const [i, src] of (["subscription", "api", "api_home_down"] as const).entries()) {
      const j = await take(`real-${i}`, key);
      expect(await accept(j, src, String(i + 1).repeat(64).slice(0, 64))).toBe("ok");
      expect(await kinds(j.id)).toEqual(["reserve:-1", "charge:0"]);
      expect((await pg`select read_source from trial_jobs where id = ${j.id}`)[0]!.read_source).toBe(src);
    }
    expect((await limit(key)).remaining).toBe(7);                                       // 3 настоящих чтения — 3 списания
  });

  it("повтор того же результата (потерялся ответ) — как сейчас: «again», журнал не двоится; источник не меняет расчёт задним числом", async () => {
    const key = await partner("p-again", 5);
    const j = await take("again", key);
    expect(await accept(j, "subscription")).toBe("ok");
    expect(await accept(j, "subscription")).toBe("again");
    expect(await kinds(j.id)).toEqual(["reserve:-1", "charge:0"]);
    const r = await take("again-rec", key);
    expect(await accept(r, "record")).toBe("ok");
    expect(await accept(r, "record")).toBe("again");
    expect(await kinds(r.id)).toEqual(["reserve:-1", "refund:1"]);
    expect((await limit(key)).remaining).toBe(4);                                       // 5 − 1 (одно настоящее чтение)
  });

  it("тот же externalRef (повторная загрузка партнёра) — прежний ответ, второго резерва нет: «запись» не открывает лишнюю дыру в журнале", async () => {
    const key = await partner("p-ref", 5);
    const j = await take("same-ref", key);
    const again = await post(key, "same-ref");
    expect(((await again.json()) as { id: string }).id).toBe(j.id);
    expect(await accept(j, "record")).toBe("ok");
    expect((await pg`select count(*)::int as n from partner_limit_ledger where job_id = ${j.id}`)[0]!.n).toBe(2);
    expect((await limit(key)).remaining).toBe(5);
  });

  it("нет поля источника (старый воркер, воркер /try) — чтение считается настоящим: при мебели списание (charge)", async () => {
    const key = await partner("p-old", 5);
    const j = await take("old", key);
    expect(await accept(j)).toBe("ok");
    expect(await kinds(j.id)).toEqual(["reserve:-1", "charge:0"]);
    expect((await pg`select read_source from trial_jobs where id = ${j.id}`)[0]!.read_source).toBeNull();
  });

  it("догоняющий расчёт (первый не дошёл) читает источник из базы: запись — снова refund с причиной, не charge; ledger не теряется и не двоится", async () => {
    const key = await partner("p-catch", 5);
    const rec = await take("catch-rec", key);
    const real = await take("catch-real", key);
    expect(await accept(rec, "record", "1".repeat(64))).toBe("ok");
    expect(await accept(real, "api", "2".repeat(64))).toBe("ok");
    await pg`delete from partner_limit_ledger where kind in ('charge', 'refund')`;
    await pg`delete from partner_webhook_outbox`;
    expect(await L.limit.settleAll()).toBe(2);
    expect(await kinds(rec.id)).toEqual(["reserve:-1", "refund:1"]);
    expect((await ledger(rec.id))[1]!.note).toBe("record");
    expect(await kinds(real.id)).toEqual(["reserve:-1", "charge:0"]);
    expect(await L.limit.settleAll()).toBe(0);                                          // второй раз — ничего
    expect((await limit(key)).remaining).toBe(4);
  });

  it("партнёру «Готово (из записи)» — статус ready и тур, не ошибка; повторная приёмка с другим источником после расчёта ничего не меняет", async () => {
    const key = await partner("p-view", 5);
    const j = await take("view", key);
    expect(await accept(j, "record")).toBe("ok");
    const v = (await (await L.plan.GET(new Request("http://app/x", { headers: { authorization: `Bearer ${key}` } }), { params: Promise.resolve({ id: j.id }) })).json()) as { status: string; error: unknown };
    expect(v.status).toBe("ready");
    expect(v.error).toBeNull();
    expect(await accept(j, "api")).toBe("again");                                       // уже done с тем же хешем — расчёт не пересматривается
    expect(await kinds(j.id)).toEqual(["reserve:-1", "refund:1"]);
  });

  it("«Загрузки» владельца: у задания из записи — «Запись» (readSource), у настоящего чтения — API (тег Э2 слит в «Наш канал»)", async () => {
    const key = await partner("p-adm", 5);
    const a = await take("adm-rec", key);
    const b = await take("adm-api", key);
    await accept(a, "record", "1".repeat(64));
    await accept(b, "api", "2".repeat(64));
    const r = await L.uploads.listUploads({ ...L.view.DEFAULT_QUERY, period: "all" }, { owner: true });
    const by = Object.fromEntries(r.items.map((i) => [i.id, i])) as Record<string, { readSource?: string | null; readLabel?: string }>;
    expect(by[a.id]!.readSource).toBe("record");
    expect(by[a.id]!.readLabel).toBe("Запись");
    expect(by[b.id]!.readSource).toBe("api");
    expect(by[b.id]!.readLabel).toBe("API");
  });

  it("неизвестный источник тело результата не принимает: список закрыт (иначе опечатка воркера молча дала бы бесплатное чтение)", async () => {
    const { trialResultIn } = await import("@/contracts/trial");
    const ok = { id: "j", attempt: 1, leaseToken: "t".repeat(16), result: {} };
    for (const s of ["subscription", "api", "api_home_down", "record", "cache"]) expect(trialResultIn.safeParse({ ...ok, readSource: s }).success).toBe(true);
    expect(trialResultIn.safeParse({ ...ok, readSource: "free" }).success).toBe(false);
    expect(trialResultIn.safeParse(ok).success).toBe(true);
  });
});
