// Мебель без модели в турах по ответу нейросети (T-20261214, владелец: «кубов нет нигде»): кухня, техника и сантехника —
// кодом, по виду предмета, в цветах /demo. Моделей этих товаров у нас нет нигде.
// Локальные оси — как у всех комплектов (`common.ts`): центр следа на полу, X — ширина, Z — глубина, лицо в +Z.

import * as THREE from "three";

import { TABLE_ROLES, isFixtureRole } from "@/lib/viewer3d/fixture-roles";
import { DARK_GLASS, GLASS, METAL, WHITE_GLOSS, boxOn, cylinder, handle, type KitCtx } from "@/lib/viewer3d/kits/common";
import { buildKitchen } from "@/lib/viewer3d/kits/kitchen";

export interface FixtureSpec {
  /** Вид предмета из ответа нейросети: «ванна», «кухня-ряд», … */
  role: string;
  widthCm: number;
  depthCm: number;
  heightCm: number;
  /** За спиной кухонного ряда окно — верхних шкафов не вешаем. */
  windowBehind?: boolean;
}

const SAGE = new THREE.MeshStandardMaterial({ color: 0xbab49a, roughness: 0.55 });
const OAK = new THREE.MeshStandardMaterial({ color: 0x8d7656, roughness: 0.5 });
const STEEL = new THREE.MeshStandardMaterial({ color: 0xd4d6d6, roughness: 0.35, metalness: 0.45 });
const SEAM = new THREE.MeshStandardMaterial({ color: 0x8c877f, roughness: 0.8 });
const WATER = new THREE.MeshStandardMaterial({ color: 0xe6ebee, roughness: 0.1 });
const MIRROR = new THREE.MeshStandardMaterial({ color: 0xd8e2e6, roughness: 0.08, metalness: 0.45 });

/** Тумба/шкаф с фасадами: корпус на цоколе, шов между дверцами и ручки. */
function cabinet(g: THREE.Group, w: number, d: number, h: number, y0: number, front: THREE.Material): void {
  g.add(boxOn(w, h, d - 2, 0, y0, -1, front));
  const doors = Math.max(1, Math.round(w / 55));
  for (let i = 0; i < doors; i++) {
    const x = -w / 2 + (w / doors) * (i + 0.5);
    if (i > 0) g.add(boxOn(0.6, h - 2, 0.6, x - w / doors / 2, y0 + 1, d / 2 - 1.8, SEAM));
    g.add(handle(Math.min(16, w / doors / 2), x, y0 + h - 8, d / 2 - 0.6, METAL));
  }
}

function basin(g: THREE.Group, x: number, y: number, z: number, w: number, d: number): void {
  g.add(boxOn(w, 12, d, x, y, z, WHITE_GLOSS));
  g.add(boxOn(w - 8, 0.6, d - 10, x, y + 12, z + 1, WATER));
  g.add(cylinder(1.4, 1.4, 20, x, y + 12, z - d / 2 + 4, METAL, 10));
  g.add(boxOn(2.6, 2, 12, x, y + 30, z - d / 2 + 9, METAL));
}

function fridge(g: THREE.Group, w: number, d: number, h: number): void {
  g.add(boxOn(w, h, d - 3, 0, 0, -1.5, STEEL));
  const split = h * 0.62;
  g.add(boxOn(w - 1, split - 4, 2, 0, 3, d / 2 - 2, STEEL));
  g.add(boxOn(w - 1, h - split - 1, 2, 0, split, d / 2 - 2, STEEL));
  g.add(boxOn(w, 0.8, 0.6, 0, split - 0.9, d / 2 - 1.4, SEAM));
  g.add(boxOn(2, 40, 2.5, -w / 2 + 7, split - 48, d / 2, METAL));
  g.add(boxOn(2, 28, 2.5, -w / 2 + 7, split + 8, d / 2, METAL));
}

function washer(g: THREE.Group, w: number, d: number, h: number): void {
  g.add(boxOn(w, h, d - 3, 0, 0, -1.5, WHITE_GLOSS));
  g.add(boxOn(w - 2, 11, 1, 0, h - 13, d / 2 - 2.6, STEEL));
  const r = Math.min(w, h) * 0.29;
  for (const [radius, depth, material] of [[r, 2.4, METAL], [r - 4, 3, DARK_GLASS]] as const) {
    const hatch = cylinder(radius, radius, depth, 0, 0, 0, material, 28);
    hatch.rotation.x = Math.PI / 2;
    hatch.position.set(0, (h * 0.43) / 100, (d / 2 - 2.5) / 100);
    g.add(hatch);
  }
}

function toilet(g: THREE.Group, w: number, d: number): void {
  const tankD = Math.min(18, d * 0.3);
  g.add(boxOn(Math.min(w, 38), 40, tankD, 0, 38, -d / 2 + tankD / 2, WHITE_GLOSS));
  g.add(boxOn(8, 1.4, 5, 0, 78, -d / 2 + tankD / 2, METAL));
  const r = Math.min(w, 38) / 2;
  const long = (d - tankD) / 2 / r;
  const z = -d / 2 + tankD + (d - tankD) / 2;
  const foot = cylinder(r * 0.75, r * 0.55, 34, 0, 0, z, WHITE_GLOSS, 24);
  const bowl = cylinder(r, r * 0.8, 8, 0, 34, z, WHITE_GLOSS, 28);
  const seat = cylinder(r, r, 2.5, 0, 42, z, WHITE_GLOSS, 28);
  for (const part of [foot, bowl, seat]) {
    part.scale.z = long;
    g.add(part);
  }
}

