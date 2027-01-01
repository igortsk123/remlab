// Z3118 (план Астры №372, тип В, q70 «Проверка мешей», состояние oshibka): независимая e2e-проверка уже работающего экрана /lab/mesh-check. Код экрана не меняется.
// Что считается «ошибкой» на этом экране (из исходников): (1) нажатие «✓ Ок» / «✕ Брак» не дошло до сервера — под карточкой красная строка с причиной, кнопки снова доступны
// (`components/lab/useMeshPress.ts`, `MeshCheckCard.tsx`); (2) комментарий не сохранился — подпись «не сохранилось, повторю» (`MeshCheckNote.tsx`); (3) вход закрыт — без куки
// проверяющего страница показывает только форму «Код доступа», карточек нет (`MeshAuditLogin`).
// Запуск (только Azure cpu1, Z4394): TEST_DATABASE_URL=<пустая база> bash ~/remlab-logs/na-azure pnpm exec playwright test e2e/lk/q70/oshibka.spec.ts. Блок «проверяющий» сам поднимает свой сервер на своей пустой базе
// (помощник e2e/lk/support/own-server.ts) с выдуманным секретом; без TEST_DATABASE_URL он пропускается, блок «без входа» идёт на общем сервере как раньше.
// Карточки берутся только из настоящей базы: выдуманные товары в базу не кладём — нет карточек, значит проверки ошибок нажатия/комментария помечены test.fixme.
import { createHmac } from "node:crypto";
import { expect, test, type Page } from "@playwright/test";
import { skipWithoutDb, startOwnServer, type OwnServer } from "../support/own-server";

const URL_CHECK = "/lab/mesh-check";
const WIDTHS = [375, 768, 1600, 1920] as const;
// Z4394: секрет проверяющего — ВЫДУМАННЫЙ, только для своего сервера блока «проверяющий» (его поднимает помощник own-server.ts на своей пустой базе; без TEST_DATABASE_URL блок пропускается).
const SECRET = "q70-oshibka-only-test-secret-0123456789abcdef";
let BASE = "";
let srv: OwnServer | null = null;
const COOKIE = { name: "mesh_review", value: SECRET ? createHmac("sha256", SECRET).update("mesh-review-ok").digest("hex") : "" };

async function noHorizontalScroll(page: Page): Promise<void> {
  const { sw, cw } = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
  expect(sw, `горизонтальная прокрутка: ширина содержимого ${sw} > окна ${cw}`).toBeLessThanOrEqual(cw);
}

/** Вошёл проверяющий: кука владельца и имя «кто проверяет» (без имени экран просит его ввести). */
async function asReviewer(page: Page, baseURL: string | undefined): Promise<void> {
  await page.context().addCookies([{ ...COOKIE, url: baseURL ?? "http://127.0.0.1:3000" }]);
  await page.addInitScript(() => localStorage.setItem("mesh-check-reviewer", "e2e-проверка"));
}

