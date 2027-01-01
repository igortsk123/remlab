import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { test, expect, type BrowserContext, type Page } from "@playwright/test";
import { skipWithoutDb, startOwnServer, type OwnServer } from "../support/own-server";

// Z3120 · задача плана Астры №375 (тип В, макет q70 «Проверка мешей», состояние «netdannyh»): независимая e2e-проверка уже работающего экрана `/lab/mesh-check`
// (`app/lab/mesh-check/page.tsx`, `components/lab/MeshCheckBoard.tsx`). Код экрана не меняется.
// Состояние «netdannyh» макета: карточка товара, которого нет в снимке магазина, — панель «Товар · нет данных магазина» с подписью «Товара нет в снимке Hoff от 30 дек.
// «Ок» и «Брак» ставить можно.», блоки «Цена / Наличие / Габариты / Путь в 3D → Нет данных магазина», «История → Отметок ещё не было.» (`maket-vse/sverka-en-dannye/izvlecheno.json`, ключ q70).
// ВАЖНО: такого состояния в коде экрана сейчас НЕТ — ни панели «Товар», ни подписей «Нет данных магазина», «Отметок ещё не было» (в `components/lab/MeshCheck*.tsx` их нет), а
// чтобы получить товар без снимка, в пустую тестовую базу пришлось бы класть выдуманную строку `mesh_audit_items`. Поэтому проверки самого состояния оформлены как `test.fixme`
// с причиной (см. конец файла), а не подогнаны. Всё остальное по заданию — права, ширины 375/768/1600/1920 без горизонтальной прокрутки, доступность, кадр на каждую ширину —
// проверено на том состоянии экрана, которое реально получается на пустой тестовой базе: страница открыта, разделов с моделями нет («В этом разделе моделей пока нет.»).
// Окружение (Z4394): без TEST_DATABASE_URL файл пропускается целиком — общий прогон CI не страдает. С ней помощник `e2e/lk/support/own-server.ts` (Z4330) сам поднимает СВОЙ сервер
// на СВОЕЙ пустой базе (схема db/init), с `LAB_OPEN_FOR_ADMIN=1` и выдуманной парой Админа, входит ею и в конце гасит сервер и удаляет базу. Q70_OUT — папка отчёта (по умолчанию .data/e2e-lk-q70).
// Телефон и код в отчёты и кадры не попадают.

let BASE = "";   // адрес своего сервера: известен после beforeAll
let srv: OwnServer | null = null;
const OUT = process.env.Q70_OUT ?? ".data/e2e-lk-q70";
const URL_PAGE = "/lab/mesh-check";
const WIDTHS = [375, 768, 1600, 1920] as const;

test.describe.configure({ mode: "serial" });
skipWithoutDb();

test.beforeAll(async () => {
  srv = await startOwnServer({ tag: "q70nd", env: { LAB_OPEN_FOR_ADMIN: "1" } });
  BASE = srv.baseURL;
});
test.afterAll(async () => {
  await srv?.stop();
});

const PUSTO = "В этом разделе моделей пока нет.";

async function vojti(context: BrowserContext): Promise<void> {
  const { phone, code } = srv!;   // выдуманная пара Админа своего сервера
  const r = await context.request.post(`${BASE}/admin/enter`, { headers: { "content-type": "application/json", origin: new URL(BASE).origin }, data: { action: "verify", phone, code, kind: "perm" } });
  expect(r.status(), "вход по телефону и постоянному коду").toBe(200);
}

