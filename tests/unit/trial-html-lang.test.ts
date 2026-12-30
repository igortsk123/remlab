import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { setHtmlLang } from "@/lib/trial/html-lang";
import { LANG_KEY } from "@/lib/trial/i18n";

// Z444 (находка a4 по Z441): `<html lang>` английской пробы был «ru» (`app/layout.tsx` ставит его всем страницам). Оболочка пробы выставляет lang корня по языку страницы;
// уйдя со страницы пробы, возвращает прежний — остальные страницы остаются `ru`.

const root = () => ({ lang: "ru" });                              // как `document.documentElement` после серверной разметки

describe("setHtmlLang — lang корня по языку пробы", () => {
  it("en → en, ru → ru", () => {
    const r = root();
    setHtmlLang(r, "en");
    expect(r.lang).toBe("en");
    setHtmlLang(r, "ru");
    expect(r.lang).toBe("ru");
  });

  it("переключение en → ru: каждая смена языка — отдельный запуск эффекта, предыдущий откатывается; в итоге ru", () => {
    const r = root();
    const undoEn = setHtmlLang(r, "en");                          // старт на английской странице
    expect(r.lang).toBe("en");
    undoEn();                                                     // смена языка: эффект перезапускается — сперва откат прежнего
    expect(r.lang).toBe("ru");
    const undoRu = setHtmlLang(r, "ru");                          // и выставляется новый
    expect(r.lang).toBe("ru");
    undoRu();
    expect(r.lang).toBe("ru");
  });

  it("уход со страницы пробы возвращает прежнее значение (другие страницы остаются ru)", () => {
    const r = root();
    const undo = setHtmlLang(r, "en");
    expect(r.lang).toBe("en");
    undo();
    expect(r.lang).toBe("ru");
  });
});

describe("оболочка пробы подключает HtmlLang", () => {
  const src = (p: string) => readFileSync(join(process.cwd(), p), "utf8");
  it("TryShell рисует <HtmlLang lang={lang} /> и больше ничего в разметке не добавляет", () => {
    const shell = src("components/trial/TryShell.tsx");
    expect(shell).toContain('import { HtmlLang } from "@/components/trial/HtmlLang";');
    expect(shell).toContain("<HtmlLang lang={lang} />");
  });
  it("HtmlLang — клиентский компонент: эффект зовёт setHtmlLang с document.documentElement и выводит null", () => {
    const c = src("components/trial/HtmlLang.tsx");
    expect(c.startsWith('"use client";')).toBe(true);
    expect(c).toContain("useEffect(() => setHtmlLang(document.documentElement, lang), [lang]);");
    expect(c).toContain("return null;");
  });
  it("общий каркас сайта не тронут: app/layout.tsx по-прежнему lang=\"ru\", ключ сохранённого языка прежний", () => {
    expect(src("app/layout.tsx")).toContain('<html lang="ru"');
    expect(LANG_KEY).toBe("remlab-lang");
  });
});
