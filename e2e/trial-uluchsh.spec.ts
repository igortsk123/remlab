import { promises as fs } from "node:fs";
import path from "node:path";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import postgres from "postgres";
import { uluchshWords } from "../lib/trial/uluchsh";
import { TRIAL_DB, TRIAL_ETAZHI_BASE, TRIAL_ETAZHI_OWN_KEY, TRIAL_TOKEN } from "./trial-env";

// /try С3 улучшатель на Э2 (план try-uluchshatel-01): загрузка → поддельный воркер присылает таблицу комнат и шаг улучшателя «идёт» → по ссылке
// владельца (`?o=`) над таблицей плашка со временем → воркер присылает «готово» и WEBP → «Посмотреть улучшенное» → окно: исходное / улучшенное /
// задание A9d / комментарий → «Сохранить» → отметка `learn` с шагом `uluchshatel` уходит воркеру в журнал (её читает агент разбора). Без ключа владельца
// плашки нет. Лист и перерисовка — проба 21 (kazan-14560304, c8/A). Снимки 375×667 и 1280×800 — при заданной TRY_SNIMKI. Без TEST_DATABASE_URL — пропуск.
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");
test.describe.configure({ mode: "serial" });

const BASE = TRIAL_ETAZHI_BASE;
const OWN = TRIAL_ETAZHI_OWN_KEY;
const FIX = path.join(process.cwd(), "tests/fixtures/trial-uluchsh");
const AUTH = { Authorization: `Bearer ${TRIAL_TOKEN}` };
const VIEWS = [{ tag: "375x667", width: 375, height: 667 }, { tag: "1280x800", width: 1280, height: 800 }];
const W = uluchshWords("ru");
let pg: ReturnType<typeof postgres>;
const moiZadaniya: string[] = [];                                               // их отметки убираются после файла

test.beforeAll(async () => {
  pg = postgres(TRIAL_DB!, { max: 2, onnotice: () => undefined });
  const dir = path.join(process.cwd(), "db/init");                               // новые поля trial_jobs (051) — даже если этот файл идёт первым
  await pg.begin(async (tx) => {
    await tx`select pg_advisory_xact_lock(2026110999)`;
    for (const f of (await fs.readdir(dir)).filter((n) => /^\d{3}-.*\.sql$/.test(n)).sort()) await tx.unsafe(await fs.readFile(path.join(dir, f), "utf8"));
  });
  await pg`update trial_jobs set status = 'cancelled', finished_at = now(), lease_until = null where status in ('queued', 'running')`;
});
test.afterAll(async () => {
  if (pg && moiZadaniya.length) await pg`delete from trial_owner_marks where job_id in ${pg(moiZadaniya)}`;
  await pg?.end();
});

const ip = () => `10.8.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}`;
const c = (v: number | null, why: string | null = null) => ({ v, yellow: !!why, why, src: v === null ? null : "plan" });
const DOC = {
  v: 1, title: ["Вот что удалось найти на плане.", "Проверьте цифры: можно поправить любую клетку или сразу нажать «Далее»."],
  cols: ["Комната", "Длина", "Ширина", "Площадь"], note: null, empty: null,
  rows: [
    { n: 0, name: "Кухня", outside: false, cells: { dlina: c(3.1), shirina: c(2.8), ploshchad: c(8.7) } },
    { n: 1, name: "Комната 1", outside: false, cells: { dlina: c(4.6), shirina: c(3.2), ploshchad: c(14.7) } },
    { n: 2, name: "Санузел", outside: false, cells: { dlina: c(2.0), shirina: c(1.6), ploshchad: c(3.2) } },
  ],
  total: { name: "Общая площадь (без балкона и лоджии)", cell: c(33.1, "проверьте: сложено из комнат"), living: 14.7 },
  asks: [],
};
// задание, как ушло агенту в этом прогоне (`try_etazhi.zadanie_uluchsh_iz` из трассы → `try_uluchshatel.otpravit` с ok/fail; совет 110 § 1)
const ZAD = { shag: "uluchsh", nazvanie: "Улучшатель плохих фото (Opus)", model: "claude-opus-5-5", versiya: "A9d-6936f23d", md5: "5e1f00aa",
  text: 'Перерисуй план чертежом. <svg viewBox="0 0 398 418"> ТЕКСТ-УЛУЧШАТЕЛЯ' };

