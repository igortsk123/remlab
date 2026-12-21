import * as THREE from "three";
import { describe, expect, it } from "vitest";

import { boxPoints, livePitchDeg, liveSpot, lookPitchRange, LOOK_PITCH_DEG, LIVE_EYE_CM, LIVE_PITCH_DEFAULT, LIVE_PITCH_MIN, LIVE_TOP_CAP_CM, LIVE_WALL_CM, LIVE_TINY_M2,
  LIVE_WALL_TIGHT_CM, type LiveBand } from "@/lib/viewer3d/live-eye";
import { verticalFov } from "@/lib/viewer3d/viewer";

// «3D» ГЛАЗАМИ СТОЯЩЕГО (demo-27): наклон из `livePitchDeg` ставится настоящей камерой three.js так, как это делает движок (глаз
// 152 см, цель на уровне глаза + tan(наклон)·400), и все точки мебели в поле зрения обязаны лечь в видимую полосу холста.

const CM = 0.01;
const pose = { x: 0, y: 0, rot: 180, fov: 72 };   // взгляд в +y плана: (sin 180°, −cos 180°) = (0, 1)

function screenY(pitchDeg: number, aspect: number, p: { x: number; y: number; h: number }): number {
  const cam = new THREE.PerspectiveCamera(verticalFov(pose.fov, aspect), aspect, 0.05, 100);
  cam.position.set(pose.x * CM, LIVE_EYE_CM * CM, pose.y * CM);
  const a = (pose.rot * Math.PI) / 180;
  cam.lookAt((pose.x + 400 * Math.sin(a)) * CM, (LIVE_EYE_CM + Math.tan((pitchDeg * Math.PI) / 180) * 400) * CM, (pose.y - 400 * Math.cos(a)) * CM);
  cam.updateMatrixWorld();
  const v = new THREE.Vector3(p.x * CM, p.h * CM, p.y * CM).project(cam);
  return (1 - v.y) / 2;   // доля высоты холста, 0 — верх
}

// гостиная: диван у дальней стены, столик перед ним, тумба сбоку — точки углов коробок
const room = [
  ...boxPoints({ x: -100, y: 330, h: 0 }, { x: 100, y: 420, h: 85 }),
  ...boxPoints({ x: -45, y: 230, h: 0 }, { x: 45, y: 290, h: 45 }),
  ...boxPoints({ x: 90, y: 150, h: 0 }, { x: 140, y: 290, h: 60 }),
];

