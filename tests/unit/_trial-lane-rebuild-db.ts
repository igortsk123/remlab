import { describe, expect, it, afterEach } from "vitest";
import type postgresT from "postgres";

// Z177 Д1: очередь пересборок по лейнам и остановка автора (Д-6) на НАСТОЯЩЕЙ Postgres. Таблица из `kontrakt-d.md` § 10 (четыре сочетания
// флагов; TRY_LOGIN на очередь не влияет — только `PARTNER_API`), виды `furnish`/`listing`/`reparse` партнёру не отдаются, остановленный автор —
// пересборка закрывается `stopped`. Подключается внутрь `describe` файла trial-claim.test.ts (тот чистит таблицы перед каждым тестом).

type Ctx = {
  pg: ReturnType<typeof postgresT>;
  seed: () => Promise<{ id: string }>;
  dir: string;
  token: string;
};

export function laneRebuildDbTests(c: () => Ctx): void {
  describe("Z177 Д1: пересборки по лейнам", () => {
    const W = () => import("@/lib/trial/repo-rebuild-worker");
    let n = 0;
    const env = (v: Record<string, string | undefined>) => {
      for (const [k, x] of Object.entries(v)) if (x === undefined) delete process.env[k]; else process.env[k] = x;
    };
    afterEach(async () => {
      env({ PARTNER_API: undefined, PARTNER_REBUILDS: undefined, TRY_LOGIN: undefined });
      const { access } = await import("@/lib/trial/rebuild-access");
      access.linkEditAllowed = async () => ({ ok: true });
    });
    /** Готовое задание (status done), `partner` — id компании или null; пересборка вида `kind` в очереди. */
    const queued = async (partner: string | null, kind: string) => {
      const { id } = await c().seed();
      await c().pg`update trial_jobs set status = 'done', partner_id = ${partner} where id = ${id}`;
      const rid = `ln-${++n}`;
      await c().pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind)
        values (${rid}, ${id}, ${`req-${String(n).padStart(8, "0")}`}, '[]'::jsonb, 1, ${kind})`;
      return { id, rid };
    };
    const SK = { edit: true, oblast: true } as const;

    it("API выключен (любой TRY_LOGIN): фильтров нет — партнёрское задание берёт воркер /try, как было", async () => {
      const a = await queued("p1", "edit");
      const g = await (await W()).claimRebuild("w1", SK, c().dir, "try");
      expect(g?.id).toBe(a.rid);
    });

    it("API выключен: воркер партнёров лейн не фильтрует (как у заданий)", async () => {
      const a = await queued(null, "edit");
      const g = await (await W()).claimRebuild("papi-1", SK, c().dir, "partner");
      expect(g?.id).toBe(a.rid);
    });

    it("API включён: воркер /try не берёт пересборку партнёрского задания, берёт человеческую", async () => {
      env({ PARTNER_API: "1" });
      const p = await queued("p1", "edit");
      const h = await queued(null, "edit");
      const w = await W();
      expect((await w.claimRebuild("w1", SK, c().dir, "try"))?.id).toBe(h.rid);
      expect(await w.claimRebuild("w1", SK, c().dir, "try")).toBeNull();
      const row = await c().pg`select status from trial_rebuilds where id = ${p.rid}`;
      expect(row[0]?.status).toBe("queued");
    });

    it("API включён: воркер партнёров берёт edit и oblast партнёрских заданий, человеческие — нет", async () => {
      env({ PARTNER_API: "1" });
      const h = await queued(null, "edit");
      const p = await queued("p1", "edit");
      const o = await queued("p1", "oblast");
      await c().pg`update trial_jobs set bundle_version = 1 where id = ${o.id}`;
      const w = await W();
      const got = new Set<string>();
      for (let i = 0; i < 3; i++) { const g = await w.claimRebuild("papi-1", SK, c().dir, "partner"); if (g) got.add(g.id); }
      expect(got).toEqual(new Set([p.rid, o.rid]));
      expect((await c().pg`select status from trial_rebuilds where id = ${h.rid}`)[0]?.status).toBe("queued");
    });

    it("API включён: furnish, listing, reparse партнёру не отдаются никогда", async () => {
      env({ PARTNER_API: "1" });
      await queued("p1", "furnish");
      await queued("p1", "listing");
      await queued("p1", "reparse");
      const g = await (await W()).claimRebuild("papi-1", { edit: true, reparse: true, listing: true, oblast: true }, c().dir, "partner");
      expect(g).toBeNull();
    });

    const claimVia = async (b: Record<string, unknown>) => {
      const { POST } = await import("@/app/api/trial/worker/claim/route");
      const r = await POST(new Request("http://app/x", { method: "POST", headers: { authorization: `Bearer ${c().token}` }, body: JSON.stringify(b) }));
      return { status: r.status, body: (await r.json()) as { job?: unknown; rebuild?: { id: string; kind: string } | null } };
    };
    const PW = { workerId: "papi-t", lane: "partner", rebuilds: true, edit: true, fon: true, oblast: true };

    it("ручка claim, четыре сочетания TRY_LOGIN × PARTNER_API: пересборка партнёру — только при API=1 и PARTNER_REBUILDS=1 (вход на очередь не влияет)", async () => {
      const p = await queued("p1", "edit");
      for (const login of ["0", "1"]) {
        env({ TRY_LOGIN: login, PARTNER_API: "0", PARTNER_REBUILDS: "1" });
        expect(await claimVia(PW)).toEqual({ status: 200, body: { ok: true, job: null } });   // API выключен — «заданий нет»
        env({ TRY_LOGIN: login, PARTNER_API: "1", PARTNER_REBUILDS: undefined });
        expect((await claimVia(PW)).body.rebuild ?? null).toBeNull();                          // API включён, допуск к пересборкам выкл
      }
      env({ TRY_LOGIN: "1", PARTNER_API: "1", PARTNER_REBUILDS: "1" });
      const g = await claimVia(PW);
      expect(g.body.rebuild).toMatchObject({ id: p.rid, kind: "edit" });
      expect((await c().pg`select status from trial_rebuilds where id = ${p.rid}`)[0]?.status).toBe("running");
    });

    it("ручка claim: воркер партнёров не получает furnish/listing/reparse, воркер /try — партнёрских пересборок", async () => {
      env({ PARTNER_API: "1", PARTNER_REBUILDS: "1" });
      await queued("p1", "furnish");
      await queued("p1", "listing");
      expect((await claimVia(PW)).body.rebuild ?? null).toBeNull();
      const t = await claimVia({ workerId: "w-try", rebuilds: true, listing: true, edit: true, reparse: true, fon: true, oblast: true });
      expect(t.body.rebuild ?? null).toBeNull();
    });

    it("Д-6: автор или компания остановлены после постановки — пересборка не берётся, закрыта кодом stopped", async () => {
      env({ PARTNER_API: "1" });
      const p = await queued("p1", "edit");
      const { access } = await import("@/lib/trial/rebuild-access");
      access.linkEditAllowed = async () => ({ ok: false, reason: "author_off" });
      const g = await (await W()).claimRebuild("papi-1", SK, c().dir, "partner");
      expect(g).toBeNull();
      const row = await c().pg`select status, error_code, error_detail from trial_rebuilds where id = ${p.rid}`;
      expect(row[0]!).toMatchObject({ status: "failed", error_code: "stopped", error_detail: "author_off" });
    });

    it("Д-6: legacy пересборку не останавливает (проверку прав сделала ручка при постановке)", async () => {
      env({ PARTNER_API: "1" });
      const p = await queued("p1", "edit");
      const { access } = await import("@/lib/trial/rebuild-access");
      access.linkEditAllowed = async () => ({ ok: false, reason: "legacy" });
      const g = await (await W()).claimRebuild("papi-1", SK, c().dir, "partner");
      expect(g?.id).toBe(p.rid);
    });
  });
}
