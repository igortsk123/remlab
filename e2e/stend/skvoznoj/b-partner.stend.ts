import { test, expect } from "@playwright/test";
import { has, kompaniya, metkaProgona, obs, read, save600, snap, sohranitKompaniyu, vojtiAdminom, vojtiPartnerom } from "./lib";

// Этап B плана Astra: партнёр создаётся КНОПКАМИ «Админа», постоянный код выдаётся без Телеграма, вход, выход, перевыпуск.
// Создание — на ПК (проект pk); на 375 те же экраны партнёра снимаются по сохранённым данным. Код — только в файле 600, в кадрах замазан.

test.describe.configure({ mode: "serial" });

test.describe("B · партнёр и постоянный вход", () => {
  test("B01–B07 владелец добавляет партнёра и выдаёт постоянный код", async ({ context, page, baseURL }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "создание данных — один раз, на ПК");
    test.skip(has("kompaniya.json") && process.env.STEND_NOVYJ_PARTNER !== "1", "партнёр уже создан в этом прогоне");
    const { hm, phone } = metkaProgona();
    const name = `Проверка Z177 ${hm}`;
    await vojtiAdminom(context, baseURL!);
    await page.goto("/admin/partners", { waitUntil: "networkidle" });
    await page.getByRole("button", { name: "Добавить партнёра" }).first().click();
    const okno = page.getByRole("dialog", { name: "Добавить партнёра" });
    await okno.waitFor();
    await snap(page, testInfo, "B01-pustaya-forma");
    await okno.getByRole("button", { name: "Добавить партнёра" }).click();             // B02: пустая форма не сохраняется
    await expect(okno).toBeVisible();
    await expect(okno).toContainText("Введите название");
    await snap(page, testInfo, "B02-validaciya");
    await okno.getByLabel("Название партнёра").fill(name);
    await okno.getByLabel("Телефон для входа в кабинет").fill(phone);
    await okno.getByLabel("Почта партнёра").fill(`z177-${hm}@example.ru`);
    await okno.getByLabel("Размер пакета, планировок").fill("10");
    await snap(page, testInfo, "B03-zapolneno");
    await okno.getByRole("button", { name: "Добавить партнёра" }).click();
    await expect(page.getByText(`Партнёр добавлен: ${name}`)).toBeVisible();
    await snap(page, testInfo, "B04-partner-dobavlen");
    sohranitKompaniyu({ name, phone });
    await page.reload({ waitUntil: "networkidle" });                                     // B05
    await page.getByPlaceholder("Название партнёра").first().fill(name);
    await expect(page.getByRole("row", { name: new RegExp(name) })).toHaveCount(1);
    await page.getByRole("row", { name: new RegExp(name) }).getByRole("button").last().click();
    await page.getByRole("menuitem", { name: "Вход в кабинет" }).click();                // B06
    const vhodOkno = page.getByRole("dialog", { name: "Вход в кабинет" });
    await vhodOkno.waitFor();
    await snap(page, testInfo, "B06-nastrojki-vhoda");
    await vhodOkno.getByRole("button", { name: "Выдать код" }).click();       // B07
    const kod = vhodOkno.locator('[aria-label^="Код "]');
    await kod.waitFor();
    save600("kod.txt", ((await kod.getAttribute("aria-label")) ?? "").replace(/\D/g, ""));
    expect(read("kod.txt")).toMatch(/^\d{6}$/);
    await snap(page, testInfo, "B07-kod-vydan", ['[aria-label^="Код "]']);
    await vhodOkno.getByRole("button", { name: "Готово" }).click();
    obs(testInfo, "B07", "постоянный код выдан, шесть цифр, в файле 600");
  });

  test("B09–B11 партнёр входит постоянным кодом без Телеграма", async ({ page }, testInfo) => {
    const k = kompaniya();
    await vojtiPartnerom(page, k.phone, read("kod.txt"));
    await page.waitForURL(/\/lk\/(limit|zadaniya)/, { timeout: 20_000 });
    await snap(page, testInfo, "B10-pervyj-vhod");
    await page.goto("/lk/limit", { waitUntil: "networkidle" });
    await expect(page.getByText("осталось из 10")).toBeVisible();
    await snap(page, testInfo, "B11-limit");
  });

  test("B12 выход и повторный вход", async ({ page }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "выход — один раз, на ПК");
    const k = kompaniya();
    await vojtiPartnerom(page, k.phone, read("kod.txt"));
    await page.waitForURL(/\/lk\/(limit|zadaniya)/);
    await page.getByRole("button", { name: "Выйти" }).first().click();
    await page.waitForURL(/\/lk\/vhod/);
    await page.goto("/lk/limit", { waitUntil: "networkidle" });
    expect(new URL(page.url()).pathname, "без сессии кабинет закрыт").toBe("/lk/vhod");
    await vojtiPartnerom(page, k.phone, read("kod.txt"));
    await page.waitForURL(/\/lk\/(limit|zadaniya)/);
    await snap(page, testInfo, "B12-povtornyj-vhod");
  });
});
