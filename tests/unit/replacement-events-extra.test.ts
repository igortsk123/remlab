import { describe, expect, it } from "vitest";
import {
  gdeIspolzuetsya,
  sobratIndeks,
  sostoyanieZameny,
  tovaryKvartiry,
  type SvyazVhod,
  type ZamenaSobytie,
} from "@/contracts/catalog-plan-binding";

// Z4468 (доделка к Z4179, план Астры №1041; выжила поломка N10). Записываем ТЕКУЩЕЕ поведение контракта до подключения №1043 и №1046:
//  N10 — признак «точный повтор связи»: номер задания в него входит (то же место, та же версия модели, другое задание — не повтор);
//  (1) петля A→B, B→A и повтор первого события под НОВЫМ номером: применяется снова;
//  (2) при равном времени порядок по номеру события (строкой): законная замена B→C с «меньшим» номером помечается устаревшей.
// Пункты (1) и (2) — не одобрение, а снимок: что из этого похоже на дыру, написано рядом с тестами. Код контракта не менялся.

const A = { magazin_mid: 7, tovar_id: 101 };
const B = { magazin_mid: 7, tovar_id: 202 };
const C = { magazin_mid: 9, tovar_id: 303 };
const svyaz = (patch: Partial<SvyazVhod> = {}): SvyazVhod => ({
  magazin_mid: 7, tovar_id: 101, model_versiya: 1, zadanie_id: 11, komnata_id: 21, kvartira_id: 31, kvartira_versiya: 1, ...patch,
});
const zamena = (id: string, from: typeof A, to: typeof A, proizoshlo: string, patch: Partial<ZamenaSobytie> = {}): ZamenaSobytie => ({
  sobytie_id: id, iskhodnyj: from, novyj: to, prichina: "net_v_nalichii", iniciator: "sistema", proizoshlo, spisano: 0, ...patch,
});
const shagi = (s: ReturnType<typeof sostoyanieZameny>) => s.istoriya.map((z) => [z.sobytie.sobytie_id, z.primeneno]);

describe("N10: признак точного повтора связи (номер задания входит)", () => {
  it("то же место, та же версия модели, ТО ЖЕ задание — повтор, остаётся одна связь", () => {
    const ind = sobratIndeks([svyaz(), svyaz(), svyaz()]);
    expect(gdeIspolzuetsya(ind, A).map((s) => s.zadanie_id)).toEqual([11]);
    expect(tovaryKvartiry(ind, 31, 1)).toHaveLength(1);
  });

  it("то же место, та же версия модели, ДРУГОЕ задание — не повтор: обе связи остаются, по порядку прихода; конфликта нет (версия модели одна)", () => {
    const ind = sobratIndeks([svyaz({ zadanie_id: 11 }), svyaz({ zadanie_id: 12 })]);
    expect(gdeIspolzuetsya(ind, A).map((s) => s.zadanie_id)).toEqual([11, 12]);
    expect(tovaryKvartiry(ind, 31, 1).map((s) => s.zadanie_id)).toEqual([11, 12]);
    expect(ind.konflikty).toEqual([]);
  });

  it("повтор «с тем же заданием под другим номером»: у связи своего номера нет — признак тот же, схлопывается; задание 12 после 11 и снова 11 — ещё одно 11 не добавляется", () => {
    const ind = sobratIndeks([svyaz({ zadanie_id: 11 }), svyaz({ zadanie_id: 12 }), svyaz({ zadanie_id: 11 })]);
    expect(gdeIspolzuetsya(ind, A).map((s) => s.zadanie_id)).toEqual([11, 12]);
  });

  it("признак повтора целиком: комната, версия квартиры, версия модели, магазин и товар тоже различают связи", () => {
    const ind = sobratIndeks([
      svyaz(),
      svyaz({ komnata_id: 22 }),
      svyaz({ kvartira_versiya: 2 }),
      svyaz({ model_versiya: 2, zadanie_id: 13, kvartira_versiya: 3 }),
    ]);
    expect(gdeIspolzuetsya(ind, A)).toHaveLength(4);
    expect(gdeIspolzuetsya(ind, A, 2).map((s) => s.zadanie_id)).toEqual([13]);
    const other = sobratIndeks([svyaz(), svyaz({ magazin_mid: 9 }), svyaz({ tovar_id: 102 })]);
    expect(gdeIspolzuetsya(other, A)).toHaveLength(1);
    expect(gdeIspolzuetsya(other, { magazin_mid: 9, tovar_id: 101 })).toHaveLength(1);
    expect(gdeIspolzuetsya(other, { magazin_mid: 7, tovar_id: 102 })).toHaveLength(1);
  });

  it("то же задание, но ДРУГАЯ версия модели в том же месте — не повтор (версия модели входит в признак): обе связи остаются, место помечено конфликтом", () => {
    const ind = sobratIndeks([svyaz({ model_versiya: 1 }), svyaz({ model_versiya: 2 })]);
    expect(gdeIspolzuetsya(ind, A).map((s) => s.model_versiya)).toEqual([1, 2]);
    expect(gdeIspolzuetsya(ind, A, 2)).toHaveLength(1);
    expect(ind.konflikty).toEqual([{ klyuch_tovara: "m7:t101", kvartira_id: 31, kvartira_versiya: 1, komnata_id: 21, versii_modeli: [1, 2] }]);
  });

  it("другое задание с ДРУГОЙ версией модели в том же месте — это конфликт, а не повтор", () => {
    const ind = sobratIndeks([svyaz({ zadanie_id: 11, model_versiya: 1 }), svyaz({ zadanie_id: 12, model_versiya: 2 })]);
    expect(ind.konflikty).toEqual([{ klyuch_tovara: "m7:t101", kvartira_id: 31, kvartira_versiya: 1, komnata_id: 21, versii_modeli: [1, 2] }]);
    expect(gdeIspolzuetsya(ind, A)).toHaveLength(2);
  });
});

