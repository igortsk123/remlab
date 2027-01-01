import { promises as fs } from "node:fs";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { COPY_CODE_BUTTON, codeFormat, lkTgSender } from "@/lib/lk/tg-bot";

// Z3489 (из обзора sup2, строка 1): в сообщении бота с кодом входа — кнопка «📋 Скопировать код» (Bot API `copy_text`): копирование одним касанием вместо долгого нажатия на `<code>`.
// Что держим: (1) в клавиатуре есть `copy_text` ровно с этим кодом, у кода бота и у кода «Админа»; (2) кнопка-ссылка «Войти в кабинет» / «Войти в Админ» осталась ПЕРВОЙ кнопкой с тем же адресом;
// (3) текст сообщения прежний; (4) там, где кода нет (нет ссылки/ключа, «Номер подключён», просьба поделиться номером, «код придёт, когда нажмёте кнопку»), копирования нет;
// (5) код не попадает ни в одну строку журнала консоли; (6) Telegram не принял клавиатуру — код всё равно доходит вторым запросом без клавиатуры.
// Первая часть — без базы; вторая (настоящий путь выпуска кода через `handleLkUpdate` → `issueTgCode` / `issueAdminCode`) — только при TEST_DATABASE_URL.

type Btn = { text: string; url?: string; copy_text?: { text: string } };
type Kb = { inline_keyboard?: Btn[][] };
type Fn = (token: string | null, code: string) => Kb | undefined;
const STEND = "https://stend.test:8443";
const ENV = ["LK_LINK_BASE", "APP_URL", "LK_TG_OUTBOX", "LK_TG_TOKEN"] as const;
const saved: Record<string, string | undefined> = {};

const markup = (admin: boolean, token: string | null, code: string): Kb | undefined => (codeFormat(admin).markup as Fn)(token, code);
const buttons = (k: Kb | undefined): Btn[] => (k?.inline_keyboard ?? []).flat();
const copyOf = (k: Kb | undefined): Btn[] => buttons(k).filter((b) => b.copy_text !== undefined);

