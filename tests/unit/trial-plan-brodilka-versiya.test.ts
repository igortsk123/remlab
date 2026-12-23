import { beforeEach, describe, expect, it, vi } from "vitest";

import { editKeyHash } from "@/lib/trial/edit-key";
import { planForWalk, roomsNow } from "@/lib/trial/plan-current";
import { planFacts } from "@/lib/trial/repo-owner-plan";

// БРОДИЛКА ПОКАЗЫВАЕТ ТУ ЖЕ ВЕРСИЮ ПЛАНА, ЧТО 2D (T-try-brodilka-versiya; директор 29.11: «2D Room 1 14.59 / Living room 2 19.66 / Bathroom 3.79, в 3D Комната 1 ~13.2 /
// Комната 2 ~18.4 / Санузел ~3.3»). Образец — задание uhJbucRb1… (план агента `plan-clean.json` в метрах + пакет страницы): в плане имена как прочитал агент, площадь есть
// только у кухни; в пакете — имена на двух языках и площади (`apartment_rooms`), связь комнат — `src_id = p{i}-r{j}`. Контроль «минус»: на ручке из 7f47654c8 (без
// `plan-current`) тесты про ручку красные — она отдаёт имена и площади из файла плана.
const ID = "B".repeat(22);
const K_GOOD = "g".repeat(22);
const CYR = /[А-Яа-яЁё]/;

const PLAN = {
  version: 1, name: "2-room apartment, 48.7 m2, three rooms in a row", units: "m", meta: { note: "x" },
  levels: [{
    id: "L1", walls: [{ id: "w_top", from: [0.11, 0.11], to: [6.37, 0.11], kind: "exterior", thickness: 0.21 }],
    openings: [{ id: "win1", wall: "w_top", type: "window", offset: 0.37, width: 1.15 }],
    rooms: [
      { id: "r1", name: "Комната 1", polygon: [[0.11, 0.11], [6.37, 0.11], [6.37, 2.44], [0.11, 2.44]] },
      { id: "r2", name: "Комната 2", polygon: [[0.11, 2.44], [6.37, 2.44], [6.37, 5.58], [0.11, 5.58]] },
      { id: "r_kitchen", name: "Кухня", area: 10, polygon: [[0.11, 5.58], [6.37, 5.58], [6.37, 8.6], [0.11, 8.6]] },
      { id: "r_bath", name: "Санузел", polygon: [[2.24, 6.75], [4.29, 6.75], [4.29, 8.6], [2.24, 8.6]] },
    ],
  }],
};

type Room = { id: string; src: string; ru: string; en: string; area: number };
const ROOMS: Room[] = [
  { id: "other-1", src: "p0-r0", ru: "Комната 1", en: "Room 1", area: 14.59 },
  { id: "living", src: "p0-r1", ru: "Комната 2", en: "Living room 2", area: 19.66 },
  { id: "kitchen-1", src: "p0-r2", ru: "Кухня", en: "Kitchen", area: 10 },
  { id: "bathroom-1", src: "p0-r3", ru: "Санузел", en: "Bathroom", area: 3.79 },
];
/** Пакет страницы (как `bundle-N.json`): список комнат страницы (2D берёт имена и площади оттуда) + панель плана со связью `src_id`. */
const bundleOf = (rooms: Room[]): string => JSON.stringify({
  apartment_rooms: rooms.map((r) => ({ id: r.id, titleRu: r.ru, titleEn: r.en, areaM2: r.area })),
  trial: { panels: [{ id: "p0", rooms: rooms.map((r) => ({ id: r.id, src_id: r.src, name: r.ru, areaM2: r.area })) }] },
});
const walk = (bundle: string | null, lang: "ru" | "en", plan: unknown = PLAN) =>
  JSON.parse(planForWalk(JSON.stringify(plan), bundle, lang, lang === "en" ? "Apartment plan" : "План квартиры")) as typeof PLAN;
const rooms3d = (p: typeof PLAN) => p.levels[0]!.rooms as { name: string; area?: number; polygon: unknown }[];

