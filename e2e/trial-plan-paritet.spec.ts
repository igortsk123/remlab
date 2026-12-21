import { promises as fs } from "node:fs";
import { createHash } from "node:crypto";
import path from "node:path";
import { expect, test, type APIRequestContext, type Page, type Route } from "@playwright/test";
import postgres from "postgres";
import { TRIAL_DB, TRIAL_DORABOTKA_BASE, TRIAL_DORABOTKA_DEMO, TRIAL_ETAZHI_OWN_KEY, TRIAL_TOKEN } from "./trial-env";

// Z105 — «один шаблон» (владелец TG 4013–4015: «любое изменение /try затрагивало и сотню и наоборот, это одна и та же страница»). СТОРОЖ: экран плана на НАСТОЯЩЕЙ странице тура
// (`tools/scout/flat215-demo/index.html`, свой сервер с `TRIAL_DORABOTKA=1`, ключ агента `k`) в трёх состояниях — свежее задание, после «Всё верно» (pd=1 + метка в браузере) и «как в сотне»
// (подтверждено на сервере, адрес staryj=1#plan) — на ПК 1280×800 и 375×667, RU и EN. Кнопка правки есть и доступна в каждом; после её нажатия набор кнопок и панелей совпадает
// ровно, включая вкладки «Вручную / Автоматом». Z105-Б (владелец TG 4070 «ок», «один вид»): три различия закрыты и сторожатся — (1) надписи ДО подтверждения одни («Планировка верна? ✎ Исправить · ✓ Всё верно,
// подтвердить»), (2) вкладки «Вручную / Автоматом» в правке есть в каждом состоянии, (3) после подтверждения (и после «Всё верно», и у подтверждённой «как в сотне») одна полоса «✓ Планировка подтверждена ·
// ссылка · ✎ Исправить · Скопировать · Смотреть в 3D →». Любая разница — падение. Кадры (до правки и в правке) — при заданной TRY_SNIMKI (папка). Без TEST_DATABASE_URL — пропуск.
// Парный юнит-сторож на новые ветвления страницы по режиму — `tests/unit/try-rezhim-vetvleniya.test.ts`.
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");
test.describe.configure({ mode: "serial" });

const BASE = TRIAL_DORABOTKA_BASE;
const OWN = TRIAL_ETAZHI_OWN_KEY;
const FIXTURE = path.join(process.cwd(), "tests/fixtures/trial-result-A.json");
const SHEET = path.join(process.cwd(), "tests/fixtures/trial-ask-sheet.jpg");
const PLAN = path.join(process.cwd(), "tests/fixtures/trial-plan-clean.json");
const AUTH = { Authorization: `Bearer ${TRIAL_TOKEN}` };
const VIEWS = [{ tag: "1280x800", width: 1280, height: 800 }, { tag: "375x667", width: 375, height: 667 }];
let pg: ReturnType<typeof postgres>;

test.beforeAll(async () => {
  // витрина: фикстура (манифест страницы) + НАСТОЯЩИЙ index.html — сервер закрепляет её за заданием при публикации
  const demo = path.join(process.cwd(), TRIAL_DORABOTKA_DEMO);
  await fs.cp(path.join(process.cwd(), "tests/fixtures/trial-demo"), demo, { recursive: true });
  await fs.copyFile(path.join(process.cwd(), "tools/scout/flat215-demo/index.html"), path.join(demo, "index.html"));
  pg = postgres(TRIAL_DB!, { max: 2, onnotice: () => undefined });
  const dir = path.join(process.cwd(), "db/init");
  await pg.begin(async (tx) => {
    await tx`select pg_advisory_xact_lock(2026110999)`;
    for (const f of (await fs.readdir(dir)).filter((n) => /^\d{3}-.*\.sql$/.test(n)).sort()) await tx.unsafe(await fs.readFile(path.join(dir, f), "utf8"));
  });
  await pg`update trial_jobs set status = 'cancelled', finished_at = now(), lease_until = null where status in ('queued', 'running')`;
});
test.afterAll(async () => { await pg?.end(); });

const ip = () => `10.12.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}`;
type Lease = { id: string; attempt: number; leaseToken: string };

async function upload(page: Page): Promise<{ id: string; k: string }> {
  await page.setExtraHTTPHeaders({ "x-forwarded-for": ip() });
  await page.goto(`${BASE}/try?lang=ru&o=${OWN}`);
  await page.locator('input[type="file"]').setInputFiles({ name: "plan-Z.jpg", mimeType: "image/jpeg", buffer: await fs.readFile(SHEET) });
  await page.getByTestId("try-listing").evaluate((el, v) => { (el as HTMLInputElement).value = v; }, "без размеров");
  await page.locator("form").getByRole("button", { name: "Построить 3D" }).click();
  await page.waitForURL(new RegExp(`/try/[A-Za-z0-9_-]{22}\\?k=[A-Za-z0-9_-]{22}&lang=ru&o=${OWN}$`), { timeout: 15_000 });
  const u = new URL(page.url());
  return { id: u.pathname.split("/").pop()!, k: u.searchParams.get("k")! };
}

