// Z3859 (план Астры, задача 145, О10): контроль контраста кабинета. Помощник — e2e/helpers/lk-contrast.ts.
// Три части:
//   1. чистая математика (без браузера): отношение яркостей, наложение прозрачности, разбор тени, границы «крупного»;
//   2. сам помощник на НАШИХ страницах (`page.setContent`, сервер не нужен): хорошая страница обязана пройти, плохая — дать нарушение каждого из четырёх видов
//      (обычный, крупный, отключённый, фокус), таблица границ — ровно по нормам 4,5 и 3 (4,48 ≠ 4,54; 2,995 ≠ 3,03); так видно, что проверка отличает правильное от неправильного;
//   3. настоящие экраны кабинета — только если задан адрес запущенного приложения `LK_CONTRAST_URL` (без него пропускаются): каждый адрес на узкой и широкой ширине, отчёт в прикреплённом файле.
import { expect, test, type Page } from "@playwright/test";
import {
  FOKUS_MIN_PX,
  NORMA,
  contrastRatio,
  fonIz,
  hexOf,
  izmeritFokus,
  izmeritTekst,
  izmeritVse,
  krupnyj,
  luminance,
  nalozhit,
  narusheniya,
  razborTeni,
  svodka,
  vidTeksta,
  type Rgba,
  type Zamer,
} from "./helpers/lk-contrast";

const hex = (h: string): Rgba => [parseInt(h.slice(1, 3), 16), parseInt(h.slice(3, 5), 16), parseInt(h.slice(5, 7), 16), 1];
const BELYJ = hex("#ffffff");
const blizko = (a: number, b: number, eps = 0.005) => Math.abs(a - b) <= eps;

// ───────────── 1. математика ─────────────

test.describe("контраст · математика без браузера", () => {
  test("отношение яркостей: чёрный на белом 21, известные серые — по расчёту WCAG", () => {
    expect(contrastRatio(hex("#000000"), BELYJ)).toBeCloseTo(21, 5);
    expect(contrastRatio(BELYJ, BELYJ)).toBeCloseTo(1, 5);
    expect(contrastRatio(hex("#767676"), BELYJ)).toBeCloseTo(4.542, 2); // самый светлый серый, проходящий 4,5
    expect(contrastRatio(hex("#777777"), BELYJ)).toBeCloseTo(4.478, 2); // на один шаг светлее — уже нет
    expect(contrastRatio(hex("#949494"), BELYJ)).toBeCloseTo(3.033, 2); // самый светлый, проходящий 3
    expect(contrastRatio(hex("#959595"), BELYJ)).toBeCloseTo(2.995, 2);
    expect(contrastRatio(hex("#1d4ed8"), BELYJ)).toBeCloseTo(6.702, 2);
    expect(contrastRatio(BELYJ, hex("#767676"))).toBeCloseTo(contrastRatio(hex("#767676"), BELYJ), 10); // порядок цветов не важен
    expect(luminance(hex("#000000"))).toBe(0);
    expect(luminance(BELYJ)).toBeCloseTo(1, 10);
  });

  test("прозрачность: белое пополам с чёрным на белом — средний серый; фон собирается из слоёв сверху вниз", () => {
    const [r, g, b, a] = nalozhit([0, 0, 0, 0.5], BELYJ);
    expect([Math.round(r), Math.round(g), Math.round(b), a]).toEqual([128, 128, 128, 1]);
    expect(nalozhit([0, 0, 0, 0], BELYJ)).toEqual([255, 255, 255, 1]); // полностью прозрачное ничего не меняет
    expect(fonIz([])).toEqual([255, 255, 255, 1]); // без слоёв — белый холст
    expect(fonIz([hex("#1e3a8a")])).toEqual([30, 58, 138, 1]);
    const [r2] = fonIz([[0, 0, 0, 0.5], [255, 255, 255, 1]]); // чёрная плёнка 50 % на белом предке
    expect(Math.round(r2)).toBe(128);
  });

  test("«крупный» — от 24 px или от 14 pt жирным; отключённый важнее размера", () => {
    expect(krupnyj(24, 400)).toBe(true);
    expect(krupnyj(23.9, 400)).toBe(false);
    expect(krupnyj(18.66, 700)).toBe(true);
    expect(krupnyj(18.66, 600)).toBe(false);
    expect(krupnyj(18, 700)).toBe(false);
    expect(vidTeksta(16, 400, false)).toBe("обычный");
    expect(vidTeksta(24, 400, false)).toBe("крупный");
    expect(vidTeksta(30, 700, true)).toBe("отключённый");
    expect(NORMA).toEqual({ обычный: 4.5, крупный: 3, отключённый: 3, фокус: 3 });
    expect(FOKUS_MIN_PX).toBe(2);
  });

  test("разбор тени: цвет в скобках не режется по запятым; кольцо Tailwind — последняя тень с шириной 2", () => {
    expect(razborTeni("none")).toEqual([]);
    expect(razborTeni("")).toEqual([]);
    const t = razborTeni("rgba(0, 0, 0, 0) 0px 0px 0px 0px, rgba(0, 0, 0, 0) 0px 0px 0px 0px, rgb(29, 78, 216) 0px 0px 0px 2px");
    expect(t).toHaveLength(3);
    expect(t[2]).toEqual({ cvet: "rgb(29, 78, 216)", x: 0, y: 0, razmyt: 0, rasshirenie: 2, vnutr: false });
    const ok = razborTeni("oklch(0.5 0.2 260 / 50%) 0px 0px 0px 3px");
    expect(ok[0]).toMatchObject({ cvet: "oklch(0.5 0.2 260 / 50%)", rasshirenie: 3 });
    const v = razborTeni("rgb(0, 0, 0) 1px 2px 4px 0px inset");
    expect(v[0]).toEqual({ cvet: "rgb(0, 0, 0)", x: 1, y: 2, razmyt: 4, rasshirenie: 0, vnutr: true });
  });

  test("отчёт: строка нарушения называет вид, текст, место и число; сводка считает по видам", () => {
    const z: Zamer[] = [
      { vid: "обычный", koeff: 2.849, norma: 4.5, ok: false, tekst: "Цена", gde: "p.cena", px: 16, ves: 400 },
      { vid: "обычный", koeff: 7, norma: 4.5, ok: true, tekst: "Ок", gde: "p", px: 16, ves: 400 },
      { vid: "фокус", koeff: 0, norma: 3, ok: false, tekst: "Войти", gde: "button", kolco: "нет" },
    ];
    expect(narusheniya(z)).toEqual(["[обычный] «Цена» (p.cena): 2.85:1 < 4.5:1", "[фокус] «Войти» (button): кольцо: нет, 0:1 (нужно ≥ 3:1 и ≥ 2 px)"]);
    expect(svodka(z)).toEqual({ обычный: { vsego: 2, ploho: 1 }, крупный: { vsego: 0, ploho: 0 }, отключённый: { vsego: 0, ploho: 0 }, фокус: { vsego: 1, ploho: 1 } });
  });
});

