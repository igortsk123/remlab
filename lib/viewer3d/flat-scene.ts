// СЦЕНА ВСЕЙ КВАРТИРЫ ТУРА (T-20261209-04 п.9, владелец TG 3938/3942): те же комнаты, что в туре, но одной сценой и по своим местам плана —
// виды «Сверху» (план в 3D) и «Аксонометрия» (ортокамера под углом), нажатие на комнату ведёт в неё. Живая сцена тура (`demo-scene.ts`)
// строится по ОДНОЙ комнате и расставляет комнаты лесенкой; здесь — квартира целиком тем же мостом `fromDemoVariant` и тем же движком
// `FlatViewer`, с `rooms_pos` из плана тура (`demo-rooms.ts:roomsPosFromPanels`). Мебель — расстановка вариантов тура по комнатам как есть.

import type { Apartment } from "@/contracts/apartment";
import type { Catalogue } from "@/contracts/configurator";
import { roomsPosFromPanels } from "@/lib/configurator/demo-rooms";
import { fromDemoVariant, type DemoData } from "@/lib/configurator/fromDemo";
import { planFillFromPanels } from "@/lib/configurator/plan-joints";
import { setRuntimeMeshes, type RuntimeEntry } from "@/lib/configurator/mesh-url";
import { defaultConfiguration, resolveScene } from "@/lib/configurator/resolve";
import { DESKTOP_QUALITY, FlatViewer, LITE_QUALITY, type QualityProfile, type TopStyle } from "@/lib/viewer3d/viewer";
import PASSAGES from "@/tools/scout/rules/progulka-prohody.json";

/** Данные тура: те же, что у страницы (`d/<лист>.json`), плюс план этажей `trial.panels[].rooms[].bbox`. */
export type FlatTourData = DemoData & { trial?: { panels?: Parameters<typeof roomsPosFromPanels>[0] } };

export interface FlatSceneOptions {
  data: FlatTourData;
  /** Вариант, с которого открыта страница: его комната — «своя» (лист плана берётся по ней). */
  variantId: string;
  base: string;
  runtimeMeshes?: Record<string, RuntimeEntry>;
  /** Телефон/слабая машина — лёгкие копии и без теней. */
  lite?: boolean;
  /** `plan` — комнаты по плану тура (по умолчанию), `ladder` — лесенкой, как было. */
  layout?: "plan" | "ladder";
}

/** Вид квартиры: сверху (план в 3D), аксонометрия, прогулка внутри. */
export type FlatView = "top" | "axon" | "walk";

export interface FlatRoom { id: string; kind: string; titleRu: string; titleEn: string }

export interface FlatScene {
  /** Модели мебели догружены (сцена нарисована). */
  ready: Promise<void>;
  rooms(): FlatRoom[];
  /** Вид сейчас. */
  view(): FlatView;
  /** Сменить вид; из «сверху» и аксонометрии — со всей квартирой в кадре. */
  setView(view: FlatView): void;
  /** Показать комнату: в видах сверху — приблизить к ней, в прогулке — встать в неё. */
  enterRoom(roomId: string): void;
  /** Вернуть всю квартиру в кадр (виды сверху). */
  showAll(): void;
  /** Комната под точкой экрана (виды сверху); мимо — null. */
  pickRoom(clientX: number, clientY: number): string | null;
  /** «Прогулка»: тап по полу — шаг туда, по окну — подойти к нему (как в 3D комнаты). */
  walkTap(clientX: number, clientY: number): void;
  /** «Прогулка»: идти в точку плана (см) тем же путём, что тап по полу; ответ — где встанем. */
  walkTo(xCm: number, yCm: number): { x: number; y: number } | null;
  /** Где стоит камера: точка плана (см) и курс (градусы). */
  where(): { x: number; y: number; heading: number };
  /** Комната, на которую смотрим/в которой стоим (null — вся квартира). */
  onRoom(fn: (roomId: string | null) => void): () => void;
  /** Пользовательский жест: поворот (px), приближение (см). Виды сверху; «Сверху» не крутится. */
  look(dxPx: number, dyPx: number, pointerType?: string): void;
  zoom(deltaCm: number): void;
  pan(dxCm: number, dyCm: number): void;
  setSize(width: number, height: number): void;
  exportFrame(width: number, height: number, type?: string, quality?: number): Promise<Blob>;
  start(): void;
  stop(): void;
  dispose(): void;
}

/** Качество для сцены всей квартиры: мебель грузится во ВСЕХ комнатах сразу (прогулка по умолчанию — только в своей и двух ближайших). */
export const flatQuality = (lite: boolean): QualityProfile => ({ ...(lite ? LITE_QUALITY : DESKTOP_QUALITY), preloadRooms: 99 });

const CTX = { apartmentId: "tour-flat", partnerId: "demo", currency: "RUB" as const, basePrice: 0 };

