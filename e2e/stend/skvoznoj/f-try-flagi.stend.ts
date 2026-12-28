import { test, expect } from "@playwright/test";
import { API, has, obs, read, snap } from "./lib";
import { REZHIM, fajlPlana, flagi, novoeOkno, ostatok, vojtiAdminomP1, vremya, zadaniya, zapros, zhdat } from "./lib-agent";

// Решение директора № 2, п. 1 + дополнение 16:08: ДВА независимых переключателя.
//   TRY_LOGIN=1  — вход на /try (`tryLoginOn()`); PARTNER_API=1 — ручки `/api/partner/v1/**` (`partnerRoutesOn()`);
//   лейны воркера, claim и расчёт резерва включены, когда открыт ЛЮБОЙ из двух (`partnerApiOn()` = PARTNER_API или TRY_LOGIN).
// Тест не может прочитать флаги стенда (окружение службы закрыто) — какое сочетание сейчас, говорит запуск: STEND_PARTNER_API=0|1 и STEND_TRY_LOGIN=0|1.
// Четыре прогона (директор переключает `stend.env` + `stend.sh obnovit app`), по одному на сочетание; в каждом — HTTP-коды и кадры ПК и 375.
// Лейн и расчёт (тест «партнёрское задание доходит до конца») платит распознаванием — идёт только на записях воркера (STEND_REZHIM=zapis).

const f = flagi();
test.skip(() => !f.zadano, "не заданы STEND_PARTNER_API и STEND_TRY_LOGIN (какое сочетание флагов сейчас на стенде)");

const imya = `PARTNER_API=${f.partnerApi ? 1 : 0} TRY_LOGIN=${f.tryLogin ? 1 : 0}`;

