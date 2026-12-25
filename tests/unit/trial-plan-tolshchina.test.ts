import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z112 (владелец TG 4336/4338/4346–4356): правка плана на /try не меняет толщину стен; «одна стена = прямой кусок до угла / проёма»; на стыках нет выступов.
// Плоскость — квартира владельца (фикстура `tests/fixtures/plan-tolshchina-z112.json`: комнаты и кольца стен из ответа нейросети, проёмы).
// Код — прямо из `flat215-demo/index.html`: `trWallsEdited` (перестройка стен после правки) и `trWallPiece` / `trWallMove` (блок TRED PURE).
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string) => {
  const i = html.indexOf(from);
  if (i < 0) throw new Error("нет в странице: " + from);
  return html.slice(i, html.indexOf(to, i));
};

type Pt = [number, number];
type Strip = { win: boolean; rings: Pt[][] };
type PRoom = { id: string; poly: Pt[] };
type Op = { kind: string; pts: Pt[] };
const FX = JSON.parse(readFileSync("tests/fixtures/plan-tolshchina-z112.json", "utf8")) as { trWalls: Strip[]; rooms: PRoom[]; ops: Op[] };

const trInPoly = new Function(`${cut("function trInPoly(", "\n}")}\n}\nreturn trInPoly;`)() as (p: Pt, ring: Pt[]) => boolean;
// толщина новой стены — ОДНО число на план и 3D (plan-editor.json:split_wall_cm; сервер: room_edits.SPLIT_WALL_CM, tests/floorplan/test_room_edits_razrez.py)
const SPLIT_CM = (JSON.parse(readFileSync("tools/scout/rules/plan-editor.json", "utf8")) as { split_wall_cm: number }).split_wall_cm;
const G = new Function("trInPoly", "TRED", cut("let TR_H0=null;", "\n// схема плана заново") + "\nreturn {trWallsEdited, trGapBand};")(trInPoly, { split_wall_cm: SPLIT_CM }) as {
  trWallsEdited: (rooms: PRoom[], L0: { walls: Strip[]; rooms: PRoom[] }) => Strip[];
  trGapBand: (inW: (p: Pt) => boolean, a: Pt, b: Pt, t0: number) => { GT: number; sh: number; off: number };
};
const trWallsEdited = G.trWallsEdited;
const head = cut("const TRE_TXT={", "const TRE_KEY=");
const P = new Function("window", `${head}\n;return {trWallPiece, trWallFrom, trWallMove, trWallEndWall};`)({}) as Record<string, any>;

const L0 = { rooms: FX.rooms, walls: FX.trWalls };
const inU = (W: Strip[], p: Pt) => W.some((w) => w.rings.filter((k) => trInPoly(p, k)).length % 2 === 1);

// толщина стены в точке оси `p` с нормалью `n`: сплошной кусок материала вокруг оси (до 0,8 м в каждую сторону)
const thick = (W: Strip[], p: Pt, n: Pt) => {
  let sum = 0;
  for (const sg of [-1, 1]) {
    let s = 0, ok = inU(W, p);
    if (!ok) { for (let q = 0.01; q <= 0.03 && !ok; q += 0.01) ok = inU(W, [p[0] + n[0] * sg * q, p[1] + n[1] * sg * q]); }
    if (!ok) continue;
    while (s < 0.8 && inU(W, [p[0] + n[0] * sg * (s + 0.01), p[1] + n[1] * sg * (s + 0.01)])) s += 0.01;
    sum += s;
  }
  return +sum.toFixed(2);
};

