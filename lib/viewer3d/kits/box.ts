// Заглушка мебели без модели (T-20261208-41, владелец TG 4940/4941: «где мешей нет — заглушки»): светлый брусок РОВНО по месту и
// размеру из ответа нейросети с тонкими рёбрами, чтобы читалась форма. Локальные оси — как у всех комплектов (`common.ts`).

import * as THREE from "three";

import { CM } from "@/lib/viewer3d/kits/common";

const FILL = 0xc9c5be;
const EDGE = 0x8c877f;
/** Низ бруска приподнят на волосок — плоский предмет (коврик) не мерцает с полом. */
const LIFT_CM = 0.3;

export function buildBox(p: { widthCm: number; depthCm: number; heightCm: number }): THREE.Group {
  const g = new THREE.Group();
  const h = Math.max(1, p.heightCm);
  const geometry = new THREE.BoxGeometry(p.widthCm * CM, h * CM, p.depthCm * CM);
  const body = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ color: FILL, roughness: 0.9, metalness: 0 }));
  body.castShadow = true;
  body.receiveShadow = true;
  const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geometry), new THREE.LineBasicMaterial({ color: EDGE }));
  body.position.y = edges.position.y = (h / 2 + LIFT_CM) * CM;
  g.add(body, edges);
  return g;
}
