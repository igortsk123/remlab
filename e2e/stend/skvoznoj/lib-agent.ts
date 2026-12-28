import { appendFileSync, existsSync, mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, type APIRequestContext, type Browser, type BrowserContext, type Page, type TestInfo } from "@playwright/test";
import { OUT, has, kompaniya, obs, read, save600, vhod, vojtiPartnerom, zanyatBudzhet } from "./lib";

// Z177, зона И, волна «после выкладки»: помощники сценариев C08–C16, F–L. Секретов не печатают: коды и ключи — только файлы 600 в `OUT`, в журнал запросов
// и в `obs.txt` попадают статусы и маски. Код `lib.ts` не менялся — всё новое здесь.
//
// Что задаёт запуск (директор, при выкладке общей базы):
//   STEND_PARTNER_API=0|1, STEND_TRY_LOGIN=0|1 — какое сочетание флагов сейчас на стенде (тест не может его прочитать: окружение службы закрыто);
//   STEND_REZHIM=zapis — воркеры отвечают записями (бесплатно, бюджет не считается); без него — настоящее распознавание: STEND_PLATNOE=1 и бюджет ≤ STEND_BUDZHET.

export const REZHIM: "zapis" | "nastoyashchij" = process.env.STEND_REZHIM === "zapis" ? "zapis" : "nastoyashchij";
export const flagi = () => ({
  zadano: process.env.STEND_PARTNER_API !== undefined && process.env.STEND_TRY_LOGIN !== undefined,
  partnerApi: process.env.STEND_PARTNER_API === "1",
  tryLogin: process.env.STEND_TRY_LOGIN === "1",
});
/** Причина пропуска, если на стенде не включён вход на /try (TRY_LOGIN=1); пусто — можно гонять. */
export const bezTryLogin = (): string | false => (flagi().tryLogin ? false : "нужен STEND_TRY_LOGIN=1 (вход на /try включён на стенде)");

// ── Люди тестовой компании P1 (создаёт этап C; остальные этапы читают) ──────────────────────────────────────────────────────────────────
export type Kto = "a1" | "a2" | "a3" | "b1";
type Opisanie = { rol: "agent" | "accountant"; canTry: boolean; canApi: boolean; imya: string; nomer: number };
export const LYUDI: Record<Kto, Opisanie> = {
  a1: { rol: "agent", canTry: true, canApi: true, imya: "Агент А1 (try и API)", nomer: 6 },
  a2: { rol: "agent", canTry: true, canApi: false, imya: "Агент А2 (только try)", nomer: 7 },
  a3: { rol: "agent", canTry: true, canApi: false, imya: "Агент А3 (будет остановлен)", nomer: 8 },
  b1: { rol: "accountant", canTry: false, canApi: false, imya: "Бухгалтер Б1", nomer: 9 },
};
/** Телефон сотрудника — от телефона компании: `+7 900 555-ЧЧ-ММ` → `+7 900 55N-ЧЧ-ММ` (выдуманный, N по человеку). */
export const telefon = (kto: Kto): string => kompaniya().phone.replace("555-", `55${LYUDI[kto].nomer % 10}-`);
export const cifry = (s: string): string => s.replace(/\D/g, "");
const kodFajl = (kto: Kto) => `kod-${kto}.txt`;
export const kodSotrudnika = (kto: Kto): string => read(kodFajl(kto));
export const imeetKod = (kto: Kto): boolean => has(kodFajl(kto));

// ── Запись запросов для доказательств (`evidence/requests.jsonl`): метод, адрес без ключей правки, статус ───────────────────────────────────
const maska = (u: string) => u.replace(/([?&]k=)[^&]+/g, "$1•").replace(/([?&](?:key|token|code)=)[^&]+/g, "$1•");
export function zhurnal(testInfo: TestInfo, id: string, method: string, url: string, status: number, zametka = "") {
  mkdirSync(join(OUT, "evidence"), { recursive: true, mode: 0o700 });
  appendFileSync(join(OUT, "evidence", "requests.jsonl"), JSON.stringify({ t: new Date().toISOString(), proekt: testInfo.project.name, id, method, url: maska(url), status, zametka }) + "\n");
}

export type Otvet<T = Record<string, unknown>> = { status: number; json: T; headers: Record<string, string> };
/** Запрос с записью в журнал. Тело ответа разбирается как JSON, если это JSON; иначе `json = {}`. Происхождение (`origin`) — стенд, как у настоящей страницы. */
export async function zapros<T = Record<string, unknown>>(
  request: APIRequestContext, testInfo: TestInfo, id: string, method: "GET" | "POST" | "DELETE" | "PATCH", url: string,
  opts: { data?: unknown; headers?: Record<string, string>; maxRedirects?: number; multipart?: Record<string, string | number | boolean | { name: string; mimeType: string; buffer: Buffer }> } = {},
): Promise<Otvet<T>> {
  const base = testInfo.project.use.baseURL ?? "";
  const r = await request.fetch(url, { method, data: opts.data, multipart: opts.multipart, maxRedirects: opts.maxRedirects, headers: { origin: base, ...(opts.headers ?? {}) } });
  let json = {} as T;
  try { json = (await r.json()) as T; } catch { /* не JSON — страница или файл */ }
  zhurnal(testInfo, id, method, url, r.status());
  return { status: r.status(), json, headers: r.headers() };
}

