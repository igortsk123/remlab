import { randomBytes } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { validPng as png } from "./_trial-helpers";          // приём партнёра берёт только целый файл (срез свойств, П5а)

// Вебхук партнёрам на НАСТОЯЩЕЙ Postgres (план partner-api-01 § «Ручки v1» п. 8, v4 § 5; П2): итог задания и порог лимита ставят
// сообщение в той же транзакции; таймер шлёт его с подписью Standard Webhooks; повторы 1, 5, 15 мин…, `429` — сколько просит; номер
// события при повторе прежний; нет адреса / адрес внутренний — не шлём; выключатель выкл — очередь не трогается.
// Гоняется только при TEST_DATABASE_URL (CI — job с сервисом postgres), иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `partner-webhook-db-${process.pid}`);
const SERVER_KEY = randomBytes(32).toString("base64");

type Lib = {
  keys: typeof import("@/lib/partner-api/keys");
  limit: typeof import("@/lib/partner-api/limit");
  wh: typeof import("@/lib/partner-api/webhook");
  mail: typeof import("@/lib/partner-api/limit-mail");
  repo: typeof import("@/lib/trial/repo-worker");
  plans: typeof import("@/app/api/partner/v1/plans/route");
  flush: typeof import("@/app/api/internal/signals/flush/route");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let ip = 0;

type Call = { url: string; body: string; headers: Record<string, string> };
type Reply = { status: number; retryAfter?: string | null } | Error;
const fakePost = (replies: Reply[], calls: Call[]) => async (url: string, body: string, headers: Record<string, string>) => {
  calls.push({ url, body, headers });
  const r = replies.shift() ?? { status: 200 };
  if (r instanceof Error) throw r;
  return r;
};

async function partner(id: string, test: number): Promise<string> {
  await pg`insert into partners (id, name) values (${id}, ${id})`;
  const k = L.keys.newApiKey("test");
  await pg`insert into partner_keys (key_hash, partner_id, scopes) values (${k.hash}, ${id}, ${["api"]})`;
  if (test > 0) await L.limit.topup(id, "test", test);
  return k.key;
}
async function post(key: string, ref: string, size = 2048): Promise<string> {
  const fd = new FormData();
  fd.append("externalRef", ref);
  fd.append("file", new Blob([new Uint8Array(png(size))]), "plan.png");
  const r = await L.plans.POST(new Request("http://app/api/partner/v1/plans", { method: "POST", body: fd,
    headers: { authorization: `Bearer ${key}`, "x-forwarded-for": `10.3.${Math.floor(++ip / 200)}.${ip % 200}` } }));
  expect(r.status).toBe(201);
  return ((await r.json()) as { id: string }).id;
}
async function take(id: string) {
  for (;;) {
    const c = await L.repo.claim("papi-wh", "partner");
    if (!c) throw new Error("нет задания");
    if (c.id === id) return c;
    await L.repo.failJob({ id: c.id, attempt: c.attempt, leaseToken: c.leaseToken, code: "waiting_capacity", retryable: true, retryAfterSec: 600 });
  }
}
const done = async (id: string, furniture?: boolean) => {                                  // furniture: true — мебель есть, списание (Z152-n1); нет — возврат
  const c = await take(id);
  expect(await L.repo.acceptResult({ id: c.id, attempt: c.attempt, leaseToken: c.leaseToken, ...(furniture === undefined ? {} : { furniture }) }, JSON.stringify({ version: 1 }), "e".repeat(64))).toBe("ok");
};
const notPlan = async (id: string) => {
  const c = await take(id);
  expect(await L.repo.failJob({ id: c.id, attempt: c.attempt, leaseToken: c.leaseToken, code: "not_plan", retryable: false })).toBe("failed");
};
const outbox = () => pg`select id, event_id, type, job_id, payload, status, attempts, next_at, last_error from partner_webhook_outbox order by id`;
const env = () => ({ ...process.env });
// «Сейчас» таймера — на секунду позже вставки: next_at и mail_next_at в базе — now() с микросекундами, Date — с миллисекундами; вставка и проход
// в одну миллисекунду → сообщение «ещё не созрело», проход пуст (CI 51645140776, main 873f09db5: retried 0 вместо 1)
const tick = () => new Date(Date.now() + 1000);

describe.skipIf(!URL)("вебхук партнёрам (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.PARTNER_API = "1";
    process.env.PARTNER_SECRET_KEY = SERVER_KEY;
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
      wh: await import("@/lib/partner-api/webhook"),
      mail: await import("@/lib/partner-api/limit-mail"),
      repo: await import("@/lib/trial/repo-worker"),
      plans: await import("@/app/api/partner/v1/plans/route"),
      flush: await import("@/app/api/internal/signals/flush/route"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  beforeEach(async () => {
    await pg`delete from partner_webhook_outbox`;
    await pg`delete from partner_limit_ledger`;
    await pg`delete from trial_jobs`;
    await pg`delete from partner_keys where 'api' = any(scopes)`;
    await pg`delete from partners`;
    await pg`delete from rate_limits where key like 'partner-api%'`;
    await fs.rm(DIR, { recursive: true, force: true });
    await fs.mkdir(DIR, { recursive: true });
    process.env.PARTNER_API = "1";
  });

  afterAll(async () => {
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true });
    delete process.env.DATABASE_URL;
    delete process.env.PARTNER_API;
    delete process.env.PARTNER_SECRET_KEY;
  });

  it("итог задания → одно сообщение: получилось — plan.ready, «не план» — plan.failed с причиной; тело тонкое; повтор расчёта без дубля", async () => {
    const key = await partner("p-wh", 10);
    const a = await post(key, "ref-a");
    const b = await post(key, "ref-b", 3000);
    await done(a);
    await notPlan(b);
    expect(await L.limit.settleAll()).toBe(0);
    const ev = await outbox();
    expect(ev.map((r) => [r.type, r.job_id, r.payload, r.status])).toEqual([
      ["plan.ready", a, { planId: a, externalRef: "ref-a", status: "ready", furniture: null }, "pending"],
      ["plan.failed", b, { planId: b, externalRef: "ref-b", status: "failed", reason: "not_plan" }, "pending"],
    ]);
    expect(ev.every((r) => /^msg_[0-9a-f]{32}$/.test(r.event_id))).toBe(true);
  });

  it("отправка: подпись сверяется секретом из setWebhook, номер — webhook-id; 2xx → sent; нет адреса → no_url; адрес внутренний — не зовём", async () => {
    const key = await partner("p-wh", 10);
    const set = await L.wh.setWebhook("p-wh", "https://hooks.partner.example/remlab", env());
    if (!set.ok) throw new Error(set.error);
    expect(set.secret).toMatch(/^whsec_/);
    const [p] = await pg`select webhook_secret_enc from partners where id = 'p-wh'`;
    expect(p!.webhook_secret_enc).not.toContain(set.secret.slice(6, 20));                  // в базе — шифр, не секрет
    await done(await post(key, "ref-a"));
    const calls: Call[] = [];
    expect(await L.wh.flushPartnerWebhooks(tick(), fakePost([{ status: 204 }], calls), env())).toEqual({ sent: 1, retried: 0, failed: 0, noUrl: 0 });
    const [ev] = await outbox();
    expect(ev!.status).toBe("sent");
    const c = calls[0]!;
    expect(c.url).toBe("https://hooks.partner.example/remlab");
    expect(c.headers["webhook-id"]).toBe(ev!.event_id);
    expect(c.headers["webhook-signature"]).toBe(L.wh.signOne(set.secret, ev!.event_id, Number(c.headers["webhook-timestamp"]), c.body));
    expect(JSON.parse(c.body)).toEqual({ type: "plan.ready", timestamp: expect.stringMatching(/^\d{4}-\d\d-\d\dT/), data: ev!.payload });
    expect(await L.wh.flushPartnerWebhooks(tick(), fakePost([], calls), env())).toEqual({ sent: 0, retried: 0, failed: 0, noUrl: 0 });   // отправленное — не повторяется

    await pg`insert into partners (id, name) values ('p-nourl', 'p-nourl'), ('p-inner', 'p-inner')`;
    await pg`update partners set webhook_url = 'https://10.0.0.5/h', webhook_secret_enc = (select webhook_secret_enc from partners where id = 'p-wh') where id = 'p-inner'`;
    await pg`insert into partner_webhook_outbox (event_id, partner_id, type, payload) values ('msg_n', 'p-nourl', 'limit.low', '{}'), ('msg_i', 'p-inner', 'limit.low', '{}')`;
    const n = calls.length;
    expect(await L.wh.flushPartnerWebhooks(tick(), fakePost([], calls), env())).toEqual({ sent: 0, retried: 0, failed: 1, noUrl: 1 });
    expect(calls.length).toBe(n);                                                           // (−) на внутренний адрес запроса не было
    expect((await outbox()).filter((r) => r.event_id !== ev!.event_id).map((r) => [r.event_id, r.status, r.last_error])).toEqual([
      ["msg_n", "no_url", null], ["msg_i", "failed", "bad_url"]]);
    expect(await L.wh.setWebhook("p-wh", "https://127.0.0.1/h", env())).toEqual({ ok: false, error: "bad_url" });
    expect(await L.wh.setWebhook("p-wh", "https://ok.example/h", {})).toEqual({ ok: false, error: "no_server_key" });
    // Н3 (приёмка r5): «localhost.» и имя, которое уже сейчас ведёт внутрь, — не сохраняются; адрес и секрет карточки прежние
    const before = (await pg`select webhook_url, webhook_secret_enc from partners where id = 'p-wh'`)[0];
    const inside = ((_h: string, _o: unknown, cb: (e: Error | null, l: unknown) => void) => cb(null, [{ address: "127.0.0.1", family: 4 }])) as never;
    expect(await L.wh.setWebhook("p-wh", "https://localhost./h", env())).toEqual({ ok: false, error: "bad_url" });
    expect(await L.wh.setWebhook("p-wh", "https://127.0.0.1.nip.io/h", env(), inside)).toEqual({ ok: false, error: "bad_url" });
    expect((await pg`select webhook_url, webhook_secret_enc from partners where id = 'p-wh'`)[0]).toEqual(before);

    // Н2 (приёмка r5): шифр секрета партнёра p-wh, перенесённый в карточку p-copy с годным адресом, не открывается — подписать нечем, запроса нет
    await pg`insert into partners (id, name) values ('p-copy', 'p-copy')`;
    await pg`update partners set webhook_url = 'https://hooks.copy.example/h', webhook_secret_enc = (select webhook_secret_enc from partners where id = 'p-wh') where id = 'p-copy'`;
    await pg`insert into partner_webhook_outbox (event_id, partner_id, type, payload) values ('msg_c', 'p-copy', 'limit.low', '{}')`;
    const m = calls.length;
    expect(await L.wh.flushPartnerWebhooks(tick(), fakePost([], calls), env())).toEqual({ sent: 0, retried: 1, failed: 0, noUrl: 0 });
    expect(calls.length).toBe(m);
    expect((await outbox()).find((r) => r.event_id === "msg_c")!.last_error).toBe("no_server_key");
  });

  it("повторы: 500 / сбой сети / 429 Retry-After; номер события прежний; после 8 повторов — failed", async () => {
    const key = await partner("p-wh", 10);
    const set = await L.wh.setWebhook("p-wh", "https://hooks.partner.example/remlab", env());
    expect(set.ok).toBe(true);
    await done(await post(key, "ref-a"));
    const calls: Call[] = [];
    const t0 = new Date();
    const at = (sec: number) => new Date(t0.getTime() + sec * 1000);
    const nextAtSec = async () => ((await outbox())[0]!.next_at.getTime() - t0.getTime()) / 1000;
    expect((await L.wh.flushPartnerWebhooks(t0, fakePost([{ status: 500 }], calls), env())).retried).toBe(1);
    expect(await nextAtSec()).toBeCloseTo(60, 0);
    expect((await L.wh.flushPartnerWebhooks(at(30), fakePost([], calls), env())).sent).toBe(0);   // рано — не шлём
    expect((await L.wh.flushPartnerWebhooks(at(61), fakePost([new Error("ECONNRESET")], calls), env())).retried).toBe(1);
    expect(await nextAtSec()).toBeCloseTo(61 + 300, 0);
    expect((await L.wh.flushPartnerWebhooks(at(400), fakePost([{ status: 429, retryAfter: "120" }], calls), env())).retried).toBe(1);
    expect(await nextAtSec()).toBeCloseTo(400 + 120, 0);                                    // 429 — ждём, сколько просит
    expect(new Set(calls.map((c) => c.headers["webhook-id"])).size).toBe(1);                  // номер события при повторе прежний
    const [r] = await outbox();
    expect([r!.attempts, r!.last_error]).toEqual([3, "http_429"]);
    await pg`update partner_webhook_outbox set attempts = 8, next_at = now() - interval '1 minute'`;
    expect(await L.wh.flushPartnerWebhooks(tick(), fakePost([{ status: 503 }], calls), env())).toEqual({ sent: 0, retried: 0, failed: 1, noUrl: 0 });
    expect((await outbox())[0]!.status).toBe("failed");
    expect(L.wh.BACKOFF_MIN).toEqual([1, 5, 15, 60, 180, 480, 1440, 1440]);
  });

  it("смена секрета: сутки две подписи (старым и новым), потом одна", async () => {
    const key = await partner("p-wh", 10);
    const s1 = await L.wh.setWebhook("p-wh", "https://hooks.partner.example/remlab", env());
    const s2 = await L.wh.setWebhook("p-wh", "https://hooks.partner.example/remlab", env());
    if (!s1.ok || !s2.ok) throw new Error("setWebhook");
    await done(await post(key, "ref-a"));
    await done(await post(key, "ref-b", 3000));
    const calls: Call[] = [];
    expect((await L.wh.flushPartnerWebhooks(tick(), fakePost([{ status: 200 }], calls), env(), 1)).sent).toBe(1);
    expect(calls.length).toBe(1);                                                            // предел 1 за проход — ровно одна отправка
    const sig = (c: Call) => c.headers["webhook-signature"]!.split(" ");
    const one = (sec: string, c: Call) => L.wh.signOne(sec, c.headers["webhook-id"]!, Number(c.headers["webhook-timestamp"]), c.body);
    expect(sig(calls[0]!)).toEqual([one(s2.secret, calls[0]!), one(s1.secret, calls[0]!)]);
    await pg`update partners set webhook_secret_prev_until = now() - interval '1 second'`;
    expect((await L.wh.flushPartnerWebhooks(tick(), fakePost([{ status: 200 }], calls), env())).sent).toBe(1);
    expect(calls.length).toBe(2);
    expect(sig(calls[1]!)).toEqual([one(s2.secret, calls[1]!)]);
  });

  it("Z130: приёмник внутри сети стенда (PARTNER_WEBHOOK_INTERNAL_ALLOW) — адрес сохраняется, сообщение уходит; без строки или при другом порте — bad_url, запроса нет", async () => {
    const key = await partner("p-wh", 10);
    const ON = { ...env(), PARTNER_WEBHOOK_INTERNAL_ALLOW: "sink:8443" };
    const inside = ((_h: string, _o: unknown, cb: (e: Error | null, l: unknown) => void) => cb(null, [{ address: "172.20.0.9", family: 4 }])) as never;
    expect(await L.wh.setWebhook("p-wh", "https://sink2:8443/h", ON, inside)).toEqual({ ok: false, error: "bad_url" });         // имя не из строки
    expect(await L.wh.setWebhook("p-wh", "https://sink:9443/h", ON, inside)).toEqual({ ok: false, error: "bad_url" });    // порт не тот: имя ведёт внутрь
    expect(await L.wh.setWebhook("p-wh", "https://sink:8443/h", env(), inside)).toEqual({ ok: false, error: "bad_url" }); // строки нет (как на проде)
    const set = await L.wh.setWebhook("p-wh", "https://sink:8443/h", ON, inside);
    if (!set.ok) throw new Error(set.error);
    await done(await post(key, "ref-sink"));
    const calls: Call[] = [];
    expect(await L.wh.flushPartnerWebhooks(tick(), fakePost([{ status: 204 }], calls), ON)).toEqual({ sent: 1, retried: 0, failed: 0, noUrl: 0 });
    expect(calls[0]!.url).toBe("https://sink:8443/h");
    const [ev] = await outbox();
    expect(calls[0]!.headers["webhook-signature"]).toBe(L.wh.signOne(set.secret, ev!.event_id, Number(calls[0]!.headers["webhook-timestamp"]), calls[0]!.body));
    await pg`update partner_webhook_outbox set status = 'pending', attempts = 0, next_at = now() where id = ${ev!.id}`;          // строку убрали: адрес в карточке остался, но звать нельзя
    const n = calls.length;
    expect(await L.wh.flushPartnerWebhooks(tick(), fakePost([{ status: 204 }], calls), env())).toEqual({ sent: 0, retried: 0, failed: 1, noUrl: 0 });
    expect(calls.length).toBe(n);
  });

  it("ключ сервера сменили без PREV — сообщение не теряется: повтор позже, а не отправка без подписи", async () => {
    const key = await partner("p-wh", 10);
    await L.wh.setWebhook("p-wh", "https://hooks.partner.example/remlab", env());
    await done(await post(key, "ref-a"));
    const calls: Call[] = [];
    const r = await L.wh.flushPartnerWebhooks(tick(), fakePost([], calls), { ...env(), PARTNER_SECRET_KEY: randomBytes(32).toString("base64") });
    expect([r.retried, calls.length, (await outbox())[0]!.last_error]).toEqual([1, 0, "no_server_key"]);
  });

  it("лимит: limit.exhausted на нуле — одно на пополнение; новое пополнение — снова (limit.low «по темпу» — tests/unit/limit-pace-db.test.ts)", async () => {
    const key = await partner("p-wh", 2);
    const a = await post(key, "r1");
    expect((await outbox()).map((r) => r.type)).toEqual([]);                                 // 2 → 1: расход 1 за 30 дней, остатка хватит на 30 суток — тихо
    const b = await post(key, "r2", 2100);                                                    // 1 → 0: ноль
    expect((await outbox()).map((r) => [r.type, r.job_id, r.payload])).toEqual([["limit.exhausted", b, { remaining: 0, lastTopup: 2 }]]);
    await notPlan(a);                                                                         // возврат: остаток 1
    await post(key, "r3", 2200);                                                              // снова 1 → 0 — без новых сообщений лимита
    expect((await outbox()).filter((r) => r.type.startsWith("limit.")).length).toBe(1);
    await L.limit.topup("p-wh", "test", 2);
    await post(key, "r4", 2300);
    await post(key, "r5", 2400);
    expect((await outbox()).filter((r) => r.type.startsWith("limit.")).map((r) => r.type)).toEqual(["limit.exhausted", "limit.low", "limit.exhausted"]);   // после пополнения при расходе 4 за 30 дней остаток 1 — менее чем на 14 суток: «мало» снова
  });

  type Mail = { to: string; subject: string; text: string };
  const fakeMail = (oks: boolean[], sent: Mail[]) => async (to: string, subject: string, text: string) => {
    sent.push({ to, subject, text });
    return oks.shift() ?? true;
  };
  const mails = () => pg`select type, mail_status, mail_attempts, mail_next_at from partner_webhook_outbox order by id`;

  it("письма о лимите: «хватит менее чем на 14 дней» и ноль — на почту партнёра и копия владельцу, по одному; итог задания писем не шлёт", async () => {
    const key = await partner("p-wh", 10);
    await pg`update partners set name = 'Агентство Дом', email = 'ops@partner.example' where id = 'p-wh'`;
    const ids: string[] = [];
    for (let i = 0; i < 9; i++) ids.push(await post(key, `m${i}`, 2048 + i * 50));          // 10 → 1: при расходе 7 за 30 дней остатка 3 хватает менее чем на 14 суток — на 7-м
    await done(ids[0]!, true);                                                               // plan.ready — без письма; мебель есть — списано (Z152-n1)
    const sent: Mail[] = [];
    const e = { ...env(), PARTNER_LIMIT_COPY_TO: "owner@remlab.example" };
    expect(await L.mail.flushPartnerMails(tick(), fakeMail([], sent), e)).toEqual({ sent: 1, retried: 0, failed: 0, noEmail: 0 });
    expect(sent.map((m) => [m.to, m.subject])).toEqual([
      ["ops@partner.example", "remont-lab: остаток 3 — хватит менее чем на 14 дн."], ["owner@remlab.example", "[копия] remont-lab: остаток 3 — хватит менее чем на 14 дн."]]);
    expect(sent[0]!.text).toContain("У «Агентство Дом» осталось планировок: 3");
    expect(sent[1]!.text).toContain("Партнёр: Агентство Дом <ops@partner.example>");
    await post(key, "m9", 3000);                                                             // 1 → 0
    expect(await L.mail.flushPartnerMails(tick(), fakeMail([], sent), { ...env() })).toEqual({ sent: 1, retried: 0, failed: 0, noEmail: 0 });
    expect(sent.slice(2).map((m) => [m.to, m.subject])).toEqual([["ops@partner.example", "remont-lab: пакет планировок исчерпан"]]);   // без COPY_TO — без копии
    expect(await L.mail.flushPartnerMails(tick(), fakeMail([], sent), e)).toEqual({ sent: 0, retried: 0, failed: 0, noEmail: 0 });   // отправленное — не повторяется
    expect((await mails()).map((r) => [r.type, r.mail_status])).toEqual([["limit.low", "sent"], ["plan.ready", null], ["limit.exhausted", "sent"]]);
  });

  it("письма о лимите: нет почты — no_email; почта не ушла — повторы 1, 5, 15, 60 мин, потом failed; вебхук тем временем своим ходом", async () => {
    const key = await partner("p-wh", 2);
    await post(key, "r1");
    await post(key, "r2", 2100);                                                             // limit.exhausted
    const sent: Mail[] = [];
    expect(await L.mail.flushPartnerMails(tick(), fakeMail([], sent), env())).toEqual({ sent: 0, retried: 0, failed: 0, noEmail: 1 });
    expect(sent.length).toBe(0);
    await pg`update partners set email = 'ops@partner.example'`;
    await pg`update partner_webhook_outbox set mail_status = 'pending', mail_next_at = now() - interval '1 minute'`;   // снять аренду прошлого прохода
    const t0 = new Date();
    expect(await L.mail.flushPartnerMails(t0, fakeMail([false, false], sent), env())).toEqual({ sent: 0, retried: 1, failed: 0, noEmail: 0 });
    const [r] = await mails();
    expect([r!.mail_attempts, Math.round((r!.mail_next_at.getTime() - t0.getTime()) / 1000)]).toEqual([1, 60]);
    expect(L.mail.MAIL_BACKOFF_MIN).toEqual([1, 5, 15, 60]);
    await pg`update partner_webhook_outbox set mail_attempts = 4, mail_next_at = now() - interval '1 minute'`;
    expect(await L.mail.flushPartnerMails(tick(), fakeMail([false, false], sent), env())).toEqual({ sent: 0, retried: 0, failed: 1, noEmail: 0 });
    expect((await outbox()).map((x) => x.status)).toEqual(["pending"]);           // вебхук этих строк не тронут
    delete process.env.PARTNER_API;
    try {
      await pg`update partner_webhook_outbox set mail_status = 'pending', mail_attempts = 0, mail_next_at = now() - interval '1 minute'`;
      expect(await L.mail.flushPartnerMails(tick(), fakeMail([], sent), env())).toEqual({ sent: 0, retried: 0, failed: 0, noEmail: 0 });   // выкл — не шлём
    } finally {
      process.env.PARTNER_API = "1";
    }
  });

  it("выключатель выкл: итог и сверка сообщений не ставят, таймер очередь не трогает", async () => {
    const key = await partner("p-wh", 10);
    await L.wh.setWebhook("p-wh", "https://hooks.partner.example/remlab", env());
    const a = await post(key, "ref-a");
    await pg`insert into partner_webhook_outbox (event_id, partner_id, type, payload) values ('msg_x', 'p-wh', 'limit.low', '{}')`;
    delete process.env.PARTNER_API;
    try {
      const c = await L.repo.claim("w-off");
      expect(c?.id).toBe(a);
      expect(await L.repo.acceptResult({ id: c!.id, attempt: c!.attempt, leaseToken: c!.leaseToken }, JSON.stringify({ version: 1 }), "e".repeat(64))).toBe("ok");
      const calls: Call[] = [];
      expect(await L.wh.flushPartnerWebhooks(tick(), fakePost([], calls), env())).toEqual({ sent: 0, retried: 0, failed: 0, noUrl: 0 });
      expect(calls.length).toBe(0);
      expect((await outbox()).map((r) => [r.event_id, r.status, r.attempts])).toEqual([["msg_x", "pending", 0]]);
    } finally {
      process.env.PARTNER_API = "1";
    }
  });

  it("таймер сигналов: выкл — ответ как на origin/main (без поля partner), вкл — и сообщения партнёрам; сбой вебхука сигналы не роняет", async () => {
    const prev = process.env.INTERNAL_API_TOKEN;
    process.env.INTERNAL_API_TOKEN = "t-wh";
    const call = async () => (await (await L.flush.POST(new Request("http://app/x", { method: "POST", headers: { "x-internal-token": "t-wh" } }))).json()) as Record<string, unknown>;
    try {
      delete process.env.PARTNER_API;
      expect(Object.keys(await call()).sort()).toEqual(["failed", "noChannel", "ok", "retried", "sent", "summaries"]);
      process.env.PARTNER_API = "1";
      await pg`insert into partners (id, name) values ('p-nourl', 'p-nourl')`;
      await pg`insert into partner_webhook_outbox (event_id, partner_id, type, payload, mail_status) values ('msg_n', 'p-nourl', 'limit.low', '{}', 'pending')`;
      const on = await call();
      expect([on.ok, on.partner, on.partnerMail]).toEqual([true, { sent: 0, retried: 0, failed: 0, noUrl: 1 }, { sent: 0, retried: 0, failed: 0, noEmail: 1 }]);
    } finally {
      if (prev === undefined) delete process.env.INTERNAL_API_TOKEN; else process.env.INTERNAL_API_TOKEN = prev;
    }
  });

  it("У1: таймер сигналов рассчитывает повисший резерв (итог без расчёта — сбой или API был выкл) и ставит plan.*; повтор — ничего", async () => {
    const prev = process.env.INTERNAL_API_TOKEN;
    process.env.INTERNAL_API_TOKEN = "t-wh";
    const call = async () => (await (await L.flush.POST(new Request("http://app/x", { method: "POST", headers: { "x-internal-token": "t-wh" } }))).json()) as Record<string, unknown>;
    try {
      const key = await partner("p-hang", 5);
      const ok = await post(key, "hang-ok");
      const bad = await post(key, "hang-bad");
      // статус сменился, а расчёта нет — как если бы расчёт упал после смены статуса или задание кончилось при выключенном API
      await pg`update trial_jobs set status = 'done', error_code = 'furniture', finished_at = now() where id = ${ok}`;   // мебель есть — списание (Z152-n1)
      await pg`update trial_jobs set status = 'failed', error_code = 'pipeline_error', finished_at = now() where id = ${bad}`;
      const led = async (id: string) => (await pg`select kind from partner_limit_ledger where job_id = ${id} order by id`).map((r) => r.kind);
      expect([await led(ok), await led(bad)]).toEqual([["reserve"], ["reserve"]]);
      const on = await call();
      expect(on.partnerSettled).toBe(2);
      expect([await led(ok), await led(bad)]).toEqual([["reserve", "charge"], ["reserve", "refund"]]);
      expect((await outbox()).filter((r) => r.job_id).map((r) => [r.job_id, r.type, r.status])).toEqual(
        expect.arrayContaining([[ok, "plan.ready", "no_url"], [bad, "plan.failed", "no_url"]]));   // поставлены и тем же ходом таймера взяты в отправку (адреса нет)
      expect(on.partner).toMatchObject({ noUrl: 2 });
      expect((await call()).partnerSettled).toBe(0);
      expect((await pg`select count(*)::int as n from partner_limit_ledger where kind in ('charge', 'refund')`)[0]!.n).toBe(2);
    } finally {
      if (prev === undefined) delete process.env.INTERNAL_API_TOKEN; else process.env.INTERNAL_API_TOKEN = prev;
    }
  });

  it("У1: итог и расчёт видны разом — пока расчёт пишется, снаружи задание ещё «в работе»; возврат «попытки кончились» — тем же ходом", async () => {
    const key = await partner("p-vis", 5);
    const a = await post(key, "vis-done");
    const b = await post(key, "vis-lost");
    await pg.unsafe(`create or replace function papi_u1_slow() returns trigger language plpgsql as $$
      begin if new.kind in ('charge', 'refund') then perform pg_sleep(0.8); end if; return new; end $$`);
    await pg.unsafe("create trigger papi_u1_slow before insert on partner_limit_ledger for each row execute function papi_u1_slow()");
    const look = async (id: string) => [(await pg`select status from trial_jobs where id = ${id}`)[0]!.status,
      (await pg`select kind from partner_limit_ledger where job_id = ${id} order by id`).map((r) => r.kind)];
    const wait = () => new Promise((r) => setTimeout(r, 300));
    try {
      const ja = await take(a);
      const jb = await take(b);
      const accepted = L.repo.acceptResult({ id: ja.id, attempt: ja.attempt, leaseToken: ja.leaseToken, furniture: true }, JSON.stringify({ version: 1 }), "e".repeat(64));
      await wait();
      expect(await look(a)).toEqual(["running", ["reserve"]]);                               // «готово» без списания снаружи не видно
      expect(await accepted).toBe("ok");
      expect(await look(a)).toEqual(["done", ["reserve", "charge"]]);
      await pg`update trial_jobs set lease_until = now() - interval '1 second', max_attempts = attempt where id = ${jb.id}`;
      const lost = L.repo.exhaustExpired();
      await wait();
      expect(await look(b)).toEqual(["running", ["reserve"]]);
      expect(await lost).toBe(1);
      expect(await look(b)).toEqual(["failed", ["reserve", "refund"]]);                    // возврат сразу, не через минуту таймером
    } finally {
      await pg.unsafe("drop trigger if exists papi_u1_slow on partner_limit_ledger");
      await pg.unsafe("drop function if exists papi_u1_slow()");
    }
  });

  it("К1: сбой расчёта не держит очередь — итог, отказ и «попытки кончились» записаны, claim выдаёт задание /try; резерв догоняет таймер", async () => {
    const prev = process.env.INTERNAL_API_TOKEN;
    process.env.INTERNAL_API_TOKEN = "t-wh";
    const call = async () => (await (await L.flush.POST(new Request("http://app/x", { method: "POST", headers: { "x-internal-token": "t-wh" } }))).json()) as Record<string, unknown>;
    const key = await partner("p-tx", 5);
    const a = await post(key, "tx-done");
    const b = await post(key, "tx-lost");
    const c = await post(key, "tx-fail");
    await pg.unsafe(`create or replace function papi_u1_boom() returns trigger language plpgsql as $$
      begin if new.kind in ('charge', 'refund') then raise exception 'u1 boom'; end if; return new; end $$`);
    await pg.unsafe("create trigger papi_u1_boom before insert on partner_limit_ledger for each row execute function papi_u1_boom()");
    const st = async (id: string) => (await pg`select status from trial_jobs where id = ${id}`)[0]!.status;
    const settled = async () => (await pg`select count(*)::int as n from partner_limit_ledger where kind in ('charge', 'refund')`)[0]!.n;
    try {
      const ja = await take(a);
      expect(await L.repo.acceptResult({ id: ja.id, attempt: ja.attempt, leaseToken: ja.leaseToken, furniture: true }, JSON.stringify({ version: 1 }), "e".repeat(64))).toBe("ok");
      const jb = await take(b);
      await pg`update trial_jobs set lease_until = now() - interval '1 second', max_attempts = attempt where id = ${jb.id}`;
      const jc = await take(c);                                                              // claim начинается с exhaustExpired — не падает
      expect(await L.repo.failJob({ id: jc.id, attempt: jc.attempt, leaseToken: jc.leaseToken, code: "not_plan", retryable: false })).toBe("failed");
      // люди /try: одно задание ждёт, у другого аренда истекла и попыток нет
      await pg`insert into trial_jobs (id, input_path, input_mime, input_bytes) values ('k1-human-q', 'k1humanqueued000000000.png', 'image/png', 1)`;
      await pg`insert into trial_jobs (id, input_path, input_mime, input_bytes, status, attempt, max_attempts, lease_token, lease_until)
        values ('k1-human-r', 'k1humanrunning00000000.png', 'image/png', 1, 'running', 3, 3, 'tok-k1', now() - interval '1 second')`;
      expect((await L.repo.claim("w-k1", "try"))?.id).toBe("k1-human-q");                 // задание людям выдано
      expect([await st(a), await st(b), await st(c), await st("k1-human-r")]).toEqual(["done", "failed", "failed", "failed"]);
      expect(await settled()).toBe(0);                                                       // расчёт откатился один, статусы — записаны
      expect((await outbox()).filter((r) => r.job_id).length).toBe(0);
      await pg.unsafe("drop trigger papi_u1_boom on partner_limit_ledger");
      const on = await call();
      expect(on.partnerSettled).toBe(3);                                                     // таймер догнал все три резерва
      const kinds = async (id: string) => (await pg`select kind from partner_limit_ledger where job_id = ${id} order by id`).map((r) => r.kind);
      expect([await kinds(a), await kinds(b), await kinds(c)]).toEqual([["reserve", "charge"], ["reserve", "refund"], ["reserve", "refund"]]);
      expect((await outbox()).filter((r) => r.job_id).map((r) => r.type).sort()).toEqual(["plan.failed", "plan.failed", "plan.ready"]);
      expect((await call()).partnerSettled).toBe(0);
    } finally {
      await pg.unsafe("drop trigger if exists papi_u1_boom on partner_limit_ledger");
      await pg.unsafe("drop function if exists papi_u1_boom()");
      if (prev === undefined) delete process.env.INTERNAL_API_TOKEN; else process.env.INTERNAL_API_TOKEN = prev;
    }
  });

  it("Т-Kd: сбой записи сообщения plan.* — статус записан, расчёта и сообщения нет (откатились вместе); таймер догоняет оба (приёмка a1)", async () => {
    const prev = process.env.INTERNAL_API_TOKEN;
    process.env.INTERNAL_API_TOKEN = "t-wh";
    const call = async () => (await (await L.flush.POST(new Request("http://app/x", { method: "POST", headers: { "x-internal-token": "t-wh" } }))).json()) as Record<string, unknown>;
    const key = await partner("p-kd", 5);
    const a = await post(key, "kd-done");
    const c = await post(key, "kd-fail");
    await pg.unsafe(`create or replace function papi_kd_boom() returns trigger language plpgsql as $$
      begin if new.type like 'plan.%' then raise exception 'kd boom'; end if; return new; end $$`);
    await pg.unsafe("create trigger papi_kd_boom before insert on partner_webhook_outbox for each row execute function papi_kd_boom()");
    const st = async (id: string) => (await pg`select status from trial_jobs where id = ${id}`)[0]!.status;
    const kinds = async (id: string) => (await pg`select kind from partner_limit_ledger where job_id = ${id} order by id`).map((r) => r.kind);
    const planMsgs = async () => (await outbox()).filter((r) => r.job_id === a || r.job_id === c).map((r) => r.type).sort();
    try {
      const ja = await take(a);
      expect(await L.repo.acceptResult({ id: ja.id, attempt: ja.attempt, leaseToken: ja.leaseToken, furniture: true }, JSON.stringify({ version: 1 }), "e".repeat(64))).toBe("ok");
      const jc = await take(c);
      expect(await L.repo.failJob({ id: jc.id, attempt: jc.attempt, leaseToken: jc.leaseToken, code: "not_plan", retryable: false })).toBe("failed");
      expect([await st(a), await st(c)]).toEqual(["done", "failed"]);                       // смена статуса не упала
      expect([await kinds(a), await kinds(c)]).toEqual([["reserve"], ["reserve"]]);        // расчёт откатился вместе с plan.* — не «списано без сообщения»
      expect(await planMsgs()).toEqual([]);
      expect((await call()).partnerSettled).toHaveProperty("error");                          // сбой держится — таймер пишет ошибку, не половину
      expect([await kinds(a), await kinds(c)]).toEqual([["reserve"], ["reserve"]]);
      await pg.unsafe("drop trigger papi_kd_boom on partner_webhook_outbox");
      expect((await call()).partnerSettled).toBe(2);                                        // догнал оба: расчёт и сообщение
      expect([await kinds(a), await kinds(c)]).toEqual([["reserve", "charge"], ["reserve", "refund"]]);
      expect(await planMsgs()).toEqual(["plan.failed", "plan.ready"]);
    } finally {
      await pg.unsafe("drop trigger if exists papi_kd_boom on partner_webhook_outbox");
      await pg.unsafe("drop function if exists papi_kd_boom()");
      if (prev === undefined) delete process.env.INTERNAL_API_TOKEN; else process.env.INTERNAL_API_TOKEN = prev;
    }
  });

  // ── дыра 2 (Z130): время подписи, дубли, один медленный партнёр ──
  /** Партнёр с адресом и `n` ждущими сообщениями (тип `ping` — без привязки к заданию). */
  async function withHook(id: string, n: number, host = `hooks-${id}.partner.example`): Promise<{ host: string; secret: string }> {
    await pg`insert into partners (id, name) values (${id}, ${id})`;
    const set = await L.wh.setWebhook(id, `https://${host}/remlab`, env());
    if (!set.ok) throw new Error(set.error);
    for (let i = 0; i < n; i++) {
      await pg`insert into partner_webhook_outbox (event_id, partner_id, type, payload) values (${`msg_${id}_${i}`}, ${id}, 'ping', ${pg.json({ ping: true })})`;
    }
    return { host, secret: set.secret };
  }
  const sleep = (ms: number) => new Promise<void>((ok) => setTimeout(ok, ms));

  it("дыра 2: партнёры шлются параллельно — медленный адрес первого не держит второго (и не больше пяти разом)", async () => {
    const { host: h1 } = await withHook("p-d2a", 1);
    const { host: h2 } = await withHook("p-d2b", 1);
    let secondSeen = false;
    let release!: () => void;
    const secondCalled = new Promise<void>((ok) => { release = ok; });
    let firstSawSecond: boolean | null = null;
    const post = async (url: string) => {
      if (url.includes(h1)) {
        firstSawSecond = await Promise.race([secondCalled.then(() => true), sleep(3000).then(() => false)]);   // первый «ждёт ответа», пока второй не ушёл
      } else if (url.includes(h2)) {
        secondSeen = true;
        release();
      }
      return { status: 200 } as const;
    };
    const r = await L.wh.flushPartnerWebhooks(tick(), post, env());
    expect(r).toMatchObject({ sent: 2, failed: 0 });
    expect(secondSeen).toBe(true);
    expect(firstSawSecond).toBe(true);                                                      // шли по одному — первый ждал бы все 3 с и увидел «нет»
    // потолок параллели: семь партнёров, одновременно — ровно пять
    for (let i = 0; i < 7; i++) await withHook(`p-d2c${i}`, 1);
    let now = 0, peak = 0;
    const slow = async () => { now++; peak = Math.max(peak, now); await sleep(150); now--; return { status: 200 } as const; };
    expect((await L.wh.flushPartnerWebhooks(tick(), slow, env())).sent).toBe(7);
    expect(peak).toBe(L.wh.PARTNERS_AT_ONCE);
  });

  it("дыра 2: внутри партнёра — по очереди и в порядке номеров; время подписи — этой отправки, не начала прохода (+40 с между отправками → +80 с у третьего)", async () => {
    const { secret } = await withHook("p-d2t", 3);
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      const calls: Call[] = [];
      const post = async (url: string, body: string, headers: Record<string, string>) => {
        calls.push({ url, body, headers });
        vi.setSystemTime(Date.now() + 40_000);                                              // отправка шла 40 секунд
        return { status: 200 } as const;
      };
      const start = Date.now();
      expect((await L.wh.flushPartnerWebhooks(new Date(start + 1000), post, env())).sent).toBe(3);
      expect(calls.map((c) => c.headers["webhook-id"])).toEqual(["msg_p-d2t_0", "msg_p-d2t_1", "msg_p-d2t_2"]);
      const ts = calls.map((c) => Number(c.headers["webhook-timestamp"]));
      expect(ts[1]! - ts[0]!).toBe(40);
      expect(ts[2]! - ts[0]!).toBe(80);
      for (const c of calls) expect(c.headers["webhook-signature"]).toBe(L.wh.signOne(secret, c.headers["webhook-id"]!, Number(c.headers["webhook-timestamp"]), c.body));   // подпись — на её собственное время
    } finally {
      vi.useRealTimers();
    }
  });

  it("дыра 2: второй проход через 3 минуты, пока первый ещё шлёт, чужие строки не берёт — ни одно сообщение не уходит дважды", async () => {
    await withHook("p-d2d", 3);
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      const start = Date.now();
      const first: Call[] = [];
      const second: Call[] = [];
      let secondResult: { sent: number } | null = null;
      const post = async (url: string, body: string, headers: Record<string, string>) => {
        first.push({ url, body, headers });
        vi.setSystemTime(Date.now() + 70_000);                                              // каждая отправка — 70 с (проход длиннее аренды в 2 мин)
        if (first.length === 2) {                                                           // минутный таймер зовёт второй проход, когда с начала прошло 3 минуты
          vi.setSystemTime(start + 180_000 - 1);
          secondResult = await L.wh.flushPartnerWebhooks(new Date(start + 180_000), async (u, b, h) => { second.push({ url: u, body: b, headers: h }); return { status: 200 }; }, env());
          vi.setSystemTime(start + 140_000);
        }
        return { status: 200 } as const;
      };
      expect((await L.wh.flushPartnerWebhooks(new Date(start + 1000), post, env())).sent).toBe(3);
      expect(secondResult).toMatchObject({ sent: 0 });
      expect(second).toHaveLength(0);
      const all = [...first, ...second].map((c) => c.headers["webhook-id"]);
      expect(new Set(all).size).toBe(all.length);                                           // каждый номер события — ровно один раз
      expect(all).toHaveLength(3);
    } finally {
      vi.useRealTimers();
    }
  });
});
