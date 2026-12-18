import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// ДВЕРИ ПЛАНА ТУРА (T-20261112-48/2, П1.9): чертёж «3D-планировки» тура рисует створки по тому же правилу, что 3D
// (`tools/scout/trial_room.py:_place_opening`): дверь шире 120 или с парой дуг на листе (`leaves: 2`) — две створки по половине проёма,
// створка не шире 100; внутренняя дверь любой ширины остаётся дверью (TG 8026), проход (`opening`) — проём без границы.
// Функции берём прямо из страницы (блоки TROPEN и TRLEAF).
type Pt = [number, number];
type Op = { kind: string; c: Pt; widthCm: number; exterior?: boolean; arc?: boolean; leaves?: number };
type Room = { id: string; kind?: string; areaM2?: number; bbox: { x: number; y: number; w: number; d: number } };
type Out = { kind: string; pts: Pt[]; leaves?: number };
type Api = {
  trOpeningsOf: (p: { openings: Op[] }, rs: Room[]) => Out[];
  trLeaves: (o: Out) => [Pt, Pt, Pt][];
  trInDoor: (c: Pt, o: Out, pad: number) => boolean;
};
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (n: string) => {
  const a = html.indexOf(`// ${n} START`), b = html.indexOf(`// ${n} END`);
  if (a < 0 || b < a) throw new Error(`в странице нет блока ${n}`);
  return html.slice(a, b);
};
const raw = new Function(`${cut("TRLEAF")}\n${cut("TROPEN")}\nreturn {trOpeningsOf, trLeaves, trInDoor};`)() as Api;
// здесь проверяются форма створок и запасное правило стороны — режим «po_pravilu» (по умолчанию дверь без стороны — проём, T-20261208-16: trial-plan-dveri-30)
const full = raw.trOpeningsOf as unknown as (p: Parameters<Api["trOpeningsOf"]>[0], rs: Parameters<Api["trOpeningsOf"]>[1], noSwing: string) => ReturnType<Api["trOpeningsOf"]>;
const api: Api = { ...raw, trOpeningsOf: (p, rs) => full(p, rs, "po_pravilu") };

// две комнаты по обе стороны стены y = 400: сверху столовая 4×4 м, снизу гостиная 4×3 м; дверь — в середине стены
const RS: Room[] = [
  { id: "dining", kind: "living", areaM2: 16, bbox: { x: 0, y: 0, w: 400, d: 400 } },
  { id: "living", kind: "living", areaM2: 12, bbox: { x: 0, y: 400, w: 400, d: 300 } },
];
const door = (o: Partial<Op>): Out => {
  const out = api.trOpeningsOf({ openings: [{ kind: "door", c: [200, 400], widthCm: 80, arc: true, ...o }] }, RS)[0];
  expect(out).toBeDefined();
  return out!;
};
const len = (a: Pt, b: Pt) => Math.hypot(b[0] - a[0], b[1] - a[1]);

describe("двери плана тура — створки как в 3D", () => {
  it("обычная дверь 80 — одна створка на всю ширину", () => {
    const o = door({ widthCm: 80 });
    expect(o.kind).toBe("door");
    const L = api.trLeaves(o);
    expect(L).toHaveLength(1);
    expect(len(L[0]![0], L[0]![1])).toBeCloseTo(80, 5);
  });

  it("внутренняя 150 с дугой (пара 2×75 в 3D) — две створки по 75 с петлями у обоих концов, открываются в одну сторону", () => {
    const o = door({ widthCm: 150 });
    expect(o.kind).toBe("door");
    expect(o.leaves).toBe(2);
    const L = api.trLeaves(o);
    expect(L).toHaveLength(2);
    L.forEach(([H, T, F]) => { expect(len(H, T)).toBeCloseTo(75, 5); expect(len(H, F)).toBeCloseTo(75, 5); });
    expect(L.map(([H]) => H[0]).sort((a, b) => a - b)).toEqual([125, 275]);
    expect(Math.sign(L[0]![1][1] - 400)).toBe(Math.sign(L[1]![1][1] - 400));
    // свободные концы сходятся в середине проёма
    expect(len(L[0]![2], L[1]![2])).toBeCloseTo(0, 5);
  });

  it("пара дуг на листе (`leaves: 2`) у двери 119 — две створки по 59,5, хотя уже 120", () => {
    const o = door({ widthCm: 119, exterior: true, leaves: 2 });
    const L = api.trLeaves(o);
    expect(L).toHaveLength(2);
    expect(len(L[0]![0], L[0]![1])).toBeCloseTo(59.5, 5);
  });

  it("створка не шире 100: дверь 110 — одна створка 100; дверь 240 — две по 100", () => {
    expect(len(...(api.trLeaves(door({ widthCm: 110 }))[0]!.slice(0, 2) as [Pt, Pt]))).toBeCloseTo(100, 5);
    const L = api.trLeaves(door({ widthCm: 240 }));
    expect(L).toHaveLength(2);
    L.forEach(([H, T]) => expect(len(H, T)).toBeCloseTo(100, 5));
  });

  it("широкая внутренняя дверь остаётся дверью своей ширины — при любом факте дуги (владелец TG 8026: «широкая дверь → проход» убрана)", () => {
    for (const arc of [undefined, false, true]) {
      const w = door({ widthCm: 160, arc });
      expect(w.kind).toBe("door");
      expect(len(w.pts[0]!, w.pts[1]!)).toBeCloseTo(160, 5);
      expect(w.leaves).toBe(2);
    }
  });

  it("проход нейросети (opening) — проём без створок реальной ширины", () => {
    const p = door({ kind: "opening", widthCm: 150 });
    expect(p.kind).toBe("gap");
    expect(len(p.pts[0]!, p.pts[1]!)).toBeCloseTo(150, 5);
  });

  it("сектор открывания двустворчатой — под обеими створками (подпись комнаты туда не ставится)", () => {
    const o = door({ widthCm: 150 });
    const s = Math.sign(api.trLeaves(o)[0]![1][1] - 400);
    expect(api.trInDoor([140, 400 + s * 30], o, 0)).toBe(true);
    expect(api.trInDoor([260, 400 + s * 30], o, 0)).toBe(true);
    expect(api.trInDoor([200, 400 - s * 30], o, 0)).toBe(false);
  });
});