// ───────────── 2. помощник на своих страницах ─────────────

const html = (head: string, body: string) => `<!doctype html><html lang="ru"><head><meta charset="utf-8"><style>body{margin:0;padding:16px;background:#fff;color:#1f2937;font:16px/1.4 sans-serif} ${head}</style></head><body>${body}</body></html>`;
const otkryt = async (page: Page, head: string, body: string) => {
  await page.setViewportSize({ width: 800, height: 600 });
  await page.setContent(html(head, body));
};
const nayti = (zamery: readonly Zamer[], tekst: string, vid?: Zamer["vid"]) => {
  const z = zamery.find((x) => x.tekst === tekst && (!vid || x.vid === vid));
  if (!z) throw new Error(`замера «${tekst}»${vid ? ` вида «${vid}»` : ""} нет; есть: ${zamery.map((x) => `${x.vid}:${x.tekst}`).join(", ")}`);
  return z;
};

const FOKUS_CSS = `
  button,a,input{font:inherit}
  .ok:focus-visible{outline:2px solid #1d4ed8;outline-offset:2px}
  a:focus-visible,input:focus-visible{outline:2px solid #1d4ed8;outline-offset:2px}`;

const DOBRYJ = html(
  `${FOKUS_CSS} .krup{font-size:24px;color:#888888} .zhirn{font-size:14pt;font-weight:700;color:#888888} input::placeholder{color:#6b7280}`,
  `<h1 class="krup">Крупный серый заголовок</h1>
   <p class="zhirn">Жирный средний</p>
   <p style="color:#1f2937">Обычный тёмный текст</p>
   <p style="color:#6b7280">Серый поясняющий</p>
   <p style="color:oklch(0.3 0 0)">Цвет в oklch</p>
   <div style="background:#1e3a8a;padding:8px"><span style="color:rgba(255,255,255,.9)">Белый с прозрачностью на синем</span></div>
   <button class="ok" style="background:#1d4ed8;color:#fff;border:0;padding:12px 16px">Основная кнопка</button>
   <button disabled style="background:#fff;color:#888888;border:1px solid #ccc;padding:12px 16px">Отключена</button>
   <a href="#x" style="color:#1d4ed8">Ссылка</a>
   <input aria-label="Поле" placeholder="Подсказка в поле" style="padding:8px;border:1px solid #6b7280">`,
);

const PLOHOJ = html(
  `.f1:focus-visible{outline:none} .f2:focus-visible{outline:1px solid #1d4ed8} .f3:focus-visible{outline:2px solid #dddddd} input::placeholder{color:#aaaaaa}`,
  `<p style="color:#999999">Бледный обычный текст</p>
   <h1 style="font-size:24px;color:#bbbbbb">Бледный крупный заголовок</h1>
   <p style="font-size:14pt;font-weight:700;color:#bbbbbb">Бледный жирный средний</p>
   <button disabled style="background:#fff;color:#cccccc;border:1px solid #eee;padding:12px 16px">Отключена слишком бледно</button>
   <button class="f1" style="padding:12px 16px">Без кольца</button>
   <button class="f2" style="padding:12px 16px">Кольцо 1 px</button>
   <button class="f3" style="padding:12px 16px">Кольцо почти белое</button>
   <input aria-label="Поле" placeholder="Бледная подсказка" style="padding:8px">`,
);