describe("(1) петля A→B, B→A и повтор первого события под новым номером", () => {
  const e1 = zamena("e1", A, B, "2027-01-01T10:00:00Z");
  const e2 = zamena("e2", B, A, "2027-01-01T11:00:00Z");

  it("A→B, B→A: возвращение на начальный товар, цепочка видна целиком, оба события применены", () => {
    const s = sostoyanieZameny(A, [e1, e2]);
    expect(s.tekushij).toEqual(A);
    expect(s.cepochka).toEqual(["m7:t101", "m7:t202", "m7:t101"]);
    expect(shagi(s)).toEqual([["e1", true], ["e2", true]]);
  });

  it("повтор первого события под НОВЫМ номером после возврата на A — применяется снова (текущий опять B); цепочка A→B→A→B", () => {
    const povtor = zamena("e3", A, B, "2027-01-01T12:00:00Z");
    const s = sostoyanieZameny(A, [e1, e2, povtor]);
    expect(s.tekushij).toEqual(B);
    expect(s.cepochka).toEqual(["m7:t101", "m7:t202", "m7:t101", "m7:t202"]);
    expect(shagi(s)).toEqual([["e1", true], ["e2", true], ["e3", true]]);
    expect(s.istoriya.map((z) => z.propusk)).toEqual([null, null, null]);
  });

  it("то же самое, когда повтор пришёл ПЕРВЫМ: результат от порядка прихода не зависит", () => {
    const povtor = zamena("e3", A, B, "2027-01-01T12:00:00Z");
    const a = sostoyanieZameny(A, [povtor, e2, e1]);
    const b = sostoyanieZameny(A, [e1, e2, povtor]);
    expect(a.tekushij).toEqual(B);
    expect(shagi(a)).toEqual(shagi(b));
    expect(a.cepochka).toEqual(b.cepochka);
  });

  it("тот же повтор, но ДО возврата (время между e1 и e2): уже не от текущего — пропуск, итог A", () => {
    const rano = zamena("e3", A, B, "2027-01-01T10:30:00Z");
    const s = sostoyanieZameny(A, [e1, e2, rano]);
    expect(s.tekushij).toEqual(A);
    expect(shagi(s)).toEqual([["e1", true], ["e3", false], ["e2", true]]);
    expect(s.istoriya[1]!.propusk).toBe("ustarelo_ne_ot_tekushego");
  });

  it("повтор с ТЕМ ЖЕ номером после возврата на A — пропуск по номеру, товар остаётся A", () => {
    const s = sostoyanieZameny(A, [e1, e2, e1]);
    expect(s.tekushij).toEqual(A);
    expect(s.istoriya).toHaveLength(2);
  });

  it("повтор под новым номером, когда текущий уже не A (цепочка ушла на C) — пропуск, C не отменён", () => {
    const e3 = zamena("e3", A, C, "2027-01-01T12:00:00Z");
    const povtor = zamena("e4", A, B, "2027-01-01T13:00:00Z");
    const s = sostoyanieZameny(A, [e1, e2, e3, povtor]);
    expect(s.tekushij).toEqual(C);
    expect(shagi(s)).toEqual([["e1", true], ["e2", true], ["e3", true], ["e4", false]]);
  });

  it("замена ничего не списывает и в петле: везде spisano 0", () => {
    const povtor = zamena("e3", A, B, "2027-01-01T12:00:00Z");
    for (const z of sostoyanieZameny(A, [e1, e2, povtor]).istoriya) expect(z.sobytie.spisano).toBe(0);
  });
});

