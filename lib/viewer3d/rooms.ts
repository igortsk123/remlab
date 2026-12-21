// Коробка комнаты: пол, стены с проёмами, потолок.
//
// ЕДИНИЦЫ: данные — сантиметры, сцена — метры (делим на 100).
// ОСИ: план x → сцена X, план y (вглубь) → сцена Z, вверх → Y. Это ровно то отображение,
// на котором работает серверный рендер (`tools/scout/scene_mesh.py`), поэтому 3D и фото
// показывают одну и ту же комнату.
//
// Стены — ОДНОСТОРОННИЕ плоскости, повёрнутые внутрь комнаты, и вдвинуты на 1 см. Так две
// соседние комнаты не дерутся за одни и те же пиксели (общая стена рисуется дважды, но
// каждая половина видна только из своей комнаты) — и не нужен CSG ради дверных проёмов.

import * as THREE from "three";

import type { Opening, Room, WallSide } from "@/contracts/apartment";
import type { Material } from "@/contracts/configurator";
import { type MaterialCtx, tiled } from "@/lib/viewer3d/materials";
import { CEILING_EMISSIVE, finishPassport } from "@/lib/viewer3d/finish-passport";
import { floorShadeMaterial, jointStrips, SHADE_LIFT_CM } from "@/lib/viewer3d/joints";
import { roomCurtains } from "@/lib/configurator/curtains";
import { ceilingLampIR, wallFixturesIR } from "@/lib/viewer3d/fixtures-ir";
import { buildOpenings, meshesFromBoxes, SKIRT_U_CM, viewDepthSpan } from "@/lib/viewer3d/openings";
import { openingIR, wallRects } from "@/lib/viewer3d/opening-ir";
import { buildOutdoor, outdoorRects, touchesOutdoor, type Rect } from "@/lib/viewer3d/outdoor";
import { buildEdgeOpenwork, hasRoof, isOpenwork, parapetOf } from "@/lib/viewer3d/outdoor-edges";
import { edgeFrames, polyBounds, viewBlockedSpans } from "@/lib/viewer3d/poly-geometry";

const CM = 0.01;
const INSET_CM = 1;
/** На сколько поверхность стены вдвинута в комнату (см. шапку) — от неё отсчитывают шторы (`window-light.ts:buildCurtains`). */
export const WALL_INSET_CM = INSET_CM;

// куски стены вокруг проёмов считает общий модуль без three.js — его же зовёт ночная сборка (`tools/flat3d/opening-ir.mjs`)
export { wallRects } from "@/lib/viewer3d/opening-ir";

interface WallFrame {
  /** Точка начала стены (u=0) в координатах квартиры, см. */
  ox: number;
  oy: number;
  /** Направление роста u. */
  dx: number;
  dy: number;
  /** Поворот плоскости вокруг Y, чтобы лицо смотрело внутрь комнаты. */
  rotY: number;
  lengthCm: number;
}

function frameOf(room: Room, side: WallSide): WallFrame {
  const inset = INSET_CM;
  switch (side) {
    case "south":
      return { ox: room.x, oy: room.y + inset, dx: 1, dy: 0, rotY: 0, lengthCm: room.w };
    case "north":
      return { ox: room.x + room.w, oy: room.y + room.d - inset, dx: -1, dy: 0, rotY: Math.PI, lengthCm: room.w };
    case "west":
      return { ox: room.x + inset, oy: room.y + room.d, dx: 0, dy: -1, rotY: Math.PI / 2, lengthCm: room.d };
    case "east":
      return { ox: room.x + room.w - inset, oy: room.y, dx: 0, dy: 1, rotY: -Math.PI / 2, lengthCm: room.d };
  }
}

/** Проёмы стены в координатах «вдоль стены от её начала». */
function openingsOnSide(room: Room, side: WallSide): Opening[] {
  const list = room.openings.filter((o) => o.wall === side);
  if (side === "north" || side === "west") {
    // у этих стен u растёт в обратную сторону от того, как задан offset (запад→восток /
    // юг→север), поэтому зеркалим отступ относительно длины стены
    const len = side === "north" ? room.w : room.d;
    // петли по данным — у начала отступа (`hinge` left, как у расстановщика); после зеркала это другой конец
    return list.map((o) => ({ ...o, offsetCm: len - o.offsetCm - o.widthCm, hinge: o.hinge === "right" ? "left" : "right" }));
  }
  return list;
}

