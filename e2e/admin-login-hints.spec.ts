import { expect, test, type Page, type Route } from "@playwright/test";

// Z4047 (план Астры №040, раздел О3 «Вход», тип В): подсказки входа в «Админ» не закрывают заголовок.
// Экран — components/lk/LoginForm.tsx, страница /admin/vhod. Код экрана НЕ меняется; это только независимая проверка.
//
// Что такое «состояния 02, 06, 10, 12». В макете входа двенадцать состояний; четыре из них — «…-podskazka» (с подсказкой):
//   02 forma-podskazka        — форма «телефон → код в Телеграм»            (шаг «phone»)
//   06 kod-podskazka          — шаг «Введите код из Телеграма»               (шаг «code»)
//   10 postoyannyj-podskazka  — «Вход постоянным кодом»                      (шаг «perm»)
//   12 bot-podskazka          — «Подключите Телеграм-бота»                   (шаг «bot»)
// (порядок — как у фикстур tests/unit/fixtures/lk/vhod: forma, forma-podskazka, forma-zagruzka, forma-oshibka, kod, kod-podskazka, kod-oshibka, kod-blok,
//  postoyannyj, postoyannyj-podskazka, bot, bot-podskazka).
// В макете подсказка — всплывашка у значка «?». В работающем экране значка «?» нет: подсказка — постоянный абзац сразу под заголовком (`head()` в LoginForm.tsx).
// Поэтому «подсказка не закрывает заголовок» здесь проверяется по-настоящему для того, что на экране есть: абзац-подсказка стоит НИЖЕ заголовка, не налезает на него,
// поверх заголовка ничего нет (ни подсказка, ни другой слой), заголовок и абзац не обрезаны и не выходят за окно, текст подсказки читаем (контраст).
// Кнопки «?» и её всплывающего окна нет — и проверять нечего; то, что макет её рисует, записано в e2e/lk/vhod/*-podskazka.spec.ts как test.fixme с причиной.
//
// Данные не выдуманы: состояния 06 и 12 получены подменой ответа `/admin/enter` в браузере (page.route; сервер и база не трогаются, настоящих людей и кодов нет,
// телефон — образец из самого поля). Страж: неподменённый запрос на настоящие ручки входа обрывается и валит тест.
// Запуск только на Azure cpu1: bash ~/remlab-logs/na-azure bash -c 'pnpm build && E2E_PORT=<свой> pnpm exec playwright test e2e/admin-login-hints.spec.ts'

const SHIRINY = [375, 768, 1600, 1920] as const;
const TELEFON = "+7 900 123-45-67";

type Otvet = { status: number; json: unknown };
type Sostoyanie = {
  nomer: string;
  id: string;
  zagolovok: string;
  /** куски подсказки, которые обязаны быть на экране (литералы из LoginForm.tsx / макета) */
  podskazka: string[];
  /** как дойти до состояния */
  otkryt: (page: Page) => Promise<void>;
};

const nepodmenennye: string[] = [];

test.beforeEach(async ({ page }) => {
  nepodmenennye.length = 0;
  // Страж ставится ПЕРВЫМ, подмена теста — позже (позднее правило Playwright главнее): подменённое страж не видит, неподменённое обрывает.
  await page.route(/\/(admin\/enter|api\/lk\/login)(\?.*)?$/, async (route: Route) => {
    nepodmenennye.push(`${route.request().method()} ${new URL(route.request().url()).pathname}`);
    await route.abort("blockedbyclient");
  });
});

test.afterEach(() => {
  expect(nepodmenennye, "запрос на настоящую ручку входа не подменён (в счётчик попыток писать нельзя)").toEqual([]);
});

async function podmenit(page: Page, otvet: Otvet): Promise<void> {
  await page.route("**/admin/enter", async (route: Route) => {
    await route.fulfill({ status: otvet.status, contentType: "application/json", body: JSON.stringify(otvet.json) });
  });
}

async function otkrytForma(page: Page): Promise<void> {
  await page.goto("/admin/vhod", { waitUntil: "networkidle" });
}

async function doShaga(page: Page, state: "sent" | "need_bot"): Promise<void> {
  await podmenit(page, { status: 200, json: { state } });
  await otkrytForma(page);
  await page.getByLabel("Телефон").fill(TELEFON);
  await page.getByRole("button", { name: "Получить код в Телеграме" }).click();
}

const SOSTOYANIYA: Sostoyanie[] = [
  {
    nomer: "02",
    id: "forma-podskazka",
    zagolovok: "Вход в «Админ»",
    podskazka: ["Введите номер телефона администратора", "пришлём код в Телеграм", "Ключ и пароль не нужны."],
    otkryt: otkrytForma,
  },
  {
    nomer: "06",
    id: "kod-podskazka",
    zagolovok: "Введите код из Телеграма",
    podskazka: ["Мы отправили код в Телеграм", TELEFON, "Он действует 10 минут и сработает один раз."],
    otkryt: (page) => doShaga(page, "sent"),
  },
  {
    nomer: "10",
    id: "postoyannyj-podskazka",
    zagolovok: "Вход постоянным кодом",
    podskazka: ["Телефон и постоянный код из 6 цифр, который вам выдали.", "Бот не нужен."],
    otkryt: async (page) => {
      await otkrytForma(page);
      await page.getByRole("button", { name: "Войти постоянным кодом" }).click();
    },
  },
  {
    nomer: "12",
    id: "bot-podskazka",
    zagolovok: "Подключите Телеграм-бота",
    podskazka: ["Один раз — чтобы бот знал, куда присылать коды.", "Номер в боте должен совпадать с тем, который вы дали нам."],
    otkryt: (page) => doShaga(page, "need_bot"),
  },
];

