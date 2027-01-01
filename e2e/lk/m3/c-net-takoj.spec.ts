import { spawn, type ChildProcess } from "node:child_process";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import postgres from "postgres";
import { ADMIN_COOKIE, signAdminToken } from "../../../lib/admin/session";
import { editKeyHash } from "../../../lib/trial/edit-key";
import { sealEditKey } from "../../../lib/trial/key-box";
import { TRIAL_DB, TRIAL_ETAZHI_OWN_KEY } from "../../trial-env";

// План Астры, задача 492 (Z3308): независимая проверка уже работающего экрана M3, состояние макета c-net-takoj («Такой загрузки нет»):
// адрес карточки с номером, которого нет. Код экрана не менялся. Тексты — из макета (`maket-vse/sverka-en-dannye/izvlecheno.json`, ключ m3).
// Данные — одна настоящая строка `trial_jobs` в ОДНОРАЗОВОЙ пустой базе запуска на cpu1 (нужна, чтобы показать, что права и журнал не выдают,
// есть ли такая загрузка); номер, которого нет, в базе не заводится. Нужна TEST_DATABASE_URL (своя база и свой сервер спека поднимает сама).
// Кадры — в E2E_KADRY (по умолчанию test-results/m3-net-takoj-kadry).

const KADRY = process.env.E2E_KADRY ?? join("test-results", "m3-net-takoj-kadry");
const WIDTHS = [375, 768, 1600, 1920] as const;
const HEIGHT = 900;
const NET_TAKOJ = "e2e-m3-net-takoj-0";   // по виду — обычный номер загрузки, а в базе такого нет
const EST = "e2e-m3-est-takaya-1";        // для сравнения: такая загрузка есть
const estW = (w: number) => `e2e-m3-est-takaya-w${w}`;   // своя на каждую ширину: журнал не пишет то же действие по той же загрузке чаще раза в минуту
const KEY = "k".repeat(10) + "Z3308" + "x".repeat(7);

// Свой сервер на своём порту и тестовой базе (как e2e/trial-stena-razrez.spec.ts): общий сервер playwright.config (порт 3000) поднят без базы, без ключа
// владельца и без журнала доступа. Без TEST_DATABASE_URL — пропуск (как у остальных проверок на базе). Нужна сборка (`pnpm build`).
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");
test.describe.configure({ mode: "serial", timeout: 120_000 });   // один процесс на файл: сервер и уборка — один раз

const PORT = Number(process.env.M3_NET_TAKOJ_PORT) || 3021;
const BASE = `http://127.0.0.1:${PORT}`;
test.use({ baseURL: BASE });
// Ручки «Админ» ограничены 60 запросами в минуту с одного адреса (lib/ratelimit/index.ts, пресет admin; ключ — первый адрес из x-forwarded-for, счётчик в базе).
// Вся спека с одного адреса делает больше 60 запросов за 15–20 секунд: последние тесты получали 429 и экран честно показывал «Не получилось открыть карточку».
// Поэтому у каждой ширины и у блока прав — СВОЙ адрес, а первые два числа случайные на запуск: прежние запуски в той же базе счёт не переносят.
const RUN = [1 + Math.floor(Math.random() * 250), 1 + Math.floor(Math.random() * 250)];
const adres = (k: number) => `10.${RUN[0]}.${RUN[1]}.${k}`;
const ENV = {
  ...process.env,
  DATABASE_URL: TRIAL_DB ?? "",
  TRIAL_OWN_KEY: TRIAL_ETAZHI_OWN_KEY,
  TRIAL_KEY_SECRET: Buffer.from("e2e-m3-net-takoj-secret-32-bytes").toString("base64"),
  TRIAL_ACCESS_LOG: "1",
  REMLAB_FAKE_AI: "1",
} as NodeJS.ProcessEnv;

let pg: ReturnType<typeof postgres>;
let server: ChildProcess;
let baza = false;   // подключение к базе было (afterAll убирает, только если оно есть)

/** Удаляет только свои строки (номера e2e-m3-*): журнал и загрузки — чтобы не мешать спекам, которые ждут пустой учёт. */
const ubratSvoe = async () => {
  await pg`delete from admin_audit_log where detail->>'job' like 'e2e-m3-%'`;
  await pg`delete from trial_jobs where id like 'e2e-m3-%'`;
};

