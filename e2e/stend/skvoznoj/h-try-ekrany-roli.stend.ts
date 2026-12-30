import { test, expect } from "@playwright/test";
import { obs, snap } from "./lib";
import { bezTryLogin, imeetKod, novoeOkno, vojtiSotrudnikom } from "./lib-agent";

// Z545-s4 (r12, №5): экраны /try по ролям — перенос безопасных шагов чтения из прогона Z491 (`~/remlab-logs/T-20261230-sverka/z442-roli-vhod.cjs`) в постоянный e2e.
// Z545-s6 (a4, №5): то же для гостя в RU и EN — язык экрана «Войдите в кабинет», `<html lang>`, нет смеси языков, нет горизонтальной прокрутки.
// Только чтение: GET страниц и вход постоянным кодом сотрудника (как g-agent.stend.ts); ничего не нажимается, не загружается, не подтверждается.
// Нужно: вход на /try включён (STEND_TRY_LOGIN=1, `lib-agent.ts: bezTryLogin`); для шагов бухгалтера — код Б1 в каталоге входа (этап C создаёт людей компании P1); нет — шаг пропускается с причиной.
// Запуск: STEND_BASE_URL=https://… STEND_KUKA=… STEND_TRY_LOGIN=1 pnpm exec playwright test -c playwright.stend.skvoznoj.config.ts h-try-ekrany-roli
// Кадры и строки наблюдений — `<STEND_OUT>/kadry/<pk|375>/…`, метка ROLI. Ожидания — `app/try/page.tsx`, `lib/trial/agent-screen.ts` (Z456), `components/trial/AgentGate.tsx`, `components/trial/agent-text.ts`,
// `lib/trial/page-lang.ts` (язык: `?lang=`, иначе Accept-Language, иначе рынок), `app/try/[id]/open/route.ts`.

const FAKE = "A".repeat(22);   // правильной длины, но такого задания нет — открытие с чужим/несуществующим адресом не должно раскрывать, что есть

// Что должен видеть гость на /try на каждом языке (литералы из `components/trial/agent-text.ts: AGENT_GATE.loginTitle`; в e2e алиас «@/» не подключён).
const GOST = {
  ru: { locale: "ru-RU", zagolovok: "Войдите в кабинет", chuzhie: /[A-Za-z]{3,}/ },
  en: { locale: "en-US", zagolovok: "Sign in to your account", chuzhie: /[А-Яа-яЁё]/ },
} as const;
type Yazyk = keyof typeof GOST;

test.skip(() => !!bezTryLogin(), "вход на /try не включён на стенде (STEND_TRY_LOGIN=1)");

test.describe("ROLI · экраны /try без входа и у бухгалтера", () => {
  test("гость: /try просит войти, формы загрузки нет; /try/<id>/open уводит на вход", async ({ page }, testInfo) => {
    await page.goto("/try", { waitUntil: "networkidle" });
    await expect(page.getByTestId("try-login-required"), "гость видит «Войдите в кабинет»").toBeVisible();
    await expect(page.locator('input[type="file"]'), "формы загрузки у гостя нет").toHaveCount(0);
    await snap(page, testInfo, "ROLI-1-gost-try");
    const ot = await page.goto(`/try/${FAKE}/open`, { waitUntil: "networkidle" });
    obs(testInfo, "ROLI", `гость /open: итоговый адрес ${new URL(page.url()).pathname}, статус ${ot?.status() ?? "?"}`);
    expect(new URL(page.url()).pathname, "гость уходит на вход, а не видит 404 «Not found»").toBe("/lk/vhod");
    await snap(page, testInfo, "ROLI-2-gost-open");
    const sh = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(sh, "страница входа не шире экрана").toBeLessThanOrEqual(1);
  });

  test("бухгалтер: /try — «Нет права создавать задания», формы нет", async ({ browser }, testInfo) => {
    test.skip(!imeetKod("b1"), "нет кода бухгалтера Б1 (этап C): шаг пропущен");
    const okno = await novoeOkno(browser, testInfo);
    try {
      const page = await okno.newPage();
      await vojtiSotrudnikom(page, "b1");
      await page.waitForURL((u) => !u.pathname.startsWith("/lk/vhod"), { timeout: 20_000 });
      await page.goto("/try", { waitUntil: "networkidle" });
      await expect(page.getByTestId("try-no-right"), "бухгалтер видит «Нет права создавать задания»").toBeVisible();
      await expect(page.locator('input[type="file"]'), "формы загрузки у бухгалтера нет").toHaveCount(0);
      await snap(page, testInfo, "ROLI-3-buhgalter-try");
    } finally {
      await okno.close();
    }
  });
});

// Z545-s6: гость в обоих языках. Язык задаётся двумя путями: адресом `?lang=` и языком браузера (`locale` контекста, заголовок Accept-Language).
for (const yaz of Object.keys(GOST) as Yazyk[]) {
  const g = GOST[yaz];
  test.describe(`ROLI · язык гостя: ${yaz.toUpperCase()}`, () => {
    test.use({ locale: g.locale });

    for (const [put, adres] of [["адрес ?lang=", `/try?lang=${yaz}`], ["язык браузера", "/try"]] as const) {
      test(`/try (${put}): заголовок на ${yaz.toUpperCase()}, <html lang>, без смеси языков, без гор. прокрутки`, async ({ page }, testInfo) => {
        await page.goto(adres, { waitUntil: "networkidle" });
        const blok = page.getByTestId("try-login-required");
        await expect(blok, "гость видит экран входа").toBeVisible();
        await expect(blok.locator("h1"), "заголовок экрана входа на нужном языке").toHaveText(g.zagolovok);
        await expect(page.locator("html"), "<html lang> совпадает с языком экрана").toHaveAttribute("lang", yaz);
        const tekst = (await blok.innerText()).replace(/\s+/g, " ");
        expect(tekst.match(g.chuzhie)?.[0] ?? null, `в экране входа (${yaz}) нет слов другого языка`).toBeNull();
        await expect(page.locator('input[type="file"]'), "формы загрузки у гостя нет").toHaveCount(0);
        const sh = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        expect(sh, "страница не шире экрана").toBeLessThanOrEqual(1);
        await snap(page, testInfo, `YAZ-${yaz}-try-${put === "язык браузера" ? "accept" : "url"}`);
      });
    }

    test(`/try/<id>/open → вход партнёра (/lk/vhod): страница открыта, без гор. прокрутки`, async ({ page }, testInfo) => {
      await page.goto(`/try/${FAKE}/open?lang=${yaz}`, { waitUntil: "networkidle" });
      expect(new URL(page.url()).pathname, "гость уходит на вход").toBe("/lk/vhod");
      // Вход партнёра (/lk/vhod) пока только по-русски: ни `?lang=`, ни Accept-Language не меняют текст и `<html lang>` (проверено на стенде 30.12).
      // Это фиксируем как есть: когда у кабинета появится EN, эта строка покраснеет в EN — и её нужно будет обновить вместе с кабинетом.
      await expect(page.getByText("Вход в кабинет партнёра", { exact: true }), "заголовок входа партнёра").toBeVisible();
      obs(testInfo, "YAZ", `вход партнёра при языке ${yaz}: <html lang>=${await page.locator("html").getAttribute("lang")}, текст по-русски`);
      const sh = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(sh, "вход партнёра не шире экрана").toBeLessThanOrEqual(1);
      await snap(page, testInfo, `YAZ-${yaz}-vhod`);
    });
  });
}
