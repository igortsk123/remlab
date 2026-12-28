import { test, expect } from "@playwright/test";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { OUT, obs, snap } from "./lib";
import { fajlPlana, novoeOkno, razreshitZagruzku, vojtiAdminomP1, vojtiSotrudnikom, zadaniya, zapros, zhdat } from "./lib-agent";

// Решения директора № 2, п. 3: старые задания кабинета `lk-*` получают `legacy=true` при миграции 095. Покупательская ссылка старого задания открывается КАК РАНЬШЕ;
// править старое — только из сессии кабинета компании; по ссылке агента и по ключу API — нельзя. Сравнение «до» и «после» миграции (порядок — как в `kontrakt-i.md` § 5а, п. 3):
//   STEND_LEGACY=do     — ДО миграции 095, на записях воркера: администратор P1 загружает из «Заданий» одно задание `lk-*`, ждёт готовности, снимается состояние ссылки покупателя.
//   STEND_LEGACY=posle  — ПОСЛЕ 095 (общая база выложена): те же задания, ссылка открывается так же; редактор по ссылке агента закрыт; правка из сессии кабинета — по контракту Б.
// Без STEND_LEGACY тест пропускается (на стенде без разведения «до/после» сравнивать нечего).

const faza = process.env.STEND_LEGACY;
test.skip(() => faza !== "do" && faza !== "posle", "задайте STEND_LEGACY=do (до миграции 095) или posle (после)");
test.describe.configure({ mode: "serial" });
const snimok = () => join(OUT, "legacy-do.json");

test("п. 3 · до 095: загрузка lk-задания и снимок ссылки покупателя", async ({ page, request }, testInfo) => {
  test.skip(faza !== "do" || testInfo.project.name !== "pk", "фаза «до», один раз, на ПК");
  test.skip(process.env.STEND_REZHIM !== "zapis", "платное: только на записях воркера (STEND_REZHIM=zapis)");
  await vojtiAdminomP1(page);
  razreshitZagruzku(testInfo, "lk-legacy");
  const r = await zapros<{ id?: string }>(page.request, testInfo, "legacy-do-zagruzka", "POST", "/api/lk/plans", { multipart: { file: fajlPlana("F1") } });
  expect([200, 201]).toContain(r.status);
  const id = r.json.id!;
  await zhdat(async () => (await zadaniya(page.request, testInfo, "legacy-do-ozhidanie")).items.find((x) => x.id === id)?.status === "done", { sekund: 900, shag: 5 });
  const tur = await zapros(request, testInfo, "legacy-do-tur", "GET", `/try/${id}/tour`);
  writeFileSync(snimok(), JSON.stringify({ id, tourStatus: tur.status, sdelano: new Date().toISOString() }) + "\n", { mode: 0o600 });
  obs(testInfo, "п.3 до", `lk-задание ${id.slice(0, 6)}… готово; ссылка покупателя до миграции → HTTP ${tur.status}`);
  await snap(page, testInfo, "legacy-do-zadaniya");
});

test("п. 3 · после 095: ссылка покупателя как раньше; редактор по ссылке агента и по чужой сессии закрыт", async ({ browser, page, request }, testInfo) => {
  test.skip(faza !== "posle" || testInfo.project.name !== "pk", "фаза «после», один раз, на ПК");
  test.skip(!existsSync(snimok()), "нет снимка «до» (legacy-do.json) — сперва STEND_LEGACY=do");
  const do_ = JSON.parse(readFileSync(snimok(), "utf8")) as { id: string; tourStatus: number };
  const posle = await zapros(request, testInfo, "legacy-posle-tur", "GET", `/try/${do_.id}/tour`);
  expect(posle.status, "п. 3: покупательская ссылка старого задания открывается как раньше").toBe(do_.tourStatus);

  await vojtiAdminomP1(page);
  const v = await zadaniya(page.request, testInfo, "legacy-posle-spisok");
  expect(v.items.find((x) => x.id === do_.id)?.status, "старое задание на месте и готово").toBe("done");

  const agent = await novoeOkno(browser, testInfo);
  const pa = await agent.newPage();
  await vojtiSotrudnikom(pa, "a1");
  await pa.waitForURL(/\/(try|lk\/)/);
  const open = await zapros(pa.request, testInfo, "legacy-posle-open", "GET", `/try/${do_.id}/open`, { maxRedirects: 0 });
  expect(open.status, "п. 3: агенту (не автору) постоянный адрес старого задания — 403").toBe(403);
  const ra = await zapros(page.request, testInfo, "legacy-posle-open-admin", "GET", `/try/${do_.id}/open`, { maxRedirects: 0 });
  expect(ra.status, "п. 3: и администратору — не редактируется адресом (legacy): 409 not_editable").toBe(409);
  const pravka = await zapros(pa.request, testInfo, "legacy-posle-proba", "POST", `/api/trial/${do_.id}/room-edit`, { data: { k: "A".repeat(22) } });
  expect([400, 403], "п. 3: ручка правки — как раньше: чужой ключ не принимается (403) либо тело не по форме (400)").toContain(pravka.status);
  obs(testInfo, "п.3 после", `ссылка покупателя ${posle.status} (было ${do_.tourStatus}); /open агента ${open.status}; ручка правки ${pravka.status}`);
  await snap(page, testInfo, "legacy-posle-zadaniya");
  await agent.close();
});