/**
 * УГЛОВЫЕ СТОЙКИ У СТЫКА ЧАСТЕЙ КОМНАТЫ (T-20261112-51/2, владелец TG 855: светлые щели на стыке стен «Этажей»). Ядро и пристройка —
 * отдельные коробки, стены каждой вдвинуты в неё на `INSET_CM` (см. шапку). На вогнутом углу, где стык (`junction`) кончается посреди
 * стены, стена этой коробки обрывается у края выреза, а стена соседней части стоит на `INSET_CM` дальше, внутри соседа, — между ними
 * просвет `INSET_CM`×`INSET_CM` на всю высоту, в нём видны небо и земля (`buildSurroundings`). Стойка закрывает ровно этот квадрат:
 * вдоль стены — от края выреза на `INSET_CM` внутрь выреза (там стоит стена соседа), поперёк — от линии стены до вдвинутой плоскости.
 * Край выреза на конце стены — угол выпуклый или стены на одной линии, просвета нет. Возвращает отрезки `[u0, u1]` вдоль стены.
 */
export function cornerPosts(lengthCm: number, wallOpenings: Opening[]): [number, number][] {
  const eps = 0.5;
  const out: [number, number][] = [];
  for (const o of wallOpenings) {
    // открытый проход (`open`, T-51/2) — тот же вырез без наличника; стойку у края кладёт и комната, и кусок прохода за ним
    if (o.kind !== "opening" || !(o.junction || o.open)) continue;
    const u0 = o.offsetCm;
    const u1 = o.offsetCm + o.widthCm;
    if (u0 > eps) out.push([u0, Math.min(u0 + INSET_CM, u1)]);
    if (u1 < lengthCm - eps) out.push([Math.max(u1 - INSET_CM, u0), u1]);
  }
  return out;
}

function cornerPost(ctx: MaterialCtx, wallMat: Material, room: Room, side: WallSide, f: WallFrame, [u0, u1]: [number, number]): THREE.Mesh {
  const w = u1 - u0;
  const mat = tiled(ctx, wallMat, w, room.heightCm);
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(w * CM, room.heightCm * CM, INSET_CM * CM), mat);
  // оси стены (как столярка): X вдоль стены от её начала, Z — внутрь комнаты; стойка — между линией стены (Z = −INSET) и плоскостью (Z = 0)
  const holder = new THREE.Group();
  holder.position.set(f.ox * CM, 0, f.oy * CM);
  holder.rotation.y = f.rotY;
  mesh.position.set(((u0 + u1) / 2) * CM, (room.heightCm / 2) * CM, (-INSET_CM / 2) * CM);
  mesh.receiveShadow = true;
  holder.add(mesh);
  holder.updateMatrixWorld(true);
  // наружу — один меш в координатах квартиры (как куски стены), имя для проверок
  const world = mesh.clone();
  world.applyMatrix4(holder.matrix);
  world.name = `corner:${room.id}:${side}`;
  return world;
}

export interface RoomVisual {
  group: THREE.Group;
  /** Плоскость пола самой комнаты (прямоугольник-ядро). */
  floor: THREE.Mesh;
  /** Все полы, по которым ходит «point-and-go» и считается попадание курсора: комната и её пристройки (T-20261112-36). */
  floors: THREE.Mesh[];
}

/** Коробки комнаты в координатах квартиры: ядро и все пристройки, кроме балконов (`outdoor` — не коробка, под открытым небом). */
export const boxesOf = (room: Pick<Room, "x" | "y" | "w" | "d" | "annexes">): Rect[] => [
  { x: room.x, y: room.y, w: room.w, d: room.d },
  ...(room.annexes ?? []).filter((a) => !a.outdoor).map((a) => ({ x: room.x + a.x, y: room.y + a.y, w: a.w, d: a.d })),
];

