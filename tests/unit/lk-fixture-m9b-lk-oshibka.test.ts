import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { OSHIBKA_EXPECTED, OSHIBKA_INPUT, OSHIBKA_REASONS, OSHIBKA_ROLES, buildOshibkaView, type OshibkaInput } from "./fixtures/lk/m9b/lk-oshibka";

// Z3275 (план Астры, задача 187, тип А): состояние «Ошибка списка» экрана M9b — данные собираются из известных входных, результат предсказуем и совпадает со строками макета.
// Без браузера, базы и сети. Что проверяется: (1) вид из входных данных равен записанному вручную ожидаемому; (2) КАЖДАЯ строка состояния из maket-vse/sverka-en-dannye/izvlecheno.json
// (ключ m9b, состояние lk-oshibka, без меню) есть в виде и лишних слов в виде нет; (3) причина сбоя и роль на вид не влияют, вид не зависит от времени и вызова; (4) под плашкой нет таблицы,
// счётчика, пустого состояния и нижней строки; (5) негодные входные данные (успешная загрузка, чужая роль, неизвестная причина) — отказ, а не тихий вид; (6) в файле данных нет секретов и часов.

/** Строки состояния lk-oshibka экрана M9b из izvlecheno.json (`m9b.states["lk-oshibka"]`, без `menu: true`), по порядку на странице. */
const MAKET_STRINGS = ["Подключение сайта", "Где открывается окно с квартирой.", "Список не загрузился.", "Окно на сайтах работает как раньше.", "Обновить", "Макет · данные условные"] as const;
/** Строки других состояний M9b (таблица, пустое, кнопка чата): в ошибке их быть не должно. */
const FOREIGN_STRINGS = ["Сайты для окна", "3 сайта", "Сайтов пока нет", "Написать в чат", "Сайты меняет администратор RemLab.", "Убрать", "Повторить", "mebel-yug.ru"];

/** Все строки вида, по порядку. */
const leaves = (v: unknown, out: string[] = []): string[] => {
  if (typeof v === "string") out.push(v);
  else if (Array.isArray(v)) for (const x of v) leaves(x, out);
  else if (v && typeof v === "object") for (const x of Object.values(v)) leaves(x, out);
  return out;
};
const clone = <T,>(x: T): T => structuredClone(x);
const deepFreeze = <T,>(x: T): T => {
  if (x && typeof x === "object") for (const v of Object.values(x)) deepFreeze(v);
  return Object.freeze(x);
};
const SOURCE = readFileSync(path.join(process.cwd(), "tests/unit/fixtures/lk/m9b/lk-oshibka.ts"), "utf8");

describe("состояние lk-oshibka экрана M9b: вид из входных данных", () => {
  it("вид из известных входных данных равен ожидаемому, записанному вручную по макету", () => {
    expect(buildOshibkaView(OSHIBKA_INPUT)).toEqual(OSHIBKA_EXPECTED);
  });

  it("каждая строка состояния из макета есть в виде, и других строк в виде нет", () => {
    const have = leaves(buildOshibkaView(OSHIBKA_INPUT));
    expect(MAKET_STRINGS.filter((s) => !have.includes(s))).toEqual([]);
    expect(have.filter((s) => !(MAKET_STRINGS as readonly string[]).includes(s))).toEqual([]);
    expect(have).toHaveLength(MAKET_STRINGS.length); // каждая строка ровно один раз
  });

  it("плашка: жирная фраза и пояснение — отдельно; кнопка повторной загрузки называется «Обновить», не «Повторить» (это слово — у состояния ad-oshibka)", () => {
    const v = buildOshibkaView(OSHIBKA_INPUT);
    expect(v.alert).toEqual({ lead: "Список не загрузился.", rest: "Окно на сайтах работает как раньше." });
    expect(v.retry.label).toBe("Обновить");
  });

  it("под плашкой ничего из обычного вида: нет таблицы, счётчика, пустого состояния и нижней строки; и ни одной строки соседних состояний", () => {
    const v = buildOshibkaView(OSHIBKA_INPUT);
    expect([v.sites, v.count, v.empty, v.footer]).toEqual([null, null, null, null]);
    const have = leaves(v);
    for (const s of FOREIGN_STRINGS) expect(have, s).not.toContain(s);
  });
});

