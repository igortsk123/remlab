import { describe, expect, it } from "vitest";
import {
  ISTORIYA_SPISOK_VHOD,
  izmenenie,
  minuty,
  nesoglasovannosti,
  ostatkiPoStrokam,
  sobratIstoriyuSpisok,
  tekstEkrana,
  znak,
  type IstoriyaVhod,
} from "./fixtures/lk/m6/istoriya-spisok";

// Z3341 (план Астры №577, тип А, M6, состояние istoriya-spisok): данные состояния воспроизводимы — вид собирается из известного входа и совпадает
// с извлечением из макета (`maket-vse/sverka-en-dannye/izvlecheno.json`, ключ m6, состояние istoriya-spisok) строка в строку; числа — из макета M6.
// Ожидаемые строки ниже — ПРЯМАЯ копия извлечения (основной текст экрана, 34 строки, без пунктов бокового меню, без чисел «Планировок»/«Остаток» в ячейках
// и без подсказки), а не результат работы проверяемой функции.

const IZVLECHENO: string[] = ["История", "Покупки, списания, возвраты", "Скачать в Excel", "Все", "Покупки", "Списания", "Возвраты", "Все месяцы", "Когда (МСК)", "Что", "Планировок", "Остаток", "30 дек, 12:20", "Списание · план A-4821", "Диван в гостиной", "30 дек, 11:02", "Списание · план A-4817", "без вашего номера", "29 дек, 18:40", "Списание · план A-4809", "Спальня, Анна", "27 дек, 09:40", "Возврат · план A-4790", "Ошибка, планировку вернули", "27 дек, 09:15", "Списание · план A-4790", "Кухня 12 м²", "22 дек, 09:15", "Покупка · пакет 10", "оплачен, 120 ₽/шт.", "Показано 6 из 19", "Показать ещё", "Сейчас в пакете: 7", "Макет · данные условные"];

// Числа в ячейках таблицы и карточках — из константы `HROWS` макета M6 (строки «Планировок» и «Остаток»).
const HROWS_ЧИСЛА: Array<[string, string]> = [["−1", "7"], ["−1", "8"], ["−1", "9"], ["+1", "10"], ["−1", "9"], ["+10", "10"]];

type Mut<T> = { -readonly [K in keyof T]: T[K] extends ReadonlyArray<infer U> ? Mut<U>[] : T[K] extends object ? Mut<T[K]> : T[K] };

const vid = () => sobratIstoriyuSpisok(ISTORIYA_SPISOK_VHOD);
/** Копия входа с правкой — чтобы проверять, что испорченный вход не проходит; исходный вход не трогается. */
const isporchennyj = (pravka: (v: Mut<IstoriyaVhod>) => void): IstoriyaVhod => {
  const v = structuredClone(ISTORIYA_SPISOK_VHOD) as Mut<IstoriyaVhod>;
  pravka(v);
  return v;
};
const bedy = (pravka: (v: Mut<IstoriyaVhod>) => void) => nesoglasovannosti(isporchennyj(pravka));