// пробные точки: середина и четверти каждого ребра комнаты длиной ≥ 0,6 м, не у проёма
const opNear = (p: Pt, d: number) => FX.ops.some((o) => {
  const a = o.pts[0] as Pt, b = o.pts[1] as Pt, dx = b[0] - a[0], dy = b[1] - a[1], L2 = dx * dx + dy * dy || 1;
  const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2));
  return Math.hypot(p[0] - (a[0] + dx * t), p[1] - (a[1] + dy * t)) <= d;
});
type Sample = { room: string; p: Pt; n: Pt; tag: string };
const samples = (rooms: PRoom[]): Sample[] => {
  const out: Sample[] = [];
  rooms.forEach((r) => r.poly.forEach((a, i) => {
    const b = r.poly[(i + 1) % r.poly.length] as Pt, L = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (L < 0.6) return;
    const ux = (b[0] - a[0]) / L, uy = (b[1] - a[1]) / L;
    [0.25, 0.5, 0.75].forEach((t) => {
      const p: Pt = [a[0] + ux * L * t, a[1] + uy * L * t];
      if (!opNear(p, 0.25)) out.push({ room: r.id, p, n: [uy, -ux], tag: `${r.id}#${i}@${t}` });
    });
  }));
  return out;
};
const SM = samples(FX.rooms);
// сколько их и что толщина у исходных стен в них есть
const ORIG = SM.map((s) => ({ s, t: thick(FX.trWalls, s.p, s.n) })).filter((x) => x.t >= 0.02 && x.t <= 0.6);

// кого нельзя сравнивать с исходной толщиной: точки внутри области правки
type Box = [number, number, number, number];
const inBox = (p: Pt, b: Box) => p[0] >= b[0] && p[0] <= b[1] && p[1] >= b[2] && p[1] <= b[3];
const diffs = (W: Strip[], skip?: Box, tol = 0.02) =>
  ORIG.filter((x) => !(skip && inBox(x.s.p, skip))).map((x) => ({ tag: x.s.tag, was: x.t, now: thick(W, x.s.p, x.s.n) })).filter((d) => Math.abs(d.was - d.now) > tol + 1e-9);

// сетка 2 см: площадь стен, что есть в `A`, но нет в `B` (кроме окрестности проёмов и области правки)
const areaOnly = (A: Strip[], B: Strip[], skip?: Box) => {
  const S = 0.02; let m2 = 0;
  for (let y = -0.5; y < 13.9; y += S) for (let x = -0.5; x < 10; x += S) {
    const p: Pt = [x + S / 2, y + S / 2];
    if (!inU(A, p) || inU(B, p) || opNear(p, 0.16) || (skip && inBox(p, skip))) continue;
    m2 += S * S;
  }
  return +m2.toFixed(3);
};