/** Квартира тура целиком (комнаты по плану) — без движка: для проверок и подсчёта (сколько комнат, где стоят). */
export function tourApartment(opts: Pick<FlatSceneOptions, "data" | "variantId" | "base" | "layout">): { apartment: Apartment; catalogue: Catalogue } | null {
  const v = (opts.data.variants ?? []).find((x) => x.id === opts.variantId) as { room_id?: string } | undefined;
  const pos = opts.layout === "ladder" ? null : roomsPosFromPanels(opts.data.trial?.panels, v?.room_id || "living");
  const fill = pos ? planFillFromPanels(opts.data.trial?.panels, v?.room_id || "living") : [];
  return fromDemoVariant(pos ? { ...opts.data, rooms_pos: pos, rooms_fill: fill } : opts.data, opts.variantId, { ...CTX, assetBase: opts.base });
}

export function createFlatScene(canvas: HTMLCanvasElement, opts: FlatSceneOptions): FlatScene {
  if (opts.runtimeMeshes) setRuntimeMeshes(opts.runtimeMeshes);
  const built = tourApartment(opts);
  if (!built) throw new Error("квартира тура не собралась");
  const listeners = new Set<(id: string | null) => void>();
  const viewer = new FlatViewer(canvas, built.apartment, built.catalogue, flatQuality(!!opts.lite), {
    onRoomChange: (id) => listeners.forEach((f) => f(id)),
  }, {});
  const sc = resolveScene(built.apartment, built.catalogue, defaultConfiguration(built.apartment, built.catalogue));
  viewer.buildShell(sc);
  const ready = viewer.syncObjects(sc);
  let view: FlatView = "walk";
  const STYLE: Record<Exclude<FlatView, "walk">, TopStyle> = { top: "plan", axon: "axon" };
  const set = (v: FlatView): void => {
    view = v;
    if (v === "walk") viewer.setViewMode("walk");
    else viewer.setTopStyle(STYLE[v]);
  };
  const unbindKeys = bindWalkKeys(canvas, viewer, () => view === "walk");
  return {
    ready,
    rooms: () => built.apartment.rooms.filter((r) => !r.id.startsWith("fill-")).map((r) => ({ id: r.id, kind: r.kind, titleRu: r.titleRu, titleEn: r.titleEn })),
    view: () => view,
    setView: set,
    enterRoom: (id) => viewer.goToRoom(id),
    showAll: () => viewer.showAllRooms(),
    pickRoom: (x, y) => viewer.pickRoom(x, y, canvas.getBoundingClientRect()),
    walkTap: (x, y) => {
      const rect = canvas.getBoundingClientRect();
      const aim = viewer.walkAim(x, y, rect);
      viewer.hideWalkTarget();
      if (aim.kind === "window") viewer.walkToWindow(x, y, rect);
      else if (aim.kind === "floor") viewer.goTo(aim.x, aim.y);
    },
    walkTo: (x, y) => viewer.goTo(x, y),
    where: () => viewer.where(),
    onRoom: (fn) => { listeners.add(fn); return () => listeners.delete(fn); },
    look: (dx, dy, pointerType) => viewer.look(dx, dy, pointerType),
    zoom: (d) => viewer.zoom(d),
    pan: (dx, dy) => viewer.panTop(dx, dy),
    setSize: (w, h) => viewer.setSize(w, h),
    exportFrame: (w, h, t, q) => viewer.exportFrame(w, h, t, q),
    start: () => viewer.start(),
    stop: () => viewer.stop(),
    dispose: () => { unbindKeys(); viewer.dispose(); },
  };
}

const WALK_KEYS = /^(Arrow(Up|Down|Left|Right)|Key[WASD]|Shift(Left|Right))$/;

/** Клавиша ходьбы для прогулки: код или null (не наша, с модификатором, набирают текст). */
export function walkKey(e: Pick<KeyboardEvent, "code" | "altKey" | "ctrlKey" | "metaKey" | "target">): string | null {
  if (e.altKey || e.ctrlKey || e.metaKey || !WALK_KEYS.test(e.code)) return null;
  const t = e.target as { tagName?: string; isContentEditable?: boolean } | null;
  return t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName ?? "")) ? null : e.code;
}

/**
 * ХОДЬБА КЛАВИШАМИ ПО ТУРУ (T-20261210-a4-prohody, владелец TG 4505): стрелки и WASD, пока видна «Прогулка». Слушаем на окне в захвате и
 * гасим стрелку (`preventDefault`) — листалка листов сотни такие нажатия пропускает, лист не перелистывается под ногами.
 */
function bindWalkKeys(canvas: HTMLCanvasElement, viewer: FlatViewer, walking: () => boolean): () => void {
  if (!PASSAGES.keys || typeof window === "undefined") return () => {};
  const held = new Set<string>();
  const release = (): void => { held.forEach((c) => viewer.keyUp(c)); held.clear(); };
  const down = (e: KeyboardEvent): void => {
    const code = walkKey(e);
    if (!code || !walking() || !canvas.getClientRects().length) return;
    if (!code.startsWith("Shift")) e.preventDefault();
    held.add(code);
    viewer.keyDown(code);
  };
  const up = (e: KeyboardEvent): void => { if (held.delete(e.code)) viewer.keyUp(e.code); };
  window.addEventListener("keydown", down, true);
  window.addEventListener("keyup", up, true);
  window.addEventListener("blur", release);
  return () => {
    release();
    window.removeEventListener("keydown", down, true);
    window.removeEventListener("keyup", up, true);
    window.removeEventListener("blur", release);
  };
}