test.describe("контраст · помощник на своих страницах", () => {
  test("хорошая страница: нарушений нет, и замерены все четыре вида — обычные, крупные, отключённые элементы и фокус", async ({ page }) => {
    await otkryt(page, "", "");
    await page.setContent(DOBRYJ);
    const { zamery, propuski } = await izmeritVse(page);
    expect(narusheniya(zamery), "хорошая страница должна проходить").toEqual([]);
    expect(propuski).toEqual([]);
    const s = svodka(zamery);
    for (const v of ["обычный", "крупный", "отключённый", "фокус"] as const) expect(s[v].vsego, `вид «${v}» не замерен ни разу`).toBeGreaterThan(0);
    // крупный серый (#888, 3,5) прошёл именно как крупный; обычным он бы не прошёл
    const krup = nayti(zamery, "Крупный серый заголовок");
    expect(krup.vid).toBe("крупный");
    expect(blizko(krup.koeff, contrastRatio(hex("#888888"), BELYJ), 0.01)).toBe(true);
    expect(krup.koeff).toBeLessThan(NORMA.обычный);
    expect([krup.cvet, krup.fon]).toEqual(["#888888", "#ffffff"]); // в отчёте видно, что с чем сравнивали
    expect(nayti(zamery, "Жирный средний").vid).toBe("крупный");
    expect(nayti(zamery, "Отключена").vid).toBe("отключённый");
    expect(nayti(zamery, "Подсказка в поле").vid).toBe("обычный"); // подсказка в поле — тоже текст
    expect(nayti(zamery, "Цвет в oklch").ok).toBe(true); // oklch из Tailwind 4 читается
    expect(nayti(zamery, "Белый с прозрачностью на синем").koeff).toBeGreaterThan(8);
    expect(zamery.filter((z) => z.vid === "фокус").map((z) => z.tekst)).toEqual(["Основная кнопка", "Ссылка", "Поле"]);
  });

  test("плохая страница: нарушение каждого вида находится и названо по тексту", async ({ page }) => {
    await otkryt(page, "", "");
    await page.setContent(PLOHOJ);
    const { zamery } = await izmeritVse(page);
    const s = svodka(zamery);
    for (const v of ["обычный", "крупный", "отключённый", "фокус"] as const) expect(s[v].ploho, `нарушение вида «${v}» не найдено`).toBeGreaterThan(0);
    const stroki = narusheniya(zamery).join("\n");
    for (const t of ["Бледный обычный текст", "Бледный крупный заголовок", "Бледный жирный средний", "Отключена слишком бледно", "Бледная подсказка", "Без кольца", "Кольцо 1 px", "Кольцо почти белое"])
      expect(stroki, `нарушение «${t}» не названо`).toContain(`«${t}»`);
    expect(nayti(zamery, "Без кольца", "фокус").kolco).toBe("нет");
    expect(nayti(zamery, "Кольцо 1 px", "фокус").kolco).toContain("outline 1px");
    expect(nayti(zamery, "Кольцо почти белое", "фокус").koeff).toBeLessThan(NORMA.фокус);
  });

  // Границы: норма ровно на волоске — 4,542 проходит, 4,478 нет; 3,033 проходит, 2,995 нет.
  const GRANICY: { id: string; css: string; vid: Zamer["vid"]; ok: boolean; kak: string }[] = [
    { id: "g01", css: "color:#767676", vid: "обычный", ok: true, kak: "#767676 на белом, 4,54" },
    { id: "g02", css: "color:#777777", vid: "обычный", ok: false, kak: "#777777, 4,48 — на шаг светлее" },
    { id: "g03", css: "color:#777777;font-size:24px", vid: "крупный", ok: true, kak: "тот же серый 24 px — уже крупный, хватает 3" },
    { id: "g04", css: "color:#777777;font-size:14pt;font-weight:700", vid: "крупный", ok: true, kak: "14 pt жирным — крупный" },
    { id: "g05", css: "color:#777777;font-size:14pt;font-weight:400", vid: "обычный", ok: false, kak: "14 pt обычным — НЕ крупный" },
    { id: "g06", css: "color:#949494;font-size:24px", vid: "крупный", ok: true, kak: "#949494, 3,03" },
    { id: "g07", css: "color:#959595;font-size:24px", vid: "крупный", ok: false, kak: "#959595, 2,995 — не дотянул до 3" },
    { id: "g08", css: "color:oklch(0.3 0 0)", vid: "обычный", ok: true, kak: "oklch читается" },
    { id: "g09", css: "color:rgba(0,0,0,.4)", vid: "обычный", ok: false, kak: "чёрный 40 % на белом ≈ #999" },
    { id: "g10", css: "color:#000;opacity:.3", vid: "обычный", ok: false, kak: "прозрачность элемента портит контраст" },
    { id: "g11", css: "color:#ffffff;background:#767676", vid: "обычный", ok: true, kak: "белый на #767676, фон у самого элемента" },
    { id: "g12", css: "color:#ffffff;background:#777777", vid: "обычный", ok: false, kak: "белый на #777777" },
  ];
  test("границы норм: таблица из 12 замеров с заранее известным ответом", async ({ page }) => {
    await otkryt(page, "", GRANICY.map((g) => `<p id="${g.id}" style="margin:4px 0;${g.css}">${g.id}</p>`).join("") +
      `<button id="d1" disabled style="background:#fff;border:0;color:#949494">d1</button>` +
      `<button id="d2" disabled style="background:#fff;border:0;color:#959595">d2</button>` +
      `<a id="d3" aria-disabled="true" style="color:#959595">d3</a>` +
      `<fieldset disabled style="border:0"><label>d4 <input aria-label="d4" value="d4v" style="color:#959595"></label></fieldset>`);
    const { zamery } = await izmeritTekst(page);
    for (const g of GRANICY) {
      const z = nayti(zamery, g.id);
      expect({ vid: z.vid, ok: z.ok }, `${g.id}: ${g.kak} (${z.koeff.toFixed(3)}:1)`).toEqual({ vid: g.vid, ok: g.ok });
    }
    expect(nayti(zamery, "d1")).toMatchObject({ vid: "отключённый", ok: true });
    expect(nayti(zamery, "d2")).toMatchObject({ vid: "отключённый", ok: false });
    expect(nayti(zamery, "d3")).toMatchObject({ vid: "отключённый", ok: false }); // aria-disabled — тоже отключённый
    expect(nayti(zamery, "d4v")).toMatchObject({ vid: "отключённый", ok: false }); // поле внутри отключённого fieldset
  });

  test("фон — картинка или градиент не угадывается: элемент в пропусках с причиной, а не в нарушениях", async ({ page }) => {
    await otkryt(page, "", `<p style="background:linear-gradient(#ffffff,#cccccc);color:#555555">Текст на градиенте</p><p style="color:#999999">Обычный бледный</p>`);
    const { zamery, propuski } = await izmeritTekst(page);
    expect(propuski).toHaveLength(1);
    expect(propuski[0]).toMatchObject({ tekst: "Текст на градиенте" });
    expect(propuski[0]!.prichina).toContain("градиент");
    expect(zamery.map((z) => z.tekst)).toEqual(["Обычный бледный"]);
  });

  test("скрытое не считается: display:none, visibility:hidden, opacity:0, «только для экрана-читалки» 1×1", async ({ page }) => {
    await otkryt(page, ".sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}",
      `<p style="display:none;color:#eee">скрыто1</p><p style="visibility:hidden;color:#eee">скрыто2</p><p style="opacity:0;color:#eee">скрыто3</p><span class="sr" style="color:#eee">скрыто4</span><p style="color:#eee">видно</p>`);
    const { zamery } = await izmeritTekst(page);
    expect(zamery.map((z) => z.tekst)).toEqual(["видно"]);
    expect(zamery[0]!.ok).toBe(false);
  });

  // Фокус: кольцо обязано быть видимым, от 2 px и от 3:1 к фону, на котором лежит.
  const FOKUS: { t: string; ok: boolean; kolco: RegExp | null; kak: string }[] = [
    { t: "k1", ok: true, kolco: /outline 2px/, kak: "контур 2 px синий на белом" },
    { t: "k2", ok: false, kolco: /outline 1px/, kak: "контур 1 px — тонко" },
    { t: "k3", ok: true, kolco: /тень 2px/, kak: "кольцо-тенью 2 px (так рисует Tailwind ring-2), контур убран" },
    { t: "k4", ok: false, kolco: null, kak: "контур прозрачный — кольца нет" },
    { t: "k5", ok: false, kolco: /outline 2px/, kak: "контур 2 px, но почти белый на белом" },
    { t: "k6", ok: false, kolco: null, kak: "outline:none без замены" },
    { t: "k7", ok: false, kolco: /outline 2px/, kak: "синий контур на тёмно-синем фоне родителя" },
    { t: "k8", ok: true, kolco: /outline 2px/, kak: "белый контур на тёмно-синем фоне родителя" },
    { t: "k9", ok: true, kolco: /тень 3px/, kak: "кольцо-тенью 3 px поверх прозрачных теней Tailwind" },
  ];
  test("фокус с клавиатуры: кольцо ≥ 2 px и ≥ 3:1 — 9 случаев с заранее известным ответом", async ({ page }) => {
    await otkryt(page, `button{font:inherit;padding:8px 12px;border:0;background:#eeeeee;color:#111;margin:4px}
      .k1:focus-visible{outline:2px solid #1d4ed8;outline-offset:2px}
      .k2:focus-visible{outline:1px solid #1d4ed8}
      .k3:focus-visible{outline:none;box-shadow:0 0 0 2px #1d4ed8}
      .k4:focus-visible{outline:2px solid transparent}
      .k5:focus-visible{outline:2px solid #eeeeee;outline-offset:2px}
      .k6:focus-visible{outline:none}
      .k7:focus-visible{outline:2px solid #1d4ed8;outline-offset:2px}
      .k8:focus-visible{outline:2px solid #ffffff;outline-offset:2px}
      .k9:focus-visible{outline:none;box-shadow:0 0 #0000,0 0 #0000,0 0 0 3px #1d4ed8}
      .tm{background:#1e3a8a;padding:8px}`,
      `<button class="k1">k1</button><button class="k2">k2</button><button class="k3">k3</button><button class="k4">k4</button><button class="k5">k5</button><button class="k6">k6</button>
       <div class="tm"><button class="k7">k7</button><button class="k8">k8</button></div><button class="k9">k9</button>`);
    const { zamery, propuski } = await izmeritFokus(page);
    expect(propuski).toEqual([]);
    expect(zamery.map((z) => z.tekst)).toEqual(FOKUS.map((f) => f.t)); // обошли все девять, по порядку, и остановились на круге
    for (const f of FOKUS) {
      const z = nayti(zamery, f.t, "фокус");
      expect(z.ok, `${f.t}: ${f.kak} → ${z.kolco}, ${z.koeff.toFixed(2)}:1`).toBe(f.ok);
      if (f.kolco) expect(z.kolco, f.t).toMatch(f.kolco);
      else expect(z.kolco, f.t).toBe("нет");
    }
  });

  test("составное поле: кольцо на обёртке (focus-within), наружное и внутреннее, засчитывается; постоянная рамка без изменения при фокусе — нет; штатное кольцо браузера — да", async ({ page }) => {
    await otkryt(page, `button,input{font:inherit}
      .obertka{display:inline-block;padding:4px;border-radius:6px}
      .obertka:focus-within{box-shadow:0 0 0 2px #1d4ed8}
      .obertka input,.vnutri input{outline:none;border:1px solid #6b7280}
      .vnutri{display:inline-block;padding:4px;background:#fff;box-shadow:inset 0 0 0 1px #9ca3af}
      .vnutri:focus-within{box-shadow:inset 0 0 0 2px #1d4ed8}
      .postoyannoe{box-shadow:0 0 0 2px #1d4ed8;outline:none;border:0;padding:8px 12px;margin:8px}
      .postoyannoe:focus-visible{outline:none}`,
      `<div class="obertka"><input aria-label="w1"></div>
       <div class="vnutri"><input aria-label="v1"></div>
       <button class="postoyannoe">p1</button>
       <button>u1</button>`);
    const { zamery } = await izmeritFokus(page);
    expect(zamery.map((z) => z.tekst)).toEqual(["w1", "v1", "p1", "u1"]);
    // кольцо «внутрь» (Tailwind `ring-2 ring-inset` на обёртке поля — так сделан наш Input): рамка была 1 px серой, при фокусе стала 2 px синей
    const v1 = nayti(zamery, "v1", "фокус");
    expect(v1.ok, `v1: ${v1.kolco}, ${v1.koeff.toFixed(2)}:1`).toBe(true);
    expect(v1.kolco).toContain("тень внутри 2px");
    expect([v1.cvet, v1.fon]).toEqual(["#1d4ed8", "#ffffff"]);
    const w1 = nayti(zamery, "w1", "фокус");
    expect(w1.ok, `w1: ${w1.kolco}`).toBe(true);
    expect(w1.kolco).toContain("на обёртке");
    expect(w1.cvet).toBe("#1d4ed8");
    expect(w1.fon).toBe("#ffffff");
    const p1 = nayti(zamery, "p1", "фокус");
    expect({ ok: p1.ok, kolco: p1.kolco }, "рамка была и до фокуса — это не кольцо фокуса").toEqual({ ok: false, kolco: "нет" });
    const u1 = nayti(zamery, "u1", "фокус");
    expect(u1.ok, `u1: ${u1.kolco}, ${u1.koeff.toFixed(2)}:1`).toBe(true);
    expect(u1.kolco).toContain("auto");
  });

  test("кольцо, которое проявляется плавно (200 мс), меряется после перехода: цвет итоговый, а не промежуточный", async ({ page }) => {
    await otkryt(page, `button{font:inherit;padding:8px 12px;border:0;background:#eee;color:#111;box-shadow:0 0 0 2px transparent;transition:box-shadow 200ms linear}
      button:focus-visible{outline:none;box-shadow:0 0 0 2px #1d4ed8}`, `<button>t1</button>`);
    const { zamery } = await izmeritFokus(page);
    const z = nayti(zamery, "t1", "фокус");
    expect([z.ok, z.cvet]).toEqual([true, "#1d4ed8"]);
  });

  test("фокус, оставшийся от щелчка мышью, обходу не мешает: обход начинается с чистого листа и идёт клавишей Tab", async ({ page }) => {
    await otkryt(page, ".a:focus-visible{outline:2px solid #1d4ed8}", `<button class="a">a</button>`);
    await page.getByRole("button", { name: "a" }).click();
    const { zamery } = await izmeritFokus(page);
    expect(zamery.map((z) => z.tekst)).toEqual(["a"]); // после сброса фокуса Tab снова находит кнопку
    expect(zamery[0]!.ok).toBe(true);
  });
});

