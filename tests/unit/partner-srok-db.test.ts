import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { sql } from "drizzle-orm";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Срок пакета 12 месяцев (Z134, договор п. 2.5.1) на НАСТОЯЩЕЙ Postgres: списание с пакета, который сгорает раньше (FIFO по сроку), возврат «не план» — в тот же пакет,
// сгорание новой строкой журнала «Сгорело N (пакет от …)», предупреждение ровно за 30 дней и не больше 2 писем в месяц, переключатель «писать партнёру», ближайшее
// сгорание в кабинете и в API, миграция 084 (существующие пакеты → зачисление + 12 месяцев). Гоняется только при TEST_DATABASE_URL, иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const DAY = 86_400_000;
const iso = (offsetDays: number): string => new Date(Date.now() + offsetDays * DAY).toISOString();

type Lib = {
  limit: typeof import("@/lib/partner-api/limit");
  srok: typeof import("@/lib/partner-api/srok");
  mail: typeof import("@/lib/partner-api/srok-mail");
  settle: typeof import("@/lib/partner-api/settle");
  lk: typeof import("@/lib/lk/limit");
  ledger: typeof import("@/lib/lk/ledger");
  view: typeof import("@/lib/lk/ledger-view");
  db: typeof import("@/lib/db");
  flush: typeof import("@/app/api/internal/signals/flush/route");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

/** Пакет с заданным сроком сгорания: зачисление «за 365 − days дней до сегодня» (срок = зачисление + 12 месяцев; для проверки берём свой срок явно). */
async function pack(pid: string, qty: number, expiresInDays: number, kind: "test" | "paid" = "paid"): Promise<number> {
  const [r] = await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub, expires_at, created_at)
    values (${pid}, ${kind}, ${qty}, ${kind === "paid" ? 130 : null}, ${iso(expiresInDays)}, ${iso(expiresInDays - 365)}) returning id`;
  return Number(r!.id);
}
async function partner(id: string, extra: { email?: string | null; lowMail?: boolean } = {}): Promise<string> {
  await pg`insert into partners (id, name, email, low_mail) values (${id}, ${id}, ${extra.email === undefined ? `${id}@x.example` : extra.email}, ${extra.lowMail ?? true})`;
  return id;
}
const job = async (pid: string): Promise<string> => `srok-job-${pid}-${++n}`;
async function reserve(pid: string): Promise<string> {
  const j = await job(pid);
  const r = await L.db.db().transaction((tx) => L.limit.reserve(tx, pid, j));
  expect(r.ok).toBe(true);
  return j;
}
const balance = async (pid: string): Promise<number> => Number((await pg`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${pid}`)[0]!.n);
const left = async (id: number): Promise<number> => Number((await pg`select (qty + coalesce((select sum(c.qty) from partner_limit_ledger c where c.pack_id = ${id}), 0))::int as l from partner_limit_ledger where id = ${id}`)[0]!.l);

describe.skipIf(!URL)("срок пакета 12 месяцев (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.PARTNER_API = "1";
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
      limit: await import("@/lib/partner-api/limit"),
      srok: await import("@/lib/partner-api/srok"),
      mail: await import("@/lib/partner-api/srok-mail"),
      settle: await import("@/lib/partner-api/settle"),
      lk: await import("@/lib/lk/limit"),
      ledger: await import("@/lib/lk/ledger"),
      view: await import("@/lib/lk/ledger-view"),
      db: await import("@/lib/db"),
      flush: await import("@/app/api/internal/signals/flush/route"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  beforeEach(async () => {
    await pg`delete from partner_limit_notice`;
    await pg`delete from partner_webhook_outbox`;
    await pg`delete from partner_limit_ledger`;
    await pg`delete from trial_jobs`;
    await pg`delete from partners`;
  });

  afterAll(async () => {
    await pg?.end();
    await dbLock?.release();
  });

  it("зачисление без срока получает его само: зачисление + 12 месяцев", async () => {
    const p = await partner("s-a");
    await L.limit.topup(p, "paid", 50);
    const [r] = await pg`select (expires_at - created_at) as d, expires_at > now() + interval '364 days' as ok from partner_limit_ledger where partner_id = ${p}`;
    expect(r!.ok).toBe(true);
    expect(String(r!.d)).toMatch(/^(1 year|12 mons|365 days|366 days)/);
  });

  it("списание — с пакета, который сгорает раньше, даже если он выдан позже (FIFO по сроку)", async () => {
    const p = await partner("s-fifo");
    const later = await pack(p, 5, 200);   // выдан первым, сгорает позже
    const sooner = await pack(p, 3, 20);   // выдан вторым, сгорает раньше
    for (let i = 0; i < 4; i++) await reserve(p);
    expect(await left(sooner)).toBe(0);    // ближайший выбран первым (3 штуки)
    expect(await left(later)).toBe(4);     // из второго — одна
    expect(await balance(p)).toBe(4);
  });

  it("возврат «не план» — в тот же пакет, из которого списан резерв", async () => {
    const p = await partner("s-ref");
    const a = await pack(p, 2, 20);
    const b = await pack(p, 5, 200);
    const j1 = await reserve(p);
    await reserve(p);
    await reserve(p);                      // третий — уже из b
    expect(await left(a)).toBe(0);
    expect(await left(b)).toBe(4);
    await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id) values (${j1}, 'failed', 'image/png', 10, ${p})`;
    await L.db.db().execute(L.settle.settleSql(sql`${j1}`));
    const [ref] = await pg`select kind, qty, pack_id from partner_limit_ledger where job_id = ${j1} and kind = 'refund'`;
    expect(Number(ref!.pack_id)).toBe(a);  // вернулось в «а», не в «б»
    expect(await left(a)).toBe(1);
    expect(await left(b)).toBe(4);
  });

  it("срок вышел: остаток пакета → 0 строкой «Сгорело N (пакет от …)», строки не меняются, повтор ничего не пишет", async () => {
    const p = await partner("s-burn");
    const old = await pack(p, 10, -1);     // срок вышел вчера
    const live = await pack(p, 7, 100);
    const before = await pg`select id, kind, qty, pack_id, note from partner_limit_ledger where partner_id = ${p} order by id`;
    expect(await L.srok.burnExpiredFor(p)).toBe(1);
    const rows = await pg`select kind, qty, pack_id, note from partner_limit_ledger where partner_id = ${p} and kind = 'expire'`;
    expect(rows).toHaveLength(1);
    expect(rows[0]!.qty).toBe(-10);
    expect(Number(rows[0]!.pack_id)).toBe(old);
    expect(String(rows[0]!.note)).toMatch(/^Сгорело 10 \(пакет от \d{2}\.\d{2}\.\d{4}\)$/);
    expect(await balance(p)).toBe(7);      // остаток партнёра — только живой пакет
    expect(await left(live)).toBe(7);
    const after = await pg`select id, kind, qty, pack_id, note from partner_limit_ledger where partner_id = ${p} and kind <> 'expire' order by id`;
    expect(after).toEqual(before);         // старые строки не тронуты
    expect(await L.srok.burnExpiredFor(p)).toBe(0);   // повтор — ничего
    expect(await pg`select 1 from partner_limit_ledger where partner_id = ${p} and kind = 'expire'`).toHaveLength(1);
  });

  it("сгоревший пакет не списывается: резерв берёт живой; всё сгорело — limit_exhausted", async () => {
    const p = await partner("s-dead");
    await pack(p, 3, -2);
    const live = await pack(p, 1, 50);
    await reserve(p);
    expect(await left(live)).toBe(0);
    const j = await job(p);
    const r = await L.db.db().transaction((tx) => L.limit.reserve(tx, p, j));
    expect(r).toEqual({ ok: false, error: "limit_exhausted" });
    expect(await balance(p)).toBe(0);
  });

  it("возврат в уже сгоревший пакет сгорает снова (остаток в пакете не живёт дольше срока)", async () => {
    const p = await partner("s-refburn");
    const a = await pack(p, 1, 1);
    const j = await reserve(p);            // пакет «а» разобран
    await pg`update partner_limit_ledger set expires_at = ${iso(-1)} where id = ${a}`;   // срок вышел, пока задание шло
    await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id) values (${j}, 'failed', 'image/png', 10, ${p})`;
    await L.db.db().execute(L.settle.settleSql(sql`${j}`));
    expect(await balance(p)).toBe(1);
    await L.srok.burnExpiredFor(p);
    expect(await balance(p)).toBe(0);
    expect(await left(a)).toBe(0);
  });

  it("пакет частично израсходован, потом срок вышел — сгорает ОСТАТОК пакета, а не его размер (приёмка r11)", async () => {
    const p = await partner("s-part");
    const a = await pack(p, 10, 1);
    await reserve(p); await reserve(p); await reserve(p);     // из пакета «а» взято 3
    await pg`update partner_limit_ledger set expires_at = ${iso(-1)} where id = ${a}`;
    await L.srok.burnExpiredFor(p);
    const [r] = await pg`select qty, note from partner_limit_ledger where partner_id = ${p} and kind = 'expire'`;
    expect(r!.qty).toBe(-7);
    expect(String(r!.note)).toMatch(/^Сгорело 7 \(пакет от /);
    expect(await balance(p)).toBe(0);
    expect(await left(a)).toBe(0);
  });

  it("продление тура: остаток сгоревшего пакета не списывается (сгорание пишется до проверки остатка) — limit_exhausted, ничего не списано (приёмка r11)", async () => {
    const p = await partner("s-extburn");
    await pack(p, 1, -1);                  // единственный пакет, срок вышел вчера, но ещё не «сгорел» строкой (таймер не успел)
    const id = `srokext${++n}`.padEnd(22, "x");
    await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, partner_ref, created_at, result_expires_at, expires_at)
      values (${id}, 'done', 'image/png', 10, ${p}, 'ref-ext', now() - interval '65 days', now() + interval '300 days', now() + interval '300 days')`;
    expect(await balance(p)).toBe(1);      // по журналу остаток ещё 1 — это и есть ловушка
    const r = await L.limit.extendTour(p, id);
    expect(r).toEqual({ ok: false, error: "limit_exhausted" });
    expect(await pg`select 1 from partner_limit_ledger where partner_id = ${p} and kind = 'extend'`).toHaveLength(0);
    expect(await balance(p)).toBe(0);      // сгорание записано
  });

  it("ближайшее сгорание (nextExpiry): пакет с вышедшим сроком, но ещё не «сгоревший» строкой, не берётся — только живой (приёмка r11)", async () => {
    const p = await partner("s-next");
    await pack(p, 5, -1);                  // срок вышел вчера, сгорание ещё не записано
    const live = await pack(p, 7, 100);
    expect(await L.srok.nextExpiry(p)).toEqual({ at: expect.any(String), qty: 7 });
    expect((await L.srok.nextExpiry(p))!.at).toBe((await pg`select to_char(expires_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as at from partner_limit_ledger where id = ${live}`)[0]!.at);
    const q = await partner("s-next0");
    await pack(q, 3, -2);
    expect(await L.srok.nextExpiry(q)).toBeNull();   // живых нет — сгорать нечему
  });

  it("таймер сигналов (POST /api/internal/signals/flush) сам записывает сгорание и отдаёт partnerBurned — без чтения остатка (приёмка r11)", async () => {
    const prev = process.env.INTERNAL_API_TOKEN;
    process.env.INTERNAL_API_TOKEN = "t-srok";
    try {
      const p = await partner("s-timer", { email: null });
      await pack(p, 4, -3);                // срок вышел, ни резерва, ни чтения остатка не было
      expect(await pg`select 1 from partner_limit_ledger where partner_id = ${p} and kind = 'expire'`).toHaveLength(0);
      const res = await L.flush.POST(new Request("http://app/x", { method: "POST", headers: { "x-internal-token": "t-srok" } }));
      const body = (await res.json()) as Record<string, unknown>;
      expect(body.ok).toBe(true);
      expect(body.partnerBurned).toBeGreaterThanOrEqual(1);
      const [r] = await pg`select qty, note from partner_limit_ledger where partner_id = ${p} and kind = 'expire'`;
      expect(r!.qty).toBe(-4);
      expect(String(r!.note)).toMatch(/^Сгорело 4 /);
    } finally {
      if (prev === undefined) delete process.env.INTERNAL_API_TOKEN; else process.env.INTERNAL_API_TOKEN = prev;
    }
  });

  it("предупреждение — ровно за 30 дней: за 31 нет, за 30 есть, одно на пакет", async () => {
    const p = await partner("s-warn");
    const far = await pack(p, 5, 31);
    expect(await L.srok.queueNotices(L.db.db(), p)).toBe(0);
    const near = await pack(p, 4, 30 - 0.001);
    expect(await L.srok.queueNotices(L.db.db(), p)).toBe(1);
    expect(await L.srok.queueNotices(L.db.db(), p)).toBe(0);   // повтор не плодит
    const q = await pg`select pack_id, qty from partner_limit_notice where partner_id = ${p}`;
    expect(q.map((x) => Number(x.pack_id))).toEqual([near]);
    expect(far).toBeGreaterThan(0);
  });

  it("burnAll: сгорание и очередь писем у всех, у кого срок близко; письмо уходит один раз и называет число и дату", async () => {
    const p = await partner("s-mail");
    await pack(p, 6, 10);
    await pack(p, 2, -3);                  // этот сгорел
    expect(await L.srok.burnAll()).toBe(1);
    const sent: { to: string; subject: string; text: string }[] = [];
    const send = async (to: string, subject: string, text: string) => (sent.push({ to, subject, text }), true);
    expect(await L.mail.flushSrokMails(new Date(), send)).toMatchObject({ sent: 1 });
    expect(sent).toHaveLength(1);
    expect(sent[0]!.to).toBe("s-mail@x.example");
    expect(sent[0]!.subject).toMatch(/6\s+планировок сгорят \d{2}\.\d{2}\.\d{4}/);
    expect(await L.mail.flushSrokMails(new Date(), send)).toMatchObject({ sent: 0 });
    expect(sent).toHaveLength(1);
  });

  it("юридическое уведомление: письмо уходит ВСЕГДА — и четвёртый пакет за месяц (потолка «2 в месяц» нет), и при выключенном переключателе low_mail; раз на пакет", async () => {
    const p = await partner("s-always");
    for (const d of [5, 6, 7, 8]) await pack(p, 3, d);
    const off = await partner("s-always-off", { lowMail: false });
    await pack(off, 2, 9);
    await L.srok.burnAll();
    const sent: string[] = [];
    const send = async (to: string, s: string) => (sent.push(`${to}|${s}`), true);
    expect(await L.mail.flushSrokMails(new Date(), send)).toMatchObject({ sent: 5, off: 0, noEmail: 0 });
    expect(sent.filter((x) => x.startsWith("s-always@"))).toHaveLength(4);
    expect(sent.filter((x) => x.startsWith("s-always-off@"))).toHaveLength(1);   // переключатель не гасит
    expect(await L.mail.flushSrokMails(new Date(), send)).toMatchObject({ sent: 0 });   // раз на пакет — повтор ничего не шлёт
    expect(sent).toHaveLength(5);
    expect((await L.lk.lkLimit(p))!.nearest).not.toBeNull();   // и строка в кабинете
  });

  it("не уходит только когда бессмысленно: пакет израсходован к отправке — off; нет почты — no_email (строка в кабинете остаётся)", async () => {
    const used = await partner("s-used");
    const u = await pack(used, 1, 10);
    const noMail = await partner("s-nomail", { email: null });
    await pack(noMail, 3, 10);
    await L.srok.burnAll();
    await reserve(used);                   // успели израсходовать до отправки
    expect(await left(u)).toBe(0);
    const sent: string[] = [];
    const r = await L.mail.flushSrokMails(new Date(), async (to) => (sent.push(to), true));
    expect(sent).toEqual([]);
    expect(r).toMatchObject({ sent: 0, off: 1, noEmail: 1 });
    expect((await L.lk.lkLimit(noMail))!.nearest).not.toBeNull();
  });

  it("кабинет: ближайшее сгорание, сгоревшее не «потрачено», пакеты по сроку; API лимита отдаёт nextExpiry", async () => {
    const p = await partner("s-lk");
    await pack(p, 10, -5);                 // сгорел целиком
    const b = await pack(p, 8, 40);
    await pack(p, 20, 300);
    await reserve(p);
    const d = await L.lk.lkLimit(p);
    expect(d!.burned).toBe(10);
    expect(d!.size).toBe(28);              // размер без сгоревшего
    expect(d!.remaining).toBe(27);
    expect(d!.nearest).toEqual({ at: expect.any(String), qty: 7 });
    expect(d!.packages.map((x) => [x.left, x.burned])).toEqual([[0, 10], [7, 0], [20, 0]]);
    expect(d!.packages[1]!.id).toBe(b);
    const v = await L.limit.limitView(p);
    expect(v!.remaining).toBe(27);
    expect(v!.nextExpiry).toEqual({ at: expect.stringMatching(/Z$/), qty: 7 });
  });

  it("nextExpiry: ближайший срок среди живых пакетов — израсходованный и сгоревший не в счёт, частично израсходованный даёт остаток, один срок у двух пакетов складывается, вышедший срок до записи сгорания не «ближайший»", async () => {
    const p = await partner("s-next");
    expect(await L.srok.nextExpiry(p)).toBeNull();                 // пакетов нет
    await pack(p, 7, -2);
    expect(await L.srok.nextExpiry(p)).toBeNull();                 // срок вышел, сгорание ещё не записано (nextExpiry само не жжёт) — это не «ближайшее»
    const empty = await pack(p, 1, 5);                            // самый ранний живой — его израсходуем целиком
    await reserve(p);                                              // перед списанием пишется сгорание пакета на 7; списание — из пакета на 5 дней
    expect(await left(empty)).toBe(0);
    await pack(p, 9, 60);
    expect(await L.srok.nextExpiry(p)).toEqual({ at: expect.stringMatching(/Z$/), qty: 9 });   // пустой (5 дн.) пропущен, берётся 60
    const at = iso(20);                                            // два пакета с одним сроком: 5 и 3
    const first = Number((await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub, expires_at, created_at) values (${p}, 'paid', 5, 130, ${at}, ${iso(-345)}) returning id`)[0]!.id);
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub, expires_at, created_at) values (${p}, 'paid', 3, 130, ${at}, ${iso(-345)})`;
    await reserve(p);                                              // FIFO: из первого пакета на 20 дней — в нём остаётся 4
    expect(await left(first)).toBe(4);
    const next = await L.srok.nextExpiry(p);
    expect(next).toEqual({ at: expect.stringMatching(/Z$/), qty: 7 });   // 4 (частично израсходованный) + 3, не 8 и не 4
    expect(new Date(next!.at).getTime()).toBe(Math.floor(new Date(at).getTime() / 1000) * 1000);
    await pack(p, 2, -1);                                          // свежий вышедший срок, сгорание не записано — ближайшим не становится
    expect(await L.srok.nextExpiry(p)).toEqual(next);
    expect(await L.srok.nextExpiry(await partner("s-next-other"))).toBeNull();   // чужие пакеты не видны
  });

  it("таймер сигналов зовёт burnAll: один вызов маршрута сжигает вышедший срок и ставит письмо «пакет сгорит» (сгорание по расписанию, без чтения кабинета)", async () => {
    const burn = await partner("s-tick-burn");
    const gone = await pack(burn, 6, -1);                          // срок вышел — должно сгореть само
    const warn = await partner("s-tick-warn", { email: null });  // письмо не уйдёт по почте (нет адреса), но строка очереди появится
    const soon = await pack(warn, 4, 10);
    const far = await partner("s-tick-far");
    await pack(far, 3, 200);                                       // далеко — не трогается
    const flush = await import("@/app/api/internal/signals/flush/route");
    const prev = process.env.INTERNAL_API_TOKEN;
    process.env.INTERNAL_API_TOKEN = "t-srok";
    try {
      const body = (await (await flush.POST(new Request("http://app/x", { method: "POST", headers: { "x-internal-token": "t-srok" } }))).json()) as Record<string, unknown>;
      expect(body.partnerBurned).toBe(2);                          // тронуты оба партнёра со сроком ≤ 30 дней, дальний — нет
    } finally {
      if (prev === undefined) delete process.env.INTERNAL_API_TOKEN; else process.env.INTERNAL_API_TOKEN = prev;
    }
    expect(await left(gone)).toBe(0);                              // сгорание записано без чтения кабинета
    expect(await pg`select 1 from partner_limit_ledger where partner_id = ${burn} and kind = 'expire' and pack_id = ${gone} and qty = -6`).toHaveLength(1);
    expect((await pg`select pack_id, qty from partner_limit_notice where partner_id = ${warn}`).map((x) => [Number(x.pack_id), x.qty])).toEqual([[soon, 4]]);
    expect(await pg`select 1 from partner_limit_notice where partner_id = ${far}`).toHaveLength(0);
  });

  it("«История»: строка «Сгорело N (пакет от …)» с подписью, остаток после неё сходится с «Лимитом», фильтр «Списания» её берёт, «Покупки» — нет", async () => {
    const p = await partner("s-istoriya");
    const old = await pack(p, 10, -1);       // сгорел целиком к моменту чтения
    await pack(p, 5, 100);
    await reserve(p);                        // списание из живого пакета (сгорание пишется само)
    const q = (filter: "all" | "buy" | "use") => L.ledger.ledgerOf(p, { ...L.view.DEFAULT_LEDGER_QUERY, filter });
    const all = await q("all");
    const burn = all.rows.find((r) => r.kind === "expire");
    expect(burn).toMatchObject({ qty: -10, label: "Сгорание", who: "система", sub: "срок пакета истёк" });
    expect(burn!.title).toMatch(/^Сгорело 10 \(пакет от \d{2}\.\d{2}\.\d{4}\)$/);
    expect(all.balance).toBe(4);
    expect(all.rows[0]!.balance).toBe(4);   // последняя строка — остаток как на «Лимите»
    expect(burn!.balance).toBe(5);          // 10 + 5 − 10 (после сгорания, до списания)
    expect((await q("use")).rows.map((r) => r.kind).sort()).toEqual(["expire", "reserve"]);
    expect((await q("buy")).rows.map((r) => r.kind)).toEqual(["paid", "paid"]);
    expect(L.view.inFilter({ kind: "expire", qty: -10 }, "use")).toBe(true);
    expect(L.view.inFilter({ kind: "expire", qty: -10 }, "buy")).toBe(false);
    expect((await L.lk.lkLimit(p))!.remaining).toBe(4);
    expect(old).toBeGreaterThan(0);
  });

  it("повторный деплой: db/init применяется заново, когда в журнале уже есть строки «сгорело» — не падает, данные те же", async () => {
    const p = await partner("s-redeploy");
    await pack(p, 4, -1);
    await L.srok.burnExpiredFor(p);
    const before = await pg`select count(*)::int as n, coalesce(sum(qty), 0)::int as s from partner_limit_ledger where partner_id = ${p}`;
    const initDir = path.join(process.cwd(), "db/init");
    for (const f of ["079-partner-dogovor.sql", "084-partner-srok.sql"]) await pg.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    const after = await pg`select count(*)::int as n, coalesce(sum(qty), 0)::int as s from partner_limit_ledger where partner_id = ${p}`;
    expect(after).toEqual(before);
    expect(await pg`select 1 from partner_limit_ledger where partner_id = ${p} and kind = 'expire'`).toHaveLength(1);
  });

  it("журнал: вид expire требует пакет и отрицательное число; прочие виды как раньше", async () => {
    const p = await partner("s-shape");
    const a = await pack(p, 3, 10);
    await expect(pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${p}, 'expire', -1)`).rejects.toThrow();
    await expect(pg`insert into partner_limit_ledger (partner_id, kind, qty, pack_id) values (${p}, 'expire', 1, ${a})`).rejects.toThrow();
    await expect(pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id, pack_id) values (${p}, 'expire', -1, 'j', ${a})`).rejects.toThrow();
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, pack_id) values (${p}, 'expire', -1, ${a})`;
  });
});
