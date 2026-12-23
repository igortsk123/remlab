// T-20261223-taucloud: адрес человека за узлом Taucloud. Выключатель TAUCLOUD_REAL_IP=1 (по умолчанию выкл.): без него — «как было».
import { describe, expect, it } from "vitest";
import { checkLimits, PRESETS } from "@/lib/ratelimit";
import { MemoryCounterStore } from "@/lib/ratelimit/store";
import { clientIp, limitSubject, rulesFor } from "@/lib/ratelimit/http";
import { isNodeIp, ipv4ToInt, nodeFactor, parseNodes, taucloudClient } from "@/lib/ratelimit/taucloud";

const NODE = "5.180.47.168";
const NODE2 = "87.228.32.93";
const ON = { TAUCLOUD_REAL_IP: "1", TAUCLOUD_NODES: `${NODE} ${NODE2}` } as unknown as NodeJS.ProcessEnv;
const H = (xff?: string, extra: Record<string, string> = {}) => new Headers({ host: "remont-lab.online", ...(xff === undefined ? {} : { "x-forwarded-for": xff }), ...extra });

describe("без выключателя — как было", () => {
  const OFF: NodeJS.ProcessEnv[] = [{} as NodeJS.ProcessEnv, { TAUCLOUD_NODES: NODE } as unknown as NodeJS.ProcessEnv, { TAUCLOUD_REAL_IP: "0", TAUCLOUD_NODES: NODE } as unknown as NodeJS.ProcessEnv, { TAUCLOUD_REAL_IP: "true", TAUCLOUD_NODES: NODE } as unknown as NodeJS.ProcessEnv];
  it("clientIp — первое значение цепочки, узлы не пропускаются", () => {
    for (const env of OFF) {
      expect(clientIp(H(`7.7.7.7, ${NODE}`), env)).toBe("7.7.7.7");
      expect(clientIp(H(NODE), env)).toBe(NODE);
      expect(clientIp(H("1.1.1.1, 2.2.2.2"), env)).toBe("1.1.1.1");
      expect(clientIp(H(undefined, { "x-real-ip": "3.3.3.3" }), env)).toBe("3.3.3.3");
      expect(clientIp(H(), env)).toBe("local");
      expect(taucloudClient(H(NODE), env)).toBeNull();
    }
  });
  it("правила лимита — те же объекты, что давал PRESETS: коэффициента узла нет", () => {
    for (const env of OFF) {
      for (const p of ["trialRead", "trialUpload", "parseLink", "sendRead"] as const) {
        expect(rulesFor(H(NODE), p, env)).toEqual(PRESETS[p](NODE));
      }
    }
  });
  it("выключатель включён, но узлов нет — тоже как было", () => {
    const env = { TAUCLOUD_REAL_IP: "1" } as unknown as NodeJS.ProcessEnv;
    expect(clientIp(H(`7.7.7.7, ${NODE}`), env)).toBe("7.7.7.7");
    expect(clientIp(H(NODE), env)).toBe(NODE);
    expect(rulesFor(H(NODE), "trialRead", env)).toEqual(PRESETS.trialRead(NODE));
  });
});

describe("включено: адрес человека за узлом", () => {
  it("человек, узел — берётся человек", () => {
    expect(clientIp(H(`9.9.9.9, ${NODE}`), ON)).toBe("9.9.9.9");
    expect(clientIp(H(`9.9.9.9, ${NODE}, ${NODE2}`), ON)).toBe("9.9.9.9"); // два узла подряд
    expect(taucloudClient(H(`9.9.9.9, ${NODE}`), ON)).toEqual({ ip: "9.9.9.9", viaNode: false });
  });
  it("клиент дописал в начало чужой адрес — берётся тот, кого видел узел (справа), а не выдуманный", () => {
    expect(clientIp(H(`6.6.6.6, 9.9.9.9, ${NODE}`), ON)).toBe("9.9.9.9");
    expect(clientIp(H(`${NODE}, 9.9.9.9, ${NODE2}`), ON)).toBe("9.9.9.9"); // клиент выдал себя за узел в начале — не помогает
  });
  it("прямой запрос (Caddy заменил заголовок адресом соединения): тот же адрес, что без выключателя", () => {
    expect(clientIp(H("8.8.4.4"), ON)).toBe("8.8.4.4");
    expect(clientIp(H("8.8.4.4"), {} as NodeJS.ProcessEnv)).toBe("8.8.4.4");
  });
  it("вся цепочка из узлов: человека определить нельзя — остаётся адрес узла и viaNode", () => {
    expect(clientIp(H(NODE), ON)).toBe(NODE);
    expect(taucloudClient(H(`${NODE}, ${NODE2}`), ON)).toEqual({ ip: NODE, viaNode: true });
  });
  it("заголовка нет — прежний путь (x-real-ip / local)", () => {
    expect(clientIp(H(), ON)).toBe("local");
    expect(clientIp(H(undefined, { "x-real-ip": "3.3.3.3" }), ON)).toBe("3.3.3.3");
  });
  it("сеть узлов с маской; IPv4 в виде ::ffff:a.b.c.d; негодное в списке пропускается", () => {
    const env = { TAUCLOUD_REAL_IP: "1", TAUCLOUD_NODES: "10.0.0.0/8, abc 300.1.1.1 1.2.3.4/40 ::1 5.5.5.5/32" } as unknown as NodeJS.ProcessEnv;
    expect(parseNodes(env.TAUCLOUD_NODES)).toHaveLength(2);
    expect(clientIp(H("9.9.9.9, 10.20.30.40"), env)).toBe("9.9.9.9");
    expect(clientIp(H("9.9.9.9, ::ffff:5.5.5.5"), env)).toBe("9.9.9.9");
    expect(isNodeIp("11.0.0.1", parseNodes(env.TAUCLOUD_NODES))).toBe(false);
    expect(ipv4ToInt("1.2.3")).toBeNull();
    expect(ipv4ToInt("256.0.0.1")).toBeNull();
  });
  it("адрес человека — ключ лимита: два человека за одним узлом считаются отдельно", () => {
    expect(limitSubject(H(`9.9.9.1, ${NODE}`), ON).key).toBe("9.9.9.1");
    expect(limitSubject(H(`9.9.9.2, ${NODE}`), ON).key).toBe("9.9.9.2");
  });
});