describe("состояние lk-oshibka: результат предсказуем", () => {
  it("причина сбоя партнёру не показывается: для каждой причины вид один и тот же, без кодов и технических слов", () => {
    for (const reason of OSHIBKA_REASONS) {
      const v = buildOshibkaView({ ...OSHIBKA_INPUT, load: { ok: false, reason } });
      expect(v, reason).toEqual(OSHIBKA_EXPECTED);
      for (const s of leaves(v)) expect(s, `${reason}: «${s}»`).not.toMatch(/\d|error|ошибк|undefined|null|server|timeout|network|50\d/i);
    }
  });

  it("вид одинаков для всех трёх ролей, которым доступен экран", () => {
    expect(OSHIBKA_ROLES).toEqual(["owner", "company_admin", "programmer"]);
    for (const role of OSHIBKA_ROLES) expect(buildOshibkaView({ ...OSHIBKA_INPUT, role }), role).toEqual(OSHIBKA_EXPECTED);
  });

  it("повторный вызов даёт то же, входные данные не меняются, вид — новый объект (правка вида не портит данные)", () => {
    const input = deepFreeze(clone(OSHIBKA_INPUT));
    const a = buildOshibkaView(input);
    const b = buildOshibkaView(input);
    expect(a).toEqual(b);
    expect(a).not.toBe(b);
    expect(input).toEqual(OSHIBKA_INPUT);
    a.alert.lead = "испорчено";
    expect(buildOshibkaView(input).alert.lead).toBe("Список не загрузился.");
    expect(OSHIBKA_EXPECTED.alert.lead).toBe("Список не загрузился.");
  });

  it("вид не зависит от часов: при любой подменённой дате результат тот же", () => {
    const real = Date.now;
    try {
      for (const t of [0, 1_767_225_600_000, 4_102_444_800_000]) {
        Date.now = () => t;
        expect(buildOshibkaView(OSHIBKA_INPUT)).toEqual(OSHIBKA_EXPECTED);
      }
    } finally {
      Date.now = real;
    }
  });
});

describe("состояние lk-oshibka: негодные входные данные — отказ", () => {
  it("успешная загрузка — не ошибка: вид не собирается", () => {
    const ok = { role: "owner", load: { ok: true, reason: "server" } } as unknown as OshibkaInput;
    expect(() => buildOshibkaView(ok)).toThrow(/только из неудачной загрузки/);
    expect(() => buildOshibkaView({ role: "owner" } as unknown as OshibkaInput)).toThrow();
  });

  it("роль, которой экран недоступен, и неизвестная роль — отказ", () => {
    for (const role of ["realtor", "manager", "accountant", "private", "hacker", ""]) {
      expect(() => buildOshibkaView({ ...OSHIBKA_INPUT, role } as unknown as OshibkaInput), role).toThrow(/не видит/);
    }
  });

  it("неизвестная причина сбоя — отказ (а не тот же вид молча)", () => {
    expect(() => buildOshibkaView({ ...OSHIBKA_INPUT, load: { ok: false, reason: "magic" } } as unknown as OshibkaInput)).toThrow(/неизвестна/);
  });
});

describe("файл данных lk-oshibka", () => {
  it("без секретов, почт, телефонов, ключей и часов", () => {
    expect(SOURCE).not.toMatch(/[\w.+-]+@[\w-]+\.[\w.]+/); // почта
    expect(SOURCE).not.toMatch(/\+?\d[\d\s()-]{9,}\d/); // телефон
    expect(SOURCE).not.toMatch(/sk-[A-Za-z0-9]{10,}|api[_-]?key|token|secret|password|пароль|Bearer /i);
    expect(SOURCE).not.toMatch(/Date\.now|new Date|Math\.random|performance\.now|fetch\(|process\.env/); // ни часов, ни случайных чисел, ни сети в самом файле
  });
});
