import { test, expect, type APIRequestContext, type TestInfo } from "@playwright/test";
import { has, obs, snap, vojtiAdminom } from "./lib";
import { bezTryLogin, idIzAdresa, klyuchPravki, redaktor, vojtiSotrudnikom, vremya, zapros, zhdat } from "./lib-agent";

// Этап I плана Astra: фоторендеры и их автоматическое обновление. Сверено с кодом: ручка `GET /api/trial/<id>/photos[?k=]` (ветка r12/z177-g-redaktor, DEF-005) отдаёт
//   { ok, shots: [{ id, ts, room_id, variant_id, style, stateId, cams, source, shots: [{ camera, url, thumb }] }], pending, status }
// где `status` — «готово N из M» воркера: null | { total, ready, rooms: [{ room, state: ready|waiting|refused, code, ru, en, no_model[] }] } (`lib/trial/foto-status.ts`).
// Шесть состояний контракта Е (`none|queued|shooting|ready|stale|failed`, `frame_key`, `refusal`) наружу ручкой пока НЕ отдаются: просьба Е-3 к зоне Г (поле `roomPhotoStates`) в коде не выполнена.
// Поэтому: пока поля нет — проверяем по `shots` (id кадров по комнате) и `status`; когда поле появится — те же шаги дополнительно сверят шесть состояний (`ROOM_STATES`).
// Сами снимки (совпадение с 3D) — глазами по S132–S145. Без новых распознаваний: кадры идут от воркера (на записях — из записи R3).

test.describe.configure({ mode: "serial" });
test.skip(() => !!bezTryLogin() || !has("zadanie-try-a1.txt"), "нет задания агента А1 (G04) или вход на /try не включён");

type Kadr = { id: string; room_id: string; variant_id: string; shots: { camera: string; url: string; thumb: string }[] };
type Komnata = { room: string; state: string; code: string; ru: string; no_model: string[] };
type RoomState = { room: string; state: string; code?: string; refusal?: boolean };
type Foto = { ok: boolean; shots: Kadr[]; pending: number; status: { total: number; ready: number; rooms: Komnata[] } | null; roomPhotoStates?: RoomState[] };
const ROOM_STATES = ["none", "queued", "shooting", "ready", "stale", "failed"];

const foto = async (request: APIRequestContext, testInfo: TestInfo, tag: string, id: string, k?: string) =>
  zapros<Foto>(request, testInfo, tag, "GET", `/api/trial/${id}/photos${k ? `?k=${k}` : ""}`);
const poKomnatam = (f: Foto): Record<string, string[]> => {
  const r: Record<string, string[]> = {};
  for (const x of f.shots) (r[x.room_id] ??= []).push(x.id);
  return r;
};
const adresZadaniya = () => idIzAdresa(redaktor("a1"))!;

test("I01–I03 «Фото» отвечает владельцу задания: кадры, число ожидающих, «готово N из M»", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const id = adresZadaniya(), k = klyuchPravki(redaktor("a1"));
  await vojtiSotrudnikom(page, "a1");
  const r = await foto(page.request, testInfo, "I03", id, k);
  expect(r.status, "I03: ручка фото отвечает агенту по сессии и ключу").toBe(200);
  expect(r.json.ok).toBe(true);
  expect(Array.isArray(r.json.shots)).toBe(true);
  expect(typeof r.json.pending, "pending — число").toBe("number");
  const s = r.json.status;
  if (s) {
    expect(s.ready, "готово ≤ всего").toBeLessThanOrEqual(s.total);
    for (const x of s.rooms) expect(["ready", "waiting", "refused"], `комната ${x.room}: состояние из трёх`).toContain(x.state);
  }
  if (r.json.roomPhotoStates) for (const x of r.json.roomPhotoStates) expect(ROOM_STATES, `комната ${x.room}: одно из шести`).toContain(x.state);
  obs(testInfo, "I01–I03", `${vremya()} · кадров ${r.json.shots.length}, ждут ${r.json.pending}, статус комнат ${s ? `${s.ready} из ${s.total}` : "нет ответа воркера"}, шесть состояний ${r.json.roomPhotoStates ? "отдаются" : "ПОКА НЕ ОТДАЮТСЯ (Е-3)"}`);
  await page.goto(redaktor("a1"), { waitUntil: "networkidle" });
  await snap(page, testInfo, "I03-progress-foto");
});

test("I04–I06 кадр относится к своей комнате; разные ракурсы — разные камеры", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const id = adresZadaniya(), k = klyuchPravki(redaktor("a1"));
  await vojtiSotrudnikom(page, "a1");
  const f = (await foto(page.request, testInfo, "I04", id, k)).json;
  test.skip(f.shots.length === 0, "кадров на стенде нет (воркер без фото) — I04–I06 по записи R3");
  for (const x of f.shots) {
    expect(x.room_id, "у кадра есть комната").toBeTruthy();
    expect(x.shots.length, `кадр ${x.id}: есть файлы`).toBeGreaterThan(0);
    for (const sh of x.shots) {
      expect(sh.url, "файл — внутри тура этого стенда").toContain(`/try/${id}/tour/photos/`);
      const g = await page.request.get(sh.thumb);
      expect(g.status(), `превью ${sh.camera} открывается`).toBe(200);
    }
    expect(new Set(x.shots.map((s) => s.camera)).size, "I05: ракурсы кадра — разные камеры").toBe(x.shots.length);
  }
  await snap(page, testInfo, "I04-pervyj-kadr");
  await snap(page, testInfo, "I05-vtoroj-rakurs");
  await snap(page, testInfo, "I06-3d-ryadom-s-foto");
});

