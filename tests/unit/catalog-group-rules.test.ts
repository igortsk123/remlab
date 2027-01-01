import { describe, expect, it } from "vitest";
import {
  BLOKI_PRAVIL,
  STATUSY_PRAVIL,
  ZNACHENIYA_PRAVIL,
  gruppaPravil,
  posvodke,
  pravilaOtvet,
  raskhozhdenie,
  soglasovano,
} from "@/contracts/catalog-group-rules";

// Z3478 (план Астры № 131): контракт правил по группам. Согласованные правила (статус «действует» и «не реализовано») различаются
// с тем, чего ещё нет в коде, и с теми, где решения нет: различие несёт статус, и экран считает его по статусу, а не по словам.
// Тест отличает правильное от неправильного: годные данные проходят, а каждое нарушение (по одному) даёт отказ по своему полю.

const SVEZHEST = { fidy: "2026-12-31T08:00:00Z", tovary: "2026-12-31T03:00:00Z", fidy_stale_after_h: 3, tovary_stale_after_h: 26, ustarel: false };
const SNIMOK = { versiya: "2026-12-31-ab12cd3", sobran: "2026-12-31T06:00:00Z" };
const ADR = { tip: "adr", ssylka: "decisions/adr-0551-0600.md#adr-0587" };

/** Правило «действует»: согласовано, код делает то же. */
function dejstvuet(znachenie: string, vKode: string): Record<string, unknown> {
  return { znachenie, status: "deystvuet", v_kode: vKode, reshenie: ADR, s_daty: "2026-12-29" };
}
/** Правило «не реализовано»: решение есть, кода нет (v_kode null) или в коде другое. */
function neRealizovano(znachenie: string, vKode: string | null): Record<string, unknown> {
  return { znachenie, status: "ne_realizovano", v_kode: vKode, reshenie: ADR, s_daty: "2026-12-29" };
}
/** Правило «нужно решение»: значения, источника и даты нет. */
function nuzhnoReshenie(): Record<string, unknown> {
  return { znachenie: null, status: "nuzhno_reshenie", v_kode: null, reshenie: null, s_daty: null };
}

/** «Диван»: меш и покраска действуют; фактура решена, но переключателя в коде нет; размеры решены ±20 %, в коде 8 %. */
function divan(): Record<string, unknown> {
  return {
    gruppa: "myagkaya-divan",
    nazvanie: "диван",
    semejstvo: "мягкое",
    pravila: {
      mesh: dejstvuet("delat", "строится по фото товара"),
      faktura: neRealizovano("s_foto", null),
      pokraska: dejstvuet("vklyuchena", "включена"),
      razmery: neRealizovano("podtyagivat", "допуск 8 %"),
    },
  };
}
/** «Стул»: фактура не решена. */
function stul(): Record<string, unknown> {
  return {
    gruppa: "karkasnaya-stul",
    nazvanie: "стул",
    semejstvo: "каркасное",
    pravila: {
      mesh: dejstvuet("delat", "строится по фото товара"),
      faktura: nuzhnoReshenie(),
      pokraska: dejstvuet("vklyuchena", "включена"),
      razmery: neRealizovano("podtyagivat", "допуск 8 %"),
    },
  };
}
/** «Ковёр»: плоскостью; фактура и размеры не решены. */
function kovyor(): Record<string, unknown> {
  return {
    gruppa: "ploskaya-kovyor",
    nazvanie: "ковёр",
    semejstvo: "плоское",
    pravila: {
      mesh: dejstvuet("ploskostyu", "плоскость на плане"),
      faktura: nuzhnoReshenie(),
      pokraska: dejstvuet("nablyudaem", "наблюдение"),
      razmery: nuzhnoReshenie(),
    },
  };
}

/** Годный ответ: 3 группы × 4 звена = 12 правил = 6 «действует» + 3 «не реализовано» + 3 «нужно решение». */
function otvet(): Record<string, unknown> {
  return {
    svezhest: SVEZHEST,
    snimok: SNIMOK,
    gruppy: [divan(), stul(), kovyor()],
    svodka: { deystvuet: 6, ne_realizovano: 3, nuzhno_reshenie: 3 },
    raskhozhdeniya: [
      { blok: "faktura", tekst: "Фактура: решение 29.12 есть, переключателя в коде нет." },
      { blok: "razmery", tekst: "Размеры: решение ±20 %, в коде 8 %." },
    ],
  };
}

