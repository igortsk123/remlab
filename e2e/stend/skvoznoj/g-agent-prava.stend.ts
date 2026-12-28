import { test, expect } from "@playwright/test";
import { obs, read, save600, has, snap } from "./lib";
import {
  bezTryLogin, fajlPlana, klyuchPravki, novoeOkno, ostatok, razreshitZagruzku, redaktor, vojtiAdminomP1, vojtiSotrudnikom, zadaniya, zapros, idSotrudnika,
} from "./lib-agent";
import { smenitSostoyanie } from "./sotrudniki-ui";

// Решения директора № 2, пп. 2 и 8: права проверяются при КАЖДОМ обращении к редактору (не один раз при выдаче ссылки); остановленный сотрудник — ничего (ни чтения, ни правок, ни по прежней ссылке).
// Проба прав без побочных эффектов: `POST /api/trial/<id>/room-edit` с ПУСТЫМ телом. Порядок на сервере: чужой адрес → ПРАВА (`editorGate`) → разбор тела. Значит:
//   права есть → 400/422 «тело не то» (ничего не записано); прав нет → 401/403/404 ещё до разбора тела. Баланс и пересборки при пробе не меняются — проверяется явно.
// Нужно задание А1 из `g-agent.stend.ts` (G04) и включённый вход на /try.

test.describe.configure({ mode: "serial" });
test.skip(() => !!bezTryLogin() || !has("zadanie-try-a1.txt"), "нет задания агента А1 (G04) или вход на /try не включён");

const proba = (id: string, k: string) => ({ url: `/api/trial/${id}/room-edit`, data: { k } });

test("п. 2 остановленный агент теряет доступ и по прежней ссылке; возвращённый — снова допущен", async ({ browser, page }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const id = read("zadanie-try-a1.txt"), adres = redaktor("a1"), k = klyuchPravki(adres);
  const A = await novoeOkno(browser, testInfo);
  const pa = await A.newPage();
  await vojtiSotrudnikom(pa, "a1");
  await pa.waitForURL(/\/(try|lk\/)/);
  await vojtiAdminomP1(page);
  const bal = await ostatok(page.request, testInfo, "p2-do");
  const zad = (await zadaniya(page.request, testInfo, "p2-do")).total;
  const status = (okno: typeof pa) => zapros(okno.request, testInfo, "p2-proba", "POST", proba(id, k).url, { data: proba(id, k).data });

  const do_ = await status(pa);
  expect([400, 422], "до остановки права есть: отказ только по телу").toContain(do_.status);

  await smenitSostoyanie(page, testInfo, "a1", false);
  const posle = await status(pa);
  expect(posle.status, "остановлен — правка по прежней сессии закрыта").toBe(403);
  const chtenie = await zapros(pa.request, testInfo, "p2-chtenie", "GET", `/api/trial/${id}/rebuild-status?k=${k}`);
  expect(chtenie.status, "остановленному — ни чтения").toBe(403);
  const vid = await zapros(pa.request, testInfo, "p2-vid", "GET", `/api/trial/${id}?k=${k}`);
  expect([401, 403], "и вида задания по ключу").toContain(vid.status);

  const bezSessii = await novoeOkno(browser, testInfo);                                            // та же ссылка в чужом окне — без входа
  const chuzhoe = await bezSessii.newPage();
  const net = await status(chuzhoe);
  expect(net.status, "ссылка редактора без входа в кабинет не работает").toBe(401);
  expect((net.json as { error?: string }).error).toBe("login_required");

  const prezh = await zapros(chuzhoe.request, testInfo, "p2-open", "GET", `/try/${id}/open`, { maxRedirects: 0 });
  expect(prezh.status, "постоянный адрес без входа — на вход, не в редактор").toBe(302);
  expect(prezh.headers["location"], "и с возвратом на тот же адрес").toContain(`/lk/vhod?next=${encodeURIComponent(`/try/${id}/open`)}`);
  const ostanovlen = await zapros(pa.request, testInfo, "p2-open-stop", "GET", `/try/${id}/open`, { maxRedirects: 0 });
  expect(ostanovlen.headers["location"] ?? "", "остановленному ссылка с ключом не выдаётся").not.toContain("?k=");
  await snap(pa, testInfo, "p2-ostanovlen-agent");

  expect(await ostatok(page.request, testInfo, "p2-posle"), "проба прав баланс не трогает").toBe(bal);
  expect((await zadaniya(page.request, testInfo, "p2-posle")).total, "и новых заданий не создаёт").toBe(zad);

  await smenitSostoyanie(page, testInfo, "a1", true);                                              // возврат доступа
  const nazad = await status(pa);
  obs(testInfo, "п.2", `до остановки ${do_.status}; остановлен ${posle.status}/${chtenie.status}; без входа ${net.status}; после возврата ${nazad.status}`);
  expect([400, 422], "вернули — права снова проверяются и выдаются").toContain(nazad.status);
  await Promise.all([A.close(), bezSessii.close()]);
});

