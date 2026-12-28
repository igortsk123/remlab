import { mkdirSync, readFileSync, writeFileSync, existsSync, appendFileSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { join } from "node:path";
import { expect, type BrowserContext, type Page, type TestInfo } from "@playwright/test";

// Z177, зона И: общие помощники сквозной приёмки. Секретов не печатают: коды, ключи и куки читаются из файлов 600 и в кадрах замазываются.

export const OUT = process.env.STEND_OUT ?? join(tmpdir(), "stend-skvoznoj");
export const VHOD = process.env.STEND_VHOD ?? join(homedir(), "remlab-logs/T-20261228-z173/vhod");
export const BUDZHET = Number(process.env.STEND_BUDZHET ?? "3");
export const PLATNOE = process.env.STEND_PLATNOE === "1";
export const API = "/api/partner/v1";

mkdirSync(join(OUT, "kadry"), { recursive: true, mode: 0o700 });

export const read = (f: string) => readFileSync(f.startsWith("/") ? f : join(OUT, f), "utf8").trim();
export const save600 = (f: string, s: string) => writeFileSync(join(OUT, f), s + "\n", { mode: 0o600 });
export const has = (f: string) => existsSync(join(OUT, f));
export const vhod = (f: string) => readFileSync(join(VHOD, f), "utf8").trim();

/** Строка наблюдения (не дефект и не успех): уходит в `obs.txt` рядом с кадрами. */
export function obs(testInfo: TestInfo, id: string, text: string) {
  appendFileSync(join(OUT, "obs.txt"), `${id} [${testInfo.project.name}] ${text}\n`);
}

/** Кадр: файл `kadry/<проект>/<имя>.png`; `mask` — селекторы, чьё значение/текст закрывается перед снимком. */
export async function snap(page: Page, testInfo: TestInfo, name: string, mask: string[] = []) {
  for (const sel of mask) {
    await page.evaluate((s) => {
      document.querySelectorAll(s).forEach((el) => {
        if (el instanceof HTMLInputElement) el.type = "password";
        else el.textContent = "••••••••••••";
      });
    }, sel);
  }
  const dir = join(OUT, "kadry", testInfo.project.name);
  mkdirSync(dir, { recursive: true });
  await page.waitForTimeout(300);
  await page.screenshot({ path: join(dir, `${name}.png`) });
}

/** Данные тестовой компании P1: создаются шагом B на ПК и читаются остальными (в т. ч. на 375). */
export type Kompaniya = { name: string; phone: string; id?: string };
export const kompaniya = (): Kompaniya => JSON.parse(read("kompaniya.json"));
export const sohranitKompaniyu = (k: Kompaniya) => save600("kompaniya.json", JSON.stringify(k));

/** Уникальный хвост запуска: ЧЧММ по Лондону, телефон `+7 900 555-ЧЧ-ММ` (выдуманный). */
export function metkaProgona() {
  const t = new Date().toLocaleTimeString("ru-RU", { timeZone: "Europe/London", hour12: false });
  const hm = t.replace(/:/g, "").slice(0, 4);
  return { hm, phone: `+7 900 555-${hm.slice(0, 2)}-${hm.slice(2)}` };
}

/** Вход владельца: пара «телефон:код» из файла; сессия `lk_admin` живёт 2 ч. */
export async function vojtiAdminom(context: BrowserContext, base: string) {
  const [phone, code] = vhod("admin-para.txt").split(":");
  const r = await context.request.post(`${base}/admin/enter`, { headers: { "content-type": "application/json", origin: base }, data: { action: "verify", phone, code, kind: "perm" } });
  expect(r.status(), "вход владельца").toBe(200);
}

/** Вход партнёра постоянным кодом через форму `/lk/vhod`. Код — из файла, в кадре замазан. */
export async function vojtiPartnerom(page: Page, phone: string, code: string) {
  await page.goto("/lk/vhod", { waitUntil: "networkidle" });
  await page.getByLabel("Телефон").fill(phone);
  await page.getByRole("button", { name: "Войти постоянным кодом" }).first().click();
  const kod = page.locator('input[placeholder="6 цифр"]');
  await kod.waitFor();
  await kod.fill(code);
}

/** Счётчик платных распознаваний за прогон (файл `platnye.txt`: по строке на отправку). Падает, если бюджет исчерпан. */
export function zanyatBudzhet(testInfo: TestInfo, kanal: string) {
  const f = join(OUT, "platnye.txt");
  const n = existsSync(f) ? readFileSync(f, "utf8").split("\n").filter(Boolean).length : 0;
  if (!PLATNOE) throw new Error("платный шаг без STEND_PLATNOE=1");
  if (n >= BUDZHET) throw new Error(`бюджет распознаваний исчерпан: ${n} из ${BUDZHET}`);
  appendFileSync(f, `${new Date().toISOString()} ${kanal} ${testInfo.title}\n`);
  return n + 1;
}
