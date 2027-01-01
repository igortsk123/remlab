import { mkdirSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import postgres from "postgres";
import { LK_COOKIE, signLkToken } from "../../../lib/lk/session";
import { TRIAL_DB, TRIAL_ETAZHI_BASE, TRIAL_ETAZHI_OWN_KEY } from "../../trial-env";

// Z3272 · план Астры № 183 · M9b · состояние lk-spisok («Подключение сайта», кабинет партнёра). Независимая e2e-проверка того, что УЖЕ есть в коде:
// страница `/lk/klyuchi` (components/lk/KeysView.tsx). Что проверяется: права (кто видит, кто нет), действия (создать ключ → виден один раз → отозвать),
// четыре ширины без горизонтальной прокрутки с кадром на каждую, доступность (подпись у каждой кнопки и поля, фокус клавишей, окно держит фокус).
// Сервер — тот же, что у пути Этажей (порт 3002, `playwright.config.ts`): у него есть тестовая база и ключ владельца, из которого выводится подпись входа в кабинет.
// Вход — настоящая подписанная cookie `lk_partner` (`lib/lk/session.ts`) на сотрудников, которых спека заводит в ТЕСТОВОЙ базе (свои партнёры с меткой прогона, в конце убираются).
// Таблицы «Сайты для окна» (состояния lk-spisok/lk-pusto/lk-oshibka макета m9b) в коде ещё нет — эти проверки оформлены как test.fixme с причиной (внизу файла).
// Без TEST_DATABASE_URL спека пропускается (как e2e/trial-etazhi.spec.ts). Запуск: только Azure cpu1.
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");
test.describe.configure({ mode: "serial" });

const BASE = TRIAL_ETAZHI_BASE;
const ENV = { TRIAL_OWN_KEY: TRIAL_ETAZHI_OWN_KEY } as unknown as NodeJS.ProcessEnv;
const METKA = `e2e-m9b-${Date.now().toString(36)}-${Math.floor(Math.random() * 1e6).toString(36)}`;
const WIDTHS = [{ w: 375, h: 667 }, { w: 768, h: 1024 }, { w: 1600, h: 900 }, { w: 1920, h: 1080 }] as const;

type Who = "admin" | "accountant" | "agent" | "stopped";
const token: Partial<Record<Who, string>> = {};
const partnerIds: string[] = [];
let pg: ReturnType<typeof postgres>;

const phone = () => `7900${String(Math.floor(Math.random() * 1e7)).padStart(7, "0")}`;

test.beforeAll(async () => {
  pg = postgres(TRIAL_DB!, { max: 2, onnotice: () => undefined });
  const mk = async (who: Who, partnerId: string, role: "admin" | "accountant" | "agent") => {
    const [st] = await pg`insert into partner_staff (partner_id, phone, role) values (${partnerId}, ${phone()}, ${role}) returning id`;
    const t = signLkToken(Number(st!.id), Date.now(), ENV);
    expect(t, "подпись входа: на сервере есть ключ владельца").toBeTruthy();
    token[who] = t!;
  };
  const main = `${METKA}-a`;
  const stop = `${METKA}-s`;
  partnerIds.push(main, stop);
  await pg`insert into partners (id, name, mode) values (${main}, ${"Проверка M9b " + METKA}, 'test')`;
  await pg`insert into partners (id, name, mode, stopped) values (${stop}, ${"Проверка M9b остановлен " + METKA}, 'test', true)`;
  await mk("admin", main, "admin");
  await mk("accountant", main, "accountant");
  await mk("agent", main, "agent");
  await mk("stopped", stop, "admin");
});

test.afterAll(async () => {
  try {
    for (const id of partnerIds) {
      await pg`delete from partner_keys where partner_id = ${id}`.catch(() => undefined);
      await pg`delete from partner_staff where partner_id = ${id}`.catch(() => undefined);
      await pg`delete from partners where id = ${id}`.catch(() => undefined);
    }
  } finally {
    await pg?.end();
  }
});

async function voiti(page: Page, who: Who | null) {
  await page.context().clearCookies();
  if (who) await page.context().addCookies([{ name: LK_COOKIE, value: token[who]!, url: BASE }]);
}
const otkryt = async (page: Page, who: Who | null) => {
  await voiti(page, who);
  await page.goto(`${BASE}/lk/klyuchi`, { waitUntil: "load" });
};
const pathOf = (page: Page) => new URL(page.url()).pathname;
const zagolovok = (page: Page) => page.getByRole("heading", { level: 1, name: "Подключение сайта" });

test.describe("M9b lk-spisok · права: кто видит «Подключение сайта»", () => {
  test("администратор видит страницу и оба блока", async ({ page }) => {
    await otkryt(page, "admin");
    expect(pathOf(page)).toBe("/lk/klyuchi");
    await expect(zagolovok(page)).toBeVisible();
    await expect(page.getByRole("region", { name: "Ключи для сайта" })).toBeVisible();
    await expect(page.getByRole("region", { name: "Сообщения о готовности" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Создать ключ" })).toBeEnabled();
  });

  test("бухгалтер, агент, остановленная компания и гость страницу не видят — уводит на свой «дом»", async ({ context }) => {
    // у каждого входа — своя вкладка: переход на «дом» идёт ещё и со стороны страницы, и следующий goto в той же вкладке обрывал его (net::ERR_ABORTED)
    const kuda = async (who: Who | null) => {
      const page = await context.newPage();
      await otkryt(page, who);
      const itog = { path: pathOf(page), zagolovok: await zagolovok(page).count() };
      await page.close();
      return itog;
    };
    expect(await kuda("accountant"), "бухгалтер → «Лимит»").toEqual({ path: "/lk/limit", zagolovok: 0 });
    expect(await kuda("agent"), "агент без /try → «Задания»").toEqual({ path: "/lk/zadaniya", zagolovok: 0 });
    expect(await kuda("stopped"), "остановленная компания → только чтение, «Задания»").toEqual({ path: "/lk/zadaniya", zagolovok: 0 });
    expect(await kuda(null), "без входа → вход").toEqual({ path: "/lk/vhod", zagolovok: 0 });
  });

  test("то же на сервере: список ключей отдаётся только администратору", async ({ request }) => {
    const get = (who: Who | null) => request.get(`${BASE}/api/lk/keys`, { headers: who ? { cookie: `${LK_COOKIE}=${token[who]}` } : {} });
    expect((await get("admin")).status()).toBe(200);
    expect((await get("accountant")).status()).toBe(403);
    expect((await get("agent")).status()).toBe(403);
    expect((await get(null)).status()).toBe(401);
  });
});

test.describe("M9b lk-spisok · действия: создать ключ, увидеть один раз, отозвать", () => {
  test("создать → «Ключ создан» показывает ключ один раз → в списке «Действует» → отозвать → «Отозван»", async ({ page }) => {
    await otkryt(page, "admin");
    const kluchi = page.getByRole("region", { name: "Ключи для сайта" });
    await expect(kluchi.getByText("Ключей пока нет")).toBeVisible();
    await expect(kluchi.getByText(/Действующих ключей: 0 из \d+/)).toBeVisible();

    await kluchi.getByRole("button", { name: "Создать ключ" }).click();
    const novyj = page.getByRole("dialog", { name: "Новый ключ" });
    await expect(novyj).toBeVisible();
    await novyj.getByLabel("Название").fill("Сайт e2e");
    await novyj.getByRole("button", { name: "Создать ключ" }).click();

    const pokaz = page.getByRole("dialog", { name: "Ключ создан" });
    await expect(pokaz).toBeVisible();
    await expect(pokaz.getByText("Ключ показывается один раз.")).toBeVisible();
    const znachenie = (await pokaz.getByLabel("Ключ", { exact: true }).innerText()).trim();
    expect(znachenie.length, "ключ показан целиком, не пустая строка").toBeGreaterThanOrEqual(20);
    await pokaz.getByRole("button", { name: "Готово" }).click();
    await expect(pokaz).toHaveCount(0);

    // после закрытия ключа нигде нет: ни в списке, ни после перезагрузки
    await expect(kluchi.getByText("Сайт e2e", { exact: true })).toBeVisible();
    await expect(kluchi.getByText("Действует", { exact: true })).toBeVisible();
    await expect(kluchi.getByText(/Действующих ключей: 1 из \d+/)).toBeVisible();
    await page.reload({ waitUntil: "load" });
    await expect(kluchi.getByText("Сайт e2e", { exact: true })).toBeVisible();   // список догрузился — и только теперь смотрим, что самого ключа на странице нет
    await expect(page.getByText(znachenie, { exact: false })).toHaveCount(0);

    await kluchi.getByRole("button", { name: "Отозвать ключ Сайт e2e" }).click();
    const otzyv = page.getByRole("dialog", { name: "Отозвать ключ" });
    await expect(otzyv.getByText("С этой минуты сайт с этим ключом не сможет отправлять планировки.")).toBeVisible();
    await otzyv.getByRole("button", { name: "Отмена" }).click();
    await expect(kluchi.getByText("Действует", { exact: true })).toBeVisible();   // «Отмена» ничего не отзывает
    await kluchi.getByRole("button", { name: "Отозвать ключ Сайт e2e" }).click();
    await page.getByRole("dialog", { name: "Отозвать ключ" }).getByRole("button", { name: "Отозвать ключ" }).click();
    await expect(kluchi.getByText("Отозван", { exact: true })).toBeVisible();
    await expect(kluchi.getByText(/Действующих ключей: 0 из \d+/)).toBeVisible();
    await expect(kluchi.getByText("Действующих ключей нет — сайт не сможет отправлять планировки.")).toBeVisible();
    await expect(kluchi.getByRole("button", { name: /Отозвать ключ Сайт e2e/ })).toHaveCount(0);   // у отозванного кнопки «Отозвать» нет
  });

  test("адрес для сообщений: не-https не сохраняется, подсказка под полем", async ({ page }) => {
    await otkryt(page, "admin");
    const pole = page.getByLabel("Адрес для сообщений");
    await pole.fill("http://example.com/remlab");
    await expect(page.getByText("Нужен адрес с https://, без пробелов.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Сохранить и выдать пароль" })).toBeDisabled();
  });
});

test.describe("M9b lk-spisok · ширины 375 / 768 / 1600 / 1920: без горизонтальной прокрутки, кадр на каждую", () => {
  for (const { w, h } of WIDTHS) {
    test(`ширина ${w}`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width: w, height: h });
      await otkryt(page, "admin");
      await expect(zagolovok(page)).toBeVisible();
      await expect(page.getByRole("button", { name: "Создать ключ" })).toBeVisible();
      const m = await page.evaluate(() => ({ doc: document.documentElement.scrollWidth - document.documentElement.clientWidth, body: document.body.scrollWidth - document.documentElement.clientWidth }));
      expect(m.doc, `страница шире окна на ${m.doc} px`).toBeLessThanOrEqual(0);
      expect(m.body, `тело страницы шире окна на ${m.body} px`).toBeLessThanOrEqual(0);
      const dir = process.env.M9B_KADRY ? path.resolve(process.env.M9B_KADRY) : testInfo.outputDir;
      mkdirSync(dir, { recursive: true });
      const file = path.join(dir, `lk-spisok-${w}.png`);
      await page.screenshot({ path: file, fullPage: true });
      await testInfo.attach(`lk-spisok-${w}`, { path: file, contentType: "image/png" });
    });
  }
});