describe("Z3489 · кнопка «Скопировать код» — разметка (без базы)", () => {
  beforeEach(() => {
    for (const k of ENV) { saved[k] = process.env[k]; delete process.env[k]; }
    process.env.LK_LINK_BASE = STEND;
  });
  afterEach(() => {
    for (const k of ENV) { if (saved[k] === undefined) delete process.env[k]; else process.env[k] = saved[k]; }
    vi.unstubAllGlobals();
  });

  it("у кода сотрудника и у кода «Админа» есть кнопка copy_text ровно с этим кодом", () => {
    const a = copyOf(markup(false, "tok1", "123456"));
    expect(a).toHaveLength(1);
    expect(a[0]).toEqual({ text: COPY_CODE_BUTTON, copy_text: { text: "123456" } });
    const b = copyOf(markup(true, "tok2", "654321"));
    expect(b).toHaveLength(1);
    expect(b[0]!.copy_text).toEqual({ text: "654321" });
    expect(COPY_CODE_BUTTON).toBe("📋 Скопировать код");
  });

  it("кнопка-ссылка сохранилась: первая кнопка, тот же текст и адрес, без copy_text", () => {
    expect(markup(false, "tok1", "123456")!.inline_keyboard![0]).toEqual([{ text: "Войти в кабинет", url: `${STEND}/lk/vhod/t/tok1` }]);
    expect(markup(true, "tok2", "654321")!.inline_keyboard![0]).toEqual([{ text: "Войти в Админ", url: `${STEND}/lk/vhod/t/tok2` }]);
    expect(buttons(markup(false, "tok1", "123456")).filter((b) => b.url)).toHaveLength(1);
  });

  it("код лежит только в copy_text: ни в адресе ссылки, ни в подписи кнопок", () => {
    const k = markup(false, "tok1", "123456")!;
    for (const b of buttons(k)) {
      expect(b.url ?? "").not.toContain("123456");
      expect(b.text).not.toContain("123456");
    }
    expect(JSON.stringify(k).split("123456")).toHaveLength(2);   // ровно одно вхождение
  });

  it("текст сообщения прежний: код в <code>, срок и «никому», без слов про кнопку копирования", () => {
    const t = codeFormat(false).text("123456", "tok1");
    expect(t).toMatch(/^Код для входа: <code>123456<\/code>\nДействует \d+ минут\. Никому не сообщайте\.$/);
    expect(codeFormat(true).text("654321", "tok2")).toMatch(/^Код для входа в «Админ»: <code>654321<\/code>\nДействует \d+ минут\. Никому не сообщайте\.$/);
    expect(t).not.toMatch(/копир/i);
  });

  it("сообщение без кода — без кнопки копирования: пустой код, и нет ссылки (нет ключа кодов) — клавиатуры нет вовсе", () => {
    expect(copyOf(markup(false, "tok1", ""))).toHaveLength(0);
    expect(buttons(markup(false, "tok1", ""))).toHaveLength(1);                         // осталась одна кнопка-ссылка
    expect(((codeFormat(false).markup as (t: string | null) => Kb | undefined)("tok1"))?.inline_keyboard?.flat().filter((b) => b.copy_text)).toHaveLength(0);   // вызов без кода (старый вид)
    expect(markup(false, null, "123456")).toBeUndefined();
  });

  it("исходящий ящик закрытого стенда: клавиатура с copy_text и ссылкой доходит как есть", async () => {
    const dir = mkdtempSync(path.join(tmpdir(), "lk-copy-"));
    try {
      const f = path.join(dir, "out.jsonl");
      process.env.LK_TG_OUTBOX = f;
      expect(await lkTgSender()!(7, "Код для входа: <code>123456</code>", markup(false, "tok1", "123456") as Record<string, unknown>, { html: true })).toBe(true);
      const line = JSON.parse(readFileSync(f, "utf8").trim()) as { reply_markup: Kb; parse_mode: string };
      expect(line.parse_mode).toBe("HTML");
      expect(line.reply_markup.inline_keyboard![0]![0]!.url).toBe(`${STEND}/lk/vhod/t/tok1`);
      expect(copyOf(line.reply_markup)[0]!.copy_text!.text).toBe("123456");
    } finally { rmSync(dir, { recursive: true, force: true }); }
  });

  it("Telegram не принял клавиатуру: код уходит вторым запросом без клавиатуры, ссылка — строкой текста (кнопка-ссылка осталась первой, иначе ссылку не найти)", async () => {
    process.env.LK_TG_TOKEN = "t-z3489";
    const bodies: Array<Record<string, unknown>> = [];
    vi.stubGlobal("fetch", vi.fn(async (_u: unknown, init?: { body?: string }) => {
      bodies.push(JSON.parse(init!.body!));
      return new Response(JSON.stringify({ ok: bodies.length > 1 }));
    }));
    const ok = await lkTgSender()!(5, codeFormat(false).text("123456", "tok1"), markup(false, "tok1", "123456") as Record<string, unknown>, { html: true });
    expect(ok).toBe(true);
    expect(bodies).toHaveLength(2);
    expect(copyOf(bodies[0]!.reply_markup as Kb)[0]!.copy_text!.text).toBe("123456");
    expect(bodies[1]!.reply_markup).toBeUndefined();
    expect(String(bodies[1]!.text)).toContain("<code>123456</code>");
    expect(String(bodies[1]!.text)).toContain(`Ссылка для входа: ${STEND}/lk/vhod/t/tok1`);
  });
});

// ─────────────────────────── настоящий путь выпуска кода (Postgres) ───────────────────────────
const DB_URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "cpb-";
const PHONE_PREFIX = "7995";
type Sent = { chat_id: number; text: string; reply_markup?: Kb & { keyboard?: unknown; remove_keyboard?: boolean } };

