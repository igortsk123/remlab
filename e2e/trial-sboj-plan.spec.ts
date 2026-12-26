import { promises as fs } from "node:fs";
import path from "node:path";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import postgres from "postgres";
import { TRIAL_DB, TRIAL_ETAZHI_BASE, TRIAL_ETAZHI_OWN_KEY, TRIAL_TOKEN } from "./trial-env";

// Z120: страница отказа задания Этажей. Воркер шлёт план агента ДО отказа, и страница даёт «Посмотреть планировку»
// (владельцу по ?o=, загрузившему по ключу правки ?k=); заголовок и текст — по шагу, на котором упало. Настоящая служба:
// загрузка → claim → heartbeat(stage) → plan → fail, потом страница в браузере. Юнит-тест `trial-plan-pri-sboe` читает
// исходник регулярками — поведение страницы держит только этот файл.
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL (как у остальных спек пробы)");
test.describe.configure({ mode: "serial" });
const BASE = TRIAL_ETAZHI_BASE;
const OWN = TRIAL_ETAZHI_OWN_KEY;
const AUTH = { Authorization: `Bearer ${TRIAL_TOKEN}` };
let pg: ReturnType<typeof postgres>;
test.beforeAll(async () => {
  pg = postgres(TRIAL_DB!, { max: 2, onnotice: () => undefined });
  await pg`update trial_jobs set status = 'cancelled', finished_at = now(), lease_until = null where status in ('queued', 'running')`;
});
test.afterAll(async () => { await pg?.end(); });
const ip = () => `10.9.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}`;

async function upload(page: Page, lang: string): Promise<{ id: string; k: string }> {
  await page.setExtraHTTPHeaders({ "x-forwarded-for": ip() });
  await page.goto(`${BASE}/try?lang=${lang}&o=${OWN}`);
  await page.locator('input[type="file"]').setInputFiles({ name: "plan-E.jpg", mimeType: "image/jpeg", buffer: await fs.readFile(path.join(process.cwd(), "tests/fixtures/trial-ask-sheet.jpg")) });
  await page.getByTestId("try-listing").evaluate((el) => { (el as HTMLInputElement).value = "без размеров"; });
  await page.locator("form").locator("button[type=submit], button").last().click();
  await page.waitForURL(new RegExp(`/try/[A-Za-z0-9_-]{22}\\?k=`), { timeout: 15_000 });
  const u = new URL(page.url());
  return { id: u.pathname.split("/").pop()!, k: u.searchParams.get("k")! };
}
async function claim(api: APIRequestContext, id: string) {
  const r = await api.post(`${BASE}/api/trial/worker/claim`, { headers: AUTH, data: { workerId: "z120-sboj", version: "e2e" } });
  const { job } = (await r.json()) as { job: { id: string; attempt: number; leaseToken: string } | null };
  expect(job?.id).toBe(id);
  return { id, attempt: job!.attempt, leaseToken: job!.leaseToken };
}
async function failAt(api: APIRequestContext, lease: { id: string; attempt: number; leaseToken: string }, stage: string, withPlan: boolean, code: string) {
  expect((await api.post(`${BASE}/api/trial/worker/heartbeat`, { headers: AUTH, data: { ...lease, stage } })).status()).toBe(200);
  if (withPlan) {
    const plan = JSON.parse(await fs.readFile(path.join(process.cwd(), "tests/fixtures/trial-plan-clean.json"), "utf8")) as unknown;
    expect((await api.post(`${BASE}/api/trial/worker/${lease.id}/plan`, { headers: AUTH, data: { id: lease.id, plan } })).status()).toBe(200);
  }
  expect((await api.post(`${BASE}/api/trial/worker/fail`, { headers: AUTH, data: { ...lease, code, retryable: false, detail: "сборка упала" } })).status()).toBe(200);
}

type Kind = "plan" | "check" | "tour" | "none";
// o — страница открыта по ключу владельца (?o=), иначе загрузивший по ключу правки (?k=)
const CASES: Array<{ name: string; lang: "ru" | "en"; stage: string; plan: boolean; o: boolean; code?: string; kind: Kind; title: RegExp; text: RegExp }> = [
  { name: "3D упало, план есть, владелец", lang: "ru", stage: "export", plan: true, o: true, kind: "plan", title: /Не получилось собрать тур/, text: /Планировка готова.*3D.тур собрать не получилось/ },
  { name: "3D упало, план есть, загрузивший", lang: "ru", stage: "export", plan: true, o: false, kind: "plan", title: /Не получилось собрать тур/, text: /Планировка готова/ },
  { name: "3D упало, план есть, EN", lang: "en", stage: "export", plan: true, o: false, kind: "plan", title: /We couldn't build this tour/, text: /The floor plan is ready.*couldn't build the 3D tour/ },
  { name: "сверка не дошла, план есть", lang: "ru", stage: "walls", plan: true, o: false, kind: "plan", title: /Не получилось собрать тур/, text: /Планировку построили, но сверить её с фото не получилось/ },
  { name: "срок на сборке 3D, план есть", lang: "ru", stage: "export", plan: true, o: false, code: "timeout", kind: "plan", title: /Не получилось собрать тур/, text: /Планировка готова/ },
  { name: "упало на чтении листа, плана нет", lang: "ru", stage: "labels", plan: false, o: false, kind: "none", title: /Не получилось построить планировку/, text: /дочитать этот лист/ },
  { name: "упало на сборке 3D, плана нет", lang: "ru", stage: "export", plan: false, o: false, kind: "none", title: /Не получилось собрать тур/, text: /при сборке 3D/ },
];
for (const c of CASES) {
  test(`страница отказа: ${c.name}`, async ({ page, request }) => {
    const { id, k } = await upload(page, c.lang);
    const lease = await claim(request, id);
    await failAt(request, lease, c.stage, c.plan, c.code ?? "pipeline_error");
    await page.goto(`${BASE}/try/${id}?k=${k}&lang=${c.lang}${c.o ? `&o=${OWN}` : ""}`);
    const card = page.locator("[role=status]").first();
    await expect(card).toBeVisible({ timeout: 15_000 });
    await expect(page.getByRole("heading").first()).toHaveText(c.title);
    await expect(card).toContainText(c.text);
    const btn = page.getByTestId("trial-plan-kept");
    if (c.kind === "plan") {
      await expect(btn).toBeVisible();
      const href = (await btn.getAttribute("href")) ?? "";
      const planUrl = decodeURIComponent(href.match(/plan=([^&]+)/)?.[1] ?? "");
      expect(planUrl).toContain(`/api/trial/${id}/plan?${c.o ? `o=${OWN}` : `k=${k}`}`);   // владельцу — по ?o=, загрузившему — по ?k=
      expect((await request.get(planUrl)).status()).toBe(200);                                // ссылка правда отдаёт план
    } else {
      await expect(btn).toHaveCount(0);
    }
    if (c.stage === "labels") await expect(card).not.toContainText(/3D/);                     // чтение листа: про 3D ни слова
  });
}
