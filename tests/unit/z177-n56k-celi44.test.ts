// Z177-n56к (d1): цели нажатия ≥ 44 px на телефоне — одно правило в общих компонентах ЛК/Админа (c5: цели < 44 на 28 экранах из 31).
// Правило — `components/base/celi44.ts`; включается меткой `data-celi44` в раскладках ЛК и Админа, на ПК вид не меняется (только `max-sm:`).
import { readFileSync } from "node:fs";
import path from "node:path";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CELI44_H, CELI44_METKA, CELI44_W } from "@/components/base/celi44";

(globalThis as { React?: unknown }).React = React;
const read = (f: string) => readFileSync(path.join(process.cwd(), f), "utf8");

describe("цель ≥ 44 px на телефоне — общее правило", () => {
  it("классы только для телефона (max-sm) и только при метке на странице — ПК и публичный сайт не меняются", () => {
    for (const c of [CELI44_H, CELI44_W]) {
      expect(c.startsWith("max-sm:[:root:has([data-celi44])_&]:")).toBe(true);
      expect(c.split(" ")).toHaveLength(1);
    }
    expect(CELI44_H.endsWith(":min-h-11")).toBe(true);   // 11 × 4 px = 44 px
    expect(CELI44_W.endsWith(":min-w-11")).toBe(true);
    expect(CELI44_METKA).toBe("data-celi44");
  });

  it("метка стоит в раскладках ЛК и Админа и не ломает раскладку (display: contents)", () => {
    expect(read("app/lk/layout.tsx")).toMatch(/<div data-celi44 className="contents">\{children\}<\/div>/);
    expect(read("app/admin/(kabinet)/layout.tsx")).toMatch(/<div data-celi44 className="contents">\s*<LkShell/);
    // вход Админа — вне рамки кабинета (Z144): метка на самой странице, как /lk/vhod под app/lk/layout.tsx (Z177-n56т: «Телефон» 40 → 44)
    expect(read("app/admin/vhod/page.tsx")).toMatch(/<div data-celi44 className="contents"><LoginForm [^>]*admin \/><\/div>/);
  });

  it("общие компоненты берут правило из одного места", () => {
    const uses: [string, string[]][] = [
      ["components/base/buttons/button.tsx", ["CELI44_H", "CELI44_W"]],
      ["components/base/input/input.tsx", ["CELI44_H"]],
      ["components/base/select/select-native.tsx", ["CELI44_H"]],
      ["components/application/tabs/tabs.tsx", ["CELI44_H"]],
      ["components/base/dropdown/dropdown.tsx", ["CELI44_H", "CELI44_W"]],
    ];
    for (const [f, names] of uses) {
      const s = read(f);
      expect(s, f).toContain('from "@/components/base/celi44"');
      for (const n of names) expect(s, `${f}: ${n}`).toMatch(new RegExp(`^\\s*${n},$`, "m"));
      expect(s, f).not.toContain("[:root:has([data-celi44])");   // класс не продублирован строкой — только константа
    }
  });

  it("ссылка на файл договора в карточке партнёра — то же правило, вид на ПК прежний", () => {
    const s = read("components/lk/PartnerPanels.tsx");
    expect(s).toContain('download className={cx("text-brand-secondary hover:underline max-sm:inline-flex max-sm:items-center", CELI44_H)}');
  });

  it("«Пополнить» на ЛК · Лимит (TopupButton) — оба размера, и неактивная, несут классы цели (c5e: 309×36 и 343×40 — сборка без правила)", async () => {
    const { TopupButton } = await import("@/components/lk/LimitView");
    for (const size of ["sm", "md"] as const) {
      for (const needContract of [false, true]) {
        const html = renderToStaticMarkup(createElement(TopupButton, { size, needContract, onPress: () => {} })).replaceAll("&amp;", "&");
        expect(html, `${size}/${needContract}`).toContain(CELI44_H);
        expect(html).toContain("Пополнить");
      }
    }
  });

  it("ссылки внутри текста не трогаем (директор 30.12): у строчных ссылок в абзацах правила нет", () => {
    // Отдельно стоящие ссылки (файл договора, «Просмотр» в журнале) правило получают по месту — их список открыт.
    // Строчные <a>/<Link> внутри предложения (Как завести, Документация API, окно УПД, письмо на входе, «Все счета») — исключение WCAG 2.5.8.
    for (const f of ["components/lk/ZavestiPartneraView.tsx", "components/partner-docs/ApiDocs.tsx", "components/lk/UpdDialog.tsx", "components/lk/LoginForm.tsx", "components/lk/PartnerPage.tsx"]) {
      expect(read(f), f).not.toMatch(/CELI44|celi44/);
    }
    // само правило — только под меткой кабинета и только телефон: на публичных страницах (без data-celi44) не действует
    expect(read("app/layout.tsx")).not.toMatch(/data-celi44|CELI44/);
  });

  it("Button любого размера и вида несёт классы цели", async () => {
    const { Button } = await import("@/components/base/buttons/button");
    for (const size of ["sm", "md", "lg"] as const) {
      for (const color of ["primary", "secondary", "link-color"] as const) {
        const html = renderToStaticMarkup(createElement(Button, { size, color }, "Изменить")).replaceAll("&amp;", "&");   // в разметке «&» экранирован
        expect(html, `${size}/${color}`).toContain(CELI44_H);
        expect(html, `${size}/${color}`).toContain(CELI44_W);
      }
    }
  });
});