describe("M6 istoriya-spisok: вид собирается из входа и совпадает с макетом", () => {
  it("основной текст экрана совпадает с извлечением из макета строка в строку (34 строки, тот же порядок)", () => {
    const t = tekstEkrana(vid());
    expect(IZVLECHENO).toHaveLength(34);
    expect(t).toHaveLength(IZVLECHENO.length);
    expect(t).toEqual(IZVLECHENO);
  });

  it("воспроизводимо: два вызова дают равный вид, но разные объекты; вход функцией не меняется", () => {
    const do_ = JSON.stringify(ISTORIYA_SPISOK_VHOD);
    expect(vid()).toEqual(vid());
    expect(vid()).not.toBe(vid());
    expect(JSON.stringify(ISTORIYA_SPISOK_VHOD)).toBe(do_);
  });

  it("исходный вход согласован: список причин пуст", () => {
    expect(nesoglasovannosti(ISTORIYA_SPISOK_VHOD)).toEqual([]);
  });

  it("числа «Планировок» и «Остаток» по строкам — как в макете (остаток считается от «сейчас» назад)", () => {
    expect(vid().tablica.rows.map((r) => [r.delta, r.ostatok])).toEqual(HROWS_ЧИСЛА);
    expect(ostatkiPoStrokam(ISTORIYA_SPISOK_VHOD)).toEqual([7, 8, 9, 10, 9, 10]);
  });

  it("плюс у прихода (возврат, покупка) — pos, у списаний — нет; минус — настоящий «−» (U+2212), не дефис", () => {
    expect(vid().tablica.rows.map((r) => r.pos)).toEqual([false, false, false, true, false, true]);
    for (const r of vid().tablica.rows) expect(r.delta).not.toContain("-");
    expect(znak(-1)).toBe("\u22121");
    expect(znak(-1).charCodeAt(0)).toBe(0x2212);
    expect(znak(10)).toBe("+10");
    expect(znak(0)).toBe("0");
  });

  it("подписи: «Что» и «sub» собираются по виду движения; у покупки — размер пакета и цена за штуку", () => {
    const r = vid().tablica.rows;
    expect(r[0]).toMatchObject({ chto: "Списание · план A-4821", sub: "Диван в гостиной" });
    expect(r[3]).toMatchObject({ chto: "Возврат · план A-4790", sub: "Ошибка, планировку вернули" });
    expect(r[5]).toMatchObject({ chto: "Покупка · пакет 10", sub: "оплачен, 120 ₽/шт." });
  });

  it("заголовок, кнопки фильтра, месяц, шапка таблицы и подпись «данные условные» — как в макете", () => {
    const v = vid();
    expect(v.title).toBe("История");
    expect(v.lead).toBe("Покупки, списания, возвраты");
    expect(v.excel).toBe("Скачать в Excel");
    expect(v.filtry).toEqual({ knopki: ["Все", "Покупки", "Списания", "Возвраты"], aktivnaya: "Все", mesyac: "Все месяцы" });
    expect(v.tablica.heads).toEqual(["Когда (МСК)", "Что", "Планировок", "Остаток"]);
    expect(v.demo).toBe("Макет · данные условные");
  });

  it("счётчики: «Показано 6 из 19», «Показать ещё», «Сейчас в пакете: 7» и подсказка про остаток", () => {
    const v = vid();
    expect(v.foot).toEqual({ pokazano: "Показано 6 из 19", esche: "Показать ещё" });
    expect(v.seichas).toBe("Сейчас в пакете: 7");
    expect(v.podskazka).toBe("Остаток считается после каждой строки. Сверьте с вашей выгрузкой — должно сходиться.");
  });

  it("«Сейчас в пакете» равно остатку после самой новой строки", () => {
    expect(vid().tablica.rows[0]!.ostatok).toBe("7");
    expect(vid().seichas).toBe("Сейчас в пакете: 7");
  });

  it("карточки телефона — те же шесть движений в том же порядке, подпись «sub · когда», остаток «ост. N»", () => {
    const k = vid().kartochki;
    expect(k).toHaveLength(6);
    expect(k[0]).toEqual({ zagolovok: "Списание · план A-4821", delta: "−1", pos: false, podpis: "Диван в гостиной · 30 дек, 12:20", ostatok: "ост. 7" });
    expect(k[3]).toEqual({ zagolovok: "Возврат · план A-4790", delta: "+1", pos: true, podpis: "Ошибка, планировку вернули · 27 дек, 09:40", ostatok: "ост. 10" });
    expect(k[5]).toEqual({ zagolovok: "Покупка · пакет 10", delta: "+10", pos: true, podpis: "оплачен, 120 ₽/шт. · 22 дек, 09:15", ostatok: "ост. 10" });
    expect(k.map((x) => x.zagolovok)).toEqual(vid().tablica.rows.map((r) => r.chto));
  });
});

