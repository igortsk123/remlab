// T-20261223-taucloud: адрес человека за узлом Taucloud. Выключатель TAUCLOUD_REAL_IP=1 (по умолчанию выкл.): без него — «как было».
// Не зависим от имени заголовка: читаем X-Forwarded-For (справа, мимо сетей Taucloud) и X-Real-IP — но ТОЛЬКО если соединение пришло из сети Taucloud.
// «Соединение» = последний адрес в X-Forwarded-For: Caddy кладёт туда адрес, с которого пришли (чужой заголовок заменяет, от доверенных узлов дописывает в конец).
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { checkLimits, PRESETS } from "@/lib/ratelimit";
import { MemoryCounterStore } from "@/lib/ratelimit/store";
import { clientIp, limitSubject, rulesFor } from "@/lib/ratelimit/http";
import { ipMode, isIpv6, isNodeIp, ipv4ToInt, nodeFactor, parseNodes, taucloudClient } from "@/lib/ratelimit/taucloud";

const NODE = "5.180.47.168";
const NODE2 = "87.228.32.93";
const env = (o: Record<string, string>) => o as unknown as NodeJS.ProcessEnv;
const ON = env({ TAUCLOUD_REAL_IP: "1", TAUCLOUD_NODES: `${NODE} ${NODE2}` });
const H = (xff?: string, extra: Record<string, string> = {}) => new Headers({ host: "remont-lab.online", ...(xff === undefined ? {} : { "x-forwarded-for": xff }), ...extra });

describe("без выключателя — как было", () => {
  const OFF = [env({}), env({ TAUCLOUD_NODES: NODE }), env({ TAUCLOUD_REAL_IP: "0", TAUCLOUD_NODES: NODE }), env({ TAUCLOUD_REAL_IP: "true", TAUCLOUD_NODES: NODE })];
  it("clientIp — первое значение цепочки, узлы не пропускаются, X-Real-IP при цепочке не читается", () => {
    for (const e of OFF) {
      expect(clientIp(H(`7.7.7.7, ${NODE}`), e)).toBe("7.7.7.7");
      expect(clientIp(H(NODE, { "x-real-ip": "6.6.6.6" }), e)).toBe(NODE);
      expect(clientIp(H("1.1.1.1, 2.2.2.2"), e)).toBe("1.1.1.1");
      expect(clientIp(H(undefined, { "x-real-ip": "3.3.3.3" }), e)).toBe("3.3.3.3");
      expect(clientIp(H(), e)).toBe("local");
      expect(taucloudClient(H(NODE), e)).toBeNull();
    }
  });
  it("правила лимита — те же, что давал PRESETS: коэффициента узла нет", () => {
    for (const e of OFF) {
      for (const p of ["trialRead", "trialUpload", "parseLink", "sendRead"] as const) expect(rulesFor(H(NODE), p, e)).toEqual(PRESETS[p](NODE));
    }
  });
  it("выключатель включён, но узлов нет — адрес соединения (последний в цепочке), НЕ первое значение (В3)", () => {
    const e = env({ TAUCLOUD_REAL_IP: "1" });
    expect(clientIp(H(`7.7.7.7, ${NODE}`), e)).toBe(NODE);
    expect(clientIp(H(NODE, { "x-real-ip": "6.6.6.6" }), e)).toBe(NODE);
    expect(rulesFor(H(NODE), "trialRead", e)).toEqual(PRESETS.trialRead(NODE));
  });
});

