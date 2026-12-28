// Z177 зона Е (c3): СЕРВЕРНОЕ состояние фото комнат тура — «устарело» больше не живёт только в памяти браузера, статусы не лежат только в файлах воркера (план Astra § 5.1, этап I).
// Одна запись на (задание, комната) — `trial_room_foto` (db/init/098). Единственный ответ на «то же ли снято» — подпись сцены комнаты `scene_sig` (`variantSig`, auto-photos-pick.ts):
// готовый кадр несёт `photo_sig`; `ready` возможен только при photo_sig = scene_sig. Любая правка комнаты меняет scene_sig → ready/queued/shooting → stale (есть старый кадр) или none.
// Заказ кадров у Salad делает воркер (`Worker.tour_foto` → `render_foto.zakaz_kadrov_ex`) и присылает решение ручкой `worker/foto-status`; «готов» определяет сайт по ответу сервиса кадров.
// Баланс пакета не трогается (инвариант I5 зоны В). События render.* — зоне З (`lib/usage`); пока её функции нет — `emitRender` пишет строку JSON в console.info.

import { sql } from "drizzle-orm";
import type { WorkerFotoStatusIn } from "@/contracts/trial-foto";
import { db } from "@/lib/db";
import { AUTO_RULES, pickAutoRooms, type AutoRules } from "@/lib/trial/auto-photos-pick";
import { tourFotoStatus, type FotoStatus } from "@/lib/trial/foto-status";
import { fotoReason } from "@/lib/trial/foto-prichiny";
import { q, type Tx } from "@/lib/trial/repo-rebuild";

/** Шесть состояний фото комнаты (решение директора 28.12 № 7): `failed` — кадра нет по причине `code` (отказ до заказа: камера, нет мебели… — `refusal: true`; или сбой исполнителя — `refusal: false`). */
export type RoomFotoState = "none" | "queued" | "shooting" | "ready" | "stale" | "failed";
export type RoomPhotoState = { room: string; state: RoomFotoState; code: string; ru: string; en: string; who: "agent" | "system" | ""; noModel: string[]; photoReady: boolean; stale: boolean; refusal: boolean; updatedAt: string | null };
/** Причина пересчёта: `upload|edit_room|edit_opening|recompute` — слова зоны Д (kontrakt-d, решение № 6); `confirm|fon|edit` — прежние слова воркера (совместимо); `swap|finish|manual|retry` — свои у фото. */
export type Cause = "upload" | "edit_room" | "edit_opening" | "recompute" | "confirm" | "fon" | "edit" | "swap" | "finish" | "manual" | "retry";

/** Коды-сбои исполнителя (не отказ человеку: «можно ли что-то поправить» не про них). Остальные коды словаря — отказы до заказа. */
const ERROR_CODES = new Set(["render_failed", "retry_cap", "no_product_sheet", "no_credits", "bad_bundle"]);

type Row = { room_id: string; state: RoomFotoState; code: string | null; scene_sig: string | null; photo_sig: string | null; cams_sig: string | null; bundle_version: number;
  no_model: unknown; updated_at: string | Date | null };

/** Правила «все пригодные комнаты» (владелец, решение директора 28.12): число комнат не ограничено, порядок — гостиная, спальни, затем прочие. */
export const ALL_ROOMS: AutoRules = { ...AUTO_RULES, max_rooms: Number.POSITIVE_INFINITY, all_kinds: true };

/** Событие рендера для зоны З (`render.queued|started|ready|invalidated|failed`; поля по kontrakt-z: `job_id`, `room_key`, `{version, cause, durationMs?, reason?}` + свои `scene_sig`, `frame_key`, `executor`, `cost_rub`).
 *  Запись — `usageEvent(name, fields, tx?)` из `lib/usage` (зона З, решение директора № 9; ветка a5, в main ещё нет): пока её нет — строка JSON в журнал, без сети и без падения.
 *  После влития `lib/usage/emit.ts` тело заменяется ОДНИМ вызовом `usageEvent(name, { jobId, roomKey, detail }, tx)` — вызывающие не меняются. */
