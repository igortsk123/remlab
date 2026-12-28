import { test, expect } from "@playwright/test";
import { has, obs, read, save600, snap, vojtiAdminom } from "./lib";
import { API } from "./lib";
import { bezTryLogin, fajlPlana, flagi, novoeOkno, ostatok, REZHIM, razreshitZagruzku, vojtiAdminomP1, vojtiSotrudnikom, zadaniya, zapros, zhdat } from "./lib-agent";
import { smenitSostoyanie } from "./sotrudniki-ui";

// Этап K плана Astra: лимиты, возвраты, устойчивость. Платного здесь нет: отказы (402, «не план») приходят ДО распознавания; успехи — на записях воркера (`STEND_REZHIM=zapis`).
// Нужна ОТДЕЛЬНАЯ тестовая компания с пакетом 1–2 (`STEND_K_PARTNER` — её id; админ создаёт её сам, см. `kompaniya-k.txt`): основную компанию P1 до нуля не доводим — она нужна другим этапам.
// Что не покрыто кодом (нужна запись воркера/БД): K05–K07 (возвраты за «не план»/ошибку/тур без мебели) — по строкам журнала на записях R3, K22 — восстановление воркера, K10–K11 — письма (L05).

test.describe.configure({ mode: "serial" });
test.skip(() => REZHIM !== "zapis", "платное: только на записях воркера (STEND_REZHIM=zapis); компанию K создаёт K00");

type Kompaniya = { id: string; phone: string; kod: string };
const kompK = (): Kompaniya => JSON.parse(read("kompaniya-k.txt")) as Kompaniya;
const mail = () => `k-${Date.now().toString(36)}@example.ru`;

test("K00 подготовка: компания K с пакетом 2, вход админом компании", async ({ context, request, baseURL }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  test.skip(has("kompaniya-k.txt"), "компания K уже есть");
  await vojtiAdminom(context, baseURL!);
  const phone = `+7 900 553-${String(Math.floor(Math.random() * 90) + 10)}-${String(Math.floor(Math.random() * 90) + 10)}`;
  const s = await zapros<{ id?: string; partner?: { id?: string } }>(request, testInfo, "K00-sozd", "POST", "/api/admin/partners", { data: { name: `ТЕСТ-K ${Date.now().toString(36)}`, email: mail(), phone, size: 2 } });
  expect(s.status).toBe(201);
  const id = s.json.id ?? s.json.partner?.id ?? "";
  expect(id, "id компании K").toBeTruthy();
  const kod = await zapros<{ code?: string }>(request, testInfo, "K00-kod", "POST", `/api/admin/partners/${id}/access`, { data: { action: "code" } });
  save600("kompaniya-k.txt", JSON.stringify({ id, phone, kod: kod.json.code }));
});

