import { expect, test, type BrowserContext, type Page, type TestInfo } from "@playwright/test";
import { LK_COOKIE, signLkToken } from "../../../lib/lk/session";
import { skipWithoutDb, startOwnServer, type OwnServer } from "../support/own-server";

// Z3358 (план Астры № 603, тип В, M6, состояние `otchet-spisok`): независимая e2e-проверка уже работающего экрана «Отчёт для акта» кабинета партнёра (`/lk/otchet`),
// когда за период есть списания по офисам. Код экрана не трогаем и не подменяем: страница и ручка `/api/lk/otchet` — настоящие.
// Сервер у файла СВОЙ — общий помощник `../support/own-server.ts` (Z4330): `next start` на своём порту по готовой сборке (`next dev` не запускаем — он портил общую `.next`,
// из-за чего Z3358 откатили), своя пустая база со схемой `db/init` и самоуборка (сервер гасится, база удаляется). Нужна только `TEST_DATABASE_URL` (сервер Postgres, где можно создавать базы).
// Данные спека наполняет сама, в этой своей базе: условные партнёры «p6z3358-…», их задания и журнал лимита
// (офис «Центр» — 6 планировок и 1 продление, офис «Север» — 4, «без офиса» — 2; плюс одно старое списание в мае 2026 для проверки периода). Чужой партнёр — для проверки «видит только своё».
// В боевую и стендовую базы спека не пишет; без `TEST_DATABASE_URL` она пропускается. Ключ владельца в своём сервере — тестовый.
// Состояние — из макета (`maket-vse/sverka-en-dannye/izvlecheno.json`, ключ `m6`, состояние `otchet-spisok`).

const KEY = "p6-z3358-test-only-owner-key-0123456789";      // ≥ 32 знаков; только для сервера этой спеки
const OTHER_KEY = "p6-z3358-another-test-key-9876543210zz";
const P_MAIN = "p6z3358-otchet";
const P_OTHER = "p6z3358-chuzhoj";
const P_STOP = "p6z3358-stop";   // отдельная компания для проверки «остановленной»: её останавливает только тест про остановку, серия остальных не страдает
const PAGE_URL = "/lk/otchet";
const API_URL = "/api/lk/otchet";
const HASH_SITE = "a1".repeat(32);
const OLD = { from: "2026-05-01", to: "2026-05-31" };

/** Надписи макета `otchet-spisok`, которые есть и в работающем экране слово в слово. */
const MAKET_SOVPADAET = ["Отчёт для акта", "С", "По", "Показать", "Скачать для акта"];

type Sql = OwnServer["db"]["sql"];
let base = "";
let server: OwnServer | undefined;
let sql: Sql | null = null;
let staffId = { admin: 0, accountant: 0, agent: 0, other: 0, stop: 0 };

const tokenFor = (id: number, key = KEY, now = Date.now()): string => signLkToken(id, now, { ...process.env, TRIAL_OWN_KEY: key })!;
const cookieHeader = (id: number, key = KEY, now = Date.now()) => ({ cookie: `${LK_COOKIE}=${tokenFor(id, key, now)}` });
const moscowToday = (): string => new Date(Date.now() + 3 * 3_600_000).toISOString().slice(0, 10);
const ddmmyyyy = (d: string): string => `${d.slice(8, 10)}.${d.slice(5, 7)}.${d.slice(0, 4)}`;

let jobN = 0;
/** Задание партнёра с офисом и ключом + строки журнала (`charge` — планировка списана, `extend` — продление) на момент `at` (по Москве) или сейчас. */
async function spisano(db: Sql, partner: string, o: { office?: string | null; key?: string | null; kind?: "charge" | "extend"; count: number; at?: string }): Promise<void> {
  for (let i = 0; i < o.count; i++) {
    const id = `p6z3358j${String(++jobN).padStart(5, "0")}`.padEnd(22, "x");
    await db`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, partner_ref, partner_office, partner_key_hash)
      values (${id}, 'done', 'image/png', 10, ${partner}, ${`ref-${jobN}`}, ${o.office ?? null}, ${o.key ?? null})`;
    const kind = o.kind ?? "charge";
    const qty = kind === "charge" ? 0 : -1;
    if (o.at) await db`insert into partner_limit_ledger (partner_id, kind, qty, job_id, created_at) values (${partner}, ${kind}, ${qty}, ${id}, (${o.at}::timestamp at time zone 'Europe/Moscow'))`;
    else await db`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${partner}, ${kind}, ${qty}, ${id})`;
  }
}

