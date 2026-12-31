import { readFileSync, existsSync } from "node:fs";
import { test, expect } from "@playwright/test";
import { obs, snap } from "./lib";

// Z1699 · постоянный e2e ролей кабинета/«/try» на стенде (plan-n5 п.4; перенос БЕЗОПАСНЫХ шагов скрипта `z442-roli-vhod.cjs`, без `--pishu`).
// Что делает: по одной учётке каждой роли — ОДИН вход (POST /api/lk/login/verify, kind perm), чтение `/api/lk/me` и страницы `/lk`: роль и набор прав совпадают с таблицей
// `lib/access/roles.ts` (admin — все; accountant — деньги без создания заданий; agent_try — создаёт на /try, денег нет; agent_net — без создания; stopped — только чтение).
// Записи нет: ничего не создаём, не подтверждаем, не пополняем. Один вход на роль (пять подряд неверных закрывают вход адресу на 15 минут): неверный код — роль помечается
// «ВХОД НЕ УДАЛСЯ» и шаги роли пропускаются; ответ 429 — остальные роли не пробуем.
// Учётки: файл JSON (права 600) по пути `STEND_UCHETKI` — формат как у скрипта: { "roli": { "admin": {"phone":"…","code":"…"}, … } }. Нет файла — весь файл `test.skip` с причиной.
// Телефон и код в отчёты/кадры не попадают (кадр страницы без полей входа; в `obs` — только роль и итог).

test.describe.configure({ mode: "serial" });

type Para = { phone: string; code: string };
const FAJL = process.env.STEND_UCHETKI ?? "";
const uchetki = (): { roli: Record<string, Para> } => JSON.parse(readFileSync(FAJL, "utf8"));
const OK_FAJL = !!FAJL && existsSync(FAJL);
test.skip(!OK_FAJL, "нет файла учёток ролей (STEND_UCHETKI) — роли со входом не проверяются");

// Права из `lib/access/roles.ts`: что ОБЯЗАНО быть и чего быть НЕ ДОЛЖНО. Полная таблица остаётся в коде; здесь — признаки роли, которые видит человек.
const READ_PERMS = ["finance.view", "plans.view.all", "plans.view.own", "docs.view"];
const ROLI: Record<string, { role: string; est: string[]; net: string[] }> = {
  admin: { role: "admin", est: ["company.manage", "staff.manage", "keys.company", "finance.view", "finance.invoice", "plans.create.try", "plans.view.all", "plans.edit"], net: [] },
  accountant: { role: "accountant", est: ["finance.view", "finance.invoice", "plans.view.all"], net: ["plans.create.try", "plans.create.lk", "plans.create.api", "company.manage", "staff.manage", "keys.company", "plans.edit"] },
  agent_try: { role: "agent", est: ["plans.create.try", "plans.create.lk", "plans.view.own", "plans.edit"], net: ["finance.view", "finance.invoice", "keys.company", "company.manage", "staff.manage"] },
  agent_net: { role: "agent", est: ["plans.view.own", "plans.edit"], net: ["plans.create.try", "plans.create.lk", "finance.view", "finance.invoice", "keys.company", "company.manage", "staff.manage"] },
  stopped: { role: "", est: [], net: ["plans.create.try", "plans.create.lk", "plans.create.api", "finance.invoice", "company.manage", "staff.manage", "plans.edit", "plans.extend", "plans.revoke"] },
};

let zablokirovano = false;   // 429 на входе — дальше не пробуем

for (const [imya, ozh] of Object.entries(ROLI)) {
  test(`роль ${imya}: один вход, /api/lk/me, страница /lk`, async ({ page }, testInfo) => {
    const para = OK_FAJL ? uchetki().roli?.[imya] : undefined;
    test.skip(!para, `ПРОПУСК: в файле учёток нет роли ${imya}`);
    test.skip(zablokirovano, "ПРОПУСК: вход закрыт ответом 429 — остальные роли не пробуем");
    const base = new URL(page.url() === "about:blank" ? (process.env.STEND_BASE_URL ?? "https://192.168.0.44:8443") : page.url()).origin;
    const r = await page.request.post(`${base}/api/lk/login/verify`, { data: { phone: para!.phone, code: para!.code, kind: "perm" }, headers: { origin: base }, failOnStatusCode: false });
    if (r.status() === 429) { zablokirovano = true; obs(testInfo, `ROLI-${imya}`, "429 на входе — прогон ролей остановлен"); test.skip(true, "429 на входе"); }
    if (r.status() >= 400) { obs(testInfo, `ROLI-${imya}`, `ВХОД НЕ УДАЛСЯ (${r.status()})`); test.skip(true, `ВХОД НЕ УДАЛСЯ: ${r.status()} — шаги роли пропущены, повторно не пробуем`); }

    const me = await page.request.get(`${base}/api/lk/me`, { failOnStatusCode: false });
    expect(me.status(), `${imya}: /api/lk/me читается по сессии`).toBe(200);
    const j = (await me.json()) as { role?: string; perms?: string[] };
    const perms = j.perms ?? [];
    if (ozh.role) expect(j.role, `${imya}: роль`).toBe(ozh.role);
    for (const p of ozh.est) expect(perms, `${imya}: право ${p} есть`).toContain(p);
    for (const p of ozh.net) expect(perms, `${imya}: права ${p} нет`).not.toContain(p);
    if (imya === "stopped") for (const p of perms) expect(READ_PERMS, `stopped: «${p}» — не из «только чтение»`).toContain(p);

    const resp = await page.goto(`${base}/lk`, { waitUntil: "domcontentloaded" });
    expect(resp && resp.status() < 400, `${imya}: /lk открывается`).toBeTruthy();
    await expect(page.locator("body")).not.toContainText(/Internal Server Error|Application error/i);
    await snap(page, testInfo, `ROLI-${imya}-lk`);
    obs(testInfo, `ROLI-${imya}`, `OK: роль ${j.role ?? "?"}, прав ${perms.length}`);
  });
}