test("п. 2 чужой агент компании и бухгалтер: править чужое задание нельзя", async ({ browser }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const id = read("zadanie-try-a1.txt"), k = klyuchPravki(redaktor("a1"));
  for (const kto of ["a2", "b1"] as const) {
    const okno = await novoeOkno(browser, testInfo);
    const p = await okno.newPage();
    await vojtiSotrudnikom(p, kto);
    await p.waitForURL(/\/lk\/|\/try/);
    const r = await zapros(p.request, testInfo, `p2-chuzhoj-${kto}`, "POST", proba(id, k).url, { data: proba(id, k).data });
    expect(r.status, `${kto}: чужое задание агента А1 править нельзя (ключ правки у него есть, права нет)`).toBe(403);
    const o = await zapros(p.request, testInfo, `p2-open-${kto}`, "GET", `/try/${id}/open`, { maxRedirects: 0 });
    expect(o.status, `${kto}: постоянный адрес чужого задания своей компании — 403 (agent-link.ts: forbidden)`).toBe(403);
    await okno.close();
  }
});

test("п. 8 остановленная компания: сотрудники читают, но не тратят; возврат — работает", async ({ context, browser, request, baseURL }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const { vojtiAdminom } = await import("./lib");
  const imya = `ТЕСТ-П8 ${Date.now().toString(36)}`;
  const phone = `+7 900 554-${String(Math.floor(Math.random() * 90) + 10)}-${String(Math.floor(Math.random() * 90) + 10)}`;
  await vojtiAdminom(context, baseURL!);
  const sozd = await zapros<{ id?: string; partner?: { id?: string } }>(request, testInfo, "p8-sozdat", "POST", "/api/admin/partners", { data: { name: imya, email: `p8-${Date.now().toString(36)}@example.ru`, phone, size: 3 } });
  expect(sozd.status, "тестовая компания создана").toBe(201);
  const pid = sozd.json.id ?? sozd.json.partner?.id;
  expect(pid).toBeTruthy();
  const kod = await zapros<{ code?: string }>(request, testInfo, "p8-kod", "POST", `/api/admin/partners/${pid}/access`, { data: { action: "code" } });
  save600("kod-p8.txt", String(kod.json.code));
  const okno = await novoeOkno(browser, testInfo);
  const adm = await okno.newPage();
  await adm.goto("/lk/vhod", { waitUntil: "networkidle" });
  await adm.getByLabel("Телефон").fill(phone);
  await adm.getByRole("button", { name: "Войти постоянным кодом" }).first().click();
  await adm.locator('input[placeholder="6 цифр"]').fill(read("kod-p8.txt"));
  await adm.waitForURL(/\/lk\//);
  const do_ = await ostatok(adm.request, testInfo, "p8-do");
  const stop = await zapros(request, testInfo, "p8-stop", "POST", `/api/admin/partners/${pid}/dostup`, { data: { stopped: true, reason: "проверка Z177 п. 8" } });
  expect(stop.status).toBe(200);
  const me = await zapros<{ readOnly?: boolean; perms?: string[] }>(adm.request, testInfo, "p8-me", "GET", "/api/lk/me");
  expect([200, 401], "остановленная компания: либо чтение (readOnly), либо вход закрыт целиком (старые ручки)").toContain(me.status);
  if (me.status === 200) {
    expect(me.json.readOnly, "только чтение").toBe(true);
    for (const net of ["plans.create.try", "plans.create.lk", "plans.create.api", "plans.edit", "plans.extend", "plans.revoke", "staff.manage"]) expect(me.json.perms, `остановленной — без права ${net}`).not.toContain(net);
  }
  razreshitZagruzku(testInfo, "p8-zagruzka-do-otkaza");                                            // отказ приходит ДО файла и резерва — распознавание не тратится
  const novoe = await zapros(adm.request, testInfo, "p8-zagruzka", "POST", "/api/trial", { multipart: { consent: "yes", file: fajlPlana("F1") } });
  expect([401, 402, 403], "новое задание остановленной компании не принимается").toContain(novoe.status);
  const lk = await zapros(adm.request, testInfo, "p8-lk", "POST", "/api/lk/plans", { multipart: { file: fajlPlana("F1") } });
  expect([401, 402, 403]).toContain(lk.status);
  const spisok = await zapros<{ partners?: { id: string; remaining: number }[] }>(request, testInfo, "p8-posle", "GET", "/api/admin/partners");
  expect(spisok.json.partners?.find((p) => p.id === pid)?.remaining, "пакет не тронут").toBe(do_);
  const vozvrat = await zapros(request, testInfo, "p8-vozvrat", "POST", `/api/admin/partners/${pid}/dostup`, { data: { stopped: false } });
  expect(vozvrat.status).toBe(200);
  await snap(adm, testInfo, "p8-ostanovlennaya-kompaniya");
  await okno.close();
  void idSotrudnika;
});
