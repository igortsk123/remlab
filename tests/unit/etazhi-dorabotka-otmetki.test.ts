// Экран «Стало» сотни: три разных знака (убрано / добавлено / перенесено) и строка «что изменилось» (T-20261211-dorabotka, правка директора по пробе 1).
// Урок пробы: убранная стена, закрашенная сплошным рыжим, читалась как НОВАЯ стена. Теперь убранное — пустое место с тонким пунктиром.

import { describe, expect, it } from "vitest";

import type { Izmenenie } from "@/lib/etazhi/stranica/api";
import { NICHEGO, nazvaniyaVmestoNomerov, podsvetitSotnyu, prichinaOtkaza, strokaIzmenenij } from "@/lib/etazhi/stranica/dorabotka-otmetki";

const SVG = '<svg width="1000" height="800" viewBox="0 0 1000 800"><text x="150" y="100">Кухня</text></svg>';
const iz = (o: Partial<Izmenenie>): Izmenenie => ({ uroven: "L0", vid: "stena", chto: "izmeneno", v_ramke: true, bylo: [[1, 1], [3, 1]], stalo: [[1, 1], [3, 1]], ...o });

/** Все фигуры отметок из итогового svg: data-izm → стиль. */
const znaki = (svg: string): Record<string, string> => Object.fromEntries([...svg.matchAll(/<(?:polygon|polyline) data-izm="([^"]+)"[^>]*style="([^"]*)"/g)].map((m) => [m[1]!, m[2]!]));

const PLAN = {
  levels: [{ id: "L0", rooms: [
    { name: "Гардеробная", polygon: [[0, 0], [1.54, 0], [1.54, 2], [0, 2]] },
    { name: "Прихожая", polygon: [[1.54, 0], [4, 0], [4, 2], [1.54, 2]] },
  ] }],
  meta: { notes: "дверь не нашёл" },
};