// ── Платное: распознавание ───────────────────────────────────────────────────────────────────────────────────────────────────────────
/** Перед каждой отправкой планировки. На записях (`STEND_REZHIM=zapis`) — только строка в `zagruzki.txt`; на настоящем — бюджет `zanyatBudzhet` (≤ 3 за весь прогон). */
export function razreshitZagruzku(testInfo: TestInfo, kanal: string): number {
  if (REZHIM === "zapis") {
    appendFileSync(join(OUT, "zagruzki.txt"), `${new Date().toISOString()} ${kanal} ${testInfo.title}\n`);
    return 0;
  }
  return zanyatBudzhet(testInfo, kanal);
}
/** Планировки плана Astra: F1 — двухкомнатная, F2 — трёхкомнатная, F3 — фото с наклоном. Файл `OUT/files/<F>.jpg`; для F1 запасной — `plan.jpg` прошлых прогонов. */
export function fajlPlana(kod: "F1" | "F2" | "F3"): { name: string; mimeType: string; buffer: Buffer } {
  const kandidaty = [`${kod}.jpg`, `${kod}.png`, ...(kod === "F1" ? ["plan.jpg"] : [])];
  for (const f of kandidaty) {
    const p = join(OUT, "files", f);
    if (existsSync(p)) return { name: f, mimeType: f.endsWith(".png") ? "image/png" : "image/jpeg", buffer: readFileSync(p) };
  }
  throw new Error(`нет файла планировки ${kod} в ${join(OUT, "files")} (положить ${kandidaty[0]})`);
}

// ── Браузерные окна ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────
/** Отдельное окно браузера со своей сессией (кука стенда `rt_k` та же, что в конфиге) — для сценариев «агент и владелец одновременно», «покупатель в чистом профиле». */
export async function novoeOkno(browser: Browser, testInfo: TestInfo, viewport?: { width: number; height: number }): Promise<BrowserContext> {
  const base = testInfo.project.use.baseURL!;
  return browser.newContext({
    baseURL: base, ignoreHTTPSErrors: true, viewport: viewport ?? testInfo.project.use.viewport ?? undefined, isMobile: testInfo.project.use.isMobile, hasTouch: testInfo.project.use.hasTouch,
    storageState: { cookies: [{ name: "rt_k", value: process.env.STEND_KUKA ?? "", domain: new URL(base).hostname, path: "/", expires: -1, httpOnly: false, secure: true, sameSite: "Lax" }], origins: [] },
  });
}

/** Вход сотрудника постоянным кодом через форму `/lk/vhod`. */
export async function vojtiSotrudnikom(page: Page, kto: Kto, next?: string) {
  await page.goto(next ? `/lk/vhod?next=${encodeURIComponent(next)}` : "/lk/vhod", { waitUntil: "networkidle" });
  await page.getByLabel("Телефон").fill(telefon(kto));
  await page.getByRole("button", { name: "Войти постоянным кодом" }).first().click();
  const kod = page.locator('input[placeholder="6 цифр"]');
  await kod.waitFor();
  await kod.fill(kodSotrudnika(kto));
}
/** Вход администратора P1 (код компании — файл `kod.txt` этапа B). */
export async function vojtiAdminomP1(page: Page) {
  await vojtiPartnerom(page, kompaniya().phone, read("kod.txt"));
  await page.waitForURL(/\/lk\/(limit|zadaniya|kompaniya)|\/try/, { timeout: 20_000 });
}