describe("включено: соединение из сети Taucloud — адрес человека из X-Forwarded-For", () => {
  it("человек, узел — берётся человек; два узла подряд тоже", () => {
    expect(clientIp(H(`9.9.9.9, ${NODE}`), ON)).toBe("9.9.9.9");
    expect(clientIp(H(`9.9.9.9, ${NODE}, ${NODE2}`), ON)).toBe("9.9.9.9");
    expect(taucloudClient(H(`9.9.9.9, ${NODE}`), ON)).toEqual({ ip: "9.9.9.9", viaNode: false });
  });
  it("клиент дописал в начало чужой адрес или адрес «узла» — берётся тот, кого видел узел (справа)", () => {
    expect(clientIp(H(`6.6.6.6, 9.9.9.9, ${NODE}`), ON)).toBe("9.9.9.9");
    expect(clientIp(H(`${NODE}, 9.9.9.9, ${NODE2}`), ON)).toBe("9.9.9.9");
  });
  it("X-Forwarded-For выигрывает у X-Real-IP", () => {
    expect(clientIp(H(`9.9.9.9, ${NODE}`, { "x-real-ip": "6.6.6.6" }), ON)).toBe("9.9.9.9");
  });
});

describe("включено: узел прислал только X-Real-IP (имя заголовка Taucloud — не уточнено)", () => {
  it("в цепочке один узел (Caddy его дописал сам), человек — в X-Real-IP", () => {
    expect(clientIp(H(NODE, { "x-real-ip": "9.9.9.9" }), ON)).toBe("9.9.9.9");
    expect(taucloudClient(H(NODE, { "x-real-ip": "9.9.9.9" }), ON)).toEqual({ ip: "9.9.9.9", viaNode: false });
  });
  it("X-Real-IP мусор, пустой или сам узел — не берётся: остаётся адрес узла", () => {
    for (const bad of ["", "   ", "not-an-ip", "9.9.9.9, 8.8.8.8x", "<script>", NODE2, "999.1.1.1"]) {
      expect(taucloudClient(H(NODE, { "x-real-ip": bad }), ON)).toEqual({ ip: NODE, viaNode: true });
    }
  });
  it("IPv6-адрес человека в X-Real-IP принимается", () => {
    expect(clientIp(H(NODE, { "x-real-ip": "2a02:6b8::1" }), ON)).toBe("2a02:6b8::1");
  });
});

describe("включено: подделка снаружи (соединение НЕ из сети Taucloud)", () => {
  it("прямой запрос: Caddy заменил заголовок адресом соединения; чужой X-Real-IP не читается", () => {
    expect(clientIp(H("8.8.4.4", { "x-real-ip": "6.6.6.6" }), ON)).toBe("8.8.4.4");
    expect(clientIp(H("8.8.4.4"), ON)).toBe("8.8.4.4");
  });
  it("клиент подделал X-Forwarded-For (Caddy не заменил — цепочка от нас же): решает последний адрес — соединение", () => {
    expect(clientIp(H(`${NODE}, 8.8.4.4`), ON)).toBe("8.8.4.4"); // выдал себя за узел слева
    expect(clientIp(H(`9.9.9.9, ${NODE}, 8.8.4.4`, { "x-real-ip": NODE2 }), ON)).toBe("8.8.4.4");
  });
  it("ключ лимита от подделки не зависит: подделавший считается под своим адресом", () => {
    expect(limitSubject(H("8.8.4.4", { "x-real-ip": "9.9.9.1" }), ON).key).toBe("8.8.4.4");
    expect(limitSubject(H(`9.9.9.1, ${NODE}, 8.8.4.4`), ON).key).toBe("8.8.4.4");
  });
  it("вся цепочка из узлов и X-Real-IP нет: остаётся адрес узла и viaNode", () => {
    expect(taucloudClient(H(`${NODE}, ${NODE2}`), ON)).toEqual({ ip: NODE2, viaNode: true });
  });
  it("заголовка X-Forwarded-For нет вовсе — прежний путь (x-real-ip / local)", () => {
    expect(clientIp(H(), ON)).toBe("local");
    expect(clientIp(H(undefined, { "x-real-ip": "3.3.3.3" }), ON)).toBe("3.3.3.3");
  });
});

