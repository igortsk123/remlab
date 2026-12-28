import { readdirSync, readFileSync } from "node:fs";
import type { AddressInfo } from "node:net";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { describe, expect, it } from "vitest";
import { PARTNER_API_ERRORS, partnerPlanError, partnerPlanStatus, partnerVector, partnerVectorOpening, partnerVectorRoom, partnerVectorWall } from "@/contracts/partner-api";
import { trialErrorCode } from "@/contracts/trial";
import { partnerError } from "@/contracts/partner-api";
import { BACKOFF_MIN, newWebhookSecret, signatureHeader } from "@/lib/partner-api/webhook";
import { SLED } from "./_partner-vector-fixture";

// Инструкция партнёру и пример программы (план partner-api-01 П4) сходятся с кодом: каждая ручка, ошибка, статус, тип сообщения, поле чертежа
// и график повторов — в инструкции; пример проверяет подпись так же, как мы подписываем (эталон Standard Webhooks и наш signatureHeader).

const DIR = path.join(process.cwd(), "docs/partner-api-v1");
const DOC = readFileSync(path.join(DIR, "README.md"), "utf8");
const PRIMER_SRC = readFileSync(path.join(DIR, "primer.mjs"), "utf8");

type Headers = Record<string, string>;
type Primer = {
  verifyWebhook: (a: { secret: string | string[]; headers: Headers; body: string; toleranceSec?: number; now?: number }) => { id: string; type: string; data: unknown };
  webhookServer: (a: { secret: string; onEvent: (ev: { id: string; type: string }) => void }) => import("node:http").Server;
};
const primer = async (): Promise<Primer> => (await import(pathToFileURL(path.join(DIR, "primer.mjs")).href)) as Primer;

function routes(dir: string, base = ""): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    if (e.isDirectory()) return routes(path.join(dir, e.name), `${base}/${e.name.replace(/^\[(\w+)\]$/, "{$1}")}`);
    if (e.name !== "route.ts") return [];
    const methods = [...readFileSync(path.join(dir, e.name), "utf8").matchAll(/export async function (GET|POST|PUT|PATCH|DELETE)\b/g)].map((m) => m[1]!);
    return methods.map((m) => `${m} ${base}`);
  });
}