const rectContour = (x: number, y: number, w: number, d: number): [number, number][] => [[x, y], [x + w, y], [x + w, y + d], [x, y + d]];

/**
 * КОНТУРЫ ОСТАЛЬНЫХ КОМНАТ КВАРТИРЫ (координаты квартиры, пристройки и балконы тоже) — в них вид за окном этой комнаты не заходит (T-20261209-a2-noch):
 * кайма тянется вдоль стены на `SKIRT_U_CM` в обе стороны, и у окна на общей стене (или рядом с уступом дома) «картинка улицы» вставала поперёк
 * соседней комнаты — камера «Прогулки» в гостиной e053 видела двор вместо комнаты.
 */
export const contoursBesides = (rooms: readonly Pick<Room, "id" | "x" | "y" | "w" | "d" | "poly" | "annexes">[], selfId: string): [number, number][][] =>
  rooms.filter((r) => r.id !== selfId).flatMap((r) => [
    r.poly && r.poly.length >= 3 ? (r.poly as [number, number][]) : rectContour(r.x, r.y, r.w, r.d),
    ...(r.annexes ?? []).map((a) => rectContour(r.x + a.x, r.y + a.y, a.w, a.d)),
  ]);

/**
 * ВИД ЗА ОКНОМ НЕ ЗАХОДИТ В СОСЕДНЮЮ КОРОБКУ (T-try-okno-p1, владелец TG 2317/2322). Плоскость вида и кайма (`openings.ts`) стоят за стеной
 * на глубине `viewDepthSpan` и тянутся вдоль неё на метры; если за стеной этой коробки стоит другая коробка той же комнаты (пристройка-закуток
 * за стеной ядра или ядро за стеной пристройки), «картинка улицы» встаёт внутри неё и закрывает окно в её стене. Здесь — отрезки вдоль стены
 * `[от, до]` (в осях проёмов стены, как `openingsOnSide`), где на этой глубине стоит любая из `boxes`. Одно правило для любых коробок.
 */
function blockedAlong(f: WallFrame, side: WallSide, boxes: Rect[], openingsCount: number): [number, number][] {
  const [dLo, dHi] = viewDepthSpan(openingsCount);
  const out: [number, number][] = [];
  for (const b of boxes) {
    // глубина (наружу от линии стены) — по оси, перпендикулярной стене; вдоль стены — по оси стены
    let deep0: number, deep1: number;
    switch (side) {
      case "north": [deep0, deep1] = [b.y - f.oy, b.y + b.d - f.oy]; break;
      case "south": [deep0, deep1] = [f.oy - (b.y + b.d), f.oy - b.y]; break;
      case "west": [deep0, deep1] = [f.ox - (b.x + b.w), f.ox - b.x]; break;
      case "east": [deep0, deep1] = [b.x - f.ox, b.x + b.w - f.ox]; break;
    }
    if (!(deep0 < dHi && deep1 > dLo)) continue;
    const a0 = f.dx !== 0 ? (b.x - f.ox) * f.dx : (b.y - f.oy) * f.dy;
    const a1 = f.dx !== 0 ? (b.x + b.w - f.ox) * f.dx : (b.y + b.d - f.oy) * f.dy;
    out.push([Math.min(a0, a1), Math.max(a0, a1)]);
  }
  return out;
}

/** Столярка проёмов одной стены, уже поставленная на место в квартире. Отдельно — чтобы тест сверял её с серверным кадром
 *  (`tests/unit/opening-ir.test.ts`, эталон `tools/assets/opening_golden.py`) без материалов стен. */
