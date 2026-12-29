import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";

import type { TrialJobView } from "@/contracts/trial";
import { pinJobRelease, pinRelease, writeTourData } from "@/lib/trial/tour-bundle";

// Z177-n40 (находка a6, n39): покупатель открывает ссылку тура `/try/<id>/tour?quiz=1`, а задание партнёра снято или срок вышел —
// маршрут отвечал сырым JSON `{"ok":false,"error":"not_found"}`. Теперь — страница «Эта ссылка больше не действует», ОДНА и та же для
// снятого, просроченного и несуществующего номера (не выдаёт, было ли задание). Рабочая ссылка — как была; ручки `/api/` — по-прежнему JSON.
// База не нужна: «живой ли тур партнёра» (`openTourId`, условие `TOUR_LIVE_SQL`) и вид задания (`jobView`) подменены; само SQL-условие
// снятого / просроченного проверяет `partner-api-db.test.ts` на настоящей Postgres.

const LIVE = "LiveLiveLiveLiveLiveLi";        // задание партнёра, тур открыт
const REVOKED = "RevkRevkRevkRevkRevkRe";     // партнёр снял публикацию
const EXPIRED = "ExprExprExprExprExprEx";     // срок результата вышел
const NONE = "NoneNoneNoneNoneNoneNo";        // такого задания нет

const closed = new Set([REVOKED, EXPIRED]);
vi.mock("@/lib/trial/open-id", async (orig) => ({
  ...(await orig<typeof import("@/lib/trial/open-id")>()),
  openTourId: async (id: string) => /^[A-Za-z0-9_-]{22}$/.test(id) && !closed.has(id),
  openTrialId: async (id: string) => /^[A-Za-z0-9_-]{22}$/.test(id) && !closed.has(id),
}));
vi.mock("@/lib/trial/repo-public", async (orig) => ({
  ...(await orig<typeof import("@/lib/trial/repo-public")>()),
  jobView: async (id: string) => (id === LIVE || closed.has(id) ? ({ id, status: "done", resultVersion: 3, bundleVersion: 1 } as unknown as TrialJobView) : undefined),
}));
vi.mock("@/lib/trial/repo-bundle", async (orig) => ({
  ...(await orig<typeof import("@/lib/trial/repo-bundle")>()),
  latestBundle: async (id: string) => (id === LIVE ? { version: 1, json: JSON.stringify({ trial: { id }, variants: [] }) } : "not_ready"),
}));
// ворота покупателя ходят в базу; у задания партнёра ключа агента нет — ворота открыты (`partner-api-db.test.ts`), здесь их просто нет
vi.mock("@/lib/trial/buyer-gate", async (orig) => ({
  ...(await orig<typeof import("@/lib/trial/buyer-gate")>()),
  requestGate: () => undefined,
}));

type Route = typeof import("@/app/try/[id]/tour/[[...path]]/route");
let tour: Route;
let root: string;

const open = (id: string, q = "quiz=1", path: string[] = [], headers: Record<string, string> = {}) =>
  tour.GET(new Request(`http://app/try/${id}/tour${path.length ? `/${path.join("/")}` : ""}?${q}`, { headers }), { params: Promise.resolve({ id, path }) });

beforeAll(async () => {
  root = mkdtempSync(join(tmpdir(), "tour-gone-"));
  const demo = join(root, "demo");
  const dir = join(root, "trial");
  vi.stubEnv("TRIAL_DIR", dir);
  mkdirSync(join(demo, "lib"), { recursive: true });
  writeFileSync(join(demo, "index.html"), "<html><head></head><body>tour-v1</body></html>");
  writeFileSync(join(demo, "lib", "scene.json"), JSON.stringify({ file: "scene.abc123.js", basket: { file: "basket.def456.js" } }));
  writeFileSync(join(demo, "lib", "scene.abc123.js"), "// scene v1");
  writeFileSync(join(demo, "lib", "basket.def456.js"), "// basket v1");
  writeFileSync(join(demo, "rt-meshes.json"), '{"meshes":{}}');
  const release = await pinRelease(demo, dir);
  for (const id of [LIVE, REVOKED, EXPIRED]) {                 // у закрытых тоже всё лежит на диске: закрывает именно маршрут, не отсутствие файлов
    await pinJobRelease(id, release, dir);
    await writeTourData(id, JSON.stringify({ trial: { id }, variants: [] }), dir);
  }
  tour = await import("@/app/try/[id]/tour/[[...path]]/route");
});
afterAll(() => {
  vi.unstubAllEnvs();
  rmSync(root, { recursive: true, force: true });
});