async function claim(api: APIRequestContext, id: string): Promise<Lease> {
  const r = await api.post(`${BASE}/api/trial/worker/claim`, { headers: AUTH, data: { workerId: "e2e-dorabotka", version: "e2e" } });
  expect(r.status()).toBe(200);
  const { job } = (await r.json()) as { job: { id: string; attempt: number; leaseToken: string } | null };
  expect(job?.id).toBe(id);
  return { id, attempt: job!.attempt, leaseToken: job!.leaseToken };
}

/** Готовое задание с планом: claim → план Этажей → результат (как у `trial-etazhi.spec.ts`). */
async function ready(page: Page, request: APIRequestContext): Promise<{ id: string; k: string }> {
  const { id, k } = await upload(page);
  const lease = await claim(request, id);
  const geo = { w: 400, d: 300, title: "Гостиная", openings: [], radiators: [] };
  const panels = (JSON.parse(await fs.readFile(FIXTURE, "utf8")) as { panels: unknown[] }).panels;
  const bundle = JSON.stringify({ trial: { job_id: id, scale: "not_verified", panels }, room: geo, rooms_geo: { living: geo },
    apartment_rooms: [{ id: "living", furniture_state: "awaiting_check", furniture_text: "Size may be approximate." }],
    variants: [{ id: "trial-living", room_id: "living", style: "scandi", items: [], pending: false, furniture_state: "awaiting_check" }],
    feeds: {}, rules: {}, quiz: { questions: [{ id: "style" }] } });
  const pub = await request.post(`${BASE}/api/trial/worker/bundle`, { headers: AUTH, data: { ...lease, bundle, sha256: createHash("sha256").update(bundle).digest("hex") } });
  expect(pub.status(), await pub.text()).toBe(200);
  const plan = JSON.parse(await fs.readFile(PLAN, "utf8")) as unknown;
  const p = await request.post(`${BASE}/api/trial/worker/${id}/plan`, { headers: AUTH, data: { id, plan } });
  expect(p.status(), await p.text()).toBe(200);
  const base = JSON.parse(await fs.readFile(FIXTURE, "utf8")) as Record<string, unknown>;
  const etazhi = { reader: "etazhi", snapshot: { name: "20261217-0400", sha256: "cc572784ba580ec4c9a20e99148cf495d86f1b186b18126544f0f38843580ddc", date: "17.12.2026 04:00" }, verdict: "ready", verdictText: "Все комнаты сошлись с листом", rules: [], scale: { status: "area", lin: 0.02 }, sheetSha: "0123456789abcdef", readAt: "2026-12-17T04:00:00Z" };
  const result = { ...base, scale: { ...(base.scale as object), status: "area", lin: 0.02 }, etazhi };
  const r = await request.post(`${BASE}/api/trial/worker/result`, { headers: AUTH, data: { ...lease, result, spentUsd: 0.1 } });
  expect(r.status(), await r.text()).toBe(200);
  // Открытая страница результата по ссылке владельца сама уходит на «Страницу проверки» (TrialResult: location.replace) — ждём, чтобы этот переход не перебил следующий goto.
  await page.waitForURL(new RegExp(`/try/${id}/check\\?o=`), { timeout: 40_000 });
  return { id, k };
}
/** Разметка не меняется два кадра подряд (страница дорисовала). Ошибка «контекст уничтожен» — идёт перезагрузка, ждём дальше. */
async function quiet(page: Page) {
  await expect.poll(() => page.evaluate(() => new Promise<boolean>((res) => {
    let moved = false;
    const mo = new MutationObserver(() => { moved = true; });
    mo.observe(document.body, { subtree: true, childList: true, attributes: true, characterData: true });
    requestAnimationFrame(() => requestAnimationFrame(() => { mo.disconnect(); res(!moved); }));
  })).catch(() => false), { message: "страница не затихла (идёт перерисовка/перезагрузка)", timeout: 20_000 }).toBe(true);
}
const EDIT_OPEN = 'button[data-tr-op="open"]';

// ── Z105: паритет экрана плана ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
type Sost3 = "svezhee" | "vsyo-verno" | "sotnya";
const STATES: { id: Sost3; vid: "check" | "ok"; opisanie: string }[] = [
  { id: "svezhee", vid: "check", opisanie: "свежее задание: ссылка после загрузки (staryj=1#plan), не подтверждено" },
  { id: "vsyo-verno", vid: "ok", opisanie: "после «Всё верно»: pd=1 в адресе и метка в браузере" },
  { id: "sotnya", vid: "ok", opisanie: "как в сотне: подтверждено на сервере, адрес staryj=1#plan без pd — тот же вид «ok», что у /try после «Всё верно» (Z105-Б)" },
];
const LANGS = ["ru", "en"] as const;

