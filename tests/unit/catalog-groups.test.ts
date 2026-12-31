import { describe, expect, it } from "vitest";
import {
  KLASSY_GRUPP,
  PRIMEROV_TOVAROV,
  gruppaKarta,
  gruppaOtvet,
  gruppaStroka,
  gruppyOtvet,
  idGruppy,
  klassGruppy,
} from "@/contracts/catalog-groups";

// Z3043 (план Астры № 130): контракт группы товаров описывает класс, источники, товары, состояние модели и правила.
// Тест отличает правильное от неправильного: годная группа проходит, а каждое нарушение контракта (по одному) даёт отказ именно по своему полю.

const SVEZHEST = { fidy: "2026-12-31T08:00:00Z", tovary: "2026-12-31T03:00:00Z", fidy_stale_after_h: 3, tovary_stale_after_h: 26, ustarel: false };
const SNIMOK = { versiya: "2026-12-31-ab12cd3", sobran: "2026-12-31T06:00:00Z" };

/** Годная группа «мягкая»: 10 товаров = 4 + 3 + 2 + 1; принято 2 из «модель есть» (4). */
function gruppa(): Record<string, unknown> {
  return {
    id: "myagkaya-pufy",
    nazvanie: "Пуфы и банкетки",
    klass: "myagkaya",
    prichina_spornogo: null,
    istochniki: [
      { tip: "podkategoriya", znachenie: "Пуфы", magazin: null, tovarov: 8 },
      { tip: "slovo_v_nazvanii", znachenie: "банкетка", magazin: 900001, tovarov: 3 },
    ],
    tovarov: 10,
    model: {
      sostoyaniya: { model_est: 4, goden: 3, ne_goden: 2, ne_nuzhna: 1 },
      prinyato: 2,
      proverka: { ozhidaet: 1, proveren: 2, brak: 1, ne_brak: 0, zamena: 0 },
      proshli_vse_etapy: 3,
    },
    pravila: [{ id: "ADR-0587", nazvanie: "Мягкая: ткань с фото, вес ≤ +30 %", istochnik: { tip: "adr", ssylka: "decisions/adr-0551-0600.md#adr-0587" } }],
  };
}

function karta(): Record<string, unknown> {
  return {
    ...gruppa(),
    magaziny: [
      { id: 900001, domain: "hoff.ru", tovarov: 6 },
      { id: 900002, domain: "divan.ru", tovarov: 4 },
    ],
    primery: [{ id: "900001_70005", magazin: 900001, nazvanie: "Пуф Мори", sostoyanie: "model_est", itog: "proveren" }],
  };
}

/** Копия с заменой вложенного поля по пути «model.prinyato». */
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

describe("catalog-groups: класс", () => {
  it("три класса материала и «спорный» — четыре значения, других нет", () => {
    expect(KLASSY_GRUPP).toEqual(["korpusnaya", "derevo", "myagkaya"]);
    for (const k of [...KLASSY_GRUPP, "spornyj"]) expect(klassGruppy.safeParse(k).success).toBe(true);
    expect(klassGruppy.safeParse("tkan").success).toBe(false);
    expect(klassGruppy.safeParse("").success).toBe(false);
  });

  it("спорная группа обязана назвать причину, а чёткая — не имеет права её нести", () => {
    const sporn = { ...gruppa(), klass: "spornyj", prichina_spornogo: null };
    expect(puti(gruppaStroka.safeParse(sporn))).toContain("prichina_spornogo");
    expect(gruppaStroka.safeParse({ ...sporn, prichina_spornogo: "подкатегория пустая, в названии нет слов класса" }).success).toBe(true);
    expect(puti(gruppaStroka.safeParse(s(gruppa(), "prichina_spornogo", "лишняя причина")))).toContain("prichina_spornogo");
  });
});

