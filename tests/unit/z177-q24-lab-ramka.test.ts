// Z177-q24 (владелец TG 1169/1170, макет n56ю «/lab внутри Админа»): страницы конвейера /lab/mesh-audit, /lab/mesh-check, /lab/cutout-check — внутри рамки «Админ»
// (меню слева, группа «Каталог»; на телефоне — шапка и полоса «Каталог») ТОЛЬКО для вошедшего админа на тест-сайте с LAB_OPEN_FOR_ADMIN=1.
// По ключу проверяющего (без админа), на проде и без входа — прежний вид без меню. Функции страниц не меняются: меняется только рамка вокруг.
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import React, { createElement, isValidElement, type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const jar = vi.hoisted(() => ({ reviewer: undefined as string | undefined }));
const admin = vi.hoisted(() => ({ on: false }));
const nav = vi.hoisted(() => ({ path: "/lab/mesh-check" }));

vi.mock("next/headers", () => ({
  cookies: async () => ({ get: (n: string) => (n === "mesh_review" && jar.reviewer ? { value: jar.reviewer } : undefined) }),
  headers: async () => new Headers(),
}));
vi.mock("@/lib/admin/auth", () => ({ isAdminSession: async () => admin.on }));
vi.mock("next/navigation", () => ({ usePathname: () => nav.path }));

import { labVAdminke } from "@/lib/lab/v-adminke";
import { reviewerOk } from "@/lib/mesh-review/auth";
import { adminSectionsFor, katalogExternalFor } from "@/components/lk/menu";
import { LkShell } from "@/components/lk/Shell";
import { LAB_RAMKA_CSS, LAB_RAMKA_STRIP, LabRamka } from "@/components/lab/LabRamka";
import { LAB_KOREN_V_RAMKE, LabKoren, LabRamkaFlag } from "@/components/lab/LabKoren";
import { SiteChrome } from "@/components/SiteChrome";
import MeshReviewPage from "@/app/lab/mesh-review/page";
import { auditToCheckHref } from "@/lib/mesh-audit/check-href";

(globalThis as { React?: unknown }).React = React; // JSX компонентов в vitest — классический (React.createElement)
const read = (p: string) => readFileSync(p, "utf8");
const STRANICY = ["mesh-check", "cutout-check"] as const; // mesh-audit с Z177-q32 — переход на mesh-check (страницы входа там нет)

beforeEach(() => {
  jar.reviewer = undefined;
  admin.on = false;
  nav.path = "/lab/mesh-check";
});
afterEach(() => vi.unstubAllEnvs());

describe("когда рамка «Админ» есть (labVAdminke — одно условие)", () => {
  it("флаг 1 и вошёл админ — есть", async () => {
    vi.stubEnv("LAB_OPEN_FOR_ADMIN", "1");
    admin.on = true;
    expect(await labVAdminke()).toBe(true);
  });
  it("флаг 1, админа нет — нет; флаг не задан (прод) и админ вошёл — нет", async () => {
    vi.stubEnv("LAB_OPEN_FOR_ADMIN", "1");
    expect(await labVAdminke()).toBe(false);
    vi.stubEnv("LAB_OPEN_FOR_ADMIN", "");
    admin.on = true;
    expect(await labVAdminke()).toBe(false);
  });
  it("вход по ключу проверяющего без админа — страница открыта, но рамки нет (прежний вид)", async () => {
    vi.stubEnv("LAB_OPEN_FOR_ADMIN", "1");
    vi.stubEnv("MESH_REVIEW_SECRET", "s".repeat(32));
    const { cookieValue } = await import("@/lib/mesh-review/auth");
    jar.reviewer = cookieValue() ?? undefined;
    expect(jar.reviewer).toBeTruthy();
    expect(await reviewerOk()).toBe(true);
    expect(await labVAdminke()).toBe(false);
  });
  it("доступ спрашивает ту же функцию, своё условие не повторяет", () => {
    const auth = read("lib/mesh-review/auth.ts");
    expect(auth).toContain("await labVAdminke()");
    expect(auth).not.toMatch(/labOpenForAdmin\(\)\s*&&/);
  });
});

describe("рамка страниц /lab (LabRamka)", () => {
  const kids = createElement("p", null, "страница");
  it("без админа — страница как есть, без каркаса и без стиля", async () => {
    vi.stubEnv("LAB_OPEN_FOR_ADMIN", "1");
    const el = await LabRamka({ children: kids });
    const html = renderToStaticMarkup(el);
    expect(html).toBe("<p>страница</p>");
  });
  it("админ при флаге — каркас «Админ», полоса «Каталог», общая шапка сайта спрятана", async () => {
    vi.stubEnv("LAB_OPEN_FOR_ADMIN", "1");
    admin.on = true;
    const el = (await LabRamka({ children: kids })) as ReactElement<{ children: ReactNode[] }>;
    const [style, shell] = el.props.children as [ReactElement<Record<string, unknown>>, ReactElement<Record<string, unknown>>];
    expect(el.props).toMatchObject({ "data-celi44": true, className: "contents" });
    expect(style.props.children).toBe(LAB_RAMKA_CSS);
    expect(shell.type).toBe(LkShell);
    expect(shell.props).toMatchObject({ area: "admin", exitAction: "/admin/exit", labOpen: true, stripSection: LAB_RAMKA_STRIP });
    const inner = shell.props.children as ReactElement<{ children: ReactNode }>;
    expect(inner.type).toBe(LabRamkaFlag);
    expect(inner.props.children).toBe(kids);
  });
  it("стиль рамки прячет метку общей шапки и ставит отступ липких разделов", () => {
    expect(LAB_RAMKA_CSS).toContain("[data-site-chrome]{display:none}");
    expect(LAB_RAMKA_CSS).toContain(":root{--site-header-h:0px!important}"); // SiteHeader пишет высоту в style корня — без !important разделы уйдут под шапку
    expect(LAB_RAMKA_CSS).toContain("(max-width:767px){:root{--site-header-h:130px!important}}");
  });
  it("общая шапка, подвал и плашка cookie — под меткой data-site-chrome (кроме /lk и /admin, где их нет)", () => {
    nav.path = "/lab/mesh-audit";
    expect(renderToStaticMarkup(createElement(SiteChrome, null, createElement("header", null, "ш")))).toBe('<div data-site-chrome="true" class="contents"><header>ш</header></div>');
    nav.path = "/admin/partners";
    expect(renderToStaticMarkup(createElement(SiteChrome, null, createElement("header", null, "ш")))).toBe("");
  });
  it("у каждой из трёх страниц, у mesh-review (Z3184) и у z44 (Z3185) своя раскладка с рамкой; раскладки самой /lab нет", () => {
    for (const s of [...STRANICY, "mesh-review", "z44-nekorrektnye"]) expect(read(`app/lab/${s}/layout.tsx`), s).toContain("<LabRamka>{children}</LabRamka>");
    for (const s of ["app/lab/layout.tsx"]) expect(existsSync(s), s).toBe(false);
  });
  it("пропсы каркаса — одно место на Админ и /lab", () => {
    expect(read("app/admin/(kabinet)/layout.tsx")).toContain("{...adminRamka()}");
    expect(read("components/lab/LabRamka.tsx")).toContain("{...adminRamka()}");
    for (const f of ["app/admin/(kabinet)/layout.tsx", "components/lab/LabRamka.tsx"]) expect(read(f), f).not.toContain("вход по ключу владельца");
  });
});

describe("корень страниц (LabKoren): один <main> на странице", () => {
  const kids = createElement("h1", null, "Приёмка мешей");
  it("вне рамки — прежний <main> с прежними классами", () => {
    expect(renderToStaticMarkup(createElement(LabKoren, { className: "mx-auto flex max-w-6xl", children: kids }))).toBe('<main class="mx-auto flex max-w-6xl"><h1>Приёмка мешей</h1></main>');
  });
  it("в рамке — <div> без полей и ширины (их даёт каркас), заголовок крупнее", () => {
    const html = renderToStaticMarkup(createElement(LabRamkaFlag, { children: createElement(LabKoren, { className: "mx-auto flex max-w-6xl", children: kids }) })).replaceAll("&amp;", "&").replaceAll("&gt;", ">");
    expect(html).toBe(`<div data-lab-koren="true" class="${LAB_KOREN_V_RAMKE}"><h1>Приёмка мешей</h1></div>`);
    expect(html).not.toContain("<main");
    // заголовок крупнее — стилем рамки по метке (утилиты с [&_h1] сборка не собрала — видно на кадре вырезок)
    expect(LAB_RAMKA_CSS).toContain("[data-lab-koren] h1,[data-lab-koren] h1>span:first-child{font-size:var(--text-display-xs)");
    expect(LAB_RAMKA_CSS).toContain("@media (min-width:768px){[data-lab-koren] h1,[data-lab-koren] h1>span:first-child{font-size:var(--text-display-sm)");
  });
  it("страницы и доски рисуют корень через LabKoren, своего <main> под данными нет", () => {
    for (const f of ["components/lab/MeshCheckBoard.tsx", "components/lab/CutoutCheckBoard.tsx"]) {
      const s = read(f);
      expect(s, f).toContain("<LabKoren className=");
      expect(s, f).not.toContain("<main className=\"mx-auto flex max-w-6xl");
    }
    // форма входа — только вне рамки (в рамке админ уже вошёл), её <main> прежний
    for (const s of STRANICY) expect(read(`app/lab/${s}/page.tsx`), s).toContain('<main className="mx-auto max-w-5xl px-4">');
  });
});

describe("меню и полоса телефона", () => {
  const katalog = (labOpen: boolean) => adminSectionsFor({ labOpen }).find((s) => s.title === "Каталог")!.items;
  it("с флагом: «Каталог» = Магазины + три страницы, обычные ссылки внутри Админа", () => {
    expect(katalog(true).map((i) => i.label)).toEqual(["Магазины", "Проверка мешей", "Проверка вырезок"]);
    for (const i of katalogExternalFor(true)) expect([i.external, i.hint, i.lab]).toEqual([undefined, undefined, true]);
  });
  it("без флага (прод): новая вкладка и подсказка про ключ — как было", () => {
    for (const i of katalogExternalFor(false)) expect([i.external, i.hint, i.lab]).toEqual([true, "откроется с вашим ключом проверяющего", undefined]);
  });

  const shell = (stripSection?: string) =>
    renderToStaticMarkup(createElement(LkShell, { area: "admin", account: { name: "Владелец", hint: "х" }, exitAction: "/admin/exit", labOpen: true, stripSection, children: createElement("p", null, "с") }));
  const strip = (html: string) => html.slice(html.indexOf('aria-label="Разделы"'), html.indexOf("</nav>", html.indexOf('aria-label="Разделы"')));
  const chips = (html: string) => [...strip(html).matchAll(/<a [^>]*>([^<]+)<\/a>/g)].map((m) => m[1]);

  it("на /lab/* полоса — подпись «Каталог:» и четыре ссылки группы, текущая подсвечена", () => {
    nav.path = "/lab/mesh-check";
    const html = shell(LAB_RAMKA_STRIP);
    expect(strip(html)).toContain(">Каталог:</span>");
    expect(chips(html)).toEqual(["Магазины", "Проверка мешей", "Проверка вырезок"]);
    expect(strip(html)).toMatch(/aria-current="page"[^>]*>Проверка мешей</);
    // в боковом меню ПК пункт тоже подсвечен и открывается в той же вкладке
    const side = html.slice(html.indexOf('aria-label="Разделы кабинета"'));
    const a = side.match(/<a [^>]*href="\/lab\/mesh-check"[^>]*>/)?.[0] ?? "";
    expect(a).toContain('aria-current="page"');
    expect(a).not.toContain("target=");
  });
  it("на /admin/* полоса прежняя: свои пункты кабинета, страниц /lab и подписи нет", () => {
    nav.path = "/admin/magaziny";
    const html = shell();
    expect(strip(html)).not.toContain("Каталог:");
    expect(chips(html)).toContain("Партнёры");
    expect(chips(html)).toContain("Магазины");
    for (const l of ["Проверка мешей", "Проверка вырезок"]) expect(chips(html)).not.toContain(l);
  });
  it("элемент рамки — React-элемент, а не строка (страница рендерится внутри)", async () => {
    vi.stubEnv("LAB_OPEN_FOR_ADMIN", "1");
    admin.on = true;
    expect(isValidElement(await LabRamka({ children: null }))).toBe(true);
  });
});

// Z3034 (план Астры №121, О9): маршруты проверок /lab зафиксированы — какие адреса действуют и что рамка «Админ» одна на страницу (не двойная).
const filesUnder = (dir: string): string[] => readdirSync(dir, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? filesUnder(join(dir, e.name)) : [join(dir, e.name)]));
const layoutsUnder = (dir: string): string[] => filesUnder(dir).filter((f) => f.endsWith("/layout.tsx"));
const WITH_RAMKA = ["cutout-check", "mesh-audit", "mesh-check", "mesh-review", "z44-nekorrektnye"]; // страницы с рамкой (mesh-audit — только переход на mesh-check; mesh-review — Z3184; z44 — Z3185)

