import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { DOK_EXPECTED, DOK_INPUT, DOK_SECTIONS, DOK_SHOWN, buildDokRazdelyView, type DokInput } from "./fixtures/lk/m1/dok-razdely";

// Z3918 (план Астры, задача 238, тип А): состояние «Инструкция — оглавление открыто» (dok-razdely) экрана M1 — данные собираются из известных входных, результат предсказуем и совпадает со строками макета.
// Без браузера, базы и сети. Что проверяется: (1) вид из входных данных равен записанному вручную ожидаемому; (2) КАЖДАЯ строка состояния из maket-vse/sverka-en-dannye/izvlecheno.json
// (ключ m1, состояние dok-razdely, без меню) есть в виде столько раз, сколько в макете, лишних слов нет; (3) оглавление раскрыто: стрелка «▴», 16 разделов, один текущий — в выпадающем списке и в боковом;
// (4) «остальные N разделов», подсветка, адрес методов и ссылка считаются по входным, а не зашиты; (5) закрытое оглавление (это `dok`) и негодные входные — отказ; (6) повторный вызов даёт то же,
// входные данные не меняются; (7) в файле данных нет настоящих ключей, паролей, почт и часов.

/** Строки состояния dok-razdely экрана M1 из izvlecheno.json (`m1.states["dok-razdely"]`, без `menu: true`), по порядку на странице. */
const MAKET_STRINGS = [
  "Инструкция для программиста", "Ссылка для программиста — входить не нужно.", "Ссылка для программиста", "remont-lab.online/partner/api", "Копировать ссылку",
  "Быстрый старт", "Хватит пяти минут и программы", "curl", ". Файл с планировкой (JPEG, PNG, WebP, PDF или фото с iPhone) подойдёт любой.",
  "Шаг 1. Получите доступ для сайта.", "Кабинет партнёра → «Подключение сайта» → «Создать доступ». Новый партнёр получает тестовый доступ", "rl_test_…", ". Он показывается один раз, сразу сохраните его.",
  "Шаг 2. Проверьте, что доступ работает.", "Запросите лимит:",
  'export API=https://rem-lab.online/api/partner/v1 export KEY=rl_test_… curl "$API/limit" \\ -H "Authorization: Bearer $KEY"',
  "Шаг 3. Отправьте планировку.", "Файл и свой номер этой планировки (", "externalRef", ", любой, но без личных данных):",
  'curl -X POST "$API/plans" \\ -H "Authorization: Bearer $KEY" \\ -F externalRef=flat-1024 \\ -F file=@plan.pdf',
  "Примеры кода", "Готовые запросы на трёх языках — копируются кнопкой «Копировать».", "curl", "Node.js", "Python",
  "Все методы", "Адрес у всех один:", "https://rem-lab.online/api/partner/v1", ". Доступ передаётся в заголовке", "Authorization",
  "GET /limit", "Показывает, сколько планировок осталось", "POST /plans", "Отправляет планировку", "GET /plans/{id}", "Показывает статус планировки и ссылку на 3D-тур",
  "GET /plans/{id}/vector", "Отдаёт чертёж: JSON или SVG", "POST /plans/{id}/extend", "Продлевает хранение тура ещё на 365 дней",
  "POST /ping", "Просит у нас пробное сообщение на ваш адрес", "GET /proba, POST /proba", "Проверяют связь большими файлами",
  "Дальше — остальные 13 разделов, как в боевой инструкции", "Макет · данные условные",
] as const;
/** Чего в izvlecheno.json нет, а в макете есть (maket.html: `TOC`, `DOCBODY`): 16 названий разделов — в раскрытом списке и в боковом оглавлении — и подпись «Разделы» ×2 со стрелкой «▴». */
const FROM_MAKET_HTML = [...DOK_SECTIONS, ...DOK_SECTIONS, "Разделы", "Разделы", "▴"] as const;
/** 16 названий разделов — переписаны руками из макета (vozdukh/m1/maket.html, строка 98, `const SEC = [...]`), НЕ из DOK_SECTIONS: порядок и написание (с «ё») сверяются с макетом (круг 2, вердикт r21). */
const RAZDELY_MAKET = [
  "Быстрый старт", "Примеры кода", "Все методы", "Подключение и доступ", "Как идёт одна планировка", "Отправить планировку", "Статус планировки", "Продлить тур",
  "Чертёж", "Сообщения на ваш адрес", "Лимит и ограничения", "Ошибки", "Данные и срок хранения", "Проверка связи", "Версии", "Частые вопросы",
] as const;