describe("catalog-groups: источники", () => {
  it("годная группа проходит и как строка списка, и как карточка", () => {
    expect(gruppaStroka.safeParse(gruppa()).success).toBe(true);
    expect(gruppaKarta.safeParse(karta()).success).toBe(true);
  });

  it("группа без источников не существует", () => {
    expect(puti(gruppaStroka.safeParse(s(gruppa(), "istochniki", [])))).toContain("istochniki");
  });

  it("тип источника — только категория, подкатегория или слово в названии (не форма модели)", () => {
    const bad = s(gruppa(), "istochniki", [{ tip: "forma_modeli", znachenie: "круглая", magazin: null, tovarov: 1 }]);
    expect(gruppaStroka.safeParse(bad).success).toBe(false);
  });

  it("пустое значение источника не допускается, «нет счётчика» — null, а не 0", () => {
    expect(gruppaStroka.safeParse(s(gruppa(), "istochniki", [{ tip: "kategoriya", znachenie: "  ", magazin: null, tovarov: 1 }])).success).toBe(false);
    expect(gruppaStroka.safeParse(s(gruppa(), "istochniki", [{ tip: "kategoriya", znachenie: "Пуфы", magazin: null, tovarov: null }])).success).toBe(true);
    expect(gruppaStroka.safeParse(s(gruppa(), "istochniki", [{ tip: "kategoriya", znachenie: "Пуфы", magazin: null, tovarov: -1 }])).success).toBe(false);
  });
});

describe("catalog-groups: mid магазина — целое число везде", () => {
  it("в источнике группы дробный mid — отказ; целый и null (правило для всех магазинов) — годны", () => {
    const istochnik = (magazin: unknown) => s(gruppa(), "istochniki", [{ tip: "kategoriya", znachenie: "Пуфы", magazin, tovarov: 10 }]);
    expect(gruppaStroka.safeParse(istochnik(900001)).success).toBe(true);
    expect(gruppaStroka.safeParse(istochnik(null)).success).toBe(true);
    const r = gruppaStroka.safeParse(istochnik(900001.5));
    expect(r.success).toBe(false);
    expect(puti(r)).toEqual(["istochniki.0.magazin"]);
  });

  it("в примерах товаров и в счётчиках по магазинам дробный mid — тоже отказ", () => {
    const one = { id: "900001_70005", magazin: 900001, nazvanie: "Пуф", sostoyanie: "model_est", itog: null };
    expect(gruppaKarta.safeParse(s(karta(), "primery", [{ ...one, magazin: 900001.5 }])).success).toBe(false);
    expect(gruppaKarta.safeParse(s(karta(), "magaziny", [{ id: 900001.5, domain: "hoff.ru", tovarov: 6 }, { id: 900002, domain: "divan.ru", tovarov: 4 }])).success).toBe(false);
  });
});

describe("catalog-groups: товары", () => {
  it("число товаров равно сумме четырёх состояний модели", () => {
    expect(puti(gruppaStroka.safeParse(s(gruppa(), "tovarov", 11)))).toContain("model.sostoyaniya");
    expect(puti(gruppaStroka.safeParse(s(gruppa(), "tovarov", 9)))).toContain("model.sostoyaniya");
  });

  it("сумма по магазинам в карточке обязана совпасть с числом товаров", () => {
    const k = s(karta(), "magaziny", [{ id: 900001, domain: "hoff.ru", tovarov: 6 }]);
    expect(puti(gruppaKarta.safeParse(k))).toContain("magaziny");
  });

  it("примеров товаров не больше предела, id товара — «mid_id»", () => {
    const one = { id: "900001_70005", magazin: 900001, nazvanie: "Пуф", sostoyanie: "model_est", itog: null };
    // Предел назван числом из задания («до 20»), а не берётся из самой константы: иначе сдвиг константы тест не заметит.
    expect(PRIMEROV_TOVAROV).toBe(20);
    expect(gruppaKarta.safeParse(s(karta(), "primery", Array.from({ length: 20 }, () => one))).success).toBe(true);
    expect(gruppaKarta.safeParse(s(karta(), "primery", Array.from({ length: 21 }, () => one))).success).toBe(false);
    expect(gruppaKarta.safeParse(s(karta(), "primery", [{ ...one, id: "70005" }])).success).toBe(false);
  });

  it("id группы — латиница с дефисами, без пробелов и заглавных", () => {
    for (const ok of ["myagkaya-pufy", "derevo", "a1"]) expect(idGruppy.safeParse(ok).success).toBe(true);
    for (const bad of ["", "Myagkaya", "мягкая", "a b", "-a", "a--b", "a_b"]) expect(idGruppy.safeParse(bad).success).toBe(false);
  });
});

