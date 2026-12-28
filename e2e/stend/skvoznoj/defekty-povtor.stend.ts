import { test, expect, type Page } from "@playwright/test";
import { API, has, kompaniya, obs, read, snap, vojtiAdminom } from "./lib";
import { vojtiAdminomP1, zadaniya, zapros } from "./lib-agent";

// Повтор исправленных дефектов Z177 на стенде с общей базой (`defekty.md`): DEF-2812-001 (P0), -002 (P0), -004 (P2), -007 (P2). Каждый — на ПК и (экраны) на 375.
// Для 001 и 002 нужно готовое задание API (`zadanie-api.txt` — шаг E09) и ключ `klyuch.txt`; без них шаг пропущен с пометкой в `obs.txt` (не «ок»).

const auth = () => ({ Authorization: `Bearer ${read("klyuch.txt")}` });

test.describe("DEF-2812-001 · tourUrl принадлежит стенду (P0)", () => {
  test("E21 tourUrl и ссылки ответа ведут на адрес стенда", async ({ request, baseURL }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "запросы без браузера — один раз");
    test.skip(!has("zadanie-api.txt") || !has("klyuch.txt"), "нет готового задания API (E09) и ключа");
    const id = read("zadanie-api.txt");
    const r = await zapros<{ status?: string; tourUrl?: string; furniture?: unknown }>(request, testInfo, "DEF-001", "GET", `${API}/plans/${id}`, { headers: auth() });
    expect(r.status).toBe(200);
    expect(r.json.tourUrl, "у готового задания есть адрес тура").toBeTruthy();
    expect(new URL(r.json.tourUrl!).origin, "DEF-2812-001: адрес тура — стенд, не rem-lab.online").toBe(new URL(baseURL!).origin);
    expect(JSON.stringify(r.json), "ни одного адреса основного сайта в ответе").not.toMatch(/rem-lab\.online|remont-lab\.online/);
    obs(testInfo, "DEF-001", `tourUrl origin = ${new URL(r.json.tourUrl!).origin}; furniture=${JSON.stringify(r.json.furniture)}`);
  });
});

test.describe("DEF-2812-002 · продление с чужим телом не списывает (P0)", () => {
  test("extend {\"foo\":1} → 400 bad_body, баланс не изменился", async ({ request }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "запросы без браузера — один раз");
    test.skip(!has("zadanie-api.txt") || !has("klyuch.txt"), "нет готового задания API (E09) и ключа");
    const id = read("zadanie-api.txt");
    const lim = () => zapros<{ remaining?: number; reserved?: number }>(request, testInfo, "DEF-002-limit", "GET", `${API}/limit`, { headers: auth() });
    const do_ = await lim();
    const r = await zapros<{ error?: string }>(request, testInfo, "DEF-002", "POST", `${API}/plans/${id}/extend`, { headers: { ...auth(), "content-type": "application/json" }, data: { foo: 1 } });
    const posle = await lim();
    obs(testInfo, "DEF-002", `HTTP ${r.status} ${r.json.error ?? ""}; остаток ${do_.json.remaining} → ${posle.json.remaining}`);
    expect(r.status, "тело без expiresAt — отказ").toBe(400);
    expect(r.json.error).toBe("bad_body");
    expect(posle.json.remaining, "ничего не списано").toBe(do_.json.remaining);
    expect(posle.json.reserved).toBe(do_.json.reserved);
  });
});

async function obolochka(page: Page, put: string): Promise<{ nav: number; sdvig: number; status: number }> {
  const r = await page.goto(put, { waitUntil: "networkidle" });
  const nav = await page.getByRole("navigation").count();
  const main = page.getByRole("main").first();
  const sdvig = (await main.count()) ? Math.round((await main.boundingBox())?.x ?? 0) : -1;
  return { nav, sdvig, status: r?.status() ?? 0 };
}

test.describe("DEF-2812-004 · «Счета» и «Начисления» внутри оболочки «Админа» (P2)", () => {
  test("A07/D12 боковое меню и отступ — как у «Партнёров»", async ({ context, page, baseURL, request }, testInfo) => {
    await vojtiAdminom(context, baseURL!);
    const eta = await obolochka(page, "/admin/partners");
    await snap(page, testInfo, "DEF-004-partnery");
    const spisok = await zapros<{ partners?: { id: string; name: string }[] }>(request, testInfo, "DEF-004", "GET", "/api/admin/partners");
    const id = spisok.json.partners?.find((p) => p.name === kompaniya().name)?.id;
    expect(id, "тестовая компания P1 в списке").toBeTruthy();
    for (const [imya, put] of [["scheta", "/admin/scheta"], ["nachisleniya", `/admin/partners/${id}`]] as const) {
      const o = await obolochka(page, put);
      await snap(page, testInfo, `DEF-004-${imya}`);
      expect(o.status, put).toBe(200);
      expect(o.nav, `${put}: то же число навигаций, что у «Партнёров»`).toBe(eta.nav);
      expect(o.sdvig, `${put}: содержимое не прижато к левому краю`).toBe(eta.sdvig);
    }
  });
});

test.describe("DEF-2812-007 · «Задания» без обрезанных кнопок и без горизонтальной прокрутки (P2)", () => {
  test("кнопки действий видны целиком, страница не шире экрана", async ({ page }, testInfo) => {
    await vojtiAdminomP1(page);
    const v = await zadaniya(page.request, testInfo, "DEF-007");
    await page.goto("/lk/zadaniya", { waitUntil: "networkidle" });
    await snap(page, testInfo, "DEF-007-zadaniya");
    const sh = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth, inner: window.innerWidth }));
    expect(sh.scroll, `DEF-007: scrollWidth ${sh.scroll} при окне ${sh.inner}`).toBeLessThanOrEqual(sh.client);
    const knopki = page.getByRole("button", { name: /^(Чертёж|Изменить|Продлить|Снять)/ });
    const n = await knopki.count();
    if (v.items.some((x) => x.status === "done")) {
      expect(n, "у готового задания есть кнопки действий").toBeGreaterThan(0);
      for (let i = 0; i < n; i++) {
        const b = await knopki.nth(i).boundingBox();
        if (!b) continue;
        expect(b.x + b.width, `кнопка ${i + 1}: правый край в окне`).toBeLessThanOrEqual(sh.inner + 1);
      }
    } else obs(testInfo, "DEF-007", "готовых заданий у P1 нет — кнопки не проверены (только отсутствие прокрутки)");
  });
});