async function upload(page: Page): Promise<{ id: string; k: string }> {
  await page.setExtraHTTPHeaders({ "x-forwarded-for": ip() });
  await page.goto(`${BASE}/try?lang=ru`);
  await page.locator('input[type="file"]').setInputFiles({ name: "plan.jpeg", mimeType: "image/jpeg", buffer: await fs.readFile(path.join(FIX, "list.jpeg")) });
  await page.getByTestId("try-listing").evaluate((el, v) => { (el as HTMLInputElement).value = v; }, "без размеров");               // текст обязателен (TG 2725)
  await page.locator("form").getByRole("button", { name: "Построить 3D" }).click();
  await page.waitForURL(new RegExp(`/try/[A-Za-z0-9_-]{22}\\?k=[A-Za-z0-9_-]{22}&lang=ru`), { timeout: 15_000 });
  const u = new URL(page.url());
  const id = u.pathname.split("/").pop()!;
  moiZadaniya.push(id);
  return { id, k: u.searchParams.get("k")! };
}

async function toE2(request: APIRequestContext, id: string, doc: unknown = DOC) {
  const r = await request.post(`${BASE}/api/trial/worker/claim`, { headers: AUTH, data: { workerId: "e2e-uluchsh", version: "e2e" } });
  const a = ((await r.json()) as { job: { id: string; attempt: number; leaseToken: string } | null }).job!;
  expect(a.id).toBe(id);
  const sent = await request.post(`${BASE}/api/trial/worker/komnaty`, { headers: AUTH, data: { id, attempt: a.attempt, leaseToken: a.leaseToken, doc } });
  expect(sent.status(), await sent.text()).toBe(200);
}

const uluchsh = (request: APIRequestContext, id: string, data: Record<string, unknown>) =>
  request.post(`${BASE}/api/trial/worker/${id}/uluchsh`, { headers: AUTH, data: { id, ...data } });

type Otmetka = { id: number; jobId: string; mark: string; rules: { code: string }[]; comment: string };
// Ручка отдаёт 20 старейших незаписанных отметок, а в общей тестовой базе копятся чужие: листаем очередь, как воркер (POST ids — «записал»), до своей.
async function otmetkaUVorkera(request: APIRequestContext, jobId: string): Promise<Otmetka | undefined> {
  for (let i = 0; i < 100; i++) {
    const r = await request.get(`${BASE}/api/trial/worker/marks`, { headers: AUTH });
    const { marks } = (await r.json()) as { marks: Otmetka[] };
    const svoya = marks.find((x) => x.jobId === jobId);
    if (svoya || !marks.length) return svoya;
    const ack = await request.post(`${BASE}/api/trial/worker/marks`, { headers: AUTH, data: { ids: marks.map((x) => x.id) } });
    expect(ack.status(), await ack.text()).toBe(200);
  }
}

async function snap(page: Page, name: string) {
  const dir = process.env.TRY_SNIMKI;
  if (!dir) return;
  await fs.mkdir(dir, { recursive: true });
  for (const v of VIEWS) {
    await page.setViewportSize({ width: v.width, height: v.height });
    await page.waitForTimeout(300);
    await page.screenshot({ path: path.join(dir, `${name}-${v.tag}.png`), fullPage: false });
  }
  await page.setViewportSize({ width: 1280, height: 800 });
}

