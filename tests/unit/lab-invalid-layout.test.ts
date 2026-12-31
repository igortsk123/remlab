// Z3185 (план Астры №124, О9): /lab/z44-nekorrektnye — страница разбора «Планировка некорректна» — открывается внутри рамки «Админ» (группа «Каталог», как проверка мешей и вырезок).
// Рамка только вокруг: условие «кто видит рамку» (labVAdminke) и условие «кого пускают» (reviewerOk) — одни и те же, вход не меняется:
// админ при флаге — рамка и страница; ключ проверяющего без админа — страница без рамки; без входа — форма входа; прод (флага нет) — как было.
import { existsSync, readFileSync, readdirSync } from "node:fs";
import React, { createElement, type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const jar = vi.hoisted(() => ({ reviewer: undefined as string | undefined }));
const admin = vi.hoisted(() => ({ on: false }));
const nav = vi.hoisted(() => ({ path: "/lab/z44-nekorrektnye" }));

vi.mock("next/headers", () => ({
  cookies: async () => ({ get: (n: string) => (n === "mesh_review" && jar.reviewer ? { value: jar.reviewer } : undefined) }),
  headers: async () => new Headers(),
}));
vi.mock("@/lib/admin/auth", () => ({ isAdminSession: async () => admin.on }));
vi.mock("next/navigation", () => ({ usePathname: () => nav.path }));

import Layout from "@/app/lab/z44-nekorrektnye/layout";
import { LAB_RAMKA_STRIP, LabRamka } from "@/components/lab/LabRamka";
import { LabRamkaFlag } from "@/components/lab/LabKoren";
import { LkShell } from "@/components/lk/Shell";
import { adminSectionsFor } from "@/components/lk/menu";
import { cookieValue, reviewerOk } from "@/lib/mesh-review/auth";

(globalThis as { React?: unknown }).React = React; // JSX компонентов в vitest — классический (React.createElement)
const DIR = "app/lab/z44-nekorrektnye";
const read = (p: string) => readFileSync(p, "utf8");
const kids = createElement("p", null, "разбор");

beforeEach(() => {
  jar.reviewer = undefined;
  admin.on = false;
  vi.stubEnv("LAB_OPEN_FOR_ADMIN", "1");
  vi.stubEnv("MESH_REVIEW_SECRET", "s".repeat(32));
});
afterEach(() => vi.unstubAllEnvs());

describe("раскладка /lab/z44-nekorrektnye: одна рамка «Админ» вокруг страницы", () => {
  it("раскладка отдаёт один LabRamka с детьми внутри — не свой каркас и не двойная рамка", () => {
    const el = Layout({ children: kids }) as ReactElement<{ children: ReactNode }>;
    expect(el.type).toBe(LabRamka);
    expect(el.props.children).toBe(kids);
    const src = read(`${DIR}/layout.tsx`);
    expect(src.match(/<LabRamka>/g)).toHaveLength(1);
    expect(src.match(/<\/LabRamka>/g)).toHaveLength(1);
    expect(src).toContain("<LabRamka>{children}</LabRamka>");
    expect(src.replace(/\/\/.*$/gm, "")).not.toMatch(/LkShell|labVAdminke|reviewerOk/); // своё условие и каркас не повторяет (комментарии не в счёт)
  });
  it("рамку не ставит сама страница и её части; раскладка в папке одна", () => {
    const files = readdirSync(DIR).filter((f) => /\.tsx?$/.test(f) && f !== "layout.tsx");
    expect(files).toEqual(expect.arrayContaining(["page.tsx", "Razobrano.tsx"]));
    for (const f of files) expect(read(`${DIR}/${f}`), f).not.toMatch(/LabRamka|LkShell/);
    expect(readdirSync(DIR).filter((f) => f.startsWith("layout."))).toEqual(["layout.tsx"]);
    expect(existsSync("app/lab/layout.tsx")).toBe(false); // над /lab раскладки нет — иначе рамка легла бы дважды
  });
});

describe("кто видит рамку (и значит — расположение в «Каталоге»)", () => {
  it("админ при флаге — каркас «Админ» с полосой «Каталог» и страница внутри", async () => {
    admin.on = true;
    const el = (await LabRamka((Layout({ children: kids }) as ReactElement<{ children: ReactNode }>).props)) as ReactElement<{ children: ReactNode[] }>;
    const shell = el.props.children[1] as ReactElement<Record<string, unknown>>;
    expect(shell.type).toBe(LkShell);
    expect(shell.props).toMatchObject({ area: "admin", stripSection: LAB_RAMKA_STRIP });
    expect(LAB_RAMKA_STRIP).toBe("Каталог");
    const inner = shell.props.children as ReactElement<{ children: ReactNode }>;
    expect(inner.type).toBe(LabRamkaFlag);
    expect(inner.props.children).toBe(kids);
  });
  it("без админа (даже с ключом проверяющего) и на проде — страница как есть, без рамки", async () => {
    const plain = async () => renderToStaticMarkup((await LabRamka((Layout({ children: kids }) as ReactElement<{ children: ReactNode }>).props)) as ReactElement);
    expect(await plain()).toBe("<p>разбор</p>");
    jar.reviewer = cookieValue() ?? undefined;
    expect(await plain()).toBe("<p>разбор</p>");
    admin.on = true;
    vi.stubEnv("LAB_OPEN_FOR_ADMIN", "");
    expect(await plain()).toBe("<p>разбор</p>");
  });
  it("сама страница в меню «Каталог» не добавлена этой задачей: прежние три пункта на месте", () => {
    const items = adminSectionsFor({ labOpen: true }).find((s) => s.title === "Каталог")!.items.map((i) => i.label);
    expect(items.slice(0, 3)).toEqual(["Магазины", "Проверка мешей", "Проверка вырезок"]);
  });
});

describe("разрешённый вход сохраняется (страница спрашивает reviewerOk, а не рамку)", () => {
  it("страница сперва проверяет доступ и без него показывает только форму входа", () => {
    const page = read(`${DIR}/page.tsx`);
    expect(page).toContain('import { reviewerOk } from "@/lib/mesh-review/auth";');
    expect(page).toContain("if (!(await reviewerOk()))");
    expect(page.indexOf("if (!(await reviewerOk()))")).toBeLessThan(page.indexOf("await vseSluchai()")); // данные читаются только после проверки доступа
    expect(page).toContain('<MeshAuditLogin title="Некорректные планировки — вход" />');
  });
  it("админ при флаге пускается без ключа; ключ проверяющего без админа пускается; без входа и без секрета — нет", async () => {
    expect(await reviewerOk()).toBe(false); // без входа
    admin.on = true;
    expect(await reviewerOk()).toBe(true); // админ при флаге
    admin.on = false;
    jar.reviewer = cookieValue() ?? undefined;
    expect(jar.reviewer).toBeTruthy();
    expect(await reviewerOk()).toBe(true); // ключ проверяющего
    jar.reviewer = "чужой";
    expect(await reviewerOk()).toBe(false); // чужая кука
  });
  it("на проде (флага нет) админ без ключа не проходит — рамка вход не расширяет", async () => {
    vi.stubEnv("LAB_OPEN_FOR_ADMIN", "");
    admin.on = true;
    expect(await reviewerOk()).toBe(false);
  });
});
