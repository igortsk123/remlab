// Д1-хвост 2: адрес тура `/try/<id>/tour` без слэша и `/try/<id>/tour/` — один и тот же тур. Next убирает слэш сам (308 на адрес без слэша), маршрут берёт `[[...path]]`
// и для обоих видов получает пустой путь; страница после загрузки сама ставит слэш в адресную строку (`tour-page.ts`), чтобы относительные адреса считались от `/tour/`.
// «404» на первом запросе документа — это заглушка «готовится» (тур ещё не закреплён), а не отсутствие маршрута; ссылка покупателя до подтверждения — 403, а не данные.
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { afterAll, beforeAll, describe, expect, it } from "vitest";

import type { TrialJobView } from "@/contracts/trial";
import type { TourAccess, TourCreds } from "@/lib/trial/buyer-gate";
import { editKeyHash } from "@/lib/trial/edit-key";
import { tourResponse, tourTarget } from "@/lib/trial/tour";
import { pinJobRelease, pinRelease, writeTourData } from "@/lib/trial/tour-bundle";

const ID = "SlEsHtUrAdReS012345678";
const K = "AgentKey_0123456789-ab";
const NONE: TourCreds = { urlKey: null, cookieKey: null, worker: false };
const acc = (a: TourAccess | undefined) => async () => a;
const doneView = (async () => ({ id: ID, status: "done", resultVersion: 3, bundleVersion: 3 }) as unknown as TrialJobView) as (id: string) => Promise<TrialJobView>;
const waitView = (async () => ({ id: ID, status: "running", resultVersion: 0, bundleVersion: 0 }) as unknown as TrialJobView) as (id: string) => Promise<TrialJobView>;

describe("адрес тура с слэшем и без", () => {
  it("маршрут берёт `[[...path]]` и передаёт пустой путь, когда пути нет; Next не требует слэша (trailingSlash не включён)", () => {
    const route = readFileSync("app/try/[id]/tour/[[...path]]/route.ts", "utf8");
    expect(route).toMatch(/tourResponse\(id, path \?\? \[\]/);
    expect(readFileSync("next.config.mjs", "utf8")).not.toMatch(/trailingSlash\s*:\s*true/);
  });
  it("пустой путь — страница; пустой сегмент (двойной слэш) и точка — отказ, не страница", () => {
    expect(tourTarget([])).toEqual({ kind: "page" });
    for (const p of [[""], ["."], ["", "lib"]]) expect(tourTarget(p), JSON.stringify(p)).toBeNull();
  });
  it("страница после загрузки сама ставит слэш в адрес (относительные адреса тура считаются от `/tour/`)", () => {
    const src = readFileSync("lib/trial/tour-page.ts", "utf8");
    expect(src).toContain("history.replaceState(history.state,'',location.pathname+'/'+location.search+location.hash)");
  });
});

describe("ответы на `/tour` (путь пуст) — оба вида адреса приходят сюда одинаково", () => {
  let root: string, dir: string;
  const HASH = editKeyHash(K);
  const get = (view: (id: string) => Promise<TrialJobView>, a: TourAccess, creds: TourCreds = NONE) =>
    tourResponse(ID, [], { view, dir, stub: { lang: "ru" }, gate: { access: acc(a), creds, secure: true } });

  beforeAll(async () => {
    root = mkdtempSync(join(tmpdir(), "slesh-"));
    const demo = join(root, "demo");
    dir = join(root, "trial");
    mkdirSync(join(demo, "lib"), { recursive: true });
    writeFileSync(join(demo, "index.html"), "<html><head></head><body>TOUR-PAGE</body></html>");
    writeFileSync(join(demo, "lib", "scene.json"), JSON.stringify({ file: "scene.abc123.js" }));
    writeFileSync(join(demo, "lib", "scene.abc123.js"), "// scene");
    writeFileSync(join(demo, "rt-meshes.json"), '{"meshes":{}}');
    await pinJobRelease(ID, await pinRelease(demo, dir), dir);
    await writeTourData(ID, JSON.stringify({ trial: { id: ID }, secret: "PLAN-DATA" }), dir);
  });
  afterAll(() => rmSync(root, { recursive: true, force: true }));

  it("готовое подтверждённое задание — страница 200", async () => {
    const r = await get(doneView, { keyHash: HASH, confirmed: true });
    expect(r.status).toBe(200);
    expect(await r.text()).toContain("TOUR-PAGE");
  });
  it("ссылка покупателя до подтверждения — 403 заглушка, страницы и данных нет", async () => {
    const r = await get(doneView, { keyHash: HASH, confirmed: false });
    expect(r.status).toBe(403);
    const t = await r.text();
    expect(t).not.toContain("TOUR-PAGE");
    expect(t).not.toContain("PLAN-DATA");
    expect(t).toContain("Ссылка не активирована");
  });
  it("ключ агента в адресе до подтверждения — страница открыта", async () => {
    const r = await get(doneView, { keyHash: HASH, confirmed: false }, { ...NONE, urlKey: K });
    expect(r.status).toBe(200);
  });
  it("задание ещё считается — 404 с заглушкой «готовится» (не пустой 404 маршрута)", async () => {
    const r = await tourResponse(ID, [], { view: waitView, dir: join(root, "net-takogo"), stub: { lang: "ru" }, gate: { access: acc({ keyHash: HASH, confirmed: true }), creds: NONE, secure: true } });
    expect(r.status).toBe(404);
    expect(r.headers.get("content-type")).toMatch(/text\/html/);
  });
});
