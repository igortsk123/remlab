import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { sampleResult } from "./_trial-helpers";

// /try, служебные кнопки владельца «Задание / Комментарий» (T-try-S3 ч.2, владелец TG 2376) на НАСТОЯЩЕЙ Postgres: миграция 052 повторяется;
// воркер присылает задания Gemini (в таблице комнат) и Opus (в результате) — сервер вынимает их и хранит отдельно, публичные ответы (таблица, результат)
// текстов не несут; владелец по ключу `?o=` видит список и пишет комментарий — отметка `learn` с шагом (labels / reader), её получает воркер;
// без ключа — 404 везде; шага не было — 409; пустой — 400; тексты уходят вместе с результатом.
// Подключается внутрь `describe` trial-claim.test.ts (тот чистит таблицы и папку перед каждым тестом).

type Ctx = {
  pg: ReturnType<typeof postgresT>;
  repo: typeof import("@/lib/trial/repo-worker");
  seed: () => Promise<{ id: string }>;
  token: string;
};

const OWN = "O".repeat(40);
const KEY = "K".repeat(22);
const cell = (v: number | null) => ({ v, yellow: false, why: null, src: v === null ? null : "plan" });
const zad = (shag: "labels" | "reader", extra: Record<string, unknown> = {}) => ({
  shag, nazvanie: shag === "labels" ? "Таблица комнат (Gemini)" : "Чтение плана (Opus)", model: shag === "labels" ? "gemini-3.8-flash" : "claude-opus-5-5",
  versiya: shag === "labels" ? "labels7-try" : "P-9e6f2346", md5: shag === "labels" ? "aaaa1111" : "bbbb2222", text: `ТЕКСТ-ЗАДАНИЯ-${shag}`, ...extra,
});
const DOC = {
  v: 1, title: ["Вот что удалось найти на плане.", "Для продолжения нажмите Далее."], cols: ["Комната", "Длина", "Ширина", "Площадь"], note: null, empty: null,
  rows: [{ n: 0, name: "Кухня", outside: false, cells: { dlina: cell(3.2), shirina: cell(2.8), ploshchad: cell(9) } }],
  total: { name: "Общая площадь (без балкона и лоджии)", cell: cell(41), living: null }, asks: [], zadaniya: [zad("labels")],
};

