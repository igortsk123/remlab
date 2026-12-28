import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import type postgresT from "postgres";

import { bundleOf } from "./_trial-bundle-db";
import { AUTO_RULES, type AutoRules } from "@/lib/trial/auto-photos-pick";
import type { Tx } from "@/lib/trial/repo-rebuild";

// «Фото сразу» (Z30 Ф6, план советника fon-try-07 § 2, ❓ 4) на НАСТОЯЩЕЙ Postgres: пульс страницы агента (`db/init/057`, `lib/trial/repo-pulse.ts`, ручка `…/pulse`) и постановка автофото
// сразу после публикации версии с готовой мебелью (`lib/trial/auto-photos-fon.ts`). Выключатель `foto_srazu` в файле по умолчанию ВЫКЛ; тесты включают его через `globalThis.__FON_FOTO`
// (подмена `fon-switch` в `trial-claim.test.ts`). Сервиса кадров и машины нет — платного нет, ставится только очередь. Подключается внутрь `describe` trial-claim.test.ts.

type Ctx = {
  pg: ReturnType<typeof postgresT>;
  repo: typeof import("@/lib/trial/repo-worker");
  seed: () => Promise<{ id: string }>;
  dir: string;
  token: string;
};

const KEY = "F".repeat(22);
const sha = (s: string) => createHash("sha256").update(s).digest("hex");
const PIN = async (): Promise<"exists"> => "exists";
const cams = (x: number) => [{ name: "C1", x, y: 20, rot: 136, fov: 90, pose: 3, pshift: 0.005 }, { name: "C2", x: x + 100, y: 200, rot: -40, fov: 84, pose: 3 }];
const item = (role: string, x: number) => ({ role, x, y: 50, rot: 0, w: 200, d: 90, h: 80, sku: { msid: `1_${role}`, sid: `1_${role}` } });
const variant = (room: string, over: Record<string, unknown> = {}) => ({ id: `${room}-scandi`, room_id: room, style: "scandi", style_id: "scandi", title: "scandi",
  items: [item("диван", 100), item("стол", 300)], decor: [], cams: cams(10), room_size: { w: 400, d: 300 }, ...over });
const geo = { w: 400, d: 300, title: "Комната", openings: [], radiators: [] };
const pRoom = (id: string, kind: string, areaM2: number, x: number) => ({ id, src_id: `s-${id}`, name: id, kind, areaM2, bbox: { x, y: 0, w: 400, d: 300 }, contour: [], flags: [] });
const ROOMS = [["kitchen-1", "kitchen", 9], ["bedroom-1", "bedroom", 12], ["living", "living", 20], ["bedroom-2", "bedroom", 15], ["bedroom-3", "bedroom", 14]] as const;

/** Версия данных режима 2 с готовой мебелью (`furnishedVersion`): гостиная, две спальни и третья без права на фото, кухня без мебели. */
const furnished = (id: string, over: Record<string, unknown> = {}, bed1: Record<string, unknown> = {}, state = "ready") => JSON.stringify(bundleOf(id, {
  rooms_geo: Object.fromEntries(ROOMS.map(([r]) => [r, geo])),
  apartment_rooms: ROOMS.map(([r, kind]) => ({ id: r, kind, furniture_state: kind === "kitchen" ? "not_furnished" : r === "bedroom-1" ? state : "ready", photo_ok: kind !== "kitchen" && r !== "bedroom-3" })),
  variants: ROOMS.filter(([, k]) => k !== "kitchen").map(([r]) => variant(r, r === "bedroom-1" ? bed1 : {})),
  trial: { job_id: id, complete: true, mebel_znachki: true, panels: [{ id: "p0", title: "", rooms: ROOMS.map(([r, k, a], i) => pRoom(r, k, a, i * 400)), openings: [] }] },
  ...over,
}));