// ───── права: кто не видит ─────
test.describe("q70 oshibka · без входа", () => {
  for (const w of WIDTHS) {
    test(`без куки проверяющего: только форма «Код доступа», карточек нет; ${w}px без горизонтальной прокрутки, кадр`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width: w, height: 900 });
      await page.goto(URL_CHECK);
      await expect(page.getByRole("heading", { name: "Приёмка мешей — вход" })).toBeVisible();
      await expect(page.getByTestId("mesh-check-list")).toHaveCount(0);      // ни карточек, ни кнопок «Ок/Брак»
      await expect(page.getByRole("button", { name: /Ок|Брак/ })).toHaveCount(0);
      await noHorizontalScroll(page);
      await page.screenshot({ path: testInfo.outputPath(`vhod-${w}.png`), fullPage: true });
    });
  }

  test("доступность формы входа: у поля есть подпись, Tab доходит до кнопки, «Войти» закрыта, пока поле пустое", async ({ page }) => {
    await page.goto(URL_CHECK);
    const field = page.getByLabel("Код доступа");
    await expect(field).toBeVisible();
    await expect(field).toHaveAttribute("type", "password");
    const enter = page.getByRole("button", { name: "Войти" });
    await expect(enter).toBeDisabled();
    await field.focus();
    await expect(field).toBeFocused();
    await field.fill("x");
    await expect(enter).toBeEnabled();
    for (let i = 0; i < 4 && !(await enter.evaluate((el) => el === document.activeElement)); i++) await page.keyboard.press("Tab");      // до кнопки с клавиатуры — не больше трёх-четырёх Tab
    await expect(enter).toBeFocused();
  });

  test("неверный код: красная строка «Неверный код» или «Вход недоступен» (без секрета на сервере), страница остаётся закрытой", async ({ page }) => {
    await page.goto(URL_CHECK);
    await page.getByLabel("Код доступа").fill("неверный-код-e2e");
    await page.getByRole("button", { name: "Войти" }).click();
    await expect(page.getByText(/^(Неверный код|Вход недоступен)$/)).toBeVisible();
    await expect(page.getByTestId("mesh-check-list")).toHaveCount(0);
  });

  test("чужая кука (неверная подпись) не пускает", async ({ page, baseURL }) => {
    await page.context().addCookies([{ name: "mesh_review", value: "0".repeat(64), url: baseURL ?? "http://127.0.0.1:3000" }]);
    await page.goto(URL_CHECK);
    await expect(page.getByRole("heading", { name: "Приёмка мешей — вход" })).toBeVisible();
    await expect(page.getByTestId("mesh-check-list")).toHaveCount(0);
  });
});

