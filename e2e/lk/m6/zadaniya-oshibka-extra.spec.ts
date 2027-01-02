import { promises as fs } from "node:fs";
import path from "node:path";
import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";
import postgres from "postgres";
import { LK_COOKIE, signLkToken } from "@/lib/lk/session";
import { TRIAL_DB, TRIAL_ETAZHI_BASE, TRIAL_ETAZHI_OWN_KEY } from "../../trial-env";

// Z4461 (доделка к Z3356, план Астры № 600, M6, «Задания · Не получилось загрузить»): три поломки экрана `components/lk/PlansView.tsx`, которых `zadaniya-oshibka.spec.ts` (Z3356) не видел (приёмка p24):
//   Q1) ответ списка 401 (сессия кончилась при открытой странице) «мелькает» ошибкой «Не получилось загрузить задания» вместо чистого перехода на вход — Z3356 ждал только сам запрос на /lk/vhod;
//   Q3) при первой загрузке вместо надписи «Загружаем задания…» на миг (или в первой отрисовке страницы) показывается ошибка — Z3356 заходил на уже сломанный список и начала загрузки не смотрел;
//   Q5) «Повторить» просит другую страницу списка, а не ту же — Z3356 считал только число запросов, а не адрес.
// Файл Z3356 не менялся; здесь те же правила входа (партнёр и cookie — как там), заведён свой партнёр `e2e-zx-…`, после прогона удаляется. Код экрана не менялся.
// Как ловим: переход на вход задерживается на 2,5 с (старая страница всё это время на виду); наблюдатель за страницей (`MutationObserver`, ставится до первой отрисовки) запоминает, показывался ли
// текст ошибки хоть раз; ответ списка держится, пока проверка смотрит на «Загружаем…»; адреса всех запросов списка записываются и сравниваются буква в букву.
// Свой сервер — тот же, что у Z3356 (порт 3002); без TEST_DATABASE_URL — пропуск. Запуск: bash ~/remlab-logs/na-azure pnpm exec playwright test e2e/lk/m6/zadaniya-oshibka-extra.spec.ts
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");

const BASE = TRIAL_ETAZHI_BASE;
const OWN_ENV: NodeJS.ProcessEnv = { ...process.env, TRIAL_OWN_KEY: TRIAL_ETAZHI_OWN_KEY };
const PATH = "/lk/zadaniya";
const PLANS = "**/api/lk/plans*";
const T_ZAGOLOVOK = "Не получилось загрузить задания";
const T_ZAGRUZKA = "Загружаем задания";
const T_PUSTO = "Заданий пока нет";
const ID = `e2e-zx-${Date.now().toString(36)}`;

let pg: ReturnType<typeof postgres>;
let rabochij = 0;

