import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import postgres from "postgres";
import { TRIAL_BASE, TRIAL_DB, TRIAL_TOKEN } from "./trial-env";

// Z4190 (план Астры №1029, «Связь с конвейером», единый пакет и правки агента): агент видит ОЖИДАНИЕ пересборки, ОБНОВЛЁННУЮ комнату и АКТУАЛЬНЫЕ фото, а остальные комнаты
// остаются как были. Путь агента — НАСТОЯЩИЕ ручки тура пробы на настоящей пустой базе (TEST_DATABASE_URL), ни одного page.route:
//   загрузка плана → воркер собирает версию 1 (гостиная + две спальни, фото ещё нет) → агент «Подтвердить планировку» (`/confirm`) → ожидание (`/rebuild-status`)
//   → воркер публикует версию 2 (автофото ставятся на все три комнаты, снимаются) → агент подтверждает ещё раз, гостиная правится (новый диван) → ожидание,
//   повторное подтверждение «занято», повтор того же запроса — та же пересборка → воркер публикует версию 3 (`cause: edit_room`, `affectedRooms: ["living"]`)
//   → агент видит: версия 3, гостиная с новым диваном, спальни байт в байт как в версии 2, фото поставлено ТОЛЬКО на гостиную, прежние кадры на месте, новый кадр добавлен.
// Подменены два внешних звена, которых в CI нет: воркер пересборки (модель не запускается — его ответы берут настоящие `claim` → `publish`) и заказ снимка сервисом кадров
// (строка заказа пишется в базу так, как её пишет `askPhoto`; готовность кадра — НАСТОЯЩАЯ ручка воркера `POST /api/trial/worker/<id>/photo`).
// ЧЕГО ЗДЕСЬ НЕТ: настоящего отрисованного тура (DEMO_DIR — заглушка витрины), снимка кадров ПО ЭКРАНУ (проверка — по ответам ручек, которыми пользуется страница тура:
// `rebuild-status`, `bundle`, `photos`), денег: резерв, списание и возврат — механизм №3 (№1026, его проверки — в tests/unit). Запускать одним файлом (workers=1):
// `claim` берёт любую очередь базы. Без TEST_DATABASE_URL — пропуск.
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");
test.describe.configure({ mode: "serial", timeout: 90_000 });

const BASE = TRIAL_BASE;
const FIXTURE = path.join(process.cwd(), "tests/fixtures/trial-result-A.json");
const SHEET = path.join(process.cwd(), "tests/fixtures/trial-ask-sheet.jpg");
const AUTH = { Authorization: `Bearer ${TRIAL_TOKEN}` };
const sha = (s: string) => createHash("sha256").update(s, "utf8").digest("hex");
const ip = () => `10.29.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}`;
let pg: ReturnType<typeof postgres>;

// Настоящий JPEG по первым байтам (ручка готового фото проверяет их), тело — любое, но ≥ 100 знаков base64.
const jpeg = (tag: string) => Buffer.concat([Buffer.from([0xff, 0xd8, 0xff, 0xe0, 0x00, 0x10, 0x4a, 0x46, 0x49, 0x46, 0x00]), Buffer.from(tag.padEnd(200, "."))]).toString("base64");

// Сцена тура: гостиная и две спальни (у всех доверие к размерам и кадры), `sofa` — диван гостиной (его и меняет правка агента).
const geo = { w: 400, d: 300, title: "Комната", openings: [], radiators: [] };
const ROOMS = [["living", "living", 20], ["bedroom-1", "bedroom", 12], ["bedroom-2", "bedroom", 15]] as const;
const OLD_SOFA = "1_divan-vanya", NEW_SOFA = "7_divan-lars";
const cams = (x: number) => [{ name: "C1", x, y: 20, rot: 136, fov: 90, pose: 3, pshift: 0.005 }, { name: "C2", x: x + 100, y: 200, rot: -40, fov: 84, pose: 3 }];
const item = (role: string, msid: string, x: number) => ({ role, x, y: 50, rot: 0, w: 200, d: 90, h: 80, sku: { msid } });
function scene(id: string, sofa: string, rev: number): string {
  return JSON.stringify({
    trial: { job_id: id, rev, panels: [{ id: "p0", title: "", rooms: ROOMS.map(([r, k, a], i) => ({ id: r, src_id: `s-${r}`, name: r, kind: k, areaM2: a, bbox: { x: i * 400, y: 0, w: 400, d: 300 }, contour: [], flags: [] })), openings: [] }] },
    room: geo, rooms_geo: Object.fromEntries(ROOMS.map(([r]) => [r, geo])),
    apartment_rooms: ROOMS.map(([r, kind]) => ({ id: r, kind, furniture_state: "ready", furniture_text: null, photo_ok: true })),
    variants: ROOMS.map(([r]) => ({ id: `${r}-scandi`, room_id: r, style: "scandi", style_id: "scandi", title: "scandi", pending: false, furniture_state: "ready", cams: cams(10), room_size: { w: 400, d: 300 },
      items: [item("диван", r === "living" ? sofa : `1_${r}`, 100), item("стол", `2_${r}`, 300)], decor: [] })),
    feeds: {}, rules: {}, quiz: { questions: [{ id: "style" }] },
  });
}

