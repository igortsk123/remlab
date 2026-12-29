import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Номер администратора на странице входа ПАРТНЁРА (Z144, владелец TG 5995/5996: ввёл номер администратора и постоянный код на /lk/vhod — «Неверный телефон или код»).
// Правило: номер из `ADMIN_PHONES` на входе партнёра + верный код (из бота или из `ADMIN_CODES`) → cookie «Админ» и переход в «Партнёры».
// Без утечки: неверный код, чужой номер, номер партнёра и номер администратора отвечают и считаются одинаково; запрос кода отвечает одинаково.
// Телеграм подменён. Гоняется только при TEST_DATABASE_URL.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "lkad-";
const PHONE_PREFIX = "7997";

type Lib = {
  login: typeof import("@/app/api/lk/login/route");
  verify: typeof import("@/app/api/lk/login/verify/route");
  access: typeof import("@/lib/admin/login-access");
  adm: typeof import("@/lib/admin/session");
  lk: typeof import("@/lib/lk/session");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

type Sent = { chat_id: number; text: string };
const sent: Sent[] = [];
const realFetch = globalThis.fetch;

let ipSeq = 0;
const ip = () => `198.53.${1 + Math.floor(ipSeq / 250) % 250}.${1 + (ipSeq++ % 250)}`;
let seq = 0;
const newPhone = (): string => `${PHONE_PREFIX}${String(Date.now() % 10_000).padStart(4, "0")}${String(seq++).padStart(3, "0")}`;
const pretty = (p: string) => `+${p[0]} ${p.slice(1, 4)} ${p.slice(4, 7)}-${p.slice(7, 9)}-${p.slice(9)}`;
const post = (route: { POST: (r: Request) => Promise<Response> }, url: string, body: unknown, addr = ip()) =>
  route.POST(new Request(url, { method: "POST", headers: { "content-type": "application/json", "x-forwarded-for": addr }, body: JSON.stringify(body) }));
const ask = (phone: unknown, addr = ip()) => post(L.login, "https://x.test/api/lk/login", { phone }, addr);
const enter = (phone: unknown, code: unknown, kind: string, addr = ip()) => post(L.verify, "https://x.test/api/lk/login/verify", { phone, code, kind }, addr);
const cookieOf = (r: Response): { name: string; value: string } | null => {
  const sc = r.headers.get("set-cookie");
  if (!sc) return null;
  const [name, ...v] = sc.split(";")[0]!.split("=");
  return { name: name!, value: v.join("=") };
};
const codeSentTo = (chat: number, re: RegExp): string => {
  const m = [...sent].reverse().find((x) => x.chat_id === chat && re.test(x.text));
  const c = m && /<code>(\d{6})<\/code>/.exec(m.text)?.[1];
  if (!c) throw new Error("нет кода для чата " + chat);
  return c;
};
let chatSeq = 900_000;
const newChat = () => ++chatSeq;
const connect = (phone: string, chat: number) => pg`insert into lk_tg_contacts (phone, chat_id) values (${phone}, ${chat}) on conflict (phone, chat_id) do update set created_at = now()`;
const admins = (phones: string[], codes: Record<string, string> = {}) => {
  process.env.ADMIN_PHONES = phones.join(",");
  process.env.ADMIN_CODES = Object.entries(codes).map(([p, c]) => `${p}:${c}`).join(",");
};
async function partner(id: string, name: string, phone: string) {
  await pg`insert into partners (id, name, mode, phone, stopped) values (${id}, ${name}, 'live', ${phone}, false)`;
}
const wrongCode = (right: string) => (right === "000000" ? "111111" : "000000");

describe.skipIf(!URL)("вход партнёра: номер администратора → «Админ» (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = OWN;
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
      login: await import("@/app/api/lk/login/route"),
      verify: await import("@/app/api/lk/login/verify/route"),
      access: await import("@/lib/admin/login-access"),
      adm: await import("@/lib/admin/session"),
      lk: await import("@/lib/lk/session"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from rate_limits where key like 'lk-login:%' or key like 'lk-verify:%'`;
    await pg`delete from lk_login_fails`;
    await pg`delete from admin_login_codes`;
    await pg`delete from lk_login_codes where staff_id in (select id from partner_staff where partner_id like ${P + "%"})`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from admin_audit_log where partner_id like ${P + "%"} or action like 'admin.login%'`;
    await pg`delete from partners where id like ${P + "%"}`;
    await pg`delete from lk_tg_contacts where phone like ${PHONE_PREFIX + "%"}`;
    sent.length = 0;
  };
  beforeEach(async () => {
    await clean();
    process.env.LK_TG_TOKEN = "123:TEST";
    admins([]);
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: unknown, init?: { body?: string }) => {
        if (String(input).startsWith("https://api.telegram.org/")) {
          sent.push(JSON.parse(init?.body ?? "{}") as Sent);
          return new Response(JSON.stringify({ ok: true }), { headers: { "content-type": "application/json" } });
        }
        return realFetch(input as Request);
      }),
    );
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    delete process.env.LK_TG_TOKEN;
    delete process.env.ADMIN_PHONES;
    delete process.env.ADMIN_CODES;
  });
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("постоянный код администратора на входе партнёра → cookie «Админ» (не партнёра) и переход в «Партнёры»", async () => {
    const phone = newPhone();
    admins([phone], { [phone]: "123456" });
    const r = await enter(pretty(phone), "123456", "perm");
    expect(r.status).toBe(200);
    expect(await r.json()).toEqual({ ok: true, next: "/admin/partners" });
    const c = cookieOf(r)!;
    expect(c.name).toBe(L.adm.ADMIN_COOKIE);
    expect(L.adm.verifyAdminToken(c.value, Date.now())).toBe(true);
    expect(r.headers.get("set-cookie")).toMatch(/HttpOnly; SameSite=Lax; Max-Age=7200/);
    expect(r.headers.get("set-cookie")).not.toContain(L.lk.LK_COOKIE);
  });

  it("код из бота: запрос на входе партнёра ушёл в чат администратора, ответ экрану «sent»; код входит в «Админ» и разовый", async () => {
    const phone = newPhone();
    const chat = newChat();
    admins([phone]);
    await connect(phone, chat);
    const r = await ask(pretty(phone));
    expect(r.status).toBe(200);
    expect(await r.json()).toEqual({ state: "sent" });
    const code = codeSentTo(chat, /Код для входа в «Админ»/);
    const ok = await enter(phone, code, "tg");
    expect(ok.status).toBe(200);
    expect(await ok.json()).toEqual({ ok: true, next: "/admin/partners" });
    expect(L.adm.verifyAdminToken(cookieOf(ok)!.value, Date.now())).toBe(true);
    expect((await enter(phone, code, "tg")).status).toBe(401);
  });

  it("без утечки: неверный код у администратора, у чужого номера и у номера партнёра — одинаковые ответ и тело, куки нет; верный постоянный код чужого номера — тоже нет", async () => {
    const adminP = newPhone();
    const partnerP = newPhone();
    const stranger = newPhone();
    admins([adminP], { [adminP]: "123456" });
    await partner(P + "a", "Партнёр", partnerP);
    const bad = [];
    for (const p of [adminP, partnerP, stranger]) {
      const r = await enter(p, wrongCode("123456"), "perm");
      expect(r.headers.get("set-cookie")).toBeNull();
      bad.push({ status: r.status, body: await r.json() });
    }
    expect(bad[0]).toEqual({ status: 401, body: { error: "bad" } });
    expect(bad[1]).toEqual(bad[0]);
    expect(bad[2]).toEqual(bad[0]);
    const other = await enter(stranger, "123456", "perm");   // код администратора с чужим номером не входит никуда
    expect(other.status).toBe(401);
    expect(other.headers.get("set-cookie")).toBeNull();
  });

  it("запрос кода: для администратора, для партнёра и для чужого номера ответ одинаковый; чужому и неподключённому ничего не шлётся", async () => {
    const adminP = newPhone();
    const partnerP = newPhone();
    const stranger = newPhone();
    admins([adminP]);
    await partner(P + "b", "Партнёр", partnerP);
    await connect(adminP, newChat());
    await connect(stranger, newChat());
    const out = [];
    for (const p of [adminP, partnerP, stranger]) {
      const r = await ask(p);
      out.push({ status: r.status, body: await r.json() });
    }
    expect(out).toEqual([{ status: 200, body: { state: "sent" } }, { status: 200, body: { state: "sent" } }, { status: 200, body: { state: "sent" } }]);
    expect(sent).toHaveLength(1);   // ушло одно — настоящему администратору с подключённым ботом
  });

  it("партнёр входит как прежде своим кодом (cookie партнёра); номер, которого нет в ADMIN_PHONES, администратором не становится", async () => {
    const phone = newPhone();
    await partner(P + "c", "Постоянный", phone);
    const code = ((await L.access.issueAccessCode(P + "c", "t")) as { code: string }).code;
    admins([newPhone()]);
    const ok = await enter(phone, code, "perm");
    expect(ok.status).toBe(200);
    expect(await ok.json()).toEqual({ ok: true, next: "/lk/limit" });
    expect(cookieOf(ok)!.name).toBe(L.lk.LK_COOKIE);
  });

  it("список ADMIN_PHONES пуст — номер ведёт себя как любой чужой: 401, без куки", async () => {
    const phone = newPhone();
    admins([], {});
    process.env.ADMIN_CODES = `${phone}:123456`;
    const r = await enter(phone, "123456", "perm");
    expect(r.status).toBe(401);
    expect(r.headers.get("set-cookie")).toBeNull();
  });

  it("пять неверных подряд с одного адреса закрывают вход на 15 минут одинаково для администратора и чужого номера; чужой адрес администратора не закрывает", async () => {
    const adminP = newPhone();
    const stranger = newPhone();
    admins([adminP], { [adminP]: "123456" });
    const run = async (p: string, addr: string) => {
      const out: number[] = [];
      for (let i = 0; i < 5; i++) out.push((await enter(p, wrongCode("123456"), "perm", addr)).status);
      return out;
    };
    const mine = ip();
    expect(await run(adminP, mine)).toEqual([401, 401, 401, 401, 429]);
    expect(await run(stranger, ip())).toEqual([401, 401, 401, 401, 429]);
    expect((await enter(adminP, "123456", "perm", mine)).status).toBe(429);
    expect((await enter(adminP, "123456", "perm", ip())).status).toBe(200);
  });
});
