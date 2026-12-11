// Ручная правка названия и площади комнаты (T-20261211-nazvanie-ploshchad, владелец TG 5237/5284): чистая функция и ручка `/ruchnaya`.
// Нейросети и воркера нет: версия появляется сразу, прежняя цела, «Как было» возвращает.

import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/ratelimit/http", () => ({ guard: async () => null }));

import { POST as ruchnaya } from "@/app/api/etazhi/dorabotka/ruchnaya/route";
import { GET as pageGet } from "@/app/api/etazhi/dorabotka/route";
import { POST as reshenie } from "@/app/api/etazhi/dorabotka/reshenie/route";
import { dorabotkaRuchnaya } from "@/contracts/etazhi-dorabotka";
import CFG from "@/lib/etazhi/dorabotka.json";
import { turIPravki } from "@/lib/etazhi/dorabotka";
import { pravit, type Sborka } from "@/lib/etazhi/ruchnaya-pravka";

const KEY = "k".repeat(40);
const STR = Object.keys(CFG.stranicy)[0]!;
let dir = "";

const BAZA = (): Sborka => ({
  plan: { levels: [{ id: "L0", walls: [], rooms: [{ id: "r0", name: "Прихожая", area: 4.8 }, { id: "r1", name: "Гостиная", area: 17.3 }, { id: "r2", name: "Кухня", area: 5.9 }] }] },
  result: { panels: [{ id: "p0", rooms: [
    { id: "p0-r0", name: "Прихожая", kind: "hall", contour: [[0, 0], [100, 0], [100, 100]], areaM2: 4.8, flags: [] },
    { id: "p0-r1", name: "Гостиная", kind: "living", contour: [[0, 0], [300, 0], [300, 500]], areaM2: 17.3, flags: ["area_from_label"] },
    { id: "p0-r2", name: "Кухня", kind: "kitchen", contour: [[0, 0], [200, 0], [200, 300]], areaM2: 5.9, area_approx: true, area_by: "код", flags: ["area_approx"] },
  ] }] },
});
const komnaty = (s: Sborka) => (s.result.panels as { rooms: Record<string, unknown>[] }[])[0]!.rooms;
const REQ = { stranica: STR, list: "e001", komnata: "p0-r1", request_id: "req-00000001" };