type Lease = { id: string; attempt: number; leaseToken: string };
type RbLease = Lease & { kind: string; baseVersion: number };
type Status = { ok: true; version: number; rebuild: { id: string; kind: string; status: string; error: string | null; rooms: Record<string, string>; done: number; total: number } | null };
type Shot = { id: string; room_id: string; stateId: string; shots: { camera: string; url: string }[] };

test.beforeAll(async () => {
  pg = postgres(TRIAL_DB!, { max: 2, onnotice: () => undefined });
  const dir = path.join(process.cwd(), "db/init");
  await pg.begin(async (tx) => {
    await tx`select pg_advisory_xact_lock(2026110999)`;
    for (const f of (await fs.readdir(dir)).filter((n) => /^\d{3}-.*\.sql$/.test(n)).sort()) await tx.unsafe(await fs.readFile(path.join(dir, f), "utf8"));
  });
  // хвосты прошлых прогонов (чужие ждущие задания и пересборки общей базы) не должны попасть воркеру этого файла раньше своего
  await pg`update trial_jobs set status = 'cancelled', finished_at = now(), lease_until = null where status in ('queued', 'running')`;
  await pg`update trial_rebuilds set status = 'failed', error_code = 'cancelled', finished_at = now(), lease_until = null where status in ('queued', 'running')`;
});
test.afterAll(async () => { await pg?.end(); });

async function upload(page: Page): Promise<{ id: string; k: string }> {
  await page.setExtraHTTPHeaders({ "x-forwarded-for": ip() });
  await page.goto(`${BASE}/try?lang=ru`);
  await page.locator('input[type="file"]').setInputFiles({ name: "plan-Z.jpg", mimeType: "image/jpeg", buffer: await fs.readFile(SHEET) });
  await page.getByTestId("try-listing").evaluate((el, v) => { (el as HTMLInputElement).value = v; }, "без размеров");
  await page.locator("form").getByRole("button", { name: "Построить 3D" }).click();
  await page.waitForURL(new RegExp(`/try/[A-Za-z0-9_-]{22}\\?k=[A-Za-z0-9_-]{22}&lang=ru$`), { timeout: 15_000 });
  const u = new URL(page.url());
  return { id: u.pathname.split("/").pop()!, k: u.searchParams.get("k")! };
}
/** Готовый тур версии 1 (три комнаты, фото ещё нет): воркер берёт задание, кладёт данные страницы и результат. */
async function readyTour(page: Page, request: APIRequestContext): Promise<{ id: string; k: string }> {
  const { id, k } = await upload(page);
  const cl = await request.post(`${BASE}/api/trial/worker/claim`, { headers: AUTH, data: { workerId: "e2e-1029", version: "e2e" } });
  expect(cl.status()).toBe(200);
  const job = ((await cl.json()) as { job: Lease | null }).job;
  expect(job?.id).toBe(id);
  const lease = { id, attempt: job!.attempt, leaseToken: job!.leaseToken };
  const v1 = scene(id, OLD_SOFA, 1);
  const pub = await request.post(`${BASE}/api/trial/worker/bundle`, { headers: AUTH, data: { ...lease, bundle: v1, sha256: sha(v1) } });
  expect(pub.status(), await pub.text()).toBe(200);
  const fin = await request.post(`${BASE}/api/trial/worker/result`, { headers: AUTH, data: { ...lease, result: JSON.parse(await fs.readFile(FIXTURE, "utf8")), spentUsd: 0.04 } });
  expect(fin.status(), await fin.text()).toBe(200);
  return { id, k };
}

const confirm = (request: APIRequestContext, id: string, k: string, rid: string, base: number, roomsOk: string[] = []) =>
  request.post(`${BASE}/api/trial/${id}/confirm`, { data: { k, request_id: rid, base_version: base, rooms_ok: roomsOk } });