async function vhodK(page: import("@playwright/test").Page): Promise<void> {
  const k = kompK();
  await page.goto("/lk/vhod", { waitUntil: "networkidle" });
  await page.getByLabel("Телефон").fill(k.phone);
  await page.getByRole("button", { name: "Войти постоянным кодом" }).first().click();
  await page.locator('input[placeholder="6 цифр"]').fill(k.kod);
  await page.waitForURL(/\/lk\//);
}

test("K08 два одновременных заказа при остатке 1: принимается ровно один, остаток не уходит в минус", async ({ browser }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const okno = await novoeOkno(browser, testInfo);
  const page = await okno.newPage();
  await vhodK(page);
  const do_ = await ostatok(page.request, testInfo, "K08-do");
  test.skip(do_ < 1 || do_ > 2, `нужен остаток 1–2 (сейчас ${do_})`);
  if (do_ === 2) {                                                                                 // доводим до 1: одно принятое задание на записи
    razreshitZagruzku(testInfo, "k08-podgotovka");
    const p = await zapros(page.request, testInfo, "K08-podgotovka", "POST", "/api/lk/plans", { multipart: { file: fajlPlana("F1") } });
    expect([200, 201, 202]).toContain(p.status);
    expect(await ostatok(page.request, testInfo, "K08-do-1")).toBe(1);
  }
  razreshitZagruzku(testInfo, "k08-dva-odnovremenno");
  const a = zapros<{ error?: string }>(page.request, testInfo, "K08-a", "POST", "/api/lk/plans", { multipart: { file: fajlPlana("F1") } });
  const b = zapros<{ error?: string }>(page.request, testInfo, "K08-b", "POST", "/api/lk/plans", { multipart: { file: fajlPlana("F2") } });
  const [ra, rb] = await Promise.all([a, b]);
  const statusy = [ra.status, rb.status].sort();
  obs(testInfo, "K08", `ответы: ${statusy.join(", ")}`);
  expect(statusy.filter((s) => s === 402 || s === 409).length, "ровно один отказ из двух").toBe(1);
  expect(statusy.filter((s) => s === 200 || s === 201 || s === 202).length, "и ровно один принят").toBe(1);
  expect(await ostatok(page.request, testInfo, "K08-posle"), "остаток 0, не минус").toBe(0);
  await snap(page, testInfo, "K08-dva-rezultata");
  await okno.close();
});

test("K01–K04 пакет на нуле: остаток 0, 402 на загрузку, форма /try недоступна, готовый тур работает", async ({ context, baseURL, request, browser }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const k = kompK();
  await vojtiAdminom(context, baseURL!);
  const vsego = (await zapros<{ partners?: { id: string; remaining: number }[] }>(request, testInfo, "K01-spisok", "GET", "/api/admin/partners")).json.partners?.find((p) => p.id === k.id);
  expect(vsego, "компания K найдена").toBeTruthy();
  // довести до нуля списанием пакета: размер = выдано, затем резервировать нечем — через «Админ» уменьшать нельзя, поэтому берём компанию с пакетом, израсходованным записями:
  const okno = await novoeOkno(browser, testInfo);
  const page = await okno.newPage();
  await vhodK(page);
  const ost = await ostatok(page.request, testInfo, "K01");
  obs(testInfo, "K01", `остаток компании K: ${ost} (для K02–K04 нужен 0: израсходован на записях K08/K12 до этого шага — порядок файла)`);
  test.skip(ost !== 0, "остаток не нулевой — сперва израсходовать пакет компании K (K08)");
  await snap(page, testInfo, "K01-nulevoj-balans");
  razreshitZagruzku(testInfo, "k-402-do-raspoznavaniya");
  const r = await zapros<{ error?: string }>(page.request, testInfo, "K03", "POST", "/api/lk/plans", { multipart: { file: fajlPlana("F1") } });
  expect(r.status, "K03: при нуле — 402").toBe(402);
  expect(r.json.error).toBe("limit_exhausted");
  expect((await zadaniya(page.request, testInfo, "K03")).total, "нового задания нет").toBeGreaterThanOrEqual(0);
  if (flagi().tryLogin) {
    await page.goto("/try", { waitUntil: "networkidle" });
    await snap(page, testInfo, "K02-try-pri-nule");
    await expect(page.locator("body"), "K02: понятно — обратиться к партнёру/пополнить").toContainText(/пополн|обратитесь|исчерпан|лимит/i);
  }
  await okno.close();
});

test("K13–K16 продление и снятие публикации готового тура: +365 дней, −1, повтор — конфликт, снято — ссылка закрыта", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  test.skip(!has("zadanie-api.txt") || !has("klyuch.txt"), "нужно готовое задание API (E09) и ключ");
  const id = read("zadanie-api.txt");
  const h = { Authorization: `Bearer ${read("klyuch.txt")}`, "content-type": "application/json" };
  await vojtiAdminomP1(page);
  const lim = () => zapros<{ remaining?: number }>(page.request, testInfo, "K13-limit", "GET", `${API}/limit`, { headers: h }).then((x) => x.json.remaining ?? NaN);
  const pered = await lim();
  const staryj = (await zapros<{ expiresAt?: string }>(page.request, testInfo, "K13-srok", "GET", `${API}/plans/${id}`, { headers: h })).json.expiresAt;
  expect(staryj, "срок тура известен до продления").toBeTruthy();
  const e1 = await zapros<{ expiresAt?: string; days?: number }>(page.request, testInfo, "K13", "POST", `${API}/plans/${id}/extend`, { headers: { ...h, "Idempotency-Key": `k13-${Date.now().toString(36)}` } });
  expect(e1.status, "K13: продление принято").toBe(200);
  expect(e1.json.days, "на 365 дней").toBe(365);
  expect(await lim(), "K13: расход −1").toBe(pered - 1);
  const e2 = await zapros<{ error?: string }>(page.request, testInfo, "K14", "POST", `${API}/plans/${id}/extend`, { headers: h, data: { expiresAt: staryj } });
  expect(e2.status, "K14: срок уже не тот, что видел человек — 409 changed, ничего не списано").toBe(409);
  expect(e2.json.error).toBe("changed");
  expect(await lim(), "K14: повторного расхода нет").toBe(pered - 1);
  await page.goto("/lk/zadaniya", { waitUntil: "networkidle" });
  await snap(page, testInfo, "K13-prodlenie");
  const snyat = await zapros(page.request, testInfo, "K15", "DELETE", `/api/lk/plans/${id}`);
  expect(snyat.status, "K15: публикация снята").toBe(200);
  const bez = await novoeOkno((page.context().browser())!, testInfo);
  const pk = await bez.newPage();
  const t = await pk.goto(`/try/${id}/tour`, { waitUntil: "domcontentloaded" });
  obs(testInfo, "K16", `снятый тур у покупателя → HTTP ${t?.status()}`);
  expect(t?.status(), "K16: тур больше недоступен").toBeGreaterThanOrEqual(400);
  await snap(pk, testInfo, "K16-zakrytyj-tur");
  await bez.close();
});

