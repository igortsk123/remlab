// Окна и двери: рама, стекло, подоконник, откосы, дверное полотно с наличником.
//
// ЗАЧЕМ ОТДЕЛЬНО: до этого проём был просто дыркой в стене — окно читалось как синий
// прямоугольник, дверь как пустой вырез (владелец 29.09: «вставь вид из окон и окна нормально
// чтоб было; двери и окна визуально должны выглядеть стандартно но хорошо»).
//
// СИСТЕМА КООРДИНАТ: всё строится в ЛОКАЛЬНЫХ осях стены — группа ставится в начало стены и
// поворачивается так, что локальный X идёт вдоль стены (как отступ `offsetCm`), Y — вверх,
// Z — ВНУТРЬ комнаты. Поэтому здесь нет ни одной тригонометрии: размеры пишутся как на чертеже.

import * as THREE from "three";

import type { Opening } from "@/contracts/apartment";
import { getDoorLeafDeg, leafRotYDeg, openingIR, revealTunnelBoxes, viewRooms, VIEW_BACK_CM, type IrBackdrop, type OpeningIR, type OpeningMaterial } from "@/lib/viewer3d/opening-ir";
import { WINDOW_VIEWS, windowView } from "@/lib/viewer3d/window-views";

const CM = 0.01;

const WHITE_FRAME = new THREE.MeshStandardMaterial({ color: 0xf4f3f0, roughness: 0.55 });
const REVEAL = new THREE.MeshStandardMaterial({ color: 0xeceae5, roughness: 0.9 });
// Стекло: почти прозрачное. При opacity 0.22 окно читалось белой панелью и закрывало вид
// (кадр 29.09) — стекло должно показывать улицу, а не заменять её.
const GLASS = new THREE.MeshPhysicalMaterial({
  color: 0xeaf2f6,
  roughness: 0.04,
  metalness: 0,
  transparent: true,
  opacity: 0.07,
  depthWrite: false,
  side: THREE.DoubleSide,
});
const DOOR_LEAF = new THREE.MeshStandardMaterial({ color: 0xf2f0ec, roughness: 0.6 });
const DOOR_PANEL = new THREE.MeshStandardMaterial({ color: 0xe8e5e0, roughness: 0.65 });
// РУЧКА — МАТОВЫЙ МЕТАЛЛ (T-20261112-35, «ручки — чёрные бруски»): при metalness 0.85 маленькая деталь отражала тёмные части
// карты окружения и на кадре была чёрной. Сатиновый никель: светлый, мягкий блик, читается на белом полотне.
const HANDLE = new THREE.MeshStandardMaterial({ color: 0xc8cacd, roughness: 0.42, metalness: 0.45 });
// шов полотна в коробке и притвор между створками — тень в зазоре 3–4 мм
const DOOR_GAP = new THREE.MeshStandardMaterial({ color: 0x6b6761, roughness: 0.9 });

function box(
  w: number,
  h: number,
  d: number,
  x: number,
  y: number,
  z: number,
  material: THREE.Material,
): THREE.Mesh {
  const m = new THREE.Mesh(new THREE.BoxGeometry(w * CM, h * CM, d * CM), material);
  m.position.set(x * CM, y * CM, z * CM);
  m.castShadow = false;
  m.receiveShadow = true;
  return m;
}

// обжитая коробка (demo-04 п.6, `fixtures-ir.ts`): плинтус в тон стены, графитовый карниз, белый плафон
const SKIRTING = new THREE.MeshStandardMaterial({ color: 0xf4f2ee, roughness: 0.6 });
const CORNICE = new THREE.MeshStandardMaterial({ color: 0x3d3d3d, roughness: 0.45, metalness: 0.3 });
const LAMP = new THREE.MeshStandardMaterial({ color: 0xfbfaf7, roughness: 0.8, emissive: 0xfff8ec, emissiveIntensity: 0.6 });

const MATERIAL: Record<OpeningMaterial, THREE.Material> = {
  frame: WHITE_FRAME,
  reveal: REVEAL,
  glass: GLASS,
  leaf: DOOR_LEAF,
  panel: DOOR_PANEL,
  handle: HANDLE,
  gap: DOOR_GAP,
  skirting: SKIRTING,
  cornice: CORNICE,
  lamp: LAMP,
};