const statusOf = async (request: APIRequestContext, id: string, k: string): Promise<Status> => {
  const r = await request.get(`${BASE}/api/trial/${id}/rebuild-status?k=${k}`);
  expect(r.status()).toBe(200);
  return (await r.json()) as Status;
};
const photosOf = async (request: APIRequestContext, id: string, k: string) => {
  const r = await request.get(`${BASE}/api/trial/${id}/photos?k=${k}`);
  expect(r.status(), await r.text()).toBe(200);
  return (await r.json()) as { ok: true; shots: Shot[]; pending: number };
};
const bundleOf = async (request: APIRequestContext, id: string): Promise<{ text: string; version: number; variants: { room_id: string; items: { sku: { msid: string } }[] }[] }> => {
  const r = await request.get(`${BASE}/api/trial/${id}/bundle`, { headers: AUTH });
  expect(r.status()).toBe(200);
  const text = await r.text();
  const j = JSON.parse(text) as { variants: { room_id: string; items: { sku: { msid: string } }[] }[]; trial: { rev: number } };
  return { text, version: j.trial.rev, variants: j.variants };
};
/** Воркер пересборки: взять ждущую строку этого задания (чужие гасим — `claim` берёт любую очередь базы). */
async function claimRebuild(request: APIRequestContext, id: string): Promise<RbLease> {
  await pg`update trial_rebuilds set status = 'failed', error_code = 'internal', finished_at = now() where job_id <> ${id} and status in ('queued', 'running')`;
  const cl = await request.post(`${BASE}/api/trial/worker/claim`, { headers: AUTH, data: { workerId: "e2e-1029", version: "e2e", rebuilds: true, edit: true } });
  expect(cl.status()).toBe(200);
  const got = ((await cl.json()) as { rebuild: (RbLease & { jobId: string }) | null }).rebuild;
  expect(got, "воркер должен взять поставленную пересборку").not.toBeNull();
  expect(got!.jobId).toBe(id);
  return got!;
}
const publishRebuild = (request: APIRequestContext, l: RbLease, id: string, bundle: string, extra: Record<string, unknown> = {}) =>
  request.post(`${BASE}/api/trial/worker/rebuild/publish`, { headers: AUTH,
    data: { id: l.id, attempt: l.attempt, leaseToken: l.leaseToken, jobId: id, bundle, sha256: sha(bundle), ...extra } });
const tasksOf = (id: string) => pg`select t.id, t.room_id, t.status, b.bundle_version, t.photo_id from trial_photo_tasks t join trial_photo_batches b on b.id = t.batch_id
  where t.job_id = ${id} order by b.bundle_version, t.ord`;

/** Сервис кадров взял задачу: строка заказа (как её пишет `askPhoto`) и задача → `ordered`; затем НАСТОЯЩАЯ ручка воркера отдаёт кадры. */
async function shoot(request: APIRequestContext, id: string, taskId: string, room: string, state: string): Promise<void> {
  const photo = `ph-${taskId}`.slice(0, 40), draft = `dj-${taskId}`.slice(0, 60);
  await pg`insert into trial_photos (id, job_id, room_id, draft_job, status, source, state_id, variant_id, style, quality, cams)
    values (${photo}, ${id}, ${room}, ${draft}, 'working', 'auto', ${state}, ${room + "-scandi"}, 'scandi', 'realistic', ${JSON.stringify(cams(10))}::text::jsonb)`;
  await pg`update trial_photo_tasks set status = 'ordered', photo_id = ${photo}, state_id = ${state} where id = ${taskId}`;
  const r = await request.post(`${BASE}/api/trial/worker/${id}/photo`, { headers: AUTH,
    data: { draft_job: draft, status: "done", shots: [{ camera: "C1", img: jpeg(draft + "C1"), thumb: jpeg(draft + "t1") }, { camera: "C2", img: jpeg(draft + "C2"), thumb: jpeg(draft + "t2") }] } });
  expect(r.status(), await r.text()).toBe(200);
}