export function joineryOf(
  room: Room,
  side: WallSide,
  opts: { entranceWall?: string; doorsClosed?: boolean; outdoors?: Rect[]; boxes?: Rect[]; others?: [number, number][][] } = {},
): THREE.Group | null {
  const wallOpenings = openingsOnSide(room, side);
  if (wallOpenings.length === 0) return null;
  const f = frameOf(room, side);
  // вид за окном не заходит ни в какую коробку комнаты (ядро + пристройки); у пристройки своих `annexes` нет — коробки приходят от ядра
  const blocked = blockedAlong(f, side, opts.boxes ?? boxesOf(room), wallOpenings.length);
  // и ни в какую другую комнату квартиры (`contoursBesides`)
  if (opts.others?.length) {
    const [dLo, dHi] = viewDepthSpan(wallOpenings.length);
    blocked.push(...viewBlockedSpans([], f, [dLo, (dLo + dHi) / 2, dHi], -SKIRT_U_CM, f.lengthCm + SKIRT_U_CM, 1, opts.others));
  }
  const joinery = buildOpenings(wallOpenings, side, {
    heightCm: room.heightCm,
    entranceWall: opts.entranceWall,
    doorsClosed: opts.doorsClosed,
    windowView: room.windowView,
    lengthCm: f.lengthCm,
    noView: touchesOutdoor(room, side, opts.outdoors ?? outdoorRects(room)),   // за стеной балкон — сквозь окно и дверь видна сцена, не картинка (T-20261111-20/2)
    blocked,
  });
  joinery.position.set(f.ox * CM, 0, f.oy * CM);
  joinery.rotation.y = f.rotY;
  joinery.name = `joinery:${room.id}:${side}`;
  return joinery;
}

