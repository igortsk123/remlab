import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { sql } from "drizzle-orm";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { bundleOf } from "./_trial-bundle-db";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z4212 (план Астры №1063, «Связь с конвейером», автозамена снятого товара; правило TG 2000): замена товара в готовом туре — бесплатное продолжение обработки.
// Успешная, повторная, неудачная и восстановленная замена не меняют пакет партнёра, резерв и закрытые финансовые итоги. НАСТОЯЩАЯ пустая Postgres
// (TEST_DATABASE_URL), гоняется только при ней.
//
// ЧТО ЗДЕСЬ «ЗАМЕНА». Кода замены (запрос 1054, итог 1056 от №5) в main ещё нет, поэтому, как в Z4206/Z4207, замена — подтверждённая пересборка вида `edit`
// (`progress.confirm`) через ту же очередь и ту же публикацию (`claimRebuild` → `publishRebuild`, причина `cause: "replacement"`); «проверка не прошла» — сбой воркера
// `failRebuild` (коды `no_match`, `internal`, `regress`); «восстановленная» — аренда воркера истекла, пересборку взял другой воркер (вторая попытка), а прежний
// опоздал (`lease_lost`); попытки кончились — `exhaustRebuilds`. Когда появятся 1054/1056, файл дополнить проходом через них.
// ЧТО ЗНАЧИТ «НЕ МЕНЯЕТ». До и после каждого шага снимается одно и то же: весь журнал пакета партнёра (`partner_limit_ledger`: строки, суммы, задания), строка задания
// в сводке денег (`usage_money_v`: резервы, списания, возвраты) и `limitView` (остаток, всего пополнено, в резерве). Три вида задания: «открытое» (резерв есть,
// расчёта ещё нет — резерв остаётся открытым: расчёт делает только итог самой планировки), «списанное» (charge) и «возвращённое» (refund, мебели нет) — закрытые итоги.
// Расчёт повторно (`settleSql`, его гоняет и таймер) после замены закрытый итог не меняет. Задание без партнёра (обычный /try) журнала не касается вовсе.
// ЧЕГО ЗДЕСЬ НЕТ: самой постановки замены и проверки размещения (№5), сервиса кадров, открытия страницы тура по HTTP, суточного потолка и продления срока.

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `replacement-no-charge-${process.pid}`);
const sha = (s: string) => createHash("sha256").update(s, "utf8").digest("hex");
const CAUSE = "replacement";
const PIN_OK = async (): Promise<"exists"> => "exists";

// Сцена тура: гостиная + две спальни, мебель и ракурсы есть; `sofa` — товар в гостиной (его и заменяют).
const geo = { w: 400, d: 300, title: "Комната", openings: [], radiators: [] };
const cams = (x: number) => [{ name: "C1", x, y: 20, rot: 136, fov: 90, pose: 3, pshift: 0.005 }, { name: "C2", x: x + 100, y: 200, rot: -40, fov: 84, pose: 3 }];
const item = (role: string, msid: string, x: number) => ({ role, x, y: 50, rot: 0, w: 200, d: 90, h: 80, sku: { msid, sid: msid } });
const ROOMS = [["living", "living", 20], ["bedroom-1", "bedroom", 12], ["bedroom-2", "bedroom", 15]] as const;
const scene = (id: string, sofa: string): string => JSON.stringify(bundleOf(id, {
  rooms_geo: Object.fromEntries(ROOMS.map(([r]) => [r, geo])),
  apartment_rooms: ROOMS.map(([r, kind]) => ({ id: r, kind, furniture_state: "ready", photo_ok: true })),
  variants: ROOMS.map(([r]) => ({ id: `${r}-scandi`, room_id: r, style: "scandi", style_id: "scandi", title: "scandi", cams: cams(10), room_size: { w: 400, d: 300 },
    items: [item("диван", r === "living" ? sofa : `1_${r}`, 100), item("стол", `2_${r}`, 300)], decor: [] })),
  trial: { job_id: id, panels: [{ id: "p0", title: "", rooms: ROOMS.map(([r, k, a], i) => ({ id: r, src_id: `s-${r}`, name: r, kind: k, areaM2: a, bbox: { x: i * 400, y: 0, w: 400, d: 300 }, contour: [], flags: [] })), openings: [] }] },
}));
const OLD_SOFA = "1_divan-vanya", NEW_SOFA = "7_divan-lars", THIRD_SOFA = "8_divan-olof";