describe("маршруты /lab: действующие адреса и единственная рамка (Z3034)", () => {
  it("действуют ровно пять адресов под /lab (плюс сама /lab) — новый без решения не появится", () => {
    const dirs = readdirSync("app/lab", { withFileTypes: true }).filter((e) => e.isDirectory()).map((e) => e.name).sort();
    expect(dirs).toEqual(["cutout-check", "mesh-audit", "mesh-check", "mesh-review", "z44-nekorrektnye"]);
    expect(existsSync("app/lab/page.tsx")).toBe(true);
    for (const d of dirs) expect(existsSync(`app/lab/${d}/page.tsx`), d).toBe(true);
  });
  it("раскладка с рамкой — только у пяти страниц; вложенных раскладок и раскладки самой /lab нет", () => {
    expect(layoutsUnder("app/lab").sort()).toEqual(WITH_RAMKA.map((s) => `app/lab/${s}/layout.tsx`));
  });
  it("в каждой раскладке рамка одна: один импорт, один тег <LabRamka>, дети внутри", () => {
    for (const s of WITH_RAMKA) {
      const src = read(`app/lab/${s}/layout.tsx`);
      expect(src.match(/<LabRamka>/g), s).toHaveLength(1);
      expect(src.match(/<\/LabRamka>/g), s).toHaveLength(1);
      expect(src.match(/import \{ LabRamka \}/g), s).toHaveLength(1);
      expect(src, s).toContain("<LabRamka>{children}</LabRamka>");
    }
  });
  it("рамку не ставит ни одна страница /lab и ни одна раскладка вне /lab — двойной рамки нет; каркас рисует один LabRamka", () => {
    for (const f of filesUnder("app/lab").filter((x) => !x.endsWith("/layout.tsx") && /\.tsx?$/.test(x))) expect(read(f), f).not.toMatch(/LabRamka|LkShell/);
    for (const f of layoutsUnder("app").filter((x) => !x.startsWith("app/lab/"))) expect(read(f), f).not.toContain("<LabRamka");
    expect(read("components/lab/LabRamka.tsx").match(/<LkShell/g)).toHaveLength(1);
  });
  it("старый адрес /lab/mesh-audit только переводит на /lab/mesh-check, номер страницы сохраняется", () => {
    expect(read("app/lab/mesh-audit/page.tsx")).toContain("redirect(auditToCheckHref(page))");
    expect(auditToCheckHref("3")).toMatch(/^\/lab\/mesh-check\?s=[^&]+&p=3$/);
    expect(auditToCheckHref("1")).not.toContain("&p=");
    expect(auditToCheckHref(undefined)).toMatch(/^\/lab\/mesh-check\?s=[^&]+$/);
    expect(auditToCheckHref("0")).toBe(auditToCheckHref(undefined)); // кривое значение — первая страница
  });
  it("адреса /lab в меню «Каталог» — действующие страницы с рамкой", () => {
    const hrefs = adminSectionsFor({ labOpen: true }).find((s) => s.title === "Каталог")!.items.map((i) => i.href).filter((h) => h.startsWith("/lab/")).sort();
    expect(hrefs).toEqual(["/lab/cutout-check", "/lab/mesh-check"]);
    for (const h of hrefs) expect(WITH_RAMKA).toContain(h.slice("/lab/".length));
  });
});