export function buildRoom(
  ctx: MaterialCtx,
  room: Room,
  floorMat: Material,
  wallMat: Material,
  opts: {
    ceiling?: boolean; lamp?: boolean; entranceWall?: string; doorsClosed?: boolean; accent?: { side: WallSide; material: Material };
    /** Балконы комнаты (координаты квартиры) — для пристройки, у которой своих `annexes` нет; не задано — из `room.annexes`. */
    outdoors?: Rect[];
    /** Коробки комнаты (ядро + пристройки без балконов, координаты квартиры) — для пристройки; не задано — из `room` (`boxesOf`). */
    boxes?: Rect[];
    /** Контуры остальных комнат квартиры (`contoursBesides`) — вид за окном в них не заходит; не задано — одна комната, как раньше. */
    others?: [number, number][][];
  } = {},
): RoomVisual {
  // КОСЫЕ СТЕНЫ (А2): контур по рёбрам, не коробка; прямая комната идёт прежним путём ниже, побайтно
  if (room.poly && room.poly.length >= 3) return buildPolyRoom(ctx, room, floorMat, wallMat, opts);
  const group = new THREE.Group();
  group.name = `room:${room.id}`;
  const fp = finishPassport(room.finish); // паспорт отделки: потолок и плинтус (стены и пол — материалами каталога)

  const floorGeo = new THREE.PlaneGeometry(room.w * CM, room.d * CM);
  const floor = new THREE.Mesh(floorGeo, tiled(ctx, floorMat, room.w, room.d));
  floor.rotation.x = -Math.PI / 2;
  floor.position.set((room.x + room.w / 2) * CM, 0, (room.y + room.d / 2) * CM);
  floor.name = `floor:${room.id}`;
  floor.receiveShadow = true;
  group.add(floor);

  const curtains = roomCurtains(room);
  for (const side of ["south", "north", "west", "east"] as WallSide[]) {
    const f = frameOf(room, side);
    const wallOpenings = openingsOnSide(room, side);

    // СТОЛЯРКА ПРОЁМОВ (рама, стекло, подоконник, полотно) строится в локальных осях стены:
    // группа стоит в начале стены, её X идёт вдоль стены, Z — внутрь комнаты. Это ровно та же
    // система, в которой заданы `offsetCm`, поэтому размеры пишутся как на чертеже.
    const joinery = joineryOf(room, side, opts);
    if (joinery) group.add(joinery);

    const rects = wallRects(f.lengthCm, room.heightCm, wallOpenings);
    // мягкая тень у стыков пол/потолок/угол — в осях стены, как столярка (`joints.ts`, demo-04 п.4)
    const joints = jointStrips(f.lengthCm, room.heightCm, rects);
    joints.position.set(f.ox * CM, 0, f.oy * CM);
    joints.rotation.y = f.rotY;
    joints.name = `joints:${room.id}:${side}`;
    group.add(joints);
    // плинтус по кускам стены и карниз над окнами — то же описание получает серверный кадр (`fixtures-ir.ts`, demo-04 п.6)
    // штанга — под шторы (`curtains.ts:roomCurtains`, оси отступа; у north/west зеркалим, как сами проёмы — `openingsOnSide`)
    const spans = curtains.filter((_, i) => room.openings[i]!.wall === side);
    const mirror = side === "north" || side === "west";
    const wins = wallOpenings.flatMap((o, i) => {
      const s = spans[i];
      if (!s) return [];
      const rod = mirror ? { u0: f.lengthCm - s.rod.u1, u1: f.lengthCm - s.rod.u0 } : s.rod;
      return [{ ...openingIR(o, { wallHeightCm: room.heightCm }).cut, rod }];
    });
    const fixtures = meshesFromBoxes(wallFixturesIR(rects, wins, room.heightCm), { skirting: fp.skirting.colorHex });
    fixtures.position.set(f.ox * CM, 0, f.oy * CM);
    fixtures.rotation.y = f.rotY;
    fixtures.name = `fixtures:${room.id}:${side}`;
    group.add(fixtures);
    for (const r of rects) {
      const wCm = r.u1 - r.u0;
      const hCm = r.v1 - r.v0;
      const geo = new THREE.PlaneGeometry(wCm * CM, hCm * CM);
      // акцентная стена (demo-07) — своим материалом, остальные — базовым
      const mat = tiled(ctx, opts.accent?.side === side ? opts.accent.material : wallMat, wCm, hCm, 0, [r.u0, r.v0]);
      mat.side = THREE.FrontSide;
      const mesh = new THREE.Mesh(geo, mat);
      const uMid = r.u0 + wCm / 2;
      mesh.position.set(
        (f.ox + f.dx * uMid) * CM,
        (r.v0 + hCm / 2) * CM,
        (f.oy + f.dy * uMid) * CM,
      );
      mesh.rotation.y = f.rotY;
      mesh.name = `wall:${room.id}:${side}`;
      mesh.receiveShadow = true;
      group.add(mesh);
    }
    for (const p of cornerPosts(f.lengthCm, wallOpenings)) group.add(cornerPost(ctx, wallMat, room, side, f, p));
  }

  if (opts.ceiling !== false) {
    const ceil = new THREE.Mesh(
      new THREE.PlaneGeometry(room.w * CM, room.d * CM),
      // потолок светится отражённым светом: верхний источник до него не достаёт, а нижняя часть общего света серая —
      // без собственного свечения он выходил тёмно-серым (прогон d8 14.10, demo-04 п.4)
      new THREE.MeshStandardMaterial({ color: fp.ceiling.colorHex, roughness: 1, emissive: fp.ceiling.colorHex, emissiveIntensity: CEILING_EMISSIVE }),
    );
    ceil.rotation.x = Math.PI / 2;
    ceil.position.set((room.x + room.w / 2) * CM, room.heightCm * CM, (room.y + room.d / 2) * CM);
    ceil.name = `ceiling:${room.id}`;
    group.add(ceil);
    if (opts.lamp !== false) {
      const lamp = meshesFromBoxes(ceilingLampIR(room.w, room.d, room.heightCm));
      lamp.position.set(room.x * CM, 0, room.y * CM);
      lamp.name = `ceiling:${room.id}:lamp`;   // имя с «ceiling:» — прячется вместе с потолком в виде сверху
      group.add(lamp);
    }
  }

  // ПРИСТРОЙКИ (T-20261111-08, владелец TG 1006): остаток контура за порталом-стыком — своя коробка той же отделки (пол, стены,
  // потолок без люстры), его двери закрыты (ведут в соседние комнаты, которых в сцене нет). Без неё за порталом была улица.
  // Пол пристройки — тоже пол прогулки (`floors`, T-20261112-36: в закуток можно пройти; зона — `walk.ts:walkRooms`)
  // Балкон (`outdoor`, T-20261111-20/2) — не коробка: плита с ограждением под открытым небом (`outdoor.ts`)
  const floors: THREE.Mesh[] = [floor];
  (room.annexes ?? []).forEach((a, i) => {
    if (a.outdoor) {
      group.add(buildOutdoor(room, a, i));
      return;
    }
    const sub: Room = { ...room, id: `${room.id}~${i}`, x: room.x + a.x, y: room.y + a.y, w: a.w, d: a.d, openings: a.openings };
    delete sub.annexes;
    delete sub.poly;
    delete sub.polyOpenings;
    const box = buildRoom(ctx, sub, floorMat, wallMat, { ceiling: opts.ceiling !== false, doorsClosed: true, lamp: false, outdoors: outdoorRects(room), boxes: boxesOf(room), others: opts.others });
    group.add(box.group);
    floors.push(...box.floors);
  });

  return { group, floor, floors };
}