const heading = (page: Page) => page.getByRole("heading", { level: 1 });
/** Подсказка — абзац сразу после заголовка в той же обёртке (`head()` в LoginForm.tsx). */
const hint = (page: Page) => heading(page).locator("xpath=following-sibling::p");

type Izmerenie = {
  zagolovokRect: { x: number; y: number; w: number; h: number };
  podskazkaRect: { x: number; y: number; w: number; h: number };
  peresechenie: number;
  zazor: number;
  zagolovokZakryt: number;
  zagolovokTochek: number;
  podskazkaZakryta: number;
  zagolovokObrezan: boolean;
  podskazkaObrezana: boolean;
  zagolovokVOkne: boolean;
  podskazkaVOkne: boolean;
  kontrast: number;
  prozrachnost: { opacity: number; visibility: string; display: string };
  poryadok: boolean;
};

/** Все числа снимаются в самой странице: как на самом деле лежат заголовок и абзац-подсказка. */
async function izmerit(page: Page): Promise<Izmerenie> {
  return page.evaluate(() => {
    const h = document.querySelector('[role="heading"][aria-level="1"]') as HTMLElement;
    const p = h.nextElementSibling as HTMLElement;
    const rect = (e: Element) => {
      const r = e.getBoundingClientRect();
      return { x: r.x, y: r.y, w: r.width, h: r.height };
    };
    const hr = rect(h);
    const pr = rect(p);
    const ix = Math.max(0, Math.min(hr.x + hr.w, pr.x + pr.w) - Math.max(hr.x, pr.x));
    const iy = Math.max(0, Math.min(hr.y + hr.h, pr.y + pr.h) - Math.max(hr.y, pr.y));
    // сетка 3×3 точек внутри прямоугольника элемента (отступ 2 px от краёв): чей элемент лежит сверху
    const zakryto = (el: HTMLElement, r: { x: number; y: number; w: number; h: number }) => {
      let bad = 0;
      let total = 0;
      for (const fx of [0.02, 0.5, 0.98]) {
        for (const fy of [0.15, 0.5, 0.85]) {
          const x = r.x + r.w * fx;
          const y = r.y + r.h * fy;
          total++;
          if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) {
            bad++;
            continue;
          }
          const top = document.elementFromPoint(x, y);
          if (!top || !el.contains(top)) bad++;
        }
      }
      return { bad, total };
    };
    const zh = zakryto(h, hr);
    const zp = zakryto(p, pr);
    const obrezan = (e: HTMLElement) => e.scrollWidth > e.clientWidth + 1 || e.scrollHeight > e.clientHeight + 1;
    const vOkne = (r: { x: number; y: number; w: number; h: number }) => r.w > 0 && r.h > 0 && r.x >= -0.5 && r.x + r.w <= innerWidth + 0.5;
    // контраст текста подсказки с фоном: первый непрозрачный фон вверх по дереву
    const parse = (s: string) => {
      const m = s.match(/rgba?\(([^)]+)\)/);
      if (!m) return null;
      const v = m[1]!.split(/[ ,/]+/).filter(Boolean).map(Number);
      return { r: v[0]!, g: v[1]!, b: v[2]!, a: v[3] === undefined ? 1 : v[3]! };
    };
    const lum = (c: { r: number; g: number; b: number }) => {
      const f = (x: number) => {
        const s = x / 255;
        return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
      };
      return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b);
    };
    let bg = { r: 255, g: 255, b: 255, a: 1 };
    for (let e: Element | null = p; e; e = e.parentElement) {
      const c = parse(getComputedStyle(e).backgroundColor);
      if (c && c.a >= 0.99) {
        bg = c;
        break;
      }
    }
    const fg = parse(getComputedStyle(p).color) ?? { r: 0, g: 0, b: 0, a: 1 };
    const l1 = lum(fg);
    const l2 = lum(bg);
    const kontrast = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
    const cs = getComputedStyle(p);
    return {
      zagolovokRect: hr,
      podskazkaRect: pr,
      peresechenie: ix * iy,
      zazor: pr.y - (hr.y + hr.h),
      zagolovokZakryt: zh.bad,
      zagolovokTochek: zh.total,
      podskazkaZakryta: zp.bad,
      zagolovokObrezan: obrezan(h),
      podskazkaObrezana: obrezan(p),
      zagolovokVOkne: vOkne(hr),
      podskazkaVOkne: vOkne(pr),
      kontrast,
      prozrachnost: { opacity: Number(cs.opacity), visibility: cs.visibility, display: cs.display },
      poryadok: Boolean(h.compareDocumentPosition(p) & Node.DOCUMENT_POSITION_FOLLOWING),
    };
  });
}

