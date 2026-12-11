// «Доработать» на странице этажей (T-20261208-34): расчёты рамки и подсветки, рисунок новой версии и адрес 3D.

import * as React from "react";
import { describe, expect, it, vi } from "vitest";

import { dorabotkaIn } from "@/contracts/etazhi-dorabotka";
import type { Izmenenie } from "@/lib/etazhi/stranica/api";
import { dolyaIz, kolca, oblastIz, podsvetit, union, viewBoxOf, vRamke } from "@/lib/etazhi/stranica/geom";
import { adres3d, urovniPlana } from "@/lib/etazhi/stranica/risunok";
import { sdelatVersii } from "@/lib/etazhi/stranica/versii";

import { ITOG } from "../../e2e/etazhi-dorabotka/listy";

const vb = { x: -45, y: -45, w: 890, h: 690 };
const svg = `<svg width="890" height="690" viewBox="-45 -45 890 690"><text x="200" y="300">Кухня</text><text x="200" y="340" data-area="1">12 м²</text></svg>`;
const izm = (p: Partial<Izmenenie>): Izmenenie => ({ uroven: "L1", vid: "stena", chto: "izmeneno", v_ramke: true, bylo: [[1, 1], [2, 1]], stalo: [[1, 2], [2, 2]], ...p });
const kontur: Izmenenie["stalo"] = [[0, 0], [5, 0], [5, 6], [0, 6]];

describe("рамка", () => {
  it("доли картинки → метры плана, которые принимает контракт ручки, и обратно", () => {
    const dolya = { x: 0.1, y: 0.2, w: 0.5, h: 0.4 };
    const oblast = oblastIz(dolya, vb, false);
    expect(oblast).toEqual({ x1: 0.44, y1: 0.93, x2: 4.89, y2: 3.69 });
    expect(dorabotkaIn.safeParse({ stranica: "s", list: "l", oblast, tekst: "тут", request_id: "12345678" }).success).toBe(true);
    const nazad = dolyaIz(oblast, vb);
    for (const k of ["x", "y", "w", "h"] as const) expect(nazad[k]).toBeCloseTo(dolya[k], 3);
    expect(oblastIz(dolya, vb, true)).toBe("ves_plan");
  });

  it("«было» и «стало» ставятся в одну общую рамку", () => {
    const obshchaya = union(vb, { x: -45, y: -45, w: 990, h: 600 });
    expect(obshchaya).toEqual({ x: -45, y: -45, w: 990, h: 690 });
    expect(viewBoxOf(vRamke(svg, obshchaya))).toEqual(obshchaya);
  });
});

describe("изменённое — только из списка сервера", () => {
  it("пустой список — ни обводок, ни подсветки", () => {
    expect(kolca([], "L1", vb)).toEqual([]);
    expect(podsvetit(svg, [], "L1")).toBe(svg);
  });

  it("обводятся только изменения вне рамки на показанном этаже", () => {
    const list = [izm({}), izm({ v_ramke: false }), izm({ v_ramke: false, uroven: "L2" })];
    expect(kolca(list, "L1", vb)).toHaveLength(1);
  });

  it("удалённое — пунктиром по старому месту; площадь и название красятся каждое своим изменением", () => {
    const s = podsvetit(svg, [izm({ chto: "udaleno", stalo: null }), izm({ vid: "ploshchad", stalo: kontur })], "L1");
    expect(s).toContain('data-izm="stena-udaleno" points="100,100 200,100"');
    expect(s).toMatch(/data-area="1" data-izm="tekst"/);
    expect(s).not.toMatch(/<text x="200" y="300" data-izm/);
  });
});

describe("новая версия", () => {
  const plan = {
    version: 1, units: "m", name: "x", image_px: [10, 10], sheet_view: {},
    levels: [{ id: "L1", name: "Этаж 1", walls: [{ id: "w", from: [0, 0], to: [1, 0], px_from: [0, 0], px_to: [1, 1] }],
      rooms: [{ id: "r", polygon: [[0, 0], [1, 0], [1, 1]], length: 1, width: 1 }], furniture: [{ id: "f", room: "r" }], openings: [] }],
  };

  it("этажи берутся из плана", () => {
    expect(urovniPlana(plan)).toEqual([{ id: "L1", name: "Этаж 1" }]);
    expect(urovniPlana(null)).toEqual([]);
  });

  it("3D получает план в адресе после #, без полей чтения, неизвестных просмотрщику", () => {
    const u = new URL(adres3d("https://x.test/3d/planwalk.html?v=1", plan));
    expect(u.searchParams.get("lang")).toBe("ru");
    const text = Buffer.from(u.hash.replace("#plan=", ""), "base64url").toString("utf8");
    expect(JSON.parse(text).levels[0].walls[0].id).toBe("w");
    expect(text).not.toMatch(/image_px|sheet_view|px_from|px_to|"length"|"width"|"room"/);
  });
});

describe("«Было» в сравнении", () => {
  vi.stubGlobal("React", React);                       // vitest собирает .tsx классическим JSX — React нужен глобально
  const versii = (itog: object) => sdelatVersii({ itog: async () => itog } as unknown as Parameters<typeof sdelatVersii>[0], "");

  it("рисуется из итога тем же кодом, что «стало»", async () => {
    const v = await versii({ ...ITOG, versiya: 2 }).izItoga("z1", null);
    expect(v.bylo!.map((u) => u.id)).toEqual(v.urovni.map((u) => u.id));
    expect(v.bylo![0]!.svg).toContain("Спальня");
    expect(v.urovni[0]!.svg).toContain("Кабинет");
  });

  it("итог без «было» (старый воркер) — страница берёт свои картинки", async () => {
    const v = await versii({ ...ITOG, bylo: undefined, versiya: 2 }).izItoga("z2", null);
    expect(v.bylo).toBeUndefined();
  });
});