test.beforeAll(async () => {
  test.setTimeout(180_000);
  pg = postgres(TRIAL_DB!, { max: 2, onnotice: () => undefined });
  baza = true;
  await ubratSvoe();   // на случай прежнего оборванного запуска
  server = spawn("node_modules/.bin/next", ["start", "-p", String(PORT)], { stdio: "ignore", env: ENV });
  await expect.poll(async () => (await fetch(BASE).catch(() => null))?.status ?? 0, { timeout: 120_000 }).toBeGreaterThan(0);
  for (const id of [EST, ...WIDTHS.map(estW)]) {
    await pg`insert into trial_jobs (id, status, partner_ref, edit_key_hash, edit_key_enc, input_mime, input_bytes, listing_text, result_expires_at, started_at, finished_at)
      values (${id}, 'done', 'obj-est', ${editKeyHash(KEY)}, ${sealEditKey(id, KEY, ENV)}, 'image/png', 10, 'условный текст объявления', now() + interval '300 days', now() - interval '1 minute', now())
      on conflict (id) do nothing`;
  }
  const [n] = await pg`select count(*)::int as n from trial_jobs where id = ${NET_TAKOJ}`;
  expect(n!.n, "номера «нет такой» в базе быть не должно").toBe(0);
});
test.afterAll(async () => {
  server?.kill();
  if (baza) await ubratSvoe();
  await pg?.end();
});

async function vojti(page: Page, baseURL: string | undefined, width: number) {
  await page.setViewportSize({ width, height: HEIGHT });
  await page.context().addCookies([{ name: ADMIN_COOKIE, value: signAdminToken(Date.now(), ENV)!, url: baseURL! }]);
}
const bezProkrutki = async (page: Page, chto: string) => {
  const m = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
  expect(m.sw, `${chto}: страница не шире окна (${m.sw} > ${m.cw})`).toBeLessThanOrEqual(m.cw);
};
async function kadr(page: Page, imya: string, info: { attach: (n: string, o: { path: string; contentType: string }) => Promise<void> }) {
  mkdirSync(KADRY, { recursive: true });
  const path = join(KADRY, `${imya}.png`);
  await page.screenshot({ path, fullPage: true });
  await info.attach(imya, { path, contentType: "image/png" });
}
const koltsoFokusa = (page: Page) =>
  page.evaluate(() => {
    const e = document.activeElement as HTMLElement | null;
    if (!e) return null;
    const s = getComputedStyle(e);
    return { tag: e.tagName, outline: s.outlineStyle !== "none" && parseFloat(s.outlineWidth) > 0, shadow: s.boxShadow !== "none" };
  });
const zapisiZhurnala = async (id: string) => {
  const [r] = await pg`select count(*)::int as n from admin_audit_log where action like 'uploads.%' and detail->>'job' = ${id}`;
  return r!.n as number;
};
async function otkrytNetTakoj(page: Page, id = NET_TAKOJ) {
  await page.goto(`/admin/uploads/${id}`);
  await expect(page.getByText("Такой загрузки нет", { exact: true })).toBeVisible({ timeout: 30_000 });
}

for (const w of WIDTHS) {
  test.describe(`M3 · c-net-takoj · ${w} px`, () => {
    test.use({ extraHTTPHeaders: { "x-forwarded-for": adres(10 + WIDTHS.indexOf(w)) } });
    test.beforeEach(async ({ page, baseURL }) => vojti(page, baseURL, w));

    test("экран как в макете: «Такой загрузки нет», подсказка, «Все загрузки» назад; карточки и ключей нет; без прокрутки вбок; кадр", async ({ page }, info) => {
      await otkrytNetTakoj(page);
      const main = page.locator("main");
      await expect(main.getByText("Возможно, номер набран с ошибкой. Вернитесь к списку и найдите её по номеру или IP.")).toBeVisible();
      await expect(main.getByRole("link", { name: "Все загрузки" }), "стрелка «назад» есть и ведёт к списку").toHaveAttribute("href", "/admin/uploads");
      // карточки нет: ни заголовка «Загрузка …», ни блоков, ни кнопок с ссылками
      await expect(page.getByRole("heading", { level: 1, name: /^Загрузка / })).toHaveCount(0);
      for (const t of ["Ссылки", "Подтверждение", "Путь задания", "Журнал просмотров"]) await expect(main.getByText(t, { exact: true }), `блока «${t}» нет`).toHaveCount(0);
      for (const n of ["Показать", "Открыть", "Копировать"]) await expect(main.getByRole("button", { name: n }).or(main.getByRole("link", { name: n, exact: true })), `кнопки «${n}» нет`).toHaveCount(0);
      // в странице нет ни тестового ключа, ни номера существующей загрузки
      await expect(page.locator("body")).not.toContainText(KEY);
      await expect(page.locator("body")).not.toContainText(EST);
      await bezProkrutki(page, "такой загрузки нет");
      await kadr(page, `c-net-takoj-${w}`, info);
    });

    test("действие: «Все загрузки» возвращает к списку загрузок", async ({ page }) => {
      await otkrytNetTakoj(page);
      await page.locator("main").getByRole("link", { name: "Все загрузки" }).click();
      await expect(page, "после «Все загрузки» — список").toHaveURL(/\/admin\/uploads\/?$/, { timeout: 30_000 });
      await expect(page.getByRole("heading", { level: 1, name: "Все загрузки" })).toBeVisible({ timeout: 30_000 });
    });

    test("доступность: у ссылок и кнопок на экране есть имя; клавиатурой доходит до «Все загрузки» с видимым кольцом фокуса", async ({ page }) => {
      await otkrytNetTakoj(page);
      const main = page.locator("main");
      for (const k of await main.locator("a, button, [role=button]").all()) {
        const imya = ((await k.getAttribute("aria-label")) ?? (await k.innerText()) ?? "").trim();
        expect(imya, `у кнопки или ссылки нет имени: ${await k.evaluate((e) => e.outerHTML.slice(0, 120))}`).not.toBe("");
      }
      let dosh = false;
      for (let i = 0; i < 40 && !dosh; i++) {
        await page.keyboard.press("Tab");
        const t = await page.evaluate(() => (document.activeElement as HTMLElement | null)?.closest("main") ? (document.activeElement as HTMLElement).innerText.trim() : "");
        if (t === "Все загрузки") {
          dosh = true;
          const k = await koltsoFokusa(page);
          expect(k?.outline || k?.shadow, "у «Все загрузки» нет видимого кольца фокуса").toBe(true);
          await page.keyboard.press("Enter");
          await expect(page).toHaveURL(/\/admin\/uploads\/?$/, { timeout: 30_000 });
        }
      }
      expect(dosh, "Tab не дошёл до «Все загрузки» за 40 нажатий").toBe(true);
    });

    test("открытие несуществующей загрузки ничего не пишет в журнал просмотров (у существующей — пишет)", async ({ page }) => {
      const netId = `e2e-m3-net-takoj-z${w}`;
      await otkrytNetTakoj(page, netId);
      await page.waitForTimeout(500);
      expect(await zapisiZhurnala(netId), "несуществующая загрузка в журнал не попадает").toBe(0);
      const est = estW(w);
      expect(await zapisiZhurnala(est)).toBe(0);
      await page.goto(`/admin/uploads/${est}`);   // контроль: существующая — пишется, значит сама проверка журнала работает
      await expect(page.getByRole("heading", { level: 1, name: /^Загрузка / })).toBeVisible({ timeout: 30_000 });
      await expect.poll(() => zapisiZhurnala(est), { timeout: 15_000, message: "у существующей загрузки открытие записано" }).toBeGreaterThan(0);
    });
  });
}

