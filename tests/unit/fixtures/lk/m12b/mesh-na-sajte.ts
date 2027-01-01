// Z3932 (план Астры №223, тип А): данные состояния m12b/mesh-na-sajte — «Проверка мешей», видна ли модель покупателю.
// Три вида карточки из макета (`maket-vse/vozdukh/m12b/maket.html`, MESHV/MESH): модель на сайте, ещё не на сайте (ждёт «Ок»), не пускаем на сайт (файл тяжелее лимита, P-040 ≤ 5 МБ).
// Вид карточки выводится из входа, а не задаётся: тяжелее лимита → «Не пускаем на сайт» (даже если принята); принята и в лимите → «Модель на сайте»; не принята → «Ещё не на сайте».
// Чистая функция: без базы, сети, часов и диска. Данные условные, как в макете («Макет · данные условные»).

export type MeshNaSajteInput = {
  screen: "m12b";
  state: "mesh-na-sajte";
  /** Лимит веса модели на сайте, целых МБ (P-040: 5). */
  limitMb: number;
  meshes: { tip: string; bajt: number; prinyato: boolean }[];
};

export type MeshKind = "na-sajte" | "zhdet" | "ne-puskaem";

export type MeshCard = {
  kind: MeshKind;
  title: string;
  views: [string, string];
  props: { tip: string; naSajte: { pill: { tone: "ok" | "gr" | "bad"; text: "да" | "нет" }; text: string } };
  hint: string;
  buttons: [string, string];
};

export type MeshNaSajteView = {
  screen: "m12b";
  state: "mesh-na-sajte";
  heading: string;
  lead: string;
  propLabels: { tip: string; naSajte: string };
  cards: MeshCard[];
  counters: { vsego: number; naSajte: number; zhdut: number; nePuskaem: number };
  note: string;
};

const MB = 1024 * 1024;

/** Вес в мегабайтах с одним знаком после запятой: 3 355 443 байт → «3,2». */
export function megabajty(bajt: number): string {
  return (Math.round((bajt / MB) * 10) / 10).toFixed(1).replace(".", ",");
}

export function buildMeshNaSajte(input: MeshNaSajteInput): MeshNaSajteView {
  if (input.screen !== "m12b" || input.state !== "mesh-na-sajte") throw new Error(`mesh-na-sajte: вход не этого состояния (${input.screen}/${input.state})`);
  if (!Number.isInteger(input.limitMb) || input.limitMb < 1) throw new Error(`mesh-na-sajte: лимит — целое число МБ ≥ 1, а не ${input.limitMb}`);
  if (input.meshes.length === 0) throw new Error("mesh-na-sajte: нет ни одной модели — это другое состояние (пусто)");
  const cards = input.meshes.map((m, i): MeshCard => {
    if (m.tip.trim() === "") throw new Error(`mesh-na-sajte: у модели ${i + 1} пустой тип`);
    if (!Number.isInteger(m.bajt) || m.bajt < 1) throw new Error(`mesh-na-sajte: у модели ${i + 1} вес — целое число байт ≥ 1, а не ${m.bajt}`);
    const base = { views: ["Вид 1", "Вид 2"] as [string, string], buttons: ["✓ Ок", "✕ Брак"] as [string, string] };
    if (m.bajt > input.limitMb * MB) {
      return { ...base, kind: "ne-puskaem", title: "Не пускаем на сайт", props: { tip: m.tip, naSajte: { pill: { tone: "bad", text: "нет" }, text: `· ${megabajty(m.bajt)} МБ, лимит ${input.limitMb}` } }, hint: "Нужен файл полегче" };
    }
    if (m.prinyato) {
      return { ...base, kind: "na-sajte", title: "Модель на сайте", props: { tip: m.tip, naSajte: { pill: { tone: "ok", text: "да" }, text: `· ${megabajty(m.bajt)} МБ` } }, hint: "Видна покупателю в 3D" };
    }
    return { ...base, kind: "zhdet", title: "Ещё не на сайте", props: { tip: m.tip, naSajte: { pill: { tone: "gr", text: "нет" }, text: "· ждёт «Ок»" } }, hint: "Появится после «Ок»" };
  });
  const skolko = (k: MeshKind) => cards.filter((c) => c.kind === k).length;
  return {
    screen: "m12b",
    state: "mesh-na-sajte",
    heading: "Проверка мешей",
    lead: "Видна ли модель покупателю",
    propLabels: { tip: "Тип", naSajte: "На сайте" },
    cards,
    counters: { vsego: cards.length, naSajte: skolko("na-sajte"), zhdut: skolko("zhdet"), nePuskaem: skolko("ne-puskaem") },
    note: "Макет · данные условные",
  };
}

/** Условный вход макета: три дивана — принят 3,2 МБ; не принят; принят, но 6,1 МБ при лимите 5. */
export const MESH_NA_SAJTE_INPUT: MeshNaSajteInput = {
  screen: "m12b",
  state: "mesh-na-sajte",
  limitMb: 5,
  meshes: [
    { tip: "Диван", bajt: 3_355_443, prinyato: true },
    { tip: "Диван", bajt: 2_621_440, prinyato: false },
    { tip: "Диван", bajt: 6_396_314, prinyato: true },
  ],
};
