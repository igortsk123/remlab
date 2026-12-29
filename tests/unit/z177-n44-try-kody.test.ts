import { readFileSync } from "node:fs";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import { AgentGate } from "@/components/trial/AgentGate";
import { signedInUploadError } from "@/components/trial/agent-text";
import { uploadError } from "@/components/lk/PlanUploadDialogs";
import { LISTING_REQUIRED } from "@/lib/trial/listing-rule";
import { FILE_DAMAGED, uploadErrorText } from "@/lib/trial/steps";
import type { TrialLang } from "@/lib/trial/i18n";

// Z177-n44 (находка n41): форма /try за входом (`TRY_LOGIN=1`) знала не все коды `POST /api/trial` — остановленная компания (ручка шлёт
// company_stopped, а в форме был ключ stopped), частота (rate), занятые слоты (too_many_uploads), занятый номер (ref_conflict), not_migrated, internal…
// падали в общую «Загрузка не прошла. Проверьте связь». Страж берёт коды ИЗ ИСХОДНИКА ручки, приёма и разбора файла: новый код без фразы — красный.

(globalThis as { React?: unknown }).React = React;                                       // JSX классического вида, как в z177-g-try-ekran

const src = (p: string): string => readFileSync(join(process.cwd(), p), "utf8");
const all = (re: RegExp, s: string): string[] => [...s.matchAll(re)].map((m) => m[1]!);

const ROUTE = src("app/api/trial/route.ts");
const UPLOAD = src("lib/trial/upload.ts");
const PRINYAT = src("lib/partner-api/prinyat.ts");