// СТОРОНА ОТКРЫВАНИЯ ПО ИТОГУ (T-20261202-1, ц5): живое задание RhVN62 (лист wJL9, прод 40e60b712) — НАСТОЯЩИЕ комнаты и проёмы панели из бандла
// (`tests/fixtures/trial-rhvn62-panel.json`), не синтетика. На странице тура 4 двери открывались обратно листу, хотя `swing` итога был верный:
// схема выбирала сторону своим правилом («в комнату побольше, не в прихожую») и итога не читала.
type Sw = { n: Pt; h?: Pt };
type Real = { rooms: Room[]; openings: (Op & { swing?: Sw })[] };
const REAL = JSON.parse(readFileSync("tests/fixtures/trial-rhvn62-panel.json", "utf8")) as Real;
const plan = (strip: boolean) => {
  const ops = REAL.openings.map((o) => (strip ? { ...o, swing: undefined } : o));
  const outs = api.trOpeningsOf({ openings: ops }, REAL.rooms) as (Out & { key: string })[];
  return REAL.openings.flatMap((o, i) => {
    const r = outs.find((x) => x.key === `s${i}` && x.kind === "door");
    return o.kind === "door" && o.swing && r ? [{ i, sw: o.swing, pts: r.pts }] : [];
  });
};
const toward = (pts: Pt[]) => {                                   // куда смотрит открытое полотно: [H, T] после концов проёма
  const [H, T] = [pts[2]!, pts[3]!], l = len(H, T);
  return [(T[0] - H[0]) / l, (T[1] - H[1]) / l] as Pt;
};
const dot = (a: Pt, b: Pt) => a[0] * b[0] + a[1] * b[1];

describe("двери плана тура — сторона и петля из итога (живое задание RhVN62)", () => {
  it("у всех дверей с `swing` створка открывается туда, куда в итоге, петля — у конца, что ближе к `h`", () => {
    const ds = plan(false);
    expect(ds.length).toBeGreaterThanOrEqual(8);                      // у задания 8 дверей с swing (балкон без swing — по правилу)
    for (const d of ds) {
      expect(dot(toward(d.pts), d.sw.n), `дверь s${d.i}: сторона`).toBeGreaterThan(0.9);
      if (d.sw.h) {
        const H = d.pts[2]!;
        expect(len(H, d.sw.h), `дверь s${d.i}: петля`).toBeLessThan(2);
      }
    }
  });

  it("− контроль: без `swing` прежнее правило открывает минимум 4 двери обратно итогу (дефект живого тура)", () => {
    const bad = REAL.openings.flatMap((o, i) => (o.swing ? [{ i, sw: o.swing }] : []));
    const outs = api.trOpeningsOf({ openings: REAL.openings.map((o) => ({ ...o, swing: undefined })) }, REAL.rooms) as (Out & { key: string })[];
    const wrong = bad.filter(({ i, sw }) => {
      const r = outs.find((x) => x.key === `s${i}` && x.kind === "door");
      return r && dot(toward(r.pts), sw.n) < 0;
    });
    expect(wrong.length).toBeGreaterThanOrEqual(4);
  });

  it("сторона не зависит от обхода контура: тот же итог — то же направление при зеркальном порядке точек комнат", () => {
    const flip = REAL.rooms.map((r) => ({ ...r, contour: [...((r as unknown as { contour: Pt[] }).contour ?? [])].reverse() }));
    const outs = api.trOpeningsOf({ openings: REAL.openings }, flip as Room[]) as (Out & { key: string })[];
    for (const [i, o] of REAL.openings.entries()) {
      const r = outs.find((x) => x.key === `s${i}` && x.kind === "door");
      if (o.swing && r) expect(dot(toward(r.pts), o.swing.n), `s${i}`).toBeGreaterThan(0.9);
    }
  });

  it("swing без петли у двери наружу — петля не по комнате с другой стороны (у начала проёма); вектор вдоль стены — прежнее правило", () => {
    const base = { openings: [{ kind: "door", c: [200, 400] as Pt, widthCm: 80, arc: true }] };
    const withN = (n: Pt) => api.trOpeningsOf({ openings: [{ ...base.openings[0]!, swing: { n } } as Op] }, RS)[0]!;
    const up = withN([0, -1]), down = withN([0, 1]);
    expect(dot(toward(up.pts), [0, -1])).toBeGreaterThan(0.9);
    expect(dot(toward(down.pts), [0, 1])).toBeGreaterThan(0.9);
    const along = withN([1, 0]);                                      // вдоль стены — как без swing
    expect(JSON.stringify(along.pts)).toBe(JSON.stringify(door({}).pts));
  });
});