async function otkryt(page: Page, shirina: number): Promise<void> {
  await page.setViewportSize({ width: shirina, height: shirina < 700 ? 800 : 900 });
  const r = await page.goto(`${BASE}${URL_PAGE}`, { waitUntil: "domcontentloaded" });
  expect(r?.status(), "страница проверки мешей открывается").toBe(200);
  try {
    // Вошедшего первый раз спрашивают «Кто проверяет?» (имя хранится в браузере, `MeshCheckReviewer`): называемся и идём дальше.
    const imya = page.getByLabel("Имя");
    const nachat = page.getByRole("button", { name: "Начать" });
    await expect(imya.or(page.getByText(PUSTO))).toBeVisible({ timeout: 60_000 }); // dev-сборка первый раз компилирует страницу
    if (await imya.isVisible()) {
      await expect(nachat).toBeDisabled(); // пока имени нет, «Начать» выключена
      await expect(async () => {
        await imya.fill("Проверяющий e2e");
        await expect(nachat).toBeEnabled({ timeout: 1_500 });
      }).toPass({ timeout: 40_000 });
      await nachat.click();
    }
    await expect(page.getByText(PUSTO)).toBeVisible({ timeout: 30_000 });
  } catch (e) {
    const tekst = (await page.locator("body").innerText().catch(() => "")).replace(/\s+/g, " ").slice(0, 400);
    throw new Error(`страница проверки мешей не показала «${PUSTO}». Что на экране: «${tekst}»; адрес ${page.url().replace(BASE, "")}`, { cause: e });
  }
}

/**
 * Горизонтальной прокрутки у страницы нет: ширина документа не больше окна (1 px — на округление), И ни один видимый заголовок, кнопка, ссылка, абзац или поле не
 * вылезает за край окна (рамка «Админ» прячет лишнюю ширину внутри себя — проверки одного документа мало; проверено поломкой: страница в 2600 px прежней проверкой не ловилась).
 * Полосы, которые прокручиваются нарочно (меню-полоса на телефоне), не считаются: у них есть предок с `overflow-x: auto | scroll`.
 */
async function bezGorizontalnojProkrutki(page: Page): Promise<{ doc: number; okno: number; vylezli: string[] }> {
  return page.evaluate(() => {
    const okno = window.innerWidth;
    const vylezli: string[] = [];
    const naRolike = (e: Element): boolean => {
      for (let p = e.parentElement; p; p = p.parentElement) {
        const ox = getComputedStyle(p).overflowX;
        if (ox === "auto" || ox === "scroll") return true;
      }
      return false;
    };
    for (const e of Array.from(document.querySelectorAll<HTMLElement>("h1, h2, h3, button, a[href], p, input, select"))) {
      const st = getComputedStyle(e);
      const r = e.getBoundingClientRect();
      if (st.display === "none" || st.visibility === "hidden" || r.width === 0 || r.height === 0) continue;
      if ((r.right > okno + 1 || r.left < -1) && !naRolike(e)) vylezli.push(`${e.tagName.toLowerCase()} «${(e.textContent ?? "").trim().slice(0, 30)}» ${Math.round(r.left)}…${Math.round(r.right)}`);
    }
    return { doc: document.documentElement.scrollWidth, okno, vylezli: vylezli.slice(0, 5) };
  });
}

test.describe("q70 · Проверка мешей · права", () => {
  test("без входа страница не открывает список: только окно «Код доступа»", async ({ page }) => {
    const r = await page.goto(`${BASE}${URL_PAGE}`, { waitUntil: "domcontentloaded" });
    expect(r?.status()).toBe(200);
    await expect(page.getByLabel("Код доступа")).toBeVisible({ timeout: 60_000 });
    await expect(page.getByRole("button", { name: "Войти" })).toBeVisible();
    await expect(page.getByText(PUSTO)).toHaveCount(0);
    await expect(page.getByRole("button", { name: /Брак/ })).toHaveCount(0);
  });

  test("неверный код доступа не пускает: видно «Неверный код», список не открылся", async ({ page }) => {
    await page.goto(`${BASE}${URL_PAGE}`, { waitUntil: "domcontentloaded" });
    const pole = page.getByLabel("Код доступа");
    const vojtiKnopka = page.getByRole("button", { name: "Войти" });
    // страница ещё «оживает» (dev-сборка): пока она не готова, ввод не доходит до состояния и кнопка остаётся выключенной — вводим заново, пока не включится
    await expect(async () => {
      await pole.fill("не-тот-код-q70");
      await expect(vojtiKnopka).toBeEnabled({ timeout: 1_500 });
    }).toPass({ timeout: 40_000 });
    await vojtiKnopka.click();
    await expect(page.getByText(/Неверный код|Вход недоступен/)).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText(PUSTO)).toHaveCount(0);
  });

  test("вошедший администратор на тест-сайте видит страницу проверки", async ({ page, context }) => {
    await vojti(context);
    await otkryt(page, 1600);
    await expect(page.getByLabel("Код доступа")).toHaveCount(0);
  });
});