function bath(g: THREE.Group, w: number, d: number, h: number): void {
  const wall = 6;
  g.add(boxOn(w, h, wall, 0, 0, d / 2 - wall / 2, WHITE_GLOSS));
  g.add(boxOn(w, h, wall, 0, 0, -d / 2 + wall / 2, WHITE_GLOSS));
  for (const x of [-w / 2 + wall / 2, w / 2 - wall / 2]) g.add(boxOn(wall, h, d - 2 * wall, x, 0, 0, WHITE_GLOSS));
  g.add(boxOn(w - 2 * wall, h * 0.3, d - 2 * wall, 0, 0, 0, WATER));
  g.add(cylinder(1.6, 1.6, 16, w / 2 - 14, h, -d / 2 + wall / 2, METAL, 10));
  g.add(boxOn(3, 2.4, 14, w / 2 - 14, h + 15, -d / 2 + 9, METAL));
}

function shower(g: THREE.Group, w: number, d: number): void {
  g.add(boxOn(w, 8, d, 0, 0, 0, WHITE_GLOSS));
  g.add(boxOn(1.2, 195, d, -w / 2 + 0.6, 8, 0, GLASS));
  g.add(boxOn(w, 195, 1.2, 0, 8, d / 2 - 0.6, GLASS));
  g.add(cylinder(1.2, 1.2, 60, w / 2 - 12, 145, -d / 2 + 3, METAL, 10));
  g.add(cylinder(10, 10, 2, w / 2 - 12, 205, -d / 2 + 14, METAL, 20));
}

function table(g: THREE.Group, w: number, d: number, h: number): void {
  g.add(boxOn(w, 3, d, 0, h - 3, 0, OAK));
  for (const x of [-w / 2 + 3, w / 2 - 3]) for (const z of [-d / 2 + 3, d / 2 - 3]) g.add(boxOn(4, h - 3, 4, x, 0, z, OAK));
}

const PLACEHOLDER = new THREE.MeshStandardMaterial({ color: 0xc9c9c9, roughness: 0.9 });

/** Модель предмета по его виду. Вида нет в списке (`data/flat3d/fixture-roles.json`) — серый брусок его места (владелец TG 8026: не снимать молча; «пока без модели» подписывает страница). */
export function buildFixture(ctx: KitCtx, p: FixtureSpec): THREE.Group {
  const role = p.role.replace(/\s+\d+$/, "");
  if (!isFixtureRole(role)) {
    const g = new THREE.Group();
    g.add(boxOn(p.widthCm, Math.max(1, p.heightCm), p.depthCm, 0, 0, 0, PLACEHOLDER));
    return g;
  }
  const { widthCm: w, depthCm: d } = p;
  const h = Math.max(1, p.heightCm);
  if (role === "кухня-ряд") {
    return buildKitchen(ctx, {
      level: p.windowBehind ? "base" : "practical",
      features: p.windowBehind ? ["sink", "hob"] : ["sink", "hob", "hood"],
      doorMaterialId: "front-sage",
      worktopMaterialId: "worktop-oak-votan",
      splashbackMaterialId: "splashback-oak-light",
      widthCm: w,
      depthCm: d,
      fullRun: true,
    });
  }
  const g = new THREE.Group();
  if (role === "кухня-плечо" || role === "кухня-глухой-конец") {
    cabinet(g, w, d, 86, 0, SAGE);
    g.add(boxOn(w, 4, d, 0, 86, 0, OAK));
  } else if (role === "холодильник") fridge(g, w, d, h);
  else if (role === "стиральная машина" || role === "сушильная машина") washer(g, w, d, h);
  else if (role === "унитаз" || role === "биде") toilet(g, w, d);
  else if (role === "ванна") bath(g, w, d, Math.min(h, 60));
  else if (role === "душевая кабина") shower(g, w, d);
  else if (role === "тумба под раковину") {
    cabinet(g, w, d, 63, 18, OAK);
    g.add(boxOn(w, 4, d, 0, 81, 0, WHITE_GLOSS));
    basin(g, 0, 83, 0, Math.min(w - 6, 50), Math.min(d - 6, 38));
    g.add(boxOn(Math.min(w, 60), 70, 1.5, 0, 118, -d / 2 + 0.8, MIRROR));
  } else if (role === "раковина") {
    g.add(cylinder(9, 12, 72, 0, 0, -4, WHITE_GLOSS, 16));
    basin(g, 0, 72, 0, w, d);
  } else if (role === "коврик") g.add(boxOn(w, 1.2, d, 0, 0, 0, SAGE));
  else if (role === "полотенцесушитель") {
    for (const x of [-w / 2 + 2, w / 2 - 2]) g.add(boxOn(3, 80, 3, x, 70, 0, METAL));
    for (const y of [75, 95, 115, 145]) g.add(boxOn(w, 2.5, 3, 0, y, 0, METAL));
  } else if (role === "зеркало-шкаф") {
    cabinet(g, w, d, Math.min(h, 75), 120, WHITE_GLOSS);
    g.add(boxOn(w - 2, Math.min(h, 75) - 2, 0.8, 0, 121, d / 2 - 1.2, MIRROR));
  } else if (TABLE_ROLES.has(role)) table(g, w, d, Math.min(h, 76));
  else cabinet(g, w, d, h, 0, SAGE);          // кухня-колонна, пенал
  return g;
}
