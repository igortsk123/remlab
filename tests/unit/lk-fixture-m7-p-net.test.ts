import { describe, expect, it } from "vitest";
import { M7_P_NET_EXPECTED, M7_P_NET_INPUT, M7_TIPS, M7_WHY, buildM7PNet, isEmail, monthLabel, type M7PNetInput, type M7PNetView } from "./fixtures/lk/m7/p-net";

// Z3125 (план Астры №613, тип А): данные состояния «Нет подписки» экрана M7 «Подписка». Без браузера и базы: чистая функция из входа в вид.
const withInput = (over: Partial<M7PNetInput>): M7PNetInput => ({ ...M7_P_NET_INPUT, ...over });

// Видимый текст рабочей области макета vozdukh/m7, состояние p-net, без меню и «данные условные» (sverka-en-dannye/izvlecheno.json + значение «15»).
const MAKET_TEXTS = [
  "Подписка", "Счёт каждый месяц — без повторного оформления.", "Оформить подписку", "Планировок в месяц", "Например, 200", "Число для счёта", "15", "Первый счёт",
  "январь 2027", "Почта для счетов", "anna@romashka.example", "ЭДО · если согласован", "Оператор, например Диадок", "Ваш номер у оператора", "ID в ЭДО",
  "Укажите число планировок.", "Счета подписки", "Код партнёра", "RL-4F7K2", "Счетов пока нет.", "Письма, когда пакет кончается", "Макет · данные условные",
  "Оплачивать не обязательно: пока счёт не оплачен, ничего не меняется. Отменить можно в любой момент.", "Подсказка", "Чем больше в месяц, тем дешевле каждая.",
  "От 1 до 28. Если выпало на выходной — счёт в ближайший рабочий день.", "Сюда придут счёт и подтверждение.",
  "В платёжке укажите номер счёта и код партнёра — по ним мы находим оплату и зачисляем планировки.",
  "Письмо, когда остатка хватит меньше чем на 10 дней, потом меньше чем на 3 дня и когда он кончился. Считаем по среднему расходу за 14 дней, не чаще раза в сутки.",
];

const strings = (v: unknown): string[] => (typeof v === "string" ? [v] : Array.isArray(v) ? v.flatMap(strings) : v && typeof v === "object" ? Object.values(v).flatMap(strings) : []);

