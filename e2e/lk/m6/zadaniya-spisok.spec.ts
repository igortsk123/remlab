import { promises as fs } from "node:fs";
import { spawn, type ChildProcess } from "node:child_process";
import { createHmac, hkdfSync } from "node:crypto";
import net from "node:net";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import postgres from "postgres";

// Независимая e2e-проверка УЖЕ работающего экрана M6 «Задания», состояние «список» (/lk/zadaniya, план Астры № 591, Z3350):
// права (кто видит, кто нет), фильтр и поиск, «Ваш номер», «Продлить», «Снять публикацию», «Ссылка покупателя», ширины 375/768/1600/1920 без горизонтальной
// прокрутки (таблица с 1440 px, карточки ниже), доступность (названия у кнопок, фокус), кадр на каждую ширину. Код экрана не меняется.
// Данные — из макета (maket-vse/sverka-en-dannye/izvlecheno.json, ключ m6, состояние «zadaniya-spisok»): пять заданий A-4821 «Диван в гостиной» (готово, тур ещё 364 дня),
// A-4817 (в работе), A-4809 «Спальня, Анна» (готово, 363 дня), A-4790 «Кухня 12 м²» (ошибка), A-4702 «Квартира 45» (срок вышел). Они кладутся в ПУСТУЮ тестовую базу
// (TEST_DATABASE_URL) с префиксом `e2em6` у партнёра и убираются после прогона; рабочую базу и стенд тест не трогает. Свой сервер приложения на свободном порту.
// Чего здесь нет: окна «Загрузить планировку» и «Чертёж» (нужны файл и готовый результат), состояний «заданий нет», «ничего не найдено», «ошибка» — у них свои задачи плана.

const DB = process.env.TEST_DATABASE_URL;
test.skip(!DB, "нужна TEST_DATABASE_URL (пустая тестовая база)");

let PORT = Number(process.env.M6_E2E_PORT) || 0;
let BASE = "";
const OWN_KEY = "e2e-m6-own-key-0123456789abcdef0123456789";
const P_A = "e2em6-mebel-yug";
const P_B = "e2em6-chuzhoj";
const WIDTHS = [375, 768, 1600, 1920] as const;


type Short = "A-4821" | "A-4817" | "A-4809" | "A-4790" | "A-4702";
const jid = (s: string): string => `${s}e2em6z3350`.padEnd(22, "x");
const OTHER_JOB = jid("B-9001");

let pg: ReturnType<typeof postgres>;
let server: ChildProcess | null = null;
const staff: { admin: number; accountant: number; agent: number; other: number } = { admin: 0, accountant: 0, agent: 0, other: 0 };

async function freePort(): Promise<number> {
  return await new Promise((resolve, reject) => {
    const s = net.createServer();
    s.once("error", reject);
    s.listen(0, "127.0.0.1", () => {
      const p = (s.address() as net.AddressInfo).port;
      s.close(() => resolve(p));
    });
  });
}

/** Cookie кабинета: как lib/lk/session.ts — подпись на ключе HKDF(TRIAL_OWN_KEY, «lk-session»). */
function lkCookie(staffId: number): string {
  const key = Buffer.from(hkdfSync("sha256", OWN_KEY, "remlab-secret-derive-v1", "lk-session", 32)).toString("hex");
  const until = String(Date.now() + 12 * 3600 * 1000);
  const mac = createHmac("sha256", key).update(`lk-staff|${staffId}|${until}`).digest("hex");
  return `${staffId}.${until}.${mac}`;
}

async function waitUp(): Promise<void> {
  const end = Date.now() + 120_000;
  while (Date.now() < end) {
    if (server && server.exitCode !== null) throw new Error(`свой сервер приложения закрылся с кодом ${server.exitCode}`);
    try {
      if ((await fetch(`${BASE}/lk/vhod`)).status < 500) return;
    } catch {
      // сервер ещё не поднялся
    }
    await new Promise((r) => setTimeout(r, 1000));
  }
  throw new Error("сервер приложения не поднялся за 120 с");
}