test("агент подтверждает планировку: видит ожидание, потом версию 2 и фото всех трёх комнат", async ({ page, request }) => {
  const { id, k } = await readyTour(page, request);
  expect((await statusOf(request, id, k)).rebuild, "до подтверждения пересборок нет").toBeNull();
  const c = await confirm(request, id, k, `e2e-c1-${id.slice(0, 8)}`, 1);
  expect(c.status(), await c.text()).toBe(202);
  const waiting = await statusOf(request, id, k);
  expect(waiting.version, "страница ещё на версии 1").toBe(1);
  expect(waiting.rebuild).toMatchObject({ kind: "edit", status: "queued", error: null });
  const l = await claimRebuild(request, id);
  expect(l.baseVersion).toBe(1);
  expect((await statusOf(request, id, k)).rebuild).toMatchObject({ status: "running" });
  const pub = await publishRebuild(request, l, id, scene(id, OLD_SOFA, 2));
  expect(pub.status(), await pub.text()).toBe(200);
  const done = await statusOf(request, id, k);
  expect(done.version, "версия страницы выросла").toBeGreaterThan(1);
  expect(done.rebuild).toMatchObject({ status: "done", error: null });
  expect((await bundleOf(request, id)).version, "страница отдаёт собранные данные (метка rev 2)").toBe(2);
  // автофото поставлены на все три комнаты этой версии; кадров ещё нет, «фото готовится» — только когда сервис кадров взял заказ
  const t2 = await tasksOf(id);
  expect(t2.map((t) => [t.room_id, t.bundle_version]).sort()).toEqual([["bedroom-1", done.version], ["bedroom-2", done.version], ["living", done.version]]);
  expect(await photosOf(request, id, k)).toMatchObject({ shots: [], pending: 0 });
  for (const t of t2) await shoot(request, id, t.id as string, t.room_id as string, "st-1");
  const after = await photosOf(request, id, k);
  expect(after.pending, "все кадры готовы — «фото готовится» нет").toBe(0);
  expect(after.shots.map((s) => s.room_id).sort()).toEqual(["bedroom-1", "bedroom-2", "living"]);
  for (const s of after.shots) expect(s.shots.map((x) => x.camera)).toEqual(["C1", "C2"]);
  expect((await tasksOf(id)).map((t) => t.status)).toEqual(["done", "done", "done"]);
});

