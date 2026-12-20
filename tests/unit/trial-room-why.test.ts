import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// T-try-taimer-2 ч.2в (rab-24, директор router 29.11): подпись комнаты на странице тура /try для отказов `scale_unverified` / `no_window` / `failed` — своя причина простыми словами,
// а не «нет товаров» (`no_products` — как было). Тексты — один источник `TR_WHY`: из него же строка плана `refusalShort`. Исход комнаты у этих кодов по-прежнему `no_products`
// (на нём цвет, кнопки, фильтры) — меняется только текст. Код страницы берём прямо из неё (блок NOFURN). КОНТРОЛЬ «минус»: `TAIMER2B_PAGE=<index.html из 0bf4922f7>` — тесты красные.
type Room = { id: string; furniture_state?: string; furniture_outcome?: string; furniture_code?: string; furniture_text?: string | null; furniture_text_en?: string | null };
type Api = {
  roomOutcome: (id: string) => string | undefined;
  outcomeTxt: (id: string, short: boolean) => string;
  varNoneTxt: (v: { room_id: string }) => string;
  varNoneShort: (v: { room_id: string }) => string;
  refusalShort: (code?: string | null, outcome?: string | null) => string;
  trFitPlan: (id: string, lines: Line[]) => Line[];
};
type Line = { t: string; k: number; a: Record<string, string> };
const html = readFileSync(process.env.TAIMER2B_PAGE || "tools/scout/flat215-demo/index.html", "utf8");
const a = html.indexOf("// NOFURN START"), b = html.indexOf("// NOFURN END");
if (a < 0 || b < a) throw new Error("в странице нет блока NOFURN");
const block = html.slice(a, b);
const page = (rooms: Room[], lang: "ru" | "en" = "ru", geo: Record<string, { openings: { kind: string }[] }> = {}) =>
  new Function("D", "LANG", "roomIdOf", "trRebuilding", `${block};return {roomOutcome,outcomeTxt,varNoneTxt,varNoneShort,refusalShort,trFitPlan};`)(
    { trial: { flags: ["neural_plan_v1"] }, apartment_rooms: rooms, rooms_geo: geo, variants: [{ id: "v", room_id: rooms[0]!.id, items: [{}] }] },
    lang, (v: { room_id?: string }) => String((v && v.room_id) || "living"), () => false) as Api;

const WHY = {
  scale_unverified: { ruS: "не смогли проверить размеры", enS: "couldn’t verify the sizes", ruL: "Не смогли проверить размеры комнаты по плану", enL: "We couldn’t verify the room sizes from the plan" },
  no_window: { ruS: "нет окна", enS: "no window", ruL: "В комнате нет окна — мебель не расставили", enL: "The room has no window, so we didn’t place furniture" },
  failed: { ruS: "что-то пошло не так", enS: "something went wrong", ruL: "Мебель не получилось расставить", enL: "We couldn’t place the furniture" },
  opus_empty: { ruS: "мебели в комнате нет", enS: "no furniture in the room", ruL: "Мебели в комнате нет: лестница, проходная или пустая комната", enL: "No furniture in this room: stairs, a passage or an empty room" },
} as const;
const CODES = Object.keys(WHY) as (keyof typeof WHY)[];
const NO_PRODUCTS_TEXT = ["нет товаров", "Подходящей мебели не нашлось", "no products", "No matching furniture found"];

