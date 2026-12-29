import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { API_BASE } from "@/lib/partner-api/adres";
import {
  copyText, crc32, DEFAULT_LANG, fileText, inStep, keyBar, keyOk, LANGS, linesOf, makeZip, PRIMERY_KEY_MARK, splitKey, STEP_LINES, STEPS, zipFiles, type Lang, type Step,
} from "@/lib/partner-api/primery-koda";

// «Примеры кода» (Z177-n55, макет v3, владелец TG 656): текст, шаги, три вида плашки ключа, копирование, .zip.
(globalThis as { React?: unknown }).React = React;
const { PrimeryKoda } = await import("@/components/partner-docs/PrimeryKoda");
const { ApiDocs } = await import("@/components/partner-docs/ApiDocs");
const NEW_KEY = "rl_test_7f3aQ2xZk9LmN4pR8sTu";
const props = (o: Record<string, unknown> = {}) => ({ serverNone: false, keysHref: "/lk/klyuchi", canCreate: false, ...o });
const html = (p: Record<string, unknown>) => renderToStaticMarkup(createElement(PrimeryKoda, p as never));

describe("тексты примеров", () => {
  it("пять языков в порядке макета, у каждого файл, запуск и что нужно", () => {
    expect(LANGS.map((l) => l.tab)).toEqual(["cURL", "Python", "JavaScript", "PHP", "C#"]);
    expect(LANGS.map((l) => l.file)).toEqual(["primer.sh", "primer.py", "primer-node.mjs", "primer.php", "Primer.cs"]);
    for (const l of LANGS) {
      expect(l.run).toContain(l.file === "Primer.cs" ? "dotnet run" : l.file);
      expect(l.run).toContain("plan.pdf flat-1024");
      expect(l.need.length).toBeGreaterThan(2);
    }
    expect(DEFAULT_LANG).toBe("curl");
  });

  it("в каждом примере ровно одна метка ключа, адрес и опрос раз в 30 с как в документации", () => {
    for (const l of LANGS) {
      const t = fileText(l.id);
      expect(t.split(PRIMERY_KEY_MARK).length - 1, l.id).toBe(1);
      expect(t).toContain(API_BASE);
      expect(t).toContain("REMONTLAB_API_KEY");
      expect(t).toContain("30");
      expect(t).toContain("externalRef");
      expect(t).toContain("/vector");
      expect(/retry-after/i.test(t), l.id).toBe(true);
      for (const code of ["unauthorized", "ref_conflict", "limit_exhausted"]) expect(t, `${l.id} ${code}`).toContain(code);
      for (const st of ["ready", "failed", "expired"]) expect(t, `${l.id} ${st}`).toContain(st);
      expect(t.endsWith("\n")).toBe(true);
    }
  });

  it("коды ошибок и статусы примеров есть в тексте API", async () => {
    const { PARTNER_API_DOC_MD } = await import("@/lib/partner-api/doc-files");
    for (const w of ["unauthorized", "ref_conflict", "limit_exhausted", "ready", "failed", "expired", "externalRef", "tourUrl", "Retry-After"]) expect(PARTNER_API_DOC_MD, w).toContain(w);
  });
});

describe("шаги подсвечивают нужные строки", () => {
  const stepsOf = (lang: Lang) => ([1, 2, 3, 4] as Step[]).map((s) => STEP_LINES[lang][s]);
  it("шаги 1–3 начинаются со своего комментария, шаг 4 — это функция запроса с «4. При ошибке»", () => {
    for (const l of LANGS) {
      const ls = linesOf(l.id);
      for (const s of [1, 2, 3] as Step[]) expect(ls[STEP_LINES[l.id][s][0] - 1], `${l.id} шаг ${s}`).toMatch(new RegExp(`^(#|//) ${s}\\. `));
      const [a, b] = STEP_LINES[l.id][4];
      expect(ls.slice(a - 1, b).join("\n"), `${l.id} шаг 4`).toContain("4. При ошибке");
      expect(b, l.id).toBeLessThanOrEqual(ls.length);
    }
  });
  it("диапазоны шагов 1–3 идут подряд и не пересекаются; шаг кончается не пустой строкой", () => {
    for (const l of LANGS) {
      const r = stepsOf(l.id);
      expect(r[0]![1]).toBeLessThan(r[1]![0]);
      expect(r[1]![1]).toBeLessThan(r[2]![0]);
      for (const s of [1, 2, 3, 4] as Step[]) expect(linesOf(l.id)[STEP_LINES[l.id][s][1] - 1]!.trim(), `${l.id} ${s}`).not.toBe("");
    }
  });
  it("inStep: строка 36 Python — шаг 1, строка 42 — шаг 2", () => {
    expect(inStep("python", 1, 36)).toBe(true);
    expect(inStep("python", 1, 42)).toBe(false);
    expect(inStep("python", 2, 42)).toBe(true);
  });
  it("четыре шага, у каждого короткая подпись «зачем»", () => {
    expect(STEPS.map((s) => s.title)).toEqual(["Отправить планировку", "Дождаться готовности", "Забрать тур и чертёж", "Если ошибка"]);
    for (const s of STEPS) expect(s.why.split(" ").length).toBeLessThanOrEqual(9);
  });
});