test("агент правит гостиную: ожидание без лишней пересборки, обновлённая гостиная, спальни и их фото не тронуты, фото только на гостиную", async ({ page, request }) => {
  const { id, k } = await readyTour(page, request);
  // версия 2 и три снятые комнаты — исходное состояние правки
  expect((await confirm(request, id, k, `e2e-c1-${id.slice(0, 8)}`, 1)).status()).toBe(202);
  const l2 = await claimRebuild(request, id);
  expect((await publishRebuild(request, l2, id, scene(id, OLD_SOFA, 2))).status()).toBe(200);
  const vA = (await statusOf(request, id, k)).version;
  expect(vA).toBeGreaterThan(1);
  for (const t of await tasksOf(id)) await shoot(request, id, t.id as string, t.room_id as string, "st-1");
  const before = await photosOf(request, id, k);
  expect(before.shots).toHaveLength(3);
  const v2 = await bundleOf(request, id);
  const bedroomsBefore = v2.variants.filter((v) => v.room_id !== "living");
  expect(v2.variants.find((v) => v.room_id === "living")!.items[0]!.sku.msid).toBe(OLD_SOFA);

  // правка: подтверждение над версией 2, гостиная с галочкой «размеры верны» → ожидание по гостиной
  const rid = `e2e-c2-${id.slice(0, 8)}`;
  const draft = await request.post(`${BASE}/api/trial/${id}/room-edit`, { data: { k, request_id: `e2e-e1-${id.slice(0, 8)}`, base_version: vA, room: "living", name: "Гостиная", w_cm: 480, d_cm: 300, draft: true } });
  expect(draft.status(), await draft.text()).toBe(200);
  const c = await confirm(request, id, k, rid, vA, ["living"]);
  expect(c.status(), await c.text()).toBe(202);
  const rbId = ((await c.json()) as { rebuild: { id: string } }).rebuild.id;
  const waiting = await statusOf(request, id, k);
  expect(waiting.version, "пока идёт пересборка, страница на прежней версии").toBe(vA);
  expect(waiting.rebuild).toMatchObject({ id: rbId, kind: "edit", status: "queued", error: null });
  expect(Object.keys(waiting.rebuild!.rooms), "в ожидании — только гостиная, спален в пересборке нет").toEqual(["living"]);
  expect((await photosOf(request, id, k)).shots, "пока ждём, прежние кадры остаются на месте").toHaveLength(3);
  const again = await confirm(request, id, k, rid, vA, ["living"]);
  expect(await again.json(), "повтор того же нажатия — та же пересборка, не вторая").toMatchObject({ ok: true, repeated: true, rebuild: { id: rbId } });
  const busy = await confirm(request, id, k, `e2e-c3-${id.slice(0, 8)}`, vA, ["living"]);
  expect([busy.status(), ((await busy.json()) as { error: string }).error], "пока пересборка идёт, новое подтверждение не принимается").toEqual([409, "busy"]);
  expect((await pg`select count(*)::int as n from trial_rebuilds where job_id = ${id} and status in ('queued', 'running')`)[0]!.n).toBe(1);

  // воркер собрал: гостиная с новым диваном, спальни те же
  const l3 = await claimRebuild(request, id);
  expect(l3).toMatchObject({ id: rbId, baseVersion: vA });
  expect((await statusOf(request, id, k)).rebuild).toMatchObject({ id: rbId, status: "running" });
  const v3text = scene(id, NEW_SOFA, 3);
  const pub = await publishRebuild(request, l3, id, v3text, { cause: "edit_room", affectedRooms: ["living"] });
  expect(pub.status(), await pub.text()).toBe(200);
  const done = await statusOf(request, id, k);
  expect(done.version, "версия выросла").toBeGreaterThan(vA);
  const vB = done.version;
  expect(done.rebuild).toMatchObject({ id: rbId, status: "done", error: null });
  const v3 = await bundleOf(request, id);
  expect(v3.version, "страница отдаёт собранные данные (метка rev 3)").toBe(3);
  expect(v3.variants.find((v) => v.room_id === "living")!.items[0]!.sku.msid, "гостиная обновлена").toBe(NEW_SOFA);
  expect(v3.variants.filter((v) => v.room_id !== "living"), "спальни байт в байт как в версии 2").toEqual(bedroomsBefore);
  expect(JSON.stringify(v3.variants.filter((v) => v.room_id !== "living"))).toBe(JSON.stringify(bedroomsBefore));

  // фото: новая задача ровно на гостиную; спальни со своими прежними
  const all = await tasksOf(id);
  expect(all.filter((t) => t.bundle_version === vB).map((t) => t.room_id), "на новую версию фото поставлено только на гостиную").toEqual(["living"]);
  expect(all.filter((t) => t.bundle_version === vA).map((t) => [t.room_id, t.status]).sort()).toEqual([["bedroom-1", "done"], ["bedroom-2", "done"], ["living", "done"]]);
  expect((await photosOf(request, id, k)).shots.map((s) => s.id).sort(), "до съёмки новой гостиной — те же три кадра").toEqual(before.shots.map((s) => s.id).sort());
  const fresh = all.find((t) => t.bundle_version === vB)!;
  await shoot(request, id, fresh.id as string, "living", "st-2");
  const end = await photosOf(request, id, k);
  expect(end.pending).toBe(0);
  expect(end.shots).toHaveLength(4);
  const living = end.shots.filter((s) => s.room_id === "living");
  expect(living.map((s) => s.stateId), "у гостиной старый кадр и новый, новый — последний").toEqual(["st-1", "st-2"]);
  for (const r of ["bedroom-1", "bedroom-2"]) {
    expect(end.shots.filter((s) => s.room_id === r).map((s) => s.id), `кадры ${r} те же, что до правки`).toEqual(before.shots.filter((s) => s.room_id === r).map((s) => s.id));
  }
  expect((await tasksOf(id)).map((t) => t.status)).toEqual(["done", "done", "done", "done"]);
});

test("пересборка не удалась: агент видит ошибку, версия и фото прежние, подтвердить можно снова", async ({ page, request }) => {
  const { id, k } = await readyTour(page, request);
  expect((await confirm(request, id, k, `e2e-c1-${id.slice(0, 8)}`, 1)).status()).toBe(202);
  const l = await claimRebuild(request, id);
  const f = await request.post(`${BASE}/api/trial/worker/rebuild/fail`, { headers: AUTH, data: { id: l.id, attempt: l.attempt, leaseToken: l.leaseToken, code: "no_match", retryable: false, detail: "e2e 1029" } });
  expect(f.status(), await f.text()).toBe(200);
  const st = await statusOf(request, id, k);
  expect(st.version, "рабочая версия та же").toBe(1);
  expect(st.rebuild).toMatchObject({ status: "failed", error: "no_match" });
  expect((await bundleOf(request, id)).version).toBe(1);
  expect(await tasksOf(id), "фото не поставлены").toHaveLength(0);
  expect(await photosOf(request, id, k)).toMatchObject({ shots: [], pending: 0 });
  const retry = await confirm(request, id, k, `e2e-c2-${id.slice(0, 8)}`, 1);
  expect(retry.status(), "после сбоя подтверждение принимается снова").toBe(202);
});