describe("три знака на плане «Стало»", () => {
  it("убрано — пунктир без заливки, ни одной сплошной фигуры (место пустое)", () => {
    const z = znaki(podsvetitSotnyu(SVG, [iz({ chto: "udaleno", stalo: undefined })], "L0"));
    expect(Object.keys(z)).toEqual(["stena-udaleno"]);
    expect(z["stena-udaleno"]).toContain("fill:none");
    expect(z["stena-udaleno"]).toContain("stroke-dasharray");
  });

  it("добавлено — сам новый элемент сплошным цветом, без пунктира", () => {
    const z = znaki(podsvetitSotnyu(SVG, [iz({ chto: "dobavleno", bylo: undefined })], "L0"));
    expect(Object.keys(z)).toEqual(["stena-dobavleno"]);
    expect(z["stena-dobavleno"]).toMatch(/fill:#b06a4a;fill-opacity:0\.95/);
    expect(z["stena-dobavleno"]).not.toContain("dasharray");
  });

  it("перенесено — пунктир на прежнем месте И сплошной новый на новом", () => {
    const z = znaki(podsvetitSotnyu(SVG, [iz({ bylo: [[1, 1], [3, 1]], stalo: [[1, 2], [3, 2]] })], "L0"));
    expect(Object.keys(z).sort()).toEqual(["stena-bylo", "stena-pereneseno"]);
    expect(z["stena-bylo"]).toContain("fill:none");
    expect(z["stena-pereneseno"]).toContain("fill:#b06a4a");
  });

  it("три вида не совпадают друг с другом", () => {
    const a = podsvetitSotnyu(SVG, [iz({ chto: "udaleno" })], "L0");
    const b = podsvetitSotnyu(SVG, [iz({ chto: "dobavleno" })], "L0");
    const c = podsvetitSotnyu(SVG, [iz({ stalo: [[1, 2], [3, 2]] })], "L0");
    expect(new Set([a, b, c]).size).toBe(3);
  });

  it("проём изменён — сам проём цветом, тонкой линией (уже стены), а не рыжая полоса толщиной со стену", () => {
    const z = znaki(podsvetitSotnyu(SVG, [iz({ vid: "proem", bylo: [[1.54, 0.23], [1.54, 0.93]], stalo: [[1.54, 0.155], [1.54, 1.0]] })], "L0"));
    const sam = /stroke-width:(\d+)/.exec(z["proem-izmeneno"]!)![1]!;
    expect(Number(sam)).toBeLessThan(20);                       // стена на плане — 20 см
    expect(z["proem-izmeneno"]).toContain("fill:none");
    expect(z["proem-bylo"]).toContain("stroke-dasharray");      // прежнее место — пунктиром
  });

  it("другой этаж не отмечается; подпись, которая поменялась, красится текстом", () => {
    expect(znaki(podsvetitSotnyu(SVG, [iz({ uroven: "L1" })], "L0"))).toEqual({});
    const r = podsvetitSotnyu(SVG, [iz({ vid: "podpis", stalo: [[1, 0.5], [2, 0.5], [2, 1.5], [1, 1.5]], bylo: undefined })], "L0");
    expect(r).toContain('data-izm="tekst"');
  });
});

describe("текст отказа для человека", () => {
  it("нет места на диске — своими словами: не вина просьбы, текст сохранён, что делать", () => {
    const t = prichinaOtkaza("на сервере не хватает места на диске (сторож DiskLow), сборка не запускалась")!;
    expect(t).toMatch(/не хватает места/);
    expect(t).toMatch(/не в вашей просьбе/);
    expect(t).toMatch(/Ещё раз/);
    expect(t).not.toMatch(/DiskLow|rc=|\{/);
  });

  it("не уложились в срок — «сервер занят»; неизвестное и пустое — null (общий текст), сырой ответ не показывается", () => {
    expect(prichinaOtkaza("Otkaz: сборка листа не уложилась в 900 с")).toMatch(/Сервер сейчас занят/);
    expect(prichinaOtkaza("не дождались ответа в срок")).toMatch(/Сервер сейчас занят/);
    expect(prichinaOtkaza('лист не собрался (rc=3): {"code":"x"}')).toBeNull();
    expect(prichinaOtkaza(null)).toBeNull();
    expect(prichinaOtkaza(undefined)).toBeNull();
  });
});

describe("строка «что изменилось»", () => {
  it("проба 1: проём между гардеробной и прихожей — по названиям комнат плана, не по тексту человека", () => {
    const s = strokaIzmenenij([iz({ vid: "proem", bylo: [[1.54, 0.23], [1.54, 0.93]], stalo: [[1.54, 0.155], [1.54, 1.0]] })], PLAN, PLAN);
    expect(s).toBe("Проём изменён между «Гардеробная» и «Прихожая»");
  });

  it("убранная стена ищется в ПРЕЖНЕМ плане (в новом комнаты могли слиться)", () => {
    const novyj = { levels: [{ id: "L0", rooms: [{ name: "Общая", polygon: [[0, 0], [4, 0], [4, 2], [0, 2]] }] }] };
    const s = strokaIzmenenij([iz({ chto: "udaleno", bylo: [[1.54, 0], [1.54, 2]], stalo: undefined })], novyj, PLAN);
    expect(s).toBe("Убрана стена между «Гардеробная» и «Прихожая»");
  });

  it("добавлено и убрано называются по-разному; больше трёх — «и ещё N»; повтор не дублируется", () => {
    const list = [iz({ vid: "stena", chto: "dobavleno" }), iz({ vid: "mebel", chto: "udaleno" }), iz({ vid: "komnata", chto: "izmeneno" }), iz({ vid: "lestnica", chto: "dobavleno" }), iz({ vid: "proem", chto: "udaleno" }), iz({ vid: "proem", chto: "udaleno" })];
    const s = strokaIzmenenij(list, null, null);
    expect(s).toContain("Добавлена стена");
    expect(s).toContain("Убрана мебель");
    expect(s).toMatch(/ и ещё 2$/);
    expect(s.split(";").length).toBe(3);
  });

  it("изменений нет — честно «Ничего не изменено» и причина (заметка нейросети, иначе общая)", () => {
    expect(strokaIzmenenij([], PLAN, PLAN)).toBe(`${NICHEGO}: дверь не нашёл`);
    expect(strokaIzmenenij(undefined, {}, {})).toBe(`${NICHEGO}: нейросеть оставила план как был`);
    expect(strokaIzmenenij([], { meta: { notes: "x".repeat(300) } }, null).length).toBeLessThan(170);
    // как на пробе e050: служебная приставка снимается, обрезка — по границе предложения, не посреди слова
    const zam = "доработка: изменений нет. Комментарий просит переименовать r4 в «Ванная», но это противоречит листу. В помещении 4 вверху нарисован унитаз: бачок-прямоугольник и овал с кругом. Ниже ванна.";
    const plan = { levels: [{ id: "L0", rooms: [{ id: "r4", name: "Санузел", polygon: [[0, 0], [1, 0], [1, 1]] }] }], meta: { notes: zam } };
    expect(strokaIzmenenij([], plan, null)).toBe(`${NICHEGO}: Комментарий просит переименовать «Санузел» в «Ванная», но это противоречит листу.`);
  });

  it("служебные номера комнат («r4 (помещение 4)») → название с плана; номера нет на плане — «комната», без «r…»", () => {
    const plan = { levels: [{ id: "L0", rooms: [{ id: "r4", name: "Санузел" }, { id: "r2", name: "Кухня" }] }] };
    expect(nazvaniyaVmestoNomerov("r4 (помещение 4) рядом с r2, а r9 нет", plan)).toBe("«Санузел» рядом с «Кухня», а комната нет");
    expect(nazvaniyaVmestoNomerov("в r4 унитаз", null)).toBe("в комната унитаз");
    expect(nazvaniyaVmestoNomerov("цвет r4ed и RAL9005", plan)).toBe("цвет r4ed и RAL9005");
  });
});
