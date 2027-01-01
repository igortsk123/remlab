import { describe, expect, it } from "vitest";
import {
  ANKETA_MAKS_VOPROSOV,
  ANKETA_PODPIS,
  ANKETA_VIDY,
  anketa,
  anketaPodpis,
  type Anketa,
} from "@/contracts/catalog-questionnaire";

// План Астры № 129: контракт анкеты товара. Предусмотрены результат, спор, отсутствие и ошибка — и они не путаются.
const KOGDA = "2026-12-31T21:00:00Z";
const OTV = [
  { vopros: "tip", otvet: "диван" },
  { vopros: "material", otvet: "ткань" },
];
const rezultat = { vid: "rezultat", otvety: OTV, kogda: KOGDA };
const spor = {
  vid: "spor",
  soglasovano: [OTV[0]],
  raznoglasiya: [{ vopros: "material", a: "ткань", b: "кожа" }],
  kogda: KOGDA,
};
const otsutstvie = { vid: "otsutstvie", prichina: "ne_zapuskalas" };
const oshibka = { vid: "oshibka", kod: "tajm_aut", tekst: "Не уложились во время", kogda: KOGDA };
const ok = (v: unknown) => anketa.safeParse(v).success;

describe("анкета: четыре вида принимаются", () => {
  it("результат, спор, отсутствие и ошибка разбираются и узнаются по `vid`", () => {
    for (const v of [rezultat, spor, otsutstvie, oshibka]) expect(ok(v)).toBe(true);
    expect(anketa.parse(rezultat).vid).toBe("rezultat");
    expect(anketa.parse(spor).vid).toBe("spor");
    expect(anketa.parse(otsutstvie).vid).toBe("otsutstvie");
    expect(anketa.parse(oshibka).vid).toBe("oshibka");
  });
  it("список видов и слова экрана — одно и то же множество, слова разные", () => {
    expect([...ANKETA_VIDY]).toEqual(["rezultat", "spor", "otsutstvie", "oshibka"]);
    expect(Object.keys(ANKETA_PODPIS).sort()).toEqual([...ANKETA_VIDY].sort());
    expect(new Set(Object.values(ANKETA_PODPIS)).size).toBe(ANKETA_VIDY.length);
  });
  it("спор может не иметь согласованных вопросов (все ответы разошлись)", () => {
    expect(ok({ ...spor, soglasovano: [] })).toBe(true);
  });
  it("причины отсутствия и коды ошибки — закрытые списки, каждое значение принимается", () => {
    for (const prichina of ["ne_zapuskalas", "net_foto", "ne_nuzhna"]) expect(ok({ vid: "otsutstvie", prichina })).toBe(true);
    for (const kod of ["otvet_pustoj", "otvet_nechitaem", "tajm_aut", "nedostupno"]) expect(ok({ ...oshibka, kod })).toBe(true);
    expect(ok({ ...oshibka, tekst: null })).toBe(true);
  });
  it("закрытые списки отклоняют чужое: неизвестная причина отсутствия и неизвестный код ошибки — отказ контракта", () => {
    for (const prichina of ["ne_izvestno", "NET_FOTO", "net foto", "", " net_foto", "net_foto ", null, 1])
      expect(ok({ vid: "otsutstvie", prichina })).toBe(false);
    for (const kod of ["ne_izvestno", "TAJM_AUT", "tajm-aut", "", " tajm_aut", "tajm_aut ", null, 500])
      expect(ok({ ...oshibka, kod })).toBe(false);
    // код ошибки и причина отсутствия — разные списки: значение одного в другом не проходит
    expect(ok({ vid: "otsutstvie", prichina: "tajm_aut" })).toBe(false);
    expect(ok({ ...oshibka, kod: "net_foto" })).toBe(false);
    // поле не опускается
    expect(ok({ vid: "otsutstvie", prichina: undefined })).toBe(false);
    expect(ok(Object.fromEntries(Object.entries(oshibka).filter(([k]) => k !== "kod")))).toBe(false);
  });
});

