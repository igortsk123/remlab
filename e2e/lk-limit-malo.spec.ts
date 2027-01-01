import postgres from "postgres";
import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { TRIAL_DB, TRIAL_ETAZHI_BASE, TRIAL_ETAZHI_OWN_KEY } from "./trial-env";
import { cleanupLkRoles, lkCookiesFor, LK_COMPANIES, seedLkRoles, type SeededLk } from "./fixtures/lk-roles";
import { cleanupLkMoney, LK_MONEY_PLAN, seedLkMoney, type LkMoneyPlan } from "./fixtures/lk-money";

// M6 «Лимит», состояние «Мало» (Z4239, план Астры №563, тип Б): НАСТОЯЩАЯ страница `/lk/limit` на настоящем сервере и в настоящей базе, без подставных ответов.
// Компания «Альфа» (вымышленная, метка e2e-lk-): пакет «Платный» на 10, списано 9 → остаток 1; открытый счёт на 50 планировок; списания в четыре разных дня.
// Всё, что видно на экране, сверяется с ответом источника `GET /api/lk/limit` (а тот — с журналом в базе), а не с числами из головы. Тот же набор — на 375 и 1440 px.
// Чтобы проверка отличала «Мало» от соседних состояний, в отдельных проверках остаток доводится до 0 («Закончился») и до 2 («Норма») — плашка и цвет полосы меняются.
// Сервер — тот же «второй» сервер e2e на тестовой базе (порт 3002, `TRIAL_OWN_KEY` из `trial-env.ts`); без `TEST_DATABASE_URL` проверки пропускаются, как у остальных на базе.

const B = TRIAL_ETAZHI_BASE;
const ENV = { ...process.env, TEST_DATABASE_URL: TRIAL_DB, TRIAL_OWN_KEY: TRIAL_ETAZHI_OWN_KEY } as NodeJS.ProcessEnv;
const PARTNER = LK_COMPANIES.alfa.id;
const WIDTHS = [375, 1440] as const;

/** Пакет 10, списано 9 в четыре дня (2 + 3 + 2 + 2), открытый счёт № E2E-ALFA-0017 на 50 по 100 ₽. Беты — как в общем плане (чтобы видеть: чужая компания не подмешивается). */
const PLAN_MALO: LkMoneyPlan = {
  alfa: {
    packs: [{ key: "a-paid", kind: "paid", qty: 10, priceRub: 199, ageDays: 9 }],
    jobs: [
      { key: "j1", pack: "a-paid", count: 2, outcome: "charged", ageHours: 200, by: "agent-full" },
      { key: "j2", pack: "a-paid", count: 3, outcome: "charged", ageHours: 120, by: "agent-full" },
      { key: "j3", pack: "a-paid", count: 2, outcome: "charged", ageHours: 40, by: "agent-full" },
      { key: "j4", pack: "a-paid", count: 2, outcome: "charged", ageHours: 3, by: "agent-full" },
    ],
    adjusts: [],
    invoices: [{ key: "inv-open", qty: 50, unitRub: 100, status: "open", no: "E2E-ALFA-0017", ageDays: 3 }],
  },
  beta: LK_MONEY_PLAN.beta,
};

type Api = { size: number; remaining: number; state: string; pack: string; mailSent: boolean; lowMail: boolean; days: { day: string; n: number }[]; request: { id: number; qty: number; sum: number; nomer: string | null } | null };

let pg: ReturnType<typeof postgres>;
let lk: SeededLk;

async function vojti(context: BrowserContext): Promise<void> {
  await context.addCookies(lkCookiesFor(B, lk.get("alfa", "admin").staffId, ENV));
}
async function istochnik(page: Page): Promise<Api> {
  const r = await page.request.get(`${B}/api/lk/limit`);
  expect(r.status()).toBe(200);
  return (await r.json()) as Api;
}
const ostatokIzZhurnala = async (): Promise<number> => Number((await pg`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${PARTNER}`)[0]!.n);
async function otkryt(page: Page): Promise<void> {
  await page.goto(`${B}/lk/limit`);
  await expect(page.getByRole("heading", { level: 1, name: "Лимит" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 2, name: /Пакет «Платный»/ })).toBeVisible();
}
const plashka = (page: Page, text: string) => page.getByRole(text === "Пакет закончился" ? "alert" : "status").filter({ hasText: text });
const polosa = (page: Page) => page.getByRole("region", { name: "Пакет" }).getByRole("progressbar", { name: "Осталось в пакете" });

test.describe.configure({ mode: "serial" });
test.skip(!TRIAL_DB, "нужна тестовая база (TEST_DATABASE_URL)");

test.beforeAll(async () => {
  pg = postgres(TRIAL_DB!, { max: 2, onnotice: () => undefined });
  lk = await seedLkRoles(pg, ENV);
});
test.beforeEach(async () => {
  await pg`delete from partner_webhook_outbox where partner_id = ${PARTNER}`;
  await seedLkMoney(pg, lk, { plan: PLAN_MALO, env: ENV });
  // договор в карточке есть — «Пополнить» активна (без него экран честно показывает «счёт по договору», это другое состояние)
  await pg`update partners set contract_no = 'E2E-4239', contract_date = '2026-12-01' where id = ${PARTNER}`;
  // письмо «осталось мало» ушло (так пишет отправщик писем после остатка ≤ 15 %): экран говорит «Мы написали вам на почту» только при такой строке
  await pg`insert into partner_webhook_outbox (event_id, partner_id, type, payload, status, mail_status)
    values (${"e2e-z4239-low"}, ${PARTNER}, 'limit.low', ${pg.json({ remaining: 1 })}, 'no_url', 'sent')`;
});
test.afterAll(async () => {
  if (!pg) return;
  await pg`delete from partner_webhook_outbox where partner_id = ${PARTNER}`;
  await cleanupLkMoney(pg, ENV);
  await cleanupLkRoles(pg, ENV);
  await pg.end();
});

