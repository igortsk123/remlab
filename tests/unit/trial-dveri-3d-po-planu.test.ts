import { readFileSync } from "node:fs";
import * as THREE from "three";
import { describe, expect, it } from "vitest";
import type { Room } from "@/contracts/apartment";
import type { Material } from "@/contracts/configurator";
import { openings, polyOpenings } from "@/lib/configurator/fromDemo";
import { createMaterialCtx } from "@/lib/viewer3d/materials";
import { isDoubleDoor, setDoorLeafDeg } from "@/lib/viewer3d/opening-ir";
import { buildRoom } from "@/lib/viewer3d/rooms";
import TUR_EKRAN from "@/tools/scout/rules/tur-ekran.json";

// ДВЕРИ В 3D = ДВЕРИ НА 2D-ПЛАНЕ (П1.265 п.7): сторону и петлю решает одна функция плана — `index.html:trOpeningsOf`; `trDveriKomnat`
// переносит её ответ в проёмы комнат. Тест строит настоящую 3D-комнату и сверяет, где стоит каждое полотно, с отрезком полотна на плане.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const block = html.slice(html.indexOf("// TROPEN START"), html.indexOf("// TROPEN END"));
type Pt = [number, number];
type PlanDoor = { kind: string; pts: Pt[] };
type DemoRoomGeo = Parameters<typeof openings>[0] & { w: number; d: number; poly?: Pt[] };
type Data = { room?: DemoRoomGeo; rooms_geo: Record<string, DemoRoomGeo>; trial: { panels: unknown[] } };
const L = new Function(`${block}\nreturn { trOpeningsOf, trDveriKomnat };`)() as {
  trOpeningsOf: (panel: unknown, rs: unknown[], noSwing: string) => PlanDoor[];
  trDveriKomnat: (data: Data, noSwing: string) => Data;
};

// квартира в см листа: комната «a» 400×300 в середине, соседи со всех четырёх сторон
const rect = (id: string, name: string, kind: string, x: number, y: number, w: number, d: number) => ({
  id, name, kind, bbox: { x, y, w, d }, contour: [[x, y], [x + w, y], [x + w, y + d], [x, y + d]] as Pt[], areaM2: (w * d) / 1e4,
});
const ROOMS = [
  rect("a", "Гостиная", "living", 300, 300, 400, 300),
  rect("s", "Кухня", "kitchen", 300, 0, 400, 300),
  rect("n", "Спальня", "bedroom", 300, 600, 400, 250),
  rect("w", "Ванная", "bathroom", 100, 300, 200, 300),
  rect("e", "Коридор", "hall", 700, 300, 150, 300),
];
const OPENINGS = [
  { kind: "door", c: [420, 300], widthCm: 80 },                                          // низ: стороны на листе нет — правило
  { kind: "door", c: [600, 600], widthCm: 80, swing: { n: [0, 1], h: [640, 600] } },     // верх: с листа, из комнаты «a» наружу
  { kind: "door", c: [300, 400], widthCm: 70 },                                          // слева санузел — открывается из него
  { kind: "door", c: [700, 480], widthCm: 90, swing: { n: [-1, 0], h: [700, 525] } },    // справа: с листа, внутрь, петля у дальнего конца
];
const panel = { id: "p", rooms: ROOMS, openings: OPENINGS };
const door = (wall: string, offset_cm: number, width_cm: number) => ({ kind: "door", wall, offset_cm, width_cm, swing_cm: width_cm, hinge: "left", bez_storony: true });
// проёмы комнаты «a» так, как их отдаёт сборка: петля всегда «left», стороны нет
const boxGeo = (): DemoRoomGeo => ({ w: 400, d: 300, openings: [door("south", 80, 80), door("north", 260, 80), door("west", 65, 70), door("east", 135, 90)] }) as DemoRoomGeo;
const edgeDoor = (edge: number, offset_cm: number, width_cm: number) => ({ kind: "door", edge, offset_cm, width_cm, swing_cm: width_cm, hinge: "left", bez_storony: true });
// тот же прямоугольник контуром (комнаты с кадром `poly`): ребро 0 — низ, 1 — правая, 2 — верх (идёт справа налево), 3 — левая (сверху вниз)
const polyGeo = (): DemoRoomGeo => ({
  w: 400, d: 300, openings: [], poly: [[0, 0], [400, 0], [400, 300], [0, 300]],
  poly_openings: [edgeDoor(0, 80, 80), edgeDoor(2, 60, 80), edgeDoor(3, 165, 70), edgeDoor(1, 135, 90)],
}) as unknown as DemoRoomGeo;

/** Середины полотен на плане (только двери комнаты «a»): точки двери = e1, e2, петля, конец под 90°, конец закрытого; рисуется под 30°. */
const planLeaves = (): Pt[] => L.trOpeningsOf(panel, ROOMS, "vnutr").filter((o) => o.kind === "door").map((o) => {
  const [, , H, O, F] = o.pts as [Pt, Pt, Pt, Pt, Pt], a = Math.PI / 6;
  return [0, 1].map((i) => H[i]! + (Math.cos(a) * (F[i]! - H[i]!) + Math.sin(a) * (O[i]! - H[i]!)) / 2) as Pt;
});

