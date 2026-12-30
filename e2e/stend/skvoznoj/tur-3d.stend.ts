import { test, expect, type Frame, type Page } from "@playwright/test";
import { obs, snap } from "./lib";

// Z177-Г6 (r12): тур готового задания партнёра на стенде — стартовая карточка → 3D → кадры ПК 1440×900 и телефон 375×667 → ручка фото отвечает 200.
// Без настоящих распознаваний и без записи в базу: берётся УЖЕ ГОТОВОЕ задание («Проверка Z130-n4 1425», `~/remlab-logs/T-20261228-z130n4/status-real.json`).
// Запуск (кука стенда — из файла входа, значение не печатается):
//   STEND_BASE_URL=https://192.168.0.44:8443 STEND_KUKA="$(cat ~/remlab-logs/T-20261228-z173/vhod/kuka-rt_k.txt)" STEND_OUT=<каталог кадров> \
//   pnpm exec playwright test -c playwright.stend.skvoznoj.config.ts tur-3d
// Задание другое — `STEND_TUR_ID=<22 знака>`. Адрес тура берётся от стенда (`/try/<id>/tour?quiz=1`), а не из `tourUrl` задания: у него был боевой хост (DEF-2812-001).
// Кадры — `<STEND_OUT>/kadry/<pk|375>/TUR-*.png`, строки наблюдений — `obs.txt` (метка TUR). 3D считается снятым, когда холст виден, не пуст (PNG холста не «плоский») и не меняется
// два замера подряд; без видеокарты стенда WebGL идёт программно (swiftshader) — медленно, ждём до 120 с.

const ID = process.env.STEND_TUR_ID ?? "azM2xR3sLlDw-ufqWQJEmA";
// `live=force` — страница тура не гасит 3D на «программном рендере» (у стенда видеокарты нет, WebGL идёт через swiftshader): без этого вместо 3D показывается заглушка
// «3D на этом устройстве не открывается» (tools/scout/flat215-demo/index.html: LIVE.force). Параметр действует только в этой проверке, на сам тур и данные не влияет.
const TUR = `/try/${ID}/tour?quiz=1&live=force`;
const PLOSKIJ = 15_000;          // PNG холста меньше этого — однотонный/пустой кадр (на 375×667 холст меньше, порог считаем от площади, см. nePust)

test.use({
  locale: "ru-RU",
  launchOptions: { args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] },
});
test.setTimeout(300_000);

type Zhurnal = { bad: string[]; photos: number[]; fotoPost: number[]; errors: string[] };
type Dannye = { variants?: { items?: { sku?: { img?: string } }[] }[] };   // данные тура: variants[].items[].sku.img — миниатюра товара (Z455)

function slushat(page: Page): Zhurnal {
  const z: Zhurnal = { bad: [], photos: [], fotoPost: [], errors: [] };
  page.on("response", (r) => {
    const u = new URL(r.url());
    // задание партнёра канала api: ручка `POST /api/trial/<id>/photo` (бесплатный check окна «Сделать фото») закрыта `openTrialId` — 404 задумано; считаем отдельно,
    // чтобы не пропустить смену поведения (ниже: статус строго 404, а не 200/500). Только этот метод и этот путь — не «/photo*» и не любые ≥400.
    if (r.request().method() === "POST" && /^\/api\/trial\/[^/]+\/photo$/.test(u.pathname)) z.fotoPost.push(r.status());
    else if (r.status() >= 400) z.bad.push(`${r.request().method()} ${r.status()} ${u.pathname.slice(0, 70)}`);
    if (/^\/api\/trial\/[^/]+\/photos$/.test(u.pathname)) z.photos.push(r.status());
  });
  page.on("pageerror", (e) => z.errors.push(String(e).slice(0, 120)));
  return z;
}

/** Холст не пустой: размер PNG на единицу площади выше порога (однотонный кадр сжимается почти в ноль). */
async function nePust(page: Page): Promise<{ ok: boolean; bytes: number; w: number; h: number }> {
  // холст ищем во всех кадрах страницы (тур бывает и в основном документе, и во вложенном) — берём самый большой видимый
  let c = null as ReturnType<Frame["locator"]> | null;
  let area = 0;
  for (const fr of page.frames()) {
    const all = fr.locator("canvas");
    for (let i = 0, n = await all.count().catch(() => 0); i < n; i++) {
      const b = await all.nth(i).boundingBox().catch(() => null);
      if (b && b.width * b.height > area && (await all.nth(i).isVisible().catch(() => false))) { area = b.width * b.height; c = all.nth(i); }
    }
  }
  if (!c) return { ok: false, bytes: 0, w: 0, h: 0 };
  const box = await c.boundingBox();
  if (!box || box.width < 100 || box.height < 100) return { ok: false, bytes: 0, w: box?.width ?? 0, h: box?.height ?? 0 };
  const png = await page.screenshot({ clip: box }).catch(() => Buffer.alloc(0));
  const floor = PLOSKIJ * Math.min(1, (box.width * box.height) / (1440 * 900));
  return { ok: png.length > floor, bytes: png.length, w: Math.round(box.width), h: Math.round(box.height) };
}

