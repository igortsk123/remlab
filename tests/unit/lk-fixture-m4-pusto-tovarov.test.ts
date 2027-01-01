import { describe, expect, it } from "vitest";
import { PUSTO_TOVAROV_VHOD, chislo, pustoTovarov, type PustoTovarovVhod } from "./fixtures/lk/m4/pusto-tovarov";

// Z3105 (план Астры №175, тип А): данные состояния «pusto-tovarov» экрана «Магазин» (M4). Что держим: (1) видимый текст вида — ровно строки состояния из `izvlecheno.json` (ключ m4),
// (2) числа собираются из входных данных и согласованы между собой, (3) вид предсказуем: те же входные → тот же вид, входные не меняются; другие входные → другой, заранее известный вид,
// (4) противоречивые входные и НЕ пустая категория — ошибка, а не «тоже пусто», (5) в данных нет настоящих людей, адресов и ключей.

/** Строки 26–69 состояния `pusto-tovarov` из `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ m4): текст экрана без левого меню; служебные строки макета («Макет · данные условные», «Меню»,
 *  подсказки «?») сюда не входят — это не экран. Числа в извлечении нет, они проверяются ниже. */
const IZVLECHENO: string[] = [
  "‹ Магазины", "hoff.ru", "Карантин", "фид принят не полностью", "Сайт ↗", "Данные на 30.12 06:00",
  "Товаров", "Активных", "В наличии", "нет данных", "Модель есть", "принято 12", "Годен", "Не годен", "Не нужна",
  "Товары", "Фиды",
  "Категории", "Все товары", "Диваны", "Кресла", "Кресла-кровати", "Кресла-качалки", "Столы", "Стулья", "Кровати", "Шкафы", "Без категории",
  "⌕ Название или артикул", "Фид: все", "Наличие: все", "Проверка: все", "Все", "Модель есть", "Годен", "Не годен", "Не нужна",
  "Категория: Кресла › Кресла-качалки ×", "Наличие: есть ×", "Сбросить всё", "Путь в 3D: ✓ пройдено · ! замечание · · ещё нет",
  "Ничего не найдено", "В этой категории товаров нет", "Сбросить фильтры",
];

const копия = (): PustoTovarovVhod => structuredClone(PUSTO_TOVAROV_VHOD);
const глубокоЗамороженный = <T,>(x: T): T => {
  if (x && typeof x === "object") { for (const v of Object.values(x)) глубокоЗамороженный(v); Object.freeze(x); }
  return x;
};

