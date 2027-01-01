import { readFileSync } from "node:fs";
import path from "node:path";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { sostoyanieVladelec } from "./fixtures/lk/m7/v-vladelec";
import { ApiProverkaView } from "@/components/lk/ApiProverkaView";
import { tekst } from "@/lib/lk/api-proverka-teksty";

// Z4244 (план Астры №650, M7, состояние v-vladelec): настоящая страница «Проверка подключения» (/lk/api-proverka) для ВЛАДЕЛЬЦА, компания ещё не выбрана.
// Экран уже работал на настоящих данных (компании из таблицы partners, запросы через настоящий API); добавлено то, чего не хватало против макета:
//   • подсказка под выбором «Выберите компанию — кнопки станут активными.» (пока компания не выбрана);
//   • компаний в базе нет — честное «нет данных» серым (не зелёным, не пустой список без слов).
// Ожидания строк — из фикстуры Z3137 (`tests/unit/fixtures/lk/m7/v-vladelec.ts`, источник — макет m7), а не из кода экрана; кнопки — по отключённости в разметке.
// Без базы и сети: компании приходят свойством, как их отдаёт страница (`proverkaPartners`).

(globalThis as { React?: unknown }).React = React;   // классический JSX, как в lk-api-proverka.test.ts

vi.mock("next/navigation", () => ({ usePathname: () => "/lk/api-proverka" }));

type Company = { id: string; name: string; stopped: boolean; mode: "test" | "live" };
const ROMASHKA: Company = { id: "p-romashka", name: "ООО «Ромашка»", stopped: false, mode: "test" };
const LUTIK: Company = { id: "p-lutik", name: "ООО «Лютик»", stopped: true, mode: "test" };

const view = (props: Record<string, unknown>): string =>
  renderToStaticMarkup(createElement(ApiProverkaView, { appUrl: "https://x.test", ...props } as never));

/** Открывающий тег кнопки, внутри которой есть надпись. Нет такой кнопки — ошибка (а не «всё отключено»). */
function knopka(html: string, podpis: string): string {
  // атрибуты читаем с учётом кавычек (в классах Tailwind бывает «>»), а сам `class` выкидываем: в нём есть варианты «disabled:…» — это не отключённость
  const m = [...html.matchAll(/<button\b((?:"[^"]*"|[^>"])*)>((?:(?!<\/button>)[\s\S])*)<\/button>/g)].find((x) => x[2]!.replace(/<[^>]*>/g, "").trim() === podpis);
  if (!m) throw new Error(`нет кнопки «${podpis}»`);
  return m[1]!.replace(/\sclass="[^"]*"/, "");
}
const otklyuchena = (html: string, podpis: string): boolean => /(^|\s)(data-)?disabled(=|\s|$)/.test(knopka(html, podpis));

const F = sostoyanieVladelec();   // вид по макету: компания не выбрана, файла и загрузки нет
const SHAGI = [F.shagi.ostatok.knopka.podpis, F.shagi.zagruzka.fajl.knopka.podpis, F.shagi.zagruzka.knopka.podpis, F.shagi.status.knopka.podpis, F.shagi.tur.knopka.podpis];

