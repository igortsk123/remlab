import { randomBytes } from "node:crypto";
import { describe, expect, it } from "vitest";
import { open, seal } from "@/lib/partner-api/secret-box";
import { addressAllowed, guardedLookup, internalAllowList, internalAllowed, nameLeadsInside, signatureHeader, signOne, urlAllowed } from "@/lib/partner-api/webhook";

// Вебхук партнёрам (план partner-api-01 § «Ручки v1» п. 8, § «Защита»; П2) без базы и сети: подпись по эталону Standard Webhooks,
// внутренние адреса — отказ (и по имени после DNS), секрет — шифром ключа сервера с номером ключа.

const K1 = randomBytes(32).toString("base64");
const K2 = randomBytes(32).toString("base64");

describe("подпись Standard Webhooks", () => {
  it("эталон спецификации: секрет, номер, время, тело → v1,g0hM…", () => {
    const sig = signOne("whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw", "msg_p5jXN8AQM9LWM0D4loKWxJek", 1614265330, '{"test": 2432232314}');
    expect(sig).toBe("v1,g0hM9SsE+OTPJTGt/tmIKtSyZlE3uFJELVlNIOLJ1OE=");
  });
  it("смена секрета: две подписи через пробел, каждая — своим секретом; другое тело или номер — другая подпись", () => {
    const a = "whsec_" + randomBytes(24).toString("base64");
    const b = "whsec_" + randomBytes(24).toString("base64");
    const h = signatureHeader([a, b], "msg_1", 100, "{}");
    expect(h.split(" ")).toEqual([signOne(a, "msg_1", 100, "{}"), signOne(b, "msg_1", 100, "{}")]);
    expect(signOne(a, "msg_1", 100, "{ }")).not.toBe(signOne(a, "msg_1", 100, "{}"));
    expect(signOne(a, "msg_2", 100, "{}")).not.toBe(signOne(a, "msg_1", 100, "{}"));
  });
});

describe("адрес вебхука", () => {
  it.each([
    "10.0.0.1", "127.0.0.1", "0.0.0.0", "169.254.169.254", "172.16.0.1", "172.31.255.255", "192.168.1.1", "100.64.0.1", "224.0.0.1", "255.255.255.255",
    "198.18.0.1", "192.0.2.1", "::1", "::", "fc00::1", "fd12::1", "fe80::1", "ff02::1", "::ffff:10.0.0.1", "::ffff:127.0.0.1", "64:ff9b::a00:1", "2001:db8::1", "не-адрес",
  ])("внутренний или служебный %s — нельзя", (ip) => expect(addressAllowed(ip)).toBe(false));
  it.each(["8.8.8.8", "172.32.0.1", "100.128.0.1", "2a00:1450:4001::1", "::ffff:8.8.8.8"])("наружный %s — можно", (ip) => expect(addressAllowed(ip)).toBe(true));

  it.each([
    "http://partner.example/hook", "https://user:pw@partner.example/hook", "https://localhost/x", "https://remlab-app:3000/x", "https://db.internal/x",
    "https://printer.local/x", "https://10.0.0.5/x", "https://[::1]/x", "https://[fd00::1]/x", "https://169.254.169.254/latest", "ftp://partner.example/x", "мусор",
  ])("адрес %s — отказ", (u) => expect(urlAllowed(u)).toBe(false));
  it.each(["https://partner.example/hooks/remlab", "https://api.partner.co.uk:8443/h?x=1", "https://8.8.8.8/h"])("адрес %s — годен", (u) => expect(urlAllowed(u)).toBe(true));

  // Н3 (приёмка r5): туннели с вложенным IPv4, иная запись тех же адресов, точка в конце имени
  it.each([
    "2002:7f00:1::", "2002:a00:1::1", "2002:808:808::1", "2001:0:4136:e378:8000:63bf:3fff:fdd2", "2001::1", "192.88.99.1",
    "0:0:0:0:0:0:0:1", "0000::0001", "0:0::", "::127.0.0.1", "::7f00:1", "::ffff:7f00:1", "::ffff:a00:1", "0:0:0:0:0:ffff:10.0.0.1",
    "2001:0db8::1", "0fc0::1", "fd00:0::1", "fe80::1%eth0", "fec0::1", "100::1", "64:ff9b:1::a00:1", "4000::1", "3fff::1", "3fff:fff::1",
  ])("внутренний, туннель или служебный %s — нельзя", (ip) => expect(addressAllowed(ip)).toBe(false));
  it.each(["2a00:1450:4001:0828::200e", "2001:4860:4860::8888", "2606:4700::1111", "::ffff:808:808", "0:0:0:0:0:ffff:8.8.8.8", "3fff:1000::1", "2c0f:fb50::1"])(
    "наружный %s — можно",
    (ip) => expect(addressAllowed(ip)).toBe(true),
  );
  it.each(["https://localhost./x", "https://localhost../x", "https://printer.local./x", "https://db.internal./x", "https://[2002:7f00:1::]/x", "https://[2001::1]/x", "https://127.0.0.1./x", "https://./x"])(
    "адрес %s — отказ",
    (u) => expect(urlAllowed(u)).toBe(false),
  );
  it("точка в конце обычного имени — годен (то же имя)", () => expect(urlAllowed("https://partner.example./h")).toBe(true));
});