// ───────────── 2б. дыры, найденные приёмкой круга 1 (r31): по одному случаю на каждую ─────────────
// Каждый тест ниже красный, если сломать соответствующее место помощника (проверено поломками — см. сдачу Z3859): (1) тень со сдвигом, (2) размытая тень и тень-«карточка»,
// (3) знак «−» и дроби в длинах тени, (4) фон под наружным и внутренним кольцом, (5) прозрачное кольцо, (6) обёртка на 2–3 уровня выше и на 4-м, (7) подпись отключённого поля, (8) галка, радио, ползунок, цвет, select.

test.describe("контраст · дыры приёмки круга 1", () => {
  test("(3) разбор тени: отрицательные и дробные длины читаются со знаком — Tailwind shadow-md отдаёт «0 4px 6px -1px»", () => {
    expect(razborTeni("rgba(0, 0, 0, 0.1) 0px 4px 6px -1px, rgba(0, 0, 0, 0.1) 0px 2px 4px -2px")).toEqual([
      { cvet: "rgba(0, 0, 0, 0.1)", x: 0, y: 4, razmyt: 6, rasshirenie: -1, vnutr: false },
      { cvet: "rgba(0, 0, 0, 0.1)", x: 0, y: 2, razmyt: 4, rasshirenie: -2, vnutr: false },
    ]);
    expect(razborTeni("rgb(29, 78, 216) -2px -3px 0px 0px")[0]).toMatchObject({ x: -2, y: -3, razmyt: 0, rasshirenie: 0 });
    expect(razborTeni("rgb(29, 78, 216) 0.5px 0px 0px 1.5px")[0]).toMatchObject({ x: 0.5, rasshirenie: 1.5 });
    expect(razborTeni("inset rgb(29, 78, 216) 0px 0px 0px -2px")[0]).toMatchObject({ rasshirenie: -2, vnutr: true });
  });

  // Тени, которые кольцом фокуса НЕ являются: сдвиг (по x, по y, по обеим осям), размытие, тень-«карточка» Tailwind, ширина 0 и отрицательная; контроль — настоящее кольцо 3 px.
  const TENI: { t: string; ok: boolean; kak: string }[] = [
    { t: "s1", ok: false, kak: "тень со сдвигом по x и y — не кольцо" },
    { t: "s2", ok: false, kak: "сдвиг только по x" },
    { t: "s3", ok: false, kak: "сдвиг только по y" },
    { t: "s4", ok: false, kak: "размытая тень вокруг — не кольцо" },
    { t: "s5", ok: false, kak: "тень карточки Tailwind (0 4px 6px -1px и 0 2px 4px -2px) — так рисуются карточки, не фокус" },
    { t: "s6", ok: false, kak: "ширина 0" },
    { t: "s7", ok: false, kak: "отрицательная ширина −2px" },
    { t: "s8", ok: true, kak: "контроль: настоящее кольцо 3 px" },
  ];
  test("(1)(2) тени, которые кольцом фокуса не считаются: сдвиг, размытие, тень карточки, нулевая и отрицательная ширина — «кольца нет»; настоящее кольцо проходит", async ({ page }) => {
    await otkryt(page, `button{font:inherit;padding:8px 12px;border:0;background:#eeeeee;color:#111;margin:6px}
      button:focus-visible{outline:none}
      .s1:focus-visible{box-shadow:3px 3px 0 3px #1d4ed8}
      .s2:focus-visible{box-shadow:3px 0 0 3px #1d4ed8}
      .s3:focus-visible{box-shadow:0 3px 0 3px #1d4ed8}
      .s4:focus-visible{box-shadow:0 0 6px 3px #1d4ed8}
      .s5:focus-visible{box-shadow:0 4px 6px -1px rgba(0,0,0,.1),0 2px 4px -2px rgba(0,0,0,.1)}
      .s6:focus-visible{box-shadow:0 0 0 0 #1d4ed8}
      .s7:focus-visible{box-shadow:0 0 0 -2px #1d4ed8}
      .s8:focus-visible{box-shadow:0 0 0 3px #1d4ed8}`,
      TENI.map((x) => `<button class="${x.t}">${x.t}</button>`).join(""));
    const { zamery, propuski } = await izmeritFokus(page);
    expect(propuski).toEqual([]);
    expect(zamery.map((z) => z.tekst)).toEqual(TENI.map((x) => x.t));
    for (const x of TENI) {
      const z = nayti(zamery, x.t, "фокус");
      expect(z.ok, `${x.t}: ${x.kak} → ${z.kolco}, ${z.koeff.toFixed(2)}:1`).toBe(x.ok);
      if (x.ok) expect(z.kolco, x.t).toMatch(/тень 3px/);
      else expect(z.kolco, `${x.t}: кольца быть не должно`).toBe("нет");
    }
  });

  test("(4) фон под кольцом: наружное лежит на фоне родителя, внутреннее и контур с отрицательным отступом — на фоне самого элемента", async ({ page }) => {
    // Родитель тёмно-синий, кнопка белая; то же синее кольцо на тёмном фоне — незаметно, на белом — отлично.
    await otkryt(page, `.tm{background:#1e3a8a;padding:12px}
      button{font:inherit;padding:8px 12px;border:0;background:#ffffff;color:#111;margin:8px}
      .b1:focus-visible{outline:none;box-shadow:0 0 0 2px #1d4ed8}
      .b2:focus-visible{outline:none;box-shadow:inset 0 0 0 2px #1d4ed8}
      .b3:focus-visible{outline:2px solid #1d4ed8;outline-offset:0}
      .b4:focus-visible{outline:2px solid #1d4ed8;outline-offset:2px}
      .b5:focus-visible{outline:2px solid #1d4ed8;outline-offset:-2px}`,
      `<div class="tm"><button class="b1">b1</button><button class="b2">b2</button><button class="b3">b3</button><button class="b4">b4</button><button class="b5">b5</button></div>`);
    const { zamery } = await izmeritFokus(page);
    expect(zamery.map((z) => z.tekst)).toEqual(["b1", "b2", "b3", "b4", "b5"]);
    const b = (t: string) => nayti(zamery, t, "фокус");
    expect([b("b1").ok, b("b1").fon], "b1: наружное кольцо-тень — на фоне родителя (тёмно-синий)").toEqual([false, "#1e3a8a"]);
    expect([b("b2").ok, b("b2").fon, b("b2").kolco], "b2: внутреннее кольцо — на фоне самой кнопки (белый)").toEqual([true, "#ffffff", "тень внутри 2px"]);
    expect([b("b3").ok, b("b3").fon], "b3: контур с отступом 0 — снаружи, на родителе").toEqual([false, "#1e3a8a"]);
    expect([b("b4").ok, b("b4").fon], "b4: контур с отступом +2 — снаружи, на родителе").toEqual([false, "#1e3a8a"]);
    expect([b("b5").ok, b("b5").fon], "b5: контур с отступом −2 — внутри, на самой кнопке").toEqual([true, "#ffffff"]);
  });

  test("(5) полупрозрачное кольцо: контраст считается с учётом прозрачности — бледное не проходит, плотное проходит; цвет в отчёте — уже смешанный", async ({ page }) => {
    await otkryt(page, `button{font:inherit;padding:8px 12px;border:0;background:#eeeeee;color:#111;margin:8px}
      button:focus-visible{outline:none}
      .a1:focus-visible{outline:2px solid rgba(29,78,216,.3);outline-offset:2px}
      .a2:focus-visible{box-shadow:0 0 0 2px rgba(29,78,216,.3)}
      .a3:focus-visible{outline:2px solid rgba(0,0,0,.8);outline-offset:2px}
      .a4:focus-visible{box-shadow:0 0 0 2px rgba(0,0,0,.8)}`,
      `<button class="a1">a1</button><button class="a2">a2</button><button class="a3">a3</button><button class="a4">a4</button>`);
    const { zamery } = await izmeritFokus(page);
    expect(zamery.map((z) => z.tekst)).toEqual(["a1", "a2", "a3", "a4"]);
    const bledno = nalozhit([29, 78, 216, 0.3], BELYJ);
    // canvas округляет прозрачность до 1/255 (0,3 → 77/255), поэтому цвет сверяем с допуском 2 на канал, а не «в точности»
    const pochti = (a: string | undefined, b: string) => !!a && [1, 3, 5].every((i) => Math.abs(parseInt(a.slice(i, i + 2), 16) - parseInt(b.slice(i, i + 2), 16)) <= 2);
    const plotno = nalozhit([0, 0, 0, 0.8], BELYJ);
    for (const t of ["a1", "a2"]) {
      const z = nayti(zamery, t, "фокус");
      expect(z.ok, `${t}: кольцо 30 % синего на белом — бледное (${z.koeff.toFixed(2)}:1)`).toBe(false);
      expect(z.koeff).toBeLessThan(NORMA.фокус);
      expect(blizko(z.koeff, contrastRatio(bledno, BELYJ), 0.05), `${t}: считается по смешанному цвету, а не по чистому синему`).toBe(true);
      expect(pochti(z.cvet, hexOf(bledno)), `${t}: цвет в отчёте ${z.cvet} — смешанный ${hexOf(bledno)}, а не чистый #1d4ed8`).toBe(true);
    }
    for (const t of ["a3", "a4"]) {
      const z = nayti(zamery, t, "фокус");
      expect(z.ok, `${t}: кольцо 80 % чёрного на белом — плотное (${z.koeff.toFixed(2)}:1)`).toBe(true);
      expect(blizko(z.koeff, contrastRatio(plotno, BELYJ), 0.05)).toBe(true);
      expect(pochti(z.cvet, hexOf(plotno)), `${t}: цвет в отчёте ${z.cvet} — смешанный ${hexOf(plotno)}`).toBe(true);
    }
  });

  test("(6) кольцо на обёртке выше первого предка: 2 и 3 уровня вверх засчитываются, 4-й уровень — уже нет", async ({ page }) => {
    await otkryt(page, `.w{display:inline-block;padding:6px;margin:6px;border-radius:6px} .w:focus-within{box-shadow:0 0 0 2px #1d4ed8}
      input{font:inherit;outline:none;border:1px solid #6b7280}`,
      `<div class="w"><input aria-label="n1"></div>
       <div class="w"><div><input aria-label="n2"></div></div>
       <div class="w"><div><div><input aria-label="n3"></div></div></div>
       <div class="w"><div><div><div><input aria-label="n4"></div></div></div></div>`);
    const { zamery } = await izmeritFokus(page);
    expect(zamery.map((z) => z.tekst)).toEqual(["n1", "n2", "n3", "n4"]);
    for (const t of ["n1", "n2", "n3"]) {
      const z = nayti(zamery, t, "фокус");
      expect(z.ok, `${t}: кольцо на обёртке → ${z.kolco}, ${z.koeff.toFixed(2)}:1`).toBe(true);
      expect(z.kolco, t).toContain("на обёртке");
    }
    const n4 = nayti(zamery, "n4", "фокус");
    expect({ ok: n4.ok, kolco: n4.kolco }, "n4: обёртка дальше трёх уровней — кольцом этого поля не считается").toEqual({ ok: false, kolco: "нет" });
  });

  test("(7) подпись отключённого поля — тоже «отключённый» (через for и через обёртку label); подпись рабочего поля — обычный текст", async ({ page }) => {
    await otkryt(page, "", `<label for="dl1" style="color:#949494">Подпись А</label><input id="dl1" disabled>
      <label style="color:#949494">Подпись Б <input disabled></label>
      <label for="dl3" style="color:#949494">Подпись В</label><input id="dl3">`);
    const { zamery } = await izmeritTekst(page);
    // #949494 на белом = 3,03:1: для отключённого хватает (норма 3), для обычного текста — нет (норма 4,5)
    expect(nayti(zamery, "Подпись А")).toMatchObject({ vid: "отключённый", ok: true });
    expect(nayti(zamery, "Подпись Б")).toMatchObject({ vid: "отключённый", ok: true });
    expect(nayti(zamery, "Подпись В")).toMatchObject({ vid: "обычный", ok: false });
  });

  test("(8) галка, радио, ползунок и выбор цвета текстом не меряются; выбранный пункт select читается как текст", async ({ page }) => {
    await otkryt(page, "", `<label><input type="checkbox" value="cbx" style="color:#eeeeee"> <span>Галка</span></label>
      <input type="radio" value="rdo" style="color:#eeeeee">
      <input type="range" value="37" style="color:#eeeeee">
      <input type="color" value="#eeeeee" style="color:#eeeeee">
      <select aria-label="Выбор" style="color:#eeeeee"><option>Выбранный пункт</option><option>Другой пункт</option></select>`);
    const { zamery } = await izmeritTekst(page);
    expect(zamery.map((z) => z.tekst), "в замерах только подпись «Галка» и выбранный пункт select").toEqual(["Галка", "Выбранный пункт"]);
    expect(nayti(zamery, "Выбранный пункт")).toMatchObject({ vid: "обычный", ok: false, cvet: "#eeeeee" });
  });
});

