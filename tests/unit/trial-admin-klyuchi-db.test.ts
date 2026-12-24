import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { bundleOf } from "./_trial-bundle-db";
import { png, sampleResult } from "./_trial-helpers";

// Ссылки и IP для админа на НАСТОЯЩЕЙ Postgres (T-20261223-admin-klyuchi, план пп. 1–3, 5): выключено — ни шифра, ни журнала (как было);
// секрет задан — ключ шифром, открывается и подходит к отпечатку; запись IP включена — загрузка и подтверждение в журнале (повтор — без строки);
// уборка — журнал по сроку 365 дней, надгробие без шифра; ручки админа — вход, список (живые и удалённые, фильтры, страницы, Excel), ссылка агента
// с записью просмотра. Без базы — `trial-admin-klyuchi.test.ts`. Гоняется только при TEST_DATABASE_URL.

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `trial-admin-klyuchi-${process.pid}`);
const ENV_KEYS = ["TRIAL_KEY_SECRET", "TRIAL_KEY_SECRET_PREV", "TRIAL_ACCESS_LOG", "TRIAL_ACCESS_LOG_DAYS", "TRIAL_ADMIN_KEY_HASH", "TRIAL_QUEUE_MAX",
  "TRIAL_DAILY_CAP", "TRIAL_KOMNATY_SHOW"] as const;
const SECRET = Buffer.alloc(32, 9).toString("base64");
const ADMIN = `rl_admin_${"Z".repeat(43)}`;
const sha = (s: string) => createHash("sha256").update(s).digest("hex");
const PIN = async (): Promise<"exists"> => "exists";