describe("ключ: три вида плашки", () => {
  it("keyBar: есть ключ — «подставлен»; нет ни ключа, ни созданного — «ключа нет»; иначе метка", () => {
    expect(keyBar({ key: NEW_KEY, serverNone: true, created: true })).toBe("filled");
    expect(keyBar({ key: null, serverNone: true, created: false })).toBe("none");
    expect(keyBar({ key: null, serverNone: true, created: true })).toBe("have");
    expect(keyBar({ key: null, serverNone: false, created: false })).toBe("have");
    expect(keyBar({ key: "плохой ключ\"", serverNone: false, created: false })).toBe("have");
  });
  it("подстановка: метка → ключ во всех языках; чужие символы не подставляются", () => {
    for (const l of LANGS) {
      const t = fileText(l.id, NEW_KEY);
      expect(t).toContain(NEW_KEY);
      expect(t).not.toContain(PRIMERY_KEY_MARK);
      expect(fileText(l.id, 'a"b; rm')).toContain(PRIMERY_KEY_MARK);
    }
    expect(keyOk(NEW_KEY)).toBe(true);
    expect(keyOk("a b")).toBe(false);
  });
  it("splitKey красит ключ отдельным куском", () => {
    expect(splitKey('KEY = "ВАШ_КЛЮЧ"', NEW_KEY)).toEqual([{ t: 'KEY = "', key: false }, { t: NEW_KEY, key: true }, { t: '"', key: false }]);
    expect(splitKey("x", null)).toEqual([{ t: "x", key: false }]);
  });

  it("вид 1 «ВАШ_КЛЮЧ → ваш ключ · Ключи →»: метка в коде, ссылка на ключи", () => {
    const h = html(props());
    expect(h).toContain("ВАШ_КЛЮЧ");
    expect(h).toContain("→ ваш ключ");
    expect(h).toContain('href="/lk/klyuchi"');
    expect(h).not.toContain("Создать ключ");
    expect(h).not.toContain("Ключ подставлен");
  });
  it("вид 2 «Ключа нет · Создать ключ»: кнопка главная, метка в коде остаётся", () => {
    const h = html(props({ serverNone: true, canCreate: true }));
    expect(h).toContain("Ключа нет");
    expect(h).toContain("Создать ключ");
    expect(h).toContain("ВАШ_КЛЮЧ");
  });
  it("вид 2 без права на ключи: «Ключа нет» и ссылка на раздел, без кнопки создания", () => {
    const h = html(props({ serverNone: true, canCreate: false }));
    expect(h).toContain("Ключа нет");
    expect(h).not.toContain("Создать ключ");
  });
  it("вид 3 «Ключ подставлен · до закрытия вкладки»: ключ в коде, метки нет, «Убрать ключ»", () => {
    const h = html(props({ serverNone: true, canCreate: true, initialKey: NEW_KEY }));
    expect(h).toContain("Ключ подставлен");
    expect(h).toContain("до закрытия вкладки");
    expect(h).toContain("Убрать ключ");
    expect(h).toContain(NEW_KEY);
    expect(h).not.toContain("ВАШ_КЛЮЧ");
    expect(h).not.toContain("Создать ключ");
  });
});

