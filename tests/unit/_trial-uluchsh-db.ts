import { promises as fs } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import type postgresT from "postgres";

// /try С3 улучшатель (план try-uluchshatel-01) на НАСТОЯЩЕЙ Postgres: миграция 051 повторяется и держит CHECK (состояние, причина, имя файла);
// воркер по Bearer кладёт состояние и WEBP (не WEBP — 415, нет задания — 404, тур снят — 410, причина только у fail); владелец по ключу `?o=` видит
// состояние, картинку и пишет комментарий — отметка `learn` с шагом `uluchshatel`, её получает воркер в журнал (как комментарий Э4);
// без ключа — 404 везде (демо-гости служебного не видят); путь на диске в ответ не уходит; картинка уходит вместе с результатом и как сирота.
// Подключается внутрь `describe` trial-claim.test.ts (тот чистит таблицы и папку перед каждым тестом).

type Ctx = {
  pg: ReturnType<typeof postgresT>;
  seed: () => Promise<{ id: string }>;
  dir: string;
  token: string;
};

const OWN = "O".repeat(40);
const WEBP = Buffer.concat([Buffer.from("RIFF\x30\x00\x00\x00WEBPVP8 ", "latin1"), Buffer.alloc(40, 3)]);

export function uluchshDbTests(c: () => Ctx): void {
  describe("улучшатель (С3): состояние от воркера, окно и комментарий владельца", () => {
    const withKey = async (fn: () => Promise<void>) => {
      const was = process.env.TRIAL_OWN_KEY;
      process.env.TRIAL_OWN_KEY = OWN;
      try { await fn(); } finally { if (was === undefined) delete process.env.TRIAL_OWN_KEY; else process.env.TRIAL_OWN_KEY = was; }
    };
    const q = (o: string | null) => (o ? `?o=${o}` : "");
    const put = async (id: string, body: unknown, auth = true) => {
      const { POST } = await import("@/app/api/trial/worker/[id]/uluchsh/route");
      return POST(new Request(`http://app/api/trial/worker/${id}/uluchsh`, { method: "POST", body: typeof body === "string" ? body : JSON.stringify(body),
        headers: { "content-type": "application/json", ...(auth ? { authorization: `Bearer ${c().token}` } : {}) } }), { params: Promise.resolve({ id }) });
    };
    const view = async (id: string, o: string | null) => {
      const { GET } = await import("@/app/api/trial/[id]/uluchsh/route");
      return GET(new Request(`http://app/api/trial/${id}/uluchsh${q(o)}`), { params: Promise.resolve({ id }) });
    };
    const image = async (id: string, o: string | null) => {
      const { GET } = await import("@/app/api/trial/[id]/uluchsh/image/route");
      return GET(new Request(`http://app/api/trial/${id}/uluchsh/image${q(o)}`), { params: Promise.resolve({ id }) });
    };
    const comment = async (id: string, o: string | null, body: unknown) => {
      const { POST } = await import("@/app/api/trial/[id]/uluchsh/route");
      return POST(new Request(`http://app/api/trial/${id}/uluchsh${q(o)}`, { method: "POST", body: JSON.stringify(body) }), { params: Promise.resolve({ id }) });
    };
    const b64 = WEBP.toString("base64");

    it("миграция 051 повторяется; база пускает только свои состояния, причины и имя файла", async () => {
      const sqlText = await fs.readFile(path.join(process.cwd(), "db/init/051-trial-uluchshatel.sql"), "utf8");
      await c().pg.unsafe(sqlText);
      await c().pg.unsafe(sqlText);
      const { id } = await c().seed();
      const set = (col: string, v: string) => c().pg.unsafe(`update trial_jobs set ${col} = $1 where id = $2`, [v, id]);
      await set("uluchsh_state", "wait");
      await set("uluchsh_why", "vremya");
      await set("uluchsh_path", `${id}.uluchsh.webp`);
      await expect(set("uluchsh_state", "maybe")).rejects.toThrow();
      await expect(set("uluchsh_why", "other")).rejects.toThrow();
      await expect(set("uluchsh_path", "../x.uluchsh.webp")).rejects.toThrow();
      await expect(set("uluchsh_path", `${id}.uluchsh.svg`)).rejects.toThrow();
    });

    it("воркер: Bearer, только WEBP, причина только у fail; нет задания — 404, тур снят — 410; повтор безвреден", async () => {
      const { id } = await c().seed();
      expect((await put(id, { id, state: "wait" }, false)).status).toBe(401);
      expect((await put(id, { id, state: "fail" })).status).toBe(400);                         // fail без причины
      expect((await put(id, { id, state: "ok", why: "oshibka" })).status).toBe(400);           // причина не у fail
      expect((await put(id, { id, state: "wait", webp: b64 })).status).toBe(400);              // картинка только у ok/fail
      expect((await put(id, { id, state: "ok", webp: Buffer.from("<svg xmlns='http://www.w3.org/2000/svg'/>").toString("base64") })).status).toBe(415);
      expect((await put("N".repeat(22), { id: "N".repeat(22), state: "wait" })).status).toBe(404);
      expect((await put(id, { id: "N".repeat(22), state: "wait" })).status).toBe(404);
      expect((await put(id, { id, state: "wait" })).status).toBe(200);
      let r = (await c().pg`select uluchsh_state, uluchsh_why, uluchsh_path from trial_jobs where id = ${id}`)[0]!;
      expect(r).toEqual({ uluchsh_state: "wait", uluchsh_why: null, uluchsh_path: null });
      expect((await put(id, { id, state: "ok", webp: b64 })).status).toBe(200);
      expect((await put(id, { id, state: "ok", webp: b64 })).status).toBe(200);
      r = (await c().pg`select uluchsh_state, uluchsh_why, uluchsh_path from trial_jobs where id = ${id}`)[0]!;
      expect(r).toEqual({ uluchsh_state: "ok", uluchsh_why: null, uluchsh_path: `${id}.uluchsh.webp` });
      expect(await fs.readFile(path.join(c().dir, `${id}.uluchsh.webp`))).toEqual(WEBP);
      await c().pg`update trial_jobs set result_expires_at = now() - interval '1 minute' where id = ${id}`;
      expect((await put(id, { id, state: "fail", why: "chertezh" })).status).toBe(410);
    });

    it("владелец: только по ключу (без ключа и с чужим — 404); состояние, секунды, картинка WEBP; путь не уходит; шага не было — state null", async () => {
      const { id } = await c().seed();
      await withKey(async () => {
        let v = await view(id, OWN);
        expect(v.status).toBe(200);
        expect(((await v.json()) as { uluchsh: unknown }).uluchsh).toMatchObject({ state: null, why: null, image: false, source: true, comment: null });
        await put(id, { id, state: "fail", why: "chertezh", webp: b64 });
        for (const o of [null, "X".repeat(40)]) {
          expect((await view(id, o)).status).toBe(404);
          expect((await image(id, o)).status).toBe(404);
          expect((await comment(id, o, { comment: "x" })).status).toBe(404);
        }
        v = await view(id, OWN);
        const body = (await v.json()) as { uluchsh: Record<string, unknown> };
        expect(body.uluchsh).toMatchObject({ state: "fail", why: "chertezh", image: true, source: true });
        expect(typeof body.uluchsh.sec).toBe("number");
        expect(JSON.stringify(body)).not.toContain("uluchsh.webp");                                 // имя файла на томе наружу не уходит
        const im = await image(id, OWN);
        expect([im.status, im.headers.get("content-type"), im.headers.get("cache-control")]).toEqual([200, "image/webp", "private, no-store"]);
        expect(Buffer.from(await im.arrayBuffer())).toEqual(WEBP);
      });
      delete process.env.TRIAL_OWN_KEY;
      expect((await view(id, OWN)).status).toBe(404);                                              // ключа на сервере нет — пропуска нет ни у кого
    });

    it("комментарий: пустой — 400, шага не было — 409; learn с шагом uluchshatel; виден в окне и уходит воркеру в журнал", async () => {
      const { id } = await c().seed();
      await withKey(async () => {
        expect((await comment(id, OWN, { comment: "стены" })).status).toBe(409);
        await put(id, { id, state: "ok", webp: b64 });
        expect((await comment(id, OWN, { comment: "   " })).status).toBe(400);
        const a = await comment(id, OWN, { comment: " перерисовка потеряла балкон " });
        expect(a.status).toBe(201);
        const v = (await (await view(id, OWN)).json()) as { uluchsh: { comment: string } };
        expect(v.uluchsh.comment).toBe("перерисовка потеряла балкон");
      });
      const m = (await c().pg`select mark, reader, snapshot, snapshot_sha, verdict, rules, comment, sheet_sha from trial_owner_marks where job_id = ${id}`)[0]!;
      expect(m).toMatchObject({ mark: "learn", reader: "uluchshatel", snapshot: "A9c-432cce77", snapshot_sha: "432cce77448083a5d1a0201dc73f2cde",
        verdict: "ok", rules: [{ code: "uluchshatel", text: "ok" }], comment: "перерисовка потеряла балкон", sheet_sha: "h".repeat(64) });
      const { GET } = await import("@/app/api/trial/worker/marks/route");
      const r = await GET(new Request("http://app/api/trial/worker/marks", { headers: { authorization: `Bearer ${c().token}` } }));
      const b = (await r.json()) as { marks: { mark: string; reader: string; rules: { code: string }[]; comment: string }[] };
      expect(b.marks).toEqual([expect.objectContaining({ mark: "learn", reader: "uluchshatel", rules: [{ code: "uluchshatel", text: "ok" }],
        comment: "перерисовка потеряла балкон" })]);
    });

    it("картинка уходит вместе с результатом; сирота старше часа убирается, своя — нет", async () => {
      const { id } = await c().seed();
      await put(id, { id, state: "ok", webp: b64 });
      const orphan = path.join(c().dir, `${"U".repeat(22)}.uluchsh.webp`);
      await fs.writeFile(orphan, WEBP);
      const old = new Date(Date.now() - 2 * 3_600_000);
      for (const f of [orphan, path.join(c().dir, `${id}.uluchsh.webp`)]) await fs.utimes(f, old, old);
      const { runRetention } = await import("@/modules/retention/run");
      await runRetention();
      let names = await fs.readdir(c().dir);
      expect(names).toContain(`${id}.uluchsh.webp`);
      expect(names).not.toContain(`${"U".repeat(22)}.uluchsh.webp`);
      const { trialRetention } = await import("@/lib/trial/retention");
      const { db } = await import("@/lib/db");
      await c().pg`update trial_jobs set status = 'done', expires_at = now() - interval '1 minute', result_expires_at = now() - interval '1 minute' where id = ${id}`;
      await db().transaction((tx) => trialRetention(tx, new Date()));
      names = await fs.readdir(c().dir);
      expect(names.filter((n) => n.startsWith(id))).toEqual([]);
      expect((await c().pg`select status, uluchsh_path from trial_jobs where id = ${id}`)[0]).toEqual({ status: "expired", uluchsh_path: null });
    });
  });
}