describe("pravit (чистая функция)", () => {
  it("имя: меняет только подпись комнаты на листе и в плане; тип, контур, остальные комнаты — как были", () => {
    const b = BAZA();
    const r = pravit(b, [], { komnata: "p0-r1", name: "Спальня" });
    expect("error" in r).toBe(false);
    if ("error" in r) return;
    const k = komnaty(r)[1]!;
    expect(k).toMatchObject({ name: "Спальня", kind: "living", areaM2: 17.3 });
    expect(k.contour).toEqual(komnaty(b)[1]!.contour);
    expect(komnaty(r)[0]).toEqual(komnaty(b)[0]);
    expect(komnaty(r)[2]).toEqual(komnaty(b)[2]);
    expect((r.plan.levels as { rooms: { name: string }[] }[])[0]!.rooms[1]!.name).toBe("Спальня");
    expect(r.pravki).toEqual([expect.objectContaining({ komnata: "p0-r1", name: "Спальня", bylo: expect.objectContaining({ name: "Гостиная", areaM2: 17.3 }) })]);
    expect(r.izmeneniya.map((x) => x.vid)).toEqual(["podpis"]);
    expect(b).toEqual(BAZA());                                     // база не испорчена
  });

  it("площадь без имени: комната — «человек», соседние примерные — как прислала страница", () => {
    const r = pravit(BAZA(), [], { komnata: "p0-r1", ploshchad: 21.4, drugie: [{ komnata: "p0-r2", ploshchad: 6.5, primernaya: true }] });
    if ("error" in r) throw new Error(r.error);
    expect(komnaty(r)[1]).toMatchObject({ name: "Гостиная", areaM2: 21.4, area_approx: false, area_by: "человек" });
    expect(komnaty(r)[2]).toMatchObject({ areaM2: 6.5, area_approx: true });
    expect(r.izmeneniya.map((x) => x.vid)).toContain("ploshchad");
    expect(r.izmeneniya.map((x) => x.vid)).not.toContain("podpis");
  });

  it("нет такой комнаты и нет изменений — отказ", () => {
    expect(pravit(BAZA(), [], { komnata: "p0-r9", name: "Х" })).toEqual({ error: "net_komnaty" });
    expect(pravit(BAZA(), [], { komnata: "p0-r1", name: "Гостиная" })).toEqual({ error: "net_izmeneniya" });
    expect(pravit(BAZA(), [], { komnata: "p0-r1", kak_bylo: true })).toEqual({ error: "net_pravki" });
  });

  it("«Как было»: возвращает название и площадь, пересчитанные соседи тоже; правка накопительная", () => {
    const b = BAZA();
    const a = pravit(b, [], { komnata: "p0-r1", name: "Спальня", ploshchad: 21.4, drugie: [{ komnata: "p0-r2", ploshchad: 6.5, primernaya: true }] });
    if ("error" in a) throw new Error(a.error);
    const back = pravit(a, a.pravki, { komnata: "p0-r1", kak_bylo: true });
    if ("error" in back) throw new Error(back.error);
    expect(komnaty(back).map((x) => [x.name, x.areaM2])).toEqual(komnaty(b).map((x) => [x.name, x.areaM2]));
    expect(back.pravki).toEqual([]);
  });

  it("площади соседей от устаревшей вкладки (drugie) не затирают площадь, которую человек поправил сам (ответ 73, P2)", () => {
    // кухня p0-r2 уже поправлена человеком (другая вкладка): 7,0; устаревшая вкладка правит гостиную и шлёт для кухни своё «примерное» 6,5
    const b = BAZA();
    Object.assign(komnaty(b)[2]!, { areaM2: 7, area_approx: false, area_by: "человек" });
    const r = pravit(b, [], { komnata: "p0-r1", ploshchad: 21.4, drugie: [{ komnata: "p0-r2", ploshchad: 6.5, primernaya: true }, { komnata: "p0-r0", ploshchad: 4.9, primernaya: true }] });
    if ("error" in r) throw new Error(r.error);
    expect(komnaty(r).map((x) => [x.name, x.areaM2, x.area_by ?? null])).toEqual([["Прихожая", 4.9, null], ["Гостиная", 21.4, "человек"], ["Кухня", 7, "человек"]]);   // кухня 7 цела, прихожая пересчитана
  });

  it("«Как было» после правки одного имени не трогает примерные площади соседей от других правок (найдено на стенде р.9)", () => {
    const a = pravit(BAZA(), [], { komnata: "p0-r1", ploshchad: 21.4, drugie: [{ komnata: "p0-r2", ploshchad: 6.5, primernaya: true }] });
    if ("error" in a) throw new Error(a.error);
    const b = pravit(a, a.pravki, { komnata: "p0-r0", name: "Холл" });
    if ("error" in b) throw new Error(b.error);
    const back = pravit(b, b.pravki, { komnata: "p0-r0", kak_bylo: true });
    if ("error" in back) throw new Error(back.error);
    expect(komnaty(back).map((x) => [x.name, x.areaM2])).toEqual([["Прихожая", 4.8], ["Гостиная", 21.4], ["Кухня", 6.5]]);   // имя вернулось, 21,4 и ~6,5 остались
    // а «Как было» по правке ПЛОЩАДИ по-прежнему возвращает и пересчитанных соседей
    const full = pravit(back, back.pravki, { komnata: "p0-r1", kak_bylo: true });
    if ("error" in full) throw new Error(full.error);
    expect(komnaty(full).map((x) => [x.name, x.areaM2])).toEqual([["Прихожая", 4.8], ["Гостиная", 17.3], ["Кухня", 5.9]]);
  });
});