/** Кнопки страницы, по которым сверяем: видимые, без кнопок самой полосы подтверждения (`data-trp` — «Всё верно»/«Скопировать»/«Смотреть в 3D» разные по смыслу; их надписи сверяет `polosa()`)
 *  и без счётчика/окон платной рамки Z44 (`data-z44r*`). Вкладки «Вручную/Автоматом» (`data-z44-tab`) — СВЕРЯЕМ: они должны быть в правке в каждом состоянии (Z105-Б). Подпись у «правки» не сверяем здесь — её сверяет `polosa()`. */
async function knopki(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const vis = (e: Element) => (e as HTMLElement).getClientRects().length > 0 && getComputedStyle(e).visibility !== "hidden";
    const out: string[] = [];
    for (const b of Array.from(document.querySelectorAll("button, a.btn, [role='button']"))) {
      if (!vis(b)) continue;
      const h = b as HTMLElement;
      if (h.dataset.trp) continue;
      if (Array.from(h.attributes).some((a) => a.name.startsWith("data-z44r")) || h.closest("[data-z44r-root], [data-z44r-bar]")) continue;
      const op = h.dataset.trOp;
      out.push(op === "open" ? "tr-op=open" : `${op ? "tr-op=" + op + "|" : ""}${(h.textContent || "").replace(/\s+/g, " ").trim()}${(h as HTMLButtonElement).disabled ? " [disabled]" : ""}`);
    }
    return out.sort();
  });
}

/** Надписи полосы подтверждения — по блокам слева направо через « | » (ссылка клиента — «<ссылка>»); `textContent`: короткая подпись телефона не прячет «, подтвердить». */
async function polosa(page: Page): Promise<string> {
  return page.locator("[data-tr-pd]").first().evaluate((el) => {
    const row = el.querySelector(".rw");
    if (!row) return "";
    return Array.from(row.children).map((c) => ((c as HTMLElement).hasAttribute("data-trp-url") ? "<ссылка>" : (c.textContent || "").replace(/\s+/g, " ").trim())).join(" | ");
  });
}
const POLOSA_CHECK = { ru: /^(Совпадает с листом\?|Планировка верна\?) \| ✎ Исправить \| ✓ Всё верно, подтвердить$/, en: /^(Does it match the sheet\?|Is the layout right\?) \| ✎ Edit \| ✓ All correct, confirm$/ };
const POLOSA_OK = { ru: "✓ Планировка подтверждена | <ссылка> | ✎ Исправить | Скопировать | Смотреть в 3D →", en: "✓ Layout confirmed | <ссылка> | ✎ Edit | Copy link | View in 3D →" };
const TABY = { ru: ["Вручную", "Автоматом"], en: ["Manually", "Automatically"] };
async function taby(page: Page): Promise<string[]> {
  return page.locator("[data-z44-tab]").evaluateAll((els) => els.map((e) => (e.textContent || "").replace(/\s+/g, " ").trim()));
}

async function otkrytSostoyanie(page: Page, id: string, k: string, lang: string, st: Sost3) {
  if (st === "sotnya") {
    // как у листов сотни: сервер отдаёт confirmedAt (там подтверждены все листы)
    await page.route("**/api/trial/*/edits*", async (route: Route) => {
      try {
        const r = await route.fetch();
        const j = (await r.json().catch(() => ({}))) as Record<string, unknown>;
        await route.fulfill({ response: r, json: { ...j, confirmedAt: "2026-12-21T10:00:00Z" } });
      } catch { /* страница закрыта */ }
    });
  }
  const pd = st === "vsyo-verno" ? "&pd=1" : "";
  try {
    await page.goto(`${BASE}/try/${id}/tour/?k=${k}&lang=${lang}&vkladka=plan&staryj=1${pd}#plan`);
  } catch (e) {
    if (!/ERR_ABORTED|interrupted by another navigation/.test(String(e))) throw e;
  }
  await expect(page.locator("#flatRooms .tr-op-wrap, #flatRooms svg").first()).toBeVisible({ timeout: 20_000 });
  await quiet(page);
  if (st === "vsyo-verno") {
    // метку «подтверждено в этом браузере» ставит сама страница после «Всё верно» (`trpMark`); её хранилище — «песочница» с приставкой ключей, поэтому ставим тем же `localStorage.setItem` самой страницы и перезагружаем
    await page.evaluate((key) => localStorage.setItem(key, "1"), `tr-pd-ok:${id}`);
    await page.reload();
    await expect(page.locator("#flatRooms .tr-op-wrap, #flatRooms svg").first()).toBeVisible({ timeout: 20_000 });
    await quiet(page);
  }
}

