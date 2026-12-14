import { readFileSync } from "node:fs";

import * as THREE from "three";
import { describe, expect, it } from "vitest";

import { room as roomSchema } from "@/contracts/apartment";
import type { Material } from "@/contracts/configurator";
import { createMaterialCtx } from "@/lib/viewer3d/materials";
import { buildRoom } from "@/lib/viewer3d/rooms";

// «Чёрный потолок» в фото (владелец, показ /try): тень стыка — чёрная плоскость, прозрачная по `alphaMap`; glTF `alphaMap`
// не переносит, и накладка под потолком приезжала в сцену фото сплошной чёрной. Правило общее: в выгрузку фото не попадает
// ни один меш, чья прозрачность держится на `alphaMap`. Фильтры берём из самого выгрузчика, ключи — из пресета фото.
const dumper = readFileSync("tools/scout/cycles_probe/demo_scene_dump.mjs", "utf8");
const preset = JSON.parse(readFileSync("tools/scout/cycles_probe/render-preset.json", "utf8")) as { dumpExport: string };

const filter = (name: string): RegExp => {
  const m = new RegExp(`const ${name} = \\(n\\) => /(.+)/\\.test\\(n\\.chain\\);`).exec(dumper);
  if (!m) throw new Error(`в выгрузчике нет фильтра ${name}`);
  return new RegExp(m[1]!);
};

const chain = (o: THREE.Object3D): string => {
  const names: string[] = [];
  for (let p: THREE.Object3D | null = o; p; p = p.parent) names.push(p.name || p.type);
  return names.slice(0, 6).join("<");
};

const room = roomSchema.parse({
  id: "r", kind: "living", titleRu: "Г", titleEn: "L", x: 150, y: 0, w: 250, d: 300, openings: [], polyOpenings: [],
  poly: [[0, 0], [400, 0], [400, 300], [150, 300], [0, 150]],
});

const meshes = (): THREE.Mesh[] => {
  const MAT = { id: "x", titleRu: "", titleEn: "", colorHex: "#cccccc", roughness: 0.8, metalness: 0, tileCm: [100, 100], surfaces: [] } as unknown as Material;
  const out: THREE.Mesh[] = [];
  buildRoom(createMaterialCtx(1, false), room, MAT, MAT).group.traverse((o) => { if ((o as THREE.Mesh).isMesh) out.push(o as THREE.Mesh); });
  return out;
};

const alpha = (m: THREE.Mesh): boolean => [m.material].flat().some((x) => !!(x as THREE.MeshBasicMaterial).alphaMap);

describe("выгрузка сцены фото: на кадре нет чёрного потолка", () => {
  const keys = preset.dumpExport.split(",").filter((k) => k !== "rod" && k !== "plant");
  const byKey = meshes().filter((m) => keys.some((k) => ("|" + chain(m)).includes(k)));

  it("проверка не пустая: по ключу `ceiling` без фильтра в выгрузку попала бы накладка с alphaMap", () => {
    expect(byKey.filter(alpha).map((m) => m.name)).toContain("joint-ceiling:r");
  });

  it("с фильтрами выгрузчика ни один меш с alphaMap не выгружается, плоскость потолка — тоже (плиту строит Blender)", () => {
    const shade = filter("isShade");
    const shell = /^ceiling:[^<:]+<room:/;
    expect(dumper).toContain(shell.source);
    expect(dumper).toContain("!isShade(n) && ");
    expect(meshes().filter(alpha).filter((m) => !shade.test(chain(m))).map((m) => m.name)).toEqual([]);
    expect(byKey.filter((m) => !shade.test(chain(m)) && !shell.test(chain(m))).filter(alpha)).toEqual([]);
  });
});
