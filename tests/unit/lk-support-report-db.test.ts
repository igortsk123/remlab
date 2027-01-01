import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import type { SaveOut } from "@/lib/lk/support-report";
import { parseReport } from "@/lib/lk/support-scrub";

// Z177-q20 (шаг Р2): «Отправить отчёт в поддержку» из «Проверки API» на НАСТОЯЩЕЙ Postgres. Выключатель; права (админ компании и владелец — да, бухгалтер/агент — 403, без входа — 401);
// запись только из сессии (чужой `partnerId` в теле не слушаем); подложенный ключ не остаётся нигде (запись, ответ, уведомление); повтор того же окна и того же текста — без второй записи
// и без второго уведомления; не чаще 1 в минуту (429); остановленной компании отправка разрешена; уведомление — всем админам с чатом, нет чата/бота — запись всё равно есть;
// уборка 90 дней. Только при TEST_DATABASE_URL (база — пустая, не стенд).

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `lk-support-report-db-${process.pid}`);
const OUTBOX = path.join(DIR, "outbox.jsonl");
const P = "lksr-";
const KEY = "rl_live_" + "Q7w8E9r0".repeat(5);
const A1 = "79001112233";
const A2 = "79004445566";

type Lib = {
  route: typeof import("@/app/api/lk/api-proverka/report/route");
  lk: typeof import("@/lib/lk/session");
  adm: typeof import("@/lib/admin/session");
  rep: typeof import("@/lib/lk/support-report");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;
let ipN = 0;
let seq = 0;
const seen: string[] = [];

const uuid = () => `00000000-0000-4000-8000-${String(++seq).padStart(12, "0")}`;
const hdr = (cookie: string | null): Record<string, string> => ({ "content-type": "application/json", "x-forwarded-for": `10.44.${Math.floor(++ipN / 200)}.${ipN % 200}`, ...(cookie ? { cookie } : {}) });
const rep = (o: Record<string, unknown> = {}) => ({ reportId: uuid(), method: "POST", path: "/api/lk/api-proverka/plans", status: 400, responseText: '{"error":"not_plan"}', stages: [{ name: "приём", ms: 120, ok: false }], note: "не получается", ...o });
async function send(cookie: string | null, body: unknown, p?: string, raw?: string) {
  const r = await L.route.POST(new Request(`https://x.test/api/lk/api-proverka/report${p ? `?p=${p}` : ""}`, { method: "POST", body: raw ?? JSON.stringify(body), headers: hdr(cookie) }));
  const t = await r.text();
  seen.push(t);
  return { status: r.status, retry: r.headers.get("retry-after"), body: (t ? JSON.parse(t) : {}) as Record<string, unknown> };
}
const lines = async (): Promise<Record<string, unknown>[]> => (await fs.readFile(OUTBOX, "utf8").catch(() => "")).split("\n").filter(Boolean).map((l) => JSON.parse(l) as Record<string, unknown>);
const clearRate = async () => { await pg`delete from rate_limits where key like 'lk-support%' or key like 'lk-api-proverka:%'`; };
const count = async (pid?: string) => Number((await pg`select count(*)::int as n from partner_support_reports ${pid ? pg`where partner_id = ${pid}` : pg``}`)[0]!.n);

async function company(stopped = false): Promise<{ id: string; admin: string; accountant: string; agent: string; adminStaff: number }> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email, stopped) values (${id}, ${`Компания ${id}`}, 'test', ${`${id}@lksr-test.example`}, ${stopped})`;
  const mk = async (role: string, extra = {}) => {
    const flags = { can_try: false, can_api: false, ...extra };
    const [s] = await pg`insert into partner_staff (partner_id, email, role, can_try, can_api) values (${id}, ${`${role}.${id}@lksr-test.example`}, ${role}, ${flags.can_try}, ${flags.can_api}) returning id`;
    return { id: Number(s!.id), cookie: `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s!.id), Date.now())!}` };
  };
  const a = await mk("admin");
  return { id, admin: a.cookie, adminStaff: a.id, accountant: (await mk("accountant")).cookie, agent: (await mk("agent", { can_try: true, can_api: true })).cookie };
}

describe.skipIf(!URL)("Z177-q20: отчёт партнёра в поддержку (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    await fs.mkdir(DIR, { recursive: true });
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.TRIAL_OWN_KEY = "o".repeat(40);   // от него подписываются куки входа (как в lk-api-proverka-db)
    process.env.LK_API_PROVERKA = "1";
    process.env.LK_TG_OUTBOX = OUTBOX;
    process.env.ADMIN_PHONES = `+${A1}, +${A2}`;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      route: await import("@/app/api/lk/api-proverka/report/route"),
      lk: await import("@/lib/lk/session"),
      adm: await import("@/lib/admin/session"),
      rep: await import("@/lib/lk/support-report"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_support_reports where partner_id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
    await pg`delete from lk_tg_contacts where phone in (${A1}, ${A2})`;
    await clearRate();
    await fs.rm(OUTBOX, { force: true });
  };
  beforeEach(async () => { process.env.LK_API_PROVERKA = "1"; process.env.LK_TG_OUTBOX = OUTBOX; await clean(); });
  afterAll(async () => {
    if (dbLock) await clean();
    for (const k of ["LK_API_PROVERKA", "LK_TG_OUTBOX", "ADMIN_PHONES", "TRIAL_DIR", "TRIAL_OWN_KEY"]) delete process.env[k];
    await fs.rm(DIR, { recursive: true, force: true });
    await pg?.end();
    await dbLock?.release();
  });

  it("выключатель не задан — 404 даже администратору, записи нет", async () => {
    const a = await company();
    delete process.env.LK_API_PROVERKA;
    expect((await send(a.admin, rep())).status).toBe(404);
    expect(await count(a.id)).toBe(0);
  });

  it("права: администратор — 200; бухгалтер и агент — 403; без входа — 401; кривые поля — 400", async () => {
    const a = await company();
    expect((await send(a.admin, rep())).status).toBe(200);
    await clearRate();
    for (const c of [a.accountant, a.agent]) expect((await send(c, rep())).status).toBe(403);
    expect((await send(null, rep())).status).toBe(401);
    for (const bad of [{ reportId: "x" }, { method: "TRACE" }, { path: "api" }, { status: 999 }]) {
      await clearRate();
      expect((await send(a.admin, rep(bad))).status, JSON.stringify(bad)).toBe(400);
    }
    expect((await send(a.admin, null, undefined, "не json")).status).toBe(400);
    expect(await count(a.id)).toBe(1);
  });

  it("компания и сотрудник — из сессии: чужой partnerId и staffId в теле не слушаем; владелец — от имени выбранной компании", async () => {
    const a = await company();
    const b = await company();
    const r = await send(a.admin, rep({ partnerId: b.id, partner_id: b.id, staffId: 1 }));
    expect(r.status).toBe(200);
    const [row] = await pg`select partner_id, staff_id::int as staff_id, kind, status from partner_support_reports where id = ${Number(r.body.id)}`;
    expect(row).toMatchObject({ partner_id: a.id, staff_id: a.adminStaff, kind: "api-proverka", status: "new" });
    expect(await count(b.id)).toBe(0);
    const own = `${L.adm.ADMIN_COOKIE}=${L.adm.signAdminToken(Date.now())}`;
    expect((await send(own, rep())).status).toBe(400);   // владелец без выбора компании
    const o = await send(own, rep(), b.id);
    expect(o.status).toBe(200);
    const [orow] = await pg`select partner_id, staff_id::int as staff_id from partner_support_reports where id = ${Number(o.body.id)}`;
    expect(orow).toMatchObject({ partner_id: b.id, staff_id: null });
  });

  it("подложенный ключ во всех местах — в записи, в ответе и в уведомлении его нет", async () => {
    const a = await company();
    await pg`insert into lk_tg_contacts (phone, chat_id) values (${A1}, 111)`;
    const r = await send(a.admin, rep({ path: `/api/x?k=${KEY}`, requestBody: { apiKey: KEY, externalRef: `r-${KEY}` }, responseText: `{"key":"${KEY}"} Bearer ${KEY}`, stages: [{ name: KEY, ms: 1, ok: true }], note: `ключ ${KEY}`, ua: KEY, build: KEY }));
    expect(r.status).toBe(200);
    const [row] = await pg`select body::text as t, size_bytes from partner_support_reports where id = ${Number(r.body.id)}`;
    expect(String(row!.t)).not.toContain(KEY.slice(8));
    expect(Number(row!.size_bytes)).toBeLessThanOrEqual(8192);
    expect(seen.join("")).not.toContain(KEY.slice(8));
    expect(JSON.stringify(await lines())).not.toContain(KEY.slice(8));
  });

  it("повтор того же окна (тот же reportId) — «дубль»: одна запись, одно уведомление, лимит не тратится", async () => {
    const a = await company();
    await pg`insert into lk_tg_contacts (phone, chat_id) values (${A1}, 111)`;
    const body = rep();
    expect((await send(a.admin, body)).body).toMatchObject({ ok: true, notified: true });
    const first = (await send(a.admin, body)).body as { id: number };
    for (let i = 0; i < 3; i++) expect((await send(a.admin, body)).body).toEqual({ ok: true, duplicate: true, id: expect.any(Number), notified: true });   // дубль ВСЕГДА с номером записи
    expect(((await send(a.admin, body)).body as { id: number }).id).toBe(first.id);
    expect(await count(a.id)).toBe(1);
    expect((await lines()).length).toBe(1);
  });

  it("не чаще 1 в минуту: второй другой отчёт — 429 с Retry-After; тот же текст под новым reportId, когда лимит снят — «дубль» (10 минут)", async () => {
    const a = await company();
    const first = rep();
    expect((await send(a.admin, first)).status).toBe(200);
    const second = await send(a.admin, rep({ responseText: "другой текст" }));
    expect(second.status).toBe(429);
    expect(Number(second.retry)).toBeGreaterThanOrEqual(1);
    const dupRes = await send(a.admin, { ...first, reportId: uuid() });   // тот же текст — дубль отвечает и при занятом лимите (до его счёта), с номером первой записи
    expect(dupRes.status).toBe(200);
    expect(dupRes.body).toMatchObject({ ok: true, duplicate: true, id: expect.any(Number) });
    await clearRate();
    expect((await send(a.admin, { ...first, reportId: uuid() })).body).toMatchObject({ ok: true, duplicate: true, id: expect.any(Number) });
    expect(await count(a.id)).toBe(1);
    await clearRate();
    expect((await send(a.admin, rep({ responseText: "другой текст" }))).status).toBe(200);
    expect(await count(a.id)).toBe(2);
  });

  it("потолок суток: 21-й отчёт за сутки — 429", async () => {
    const a = await company();
    for (let i = 0; i < 20; i++) {
      await pg`delete from rate_limits where key like 'lk-support:%'`;   // минутное окно снимаем, суточное копится
      expect((await send(a.admin, rep({ responseText: `текст ${i}` }))).status, `i=${i}`).toBe(200);
    }
    await pg`delete from rate_limits where key like 'lk-support:%'`;
    expect((await send(a.admin, rep({ responseText: "лишний" }))).status).toBe(429);
    expect(await count(a.id)).toBe(20);
  });

  it("остановленной компании отправка разрешена", async () => {
    const a = await company(true);
    expect((await send(a.admin, rep())).status).toBe(200);
    expect(await count(a.id)).toBe(1);
  });

  it("уведомление — ВСЕМ админам с чатом (без повторов), короткое, без отчёта; notified_at поставлен", async () => {
    const a = await company();
    await pg`insert into lk_tg_contacts (phone, chat_id) values (${A1}, 111), (${A2}, 222)`;
    const r = await send(a.admin, rep());
    expect(r.body).toMatchObject({ ok: true, notified: true });
    const ls = await lines();
    expect(ls.map((l) => l.chat_id).sort()).toEqual([111, 222]);
    const t = String(ls[0]!.text);
    expect(t).toContain(a.id);
    expect(t).toContain(`№${r.body.id}`);
    expect(t).toContain("POST /api/lk/api-proverka/plans → 400");
    expect(t).not.toContain("not_plan");
    const [row] = await pg`select notified_at from partner_support_reports where id = ${Number(r.body.id)}`;
    expect(row!.notified_at).not.toBeNull();
  });

  it("нет чатов у админов или бот не настроен — запись есть, notified_at пуст, ответ notified:false", async () => {
    const a = await company();
    const r1 = await send(a.admin, rep());
    expect(r1.body).toMatchObject({ ok: true, notified: false });
    await clearRate();
    await pg`insert into lk_tg_contacts (phone, chat_id) values (${A1}, 111)`;
    delete process.env.LK_TG_OUTBOX;
    delete process.env.LK_TG_TOKEN;
    const r2 = await send(a.admin, rep({ responseText: "второй" }));
    expect(r2.body).toMatchObject({ ok: true, notified: false });
    const r = await pg`select notified_at from partner_support_reports where partner_id = ${a.id}`;
    expect(r.length).toBe(2);
    expect(r.every((x) => x.notified_at === null)).toBe(true);
    expect((await lines()).length).toBe(0);
  });

  it("слишком большое тело запроса — 413, записи нет", async () => {
    const a = await company();
    const r = await send(a.admin, rep({ responseText: "я".repeat(70000) }));
    expect(r.status).toBe(413);
    expect(await count(a.id)).toBe(0);
  });

  it("уборка: старше 90 дней удаляется, свежее остаётся; срок из SUPPORT_REPORTS_DAYS", async () => {
    const a = await company();
    const now = new Date();
    for (const [i, days] of [[1, 1], [2, 89], [3, 91], [4, 200]] as const) {
      await pg`insert into partner_support_reports (report_id, partner_id, body, body_sha, size_bytes, created_at)
        values (${uuid()}, ${a.id}, ${pg.json({ i })}, ${`sha${i}`}, 10, now() - make_interval(days => ${days}))`;
    }
    const { db } = await import("@/lib/db");
    const out = await db().transaction(async (tx) => L.rep.purgeSupportReports(tx, now, {}));
    expect(out).toEqual([{ kind: "partner_support_reports", days: 90, deleted: 2 }]);
    expect(await count(a.id)).toBe(2);
    expect(L.rep.supportDays({ SUPPORT_REPORTS_DAYS: "30" })).toBe(30);
    expect(L.rep.supportDays({ SUPPORT_REPORTS_DAYS: "0" })).toBe(90);
  });

  // Z3415 (план Астры №104): «один номер создаёт одну запись, повтор не дублирует отправку». Выше проверен повтор того же окна и того же текста; здесь — то, чего там нет:
  // номер чужой компании, тот же номер с другим текстом, регистр номера, двойной щелчок одновременно, недоставленное уведомление и ограничение самой базы.
  const parsed = (o: Record<string, unknown>) => {
    const p = parseReport(o);
    if (!p.ok) throw new Error(`отчёт не разобран: ${p.error}`);
    return p.r;
  };
  const idOf = (s: SaveOut): number => ("id" in s ? s.id : -1);

  it("номер отчёта считается внутри компании: тот же номер у другой компании — её собственная запись, чужой id не отдаётся", async () => {
    const a = await company();
    const b = await company();
    const body = rep();
    const ra = await send(a.admin, body);
    const rb = await send(b.admin, body);
    expect(ra).toMatchObject({ status: 200, body: { ok: true } });
    expect(rb).toMatchObject({ status: 200, body: { ok: true } });
    expect(ra.body.duplicate).toBeUndefined();
    expect(rb.body.duplicate).toBeUndefined();
    expect(rb.body.id).not.toBe(ra.body.id);
    expect(await count(a.id)).toBe(1);
    expect(await count(b.id)).toBe(1);
  });

  it("тот же номер с другим текстом — не вторая запись: «дубль» с id первой, запись не переписана, уведомление одно, лимит не тратится", async () => {
    const a = await company();
    await pg`insert into lk_tg_contacts (phone, chat_id) values (${A1}, 111)`;
    const body = rep();
    const first = await send(a.admin, body);
    expect(first.body).toMatchObject({ ok: true, notified: true });
    for (const t of ["правка один", "правка два"]) {
      const r = await send(a.admin, { ...body, responseText: t, note: t });
      expect(r.status).toBe(200);   // не 429: минутное окно первой отправки занято, а повтор его не считает
      expect(r.body).toEqual({ ok: true, duplicate: true, id: first.body.id, notified: true });
    }
    expect(await count(a.id)).toBe(1);
    expect((await lines()).length).toBe(1);
    const [row] = await pg`select body::text as t from partner_support_reports where partner_id = ${a.id}`;
    expect(String(row!.t)).toContain("not_plan");
    expect(String(row!.t)).not.toContain("правка");
  });

  it("регистр номера не важен: тот же номер заглавными буквами — тот же отчёт, в базе номер строчными", async () => {
    const a = await company();
    const id = "a1b2c3d4-e5f6-4a78-8b9c-0d1e2f3a4b5c";
    const first = await send(a.admin, rep({ reportId: id }));
    expect(first.status).toBe(200);
    const again = await send(a.admin, rep({ reportId: id.toUpperCase() }));
    expect(again.body).toMatchObject({ ok: true, duplicate: true, id: first.body.id });
    expect(await count(a.id)).toBe(1);
    const [row] = await pg`select report_id from partner_support_reports where partner_id = ${a.id}`;
    expect(row!.report_id).toBe(id);
  });

  it("двойной щелчок: три одинаковых запроса одновременно — одна запись и одно уведомление; остальные «дубль» или 429, но не вторая запись", async () => {
    const a = await company();
    await pg`insert into lk_tg_contacts (phone, chat_id) values (${A1}, 111)`;
    for (let i = 0; i < 5; i++) {
      await clearRate();
      const body = rep({ responseText: `одновременно ${i}` });   // текст у каждого круга свой: иначе дубль по тексту за 10 минут сработает уже на втором круге
      const sent = (await lines()).length;
      const out = await Promise.all([send(a.admin, body), send(a.admin, body), send(a.admin, body)]);
      const codes = out.map((r) => r.status);
      expect(codes.every((c) => c === 200 || c === 429), `круг ${i}: ${codes}`).toBe(true);
      expect(out.filter((r) => r.status === 200 && r.body.duplicate !== true), `круг ${i}: новых записей`).toHaveLength(1);
      for (const r of out.filter((x) => x.status === 200 && x.body.duplicate === true)) expect(r.body.id, `круг ${i}`).toBe(out.find((x) => x.status === 200 && x.body.duplicate !== true)!.body.id);
      expect(await count(a.id), `круг ${i}: записей`).toBe(i + 1);
      expect((await lines()).length, `круг ${i}: уведомлений`).toBe(sent + 1);
    }
  });

  it("недоставленное уведомление повтором не досылается: первый раз чатов нет — notified:false; когда чат появился, повтор — «дубль» без отправки", async () => {
    const a = await company();
    const body = rep();
    expect((await send(a.admin, body)).body).toMatchObject({ ok: true, notified: false });
    await pg`insert into lk_tg_contacts (phone, chat_id) values (${A1}, 111)`;
    const again = await send(a.admin, body);
    expect(again.body).toMatchObject({ ok: true, duplicate: true, notified: false });
    expect((await lines()).length).toBe(0);
    expect(await count(a.id)).toBe(1);
    const [row] = await pg`select notified_at from partner_support_reports where partner_id = ${a.id}`;
    expect(row!.notified_at).toBeNull();
  });

  it("saveReport при гонке: тот же номер с другим текстом (слепок не совпал) — «дубль» с id первой записи, не ошибка и не вторая запись; параллельно — то же", async () => {
    const a = await company();
    const r1 = parsed(rep({ responseText: "один" }));
    const s1 = await L.rep.saveReport(a.id, a.adminStaff, r1, "t");
    const s2 = await L.rep.saveReport(a.id, a.adminStaff, { ...r1, responseText: "два" }, "t");
    expect(s1).toMatchObject({ ok: true, duplicate: false });
    expect(s2).toMatchObject({ ok: true, duplicate: true, id: idOf(s1) });
    expect(await count(a.id)).toBe(1);
    for (let i = 0; i < 5; i++) {
      const base = parsed(rep({ responseText: `гонка а${i}` }));
      const [x, y] = await Promise.all([L.rep.saveReport(a.id, a.adminStaff, base, "t"), L.rep.saveReport(a.id, a.adminStaff, { ...base, responseText: `гонка б${i}` }, "t")]);
      const dups = [x, y].filter((s) => s.ok && s.duplicate);
      expect(dups, `круг ${i}`).toHaveLength(1);
      expect(idOf(x), `круг ${i}: один и тот же id`).toBe(idOf(y));
      expect(await count(a.id), `круг ${i}`).toBe(i + 2);
    }
  });

  it("ограничение самой базы: тот же номер в той же компании мимо кода не вставляется (23505), в другой компании — можно", async () => {
    const a = await company();
    const b = await company();
    const id = uuid();
    const ins = (pid: string, sha: string) => pg`insert into partner_support_reports (report_id, partner_id, body, body_sha, size_bytes) values (${id}, ${pid}, ${pg.json({ i: 1 })}, ${sha}, 10)`;
    await ins(a.id, "s1");
    await expect(ins(a.id, "s2")).rejects.toMatchObject({ code: "23505" });
    await ins(b.id, "s3");
    expect(await count(a.id)).toBe(1);
    expect(await count(b.id)).toBe(1);
  });
});