/** Плоская многоугольная плоскость (пол/потолок комнаты с косыми стенами) на высоте `yCm`; `up` — куда смотрит лицо; UV — как у `PlaneGeometry` ядра. */
function polyPlane(poly: readonly [number, number][], yCm: number, up: boolean): THREE.BufferGeometry {
  const [x0, y0, x1, y1] = polyBounds(poly);
  const W = Math.max(1, x1 - x0), D = Math.max(1, y1 - y0);
  const tris = THREE.ShapeUtils.triangulateShape(poly.map((p) => new THREE.Vector2(p[0], p[1])), []);
  const pos: number[] = [], uv: number[] = [];
  for (const t of tris) {
    const [a, b, c] = t.map((i) => poly[i]!) as [[number, number], [number, number], [number, number]];
    // лицом вверх — обход против часовой при взгляде сверху (x вправо, z к зрителю: площадь в (x, z) отрицательна)
    const area = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]);
    const tri = (area > 0) === up ? [a, c, b] : [a, b, c];
    for (const p of tri) {
      pos.push(p[0] * CM, yCm * CM, p[1] * CM);
      uv.push((p[0] - x0) / W, 1 - (p[1] - y0) / D);
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2));
  g.computeVertexNormals();
  return g;
}

/**
 * КОМНАТА С КОСЫМИ СТЕНАМИ (А2, план try-kosye-steny-3d-01): пол и потолок — по контуру `room.poly`, стена на каждое его ребро тем же
 * способом, что у коробки (куски вокруг проёмов, столярка, плинтус, тень в стыках), но в осях ребра; проёмы — `room.polyOpenings`
 * (номер ребра + отступ вдоль него). `x, y, w, d` — ядро (мебель, решатель, лампа) — остаётся внутри контура. Шторы и штанги на косых
 * окнах пока не строятся (их читает `curtains.ts` по `room.openings`) — осознанное ограничение А2.
 */