describe("сверка имени при сохранении (Н3)", () => {
  const dns = (list: { address: string; family: number }[] | null, delayMs = 0) =>
    ((_h: string, _o: unknown, cb: (e: Error | null, l: unknown) => void) =>
      setTimeout(() => (list ? cb(null, list) : cb(Object.assign(new Error("ENOTFOUND"), { code: "ENOTFOUND" }), [])), delayMs)) as never;
  it("имя ведёт внутрь (любой из адресов) — true; все наружные — false", async () => {
    expect(await nameLeadsInside("127.0.0.1.nip.io", dns([{ address: "127.0.0.1", family: 4 }]))).toBe(true);
    expect(await nameLeadsInside("mix.example", dns([{ address: "8.8.8.8", family: 4 }, { address: "2002:a00:1::", family: 6 }]))).toBe(true);
    expect(await nameLeadsInside("ok.example", dns([{ address: "8.8.8.8", family: 4 }, { address: "2606:4700::1111", family: 6 }]))).toBe(false);
  });
  it("имени нет, DNS молчит дольше срока, IP в адресе — false (решает проверка при отправке)", async () => {
    expect(await nameLeadsInside("nope.example", dns(null))).toBe(false);
    expect(await nameLeadsInside("slow.example", dns([{ address: "10.0.0.1", family: 4 }], 200), 20)).toBe(false);
    expect(await nameLeadsInside("10.0.0.1", dns([{ address: "10.0.0.1", family: 4 }]))).toBe(false);
  });

  const fake = (list: { address: string; family: number }[]) =>
    ((_h: string, _o: unknown, cb: (e: null, a: { address: string; family: number }[]) => void) => cb(null, list)) as never;
  const ask = (list: { address: string; family: number }[]) => new Promise<{ err: string | null; addr: unknown }>((res) =>
    guardedLookup(fake(list))("partner.example", { all: false }, (err, addr) => res({ err: err?.message ?? null, addr })));
  it("DNS на каждом соединении: имя даёт внутренний адрес хоть одним — отказ; все наружные — первый", async () => {
    expect(await ask([{ address: "93.184.216.34", family: 4 }, { address: "10.0.0.7", family: 4 }])).toEqual({ err: "blocked_address", addr: "" });
    expect(await ask([{ address: "fd00::5", family: 6 }])).toEqual({ err: "blocked_address", addr: "" });
    expect(await ask([])).toEqual({ err: "blocked_address", addr: "" });
    expect(await ask([{ address: "93.184.216.34", family: 4 }])).toEqual({ err: null, addr: "93.184.216.34" });
  });
});

describe("секрет — шифром ключа сервера", () => {
  it("туда-обратно; запись не содержит секрета; каждый раз разная", () => {
    const env = { PARTNER_SECRET_KEY: K1 };
    const OWN = "partner-a-owner-7f3c";   // не «p-a»: 3 знака случайно встречаются в base64 записи (CI 23c08baef, 30.12 09:24)
    const a = seal("whsec_abc", OWN, env);
    expect(a).toMatch(/^v2\.[0-9a-f]{8}\./);
    expect(a).not.toContain("whsec_");   // не «abc»: короткая подстрока случайно встречается в hex-ключе и base64 (пуш падал 26.12)
    expect(a).not.toContain(OWN);
    expect(seal("whsec_abc", OWN, env)).not.toBe(a);
    expect(open(a, OWN, env)).toBe("whsec_abc");
  });
  it("смена ключа: прежний в PARTNER_SECRET_KEY_PREV читает старые записи; без него — null; чужой ключ и подмена — null", () => {
    const old = seal("s1", "p-a", { PARTNER_SECRET_KEY: K1 });
    expect(open(old, "p-a", { PARTNER_SECRET_KEY: K2, PARTNER_SECRET_KEY_PREV: K1 })).toBe("s1");
    expect(open(old, "p-a", { PARTNER_SECRET_KEY: K2 })).toBeNull();
    const parts = old.split(".");
    const bad = [...parts.slice(0, 4), Buffer.from("x" + Buffer.from(parts[4]!, "base64url").toString("latin1")).toString("base64url")].join(".");
    expect(open(bad, "p-a", { PARTNER_SECRET_KEY: K1 })).toBeNull();
    expect(open("v2.zz", "p-a", { PARTNER_SECRET_KEY: K1 })).toBeNull();
  });
  it("нет ключа сервера или он не 32 байта — сохранять секрет нельзя; без владельца — тоже", () => {
    expect(() => seal("s", "p-a", {})).toThrow("no_server_key");
    expect(() => seal("s", "p-a", { PARTNER_SECRET_KEY: Buffer.alloc(16).toString("base64") })).toThrow("no_server_key");
    expect(() => seal("s", "", { PARTNER_SECRET_KEY: K1 })).toThrow("no_owner");
  });
  it("Н1 (приёмка r5): усечённый тег GCM (4, 8, 12, 15 байт) — null; тег только 16 байт", () => {
    const env = { PARTNER_SECRET_KEY: K1 };
    const box = seal("whsec_abc", "p-a", env);
    const p = box.split(".");
    const tag = Buffer.from(p[3]!, "base64url");
    expect(tag.length).toBe(16);
    for (const n of [4, 8, 12, 15]) {
      expect(open([p[0], p[1], p[2], tag.subarray(0, n).toString("base64url"), p[4]].join("."), "p-a", env)).toBeNull();
    }
    expect(open([p[0], p[1], p[2], Buffer.concat([tag, Buffer.from([0])]).toString("base64url"), p[4]].join("."), "p-a", env)).toBeNull();
  });
  it("Н2 (приёмка r5): шифр привязан к партнёру — в карточке другого не открывается; запись v1 без привязки не читается; без владельца — null", () => {
    const env = { PARTNER_SECRET_KEY: K1 };
    const a = seal("whsec_A", "p-a", env);
    expect(open(a, "p-b", env)).toBeNull();
    expect(open(a, "p-a ", env)).toBeNull();
    expect(open(a, "", env)).toBeNull();
    expect(open(a.replace(/^v2\./, "v1."), "p-a", env)).toBeNull();
  });
});