describe("подпись комнаты-отказа: своя причина, не «нет товаров»", () => {
  for (const code of CODES) {
    it(`${code}: коротко (под комнатой) и длинно (карточка), RU и EN`, () => {
      const R: Room[] = [{ id: "living", furniture_state: "refused", furniture_outcome: code }];
      const ru = page(R, "ru"), en = page(R, "en");
      expect(ru.roomOutcome("living")).toBe("no_products");   // исход тот же: цвет, кнопки, фильтры не тронуты
      expect(ru.outcomeTxt("living", true)).toBe(WHY[code].ruS);
      expect(ru.outcomeTxt("living", false)).toBe(WHY[code].ruL);
      expect(en.outcomeTxt("living", true)).toBe(WHY[code].enS);
      expect(en.outcomeTxt("living", false)).toBe(WHY[code].enL);
      for (const t of [ru.outcomeTxt("living", true), ru.outcomeTxt("living", false), en.outcomeTxt("living", true), en.outcomeTxt("living", false)]) {
        for (const bad of NO_PRODUCTS_TEXT) expect(t).not.toBe(bad);
      }
      const v = { room_id: "living" };
      expect(ru.varNoneShort(v)).toBe(WHY[code].ruS);   // карточка варианта и надпись на плане идут тем же путём
      expect(ru.varNoneTxt(v)).toBe(WHY[code].ruL);
    });
  }
  it("код может прийти и в `furniture_code`, и в `furniture_state` (прежние слова сборщика) — подпись та же", () => {
    expect(page([{ id: "living", furniture_code: "no_window" }]).outcomeTxt("living", true)).toBe("нет окна");
    expect(page([{ id: "living", furniture_state: "failed" }], "en").outcomeTxt("living", true)).toBe("something went wrong");
  });
  it("лист 5 владельца (17.12): исход `failed` + код `opus_empty` (нейросеть не дала в комнате мебели) — «мебели в комнате нет», не «что-то пошло не так»", () => {
    const R: Room[] = [{ id: "living", furniture_state: "refused", furniture_outcome: "failed", furniture_code: "opus_empty", furniture_text: "Не удалось подобрать мебель для этой комнаты." }];
    const ru = page(R, "ru"), en = page(R, "en");
    expect(ru.roomOutcome("living")).toBe("no_products");
    expect(ru.outcomeTxt("living", true)).toBe(WHY.opus_empty.ruS);
    expect(ru.outcomeTxt("living", false)).toBe(WHY.opus_empty.ruL);
    expect(en.outcomeTxt("living", true)).toBe(WHY.opus_empty.enS);
    expect(en.outcomeTxt("living", false)).toBe(WHY.opus_empty.enL);
    expect(page([{ id: "living", furniture_outcome: "failed" }]).outcomeTxt("living", true)).toBe("что-то пошло не так");   // настоящий сбой — прежний текст
  });
  it("текст сборщика не заменяет причину: у `scale_unverified` свой текст страницы, а не `furniture_text`", () => {
    const R: Room[] = [{ id: "living", furniture_outcome: "scale_unverified", furniture_text: "Нет подходящих товаров согласно действующим шаблонам.", furniture_text_en: "No suitable products." }];
    expect(page(R, "ru").outcomeTxt("living", false)).toBe(WHY.scale_unverified.ruL);
    expect(page(R, "en").outcomeTxt("living", false)).toBe(WHY.scale_unverified.enL);
  });
  it("`no_products` — «нет товаров» как было (коротко и длинно, RU и EN)", () => {
    const R: Room[] = [{ id: "living", furniture_state: "refused", furniture_outcome: "no_products" }];
    expect(page(R, "ru").outcomeTxt("living", true)).toBe("нет товаров");
    expect(page(R, "ru").outcomeTxt("living", false)).toBe("Подходящей мебели не нашлось");
    expect(page(R, "en").outcomeTxt("living", true)).toBe("no products");
    expect(page(R, "en").outcomeTxt("living", false)).toBe("No matching furniture found");
  });
  it("прочие подписи не тронуты: нет места, не разобрана, не обставляется", () => {
    const p = page([{ id: "a", furniture_outcome: "no_space" }, { id: "b", furniture_outcome: "not_readable" }, { id: "c", furniture_outcome: "not_furnished" }]);
    expect(p.outcomeTxt("a", true)).toBe("нет места");
    expect(p.outcomeTxt("b", true)).toBe("не разобрана");
    expect(p.outcomeTxt("c", true)).toBe("не обставляется");
  });
});

