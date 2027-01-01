import { describe, expect, it } from "vitest";
import { OSHIBKA_VHOD, nesoglasovannosti, rashozhdeniyaMaketa, sobratOshibku, tekstEkrana, type OshibkaVhod } from "./fixtures/lk/q70/oshibka";

// Z3117 (план Астры № 370, тип А, q70 «Проверка мешей», состояние oshibka): вид собирается из известного входа, результат предсказуем.
// Ожидаемые строки — основной текст экрана из `maket-vse/sverka-en-dannye/izvlecheno.json` (q70 / oshibka, без меню), переписанный вручную.

const kopiya = (v: OshibkaVhod): OshibkaVhod => structuredClone(v);

/** Основной текст экрана в макете, по порядку. */
const IZ_MAKETA: string[] = [
  "Проверка мешей",
  "Ставьте «Ок» или «Брак».",
  "Список не загрузился.",
  "Сбой у нас, отметки целы. Не помогло — напишите в чат.",
  "Обновить",
  "Макет · данные условные",
];

describe("q70 oshibka: вид собирается из входа", () => {
  const vid = sobratOshibku(OSHIBKA_VHOD);

  it("рамка ошибки: роль alert, что случилось, что с отметками, что делать, кнопка «Обновить» второстепенная", () => {
    expect(vid.ramka).toEqual({
      rol: "alert",
      zagolovok: "Список не загрузился.",
      podskazka: "Сбой у нас, отметки целы. Не помогло — напишите в чат.",
      deystvie: { t: "Обновить", vid: "vtorichnaya" },
    });
  });
  it("заголовок и подсказка страницы остаются, пометка «данные условные» есть", () => {
    expect(vid.title).toBe("Проверка мешей");
    expect(vid.lead).toBe("Ставьте «Ок» или «Брак».");
    expect(vid.demo).toBe("Макет · данные условные");
  });
  it("основной текст экрана совпадает с макетом строка в строку", () => {
    expect(tekstEkrana(vid)).toEqual(IZ_MAKETA);
  });
  it("на экране ошибки нет ни свода, ни партии, ни фильтров, ни карточек, ни листалки", () => {
    const t = tekstEkrana(vid).join("\n");
    for (const lishnee of ["Проверено", "Партия", "Следующая партия", "Все товары", "Не проверены", "Магазин", "Название или артикул", "Крупно", "Подробнее", "Назад", "Вперёд", "из 1 236"]) {
      expect(t).not.toContain(lishnee);
    }
  });
});

describe("q70 oshibka: результат предсказуем", () => {
  it("один вход — один вид; вход не меняется", () => {
    const v = kopiya(OSHIBKA_VHOD);
    const a = sobratOshibku(v);
    expect(sobratOshibku(v)).toEqual(a);
    expect(v).toEqual(OSHIBKA_VHOD);
  });
  it("сырое сообщение сервера на экран не попадает, что бы в нём ни было", () => {
    for (const syroe of ["GET /api/lab/mesh-check 503 (upstream timeout)", "Error: connect ECONNREFUSED 10.0.0.5:5432\n at Socket.connect", "", "Список не загрузился."]) {
      const v = kopiya(OSHIBKA_VHOD);
      v.tehnicheskoe = syroe;
      const vid = sobratOshibku(v);
      expect(tekstEkrana(vid)).toEqual(IZ_MAKETA);
      expect(JSON.stringify(vid)).not.toMatch(/503|ECONNREFUSED|10\.0\.0\.5|GET \/api/);
    }
  });
  it("вход годен: причин отказа нет", () => {
    expect(nesoglasovannosti(OSHIBKA_VHOD)).toEqual([]);
  });
});

describe("q70 oshibka: несогласованный вход не превращается в экран", () => {
  it("список загрузился — это не «oshibka»: отказ с причиной", () => {
    const v = kopiya(OSHIBKA_VHOD);
    v.zagruzkaUpala = false;
    expect(nesoglasovannosti(v)).toEqual(["список загрузился — это не состояние «oshibka»"]);
    expect(() => sobratOshibku(v)).toThrow("вход «oshibka» не согласован: список загрузился");
  });
  it("отметки не подтверждены — «отметки целы» не пишем: отказ с причиной", () => {
    const v = kopiya(OSHIBKA_VHOD);
    v.otmetkiCely = false;
    expect(nesoglasovannosti(v)).toEqual(["отметки не подтверждены целыми — «отметки целы» писать нельзя"]);
    expect(() => sobratOshibku(v)).toThrow("отметки не подтверждены");
  });
  it("обе причины сразу называются обе", () => {
    const v = kopiya(OSHIBKA_VHOD);
    v.zagruzkaUpala = false;
    v.otmetkiCely = false;
    expect(nesoglasovannosti(v)).toHaveLength(2);
  });
  it("сообщение не строка — отказ", () => {
    const v = kopiya(OSHIBKA_VHOD) as unknown as { tehnicheskoe: unknown };
    v.tehnicheskoe = null;
    expect(nesoglasovannosti(v as unknown as OshibkaVhod).join(" | ")).toContain("не строка");
    expect(() => sobratOshibku(v as unknown as OshibkaVhod)).toThrow();
  });
});

describe("q70 oshibka: известные расхождения макета названы", () => {
  it("«Обновить» — span, а не кнопка; подсказка «Ставьте Ок или Брак» остаётся над ошибкой", () => {
    expect(rashozhdeniyaMaketa()).toEqual([
      "«Обновить» в макете — span, а не кнопка: на неё нельзя встать с клавиатуры",
      "над рамкой ошибки остаётся «Ставьте «Ок» или «Брак».», хотя ставить пока нечего",
    ]);
  });
  it("расхождения не мешают собрать вид: он повторяет макет как есть", () => {
    expect(() => sobratOshibku(OSHIBKA_VHOD)).not.toThrow();
    expect(tekstEkrana(sobratOshibku(OSHIBKA_VHOD))).toContain("Ставьте «Ок» или «Брак».");
  });
});
