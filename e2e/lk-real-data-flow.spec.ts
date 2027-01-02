import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";
import { ADMIN_COOKIE } from "../lib/admin/session";
import { LK_COOKIE } from "../lib/lk/session";
import { E2E_OWN_KEY, seedLkRoles } from "./fixtures/lk-roles";
import { startOwnServer, type OwnServer } from "./lk/support/own-server";

// Z4666 · план Астры №990 (3.8 «Проверить настоящий путь от магазина до квартиры и обратно»): ПОВТОРЯЕМЫЙ проход по настоящим данным стенда.
// Путь одним взглядом: вход партнёра → задание в списке → «Ссылка покупателя» (адрес тура открывается у чужого человека без входа) → «История» (что куплено и списано)
// → Админ: магазин → карточка товара → «назад» в тот же магазин. Проход читает и нажимает, ничего не создаёт, не покупает и не удаляет; секретов не печатает.
//
// Два режима, один и тот же проход (`defineFlow`):
//  1. СТЕНД (настоящие данные) — ЗАПУСК ТОЛЬКО ПОСЛЕ РАЗРЕШЕНИЯ ДИРЕКТОРА. Директор выставляет (имена, не значения; в отчёт и кадры значения не попадают):
//       LK_REAL_RUN=da            — разрешение на запуск (без него спека пропускается, даже если всё остальное задано);
//       LK_REAL_BASE_URL          — адрес стенда (не прод-владельца без кнопки владельца);
//       LK_REAL_PARTNER_COOKIE    — значение куки `lk_partner` сотрудника компании, у которой есть хотя бы одно готовое задание;
//       LK_REAL_ADMIN_COOKIE      — значение куки `lk_admin` (вход в Админ);
//       LK_REAL_SHOP              — номер магазина в «Магазины» (например 101), у которого есть хотя бы один товар в списке.
//     Запуск: `LK_REAL_RUN=da LK_REAL_BASE_URL=… pnpm exec playwright test e2e/lk-real-data-flow.spec.ts`. Без любой из переменных — SKIPPED с перечнем недостающих имён.
//  2. САМОПРОВЕРКА на пустой базе собственного сервера (e2e/lk/support/own-server.ts, нужна `TEST_DATABASE_URL` — ПУСТАЯ PostgreSQL; стенд не трогается): база
//     наполняется выдуманными данными (компания Альфа, одно готовое задание, строки истории; каталог — снимок tests/fixtures/magaziny, магазин 900001), и тот же проход
//     идёт по ней. Это доказывает, что сама спека отличает правильный путь от сломанного: поломка входа, ссылки или возврата из товара её краснит.

const SHOP_OWN = "900001";
const JOB_SHORT = "R-1001";
const jobId = (s: string): string => `${s}e2elkrealflow`.padEnd(22, "x");
const COOKIES_SEEN = "e2e/cookies-seen.json";   // баннер cookie закрыт — не перекрывает кнопки (как у остальных спек)

type Target = {
  base: string;
  partnerCookie: string;   // значение `lk_partner`
  adminCookie: string;     // значение `lk_admin`
  shop: string;
  /** Известные значения выдуманных данных (режим самопроверки); на стенде их нет — проверяется только то, что есть на экране. */
  known?: { jobNumber: string };
};

const STAND_VARS = ["LK_REAL_RUN", "LK_REAL_BASE_URL", "LK_REAL_PARTNER_COOKIE", "LK_REAL_ADMIN_COOKIE", "LK_REAL_SHOP"] as const;
const standMissing = (env: NodeJS.ProcessEnv = process.env): string[] => STAND_VARS.filter((n) => !env[n] || (n === "LK_REAL_RUN" && env[n] !== "da"));

async function ctx(browser: Browser, t: Target, cookies: "none" | "partner" | "admin"): Promise<BrowserContext> {
  const c = await browser.newContext({ storageState: COOKIES_SEEN, baseURL: t.base, permissions: ["clipboard-read", "clipboard-write"] });
  if (cookies === "partner") await c.addCookies([{ name: LK_COOKIE, value: t.partnerCookie, url: t.base }]);
  if (cookies === "admin") await c.addCookies([{ name: ADMIN_COOKIE, value: t.adminCookie, url: t.base }]);
  return c;
}