test("I07–I10 правка комнаты: её кадр заменён без дублей, остальные комнаты не тронуты", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const id = adresZadaniya(), k = klyuchPravki(redaktor("a1"));
  await vojtiSotrudnikom(page, "a1");
  const do_ = (await foto(page.request, testInfo, "I07-do", id, k)).json;
  const komn = poKomnatam(do_);
  const komnaty = Object.keys(komn);
  test.skip(komnaty.length < 2, "нужны кадры минимум двух комнат (запись R3 на стенде)");
  const cel = komnaty[0]!;
  const res = await zapros<{ panels?: { rooms: { id: string; name: string; bbox: { w: number; d: number } }[] }[] }>(page.request, testInfo, "I07-result", "GET", `/api/trial/${id}/result?k=${k}`);
  const r = res.json.panels?.flatMap((p) => p.rooms).find((x) => x.id === cel);
  test.skip(!r, `комнаты ${cel} нет в плане`);
  const ed = await zapros<{ version: number }>(page.request, testInfo, "I07-edits", "GET", `/api/trial/${id}/edits?k=${k}`);
  const pr = await zapros(page.request, testInfo, "I07-pravka", "POST", `/api/trial/${id}/room-edit`, { data: { k, request_id: `i07-${Date.now().toString(36)}`, base_version: ed.json.version, room: cel, name: r!.name, w_cm: r!.bbox.w + 40, d_cm: r!.bbox.d, draft: false } });
  expect([200, 202], "правка принята").toContain(pr.status);
  const vide = new Set<string>();
  const sek = await zhdat(async () => {
    const f = (await foto(page.request, testInfo, "I08", id, k)).json;
    const st = f.roomPhotoStates?.find((x) => x.room === cel)?.state;
    if (st) vide.add(st);
    const novye = (poKomnatam(f)[cel] ?? []).filter((i) => !komn[cel]!.includes(i));
    return novye.length > 0;
  }, { sekund: 1500, shag: 5 });
  const posle = poKomnatam((await foto(page.request, testInfo, "I10", id, k)).json);
  obs(testInfo, "I07–I10", `${vremya()} · новый кадр комнаты ${cel} через ${sek} с; состояния по ходу: ${vide.size ? [...vide].join(" → ") : "не отдаются (Е-3)"}`);
  expect((posle[cel] ?? []).filter((i) => !komn[cel]!.includes(i)).length, "I08: заказ один — один новый кадр, дублей нет").toBe(1);
  for (const o of komnaty.slice(1)) expect(posle[o], `I10: комната ${o} — прежние кадры, без новых`).toEqual(komn[o]);
  if (vide.size) expect([...vide].some((s) => ["stale", "queued", "shooting"].includes(s)), "I07: старый кадр перестал считаться актуальным").toBe(true);
  await snap(page, testInfo, "I07-ustarevshee-foto");
  await snap(page, testInfo, "I09-novoe-foto");
  await snap(page, testInfo, "I10-neizmenennaya-komnata");
});

test("I11–I12 замена предмета: обновляются 3D и кадр (кнопка замены — экран зоны Ж)", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  await vojtiSotrudnikom(page, "a1");
  await page.goto(redaktor("a1"), { waitUntil: "networkidle" });
  const zamenit = page.getByRole("button", { name: /Заменить|Replace|Swap/i }).first();
  test.skip(!(await zamenit.count()), "кнопки замены предмета на экране нет (зона Ж не выложена)");
  await zamenit.click();
  await snap(page, testInfo, "I11-zamena-predmeta");
  await snap(page, testInfo, "I12-foto-posle-zameny");
});

test("I13–I14 у отказа есть причина словами: камера, предмет без модели", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const id = adresZadaniya(), k = klyuchPravki(redaktor("a1"));
  await vojtiSotrudnikom(page, "a1");
  const s = (await foto(page.request, testInfo, "I13", id, k)).json.status;
  const otkazy = s?.rooms.filter((x) => x.state === "refused") ?? [];
  for (const o of otkazy) {
    expect(o.code, `комната ${o.room}: код причины`).toMatch(/^[a-z_]+$/);
    expect(o.ru.length, `комната ${o.room}: причина словами по-русски`).toBeGreaterThan(5);
    expect(o.ru, "словами, а не кодом").not.toMatch(/camera_|no_model/);
  }
  const bezModeli = (s?.rooms ?? []).filter((x) => x.no_model.length > 0);
  obs(testInfo, "I13–I14", `отказов ${otkazy.length}: ${otkazy.map((o) => `${o.room}=${o.code}`).join(", ") || "нет"}; комнат с предметом без модели ${bezModeli.length}`);
  if (otkazy.length) await snap(page, testInfo, "I13-prichina-otkaza");
  if (bezModeli.length) await snap(page, testInfo, "I14-predmet-bez-modeli");
});

test("I15 после обновления страницы готовые кадры на месте", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const id = adresZadaniya(), k = klyuchPravki(redaktor("a1"));
  await vojtiSotrudnikom(page, "a1");
  const a = poKomnatam((await foto(page.request, testInfo, "I15-a", id, k)).json);
  await page.goto(redaktor("a1"), { waitUntil: "networkidle" });
  await page.reload({ waitUntil: "networkidle" });
  expect(poKomnatam((await foto(page.request, testInfo, "I15-b", id, k)).json), "готовое не пропало").toEqual(a);
  await snap(page, testInfo, "I15-foto-posle-obnovleniya");
});

test("I16 расход на кадры — в отчёте владельца (`/api/usage/admin`, зона З, волна 2)", async ({ context, baseURL }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  await vojtiAdminom(context, baseURL!);
  test.skip(true, "ручка `/api/usage/admin` (kontrakt-z § 6) в ветке a5/z177-usage ещё не написана: есть только `/api/usage/partner|agent|buyer`; события render.* читаются в L-этапе, когда ручка появится");
});