export function zadaniyaDbTests(c: () => Ctx): void {
  describe("служебные кнопки владельца: задания Gemini/Opus и комментарий шага", () => {
    const withKey = async (fn: () => Promise<void>) => {
      const was = process.env.TRIAL_OWN_KEY;
      process.env.TRIAL_OWN_KEY = OWN;
      try { await fn(); } finally { if (was === undefined) delete process.env.TRIAL_OWN_KEY; else process.env.TRIAL_OWN_KEY = was; }
    };
    const q = (o: string | null) => (o ? `?o=${o}` : "");
    const list = async (id: string, o: string | null) => {
      const { GET } = await import("@/app/api/trial/[id]/zadaniya/route");
      return GET(new Request(`http://app/api/trial/${id}/zadaniya${q(o)}`), { params: Promise.resolve({ id }) });
    };
    const comment = async (id: string, o: string | null, body: unknown) => {
      const { POST } = await import("@/app/api/trial/[id]/zadaniya/route");
      return POST(new Request(`http://app/api/trial/${id}/zadaniya${q(o)}`, { method: "POST", body: JSON.stringify(body) }), { params: Promise.resolve({ id }) });
    };
    const wpost = async (route: Promise<{ POST: (r: Request) => Promise<Response> }>, body: unknown) => {
      const { POST } = await route;
      const r = await POST(new Request("http://app/x", { method: "POST", headers: { authorization: `Bearer ${c().token}`, "content-type": "application/json" }, body: JSON.stringify(body) }));
      return { status: r.status, body: (await r.json()) as Record<string, unknown> };
    };
    const taken = async () => {
      const { id } = await c().seed();
      const { editKeyHash } = await import("@/lib/trial/edit-key");
      await c().pg`update trial_jobs set edit_key_hash = ${editKeyHash(KEY)} where id = ${id}`;
      const a = (await c().repo.claim(`w-${id}`))!;
      return { id, attempt: a.attempt, leaseToken: a.leaseToken };
    };

    it("миграция 052 повторяется; колонка zadaniya — jsonb", async () => {
      const sqlText = await fs.readFile(path.join(process.cwd(), "db/init/052-trial-zadaniya.sql"), "utf8");
      await c().pg.unsafe(sqlText);
      await c().pg.unsafe(sqlText);
      const [r] = await c().pg`select data_type from information_schema.columns where table_name = 'trial_jobs' and column_name = 'zadaniya'`;
      expect(r).toEqual({ data_type: "jsonb" });
    });

    it("таблица комнат: задание Gemini вынуто из документа и лежит отдельно; владельцу — список, чужим — 404", async () => {
      const f = await taken();
      expect((await wpost(import("@/app/api/trial/worker/komnaty/route"), { ...f, doc: DOC })).status).toBe(200);
      const [row] = await c().pg`select komnaty, zadaniya from trial_jobs where id = ${f.id}`;
      expect(JSON.stringify(row!.komnaty)).not.toContain("ТЕКСТ-ЗАДАНИЯ");                            // в публичном документе текста нет
      expect(JSON.stringify(row!.komnaty)).not.toContain("zadaniya");
      expect((row!.zadaniya as { labels: { text: string } }).labels.text).toBe("ТЕКСТ-ЗАДАНИЯ-labels");
      await withKey(async () => {
        for (const o of [null, "X".repeat(40)]) expect((await list(f.id, o)).status).toBe(404);
        const r = await list(f.id, OWN);
        expect(r.status).toBe(200);
        expect(r.headers.get("cache-control")).toContain("no-store");
        expect(((await r.json()) as { zadaniya: unknown[] }).zadaniya).toEqual([zad("labels")]);
      });
      delete process.env.TRIAL_OWN_KEY;
      expect((await list(f.id, OWN)).status).toBe(404);                                              // ключа на сервере нет — пропуска нет ни у кого
    });

    it("кривая запись задания отвергается контрактом; таблица без заданий принимается, колонка пуста", async () => {
      const f = await taken();
      const bad = { ...DOC, zadaniya: [zad("labels", { md5: "ZZZ" })] };
      expect((await wpost(import("@/app/api/trial/worker/komnaty/route"), { ...f, doc: bad })).status).toBe(400);
      const { zadaniya: _none, ...bez } = DOC;
      expect((await wpost(import("@/app/api/trial/worker/komnaty/route"), { ...f, doc: bez })).status).toBe(200);
      expect((await c().pg`select zadaniya from trial_jobs where id = ${f.id}`)[0]).toEqual({ zadaniya: null });
    });

    it("результат: задание Opus вынуто из etazhi, публичный результат без него; тексты Gemini и Opus рядом; повтор безвреден", async () => {
      const etazhi = {
        reader: "etazhi", snapshot: { name: "20261129-1832-uluchsh-P", sha256: "c".repeat(64), date: "29.11" }, verdict: "ready", verdictText: "проверено",
        rules: [], scale: { status: "not_verified", lin: null }, sheetSha: "d".repeat(16), readAt: "2026-11-29T18:00:00Z", zadaniya: [zad("reader")],
      };
      const f2 = await taken();
      const res = sampleResult({ etazhi });
      const out = await wpost(import("@/app/api/trial/worker/result/route"), { ...f2, result: res });
      expect(out.status).toBe(200);
      const [row] = await c().pg`select result, zadaniya from trial_jobs where id = ${f2.id}`;
      expect(JSON.stringify(row!.result)).not.toContain("ТЕКСТ-ЗАДАНИЯ");
      expect((row!.result as { etazhi: Record<string, unknown> }).etazhi).not.toHaveProperty("zadaniya");
      expect((row!.result as { etazhi: { verdict: string } }).etazhi.verdict).toBe("ready");
      expect(Object.keys(row!.zadaniya as object)).toEqual(["reader"]);
      expect((await wpost(import("@/app/api/trial/worker/result/route"), { ...f2, result: res })).status).toBe(200);   // повтор — ответ потерялся
      await withKey(async () => {
        expect(((await (await list(f2.id, OWN)).json()) as { zadaniya: { shag: string }[] }).zadaniya.map((z) => z.shag)).toEqual(["reader"]);
      });
    });

    it("комментарий: пустой — 400, шага не было — 409, чужой ключ — 404; learn с шагом, версия и md5 в правиле; воркер получает в журнал", async () => {
      const f = await taken();
      await wpost(import("@/app/api/trial/worker/komnaty/route"), { ...f, doc: DOC });
      await withKey(async () => {
        for (const o of [null, "X".repeat(40)]) expect((await comment(f.id, o, { shag: "labels", comment: "x" })).status).toBe(404);
        expect((await comment(f.id, OWN, { shag: "labels", comment: "   " })).status).toBe(400);
        expect((await comment(f.id, OWN, { shag: "other", comment: "x" })).status).toBe(400);
        expect((await comment(f.id, OWN, { shag: "reader", comment: "x" })).status).toBe(409);      // Opus ещё не читал — шага нет
        const a = await comment(f.id, OWN, { shag: "labels", comment: " ванная не найдена " });
        expect(a.status).toBe(201);
      });
      const m = (await c().pg`select mark, reader, snapshot, snapshot_sha, verdict, rules, comment, sheet_sha from trial_owner_marks where job_id = ${f.id}`)[0]!;
      expect(m).toMatchObject({ mark: "learn", reader: "labels", snapshot: "labels7-try", snapshot_sha: "aaaa1111", verdict: null,
        rules: [{ code: "labels", text: "labels7-try:aaaa1111" }], comment: "ванная не найдена", sheet_sha: "h".repeat(64) });
      const { GET } = await import("@/app/api/trial/worker/marks/route");
      const r = await GET(new Request("http://app/api/trial/worker/marks", { headers: { authorization: `Bearer ${c().token}` } }));
      const b = (await r.json()) as { marks: { mark: string; reader: string; rules: { code: string }[]; comment: string }[] };
      expect(b.marks).toEqual([expect.objectContaining({ mark: "learn", reader: "labels", rules: [{ code: "labels", text: "labels7-try:aaaa1111" }], comment: "ванная не найдена" })]);
    });

    it("реальный прогон: задания живого задания 43a40 (выход воркера, _trial-zadaniya-real.json) → POST таблицы и результата → GET ?o= те же md5 и тексты; без ?o= — 404", async () => {
      type Z = ReturnType<typeof zad>;
      const real = JSON.parse(await fs.readFile(path.join(process.cwd(), "tests/unit/_trial-zadaniya-real.json"), "utf8")) as { komnaty: Z[]; etazhi: Z[] };
      const md5 = (t: string) => createHash("md5").update(t, "utf8").digest("hex").slice(0, 8);
      for (const z of [...real.komnaty, ...real.etazhi]) expect(md5(z.text), z.shag).toBe(z.md5);                     // md5 воркера = md5 текста
      const etazhi = {
        reader: "etazhi", snapshot: { name: "20261129-0953-bez-podpisej-A", sha256: "c".repeat(64), date: "29.11" }, verdict: "ready", verdictText: "проверено",
        rules: [], scale: { status: "not_verified", lin: null }, sheetSha: "d".repeat(16), readAt: "2026-11-29T18:52:00Z", zadaniya: real.etazhi,
      };
      const a = await taken();
      expect((await wpost(import("@/app/api/trial/worker/komnaty/route"), { ...a, doc: { ...DOC, zadaniya: real.komnaty } })).status).toBe(200);
      const b = await taken();
      expect((await wpost(import("@/app/api/trial/worker/result/route"), { ...b, result: sampleResult({ etazhi }) })).status).toBe(200);
      await withKey(async () => {
        for (const [id, want] of [[a.id, real.komnaty], [b.id, real.etazhi]] as const) {
          for (const o of [null, "X".repeat(40)]) expect((await list(id, o)).status).toBe(404);
          const got = ((await (await list(id, OWN)).json()) as { zadaniya: Z[] }).zadaniya;
          expect(got).toEqual(want);
          expect(got.map((z) => md5(z.text))).toEqual(want.map((z) => z.md5));
        }
      });
    });

    it("тексты заданий уходят вместе с результатом (срок вышел — колонка пуста)", async () => {
      const f = await taken();
      await wpost(import("@/app/api/trial/worker/komnaty/route"), { ...f, doc: DOC });
      await c().pg`update trial_jobs set status = 'done', input_path = null, expires_at = now() - interval '1 minute', result_expires_at = now() - interval '1 minute' where id = ${f.id}`;
      const { trialRetention } = await import("@/lib/trial/retention");
      const { db } = await import("@/lib/db");
      await db().transaction((tx) => trialRetention(tx, new Date()));
      expect((await c().pg`select status, zadaniya from trial_jobs where id = ${f.id}`)[0]).toEqual({ status: "expired", zadaniya: null });
    });
  });
}
