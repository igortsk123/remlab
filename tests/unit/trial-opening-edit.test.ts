import { describe, expect, it } from "vitest";

import { TRIAL_DOOR_CM, trialOpeningEditIn, type TrialOpeningEditIn } from "@/contracts/trial";
import PLAN_EDITOR from "@/tools/scout/rules/plan-editor.json";
import { openingRows, panelNow } from "@/lib/trial/repo-opening-edit";
import { injectTour, openingEditPath } from "@/lib/trial/tour-page";

// Окна и двери агента на плане тура (T-20261110-39): форма тела, панель → проёмы с ключами и охват, только изменённые строки, песочница.

type Op = TrialOpeningEditIn["ops"][number];
const op = (over: Record<string, unknown> = {}): Op => ({ key: "s1", kind: "door", c: [505, 200], w_cm: 80, removed: false, ...over }) as Op;
const ok = { k: "A".repeat(22), request_id: "open-0000001", base_version: 3, panel: "p0", ops: [op()] };
const box = (x: number, w = 500, d = 400) => ({ x, y: 0, w, d });
const bundle = { trial: { panels: [{ id: "p0", rooms: [{ id: "living", bbox: box(0) }, { id: "bedroom-1", bbox: box(510, 300) }],
  openings: [{ kind: "window", c: [250, 0], widthCm: 150, exterior: true }, { kind: "door", c: [505, 200], widthCm: 80 },
    { kind: "door", c: [700, 400], widthCm: 90, key: "uAAAAAA1", user: true }, { kind: "window", c: [100, 400], widthCm: 0 }] }] } };

