import { spawn, type ChildProcess } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, statSync } from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import postgres from "postgres";
import { LK_COOKIE, signLkToken } from "@/lib/lk/session";

// Z3352 · задача плана Астры № 594 (тип В, M6, состояние `zadaniya-pusto`): независимая проверка экрана «Кабинет партнёра → Задания», когда у компании заданий ещё нет.
// КОД ЭКРАНА НЕ МЕНЯЛСЯ. Экран — app/lk/(kabinet)/zadaniya/page.tsx → components/lk/PlansView.tsx, данные — /api/lk/plans (lib/lk/plans.ts). Состояние «пусто» в коде — `never`:
// список пуст, фильтров и поиска нет, `counts.all === 0`. Слова макета — maket-vse/sverka-en-dannye/izvlecheno.json, ключ m6 → zadaniya-pusto.
// ГЛАВНОЕ, что нашла проверка: три фразы макета в коде сказаны иначе (подзаголовок, пояснение под «Заданий пока нет» и подпись кнопки «＋ Загрузить планировку» — в коде значок «+» и «Загрузить планировку»).
// Они оформлены как test.fixme с причиной (их ровно 3, перечислены в сдаче), а один обычный тест ФИКСИРУЕТ слова, которые на экране сейчас: когда слова поменяют, он покраснеет и подскажет заменить fixme проверками.
// Данные: свои партнёры и сотрудники (пометка прогона) в ПУСТОЙ тестовой базе (`TEST_DATABASE_URL`, схема db/init целиком) — у них заданий нет; ещё один партнёр с одним заданием — контроль, что «пусто» не показывается всегда.
// Свой сервер на своём порту; вход — настоящая подписанная cookie `lk_partner` (`lib/lk/session.ts`) с тестовым ключом. Нет тестовой базы — проверки пропускаются с причиной.
// Кадры — в папку `M6_KADRY_DIR` (по умолчанию `test-results/lk-m6-zadaniya-pusto`).

const KEY = "e2e-m6-zadaniya-pusto-owner-key-0123456789abcdef"; // ≥ 32 знаков, только для этого сервера
const DB = process.env.TEST_DATABASE_URL;
const KADRY = path.resolve(process.env.M6_KADRY_DIR || "test-results/lk-m6-zadaniya-pusto");
const WIDTHS = [375, 768, 1600, 1920] as const;
const METKA = `e2e-m6-${Date.now().toString(36)}`;
const ENV = { TRIAL_OWN_KEY: KEY } as unknown as NodeJS.ProcessEnv;

type Who = "admin" | "accountant" | "agentTry" | "agentNo" | "stopped" | "withJob";
const token: Partial<Record<Who, string>> = {};
const partnerIds: string[] = [];
let server: ChildProcess | null = null;
let pg: ReturnType<typeof postgres> | null = null;
let base = "";
let tail = "";

const freePort = (): Promise<number> => new Promise((res, rej) => { const s = net.createServer(); s.once("error", rej); s.listen(0, "127.0.0.1", () => { const p = (s.address() as net.AddressInfo).port; s.close(() => res(p)); }); });

async function waitUp(url: string, ms: number): Promise<void> {
  const t0 = Date.now();
  for (;;) {
    try { await fetch(url, { redirect: "manual" }); return; } catch { /* ещё не слушает */ }
    if (server?.exitCode !== null && server?.exitCode !== undefined) throw new Error(`сервер приложения завершился (код ${server.exitCode}): ${tail.slice(-600)}`);
    if (Date.now() - t0 > ms) throw new Error(`сервер приложения не ответил за ${ms / 1000} с: ${tail.slice(-600)}`);
    await new Promise((r) => setTimeout(r, 500));
  }
}

const phone = (): string => `7900${String(Math.floor(Math.random() * 1e7)).padStart(7, "0")}`;

test.describe.configure({ mode: "serial" });

