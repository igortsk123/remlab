// Z3132 (план Астры №634, тип А, M7, состояние «Ключ подставлен» d-podstavlen): данные состояния собираются из известных входных, результат предсказуем.
// Ожидаемый вид — литерал из макета (maket-vse/vozdukh/m7) и из izvlecheno.json (ключ m7, d-podstavlen), не вывод самой функции.
import { describe, expect, it } from "vitest";
import {
  M7_D_PODSTAVLEN_EXPECTED,
  M7_D_PODSTAVLEN_INPUT,
  M7_KEY_MASK_PX,
  M7_TOC,
  buildM7DPodstavlen,
  joinAnd,
  plural,
  type M7DPodstavlenInput,
  type M7DPodstavlenView,
} from "@/tests/unit/fixtures/lk/m7/d-podstavlen";

const withInput = (rest: Partial<M7DPodstavlenInput>): M7DPodstavlenInput => ({ ...M7_D_PODSTAVLEN_INPUT, ...rest });

/** Видимые подписи страницы по порядку сверху вниз (без меню и без оглавления), как их выгружает izvlecheno.json при 375: в коде — по кускам без одиночных кавычек и «\». */
function labelsOf(v: M7DPodstavlenView): string[] {
  const out: string[] = [v.title, v.lead.before, v.lead.link, v.what.heading, v.what.text, v.quickStart.heading];
  for (const s of v.quickStart.steps) out.push(`${s.n}. ${s.title}`, s.note);
  out.push(v.examples.heading, v.examples.keybar.title, v.examples.keybar.note, v.examples.keybar.action, ...v.examples.tabs.map((t) => t.label));
  for (const l of v.examples.code) {
    for (const p of l.parts) {
      if (p.kind === "key") continue;
      const t = p.text.trim();
      if (t && t !== '"' && t !== "\\") out.push(t);
    }
  }
  out.push(...v.examples.buttons.map((b) => b.label), v.methods.heading, v.methods.text, v.demo);
  return out;
}

// Подписи страницы (без меню) из maket-vse/sverka-en-dannye/izvlecheno.json, m7 → d-podstavlen, menu=false, по порядку.
const IZVLECHENO_M7_D_PODSTAVLEN = [
  "Инструкция для программиста", "Для вашего программиста, ссылка без входа:", "rem-lab.online/partner/api", "Что это", "Вы отправляете планировку — мы строим 3D-тур.", "Быстрый старт",
  "1. Отправить планировку", "Файл плана → номер задания", "2. Дождаться готовности", "Раз в 30 секунд, обычно 4–10 минут", "3. Забрать тур и чертёж", "Ссылка на тур и чертёж (SVG)",
  "4. Если ошибка", "Код и подсказка; 429 и 503 — повторить позже", "Примеры кода", "Ключ подставлен", "· до закрытия вкладки", "Убрать ключ", "cURL", "Python", "JavaScript", "PHP", "C#",
  "# Шаг 1 — отправить планировку; ответ — номер задания", "API=", '"https://api.rem-lab.online/partner/v1"', "KEY=", "curl -s -X POST", '"$API/plans"', "-H", '"Authorization: Bearer $KEY"',
  "-F", '"file=@plan.pdf"', "-F", '"externalRef=flat-1024"', "# Шаг 2 — спрашиваем статус раз в 30 секунд", "curl -s -H", '"Authorization: Bearer $KEY"', '"$API/plans/$ID"',
  "Копировать", "Скачать primer.sh", "Все языки · .zip", "Все методы", "Отправить, статус, продлить, чертёж, лимит, проверка связи.", "Макет · данные условные",
];
const IZVLECHENO_M7_D_PODSTAVLEN_TIP = "Запуск: bash primer.sh plan.pdf flat-1024. Нужны curl и jq.";

