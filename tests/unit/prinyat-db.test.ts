import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { validPng } from "./_trial-helpers";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z177 · зона В: ОДИН приём заданий для API, кабинета и /try за входом (`lib/partner-api/prinyat.ts`) на настоящей Postgres.
// Что держим (контракт зоны В, § 3): один резерв на задание при любом входе (I1/I4), повтор отправки — то же задание (I2), двойной клик, гонка на последнюю
// единицу пакета (K08), без `TRIAL_KEY_SECRET` lk/try не принимают (503), бухгалтер не расходует (403), /try без входа — 401, выключено — как было.
// Гоняется только при TEST_DATABASE_URL (CI — job с сервисом postgres), иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `prinyat-db-${process.pid}`);
const OWN = "o".repeat(40);
const P = "pry";
const SECRET = Buffer.alloc(32, 9).toString("base64");

type Lib = {
  lkPlans: typeof import("@/app/api/lk/plans/route");
  papi: typeof import("@/app/api/partner/v1/plans/route");
  trial: typeof import("@/app/api/trial/route");
  lk: typeof import("@/lib/lk/session");
  keys: typeof import("@/lib/partner-api/keys");
  limit: typeof import("@/lib/partner-api/limit");
  keyBox: typeof import("@/lib/trial/key-box");
  repo: typeof import("@/lib/partner-api/repo");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;
let ip = 0;
const RUN = 1 + (Date.now() % 200);                       // свой кусок адресов на каждый прогон: счётчики частоты живут в базе между прогонами
let sizeSeq = 3000;
const fresh = (): Buffer => validPng(++sizeSeq);          // каждый вызов — другой файл (другой отпечаток)

type Who = { id: string; cookie: string; cookie2: string; accountant: string; key: string };
async function make(size = 10, o: { stopped?: boolean } = {}): Promise<Who> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email, stopped) values (${id}, ${id}, 'test', ${`${id}@pry-test.example`}, ${o.stopped ?? false})`;
  if (size > 0) await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${id}, 'test', ${size})`;
  const [a] = await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${`${id}@pry-test.example`}, 'admin') returning id`;
  const [b] = await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${`${id}-b@pry-test.example`}, 'accountant') returning id`;
  const [c] = await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${`${id}-c@pry-test.example`}, 'admin') returning id`;   // второй сотрудник компании (роль agent — зона А)
  const k = L.keys.newApiKey("test");
  await pg`insert into partner_keys (key_hash, partner_id, scopes) values (${k.hash}, ${id}, ${["api"]})`;
  const ck = (s: unknown) => `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s), Date.now())!}`;
  return { id, cookie: ck(a!.id), cookie2: ck(c!.id), accountant: ck(b!.id), key: k.key };
}

const hdr = (extra: Record<string, string> = {}): Record<string, string> => ({ "x-forwarded-for": `10.${RUN}.${Math.floor(++ip / 200)}.${ip % 200}`, origin: "https://x.test", ...extra });
function form(bytes: Buffer, fields: Record<string, string> = {}): FormData {
  const fd = new FormData();
  for (const [k, v] of Object.entries(fields)) fd.append(k, v);
  fd.append("file", new Blob([new Uint8Array(bytes)]), "plan.png");
  return fd;
}
const apiUp = (key: string, ref: string, bytes = fresh()) =>
  L.papi.POST(new Request("https://x.test/api/partner/v1/plans", { method: "POST", body: form(bytes, { externalRef: ref }), headers: { authorization: `Bearer ${key}`, "x-forwarded-for": hdr()["x-forwarded-for"]! } }));
const lkUp = (cookie: string | null, bytes = fresh(), clientRef?: string) =>
  L.lkPlans.POST(new Request("https://x.test/api/lk/plans", { method: "POST", body: form(bytes, clientRef ? { clientRef } : {}), headers: hdr(cookie ? { cookie } : {}) }));
const tryUp = (cookie: string | null, bytes = fresh(), fields: Record<string, string> = {}, extra: Record<string, string> = {}) =>
  L.trial.POST(new Request("https://x.test/api/trial", { method: "POST", body: form(bytes, fields), headers: hdr({ ...(cookie ? { cookie } : {}), ...extra }) }));

const balance = async (id: string): Promise<number> => Number((await pg`select coalesce(sum(qty), 0)::int as b from partner_limit_ledger where partner_id = ${id}`)[0]!.b);
const jobs = async (id: string) => await pg`select * from trial_jobs where partner_id = ${id} order by created_at`;
const kinds = async (id: string) => (await pg`select kind, job_id from partner_limit_ledger where partner_id = ${id} and kind in ('reserve', 'charge', 'refund')`) as unknown as { kind: string; job_id: string }[];

describe.skipIf(!URL)("общий приём заданий: API, кабинет, /try за входом (real postgres)", () => {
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
    // колонки автора и канала — как в миграции зоны А `095-partner-agent.sql` (когда она в main, это no-op): без них lk/try отказывают 503 not_migrated
    await pg.unsafe("alter table trial_jobs add column if not exists source_channel text, add column if not exists created_by_staff_id bigint, add column if not exists api_key_id text");
    await pg.unsafe("alter table partner_limit_ledger add column if not exists staff_id bigint references partner_staff(id) on delete set null");   // 096
    L = {
      lkPlans: await import("@/app/api/lk/plans/route"),
      papi: await import("@/app/api/partner/v1/plans/route"),
      trial: await import("@/app/api/trial/route"),
      lk: await import("@/lib/lk/session"),
      keys: await import("@/lib/partner-api/keys"),
      limit: await import("@/lib/partner-api/limit"),
      keyBox: await import("@/lib/trial/key-box"),
      repo: await import("@/lib/partner-api/repo"),
    };
    L.repo.resetAuthorColumns();
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partner_keys where partner_id like ${P + "%"}`;
    await pg`delete from partner_webhook_outbox where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from trial_jobs where partner_id like ${P + "%"}`;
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

  it("три входа — один и тот же резерв: у каждого задания ровно одна строка reserve, остаток −3; расчёт одинаков (done → charge 0)", async () => {
    const w = await make(10);
    const r1 = await apiUp(w.key, "ext-1");
    const r2 = await lkUp(w.cookie);
    const r3 = await tryUp(w.cookie);
    expect([r1.status, r2.status, r3.status]).toEqual([201, 201, 201]);
    const js = await jobs(w.id);
    expect(js).toHaveLength(3);
    expect(await balance(w.id)).toBe(7);
    const k = await kinds(w.id);
    expect(k.filter((x) => x.kind === "reserve").map((x) => x.job_id).sort()).toEqual(js.map((j) => j.id as string).sort());
    await pg`update trial_jobs set status = 'done', error_code = 'furniture', finished_at = now() where partner_id = ${w.id}`;
    await L.limit.settleAll();
    const after = await kinds(w.id);
    expect(after.filter((x) => x.kind === "charge")).toHaveLength(3);
    expect(after.filter((x) => x.kind === "refund")).toHaveLength(0);
    expect(await balance(w.id)).toBe(7);
  });

  it("ошибка задания любого входа возвращает единицу ровно один раз (повторный расчёт ничего не меняет)", async () => {
    const w = await make(5);
    await lkUp(w.cookie);
    await tryUp(w.cookie);
    await apiUp(w.key, "ext-f");
    expect(await balance(w.id)).toBe(2);
    await pg`update trial_jobs set status = 'failed', error_code = 'boom', finished_at = now() where partner_id = ${w.id}`;
    await L.limit.settleAll();
    await L.limit.settleAll();
    expect(await balance(w.id)).toBe(5);
    expect((await kinds(w.id)).filter((x) => x.kind === "refund")).toHaveLength(3);
  });

  it("lk и try: ключ правки настоящий — хэш и шифр в базе, шифр открывается в ключ из ответа; api: шифра нет", async () => {
    const w = await make(5);
    const t = (await (await tryUp(w.cookie)).json()) as { id: string; editKey: string; url: string; channel: string; available: boolean; remaining: number };
    expect(t.url).toBe(`/try/${t.id}?k=${t.editKey}`);
    expect(t).toMatchObject({ channel: "try", available: true, remaining: 4 });
    const [jt] = await pg`select edit_key_hash, edit_key_enc from trial_jobs where id = ${t.id}`;
    const ed = await import("@/lib/trial/edit-key");
    expect(ed.editKeyMatches(t.editKey, jt!.edit_key_hash as string)).toBe(true);
    expect(L.keyBox.openEditKey(t.id, jt!.edit_key_enc as string)).toBe(t.editKey);
    const l = (await (await lkUp(w.cookie)).json()) as { id: string };
    const [jl] = await pg`select edit_key_hash, edit_key_enc from trial_jobs where id = ${l.id}`;
    expect(jl!.edit_key_enc).toBeTruthy();
    expect(JSON.stringify(l)).not.toContain("editKey");        // кабинет ключ наружу не отдаёт: вход в редактор — по сессии (зона Г)
    const a = (await (await apiUp(w.key, "ext-k")).json()) as { id: string };
    const [ja] = await pg`select edit_key_hash, edit_key_enc from trial_jobs where id = ${a.id}`;
    expect(ja!.edit_key_enc).toBeNull();
    expect(ja!.edit_key_hash).toBeTruthy();
  });

  it("повтор отправки с тем же clientRef — то же задание (200), резерв один; другой clientRef — новое", async () => {
    const w = await make(5);
    const bytes = fresh();
    const a = await lkUp(w.cookie, bytes, "send-0001-aaaa");
    const b = await lkUp(w.cookie, bytes, "send-0001-aaaa");
    const c = await lkUp(w.cookie, bytes, "send-0002-bbbb");
    expect([a.status, b.status]).toEqual([201, 200]);
    expect(((await b.json()) as { id: string; remaining: null }).remaining).toBeNull();
    expect(c.status).toBe(201);                                // другой номер отправки = новая отправка: страховка по файлу работает только без номера
    expect(await jobs(w.id)).toHaveLength(2);
    expect(await balance(w.id)).toBe(3);
  });

  it("двойной клик без clientRef: тот же файл подряд — одно задание и один резерв; другой файл — второе", async () => {
    const w = await make(5);
    const bytes = fresh();
    const a = await lkUp(w.cookie, bytes);
    const b = await lkUp(w.cookie, bytes);
    expect([a.status, b.status]).toEqual([201, 200]);
    expect(((await a.json()) as { id: string }).id).toBe(((await b.json()) as { id: string }).id);
    expect(await balance(w.id)).toBe(4);
    const c = await lkUp(w.cookie, fresh());
    expect(c.status).toBe(201);
    expect(await jobs(w.id)).toHaveLength(2);
    expect(await balance(w.id)).toBe(3);
    // тот же файл от того же автора сразу в /try — тоже то же задание (окно общее для кабинета и /try)
    const t1 = await tryUp(w.cookie, bytes);
    expect(t1.status).toBe(200);
  });

  it("API двойным кликом не склеивается: два разных externalRef с одним файлом — два задания (номер задаёт партнёр)", async () => {
    const w = await make(5);
    const bytes = fresh();
    expect((await apiUp(w.key, "ext-a", bytes)).status).toBe(201);
    expect((await apiUp(w.key, "ext-b", bytes)).status).toBe(201);
    expect(await jobs(w.id)).toHaveLength(2);
  });

  it("гонка на последнюю единицу (K08): две одновременные загрузки из кабинета — одна принята, вторая 402; остаток 0, не минус", async () => {
    const w = await make(1);
    const [a, b] = await Promise.all([lkUp(w.cookie), tryUp(w.cookie)]);
    expect([a.status, b.status].sort()).toEqual([201, 402]);
    expect(await balance(w.id)).toBe(0);
    expect(await jobs(w.id)).toHaveLength(1);
    expect((await kinds(w.id)).filter((x) => x.kind === "reserve")).toHaveLength(1);
  });

  it("пакет кончился: 402 на всех входах, задания и файла нет; готовые не затронуты", async () => {
    const w = await make(0);
    const rs = [await apiUp(w.key, "ext-x"), await lkUp(w.cookie), await tryUp(w.cookie)];
    expect(rs.map((r) => r.status)).toEqual([402, 402, 402]);
    expect(((await rs[2]!.json()) as { available: boolean }).available).toBe(false);
    expect(await jobs(w.id)).toHaveLength(0);
    expect(await balance(w.id)).toBe(0);
    const left = (await fs.readdir(DIR).catch(() => [])).filter((f) => f.endsWith(".part"));
    expect(left).toEqual([]);
  });

  it("нет TRIAL_KEY_SECRET: lk и try отказывают 503 keys_not_configured до резерва; API работает как раньше", async () => {
    const w = await make(5);
    delete process.env.TRIAL_KEY_SECRET;
    const l = await lkUp(w.cookie);
    const t = await tryUp(w.cookie);
    expect([l.status, t.status]).toEqual([503, 503]);
    expect(((await t.json()) as { error: string }).error).toBe("keys_not_configured");
    expect(await jobs(w.id)).toHaveLength(0);
    expect(await balance(w.id)).toBe(5);
    expect((await apiUp(w.key, "ext-nokey")).status).toBe(201);
  });

  it("бухгалтер пакет не расходует: кабинет и /try — 403 forbidden_perm, задания и списания нет", async () => {
    const w = await make(5);
    expect((await lkUp(w.accountant)).status).toBe(403);
    const t = await tryUp(w.accountant);
    expect(t.status).toBe(403);
    expect(((await t.json()) as { error: string }).error).toBe("forbidden_perm");
    expect(await jobs(w.id)).toHaveLength(0);
    expect(await balance(w.id)).toBe(5);
  });

  it("/try без входа при TRY_LOGIN=1 — 401 login_required со ссылкой на вход; остановленная компания — 403 company_stopped (Р2)", async () => {
    const w = await make(5);
    const r = await tryUp(null);
    expect(r.status).toBe(401);
    expect(await r.json()).toMatchObject({ error: "login_required", loginUrl: "/lk/vhod?next=%2Ftry" });
    const s = await make(5, { stopped: true });
    expect((await tryUp(s.cookie)).status).toBe(403);
    expect(await jobs(w.id)).toHaveLength(0);
    expect(await jobs(s.id)).toHaveLength(0);
  });

  it("TRY_LOGIN выключен — /try как раньше: вход не нужен и не участвует (без согласия — 400 consent_required), компании и резерва нет", async () => {
    const w = await make(5);
    process.env.TRY_LOGIN = "0";
    const r = await tryUp(w.cookie);
    expect(r.status).toBe(400);
    expect(((await r.json()) as { error: string }).error).toBe("consent_required");
    expect(await jobs(w.id)).toHaveLength(0);
    expect(await balance(w.id)).toBe(5);
  });

  it("наша машина (верный ключ) при TRY_LOGIN=1 идёт старым путём — без входа и без компании", async () => {
    process.env.TRY_LOGIN = "1";
    const r = await tryUp(null, fresh(), {}, { "x-trial-own-key": OWN });
    expect(r.status).toBe(400);                              // старый путь: человеку нужны согласие и текст — вход не требуется (не 401)
    expect(((await r.json()) as { error: string }).error).toBe("consent_required");
  });

  it("два флага независимы (4 сочетания): TRY_LOGIN — только вход на /try, PARTNER_API — только ручки v1; расчёт идёт при любом из них", async () => {
    const w = await make(10);
    const run = async (tl: string, pa: string) => {
      process.env.TRY_LOGIN = tl;
      process.env.PARTNER_API = pa;
      const t = await tryUp(w.cookie);
      const a = await apiUp(w.key, `ext-${tl}${pa}`);
      return [t.status, ((await t.json()) as { error?: string }).error ?? "ok", a.status];
    };
    try {
      expect(await run("0", "0")).toEqual([400, "consent_required", 404]);      // всё как раньше: /try без входа, ручек v1 нет
      expect(await run("0", "1")).toEqual([400, "consent_required", 201]);      // API открыт, /try без входа (как раньше)
      expect(await run("1", "0")).toEqual([201, "ok", 404]);                    // вход на /try есть, ручек v1 нет
      expect(await run("1", "1")).toEqual([201, "ok", 201]);
      process.env.PARTNER_API = "0";                                            // при одном TRY_LOGIN расчёт в точке смены статуса (воркер) всё равно работает: резерв не повисает
      await pg`update trial_jobs set status = 'done', error_code = 'furniture', finished_at = now() where partner_id = ${w.id}`;
      const { sql } = await import("drizzle-orm");
      const { db } = await import("@/lib/db");
      const { settleIfOn } = await import("@/lib/partner-api/settle");
      const ids = (await pg`select id from trial_jobs where partner_id = ${w.id}`).map((r) => sql`${r.id as string}`);
      expect(await settleIfOn(db(), sql.join(ids, sql`, `))).toBe(true);
      expect((await kinds(w.id)).filter((x) => x.kind === "charge")).toHaveLength(4);
    } finally {
      process.env.PARTNER_API = "1";
      process.env.TRY_LOGIN = "1";
    }
  });

  it("clientRef уникален в паре (компания, сотрудник): другой сотрудник с тем же clientRef получает СВОЁ новое задание; чужое и чужой ключ не возвращаются", async () => {
    const w = await make(10);
    const bytes = fresh();
    const a1 = (await (await tryUp(w.cookie, bytes, { clientRef: "same-ref-0001" })).json()) as { id: string; editKey: string };
    const b1 = await tryUp(w.cookie2, bytes, { clientRef: "same-ref-0001" });
    expect(b1.status).toBe(201);                                   // не 200: чужое задание не возвращается
    const b = (await b1.json()) as { id: string; editKey: string; same?: boolean };
    expect(b.id).not.toBe(a1.id);
    expect(b.editKey).not.toBe(a1.editKey);
    expect(b.same).toBeUndefined();
    const a2 = await tryUp(w.cookie, bytes, { clientRef: "same-ref-0001" });     // повтор своего — то же своё
    expect(a2.status).toBe(200);
    expect(((await a2.json()) as { id: string }).id).toBe(a1.id);
    const b2 = await tryUp(w.cookie2, bytes, { clientRef: "same-ref-0001" });
    expect(((await b2.json()) as { id: string }).id).toBe(b.id);
    // то же через кабинет; автор в базе — свой у каждого
    const l1 = await lkUp(w.cookie, bytes, "lk-ref-0000001");
    const l2 = await lkUp(w.cookie2, bytes, "lk-ref-0000001");
    expect([l1.status, l2.status]).toEqual([201, 201]);
    const rows = await pg`select source_channel, created_by_staff_id, partner_ref from trial_jobs where partner_id = ${w.id} order by created_at`;
    expect(rows).toHaveLength(4);
    expect(new Set(rows.map((r) => r.partner_ref)).size).toBe(4);
    expect(new Set(rows.map((r) => String(r.created_by_staff_id))).size).toBe(2);
    expect(rows.map((r) => r.source_channel)).toEqual(["try", "try", "lk", "lk"]);
    expect(await balance(w.id)).toBe(6);
  });

  it("тот же clientRef, но другой файл — 409 ref_conflict, ничего лишнего не списано", async () => {
    const w = await make(5);
    expect((await lkUp(w.cookie, fresh(), "conf-ref-00001")).status).toBe(201);
    const r = await lkUp(w.cookie, fresh(), "conf-ref-00001");
    expect(r.status).toBe(409);
    expect(await balance(w.id)).toBe(4);
  });

  it("двойной клик без clientRef — только в паре (компания, сотрудник): другой сотрудник с тем же файлом получает своё задание", async () => {
    const w = await make(5);
    const bytes = fresh();
    expect((await lkUp(w.cookie, bytes)).status).toBe(201);
    expect((await lkUp(w.cookie2, bytes)).status).toBe(201);
    expect((await lkUp(w.cookie, bytes)).status).toBe(200);
    expect(await balance(w.id)).toBe(3);
  });

  it("автор и канал пишутся в задание: lk/try — сотрудник и канал, api — канал без сотрудника", async () => {
    const w = await make(5);
    await lkUp(w.cookie);
    await tryUp(w.cookie);
    await apiUp(w.key, "ext-au");
    const rows = await pg`select source_channel as ch, created_by_staff_id as st, api_key_id as kid from trial_jobs where partner_id = ${w.id} order by created_at`;
    expect(rows.map((r) => r.ch)).toEqual(["lk", "try", "api"]);
    expect(rows[0]!.st).not.toBeNull();
    expect(rows[1]!.st).toBe(rows[0]!.st);
    expect(rows[2]!.st).toBeNull();
    const { createHash } = await import("node:crypto");
    expect(rows[2]!.kid).toBe(createHash("sha256").update(w.key).digest("hex").slice(0, 16));   // номер ключа API = левые 16 знаков хэша (как в `lib/lk/keys.ts`)
    expect(rows[0]!.kid).toBeNull();
    expect(rows[1]!.kid).toBeNull();
  });

  it("нет колонок автора (миграция 095 не применена): lk и try — 503 not_migrated ДО резерва, деньги и файл не тронуты; api работает как раньше", async () => {
    const w = await make(5);
    await pg`alter table trial_jobs rename column api_key_id to api_key_id_x`;
    L.repo.resetAuthorColumns();
    try {
      const l = await lkUp(w.cookie);
      const t = await tryUp(w.cookie);
      expect([l.status, t.status]).toEqual([503, 503]);
      expect(((await t.json()) as { error: string }).error).toBe("not_migrated");
      expect(await jobs(w.id)).toHaveLength(0);
      expect(await balance(w.id)).toBe(5);
      expect((await fs.readdir(DIR).catch(() => [])).filter((f) => f.endsWith(".part"))).toEqual([]);
      expect((await apiUp(w.key, "ext-nm")).status).toBe(201);
      expect(await balance(w.id)).toBe(4);
    } finally {
      await pg`alter table trial_jobs rename column api_key_id_x to api_key_id`;
      L.repo.resetAuthorColumns();
    }
  });

  it("брошенное ожидание «Далее»: задание партнёра старше 72 ч от загрузки → failed/abandoned, резерв возвращён один раз; моложе 72 ч и анонимное — не трогаем", async () => {
    const w = await make(5);
    const old = (await (await tryUp(w.cookie)).json()) as { id: string };
    const young = (await (await tryUp(w.cookie)).json()) as { id: string };
    expect(await balance(w.id)).toBe(3);
    await pg`update trial_jobs set komnaty_state = 'wait' where id in (${old.id}, ${young.id})`;
    await pg`update trial_jobs set created_at = now() - interval '73 hours' where id = ${old.id}`;
    await pg`update trial_jobs set created_at = now() - interval '71 hours' where id = ${young.id}`;
    const anon = (await (await tryUp(w.cookie)).json()) as { id: string };      // анонимное задание (без партнёра) того же возраста — не трогаем
    await pg`update trial_jobs set partner_id = null, partner_ref = null, komnaty_state = 'wait', created_at = now() - interval '100 hours' where id = ${anon.id}`;
    const { trialRetention } = await import("@/lib/trial/retention");
    const { db } = await import("@/lib/db");
    await db().transaction((tx) => trialRetention(tx, new Date()));
    await db().transaction((tx) => trialRetention(tx, new Date()));          // второй проход ничего не добавляет
    const [o] = await pg`select status, error_code, komnaty_state from trial_jobs where id = ${old.id}`;
    const [y] = await pg`select status, komnaty_state from trial_jobs where id = ${young.id}`;
    expect([o!.status, o!.error_code, o!.komnaty_state]).toEqual(["failed", "abandoned", null]);
    expect([y!.status, y!.komnaty_state]).toEqual(["queued", "wait"]);
    expect((await pg`select status from trial_jobs where id = ${anon.id}`)[0]!.status).toBe("queued");
    expect(await balance(w.id)).toBe(3);                                      // отдано 3 (old, young, anon), вернулся один — old
    expect((await kinds(w.id)).filter((x) => x.kind === "refund")).toHaveLength(1);
  });

  it("автор в журнале лимита: reserve из кабинета и /try — сотрудник, из API — пусто; продление из кабинета пишет сотрудника; возврат и расчёт — пусто", async () => {
    const w = await make(10);
    const l = (await (await lkUp(w.cookie)).json()) as { id: string };
    const t = (await (await tryUp(w.cookie2)).json()) as { id: string };
    const a = (await (await apiUp(w.key, "ext-led")).json()) as { id: string };
    const staff = await pg`select id, email from partner_staff where partner_id = ${w.id}`;
    const sid = (suffix: string) => staff.find((s) => String(s.email) === w.id + suffix)!.id as number;
    const led = async (job: string, kind: string) => (await pg`select staff_id from partner_limit_ledger where job_id = ${job} and kind = ${kind}`)[0]?.staff_id ?? null;
    expect(Number(await led(l.id, "reserve"))).toBe(Number(sid("@pry-test.example")));
    expect(Number(await led(t.id, "reserve"))).toBe(Number(sid("-c@pry-test.example")));
    expect(await led(a.id, "reserve")).toBeNull();
    await pg`update trial_jobs set status = 'done', finished_at = now(), result_expires_at = now() + interval '30 days' where id = ${l.id}`;
    const { extendTour } = await import("@/lib/partner-api/limit");
    const r = await extendTour(w.id, l.id, undefined, undefined, Number(sid("-c@pry-test.example")));
    expect(r.ok).toBe(true);
    expect(Number(await led(l.id, "extend"))).toBe(Number(sid("-c@pry-test.example")));
    await L.limit.settleAll();
    expect(await led(l.id, "charge")).toBeNull();
  });

  it("продление с автором без колонки журнала (096 не применена): not_migrated, ничего не списано", async () => {
    const w = await make(5);
    const l = (await (await apiUp(w.key, "ext-ex")).json()) as { id: string };
    await pg`update trial_jobs set status = 'done', finished_at = now(), result_expires_at = now() + interval '30 days' where id = ${l.id}`;
    const [s] = await pg`select id from partner_staff where partner_id = ${w.id} limit 1`;
    await pg`alter table partner_limit_ledger rename column staff_id to staff_id_x`;
    L.repo.resetAuthorColumns();
    try {
      const { extendTour } = await import("@/lib/partner-api/limit");
      expect(await extendTour(w.id, l.id, undefined, undefined, Number(s!.id))).toEqual({ ok: false, error: "not_migrated" });
      expect(await balance(w.id)).toBe(4);
      expect((await lkUp(w.cookie)).status).toBe(503);                     // и приём из кабинета: нет колонки автора в журнале — отказ до резерва
      expect(await balance(w.id)).toBe(4);
    } finally {
      await pg`alter table partner_limit_ledger rename column staff_id_x to staff_id`;
      L.repo.resetAuthorColumns();
    }
  });

  it("api: остановленная компания — 403 company_stopped (не 401: ключ верный), ничего не списано, файла и задания нет", async () => {
    const w = await make(5, { stopped: true });
    const r = await apiUp(w.key, "ext-s");
    expect(r.status).toBe(403);
    expect((await r.json()).error).toBe("company_stopped");
    const [n] = await pg`select count(*)::int as n from trial_jobs where partner_id = ${w.id}`;
    expect(n!.n).toBe(0);
    expect(await balance(w.id)).toBe(5);
  });
});