export function emitRender(name: string, fields: Record<string, unknown>): void {
  try {
    const { room_id, bundle_version, code, ...rest } = fields;      // имена полей — как в kontrakt-z (room_key, version, reason)
    console.info(`[render-event] ${JSON.stringify({ name, ...rest, room_key: room_id, version: bundle_version, ...(code !== undefined ? { reason: code } : {}) })}`.slice(0, 600));
  } catch { /* журнал не должен ломать публикацию */ }
}

const OPEN: RoomFotoState[] = ["ready", "queued", "shooting"];
const arrOf = (v: unknown): string[] => (Array.isArray(v) ? v.map(String) : []);

export type SyncResult = { rooms: number; changed: string[]; reused: string[]; refused: { room: string; code: string }[]; badBundle: boolean };

/** Версия опубликована: пересчитать подписи сцены ВСЕХ комнат бандла и сравнить с записанным. Изменённые комнаты: ready/queued/shooting → stale (старый кадр есть) или none; неизменённые —
 *  не трогаем (`reused`: кадр остаётся, пересчёта нет); комнаты без права на кадр — refused с кодом. Идемпотентна: повтор той же версии ничего не меняет. Своей точки сохранения не ставит — зовущий решает. */
export async function syncSceneSigs(tx: Tx, a: { jobId: string; version: number; json: string; cause?: Cause }, rules: AutoRules = ALL_ROOMS): Promise<SyncResult> {
  const out: SyncResult = { rooms: 0, changed: [], reused: [], refused: [], badBundle: false };
  let bundle: unknown;
  try { bundle = JSON.parse(a.json); } catch { out.badBundle = true; return out; }
  const { picks, refused } = pickAutoRooms(bundle, rules);
  const old = new Map((await q<Row>(tx, sql`select room_id, state, code, scene_sig, photo_sig, cams_sig, bundle_version, no_model, updated_at from trial_room_foto where job_id = ${a.jobId} for update`)).map((r) => [r.room_id, r]));
  const cause = a.cause ?? null;
  const seen = new Set<string>();
  for (const p of picks) {
    seen.add(p.roomId);
    out.rooms++;
    const o = old.get(p.roomId);
    if (!o) {
      await tx.execute(sql`insert into trial_room_foto (job_id, room_id, variant_id, state, scene_sig, cams_sig, bundle_version, cause)
        values (${a.jobId}, ${p.roomId}, ${p.variantId}, 'none', ${p.variantSig}, ${p.camsSig}, ${a.version}, ${cause})`);
      continue;
    }
    if (o.scene_sig === p.variantSig && o.cams_sig === p.camsSig) {
      await tx.execute(sql`update trial_room_foto set bundle_version = ${a.version}, variant_id = ${p.variantId} where job_id = ${a.jobId} and room_id = ${p.roomId} and bundle_version <> ${a.version}`);
      if (o.state === "ready") out.reused.push(p.roomId);
      continue;
    }
    const next: RoomFotoState = o.photo_sig ? "stale" : "none";
    await tx.execute(sql`update trial_room_foto set state = ${next}, code = null, variant_id = ${p.variantId}, scene_sig = ${p.variantSig}, cams_sig = ${p.camsSig}, bundle_version = ${a.version},
      cause = ${cause}, invalidated_at = case when ${OPEN.includes(o.state)} then now() else invalidated_at end, updated_at = now() where job_id = ${a.jobId} and room_id = ${p.roomId}`);
    out.changed.push(p.roomId);
    if (OPEN.includes(o.state)) emitRender("render.invalidated", { job_id: a.jobId, room_id: p.roomId, scene_sig: p.variantSig, bundle_version: a.version, cause, prev_state: o.state });
  }
  for (const r of refused) {
    if (seen.has(r.room)) continue;
    seen.add(r.room);
    out.rooms++;
    out.refused.push({ room: r.room, code: r.code });
    const o = old.get(r.room);
    if (o && o.state === "failed" && o.code === r.code && o.scene_sig === null) continue;
    await tx.execute(sql`insert into trial_room_foto (job_id, room_id, state, code, scene_sig, cams_sig, bundle_version, cause, invalidated_at)
      values (${a.jobId}, ${r.room}, 'failed', ${r.code}, null, null, ${a.version}, ${cause}, ${o && OPEN.includes(o.state) ? sql`now()` : sql`null`})
      on conflict (job_id, room_id) do update set state = 'failed', code = excluded.code, scene_sig = null, cams_sig = null, bundle_version = excluded.bundle_version, cause = excluded.cause,
        invalidated_at = coalesce(excluded.invalidated_at, trial_room_foto.invalidated_at), updated_at = now()`);
    if (o && OPEN.includes(o.state)) { out.changed.push(r.room); emitRender("render.invalidated", { job_id: a.jobId, room_id: r.room, bundle_version: a.version, cause, prev_state: o.state, code: r.code }); }
  }
  // комнаты, которых в версии больше нет среди подходящих (воркер заказал по своему отбору, правка сняла право): кадр больше не относится к расстановке
  for (const [id, o] of old) {
    if (seen.has(id) || !OPEN.includes(o.state)) continue;
    await tx.execute(sql`update trial_room_foto set state = ${o.photo_sig ? "stale" : "none"}, bundle_version = ${a.version}, cause = ${cause}, invalidated_at = now(), updated_at = now() where job_id = ${a.jobId} and room_id = ${id}`);
    out.changed.push(id);
    emitRender("render.invalidated", { job_id: a.jobId, room_id: id, bundle_version: a.version, cause, prev_state: o.state });
  }
  return out;
}

