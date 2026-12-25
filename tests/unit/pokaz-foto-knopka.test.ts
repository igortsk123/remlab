import { describe, expect, it } from "vitest";

import { chitat } from "../../tools/etazhi-stranica/inject-pokaz";

// Боевой тур: «Сделать фото» не показываем комнате, которой фото нельзя (`photo_ok` = false) — раньше кнопка была видна и нажатие молча ничего не делало
// (p4, T-20261218-zhivaya-86-73-88, п.1). Одно условие: страница 3D шлёт оболочке `foto_mozhno` (её же `trPhotoOk`), оболочка прячет кнопку. Блоки — из исходников.
const c = chitat();

type Komn = { id: string; predmety?: unknown[]; foto_mozhno?: boolean };

function knopka(komnata: Komn, opts: { menyali?: boolean; tab?: string } = {}) {
  const a = c.skript.indexOf("const mebelStavitsya"), b = c.skript.indexOf("\n}\n", c.skript.indexOf("function snimokUi()")) + 3;
  if (a < 0 || b < a) throw new Error("в оболочке нет snimokUi");
  const els: Record<string, { hidden: boolean; textContent: string; dataset: Record<string, string> }> = {};
  const $ = (id: string) => (els[id] ??= { hidden: true, textContent: "", dataset: {} });
  const menyali: Record<string, boolean> = opts.menyali === false ? {} : { [komnata.id]: true };
  const f = new Function("PROD", "D", "K", "S", "$", "room", "items", "t", "fotos", "menyali", "Sh", "podskazkaSnimka",
    `${c.skript.slice(a, b)}\nreturn snimokUi;`)(
    true, { komnaty: [komnata] }, {}, { tab: opts.tab ?? "interyer" }, $, () => komnata, (r: Komn) => r.predmety || [], (k: string) => `[${k}]`, () => [], menyali, { layout() {} }, () => {},
  ) as () => void;
  f();
  return $("snap").hidden;
}

describe("боевой тур: кнопка «Сделать фото» и photo_ok", () => {
  const tovar = [{ msid: "a" }];
  it("комнату меняли, предметы есть, фото можно — кнопка видна", () => {
    expect(knopka({ id: "living", predmety: tovar, foto_mozhno: true })).toBe(false);
  });
  it("то же, но фото нельзя (photo_ok=false или поля нет) — кнопки нет", () => {
    expect(knopka({ id: "living", predmety: tovar, foto_mozhno: false })).toBe(true);
    expect(knopka({ id: "living", predmety: tovar })).toBe(true);
  });
  it("прежние условия не потеряны: не меняли / нет предметов / вкладка «Планировка» — кнопки нет и при photo_ok", () => {
    expect(knopka({ id: "living", predmety: tovar, foto_mozhno: true }, { menyali: false })).toBe(true);
    expect(knopka({ id: "living", predmety: [], foto_mozhno: true })).toBe(true);
    expect(knopka({ id: "living", predmety: tovar, foto_mozhno: true }, { tab: "plan" })).toBe(true);
  });
});

describe("страница тура отдаёт оболочке foto_mozhno по правилу trPhotoOk", () => {
  function dannye(photoOk: Record<string, boolean>, rooms: string[]) {
    const a = c.vid.indexOf("  function dannye()"), b = c.vid.indexOf("\n  }\n", a) + 5;
    if (a < 0 || b < a) throw new Error("в слое нет dannye");
    const D = { apartment_rooms: rooms.map((id) => ({ id, kind: "living", titleRu: id, areaM2: 10 })), feeds: {} };
    const f = new Function("allVariants", "D", "variantOf", "cur", "items", "pomnim", "predmetyIz", "varPending", "roomOutcome", "FZ", "MASK", "roomIdOf", "trPhotoOk", "fotoKomnat",
      `${c.vid.slice(a, b)}\nreturn dannye;`)(
      () => [], D, () => -1, 0, [], {}, () => [], () => false, () => "", { n: 0 }, () => false, (v: { id: string }) => v.id, (id: string) => photoOk[id] === true, () => [],
    ) as () => { komnaty: { id: string; foto_mozhno: boolean }[] };
    return f().komnaty.map((k) => [k.id, k.foto_mozhno]);
  }
  it("photo_ok есть — true, нет — false", () => {
    expect(dannye({ living: true, "bedroom-1": false }, ["living", "bedroom-1"])).toEqual([["living", true], ["bedroom-1", false]]);
  });
});
