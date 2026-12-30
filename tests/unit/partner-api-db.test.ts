import { promises as fs, readFileSync } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import type { TransactionSql } from "postgres";
import type { SQL } from "drizzle-orm";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { validPng as png } from "./_trial-helpers";          // приём партнёра берёт только целый файл (срез свойств, П5а)
import { PARTNER_API_KEY_REVOKED_MESSAGE, partnerStatus } from "@/contracts/partner-api";
import { SLED, vectorFixture } from "./_partner-vector-fixture";

// API партнёров v1, ступень 1 на НАСТОЯЩЕЙ Postgres (план `.memory_bank/plans/partner-api-01.md` v4): ключ и право, приём через ручку,
// повтор номера, лимит (резерв в транзакции, гонка за последнюю генерацию), изоляция партнёров, расчёт по итогу задания:
// получилось — списано; «не план» (TG 4851 ❓306) и наш сбой — возврат; людям /try место не занимают.
// Гоняется только при TEST_DATABASE_URL (CI — job с сервисом postgres), иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `partner-api-db-${process.pid}`);

type Lib = {
  keys: typeof import("@/lib/partner-api/keys");
  limit: typeof import("@/lib/partner-api/limit");
  repo: typeof import("@/lib/trial/repo-worker");
  create: typeof import("@/lib/trial/repo-create");
  plans: typeof import("@/app/api/partner/v1/plans/route");
  plan: typeof import("@/app/api/partner/v1/plans/[id]/route");
  vec: typeof import("@/app/api/partner/v1/plans/[id]/vector/route");
  lim: typeof import("@/app/api/partner/v1/limit/route");
  trialView: typeof import("@/app/api/trial/[id]/route");
  trialResult: typeof import("@/app/api/trial/[id]/result/route");
  trialPulse: typeof import("@/app/api/trial/[id]/pulse/route");
  tour: typeof import("@/app/try/[id]/tour/[[...path]]/route");
  upload: typeof import("@/app/api/trial/route");
  uploads: typeof import("@/lib/partner-api/uploads");
  proba: typeof import("@/app/api/partner/v1/proba/route");
  ping: typeof import("@/app/api/partner/v1/ping/route");
  wh: typeof import("@/lib/partner-api/webhook");
  prepo: typeof import("@/lib/partner-api/repo");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let ip = 0;

async function partner(id: string, test = 10, extra: { stopped?: boolean; speed?: string } = {}): Promise<string> {
  await pg`insert into partners (id, name, speed, stopped) values (${id}, ${id}, ${extra.speed ?? "online"}, ${extra.stopped ?? false})`;
  const k = L.keys.newApiKey("test");
  await pg`insert into partner_keys (key_hash, partner_id, scopes) values (${k.hash}, ${id}, ${["api"]})`;
  if (test > 0) await L.limit.topup(id, "test", test);
  return k.key;
}

function post(key: string | null, ref: string | null, bytes = png(2048), listing?: string, office?: string): Promise<Response> {
  const fd = new FormData();
  if (ref !== null) fd.append("externalRef", ref);
  if (listing) fd.append("listing", listing);
  if (office !== undefined) fd.append("office", office);
  fd.append("file", new Blob([new Uint8Array(bytes)]), "plan.png");
  const headers: Record<string, string> = { "x-forwarded-for": `10.1.${Math.floor(++ip / 200)}.${ip % 200}` };
  if (key) headers.authorization = `Bearer ${key}`;
  return L.plans.POST(new Request("http://app/api/partner/v1/plans", { method: "POST", body: fd, headers }));
}
const get = (key: string, id: string) => L.plan.GET(new Request("http://app/x", { headers: { authorization: `Bearer ${key}` } }), { params: Promise.resolve({ id }) });
const limit = async (key: string) => (await (await L.lim.GET(new Request("http://app/x", { headers: { authorization: `Bearer ${key}` } }))).json()) as
  { mode: string; remaining: number; total: number; reserved: number; nextExpiry: { at: string; qty: number } | null };
const ledger = (jobId: string) => pg`select kind, qty from partner_limit_ledger where job_id = ${jobId} order by id`;

describe.skipIf(!URL)("API партнёров v1 (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.PARTNER_API = "1";                                                   // общий выключатель (по умолчанию выкл, TG 4910)
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) {
        await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
      }
    });
    L = {
      keys: await import("@/lib/partner-api/keys"),
      limit: await import("@/lib/partner-api/limit"),
      repo: await import("@/lib/trial/repo-worker"),
      create: await import("@/lib/trial/repo-create"),
      plans: await import("@/app/api/partner/v1/plans/route"),
      plan: await import("@/app/api/partner/v1/plans/[id]/route"),
      vec: await import("@/app/api/partner/v1/plans/[id]/vector/route"),
      lim: await import("@/app/api/partner/v1/limit/route"),
      trialView: await import("@/app/api/trial/[id]/route"),
      trialResult: await import("@/app/api/trial/[id]/result/route"),
      trialPulse: await import("@/app/api/trial/[id]/pulse/route"),
      tour: await import("@/app/try/[id]/tour/[[...path]]/route"),
      upload: await import("@/app/api/trial/route"),
      uploads: await import("@/lib/partner-api/uploads"),
      proba: await import("@/app/api/partner/v1/proba/route"),
      ping: await import("@/app/api/partner/v1/ping/route"),
      wh: await import("@/lib/partner-api/webhook"),
      prepo: await import("@/lib/partner-api/repo"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  beforeEach(async () => {
    await pg`delete from partner_webhook_outbox`;
    await pg`delete from partner_limit_ledger`;
    await pg`delete from trial_jobs`;
    await pg`delete from partner_keys where 'api' = any(scopes)`;
    await pg`delete from partners`;
    await pg`delete from rate_limits where key like 'partner-api%'`;
    await pg`delete from rate_limits where key like 'trial:ip%:10.9.9.%'`;                  // загрузки людей с постоянных адресов тестов (10 в час)
    await fs.rm(DIR, { recursive: true, force: true });
    await fs.mkdir(DIR, { recursive: true });
    delete process.env.PARTNER_QUEUE_MAX;
    delete process.env.PARTNER_QUEUE_PER_PARTNER;
  });

  afterAll(async () => {
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true });
    delete process.env.DATABASE_URL;
    delete process.env.PARTNER_API;
  });

  it("ключ: нет / чужого вида / отозван / без права api / партнёр остановлен → 401 (остановленный — 403 company_stopped, Р2); задание не создаётся, файл не остаётся", async () => {
    const key = await partner("p-one");
    const msg = async (r: Response) => ((await r.json()) as { error: string; message: string });
    const NEED = "нужен ключ API: заголовок Authorization: Bearer <ключ>";
    expect((await post(null, "r1")).status).toBe(401);
    expect(await msg(await post("rl_test_" + "x".repeat(43), "r1"))).toEqual({ error: "unauthorized", message: NEED });   // выдуманный ключ — как прежде
    const report = L.keys.newApiKey("live");
    await pg`insert into partner_keys (key_hash, partner_id) values (${report.hash}, 'p-one')`;    // старый ключ отчёта: scopes = {report}
    expect((await post(report.key, "r1")).status).toBe(401);
    await pg`update partners set stopped = true where id = 'p-one'`;
    const stp = await post(key, "r1");
    expect(stp.status).toBe(403);                                                                    // Р2 (директор 28.12): ключ верный, компания остановлена — отказ изменению, не «не вошёл»
    expect((await msg(stp)).error).toBe("company_stopped");
    await pg`update partners set stopped = false where id = 'p-one'`;
    await pg`update partner_keys set active = false where partner_id = 'p-one'`;
    const r = await post(key, "r1");
    expect(r.status).toBe(401);
    expect(r.headers.get("www-authenticate")).toBe("Bearer");
    expect(await msg(r)).toEqual({ error: "unauthorized", message: PARTNER_API_KEY_REVOKED_MESSAGE });   // Z130 r8: отозван — свой текст, код тот же
    expect(PARTNER_API_KEY_REVOKED_MESSAGE).toMatch(/^ключ отозван/);                                     // слова владельца — сама фраза, не только константа
    expect((await L.lim.GET(new Request("http://app/x", { headers: { authorization: `Bearer ${key}` } }))).status).toBe(401);   // и на /limit
    expect(await msg(await post("rl_live_" + "z".repeat(43), "r1"))).toEqual({ error: "unauthorized", message: NEED });          // чужого ключа в базе нет — не «отозван»
    expect((await pg`select count(*)::int as n from trial_jobs`)[0]!.n).toBe(0);
    expect(await fs.readdir(DIR)).toEqual([]);
  });

  it("приём: 201, резерв −1 в журнале, задание помечено партнёром и режимом; страница /try задания закрыта ключом; согласие и текст не нужны", async () => {
    const key = await partner("p-one", 10, { speed: "queue" });
    const r = await post(key, "ad-1");
    expect(r.status).toBe(201);
    expect(r.headers.get("cache-control")).toBe("no-store");
    const b = (await r.json()) as { id: string; externalRef: string; status: string; remaining: number };
    expect(b).toMatchObject({ externalRef: "ad-1", status: "queued", remaining: 9 });
    const [j] = await pg`select partner_id, partner_ref, partner_speed, edit_key_hash, by_machine, input_path from trial_jobs where id = ${b.id}`;
    expect(j).toMatchObject({ partner_id: "p-one", partner_ref: "ad-1", partner_speed: "queue", by_machine: false });
    expect(j!.edit_key_hash).toMatch(/^[0-9a-f]{64}$/);
    expect(await fs.readdir(DIR)).toEqual([j!.input_path]);
    expect(await ledger(b.id)).toEqual([{ kind: "reserve", qty: -1 }]);
    expect(await limit(key)).toEqual({ mode: "test", remaining: 9, total: 10, reserved: 1, nextExpiry: { at: expect.stringMatching(/Z$/), qty: 9 } });   // срок пакета 12 мес — ближайшее сгорание
  });

  it("приём: ошибки файла — закрытый список с фразой (как прочие ошибки v1), задания и резерва нет", async () => {
    const key = await partner("p-up", 5);
    const fail = async (r: Response) => [r.status, (await r.json()) as { error: string; message?: string }] as const;
    const txt = await fail(await post(key, "up-1", Buffer.from("это не картинка, а текст ".repeat(20))));
    expect(txt).toEqual([415, { error: "unsupported_type", message: "файл — JPEG, PNG, WebP, PDF или HEIC/HEIF (фото с iPhone)" }]);
    const raw = await fail(await L.plans.POST(new Request("http://app/api/partner/v1/plans", {
      method: "POST", body: "{}", headers: { authorization: `Bearer ${key}`, "content-type": "application/json", "x-forwarded-for": "10.1.250.1" } })));
    expect(raw).toEqual([415, { error: "multipart_required", message: "нужен multipart/form-data: поля file и externalRef" }]);
    const fd = new FormData();
    fd.append("externalRef", "up-2");
    const nofile = await fail(await L.plans.POST(new Request("http://app/api/partner/v1/plans", {
      method: "POST", body: fd, headers: { authorization: `Bearer ${key}`, "x-forwarded-for": "10.1.250.2" } })));
    expect(nofile[0]).toBe(400);
    expect(nofile[1].message).toBeTruthy();
    expect((await pg`select count(*)::int as n from trial_jobs`)[0]!.n).toBe(0);
    expect(await limit(key)).toMatchObject({ remaining: 5, reserved: 0 });
  });

  it("Z134: фото с iPhone (HEIC/HEIF) принимается по содержимому и хранится как JPEG; обрезанный HEIC — 415 heic_unreadable без задания и без резерва", async () => {
    const heic = readFileSync(path.join(process.cwd(), "tests/fixtures/heic-zpug-3.heic"));
    const key = await partner("p-heic", 5);
    const fd = new FormData();                                                         // имя и тип от клиента — как у снимка из почты: .JPG и image/jpeg
    fd.append("externalRef", "heic-1");
    fd.append("file", new Blob([new Uint8Array(heic)], { type: "image/jpeg" }), "IMG_0001.JPG");
    const r = await L.plans.POST(new Request("http://app/api/partner/v1/plans", { method: "POST", body: fd, headers: { authorization: `Bearer ${key}`, "x-forwarded-for": "10.1.251.1" } }));
    expect(r.status).toBe(201);
    const { id } = (await r.json()) as { id: string };
    const [j] = await pg`select input_path, input_bytes, input_mime from trial_jobs where id = ${id}`;
    const stored = await fs.readFile(path.join(DIR, j!.input_path as string));
    expect([j!.input_mime, stored[0], stored[1], stored[2], Number(j!.input_bytes) === stored.length, stored.length < heic.length]).toEqual(["image/jpeg", 0xff, 0xd8, 0xff, true, true]);
    const bad = await post(key, "heic-2", heic.subarray(0, 600));
    expect([bad.status, ((await bad.json()) as { error: string }).error]).toEqual([415, "heic_unreadable"]);
    expect((await pg`select count(*)::int as n from trial_jobs where partner_ref = 'heic-2'`)[0]!.n).toBe(0);
    expect(await limit(key)).toMatchObject({ remaining: 4, reserved: 1 });
  });

  it("повтор того же номера с тем же файлом — тот же заказ (200), второго резерва нет; другой файл с тем же номером — 422", async () => {
    const key = await partner("p-one");
    const a = (await (await post(key, "same")).json()) as { id: string };
    const again = await post(key, "same");
    expect(again.status).toBe(200);
    expect(((await again.json()) as { id: string }).id).toBe(a.id);
    const other = await post(key, "same", png(4096));
    expect(other.status).toBe(422);
    expect(((await other.json()) as { error: string }).error).toBe("ref_conflict");
    expect((await pg`select count(*)::int as n from trial_jobs`)[0]!.n).toBe(1);
    expect((await limit(key)).remaining).toBe(9);
    expect((await fs.readdir(DIR)).length).toBe(1);                 // отказанные `.part` удалены
    expect((await post(key, "bad ref!")).status).toBe(400);
    expect((await post(key, null)).status).toBe(400);
  });

  it("лимит: два одновременных запроса на последнюю генерацию → одно задание и один 402; повтор принятого номера проходит и при нуле", async () => {
    const key = await partner("p-one", 1);
    const [a, b] = await Promise.all([post(key, "x1", png(2048)), post(key, "x2", png(3000))]);
    expect([a.status, b.status].sort()).toEqual([201, 402]);
    const lost = a.status === 402 ? a : b;
    expect(await lost.json()).toEqual({ error: "limit_exhausted", message: "лимит истёк", buyerUrl: expect.stringMatching(/^https?:\/\/[^/]+\/try\/later\?p=p-one$/) });   // адрес страницы для покупателя (шаг 7 ЛК)
    expect((await pg`select count(*)::int as n from trial_jobs`)[0]!.n).toBe(1);
    expect(await limit(key)).toMatchObject({ remaining: 0, reserved: 1 });
    const won = a.status === 201 ? "x1" : "x2";
    expect((await post(key, won, won === "x1" ? png(2048) : png(3000))).status).toBe(200);
    // нуль не закрывает принятое: статус уже принятой планировки отдаётся как обычно (закрыты только новые), страница покупателя называет партнёра по id из buyerUrl
    const accepted = (await pg`select id from trial_jobs where partner_ref = ${won}`)[0]!.id as string;
    expect((await get(key, accepted)).status).toBe(200);
    const { buyerNameOf } = await import("@/lib/partner-api/buyer-name");
    expect(await buyerNameOf("p-one")).toBe("p-one");
    expect(await buyerNameOf("net-takogo")).toBeNull();
  });

  it("резерв держит строку партнёра до конца транзакции: вторая на последнюю генерацию ждёт и получает «лимит истёк» (точная гонка)", async () => {
    await partner("p-one", 1);
    const { PgDialect } = await import("drizzle-orm/pg-core");
    const dialect = new PgDialect();
    // та же функция `reserve`, что у ручки, — на своём соединении теста, чтобы держать транзакцию открытой
    const ex = (tx: TransactionSql) => ({ execute: async (s: SQL) => {
      const c = dialect.sqlToQuery(s);
      return tx.unsafe(c.sql, c.params as never[]);
    } }) as unknown as Parameters<typeof L.limit.reserve>[0];
    let release!: () => void;
    const hold = new Promise<void>((r) => { release = r; });
    let reservedA!: (v: unknown) => void;
    const aReserved = new Promise((r) => { reservedA = r; });
    const a = pg.begin(async (tx) => {
      const r = await L.limit.reserve(ex(tx), "p-one", "job-a");
      reservedA(r);
      await hold;
      return r;
    });
    expect(await aReserved).toMatchObject({ ok: true, remaining: 0 });
    let bDone = false;
    const b = pg.begin((tx) => L.limit.reserve(ex(tx), "p-one", "job-b")).finally(() => { bDone = true; });
    try {
      await new Promise((r) => setTimeout(r, 400));
      expect(bDone).toBe(false);                                                             // (−) без `for update` B прошёл бы сразу
    } finally {
      release();
    }
    await a;
    expect(await b).toEqual({ ok: false, error: "limit_exhausted" });
    expect((await pg`select count(*)::int as n from partner_limit_ledger where kind = 'reserve'`)[0]!.n).toBe(1);
  });

  it("публичные ручки /try и тур по номеру задания партнёра — 404 (наружу только /api/partner/v1); задание человека открыто как было", async () => {
    const key = await partner("p-one");
    const { id } = (await (await post(key, "hidden")).json()) as { id: string };
    const fd = new FormData();
    fd.append("listing", "2-комн. квартира 54 м²");
    fd.append("consent", "yes");
    fd.append("file", new Blob([new Uint8Array(png(5000))]), "plan.png");
    const up = await L.upload.POST(new Request("http://app/api/trial", { method: "POST", body: fd, headers: { "x-forwarded-for": "10.9.9.9" } }));
    expect(up.status).toBe(201);
    const human = ((await up.json()) as { id: string }).id;
    const ctx = (i: string) => ({ params: Promise.resolve({ id: i }) });
    const r = (u: string) => new Request(u);
    expect((await L.trialView.GET(r("http://app/x"), ctx(id))).status).toBe(404);
    expect((await L.trialResult.GET(r("http://app/x"), ctx(id))).status).toBe(404);
    expect((await L.trialPulse.POST(new Request("http://app/x", { method: "POST", body: "{}" }), ctx(id))).status).toBe(404);
    expect((await L.tour.GET(r(`http://app/try/${id}/tour/`), { params: Promise.resolve({ id, path: [] }) })).status).toBe(404);
    expect((await L.trialView.GET(r("http://app/x"), ctx(human))).status).toBe(200);       // (+) контроль: человек /try — как было
    expect((await get(key, id)).status).toBe(200);
  });

  it("тур в API (договор п. 1.2): у готового задания в статусе есть tourUrl и тур по нему открыт без ключа; не готово / снято / срок вышел — tourUrl null и тур 404; остановка партнёра тур не закрывает; прочие ручки /try закрыты", async () => {
    const key = await partner("p-one");
    const { id } = (await (await post(key, "tour-1")).json()) as { id: string };
    const ctx = (i: string) => ({ params: Promise.resolve({ id: i }) });
    // «shut» — отказ ворот маршрута: страница «Эта ссылка больше не действует» (Z177-n40; раньше — сырой JSON not_found), ОДНА и та же, что у несуществующего номера;
    // «open» — страница дошла до выдачи тура (у теста нет опубликованных данных, поэтому её ответ может быть 404 «ещё не готово»)
    const page = async (i: string) => { const r = await L.tour.GET(new Request(`http://app/try/${i}/tour?quiz=1`), { params: Promise.resolve({ id: i, path: [] }) }); return { status: r.status, type: r.headers.get("content-type"), text: await r.text() }; };
    const gone = await page("NoSuchTourNoSuchTour00");
    expect(gone).toMatchObject({ status: 404, type: "text/html; charset=utf-8" });
    expect(gone.text).toContain("Эта ссылка больше не действует");
    const tour = async (): Promise<"shut" | "open"> => { const t = await page(id); if (t.text.includes("Ссылка не активирована")) return "shut";
      if (t.text.includes('data-stub="gone"')) { expect(t).toEqual(gone); return "shut"; } return "open"; };
    const view = async () => (await (await get(key, id)).json()) as { status: string; tourUrl: string | null };
    expect(await view()).toMatchObject({ status: "queued", tourUrl: null });                // принято, но не готово
    expect(await tour()).toBe("shut");
    await pg`update trial_jobs set status = 'done', finished_at = now(), result_expires_at = now() + interval '365 days' where id = ${id}`;
    const ready = await view();
    expect(ready).toMatchObject({ status: "ready", tourUrl: `https://rem-lab.online/try/${id}/tour?quiz=1` });
    expect(await tour()).toBe("open");
    for (const host of ["api.rem-lab.online", "remont-lab.online"]) {                          // запрос пришёл через api. или через зеркало — ссылка всё равно на основное имя
      const via = await L.plan.GET(new Request("http://app/x", { headers: { authorization: `Bearer ${key}`, "x-forwarded-host": host } }), ctx(id));
      expect(((await via.json()) as { tourUrl: string }).tourUrl, host).toBe(`https://rem-lab.online/try/${id}/tour?quiz=1`);
    }
    expect((await L.trialView.GET(new Request("http://app/x"), ctx(id))).status).toBe(404);   // остальной /try партнёра закрыт и у готового
    expect((await L.trialResult.GET(new Request("http://app/x"), ctx(id))).status).toBe(404);
    await pg`update partners set stopped = true where id = 'p-one'`;                         // остановка: тур остаётся до конца срока (директор 25.12)
    expect(await tour()).toBe("open");
    expect((await view()).tourUrl).toContain(`/try/${id}/tour`);                             // стык с Z134-дизайн: остановленный партнёр читает статус (`readStopped`) — и ссылка у него есть
    await pg`update partners set stopped = false where id = 'p-one'`;
    await pg`update trial_jobs set partner_revoked_at = now() where id = ${id}`;             // партнёр снял публикацию
    expect((await view()).tourUrl).toBeNull();
    expect(await tour()).toBe("shut");
    await pg`update trial_jobs set partner_revoked_at = null, result_expires_at = now() - interval '1 minute' where id = ${id}`;   // срок вышел
    expect((await view()).tourUrl).toBeNull();
    expect(await tour()).toBe("shut");
    // ворота покупателя (`buyer-gate`): у задания партнёра ключа агента нет — покупателю не «ссылка не активирована»; у задания человека без подтверждения — по-прежнему закрыто
    const gate = await import("@/lib/trial/buyer-gate");
    const g = { access: gate.tourAccess, creds: { urlKey: null, cookieKey: null, worker: false } };
    expect((await gate.tourAccess(id))?.keyHash).toBeNull();
    expect(await gate.gateCheck(g, id, true)).toEqual({ open: true, pass: null });
    await pg`update trial_jobs set partner_id = null where id = ${id}`;                    // (+) контроль: то же задание как «человека» — ключ есть, не подтверждено → закрыто
    expect((await gate.tourAccess(id))?.keyHash).not.toBeNull();
    expect((await gate.gateCheck(g, id, true)).open).toBe(false);
  });

  it("изоляция: чужое задание и несуществующее — одинаково 404; лимит — только свой", async () => {
    const k1 = await partner("p-one");
    const k2 = await partner("p-two", 3);
    const { id } = (await (await post(k1, "mine")).json()) as { id: string };
    expect((await get(k1, id)).status).toBe(200);
    const foreign = await get(k2, id);
    expect(foreign.status).toBe(404);
    expect(await foreign.json()).toEqual({ error: "not_found", message: "нет такой планировки" });
    expect((await get(k2, "../../etc/passwd")).status).toBe(404);
    expect((await limit(k2)).remaining).toBe(3);
  });

  it("итог задания: получилось — charge (списано); «не план» — refund, лимит вернулся; повтор расчёта не двоит; ошибка наружу — из закрытого списка", async () => {
    const key = await partner("p-one", 5);
    const { id: okId } = (await (await post(key, "ok")).json()) as { id: string };
    const { id: npId } = (await (await post(key, "np", png(3000))).json()) as { id: string };
    const take = async (id: string) => {
      for (;;) {
        const c = await L.repo.claim("papi-w", "partner");
        if (!c) throw new Error("нет задания");
        if (c.id === id) return c;
        await L.repo.failJob({ id: c.id, attempt: c.attempt, leaseToken: c.leaseToken, code: "waiting_capacity", retryable: true, retryAfterSec: 600 });
      }
    };
    const a = await take(okId);
    expect(await L.repo.acceptResult({ id: a.id, attempt: a.attempt, leaseToken: a.leaseToken, furniture: true }, JSON.stringify({ version: 1 }), "f".repeat(64))).toBe("ok");
    expect(await ledger(okId)).toEqual([{ kind: "reserve", qty: -1 }, { kind: "charge", qty: 0 }]);
    await pg`update trial_jobs set next_run_at = now() where id = ${npId}`;
    const n = await take(npId);
    expect(await L.repo.failJob({ id: n.id, attempt: n.attempt, leaseToken: n.leaseToken, code: "not_plan", retryable: false, detail: "Gemini: plan=no, kind=room_photo" })).toBe("failed");
    expect(await ledger(npId)).toEqual([{ kind: "reserve", qty: -1 }, { kind: "refund", qty: 1 }]);
    expect(await limit(key)).toEqual({ mode: "test", remaining: 4, total: 5, reserved: 0, nextExpiry: { at: expect.stringMatching(/Z$/), qty: 4 } });   // 5 − 1 списано; «не план» не списан
    expect(await L.limit.settleAll()).toBe(0);                                              // всё уже рассчитано — второй раз ничего
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values ('p-one', 'refund', 1, ${okId}) on conflict do nothing`;
    expect((await ledger(okId)).length).toBe(2);                                           // (−) второй расчёт того же задания отброшен индексом
    const v = (await (await get(key, npId)).json()) as Record<string, unknown>;
    expect(v).toEqual({ id: npId, externalRef: "np", status: "failed", error: "not_plan", tourUrl: null, furniture: null, createdAt: expect.any(String),
      startedAt: expect.any(String), finishedAt: expect.any(String), expiresAt: expect.any(String) });
    expect(new Date(String(v.startedAt)).getTime()).toBeGreaterThanOrEqual(new Date(String(v.createdAt)).getTime());   // Z177-q17: время взятия в работу не раньше создания
    expect(JSON.stringify(v)).not.toContain("Gemini");
    expect(((await (await get(key, okId)).json()) as { status: string }).status).toBe("ready");
    await pg`update trial_jobs set error_code = 'vlm_error' where id = ${npId}`;                // наш сбой — партнёру одним кодом internal (директор 23.12)
    expect(((await (await get(key, npId)).json()) as { error: string }).error).toBe("internal");
  });

  it("Z152: тур без мебели (воркер сдал furniture:false) — задание done, партнёр получает plan.ready и tourUrl, а планировка ВОЗВРАЩАЕТСЯ (refund); догоняющий расчёт решает так же", async () => {
    const key = await partner("p-nofurn", 5);
    const mk = async (ref: string) => {
      const { id } = (await (await post(key, ref)).json()) as { id: string };
      for (;;) {
        const c = await L.repo.claim("papi-w", "partner");
        if (!c) throw new Error("нет задания");
        if (c.id === id) return c;
        await L.repo.failJob({ id: c.id, attempt: c.attempt, leaseToken: c.leaseToken, code: "waiting_capacity", retryable: true, retryAfterSec: 600 });
      }
    };
    const a = await mk("nofurn");
    const lease = { id: a.id, attempt: a.attempt, leaseToken: a.leaseToken };
    expect(await L.repo.acceptResult({ ...lease, furniture: false }, JSON.stringify({ version: 1 }), "a".repeat(64))).toBe("ok");
    expect(await ledger(a.id)).toEqual([{ kind: "reserve", qty: -1 }, { kind: "refund", qty: 1 }]);        // не charge: мебель не вышла — планировка не списана
    expect((await limit(key)).remaining).toBe(5);
    const v = (await (await get(key, a.id)).json()) as { status: string; error: unknown; furniture: unknown };
    expect(v.status).toBe("ready");                                                                       // тур есть: для партнёра это «готово», не «ошибка»
    expect(v.error).toBeNull();
    expect(v.furniture).toBe(false);                                                                       // Z152-n2: партнёр видит, что тур пустой и планировка возвращена
    const ev = await pg`select type, payload from partner_webhook_outbox where job_id = ${a.id}`;
    expect(ev.map((r) => r.type)).toEqual(["plan.ready"]);
    expect(ev[0]!.payload).toEqual({ planId: a.id, externalRef: "nofurn", status: "ready", furniture: false });   // без `reason`: ошибки нет; furniture — Z152-n2
    expect(await L.repo.acceptResult({ ...lease, furniture: false }, JSON.stringify({ version: 1 }), "a".repeat(64))).toBe("again");   // повтор — без второго расчёта
    expect((await ledger(a.id)).length).toBe(2);
    // догоняющий расчёт (первый не дошёл) читает метку из базы и возвращает так же, а не списывает
    await pg`delete from partner_limit_ledger where job_id = ${a.id} and kind = 'refund'`;
    await pg`delete from partner_webhook_outbox where job_id = ${a.id}`;
    expect(await L.limit.settleAll()).toBe(1);
    expect(await ledger(a.id)).toEqual([{ kind: "reserve", qty: -1 }, { kind: "refund", qty: 1 }]);
    // мебель вышла (furniture:true) — единственный случай списания (Z152-n1)
    const b = await mk("withfurn");
    expect(await L.repo.acceptResult({ id: b.id, attempt: b.attempt, leaseToken: b.leaseToken, furniture: true }, JSON.stringify({ version: 1 }), "b".repeat(64))).toBe("ok");
    expect(await ledger(b.id)).toEqual([{ kind: "reserve", qty: -1 }, { kind: "charge", qty: 0 }]);
    expect((await limit(key)).remaining).toBe(4);
    expect((await pg`select error_code from trial_jobs where id = ${b.id}`)[0]!.error_code).toBe("furniture");   // отметка «мебель есть» (Z152-n2); расчёт её не читает
    expect(((await (await get(key, b.id)).json()) as { furniture: unknown }).furniture).toBe(true);
    expect((await pg`select payload from partner_webhook_outbox where job_id = ${b.id}`)[0]!.payload).toEqual({ planId: b.id, externalRef: "withfurn", status: "ready", furniture: true });
    // воркер без отметки (мебель партнёру выключена, старый воркер): мебель не подтверждена — null в ответе и ВОЗВРАТ (Z152-n1, было charge)
    const c = await mk("nomark");
    expect(await L.repo.acceptResult({ id: c.id, attempt: c.attempt, leaseToken: c.leaseToken }, JSON.stringify({ version: 1 }), "c".repeat(64))).toBe("ok");
    expect(await ledger(c.id)).toEqual([{ kind: "reserve", qty: -1 }, { kind: "refund", qty: 1 }]);
    expect((await limit(key)).remaining).toBe(4);                                                         // остаток после b, nomark не списан
    expect(await L.repo.acceptResult({ id: c.id, attempt: c.attempt, leaseToken: c.leaseToken }, JSON.stringify({ version: 1 }), "c".repeat(64))).toBe("again");
    expect(await L.limit.settleAll()).toBe(0);                                                            // повтор и догоняющий расчёт баланс не меняют
    expect((await limit(key)).remaining).toBe(4);
    expect((await ledger(c.id)).length).toBe(2);
    expect(((await (await get(key, c.id)).json()) as { furniture: unknown }).furniture).toBeNull();
    expect((await pg`select payload from partner_webhook_outbox where job_id = ${c.id}`)[0]!.payload).toEqual({ planId: c.id, externalRef: "nomark", status: "ready", furniture: null });
    // не готово — null
    const d = (await (await post(key, "queued-one")).json()) as { id: string };
    expect(((await (await get(key, d.id)).json()) as { furniture: unknown }).furniture).toBeNull();
  });

  it("воркер: claim несёт `partner`; таблицу комнат партнёра система проводит сама — и когда квартиру выбрал бы человек", async () => {
    const key = await partner("p-one");
    const { id } = (await (await post(key, "k1")).json()) as { id: string };
    const c = await L.repo.claim("papi-w", "partner");
    expect(c).toMatchObject({ id, partner: true, byMachine: false });
    const cl = { v: 3.2, yellow: false, why: null, src: "plan" };
    const ekran = (apt: number) => ({
      v: 1, title: ["Вот что удалось найти на плане."], cols: ["Комната", "Длина", "Ширина", "Площадь"], note: null, empty: null,
      rows: [{ n: 0, name: "Кухня", outside: false, cells: { dlina: cl, shirina: cl, ploshchad: cl }, apt }],
      total: { name: "Общая площадь", cell: cl, living: null }, asks: [], apartments: 2, manyApts: true,
    });
    const doc = { ...ekran(2), sajt: null, sverka: null, vyborNuzhen: true, kvartiry: [{ apt: 1, summa: 29.9, doc: ekran(1) }, { apt: 2, summa: 25.5, doc: ekran(2) }] };
    const { acceptWorkerKomnaty } = await import("@/lib/trial/repo-komnaty");
    const { trialKomnatyDoc } = await import("@/contracts/trial");
    expect(await acceptWorkerKomnaty({ id, attempt: c!.attempt, leaseToken: c!.leaseToken }, trialKomnatyDoc.parse(doc))).toEqual({ ok: true });
    const [j] = await pg`select status, komnaty_state from trial_jobs where id = ${id}`;
    expect(j).toEqual({ status: "queued", komnaty_state: "go" });                            // (−) у человека тот же документ ждёт выбора (`wait`)
    const again = await L.repo.claim("papi-w", "partner");
    expect(again).toMatchObject({ id, partner: true, komnaty: { state: "go" } });
  });

  it("две очереди (❓331): воркер /try берёт только людей, воркер партнёров papi-… — только партнёров; имя ⇔ очередь; /try не считает воркер партнёров своим", async () => {
    const key = await partner("p-one");
    const { id: pid } = (await (await post(key, "lane")).json()) as { id: string };   // задание партнёра — раньше человека
    const fd = new FormData();
    fd.append("consent", "yes");
    fd.append("file", new Blob([new Uint8Array(png(5000))]), "plan.png");
    const up = await L.upload.POST(new Request("http://app/api/trial", { method: "POST", body: fd, headers: { "x-forwarded-for": "10.9.9.8" } }));
    expect(up.status).toBe(201);
    const human = ((await up.json()) as { id: string }).id;
    const TOKEN = "w".repeat(40);
    const prevTok = process.env.TRIAL_WORKER_TOKEN;
    process.env.TRIAL_WORKER_TOKEN = TOKEN;
    const { POST: claimR } = await import("@/app/api/trial/worker/claim/route");
    const { jobView } = await import("@/lib/trial/repo-public");
    const jc = async (body: Record<string, unknown>) => {
      const res = await claimR(new Request("http://app/x", { method: "POST", headers: { authorization: `Bearer ${TOKEN}`, "content-type": "application/json" }, body: JSON.stringify(body) }));
      return { status: res.status, body: (await res.json()) as { job?: { id: string } | null; error?: string } };
    };
    const view = async () => (await jobView(human)) as { queueAhead: number | null; workerAlive: boolean };
    await pg`delete from trial_workers`;
    try {
      // выключен — воркеру партнёров «заданий нет», в живые не пишется; место человека считается как на origin/main (задание партнёра впереди)
      delete process.env.PARTNER_API;
      expect(await jc({ workerId: "papi-t", lane: "partner" })).toEqual({ status: 200, body: { ok: true, job: null } });
      expect((await pg`select count(*)::int as n from trial_workers`)[0]!.n).toBe(0);
      expect(await L.repo.claim("papi-t", "partner")).toBeNull();                           // и мимо ручки: очередь партнёров при выкл пуста
      // пересборка взята после того, как задание партнёра встало в очередь; квота 1: выкл — «ждёт загрузка» (как на origin/main), вкл — ждущих людей нет
      await pg`update trial_jobs set status = 'done' where id = ${human}`;
      await pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind, started_at) values ('rb-lane', ${human}, 'rb-lane-0001', '[]', 1, 'furnish', now())`;
      const { rebuildFirst } = await import("@/lib/trial/repo-rebuild-worker");
      expect(await rebuildFirst({ ...process.env, TRIAL_REBUILD_QUOTA: "1" })).toBe(false);
      process.env.PARTNER_API = "1";
      expect(await rebuildFirst({ ...process.env, TRIAL_REBUILD_QUOTA: "1" })).toBe(true);                 // (−) без фильтра — false: пересборки людей ждали бы партнёра
      delete process.env.PARTNER_API;
      await pg`delete from trial_rebuilds where id = 'rb-lane'`;
      await pg`update trial_jobs set status = 'queued' where id = ${human}`;
      expect((await view()).queueAhead).toBe(1);
      process.env.PARTNER_API = "1";
      expect((await view()).queueAhead).toBe(0);                                          // (−) выкл — 1: задание партнёра не в очереди людей
      expect(await jc({ workerId: "papi-t" })).toMatchObject({ status: 400, body: { error: "worker_lane" } });          // имя партнёров без очереди
      expect(await jc({ workerId: "dev-t", lane: "partner" })).toMatchObject({ status: 400, body: { error: "worker_lane" } });
      expect((await jc({ workerId: "papi-t", lane: "partner", paused: true })).body.job).toBeNull();
      expect((await view()).workerAlive).toBe(false);                                     // жив только воркер партнёров — для /try «не на связи»
      expect((await jc({ workerId: "dev-t", paused: true })).body.job).toBeNull();
      expect((await view()).workerAlive).toBe(true);
      expect((await jc({ workerId: "dev-t" })).body.job?.id).toBe(human);                // старшее задание партнёра воркер /try обходит
      expect((await jc({ workerId: "dev-t" })).body.job ?? null).toBeNull();
      expect((await jc({ workerId: "papi-t", lane: "partner" })).body.job?.id).toBe(pid);
      const fd2 = new FormData();
      fd2.append("consent", "yes");
      fd2.append("file", new Blob([new Uint8Array(png(5001))]), "plan.png");
      const up2 = await L.upload.POST(new Request("http://app/api/trial", { method: "POST", body: fd2, headers: { "x-forwarded-for": "10.9.9.7" } }));
      const human2 = ((await up2.json()) as { id: string }).id;
      expect((await jc({ workerId: "papi-t", lane: "partner" })).body.job ?? null).toBeNull();       // (−) без фильтра взял бы задание человека
      expect((await jc({ workerId: "dev-t" })).body.job?.id).toBe(human2);
    } finally {
      process.env.PARTNER_API = "1";
      if (prevTok === undefined) delete process.env.TRIAL_WORKER_TOKEN; else process.env.TRIAL_WORKER_TOKEN = prevTok;
      await pg`delete from trial_workers where id in ('papi-t', 'dev-t')`;
    }
  });

  it("режим партнёра (п. 1–3): начатые первыми, потом online, queue — только когда нет online и ждущих людей; воркер /try — по времени, как было", async () => {
    const kOn = await partner("p-on");
    const kQ = await partner("p-q", 10, { speed: "queue" });
    let hip = 0;
    const human = async () => {
      const fd = new FormData();
      fd.append("consent", "yes");
      fd.append("file", new Blob([new Uint8Array(png(5100 + ++hip))]), "plan.png");
      const up = await L.upload.POST(new Request("http://app/api/trial", { method: "POST", body: fd, headers: { "x-forwarded-for": `10.9.9.${20 + hip}` } }));
      expect(up.status).toBe(201);
      return ((await up.json()) as { id: string }).id;
    };
    const job = async (key: string, ref: string) => ((await (await post(key, ref)).json()) as { id: string }).id;
    const q1 = await job(kQ, "q1");                                                         // самое старое — «очередь»
    const o1 = await job(kOn, "o1");
    const h1 = await human();
    expect((await pg`select partner_speed from trial_jobs where id = ${q1}`)[0]!.partner_speed).toBe("queue");   // режим скопирован при приёме
    const take = (w: string, lane?: "partner") => L.repo.claim(w, lane);
    expect((await take("papi-w", "partner"))?.id).toBe(o1);                                 // (−) по времени взял бы q1
    expect(await take("papi-w", "partner")).toBeNull();                                     // q1 ждёт: человек h1 в очереди — нагрузка
    expect((await take("dev-w"))?.id).toBe(h1);
    const c1 = await take("papi-w", "partner");                                             // людей нет — queue сразу
    expect(c1?.id).toBe(q1);
    // q1 сорвался с повтором (начатое), пришли новое online и человек — начатое идёт первым и при ждущем человеке
    await L.repo.failJob({ id: c1!.id, attempt: c1!.attempt, leaseToken: c1!.leaseToken, code: "vlm_error", retryable: true, retryAfterSec: 600 });
    await pg`update trial_jobs set next_run_at = now() - interval '1 second' where id = ${q1}`;
    const o2 = await job(kOn, "o2");
    const h2 = await human();
    expect((await take("papi-w", "partner"))?.id).toBe(q1);                                 // (−) без п. 1 — o2
    expect((await take("papi-w", "partner"))?.id).toBe(o2);
    expect((await take("dev-w"))?.id).toBe(h2);
    // людей нет: старшее queue и новое online — online первым (п. 2 раньше п. 3), queue следом без ожидания
    const q2 = await job(kQ, "q2");
    const o3 = await job(kOn, "o3");
    expect((await take("papi-w", "partner"))?.id).toBe(o3);                                 // (−) без режима в порядке — q2
    expect((await take("papi-w", "partner"))?.id).toBe(q2);
    // выключен — порядок у воркера /try по времени, без режимов (как на origin/main): queue и online берутся в порядке приёма
    const q3 = await job(kQ, "q3");
    const o4 = await job(kOn, "o4");
    delete process.env.PARTNER_API;
    try {
      expect((await take("dev-w"))?.id).toBe(q3);
      expect((await take("dev-w"))?.id).toBe(o4);
    } finally {
      process.env.PARTNER_API = "1";
    }
  });

  it("выключатель выкл: таблицу комнат задания партнёра ведём как у человека (ждёт выбора квартиры), в claim поля partner нет — как на origin/main", async () => {
    const key = await partner("p-one");
    const { id } = (await (await post(key, "k-off")).json()) as { id: string };
    delete process.env.PARTNER_API;
    try {
      const c = await L.repo.claim("w-papi");
      expect(c!.id).toBe(id);
      expect("partner" in c!).toBe(false);
      const cl = { v: 3.2, yellow: false, why: null, src: "plan" };
      const ekran = (apt: number) => ({
        v: 1, title: ["Вот что удалось найти на плане."], cols: ["Комната", "Длина", "Ширина", "Площадь"], note: null, empty: null,
        rows: [{ n: 0, name: "Кухня", outside: false, cells: { dlina: cl, shirina: cl, ploshchad: cl }, apt }],
        total: { name: "Общая площадь", cell: cl, living: null }, asks: [], apartments: 2, manyApts: true,
      });
      const doc = { ...ekran(2), sajt: null, sverka: null, vyborNuzhen: true, kvartiry: [{ apt: 1, summa: 29.9, doc: ekran(1) }, { apt: 2, summa: 25.5, doc: ekran(2) }] };
      const { acceptWorkerKomnaty } = await import("@/lib/trial/repo-komnaty");
      const { trialKomnatyDoc } = await import("@/contracts/trial");
      expect(await acceptWorkerKomnaty({ id, attempt: c!.attempt, leaseToken: c!.leaseToken }, trialKomnatyDoc.parse(doc))).toEqual({ ok: true });
      expect((await pg`select komnaty_state from trial_jobs where id = ${id}`)[0]!.komnaty_state).toBe("wait");   // (−) включён — «Далее» жмёт система
    } finally {
      process.env.PARTNER_API = "1";
    }
  });

  it("сверка settleAll: задание партнёра завершилось без расчёта (расчёт не дошёл) — рассчитывается; задания людей не трогает", async () => {
    const key = await partner("p-one", 2);
    const { id } = (await (await post(key, "s")).json()) as { id: string };
    await pg`update trial_jobs set status = 'failed', error_code = 'pipeline_error', finished_at = now() where id = ${id}`;
    expect(await L.limit.settleAll()).toBe(1);
    expect(await ledger(id)).toEqual([{ kind: "reserve", qty: -1 }, { kind: "refund", qty: 1 }]);
    expect((await limit(key)).remaining).toBe(2);
    expect((await pg`select count(*)::int as n from partner_limit_ledger where job_id is not null and partner_id <> 'p-one'`)[0]!.n).toBe(0);
  });

  it("выключатель PARTNER_API выкл (по умолчанию, TG 4910): ручки v1 — 404 без записи лимита частоты; правки /try не действуют — допуск, ручки и расчёт как на origin/main; включили — сверка догоняет", async () => {
    const key = await partner("p-one", 5);
    const ids: string[] = [];
    for (const [ref, size] of [["v1", 2048], ["v2", 3000], ["v3", 4000]] as const) ids.push(((await (await post(key, ref, png(size))).json()) as { id: string }).id);
    const [done, np, stale] = ids as [string, string, string];
    const prevQ = process.env.TRIAL_QUEUE_MAX;
    delete process.env.PARTNER_API;
    try {
      const rl = async () => (await pg`select count(*)::int as n from rate_limits where key like 'partner-api%'`)[0]!.n;
      const before = await rl();
      const off = await post(key, "v4", png(5000));
      expect(off.status).toBe(404);
      expect(await off.json()).toEqual({ error: "not_found", message: "нет такой планировки" });
      expect((await get(key, done)).status).toBe(404);
      expect((await L.lim.GET(new Request("http://app/x", { headers: { authorization: `Bearer ${key}` } }))).status).toBe(404);
      expect(await rl()).toBe(before);                                                      // выключено — лимит частоты не пишется
      expect((await pg`select count(*)::int as n from trial_jobs`)[0]!.n).toBe(3);
      process.env.TRIAL_QUEUE_MAX = "3";
      expect(await L.create.admissionPrecheck(process.env)).toBe("busy");                    // как на origin/main: счёт без фильтра партнёров
      const ctx = { params: Promise.resolve({ id: done }) };
      expect((await L.trialView.GET(new Request("http://app/x"), ctx)).status).toBe(200);     // как на origin/main: только вид номера
      const take = async (id: string) => {
        for (;;) {
          const c = await L.repo.claim("w-papi-off");
          if (!c) throw new Error("нет задания");
          if (c.id === id) return c;
          await L.repo.failJob({ id: c.id, attempt: c.attempt, leaseToken: c.leaseToken, code: "waiting_capacity", retryable: true, retryAfterSec: 600 });
        }
      };
      const a = await take(done);
      expect("partner" in a).toBe(false);                                                    // claim — как на origin/main, поля партнёра нет
      expect(await L.repo.acceptResult({ id: a.id, attempt: a.attempt, leaseToken: a.leaseToken, furniture: true }, JSON.stringify({ version: 1 }), "e".repeat(64))).toBe("ok");
      await pg`update trial_jobs set next_run_at = now() where id = ${np}`;
      const n = await take(np);
      expect(await L.repo.failJob({ id: n.id, attempt: n.attempt, leaseToken: n.leaseToken, code: "not_plan", retryable: false })).toBe("failed");
      await pg`update trial_jobs set next_run_at = now() where id = ${stale}`;
      const { db } = await import("@/lib/db");
      const { trialRetention } = await import("@/lib/trial/retention");
      await db().transaction((tx) => trialRetention(tx, new Date(Date.now() + 25 * 3_600_000)));
      expect((await pg`select status from trial_jobs where id = ${stale}`)[0]!.status).toBe("failed");
      for (const id of ids) expect(await ledger(id)).toEqual([{ kind: "reserve", qty: -1 }]);   // (−) расчёта нет: смены статуса как на origin/main
      const outbox = async () => (await pg`select type from partner_webhook_outbox where job_id is not null and type like 'plan.%' order by job_id`).map((r) => r.type);
      expect(await outbox()).toEqual([]);                                                   // (−) и сообщений партнёру (вебхук П2) нет
    } finally {
      process.env.PARTNER_API = "1";
      if (prevQ === undefined) delete process.env.TRIAL_QUEUE_MAX; else process.env.TRIAL_QUEUE_MAX = prevQ;
    }
    expect(await L.limit.settleAll()).toBe(3);                                               // включили — сверка рассчитала все три
    expect(await ledger(done)).toEqual([{ kind: "reserve", qty: -1 }, { kind: "charge", qty: 0 }]);
    expect(await ledger(np)).toEqual([{ kind: "reserve", qty: -1 }, { kind: "refund", qty: 1 }]);
    expect(await ledger(stale)).toEqual([{ kind: "reserve", qty: -1 }, { kind: "refund", qty: 1 }]);
    const ev = await pg`select job_id, type, payload from partner_webhook_outbox where type like 'plan.%'`;   // сверка ставит и сообщения итога
    expect(Object.fromEntries(ev.map((r) => [r.job_id, [r.type, r.payload.reason ?? null]]))).toEqual({
      [done]: ["plan.ready", null], [np]: ["plan.failed", "not_plan"], [stale]: ["plan.failed", "error"] });
    for (const r of ev) {                                                                    // статус в сообщении = статус ручки GET /plans/{id}
      const [j] = await pg`select status from trial_jobs where id = ${r.job_id}`;
      expect([r.job_id, r.payload.status]).toEqual([r.job_id, partnerStatus(j!.status as string)]);
    }
    await pg`update trial_jobs set status = 'expired' where id = ${stale}`;                    // просроченное: в сообщении «expired», как в ручке
    await pg`delete from partner_webhook_outbox where job_id = ${stale}`;
    const { planEventsSql } = await import("@/lib/partner-api/settle");
    const { db: db2 } = await import("@/lib/db");
    const { sql: dsql } = await import("drizzle-orm");
    await db2().execute(planEventsSql(dsql`${stale}`));
    expect((await pg`select payload from partner_webhook_outbox where job_id = ${stale}`)[0]!.payload).toMatchObject({ status: "expired", reason: "expired" });
    expect(await L.limit.settleAll()).toBe(0);
    expect((await pg`select count(*)::int as n from partner_webhook_outbox where type like 'plan.%'`)[0]!.n).toBe(3);   // повтор сверки — без дублей
  });

  it("чертёж (П3): JSON и SVG той же геометрии только своему партнёру и только готовой планировки; формат — json|svg; выкл — 404", async () => {
    const key = await partner("p-one", 5);
    const key2 = await partner("p-two", 5);
    const id = ((await (await post(key, "vec-1")).json()) as { id: string }).id;
    const vec = (k: string, q = "") => L.vec.GET(new Request(`http://app/x${q}`, { headers: { authorization: `Bearer ${k}` } }), { params: Promise.resolve({ id }) });
    expect([(await vec(key)).status, ((await (await vec(key)).json()) as { error: string }).error]).toEqual([409, "not_ready"]);   // в очереди — чертежа нет
    const c = await L.repo.claim("papi-vec", "partner");
    expect(c?.id).toBe(id);
    expect(await L.repo.acceptResult({ id: c!.id, attempt: c!.attempt, leaseToken: c!.leaseToken }, JSON.stringify(vectorFixture()), "f".repeat(64))).toBe("ok");
    const r = await vec(key);
    expect([r.status, r.headers.get("cache-control")]).toEqual([200, "no-store"]);
    const v = (await r.json()) as { planId: string; externalRef: string; vectorVersion: number; units: string; floors: { walls: { a: number[] }[]; rooms: unknown[] }[] };
    expect([v.planId, v.externalRef, v.units, v.floors[0]!.walls.length, v.floors[0]!.rooms.length]).toEqual([id, "vec-1", "mm", 5, 3]);
    expect(v.vectorVersion).toBe((await pg`select result_version from trial_jobs where id = ${id}`)[0]!.result_version);
    const s = await vec(key, "?format=svg");
    expect([s.status, s.headers.get("content-type")]).toEqual([200, "image/svg+xml; charset=utf-8"]);
    const svg = await s.text();
    const w0 = v.floors[0]!.walls[0]!.a;
    expect(svg).toContain(`x1="${w0[0]}" y1="${w0[1]}"`);
    const all = (JSON.stringify(v) + svg).toLowerCase();
    for (const w of SLED) expect(all, w).not.toContain(w.toLowerCase());
    expect((await vec(key, "?format=dxf")).status).toBe(400);
    await pg`update trial_jobs set status = 'cancelled' where id = ${id}`;                     // результат есть, но задание не «готово» — чертежа нет
    expect((await vec(key)).status).toBe(409);
    await pg`update trial_jobs set status = 'done' where id = ${id}`;
    expect((await vec(key2)).status).toBe(404);                                                // чужое — как нет такого
    process.env.PARTNER_API = "";
    try {
      expect((await vec(key)).status).toBe(404);
    } finally {
      process.env.PARTNER_API = "1";
    }
  });

  it("пример программы из инструкции (docs/partner-api-v1/primer.mjs) проходит весь путь по настоящим ручкам: отправка, повтор, ожидание, чертёж, лимит, ошибки", async () => {
    const key = await partner("p-primer", 5);
    const { pathToFileURL } = await import("node:url");
    type Api = {
      sendPlan: (a: { file: Uint8Array; fileName?: string; externalRef: string }) => Promise<{ id: string; status: string; remaining: number | null; repeated: boolean }>;
      getPlan: (id: string) => Promise<{ status: string }>;
      waitPlan: (id: string, o?: { everySec?: number; maxMin?: number }) => Promise<{ status: string; externalRef: string }>;
      getVector: (id: string, f?: string) => Promise<unknown>;
      getLimit: () => Promise<{ mode: string; remaining: number }>;
    };
    type Primer = { client: (o: { base: string; key: string; fetch: typeof fetch; sleep: (ms: number) => Promise<void> }) => Api;
      ApiError: new (...a: unknown[]) => Error & { status: number; code: string } };
    const P = (await import(pathToFileURL(path.join(process.cwd(), "docs/partner-api-v1/primer.mjs")).href)) as Primer;
    const BASE = "https://api.example/api/partner/v1";
    const seen: string[] = [];
    const routeFetch = (async (url: string | URL | Request, init?: RequestInit) => {
      const u = new globalThis.URL(String(url));
      const rest = u.pathname.slice("/api/partner/v1".length);
      seen.push(`${init?.method ?? "GET"} ${rest.replace(/\/plans\/[^/]+/, "/plans/{id}")}`);
      const headers = new Headers(init?.headers);
      headers.set("x-forwarded-for", "10.1.251.7");
      const req = new Request(u, { ...init, headers });
      const m = /^\/plans\/([^/]+)(\/vector)?$/.exec(rest);
      if (rest === "/plans") return L.plans.POST(req);
      if (rest === "/limit") return L.lim.GET(req);
      if (m) return (m[2] ? L.vec : L.plan).GET(req, { params: Promise.resolve({ id: decodeURIComponent(m[1]!) }) });
      return new Response("{}", { status: 404 });
    }) as typeof fetch;
    const sleeps: number[] = [];
    const api = P.client({ base: BASE, key, fetch: routeFetch, sleep: async (ms) => {
      sleeps.push(ms);
      if (sleeps.length === 1) {                                                                // пока «ждём» — воркер сделал планировку
        const c = await L.repo.claim("papi-primer", "partner");
        await L.repo.acceptResult({ id: c!.id, attempt: c!.attempt, leaseToken: c!.leaseToken }, JSON.stringify(vectorFixture()), "e".repeat(64));
      }
    } });
    const file = new Uint8Array(png(3072));
    const a = await api.sendPlan({ file, fileName: "plan.png", externalRef: "primer-1" });
    expect([a.status, a.remaining, a.repeated]).toEqual(["queued", 4, false]);
    const again = await api.sendPlan({ file, fileName: "plan.png", externalRef: "primer-1" });
    expect([again.id, again.repeated]).toEqual([a.id, true]);
    await expect(api.getVector(a.id)).rejects.toMatchObject({ status: 409, code: "not_ready" });
    const done = await api.waitPlan(a.id, { everySec: 1, maxMin: 1 });
    expect([done.status, done.externalRef, sleeps]).toEqual(["ready", "primer-1", [1000]]);
    const v = (await api.getVector(a.id)) as { floors: { walls: unknown[] }[] };
    expect(v.floors[0]!.walls.length).toBe(5);
    expect(String(await api.getVector(a.id, "svg")).startsWith("<svg")).toBe(true);
    expect(await api.getLimit()).toMatchObject({ mode: "test" });
    await expect(api.getPlan("nonexistent0000000000")).rejects.toMatchObject({ status: 404, code: "not_found" });
    await expect(api.sendPlan({ file, externalRef: "плохой номер" })).rejects.toBeInstanceOf(P.ApiError);
    const bad = P.client({ base: BASE, key: "rl_test_" + "x".repeat(43), fetch: routeFetch, sleep: async () => undefined });
    await expect(bad.getLimit()).rejects.toMatchObject({ status: 401, code: "unauthorized" });
    expect([...new Set(seen)].sort()).toEqual(["GET /limit", "GET /plans/{id}", "GET /plans/{id}/vector", "POST /plans"]);
  });

  it("частота на прямом адресе (Z139): рабочий ключ не считается и не упирается в 600 за 10 минут; неверный ключ и запрос без ключа — 600 за 10 минут с адреса, дальше 429 rate_limited с Retry-After", async () => {
    const key = await partner("p-rate", 1);
    const h = (k: string | null, ipx = "10.1.253.9") => ({ "x-forwarded-for": ipx, ...(k ? { authorization: `Bearer ${k}` } : {}) });
    const get = (k: string | null, ipx?: string) => L.lim.GET(new Request("http://app/x", { headers: h(k, ipx) }));
    const bad = `rl_test_${"z".repeat(43)}`;
    expect((await get(key)).status).toBe(200);
    expect((await pg`select count(*)::int as n from rate_limits where key = 'partner-api:ip:10.1.253.9'`)[0]!.n).toBe(0);   // рабочий ключ в счёт адреса не идёт
    await pg`insert into rate_limits (key, window_start, count) values ('partner-api:ip:10.1.253.9', to_timestamp(floor(extract(epoch from now()) / 600) * 600), 600) on conflict (key, window_start) do update set count = 600`;   // окно адреса уже набрано
    expect((await get(key)).status).toBe(200);                                                  // рабочему ключу всё равно проходит
    for (const k of [bad, null]) {
      const r = await get(k);
      expect([r.status, ((await r.json()) as { error: string }).error, Number(r.headers.get("retry-after")) > 0]).toEqual([429, "rate_limited", true]);
    }
    expect((await get(bad, "10.1.253.10")).status).toBe(401);                                  // другой адрес — свой счёт, неверный ключ — 401
  });

  it("порог «за 10 минут» у партнёра (Z139): выключен по умолчанию; админ включил (3) — четвёртый запрос 429, у другого партнёра счёт свой; снял — снова без порога", async () => {
    const key = await partner("p-r10a", 1);
    const other = await partner("p-r10b", 1);
    const get = (k: string) => L.lim.GET(new Request("http://app/x", { headers: { "x-forwarded-for": "10.1.253.20", authorization: `Bearer ${k}` } }));
    for (let i = 0; i < 5; i++) expect((await get(key)).status).toBe(200);                   // порога нет
    await pg`update partners set api_rate10 = 3 where id = 'p-r10a'`;
    await pg`delete from rate_limits where key like 'partner-api:rate10:%'`;
    const codes: number[] = [];
    for (let i = 0; i < 5; i++) codes.push((await get(key)).status);
    expect(codes).toEqual([200, 200, 200, 429, 429]);
    expect((await get(other)).status).toBe(200);                                             // другой партнёр — свой счёт
    await pg`update partners set api_rate10 = null where id = 'p-r10a'`;
    expect((await get(key)).status).toBe(200);
  });

  it("Z130: битый JPEG — 415 file_damaged при приёме: обрыв (нет конца картинки), нет кадра/размеров; задания, файла и резерва нет; целый и с «хвостом» после конца — принят", async () => {
    const jpg = readFileSync(path.join(process.cwd(), "tests/fixtures/partner-strip/meta.jpg"));
    const key = await partner("p-z130-jpg", 5);
    const files = (await fs.readdir(DIR)).sort();
    const sos = jpg.indexOf(Buffer.from([0xff, 0xda]));
    const sof = jpg.indexOf(Buffer.from([0xff, 0xc0]));
    const noEnd = jpg.subarray(0, jpg.length - 2);                                     // всё, кроме конца картинки (FF D9)
    const zero = Buffer.from(jpg);                                                     // размеры кадра обнулены
    zero.writeUInt16BE(0, sof + 5);
    const bad: Array<[string, Buffer]> = [
      ["обрезан на трети", jpg.subarray(0, Math.floor(jpg.length / 3))],
      ["обрезан сразу после заголовка скана", jpg.subarray(0, sos + 20)],
      ["нет конца картинки", noEnd],
      ["высота кадра — 0", zero],
    ];
    expect(sof).toBeGreaterThan(0);
    expect(sos).toBeGreaterThan(sof);
    let n = 0;
    for (const [what, buf] of bad) {
      const r = await post(key, `z130-bad-${n++}`, buf);
      expect([what, r.status, ((await r.json()) as { error: string }).error]).toEqual([what, 415, "file_damaged"]);
    }
    expect((await fs.readdir(DIR)).sort()).toEqual(files);                              // ни .part, ни .strip не осталось
    expect((await pg`select count(*)::int as n from trial_jobs where partner_ref like 'z130-bad-%'`)[0]!.n).toBe(0);
    expect(await limit(key)).toMatchObject({ remaining: 5, reserved: 0 });              // резерва нет: лимит не тронут
    const ok = await post(key, "z130-ok-1", jpg);
    expect(ok.status).toBe(201);
    const tail = await post(key, "z130-ok-2", Buffer.concat([jpg, Buffer.from("хвост после конца картинки")]));   // MPF и пр. — не повод для отказа
    expect(tail.status).toBe(201);
  });

  it("П5а: EXIF и XMP срезаны до хранения (на томе и в базе — очищенный файл); повтор — тот же заказ; не разобрать — 415 file_damaged; у людей /try — как было", async () => {
    const jpg = readFileSync(path.join(process.cwd(), "tests/fixtures/partner-strip/meta.jpg"));
    const leak = /SEKRET|Exif\0\0|xmpmeta/;
    expect(leak.test(jpg.toString("latin1"))).toBe(true);
    const key = await partner("p-strip", 5);
    const r = await post(key, "strip-1", jpg);
    expect(r.status).toBe(201);
    const { id } = (await r.json()) as { id: string };
    const [j] = await pg`select input_path, input_bytes, input_mime from trial_jobs where id = ${id}`;
    const stored = await fs.readFile(path.join(DIR, j!.input_path as string));
    expect(leak.test(stored.toString("latin1"))).toBe(false);
    expect([j!.input_mime, Number(j!.input_bytes), stored.length < jpg.length]).toEqual(["image/jpeg", stored.length, true]);
    expect(stored.subarray(stored.indexOf(Buffer.from([0xff, 0xda]))).equals(jpg.subarray(jpg.indexOf(Buffer.from([0xff, 0xda]))))).toBe(true);
    const again = await post(key, "strip-1", jpg);                                    // отпечаток — по присланному файлу: повтор узнаём
    expect([again.status, ((await again.json()) as { id: string }).id]).toEqual([200, id]);

    const files = (await fs.readdir(DIR)).sort();
    const bad = await post(key, "strip-2", Buffer.from([0xff, 0xd8, 0xff, 0xe1, 0xff, 0xff, 1, 2, 3, 4]));
    expect([bad.status, ((await bad.json()) as { error: string }).error]).toEqual([415, "file_damaged"]);
    expect((await fs.readdir(DIR)).sort()).toEqual(files);                            // ни .part, ни .strip не осталось
    expect((await pg`select count(*)::int as n from trial_jobs where partner_ref = 'strip-2'`)[0]!.n).toBe(0);
    expect(await limit(key)).toMatchObject({ remaining: 4, reserved: 1 });

    const fd = new FormData();                                                        // человек на /try — файл как прислан (срез только у партнёра)
    fd.append("listing", "2-комн. квартира 54 м²");
    fd.append("consent", "yes");
    fd.append("file", new Blob([new Uint8Array(jpg)]), "plan.jpg");
    const up = await L.upload.POST(new Request("http://app/api/trial", { method: "POST", body: fd, headers: { "x-forwarded-for": "10.9.9.6" } }));
    expect(up.status).toBe(201);
    const hid = ((await up.json()) as { id: string }).id;
    const [h] = await pg`select input_path, input_bytes from trial_jobs where id = ${hid}`;
    expect((await fs.readFile(path.join(DIR, h!.input_path as string))).equals(jpg)).toBe(true);
  });

  it("П5: не больше N загрузок партнёра разом (предел партнёра, здесь 2) — лишняя 429 too_many_uploads без задания и резерва; место освобождается и после отказа приёма", async () => {
    const key = await partner("p-two", 5);
    await pg`update partners set api_concurrent = 2 where id = 'p-two'`;
    const other = await partner("p-other", 5);
    const r1 = L.uploads.takeUploadSlot("p-two", 2)!, r2 = L.uploads.takeUploadSlot("p-two", 2)!;   // две загрузки «идут»
    const third = await post(key, "two-3");
    expect(third.status).toBe(429);
    expect(third.headers.get("retry-after")).toBe(String(L.uploads.UPLOAD_RETRY_SEC));
    expect(await third.json()).toEqual({ error: "too_many_uploads", message: "слишком много загрузок этого партнёра разом — дождитесь окончания части из них (Retry-After)" });
    expect((await post(other, "oth-1")).status).toBe(201);                                       // у другого партнёра свои места
    expect((await pg`select count(*)::int as n from trial_jobs where partner_id = 'p-two'`)[0]!.n).toBe(0);
    expect(await limit(key)).toMatchObject({ remaining: 5, reserved: 0 });
    r1();
    expect((await post(key, "two-1")).status).toBe(201);                                         // место освободилось
    expect(L.uploads.uploadsInFlight("p-two")).toBe(1);                                          // своя загрузка своё место вернула
    expect((await post(key, "bad ref!")).status).toBe(400);                                      // отказ приёма — место тоже вернулось
    expect((await post(key, "two-2", Buffer.from("не картинка ".repeat(30)))).status).toBe(415);
    expect(L.uploads.uploadsInFlight("p-two")).toBe(1);
    r2();
    expect(L.uploads.uploadsInFlight("p-two")).toBe(0);
  });

  it("П5: через российский вход (Host ruapi.*, все с адреса входа) партнёр считается по ключу — не в общей корзине посетителей; ключа в счётчиках нет", async () => {
    const key = await partner("p-ru", 3);
    await pg`delete from rate_limits where key like 'ru%'`;
    const viaRu = (k: string) => L.lim.GET(new Request("http://app/x", { headers: { host: "ruapi.rem-lab.online", "x-forwarded-for": "193.187.96.6", authorization: `Bearer ${k}` } }));
    expect((await viaRu(key)).status).toBe(200);
    expect((await pg`select key from rate_limits where key like 'partner-api%' or key like 'ru%'`).map((r) => r.key)).toEqual(["partner-api:rate10:p-ru"]);   // рабочий ключ — только свой счётчик партнёра (Z130 №5), ни адреса, ни ключа, ни корзин посетителей
    const wrong = `rl_test_${"q".repeat(43)}`;
    expect((await viaRu(wrong)).status).toBe(401);                                              // неверный ключ — считаем по ключу, не по корзине посетителей
    const hits = (await pg`select key from rate_limits where key like 'partner-api%' or key like 'ru%'`).map((r) => r.key as string);
    expect(hits.some((k) => k.startsWith("partner-api:key:"))).toBe(true);
    expect(hits.some((k) => k.startsWith("ru-agg:partner-api:"))).toBe(true);
    expect(hits.some((k) => k.includes("ru:none") || k.includes("193.187.96.6"))).toBe(false);
    expect(hits.join(" ")).not.toContain(key.slice(8, 30));
    expect(hits.join(" ")).not.toContain(wrong.slice(8, 30));
    await pg`delete from rate_limits where key like 'ru%'`;
  });

  it("У2: не больше двух проб партнёра разом (GET и POST вместе) — третья 429 too_many_probes; место — до конца тела или обрыва; тело кусками ≤ 64 КБ", async () => {
    const key = await partner("p-pr2", 1);
    const other = await partner("p-pr3", 1);
    const h = (k: string) => ({ authorization: `Bearer ${k}`, "x-forwarded-for": "10.1.253.1" });
    const down = (k = key) => L.proba.GET(new Request("http://app/api/partner/v1/proba?mb=15", { headers: h(k) }));
    const up = () => L.proba.POST(new Request("http://app/api/partner/v1/proba", { method: "POST", body: new Uint8Array(1000),
      headers: { ...h(key), "content-type": "application/octet-stream" } }));
    const r1 = await down(), r2 = await down();                                             // две пробы «идут»: тела ещё не прочитаны
    expect([r1.status, r2.status]).toEqual([200, 200]);
    expect(L.uploads.probasInFlight("p-pr2")).toBe(2);
    for (const third of [await down(), await up()]) {
      expect([third.status, Number(third.headers.get("retry-after")) > 0, await third.json()]).toEqual(
        [429, true, { error: "too_many_probes", message: "уже идут две пробы этого партнёра — дождитесь их конца (Retry-After)" }]);
    }
    expect((await down(other)).status).toBe(200);                                           // у другого партнёра свои места
    expect(L.uploads.uploadsInFlight("p-pr2")).toBe(0);                                     // проба не занимает место загрузки
    const reader = r1.body!.getReader();
    const first = await reader.read();
    expect(first.value!.length).toBeLessThanOrEqual(64 * 1024);                            // кусками, а не 15 МБ разом
    await reader.cancel();                                                                  // обрыв — место освободилось
    expect(L.uploads.probasInFlight("p-pr2")).toBe(1);
    const whole = new Uint8Array(await r2.arrayBuffer());                                   // дочитали — освободилось
    expect(whole.length).toBe(15 * 1024 * 1024);
    expect(L.uploads.probasInFlight("p-pr2")).toBe(0);
    const ok = await up();
    expect([ok.status, L.uploads.probasInFlight("p-pr2")]).toEqual([200, 0]);              // POST отпускает место после ответа
  });

  it("П5: проба связи — 1 и 15 МБ туда и обратно со сверкой отпечатка; mb только 1|15, тело 1 байт…15 МБ; генерации не тратит; выкл — 404", async () => {
    const { createHash, randomBytes } = await import("node:crypto");
    const key = await partner("p-proba", 3);
    const auth = { authorization: `Bearer ${key}`, "x-forwarded-for": "10.1.252.1" };
    const down = (q: string) => L.proba.GET(new Request(`http://app/api/partner/v1/proba${q}`, { headers: auth }));
    const up = (body: Uint8Array | null) => L.proba.POST(new Request("http://app/api/partner/v1/proba", {
      method: "POST", body, headers: { ...auth, "content-type": "application/octet-stream" } }));
    const sha = (b: Uint8Array) => createHash("sha256").update(b).digest("hex");
    for (const mb of [1, 15]) {
      const r = await down(`?mb=${mb}`);
      expect(r.status).toBe(200);
      expect([r.headers.get("content-type"), r.headers.get("cache-control"), r.headers.get("content-length")]).toEqual(["application/octet-stream", "no-store", String(mb * 1024 * 1024)]);
      const b = new Uint8Array(await r.arrayBuffer());
      expect(b.length).toBe(mb * 1024 * 1024);
      expect(sha(b)).toBe(r.headers.get("x-proba-sha256"));
    }
    const a1 = new Uint8Array(await (await down("?mb=1")).arrayBuffer()), a2 = new Uint8Array(await (await down("?mb=1")).arrayBuffer());
    expect(sha(a1)).not.toBe(sha(a2));                                                          // байты случайные: сжатие и кэш пробу не обманут
    for (const q of ["?mb=2", "?mb=0", "?mb=1.5", "?mb=", ""]) expect([q, (await (await down(q)).json() as { error: string }).error]).toEqual([q, "bad_size"]);
    for (const n of [1, 1024 * 1024, 15 * 1024 * 1024]) {
      const body = new Uint8Array(randomBytes(n));
      const r = await up(body);
      expect(r.status).toBe(200);
      expect(await r.json()).toMatchObject({ bytes: n, sha256: sha(body) });
    }
    const big = await up(new Uint8Array(15 * 1024 * 1024 + 1));
    expect([big.status, ((await big.json()) as { error: string }).error]).toEqual([413, "too_large"]);
    const { readProba } = await import("@/lib/partner-api/proba");                            // заявлено больше 15 МБ — отказ до чтения тела
    let pulled = 0;
    const lying = new Request("http://app/x", { method: "POST", headers: { "content-length": String(15 * 1024 * 1024 + 1) },
      body: new ReadableStream({ pull(c) { pulled++; c.enqueue(new Uint8Array(10)); c.close(); } }, { highWaterMark: 0 }), duplex: "half" } as RequestInit);
    expect(await readProba(lying)).toEqual({ ok: false, error: "too_large" });
    expect(pulled).toBe(0);
    const empty = await up(null);
    expect([empty.status, ((await empty.json()) as { error: string }).error]).toEqual([400, "bad_size"]);
    const zero = await up(new Uint8Array(0));
    expect([zero.status, ((await zero.json()) as { error: string }).error]).toEqual([400, "bad_size"]);
    expect((await L.proba.GET(new Request("http://app/x?mb=1", { headers: { "x-forwarded-for": "10.1.252.1" } }))).status).toBe(401);
    expect(await limit(key)).toMatchObject({ remaining: 3, reserved: 0 });                       // генерации не тратит
    expect((await pg`select count(*)::int as n from trial_jobs`)[0]!.n).toBe(0);
    // свой предел — 60 проб в час на партнёра (счётчик partner-api:proba:<партнёр>)
    await pg`update rate_limits set count = 60 where key = 'partner-api:proba:p-proba'`;
    const lim = await down("?mb=1");
    expect([lim.status, ((await lim.json()) as { error: string }).error, Number(lim.headers.get("retry-after")) > 0]).toEqual([429, "rate_limited", true]);
    delete process.env.PARTNER_API;
    try {
      expect((await down("?mb=1")).status).toBe(404);
      expect((await up(new Uint8Array(10))).status).toBe(404);
      expect((await L.ping.POST(new Request("http://app/x", { method: "POST", headers: auth }))).status).toBe(404);
    } finally {
      process.env.PARTNER_API = "1";
    }
  });

  it("П5: ping — пробное сообщение тем же путём (очередь, подпись Standard Webhooks, тип ping); адреса нет — 409; пример программы проходит пробу и ping", async () => {
    const { randomBytes } = await import("node:crypto");
    const { pathToFileURL } = await import("node:url");
    const prevKey = process.env.PARTNER_SECRET_KEY;
    process.env.PARTNER_SECRET_KEY = randomBytes(32).toString("base64");
    try {
      const key = await partner("p-ping", 2);
      const ping = () => L.ping.POST(new Request("http://app/api/partner/v1/ping", { method: "POST", headers: { authorization: `Bearer ${key}`, "x-forwarded-for": "10.1.252.2" } }));
      const no = await ping();
      expect([no.status, await no.json()]).toEqual([409, { error: "no_webhook", message: "адрес для сообщений не задан — задайте его в кабинете: «Подключение сайта» → «Адрес для сообщений»" }]);
      const set = await L.wh.setWebhook("p-ping", "https://hooks.partner.example/remlab");
      expect(set.ok).toBe(true);
      const r = await ping();
      expect(r.status).toBe(202);
      const { eventId, type } = (await r.json()) as { eventId: string; type: string };
      expect([type, /^msg_[0-9a-f]{32}$/.test(eventId)]).toEqual(["ping", true]);
      const calls: { url: string; body: string; headers: Record<string, string> }[] = [];
      const flushed = await L.wh.flushPartnerWebhooks(new Date(Date.now() + 1000), // на секунду позже вставки: next_at базы — микросекунды, Date — миллисекунды (CI 51645140776)
        async (url, body, headers) => {
        calls.push({ url, body, headers });
        return { status: 204 };
      });
      expect(flushed).toMatchObject({ sent: 1, failed: 0 });
      expect(calls.length).toBe(1);
      const P = (await import(pathToFileURL(path.join(process.cwd(), "docs/partner-api-v1/primer.mjs")).href)) as {
        verifyWebhook: (a: { secret: string; headers: Record<string, string>; body: string }) => { id: string; type: string; data: unknown };
        client: (o: { base: string; key: string; fetch: typeof fetch; sleep: (ms: number) => Promise<void> }) => {
          probaDown: (mb: number) => Promise<{ ok: boolean; bytes: number }>; probaUp: (mb: number) => Promise<{ ok: boolean; bytes: number }>;
          ping: () => Promise<{ eventId: string }> };
      };
      const ev = P.verifyWebhook({ secret: (set as { secret: string }).secret, headers: calls[0]!.headers, body: calls[0]!.body });
      expect([ev.id, ev.type, ev.data, calls[0]!.url]).toEqual([eventId, "ping", { ping: true }, "https://hooks.partner.example/remlab"]);
      expect((await pg`select status, mail_status from partner_webhook_outbox where event_id = ${eventId}`)[0]).toEqual({ status: "sent", mail_status: null });
      // пример программы по настоящим ручкам: проба 1 и 15 МБ в обе стороны и ping
      const routeFetch = (async (url: string | URL | Request, init?: RequestInit) => {
        const u = new globalThis.URL(String(url));
        const headers = new Headers(init?.headers);
        headers.set("x-forwarded-for", "10.1.252.3");
        const req = new Request(u, { ...init, headers, ...(init?.body ? { duplex: "half" } : {}) } as RequestInit);
        const rest = u.pathname.slice("/api/partner/v1".length);
        if (rest === "/proba") return (init?.method === "POST" ? L.proba.POST : L.proba.GET)(req);
        if (rest === "/ping") return L.ping.POST(req);
        return new Response("{}", { status: 404 });
      }) as typeof fetch;
      const api = P.client({ base: "https://api.example/api/partner/v1", key, fetch: routeFetch, sleep: async () => undefined });
      for (const mb of [1, 15]) {
        expect(await api.probaDown(mb)).toMatchObject({ ok: true, bytes: mb * 1024 * 1024 });
        expect(await api.probaUp(mb)).toMatchObject({ ok: true, bytes: mb * 1024 * 1024 });
      }
      expect((await api.ping()).eventId).toMatch(/^msg_/);
      await pg`update rate_limits set count = 10 where key = 'partner-api:ping:p-ping'`;
      const many = await ping();
      expect([many.status, ((await many.json()) as { error: string }).error]).toEqual([429, "rate_limited"]);
      // R11/R12: пример программы замечает испорченные байты — в обе стороны («НЕ СОШЛОСЬ», а не «ok»)
      const spoil = (async (url: string | URL | Request, init?: RequestInit) => {
        const r = await routeFetch(url, init);
        if (init?.method === "POST") {
          const j = (await r.json()) as { bytes: number; sha256: string };
          return new Response(JSON.stringify({ ...j, sha256: "0".repeat(64) }), { status: r.status, headers: r.headers });
        }
        const b = new Uint8Array(await r.arrayBuffer());
        b[b.length - 1] = b[b.length - 1]! ^ 1;
        return new Response(b, { status: r.status, headers: r.headers });
      }) as typeof fetch;
      await pg`delete from rate_limits where key = 'partner-api:proba:p-ping'`;
      const bad = P.client({ base: "https://api.example/api/partner/v1", key, fetch: spoil, sleep: async () => undefined });
      expect(await bad.probaDown(1)).toMatchObject({ ok: false, bytes: 1024 * 1024 });
      expect(await bad.probaUp(1)).toMatchObject({ ok: false, bytes: 1024 * 1024 });
      expect(await limit(key)).toMatchObject({ remaining: 2, reserved: 0 });
    } finally {
      if (prevKey === undefined) delete process.env.PARTNER_SECRET_KEY; else process.env.PARTNER_SECRET_KEY = prevKey;
    }
  });

  it("код офиса (Z134): поле office необязательно, запоминается в задании вместе с ключом приёма; не того вида — 400 bad_office, задания и файла нет; без поля — пусто", async () => {
    const key = await partner("p-off", 10);
    const keyHash = L.keys.apiKeyHash(key);
    const a = await post(key, "o1", png(2048), undefined, "tyumen-1");
    expect(a.status).toBe(201);
    const ida = ((await a.json()) as { id: string }).id;
    const b = await post(key, "o2");
    const idb = ((await b.json()) as { id: string }).id;
    const rows = await pg`select id, partner_office as office, partner_key_hash as kh from trial_jobs where id in (${ida}, ${idb})`;
    const by = new Map(rows.map((r) => [r.id as string, r]));
    expect([by.get(ida)!.office, by.get(ida)!.kh]).toEqual(["tyumen-1", keyHash]);
    expect([by.get(idb)!.office, by.get(idb)!.kh]).toEqual([null, keyHash]);
    const before = (await pg`select count(*)::int as n from trial_jobs`)[0]!.n;
    for (const bad of ["Тюмень", "a b", "x".repeat(41), "a/b", "<b>"]) {
      const r = await post(key, `o-${bad.length}`, png(2048), undefined, bad);
      expect([bad, r.status, ((await r.json()) as { error: string }).error]).toEqual([bad, 400, "bad_office"]);
    }
    expect((await pg`select count(*)::int as n from trial_jobs`)[0]!.n).toBe(before);              // отказ — задания нет
    expect((await limit(key)).remaining).toBe(8);                                                    // и планировка не зарезервирована
  });

  it("остановленный партнёр (Z134, договор: готовое хранится 365 дней): статус и чертёж ГОТОВОЙ планировки читаются; лимит читается (200), новый приём — 403 company_stopped (Р2); отозванный ключ — 401", async () => {
    const key = await partner("p-b1", 5);
    const id = ((await (await post(key, "b1")).json()) as { id: string }).id;
    const c = await L.repo.claim("papi-b1", "partner");
    expect(c?.id).toBe(id);
    expect(await L.repo.acceptResult({ id: c!.id, attempt: c!.attempt, leaseToken: c!.leaseToken }, JSON.stringify(vectorFixture()), "f".repeat(64))).toBe("ok");
    await pg`update partners set stopped = true where id = 'p-b1'`;
    const authed = { headers: { authorization: `Bearer ${key}` } };
    const st = await get(key, id);
    expect([st.status, ((await st.json()) as { status: string }).status]).toEqual([200, "ready"]);     // готовое видно до срока
    expect((await L.vec.GET(new Request("http://app/x", authed), { params: Promise.resolve({ id }) })).status).toBe(200);
    expect((await L.vec.GET(new Request("http://app/x?format=svg", authed), { params: Promise.resolve({ id }) })).status).toBe(200);
    expect((await L.lim.GET(new Request("http://app/x", authed))).status).toBe(200);                  // Р2: остановленная читает и остаток; закрыт только новый приём (403 ниже)
    expect((await post(key, "b2")).status).toBe(403);                                                 // Р2: новый приём остановленной — 403 company_stopped
    await pg`update partner_keys set active = false where partner_id = 'p-b1'`;                         // отозванный ключ не читает и у остановленного
    expect((await get(key, id)).status).toBe(401);
  });

  it("зависшее задание партнёра (срок вышел) — failed, резерв вернулся, ровно одно plan.failed (проба B2 приёмки r8)", async () => {
    const key = await partner("p-b2", 3);
    const id = ((await (await post(key, "b3")).json()) as { id: string }).id;
    const { db } = await import("@/lib/db");
    const { trialRetention } = await import("@/lib/trial/retention");
    await db().transaction(async (tx) => { await trialRetention(tx, new Date(Date.now() + 25 * 3_600_000), process.env); });
    expect((await pg`select status from trial_jobs where id = ${id}`)[0]!.status).toBe("failed");
    expect(await limit(key)).toMatchObject({ remaining: 3, reserved: 0 });
    expect((await pg`select count(*)::int as n from partner_webhook_outbox where type = 'plan.failed' and job_id = ${id}`)[0]!.n).toBe(1);
  });

  it("двойной расчёт готового задания не бросает и не двоит: один charge, одно plan.ready (проба B3 приёмки r8)", async () => {
    const key = await partner("p-b3", 3);
    const id = ((await (await post(key, "b4")).json()) as { id: string }).id;
    await pg`update trial_jobs set status = 'done' where id = ${id}`;
    const { db } = await import("@/lib/db");
    const { sql } = await import("drizzle-orm");
    const { settleIfOn } = await import("@/lib/partner-api/settle");
    await settleIfOn(db(), sql`${id}`);
    await settleIfOn(db(), sql`${id}`);
    expect((await pg`select count(*)::int as n from partner_limit_ledger where job_id = ${id} and kind in ('charge', 'refund')`)[0]!.n).toBe(1);
    expect((await pg`select count(*)::int as n from partner_webhook_outbox where type = 'plan.ready' and job_id = ${id}`)[0]!.n).toBe(1);
  });

  it("граница 15 %: пополнение 20, остаток 4 → 3 — ровно одно limit.low (проба B4 приёмки r8)", async () => {
    const key = await partner("p-b4", 20);
    const prevQ = process.env.PARTNER_QUEUE_MAX;
    process.env.PARTNER_QUEUE_MAX = "50";
    process.env.PARTNER_QUEUE_PER_PARTNER = "50";                                          // здесь важен порог 15 %, не потолок на партнёра
    try {
      for (let i = 0; i < 17; i++) expect((await post(key, `c${i}`, png(2048 + i))).status).toBe(201);
    } finally {
      if (prevQ === undefined) delete process.env.PARTNER_QUEUE_MAX; else process.env.PARTNER_QUEUE_MAX = prevQ;
    }
    expect(await limit(key)).toMatchObject({ remaining: 3 });
    expect((await pg`select count(*)::int as n from partner_webhook_outbox where type = 'limit.low' and partner_id = 'p-b4'`)[0]!.n).toBe(1);
  });

  it("допуск очереди партнёров — под общей блокировкой: гонка разных партнёров не превышает PARTNER_QUEUE_MAX (приёмка a1 З5)", async () => {
    const keys = [await partner("p-qa", 10), await partner("p-qb", 10), await partner("p-qc", 10)];
    process.env.PARTNER_QUEUE_MAX = "2";
    let held: Promise<Response> | undefined;
    await pg.begin(async (t) => {
      await t`select pg_advisory_xact_lock(hashtext(${L.prepo.PARTNER_QUEUE_LOCK}))`;
      held = post(keys[0]!, "w1", png(2300));
      const r = await Promise.race([held.then(() => "прошёл"), new Promise((ok) => setTimeout(() => ok("ждёт"), 1500))]);
      expect(r).toBe("ждёт");                                                              // блокировку держит другой — приём ждёт
    });
    expect((await held!).status).toBe(201);
    const all = await Promise.all(keys.flatMap((k, i) => [post(k, `r${i}a`, png(2400 + i)), post(k, `r${i}b`, png(2500 + i))]));
    expect(all.map((r) => r.status).sort()).toEqual([201, 503, 503, 503, 503, 503]);
    expect((await pg`select count(*)::int as n from trial_jobs where partner_id is not null and status = 'queued'`)[0]!.n).toBe(2);
  });

  it("пополнение: оплаченное — цена из кабинета или по пакету; цена ≤ 0, не в копейках, не число — отказ; тест — без цены (приёмка a1 З3)", async () => {
    await partner("p-top", 0);
    await L.limit.topup("p-top", "paid", 10, 123.5);
    await L.limit.topup("p-top", "paid", 10);
    await L.limit.topup("p-top", "test", 5, 999);
    for (const bad of [0, -1, Number.NaN, Number.POSITIVE_INFINITY, 1.234, 1e8]) {
      await expect(L.limit.topup("p-top", "paid", 1, bad)).rejects.toThrow("bad_price");
    }
    const got = await pg<{ kind: string; qty: number; price_rub: string | null }[]>`select kind, qty, price_rub from partner_limit_ledger
      where partner_id = 'p-top' order by id`;
    expect(L.limit.packPrice(10)).not.toBe(123.5);
    expect(got.map((r) => [r.kind, r.qty, r.price_rub === null ? null : Number(r.price_rub)]))
      .toEqual([["paid", 10, 123.5], ["paid", 10, L.limit.packPrice(10)], ["test", 5, null]]);
    expect([L.limit.validPrice(0.01), L.limit.validPrice(99999999.99), L.limit.validPrice(0.305)]).toEqual([true, true, false]);
  });

  it("свой допуск: задания партнёров не занимают очередь людей /try и наоборот; полная очередь партнёров — 503 с Retry-After", async () => {
    const key = await partner("p-one", 10);
    process.env.PARTNER_QUEUE_MAX = "2";
    expect((await post(key, "q1")).status).toBe(201);
    expect((await post(key, "q2", png(2100))).status).toBe(201);
    const full = await post(key, "q3", png(2200));
    expect(full.status).toBe(503);
    expect(full.headers.get("retry-after")).toBe("120");
    expect((await limit(key)).remaining).toBe(8);                                           // отказ по очереди резерва не берёт
    const prevQ = process.env.TRIAL_QUEUE_MAX;
    process.env.TRIAL_QUEUE_MAX = "1";
    expect(await L.create.admissionPrecheck(process.env)).toBe("ok");                      // два задания партнёра в очереди — люди проходят
    if (prevQ === undefined) delete process.env.TRIAL_QUEUE_MAX; else process.env.TRIAL_QUEUE_MAX = prevQ;
  });

  it("дыра 6: у партнёра свой потолок очереди — 11-е при ждущих десяти → 429 queue_full с Retry-After, другой партнёр принят; резерв отказ не берёт", async () => {
    const [a, b] = [await partner("p-qa6", 30), await partner("p-qb6", 30)];
    process.env.PARTNER_QUEUE_MAX = "50";
    for (let i = 0; i < 10; i++) expect((await post(a, `a${i}`, png(3000 + i))).status, `a${i}`).toBe(201);
    const over = await post(a, "a10", png(3100));
    expect(over.status).toBe(429);
    expect(over.headers.get("retry-after")).toBe("60");
    expect(await over.json()).toMatchObject({ error: "queue_full" });
    expect((await limit(a)).remaining).toBe(20);
    expect((await post(b, "b0", png(3200))).status).toBe(201);
    process.env.PARTNER_QUEUE_PER_PARTNER = "2";                                          // потолок настраивается
    expect((await post(b, "b1", png(3201))).status).toBe(201);
    expect((await post(b, "b2", png(3202))).status).toBe(429);
  });

  it("дыра 6: повтор того же externalRef при полной очереди партнёра (суточного потолка нет) — 200 и тот же заказ, места не занимает", async () => {
    const key = await partner("p-rep6", 30);
    process.env.PARTNER_QUEUE_MAX = "50";
    process.env.PARTNER_QUEUE_PER_PARTNER = "2";
    const first = (await (await post(key, "r0", png(3300))).json()) as { id: string };
    expect((await post(key, "r1", png(3301))).status).toBe(201);
    expect((await post(key, "r2", png(3302))).status).toBe(429);                          // очередь партнёра полна
    const again = await post(key, "r0", png(3300));
    expect(again.status).toBe(200);
    expect(((await again.json()) as { id: string }).id).toBe(first.id);
    await pg`update partners set daily_cap = 2 where id = 'p-rep6'`;                      // старое число в базе: Z152-n2 его больше не читает — потолка нет
    process.env.PARTNER_QUEUE_PER_PARTNER = "50";
    expect((await post(key, "r3", png(3303))).status).toBe(201);                          // принят, суточного отказа нет
    expect((await post(key, "r1", png(3301))).status).toBe(200);
    expect((await pg`select count(*)::int as n from trial_jobs where partner_id = 'p-rep6'`)[0]!.n).toBe(3);
  });

  it("дыра 6: общая очередь ≥ 80 % — принимаем только партнёров с пустой своей; полная — всем 503", async () => {
    const [a, b, c] = [await partner("p-fa", 30), await partner("p-fb", 30), await partner("p-fc", 30)];
    process.env.PARTNER_QUEUE_MAX = "5";                                                   // 80 % — четыре задания
    for (let i = 0; i < 4; i++) expect((await post(a, `a${i}`, png(3400 + i))).status).toBe(201);
    expect((await post(a, "a4", png(3410))).status).toBe(503);                             // у A уже есть свои — после 80 % отказ
    expect((await post(b, "b0", png(3411))).status).toBe(201);                             // у B своей очереди нет — принят
    expect((await post(c, "c0", png(3412))).status).toBe(503);                             // очередь полна (5 из 5) — всем
  });

  it("Z152-n2 (директор 28.12, ❓43): старое число daily_cap в базе больше не действует — ни отказа 429 daily_cap, ни сообщения limit.unusual; задание сверх старого числа принято", async () => {
    const key = await partner("p-day", 30);
    process.env.PARTNER_QUEUE_MAX = "50";
    process.env.PARTNER_QUEUE_PER_PARTNER = "50";
    await pg`update partners set daily_cap = 5 where id = 'p-day'`;                       // остаток прежнего потолка, поставленного руками до Z152
    for (let i = 0; i < 8; i++) expect((await post(key, `d${i}`, png(3500 + i))).status, `задание ${i}`).toBe(201);
    expect(await pg`select 1 from partner_webhook_outbox where partner_id = 'p-day' and type = 'limit.unusual'`).toHaveLength(0);
    expect((await limit(key)).remaining).toBe(22);                                         // списано по одному на задание, предел — только остаток
  });

  it("Z152: потолок не задан — потолка нет: 25 заданий подряд (больше прежних 20) приняты, ни одного daily_cap и ни одного limit.unusual; пределом остаётся остаток пакета", async () => {
    const key = await partner("p-nocap", 26);
    process.env.PARTNER_QUEUE_MAX = "100";
    process.env.PARTNER_QUEUE_PER_PARTNER = "100";
    expect((await pg`select daily_cap from partners where id = 'p-nocap'`)[0]!.daily_cap).toBeNull();
    for (let i = 0; i < 25; i++) expect((await post(key, `n${i}`, png(3700 + i))).status, `задание ${i}`).toBe(201);
    expect((await limit(key)).remaining).toBe(1);                                          // списано ровно по одному на задание
    expect(await pg`select 1 from partner_webhook_outbox where partner_id = 'p-nocap' and type = 'limit.unusual'`).toHaveLength(0);
    expect((await post(key, "n25", png(3725))).status).toBe(201);                         // последняя планировка пакета
    const out = await post(key, "n26", png(3726));
    expect(out.status).toBe(402);                                                          // остаток 0 — единственный предел
    expect(await out.json()).toMatchObject({ error: "limit_exhausted" });
  });

  it("Z152-n2: сигнал «за сутки принято больше N» — только строка в журнале «Админ» и ТРЕВОГА в логе; одна на партнёра и сутки по Москве; ниже порога и на пороге — нет; приём не ограничивает", async () => {
    const { db } = await import("@/lib/db");
    const { UNUSUAL_PER_DAY } = await import("@/lib/partner-api/predely");
    expect(UNUSUAL_PER_DAY).toBe(100);                                                      // умолчание директора 28.12 (❓41), число — из predely.json
    await partner("p-big", 5);
    await pg`delete from admin_audit_log where partner_id = 'p-big'`;                         // журнал «Админ» между прогонами не чистится
    const day = L.limit.mskDayStart(new Date());
    const rowsOf = () => pg`select detail from admin_audit_log where action = 'partner.big_day' and partner_id = 'p-big' order by id`;
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    try {
      expect(await L.limit.bigDaySignal(db(), "p-big", 3, day, 3)).toBe(false);             // ровно N — ещё не «больше»
      expect(await rowsOf()).toHaveLength(0);
      expect(await L.limit.bigDaySignal(db(), "p-big", 4, day, 3)).toBe(true);
      expect(await L.limit.bigDaySignal(db(), "p-big", 5, day, 3)).toBe(false);             // сегодня уже писали
      expect((await rowsOf()).map((r) => r.detail)).toEqual([{ usedToday: 4, threshold: 3 }]);
      expect(warn.mock.calls.filter((c) => String(c[0]).includes("ТРЕВОГА"))).toHaveLength(1);
      expect(await L.limit.bigDaySignal(db(), "p-big", 4, new Date(day.getTime() + 24 * 3600 * 1000), 3)).toBe(true);   // следующие сутки — снова
      expect(await rowsOf()).toHaveLength(2);
    } finally {
      warn.mockRestore();
    }
  });

  it("Z152-n3: суточный потолок сайта (TRIAL_DAILY_CAP) партнёров не режет и в счёт людей не входит; предел партнёра — только остаток пакета и очередь", async () => {
    const key = await partner("p-n3cap", 30);
    const prev = process.env.TRIAL_DAILY_CAP;
    process.env.TRIAL_DAILY_CAP = "1";
    try {
      for (let i = 0; i < 4; i++) expect((await post(key, `c${i}`, png(7000 + i))).status, `c${i}`).toBe(201);
      expect(await L.create.admissionPrecheck(process.env)).toBe("ok");                   // людям потолок сайта не занят заданиями партнёров
      expect((await limit(key)).remaining).toBe(26);                                      // 4 резерва, отказов нет
    } finally {
      if (prev === undefined) delete process.env.TRIAL_DAILY_CAP; else process.env.TRIAL_DAILY_CAP = prev;
    }
  });

  it("Z152-n3 (рубильники, шаг 7): только TRY_LOGIN=1 — ручки v1 404, но обвязка партнёров работает: claim несёт partner, расчёт пишет charge, допуск людей не считает партнёров", async () => {
    const key = await partner("p-n3tl", 5);
    const id = ((await (await post(key, "t1", png(7100))).json()) as { id: string }).id;
    const prevQ = process.env.TRIAL_QUEUE_MAX;
    delete process.env.PARTNER_API;
    process.env.TRY_LOGIN = "1";
    try {
      expect((await post(key, "t2", png(7101))).status).toBe(404);                         // ручки v1 — только PARTNER_API=1
      expect((await get(key, id)).status).toBe(404);
      process.env.TRIAL_QUEUE_MAX = "1";
      expect(await L.create.admissionPrecheck(process.env)).toBe("ok");                    // задание партнёра людям место не занимает
      const c = await L.repo.claim("papi-n3-tl", "partner");
      expect(c && c.id).toBe(id);
      expect(c && "partner" in c).toBe(true);                                              // своя очередь воркера включена одним TRY_LOGIN
      expect(await L.repo.acceptResult({ id: c!.id, attempt: c!.attempt, leaseToken: c!.leaseToken, furniture: true }, JSON.stringify({ version: 1 }), "f".repeat(64))).toBe("ok");
      expect(await ledger(id)).toEqual([{ kind: "reserve", qty: -1 }, { kind: "charge", qty: 0 }]);   // расчёт при одном TRY_LOGIN=1 есть
    } finally {
      process.env.PARTNER_API = "1";
      delete process.env.TRY_LOGIN;
      if (prevQ === undefined) delete process.env.TRIAL_QUEUE_MAX; else process.env.TRIAL_QUEUE_MAX = prevQ;
    }
  });

  it("дыра 6: сутки потолка — по Москве", () => {
    expect(L.limit.mskDayStart(new Date("2026-12-25T20:59:59Z")).toISOString()).toBe("2026-12-24T21:00:00.000Z");   // 23:59 по Москве — ещё 25-е
    expect(L.limit.mskDayStart(new Date("2026-12-25T21:00:00Z")).toISOString()).toBe("2026-12-25T21:00:00.000Z");   // полночь по Москве — уже 26-е
  });
});
