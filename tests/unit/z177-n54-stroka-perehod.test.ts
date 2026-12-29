// Z177-n54 п.6 (владелец TG 472–474) по правилам интерфейса n57 (А, Б, Е): строка таблицы, которая что-то открывает, кликабельна ЦЕЛИКОМ,
// и вид у неё один на всех страницах — правило живёт в общем `components/application/table/table.tsx`, страницы пишут только `href`.
// Страж: новая таблица с переходом мимо общего компонента (свой onAction, cursor-pointer, section onClick, голая <a> в строке) — красный тест.
// Поведение в браузере (клик в пустое место, Enter, кнопка внутри строки, строка без перехода) — прогон Playwright на стенде (итог n54п6).

import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const read = (p: string) => readFileSync(p, "utf8");
const walk = (dir: string): string[] =>
  readdirSync(dir).flatMap((n) => {
    const p = join(dir, n);
    return statSync(p).isDirectory() ? (n === "node_modules" ? [] : walk(p)) : p.endsWith(".tsx") ? [p] : [];
  });
const SRC = [...walk("components"), ...walk("app")];
/** Открывающие теги `<Table.Row …>` файла (до первого `>` вне фигурных скобок). */
const rowTags = (s: string): string[] => {
  const out: string[] = [];
  let at = s.indexOf("<Table.Row");
  while (at >= 0) {
    let depth = 0, i = at;
    for (; i < s.length; i++) {
      const c = s[i];
      if (c === "{") depth++;
      else if (c === "}") depth--;
      else if (c === ">" && depth === 0) break;
    }
    out.push(s.slice(at, i + 1));
    at = s.indexOf("<Table.Row", i);
  }
  return out;
};
/** Тела строк `<Table.Row …>…</Table.Row>`. */
const rowBodies = (s: string): string[] => s.split("<Table.Row").slice(1).map((x) => x.split("</Table.Row>")[0] ?? "");