describe.skipIf(!DB_URL)("Z3489 · кнопка «Скопировать код» — через настоящий выпуск кода (real postgres)", () => {
  let pg: ReturnType<typeof postgresT>;
  let dbLock: TrialDbLock | undefined;
  let seq = 0;
  let chatSeq = 895_000;
  const phoneOf = (): string => `${PHONE_PREFIX}${String(Date.now() % 10_000).padStart(4, "0")}${String(seq++).padStart(3, "0")}`;
  const out: Sent[] = [];
  const send = async (chat_id: number, text: string, reply_markup?: Sent["reply_markup"]): Promise<boolean> => (out.push({ chat_id, text, reply_markup }), true);
  const CODE_MSG = /Код для входа[^:\n]*: <code>(\d{6})<\/code>/;
  const share = async (phone: string, chat: number) => {
    const { handleLkUpdate } = await import("@/lib/lk/tg-bot");
    await handleLkUpdate({ message: { chat: { id: chat, type: "private" }, from: { id: chat }, contact: { phone_number: `+${phone}`, user_id: chat } } }, send);
  };
  const logs: unknown[][] = [];

  beforeAll(async () => {
    dbLock = await lockTrialDb(DB_URL!);
    process.env.DATABASE_URL = DB_URL;
    process.env.TRIAL_OWN_KEY = OWN;
    const postgres = (await import("postgres")).default;
    pg = postgres(DB_URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
  }, TRIAL_DB_LOCK_WAIT_MS);
  const clean = async () => {
    await pg`delete from lk_login_codes where staff_id in (select id from partner_staff where partner_id like ${P + "%"})`;
    await pg`delete from admin_login_codes where who like 'a:%'`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
    await pg`delete from lk_tg_contacts where phone like ${PHONE_PREFIX + "%"}`;
    out.length = 0;
    logs.length = 0;
  };
  beforeEach(async () => {
    await clean();
    process.env.APP_URL = STEND;
    delete process.env.LK_LINK_BASE;
    delete process.env.LK_TG_OUTBOX;
    delete process.env.ADMIN_PHONES;
    for (const m of ["log", "info", "warn", "error", "debug"] as const) vi.spyOn(console, m).mockImplementation((...a: unknown[]) => { logs.push(a); });
  });
  afterEach(() => {
    vi.restoreAllMocks();
    delete process.env.APP_URL;
    delete process.env.ADMIN_PHONES;
  });
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  const staff = async (id: string, phone: string) => {
    await pg`insert into partners (id, name, mode, phone, stopped) values (${id}, ${"Сайт " + id + " z3489"}, 'live', ${phone}, false)`;
    await pg`insert into partner_staff (partner_id, phone, role) values (${id}, ${phone}, 'admin')`;
  };

  it("сотрудник: в отправленном сообщении с кодом — ссылка первой и «Скопировать код» с тем же кодом, что в тексте", async () => {
    const phone = phoneOf();
    const chat = ++chatSeq;
    await staff(P + "a", phone);
    await share(phone, chat);
    const m = out.find((x) => CODE_MSG.test(x.text))!;
    const code = CODE_MSG.exec(m.text)![1]!;
    const kb = m.reply_markup!.inline_keyboard!;
    expect(kb[0]![0]!.text).toBe("Войти в кабинет");
    expect(kb[0]![0]!.url).toMatch(new RegExp(`^${STEND}/lk/vhod/t/[A-Za-z0-9_-]+$`));
    expect(copyOf(m.reply_markup)).toEqual([{ text: COPY_CODE_BUTTON, copy_text: { text: code } }]);
    expect(kb[0]![0]!.url).not.toContain(code);
    expect(m.text).toMatch(/^Код для входа: <code>\d{6}<\/code>\nДействует \d+ минут\. Никому не сообщайте\.$/);
  });

  it("«Админ»: то же — у кода входа в «Админ» copy_text с кодом из текста", async () => {
    const phone = phoneOf();
    const chat = ++chatSeq;
    process.env.ADMIN_PHONES = `+${phone}`;
    await share(phone, chat);
    const m = out.find((x) => CODE_MSG.test(x.text))!;
    expect(m.text).toContain("«Админ»");
    const code = CODE_MSG.exec(m.text)![1]!;
    expect(m.reply_markup!.inline_keyboard![0]![0]!.text).toBe("Войти в Админ");
    expect(copyOf(m.reply_markup)).toEqual([{ text: COPY_CODE_BUTTON, copy_text: { text: code } }]);
  });

  it("где кода нет — копирования нет: «Номер подключён», просьба поделиться номером, «код придёт, когда нажмёте кнопку»", async () => {
    const { handleLkUpdate } = await import("@/lib/lk/tg-bot");
    // незнакомый чат: просят номер, клавиатура «Поделиться»
    await handleLkUpdate({ message: { chat: { id: ++chatSeq, type: "private" }, from: { id: chatSeq }, text: "/start" } }, send);
    // номер без сотрудника с доступом: «Номер подключён», потом нейтральное «код придёт…»
    await share(phoneOf(), ++chatSeq);
    expect(out.length).toBeGreaterThanOrEqual(3);
    for (const x of out) {
      expect(CODE_MSG.test(x.text), x.text).toBe(false);
      expect(copyOf(x.reply_markup), x.text).toHaveLength(0);
    }
  });

  it("код не попадает в журнал консоли при выпуске (бот и «Админ»)", async () => {
    const p1 = phoneOf(), p2 = phoneOf();
    await staff(P + "b", p1);
    await share(p1, ++chatSeq);
    process.env.ADMIN_PHONES = `+${p2}`;
    await share(p2, ++chatSeq);
    const codes = out.map((x) => CODE_MSG.exec(x.text)?.[1]).filter((c): c is string => !!c);
    expect(codes).toHaveLength(2);
    const all = JSON.stringify(logs);
    for (const c of codes) expect(all).not.toContain(c);
  });
});
