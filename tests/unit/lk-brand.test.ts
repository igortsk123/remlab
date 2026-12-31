import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// План Астры 001 (Z2843): основной цвет кнопки кабинетов — один, rgb(167 101 70) (владелец TG 1518), записан только в styles/brand.css.
const ROOT = join(__dirname, "..", "..");
const BRAND = readFileSync(join(ROOT, "styles", "brand.css"), "utf8");
const KABINETY = [
  "app/lk",
  "app/admin",
  "app/manager",
  "app/partner",
  "components/lk",
  "components/admin",
  "components/partner",
  "components/manager",
  "components/lab",
];
const ZNACHENIE = "rgb(167 101 70)";

const bezKomment = (css: string) => css.replace(/\/\*[\s\S]*?\*\//g, "");

// Все объявления переменной в тексте css (без комментариев): значения по порядку.
export function obyavleniya(css: string, imya: string): string[] {
  const re = new RegExp(`${imya.replace(/[-_]/g, "[-_]")}\\s*:\\s*([^;}]+)`, "g");
  return [...bezKomment(css).matchAll(re)].map((m) => (m[1] ?? "").trim());
}

// Цвет основной кнопки, записанный руками (rgb с пробелами или запятыми, #a76546) — «подмена» вне brand.css.
const PODMENA = /\b167[ ,]+101[ ,]+70\b|#a76546\b/i;
// Прежний цвет прода (brand-500) в кабинетах тоже не должен жить своей копией.
const STARYJ = /\b176[ ,]+106[ ,]+74\b|#b06a4a\b/i;
export function podmeny(text: string): string[] {
  return [PODMENA, STARYJ].flatMap((re) => (re.test(text) ? [String(re)] : []));
}

function faily(dir: string): string[] {
  let out: string[] = [];
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    if (e.name === "node_modules" || e.name === ".next") continue;
    const p = join(dir, e.name);
    if (e.isDirectory()) out = out.concat(faily(p));
    else if (/\.(tsx?|css)$/.test(e.name)) out.push(p);
  }
  return out;
}

function kontrastSBelym(rgb: string): number {
  const [r = 0, g = 0, b = 0] = (rgb.match(/\d+/g) ?? []).map(Number);
  const lin = (v: number) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  const l = 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
  return 1.05 / (l + 0.05);
}

describe("цвет кнопки кабинетов — один источник (план Астры 001)", () => {
  it("в brand.css цвет записан один раз: rgb(167 101 70)", () => {
    expect(obyavleniya(BRAND, "--color-lk-accent")).toEqual([ZNACHENIE]);
    expect(bezKomment(BRAND).match(/167\s+101\s+70/g)).toHaveLength(1);
  });

  it("белый текст на нём — не ниже 4,5:1 (4,57), а у прежнего brand-500 прода — ниже (4,19)", () => {
    expect(kontrastSBelym(ZNACHENIE)).toBeGreaterThanOrEqual(4.5);
    expect(kontrastSBelym("rgb(176 106 74)")).toBeLessThan(4.5);
  });

  it("в кабинетах (метка data-celi44) сплошная кнопка и её наведение берут токен, а не число", () => {
    const blok = bezKomment(BRAND).match(/:root:has\(\[data-celi44\]\)\s*\{([^}]*)\}/);
    expect(blok).not.toBeNull();
    expect(obyavleniya(blok?.[1] ?? "", "--color-bg-brand-solid")).toEqual(["var(--color-lk-accent)"]);
    expect(obyavleniya(blok?.[1] ?? "", "--color-bg-brand-solid_hover")).toEqual(["var(--color-lk-accent_hover)"]);
    // наведение темнее основного и тоже читается с белым текстом
    expect(obyavleniya(BRAND, "--color-lk-accent_hover")).toEqual(["var(--color-brand-600)"]);
    expect(kontrastSBelym("rgb(154 90 61)")).toBeGreaterThan(kontrastSBelym(ZNACHENIE));
  });

  it("остальной сайт не тронут: общий :root по-прежнему кнопка brand-500 / hover brand-600", () => {
    const kopiya = bezKomment(BRAND).replace(/:root:has\(\[data-celi44\]\)\s*\{[^}]*\}/, "");
    expect(obyavleniya(kopiya, "--color-bg-brand-solid")).toEqual(["var(--color-brand-500)"]);
    expect(obyavleniya(kopiya, "--color-bg-brand-solid_hover")).toEqual(["var(--color-brand-600)"]);
  });

  it("в экранах и компонентах кабинетов нет своего цвета кнопки (ни нового, ни прежнего)", () => {
    const naideno: string[] = [];
    let proscitano = 0;
    for (const d of KABINETY) {
      for (const f of faily(join(ROOT, d))) {
        proscitano++;
        const p = podmeny(readFileSync(f, "utf8"));
        if (p.length) naideno.push(`${f.slice(ROOT.length + 1)}: ${p.join(", ")}`);
      }
    }
    expect(proscitano).toBeGreaterThan(50); // обход не пустой: каталоги на месте
    expect(naideno).toEqual([]);
  });

  it("проверка отличает правильное от неправильного (контроль самого теста)", () => {
    // подмена в экране — ловится в любом написании
    expect(podmeny(`.b{background:rgb(167 101 70)}`)).not.toEqual([]);
    expect(podmeny(`.b{background:rgb(167, 101, 70)}`)).not.toEqual([]);
    expect(podmeny(`const c = "#A76546"`)).not.toEqual([]);
    expect(podmeny(`className="bg-[#b06a4a]"`)).not.toEqual([]);
    // токен и соседние числа — не подмена
    expect(podmeny(`className="bg-brand-solid text-white"`)).toEqual([]);
    expect(podmeny(`.x{margin:167px 1010px 70px}`)).toEqual([]);
    // испорченный brand.css: второе объявление или другое число — тест выше упал бы
    expect(obyavleniya(BRAND.replace("--color-lk-accent: rgb(167 101 70)", "--color-lk-accent: rgb(176 106 74)"), "--color-lk-accent")).toEqual(["rgb(176 106 74)"]);
    expect(obyavleniya(`${BRAND}\n:root{--color-lk-accent: rgb(167 101 70);}`, "--color-lk-accent")).toHaveLength(2);
    // цвет кабинета, выставленный мимо метки, не прошёл бы проверку блока
    expect(BRAND.replace(":root:has([data-celi44])", ".lk-x").match(/:root:has\(\[data-celi44\]\)\s*\{/)).toBeNull();
  });
});
