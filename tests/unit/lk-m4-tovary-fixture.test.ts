import { describe, expect, it } from "vitest";
import { STADII } from "@/contracts/magaziny";
import { buildMagaziny, filtrTovarov, mapKarta, mapMagazin, mapTovar, svezhestOf } from "@/lib/admin/magaziny/view";
import { NAL_LABEL, SOST_LABEL, noteOf, num, rangeText, rub } from "@/components/admin/magaziny/model";
import {
  FILTR_NALICHIE_EST, MID, PODPIS_PROVERKI, POISK_BEZ_REZULTATA, POISK_PO_ARTIKULU, SHOP, TOVARY_MODEL_IDS, TOVARY_NOW, TOVARY_ROWS, TOVARY_SDELANO, TOVARY_VID, ZAPISI, tochkiMaketa,
} from "./fixtures/lk/m4/tovary";

// Данные состояния «tovary» экрана M4 (Z3091, задача плана Астры №154, тип А): из известных входных данных настоящий код (`view.ts`, `model.ts`) даёт вид, который написан в макете.
// Без базы и сети. Ожидаемые строки в фикстуре — буквальные (из макета), не собранные тем же кодом, поэтому тест ловит и поломку кода, и поломку данных.

const plain = (s: string): string => s.replace(/\u00a0/g, " ");
const STROKI = TOVARY_VID.tablica.stroki;

describe("M4 · tovary: шапка магазина и счётчики", () => {
  const m = mapMagazin(SHOP);

  it("счётчики макета = цифры снимка; «В наличии» при нуле и активных > 0 — «нет данных», не 0", () => {
    const got = [
      ["Товаров", plain(num(m.tovarov)), undefined],
      ["Активных", plain(num(m.aktivnyh)), undefined],
      ["В наличии", m.v_nalichii === null ? "—" : plain(num(m.v_nalichii)), m.v_nalichii === null ? "нет данных" : undefined],
      ["Модель есть", plain(num(m.model_est)), m.model_prinyato === null ? undefined : `принято ${m.model_prinyato}`],
      ["Годен", plain(num(m.sostoyaniya.goden)), undefined],
      ["Не годен", plain(num(m.sostoyaniya.ne_goden)), undefined],
      ["Не нужна", plain(num(m.sostoyaniya.ne_nuzhna)), undefined],
    ] as const;
    expect(TOVARY_VID.schetchiki.map((c) => [c.podpis, c.znachenie, "primechanie" in c ? c.primechanie : undefined])).toEqual(got.map((x) => [...x]));
    expect(m.v_nalichii).toBeNull();
  });

  it("четыре состояния дают ровно «Товаров» (сумма сходится), вкладки: Товары = всего, Фиды = число фидов", () => {
    const s = SHOP.sostoyaniya;
    expect(s.model_est + s.goden_net_modeli + s.ne_goden + s.ne_nuzhna).toBe(SHOP.tovarov);
    expect(TOVARY_VID.vkladki).toEqual([{ nazvanie: "Товары", chislo: plain(num(SHOP.tovarov)), aktivna: true }, { nazvanie: "Фиды", chislo: String(SHOP.fidov), aktivna: false }]);
    expect(TOVARY_VID.derevo.vse.chislo).toBe(plain(num(SHOP.tovarov)));
  });

  it("статус и подпись шапки: карантин, фид принят не полностью, ссылка на сайт магазина", () => {
    expect(m.status).toBe(TOVARY_VID.shapka.status);
    expect(m.domain).toBe(TOVARY_VID.shapka.zagolovok);
    expect(m.ssylka_sait).toBe("https://hoff.ru");
    expect(m.vtoroj_fid_ne_podklyuchen).toBe(false);
    // карантин попадает в «Требуют внимания» списка магазинов
    expect(buildMagaziny({ sdelano: TOVARY_SDELANO.fidy, raspisanie: null, fajly_fidov: [], stili_porog: 0.5, magaziny: [SHOP], fidy: {} }, TOVARY_NOW).itogo.trebuyut_vnimaniya).toBe(1);
  });

  it("«Данные на 30.12 06:00» — время файла товаров; снимок свежий в 10:00 и устаревает, когда файлу товаров больше 26 часов", () => {
    const sv = svezhestOf(TOVARY_SDELANO.fidy, TOVARY_SDELANO.tovary, TOVARY_NOW);
    expect(sv.ustarel).toBe(false);
    const d = new Date(sv.tovary!);
    const p = (n: number) => String(n).padStart(2, "0");
    expect(`Данные на ${p(d.getUTCDate())}.${p(d.getUTCMonth() + 1)} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())}`).toBe(TOVARY_VID.shapka.svezhest);
    expect(svezhestOf("2026-12-31T09:00:00Z", TOVARY_SDELANO.tovary, Date.parse("2026-12-31T10:00:00Z")).ustarel).toBe(true);   // товарам 28 ч
    expect(svezhestOf("2026-12-30T09:00:00Z", TOVARY_SDELANO.tovary, Date.parse("2026-12-30T13:00:00Z")).ustarel).toBe(true);    // фидам 4 ч
  });
});