describe("анкета: виды не подменяют друг друга", () => {
  it("«пусто» — не результат: анкета без ответов отклоняется", () => {
    expect(ok({ ...rezultat, otvety: [] })).toBe(false);
  });
  it("отсутствие не несёт ни кода ошибки, ни ответов, ни времени; ошибка не несёт причины отсутствия", () => {
    expect(ok({ ...otsutstvie, kod: "tajm_aut" })).toBe(false);
    expect(ok({ ...otsutstvie, otvety: OTV })).toBe(false);
    expect(ok({ ...otsutstvie, kogda: KOGDA })).toBe(false);
    expect(ok({ ...oshibka, prichina: "ne_zapuskalas" })).toBe(false);
    expect(ok({ vid: "otsutstvie" })).toBe(false);
    expect(ok({ vid: "oshibka", kogda: KOGDA, tekst: null })).toBe(false);
  });
  it("спор — это расхождение: без расхождений и с одинаковыми ответами отклоняется", () => {
    expect(ok({ ...spor, raznoglasiya: [] })).toBe(false);
    expect(ok({ ...spor, raznoglasiya: [{ vopros: "material", a: "ткань", b: "ткань" }] })).toBe(false);
  });
  it("результат не принимает расхождений, спор — «otvety» (поля чужого вида)", () => {
    expect(ok({ ...rezultat, raznoglasiya: spor.raznoglasiya })).toBe(false);
    expect(ok({ ...spor, otvety: OTV })).toBe(false);
  });
  it("вопрос не повторяется: в результате дважды, в споре дважды и сразу в согласованных и в расхождениях", () => {
    expect(ok({ ...rezultat, otvety: [OTV[0], OTV[0]] })).toBe(false);
    expect(ok({ ...spor, raznoglasiya: [spor.raznoglasiya[0], { vopros: "material", a: "ткань", b: "лен" }] })).toBe(false);
    expect(ok({ ...spor, soglasovano: [OTV[1]] })).toBe(false);
  });
});

describe("анкета: границы и мусор", () => {
  it("лишние поля, неизвестный вид, вид не строкой — отказ", () => {
    expect(ok({ ...rezultat, лишнее: 1 })).toBe(false);
    expect(ok({ vid: "drugoe" })).toBe(false);
    expect(ok({})).toBe(false);
    expect(ok(null)).toBe(false);
    expect(ok({ ...otsutstvie, vid: 1 })).toBe(false);
  });
  it("время — ISO с часовым поясом; «вчера», дата без времени и время без пояса — отказ", () => {
    for (const kogda of ["вчера", "2026-12-31", "2026-12-31T21:00:00"]) {
      expect(ok({ ...rezultat, kogda })).toBe(false);
      expect(ok({ ...oshibka, kogda })).toBe(false);
    }
  });
  it("ключ вопроса — латиницей в нижнем регистре; пустой и чужой вид отклоняется; ответ — не пустой и ≤200", () => {
    for (const vopros of ["", "Tip", "тип", "1tip", "tip tip"]) expect(ok({ ...rezultat, otvety: [{ vopros, otvet: "x" }] })).toBe(false);
    expect(ok({ ...rezultat, otvety: [{ vopros: "tip", otvet: "   " }] })).toBe(false);
    expect(ok({ ...rezultat, otvety: [{ vopros: "tip", otvet: "я".repeat(201) }] })).toBe(false);
    expect(ok({ ...rezultat, otvety: [{ vopros: "tip", otvet: "я".repeat(200) }] })).toBe(true);
  });
  it("число вопросов ограничено, текст ошибки ≤200 и не пустой", () => {
    const many = (n: number) => Array.from({ length: n }, (_, i) => ({ vopros: `q${i}`, otvet: "да" }));
    expect(ANKETA_MAKS_VOPROSOV).toBe(60);
    expect(ok({ ...rezultat, otvety: many(60) })).toBe(true);
    expect(ok({ ...rezultat, otvety: many(61) })).toBe(false);
    expect(ok({ ...spor, raznoglasiya: Array.from({ length: 61 }, (_, i) => ({ vopros: `r${i}`, a: "да", b: "нет" })) })).toBe(false);
    expect(ok({ ...oshibka, tekst: "я".repeat(201) })).toBe(false);
    expect(ok({ ...oshibka, tekst: "  " })).toBe(false);
  });
});

describe("анкета: подпись для экрана", () => {
  it("каждый вид — своё слово; отсутствие называет причину, спор — число расхождений", () => {
    const parsed = [rezultat, spor, otsutstvie, oshibka].map((v) => anketa.parse(v) as Anketa);
    const words = parsed.map(anketaPodpis);
    expect(new Set(words).size).toBe(4);
    expect(words[0]).toBe("Анкета заполнена");
    expect(words[1]).toBe("Оценки расходятся: 1");
    expect(words[2]).toBe("Анкеты нет: ещё не запускалась");
    expect(words[3]).toBe("Анкета не получилась");
  });
  it("три причины отсутствия — три разные подписи", () => {
    const w = ["ne_zapuskalas", "net_foto", "ne_nuzhna"].map((prichina) => anketaPodpis(anketa.parse({ vid: "otsutstvie", prichina })));
    expect(new Set(w).size).toBe(3);
  });
});