describe("ручка /ruchnaya", () => {
  beforeEach(async () => {
    dir = await mkdtemp(path.join(os.tmpdir(), "ruchnaya-"));
    vi.stubEnv("TRIAL_DIR", dir);
    vi.stubEnv("TRIAL_OWN_KEY", KEY);
    vi.stubEnv("ETAZHI_DORABOTKA", "1");
    await mkdir(path.join(dir, "etazhi-dorabotka", "plan1"), { recursive: true });
    await writeFile(path.join(dir, "etazhi-dorabotka", "plan1", `${STR}__e001.json`), JSON.stringify(BAZA()), "utf8");
  });
  afterEach(async () => {
    vi.unstubAllEnvs();
    await rm(dir, { recursive: true, force: true });
  });

  const post = (b: unknown, q = `o=${KEY}`) => ruchnaya(new Request(`http://localhost/api/etazhi/dorabotka/ruchnaya?${q}`, { method: "POST", body: JSON.stringify(b) }));
  const get = async (q: string) => (await pageGet(new Request(`http://localhost/api/etazhi/dorabotka?o=${KEY}&${q}`))).json();
  const vernut = (versiya: number) => reshenie(new Request(`http://localhost/api/etazhi/dorabotka/reshenie?o=${KEY}`, {
    method: "POST", body: JSON.stringify({ stranica: STR, list: "e001", delo: "vernut", versiya }) }));

  it("имя сохранилось новой версией, прежняя цела, вернуть можно", async () => {
    const r = await post({ ...REQ, baza: 1, name: "  Спальня  " });
    expect(r.status).toBe(201);
    const s = await get(`stranica=${STR}&list=e001`);
    expect(s.tekushaya).toBe(2);
    expect(s.istoriya[0]).toMatchObject({ status: "done", reshenie: "ostavleno", versiya: 2 });
    const t = await turIPravki(STR, "e001");
    expect(t?.pravki[0]).toMatchObject({ komnata: "p0-r1", name: "Спальня", bylo: { name: "Гостиная" } });
    expect((await get(`stranica=${STR}&list=e001&tur=1`)).pravki[0].name).toBe("Спальня");
    expect((await vernut(1)).status).toBe(200);                    // версия 1 цела
    expect((await get(`stranica=${STR}&list=e001`)).tekushaya).toBe(1);
    expect((await vernut(2)).status).toBe(200);                    // и версия 2 тоже
  });

  it("повтор того же request_id — тот же ответ, вторая версия не создаётся", async () => {
    const a = await (await post({ ...REQ, baza: 1, name: "Спальня" })).json();
    const b = await post({ ...REQ, baza: 1, name: "Спальня" });
    expect(b.status).toBe(200);
    expect((await b.json()).id).toBe(a.id);
    expect((await get(`stranica=${STR}&list=e001`)).istoriya).toHaveLength(1);
  });

  it("площадь без имени, имя без площади, а затем «Как было»", async () => {
    expect((await post({ ...REQ, baza: 1, ploshchad: 21.4, drugie: [{ komnata: "p0-r2", ploshchad: 6.5, primernaya: true }] })).status).toBe(201);
    expect((await post({ ...REQ, request_id: "req-00000002", baza: 2, name: "Спальня" })).status).toBe(201);
    let t = await turIPravki(STR, "e001");
    expect(t?.pravki.find((x) => x.komnata === "p0-r1")).toMatchObject({ name: "Спальня", areaM2: 21.4 });
    expect((await post({ ...REQ, request_id: "req-00000003", baza: 3, kak_bylo: true })).status).toBe(201);
    t = await turIPravki(STR, "e001");
    expect(t).toEqual({ versiya: 4, tur: null, pravki: [] });       // всё как на листе: накладывать нечего, но версия известна странице
  });

  it("пустое имя и 61 знак — отказ; ровно 60 — можно; площадь без смысла — отказ", async () => {
    expect((await post({ ...REQ, baza: 1, name: "   " })).status).toBe(400);
    expect((await post({ ...REQ, baza: 1, name: "а".repeat(61) })).status).toBe(400);
    expect((await post({ ...REQ, baza: 1, ploshchad: 0 })).status).toBe(400);
    expect((await post({ ...REQ, baza: 1, ploshchad: 501 })).status).toBe(400);
    expect((await post({ ...REQ, baza: 1 })).status).toBe(400);                         // ничего не меняется
    expect((await post({ ...REQ, baza: 1, name: "а".repeat(60) })).status).toBe(201);
  });

  it("чужой ключ, без ключа, выключено — как у соседних ручек (404); чужая страница и комната", async () => {
    expect((await post({ ...REQ, baza: 1, name: "Спальня" }, "o=nope")).status).toBe(404);
    expect((await post({ ...REQ, baza: 1, name: "Спальня" }, "")).status).toBe(404);
    expect((await post({ ...REQ, stranica: "net-takoj", baza: 1, name: "Спальня" })).status).toBe(404);
    expect((await post({ ...REQ, komnata: "p0-r9", baza: 1, name: "Спальня" })).status).toBe(404);
    vi.stubEnv("ETAZHI_DORABOTKA", "0");
    expect((await post({ ...REQ, baza: 1, name: "Спальня" })).status).toBe(404);
  });

  it("устаревшая база — 409", async () => {
    expect((await post({ ...REQ, baza: 1, name: "Спальня" })).status).toBe(201);
    expect((await post({ ...REQ, request_id: "req-00000002", baza: 1, name: "Кухня" })).status).toBe(409);
  });

  it("контракт: комната — только вида pN-rM; лишних полей нет", () => {
    expect(dorabotkaRuchnaya.safeParse({ ...REQ, baza: 1, name: "А" }).success).toBe(true);
    expect(dorabotkaRuchnaya.safeParse({ ...REQ, komnata: "living", baza: 1, name: "А" }).success).toBe(false);
    expect(dorabotkaRuchnaya.safeParse({ ...REQ, baza: 1, name: "А", lishnee: 1 }).success).toBe(false);
    expect(dorabotkaRuchnaya.safeParse({ ...REQ, baza: 1, kak_bylo: true, name: "А" }).success).toBe(false);
  });

  it("имя — только печатные знаки: перенос строки, табуляция, знаки смены направления, разделитель строк — отказ; обычное, с дефисом, цифрой, эмодзи — можно", () => {
    for (const x of ["А\nБ", "А\tБ", "\u202Eмот", "А\u200Eб", "А\u2066б", "А\u2028Б", "А\u0000"]) expect(dorabotkaRuchnaya.safeParse({ ...REQ, baza: 1, name: x }).success, JSON.stringify(x)).toBe(false);
    for (const x of ["Гостиная", "Спальня 2", "Кабинет-студия", "Ёлочная", "Детская 🧸"]) expect(dorabotkaRuchnaya.safeParse({ ...REQ, baza: 1, name: x }).success, x).toBe(true);
  });
});
