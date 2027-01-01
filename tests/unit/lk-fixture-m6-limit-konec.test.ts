import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { plan, tiers } from "@/lib/lk/limit-view";
import { buildView, KNOWN_INPUT, MAKET, SCREEN_ID, STATE_ID, type FixtureInput } from "./fixtures/lk/m6/limit-konec";

// Z3333, план Астры №565 (тип А): данные состояния M6 «limit-konec» — «Лимит», пакет закончился (0 из 10). Состояние получается из известных входных, результат предсказуем.
// Ожидания ниже записаны РУКАМИ по макету (vozdukh/m6, izvlecheno.json m6/limit-konec), а не берутся из самой фикстуры.

const withInput = (o: Partial<FixtureInput>): FixtureInput => ({ ...KNOWN_INPUT, ...o });
const daysOf = (ns: number[]): FixtureInput["days"] => ns.map((n, i) => ({ day: `2026-12-${String(17 + i).padStart(2, "0")}`, n }));

describe("M6 limit-konec: вид по известным входным", () => {
  it("идентификаторы: экран m6, состояние limit-konec", () => {
    expect(SCREEN_ID).toBe("m6");
    expect(STATE_ID).toBe("limit-konec");
  });

  it("известные входные дают ровно тот вид, что в макете", () => {
    expect(buildView(KNOWN_INPUT)).toEqual({
      state: "limit-konec",
      menuCurrent: "Лимит",
      title: "Лимит",
      lead: "Сколько планировок осталось",
      topup: {
        header: { label: "Пополнить", kind: "secondary", disabled: false },
        banner: { label: "Пополнить", kind: "primary", disabled: false },
        mobile: { label: "Пополнить", kind: "secondary", disabled: false },
      },
      banner: { role: "alert", title: "Пакет закончился", text: "Новые планировки не принимаются, принятые обрабатываются." },
      pack: {
        title: "Пакет «Платный»",
        tip: "Письмо придёт, когда остатка хватит меньше чем на 14 дней.",
        big: "0",
        of: "осталось из 10",
        bar: { state: "exhausted", percent: 0 },
        spent: "потрачено 10 · выдан 22 дек · использован",
      },
      invoice: { text: "Счёт № 17 · 50 планировок · 5 000 ₽ — ждём оплату", link: "Скачать счёт" },
      legend: {
        title: "Цвет полосы",
        tip: "Когда пакет закончится, покупатель на вашем сайте увидит: «3D-тур сейчас недоступен. Попробуйте позже.»",
        rows: [
          { title: "Норма", text: "расходуется спокойно" },
          { title: "Мало", text: "осталось 1 и меньше" },
          { title: "Закончился", text: "новые не принимаются" },
        ],
      },
      days: {
        title: "14 дней · всего 9",
        tip: "Сколько планировок вы отправляли в день.",
        aria: "Планировок по дням",
        bars: [
          { n: 0, label: "", share: 0 },
          { n: 1, label: "1", share: 0.5 },
          { n: 2, label: "2", share: 1 },
          { n: 1, label: "1", share: 0.5 },
          { n: 0, label: "", share: 0 },
          { n: 1, label: "1", share: 0.5 },
          { n: 0, label: "", share: 0 },
          { n: 0, label: "", share: 0 },
          { n: 0, label: "", share: 0 },
          { n: 0, label: "", share: 0 },
          { n: 1, label: "1", share: 0.5 },
          { n: 0, label: "", share: 0 },
          { n: 1, label: "1", share: 0.5 },
          { n: 2, label: "2", share: 1 },
        ],
        first: "17 дек",
        today: "Сегодня · 2",
      },
      packs: {
        title: "Пакеты по очереди",
        tip: "Списание — с пакета, который сгорает раньше. Срок — 12 месяцев с зачисления.",
        rows: [
          { text: "10 планировок · оплачен · 120 ₽/шт. · 12 дек", status: "использован" },
          { text: "10 планировок · оплачен · 120 ₽/шт. · 22 дек", status: "использован" },
        ],
      },
      prices: {
        title: "Цены за планировку",
        tip: "Цена фиксируется на весь пакет. Выберите объём — выставим счёт.",
        lead: "Чем больше пакет — тем дешевле",
        tiers: [
          { range: "1–9 шт.", price: "150 ₽/шт." },
          { range: "10–49 шт.", price: "120 ₽/шт." },
          { range: "50–199 шт.", price: "100 ₽/шт." },
          { range: "200–499 шт.", price: "85 ₽/шт." },
          { range: "500–999 шт.", price: "70 ₽/шт." },
          { range: "от 1 000 шт.", price: "55 ₽/шт." },
        ],
      },
      tipAria: "Подсказка",
      note: "Макет · данные условные",
    });
  });

  it("тексты макета записаны дословно", () => {
    expect(MAKET).toEqual({
      menuCurrent: "Лимит",
      title: "Лимит",
      lead: "Сколько планировок осталось",
      topup: "Пополнить",
      bannerTitle: "Пакет закончился",
      bannerText: "Новые планировки не принимаются, принятые обрабатываются.",
      packTitle: "Пакет «Платный»",
      packTip: "Письмо придёт, когда остатка хватит меньше чем на 14 дней.",
      ofLabel: "осталось из",
      invoiceLink: "Скачать счёт",
      legendTitle: "Цвет полосы",
      legendTip: "Когда пакет закончится, покупатель на вашем сайте увидит: «3D-тур сейчас недоступен. Попробуйте позже.»",
      legendNorm: { title: "Норма", text: "расходуется спокойно" },
      legendLowTitle: "Мало",
      legendOut: { title: "Закончился", text: "новые не принимаются" },
      daysTip: "Сколько планировок вы отправляли в день.",
      daysAria: "Планировок по дням",
      packsTitle: "Пакеты по очереди",
      packsTip: "Списание — с пакета, который сгорает раньше. Срок — 12 месяцев с зачисления.",
      used: "использован",
      pricesTitle: "Цены за планировку",
      pricesTip: "Цена фиксируется на весь пакет. Выберите объём — выставим счёт.",
      pricesLead: "Чем больше пакет — тем дешевле",
      perPiece: "/шт.",
      tipAria: "Подсказка",
      note: "Макет · данные условные",
    });
  });

  it("результат предсказуем: два вызова с теми же входными дают одно и то же, входные не меняются", () => {
    const before = JSON.stringify(KNOWN_INPUT);
    expect(buildView(KNOWN_INPUT)).toEqual(buildView({ ...KNOWN_INPUT }));
    expect(JSON.stringify(KNOWN_INPUT)).toBe(before);
  });
});

