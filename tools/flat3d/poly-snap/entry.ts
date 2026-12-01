// СТЕНД СНИМКОВ КОСЫХ СТЕН (А2, план try-kosye-steny-3d-01): комната `buildRoom` по контуру `poly` на сером фоне, камеры — сверху (без потолка),
// от противоположной стороны на косое ребро и «из угла» (стык косой и прямой стены). Драйвер — `tools/flat3d/poly-snap.mjs`.

import * as THREE from "three";

import { room as roomSchema } from "@/contracts/apartment";
import type { Material } from "@/contracts/configurator";
import { annexes, openings, polyOpenings } from "@/lib/configurator/fromDemo";
import { createMaterialCtx } from "@/lib/viewer3d/materials";
import { polyBounds, type Pt } from "@/lib/viewer3d/poly-geometry";
import { buildRoom } from "@/lib/viewer3d/rooms";

interface SnapGeo {
  id: string; kind: string; w: number; d: number; openings?: unknown[]; poly?: Pt[]; poly_openings?: unknown[]; annexes?: unknown[];
  poly_wall_cm?: number[];   // А3: толщина стены у каждого ребра poly, см
}
declare global {
  interface Window { polySnap: (g: SnapGeo, view: string) => Promise<void> }
}

const MAT: Material = { id: "snap", titleRu: "", titleEn: "", colorHex: "#e8e4dc", roughness: 0.9, metalness: 0, tileCm: [100, 100], surfaces: [] };
const FLOOR: Material = { ...MAT, id: "snap-floor", colorHex: "#c9b08a" };

window.polySnap = async (g: SnapGeo, view: string): Promise<void> => {
  const host = document.getElementById("view") as HTMLElement;
  const w = host.clientWidth, h = host.clientHeight;
  const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
  renderer.setSize(w, h);
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  host.replaceChildren(renderer.domElement);
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0xe9edf0);
  scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8478, 1.7));
  const sun = new THREE.DirectionalLight(0xffffff, 1.2);
  sun.position.set(2, 4, 3);
  scene.add(sun);

  const geo = g as unknown as Parameters<typeof openings>[0];
  const room = roomSchema.parse({
    id: g.id, kind: g.kind, titleRu: g.id, titleEn: g.id, x: 0, y: 0, w: g.w, d: g.d, heightCm: 270,
    openings: openings(geo),
    ...(annexes(geo).length ? { annexes: annexes(geo) } : {}),
    ...(g.poly ? { poly: g.poly, polyOpenings: polyOpenings(geo) } : {}),
    ...(g.poly && g.poly_wall_cm?.length === g.poly.length ? { polyWallCm: g.poly_wall_cm } : {}),
  });
  const top = view === "top";
  const { group } = buildRoom(createMaterialCtx(1, false), room, FLOOR, MAT, { ceiling: !top });
  scene.add(group);

  const ring: Pt[] = room.poly ? (room.poly as Pt[]) : [[0, 0], [g.w, 0], [g.w, g.d], [0, g.d]];
  const [x0, y0, x1, y1] = polyBounds(ring);
  const cx = ((x0 + x1) / 2) * 0.01, cz = ((y0 + y1) / 2) * 0.01;
  const cam = new THREE.PerspectiveCamera(top ? 40 : 70, w / h, 0.05, 80);
  if (top) {
    const span = Math.max(x1 - x0, y1 - y0) * 0.01;
    cam.position.set(cx, span * 1.25 + 1, cz + 0.001);
    cam.lookAt(cx, 0, cz);
  } else {
    // косое ребро — не параллельное осям; камера стоит напротив него, взгляд — на его середину (`edge`), либо на ближайший угол стыка (`corner`)
    const n = ring.length;
    const skew = ring.map((p, i) => ({ p, q: ring[(i + 1) % n]!, i })).filter(({ p, q }) => Math.abs(q[0] - p[0]) > 1 && Math.abs(q[1] - p[1]) > 1);
    const e = skew[0] ?? { p: ring[0]!, q: ring[1]!, i: 0 };
    const mx = ((e.p[0] + e.q[0]) / 2) * 0.01, mz = ((e.p[1] + e.q[1]) / 2) * 0.01;
    const k = view === "corner" ? 0.35 : 0.8;
    const px = mx + (cx - mx) * (1 + k), pz = mz + (cz - mz) * (1 + k);
    cam.position.set(px, 1.5, pz);
    const tx = view === "corner" ? e.q[0] * 0.01 : mx, tz = view === "corner" ? e.q[1] * 0.01 : mz;
    cam.lookAt(tx, 1.2, tz);
  }
  renderer.render(scene, cam);
  document.body.dataset.ready = String(Date.now());
};
