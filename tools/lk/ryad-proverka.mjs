// Правило J10 «один ряд — одна высота» на живых экранах ЛК партнёра и «Админа» (ux-baza J10; советник-дизайнер d1, ryad-1.md).
// Запуск: SNAP_BASE=http://127.0.0.1:3000 LK_COOKIE=<значение lk_partner> ADMIN_KEY=<ключ владельца> node tools/lk/ryad-proverka.mjs /lk/limit /lk/zadaniya /admin/uploads
// Пути /lk/* открываются с cookie партнёра, /admin/* — после входа по ключу владельца. ПК 1440×900 и телефон 375×667, допуск 2 px.
// Две проверки: Б — соседи одного родителя (как в ryad-1.md); В — строже: в каждом flex/grid-ряду сравнивается высота видимых рамок, даже если они в разных обёртках
// (display:contents прозрачен): чипы | поле поиска, карточки двух колонок. Нарочно кривой ряд — элементу `data-ryad-svoboden`, причина — в приёмке.
// Нужен @playwright/test и поднятый сайт с данными; в CI не гоняется (нужны база и ключи).
import { chromium } from "@playwright/test";

const BASE = process.env.SNAP_BASE;
const COOKIE = process.env.LK_COOKIE;
const ADMIN_KEY = process.env.ADMIN_KEY;
const paths = process.argv.slice(2);
if (!BASE || !paths.length) {
  console.error("нужны SNAP_BASE и список путей экранов");
  process.exit(2);
}

// функции уходят в страницу по отдельности, поэтому `framed` объявлена внутри каждой
const proverkaB = (dopusk) => {
  const framed = (e) => {
    const s = getComputedStyle(e), r = e.getBoundingClientRect();
    const ramka = parseFloat(s.borderTopWidth) > 0 || s.backgroundColor !== "rgba(0, 0, 0, 0)" || s.boxShadow !== "none";
    return ramka && parseFloat(s.borderRadius) > 0 && r.width >= 40 && r.height >= 24 && s.position !== "absolute" && s.display !== "contents" && !e.closest("[data-ryad-svoboden]");
  };
  const els = [...document.querySelectorAll("main *")].filter((e) => framed(e));
  const poRoditelyu = new Map();
  for (const e of els) poRoditelyu.set(e.parentElement, [...(poRoditelyu.get(e.parentElement) ?? []), e]);
  const out = [];
  let ryady = 0;
  for (const deti of poRoditelyu.values()) {
    const rr = deti.map((e) => ({ e, r: e.getBoundingClientRect() }));
    for (const a of rr) for (const b of rr) {
      if (a === b || a.r.left >= b.r.left || a.r.right > b.r.left + 1) continue;
      const obshch = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
      if (obshch < 0.5 * Math.min(a.r.height, b.r.height)) continue;
      ryady++;
      if (Math.abs(a.r.top - b.r.top) > dopusk || Math.abs(a.r.bottom - b.r.bottom) > dopusk)
        out.push(`${(a.e.textContent ?? "").trim().slice(0, 28)} | ${(b.e.textContent ?? "").trim().slice(0, 28)}: верх ${Math.round(a.r.top)}/${Math.round(b.r.top)}, низ ${Math.round(a.r.bottom)}/${Math.round(b.r.bottom)}`);
    }
  }
  return { out, ryady };
};

const proverkaV = (dopusk) => {
  const framed = (e) => {
    const s = getComputedStyle(e), r = e.getBoundingClientRect();
    const ramka = parseFloat(s.borderTopWidth) > 0 || s.backgroundColor !== "rgba(0, 0, 0, 0)" || s.boxShadow !== "none";
    return ramka && parseFloat(s.borderRadius) > 0 && r.width >= 40 && r.height >= 24 && s.position !== "absolute" && s.display !== "contents" && !e.closest("[data-ryad-svoboden]");
  };
  const topFrames = (e) => (framed(e) ? [e] : [...e.children].flatMap(topFrames));
  const flat = (e) => [...e.children].flatMap((c) => (getComputedStyle(c).display === "contents" ? flat(c) : [c]));
  const out = [];
  let ryady = 0;
  for (const c of document.querySelectorAll("main *, main")) {
    const cs = getComputedStyle(c);
    if (!(cs.display.includes("flex") && !cs.flexDirection.startsWith("column")) && !cs.display.includes("grid")) continue;
    const items = flat(c).map((e) => {
      const fr = topFrames(e);
      if (!fr.length) return null;
      const rs = fr.map((f) => f.getBoundingClientRect());
      return { e, top: Math.min(...rs.map((r) => r.top)), bottom: Math.max(...rs.map((r) => r.bottom)), left: Math.min(...rs.map((r) => r.left)), right: Math.max(...rs.map((r) => r.right)) };
    }).filter(Boolean);
    for (const a of items) for (const b of items) {
      if (a === b || a.left >= b.left || a.right > b.left + 1) continue;
      const obshch = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      if (obshch < 0.5 * Math.min(a.bottom - a.top, b.bottom - b.top)) continue;
      ryady++;
      const ha = a.bottom - a.top, hb = b.bottom - b.top;
      if (Math.abs(ha - hb) > dopusk) out.push(`${(a.e.textContent ?? "").trim().slice(0, 28)} | ${(b.e.textContent ?? "").trim().slice(0, 28)}: высота ${Math.round(ha)}/${Math.round(hb)}`);
    }
  }
  return { out, ryady };
};

const browser = await chromium.launch();
let bad = 0;
for (const [tag, viewport] of [["pk", { width: 1440, height: 900 }], ["tel", { width: 375, height: 667 }]]) {
  const ctx = await browser.newContext({ viewport, locale: "ru-RU", timezoneId: "Europe/Moscow" });
  ctx.setDefaultTimeout(120000);
  if (COOKIE) await ctx.addCookies([{ name: "lk_partner", value: COOKIE, url: BASE }]);
  const page = await ctx.newPage();
  if (ADMIN_KEY) {
    // Ключ владельца — формой (POST, в теле), не в адресе (дыра 3, Z130).
    await page.goto(`${BASE}/admin/vhod`, { waitUntil: "load" });
    await page.fill("input[name=o]", ADMIN_KEY);
    await Promise.all([page.waitForURL("**/admin/partners"), page.click("button[type=submit]")]);
  }
  for (const path of paths) {
    await page.goto(`${BASE}${path}`, { waitUntil: "load" });
    await page.waitForFunction(() => document.querySelector("main") && !document.querySelector("[role=progressbar]"), null, { timeout: 120000 }).catch(() => {});
    await page.waitForTimeout(2500);
    await page.evaluate(() => document.fonts.ready);
    for (const [nm, fn] of [["Б", proverkaB], ["В", proverkaV]]) {
      const { out, ryady } = await page.evaluate(fn, 2);
      console.log(`${tag} ${path} [${nm}]: рядов проверено ${ryady}, расхождений ${out.length}`);
      for (const o of out) { bad++; console.log("   " + o); }
    }
  }
  await ctx.close();
}
await browser.close();
console.log(bad ? `ИТОГО расхождений: ${bad}` : "ok: ряды одной высоты (допуск 2 px)");
process.exit(bad ? 1 : 0);