/** ЕДИНАЯ точка автозаказа после публикации версии: пересчитывает подписи сцены (изменённые комнаты — stale; неизменённые остаются со своими кадрами). Сам заказ кадров у Salad идёт воркером
 *  следом (`tour_foto`) и сообщается в `applyWorkerFotoStatus`. Сбой не ломает публикацию: своя точка сохранения, ошибка — в журнал. */
export async function orderRoomPhotos(tx: Tx, a: { jobId: string; version: number; json: string; cause?: Cause; /** подсказка зоны Д (какие комнаты пересобраны); истина — сравнение подписей */ affectedRooms?: string[] }): Promise<SyncResult | "failed"> {
  try { return await tx.transaction((sp) => syncSceneSigs(sp, a)); } catch (e) {
    console.error(`[foto-actual] ${a.jobId}: ${e instanceof Error ? e.message : String(e)}`.slice(0, 400));
    return "failed";
  }
}

export type ReportResult = { applied: boolean; reason?: "no_job" | "old_version" | "no_bundle"; rooms?: number };

/** Решение воркера по комнатам (`POST /api/trial/worker/foto-status`): заказал (queued), отказал с кодом (refused), сбой (failed). Применяется только к ТЕКУЩЕЙ версии (`bundleSha` = `trial_jobs.bundle_hash`);
 *  перед применением подписи сцены пересчитываются (идемпотентно), так что ручка работает и до вставки `orderRoomPhotos` в публикацию. `reused: true` (кадры уже лежат в кэше) — сразу ready. */
