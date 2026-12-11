import { afterEach, describe, expect, it } from "vitest";
import * as THREE from "three";

import type { Room } from "@/contracts/apartment";
import { openings as demoOpenings } from "@/lib/configurator/fromDemo";
import { DEFAULT_DOOR_LEAF_DEG, DOOR_HANDLE_Y_CM, DOOR_MEET_GAP_CM, getDoorLeafDeg, openingIR, setDoorLeafDeg, viewRooms, walkDoorLeafDeg, wallRects as irWallRects } from "@/lib/viewer3d/opening-ir";
import { meshesFromIR, poseDoorLeaves } from "@/lib/viewer3d/openings";
import { ceilingLampIR, wallFixturesIR } from "@/lib/viewer3d/fixtures-ir";
import { joineryOf, wallRects } from "@/lib/viewer3d/rooms";
import golden from "@/tests/fixtures/opening-golden.json";

// ОДНО ОПИСАНИЕ ПРОЁМА — ОДНО МЕСТО В КОМНАТЕ (план demo-04). Эталон считает СЕРВЕРНЫЙ код (`tools/scout/opening_ir.py`)
// из описания, которое строит `opening-ir.ts`; здесь те же проёмы собираются браузерным путём — данные витрины →
// `fromDemo.openings` → `rooms.ts:joineryOf` (зеркало north/west, сторона петель) → меши three.js. Тест упал — окно или дверь
// на серверном кадре стоят не там, где в 3D. Эталон пересобирается: ~/venvs/scout/bin/python tools/assets/opening_golden.py

type GoldenBox = { role: string; min: number[]; max: number[] };
type GoldenOpening = { wall: string; kind: string; cut: { u0: number; u1: number; bottom: number; top: number }; boxes: GoldenBox[] };
type GoldenCase = {
  name: string;
  open: boolean;
  room: { w: number; d: number; height_cm: number; openings: Parameters<typeof demoOpenings>[0]["openings"] };
  openings: GoldenOpening[];
};

const CM = 0.01;
const SIDES = ["south", "north", "west", "east"] as const;

function roomOf(c: GoldenCase): Room {
  return {
    id: "t", kind: "living", titleRu: "т", titleEn: "t", x: 0, y: 0, w: c.room.w, d: c.room.d, heightCm: c.room.height_cm,
    openings: demoOpenings(c.room),
  } as unknown as Room;
}

/** Габариты деталей браузера, см, в осях сервера (x, высота, y плана): по стене — список проёмов, в проёме — по номеру коробки. */
function browserBoxes(room: Room, open: boolean): Map<string, { min: number[]; max: number[] }[][]> {
  const out = new Map<string, { min: number[]; max: number[] }[][]>();
  for (const side of SIDES) {
    const j = joineryOf(room, side, { doorsClosed: !open });
    if (!j) continue;
    j.updateMatrixWorld(true);
    const per = j.children.map((og) => {
      const list: { min: number[]; max: number[] }[] = [];
      og.traverse((o) => {
        if (!(o instanceof THREE.Mesh)) return;
        const b = new THREE.Box3().setFromObject(o);
        list[o.userData.irIndex as number] = { min: b.min.toArray().map((v) => v / CM), max: b.max.toArray().map((v) => v / CM) };
      });
      return list;
    });
    out.set(side, per);
  }
  return out;
}

describe("проём: браузер ставит детали туда же, где их рисует серверный кадр", () => {
  for (const c of (golden as { cases: GoldenCase[] }).cases) {
    it(`${c.name}: каждая деталь совпадает с эталоном (допуск 0,01 см)`, () => {
      const got = browserBoxes(roomOf(c), c.open);
      const seen = new Map<string, number>();
      for (const g of c.openings) {
        const k = seen.get(g.wall) ?? 0;
        seen.set(g.wall, k + 1);
        const boxes = got.get(g.wall)?.[k];
        expect(boxes, `${g.wall} #${k}`).toBeDefined();
        expect(boxes!.length).toBe(g.boxes.length);
        g.boxes.forEach((want, i) => {
          const b = boxes![i]!;
          for (let a = 0; a < 3; a++) {
            expect(Math.abs(b.min[a]! - want.min[a]!), `${g.wall} ${g.kind} ${want.role}#${i} min[${a}]`).toBeLessThan(0.01);
            expect(Math.abs(b.max[a]! - want.max[a]!), `${g.wall} ${g.kind} ${want.role}#${i} max[${a}]`).toBeLessThan(0.01);
          }
        });
      }
    });
  }
});