describe("M6 istoriya-spisok: вид следует за входом", () => {
  it("«Показать ещё» исчезает, когда показано всё: 6 из 6 — без кнопки и без неё в тексте экрана", () => {
    const v = sobratIstoriyuSpisok(isporchennyj((x) => { x.vsego = 6; }));
    expect(v.foot).toEqual({ pokazano: "Показано 6 из 6", esche: null });
    expect(tekstEkrana(v)).not.toContain("Показать ещё");
    expect(tekstEkrana(v)).toHaveLength(IZVLECHENO.length - 1);
  });

  it("другой остаток «сейчас» сдвигает остатки всех строк, но не знаки и не подписи", () => {
    const v = sobratIstoriyuSpisok(isporchennyj((x) => { x.vPakete = 12; }));
    expect(v.tablica.rows.map((r) => r.ostatok)).toEqual(["12", "13", "14", "15", "14", "15"]);
    expect(v.tablica.rows.map((r) => r.delta)).toEqual(["−1", "−1", "−1", "+1", "−1", "+10"]);
    expect(v.seichas).toBe("Сейчас в пакете: 12");
  });

  it("пакет 50 по 90 ₽: «Покупка · пакет 50», «оплачен, 90 ₽/шт.», +50 и остаток считается с 50", () => {
    const v = sobratIstoriyuSpisok(
      isporchennyj((x) => {
        x.dvizheniya = [{ kogda: "22 дек, 09:15", vid: "pokupka", paket: 50, tsenaRub: 90 }];
        x.vsego = 1;
        x.vPakete = 50;
      }),
    );
    expect(v.tablica.rows).toEqual([{ kogda: "22 дек, 09:15", chto: "Покупка · пакет 50", sub: "оплачен, 90 ₽/шт.", delta: "+50", pos: true, ostatok: "50" }]);
    expect(v.foot.pokazano).toBe("Показано 1 из 1");
  });

  it("фильтр «Возвраты»: активная кнопка меняется, остальные на месте; в списке только возвраты", () => {
    const v = sobratIstoriyuSpisok(
      isporchennyj((x) => {
        x.filtr = "vozvraty";
        x.dvizheniya = [{ kogda: "27 дек, 09:40", vid: "vozvrat", plan: "A-4790", sub: "Ошибка, планировку вернули" }];
        x.vsego = 1;
        x.vPakete = 10;
      }),
    );
    expect(v.filtry.aktivnaya).toBe("Возвраты");
    expect(v.filtry.knopki).toEqual(["Все", "Покупки", "Списания", "Возвраты"]);
    expect(v.tablica.rows.map((r) => r.chto)).toEqual(["Возврат · план A-4790"]);
  });

  it("изменение остатка: списание −1, возврат +1, покупка +размер пакета", () => {
    expect(izmenenie({ kogda: "1 янв, 00:00", vid: "spisanie", plan: "A-1", sub: "x" })).toBe(-1);
    expect(izmenenie({ kogda: "1 янв, 00:00", vid: "vozvrat", plan: "A-1", sub: "x" })).toBe(1);
    expect(izmenenie({ kogda: "1 янв, 00:00", vid: "pokupka", paket: 25, tsenaRub: 100 })).toBe(25);
  });

  it("время «30 дек, 12:20» читается в минуты; новее — больше; чужой вид записи — null", () => {
    expect(minuty("30 дек, 12:20")!).toBeGreaterThan(minuty("30 дек, 11:02")!);
    expect(minuty("1 янв, 00:00")!).toBeLessThan(minuty("31 дек, 23:59")!);
    // Месяц весит больше дня: 1 дек позже 30 ноя, хотя число дня меньше.
    expect(minuty("1 дек, 00:00")!).toBeGreaterThan(minuty("30 ноя, 23:59")!);
    expect(minuty("30.12 12:20")).toBeNull();
    expect(minuty("30 дек, 24:00")).toBeNull();
    expect(minuty("32 дек, 10:00")).toBeNull();
    expect(minuty("30 xyz, 10:00")).toBeNull();
  });
});