/** Все строки вида (кроме видов частей и блоков), по порядку; пробелы и переводы строк схлопнуты, как в izvlecheno.json. */
const leaves = (v: unknown, out: string[] = []): string[] => {
  if (typeof v === "string") out.push(v.replace(/\s+/g, " ").trim());
  else if (Array.isArray(v)) for (const x of v) leaves(x, out);
  else if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) if (k !== "t" && k !== "kind") leaves(x, out);
  return out;
};
/** Сверка как мультимножеств: чего не хватает и что лишнее, с учётом повторов. */
function diff(have: string[], want: readonly string[]): { missing: string[]; extra: string[] } {
  const rest = [...have];
  const missing: string[] = [];
  for (const s of want) {
    const i = rest.indexOf(s);
    if (i < 0) missing.push(s);
    else rest.splice(i, 1);
  }
  return { missing, extra: rest };
}
const clone = <T,>(x: T): T => structuredClone(x);
const deepFreeze = <T,>(x: T): T => {
  if (x && typeof x === "object") for (const v of Object.values(x)) deepFreeze(v);
  return Object.freeze(x);
};
const withInput = (patch: (i: DokInput) => void): DokInput => {
  const i = clone(DOK_INPUT);
  patch(i);
  return i;
};
const SOURCE = readFileSync(path.join(process.cwd(), "tests/unit/fixtures/lk/m1/dok-razdely.ts"), "utf8");

describe("состояние dok-razdely экрана M1: вид из входных данных", () => {
  it("вид из известных входных данных равен ожидаемому, записанному вручную по макету", () => {
    expect(buildDokRazdelyView(DOK_INPUT)).toEqual(DOK_EXPECTED);
  });

  it("каждая строка состояния из макета есть в виде столько раз, сколько в макете, и других строк нет", () => {
    const { missing, extra } = diff(leaves(buildDokRazdelyView(DOK_INPUT)), [...MAKET_STRINGS, ...FROM_MAKET_HTML]);
    expect(missing).toEqual([]);
    expect(extra).toEqual([]);
  });

  it("оглавление раскрыто: стрелка «▴», 16 разделов по порядку, один текущий — «Быстрый старт»; боковое оглавление то же", () => {
    const v = buildDokRazdelyView(DOK_INPUT);
    expect(v.toc.open).toBe(true);
    expect(v.toc.arrow).toBe("▴");
    expect(v.toc.items.map((i) => i.label)).toEqual([...DOK_SECTIONS]);
    expect(v.toc.items.map((i) => i.label)).toEqual([...RAZDELY_MAKET]);            // порядок и написание — как в макете, а не как в константе фикстуры
    expect(v.sideToc.items.map((i) => i.label)).toEqual([...RAZDELY_MAKET]);
    expect(DOK_EXPECTED.toc.items.map((i) => i.label)).toEqual([...RAZDELY_MAKET]);
    expect(DOK_EXPECTED.sideToc.items.map((i) => i.label)).toEqual([...RAZDELY_MAKET]);
    expect([...DOK_SECTIONS]).toEqual([...RAZDELY_MAKET]);
    expect(v.toc.items).toHaveLength(16);
    expect(v.toc.items.filter((i) => i.current).map((i) => i.label)).toEqual(["Быстрый старт"]);
    expect(v.sideToc.items).toEqual(v.toc.items);
    expect(v.sideToc.items).not.toBe(v.toc.items); // отдельные массивы: правка одного не портит другой
  });

  it("на странице три карточки — те, что в макете, по порядку; под ними «остальные 13 разделов»", () => {
    const v = buildDokRazdelyView(DOK_INPUT);
    expect(v.cards.map((c) => c.title)).toEqual([...DOK_SHOWN]);
    expect(v.more).toBe("Дальше — остальные 13 разделов, как в боевой инструкции");
    const methods = v.cards[2]!.blocks.find((b) => b.kind === "methods");
    expect(methods && methods.kind === "methods" ? methods.rows.length : 0).toBe(7);
  });
});

