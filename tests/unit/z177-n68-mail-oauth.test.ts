import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// Z177-n68 (владелец TG 603, «512 да»): письма партнёрам и пробное письмо — с ящика palmarius.ru@yandex.ru через вход Яндекса (OAuth2), пароля приложения нет.
// `sendLeadEmail` выбирает способ входа по env: OAuth (готовый токен ИЛИ clientId+secret+refresh) важнее пароля; нет ничего — тихий отказ, как было.
// Транспорт nodemailer подменён — письма никуда не уходят, значения в тестах выдуманные.

const m = vi.hoisted(() => ({ sendMail: vi.fn(async () => ({ messageId: "x" })), createTransport: vi.fn() }));
vi.mock("nodemailer", () => ({ default: { createTransport: m.createTransport } }));

import { sendLeadEmail } from "@/lib/leads/mailer";

const NAMES = [
  "LEADS_SMTP_USER", "LEADS_SMTP_PASS", "LEADS_SMTP_HOST", "LEADS_SMTP_PORT", "LEADS_SMTP_OAUTH_USER", "LEADS_SMTP_OAUTH_ACCESS_TOKEN",
  "LEADS_SMTP_OAUTH_CLIENT_ID", "LEADS_SMTP_OAUTH_CLIENT_SECRET", "LEADS_SMTP_OAUTH_REFRESH_TOKEN",
];
const SECRETS = ["tok-ACCESS-секрет", "cid-CLIENT-секрет", "csec-SECRET-секрет", "ref-REFRESH-секрет", "pass-ПАРОЛЬ-секрет"];
const env = (v: Record<string, string>) => { for (const [k, x] of Object.entries(v)) vi.stubEnv(k, x); };
const cfg = () => (m.createTransport.mock.calls[0] as unknown as [{ host: string; port: number; secure: boolean; auth: Record<string, unknown> }])[0];
const mail = () => (m.sendMail.mock.calls[0] as unknown as [{ from: string; to: string }])[0];