describe("Z3105 · состояние pusto-tovarov экрана «Магазин»: данные и ожидаемый вид", () => {
  it("видимый текст — ровно строки состояния из izvlecheno.json, в том же порядке", () => {
    expect(IZVLECHENO).toHaveLength(44);
    expect(pustoTovarov().tekst).toEqual(IZVLECHENO);
  });

  it("числа собираются из входных: счётчики, вкладки, дерево категорий", () => {
    const v = pustoTovarov();
    expect(v.schetchiki.map((c) => [c.podpis, c.znachenie, c.primechanie])).toEqual([
      ["Товаров", "23 009", undefined], ["Активных", "16 774", undefined], ["В наличии", "—", "нет данных"], ["Модель есть", "740", "принято 12"],
      ["Годен", "6 205", undefined], ["Не годен", "9 829", undefined], ["Не нужна", "6 235", undefined],
    ]);
    expect(v.vkladki).toEqual([{ podpis: "Товары", chislo: "23 009", aktivna: true }, { podpis: "Фиды", chislo: "2", aktivna: false }]);
    expect(v.derevo.stroki.map((r) => `${r.uroven}|${r.nazvanie}|${r.tovarov}`)).toEqual([
      "0|Все товары|23009", "0|Диваны|1240", "0|Кресла|980", "1|Кресла-кровати|120", "1|Кресла-качалки|0", "0|Столы|3120", "0|Стулья|2760", "0|Кровати|1310", "0|Шкафы|2940", "0|Без категории|10659",
    ]);
  });

  it("дерево: раскрыта только группа выбранной категории, выбранная — «Кресла-качалки» с нулём; кнопка категории на телефоне — тот же путь", () => {
    const v = pustoTovarov();
    expect(v.derevo.stroki.filter((r) => r.otkryta).map((r) => r.nazvanie)).toEqual(["Кресла"]);
    expect(v.derevo.stroki.filter((r) => r.tekushchaya).map((r) => [r.nazvanie, r.tovarov])).toEqual([["Кресла-качалки", 0]]);
    expect(v.filtry.knopka_kategorii_na_telefone).toBe("Категория: Кресла › Кресла-качалки");
    expect(v.filtry.chipy).toEqual(["Категория: Кресла › Кресла-качалки ×", "Наличие: есть ×"]);
    expect(v.pusto).toEqual({ zagolovok: "Ничего не найдено", tekst: "В этой категории товаров нет", knopka: "Сбросить фильтры" });
  });

  it("числа входных согласованы: 740 + 6 205 + 9 829 + 6 235 = 23 009, сумма групп = 23 009", () => {
    const s = PUSTO_TOVAROV_VHOD.schetchiki;
    expect(s.model_est + s.goden + s.ne_goden + s.ne_nuzhna).toBe(s.tovarov);
    expect(PUSTO_TOVAROV_VHOD.derevo.reduce((a, g) => a + g.tovarov, 0)).toBe(s.tovarov);
  });

  it("предсказуемость: те же входные дают тот же вид; входные не меняются", () => {
    const vhod = глубокоЗамороженный(копия());   // запись во входные упала бы здесь
    expect(pustoTovarov(vhod)).toEqual(pustoTovarov(vhod));
    expect(pustoTovarov(vhod)).toEqual(pustoTovarov());
    expect(vhod).toEqual(PUSTO_TOVAROV_VHOD);
  });

  it("другие входные — другой, заранее известный вид: пустая подкатегория «Диваны › Угловые» при фильтре «Наличие: нет»", () => {
    const vhod = копия();
    vhod.derevo[0]!.podkategorii[1]!.tovarov = 0;      // «Угловые» 410 → 0
    vhod.vybrana = { gruppa: "Диваны", podkategoriya: "Угловые" };
    vhod.nalichie = "нет";
    const v = pustoTovarov(vhod);
    expect(v.filtry.chipy).toEqual(["Категория: Диваны › Угловые ×", "Наличие: нет ×"]);
    expect(v.derevo.stroki.filter((r) => r.otkryta).map((r) => r.nazvanie)).toEqual(["Диваны"]);
    expect(v.derevo.stroki.filter((r) => r.tekushchaya).map((r) => r.nazvanie)).toEqual(["Угловые"]);
    expect(v.derevo.stroki.map((r) => r.nazvanie)).toEqual(["Все товары", "Диваны", "Прямые", "Угловые", "Диван-кровати", "Кресла", "Столы", "Стулья", "Кровати", "Шкафы", "Без категории"]);
    expect(v.tekst).toContain("Категория: Диваны › Угловые ×");
    expect(v.tekst).toContain("Наличие: нет ×");
    expect(v.tekst).not.toContain("Категория: Кресла › Кресла-качалки ×");
  });

  it("выбрана группа целиком (без подкатегории) и она пуста — вид строится, группа «текущая»", () => {
    const vhod = копия();
    vhod.derevo[4] = { nazvanie: "Кровати", tovarov: 0, podkategorii: [] };
    vhod.derevo[6] = { nazvanie: "Без категории", tovarov: 10659 + 1310, podkategorii: [] };   // сумма групп сохранена
    vhod.vybrana = { gruppa: "Кровати", podkategoriya: "" };
    const v = pustoTovarov(vhod);
    expect(v.filtry.chipy[0]).toBe("Категория: Кровати ×");
    expect(v.derevo.stroki.filter((r) => r.tekushchaya).map((r) => r.nazvanie)).toEqual(["Кровати"]);
  });

  it("в выбранной категории есть товары — это не пустое состояние: ошибка с числом", () => {
    const vhod = копия();
    vhod.vybrana = { gruppa: "Диваны", podkategoriya: "Прямые" };
    expect(() => pustoTovarov(vhod)).toThrow(/640 товаров — это не пустое состояние/);
    const v2 = копия();
    v2.vybrana = { gruppa: "Кресла", podkategoriya: "" };          // у группы «Кресла» 980, подкатегории пусты лишь частично
    expect(() => pustoTovarov(v2)).toThrow(/980 товаров/);
  });

  it("противоречивые входные отвергаются: суммы, неизвестная группа и подкатегория, активных больше, принятых больше", () => {
    const a = копия(); a.schetchiki.goden += 1;
    expect(() => pustoTovarov(a)).toThrow(/не равно «Товаров»/);
    const b = копия(); b.derevo[3]!.tovarov += 5;
    expect(() => pustoTovarov(b)).toThrow(/Сумма по группам/);
    const c = копия(); c.derevo[1]!.podkategorii[0]!.tovarov = 2000;
    expect(() => pustoTovarov(c)).toThrow(/в подкатегориях «Кресла»/i);
    const d = копия(); d.vybrana = { gruppa: "Лампы", podkategoriya: "" };
    expect(() => pustoTovarov(d)).toThrow(/Нет группы «Лампы»/);
    const e = копия(); e.vybrana = { gruppa: "Кресла", podkategoriya: "Пуфы" };
    expect(() => pustoTovarov(e)).toThrow(/Нет подкатегории «Пуфы»/);
    const f = копия(); f.schetchiki.aktivnyh = 30000;
    expect(() => pustoTovarov(f)).toThrow(/Активных больше/);
    const g = копия(); g.schetchiki.model_prinyato = 741;
    expect(() => pustoTovarov(g)).toThrow(/Принятых моделей/);
    const h = копия(); h.vkladki.tovary = 23008;
    expect(() => pustoTovarov(h)).toThrow(/вкладке «Товары»/);
  });

  it("«В наличии»: число, если данные есть, и «—» с пометкой «нет данных», если их нет", () => {
    const vhod = копия();
    vhod.schetchiki.v_nalichii = 16000;
    const c = pustoTovarov(vhod).schetchiki.find((x) => x.podpis === "В наличии")!;
    expect(c).toEqual({ podpis: "В наличии", znachenie: "16 000" });
    expect(pustoTovarov(vhod).tekst).not.toContain("нет данных");
  });

  it("chislo(): тысячи — обычным пробелом, без знаков", () => {
    expect([0, 7, 999, 1000, 23009, 1234567].map(chislo)).toEqual(["0", "7", "999", "1 000", "23 009", "1 234 567"]);
  });

  it("в данных нет настоящих людей, адресов и ключей: ни почты, ни телефона, ни токена; домен — условный макета", () => {
    const всё = JSON.stringify([PUSTO_TOVAROV_VHOD, pustoTovarov()]);
    expect(всё).not.toMatch(/@|https?:|\+?\d[\d\s()-]{9,}\d|token|secret|ключ|пароль|password/i);
    expect(PUSTO_TOVAROV_VHOD.magazin.domen).toBe("hoff.ru");
  });
});