async function nalit(db: Sql): Promise<void> {
  for (const [id, name] of [[P_MAIN, "ООО «Мебель-Юг» (условно, p6z3358)"], [P_OTHER, "ООО «Чужой» (условно, p6z3358)"], [P_STOP, "ООО «Остановленный» (условно, p6z3358)"]] as const) {
    await db`insert into partners (id, name, mode, email) values (${id}, ${name}, 'live', ${`${id}@p6z3358.example`}) on conflict (id) do nothing`;
    await db`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${id}, 'paid', 100, 120)`;
  }
  await db`insert into partner_keys (key_hash, partner_id, label, hint, active, scopes) values (${HASH_SITE}, ${P_MAIN}, ${"Сайт, основной"}, ${"rl_live_a1a1…ABCD"}, true, array['api']::text[])`;
  await spisano(db, P_MAIN, { office: "Центр", key: HASH_SITE, count: 6 });
  await spisano(db, P_MAIN, { office: "Центр", key: HASH_SITE, kind: "extend", count: 1 });
  await spisano(db, P_MAIN, { office: "Север", key: HASH_SITE, count: 4 });
  await spisano(db, P_MAIN, { office: null, key: null, count: 2 });
  await spisano(db, P_MAIN, { office: "Центр", key: HASH_SITE, count: 1, at: "2026-05-10 12:00:00" });   // старое списание — только для проверки периода
  await spisano(db, P_OTHER, { office: "Чужой офис", key: null, count: 5 });
  await spisano(db, P_STOP, { office: "Юг", key: null, count: 3 });
  const add = async (partner: string, role: "admin" | "accountant" | "agent", tag: string): Promise<number> => {
    const [s] = await db`insert into partner_staff (partner_id, email, role) values (${partner}, ${`${tag}@p6z3358.example`}, ${role}) returning id`;
    return Number(s!.id);
  };
  staffId = { admin: await add(P_MAIN, "admin", "adm"), accountant: await add(P_MAIN, "accountant", "buh"), agent: await add(P_MAIN, "agent", "agt"), other: await add(P_OTHER, "admin", "chuzhoj"), stop: await add(P_STOP, "admin", "stop") };
}

const soobshenie = (page: Page) => page.locator('[role="alert"]:not(#__next-route-announcer__)');
const pokazat = (page: Page) => page.getByRole("button", { name: "Показать", exact: true });
const skachat = (page: Page) => page.getByRole("link", { name: "Скачать для акта", exact: true });
const polyaS = (page: Page) => page.getByLabel(/^С\s*\*?$/);
const polyaPo = (page: Page) => page.getByLabel(/^По\s*\*?$/);
async function voiti(context: BrowserContext, id = staffId.admin): Promise<void> {
  await context.addCookies([{ name: LK_COOKIE, value: tokenFor(id), url: base }]);
}
async function otkryt(page: Page, context: BrowserContext): Promise<void> {
  await voiti(context);
  await page.goto(`${base}${PAGE_URL}`);
  await expect(page.getByText(/^Планировок \d+, продлений \d+, списано из пакета \d+\.$/)).toBeVisible({ timeout: 60_000 });
}
async function pokazatZa(page: Page, from: string, to: string): Promise<void> {
  await polyaS(page).fill(from);
  await polyaPo(page).fill(to);
  await pokazat(page).click();
}