describe("окна и двери: контракт и правила", () => {
  it("тело: ключ s<номер> или u<токен>, тип окно/дверь, ширина 30…600, 1…30 проёмов; иное не проходит", () => {
    expect(trialOpeningEditIn.parse(ok).ops[0]).toEqual(op());
    expect(trialOpeningEditIn.safeParse({ ...ok, ops: [op({ key: "uA1b2C3d4" })] }).success).toBe(true);
    expect(trialOpeningEditIn.safeParse({ ...ok, ops: [op({ kind: "opening", w_cm: 250 })] }).success).toBe(true);   // S2: «проём»
    for (const bad of [{ ops: [] }, { ops: Array.from({ length: 31 }, () => op()) }, { ops: [op({ key: "x1" })] }, { ops: [op({ key: "u123" })] },
      { ops: [op({ kind: "arch" })] }, { ops: [op({ w_cm: 29 })] }, { ops: [op({ w_cm: 601 })] }, { ops: [op({ c: [1] })] }, { panel: "" },
      { k: "short" }]) {
      expect(trialOpeningEditIn.safeParse({ ...ok, ...bad }).success).toBe(false);
    }
  });

  it("панель → проёмы с ключами (у прочитанного — s<номер> и центр как прочитан; у агентского — свой ключ), охват комнат", () => {
    const now = panelNow(bundle, "p0")!;
    expect(now.openings.map((o) => [o.key, o.kind, o.w, o.srcC])).toEqual([["s0", "window", 150, [250, 0]], ["s1", "door", 80, [505, 200]],
      ["uAAAAAA1", "door", 90, null]]);
    expect(now.box).toEqual({ x0: 0, y0: 0, x1: 810, y1: 400 });
    expect(panelNow(bundle, "p9")).toBeNull();
    expect(panelNow({}, "p0")).toBeNull();
  });

  it("строки: только изменённые (< 1 см и тот же тип — нет); снятый свой новый — нет; чужой ключ s и центр вне плана — bad_opening", () => {
    const now = panelNow(bundle, "p0")!;
    expect(openingRows(now, [op({ c: [505.4, 200.3] }), op({ key: "uZZZZZZ9", removed: true })])).toEqual([]);
    expect(openingRows(now, [op({ kind: "window" }), op({ key: "s0", kind: "window", c: [250, 0], w_cm: 150, removed: true }),
      op({ key: "uBBBBBB1", c: [300.04, 400], w_cm: 90.4 })])).toEqual([
      { key: "s1", srcIdx: 1, srcC: [505, 200], kind: "window", c: [505, 200], w: 80, removed: false },
      { key: "s0", srcIdx: 0, srcC: [250, 0], kind: "window", c: [250, 0], w: 150, removed: true },
      { key: "uBBBBBB1", srcIdx: null, srcC: null, kind: "door", c: [300, 400], w: 90, removed: false }]);
    expect(openingRows(now, [op({ key: "uAAAAAA1", c: [720, 400], w_cm: 90 })])).toMatchObject([{ key: "uAAAAAA1", srcC: null, c: [720, 400] }]);
    // свой опубликованный сдвинут и снят — центр как в сборке: у него стоит мебель, комнаты у него воркер пересоберёт
    expect(openingRows(now, [op({ key: "uAAAAAA1", c: [760, 400], w_cm: 90, removed: true })])).toMatchObject([{ key: "uAAAAAA1", c: [700, 400],
      removed: true }]);
    expect(openingRows(now, [op({ key: "s7" })])).toBe("bad_opening");
    expect(openingRows(now, [op({ key: "uCCCCCC1", c: [1000, 200] })])).toBe("bad_opening");
  });

  it("S2 (план try-redaktor-plana-01, TG 2372): дверь 45–160 из plan-editor.json, окну и проёму границ нет; не шире стены", () => {
    expect(TRIAL_DOOR_CM).toEqual({ min: PLAN_EDITOR.door_min_cm, max: PLAN_EDITOR.door_max_cm });
    expect([PLAN_EDITOR.door_min_cm, PLAN_EDITOR.door_max_cm, PLAN_EDITOR.door_default_cm, PLAN_EDITOR.window_default_cm,
      PLAN_EDITOR.opening_default_cm]).toEqual([45, 160, 80, 120, 80]);                       // проём 80 — Z44 К8 (было 90)
    expect([PLAN_EDITOR.door_bath_cm, PLAN_EDITOR.door_entry_cm, PLAN_EDITOR.snap_wall_cm]).toEqual([70, 90, 50]);
    for (const k of ["door_min_cm", "door_max_cm", "door_default_cm", "window_default_cm", "opening_default_cm", "door_bath_cm", "door_entry_cm", "snap_wall_cm"]) {
      expect(String((PLAN_EDITOR as Record<string, unknown>)[`_${k}`] ?? "").length, k).toBeGreaterThan(30);
    }
    expect(PLAN_EDITOR._door_min_cm).toContain("checkatrade.com");
    expect(PLAN_EDITOR._door_max_cm).toMatch(/howarth-timber\.co\.uk.*doorsuperstore\.co\.uk/);
    // стены — рёбра контуров: гостиная 500×400, спальня 300×400 справа (общая стена x≈505 длиной 400)
    const rect = (x: number, w: number) => [[x, 0], [x + w, 0], [x + w, 400], [x, 400]];
    const now = panelNow({ trial: { panels: [{ id: "p0", rooms: [{ bbox: box(0), contour: rect(0, 500) }, { bbox: box(510, 300), contour: rect(510, 300) }],
      openings: [{ kind: "door", c: [505, 200], widthCm: 80 }, { kind: "door", c: [250, 400], widthCm: 184 }] }] } }, "p0")!;
    expect(now.edges).toHaveLength(8);
    const one = (o: Record<string, unknown>) => openingRows(now, [op({ key: "s0", ...o })]);
    expect(one({ w_cm: 44 })).toBe("door_width");
    expect(one({ w_cm: 161 })).toBe("door_width");
    expect(one({ w_cm: 45 })).toMatchObject([{ kind: "door", w: 45 }]);
    expect(one({ w_cm: 160 })).toMatchObject([{ kind: "door", w: 160 }]);
    expect(one({ kind: "opening", w_cm: 250 })).toMatchObject([{ kind: "opening", w: 250 }]);       // дверь → проём шире 160: можно
    expect(one({ kind: "window", w_cm: 30 })).toMatchObject([{ kind: "window", w: 30 }]);
    expect(one({ key: "uNEWOPEN1", kind: "opening", c: [700, 0], w_cm: 300 })).toMatchObject([{ kind: "opening", w: 300 }]);
    expect(one({ key: "uNEWOPEN1", kind: "opening", c: [660, 0], w_cm: 302 })).toBe("wall_short");   // стена спальни 300
    expect(one({ key: "uNEWOPEN1", kind: "window", c: [250, 0], w_cm: 503 })).toBe("wall_short");
    // распознанная дверь 184 см: сдвинуть или снять можно (ширину не трогали), растянуть ещё — нет, сделать проёмом — да
    expect(one({ key: "s1", c: [240, 400], w_cm: 184 })).toMatchObject([{ key: "s1", kind: "door", w: 184 }]);
    expect(one({ key: "s1", c: [250, 400], w_cm: 184, removed: true })).toMatchObject([{ key: "s1", removed: true }]);
    expect(one({ key: "s1", c: [250, 400], w_cm: 190 })).toBe("door_width");
    expect(one({ key: "s1", kind: "opening", c: [250, 400], w_cm: 184 })).toMatchObject([{ key: "s1", kind: "opening", w: 184 }]);
    // −контроль: без контуров (старая сборка) — стену не проверяем, дверь — проверяем
    const flat = panelNow(bundle, "p0")!;
    expect(openingRows(flat, [op({ key: "uNEWOPEN1", kind: "window", c: [250, 0], w_cm: 590 })])).toMatchObject([{ w: 590 }]);
    expect(openingRows(flat, [op({ w_cm: 170 })])).toBe("door_width");
  });

  it("S4: стену тянули (неподтверждённый контур комнаты) — проём едет с ней, не влезающий — wall_short, не молчаливая потеря", () => {
    // одна комната 500×400, правая стена (дверь s0 в (500,200)) вытянута до x=700; охват панели в версии — 0…500, центр 700 вне него (+100 см)
    const old = [[0, 0], [500, 0], [500, 400], [0, 400]];
    const b = { trial: { panels: [{ id: "p0", rooms: [{ id: "living", src_id: "r0", bbox: box(0), contour: old }],
      openings: [{ kind: "door", c: [500, 200], widthCm: 80 }] }] } };
    const moved = (x: number) => [[0, 0], [x, 0], [x, 400], [0, 400]];
    const base = panelNow(b, "p0")!;
    expect(base.pulled).toBeUndefined();
    expect(openingRows(base, [op({ key: "s0", c: [700, 200], w_cm: 80 })])).toBe("bad_opening");                     // −контроль: без контура отказ
    const over = new Map<string, [number, number][]>([["r0", moved(700) as [number, number][]]]);
    const now = panelNow(b, "p0", over)!;
    expect(now.pulled).toBe(true);
    expect(now.box).toEqual({ x0: 0, y0: 0, x1: 700, y1: 400 });
    expect(openingRows(now, [op({ key: "s0", c: [700, 200], w_cm: 80 })])).toMatchObject([{ key: "s0", c: [700, 200], w: 80, srcC: [500, 200] }]);
    // новое окно на сдвинутой стене: длина стены 400 — 380 влезает, 410 нет
    expect(openingRows(now, [op({ key: "uNEWWIN01", kind: "window", c: [700, 200], w_cm: 380 })])).toMatchObject([{ w: 380 }]);
    expect(openingRows(now, [op({ key: "uNEWWIN01", kind: "window", c: [700, 200], w_cm: 410 })])).toBe("wall_short");
    // тяга ужала комнату до 70 × 70: дверь 80 см, поехавшая вместе со стеной, не влезает (wall_short); без тяги — сдвиг как раньше (ширину не трогали)
    const sq = (n: number) => [[0, 0], [n, 0], [n, n], [0, n]] as [number, number][];
    const small = { trial: { panels: [{ id: "p0", rooms: [{ id: "living", src_id: "r0", bbox: { x: 0, y: 0, w: 70, d: 70 }, contour: sq(70) }],
      openings: [{ kind: "door", c: [35, 0], widthCm: 80 }] }] } };
    expect(openingRows(panelNow(small, "p0")!, [op({ key: "s0", c: [35, 70], w_cm: 80 })])).toMatchObject([{ c: [35, 70], w: 80 }]);
    expect(openingRows(panelNow(small, "p0", new Map([["r0", sq(70)]]))!, [op({ key: "s0", c: [35, 70], w_cm: 80 })])).toBe("wall_short");
    // комната без неподтверждённого контура — как раньше (чужой src_id не задевает)
    expect(panelNow(b, "p0", new Map([["r9", sq(70)]]))!.pulled).toBeUndefined();
  });

  it("песочница тура пропускает ручку окон и дверей ЭТОГО задания и только её", () => {
    const id = "a".repeat(22);
    const html = injectTour("<html><head></head><body></body></html>", id, 1);
    expect(html).toContain(JSON.stringify(openingEditPath(id)));
    expect(html).not.toContain(`/api/trial/${"b".repeat(22)}/opening-edit`);
  });
});
