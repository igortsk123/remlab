import { promises as fs } from "node:fs";
import { spawn, type ChildProcess } from "node:child_process";
import { createHmac } from "node:crypto";
import net from "node:net";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import postgres from "postgres";

// Независимая e2e-проверка УЖЕ работающего экрана q70 «Проверка мешей», состояние «карточка» (/lab/mesh-check, план Астры № 363, Z3112):
// действия (✓ Ок, ✕ Брак, повтор снимает, комментарий), права (кто видит доску, кто нет), ширины 375/768/1600/1920 без горизонтальной
// прокрутки, доступность (подписи у кнопок, фокус), кадр на каждую ширину. Код экрана не меняется.
// Данные карточки — из макета (maket-vse/sverka-en-dannye/izvlecheno.json, ключ q70, состояние «kartochka»): «Диван-кровать Мелоди серый»,
// артикул 80412345, попытка 2, комментарий «спинка кривая, подлокотник справа плоский». Строка с префиксом `e2e-q70-` кладётся в ПУСТУЮ тестовую
// базу (TEST_DATABASE_URL) и убирается после прогона; рабочую базу и стенд тест не трогает. Свой сервер приложения на своём порту (Q70_E2E_PORT).
// Чего здесь нет: окно увеличения (нужно фото или снимок модели — внешних картинок на тестовой базе нет), 3D-окно (нужен залитый GLB),
// вид «карточки» из макета с блоками «Товар / Путь в 3D / История» — в коде экрана их ещё нет (отдельные задачи плана).

const DB = process.env.TEST_DATABASE_URL;
test.skip(!DB, "нужна TEST_DATABASE_URL (пустая тестовая база)");
test.describe.configure({ mode: "serial" });

// порт — свободный, выбирает ОС (прежний фиксированный 3011 мог быть занят чужим или забытым сервером, и тест тогда бы ходил не на свой сервер)
let PORT = Number(process.env.Q70_E2E_PORT) || 0;
let BASE = "";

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
const SECRET = "e2e-q70-secret-0123456789abcdef";
const SKU = "e2e-q70-80412345";
const NAME = "Диван-кровать Мелоди серый";
const NOTE = "спинка кривая, подлокотник справа плоский";
const WHO = "Анна";
const WIDTHS = [375, 768, 1600, 1920] as const;

let pg: ReturnType<typeof postgres>;
let server: ChildProcess | null = null;
let itemId = 0;

const cookie = () => createHmac("sha256", SECRET).update("mesh-review-ok").digest("hex"); // как lib/mesh-review/auth.ts: кука проверяющего

async function waitUp(): Promise<void> {
  const end = Date.now() + 120_000;
  while (Date.now() < end) {
    if (server && server.exitCode !== null) throw new Error(`свой сервер приложения закрылся с кодом ${server.exitCode}`);
    try {
      if ((await fetch(`${BASE}/lab/mesh-check`)).status < 500) return;
    } catch {
      // сервер ещё не поднялся
    }
    await new Promise((r) => setTimeout(r, 1000));
  }
  throw new Error("сервер приложения не поднялся за 120 с");
}

async function cleanItem(): Promise<void> {
  await pg`delete from mesh_audit_marks where item_id = ${itemId}`;
  await pg`delete from mesh_audit_notes where item_id = ${itemId}`;
  await pg`delete from mesh_audit_decisions where item_id = ${itemId}`;
  await pg`delete from mesh_audit_cancellations where item_id = ${itemId}`;
  await pg`update mesh_audit_items set mark = null, mark_at = null, mark_by = null, mark_was_bad = false, note = null, note_seq = null,
           status = 'open', manual_attempts = 0, rework_status = null, rework_error = null where id = ${itemId}`;
}

