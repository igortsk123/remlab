import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z30: подпись «3D готовим в фоне · комнат готово N из M» (экран подтверждения /try) считает только комнаты, которые фоновая сборка 3D
// обставляет. Санузел, прихожая, кухня, лоджия в M не входят — иначе N никогда не дойдёт до M (кадры p6, z47-011: «2 из 6», обставляемых 2).
// Правило — исход сборки по комнате (`roomOutcome` → `not_furnished`) и признак уличного помещения; своего списка типов у страницы нет.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const py = readFileSync("tools/scout/trial_bundle.py", "utf8");
const cut = (from: string, to: string): string => {
  const i = html.indexOf(from), j = html.indexOf(to, i + 1);
  return i >= 0 && j > i ? html.slice(i, j) : "";
};
const furnishesSrc = cut("const trFurnishes=", "\n");
const roomsSrc = cut("function trpRooms(){", "\n");

type Room = { id: string; kind?: string; contentState: string };
// outcome — то, что отдаёт `roomOutcome(id)`; outdoor — `trOutdoor(id)`
function rooms(list: Room[], outcome: Record<string, string | undefined>, outdoor: string[] = []) {
  const f = new Function("roomOutcome", "trOutdoor", "homeRooms", `${furnishesSrc}\n${roomsSrc}\nreturn trpRooms;`)(
    (id: string) => outcome[id], (id: string) => outdoor.includes(id), () => list) as () => { all: number; ready: number };
  return f();
}

// квартира z47-011 с боевой страницы: живая, кухня, спальня, санузел, прихожая, лоджия
const FLAT: Room[] = [
  { id: "living", kind: "living", contentState: "ready" },
  { id: "kitchen-1", kind: "kitchen", contentState: "soon" },
  { id: "bedroom-1", kind: "bedroom", contentState: "ready" },
  { id: "bathroom-1", kind: "bathroom", contentState: "soon" },
  { id: "hall-1", kind: "hall", contentState: "soon" },
  { id: "outdoor-1", kind: "other", contentState: "soon" },
];
const OUT: Record<string, string> = { living: "furnished", "kitchen-1": "not_furnished", "bedroom-1": "furnished", "bathroom-1": "not_furnished", "hall-1": "not_furnished", "outdoor-1": "not_furnished" };

describe("Z30: счётчик комнат — только обставляемые", () => {
  it("источник найден", () => { expect(furnishesSrc.length).toBeGreaterThan(30); expect(roomsSrc.length).toBeGreaterThan(30); });

  it("санузел, прихожая, кухня и лоджия не в знаменателе: 6 комнат, обставляемых 2 — «2 из 2», а не «2 из 6»", () => {
    expect(rooms(FLAT, OUT, ["outdoor-1"])).toEqual({ all: 2, ready: 2 });
  });
  it("пока спальня подбирается: «1 из 2», знаменатель не прыгает", () => {
    const l = FLAT.map((r) => (r.id === "bedroom-1" ? { ...r, contentState: "soon" } : r));
    expect(rooms(l, { ...OUT, "bedroom-1": "pending" }, ["outdoor-1"])).toEqual({ all: 2, ready: 1 });
  });
  it("обе обставляемые ждут: «0 из 2», а не «0 из 6»", () => {
    const l = FLAT.map((r) => ({ ...r, contentState: "soon" }));
    expect(rooms(l, { ...OUT, living: "pending", "bedroom-1": "pending" }, ["outdoor-1"])).toEqual({ all: 2, ready: 0 });
  });
  it("лоджия без исхода в данных — всё равно не считается (уличное помещение)", () => {
    const o = { ...OUT }; delete o["outdoor-1"];
    expect(rooms(FLAT, o, ["outdoor-1"]).all).toBe(2);   // кухня/санузел/прихожая — по исходу, лоджия — по признаку; остались гостиная и спальня
  });
  it("комната без записи об исходе (старая сборка) считается обставляемой, как раньше", () => {
    expect(rooms(FLAT, {}, [])).toEqual({ all: 6, ready: 2 });
  });
  it("нет обставляемых вовсе — 0 из 0 (полоса не рисует счёт: left = all>0 && …)", () => {
    const o: Record<string, string> = {}; for (const r of FLAT) o[r.id] = "not_furnished";
    expect(rooms(FLAT, o, ["outdoor-1"])).toEqual({ all: 0, ready: 0 });
  });
  it("отказ «нет товаров» остаётся в счёте: комната обставляема, но не получилась — не «не обставляем»", () => {
    const l = FLAT.map((r) => (r.id === "bedroom-1" ? { ...r, contentState: "soon" } : r));
    expect(rooms(l, { ...OUT, "bedroom-1": "no_products" }, ["outdoor-1"])).toEqual({ all: 2, ready: 1 });
  });
});

describe("Z30: правило одно, списка типов на странице нет", () => {
  it("trpRooms берёт обставляемость из trFurnishes, а не из вида комнаты", () => {
    expect(roomsSrc).toContain("trFurnishes(");
    expect(roomsSrc + furnishesSrc).not.toMatch(/bathroom|bedroom|living|kitchen|\.kind/);
  });
  it("trFurnishes опирается на исход сборки и уличный признак — те же, что у «Не обставляем» и балкона на странице", () => {
    expect(furnishesSrc).toContain("roomOutcome(id)!=='not_furnished'");
    expect(furnishesSrc).toContain("trOutdoor(id)");
    expect(html).toContain("room_kind_not_furnished:'not_furnished'");   // таблица TR_OUT: код сервера → «не обставляем»
  });
  it("сервер: не обставляются все виды, кроме гостиной и спальни (TARGET_KINDS), и исход по умолчанию — room_kind_not_furnished", () => {
    expect(py).toContain("TARGET_KINDS = (LIVING, BEDROOM)");
    expect(py).toContain("_outcome('not_furnished', 'room_kind_not_furnished')");
  });
});