test("TUR · тур готового задания: стартовая карточка → 3D, кадры, фото-ручка 200", async ({ page, request }, testInfo) => {
  const z = slushat(page);
  await page.goto(TUR, { waitUntil: "domcontentloaded", timeout: 60_000 });
  await page.waitForTimeout(4_000);
  await snap(page, testInfo, "TUR-1-start");

  // стартовая карточка «Давайте узнаем ваш стиль» (лежит в основной странице тура) → «Сразу к вариантам» (без опроса)
  let knopka = null as ReturnType<Frame["getByText"]> | null;
  for (const fr of page.frames()) {
    const k = fr.getByText("Сразу к вариантам").first();
    if (await k.isVisible().catch(() => false)) { knopka = k; break; }
  }
  obs(testInfo, "TUR1", `стартовая карточка: ${knopka ? "есть" : "нет"}; адрес ${TUR.replace(ID, "<id>")}`);
  if (knopka) {
    // на телефоне поверх карточки бывает подсказка «Сюда можно тапнуть»: обычный клик → принудительный → прямое событие
    await knopka.click({ timeout: 6_000 })
      .catch(() => knopka!.click({ timeout: 6_000, force: true }))
      .catch(() => knopka!.dispatchEvent("click"));
    await page.waitForTimeout(1_000);
    await snap(page, testInfo, "TUR-2-posle-karty");
  }
  expect.soft(knopka, "стартовая карточка тура показана").not.toBeNull();

  // ждём 3D: холст виден, не пуст и не меняется два замера подряд
  const f = page.mainFrame();
  const gl = await f.evaluate(() => { const c = document.createElement("canvas"); return Boolean(c.getContext("webgl2") || c.getContext("webgl")); }).catch(() => false);
  let posl = -1, ustojchivo = 0, itog = { ok: false, bytes: 0, w: 0, h: 0 };
  const konec = Date.now() + 120_000;
  while (Date.now() < konec) {
    itog = await nePust(page);
    if (itog.ok && Math.abs(itog.bytes - posl) < itog.bytes * 0.02) ustojchivo += 1; else ustojchivo = 0;
    if (ustojchivo >= 2) break;
    posl = itog.bytes;
    await page.waitForTimeout(3_000);
  }
  obs(testInfo, "TUR2", `WebGL в кадре: ${gl ? "есть" : "НЕТ"}; холст ${itog.w}×${itog.h}, PNG ${itog.bytes} байт, непустой: ${itog.ok ? "да" : "НЕТ"}, устойчиво: ${ustojchivo >= 2 ? "да" : "нет"}`);
  await snap(page, testInfo, "TUR-3-3d");

  // ещё один кадр после покоя: чтобы отличить дорисовку от зависания
  await page.waitForTimeout(5_000);
  await snap(page, testInfo, "TUR-4-3d-pokoj");

  // фото-ручка: прямой запрос (кука стенда — из storageState) и то, что страница спрашивала сама
  const r = await request.get(`/api/trial/${ID}/photos`);
  const tel = await r.json().catch(() => ({}));
  obs(testInfo, "TUR3", `GET /photos → ${r.status()} ${JSON.stringify({ ok: tel.ok, shots: Array.isArray(tel.shots) ? tel.shots.length : null, pending: tel.pending })}; запросы страницы к /photos: ${z.photos.join(",") || "нет"}`);
  obs(testInfo, "TUR4", `ответы ≥400: ${z.bad.slice(0, 8).join("; ") || "нет"}; POST …/photo (задумано 404): ${z.fotoPost.join(",") || "не было"}; ошибок страницы: ${z.errors.length}${z.errors[0] ? ` (${z.errors[0]})` : ""}`);

  // картинки товаров (Z455): у каждого предмета со `sku.img` запрос …/tour/<img> (сервер → 302 на /demo/img) → 200. Ни у одного нет `img` (тур собран до докачки плиток) — тест
  // НЕ красный: пишет в аннотацию, что нужен перевыпуск (carried_tiles). Только GET, платного нет.
  const dd = (await (await request.get(`/try/${ID}/tour/demo-data.json`)).json().catch(() => ({}))) as Dannye;
  const imgs = [...new Set((dd.variants ?? []).flatMap((v) => (v.items ?? []).map((i) => i.sku?.img ?? "")).filter(Boolean))];
  const kody: number[] = [];
  for (const u of imgs) kody.push((await request.get(`/try/${ID}/tour/${u}`)).status());
  const ok200 = kody.filter((c) => c === 200).length;
  obs(testInfo, "TUR5", `картинки товаров: в данных ${imgs.length}, отдаются 200: ${ok200}${imgs.length ? ` (доля ${Math.round((100 * ok200) / imgs.length)} %)` : ""}${kody.some((c) => c !== 200) ? `; не 200: ${kody.filter((c) => c !== 200).join(",")}` : ""}`);
  if (!imgs.length) testInfo.annotations.push({ type: "картинки товаров", description: "картинок в данных нет: нужен перевыпуск тура (carried_tiles)" });

  // проверки — после кадров, чтобы кадры остались при любом исходе
  expect.soft(gl, "в кадре тура доступен WebGL").toBe(true);
  expect.soft(itog.ok, "3D снят: холст не пустой").toBe(true);
  expect.soft(ustojchivo, "3D устоялся (кадр не меняется)").toBeGreaterThanOrEqual(2);
  expect.soft(r.status(), "GET /api/trial/<id>/photos").toBe(200);
  expect.soft(z.photos.filter((s) => s !== 200), "запросы страницы к /photos без отказов").toEqual([]);
  expect.soft(z.bad.filter((s) => !s.includes("/photos")), "прочие ответы ≥400").toEqual([]);
  expect.soft(z.fotoPost.filter((s) => s !== 404), "POST /photo задания партнёра api: ручка закрыта openTrialId — строго 404").toEqual([]);
  expect.soft(kody.filter((c) => c !== 200), "картинки товаров тура (sku.img) → 200 через переадресацию на /demo/img").toEqual([]);
});
