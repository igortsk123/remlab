import { readFileSync } from "node:fs";
import path from "node:path";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { KEY_IDLE_MS, OWN_KEY_READY, cleanPaste, idleExpired, keyHint, keyState } from "@/lib/lk/api-proverka-klyuch";
import { KEY_RE } from "@/lib/partner-api/key-format";
import { KEY_RE as SERVER_KEY_RE } from "@/lib/partner-api/keys";

// Z177-q15 (шаг У1): каркас консоли «Проверка API» и поле ключа. vitest собирает .tsx без автоимпорта React — как в a15-obhod-toc.
(globalThis as { React?: unknown }).React = React;
const TAIL = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdefg";   // ровно 43 знака, как у настоящего ключа
const KEY = `rl_test_${TAIL}`;
const read = (f: string) => readFileSync(path.join(process.cwd(), f), "utf8");

describe("ключ: чистые правила", () => {
  it("вставка: пробелы, переносы, кавычки и «Bearer» убираются", () => {
    expect(cleanPaste(`  "${KEY}"\n`)).toBe(KEY);
    expect(cleanPaste(`Bearer ${KEY}`)).toBe(KEY);
    expect(cleanPaste(`rl_test_AbCd EfGhIjKlMnOpQrStUvWx\nYz0123456789abcdefg`)).toBe(KEY);
  });
  it("вид ключа: пусто / похоже / не похоже", () => {
    expect(keyState("")).toBe("empty");
    expect(keyState(KEY)).toBe("ok");
    expect(keyState(KEY.replace("test", "live"))).toBe("ok");
    expect(keyState("rl_test_коротко")).toBe("bad");
    expect(keyState(`sk_test_${TAIL}`)).toBe("bad");
    expect(keyState(`${KEY}!`)).toBe("bad");
  });
  it("правило одно с сервером: ровно 43 знака, тот же объект, а не копия", () => {
    expect(KEY_RE).toBe(SERVER_KEY_RE);
    expect(keyState(KEY.slice(0, -1))).toBe("bad");                   // 42 — сервер ответил бы 400 bad_key
    expect(keyState(`${KEY}x`)).toBe("bad");                          // 44
    expect(keyState(`rl_test_${"A".repeat(16)}`)).toBe("bad");        // 16 знаков раньше страница считала ключом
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
  it("когда включено: обычное поле (не пароль — иначе браузер предложит сохранить), с маской и без автозаполнения", async () => {
    const h = await html({ source: "own", value: KEY, ownKeyReady: true });
    const input = /<input[^>]*>/.exec(h.slice(h.indexOf("proverka-klyuch-ryad")))?.[0] ?? "";
    expect(input).toContain('type="text"');
    expect(h).not.toMatch(/type="password"/);
    expect(input).toMatch(/autoComplete="off"/i);
    expect(input).toContain("text-security");                               // маска точками средствами вида, а не типом поля
    expect(input).not.toMatch(/\sname="/);
    expect(input).toMatch(/spellcheck="false"/i);                              // правка 3: не подчёркивать и не «исправлять» ключ
    const src = read("components/lk/api-konsol/KlyuchPole.tsx");             // autocapitalize/autocorrect Input к полю не пропускает — ставим на поле сами
    expect(src).toMatch(/setAttribute\("autocapitalize", "off"\)/);
    expect(src).toMatch(/setAttribute\("autocorrect", "off"\)/);
    const kem = /data-testid="proverka-klyuch-kem">([^<]*)</.exec(h)?.[1] ?? "";
    expect(kem).toContain("rl_test_AbCd…");
    expect(kem).not.toContain("EfGhIjKl");
    expect(h).toContain("нигде не сохраняется");
  });
  it("кнопки «Показать» и «Очистить» стоят внутри поля (в одном блоке с ним)", async () => {
    const h = await html({ source: "own", value: KEY, ownKeyReady: true });
    const box = /<div[^>]*data-testid="proverka-klyuch-ryad"[^>]*>(.*?)<\/div><p/s.exec(h)?.[1] ?? "";
    expect(box).toContain("<input");
    expect(box).toContain("Показать");
    expect(box).toContain("Очистить");
  });
  it("вставили не ключ — подсказка и красное поле", async () => {
    const h = await html({ source: "own", value: "привет", ownKeyReady: true });
    expect(h).toContain("Это не похоже на ключ");
    expect(h).toContain("Проверяем служебным ключом");
  });
});

describe("ключ нигде не сохраняется и не уходит", () => {
  it("в файлах шага нет хранилищ, cookie, адреса и сети", () => {
    for (const f of ["lib/lk/api-proverka-klyuch.ts", "lib/partner-api/key-format.ts", "components/lk/api-konsol/KlyuchPole.tsx", "components/lk/api-konsol/Blok.tsx"]) {
      const src = read(f).replace(/\/\/.*$/gm, "");
      expect(src, f).not.toMatch(/localStorage|sessionStorage|document\.cookie|indexedDB|fetch\(|XMLHttpRequest|sendBeacon|location\.(search|hash)|history\./);
    }
  });
  it("экран не передаёт ключ ни в один запрос (пока ручки нет)", () => {
    const view = read("components/lk/ApiProverkaView.tsx");
    expect(view).not.toMatch(/x-proverka-key|ownKey[^;\n]*(fetch|headers|FormData|append)/);
    expect(view.split("\n").filter((l) => /\bownKey\b/.test(l)).length).toBe(2);   // только useState и передача в блок «Ключ»
  });
  it("key-format.ts без зависимостей (его берёт и браузер): ни одного import", () => {
    expect(read("lib/partner-api/key-format.ts")).not.toMatch(/^\s*import\s/m);
  });
});

describe("шапка: метка по режиму компании, подзаголовок без «без ключей»", () => {
  const head = async (mode?: string) => {
    const { Shapka } = await import("@/components/lk/api-konsol/Blok");
    return renderToStaticMarkup(createElement(Shapka, { mode, companyName: "ООО Юг" } as never));
  };
  it("подзаголовок как в макете; слов «без ключей и терминала» нет", async () => {
    const h = await head("test");
    expect(h).toContain("Запросы идут через настоящий API — так же, как с сайта партнёра.");
    expect(h).not.toContain("без ключей");
  });
  it("режим «тест» — «Тест-сайт · тестовые планировки, настоящие деньги не тратятся» (зелёная; текст env.test)", async () => {
    const h = await head("test");
    expect(h).toContain("Тест-сайт · тестовые планировки, настоящие деньги не тратятся");
    expect(h).toContain("text-success-primary");
  });
  it("режим «рабочий» — красная метка про настоящее списание (env.live) и НЕТ обещания «деньги не тратятся»", async () => {
    const h = await head("live");
    expect(h).toContain("Тест-сайт");
    expect(h).toContain("Рабочий API · компания «ООО Юг» · планировки списываются по-настоящему");
    expect(h).toContain("text-error-primary");
    expect(h).not.toContain("деньги не тратятся");
    expect(h).not.toContain("text-success-primary");
  });
  it("компания не выбрана (владелец) — только «Тест-сайт», без обещаний про деньги", async () => {
    const h = await head(undefined);
    expect(h).toContain("Тест-сайт");
    expect(h).not.toContain("Рабочий API");
    expect(h).not.toContain("деньги не тратятся");
  });
});

describe("экран: прежние четыре карточки на месте, метки «спишет», режим берётся у компании", () => {
  const view = async (company: Record<string, unknown>) => {
    const { ApiProverkaView } = await import("@/components/lk/ApiProverkaView");
    return renderToStaticMarkup(createElement(ApiProverkaView, { appUrl: "https://x.test", company } as never));
  };
  it("1–4 есть, метки: «Не спишет» ×2, «Спишет 1 планировку» ×1", async () => {
    const h = await view({ id: "p1", name: "ООО Север", mode: "test" });
    for (const t of ["1. Остаток", "2. Загрузить планировку", "3. Статус", "4. Открыть тур", "Выбрать файл или фото"]) expect(h, t).toContain(t);
    expect((h.match(/Не спишет/g) ?? []).length).toBe(2);
    expect((h.match(/Спишет 1 планировку/g) ?? []).length).toBe(1);
    expect(h).toContain("Тест-сайт");
    expect(h).toContain("Свой ключ");
  });
  it("компания в режиме «рабочий» — на странице красная метка, а не «деньги не тратятся»", async () => {
    const h = await view({ id: "p2", name: "ООО Юг", mode: "live" });
    expect(h).toContain("списываются по-настоящему");
    expect(h).not.toContain("деньги не тратятся");
  });
});