describe("список узлов", () => {
  it("сеть с маской; IPv4 в виде ::ffff:a.b.c.d; негодное пропускается", () => {
    const e = env({ TAUCLOUD_REAL_IP: "1", TAUCLOUD_NODES: "10.0.0.0/8, abc 300.1.1.1 1.2.3.4/40 ::1 5.5.5.5/32" });
    expect(parseNodes(e.TAUCLOUD_NODES)).toHaveLength(2);
    expect(clientIp(H("9.9.9.9, 10.20.30.40"), e)).toBe("9.9.9.9");
    expect(clientIp(H("9.9.9.9, ::ffff:5.5.5.5"), e)).toBe("9.9.9.9");
    expect(isNodeIp("11.0.0.1", parseNodes(e.TAUCLOUD_NODES))).toBe(false);
    expect(ipv4ToInt("1.2.3")).toBeNull();
    expect(ipv4ToInt("256.0.0.1")).toBeNull();
  });
  it("файл узлов в репо: с датой снятия и чистым списком IPv4", () => {
    const t = readFileSync("caddy/taucloud-nodes.txt", "utf8");
    expect(t).toMatch(/снято \d{2}\.\d{2}\.\d{4}/);
    const ips = t.split("\n").map((x) => x.trim()).filter((x) => x && !x.startsWith("#"));
    expect(ips.length).toBeGreaterThanOrEqual(10);
    expect(parseNodes(ips.join(" "))).toHaveLength(ips.length);
  });
});

describe("лимит с адреса узла — шире (как у SecRep 80 → 4000)", () => {
  it("коэффициент по умолчанию 50; своё число; негодное — 50", () => {
    expect(nodeFactor(env({}))).toBe(50);
    expect(nodeFactor(env({ TAUCLOUD_NODE_FACTOR: "10" }))).toBe(10);
    for (const bad of ["0", "-3", "x", ""]) expect(nodeFactor(env({ TAUCLOUD_NODE_FACTOR: bad }))).toBe(50);
  });
  it("адрес остался адресом узла — лимит ×50, платные потолки не растут", () => {
    const base = PRESETS.trialRead(NODE);
    const wide = rulesFor(H(NODE), "trialRead", ON);
    expect(wide.rules).toHaveLength(base.rules.length);
    base.rules.forEach((r, i) => {
      expect(wide.rules[i]!.key).toBe(r.key);
      expect(wide.rules[i]!.limit).toBe(r.key.startsWith("paid:") ? r.limit : r.limit * 50);
    });
    expect(wide.paid).toBe(base.paid);
  });
  it("человек найден — лимит обычный, по его адресу", () => {
    expect(rulesFor(H(`9.9.9.9, ${NODE}`), "trialRead", ON)).toEqual(PRESETS.trialRead("9.9.9.9"));
    expect(rulesFor(H(NODE, { "x-real-ip": "9.9.9.9" }), "trialRead", ON)).toEqual(PRESETS.trialRead("9.9.9.9"));
  });
  it("в деле: один узел, много людей — каждый в своей корзине", async () => {
    const store = new MemoryCounterStore();
    const T0 = Date.UTC(2026, 11, 23, 12, 0, 0);
    const lim = PRESETS.trialRead("x").rules[0]!.limit;
    for (let person = 1; person <= 5; person++) {
      for (let i = 0; i < lim; i++) expect((await checkLimits(rulesFor(H(`9.9.9.${person}, ${NODE}`), "trialRead", ON), T0, store)).ok).toBe(true);
    }
  });
  it("в деле: адреса человека нет — все с адреса узла, лимит ×50 держит поток, но не бесконечный", async () => {
    const store = new MemoryCounterStore();
    const T0 = Date.UTC(2026, 11, 23, 12, 0, 0);
    const lim = PRESETS.trialRead("x").rules[0]!.limit;
    for (let i = 0; i < lim * 50; i++) expect((await checkLimits(rulesFor(H(NODE), "trialRead", ON), T0, store)).ok).toBe(true);
    expect((await checkLimits(rulesFor(H(NODE), "trialRead", ON), T0, store)).ok).toBe(false);
  });
});