test.describe("q70 · Проверка мешей · ширины и доступность (пустая тестовая база)", () => {
  for (const w of WIDTHS) {
    test(`ширина ${w}: без горизонтальной прокрутки, кадр в отчёт`, async ({ page, context }) => {
      await vojti(context);
      await otkryt(page, w);
      const m = await bezGorizontalnojProkrutki(page);
      expect(m.doc, `страница шире окна: документ ${m.doc} px при окне ${m.okno} px`).toBeLessThanOrEqual(m.okno + 1);
      expect(m.vylezli, `за край окна ${m.okno} px вылезают: ${m.vylezli.join("; ")}`).toEqual([]);
      const dir = join(OUT, "kadry");
      mkdirSync(dir, { recursive: true });
      await page.screenshot({ path: join(dir, `q70-netdannyh-${w}.png`), fullPage: true });
    });
  }

  test("у каждой кнопки, ссылки и поля есть имя; первый Tab даёт видимый фокус", async ({ page, context }) => {
    await vojti(context);
    await otkryt(page, 1600);
    const bezImeni = await page.evaluate(() => {
      const uzly = Array.from(document.querySelectorAll<HTMLElement>("main button, main a[href], main input, main select, main textarea"));
      return uzly
        .filter((e) => {
          const st = getComputedStyle(e);
          return st.display !== "none" && st.visibility !== "hidden" && e.getAttribute("aria-hidden") !== "true";
        })
        .filter((e) => {
          const nazv = (e.getAttribute("aria-label") ?? "").trim() || (e.textContent ?? "").trim() || (e.getAttribute("title") ?? "").trim();
          const svyaz = (e as HTMLInputElement).labels?.length ? "label" : "";
          return !nazv && !svyaz;
        })
        .map((e) => e.outerHTML.slice(0, 120));
    });
    expect(bezImeni, "элементы без имени (доступный текст, aria-label или label)").toEqual([]);

    await page.keyboard.press("Tab");
    const fokus = await page.evaluate(() => {
      const a = document.activeElement as HTMLElement | null;
      if (!a || a === document.body) return null;
      const st = getComputedStyle(a);
      return { outline: st.outlineStyle !== "none" && parseFloat(st.outlineWidth) > 0, ten: st.boxShadow !== "none" };
    });
    expect(fokus, "после Tab фокус на каком-то элементе").not.toBeNull();
    expect(fokus!.outline || fokus!.ten, "у элемента в фокусе есть обводка или тень").toBe(true);
  });
});

// Состояние «netdannyh» макета — что нужно, чтобы его проверить, и почему сейчас нельзя (список для сдачи задачи).
test.describe("q70 · Проверка мешей · состояние «netdannyh»", () => {
  test.fixme("панель «Товар» показывает «нет данных магазина» и подпись «Товара нет в снимке Hoff»", async () => {
    // Причина 1: в коде экрана нет панели «Товар» и этих подписей (`grep` по components/lab/MeshCheck*.tsx и lib/mesh-audit: «нет данных магазина», «Нет в снимке», «Путь в 3D», «Габариты» — пусто).
    // Причина 2: нужен товар из `mesh_audit_items`, которого нет в снимке магазина; в пустую тестовую базу это пришлось бы класть выдуманной строкой (запрещено заданием).
  });

  test.fixme("у такого товара «Ок» и «Брак» ставятся, «История» — «Отметок ещё не было.»", async () => {
    // Причина та же: нет карточки без снимка и нет блока «История» с этой подписью; отметки живут в `mesh_audit_marks`, строка товара в `mesh_audit_items` — данные выдумывать нельзя.
  });

  test.fixme("блоки «Цена», «Наличие», «Габариты», «Путь в 3D» показывают «Нет данных магазина» (не «0» и не пусто)", async () => {
    // Причина та же: таких блоков на экране пока нет; когда появятся, проверка — по реальной строке без снимка из выгрузки, не по выдуманной.
  });
});