test.describe("паритет экрана плана: /try и сотня — одна страница, один набор кнопок (Z105, владелец TG 4013–4015)", () => {
  let job: { id: string; k: string };
  test("задание с планом", async ({ page, request }) => { test.setTimeout(90_000); job = await ready(page, request); });

  for (const lang of LANGS) {
    for (const v of VIEWS) {
      test(`${lang} · ${v.tag}: «✎ Исправить» и кнопки правки одинаковые в трёх состояниях`, async ({ browser }) => {
        test.setTimeout(150_000);
        const dir = process.env.TRY_SNIMKI;
        if (dir) await fs.mkdir(dir, { recursive: true });
        const before: Record<string, string[]> = {}, edit: Record<string, string[]> = {};
        for (const st of STATES) {
          const ctx = await browser.newContext({ viewport: { width: v.width, height: v.height }, storageState: "e2e/cookies-seen.json" });
          const page = await ctx.newPage();
          try {
            await otkrytSostoyanie(page, job.id, job.k, lang, st.id);
            await expect.soft(page.locator("[data-tr-pd]").first(), st.opisanie).toHaveAttribute("data-tr-pd", st.vid);
            if (dir) { await page.locator("[data-tr-pd]").first().scrollIntoViewIfNeeded(); await page.screenshot({ path: path.join(dir, `${st.id}-${v.tag}-${lang}-1-strip.png`) }); }
            const open = page.locator(EDIT_OPEN);
            // мягкие проверки: при расхождении тест всё равно доходит до кадров и общей сверки (кадры «до/после» для приёмки), и падает в конце
            await expect.soft(open, `${st.id}: кнопка правки есть`).toHaveCount(1);
            await expect.soft(open, `${st.id}: кнопка правки доступна`).toBeEnabled({ timeout: 2_000 });
            await expect.soft(open).toHaveText(lang === "ru" ? /Исправить|Редактировать/ : /Edit|Revise/, { timeout: 2_000 });
            before[st.id] = await knopki(page);
            // (1)+(3) надписи полосы: до подтверждения — как на сотне, после — одна полоса «подтверждена»
            if (st.vid === "check") expect.soft(await polosa(page), `${st.id}: надписи до подтверждения`).toMatch(POLOSA_CHECK[lang]);
            else expect.soft(await polosa(page), `${st.id}: полоса после подтверждения`).toBe(POLOSA_OK[lang]);
            if ((await open.count()) === 1 && (await open.isEnabled())) {
              await open.click();
              await expect(page.locator('[data-tr-op="save"]').first()).toBeVisible({ timeout: 10_000 });
              await quiet(page);
              edit[st.id] = await knopki(page);
              if (dir) await page.screenshot({ path: path.join(dir, `${st.id}-${v.tag}-${lang}-2-edit.png`) });
              // (2) вкладки «Вручную / Автоматом» — в правке в каждом состоянии; «Автоматом» на подтверждённой НА СЕРВЕРЕ (сотня) честно говорит, что рамкой уже нельзя (после «Всё верно» без правок сервер ещё не знает о подтверждении — рамки как до него)
              expect.soft(await taby(page), `${st.id}: вкладки в правке`).toEqual(TABY[lang]);
              if ((await page.locator('[data-z44-tab="a"]').count()) === 1) {
                await page.locator('[data-z44-tab="a"]').click();
                await expect.soft(page.locator('[data-z44-host="ramki"]'), `${st.id}: «Автоматом» открывается`).toHaveCount(1);
                await expect.soft(page.locator('[data-z44r-err="uzhe"]'), `${st.id}: «Автоматом» — ${st.id === "sotnya" ? "строка «уже подтверждена»" : "без строки «уже подтверждена»"}`).toHaveCount(st.id === "sotnya" ? 1 : 0);
              }
            } else edit[st.id] = [];
          } finally { await ctx.close(); }
        }
        // сверка: до входа в правку — всё, кроме полосы подтверждения, совпадает; в режиме правки — набор кнопок и панелей совпадает полностью
        expect(before["vsyo-verno"], "до правки: «после Всё верно» = свежее").toEqual(before["svezhee"]);
        expect(before["sotnya"], "до правки: сотня = свежее").toEqual(before["svezhee"]);
        expect(edit["vsyo-verno"], "в правке: «после Всё верно» = свежее").toEqual(edit["svezhee"]);
        expect(edit["sotnya"], "в правке: сотня = свежее").toEqual(edit["svezhee"]);
        expect((edit["svezhee"] ?? []).length, "в правке кнопки есть").toBeGreaterThan(2);
      });
    }
  }
});