describe("M6 limit-konec: входные меняют вид так, как должны", () => {
  it("другой пакет: цифра, «из N», «потрачено», слово «планировок» и дата выдачи берутся из входных", () => {
    const v = buildView(withInput({ size: 100, remaining: 0, lastTopup: 100, issuedAt: "2026-12-05T08:00:00Z" }));
    expect(v.pack.big).toBe("0");
    expect(v.pack.of).toBe("осталось из 100");
    expect(v.pack.spent).toBe("потрачено 100 · выдан 5 дек · использован");
    expect(v.legend.rows[1]!.text).toBe("осталось 15 и меньше");
  });

  it("большие числа пишутся с пробелом тысяч: пакет 1 000 — «осталось из 1 000», «потрачено 1 000»", () => {
    const v = buildView(withInput({ size: 1000, lastTopup: 1000 }));
    expect(v.pack.of.replace(/\u00a0/g, " ")).toBe("осталось из 1 000");
    expect(v.pack.spent.replace(/\u00a0/g, " ")).toBe("потрачено 1 000 · выдан 22 дек · использован");
  });

  it("счёт: номер, объём и сумма из входных; счёта нет — строки и ссылки «Скачать счёт» нет", () => {
    expect(buildView(withInput({ request: { nomer: "42", qty: 100, sum: 13000 } })).invoice).toEqual({ text: "Счёт № 42 · 100 планировок · 13 000 ₽ — ждём оплату", link: "Скачать счёт" });
    expect(buildView(withInput({ request: { nomer: "7", qty: 1, sum: 249 } })).invoice!.text).toBe("Счёт № 7 · 1 планировка · 249 ₽ — ждём оплату");
    expect(buildView(withInput({ request: null })).invoice).toBeNull();
  });

  it("договора нет — все три «Пополнить» неактивны", () => {
    const t = buildView(withInput({ needContract: true })).topup;
    expect([t.header.disabled, t.banner.disabled, t.mobile.disabled]).toEqual([true, true, true]);
  });

  it("график: сумма в заголовке и подписи сверху столбиков считаются из дней, пустой день без подписи", () => {
    const v = buildView(withInput({ days: daysOf([0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 3, 5]) }));
    expect(v.days.title).toBe("14 дней · всего 8");
    expect(v.days.today).toBe("Сегодня · 5");
    expect(v.days.bars.slice(-3)).toEqual([{ n: 0, label: "", share: 0 }, { n: 3, label: "3", share: 0.6 }, { n: 5, label: "5", share: 1 }]);
    expect(buildView(withInput({ days: daysOf(new Array(14).fill(0)) })).days.title).toBe("14 дней · всего 0");
  });

  it("пакеты по очереди: пока в пакете что-то осталось — «осталось N», иначе «использован»", () => {
    const v = buildView(withInput({ packages: [{ qty: 10, price: 120, at: "2026-12-12T09:15:00Z", left: 0 }, { qty: 50, price: 100, at: "2026-12-22T09:15:00Z", left: 7 }] }));
    expect(v.packs.rows).toEqual([
      { text: "10 планировок · оплачен · 120 ₽/шт. · 12 дек", status: "использован" },
      { text: "50 планировок · оплачен · 100 ₽/шт. · 22 дек", status: "осталось 7" },
    ]);
  });

  it("«Пакет закончился» — не «почти»: остаток 0 всегда красная полоса 0 %, а остаток 1 из 10 уже другое состояние (не это)", () => {
    expect(buildView(KNOWN_INPUT).pack.bar).toEqual({ state: "exhausted", percent: 0 });
    expect(buildView(withInput({ remaining: 1 })).pack.bar.state).toBe("low");
    expect(buildView(withInput({ remaining: 7 })).pack.bar.state).toBe("active");
  });

  // Приёмка p6 (Z3333-priemka): размер пакета и последнее пополнение — разные числа. «из N», «потрачено» и полоса считаются от размера пакета,
  // а порог «Мало» и цвет полосы — от последнего пополнения (15 % от 10 — это 1). Раньше в тестах оба числа были равны, и перепутать их было можно.
  it("пакет 100, последнее пополнение 10: «из 100», «потрачено 100», «Мало» — от пополнения (1 и меньше), а не от пакета", () => {
    const v = buildView(withInput({ size: 100, lastTopup: 10, remaining: 0 }));
    expect(v.pack.big).toBe("0");
    expect(v.pack.of).toBe("осталось из 100");
    expect(v.pack.spent).toBe("потрачено 100 · выдан 22 дек · использован");
    expect(v.pack.bar).toEqual({ state: "exhausted", percent: 0 });
    expect(v.legend.rows[1]!.text).toBe("осталось 1 и меньше");
    // остаток 5 из пакета 100 при пополнении 10: 5 больше порога 1 — полоса обычная (от пакета было бы «мало»: 5 ≤ 15), заполнена на 5 % пакета
    expect(buildView(withInput({ size: 100, lastTopup: 10, remaining: 5 })).pack.bar).toEqual({ state: "active", percent: 5 });
  });

  it("пока остаток не ноль, в строке «потрачено» нет слова «использован»: осталось 3 из 10 — «потрачено 7 · выдан 22 дек»", () => {
    expect(buildView(withInput({ remaining: 3 })).pack.spent).toBe("потрачено 7 · выдан 22 дек");
  });

  it("в пакете осталась одна планировка — «осталось 1», пакет ещё не «использован»", () => {
    const v = buildView(withInput({ packages: [{ qty: 10, price: 120, at: "2026-12-22T09:15:00Z", left: 1 }] }));
    expect(v.packs.rows).toEqual([{ text: "10 планировок · оплачен · 120 ₽/шт. · 22 дек", status: "осталось 1" }]);
  });
});