describe("инструкция партнёру ↔ код", () => {
  it("каждая ручка app/api/partner/v1 — в инструкции «МЕТОД /путь»", () => {
    const all = routes(path.join(process.cwd(), "app/api/partner/v1"));
    expect(all.length).toBeGreaterThanOrEqual(4);
    for (const r of all) expect(DOC, r).toContain(r);
  });
  it("каждая ошибка ручек, код отказа задания и статус — в инструкции", () => {
    for (const k of [...Object.keys(PARTNER_API_ERRORS), ...partnerPlanError.options, ...partnerPlanStatus.options, "rate_limited"]) expect(DOC, k).toContain(`\`${k}\``);
    for (const k of trialErrorCode.options.filter((c) => !partnerPlanError.options.includes(c as never))) expect(DOC, k).not.toContain(k);   // внутренние — не в инструкции
  });
  it("каждое поле чертежа и каждый тип комнаты и проёма — в инструкции", () => {
    const fields = [partnerVector, partnerVectorWall, partnerVectorOpening, partnerVectorRoom].flatMap((s) => Object.keys(s.shape));
    for (const f of [...fields, "floors", "toward", "hinge"]) expect(DOC, f).toContain(`"${f}"`);
    for (const t of [...partnerVectorRoom.shape.type.options, ...partnerVectorOpening.shape.type.options]) expect(DOC, t).toContain(`\`${t}\``);
  });
  it("типы сообщений — те, что разрешает база (последняя проверка: 068, 069 + ping), и график повторов — как у отправки", () => {
    const initDir = path.join(process.cwd(), "db/init");
    const lists = readdirSync(initDir).filter((n) => /^\d{3}-partner-.*\.sql$/.test(n)).sort()
      .flatMap((n) => [...readFileSync(path.join(initDir, n), "utf8").replace(/^--.*$/gm, "").matchAll(/check \(type in \(([^)]+)\)\)/g)].map((m) => m[1]!));
    const sqlTypes = lists.at(-1)!.match(/'([a-z.]+)'/g)!.map((s) => s.slice(1, -1));
    expect(sqlTypes).toEqual(["plan.ready", "plan.failed", "limit.low", "limit.exhausted", "limit.unusual", "ping"]);
    for (const t of sqlTypes.filter((x) => x !== "limit.unusual")) expect(DOC, t).toContain(`\`${t}\``);   // limit.unusual снят (Z152-n2, потолка нет): база его ещё разрешает (миграции нет), партнёру о нём не пишем
    expect(DOC).not.toContain("limit.unusual");
    expect(DOC).not.toContain("daily_cap");
    const words = BACKOFF_MIN.map((m) => (m < 60 ? `${m}` : `${m / 60}`));
    expect(DOC).toContain(`повторяем через ${words.slice(0, 3).join(", ")} минут, ${words.slice(3).join(", ")} часа`);
    expect(DOC).toContain(`всего ${BACKOFF_MIN.length + 1} попыток`);
  });
  it("в инструкции и примере нет служебных слов и следов способа", () => {
    const out = DOC + PRIMER_SRC;                                                     // целым словом: timingSafeEqual — не timings
    const word = (w: string) => new RegExp(`(?<![\\p{L}\\p{N}_])${w.replace(/[/.]/g, (c) => "\\" + c)}(?![\\p{L}\\p{N}_])`, "iu");
    // `furniture` — теперь публичное поле ответа и сообщения `plan.ready` (Z152-n2, директор 28.12 ❓39): в документации оно есть; в чертёж (`vector`) оно по-прежнему не попадает (там SLED проверяет сама фикстура)
    for (const w of [...SLED.filter((s) => s !== "furniture"), "openai", "anthropic", "vercel", "salad", "/try"]) expect(out, w).not.toMatch(word(w));
    expect("timingSafeEqual").not.toMatch(word("timings"));
    expect("есть Диван тут").toMatch(word("диван"));
  });
  it("текст написан по-человечески: длинных тире почти нет, жаргона и номеров разделов нет (Z145, владелец TG 5762)", () => {
    expect(DOC.split("—").length - 1, "длинных тире в инструкции").toBeLessThanOrEqual(8);
    expect(PRIMER_SRC.split("—").length - 1, "длинных тире в примере").toBeLessThanOrEqual(2);
    for (const w of ["ручка", "ручки", "ручек", "непрозрачн", "тонкое сообщение", "боевой", "боевую", "генераци"]) expect(DOC.toLowerCase(), w).not.toContain(w);
    expect(DOC).not.toMatch(/^##+ \d+\./m);            // номера из заголовков убраны: разделы называются словами
    expect(DOC).not.toMatch(/раздел \d/i);
  });
  it("«Быстрый старт», «Версии» и «Частые вопросы» на месте; вопросов ровно 5", () => {
    for (const h of ["Быстрый старт", "Версии", "Частые вопросы"]) expect(DOC).toMatch(new RegExp(`^## ${h}$`, "m"));
    const faq = DOC.slice(DOC.indexOf("## Частые вопросы"));
    expect([...faq.matchAll(/^\*\*[^*\n]+\?\*\*$/gm)]).toHaveLength(5);
  });
  it("про ключ — как по коду: режим у партнёра, префикс только метка; тестовый ключ продолжает работать ", () => {
    expect(DOC).toContain("Тестовый ключ продолжит работать и в рабочем режиме");
    expect(DOC).not.toContain("ключ не меняется");
    expect(readFileSync(path.join(process.cwd(), "lib/lk/keys.ts"), "utf8")).toContain('newApiKey(p.mode === "live" ? "live" : "test")');
  });
});

describe("код отказа партнёру", () => {
  it("внутренние сбои /try — один internal; что не так с файлом и «не успели» (и stale) — timeout или как есть; не упавшему — null", () => {
    const internal = ["budget", "vlm_error", "pipeline_error", "lease_lost", "internal", "что-то новое", null];
    for (const c of internal) expect(partnerError("failed", c), String(c)).toBe("internal");
    for (const c of partnerPlanError.options) expect(partnerError("failed", c)).toBe(c);
    expect(partnerError("failed", "stale")).toBe("timeout");   // долго ждало мощности или сутки не взято — «не успели», не «наш сбой» (Z120 ❓1)
    expect(partnerError("ready", "vlm_error")).toBeNull();
    expect(partnerPlanError.options.every((c) => trialErrorCode.options.includes(c as never))).toBe(true);   // подмножество /try: новых слов не придумали
  });
});