describe("M7 · v-vladelec: владелец открыл проверку, компанию не выбрал", () => {
  const html = view({ companies: [ROMASHKA, LUTIK] });

  it("подсказка под выбором — слово в слово как в макете, выбор называется «— выберите —»", () => {
    expect(F.vybor.podskazka).toBe("Выберите компанию — кнопки станут активными.");
    expect(html).toContain(`data-testid="proverka-podskazka">${F.vybor.podskazka}<`);
    expect(html).toContain(F.vybor.podpis);                      // «Проверять от имени компании»
    expect(html).toContain(`>${F.vybor.znachenie}<`);            // «— выберите —»
    expect(html).not.toContain("proverka-kto");                  // «Проверяем от имени: …» — только после выбора
  });

  it("все четыре шага на месте, кнопки все серые (отключены) — до выбора компании ничего нельзя нажать", () => {
    for (const p of SHAGI) expect(otklyuchena(html, p), `кнопка «${p}»`).toBe(true);
    expect(SHAGI).toHaveLength(5);
    for (const n of [F.shagi.ostatok, F.shagi.zagruzka, F.shagi.status, F.shagi.tur]) expect(html).toContain(`${n.nomer}. ${n.zagolovok}`);
    expect(html).toContain(F.shagi.status.tekst);                // «Сначала загрузите планировку.»
    expect(html).toContain(F.shagi.zagruzka.fajl.podskazka.replace(/\.$/, ""));
  });

  it("выбрана компания (`?p=`) → подсказки нет, «Проверяем от имени», «Остаток» и выбор файла доступны, остальные серые", () => {
    const h = view({ companies: [ROMASHKA, LUTIK], pick0: ROMASHKA.id });
    expect(h).not.toContain("proverka-podskazka");
    expect(h).not.toContain(F.vybor.podskazka);
    expect(h).toContain("proverka-kto");
    expect(otklyuchena(h, F.shagi.ostatok.knopka.podpis)).toBe(false);
    expect(otklyuchena(h, F.shagi.zagruzka.fajl.knopka.podpis)).toBe(false);
    for (const p of [F.shagi.zagruzka.knopka.podpis, F.shagi.status.knopka.podpis, F.shagi.tur.knopka.podpis]) expect(otklyuchena(h, p), `«${p}»`).toBe(true);
  });

  it("чужой или несуществующий `?p=` не считается выбором: подсказка на месте, кнопки серые", () => {
    const h = view({ companies: [ROMASHKA], pick0: "p-chuzhoj" });
    expect(h).toContain("proverka-podskazka");
    expect(otklyuchena(h, F.shagi.ostatok.knopka.podpis)).toBe(true);
  });

  it("сотрудник компании (без списка) подсказки про выбор не видит — компания уже его", () => {
    const h = view({ company: { id: ROMASHKA.id, name: ROMASHKA.name, mode: "test" } });
    expect(h).not.toContain("proverka-podskazka");
    expect(h).not.toContain("proverka-pusto");
    expect(otklyuchena(h, F.shagi.ostatok.knopka.podpis)).toBe(false);
  });

  it("на английском подсказка — своя, а не русская", () => {
    const h = view({ companies: [ROMASHKA], lang: "en" });
    expect(h).toContain(tekst("screen.pick.hint", "en"));
    expect(h).not.toContain(F.vybor.podskazka);
    expect(tekst("screen.pick.hint", "en")).toBe("Choose a company — the buttons will become active.");
  });
});

describe("M7 · v-vladelec: в базе нет компаний — «нет данных», честно и серым", () => {
  const html = view({ companies: [] });

  it("вместо подсказки — «нет данных: …», серым (text-tertiary), не зелёным и не красным", () => {
    const m = /<p class="([^"]*)" data-testid="proverka-pusto">([^<]*)<\/p>/.exec(html);
    expect(m, "строка «нет данных»").not.toBeNull();
    expect(m![2]).toBe("нет данных: в базе пока нет ни одной компании");
    expect(m![1]).toContain("text-tertiary");
    expect(m![1]).not.toMatch(/success|error|warning/);
    expect(html).not.toContain("proverka-podskazka");            // обещать «кнопки станут активными» некому — выбирать нечего
  });

  it("кнопки серые, «Проверяем от имени» нет, шаги на месте — экран не рассыпался", () => {
    for (const p of SHAGI) expect(otklyuchena(html, p), `кнопка «${p}»`).toBe(true);
    expect(html).not.toContain("proverka-kto");
    for (const n of [F.shagi.ostatok, F.shagi.zagruzka, F.shagi.status, F.shagi.tur]) expect(html).toContain(`${n.nomer}. ${n.zagolovok}`);
  });

  it("в английской версии «no data» тоже своя пара", () => {
    const h = view({ companies: [], lang: "en" });
    expect(h).toContain("no data: there are no companies in the database yet");
    expect(h).not.toContain("нет данных");
  });
});

describe("M7 · v-vladelec: страница отдаёт владельцу настоящий список, а не подставной", () => {
  const src = (p: string) => readFileSync(path.join(process.cwd(), p), "utf8");

  it("страница для владельца берёт компании из базы (`proverkaPartners`), а не из литерала", () => {
    const page = src("app/lk/api-proverka/page.tsx");
    expect(page).toContain("const companies = await proverkaPartners();");
    expect(page).toContain("companies={companies}");
    const lib = src("lib/lk/api-proverka.ts");
    expect(lib).toMatch(/from partners\b/);
    // Запрос НЕ только найден в исходнике, но и выполнен — см. lk-m7-vladelec-db.test.ts (настоящая Postgres, TEST_DATABASE_URL).
  });

  it("язык из `?lang=` доходит до экрана и у владельца, и у сотрудника компании (английская подсказка достижима)", () => {
    const page = src("app/lk/api-proverka/page.tsx");
    expect(page).toContain('langOfParam((await searchParams)?.lang) ?? "ru"');
    expect(page.match(/<ApiProverkaView [^>]*\blang=\{lang\}/g) ?? []).toHaveLength(2);
    expect(page).toMatch(/<ApiProverkaView [^>]*companies=\{companies\}[^>]*\blang=\{lang\}/);
  });

  it("на экране нет выдуманных компаний макета («Ромашка» только в этом тесте)", () => {
    expect(src("components/lk/ApiProverkaView.tsx")).not.toContain("Ромашка");
    expect(src("lib/lk/api-proverka-teksty.ts")).not.toContain("Ромашка");
  });
});