describe("бродилка = версия 2D: имена и площади комнат из текущего пакета", () => {
  it("RU: имена как в 2D, площади — те же числа (в плане нет «~»: площадь задана)", () => {
    const p = walk(bundleOf(ROOMS), "ru");
    expect(rooms3d(p).map((r) => r.name)).toEqual(ROOMS.map((r) => r.ru));
    expect(rooms3d(p).map((r) => r.area)).toEqual(ROOMS.map((r) => r.area));
    expect(p.name).toBe("План квартиры");
  });

  it("2D ↔ 3D совпадают: площади, прочитанные из плана тем же кодом, что страница итога (planFacts), равны числам списка комнат 2D", () => {
    const p = walk(bundleOf(ROOMS), "ru");
    const facts = planFacts(JSON.stringify(p)).areas;
    for (const r of ROOMS) expect(facts.get(r.src)).toBe(r.area);
  });

  it("EN: имена на английском, ни одной кириллической буквы в именах комнат и в заголовке", () => {
    const p = walk(bundleOf(ROOMS), "en");
    expect(rooms3d(p).map((r) => r.name)).toEqual(ROOMS.map((r) => r.en));
    for (const r of rooms3d(p)) expect(r.name).not.toMatch(CYR);
    expect(p.name).toBe("Apartment plan");
    expect(p.name).not.toMatch(CYR);
  });

  it("после правки таблицы (переименование, новые размеры) бродилка получает новые имя и площадь", () => {
    const edited = ROOMS.map((r) => (r.id === "living" ? { ...r, ru: "Гостиная", en: "Living room", area: 21.3 }
      : r.id === "other-1" ? { ...r, area: 16.05 } : r));
    const before = walk(bundleOf(ROOMS), "en");
    const after = walk(bundleOf(edited), "en");
    expect(rooms3d(before)[1]).toMatchObject({ name: "Living room 2", area: 19.66 });
    expect(rooms3d(after)[1]).toMatchObject({ name: "Living room", area: 21.3 });
    expect(rooms3d(after)[0]).toMatchObject({ name: "Room 1", area: 16.05 });
    expect(walk(bundleOf(edited), "ru").levels[0]!.rooms[1]!.name).toBe("Гостиная");
  });

  it("единицы плана — сантиметры: площадь в единицах плана², а не метрах (Planwalk возвращает те же м²)", () => {
    const cm = { ...PLAN, units: "cm", levels: [{ ...PLAN.levels[0]!, rooms: PLAN.levels[0]!.rooms.map((r) => ({ ...r, area: undefined })) }] };
    const p = walk(bundleOf(ROOMS), "ru", cm);
    expect(rooms3d(p)[0]!.area).toBe(145900);
    expect(planFacts(JSON.stringify(p)).areas.get("p0-r0")).toBe(14.59);
  });

  it("стены, проёмы, контуры комнат и прочие поля плана — как были; файл-вход не изменён", () => {
    const text = JSON.stringify(PLAN);
    const p = JSON.parse(planForWalk(text, bundleOf(ROOMS), "ru", "План квартиры")) as typeof PLAN;
    expect(p.levels[0]!.walls).toEqual(PLAN.levels[0]!.walls);
    expect(p.levels[0]!.openings).toEqual(PLAN.levels[0]!.openings);
    expect(rooms3d(p).map((r) => r.polygon)).toEqual(PLAN.levels[0]!.rooms.map((r) => r.polygon));
    expect(p.meta).toEqual(PLAN.meta);
    expect(text).toBe(JSON.stringify(PLAN));
  });

  it("нет пакета, пакет битый или комнаты в нём нет — план как лежит, только заголовок", () => {
    for (const b of [null, "{не json", "[]", JSON.stringify({ apartment_rooms: [] })]) {
      const p = walk(b, "en");
      expect(rooms3d(p).map((r) => r.name)).toEqual(PLAN.levels[0]!.rooms.map((r) => r.name));
      expect(rooms3d(p).map((r) => r.area)).toEqual([undefined, undefined, 10, undefined]);
      expect(p.name).toBe("Apartment plan");
    }
    // у комнаты плана нет пары в пакете (лишняя комната) — её имя и площадь не трогаем
    const more = { ...PLAN, levels: [{ ...PLAN.levels[0]!, rooms: [...PLAN.levels[0]!.rooms, { id: "r5", name: "Лоджия", polygon: [] }] }] };
    expect(rooms3d(walk(bundleOf(ROOMS), "en", more))[4]).toMatchObject({ name: "Лоджия" });
  });

  it("нет английского названия — берём русское (как 2D); пустое имя — запасное из панели", () => {
    const r = new Map([...roomsNow(JSON.stringify({
      apartment_rooms: [{ id: "a", titleRu: "Кладовая", areaM2: 3 }],
      trial: { panels: [{ id: "p0", rooms: [{ id: "a", src_id: "p0-r0", name: "Кладовая" }, { id: "b", src_id: "p0-r1", name: "Hall", areaM2: 7 }] }] },
    }), "en")]);
    expect(r.get("p0-r0")).toEqual({ name: "Кладовая", areaM2: 3 });
    expect(r.get("p0-r1")).toEqual({ name: "Hall", areaM2: 7 });
  });

  it("не объект JSON — как лежит", () => {
    expect(planForWalk("[1]", bundleOf(ROOMS), "ru", "x")).toBe("[1]");
    expect(planForWalk("не json", null, "ru", "x")).toBe("не json");
  });
});

