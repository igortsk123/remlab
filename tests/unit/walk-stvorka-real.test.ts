// Прогулка на настоящих планах, где створка запирала камеру (приёмка 306 P1-2: e009, e033, e037, e078 из 699 комнат; замер советника).
// Инвариант: открытое полотно не теряет ни одного пути, который был без створок, а старт не встаёт в полотно 3D.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

import { defaultConfiguration, resolveScene } from "@/lib/configurator/resolve";
import { isExtra, isFlatOnSurface, planObjects } from "@/lib/viewer3d/build-scene";
import { tourApartment } from "@/lib/viewer3d/flat-scene";
import { walkDoorLeafDeg } from "@/lib/viewer3d/opening-ir";
import { blocksWalk, BODY_CM, canStand, nearOpenLeaf, walkArea, walkRoomAt } from "@/lib/viewer3d/walk";
import { followRoute, newRoute, planRoute, type Pt } from "@/lib/viewer3d/walk-motion";
import { isTightRoom, startFrame } from "@/lib/viewer3d/walk-start";

function load(name: string) {
  const data = JSON.parse(readFileSync(resolve(process.cwd(), "tests/fixtures", `stvorka-${name}.json`), "utf8"));
  const { apartment, catalogue } = tourApartment({ data, variantId: data.variants[0].id, base: "", layout: "plan" } as never)!;
  const specs = planObjects(apartment, catalogue, resolveScene(apartment, catalogue, defaultConfiguration(apartment, catalogue)), { lite: false }) as never as {
    roomId: string; kind: string; slotId: string; placement: { x: number; y: number; wCm: number; dCm: number; rot: number; hCm: number }; elevCm?: number }[];
  const obstacles = specs.filter((sp) => !isFlatOnSurface(sp as never) && sp.kind !== "bathroom" && !isExtra(sp.slotId) && blocksWalk(sp.placement as never))
    .map((sp) => ({ x: sp.placement.x, y: sp.placement.y, w: sp.placement.wCm, d: sp.placement.dCm, rot: sp.placement.rot, h: sp.placement.hCm }));
  const area = walkArea(apartment, 28, obstacles as never);
  const strict = walkArea(apartment, 28, obstacles as never, undefined, { relax: false });   // отрицательный контроль: все открытые полотна — преграды без разбора
  const free = { ...area, leaves: [] as [number, number][][] } as typeof area;
  const starts = new Map<string, { x: number; y: number }>();
  for (const r of apartment.rooms as never as { id: string; poly?: [number, number][]; polyOpenings?: unknown[] }[]) {
    if (!r.poly || r.id.startsWith("fill-")) continue;
    const inR = specs.filter((sp) => sp.roomId === r.id);
    const st = startFrame({
      poly: r.poly, openings: (r.polyOpenings ?? []) as never,
      items: inR.filter((p) => !isFlatOnSurface(p as never) && blocksWalk(p.placement as never)).map((p) => p.placement) as never,
      tvs: inR.filter((p) => p.kind === "tv").map((p) => p.placement) as never,
      canStand: (x, y) => canStand({ ...area, bodyCm: BODY_CM }, x, y) && !nearOpenLeaf(area, x, y), tight: isTightRoom(r as never), leafDeg: walkDoorLeafDeg() });
    if (st) starts.set(r.id, { x: st.x, y: st.y });
  }
  return { apartment, area, strict, free, starts };
}

/** Прогулка ходит по `walkArea` как есть (viewer.ts: planRoute(this.area, …)) — у тура с контурами полуширина тела `body_cm` 12, а не 30; 30 — только для выбора старта (`canStand` в load). */
const ROUTE_AREA = (a: ReturnType<typeof load>["area"]) => a;