describe("пример: проверка подписи (Standard Webhooks)", () => {
  it("эталон стандарта", async () => {
    const { verifyWebhook } = await primer();
    const headers = { "webhook-id": "msg_p5jXN8AQM9LWM0D4loKWxJek", "webhook-timestamp": "1614265330",
      "webhook-signature": "v1,g0hM9SsE+OTPJTGt/tmIKtSyZlE3uFJELVlNIOLJ1OE=" };
    const ev = verifyWebhook({ secret: "whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw", headers, body: '{"test": 2432232314}', now: 1614265330_000 });
    expect(ev).toMatchObject({ id: "msg_p5jXN8AQM9LWM0D4loKWxJek", test: 2432232314 });
  });
  it("наша подпись проходит; при смене секрета — и старым, и новым; чужой секрет, правка тела, старое время, нет заголовков — отказ", async () => {
    const { verifyWebhook } = await primer();
    const [oldS, newS, other] = [newWebhookSecret(), newWebhookSecret(), newWebhookSecret()];
    const body = JSON.stringify({ type: "plan.ready", timestamp: "2026-12-24T09:41:12.000Z", data: { planId: "x", externalRef: "r", status: "ready" } });
    const ts = 1_800_000_000;
    const headers = { "webhook-id": "msg_1", "webhook-timestamp": String(ts), "webhook-signature": signatureHeader([newS, oldS], "msg_1", ts, body) };
    const now = ts * 1000 + 60_000;
    expect(verifyWebhook({ secret: oldS, headers, body, now })).toMatchObject({ id: "msg_1", type: "plan.ready" });
    expect(verifyWebhook({ secret: newS, headers, body, now }).type).toBe("plan.ready");
    expect(verifyWebhook({ secret: [other, oldS], headers, body, now }).type).toBe("plan.ready");
    expect(() => verifyWebhook({ secret: other, headers, body, now })).toThrow("подпись");
    expect(() => verifyWebhook({ secret: oldS, headers, body: body.replace("ready", "failed"), now })).toThrow("подпись");
    expect(() => verifyWebhook({ secret: oldS, headers, body, now: ts * 1000 + 301_000 })).toThrow("время");
    expect(() => verifyWebhook({ secret: oldS, headers: { ...headers, "webhook-id": "msg_2" }, body, now })).toThrow("подпись");
    expect(() => verifyWebhook({ secret: oldS, headers: { "webhook-id": "msg_1" }, body, now })).toThrow("заголовков");
  });
  it("приём: верное — 204 и один вызов на номер (повтор отброшен); неверная подпись — 401", async () => {
    const { webhookServer } = await primer();
    const secret = newWebhookSecret();
    const got: string[] = [];
    const srv = webhookServer({ secret, onEvent: (ev) => void got.push(`${ev.id} ${ev.type}`) });
    await new Promise<void>((ok) => srv.listen(0, "127.0.0.1", ok));
    try {
      const url = `http://127.0.0.1:${(srv.address() as AddressInfo).port}/`;
      const body = JSON.stringify({ type: "limit.low", timestamp: new Date().toISOString(), data: { remaining: 3, lastTopup: 20 } });
      const ts = Math.floor(Date.now() / 1000);
      const h = { "content-type": "application/json", "webhook-id": "msg_a", "webhook-timestamp": String(ts), "webhook-signature": signatureHeader([secret], "msg_a", ts, body) };
      expect((await fetch(url, { method: "POST", headers: h, body })).status).toBe(204);
      expect((await fetch(url, { method: "POST", headers: h, body })).status).toBe(204);
      expect((await fetch(url, { method: "POST", headers: { ...h, "webhook-signature": signatureHeader([newWebhookSecret()], "msg_a", ts, body) }, body })).status).toBe(401);
      await new Promise((ok) => setTimeout(ok, 20));
      expect(got).toEqual(["msg_a limit.low"]);
    } finally {
      await new Promise((ok) => srv.close(ok));
    }
  });
});