// ── приёмка r5 (23.12): В1 — режим источника адреса, В2 — мусор в цепочке, Ж1 — широкие сети ─────────────────────────────────────────────────
const MODE = (m: string) => env({ TAUCLOUD_REAL_IP: "1", TAUCLOUD_NODES: `${NODE} ${NODE2}`, TAUCLOUD_IP_HEADER: m });

describe("В1: узел не дописывает адрес в цепочку — режим выбирается живой пробой", () => {
  it("auto (по умолчанию и пусто) — как раньше: цепочка справа, потом X-Real-IP", () => {
    expect(ipMode(env({}))).toBe("auto");
    expect(ipMode(env({ TAUCLOUD_IP_HEADER: "AUTO" }))).toBe("auto");
    expect(clientIp(H(`9.9.9.9, ${NODE}`), MODE("auto"))).toBe("9.9.9.9");
    expect(clientIp(H(NODE, { "x-real-ip": "9.9.9.9" }), MODE(""))).toBe("9.9.9.9");
  });
  it("real-ip: узел пишет свой X-Real-IP, а клиентскую цепочку не трогает — цепочка левее узла НЕ читается, подделка слева не проходит", () => {
    for (const m of ["real-ip", "x-real-ip", "REAL-IP"]) {
      expect(clientIp(H(`1.2.3.4, ${NODE}`, { "x-real-ip": "9.9.9.9" }), MODE(m))).toBe("9.9.9.9");
      expect(taucloudClient(H(`1.2.3.4, ${NODE}`), MODE(m))).toEqual({ ip: NODE, viaNode: true }); // X-Real-IP нет — адрес узла, а не подделка 1.2.3.4
    }
  });
  it("real-ip: соединение не от узла — всё равно адрес соединения", () => {
    expect(clientIp(H("8.8.4.4", { "x-real-ip": "6.6.6.6" }), MODE("real-ip"))).toBe("8.8.4.4");
  });
  it("xff: X-Real-IP не читается вовсе, цепочка справа как обычно", () => {
    for (const m of ["xff", "x-forwarded-for"]) {
      expect(clientIp(H(`9.9.9.9, ${NODE}`, { "x-real-ip": "6.6.6.6" }), MODE(m))).toBe("9.9.9.9");
      expect(taucloudClient(H(NODE, { "x-real-ip": "6.6.6.6" }), MODE(m))).toEqual({ ip: NODE, viaNode: true });
    }
  });
  it("незнакомое значение — адрес соединения (узла), а не первое значение цепочки (В3)", () => {
    const e = MODE("gde-ya");
    expect(ipMode(e)).toBeNull();
    expect(taucloudClient(H(`9.9.9.9, ${NODE}`), e)).toEqual({ ip: NODE, viaNode: false });
    expect(clientIp(H(`9.9.9.9, ${NODE}`), e)).toBe(NODE);
  });
});

describe("В2: в цепочке только настоящие адреса", () => {
  it("мусор рядом с узлом не становится ключом лимита", () => {
    for (const junk of ["junk", "abc", "a:", "1:2", "1.2.3", "999.1.1.1", "9.9.9.9x", "<b>", "::g", "1:2:3:4:5:6:7:8:9", "1::2::3", "fe80::1%eth0"]) {
      expect(taucloudClient(H(`${junk}, ${NODE}`), ON)).toEqual({ ip: NODE, viaNode: true });
      expect(limitSubject(H(`${junk}, ${NODE}`), ON).key).toBe(NODE);
    }
  });
  it("мусор между человеком и узлом пропускается, человек находится", () => {
    expect(clientIp(H(`9.9.9.9, junk, ${NODE}`), ON)).toBe("9.9.9.9");
  });
  it("настоящие IPv6 принимаются, обрубки — нет", () => {
    for (const ok of ["2a02:6b8::1", "::1", "::", "2001:db8:0:0:0:0:0:1", "::ffff:1.2.3.4", "fe80::1"]) expect(isIpv6(ok)).toBe(true);
    for (const bad of ["a:", "1:2", ":1", "1::2::3", "12345::1", "1:2:3:4:5:6:7:8:9", "g::1", "::1.2.3", "1.2.3.4", ""]) expect(isIpv6(bad)).toBe(false);
    expect(clientIp(H(`2a02:6b8::1, ${NODE}`), ON)).toBe("2a02:6b8::1");
  });
  it("негодный последний адрес (Caddy так не пишет) — прежний путь", () => {
    expect(taucloudClient(H("9.9.9.9, junk"), ON)).toBeNull(); // адрес соединения негоден = вызов мимо Caddy (внутренний ключ), прежний путь
  });
});