test.describe(`4 сочетания флагов · сейчас: ${imya}`, () => {
  test.describe.configure({ mode: "serial" });

  test("ручки /api/partner/v1 — только при PARTNER_API", async ({ request }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "запросы без браузера — один раз");
    const bez = await zapros(request, testInfo, "flagi-v1-bez-klyucha", "GET", `${API}/limit`);
    expect(bez.status, `${imya}: /limit без ключа`).toBe(f.partnerApi ? 401 : 404);
    const chuzhoj = await zapros(request, testInfo, "flagi-v1-chuzhoj", "GET", `${API}/limit`, { headers: { Authorization: "Bearer rl_test_000000000000000000000000000000000000" } });
    expect(chuzhoj.status, `${imya}: /limit с чужим ключом`).toBe(f.partnerApi ? 401 : 404);
    const plans = await zapros(request, testInfo, "flagi-v1-plans", "POST", `${API}/plans`, { headers: { Authorization: "Bearer rl_test_000000000000000000000000000000000000" } });
    expect([f.partnerApi ? 401 : 404, 415, 400]).toContain(plans.status);
    obs(testInfo, "flagi-v1", `${imya}: без ключа ${bez.status}, чужой ключ ${chuzhoj.status}, POST /plans ${plans.status}`);
    if (has("klyuch.txt") && f.partnerApi) {
      const sKlyuchom = await zapros(request, testInfo, "flagi-v1-klyuch", "GET", `${API}/limit`, { headers: { Authorization: `Bearer ${read("klyuch.txt")}` } });
      expect(sKlyuchom.status, "настоящий ключ при PARTNER_API=1 работает").toBe(200);
    }
    if (has("klyuch.txt") && !f.partnerApi) {
      const o = await zapros(request, testInfo, "flagi-v1-klyuch-0", "GET", `${API}/limit`, { headers: { Authorization: `Bearer ${read("klyuch.txt")}` } });
      expect(o.status, "при PARTNER_API=0 даже настоящий ключ — 404, расхода нет").toBe(404);
    }
  });

  test("страница /try: вход только при TRY_LOGIN", async ({ page }, testInfo) => {
    const r = await page.goto("/try", { waitUntil: "networkidle" });
    expect(r?.status()).toBe(200);
    if (f.tryLogin) {
      await expect(page.getByTestId("try-login-required"), `${imya}: анонимному — «Войдите»`).toBeVisible();
      await expect(page.locator('input[type="file"]')).toHaveCount(0);
    } else {
      await expect(page.getByTestId("try-login-required"), `${imya}: анонимный /try как раньше`).toHaveCount(0);
      await expect(page.locator('input[type="file"]')).toHaveCount(1);
    }
    await snap(page, testInfo, `flagi-${f.partnerApi ? 1 : 0}${f.tryLogin ? 1 : 0}-try`);
  });

  test("POST /api/trial без сессии: при TRY_LOGIN — 401 login_required, иначе прежний путь", async ({ request, baseURL }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "запросы без браузера — один раз");
    const r = await zapros<{ error?: string }>(request, testInfo, "flagi-post-trial", "POST", "/api/trial", { multipart: { consent: "yes" }, headers: { origin: baseURL! } });
    if (f.tryLogin) {
      expect(r.status).toBe(401);
      expect(r.json.error).toBe("login_required");
    } else {
      expect(r.json.error, "без TRY_LOGIN вход не требуется").not.toBe("login_required");
      expect([401, 404], "и ручка не пропала").not.toContain(r.status);
    }
  });

  test("лейн и claim: партнёрское задание доходит до конца при любом открытом входе (на записях)", async ({ browser, page }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
    test.skip(REZHIM !== "zapis", "платное: лейн проверяется только на записях воркера (STEND_REZHIM=zapis)");
    test.skip(!f.partnerApi && !f.tryLogin, "оба флага выключены: партнёрской обвязки нет — заданий партнёров не бывает");
    await vojtiAdminomP1(page);
    const do_ = await ostatok(page.request, testInfo, "flagi-lane-do");
    let id: string;
    if (f.tryLogin) {                                                                              // канал try: сессия кабинета
      const r = await zapros<{ id?: string }>(page.request, testInfo, "flagi-lane-try", "POST", "/api/trial", { multipart: { consent: "yes", clientRef: `fl-${Date.now()}`, file: fajlPlana("F1") } });
      expect([201, 200]).toContain(r.status);
      id = r.json.id!;
    } else {                                                                                       // только PARTNER_API: канал api, ключ компании
      const o = await novoeOkno(browser, testInfo);
      const a = await zapros<{ id?: string }>(o.request, testInfo, "flagi-lane-api", "POST", `${API}/plans`, { headers: { Authorization: `Bearer ${read("klyuch.txt")}` }, multipart: { externalRef: `fl-${Date.now()}`, file: fajlPlana("F1") } });
      expect(a.status).toBe(201);
      id = a.json.id!;
      await o.close();
    }
    expect(id, "номер задания").toBeTruthy();
    expect(await ostatok(page.request, testInfo, "flagi-lane-rezerv"), "резерв посчитан").toBe(do_ - 1);
    const sek = await zhdat(async () => {                                                          // claim: задание не застряло в «В очереди» без воркера нужной линии
      const z = (await zadaniya(page.request, testInfo, "flagi-lane-opros")).items.find((x) => x.id === id);
      return !!z && !["queued"].includes(z.status);
    }, { sekund: 600, shag: 5 });
    obs(testInfo, "flagi-lane", `${vremya()} · ${imya}: воркер взял задание через ${sek} с`);
    const konec = await zhdat(async () => ["done", "failed"].includes((await zadaniya(page.request, testInfo, "flagi-lane-konec")).items.find((x) => x.id === id)?.status ?? ""), { sekund: 900, shag: 5 });
    obs(testInfo, "flagi-lane", `${imya}: до конца ${konec} с, остаток после ${await ostatok(page.request, testInfo, "flagi-lane-posle")} (был ${do_})`);
    expect(await ostatok(page.request, testInfo, "flagi-lane-posle2"), "расчёт: единица потрачена (done) или возвращена (failed), резерв не завис").toBeGreaterThanOrEqual(do_ - 1);
    await page.goto("/lk/zadaniya", { waitUntil: "networkidle" });
    await snap(page, testInfo, `flagi-${f.partnerApi ? 1 : 0}${f.tryLogin ? 1 : 0}-zadanie`);
  });
});
