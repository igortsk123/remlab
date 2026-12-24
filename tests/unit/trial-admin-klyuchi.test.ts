import { randomBytes } from "node:crypto";
import { describe, expect, it } from "vitest";
import { ACCESS_LOG_DAYS, UA_MAX, accessLogDays, accessLogOn, seenOf, visitorSeen } from "@/lib/trial/access-log";
import { adminKeyHash, csvCell, cursorOf, IP_Q_RE, isAdmin, parseCursor, toCsv, type AdminRow } from "@/lib/trial/admin";
import { keyBoxOn, openEditKey, sealEditKey } from "@/lib/trial/key-box";

// Ссылки и IP для админа (T-20261223-admin-klyuchi): шифр ключа правки, вход админа, курсор, выгрузка для Excel, журнал доступа — без базы.
// С базой (загрузка, подтверждение, уборка, ручки) — `trial-admin-klyuchi-db.test.ts`; путь человека «как было» — `try-kak-bylo-klyuchi.test.ts`.

const ID = "Abcdefghijklmnopqrstuv";
const ID2 = "Bbcdefghijklmnopqrstuv";
const KEY = "K".repeat(22);
const sec = () => randomBytes(32).toString("base64");

describe("ключ правки шифром (key-box)", () => {
  it("нет секрета или он не 32 байта — выключено: ключ не сохраняем", () => {
    expect(keyBoxOn({})).toBe(false);
    expect(sealEditKey(ID, KEY, {})).toBeNull();
    const short = randomBytes(31).toString("base64");
    expect(keyBoxOn({ TRIAL_KEY_SECRET: short })).toBe(false);
    expect(sealEditKey(ID, KEY, { TRIAL_KEY_SECRET: short })).toBeNull();
  });

  it("туда и обратно; запись — v1.<kid>.<iv>.<tag>.<шифр>, ключа в ней нет, каждый раз своя", () => {
    const env = { TRIAL_KEY_SECRET: sec() };
    const a = sealEditKey(ID, KEY, env)!;
    expect(a).toMatch(/^v1\.[0-9a-f]{8}\.[A-Za-z0-9_-]{16}\.[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]+$/);
    expect(a).not.toContain(KEY);
    expect(openEditKey(ID, a, env)).toBe(KEY);
    expect(sealEditKey(ID, KEY, env)).not.toBe(a);
  });

  it("шифр привязан к заданию: в другом задании не открывается", () => {
    const env = { TRIAL_KEY_SECRET: sec() };
    expect(openEditKey(ID2, sealEditKey(ID, KEY, env)!, env)).toBeNull();
  });

  it("порча, подмена, чужой секрет — null; смена секрета: прежний в _PREV читает старые записи", () => {
    const old = { TRIAL_KEY_SECRET: sec() };
    const box = sealEditKey(ID, KEY, old)!;
    const [v, kid, iv, tag, ct] = box.split(".");
    const flip = (s: string) => (s[0] === "A" ? "B" : "A") + s.slice(1);
    for (const bad of [[v, kid, iv, tag, flip(ct!)], [v, kid, iv, flip(tag!), ct], [v, kid, flip(iv!), tag, ct], ["v2", kid, iv, tag, ct], [v, kid, iv, tag]]) {
      expect(openEditKey(ID, bad.join("."), old)).toBeNull();
    }
    expect(openEditKey(ID, `${box}.x`, old)).toBeNull();
    const next = { TRIAL_KEY_SECRET: sec() };
    expect(openEditKey(ID, box, next)).toBeNull();
    expect(openEditKey(ID, box, { ...next, TRIAL_KEY_SECRET_PREV: old.TRIAL_KEY_SECRET })).toBe(KEY);
  });

  it("Н1 (приёмка r5): усечённый тег GCM (4, 8, 12, 15 байт) и лишний байт — null; тег только 16 байт", () => {
    const env = { TRIAL_KEY_SECRET: sec() };
    const [v, kid, iv, tag, ct] = sealEditKey(ID, KEY, env)!.split(".");
    const t = Buffer.from(tag!, "base64url");
    expect(t.length).toBe(16);
    for (const n of [4, 8, 12, 15]) expect(openEditKey(ID, [v, kid, iv, t.subarray(0, n).toString("base64url"), ct].join("."), env)).toBeNull();
    expect(openEditKey(ID, [v, kid, iv, Buffer.concat([t, Buffer.from([0])]).toString("base64url"), ct].join("."), env)).toBeNull();
  });
});

describe("поиск по IP (приёмка r5 Н4 / A7)", () => {
  it("только цифры, a–f, точка, двоеточие, до 45 знаков: % и _ (маски LIKE) и прочее — отказ (ручка ответит 400)", () => {
    for (const ok of ["1", "10.0.", "193.187.96.6", "2a02:6b8::1", "ABCD:ef::", "f".repeat(45)]) expect(IP_Q_RE.test(ok)).toBe(true);
    for (const bad of ["", "%", "1%", "10.0.%", "_", "1_2", "10.0.0._", "1 2", "1\n", "1;", "'", "g", "f".repeat(46), "1.2.3.4/24"]) expect(IP_Q_RE.test(bad)).toBe(false);
  });
});

