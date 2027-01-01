import { describe, expect, it } from "vitest";
import {
  INICIATORY_ZAMENY,
  PRICHINY_ZAMENY,
  gdeIspolzuetsya,
  klyuchKvartiry,
  klyuchModeli,
  klyuchTovara,
  primenitZamenu,
  razobratKlyuch,
  sobratIndeks,
  sobratSvyaz,
  sostoyanieZameny,
  tovaryKvartiry,
  zamenaSobytie,
  type SvyazVhod,
  type ZamenaSobytie,
} from "@/contracts/catalog-plan-binding";

// Z4179 (план Астры № 1041): общая связь магазин → товар → версия модели → задание → комната → версия квартиры.
// Поправка владельца TG 2000: замена товара не списывает; связь исходного товара с заменой не теряется; повтор старого события не отменяет новое.

const A = { magazin_mid: 7, tovar_id: 101 };
const B = { magazin_mid: 7, tovar_id: 202 };
const C = { magazin_mid: 9, tovar_id: 303 };
const svyaz = (patch: Partial<SvyazVhod> = {}): SvyazVhod => ({
  magazin_mid: 7, tovar_id: 101, model_versiya: 1, zadanie_id: 11, komnata_id: 21, kvartira_id: 31, kvartira_versiya: 1, ...patch,
});
const zamena = (id: string, from: typeof A, to: typeof A, proizoshlo: string, patch: Partial<ZamenaSobytie> = {}): ZamenaSobytie => ({
  sobytie_id: id, iskhodnyj: from, novyj: to, prichina: "net_v_nalichii", iniciator: "sistema", proizoshlo, spisano: 0, ...patch,
});

describe("ключи товара и модели", () => {
  it("одноимённые товары разных магазинов — разные ключи, один и тот же номер в двух магазинах — тоже", () => {
    expect(klyuchTovara({ magazin_mid: 7, tovar_id: 101 })).toBe("m7:t101");
    expect(klyuchTovara({ magazin_mid: 9, tovar_id: 101 })).toBe("m9:t101");
    expect(klyuchTovara({ magazin_mid: 7, tovar_id: 101 })).not.toBe(klyuchTovara({ magazin_mid: 9, tovar_id: 101 }));
  });
  it("ключ разбирается обратно, кривая форма — null", () => {
    expect(razobratKlyuch(klyuchTovara(C))).toEqual(C);
    for (const bad of ["", "m7", "t101", "m7:t0", "m0:t5", "m07:t5", "t101:m7", "m7:t101/v1", "m-1:t5"]) expect(razobratKlyuch(bad), bad).toBeNull();
  });
  it("версия модели входит в ключ; версия меньше 1 не бывает", () => {
    expect(klyuchModeli(A, 1)).toBe("m7:t101/v1");
    expect(klyuchModeli(A, 2)).not.toBe(klyuchModeli(A, 1));
    expect(() => klyuchModeli(A, 0)).toThrow();
    expect(() => klyuchModeli(A, 1.5)).toThrow();
  });
  it("товар без магазина или с нулём не принимается", () => {
    expect(() => klyuchTovara({ magazin_mid: 0, tovar_id: 1 })).toThrow();
    expect(() => klyuchTovara({ tovar_id: 1 } as never)).toThrow();
  });
});