describe("(2) равное время: порядок по номеру события (строкой)", () => {
  it("законная замена B→C с меньшим номером и замена A→B с большим в ту же секунду: B→C помечается устаревшей, итог B (а не C)", () => {
    const ab = zamena("b", A, B, "2027-01-01T10:00:00Z");
    const bc = zamena("a", B, C, "2027-01-01T10:00:00Z");
    for (const vhod of [[ab, bc], [bc, ab]]) {
      const s = sostoyanieZameny(A, vhod);
      expect(s.tekushij).toEqual(B);
      expect(s.cepochka).toEqual(["m7:t101", "m7:t202"]);
      expect(shagi(s)).toEqual([["a", false], ["b", true]]);
      expect(s.istoriya[0]!.propusk).toBe("ustarelo_ne_ot_tekushego");
    }
  });

  it("тот же набор, но номера по порядку цепочки (A→B меньше): B→C применяется, итог C — исход зависит только от номеров", () => {
    const ab = zamena("a", A, B, "2027-01-01T10:00:00Z");
    const bc = zamena("b", B, C, "2027-01-01T10:00:00Z");
    for (const vhod of [[ab, bc], [bc, ab]]) {
      const s = sostoyanieZameny(A, vhod);
      expect(s.tekushij).toEqual(C);
      expect(shagi(s)).toEqual([["a", true], ["b", true]]);
    }
  });

  it("номера сравниваются как строки: «e10» раньше «e2», поэтому при равном времени e10 (A→B) идёт перед e2 (B→C) и цепочка доходит до C", () => {
    const e10 = zamena("e10", A, B, "2027-01-01T10:00:00Z");
    const e2 = zamena("e2", B, C, "2027-01-01T10:00:00Z");
    const s = sostoyanieZameny(A, [e2, e10]);
    expect(s.istoriya.map((z) => z.sobytie.sobytie_id)).toEqual(["e10", "e2"]);
    expect(s.tekushij).toEqual(C);
  });

  it("разница в одну миллисекунду решает раньше номера: позднее событие с меньшим номером идёт после", () => {
    const ab = zamena("z", A, B, "2027-01-01T10:00:00.000Z");
    const bc = zamena("a", B, C, "2027-01-01T10:00:00.001Z");
    const s = sostoyanieZameny(A, [bc, ab]);
    expect(s.tekushij).toEqual(C);
    expect(shagi(s)).toEqual([["z", true], ["a", true]]);
  });

  it("время — это время, а не строка: «10:00+05:00» (05:00 UTC) раньше «08:00Z»; «…:00Z» раньше «…:00.500Z», хотя как строки они идут наоборот", () => {
    const zona = sostoyanieZameny(A, [zamena("z2", B, C, "2027-01-01T08:00:00Z"), zamena("z1", A, B, "2027-01-01T10:00:00+05:00")]);
    expect(zona.tekushij).toEqual(C);
    expect(shagi(zona)).toEqual([["z1", true], ["z2", true]]);
    const dolya = sostoyanieZameny(A, [zamena("d2", B, C, "2027-01-01T10:00:00.500Z"), zamena("d1", A, B, "2027-01-01T10:00:00Z")]);
    expect(dolya.tekushij).toEqual(C);
    expect(shagi(dolya)).toEqual([["d1", true], ["d2", true]]);
  });

  it("одно время в разной записи (+05:00 и Z) — это равное время, решает номер", () => {
    const ab = zamena("b", A, B, "2027-01-01T15:00:00+05:00");
    const bc = zamena("a", B, C, "2027-01-01T10:00:00Z");
    const s = sostoyanieZameny(A, [ab, bc]);
    expect(s.tekushij).toEqual(B);
    expect(shagi(s)).toEqual([["a", false], ["b", true]]);
  });
});