test.beforeAll(async () => {
  pg = postgres(DB!, { max: 2, onnotice: () => undefined });
  const dir = path.join(process.cwd(), "db/init");
  await pg.begin(async (tx) => {
    await tx`select pg_advisory_xact_lock(2026110999)`;
    for (const f of (await fs.readdir(dir)).filter((n) => /^\d{3}-.*\.sql$/.test(n)).sort()) await tx.unsafe(await fs.readFile(path.join(dir, f), "utf8"));
  });
  const [row] = await pg<{ id: number }[]>`
    insert into mesh_audit_items (sku, generation_key, role, name, model_path, attempt, seed, generated_at)
    values (${SKU}, 'g1', 'диван', ${NAME}, 'e2e-q70/model.glb', 2, 7, '2026-12-28T14:02:00Z')
    on conflict (sku) do update set generation_key = 'g1', name = excluded.name, role = 'диван', attempt = 2
    returning id`;
  itemId = row!.id;
  await cleanItem();
  // сервер — напрямую (не через `pnpm start`: обёртку гасили, а сам next-server оставался работать) и своей группой процессов, чтобы погасить целиком
  if (!PORT) PORT = await freePort();
  BASE = `http://127.0.0.1:${PORT}`;
  server = spawn(process.execPath, [path.join(process.cwd(), "node_modules/next/dist/bin/next"), "start", "-p", String(PORT)], {
    env: { ...process.env, DATABASE_URL: DB!, MESH_REVIEW_SECRET: SECRET, REMLAB_FAKE_AI: "1" },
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
  if (pg && itemId) {
    await pg`delete from mesh_audit_marks where item_id = ${itemId}`;
    await pg`delete from mesh_audit_notes where item_id = ${itemId}`;
    await pg`delete from mesh_audit_decisions where item_id = ${itemId}`;
    await pg`delete from mesh_audit_cancellations where item_id = ${itemId}`;
    await pg`delete from mesh_audit_items where id = ${itemId} and sku = ${SKU}`;
  }
  await pg?.end();
});

test.beforeEach(async () => {
  await cleanItem();
});

/** Владелец-проверяющий: кука входа и имя «кто проверяет» в браузере, баннер cookie уже закрыт (как e2e/cookies-seen.json, но для этого порта). */
async function asReviewer(page: Page, who: string | null = WHO): Promise<void> {
  await page.context().addCookies([{ name: "mesh_review", value: cookie(), url: BASE }]);
  await page.addInitScript((w) => {
    localStorage.setItem("remlab-cookies", "ok");
    if (w) localStorage.setItem("mesh-check-reviewer", w);
  }, who);
}

const card = (page: Page) => page.locator(`section[data-sku="${SKU}"]`);
const okBtn = (page: Page) => card(page).getByRole("button", { name: "✓ Ок" });
const badBtn = (page: Page) => card(page).getByRole("button", { name: "✕ Брак" });
const noteBox = (page: Page) => card(page).getByRole("textbox", { name: "Комментарий к модели, необязательно" });
const dbItem = async () => (await pg<{ mark: string | null; mark_by: string | null; status: string; manual_attempts: number; note: string | null }[]>`
  select mark, mark_by, status, manual_attempts, note from mesh_audit_items where id = ${itemId}`)[0]!;

test.describe("права: кто видит карточку, кто нет", () => {
  test("без входа — окно входа, карточки нет; с чужой кукой — то же", async ({ page, context }) => {
    await page.addInitScript(() => localStorage.setItem("remlab-cookies", "ok"));
    await page.goto(`${BASE}/lab/mesh-check`);
    await expect(page.getByRole("heading", { name: "Приёмка мешей — вход" })).toBeVisible();
    await expect(page.getByLabel("Код доступа")).toBeVisible();
    await expect(page.getByText(NAME)).toHaveCount(0);
    await expect(page.locator("section[data-sku]")).toHaveCount(0);
    await context.addCookies([{ name: "mesh_review", value: "0".repeat(64), url: BASE }]);
    await page.goto(`${BASE}/lab/mesh-check`);
    await expect(page.getByRole("heading", { name: "Приёмка мешей — вход" })).toBeVisible();
    await expect(page.getByText(NAME)).toHaveCount(0);
  });

  test("без входа ручки «ок/брак» и комментария отвечают 401 и ничего не пишут", async ({ request }) => {
    const press = await request.post(`${BASE}/api/lab/mesh-audit/marks`, { data: { itemId, generationKey: "g1", press: "ok", expected: null, reviewer: "Чужой", idemKey: "e2e-q70-no-cookie" } });
    expect(press.status()).toBe(401);
    const note = await request.post(`${BASE}/api/lab/mesh-audit/notes`, { data: { itemId, generationKey: "g1", body: "чужой", seq: 1, opId: "e2e-q70-no-cookie", editorId: "x", reviewer: "Чужой" } });
    expect(note.status()).toBe(401);
    expect(await dbItem()).toMatchObject({ mark: null, note: null, status: "open" });
  });

  test("с кукой проверяющего без имени — сперва «Кто проверяет?», кнопка «Начать» закрыта, пока имя пустое; после имени — карточка", async ({ page }) => {
    await asReviewer(page, null);
    await page.goto(`${BASE}/lab/mesh-check`);
    await expect(page.getByRole("heading", { name: "Кто проверяет?" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Начать" })).toBeDisabled();
    await expect(card(page)).toHaveCount(0);
    await page.getByLabel("Имя").fill(WHO);
    await page.getByRole("button", { name: "Начать" }).click();
    await expect(card(page)).toBeVisible();
    await expect(page.getByText(`проверяет ${WHO}`)).toBeVisible();
  });
});

test.describe("карточка: что на ней и какие действия работают", () => {
  test("заголовок, служебная строка, итог «проверено 0 из 1», обе кнопки не нажаты, комментарий пуст", async ({ page }) => {
    await asReviewer(page);
    await page.goto(`${BASE}/lab/mesh-check`);
    await expect(card(page)).toBeVisible();
    await expect(card(page).getByRole("heading", { level: 2 })).toHaveText(`#1 · ${NAME}`);
    await expect(card(page)).toContainText(`диван · ${SKU} · `);
    await expect(card(page)).toContainText("попытка 2 (seed 7)");
    await expect(card(page)).toContainText("фото товара не загружено");
    await expect(card(page)).toContainText("3D — в другой партии");
    await expect(page.getByRole("heading", { level: 1, name: "Проверка мешей" })).toBeVisible();
    await expect(page.getByText("проверено 0 из 1 · 0 %")).toBeVisible();
    await expect(okBtn(page)).toHaveAttribute("aria-pressed", "false");
    await expect(badBtn(page)).toHaveAttribute("aria-pressed", "false");
    await expect(noteBox(page)).toHaveValue("");
  });

  test("«✓ Ок» записывается с именем проверяющего и меняет итог; повтор снимает", async ({ page }) => {
    await asReviewer(page);
    await page.goto(`${BASE}/lab/mesh-check`);
    await okBtn(page).click();
    await expect(okBtn(page)).toHaveAttribute("aria-pressed", "true");
    await expect(badBtn(page)).toHaveAttribute("aria-pressed", "false");
    await expect(page.getByText("проверено 1 из 1 · 100 %")).toBeVisible();
    expect(await dbItem()).toMatchObject({ mark: "ok", mark_by: WHO, status: "open" });
    await page.reload();
    await expect(okBtn(page)).toHaveAttribute("aria-pressed", "true"); // отметка переживает перезагрузку
    await okBtn(page).click();
    await expect(okBtn(page)).toHaveAttribute("aria-pressed", "false");
    await expect(page.getByText("проверено 0 из 1 · 0 %")).toBeVisible();
    expect(await dbItem()).toMatchObject({ mark: null, status: "open" });
  });

  test("«✕ Брак» уходит на переделку с именем и комментарием; повтор снимает брак", async ({ page }) => {
    await asReviewer(page);
    await page.goto(`${BASE}/lab/mesh-check`);
    await noteBox(page).fill(NOTE);
    await badBtn(page).click(); // перед «браком» комментарий досылается, решение уходит с последней версией
    await expect(badBtn(page)).toHaveAttribute("aria-pressed", "true");
    await expect(okBtn(page)).toHaveAttribute("aria-pressed", "false");
    await expect(card(page)).toContainText("брак · уйдёт на переделку 1 из");
    expect(await dbItem()).toMatchObject({ mark: "bad", mark_by: WHO, status: "redo_requested", manual_attempts: 1 });
    const [d] = await pg<{ reviewer: string; comment: string | null }[]>`select reviewer, comment from mesh_audit_decisions where item_id = ${itemId}`;
    expect(d).toMatchObject({ reviewer: WHO, comment: NOTE });
    await badBtn(page).click();
    await expect(badBtn(page)).toHaveAttribute("aria-pressed", "false");
    await expect(card(page)).not.toContainText("уйдёт на переделку");
    expect(await dbItem()).toMatchObject({ mark: null, status: "open", manual_attempts: 0 });
  });

  test("комментарий сохраняется сам («сохранено ✓»), переживает перезагрузку и не трогает отметку", async ({ page }) => {
    await asReviewer(page);
    await page.goto(`${BASE}/lab/mesh-check`);
    await noteBox(page).fill(NOTE);
    await noteBox(page).blur();
    await expect(card(page).getByText("сохранено ✓")).toBeVisible();
    expect(await dbItem()).toMatchObject({ note: NOTE, mark: null, status: "open" });
    await page.reload();
    await expect(noteBox(page)).toHaveValue(NOTE);
  });
});

test.describe("ширины и доступность", () => {
  for (const w of WIDTHS) {
    test(`ширина ${w}: без горизонтальной прокрутки, кнопки не уже 44 px по высоте, кадр`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width: w, height: w < 700 ? 800 : 1000 });
      await asReviewer(page);
      await page.goto(`${BASE}/lab/mesh-check`);
      await expect(card(page)).toBeVisible();
      await expect(okBtn(page)).toBeVisible();
      const m = await page.evaluate(() => {
        const de = document.documentElement;
        const sec = document.querySelector("section[data-sku]")!.getBoundingClientRect();
        return { scroll: de.scrollWidth, client: de.clientWidth, bodyScroll: document.body.scrollWidth, right: sec.right, left: sec.left };
      });
      expect(m.scroll, `страница шире окна на ${w}`).toBeLessThanOrEqual(m.client);
      expect(m.bodyScroll).toBeLessThanOrEqual(m.client);
      expect(m.left).toBeGreaterThanOrEqual(0);
      expect(m.right).toBeLessThanOrEqual(m.client);
      for (const b of [okBtn(page), badBtn(page)]) {
        const box = (await b.boundingBox())!;
        expect(box.height).toBeGreaterThanOrEqual(44);
        expect(box.width).toBeGreaterThanOrEqual(44);
      }
      const shot = testInfo.outputPath(`q70-kartochka-${w}.png`);
      await page.screenshot({ path: shot, fullPage: true });
      await testInfo.attach(`q70-kartochka-${w}`, { path: shot, contentType: "image/png" });
    });
  }

  test("доступность: у кнопок и поля есть названия, группа подписана, с клавиатуры доходим до Ок, Брак и комментария с видимым фокусом", async ({ page }) => {
    await asReviewer(page);
    await page.goto(`${BASE}/lab/mesh-check`);
    await expect(card(page).getByRole("group", { name: "Оценка модели" })).toBeVisible();
    await expect(okBtn(page)).toBeVisible();
    await expect(badBtn(page)).toBeVisible();
    await expect(noteBox(page)).toBeVisible();
    const seen = new Set<string>();
    for (let i = 0; i < 40 && seen.size < 3; i++) {
      await page.keyboard.press("Tab");
      const f = await page.evaluate(() => {
        const el = document.activeElement as HTMLElement | null;
        if (!el) return null;
        const cs = getComputedStyle(el);
        const label = el.getAttribute("aria-label") || (el.textContent ?? "").trim();
        const ring = (cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) > 0) || (cs.boxShadow !== "none" && cs.boxShadow !== "");
        return { label, ring, tag: el.tagName };
      });
      if (f && (f.label === "✓ Ок" || f.label === "✕ Брак" || f.label === "Комментарий к модели, необязательно")) {
        expect(f.ring, `у «${f.label}» при фокусе с клавиатуры нет видимой рамки`).toBe(true);
        seen.add(f.label);
      }
    }
    expect([...seen].sort()).toEqual(["Комментарий к модели, необязательно", "✓ Ок", "✕ Брак"]);
  });

  test("клавиатура: Enter на «✓ Ок» ставит отметку, как клик", async ({ page }) => {
    await asReviewer(page);
    await page.goto(`${BASE}/lab/mesh-check`);
    await okBtn(page).focus();
    await page.keyboard.press("Enter");
    await expect(okBtn(page)).toHaveAttribute("aria-pressed", "true");
    expect(await dbItem()).toMatchObject({ mark: "ok", mark_by: WHO });
  });
});