const linkButtons = (page: Page) => page.getByRole("button", { name: /^Скопировать ссылку покупателя / }).locator("visible=true");

/** Один проход. Состояние между шагами (адрес ссылки, название товара) — в `mem`; шаги идут по порядку (serial). */
function defineFlow(target: () => Target): void {
  test.describe.configure({ mode: "serial" });
  const mem: { number?: string; tour?: string; product?: string } = {};

  test("1. вход партнёра: без входа «Задания» не открываются (уводит на вход), со входом — открываются", async ({ browser }) => {
    const t = target();
    const anon = await ctx(browser, t, "none");
    const p0 = await anon.newPage();
    await p0.goto("/lk/zadaniya");
    await expect(p0, "без входа кабинет должен увести на вход").toHaveURL(/\/lk\/vhod/);
    await anon.close();
    const c = await ctx(browser, t, "partner");
    const p = await c.newPage();
    await p.goto("/lk/zadaniya");
    await expect(p, "с входом партнёра остаёмся в «Заданиях»").toHaveURL(/\/lk\/zadaniya/);
    await expect(p.locator('table[aria-label="Задания"]').or(p.locator('section[aria-label^="Задание "]').first()).first(), "список заданий показан").toBeAttached();
    await c.close();
  });

  test("2. задание: в списке есть готовое задание с кнопкой «Ссылка покупателя»", async ({ browser }) => {
    const t = target();
    const c = await ctx(browser, t, "partner");
    const p = await c.newPage();
    await p.goto("/lk/zadaniya");
    const first = linkButtons(p).first();
    await expect(first, "у компании нет ни одного готового задания со ссылкой покупателя — проходу нечего проверять").toBeVisible({ timeout: 30_000 });
    const name = (await first.getAttribute("aria-label")) ?? "";
    mem.number = name.replace(/^Скопировать ссылку покупателя /, "").trim();
    expect(mem.number, "номер задания на кнопке").not.toBe("");
    if (t.known) expect(mem.number, "номер задания — тот, что заведён в самопроверке").toBe(t.known.jobNumber);
    await c.close();
  });

  test("3. ссылка покупателя: кнопка кладёт в буфер адрес тура этого задания, и тур открывается у человека без входа", async ({ browser }) => {
    const t = target();
    const c = await ctx(browser, t, "partner");
    const p = await c.newPage();
    await p.goto("/lk/zadaniya");
    const btn = p.getByRole("button", { name: `Скопировать ссылку покупателя ${mem.number}` }).locator("visible=true");
    await btn.click();
    await expect(btn, "на кнопке «Скопировано»").toContainText("Скопировано");
    const clip = await p.evaluate(() => navigator.clipboard.readText());
    expect(clip, "в буфере адрес тура").toMatch(/\/try\/[A-Za-z0-9_-]+\/tour/);
    mem.tour = clip;
    if (t.known) expect(clip, "адрес тура именно этого задания").toContain(`/try/${jobId(t.known.jobNumber)}/tour`);
    await c.close();
    const buyer = await ctx(browser, t, "none");   // покупатель: ни куки партнёра, ни входа
    const bp = await buyer.newPage();
    const r = await bp.goto(new URL(new URL(clip).pathname + new URL(clip).search, t.base).toString());
    // на стенде тур обязан открыться (< 400). В самопроверке у выдуманного задания нет выложенных файлов тура — там страница-заглушка тура (404/410), но не сбой сервера и не вход кабинета
    if (t.known) expect(r?.status(), "тур отвечает своей страницей, не сбоем сервера").toBeLessThan(500);
    else expect(r?.status(), "тур по ссылке открывается без входа").toBeLessThan(400);
    await expect(bp, "покупателя не уводят на вход кабинета").not.toHaveURL(/\/lk\/vhod/);
    await buyer.close();
  });

  test("4. история: «История» открывается, в ней строки пакета и остаток", async ({ browser }) => {
    const t = target();
    const c = await ctx(browser, t, "partner");
    const p = await c.newPage();
    await p.goto("/lk/istoriya");
    await expect(p.getByRole("heading", { level: 1, name: "История" })).toBeVisible({ timeout: 30_000 });
    await expect(p.getByText(/Сейчас в пакете: \d+/), "остаток по пакету показан").toBeVisible({ timeout: 30_000 });
    if (t.known) {
      // заведено: пакет +10 и резерв −1 по заданию → «Сейчас в пакете: 9»
      await expect(p.getByText("Сейчас в пакете: 9")).toBeVisible();
    }
    await c.close();
  });

  test("5. карточка товара и обратно: из списка магазина — в карточку, «назад» ведёт в тот же магазин, список на месте", async ({ browser }) => {
    const t = target();
    const c = await ctx(browser, t, "admin");
    const p = await c.newPage();
    const shopUrl = `/admin/magaziny/${t.shop}`;
    await p.goto(shopUrl);
    const row = p.locator(`a[href^="${shopUrl}/tovar/"]`).locator("visible=true").first();
    await expect(row, "в списке магазина есть товар").toBeVisible({ timeout: 60_000 });
    mem.product = ((await row.innerText()) ?? "").trim().split("\n")[0]!.trim();
    await row.click();
    await expect(p, "открылась карточка товара").toHaveURL(new RegExp(`${shopUrl}/tovar/`));
    await expect(p.getByRole("heading", { level: 1 }).first(), "в карточке — название выбранного товара").toContainText(mem.product, { timeout: 30_000 });
    const back = p.locator(`a[href="${shopUrl}"]`).locator("visible=true").first();
    await expect(back, "в карточке есть «назад» в этот магазин").toBeVisible();
    await back.click();
    await expect(p, "«назад» вернул в тот же магазин, не на общий список магазинов").toHaveURL(new RegExp(`${shopUrl}(\\?.*)?$`));
    await expect(p.locator(`a[href^="${shopUrl}/tovar/"]`).locator("visible=true").first(), "список товаров на месте").toBeVisible({ timeout: 60_000 });
    await c.close();
  });
}

