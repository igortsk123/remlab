// БАЛКОН / ЛОДЖИЯ ПО СХЕМЕ ВЛАДЕЛЬЦА (Z82, TG 8013/8020; план — `fable-1126/otvet-noch-1218.md`, раздел 145): комната-балкон со своим контуром `room.poly` рисуется
// не коробкой в потолок, а по рёбрам: стена дома — как стена; открытая сторона — ограждение (`rail`, сверху небо); остеклённая — парапет и стекло
// от него до потолка этажа (`glass`); над остеклённым балконом — плита (потолок). Вид каждого ребра приходит из бандла (`room.polyEdges` ←
// `poly_edges` ← `tools/scout/balkon_kraya.py`: стекло — только где нейросеть поставила окно, ограждение — где окон нет). Нет `polyEdges` — всё как было.
// Чистые части (боксы по ребру) — без three.js, их сверяет тест; сборка мешей — внизу.

import * as THREE from "three";

import type { Room } from "@/contracts/apartment";
import type { EdgeFrame } from "@/lib/viewer3d/poly-geometry";

const CM = 0.01;
/** Ограждение: шаг стоек и прутьев, как у плиты-пристройки (`outdoor.ts`). */
export const EDGE_POST_STEP_CM = 120;
export const EDGE_BAR_STEP_CM = 12;
/** Стекло: толщина, шаг стоек створок, сечение рамы. */
export const GLASS_T_CM = 1;
export const GLASS_POST_STEP_CM = 90;
const FRAME_CM = 4;
/** Низ стекла и высота ограждения, когда высоты стены нет. */
export const GLASS_FROM_CM = 100;
export const RAIL_NORM_CM = 120;

type Edge = NonNullable<Room["polyEdges"]>[number];

/** Брус в осях ребра: центр вдоль ребра `u` и по высоте `z`, размеры вдоль ребра `su`, вверх `sz` и в глубину стены `st` — см. */
export interface EdgeBox { u: number; z: number; su: number; sz: number; st: number }

/** Над балконом плита, если хоть одна его сторона остеклена; открытый балкон — небо. Нет схемы рёбер — комната как была. */
export const hasRoof = (edges: readonly Edge[] | undefined): boolean => !!edges && edges.some((e) => e.kind === "glass");

/** Это балкон по схеме владельца: рёбра заданы и хоть одно — не стена дома. */
export const isOpenwork = (edges: readonly Edge[] | undefined): boolean => !!edges && edges.some((e) => e.kind !== "wall");

/** Ограждение ребра длиной `lengthCm`, высотой `hCm`: поручень, нижняя перекладина, стойки на концах и не реже шага, прутья. */
export function railEdgeBoxes(lengthCm: number, hCm: number = RAIL_NORM_CM): EdgeBox[] {
  if (!(lengthCm > 0)) return [];
  const out: EdgeBox[] = [
    { u: lengthCm / 2, z: hCm - 2.5, su: lengthCm, sz: 5, st: 5 },
    { u: lengthCm / 2, z: 10, su: lengthCm, sz: 4, st: 4 },
  ];
  const posts = Math.max(1, Math.ceil(lengthCm / EDGE_POST_STEP_CM));
  for (let k = 0; k <= posts; k++) out.push({ u: (lengthCm * k) / posts, z: hCm / 2, su: 5, sz: hCm, st: 5 });
  const bars = Math.floor(lengthCm / EDGE_BAR_STEP_CM);
  for (let k = 1; k < bars; k++) out.push({ u: (lengthCm * k) / bars, z: (12 + hCm - 5) / 2, su: 2, sz: hCm - 5 - 12, st: 2 });
  return out;
}

/** Остекление ребра: стекло от `fromCm` до `toCm` и тонкая рама — нижняя и верхняя перекладины, стойки по краям и через `GLASS_POST_STEP_CM`. */
export function glassEdge(lengthCm: number, fromCm: number, toCm: number): { pane: EdgeBox | null; frame: EdgeBox[] } {
  if (!(lengthCm > 0) || !(toCm > fromCm)) return { pane: null, frame: [] };
  const h = toCm - fromCm;
  const frame: EdgeBox[] = [
    { u: lengthCm / 2, z: fromCm + FRAME_CM / 2, su: lengthCm, sz: FRAME_CM, st: FRAME_CM },
    { u: lengthCm / 2, z: toCm - FRAME_CM / 2, su: lengthCm, sz: FRAME_CM, st: FRAME_CM },
  ];
  const posts = Math.max(1, Math.round(lengthCm / GLASS_POST_STEP_CM));
  for (let k = 0; k <= posts; k++) frame.push({ u: (lengthCm * k) / posts, z: fromCm + h / 2, su: FRAME_CM, sz: h, st: FRAME_CM });
  return { pane: { u: lengthCm / 2, z: fromCm + h / 2, su: lengthCm, sz: h - 2 * FRAME_CM, st: GLASS_T_CM }, frame };
}

/** Парапет остеклённой стороны, см: высота из схемы, иначе `GLASS_FROM_CM`. */
export const parapetOf = (e: Edge): number => (e.kind === "glass" ? e.hCm ?? GLASS_FROM_CM : 0);

// материалы — на каждую сборку свои: сцена при перестройке освобождает ресурсы группы, общий материал ей бы мешал
const frameMat = () => new THREE.MeshStandardMaterial({ color: 0x2f3336, metalness: 0.55, roughness: 0.45 });
const glassMat = () => new THREE.MeshPhysicalMaterial({ color: 0xbfd8de, transparent: true, opacity: 0.22, roughness: 0.05, metalness: 0, side: THREE.DoubleSide, depthWrite: false });

function instanced(boxes: EdgeBox[], fr: EdgeFrame, mat: THREE.Material, name: string): THREE.InstancedMesh {
  const mesh = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), mat, boxes.length);
  const m = new THREE.Matrix4(), q = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), fr.rotY);
  boxes.forEach((b, k) => {
    m.compose(new THREE.Vector3((fr.ox + fr.dx * b.u) * CM, b.z * CM, (fr.oy + fr.dy * b.u) * CM), q, new THREE.Vector3(b.su * CM, b.sz * CM, b.st * CM));
    mesh.setMatrixAt(k, m);
  });
  mesh.instanceMatrix.needsUpdate = true;
  mesh.castShadow = true;
  mesh.name = name;
  return mesh;
}

/** Ограждение или остекление ребра `i` комнаты `room` по рамке `fr`; стена дома — пусто (её рисует `buildPolyRoom`). Парапет остеклённой стороны — тоже там. */
export function buildEdgeOpenwork(room: Pick<Room, "id" | "heightCm">, fr: EdgeFrame, e: Edge, i: number): THREE.Group {
  const g = new THREE.Group();
  g.name = `openwork:${room.id}:edge${i}`;
  if (e.kind === "rail") {
    g.add(instanced(railEdgeBoxes(fr.lengthCm, e.hCm ?? RAIL_NORM_CM), fr, frameMat(), `${g.name}:railing`));
  } else if (e.kind === "glass") {
    const { pane, frame } = glassEdge(fr.lengthCm, parapetOf(e), room.heightCm);
    if (pane) {
      g.add(instanced([pane], fr, glassMat(), `${g.name}:glass`));
      g.add(instanced(frame, fr, frameMat(), `${g.name}:frame`));
    }
  }
  return g;
}