test.describe("M9b lk-spisok · доступность", () => {
  test("у каждой кнопки, ссылки и поля есть подпись", async ({ page }) => {
    await otkryt(page, "admin");
    const bezImeni = await page.evaluate(() => {
      const nm = (el: Element): string => {
        const h = el as HTMLElement & { labels?: NodeListOf<HTMLLabelElement> };
        const aria = h.getAttribute("aria-label")?.trim();
        if (aria) return aria;
        const by = h.getAttribute("aria-labelledby");
        if (by) return by.split(/\s+/).map((id) => document.getElementById(id)?.textContent ?? "").join(" ").trim();
        if (h.labels && h.labels.length) return Array.from(h.labels).map((l) => l.textContent ?? "").join(" ").trim();
        return (h.textContent ?? "").trim();
      };
      const vidno = (el: Element) => { const r = (el as HTMLElement).getBoundingClientRect(); return r.width > 0 && r.height > 0; };
      return Array.from(document.querySelectorAll("button, a[href], input:not([type=hidden]), select, textarea")).filter(vidno).filter((el) => !nm(el)).map((el) => el.outerHTML.slice(0, 120));
    });
    expect(bezImeni, "элементы без подписи").toEqual([]);
  });

  test("клавишей Tab доходим до «Создать ключ»: фокус виден; Enter открывает окно, фокус внутри; Esc закрывает и возвращает фокус", async ({ page }) => {
    await otkryt(page, "admin");
    await page.locator("body").click({ position: { x: 1, y: 1 } });
    let dosh = false;
    for (let i = 0; i < 60 && !dosh; i++) {
      await page.keyboard.press("Tab");
      dosh = await page.evaluate(() => (document.activeElement?.textContent ?? "").trim() === "Создать ключ" && document.activeElement?.closest("section") !== null);
    }
    expect(dosh, "до «Создать ключ» дошли за 60 нажатий Tab").toBe(true);
    // Кольцо фокуса = РАЗНИЦА стиля самой кнопки и трёх её родителей в фокусе и без него: у кнопки тень покоя есть всегда, поэтому одного «есть тень» мало (замечание приёмки Z3272).
    const knopka = await page.evaluateHandle(() => document.activeElement as HTMLElement);
    const stil = () => knopka.evaluate((el: HTMLElement) => {
      const out: string[] = [];
      for (let n: HTMLElement | null = el, i = 0; n && i < 4; n = n.parentElement, i++) {
        const s = getComputedStyle(n);
        out.push([s.outlineStyle, s.outlineWidth, s.outlineColor, s.outlineOffset, s.boxShadow].join("|"));
      }
      return JSON.stringify(out);
    });
    // контур самой кнопки — по дизайн-системе (класс focus-visible:outline-2, 2 px); стандартное кольцо браузера (1 px, auto) — это уже не наш контур
    const kontur = await knopka.evaluate((el: HTMLElement) => { const c = getComputedStyle(el); return { vid: c.outlineStyle, tolshina: parseFloat(c.outlineWidth) }; });
    expect(kontur.vid !== "none" && kontur.tolshina >= 2, `контур фокуса кнопки — outline от 2 px (focus-visible:outline-2), сейчас: ${kontur.vid} ${kontur.tolshina} px`).toBe(true);
    const vFokuse = await stil();
    await knopka.evaluate((el: HTMLElement) => el.blur());
    await expect.poll(async () => (await stil()) !== vFokuse, { timeout: 2000, message: "после ухода фокуса стиль кнопки «Создать ключ» и трёх родителей (outline, тень) не изменился — кольца фокуса нет" }).toBe(true);
    await knopka.evaluate((el: HTMLElement) => el.focus());
    await expect(page.getByRole("button", { name: "Создать ключ" }).first()).toBeFocused();

    await page.keyboard.press("Enter");
    const okno = page.getByRole("dialog", { name: "Новый ключ" });
    await expect(okno).toBeVisible();
    await expect.poll(() => page.evaluate(() => document.activeElement?.closest("[role=dialog]") !== null), { message: "фокус ушёл в окно" }).toBe(true);
    for (let i = 0; i < 12; i++) {   // Tab не выводит из окна (фокус по кругу внутри)
      await page.keyboard.press("Tab");
      expect(await page.evaluate(() => document.activeElement?.closest("[role=dialog]") !== null), `Tab ${i + 1}: фокус остался в окне`).toBe(true);
    }
    await page.keyboard.press("Escape");
    await expect(okno).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Создать ключ" }).first()).toBeFocused();
  });
});

