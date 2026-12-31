// Z2851 (план Астры №057, О4 «Права и сотрудники»): у каждой страницы «Админ» с серверным чтением есть ДЕЙСТВУЮЩИЙ контроль доступа.
// Действующий — значит: проверка стоит до того, как страница что-либо отдаёт; без входа — 404 (раздел не выдаёт, что он есть); отозванный
// («Выйти»), просроченный, чужой и «нет ключа на сервере» вход — тоже 404. Страница, которой проверка не нужна (форма входа), названа явно.
// Тест читает дерево `app/` САМ: новая страница «Админ», которой нет в списках ниже или которая читает сервер вне рамки, краснит его.
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// макет собран под классический JSX (как в соседних тестах страниц): React нужен глобально
(globalThis as { React?: unknown }).React = React;

const KEY = "k".repeat(40);
const ENV = { TRIAL_OWN_KEY: KEY } as unknown as NodeJS.ProcessEnv;
const NOW = 1_800_000_000_000;

const h = vi.hoisted(() => ({ cookie: undefined as string | undefined, revoked: false, env: undefined as unknown as NodeJS.ProcessEnv }));

vi.mock("next/headers", () => ({ cookies: async () => ({ get: (n: string) => (n === "lk_admin" && h.cookie !== undefined ? { name: n, value: h.cookie } : undefined) }) }));
vi.mock("next/navigation", () => ({
  notFound: () => {
    throw new Error("NEXT_NOT_FOUND");
  },
  redirect: (to: string) => {
    throw new Error(`NEXT_REDIRECT ${to}`);
  },
}));
// настоящая подпись и срок; «отозван» и ключ сервера — подставные (без базы); Date.now — фиксированный
vi.mock("@/lib/admin/session", async (orig) => {
  const m = await orig<typeof import("@/lib/admin/session")>();
  return { ...m, adminTokenLive: (t: string | null | undefined) => m.adminTokenLive(t, Date.now(), h.env, async () => h.revoked) };
});
vi.mock("@/components/lk/Shell", () => ({ LkShell: () => null }));
vi.mock("@/lib/admin/ramka", () => ({ adminRamka: () => ({}) }));

import { signAdminToken } from "@/lib/admin/session";
import { isAdminSession, requireAdmin } from "@/lib/admin/auth";
import AdminLayout from "@/app/admin/(kabinet)/layout";

const APP = join(process.cwd(), "app");
const ADMIN = join(APP, "admin");
const read = (p: string) => readFileSync(p, "utf8");

/** Все `page.tsx` под папкой — пути относительно неё, с косой чертой. */
function pages(dir: string, pre = ""): string[] {
  const out: string[] = [];
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    if (e.isDirectory()) out.push(...pages(join(dir, e.name), `${pre}${e.name}/`));
    else if (e.name === "page.tsx") out.push(`${pre}${e.name}`);
  }
  return out.sort();
}

/** Страница читает сервер: заголовки/cookie запроса, файлы, любой модуль `@/lib` кроме чистых проверок адреса (их `PURE`). */
const PURE = ['"@/lib/admin/card"'];
const SERVER_IMPORT = /from\s+"(next\/headers|node:fs|fs|@\/lib\/[^"]+)"/g;
function readsServer(src: string): string[] {
  return [...src.matchAll(SERVER_IMPORT)].map((m) => m[0]).filter((s) => !PURE.some((p) => s.endsWith(p)));
}

const KABINET = "(kabinet)/";
// страницы вне рамки: путь → зачем и чем закрыты (проверяется ниже)
const VNE_RAMKI: Record<string, string> = { "vhod/page.tsx": "форма входа: до входа проверять нечего; вошедшего уводит в «Партнёры»" };

