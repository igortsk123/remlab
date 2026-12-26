import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// «Админ → Партнёры» на НАСТОЯЩЕЙ Postgres (T-20261223-lk-dizajn, кадр 8): ручка видна только владельцу, остаток и статусы из журнала,
// в ответе нет почты партнёра, письмо при 15 % не уходит при выключенном переключателе (а «лимит истёк» уходит).
// Гоняется только при TEST_DATABASE_URL (CI — job с сервисом postgres), иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const KEY = "o".repeat(40);
const P = "lkadm-";

type Lib = {
  route: typeof import("@/app/api/admin/partners/route");
  session: typeof import("@/lib/admin/session");
  mail: typeof import("@/lib/partner-api/limit-mail");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

const ask = (cookie?: string) => L.route.GET(new Request("https://x.test/api/admin/partners", { headers: cookie ? { cookie } : {} }));
const owner = () => `${L.session.ADMIN_COOKIE}=${L.session.signAdminToken(Date.now())!}`;

async function partner(id: string, o: { size?: number; used?: number; mode?: "test" | "live"; stopped?: boolean; lowMail?: boolean; email?: string } = {}) {
  await pg`insert into partners (id, name, mode, stopped, low_mail, email) values (${P + id}, ${"Партнёр " + id}, ${o.mode ?? "test"}, ${o.stopped ?? false}, ${o.lowMail ?? true}, ${o.email ?? null})`;
  if (o.size) await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${P + id}, ${o.mode === "live" ? "paid" : "test"}, ${o.size}, ${o.mode === "live" ? 120 : null})`;
  if (o.used) {
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) select ${P + id}, 'reserve', -1, ${P + id + "-j"} || g from generate_series(1, ${o.used}) g`;
  }
}

