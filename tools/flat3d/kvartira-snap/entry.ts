// СТЕНД КАДРОВ «ВСЯ КВАРТИРА» (T-20261209-04 п.9): тур этажей (`d/<лист>.json`) → мост `fromDemoVariant` со ВСЕМИ комнатами по плану
// (`rooms_pos`) → движок `FlatViewer` → кадр в виде «сверху»/«аксонометрия»/«лесенкой». Модели — настоящие (с прода через прокси драйвера).
// Драйвер — `../kvartira-snap.mjs`.

import type { RuntimeEntry } from "@/lib/configurator/mesh-url";
import { setRuntimeMeshes } from "@/lib/configurator/mesh-url";
import type { DemoData } from "@/lib/configurator/fromDemo";
import type { roomsPosFromPanels } from "@/lib/configurator/demo-rooms";
import { flatQuality, tourApartment } from "@/lib/viewer3d/flat-scene";
import { defaultConfiguration, resolveScene } from "@/lib/configurator/resolve";
import { FlatViewer } from "@/lib/viewer3d/viewer";

interface Case {
  data: DemoData & { trial?: { panels?: Parameters<typeof roomsPosFromPanels>[0] } };
  variantId: string;
  rt: Record<string, RuntimeEntry>;
  /** `plan` — комнаты по плану, `ladder` — лесенкой (как до п.9). */
  layout: "plan" | "ladder";
  /** Виды кадров: top | axon | walk. */
  views: string[];
  lite: boolean;
  width: number;
  height: number;
}

declare global {
  interface Window { kvSnap: (c: Case) => Promise<{ frames: Record<string, string>; rooms: unknown[]; readyMs: number; info: Record<string, unknown> }> }
}

const toDataUrl = (b: Blob): Promise<string> =>
  new Promise((ok, fail) => { const r = new FileReader(); r.onload = () => ok(String(r.result)); r.onerror = () => fail(r.error); r.readAsDataURL(b); });
const frames = (n: number): Promise<void> => new Promise((ok) => { const f = (i: number): void => { if (i <= 0) ok(); else requestAnimationFrame(() => f(i - 1)); }; f(n); });

window.kvSnap = async (c: Case) => {
  const canvas = document.getElementById("view") as HTMLCanvasElement;
  canvas.width = c.width;
  canvas.height = c.height;
  setRuntimeMeshes(c.rt);
  const built = tourApartment({ data: c.data, variantId: c.variantId, base: location.href, layout: c.layout });
  if (!built) throw new Error("квартира не собралась");
  const t0 = performance.now();
  const viewer = new FlatViewer(canvas, built.apartment, built.catalogue, flatQuality(c.lite), {
    onProgress: () => undefined, onContextLost: () => undefined, onSwapFailed: () => undefined,
  }, {});
  const sc = resolveScene(built.apartment, built.catalogue, defaultConfiguration(built.apartment, built.catalogue));
  viewer.buildShell(sc);
  await viewer.syncObjects(sc);
  viewer.setSize(c.width, c.height);
  viewer.start();
  const readyMs = Math.round(performance.now() - t0);
  const out: Record<string, string> = {};
  for (const view of c.views) {
    if (view === "top") viewer.setTopStyle("plan");
    else if (view === "axon") viewer.setTopStyle("axon");
    else if (view === "doll") viewer.setTopStyle("doll");
    else viewer.setViewMode("walk");
    await frames(40);
    out[view] = await toDataUrl(await viewer.exportFrame(c.width, c.height, "image/jpeg", 0.9));
  }
  const rooms = built.apartment.rooms.map((r) => ({ id: r.id, x: r.x, y: r.y, w: r.w, d: r.d, doors: r.openings.filter((o) => o.kind === "door").length }));
  const placed: string[] = [];
  type Obj = { visible: boolean; userData: { slotId?: string }; position: { x: number; y: number; z: number }; children: Obj[] };
  const root = (viewer as unknown as { scene: Obj }).scene;
  for (const o of root.children) if (o.userData?.slotId) placed.push(`${o.userData.slotId} vis=${o.visible} pos=${Math.round(o.position.x * 100)},${Math.round(o.position.y * 100)},${Math.round(o.position.z * 100)} kids=${o.children.map((c) => (c.visible ? 1 : 0)).join("")}`);
  const perRoom: Record<string, string[]> = {};
  for (const s of built.apartment.slots) (perRoom[s.roomId] ??= []).push(`${s.kind}:${s.category}${s.placement ? `@${Math.round(s.placement.x)},${Math.round(s.placement.y)}` : ""}`);
  viewer.dispose();
  return { frames: out, rooms, readyMs, info: { slots: built.apartment.slots.length, perRoom, placed } };
};