describe("связь товар → модель → задание → комната → версия квартиры", () => {
  it("собирается с ключами товара и модели", () => {
    const s = sobratSvyaz(svyaz({ model_versiya: 3 }));
    expect(s.klyuch_tovara).toBe("m7:t101");
    expect(s.klyuch_modeli).toBe("m7:t101/v3");
    expect(s).toMatchObject({ zadanie_id: 11, komnata_id: 21, kvartira_id: 31, kvartira_versiya: 1 });
  });
  it("каждое звено цепочки обязательно и положительное", () => {
    for (const k of ["magazin_mid", "tovar_id", "model_versiya", "zadanie_id", "komnata_id", "kvartira_id", "kvartira_versiya"] as const) {
      expect(() => sobratSvyaz(svyaz({ [k]: 0 }))).toThrow();
      expect(() => sobratSvyaz(svyaz({ [k]: 1.5 }))).toThrow();
      const bez: Record<string, unknown> = { ...svyaz() };
      delete bez[k];
      expect(() => sobratSvyaz(bez as never), k).toThrow();
    }
  });
  it("где стоит товар: только этот товар этого магазина", () => {
    const ind = sobratIndeks([
      svyaz(),
      svyaz({ komnata_id: 22, zadanie_id: 12 }),
      svyaz({ magazin_mid: 9 }), // тот же номер товара, другой магазин
      svyaz({ tovar_id: 202 }),
    ]);
    expect(gdeIspolzuetsya(ind, A).map((s) => s.komnata_id)).toEqual([21, 22]);
    expect(gdeIspolzuetsya(ind, { magazin_mid: 9, tovar_id: 101 })).toHaveLength(1);
    expect(gdeIspolzuetsya(ind, { magazin_mid: 8, tovar_id: 101 })).toEqual([]);
  });
  it("по версии модели: старая и новая версии не смешиваются", () => {
    const ind = sobratIndeks([svyaz({ model_versiya: 1 }), svyaz({ model_versiya: 2, kvartira_versiya: 2 })]);
    expect(gdeIspolzuetsya(ind, A, 1).map((s) => s.kvartira_versiya)).toEqual([1]);
    expect(gdeIspolzuetsya(ind, A, 2).map((s) => s.kvartira_versiya)).toEqual([2]);
    expect(gdeIspolzuetsya(ind, A, 3)).toEqual([]);
    expect(gdeIspolzuetsya(ind, A)).toHaveLength(2);
  });
  it("из квартиры — к её товарам, версия квартиры учитывается", () => {
    const ind = sobratIndeks([svyaz(), svyaz({ tovar_id: 202, komnata_id: 22 }), svyaz({ kvartira_versiya: 2 })]);
    expect(klyuchKvartiry(31, 1)).toBe("31/v1");
    expect(tovaryKvartiry(ind, 31, 1).map((s) => s.tovar_id)).toEqual([101, 202]);
    expect(tovaryKvartiry(ind, 31, 2).map((s) => s.tovar_id)).toEqual([101]);
    expect(tovaryKvartiry(ind, 99, 1)).toEqual([]);
  });
  it("точный повтор связи схлопывается, конфликтов нет", () => {
    const ind = sobratIndeks([svyaz(), svyaz(), svyaz()]);
    expect(gdeIspolzuetsya(ind, A)).toHaveLength(1);
    expect(ind.konflikty).toEqual([]);
  });
  it("две версии модели одного товара в одной комнате одной версии квартиры — конфликт; в разных версиях квартиры — нет", () => {
    const ind = sobratIndeks([svyaz({ model_versiya: 1 }), svyaz({ model_versiya: 2, zadanie_id: 12 })]);
    expect(ind.konflikty).toEqual([{ klyuch_tovara: "m7:t101", kvartira_id: 31, kvartira_versiya: 1, komnata_id: 21, versii_modeli: [1, 2] }]);
    const ok = sobratIndeks([svyaz({ model_versiya: 1 }), svyaz({ model_versiya: 2, zadanie_id: 12, kvartira_versiya: 2 })]);
    expect(ok.konflikty).toEqual([]);
  });
  it("один товар в двух комнатах с одной версией модели — не конфликт", () => {
    expect(sobratIndeks([svyaz(), svyaz({ komnata_id: 22 })]).konflikty).toEqual([]);
  });
});