// ── ручка: отдаёт план ТЕКУЩЕЙ версии (проверка через настоящую ручку; база и файлы — заглушки) ──
const state: { bundle: { version: number; json: string } | "not_ready" } = { bundle: "not_ready" };
vi.mock("@/lib/ratelimit/http", () => ({ guard: async () => null }));
// задание партнёра API (`lib/trial/open-id.ts`) здесь не участвует: база подменена, проверку «не партнёр» держит `partner-api-db.test.ts`
vi.mock("@/lib/trial/open-id", async () => { const { validId } = await import("@/lib/trial/http"); return { openTrialId: async (id: string) => validId(id) }; });
vi.mock("@/lib/trial/buyer-gate", () => ({ tourAccess: async () => ({ keyHash: editKeyHash(K_GOOD), confirmed: false }) }));
vi.mock("@/lib/trial/repo-plan", () => ({
  readPlan: async () => ({ handle: { readFile: async () => JSON.stringify(PLAN), close: async () => undefined }, size: 1 }),
}));
vi.mock("@/lib/trial/repo-bundle", () => ({ latestBundle: async () => state.bundle }));
vi.mock("@/lib/trial/owner-key", async (orig) => ({
  ...(await orig<typeof import("@/lib/trial/owner-key")>()),
  isOwnerRequest: (req: Request) => new URL(req.url).searchParams.get("o") === "own-test",
}));

async function get(query: string) {
  const { GET } = await import("@/app/api/trial/[id]/plan/route");
  const r = await GET(new Request(`http://app/api/trial/${ID}/plan${query}`), { params: Promise.resolve({ id: ID }) });
  return { status: r.status, plan: r.status === 200 ? (JSON.parse(await r.text()) as typeof PLAN) : null };
}

describe("ручка плана: бродилка получает версию тура и язык страницы", () => {
  beforeEach(() => { state.bundle = { version: 2, json: bundleOf(ROOMS) }; });

  it("EN: имена и площади текущей версии, без кириллицы в именах", async () => {
    const r = await get(`?k=${K_GOOD}&lang=en`);
    expect(r.status).toBe(200);
    expect(rooms3d(r.plan!).map((x) => [x.name, x.area])).toEqual(ROOMS.map((x) => [x.en, x.area]));
    for (const x of rooms3d(r.plan!)) expect(x.name).not.toMatch(CYR);
  });

  it("RU: имена как в 2D на русском; после правки таблицы (новая версия пакета) — новые", async () => {
    expect(rooms3d((await get(`?k=${K_GOOD}&lang=ru`)).plan!)[3]).toMatchObject({ name: "Санузел", area: 3.79 });
    state.bundle = { version: 3, json: bundleOf(ROOMS.map((x) => (x.id === "bathroom-1" ? { ...x, ru: "Ванная", en: "Bathroom", area: 4.2 } : x))) };
    expect(rooms3d((await get(`?k=${K_GOOD}&lang=ru`)).plan!)[3]).toMatchObject({ name: "Ванная", area: 4.2 });
  });

  it("владелец (?o=): план как лежит — 2D итога Э4 считает по нему же (planFacts), заголовок наш", async () => {
    const r = await get(`?o=own-test&lang=en`);
    expect(r.status).toBe(200);
    expect(r.plan!.name).toBe("Apartment plan");
    expect(rooms3d(r.plan!).map((x) => x.area)).toEqual(PLAN.levels[0]!.rooms.map((x) => (x as { area?: number }).area));
    expect(rooms3d(r.plan!)[0]!.name).toBe("Комната 1");
  });

  it("пакета ещё нет — 200, имена из плана, заголовок наш", async () => {
    state.bundle = "not_ready";
    const r = await get(`?k=${K_GOOD}&lang=en`);
    expect(r.status).toBe(200);
    expect(r.plan!.name).toBe("Apartment plan");
    expect(rooms3d(r.plan!)[0]!.name).toBe("Комната 1");
  });
});
