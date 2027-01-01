import { expect, test, type Page, type TestInfo } from "@playwright/test";
import postgres from "postgres";
import { ADMIN_COOKIE, signAdminToken } from "../../../lib/admin/session";
import { dbAction } from "../../../lib/admin/card-view";
import { editKeyHash } from "../../../lib/trial/edit-key";
import { BUYER_NOT_ACTIVE } from "../../../lib/admin/uploads-view";
import { NOT_ACTIVE_RESULT } from "../../../lib/admin/card-result";

// План Астры №485 (Z4222, M3 c-kartochka): блок «Результат» в НАСТОЯЩЕЙ карточке загрузки /admin/uploads/<id> — автор, состояние и доступный результат (тур).
// Данные настоящие: строки trial_jobs, trial_rebuilds (подтверждение агента), partners, partner_staff в ОДНОРАЗОВОЙ пустой базе (схема db/init) — их заводит этот файл
// (номера начинаются с «e2e-m3r-», ключ агента условный), после — удаляет. Страница ничего не подставляет: автор, статус, активация и адрес тура приходят из базы.
// Что проверяется здесь, а не в юнит-тесте: кнопка «Скопировать адрес тура» — «Скопировано ✓», адрес в буфере и запись в журнал просмотров (admin_audit_log);
// копировать не дали — поле «Адрес тура» с адресом; «Открыть тур» — новая вкладка и запись «открыл ссылку покупателя»; ссылка не активирована — без кнопок.
// Нужны (одни и те же у сервера и теста): DATABASE_URL — пустая тестовая база, TRIAL_OWN_KEY (≥ 32 знаков). Без них файл пропускается (в CI базы для e2e нет).

const DB = process.env.DATABASE_URL ?? "";
const KEY = process.env.TRIAL_OWN_KEY ?? "";
test.skip(!DB || KEY.length < 32, "нужны DATABASE_URL (пустая тестовая база) и TRIAL_OWN_KEY — см. шапку файла");
test.describe.configure({ timeout: 120_000 });

const RUN = Date.now().toString(36).slice(-5);
const ID = { aktiv: `e2e-m3r-aktiv-${RUN}`, neAktiv: `e2e-m3r-neakt-${RUN}`, otkryta: `e2e-m3r-otkr-${RUN}`, oshibka: `e2e-m3r-osh-${RUN}` };
const PARTNER = `e2e-m3r-p${RUN}`;
const AVTOR = "Условная Анна";

let pg: ReturnType<typeof postgres>;

