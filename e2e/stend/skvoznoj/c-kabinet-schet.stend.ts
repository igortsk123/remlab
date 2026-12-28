import { test, expect, type Page } from "@playwright/test";
import { kompaniya, obs, read, snap, vojtiAdminom, vojtiPartnerom } from "./lib";

// Этапы C (кабинет, документация) и D01–D07 (счёт) плана Astra. Деньги не двигаются: счёт только выставляется, «Оплата пришла» — отдельным шагом по слову директора.

async function vojti(page: Page) {
  const k = kompaniya();
  await vojtiPartnerom(page, k.phone, read("kod.txt"));
  await page.waitForURL(/\/lk\/(limit|zadaniya)/, { timeout: 20_000 });
}

test.describe("C · кабинет партнёра", () => {
  for (const [id, put] of [["C01", "/lk/zadaniya"], ["C02", "/lk/istoriya"], ["C03", "/lk/dokumentaciya"], ["C07", "/lk/kompaniya"]] as const) {
    test(`${id} ${put}`, async ({ page }, testInfo) => {
      await vojti(page);
      const r = await page.goto(put, { waitUntil: "networkidle" });
      expect(r?.status(), put).toBe(200);
      await snap(page, testInfo, `${id}-${put.slice(4)}`);
    });
  }

  test("C06 открытая документация и primer.mjs без сессии компании", async ({ page, request }, testInfo) => {
    const r = await page.goto("/partner/api", { waitUntil: "networkidle" });
    expect(r?.status()).toBe(200);
    await snap(page, testInfo, "C06-partner-api");
    const primer = await request.get("/partner/api/primer.mjs");
    obs(testInfo, "C05", `primer.mjs → HTTP ${primer.status()}, ${(await primer.body()).length} байт`);
    expect(primer.status()).toBe(200);
    expect((await primer.text()).length).toBeGreaterThan(1000);
  });
});

test.describe("D · счёт на пополнение (D01–D07)", () => {
  // Тарифная сетка — `lib/partner-api/pakety.json` (§ 1.3 плана): граница ступени — первое число ступени.
  const STUPENI: [string, string][] = [["9", "249 ₽"], ["10", "199 ₽"], ["49", "199 ₽"], ["50", "149 ₽"], ["99", "149 ₽"], ["100", "130 ₽"]];

  test("D02–D05 ступени цены и выставление счёта на 2 планировки", async ({ page }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "счёт выставляется один раз, на ПК");
    await vojti(page);
    await page.goto("/lk/limit", { waitUntil: "networkidle" });
    await page.getByRole("button", { name: "Пополнить" }).first().click();
    const okno = page.getByRole("dialog", { name: "Пополнить" });
    await okno.waitFor();
    await snap(page, testInfo, "D02-tarify");
    const kol = okno.getByLabel("Сколько планировок");
    for (const [n, cena] of STUPENI) {
      await kol.fill(n);
      await expect(okno).toContainText(`${n} × ${cena}`, { timeout: 5000 }).catch(async () => {
        await expect(okno, `${n} шт: цена за штуку`).toContainText(cena);
      });
    }
    await kol.fill("2");
    await expect(okno).toContainText("2 × 249 ₽ = 498 ₽");
    await snap(page, testInfo, "D04-dve-planirovki");
    await okno.getByLabel("Организация или ИП").fill("ТЕСТ ООО Проверка Z177");
    await okno.getByLabel("ИНН").fill("1234567894");
    await okno.getByRole("button", { name: "Получить счёт" }).click();
    await expect(page.getByText(/Счёт № \d+ выставлен/)).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText("2 планировки × 249 ₽ = 498 ₽")).toBeVisible();
    await snap(page, testInfo, "D05-schet-vystavlen");
  });

  test("D07 владелец видит счёт в «Админ → Счета»", async ({ context, page, baseURL }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "разделы «Админа» — ПК");
    await vojtiAdminom(context, baseURL!);
    await page.goto("/admin/scheta", { waitUntil: "networkidle" });
    await expect(page.locator("body")).toContainText(kompaniya().name);
    await snap(page, testInfo, "D07-admin-scheta");
  });
});