describe("Ж1: слишком широкая сеть в списке узлов отбрасывается", () => {
  it("/0…/7 пропускаются, /8 и уже — берутся", () => {
    expect(parseNodes("0.0.0.0/0 1.0.0.0/4 10.0.0.0/7")).toHaveLength(0);
    expect(parseNodes("10.0.0.0/8 5.180.47.168/32 5.180.47.0/24")).toHaveLength(3);
    expect(clientIp(H(`9.9.9.9, ${NODE}`), env({ TAUCLOUD_REAL_IP: "1", TAUCLOUD_NODES: "0.0.0.0/0" }))).toBe(NODE); // узлов нет — адрес соединения, а не «весь мир узлы»
  });
  it("в файле узлов репо нет сети шире /16", () => {
    const ips = readFileSync("caddy/taucloud-nodes.txt", "utf8").split("\n").map((x) => x.trim()).filter((x) => x && !x.startsWith("#"));
    for (const l of ips) expect(l.includes("/") ? Number(l.split("/")[1]) : 32).toBeGreaterThanOrEqual(16);
  });
});

describe("В3 (приёмка r5, красные пробы): включено, но настроено неверно — адрес соединения, не первое значение цепочки", () => {
  const ON = { TAUCLOUD_REAL_IP: "1", TAUCLOUD_NODES: NODE };
  it("TAUCLOUD_IP_HEADER=опечатка + подмена слева: ключ не равен подделке (проба r5 №1)", () => {
    const ip = clientIp(H(`1.2.3.4, ${NODE}`), env({ ...ON, TAUCLOUD_IP_HEADER: "bogus" }));
    expect(ip).not.toBe("1.2.3.4");
    expect(ip).toBe(NODE);
  });
  it("TAUCLOUD_NODES — мусор при включённом выключателе + подмена слева: не подделка (проба r5 №2)", () => {
    const ip = clientIp(H(`1.2.3.4, ${NODE}`), env({ TAUCLOUD_REAL_IP: "1", TAUCLOUD_NODES: "мусор" }));
    expect(ip).not.toBe("1.2.3.4");
    expect(ip).toBe(NODE);
  });
  it("то же при X-Real-IP подделке и пустых узлах", () => {
    expect(clientIp(H(`1.2.3.4, ${NODE}`, { "x-real-ip": "5.6.7.8" }), env({ TAUCLOUD_REAL_IP: "1" }))).toBe(NODE);
  });
  it("выключено — как было, режим и узлы не важны", () => {
    expect(clientIp(H(`1.2.3.4, ${NODE}`), env({ TAUCLOUD_IP_HEADER: "bogus", TAUCLOUD_NODES: NODE }))).toBe("1.2.3.4");
  });
  it("адрес соединения негоден (вызов мимо Caddy, ключ ru:…) — прежний путь, ключ не теряется", () => {
    expect(clientIp(H("ru:v:abc"), env({ ...ON, TAUCLOUD_IP_HEADER: "bogus" }))).toBe("ru:v:abc");
  });
});
