// Z3932 (план Астры №223): данные состояния m12b/mesh-na-sajte («Проверка мешей» — видна ли модель покупателю) собираются из известных входных, вид предсказуем.
// Ожидаемый вид — литерал ниже (не вывод функции). Строки экрана сверены с `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ m12b, mesh-na-sajte, без меню) — список IZVLECHENO скопирован оттуда.
import { describe, expect, it } from "vitest";
import { MESH_NA_SAJTE_INPUT, buildMeshNaSajte, megabajty, type MeshNaSajteInput, type MeshNaSajteView } from "./fixtures/lk/m12b/mesh-na-sajte";

const EXPECTED: MeshNaSajteView = {
  screen: "m12b",
  state: "mesh-na-sajte",
  heading: "Проверка мешей",
  lead: "Видна ли модель покупателю",
  propLabels: { tip: "Тип", naSajte: "На сайте" },
  cards: [
    { kind: "na-sajte", title: "Модель на сайте", views: ["Вид 1", "Вид 2"], props: { tip: "Диван", naSajte: { pill: { tone: "ok", text: "да" }, text: "· 3,2 МБ" } }, hint: "Видна покупателю в 3D", buttons: ["✓ Ок", "✕ Брак"] },
    { kind: "zhdet", title: "Ещё не на сайте", views: ["Вид 1", "Вид 2"], props: { tip: "Диван", naSajte: { pill: { tone: "gr", text: "нет" }, text: "· ждёт «Ок»" } }, hint: "Появится после «Ок»", buttons: ["✓ Ок", "✕ Брак"] },
    { kind: "ne-puskaem", title: "Не пускаем на сайт", views: ["Вид 1", "Вид 2"], props: { tip: "Диван", naSajte: { pill: { tone: "bad", text: "нет" }, text: "· 6,1 МБ, лимит 5" } }, hint: "Нужен файл полегче", buttons: ["✓ Ок", "✕ Брак"] },
  ],
  counters: { vsego: 3, naSajte: 1, zhdut: 1, nePuskaem: 1 },
  note: "Макет · данные условные",
};

/** Текст состояния из izvlecheno.json (m12b → mesh-na-sajte, без строк меню), по порядку; подписи картинок «Вид 1/2» в izvlecheno идут в конце — здесь отдельно. */
const IZVLECHENO = [
  "Проверка мешей", "Видна ли модель покупателю",
  "Модель на сайте", "Тип", "Диван", "На сайте", "да", "· 3,2 МБ", "Видна покупателю в 3D", "✓ Ок", "✕ Брак",
  "Ещё не на сайте", "Тип", "Диван", "На сайте", "нет", "· ждёт «Ок»", "Появится после «Ок»", "✓ Ок", "✕ Брак",
  "Не пускаем на сайт", "Тип", "Диван", "На сайте", "нет", "· 6,1 МБ, лимит 5", "Нужен файл полегче", "✓ Ок", "✕ Брак",
  "Макет · данные условные",
];
const IZVLECHENO_IMG = ["Вид 1", "Вид 2", "Вид 1", "Вид 2", "Вид 1", "Вид 2"];

/** Текст, который человек увидит, в порядке страницы (без подписей картинок). */
const visible = (v: MeshNaSajteView): string[] => [
  v.heading, v.lead,
  ...v.cards.flatMap((c) => [c.title, v.propLabels.tip, c.props.tip, v.propLabels.naSajte, c.props.naSajte.pill.text, c.props.naSajte.text, c.hint, ...c.buttons]),
  v.note,
];
const inp = (): MeshNaSajteInput => structuredClone(MESH_NA_SAJTE_INPUT);
const deepFreeze = <T,>(x: T): T => {
  if (x && typeof x === "object") for (const v of Object.values(x)) deepFreeze(v);
  return Object.freeze(x);
};
const MB = 1024 * 1024;

describe("m12b/mesh-na-sajte: вид из известных входных", () => {
  it("совпадает с литералом ожидаемого вида", () => {
    expect(buildMeshNaSajte(MESH_NA_SAJTE_INPUT)).toEqual(EXPECTED);
  });

  it("текст экрана — ровно строки izvlecheno.json и в том же порядке; подписи картинок — тоже", () => {
    const v = buildMeshNaSajte(MESH_NA_SAJTE_INPUT);
    expect(visible(v)).toEqual(IZVLECHENO);
    expect(v.cards.flatMap((c) => c.views)).toEqual(IZVLECHENO_IMG);
  });

  it("воспроизводимо: два вызова дают равный результат, замороженный вход не меняется", () => {
    const frozen = deepFreeze(inp());
    const a = buildMeshNaSajte(frozen);
    const b = buildMeshNaSajte(frozen);
    expect(a).toEqual(b);
    expect(a).not.toBe(b);
    expect(frozen).toEqual(MESH_NA_SAJTE_INPUT);
  });
});