describe("описание проёма", () => {
  const H = { wallHeightCm: 270 };

  it("вырез стены — из того же описания, что рама: стена браузера оставляет ровно `cut`", () => {
    const o = { kind: "window" as const, wall: "south" as const, offsetCm: 50, widthCm: 120, sillCm: 85, heightCm: 140 };
    const { cut } = openingIR(o, H);
    expect(cut).toEqual({ u0: 50, u1: 170, bottom: 85, top: 225 });
    const rects = wallRects(400, 270, [o]);
    expect(rects).toContainEqual({ u0: 50, u1: 170, v0: 0, v1: 85 });
    expect(rects).toContainEqual({ u0: 50, u1: 170, v0: 225, v1: 270 });
  });

  it("балкон — до пола, без подоконника; портал — без полотна", () => {
    const b = openingIR({ kind: "balcony", wall: "west", offsetCm: 0, widthCm: 90 }, H);
    expect(b.cut.bottom).toBe(0);
    expect(b.cut.top).toBe(220);
    expect(b.boxes.some((x) => x.role === "sill")).toBe(false);
    const p = openingIR({ kind: "opening", wall: "east", offsetCm: 0, widthCm: 100 }, H);
    expect(p.boxes.every((x) => x.role === "casing")).toBe(true);
  });

  it("распахнутая дверь уходит в комнату у своей петли; наружу — за стену; закрытая — в плоскости стены", () => {
    const leafTipZ = (o: Parameters<typeof openingIR>[0], entrance = false) => {
      const ir = openingIR(o, { ...H, entrance });
      const g = ir.groups.leaf!;
      const leafW = ir.boxes.find((x) => x.role === "leaf")!.w;
      const r = (g.rotYDeg * Math.PI) / 180;
      return { x: g.x + Math.cos(r) * leafW, z: g.z - Math.sin(r) * leafW };
    };
    const base = { kind: "door" as const, wall: "south" as const, offsetCm: 100, widthCm: 90 };
    const inLeft = leafTipZ(base);
    expect(inLeft.z).toBeGreaterThan(70);
    expect(inLeft.x).toBeLessThan(110);
    const inRight = leafTipZ({ ...base, hinge: "right" });
    expect(inRight.z).toBeGreaterThan(70);
    expect(inRight.x).toBeGreaterThan(180);
    expect(leafTipZ({ ...base, swingCm: 0 }).z).toBeLessThan(-70);
    expect(Math.abs(leafTipZ(base, true).z)).toBeLessThan(0.01);
  });

  it("закрытое полотно заходит под коробку со всех сторон — щели, сквозь которую видно улицу, нет (demo-20 Б6)", () => {
    for (const hinge of ["left", "right"] as const) {
      const ir = openingIR({ kind: "door", wall: "south", offsetCm: 100, widthCm: 90, hinge }, { ...H, entrance: true });
      const g = ir.groups.leaf!;
      const leaf = ir.boxes.find((x) => x.role === "leaf")!;
      const casings = ir.boxes.filter((x) => x.role === "casing");
      const ends = [g.x, g.x + Math.cos((g.rotYDeg * Math.PI) / 180) * leaf.w].sort((a, b) => a - b);
      const jambs = casings.filter((x) => x.h > x.w).map((x) => [x.x - x.w / 2, x.x + x.w / 2]).sort((a, b) => a[0]! - b[0]!);
      const head = casings.find((x) => x.w > x.h)!;
      expect(ends[0]!).toBeLessThanOrEqual(jambs[0]![1]!);                     // у петли — под левой стойкой
      expect(ends[1]!).toBeGreaterThanOrEqual(jambs[1]![0]!);                  // у ручки — под правой стойкой
      expect(leaf.h).toBeGreaterThanOrEqual(head.y - head.h / 2);              // верх — под перекладиной
    }
  });

  it("закрытая дверь смотрит в комнату филёнками и ручкой при любых петлях — гладкой плиты на белой стене нет (T-20261110-16/4)", () => {
    for (const hinge of ["left", "right"] as const) {
      const ir = openingIR({ kind: "door", wall: "north", offsetCm: 100, widthCm: 80, hinge }, { ...H, entrance: true });
      const g = ir.groups.leaf!;
      expect(g.rotYDeg).toBe(0);                                                 // без разворота: локальная +Z = внутрь комнаты
      // филёнки и ручка — с обеих сторон полотна: две филёнки и ручка (розетка, шейка, рычаг) смотрят в комнату (+Z)
      const front = ir.boxes.filter((x) => (x.role === "panel" || x.role === "handle") && x.z > 0);
      expect(front.length).toBe(5);
      expect(ir.boxes.filter((x) => (x.role === "panel" || x.role === "handle") && x.z < 0).length).toBe(5);
      const leaf = ir.boxes.find((x) => x.role === "leaf")!;
      const handle = ir.boxes.find((x) => x.role === "handle")!;
      // ручка — у свободного края: петли у u0 — у u1, и наоборот
      expect(hinge === "left" ? handle.x > leaf.w / 2 : handle.x < leaf.w / 2).toBe(true);
    }
  });

  it("двустворчатая: дуга в данных — половина ширины → две створки во весь проём, ручки у середины; одинарная — как была", () => {
    const o = { kind: "door" as const, wall: "north" as const, offsetCm: 127.2, widthCm: 153.2, swingCm: 77 };
    for (const entrance of [true, false]) {
      const ir = openingIR(o, { ...H, entrance });
      expect(Object.keys(ir.groups).sort()).toEqual(["leaf", "leaf2"]);
      const leaves = ir.boxes.filter((x) => x.role === "leaf");
      expect(leaves.map((x) => x.group)).toEqual(["leaf", "leaf2"]);
      expect(leaves[0]!.w + leaves[1]!.w).toBeCloseTo(153.2 - 5 - DOOR_MEET_GAP_CM, 5);
      if (entrance) {
        const [a, c] = [ir.groups.leaf!, ir.groups.leaf2!];
        expect(a.x).toBeCloseTo(127.2 + 2.5, 5);
        expect(c.x).toBeCloseTo(127.2 + 153.2 / 2 + DOOR_MEET_GAP_CM / 2, 5);   // вторая — от притвора до правой стойки
        const hs = ir.boxes.filter((x) => x.role === "handle" && x.w > 10);
        expect(hs.map((x) => (x.group === "leaf" ? a.x + x.x : c.x + x.x)).every((u) => Math.abs(u - (127.2 + 76.6)) < 12)).toBe(true);
      }
    }
    expect(Object.keys(openingIR({ ...o, swingCm: 153.2 }, { ...H, entrance: true }).groups)).toEqual(["leaf"]);
    expect(Object.keys(openingIR({ ...o, swingCm: 0 }, { ...H, entrance: true }).groups)).toEqual(["leaf"]);
  });

  // T-20261112-35 (владелец 12.11, TG 1733 «двери странные»): одна плита без щели, ручки — плоские чёрные бруски
  describe("вид полотна (T-20261112-35)", () => {
    const dbl = { kind: "door" as const, wall: "south" as const, offsetCm: 100, widthCm: 150, swingCm: 75 };
    const one = { kind: "door" as const, wall: "south" as const, offsetCm: 100, widthCm: 90, swingCm: 90 };
    const span = (ir: ReturnType<typeof openingIR>, grp: string) => {
      const g = ir.groups[grp]!;
      const lf = ir.boxes.find((x) => x.role === "leaf" && x.group === grp)!;
      return [g.x, g.x + lf.w];
    };

    it("закрытая двустворчатая: между створками зазор 3–4 мм, в нём тёмный шов во всю высоту", () => {
      const ir = openingIR(dbl, { ...H, entrance: true });
      const [, aEnd] = span(ir, "leaf");
      const [cStart] = span(ir, "leaf2");
      expect(cStart! - aEnd!).toBeGreaterThanOrEqual(0.3);
      expect(cStart! - aEnd!).toBeLessThanOrEqual(0.4 + 1e-9);
      const mid = ir.boxes.find((x) => x.role === "seam" && x.h > 100 && Math.abs(x.x - 175) < 0.01)!;
      expect(mid.material).toBe("gap");
      expect(mid.w).toBeCloseTo(cStart! - aEnd!, 6);
      expect(mid.d).toBeGreaterThan(4);                                           // виден с обеих сторон полотна
    });

    it("закрытое полотно — тёмный шов по стойкам и перекладине коробки; у распахнутого швов нет", () => {
      for (const o of [one, dbl]) {
        const shut = openingIR(o, { ...H, entrance: true });
        const seams = shut.boxes.filter((x) => x.role === "seam");
        expect(seams.length).toBe(o === dbl ? 4 : 3);
        const jambs = shut.boxes.filter((x) => x.role === "casing" && x.h > x.w);
        expect(seams.some((s) => Math.abs(s.x - s.w / 2 - (jambs[0]!.x + jambs[0]!.w / 2)) < 1e-6)).toBe(true);
        expect(seams.some((s) => Math.abs(s.x + s.w / 2 - (jambs[1]!.x - jambs[1]!.w / 2)) < 1e-6)).toBe(true);
        expect(openingIR(o, H).boxes.some((x) => x.role === "seam")).toBe(false);
      }
    });

    it("филёнки симметричны на каждой створке, с обеих сторон полотна", () => {
      const ir = openingIR(dbl, { ...H, entrance: true });
      for (const grp of ["leaf", "leaf2"]) {
        const lf = ir.boxes.find((x) => x.role === "leaf" && x.group === grp)!;
        const ps = ir.boxes.filter((x) => x.role === "panel" && x.group === grp);
        expect(ps.length).toBe(4);
        expect(ps.every((p) => Math.abs(p.x - lf.w / 2) < 1e-9)).toBe(true);
      }
    });

    it("ручка-нажим: розетка на 100 см от пола у свободного края, рычаг повёрнут к петлям, с обеих сторон; у пары — у притвора", () => {
      for (const [o, entrance] of [[one, true], [one, false], [dbl, true], [dbl, false]] as const) {
        const ir = openingIR({ ...o, hinge: "left" }, { ...H, entrance });
        for (const grp of Object.keys(ir.groups)) {
          const lf = ir.boxes.find((x) => x.role === "leaf" && x.group === grp)!;
          const hs = ir.boxes.filter((x) => x.role === "handle" && x.group === grp);
          expect(hs.length).toBe(6);
          expect(hs.every((h) => h.y === DOOR_HANDLE_Y_CM)).toBe(true);
          const roses = hs.filter((h) => h.w > 5 && h.h > 5);
          const levers = hs.filter((h) => h.w > 10);
          expect(roses.map((r) => Math.sign(r.z)).sort()).toEqual([-1, 1]);
          // свободный край створки в её осях: у закрытой второй створки пары (петли справа) — x = 0, иначе — x = ширина
          const freeAt0 = grp === "leaf2" && entrance;
          // вылет — от видимого края: у одностворчатой край уходит под стойку на 2,5 см, у притвора пары виден весь
          for (const r of roses) expect(Math.abs(r.x - (freeAt0 ? 0 : lf.w))).toBeCloseTo(o === one ? 8.5 : 6, 6);
          for (const l of levers) expect(freeAt0 ? l.x > roses[0]!.x : l.x < roses[0]!.x).toBe(true);
        }
      }
    });

    it("коробок в проёме не больше, чем примет серверный кадр (`opening_ir.py:MAX_BOXES` = 40)", () => {
      expect(openingIR(dbl, { ...H, entrance: true }).boxes.length).toBeLessThanOrEqual(40);
    });
  });
});

