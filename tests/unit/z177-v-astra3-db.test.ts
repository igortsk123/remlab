import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { randomJobId } from "@/lib/token";
import { validPng } from "./_trial-helpers";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z177 · зона В · замечания Astra (ответ 3, § 1) на настоящей Postgres — по одному тесту на каждое:
// (1) API: автор и ключ задания — из `Actor` (личный ключ агента → сотрудник и `api_key_id`; ключ компании → пусто);
// (2) повтор — по (компания, внешний номер, сотрудник): у двух агентов один номер — два задания, у того же — то же задание;
// (3) агенту числовой остаток не показываем (API, кабинет, /try) — только `available`; администратору и ключу компании — число;
// (4) `legacy` отдаётся в списке «Заданий»; старое задание правится из сессии кабинета, ключом API — нет;
// (5) одна функция `tryLoginOn` на весь код (определение одно, `lib/trial/agent-switch.ts` — повторный экспорт);
// (б) отказ приёма пишет событие `intake.rejected` (компания, сотрудник, канал, причина), задание не создаётся.
// Гоняется только при TEST_DATABASE_URL, иначе пропускается (кроме проверки (5) — она по исходникам).

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `z177-v-astra3-${process.pid}`);
const OWN = "o".repeat(40);
const P = "az3";
const SECRET = Buffer.alloc(32, 7).toString("base64");

