import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// «Админ → карточка загрузки» и «Журнал просмотров» на НАСТОЯЩЕЙ Postgres (T-20261223-lk-dizajn, кадры 6, 6б, 9): только владелец, открытие карточки и показ
// ссылки агента пишутся в журнал просмотров, ключа нет нигде, кроме ответа «Показать»; старое задание — «не сохранялась»; истёкшее — «нет».
// Гоняется только при TEST_DATABASE_URL (CI — job с сервисом postgres), иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const KEY = "o".repeat(40);
const SECRET = Buffer.alloc(32, 7).toString("base64");
const P = "lkcd-";
const AGENT_KEY = "k".repeat(22);

type Lib = {
  card: typeof import("@/app/api/admin/uploads/[id]/route");
  link: typeof import("@/app/api/admin/uploads/[id]/link/route");
  event: typeof import("@/app/api/admin/uploads/[id]/event/route");
  views: typeof import("@/app/api/admin/views/route");
  session: typeof import("@/lib/admin/session");
  box: typeof import("@/lib/trial/key-box");
  ek: typeof import("@/lib/trial/edit-key");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

const owner = () => `${L.session.ADMIN_COOKIE}=${L.session.signAdminToken(Date.now())!}`;
const H = (cookie: string | null, extra: Record<string, string> = {}) => ({ headers: { ...(cookie ? { cookie } : {}), "x-forwarded-for": "198.51.100.7", "user-agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/131.0 Safari/537.36", ...extra } });
const ctx = (id: string) => ({ params: Promise.resolve({ id }) });
const getCard = (id: string, cookie: string | null = owner()) => L.card.GET(new Request(`https://x.test/api/admin/uploads/${id}`, H(cookie)), ctx(id));
const postLink = (id: string, cookie: string | null = owner(), extra: Record<string, string> = {}) =>
  L.link.POST(new Request(`https://x.test/api/admin/uploads/${id}/link`, { method: "POST", ...H(cookie, extra) }), ctx(id));
const postEvent = (id: string, action: unknown, cookie: string | null = owner()) =>
  L.event.POST(new Request(`https://x.test/api/admin/uploads/${id}/event`, { method: "POST", ...H(cookie, { "content-type": "application/json" }), body: JSON.stringify({ action }) }), ctx(id));
const getViews = (qs = "", cookie: string | null = owner()) => L.views.GET(new Request(`https://x.test/api/admin/views?${qs}`, H(cookie)));

type Card = {
  short: string; status: string; activation: string; agentLink: string; keysReadable: boolean; buyerUrl: string | null; partnerName: string | null; partnerRef: string | null;
  uploadIp: string | null; browser: string | null; confirmIp: string | null; accessUntil: string | null; expiresAt: string | null; daysLeft: number | null;
  steps: { label: string }[]; views: { action: string }[];
};
type Views = { items: { action: string; jobId: string | null; short: string | null; partnerName: string | null; count: number | null }[]; total: number; pages: number };

const jid = (s: string) => P + s.padEnd(17, "x");
type J = { status?: string; partner?: string | null; ref?: string | null; saved?: boolean; noKey?: boolean; expires?: string };
async function job(id: string, o: J = {}) {
  const hash = L.ek.editKeyHash(AGENT_KEY);
  await pg`insert into trial_jobs (id, status, partner_id, partner_ref, edit_key_hash, edit_key_enc, input_mime, input_bytes, listing_text, result_expires_at, started_at, finished_at)
    values (${id}, ${o.status ?? "done"}, ${o.partner ?? null}, ${o.ref ?? null}, ${o.noKey ? null : hash}, ${o.saved ? L.box.sealEditKey(id, AGENT_KEY, { TRIAL_KEY_SECRET: SECRET }) : null},
      'image/png', 10, 'СЕКРЕТНЫЙ ТЕКСТ ОБЪЯВЛЕНИЯ', now() + ${o.expires ?? "300 days"}::interval, now() - interval '1 minute', now())`;
}

describe.skipIf(!URL)("админка: карточка загрузки и журнал просмотров (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = KEY;
    process.env.TRIAL_KEY_SECRET = SECRET;
    process.env.TRIAL_ACCESS_LOG = "1";
    process.env.PARTNER_API = "1";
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
      card: await import("@/app/api/admin/uploads/[id]/route"),
      link: await import("@/app/api/admin/uploads/[id]/link/route"),
      event: await import("@/app/api/admin/uploads/[id]/event/route"),
      views: await import("@/app/api/admin/views/route"),
      session: await import("@/lib/admin/session"),
      box: await import("@/lib/trial/key-box"),
      ek: await import("@/lib/trial/edit-key"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from admin_audit_log where action like 'uploads.%' or action = 'lkcd.other'`; // журнал просмотров в тестовой базе общий: считаем только свои записи, чужие (кадры, другие тесты) убираем
    await pg`delete from trial_access_log where job_id like ${P + "%"}`;
    await pg`delete from trial_rebuilds where job_id like ${P + "%"}`;
    await pg`delete from trial_jobs where id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("без входа владельца — 404 у всех четырёх ручек; номер с мусором и чужого задания — тоже 404", async () => {
    const id = jid("a");
    await job(id, { saved: true });
    expect((await getCard(id, null)).status).toBe(404);
    expect((await postLink(id, null)).status).toBe(404);
    expect((await postEvent(id, "copy_buyer", null)).status).toBe(404);
    expect((await getViews("", null)).status).toBe(404);
    expect((await getCard("нет-такого")).status).toBe(404);
    expect((await getCard(jid("zzz"))).status).toBe(404);
    expect((await postLink(jid("zzz"))).status).toBe(404);
    expect((await postEvent(jid("zzz"), "copy_buyer")).status).toBe(404);
    const rows = await pg`select count(*)::int as n from admin_audit_log where detail->>'job' like ${P + "%"}`;
    expect(rows[0]!.n).toBe(0);
  });

  it("карточка: партнёр, объявление, ссылка покупателя, срок тура, путь задания; ключа и текста объявления в ответе нет", async () => {
    await pg`insert into partners (id, name, mode) values (${P + "p"}, 'Сайт «Квартиры 24»', 'live')`;
    const id = jid("b");
    await job(id, { partner: P + "p", ref: "KV-48213", saved: true });
    const r = await getCard(id);
    expect(r.status).toBe(200);
    const txt = await r.text();
    expect(txt).not.toContain(AGENT_KEY);
    expect(txt).not.toContain("СЕКРЕТНЫЙ");
    const c = JSON.parse(txt) as Card;
    expect(c.short).toBe(id.slice(0, 6));
    expect(c.partnerName).toBe("Сайт «Квартиры 24»");
    expect(c.partnerRef).toBe("KV-48213");
    expect(c.buyerUrl).toBe(`https://remont-lab.online/try/${id}`);
    expect(c.agentLink).toBe("saved");
    expect(c.keysReadable).toBe(true);
    expect(c.status).toBe("done");
    expect(c.activation).toBe("no");
    expect(c.daysLeft).toBeGreaterThanOrEqual(299);
    expect(c.steps.map((s) => s.label)).toEqual(["Принято в очередь", "Прочитана планировка", "Тур готов"]);
  });

  it("«Показать»: ссылка с ключом приходит один раз по кнопке; пишутся и журнал доступа (key_view), и журнал просмотров; чужой Origin — 403", async () => {
    const id = jid("c");
    await job(id, { saved: true });
    const bad = await postLink(id, owner(), { origin: "https://evil.test" });
    expect(bad.status).toBe(403);
    const r = await postLink(id);
    expect(r.status).toBe(200);
    expect(((await r.json()) as { agentUrl: string }).agentUrl).toBe(`https://remont-lab.online/try/${id}?k=${AGENT_KEY}`);
    const kv = await pg`select ip, user_agent from trial_access_log where job_id = ${id} and event = 'key_view'`;
    expect(kv.length).toBe(1);
    expect(kv[0]!.ip).toBe("198.51.100.7");
    const a = await pg`select action, partner_id, detail from admin_audit_log where detail->>'job' = ${id}`;
    expect(a.map((x) => x.action)).toEqual(["uploads.key_show"]);
    expect(JSON.stringify(a[0]!.detail)).not.toContain(AGENT_KEY);
    const c = JSON.parse(await (await getCard(id)).text()) as Card;
    expect(c.views.map((v) => v.action)).toContain("key_show");
  });

  it("старое задание: «не сохранялась» (409), без ключа правки — «open», истёкшее — «gone» (410) и нет ссылки покупателя", async () => {
    const old = jid("d");
    await job(old, { saved: false });
    expect(((await (await getCard(old)).json()) as Card).agentLink).toBe("not_saved");
    const r = await postLink(old);
    expect(r.status).toBe(409);
    expect(((await r.json()) as { error: string }).error).toBe("not_saved");

    const open = jid("e");
    await job(open, { noKey: true });
    expect(((await (await getCard(open)).json()) as Card).agentLink).toBe("open");

    const gone = jid("f");
    await job(gone, { saved: true, expires: "-1 day" });
    const g = (await (await getCard(gone)).json()) as Card;
    expect(g.agentLink).toBe("gone");
    expect(g.buyerUrl).toBeNull();
    expect((await postLink(gone)).status).toBe(410);
  });

  it("событие из браузера: только скопировал/открыл; всё остальное — 400; в журнал не пишется то, чего владелец не делал", async () => {
    const id = jid("g");
    await job(id);
    expect((await postEvent(id, "copy_buyer")).status).toBe(200);
    expect((await postEvent(id, "copy_agent")).status).toBe(200);
    expect((await postEvent(id, "open_buyer")).status).toBe(200);
    expect((await postEvent(id, "key_show")).status).toBe(400);
    expect((await postEvent(id, "open")).status).toBe(400);
    expect((await postEvent(id, 5)).status).toBe(400);
    const a = await pg`select action from admin_audit_log where detail->>'job' = ${id} order by id`;
    expect(a.map((x) => x.action)).toEqual(["uploads.copy_buyer", "uploads.copy_agent", "uploads.open_buyer"]);
  });

  it("открытие карточки пишется один раз в минуту (обновление страницы не плодит записи)", async () => {
    const id = jid("h");
    await job(id);
    await getCard(id);
    await getCard(id);
    await getCard(id);
    const a = await pg`select action from admin_audit_log where detail->>'job' = ${id}`;
    expect(a.map((x) => x.action)).toEqual(["uploads.open"]);
  });

  it("журнал просмотров: новые первыми, партнёр, поиск по номеру и партнёру, фильтр по действию; выгрузка списка — тоже запись", async () => {
    await pg`insert into partners (id, name, mode) values (${P + "p"}, 'Дом и Ремонт', 'live')`;
    const a = jid("i");
    const b = jid("j");
    await job(a, { partner: P + "p", saved: true });
    await job(b);
    await getCard(a);
    await postLink(a);
    await postEvent(a, "copy_buyer");
    await getCard(b);
    await pg`insert into admin_audit_log (action, detail) values ('uploads.export', '{"rows": 12}'::jsonb), ('lkcd.other', '{"x": 1}'::jsonb)`;
    const all = (await (await getViews("")).json()) as Views;
    expect(all.items.map((i) => i.action)).toEqual(["export", "open", "copy_buyer", "key_show", "open"]);
    expect(all.items[0]!.count).toBe(12);
    expect(all.items[0]!.jobId).toBeNull();
    expect(all.total).toBe(5);
    expect(all.items[3]!.partnerName).toBe("Дом и Ремонт");
    expect(all.items[3]!.short).toBe(a.slice(0, 6));
    const byJob = (await (await getViews(`q=${a.slice(0, 8)}`)).json()) as Views;
    expect(byJob.items.map((i) => i.action)).toEqual(["copy_buyer", "key_show", "open"]);
    const byPartner = (await (await getViews("q=дом")).json()) as Views;
    expect(byPartner.total).toBe(3);
    const only = (await (await getViews("action=key_show")).json()) as Views;
    expect(only.items.map((i) => i.action)).toEqual(["key_show"]);
    expect(((await (await getViews("action=bogus")).json()) as Views).total).toBe(5);
    expect(((await (await getViews("page=9")).json()) as Views & { page: number }).page).toBe(1);
  });
});
