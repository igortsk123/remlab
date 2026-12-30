import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { partnerPlanView } from "@/contracts/partner-api";

// Примеры ответов в документации партнёра (Z177-n55и): «в работе» и «ошибка» сняты с настоящей ручки на сборке; здесь их форма
// сверяется с договором `partnerPlanView` (строгий: лишнее или недостающее поле — красный тест), а вид полей — со статусом.
const README = readFileSync(path.join(process.cwd(), "docs/partner-api-v1/README.md"), "utf8");

const blocks = [...README.matchAll(/```json\n([\s\S]*?)```/g)].map((m) => m[1]!);
const views = blocks.filter((b) => /"externalRef"/.test(b) && /"createdAt"/.test(b)).map((b) => JSON.parse(b) as Record<string, unknown>);

describe("примеры ответа GET /plans/{id} в документации", () => {
  it("есть примеры трёх видов: в работе, готово, ошибка", () => {
    expect(views.map((v) => v.status).sort()).toEqual(["failed", "ready", "running"]);
  });

  it("каждый пример проходит строгий договор partnerPlanView", () => {
    for (const v of views) expect(partnerPlanView.safeParse(v).success, JSON.stringify(v)).toBe(true);
  });

  it("running: результата ещё нет — finishedAt, expiresAt, tourUrl, furniture, error пустые", () => {
    const v = views.find((x) => x.status === "running")!;
    expect([v.finishedAt, v.expiresAt, v.tourUrl, v.furniture, v.error]).toEqual([null, null, null, null, null]);
  });

  it("startedAt: у «в работе» и «готово» — время взятия не раньше создания и не позже окончания; в примерах поле всегда есть", () => {
    for (const v of views) expect(Object.keys(v), String(v.status)).toContain("startedAt");
    const t = (x: unknown) => new Date(String(x)).getTime();
    for (const s of ["running", "ready"]) {
      const v = views.find((x) => x.status === s)!;
      expect(typeof v.startedAt, s).toBe("string");
      expect(t(v.startedAt), s).toBeGreaterThanOrEqual(t(v.createdAt));
      if (v.finishedAt) expect(t(v.startedAt), s).toBeLessThanOrEqual(t(v.finishedAt));
    }
  });

  it("failed: код ошибки из закрытого списка, ссылки на тур нет, время окончания есть", () => {
    const v = views.find((x) => x.status === "failed")!;
    expect(v.error).toBe("not_plan");
    expect(v.tourUrl).toBeNull();
    expect(typeof v.finishedAt).toBe("string");
    expect(new Date(String(v.finishedAt)).getTime()).toBeGreaterThanOrEqual(new Date(String(v.createdAt)).getTime());
  });

  it("ready: тур есть, срок хранения — год от готовности (договор: 365 дней)", () => {
    const v = views.find((x) => x.status === "ready")!;
    expect(v.error).toBeNull();
    expect(typeof v.tourUrl).toBe("string");
    const days = (new Date(String(v.expiresAt)).getTime() - new Date(String(v.finishedAt)).getTime()) / 86400000;
    expect(Math.round(days)).toBe(365);
  });

  it("в примерах нет адресов сборки, ключей и портов", () => {
    for (const b of blocks) {
      expect(b).not.toMatch(/127\.0\.0\.1|localhost|192\.168\.|:3490|rl_(live|test)_[A-Za-z0-9_-]{20,}/);
    }
  });
});