function buildPolyRoom(ctx: MaterialCtx, room: Room, floorMat: Material, wallMat: Material, opts: Parameters<typeof buildRoom>[4] = {}): RoomVisual {
  const poly = room.poly as [number, number][];
  const group = new THREE.Group();
  group.name = `room:${room.id}`;
  const fp = finishPassport(room.finish);
  const [bx0, by0, bx1, by1] = polyBounds(poly);

  const floor = new THREE.Mesh(polyPlane(poly, 0, true), tiled(ctx, floorMat, bx1 - bx0, by1 - by0));
  floor.name = `floor:${room.id}`;
  floor.receiveShadow = true;
  group.add(floor);

  const floorSegs: [number, number, number, number][] = [], ceilSegs: [number, number, number, number][] = [];
  edgeFrames(poly, INSET_CM).forEach((fr, i) => {
    if (!fr || fr.lengthCm < 1) return;
    const side = `edge${i}`;
    // Z82: балкон по схеме владельца — ребро-ограждение без стены, ребро-стекло — парапет и стекло выше; стена дома и комнаты без схемы — как были
    const ek = room.polyEdges?.[i];
    const openwork = ek && ek.kind !== "wall" ? ek : undefined;
    const wallH = openwork?.kind === "glass" ? parapetOf(openwork) : room.heightCm;
    const wallOpenings: Opening[] = openwork ? [] : (room.polyOpenings ?? []).filter((o) => o.edge === i)
      .map((o) => ({ ...o, offsetCm: o.offsetCm + fr.shiftCm }));
    if (openwork) group.add(buildEdgeOpenwork(room, fr, openwork, i));
    // плоскость вида и кайма за окном не заходят туда, где «за стеной» — сама комната (вогнутая вершина контура)
    // толщина этой стены (А3, `polyWallCm`): откосы проёмов глубиной в стену, плоскость вида — за ней (ниже и глубина проверки «за стеной — комната»)
    const wallCm = room.polyWallCm?.[i] ?? 0;
    const [dLo, dHi] = viewDepthSpan(wallOpenings.length, wallCm);
    const blocked = wallOpenings.length === 0 ? [] : viewBlockedSpans(poly, fr, [dLo, (dLo + dHi) / 2, dHi], -SKIRT_U_CM, fr.lengthCm + SKIRT_U_CM, 1, opts.others);
    const joinery = wallOpenings.length === 0 ? null : buildOpenings(wallOpenings, side, {
      heightCm: room.heightCm, entranceWall: opts.entranceWall, doorsClosed: opts.doorsClosed, windowView: room.windowView,
      lengthCm: fr.lengthCm, noView: false, blocked, wallCm,
    });
    if (joinery) {
      joinery.position.set(fr.ox * CM, 0, fr.oy * CM);
      joinery.rotation.y = fr.rotY;
      joinery.name = `joinery:${room.id}:${side}`;
      group.add(joinery);
    }
    const rects = openwork?.kind === "rail" ? [] : wallRects(fr.lengthCm, wallH, wallOpenings);
    // тень стыка на полу и потолке — одним полем по расстоянию до кусков стены (ниже), не прямоугольными полосами: в вершинах контура они расходились клином
    const joints = jointStrips(fr.lengthCm, wallH, rects, { horizontal: false });
    joints.position.set(fr.ox * CM, 0, fr.oy * CM);
    joints.rotation.y = fr.rotY;
    joints.name = `joints:${room.id}:${side}`;
    group.add(joints);
    for (const r of rects) {
      const seg: [number, number, number, number] = [fr.ox + fr.dx * r.u0, fr.oy + fr.dy * r.u0, fr.ox + fr.dx * r.u1, fr.oy + fr.dy * r.u1];
      if (r.v0 <= 0) floorSegs.push(seg);
      if (r.v1 >= room.heightCm) ceilSegs.push(seg);
    }
    const wins = wallOpenings.flatMap((o) => (o.kind === "window" || o.kind === "balcony")
      ? [{ ...openingIR(o, { wallHeightCm: room.heightCm }).cut, rod: { u0: o.offsetCm, u1: o.offsetCm + o.widthCm } }] : []);
    const fixtures = meshesFromBoxes(wallFixturesIR(rects, wins, wallH), { skirting: fp.skirting.colorHex });
    fixtures.position.set(fr.ox * CM, 0, fr.oy * CM);
    fixtures.rotation.y = fr.rotY;
    fixtures.name = `fixtures:${room.id}:${side}`;
    group.add(fixtures);
    for (const r of rects) {
      const wCm = r.u1 - r.u0, hCm = r.v1 - r.v0;
      const mat = tiled(ctx, wallMat, wCm, hCm, 0, [r.u0, r.v0]);
      mat.side = THREE.FrontSide;
      const mesh = new THREE.Mesh(new THREE.PlaneGeometry(wCm * CM, hCm * CM), mat);
      const uMid = r.u0 + wCm / 2;
      mesh.position.set((fr.ox + fr.dx * uMid) * CM, (r.v0 + hCm / 2) * CM, (fr.oy + fr.dy * uMid) * CM);
      mesh.rotation.y = fr.rotY;
      mesh.name = `wall:${room.id}:${side}`;
      mesh.receiveShadow = true;
      group.add(mesh);
    }
  });

  // Z82: открытый балкон — без потолка и люстры (небо); остеклённый — плита сверху (`hasRoof`); комната без схемы рёбер — как была
  const openAir = isOpenwork(room.polyEdges);
  const withCeiling = opts.ceiling !== false && (!openAir || hasRoof(room.polyEdges));
  const shade = (segs: [number, number, number, number][], yCm: number, up: boolean, name: string) => {
    const mat = floorShadeMaterial([bx0, by0, bx1, by1], segs);
    if (!mat) return;
    const m = new THREE.Mesh(polyPlane(poly, yCm + (up ? SHADE_LIFT_CM : -SHADE_LIFT_CM), up), mat);
    m.renderOrder = 1;
    m.name = name;
    group.add(m);
  };
  shade(floorSegs, 0, true, `joint-floor:${room.id}`);
  if (withCeiling) shade(ceilSegs, room.heightCm, false, `joint-ceiling:${room.id}`);

  if (withCeiling) {
    const ceil = new THREE.Mesh(
      polyPlane(poly, room.heightCm, false),
      new THREE.MeshStandardMaterial({ color: fp.ceiling.colorHex, roughness: 1, emissive: fp.ceiling.colorHex, emissiveIntensity: CEILING_EMISSIVE }),
    );
    ceil.name = `ceiling:${room.id}`;
    group.add(ceil);
    if (opts.lamp !== false && !openAir) {
      const lamp = meshesFromBoxes(ceilingLampIR(room.w, room.d, room.heightCm));
      lamp.position.set(room.x * CM, 0, room.y * CM);
      lamp.name = `ceiling:${room.id}:lamp`;
      group.add(lamp);
    }
  }
  // балконы за наружной стеной (на границе контура — их оставляет сборщик `with_poly`); прочих пристроек у такой комнаты нет
  (room.annexes ?? []).forEach((a, i) => { if (a.outdoor) group.add(buildOutdoor(room, a, i)); });
  return { group, floor, floors: [floor] };
}