describe("замена товара: связь не теряется, ничего не списывается", () => {
  it("списки причин и инициаторов — как сейчас", () => {
    expect([...PRICHINY_ZAMENY]).toEqual(["snyat_s_prodazhi", "net_v_nalichii", "model_ne_dopushchena", "pravka_agenta"]);
    expect([...INICIATORY_ZAMENY]).toEqual(["sistema", "agent", "vladelec"]);
  });
  it("списание замены — только 0 (TG 2000)", () => {
    expect(zamenaSobytie.safeParse(zamena("e1", A, B, "2027-01-01T10:00:00Z")).success).toBe(true);
    for (const n of [1, -1, 0.5]) expect(zamenaSobytie.safeParse(zamena("e1", A, B, "2027-01-01T10:00:00Z", { spisano: n as never })).success).toBe(false);
    const bez: Record<string, unknown> = { ...zamena("e1", A, B, "2027-01-01T10:00:00Z") };
    delete bez.spisano;
    expect(zamenaSobytie.safeParse(bez).success).toBe(false);
  });
  it("событие замены: тот же товар, кривая дата, пустой номер, неизвестная причина — отказ", () => {
    expect(zamenaSobytie.safeParse(zamena("e1", A, A, "2027-01-01T10:00:00Z")).success).toBe(false);
    expect(zamenaSobytie.safeParse(zamena("e1", A, B, "вчера")).success).toBe(false);
    expect(zamenaSobytie.safeParse(zamena("", A, B, "2027-01-01T10:00:00Z")).success).toBe(false);
    expect(zamenaSobytie.safeParse(zamena("e1", A, B, "2027-01-01T10:00:00Z", { prichina: "просто так" as never })).success).toBe(false);
  });
  it("товар с тем же номером в другом магазине — другой товар, замена на него допустима", () => {
    expect(zamenaSobytie.safeParse(zamena("e1", A, { magazin_mid: 9, tovar_id: 101 }, "2027-01-01T10:00:00Z")).success).toBe(true);
  });
  it("одна замена: текущий — новый, начальный помнится", () => {
    const s = sostoyanieZameny(A, [zamena("e1", A, B, "2027-01-01T10:00:00Z")]);
    expect(s.tekushij).toEqual(B);
    expect(s.nachalnyj).toEqual(A);
    expect(s.cepochka).toEqual(["m7:t101", "m7:t202"]);
    expect(s.istoriya).toHaveLength(1);
    expect(s.istoriya[0]).toMatchObject({ primeneno: true, propusk: null });
  });
  it("без событий — товар тот же, цепочка из одного звена", () => {
    const s = sostoyanieZameny(A, []);
    expect(s.tekushij).toEqual(A);
    expect(s.cepochka).toEqual(["m7:t101"]);
    expect(s.istoriya).toEqual([]);
  });
  it("цепочка A → B → C: вся видна, начальный не теряется", () => {
    const s = sostoyanieZameny(A, [zamena("e1", A, B, "2027-01-01T10:00:00Z"), zamena("e2", B, C, "2027-01-01T11:00:00Z")]);
    expect(s.tekushij).toEqual(C);
    expect(s.nachalnyj).toEqual(A);
    expect(s.cepochka).toEqual(["m7:t101", "m7:t202", "m9:t303"]);
  });
  it("порядок прихода не важен: более позднее событие пришло первым", () => {
    const e1 = zamena("e1", A, B, "2027-01-01T10:00:00Z");
    const e2 = zamena("e2", B, C, "2027-01-01T11:00:00Z");
    expect(sostoyanieZameny(A, [e2, e1])).toEqual(sostoyanieZameny(A, [e1, e2]));
    expect(sostoyanieZameny(A, [e2, e1]).tekushij).toEqual(C);
  });
  it("повтор того же события (тот же номер) ничего не меняет и в историю не добавляется", () => {
    const e1 = zamena("e1", A, B, "2027-01-01T10:00:00Z");
    const e2 = zamena("e2", B, C, "2027-01-01T11:00:00Z");
    const s = sostoyanieZameny(A, [e1, e2, e1, e1]);
    expect(s.tekushij).toEqual(C);
    expect(s.istoriya).toHaveLength(2);
  });
  it("повтор старого события под новым номером не отменяет новое", () => {
    const e1 = zamena("e1", A, B, "2027-01-01T10:00:00Z");
    const e2 = zamena("e2", B, C, "2027-01-01T11:00:00Z");
    const povtor = zamena("e3", A, B, "2027-01-01T12:00:00Z");
    const s = sostoyanieZameny(A, [e1, e2, povtor]);
    expect(s.tekushij).toEqual(C);
    expect(s.cepochka).toEqual(["m7:t101", "m7:t202", "m9:t303"]);
    expect(s.istoriya.map((z) => [z.sobytie.sobytie_id, z.primeneno])).toEqual([["e1", true], ["e2", true], ["e3", false]]);
    expect(s.istoriya[2]!.propusk).toBe("ustarelo_ne_ot_tekushego");
  });
  it("старое событие, пришедшее после нового, тоже не отменяет его", () => {
    const e1 = zamena("e1", A, B, "2027-01-01T10:00:00Z");
    const e2 = zamena("e2", B, C, "2027-01-01T11:00:00Z");
    const staroe = zamena("e0", A, B, "2027-01-01T09:00:00Z");
    expect(sostoyanieZameny(A, [e2, e1, staroe]).tekushij).toEqual(C);
  });
  it("событие не от текущего товара в историю попадает, товар не меняет", () => {
    const s = sostoyanieZameny(A, [zamena("e1", C, B, "2027-01-01T10:00:00Z")]);
    expect(s.tekushij).toEqual(A);
    expect(s.istoriya).toHaveLength(1);
    expect(s.istoriya[0]).toMatchObject({ primeneno: false });
  });
  it("одинаковое время: порядок по номеру события, результат не зависит от прихода", () => {
    const a = zamena("a", A, B, "2027-01-01T10:00:00Z");
    const b = zamena("b", B, C, "2027-01-01T10:00:00Z");
    expect(sostoyanieZameny(A, [b, a]).tekushij).toEqual(C);
    expect(sostoyanieZameny(A, [a, b]).tekushij).toEqual(C);
  });
  it("время сравнивается как время, а не как строка (часовой пояс)", () => {
    const e1 = zamena("e1", A, B, "2027-01-01T10:00:00+05:00"); // 05:00 UTC
    const e2 = zamena("e2", B, C, "2027-01-01T08:00:00Z");
    expect(sostoyanieZameny(A, [e2, e1]).tekushij).toEqual(C);
  });
  it("primenitZamenu = свёртка по всем событиям; входные данные не меняются", () => {
    const e1 = zamena("e1", A, B, "2027-01-01T10:00:00Z");
    const e2 = zamena("e2", B, C, "2027-01-01T11:00:00Z");
    const prezhnie = [e2];
    const kopiya = JSON.stringify(prezhnie);
    expect(primenitZamenu(A, prezhnie, e1)).toEqual(sostoyanieZameny(A, [e1, e2]));
    expect(JSON.stringify(prezhnie)).toBe(kopiya);
  });
  it("кривое событие в списке — исключение, а не тихий пропуск", () => {
    expect(() => sostoyanieZameny(A, [zamena("e1", A, B, "2027-01-01T10:00:00Z", { spisano: 1 as never })])).toThrow();
  });
});