describe("Z112 · после правки плана толщина каждой стены прежняя", () => {
  it("фикстура: есть что сравнивать — десятки точек на стенах разной толщины", () => {
    expect(ORIG.length).toBeGreaterThan(40);
    expect(new Set(ORIG.map((x) => x.t)).size).toBeGreaterThanOrEqual(3);   // наружные, перегородки, коридор — не одна толщина
  });

  it("пустая перестройка (правки нет): толщина в каждой точке как в ответе нейросети, выступов нет", () => {
    const W = trWallsEdited(FX.rooms, L0);
    expect(diffs(W)).toEqual([]);
    expect(areaOnly(W, FX.trWalls)).toBeLessThan(0.05);   // нет лишнего материала вне проёмов (раньше +1,3 м²)
    expect(areaOnly(FX.trWalls, W)).toBeLessThan(0.1);
  });

  // «Двигать стену» кусок кухни — гостиной (правая стена, от двери кухни до нижнего угла) на 15 см — как у владельца, TG 4343
  const asPanel = (r: PRoom) => {
    const xs = r.poly.map((p) => p[0] * 100), ys = r.poly.map((p) => p[1] * 100), x = Math.min(...xs), y = Math.min(...ys);
    return { id: r.id, bbox: { x, y, w: Math.max(...xs) - x, d: Math.max(...ys) - y }, contour: r.poly.map((p) => [p[0] * 100, p[1] * 100] as Pt), areaM2: 0 };
  };
  const OPS = FX.ops.map((o) => {
    const a = o.pts[0] as Pt, b = o.pts[1] as Pt;
    return { kind: o.kind, c: [((a[0] + b[0]) / 2) * 100, ((a[1] + b[1]) / 2) * 100] as Pt, widthCm: Math.hypot(b[0] - a[0], b[1] - a[1]) * 100 };
  });
  const PANEL = FX.rooms.map(asPanel);
  const EDGE = { a: [397, 309] as Pt, u: [0, 1] as Pt, L: 714 };
  const moved = (delta: number) => {
    const pc = P.trWallPiece(PANEL, OPS, EDGE, [397, 900], 45, 12);
    const r = P.trWallMove(PANEL, OPS, pc.wall, delta, { side_min_cm: 50, wall_gap_cm: 10 }, 45);
    expect(r.ok).toBe(true);
    const byId = new Map<string, { contour: Pt[] }>(r.rooms.map((q: { id: string; contour: Pt[] }) => [q.id, q]));
    return { pc, rooms: FX.rooms.map((q) => (byId.has(q.id) ? { id: q.id, poly: byId.get(q.id)!.contour.map((p) => [p[0] / 100, p[1] / 100] as Pt) } : q)) };
  };

  it("сдвинули кусок кухни на 15 см: он той же толщины, что стена выше и ниже; остальные стены не тронуты", () => {
    const { pc, rooms } = moved(15);
    expect(pc.ends).toEqual([{ type: "opening", i: expect.any(Number) }, { type: "corner" }]);
    expect(rooms.map((r) => r.poly.length).join()).not.toBe(FX.rooms.map((r) => r.poly.length).join());   // контур получил «уступы» — это нормально, их не лечим
    const W = trWallsEdited(rooms, L0);
    const was = thick(FX.trWalls, [3.97, 8.9], [1, 0]);
    expect(was).toBeGreaterThan(0.1);
    expect(thick(W, [4.12, 8.9], [1, 0])).toBeCloseTo(was, 1);   // сам кусок
    expect(thick(W, [3.97, 5.0], [1, 0])).toBeCloseTo(thick(FX.trWalls, [3.97, 5.0], [1, 0]), 1);   // выше двери
    expect(diffs(W, [3.8, 4.3, 7.3, 10.4])).toEqual([]);   // все остальные стены квартиры — как были
    expect(areaOnly(W, FX.trWalls, [3.8, 4.3, 7.3, 10.4])).toBeLessThan(0.05);   // на стыках спален нет выступов
  });

  it("толщина новой стены на плане = split_wall_cm из plan-editor.json = число страницы (то же берёт 3D: Z112 ч.6)", () => {
    expect(SPLIT_CM).toBeGreaterThan(0);
    expect(html).toMatch(new RegExp(`split_wall_cm:${SPLIT_CM}\\b`));   // зеркало TRED на странице совпало с файлом правил
    expect(cut("let TR_H0=null;", "\n// схема плана заново")).toContain("TRED.split_wall_cm");   // новые рёбра берут число оттуда, не считают своё
  });

  it("«+ Стена»: новая перегородка в гостиной получает толщину split_wall_cm (как в 3D); прежние стены не меняются", () => {
    const living = FX.rooms.find((r) => r.id === "living")!;
    const A: PRoom = { id: "living", poly: [[0, 3.09], [2.0, 3.09], [2.0, 10.23], [0, 10.23]] };
    const B: PRoom = { id: "living-2", poly: [[2.0, 3.09], [3.97, 3.09], [3.97, 10.23], [2.0, 10.23]] };
    expect(living.poly.length).toBe(4);
    const W = trWallsEdited(FX.rooms.filter((r) => r.id !== "living").concat([A, B]), L0);
    const part = thick(W, [2.0, 6.0], [1, 0]);
    expect(Math.abs(part - SPLIT_CM / 100)).toBeLessThanOrEqual(0.015);   // 1 см допуск разбивки по кольцам; 3D кладёт ровно split_wall_cm
    expect(diffs(W, [1.9, 2.1, 3.0, 10.3])).toEqual([]);
  });

  // стенд 25.12 (r6): перегородка поперёк комнаты, чьи ПАРАЛЛЕЛЬНЫЕ стены далеко (наружная 20 см): новая стена брала толщину самой близкой параллельной стены ЭТОЙ ЖЕ комнаты — 20 вместо 12
  it("«+ Стена» поперёк гостиной (ось y=6 м): толщина split_wall_cm, а не как у дальней наружной стены (в любой из двух половин оставлен id «living»)", () => {
    const top: PRoom = { id: "top", poly: [[0, 3.09], [3.97, 3.09], [3.97, 6.0], [0, 6.0]] };
    const bot: PRoom = { id: "bot", poly: [[0, 6.0], [3.97, 6.0], [3.97, 10.23], [0, 10.23]] };
    const outer = thick(FX.trWalls, [2.0, 3.09], [0, 1]);   // стена за дальним краем — заведомо не 12 см
    expect(Math.abs(outer - SPLIT_CM / 100)).toBeGreaterThan(0.03);
    for (const keep of ["top", "bot"]) {
      const rooms = [{ ...top, id: keep === "top" ? "living" : "top" }, { ...bot, id: keep === "bot" ? "living" : "bot" }];
      const W = trWallsEdited(FX.rooms.filter((r) => r.id !== "living").concat(rooms), L0);
      const part = thick(W, [2.0, 6.0], [0, 1]);
      expect({ keep, ok: Math.abs(part - SPLIT_CM / 100) <= 0.015, part }).toEqual({ keep, ok: true, part });
      expect(diffs(W, [0, 3.97, 5.9, 6.1])).toEqual([]);   // остальные стены — как были
    }
  });

  it("удалили комнату (санузел 2): стены остальных комнат прежней толщины", () => {
    const rooms = FX.rooms.filter((r) => r.id !== "bathroom-2");
    const W = trWallsEdited(rooms, L0);
    const keep = new Set(rooms.map((r) => r.id));
    const bad = ORIG.filter((x) => keep.has(x.s.room)).map((x) => ({ tag: x.s.tag, was: x.t, now: thick(W, x.s.p, x.s.n) })).filter((d) => d.now > 0 && Math.abs(d.was - d.now) > 0.02);
    expect(bad).toEqual([]);
  });
});