describe("наклон «3D» глазами стоящего", () => {
  for (const [name, aspect, band] of [
    ["телефон 375×464 над переключателем", 375 / 464, { top: 0.1, bottom: 0.78 }],
    ["компьютер 1265×1100", 1265 / 1100, { top: 0.06, bottom: 0.9 }],
  ] as [string, number, LiveBand][]) {
    it(`${name}: вся мебель — в видимой полосе, взгляд вниз`, () => {
      const pitch = livePitchDeg(pose, room, aspect, band);
      expect(pitch).toBeLessThan(0);
      for (const p of room) {
        const y = screenY(pitch, aspect, { ...p, h: Math.min(p.h, LIVE_TOP_CAP_CM) });
        expect(y).toBeGreaterThanOrEqual(band.top - 1e-6);
        expect(y).toBeLessThanOrEqual(band.bottom + 1e-6);
      }
    });
  }

  // T-20261107-05/8: у зоны свой нижний предел наклона (прихожая −25°) — на телефоне мебель у ног тянула взгляд к −40°
  it("нижний предел наклона — у позы свой: −25° держится, без него — общий −40°", () => {
    const low = [{ x: 0, y: 70, h: 0 }, { x: 0, y: 70, h: 45 }];   // банкетка у ног — тянет взгляд вниз до упора
    const band = { top: 0.1, bottom: 0.68 }, aspect = 375 / 667;
    expect(livePitchDeg(pose, low, aspect, band)).toBe(LIVE_PITCH_MIN);
    expect(livePitchDeg(pose, low, aspect, band, LIVE_EYE_CM, -25)).toBe(-25);
    expect(livePitchDeg(pose, room, 1265 / 1100, { top: 0.06, bottom: 0.9 }, LIVE_EYE_CM, -25)).toBeGreaterThanOrEqual(-25);
  });

  it("за спиной, у самых ног и вне кадра по ширине — не учитываются; мебели нет — наклон по умолчанию", () => {
    const behind = [{ x: 0, y: -300, h: 0 }, { x: 0, y: 30, h: 0 }, { x: 800, y: 200, h: 0 }];
    expect(livePitchDeg(pose, behind, 1, { top: 0, bottom: 1 })).toBe(LIVE_PITCH_DEFAULT);
  });

  it("не влезает — перелёт делится поровну сверху и снизу", () => {
    const aspect = 1, band = { top: 0.35, bottom: 0.65 };   // полоса ~24.6°, мебель 2 м впереди от пола до 110 см — ~25.3°
    const tall = [{ x: 0, y: 200, h: 0 }, { x: 0, y: 200, h: 110 }];
    const pitch = livePitchDeg(pose, tall, aspect, band);
    const top = screenY(pitch, aspect, tall[1]!), bottom = screenY(pitch, aspect, tall[0]!);
    expect(top).toBeLessThan(band.top);
    expect(bottom).toBeGreaterThan(band.bottom);
    const over = (a: number) => Math.atan(Math.tan((verticalFov(72, aspect) * Math.PI) / 360) * (1 - 2 * a));
    // перелёт поровну — в углах: верхняя точка выше полосы на столько же градусов, на сколько нижняя ниже
    expect(Math.abs((over(top) - over(band.top)) - (over(band.bottom) - over(bottom)))).toBeLessThan(1e-6);
  });

  it("висящее выше 120 см (люстра) — не точки мебели", () => {
    expect(boxPoints({ x: 0, y: 0, h: 200 }, { x: 10, y: 10, h: 230 })).toEqual([]);
    expect(boxPoints({ x: 0, y: 0, h: 0 }, { x: 10, y: 10, h: 230 })).toHaveLength(8);
  });
});

// ГЛАЗ «3D» НЕ У СТЕНЫ (demo-27 Г): точки ракурсов демо стоят в 3 см от стены — при повороте стена ближе ближней плоскости камеры
// срезалась, сквозь неё была видна панорама вокруг дома, а окно в упор — край картинки вида
// ПРЕДЕЛ ВЗГЛЯДА (T-20261112-30): середина видимой полосы — ±60° вверх и вниз; на телефоне полоса выше центра холста (шторка),
// и прежние ±35° у камеры давали середине −11…+59° — пол не досмотреть
describe("предел взгляда вверх-вниз — у середины видимой полосы", () => {
  const cases: [string, number, LiveBand][] = [["телефон 375×667, шторка", 375 / 667, { top: 0.1, bottom: 0.55 }], ["компьютер 1280×720", 1280 / 720, { top: 0.09, bottom: 0.86 }], ["весь холст", 1.5, { top: 0, bottom: 1 }]];
  for (const [tag, aspect, band] of cases) it(tag, () => {
    const [lo, hi] = lookPitchRange(band, verticalFov(pose.fov, aspect));
    const mid = (band.top + band.bottom) / 2, f = 400;
    for (const [pitch, el] of [[lo, -LOOK_PITCH_DEG], [hi, LOOK_PITCH_DEG]] as const) {
      // точка по взгляду на угле места `el` ложится в середину полосы
      const y = screenY(pitch, aspect, { x: 0, y: f, h: LIVE_EYE_CM + Math.tan((el * Math.PI) / 180) * f });
      expect(y, `${tag}: наклон ${pitch.toFixed(1)}°, угол места ${el}°`).toBeCloseTo(mid, 3);
    }
    expect(lo).toBeGreaterThanOrEqual(-85);
    expect(hi).toBeLessThanOrEqual(85);
  });
  it("без полосы — симметрично ±60° у камеры", () => {
    expect(lookPitchRange(null, 60)).toEqual([-60, 60]);
  });
});

