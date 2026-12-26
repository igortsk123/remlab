import { promises as fs } from "node:fs";
import path from "node:path";
import { randomBytes } from "node:crypto";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Хвост проверки API r11 (Z130, дыры 7–9) на НАСТОЯЩЕЙ Postgres (только при TEST_DATABASE_URL):
// 7 — бухгалтеру кабинета нельзя ключи и вебхук (403), счета и лимит можно;
// 8 — «сменить и отозвать старый сейчас» (одна подпись, не две); подставное имя по DNS не берём и при смене адреса;
// 9 — «Выйти» из «Админ» отзывает вход: прежняя cookie больше не проходит.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const SERVER_KEY = randomBytes(32).toString("base64");
const P = "lkz130-";

type Lib = {
  keys: typeof import("@/app/api/lk/keys/route");
  one: typeof import("@/app/api/lk/keys/[id]/route");
  hook: typeof import("@/app/api/lk/webhook/route");
  limit: typeof import("@/app/api/lk/limit/route");
  lk: typeof import("@/lib/lk/session");
  keysLib: typeof import("@/lib/lk/keys");
  wh: typeof import("@/lib/partner-api/webhook");
  adm: typeof import("@/lib/admin/session");
  enter: typeof import("@/app/admin/enter/route");
  exit: typeof import("@/app/admin/exit/route");
  partners: typeof import("@/app/api/admin/partners/route");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

const ip = () => `192.0.2.${1 + Math.floor(Math.random() * 250)}`;
const hdr = (cookie: string, extra: Record<string, string> = {}) => ({ "content-type": "application/json", "x-forwarded-for": ip(), cookie, ...extra });
const create = (cookie: string) => L.keys.POST(new Request("https://x.test/api/lk/keys", { method: "POST", headers: hdr(cookie), body: JSON.stringify({ label: "k" }) }));
const putUrl = (cookie: string, url: string) => L.hook.PUT(new Request("https://x.test/api/lk/webhook", { method: "PUT", headers: hdr(cookie), body: JSON.stringify({ url }) }));
const rotate = (cookie: string, body: unknown = {}) => L.hook.POST(new Request("https://x.test/api/lk/webhook", { method: "POST", headers: hdr(cookie), body: JSON.stringify(body) }));

async function make(role: "admin" | "accountant"): Promise<{ id: string; cookie: string }> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email) values (${id}, ${"Хвост Z130 " + id}, 'test', ${`${id}@z130.example`})`;
  const [s] = await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${`${id}@z130.example`}, ${role}) returning id`;
  return { id, cookie: `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s!.id), Date.now())!}` };
}