/**
 * Что видно за окнами. Плоская синяя заливка читалась как «дырка» (владелец 29.09), поэтому
 * вокруг дома стоит сфера с панорамой: небо, город в дымке, деревья, земля
 * (`tools/assets/material_pipeline.py outside`). Панорама — 27 КБ, грузится один раз.
 */
export function buildSurroundings(rooms: Room[], panoramaUrl = "/flat3d/env/outside.webp"): THREE.Group {
  const g = new THREE.Group();
  const minX = Math.min(...rooms.map((r) => r.x));
  const maxX = Math.max(...rooms.map((r) => r.x + r.w));
  const minY = Math.min(...rooms.map((r) => r.y));
  const maxY = Math.max(...rooms.map((r) => r.y + r.d));
  const cx = ((minX + maxX) / 2) * CM;
  const cz = ((minY + maxY) / 2) * CM;
  const size = Math.max(maxX - minX, maxY - minY) * CM * 6;

  const ground = new THREE.Mesh(
    new THREE.PlaneGeometry(size, size),
    new THREE.MeshStandardMaterial({ color: 0x7e8a6c, roughness: 1 }),
  );
  ground.rotation.x = -Math.PI / 2;
  ground.position.set(cx, -0.04, cz);
  g.add(ground);

  const skyMat = new THREE.MeshBasicMaterial({ color: 0xc9dae8, side: THREE.BackSide, fog: false });
  const sky = new THREE.Mesh(new THREE.SphereGeometry(size / 2, 40, 24), skyMat);
  // горизонт панорамы приходится на середину картинки, поэтому сферу поднимаем на уровень
  // глаз: иначе город оказывается «под ногами»
  sky.position.set(cx, 1.6, cz);
  g.add(sky);

  const tex = new THREE.TextureLoader().load(
    panoramaUrl,
    () => {
      skyMat.map = tex;
      skyMat.color.set(0xffffff);
      skyMat.needsUpdate = true;
    },
    undefined,
    () => {
      /* панорамы нет — остаётся ровный светлый цвет, сцена не ломается */
    },
  );
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.wrapS = THREE.RepeatWrapping;
  return g;
}