/** Меши набора коробок (плинтус, карниз, светильник — `fixtures-ir.ts`); координаты — в осях того, кто их ставит. */
export function meshesFromBoxes(boxes: { w: number; h: number; d: number; x: number; y: number; z: number; material: OpeningMaterial;
  role: string }[], colors: Partial<Record<OpeningMaterial, string>> = {}): THREE.Group {
  const g = new THREE.Group();
  // цвет из паспорта отделки (плинтус) — своя копия материала, общий не трогаем
  const mats = new Map<OpeningMaterial, THREE.Material>();
  const matOf = (k: OpeningMaterial): THREE.Material => {
    const c = colors[k];
    if (!c) return MATERIAL[k];
    if (!mats.has(k)) {
      const m = (MATERIAL[k] as THREE.MeshStandardMaterial).clone();
      m.color.set(c);
      mats.set(k, m);
    }
    return mats.get(k)!;
  };
  for (const x of boxes) {
    const m = box(x.w, x.h, x.d, x.x, x.y, x.z, matOf(x.material));
    m.userData.part = x.role;
    g.add(m);
  }
  return g;
}

const viewTextures = new Map<string, THREE.Texture>();

/** Картинка вида — одна на id для всей сцены; без браузера (тесты) — плоскость без картинки. `mirror` — для каймы (`skirtMesh`). */
function viewMaterial(assetId: string, mirror = false): THREE.MeshBasicMaterial {
  const mat = new THREE.MeshBasicMaterial({ color: 0xc9dae8, toneMapped: false, fog: false });
  const url = WINDOW_VIEWS[assetId]?.url;
  if (!url || typeof document === "undefined") return mat;
  const key = mirror ? `${url}#mirror` : url;
  let tex = viewTextures.get(key);
  if (!tex) {
    tex = new THREE.TextureLoader().load(url);
    tex.colorSpace = THREE.SRGBColorSpace;
    if (mirror) tex.wrapS = tex.wrapT = THREE.MirroredRepeatWrapping;
    viewTextures.set(key, tex);
  }
  mat.map = tex;
  mat.color.set(0xffffff);
  return mat;
}

/** Отступ от занятого соседней коробкой отрезка стены: картинка вида не доходит до неё на столько, см. */
export const VIEW_BLOCK_MARGIN_CM = 1;

/**
 * Куски отрезка `[a, b]` вдоль стены, свободные от `blocked` (отрезки вдоль стены, занятые другими коробками комнаты —
 * `rooms.ts:blockedAlong`), с отступом `VIEW_BLOCK_MARGIN_CM` от каждого. Без `blocked` — сам отрезок. Совсем короткие (<1 мм) отбрасываем.
 */
function freeSpans(a: number, b: number, blocked: [number, number][] | undefined): [number, number][] {
  let spans: [number, number][] = [[a, b]];
  for (const [lo, hi] of blocked ?? []) {
    const bl = lo - VIEW_BLOCK_MARGIN_CM, bh = hi + VIEW_BLOCK_MARGIN_CM;
    spans = spans.flatMap(([s0, s1]): [number, number][] => {
      if (bh <= s0 || bl >= s1) return [[s0, s1]];
      const out: [number, number][] = [];
      if (bl > s0) out.push([s0, bl]);
      if (bh < s1) out.push([bh, s1]);
      return out;
    });
  }
  return spans.filter(([s0, s1]) => s1 - s0 > 0.1);
}

/** Плоскость вида за окном (`IrBackdrop`): своя часть картинки, лицом в комнату, на `back` см за стеной. `[a, b]` — кусок плоскости вдоль стены
 *  (по умолчанию вся); картинка на нём — та же точка в той же точке стены, что у целой плоскости. */
function backdropMesh(bd: IrBackdrop, [a, b]: [number, number] = [bd.u0, bd.u1]): THREE.Mesh {
  const geo = new THREE.PlaneGeometry((b - a) * CM, (bd.top - bd.bottom) * CM);
  const uv = geo.attributes.uv as THREE.BufferAttribute;
  const ku = (bd.uv.u1 - bd.uv.u0) / (bd.u1 - bd.u0);
  for (let i = 0; i < uv.count; i++) {
    uv.setXY(i, bd.uv.u0 + (a + uv.getX(i) * (b - a) - bd.u0) * ku, bd.uv.v0 + uv.getY(i) * (bd.uv.v1 - bd.uv.v0));
  }
  const m = new THREE.Mesh(geo, viewMaterial(bd.assetId));
  m.position.set(((a + b) / 2) * CM, ((bd.bottom + bd.top) / 2) * CM, -bd.back * CM);
  m.name = "window-view";
  return m;
}