/** Копия с заменой вложенного поля по пути «pravila.faktura.status»; числа в пути — индексы массива. */
function s(obj: Record<string, unknown>, path: string, value: unknown): Record<string, unknown> {
  const copy = structuredClone(obj);
  const keys = path.split(".");
  let cur: Record<string, unknown> = copy;
  for (const k of keys.slice(0, -1)) cur = cur[k] as Record<string, unknown>;
  cur[keys[keys.length - 1]!] = value;
  return copy;
}

/** Пути полей, на которые указывают замечания разбора. */
function puti(r: { success: boolean; error?: { issues: { path: PropertyKey[] }[] } }): string[] {
  return r.success ? [] : (r.error?.issues ?? []).map((i) => i.path.join("."));
}

describe("catalog-group-rules: словарь", () => {
  it("четыре звена в порядке колонок и три статуса — других нет", () => {
    expect(BLOKI_PRAVIL).toEqual(["mesh", "faktura", "pokraska", "razmery"]);
    expect(STATUSY_PRAVIL).toEqual(["deystvuet", "ne_realizovano", "nuzhno_reshenie"]);
    expect(Object.keys(ZNACHENIYA_PRAVIL)).toEqual([...BLOKI_PRAVIL]);
  });

  it("значения звеньев не пересекаются по смыслу: «плоскостью» — меш, «библиотека» — фактура", () => {
    expect(ZNACHENIYA_PRAVIL.mesh).toContain("ploskostyu");
    expect(ZNACHENIYA_PRAVIL.faktura).toContain("biblioteka");
    expect(ZNACHENIYA_PRAVIL.faktura).not.toContain("ploskostyu");
    expect(ZNACHENIYA_PRAVIL.razmery).not.toContain("delat");
  });
});

describe("catalog-group-rules: согласованное отличается от ещё не реализованного", () => {
  it("годная группа с обоими видами правил проходит", () => {
    expect(gruppaPravil.safeParse(divan()).success).toBe(true);
    expect(gruppaPravil.safeParse(stul()).success).toBe(true);
    expect(gruppaPravil.safeParse(kovyor()).success).toBe(true);
  });

  it("расхождение с кодом — только «не реализовано»; «действует» и «нужно решение» расхождением не считаются", () => {
    expect(raskhozhdenie({ status: "ne_realizovano" })).toBe(true);
    expect(raskhozhdenie({ status: "deystvuet" })).toBe(false);
    expect(raskhozhdenie({ status: "nuzhno_reshenie" })).toBe(false);
  });

  it("согласованы и «действует», и «не реализовано»; «нужно решение» не согласовано", () => {
    expect(soglasovano({ status: "deystvuet" })).toBe(true);
    expect(soglasovano({ status: "ne_realizovano" })).toBe(true);
    expect(soglasovano({ status: "nuzhno_reshenie" })).toBe(false);
  });

  it("сводка считает по статусам: 6 действует, 3 не реализовано, 3 нужно решение", () => {
    const g = [divan(), stul(), kovyor()].map((x) => gruppaPravil.parse(x));
    expect(posvodke(g)).toEqual({ deystvuet: 6, ne_realizovano: 3, nuzhno_reshenie: 3 });
    expect(posvodke([])).toEqual({ deystvuet: 0, ne_realizovano: 0, nuzhno_reshenie: 0 });
  });

  it("«действует» обязано назвать, что именно делает код; «не реализовано» может сказать «в коде нет» (null)", () => {
    expect(puti(gruppaPravil.safeParse(s(divan(), "pravila.mesh.v_kode", null)))).toContain("pravila.mesh.v_kode");
    expect(gruppaPravil.safeParse(s(divan(), "pravila.faktura.v_kode", null)).success).toBe(true);
    expect(gruppaPravil.safeParse(s(divan(), "pravila.faktura.v_kode", "  ")).success).toBe(false);
  });

  it("«нужно решение» не несёт значения, источника и даты — иначе его не отличить от согласованного", () => {
    expect(puti(gruppaPravil.safeParse(s(stul(), "pravila.faktura.znachenie", "s_foto")))).toContain("pravila.faktura.znachenie");
    expect(puti(gruppaPravil.safeParse(s(stul(), "pravila.faktura.reshenie", ADR)))).toContain("pravila.faktura.reshenie");
    expect(puti(gruppaPravil.safeParse(s(stul(), "pravila.faktura.s_daty", "2026-12-29")))).toContain("pravila.faktura.s_daty");
  });

  it("согласованное правило без значения или без источника решения — отказ", () => {
    expect(puti(gruppaPravil.safeParse(s(divan(), "pravila.faktura.znachenie", null)))).toContain("pravila.faktura.znachenie");
    expect(puti(gruppaPravil.safeParse(s(divan(), "pravila.faktura.reshenie", null)))).toContain("pravila.faktura.reshenie");
    expect(puti(gruppaPravil.safeParse(s(divan(), "pravila.mesh.reshenie", null)))).toContain("pravila.mesh.reshenie");
  });

  it("статус и значение расходятся с типом: неизвестный статус — отказ", () => {
    expect(gruppaPravil.safeParse(s(divan(), "pravila.faktura.status", "soglasovano")).success).toBe(false);
    expect(gruppaPravil.safeParse(s(divan(), "pravila.faktura.status", "realizovano")).success).toBe(false);
  });
});