describe("состояние dok-razdely: всё считается по входным данным, а не зашито", () => {
  it("подсветка текущего раздела — по номеру: любой из 16; только один", () => {
    for (const current of [0, 1, 7, 15]) {
      const v = buildDokRazdelyView(withInput((i) => (i.current = current)));
      expect(v.toc.items.map((x) => x.current).filter(Boolean)).toHaveLength(1);
      expect(v.toc.items[current]!.current).toBe(true);
      expect(v.sideToc.items[current]!.current).toBe(true);
    }
  });

  it("«остальные N разделов» = всего разделов − 3 показанных", () => {
    const more = (extra: string[]) => buildDokRazdelyView(withInput((i) => (i.sections = [...DOK_SECTIONS, ...extra]))).more;
    expect(more([])).toBe("Дальше — остальные 13 разделов, как в боевой инструкции");
    expect(more(["Х1", "Х2", "Х3", "Х4"])).toBe("Дальше — остальные 17 разделов, как в боевой инструкции");
    const fewer = buildDokRazdelyView(withInput((i) => (i.sections = DOK_SECTIONS.slice(0, 4))));
    expect(fewer.more).toBe("Дальше — остальные 1 разделов, как в боевой инструкции");
    expect(fewer.toc.items).toHaveLength(4);
  });

  it("адрес методов из входных идёт в кодовый блок и в «Все методы»; ссылка для программиста и список методов — тоже", () => {
    const v = buildDokRazdelyView(
      withInput((i) => {
        i.apiBase = "https://api.example.test/v9";
        i.shareUrl = "example.test/docs";
        i.methods = [{ route: "GET /x", what: "Делает икс" }];
      }),
    );
    const all = leaves(v).join("|");
    expect(all).toContain("export API=https://api.example.test/v9 export KEY");
    expect(all).not.toContain("rem-lab.online");
    expect(v.cards[2]!.blocks[0]).toEqual({ kind: "p", parts: [{ t: "text", v: "Адрес у всех один:" }, { t: "code", v: "https://api.example.test/v9" }, { t: "text", v: ". Доступ передаётся в заголовке" }, { t: "code", v: "Authorization" }] });
    expect(v.cards[2]!.blocks[1]).toEqual({ kind: "methods", rows: [{ route: "GET /x", what: "Делает икс" }] });
    expect(v.share.url).toBe("example.test/docs");
  });

  it("кодовые блоки сохраняют строки и отступы: переводы строк и «\\» на месте", () => {
    const pre = buildDokRazdelyView(DOK_INPUT).cards[0]!.blocks.filter((b) => b.kind === "pre");
    expect(pre).toHaveLength(2);
    expect(pre[0]!.kind === "pre" && pre[0]!.text.split("\n")).toEqual(["export API=https://rem-lab.online/api/partner/v1", "export KEY=rl_test_…", 'curl "$API/limit" \\', '  -H "Authorization: Bearer $KEY"']);
    expect(pre[1]!.kind === "pre" && pre[1]!.text.split("\n")).toHaveLength(4);
  });

  it("повторный вызов даёт то же, входные данные не меняются, вид — новый объект", () => {
    const input = deepFreeze(clone(DOK_INPUT));
    const a = buildDokRazdelyView(input);
    const b = buildDokRazdelyView(input);
    expect(a).toEqual(b);
    expect(a).not.toBe(b);
    expect(a.cards).not.toBe(b.cards);
    expect(input).toEqual(DOK_INPUT);
    a.toc.items[0]!.label = "испорчено";
    a.cards[2]!.blocks.push({ kind: "buttons", labels: ["x"] });
    expect(buildDokRazdelyView(input).toc.items[0]!.label).toBe("Быстрый старт");
    expect(DOK_EXPECTED.toc.items[0]!.label).toBe("Быстрый старт");
    expect(DOK_EXPECTED.cards[2]!.blocks).toHaveLength(2);
  });

  it("вид не зависит от часов: при любой подменённой дате результат тот же", () => {
    const real = Date.now;
    try {
      for (const t of [0, 1_767_225_600_000, 4_102_444_800_000]) {
        Date.now = () => t;
        expect(buildDokRazdelyView(DOK_INPUT)).toEqual(DOK_EXPECTED);
      }
    } finally {
      Date.now = real;
    }
  });
});

describe("состояние dok-razdely: не это состояние — отказ с причиной", () => {
  it("оглавление закрыто — это `dok`", () => {
    expect(() => buildDokRazdelyView(withInput((i) => (i.tocOpen = false)))).toThrow(/состояние dok/);
  });

  it("разделов не больше показанных, повторы названий, первые три не те", () => {
    expect(() => buildDokRazdelyView(withInput((i) => (i.sections = [...DOK_SHOWN])))).toThrow(/должно быть больше/);
    expect(() => buildDokRazdelyView(withInput((i) => (i.sections = [...DOK_SECTIONS, "Ошибки"])))).toThrow(/повторяются/);
    expect(() => buildDokRazdelyView(withInput((i) => (i.sections = ["Все методы", "Быстрый старт", "Примеры кода", "Ещё"])))).toThrow(/раздел 1 должен быть/);
  });

  it("текущего раздела нет (−1, 16, дробный), адрес не https, методов нет — отказ", () => {
    for (const current of [-1, 16, 1.5]) expect(() => buildDokRazdelyView(withInput((i) => (i.current = current))), String(current)).toThrow(/текущего раздела/);
    expect(() => buildDokRazdelyView(withInput((i) => (i.apiBase = "http://rem-lab.online/api/partner/v1")))).toThrow(/https/);
    expect(() => buildDokRazdelyView(withInput((i) => (i.methods = [])))).toThrow(/методов пуст/);
  });
});

describe("файл данных dok-razdely", () => {
  it("без настоящих ключей, паролей, почт, телефонов, адресов машин и часов; ключ — только заготовка rl_test_…", () => {
    expect(SOURCE).not.toMatch(/[\w.+-]+@[\w-]+\.[\w.]+/); // почта
    expect(SOURCE).not.toMatch(/\+?\d[\d\s()-]{9,}\d/); // телефон
    expect(SOURCE).not.toMatch(/\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b/); // адрес машины
    expect(SOURCE).not.toMatch(/rl_(live|test)_[A-Za-z0-9]{4,}/); // настоящий ключ: после rl_test_ только «…»
    expect(SOURCE).not.toMatch(/sk-[A-Za-z0-9]{10,}|password|пароль|secret/i);
    expect(SOURCE).not.toMatch(/Bearer (?!\$KEY)/); // «Bearer» — только с заготовкой $KEY
    expect(SOURCE).not.toMatch(/Date\.now|new Date|Math\.random|performance\.now|fetch\(|process\.env/);
  });
});