export function fonFotoDbTests(c: () => Ctx): void {
  describe("фото сразу (Z30 Ф6)", () => {
    const flag = (on: boolean | undefined) => { (globalThis as { __FON_FOTO?: boolean }).__FON_FOTO = on; };
    const job = async () => {   // задание под арендой воркера, ключ агента есть, версий нет
      const { id } = await c().seed();
      const a = (await c().repo.claim(`w-${id}`))!;
      const { editKeyHash } = await import("@/lib/trial/edit-key");
      await c().pg`update trial_jobs set edit_key_hash = ${editKeyHash(KEY)} where id = ${id}`;
      return { id, f: { id, attempt: a.attempt, leaseToken: a.leaseToken } };
    };
    const publish = async (j: { id: string; f: { id: string; attempt: number; leaseToken: string } }, json: string) => {
      const { publishBundle } = await import("@/lib/trial/repo-bundle");
      return publishBundle(j.f, json, sha(json), c().dir, PIN);
    };
    const seen = (id: string, ago: string) => c().pg`update trial_jobs set page_seen_at = now() - ${ago}::interval where id = ${id}`;
    const batches = (id: string) => c().pg`select rebuild_id, bundle_version, status, tasks, reserved_rub::float8 as rub, refused from trial_photo_batches where job_id = ${id} order by created_at, id`;
    const tasks = (id: string) => c().pg`select room_id, status, reserve_rub::float8 as rub, photo_id from trial_photo_tasks where job_id = ${id} order by created_at, ord`;
    const withTx = async <T>(fn: (tx: Tx) => Promise<T>): Promise<T> => (await import("@/lib/db")).db().transaction(fn);
    const RULES: AutoRules = { ...AUTO_RULES, fon_tour_cap_rub: 30, fon_daily_cap_rub: 300, fon_max_rooms: 3, fon_pulse_s: 120 };
    const enq = async (id: string, version: number, json: string, rules: AutoRules = RULES) => {
      const { enqueueFonPhotos } = await import("@/lib/trial/auto-photos-fon");
      return withTx((tx) => enqueueFonPhotos(tx, { jobId: id, version, json }, { reader: "etazhi", file: { foto_srazu: true }, rules, render: { ochered_sajta: 1 } }));
    };

    it("миграция 057 повторяется; пульс: чужой ключ 403, нет задания 404, свой — знак ставится, чаще 15 секунд не пишется; ручка `…/pulse`", async () => {
      const text = await fs.readFile(path.join(process.cwd(), "db/init/057-trial-page-pulse.sql"), "utf8");
      await c().pg.unsafe(text);
      await c().pg.unsafe(text);
      const { id } = await job();
      const { stampPulse } = await import("@/lib/trial/repo-pulse");
      expect(await stampPulse(id, "X".repeat(22))).toMatchObject({ ok: false, status: 403 });
      expect(await stampPulse("N".repeat(22), KEY)).toMatchObject({ ok: false, status: 404 });
      expect((await c().pg`select page_seen_at from trial_jobs where id = ${id}`)[0]!.page_seen_at).toBeNull();
      expect(await stampPulse(id, KEY)).toEqual({ ok: true });
      const first = (await c().pg`select page_seen_at from trial_jobs where id = ${id}`)[0]!.page_seen_at as Date;
      expect(first).toBeInstanceOf(Date);
      await stampPulse(id, KEY);                                                       // сразу снова — запись пропущена
      expect(((await c().pg`select page_seen_at from trial_jobs where id = ${id}`)[0]!.page_seen_at as Date).getTime()).toBe(first.getTime());
      await seen(id, "20 seconds");                                                    // знак давний — обновляется
      await stampPulse(id, KEY);
      expect(Date.now() - ((await c().pg`select page_seen_at from trial_jobs where id = ${id}`)[0]!.page_seen_at as Date).getTime()).toBeLessThan(10_000);
      const { POST } = await import("@/app/api/trial/[id]/pulse/route");
      const call = (path2: string, i: string) => POST(new Request(`http://app/api/trial/${i}/pulse${path2}`, { method: "POST" }), { params: Promise.resolve({ id: i }) });
      expect((await call(`?k=${KEY}`, id)).status).toBe(200);
      expect((await call("", id)).status).toBe(403);
      expect((await call(`?k=${"Z".repeat(22)}`, id)).status).toBe(403);
      expect((await call(`?k=${KEY}`, "N".repeat(22))).status).toBe(404);
      expect((await call(`?k=${KEY}`, "bad")).status).toBe(404);
      await c().pg`update trial_jobs set result_expires_at = now() - interval '1 minute' where id = ${id}`;
      expect((await call(`?k=${KEY}`, id)).status).toBe(410);
    });

    it("выключатель выкл (как в файле) — публикация мебели фото не ставит, даже при свежем пульсе", async () => {
      flag(undefined);
      const j = await job();
      await seen(j.id, "1 second");
      await publish(j, furnished(j.id));
      expect(await batches(j.id)).toHaveLength(0);
    });

    it("включён, но нет пульса, пульс старше окна, мебель не вся готова или не версия мебели — ничего не ставится", async () => {
      flag(true);
      try {
        const none = await job();
        await publish(none, furnished(none.id));                                       // страница не подавала знака
        expect(await batches(none.id)).toHaveLength(0);
        const old = await job();
        await seen(old.id, "3 minutes");                                               // 180 с > окна 120 с
        await publish(old, furnished(old.id));
        expect(await batches(old.id)).toHaveLength(0);
        const wait = await job();
        await seen(wait.id, "1 second");
        await publish(wait, furnished(wait.id, {}, {}, "awaiting_confirm"));           // версия «стены»/мебель ждёт человека
        expect(await batches(wait.id)).toHaveLength(0);
        const empty = await job();
        await seen(empty.id, "1 second");
        await publish(empty, JSON.stringify(bundleOf(empty.id, { rev: 5 })));          // пустая версия страницы (комнаты pending)
        expect(await batches(empty.id)).toHaveLength(0);
      } finally { flag(undefined); }
    });

    it("включён, пульс свежий, мебель готова, потолки в файле правил — null (без потолка, TG 6356): партия `queued`, три задачи-резерва, отказов нет; повтор того же файла — без второй партии", async () => {
      expect(AUTO_RULES).toMatchObject({ fon_tour_cap_rub: null, fon_daily_cap_rub: null, fon_max_rooms: null });     // Z177: лимит 3 комнаты снят — все пригодные
      flag(true);
      try {
        const j = await job();
        await seen(j.id, "1 second");
        const r = await publish(j, furnished(j.id));
        expect(r).toMatchObject({ repeated: false });
        const [b] = await batches(j.id);
        expect(b).toMatchObject({ rebuild_id: `fon-${j.id}-1`, bundle_version: 1, status: "queued", tasks: 3, rub: 30 });
        expect(b!.refused).toEqual([]);                                             // три главные комнаты, потолок никого не отказал
        expect((await tasks(j.id)).map((t) => t.room_id)).toEqual(["living", "bedroom-2", "bedroom-1"]);
        const { publishBundle } = await import("@/lib/trial/repo-bundle");
        const again = await publishBundle(j.f, furnished(j.id), sha(furnished(j.id)), c().dir, PIN);   // тот же файл — без новой версии и без второй партии
        expect(again).toMatchObject({ repeated: true });
        expect(await batches(j.id)).toHaveLength(1);
      } finally { flag(undefined); }
    });


    it("потолки числом: на тур 30 ₽ — три комнаты (резерв 10 ₽), 20 ₽ — две, суточный 10 ₽ — одна; гостиная первой, затем спальни по площади; повтор той же расстановки — 0 задач", async () => {
      const j = await job();
      await seen(j.id, "1 second");
      const json = furnished(j.id);
      expect(await enq(j.id, 1, json)).toMatchObject({ queued: { tasks: 3, reservedRub: 30 } });
      expect((await tasks(j.id)).map((t) => t.room_id)).toEqual(["living", "bedroom-2", "bedroom-1"]);
      expect(await enq(j.id, 2, json)).toMatchObject({ queued: { tasks: 0 } });                // те же комнаты, те же позы — тот же заказ уже держит место
      const two = await job();
      await seen(two.id, "1 second");
      const q2 = await enq(two.id, 1, furnished(two.id), { ...RULES, fon_tour_cap_rub: 20 });
      expect(q2).toMatchObject({ queued: { tasks: 2 } });
      expect((q2 as { queued: { refused: { code: string }[] } }).queued.refused.map((x) => x.code)).toEqual(["tour_cap"]);
      // суточный потолок — по ВСЕМ задачам суток (тут уже стоят 5 резервов = 50 ₽): ещё одна не встанет
      const three = await job();
      await seen(three.id, "1 second");
      const q3 = await enq(three.id, 1, furnished(three.id), { ...RULES, fon_daily_cap_rub: 60 });
      expect(q3).toMatchObject({ queued: { tasks: 1 } });
      expect((q3 as { queued: { refused: { code: string }[] } }).queued.refused.map((x) => x.code)).toEqual(["daily_cap", "daily_cap"]);
    });

    it("правка комнаты: расстановка спальни изменилась — снимается только она (новая подпись); остальные комнаты со своими фото не трогаются", async () => {
      const j = await job();
      await seen(j.id, "1 second");
      const big = { ...RULES, fon_tour_cap_rub: 60 };
      expect(await enq(j.id, 1, furnished(j.id), big)).toMatchObject({ queued: { tasks: 3 } });
      expect(await enq(j.id, 2, furnished(j.id, {}, { items: [item("кровать", 50), item("тумба", 250)] }), big)).toMatchObject({ queued: { tasks: 1 } });
      const rows = await tasks(j.id);
      expect(rows.map((t) => t.room_id)).toEqual(["living", "bedroom-2", "bedroom-1", "bedroom-1"]);   // у спальни две задачи: прежняя расстановка осталась со своим фото, новая — в очереди
      expect((await batches(j.id)).map((b) => b.rebuild_id)).toEqual([`fon-${j.id}-1`, `fon-${j.id}-2`]);
    });

    it("без пути Этажей (старый конвейер) выключатель ничего не ставит", async () => {
      const j = await job();
      await seen(j.id, "1 second");
      const { enqueueFonPhotos } = await import("@/lib/trial/auto-photos-fon");
      expect(await withTx((tx) => enqueueFonPhotos(tx, { jobId: j.id, version: 1, json: furnished(j.id) }, { reader: "legacy", file: { foto_srazu: true }, rules: RULES, render: { ochered_sajta: 1 } }))).toEqual({ skipped: "off" });
      expect(await withTx((tx) => enqueueFonPhotos(tx, { jobId: j.id, version: 1, json: furnished(j.id) }, { reader: "etazhi", file: { foto_srazu: false }, rules: RULES, render: { ochered_sajta: 1 } }))).toEqual({ skipped: "off" });
      expect(await withTx((tx) => enqueueFonPhotos(tx, { jobId: j.id, version: 1, json: furnished(j.id) }, { reader: "etazhi", file: { foto_srazu: true }, rules: RULES, render: { ochered_sajta: 0 } }))).toEqual({ skipped: "off" });   // Z177: очередь сайта выключена — не ставит
      expect(await batches(j.id)).toHaveLength(0);
    });

    it("без потолка: суточные траты уже выше обычного потолка 500 ₽ (и тура 50 ₽) — фото сразу всё равно ставится, отказов tour_cap/daily_cap нет; предупреждение 400 ₽ остаётся меткой партии", async () => {
      const { fonRules } = await import("@/lib/trial/auto-photos-fon");
      const bez: AutoRules = { ...AUTO_RULES, fon_tour_cap_rub: null, fon_daily_cap_rub: null, fon_max_rooms: 3, fon_pulse_s: 120 };
      expect(fonRules(bez)).toMatchObject({ tour_cap_rub: Infinity, daily_cap_rub: Infinity });
      let last: unknown = null;
      for (let i = 0; i < 18; i++) {                           // 18 туров × 3 комнаты × 10 ₽ = 540 ₽ за сутки — больше обычных 500 ₽
        const j = await job();
        await seen(j.id, "1 second");
        last = await enq(j.id, 1, furnished(j.id), bez);
        expect(last).toMatchObject({ queued: { tasks: 3, reservedRub: 30, refused: [] } });
      }
      expect(last).toMatchObject({ queued: { warn: "daily_warn" } });
      const j2 = await job();
      await seen(j2.id, "1 second");
      expect(await enq(j2.id, 1, furnished(j2.id), bez)).toMatchObject({ queued: { tasks: 3, refused: [] } });   // и дальше за 500 ₽ — без отказа
    });
  });
}
