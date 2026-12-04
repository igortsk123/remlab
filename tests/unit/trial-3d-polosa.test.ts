import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// ПОЛОСА «ЗАГРУЗИТЕ 2D-ПЛАН» НА ТУРЕ ПО 3D-КАРТИНКЕ (try-mesto-plana-01 Ш0б, макет Б T-20261204-23; владелец TG 4870/4872, 5163). Флаг `sheet_3d`
// ставит `try_etazhi.build_result` (tests/floorplan/test_try_etazhi.py). Страница: настоящий код `index.html` между метками TR 3D на заглушках;
// ключ `k` — настоящая строка `trKey` страницы (у покупателя и по `buyer=1` ключа нет).
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const a = html.indexOf("// TR 3D START");
const src = a < 0 ? "" : html.slice(a, html.indexOf("// TR 3D END", a));
const trKeyLines = ["const trBuyer=", "const trKey="].map((p) => html.split("\n").find((l) => l.startsWith(p)) ?? "").join("\n");

type El = { id: string; className: string; innerHTML: string; parentNode: unknown; nextSibling: unknown };
function tour(o: { flags?: string[]; search?: string; en?: boolean; trial?: boolean; times?: number }): El[] {
  const added: El[] = [];
  const head: El = { id: "hmHd", className: "", innerHTML: "", nextSibling: "next", parentNode: { insertBefore: (el: El, before: unknown) => { if (before === "next") added.push(el); } } };
  const document = {
    getElementById: (id: string) => (id === "hmHd" ? head : added.find((e) => e.id === id) ?? null),
    createElement: (): El => ({ id: "", className: "", innerHTML: "", parentNode: null, nextSibling: null }),
  };
  const stubs: Record<string, unknown> = {
    document, D: o.flags ? { trial: { flags: o.flags } } : { trial: {} }, TR_EN: () => !!o.en, TRIAL: () => o.trial ?? true,
    location: { search: o.search ?? `?k=${"K".repeat(22)}` },
  };
  const names = Object.keys(stubs);
  const f = new Function(...names, `${trKeyLines}\n${src}\nreturn tr3dBar;`)(...names.map((n) => stubs[n])) as () => void;
  for (let i = 0; i < (o.times ?? 1); i++) f();
  return added;
}

describe("тур: полоса «загрузите 2D-план» по 3D-картинке", () => {
  it("код найден на странице и зовётся из шапки тура", () => {
    expect(src).toContain("function tr3dBar()");
    expect(trKeyLines).toContain("trBuyer()");
    expect(html).toMatch(/trFurnish\(TRB\.want\|\|'\*'\);\}\);\n {2}tr3dBar\(\);\n\}/);
  });
  it("класс и номер полосы свои: на странице другого правила с этим классом нет (`.tr-3d` уже занят значком на фото — полоса уезжала под шапку)", () => {
    expect(html.match(/^\.tr-plan2d\{/gm)).toHaveLength(1);
    expect(html.match(/class="[^"]*\btr-plan2d\b/g)).toBeNull();
    expect(html.match(/id="trPlan2d"/g)).toBeNull();
  });
  it("загрузивший, RU: одна полоса сразу под шапкой, текст макета, кнопка ведёт на /try", () => {
    const added = tour({ flags: ["etazhi_reader", "sheet_3d"], times: 3 });
    const bar = added[0]!, rest = added.slice(1);
    expect(rest).toEqual([]);
    expect(bar.id).toBe("trPlan2d");
    expect(bar.className).toBe("tr-plan2d");
    expect(bar.innerHTML).toBe('<span>Для уточнения размеров рекомендуем загрузить 2D-план</span><a class="btn" href="/try?lang=ru">Загрузить 2D-план</a>');
  });
  it("загрузивший, EN", () => {
    expect(tour({ flags: ["sheet_3d"], en: true })[0]!.innerHTML)
      .toBe('<span>To refine the sizes, we recommend uploading a 2D floor plan</span><a class="btn" href="/try?lang=en">Upload a 2D plan</a>');
  });
  it("покупатель (ссылка без ключа или buyer=1) и обычное /demo — полосы нет", () => {
    expect(tour({ flags: ["sheet_3d"], search: "" })).toEqual([]);
    expect(tour({ flags: ["sheet_3d"], search: "?quiz=1" })).toEqual([]);
    expect(tour({ flags: ["sheet_3d"], search: `?k=${"K".repeat(22)}&buyer=1` })).toEqual([]);
    expect(tour({ flags: ["sheet_3d"], trial: false })).toEqual([]);
  });
  it("не 3D (флага нет, пакет без флагов) — полосы нет", () => {
    expect(tour({ flags: ["etazhi_reader"] })).toEqual([]);
    expect(tour({})).toEqual([]);
  });
});