describe("catalog-group-rules: значения по звеньям", () => {
  it("значение чужого звена — отказ именно по этому звену", () => {
    expect(puti(gruppaPravil.safeParse(s(divan(), "pravila.faktura.znachenie", "delat")))).toContain("pravila.faktura.znachenie");
    expect(puti(gruppaPravil.safeParse(s(divan(), "pravila.mesh.znachenie", "s_foto")))).toContain("pravila.mesh.znachenie");
    expect(puti(gruppaPravil.safeParse(s(divan(), "pravila.razmery.znachenie", "vklyuchena")))).toContain("pravila.razmery.znachenie");
    expect(puti(gruppaPravil.safeParse(s(divan(), "pravila.pokraska.znachenie", "podtyagivat")))).toContain("pravila.pokraska.znachenie");
  });

  it("у каждого звена принимаются все его значения", () => {
    for (const b of BLOKI_PRAVIL) {
      for (const v of ZNACHENIYA_PRAVIL[b]) {
        expect(gruppaPravil.safeParse(s(divan(), `pravila.${b}`, dejstvuet(v, "код делает"))).success).toBe(true);
      }
    }
  });

  it("правил ровно четыре: звена не хватает или лишнее — отказ", () => {
    const bezRazmerov = structuredClone(divan());
    delete ((bezRazmerov.pravila as Record<string, unknown>)).razmery;
    expect(puti(gruppaPravil.safeParse(bezRazmerov))).toContain("pravila.razmery");
    expect(gruppaPravil.safeParse(s(divan(), "pravila.tsvet", dejstvuet("delat", "x"))).success).toBe(false);
  });

  it("дата правила — YYYY-MM-DD или null («Дата не записана»)", () => {
    expect(gruppaPravil.safeParse(s(divan(), "pravila.mesh.s_daty", null)).success).toBe(true);
    expect(gruppaPravil.safeParse(s(divan(), "pravila.mesh.s_daty", "29.12.2026")).success).toBe(false);
    expect(gruppaPravil.safeParse(s(divan(), "pravila.mesh.s_daty", "")).success).toBe(false);
  });

  it("id группы — как в контракте групп: латиница и дефисы; название и семейство не пустые", () => {
    expect(gruppaPravil.safeParse(s(divan(), "gruppa", "Диван")).success).toBe(false);
    expect(gruppaPravil.safeParse(s(divan(), "nazvanie", " ")).success).toBe(false);
    expect(gruppaPravil.safeParse(s(divan(), "semejstvo", "")).success).toBe(false);
  });
});

describe("catalog-group-rules: возврат по приёмке Z3478 — четыре поломки, что выжили (A, B, O, Q)", () => {
  const reshenie = (r: Record<string, unknown>) => s(divan(), "pravila.faktura.reshenie", r);

  it("A: ссылка источника решения — не пустая строка и не пробелы", () => {
    expect(puti(gruppaPravil.safeParse(reshenie({ tip: "adr", ssylka: "" })))).toContain("pravila.faktura.reshenie.ssylka");
    expect(puti(gruppaPravil.safeParse(reshenie({ tip: "adr", ssylka: "   " })))).toContain("pravila.faktura.reshenie.ssylka");
    expect(gruppaPravil.safeParse(reshenie({ tip: "adr", ssylka: "x" })).success).toBe(true);
  });

  it("B: вид источника — только из закрытого списка adr / pasport / plan / urok", () => {
    for (const tip of ["adr", "pasport", "plan", "urok"]) expect(gruppaPravil.safeParse(reshenie({ tip, ssylka: "x" })).success).toBe(true);
    for (const tip of ["blog", "", "ADR", "slack"]) {
      expect(puti(gruppaPravil.safeParse(reshenie({ tip, ssylka: "x" })))).toContain("pravila.faktura.reshenie.tip");
    }
  });

  it("O: в ответе обязана быть свежесть данных — без поля svezhest отказ именно по нему", () => {
    const bez = structuredClone(otvet());
    delete bez.svezhest;
    expect(puti(pravilaOtvet.safeParse(bez))).toContain("svezhest");
    expect(pravilaOtvet.safeParse(s(otvet(), "svezhest", null)).success).toBe(false);
  });

  it("Q: дата строго ГГГГ-ММ-ДД — с хвостом, с префиксом, с переводом строки и несуществующая не проходят", () => {
    for (const d of ["2026-12-29xyz", "x2026-12-29", "2026-12-29 ", "2026-12-29\n", "2026-12-299", "12026-12-29", "26-12-29", "2026-1-9", "2026-13-01", "2026-12-32", "2026-02-30", "2027-02-29"]) {
      expect(puti(gruppaPravil.safeParse(s(divan(), "pravila.mesh.s_daty", d)))).toContain("pravila.mesh.s_daty");
    }
    for (const d of ["2026-12-29", "2028-02-29", "2026-01-01", "2026-12-31"]) expect(gruppaPravil.safeParse(s(divan(), "pravila.mesh.s_daty", d)).success).toBe(true);
  });
});