describe("Z177-n40: ссылка покупателя на снятый / просроченный / несуществующий тур — страница, не JSON", () => {
  it("снятое, просроченное, несуществующее и кривой номер — один и тот же HTML 404 «Эта ссылка больше не действует» с кнопкой на главную", async () => {
    const bodies: string[] = [];
    for (const id of [REVOKED, EXPIRED, NONE, "bad id"]) {
      const r = await open(id);
      expect(r.status, id).toBe(404);
      expect(r.headers.get("content-type"), id).toBe("text/html; charset=utf-8");
      expect(r.headers.get("x-robots-tag"), id).toContain("noindex");
      expect(r.headers.get("cache-control"), id).toContain("no-store");
      const html = await r.text();
      expect(html.startsWith("<!doctype html>"), id).toBe(true);
      expect(html).toContain("<h1>Эта ссылка больше не действует</h1>");
      expect(html).toContain("Тур снят или срок его хранения вышел. Если вам прислали его по ошибке — свяжитесь с тем, кто прислал.");
      expect(html).toContain('<a class="p" href="/">На главную</a>');
      expect(html).not.toContain("not_found");
      expect(html).not.toContain(id);                          // номер в страницу не попадает — по ней не понять, о каком задании речь
      bodies.push(html);
    }
    expect(new Set(bodies).size).toBe(1);                      // было ли задание и почему закрыто — не видно
  });

  it("английский — по ?lang=en и по языку браузера; тоже одинаково для всех трёх случаев", async () => {
    const en = await Promise.all([REVOKED, EXPIRED, NONE].map(async (id) => (await open(id, "quiz=1&lang=en")).text()));
    expect(new Set(en).size).toBe(1);
    expect(en[0]).toContain('<html lang="en">');
    expect(en[0]).toContain("This link is no longer active");
    expect(en[0]).toContain(">Go to the home page</a>");
    const byBrowser = await (await open(REVOKED, "quiz=1", [], { "accept-language": "en-GB,en;q=0.9" })).text();
    expect(byBrowser).toBe(en[0]);
  });

  it("машинные адреса закрытого тура отвечают как у несуществующего (данные не отдаются)", async () => {
    for (const p of [["demo-data.json"], ["version.json"], ["lib", "scene.abc123.js"]]) {
      const closedR = await open(REVOKED, "", p);
      const noneR = await open(NONE, "", p);
      expect(closedR.status, p.join("/")).toBe(404);
      expect(await closedR.text(), p.join("/")).toBe(await noneR.text());
    }
  });

  it("рабочая ссылка не затронута: живой тур партнёра — 200 со страницей тура и его данными", async () => {
    const page = await open(LIVE, "quiz=1&staryj=1");
    expect(page.status).toBe(200);
    expect(page.headers.get("content-type")).toBe("text/html; charset=utf-8");
    const html = await page.text();
    expect(html).toContain("tour-v1");
    expect(html).not.toContain("больше не действует");
    const data = await open(LIVE, "", ["demo-data.json"]);
    expect(data.status).toBe(200);
    expect(await data.json()).toMatchObject({ trial: { id: LIVE } });
  });

  it("ручки /api/ — по-прежнему JSON: закрытое и несуществующее задание — 404 not_found", async () => {
    const api = await import("@/app/api/trial/[id]/route");
    for (const id of [REVOKED, NONE]) {
      const r = await api.GET(new Request(`http://app/api/trial/${id}`), { params: Promise.resolve({ id }) });
      expect(r.status, id).toBe(404);
      expect(r.headers.get("content-type"), id).toContain("application/json");
      expect(await r.json(), id).toEqual({ ok: false, error: "not_found" });
    }
  });
});