test("плашка «идёт» → «готово» → окно исходное/улучшенное/задание → комментарий → learn у воркера", async ({ page, request }) => {
  const { id, k } = await upload(page);
  await toE2(request, id);
  expect((await uluchsh(request, id, { state: "wait" })).status()).toBe(200);

  await page.goto(`${BASE}/try/${id}?k=${k}&o=${OWN}&lang=ru`);
  const form = page.getByTestId("trial-komnaty");
  await expect(form).toBeVisible({ timeout: 15_000 });
  const banner = form.getByTestId("uluchsh-banner");
  await expect(banner).toContainText(`${W.bad} — ${W.wait} · ${W.going} 0:`);
  await expect(banner).toContainText(W.usual);
  await expect(banner.getByTestId("uluchsh-look")).toHaveCount(0);
  await expect(page.getByTestId("step-uluchshatel")).toHaveCount(0);                // результата ещё нет — кнопок шага нет
  await page.evaluate(() => window.scrollTo(0, 0));
  await snap(page, "e2-uluchsh-idet");

  const webp = (await fs.readFile(path.join(FIX, "uluchsh.webp"))).toString("base64");
  expect((await uluchsh(request, id, { state: "wait", zadanie: ZAD })).status()).toBe(400);     // задание — только с ok/fail
  expect((await uluchsh(request, id, { state: "ok", webp, zadanie: ZAD })).status()).toBe(200);  // задание, как ушло агенту (try_uluchshatel.otpravit)
  await expect(banner).toContainText(W.ok, { timeout: 10_000 });                    // опрос раз в 5 с
  await banner.getByTestId("uluchsh-look").click();
  const modal = page.getByTestId("uluchsh-modal");
  await expect(modal).toBeVisible();
  await expect(modal.getByRole("img", { name: W.source })).toBeVisible();
  const img = modal.getByTestId("uluchsh-image");
  await expect(img).toBeVisible();
  await expect.poll(() => img.evaluate((e: HTMLImageElement) => e.naturalWidth)).toBeGreaterThan(100);   // картинка WEBP пришла, не битая
  await expect.poll(() => modal.getByRole("img", { name: W.source }).evaluate((e: HTMLImageElement) => e.naturalWidth)).toBe(398);
  await modal.getByText(`${W.zadanie} · ${W.version} A9d-6936f23d`).click();
  await expect(modal.getByTestId("uluchsh-zadanie")).toContainText('viewBox="0 0 398 418"');
  await expect(modal.getByTestId("uluchsh-zadanie")).toContainText("ТЕКСТ-УЛУЧШАТЕЛЯ");   // текст из трассы этого прогона, не копия на сайте
  await modal.getByText(`${W.zadanie} · ${W.version} A9d-6936f23d`).click();
  await modal.getByTestId("uluchsh-comment").fill("Перерисовка потеряла дверь в санузел");
  await snap(page, "e2-uluchsh-okno");
  await modal.getByTestId("uluchsh-save").click();
  await expect(modal.getByRole("status")).toHaveText(W.saved);
  await expect(form.getByTestId("komnaty-next")).toBeVisible();                   // таблица не отправлена кнопкой окна
  const st = await request.get(`${BASE}/api/trial/${id}?k=${k}`);
  expect(((await st.json()) as { job: { komnaty: { state: string } } }).job.komnaty.state).toBe("wait");

  // отметка — в базе и у воркера (журнал владельца → агент разбора: «комментарий для обучения», правило uluchshatel)
  const m = (await pg`select mark, reader, rules, comment from trial_owner_marks where job_id = ${id}`)[0]!;
  expect(m).toMatchObject({ mark: "learn", reader: "uluchshatel", rules: [{ code: "uluchshatel", text: "ok" }], comment: "Перерисовка потеряла дверь в санузел" });
  expect(await otmetkaUVorkera(request, id)).toMatchObject({ mark: "learn", rules: [{ code: "uluchshatel" }], comment: "Перерисовка потеряла дверь в санузел" });
  await page.keyboard.press("Escape");
  await expect(modal).toHaveCount(0);
  await pg`update trial_jobs set status = 'cancelled', finished_at = now() where id = ${id}`;
});

test("Э2: у шага Gemini — «Задание» и «Комментарий» только по ключу владельца; комментарий → learn labels; гостю и без ключа — ничего", async ({ page, request, browser }) => {
  const { id, k } = await upload(page);
  const zad = { shag: "labels", nazvanie: "Таблица комнат (Gemini)", model: "gemini-3.8-flash", versiya: "labels7-try", md5: "aaaa1111", text: "Ты читаешь подписи комнат. ТЕКСТ-GEMINI" };
  await toE2(request, id, { ...DOC, zadaniya: [zad] });
  await page.goto(`${BASE}/try/${id}?k=${k}&o=${OWN}&lang=ru`);
  const form = page.getByTestId("trial-komnaty");
  await expect(form).toBeVisible({ timeout: 15_000 });
  const box = form.getByTestId("step-labels");
  await expect(box).toBeVisible({ timeout: 10_000 });
  await expect(box.getByTestId("step-labels-task-text")).toHaveCount(0);
  await box.getByTestId("step-labels-task").click();
  await expect(box.getByTestId("step-labels-task-text")).toContainText("версия labels7-try (md5 aaaa1111)");
  await expect(box.getByTestId("step-labels-task-text")).toContainText("ТЕКСТ-GEMINI");
  await snap(page, "e2-knopki-zadanie");
  await expect(box.getByTestId("step-labels-save")).toBeDisabled();
  await box.getByTestId("step-labels-comment").fill("Санузел назван ванной");
  await box.getByTestId("step-labels-save").click();
  await expect(box.getByTestId("step-labels-msg")).toHaveText("Сохранено");
  await expect(form.getByTestId("komnaty-next")).toBeVisible();                   // таблица не отправлена кнопкой шага
  const m = (await pg`select mark, reader, rules, comment from trial_owner_marks where job_id = ${id}`)[0]!;
  expect(m).toMatchObject({ mark: "learn", reader: "labels", rules: [{ code: "labels", text: "labels7-try:aaaa1111" }], comment: "Санузел назван ванной" });
  const st = await request.get(`${BASE}/api/trial/${id}?k=${k}`);                 // публичный статус текста задания не несёт
  expect(await st.text()).not.toContain("ТЕКСТ-GEMINI");

  const guest = await (await browser.newContext()).newPage();
  await guest.goto(`${BASE}/try/${id}?k=${k}&lang=ru`);
  await expect(guest.getByTestId("trial-komnaty")).toBeVisible({ timeout: 15_000 });
  await guest.waitForTimeout(1500);
  await expect(guest.getByTestId("step-labels")).toHaveCount(0);
  await expect(guest.getByTestId("owner-steps")).toHaveCount(0);
  expect((await request.get(`${BASE}/api/trial/${id}/zadaniya`)).status()).toBe(404);
  expect((await request.get(`${BASE}/api/trial/${id}/zadaniya?k=${k}`)).status()).toBe(404);
  await pg`update trial_jobs set status = 'cancelled', finished_at = now() where id = ${id}`;
});

