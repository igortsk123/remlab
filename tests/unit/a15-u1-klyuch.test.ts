import { readFileSync } from "node:fs";
import path from "node:path";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { KEY_IDLE_MS, OWN_KEY_READY, cleanPaste, idleExpired, keyHint, keyState } from "@/lib/lk/api-proverka-klyuch";

// Z177-q15 (шаг У1): каркас консоли «Проверка API» и поле ключа. vitest собирает .tsx без автоимпорта React — как в a15-obhod-toc.
(globalThis as { React?: unknown }).React = React;
const KEY = "rl_test_AbCdEfGhIjKlMnOpQrSt";
const read = (f: string) => readFileSync(path.join(process.cwd(), f), "utf8");

describe("ключ: чистые правила", () => {
  it("вставка: пробелы, переносы, кавычки и «Bearer» убираются", () => {
    expect(cleanPaste(`  "${KEY}"\n`)).toBe(KEY);
    expect(cleanPaste(`Bearer ${KEY}`)).toBe(KEY);
    expect(cleanPaste(`rl_test_AbCd EfGh\nIjKlMnOpQrSt`)).toBe(KEY);
  });
  it("вид ключа: пусто / похоже / не похоже", () => {
    expect(keyState("")).toBe("empty");
    expect(keyState(KEY)).toBe("ok");
    expect(keyState(KEY.replace("test", "live"))).toBe("ok");
    expect(keyState("rl_test_коротко")).toBe("bad");
    expect(keyState("sk_test_AbCdEfGhIjKlMnOpQrSt")).toBe("bad");
    expect(keyState(`${KEY}!`)).toBe("bad");
  });
  it("маска — ровно 12 знаков и многоточие; для не-ключа пусто", () => {
    expect(keyHint(KEY)).toBe("rl_test_AbCd…");
    expect(keyHint(KEY)).not.toContain("EfGh");
    expect(keyHint("мусор")).toBe("");
  });
  it("автоочистка: ровно через 15 минут", () => {
    expect(KEY_IDLE_MS).toBe(15 * 60 * 1000);
    expect(idleExpired(1000, 1000 + KEY_IDLE_MS - 1)).toBe(false);
    expect(idleExpired(1000, 1000 + KEY_IDLE_MS)).toBe(true);
  });
  it("«Свой ключ» выключен, пока не подключена ручка (шаг С1)", () => { expect(OWN_KEY_READY).toBe(false); });
});

describe("блок «Ключ»", () => {
  const html = async (props: Record<string, unknown>) => {
    const { KlyuchPole } = await import("@/components/lk/api-konsol/KlyuchPole");
    return renderToStaticMarkup(createElement(KlyuchPole, { source: "service", onSource: () => {}, value: "", onChange: () => {}, ownKeyReady: false, companyName: "ООО Север", ...props }));
  };
  it("по умолчанию — служебный ключ, поля ввода нет", async () => {
    const h = await html({});
    expect(h).toContain("Проверяем служебным ключом компании «ООО Север»");
    expect(h).not.toContain("proverka-klyuch-pole");
  });
  it("«Свой ключ» серый с объяснением, даже если выбран; поле не показываем", async () => {
    const h = await html({ source: "own", value: KEY });
    expect(h).toContain("Появится на следующем шаге");
    expect(h).toMatch(/<input[^>]*disabled[^>]*value="own"|<input[^>]*value="own"[^>]*disabled/);
    expect(h).not.toContain("proverka-klyuch-pole");
    expect(h).toContain("Проверяем служебным ключом");
  });
  it("когда включено: поле-пароль без автозаполнения, в подписи только маска", async () => {
    const h = await html({ source: "own", value: KEY, ownKeyReady: true });
    expect(h).toMatch(/<input[^>]*type="password"/);
    expect(h).toMatch(/<input[^>]*autoComplete="off"|<input[^>]*autocomplete="off"/i);
    const kem = /data-testid="proverka-klyuch-kem">([^<]*)</.exec(h)?.[1] ?? "";
    expect(kem).toContain("rl_test_AbCd…");
    expect(kem).not.toContain("EfGhIjKl");
    expect(h).toContain("Очистить ключ");
    expect(h).toContain("нигде не сохраняется");
  });
  it("вставили не ключ — подсказка и красное поле", async () => {
    const h = await html({ source: "own", value: "привет", ownKeyReady: true });
    expect(h).toContain("Это не похоже на ключ");
    expect(h).toContain("Проверяем служебным ключом");
  });
});

describe("ключ нигде не сохраняется и не уходит", () => {
  it("в файлах шага нет хранилищ, cookie, адреса и сети", () => {
    for (const f of ["lib/lk/api-proverka-klyuch.ts", "components/lk/api-konsol/KlyuchPole.tsx", "components/lk/api-konsol/Blok.tsx"]) {
      const src = read(f).replace(/\/\/.*$/gm, "");
      expect(src, f).not.toMatch(/localStorage|sessionStorage|document\.cookie|indexedDB|fetch\(|XMLHttpRequest|sendBeacon|location\.(search|hash)|history\./);
    }
  });
  it("экран не передаёт ключ ни в один запрос (пока ручки нет)", () => {
    const view = read("components/lk/ApiProverkaView.tsx");
    expect(view).not.toMatch(/x-proverka-key|ownKey[^;\n]*(fetch|headers|FormData|append)/);
    expect(view.split("\n").filter((l) => /\bownKey\b/.test(l)).length).toBe(2);   // только useState и передача в блок «Ключ»
  });
});

describe("экран: прежние четыре карточки на месте, метки «спишет»", () => {
  it("1–4 есть, метки: «Не спишет» ×2, «Спишет 1 планировку» ×1", async () => {
    const { ApiProverkaView } = await import("@/components/lk/ApiProverkaView");
    const h = renderToStaticMarkup(createElement(ApiProverkaView, { appUrl: "https://x.test", company: { id: "p1", name: "ООО Север" } }));
    for (const t of ["1. Остаток", "2. Загрузить планировку", "3. Статус", "4. Открыть тур", "Выбрать файл или фото"]) expect(h, t).toContain(t);
    expect((h.match(/Не спишет/g) ?? []).length).toBe(2);
    expect((h.match(/Спишет 1 планировку/g) ?? []).length).toBe(1);
    expect(h).toContain("Тест-сайт · тестовые планировки");
    expect(h).toContain("Свой ключ");
  });
});