// ручка: fail(N, "код") и { error: "код" }
const routeCodes = [...all(/fail\(\d+, "([a-z_]+)"/g, ROUTE), ...all(/error: "([a-z_]+)"/g, ROUTE)];
// разбор файла (`receiveUpload`): его код ручка отдаёт как есть (`bad_file` у входа, `up.error` без входа)
const uploadCodes = [...all(/Reject\(\d+, "([a-z_]+)"\)/g, UPLOAD), ...all(/error: "([a-z_]+)"/g, UPLOAD), LISTING_REQUIRED];
// приём: свои коды файла; bad_ref/bad_office — только канал api (ключ партнёра), у /try их нет
const PRINYAT_API_ONLY = ["bad_ref", "bad_office"];
const prinyatCodes = all(/kind: "bad_file", status: \d+, error: "([a-z_]+)"/g, PRINYAT);
// обрыв загрузки — и правда связь: фраза «проверьте связь» для него верная
const CONNECTION = ["upload_aborted"];

const CODES = [...new Set([...routeCodes, ...uploadCodes, ...prinyatCodes.filter((c) => !PRINYAT_API_ONLY.includes(c))])].sort();
const LANGS: TrialLang[] = ["ru", "en"];
const generic = (lang: TrialLang): string => uploadErrorText(undefined, lang);

describe("Z177-n44: каждый код /api/trial → своя фраза формы /try за входом", () => {
  it("коды собраны из исходника (страж не пустой)", () => {
    expect(routeCodes.length).toBeGreaterThanOrEqual(14);
    for (const c of ["company_stopped", "rate", "too_many_uploads", "ref_conflict", "not_migrated", "internal", "login_required", "limit_exhausted", "file_damaged"]) {
      expect(CODES).toContain(c);
    }
    for (const c of prinyatCodes) expect([...CODES, ...PRINYAT_API_ONLY]).toContain(c);
  });

  for (const lang of LANGS) {
    it(`${lang}: ни один код (кроме обрыва) не даёт общую «проверьте связь»`, () => {
      const bad = CODES.filter((c) => !CONNECTION.includes(c) && signedInUploadError(c, lang) === generic(lang));
      expect(bad).toEqual([]);
      for (const c of CODES) {
        const t = signedInUploadError(c, lang);
        expect(t.length).toBeGreaterThan(10);
        if (!CONNECTION.includes(c)) expect(t).not.toMatch(lang === "ru" ? /связь/i : /connection/i);
        if (lang === "en") expect(t).not.toMatch(/[а-яё]/i);
        else expect(t).toMatch(/[а-яё]/i);
      }
    });
  }

  it("главное для агента: остановлена, частота, номер занят — точные фразы", () => {
    expect(signedInUploadError("company_stopped", "ru")).toBe("Доступ вашей компании остановлен — обратитесь к администратору.");
    expect(signedInUploadError("company_stopped", "en")).toBe("Your company's access has been stopped. Please contact your administrator.");
    expect(signedInUploadError("rate", "ru")).toBe("Слишком много загрузок подряд — подождите минуту.");
    expect(signedInUploadError("rate", "ru", 45)).toBe("Слишком много загрузок подряд — подождите минуту.");
    expect(signedInUploadError("rate", "ru", 540)).toBe("Слишком много загрузок подряд — подождите 9 минут.");
    expect(signedInUploadError("rate", "ru", 130)).toBe("Слишком много загрузок подряд — подождите 3 минуты.");
    expect(signedInUploadError("rate", "en", 540)).toBe("Too many uploads in a row. Please wait 9 minutes.");
    expect(signedInUploadError("rate", "en")).toBe("Too many uploads in a row. Please wait a minute.");
    expect(signedInUploadError("ref_conflict", "ru")).toMatch(/^Номер этой загрузки уже занят другим файлом\./);
    expect(signedInUploadError("too_many_uploads", "ru")).toMatch(/^Уже идут другие загрузки вашей компании/);
    expect(signedInUploadError("stopped", "ru")).toBe(generic("ru"));        // ключа stopped ручка не шлёт — и в форме его больше нет
  });

  it("без входа — как было: суточный/почасовой лимит адреса, обрыв — про связь", () => {
    expect(uploadErrorText("rate_limited", "ru", 600)).toMatch(/^Вы загрузили много планов подряд\. Попробуйте снова через 10 минут\./);
    expect(uploadErrorText("upload_aborted", "en")).toBe(generic("en"));
    expect(uploadErrorText("internal", "ru")).toBe("У нас что-то пошло не так. Попробуйте ещё раз.");
  });
});

describe("Z177-n44: file_damaged — одна фраза в /try и в окне кабинета", () => {
  it("окно «Загрузить планировку» берёт фразу /try, не свою копию", () => {
    expect(uploadError("file_damaged")).toBe(FILE_DAMAGED.ru);
    expect(uploadErrorText("file_damaged", "ru")).toBe(FILE_DAMAGED.ru);
    expect(uploadErrorText("file_damaged", "en")).toBe(FILE_DAMAGED.en);
    expect(signedInUploadError("file_damaged", "en")).toBe(FILE_DAMAGED.en);
    const dialog = src("components/lk/PlanUploadDialogs.tsx");
    expect(dialog).not.toMatch(/устроен непривычно/);                       // строка живёт в одном месте — lib/trial/steps.ts
    const occurrences = all(/(устроен непривычно)/g, [src("lib/trial/steps.ts"), src("components/trial/agent-text.ts"), dialog].join("\n"));
    expect(occurrences).toHaveLength(1);
  });
});

describe("Z177-n44: агент остановленной компании открывает /try — «доступ остановлен», не «войдите»", () => {
  it("экран stopped: та же фраза, что у отказа ручки; кнопки входа и формы нет; оба языка", () => {
    const ru = renderToStaticMarkup(createElement(AgentGate, { lang: "ru", kind: "stopped" }));
    expect(ru).toContain("Доступ компании остановлен");
    expect(ru).toContain(signedInUploadError("company_stopped", "ru"));
    expect(ru).toContain('data-testid="try-company-stopped"');
    expect(ru).not.toContain("Войти");
    expect(ru).not.toContain('type="file"');
    const en = renderToStaticMarkup(createElement(AgentGate, { lang: "en", kind: "stopped" }));
    expect(en).toContain("Your company&#x27;s access is stopped");
    expect(en).not.toMatch(/[а-яё]/i);
  });

  it("страница /try спрашивает сессию с readStopped и показывает stopped раньше «войдите»", () => {
    const page = src("app/try/page.tsx");
    expect(page).toMatch(/companyStoppedOfSession\(\)/);
    expect(page.indexOf('kind="stopped"')).toBeLessThan(page.indexOf('kind="login"'));
    expect(src("lib/trial/agent-actor.ts")).toMatch(/partnerSession\(true\)\)\?\.stopped === true/);
  });
});
