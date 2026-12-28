import { describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { createHash } from "node:crypto";
import { REBUILD_ERR, rebuildErr } from "@/lib/trial/rebuild-kody";
import { sampleResult } from "./_trial-helpers";

// Z177 Д: публикация пересборки несёт `cause` и `affectedRooms` (в ход пересборки, старое тело без них принимается), коды причин — словарь.

type Ctx = { pg: ReturnType<typeof postgresT>; repo: typeof import("@/lib/trial/repo-worker"); seed: () => Promise<{ id: string }>; dir: string };
const sha = (s: string) => createHash("sha256").update(s).digest("hex");
const PIN = async (): Promise<"exists"> => "exists";

export function rebuildMetaDbTests(c: () => Ctx): void {
  describe("Z177 Д: cause и affectedRooms в публикации пересборки", () => {
    const W = () => import("@/lib/trial/repo-rebuild-worker");
    const published = async (meta: { cause?: string; affectedRooms?: string[] }) => {
      const { id } = await c().seed();
      const a = (await c().repo.claim(`w-${id}`))!;
      const f = { id, attempt: a.attempt, leaseToken: a.leaseToken };
      const { publishBundle } = await import("@/lib/trial/repo-bundle");
      const { bundleOf } = await import("./_trial-bundle-db");
      const b1 = JSON.stringify(bundleOf(id, { rev: 1 }));
      await publishBundle(f, b1, sha(b1), c().dir, PIN);
      await c().repo.acceptResult(f, JSON.stringify(sampleResult()), "r".repeat(64));
      await c().pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind) values ('mt1', ${id}, 'req-meta0001', '[]'::jsonb, 1, 'edit')`;
      const w = await W();
      const g = (await w.claimRebuild("w1", { edit: true }))!;
      const b2 = JSON.stringify(bundleOf(id, { rev: 2 }));
      const out = await w.publishRebuild({ id: g.id, attempt: g.attempt, leaseToken: g.leaseToken, jobId: id, ...meta }, b2, sha(b2), c().dir, PIN);
      expect(out).toMatchObject({ repeated: false });
      return (await c().pg`select progress from trial_rebuilds where id = 'mt1'`)[0]?.progress as Record<string, unknown>;
    };

    it("с полями — ложатся в ход пересборки; без полей (старый воркер) — ход как был", async () => {
      const p = await published({ cause: "edit_room", affectedRooms: ["kitchen-1", "hall-2"] });
      expect(p).toMatchObject({ cause: "edit_room", affected_rooms: ["kitchen-1", "hall-2"] });
    });

    it("старое тело без cause/affectedRooms принимается, ключей в ходе нет", async () => {
      const p = await published({});
      expect(p).not.toHaveProperty("cause");
      expect(p).not.toHaveProperty("affected_rooms");
    });
  });

  describe("Z177 Д: словарь причин сбоя", () => {
    it("любой внутренний код → один из шести стабильных; неизвестный → pipeline_error", () => {
      for (const k of ["stale", "timeout", "pipeline_error", "internal", "waiting_capacity", "nothing_to_furnish", "source_gone", "no_match", "cache_miss", "edits_conflict", "regress", "lease_lost", "stopped", "pozzhe", "что-то-новое", ""]) {
        expect(REBUILD_ERR).toContain(rebuildErr(k));
      }
      expect([rebuildErr("waiting_capacity"), rebuildErr("edits_conflict"), rebuildErr("lease_lost"), rebuildErr("stopped"), rebuildErr("regress"), rebuildErr(null)])
        .toEqual(["timeout", "no_match", "lost", "stopped", "pipeline_error", "pipeline_error"]);
    });
  });
}
