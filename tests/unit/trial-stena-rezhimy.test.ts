import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z57 (владелец TG 7196/7198/7199/7201/7205/7206): «Двигать стену» — переключатель «С соседними» (по умолчанию) / «Только эту».
// Код — прямо из `flat215-demo/index.html` (блок `TRED PURE` и куски вокруг).
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string): string => { const i = html.indexOf(from), j = html.indexOf(to, i + 1); return i >= 0 && j > i ? html.slice(i, j) : ""; };
const head = cut("const TRE_TXT={", "const TRE_KEY=");
const NAMES = ["TRED", "trWallFrom", "trWallOnly", "trWallMove", "trWallPiece", "trWallEndWall", "trContourArea", "trAreaOf", "tredFit"];
const L = new Function("window", `${head}\n;return {${NAMES.map((n) => `${n}: typeof ${n}==='undefined'?undefined:${n}`).join(",")}};`)({}) as Record<string, any>;

type Pt = [number, number];
const room = (id: string, x: number, y: number, w: number, d: number) => ({ id, bbox: { x, y, w, d }, contour: [[x, y], [x + w, y], [x + w, y + d], [x, y + d]] as Pt[], areaM2: (w * d) / 1e4 });
// кухня | гостиная: общая стена x = 300; под ними спальня | детская: общая стена x = 300 тоже
const A = room("a", 0, 0, 300, 200), B = room("b", 300, 0, 300, 200), C = room("c", 0, 200, 300, 200), D = room("d", 300, 200, 300, 200);
const lim = { side_min_cm: 50, wall_gap_cm: 10 }, near = 45;
const x = (r: { contour: Pt[] }) => r.contour.map((p) => p[0]).sort((m, n) => m - n);
const by = (r: { rooms: { id: string }[] }, id: string) => r.rooms.find((q) => q.id === id) as unknown as { contour: Pt[]; areaM2: number };

describe("Z57 · «Только эту»: тянется одна комната, соседи стоят (пустое место — как есть, без пометок)", () => {
  const edge = { a: [300, 0] as Pt, u: [0, 1] as Pt, L: 200 };
  it("«С соседними» (как было): обе комнаты едут вместе — стыка нет", () => {
    const w = L.trWallFrom([A, B], edge, 12), r = L.trWallMove([A, B], [], w, -40, lim, near);
    expect(r.ok).toBe(true);
    expect(x(by(r, "a"))).toEqual([0, 0, 260, 260]); expect(x(by(r, "b"))).toEqual([260, 260, 600, 600]);
  });
  it("«Только эту» (комната a): правый край a уходит на 40 см, b стоит — между ними 40 см пусто", () => {
    const w = L.trWallOnly(L.trWallFrom([A, B], edge, 12), "a"), r = L.trWallMove([A, B], [], w, -40, lim, near);
    expect(w.only).toBe(true); expect(w.edges).toEqual([{ room: "a", i: expect.any(Number) }]);
    expect(r.ok).toBe(true);
    expect(r.rooms.map((q: { id: string }) => q.id)).toEqual(["a"]);                 // b не тронута — её контур остаётся прежним
    expect(x(by(r, "a"))).toEqual([0, 0, 260, 260]);
    expect(r.areas[0].after).toBeCloseTo(r.areas[0].before - 0.4 * 2, 5);
  });
  it("«Только эту» в сторону соседа — отказ: на соседа не наезжаем", () => {
    const w = L.trWallOnly(L.trWallFrom([A, B], edge, 12), "a");
    expect(L.trWallMove([A, B], [], w, 40, lim, near)).toMatchObject({ ok: false, reason: "wall_gap" });
    const wb = L.trWallOnly(L.trWallFrom([A, B], edge, 12), "b");
    expect(L.trWallMove([A, B], [], wb, -40, lim, near)).toMatchObject({ ok: false, reason: "wall_gap" });
    expect(L.trWallMove([A, B], [], wb, 40, lim, near).ok).toBe(true);                // от соседа — можно
  });
  it("у стены одна комната (наружная) — «Только эту» ничего не меняет", () => {
    const w = L.trWallFrom([A, B], { a: [0, 0] as Pt, u: [0, 1] as Pt, L: 200 }, 12);
    expect(L.trWallOnly(w, "a")).toBe(w);
    expect(L.trWallOnly(L.trWallFrom([A, B], edge, 12), "zzz").only).toBeUndefined();
  });
});