// ── Состояния макета m9b, которых в коде ещё нет ─────────────────────────────────────────────────────────────────────────────────────────────
// Макет m9b (maket-vse/sverka-en-dannye/izvlecheno.json, ключ m9b) рисует «Сайты для окна»: таблицу «Сайт · Охват · Окно · Статус» (3 сайта, «Работает» / «Не открывалось»),
// пустое состояние «Сайтов пока нет», ошибку «Список не загрузился» с «Обновить» и «Написать в чат». В коде main этого нет: нет `lib/lk/sites.ts`, нет `/api/lk/sites`,
// в `components/lk/KeysView.tsx` нет строки «Сайты для окна» (git grep). Данные таблицы («mebel-yug.ru», «412 за месяц») в макете помечены «данные условные» —
// получить такое состояние на тестовой базе можно только выдуманными данными или чужим кодом экрана, то и другое запрещено задачей. Когда экран будет, убрать fixme и писать проверки.
test.describe("M9b lk-spisok · состояния «Сайты для окна» (нет в коде)", () => {
  test.fixme("lk-spisok: таблица «Сайты для окна» — 3 сайта, колонки Сайт / Охват / Окно / Статус, «Работает» и «Не открывалось» — ПРИЧИНА: в main нет списка сайтов (нет lib/lk/sites.ts, /api/lk/sites)", async () => undefined);
  test.fixme("lk-spisok: права — администратор видит таблицу, но сайты меняет только администратор RemLab («Сайты меняет администратор RemLab», «Написать в чат») — ПРИЧИНА: нет экрана", async () => undefined);
  test.fixme("lk-pusto: «Сайтов пока нет», «Окно пока нигде не откроется» и «Написать в чат» — ПРИЧИНА: нет экрана и пустого состояния списка сайтов", async () => undefined);
  test.fixme("lk-oshibka: «Список не загрузился», «Окно на сайтах работает как раньше», «Обновить» повторяет запрос — ПРИЧИНА: нет запроса списка сайтов, нечего ломать", async () => undefined);
});