for (const w of WIDTHS) {
  test.describe(`«Мало» на настоящих данных · ${w} px`, () => {
    test.use({ viewport: { width: w, height: w <= 375 ? 667 : 900 } });

    test("экран показывает то, что отдаёт источник: остаток 1 из 10, полоса 10 % жёлтая, счёт, 14 дней", async ({ page, context }, info) => {
      await vojti(context);
      await otkryt(page);
      const api = await istochnik(page);
      // источник = журнал в базе: настоящие данные, а не подставные
      expect(await ostatokIzZhurnala()).toBe(1);
      expect(api).toMatchObject({ size: 10, remaining: 1, state: "low", pack: "paid", lowAt: 1 });
      expect(api.days.reduce((s, x) => s + x.n, 0)).toBe(9);

      const mala = plashka(page, "Пакет почти закончился");
      await expect(mala).toContainText("Осталось 1 из 10.");
      expect(api.mailSent).toBe(true);
      await expect(mala).toContainText("Осталось 1 из 10. Мы написали вам на почту.");
      await expect(mala.getByRole("button", { name: "Пополнить", exact: true })).toBeEnabled();
      await expect(page.getByRole("alert").filter({ hasText: "Пакет закончился" })).toHaveCount(0);

      const paket = page.getByRole("region", { name: "Пакет" });
      await expect(paket).toContainText(/осталось из\s+10/);
      await expect(paket).toContainText("потрачено 9");
      await expect(polosa(page)).toHaveAttribute("aria-valuenow", "10");
      await expect(polosa(page).locator("> div")).toHaveAttribute("style", /width:\s*10%/);
      expect(await polosa(page).locator("> div").getAttribute("class"), "полоса «Мало» — предупреждающего цвета").toContain("warning");

      expect(api.request).not.toBeNull();
      await expect(paket).toContainText(new RegExp(`Счёт № ${api.request!.nomer} на 50\\s+планировок \\(5\\s000\\s₽\\)`));
      await expect(page.getByRole("link", { name: /Скачать счёт/ })).toHaveAttribute("href", `/api/lk/limit/invoice/${api.request!.id}`);

      await expect(page.getByRole("heading", { level: 2, name: "Последние 14 дней · всего 9" })).toBeVisible();
      await expect(page.getByRole("img", { name: `Планировок по дням за 14 дней: ${api.days.map((x) => x.n).join(", ")}` })).toBeVisible();
      await expect(page.getByText(/Мало\s+—\s+осталось 1 и меньше/)).toBeVisible();
      await expect(page.getByText("Условная компания")).toHaveCount(0);   // чужих «условных» данных макета на экране нет

      // нет горизонтальной прокрутки на этой ширине
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
      await page.screenshot({ path: info.outputPath(`limit-malo-${w}.png`), fullPage: true });
    });
  });
}

test.describe("«Мало» отличается от соседних состояний · 1440 px", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("остаток 0 → «Пакет закончился» (ошибка), плашки «почти» нет", async ({ page, context }) => {
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${PARTNER}, 'reserve', -1, 'e2e-z4239-last')`;
    await vojti(context);
    await otkryt(page);
    expect((await istochnik(page)).remaining).toBe(0);
    await expect(plashka(page, "Пакет закончился")).toBeVisible();
    await expect(plashka(page, "Пакет почти закончился")).toHaveCount(0);
    await expect(polosa(page)).toHaveAttribute("aria-valuenow", "0");
    expect(await polosa(page).locator("> div").getAttribute("class")).not.toContain("warning");
  });

  test("остаток 2 → «Норма»: плашки нет, полоса не жёлтая", async ({ page, context }) => {
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, note) values (${PARTNER}, 'adjust', 1, 'e2e Z4239: остаток 2')`;
    await vojti(context);
    await otkryt(page);
    const api = await istochnik(page);
    expect(api).toMatchObject({ remaining: 2, state: "active" });
    await expect(plashka(page, "Пакет почти закончился")).toHaveCount(0);
    await expect(plashka(page, "Пакет закончился")).toHaveCount(0);
    // +1 «корректировкой» — тоже начисление, размер пакета по журналу стал 11: полоса — доля остатка от него (2 из 11 → 18 %), а не от 10
    expect(api.size).toBe(11);
    await expect(polosa(page)).toHaveAttribute("aria-valuenow", "18");
    expect(await polosa(page).locator("> div").getAttribute("class")).not.toContain("warning");
  });

  test("чужая компания не подмешивается: у Беты свой остаток, Альфа видит свой 1", async ({ page, context }) => {
    await vojti(context);
    await otkryt(page);
    const beta = Number((await pg`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${LK_COMPANIES.beta.id}`)[0]!.n);
    expect(beta).not.toBe(1);
    expect((await istochnik(page)).remaining).toBe(1);
  });

  test("без входа страница ведёт на вход, ручка отвечает 401 (настоящих данных не видно)", async ({ page }) => {
    const r = await page.request.get(`${B}/api/lk/limit`);
    expect(r.status()).toBe(401);
    await page.goto(`${B}/lk/limit`);
    await expect(page).toHaveURL(/\/lk\/vhod/);
  });
});