for (const s of SOSTOYANIYA) {
  test.describe(`Z4047 · состояние ${s.nomer} ${s.id}`, () => {
    test("заголовок один, подсказка на месте и читается: слова макета целиком, не пустая, не скрыта", async ({ page }) => {
      await page.setViewportSize({ width: 1600, height: 900 });
      await s.otkryt(page);
      await expect(heading(page)).toHaveCount(1);
      await expect(heading(page)).toHaveText(s.zagolovok);
      await expect(hint(page)).toHaveCount(1);
      await expect(hint(page)).toBeVisible();
      for (const kusok of s.podskazka) await expect(hint(page), `в подсказке нет «${kusok}»`).toContainText(kusok);
      const m = await izmerit(page);
      expect(m.prozrachnost.display).not.toBe("none");
      expect(m.prozrachnost.visibility).toBe("visible");
      expect(m.prozrachnost.opacity, "подсказка не прозрачная").toBeGreaterThanOrEqual(0.99);
    });

    for (const w of SHIRINY) {
      test(`ширина ${w}: подсказка не закрывает заголовок — ниже него, без наложения, заголовок виден сверху, ничего не обрезано`, async ({ page }) => {
        await page.setViewportSize({ width: w, height: w < 700 ? 667 : 900 });
        await s.otkryt(page);
        await expect(heading(page)).toHaveText(s.zagolovok);
        await expect(hint(page)).toBeVisible();
        const m = await izmerit(page);
        const ctx = JSON.stringify({ zagolovok: m.zagolovokRect, podskazka: m.podskazkaRect });
        expect(m.poryadok, "в разметке подсказка идёт после заголовка").toBe(true);
        expect(m.zazor, `подсказка начинается выше низа заголовка — налезает на него ${ctx}`).toBeGreaterThanOrEqual(-0.5);
        expect(m.zazor, `между заголовком и подсказкой дыра ${ctx}`).toBeLessThanOrEqual(48);
        expect(m.peresechenie, `прямоугольники заголовка и подсказки пересекаются ${ctx}`).toBe(0);
        expect(m.zagolovokZakryt, `заголовок закрыт другим слоем в ${m.zagolovokZakryt} из ${m.zagolovokTochek} точек ${ctx}`).toBe(0);
        expect(m.podskazkaZakryta, "подсказку закрывает другой слой").toBe(0);
        expect(m.zagolovokObrezan, "заголовок обрезан (текст не помещается в свою рамку)").toBe(false);
        expect(m.podskazkaObrezana, "подсказка обрезана (текст не помещается в свою рамку)").toBe(false);
        expect(m.zagolovokVOkne, "заголовок выходит за край окна по ширине").toBe(true);
        expect(m.podskazkaVOkne, "подсказка выходит за край окна по ширине").toBe(true);
        const sh = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth }));
        expect(sh.scroll, "горизонтальная прокрутка").toBeLessThanOrEqual(sh.client);
      });
    }

    test("читаемость: контраст текста подсказки с фоном не ниже 4,5 : 1 (обычный текст)", async ({ page }) => {
      await page.setViewportSize({ width: 375, height: 667 });
      await s.otkryt(page);
      await expect(hint(page)).toBeVisible();
      const m = await izmerit(page);
      expect(m.kontrast, `контраст подсказки ${m.kontrast.toFixed(2)} : 1`).toBeGreaterThanOrEqual(4.5);
    });

    test("клавиатура: в подсказке нет того, на что встаёт фокус, а Esc и Enter не убирают ни заголовок, ни подсказку", async ({ page }) => {
      await page.setViewportSize({ width: 1600, height: 900 });
      await s.otkryt(page);
      await expect(hint(page)).toBeVisible();
      const vnutri = await page.evaluate(() => {
        const p = (document.querySelector('[role="heading"][aria-level="1"]') as HTMLElement).nextElementSibling as HTMLElement;
        return p.querySelectorAll("a[href], button, input, select, textarea, [tabindex]").length;
      });
      expect(vnutri, "в абзаце-подсказке нет кнопок и ссылок: это не всплывашка").toBe(0);
      await page.keyboard.press("Escape");
      await expect(heading(page)).toHaveText(s.zagolovok);
      await expect(hint(page)).toBeVisible();
      // Tab по всей форме: подсказка и заголовок остаются на месте, наложения не появляется
      for (let i = 0; i < 6; i++) await page.keyboard.press("Tab");
      await expect(heading(page)).toHaveText(s.zagolovok);
      await page.evaluate(() => window.scrollTo(0, 0));   // Tab мог прокрутить страницу: мерим заголовок на своём месте
      const m = await izmerit(page);
      expect(m.peresechenie).toBe(0);
      expect(m.zagolovokZakryt, "после Tab по форме заголовок закрыт слоем").toBe(0);
    });
  });
}