describe("Z57 · конец стены сдвинут на 50 см в обоих режимах", () => {
  // стена y = 200 между a и c, кусок x 0…300; на правом конце стоит стена x = 300 (между a|b и c|d) — её тянут за «конец»
  const rooms = [A, B, C, D];
  const pc = L.trWallPiece(rooms, [], { a: [0, 200] as Pt, u: [1, 0] as Pt, L: 300 }, [150, 200], near, 12);
  const end = L.trWallEndWall(rooms, pc, 1, 12);
  it("конец куска — угол, за ним стена x = 300", () => {
    expect(end.axis).toBe("x"); expect(end.pos).toBe(300);
  });
  it("«С соседними»: стена в углу едет целиком, комнаты по обе стороны — вместе (на 50 см)", () => {
    const r = L.trWallMove(rooms, [], end, -50, lim, near);
    expect(r.ok).toBe(true);
    expect(x(by(r, "a"))).toEqual([0, 0, 250, 250]); expect(x(by(r, "b"))).toEqual([250, 250, 600, 600]);
  });
  it("«Только эту» (комната a): двигается только её ребро, b стоит", () => {
    const r = L.trWallMove(rooms, [], L.trWallOnly(end, "a"), -50, lim, near);
    expect(r.ok).toBe(true);
    expect(r.rooms.map((q: { id: string }) => q.id).sort()).toEqual(["a"]);
    expect(x(by(r, "a"))).toEqual([0, 0, 250, 250]);
  });
  it("«Только эту»: комната, которой нет на стене в углу, — стена как была (все рёбра)", () => {
    expect(L.trWallOnly(end, "zzz").edges.length).toBe(end.edges.length);
  });
});

describe("Z57 · страница: переключатель, тексты владельца, ручки концов несут выбор", () => {
  const cutSw = cut("const troWallOf=", "function troWallGrab(");
  const env = (one: boolean, wall: Record<string, unknown> = {}) => {
    const TRO = { wall: { room: "a", one, delta: 0, wall: { edges: [{ room: "a" }, { room: "b" }] }, ...wall }, drag: null, busy: false };
    const f = new Function("TRO", "escHtml", "trWallOnly", `${cutSw}; return {troWallModeHtml, troWallOf, troWallModeOn};`)(TRO, (s: string) => s, (w: unknown, r: string) => ({ only: r }));
    return { TRO, ...f };
  };
  it("кнопки «С соседними» / «Только эту» + дословные подсказки владельца (TG 7205), RU и EN", () => {
    const ru = env(false).troWallModeHtml(false);
    expect(ru).toContain("С соседними"); expect(ru).toContain("Только эту");
    expect(ru).toContain("Стена будет сдвигаться вместе с другими смежными стенами");
    expect(ru).toContain('data-tr-wmode="joint" aria-pressed="true"');
    const one = env(true).troWallModeHtml(false);
    expect(one).toContain("Стена будет сдвигаться независимо от других смежных стен");
    expect(one).toContain('data-tr-wmode="one" aria-pressed="true"');
    expect(env(false).troWallModeHtml(true)).toContain("With neighbours");
    expect(html).not.toContain("Со стыками");
  });
  it("красного нет: ни строки про разрыв, ни вопроса при «Сохранить»", () => {
    for (const s of ["Есть разрыв", "Закрыть разрыв", "Оставить как есть", "разрыв 38"]) expect(html, s).not.toContain(s);
  });
  it("переключатель — только у стены с двумя комнатами (или куска), до начала тяги", () => {
    expect(env(false).troWallModeOn()).toBe(true);
    expect(env(false, { wall: { edges: [{ room: "a" }] } }).troWallModeOn()).toBe(false);
    expect(env(false, { wall: { edges: [{ room: "a" }], }, piece: {} }).troWallModeOn()).toBe(true);
    expect(env(false, { delta: 30 }).troWallModeOn()).toBe(false);
    expect(env(false, { room: undefined }).troWallModeOn()).toBe(false);
  });
  it("тянет `troWallOf`: по умолчанию вся стена, «Только эту» — ребро своей комнаты", () => {
    const a = env(false), b = env(true);
    expect(a.troWallOf(a.TRO.wall)).toBe(a.TRO.wall.wall);
    expect(b.troWallOf(b.TRO.wall)).toEqual({ only: "a" });
  });
  it("выбор переходит на ручки концов куска; ребро стены знает свою комнату; кнопка слушается клика", () => {
    expect(html).toContain("snapAt:pc.pos, room:W.room, one:W.one}");
    expect(html).toContain("best={a:[+a[0],+a[1]], u, L, d, room:r.id, s:");
    expect(html).toContain("room:pk.edge.room, one:false}");
    expect(html).toContain("room:w.edge.room, one:false}");
    expect(html).toContain("closest('[data-tr-wmode]')");
    expect(html).toContain("${troWallModeHtml(EN)}`+(TRO.err?");
  });
});