test.beforeAll(async () => {
  test.skip(!DB, "нет TEST_DATABASE_URL — нужна ПУСТАЯ тестовая база со схемой db/init; без неё сотрудников партнёра не завести");
  test.setTimeout(300_000);
  pg = postgres(DB!, { max: 2, onnotice: () => undefined });
  const main = `${METKA}-a`;
  const stop = `${METKA}-s`;
  const job = `${METKA}-j`;
  partnerIds.push(main, stop, job);
  await pg`insert into partners (id, name, mode) values (${main}, ${"Проверка M6 пусто " + METKA}, 'test')`;
  await pg`insert into partners (id, name, mode, stopped) values (${stop}, ${"Проверка M6 остановлен " + METKA}, 'test', true)`;
  await pg`insert into partners (id, name, mode) values (${job}, ${"Проверка M6 с заданием " + METKA}, 'test')`;
  const mk = async (who: Who, partnerId: string, role: "admin" | "accountant" | "agent", canTry = false) => {
    const [st] = await pg!`insert into partner_staff (partner_id, phone, role, can_try) values (${partnerId}, ${phone()}, ${role}, ${canTry}) returning id`;
    const t = signLkToken(Number(st!.id), Date.now(), ENV);
    if (!t) throw new Error("не получилось подписать вход сотрудника");
    token[who] = t;
  };
  await mk("admin", main, "admin");
  await mk("accountant", main, "accountant");
  await mk("agentTry", main, "agent", true);
  await mk("agentNo", main, "agent", false);
  await mk("stopped", stop, "admin");
  await mk("withJob", job, "admin");
  // контроль: у этого партнёра одно задание — список не пустой
  await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, source_channel, legacy, created_at, result_expires_at, expires_at)
    values (${`${METKA}-job0001`.slice(0, 22).padEnd(22, "x")}, 'done', 'image/png', 10, ${job}, 'lk', false, now(), now() + interval '300 days', now() + interval '300 days')`;
  const snap = mkdtempSync(path.join(os.tmpdir(), "m6-zadaniya-snap-"));
  const port = await freePort();
  base = `http://127.0.0.1:${port}`;
  const built = existsSync(".next/BUILD_ID");
  server = spawn("pnpm", ["exec", "next", built ? "start" : "dev", "-p", String(port), "-H", "127.0.0.1"], {
    env: { ...process.env, TRIAL_OWN_KEY: KEY, DATABASE_URL: DB!, CATALOG_SNAPSHOT_DIR: snap, REMLAB_FAKE_AI: "1", NEXT_TELEMETRY_DISABLED: "1" },
    stdio: ["ignore", "pipe", "pipe"],
  });
  const keep = (b: Buffer) => { tail = (tail + b.toString()).slice(-4000); };
  server.stdout?.on("data", keep);
  server.stderr?.on("data", keep);
  await waitUp(`${base}/api/health`, 120_000);
  mkdirSync(KADRY, { recursive: true });
});

test.afterAll(async () => {
  server?.kill("SIGTERM");
  const q = pg;
  if (!q) return;
  try {
    for (const id of partnerIds) {
      await q`delete from trial_jobs where partner_id = ${id}`.catch(() => undefined);
      await q`delete from partner_staff where partner_id = ${id}`.catch(() => undefined);
      await q`delete from partners where id = ${id}`.catch(() => undefined);
    }
  } finally {
    await q.end();
  }
});

async function otkryt(page: Page, who: Who | null): Promise<void> {
  await page.context().clearCookies();
  if (who) await page.context().addCookies([{ name: LK_COOKIE, value: token[who]!, url: base }]);
  await page.goto(`${base}/lk/zadaniya`, { waitUntil: "load" });
}
const pathOf = (page: Page): string => new URL(page.url()).pathname;
const zagolovok = (page: Page) => page.getByRole("heading", { level: 1, name: "Задания" });
const pusto = (page: Page) => page.getByRole("heading", { level: 2, name: "Заданий пока нет" });
const knopka = (page: Page) => page.getByRole("button", { name: "Загрузить планировку", exact: true });
/** Дождаться, что данные пришли: либо «пусто», либо таблица; `next dev` при первом открытии компилирует страницу и ручку — даём до 60 с. */
async function gotovo(page: Page): Promise<void> {
  await expect(zagolovok(page)).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("Загружаем задания…")).toHaveCount(0, { timeout: 60_000 });
}

