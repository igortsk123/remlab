import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z3049 (план Астры п. 136): реестр 22 основных экранов — у каждого адрес, роль и источник макета.
type Ekran = { n: number; id: string; nazvanie: string; adres: string; dop_adresa: string[]; roli: string[]; maket: string; maket_md5: string; sostoyaniy: number };
type Reestr = { ekranov: number; sostoyaniy_vsego: number; roli: string[]; ekrany: Ekran[] };

const FAJL = "e2e/fixtures/lk-screens.json";
const chitat = (): Reestr => JSON.parse(readFileSync(FAJL, "utf8")) as Reestr;

/** Список нарушений; пустой — реестр годен. */
function oshibki(r: Reestr): string[] {
  const o: string[] = [];
  if (r.ekrany.length !== 22 || r.ekranov !== 22) o.push(`экранов ${r.ekrany.length}, нужно 22`);
  const ids = r.ekrany.map((e) => e.id);
  if (new Set(ids).size !== ids.length) o.push("повтор id");
  const ns = r.ekrany.map((e) => e.n).sort((a, b) => a - b);
  if (ns.some((n, i) => n !== i + 1)) o.push("номера не 1..22 подряд");
  let summa = 0;
  for (const e of r.ekrany) {
    if (!/^\/[a-z0-9\-\/\[\]]*$/.test(e.adres)) o.push(`${e.id}: адрес «${e.adres}» не путь`);
    if (!e.roli.length) o.push(`${e.id}: нет роли`);
    for (const x of e.roli) if (!r.roli.includes(x)) o.push(`${e.id}: неизвестная роль ${x}`);
    if (!e.maket) o.push(`${e.id}: нет источника макета`);
    if (!/^[0-9a-f]{8}$/.test(e.maket_md5)) o.push(`${e.id}: md5 макета «${e.maket_md5}» не 8 знаков`);
    for (const a of e.dop_adresa) if (!a.startsWith("/")) o.push(`${e.id}: доп. адрес «${a}»`);
    if (!Number.isInteger(e.sostoyaniy) || e.sostoyaniy < 1) o.push(`${e.id}: число состояний`);
    summa += e.sostoyaniy;
  }
  if (summa !== r.sostoyaniy_vsego) o.push(`состояний ${summa}, заявлено ${r.sostoyaniy_vsego}`);
  return o;
}

describe("реестр 22 экранов кабинета (lk-screens.json)", () => {
  it("настоящий файл без нарушений: 22 экрана, 239 состояний", () => {
    const r = chitat();
    expect(oshibki(r)).toEqual([]);
    expect(r.ekrany.reduce((s, e) => s + e.sostoyaniy, 0)).toBe(239);
  });

  it("испорченный реестр ловится: нет роли, нет макета, дубль, потерянный экран, кривой адрес", () => {
    const base = chitat();
    const kopiya = (): Reestr => JSON.parse(JSON.stringify(base)) as Reestr;
    const a = kopiya(); a.ekrany[3]!.roli = [];
    expect(oshibki(a).some((s) => s.includes("нет роли"))).toBe(true);
    const b = kopiya(); b.ekrany[4]!.maket = "";
    expect(oshibki(b).some((s) => s.includes("нет источника макета"))).toBe(true);
    const c = kopiya(); c.ekrany[5]!.id = c.ekrany[0]!.id;
    expect(oshibki(c).some((s) => s.includes("повтор id"))).toBe(true);
    const d = kopiya(); d.ekrany.pop();
    expect(oshibki(d).some((s) => s.includes("экранов 21"))).toBe(true);
    const e = kopiya(); e.ekrany[6]!.adres = "admin/partners";
    expect(oshibki(e).some((s) => s.includes("не путь"))).toBe(true);
    const f = kopiya(); f.ekrany[7]!.sostoyaniy += 1;
    expect(oshibki(f).some((s) => s.includes("заявлено 239"))).toBe(true);
  });
});