describe("Z130: приёмник внутри сети стенда — PARTNER_WEBHOOK_INTERNAL_ALLOW", () => {
  const ON = { PARTNER_WEBHOOK_INTERNAL_ALLOW: "sink.stend:8443" };
  const fake = (list: { address: string; family: number }[]) =>
    ((_h: string, _o: unknown, cb: (e: null, a: { address: string; family: number }[]) => void) => cb(null, list)) as never;
  it("не задано, пусто или мусор (так на проде) — внутренние адреса закрыты как раньше", () => {
    for (const env of [{}, { PARTNER_WEBHOOK_INTERNAL_ALLOW: "" }, { PARTNER_WEBHOOK_INTERNAL_ALLOW: "10.0.0.5:443,*:443,sink.stend,sink.stend:0,sink.stend:70000,:443" }]) {
      expect(internalAllowList(env).size).toBe(0);
      expect(urlAllowed("https://sink.stend:8443/h", env)).toBe(true);   // имя с точкой и так наружное (проверку по DNS делает сохранение)
      expect(urlAllowed("https://sink:8443/h", env)).toBe(false);
      expect(urlAllowed("https://10.0.0.5/h", env)).toBe(false);
    }
  });
  it("только точная пара имя:порт и только https без логина; прочее внутреннее закрыто", () => {
    const env = { PARTNER_WEBHOOK_INTERNAL_ALLOW: " Webhook-Sink:9443 , sink.stend:8443 " };
    expect([...internalAllowList(env)].sort()).toEqual(["sink.stend:8443", "webhook-sink:9443"]);
    expect(urlAllowed("https://webhook-sink:9443/hook", env)).toBe(true);
    expect(urlAllowed("https://WEBHOOK-SINK.:9443/hook", env)).toBe(true);
    for (const u of ["https://webhook-sink:9444/hook", "https://webhook-sink/hook", "https://webhook-sink:443/hook", "https://other:9443/hook",
      "http://webhook-sink:9443/hook", "https://user:pw@webhook-sink:9443/hook", "https://10.0.0.5:9443/h", "https://localhost:9443/h", "https://db.internal:9443/h"]) {
      expect(urlAllowed(u, env), u).toBe(false);
      expect(internalAllowed(u, env), u).toBe(false);
    }
    expect(internalAllowed("https://webhook-sink:9443/hook", env)).toBe(true);
    expect(internalAllowed("https://webhook-sink:9443/hook", {})).toBe(false);
    expect(internalAllowed("https://webhook-sink.other:9443/h", env)).toBe(false);                          // чужое имя в список не входит (наружным именем оно годно и без списка)
  });
  it("DNS: имя приёмника из списка может вести на внутренний адрес; другие имена и адреса — по-прежнему отказ", async () => {
    const inner = [{ address: "172.20.0.9", family: 4 }];
    const ask = (host: string, env: Record<string, string | undefined>) => new Promise<{ err: string | null; addr: unknown }>((res) =>
      guardedLookup(fake(inner), env)(host, { all: false }, (err, addr) => res({ err: err?.message ?? null, addr })));
    expect(await ask("sink.stend", ON)).toEqual({ err: null, addr: "172.20.0.9" });
    expect(await ask("sink.stend", {})).toEqual({ err: "blocked_address", addr: "" });
    expect(await ask("evil.example", ON)).toEqual({ err: "blocked_address", addr: "" });
    expect(await ask("sink.stend.evil", ON)).toEqual({ err: "blocked_address", addr: "" });
  });
});