// Z94 (Hqr0D3hd): товары есть, а комната мала — человек читает, что не помещается, а не «нет товаров». Такие туры опубликованы с исходом `no_products` и точным кодом
describe("не помещается — не «нет товаров»", () => {
  const door = { kind: "door" }, window = { kind: "window" };
  const at = (code: string, openings: { kind: string }[], lang: "ru" | "en" = "ru") =>
    page([{ id: "living", furniture_state: "refused", furniture_outcome: "no_products", furniture_code: code }], lang, { living: { openings } });
  const CASES = [
    ["living_core_small", "диван не помещается", "the sofa doesn’t fit"],
    ["room_too_small", "кровать не помещается", "the bed doesn’t fit"],
    ["bed_no_fit", "кровать не помещается", "the bed doesn’t fit"],
  ] as const;
  const cap = (s: string) => s[0]!.toUpperCase() + s.slice(1);
  it.each(CASES)("%s: коротко, в окне комнаты и в строке плана — RU и EN", (code, ru, en) => {
    for (const [lang, t] of [["ru", ru], ["en", en]] as const) {
      const p = at(code, [door, window], lang);
      expect(p.roomOutcome("living")).toBe("no_space");
      expect(p.outcomeTxt("living", true)).toBe(t);
      expect(p.outcomeTxt("living", false)).toBe(cap(t));
      expect(p.varNoneShort({ room_id: "living" })).toBe(t);
      expect(p.refusalShort(code, "no_products")).toBe(t);
      const lines = p.trFitPlan("living", [{ t: "Гостиная", k: 1, a: {} }, { t, k: 0.85, a: { fill: "#000", "data-refused": "1" } }]);
      const j = t.lastIndexOf(" ");
      expect(lines.map((l) => l.t)).toEqual(["Гостиная", t.slice(0, j), t.slice(j + 1)]);   // одна дверь — без «проходная»
      expect(lines[2]!.a["data-hvost"]).toBe("1");
    }
  });
  it("две двери или проём — «комната проходная»", () => {
    expect(at("living_core_small", [door, window, door]).outcomeTxt("living", false)).toBe("Диван не помещается: комната проходная");
    expect(at("living_core_small", [door, { kind: "opening" }], "en").outcomeTxt("living", false)).toBe("The sofa doesn’t fit: walk-through room");
    const p = at("living_core_small", [door, door]);
    expect(p.trFitPlan("living", [{ t: "диван не помещается", k: 0.85, a: {} }]).map((l) => l.t)).toEqual(["диван не", "помещается", "проходная"]);
  });
  it("настоящее «нет товаров» остаётся: кода «мало места» нет", () => {
    const p = at("no_products", [door, door]);
    expect(p.outcomeTxt("living", true)).toBe("нет товаров");
    expect(p.trFitPlan("living", [{ t: "нет товаров", k: 0.85, a: {} }])).toHaveLength(1);
  });
  it("обставленная комната не становится отказом из-за старого кода", () => {
    const p = page([{ id: "living", furniture_outcome: "furnished", furniture_code: "bed_no_fit" }]);
    expect(p.roomOutcome("living")).toBe("furnished");
  });
});

describe("план: вторая половина фразы не остаётся без первой", () => {
  it("`planTypo` ставит строку с `data-hvost` только вместе с предыдущей", () => {
    const typo = html.slice(html.indexOf("function planTypo("), html.indexOf("const B=box(z,rows)", html.indexOf("function planTypo(")));
    expect(typo).toContain("x.hasAttribute('data-hvost'))return");
    expect(typo).toContain("t[i+1].hasAttribute('data-hvost')?[i,i+1]:[i]");
  });
});

describe("один источник текстов причин", () => {
  it("подпись комнаты и строка плана (`refusalShort`) дают одно и то же — RU и EN", () => {
    for (const code of CODES) for (const lang of ["ru", "en"] as const) {
      const p = page([{ id: "living", furniture_outcome: code }], lang);
      expect(p.refusalShort(code, code)).toBe(p.outcomeTxt("living", true));
    }
  });
  it("в блоке NOFURN каждый короткий текст записан один раз (второго списка рядом с `refusalShort` нет)", () => {
    const count = (s: string) => block.split(`'${s}'`).length - 1;   // в кавычках: «нет окна» входит и в длинный текст
    for (const code of CODES) for (const t of [WHY[code].ruS, WHY[code].enS]) expect(count(t), t).toBe(1);
  });
});