describe("M4 · tovary: таблица из пяти строк", () => {
  const tovary = TOVARY_ROWS.map((t) => mapTovar(t, TOVARY_NOW, ZAPISI));

  it("пять строк, порядок как в снимке, у каждой свой id; в заголовках — четыре колонки макета", () => {
    expect(tovary.map((t) => t.id)).toEqual([...TOVARY_MODEL_IDS]);
    expect(new Set(TOVARY_MODEL_IDS).size).toBe(5);
    expect(STROKI.map((s) => s.model_id)).toEqual([...TOVARY_MODEL_IDS]);
    expect(TOVARY_VID.tablica.zagolovki).toEqual(["Товар", "Наличие", "Путь в 3D", "3D и проверка"]);
  });

  for (let i = 0; i < 5; i++) {
    const exp = STROKI[i]!;
    it(`строка ${i + 1}: ${exp.nazvanie} — название, артикул и цена, наличие, значки, заглушки, состояние, подпись и проверка как в макете`, () => {
      const t = tovary[i]!;
      const src = TOVARY_ROWS[i]!;
      expect(t.nazvanie).toBe(exp.nazvanie);
      expect(plain([t.artikul, rub(t.cena)].filter(Boolean).join(" · "))).toBe(exp.podpis);
      expect(NAL_LABEL[t.nalichie]).toBe(exp.nalichie);
      expect(tochkiMaketa(t)).toEqual([...exp.tochki]);
      expect(t.preview !== null).toBe(exp.foto);
      expect(mapKarta(src, "hoff.ru", TOVARY_NOW, undefined, ZAPISI).ssylka_3d !== null).toBe(exp.model3d);
      expect(SOST_LABEL[t.sostoyanie]).toBe(exp.sostoyanie);
      expect(noteOf(t)).toBe(exp.podpisPod3d);
      expect(t.status_proverki === null ? null : PODPIS_PROVERKI[t.status_proverki]).toBe(exp.proverka);
    });
  }

  it("пять стадий у каждого товара по порядку выбор → загрузка → габариты → стили → модель; причина стадии совпадает с подписью", () => {
    for (const t of tovary) expect(t.put3d.map((s) => s.stadiya)).toEqual([...STADII]);
    expect(tovary[3]!.put3d[3]).toMatchObject({ status: "ne_doshel", tekst: "ждёт стилей" });
    expect(tovary[4]!.put3d[2]).toMatchObject({ status: "net", tekst: "нет габаритов" });
  });

  it("замечание — только у «Модель есть» (вместо причины), причина — только у остальных; то, что снимок называет причиной у «Модель есть», уходит в замечание", () => {
    for (const t of tovary) {
      if (t.sostoyanie === "model_est") expect(t.prichina).toBeNull();
      else expect(t.zamechanie).toBeNull();
    }
    const s = mapTovar({ ...TOVARY_ROWS[2]!, prichina: "ждёт оценки фото" }, TOVARY_NOW, ZAPISI);
    expect(s).toMatchObject({ prichina: null, zamechanie: "ждёт оценки фото" });
    expect(noteOf(s)).toBe("ждёт оценки фото");
    expect(mapTovar({ ...TOVARY_ROWS[3]!, zamechanie: "" }, TOVARY_NOW, ZAPISI)).toMatchObject({ prichina: "ждёт стилей", zamechanie: null });
  });

  it("проверка владельца: у Нордика «Проверен», у Мелоди «Ожидает переделки», у Виндзора записи нет — «Ожидает проверки»; без хранилища — не известно (null)", () => {
    expect(tovary.map((t) => t.status_proverki)).toEqual(["proveren", "ozhidaet_peredelki", "ozhidaet_proverki", null, null]);
    expect(TOVARY_ROWS.map((t) => mapTovar(t, TOVARY_NOW, null).status_proverki)).toEqual([null, null, null, null, null]);
  });

  it("постраничность макета: «1–20 из 410», кнопка «Назад» недоступна; пусто — «0»", () => {
    expect(plain(rangeText(1, 20, 20, 410))).toBe(TOVARY_VID.straniczy.tekst);
    expect(TOVARY_VID.straniczy.nazadNedostupna).toBe(true);
    expect(rangeText(1, 20, 0, 0)).toBe("0");
  });
});