/** Середины полотен в 3D, см листа: комната «a» строится тем же движком, что тур. */
function leaves3d(geo: DemoRoomGeo): Pt[] {
  setDoorLeafDeg(30);
  const room = {
    id: "a", kind: "living", titleRu: "a", titleEn: "a", x: 300, y: 300, w: 400, d: 300, heightCm: 270, annexes: [],
    openings: openings(geo), ...(geo.poly ? { poly: geo.poly, polyOpenings: polyOpenings(geo) } : {}),
  } as unknown as Room;
  const mat = { id: "x", titleRu: "", titleEn: "", colorHex: "#cccccc", roughness: 0.8, metalness: 0, tileCm: [100, 100], surfaces: [] } as unknown as Material;
  const built = buildRoom(createMaterialCtx(1, false), room, mat, mat);
  const group = (built as unknown as { group: THREE.Group }).group;
  group.updateMatrixWorld(true);
  const out: Pt[] = [];
  group.traverse((o) => {
    if (o.userData.part !== "leaf") return;
    const p = o.getWorldPosition(new THREE.Vector3());
    const [dx, dy] = geo.poly ? [room.x, room.y] : [0, 0];   // комнату по контуру движок строит от её угла, сдвиг даёт вьюер
    out.push([p.x * 100 + dx, p.z * 100 + dy]);
  });
  setDoorLeafDeg(null);
  return out;
}
const far = (plan: Pt[], got: Pt[]) => plan.filter((p) => !got.some((g) => Math.hypot(g[0] - p[0], g[1] - p[1]) <= 8));
const data = (geo: DemoRoomGeo): Data => ({ room: structuredClone(geo), rooms_geo: { a: geo }, trial: { panels: [panel] } });

describe.each([["стены коробки", boxGeo], ["рёбра контура", polyGeo]])("двери 3D = план: %s", (_, make) => {
  const plan = planLeaves();

  it("каждое полотно стоит там же, где на плане: сторона и петля", () => {
    expect(plan).toHaveLength(4);
    const out = L.trDveriKomnat(data(make()), "vnutr");
    expect(leaves3d(out.rooms_geo.a!)).toHaveLength(4);
    expect(far(plan, leaves3d(out.rooms_geo.a!))).toEqual([]);
  });

  it("без переноса двери расходятся с планом — проверка не пустая", () => {
    expect(far(plan, leaves3d(make())).length).toBeGreaterThan(0);
  });

  it("вторая копия гостиной (`room`) получает то же, исходные данные не меняются", () => {
    const d = data(make()), before = JSON.stringify(d);
    const out = L.trDveriKomnat(d, "vnutr");
    expect(out.room).toBe(out.rooms_geo.a);
    expect(JSON.stringify(d)).toBe(before);
  });
});

describe("двустворчатая наружу", () => {
  const two = { kind: "door", wall: "north", offset_cm: 10, width_cm: 140, swing_cm: 70, into: false };

  it("остаётся двумя створками и не занимает место в комнате", () => {
    const [box] = openings({ openings: [two] } as unknown as DemoRoomGeo);
    const [edge] = polyOpenings({ poly: [[0, 0], [400, 0], [400, 300]], poly_openings: [{ ...two, edge: 0 }] } as unknown as DemoRoomGeo);
    for (const o of [box!, edge!]) {
      expect(o.swingCm).toBe(0);
      expect(isDoubleDoor(o)).toBe(true);
    }
  });

  it("одностворчатая наружу — одна створка", () => {
    const [one] = openings({ openings: [{ ...two, width_cm: 80, swing_cm: 80 }] } as unknown as DemoRoomGeo);
    expect(one!.swingCm).toBe(0);
    expect(isDoubleDoor(one!)).toBe(false);
  });
});

describe("страница: одно правило и выключатель", () => {
  it("включено в `tur-ekran.json`, и все 3D получают двери плана", () => {
    expect(TUR_EKRAN.dveri_kak_na_plane).toBe(true);
    for (const call of html.match(/create(Demo|Flat)Scene\(cv2?,\{[^,]*,/g) ?? []) expect(call).toMatch(/trRoom3d\(room\)|trData3d\(\)/);
    expect(html.match(/create(Demo|Flat)Scene\(cv2?,/g)).toHaveLength(4);
  });

  it("выключено или не проба — данные как есть", () => {
    const src = html.split("\n").find((l) => l.startsWith("function trData3d("))!;
    const make = (trial: boolean, on?: boolean) => new Function("window", "D", "TRIAL", "trDveriKomnat", `${src}\nreturn trData3d();`)(
      { __TOUR_EKRAN: on === undefined ? {} : { dveri_kak_na_plane: on } }, "как есть", () => trial, () => "по плану") as string;
    expect(make(true)).toBe("по плану");
    expect(make(true, false)).toBe("как есть");
    expect(make(false, true)).toBe("как есть");
  });
});