describe("вид из окна (demo-04 п.5)", () => {
  const view = { assetId: "yard", horizon01: 0.35, aspect: 1600 / 1072 };
  const win = { kind: "window" as const, wall: "west" as const, offsetCm: 105, widthCm: 150, sillCm: 85, heightCm: 150 };

  it("плоскость вида перекрывает вырез с запасом, не выходит за конец стены и середину простенка", () => {
    const ir = openingIR(win, { wallHeightCm: 270, view, viewRoomLo: 105, viewRoomHi: 20 });
    const bd = ir.backdrop!;
    expect(bd.assetId).toBe("yard");
    expect(bd.u0).toBeLessThan(ir.cut.u0);
    expect(bd.u1).toBeCloseTo(ir.cut.u1 + 20, 3); // справа — только до середины простенка
    expect(bd.bottom).toBeLessThan(ir.cut.bottom);
    expect(bd.top).toBeGreaterThan(ir.cut.top);
    for (const k of ["u0", "u1", "v0", "v1"] as const) {
      expect(bd.uv[k]).toBeGreaterThanOrEqual(0);
      expect(bd.uv[k]).toBeLessThanOrEqual(1);
    }
  });

  it("горизонт картинки — на уровне глаз 155 см", () => {
    const bd = openingIR(win, { wallHeightCm: 270, view }).backdrop!;
    // высота точки картинки с v = 1 − horizon01 (горизонт): по линейной развёртке uv → высота плоскости
    const vH = 1 - view.horizon01;
    const y = bd.bottom + ((vH - bd.uv.v0) / (bd.uv.v1 - bd.uv.v0)) * (bd.top - bd.bottom);
    expect(y).toBeCloseTo(155, 1);
  });

  it("у двери и портала вида нет; без вида в опциях — нет плоскости", () => {
    expect(openingIR({ kind: "door", wall: "east", offsetCm: 0, widthCm: 90 }, { wallHeightCm: 270, view }).backdrop).toBeUndefined();
    expect(openingIR(win, { wallHeightCm: 270 }).backdrop).toBeUndefined();
  });

  it("места для вида: до концов стены и середины простенка между окнами", () => {
    const r = viewRooms([{ offsetCm: 50, widthCm: 100 }, { offsetCm: 250, widthCm: 100 }], 400);
    expect(r[0]).toEqual({ lo: 50, hi: 50 });
    expect(r[1]).toEqual({ lo: 50, hi: 50 });
  });
});