describe("Z3132: M7, состояние d-podstavlen — данные состояния", () => {
  it("из входных данных макета собирается ровно ожидаемый вид (литерал)", () => {
    expect(buildM7DPodstavlen(M7_D_PODSTAVLEN_INPUT)).toEqual(M7_D_PODSTAVLEN_EXPECTED);
  });

  it("подписи совпадают с извлечённым из макета по тексту и по порядку; подсказка — тоже", () => {
    expect(labelsOf(buildM7DPodstavlen(M7_D_PODSTAVLEN_INPUT))).toEqual(IZVLECHENO_M7_D_PODSTAVLEN);
    expect(labelsOf(M7_D_PODSTAVLEN_EXPECTED)).toEqual(IZVLECHENO_M7_D_PODSTAVLEN);
    expect(buildM7DPodstavlen(M7_D_PODSTAVLEN_INPUT).examples.tip).toBe(IZVLECHENO_M7_D_PODSTAVLEN_TIP);
  });

  it("ключ подставлен, но закрыт: в коде одна плашка без текста, значения ключа нигде нет", () => {
    const v = buildM7DPodstavlen(M7_D_PODSTAVLEN_INPUT);
    const keys = v.examples.code.flatMap((l) => l.parts).filter((p) => p.kind === "key");
    expect(keys).toEqual([{ kind: "key", masked: true, widthPx: 96 }]);
    expect(M7_KEY_MASK_PX).toBe(96);
    expect(Object.keys(keys[0]!)).toEqual(["kind", "masked", "widthPx"]);
    const json = JSON.stringify(v);
    expect(json).not.toContain("ВАШ_КЛЮЧ");
    expect(v.examples.keybar).toEqual({ mode: "fill", title: "Ключ подставлен", note: "· до закрытия вкладки", action: "Убрать ключ" });
  });

  it("пример кода: десять строк, подсвечены ровно три (отправка), пустые — 4-я и 8-я", () => {
    const code = buildM7DPodstavlen(M7_D_PODSTAVLEN_INPUT).examples.code;
    expect(code.length).toBe(10);
    expect(code.flatMap((l, i) => (l.hl ? [i] : []))).toEqual([4, 5, 6]);
    expect(code.flatMap((l, i) => (l.parts.length === 0 ? [i] : []))).toEqual([3, 7]);
    expect(code.filter((l) => l.parts.some((p) => p.kind === "comment")).length).toBe(2);
  });

  it("быстрый старт: четыре шага, активен только первый", () => {
    const steps = buildM7DPodstavlen(M7_D_PODSTAVLEN_INPUT).quickStart.steps;
    expect(steps.map((s) => s.n)).toEqual(["1", "2", "3", "4"]);
    expect(steps.map((s) => s.active)).toEqual([true, false, false, false]);
  });

  it("вкладки языков: пять, открыта cURL; другая открытая вкладка — только она", () => {
    expect(buildM7DPodstavlen(M7_D_PODSTAVLEN_INPUT).examples.tabs.map((t) => [t.label, t.active])).toEqual([["cURL", true], ["Python", false], ["JavaScript", false], ["PHP", false], ["C#", false]]);
    expect(buildM7DPodstavlen(withInput({ activeLanguage: 4 })).examples.tabs.map((t) => t.active)).toEqual([false, false, false, false, true]);
  });

  it("кнопки: «Копировать» главная, две остальные обычные; имя примера берётся из входных", () => {
    expect(buildM7DPodstavlen(M7_D_PODSTAVLEN_INPUT).examples.buttons).toEqual([
      { label: "Копировать", kind: "primary" },
      { label: "Скачать primer.sh", kind: "secondary" },
      { label: "Все языки · .zip", kind: "secondary" },
    ]);
    expect(buildM7DPodstavlen(withInput({ script: "example.sh" })).examples.buttons[1]!.label).toBe("Скачать example.sh");
  });

  it("оглавление: 16 разделов из макета, выделен «Примеры кода»; другой индекс — выделен другой", () => {
    const toc = buildM7DPodstavlen(M7_D_PODSTAVLEN_INPUT).toc;
    expect(toc.label).toBe("Разделы");
    expect(toc.items.length).toBe(16);
    expect(toc.items.map((i) => i.label)).toEqual([...M7_TOC]);
    expect(toc.items.filter((i) => i.active).map((i) => i.label)).toEqual(["Примеры кода"]);
    expect(M7_TOC[0]).toBe("Быстрый старт");
    expect(M7_TOC[15]).toBe("Частые вопросы");
    expect(buildM7DPodstavlen(withInput({ tocActive: 15 })).toc.items.filter((i) => i.active).map((i) => i.label)).toEqual(["Частые вопросы"]);
  });

  it("другие входные дают предсказуемо другой вид: файл, номер, адрес, период, срок, коды, методы", () => {
    const v = buildM7DPodstavlen(withInput({
      host: "example.example/api", apiBase: "https://api.example.example/v2", file: "dom.png", externalRef: "ref-7", script: "demo.sh",
      pollSec: 1, etaMinutes: [2, 5], retryCodes: [429], methods: ["Отправить", "статус"],
    }));
    expect(v.lead.link).toBe("example.example/api");
    expect(v.examples.tip).toBe("Запуск: bash demo.sh dom.png ref-7. Нужны curl и jq.");
    expect(v.quickStart.steps[1]!.note).toBe("Раз в 1 секунду, обычно 2–5 минут");
    expect(v.quickStart.steps[3]!.note).toBe("Код и подсказка; 429 — повторить позже");
    expect(v.methods.text).toBe("Отправить, статус.");
    const texts = v.examples.code.flatMap((l) => l.parts).flatMap((p) => (p.kind === "key" ? [] : [p.text]));
    expect(texts).toContain('"https://api.example.example/v2"');
    expect(texts).toContain('"file=@dom.png"');
    expect(texts).toContain('"externalRef=ref-7"');
    expect(texts).toContain("# Шаг 2 — спрашиваем статус раз в 1 секунду");
  });

  it("склонение «секунду / секунды / секунд»: 1, 2, 4, 5, 11, 12, 14, 21, 22, 30, 100, 101", () => {
    const f = (n: number) => plural(n, ["секунду", "секунды", "секунд"]);
    expect([1, 2, 4, 5, 11, 12, 14, 21, 22, 30, 100, 101].map(f)).toEqual([
      "секунду", "секунды", "секунды", "секунд", "секунд", "секунд", "секунд", "секунду", "секунды", "секунд", "секунд", "секунду",
    ]);
    expect(f(0)).toBe("секунд");
    expect(buildM7DPodstavlen(withInput({ pollSec: 21 })).quickStart.steps[1]!.note).toBe("Раз в 21 секунду, обычно 4–10 минут");
    expect(buildM7DPodstavlen(withInput({ pollSec: 12 })).quickStart.steps[1]!.note).toBe("Раз в 12 секунд, обычно 4–10 минут");
    expect(buildM7DPodstavlen(withInput({ pollSec: 3 })).examples.code[8]!.parts[0]).toEqual({ kind: "comment", text: "# Шаг 2 — спрашиваем статус раз в 3 секунды" });
  });

  // Z3897 (мутант D43 из приёмки Z3132): верхняя граница срока — от 5 до 20 минут включительно. «1–4 минуты» и «2–3 минуты» — ошибка, «1–5» — можно.
  it("срок «от–до»: верхняя граница 5…20 включительно; «1–4 минуты» — ошибка, «1–5» и «1–20» — верно собираются, «1–21» — ошибка", () => {
    for (const eta of [[1, 2], [1, 3], [1, 4], [2, 3], [2, 4], [3, 4]] as [number, number][]) {
      expect(() => buildM7DPodstavlen(withInput({ etaMinutes: eta })), `срок ${eta.join("–")}`).toThrow(RangeError);
    }
    expect(buildM7DPodstavlen(withInput({ etaMinutes: [1, 5] })).quickStart.steps[1]!.note).toBe("Раз в 30 секунд, обычно 1–5 минут");
    expect(buildM7DPodstavlen(withInput({ etaMinutes: [1, 20] })).quickStart.steps[1]!.note).toBe("Раз в 30 секунд, обычно 1–20 минут");
    expect(() => buildM7DPodstavlen(withInput({ etaMinutes: [1, 21] }))).toThrow(RangeError);
    expect(() => buildM7DPodstavlen(withInput({ etaMinutes: [0, 10] }))).toThrow(RangeError);
    expect(buildM7DPodstavlen(withInput({ etaMinutes: [1, 10] })).quickStart.steps[1]!.note).toBe("Раз в 30 секунд, обычно 1–10 минут");
    expect(() => buildM7DPodstavlen(withInput({ etaMinutes: [10, 10] }))).toThrow(RangeError);
    expect(buildM7DPodstavlen(withInput({ etaMinutes: [9, 10] })).quickStart.steps[1]!.note).toBe("Раз в 30 секунд, обычно 9–10 минут");
  });

  it("список кодов: один, два, три", () => {
    expect([joinAnd([429]), joinAnd([429, 503]), joinAnd([429, 503, 504])]).toEqual(["429", "429 и 503", "429, 503 и 504"]);
    expect(buildM7DPodstavlen(withInput({ retryCodes: [429, 503, 504] })).quickStart.steps[3]!.note).toBe("Код и подсказка; 429, 503 и 504 — повторить позже");
    expect(() => joinAnd([])).toThrow(RangeError);
  });

  it("плохие входные — ошибка, а не кривая страница", () => {
    const bad: Partial<M7DPodstavlenInput>[] = [
      { host: " " }, { apiBase: "" }, { file: "" }, { externalRef: " " }, { script: "" },
      { pollSec: 0 }, { pollSec: -5 }, { pollSec: 1.5 }, { pollSec: Number.NaN },
      { etaMinutes: [0, 10] }, { etaMinutes: [10, 10] }, { etaMinutes: [11, 10] }, { etaMinutes: [4, 4] }, { etaMinutes: [4, 21] }, { etaMinutes: [1.5, 10] },
      { retryCodes: [] }, { retryCodes: [99] }, { retryCodes: [600] }, { retryCodes: [429.5] },
      { languages: [] }, { languages: ["cURL", " "] }, { methods: [] }, { methods: ["статус", ""] },
      { activeLanguage: -1 }, { activeLanguage: 5 }, { activeLanguage: 1.5 }, { tocActive: -1 }, { tocActive: 16 },
    ];
    for (const b of bad) expect(() => buildM7DPodstavlen(withInput(b)), JSON.stringify(b)).toThrow(RangeError);
    expect(() => plural(-1, ["a", "b", "c"])).toThrow(RangeError);
    expect(() => plural(1.5, ["a", "b", "c"])).toThrow(RangeError);
  });

  it("чистота: вход не меняется, повтор даёт то же самое, вид не делит объекты с оглавлением", () => {
    const frozen = JSON.parse(JSON.stringify(M7_D_PODSTAVLEN_INPUT)) as M7DPodstavlenInput;
    const before = JSON.stringify(frozen);
    const a = buildM7DPodstavlen(frozen);
    const b = buildM7DPodstavlen(frozen);
    expect(JSON.stringify(frozen)).toBe(before);
    expect(a).toEqual(b);
    a.toc.items[0]!.label = "ИЗМЕНЕНО";
    a.quickStart.steps[0]!.title = "ИЗМЕНЕНО";
    expect(M7_TOC[0]).toBe("Быстрый старт");
    expect(buildM7DPodstavlen(M7_D_PODSTAVLEN_INPUT)).toEqual(M7_D_PODSTAVLEN_EXPECTED);
  });

  it("данные условные: единственный адрес — из макета, ключей, паролей, телефонов и почты нет", () => {
    const text = JSON.stringify([M7_D_PODSTAVLEN_INPUT, M7_D_PODSTAVLEN_EXPECTED]).replaceAll("https://api.rem-lab.online/partner/v1", "");
    expect(text).not.toMatch(/\w@\w|https?:|\/\/|token|secret|password|passwd|api[_-]?key|bearer\s+[a-z0-9]|\+?\d{10,}/i);
    expect(JSON.stringify(M7_D_PODSTAVLEN_INPUT)).not.toMatch(/ВАШ_КЛЮЧ|key|ключ/i);
  });
});