describe("страница: вкладки, шаги, копирование, скачивание", () => {
  it("пять вкладок, по умолчанию cURL (как в «Быстром старте»); файл primer.sh; запуск и «Копировать»", () => {
    const h = html(props());
    for (const t of ["cURL", "Python", "JavaScript", "PHP", "C#"]) expect(h).toContain(`>${t}<`);
    expect(h).toMatch(/role="tab"[^>]*data-selected="true"[^>]*>(?:<[^>]+>)*cURL/);
    expect(h).toContain("primer.sh");
    expect(h).toContain("bash primer.sh plan.pdf flat-1024");
    expect(h).toContain("curl, jq");
    expect(h).toContain("Копировать");
  });
  it("Python по выбору: файл primer.py, запуск и что нужно", () => {
    const h = html(props({ initialLang: "python" }));
    expect(h).toMatch(/role="tab"[^>]*data-selected="true"[^>]*>(?:<[^>]+>)*Python/);
    expect(h).toContain("python primer.py plan.pdf flat-1024");
    expect(h).toContain("Python 3.8+, requests");
  });
  it("сенсорные цели на телефоне ≥ 44 px (замечание c5): вкладки языков, «Копировать», шаги, скачивание", () => {
    const h = html(props());
    expect(h.match(/max-md:min-h-11/g)?.length).toBe(5);              // по одному на каждую из пяти вкладок
    expect(h.match(/max-md:min-w-11/g)?.length).toBe(5);              // и по ширине: короткие «PHP», «C#» тоже ≥44
    expect(h).toMatch(/min-h-11 md:min-h-0[^>]*>(?:<[^>]+>)*(?:Копировать|Скопировано)/);
    expect(h).toMatch(/<button[^>]*min-h-11 w-full/);
    expect(h).toContain("min-h-11 w-full md:min-h-0 md:w-auto");
  });
  it("смена языка: начальный язык меняет файл, код и запуск", () => {
    const h = html(props({ initialLang: "csharp" }));
    expect(h).toContain("Primer.cs");
    expect(h).toContain("dotnet run -- plan.pdf flat-1024");
    expect(h).toContain("using System.Net;");
    expect(h).not.toContain("import requests");
  });
  it("четыре шага со своими подписями; выбранный помечен aria-current", () => {
    const h = html(props({ initialStep: 3 }));
    for (const s of STEPS) { expect(h).toContain(s.title); expect(h).toContain(s.why); }
    expect(h.match(/aria-current="step"/g)?.length).toBe(1);
    // лента шагов — столбик на всю ширину: без подсказки про боковую прокрутку и без «Шаг N из 4»
    expect(h).not.toContain("листайте вбок");
    expect(h).not.toMatch(/w-\[220px\]|overflow-x-auto md:flex-col/);
    expect(h).not.toContain("Шаг 3 из 4");
  });
  it("«Скачать primer.sh» вторично (не главная), «Все языки · .zip» ссылкой", () => {
    const h = html(props());
    expect(h).toContain("Скачать primer.sh");
    expect(h).toContain("Все языки · .zip");
    expect(h.indexOf("Копировать")).toBeLessThan(h.indexOf("Скачать primer.sh"));
  });
  it("вывод со стенда — у Python и JavaScript, у cURL и PHP его нет", () => {
    expect(html(props({ initialLang: "python" }))).toContain("Вывод · стенд 29.12");
    expect(html(props({ initialLang: "python" }))).toContain("g5v5k80Lw5wenawNuxik9w");
    expect(html(props({ initialLang: "js" }))).toContain("Вывод · стенд 29.12");
    expect(html(props())).not.toContain("Вывод · стенд");
    expect(html(props({ initialLang: "php" }))).not.toContain("Вывод · стенд");
  });
  it("копирование: в буфер — весь файл, с подставленным ключом", () => {
    expect(copyText("python", null)).toBe(fileText("python"));
    expect(copyText("python", NEW_KEY)).toContain(`"${NEW_KEY}"`);
    expect(copyText("python", NEW_KEY).split("\n").length).toBe(linesOf("python").length + 1);
  });
  it("в документации блок стоит сразу после «Быстрый старт» и в оглавлении", () => {
    const md = "# T\n\n## Быстрый старт\n\ntext\n\n## Все методы\n\nx\n";
    const h = renderToStaticMarkup(createElement(ApiDocs, { md }));
    expect(h.indexOf("Быстрый старт")).toBeLessThan(h.indexOf("Примеры кода"));
    expect(h.indexOf("Примеры кода")).toBeLessThan(h.lastIndexOf("Все методы"));
    expect(h).toContain('href="#primery-koda"');
    // открытая страница без входа: ни одной ссылки в кабинет (Caddy на rem-lab пропускает только /partner/api)
    expect(h).not.toMatch(/href="\/lk\//);
    expect(h).not.toContain("Ключи →");
  });
});

describe(".zip без пакетов", () => {
  it("crc32 известного значения", () => {
    expect(crc32(new TextEncoder().encode("123456789"))).toBe(0xcbf43926);
  });
  it("архив читается обычным unzip: пять файлов, содержимое совпадает", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "primery-zip-"));
    const z = path.join(dir, "a.zip");
    let list = "";
    try {
      writeFileSync(z, makeZip(zipFiles(NEW_KEY), new Date(Date.UTC(2026, 11, 29, 12, 0, 0))));
      list = execFileSync("python3", ["-I", "-c", "import sys,zipfile;z=zipfile.ZipFile(sys.argv[1]);assert z.testzip() is None;print('\\n'.join(n+'|'+str(len(z.read(n))) for n in z.namelist()))", z], { encoding: "utf8" });
    } catch (e) {
      throw new Error("python3 не прочитал архив: " + String(e));
    } finally {
      rmSync(dir, { recursive: true, force: true });   // свой каталог теста — убираем за собой
    }
    const names = list.trim().split("\n").map((l) => l.split("|")[0]);
    expect(names).toEqual(LANGS.map((l) => l.file));
    const sizes = list.trim().split("\n").map((l) => Number(l.split("|")[1]));
    expect(sizes).toEqual(LANGS.map((l) => new TextEncoder().encode(fileText(l.id, NEW_KEY)).length));
  });
});