let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let tok: typeof import("@/lib/token");
let W: typeof import("@/lib/trial/repo-rebuild-worker");
let bundles: typeof import("@/lib/trial/bundle");
let S: typeof import("@/lib/partner-api/settle");
let LIM: typeof import("@/lib/partner-api/limit");
let D: typeof import("@/lib/db");
let seq = 0;
const made: string[] = [];
const saved: Record<string, string | undefined> = {};

type Lease = { id: string; attempt: number; leaseToken: string; jobId: string; baseVersion: number };
type State = "open" | "charged" | "refunded";
const STATES: State[] = ["open", "charged", "refunded"];

/** Готовый тур партнёра: пакет +10 (test), резерв −1; `charged` — итог «мебель есть» → расчёт пишет charge 0; `refunded` — «мебели нет» → refund +1; `open` — расчёта ещё нет. */
async function tour(state: State | "no-partner"): Promise<{ id: string; partner: string | null }> {
  const id = tok.randomToken();
  made.push(id);
  const partner = state === "no-partner" ? null : `z4212-${Date.now().toString(36)}${++seq}`;
  if (partner) {
    await pg`insert into partners (id, name, mode) values (${partner}, ${"Партнёр " + partner}, 'test')`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${partner}, 'test', 10)`;
  }
  const v1 = scene(id, OLD_SOFA);
  const mark = state === "charged" ? S.WITH_FURNITURE : state === "refunded" ? S.NO_FURNITURE : null;
  await pg`insert into trial_jobs (id, status, stage, input_mime, input_bytes, edit_key_hash, bundle_version, result_version, bundle_hash, partner_id, error_code)
    values (${id}, 'done', 'done', 'image/png', 100, ${sha("key-" + id)}, 1, 1, ${sha(v1)}, ${partner}, ${mark})`;
  await bundles.writeBundle(DIR, id, 1, v1);
  if (partner) {
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${partner}, 'reserve', -1, ${id})`;
    if (state !== "open") await settle(id);
  }
  return { id, partner };
}
/** Расчёт задания — настоящий `settleSql` (его же гоняют смены статуса и таймер). */
const settle = async (id: string) => { await D.db().execute(S.settleSql(sql`${id}`)); };
/** Что считаем «деньгами» партнёра: журнал, сводка по заданиям и вид пакета. Сравнивается до и после каждого шага замены. */
async function money(partner: string) {
  const v = await LIM.limitView(partner);
  return {
    ledger: await pg`select kind, qty, job_id, note from partner_limit_ledger where partner_id = ${partner} order by id`,
    jobs: await pg`select job_id, reserves, charges, refunds from usage_money_v where partner_id = ${partner} order by job_id`,
    view: { remaining: v!.remaining, total: v!.total, reserved: v!.reserved },
  };
}
const kinds = async (partner: string) => (await pg`select kind from partner_limit_ledger where partner_id = ${partner} order by id`).map((r) => r.kind as string);
/** Поставить в очередь подтверждённую пересборку `edit` и взять её воркером (чужие ждущие пересборки общей базы перед взятием гасятся). */
async function queue(id: string, base: number): Promise<Lease> {
  const rb = tok.randomToken();
  await pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind, progress) values (${rb}, ${id}, ${"req-" + rb.slice(0, 12)}, '[]'::jsonb, ${base}, 'edit', '{"confirm": true}'::jsonb)`;
  return take(id);
}
async function take(id: string): Promise<Lease> {
  await pg`update trial_rebuilds set status = 'failed', error_code = 'internal', finished_at = now()
    where job_id <> ${id} and (status = 'queued' or (status = 'running' and lease_until < now()))`;
  const g = await W.claimRebuild(`w-${tok.randomToken().slice(0, 6)}`, { edit: true }, DIR);
  expect(g, "воркер должен взять поставленную пересборку").not.toBeNull();
  expect(g!.jobId).toBe(id);
  return { id: g!.id, attempt: g!.attempt, leaseToken: g!.leaseToken, jobId: id, baseVersion: g!.baseVersion };
}
/** Срок аренды воркера вышел (воркер пропал), а пересборку ещё никто не перехватил. */
const expireLease = (l: Lease) => pg`update trial_rebuilds set lease_until = now() - interval '1 minute' where id = ${l.id}`;
const publish = (l: Lease, text: string) =>
  W.publishRebuild({ id: l.id, attempt: l.attempt, leaseToken: l.leaseToken, jobId: l.jobId, cause: CAUSE }, text, sha(text), DIR, PIN_OK);
const fail = (l: Lease, code: "internal" | "no_match" | "regress" = "no_match", retryable = false) =>
  W.failRebuild({ id: l.id, attempt: l.attempt, leaseToken: l.leaseToken, code, retryable, spentUsd: 0 } as Parameters<typeof W.failRebuild>[0]);
const jobRow = async (id: string) => (await pg`select status, bundle_version, result_version, bundle_hash, partner_id from trial_jobs where id = ${id}`)[0]!;
const rebuildRow = async (rb: string) => (await pg`select status, error_code, result_version from trial_rebuilds where id = ${rb}`)[0]!;

describe.skipIf(!URL)("замена товара бесплатная: пакет, резерв и закрытые итоги не меняются (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    // без партнёрского API и режима Этажей: воркер «try» берёт и партнёрские задания, автофото ставит по старому правилу
    for (const k of ["PARTNER_API", "TRY_LOGIN", "TRIAL_READER"] as const) { saved[k] = process.env[k]; delete process.env[k]; }
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) {
        await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
      }
    });
    await fs.mkdir(DIR, { recursive: true });
    tok = await import("@/lib/token");
    W = await import("@/lib/trial/repo-rebuild-worker");
    bundles = await import("@/lib/trial/bundle");
    S = await import("@/lib/partner-api/settle");
    LIM = await import("@/lib/partner-api/limit");
    D = await import("@/lib/db");
  }, TRIAL_DB_LOCK_WAIT_MS);

  afterAll(async () => {
    // фото-задачи этого файла не должны занять суточный потолок автофото соседним файлам
    if (made.length) {
      await pg`delete from trial_photo_tasks where job_id in ${pg(made)}`.catch(() => undefined);
      await pg`delete from trial_photo_batches where job_id in ${pg(made)}`.catch(() => undefined);
    }
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true });
    delete process.env.DATABASE_URL;
    delete process.env.TRIAL_DIR;
    for (const [k, v] of Object.entries(saved)) { if (v === undefined) delete process.env[k]; else process.env[k] = v; }
  });

  it("исходное состояние трёх видов задания: открытое — резерв без расчёта; списанное — charge 0; возвращённое — refund +1 (точка отсчёта остальных проверок)", async () => {
    const open = await tour("open");
    expect(await kinds(open.partner!)).toEqual(["test", "reserve"]);
    expect((await money(open.partner!)).view).toEqual({ remaining: 9, total: 10, reserved: 1 });
    const charged = await tour("charged");
    expect(await kinds(charged.partner!)).toEqual(["test", "reserve", "charge"]);
    expect((await money(charged.partner!)).view).toEqual({ remaining: 9, total: 10, reserved: 0 });
    const refunded = await tour("refunded");
    expect(await kinds(refunded.partner!)).toEqual(["test", "reserve", "refund"]);
    expect((await money(refunded.partner!)).view).toEqual({ remaining: 10, total: 10, reserved: 0 });
  });

  it.each(STATES)("успешная замена (%s задание): новая версия с новым диваном, а журнал пакета, резерв и итоги прежние; повторный расчёт итог не меняет", async (state) => {
    const { id, partner } = await tour(state);
    const before = await money(partner!);
    const l = await queue(id, 1);
    const v2 = scene(id, NEW_SOFA);
    expect(await publish(l, v2)).toMatchObject({ version: 2, repeated: false });
    expect(await jobRow(id)).toMatchObject({ status: "done", bundle_version: 2, result_version: 2, bundle_hash: sha(v2), partner_id: partner });
    expect(await money(partner!), "замена не пишет в журнал и не двигает ни остаток, ни резерв").toEqual(before);
    if (state !== "open") {
      await settle(id);                                                  // таймер расчёта пришёл после замены: закрытый итог тот же
      expect(await money(partner!)).toEqual(before);
    }
  });

  it.each(STATES)("повторная замена (%s задание): тот же результат повторно — версия та же, новый товар в третий раз — версия 3; журнал прежний на каждом шаге", async (state) => {
    const { id, partner } = await tour(state);
    const before = await money(partner!);
    expect(await publish(await queue(id, 1), scene(id, NEW_SOFA))).toMatchObject({ version: 2, repeated: false });
    expect(await money(partner!)).toEqual(before);
    expect(await publish(await queue(id, 2), scene(id, NEW_SOFA)), "те же байты: версия не растёт").toMatchObject({ version: 2, repeated: true });
    expect(await money(partner!)).toEqual(before);
    expect(await publish(await queue(id, 2), scene(id, THIRD_SOFA))).toMatchObject({ version: 3, repeated: false });
    expect(await money(partner!)).toEqual(before);
    if (state !== "open") {
      await settle(id);
      expect(await money(partner!)).toEqual(before);
    }
  });

  it.each(STATES)("неудачная замена (%s задание): «нет подходящего», сбой и «хуже прежнего» — версия прежняя, журнал прежний; после повторяемого сбоя замена снова берётся", async (state) => {
    const { id, partner } = await tour(state);
    const before = await money(partner!);
    const a = await queue(id, 1);
    expect(await fail(a, "no_match")).toBe("failed");
    expect(await rebuildRow(a.id)).toMatchObject({ status: "failed", error_code: "no_match" });
    expect(await money(partner!)).toEqual(before);
    const b = await queue(id, 1);
    expect(await fail(b, "internal", true), "повторяемый сбой — снова в очередь").toBe("queued");
    expect(await money(partner!)).toEqual(before);
    const c = await take(id);
    expect(c.id).toBe(b.id);
    expect(await fail(c, "regress")).toBe("failed");
    expect(await money(partner!)).toEqual(before);
    expect(await jobRow(id)).toMatchObject({ status: "done", bundle_version: 1, result_version: 1, bundle_hash: sha(scene(id, OLD_SOFA)) });
    if (state !== "open") {
      await settle(id);
      expect(await money(partner!)).toEqual(before);
    }
  });

  it.each(STATES)("восстановленная замена (%s задание): воркер пропал, вторая попытка довела до конца, опоздавший прежний получает lease_lost; журнал прежний на каждом шаге", async (state) => {
    const { id, partner } = await tour(state);
    const before = await money(partner!);
    const first = await queue(id, 1);
    expect(first.attempt).toBe(1);
    await expireLease(first);
    const second = await take(id);
    expect(second).toMatchObject({ id: first.id, attempt: 2 });
    expect(await money(partner!), "перехват просроченной аренды журнал не трогает").toEqual(before);
    const late = scene(id, THIRD_SOFA);
    expect(await publish(first, late), "прежний воркер со старым токеном опоздал").toBe("lease_lost");
    expect(await jobRow(id)).toMatchObject({ bundle_version: 1, result_version: 1 });
    expect(await money(partner!)).toEqual(before);
    expect(await publish(second, scene(id, NEW_SOFA))).toMatchObject({ version: 2, repeated: false });
    expect(await rebuildRow(second.id)).toMatchObject({ status: "done", result_version: 2 });
    expect(await money(partner!)).toEqual(before);
    if (state !== "open") {
      await settle(id);
      expect(await money(partner!)).toEqual(before);
    }
  });

  it.each(STATES)("замена не восстановилась (%s задание): обе попытки потеряли аренду — строка failed/lease_lost, версия прежняя, журнал прежний; новая замена после этого проходит", async (state) => {
    const { id, partner } = await tour(state);
    const before = await money(partner!);
    const a1 = await queue(id, 1);
    await expireLease(a1);
    const a2 = await take(id);
    expect(a2.attempt).toBe(2);
    await expireLease(a2);
    await pg`update trial_rebuilds set status = 'failed', error_code = 'internal', finished_at = now()
      where job_id <> ${id} and (status = 'queued' or (status = 'running' and lease_until < now()))`;
    expect(await W.claimRebuild("w-exhaust", { edit: true }, DIR), "попыток не осталось — брать нечего").toBeNull();
    expect(await rebuildRow(a1.id)).toMatchObject({ status: "failed", error_code: "lease_lost" });
    expect(await jobRow(id)).toMatchObject({ bundle_version: 1, result_version: 1 });
    expect(await money(partner!)).toEqual(before);
    expect(await publish(await queue(id, 1), scene(id, NEW_SOFA))).toMatchObject({ version: 2, repeated: false });
    expect(await money(partner!)).toEqual(before);
  });

  it("закрытый итог не переворачивается: списанное остаётся charge 0, возвращённое — refund +1 после любой замены и повторных расчётов", async () => {
    const charged = await tour("charged");
    const refunded = await tour("refunded");
    for (const t of [charged, refunded]) {
      expect(await publish(await queue(t.id, 1), scene(t.id, NEW_SOFA))).toMatchObject({ version: 2 });
      await settle(t.id);
      await settle(t.id);
    }
    expect(await kinds(charged.partner!)).toEqual(["test", "reserve", "charge"]);
    expect(await kinds(refunded.partner!)).toEqual(["test", "reserve", "refund"]);
    expect((await money(charged.partner!)).view).toEqual({ remaining: 9, total: 10, reserved: 0 });
    expect((await money(refunded.partner!)).view).toEqual({ remaining: 10, total: 10, reserved: 0 });
  });

  it("резерв открытого задания остаётся открытым после замены: «в резерве» 1, остаток 9; его закрывает только расчёт итога планировки (charge), а не замена", async () => {
    const { id, partner } = await tour("open");
    expect(await publish(await queue(id, 1), scene(id, NEW_SOFA))).toMatchObject({ version: 2 });
    expect((await money(partner!)).view).toEqual({ remaining: 9, total: 10, reserved: 1 });
    expect(await kinds(partner!)).toEqual(["test", "reserve"]);
    await pg`update trial_jobs set error_code = ${S.WITH_FURNITURE} where id = ${id}`;
    await settle(id);
    expect(await kinds(partner!)).toEqual(["test", "reserve", "charge"]);
    expect((await money(partner!)).view).toEqual({ remaining: 9, total: 10, reserved: 0 });
  });

  it("задание без партнёра (обычный /try): замена, повтор и сбой не оставляют ни одной строки в журнале пакета", async () => {
    const { id } = await tour("no-partner");
    expect(await publish(await queue(id, 1), scene(id, NEW_SOFA))).toMatchObject({ version: 2 });
    expect(await fail(await queue(id, 2), "no_match")).toBe("failed");
    expect(await publish(await queue(id, 2), scene(id, THIRD_SOFA))).toMatchObject({ version: 3 });
    expect((await pg`select count(*)::int as n from partner_limit_ledger where job_id = ${id}`)[0]!.n).toBe(0);
  });
});