describe("общий компонент таблицы — одно правило строки-перехода", () => {
  const t = read("components/application/table/table.tsx");

  it("строка без перехода не подсвечивается и без руки; с переходом — рука, наведение, нажатие из токенов", () => {
    expect(t).toContain("const opens = props.href !== undefined || props.onAction !== undefined;");
    expect(t).toContain('opens && "cursor-pointer"');
    expect(t).toContain('opens && (state.isPressed ? "bg-brand-secondary" : state.isHovered && "bg-secondary")');
    // прежняя подсветка всех строк подряд (и «Заданий», и «Истории», где строка ничего не открывает) — снята
    expect(t).not.toMatch(/"relative outline-focus-ring transition-colors after:pointer-events-none hover:bg-secondary/);
    // фокус с клавиатуры — кольцо у строки (как было)
    expect(t).toContain("focus-visible:outline-2 focus-visible:-outline-offset-2");
  });

  it("ссылка в ячейке не запускает строку (нет двойного перехода), средняя кнопка — новая вкладка", () => {
    const cl = t.slice(t.indexOf("const TableCellLink"), t.indexOf('TableCellLink.displayName'));
    expect(cl).toContain("<Link");
    expect(cl).toContain("onPointerDown={(e) => { e.stopPropagation();");
    expect(cl).toContain("onClick={(e) => { e.stopPropagation();");
    expect(cl).toMatch(/e\.key === "Enter" \|\| e\.key === " "\) e\.stopPropagation\(\)/);
    expect(t).toContain("Table.CellLink = TableCellLink;");
  });

  it("карточка телефона с переходом — ссылка целиком, кнопки поверх, те же токены; без перехода — без руки", () => {
    const rc = t.slice(t.indexOf("const RowCard"), t.indexOf("RowCard.displayName"));
    expect(rc).toContain('{href && <Link data-row-link href={href} aria-label={label} className="absolute inset-0');
    expect(rc).toContain("hover:bg-secondary has-[[data-row-link]:active]:bg-brand-secondary");
    expect(rc).toContain("[&_button]:relative [&_button]:z-1");
    expect(rc).not.toMatch(/"card /); // `.card` вне слоёв перебил бы подсветку
    expect(t).toContain("export { RowCard, Table, TableCard };");
  });
});

describe("страж: таблицы и карточки с переходом — только через общий компонент", () => {
  it("ни одна `Table.Row` не пишет свой onAction или cursor-pointer", () => {
    const bad = SRC.filter((f) => !f.endsWith("table/table.tsx")).flatMap((f) => rowTags(read(f)).filter((tag) => /onAction=|cursor-pointer/.test(tag)).map((tag) => `${f}: ${tag.slice(0, 80)}`));
    expect(bad).toEqual([]);
  });

  it("в строке с переходом нет голых <a>/<button> (только Button дизайн-системы и Table.CellLink)", () => {
    const bad = SRC.flatMap((f) => rowBodies(read(f)).filter((b) => /^[^>]*href=/.test(b) && /<a[\s>]|<button[\s>]/.test(b)).map(() => f));
    expect(bad).toEqual([]);
  });

  it("карточка-переход на телефоне — RowCard, а не section/li/tr с onClick", () => {
    const bad = SRC.filter((f) => f.startsWith("components/lk") || f.startsWith("app/")).filter((f) => /<(section|article|li|tr)\b[^>]*\bonClick=/.test(read(f)));
    expect(bad).toEqual([]);
  });
});

describe("страницы «Админ»: строка открывается целиком", () => {
  const J = read("components/lk/JournalView.tsx");
  const U = read("components/lk/UploadsView.tsx");
  const P = read("components/lk/PartnersView.tsx");
  const S = read("components/lk/SchetaView.tsx");

  it("Журнал просмотров: строка с загрузкой → /admin/uploads/<jobId>; «Весь список» и «Свободная проба» — без перехода", () => {
    expect(J).toContain("const rowHref = (i: JournalItem) => (i.jobId && hrefFor ? hrefFor(i.jobId) : undefined);");
    expect(J).toContain("<Table.Row id={i.id} href={rowHref(i)}>");
    expect(J).toContain("<Table.CellLink href={h}>{i.short}</Table.CellLink>");
    expect(J).toContain("<RowCard key={i.id} href={rowHref(i)}");
    expect(J).not.toMatch(/<a\s/);
  });

  it("Все загрузки: общий href вместо своего onAction/router.push; на телефоне карточка — ссылка, без лишней «Подробнее»", () => {
    expect(U).toContain("<Table.Row id={u.id} href={hrefFor ? hrefFor(u) : undefined}>");
    expect(U).not.toMatch(/router\.push|useRouter|openRow|stopPropagation/);
    expect(U).not.toMatch(/>\s*Подробнее\s*</);
  });

  it("Партнёры и Счета: строка и карточка → страница партнёра; меню «…» и кнопки остаются", () => {
    expect(P).toContain("const partnerHref = (p: PartnerItem) => `/admin/partners/${encodeURIComponent(p.id)}`;");
    expect(P).toContain("<Table.Row id={p.id} href={partnerHref(p)}>");
    expect(P).toContain("<RowCard key={p.id} label={p.name} href={partnerHref(p)}>");
    expect(P).toContain("<RowMenu p={p}");
    expect(S).toContain("<Table.Row id={String(i.id)} href={partnerHref(i)}>");
    expect(S).toContain("<Table.CellLink href={partnerHref(i)}");
    expect(S).toContain("<RowCard key={i.id} label={`Счёт № ${i.nomer}`} href={partnerHref(i)}>");
    expect(S).not.toMatch(/<a\s/);
  });

  it("строки без перехода (Задания, История/Начисления) — без href: не подсвечиваются", () => {
    for (const f of ["components/lk/PlansView.tsx", "components/lk/LedgerTable.tsx"]) for (const tag of rowTags(read(f))) expect(tag).not.toMatch(/href=|onAction=/);
  });
});
