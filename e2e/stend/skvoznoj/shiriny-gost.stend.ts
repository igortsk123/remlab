import { readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { test, expect, type Page } from "@playwright/test";
import { obs, snap } from "./lib";

// Z545-s7: постоянный e2e «страницы БЕЗ входа на ширинах» — перенос замеров из `T-20261230-sverka/z545-shiriny-gost.cjs` (Z545-s5).
// Правило владельца 29.12 (TG 293/296, `feedback-shiriny-1600-1920-i-razmer-knopok`): на каждой ширине нет горизонтальной прокрутки страницы, нет обрезки
// (элемент шире своего блока при overflow hidden/clip, текст в одну строку с «…», элемент за правым краем), кнопки одного ряда — одной высоты.
// Только GET, без входа (гость; пропуск стенда — кука `rt_k` из `STEND_KUKA`, она не печатается). Платного нет. Кадры — `snap` (ПК и 375), глазами смотрит человек.
// Страницы: `/try`, `/lk/vhod`, `/partner/api`, заглушка ссылки (`/try/<нет>/tour/`), «Тур не найден» (`/try/<нет>`), тур готового m4 (id из `STEND_M4_ID`
// или из `proba-m4.py` — нет id → шаг пропущен с причиной; id в вывод не идёт).

test.describe.configure({ mode: "serial" });

const SHIRINY: ReadonlyArray<readonly [number, number, string]> = [[1600, 900, "1600"], [1920, 1080, "1920"], [2560, 1440, "2560"], [375, 667, "375"]];
const FAKE = "Zz9Zz9Zz9Zz9Zz9Zz9Zz9Q";
const KUKA = process.env.STEND_KUKA ?? "";

function idM4(): string | null {
  const iz = process.env.STEND_M4_ID;
  if (iz) return iz;
  try {
    const t = readFileSync(join(homedir(), "remlab-logs/T-20261230-z183/proba-m4/proba-m4.py"), "utf8");
    return t.match(/job ([A-Za-z0-9_-]{22})/)?.[1] ?? null;
  } catch {
    return null;
  }
}

type Merka = {
  gor: boolean; sw: number; cw: number;
  obrezka: Array<{ tag: string; cls: string; txt: string; sw?: number; cw?: number; vyshel?: number; mnogotochie?: boolean }>;
  ryady: Array<{ n: number; vysoty: number[]; podpisi: string[]; raznye: boolean }>;
  knopok: number;
};

/** Замер в странице (та же логика, что в z545-shiriny-gost.cjs). Свои исключения: `sr-only` (скрытое поле файла, 1 px) и всё, что лежит внутри блока с собственной прокруткой
 *  (строки кода на /partner/api прокручиваются внутри блока — так задумано, страница не едет). */
function izmerit(): Merka {
  const d = document.documentElement;
  const r: Merka = { gor: d.scrollWidth > d.clientWidth + 1, sw: d.scrollWidth, cw: d.clientWidth, obrezka: [], ryady: [], knopok: 0 };
  const vis = (e: Element) => { const b = e.getBoundingClientRect(); const cs = getComputedStyle(e); return b.width > 0 && b.height > 0 && cs.visibility !== "hidden" && cs.display !== "none"; };
  const vProkrutke = (e: Element) => { for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) if (/(auto|scroll)/.test(getComputedStyle(p).overflowX)) return true; return false; };
  const zapis = (e: Element, extra: object) => ({ tag: e.tagName.toLowerCase(), cls: String(e.className).slice(0, 50), txt: ((e as HTMLElement).innerText || "").replace(/\s+/g, " ").slice(0, 50), ...extra });
  document.querySelectorAll("body *").forEach((e) => {
    if (!vis(e) || e.classList.contains("sr-only") || vProkrutke(e)) return;
    const cs = getComputedStyle(e);
    if (/(hidden|clip)/.test(cs.overflowX) && e.scrollWidth > e.clientWidth + 2 && e.clientWidth > 0) r.obrezka.push(zapis(e, { sw: e.scrollWidth, cw: e.clientWidth }));
    if (cs.textOverflow === "ellipsis" && e.scrollWidth > e.clientWidth + 2) r.obrezka.push(zapis(e, { sw: e.scrollWidth, cw: e.clientWidth, mnogotochie: true }));
    const b = e.getBoundingClientRect();
    if (b.right > d.clientWidth + 2 && cs.position !== "fixed" && b.left < d.clientWidth) r.obrezka.push(zapis(e, { vyshel: Math.round(b.right - d.clientWidth) }));
  });
  r.obrezka = r.obrezka.slice(0, 12);
  const kn = Array.from(document.querySelectorAll("button,a[role=button],a[class*=btn],a[class*=button],input[type=submit]")).filter(vis);
  const ryady = new Map<string, Array<{ h: number; t: string }>>();
  kn.forEach((e) => {
    const b = e.getBoundingClientRect();
    const key = (e.parentElement ? e.parentElement.tagName : "") + "|" + Math.round((b.top + window.scrollY) / 8);
    const arr = ryady.get(key) ?? ryady.set(key, []).get(key)!;
    arr.push({ h: Math.round(b.height), t: ((e as HTMLElement).innerText || (e as HTMLInputElement).value || "").replace(/\s+/g, " ").slice(0, 25) });
  });
  ryady.forEach((arr) => { if (arr.length > 1) r.ryady.push({ n: arr.length, vysoty: arr.map((x) => x.h), podpisi: arr.map((x) => x.t), raznye: new Set(arr.map((x) => x.h)).size > 1 }); });
  r.knopok = kn.length;
  return r;
}

