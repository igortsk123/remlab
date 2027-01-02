import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// Z3491: приём ошибок браузера — `app/api/lk/client-error/route.ts` + `lib/lk/client-error.ts`. Тест вызывает ручку как есть (настоящий `Request`), журнал ловится через `console.warn`.
// Счётчик частоты — память процесса (хранилище подменяется на чистое в каждом тесте), время фиксируется: окно «минута» не перескочит посреди прогона.
// Числа в тесте (20 в минуту, 500, 300, 4096, 5 секунд) — отдельная копия из задачи, а не константы кода: поменяют код — тест покажет.

const hoisted = vi.hoisted(() => ({ dbCalls: vi.fn() }));
vi.mock("@/lib/db", () => ({ db: () => { hoisted.dbCalls(); throw new Error("в базу писать нельзя"); } }));

import { DELETE, GET, PATCH, POST, PUT } from "@/app/api/lk/client-error/route";
import { ochistitOshibku, ochistitTekst, putBezParametrov, sozdatOtpravku, type Sreda } from "@/lib/lk/client-error";
import { MemoryCounterStore } from "@/lib/ratelimit/store";

const URL_API = "http://localhost/api/lk/client-error";
const T0 = new Date("2027-01-01T12:00:05Z");   // 5-я секунда минуты: до конца окна 55 с

let warn: ReturnType<typeof vi.spyOn>;
const zhurnal = (): string[] => warn.mock.calls.map((c) => String(c[0]));

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(T0);
  (globalThis as unknown as { __remlabCounterStore?: unknown }).__remlabCounterStore = new MemoryCounterStore();
  hoisted.dbCalls.mockClear();
  warn = vi.spyOn(console, "warn").mockImplementation(() => {});
});
afterEach(() => {
  vi.useRealTimers();
  warn.mockRestore();
});

let n = 0;
const ip = () => `203.0.113.${(n++ % 250) + 1}`;
function post(body: unknown, o: { ip?: string; headers?: Record<string, string>; raw?: boolean } = {}): Promise<Response> {
  const text = o.raw ? String(body) : JSON.stringify(body);
  return Promise.resolve(POST(new Request(URL_API, { method: "POST", headers: { "content-type": "application/json", "x-forwarded-for": o.ip ?? ip(), ...o.headers }, body: text })));
}

describe("приём: частота", () => {
  it("20 запросов в минуту с одного адреса проходят (204), 21-й — 429 с Retry-After; другой адрес не задет", async () => {
    const a = "198.51.100.7";
    for (let i = 1; i <= 20; i++) expect((await post({ message: `сбой ${i}` }, { ip: a })).status, `запрос ${i}`).toBe(204);
    const r = await post({ message: "сбой 21" }, { ip: a });
    expect(r.status).toBe(429);
    expect(Number(r.headers.get("retry-after"))).toBeGreaterThanOrEqual(1);
    expect(Number(r.headers.get("retry-after"))).toBeLessThanOrEqual(60);
    expect(zhurnal()).toHaveLength(20);   // отказанный в журнал не попал
    expect((await post({ message: "другой адрес" }, { ip: "198.51.100.8" })).status).toBe(204);
  });

  it("лимит считает и негодные запросы (мусором лимит не обойти), а окно в минуту обновляется", async () => {
    const a = "198.51.100.9";
    for (let i = 0; i < 20; i++) expect((await post("не json", { ip: a, raw: true })).status).toBe(400);
    expect((await post({ message: "хороший" }, { ip: a })).status).toBe(429);
    vi.setSystemTime(new Date(T0.getTime() + 60_000));
    expect((await post({ message: "хороший" }, { ip: a })).status).toBe(204);
  });
});

describe("приём: обрезка", () => {
  it("сообщение — не больше 500 знаков; адрес страницы — только путь, без хоста, параметров и «#», не больше 300", async () => {
    await post({ message: "я".repeat(600), url: "https://rem-lab.online/lk/limit?tab=2&x=1#ниже", digest: "123456" });
    await post({ message: "короткое", url: `/lk/${"a-".repeat(200)}?q=1` });
    const [a, b] = zhurnal().map((l) => JSON.parse(l.replace("[lk-client-error] ", "")) as { message: string; path: string; digest?: string });
    expect(a!.message.length).toBe(500);
    expect(a!.message.endsWith("…")).toBe(true);
    expect(a!.path).toBe("/lk/limit");
    expect(a!.digest).toBe("123456");
    expect(b!.message).toBe("короткое");
    expect(b!.path.length).toBeLessThanOrEqual(300);
    expect(b!.path.startsWith("/lk/")).toBe(true);
    expect(b!.path).not.toContain("?");
  });

  it("отчёт по ошибке без адреса и digest принимается; digest с мусором отбрасывается", () => {
    expect(ochistitOshibku({ message: "м" })).toEqual({ ok: true, e: { message: "м", path: "", digest: "" } });
    expect(ochistitOshibku({ message: "м", digest: "<script>" })).toMatchObject({ ok: true, e: { digest: "" } });
    expect(ochistitOshibku({ message: "м", digest: "x".repeat(33) })).toMatchObject({ ok: true, e: { digest: "" } });
    expect(ochistitOshibku({ message: "м", url: 5 })).toMatchObject({ ok: true, e: { path: "" } });
  });

  it("putBezParametrov: хост и параметры уходят, не адрес — пусто", () => {
    expect(putBezParametrov("https://x.example/lk/a/b?c=1#d")).toBe("/lk/a/b");
    expect(putBezParametrov("/lk/kompaniya?staff=3")).toBe("/lk/kompaniya");
    expect(putBezParametrov("")).toBe("");
    expect(putBezParametrov(null)).toBe("");
  });
});