describe("вход админа", () => {
  const key = `rl_admin_${"a1B2_-".repeat(7)}x`;
  const h = (v: string | null) => new Headers(v === null ? {} : { authorization: v });
  it("нет TRIAL_ADMIN_KEY_HASH или он не sha256 — никто не админ", () => {
    expect(key).toHaveLength(52);
    expect(isAdmin(h(`Bearer ${key}`), {})).toBe(false);
    expect(isAdmin(h(`Bearer ${key}`), { TRIAL_ADMIN_KEY_HASH: "zz" })).toBe(false);
  });
  it("верный ключ — да (хеш в любом регистре); чужой, кривой, без Bearer — нет", () => {
    const env = { TRIAL_ADMIN_KEY_HASH: adminKeyHash(key).toUpperCase() };
    expect(isAdmin(h(`Bearer ${key}`), env)).toBe(true);
    expect(isAdmin(h(`Bearer ${key.slice(0, -1)}y`), env)).toBe(false);
    expect(isAdmin(h(key), env)).toBe(false);
    expect(isAdmin(h(`Bearer ${key} x`), env)).toBe(false);
    expect(isAdmin(h(null), env)).toBe(false);
    const short = key.slice(0, -1);   // хеш короткого совпал бы — вид ключа проверяется до хеша
    expect(isAdmin(h(`Bearer ${short}`), { TRIAL_ADMIN_KEY_HASH: adminKeyHash(short) })).toBe(false);
  });
});

describe("курсор страницы", () => {
  it("туда и обратно — с микросекундами, без обрезки; битый — null", () => {
    const at = "2026-12-24T10:15:03.000123Z";
    expect(parseCursor(cursorOf({ at, id: ID }))).toEqual({ at, id: ID });
    for (const s of ["", "xx", Buffer.from(`${at}|bad`).toString("base64url"), Buffer.from(`nope|${ID}`).toString("base64url"),
      Buffer.from(`2026-12-24T10:15:03.000Z|${ID}`).toString("base64url"),   // до миллисекунд — не наш курсор
      Buffer.from(`${at}|${ID}|x`).toString("base64url")]) expect(parseCursor(s)).toBeNull();
  });
});

describe("выгрузка для Excel", () => {
  it("ячейка: кавычки удвоены, формулы обезврежены", () => {
    expect(csvCell(null)).toBe('""');
    expect(csvCell('a"b')).toBe('"a""b"');
    for (const f of ["=1+1", "+7", "-2", "@SUM(A1)", "\tx"]) expect(csvCell(f)).toBe(`"'${f}"`);
    expect(csvCell("203.0.113.7")).toBe('"203.0.113.7"');
  });
  it("файл: BOM, заголовок, строки через CRLF, ссылка покупателя — полным адресом", () => {
    const row: AdminRow = { id: ID, source: "try", createdAt: "2026-12-24T10:00:00.000Z", status: "done", activated: true,
      activatedAt: "2026-12-24T10:30:00.000Z", buyerUrl: `/try/${ID}`, agentLink: "saved",
      upload: { ip: "203.0.113.7", ua: "=evil", at: "2026-12-24T10:00:00.000Z" }, confirm: null };
    const csv = toCsv([row], "https://remont-lab.online");
    expect(csv.startsWith("\uFEFF")).toBe(true);
    const lines = csv.slice(1).split("\r\n");
    expect(lines).toHaveLength(3);
    expect(lines[2]).toBe("");
    expect(lines[0]!.split(";")).toHaveLength(12);
    expect(lines[1]).toContain(`"https://remont-lab.online/try/${ID}"`);
    expect(lines[1]).toContain(`"'=evil"`);
    expect(lines[1]).toContain('"да"');
    expect(lines[1]).toContain('"сохранена"');
  });
});

describe("журнал доступа", () => {
  it("выключатель — только «1»; срок — целое ≥ 1, иначе 365", () => {
    expect(accessLogOn({})).toBe(false);
    expect(accessLogOn({ TRIAL_ACCESS_LOG: "true" })).toBe(false);
    expect(accessLogOn({ TRIAL_ACCESS_LOG: "1" })).toBe(true);
    expect(accessLogDays({})).toBe(ACCESS_LOG_DAYS);
    expect(ACCESS_LOG_DAYS).toBe(365);
    expect(accessLogDays({ TRIAL_ACCESS_LOG_DAYS: "30" })).toBe(30);
    for (const v of ["0", "-1", "1.5", "abc", ""]) expect(accessLogDays({ TRIAL_ACCESS_LOG_DAYS: v })).toBe(365);
  });
  it("IP — как у лимитов; браузер — без управляющих знаков, не длиннее 400; выключено — посетителя нет", () => {
    const h = new Headers({ "x-forwarded-for": "203.0.113.7, 10.0.0.1", "user-agent": `Mozilla\tX\u0001${"y".repeat(500)}` });
    const s = seenOf(h, {});
    expect(s.ip).toBe("203.0.113.7");
    expect(s.ua).toHaveLength(UA_MAX);
    expect(s.ua!.startsWith("Mozilla X ")).toBe(true);
    expect(seenOf(new Headers(), {})).toEqual({ ip: "local", ua: null });
    expect(visitorSeen(h, {})).toBeNull();
    expect(visitorSeen(h, { TRIAL_ACCESS_LOG: "1" })).toEqual(s);
  });
});
