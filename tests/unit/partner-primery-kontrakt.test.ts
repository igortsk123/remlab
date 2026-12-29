import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { API_BASE } from "@/lib/partner-api/adres";
import { PARTNER_API_ERRORS, partnerPlanStatus, partnerPlanView } from "@/contracts/partner-api";
import { PRIMERY_TEXT } from "@/lib/partner-api/primery-koda-text";
import { LANGS } from "@/lib/partner-api/primery-koda";

// «Пример совпадает с контрактом» (Z177-n55д): тексты cURL/Python/JS/PHP/C# сверяются с настоящими ручками /api/partner/v1/*
// (пути, методы, поля формы, заголовок, статусы, коды ошибок, поля ответа). Расхождение чинить в primery-koda-text.ts вместе с макетом.
const root = process.cwd();
const src = (p: string) => readFileSync(path.join(root, p), "utf8");
const ROUTE_PLANS = src("app/api/partner/v1/plans/route.ts");
const ROUTE_PLAN = src("app/api/partner/v1/plans/[id]/route.ts");
const ROUTE_VECTOR = src("app/api/partner/v1/plans/[id]/vector/route.ts");
const UPLOAD = src("lib/trial/upload.ts");
const KEYS = src("lib/partner-api/keys.ts");
const text = (id: keyof typeof PRIMERY_TEXT) => PRIMERY_TEXT[id].join("\n");
const ids = LANGS.map((l) => l.id);

describe("пример совпадает с контрактом API partner v1", () => {
  it("адрес по умолчанию — /api/partner/v1, и такие ручки есть в коде", () => {
    for (const id of ids) expect(text(id), id).toContain(API_BASE);
    expect(ROUTE_PLANS).toMatch(/export async function POST/);
    expect(ROUTE_PLAN).toMatch(/export async function GET/);
    expect(ROUTE_VECTOR).toMatch(/export async function GET/);
  });

  it("каждый пример ходит ровно в POST /plans, GET /plans/{id}, GET /plans/{id}/vector и больше никуда", () => {
    for (const id of ids) {
      const t = text(id);
      expect(t, id).toMatch(/\/plans["'`]/);                                 // отправка
      expect(t, id).toMatch(/\/plans\/(\$ID|\$\{?id\}?|\{[^}]*id[^}]*\}|"\s*\+|\$\{plan\.id\})/i);
      expect(t, id).toMatch(/\/vector/);
      // чужих ручек (limit, ping, proba, extend) в примерах нет: они в справочнике, не в быстром примере
      expect(t, id).not.toMatch(/\/(limit|ping|proba|extend)\b/);
    }
  });

  it("отправка — multipart с полями file и externalRef; сервер читает именно эти поля", () => {
    for (const id of ids) {
      const t = text(id);
      expect(t, id).toContain("externalRef");
      expect(t, id).toMatch(/\bfile\b/);
    }
    expect(UPLOAD).toContain('name !== "file"');
    expect(UPLOAD).toContain('fields.get("externalRef")');
    expect(UPLOAD).toContain("multipart");
  });

  it("заголовок — Authorization: Bearer <ключ>, как разбирает bearerKey", () => {
    for (const id of ids) expect(text(id), id).toMatch(/Authorization/);
    for (const id of ids) expect(text(id), id).toMatch(/Bearer/);
    expect(KEYS).toContain("^Bearer (\\S+)$");
  });

  it("чертёж картинкой — ?format=svg, ручка принимает json и svg", () => {
    // cURL/JS/PHP/C# — в адресе, Python — через params={"format": "svg"}: запрос тот же
    for (const id of ids) expect(text(id), id).toMatch(/format=svg|"format": "svg"/);
    expect(ROUTE_VECTOR).toContain('format !== "json" && format !== "svg"');
  });

  it("статусы из примеров входят в закрытый список статусов контракта", () => {
    const known = new Set<string>(partnerPlanStatus.options);
    for (const id of ids) {
      const used = new Set<string>();
      for (const m of text(id).matchAll(/\b(queued|running|ready|failed|expired|review|building)\b/g)) used.add(m[1]!);
      for (const s of used) expect(known.has(s), `${id}: статус «${s}» есть в контракте`).toBe(true);
      expect(used.has("ready"), id).toBe(true);
      expect(used.has("failed"), id).toBe(true);
    }
  });

  it("коды ошибок из подсказок примеров есть в закрытом списке ошибок", () => {
    for (const id of ids) {
      const t = text(id);
      for (const code of ["unauthorized", "ref_conflict", "limit_exhausted"]) {
        expect(t, `${id}: ${code} в подсказках`).toContain(code);
        expect(code in PARTNER_API_ERRORS, `${code} есть в PARTNER_API_ERRORS`).toBe(true);
      }
    }
    // ref_conflict сервер отдаёт 422, лимит — 402: примеры их не повторяют (повтор только 429/503)
    expect(ROUTE_PLANS).toContain('papiFail(422, "ref_conflict")');
  });

  it("повтор — только 429/503 с Retry-After; сервер именно так и отвечает", () => {
    for (const id of ids) {
      const t = text(id);
      expect(t, id).toMatch(/429/);
      expect(t, id).toMatch(/503/);
      expect(t, id).toMatch(/retry-after/i);
    }
    expect(ROUTE_PLANS).toContain('papiFail(503, "busy", { "Retry-After"');
    expect(ROUTE_PLANS).toContain('papiFail(429, "queue_full", { "Retry-After"');
  });

  it("поля ответа, которые читают примеры (id, status, tourUrl, error), есть в виде планировки", () => {
    const keys = Object.keys(partnerPlanView.shape);
    for (const k of ["id", "status", "tourUrl", "error"]) expect(keys).toContain(k);
    for (const id of ids) {
      const t = text(id);
      for (const k of ["tourUrl", "status", "error"]) expect(t, `${id}: ${k}`).toContain(k);
    }
  });

  it("опрос — не чаще раза в 30 секунд (как сказано в документации и в примерах)", () => {
    for (const id of ids) expect(text(id), id).toMatch(/30/);
  });
});
