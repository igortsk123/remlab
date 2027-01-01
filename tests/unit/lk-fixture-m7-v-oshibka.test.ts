// Z3136 (план Астры №646, тип А, M7, состояние v-oshibka): данные состояния собираются из известных входных, результат предсказуем.
// Ожидаемый вид — литерал из макета (maket-vse/vozdukh/m7) и из izvlecheno.json (ключ m7, v-oshibka), не вывод самой функции.
import { describe, expect, it } from "vitest";
import {
  M7_ERRORS,
  M7_V_OSHIBKA_EXPECTED,
  M7_V_OSHIBKA_INPUT,
  buildM7VOshibka,
  errorAnswer,
  formatMb,
  type M7VOshibkaInput,
  type M7VOshibkaView,
} from "@/tests/unit/fixtures/lk/m7/v-oshibka";

const withInput = (rest: Partial<M7VOshibkaInput>): M7VOshibkaInput => ({ ...M7_V_OSHIBKA_INPUT, ...rest });

/** Видимые подписи страницы по порядку сверху вниз; «сырой ответ» — одной строкой, как в izvlecheno.json (переводы строк там слиты пробелом). */
function labelsOf(v: M7VOshibkaView): string[] {
  const oneLine = (s: string): string => s.replace(/\s+/g, " ");
  const out: string[] = [v.title, v.lead, v.whoLabel, v.who, v.limit.title, v.limit.button.label, v.limit.answer.text, v.limit.answer.rawSummary, oneLine(v.limit.answer.raw)];
  out.push(v.upload.title, v.upload.fileLabel, v.upload.pick.label);
  if (v.upload.fileNote) out.push(v.upload.fileNote);
  out.push(v.upload.numberLabel, v.upload.numberPlaceholder, v.upload.button.label);
  if (v.upload.answer) out.push(v.upload.answer.text, v.upload.answer.rawSummary, oneLine(v.upload.answer.raw));
  out.push(v.status.title, v.status.note, v.status.button.label, v.tour.title, v.tour.button.label, v.tour.note, v.demo, v.tip.text, v.tip.ariaLabel);
  return out;
}

// Подписи страницы (без меню) из maket-vse/sverka-en-dannye/izvlecheno.json, m7 → v-oshibka, menu=false, по порядку.
const IZVLECHENO_M7_V_OSHIBKA = [
  "Проверка подключения", "Только на тест-сайте. Запросы идут через настоящий API.", "Проверяем от имени", "ООО «Ромашка»",
  "Остаток", "Остаток", "Работа с компанией остановлена — новые планировки не принимаются.", "Показать сырой ответ", 'HTTP 403 { "error": "company_stopped" }',
  "Загрузить планировку", "Файл", "Выбрать файл или фото", "Файл выбран · 2,4 МБ", "Номер · необязательно", "проверка-<время>", "Загрузить планировку",
  "Этот номер уже занят. Впишите другой или оставьте поле пустым.", "Показать сырой ответ", 'HTTP 409 { "error": "ref_conflict" }',
  "Статус", "Сначала загрузите планировку.", "Статус", "Открыть тур", "Открыть тур", "Станет активной, когда статус — «Готово».", "Макет · данные условные",
  "JPEG, PNG, WebP, PDF или HEIC (фото с iPhone).", "Подсказка",
];