test.describe("M6 «Отчёт для акта» · состояние «otchet-spisok» (Z3358)", () => {
  skipWithoutDb();
  test.describe.configure({ mode: "serial" });

  test.beforeAll(async () => {
    test.setTimeout(300_000);
    // свой сервер и своя пустая база (общий помощник): ключ владельца в сервере — тестовый, им же подписываем вход ниже
    server = await startOwnServer({ tag: "otchet", env: { TRIAL_OWN_KEY: KEY } });
    base = server.baseURL;
    sql = server.db.sql;
    await nalit(sql);
    // прогрев: первая загрузка страницы и ручки — не в счёт проверок
    const h = cookieHeader(staffId.admin);
    for (const u of [PAGE_URL, API_URL]) await fetch(`${base}${u}`, { headers: h, redirect: "manual" });
  });
  test.afterAll(async () => {
    await server?.stop();   // гасит только свой сервер и удаляет свою базу
  });

  test.describe("кто видит экран и что в ответе", () => {
    test("без входа, с чужим ключом, с просроченным входом и с мусором вместо входа — страница уводит на вход, ручка и выгрузка отвечают 401", async ({ request }) => {
      const чужие: Record<string, Record<string, string>> = {
        "без входа": {},
        "подпись чужого ключа": cookieHeader(staffId.admin, OTHER_KEY),
        "вход просрочен (13 часов назад)": cookieHeader(staffId.admin, KEY, Date.now() - 13 * 3600_000),
        "мусор вместо входа": { cookie: `${LK_COOKIE}=1.2.3` },
      };
      for (const [кто, headers] of Object.entries(чужие)) {
        const p = await request.get(`${base}${PAGE_URL}`, { headers, maxRedirects: 0 });
        expect([302, 303, 307, 308], `страница: ${кто}`).toContain(p.status());
        expect(p.headers().location ?? "", `страница: ${кто}`).toMatch(/\/lk\/vhod$/);
        expect((await request.get(`${base}${API_URL}`, { headers })).status(), `ручка: ${кто}`).toBe(401);
        expect((await request.get(`${base}${API_URL}?format=csv`, { headers })).status(), `выгрузка: ${кто}`).toBe(401);
      }
    });

    test("агент без права на деньги: страница уводит его с «Отчёта», ручка и выгрузка — 403 forbidden_perm", async ({ request }) => {
      const headers = cookieHeader(staffId.agent);
      const p = await request.get(`${base}${PAGE_URL}`, { headers, maxRedirects: 0 });
      expect([302, 303, 307, 308]).toContain(p.status());
      expect(p.headers().location ?? "").not.toMatch(/\/lk\/otchet/);
      for (const q of ["", "?format=csv"]) {
        const a = await request.get(`${base}${API_URL}${q}`, { headers });
        expect(a.status(), `ручка ${q}`).toBe(403);
        expect(await a.json()).toEqual({ error: "forbidden_perm" });
      }
    });

    test("контроль: администратор и бухгалтер видят страницу (200) и одни и те же итоги — планировок 12, продлений 1; ни почты, ни ключей в ответе", async ({ request }) => {
      for (const [кто, id] of [["администратор", staffId.admin], ["бухгалтер", staffId.accountant]] as const) {
        const headers = cookieHeader(id);
        expect((await request.get(`${base}${PAGE_URL}`, { headers })).status(), `страница: ${кто}`).toBe(200);
        const r = await request.get(`${base}${API_URL}`, { headers });
        expect(r.status(), `ручка: ${кто}`).toBe(200);
        const d = await r.json();
        expect({ from: d.from, to: d.to, totalPlans: d.totalPlans, totalExtends: d.totalExtends }, кто).toEqual({ from: `${moscowToday().slice(0, 8)}01`, to: moscowToday(), totalPlans: 12, totalExtends: 1 });
        expect(d.rows.map((x: { office: string; key: string | null; plans: number; extends: number }) => [x.office, x.key, x.plans, x.extends]), `строки (${кто}): офис, ключ, планировок, продлений; «без офиса» — последним`)
          .toEqual([["Север", "Сайт, основной", 4, 0], ["Центр", "Сайт, основной", 6, 1], ["", null, 2, 0]]);
        expect(JSON.stringify(d), `в ответе (${кто}) нет почты и хеша ключа`).not.toMatch(new RegExp(`@|${HASH_SITE}|token|secret`, "i"));
      }
    });

    test("партнёр видит только своё: сотрудник другой компании получает свои 5 планировок по «Чужой офис», а не 12 по «Центру»", async ({ request }) => {
      const d = await (await request.get(`${base}${API_URL}`, { headers: cookieHeader(staffId.other) })).json();
      expect({ totalPlans: d.totalPlans, totalExtends: d.totalExtends, offices: d.rows.map((x: { office: string }) => x.office) }).toEqual({ totalPlans: 5, totalExtends: 0, offices: ["Чужой офис"] });
    });

    test("чужой Origin (запрос «с другого сайта») ручка не отдаёт: 403", async ({ request }) => {
      const r = await request.get(`${base}${API_URL}`, { headers: { ...cookieHeader(staffId.admin), origin: "https://chuzhoj.example" } });
      expect(r.status()).toBe(403);
    });

    test("период: май 2026 — одно старое списание (видно только за его дни), перевёрнутый и длиннее года период — 400 bad_period", async ({ request }) => {
      const headers = cookieHeader(staffId.admin);
      const may = await (await request.get(`${base}${API_URL}?from=${OLD.from}&to=${OLD.to}`, { headers })).json();
      expect({ totalPlans: may.totalPlans, totalExtends: may.totalExtends, rows: may.rows.length }).toEqual({ totalPlans: 1, totalExtends: 0, rows: 1 });
      for (const q of ["from=2026-06-01&to=2026-05-01", "from=2025-01-01&to=2026-05-01", "from=2026-02-30&to=2026-03-01", "from=мусор&to=2026-03-01"]) {
        const r = await request.get(`${base}${API_URL}?${q}`, { headers });
        expect(r.status(), q).toBe(400);
        expect(await r.json(), q).toEqual({ error: "bad_period" });
      }
    });

    test("предел периода — 366 дней: 200 и 366 дней ровно принимаются, 367 — 400 bad_period (граница, не «слишком много»)", async ({ request }) => {
      const headers = cookieHeader(staffId.admin);
      for (const q of ["from=2026-01-01&to=2026-07-19", "from=2025-01-01&to=2026-01-01"]) {   // 200 дней и ровно 366 дней включительно
        const r = await request.get(`${base}${API_URL}?${q}`, { headers });
        expect(r.status(), q).toBe(200);
      }
      const r367 = await request.get(`${base}${API_URL}?from=2025-01-01&to=2026-01-02`, { headers });   // 367 дней
      expect(r367.status()).toBe(400);
      expect(await r367.json()).toEqual({ error: "bad_period" });
    });

    test("выгрузка «Скачать для акта»: CSV для Excel (BOM, «;»), имя файла с датами, строки офисов и итого 12 · 1 · 13", async ({ request }) => {
      const r = await request.get(`${base}${API_URL}?from=${OLD.from}&to=${OLD.to}&format=csv`, { headers: cookieHeader(staffId.admin) });
      expect(r.status()).toBe(200);
      expect(r.headers()["content-type"]).toMatch(/^text\/csv; charset=utf-8/);
      expect(r.headers()["content-disposition"]).toContain(`planirovki-${OLD.from}_${OLD.to}.csv`);
      const may = await r.text();
      expect(may.startsWith("\uFEFF")).toBe(true);
      expect(may).toContain("Центр;Сайт, основной;1;0;1");
      const cur = await (await request.get(`${base}${API_URL}?format=csv`, { headers: cookieHeader(staffId.admin) })).text();
      for (const line of ["Офис;Ключ;Планировок;Продлений тура;Списано из пакета", "Центр;Сайт, основной;6;1;7", "Север;Сайт, основной;4;0;4", "без офиса;ключ не указан;2;0;2", "Итого;;12;1;13"]) expect(cur, line).toContain(line);
      expect(cur, "чужого офиса в выгрузке нет").not.toContain("Чужой офис");
    });

    test("остановленная компания: отчёт для акта ей всё равно нужен — ручка, выгрузка и страница дают 200 и те же цифры, без 403 company_stopped (а изменения ей закрыты)", async ({ request }) => {
      const headers = cookieHeader(staffId.stop);
      const снять = async () => {
        const j = await request.get(`${base}${API_URL}`, { headers });
        expect(j.status(), "ручка").toBe(200);
        const d = await j.json();
        const c = await request.get(`${base}${API_URL}?format=csv`, { headers });
        expect(c.status(), "выгрузка").toBe(200);
        const p = await request.get(`${base}${PAGE_URL}`, { headers, maxRedirects: 0 });
        expect(p.status(), "страница (не уводит и не 403)").toBe(200);
        return { totalPlans: d.totalPlans, totalExtends: d.totalExtends, offices: d.rows.map((x: { office: string }) => x.office), csvItogo: (await c.text()).includes("Итого;;3;0;3") };
      };
      await sql!`update partners set stopped = false where id = ${P_STOP}`;
      const до = await снять();
      expect(до, "контроль: пока компания работает").toEqual({ totalPlans: 3, totalExtends: 0, offices: ["Юг"], csvItogo: true });
      await sql!`update partners set stopped = true where id = ${P_STOP}`;
      const [строка] = await sql!`select stopped from partners where id = ${P_STOP}`;
      expect(строка!.stopped, "компания действительно остановлена").toBe(true);
      // остановка действует: ручка, что меняет данные, отвечает 403 company_stopped
      const запись = await request.post(`${base}/api/lk/keys`, { headers: { ...headers, "content-type": "application/json" }, data: {} });
      expect(запись.status(), "изменение остановленной компании").toBe(403);
      expect(await запись.json()).toEqual({ error: "company_stopped" });
      expect(await снять(), "остановленной отчёт отдаётся, цифры те же").toEqual(до);
    });

    test("финансовое не кешируется: у ответа ручки и у выгрузки «Cache-Control: no-store»", async ({ request }) => {
      const headers = cookieHeader(staffId.admin);
      const j = await request.get(`${base}${API_URL}`, { headers });
      expect(j.status()).toBe(200);
      expect(j.headers()["cache-control"], "ответ ручки").toBe("no-store");
      const c = await request.get(`${base}${API_URL}?format=csv`, { headers });
      expect(c.status()).toBe(200);
      expect(c.headers()["cache-control"], "выгрузка для акта").toBe("no-store");
      for (const q of ["", "?format=csv"]) {   // и отказ не кешируется
        const r = await request.get(`${base}${API_URL}${q}`, { headers: cookieHeader(staffId.agent) });
        expect(r.status(), `отказ агенту ${q}`).toBe(403);
        expect(r.headers()["cache-control"], `отказ агенту ${q}`).toBe("no-store");
      }
    });
  });

  for (const [w, h] of [[375, 667], [768, 1024], [1600, 900], [1920, 1080]] as const) {
    test.describe(`ширина ${w}`, () => {
      test.use({ viewport: { width: w, height: h } });

      test("надписи, итоги и три строки офисов; страница не шире экрана, всё целиком в окне по ширине; кадр в отчёт", async ({ page, context }, testInfo: TestInfo) => {
        const oshibki: string[] = [];
        page.on("pageerror", (e) => oshibki.push(e.message.slice(0, 140)));
        await otkryt(page, context);
        const нет: string[] = [];
        for (const надпись of MAKET_SOVPADAET) {
          const loc = надпись === "С" ? polyaS(page) : надпись === "По" ? polyaPo(page) : page.getByText(надпись, { exact: true }).locator("visible=true").first();
          if (!(await loc.isVisible().catch(() => false))) нет.push(надпись);
        }
        expect(нет, "надписей макета нет на экране").toEqual([]);
        await expect(page.getByRole("heading", { level: 1, name: "Отчёт для акта", exact: true })).toBeVisible();
        await expect(page.getByRole("heading", { level: 2, name: `${ddmmyyyy(`${moscowToday().slice(0, 8)}01`)} – ${ddmmyyyy(moscowToday())}` })).toBeVisible();
        await expect(page.getByText("Планировок 12, продлений 1, списано из пакета 13.")).toBeVisible();
        const строки = page.getByRole("region", { name: "Итоги" }).getByRole("listitem");
        await expect(строки).toHaveCount(3);
        await expect(строки.nth(0)).toContainText("Север");
        await expect(строки.nth(1)).toContainText("Центр");
        await expect(строки.nth(1)).toContainText("Сайт, основной");
        await expect(строки.nth(1)).toContainText("Планировок 6 · продлений 1");
        await expect(строки.nth(2)).toContainText("без офиса");
        await expect(строки.nth(2)).toContainText("ключ не указан");
        await expect(строки.nth(2)).toContainText("Планировок 2");
        await expect(строки.nth(2)).not.toContainText("продлений");
        await expect(soobshenie(page), "сообщений об ошибке при списке нет").toHaveCount(0);
        await expect(pokazat(page)).toBeEnabled();
        expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), "прокрутка вбок, px").toBeLessThanOrEqual(1);
        // Прокрутки страницы мало: контейнер может прятать лишнее, не давая прокрутки, — поэтому главные элементы должны целиком лежать в окне по ширине.
        for (const [имя, loc] of [["«Показать»", pokazat(page)], ["«Скачать для акта»", skachat(page)], ["поле «С»", polyaS(page)], ["поле «По»", polyaPo(page)], ["список офисов", page.getByRole("region", { name: "Итоги" }).getByRole("list")]] as const) {
          const b = (await loc.boundingBox())!;
          expect(b.x, `${имя}: левый край, px`).toBeGreaterThanOrEqual(-1);
          expect(b.x + b.width, `${имя}: правый край (окно ${w} px)`).toBeLessThanOrEqual(w + 1);
        }
        expect(oshibki, "ошибки страницы (не запросов)").toEqual([]);
        const кадр = await page.screenshot({ fullPage: true, path: testInfo.outputPath(`otchet-spisok-${w}.png`) });
        await testInfo.attach(`otchet-spisok-${w}`, { body: кадр, contentType: "image/png" });
      });

      // Правило 4 макетов (maket-vse/gajdlajn-ekrana.md): цель нажатия ≥ 44 px на 375 и 768 (на ПК ≥ 24).
      test("цели нажатия: «Показать», «Скачать для акта» и поля дат — ≥ 44 px на телефоне и планшете (на ПК ≥ 24)", async ({ page, context }) => {
        // Известный дефект экрана (как в Z3108/Z3159/Z3330): общее правило 44 px (components/base/celi44.ts) включается только до 640 px, на планшете 768 кнопка и поля по 40 px.
        // Пока не починено — тест обязан падать; починят — он покраснеет и напомнит снять эту строку.
        test.fail(w === 768, "на ширине 768 «Показать» 101×40 и поля «С», «По» 366×40 px: правило 44 px включено только на max-sm (≤640)");
        await otkryt(page, context);
        const мин = w < 1024 ? 44 : 24;
        const малы: string[] = [];
        for (const [имя, loc] of [["«Показать»", pokazat(page)], ["«Скачать для акта»", skachat(page)], ["поле «С»", polyaS(page)], ["поле «По»", polyaPo(page)]] as const) {
          await loc.scrollIntoViewIfNeeded();
          const b = (await loc.boundingBox())!;
          if (b.height < мин - 0.5 || b.width < мин - 0.5) малы.push(`${имя}: ${Math.round(b.width)}×${Math.round(b.height)}`);
        }
        expect(малы, `цели меньше ${мин} px`).toEqual([]);
      });

      // Название офиса и подпись ключа читаются целиком: слово не рвётся по буквам («Сев/ер», «без/оф/иса»), строк не больше двух.
      // Только прокрутка вбок это не ловит: у названий `break-words`, и в узкой колонке они переносятся посреди слова, не раздвигая страницу.
      test("строки офисов: название и ключ не рвутся по буквам и занимают не больше двух строк", async ({ page, context }) => {
        // Дефект на 768 закрыт (Z4605 по макету Z4600, пункт 1): до 1024 px строка в два яруса (`lg:flex-row`, колонка цифр `lg:w-72`), поэтому название занимает всю ширину;
        // раньше с 640 px строка шла в ряд, а при боковом меню на 768 на название оставалось около 30 px. Снятый здесь `test.fail` больше не нужен.
        await otkryt(page, context);
        const строки = await page.getByRole("region", { name: "Итоги" }).getByRole("listitem").all();
        expect(строки, "строк офисов").toHaveLength(3);
        const плохие: string[] = [];
        for (const li of строки) {
          const р = await li.evaluate((el) => {
            const out: string[] = [];
            for (const p of Array.from(el.querySelectorAll("div > p"))) {
              const cs = getComputedStyle(p);
              const текст = (p.textContent ?? "").trim();
              const пробник = document.createElement("span");   // самое длинное слово в одну строку: шире колонки — значит, его порвут
              пробник.style.cssText = `position:absolute;visibility:hidden;white-space:nowrap;font:${cs.font};letter-spacing:${cs.letterSpacing}`;
              пробник.textContent = текст.split(/\s+/).sort((a, b) => b.length - a.length)[0] ?? "";
              document.body.appendChild(пробник);
              const словоШирина = пробник.getBoundingClientRect().width;
              пробник.remove();
              const строкВсего = Math.round(p.getBoundingClientRect().height / (parseFloat(cs.lineHeight) || 20));
              if (словоШирина > p.clientWidth + 1) out.push(`«${текст.slice(0, 24)}»: слово ${Math.round(словоШирина)} px в колонке ${p.clientWidth} px`);
              else if (строкВсего > 2) out.push(`«${текст.slice(0, 24)}»: ${строкВсего} строк`);
            }
            return out;
          });
          плохие.push(...р);
        }
        expect(плохие, "названия и ключи рвутся или длиннее двух строк").toEqual([]);
      });

      // Макет Z4600, пункт 1: до 1024 px строка офиса в два яруса — название сверху, цифры под ним слева; в одну строку с цифрами справа — только от 1024 px.
      test("раскладка строки офиса: до 1024 px цифры под названием слева, от 1024 px — справа в своей колонке", async ({ page, context }) => {
        await otkryt(page, context);
        const строки = await page.getByRole("region", { name: "Итоги" }).getByRole("listitem").all();
        expect(строки, "строк офисов").toHaveLength(3);
        const плохие: string[] = [];
        for (const li of строки) {
          const названиеБлок = li.locator("div").first();
          const цифры = li.locator("p").last();
          const a = (await названиеБлок.boundingBox())!;
          const c = (await цифры.boundingBox())!;
          const имя = ((await li.locator("p").first().textContent()) ?? "").trim().slice(0, 20);
          if (w < 1024) {
            if (c.y < a.y + a.height - 1) плохие.push(`«${имя}»: цифры не под названием (y ${Math.round(c.y)} < низ названия ${Math.round(a.y + a.height)})`);
            if (Math.abs(c.x - a.x) > 2) плохие.push(`«${имя}»: цифры не слева под названием (x ${Math.round(c.x)} против ${Math.round(a.x)})`);
            const выравн = await цифры.evaluate((el) => getComputedStyle(el).textAlign);
            if (!["start", "left"].includes(выравн)) плохие.push(`«${имя}»: цифры выровнены «${выравн}», в макете слева`);
            if (Math.abs(c.width - a.width) > 1) плохие.push(`«${имя}»: полоса цифр ${Math.round(c.width)} px, должна занимать ширину названия ${Math.round(a.width)} px (узкая колонка 288 px — только от 1024)`);
            const строка = (await li.boundingBox())!;   // на 768 слева боковое меню, поэтому ширину строки берём у самой строки, а не у окна
            if (a.width < строка.width - 33) плохие.push(`«${имя}»: название уже строки (${Math.round(a.width)} px при строке ${Math.round(строка.width)}, поля 2×16)`);
          } else {
            if (c.x < a.x + a.width - 1) плохие.push(`«${имя}»: цифры не правее названия (x ${Math.round(c.x)} < край названия ${Math.round(a.x + a.width)})`);
            // на экранах от 1920 px страница увеличена через CSS zoom (app/globals.css, --screen-zoom), поэтому 288 px макета меряем пробной полоской внутри страницы
            const колонка = await page.evaluate(() => {
              const z = document.createElement("div");
              z.style.cssText = "position:absolute;visibility:hidden;width:288px;height:1px";
              document.body.appendChild(z);
              const w288 = z.getBoundingClientRect().width;
              z.remove();
              return w288;
            });
            if (Math.abs(c.width - колонка) > 1) плохие.push(`«${имя}»: колонка цифр ${Math.round(c.width)} px, в макете 288 px (на этом экране это ${Math.round(колонка)} px)`);
            // центр названия — по двум его строкам текста (у блока снизу есть внешний отступ, он сдвигает середину блока)
            const p1 = (await li.locator("p").first().boundingBox())!;
            const p2 = (await li.locator("p").nth(1).boundingBox())!;
            const серединаТекста = (p1.y + p2.y + p2.height) / 2;
            if (Math.abs(c.y + c.height / 2 - серединаТекста) > 4) плохие.push(`«${имя}»: цифры не по центру строки по высоте (центр цифр ${Math.round(c.y + c.height / 2)}, центр текста названия ${Math.round(серединаТекста)})`);
          }
        }
        expect(плохие, "раскладка строк офисов").toEqual([]);
      });

      test("ничто не лежит поверх кнопок и полей; у каждой кнопки и ссылки есть имя", async ({ page, context }) => {
        await otkryt(page, context);
        const закрыты: string[] = [];
        for (const [имя, loc] of [["Показать", pokazat(page)], ["Скачать для акта", skachat(page)], ["С", polyaS(page)], ["По", polyaPo(page)]] as const) {
          await loc.evaluate((el) => el.scrollIntoView({ block: "center" }));   // в центр окна: иначе поле уезжает под липкую шапку, и это не дефект поля
          const ok = await loc.evaluate((el) => {
            const r = el.getBoundingClientRect();
            const top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
            return !top || el === top || el.contains(top) || top.contains(el) ? null : `${top.tagName.toLowerCase()}.${String(top.className).slice(0, 50)} «${(top.textContent ?? "").trim().slice(0, 20)}» y=${Math.round(top.getBoundingClientRect().y)} h=${Math.round(top.getBoundingClientRect().height)}; поле y=${Math.round(r.y)}`;
          });
          if (ok) закрыты.push(`${имя} ← ${ok}`);
        }
        expect(закрыты, "закрыты другими элементами").toEqual([]);
        const без: string[] = [];
        for (const el of await page.locator("main button:visible, main a:visible").all()) {
          const имя = await el.evaluate((n) => (n.getAttribute("aria-label") || n.textContent || "").trim());
          if (!имя) без.push(await el.evaluate((n) => n.outerHTML.slice(0, 80)));
        }
        expect(без, "кнопки и ссылки без имени").toEqual([]);
      });
    });
  }

  test.describe("действия состояния (1600)", () => {
    test.use({ viewport: { width: 1600, height: 900 } });

    test("в боковом меню «Отчёт» — единственный текущий пункт", async ({ page, context }) => {
      await otkryt(page, context);
      const меню = page.getByRole("navigation", { name: "Разделы кабинета" });
      const текущий = меню.locator('[aria-current="page"]');
      await expect(текущий).toHaveCount(1);
      await expect(текущий).toHaveText("Отчёт");
    });

    test("по умолчанию период — с первого числа текущего месяца по сегодня (по Москве)", async ({ page, context }) => {
      await otkryt(page, context);
      await expect(polyaS(page)).toHaveValue(`${moscowToday().slice(0, 8)}01`);
      await expect(polyaPo(page)).toHaveValue(moscowToday());
    });

    test("«Показать» за май 2026: заголовок периода, итоги 1 · 0 · 1 и одна строка «Центр»; чужие и сегодняшние списания не попадают", async ({ page, context }) => {
      await otkryt(page, context);
      await pokazatZa(page, OLD.from, OLD.to);
      await expect(page.getByRole("heading", { level: 2, name: "01.05.2026 – 31.05.2026" })).toBeVisible();
      await expect(page.getByText("Планировок 1, продлений 0, списано из пакета 1.")).toBeVisible();
      const строки = page.getByRole("region", { name: "Итоги" }).getByRole("listitem");
      await expect(строки).toHaveCount(1);
      await expect(строки.first()).toContainText("Центр");
      await expect(page.getByText("Чужой офис")).toHaveCount(0);
    });

    test("период без списаний: «За этот период планировок нет» и «Выберите другие даты.»; выгрузка остаётся", async ({ page, context }) => {
      await otkryt(page, context);
      await pokazatZa(page, "2020-01-01", "2020-01-31");
      await expect(page.getByText("За этот период планировок нет")).toBeVisible();
      await expect(page.getByText("Выберите другие даты.")).toBeVisible();
      await expect(page.getByText("Планировок 0, продлений 0, списано из пакета 0.")).toBeVisible();
      await expect(skachat(page)).toBeVisible();
    });

    test("неверные даты («С» позже «По», период больше года): сообщение, «Показать» не нажимается, прежний итог не пропадает", async ({ page, context }) => {
      await otkryt(page, context);
      for (const [a, b] of [["2026-06-01", "2026-05-01"], ["2024-01-01", "2026-01-01"]] as const) {
        await polyaS(page).fill(a);
        await polyaPo(page).fill(b);
        await expect(soobshenie(page)).toHaveText("Проверьте даты: «С» не позже «По», период — не больше года.");
        await expect(pokazat(page)).toBeDisabled();
        await expect(page.getByText("Планировок 12, продлений 1, списано из пакета 13.")).toBeVisible();
      }
      await polyaS(page).fill(OLD.from);
      await polyaPo(page).fill(OLD.to);
      await expect(soobshenie(page)).toHaveCount(0);
      await expect(pokazat(page)).toBeEnabled();
    });

    test("граница года на экране: период 200 и ровно 366 дней не блокирует «Показать», 367 дней — блокирует с сообщением", async ({ page, context }) => {
      await otkryt(page, context);
      for (const [a, b] of [["2026-01-01", "2026-07-19"], ["2025-01-01", "2026-01-01"]] as const) {   // 200 и 366 дней включительно
        await polyaS(page).fill(a);
        await polyaPo(page).fill(b);
        await expect(soobshenie(page), `${a}…${b}`).toHaveCount(0);
        await expect(pokazat(page), `${a}…${b}`).toBeEnabled();
      }
      await polyaS(page).fill("2025-01-01");
      await polyaPo(page).fill("2026-01-02");   // 367 дней
      await expect(soobshenie(page)).toHaveText("Проверьте даты: «С» не позже «По», период — не больше года.");
      await expect(pokazat(page)).toBeDisabled();
    });

    test("«Скачать для акта»: ссылка на выгрузку именно за показанный период, файл открывается под тем же входом и совпадает с цифрами на экране", async ({ page, context }) => {
      await otkryt(page, context);
      await pokazatZa(page, OLD.from, OLD.to);
      await expect(page.getByText("Планировок 1, продлений 0, списано из пакета 1.")).toBeVisible();
      const href = (await skachat(page).getAttribute("href"))!;
      expect(href).toBe(`${API_URL}?from=${OLD.from}&to=${OLD.to}&format=csv`);
      await expect(skachat(page)).toHaveAttribute("download", "");
      const r = await context.request.get(`${base}${href}`);
      expect(r.status()).toBe(200);
      expect(await r.text()).toContain("Итого;;1;0;1");
    });

    test("вход кончился, пока страница открыта: ручка ответила 401 на «Показать» — экран уводит на вход, а не оставляет ошибку или старые цифры", async ({ page, context }) => {
      await otkryt(page, context);
      let ответов401 = 0;
      await page.route((u) => u.pathname === API_URL, async (route) => {
        ответов401 += 1;
        await route.fulfill({ status: 401, contentType: "application/json", body: JSON.stringify({ error: "unauthorized" }) });
      });
      // Смотрим сам переход на вход: вошедшего (у теста кука годная) страница входа тут же отправляет дальше, и в конце адрес уже не «/lk/vhod».
      const наВход = page.waitForRequest((q) => q.isNavigationRequest() && new URL(q.url()).pathname === "/lk/vhod", { timeout: 15_000 });
      await pokazatZa(page, OLD.from, OLD.to);
      await наВход;
      expect(ответов401, "ручку спросили и она отказала (401)").toBeGreaterThan(0);
    });

    test("клавиатура: Tab доходит до «Показать», у кнопки виден контур или кольцо фокуса; подписи полей читаются (С, По)", async ({ page, context }) => {
      await otkryt(page, context);
      await page.locator("body").click({ position: { x: 1, y: 1 } });
      let нашли = false;
      for (let i = 0; i < 40 && !нашли; i++) {
        await page.keyboard.press("Tab");
        нашли = await page.evaluate(() => (document.activeElement?.textContent ?? "").trim() === "Показать");
      }
      expect(нашли, "Tab дошёл до «Показать»").toBe(true);
      // Сравниваем вид кнопки В фокусе и ПОСЛЕ снятия фокуса: тень у главной кнопки есть всегда, значит сама по себе она кольцом не считается.
      const вид = () => page.evaluate(() => {
        const cs = getComputedStyle(document.activeElement as HTMLElement);
        return { outline: `${cs.outlineStyle}|${cs.outlineWidth}|${cs.outlineColor}`, shadow: cs.boxShadow };
      });
      await page.waitForTimeout(400);   // у кнопки плавные переходы (duration-100): ждём, пока стиль установится
      const вФокусе = await вид();
      const имяКнопки = await page.evaluate(() => (document.activeElement as HTMLElement).textContent?.trim());
      expect(имяКнопки).toBe("Показать");
      await page.evaluate(() => (document.activeElement as HTMLElement).blur());
      await page.waitForTimeout(400);
      const безФокуса = await page.evaluate(() => {
        const b = [...document.querySelectorAll("button")].find((x) => (x.textContent ?? "").trim() === "Показать") as HTMLElement;
        const cs = getComputedStyle(b);
        return { outline: `${cs.outlineStyle}|${cs.outlineWidth}|${cs.outlineColor}`, shadow: cs.boxShadow };
      });
      // Кольцо есть, если виден контур (не «none», ширина от 2 px — как у кнопок сайта, а не тонкий контур браузера) или тень в фокусе отличается от тени без фокуса.
      const [стиль, ширина] = вФокусе.outline.split("|");
      const контурВиден = стиль !== "none" && parseFloat(ширина ?? "0") >= 2;
      const теньПоменялась = вФокусе.shadow !== безФокуса.shadow;
      expect(контурВиден || теньПоменялась, `кольцо фокуса у «Показать» (в фокусе: ${вФокусе.outline}; тень меняется: ${теньПоменялась})`).toBe(true);
      await expect(polyaS(page)).toBeVisible();
      await expect(polyaPo(page)).toBeVisible();
    });

    test("доступность: один заголовок первого уровня, области «Период» и «Итоги» названы, список офисов — список", async ({ page, context }) => {
      await otkryt(page, context);
      await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
      await expect(page.getByRole("region", { name: "Период" })).toBeVisible();
      await expect(page.getByRole("region", { name: "Итоги" }).getByRole("list")).toHaveCount(1);
    });

    // --- Расхождения работающего экрана с макетом (код не правим; причины — в сдаче) ---
    test.fixme("подпись под заголовком как в макете: «Списания по офисам — для сверки» (на экране под заголовком сразу карточка периода)", async ({ page, context }) => {
      await otkryt(page, context);
      await expect(page.getByText("Списания по офисам — для сверки", { exact: true })).toBeVisible();
    });

    test.fixme("пояснение периода как в макете: «Сколько списано из пакета за период» (на экране длинный абзац «Сколько планировок списано из пакета за период: готовые планировки и продления тура …»)", async ({ page, context }) => {
      await otkryt(page, context);
      await expect(page.getByText("Сколько списано из пакета за период", { exact: true })).toBeVisible();
    });

    test.fixme("итоги одной строкой как в макете: «Планировок 12 · продлений 1 · списано 13» (на экране «Планировок 12, продлений 1, списано из пакета 13.»)", async ({ page, context }) => {
      await otkryt(page, context);
      await expect(page.getByText("Планировок 12 · продлений 1 · списано 13", { exact: true })).toBeVisible();
    });

    test.fixme("строка офиса как в макете: «Офис «Центр»» и «через «Сайт, основной»» (на экране «Центр» и «Сайт, основной»); без офиса — «Без офиса» и «через «Загрузка из кабинета»» (на экране «без офиса» и «ключ не указан»)", async ({ page, context }) => {
      await otkryt(page, context);
      await expect(page.getByText("Офис «Центр»", { exact: true })).toBeVisible();
      await expect(page.getByText("через «Сайт, основной»").first()).toBeVisible();
      await expect(page.getByText("Без офиса", { exact: true })).toBeVisible();
      await expect(page.getByText("через «Загрузка из кабинета»")).toBeVisible();
    });

    test.fixme("блок «Покупатели за 14 дней» как в макете (визиты, повторные, переходы в магазин, график «Планировок по дням», «Считаем с …») — на экране «Отчёт для акта» его нет", async ({ page, context }) => {
      await otkryt(page, context);
      await expect(page.getByRole("heading", { level: 2, name: "Покупатели за 14 дней" })).toBeVisible();
      await expect(page.getByText("перехода в магазин")).toBeVisible();
    });

    test.fixme("кнопки «?» с подсказками, как в макете (3 штуки, например: «Готовые планировки и продления тура — каждое считается за одну. Сутки — по Москве.»); на экране пояснения сплошным текстом, кнопок «Подсказка» нет", async ({ page, context }) => {
      await otkryt(page, context);
      await expect(page.getByRole("button", { name: "Подсказка" })).toHaveCount(3);
    });

    test.fixme("меню сгруппировано как в макете: заголовки «Работа», «Деньги», «Справка» (на экране пункты партнёра идут плоским списком без заголовков: components/lk/menu.ts)", async ({ page, context }) => {
      await otkryt(page, context);
      const меню = page.getByRole("navigation", { name: "Разделы кабинета" });
      for (const g of ["Работа", "Деньги", "Справка"]) await expect(меню.getByText(g, { exact: true })).toBeVisible();
    });
  });
});
