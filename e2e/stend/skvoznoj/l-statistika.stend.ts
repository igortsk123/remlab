import { test, expect } from "@playwright/test";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { API, OUT, has, kompaniya, obs, read, snap, vojtiAdminom } from "./lib";
import { idSotrudnika, novoeOkno, ostatok, otchet, vojtiAdminomP1, zadaniya, zapros } from "./lib-agent";

// Этап L плана Astra: финальная сверка. Идёт ПОСЛЕДНИМ (имя `l-…` — после `k-…`). Сверяет: кабинет (ЛК), «Админ», API партнёра, отчёт использования (зона З) и журнал запросов прогона.
// Ручки сверены с кодом (ветки a3-priemka-1228 / c2-z177-sborka / a5/z177-usage): `/api/usage/partner` (график 14 дней, агенты, воронка, товары), `/api/admin/uploads` (список, `?partner=<id>`),
// `/api/admin/uploads/<id>` (карточка), `/api/admin/uploads/export` (Excel .xlsx), `/api/admin/views` (журнал просмотров), `/api/admin/scheta`, `/api/lk/istoriya`.
// Не покрыто кодом: SQL §5.2 плана и L09 (деньги по счетам и платежам) — у директора (БД из теста не читается); экран владельца «Использование» (`/api/usage/admin`, a5 волна 2) — в ветке нет.

test.describe.configure({ mode: "serial" });

test("L01–L03 «Задания», фильтр агента, «История» P1: сумма журнала = остаток", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  await vojtiAdminomP1(page);
  const sp = await zadaniya(page.request, testInfo, "L01");
  const otch = await otchet(page.request, testInfo, "L01-otchet");
  obs(testInfo, "L01", `заданий P1 ${sp.total}, остаток ${sp.remaining}; по отчёту З: создано ${otch.summary.created}`);
  const kanaly = (otch.jobs ?? []).reduce<Record<string, number>>((a, j) => ({ ...a, [j.channel]: (a[j.channel] ?? 0) + 1 }), {});
  obs(testInfo, "L01", `по каналам (до 50 последних): ${JSON.stringify(kanaly)}`);
  await page.goto("/lk/zadaniya", { waitUntil: "networkidle" });
  await snap(page, testInfo, "L01-obshchij-spisok");
  if (has("zadanie-try-a1.txt")) {
    const staffId = await idSotrudnika(page.request, testInfo, "a1");
    const f = await otchet(page.request, testInfo, "L02", staffId);
    expect(f.agentFilter, "L02: фильтр применён к А1").toBe(staffId);
    expect((f.jobs ?? []).every((j) => j.agent === f.agentOptions.find((o) => o.id === staffId)?.label), "L02: в списке только задания А1").toBe(true);
    await snap(page, testInfo, "L02-filtr-agenta");
  }
  const ist = await zapros<{ rows: { qty: number }[]; total: number; balance: number }>(page.request, testInfo, "L03", "GET", "/api/lk/istoriya?limit=2000");
  expect(ist.status).toBe(200);
  expect(ist.json.balance, "L03: остаток в «Истории» = остаток в «Заданиях»").toBe(sp.remaining);
  expect(ist.json.rows.reduce((s, r) => s + r.qty, 0), "L03: сумма строк журнала = остаток").toBe(sp.remaining);
  await page.goto("/lk/istoriya", { waitUntil: "networkidle" });
  await snap(page, testInfo, "L03-istoriya");
});

test("L04–L05 график за 14 дней и воронка (отчёт З): ровно 14 дней, числа сходятся", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  await vojtiAdminomP1(page);
  const o = await otchet(page.request, testInfo, "L04");
  expect(o.days.length, "L04: 14 дней").toBe(14);
  expect(o.days.every((x) => /^\d{4}-\d{2}-\d{2}$/.test(x.day)), "дни — даты").toBe(true);
  expect(new Set(o.days.map((x) => x.day)).size, "дни не повторяются").toBe(14);
  const v = o.summary;
  expect(v.done + v.failed, "L05: готовых и ошибочных не больше созданных").toBeLessThanOrEqual(v.created);
  expect(v.withShop, "переход в магазин невозможен без визита").toBeLessThanOrEqual(v.withVisit);
  obs(testInfo, "L04–L05", `создано ${v.created}, визитов ${v.visits}, повторных ${v.repeatVisits}, комнат открыто ${v.rooms}, с переходом в магазин ${v.withShop}; подпись: «${o.caption.slice(0, 60)}…»; мало данных: ${v.fewData}`);
  await page.goto("/lk/otchet", { waitUntil: "networkidle" });
  await snap(page, testInfo, "L04-grafik-14-dnej");
  await snap(page, testInfo, "L05-voronka");
});