describe("«Админ»: каждая страница закрыта входом (Z2851, план Астры №057)", () => {
  const all = pages(ADMIN);

  it("страницы есть, и каждая — либо в рамке `(kabinet)` (вход проверяет макет), либо названа в списке «вне рамки»", () => {
    expect(all.length).toBeGreaterThanOrEqual(15);
    const neuchteny = all.filter((p) => !p.startsWith(KABINET) && !(p in VNE_RAMKI));
    expect(neuchteny, "новая страница «Админ» вне рамки: либо в `(kabinet)`, либо в VNE_RAMKI с проверкой входа").toEqual([]);
    for (const p of Object.keys(VNE_RAMKI)) expect(all, `в списке «вне рамки» есть ${p}, а страницы нет`).toContain(p);
  });

  it("макет рамки: `await requireAdmin()` — ДО отдачи страниц, макет асинхронный и всегда свежий (force-dynamic)", () => {
    const src = read(join(ADMIN, "(kabinet)/layout.tsx"));
    expect(src).toMatch(/export default async function AdminLayout/);
    expect(src).toMatch(/export const dynamic = "force-dynamic"/);
    const guard = src.indexOf("await requireAdmin()");
    const ret = src.indexOf("return (");
    expect(guard).toBeGreaterThan(-1);
    expect(ret).toBeGreaterThan(guard);
    // проверка стоит на верхнем уровне тела функции, не в `if`/`try` (иначе её можно обойти)
    const open = src.indexOf("{\n", src.indexOf("export default async function AdminLayout"));
    expect(src.slice(open + 1, guard).trim(), "перед проверкой в макете ничего нет").toBe("");
    expect(src).toMatch(/import \{ requireAdmin \} from "@\/lib\/admin\/auth"/);
  });

  it("страницы рамки сами вход не обходят: ни одной с `export const dynamic = \"force-static\"` и без «revalidate»", () => {
    for (const p of all.filter((x) => x.startsWith(KABINET))) {
      const src = read(join(ADMIN, p));
      expect(src, p).not.toMatch(/force-static|export const revalidate\s*=\s*[1-9]|generateStaticParams/);
    }
  });

  it("страницы рамки с серверным чтением (заголовки запроса, файлы, `@/lib`) — только известные; новая читает сервер — краснит: нужна своя проверка", () => {
    const chitayut = all
      .filter((p) => p.startsWith(KABINET))
      .filter((p) => readsServer(read(join(ADMIN, p))).length > 0)
      .map((p) => p.slice(KABINET.length));
    // роль по cookie нужна только чтобы показать/скрыть кнопки владельца; данные не отдаются — их отдают ручки `/api/admin/*` (свои проверки)
    expect(chitayut).toEqual(["magaziny/[shop]/page.tsx", "magaziny/[shop]/tovar/[id]/page.tsx"]);
    for (const p of chitayut) {
      const src = read(join(ADMIN, KABINET, p));
      expect(src, p).toMatch(/rolOfCookie\(\(await headers\(\)\)\.get\("cookie"\)/); // роль берётся из подписанной cookie
      expect(src, p).not.toMatch(/from "@\/lib\/(trial\/sql|db)/); // сама страница в базу не ходит
    }
  });

  it("форма входа: не показывает данных, вошедшего уводит; рамка и её макет не нужны", () => {
    const src = read(join(ADMIN, "vhod/page.tsx"));
    expect(src).toMatch(/if \(await isAdminSession\(\)\) redirect\("\/admin\/partners"\)/);
    expect(readsServer(src).sort()).toEqual(['from "@/lib/admin/auth"', 'from "@/lib/lk/tg-bot"']);
    expect(src).not.toMatch(/requireAdmin/);
  });
});

describe("«Проверка подключения» (/lk/api-proverka): ветка владельца читает сервер только после проверки входа", () => {
  const src = read(join(APP, "lk/api-proverka/page.tsx"));
  it("порядок: страницы нет без флага (404) → сессия партнёра → вход «Админ» → только потом список компаний → иначе на вход", () => {
    const i = (s: string) => src.indexOf(s);
    expect(i("if (!lkApiProverkaOn()) notFound()")).toBeGreaterThan(-1);
    expect(i("if (!lkApiProverkaOn()) notFound()")).toBeLessThan(i("partnerSession(true)"));
    expect(i("if (await isAdminSession())")).toBeGreaterThan(i("partnerSession(true)"));
    // единственный серверный вызов, отдающий компании (`proverkaPartners()`), стоит внутри блока входа «Админ»
    expect(i("await proverkaPartners()")).toBeGreaterThan(i("if (await isAdminSession())"));
    expect(i("await proverkaPartners()")).toBeLessThan(i('redirect("/lk/vhod")'));
    expect(src.match(/proverkaPartners\(\)/g)).toHaveLength(1);
    expect(src).toMatch(/redirect\("\/lk\/vhod"\);\s*\}\s*$/);
  });
});

describe("`/lab` в рамке «Админ»: одно условие на всё", () => {
  it("рамку и допуск спрашивают одну функцию `labVAdminke` (`labOpenForAdmin() && isAdminSession()`)", () => {
    const v = read(join(process.cwd(), "lib/lab/v-adminke.ts"));
    expect(v).toMatch(/return labOpenForAdmin\(\) && \(await isAdminSession\(\)\)/);
    expect(read(join(process.cwd(), "lib/mesh-review/auth.ts"))).toMatch(/labVAdminke/);
    expect(read(join(process.cwd(), "components/lab/LabRamka.tsx"))).toMatch(/labVAdminke/);
  });
});

describe("вход проверяется на деле: `requireAdmin` и макет рамки", () => {
  const tok = () => signAdminToken(NOW, ENV, "+79001234567")!;
  beforeEach(() => {
    h.cookie = undefined;
    h.revoked = false;
    h.env = ENV;
    vi.useFakeTimers();
    vi.setSystemTime(NOW);
  });
  afterEach(() => vi.useRealTimers());

  it("без cookie — 404 (макет страницы не отдаёт)", async () => {
    await expect(requireAdmin()).rejects.toThrow("NEXT_NOT_FOUND");
    await expect(AdminLayout({ children: null })).rejects.toThrow("NEXT_NOT_FOUND");
    expect(await isAdminSession()).toBe(false);
  });

  it("битая, чужая и подпись другим ключом — 404", async () => {
    for (const c of ["x", "1800000000000.deadbeef", `${NOW + 1000}.${"0".repeat(64)}`, signAdminToken(NOW, { TRIAL_OWN_KEY: "z".repeat(40) } as unknown as NodeJS.ProcessEnv)!]) {
      h.cookie = c;
      await expect(requireAdmin(), c).rejects.toThrow("NEXT_NOT_FOUND");
    }
  });

  it("просроченный вход (старше 2 часов) — 404", async () => {
    h.cookie = tok();
    vi.setSystemTime(NOW + 2 * 60 * 60 * 1000 + 1);
    await expect(requireAdmin()).rejects.toThrow("NEXT_NOT_FOUND");
  });

  it("отозванный «Выйти» вход — 404, даже с настоящей подписью", async () => {
    h.cookie = tok();
    h.revoked = true;
    await expect(requireAdmin()).rejects.toThrow("NEXT_NOT_FOUND");
  });

  it("на сервере нет ключа владельца — пропуска нет ни у кого", async () => {
    h.cookie = tok();
    h.env = { TRIAL_OWN_KEY: "short" } as unknown as NodeJS.ProcessEnv;
    await expect(requireAdmin()).rejects.toThrow("NEXT_NOT_FOUND");
  });

  it("настоящий вход — проверка проходит, макет рисует страницу", async () => {
    h.cookie = tok();
    await expect(requireAdmin()).resolves.toBeUndefined();
    expect(await isAdminSession()).toBe(true);
    const el = await AdminLayout({ children: "страница" });
    expect(el).toBeTruthy();
  });
});
