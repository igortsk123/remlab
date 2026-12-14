// Мебель без модели рисуется кодом по виду предмета (T-20261214, «кубов нет нигде»).
import { Box3, type Mesh } from "three";
import { describe, expect, it } from "vitest";

import { CM, type KitCtx } from "@/lib/viewer3d/kits/common";
import { buildFixture } from "@/lib/viewer3d/kits/fixtures";

const ctx = { materials: {}, byId: () => undefined, fallback: undefined } as unknown as KitCtx;

const ROLES = ["ванна", "унитаз", "тумба под раковину", "раковина", "стиральная машина", "холодильник", "душевая кабина",
  "полотенцесушитель", "зеркало-шкаф", "пенал", "кухня-плечо", "стол рабочий", "корзина для белья"];

const meshes = (role: string): Mesh[] => {
  const out: Mesh[] = [];
  buildFixture(ctx, { role, widthCm: 60, depthCm: 60, heightCm: 85 })!.traverse((o) => {
    if ((o as Mesh).isMesh) out.push(o as Mesh);
  });
  return out;
};

describe("мебель без модели — кодом, не бруском", () => {
  it("у каждого вида не один брусок, и след не выходит за место", () => {
    for (const role of ROLES) {
      expect(meshes(role).length, role).toBeGreaterThan(1);
      const size = new Box3().setFromObject(buildFixture(ctx, { role, widthCm: 60, depthCm: 60, heightCm: 85 })!);
      expect(size.max.x - size.min.x, role).toBeLessThanOrEqual(62 * CM);
      expect(size.max.z - size.min.z, role).toBeLessThanOrEqual(66 * CM);
    }
  });

  it("номер предмета в роли не мешает, мелочь не рисуется, пустая роль — прежний путь", () => {
    expect(meshes("унитаз 2").length).toBe(meshes("унитаз").length);
    expect(meshes("люстра")).toHaveLength(0);
    expect(buildFixture(ctx, { role: "", widthCm: 60, depthCm: 60, heightCm: 85 })).toBeNull();
  });
});
