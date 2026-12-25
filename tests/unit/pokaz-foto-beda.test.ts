import { describe, expect, it } from "vitest";

import { chitat } from "../../tools/etazhi-stranica/inject-pokaz";
import SLOY from "@/tools/etazhi-stranica/pokaz-sloy.json";

// Z87 (25.12, живая проба): отказ заказа фото в боевом туре человек не видел. Заказ ведёт страница 3D, её окно на «Интерьере» скрыто оболочкой, кнопка «Обновить» просто пропадала.
// Теперь страница шлёт `foto-beda` с текстом отказа (`VJ.err`), оболочка пишет его в строку хода на «Интерьере» этой комнаты; пусто — отказ снят.
const c = chitat();

describe("страница тура сообщает оболочке отказ заказа фото", () => {
  function stend(vj: { err?: string } | undefined, komnata = "living") {
    const a = c.vid.indexOf("  var bedaPosl"), b = c.vid.indexOf("  var skazano = false;");
    expect(a).toBeGreaterThan(-1);
    expect(b).toBeGreaterThan(a);
    const poslano: unknown[] = [];
    const okno = { parent: { postMessage: (m: unknown) => poslano.push(m) } };
    const sled = new Function("VJ", "allVariants", "cur", "roomIdOf", "window", "location", `${c.vid.slice(a, b)}\nreturn fotoBedaSled;`)(
      vj, () => [{ id: "v-" + komnata }], 0, (v: { id: string }) => v.id.slice(2), okno, { origin: "https://x" },
    ) as () => void;
    return { sled, poslano, vj };
  }

  it("отказ → одно сообщение с текстом и комнатой; повтор того же — не шлём; снят (новый заказ) — пустое", () => {
    const s = stend({ err: "Снимок сейчас сделать не получается. Попробуйте чуть позже." });
    s.sled(); s.sled();
    expect(s.poslano).toEqual([{ type: "foto-beda", komnata: "living", text: "Снимок сейчас сделать не получается. Попробуйте чуть позже." }]);
    (s.vj as { err: string }).err = "";
    s.sled();
    expect(s.poslano[1]).toEqual({ type: "foto-beda", komnata: "living", text: "" });
  });

  it("отказа не было — ничего не шлём; нет VJ на странице — тоже", () => {
    const s = stend({ err: "" }); s.sled();
    expect(s.poslano).toEqual([]);
    const t = stend(undefined); t.sled();
    expect(t.poslano).toEqual([]);
  });

  it("опрос запущен вместе с данными", () => {
    expect(c.vid).toContain("poslat();\n    fotoBedaSled();");
  });
});

describe("оболочка пишет отказ в строку хода", () => {
  function obolochka(opts: { tab?: string; zhdem?: boolean; komnata?: string } = {}) {
    const a = c.skript.indexOf("const mebelStavitsya"), b = c.skript.indexOf("\n}\n", c.skript.indexOf("function snimokUi()")) + 3;
    const els: Record<string, { hidden: boolean; textContent: string; dataset: Record<string, string> }> = {};
    const $ = (id: string) => (els[id] ??= { hidden: true, textContent: "", dataset: {} });
    const S = { tab: opts.tab ?? "interyer" };
    const komn = { id: opts.komnata ?? "living", predmety: [{ msid: "a" }], foto_mozhno: true };
    const f = new Function("PROD", "D", "K", "S", "$", "room", "items", "t", "fotos", "menyali", "Sh", "podskazkaSnimka",
      `${c.skript.slice(a, b)}\nreturn {fotoBedaPrinyat, snimokUi};`)(
      true, { komnaty: [komn] }, { foto_zhdem: !!opts.zhdem }, S, $, () => komn, (r: { predmety?: unknown[] }) => r.predmety || [], (k: string) => `[${k}]`, () => [], {}, { layout() {} }, () => {},
    ) as { fotoBedaPrinyat: (d: unknown) => void; snimokUi: () => void };
    return { ...f, $, S };
  }
  const TEXT = "Расстановка не принята: товара нет в данных. Обновите страницу.";

  it("отказ этой комнаты на «Интерьере» — виден строкой с пометкой «ошибка»", () => {
    const o = obolochka();
    o.fotoBedaPrinyat({ komnata: "living", text: TEXT });
    expect(o.$("snimok").hidden).toBe(false);
    expect(o.$("snimok").textContent).toBe(TEXT);
    expect(o.$("snimok").dataset.st).toBe("oshibka");
  });

  it("не показываем: другая комната, вкладка «Фото» или «Планировка», пустой текст (отказ снят)", () => {
    const drugaya = obolochka(); drugaya.fotoBedaPrinyat({ komnata: "kitchen-1", text: TEXT });
    expect(drugaya.$("snimok").hidden).toBe(true);
    const foto = obolochka({ tab: "foto" }); foto.fotoBedaPrinyat({ komnata: "living", text: TEXT });
    expect(foto.$("snimok").hidden).toBe(true);
    const plan = obolochka({ tab: "plan" }); plan.fotoBedaPrinyat({ komnata: "living", text: TEXT });
    expect(plan.$("snimok").hidden).toBe(true);
    const snyat = obolochka(); snyat.fotoBedaPrinyat({ komnata: "living", text: TEXT }); snyat.fotoBedaPrinyat({ komnata: "living", text: "" });
    expect(snyat.$("snimok").hidden).toBe(true);
  });

  it("«Фото готовится» важнее отказа; сообщение принимается только в боевом туре, ветка в слое есть", () => {
    const o = obolochka({ zhdem: true });
    o.fotoBedaPrinyat({ komnata: "living", text: TEXT });
    expect(o.$("snimok").textContent).toBe("[fotogotovitsya]");
    expect(c.skript).toContain("if (PROD && e.data.type === 'foto-beda') return fotoBedaPrinyat(e.data);");
    expect(SLOY.skript).toContain("function fotoBedaPrinyat(");
    expect(SLOY.vid).toContain("function fotoBedaSled()");
  });

  it("телефон 375: строка отказа переносится на несколько строк, а не обрезается «…» (замечание r11); слой пересобран", () => {
    const pravilo = /\.view \.snimok\[data-st="oshibka"\]\{([^}]*)\}/;
    expect(c.css.match(pravilo)?.[1]).toContain("white-space:normal");
    expect(SLOY.css.match(pravilo)?.[1]).toContain("white-space:normal");
  });
});
