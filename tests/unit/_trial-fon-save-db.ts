import { createHash } from "node:crypto";
import { describe, expect, it } from "vitest";
import type postgresT from "postgres";

import { bundleOf } from "./_trial-bundle-db";
import { sampleResult } from "./_trial-helpers";

// Пересчёт мебели по «Сохранить» (Z30 Ф8, план fon-try-07 § 2; `lib/trial/fon-save.ts`) на НАСТОЯЩЕЙ Postgres. Выключатель `pereschet_po_sohranit` в файле ВЫКЛ; тесты включают его через
// `globalThis.__FON_SAVE` (подмена файла правил в `trial-claim.test.ts`) и `TRIAL_READER=etazhi`. Воркера и сети нет: берём пересборку (`claimRebuild`) и публикуем версию руками.
// Подключается внутрь `describe` trial-claim.test.ts.

type Ctx = {
  pg: ReturnType<typeof postgresT>;
  repo: typeof import("@/lib/trial/repo-worker");
  seed: () => Promise<{ id: string }>;
  dir: string;
  token: string;
};

const KEY = "S".repeat(22);
const sha = (s: string) => createHash("sha256").update(s).digest("hex");
const PIN = async (): Promise<"exists"> => "exists";
const room = (id: string, src: string, x: number, kind: string) =>
  ({ id, src_id: src, name: id.toUpperCase(), kind, areaM2: 12, bbox: { x, y: 0, w: 400, d: 300 }, contour: [], flags: [] });
const rooms3 = () => [room("living", "r1", 0, "living"), room("bedroom-1", "r2", 400, "bedroom"), room("bedroom-2", "r3", 800, "bedroom")];
const names = [{ id: "living", titleRu: "Гостиная" }, { id: "bedroom-1", titleRu: "Спальня 1" }, { id: "bedroom-2", titleRu: "Спальня 2" }];
/** Версия режима 2 с мебелью (всё собрано): `rev` — чтобы версии различались по байтам. */
const furnished = (id: string, rev = 1) => JSON.stringify(bundleOf(id, {
  rev,
  apartment_rooms: names.map((n) => ({ ...n, furniture_state: "ready", photo_ok: false })),
  trial: { job_id: id, complete: true, mebel_znachki: true, panels: [{ id: "p0", title: "", rooms: rooms3(), openings: [] }] },
}));
/** Версия «стены»: мебель ещё не собрана. */
const walls = (id: string) => JSON.stringify(bundleOf(id, {
  rev: 1,
  apartment_rooms: names.map((n) => ({ ...n, furniture_state: "awaiting_confirm", photo_ok: false })),
  trial: { job_id: id, panels: [{ id: "p0", title: "", rooms: rooms3(), openings: [] }] },
}));