export async function applyWorkerFotoStatus(body: WorkerFotoStatusIn, readJson: (jobId: string, version: number) => Promise<string | null>): Promise<ReportResult> {
  return db().transaction(async (tx) => {
    const [job] = await q<{ bundle_version: number; bundle_hash: string | null }>(tx, sql`select bundle_version, bundle_hash from trial_jobs where id = ${body.id} for update`);
    if (!job) return { applied: false, reason: "no_job" as const };
    if (!job.bundle_hash || job.bundle_version < 1 || job.bundle_hash !== body.bundleSha) return { applied: false, reason: "old_version" as const };
    const have = await q<{ n: number }>(tx, sql`select count(*)::int as n from trial_room_foto where job_id = ${body.id} and bundle_version = ${job.bundle_version}`);
    if (!have[0] || have[0].n === 0) {
      const json = await readJson(body.id, job.bundle_version);
      if (json === null) return { applied: false, reason: "no_bundle" as const };
      await syncSceneSigs(tx, { jobId: body.id, version: job.bundle_version, json, cause: body.cause });
    }
    const rows = new Map((await q<Row>(tx, sql`select room_id, state, code, scene_sig, photo_sig, cams_sig, bundle_version, no_model, updated_at from trial_room_foto where job_id = ${body.id} for update`)).map((r) => [r.room_id, r]));
    const cause = body.cause ?? null;
    for (const r of body.rooms) {
      const o = rows.get(r.room);
      const noModel = JSON.stringify((r.noModel ?? []).slice(0, 8));
      const key = (r.frameKeys ?? [])[0] ?? null;
      if (!o) {      // комната вне подходящих (воркер отобрал по предметам): подпись — по версии, на следующей версии станет stale
        const sig = `bundle:${body.bundleSha.slice(0, 16)}`;
        await tx.execute(sql`insert into trial_room_foto (job_id, room_id, state, code, scene_sig, bundle_version, cause, frame_key, no_model, ordered_at)
          values (${body.id}, ${r.room}, ${r.state === "queued" ? "queued" : "failed"}, ${r.state === "queued" ? null : fotoReason(r.code ?? "render_failed").code}, ${sig}, ${job.bundle_version}, ${cause}, ${key}, ${noModel}::jsonb, now())`);
        rows.set(r.room, { room_id: r.room, state: r.state === "queued" ? "queued" : "failed", code: null, scene_sig: sig, photo_sig: null, cams_sig: null, bundle_version: job.bundle_version, no_model: [], updated_at: null });
        if (r.state === "queued") emitRender("render.queued", { job_id: body.id, room_id: r.room, scene_sig: sig, frame_key: key, bundle_version: job.bundle_version, cause, executor: r.executor ?? "salad" });
        continue;
      }
      if (r.state === "queued") {
        if (r.reused === undefined && o.state === "ready" && o.photo_sig === o.scene_sig) continue;       // повторный заказ той же сцены, кэш не проверяли — готовое не трогаем
        if (r.reused === true) {
          await tx.execute(sql`update trial_room_foto set state = 'ready', code = null, photo_sig = scene_sig, photo_version = bundle_version, frame_key = ${key}, no_model = ${noModel}::jsonb,
            done_at = coalesce(done_at, now()), updated_at = now() where job_id = ${body.id} and room_id = ${r.room}`);
          emitRender("render.ready", { job_id: body.id, room_id: r.room, scene_sig: o.scene_sig, frame_key: key, bundle_version: job.bundle_version, cause, executor: "cache", cost_rub: 0 });
          continue;
        }
        await tx.execute(sql`update trial_room_foto set state = 'queued', code = null, frame_key = ${key}, no_model = ${noModel}::jsonb, ordered_at = now(), cause = coalesce(${cause}, cause),
          updated_at = now() where job_id = ${body.id} and room_id = ${r.room}`);
        emitRender("render.queued", { job_id: body.id, room_id: r.room, scene_sig: o.scene_sig, frame_key: key, bundle_version: job.bundle_version, cause, executor: r.executor ?? "salad" });
        continue;
      }
      const code = fotoReason(r.code ?? (r.state === "failed" ? "render_failed" : undefined)).code;
      await tx.execute(sql`update trial_room_foto set state = 'failed', code = ${code}, no_model = ${noModel}::jsonb, tries = tries + ${r.state === "failed" ? 1 : 0},
        updated_at = now() where job_id = ${body.id} and room_id = ${r.room}`);       // отказ до заказа и сбой исполнителя — одно состояние `failed` с кодом (решение директора № 7)
      emitRender("render.failed", { job_id: body.id, room_id: r.room, scene_sig: o.scene_sig, bundle_version: job.bundle_version, cause, code, refusal: r.state === "refused" });
    }
    return { applied: true, rooms: body.rooms.length };
  });
}