test.beforeAll(async () => {
  pg = postgres(DB, { max: 2, onnotice: () => undefined });
  await pg`insert into partners (id, name) values (${PARTNER}, 'Условная компания')`;
  const [s] = await pg`insert into partner_staff (partner_id, email, role, name) values (${PARTNER}, ${`anna-${RUN}@e2e.invalid`}, 'admin', ${AVTOR}) returning id`;
  const job = async (id: string, o: { status?: string; key?: boolean; channel?: string | null; staff?: number | null }) => {
    await pg`insert into trial_jobs (id, status, partner_id, edit_key_hash, source_channel, created_by_staff_id, input_mime, input_bytes, result_expires_at, started_at, finished_at)
      values (${id}, ${o.status ?? "done"}, ${PARTNER}, ${o.key === false ? null : editKeyHash(`uslovnyj-klyuch-${id}`)}, ${o.channel ?? null}, ${o.staff ?? null},
        'image/png', 10, now() + interval '300 days', now() - interval '5 minutes', now() - interval '1 minute')`;
  };
  await job(ID.aktiv, { channel: "lk", staff: Number(s!.id) });
  await pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind, status, progress)
    values (${`e2e-m3r-rb-${RUN}`}, ${ID.aktiv}, ${`zapros-${RUN}-1`}, '[]'::jsonb, 1, 'edit', 'done', '{"confirm": true}'::jsonb)`;   // агент нажал «Подтвердить планировку»
  await job(ID.neAktiv, {});                                  // ключ агента есть, подтверждения нет; автора нет (задание без канала)
  await job(ID.otkryta, { key: false, channel: "api" });      // задание партнёра API — без ключа агента, тур открыт
  await job(ID.oshibka, { status: "failed", channel: "lk", staff: Number(s!.id) });
});

test.afterAll(async () => {
  if (!pg) return;
  const ids = Object.values(ID);
  await pg`delete from admin_audit_log where detail->>'job' in ${pg(ids)}`;
  await pg`delete from trial_rebuilds where job_id in ${pg(ids)}`;
  await pg`delete from trial_jobs where id in ${pg(ids)}`;
  await pg`delete from partner_staff where partner_id = ${PARTNER}`;
  await pg`delete from partners where id = ${PARTNER}`;
  await pg.end();
});

async function otkryt(page: Page, id: string, width = 1440) {
  await page.setViewportSize({ width, height: 900 });
  await page.context().addCookies([{ name: ADMIN_COOKIE, value: signAdminToken(Date.now())!, url: test.info().project.use.baseURL! }]);
  await page.goto(`/admin/uploads/${id}`);
  await expect(page.getByRole("heading", { level: 1, name: /^Загрузка / })).toBeVisible({ timeout: 60_000 });
  const blok = page.getByTestId("card-result");
  await expect(blok).toBeVisible();
  return blok;
}
const zapisej = async (id: string, action: "copy_buyer" | "open_buyer") =>
  Number((await pg`select count(*)::int as n from admin_audit_log where action = ${dbAction(action)} and detail->>'job' = ${id}`)[0]!.n);
async function kadr(page: Page, info: TestInfo, imya: string) {
  const put = info.outputPath(`m3-rezultat-${imya}.png`);
  await page.getByTestId("card-result").screenshot({ path: put });
  await info.attach(`m3-rezultat-${imya}`, { path: put, contentType: "image/png" });
}
async function bezProkrutki(page: Page) {
  const m = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
  expect(m.sw, "страница не шире окна").toBeLessThanOrEqual(m.cw);
}

test("активирована: автор из базы, «Тур готов», зелёный результат; «Открыть тур» — /try/<id> в новой вкладке и запись в журнал просмотров", async ({ page, context }) => {
  const blok = await otkryt(page, ID.aktiv);
  await expect(blok.getByTestId("card-result-author")).toHaveText(AVTOR);
  await expect(blok.getByTestId("card-result-author")).toHaveAttribute("data-tone", "ok");
  await expect(blok.getByTestId("card-result-state")).toHaveText("Тур готов");
  await expect(blok.getByTestId("card-result-text")).toHaveAttribute("data-tone", "ok");
  const otkrytTur = blok.getByRole("link", { name: "Открыть тур" });
  await expect(otkrytTur).toHaveAttribute("href", new RegExp(`/try/${ID.aktiv}$`));
  await expect(otkrytTur).toHaveAttribute("target", "_blank");
  const do_ = await zapisej(ID.aktiv, "open_buyer");
  const vkladka = context.waitForEvent("page");
  await otkrytTur.click();
  await (await vkladka).close();
  await expect.poll(() => zapisej(ID.aktiv, "open_buyer"), { message: "открытие тура записано в журнал просмотров" }).toBe(do_ + 1);
});

test("«Скопировать адрес тура»: «Скопировано ✓» на кнопке, в буфере — адрес тура, в журнале — «скопировал ссылку покупателя»", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const blok = await otkryt(page, ID.aktiv);
  const adres = await blok.getByRole("link", { name: "Открыть тур" }).getAttribute("href");
  const do_ = await zapisej(ID.aktiv, "copy_buyer");
  await blok.getByRole("button", { name: "Скопировать адрес тура" }).click();
  await expect(blok.getByRole("button", { name: "Скопировано ✓" })).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(adres);
  await expect.poll(() => zapisej(ID.aktiv, "copy_buyer"), { message: "копирование записано в журнал просмотров" }).toBe(do_ + 1);
  await expect(page.getByTestId("kopiya-vruchnuyu-pole")).toHaveCount(0);
});

test("копировать не дали: адрес тура — в поле «Адрес тура», выделенном целиком; запись в журнал всё равно есть", async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: () => Promise.reject(new Error("нельзя")) } });
    document.execCommand = () => false;
  });
  const blok = await otkryt(page, ID.aktiv);
  const adres = await blok.getByRole("link", { name: "Открыть тур" }).getAttribute("href");
  const do_ = await zapisej(ID.aktiv, "copy_buyer");
  await blok.getByRole("button", { name: "Скопировать адрес тура" }).click();
  const pole = page.getByRole("textbox", { name: "Адрес тура", exact: true });
  await expect(pole).toBeVisible();
  await expect(pole).toHaveValue(adres!);
  await expect(blok.getByRole("button", { name: "Скопировано ✓" })).toHaveCount(0);
  await expect.poll(() => zapisej(ID.aktiv, "copy_buyer")).toBe(do_ + 1);
});

test("ссылка покупателя не активирована: «Ждёт подтверждения» и жёлтое «покупатель ещё не видит», без кнопок и без адреса; автора нет — «нет данных» серым", async ({ page }) => {
  const blok = await otkryt(page, ID.neAktiv);
  await expect(blok.getByTestId("card-result-text")).toHaveText(NOT_ACTIVE_RESULT);
  await expect(blok.getByTestId("card-result-text")).toHaveAttribute("data-tone", "warn");
  await expect(blok.getByTestId("card-result-state")).toHaveText("Ждёт подтверждения");
  await expect(blok.getByRole("link", { name: "Открыть тур" })).toHaveCount(0);
  await expect(blok.getByRole("button", { name: /Скопировать адрес тура|Скопировано/ })).toHaveCount(0);
  await expect(blok.getByTestId("card-result-author")).toHaveText("нет данных");
  await expect(blok.getByTestId("card-result-author")).toHaveAttribute("data-tone", "gray");
  await expect(page.getByText(BUYER_NOT_ACTIVE)).toBeVisible();   // та же причина — и в блоке «Ссылки» ниже
});

test("задание партнёра API (без ключа агента): тур открыт — обе кнопки; автор «Ключ компании»", async ({ page }) => {
  const blok = await otkryt(page, ID.otkryta);
  await expect(blok.getByTestId("card-result-author")).toHaveText("Ключ компании");
  await expect(blok.getByTestId("card-result-text")).toHaveAttribute("data-tone", "ok");
  await expect(blok.getByRole("link", { name: "Открыть тур" })).toHaveAttribute("href", new RegExp(`/try/${ID.otkryta}$`));
  await expect(blok.getByRole("button", { name: "Скопировать адрес тура" })).toBeVisible();
});

test("ошибка: «Ошибка» и «Не получилось — результата нет» красным, без кнопок", async ({ page }) => {
  const blok = await otkryt(page, ID.oshibka);
  await expect(blok.getByTestId("card-result-state")).toHaveText("Ошибка");
  await expect(blok.getByTestId("card-result-text")).toHaveText("Не получилось — результата нет");
  await expect(blok.getByTestId("card-result-text")).toHaveAttribute("data-tone", "bad");
  await expect(blok.getByRole("link", { name: "Открыть тур" })).toHaveCount(0);
});

for (const width of [375, 1440] as const) {
  test(`ширина ${width}: блок целиком на экране, кнопки не ниже 36 px, без горизонтальной прокрутки; кадры «активирована» и «не активирована»`, async ({ page }, info) => {
    let blok = await otkryt(page, ID.aktiv, width);
    await bezProkrutki(page);
    for (const name of ["Скопировать адрес тура", "Открыть тур"]) {
      const b = name === "Открыть тур" ? blok.getByRole("link", { name }) : blok.getByRole("button", { name });
      const box = await b.boundingBox();
      expect(box, name).not.toBeNull();
      expect(box!.height, `${name}: высота`).toBeGreaterThanOrEqual(36);
      expect(box!.x + box!.width, `${name}: в пределах экрана`).toBeLessThanOrEqual(width);
    }
    await kadr(page, info, `aktiv-${width}`);
    blok = await otkryt(page, ID.neAktiv, width);
    await bezProkrutki(page);
    await expect(blok.getByTestId("card-result-text")).toBeVisible();
    await kadr(page, info, `ne-aktiv-${width}`);
  });
}