describe("m12b/mesh-na-sajte: вид карточки выводится из входа", () => {
  it("порядок карточек — как во входе", () => {
    const i = inp();
    i.meshes.reverse();
    expect(buildMeshNaSajte(i).cards.map((c) => c.kind)).toEqual(["ne-puskaem", "zhdet", "na-sajte"]);
  });

  it("тяжелее лимита — «Не пускаем», даже если модель принята или не принята", () => {
    for (const prinyato of [true, false]) {
      const c = buildMeshNaSajte({ ...inp(), meshes: [{ tip: "Кресло", bajt: 7 * MB, prinyato }] }).cards[0]!;
      expect(c.kind).toBe("ne-puskaem");
      expect(c.props.naSajte).toEqual({ pill: { tone: "bad", text: "нет" }, text: "· 7,0 МБ, лимит 5" });
    }
  });

  it("граница лимита: ровно 5 МБ — ещё на сайте, на 1 байт больше — нет", () => {
    const k = (bajt: number) => buildMeshNaSajte({ ...inp(), meshes: [{ tip: "Диван", bajt, prinyato: true }] }).cards[0]!.kind;
    expect(k(5 * MB)).toBe("na-sajte");
    expect(k(5 * MB + 1)).toBe("ne-puskaem");
  });

  it("лимит берётся из входа: при лимите 7 файл 6,1 МБ на сайте", () => {
    const v = buildMeshNaSajte({ ...inp(), limitMb: 7 });
    expect(v.cards.map((c) => c.kind)).toEqual(["na-sajte", "zhdet", "na-sajte"]);
    expect(v.cards[2]!.props.naSajte.text).toBe("· 6,1 МБ");
    expect(buildMeshNaSajte({ ...inp(), limitMb: 6 }).cards[2]!.props.naSajte.text).toBe("· 6,1 МБ, лимит 6");
  });

  it("не принята и в лимите — «Ещё не на сайте», вес не показывается", () => {
    const c = buildMeshNaSajte({ ...inp(), meshes: [{ tip: "Стол", bajt: 1 * MB, prinyato: false }] }).cards[0]!;
    expect([c.kind, c.title, c.props.tip, c.props.naSajte.text, c.hint]).toEqual(["zhdet", "Ещё не на сайте", "Стол", "· ждёт «Ок»", "Появится после «Ок»"]);
  });

  it("счётчики — по видам карточек", () => {
    const i = inp();
    i.meshes.push({ tip: "Стул", bajt: 100, prinyato: true }, { tip: "Шкаф", bajt: 9 * MB, prinyato: false });
    expect(buildMeshNaSajte(i).counters).toEqual({ vsego: 5, naSajte: 2, zhdut: 1, nePuskaem: 2 });
  });

  it("вес — один знак после запятой, запятая, округление до десятых", () => {
    expect(megabajty(3_355_443)).toBe("3,2");
    expect(megabajty(6_396_314)).toBe("6,1");
    expect(megabajty(5 * MB)).toBe("5,0");
    expect(megabajty(1)).toBe("0,0");
    expect(megabajty(Math.round(2.96 * MB))).toBe("3,0");
    expect(megabajty(12 * MB + Math.round(0.44 * MB))).toBe("12,4");
  });
});

describe("m12b/mesh-na-sajte: вход не из этого состояния — ошибка", () => {
  const bad: [string, (i: MeshNaSajteInput) => void, RegExp][] = [
    ["другой экран", (i) => ((i as { screen: string }).screen = "m12"), /не этого состояния/],
    ["другое состояние", (i) => ((i as { state: string }).state = "razmetka-vopros"), /не этого состояния/],
    ["лимит 0", (i) => (i.limitMb = 0), /лимит/],
    ["лимит дробный", (i) => (i.limitMb = 5.5), /лимит/],
    ["нет моделей", (i) => (i.meshes = []), /нет ни одной модели/],
    ["пустой тип", (i) => (i.meshes[1]!.tip = "  "), /модели 2 пустой тип/],
    ["вес 0", (i) => (i.meshes[0]!.bajt = 0), /модели 1 вес/],
    ["вес дробный", (i) => (i.meshes[2]!.bajt = 1.5), /модели 3 вес/],
  ];
  for (const [name, spoil, re] of bad) {
    it(name, () => {
      const i = inp();
      spoil(i);
      expect(() => buildMeshNaSajte(i)).toThrow(re);
    });
  }
});