describe("catalog-groups: состояние модели", () => {
  it("принятых моделей не больше, чем «модель есть»", () => {
    // итог проверки отключён (null), чтобы сработала только эта проверка, а не сверка «принято = проверен»
    const bad = s(s(gruppa(), "model.proverka", null), "model.prinyato", 5);
    expect(puti(gruppaStroka.safeParse(bad))).toContain("model.prinyato");
    expect(gruppaStroka.safeParse(s(s(gruppa(), "model.proverka", null), "model.prinyato", 4)).success).toBe(true);
  });

  it("«принято» совпадает с итогом «проверен»; расхождение — отказ", () => {
    expect(puti(gruppaStroka.safeParse(s(gruppa(), "model.prinyato", 1)))).toContain("model.prinyato");
  });

  it("итогов проверки не больше, чем моделей", () => {
    const bad = s(gruppa(), "model.proverka", { ozhidaet: 3, proveren: 2, brak: 0, ne_brak: 0, zamena: 0 });
    expect(puti(gruppaStroka.safeParse(bad))).toContain("model.proverka");
  });

  it("хранилище приёмки молчит → null, а не нули: «нет данных» отличается от «0 принято»", () => {
    const molchit = s(s(gruppa(), "model.prinyato", null), "model.proverka", null);
    expect(gruppaStroka.safeParse(molchit).success).toBe(true);
    const nuli = s(s(gruppa(), "model.prinyato", 0), "model.proverka", { ozhidaet: 0, proveren: 0, brak: 0, ne_brak: 0, zamena: 0 });
    const r = gruppaStroka.safeParse(nuli);
    expect(r.success).toBe(true);
    expect(r.success && r.data.model.prinyato).toBe(0);
    expect(gruppaStroka.safeParse(s(gruppa(), "model.prinyato", undefined)).success).toBe(false);
  });

  it("долю «прошли все этапы» не выдают за слово владельца и не допускают больше моделей", () => {
    expect(puti(gruppaStroka.safeParse(s(gruppa(), "model.proshli_vse_etapy", 5)))).toContain("model.proshli_vse_etapy");
    expect(gruppaStroka.safeParse(s(gruppa(), "model.proshli_vse_etapy", null)).success).toBe(true);
  });

  it("состояния — только четыре известных (пятого нет, четвёртого не пропустить)", () => {
    expect(gruppaStroka.safeParse(s(gruppa(), "model.sostoyaniya", { model_est: 4, goden: 3, ne_goden: 2 })).success).toBe(false);
  });

  it("отрицательных счётчиков состояний нет: красным остаётся только минус, а не другие проверки (Z3224)", () => {
    // Всё остальное в группе годно: сумма = товаров, «принято», «проверка», «прошли этапы» отключены (null) — других причин отказа нет.
    const bezDrugih = (sostoyaniya: unknown) => s(s(s(s(gruppa(), "model.prinyato", null), "model.proverka", null), "model.proshli_vse_etapy", null), "model.sostoyaniya", sostoyaniya);
    // Опора: без минуса та же форма проходит.
    expect(gruppaStroka.safeParse(bezDrugih({ model_est: 4, goden: 3, ne_goden: 2, ne_nuzhna: 1 })).success).toBe(true);
    const ZNACHENIYA: Record<string, { model_est: number; goden: number; ne_goden: number; ne_nuzhna: number }> = {
      // сумма везде 10 = tovarov: сумма не виновата
      model_est: { model_est: -1, goden: 8, ne_goden: 2, ne_nuzhna: 1 },
      goden: { model_est: 4, goden: -1, ne_goden: 6, ne_nuzhna: 1 },
      ne_goden: { model_est: 4, goden: 3, ne_goden: -2, ne_nuzhna: 5 },
      ne_nuzhna: { model_est: 4, goden: 3, ne_goden: 4, ne_nuzhna: -1 },
    };
    for (const [pole, sost] of Object.entries(ZNACHENIYA)) {
      const r = gruppaStroka.safeParse(bezDrugih(sost));
      expect(r.success, pole).toBe(false);
      expect(puti(r), pole).toEqual([`model.sostoyaniya.${pole}`]); // отказ только по минусу этого поля
    }
    // То же в карточке (общая часть) и ответе ручки.
    expect(gruppaKarta.safeParse({ ...karta(), ...bezDrugih(ZNACHENIYA.model_est!) }).success).toBe(false);
    // Дробное число тоже не счётчик.
    expect(gruppaStroka.safeParse(bezDrugih({ model_est: 4.5, goden: 2.5, ne_goden: 2, ne_nuzhna: 1 })).success).toBe(false);
  });

  it("счётчик 0 допустим: группа целиком «не нужна» — это не ошибка", () => {
    const nuli = s(s(s(s(gruppa(), "model.prinyato", null), "model.proverka", null), "model.proshli_vse_etapy", null), "model.sostoyaniya", { model_est: 0, goden: 0, ne_goden: 0, ne_nuzhna: 10 });
    expect(gruppaStroka.safeParse(nuli).success).toBe(true);
  });
});

