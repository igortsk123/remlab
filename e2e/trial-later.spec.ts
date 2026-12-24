import { test, expect, type Page } from "@playwright/test";
import postgres from "postgres";
import { buyerLaterView } from "../contracts/partner-api";
import { TRIAL_LANGS } from "../lib/trial/i18n";
import { TRIAL_BASE, TRIAL_DB } from "./trial-env";

// Страница покупателя «3D-тур сейчас недоступен» (/try/later?p=<id партнёра>, шаг 7 ЛК, кадр 4в, указания d1 `z120-try-limit-ukazaniya.md`):
// её адрес партнёр получает в ответе 402 limit_exhausted (поле buyerUrl) и ведёт туда покупателя, когда у сайта кончился запас.
// Проверяем живую страницу в браузере. Слова — из `buyerLaterView` (contracts/partner-api.ts, один источник со строкой на экране «Лимит»);
// дословный текст d1 сверяет ещё и юнит-тест tests/unit/trial-paused.test.ts.
// Без базы (основной сервер e2e) имя партнёра не найти — вид «без имени»; с именем — на сервере пробы с тестовой базой (TEST_DATABASE_URL, как CI).
// Закрыта от поиска, без referrer; ни слова про лимит, пакет, оплату, ошибку и коды; кнопка «Вернуться на сайт» — одна, и только когда
// покупатель пришёл по ссылке с другой страницы (есть запись «назад» и referrer), и ведёт назад. Кнопки «Повторить» нет.
// «load», а не «networkidle»: под нагрузкой машины networkidle ронял браузер (опыт рабочего 6 на снимках).

const FORBIDDEN = [/пакет/i, /лимит/i, /исчерпан/i, /оплат/i, /ошибк/i, /партн[её]р/i, /квот/i, /ключ/i, /повтор/i, /\b4(02|29)\b/,
  /limit/i, /exhaust/i, /package/i, /payment/i, /error/i, /partner/i, /quota/i, /retry/i, /\bkey\b/i, /\bapi\b/i];

const NOTICE = "section[aria-labelledby=paused-title]";

// Ссылка на странице-источнике, нажатая в той же вкладке: как покупатель уходит с сайта партнёра к нам.
// page.goto так не годится — он не даёт referrer (как адрес, набранный руками), и кнопки не будет.
async function clickThrough(page: Page, href: string) {
  const target = new URL(href, page.url()).pathname;
  await Promise.all([
    page.waitForURL((u) => u.pathname === target, { waitUntil: "load" }),
    page.evaluate((h) => {
      const a = Object.assign(document.createElement("a"), { href: h, textContent: "3D" });
      document.body.appendChild(a);
      a.click();
    }, href),
  ]);
}

const fromSite = async (page: Page, base: string, lang: string, query = "") => {
  await page.goto(`${base}/privacy?lang=${lang}`, { waitUntil: "load" });
  await clickThrough(page, `${base}/try/later?lang=${lang}${query}`);
};

// Кнопку рисует useEffect после гидрации: «кнопки нет» проверяем, только когда React привязался к разметке (ключ __reactFiber… на узле), и ещё кадр.
async function afterHydration(page: Page) {
  await page.waitForFunction((sel) => {
    const s = document.querySelector(sel);
    return !!s && Object.keys(s).some((k) => k.startsWith("__reactFiber"));
  }, NOTICE);
  await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => setTimeout(r, 50))));
}

async function expectView(page: Page, v: { title: string; text: string; tab: string }) {
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(v.title);
  await expect(page.locator(NOTICE).locator("p")).toHaveText(v.text);
  await expect(page).toHaveTitle(v.tab);
}

async function expectNoForbidden(page: Page, lang: string, allow: string[] = []) {
  for (let text of [await page.locator(NOTICE).innerText(), await page.title()]) {
    for (const a of allow) text = text.split(a).join("");
    for (const re of FORBIDDEN) expect(text, `${lang}: «${text}» ~ ${re}`).not.toMatch(re);
  }
}

// Кнопка одна — «вернуться», и ведёт на страницу, откуда пришли.
async function expectBackWorks(page: Page, label: string) {
  await expect(page.getByRole("button")).toHaveCount(1);
  const back = page.getByRole("button", { name: label, exact: true });
  await expect(back).toBeVisible();
  await back.click();
  await expect(page).toHaveURL(/\/privacy\?lang=/);
}

