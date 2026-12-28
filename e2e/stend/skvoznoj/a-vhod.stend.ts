import { test, expect } from "@playwright/test";
import { obs, snap, vojtiAdminom } from "./lib";

// Этап A плана Astra: стенд, вход владельца, меню «Админа». Платного нет.

test.describe("A · стенд и вход владельца", () => {
  test("A02 без куки стенда — закрыто, с кукой — открыто", async ({ browser, page, baseURL }, testInfo) => {
    const bez = await browser.newContext({ ignoreHTTPSErrors: true, storageState: { cookies: [], origins: [] } });
    const r = await bez.request.get(`${baseURL}/try`);
    obs(testInfo, "A02", `без куки: HTTP ${r.status()}`);
    expect(r.status(), "без куки стенда").toBe(403);
    await bez.close();
    const ok = await page.goto("/try", { waitUntil: "networkidle" });
    expect(ok?.status()).toBeLessThan(400);
    await snap(page, testInfo, "A02-start");
  });

  test("A05 /admin/vhod — форма входа без сессии", async ({ page }, testInfo) => {
    const r = await page.goto("/admin/vhod", { waitUntil: "networkidle" });
    expect(r?.status()).toBe(200);
    expect(new URL(page.url()).pathname).toBe("/admin/vhod");
    await snap(page, testInfo, "A05-admin-vhod");
  });

  test("A06–A08 владелец входит и открывает все разделы меню", async ({ context, page, baseURL }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "разделы «Админа» — ПК");
    await vojtiAdminom(context, baseURL!);
    for (const [id, put] of [["A06", "/admin/partners"], ["A07", "/admin/scheta"], ["A08a", "/admin/uploads"], ["A08b", "/admin/journal"]] as const) {
      const r = await page.goto(put, { waitUntil: "networkidle" });
      obs(testInfo, id, `${put} → HTTP ${r?.status()}`);
      expect(r?.status(), put).toBe(200);
      await snap(page, testInfo, `${id}-${put.slice(7)}`);
    }
  });
});
