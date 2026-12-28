import { expect, type Page, type TestInfo } from "@playwright/test";
import { kompaniya, obs, save600, snap } from "./lib";
import { LYUDI, cifry, naitiSotrudnika, spisokSotrudnikov, telefon, zapros, type Kto } from "./lib-agent";

// Z177, зона И: создание сотрудников и выдача им постоянного кода — кнопками. Подписей экранов Б (a3) для агента в момент написания в коде ещё нет (в main — «Добавить сотрудника»
// с ролями «Администратор»/«Бухгалтер»), поэтому ВСЕ предположения про подписи собраны здесь, в одном месте: поправить после первого запуска на стенде. Если кнопки с нужной подписью нет,
// шаг идёт запасным путём через API ЛК и пишет в `obs.txt` «ПУТЬ: API (кнопки нет)» — по плану Astra это не «ок», а «частично»: в отчёте так и писать.

export const PODPISI = {
  stranica: "/lk/kompaniya",
  knopkaDobavit: "Добавить сотрудника",
  oknoDobavit: "Добавить сотрудника",
  rol: { agent: /Агент/i, accountant: /Бухгалтер/i },
  galochka: { canTry: /Загрузка \/try и кабинет/i, canApi: /^API$/ },  // kontrakt-b § 1
  oknoKoda: "Вход в кабинет",
  vybratSotrudnika: /Сотрудник/i,
  vydatKod: "Выдать код",
  menu: { ostanovit: /Остановить вход/i, vernut: /Вернуть вход/i, aria: /^Действия:/ },  // CompanyView (a3): Menu aria-label="Действия: <имя или телефон>"
} as const;

/** Добавить сотрудника кнопками на «Компания»; true — прошло именно кнопками, false — запасным путём через API. */
export async function dobavitSotrudnika(page: Page, testInfo: TestInfo, kto: Kto): Promise<boolean> {
  const l = LYUDI[kto];
  await page.goto(PODPISI.stranica, { waitUntil: "networkidle" });
  const knopka = page.getByRole("button", { name: PODPISI.knopkaDobavit }).first();
  if (await knopka.count() === 0) return cherezApi(page, testInfo, kto, "нет кнопки «Добавить сотрудника»");
  await knopka.click();
  const okno = page.getByRole("dialog", { name: PODPISI.oknoDobavit });
  await okno.waitFor();
  const rol = okno.getByRole("radio", { name: PODPISI.rol[l.rol] });
  if (await rol.count() === 0) { await okno.getByRole("button", { name: "Отмена" }).click(); return cherezApi(page, testInfo, kto, `в окне нет роли «${l.rol}»`); }
  await okno.getByLabel("Телефон").fill(telefon(kto));
  await okno.getByLabel(/Имя/).fill(l.imya);
  await rol.click();
  if (l.rol === "agent") {                                                       // права агента: «/try» и «API» — галочки (подписи a3)
    for (const k of ["canTry", "canApi"] as const) {
      const g = okno.getByRole("checkbox", { name: PODPISI.galochka[k] });
      if (await g.count() === 0) continue;
      if ((await g.isChecked()) !== l[k]) await g.click();
    }
  }
  await snap(page, testInfo, `C-${kto}-okno-dobavit`);
  await okno.getByRole("button", { name: "Добавить", exact: true }).click();
  await expect(okno).toBeHidden({ timeout: 10_000 });
  obs(testInfo, `C-${kto}`, "ПУТЬ: кнопками");
  return true;
}

async function cherezApi(page: Page, testInfo: TestInfo, kto: Kto, pochemu: string): Promise<false> {
  const l = LYUDI[kto];
  const r = await zapros(page.request, testInfo, `dobavit-${kto}`, "POST", "/api/lk/staff", { data: { phone: telefon(kto), name: l.imya, role: l.rol, canTry: l.canTry, canApi: l.canApi } });
  expect([201, 409], "сотрудник добавлен (409 — уже был)").toContain(r.status);
  obs(testInfo, `C-${kto}`, `ПУТЬ: API (кнопки нет: ${pochemu}) — шаг «частично»`);
  return false;
}