describe("Z177-n68: почта — вход Яндекса (OAuth2) вместо пароля приложения", () => {
  beforeEach(() => {
    m.sendMail.mockReset().mockImplementation(async () => ({ messageId: "x" }));
    m.createTransport.mockReset().mockImplementation(() => ({ sendMail: m.sendMail }));
    for (const n of NAMES) vi.stubEnv(n, "");
  });
  afterEach(() => vi.unstubAllEnvs());

  it("готовый токен: auth = OAuth2 + user + accessToken; пароля в настройках нет; хост smtp.yandex.ru:465; From — адрес OAuth", async () => {
    env({ LEADS_SMTP_OAUTH_USER: "palmarius.ru@yandex.ru", LEADS_SMTP_OAUTH_ACCESS_TOKEN: "tok-ACCESS-секрет" });
    expect(await sendLeadEmail("a@x.test", "Тема", "Текст")).toBe(true);
    const c = cfg();
    expect(c).toMatchObject({ host: "smtp.yandex.ru", port: 465, secure: true });
    expect(c.auth).toEqual({ type: "OAuth2", user: "palmarius.ru@yandex.ru", accessToken: "tok-ACCESS-секрет" });
    expect(c.auth).not.toHaveProperty("pass");
    expect(mail().from).toBe("remont-lab <palmarius.ru@yandex.ru>");
  });

  it("пара клиент + секрет + refresh: auth = OAuth2 с clientId/clientSecret/refreshToken и адресом обмена токена Яндекса; готового токена нет", async () => {
    env({ LEADS_SMTP_OAUTH_USER: "palmarius.ru@yandex.ru", LEADS_SMTP_OAUTH_CLIENT_ID: "cid-CLIENT-секрет", LEADS_SMTP_OAUTH_CLIENT_SECRET: "csec-SECRET-секрет", LEADS_SMTP_OAUTH_REFRESH_TOKEN: "ref-REFRESH-секрет" });
    expect(await sendLeadEmail("a@x.test", "Тема", "Текст")).toBe(true);
    expect(cfg().auth).toEqual({
      type: "OAuth2", user: "palmarius.ru@yandex.ru", clientId: "cid-CLIENT-секрет", clientSecret: "csec-SECRET-секрет", refreshToken: "ref-REFRESH-секрет",
      accessUrl: "https://oauth.yandex.ru/token",
    });
  });

  it("OAuth важнее пароля: заданы оба — берётся OAuth, пароль не используется; готовый токен важнее refresh", async () => {
    env({
      LEADS_SMTP_USER: "old@x.test", LEADS_SMTP_PASS: "pass-ПАРОЛЬ-секрет", LEADS_SMTP_OAUTH_USER: "palmarius.ru@yandex.ru", LEADS_SMTP_OAUTH_ACCESS_TOKEN: "tok-ACCESS-секрет",
      LEADS_SMTP_OAUTH_CLIENT_ID: "cid-CLIENT-секрет", LEADS_SMTP_OAUTH_CLIENT_SECRET: "csec-SECRET-секрет", LEADS_SMTP_OAUTH_REFRESH_TOKEN: "ref-REFRESH-секрет",
    });
    expect(await sendLeadEmail("a@x.test", "s", "t")).toBe(true);
    expect(cfg().auth).toEqual({ type: "OAuth2", user: "palmarius.ru@yandex.ru", accessToken: "tok-ACCESS-секрет" });
    expect(JSON.stringify(m.createTransport.mock.calls)).not.toContain("pass-ПАРОЛЬ-секрет");
    expect(mail().from).toBe("remont-lab <palmarius.ru@yandex.ru>");
  });

  it("OAuth неполный (адрес без токена; или токен без адреса; refresh без секрета) — это не OAuth: идёт пароль, а нет пароля — тихий отказ", async () => {
    env({ LEADS_SMTP_OAUTH_USER: "palmarius.ru@yandex.ru", LEADS_SMTP_OAUTH_CLIENT_ID: "cid-CLIENT-секрет", LEADS_SMTP_OAUTH_REFRESH_TOKEN: "ref-REFRESH-секрет" });
    expect(await sendLeadEmail("a@x.test", "s", "t")).toBe(false);
    expect(m.createTransport).not.toHaveBeenCalled();
    env({ LEADS_SMTP_OAUTH_ACCESS_TOKEN: "tok-ACCESS-секрет", LEADS_SMTP_OAUTH_USER: "", LEADS_SMTP_USER: "box@x.test", LEADS_SMTP_PASS: "pass-ПАРОЛЬ-секрет" });
    expect(await sendLeadEmail("a@x.test", "s", "t")).toBe(true);
    expect(cfg().auth).toEqual({ user: "box@x.test", pass: "pass-ПАРОЛЬ-секрет" });
  });

  it("без OAuth — прежний вход по логину и паролю, письмо как было", async () => {
    env({ LEADS_SMTP_USER: "box@x.test", LEADS_SMTP_PASS: "pass-ПАРОЛЬ-секрет" });
    expect(await sendLeadEmail("a@x.test", "Тема", "Текст")).toBe(true);
    expect(cfg()).toMatchObject({ host: "smtp.yandex.ru", port: 465, secure: true, auth: { user: "box@x.test", pass: "pass-ПАРОЛЬ-секрет" } });
    expect(mail().from).toBe("remont-lab <box@x.test>");
  });

  it("нет ничего — тихий отказ: false, транспорт не создаётся; нет адресата — тоже", async () => {
    expect(await sendLeadEmail("a@x.test", "s", "t")).toBe(false);
    env({ LEADS_SMTP_OAUTH_USER: "palmarius.ru@yandex.ru", LEADS_SMTP_OAUTH_ACCESS_TOKEN: "tok-ACCESS-секрет" });
    expect(await sendLeadEmail("", "s", "t")).toBe(false);
    expect(m.createTransport).not.toHaveBeenCalled();
  });

  it("значения не попадают в журнал и ошибки: транспорт упал с токеном в тексте — false, в console и в stdout ничего из секретов", async () => {
    env({ LEADS_SMTP_OAUTH_USER: "palmarius.ru@yandex.ru", LEADS_SMTP_OAUTH_CLIENT_ID: "cid-CLIENT-секрет", LEADS_SMTP_OAUTH_CLIENT_SECRET: "csec-SECRET-секрет", LEADS_SMTP_OAUTH_REFRESH_TOKEN: "ref-REFRESH-секрет" });
    m.sendMail.mockRejectedValueOnce(new Error("Invalid login: ref-REFRESH-секрет tok-ACCESS-секрет csec-SECRET-секрет"));
    const out: string[] = [];
    const spies = (["log", "info", "warn", "error", "debug"] as const).map((k) => vi.spyOn(console, k).mockImplementation((...a: unknown[]) => void out.push(a.map(String).join(" "))));
    const w = vi.spyOn(process.stdout, "write").mockImplementation((s: string | Uint8Array) => (out.push(String(s)), true));
    const e = vi.spyOn(process.stderr, "write").mockImplementation((s: string | Uint8Array) => (out.push(String(s)), true));
    try {
      expect(await sendLeadEmail("a@x.test", "s", "t")).toBe(false);
    } finally {
      for (const s of [...spies, w, e]) s.mockRestore();
    }
    for (const s of SECRETS) expect(out.join("\n")).not.toContain(s);
  });

  it("настройки хоста и порта по-прежнему берутся из LEADS_SMTP_HOST/PORT (и для OAuth)", async () => {
    env({ LEADS_SMTP_OAUTH_USER: "palmarius.ru@yandex.ru", LEADS_SMTP_OAUTH_ACCESS_TOKEN: "tok-ACCESS-секрет", LEADS_SMTP_HOST: "smtp.example.test", LEADS_SMTP_PORT: "2465" });
    await sendLeadEmail("a@x.test", "s", "t");
    expect(cfg()).toMatchObject({ host: "smtp.example.test", port: 2465 });
  });

  it("настоящий nodemailer принимает наш auth: XOAUTH2 отдаёт заданный токен без обращения к Яндексу (строку SASL собирает сам SMTP-клиент)", async () => {
    env({ LEADS_SMTP_OAUTH_USER: "palmarius.ru@yandex.ru", LEADS_SMTP_OAUTH_ACCESS_TOKEN: "tok-ACCESS-секрет" });
    await sendLeadEmail("a@x.test", "s", "t");
    const real = await vi.importActual<{ default: { createTransport: (o: unknown) => { _auth?: unknown; getSocket?: unknown } } }>("nodemailer");
    const tr = real.default.createTransport({ ...cfg(), host: "127.0.0.1", port: 1 });
    expect(tr).toBeTruthy();
    const XOAuth2 = (await vi.importActual<{ default: new (o: unknown, l?: unknown) => { getToken: (r: boolean, cb: (e: Error | null, t: string) => void) => void } }>("nodemailer/lib/xoauth2")).default;
    const tok = await new Promise<string>((ok, bad) => new XOAuth2(cfg().auth).getToken(false, (e, t) => (e ? bad(e) : ok(t))));
    expect(tok).toBe("tok-ACCESS-секрет");
  });
});
