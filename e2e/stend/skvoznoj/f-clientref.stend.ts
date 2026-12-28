import { test, expect } from "@playwright/test";
import { obs } from "./lib";
import { bezTryLogin, fajlPlana, novoeOkno, ostatok, razreshitZagruzku, vojtiAdminomP1, vojtiSotrudnikom, zadaniya, zapros } from "./lib-agent";

// Решение директора № 2, п. 5: `clientRef` уникален в паре (компания, сотрудник). Два агента одной компании с одним `clientRef` получают ДВА РАЗНЫХ задания;
// чужое задание и чужой ключ правки не возвращаются никогда; один агент повторяет тот же `clientRef` — то же задание и один резерв.
// Каждая новая отправка — задание на воркере: на записях бесплатно, на настоящем распознавании — три лишних (бюджет ≤ 3 на прогон), поэтому только STEND_REZHIM=zapis.

test.describe.configure({ mode: "serial" });
test.skip(() => !!bezTryLogin(), "вход на /try не включён");
test.skip(() => process.env.STEND_REZHIM !== "zapis", "платное: только на записях воркера (STEND_REZHIM=zapis)");

test("п. 5 два агента с одним clientRef — два разных задания; повтор одного — то же задание", async ({ browser, page }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const ref = `z177-dva-agenta-${Date.now().toString(36)}`;
  const A = await novoeOkno(browser, testInfo);
  const B = await novoeOkno(browser, testInfo);
  const pa = await A.newPage(), pb = await B.newPage();
  await vojtiSotrudnikom(pa, "a1");
  await vojtiSotrudnikom(pb, "a2");
  await Promise.all([pa.waitForURL(/\/(try|lk\/)/), pb.waitForURL(/\/(try|lk\/)/)]);
  await vojtiAdminomP1(page);
  const do_ = await ostatok(page.request, testInfo, "clientref-do");

  const otpravit = (okno: typeof pa, id: string) => {
    razreshitZagruzku(testInfo, `clientref-${id}`);
    return zapros<{ id?: string; url?: string; editKey?: string; same?: boolean }>(okno.request, testInfo, id, "POST", "/api/trial", { multipart: { consent: "yes", clientRef: ref, file: fajlPlana("F1") } });
  };
  const a1 = await otpravit(pa, "clientref-a1");
  const a2 = await otpravit(pb, "clientref-a2");
  expect([a1.status, a2.status], "оба агента приняты как новые").toEqual([201, 201]);
  expect(a1.json.id, "у разных агентов — разные задания").not.toBe(a2.json.id);
  expect(a1.json.editKey, "ключи правки разные").not.toBe(a2.json.editKey);
  expect(JSON.stringify(a2.json), "чужой ключ правки А1 не попадает в ответ А2").not.toContain(a1.json.editKey!);
  expect(await ostatok(page.request, testInfo, "clientref-posle-2"), "два резерва — по одному на задание").toBe(do_ - 2);

  const povtor = await otpravit(pa, "clientref-a1-povtor");
  expect(povtor.status, "тот же агент, тот же clientRef — 200").toBe(200);
  expect(povtor.json.id, "то же задание").toBe(a1.json.id);
  expect(povtor.json.same).toBe(true);
  expect(povtor.json.editKey, "ключ второй раз наружу не отдаётся").toBeUndefined();
  expect(await ostatok(page.request, testInfo, "clientref-posle-povtora"), "повтор не резервирует").toBe(do_ - 2);

  const raznyj = await zapros(pa.request, testInfo, "clientref-a1-drugoj-fajl", "POST", "/api/trial", { multipart: { consent: "yes", clientRef: ref, file: { ...fajlPlana("F1"), buffer: Buffer.concat([fajlPlana("F1").buffer, Buffer.from("x")]) } } });
  expect(raznyj.status, "тот же clientRef с другим файлом — 409 ref_conflict").toBe(409);
  expect(await ostatok(page.request, testInfo, "clientref-konec"), "конфликт ничего не тратит").toBe(do_ - 2);
  const spisok = await zadaniya(page.request, testInfo, "clientref-spisok");
  expect(spisok.items.filter((x) => [a1.json.id, a2.json.id].includes(x.id)), "администратор P1 видит оба задания").toHaveLength(2);
  obs(testInfo, "п.5", "два агента — два задания, повтор — то же, другой файл — 409; резервов 2");
  await Promise.all([A.close(), B.close()]);
});
