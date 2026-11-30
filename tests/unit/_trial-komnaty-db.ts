import { describe, expect, it } from "vitest";
import type postgresT from "postgres";

// /try С1 (план try-skvoznoy-02) на НАСТОЯЩЕЙ Postgres: экран Э2 «таблица комнат» и запись шагов задания.
// Воркер прислал таблицу → задание ЖДЁТ «Далее»: аренда снята, попытка возвращена, воркеру не отдаётся, очередь не занимает, зависшим не считается.
// «Далее» (ключ правки агента) → `go` с журналом правок, claim отдаёт `komnaty`; повтор того же request_id — тот же ответ. Документ таблицы —
// только владельцу ключа и только пока ждёт. Шаги — прогон `try-etazhi` в generation_runs/steps, номер — `traceRunId`, ключей в записи нет.
// Подключается внутрь `describe` файла trial-claim.test.ts (тот чистит таблицы перед каждым тестом).

type Ctx = {
  pg: ReturnType<typeof postgresT>;
  repo: typeof import("@/lib/trial/repo-worker");
  seed: () => Promise<{ id: string }>;
  token: string;
};
type Lease = { id: string; attempt: number; leaseToken: string };

const KEY = "K".repeat(22);
const cell = (v: number | null, yellow = false) => ({ v, yellow, why: yellow ? "нет на плане" : null, src: v === null ? null : "plan" });
const DOC = {
  v: 1, title: ["Вот что удалось найти на плане.", "Для продолжения нажмите Далее."], cols: ["Комната", "Длина", "Ширина", "Площадь"], note: null, empty: null,
  rows: [{ n: 0, name: "Кухня", outside: false, cells: { dlina: cell(3.2), shirina: cell(null, true), ploshchad: cell(9.8) } }],
  total: { name: "Общая площадь (без балкона и лоджии)", cell: cell(41, true), living: null }, asks: [],
};
const SECRET = `sk-ant-${"s".repeat(30)}`;
const step = (name: string, extra: Record<string, unknown> = {}) => ({
  stepName: name, kind: "vision", provider: "vercel-gateway", model: "google/gemini-3.8-flash", status: "ok",
  latencyMs: 1000, costUsd: 0.004, startedAt: "2026-11-29T10:00:00.000Z", finishedAt: "2026-11-29T10:00:01.000Z", ...extra,
});