describe("Z112 · проём чистый: светлая линия закрывает стену целиком, «перегородки» поперёк не остаётся", () => {
  const rect = (x0: number, x1: number, y0: number, y1: number): Strip => ({ win: false, rings: [[[x0, y0], [x1, y0], [x1, y1], [x0, y1]]] });
  // линия проёма: центр на оси + сдвиг `sh` по нормали (−uy, ux), ширина `GT`; закрывает ли она стену на отрезке проёма
  const covered = (W: Strip[], a: Pt, b: Pt, t0: number) => {
    const g = G.trGapBand((p) => inU(W, p), a, b, t0), L = Math.hypot(b[0] - a[0], b[1] - a[1]), ux = (b[0] - a[0]) / L, uy = (b[1] - a[1]) / L, nx = -uy, ny = ux;
    const left: number[] = [];
    for (let t = 0.2; t <= 0.801; t += 0.1) for (const sg of [-1, 1]) {   // от оси в обе стороны подряд до первой пустоты (концы проёма лежат на поперечных стенах — их не берём)
      const at = (s: number): Pt => [a[0] + ux * L * t + nx * sg * s, a[1] + uy * L * t + ny * sg * s];
      let s0 = 0; while (s0 <= 0.02 && !inU(W, at(s0 + 0.0025))) s0 += 0.005;
      if (s0 > 0.02) continue;
      let e = 0; while (e < 0.8 && inU(W, at(e + 0.0025))) e += 0.005;
      const edge = sg > 0 ? g.sh + g.GT / 2 : -(g.sh - g.GT / 2);   // край линии со стороны sg, от оси
      if (e > edge + 0.002) left.push(+e.toFixed(3));   // кусок стены вне линии — «перегородка»
    }
    return { g, left };
  };
  it("толстая (40 см) несимметричная стена: линия закрывает обе грани (раньше предел 25 см с каждой стороны оставлял полоску)", () => {
    const W = [rect(-1, 3, -0.08, 0.32)];   // ось y=0: 8 см вниз, 32 см вверх
    const { g, left } = covered(W, [0.5, 0], [1.5, 0], 0.09);
    expect(left).toEqual([]);
    expect(g.GT).toBeLessThanOrEqual(0.4 + 0.05);   // не шире стены: пол комнаты на тонкой стороне не белим
  });
  it("стена толще в одном месте проёма (ступень по ходу линии) — закрыта вся", () => {
    const W = [rect(-1, 1.0, -0.06, 0.06), rect(1.0, 3, -0.06, 0.22)];
    expect(covered(W, [0.5, 0], [1.5, 0], 0.09).left).toEqual([]);
  });
  it("все двери и окна квартиры владельца в стенах после перестройки — закрыты целиком", () => {
    const W = trWallsEdited(FX.rooms, L0);
    for (const o of FX.ops) {
      const a = o.pts[0] as Pt, b = o.pts[1] as Pt;
      expect({ op: a.join(), left: covered(W, a, b, 0.09).left }).toEqual({ op: a.join(), left: [] });
    }
  });
});