describe("M7 «Подписка» · состояние p-net (нет подписки)", () => {
  it("из входных данных макета собирается ровно тот вид, что записан литералом", () => {
    expect(buildM7PNet(M7_P_NET_INPUT)).toEqual(M7_P_NET_EXPECTED);
  });

  it("слова совпадают с макетом в обе стороны: лишнего в виде нет, из макета ничего не потеряно", () => {
    const got = new Set(strings(buildM7PNet(M7_P_NET_INPUT)));
    const maket = new Set(MAKET_TEXTS);
    expect([...got].filter((s) => !maket.has(s))).toEqual([]);
    expect([...maket].filter((s) => !got.has(s))).toEqual([]);
  });

  it("кнопка «Оформить подписку» выключена, пока не указано число планировок, и говорит почему", () => {
    const v = buildM7PNet(M7_P_NET_INPUT);
    expect(v.submit).toEqual({ label: "Оформить подписку", disabled: true, why: "Укажите число планировок." });
    expect(v.fields[0]).toEqual({ label: "Планировок в месяц", value: null, placeholder: "Например, 200", tip: M7_TIPS.planned });
  });

  it("число планировок указано — кнопка включается, причины нет, в поле значение, подсказка-пример уходит", () => {
    const v = buildM7PNet(withInput({ planned: 200 }));
    expect(v.submit).toEqual({ label: "Оформить подписку", disabled: false, why: null });
    expect(v.fields[0]).toEqual({ label: "Планировок в месяц", value: "200", placeholder: null, tip: M7_TIPS.planned });
    expect(strings(v)).not.toContain("Например, 200");
  });

  it("число месяца вне 1–28 при указанном числе планировок — кнопка выключена со своей причиной", () => {
    for (const day of [0, 29, 31, -1]) {
      expect(buildM7PNet(withInput({ planned: 200, day })).submit, String(day)).toEqual({ label: "Оформить подписку", disabled: true, why: "Не хватает: число месяца от 1 до 28." });
    }
    for (const day of [1, 15, 28]) expect(buildM7PNet(withInput({ planned: 200, day })).submit.disabled, String(day)).toBe(false);
  });

  it("если не хватает и числа планировок, и числа месяца, сначала называется число планировок", () => {
    expect(buildM7PNet(withInput({ planned: null, day: 40 })).submit.why).toBe(M7_WHY.planned);
  });

  it("ЭДО: оба поля пустые — подсказки в полях; заполнены — значения, подсказок нет; половина заполнена — у пустого своя подсказка", () => {
    const [op, id] = buildM7PNet(M7_P_NET_INPUT).fields.slice(4);
    expect([op!.value, op!.placeholder, id!.value, id!.placeholder]).toEqual([null, "Оператор, например Диадок", null, "ID в ЭДО"]);
    const f = buildM7PNet(withInput({ edoOperator: "Диадок", edoId: "2AB-0000" })).fields.slice(4);
    expect(f.map((x) => [x.value, x.placeholder])).toEqual([["Диадок", null], ["2AB-0000", null]]);
    const half = buildM7PNet(withInput({ edoOperator: "Диадок" })).fields.slice(4);
    expect(half.map((x) => [x.value, x.placeholder])).toEqual([["Диадок", null], [null, "ID в ЭДО"]]);
  });

  it("другие входные дают предсказуемо другой вид: другая почта, месяц, число, код партнёра, письма выключены", () => {
    const v = buildM7PNet(withInput({ planned: 50, day: 3, firstMonth: "2027-12", email: "buh@example.test", partnerCode: "RL-0000A", mailOn: false }));
    expect(v.fields.map((f) => f.value)).toEqual(["50", "3", "декабрь 2027", "buh@example.test", null, null]);
    expect(v.invoices.partnerCode).toBe("RL-0000A");
    expect(v.mail.on).toBe(false);
    expect(v.invoices.empty).toBe("Счетов пока нет.");
    expect(v.invoices.rows).toEqual([]);
  });

  it("месяц первого счёта: все двенадцать названий по порядку, кривое — ошибка", () => {
    const names = Array.from({ length: 12 }, (_, i) => monthLabel(`2027-${String(i + 1).padStart(2, "0")}`));
    expect(names).toEqual(["январь 2027", "февраль 2027", "март 2027", "апрель 2027", "май 2027", "июнь 2027", "июль 2027", "август 2027", "сентябрь 2027", "октябрь 2027", "ноябрь 2027", "декабрь 2027"]);
    for (const bad of ["", "2027-00", "2027-13", "2027-1", "27-01", "2027/01", "2027-01-15", "2027-01 ", "январь 2027"]) expect(() => monthLabel(bad), bad).toThrow(RangeError);
  });

  it("почта: годная принимается, кривая — ошибка входа, а не странный экран", () => {
    for (const ok of ["a@b.co", "anna@romashka.example", "a.b+c@mail.example.org"]) expect(isEmail(ok), ok).toBe(true);
    for (const bad of ["", "anna", "anna@", "@romashka.example", "anna@romashka", "anna@@romashka.example", "an na@romashka.example", "anna@romashka.", "anna@.example"]) {
      expect(isEmail(bad), bad).toBe(false);
      expect(() => buildM7PNet(withInput({ email: bad })), bad).toThrow(RangeError);
    }
  });

  it("плохие числа и пустой код партнёра — ошибка входа", () => {
    for (const bad of [0, -5, 1.5, Number.NaN, Number.POSITIVE_INFINITY]) expect(() => buildM7PNet(withInput({ planned: bad })), String(bad)).toThrow(RangeError);
    for (const bad of [1.5, Number.NaN]) expect(() => buildM7PNet(withInput({ day: bad })), String(bad)).toThrow(RangeError);
    expect(() => buildM7PNet(withInput({ partnerCode: "  " }))).toThrow(RangeError);
    expect(() => buildM7PNet(withInput({ firstMonth: "2027-13" }))).toThrow(RangeError);
  });

  it("чистота: вход не меняется, повтор даёт то же самое, вид не делит объекты с константами", () => {
    const frozen = JSON.parse(JSON.stringify(M7_P_NET_INPUT)) as M7PNetInput;
    const before = JSON.stringify(frozen);
    const a = buildM7PNet(frozen);
    const b = buildM7PNet(frozen);
    expect(JSON.stringify(frozen)).toBe(before);
    expect(a).toEqual(b);
    (a as M7PNetView).invoices.rows.length = 0;
    a.fields[0]!.label = "ИЗМЕНЕНО";
    expect(buildM7PNet(M7_P_NET_INPUT).fields[0]!.label).toBe("Планировок в месяц");
    expect(M7_P_NET_EXPECTED.fields[0]!.label).toBe("Планировок в месяц");
  });

  it("у каждой подсказки «?» есть текст; поля без «?» в макете — без подсказки; данные условные, секретов и людей нет", () => {
    const v = buildM7PNet(M7_P_NET_INPUT);
    expect(v.fields.map((f) => [f.label, f.tip !== null])).toEqual([
      ["Планировок в месяц", true], ["Число для счёта", true], ["Первый счёт", false], ["Почта для счетов", true], ["ЭДО · если согласован", false], ["Ваш номер у оператора", false],
    ]);
    expect(Object.values(M7_TIPS).every((t) => t.length > 10)).toBe(true);
    expect(v.demo).toBe("Макет · данные условные");
    const text = JSON.stringify([M7_P_NET_INPUT, M7_P_NET_EXPECTED]);
    expect(text).not.toMatch(/https?:|\/\/|token|secret|password|passwd|api[_-]?key|bearer|\+?\d{10,}/i);
    expect(M7_P_NET_INPUT.email).toMatch(/@[^@]+\.example$/);
  });
});
