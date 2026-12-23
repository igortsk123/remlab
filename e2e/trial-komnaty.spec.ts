import { promises as fs } from "node:fs";
import path from "node:path";
import { deflateSync } from "node:zlib";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import postgres from "postgres";
import { textOf } from "../lib/trial/i18n";
import { TRIAL_DB, TRIAL_ETAZHI_BASE, TRIAL_TOKEN } from "./trial-env";

// /try С1 (план try-skvoznoy-02, Э2–Э3): загрузка → поддельный воркер присылает таблицу комнат → страница показывает Э2 и ЖДЁТ «Далее»
// (воркеру задание не отдаётся) → человек правит клетку и жмёт «Далее» → «Строим план» (Э3) → claim отдаёт правки → шаги в базу → результат,
// номер записи шагов — в статусе (`traceRunId`). Снимки Э2 375×667 и 1280×800 — при заданной TRY_SNIMKI (папка). Без TEST_DATABASE_URL — пропуск.
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");
test.describe.configure({ mode: "serial" });

const BASE = TRIAL_ETAZHI_BASE;
const FIXTURE = path.join(process.cwd(), "tests/fixtures/trial-result-A.json");
const PNG = Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), Buffer.alloc(4000, 7)]);
const AUTH = { Authorization: `Bearer ${TRIAL_TOKEN}` };
const VIEWS = [{ tag: "375x667", width: 375, height: 667 }, { tag: "1280x800", width: 1280, height: 800 }];
const T = textOf("ru").komnaty;
let pg: ReturnType<typeof postgres>;

test.beforeAll(async () => {
  pg = postgres(TRIAL_DB!, { max: 2, onnotice: () => undefined });
  const dir = path.join(process.cwd(), "db/init");                               // новые поля trial_jobs (050) — даже если этот файл идёт первым
  await pg.begin(async (tx) => {
    await tx`select pg_advisory_xact_lock(2026110999)`;
    for (const f of (await fs.readdir(dir)).filter((n) => /^\d{3}-.*\.sql$/.test(n)).sort()) await tx.unsafe(await fs.readFile(path.join(dir, f), "utf8"));
  });
  await pg`update trial_jobs set status = 'cancelled', finished_at = now(), lease_until = null where status in ('queued', 'running')`;
});
test.afterAll(async () => { await pg?.end(); });

type Lease = { id: string; attempt: number; leaseToken: string };
/** Текст к плану обязателен (TG 2725): без чисел — таблица комнат и опрос площадей те же, что раньше без текста. */
const BEZ_RAZMEROV = "без размеров";
type Claimed = Lease & { komnaty: { state: "go" | null; pravki: unknown[] } };
const ip = () => `10.7.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}`;

// как у образца TG 1965: заголовок, «Комната · Длина · Ширина · Площадь», «Помещение N», жёлтое с причиной, общая — всегда жёлтая
const c = (v: number | null, why: string | null = null) => ({ v, yellow: !!why, why, src: v === null ? null : "plan" });
const DOC = {
  v: 1, title: ["Вот что удалось найти на плане.", "Проверьте цифры: можно поправить любую клетку или сразу нажать «Далее»."],
  cols: ["Комната", "Длина", "Ширина", "Площадь"], note: "План нечёткий — проверьте цифры", empty: null,
  rows: [
    { n: 0, name: "Кухня", outside: false, cells: { dlina: c(3.4), shirina: c(2.9), ploshchad: c(9.9) } },
    { n: 1, name: "Комната 1", outside: false, cells: { dlina: c(5.1), shirina: c(null, "нет на плане"), ploshchad: c(17.3) } },
    { n: 2, name: "Помещение 3", outside: false, cells: { dlina: c(2.1), shirina: c(1.6), ploshchad: c(3.6, "по плану 3,4 — разные цифры") } },
    { n: 3, name: "Ванная", outside: false, cells: { dlina: c(2.2), shirina: c(1.7), ploshchad: c(3.7) } },
    { n: 4, name: "Лоджия", outside: true, cells: { dlina: c(3.0), shirina: c(1.2), ploshchad: c(3.6) } },
  ],
  total: { name: "Общая площадь (без балкона и лоджии)", cell: c(41.2, "проверьте: сложено из комнат"), living: 17.3 },
  asks: ["У «Комнаты 1» нет ширины — впишите, если знаете."],
};