// Z3184 (план Астры №123, О9): рамка проверки ориентаций /lab/mesh-review — страница остаётся рабочей, а рамка «Админ» на ней одна.
describe("рамка проверки ориентаций /lab/mesh-review (Z3184)", () => {
  const page = () => createElement(MeshReviewPage);
  const mains = (html: string) => html.match(/<main[ >]/g)?.length ?? 0;
  const sideMenus = (html: string) => html.match(/aria-label="Разделы кабинета"/g)?.length ?? 0;

  it("страница рисует корень через LabKoren, своего <main> под рамкой нет; сама страница рамку не ставит", () => {
    const src = read("app/lab/mesh-review/page.tsx");
    expect(src).toContain('<LabKoren className="mx-auto max-w-5xl px-4">');
    expect(src).not.toContain("<main");
    expect(src).not.toMatch(/LabRamka|LkShell/);
  });
  it("без админа (код проверяющего, прод) — прежний вид: один <main> с прежними классами, без меню, страница на месте", async () => {
    vi.stubEnv("LAB_OPEN_FOR_ADMIN", "1");
    const html = renderToStaticMarkup(await LabRamka({ children: page() }));
    expect(html).toContain('<main class="mx-auto max-w-5xl px-4">');
    expect(mains(html)).toBe(1);
    expect(sideMenus(html)).toBe(0);
    expect(html).toContain("Загрузка…");
  });
  it("вошедший админ на тест-сайте — внутри каркаса «Админ»: меню одно, <main> один (каркаса), страница на месте, корень помечен для стиля", async () => {
    vi.stubEnv("LAB_OPEN_FOR_ADMIN", "1");
    admin.on = true;
    nav.path = "/lab/mesh-review";
    const html = renderToStaticMarkup(await LabRamka({ children: page() }));
    expect(sideMenus(html)).toBe(1);
    expect(mains(html)).toBe(1);
    expect(html).toContain("data-lab-koren");
    expect(html).not.toContain("mx-auto max-w-5xl px-4");
    expect(html).toContain("Загрузка…");
  });
  it("двойная рамка видна: вложенная рамка даёт два меню и два <main> — проверка выше на такое красная", async () => {
    vi.stubEnv("LAB_OPEN_FOR_ADMIN", "1");
    admin.on = true;
    nav.path = "/lab/mesh-review";
    const dvojnaya = renderToStaticMarkup(await LabRamka({ children: await LabRamka({ children: page() }) }));
    expect(sideMenus(dvojnaya)).toBe(2);
    expect(mains(dvojnaya)).toBe(2);
  });
});
