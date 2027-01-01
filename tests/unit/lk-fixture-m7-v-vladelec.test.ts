import { describe, expect, it } from "vitest";
import {
  M7VkhodError,
  VKHOD_VLADELEC,
  sostoyanieVladelec,
  vseStroki,
  type M7Knopka,
  type M7VkhodVladelec,
} from "./fixtures/lk/m7/v-vladelec";

// Z3137 (план Астры, №649): данные состояния «Владелец: компания не выбрана» экрана «Проверка подключения» (макет m7, md5 241fb0d3…).
// Эталон надписей — отдельная копия строк из maket-vse/sverka-en-dannye/izvlecheno.json (m7 → v-vladelec, без левого меню), порядок тот же.
const ETALON_STROKI = [
  "Проверка подключения",
  "Только на тест-сайте. Запросы идут через настоящий API.",
  "Проверять от имени компании",
  "— выберите —",
  "Выберите компанию — кнопки станут активными.",
  "Остаток",
  "Остаток",
  "Загрузить планировку",
  "Файл",
  "Выбрать файл или фото",
  "Номер · необязательно",
  "проверка-<время>",
  "Загрузить планировку",
  "Статус",
  "Сначала загрузите планировку.",
  "Статус",
  "Открыть тур",
  "Открыть тур",
  "Станет активной, когда статус — «Готово».",
  "Макет · данные условные",
  "JPEG, PNG, WebP, PDF или HEIC (фото с iPhone).",
  "Подсказка",
];

function vkhod(izm: Partial<M7VkhodVladelec>): M7VkhodVladelec {
  return { ...VKHOD_VLADELEC, ...izm };
}

function knopki(s: ReturnType<typeof sostoyanieVladelec>): M7Knopka[] {
  return [s.shagi.ostatok.knopka, s.shagi.zagruzka.fajl.knopka, s.shagi.zagruzka.knopka, s.shagi.status.knopka, s.shagi.tur.knopka];
}

describe("m7 · v-vladelec — данные состояния", () => {
  it("по входным данным макета получаются все надписи макета, в том же порядке (22 строки)", () => {
    expect(vseStroki(sostoyanieVladelec())).toEqual(ETALON_STROKI);
    expect(ETALON_STROKI).toHaveLength(22);
  });

  it("компания не выбрана: в поле «— выберите —», подсказка есть, все пять кнопок серые", () => {
    const s = sostoyanieVladelec();
    expect(s.vybor).toEqual({ podpis: "Проверять от имени компании", znachenie: "— выберите —", vybrana: false, podskazka: "Выберите компанию — кнопки станут активными." });
    expect(knopki(s).map((k) => k.podpis)).toEqual(["Остаток", "Выбрать файл или фото", "Загрузить планировку", "Статус", "Открыть тур"]);
    expect(knopki(s).map((k) => k.aktivna)).toEqual([false, false, false, false, false]);
    expect(s.shagi.status.tekst).toBe("Сначала загрузите планировку.");
    expect(s.shagi.tur.podskazka).toBe("Станет активной, когда статус — «Готово».");
  });

  it("предсказуемо: тот же вход → тот же результат, вход не меняется (заморожен)", () => {
    const a = sostoyanieVladelec();
    const b = sostoyanieVladelec(VKHOD_VLADELEC);
    expect(b).toEqual(a);
    expect(Object.isFrozen(VKHOD_VLADELEC)).toBe(true);
    expect(VKHOD_VLADELEC).toEqual({ kompaniya: null, fajl: null, zagruzhennyjNomer: null, statusGotov: false });
    expect(JSON.parse(JSON.stringify(a))).toEqual(a);
  });

  it("выбрали компанию — подсказка пропала, «Остаток» и выбор файла активны, остальные ещё серые", () => {
    const s = sostoyanieVladelec(vkhod({ kompaniya: "ООО «Ромашка»" }));
    expect(s.vybor).toEqual({ podpis: "Проверять от имени компании", znachenie: "ООО «Ромашка»", vybrana: true, podskazka: "" });
    expect(knopki(s).map((k) => k.aktivna)).toEqual([true, true, false, false, false]);
    expect(vseStroki(s)).not.toContain("Выберите компанию — кнопки станут активными.");
  });

  it("файл выбран → «Загрузить планировку» активна; загружено → «Статус»; готово → «Открыть тур»", () => {
    const f = sostoyanieVladelec(vkhod({ kompaniya: "ООО «Ромашка»", fajl: "plan.png" }));
    expect(knopki(f).map((k) => k.aktivna)).toEqual([true, true, true, false, false]);

    const z = sostoyanieVladelec(vkhod({ kompaniya: "ООО «Ромашка»", fajl: "plan.png", zagruzhennyjNomer: "проверка-20261230-2015" }));
    expect(z.shagi.status.tekst).toBe("Планировка проверка-20261230-2015");
    expect(knopki(z).map((k) => k.aktivna)).toEqual([true, true, true, true, false]);

    const g = sostoyanieVladelec(vkhod({ kompaniya: "ООО «Ромашка»", zagruzhennyjNomer: "проверка-20261230-2015", statusGotov: true }));
    expect(g.shagi.tur.knopka.aktivna).toBe(true);
    expect(g.shagi.tur.podskazka).toBe("Откроется в новой вкладке.");
    expect(g.shagi.zagruzka.knopka.aktivna).toBe(false);      // файл не выбран — загрузить нечего
  });

  it("неправильный вход отвергается, а не рисуется молча", () => {
    expect(() => sostoyanieVladelec(vkhod({ fajl: "plan.png" }))).toThrow(M7VkhodError);                 // файл без компании
    expect(() => sostoyanieVladelec(vkhod({ zagruzhennyjNomer: "n1" }))).toThrow(/без выбранной компании/);
    expect(() => sostoyanieVladelec(vkhod({ statusGotov: true }))).toThrow(M7VkhodError);
    expect(() => sostoyanieVladelec(vkhod({ kompaniya: "  " }))).toThrow(/название компании пусто/);
    expect(() => sostoyanieVladelec(vkhod({ kompaniya: "К", fajl: " " }))).toThrow(/имя файла пусто/);
    expect(() => sostoyanieVladelec(vkhod({ kompaniya: "К", zagruzhennyjNomer: "" }))).toThrow(/номер планировки пуст/);
    expect(() => sostoyanieVladelec(vkhod({ kompaniya: "К", statusGotov: true }))).toThrow(/только у загруженной/);
  });
});