/** Настоящий PNG (белый лист w×h, без сжатия-хитростей): нужен, где страница показывает сам лист (кружки KomnatyList рисуются после загрузки картинки). */
function bel(w: number, h: number): Buffer {
  const crcT = Array.from({ length: 256 }, (_, n) => { let c = n; for (let i = 0; i < 8; i++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c >>> 0; });
  const crc = (b: Buffer) => { let c = 0xffffffff; for (const x of b) c = crcT[(c ^ x) & 0xff]! ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
  const chunk = (type: string, data: Buffer) => {
    const td = Buffer.concat([Buffer.from(type, "ascii"), data]);
    const len = Buffer.alloc(4); len.writeUInt32BE(data.length);
    const cr = Buffer.alloc(4); cr.writeUInt32BE(crc(td));
    return Buffer.concat([len, td, cr]);
  };
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 2;     // 8 бит, RGB
  const raw = Buffer.alloc((w * 3 + 1) * h, 255);
  for (let y = 0; y < h; y++) raw[y * (w * 3 + 1)] = 0;                               // фильтр строки — нет
  return Buffer.concat([PNG.subarray(0, 8), chunk("IHDR", ihdr), chunk("IDAT", deflateSync(raw)), chunk("IEND", Buffer.alloc(0))]);
}

async function upload(page: Page, buffer: Buffer = PNG): Promise<{ id: string; k: string }> {
  await page.setExtraHTTPHeaders({ "x-forwarded-for": ip() });
  await page.goto(`${BASE}/try?lang=ru`);
  await page.locator('input[type="file"]').setInputFiles({ name: "plan-K.png", mimeType: "image/png", buffer });
  await page.getByTestId("try-listing").evaluate((el, v) => { (el as HTMLInputElement).value = v; }, BEZ_RAZMEROV);
  await page.locator("form").getByRole("button", { name: "Построить 3D" }).click();
  await page.waitForURL(new RegExp(`/try/[A-Za-z0-9_-]{22}\\?k=[A-Za-z0-9_-]{22}&lang=ru`), { timeout: 15_000 });
  const u = new URL(page.url());
  return { id: u.pathname.split("/").pop()!, k: u.searchParams.get("k")! };
}

async function claim(api: APIRequestContext): Promise<Claimed | null> {
  const r = await api.post(`${BASE}/api/trial/worker/claim`, { headers: AUTH, data: { workerId: "e2e-komnaty", version: "e2e" } });
  expect(r.status()).toBe(200);
  return ((await r.json()) as { job: Claimed | null }).job;
}

async function snap(page: Page, name: string) {
  const dir = process.env.TRY_SNIMKI;
  if (!dir) return;
  await fs.mkdir(dir, { recursive: true });
  for (const v of VIEWS) {
    await page.setViewportSize({ width: v.width, height: v.height });
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.waitForTimeout(250);
    await page.screenshot({ path: path.join(dir, `${name}-${v.tag}.png`), fullPage: true });
  }
  await page.setViewportSize({ width: 1280, height: 800 });
}

test("загрузка → Э2 ждёт «Далее» → правка → «Строим план» → правки у воркера → шаги в базу → результат", async ({ page, request }) => {
  const { id, k } = await upload(page);
  const a = (await claim(request))!;
  expect(a.id).toBe(id);
  expect(a.komnaty).toEqual({ state: null, pravki: [] });
  const lease = { id, attempt: a.attempt, leaseToken: a.leaseToken };
  const sent = await request.post(`${BASE}/api/trial/worker/komnaty`, { headers: AUTH, data: { ...lease, doc: DOC, spentUsd: 0.007 } });
  expect(sent.status(), await sent.text()).toBe(200);

  const form = page.getByTestId("trial-komnaty");
  await expect(form).toBeVisible({ timeout: 15_000 });
  await expect(form.getByRole("heading", { name: DOC.title[0] })).toBeVisible();
  await expect(form.getByTestId("komnaty-row")).toHaveCount(DOC.rows.length);
  await expect(form.getByLabel("Кухня: Длина")).toHaveValue("3,4");
  await expect(form.getByText("нет на плане")).toBeVisible();
  await expect(form.getByText(DOC.total.name).first()).toBeVisible();
  await expect(form.getByText("План нечёткий — проверьте цифры")).toBeVisible();
  await snap(page, "e2-tablica");
  expect(await claim(request)).toBeNull();                                         // ждёт «Далее»: воркеру не отдаётся
  const cnt = (await pg`select count(*)::int as n from trial_jobs where id = ${id} and komnaty_state = 'wait' and lease_token is null`)[0]!;
  expect(cnt.n).toBe(1);

  await form.getByLabel("Комната 1: Ширина").fill("abc");
  await form.getByTestId("komnaty-next").click();
  await expect(form.getByRole("alert")).toContainText(T.badNumber);              // кривое число — «Далее» не уходит
  expect(await claim(request)).toBeNull();
  await form.getByLabel("Комната 1: Ширина").fill("3,4");
  await form.getByLabel(DOC.total.name).fill("123,4");                            // длинное число — влезает ли в поле на 375 (кадр)
  await snap(page, "e2-pravka");
  await form.getByTestId("komnaty-next").click();
  await expect(page.getByText(T.building).first()).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText(T.buildingNote)).toBeVisible();                       // человек видел таблицу и нажал «Далее» сам — «Спасибо … по вашей таблице» как раньше
  await expect(page.getByText(T.buildingNoteAuto)).toHaveCount(0);
  await expect(page.getByTestId("trial-komnaty")).toHaveCount(0);
  await snap(page, "e3-stroim");

  const b = (await claim(request))!;
  expect(b.id).toBe(id);
  expect(b.komnaty.state).toBe("go");
  expect(b.komnaty.pravki).toEqual([expect.objectContaining({ stroka: 1, pole: "shirina", bylo: null, stalo: 3.4 }),
    expect.objectContaining({ stroka: "obshchaya", pole: "ploshchad", bylo: 41.2, stalo: 123.4 })]);
  const lease2 = { id, attempt: b.attempt, leaseToken: b.leaseToken };
  const step = { stepName: "try_agent", kind: "text", provider: "claude-cli", model: "claude-opus-5-5", status: "ok", latencyMs: 60_000, costUsd: 0,
    startedAt: new Date().toISOString(), outputText: "ответ агента" };
  const tr = await request.post(`${BASE}/api/trial/worker/trace`, { headers: AUTH, data: { ...lease2, status: "ok", steps: [step], meta: { phase: "build" } } });
  expect(tr.status(), await tr.text()).toBe(200);
  const seq = ((await tr.json()) as { seq: number }).seq;
  const result = JSON.parse(await fs.readFile(FIXTURE, "utf8")) as Record<string, unknown>;
  const fin = await request.post(`${BASE}/api/trial/worker/result`, { headers: AUTH, data: { ...lease2, result, spentUsd: 0.1 } });
  expect(fin.status(), await fin.text()).toBe(200);
  const st = await request.get(`${BASE}/api/trial/${id}?k=${k}`);
  expect(await st.json()).toMatchObject({ ok: true, job: { status: "done", traceRunId: seq, komnaty: { state: "go", doc: null } } });
});

// «Далее» нажала система (TRIAL_KOMNATY_SHOW выкл, TG 2333): человек таблицу не видел — под заголовком нет «Спасибо» и «таблицы», слова пунктов владельца (TG 2331).
// Сервер стенда идёт с TRIAL_KOMNATY_SHOW=1, поэтому вид задания подменяем так, как его отдаёт сервер при авто-«Далее» (`komnaty: { state: "go", doc: null, auto: true }`);
// сам признак `auto` на настоящем сервере проверяет тест с БД (`_trial-komnaty-db.ts`).
test("авто-«Далее»: «Строим планировку», без «спасибо» и «таблицы»; −контроль: человек нажал сам — прежний текст", async ({ page }) => {
  const { id, k } = await upload(page);
  await page.route(new RegExp(`/api/trial/${id}(\\?.*)?$`), async (route) => {
    const r = await route.fetch();
    const body = (await r.json()) as { job: Record<string, unknown> };
    body.job.komnaty = { state: "go", doc: null, shownAt: null, goAt: null, auto: true };
    await route.fulfill({ response: r, json: body });
  });
  await page.goto(`${BASE}/try/${id}?k=${k}&lang=ru`);
  await expect(page.getByRole("heading", { name: T.buildingAuto })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(T.buildingNoteAuto)).toBeVisible();
  await expect(page.getByText(T.buildingNote)).toHaveCount(0);
  await expect(page.getByText(T.building, { exact: true })).toHaveCount(0);
  const body = (await page.locator("body").innerText()).toLowerCase();
  expect(body).not.toContain("спасибо");
  expect(body).not.toContain("таблиц");
  await snap(page, "e3-stroim-avto");
  await page.setViewportSize({ width: 375, height: 667 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);   // телефон: без горизонтальной прокрутки

  const TE = textOf("en").komnaty;
  await page.goto(`${BASE}/try/${id}?k=${k}&lang=en`);
  await expect(page.getByRole("heading", { name: TE.buildingAuto })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(TE.buildingNoteAuto)).toBeVisible();
  expect((await page.locator("body").innerText()).toLowerCase()).not.toMatch(/thanks|table/);
  await pg`update trial_jobs set status = 'cancelled', finished_at = now(), lease_until = null where id = ${id}`;   // следующие тесты берут задание из очереди — моё им не нужно
});

// T-try-bystro-tablica (владелец TG 2265–2276): таблица на экране сразу, OCR (только подсветка) — в фоне; пока считается — мягкая пометка «сверяем»
test("таблица сразу с пометкой «сверяем» → правка человека → подсветка дорисовалась, правка цела → после «Далее» сверка не меняет", async ({ page, request }) => {
  const SVERKA = "Сверяем числа с листом — через минуту отметим жёлтым, что стоит проверить. Таблицу уже можно читать и править.";
  const plain = { ...DOC, note: null, sverka: SVERKA,
    rows: DOC.rows.map((r) => ({ ...r, cells: { dlina: c(r.cells.dlina.v), shirina: c(r.cells.shirina.v), ploshchad: c(r.cells.ploshchad.v) } })) };
  const lit = { ...DOC, note: null, sverka: null };                              // OCR пришёл: «проверьте» на месте, пометки нет
  const { id } = await upload(page);
  const early = await request.post(`${BASE}/api/trial/worker/komnaty/sverka`, { headers: AUTH, data: { id, doc: lit } });
  expect(early.status()).toBe(425);                                                // таблицы ещё нет у сервера — сверка повторит
  const a = (await claim(request))!;
  const sent = await request.post(`${BASE}/api/trial/worker/komnaty`, { headers: AUTH, data: { id, attempt: a.attempt, leaseToken: a.leaseToken, doc: plain } });
  expect(sent.status(), await sent.text()).toBe(200);

  const form = page.getByTestId("trial-komnaty");
  await expect(form).toBeVisible({ timeout: 15_000 });
  await expect(form.getByTestId("komnaty-sverka")).toHaveText(SVERKA);
  await expect(form.getByText("нет на плане")).toHaveCount(0);                    // подсветки ещё нет
  await expect(form.locator('[data-sverka="1"]').first()).toBeVisible();          // числа с плана — пунктиром «сверяем»
  await snap(page, "e2-sverka-idet");
  await form.getByLabel("Кухня: Длина").fill("3,6");                              // человек правит, пока OCR считается

  const other = { ...lit, rows: lit.rows.slice(1) };
  const bad = await request.post(`${BASE}/api/trial/worker/komnaty/sverka`, { headers: AUTH, data: { id, doc: other } });
  expect(bad.status()).toBe(422);                                                  // другие строки — не принимаем
  const noAuth = await request.post(`${BASE}/api/trial/worker/komnaty/sverka`, { data: { id, doc: lit } });
  expect(noAuth.status()).toBe(401);
  const ok = await request.post(`${BASE}/api/trial/worker/komnaty/sverka`, { headers: AUTH, data: { id, doc: lit } });
  expect(ok.status(), await ok.text()).toBe(200);

  await expect(form.getByText("нет на плане")).toBeVisible({ timeout: 10_000 });  // подсветка дорисовалась (опрос статуса)
  await expect(form.getByTestId("komnaty-sverka")).toBeHidden();
  await expect(form.locator('[data-sverka="1"]')).toHaveCount(0);
  await expect(form.getByLabel("Кухня: Длина")).toHaveValue("3,6");               // правка человека цела
  await snap(page, "e2-sverka-gotovo");
  await form.getByTestId("komnaty-next").click();
  await expect(page.getByText(T.building).first()).toBeVisible({ timeout: 10_000 });
  const late = await request.post(`${BASE}/api/trial/worker/komnaty/sverka`, { headers: AUTH, data: { id, doc: lit } });
  expect(late.status()).toBe(409);                                                 // «Далее» нажато — сверка больше ничего не меняет
  const b = (await claim(request))!;
  expect(b.komnaty.pravki).toEqual([expect.objectContaining({ stroka: 0, pole: "dlina", bylo: 3.4, stalo: 3.6 })]);
  await pg`update trial_jobs set status = 'cancelled', finished_at = now(), lease_until = null where id = ${id}`;
});

test("без ключа на странице таблица не видна — только «ждёт Далее»", async ({ page, request, browser }) => {
  const { id } = await upload(page);
  const a = (await claim(request))!;
  const sent = await request.post(`${BASE}/api/trial/worker/komnaty`, { headers: AUTH, data: { id, attempt: a.attempt, leaseToken: a.leaseToken, doc: DOC } });
  expect(sent.status()).toBe(200);
  const other = await (await browser.newContext()).newPage();
  await other.goto(`${BASE}/try/${id}?lang=ru`);
  await expect(other.getByText(T.waitingNote)).toBeVisible({ timeout: 15_000 });
  await expect(other.getByTestId("trial-komnaty")).toHaveCount(0);
  const st = await request.get(`${BASE}/api/trial/${id}`);
  expect(JSON.stringify(await st.json())).not.toContain("Помещение 3");
  await pg`update trial_jobs set status = 'cancelled', finished_at = now() where id = ${id}`;
});

// Совет 106 § 3.4: на листе 2 квартиры — воркер прислал таблицу каждой (`try_etazhi.s_variantami`); по умолчанию — квартира 2. Человек жмёт «Квартира 1» —
// таблица сразу её (свои строки), правка строки, которой у квартиры 2 нет, → «Далее» → воркер получает номер квартиры и правку под её строки.
test("несколько квартир: переключатель «Квартира N» → таблица выбранной → «Далее» несёт номер; квартиры нет на экране — 422", async ({ page, request }) => {
  const { id, k } = await upload(page);
  const a = (await claim(request))!;
  expect(a.id).toBe(id);
  const K1 = { ...DOC, note: null, asks: [], apartments: 2, manyApts: true, rows: [DOC.rows[0]!, DOC.rows[1]!, { ...DOC.rows[2]!, name: "Коридор" }] };
  const K2 = { ...DOC, note: null, asks: [], apartments: 2, manyApts: true, rows: [{ ...DOC.rows[0]!, name: "Кухня-гостиная" }, { ...DOC.rows[3]!, n: 1 }] };
  const doc = { ...K2, kvartira: 2, kvartiry: [{ apt: 1, summa: 30.8, doc: K1 }, { apt: 2, summa: 13.6, doc: K2 }] };
  const sent = await request.post(`${BASE}/api/trial/worker/komnaty`, { headers: AUTH, data: { id, attempt: a.attempt, leaseToken: a.leaseToken, doc } });
  expect(sent.status(), await sent.text()).toBe(200);

  const form = page.getByTestId("trial-komnaty");
  await expect(form).toBeVisible({ timeout: 15_000 });
  await expect(form.getByTestId("komnaty-many")).toContainText(T.manyAptsVybor(2));
  await expect(form.getByTestId("komnaty-kvartira-2")).toHaveAttribute("aria-pressed", "true");   // по умолчанию — квартира воркера
  await expect(form.getByTestId("komnaty-row")).toHaveCount(2);
  await expect(form.getByText("Кухня-гостиная")).toBeVisible();
  await snap(page, "e2-kvartiry-po-umolchaniyu");
  await form.getByTestId("komnaty-kvartira-1").click();
  await expect(form.getByTestId("komnaty-kvartira-1")).toHaveAttribute("aria-pressed", "true");
  await expect(form.getByTestId("komnaty-row")).toHaveCount(3);
  await expect(form.getByText("Коридор")).toBeVisible();
  await form.getByLabel("Коридор: Длина").fill("2,5");
  await snap(page, "e2-kvartira-1");

  const bad = await request.post(`${BASE}/api/trial/${id}/komnaty`, { data: { k, request_id: "go-00000003", pravki: [], kvartira: 3 } });
  expect(bad.status()).toBe(422);                                                  // −контроль: такой квартиры на экране нет
  expect(await claim(request)).toBeNull();

  await form.getByTestId("komnaty-next").click();
  await expect(page.getByText(T.building).first()).toBeVisible({ timeout: 10_000 });
  const b = (await claim(request))! as Claimed & { komnaty: { kvartira?: number } };
  expect(b.id).toBe(id);
  expect(b.komnaty).toMatchObject({ state: "go", kvartira: 1, pravki: [expect.objectContaining({ stroka: 2, pole: "dlina", bylo: 2.1, stalo: 2.5 })] });
  await pg`update trial_jobs set status = 'cancelled', finished_at = now() where id = ${id}`;
});

// Стык (нашёл router-2, директор router 30.11): кружки листа (KomnatyList) — той же квартиры, что таблица. Выбор квартиры живёт в TrialStatus:
// по умолчанию — квартира воркера (кружки 7, 8), «Квартира 1» → кружки её строк с точкой (1, 2; «Коридор» без точки — без кружка), «Квартира 2» — назад.
test("несколько квартир: кружки на листе — выбранной квартиры, переключаются вместе с таблицей", async ({ page, request }) => {
  const { id } = await upload(page, bel(400, 300));
  const a = (await claim(request))!;
  expect(a.id).toBe(id);
  const K1 = { ...DOC, note: null, asks: [], apartments: 2, manyApts: true,
    rows: [{ ...DOC.rows[0]!, name: "Кухня 1", metka: "1", pt: [200, 300] as [number, number], kr: [210, 310] as [number, number] },
           { ...DOC.rows[1]!, name: "Комната 2", metka: "2", pt: [600, 300] as [number, number] },
           { ...DOC.rows[2]!, name: "Коридор" }] };
  const K2 = { ...DOC, note: null, asks: [], apartments: 2, manyApts: true,
    rows: [{ ...DOC.rows[0]!, name: "Кухня-гостиная 7", metka: "7", pt: [300, 700] as [number, number] },
           { ...DOC.rows[3]!, n: 1, name: "Ванная 8", metka: "8", pt: [700, 700] as [number, number] }] };
  const doc = { ...K2, kvartira: 2, kvartiry: [{ apt: 1, summa: 30.8, doc: K1 }, { apt: 2, summa: 13.6, doc: K2 }] };
  const sent = await request.post(`${BASE}/api/trial/worker/komnaty`, { headers: AUTH, data: { id, attempt: a.attempt, leaseToken: a.leaseToken, doc } });
  expect(sent.status(), await sent.text()).toBe(200);

  const form = page.getByTestId("trial-komnaty");
  const marks = page.getByTestId("komnaty-list").getByTestId("komnaty-list-mark");
  const metki = async () => (await marks.evaluateAll((els) => els.map((e) => e.getAttribute("data-metka")))).sort();
  await expect(form).toBeVisible({ timeout: 15_000 });
  await expect(marks).toHaveCount(2, { timeout: 10_000 });                          // −контроль: по умолчанию — кружки квартиры 2
  expect(await metki()).toEqual(["7", "8"]);
  await snap(page, "e2-kruzhki-kvartira-2");
  await form.getByTestId("komnaty-kvartira-1").click();
  await expect(form.getByTestId("komnaty-row")).toHaveCount(3);
  await expect.poll(metki).toEqual(["1", "2"]);                                     // строк с точкой у квартиры 1 — две из трёх, номера её
  await snap(page, "e2-kruzhki-kvartira-1");
  await form.getByTestId("komnaty-kvartira-2").click();
  await expect(form.getByTestId("komnaty-row")).toHaveCount(2);
  await expect.poll(metki).toEqual(["7", "8"]);
  await pg`update trial_jobs set status = 'cancelled', finished_at = now() where id = ${id}`;
});

// Директор router 30.11 (кадр стыка: у кв. 2 стояла общая 41,2 всего листа): общая и жилая — ВЫБРАННОЙ квартиры, как их шлёт воркер
// (try_etazhi.obshchaya_kvartiry: общая объявления чужая → сумма комнат квартиры, жёлтая «сложено из комнат квартиры»). Кв. 2 → 13,6 без жилой
// (кухня-гостиная и ванная), кв. 1 → 30,8 и жилая 17,3; назад на кв. 2 — снова 13,6 (−контроль: число не залипает от другой квартиры).
test("несколько квартир: общая и жилая — выбранной квартиры", async ({ page, request }) => {
  const { id } = await upload(page);
  const a = (await claim(request))!;
  expect(a.id).toBe(id);
  const why = "сложено из комнат квартиры — проверьте";
  const K1 = { ...DOC, note: null, asks: [], apartments: 2, manyApts: true, rows: [DOC.rows[0]!, DOC.rows[1]!, { ...DOC.rows[2]!, name: "Коридор" }],
    total: { ...DOC.total, cell: c(30.8, why), living: 17.3 } };
  const K2 = { ...DOC, note: null, asks: [], apartments: 2, manyApts: true, rows: [{ ...DOC.rows[0]!, name: "Кухня-гостиная" }, { ...DOC.rows[3]!, n: 1 }],
    total: { ...DOC.total, cell: c(13.6, why), living: null } };
  const doc = { ...K2, kvartira: 2, kvartiry: [{ apt: 1, summa: 30.8, doc: K1 }, { apt: 2, summa: 13.6, doc: K2 }] };
  const sent = await request.post(`${BASE}/api/trial/worker/komnaty`, { headers: AUTH, data: { id, attempt: a.attempt, leaseToken: a.leaseToken, doc } });
  expect(sent.status(), await sent.text()).toBe(200);

  const form = page.getByTestId("trial-komnaty");
  const obshchaya = form.getByLabel(DOC.total.name);
  await expect(form).toBeVisible({ timeout: 15_000 });
  await expect(obshchaya).toHaveValue("13,6");                                      // кв. 2 по умолчанию — её сумма, не 41,2 листа
  await expect(form.getByText(why)).toBeVisible();
  await expect(form.getByText(`${T.living} `)).toHaveCount(0);                      // жилых комнат у кв. 2 нет — строки «жилая» нет
  await snap(page, "e2-obshchaya-kvartira-2");
  await form.getByTestId("komnaty-kvartira-1").click();
  await expect(obshchaya).toHaveValue("30,8");
  await expect(form.getByText(`${T.living} 17,3`)).toBeVisible();
  await snap(page, "e2-obshchaya-kvartira-1");
  await form.getByTestId("komnaty-kvartira-2").click();
  await expect(obshchaya).toHaveValue("13,6");
  await pg`update trial_jobs set status = 'cancelled', finished_at = now() where id = ${id}`;
});

// Директор 29.11: ни одна квартира не ближе к общей из объявления, чем на 10 % (spb-10463179: 39,6 и 40,3 при 56,5) — воркер шлёт `vyborNuzhen` без
// `kvartira`. Страница: строка «ни одна не совпала — выберите», ни одна кнопка не нажата, таблицы нет; «Далее» без выбора не уходит (и сервер — 422).
test("ни одна квартира не совпала с площадью объявления: без выбора таблицы нет и «Далее» не уходит; выбрал — уходит с номером", async ({ page, request }) => {
  const { id, k } = await upload(page);
  const a = (await claim(request))!;
  expect(a.id).toBe(id);
  const K1 = { ...DOC, note: null, asks: [], apartments: 2, manyApts: true, rows: [DOC.rows[0]!, DOC.rows[1]!, { ...DOC.rows[2]!, name: "Коридор" }] };
  const K2 = { ...DOC, note: null, asks: [], apartments: 2, manyApts: true, rows: [{ ...DOC.rows[0]!, name: "Кухня-гостиная" }, { ...DOC.rows[3]!, n: 1 }] };
  const doc = { ...K2, vyborNuzhen: true, kvartiry: [{ apt: 1, summa: 39.6, doc: K1 }, { apt: 2, summa: 40.3, doc: K2 }] };
  const sent = await request.post(`${BASE}/api/trial/worker/komnaty`, { headers: AUTH, data: { id, attempt: a.attempt, leaseToken: a.leaseToken, doc } });
  expect(sent.status(), await sent.text()).toBe(200);

  const form = page.getByTestId("trial-komnaty");
  await expect(form).toBeVisible({ timeout: 15_000 });
  await expect(form.getByTestId("komnaty-many-text")).toHaveText(T.manyAptsNikakaya);
  await expect(form.getByTestId("komnaty-kvartira-1")).toHaveAttribute("aria-pressed", "false");
  await expect(form.getByTestId("komnaty-kvartira-2")).toHaveAttribute("aria-pressed", "false");
  await expect(form.getByTestId("komnaty-row")).toHaveCount(0);                    // таблицы нет, пока не выбрано
  await expect(form.getByText("Кухня-гостиная")).toHaveCount(0);
  await snap(page, "e2-kvartira-ne-sovpala");

  const bez = await request.post(`${BASE}/api/trial/${id}/komnaty`, { data: { k, request_id: "go-00000004", pravki: [] } });
  expect(bez.status()).toBe(422);                                                  // сервер: без выбора — need_kvartira
  expect(await bez.json()).toMatchObject({ error: "need_kvartira" });
  await form.getByTestId("komnaty-next").click();
  await expect(form.getByRole("alert")).toHaveText(T.kvartiraNuzhna);
  await expect(page.getByText(T.building)).toHaveCount(0);
  expect(await claim(request)).toBeNull();                                          // ничего не ушло
  await snap(page, "e2-kvartira-ne-vybrana-dalee");

  await form.getByTestId("komnaty-kvartira-1").click();
  await expect(form.getByTestId("komnaty-kvartira-1")).toHaveAttribute("aria-pressed", "true");
  await expect(form.getByTestId("komnaty-row")).toHaveCount(3);
  await expect(form.getByRole("alert")).toHaveCount(0);
  await snap(page, "e2-kvartira-vybrana");
  await form.getByTestId("komnaty-next").click();
  await expect(page.getByText(T.building).first()).toBeVisible({ timeout: 10_000 });
  const b = (await claim(request))! as Claimed & { komnaty: { kvartira?: number } };
  expect(b.id).toBe(id);
  expect(b.komnaty).toMatchObject({ state: "go", kvartira: 1 });                    // K для Opus — из выбора человека
  await pg`update trial_jobs set status = 'cancelled', finished_at = now() where id = ${id}`;
});

// T-nomera-komnat, коммит 4: над таблицей — лист человека с НОМЕРАМИ КОМНАТ (кружок = номер строки; строка без точки — без кружка). Лист отдаётся
// по ключу правки этого задания (`sheet?k=`): чужой ключ — 403, без ключа — 404. Телефон: карточка свёрнута; ПК: раскрыта. Нажатие — во весь экран.
// Кадры RU/EN 375×667 и 1280×800 — при TRY_SNIMKI; свой лист и документ для кадров — TRY_KRUZHKI_SHEET (картинка) и TRY_KRUZHKI_DOC (документ Э2).
const SHEET = path.join(process.cwd(), "tests/fixtures/trial-ask-sheet.jpg");      // 1100×780: Кухня, Комната 1, Ванная, Комната 2, Коридор
const NOM = [["1", 273, 250], ["2", 727, 308], ["3", 177, 667], ["4", 468, 731], ["5", 791, 731]] as const;
const DOC_NOM = { ...DOC, note: null, rows: [
  ...["Кухня 1", "Комната 2", "Ванная 3", "Комната 4", "Коридор 5"].map((name, i) => ({
    n: i, name, outside: false, metka: NOM[i]![0], pt: [NOM[i]![1], NOM[i]![2]], cells: { dlina: c(3.1), shirina: c(2.8), ploshchad: c(8.7) } })),
  { n: 5, name: "Кладовая", outside: false, cells: { dlina: c(null), shirina: c(null), ploshchad: c(1.5) } },       // из слов человека — точки нет
] };

test("Э2: лист с номерами комнат — кружков столько, сколько строк с точкой; лист только по своему ключу; RU/EN, 375 и ПК", async ({ page, request }) => {
  const own = process.env.TRY_KRUZHKI_SHEET;
  const img = await fs.readFile(own || SHEET);
  const doc = process.env.TRY_KRUZHKI_DOC ? JSON.parse(await fs.readFile(process.env.TRY_KRUZHKI_DOC, "utf8")) as typeof DOC_NOM : DOC_NOM;
  const withPt = doc.rows.filter((r) => "metka" in r && "pt" in r && r.metka && r.pt).length;
  await page.setExtraHTTPHeaders({ "x-forwarded-for": ip() });
  await page.goto(`${BASE}/try?lang=ru`);
  await page.locator('input[type="file"]').setInputFiles({ name: "plan-N.jpg", mimeType: "image/jpeg", buffer: img });
  await page.getByTestId("try-listing").evaluate((el, v) => { (el as HTMLInputElement).value = v; }, BEZ_RAZMEROV);
  await page.locator("form").getByRole("button", { name: "Построить 3D" }).click();
  await page.waitForURL(new RegExp(`/try/[A-Za-z0-9_-]{22}\\?k=[A-Za-z0-9_-]{22}&lang=ru`), { timeout: 15_000 });
  const u = new URL(page.url());
  const id = u.pathname.split("/").pop()!;
  const k = u.searchParams.get("k")!;
  const a = (await claim(request))!;
  const sent = await request.post(`${BASE}/api/trial/worker/komnaty`, { headers: AUTH, data: { id, attempt: a.attempt, leaseToken: a.leaseToken, doc } });
  expect(sent.status(), await sent.text()).toBe(200);

  expect((await request.get(`${BASE}/api/trial/${id}/sheet?k=${k}`)).status()).toBe(200);
  expect((await request.get(`${BASE}/api/trial/${id}/sheet?k=${"x".repeat(22)}`)).status()).toBe(403);
  expect((await request.get(`${BASE}/api/trial/${id}/sheet`)).status()).toBe(404);

  const shot = async (lang: "ru" | "en") => {
    const dir = process.env.TRY_SNIMKI;
    for (const v of VIEWS) {
      await page.setViewportSize({ width: v.width, height: v.height });
      await page.goto(`${BASE}/try/${id}?k=${k}&lang=${lang}`);
      const card = page.getByTestId("komnaty-list");
      await expect(card).toBeVisible({ timeout: 15_000 });
      await expect(card.locator("summary")).toHaveText(textOf(lang).komnaty.listTitle);
      if (v.width < 768) {
        await expect(card).not.toHaveAttribute("open", "");                        // телефон: свёрнуто, таблица сразу под заголовком
        if (dir) await page.screenshot({ path: path.join(dir, `e2-list-svernut-${lang}-${v.tag}.png`), fullPage: true });
        await card.locator("summary").click();
      }
      await expect(card).toHaveAttribute("open", "");
      await expect(card.getByTestId("komnaty-list-mark")).toHaveCount(withPt);
      if (dir) {
        await fs.mkdir(dir, { recursive: true });
        await page.waitForTimeout(250);
        await page.screenshot({ path: path.join(dir, `e2-list-${lang}-${v.tag}.png`), fullPage: true });
      }
    }
    await card0(page).getByTestId("komnaty-list-open").click();
    await expect(page.getByTestId("plan-zoom")).toBeVisible();
    await expect(page.getByTestId("plan-zoom").getByTestId("komnaty-list-mark").first()).toBeAttached();
    if (dir) await page.screenshot({ path: path.join(dir, `e2-list-zoom-${lang}-1280x800.png`) });
    await page.getByTestId("sheet-zoom-close").click();
  };
  await shot("ru");
  await shot("en");
  await pg`update trial_jobs set status = 'cancelled', finished_at = now(), lease_until = null where id = ${id}`;
});

const card0 = (page: Page) => page.getByTestId("komnaty-list");