test("«не вышло» — причина словами; без ключа владельца плашки нет и ручки отвечают 404", async ({ page, request, browser }) => {
  const { id, k } = await upload(page);
  await toE2(request, id);
  expect((await uluchsh(request, id, { state: "fail", why: "chertezh" })).status()).toBe(200);
  await page.goto(`${BASE}/try/${id}?k=${k}&o=${OWN}&lang=ru`);
  const banner = page.getByTestId("uluchsh-banner");
  await expect(banner).toContainText(`${W.fail}: ${W.why.chertezh} — ${W.failTail}`, { timeout: 15_000 });
  const step = page.getByTestId("step-uluchshatel");
  await page.waitForTimeout(1500);
  await expect(step).toHaveCount(0);                                               // −контроль: задания прогона нет (агент не звался) — кнопок шага нет
  expect((await uluchsh(request, id, { state: "fail", why: "chertezh", zadanie: { ...ZAD, shag: "labels" } })).status()).toBe(400);   // чужой шаг — нет
  expect((await uluchsh(request, id, { state: "fail", why: "chertezh", zadanie: ZAD })).status()).toBe(200);
  await page.reload();
  await expect(banner).toContainText(`${W.fail}: ${W.why.chertezh} — ${W.failTail}`, { timeout: 15_000 });
  await snap(page, "e2-uluchsh-ne-vyshlo");
  await expect(step).toBeVisible();                                                // результат (пусть «не вышло») и задание — кнопки шага: Задание / Комментарий / Сохранить
  await step.getByTestId("step-uluchshatel-task").click();
  await expect(step.getByTestId("step-uluchshatel-task-text")).toContainText(`версия A9d-6936f23d (md5 ${ZAD.md5})`);
  await expect(step.getByTestId("step-uluchshatel-task-text")).toContainText("ТЕКСТ-УЛУЧШАТЕЛЯ");
  await snap(page, "e2-knopki-uluchshatel");
  await step.getByTestId("step-uluchshatel-comment").fill("Схема не прошла — стены съехали");
  await step.getByTestId("step-uluchshatel-save").click();
  await expect(step.getByTestId("step-uluchshatel-msg")).toHaveText("Сохранено");
  expect((await pg`select mark, reader, comment from trial_owner_marks where job_id = ${id}`)[0]).toMatchObject({ mark: "learn", reader: "uluchshatel", comment: "Схема не прошла — стены съехали" });

  const guest = await (await browser.newContext()).newPage();
  await guest.goto(`${BASE}/try/${id}?k=${k}&lang=ru`);
  await expect(guest.getByTestId("trial-komnaty")).toBeVisible({ timeout: 15_000 });
  await expect(guest.getByTestId("uluchsh-banner")).toHaveCount(0);
  expect((await request.get(`${BASE}/api/trial/${id}/uluchsh`)).status()).toBe(404);
  expect((await request.get(`${BASE}/api/trial/${id}/uluchsh/image?k=${k}`)).status()).toBe(404);
  expect((await request.get(`${BASE}/api/trial/${id}/uluchsh?o=${"X".repeat(40)}`)).status()).toBe(404);
  await pg`update trial_jobs set status = 'cancelled', finished_at = now() where id = ${id}`;
});
