import { readFileSync } from "node:fs";
import path from "node:path";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { limitText, planirovok } from "@/lib/lk/api-proverka-text";
import { TEKSTY, tekst, type Yazyk } from "@/lib/lk/api-proverka-teksty";
import { oshibkaSpisaniya, okno, podskazka, razmer } from "@/lib/lk/api-proverka-spisat";

// Z177-r17: все надписи консоли «Проверка API» — из одного словаря RU/EN; на экране нет сырых ключей, «unknown», незаполненных {подстановок};
// по-английски — ни одной русской буквы. Русский экран — прежними словами (согласованное не меняем).
(globalThis as { React?: unknown }).React = React;                         // vitest собирает .tsx без автоимпорта React — как в a15-u1-klyuch
const read = (f: string) => readFileSync(path.join(process.cwd(), f), "utf8");
const FILES = ["components/lk/ApiProverkaView.tsx", "components/lk/api-konsol/Blok.tsx", "components/lk/api-konsol/KlyuchPole.tsx", "lib/lk/api-proverka-text.ts", "lib/lk/api-proverka-spisat.ts"];
const KIR = /[Ѐ-ӿ]/;
const SYROE = /\{[\w:]+\}|\bundefined\b|\bnull\b|\bNaN\b|\bunknown\b|\[object /;
const KLYUCH = /\b(?:screen|key|btn|err|stage|env|badge|warn|limit|word|unit|tour|fail|empty|report|all|req|copy_as)\.[a-z_]/;
const bezKommentariev = (src: string) => src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:"'`])\/\/.*$/gm, "$1");

describe("единый словарь: в коде консоли нет своих надписей", () => {
  it("ни одной русской строки вне комментариев (кроме слова сервера СПИСАТЬ)", () => {
    for (const f of FILES) {
      const lines = bezKommentariev(read(f)).split("\n").filter((l) => KIR.test(l) && !/"СПИСАТЬ"/.test(l));
      expect(lines, f).toEqual([]);
    }
  });
  it("каждый ключ, который код просит у словаря, в словаре есть (с обеих сторон RU и EN)", () => {
    const keys = new Set<string>();
    for (const f of FILES) for (const m of read(f).matchAll(/(?:tekst\(|key: |: )"([a-z_]+(?:\.[a-z_0-9]+)+)"/g)) keys.add(m[1]!);
    expect(keys.size).toBeGreaterThan(60);
    for (const k of keys) {
      expect(TEKSTY, k).toHaveProperty([k]);
      const p = (TEKSTY as Record<string, { ru: string; en: string }>)[k]!;
      expect(p.ru.trim() && p.en.trim(), k).toBeTruthy();
      expect(p.en, k).not.toMatch(KIR);
    }
  });
  it("в английских текстах словаря нет русских букв, в обоих языках — слова «unknown»", () => {
    for (const [k, p] of Object.entries(TEKSTY)) {
      expect(p.en, k).not.toMatch(KIR);
      for (const s of [p.ru, p.en]) expect(s, k).not.toMatch(/\bunknown\b|\bundefined\b/i);
    }
  });
});

const html = async (lang: Yazyk) => {
  const { ApiProverkaView } = await import("@/components/lk/ApiProverkaView");
  const { KlyuchPole } = await import("@/components/lk/api-konsol/KlyuchPole");
  const { Shapka, Otvet } = await import("@/components/lk/api-konsol/Blok");
  const cs = [{ id: "test-a", name: "Alpha Ltd", mode: "test" as const }, { id: "test-b", name: "Beta", stopped: true }, { id: "test-c", name: "Beta" }];
  const kp = (p: Record<string, unknown>) => createElement(KlyuchPole, { source: "own", onSource: () => {}, value: "", onChange: () => {}, ownKeyReady: true, lang, ...p } as never);
  return [
    createElement(ApiProverkaView, { appUrl: "https://x.test", company: { id: "p1", name: "North", mode: "test" }, lang }),
    createElement(ApiProverkaView, { appUrl: "https://x.test", company: { id: "p2", name: "South", mode: "live" }, lang }),
    createElement(ApiProverkaView, { appUrl: "https://x.test", companies: cs, pick0: "test-a", lang }),
    createElement(ApiProverkaView, { appUrl: "https://x.test", companies: cs, lang }),
    kp({ value: "rl_test_AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdefg" }), kp({ value: "rl_test_AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdefg", companyName: "North" }),
    kp({ value: "privet" }), kp({ ownKeyReady: false, source: "service" }), kp({ source: "service", companyName: "North" }),
    createElement(Shapka, { mode: "live", lang }), createElement(Shapka, { mode: "live", companyName: "South", lang }), createElement(Shapka, { mode: "test", lang }),
    createElement(Otvet, { a: { text: "x", raw: { status: 200, body: {} } }, lang }),
  ].map((e) => renderToStaticMarkup(e)).join("\n");
};

describe("экран целиком: RU и EN", () => {
  it("EN: ни одной русской буквы, ни сырого ключа, ни {подстановки}", async () => {
    const h = await html("en");
    expect(h.match(/.{0,40}[Ѐ-ӿ].{0,40}/g) ?? []).toEqual([]);
    expect(h).not.toMatch(SYROE);
    expect(h).not.toMatch(KLYUCH);
    for (const t of ["Connection check", "1. Balance", "2. Upload a plan", "3. Status", "4. Open the tour", "Checking on behalf of: <b", "Beta (stopped) · test-b", "Checking with your key rl_test_AbCd…", "Checking with the company service key"]) expect(h, t).toContain(t);
  });
  it("RU: прежние слова, без сырого ключа и {подстановки}", async () => {
    const h = await html("ru");
    expect(h).not.toMatch(SYROE);
    expect(h).not.toMatch(KLYUCH);
    for (const t of ["Проверка подключения", "Проверяем от имени: <b", "Beta (остановлена) · test-b", "— выберите —", "Проверяем вашим ключом rl_test_AbCd… (компания «North»)",
      "Проверяем служебным ключом компании «North»", "Рабочий API · планировки списываются по-настоящему", "Рабочий API · компания «South» · планировки списываются по-настоящему",
      "JPEG, PNG, WebP, PDF или HEIC (фото с iPhone)", "Номер (необязательно)", "proverka-&lt;время&gt;", "Сначала загрузите планировку.", "Кнопка станет активной, когда статус — «Готово».",
      "Появится на следующем шаге: пока проверяем служебным ключом.", "Показать сырой ответ"]) expect(h, t).toContain(t);
  });
});

describe("ответы API словами: статус, отказы, остаток", () => {
  it("статус: прежние слова; неизвестный статус и причина — словами, не сырым словом API", async () => {
    const { statusText } = await import("@/components/lk/ApiProverkaView");
    expect(statusText({ status: "running" })).toBe("Строится");
    expect(statusText({ status: "queued" })).toBe("В очереди");
    expect(statusText({ status: "failed", error: "pdf_unreadable" })).toBe("Не получилось: файл не читается (PDF защищён паролем или повреждён).");
    expect(statusText({ status: "failed", error: "zzz" })).toBe("Не получилось: причина не указана.");
    expect(statusText({ status: "failed", error: "toString" })).toBe("Не получилось: причина не указана.");
    for (const s of ["processing", "constructor", 7, undefined]) {
      expect(statusText({ status: s })).toBe("Пришёл непонятный статус. Нажмите «Статус» ещё раз.");
      expect(statusText({ status: s }, "en")).not.toMatch(KIR);
    }
    expect(statusText({ status: "failed", error: "too_large" }, "en")).toBe("Did not work: the image is too large (over 40 megapixels).");
  });
  it("отказы страницы: RU как было, EN без русских букв; нет связи — «Нет связи с сайтом» вместо «код 0»", async () => {
    const { message } = await import("@/components/lk/ApiProverkaView");
    const err = (e: string, status = 400) => ({ status, body: { error: e } });
    expect(message(err("forbidden_role", 403))).toBe("Проверять API может только администратор кабинета.");
    expect(message(err("company_stopped", 403))).toBe("Работа с компанией остановлена — новые планировки не принимаются.");
    expect(message({ status: 418, body: null })).toBe("Не получилось (код 418).");
    expect(message({ status: 0, body: { error: "network" } })).toBe("Нет связи с сайтом. Проверьте интернет.");
    expect(message(err("constructor"))).toBe("Не получилось (код 400).");
    for (const e of ["unauthorized", "forbidden_role", "forbidden", "rate", "bad_partner", "company_stopped", "not_found", "network", "ref_conflict", "file_damaged", "zzz"]) {
      const t = message(err(e), "en");
      expect(t, e).not.toMatch(KIR);
      expect(t, e).not.toMatch(SYROE);
    }
  });
  it("остаток: RU как было; EN — 1 plan / 21 plans", () => {
    expect(limitText({ remaining: 9, total: 10, mode: "test" })).toBe("Осталось 9 планировок из 10. Режим: тестовый.");
    expect(limitText({ remaining: 21, total: 30, mode: "live" })).toBe("Осталась 21 планировка из 30. Режим: рабочий.");
    expect(limitText({ remaining: 25, total: 20, mode: "test" })).toBe("Осталось 25 планировок; всего пополнено 20. Режим: тестовый.");
    expect(limitText({ remaining: 5, mode: "test" })).toBe("Осталось 5 планировок. Режим: тестовый.");
    expect(limitText({ mode: "live" })).toBe("Остаток не пришёл. Режим: рабочий.");
    expect(limitText({ remaining: 1, total: 10, mode: "test" }, "en")).toBe("1 plan left of 10. Mode: test.");
    expect(limitText({ remaining: 21, total: 30, mode: "live" }, "en")).toBe("21 plans left of 30. Mode: live.");
    expect(limitText({}, "en")).toBe("The balance did not arrive. Mode: test.");
    expect([planirovok(1, "en"), planirovok(2, "en"), planirovok(0, "en")]).toEqual(["plan", "plans", "plans"]);
  });
});

describe("окно «Спишет»: каждый ключ — настоящий текст", () => {
  it("err.confirm (409 подтверждение) есть в словаре — раньше экран показал бы сырой ключ", () => {
    const o = oshibkaSpisaniya(409, "confirm_used")!;
    expect(tekst(o.key, "ru")).toBe("Подтверждение не прошло: ничего не списано. Нажмите кнопку ещё раз.");
    expect(tekst(o.key, "en")).not.toMatch(KIR);
  });
  it("все строки окна в обоих режимах и языках — без {подстановок} и ключей", () => {
    const file = { name: "plan.pdf", size: 2.3 * 1024 * 1024, lastModified: 1 };
    for (const lang of ["ru", "en"] as const) for (const mode of ["test", "live"] as const) for (const op of ["plans.post", "plan.extend"] as const) {
      const w = okno({ op, mode, ostatok: 5, uzhe: "r-1", ref: "r-2", srokDo: "30.12.2027", file, lang });
      for (const t of [w.zagolovok, w.fajl, w.tekst, w.preduprezhdenie, w.flazhok, w.slovo, w.knopka, podskazka({ faza: "otpravlyaem", flazhok: false, slovo: "" }, true)]) {
        if (!t) continue;
        const s = tekst(t.key, lang, t.vars);
        expect(s, `${lang} ${mode} ${op} ${t.key}`).not.toMatch(SYROE);
        if (lang === "en") expect(s, t.key).not.toMatch(/[Ѐ-ӿ]/);
      }
    }
    expect([razmer(100), razmer(2.3 * 1024 * 1024)]).toEqual(["1 КБ", "2,3 МБ"]);
    expect([razmer(100, "en"), razmer(2.3 * 1024 * 1024, "en")]).toEqual(["1 KB", "2.3 MB"]);
  });
});