type Lib = {
  lkPlans: typeof import("@/app/api/lk/plans/route");
  one: typeof import("@/app/api/lk/plans/[id]/route");
  papi: typeof import("@/app/api/partner/v1/plans/route");
  trial: typeof import("@/app/api/trial/route");
  lk: typeof import("@/lib/lk/session");
  keys: typeof import("@/lib/partner-api/keys");
  repo: typeof import("@/lib/partner-api/repo");
  jobs: typeof import("@/lib/access/jobs");
  actor: typeof import("@/lib/access/actor");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;
let ip = 0;
const RUN = 1 + ((Date.now() >> 3) % 200);
let sizeSeq = 7000;
const fresh = (): Buffer => validPng(++sizeSeq);

type Who = { id: string; admin: string; adminId: number; agent1: number; agent2: number; c1: string; c2: string; k1: string; k2: string; kc: string };
async function make(size = 10): Promise<Who> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email) values (${id}, ${id}, 'test', ${`${id}@az3-test.example`})`;
  if (size > 0) await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${id}, 'test', ${size})`;
  const [a] = await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${`${id}@az3-test.example`}, 'admin') returning id`;
  const ag = async (tag: string) => {
    const [s] = await pg`insert into partner_staff (partner_id, email, role, name, can_try, can_api) values (${id}, ${`${id}-${tag}@az3-test.example`}, 'agent', ${tag}, true, true) returning id`;
    return Number(s!.id);
  };
  const [s1, s2] = [await ag("a1"), await ag("a2")];
  const key = async (staff: number | null) => {
    const k = L.keys.newApiKey("test");
    await pg`insert into partner_keys (key_hash, partner_id, scopes, staff_id) values (${k.hash}, ${id}, ${["api"]}, ${staff})`;
    return k.key;
  };
  const ck = (s: unknown) => `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s), Date.now())!}`;
  return { id, admin: ck(a!.id), adminId: Number(a!.id), agent1: s1, agent2: s2, c1: ck(s1), c2: ck(s2), k1: await key(s1), k2: await key(s2), kc: await key(null) };
}

const hdr = (extra: Record<string, string> = {}): Record<string, string> => ({ "x-forwarded-for": `10.${RUN}.${Math.floor(++ip / 200)}.${ip % 200}`, origin: "https://x.test", ...extra });
function form(bytes: Buffer, fields: Record<string, string> = {}): FormData {
  const fd = new FormData();
  for (const [k, v] of Object.entries(fields)) fd.append(k, v);
  fd.append("file", new Blob([new Uint8Array(bytes)]), "plan.png");
  return fd;
}
const apiUp = (key: string, ref: string, bytes = fresh()) =>
  L.papi.POST(new Request("https://x.test/api/partner/v1/plans", { method: "POST", body: form(bytes, { externalRef: ref }), headers: hdr({ authorization: `Bearer ${key}` }) }));
const lkUp = (cookie: string, bytes = fresh()) => L.lkPlans.POST(new Request("https://x.test/api/lk/plans", { method: "POST", body: form(bytes), headers: hdr({ cookie }) }));
const tryUp = (cookie: string, bytes = fresh()) => L.trial.POST(new Request("https://x.test/api/trial", { method: "POST", body: form(bytes), headers: hdr({ cookie }) }));
const jobsOf = async (id: string) => await pg`select * from trial_jobs where partner_id = ${id} order by created_at`;

describe("одна функция tryLoginOn на весь код (Astra, ответ 3 § 1, п. 5)", () => {
  it("определение одно — в lib/partner-api/switch.ts; lib/trial/agent-switch.ts и try-login.ts только повторно экспортируют", async () => {
    const root = process.cwd();
    const defs: string[] = [];
    const walk = async (dir: string): Promise<void> => {
      for (const e of await fs.readdir(path.join(root, dir), { withFileTypes: true })) {
        const rel = path.join(dir, e.name);
        if (e.isDirectory()) { if (!["node_modules", ".next", ".vitest"].includes(e.name)) await walk(rel); continue; }
        if (!/\.(ts|tsx)$/.test(e.name)) continue;
        const src = await fs.readFile(path.join(root, rel), "utf8");
        if (/(function|const|let)\s+tryLoginOn\b/.test(src)) defs.push(rel);
      }
    };
    await walk("lib");
    await walk("app");
    expect(defs).toEqual([path.join("lib", "partner-api", "switch.ts")]);
    const a = await import("@/lib/trial/agent-switch");
    const b = await import("@/lib/partner-api/switch");
    expect(a.tryLoginOn).toBe(b.tryLoginOn);
    expect(a.tryLoginOn({ TRY_LOGIN: "1" })).toBe(true);
    expect(a.tryLoginOn({ PARTNER_API: "1" })).toBe(false);
  });
});

describe.skipIf(!URL)("замечания Astra к приёму заданий (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.TRIAL_OWN_KEY = OWN;
    process.env.PARTNER_API = "1";
    process.env.TRIAL_KEY_SECRET = SECRET;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 8, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      lkPlans: await import("@/app/api/lk/plans/route"),
      one: await import("@/app/api/lk/plans/[id]/route"),
      papi: await import("@/app/api/partner/v1/plans/route"),
      trial: await import("@/app/api/trial/route"),
      lk: await import("@/lib/lk/session"),
      keys: await import("@/lib/partner-api/keys"),
      repo: await import("@/lib/partner-api/repo"),
      jobs: await import("@/lib/access/jobs"),
      actor: await import("@/lib/access/actor"),
    };
    L.repo.resetAuthorColumns();
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from usage_events where partner_id like ${P + "%"}`.catch(() => undefined);
    await pg`delete from partner_webhook_outbox where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from trial_jobs where partner_id like ${P + "%"}`;     // до сотрудников: при их удалении автор становится null и два задания с одним номером столкнулись бы
    await pg`delete from partner_keys where partner_id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(async () => {
    process.env.TRIAL_KEY_SECRET = SECRET;
    process.env.TRY_LOGIN = "1";
    await clean();
  });
  afterAll(async () => {
    delete process.env.TRY_LOGIN;
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true }).catch(() => undefined);
  });

  it("(1) API: личный ключ агента — автор задания = сотрудник, api_key_id = left(key_hash,16); ключ компании — автора нет", async () => {
    const w = await make();
    expect((await apiUp(w.k1, "r-1")).status).toBe(201);
    expect((await apiUp(w.kc, "r-2")).status).toBe(201);
    const js = await jobsOf(w.id);
    const by = (ref: string) => js.find((j) => j.partner_ref === ref)!;
    expect(Number(by("r-1").created_by_staff_id)).toBe(w.agent1);
    expect(by("r-1").source_channel).toBe("api");
    expect(by("r-1").api_key_id).toBe(L.keys.apiKeyHash(w.k1).slice(0, 16));
    expect(by("r-2").created_by_staff_id).toBeNull();
    expect(by("r-2").api_key_id).toBe(L.keys.apiKeyHash(w.kc).slice(0, 16));
    const led = await pg`select kind, staff_id from partner_limit_ledger where partner_id = ${w.id} and kind = 'reserve' order by id`;
    expect(led.map((x) => (x.staff_id === null ? null : Number(x.staff_id)))).toEqual([w.agent1, null]);
  });

  it("(2) повтор — по (компания, номер, сотрудник): два агента с одним номером — два задания; тот же агент — то же задание, один резерв; ключ компании отдельно", async () => {
    const w = await make();
    const a = await apiUp(w.k1, "same-ref", fresh());
    const bytes = fresh();
    const b = await apiUp(w.k2, "same-ref", bytes);
    expect([a.status, b.status]).toEqual([201, 201]);
    const idA = ((await a.json()) as { id: string }).id;
    const idB = ((await b.json()) as { id: string }).id;
    expect(idA).not.toBe(idB);
    const again = await apiUp(w.k2, "same-ref", bytes);                       // тот же агент, тот же файл — повтор
    expect(again.status).toBe(200);
    expect(((await again.json()) as { id: string }).id).toBe(idB);
    const comp = await apiUp(w.kc, "same-ref");                               // ключ компании — свой «сотрудник» (пусто)
    expect(comp.status).toBe(201);
    expect(await jobsOf(w.id)).toHaveLength(3);
    const diff = await apiUp(w.k1, "same-ref", fresh());                      // тот же агент и номер, другой файл — конфликт, а не новое задание
    expect(diff.status).toBe(422);
    expect(Number((await pg`select coalesce(sum(qty),0)::int as b from partner_limit_ledger where partner_id = ${w.id}`)[0]!.b)).toBe(7);
  });

  it("(3) агенту числовой остаток не показываем — только available; администратору и ключу компании — число (API, кабинет, /try)", async () => {
    const w = await make(5);
    const ra = (await (await apiUp(w.k1, "x-1")).json()) as Record<string, unknown>;
    expect(ra.remaining).toBeNull();
    expect(ra.available).toBe(true);
    const rc = (await (await apiUp(w.kc, "x-2")).json()) as Record<string, unknown>;
    expect(rc.remaining).toBe(3);
    expect("available" in rc).toBe(false);
    const la = (await (await lkUp(w.c1)).json()) as Record<string, unknown>;
    expect(la.remaining).toBeNull();
    expect(la.available).toBe(true);
    const lo = (await (await lkUp(w.admin)).json()) as Record<string, unknown>;
    expect(lo.remaining).toBe(1);
    const ta = (await (await tryUp(w.c2)).json()) as Record<string, unknown>;
    expect("remaining" in ta).toBe(false);
    expect(ta.available).toBe(false);                                         // последняя единица ушла — «пакет кончился», без числа
  });

  it("(4) legacy отдаётся в списке «Заданий»; старое задание правится из сессии кабинета, ключом API — нет", async () => {
    const w = await make();
    const mk = async (id: string, legacy: boolean) => {
      await pg`insert into trial_jobs (id, status, partner_id, edit_key_hash, input_mime, input_bytes, partner_ref, source_channel, legacy)
        values (${id}, 'done', ${w.id}, ${"h".repeat(64)}, 'image/png', 10, ${legacy ? "lk-old" : "api-new"}, ${legacy ? "lk" : "api"}, ${legacy})`;
    };
    const oldId = randomJobId();
    const newId = randomJobId();
    await mk(oldId, true);
    await mk(newId, false);
    const res = await L.lkPlans.GET(new Request("https://x.test/api/lk/plans", { headers: hdr({ cookie: w.admin }) }));
    const items = ((await res.json()) as { items: { id: string; legacy: boolean }[] }).items;
    expect(items.find((x) => x.id === oldId)?.legacy).toBe(true);
    expect(items.find((x) => x.id === newId)?.legacy).toBe(false);
    // «Изменить номер» из кабинета на старом задании — работает
    const patch = await L.one.PATCH(new Request(`https://x.test/api/lk/plans/${oldId}`, { method: "PATCH", headers: hdr({ cookie: w.admin, "content-type": "application/json" }), body: JSON.stringify({ label: "Кв. 12" }) }), { params: Promise.resolve({ id: oldId }) });
    expect(patch.status).toBe(200);
    expect((await pg`select partner_label from trial_jobs where id = ${oldId}`)[0]!.partner_label).toBe("Кв. 12");
    // ключом API старое задание не правится (jobAccess: legacy — только сессия)
    const viaKey = await L.actor.actorFromApiKey(new Request("https://x.test/x", { headers: { authorization: `Bearer ${w.kc}` } }), {});
    expect("actor" in viaKey).toBe(true);
    if ("actor" in viaKey) {
      const r = await L.jobs.jobAccess(viaKey.actor, oldId, "edit");
      expect(r).toMatchObject({ ok: false, status: 403 });
    }
  });

  it("(4а) список /api/lk/plans: authorName, channel, legacy, confirmed — кабинет агента, API ключом компании, старое задание, подтверждённое", async () => {
    const w = await make();
    const mine = (await (await lkUp(w.c1)).json()) as { id: string };           // агент a1 через кабинет
    const viaKey = (await (await apiUp(w.kc, "k-1")).json()) as { id: string };   // ключ компании
    const oldId = randomJobId();
    await pg`insert into trial_jobs (id, status, partner_id, edit_key_hash, input_mime, input_bytes, partner_ref, legacy)
      values (${oldId}, 'done', ${w.id}, ${"h".repeat(64)}, 'image/png', 10, 'lk-old', true)`;
    await pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, status, kind, progress)
      values (${randomJobId()}, ${mine.id}, ${randomJobId()}, ${pg.json([])}, 1, 'done', 'edit', ${pg.json({ confirm: true })})`;
    const res = await L.lkPlans.GET(new Request("https://x.test/api/lk/plans", { headers: hdr({ cookie: w.admin }) }));
    const items = ((await res.json()) as { items: { id: string; authorName: string | null; channel: string | null; legacy: boolean; confirmed: boolean }[] }).items;
    const by = (id: string) => items.find((x) => x.id === id)!;
    expect(by(mine.id)).toMatchObject({ authorName: "a1", channel: "lk", legacy: false, confirmed: true });
    expect(by(viaKey.id)).toMatchObject({ authorName: "Ключ компании", channel: "api", legacy: false, confirmed: false });
    expect(by(oldId)).toMatchObject({ authorName: null, channel: null, legacy: true, confirmed: false });
  });

  it("(K08) два одновременных заказа при остатке 1: принят один, второй — limit_exhausted; остаток 0, одна строка резерва на каждое принятое задание", async () => {
    for (const mk of [(w: Awaited<ReturnType<typeof make>>) => [lkUp(w.c1), lkUp(w.c1)], (w: Awaited<ReturnType<typeof make>>) => [lkUp(w.c1), lkUp(w.c2)],
      (w: Awaited<ReturnType<typeof make>>) => [apiUp(w.kc, "k08-a"), apiUp(w.kc, "k08-b")], (w: Awaited<ReturnType<typeof make>>) => [lkUp(w.c1), apiUp(w.k2, "k08-c")]]) {
      const w = await make(1);
      const rs = await Promise.all(mk(w));
      const st = rs.map((r) => r.status).sort();
      expect(st.filter((s) => s === 402 || s === 409).length, `ровно один отказ, было ${st}`).toBe(1);
      expect(st.filter((s) => s === 200 || s === 201 || s === 202).length, `ровно один принят, было ${st}`).toBe(1);
      expect(Number((await pg`select coalesce(sum(qty),0)::int as b from partner_limit_ledger where partner_id = ${w.id}`)[0]!.b)).toBe(0);
      expect((await jobsOf(w.id)).length).toBe(1);
      expect(Number((await pg`select count(*)::int as n from partner_limit_ledger where partner_id = ${w.id} and kind = 'reserve'`)[0]!.n)).toBe(1);
    }
  });

  it("(K08б) тот же файл повторно из кабинета в течение 30 с — не новый заказ: 200 «тот же», второго резерва нет, остаток не меняется", async () => {
    const w = await make(2);
    const bytes = fresh();
    const r1 = await lkUp(w.c1, bytes);
    const r2 = await lkUp(w.c1, bytes);
    const [j1, j2] = [(await r1.json()) as { id: string; same?: boolean }, (await r2.json()) as { id: string; same?: boolean }];
    expect([r1.status, r2.status]).toEqual([201, 200]);
    expect(j2.id).toBe(j1.id);
    expect((await jobsOf(w.id)).length).toBe(1);
    expect(Number((await pg`select coalesce(sum(qty),0)::int as b from partner_limit_ledger where partner_id = ${w.id}`)[0]!.b)).toBe(1);
  });

  it("(б) отказ приёма пишет событие intake.rejected (компания, сотрудник, канал, причина); задания и списания нет", async () => {
    const w = await make(0);                                                  // пакета нет
    const r = await apiUp(w.k1, "no-limit");
    expect(r.status).toBe(402);
    const ev = await pg`select event, partner_id, staff_id, channel, meta from usage_events where partner_id = ${w.id}`;
    expect(ev).toHaveLength(1);
    expect(ev[0]).toMatchObject({ event: "intake.rejected", partner_id: w.id, channel: "api", meta: { why: "limit_exhausted" } });
    expect(Number(ev[0]!.staff_id)).toBe(w.agent1);
    expect(await jobsOf(w.id)).toHaveLength(0);
    const l = await lkUp(w.c2);
    expect(l.status).toBe(402);
    const ev2 = await pg`select channel, staff_id from usage_events where partner_id = ${w.id} order by id`;
    expect(ev2.map((e) => e.channel)).toEqual(["api", "lk"]);
  });
});