describe.skipIf(!URL)("админка: партнёры (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = KEY;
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
      route: await import("@/app/api/admin/partners/route"),
      session: await import("@/lib/admin/session"),
      mail: await import("@/lib/partner-api/limit-mail"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_topup_requests where partner_id like ${P + "%"}`;
    await pg`delete from partner_webhook_outbox where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();   // замок взят — значит подключение есть
    await pg?.end();
    await dbLock?.release();
  });

  it("без входа владельца ручка отвечает 404, с чужой cookie — тоже", async () => {
    await partner("a", { size: 10 });
    expect((await ask()).status).toBe(404);
    expect((await ask("lk_admin=1800000000000." + "0".repeat(64))).status).toBe(404);
    expect((await ask(owner())).status).toBe(200);
  });

  it("остаток, размер и статусы считаются по журналу; почты партнёра в ответе нет", async () => {
    await partner("a", { size: 10, used: 3, email: "a@secret.example" });
    await partner("b", { size: 250, used: 236, mode: "live" });
    await partner("c", { size: 10, used: 10 });
    await partner("d", { size: 100, mode: "live", stopped: true });
    const body = await (await ask(owner())).text();
    expect(body).not.toContain("secret.example");
    expect(body).not.toContain("@");
    const list = (JSON.parse(body) as { partners: { id: string; size: number; remaining: number; status: string; mode: string; left: string }[] }).partners.filter((p) => p.id.startsWith(P));
    const by = Object.fromEntries(list.map((p) => [p.id.slice(P.length), p]));
    expect(by.a).toMatchObject({ size: 10, remaining: 7, status: "active", mode: "test" });
    expect(by.b).toMatchObject({ size: 250, remaining: 14, status: "low", mode: "live" });
    expect(by.c).toMatchObject({ size: 10, remaining: 0, status: "exhausted", left: "—" });
    expect(by.d).toMatchObject({ size: 100, remaining: 100, status: "stopped" });
    expect(by.a!.left).toBe("≈ 33 дн.");   // 3 задания за 14 дней: 7 / (3 / 14) ≈ 33
  });

  it("письмо при 15 % при выключенном переключателе не шлём (off), «лимит истёк» — шлём", async () => {
    await partner("m", { size: 10, lowMail: false, email: "m@example.test" });
    await pg`insert into partner_webhook_outbox (event_id, partner_id, type, payload, mail_status) values
      (${P + "ev-low"}, ${P + "m"}, 'limit.low', ${pg.json({ remaining: 1, lastTopup: 10 })}, 'pending'),
      (${P + "ev-out"}, ${P + "m"}, 'limit.exhausted', ${pg.json({ remaining: 0, lastTopup: 10 })}, 'pending')`;
    const sent: string[] = [];
    await L.mail.flushPartnerMails(new Date(Date.now() + 1000), async (to, subject) => {
      if (to === "m@example.test") sent.push(subject);   // чужие письма из общей базы не считаем
      return true;
    }, { PARTNER_API: "1" });
    expect(sent).toHaveLength(1);
    expect(sent[0]).toContain("исчерпан");
    const st = await pg`select type, mail_status from partner_webhook_outbox where partner_id = ${P + "m"} order by type`;
    expect(Object.fromEntries(st.map((x) => [x.type, x.mail_status]))).toEqual({ "limit.exhausted": "sent", "limit.low": "off" });
  });

  it("дыра 6: письмо «необычный расход» (80 % суточного потолка) шлём и при выключенном переключателе 15 %; в тексте — сколько принято и потолок", async () => {
    await partner("u", { size: 10, lowMail: false, email: "u@example.test" });
    await pg`insert into partner_webhook_outbox (event_id, partner_id, type, payload, mail_status) values
      (${P + "ev-un"}, ${P + "u"}, 'limit.unusual', ${pg.json({ usedToday: 16, dailyCap: 20 })}, 'pending')`;
    const sent: string[] = [];
    await L.mail.flushPartnerMails(new Date(Date.now() + 1000), async (to, subject, text) => {
      if (to === "u@example.test") sent.push(`${subject}|${text}`);
      return true;
    }, { PARTNER_API: "1" });
    expect(sent).toHaveLength(1);
    expect(sent[0]).toContain("16 из 20");
    expect(sent[0]).toContain("daily_cap");
    expect((await pg`select mail_status from partner_webhook_outbox where partner_id = ${P + "u"}`)[0]!.mail_status).toBe("sent");
  });

  it("Z152: в списке видно суточный потолок только заданный владельцем руками; не задан — null, потолка нет (никакого «по умолчанию»)", async () => {
    await partner("c1", { size: 500 });
    await partner("c2", { size: 10 });
    await pg`update partners set daily_cap = 7 where id = ${P + "c1"}`;
    const j = (await (await ask(owner())).json()) as { partners: { id: string; dailyCap: number | null; dailyDefault?: number }[] };
    const by = Object.fromEntries(j.partners.map((x) => [x.id, x]));
    expect(by[P + "c1"]).toMatchObject({ dailyCap: 7 });
    expect(by[P + "c2"]!.dailyCap).toBeNull();
    expect(by[P + "c2"]).not.toHaveProperty("dailyDefault");   // числа «по умолчанию» больше нет
  });

  it("заявка партнёра на пополнение видна в списке, пока открыта; закрытая не показывается", async () => {
    await partner("q", { size: 10 });
    await partner("n", { size: 10 });
    await pg`insert into partner_topup_requests (partner_id, qty, unit_rub, sum_rub) values (${P + "q"}, 250, 120, 30000)`;
    await pg`insert into partner_topup_requests (partner_id, qty, unit_rub, sum_rub, status, closed_at) values (${P + "n"}, 100, 130, 13000, 'done', now())`;
    const j = (await (await ask(owner())).json()) as { partners: { id: string; request: { qty: number; sum: number; at: string } | null }[] };
    const by = new Map(j.partners.map((x) => [x.id, x]));
    expect(by.get(P + "q")!.request).toMatchObject({ qty: 250, sum: 30000 });
    expect(by.get(P + "q")!.request!.at).toMatch(/^\d{4}-\d{2}-\d{2}T/);
    expect(by.get(P + "n")!.request).toBeNull();
  });
});