for (const [lang] of TRIAL_LANGS) {
  const noName = buyerLaterView(lang, null);

  test(`${lang}: /try/later — слова d1 «без имени», закрыта от поиска, без referrer`, async ({ page }) => {
    const res = await page.goto(`/try/later?lang=${lang}`, { waitUntil: "load" });
    expect(res?.status()).toBe(200);
    await expectView(page, noName);
    await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/);
    await expect(page.locator('meta[name="referrer"]')).toHaveAttribute("content", "no-referrer");
    await expectNoForbidden(page, lang);
  });

  // Чужой, кривой, пустой или повторённый ?p= — не 404, а тот же вид «без имени» (покупателю причина не нужна).
  for (const q of ["&p=nobody-here", "&p=..%2F..%2Fetc", "&p=", "&p=Bad_ID!", "&p=aa&p=bb"]) {
    test(`${lang}: /try/later?…${q} — 200 и вид «без имени»`, async ({ page }) => {
      const res = await page.goto(`/try/later?lang=${lang}${q}`, { waitUntil: "load" });
      expect(res?.status()).toBe(200);
      await expectView(page, noName);
    });
  }

  // «Напрямую» = новая вкладка по ссылке сайта (target=_blank, rel=noopener): в ней история из одной записи и нет referrer.
  test(`${lang}: открыли в новой вкладке — кнопки «${noName.back}» нет (назад некуда), страница не пустая`, async ({ page }) => {
    await page.goto(`/privacy?lang=${lang}`, { waitUntil: "load" });
    const [tab] = await Promise.all([
      page.context().waitForEvent("page"),
      page.evaluate((href) => {
        const a = Object.assign(document.createElement("a"), { href, target: "_blank", rel: "noopener" });
        document.body.appendChild(a);
        a.click();
      }, `/try/later?lang=${lang}`),
    ]);
    await tab.waitForLoadState("load");
    expect(await tab.evaluate(() => window.history.length)).toBe(1);
    await expectView(tab, noName);
    await afterHydration(tab);
    await expect(tab.getByRole("button")).toHaveCount(0);
  });

  // Адрес набран руками в той же вкладке после другой страницы (случай рабочего 6 в Chrome 158: «Новая вкладка» → адрес):
  // запись «назад» есть, referrer пуст — кнопка вела бы не на сайт партнёра, её нет (696a3c770).
  test(`${lang}: адрес набран руками после другой страницы — кнопки «${noName.back}» нет`, async ({ page }) => {
    await page.goto(`/privacy?lang=${lang}`, { waitUntil: "load" });
    await page.goto(`/try/later?lang=${lang}`, { waitUntil: "load" });
    expect(await page.evaluate(() => [window.history.length > 1, document.referrer])).toEqual([true, ""]);
    await expectView(page, noName);
    await afterHydration(page);
    await expect(page.getByRole("button")).toHaveCount(0);
  });

  test(`${lang}: пришли по ссылке с сайта — одна кнопка «${noName.back}», возвращает на него`, async ({ page }) => {
    await fromSite(page, "", lang);
    expect(await page.evaluate(() => document.referrer)).toMatch(/\/privacy\?lang=/);
    await expectView(page, noName);
    await expectBackWorks(page, noName.back);
  });
}

test("телефон 375×667: заголовок, текст и кнопка на экране, без прокрутки вбок", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 667 });
  const v = buyerLaterView("ru", null);
  await fromSite(page, "", "ru");
  for (const el of [page.getByRole("heading", { level: 1 }), page.getByText(v.text), page.getByRole("button", { name: v.back, exact: true })]) {
    await expect(el).toBeInViewport();
  }
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(wide).toBeLessThanOrEqual(0);
});

// С именем партнёра: адрес buyerUrl из ответа 402 (`?p=<id>`), имя — из карточки партнёра в базе, без «ООО» и кавычек юрлица.
// Сервер пробы на тестовой базе (как e2e/trial.spec.ts); без TEST_DATABASE_URL — пропуск (в CI база есть).
test.describe("с именем партнёра (тестовая база)", () => {
  test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");
  const tag = `e2e-later-${Date.now().toString(36)}`;
  const live = { id: `${tag}-a`, name: "ООО «Тест-Квартиры»", short: "Тест-Квартиры" };
  const stopped = { id: `${tag}-s`, name: "Дом и Сад", short: "Дом и Сад" };
  let pg: ReturnType<typeof postgres>;

  test.beforeAll(async () => {
    pg = postgres(TRIAL_DB!, { max: 2, onnotice: () => undefined });
    await pg`insert into partners (id, name, mode) values (${live.id}, ${live.name}, 'live')`;
    await pg`insert into partners (id, name, mode, stopped) values (${stopped.id}, ${stopped.name}, 'live', true)`;
  });
  test.afterAll(async () => {
    if (!pg) return;
    await pg`delete from partners where id in (${live.id}, ${stopped.id})`;
    await pg.end();
  });

  test("ru: дословно по d1 — «Сайт «Тест-Квартиры» временно не принимает…», вкладка и кнопка с именем", async ({ page }) => {
    await fromSite(page, TRIAL_BASE, "ru", `&p=${live.id}`);
    await expectView(page, {
      title: "3D-тур сейчас недоступен",
      text: "Сайт «Тест-Квартиры» временно не принимает новые планировки. Попробуйте позже.",
      tab: "3D-тур недоступен — Тест-Квартиры",
    });
    await expectBackWorks(page, "Вернуться на сайт «Тест-Квартиры»");
  });

  for (const [lang] of TRIAL_LANGS) {
    for (const p of [live, stopped]) {
      test(`${lang}: ${p === live ? "работающий" : "остановленный"} партнёр — его имя в тексте, вкладке и кнопке; лишних слов нет`, async ({ page }) => {
        const v = buyerLaterView(lang, p.name);
        expect(v.text).toContain(p.short);
        expect(v.text).not.toContain("ООО");
        await fromSite(page, TRIAL_BASE, lang, `&p=${p.id}`);
        await expectView(page, v);
        await expectNoForbidden(page, lang, [p.short]);
        await expectBackWorks(page, v.back);
      });
    }

    test(`${lang}: на сервере с базой чужой id — вид «без имени», 200`, async ({ page }) => {
      const res = await page.goto(`${TRIAL_BASE}/try/later?lang=${lang}&p=${tag}-none`, { waitUntil: "load" });
      expect(res?.status()).toBe(200);
      await expectView(page, buyerLaterView(lang, null));
    });
  }
});