/** Достигнута ли цель: путь «иди сюда» + проход по нему кадр за кадром (followRoute, как в прогулке). `planRoute` сам отдаёт путь к ближайшей достижимой точке, поэтому «путь есть» цели не доказывает — меряем, где человек остановился. */
function reaches(area: ReturnType<typeof ROUTE_AREA>, from: Pt, to: Pt): { ok: boolean; miss: number } {
  const plan = planRoute(area, from, to);
  if (!plan) return { ok: false, miss: Infinity };
  const route = newRoute(plan);
  let pos = from;
  for (let k = 0; k < 600; k++) {
    const r = followRoute(area, pos, route, 12);
    pos = r.pos;
    if (r.done) break;
  }
  const miss = Math.hypot(to.x - pos.x, to.y - pos.y);
  return { ok: miss < 15, miss };
}

describe("прогулка на настоящих планах: створка не запирает камеру", () => {
  // комната, которую замер советника показал запертой, → её идентификатор
  const LOCKED: Record<string, string> = { e009: "other-1", e033: "bedroom-2", e078: "kitchen-1" };

  for (const name of ["e009", "e033", "e037", "e078"]) {
    it(`${name}: у каждой комнаты есть старт вне полотен, и ни один путь без створок не потерян`, () => {
      const { apartment, area, free, starts } = load(name);
      const ids = [...starts.keys()];
      expect(ids.length).toBeGreaterThan(2);
      for (const id of ids) {
        const s = starts.get(id)!;
        expect(canStand({ ...area, bodyCm: BODY_CM }, s.x, s.y), `${name} ${id}: старт стоячий`).toBe(true);
      }
      const hub = (apartment.rooms as { id: string }[]).find((r) => r.id === "living")?.id ?? ids[0]!;
      const lost: string[] = [];
      for (const id of ids) {
        if (id === hub) continue;
        const a = starts.get(id)!, b = starts.get(hub)!;
        if (reaches(ROUTE_AREA(free), a, b).ok && !reaches(ROUTE_AREA(area), a, b).ok) lost.push(`${id}→${hub}`);
        if (reaches(ROUTE_AREA(free), b, a).ok && !reaches(ROUTE_AREA(area), b, a).ok) lost.push(`${hub}→${id}`);
      }
      expect(lost, `${name}: потеряны пути`).toEqual([]);
    });
  }

  // сетка точек пола (шаг 40 см): всё, куда из гостиной был путь без створок, должно оставаться достижимым и со створками (путь — тот же
  // planRoute, что у тапа по полу); потеряно не больше 10 точек (~1,6 м²: щель за мебелью, где всё равно не встать)
  for (const name of ["e009", "e033", "e037", "e078"]) {
    it(`${name}: открытые полотна не отрезают от гостиной места пола, куда без створок был путь`, () => {
      const { apartment, area, free, starts } = load(name);
      const hub = (apartment.rooms as { id: string }[]).find((r) => r.id === "living")?.id ?? [...starts.keys()][0]!;
      const from = starts.get(hub)!;
      const A = ROUTE_AREA(area), F = ROUTE_AREA(free);
      const xs = area.rooms.flatMap((r) => [r.x, r.x + r.w]), ys = area.rooms.flatMap((r) => [r.y, r.y + r.d]);
      let tested = 0, lost = 0, bx0 = 1e9, bx1 = -1e9, by0 = 1e9, by1 = -1e9;
      const where = new Map<string, number>();
      for (let x = Math.min(...xs) + 20; x < Math.max(...xs); x += 40) {
        for (let y = Math.min(...ys) + 20; y < Math.max(...ys); y += 40) {
          if (!canStand(A, x, y) || nearOpenLeaf(area, x, y)) continue;
          if (!reaches(F, from, { x, y }).ok) continue;   // без створок цель не достигалась — не счёт
          tested++;
          if (reaches(A, from, { x, y }).ok) continue;
          lost++;
          const rid = walkRoomAt(apartment, x, y) ?? "?"; where.set(rid, (where.get(rid) ?? 0) + 1);
          bx0 = Math.min(bx0, x); bx1 = Math.max(bx1, x); by0 = Math.min(by0, y); by1 = Math.max(by1, y);
        }
      }
      expect(tested, `${name}: точек для проверки`).toBeGreaterThan(30);
      const info = `${[...where].map(([r, n]) => `${r}:${n}`).join(" ")} bbox ${bx0},${by0}..${bx1},${by1} из ${tested}, полотен ${area.leaves?.length}/${area.openLeaves?.length}`;
      expect(lost, `${name}: точек без пути — ${info}`).toBeLessThanOrEqual(10);
    });
  }

  for (const [name, room] of Object.entries(LOCKED)) {
    it(`${name}: из «${room}» есть путь в гостиную и обратно`, () => {
      const { apartment, area, starts } = load(name);
      const hub = (apartment.rooms as { id: string }[]).find((r) => r.id === "living")?.id ?? [...starts.keys()][0]!;
      const a = starts.get(room), b = starts.get(hub);
      expect(a && b, `старты ${room} и ${hub}`).toBeTruthy();
      const there = reaches(ROUTE_AREA(area), a!, b!), back = reaches(ROUTE_AREA(area), b!, a!);
      expect(there.ok, `${room}→${hub}: не дошли на ${Math.round(there.miss)} см`).toBe(true);
      expect(back.ok, `${hub}→${room}: не дошли на ${Math.round(back.miss)} см`).toBe(true);
    });
  }

  it("e078: закуток кухни слева от полотна (670, 330) достижим из гостиной — полотно его не запирает", () => {
    const { apartment, area, free, starts } = load("e078");
    const hub = (apartment.rooms as { id: string }[]).find((r) => r.id === "living")?.id ?? [...starts.keys()][0]!;
    const from = starts.get(hub)!, to = { x: 670, y: 330 };
    expect(canStand({ ...area, bodyCm: BODY_CM }, to.x, to.y), "точка стоячая").toBe(true);
    expect(reaches(ROUTE_AREA(free), from, to).ok, "без створок цель достигается").toBe(true);
    const w = reaches(ROUTE_AREA(area), from, to);
    expect(w.ok, `со створками цель достигается (не дошли на ${Math.round(w.miss)} см)`).toBe(true);
  });

  // ОТРИЦАТЕЛЬНЫЙ КОНТРОЛЬ (приёмка 63, P1-2): те же проверки на плане, где все открытые полотна — преграды (без relaxLeaves), обязаны падать —
  // иначе тесты выше ничего не доказывают
  for (const [name, room] of Object.entries(LOCKED)) {
    it(`${name}: без relaxLeaves из «${room}» до гостиной не дойти — те же проверки падают, со снятием — проходят`, () => {
      const { apartment, area, strict, starts } = load(name);
      const hub = (apartment.rooms as { id: string }[]).find((r) => r.id === "living")?.id ?? [...starts.keys()][0]!;
      const a = starts.get(room)!, b = starts.get(hub)!;
      const okRelaxed = reaches(ROUTE_AREA(area), a, b).ok && reaches(ROUTE_AREA(area), b, a).ok;
      const okStrict = reaches(ROUTE_AREA(strict), a, b).ok && reaches(ROUTE_AREA(strict), b, a).ok;
      expect(okRelaxed, `${name} ${room}: со снятием доходим`).toBe(true);
      expect(okStrict, `${name} ${room}: без relaxLeaves цель не достигается`).toBe(false);
    });
  }

  it("e078: полотно, запиравшее кухню, снято с преград, но осталось открытым полотном 3D (старт от него отодвигается)", () => {
    const { area } = load("e078");
    expect(area.leaves!.length).toBeLessThan(area.openLeaves!.length);
  });

  it("старты 4 планов не ближе 6 см к открытому полотну", () => {
    for (const name of ["e009", "e033", "e037", "e078"]) {
      const { area, starts } = load(name);
      for (const [id, s] of starts) expect(nearOpenLeaf(area, s.x, s.y, 6), `${name} ${id}`).toBe(false);
    }
  });
});
