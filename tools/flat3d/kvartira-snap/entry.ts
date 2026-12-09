// СТЕНД КАДРОВ «ВСЯ КВАРТИРА» (T-20261209-04 п.9): тур этажей (`d/<лист>.json`) → мост `fromDemoVariant` со ВСЕМИ комнатами по плану
// (`rooms_pos`) → движок `FlatViewer` → кадр в виде «сверху»/«аксонометрия»/«лесенкой». Модели — настоящие (с прода через прокси драйвера).
// Драйвер — `../kvartira-snap.mjs`.

import type { RuntimeEntry } from "@/lib/configurator/mesh-url";
import { setRuntimeMeshes } from "@/lib/configurator/mesh-url";
import { fromDemoVariant, type DemoData } from "@/lib/configurator/fromDemo";
import { roomsPosFromPanels } from "@/lib/configurator/demo-rooms";
import { defaultConfiguration, resolveScene } from "@/lib/configurator/resolve";
import { DESKTOP_QUALITY, FlatViewer, LITE_QUALITY } from "@/lib/viewer3d/viewer";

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
  const v = (c.data.variants ?? []).find((x) => x.id === c.variantId);
  const pos = c.layout === "plan" ? roomsPosFromPanels(c.data.trial?.panels, (v as { room_id?: string } | undefined)?.room_id) : null;
  const data: DemoData = pos ? { ...c.data, rooms_pos: pos } : { ...c.data };
  const built = fromDemoVariant(data, c.variantId, { apartmentId: "kv-snap", partnerId: "demo", currency: "RUB", basePrice: 0, assetBase: location.href });
  if (!built) throw new Error("квартира не собралась");
  const t0 = performance.now();
  const viewer = new FlatViewer(canvas, built.apartment, built.catalogue, c.lite ? LITE_QUALITY : DESKTOP_QUALITY, {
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
  viewer.dispose();
  return { frames: out, rooms, readyMs, info: { slots: built.apartment.slots.length } };
};