test("L06–L08 «Админ»: карточка P1, «Все загрузки» с фильтром компании, карточка задания", async ({ context, baseURL, request, page }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const k = kompaniya();
  await vojtiAdminom(context, baseURL!);
  const sp = await zapros<{ partners: { id: string; remaining: number }[] }>(request, testInfo, "L06", "GET", "/api/admin/partners");
  const mojaKompaniya = sp.json.partners.find((p) => p.id === k.id);
  expect(mojaKompaniya, "L06: P1 в «Партнёрах»").toBeTruthy();
  await vojtiAdminomP1(page);
  expect(mojaKompaniya!.remaining, "L06: остаток в «Админ» = остаток в кабинете").toBe(await ostatok(page.request, testInfo, "L06"));
  const vse = await zapros<{ items: { id: string; partnerId: string | null; partnerName: string | null }[]; total: number }>(request, testInfo, "L07", "GET", `/api/admin/uploads?partner=${k.id}&period=all`);
  expect(vse.status).toBe(200);
  const lk = await zadaniya(page.request, testInfo, "L07-lk");
  expect(vse.json.items.every((x) => x.partnerId === k.id), "L07: фильтр компании работает").toBe(true);
  expect(vse.json.total, "L07: заданий в «Админ» столько же, сколько в кабинете").toBe(lk.total);
  await snap(page, testInfo, "L06-kartochka-kompanii");
  await snap(page, testInfo, "L07-vse-zagruzki");
  const pervoe = vse.json.items[0];
  expect(pervoe, "есть что открывать").toBeTruthy();
  const c = await zapros(request, testInfo, "L08", "GET", `/api/admin/uploads/${pervoe!.id}`);
  expect(c.status, "L08: карточка задания открывается").toBe(200);
  await snap(page, testInfo, "L08-cepochka-zadaniya");
});

test("L09–L11 начисления, журнал просмотров владельца и выгрузка Excel", async ({ context, baseURL, request }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  await vojtiAdminom(context, baseURL!);
  const sch = await zapros(request, testInfo, "L09", "GET", "/api/admin/scheta?filter=all");
  expect(sch.status, "L09: счета открываются").toBe(200);
  const zh = await zapros(request, testInfo, "L10", "GET", "/api/admin/views");
  expect(zh.status, "L10: журнал просмотров открывается").toBe(200);
  const csv = await request.get(`/api/admin/uploads/export?partner=${kompaniya().id}&period=all`);
  expect(csv.status(), "L11: выгрузка").toBe(200);
  expect(csv.headers()["content-type"], "L11: файл Excel").toContain("spreadsheetml");
  expect(csv.headers()["content-disposition"] ?? "").toMatch(/zagruzki-\d{4}-\d{2}-\d{2}\.xlsx/);
  obs(testInfo, "L09–L11", "сверка денег по счетам и платежам (L09) — SQL §5.2 у директора");
});

test("L12 сверка ЛК ↔ Админ ↔ API ↔ отчёт З: остаток одинаков", async ({ page, request }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  test.skip(!has("klyuch.txt"), "нет основного ключа API");
  await vojtiAdminomP1(page);
  const lk = await ostatok(page.request, testInfo, "L12-lk");
  const api = await zapros<{ remaining: number }>(request, testInfo, "L12-api", "GET", `${API}/limit`, { headers: { Authorization: `Bearer ${read("klyuch.txt")}` } });
  const o = await otchet(page.request, testInfo, "L12-otchet");
  obs(testInfo, "L12", `остаток: кабинет ${lk}, API ${api.json.remaining}, отчёт З ${o.money.remaining}`);
  expect(api.json.remaining, "API и кабинет называют один остаток").toBe(lk);
  expect(o.money.remaining, "отчёт З — тот же остаток").toBe(lk);
});

test("L13 настоящих распознаваний за прогон не больше трёх", async ({}, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const f = join(OUT, "byudzhet.txt");
  test.skip(!existsSync(f), "файла бюджета нет — настоящих распознаваний в прогоне не было");
  const n = Number(readFileSync(f, "utf8").trim().split(/\s+/)[0]);
  obs(testInfo, "L13", `настоящих распознаваний: ${n} из 3`);
  expect(n, "L13: бюджет прогона").toBeLessThanOrEqual(3);
});

test("L14 внешние адреса: ни одного запроса и ссылки на основной сайт RemLab", async ({ baseURL }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const f = join(OUT, "evidence/requests.jsonl");
  test.skip(!existsSync(f), "журнала запросов нет (прогон без записи запросов)");
  const stroki = readFileSync(f, "utf8").split("\n").filter(Boolean);
  const host = new URL(baseURL!).hostname.replace(/\./g, "\\.");
  const chuzhie = stroki.filter((s) => /rem-?lab\.online/i.test(s) && !new RegExp(host).test(s));
  obs(testInfo, "L14", `запросов в журнале ${stroki.length}; с адресом основного сайта ${chuzhie.length}`);
  expect(chuzhie, "L14: переходов на основной сайт нет").toEqual([]);
});

test("L15 итог: места доказательств названы", async ({ browser }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const okno = await novoeOkno(browser, testInfo);
  await okno.close();
  obs(testInfo, "L15", `итог прогона: кадры в ${OUT}/kadry, журнал запросов ${OUT}/evidence/requests.jsonl, итоговый снимок БД (SQL §5.2) — у директора; закрытие тестовых доступов — по слову директора (не автоматически)`);
});