describe("обжитая коробка (demo-04 п.6)", () => {
  it("плинтус идёт по низу кусков стены и прерывается у двери; карниз — над окном, шире его", () => {
    const door = { kind: "door" as const, wall: "south" as const, offsetCm: 100, widthCm: 90 };
    const win = { kind: "window" as const, wall: "south" as const, offsetCm: 250, widthCm: 120, sillCm: 85, heightCm: 140 };
    const rects = irWallRects(400, 270, [door, win]);
    const cut = openingIR(win, { wallHeightCm: 270 }).cut;
    const boxes = wallFixturesIR(rects, [cut], 270);
    const sk = boxes.filter((b) => b.role === "skirting");
    // куски с низом: до двери, между дверью и окном, под окном, после окна — у двери плинтуса нет
    expect(sk.length).toBe(4);
    expect(sk.every((b) => b.x + b.w / 2 <= 100 + 0.01 || b.x - b.w / 2 >= 190 - 0.01)).toBe(true);
    const rod = boxes.find((b) => b.role === "cornice" && b.w > 50)!;
    expect(rod.w).toBeGreaterThan(cut.u1 - cut.u0);
    expect(rod.y).toBeGreaterThan(cut.top);
    expect(rod.y).toBeLessThan(270);
  });
  it("светильник — по центру комнаты у потолка", () => {
    const [lamp] = ceilingLampIR(439, 325, 270);
    expect(lamp!.x).toBeCloseTo(219.5, 3);
    expect(lamp!.z).toBeCloseTo(162.5, 3);
    expect(lamp!.y + lamp!.h / 2).toBeLessThanOrEqual(270);
  });
});