/**
 * КАЙМА ВИДА (demo-27 Г, только живая сцена): плоскость вида (`IrBackdrop`) кончается у конца стены и середины простенка, и
 * глаз «3D» в 50 см от стены видит сквозь окно под углом за её край — там была панорама вокруг дома (другой, «пиксельный»
 * город) и шов. Кайма — та же картинка в том же масштабе и месте, продолженная зеркально, на `SKIRT_GAP_CM` дальше плоскости:
 * в пределах плоскости всегда видна она (кадр сервера — тот же), кайма — только за её краями. У соседних окон стены кайма
 * ещё на полсантиметра дальше на каждый номер — перекрытия без мерцания.
 */
export const SKIRT_U_CM = 1000;
const SKIRT_V_CM = 300;
const SKIRT_GAP_CM = 1;
/** На какой глубине за стеной (см от линии стены наружу) стоят плоскость вида и кайма `n` проёмов этой стены: от плоскости до самой дальней каймы. */
export const viewDepthSpan = (n: number, wallCm = 0): [number, number] =>
  [VIEW_BACK_CM + wallCm, VIEW_BACK_CM + wallCm + SKIRT_GAP_CM + 0.5 * Math.max(0, n - 1)];
function skirtMesh(bd: IrBackdrop, index: number, [u0, u1]: [number, number]): THREE.Mesh {
  const ku = (bd.uv.u1 - bd.uv.u0) / (bd.u1 - bd.u0), kv = (bd.uv.v1 - bd.uv.v0) / (bd.top - bd.bottom);
  const bottom = bd.bottom - SKIRT_V_CM, top = bd.top + SKIRT_V_CM;
  const geo = new THREE.PlaneGeometry((u1 - u0) * CM, (top - bottom) * CM);
  const uv = geo.attributes.uv as THREE.BufferAttribute;
  for (let i = 0; i < uv.count; i++) {
    uv.setXY(i, bd.uv.u0 + (u0 + uv.getX(i) * (u1 - u0) - bd.u0) * ku, bd.uv.v0 + (bottom + uv.getY(i) * (top - bottom) - bd.bottom) * kv);
  }
  const back = bd.back + SKIRT_GAP_CM + index * 0.5;
  const m = new THREE.Mesh(geo, viewMaterial(bd.assetId, true));
  m.position.set(((u0 + u1) / 2) * CM, ((bottom + top) / 2) * CM, -back * CM);
  m.name = "window-view:skirt";
  return m;
}

/** Меши проёма из его описания (`opening-ir.ts`) — те же коробки, что получает серверный кадр. `blocked` — отрезки вдоль стены, где за ней
 *  стоит другая коробка комнаты: плоскость вида (и кайма, `buildOpenings`) туда не заходит (`freeSpans`). */
export function meshesFromIR(ir: OpeningIR, blocked?: [number, number][]): THREE.Group {
  const g = new THREE.Group();
  if (ir.backdrop) for (const s of freeSpans(ir.backdrop.u0, ir.backdrop.u1, blocked)) g.add(backdropMesh(ir.backdrop, s));
  const groups = new Map<string, THREE.Group>();
  for (const [name, gr] of Object.entries(ir.groups)) {
    const sub = new THREE.Group();
    sub.position.set(gr.x * CM, gr.y * CM, gr.z * CM);
    sub.rotation.y = (gr.rotYDeg * Math.PI) / 180;
    if (gr.rotYDeg !== 0) sub.userData.leaf = { rotYDeg: gr.rotYDeg, builtDeg: getDoorLeafDeg() };   // открытое полотно: `poseDoorLeaves` переставит по режиму камеры
    groups.set(name, sub);
    g.add(sub);
  }
  ir.boxes.forEach((x, i) => {
    const m = box(x.w, x.h, x.d, x.x, x.y, x.z, MATERIAL[x.material]);
    m.userData.part = x.role;
    m.userData.irIndex = i; // номер коробки в описании — по нему тест сверяет деталь с серверным кадром
    (x.group ? groups.get(x.group) ?? g : g).add(m);
  });
  return g;
}

