import { readFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";
import { ZHDI_PAGE_MAX_MS, zhdiOff, zhdiPageJs } from "@/lib/trial/zhdi-stranica";

// Z49: страница агента `/try/<id>?k=…` — «Пожалуйста, подождите…» с первой отрисовки, без белой «Загрузка…» (владелец TG 6755–6757).
const KEY = "A".repeat(22);

function run(js: string, search: string) {
  const classes = new Set<string>(), attrs: Record<string, string> = {}, timers: { fn: () => void; ms: number }[] = [];
  const documentElement = {
    classList: { add: (c: string) => classes.add(c), remove: (c: string) => classes.delete(c), contains: (c: string) => classes.has(c) },
    setAttribute: (n: string, v: string) => { attrs[n] = v; },
  };
  new Function("document", "location", "setTimeout", js)({ documentElement }, { search }, (fn: () => void, ms: number) => timers.push({ fn, ms }));
  return { classes, attrs, timers };
}

describe("скрипт заглушки страницы агента", () => {
  it("ключ правки из 22 знаков → класс zhdi; язык ru без атрибута, en — data-zl", () => {
    const ru = run(zhdiPageJs("ru"), `?k=${KEY}&lang=ru`), en = run(zhdiPageJs("en"), `?lang=en&k=${KEY}`);
    expect(ru.classes.has("zhdi")).toBe(true); expect(ru.attrs["data-zl"]).toBeUndefined();
    expect(en.classes.has("zhdi")).toBe(true); expect(en.attrs["data-zl"]).toBe("en");
  });
  it("без ключа, с коротким или длинным ключом — заглушки нет (покупатель, лендинг)", () => {
    for (const q of ["", "?lang=ru", "?k=abc", `?k=${KEY}x`, `?kk=${KEY}`]) expect(run(zhdiPageJs("ru"), q).classes.has("zhdi"), q).toBe(false);
  });
  it("страховка: через 15 с заглушка снимается сама", () => {
    const r = run(zhdiPageJs("ru"), `?k=${KEY}`);
    expect(r.timers).toHaveLength(1); expect(r.timers[0]!.ms).toBe(ZHDI_PAGE_MAX_MS); expect(ZHDI_PAGE_MAX_MS).toBe(15000);
    r.timers[0]!.fn(); expect(r.classes.has("zhdi")).toBe(false);
  });
  it("zhdiOff снимает класс с <html>; на сервере (без document) — не падает", () => {
    expect(() => zhdiOff()).not.toThrow();
    const classes = new Set(["zhdi"]);
    vi.stubGlobal("document", { documentElement: { classList: { remove: (c: string) => classes.delete(c) } } });
    zhdiOff(); expect(classes.has("zhdi")).toBe(false);
    vi.unstubAllGlobals();
  });
});

describe("проводка: заглушка на странице, а не белая «Загрузка…» первой", () => {
  const page = readFileSync("app/try/[id]/page.tsx", "utf8"), status = readFileSync("components/trial/TrialStatus.tsx", "utf8"), result = readFileSync("components/trial/TrialResult.tsx", "utf8");
  it("страница ставит ZHDI_CSS и скрипт ПЕРЕД оболочкой", () => {
    expect(page).toContain("<style>{ZHDI_CSS}</style>"); expect(page).toContain("zhdiPageJs(lang)");
    expect(page.indexOf("zhdiPageJs(lang)")).toBeLessThan(page.indexOf("<TryShell"));
  });
  it("карточка хода снимает заглушку, когда страница остаётся; при переходе в тур — нет", () => {
    expect(status).toMatch(/const stays = state\.kind !== "loading" && !leaves;/);
    expect(status).toContain("useEffect(() => { if (stays) zhdiOff(); }, [stays]);");
    expect(status).toMatch(/const leaves = state\.kind === "ok" && \(geometryReady\(state\.job\)/);
  });
  it("итог: заглушка уходит, только если переход не идёт (вопрос о размерах / запасная кнопка)", () => {
    expect(result).toContain("useEffect(() => { if (!opening) zhdiOff(); }, [opening]);");
  });
});
