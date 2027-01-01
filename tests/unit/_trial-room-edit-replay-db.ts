import { createHash } from "node:crypto";
import { describe, expect, it } from "vitest";
import type postgresT from "postgres";

import { bundleOf } from "./_trial-bundle-db";
import { sampleResult } from "./_trial-helpers";

// Повтор СТАРОЙ правки комнаты после более новой (Z4391, дыра из приёмки Z4172): `request_id` лежит в строке комнаты, новая правка той же
// комнаты его затирает — повтор нажатия со старым номером переставал узнаваться и затирал новую правку старыми значениями.
// На НАСТОЯЩЕЙ Postgres, настоящей ручкой `/api/trial/<id>/room-edit`. Подключается внутрь `describe` файла trial-claim.test.ts (тот чистит таблицы).
// Журнал повторов — БЕЗ миграции: у каждой пересборки `edit` её `request_id` (создавшая правка) и `progress.seen` (правки, что поехали с ней).

type Ctx = {
  pg: ReturnType<typeof postgresT>;
  repo: typeof import("@/lib/trial/repo-worker");
  seed: () => Promise<{ id: string }>;
  dir: string;
};

const KEY = "E".repeat(22);
const sha = (s: string) => createHash("sha256").update(s).digest("hex");
const PIN = async (): Promise<"exists"> => "exists";
const room = (id: string, src: string, x: number, name: string, kind: string) =>
  ({ id, src_id: src, name, kind, areaM2: 12, bbox: { x, y: 0, w: 400, d: 300 }, contour: [], flags: [] });
const planBundle = (id: string) => JSON.stringify(bundleOf(id, {
  rev: 1,
  apartment_rooms: [{ id: "living", titleRu: "Гостиная", furniture_state: "ready" }, { id: "bedroom-1", titleRu: "Спальня 1", furniture_state: "ready" }],
  trial: { job_id: id, panels: [{ id: "p0", title: "", rooms: [room("living", "r1", 0, "LIVING ROOM", "living"), room("bedroom-1", "r2", 400, "BEDROOM 1", "bedroom")] }] },
}));