describe("Z3136: M7, состояние v-oshibka — данные состояния", () => {
  it("из входных данных макета собирается ровно ожидаемый вид (литерал)", () => {
    expect(buildM7VOshibka(M7_V_OSHIBKA_INPUT)).toEqual(M7_V_OSHIBKA_EXPECTED);
  });

  it("подписи совпадают с извлечённым из макета по тексту и по порядку", () => {
    expect(labelsOf(buildM7VOshibka(M7_V_OSHIBKA_INPUT))).toEqual(IZVLECHENO_M7_V_OSHIBKA);
    expect(labelsOf(M7_V_OSHIBKA_EXPECTED)).toEqual(IZVLECHENO_M7_V_OSHIBKA);
  });

  it("два ответа-ошибки: «Остаток» — 403 компания остановлена, «Загрузить» — 409 номер занят; сырой ответ — два кода в двух строках", () => {
    const v = buildM7VOshibka(M7_V_OSHIBKA_INPUT);
    expect(v.limit.answer).toMatchObject({ tone: "error", raw: 'HTTP 403\n{ "error": "company_stopped" }' });
    expect(v.upload.answer).toMatchObject({ tone: "error", raw: 'HTTP 409\n{ "error": "ref_conflict" }' });
    expect(v.limit.answer.text).not.toBe(v.upload.answer?.text);
    expect(M7_ERRORS).toEqual({
      company_stopped: { status: 403, text: "Работа с компанией остановлена — новые планировки не принимаются." },
      ref_conflict: { status: 409, text: "Этот номер уже занят. Впишите другой или оставьте поле пустым." },
    });
  });

  it("кнопки: «Остаток» и выбор файла доступны, «Загрузить планировку» — главная и доступна (файл выбран), «Статус» и «Открыть тур» закрыты после ошибки", () => {
    const v = buildM7VOshibka(M7_V_OSHIBKA_INPUT);
    expect([v.limit.button, v.upload.pick, v.upload.button, v.status.button, v.tour.button].map((b) => [b.label, b.kind, b.disabled])).toEqual([
      ["Остаток", "secondary", false],
      ["Выбрать файл или фото", "secondary", false],
      ["Загрузить планировку", "primary", false],
      ["Статус", "secondary", true],
      ["Открыть тур", "secondary", true],
    ]);
  });

  it("другие входные дают предсказуемо другой вид: другая компания, коды ответов поменяны местами, файл 10 МБ", () => {
    const v = buildM7VOshibka(withInput({ company: "ООО «Тюльпан»", limitError: "ref_conflict", uploadError: "company_stopped", fileMb: 10 }));
    expect(v.who).toBe("ООО «Тюльпан»");
    expect(v.limit.answer.text).toBe(M7_ERRORS.ref_conflict.text);
    expect(v.limit.answer.raw).toBe('HTTP 409\n{ "error": "ref_conflict" }');
    expect(v.upload.answer?.text).toBe(M7_ERRORS.company_stopped.text);
    expect(v.upload.answer?.raw).toBe('HTTP 403\n{ "error": "company_stopped" }');
    expect(v.upload.fileNote).toBe("Файл выбран · 10,0 МБ");
    expect(labelsOf(v)).not.toContain("ООО «Ромашка»");
  });

  it("без выбранного файла: строки «Файл выбран» нет, «Загрузить планировку» закрыта; без ответа на загрузку блока ошибки у шага 2 нет", () => {
    const v = buildM7VOshibka(withInput({ fileMb: null, uploadError: null }));
    expect(v.upload.fileNote).toBeNull();
    expect(v.upload.button).toEqual({ label: "Загрузить планировку", kind: "primary", disabled: true });
    expect(v.upload.answer).toBeNull();
    expect(labelsOf(v).some((t) => t.startsWith("Файл выбран"))).toBe(false);
    expect(v.limit.answer.tone).toBe("error");   // ответ на «Остаток» остаётся
  });

  it("размер файла: запятая и одна цифра после неё; ноль, минус и не число — ошибка, а не «NaN МБ»", () => {
    expect([0.1, 2.4, 2.44, 10].map(formatMb)).toEqual(["0,1 МБ", "2,4 МБ", "2,4 МБ", "10,0 МБ"]);
    for (const bad of [0, -1, Number.NaN, Number.POSITIVE_INFINITY]) {
      expect(() => formatMb(bad), String(bad)).toThrow(RangeError);
      expect(() => buildM7VOshibka(withInput({ fileMb: bad })), String(bad)).toThrow(RangeError);
    }
  });

  it("плохие входные: пустая компания и неизвестный код ошибки — ошибка, а не пустой экран", () => {
    expect(() => buildM7VOshibka(withInput({ company: "   " }))).toThrow(RangeError);
    expect(() => errorAnswer("unknown" as never)).toThrow(RangeError);
    expect(() => buildM7VOshibka(withInput({ limitError: "boom" as never }))).toThrow(RangeError);
  });

  it("чистота: вход не меняется, повтор даёт то же самое, вид не делит объекты с таблицей ошибок", () => {
    const frozen = JSON.parse(JSON.stringify(M7_V_OSHIBKA_INPUT)) as M7VOshibkaInput;
    const before = JSON.stringify(frozen);
    const a = buildM7VOshibka(frozen);
    const b = buildM7VOshibka(frozen);
    expect(JSON.stringify(frozen)).toBe(before);
    expect(a).toEqual(b);
    a.limit.answer.text = "ИЗМЕНЕНО";
    expect(M7_ERRORS.company_stopped.text).toBe("Работа с компанией остановлена — новые планировки не принимаются.");
    expect(buildM7VOshibka(M7_V_OSHIBKA_INPUT).limit.answer.text).toBe("Работа с компанией остановлена — новые планировки не принимаются.");
  });

  it("данные условные: секретов, ссылок, телефонов и настоящих людей нет", () => {
    const text = JSON.stringify([M7_V_OSHIBKA_INPUT, M7_V_OSHIBKA_EXPECTED, M7_ERRORS]);
    expect(text).not.toMatch(/@|https?:|\/\/|token|secret|password|passwd|api[_-]?key|bearer|\+?\d{10,}/i);
  });
});