describe("catalog-group-rules: ответ ручки", () => {
  it("годный ответ проходит", () => {
    expect(pravilaOtvet.safeParse(otvet()).success).toBe(true);
  });

  it("группа дважды — отказ по второй", () => {
    expect(puti(pravilaOtvet.safeParse(s(otvet(), "gruppy", [divan(), divan()])))).toContain("gruppy.1.gruppa");
  });

  it("сводка обязана совпасть с пересчётом по строкам: каждое из трёх чисел проверяется отдельно", () => {
    expect(puti(pravilaOtvet.safeParse(s(otvet(), "svodka", { deystvuet: 7, ne_realizovano: 3, nuzhno_reshenie: 3 })))).toContain("svodka.deystvuet");
    expect(puti(pravilaOtvet.safeParse(s(otvet(), "svodka", { deystvuet: 6, ne_realizovano: 4, nuzhno_reshenie: 3 })))).toContain("svodka.ne_realizovano");
    expect(puti(pravilaOtvet.safeParse(s(otvet(), "svodka", { deystvuet: 6, ne_realizovano: 3, nuzhno_reshenie: 2 })))).toContain("svodka.nuzhno_reshenie");
  });

  it("расхождение словами: по звену без «не реализовано» его нет, а при «не реализовано» оно обязано быть", () => {
    expect(puti(pravilaOtvet.safeParse(s(otvet(), "raskhozhdeniya", [{ blok: "mesh", tekst: "что-то не так" }])))).toContain("raskhozhdeniya.0.blok");
    expect(puti(pravilaOtvet.safeParse(s(otvet(), "raskhozhdeniya", [{ blok: "faktura", tekst: "Фактура: решение есть, кода нет." }])))).toContain("raskhozhdeniya");
    const dvazhdy = [
      { blok: "faktura", tekst: "первое" },
      { blok: "faktura", tekst: "второе" },
      { blok: "razmery", tekst: "размеры" },
    ];
    expect(puti(pravilaOtvet.safeParse(s(otvet(), "raskhozhdeniya", dvazhdy)))).toContain("raskhozhdeniya.1.blok");
    expect(pravilaOtvet.safeParse(s(otvet(), "raskhozhdeniya", [{ blok: "faktura", tekst: " " }, { blok: "razmery", tekst: "x" }])).success).toBe(false);
  });

  it("без расхождений список пуст и ответ годен; пустой каталог — нули", () => {
    const chistyj = { svezhest: SVEZHEST, snimok: SNIMOK, gruppy: [kovyor()].map((g) => s(s(g, "pravila.faktura", dejstvuet("biblioteka", "из библиотеки")), "pravila.razmery", dejstvuet("ne_trogat", "не трогаем"))), svodka: { deystvuet: 4, ne_realizovano: 0, nuzhno_reshenie: 0 }, raskhozhdeniya: [] };
    expect(pravilaOtvet.safeParse(chistyj).success).toBe(true);
    const pustoj = { svezhest: SVEZHEST, snimok: SNIMOK, gruppy: [], svodka: { deystvuet: 0, ne_realizovano: 0, nuzhno_reshenie: 0 }, raskhozhdeniya: [] };
    expect(pravilaOtvet.safeParse(pustoj).success).toBe(true);
  });

  it("снимок версионирован: пустая версия — отказ; отсутствие сводки — отказ", () => {
    expect(pravilaOtvet.safeParse(s(otvet(), "snimok", { versiya: "", sobran: null })).success).toBe(false);
    const bezSvodki = structuredClone(otvet());
    delete bezSvodki.svodka;
    expect(pravilaOtvet.safeParse(bezSvodki).success).toBe(false);
  });
});