/** Поставить все открытые полотна под `deg` (живая сцена: «Прогулка» — широко, сверху и фото — как на странице). Закрытые не трогает. */
export function poseDoorLeaves(root: THREE.Object3D, deg: number): void {
  root.traverse((o) => {
    const l = o.userData.leaf as { rotYDeg: number; builtDeg: number } | undefined;
    if (l) o.rotation.y = (leafRotYDeg(l.rotYDeg, l.builtDeg, deg) * Math.PI) / 180;
  });
}

export interface OpeningVisualOpts {
  /** Стена входа по прежней эвристике (флага `isEntrance` у проёмов нет, `entranceOf`): все её полотна закрыты. */
  entranceWall?: string;
  /** Все полотна закрыты (квартира из одной комнаты — двери ведут в несуществующее). */
  doorsClosed?: boolean;
  heightCm: number;
  /** Вид из окна по карточке квартиры (id нашего набора, `window-views.ts`); нет — вид по умолчанию. */
  windowView?: string;
  /** Длина стены — плоскость вида не выходит за её концы. */
  lengthCm?: number;
  /** Без картинки вида за проёмами: за стеной балкон (`outdoor.ts`), через окно и дверь видна сама сцена — плита, ограждение,
   *  панорама вокруг дома (T-20261111-20/2; картинка в 30 см за окном закрывала балкон). */
  noView?: boolean;
  /** Отрезки вдоль стены `[от, до]` (оси проёмов), за которыми стоит другая коробка комнаты (ядро или пристройка): плоскость вида и
   *  кайма за окном туда не заходят — иначе «картинка улицы» встаёт внутри соседней коробки и закрывает её (T-try-okno-p1).
   *  Считает `rooms.ts:blockedAlong`; не задано — как раньше. */
  blocked?: [number, number][];
  /** Толщина этой стены, см (А3, `room.polyWallCm`): откосы проёмов глубиной в стену, плоскость вида — за ней. Нет или < 4 — как раньше. */
  wallCm?: number;
}

/** Полотно закрыто: все двери закрыты (комната без соседей), проём — вход по флагу `isEntrance`, или стена входа по прежней
 *  эвристике (`entranceOf` → `entranceWall`). */
export function closedLeaf(o: Opening, side: string, opts: Pick<OpeningVisualOpts, "entranceWall" | "doorsClosed">): boolean {
  return !!opts.doorsClosed || o.isEntrance === true || opts.entranceWall === side;
}

/** Все проёмы одной стены. `openings` уже в координатах «вдоль стены от её начала». */
export function buildOpenings(openings: Opening[], side: string, opts: OpeningVisualOpts): THREE.Group {
  const g = new THREE.Group();
  const { id, view } = windowView(opts.windowView);
  const rooms = viewRooms(openings, opts.lengthCm ?? 1e6);
  openings.forEach((o, i) => {
    const ir = openingIR(o, {
      wallHeightCm: opts.heightCm, entrance: closedLeaf(o, side, opts),
      view: opts.noView ? undefined : { assetId: id, horizon01: view.horizon01, aspect: view.aspect }, viewRoomLo: rooms[i]!.lo, viewRoomHi: rooms[i]!.hi,
      wallCm: opts.wallCm,
    });
    const m = meshesFromIR(ir, opts.blocked);
    // откосы глубиной в стену (А3): стык частей одной комнаты — не стена, туннеля нет
    if (!(o.kind === "opening" && o.junction)) {
      const tunnel = revealTunnelBoxes(ir.cut, opts.wallCm ?? 0);
      if (tunnel.length) m.add(meshesFromBoxes(tunnel));
    }
    if (ir.backdrop) for (const s of freeSpans(ir.backdrop.u0 - SKIRT_U_CM, ir.backdrop.u1 + SKIRT_U_CM, opts.blocked)) m.add(skirtMesh(ir.backdrop, i, s));
    g.add(m);
  });
  return g;
}