export function roomEditReplayDbTests(c: () => Ctx): void {
  describe("повтор старой правки комнаты после новой (Z4391)", () => {
    const doneJob = async () => {
      const { id } = await c().seed();
      const a = (await c().repo.claim(`w-${id}`))!;
      const f = { id, attempt: a.attempt, leaseToken: a.leaseToken };
      const { publishBundle } = await import("@/lib/trial/repo-bundle");
      await publishBundle(f, planBundle(id), sha(planBundle(id)), c().dir, PIN);
      await c().repo.acceptResult(f, JSON.stringify(sampleResult()), "r".repeat(64));
      const { editKeyHash } = await import("@/lib/trial/edit-key");
      await c().pg`update trial_jobs set edit_key_hash = ${editKeyHash(KEY)} where id = ${id}`;
      return id;
    };
    const send = async (id: string, b: Record<string, unknown>) => {
      const { POST } = await import("@/app/api/trial/[id]/room-edit/route");
      const r = await POST(new Request(`http://app/api/trial/${id}/room-edit`, { method: "POST", body: JSON.stringify(b) }),
        { params: Promise.resolve({ id }) });
      return { status: r.status, body: (await r.json()) as Record<string, unknown> };
    };
    const body = (over: Record<string, unknown> = {}) => ({ k: KEY, request_id: "edit-0000001", base_version: 1, room: "bedroom-1",
      name: "Спальня 1", w_cm: 460, d_cm: 345, ...over });
    const edits = (id: string) => c().pg`select room_key, name, w_cm, d_cm, request_id, draft from trial_room_edits where job_id = ${id}`;
    const rebuilds = (id: string) => c().pg`select kind, status from trial_rebuilds where job_id = ${id} order by created_at`;

    it("три правки одной комнаты едут с одной ждущей пересборкой: повтор ЛЮБОЙ из них — повтор, строка остаётся последней", async () => {
      const id = await doneJob();
      const A = "edit-AAAAAAAA", B = "edit-BBBBBBBB", C = "edit-CCCCCCCC";
      expect(await send(id, body({ request_id: A, w_cm: 460, d_cm: 345 }))).toMatchObject({ status: 202, body: { repeated: false } });
      expect(await send(id, body({ request_id: B, w_cm: 500, d_cm: 350 }))).toMatchObject({ status: 202, body: { repeated: false } });
      expect(await send(id, body({ request_id: C, w_cm: 520, d_cm: 360 }))).toMatchObject({ status: 202, body: { repeated: false } });
      const last = [{ room_key: "p0|r2", name: "BEDROOM 1", w_cm: 520, d_cm: 360, request_id: C, draft: null }];
      expect(await edits(id)).toEqual(last);
      for (const old of [A, B, C]) {          // A создала пересборку, B и C поехали с ней (их номера — только в журнале пересборки)
        expect(await send(id, body({ request_id: old, w_cm: 460, d_cm: 345 }))).toMatchObject({ status: 202, body: { ok: true, repeated: true } });
      }
      expect(await edits(id)).toEqual(last);                       // старые значения новую правку не затёрли
      expect(await rebuilds(id)).toEqual([{ kind: "edit", status: "queued" }]);   // второй работы нет
    });

    it("у первой правки была СВОЯ пересборка (уже сделана), вторая — своя: повтор первой — повтор, строка остаётся второй", async () => {
      const id = await doneJob();
      const A = "edit-AAAAAAAA", B = "edit-BBBBBBBB";
      expect(await send(id, body({ request_id: A, w_cm: 460, d_cm: 345 }))).toMatchObject({ status: 202, body: { repeated: false } });
      await c().pg`update trial_rebuilds set status = 'done' where job_id = ${id}`;
      expect(await send(id, body({ request_id: B, w_cm: 500, d_cm: 350 }))).toMatchObject({ status: 202, body: { repeated: false } });
      expect(await rebuilds(id)).toEqual([{ kind: "edit", status: "done" }, { kind: "edit", status: "queued" }]);
      expect(await send(id, body({ request_id: A, w_cm: 460, d_cm: 345 }))).toMatchObject({ status: 202, body: { ok: true, repeated: true } });
      expect(await edits(id)).toEqual([{ room_key: "p0|r2", name: "BEDROOM 1", w_cm: 500, d_cm: 350, request_id: B, draft: null }]);
      expect(await rebuilds(id)).toEqual([{ kind: "edit", status: "done" }, { kind: "edit", status: "queued" }]);
    });

    it("новый номер после всего этого — НЕ повтор: принимается как обычно (журнал не глотает чужие номера)", async () => {
      const id = await doneJob();
      expect(await send(id, body({ request_id: "edit-AAAAAAAA", w_cm: 460, d_cm: 345 }))).toMatchObject({ status: 202, body: { repeated: false } });
      expect(await send(id, body({ request_id: "edit-BBBBBBBB", w_cm: 500, d_cm: 350 }))).toMatchObject({ status: 202, body: { repeated: false } });
      expect(await send(id, body({ request_id: "edit-NEWNEW01", w_cm: 540, d_cm: 370 }))).toMatchObject({ status: 202, body: { repeated: false } });
      expect((await edits(id))[0]).toMatchObject({ w_cm: 540, d_cm: 370, request_id: "edit-NEWNEW01" });
      // номер другого задания не считается: журнал — по заданию
      const other = await doneJob();
      expect(await send(other, body({ request_id: "edit-AAAAAAAA", w_cm: 460, d_cm: 345 }))).toMatchObject({ status: 202, body: { repeated: false } });
    });

    it("номер пересборки «Обустроить» правкой комнаты не считается: журнал — только пересборки правок (`kind = 'edit'`)", async () => {
      const id = await doneJob();
      expect(await send(id, body({ request_id: "edit-AAAAAAAA", w_cm: 460, d_cm: 345 }))).toMatchObject({ status: 202, body: { repeated: false } });
      await c().pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind, status)
        values ('rb-furnish1', ${id}, 'furn-0000001', '["*"]', 1, 'furnish', 'done')`;
      expect(await send(id, body({ request_id: "furn-0000001", w_cm: 500, d_cm: 350 }))).toMatchObject({ status: 202, body: { repeated: false } });
      expect((await edits(id))[0]).toMatchObject({ w_cm: 500, d_cm: 350, request_id: "furn-0000001" });
    });

    // ❗ ОТКРЫТО, нужна миграция `db/init` (слово директора): у ЧЕРНОВИКА нет пересборки, а журналу негде лежать — у непотверждённой строки
    // `request_id` один столбец, `draft` есть только у подтверждённой. Повтор старого черновика A после нового B затирает B. Решение (на
    // усмотрение директора): таблица `trial_edit_requests (job_id, request_id, created_at, primary key (job_id, request_id))`, запись в
    // `writeRoomDraft`/`writeOpeningDraft` и проверка в `seenRequest`. Когда журнал появится — убрать `.fails`.
    it.fails("черновик A, потом черновик B той же комнаты: повтор A — повтор, черновик остаётся B", async () => {
      const id = await doneJob();
      expect(await send(id, body({ request_id: "edit-AAAAAAAA", draft: true, w_cm: 460, d_cm: 345 }))).toMatchObject({ status: 200, body: { draft: true, repeated: false } });
      expect(await send(id, body({ request_id: "edit-BBBBBBBB", draft: true, w_cm: 500, d_cm: 350 }))).toMatchObject({ status: 200, body: { draft: true, repeated: false } });
      expect(await send(id, body({ request_id: "edit-AAAAAAAA", draft: true, w_cm: 460, d_cm: 345 }))).toMatchObject({ status: 200, body: { draft: true, repeated: true } });
      expect((await edits(id))[0]).toMatchObject({ w_cm: 500, d_cm: 350, request_id: "edit-BBBBBBBB" });
    });
  });
}