// ───────────── 3. настоящие экраны (нужен запущенный кабинет) ─────────────

const BASE = process.env.LK_CONTRAST_URL;
// Адреса, которые открываются без входа и без базы данных. Экраны за входом добавляют задачи 143–146 и тех, кто их расписывает по состояниям.
const ADRESA = (process.env.LK_CONTRAST_PATHS ?? "/lk/vhod,/admin/vhod").split(",").map((s) => s.trim()).filter(Boolean);

// Известные нарушения экранов входа (замер 01.01.2027, код экрана задачей не менялся): белый текст на фирменном цвете кнопки — 4,19:1 при норме 4,5.
// Это токен цвета (`bg-brand-solid`), а не один экран: он же на логотипе «R» и на главной кнопке. Пока не починено — тест его ждёт; новое нарушение красит тест,
// а починка ИЗВЕСТНОГО тоже красит — значит, его пора убрать из этого списка. Чинить цвет — решение по дизайну, не этой задачи.
const IZVESTNYE = [
  { vid: "обычный", tekst: "R", cvet: "#ffffff", fon: "#b06a4a" },
  { vid: "обычный", tekst: "Получить код в Телеграме", cvet: "#ffffff", fon: "#b06a4a" },
] as const;
const izvestnoe = (z: Zamer) => IZVESTNYE.some((k) => k.vid === z.vid && k.tekst === z.tekst && k.cvet === z.cvet && k.fon === z.fon);