describe("M6 istoriya-spisok: испорченный вход не проходит (проверка отличает правильное от неправильного)", () => {
  it("показано больше, чем всего", () => {
    expect(bedy((x) => { x.vsego = 5; })).toEqual(["показано 6, а всего 5"]);
    expect(() => sobratIstoriyuSpisok(isporchennyj((x) => { x.vsego = 5; }))).toThrow(/показано 6, а всего 5/);
  });

  it("равенство «показано = всего» допустимо (6 из 6), на единицу меньше — нет", () => {
    expect(bedy((x) => { x.vsego = 6; })).toEqual([]);
    expect(bedy((x) => { x.vsego = 5; })).toHaveLength(1);
  });

  it("пустой список — это другое состояние (istoriya-pusto), а не молчаливо пустой экран", () => {
    const b = bedy((x) => { x.dvizheniya = []; x.vsego = 0; x.vPakete = 0; });
    expect(b).toHaveLength(1);
    expect(b[0]).toContain("istoriya-pusto");
  });

  it("остаток «сейчас» меньше нуля или дробный", () => {
    expect(bedy((x) => { x.vPakete = -1; }).join("|")).toContain("остаток в пакете: -1");
    expect(bedy((x) => { x.vPakete = 7.5; }).join("|")).toContain("остаток в пакете: 7.5");
  });

  it("«сейчас» в пакете 0: до самой старой строки (покупка пакета 10) остаток получается отрицательным", () => {
    const b = bedy((x) => { x.vPakete = 0; });
    expect(b.length).toBeGreaterThan(0);
    expect(b.join("|")).toMatch(/меньше нуля/);
  });

  it("остаток до самой старой строки получается отрицательным, хотя в самих строках всё неотрицательно", () => {
    // Единственная строка — покупка пакета 10, а «сейчас» в пакете 3: до покупки было −7.
    const b = bedy((x) => {
      x.dvizheniya = [{ kogda: "22 дек, 09:15", vid: "pokupka", paket: 10, tsenaRub: 120 }];
      x.vsego = 1;
      x.vPakete = 3;
    });
    expect(b).toEqual(["до самой старой показанной строки «22 дек, 09:15» остаток получается -7 — меньше нуля"]);
  });

  it("порядок: строка новее предыдущей — ошибка; равное время допустимо", () => {
    const b = bedy((x) => { x.dvizheniya[1]!.kogda = "30 дек, 13:00"; });
    expect(b.join("|")).toContain("«30 дек, 13:00» новее предыдущей строки");
    expect(bedy((x) => { x.dvizheniya[1]!.kogda = "30 дек, 12:20"; })).toEqual([]);
  });

  it("время не в виде «30 дек, 12:20»", () => {
    expect(bedy((x) => { x.dvizheniya[0]!.kogda = "30.12 12:20"; }).join("|")).toContain("время «30.12 12:20» не в виде");
  });

  it("номер плана не в виде «A-4821» или пустая подпись", () => {
    expect(bedy((x) => { (x.dvizheniya[0] as { plan: string }).plan = "4821"; }).join("|")).toContain("номер плана «4821»");
    expect(bedy((x) => { (x.dvizheniya[0] as { sub: string }).sub = "  "; }).join("|")).toContain("нет подписи");
  });

  it("размер пакета и цена покупки: ноль, дробь, минус — ошибка", () => {
    const pokupka = (pravka: (d: { paket: number; tsenaRub: number }) => void) =>
      bedy((x) => pravka(x.dvizheniya[5] as unknown as { paket: number; tsenaRub: number }));
    expect(pokupka((d) => { d.paket = 0; }).join("|")).toContain("размер пакета");
    expect(pokupka((d) => { d.paket = 2.5; }).join("|")).toContain("размер пакета");
    expect(pokupka((d) => { d.tsenaRub = 0; }).join("|")).toContain("цена в покупке");
    expect(pokupka((d) => { d.tsenaRub = -120; }).join("|")).toContain("цена в покупке");
  });

  it("в фильтре «Списания» есть возврат — ошибка; без фильтра («Все») любые виды допустимы", () => {
    const b = bedy((x) => { x.filtr = "spisaniya"; });
    expect(b.join("|")).toContain("в фильтре «Списания» есть движение другого вида");
    expect(nesoglasovannosti(ISTORIYA_SPISOK_VHOD)).toEqual([]);
  });

  it("неизвестный фильтр и повтор одной строки", () => {
    expect(bedy((x) => { (x as { filtr: string }).filtr = "vse2"; }).join("|")).toContain("фильтр «vse2» неизвестен");
    const povtor = bedy((x) => { x.dvizheniya.splice(1, 0, { ...(x.dvizheniya[0] as object) } as never); x.vsego = 7; x.vPakete = 7; });
    expect(povtor.join("|")).toContain("повторяется");
  });
});