describe("Z112 · одна стена = прямой кусок от угла / проёма до следующего", () => {
  const rooms = FX.rooms.map((r) => {
    const xs = r.poly.map((p) => p[0] * 100), ys = r.poly.map((p) => p[1] * 100), x = Math.min(...xs), y = Math.min(...ys);
    return { id: r.id, bbox: { x, y, w: Math.max(...xs) - x, d: Math.max(...ys) - y }, contour: r.poly.map((p) => [p[0] * 100, p[1] * 100] as Pt), areaM2: 0 };
  });
  const ops = FX.ops.map((o) => {
    const a = o.pts[0] as Pt, b = o.pts[1] as Pt;
    return { kind: o.kind, c: [((a[0] + b[0]) / 2) * 100, ((a[1] + b[1]) / 2) * 100] as Pt, widthCm: Math.hypot(b[0] - a[0], b[1] - a[1]) * 100 };
  });
  it("пример владельца: правая стена кухни — кусок от двери до нижнего угла", () => {
    const pc = P.trWallPiece(rooms, ops, { a: [397, 309], u: [0, 1], L: 714 }, [397, 900], 45, 12);
    expect(pc.axis).toBe("x");
    expect(pc.lo).toBeCloseTo(750.5, 0);
    expect(pc.hi).toBeCloseTo(1023, 0);
    expect(pc.ends).toEqual([{ type: "opening", i: expect.any(Number) }, { type: "corner" }]);
  });

  it("по каждому ребру каждой комнаты: внутри куска нет ни угла, ни края проёма; куски стыкуются без наложения", () => {
    let pieces = 0;
    const seen = new Map<string, Set<string>>();
    for (const r of rooms) for (let i = 0; i < r.contour.length; i++) {
      const a = r.contour[i] as Pt, b = r.contour[(i + 1) % r.contour.length] as Pt, L = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (L < 30 || (Math.abs(b[0] - a[0]) > 0.5 && Math.abs(b[1] - a[1]) > 0.5)) continue;   // косые — отдельный путь
      const e = { a: [a[0], a[1]] as Pt, u: [(b[0] - a[0]) / L, (b[1] - a[1]) / L] as Pt, L };
      for (let t = 0.05; t < 1; t += 0.05) {
        const p: Pt = [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t], pc = P.trWallPiece(rooms, ops, e, p, 45, 12);
        if (pc.opening != null || pc.skew) continue;
        pieces++;
        const k = pc.axis === "y" ? 1 : 0, j = 1 - k;
        expect(p[j]).toBeGreaterThanOrEqual(pc.lo - 0.5); expect(p[j]).toBeLessThanOrEqual(pc.hi + 0.5);
        for (const q of rooms) for (const v of q.contour) if (Math.abs(v[k]! - pc.pos) <= 12) { expect(v[j]! <= pc.lo + 1 || v[j]! >= pc.hi - 1).toBe(true); }
        const key = `${pc.axis}${Math.round(pc.pos)}`;
        if (!seen.has(key)) seen.set(key, new Set());
        seen.get(key)!.add(`${Math.round(pc.lo)}-${Math.round(pc.hi)}`);
      }
    }
    expect(pieces).toBeGreaterThan(100);
    for (const [, set] of seen) {
      const arr = [...set].map((s) => s.split("-").map(Number) as [number, number]).sort((p, q) => p[0] - q[0]);
      for (let i = 1; i < arr.length; i++) expect(arr[i]![0]).toBeGreaterThanOrEqual(arr[i - 1]![1] - 1.5);   // куски одной линии не налезают друг на друга
    }
  });
});

