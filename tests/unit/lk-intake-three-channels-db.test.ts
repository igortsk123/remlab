import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { validPng } from "./_trial-helpers";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z4082 (план Астры №1013, «Связь с конвейером» → «От планировки до готовой квартиры»): три входа создают задания с ПРАВИЛЬНОЙ компанией, автором и каналом.
// Входы — настоящие ручки, без подмены кода приёма: API партнёра (`POST /api/partner/v1/plans`, ключ), кабинет (`POST /api/lk/plans`, вход по cookie),
// /try за входом (`POST /api/trial` при `TRY_LOGIN=1`, вход по cookie). Проверяется сама строка `trial_jobs` (`partner_id`, `created_by_staff_id`, `source_channel`, `api_key_id`,
// номер задания) и строка резерва в журнале лимита — ожидаемые значения записаны литералами по контракту зоны А (`lib/access/author.ts`, миграции 095/096), не выводятся из кода.
// Гоняется только при TEST_DATABASE_URL (пустая база), иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `lk-intake-three-channels-db-${process.pid}`);
const P = "thc";

type Lib = {
  papi: typeof import("@/app/api/partner/v1/plans/route");
  lkPlans: typeof import("@/app/api/lk/plans/route");
  trial: typeof import("@/app/api/trial/route");
  lk: typeof import("@/lib/lk/session");
  keys: typeof import("@/lib/partner-api/keys");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;
let ip = 0;
let sizeSeq = 0;
const was: Record<string, string | undefined> = {};

type Channel = "api" | "lk" | "try";
type Who = { cookie?: string; key?: string };
type Company = { id: string };
type Staff = { id: number; cookie: string };
type Key = { key: string; id: string };

async function company(o: { size?: number; stopped?: boolean } = {}): Promise<Company> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email, stopped) values (${id}, ${id}, 'test', ${`${id}@thc-test.example`}, ${o.stopped ?? false})`;
  const size = o.size ?? 10;
  if (size > 0) await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${id}, 'test', ${size})`;
  return { id };
}

async function staff(c: Company, role: "admin" | "accountant" | "agent", o: { canTry?: boolean; canApi?: boolean; active?: boolean } = {}): Promise<Staff> {
  const [s] = await pg`insert into partner_staff (partner_id, email, role, can_try, can_api, active)
    values (${c.id}, ${`${c.id}-${++n}@thc-test.example`}, ${role}, ${o.canTry ?? false}, ${o.canApi ?? false}, ${o.active ?? true}) returning id`;
  const id = Number(s!.id);
  return { id, cookie: `${L.lk.LK_COOKIE}=${L.lk.signLkToken(id, Date.now())!}` };
}

/** Ключ API: компании (`staffId` null) или личный ключ агента. `id` — номер ключа: первые 16 знаков хэша (как в `lib/access/keys.ts`). */
async function apiKey(c: Company, staffId: number | null = null): Promise<Key> {
  const k = L.keys.newApiKey("test");
  await pg`insert into partner_keys (key_hash, partner_id, scopes, staff_id) values (${k.hash}, ${c.id}, ${["api"]}, ${staffId})`;
  return { key: k.key, id: k.hash.slice(0, 16) };
}

type Send = { ref?: string; clientRef?: string; fields?: Record<string, string> };
async function send(channel: Channel, who: Who, o: Send = {}): Promise<{ status: number; body: Record<string, unknown> }> {
  const fd = new FormData();
  if (channel === "api") fd.append("externalRef", o.ref ?? `obj-${++n}`);
  if (channel !== "api" && o.clientRef) fd.append("clientRef", o.clientRef);
  for (const [k, v] of Object.entries(o.fields ?? {})) fd.append(k, v);                  // подделка: лишние поля формы (поля — до файла, как у приёма)
  fd.append("file", new Blob([new Uint8Array(validPng(2048 + ++sizeSeq))]), "plan.png");   // у каждой отправки свой файл — защита двойного клика не срабатывает
  const headers: Record<string, string> = { "x-forwarded-for": `10.3.${Math.floor(++ip / 200)}.${ip % 200}` };
  if (channel !== "api") headers.origin = "https://x.test";
  if (who.cookie) headers.cookie = who.cookie;
  if (who.key) headers.authorization = `Bearer ${who.key}`;
  const url = channel === "api" ? "http://app/api/partner/v1/plans" : channel === "lk" ? "https://x.test/api/lk/plans" : "https://x.test/api/trial";
  const req = new Request(url, { method: "POST", body: fd, headers });
  const res = await (channel === "api" ? L.papi.POST(req) : channel === "lk" ? L.lkPlans.POST(req) : L.trial.POST(req));
  return { status: res.status, body: (await res.json()) as Record<string, unknown> };
}