export function fonSaveDbTests(c: () => Ctx): void {
  describe("пересчёт мебели по «Сохранить» (Z30 Ф8)", () => {
    const W = () => import("@/lib/trial/repo-rebuild-worker");
    const flag = (on: boolean | undefined) => {
      (globalThis as { __FON_SAVE?: boolean }).__FON_SAVE = on;
      if (on) process.env.TRIAL_READER = "etazhi"; else delete process.env.TRIAL_READER;
    };
    const doneJob = async (bundle: (id: string) => string = furnished) => {
      const { id } = await c().seed();
      const a = (await c().repo.claim(`w-${id}`))!;
      const f = { id, attempt: a.attempt, leaseToken: a.leaseToken };
      const { publishBundle } = await import("@/lib/trial/repo-bundle");
      await publishBundle(f, bundle(id), sha(bundle(id)), c().dir, PIN);
      await c().repo.acceptResult(f, JSON.stringify(sampleResult()), "r".repeat(64));
      const { editKeyHash } = await import("@/lib/trial/edit-key");
      await c().pg`update trial_jobs set edit_key_hash = ${editKeyHash(KEY)} where id = ${id}`;
      return id;
    };
    const post = async (route: "room-edit" | "confirm", id: string, b: Record<string, unknown>) => {
      const mod = route === "room-edit" ? await import("@/app/api/trial/[id]/room-edit/route") : await import("@/app/api/trial/[id]/confirm/route");
      const r = await mod.POST(new Request(`http://app/api/trial/${id}/${route}`, { method: "POST", body: JSON.stringify(b) }), { params: Promise.resolve({ id }) });
      return { status: r.status, body: (await r.json()) as Record<string, unknown> };
    };
    let n = 0;
    const rq = () => `req-${String(++n).padStart(8, "0")}`;
    const version = async (id: string) => (await c().pg`select bundle_version from trial_jobs where id = ${id}`)[0]!.bundle_version as number;
    const resultVersion = async (id: string) => (await c().pg`select result_version from trial_jobs where id = ${id}`)[0]!.result_version as number;
    const draft = async (id: string, over: Record<string, unknown> = {}) => post("room-edit", id, { k: KEY, request_id: rq(), base_version: await version(id), room: "bedroom-1",
      name: "Спальня 1", w_cm: 460, d_cm: 345, draft: true, ...over });
    const confirm = async (id: string, over: Record<string, unknown> = {}) => post("confirm", id, { k: KEY, request_id: rq(), base_version: await version(id), rooms_ok: [], ...over });
    const rebuilds = (id: string) => c().pg`select id, kind, status, error_code, base_version, progress->>'fon' as fon, progress->>'confirm' as confirm, progress->>'edits_sig' as sig
      from trial_rebuilds where job_id = ${id} order by created_at, id`;
    const edits = (id: string) => c().pg`select room_key, w_cm, built, confirmed_at is not null as confirmed, draft is not null as has_draft from trial_room_edits where job_id = ${id} order by room_key`;
    const publish = async (g: { id: string; attempt: number; leaseToken: string }, id: string, rev: number) => {
      const out = furnished(id, rev);
      return (await W()).publishRebuild({ id: g.id, attempt: g.attempt, leaseToken: g.leaseToken, jobId: id }, out, sha(out), c().dir, PIN);
    };
    const SKILLS = { edit: true, fon: true };
    const withFon = async (fn: () => Promise<void>) => { flag(true); try { await fn(); } finally { flag(undefined); } };

    it("выключатель выкл (как в файле) или версия «стены» — «Сохранить» ничего не ставит", async () => {
      flag(undefined);
      const id = await doneJob();
      expect(await draft(id)).toMatchObject({ status: 200, body: { draft: true } });
      expect(await rebuilds(id)).toEqual([]);
      await withFon(async () => {
        const w = await doneJob(walls);
        expect(await draft(w)).toMatchObject({ status: 200 });
        expect(await rebuilds(w)).toEqual([]);                                  // мебели в версии нет — пересчитывать нечего
      });
    });

    it("включён: «Сохранить» ставит ОДНУ фоновую пересборку (не подтверждение); следующие «Сохранить» едут с ней; черновики остаются черновиками", async () => {
      await withFon(async () => {
        const id = await doneJob();
        await draft(id);
        await draft(id, { room: "living", name: "Гостиная", w_cm: 500, d_cm: 400 });
        await draft(id, { w_cm: 470 });
        expect(await rebuilds(id)).toMatchObject([{ kind: "edit", status: "queued", fon: "true", confirm: null, base_version: await version(id) }]);
        expect(await edits(id)).toMatchObject([{ room_key: "p0|r1", confirmed: false, has_draft: false, built: false }, { room_key: "p0|r2", confirmed: false, built: false }]);
        // ворота клиента смотрят только на progress.confirm
        expect(await c().pg`select count(*)::int as n from trial_rebuilds r where r.job_id = ${id} and r.kind = 'edit' and r.progress @> '{"confirm": true}'::jsonb`).toEqual([{ n: 0 }]);
      });
    });

    it("воркер без навыка fon фоновую не получает; с навыком — правки вместе с черновиками (последние значения), fon, без confirm; подпись записана", async () => {
      await withFon(async () => {
        const id = await doneJob();
        await draft(id);
        await draft(id, { room: "living", name: "Гостиная", w_cm: 500, d_cm: 400 });
        await draft(id, { w_cm: 470 });
        expect(await (await W()).claimRebuild("w1", { edit: true })).toBeNull();
        expect(await (await W()).claimRebuild("w1", true)).toBeNull();
        const got = (await (await W()).claimRebuild("w1", SKILLS))!;
        expect(got).toMatchObject({ kind: "edit", fon: true, edits: [{ srcId: "r2", wCm: 470, built: false }, { srcId: "r1", wCm: 500, built: false }], openingEdits: [] });
        expect(got.confirm).toBeUndefined();
        expect((await rebuilds(id))[0]!.sig).toMatch(/^[0-9a-f]{32}$/);
      });
    });

    it("публикация фоновой: новая версия, черновики остаются неподтверждёнными, автофото и ворот нет; «Подтвердить» после неё закрывается сразу, правки подтверждены и построены", async () => {
      await withFon(async () => {
        const id = await doneJob();
        await draft(id);
        const g = (await (await W()).claimRebuild("w1", SKILLS))!;
        const v0 = await resultVersion(id);
        expect(await publish(g, id, 2)).toMatchObject({ version: v0 + 1, repeated: false });
        expect(await version(id)).toBe(v0 + 1);
        expect(await rebuilds(id)).toMatchObject([{ status: "done", fon: "true", confirm: null }]);        // новой фоновой не поставлено: черновики те же
        expect(await edits(id)).toMatchObject([{ room_key: "p0|r2", confirmed: false, built: false }]);
        expect(await c().pg`select count(*)::int as n from trial_photo_batches where job_id = ${id}`).toEqual([{ n: 0 }]);
        const r = await confirm(id);
        expect(r).toMatchObject({ status: 202, body: { ok: true, rebuild: { status: "done" }, confirmed: { rooms: 1, openings: 0 } } });
        expect(await c().pg`select status, result_version, progress->>'instant' as i from trial_rebuilds where id = ${(r.body.rebuild as { id: string }).id}`)
          .toEqual([{ status: "done", result_version: v0 + 1, i: "true" }]);
        expect(await edits(id)).toMatchObject([{ room_key: "p0|r2", w_cm: 460, confirmed: true, built: true }]);
        expect(await version(id)).toBe(v0 + 1);
        expect(await (await W()).claimRebuild("w1", { ...SKILLS, listing: true, reparse: true })).toBeNull();   // воркеру нечего пересобирать
      });
    });

    it("последний побеждает: «Сохранить» во время сборки — после публикации ставится ещё одна, со свежими черновиками; третьей нет", async () => {
      await withFon(async () => {
        const id = await doneJob();
        await draft(id);
        const g1 = (await (await W()).claimRebuild("w1", SKILLS))!;               // идёт с одним черновиком
        await draft(id, { room: "living", name: "Гостиная", w_cm: 500, d_cm: 400 });   // ещё одно «Сохранить» — строить некому (одна активная на задание)
        expect(await rebuilds(id)).toHaveLength(1);
        const v0 = await resultVersion(id);
        await publish(g1, id, 2);
        const all = await rebuilds(id);
        expect(all).toMatchObject([{ status: "done", fon: "true" }, { status: "queued", fon: "true", base_version: v0 + 1 }]);
        const g2 = (await (await W()).claimRebuild("w1", SKILLS))!;
        expect(g2).toMatchObject({ fon: true, baseVersion: v0 + 1, edits: [{ srcId: "r2", wCm: 460 }, { srcId: "r1", wCm: 500 }] });
        await publish(g2, id, 3);
        expect((await rebuilds(id)).map((x) => x.status)).toEqual(["done", "done"]);       // свежее уже собрано — цепочка кончилась
        expect(await version(id)).toBe(v0 + 2);
      });
    });

    it("два «Сохранить» подряд — строится только последнее состояние (одна сборка на оба)", async () => {
      await withFon(async () => {
        const id = await doneJob();
        await draft(id, { w_cm: 450 });
        await draft(id, { w_cm: 480 });
        const g = (await (await W()).claimRebuild("w1", SKILLS))!;
        expect(g.edits).toMatchObject([{ srcId: "r2", wCm: 480 }]);
        expect(await (await W()).claimRebuild("w1", SKILLS)).toBeNull();
        expect(await rebuilds(id)).toHaveLength(1);
      });
    });

    it("Z177 Д6: три быстрых «Сохранить» (одно до сборки, два во время) — публикуются две версии, промежуточное (470) не строится никогда; последнее (490) — в версии", async () => {
      await withFon(async () => {
        const id = await doneJob();
        await draft(id, { w_cm: 450 });
        const g1 = (await (await W()).claimRebuild("w1", SKILLS))!;               // идёт с 450
        await draft(id, { w_cm: 470 });
        await draft(id, { w_cm: 490 });
        expect(await rebuilds(id)).toHaveLength(1);                              // вторая и третья строку не ставят: некому строить, пока идёт первая
        const v0 = await resultVersion(id);
        await publish(g1, id, 2);
        const g2 = (await (await W()).claimRebuild("w1", SKILLS))!;
        expect(g2.edits).toMatchObject([{ srcId: "r2", wCm: 490 }]);              // следующая берёт ПОСЛЕДНЕЕ значение, 470 не видно нигде
        await publish(g2, id, 3);
        expect((await rebuilds(id)).map((x) => x.status)).toEqual(["done", "done"]);
        expect(await version(id)).toBe(v0 + 2);                                  // две версии, не три
        expect(await (await W()).claimRebuild("w1", SKILLS)).toBeNull();         // цепочка кончилась: свежее уже собрано
      });
    });

    it("«Подтвердить» над ждущей фоновой: её снимает (superseded) и считает само, как раньше; черновики подтверждены под неё", async () => {
      await withFon(async () => {
        const id = await doneJob();
        await draft(id);
        const r = await confirm(id);
        expect(r).toMatchObject({ status: 202, body: { rebuild: { status: "queued" }, confirmed: { rooms: 1 } } });
        expect(await rebuilds(id)).toMatchObject([{ status: "failed", error_code: "superseded", fon: "true" }, { status: "queued", confirm: "true", fon: null }]);
        const g = (await (await W()).claimRebuild("w1", SKILLS))!;
        expect(g).toMatchObject({ confirm: true, edits: [{ srcId: "r2", wCm: 460, built: false }] });
        expect(g.fon).toBeUndefined();
      });
    });

    it("черновик изменился после сборки — версия устарела: «Подтвердить» не закрывается сразу; вернули к построенному — тоже нет (версия несёт правку)", async () => {
      await withFon(async () => {
        const id = await doneJob();
        await draft(id);
        const g = (await (await W()).claimRebuild("w1", SKILLS))!;
        await publish(g, id, 2);                                                    // версия 2 несёт черновик 460 × 345
        await draft(id, { w_cm: 520 });                                             // другое значение — новая фоновая в очереди
        expect((await rebuilds(id)).map((x) => x.status)).toEqual(["done", "queued"]);
        const r = await confirm(id);
        expect(r).toMatchObject({ status: 202, body: { rebuild: { status: "queued" } } });   // сразу не закрыта
        expect((await rebuilds(id)).map((x) => x.error_code)).toEqual([null, "superseded", null]);
      });
    });

    it("вернули к построенному после фоновой сборки: черновик снят, но версия несёт правку — ставится пересборка без неё, «Подтвердить» сразу не закрывается", async () => {
      await withFon(async () => {
        const id = await doneJob();
        await draft(id);
        const g = (await (await W()).claimRebuild("w1", SKILLS))!;
        await publish(g, id, 2);
        const v1 = await version(id);
        expect(await draft(id, { w_cm: 400, d_cm: 300 })).toMatchObject({ status: 200, body: { unchanged: true } });
        expect(await edits(id)).toEqual([]);
        expect(await rebuilds(id)).toMatchObject([{ status: "done" }, { status: "queued", fon: "true", base_version: v1 }]);
        expect(await confirm(id)).toMatchObject({ status: 202, body: { rebuild: { status: "queued" } } });
      });
    });

    it("фоновые пересборки не считаются в суточный счёт правок: после лимита подтверждение не ловит 429", async () => {
      await withFon(async () => {
        const id = await doneJob();
        const { TRIAL_ROOM_EDIT_LIMITS } = await import("@/lib/trial/upload-limits");
        for (let i = 0; i < TRIAL_ROOM_EDIT_LIMITS.day; i++) {
          await c().pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind, status, progress, finished_at)
            values (${`fonx-${i}`}, ${id}, ${`fon-req-${String(i).padStart(4, "0")}`}, '[]', 1, 'edit', 'done', '{"fon": true}', now())`;
        }
        expect(await draft(id)).toMatchObject({ status: 200 });
        expect(await confirm(id)).toMatchObject({ status: 202 });
      });
    });
  });
}