// УГОЛ ОТКРЫТОЙ ДВЕРИ В 3D (T-20261209-04 п.7, владелец TG 3922): по умолчанию ≈99° как всегда (эталон выше не меняется), страница этажей просит 30°
describe("угол открытой двери (setDoorLeafDeg)", () => {
  const H2 = { wallHeightCm: 260 };
  /** Угол полотна к закрытому положению (вдоль стены от петли в сторону проёма), градусы; z со знаком: внутрь комнаты +. */
  const openAngle = (o: Parameters<typeof openingIR>[0]) => {
    const ir = openingIR(o, H2);
    const g = ir.groups.leaf!;
    const leafW = ir.boxes.find((x) => x.role === "leaf")!.w;
    const r = (g.rotYDeg * Math.PI) / 180;
    const dx = Math.cos(r) * leafW;
    const dz = -Math.sin(r) * leafW;
    const toward = o.hinge === "right" ? -dx : dx;
    return { deg: (Math.atan2(Math.abs(dz), toward) * 180) / Math.PI, inside: dz > 0 };
  };
  const base = { kind: "door" as const, wall: "south" as const, offsetCm: 100, widthCm: 90 };
  afterEach(() => setDoorLeafDeg(null));

  it("без переключателя — как раньше: ≈99° от закрытого положения, обе петли", () => {
    expect(getDoorLeafDeg()).toBe(DEFAULT_DOOR_LEAF_DEG);
    expect(openAngle(base).deg).toBeCloseTo(99, 5);
    expect(openAngle({ ...base, hinge: "right" }).deg).toBeCloseTo(99, 5);
  });

  it("30° — для обеих петель и обеих сторон открывания; сторона не меняется", () => {
    setDoorLeafDeg(30);
    for (const hinge of [undefined, "right"] as const) {
      const a = openAngle({ ...base, hinge });
      expect(a.deg).toBeCloseTo(30, 5);
      expect(a.inside).toBe(true);                                             // в комнату
      const out = openAngle({ ...base, hinge, swingCm: 0 });
      expect(out.deg).toBeCloseTo(30, 5);
      expect(out.inside).toBe(false);                                          // наружу
    }
  });

  it("двустворчатая — обе створки под 30°; закрытая входная — без поворота; мусор в переключателе — как раньше", () => {
    setDoorLeafDeg(30);
    const ir = openingIR({ ...base, widthCm: 180, swingCm: 90 }, H2);
    expect(Math.abs(ir.groups.leaf!.rotYDeg)).toBeCloseTo(30, 5);
    expect(Math.abs(ir.groups.leaf2!.rotYDeg)).toBeCloseTo(150, 5);            // петли у другого края: полотно построено «навстречу»
    expect(openingIR(base, { ...H2, entrance: true }).groups.leaf!.rotYDeg).toBe(0);
    setDoorLeafDeg(Number.NaN);
    expect(getDoorLeafDeg()).toBe(DEFAULT_DOOR_LEAF_DEG);
    setDoorLeafDeg(500);
    expect(getDoorLeafDeg()).toBe(DEFAULT_DOOR_LEAF_DEG);
  });
});