describe("M6 limit-konec: без секретов и настоящих людей", () => {
  it("в виде нет адресов, почты, ИНН, ссылок и настоящих названий компаний", () => {
    const text = JSON.stringify(buildView(KNOWN_INPUT));
    expect(text).not.toMatch(/https?:\/\//);
    expect(text).not.toMatch(/@/);
    expect(text).not.toMatch(/\b\d{10,12}\b/);
    expect(text).not.toMatch(/\b\d{1,3}(?:\.\d{1,3}){3}\b/);
  });
});

describe("M6 limit-konec: сверка с кодом страницы", () => {
  const page = readFileSync(join(process.cwd(), "components/lk/LimitView.tsx"), "utf8");

  it("совпадает с кодом: слово «планировок», «Пакет закончился» с ролью alert, «Пакеты по очереди», «использован», «Цены за планировку»", () => {
    expect(plan(50)).toBe("50\u00a0планировок");
    expect(plan(1)).toBe("1\u00a0планировка");
    expect(page).toContain('role={out ? "alert" : "status"}');
    expect(page).toContain('"Пакет закончился"');
    expect(page).toContain(">Пакеты по очереди<");
    expect(page).toContain('"использован"');
    expect(page).toContain(">Цены за планировку<");
  });

  // Эти расхождения — работа для задачи Б к №565: страница сегодня говорит не так, как макет. Тест фиксирует их, чтобы Б их не потеряла;
  // когда страницу приведут к макету, соответствующая строка станет красной — тогда её надо перевернуть в «совпало».
  it("что сегодня расходится: подписи карточек страницы и макета", () => {
    expect(page).toContain("Что значит цвет полосы остатка");
    expect(page).not.toContain(`>${MAKET.legendTitle}<`);
    expect(page).toContain("Последние 14 дней · всего");
    expect(page).toContain("Письмо придёт, когда при вашем темпе остатка хватит менее чем на 14 дней");
    expect(page).not.toContain(MAKET.packTip);
    expect(page).toContain("пакет расходуется спокойно");
    expect(page).toContain("выставлен {shortDate(d.request.at)} — ждём оплату");
    expect(page).not.toContain(MAKET.bannerText);
  });

  it("что сегодня расходится: цены в макете условные, настоящая сетка кода другая — владелец решает, какая верна", () => {
    const real = tiers().map((t) => t.rub);
    expect(real.slice(0, 4)).toEqual([249, 199, 149, 130]);
    expect(real).not.toEqual(buildView(KNOWN_INPUT).prices.tiers.map((t) => Number.parseInt(t.price, 10)));
    expect(tiers()).toHaveLength(11);
  });
});