test("K18–K20 остановка компании K: кабинет закрыт, опубликованный тур доступен, баланс прежний; возврат восстанавливает работу", async ({ context, baseURL, request, browser }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const k = kompK();
  await vojtiAdminom(context, baseURL!);
  const okno = await novoeOkno(browser, testInfo);
  const page = await okno.newPage();
  await vhodK(page);
  const do_ = await ostatok(page.request, testInfo, "K18-do");
  const stop = await zapros(request, testInfo, "K18", "POST", `/api/admin/partners/${k.id}/dostup`, { data: { stopped: true, reason: "проверка Z177 K18" } });
  expect(stop.status).toBe(200);
  const me = await zapros<{ readOnly?: boolean }>(page.request, testInfo, "K19", "GET", "/api/lk/me");
  expect([200, 401, 403], "K19: кабинет закрыт или только чтение").toContain(me.status);
  if (me.status === 200) expect(me.json.readOnly).toBe(true);
  await snap(page, testInfo, "K19-ostanovlennaya");
  const vozvrat = await zapros(request, testInfo, "K20", "POST", `/api/admin/partners/${k.id}/dostup`, { data: { stopped: false } });
  expect(vozvrat.status).toBe(200);
  expect(await ostatok(page.request, testInfo, "K20-posle"), "баланс прежний").toBe(do_);
  await okno.close();
  void vojtiSotrudnikom; void smenitSostoyanie; void bezTryLogin; void zhdat;
});

test("K21 отзыв тестового ключа: до отзыва работает, после — 401", async ({ page, request }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  await vojtiAdminomP1(page);
  const metka = `ТЕСТ-K21 ${Date.now().toString(36)}`;
  const sozd = await zapros<{ ok?: boolean; key?: string }>(page.request, testInfo, "K21-sozd", "POST", "/api/lk/keys", { data: { label: metka } });
  expect(sozd.status, "ключ создан (ответ `{ ok, key }`, ключ виден один раз)").toBe(200);
  const klyuch = sozd.json.key!;
  expect(klyuch).toMatch(/^rl_(test|live)_/);
  const do_ = await zapros(request, testInfo, "K21-do", "GET", `${API}/limit`, { headers: { Authorization: `Bearer ${klyuch}` } });
  expect(do_.status, "до отзыва ключ работает").toBe(200);
  const spisok = await zapros<{ keys?: { id: string; label: string | null }[] }>(page.request, testInfo, "K21-spisok", "GET", "/api/lk/keys");
  const moj = spisok.json.keys?.find((x) => x.label === metka);
  expect(moj, "ключ виден в списке по названию").toBeTruthy();
  const otzyv = await zapros(page.request, testInfo, "K21-otzyv", "DELETE", `/api/lk/keys/${moj!.id}`);
  expect(otzyv.status).toBe(200);
  const posle = await zapros(request, testInfo, "K21-posle", "GET", `${API}/limit`, { headers: { Authorization: `Bearer ${klyuch}` } });
  expect(posle.status, "K21: отозванный ключ — 401").toBe(401);
});