describe("Z112 · «Удалить комнату»: наружная стена удалённой комнаты не худеет (стенд 25.12: у санузла верх 20 → 10 см)", () => {
  // Угол плана: маленькая комната `kl` (1,49 × 0,95 м) в левом верхнем углу, под ней санузел `sn`. Верх (y = 0) и левая сторона — наружные, 20 см;
  // перегородка между ними (y = 0,95) — 10 см. После «Удалить комнату» санузел забирает место удалённой: у него появляется верхнее ребро y = 0,
  // которого раньше у него не было. Толщину оно обязано взять с той же линии у удалённой комнаты (20), а не с ближайшей своей перегородки (10).
  const rect = (x0: number, y0: number, x1: number, y1: number): Strip => ({ win: false, rings: [[[x0, y0], [x1, y0], [x1, y1], [x0, y1]]] });
  const W0: Strip[] = [rect(-0.1, -0.1, 3.7, 0.1), rect(-0.1, -0.1, 0.1, 3.05), rect(0, 0.9, 1.94, 1.0), rect(1.84, 0.9, 2.04, 3.05), rect(-0.1, 2.855, 2.04, 3.05)];
  const kl: PRoom = { id: "kl", poly: [[0, 0], [1.49, 0], [1.49, 0.95], [0, 0.95]] };
  const sn: PRoom = { id: "sn", poly: [[0, 0.95], [1.94, 0.95], [1.94, 2.955], [0, 2.955]] };
  const L = { rooms: [kl, sn], walls: W0 };

  it("санузел после удаления комнаты: верхняя стена 20 см, как была у удалённой; перегородка и левая стена прежние", () => {
    const snAfter: PRoom = { id: "sn", poly: [[0, 0], [1.49, 0], [1.49, 0.95], [1.94, 0.95], [1.94, 2.955], [0, 2.955]] };
    const W = trWallsEdited([snAfter], L);
    expect(thick(W, [0.74, 0], [0, 1])).toBeCloseTo(0.2, 2);       // новое верхнее ребро — раньше брало 0,10 с перегородки y = 0,95
    expect(thick(W, [0, 2.0], [1, 0])).toBeCloseTo(0.2, 2);        // левая — как была
    expect(thick(W, [1.7, 0.95], [0, 1])).toBeCloseTo(0.1, 1);     // перегородка справа от удалённой — как была
  });

  it("сдвинутая стена по-прежнему берёт толщину со своей исходной линии (образец за 3 см и дальше — только своё освободившееся ребро)", () => {
    // перегородка y = 0,95 сдвинута на 0,3 м вниз: линия 0,95 свободна, образец — её же 10 см, а не наружные 20 см верха
    const snMoved: PRoom = { id: "sn", poly: [[0, 1.25], [1.94, 1.25], [1.94, 2.955], [0, 2.955]] };
    const klMoved: PRoom = { id: "kl", poly: [[0, 0], [1.49, 0], [1.49, 1.25], [0, 1.25]] };
    const W = trWallsEdited([klMoved, snMoved], L);
    expect(thick(W, [0.74, 1.25], [0, 1])).toBeCloseTo(0.1, 1);
    expect(thick(W, [0.74, 0], [0, 1])).toBeCloseTo(0.2, 1);
  });
});