test.describe("M6 Задания · zadaniya-pusto", () => {
  test("права: без входа, с битой и с чужой подписью страница ведёт на вход, ручка отвечает 401", async ({ page, request }) => {
    await otkryt(page, null);
    await page.waitForURL(/\/lk\/vhod/, { timeout: 60_000 });
    expect(pathOf(page)).toBe("/lk/vhod");
    await page.context().clearCookies();
    await page.context().addCookies([{ name: LK_COOKIE, value: "1.2.abc", url: base }]);
    await page.goto(`${base}/lk/zadaniya`, { waitUntil: "load" });
    expect(pathOf(page), "битая подпись").toBe("/lk/vhod");
    const chuzhoj = signLkToken(1, Date.now(), { TRIAL_OWN_KEY: "e2e-chuzhoj-klyuch-0123456789abcdefghij" } as unknown as NodeJS.ProcessEnv)!;
    await page.context().clearCookies();
    await page.context().addCookies([{ name: LK_COOKIE, value: chuzhoj, url: base }]);
    await page.goto(`${base}/lk/zadaniya`, { waitUntil: "load" });
    expect(pathOf(page), "подпись чужим ключом").toBe("/lk/vhod");
    expect((await request.get(`${base}/api/lk/plans`)).status(), "ручка без входа").toBe(401);
    expect((await request.get(`${base}/api/lk/plans`, { headers: { cookie: `${LK_COOKIE}=${chuzhoj}` } })).status(), "ручка с чужой подписью").toBe(401);
  });

  test("права: подпись входа проверяется — у настоящего сотрудника подмена подписи, срока или номера отклоняется (страница ведёт на вход, ручка 401)", async ({ page, request }) => {
    // предыдущий тест берёт подпись ЧУЖИМ ключом и номер 1 — такого сотрудника в базе может не быть, и тест прошёл бы даже без проверки подписи (мутант «подпись не проверяется» выжил);
    // здесь подделка — на НАСТОЯЩЕМ сотруднике: без проверки подписи любая из трёх пустила бы как администратора
    const [id, until, mac] = token.admin!.split(".") as [string, string, string];
    const poddelki: [string, string][] = [
      ["нулевая подпись", `${id}.${until}.${"0".repeat(64)}`],
      ["срок продлён, подпись прежняя", `${id}.${Number(until) + 36_000_000}.${mac}`],
      ["номер соседнего сотрудника, подпись прежняя", `${Number(id) + 1}.${until}.${mac}`],
    ];
    const kontrol = await request.get(`${base}/api/lk/plans`, { headers: { cookie: `${LK_COOKIE}=${token.admin}` } });
    expect(kontrol.status(), "контроль: настоящий вход пускает (иначе проверка подделок ничего не доказывает)").toBe(200);
    for (const [imya, t] of poddelki) {
      expect((await request.get(`${base}/api/lk/plans`, { headers: { cookie: `${LK_COOKIE}=${t}` } })).status(), `ручка: ${imya}`).toBe(401);
      await page.context().clearCookies();
      await page.context().addCookies([{ name: LK_COOKIE, value: t, url: base }]);
      await page.goto(`${base}/lk/zadaniya`, { waitUntil: "load" });
      expect(pathOf(page), `страница: ${imya}`).toBe("/lk/vhod");
    }
  });

  test("ручка: у компании без заданий — 200, пустой список, «всего» 0, пакет не исчерпан", async ({ request }) => {
    const r = await request.get(`${base}/api/lk/plans`, { headers: { cookie: `${LK_COOKIE}=${token.admin}` } });
    expect(r.status()).toBe(200);
    const j = (await r.json()) as { items: unknown[]; counts: { all: number }; exhausted: boolean; readOnly: boolean };
    expect(j.items).toEqual([]);
    expect(j.counts.all).toBe(0);
    expect(j.exhausted, "пакета не было — «Пакет закончился» не показывается").toBe(false);
    expect(j.readOnly).toBe(false);
  });

  for (const [who, kto, vidit] of [["admin", "администратор", true], ["accountant", "бухгалтер", false], ["agentTry", "агент с правом загрузки", true], ["agentNo", "агент без права загрузки", false]] as const) {
    test(`роли: ${kto} видит «Заданий пока нет» и ${vidit ? "кнопку «Загрузить планировку»" : "НЕ видит кнопку «Загрузить планировку»"}`, async ({ page }) => {
      await page.setViewportSize({ width: 1600, height: 900 });
      await otkryt(page, who);
      await gotovo(page);
      expect(pathOf(page)).toBe("/lk/zadaniya");
      await expect(pusto(page)).toBeVisible();
      await expect(knopka(page)).toHaveCount(vidit ? 1 : 0);
    });
  }

  test("роли: остановленная компания видит «Заданий пока нет» и заметку об остановке, кнопки загрузки нет", async ({ page }) => {
    // кнопку убирает уже `permsOf` (readOnly оставляет только права чтения): убрать `!readOnly` из `canUploadHere` экран не меняет — такой мутант равнозначен, этим тестом не ловится
    // и не должен; ловится он, если сломать `permsOf` (lib/access/roles.ts)
    await page.setViewportSize({ width: 1600, height: 900 });
    await otkryt(page, "stopped");
    await gotovo(page);
    await expect(pusto(page)).toBeVisible();
    await expect(page.getByText(/Работа с вами остановлена/)).toBeVisible();
    await expect(knopka(page)).toHaveCount(0);
  });

  test("состав: заголовок и подзаголовок, блок «Заданий пока нет» с пояснением, кнопка; поиска, фильтров, таблицы, «Ничего не найдено» и «Пакет закончился» нет", async ({ page }) => {
    await page.setViewportSize({ width: 1600, height: 900 });
    await otkryt(page, "admin");
    await gotovo(page);
    await expect(page.getByText("Планировки, которые вы отправили, и срок действия их тура")).toBeVisible();
    await expect(page.getByRole("region", { name: "Заданий пока нет" })).toBeVisible();
    await expect(page.getByRole("region", { name: "Заданий пока нет" })).toContainText(/^Заданий пока нет\s*Здесь появятся планировки/);
    await expect(knopka(page)).toBeVisible();
    await expect(page.getByRole("searchbox")).toHaveCount(0);
    await expect(page.getByPlaceholder("Номер задания или ваш номер")).toHaveCount(0);
    await expect(page.getByRole("table")).toHaveCount(0);
    await expect(page.getByRole("grid")).toHaveCount(0);
    for (const t of ["Ничего не найдено", "Пакет закончился", "Не получилось загрузить задания", "Сбросить фильтры"]) await expect(page.getByText(t), `«${t}»`).toHaveCount(0);
  });

  test("контроль: у компании с одним заданием «Заданий пока нет» не показывается, есть поиск и список", async ({ page }) => {
    await page.setViewportSize({ width: 1600, height: 900 });
    await otkryt(page, "withJob");
    await gotovo(page);
    await expect(page.getByPlaceholder("Номер задания или ваш номер")).toBeVisible({ timeout: 30_000 });
    await expect(pusto(page)).toHaveCount(0);
    await expect(page.getByRole("grid")).toBeVisible();
    await expect(page.getByRole("rowheader").filter({ hasText: "e2e-m6" }).first()).toBeVisible();
  });

  test("действие: «Загрузить планировку» открывает окно, Esc закрывает, страница остаётся на месте", async ({ page }) => {
    await page.setViewportSize({ width: 1600, height: 900 });
    await otkryt(page, "admin");
    await gotovo(page);
    await knopka(page).click();
    await expect(page.getByRole("dialog", { name: "Загрузить планировку" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog")).toHaveCount(0);
    expect(pathOf(page)).toBe("/lk/zadaniya");
    await expect(pusto(page)).toBeVisible();
  });

  test("фиксация: слова на экране сейчас — подзаголовок «Планировки, которые вы отправили…», пояснение про «отправит ваш сайт», значок «+» у кнопки; слов макета «Ваши планировки и срок тура» и «＋» нет", async ({ page }) => {
    await page.setViewportSize({ width: 1600, height: 900 });
    await otkryt(page, "admin");
    await gotovo(page);
    await expect(page.getByText("Ваши планировки и срок тура", { exact: true }), "слова макета появились — замените fixme проверками").toHaveCount(0);
    await expect(page.getByText("Здесь появятся планировки с вашего сайта или загруженные вами.", { exact: true }), "слова макета появились — замените fixme проверками").toHaveCount(0);
    await expect(page.getByText("＋", { exact: false }), "в макете «＋» — полноширинный плюс в подписи кнопки; в коде значок").toHaveCount(0);
    await expect(page.getByRole("region", { name: "Заданий пока нет" })).toContainText("номер задания, статус и срок действия тура");
  });

  test.fixme("zadaniya-pusto: подзаголовок «Ваши планировки и срок тура» — В КОДЕ иначе: «Планировки, которые вы отправили, и срок действия их тура»", async () => {
    // когда слова совпадут: page.getByText("Ваши планировки и срок тура") виден под заголовком «Задания»
  });

  test.fixme("zadaniya-pusto: пояснение «Здесь появятся планировки с вашего сайта или загруженные вами.» — В КОДЕ длиннее и иначе: «…которые отправит ваш сайт или которые вы загрузите сами кнопкой…»", async () => {
    // когда слова совпадут: точное предложение из макета под «Заданий пока нет»
  });

  test.fixme("zadaniya-pusto: подпись кнопки «＋ Загрузить планировку» — В КОДЕ «Загрузить планировку» со значком-иконкой, без символа «＋» в тексте", async () => {
    // когда решат: либо макет правят под значок, либо подпись — с символом; имя кнопки для читателя экрана — «Загрузить планировку»
  });

  for (const w of WIDTHS) {
    test(`ширина ${w}: нет горизонтальной прокрутки, заголовок, блок «Заданий пока нет» и кнопка в пределах экрана, кадр сохранён`, async ({ page }) => {
      await page.setViewportSize({ width: w, height: w <= 768 ? 900 : 1000 });
      await otkryt(page, "admin");
      await gotovo(page);
      await expect(pusto(page)).toBeVisible();
      const m = await page.evaluate(() => {
        const de = document.documentElement;
        const rect = (e: Element | null) => { const r = e!.getBoundingClientRect(); return { x: r.x, r: r.right }; };
        const h1 = rect(document.querySelector("[role=heading][aria-level='1']"));
        const sec = rect(document.querySelector("section[aria-label='Заданий пока нет']"));
        const btn = rect(Array.from(document.querySelectorAll("button")).find((b) => b.textContent?.includes("Загрузить планировку"))!);
        return { sw: de.scrollWidth, cw: de.clientWidth, bodySw: document.body.scrollWidth, h1, sec, btn };
      });
      expect(m.sw, `${w}: прокрутка вбок (scrollWidth ${m.sw} > ${m.cw})`).toBeLessThanOrEqual(m.cw);
      expect(m.bodySw, `${w}: body шире экрана`).toBeLessThanOrEqual(m.cw);
      for (const [n, r] of [["заголовок", m.h1], ["блок", m.sec], ["кнопка", m.btn]] as const) {
        expect(r.x, `${w}: ${n} левее экрана`).toBeGreaterThanOrEqual(0);
        expect(r.r, `${w}: ${n} правее экрана`).toBeLessThanOrEqual(w + 0.5);
      }
      const file = path.join(KADRY, `zadaniya-pusto-${w}.png`);
      await page.screenshot({ path: file, fullPage: true });
      expect(statSync(file).size, `${w}: кадр не пустой`).toBeGreaterThan(3000);
      console.log(`КАДР ${w}: ${file} (${statSync(file).size} байт)`);
    });
  }

  for (const w of [375, 1600] as const) {
    test(`доступность ${w}: у каждой ссылки и кнопки есть название, один заголовок первого уровня, клавиатура доходит до кнопки загрузки и фокус виден`, async ({ page }) => {
      await page.setViewportSize({ width: w, height: 900 });
      await otkryt(page, "admin");
      await gotovo(page);
      await expect(pusto(page)).toBeVisible();
      const bad = await page.evaluate(() => {
        const name = (e: Element): string => (e.getAttribute("aria-label") || e.getAttribute("title") || (e as HTMLElement).innerText || e.textContent || "").trim()
          || Array.from(e.querySelectorAll("img[alt],svg[aria-label],[aria-label]")).map((x) => x.getAttribute("alt") || x.getAttribute("aria-label") || "").join("").trim();
        return Array.from(document.querySelectorAll("a[href],button,[role=button],[role=tab]")).filter((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && !name(e); })
          .map((e) => e.outerHTML.slice(0, 120));
      });
      expect(bad, `${w}: видимые ссылки/кнопки без названия`).toEqual([]);
      expect(await page.getByRole("heading", { level: 1 }).count(), "один h1").toBe(1);
      await page.mouse.click(1, 1);
      const kuda: string[] = [];
      let doshla = false;
      for (let i = 0; i < 30 && !doshla; i++) {
        await page.keyboard.press("Tab");
        const f = await page.evaluate(() => {
          const e = document.activeElement as HTMLElement | null;
          if (!e || e === document.body) return null;
          const s = getComputedStyle(e); const r = e.getBoundingClientRect();
          return { tag: e.tagName, text: (e.textContent || "").trim().slice(0, 30), vidno: r.width > 0 && r.height > 0, ring: (s.outlineStyle !== "none" && parseFloat(s.outlineWidth) > 0) || (s.boxShadow !== "none" && s.boxShadow !== "") };
        });
        if (!f) continue;
        kuda.push(`${f.tag}:${f.ring ? "кольцо" : "БЕЗ"}`);
        expect(f.vidno, `${w}: фокус на невидимом элементе`).toBe(true);
        expect(f.ring, `${w}: у сфокусированного ${f.tag} «${f.text}» не видно кольца фокуса`).toBe(true);
        if (f.tag === "BUTTON" && f.text.includes("Загрузить планировку")) doshla = true;
      }
      expect(doshla, `${w}: Tab не дошёл до кнопки «Загрузить планировку» за 30 нажатий (${kuda.join(" → ")})`).toBe(true);
      console.log(`ФОКУС ${w}: ${kuda.join(" → ")}`);
    });
  }
});