describe("M4 · tovary: фильтры, дерево, пустое", () => {
  it("поиск по названию и по артикулу без учёта регистра; «Наличие: есть» оставляет три строки; фид этого магазина подходит, чужой — нет", () => {
    expect(filtrTovarov([...TOVARY_ROWS], MID, POISK_PO_ARTIKULU).map((t) => t.model_id)).toEqual(POISK_PO_ARTIKULU.ozhidaemo);
    expect(filtrTovarov([...TOVARY_ROWS], MID, { q: "ВИНДЗОР" }).map((t) => t.eid)).toEqual(["0118"]);
    expect(filtrTovarov([...TOVARY_ROWS], MID, FILTR_NALICHIE_EST).map((t) => t.model_id)).toEqual(FILTR_NALICHIE_EST.ozhidaemo);
    expect(filtrTovarov([...TOVARY_ROWS], MID, { fid: `${MID}-1` })).toHaveLength(5);
    expect(filtrTovarov([...TOVARY_ROWS], MID, { fid: "1-1" })).toHaveLength(0);
    expect(filtrTovarov([...TOVARY_ROWS], MID, { sostoyanie: "model_est" })).toHaveLength(3);
  });

  it("пусто: поиск без совпадений — ноль строк и «0» вместо диапазона", () => {
    const r = filtrTovarov([...TOVARY_ROWS], MID, POISK_BEZ_REZULTATA);
    expect(r).toEqual([]);
    expect(rangeText(1, 20, r.length, r.length)).toBe("0");
  });

  it("дерево категорий: «Угловые» выбрана и раскрыта в «Диваны»; число родителя = сумма детей; в чипах та же категория", () => {
    const d = TOVARY_VID.derevo.uzly[0]!;
    expect(d.raskryt).toBe(true);
    expect(d.deti.filter((c) => "tekushchij" in c).map((c) => c.nazvanie)).toEqual(["Угловые"]);
    expect(d.deti.reduce((a, c) => a + Number(plain(c.chislo).replace(/\s/g, "")), 0)).toBe(Number(d.chislo.replace(/\s/g, "")));
    expect(TOVARY_VID.filtry.chipy[0]).toBe("Категория: Диваны › Угловые ×");
    expect(TOVARY_VID.straniczy.tekst.endsWith(`из ${d.deti[1]!.chislo}`)).toBe(true);
  });

  it("данные условные и безопасные: адреса только .example, отметивший — «тест-…», в подписях экрана нет слов «ключ» и «агент»", () => {
    for (const t of TOVARY_ROWS) {
      if (t.foto) expect(new URL(t.foto).hostname.endsWith(".example")).toBe(true);
      expect(new URL(t.ssylka!).hostname.endsWith(".example")).toBe(true);
    }
    for (const z of ZAPISI.values()) expect(z.kto.startsWith("тест-")).toBe(true);
    const texts = JSON.stringify(TOVARY_VID).toLocaleLowerCase("ru");
    expect(texts).not.toMatch(/ключ|агент/);
  });
});