describe("своё имя заголовка (TAUCLOUD_IP_HEADER — «уточнить» у Taucloud)", () => {
  const env = { ...ON, TAUCLOUD_IP_HEADER: "X-Client-Ip" } as unknown as NodeJS.ProcessEnv;
  it("через узел — берётся из своего заголовка", () => {
    expect(clientIp(H(NODE, { "x-client-ip": "9.9.9.9" }), env)).toBe("9.9.9.9");
  });
  it("не через узел — заголовок выдуман клиентом, не принимается", () => {
    expect(clientIp(H("8.8.4.4", { "x-client-ip": "9.9.9.9" }), env)).toBe("8.8.4.4");
  });
  it("нет своего заголовка — читается цепочка X-Forwarded-For", () => {
    expect(clientIp(H(`9.9.9.9, ${NODE}`), env)).toBe("9.9.9.9");
  });
});

describe("лимит с адреса узла — шире (как у SecRep 80 → 4000)", () => {
  it("коэффициент по умолчанию 50; своё число; негодное — 50", () => {
    expect(nodeFactor({} as NodeJS.ProcessEnv)).toBe(50);
    expect(nodeFactor({ TAUCLOUD_NODE_FACTOR: "10" } as unknown as NodeJS.ProcessEnv)).toBe(10);
    for (const bad of ["0", "-3", "x", ""]) expect(nodeFactor({ TAUCLOUD_NODE_FACTOR: bad } as unknown as NodeJS.ProcessEnv)).toBe(50);
  });
  it("адрес остался адресом узла — лимит ×50, платные потолки не растут", () => {
    const base = PRESETS.trialRead(NODE);
    const wide = rulesFor(H(NODE), "trialRead", ON);
    expect(wide.rules).toHaveLength(base.rules.length);
    base.rules.forEach((r, i) => {
      const w = wide.rules[i]!;
      expect(w.key).toBe(r.key);
      expect(w.limit).toBe(r.key.startsWith("paid:") ? r.limit : r.limit * 50);
    });
    expect(wide.paid).toBe(base.paid);
  });
  it("человек найден — лимит обычный, по его адресу", () => {
    expect(rulesFor(H(`9.9.9.9, ${NODE}`), "trialRead", ON)).toEqual(PRESETS.trialRead("9.9.9.9"));
  });
  it("в деле: один узел, много людей — каждый в своей корзине, никто не упирается в чужую", async () => {
    const store = new MemoryCounterStore();
    const T0 = Date.UTC(2026, 11, 23, 12, 0, 0);
    const lim = PRESETS.trialRead("x").rules[0]!.limit;
    for (let person = 1; person <= 5; person++) {
      for (let i = 0; i < lim; i++) {
        const r = await checkLimits(rulesFor(H(`9.9.9.${person}, ${NODE}`), "trialRead", ON), T0, store);
        expect(r.ok).toBe(true);
      }
    }
  });
  it("в деле: заголовок потерялся — все с адреса узла, лимит ×50 держит поток, но не бесконечный", async () => {
    const store = new MemoryCounterStore();
    const T0 = Date.UTC(2026, 11, 23, 12, 0, 0);
    const lim = PRESETS.trialRead("x").rules[0]!.limit;
    for (let i = 0; i < lim * 50; i++) expect((await checkLimits(rulesFor(H(NODE), "trialRead", ON), T0, store)).ok).toBe(true);
    expect((await checkLimits(rulesFor(H(NODE), "trialRead", ON), T0, store)).ok).toBe(false);
  });
});