describe("catalog-groups: правила", () => {
  it("правило — номер, название и источник; пустого номера нет", () => {
    expect(gruppaStroka.safeParse(s(gruppa(), "pravila", [{ id: "", nazvanie: "x", istochnik: { tip: "adr", ssylka: "y" } }])).success).toBe(false);
    expect(gruppaStroka.safeParse(s(gruppa(), "pravila", [{ id: "P-034", nazvanie: "x", istochnik: { tip: "mnenie", ssylka: "y" } }])).success).toBe(false);
  });

  it("одно правило дважды не указывают; «правил нет» — допустимый пустой список", () => {
    const p = (gruppa().pravila as unknown[])[0];
    expect(puti(gruppaStroka.safeParse(s(gruppa(), "pravila", [p, p])))).toContain("pravila.1.id");
    expect(gruppaStroka.safeParse(s(gruppa(), "pravila", [])).success).toBe(true);
  });

  it("статуса правила в контракте группы нет — его описывает контракт правил (131)", () => {
    const r = gruppaStroka.safeParse(s(gruppa(), "pravila", [{ id: "P-034", nazvanie: "x", istochnik: { tip: "pasport", ssylka: "y" }, status: "soglasovano" }]));
    expect(r.success && Object.keys((r.data.pravila[0] ?? {}) as object)).not.toContain("status");
  });
});

describe("catalog-groups: ответы ручек", () => {
  it("список: группа дважды — отказ; товары вне групп считаются числом", () => {
    const ok = { svezhest: SVEZHEST, snimok: SNIMOK, bez_gruppy: 12, gruppy: [gruppa()] };
    expect(gruppyOtvet.safeParse(ok).success).toBe(true);
    expect(puti(gruppyOtvet.safeParse({ ...ok, gruppy: [gruppa(), gruppa()] }))).toContain("gruppy.1.id");
    expect(gruppyOtvet.safeParse({ ...ok, bez_gruppy: -1 }).success).toBe(false);
    expect(gruppyOtvet.safeParse({ svezhest: SVEZHEST, snimok: SNIMOK, gruppy: [] }).success).toBe(false);
  });

  it("снимок версионирован: пустая версия — отказ, неизвестное время сборки — null", () => {
    const ok = { svezhest: SVEZHEST, snimok: SNIMOK, gruppa: karta() };
    expect(gruppaOtvet.safeParse(ok).success).toBe(true);
    expect(gruppaOtvet.safeParse({ ...ok, snimok: { versiya: "", sobran: null } }).success).toBe(false);
    expect(gruppaOtvet.safeParse({ ...ok, snimok: { versiya: "v1", sobran: null } }).success).toBe(true);
  });
});