// ───── права: кто видит, и состояние ошибки нажатия/комментария ─────
test.describe("q70 oshibka · проверяющий", () => {
  skipWithoutDb();
  test.describe.configure({ mode: "serial" });
  test.beforeAll(async () => {
    srv = await startOwnServer({ tag: "q70osh", env: { MESH_REVIEW_SECRET: SECRET } });   // секрет нужен серверу, иначе он не отличит проверяющего (fail-closed, lib/mesh-review/auth.ts)
    BASE = srv.baseURL;
  });
  test.afterAll(async () => {
    await srv?.stop();
  });
  test.beforeEach(async ({ page }) => {
    await asReviewer(page, BASE);
  });

  /** Страница с карточками или причина, почему их нет на этой базе. */
  async function openWithCards(page: Page): Promise<boolean> {
    const resp = await page.goto(BASE + URL_CHECK);
    if (!resp || resp.status() >= 500) return false;      // тестовая база не подключена — экран не открывается
    return (await page.getByTestId("mesh-check-list").count()) > 0 && (await page.getByTestId("mesh-check-list").locator("section").count()) > 0;
  }

  test("вошедший проверяющий не видит форму входа", async ({ page }) => {
    const resp = await page.goto(BASE + URL_CHECK);
    test.fixme(!resp || resp.status() >= 500, "экран не открывается без тестовой базы (sectionCounts читает Postgres) — нужна TEST_DATABASE_URL с настоящими mesh_audit_items");
    await expect(page.getByRole("heading", { name: "Приёмка мешей — вход" })).toHaveCount(0);
    await expect(page.getByLabel("Код доступа")).toHaveCount(0);
  });

  test("нажатие не дошло (сервер 500): красная строка с причиной, кнопки снова доступны, отметка не поставилась", async ({ page }) => {
    const ok = await openWithCards(page);
    test.fixme(!ok, "на тестовой базе нет настоящих карточек mesh_audit_items — выдуманные товары не кладём; проверить на базе с данными");
    await page.route("**/api/lab/mesh-audit/marks", (r) => r.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ error: "сбой сервера e2e" }) }));
    const card = page.getByTestId("mesh-check-list").locator("section").first();
    const bad = card.getByRole("button", { name: /Брак/ });
    await bad.click();
    await expect(card.getByText("сбой сервера e2e")).toBeVisible();
    await expect(bad).toBeEnabled();
    await expect(bad).toHaveAttribute("aria-pressed", "false");
    await expect(card.getByRole("button", { name: /Ок/ })).toHaveAttribute("aria-pressed", "false");
  });

  test("нет связи при нажатии: строка с причиной, повтор после восстановления снимает ошибку", async ({ page }) => {
    const ok = await openWithCards(page);
    test.fixme(!ok, "на тестовой базе нет настоящих карточек mesh_audit_items — выдуманные товары не кладём");
    await page.route("**/api/lab/mesh-audit/marks", (r) => r.abort("failed"));
    const card = page.getByTestId("mesh-check-list").locator("section").first();
    await card.getByRole("button", { name: /Ок/ }).click();
    await expect(card.locator("p.text-error-primary")).toBeVisible();
    await page.unroute("**/api/lab/mesh-audit/marks");
    await card.getByRole("button", { name: /Ок/ }).click();
    await expect(card.locator("p.text-error-primary")).toHaveCount(0);
  });

  test("вход истёк (401): «вход истёк, обновите страницу»", async ({ page }) => {
    const ok = await openWithCards(page);
    test.fixme(!ok, "на тестовой базе нет настоящих карточек mesh_audit_items — выдуманные товары не кладём");
    await page.route("**/api/lab/mesh-audit/marks", (r) => r.fulfill({ status: 401, contentType: "application/json", body: "{}" }));
    const card = page.getByTestId("mesh-check-list").locator("section").first();
    await card.getByRole("button", { name: /Брак/ }).click();
    await expect(card.getByText("вход истёк, обновите страницу")).toBeVisible();
  });

  test("комментарий не сохранился: подпись «не сохранилось, повторю» у поля", async ({ page }) => {
    const ok = await openWithCards(page);
    test.fixme(!ok, "на тестовой базе нет настоящих карточек mesh_audit_items — выдуманные товары не кладём");
    await page.route("**/api/lab/mesh-audit/notes", (r) => r.abort("failed"));
    const card = page.getByTestId("mesh-check-list").locator("section").first();
    const note = card.getByLabel("Комментарий к модели, необязательно");
    await note.fill("проверка сохранения e2e");
    await note.blur();
    await expect(card.getByText("не сохранилось, повторю")).toBeVisible({ timeout: 10_000 });
  });

  for (const w of WIDTHS) {
    test(`ошибка нажатия на ${w}px: строка видна, без горизонтальной прокрутки, кадр`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width: w, height: 900 });
      const ok = await openWithCards(page);
      test.fixme(!ok, "на тестовой базе нет настоящих карточек mesh_audit_items — выдуманные товары не кладём");
      await page.route("**/api/lab/mesh-audit/marks", (r) => r.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ error: "сбой сервера e2e" }) }));
      const card = page.getByTestId("mesh-check-list").locator("section").first();
      await card.getByRole("button", { name: /Брак/ }).click();
      await expect(card.getByText("сбой сервера e2e")).toBeVisible();
      await noHorizontalScroll(page);
      await page.screenshot({ path: testInfo.outputPath(`oshibka-${w}.png`), fullPage: false });
    });
  }

  test("доступность карточки: у кнопок «Ок/Брак» есть имя и группа «Оценка модели», у поля комментария — подпись", async ({ page }) => {
    const ok = await openWithCards(page);
    test.fixme(!ok, "на тестовой базе нет настоящих карточек mesh_audit_items — выдуманные товары не кладём");
    const card = page.getByTestId("mesh-check-list").locator("section").first();
    await expect(card.getByRole("group", { name: "Оценка модели" })).toBeVisible();
    await expect(card.getByRole("button", { name: /Ок/ })).toBeVisible();
    await expect(card.getByRole("button", { name: /Брак/ })).toBeVisible();
    await expect(card.getByLabel("Комментарий к модели, необязательно")).toBeVisible();
    await card.getByRole("button", { name: /Ок/ }).focus();
    await expect(card.getByRole("button", { name: /Ок/ })).toBeFocused();
  });
});
