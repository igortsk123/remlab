import { describe, expect, it } from "vitest";
import { ISTOCHNIKI_RAZMERA, PRICHINY_OTLOZHENIYA, SOSTOYANIYA_NALICHIYA, otlozhennyeOtvet, otlozhennyjTovar, sobratOtvet } from "@/contracts/catalog-deferred";

// Z3416 (план Астры № 127): у отложенного товара есть причина, доступный размер, состояние и дата. Списки записаны литералами.
const RAZMER_NET = { sh: null, g: null, v: null, istochnik: null };
const OK = {
  id: 101, shop_mid: 7, nazvanie: "Диван Тест", prichina: "net_razmera", razmer: RAZMER_NET, sostoyanie: "v_nalichii", data: "2026-12-30T07:00:00Z",
};
const bad = (patch: object) => otlozhennyjTovar.safeParse({ ...OK, ...patch });

describe("контракт отложенных товаров (№ 127)", () => {
  it("списки причин, источников размера и состояний — как сейчас", () => {
    expect([...PRICHINY_OTLOZHENIYA]).toEqual(["net_razmera", "net_v_nalichii", "neizvestno_antibot", "sajt_ne_otvechaet", "propal_iz_fida"]);
    expect([...ISTOCHNIKI_RAZMERA]).toEqual(["katalog", "nazvanie", "role_prior", "shape_rule", "drawing"]);
    expect([...SOSTOYANIYA_NALICHIYA]).toEqual(["v_nalichii", "net_v_nalichii", "neizvestno"]);
  });

  it("нормальная запись проходит; без причины, состояния или даты — нет", () => {
    expect(otlozhennyjTovar.safeParse(OK).success).toBe(true);
    for (const k of ["prichina", "razmer", "sostoyanie", "data"]) {
      const rest = Object.fromEntries(Object.entries(OK).filter(([name]) => name !== k));
      expect([k, otlozhennyjTovar.safeParse(rest).success]).toEqual([k, false]);
    }
  });

  it("дата — настоящая дата со временем, не любая строка", () => {
    expect(bad({ data: "вчера" }).success).toBe(false);
    expect(bad({ data: "2026-12-30" }).success).toBe(false);
  });

  it("размер: оси без данных — null, ноль и минус не бывают, источник есть тогда и только тогда, когда есть ось", () => {
    expect(bad({ razmer: { sh: 200, g: null, v: null, istochnik: "nazvanie" } }).success).toBe(true);
    expect(bad({ prichina: "propal_iz_fida", razmer: { sh: 0, g: 90, v: 80, istochnik: "katalog" } }).success).toBe(false);
    expect(bad({ prichina: "propal_iz_fida", razmer: { sh: -5, g: 90, v: 80, istochnik: "katalog" } }).success).toBe(false);
    expect(bad({ prichina: "propal_iz_fida", razmer: { sh: 200, g: 90, v: 80, istochnik: null } }).success).toBe(false);
    expect(bad({ prichina: "propal_iz_fida", razmer: { sh: null, g: null, v: null, istochnik: "katalog" } }).success).toBe(false);
    expect(bad({ prichina: "propal_iz_fida", razmer: { sh: 200, g: 90, v: 80, istochnik: "выдумка" } }).success).toBe(false);
  });

  it("причина «нет размера» не вяжется с полным размером", () => {
    expect(bad({ razmer: { sh: 200, g: 90, v: 80, istochnik: "katalog" } }).success).toBe(false);
    expect(bad({ prichina: "propal_iz_fida", razmer: { sh: 200, g: 90, v: 80, istochnik: "katalog" } }).success).toBe(true);
  });

  it("сбой сайта и антибот — только «неизвестно», никогда «нет в наличии»", () => {
    for (const prichina of ["neizvestno_antibot", "sajt_ne_otvechaet"]) {
      expect([prichina, bad({ prichina, sostoyanie: "net_v_nalichii" }).success]).toEqual([prichina, false]);
      expect([prichina, bad({ prichina, sostoyanie: "neizvestno" }).success]).toEqual([prichina, true]);
    }
    expect(bad({ prichina: "net_v_nalichii", sostoyanie: "v_nalichii" }).success).toBe(false);
    expect(bad({ prichina: "net_v_nalichii", sostoyanie: "net_v_nalichii" }).success).toBe(true);
  });

  it("ответ: счётчики по причинам считаются по списку, нули пишутся, расхождение схема не пропускает", () => {
    const t2 = { ...OK, id: 102, prichina: "propal_iz_fida" };
    const o = sobratOtvet([OK, t2, { ...t2, id: 103 }] as never);
    expect(o.po_prichinam).toEqual({ net_razmera: 1, net_v_nalichii: 0, neizvestno_antibot: 0, sajt_ne_otvechaet: 0, propal_iz_fida: 2 });
    expect(sobratOtvet([]).po_prichinam).toEqual({ net_razmera: 0, net_v_nalichii: 0, neizvestno_antibot: 0, sajt_ne_otvechaet: 0, propal_iz_fida: 0 });
    expect(otlozhennyeOtvet.safeParse({ tovary: [OK], po_prichinam: { net_razmera: 1 } }).success).toBe(false);
  });
});