// Z3341, возврат приёмки r18 (круг 1): границы допустимого — ровно на границе проходит, шаг за границу — нет; 8 поломок, выживших после первого круга.
describe("M6 istoriya-spisok: границы допустимого (возврат r18)", () => {
  it("минуты: 59 читается, 60 — нет (граница mi > 59)", () => {
    expect(minuty("30 дек, 12:59")).not.toBeNull();
    expect(minuty("30 дек, 12:60")).toBeNull();
    expect(minuty("30 дек, 12:00")).not.toBeNull();
  });

  it("день: 1 читается, 0 — нет (граница den < 1); 31 читается, 32 — нет", () => {
    expect(minuty("1 янв, 10:00")).not.toBeNull();
    expect(minuty("0 янв, 10:00")).toBeNull();
    expect(minuty("31 дек, 10:00")).not.toBeNull();
    expect(minuty("32 дек, 10:00")).toBeNull();
  });

  it("«всего»: дробное — ошибка, ноль допустим только при пустом списке (здесь — ошибка «показано больше»), целое в допуске — чисто", () => {
    const b = bedy((x) => { x.vsego = 19.5; });
    expect(b).toHaveLength(1);
    expect(b[0]).toContain("всего движений: 19.5");
    expect(bedy((x) => { x.vsego = -1; }).join("|")).toContain("всего движений: -1");
    expect(bedy((x) => { x.vsego = 19; })).toEqual([]);
  });

  it("цена покупки: NaN и бесконечность — ошибка, как и ноль; обычная цена — чисто", () => {
    const pokupka = (pravka: (d: { paket: number; tsenaRub: number }) => void) =>
      bedy((x) => pravka(x.dvizheniya[5] as unknown as { paket: number; tsenaRub: number }));
    expect(pokupka((d) => { d.tsenaRub = Number.NaN; }).join("|")).toContain("цена в покупке");
    expect(pokupka((d) => { d.tsenaRub = Number.POSITIVE_INFINITY; }).join("|")).toContain("цена в покупке");
    expect(pokupka((d) => { d.tsenaRub = 0.5; })).toEqual([]);
  });

  it("номер плана: «A-» без цифр, с лишними знаками после цифр и с пробелом — ошибка; «A-1» — чисто", () => {
    const plan = (p: string) => bedy((x) => { (x.dvizheniya[0] as { plan: string }).plan = p; });
    expect(plan("A-").join("|")).toContain("номер плана «A-»");
    expect(plan("A-12x").join("|")).toContain("номер плана «A-12x»");
    expect(plan("A-12 ").join("|")).toContain("номер плана «A-12 »");
    expect(plan("a-12").join("|")).toContain("номер плана «a-12»");
    expect(plan("A-1")).toEqual([]);
  });

  it("повтор: списание и возврат по одному плану в одну минуту — не задвоение (разные виды)", () => {
    // возврат 27 дек 09:40 переносим на 09:15 — ту же минуту, что у списания по тому же плану A-4790
    const b = bedy((x) => { x.dvizheniya[3]!.kogda = "27 дек, 09:15"; });
    expect(b).toEqual([]);
  });

  it("повтор: два списания по одному плану в РАЗНОЕ время — не задвоение; в то же время — задвоение", () => {
    expect(bedy((x) => {
      (x.dvizheniya[0] as { plan: string }).plan = "A-4817";           // строки 0 (12:20) и 1 (11:02) — оба списания по A-4817
    })).toEqual([]);
    const v = bedy((x) => {
      (x.dvizheniya[0] as { plan: string }).plan = "A-4817";
      x.dvizheniya[0]!.kogda = "30 дек, 11:02";                       // теперь и время то же → задвоение
    });
    expect(v.join("|")).toContain("«30 дек, 11:02» по плану A-4817 повторяется");
  });

  it("остаток ровно 0 — допустим (последнее списание забрало последнюю планировку); −1 — нет", () => {
    const odna = (ost: number) => bedy((x) => {
      x.dvizheniya = [{ kogda: "30 дек, 12:20", vid: "spisanie", plan: "A-4821", sub: "Диван в гостиной" }];
      x.vsego = 1;
      x.vPakete = ost;
    });
    expect(odna(0)).toEqual([]);                                          // после строки 0, до строки 1 — ничего не отрицательно
    const v: IstoriyaVhod = { filtr: "vse", vsego: 1, vPakete: 0, dvizheniya: [{ kogda: "30 дек, 12:20", vid: "spisanie", plan: "A-4821", sub: "Диван в гостиной" }] };
    expect(ostatkiPoStrokam(v)).toEqual([0]);
    expect(sobratIstoriyuSpisok(v).tablica.rows[0]!.ostatok).toBe("0");
    // Остаток после строки ровно 0 при нескольких строках: списание, ещё списание — «сейчас» 0, до них 2
    const dve: IstoriyaVhod = {
      filtr: "vse", vsego: 2, vPakete: 0,
      dvizheniya: [
        { kogda: "30 дек, 12:20", vid: "spisanie", plan: "A-1", sub: "x" },
        { kogda: "30 дек, 11:02", vid: "spisanie", plan: "A-2", sub: "y" },
      ],
    };
    expect(nesoglasovannosti(dve)).toEqual([]);
    expect(ostatkiPoStrokam(dve)).toEqual([0, 1]);
  });
});