describe("глаз «3D» тесной ванной — не ближе 25 см к стенам", () => {
  const r = (w: number, d: number, kind?: string) => ({ x: 0, y: 0, w, d, ...(kind ? { kind } : {}) });
  it("ванная 167×146 см (< 6 м²): точка у стены уходит на 25 см, не на 50", () => {
    expect(liveSpot({ x: 3, y: 3 }, [r(167, 146, "bathroom")])).toEqual({ x: LIVE_WALL_TIGHT_CM, y: LIVE_WALL_TIGHT_CM });
    expect(LIVE_WALL_TIGHT_CM).toBeLessThan(LIVE_WALL_CM);
  });
  it("ванная ≥ 6 м² и любая другая комната (кухня 5 м², туалет без вида) — прежние 50 см", () => {
    expect(liveSpot({ x: 3, y: 3 }, [r(300, 220, "bathroom")])).toEqual({ x: LIVE_WALL_CM, y: LIVE_WALL_CM });
    expect(liveSpot({ x: 3, y: 3 }, [r(250, 200, "kitchen")])).toEqual({ x: LIVE_WALL_CM, y: LIVE_WALL_CM });
    expect(liveSpot({ x: 3, y: 3 }, [r(167, 146)])).toEqual({ x: LIVE_WALL_CM, y: LIVE_WALL_CM });
  });
});

describe("глаз «3D» крошечной комнаты (кладовая < 2 м², вид любой) — не ближе 25 см к стенам", () => {
  const r = (w: number, d: number, kind?: string) => ({ x: 0, y: 0, w, d, ...(kind ? { kind } : {}) });
  it("кладовая 191×62 см (1,2 м²; просмотрщик знает её как «гостиную»): 25 см, а не 50 (в нише 62 см глаз упирался в голую стену)", () => {
    expect(liveSpot({ x: 3, y: 3 }, [r(191, 62, "living")])).toEqual({ x: LIVE_WALL_TIGHT_CM, y: LIVE_WALL_TIGHT_CM });
    expect(liveSpot({ x: 3, y: 3 }, [r(191, 62)])).toEqual({ x: LIVE_WALL_TIGHT_CM, y: LIVE_WALL_TIGHT_CM });
    expect(LIVE_TINY_M2).toBe(2);
  });
  it("2 м² и больше (кладовая 150×150, кухня 2,4 м²) — прежние 50 см", () => {
    expect(liveSpot({ x: 3, y: 3 }, [r(150, 150)])).toEqual({ x: LIVE_WALL_CM, y: LIVE_WALL_CM });
    expect(liveSpot({ x: 3, y: 3 }, [r(167, 146, "kitchen")])).toEqual({ x: LIVE_WALL_CM, y: LIVE_WALL_CM });
  });
});

describe("глаз «3D» — не ближе 50 см к стенам", () => {
  const room = { x: 0, y: 0, w: 439, d: 325 };
  it("точки ракурсов демо (3 см от стены) отходят в комнату на 50 см, вдоль стены не сдвигаются", () => {
    expect(liveSpot({ x: 3, y: 262 }, [room])).toEqual({ x: LIVE_WALL_CM, y: 262 });
    expect(liveSpot({ x: 436, y: 242 }, [room])).toEqual({ x: 439 - LIVE_WALL_CM, y: 242 });
  });
  it("в середине комнаты — на месте; в углу — 50 см от обеих стен", () => {
    expect(liveSpot({ x: 200, y: 150 }, [room])).toEqual({ x: 200, y: 150 });
    expect(liveSpot({ x: 2, y: 323 }, [room])).toEqual({ x: 50, y: 275 });
  });
  it("за пределами всех комнат — в ближайшую; узкая (80 см) — посередине", () => {
    const hall = { x: 500, y: 0, w: 80, d: 300 };
    expect(liveSpot({ x: 460, y: 100 }, [room, hall])).toEqual({ x: 389, y: 100 });
    expect(liveSpot({ x: 505, y: 100 }, [room, hall])).toEqual({ x: 540, y: 100 });
  });
});