/** Всё, что не должно попасть в журнал, — отдельными строками, чтобы сообщение об ошибке называло, что именно просочилось. */
const СЕКРЕТЫ = [
  "+7 (999) 123-45-67", "89991234567", "8 999 123 45 67", "999 123-45-67",
  "482913",   // код входа рядом со словом «код»
  "rl_live_AbCdEf123456XyZ", "abcdefghijklmnopqrstuvwxyz0123456789ABCD",
  "ivan.petrov@example.com", "sessionid=SUPERSECRETCOOKIE", "Bearer ZZZtokenvalue12345678",
];

describe("приём: в журнале нет секретов", () => {
  it("телефоны в любом виде, код входа, ключи, токены, почта и куки из сообщения заменены на «[скрыто]»", async () => {
    const message = `Не вышло у ${СЕКРЕТЫ[0]}, ${СЕКРЕТЫ[1]}, ${СЕКРЕТЫ[2]}, ${СЕКРЕТЫ[3]}; код ${СЕКРЕТЫ[4]}; ключ ${СЕКРЕТЫ[5]} токен ${СЕКРЕТЫ[6]} почта ${СЕКРЕТЫ[7]} cookie: ${СЕКРЕТЫ[8]} Authorization: ${СЕКРЕТЫ[9]}`;
    expect((await post({ message })).status).toBe(204);
    const z = zhurnal().join("\n");
    for (const s of СЕКРЕТЫ) expect(z, `в журнале «${s}»`).not.toContain(s);
    expect(z).toContain("[скрыто]");
    expect(z).toContain("Не вышло у");   // полезный текст на месте
  });

  it("параметры адреса (token, phone) не попадают — путь без них; лишние поля тела (phone, cookie, body, stack, ua) отбрасываются, адрес человека не пишется", async () => {
    const adres = "203.0.113.77";
    await post({
      message: "сбой", url: "/lk/login?token=SECRETTOKEN123&phone=+79991234567", digest: "d1",
      phone: "+79991234567", cookie: "sid=COOKIEVALUE", authorization: "Bearer HDRVALUE", body: { phone: "+79990001122" }, stack: "at secretStackFrame (app.js:1)", ua: "Mozilla/5.0 UAPROBE",
    }, { ip: adres, headers: { cookie: "sid=REALCOOKIE", authorization: "Bearer REALHEADER", "user-agent": "UAPROBE" } });
    const z = zhurnal().join("\n");
    for (const s of ["SECRETTOKEN123", "79991234567", "COOKIEVALUE", "HDRVALUE", "79990001122", "secretStackFrame", "UAPROBE", "REALCOOKIE", "REALHEADER", adres]) expect(z, `в журнале «${s}»`).not.toContain(s);
    expect(JSON.parse(z.replace("[lk-client-error] ", ""))).toEqual({ message: "сбой", path: "/lk/login", digest: "d1" });
  });

  it("обрезка входа не оставляет кусок секрета на краю: ключ из 40 знаков, оборванный на 2000-м знаке (остаток 20 < 24, маска его не увидит), не остаётся в тексте", () => {
    const vhod = `${"я".repeat(1980)}${"k".repeat(40)} конец`;
    expect(ochistitTekst(vhod)).not.toMatch(/k{10}/);
  });

  it("успех — ровно одна строка в журнал, ответ 204 без тела, базы не трогали", async () => {
    const r = await post({ message: "один сбой", url: "/lk" });
    expect(r.status).toBe(204);
    expect(await r.text()).toBe("");
    expect(zhurnal()).toHaveLength(1);
    expect(zhurnal()[0]).toMatch(/^\[lk-client-error\] \{/);
    expect(hoisted.dbCalls).not.toHaveBeenCalled();
  });
});

describe("приём: неверный метод и тело — 4xx, без падения и без записи", () => {
  it("GET, PUT, PATCH, DELETE — 405 с Allow: POST", async () => {
    for (const h of [GET, PUT, PATCH, DELETE]) {
      const r = await h();
      expect(r.status).toBe(405);
      expect(r.headers.get("allow")).toBe("POST");
    }
    expect(zhurnal()).toHaveLength(0);
  });

  it("тело не JSON, null, число, строка, массив, пустой объект, пустое сообщение, сообщение не строкой — 400", async () => {
    const плохие: [unknown, string][] = [["не json", "raw"], [null, "bad_body"], [42, "bad_body"], ["строка", "bad_body"], [[{ message: "м" }], "bad_body"], [{}, "bad_message"], [{ message: "" }, "bad_message"], [{ message: "   " }, "bad_message"], [{ message: 7 }, "bad_message"], [{ message: { a: 1 } }, "bad_message"]];
    for (const [t, kod] of плохие) {
      const r = await post(t, { raw: kod === "raw" });
      expect(r.status, JSON.stringify(t)).toBe(400);
      expect(((await r.json()) as { error: string }).error).toBe(kod === "raw" ? "bad_body" : kod);
    }
    expect((await post("", { raw: true })).status).toBe(400);   // пустое тело
    expect(zhurnal()).toHaveLength(0);
  });

  it("тело больше 4 КБ (и по заголовку, и по факту) — 413; ровно в пределах — принято", async () => {
    expect((await post({ message: "м", pad: "я".repeat(3000) })).status).toBe(413);   // 3000 кириллических знаков = 6000 байт
    expect((await post({ message: "м" }, { headers: { "content-length": "999999" } })).status).toBe(413);
    expect((await post({ message: "м", pad: "a".repeat(3900) })).status).toBe(204);
    expect(zhurnal()).toHaveLength(1);
  });

  it("чужой Origin — 403 и без записи; свой Origin — принято", async () => {
    expect((await post({ message: "м" }, { headers: { origin: "https://evil.example" } })).status).toBe(403);
    expect((await post({ message: "м" }, { headers: { origin: "http://localhost" } })).status).toBe(204);
    expect(zhurnal()).toHaveLength(1);
  });
});

describe("браузер: отправка не чаще раза в 5 секунд и никогда не бросает ошибок", () => {
  const ustroit = (o: Partial<Sreda> = {}) => {
    const st = { t: 1_000_000, beacon: vi.fn((u: string, b: Blob) => Boolean(u && b)), fetch: vi.fn((u: string, i: unknown) => Promise.resolve(u && i)) };
    const env: Sreda = { now: () => st.t, beacon: st.beacon, fetch: st.fetch as unknown as Sreda["fetch"], path: () => "/lk/limit", ...o };
    return { st, send: sozdatOtpravku(env) };
  };

  it("первая ошибка уходит через sendBeacon на наш адрес: только message, url (путь) и digest; вторая в пределах 5 секунд — нет; после 5 секунд — да", async () => {
    const { st, send } = ustroit();
    expect(send({ message: "Сбой экрана", digest: "abc123", stack: "СТЕК", extra: 1 })).toBe(true);
    const [url, blob] = st.beacon.mock.calls[0]!;
    expect(url).toBe("/api/lk/client-error");
    expect(blob.type).toBe("application/json");
    expect(JSON.parse(await blob.text())).toEqual({ message: "Сбой экрана", url: "/lk/limit", digest: "abc123" });
    st.t += 4999;
    expect(send({ message: "ещё" })).toBe(false);
    expect(st.beacon).toHaveBeenCalledTimes(1);
    st.t += 1;
    expect(send({ message: "ещё" })).toBe(true);
    expect(st.beacon).toHaveBeenCalledTimes(2);
  });

  it("нет sendBeacon — fetch с keepalive; sendBeacon отказал или бросил — тоже fetch", () => {
    const a = ustroit({ beacon: undefined });
    expect(a.send({ message: "м" })).toBe(true);
    expect(a.st.fetch).toHaveBeenCalledTimes(1);
    expect(a.st.fetch.mock.calls[0]![1]).toMatchObject({ method: "POST", keepalive: true, headers: { "content-type": "application/json" } });
    const b = ustroit({ beacon: () => false });
    expect(b.send({ message: "м" })).toBe(true);
    expect(b.st.fetch).toHaveBeenCalledTimes(1);
    const c = ustroit({ beacon: () => { throw new Error("beacon упал"); } });
    expect(c.send({ message: "м" })).toBe(true);
    expect(c.st.fetch).toHaveBeenCalledTimes(1);
  });

  it("любой сбой внутри отправки наружу не выходит: fetch отказал или бросил, path бросает, ошибка — null, число, строка, цикл; отправить нечем — false", async () => {
    const f1 = ustroit({ beacon: undefined, fetch: () => Promise.reject(new Error("сеть")) });
    expect(() => f1.send({ message: "м" })).not.toThrow();
    const f2 = ustroit({ beacon: undefined, fetch: () => { throw new Error("fetch упал"); } });
    expect(() => f2.send({ message: "м" })).not.toThrow();
    expect(f2.send({ message: "м" })).toBe(false);   // (та же отправка через 0 мс — и так отказ по частоте, и не бросает)
    const p = ustroit({ path: () => { throw new Error("location"); } });
    expect(p.send({ message: "м" })).toBe(false);
    const круг: Record<string, unknown> = { message: "м" };
    круг.сам = круг;
    for (const e of [null, undefined, 5, "просто строка", круг, { message: { a: 1 } }]) {
      const x = ustroit();
      expect(() => x.send(e), String(e)).not.toThrow();
    }
    const пусто = ustroit({ beacon: undefined, fetch: undefined });
    expect(пусто.send({ message: "м" })).toBe(false);
    await Promise.resolve();   // отклонённый fetch не остаётся необработанным
  });
});
