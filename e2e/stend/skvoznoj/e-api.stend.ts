import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test, expect } from "@playwright/test";
import { API, has, kompaniya, obs, read, save600, snap, vojtiPartnerom, zanyatBudzhet, OUT, PLATNOE } from "./lib";

// Этап E плана Astra: ключ API и вызовы без расхода (E01–E05, 401), затем платные E09–E22 — ТОЛЬКО при STEND_PLATNOE=1 и в пределах бюджета (`zanyatBudzhet`).
// Ключ — в файле 600, в кадре замазан, в журнал и ответы не попадает.

test.describe.configure({ mode: "serial" });
const auth = () => ({ Authorization: `Bearer ${read("klyuch.txt")}` });

test.describe("E · API партнёра без расхода", () => {
  test("E01–E02 ключ создаётся кнопкой и показывается один раз", async ({ page }, testInfo) => {
    test.skip(testInfo.project.name !== "pk" || has("klyuch.txt"), "ключ заводится один раз, на ПК");
    const k = kompaniya();
    await vojtiPartnerom(page, k.phone, read("kod.txt"));
    await page.waitForURL(/\/lk\/(limit|zadaniya)/);
    await page.goto("/lk/klyuchi", { waitUntil: "networkidle" });
    await page.getByRole("button", { name: "Создать ключ" }).first().click();
    const nk = page.getByRole("dialog", { name: "Новый ключ" });
    await nk.getByLabel("Название").fill("сайт проверка");
    await nk.getByRole("button", { name: "Создать ключ" }).click();
    const gotov = page.getByRole("dialog", { name: "Ключ создан" });
    await gotov.waitFor();
    const klyuch = ((await gotov.locator('[aria-label="Ключ"]').innerText()) ?? "").trim();
    expect(klyuch).toMatch(/^rl_(test|live)_/);
    save600("klyuch.txt", klyuch);
    await snap(page, testInfo, "E01-klyuch-sozdan", ['[aria-label="Ключ"]']);
    await gotov.getByRole("button", { name: "Готово" }).click();
    await page.reload({ waitUntil: "networkidle" });
    await expect(page.locator("body")).not.toContainText(klyuch);                       // E02: полного ключа больше нет на экране
    await snap(page, testInfo, "E02-spisok");
  });

  test("запрос без ключа и с чужим ключом — 401", async ({ request }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "запросы без браузера — один раз");
    const bez = await request.get(`${API}/limit`);
    const chuzhoj = await request.get(`${API}/limit`, { headers: { Authorization: "Bearer rl_test_000000000000000000000000000000000000" } });
    obs(testInfo, "E00", `без ключа ${bez.status()}, чужой ключ ${chuzhoj.status()}`);
    expect([bez.status(), chuzhoj.status()]).toEqual([401, 401]);
  });

  test("E03–E05 /limit и пробы связи ничего не списывают", async ({ request }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "запросы без браузера — один раз");
    const pered = await (await request.get(`${API}/limit`, { headers: auth() })).json();
    const get = await request.get(`${API}/proba?mb=1`, { headers: auth() });
    const body = await get.body();
    expect(body.length).toBe(1024 * 1024);
    expect(get.headers()["x-proba-sha256"]).toBe(createHash("sha256").update(body).digest("hex"));
    const post = await request.post(`${API}/proba`, { headers: { ...auth(), "content-type": "application/octet-stream" }, data: body });
    const otvet = await post.json();
    expect(otvet.bytes).toBe(body.length);
    expect(otvet.sha256).toBe(createHash("sha256").update(body).digest("hex"));
    const posle = await (await request.get(`${API}/limit`, { headers: auth() })).json();
    expect(posle.remaining, "пробы расхода не дают").toBe(pered.remaining);
    obs(testInfo, "E03–E05", `остаток ${pered.remaining} → ${posle.remaining}, резерв ${posle.reserved}`);
  });
});

test.describe("E · API партнёра — платная часть (E09–E22)", () => {
  test.skip(!PLATNOE, "платное: только при STEND_PLATNOE=1");

  test("E09–E10 отправка планировки и безопасный повтор", async ({ request }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "платный шаг — один раз, на ПК");
    zanyatBudzhet(testInfo, "api");
    const faj = readFileSync(join(OUT, "files/plan.jpg"));
    const otpravit = () => request.post(`${API}/plans`, { headers: auth(), multipart: { externalRef: `z177-${testInfo.workerIndex}-api-01`, file: { name: "plan.jpg", mimeType: "image/jpeg", buffer: faj } } });
    const pervyj = await otpravit();
    expect(pervyj.status()).toBe(201);
    const { id } = await pervyj.json();
    save600("zadanie-api.txt", id);
    const povtor = await otpravit();
    expect(povtor.status(), "E10 повтор").toBe(200);
    expect((await povtor.json()).id).toBe(id);
    const lim = await (await request.get(`${API}/limit`, { headers: auth() })).json();
    expect(lim.reserved, "один резерв на одно задание").toBe(1);
  });

  test("E16, E21 готовность и адрес тура принадлежат стенду", async ({ request, baseURL }, testInfo) => {
    test.skip(testInfo.project.name !== "pk" || !has("zadanie-api.txt"), "нужно задание E09");
    const id = read("zadanie-api.txt");
    const r = await request.get(`${API}/plans/${id}`, { headers: auth() });
    const j = await r.json();
    obs(testInfo, "E16", `status=${j.status} furniture=${j.furniture}`);
    if (j.tourUrl) expect(new URL(j.tourUrl).origin, "tourUrl не должен вести на основной сайт (DEF-2812-001)").toBe(new URL(baseURL!).origin);
  });
});