// ── Данные кабинета (сессия уже есть у `request`) ─────────────────────────────────────────────────────────────────────────────────────
export type Sotrudnik = { id: number; name: string | null; phone: string | null; role: string; active: boolean; canTry?: boolean; canApi?: boolean };
export async function spisokSotrudnikov(request: APIRequestContext, testInfo: TestInfo, id: string): Promise<Sotrudnik[]> {
  const r = await zapros<{ staff?: Sotrudnik[] }>(request, testInfo, id, "GET", "/api/lk/company");
  expect(r.status, "список сотрудников (нужна сессия администратора)").toBe(200);
  return r.json.staff ?? [];
}
export const naitiSotrudnika = (spisok: Sotrudnik[], kto: Kto): Sotrudnik | undefined => spisok.find((s) => s.phone !== null && cifry(s.phone).endsWith(cifry(telefon(kto)).slice(-10)));
export async function idSotrudnika(request: APIRequestContext, testInfo: TestInfo, kto: Kto): Promise<number> {
  const s = naitiSotrudnika(await spisokSotrudnikov(request, testInfo, `staff-${kto}`), kto);
  expect(s, `сотрудник ${kto} есть в списке компании`).toBeTruthy();
  return s!.id;
}
export async function ostatok(request: APIRequestContext, testInfo: TestInfo, id: string): Promise<number> {
  const r = await zapros<{ remaining?: number }>(request, testInfo, id, "GET", "/api/lk/limit");
  expect(r.status, "остаток: нужна сессия администратора или бухгалтера").toBe(200);
  return Number(r.json.remaining);
}
export type StrokaZadaniya = { id: string; status: string; yourNumber?: string; createdAt?: string };
export async function zadaniya(request: APIRequestContext, testInfo: TestInfo, id: string, query = ""): Promise<{ items: StrokaZadaniya[]; total: number; remaining: number }> {
  const r = await zapros<{ items?: StrokaZadaniya[]; total?: number; remaining?: number }>(request, testInfo, id, "GET", `/api/lk/plans${query}`);
  expect(r.status, "список заданий").toBe(200);
  return { items: r.json.items ?? [], total: Number(r.json.total ?? 0), remaining: Number(r.json.remaining ?? NaN) };
}
/** Номер задания из адреса вида `/try/<id>` или `/try/<id>?k=…` (ключ правки наружу не отдаётся). */
export const idIzAdresa = (url: string): string | null => /\/try\/([A-Za-z0-9_-]{20,24})(?:[/?#]|$)/.exec(new URL(url, "http://x").pathname + new URL(url, "http://x").search)?.[1] ?? null;
/** Адрес редактора с ключом правки — в файл 600, наружу только маска. */
export function sohranitRedaktor(kto: Kto | "p1", url: string) {
  const u = new URL(url, "http://x");
  const k = u.searchParams.get("k");
  if (!k) return;
  save600(`redaktor-${kto}.txt`, `${u.pathname}?k=${k}`);
}
export const redaktor = (kto: Kto | "p1"): string => read(`redaktor-${kto}.txt`);
export const klyuchPravki = (adres: string): string => new URL(adres, "http://x").searchParams.get("k") ?? "";
/** Ждёт, пока `check()` вернёт истину; возвращает секунды ожидания. Для времени 2D/3D/пересчёта (§ 7 плана Astra). */
export async function zhdat(check: () => Promise<boolean>, { sekund, shag = 3 }: { sekund: number; shag?: number }): Promise<number> {
  const t0 = Date.now();
  while ((Date.now() - t0) / 1000 < sekund) {
    if (await check()) return Math.round((Date.now() - t0) / 100) / 10;
    await new Promise((r) => setTimeout(r, shag * 1000));
  }
  throw new Error(`не дождалась за ${sekund} с`);
}
/** Строка наблюдения со временем (по Лондону) — для таблицы скорости § 7. */
export const vremya = (): string => new Date().toLocaleTimeString("ru-RU", { timeZone: "Europe/London", hour12: false });
export { obs, vhod };

// ── Отчёт использования компании (зона З, `GET /api/usage/partner`; тип `PartnerUsage` в `lib/usage/partner-report.ts`) ────────────────────────────────────────
export type OtchetKompanii = {
  ok: true; role: string; window: { from: string; to: string }; caption: string;
  summary: { created: number; done: number; failed: number; published: number; refunded: number; withVisit: number; withShop: number; visits: number; repeatVisits: number; rooms: number; fewData: boolean };
  money: { reserved: number; used: number; refunded: number; open: number; remaining: number | null; available: boolean };
  days: { day: string; created: number; visits: number }[];
  agents: { staffId: number | null; label: string; created: number; done: number; failed: number; refunded: number; published: number }[];
  agentOptions: { id: number; label: string }[]; agentFilter: number | null;
  jobs: { id: string; createdAt: string; agent: string; channel: string; status: string; expiresAt: string | null; published: boolean; visits: number; shop: number; link: string | null }[] | null;
  jobsMore: number;
  products: { itemId: string; opens: number; clicks: number; replaces: number; hosts: string[] }[];
};
/** Отчёт под сессией сотрудника; `agent` — номер сотрудника для фильтра. Каналы в строках заданий: «Кабинет», «Сайт», «API». */
export const otchet = async (request: APIRequestContext, testInfo: TestInfo, tag: string, agent?: number): Promise<OtchetKompanii> => {
  const r = await zapros<OtchetKompanii>(request, testInfo, tag, "GET", `/api/usage/partner${agent ? `?agent=${agent}` : ""}`);
  if (r.status !== 200) throw new Error(`${tag}: /api/usage/partner → ${r.status}`);
  return r.json;
};
