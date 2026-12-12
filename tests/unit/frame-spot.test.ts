import { describe, expect, it } from "vitest";

import type { Room } from "@/contracts/apartment";
import { canStand, frameDistCm, frameSpot, obstacleDistanceCm, type Obstacle, type WalkArea } from "@/lib/viewer3d/walk";

// НАВЕДЕНИЕ НА ЗАМЕНЁННЫЙ ПРЕДМЕТ (demo-15, критика Codex п.5): поворот на месте, если видно и расстояние уже то, что нужно; иначе —
// точка колец вокруг следа, где можно стоять и предмет виден, по проходимому пути; нет такой — только поворот. Расстояние — по
// размеру предмета (demo-20 Б5): стул ~1 м, диван и тумба — 1,8 м. Комната — как гостиная демо 439×325.

const room = { id: "living", x: 0, y: 0, w: 439, d: 325 } as unknown as Room;
const area = (obstacles: Obstacle[]): WalkArea => ({ rooms: [room], passages: [], marginCm: 28, obstacles, bodyCm: 20 });
const sofa: Obstacle = { x: 155, y: 280, w: 198, d: 90, rot: 180, h: 83 };

describe("навести камеру на предмет", () => {
  it("видно и не вплотную — только поворот, взгляд на предмет", () => {
    const s = frameSpot(area([sofa]), { x: 400, y: 120 }, sofa);
    expect(s.kind).toBe("turn");
    expect(s.x).toBe(400);
    const a = (s.rot * Math.PI) / 180, fx = Math.sin(a), fy = -Math.cos(a);
    expect(fx * (sofa.x - 400) + fy * (sofa.y - 120)).toBeGreaterThan(0);          // смотрит в сторону дивана
  });

  it("стоим вплотную — переход на точку колец нужного расстояния, где можно стоять", () => {
    const ar = area([sofa]);
    const s = frameSpot(ar, { x: 155, y: 215 }, sofa);
    expect(s.kind).toBe("move");
    const d = obstacleDistanceCm(sofa, s.x, s.y);
    expect(d).toBeGreaterThanOrEqual(frameDistCm(sofa));
    expect(d).toBeLessThanOrEqual(frameDistCm(sofa) + 70);
    expect(canStand(ar, s.x, s.y)).toBe(true);
  });

  it("расстояние — по размеру предмета: стул ближе, диван и тумба дальше, в пределах 60–180 см", () => {
    const chair: Obstacle = { x: 0, y: 0, w: 45, d: 50, h: 85, rot: 0 };
    const tv: Obstacle = { x: 0, y: 0, w: 160, d: 40, h: 50, rot: 0 };
    expect(frameDistCm(chair)).toBeGreaterThan(80);
    expect(frameDistCm(chair)).toBeLessThan(130);
    expect(frameDistCm(tv)).toBe(180);
    expect(frameDistCm(sofa)).toBe(180);
    expect(frameDistCm({ w: 10, d: 10, h: 10 })).toBe(60);
  });

  it("маленький предмет далеко — не поворот издалека, а подойти (владелец 22.10: «издалека не видно»)", () => {
    const chair: Obstacle = { x: 380, y: 270, w: 45, d: 50, h: 85, rot: 180 };
    const ar = area([sofa, chair]);
    const s = frameSpot(ar, { x: 60, y: 60 }, chair);
    expect(s.kind).toBe("move");
    const d = obstacleDistanceCm(chair, s.x, s.y);
    expect(d).toBeGreaterThanOrEqual(frameDistCm(chair));
    expect(d).toBeLessThanOrEqual(frameDistCm(chair) + 70);
    expect(s.item).toBe(chair);
  });

  it("высокий шкаф между камерой и предметом — обходим, а не смотрим в шкаф; низкий столик взгляду не мешает", () => {
    const wardrobe: Obstacle = { x: 155, y: 170, w: 200, d: 40, rot: 0, h: 200 };
    const table: Obstacle = { x: 155, y: 170, w: 120, d: 60, rot: 0, h: 40 };
    expect(frameSpot(area([sofa, table]), { x: 155, y: 60 }, sofa).kind).toBe("turn");
    const s = frameSpot(area([sofa, wardrobe]), { x: 155, y: 60 }, sofa);
    expect(s.kind).toBe("move");
    expect(Math.abs(s.x - 155)).toBeGreaterThan(90);                               // ушли в сторону от шкафа
  });

  // спальня демо 597×293, заказ фото 12.12: шкаф у западной стены, между ним и кроватью 140 см; камера стояла у торца шкафа
  it("шкаф в тесноте — подходим с лица, а не поворачиваемся к боковине (спальня демо 12.12)", () => {
    const bedroom = { id: "bedroom-1", x: 0, y: 0, w: 597, d: 293 } as unknown as Room;
    const wardrobe: Obstacle = { x: 25, y: 164.5, w: 137, d: 50, h: 212, rot: 90 };
    const bed: Obstacle = { x: 298.5, y: 110, w: 177, d: 220, h: 115, rot: 0 };
    const ar: WalkArea = { rooms: [bedroom], passages: [], marginCm: 28, obstacles: [bed, wardrobe], bodyCm: 20 };
    for (const from of [{ x: 64, y: 45 }, { x: 523, y: 243 }]) {
      const s = frameSpot(ar, from, wardrobe);
      expect(s.kind).toBe("move");
      expect(canStand(ar, s.x, s.y)).toBe(true);
      expect(obstacleDistanceCm(wardrobe, s.x, s.y)).toBeGreaterThanOrEqual(90);
      expect(s.x - wardrobe.x).toBeGreaterThanOrEqual(Math.hypot(s.x - wardrobe.x, s.y - wardrobe.y) * 0.5);   // лицо шкафа смотрит на +x
    }
  });

  it("шкаф: стоим сбоку на нужном расстоянии — переходим к лицу; диван сбоку — только поворот, как прежде", () => {
    const wardrobe: Obstacle = { x: 220, y: 40, w: 100, d: 50, h: 210, rot: 0 };
    const s = frameSpot(area([wardrobe]), { x: 40, y: 45 }, wardrobe);
    expect(s.kind).toBe("move");
    expect(s.y - wardrobe.y).toBeGreaterThanOrEqual(Math.hypot(s.x - wardrobe.x, s.y - wardrobe.y) * 0.5);
    const low: Obstacle = { ...wardrobe, h: 80 };
    expect(frameSpot(area([low]), { x: 40, y: 45 }, low).kind).toBe("turn");
  });

  it("встать негде — только поворот на месте", () => {
    const tiny = { id: "living", x: 0, y: 0, w: 120, d: 120 } as unknown as Room;
    const box: Obstacle = { x: 60, y: 60, w: 40, d: 40, rot: 0, h: 80 };
    const s = frameSpot({ rooms: [tiny], passages: [], marginCm: 28, obstacles: [box], bodyCm: 20 }, { x: 35, y: 35 }, box);
    expect(s.kind).toBe("none");
    expect(s.x).toBe(35);
  });
});
