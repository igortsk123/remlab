import { test, expect } from "@playwright/test";
import { kompaniya, obs, snap, vojtiAdminom } from "./lib";
import { LYUDI, flagi, imeetKod, naitiSotrudnika, novoeOkno, ostatok, spisokSotrudnikov, vojtiAdminomP1, vojtiSotrudnikom, zapros } from "./lib-agent";
import { dobavitSotrudnika, smenitSostoyanie, vydatKodSotrudniku } from "./sotrudniki-ui";

// Этап C плана Astra, шаги C08–C16 (роль агента и бухгалтера) + решения директора № 2 п. 8 (остановленный сотрудник — ничего). Нужно: код зон А и Б на стенде и миграция 095.
// Создание — на ПК (проект pk); кадры меню и экранов агента — и на 375. Коды сотрудников выдаёт ВЛАДЕЛЕЦ в «Админ» (решение 28.12), хранятся только в файлах 600.

test.describe.configure({ mode: "serial" });
test.skip(() => !flagi().tryLogin && !flagi().partnerApi && flagi().zadano, "оба флага выключены — роль агента не нужна");

test.describe("C08–C16 · сотрудники: бухгалтер и агенты", () => {
  test("C08, C12, C13 администратор P1 добавляет Б1, А1, А2, А3", async ({ page }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "создание данных — один раз, на ПК");
    await vojtiAdminomP1(page);
    for (const kto of ["b1", "a1", "a2", "a3"] as const) await dobavitSotrudnika(page, testInfo, kto);
    await page.goto("/lk/kompaniya", { waitUntil: "networkidle" });
    await snap(page, testInfo, "C12-spisok-sotrudnikov");
    const spisok = await spisokSotrudnikov(page.request, testInfo, "C12");
    for (const kto of ["b1", "a1", "a2", "a3"] as const) {
      const s = naitiSotrudnika(spisok, kto);
      expect(s, `${kto} добавлен`).toBeTruthy();
      expect(s!.role, `роль ${kto}`).toBe(LYUDI[kto].rol);
      expect(s!.active, `${kto} действует`).toBe(true);
      if (LYUDI[kto].rol === "agent") expect([s!.canTry, s!.canApi], `права ${kto}: /try и API`).toEqual([LYUDI[kto].canTry, LYUDI[kto].canApi]);  // C13: права различаются
    }
  });

  test("C08–C16 владелец выдаёт сотрудникам постоянные коды", async ({ context, page, baseURL }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "выдача — один раз, на ПК");
    await vojtiAdminom(context, baseURL!);
    for (const kto of ["b1", "a1", "a2", "a3"] as const) if (!imeetKod(kto) || process.env.STEND_NOVYE_KODY === "1") await vydatKodSotrudniku(page, testInfo, kto);
    obs(testInfo, "C-kody", "коды Б1, А1, А2, А3 выданы владельцем (значения — только в файлах 600)");
  });

  test("C09–C11 бухгалтер: финансы видит, управлять и тратить нельзя", async ({ page }, testInfo) => {
    await vojtiSotrudnikom(page, "b1");
    await page.waitForURL((u) => !u.pathname.startsWith("/lk/vhod"), { timeout: 20_000 });
    await snap(page, testInfo, "C09-kabinet-buhgaltera");
    const me = await zapros<{ role?: string; perms?: string[] }>(page.request, testInfo, "C09", "GET", "/api/lk/me");
    expect(me.status).toBe(200);
    expect(me.json.role, "собственный сотрудник, не администратор").toBe("accountant");
    expect(me.json.perms, "видит деньги").toContain("finance.view");
    for (const net of ["staff.manage", "keys.company", "plans.create.try", "plans.extend", "plans.revoke"]) expect(me.json.perms, `нет права ${net}`).not.toContain(net);
    await snap(page, testInfo, "C10-menyu-buhgaltera");
    const k = await zapros(page.request, testInfo, "C10", "GET", "/api/lk/keys");
    expect(k.status, "ключи компании бухгалтеру закрыты").toBe(403);
    const do_ = await ostatok(page.request, testInfo, "C11-do");
    const zagruzka = await zapros(page.request, testInfo, "C11", "POST", "/api/lk/plans", { multipart: { x: "1" } });   // право проверяется до чтения файла и до резерва
    expect([403], "платная загрузка бухгалтеру запрещена").toContain(zagruzka.status);
    expect(await ostatok(page.request, testInfo, "C11-posle"), "баланс не изменился").toBe(do_);
    obs(testInfo, "C09–C11", `остаток ${do_} до и после попытки загрузки`);
  });

  test("C14 агент А1 входит и попадает на рабочий экран /try", async ({ page }, testInfo) => {
    await vojtiSotrudnikom(page, "a1");
    await page.waitForURL((u) => !u.pathname.startsWith("/lk/vhod"), { timeout: 20_000 });
    const me = await zapros<{ role?: string; canTry?: boolean; canApi?: boolean; home?: string; perms?: string[] }>(page.request, testInfo, "C14", "GET", "/api/lk/me");
    expect(me.json.role).toBe("agent");
    expect([me.json.canTry, me.json.canApi]).toEqual([true, true]);
    expect(me.json.home, "дом агента — /try").toBe("/try");
    expect(me.json.perms, "агент создаёт планировки").toContain("plans.create.try");
    await snap(page, testInfo, "C14-kabinet-agenta");
    if (flagi().tryLogin) {
      await page.goto("/try", { waitUntil: "networkidle" });
      await expect(page.locator('input[type="file"]')).toHaveCount(1);
      await snap(page, testInfo, "C14-try-agenta");
    }
  });

  test("C15 агент А2: нет денег, ключей и документации API", async ({ page }, testInfo) => {
    await vojtiSotrudnikom(page, "a2");
    await page.waitForURL((u) => !u.pathname.startsWith("/lk/vhod"), { timeout: 20_000 });
    const me = await zapros<{ canApi?: boolean; perms?: string[] }>(page.request, testInfo, "C15", "GET", "/api/lk/me");
    expect(me.json.canApi, "у А2 нет API").toBe(false);
    for (const net of ["finance.view", "finance.invoice", "keys.company", "staff.manage", "docs.view", "plans.view.all"]) expect(me.json.perms, `у агента нет права ${net}`).not.toContain(net);
    expect(me.json.perms, "но «можно ли создавать» видит").toContain("balance.can_generate");
    for (const [id, put] of [["C15-limit", "/api/lk/limit"], ["C15-istoriya", "/api/lk/istoriya"], ["C15-keys", "/api/lk/keys"]] as const) {
      const r = await zapros(page.request, testInfo, id, "GET", put);
      expect([401, 403], `${put}: числа остатка и история агенту не отдаются`).toContain(r.status);
    }
    await page.goto("/lk/dokumentaciya", { waitUntil: "networkidle" });
    await snap(page, testInfo, "C15-dokumentaciya-agenta-a2");
    expect(new URL(page.url()).pathname, "документация API без права docs.view не показывается").not.toBe("/lk/dokumentaciya");
  });

  test("C16 + п. 8 остановка А3: сессия и вход закрываются сразу, возврат — работает", async ({ browser, page }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "остановка — один раз, на ПК");
    const okno = await novoeOkno(browser, testInfo);
    const a3 = await okno.newPage();
    await vojtiSotrudnikom(a3, "a3");
    await a3.waitForURL((u) => !u.pathname.startsWith("/lk/vhod"), { timeout: 20_000 });
    expect((await zapros(a3.request, testInfo, "C16-do", "GET", "/api/lk/me")).status, "до остановки сессия действует").toBe(200);

    await vojtiAdminomP1(page);
    await smenitSostoyanie(page, testInfo, "a3", false);
    await snap(page, testInfo, "C16-a3-ostanovlen");
    const s = naitiSotrudnika(await spisokSotrudnikov(page.request, testInfo, "C16"), "a3");
    expect(s!.active, "в списке А3 остановлен").toBe(false);

    expect((await zapros(a3.request, testInfo, "C16-sessiya", "GET", "/api/lk/me")).status, "прежняя сессия остановленного — закрыта сразу").toBe(401);
    const novyj = await novoeOkno(browser, testInfo);
    const p = await novyj.newPage();
    await vojtiSotrudnikom(p, "a3");
    await expect(p.getByText(/Неверный телефон или код|не найден|остановлен/i).first()).toBeVisible();
    expect(new URL(p.url()).pathname, "новый вход остановленного не пускает").toBe("/lk/vhod");
    await snap(p, testInfo, "C16-vhod-ostanovlennogo");

    await smenitSostoyanie(page, testInfo, "a3", true);                           // возврат: тот же код снова работает
    const nazad = await novoeOkno(browser, testInfo);
    const q = await nazad.newPage();
    await vojtiSotrudnikom(q, "a3");
    await q.waitForURL((u) => !u.pathname.startsWith("/lk/vhod"), { timeout: 20_000 });
    await Promise.all([okno.close(), novyj.close(), nazad.close()]);
    obs(testInfo, "C16", `остановка ${kompaniya().name}/А3: сессия 401, новый вход закрыт, возврат работает`);
  });
});
