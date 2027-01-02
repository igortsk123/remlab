import { describe, expect, it } from "vitest";
import {
  gdeIspolzuetsya,
  klyuchTovara,
  sobratIndeks,
  sostoyanieZameny,
  zamenaSobytie,
  type SvyazVhod,
  type TovarRef,
  type ZamenaSobytie,
} from "@/contracts/catalog-plan-binding";

// Z4488 (доделка к Z4468 и Z4179, план Астры №1041): два места, которые не убили ни тесты Z4179, ни тесты Z4468 — поломки q4 и q12. Код контракта не менялся.
//  q4  — конфликт «две версии модели одного товара» живёт в МЕСТЕ: товар + комната + версия квартиры. Чужая комната того же товара конфликтом не задевается.
//  q12 — замена сравнивает товар ВМЕСТЕ с магазином: номер товара 101 в магазине 7 и номер товара 101 в магазине 9 — разные товары.
// Значения и имена — из contracts/catalog-plan-binding.ts; база и сеть не нужны.

const svyaz = (patch: Partial<SvyazVhod> = {}): SvyazVhod => ({
  magazin_mid: 7, tovar_id: 101, model_versiya: 1, zadanie_id: 11, komnata_id: 21, kvartira_id: 31, kvartira_versiya: 1, ...patch,
});
const zamena = (id: string, from: TovarRef, to: TovarRef, proizoshlo: string): ZamenaSobytie => ({
  sobytie_id: id, iskhodnyj: from, novyj: to, prichina: "net_v_nalichii", iniciator: "sistema", proizoshlo, spisano: 0,
});
const shagi = (s: ReturnType<typeof sostoyanieZameny>) => s.istoriya.map((z) => [z.sobytie.sobytie_id, z.primeneno]);

describe("q4: комната вне места конфликта", () => {
  it("конфликт в комнате 21 не задевает комнаты 22 и 23, а разные версии модели в разных комнатах и в разных версиях квартиры — не конфликт", () => {
    const ind = sobratIndeks([
      svyaz({ komnata_id: 21, model_versiya: 1 }),
      svyaz({ komnata_id: 21, model_versiya: 2, zadanie_id: 12 }),
      svyaz({ komnata_id: 22, model_versiya: 1 }),
      svyaz({ komnata_id: 23, model_versiya: 2, zadanie_id: 12 }),
    ]);
    // конфликт один, и он назван по комнате 21 с обеими версиями; комнаты 22 и 23 в него не попали
    expect(ind.konflikty).toEqual([{ klyuch_tovara: "m7:t101", kvartira_id: 31, kvartira_versiya: 1, komnata_id: 21, versii_modeli: [1, 2] }]);
    // сами связи не потеряны: все четыре на месте
    expect(gdeIspolzuetsya(ind, { magazin_mid: 7, tovar_id: 101 })).toHaveLength(4);

    // без конфликта в комнате конфликта нет нигде: версия 1 в комнате 22 и версия 2 в комнате 23
    const bez = sobratIndeks([svyaz({ komnata_id: 22, model_versiya: 1 }), svyaz({ komnata_id: 23, model_versiya: 2, zadanie_id: 12 })]);
    expect(bez.konflikty).toEqual([]);

    // та же комната в другой версии квартиры — другое место: тоже не конфликт
    const versii = sobratIndeks([svyaz({ kvartira_versiya: 1, model_versiya: 1 }), svyaz({ kvartira_versiya: 2, model_versiya: 2, zadanie_id: 12 })]);
    expect(versii.konflikty).toEqual([]);

    // тот же номер комнаты и версии, но ДРУГОЙ товар (102) и ДРУГАЯ квартира (32) — это не то же место: версия 2 рядом с версией 1 первого товара не даёт конфликта
    const chuzhie = sobratIndeks([
      svyaz({ model_versiya: 1 }),
      svyaz({ tovar_id: 102, model_versiya: 2, zadanie_id: 12 }),
      svyaz({ kvartira_id: 32, model_versiya: 2, zadanie_id: 13 }),
    ]);
    expect(chuzhie.konflikty).toEqual([]);
    expect(gdeIspolzuetsya(chuzhie, { magazin_mid: 7, tovar_id: 101 })).toHaveLength(2);
  });
});

describe("q12: замена сравнивает товар вместе с магазином", () => {
  const X = { magazin_mid: 7, tovar_id: 101 };
  const Y = { magazin_mid: 9, tovar_id: 101 }; // тот же номер товара, другой магазин — другой товар
  const Z = { magazin_mid: 9, tovar_id: 500 };

  it("замена 101 из магазина 7 на 101 из магазина 9 — настоящая замена; события от «не того» магазина товар не меняют", () => {
    expect(klyuchTovara(X)).not.toBe(klyuchTovara(Y));
    // правильная замена принимается схемой, а замена на тот же товар — нет
    expect(zamenaSobytie.safeParse(zamena("e1", X, Y, "2027-01-01T10:00:00Z")).success).toBe(true);
    expect(zamenaSobytie.safeParse(zamena("e0", X, X, "2027-01-01T10:00:00Z")).success).toBe(false);

    const s = sostoyanieZameny(X, [zamena("e1", X, Y, "2027-01-01T10:00:00Z")]);
    expect(s.tekushij).toEqual(Y);
    expect(s.cepochka).toEqual(["m7:t101", "m9:t101"]);
    expect(shagi(s)).toEqual([["e1", true]]);

    // сейчас товар X (магазин 7); событие, у которого исходный — 101 из магазина 9, к нему не относится: пропуск
    const chuzhoj = sostoyanieZameny(X, [zamena("e2", Y, Z, "2027-01-01T11:00:00Z")]);
    expect(chuzhoj.tekushij).toEqual(X);
    expect(chuzhoj.cepochka).toEqual(["m7:t101"]);
    expect(shagi(chuzhoj)).toEqual([["e2", false]]);
    expect(chuzhoj.istoriya[0]!.propusk).toBe("ustarelo_ne_ot_tekushego");

    // теперь текущий Y (магазин 9); другая замена от X (магазин 7, тот же номер товара, что у Y) Y не трогает
    const posle = sostoyanieZameny(X, [zamena("e1", X, Y, "2027-01-01T10:00:00Z"), zamena("e3", X, Z, "2027-01-01T12:00:00Z")]);
    expect(posle.tekushij).toEqual(Y);
    expect(shagi(posle)).toEqual([["e1", true], ["e3", false]]);
  });
});
