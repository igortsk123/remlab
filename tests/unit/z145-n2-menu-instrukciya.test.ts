import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ADMIN_ITEMS, LK_ITEMS, lkItemsFor } from "@/components/lk/menu";
import { permsOf } from "@/lib/access/roles";
import { LK_DOCS_HREF, PUBLIC_DOCS_HREF } from "@/components/partner-docs/ApiDocs";

(globalThis as { React?: unknown }).React = React;
// компонент без `import React` (автоматический JSX в сборке): тесту нужен глобальный React, как в lk-upload-heic.test.ts
const { ZavestiPartneraView } = await import("@/components/lk/ZavestiPartneraView");

// Z145-n2 (владелец TG 7544–7546, 28.12): документация API видна в меню «Админ» и в меню кабинета партнёра, у владельца есть инструкция «Как завести партнёра».
// Страница из меню «Админ» обязана жить в группе `(kabinet)` (там `AdminLayout` с каркасом и меню): страница без меню — ошибка (правило a3).

const ROOT = process.cwd();
const read = (f: string) => readFileSync(path.join(ROOT, f), "utf8");

describe("меню: документация API и инструкция", () => {
  it("«Админ»: пункты «Инструкция для программиста» и «Как завести партнёра» есть, у каждого страница в группе (kabinet)", () => {
    const doc = ADMIN_ITEMS.find((i) => i.label === "Инструкция для программиста");
    const how = ADMIN_ITEMS.find((i) => i.label === "Как завести партнёра");
    expect(doc?.href).toBe("/admin/dokumentaciya");
    expect(how?.href).toBe("/admin/kak-zavesti-partnera");
    // только свои две: `/admin/scheta` лежит вне группы (чинит a3 в a3-priemka-1228), её проверку не дублируем
    for (const it of [doc!, how!]) expect(existsSync(path.join(ROOT, "app/admin/(kabinet)", it.href.replace("/admin/", ""), "page.tsx")), `${it.href}: страницы в (kabinet) нет`).toBe(true);
  });

  it("кабинет партнёра: «Инструкция для программиста» ведёт на страницу кабинета и видна и администратору, и бухгалтеру", () => {
    expect(LK_ITEMS.find((i) => i.label === "Инструкция для программиста")?.href).toBe(LK_DOCS_HREF);
    expect(lkItemsFor(permsOf({ role: "admin", staffId: 1, canTry: false, canApi: false })).map((i) => i.label)).toContain("Инструкция для программиста");
    expect(lkItemsFor(permsOf({ role: "accountant", staffId: 2, canTry: false, canApi: false })).map((i) => i.label)).toContain("Инструкция для программиста");
    expect(existsSync(path.join(ROOT, "app/lk/dokumentaciya/page.tsx"))).toBe(true);
    expect(existsSync(path.join(ROOT, "app/partner/api/page.tsx"))).toBe(true);
    expect(PUBLIC_DOCS_HREF).toBe("/partner/api");
  });

  it("страница «Инструкция для программиста» в «Админ» показывает ту же инструкцию, что партнёру (ApiDocs), а не отдельный текст", () => {
    const src = read("app/admin/(kabinet)/dokumentaciya/page.tsx");
    expect(src).toContain("<ApiDocs share />");
    expect(src).not.toContain("redirect(");
  });
});

describe("инструкция «Как завести партнёра»: названия кнопок совпадают с экранами", () => {
  const html = renderToStaticMarkup(createElement(ZavestiPartneraView));
  const text = html.replace(/<[^>]+>/g, " ").replace(/&amp;/g, "&").replace(/&quot;/g, '"').replace(/\s+/g, " ");

  // [надпись в инструкции, файл, где она на экране]
  const LABELS: [string, string][] = [
    ["Добавить партнёра", "components/lk/PartnersView.tsx"],
    ["Название партнёра", "components/lk/PackageDialog.tsx"],
    ["Телефон для входа в кабинет", "components/lk/PackageDialog.tsx"],
    ["Почта партнёра", "components/lk/PackageDialog.tsx"],
    ["Размер пакета", "components/lk/PackageDialog.tsx"],
    ["Что это за пополнение", "components/lk/PackageDialog.tsx"],
    ["Оплачено по счёту", "lib/admin/partners-view.ts"],
    ["Компенсация по претензии", "lib/admin/partners-view.ts"],
    ["Изменить пакет", "components/lk/PartnersView.tsx"],
    ["Договор партнёра", "components/lk/PackageDialog.tsx"],
    ["Вход в кабинет", "components/lk/PartnersView.tsx"],
    ["Телефон для входа", "components/lk/AccessDialog.tsx"],
    ["Выдать код", "components/lk/AccessDialog.tsx"],
    ["Копировать", "components/lk/AccessDialog.tsx"],
    ["Получить код в Телеграме", "components/lk/login/PermanentStep.tsx"],   // Z4044: форма входа собрана из общих шагов
    ["Войти постоянным кодом", "components/lk/login/PhoneStep.tsx"],
    ["Создать ключ", "components/lk/KeysView.tsx"],
    ["Ключ создан", "components/lk/KeyDialogs.tsx"],
    ["Копировать ключ", "components/lk/KeyDialogs.tsx"],
    ["Сообщения о готовности", "components/lk/KeysView.tsx"],
    ["Загрузить планировку", "components/lk/PlansView.tsx"],
    ["Пределы API", "components/lk/PartnersView.tsx"],
    ["Начисления", "components/lk/PartnersView.tsx"],
    ["Выставленные счета", "components/lk/PartnersView.tsx"],
    ["Остановить доступ", "components/lk/PartnersView.tsx"],
    ["Вернуть доступ", "components/lk/PartnersView.tsx"],
  ];
  it("каждая надпись из инструкции есть и в инструкции, и в коде экрана", () => {
    for (const [label, file] of LABELS) {
      expect(text, `в инструкции нет «${label}»`).toContain(label);
      expect(read(file), `«${label}» нет в ${file}`).toContain(label);
    }
  });

  it("быстрые размеры и значения по умолчанию в инструкции те же, что в окне", () => {
    const v = read("lib/admin/partners-view.ts");
    expect(v).toContain("QUICK_SIZES = [10, 100, 250, 500, 1000, 2000, 5000]");
    expect(text).toContain("10, 100, 250, 500, 1 000, 2 000, 5 000");
    expect(read("components/lk/PackageDialog.tsx")).toContain('useState(edit ? String(edit.size) : "10")');
    expect(read("components/lk/PackageDialog.tsx")).toContain('edit ? (openInvoice ? "paid" : null) : "test"');
    expect(read("components/lk/PlanUploadDialogs.tsx")).toContain("MAX_MB = 15");
    expect(text).toContain("до 15 МБ");
  });

  it("порядок шагов 1–8, бот кабинета назван так же, как в экранах, ссылки на документацию есть", () => {
    const steps = [...html.matchAll(/aria-label="Шаг (\d+):/g)].map((m) => Number(m[1]));
    expect(steps).toEqual([1, 2, 3, 4, 5, 6, 7, 8]);
    expect(text).toContain("@Remlabenter_bot");
    expect(html).toContain('href="/partner/api"');
    expect(html).toContain('href="/admin/dokumentaciya"');
  });

  it("в тексте нет ключей, секретов и ссылок с ?k=", () => {
    expect(html).not.toMatch(/\?k=|sk_[a-z0-9]|rl_live|rlk_|Bearer\s+[A-Za-z0-9]{8}/i);
    expect(html).not.toMatch(/[0-9a-f]{32,}/i);
  });
});
