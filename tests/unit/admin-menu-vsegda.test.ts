// Z144 (владелец TG 5999): «Админ» — меню ВСЕГДА закреплено. Одна общая рамка `app/admin/(kabinet)/layout.tsx` (вход + боковое меню на ПК, закреплённая
// шапка с рядом разделов на телефоне); ни одна страница `/admin/*` не рисует себя вне неё (раньше «Счета» и «Начисления» лежали рядом с рамкой — без меню и без проверки входа).
// Единственное исключение — форма входа `vhod` (меню до входа не нужно), служебные ручки `enter`, `exit` — не страницы.
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { ADMIN_ITEMS } from "@/components/lk/menu";

const ROOT = join(process.cwd(), "app/admin");
const RAMKA = "(kabinet)";
const BEZ_MENU = new Set(["vhod", "enter", "exit"]);

/** Все файлы `page.tsx` / `layout.tsx` под `app/admin` — пути относительно неё. */
function stranicy(dir = ROOT, pre = ""): string[] {
  const out: string[] = [];
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    if (e.isDirectory()) out.push(...stranicy(join(dir, e.name), `${pre}${e.name}/`));
    else if (/^(page|layout)\.tsx$/.test(e.name)) out.push(`${pre}${e.name}`);
  }
  return out.sort();
}

describe("«Админ»: меню всегда закреплено (Z144)", () => {
  it("каждая страница /admin/* — внутри общей рамки (кроме формы входа)", () => {
    const вне = stranicy().filter((p) => !p.startsWith(`${RAMKA}/`) && !BEZ_MENU.has(p.split("/")[0] ?? ""));
    expect(вне).toEqual([]);
  });

  it("рамка проверяет вход и рисует каркас «Админ» с меню", () => {
    const src = readFileSync(join(ROOT, RAMKA, "layout.tsx"), "utf8");
    expect(src).toContain("await requireAdmin()");
    expect(src).toMatch(/<LkShell[\s\S]*area="admin"/);
  });

  it("у каждого пункта меню есть страница в рамке; «Счета» и «Начисления» — тоже в ней", () => {
    const есть = new Set(stranicy().filter((p) => p.startsWith(`${RAMKA}/`)).map((p) => p.slice(RAMKA.length + 1)));
    for (const it of ADMIN_ITEMS) expect(есть.has(`${it.href.replace(/^\/admin\//, "")}/page.tsx`), it.href).toBe(true);
    expect(есть.has("partners/[id]/page.tsx")).toBe(true);
  });

  it("страницы не подключают каркас сами (одна рамка на всех) и не рисуют свою шапку", () => {
    for (const p of stranicy().filter((x) => x.endsWith("page.tsx") && x.startsWith(`${RAMKA}/`))) {
      const src = readFileSync(join(ROOT, p), "utf8");
      expect(src, p).not.toContain("LkShell");
      expect(src, p).not.toMatch(/<header[\s>]/);
    }
  });

  it("на телефоне шапка и ряд разделов — один закреплённый блок", () => {
    const src = readFileSync(join(process.cwd(), "components/lk/Shell.tsx"), "utf8");
    const шапка = src.match(/<header className="([^"]*)">/);
    expect(шапка?.[1]).toContain("sticky top-0");
    expect(шапка?.[1]).toContain("md:hidden");
    // ряд разделов — внутри этого же <header>: до его закрытия
    const внутри = src.slice(src.indexOf(шапка![0]), src.indexOf("</header>"));
    expect(внутри).toContain('aria-label="Разделы"');
  });

  it("на ПК боковое меню липкое на высоту окна", () => {
    const src = readFileSync(join(process.cwd(), "components/lk/Shell.tsx"), "utf8");
    expect(src).toMatch(/sticky top-0 flex h-screen/);
  });
});