async function wipe(): Promise<void> {
  await pg`delete from partner_limit_ledger where partner_id in (${P_A}, ${P_B})`;
  await pg`delete from trial_jobs where partner_id in (${P_A}, ${P_B})`;
  await pg`delete from partner_staff where partner_id in (${P_A}, ${P_B})`;
  await pg`delete from partners where id in (${P_A}, ${P_B})`;
}

/** Чистая пятёрка заданий из макета + чужая компания с одним заданием; права разных сотрудников. */
async function seed(): Promise<void> {
  await wipe();
  await pg`insert into partners (id, name, mode, email) values (${P_A}, 'ООО «Мебель-Юг» (условно)', 'test', 'e2em6-a@e2e-test.example'), (${P_B}, 'Чужая компания (условно)', 'test', 'e2em6-b@e2e-test.example')`;
  await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${P_A}, 'test', 10), (${P_B}, 'test', 10)`;
  const ins = async (email: string, partner: string, role: string): Promise<number> =>
    Number((await pg`insert into partner_staff (partner_id, email, role) values (${partner}, ${email}, ${role}) returning id`)[0]!.id);
  staff.admin = await ins("e2em6-admin@e2e-test.example", P_A, "admin");
  staff.accountant = await ins("e2em6-buh@e2e-test.example", P_A, "accountant");
  staff.agent = await ins("e2em6-agent@e2e-test.example", P_A, "agent");
  staff.other = await ins("e2em6-other@e2e-test.example", P_B, "admin");
  const job = async (short: Short, o: { status: string; label: string | null; created: string; untilDays: number | null; agent?: boolean }) => {
    await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, partner_ref, partner_label, result, result_version, result_expires_at, created_at, created_by_staff_id)
      values (${jid(short)}, ${o.status}, 'image/png', 10, ${P_A}, ${"ref-" + short}, ${o.label}, ${o.status === "done" ? pg.json({ e2e: true } as never) : null}, 1,
        ${o.untilDays === null ? null : pg`now() + ${o.untilDays + " days"}::interval`}, ${o.created}::timestamptz, ${o.agent ? staff.agent : staff.admin})`;
  };
  await job("A-4821", { status: "done", label: "Диван в гостиной", created: "2026-12-30T09:20:00Z", untilDays: 363.5 });
  await job("A-4817", { status: "running", label: null, created: "2026-12-30T08:02:00Z", untilDays: null, agent: true });
  await job("A-4809", { status: "done", label: "Спальня, Анна", created: "2026-12-29T15:40:00Z", untilDays: 362.5, agent: true });
  await job("A-4790", { status: "failed", label: "Кухня 12 м²", created: "2026-12-27T06:15:00Z", untilDays: null });
  await job("A-4702", { status: "done", label: "Квартира 45", created: "2025-12-12T12:30:00Z", untilDays: -3 });
  await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, partner_ref, partner_label, created_by_staff_id)
    values (${OTHER_JOB}, 'failed', 'image/png', 10, ${P_B}, 'ref-B-9001', 'Чужая планировка', ${staff.other})`;
}

test.beforeAll(async () => {
  pg = postgres(DB!, { max: 4, onnotice: () => undefined });
  const dir = path.join(process.cwd(), "db/init");
  await pg.begin(async (tx) => {
    await tx`select pg_advisory_xact_lock(2026110999)`;
    for (const f of (await fs.readdir(dir)).filter((n) => /^\d{3}-.*\.sql$/.test(n)).sort()) await tx.unsafe(await fs.readFile(path.join(dir, f), "utf8"));
  });
  await seed();
  if (!PORT) PORT = await freePort();
  BASE = `http://127.0.0.1:${PORT}`;
  // сервер — напрямую и своей группой процессов, чтобы погасить целиком
  server = spawn(process.execPath, [path.join(process.cwd(), "node_modules/next/dist/bin/next"), "start", "-p", String(PORT)], {
    env: { ...process.env, DATABASE_URL: DB!, TRIAL_OWN_KEY: OWN_KEY, TRIAL_KEY_SECRET: Buffer.alloc(32, 7).toString("base64"), PARTNER_API: "1", REMLAB_FAKE_AI: "1" },
    stdio: "ignore",
    detached: true,
  });
  await waitUp();
});