describe.skipIf(!URL)("кабинет и «Админ»: хвост проверки API (дыры 7–9, real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = OWN;
    process.env.PARTNER_API = "1";
    process.env.PARTNER_SECRET_KEY = SERVER_KEY;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      keys: await import("@/app/api/lk/keys/route"),
      one: await import("@/app/api/lk/keys/[id]/route"),
      hook: await import("@/app/api/lk/webhook/route"),
      limit: await import("@/app/api/lk/limit/route"),
      lk: await import("@/lib/lk/session"),
      keysLib: await import("@/lib/lk/keys"),
      wh: await import("@/lib/partner-api/webhook"),
      adm: await import("@/lib/admin/session"),
      enter: await import("@/app/admin/enter/route"),
      exit: await import("@/app/admin/exit/route"),
      partners: await import("@/app/api/admin/partners/route"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    // Вся очередь, не только наши строки: база общая, под замком (`lockTrialDb`) нас никто не ждёт, а чужие «ждущие» остатки других файлов
    // съедают 50 строк прохода `flushPartnerWebhooks` — наше сообщение не берётся, `calls` пуст (красный CI 1bfb4169, Z130). Так же чистит `partner-webhook-db`.
    await pg`delete from partner_webhook_outbox`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partner_keys where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
    await pg`delete from rate_limits where key like 'admin-enter:%' or key like 'admin-verify:%'`;
    await pg`delete from lk_login_fails where who like 'a:%' or who like 'q:%'`;
    await pg`delete from admin_revoked_sessions`;
  };
  beforeEach(clean);
  afterAll(async () => {
    delete process.env.PARTNER_SECRET_KEY;
    delete process.env.ADMIN_PHONES;
    delete process.env.ADMIN_CODES;
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  // ── дыра 7 ──
  it("бухгалтер: ключи и вебхук — 403 и ничего не меняется; лимит — 200; администратор тех же дел — может", async () => {
    const adm = await make("admin");
    const acc = await make("accountant");
    for (const [name, res] of [
      ["создать ключ", await create(acc.cookie)],
      ["сохранить адрес", await putUrl(acc.cookie, "https://example.com/h")],
      ["сменить секрет", await rotate(acc.cookie)],
    ] as const) {
      expect([name, res.status]).toEqual([name, 403]);
      expect(await res.json()).toEqual({ error: "forbidden_role" });
    }
    expect(await pg`select 1 from partner_keys where partner_id = ${acc.id}`).toHaveLength(0);
    expect((await pg`select webhook_url from partners where id = ${acc.id}`)[0]!.webhook_url).toBeNull();
    const k = ((await (await create(adm.cookie)).json()) as { key: string }).key;
    expect(k).toMatch(/^rl_test_/);
    const id = ((await (await L.keys.GET(new Request("https://x.test/api/lk/keys", { headers: { cookie: adm.cookie } }))).json()) as { keys: { id: string }[] }).keys[0]!.id;
    const del = (cookie: string) => L.one.DELETE(new Request(`https://x.test/api/lk/keys/${id}`, { method: "DELETE", headers: hdr(cookie) }), { params: Promise.resolve({ id }) });
    expect((await del(acc.cookie)).status).toBe(403);   // и отозвать ключ бухгалтер не может (и чужой ключ — тем более не найдёт)
    expect((await L.limit.GET(new Request("https://x.test/api/lk/limit", { headers: { cookie: acc.cookie } }))).status).toBe(200);
    expect((await putUrl(adm.cookie, "https://example.com/h")).status).toBe(200);
  });

  // ── дыра 8 ──
  it("«сменить и отозвать старый сейчас»: подпись одна, прежний секрет не работает; обычная смена — две подписи", async () => {
    const a = await make("admin");
    const first = ((await (await putUrl(a.cookie, "https://example.com/hook")).json()) as { secret: string }).secret;
    const env = { ...process.env, PARTNER_SECRET_KEY: SERVER_KEY } as NodeJS.ProcessEnv;
    const send = async (ev: string) => {
      await pg`insert into partner_webhook_outbox (event_id, partner_id, type, payload) values (${ev}, ${a.id}, 'limit.low', '{}')`;
      const calls: { headers: Record<string, string>; body: string }[] = [];
      // ждём ИМЕННО свою отправку: проход берёт не больше 50 строк, лишние строки в очереди не должны ронять тест; не ушло за 5 проходов — ясная ошибка
      for (let i = 0; i < 5 && !calls.some((c) => c.headers["webhook-id"] === ev); i++) {
        await L.wh.flushPartnerWebhooks(new Date(), async (_u, body, headers) => { calls.push({ headers, body }); return { status: 200 }; }, env);
      }
      const mine = calls.find((c) => c.headers["webhook-id"] === ev);
      if (!mine) throw new Error(`сообщение ${ev} не отправлено за 5 проходов (отправлено: ${calls.length})`);
      return mine;
    };
    const s2 = ((await (await rotate(a.cookie)).json()) as { secret: string }).secret;   // обычная смена
    const c1 = await send("msg_two");
    expect(c1.headers["webhook-signature"]!.split(" ")).toHaveLength(2);
    const s3 = ((await (await rotate(a.cookie, { revokeOld: true })).json()) as { secret: string }).secret;
    expect(new Set([first, s2, s3]).size).toBe(3);
    const c2 = await send("msg_one");
    const sigs = c2.headers["webhook-signature"]!.split(" ");
    expect(sigs).toEqual([L.wh.signOne(s3, c2.headers["webhook-id"]!, Number(c2.headers["webhook-timestamp"]), c2.body)]);   // только новая; s2 прежняя — молчит
    const [row] = await pg`select webhook_secret_prev_enc as prev from partners where id = ${a.id}`;
    expect(row!.prev).toBeNull();   // и прежний шифр стёрт
    expect(JSON.stringify(await (await L.keys.GET(new Request("https://x.test/api/lk/keys", { headers: { cookie: a.cookie } }))).json())).toContain('"prevUntil":null');
  });

  it("адрес с подставным именем (ведёт на 127.0.0.1 по DNS) не принимается и при смене адреса, когда секрет уже выдан; честное имя — принимается", async () => {
    const a = await make("admin");
    await putUrl(a.cookie, "https://example.com/hook");   // секрет выдан
    const inside = ((_h: string, _o: unknown, cb: (e: null, list: { address: string; family: number }[]) => void) => cb(null, [{ address: "127.0.0.1", family: 4 }])) as never;
    const outside = ((_h: string, _o: unknown, cb: (e: null, list: { address: string; family: number }[]) => void) => cb(null, [{ address: "93.184.216.34", family: 4 }])) as never;
    expect(await L.keysLib.saveWebhookUrl(a.id, "https://127.0.0.1.nip.io/h", process.env, inside)).toEqual({ ok: false, error: "bad_url" });
    expect((await pg`select webhook_url from partners where id = ${a.id}`)[0]!.webhook_url).toBe("https://example.com/hook");
    expect(await L.keysLib.saveWebhookUrl(a.id, "https://hooks.partner.example/h", process.env, outside)).toEqual({ ok: true });
    expect((await pg`select webhook_url from partners where id = ${a.id}`)[0]!.webhook_url).toBe("https://hooks.partner.example/h");
  });

  it("стенд: адрес приёмника из PARTNER_WEBHOOK_INTERNAL_ALLOW принимается и при смене адреса (секрет уже выдан), хотя имя ведёт внутрь; такое же имя вне списка — нет", async () => {
    const a = await make("admin");
    await putUrl(a.cookie, "https://example.com/hook");   // секрет выдан → путь «смена адреса» (проверка имени по DNS)
    const inside = ((_h: string, _o: unknown, cb: (e: null, list: { address: string; family: number }[]) => void) => cb(null, [{ address: "172.20.0.5", family: 4 }])) as never;
    const env = { ...process.env, PARTNER_WEBHOOK_INTERNAL_ALLOW: "app:8443" };
    expect(await L.keysLib.saveWebhookUrl(a.id, "https://app:8443/hook", env, inside)).toEqual({ ok: true });
    expect((await pg`select webhook_url from partners where id = ${a.id}`)[0]!.webhook_url).toBe("https://app:8443/hook");
    expect(await L.keysLib.saveWebhookUrl(a.id, "https://app:9999/hook", env, inside)).toEqual({ ok: false, error: "bad_url" });   // чужой порт — нет
    expect(await L.keysLib.saveWebhookUrl(a.id, "https://127.0.0.1.nip.io/h", env, inside)).toEqual({ ok: false, error: "bad_url" });   // список не пуст, но имя не из него и ведёт внутрь — проверка по DNS остаётся
    expect(await L.keysLib.saveWebhookUrl(a.id, "https://app:8443/hook", { ...process.env, PARTNER_WEBHOOK_INTERNAL_ALLOW: "" }, inside)).toEqual({ ok: false, error: "bad_url" });   // прод: список пуст — нет
  });

  // ── дыра 9 ──
  // Вход в «Админ» по телефону (Z144): постоянный код администратора из ADMIN_CODES; ключа владельца ручка не принимает.
  const ADMIN_PHONE = "79990000144";
  const ADMIN_CODE = "246810";
  const owner = (code = ADMIN_CODE) => new Request("https://x.test/admin/enter", {
    method: "POST",
    headers: { "content-type": "application/json", "x-forwarded-for": ip() },
    body: JSON.stringify({ action: "verify", phone: ADMIN_PHONE, code, kind: "perm" }),
  });
  const login = async (): Promise<string> => {
    process.env.ADMIN_PHONES = ADMIN_PHONE;
    process.env.ADMIN_CODES = `${ADMIN_PHONE}:${ADMIN_CODE}`;
    const r = await L.enter.POST(owner());
    expect(r.status).toBe(200);
    return (r.headers.get("set-cookie") ?? "").split(";")[0]!.split("=").slice(1).join("=");
  };
  const asAdmin = (token: string) => new Request("https://x.test/api/admin/partners", { headers: { cookie: `${L.adm.ADMIN_COOKIE}=${token}` } });
  const exit = (token: string, extra: Record<string, string> = {}) =>
    L.exit.POST(new Request("https://x.test/admin/exit", { method: "POST", headers: { cookie: `${L.adm.ADMIN_COOKIE}=${token}`, ...extra } }));

  it("вход живёт 2 часа; «Выйти» отзывает его: прежняя cookie не проходит ни в ручках, ни в проверке; другой вход цел", async () => {
    expect(L.adm.ADMIN_TTL_MS).toBe(2 * 3600_000);
    const t1 = await login();
    await new Promise((r) => setTimeout(r, 5));   // подпись входа зависит от времени в мс: второй вход — другой
    const t2 = await login();
    expect(t1).not.toBe(t2);
    expect(await L.adm.adminTokenLive(t1, Date.now())).toBe(true);
    expect((await L.partners.GET(asAdmin(t1))).status).not.toBe(404);
    const out = await exit(t1);
    expect(out.status).toBe(303);
    expect(out.headers.get("set-cookie")).toMatch(/Max-Age=0/);
    expect(await L.adm.adminTokenLive(t1, Date.now())).toBe(false);   // та же подпись, срок не вышел, но вход отозван
    expect(L.adm.verifyAdminToken(t1, Date.now())).toBe(true);        // сама подпись по-прежнему верна — отзыв держится в базе
    expect((await L.partners.GET(asAdmin(t1))).status).toBe(404);
    expect(await L.adm.adminTokenLive(t2, Date.now())).toBe(true);
    expect((await L.partners.GET(asAdmin(t2))).status).not.toBe(404);
  });

  it("чужая страница «выйти» не вызывает (403, вход цел); просроченное и чужое в список отозванных не пишется; сбой базы при проверке — не пускаем", async () => {
    const t = await login();
    const evil = await exit(t, { origin: "https://evil.example" });
    expect(evil.status).toBe(403);
    expect(await L.adm.adminTokenLive(t, Date.now())).toBe(true);
    expect(await L.adm.revokeAdminToken("мусор", Date.now())).toBe(false);
    expect(await L.adm.revokeAdminToken(t, Date.now() + L.adm.ADMIN_TTL_MS + 1)).toBe(false);
    expect(await pg`select 1 from admin_revoked_sessions`).toHaveLength(0);
    expect(await L.adm.adminTokenLive(t, Date.now(), process.env, async () => { throw new Error("db down"); })).toBe(false);
  });
});