/** Что записано в задании. */
async function jobOf(id: unknown) {
  const [j] = await pg`select partner_id, created_by_staff_id::int as staff, source_channel, api_key_id, partner_ref, (edit_key_enc is not null) as has_enc, status from trial_jobs where id = ${String(id)}`;
  return j ? { ...j } : null;
}
/** Строки резерва этого задания в журнале лимита. */
async function reserveOf(id: unknown) {
  return (await pg`select partner_id, staff_id::int as staff, qty from partner_limit_ledger where job_id = ${String(id)} and kind = 'reserve'`).map((r) => ({ ...r }));
}
/** Сколько заданий и сколько строк в журнале у компании, остаток пакета. */
async function state(c: Company) {
  const [j] = await pg`select count(*)::int as n from trial_jobs where partner_id = ${c.id}`;
  const [l] = await pg`select count(*)::int as n, coalesce(sum(qty), 0)::int as balance from partner_limit_ledger where partner_id = ${c.id}`;
  return { jobs: j!.n as number, ledgerRows: l!.n as number, balance: l!.balance as number };
}

describe.skipIf(!URL)("три входа создают задания с правильной компанией, автором и каналом (real postgres)", () => {
  beforeAll(async () => {
    vi.setConfig({ testTimeout: 30_000 });
    dbLock = await lockTrialDb(URL!);
    for (const k of ["DATABASE_URL", "TRIAL_DIR", "PARTNER_API", "TRY_LOGIN", "TRIAL_KEY_SECRET", "TRIAL_OWN_KEY"]) was[k] = process.env[k];
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.PARTNER_API = "1";
    process.env.TRY_LOGIN = "1";                                                   // /try за входом: без этого переключателя /try принимает без входа, как раньше
    process.env.TRIAL_KEY_SECRET = Buffer.alloc(32, 7).toString("base64");         // кабинет и /try сохраняют ключ правки — нужен секрет
    process.env.TRIAL_OWN_KEY = "o".repeat(40);                                    // от него зависит подпись входа в кабинет; обход входа на /try включает только заголовок с этим ключом — тест его не шлёт
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 4, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      papi: await import("@/app/api/partner/v1/plans/route"),
      lkPlans: await import("@/app/api/lk/plans/route"),
      trial: await import("@/app/api/trial/route"),
      lk: await import("@/lib/lk/session"),
      keys: await import("@/lib/partner-api/keys"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from trial_jobs where partner_id like ${P + "%"}`;
    await pg`delete from partner_keys where partner_id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    for (const [k, v] of Object.entries(was)) { if (v === undefined) delete process.env[k]; else process.env[k] = v; }
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true }).catch(() => undefined);
  });

  it("API, ключ компании: задание компании, автора нет, канал api, номер ключа — первые 16 знаков хэша; резерв −1 без автора; ключ правки наружу не сохраняется", async () => {
    const a = await company({ size: 5 });
    const k = await apiKey(a);
    const r = await send("api", { key: k.key }, { ref: "obj-101" });
    expect(r.status).toBe(201);
    expect(await jobOf(r.body.id)).toEqual({ partner_id: a.id, staff: null, source_channel: "api", api_key_id: k.id, partner_ref: "obj-101", has_enc: false, status: "queued" });
    expect(await reserveOf(r.body.id)).toEqual([{ partner_id: a.id, staff: null, qty: -1 }]);
    expect(await state(a)).toEqual({ jobs: 1, ledgerRows: 2, balance: 4 });
  });

  it("API, личный ключ агента: автор — этот агент, канал api, ключ — его личный; резерв на компании, с автором-агентом", async () => {
    const a = await company({ size: 5 });
    const ag = await staff(a, "agent", { canApi: true });
    const other = await staff(a, "agent", { canApi: true });                          // второй агент компании — чужим автором не станет
    const k = await apiKey(a, ag.id);
    const r = await send("api", { key: k.key }, { ref: "obj-202" });
    expect(r.status).toBe(201);
    expect(await jobOf(r.body.id)).toEqual({ partner_id: a.id, staff: ag.id, source_channel: "api", api_key_id: k.id, partner_ref: "obj-202", has_enc: false, status: "queued" });
    expect(await reserveOf(r.body.id)).toEqual([{ partner_id: a.id, staff: ag.id, qty: -1 }]);
    expect(ag.id).not.toBe(other.id);
  });

  it("кабинет: администратор и агент с правом «/try» — канал lk, автор тот, кто вошёл, ключа API нет, номер lk-<сотрудник>-<номер отправки>, ключ правки сохранён", async () => {
    const a = await company({ size: 5 });
    const adm = await staff(a, "admin");
    const ag = await staff(a, "agent", { canTry: true });
    const r1 = await send("lk", { cookie: adm.cookie }, { clientRef: "form-admin-01" });
    const r2 = await send("lk", { cookie: ag.cookie }, { clientRef: "form-agent-01" });
    expect([r1.status, r2.status]).toEqual([201, 201]);
    expect(await jobOf(r1.body.id)).toEqual({ partner_id: a.id, staff: adm.id, source_channel: "lk", api_key_id: null, partner_ref: `lk-${adm.id}-form-admin-01`, has_enc: true, status: "queued" });
    expect(await jobOf(r2.body.id)).toEqual({ partner_id: a.id, staff: ag.id, source_channel: "lk", api_key_id: null, partner_ref: `lk-${ag.id}-form-agent-01`, has_enc: true, status: "queued" });
    expect(await reserveOf(r1.body.id)).toEqual([{ partner_id: a.id, staff: adm.id, qty: -1 }]);
    expect(await reserveOf(r2.body.id)).toEqual([{ partner_id: a.id, staff: ag.id, qty: -1 }]);
  });

  it("/try за входом: администратор и агент с правом «/try» — канал try (не lk), автор тот, кто вошёл, ключа API нет, номер try-<сотрудник>-<номер отправки>; ответ называет канал", async () => {
    const a = await company({ size: 5 });
    const adm = await staff(a, "admin");
    const ag = await staff(a, "agent", { canTry: true });
    const r1 = await send("try", { cookie: adm.cookie }, { clientRef: "form-admin-02" });
    const r2 = await send("try", { cookie: ag.cookie }, { clientRef: "form-agent-02" });
    expect([r1.status, r2.status]).toEqual([201, 201]);
    expect([r1.body.channel, r2.body.channel]).toEqual(["try", "try"]);
    expect(await jobOf(r1.body.id)).toEqual({ partner_id: a.id, staff: adm.id, source_channel: "try", api_key_id: null, partner_ref: `try-${adm.id}-form-admin-02`, has_enc: true, status: "queued" });
    expect(await jobOf(r2.body.id)).toEqual({ partner_id: a.id, staff: ag.id, source_channel: "try", api_key_id: null, partner_ref: `try-${ag.id}-form-agent-02`, has_enc: true, status: "queued" });
    expect(await reserveOf(r1.body.id)).toEqual([{ partner_id: a.id, staff: adm.id, qty: -1 }]);
    expect(await reserveOf(r2.body.id)).toEqual([{ partner_id: a.id, staff: ag.id, qty: -1 }]);
  });

  it("две компании, все три входа: у каждого задания — своя компания, автор и канал; пакет каждой компании уменьшился ровно на её задания, чужого не тронуто", async () => {
    const a = await company({ size: 10 });
    const b = await company({ size: 10 });
    const aAdm = await staff(a, "admin");
    const bAdm = await staff(b, "admin");
    const aKey = await apiKey(a);
    const bKey = await apiKey(b);
    const sent = [
      { who: "A api", r: await send("api", { key: aKey.key }), want: { partner_id: a.id, staff: null, source_channel: "api", api_key_id: aKey.id } },
      { who: "A lk", r: await send("lk", { cookie: aAdm.cookie }), want: { partner_id: a.id, staff: aAdm.id, source_channel: "lk", api_key_id: null } },
      { who: "A try", r: await send("try", { cookie: aAdm.cookie }), want: { partner_id: a.id, staff: aAdm.id, source_channel: "try", api_key_id: null } },
      { who: "B api", r: await send("api", { key: bKey.key }), want: { partner_id: b.id, staff: null, source_channel: "api", api_key_id: bKey.id } },
      { who: "B try", r: await send("try", { cookie: bAdm.cookie }), want: { partner_id: b.id, staff: bAdm.id, source_channel: "try", api_key_id: null } },
    ];
    for (const s of sent) {
      expect(s.r.status, s.who).toBe(201);
      const j = await jobOf(s.r.body.id);
      expect({ partner_id: j?.partner_id, staff: j?.staff, source_channel: j?.source_channel, api_key_id: j?.api_key_id }, s.who).toEqual(s.want);
      const res = await reserveOf(s.r.body.id);
      expect(res, s.who).toEqual([{ partner_id: s.want.partner_id, staff: s.want.staff, qty: -1 }]);   // ровно одна строка резерва — на ту же компанию и того же автора
    }
    expect(await state(a)).toEqual({ jobs: 3, ledgerRows: 4, balance: 7 });
    expect(await state(b)).toEqual({ jobs: 2, ledgerRows: 3, balance: 8 });
  });

  it("компания, автор и канал берутся из входа, а не из формы: поддельные поля staffId, partnerId, channel, source_channel, api_key_id игнорируются на всех трёх входах", async () => {
    const a = await company({ size: 5 });
    const b = await company({ size: 5 });
    const adm = await staff(a, "admin");
    const victim = await staff(b, "admin");
    const key = await apiKey(a);
    // приём читает не больше 4 полей формы (`limits.fields` в `lib/trial/upload.ts`) — на каждый вход по три поддельных
    const r1 = await send("api", { key: key.key }, { ref: "obj-303", fields: { staffId: String(victim.id), partnerId: b.id, api_key_id: "forged-key" } });
    const r2 = await send("lk", { cookie: adm.cookie }, { fields: { staffId: String(victim.id), partnerId: b.id, channel: "try" } });
    const r3 = await send("try", { cookie: adm.cookie }, { fields: { created_by_staff_id: String(victim.id), partner_id: b.id, source_channel: "lk" } });
    expect([r1.status, r2.status, r3.status], JSON.stringify([r1.body, r2.body, r3.body])).toEqual([201, 201, 201]);
    expect(await jobOf(r1.body.id)).toMatchObject({ partner_id: a.id, staff: null, source_channel: "api", api_key_id: key.id });
    expect(await jobOf(r2.body.id)).toMatchObject({ partner_id: a.id, staff: adm.id, source_channel: "lk", api_key_id: null });
    expect(await jobOf(r3.body.id)).toMatchObject({ partner_id: a.id, staff: adm.id, source_channel: "try", api_key_id: null });
    expect(await state(b)).toEqual({ jobs: 0, ledgerRows: 1, balance: 5 });            // у чужой компании ни заданий, ни списаний
    for (const r of [r1, r2, r3]) expect(await reserveOf(r.body.id)).toEqual([{ partner_id: a.id, staff: r === r1 ? null : adm.id, qty: -1 }]);
  });

  it("отказы не оставляют следов: нет входа, бухгалтер, агент без права, личный ключ без права API, остановленный сотрудник, остановленная компания, пакет кончился — ни задания, ни строки в журнале", async () => {
    const a = await company({ size: 5 });
    const acc = await staff(a, "accountant");
    const noTry = await staff(a, "agent", { canTry: false, canApi: true });
    const noApi = await staff(a, "agent", { canTry: true, canApi: false });
    const gone = await staff(a, "admin", { active: false });
    const noApiKey = await apiKey(a, noApi.id);
    const stopped = await company({ size: 5, stopped: true });
    const sAdm = await staff(stopped, "admin");
    const sKey = await apiKey(stopped);
    const empty = await company({ size: 0 });
    const eAdm = await staff(empty, "admin");
    const eKey = await apiKey(empty);
    const cases: { name: string; ch: Channel; who: Who; status: number; error: string; c: Company }[] = [
      { name: "/try без входа", ch: "try", who: {}, status: 401, error: "login_required", c: a },
      { name: "кабинет без входа", ch: "lk", who: {}, status: 401, error: "unauthorized", c: a },
      { name: "API без ключа", ch: "api", who: {}, status: 401, error: "unauthorized", c: a },
      { name: "бухгалтер: /try", ch: "try", who: { cookie: acc.cookie }, status: 403, error: "forbidden_perm", c: a },
      { name: "бухгалтер: кабинет", ch: "lk", who: { cookie: acc.cookie }, status: 403, error: "forbidden_perm", c: a },
      { name: "агент без права /try: /try", ch: "try", who: { cookie: noTry.cookie }, status: 403, error: "forbidden_perm", c: a },
      { name: "агент без права /try: кабинет", ch: "lk", who: { cookie: noTry.cookie }, status: 403, error: "forbidden_perm", c: a },
      { name: "личный ключ агента без права API", ch: "api", who: { key: noApiKey.key }, status: 401, error: "unauthorized", c: a },
      { name: "остановленный сотрудник: /try", ch: "try", who: { cookie: gone.cookie }, status: 401, error: "login_required", c: a },
      { name: "остановленный сотрудник: кабинет", ch: "lk", who: { cookie: gone.cookie }, status: 401, error: "unauthorized", c: a },
      { name: "остановленная компания: /try", ch: "try", who: { cookie: sAdm.cookie }, status: 403, error: "company_stopped", c: stopped },
      { name: "остановленная компания: кабинет", ch: "lk", who: { cookie: sAdm.cookie }, status: 403, error: "company_stopped", c: stopped },
      { name: "остановленная компания: API", ch: "api", who: { key: sKey.key }, status: 403, error: "company_stopped", c: stopped },
      { name: "пакет кончился: /try", ch: "try", who: { cookie: eAdm.cookie }, status: 402, error: "limit_exhausted", c: empty },
      { name: "пакет кончился: кабинет", ch: "lk", who: { cookie: eAdm.cookie }, status: 402, error: "limit_exhausted", c: empty },
      { name: "пакет кончился: API", ch: "api", who: { key: eKey.key }, status: 402, error: "limit_exhausted", c: empty },
    ];
    const before = [a, stopped, empty].map((c) => state(c));
    const was0 = await Promise.all(before);
    for (const t of cases) {
      const r = await send(t.ch, t.who);
      expect({ status: r.status, error: r.body.error }, t.name).toEqual({ status: t.status, error: t.error });
    }
    expect(await Promise.all([a, stopped, empty].map((c) => state(c)))).toEqual(was0);      // как до отказов: 0 заданий, ни одной новой строки журнала, остаток прежний
    expect(was0).toEqual([{ jobs: 0, ledgerRows: 1, balance: 5 }, { jobs: 0, ledgerRows: 1, balance: 5 }, { jobs: 0, ledgerRows: 0, balance: 0 }]);
  });
});