type Lib = {
  repo: typeof import("@/lib/trial/repo-worker");
  bundle: typeof import("@/lib/trial/repo-bundle");
  retention: typeof import("@/lib/trial/retention");
  box: typeof import("@/lib/trial/key-box");
  editKey: typeof import("@/lib/trial/edit-key");
  db: typeof import("@/lib/db");
  upload: typeof import("@/app/api/trial/route");
  confirm: typeof import("@/app/api/trial/[id]/confirm/route");
  list: typeof import("@/app/api/admin/v1/uploads/route");
  link: typeof import("@/app/api/admin/v1/uploads/[id]/link/route");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

const room = (id: string, src: string, x: number, kind: string) =>
  ({ id, src_id: src, name: id.toUpperCase(), kind, areaM2: 12, bbox: { x, y: 0, w: 400, d: 300 }, contour: [], flags: [] });
const planBundle = (id: string) => JSON.stringify(bundleOf(id, {
  rev: 1,
  apartment_rooms: [{ id: "living", titleRu: "Гостиная", furniture_state: "ready", photo_ok: true }],
  trial: { job_id: id, panels: [{ id: "p0", title: "", rooms: [room("living", "r1", 0, "living")], openings: [] }] },
}));

/** Загрузка человека через настоящую ручку: адрес и браузер — свои у каждой. */
async function upload(ip: string, ua = "Mozilla/5.0 test") {
  const fd = new FormData();
  fd.append("listing", "2-комн. квартира 54 м², кухня 9 м²");
  fd.append("consent", "yes");
  fd.append("file", new Blob([new Uint8Array(png(2048 + ++n))]), "plan.png");
  const r = await L.upload.POST(new Request("http://app/api/trial", { method: "POST", body: fd, headers: { "x-forwarded-for": ip, "user-agent": ua } }));
  const b = (await r.json()) as { id: string; editKey: string; url: string; ok: boolean };
  expect(r.status).toBe(201);
  return b;
}

/** Задание готово: claim → данные страницы → итог (как у `_trial-confirm-db.ts`). */
async function done(id: string) {
  const a = (await L.repo.claim(`w-${id}`))!;
  expect(a.id).toBe(id);
  const f = { id, attempt: a.attempt, leaseToken: a.leaseToken };
  await L.bundle.publishBundle(f, planBundle(id), sha(planBundle(id)), DIR, PIN);
  await L.repo.acceptResult(f, JSON.stringify(sampleResult()), "r".repeat(64));
}

const confirm = (id: string, k: string, rid: string, ip = "198.51.100.9") =>
  L.confirm.POST(new Request(`http://app/api/trial/${id}/confirm`, { method: "POST",
    body: JSON.stringify({ k, request_id: rid, base_version: 1, rooms_ok: [] }), headers: { "x-forwarded-for": ip, "user-agent": "Agent-Phone" } }),
  { params: Promise.resolve({ id }) });

const auth = (key = ADMIN) => ({ authorization: `Bearer ${key}`, "x-forwarded-for": "192.0.2.50", "user-agent": "Admin-Browser" });
const list = async (q = "", key = ADMIN) => {
  const r = await L.list.GET(new Request(`http://app/api/admin/v1/uploads${q}`, { headers: auth(key) }));
  return { status: r.status, type: r.headers.get("content-type") ?? "", text: await r.text() };
};
const listJson = async (q = "") => {
  const r = await list(q);
  expect(r.status).toBe(200);
  return JSON.parse(r.text) as { items: Record<string, unknown>[]; next: string | null; keysReadable: boolean; accessLog: boolean };
};
const reveal = async (id: string, extra: Record<string, string> = {}) => {
  const r = await L.link.POST(new Request(`http://app/api/admin/v1/uploads/${id}/link`, { method: "POST", headers: { ...auth(), ...extra } }),
    { params: Promise.resolve({ id }) });
  return { status: r.status, body: (await r.json()) as Record<string, unknown> };
};
const logRows = () => pg`select job_id, event, ip, user_agent from trial_access_log order by id`;

describe.skipIf(!URL)("ссылки и IP для админа (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) {
        await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
      }
    });
    L = {
      repo: await import("@/lib/trial/repo-worker"),
      bundle: await import("@/lib/trial/repo-bundle"),
      retention: await import("@/lib/trial/retention"),
      box: await import("@/lib/trial/key-box"),
      editKey: await import("@/lib/trial/edit-key"),
      db: await import("@/lib/db"),
      upload: await import("@/app/api/trial/route"),
      confirm: await import("@/app/api/trial/[id]/confirm/route"),
      list: await import("@/app/api/admin/v1/uploads/route"),
      link: await import("@/app/api/admin/v1/uploads/[id]/link/route"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  beforeEach(async () => {
    await pg`delete from trial_jobs`;
    await pg`delete from trial_access_log`;
    await pg`delete from rate_limits where key like 'trial%' or key like 'admin:%'`;
    await fs.rm(DIR, { recursive: true, force: true });
    await fs.mkdir(DIR, { recursive: true });
    for (const k of ENV_KEYS) delete process.env[k];
    process.env.TRIAL_QUEUE_MAX = "50";
    process.env.TRIAL_KOMNATY_SHOW = "1";
  });

  afterAll(async () => {
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true });
    for (const k of ENV_KEYS) delete process.env[k];
    delete process.env.DATABASE_URL;
  });

  it("выключено (по умолчанию): ни шифра ключа, ни журнала — как было", async () => {
    const a = await upload("203.0.113.7");
    expect(Object.keys(a).sort()).toEqual(["editKey", "id", "ok", "url"]);
    expect(a.url).toBe(`/try/${a.id}?k=${a.editKey}`);
    await done(a.id);
    expect((await confirm(a.id, a.editKey, "req-00000001")).status).toBe(202);
    const [j] = await pg`select edit_key_enc, edit_key_hash from trial_jobs where id = ${a.id}`;
    expect(j!.edit_key_enc).toBeNull();
    expect(j!.edit_key_hash).toBe(L.editKey.editKeyHash(a.editKey));
    expect(await logRows()).toEqual([]);
  });

  it("секрет задан: ключ шифром — открывается этим заданием и подходит к отпечатку; ответ загрузки тот же", async () => {
    process.env.TRIAL_KEY_SECRET = SECRET;
    const a = await upload("203.0.113.7");
    expect(Object.keys(a).sort()).toEqual(["editKey", "id", "ok", "url"]);
    const [j] = await pg`select edit_key_enc, edit_key_hash from trial_jobs where id = ${a.id}`;
    expect(j!.edit_key_enc).toMatch(/^v1\./);
    expect(j!.edit_key_enc).not.toContain(a.editKey);
    const key = L.box.openEditKey(a.id, j!.edit_key_enc as string)!;
    expect(key).toBe(a.editKey);
    expect(L.editKey.editKeyMatches(key, j!.edit_key_hash as string)).toBe(true);
    expect(await logRows()).toEqual([]);                                         // запись IP — отдельный выключатель
  });

  it("запись IP включена: загрузка и подтверждение в журнале; повтор подтверждения и отказы — без строк", async () => {
    process.env.TRIAL_ACCESS_LOG = "1";
    const a = await upload("203.0.113.7", "Mozilla/5.0 (Android)");
    await done(a.id);
    expect((await confirm(a.id, "X".repeat(22), "req-00000002")).status).toBe(403);   // чужой ключ — не подтверждение
    expect((await confirm(a.id, a.editKey, "req-00000003")).status).toBe(202);
    expect((await confirm(a.id, a.editKey, "req-00000003")).status).toBe(202);       // повтор того же request_id
    expect(await logRows()).toEqual([
      { job_id: a.id, event: "upload", ip: "203.0.113.7", user_agent: "Mozilla/5.0 (Android)" },
      { job_id: a.id, event: "confirm", ip: "198.51.100.9", user_agent: "Agent-Phone" },
    ]);
    process.env.TRIAL_QUEUE_MAX = "1";                                              // отказ «очередь полна» — задания нет, строки нет
    const fd = new FormData();
    fd.append("listing", "x 4.0 x 3.0"); fd.append("consent", "yes"); fd.append("file", new Blob([new Uint8Array(png(4096))]), "p.png");
    await pg`update trial_jobs set status = 'queued'`;
    const r = await L.upload.POST(new Request("http://app/api/trial", { method: "POST", body: fd, headers: { "x-forwarded-for": "203.0.113.8" } }));
    expect(r.status).toBe(503);
    expect((await logRows()).length).toBe(2);
  });

  it("уборка: журнал старше срока стёрт, моложе — остался; надгробие — без шифра ключа; отчёт уборки — строкой", async () => {
    process.env.TRIAL_KEY_SECRET = SECRET;
    const a = await upload("203.0.113.7");
    await pg`insert into trial_access_log (job_id, event, ip, at) values
      ('Old0000000000000000000', 'upload', '10.0.0.1', now() - interval '366 days'),
      ('New0000000000000000000', 'upload', '10.0.0.2', now() - interval '364 days')`;
    await pg`update trial_jobs set status = 'done', input_path = null, result_expires_at = now() - interval '1 hour' where id = ${a.id}`;
    const ret = await L.db.db().transaction((tx) => L.retention.trialRetention(tx, new Date()));
    expect(ret.find((r) => r.kind === "trial_access_log")).toEqual({ kind: "trial_access_log", days: 365, deleted: 1 });
    expect((await logRows()).map((r) => r.ip)).toEqual(["10.0.0.2"]);
    const [j] = await pg`select status, edit_key_enc from trial_jobs where id = ${a.id}`;
    expect(j).toEqual({ status: "expired", edit_key_enc: null });
    process.env.TRIAL_ACCESS_LOG_DAYS = "30";
    const ret2 = await L.db.db().transaction((tx) => L.retention.trialRetention(tx, new Date()));
    expect(ret2.find((r) => r.kind === "trial_access_log")).toEqual({ kind: "trial_access_log", days: 30, deleted: 1 });
    expect(await logRows()).toEqual([]);
    // журнал выкл. и стирать нечего — строки в отчёте нет (как на origin/main); вкл. — есть и с нулём
    const prevOn = process.env.TRIAL_ACCESS_LOG;
    try {
      delete process.env.TRIAL_ACCESS_LOG;
      expect((await L.db.db().transaction((tx) => L.retention.trialRetention(tx, new Date()))).some((r) => r.kind === "trial_access_log")).toBe(false);
      process.env.TRIAL_ACCESS_LOG = "1";
      expect((await L.db.db().transaction((tx) => L.retention.trialRetention(tx, new Date()))).find((r) => r.kind === "trial_access_log"))
        .toEqual({ kind: "trial_access_log", days: 30, deleted: 0 });
    } finally {
      if (prevOn === undefined) delete process.env.TRIAL_ACCESS_LOG; else process.env.TRIAL_ACCESS_LOG = prevOn;
    }
  });

  it("ручки админа: без TRIAL_ADMIN_KEY_HASH, чужой ключ, без заголовка — 404 (ручки как нет)", async () => {
    const a = await upload("203.0.113.7");
    expect((await list()).status).toBe(404);
    expect((await reveal(a.id)).status).toBe(404);
    process.env.TRIAL_ADMIN_KEY_HASH = sha(ADMIN);
    expect((await list("", `rl_admin_${"Y".repeat(43)}`)).status).toBe(404);
    const r = await L.list.GET(new Request("http://app/api/admin/v1/uploads"));
    expect(r.status).toBe(404);
    expect((await list()).status).toBe(200);
    expect(await logRows()).toEqual([]);                                           // отказ во входе — не просмотр
  });

  it("список: живые и удалённые задания, активация, IP и браузер, ссылки; фильтры, страницы, ошибки параметров", async () => {
    process.env.TRIAL_ADMIN_KEY_HASH = sha(ADMIN);
    process.env.TRIAL_KEY_SECRET = SECRET;
    process.env.TRIAL_ACCESS_LOG = "1";
    const a = await upload("203.0.113.7", "UA-A");                                // активирована
    await done(a.id);
    expect((await confirm(a.id, a.editKey, "req-00000004", "198.51.100.9")).status).toBe(202);
    delete process.env.TRIAL_ACCESS_LOG;
    delete process.env.TRIAL_KEY_SECRET;
    const b = await upload("203.0.113.8", "UA-B");                                // старая: ни журнала, ни шифра
    const gone = "Gone000000000000000000";                                         // задания уже нет — строка журнала осталась
    await pg`insert into trial_access_log (job_id, event, ip, user_agent, at) values (${gone}, 'upload', '203.0.113.99', 'UA-G', now() - interval '40 days')`;
    process.env.TRIAL_KEY_SECRET = SECRET;

    const all = await listJson();
    expect(all.keysReadable).toBe(true);
    expect(all.accessLog).toBe(false);
    expect(all.next).toBeNull();
    const by = Object.fromEntries(all.items.map((x) => [x.id, x]));
    expect(all.items.map((x) => x.id)).toEqual([b.id, a.id, gone]);              // новые сверху
    expect(by[a.id]).toMatchObject({ source: "try", status: "done", activated: true, buyerUrl: `/try/${a.id}`, agentLink: "saved",
      upload: { ip: "203.0.113.7", ua: "UA-A" }, confirm: { ip: "198.51.100.9", ua: "Agent-Phone" } });
    expect(typeof by[a.id]!.activatedAt).toBe("string");
    expect(by[b.id]).toMatchObject({ status: "queued", activated: false, activatedAt: null, agentLink: "not_saved", upload: null, confirm: null });
    expect(by[gone]).toMatchObject({ status: "deleted", buyerUrl: null, agentLink: "gone", upload: { ip: "203.0.113.99", ua: "UA-G" } });
    expect(JSON.stringify(all)).not.toContain(a.editKey);                          // ключей в списке нет

    expect((await listJson("?active=1")).items.map((x) => x.id)).toEqual([a.id]);
    expect((await listJson("?ip=203.0.113.9")).items.map((x) => x.id)).toEqual([gone]);   // начало адреса
    expect((await listJson("?ip=198.51.100.9")).items.map((x) => x.id)).toEqual([a.id]);  // адрес подтверждения
    const p1 = await listJson("?limit=2");
    expect(p1.items.map((x) => x.id)).toEqual([b.id, a.id]);
    const p2 = await listJson(`?limit=2&before=${p1.next}`);
    expect(p2.items.map((x) => x.id)).toEqual([gone]);
    expect(p2.next).toBeNull();
    for (const q of ["?ip=1%25", "?ip=" + "1".repeat(46), "?limit=0", "?limit=201", "?limit=x", "?active=2", "?before=zzz", "?format=xml"]) {
      expect((await list(q)).status, q).toBe(400);
    }
    // три строки в одной миллисекунде: по одной на страницу — все три, по порядку, без пропуска и повтора (курсор с микросекундами)
    await pg`insert into trial_access_log (job_id, event, ip, at) values
      ('Same100000000000000000', 'upload', '10.9.9.1', '2026-01-01T10:00:00.000100Z'),
      ('Same200000000000000000', 'upload', '10.9.9.2', '2026-01-01T10:00:00.000200Z'),
      ('Same300000000000000000', 'upload', '10.9.9.3', '2026-01-01T10:00:00.000300Z')`;
    const seen: unknown[] = [];
    for (let cur: string | null = "", i = 0; cur !== null && i < 5; i++) {
      const p = await listJson(`?ip=10.9.9.&limit=1${cur ? `&before=${cur}` : ""}`);
      seen.push(...p.items.map((x) => x.id));
      cur = p.next;
    }
    expect(seen).toEqual(["Same300000000000000000", "Same200000000000000000", "Same100000000000000000"]);
    await pg`delete from trial_access_log where ip like '10.9.9.%'`;

    const csv = await list("?format=csv");
    expect(csv.status).toBe(200);
    expect(csv.type).toContain("text/csv");
    const lines = csv.text.replace(/^\uFEFF/, "").trim().split("\r\n");
    expect(lines).toHaveLength(4);
    expect(lines[2]).toContain(`/try/${a.id}`);
    expect(lines[2]).toContain('"198.51.100.9"');
  });

  it("ссылка агента: ключ из шифра подходит; каждый просмотр — в журнал (IP админа, даже при выключенной записи IP); 409 / 410 / 503 / 404", async () => {
    process.env.TRIAL_ADMIN_KEY_HASH = sha(ADMIN);
    process.env.TRIAL_KEY_SECRET = SECRET;
    const a = await upload("203.0.113.7");
    const r = await reveal(a.id);
    expect(r).toEqual({ status: 200, body: { id: a.id, agentUrl: `/try/${a.id}?k=${a.editKey}` } });
    expect(await logRows()).toEqual([{ job_id: a.id, event: "key_view", ip: "192.0.2.50", user_agent: "Admin-Browser" }]);

    delete process.env.TRIAL_KEY_SECRET;
    const b = await upload("203.0.113.8");                                         // без секрета — ключ не сохранялся
    expect(await reveal(b.id)).toEqual({ status: 409, body: { ok: false, error: "not_saved" } });
    expect(await reveal(a.id)).toEqual({ status: 503, body: { ok: false, error: "no_secret" } });   // секрет снят
    process.env.TRIAL_KEY_SECRET = SECRET;
    const [enc] = await pg`select edit_key_enc from trial_jobs where id = ${a.id}`;
    await pg`update trial_jobs set edit_key_enc = ${enc!.edit_key_enc as string} where id = ${b.id}`;    // шифр переставлен из другого задания
    expect(await reveal(b.id)).toEqual({ status: 503, body: { ok: false, error: "no_secret" } });
    const [h] = await pg`select edit_key_hash from trial_jobs where id = ${a.id}`;
    await pg`update trial_jobs set edit_key_hash = ${L.editKey.editKeyHash("O".repeat(22))} where id = ${a.id}`;   // шифр открылся, но ключ не тот, что у задания
    expect(await reveal(a.id)).toEqual({ status: 503, body: { ok: false, error: "no_secret" } });
    await pg`update trial_jobs set edit_key_hash = ${h!.edit_key_hash as string} where id = ${a.id}`;
    await pg`update trial_jobs set result_expires_at = now() - interval '1 minute' where id = ${a.id}`;
    expect(await reveal(a.id)).toEqual({ status: 410, body: { ok: false, error: "gone" } });
    const before = (await logRows()).length;
    expect((await reveal("Nope000000000000000000")).status).toBe(404);
    expect((await reveal("../x")).status).toBe(404);
    expect((await reveal(a.id, { origin: "https://evil.example" })).status).toBe(403);
    expect((await logRows()).length).toBe(before);                                  // нет задания / чужой сайт — не просмотр
    expect((await logRows()).every((x) => x.event === "key_view" && x.ip === "192.0.2.50")).toBe(true);
  });
});