test.describe("настоящий путь · стенд (только после разрешения директора)", () => {
  const miss = standMissing();
  test.skip(miss.length > 0, `не заданы (или не разрешены) переменные стенда: ${miss.join(", ")} — запуск на стенде только после разрешения директора`);
  defineFlow(() => ({
    base: process.env.LK_REAL_BASE_URL!.replace(/\/+$/, ""),
    partnerCookie: process.env.LK_REAL_PARTNER_COOKIE!,
    adminCookie: process.env.LK_REAL_ADMIN_COOKIE!,
    shop: process.env.LK_REAL_SHOP!,
  }));
});

test.describe("настоящий путь · самопроверка на пустой базе собственного сервера", () => {
  test.skip(!process.env.TEST_DATABASE_URL, "нужна пустая тестовая база со схемой db/init в TEST_DATABASE_URL (самопроверка спеки; стенд не нужен)");
  let srv: OwnServer | null = null;
  let tg: Target | null = null;

  test.beforeAll(async () => {
    srv = await startOwnServer({ tag: "realflow", env: { TRIAL_OWN_KEY: E2E_OWN_KEY, CATALOG_SNAPSHOT_DIR: `${process.cwd()}/tests/fixtures/magaziny`, REMLAB_FAKE_AI: "1" } });
    const env = { ...process.env, TRIAL_OWN_KEY: E2E_OWN_KEY };
    const sql = srv.db.sql;
    const admin = (await seedLkRoles(sql, env)).get("alfa", "admin");
    const id = jobId(JOB_SHORT);
    await sql`insert into partner_limit_ledger (partner_id, kind, qty) values (${admin.companyId}, 'test', 10)`;
    await sql`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, partner_ref, partner_label, result, result_version, result_expires_at, created_at, created_by_staff_id)
      values (${id}, 'done', 'image/png', 10, ${admin.companyId}, ${"ref-" + JOB_SHORT}, 'Диван в гостиной', ${sql.json({ e2e: true } as never)}, 1, now() + interval '363 days', now(), ${admin.staffId})`;
    await sql`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${admin.companyId}, 'reserve', -1, ${id})`;
    tg = {
      base: srv.baseURL,
      partnerCookie: admin.cookie.slice(LK_COOKIE.length + 1),
      adminCookie: srv.cookieValue.slice(ADMIN_COOKIE.length + 1),
      shop: SHOP_OWN,
      known: { jobNumber: JOB_SHORT },
    };
  });
  test.afterAll(async () => { await srv?.stop(); });

  defineFlow(() => tg!);
});