export function komnatyDbTests(c: () => Ctx): void {
  describe("Э2 «таблица комнат» и запись шагов (С1)", () => {
    const post = async (route: Promise<{ POST: (r: Request, ctx?: never) => Promise<Response> }>, body: unknown) => {
      const { POST } = await route;
      const r = await POST(new Request("http://app/x", { method: "POST", headers: { authorization: `Bearer ${c().token}` }, body: JSON.stringify(body) }));
      return { status: r.status, body: (await r.json()) as Record<string, unknown> };
    };
    const workerKomnaty = (f: Lease) => post(import("@/app/api/trial/worker/komnaty/route"), { ...f, doc: DOC, spentUsd: 0.007 });
    const workerTrace = (f: Lease, body: Record<string, unknown>) => post(import("@/app/api/trial/worker/trace/route"), { ...f, ...body });
    const next = async (id: string, body: Record<string, unknown>) => {
      const { POST } = await import("@/app/api/trial/[id]/komnaty/route");
      const r = await POST(new Request(`http://app/api/trial/${id}/komnaty`, { method: "POST", body: JSON.stringify({ k: KEY, request_id: "go-00000001", pravki: [], ...body }) }),
        { params: Promise.resolve({ id }) });
      return { status: r.status, body: (await r.json()) as Record<string, unknown> };
    };
    const job = async (id: string) => (await c().pg`select status, attempt, lease_token, komnaty_state, komnaty_pravki, trace_seq from trial_jobs where id = ${id}`)[0]!;
    /** Задание взято воркером, ключ правки агента — KEY. */
    const taken = async (): Promise<Lease> => {
      const { id } = await c().seed();
      const { editKeyHash } = await import("@/lib/trial/edit-key");
      await c().pg`update trial_jobs set edit_key_hash = ${editKeyHash(KEY)} where id = ${id}`;
      const a = (await c().repo.claim(`w-${id}`))!;
      expect(a.komnaty).toEqual({ state: null, pravki: [] });
      return { id, attempt: a.attempt, leaseToken: a.leaseToken };
    };
    const waiting = async () => {
      const f = await taken();
      expect(await workerKomnaty(f)).toEqual({ status: 200, body: { ok: true } });
      return f;
    };

    it("таблица → ждёт «Далее»: аренда снята, попытка возвращена, воркеру не отдаётся, очередь не занимает, не зависшее", async () => {
      const f = await waiting();
      expect(await job(f.id)).toMatchObject({ status: "queued", attempt: 0, lease_token: null, komnaty_state: "wait" });
      expect(await c().repo.claim("w-other")).toBeNull();
      const { admissionPrecheck } = await import("@/lib/trial/repo-create");
      expect(await admissionPrecheck({ ...process.env, TRIAL_QUEUE_MAX: "1" })).toBe("ok");
      await c().pg`update trial_jobs set created_at = now() - interval '5 days' where id = ${f.id}`;
      const { db } = await import("@/lib/db");
      const { trialRetention } = await import("@/lib/trial/retention");
      const out = await db().transaction((tx) => trialRetention(tx, new Date()));
      expect(out.find((x) => x.kind === "trial_stale")?.deleted).toBe(0);
      expect((await job(f.id)).status).toBe("queued");
      expect((await workerKomnaty(f)).status).toBe(409);                      // старая аренда — уже не его
    });

    // владелец 30.11 (TG 2333): таблицу человеку не показываем — сервер сам делает «Далее» без правок (`komnaty-auto.ts`); выключатель TRIAL_KOMNATY_SHOW=1 возвращает таблицу
    it("показ выключен (по умолчанию): таблица → сразу go без правок, аренда снята, воркер берёт задание сразу; показ = «Далее» (пауза 0); человеку документа нет", async () => {
      const f = await taken();
      delete process.env.TRIAL_KOMNATY_SHOW;
      expect(await workerKomnaty(f)).toEqual({ status: 200, body: { ok: true } });
      expect(await job(f.id)).toMatchObject({ status: "queued", attempt: 0, lease_token: null, komnaty_state: "go", komnaty_pravki: { request_id: "auto-komnaty-go", pravki: [] } });
      const t = (await c().pg`select komnaty_shown_at = komnaty_go_at as same, next_run_at <= now() as due from trial_jobs where id = ${f.id}`)[0]!;
      expect(t).toEqual({ same: true, due: true });
      const { jobView } = await import("@/lib/trial/repo-public");
      expect((await jobView(f.id, KEY)) as unknown).toMatchObject({ komnaty: { state: "go", doc: null, auto: true } });
      expect((await workerKomnaty(f)).status).toBe(409);                              // старая аренда — уже не его
      const a = (await c().repo.claim("w-auto"))!;
      expect(a.komnaty).toEqual({ state: "go", pravki: [] });
      expect(a.id).toBe(f.id);
    });

    it("показ выключен, но квартиру выбирает человек (vyborNuzhen, квартир ≥ 2): таблица остаётся — ждёт «Далее»", async () => {
      const f = await taken();
      delete process.env.TRIAL_KOMNATY_SHOW;
      const cl = cell(3.2);
      const ekran = (apt: number) => ({
        v: 1, title: ["Вот что удалось найти на плане."], cols: ["Комната", "Длина", "Ширина", "Площадь"], note: null, empty: null,
        rows: [{ n: 0, name: "Кухня", outside: false, cells: { dlina: cl, shirina: cl, ploshchad: cl }, apt }],
        total: { name: "Общая площадь", cell: cl, living: null }, asks: [], apartments: 2, manyApts: true,
      });
      const doc = { ...ekran(2), sajt: null, sverka: null, vyborNuzhen: true, kvartiry: [{ apt: 1, summa: 29.9, doc: ekran(1) }, { apt: 2, summa: 25.5, doc: ekran(2) }] };
      expect((await post(import("@/app/api/trial/worker/komnaty/route"), { ...f, doc })).status).toBe(200);
      expect(await job(f.id)).toMatchObject({ status: "queued", komnaty_state: "wait", komnaty_pravki: null });
      expect(await c().repo.claim("w-wait")).toBeNull();
    });

    it("документ таблицы — только с ключом и только пока ждёт", async () => {
      const f = await waiting();
      const { jobView } = await import("@/lib/trial/repo-public");
      const own = await jobView(f.id, KEY);
      expect(own !== "expired" && own?.komnaty).toEqual({ state: "wait", doc: DOC, shownAt: expect.any(String), goAt: null, auto: false });
      const other = await jobView(f.id, "Z".repeat(22));
      expect(other !== "expired" && other?.komnaty).toEqual({ state: "wait", doc: null, shownAt: expect.any(String), goAt: null, auto: false });
      expect((await jobView(f.id)) as unknown).toMatchObject({ komnaty: { state: "wait", doc: null }, traceRunId: null });
      expect((await next(f.id, {})).status).toBe(202);
      expect((await jobView(f.id, KEY)) as unknown).toMatchObject({ komnaty: { state: "go", doc: null, auto: false } });
    });

    // T-pravila-98-dobavki (98б § 5 п.2): несколько квартир на листе — человек оставляет комментарий, он дословно доходит до воркера (в приписку Opus)
    it("«Далее» с комментарием: claim отдаёт comment без пробелов по краям; без него поля нет; длиннее 1000 знаков — 400", async () => {
      const f = await waiting();
      expect((await next(f.id, { comment: "x".repeat(1001) })).status).toBe(400);
      expect(await next(f.id, { comment: "  квартира слева, обведена красным  " })).toEqual({ status: 202, body: { ok: true, repeated: false } });
      const a = (await c().repo.claim("w-c"))!;
      expect(a.komnaty).toEqual({ state: "go", pravki: [], comment: "квартира слева, обведена красным" });
      const g = await waiting();
      expect((await next(g.id, { comment: "   " })).status).toBe(202);
      expect((await c().repo.claim("w-d"))!.komnaty).toEqual({ state: "go", pravki: [] });
    });

    it("«Далее»: чужой ключ 403, кривая строка 422, правки в claim, повтор 202, другой запрос 409", async () => {
      const f = await waiting();
      expect((await next(f.id, { k: "Z".repeat(22) })).status).toBe(403);
      expect((await next(f.id, { pravki: [{ stroka: 7, pole: "dlina", bylo: null, stalo: 3, vremya: "2026-11-29T10:00:00.000Z" }] })).status).toBe(422);
      const pravki = [{ stroka: 0, pole: "shirina", bylo: null, stalo: 3.1, vremya: "2026-11-29T10:00:00.000Z" },
        { stroka: "obshchaya", pole: "ploshchad", bylo: 41, stalo: 42.5, vremya: "2026-11-29T10:00:01.000Z" }];
      expect(await next(f.id, { pravki })).toEqual({ status: 202, body: { ok: true, repeated: false } });
      expect(await next(f.id, { pravki })).toEqual({ status: 202, body: { ok: true, repeated: true } });
      expect((await next(f.id, { request_id: "go-00000002" })).status).toBe(409);
      const a = (await c().repo.claim("w-2"))!;
      expect(a.id).toBe(f.id);
      expect(a.attempt).toBe(1);
      expect(a.komnaty).toEqual({ state: "go", pravki });
      expect((await next(f.id, { request_id: "go-00000003" })).status).toBe(409);
    });

    // T-try-taimer-2: точная пауза таймера — два момента в виде задания, пишутся один раз и не перезаписываются (`komnaty_at` — как было)
    it("komnaty.shownAt / goAt: таблица пришла — shownAt; «Далее» — goAt; повтор «Далее» и новая таблица их не двигают", async () => {
      const { jobView } = await import("@/lib/trial/repo-public");
      const view = async (id: string) => { const v = await jobView(id, KEY); return v !== "expired" ? v?.komnaty : undefined; };
      const f = await taken();
      expect(await view(f.id)).toBeNull();                           // таблицы ещё нет — и полей нет
      expect(await workerKomnaty(f)).toEqual({ status: 200, body: { ok: true } });
      const shown = (await view(f.id))!.shownAt!;
      expect(Date.parse(shown)).toBeGreaterThan(0);
      expect((await view(f.id))!.goAt).toBeNull();
      await c().pg`update trial_jobs set komnaty_shown_at = komnaty_shown_at - interval '1 minute' where id = ${f.id}`;     // «давно показана»: ниже видно, что не перезаписали
      const shownOld = (await view(f.id))!.shownAt!;
      expect(Date.parse(shownOld)).toBeLessThan(Date.parse(shown));
      expect((await next(f.id, {})).status).toBe(202);
      const go = (await view(f.id))!;
      expect(go).toMatchObject({ state: "go", shownAt: shownOld });
      expect(Date.parse(go.goAt!)).toBeGreaterThanOrEqual(Date.parse(shownOld));
      await c().pg`update trial_jobs set komnaty_go_at = komnaty_go_at - interval '1 minute' where id = ${f.id}`;
      const goOld = (await view(f.id))!.goAt!;
      expect((await next(f.id, {})).body).toEqual({ ok: true, repeated: true });                                           // повтор «Далее»
      expect((await view(f.id))!.goAt).toBe(goOld);
      const before = (await c().pg`select komnaty_at from trial_jobs where id = ${f.id}`)[0]!.komnaty_at as Date;
      expect(before).toBeInstanceOf(Date);                                                                                   // `komnaty_at` по-прежнему пишется
      const a = (await c().repo.claim("w-2"))!;
      expect(await workerKomnaty({ id: f.id, attempt: a.attempt, leaseToken: a.leaseToken })).toEqual({ status: 200, body: { ok: true } });   // таблица пришла снова
      expect(await view(f.id)).toMatchObject({ state: "wait", shownAt: shownOld, goAt: goOld });
    });

    it("без таблицы «Далее» не пускает: 409", async () => {
      const f = await taken();
      expect((await next(f.id, {})).status).toBe(409);
    });

    it("шаги: прогон try-etazhi, шаг = вызов, без ключей, номер в виде; повтор той же аренды — тот же прогон; чужая аренда 409", async () => {
      const f = await taken();
      const steps = [
        step("try_labels5", { params: { max_tokens: 900, headers: { Authorization: "Bearer x" }, api_key: SECRET }, outputText: `ответ Bearer ${"t".repeat(20)} ${SECRET}` }),
        step("try_labels6"),
        step("try_agent", { kind: "text", provider: "claude-cli", model: "claude-opus-5-5", promptText: `data:image/png;base64,${"A".repeat(80)}` }),
      ];
      const body = { status: "ok", steps, meta: { phase: "all", faktura: "/home/pakar/remlab-logs/try-faktura/x" } };
      expect((await workerTrace({ ...f, leaseToken: "X".repeat(32) }, body)).status).toBe(409);
      const r = await workerTrace(f, body);
      expect(r.status).toBe(200);
      const seq = Number(r.body.seq);
      expect(r.body).toMatchObject({ ok: true, repeated: false });
      expect((await workerTrace(f, body)).body).toEqual({ ok: true, seq, repeated: true });
      const [run] = await c().pg`select id, pipeline_id, status, meta, total_cost_usd from generation_runs where seq = ${seq}`;
      expect(run).toMatchObject({ pipeline_id: "try-etazhi", status: "ok", meta: expect.objectContaining({ trial_job_id: f.id, steps: 3, phase: "all" }) });
      expect(run!.total_cost_usd).toBeCloseTo(0.012);
      const st = await c().pg`select step_name, params, prompt_text, output_text from generation_steps where run_id = ${run!.id} order by idx`;
      expect(st.map((s) => s.step_name)).toEqual(["try_labels5", "try_labels6", "try_agent"]);
      const raw = JSON.stringify(st);
      expect(raw).not.toContain(SECRET);
      expect(raw).not.toContain("t".repeat(20));
      expect(raw).not.toContain("A".repeat(80));
      expect(st[0]!.params).toEqual({ max_tokens: 900 });
      expect((await job(f.id)).trace_seq).toBe(seq);
      const { jobView } = await import("@/lib/trial/repo-public");
      expect((await jobView(f.id)) as unknown).toMatchObject({ traceRunId: seq });
    });
  });
}