test.describe("контраст · настоящие экраны", () => {
  test.skip(!BASE, "нужен LK_CONTRAST_URL — адрес запущенного кабинета (например http://127.0.0.1:3100)");
  for (const adres of ADRESA) {
    for (const w of [375, 1600]) {
      test(`${adres} · ширина ${w}: текст и фокус — новых нарушений нет, известные всё ещё на месте`, async ({ page }, testInfo) => {
        await page.setViewportSize({ width: w, height: w <= 375 ? 667 : 900 });
        const otvet = await page.goto(new URL(adres, BASE).href, { waitUntil: "networkidle" });
        expect(otvet?.status(), "страница открылась").toBeLessThan(400);
        const itog = await izmeritVse(page, { maxShagov: 80 });
        await testInfo.attach(`kontrast-${adres.replace(/\W+/g, "_")}-w${w}.json`, { body: JSON.stringify({ adres, shirina: w, svodka: svodka(itog.zamery), narusheniya: narusheniya(itog.zamery), propuski: itog.propuski }, null, 1), contentType: "application/json" });
        expect(itog.zamery.length, "на странице нашлось что замерять").toBeGreaterThan(0);
        const plohie = itog.zamery.filter((z) => !z.ok);
        expect(narusheniya(plohie.filter((z) => !izvestnoe(z))), "новые нарушения").toEqual([]);
        const ostalis = IZVESTNYE.filter((k) => plohie.some((z) => izvestnoe(z) && z.tekst === k.tekst)).map((k) => k.tekst);
        expect(ostalis, "известные нарушения исправлены — уберите их из IZVESTNYE").toEqual(IZVESTNYE.map((k) => k.tekst));
      });
    }
  }
});