test.beforeAll(async () => {
  pg = postgres(TRIAL_DB!, { max: 2, onnotice: () => undefined });
  const dir = path.join(process.cwd(), "db/init");
  await pg.begin(async (tx) => {
    await tx`select pg_advisory_xact_lock(2026110999)`;
    for (const f of (await fs.readdir(dir)).filter((n) => /^\d{3}-.*\.sql$/.test(n)).sort()) await tx.unsafe(await fs.readFile(path.join(dir, f), "utf8"));
  });
  await pg`insert into partners (id, name, mode, email) values (${ID}, ${`Проверка ${ID}`}, 'test', ${`${ID}@zx-e2e.example`})`;
  await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${ID}, 'test', 10)`;
  const [a] = await pg`insert into partner_staff (partner_id, email, role) values (${ID}, ${`${ID}-rabochij@zx-e2e.example`}, 'admin') returning id`;
  rabochij = Number(a!.id);
});
test.afterAll(async () => {
  if (!pg) return;
  await pg`delete from partner_staff where partner_id = ${ID}`;
  await pg`delete from partner_limit_ledger where partner_id = ${ID}`;
  await pg`delete from partners where id = ${ID}`;
  await pg.end();
});

const cookie = (): string => {
  const v = signLkToken(rabochij, Date.now(), OWN_ENV);
  if (!v) throw new Error("ключ владельца теста короче 32 знаков — cookie не подписать");
  return v;
};
const vojti = async (browser: Browser): Promise<{ ctx: BrowserContext; page: Page }> => {
  const ctx = await browser.newContext({ storageState: "e2e/cookies-seen.json", viewport: { width: 1600, height: 900 } });
  await ctx.addCookies([{ name: LK_COOKIE, value: cookie(), url: BASE }]);
  return { ctx, page: await ctx.newPage() };
};
const okno = (page: Page) => ({
  zagolovok: page.getByRole("heading", { level: 1, name: "Задания" }),
  signal: page.getByRole("alert").filter({ hasText: T_ZAGOLOVOK }),
  povtorit: page.getByRole("button", { name: "Повторить" }),
  zagruzka: page.getByText(T_ZAGRUZKA),
});
/** До первой отрисовки ставит наблюдателя: если текст ошибки хоть на миг оказался на странице, `window.__oshibkaByla` станет true (и останется). */
const sledit = async (page: Page): Promise<void> => {
  await page.addInitScript((text: string) => {
    const w = window as unknown as { __oshibkaByla?: boolean };
    w.__oshibkaByla = false;
    const proverit = () => {
      if (document.body && document.body.innerText.includes(text)) {
        w.__oshibkaByla = true;
        try { window.sessionStorage.setItem("p6-oshibka", "1"); } catch { /* закрытое хранилище — останется только переменная страницы */ }   // переживает уход на другую страницу
      }
    };
    new MutationObserver(proverit).observe(document, { subtree: true, childList: true, characterData: true });
  }, T_ZAGOLOVOK);
};
const byla = (page: Page): Promise<boolean> => page.evaluate(() => Boolean((window as unknown as { __oshibkaByla?: boolean }).__oshibkaByla));
/** Адреса всех запросов списка заданий, как их послал экран. */
const zapisyvat = (page: Page): string[] => {
  const urls: string[] = [];
  page.on("request", (r) => {
    if (new URL(r.url()).pathname === "/api/lk/plans") urls.push(r.url());
  });
  return urls;
};

test.describe("M6 · «Задания» · «Не получилось загрузить» · доделка Z4461 (Q1, Q3, Q5)", () => {
  test("Q1: список ответил 401 → чистый уход на вход; пока идёт переход, ошибка на экране не мелькает, «Повторить» не появляется, запрос один", async ({ browser }) => {
    const { ctx, page } = await vojti(browser);
    await sledit(page);
    const urls = zapisyvat(page);
    let otvetil: () => void = () => undefined;
    const otvet = new Promise<void>((r) => { otvetil = r; });
    await page.route(PLANS, async (route) => {
      await route.fulfill({ status: 401, contentType: "application/json", body: JSON.stringify({ error: "unauthorized" }) });
      otvetil();
    });
    // вход отвечает с задержкой 4 с: всё это время на виду старая страница — если экран успел нарисовать ошибку, она будет видна
    // (событие «запрос на вход» приходит уже ПОСЛЕ задержки, поэтому отсчёт идёт от ответа списка, а не от него)
    await page.route("**/lk/vhod*", async (route) => {
      await new Promise((r) => setTimeout(r, 4000));
      await route.continue();
    });
    const naVhod = page.waitForRequest((r) => new URL(r.url()).pathname === "/lk/vhod", { timeout: 20_000 });
    await page.goto(BASE + PATH).catch(() => undefined);
    await otvet;                                                                    // список ответил 401
    await page.waitForTimeout(1200);                                                // ошибка, если она «мелькает», к этому моменту уже давно нарисована; страница ещё не ушла
    const o = okno(page);
    await expect(o.signal, "401 не должен показываться как «Не получилось загрузить»").toHaveCount(0);
    await expect(page.getByText(T_ZAGOLOVOK)).toHaveCount(0);
    await expect(o.povtorit, "при 401 «Повторить» не нужна — человека ведут на вход").toHaveCount(0);
    expect(urls, "после 401 экран список повторно не спрашивает").toHaveLength(1);   // смотрим, пока переход ещё держится: вошедшего со входа возвращают назад, и страница спросит список заново
    await naVhod;                                                                   // и уход на вход всё-таки состоялся
    // наблюдатель записал в хранилище вкладки, показывалась ли ошибка хоть на миг (хранилище живёт и после ухода со страницы); страница в это время может уходить — читаем с повтором
    let metka: string | null = "?";
    for (let i = 0; i < 40 && metka === "?"; i += 1) {
      metka = await page.evaluate(() => window.sessionStorage.getItem("p6-oshibka")).catch(async () => { await page.waitForTimeout(250); return "?"; });
    }
    expect(metka, "текст ошибки хоть на миг появлялся на странице (при 401)").toBeNull();
    await ctx.close();
  });

  test("Q3: пока список грузится (ответ держим) — «Загружаем задания…», ни ошибки, ни «Повторить», ни «Заданий пока нет»; текст ошибки не появлялся ни на миг; потом — настоящий ответ", async ({ browser }) => {
    const { ctx, page } = await vojti(browser);
    await sledit(page);
    let otpustit: () => void = () => undefined;
    const vorota = new Promise<void>((r) => { otpustit = r; });
    await page.route(PLANS, async (route) => {
      await vorota;
      await route.continue();                                                       // дальше — настоящая ручка тестовой базы
    });
    await page.goto(BASE + PATH);
    const o = okno(page);
    await expect(o.zagolovok).toBeVisible();
    await expect(o.zagruzka, "во время загрузки должна быть надпись «Загружаем задания…»").toBeVisible();
    await page.waitForTimeout(700);                                                 // дать экрану дорисоваться: ошибка, если она «вместо загрузки», уже была бы видна
    await expect(o.signal).toHaveCount(0);
    await expect(o.povtorit).toHaveCount(0);
    await expect(page.getByText(T_PUSTO)).toHaveCount(0);
    expect(await byla(page), "текст ошибки на миг появлялся при первой загрузке").toBe(false);
    otpustit();
    await expect(page.getByRole("heading", { level: 2, name: T_PUSTO })).toBeVisible();
    await expect(o.zagruzka).toHaveCount(0);
    expect(await byla(page), "текст ошибки появился после загрузки").toBe(false);
    await ctx.close();
  });

  test("Q3: первая отрисовка страницы с сервера — «Загружаем задания…», а не ошибка (до всякой работы скриптов страницы)", async ({ request }) => {
    const r = await request.get(BASE + PATH, { headers: { cookie: `${LK_COOKIE}=${cookie()}` } });
    expect(r.status()).toBe(200);
    const html = await r.text();
    expect(html, "в первой отрисовке должна быть надпись загрузки").toContain(T_ZAGRUZKA);
    expect(html, "в первой отрисовке не должно быть ошибки").not.toContain(T_ZAGOLOVOK);
    expect(html).not.toContain("Повторить");
  });

  test("Q5: «Повторить» просит тот же список — адрес запроса буква в букву как первый (без page, status, q); сбой, сбой, потом связь вернулась — везде один адрес", async ({ browser }) => {
    const { ctx, page } = await vojti(browser);
    const urls = zapisyvat(page);
    await page.route(PLANS, (route) => route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ error: "server" }) }));
    await page.goto(BASE + PATH);
    const o = okno(page);
    await expect(o.signal).toBeVisible();
    expect(urls, "первая загрузка — один запрос").toHaveLength(1);
    const pervyj = urls[0]!;
    expect(new URL(pervyj).search, "первая загрузка — список по умолчанию, без фильтров и страниц").toBe("");
    for (const nomer of [2, 3]) {
      await o.povtorit.click();
      await expect.poll(() => urls.length, `«Повторить» (${nomer - 1}) не сделала запроса`).toBe(nomer);
      expect(urls[nomer - 1], `запрос ${nomer} — не тот же адрес`).toBe(pervyj);
      await expect(o.signal).toBeVisible();
    }
    await page.unroute(PLANS);                                                      // связь вернулась
    await o.povtorit.click();
    await expect.poll(() => urls.length).toBe(4);
    expect(urls[3], "после возвращения связи запрос — тот же адрес").toBe(pervyj);
    await expect(page.getByRole("heading", { level: 2, name: T_PUSTO })).toBeVisible();   // тот же (пустой) список, а не «другая страница»
    await ctx.close();
  });

  test("«Повторить»: пока новый запрос идёт (ответ держим), старая ошибка убрана и показано «Загружаем задания…»; не ответил — ошибка возвращается", async ({ browser }) => {
    const { ctx, page } = await vojti(browser);
    await page.route(PLANS, (route) => route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ error: "server" }) }));
    await page.goto(BASE + PATH);
    const o = okno(page);
    await expect(o.signal).toBeVisible();
    await page.unroute(PLANS);
    let otpustit: () => void = () => undefined;
    const vorota = new Promise<void>((r) => { otpustit = r; });
    await page.route(PLANS, async (route) => {
      await vorota;
      await route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ error: "server" }) });
    });
    await o.povtorit.click();
    await expect(o.zagruzka, "запрос пошёл — экран показывает загрузку").toBeVisible();
    await expect(o.signal, "старая ошибка не должна висеть, пока идёт новый запрос").toHaveCount(0);
    otpustit();
    await expect(o.signal, "новый сбой — ошибка снова").toBeVisible();
    await ctx.close();
  });
});