/** Строка нарушений правила 29.12 по замеру; пусто — чисто. */
export function narusheniya(m: Merka): string[] {
  const v: string[] = [];
  if (m.gor) v.push(`горизонтальная прокрутка страницы (${m.sw} > ${m.cw})`);
  for (const o of m.obrezka) v.push(`обрезка/выход за край: <${o.tag}> «${o.txt}»${o.vyshel ? ` вышел на ${o.vyshel} px` : ""}${o.mnogotochie ? " (многоточие)" : ""}`);
  for (const r of m.ryady) if (r.raznye) v.push(`кнопки одного ряда разной высоты: ${r.vysoty.join("/")} (${r.podpisi.join(" | ")})`);
  return v;
}

async function zamer(page: Page, adres: string, zhdat: number): Promise<{ status: number | null; m: Merka }> {
  const resp = await page.goto(adres, { waitUntil: "domcontentloaded", timeout: 30_000 });
  await page.waitForTimeout(zhdat);
  return { status: resp ? resp.status() : null, m: await page.evaluate(izmerit) };
}

const STRANICY: ReadonlyArray<{ id: string; adres: () => string | null; zhdat: number; prichina?: string }> = [
  { id: "try", adres: () => "/try?lang=ru", zhdat: 2500 },
  { id: "lk-vhod", adres: () => "/lk/vhod", zhdat: 2500 },
  { id: "partner-api", adres: () => "/partner/api", zhdat: 2500 },
  { id: "ssylka-ne-dejstvuet", adres: () => `/try/${FAKE}/tour/?lang=ru`, zhdat: 2500 },
  { id: "tur-ne-najden", adres: () => `/try/${FAKE}?lang=ru`, zhdat: 2500 },
  { id: "tur-m4", adres: () => { const id = idM4(); return id ? `/try/${id}/tour/?lang=ru&live=force` : null; }, zhdat: 12_000, prichina: "нет id готового тура m4 (STEND_M4_ID или proba-m4.py)" },
];

test.skip(() => !KUKA, "нет STEND_KUKA — пропуск стенда не задан");

for (const st of STRANICY) {
  test(`Z545 ${st.id}: гость на 1600/1920/2560/375 — нет прокрутки вбок, обрезки, кнопки ряда одной высоты`, async ({ browser, baseURL }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "все ширины прогоняются один раз, в проекте pk");
    test.setTimeout(240_000);
    const adres = st.adres();
    test.skip(adres === null, st.prichina ?? "нет адреса");
    const host = new URL(baseURL!).hostname;
    const bad: string[] = [];
    for (const [w, h, nm] of SHIRINY) {
      const ctx = await browser.newContext({
        baseURL: baseURL!, viewport: { width: w, height: h }, ignoreHTTPSErrors: true, locale: "ru-RU",
        ...(w === 375 ? { isMobile: true, hasTouch: true } : {}),
        storageState: { cookies: [{ name: "rt_k", value: KUKA, domain: host, path: "/", expires: -1, httpOnly: false, secure: true, sameSite: "Lax" as const }], origins: [] },
      });
      const page = await ctx.newPage();
      try {
        const { status, m } = await zamer(page, adres!, st.zhdat);
        const v = narusheniya(m);
        expect(status === null || status < 500, `${st.id} ${nm}: код ответа ${status}`).toBeTruthy();
        obs(testInfo, `Z545-${st.id}`, `${nm}: код ${status}, кнопок ${m.knopok}, нарушений ${v.length}`);
        if (st.id !== "tur-m4") await snap(page, testInfo, `Z545-${st.id}-${nm}`);      // у тура на 3D снимок экрана зависает при занятом потоке — только замер
        bad.push(...v.map((x) => `${nm}: ${x}`));
      } finally {
        await ctx.close().catch(() => {});
      }
    }
    expect(bad, `${st.id}: нарушения правила владельца 29.12`).toEqual([]);
  });
}