test.afterAll(async () => {
  if (server?.pid) {
    try {
      process.kill(-server.pid); // вся группа своего сервера
    } catch {
      server.kill();
    }
  }
  if (pg) {
    await wipe();
    await pg.end();
  }
});

test.beforeEach(async () => {
  await seed();
});

type Who = "admin" | "accountant" | "agent" | null;
async function asStaff(page: Page, who: Who): Promise<void> {
  if (who) await page.context().addCookies([{ name: "lk_partner", value: lkCookie(staff[who]), url: BASE }]);
  await page.addInitScript(() => localStorage.setItem("remlab-cookies", "ok")); // баннер cookie уже закрыт
}

async function open(page: Page, who: Who = "admin", width = 1600): Promise<void> {
  await page.setViewportSize({ width, height: 900 });
  await asStaff(page, who);
  await page.goto(`${BASE}/lk/zadaniya`);
}

const tbl = (page: Page) => page.locator('table[aria-label="Задания"]');   // таблица и карточки лежат в странице обе, одна скрыта стилем: ищем по атрибуту и видимости
const rows = (page: Page) => tbl(page).locator("tbody tr");
const rowOf = (page: Page, short: Short) => rows(page).filter({ hasText: short });
const byLabel = (page: Page, label: string) => page.locator(`[aria-label="${label}"]:visible`);
const dbJob = async (short: Short) =>
  (await pg<{ partner_label: string | null; status: string; revoked: boolean; expires: Date | null }[]>`
    select partner_label, status, partner_revoked_at is not null as revoked, result_expires_at as expires from trial_jobs where id = ${jid(short)}`)[0]!;
const api = (page: Page, who: Who) => ({
  headers: { origin: BASE, "content-type": "application/json", ...(who ? { cookie: `lk_partner=${lkCookie(staff[who])}` } : {}) },
  request: page.request,
});

