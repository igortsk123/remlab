// Z101-Г (Astra v3.6): список путей русского входа ruapi.* — исчерпывающий по методам и путям; служебные и платные ручки закрыты.
// Источник — caddy/ruapi-paths.json; сниппет caddy/ruapi.snippet.caddy собран из него (`node tools/ops/ruapi-paths.mjs --write`).
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
// @ts-expect-error — .mjs без типов
import { ROOT, check, loadTable, scanRoutes, snippet } from "../../tools/ops/ruapi-paths.mjs";

type Row = { id: string; methods: string[]; path?: string; path_regexp?: string; to: string; route?: string; planned?: boolean; nolimit?: string };
type Table = { host: string; rows: Row[]; routes: Record<string, Record<string, string>> };
const clone = (): Table => JSON.parse(JSON.stringify(loadTable())) as Table;

describe("ruapi: список путей", () => {
  it("таблица, код приложения и сниппет сходятся", () => {
    expect(check()).toEqual([]);
  });

  it("каждая ручка приложения и каждый её метод имеют решение; лишних строк нет", () => {
    const t = clone();
    for (const r of scanRoutes(ROOT) as { route: string; methods: string[] }[]) {
      for (const m of r.methods) expect(t.routes[r.route]?.[m], `${r.route} ${m}`).toMatch(/^(open|closed: .+)$/);
    }
  });

  it("новая ручка без решения — ошибка", () => {
    const t = clone();
    delete t.routes["app/api/health"];
    expect(check(ROOT, t).join("\n")).toContain("app/api/health: нет решения");
  });

  it("новый метод у известной ручки без решения — ошибка", () => {
    const t = clone();
    delete t.routes["app/api/health"]!.GET;
    expect(check(ROOT, t).join("\n")).toContain("app/api/health GET: нет решения");
  });

  it("платные и служебные ручки закрыты — и проверка не даёт их открыть", () => {
    const t = clone();
    for (const [route, m] of [["app/api/trial", "POST"], ["app/api/trial/[id]/photo", "POST"], ["app/api/calc/parse-link", "POST"], ["app/api/p/[id]/generate", "POST"],
      ["app/api/internal/share-request", "POST"], ["app/api/trial/worker/claim", "POST"], ["app/api/pay/yookassa/webhook", "POST"], ["app/api/lab/review", "GET"]] as const) {
      expect(t.routes[route]?.[m], `${route} ${m}`, ).toMatch(/^closed: /);
    }
    // попытка открыть платную загрузку плана: нужна строка в rows и «open» — проверка ловит
    t.routes["app/api/trial"]!.POST = "open";
    t.rows.push({ id: "upload", methods: ["POST"], path: "/api/trial", to: "app", route: "app/api/trial" });
    const bad = check(ROOT, t).join("\n");
    expect(bad).toContain("платная/служебная/вебхук");
    expect(bad).toContain("/api/trial и /api/trial/* целиком открывать нельзя");
  });

  it("открытая ручка без лимита и без пометки — ошибка; сервис кадров — только frame и job", () => {
    const t = clone();
    t.rows.push({ id: "sendread", methods: ["GET"], path_regexp: "^/api/health$", to: "app", route: "app/api/health" });
    t.rows = t.rows.filter((r) => r.id !== "health");
    expect(check(ROOT, t).join("\n")).toContain("открыта без лимита");
    const t2 = clone();
    t2.rows.push({ id: "share", methods: ["POST"], path: "/api/share", to: "draft" });
    expect(check(ROOT, t2).join("\n")).toContain("сервис кадров — на ruapi только /api/render/frame и /api/job");
  });

  it("«open» без строки в rows и строка в rows при «closed» — ошибки", () => {
    const t = clone();
    t.routes["app/api/events"]!.POST = "open";
    expect(check(ROOT, t).join("\n")).toContain("«open» без строки в rows");
    const t2 = clone();
    t2.routes["app/api/health"]!.GET = "closed: тест";
    expect(check(ROOT, t2).join("\n")).toContain("открыта в rows, а в routes — «closed»");
  });

  it("сниппет: у каждой строки таблицы свой метод и путь, последним — 404; боевой Caddyfile ruapi пока не содержит", () => {
    const t = loadTable() as Table;
    const s = readFileSync(`${ROOT}/caddy/ruapi.snippet.caddy`, "utf8");
    expect(s).toBe(snippet(t));
    for (const row of t.rows) {
      expect(s).toContain(`@${row.id} {`);
      expect(s).toContain(`method ${row.methods.join(" ")}`);
    }
    expect(s.trimEnd().endsWith('handle {\n\t\trespond "Не найдено" 404\n\t}\n}')).toBe(true);
    expect(s).not.toMatch(/\/api\/(internal|lab|trace|leads|manager|pay|calc)/);
    expect(readFileSync(`${ROOT}/caddy/Caddyfile`, "utf8")).not.toContain("ruapi.rem-lab.online");
  });

  it("на ruapi открыты ровно перечисленные API-пути (исчерпывающий список)", () => {
    const t = loadTable() as Table;
    const api = t.rows.filter((r) => (r.path ?? r.path_regexp ?? "").includes("/api/")).map((r) => `${r.methods.join("+")} ${r.path ?? r.path_regexp}`).sort();
    expect(api).toEqual([
      "GET /api/health",
      "GET /api/job",
      "GET+POST /api/ru-proba",
      "GET ^/api/apartments/[a-z0-9-]{2,40}$",
      "GET ^/api/trial/[A-Za-z0-9_-]+/photos$",
      "POST /api/render/frame",
    ].sort());
  });
});