test.describe("M3 · c-net-takoj · права: кто видит, кто нет", () => {
  test.use({ extraHTTPHeaders: { "x-forwarded-for": adres(1) } });
  test("без входа страница и ручка — 404 одинаково для существующей и несуществующей: по ответу не узнать, есть ли загрузка; чужая и просроченная cookie — так же", async ({ page, request }) => {
    for (const id of [NET_TAKOJ, EST]) {
      expect((await request.get(`/api/admin/uploads/${id}`)).status(), `ручка без входа, ${id}`).toBe(404);
      const r = await page.goto(`/admin/uploads/${id}`);
      expect(r?.status(), `страница без входа, ${id}`).toBe(404);
      await expect(page.getByText("Такой загрузки нет", { exact: true }), "без входа надписи «Такой загрузки нет» нет (раздела как бы нет)").toHaveCount(0);
    }
    for (const v of ["nonsense.token", `${Date.now() - 3 * 86_400_000}.${"0".repeat(64)}`]) {
      for (const id of [NET_TAKOJ, EST]) {
        const c = await request.get(`/api/admin/uploads/${id}`, { headers: { cookie: `${ADMIN_COOKIE}=${v}` } });
        expect(c.status(), `чужая cookie, ${id}`).toBe(404);
      }
    }
  });

  test("вошедший владелец: ручка несуществующей — 404, существующей — 200; мусорные номера — 404; самый короткий допустимый номер — экран «нет такой»; короче — 404", async ({ page, baseURL }) => {
    await vojti(page, baseURL, 1600);
    expect((await page.request.get(`/api/admin/uploads/${NET_TAKOJ}`)).status()).toBe(404);
    expect((await page.request.get(`/api/admin/uploads/${EST}`)).status()).toBe(200);
    expect((await page.request.get("/api/admin/uploads/a%20b")).status(), "номер с пробелом").toBe(404);
    expect((await page.request.get("/api/admin/uploads/коротко")).status(), "с русскими буквами").toBe(404);
    expect((await page.request.get(`/api/admin/uploads/${"z".repeat(41)}`)).status(), "слишком длинный номер").toBe(404);
    await otkrytNetTakoj(page, "abcdef");   // самый короткий допустимый номер: загрузки нет — тот же экран
    const r = await page.goto("/admin/uploads/x1");   // короче допустимого: не экран «нет такой», а обычная страница 404 (номер проверяет сама страница)
    expect(r?.status(), "слишком короткий номер — 404").toBe(404);
    await expect(page.getByRole("heading", { level: 1, name: /^Загрузка / })).toHaveCount(0);
  });
});