test.describe("права: кто видит задания, кто нет", () => {
  test("без входа — на страницу входа; ручки списка, «Ваш номер» и «Снять» отвечают 401 и ничего не меняют", async ({ page }) => {
    await page.setViewportSize({ width: 1600, height: 900 });
    await page.goto(`${BASE}/lk/zadaniya`);
    await expect(page).toHaveURL(/\/lk\/vhod/);
    await expect(page.getByText("Диван в гостиной")).toHaveCount(0);
    const a = api(page, null);
    expect((await a.request.get(`${BASE}/api/lk/plans`, { headers: a.headers })).status()).toBe(401);
    expect((await a.request.patch(`${BASE}/api/lk/plans/${jid("A-4821")}`, { headers: a.headers, data: { label: "взлом" } })).status()).toBe(401);
    expect((await a.request.delete(`${BASE}/api/lk/plans/${jid("A-4821")}`, { headers: a.headers })).status()).toBe(401);
    expect(await dbJob("A-4821")).toMatchObject({ partner_label: "Диван в гостиной", status: "done", revoked: false });
  });

  test("чужая компания: её задание не видно в списке, а правка и снятие по нашему номеру — отказ", async ({ page }) => {
    await open(page);
    await expect(rowOf(page, "A-4821")).toBeVisible();
    await expect(page.getByText("Чужая планировка")).toHaveCount(0);
    const a = api(page, "admin");
    const list = (await (await a.request.get(`${BASE}/api/lk/plans`, { headers: a.headers })).json()) as { total: number; items: { id: string }[] };
    expect(list.total).toBe(5);
    expect(list.items.map((i) => i.id)).not.toContain(OTHER_JOB);
    const patch = await a.request.patch(`${BASE}/api/lk/plans/${OTHER_JOB}`, { headers: a.headers, data: { label: "захват" } });
    expect(patch.status()).toBe(404);
    const del = await a.request.delete(`${BASE}/api/lk/plans/${OTHER_JOB}`, { headers: a.headers });
    expect([403, 404]).toContain(del.status());
    const [other] = await pg<{ partner_label: string; revoked: boolean }[]>`select partner_label, partner_revoked_at is not null as revoked from trial_jobs where id = ${OTHER_JOB}`;
    expect(other).toMatchObject({ partner_label: "Чужая планировка", revoked: false });
  });

  test("бухгалтер видит все пять заданий, но кнопок «Изменить», «Продлить», «Снять» и «Загрузить планировку» у него нет", async ({ page }) => {
    await open(page, "accountant");
    await expect(rows(page)).toHaveCount(5);
    await expect(page.getByRole("button", { name: /Изменить ваш номер|Продлить тур|Снять публикацию|Загрузить планировку/ })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Чертёж A-4821" })).toBeVisible();
  });

  test("агент видит только свои задания (2 из 5): «Изменить» есть, «Продлить», «Снять» и столбцов «Автор», «Канал» нет", async ({ page }) => {
    await open(page, "agent");
    await expect(rows(page)).toHaveCount(2);
    await expect(rowOf(page, "A-4817")).toBeVisible();
    await expect(rowOf(page, "A-4809")).toBeVisible();
    await expect(page.getByText("Диван в гостиной")).toHaveCount(0);
    await expect(byLabel(page, "Изменить ваш номер у задания A-4809")).toBeVisible();
    await expect(page.getByRole("button", { name: /Продлить тур|Снять публикацию/ })).toHaveCount(0);
    await expect(tbl(page).locator("th").filter({ hasText: /Автор|Канал/ })).toHaveCount(0);
  });

  test("компания остановлена: список виден, сверху пояснение, правок и продления нет, «Чертёж» остаётся", async ({ page }) => {
    await pg`update partners set stopped = true where id = ${P_A}`;
    await open(page);
    await expect(page.getByRole("note")).toContainText("Работа с вами остановлена");
    await expect(rows(page)).toHaveCount(5);
    await expect(page.getByRole("button", { name: /Изменить ваш номер|Продлить тур|Снять публикацию|Загрузить планировку/ })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Чертёж A-4821" })).toBeVisible();
  });
});

test.describe("список: что на экране и как работают действия", () => {
  test("заголовок, пять заданий из макета со статусами, сроком тура и «Показано 1–5 из 5»", async ({ page }) => {
    await open(page);
    await expect(page.getByRole("heading", { level: 1, name: "Задания" })).toBeVisible();
    await expect(page.getByText("Планировки, которые вы отправили, и срок действия их тура")).toBeVisible();
    await expect(rows(page)).toHaveCount(5);
    await expect(rowOf(page, "A-4821")).toContainText("Диван в гостиной");
    await expect(rowOf(page, "A-4821")).toContainText("Готово");
    await expect(rowOf(page, "A-4821")).toContainText(/осталось 36[34] дня/);
    await expect(rowOf(page, "A-4817")).toContainText("В работе");
    await expect(rowOf(page, "A-4817")).toContainText("ref-A-4817"); // «Ваш номер» не задан — виден номер от сайта
    await expect(rowOf(page, "A-4809")).toContainText("Спальня, Анна");
    await expect(rowOf(page, "A-4790")).toContainText("Ошибка");
    await expect(rowOf(page, "A-4702")).toContainText("Истёк срок");
    await expect(rowOf(page, "A-4702")).toContainText("срок вышел");
    await expect(page.getByText("Показано 1–5 из 5").locator("visible=true")).toBeVisible();
    await expect(tbl(page).locator("th").filter({ hasText: "Автор" })).toBeVisible();
    await expect(tbl(page).locator("th").filter({ hasText: "Тур действует до" })).toBeVisible();
  });

  test("кнопки по состоянию задания: у готового всё, у «в работе» и «ошибка» — только «Изменить», у вышедшего срока — без «Продлить»", async ({ page }) => {
    await open(page);
    for (const l of ["Чертёж A-4821", "Открыть редактор A-4821", "Изменить ваш номер у задания A-4821", "Продлить тур A-4821 на 365 дней", "Снять публикацию A-4821", "Скопировать ссылку покупателя A-4821"]) {
      await expect(byLabel(page, l), l).toBeVisible();
    }
    for (const s of ["A-4817", "A-4790"] as const) {
      await expect(byLabel(page, `Изменить ваш номер у задания ${s}`)).toBeVisible();
      await expect(byLabel(page, `Чертёж ${s}`)).toHaveCount(0);
      await expect(byLabel(page, `Открыть редактор ${s}`)).toHaveCount(0);
      await expect(byLabel(page, `Продлить тур ${s} на 365 дней`)).toHaveCount(0);
      await expect(byLabel(page, `Снять публикацию ${s}`)).toHaveCount(0);
    }
    // в макете у A-4702 есть «Продлить», но сервер продлевает только готовое (ответ «срок тура вышел» — not_done): экран по коду кнопки не показывает
    await expect(byLabel(page, "Изменить ваш номер у задания A-4702")).toBeVisible();
    await expect(byLabel(page, "Продлить тур A-4702 на 365 дней")).toHaveCount(0);
    await expect(byLabel(page, "Открыть редактор A-4702")).toHaveCount(0); // срок тура вышел — редактор не предлагается
  });

  test("порядок: новые сверху — первой A-4821 (30 дек), последней A-4702 (декабрь прошлого года)", async ({ page }) => {
    await open(page);
    await expect(rows(page)).toHaveCount(5);
    await expect(rows(page).first()).toContainText("A-4821");
    await expect(rows(page).nth(1)).toContainText("A-4817");
    await expect(rows(page).last()).toContainText("A-4702");
  });

  test("фильтр «Готово» оставляет 2 задания, поиск по номеру находит одно, «Сбросить фильтры» возвращает все пять", async ({ page }) => {
    await open(page);
    await page.locator('[aria-label="Статус"]').getByText("Готово", { exact: true }).click();
    await expect(page.getByText("Готово · 2")).toBeVisible();
    await expect(rows(page)).toHaveCount(2);
    await expect(rowOf(page, "A-4821")).toBeVisible();
    await expect(rowOf(page, "A-4809")).toBeVisible();
    await page.locator('[aria-label="Статус"]').getByText(/^Все/).click();
    await expect(rows(page)).toHaveCount(5);
    await page.getByRole("textbox", { name: "Номер задания или ваш номер" }).fill("A-4790");
    await expect(rows(page)).toHaveCount(1);
    await expect(rowOf(page, "A-4790")).toContainText("Кухня 12 м²");
    await page.getByRole("textbox", { name: "Номер задания или ваш номер" }).fill("нет-такого-номера");
    await expect(page.getByText("Ничего не найдено").locator("visible=true")).toBeVisible(); // список пуст — прежний не считается
    await page.getByRole("textbox", { name: "Номер задания или ваш номер" }).fill("Кухня");
    await expect(rowOf(page, "A-4790")).toContainText("Кухня 12 м²"); // поиск и по «Вашему номеру»
    await expect(rows(page)).toHaveCount(1);
    await page.getByRole("textbox", { name: "Номер задания или ваш номер" }).fill("нет-такого-номера");
    await expect(page.getByText("Ничего не найдено").locator("visible=true")).toBeVisible();
    await page.getByRole("button", { name: "Сбросить фильтры" }).click();
    await expect(rows(page)).toHaveCount(5);
  });

  test("«Изменить»: новый «Ваш номер» виден в списке и записан в базу; пустое поле возвращает номер от сайта; «Отмена» ничего не меняет", async ({ page }) => {
    await open(page);
    await byLabel(page, "Изменить ваш номер у задания A-4821").click();
    const dlg = page.getByRole("dialog", { name: "Ваш номер" });
    await expect(dlg.getByRole("heading", { name: "Ваш номер для A-4821" })).toBeVisible();
    await dlg.getByRole("textbox", { name: "Ваш номер" }).fill("Заказ 7714");
    await dlg.getByRole("button", { name: "Отмена" }).click();
    await expect(dlg).toHaveCount(0);
    expect((await dbJob("A-4821")).partner_label).toBe("Диван в гостиной");
    await byLabel(page, "Изменить ваш номер у задания A-4821").click();
    await dlg.getByRole("textbox", { name: "Ваш номер" }).fill("Заказ 7714");
    await dlg.getByRole("button", { name: "Сохранить" }).click();
    await expect(dlg).toHaveCount(0);
    await expect(rowOf(page, "A-4821")).toContainText("Заказ 7714");
    expect((await dbJob("A-4821")).partner_label).toBe("Заказ 7714");
    await byLabel(page, "Изменить ваш номер у задания A-4821").click();
    await dlg.getByRole("textbox", { name: "Ваш номер" }).fill("");
    await dlg.getByRole("button", { name: "Сохранить" }).click();
    await expect(rowOf(page, "A-4821")).toContainText("ref-A-4821");
    expect((await dbJob("A-4821")).partner_label).toBeNull();
  });

  test("поиск по нашему номеру находит задание, даже если «Ваш номер» и номер от сайта — другие слова", async ({ page }) => {
    await pg`update trial_jobs set partner_label = 'Заказ 7714', partner_ref = 'zz-vneshnij' where id = ${jid("A-4809")}`;
    await open(page);
    const box = page.getByRole("textbox", { name: "Номер задания или ваш номер" });
    await box.fill("нет-такого-номера");
    await expect(page.getByText("Ничего не найдено").locator("visible=true")).toBeVisible();
    await box.fill("A-4809");
    await expect(rowOf(page, "A-4809")).toContainText("Заказ 7714");
    await expect(rows(page)).toHaveCount(1);
  });

  test("«Изменить»: «Ваш номер» из 65 знаков не принимается (кнопка закрыта, сервер отвечает 400), из 64 — принимается", async ({ page }) => {
    await open(page);
    await byLabel(page, "Изменить ваш номер у задания A-4809").click();
    const dlg = page.getByRole("dialog", { name: "Ваш номер" });
    await dlg.getByRole("textbox", { name: "Ваш номер" }).fill("н".repeat(65));
    await expect(dlg.getByRole("button", { name: "Сохранить" })).toBeDisabled();
    await dlg.getByRole("textbox", { name: "Ваш номер" }).fill("н".repeat(64));
    await expect(dlg.getByRole("button", { name: "Сохранить" })).toBeEnabled();
    await dlg.getByRole("button", { name: "Отмена" }).click();
    const a = api(page, "admin");
    const long = await a.request.patch(`${BASE}/api/lk/plans/${jid("A-4809")}`, { headers: a.headers, data: { label: "н".repeat(65) } });
    expect(long.status()).toBe(400);
    expect((await dbJob("A-4809")).partner_label).toBe("Спальня, Анна");
    const ok = await a.request.patch(`${BASE}/api/lk/plans/${jid("A-4809")}`, { headers: a.headers, data: { label: "н".repeat(64) } });
    expect(ok.status()).toBe(200);
    expect((await dbJob("A-4809")).partner_label).toBe("н".repeat(64));
  });

  test("«Изменить»: знаки < > не принимаются — кнопка «Сохранить» закрыта, в базу ничего не уходит", async ({ page }) => {
    await open(page);
    await byLabel(page, "Изменить ваш номер у задания A-4809").click();
    const dlg = page.getByRole("dialog", { name: "Ваш номер" });
    await dlg.getByRole("textbox", { name: "Ваш номер" }).fill("<b>x</b>");
    await expect(dlg.getByText("без переносов и знаков < >")).toBeVisible();
    await expect(dlg.getByRole("button", { name: "Сохранить" })).toBeDisabled();
    expect((await dbJob("A-4809")).partner_label).toBe("Спальня, Анна");
  });

  test("«Продлить»: окно называет пакет (сейчас 10, останется 9), после подтверждения срок +365 дней, из пакета списана 1", async ({ page }) => {
    await open(page);
    const before = (await dbJob("A-4809")).expires!;
    await byLabel(page, "Продлить тур A-4809 на 365 дней").click();
    const dlg = page.getByRole("dialog", { name: "Продлить тур" });
    await expect(dlg.getByRole("heading", { name: "Продлить тур A-4809 на 365 дней?" })).toBeVisible();
    await expect(dlg).toContainText("Сейчас в пакете 10, останется 9");
    await dlg.getByRole("button", { name: "Продлить, спишется 1" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Тур A-4809 продлён на 365 дней, списана 1 планировка." })).toBeVisible();
    const after = (await dbJob("A-4809")).expires!;
    expect(Math.round((after.getTime() - before.getTime()) / 86400000)).toBe(365);
    const [left] = await pg<{ s: number }[]>`select sum(qty)::int as s from partner_limit_ledger where partner_id = ${P_A}`;
    expect(left!.s).toBe(9);
  });

  test("«Снять публикацию»: «Отмена» ничего не трогает; подтверждение снимает тур (в базе отметка, в списке «Снято», кнопок больше нет)", async ({ page }) => {
    await open(page);
    await byLabel(page, "Снять публикацию A-4821").click();
    const dlg = page.getByRole("dialog", { name: "Снять публикацию" });
    await expect(dlg.getByRole("heading", { name: "Снять публикацию A-4821?" })).toBeVisible();
    await dlg.getByRole("button", { name: "Отмена" }).click();
    expect(await dbJob("A-4821")).toMatchObject({ status: "done", revoked: false });
    await byLabel(page, "Снять публикацию A-4821").click();
    await dlg.getByRole("button", { name: "Снять публикацию", exact: true }).click();
    await expect(page.getByRole("status").filter({ hasText: "Публикация A-4821 снята." })).toBeVisible();
    expect((await dbJob("A-4821")).revoked).toBe(true);
    await expect(rowOf(page, "A-4821")).toContainText("Снято");
    await expect(byLabel(page, "Снять публикацию A-4821")).toHaveCount(0);
    await expect(byLabel(page, "Продлить тур A-4821 на 365 дней")).toHaveCount(0);
  });

  test("«Ссылка покупателя»: по нажатию в буфере адрес тура этого задания, на кнопке «Скопировано»", async ({ page, context }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: BASE });
    await open(page);
    await byLabel(page, "Скопировать ссылку покупателя A-4821").click();
    await expect(byLabel(page, "Скопировать ссылку покупателя A-4821")).toContainText("Скопировано");
    const clip = await page.evaluate(() => navigator.clipboard.readText());
    expect(clip).toContain(`/try/${jid("A-4821")}/tour`);
    expect(clip).not.toContain(jid("A-4809"));
  });
});

test.describe("ширины и доступность", () => {
  for (const w of WIDTHS) {
    test(`ширина ${w}: без горизонтальной прокрутки, ${w >= 1440 ? "таблица" : "карточки"}, кнопки достаточной высоты, кадр`, async ({ page }, testInfo) => {
      await open(page, "admin", w);
      await expect(page.getByText("Показано 1–5 из 5").locator("visible=true")).toBeVisible();
      const m = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
      expect(m.sw, `страница шире окна на ${w}`).toBeLessThanOrEqual(m.cw);
      if (w >= 1440) {
        await expect(tbl(page)).toBeVisible();
        await expect(page.locator('section[aria-label="Задание A-4821"]')).toBeHidden();
      } else {
        await expect(tbl(page)).toBeHidden();
        for (const s of ["A-4821", "A-4817", "A-4809", "A-4790", "A-4702"]) await expect(page.locator(`section[aria-label="Задание ${s}"]`)).toBeVisible();
        // телефон: кнопки карточки не ниже 44 px (палец); на 768 карточка показывает обычные кнопки размера md — 40 px (находка для сдачи, порог 40)
        const need = w < 768 ? 44 : 40;
        const card = page.locator('section[aria-label="Задание A-4821"]');
        for (const b of await card.getByRole("button").all()) {
          const box = await b.boundingBox();
          expect(box!.height, `кнопка «${(await b.innerText()).trim()}» ниже ${need} px`).toBeGreaterThanOrEqual(need - 0.5);
        }
      }
      const main = await page.evaluate(() => {
        const r = document.querySelector("main")?.getBoundingClientRect();
        return r ? { l: r.left, r: r.right } : null;
      });
      if (main) expect(main.r).toBeLessThanOrEqual(w + 0.5);
      await testInfo.attach(`zadaniya-spisok-${w}`, { body: await page.screenshot({ fullPage: true }), contentType: "image/png" });
    });
  }

  // В таблице (с 1440 px) кнопки строк — внутри «сетки» react-aria: в неё входят по Tab, а между ячейками ходят стрелками. Поэтому клавиатуру проверяем на виде карточек (телефон), там кнопки обычные.
  test("доступность: у таблицы, фильтра и поиска есть названия, у каждой кнопки и ссылки есть имя; на телефоне Tab доходит до кнопки карточки с видимой рамкой фокуса", async ({ page }) => {
    await open(page);
    await expect(tbl(page)).toBeVisible();
    await expect(page.getByRole("textbox", { name: "Номер задания или ваш номер" })).toBeVisible();
    await expect(page.locator('[aria-label="Статус"]')).toBeVisible();
    const nameless = await page.evaluate(() =>
      [...document.querySelectorAll("main button, main a[href]")]
        .filter((e) => !((e.getAttribute("aria-label") ?? "") + (e as HTMLElement).innerText).trim())
        .map((e) => e.outerHTML.slice(0, 120)),
    );
    expect(nameless, "кнопки и ссылки без названия").toEqual([]);
    await page.setViewportSize({ width: 375, height: 800 });
    const target = page.locator('section[aria-label="Задание A-4821"]').getByRole("button", { name: "Чертёж" });
    await expect(target).toBeVisible();
    let focused = false;
    for (let i = 0; i < 150 && !focused; i++) {
      await page.keyboard.press("Tab");
      focused = await target.evaluate((e) => e === document.activeElement);
    }
    expect(focused, "Tab не дошёл до «Чертёж» в карточке A-4821").toBe(true);
    const ring = await target.evaluate((e) => {
      const s = getComputedStyle(e);
      return (s.outlineStyle !== "none" && parseFloat(s.outlineWidth) > 0) || (s.boxShadow !== "none" && s.boxShadow !== "");
    });
    expect(ring, "у кнопки в фокусе нет видимой рамки").toBe(true);
  });

  test("клавиатура на телефоне: Enter на «Изменить номер» открывает окно «Ваш номер», Escape закрывает его, в базе без изменений", async ({ page }) => {
    await open(page, "admin", 375);
    const btn = page.locator('section[aria-label="Задание A-4809"]').getByRole("button", { name: "Изменить номер" });
    await btn.focus();
    await page.keyboard.press("Enter");
    const dlg = page.getByRole("dialog", { name: "Ваш номер" });
    await expect(dlg).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(dlg).toHaveCount(0);
    expect((await dbJob("A-4809")).partner_label).toBe("Спальня, Анна");
  });
});