// СТВОРКИ ПО РЕЖИМУ КАМЕРЫ (приёмка проходов, советник 10.12): в «Прогулке» межкомнатные двери открыты широко (камера идёт сквозь проём),
// на видах сверху и фото — на угле страницы (30°). Одно правило для всех створок: сцена построена на 30°, `poseDoorLeaves` ставит любой угол.
describe("створки по режиму камеры (walkDoorLeafDeg, poseDoorLeaves)", () => {
  const H2 = { wallHeightCm: 260 };
  const base = { kind: "door" as const, wall: "south" as const, offsetCm: 100, widthCm: 90 };
  const doors = [base, { ...base, hinge: "right" as const }, { ...base, swingCm: 0 }, { ...base, hinge: "right" as const, swingCm: 0 }, { ...base, widthCm: 180, swingCm: 90 }];
  const leafYaw = (g: THREE.Object3D): number[] => { const r: number[] = []; g.traverse((o) => { if (o.userData.leaf) r.push(Math.round((o.rotation.y * 180) / Math.PI * 1e6) / 1e6); }); return r; };
  const irYaw = (o: Parameters<typeof openingIR>[0]): number[] => Object.values(openingIR(o, H2).groups).map((g) => g.rotYDeg).filter((d) => d !== 0);
  afterEach(() => setDoorLeafDeg(null));

  it("угол прогулки: не уже 90° — на странице 30° это прежние 99°, широкий угол страницы не трогаем", () => {
    expect(walkDoorLeafDeg()).toBe(DEFAULT_DOOR_LEAF_DEG);
    setDoorLeafDeg(30);
    expect(walkDoorLeafDeg()).toBe(DEFAULT_DOOR_LEAF_DEG);
    expect(getDoorLeafDeg()).toBe(30);
    setDoorLeafDeg(89);
    expect(walkDoorLeafDeg()).toBe(DEFAULT_DOOR_LEAF_DEG);
    setDoorLeafDeg(90);
    expect(walkDoorLeafDeg()).toBe(90);
    setDoorLeafDeg(110);
    expect(walkDoorLeafDeg()).toBe(110);
  });

  it("сцена на 30°: в прогулке каждая створка (обе петли, обе стороны, двустворчатая) стоит так же, как построенная сразу на 99°; сверху — снова 30°", () => {
    for (const o of doors) {
      setDoorLeafDeg(30);
      const g = meshesFromIR(openingIR(o, H2));
      const at30 = leafYaw(g);
      expect(at30, JSON.stringify(o)).toEqual(irYaw(o));
      poseDoorLeaves(g, walkDoorLeafDeg());
      setDoorLeafDeg(null);
      expect(leafYaw(g), JSON.stringify(o)).toEqual(irYaw(o));
      poseDoorLeaves(g, 30);
      expect(leafYaw(g), JSON.stringify(o)).toEqual(at30);
    }
  });

  it("закрытая входная створка (поворот 0) не двигается", () => {
    setDoorLeafDeg(30);
    const g = meshesFromIR(openingIR(base, { ...H2, entrance: true }));
    poseDoorLeaves(g, 99);
    expect(leafYaw(g)).toEqual([]);
    let moved = 0;
    g.traverse((o) => { if (o.rotation.y !== 0) moved += 1; });
    expect(moved).toBe(0);
  });
});