const toState = (r: Row, tour: FotoStatus | null): { state: RoomFotoState; code: string | null; noModel: string[] } => {
  const t = tour?.rooms.find((x) => x.room === r.room_id);
  let state = r.state, code = r.code;
  const noModel = t ? t.no_model : arrOf(r.no_model);
  if (t && (state === "queued" || state === "shooting")) {      // «готово» определяет сервис кадров; устаревшее (stale) из его ответа не воскрешаем
    if (t.state === "ready") { state = "ready"; code = null; } else if (t.state === "waiting") state = "shooting"; else if (t.state === "refused") { state = "failed"; code = t.code || "unknown"; }
  }
  return { state, code, noModel };
};

/** Состояние фото всех комнат тура: записи `trial_room_foto`, у заказанных комнат — ответ сервиса кадров (ready/waiting/refused; сбой его — как есть). Переход в ready записывается в базу
 *  (photo_sig = scene_sig). Нет записей (старый тур) — пусто: вызывающий (ручка `/photos`) отдаёт прежний ответ. */
export async function roomPhotoStates(jobId: string, tour?: FotoStatus | null): Promise<RoomPhotoState[]> {
  const rows = (await db().transaction((tx) => q<Row>(tx, sql`select room_id, state, code, scene_sig, photo_sig, cams_sig, bundle_version, no_model, updated_at from trial_room_foto where job_id = ${jobId} order by room_id`)));
  if (!rows.length) return [];
  const live = tour === undefined && rows.some((r) => r.state === "queued" || r.state === "shooting") ? await tourFotoStatus(jobId) : tour ?? null;
  const out: RoomPhotoState[] = [];
  for (const r of rows) {
    const v = toState(r, live);
    if (v.state !== r.state || v.code !== r.code) {
      const ready = v.state === "ready";
      await db().execute(sql`update trial_room_foto set state = ${v.state}, code = ${v.code}, no_model = ${JSON.stringify(v.noModel)}::jsonb,
        photo_sig = case when ${ready} then scene_sig else photo_sig end, photo_version = case when ${ready} then bundle_version else photo_version end,
        done_at = case when ${ready} then coalesce(done_at, now()) else done_at end, updated_at = now()
        where job_id = ${jobId} and room_id = ${r.room_id} and state = ${r.state}`);
      if (ready) emitRender("render.ready", { job_id: jobId, room_id: r.room_id, scene_sig: r.scene_sig, bundle_version: r.bundle_version, executor: "salad" });
      else if (v.state === "shooting") emitRender("render.started", { job_id: jobId, room_id: r.room_id, scene_sig: r.scene_sig, bundle_version: r.bundle_version, executor: "salad" });
      else if (v.state === "failed") emitRender("render.failed", { job_id: jobId, room_id: r.room_id, scene_sig: r.scene_sig, bundle_version: r.bundle_version, code: v.code, refusal: true });
    }
    const why = v.code ? fotoReason(v.code) : null;
    out.push({ room: r.room_id, state: v.state, code: why?.code ?? "", ru: why?.ru ?? "", en: why?.en ?? "", who: why?.who ?? "", noModel: v.noModel,
      photoReady: v.state === "ready", stale: v.state === "stale", refusal: v.state === "failed" && !ERROR_CODES.has(why?.code ?? ""),
      updatedAt: r.updated_at ? new Date(r.updated_at).toISOString() : null });
  }
  return out;
}

/** Покупателю — только актуальное: комнаты в `ready`; ни устаревших кадров, ни внутренних кодов (решение директора 28.12). */
export const buyerRooms = (states: RoomPhotoState[]): { room: string }[] => states.filter((s) => s.state === "ready").map((s) => ({ room: s.room }));