/** Владелец («Админ») выдаёт сотруднику постоянный код: окно «Вход в кабинет» компании, выбор сотрудника. Код — только в `kod-<кто>.txt` (600), в кадре замазан. */
export async function vydatKodSotrudniku(page: Page, testInfo: TestInfo, kto: Kto): Promise<void> {
  const k = kompaniya();
  await page.goto("/admin/partners", { waitUntil: "networkidle" });
  await page.getByPlaceholder("Название партнёра").first().fill(k.name);
  const stroka = page.getByRole("row", { name: new RegExp(k.name) });
  await expect(stroka).toHaveCount(1);
  await stroka.getByRole("button").last().click();
  await page.getByRole("menuitem", { name: "Вход в кабинет" }).click();
  const okno = page.getByRole("dialog", { name: PODPISI.oknoKoda });
  await okno.waitFor();
  const vybor = okno.getByLabel(PODPISI.vybratSotrudnika).first();
  if (await vybor.count() === 0) throw new Error("ПРИВЯЗКА: в окне «Вход в кабинет» нет выбора сотрудника (зона Б, a3) — уточнить подпись в sotrudniki-ui.ts: PODPISI.vybratSotrudnika");
  const opcii = await vybor.locator("option").allTextContents();
  const i = opcii.findIndex((t) => t.includes(LYUDI[kto].imya) || cifry(t).endsWith(cifry(telefon(kto)).slice(-4)));
  if (i < 0) throw new Error(`ПРИВЯЗКА: в выборе сотрудника нет «${LYUDI[kto].imya}» (варианты: ${opcii.length})`);
  await vybor.selectOption({ index: i });
  await okno.getByRole("button", { name: PODPISI.vydatKod }).click();
  const kod = okno.locator('[aria-label^="Код "]');
  await kod.waitFor();
  const cifrKoda = ((await kod.getAttribute("aria-label")) ?? "").replace(/\D/g, "");
  expect(cifrKoda).toMatch(/^\d{6}$/);
  save600(`kod-${kto}.txt`, cifrKoda);
  await snap(page, testInfo, `C-${kto}-kod-vydan`, ['[aria-label^="Код "]']);
  await okno.getByRole("button", { name: "Готово" }).click();
}

/** Остановить (`active=false`) или вернуть (`true`) сотрудника: кнопкой в строке или, если кнопки нет, через API ЛК. Нужна сессия администратора компании. */
export async function smenitSostoyanie(page: Page, testInfo: TestInfo, kto: Kto, active: boolean): Promise<void> {
  const s = naitiSotrudnika(await spisokSotrudnikov(page.request, testInfo, `staff-${kto}`), kto);
  expect(s, `${kto} в списке`).toBeTruthy();
  await page.goto(PODPISI.stranica, { waitUntil: "networkidle" });
  const stroka = page.locator("li, tr", { hasText: LYUDI[kto].imya }).first();
  const menu = stroka.getByRole("button").last();
  if (await stroka.count() > 0 && await menu.count() > 0) {
    await menu.click();
    const item = page.getByRole("menuitem", { name: active ? PODPISI.menu.vernut : PODPISI.menu.ostanovit });
    if (await item.count() > 0) { await item.click(); obs(testInfo, `C-${kto}`, `ПУТЬ: кнопкой (${active ? "вернуть" : "остановить"})`); return; }
    await page.keyboard.press("Escape");
  }
  const r = await zapros(page.request, testInfo, `sostoyanie-${kto}`, "POST", `/api/lk/staff/${s!.id}`, { data: { active } });
  expect(r.status, "смена состояния сотрудника").toBe(200);
  obs(testInfo, `C-${kto}`, "ПУТЬ: API (кнопки нет) — шаг «частично»");
}
