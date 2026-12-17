import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// «Планировка некорректна» на /try (Z44, К13) на НАСТОЯЩЕЙ Postgres: миграция 060, ручка `POST /api/trial/<id>/nekorrektna`, запись случая
// (строка + папка `<том>/<id>/nekorrektna/`), условия (0 правок осталось, правка не идёт, план не подтверждён), повторы, ключ, поле `nekorrektna`
// в `GET edits`, читатели для К14 (`spisok`, `poluchit`, `razobrat`). Гоняется только при TEST_DATABASE_URL, иначе пропускается.
// Задания и правки сеются прямой вставкой (воркер К5 и модель правки не вызываются): общая БД, чужие задания не трогаем.

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `trial-nekorrektna-${process.pid}`);
const KEY = "K".repeat(22);
const sha = (s: string) => createHash("sha256").update(s, "utf8").digest("hex");
const bundle = (id: string, v: number) => JSON.stringify({ trial: { job_id: id }, rev: v });
const rid = (n: number) => `req-${String(n).padStart(8, "0")}`;

let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let tok: typeof import("@/lib/token");
let bundles: typeof import("@/lib/trial/bundle");
let repo: typeof import("@/lib/trial/repo-nekorrektna");
let route: typeof import("@/app/api/trial/[id]/nekorrektna/route");
let status: typeof import("@/lib/trial/repo-plan-status");

async function job(version = 1): Promise<string> {
  const id = tok.randomToken();
  const { editKeyHash } = await import("@/lib/trial/edit-key");
  await pg`insert into trial_jobs (id, status, stage, input_mime, input_bytes, edit_key_hash, bundle_version, result_version, bundle_hash, input_path)
    values (${id}, 'done', 'done', 'image/png', 100, ${editKeyHash(KEY)}, ${version}, ${version}, ${sha(bundle(id, version))}, ${`${id}.png`})`;
  for (let v = 1; v <= version; v++) await bundles.writeBundle(DIR, id, v, bundle(id, v));
  return id;
}

type Edit = { status: "queued" | "running" | "done" | "failed"; baza: number; result?: number | null; reshenie?: string | null };
async function edit(id: string, n: number, o: Edit): Promise<void> {
  const rb = tok.randomToken();
  await pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind, status, result_version)
    values (${rb}, ${id}, ${`z44-${rid(n)}`}, '[]'::jsonb, ${o.baza}, 'oblast', ${o.status}, ${o.result ?? null})`;
  await pg`insert into trial_dorabotki (id, job_id, nomer, request_id, oblasti, baza_version, rebuild_id, reshenie)
    values (${tok.randomToken()}, ${id}, ${n}, ${rid(n)}, ${JSON.stringify([{ n: 1, uroven: null, oblast_m: { x1: 1, y1: 1, x2: 3, y2: 3 } }])}::jsonb,
      ${o.baza}, ${rb}, ${o.reshenie ?? null})`;
}

/** Журнал К3 для правки `n`: часть файлов, вложенная папка и симлинк наружу (его копировать нельзя). */
async function journal(id: string, n: number): Promise<string> {
  const d = path.join(DIR, id, "dorabotka", String(n).padStart(2, "0"));
  await fs.mkdir(path.join(d, "sub"), { recursive: true });
  await fs.writeFile(path.join(d, "02-vektor-do.json"), `{"do":${n}}`);
  await fs.writeFile(path.join(d, "07-vektor-posle.json"), `{"posle":${n}}`);
  await fs.writeFile(path.join(d, "08-meta.json"), `{"nomer":${n}}`);
  await fs.writeFile(path.join(d, "sub", "x.txt"), "x");
  await fs.symlink("/etc/hostname", path.join(d, "naruzhu"));
  return d;
}

/** Две успешные правки: версии тура 1 → 2 → 3, у человека на странице 3. */
async function twoEdits(withJournals = true): Promise<string> {
  const id = await job(3);
  await edit(id, 1, { status: "done", baza: 1, result: 2, reshenie: "prinyato" });
  await edit(id, 2, { status: "done", baza: 2, result: 3 });
  if (withJournals) { await journal(id, 1); await journal(id, 2); }
  return id;
}

let hits = 0;   // свой адрес на каждый запрос: счётчик лимита (120/мин на адрес, в БД) общий с тестами К4 и не должен их задеть
async function send(id: string, b: Record<string, unknown>) {
  const ip = `10.${process.pid % 250}.${(++hits >> 8) & 255}.${hits & 255}`;
  const r = await route.POST(new Request(`http://app/api/trial/${id}/nekorrektna`, { method: "POST", headers: { "x-forwarded-for": ip }, body: JSON.stringify(b) }), { params: Promise.resolve({ id }) });
  return { status: r.status, body: (await r.json()) as Record<string, unknown> };
}
const da = (id: string, n = 1, over: Record<string, unknown> = {}) => send(id, { k: KEY, request_id: rid(100 + n), ...over });
const rowsOf = (id: string) => pg`select * from trial_nekorrektnye where job_id = ${id}`;
const caseDir = (id: string) => path.join(DIR, id, "nekorrektna");
const read = (id: string, f: string) => fs.readFile(path.join(caseDir(id), f), "utf8");
const exists = (p: string) => fs.lstat(p).then(() => true, () => false);

describe.skipIf(!URL)("планировка некорректна: таблица, ручка, запись случая, читатели (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.TRIAL_DORABOTKA = "1";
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
    bundles = await import("@/lib/trial/bundle");
    repo = await import("@/lib/trial/repo-nekorrektna");
    route = await import("@/app/api/trial/[id]/nekorrektna/route");
    status = await import("@/lib/trial/repo-plan-status");
  }, TRIAL_DB_LOCK_WAIT_MS);

  afterAll(async () => {
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true });
    delete process.env.DATABASE_URL;
    delete process.env.TRIAL_DORABOTKA;
  });

  it("миграция 060 повторяется; одна строка на задание; снятие задания убирает случай", async () => {
    const text = await fs.readFile(path.join(process.cwd(), "db/init/060-trial-nekorrektnye.sql"), "utf8");
    await pg.unsafe(text);
    await pg.unsafe(text);
    const id = await twoEdits(false);
    await pg`insert into trial_nekorrektnye (job_id) values (${id})`;
    await expect(pg`insert into trial_nekorrektnye (job_id) values (${id})`).rejects.toThrow();
    await expect(pg`update trial_nekorrektnye set status = 'prochee' where job_id = ${id}`).rejects.toThrow();
    await expect(pg`update trial_nekorrektnye set vybrano_nomer = 3 where job_id = ${id}`).rejects.toThrow();
    await pg`delete from trial_jobs where id = ${id}`;
    expect(await rowsOf(id)).toHaveLength(0);
  });

  it("«Да» при 0 правках → 200, строка и файлы на месте, версии и журналы побайтно, `nekorrektna:true` в edits", async () => {
    const id = await twoEdits();
    expect((await status.editsView(id, KEY, DIR) as { dorabotka?: { nekorrektna: boolean } }).dorabotka?.nekorrektna).toBe(false);
    const r = await da(id);
    expect(r).toEqual({ status: 200, body: { ok: true, repeated: false, nekorrektna: true } });
    const [row] = await rowsOf(id);
    expect(row).toMatchObject({ status: "novaya", note: null, razobrana_at: null, vybrano_nomer: 2 });
    for (const v of [0, 1, 2]) expect(await read(id, `versiya-${v}.json`)).toBe(bundle(id, v + 1));
    expect(await read(id, "dorabotka-1/02-vektor-do.json")).toBe(`{"do":1}`);
    expect(await read(id, "dorabotka-2/07-vektor-posle.json")).toBe(`{"posle":2}`);
    expect(await read(id, "dorabotka-1/sub/x.txt")).toBe("x");
    expect(await exists(path.join(caseDir(id), "dorabotka-1", "naruzhu"))).toBe(false);   // симлинк не копируется
    expect(JSON.parse(await read(id, "snimok.json"))).toEqual(row!.snimok);
    expect(row!.snimok).toMatchObject({
      versii: [
        { nomer: 0, podpis: "iskhodnaya", version: 1, plan_path: "nekorrektna/versiya-0.json" },
        { nomer: 1, podpis: "pervaya", version: 2, plan_path: "nekorrektna/versiya-1.json" },
        { nomer: 2, podpis: "vtoraya", version: 3, plan_path: "nekorrektna/versiya-2.json" },
      ],
      dorabotki: [
        { nomer: 1, sostoyanie: "prinyato", result_version: 2, zhurnal_dir: "nekorrektna/dorabotka-1" },
        { nomer: 2, sostoyanie: "gotovo", result_version: 3, zhurnal_dir: "nekorrektna/dorabotka-2" },
      ],
      foto: { path: `${id}.png` }, vybrano_nomer: 2, request_id: rid(101),
    });
    expect(row!.snimok.zhurnal).toBeUndefined();
    expect((await status.editsView(id, KEY, DIR) as { dorabotka?: { nekorrektna: boolean } }).dorabotka?.nekorrektna).toBe(true);
  });

  it("правки ещё есть (0 или 1 истрачена) → 409 ne_ischerpano, записи нет; идёт или ждёт правка → 409 idet_pravka", async () => {
    const a = await job();
    expect(await da(a)).toMatchObject({ status: 409, body: { ok: false, error: "ne_ischerpano" } });
    await edit(a, 1, { status: "done", baza: 1, result: 2 });
    expect(await da(a)).toMatchObject({ status: 409, body: { error: "ne_ischerpano" } });
    expect(await rowsOf(a)).toHaveLength(0);
    expect(await exists(caseDir(a))).toBe(false);
    const b = await job(2);
    await edit(b, 1, { status: "done", baza: 1, result: 2 });
    await edit(b, 2, { status: "running", baza: 2 });
    expect(await da(b)).toMatchObject({ status: 409, body: { error: "idet_pravka" } });
    const c = await job();
    await edit(c, 1, { status: "queued", baza: 1 });
    expect(await da(c)).toMatchObject({ status: 409, body: { error: "idet_pravka" } });
    expect(await rowsOf(b)).toHaveLength(0);
    // сбойные правки не тратят: две сбойные и одна успешная — правки ещё есть
    const d = await job(2);
    await edit(d, 1, { status: "failed", baza: 1 });
    await edit(d, 2, { status: "done", baza: 1, result: 2 });
    expect(await da(d)).toMatchObject({ status: 409, body: { error: "ne_ischerpano" } });
  });

  it("после «Подтвердить планировку» → 409 uzhe_podtverzhdeno; но повтор уже записанного «Да» по подтверждённому заданию — repeated", async () => {
    const id = await twoEdits(false);
    await pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind, status, progress)
      values (${tok.randomToken()}, ${id}, 'confirm-req-1', '[]'::jsonb, 3, 'edit', 'done', '{"confirm": true}'::jsonb)`;
    expect(await da(id)).toMatchObject({ status: 409, body: { error: "uzhe_podtverzhdeno" } });
    expect(await rowsOf(id)).toHaveLength(0);
    const other = await twoEdits(false);
    expect((await da(other)).status).toBe(200);
    await pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind, status, progress)
      values (${tok.randomToken()}, ${other}, 'confirm-req-2', '[]'::jsonb, 3, 'edit', 'done', '{"confirm": true}'::jsonb)`;
    expect(await da(other)).toEqual({ status: 200, body: { ok: true, repeated: true, nekorrektna: true } });   // человек подтвердил любую версию — случай остаётся
  });

  it("повтор request_id и повторное «Да» (новый request_id) → repeated, одна запись, файлы те же; параллельные «Да» — одна запись", async () => {
    const id = await twoEdits();
    expect((await da(id, 1)).body).toMatchObject({ repeated: false });
    const before = await read(id, "snimok.json");
    expect(await da(id, 1)).toEqual({ status: 200, body: { ok: true, repeated: true, nekorrektna: true } });
    expect(await da(id, 2)).toEqual({ status: 200, body: { ok: true, repeated: true, nekorrektna: true } });
    expect(await rowsOf(id)).toHaveLength(1);
    expect(await read(id, "snimok.json")).toBe(before);
    const par = await twoEdits();
    const got = await Promise.all([da(par, 1), da(par, 2), da(par, 3)]);
    expect(got.map((g) => g.status)).toEqual([200, 200, 200]);
    expect(got.filter((g) => g.body.repeated === false)).toHaveLength(1);
    expect(await rowsOf(par)).toHaveLength(1);
  });

  it("ключ: без `k`, чужой `k`, не тот вид — 403; нет задания — 404; лишнее поле, плохой request_id — 422; выключено — 404; записи при отказах нет", async () => {
    const id = await twoEdits(false);
    expect((await send(id, { request_id: rid(1) })).status).toBe(403);
    expect(await send(id, { k: "X".repeat(22), request_id: rid(1) })).toMatchObject({ status: 403, body: { error: "forbidden" } });
    expect((await send(id, { k: "коротко", request_id: rid(1) })).status).toBe(403);
    expect((await send(tok.randomToken(), { k: KEY, request_id: rid(1) })).status).toBe(404);
    expect(await send(id, { k: KEY, request_id: rid(1), lishnee: 1 })).toMatchObject({ status: 422, body: { error: "bad_request" } });
    expect((await send(id, { k: KEY, request_id: "x" })).status).toBe(422);
    expect((await send(id, { k: KEY })).status).toBe(422);
    expect(await rowsOf(id)).toHaveLength(0);
    process.env.TRIAL_DORABOTKA = "0";
    try { expect(await da(id)).toMatchObject({ status: 404, body: { error: "not_found" } }); } finally { process.env.TRIAL_DORABOTKA = "1"; }
    expect(await rowsOf(id)).toHaveLength(0);
    await pg`update trial_jobs set status = 'expired' where id = ${id}`;
    expect((await da(id)).status).toBe(410);
  });

  it("2 версии: вторая правка без результата (версии тура у неё нет) — в снимке две версии, запись есть", async () => {
    const id = await job(2);
    await edit(id, 1, { status: "done", baza: 1, result: 2, reshenie: "prinyato" });
    await edit(id, 2, { status: "done", baza: 2, result: null });
    expect((await da(id)).status).toBe(200);
    const [row] = await rowsOf(id);
    expect(row!.snimok.versii.map((v: { nomer: number; version: number }) => [v.nomer, v.version])).toEqual([[0, 1], [1, 2]]);
    expect(row).toMatchObject({ vybrano_nomer: 1 });
    expect(row!.snimok.dorabotki).toHaveLength(2);
    expect(await exists(path.join(caseDir(id), "versiya-2.json"))).toBe(false);
  });

  it("нет журнала на томе → запись есть, `zhurnal: net`, `zhurnal_dir: null`; нет байтов версии — вектор из журнала, иначе `plan_path: null`", async () => {
    const a = await twoEdits(false);
    expect((await da(a)).status).toBe(200);
    const [ra] = await rowsOf(a);
    expect(ra!.snimok.zhurnal).toBe("net");
    expect(ra!.snimok.dorabotki.map((d: { zhurnal_dir: string | null }) => d.zhurnal_dir)).toEqual([null, null]);
    expect(await exists(path.join(caseDir(a), "dorabotka-1"))).toBe(false);
    expect(await read(a, "versiya-0.json")).toBe(bundle(a, 1));
    // чистка версий (KEEP_VERSIONS=2) стёрла исходную и 1-ю: исходная — из `02-vektor-do.json` правки 1, 1-я — из `07-vektor-posle.json`
    const b = await twoEdits();
    await bundles.pruneBundles(DIR, b, 3);
    expect((await da(b)).status).toBe(200);
    const [rb] = await rowsOf(b);
    expect(rb!.snimok.versii[0]).toMatchObject({ nomer: 0, plan_path: "nekorrektna/versiya-0.json", istochnik: "zhurnal" });
    expect(rb!.snimok.versii[2].istochnik).toBeUndefined();
    expect(await read(b, "versiya-0.json")).toBe(`{"do":1}`);
    expect(await read(b, "versiya-1.json")).toBe(`{"posle":1}`);
    expect(await read(b, "versiya-2.json")).toBe(bundle(b, 3));
    // нет ни байтов, ни журнала — версия остаётся в списке без файла
    const c = await twoEdits(false);
    await bundles.pruneBundles(DIR, c, 3);
    expect((await da(c)).status).toBe(200);
    const [rc] = await rowsOf(c);
    expect(rc!.snimok.versii.map((v: { plan_path: string | null }) => v.plan_path)).toEqual([null, null, "nekorrektna/versiya-2.json"]);
  });

  it("какую версию держал человек: по номеру версии тура и (после «выбрать версию» копией вперёд) по тем же байтам; не определить — null", async () => {
    const a = await twoEdits(false);   // человек вернулся на исходную копией вперёд: тур 4 с байтами версии 1
    await bundles.writeBundle(DIR, a, 4, bundle(a, 1));
    await pg`update trial_jobs set bundle_version = 4, result_version = 4, bundle_hash = ${sha(bundle(a, 1))} where id = ${a}`;
    await da(a);
    expect((await rowsOf(a))[0]).toMatchObject({ vybrano_nomer: 0 });
    const b = await twoEdits(false);
    await pg`update trial_jobs set bundle_version = 7, bundle_hash = ${sha("чужое")} where id = ${b}`;
    await da(b);
    expect((await rowsOf(b))[0]!.vybrano_nomer).toBeNull();
  });

  it("сбой записи на диск откатывает строку (500), повторное «Да» после починки проходит", async () => {
    const id = await twoEdits(false);
    const root = path.join(DIR, id);
    await fs.chmod(root, 0o500);
    try {
      expect(await da(id)).toMatchObject({ status: 500, body: { error: "zapis_ne_udalas" } });
      expect(await rowsOf(id)).toHaveLength(0);
    } finally { await fs.chmod(root, 0o750); }
    expect((await da(id)).status).toBe(200);
    expect(await rowsOf(id)).toHaveLength(1);
    expect((await fs.readdir(root)).filter((n) => n.endsWith(".tmp"))).toEqual([]);
  });

  it("чистка версий (`pruneBundles`) папку случая не трогает", async () => {
    const id = await twoEdits();
    await da(id);
    await bundles.pruneBundles(DIR, id, 99, Date.now() + 10 * 3_600_000);
    expect(await read(id, "versiya-0.json")).toBe(bundle(id, 1));
    expect(await exists(path.join(caseDir(id), "dorabotka-1", "08-meta.json"))).toBe(true);
  });

  it("`sozdat` без ключа (свои вызовы) пишет случай; читатели: poluchit, spisok (статус, страницы по `cursor`), razobrat", async () => {
    const ids: string[] = [];
    for (let i = 0; i < 3; i++) {
      const id = await twoEdits(false);
      expect(await repo.sozdat(id, rid(200 + i))).toMatchObject({ ok: true, repeated: false });
      ids.push(id);
      await new Promise((r) => setTimeout(r, 5));
    }
    expect(await repo.sozdat(ids[0]!, rid(299))).toMatchObject({ ok: true, repeated: true });
    const one = (await repo.spisok({ limit: 200 })).filter((r) => ids.includes(r.job_id));
    expect(one.map((r) => r.job_id)).toEqual([...ids].reverse());   // новые сверху
    expect(one[0]).toMatchObject({ status: "novaya", note: null, razobrana_at: null, vybrano_nomer: 2 });
    expect(one[0]!.created_at).toMatch(/^\d{4}-\d\d-\d\dT[\d:.]+Z$/);
    const got = await repo.poluchit(one[1]!.id);
    expect(got).toEqual(one[1]);
    expect(got!.snimok.versii).toHaveLength(3);
    // постранично: limit 2 → курсор = id последней
    const seen: string[] = [];
    let cursor: string | undefined;
    for (let guard = 0; guard < 500; guard++) {
      const page = await repo.spisok({ limit: 2, ...(cursor ? { cursor } : {}) });
      if (!page.length) break;
      expect(page.length).toBeLessThanOrEqual(2);
      seen.push(...page.map((r) => r.id));
      cursor = page[page.length - 1]!.id;
    }
    expect(new Set(seen).size).toBe(seen.length);
    expect(seen.filter((s) => one.some((o) => o.id === s))).toEqual(one.map((o) => o.id));
    // «разобрано»
    const done = await repo.razobrat(one[0]!.id, "Стена не нарисована, модель не поняла лист");
    expect(done).toMatchObject({ id: one[0]!.id, status: "razobrana", note: "Стена не нарисована, модель не поняла лист" });
    expect(done!.razobrana_at).toMatch(/Z$/);
    expect((await repo.spisok({ status: "razobrana", limit: 200 })).map((r) => r.id)).toContain(one[0]!.id);
    expect((await repo.spisok({ status: "novaya", limit: 200 })).map((r) => r.id)).not.toContain(one[0]!.id);
    expect(await repo.razobrat(tok.randomToken(), "x")).toBeNull();
    expect(await repo.razobrat("not-a-uuid", "x")).toBeNull();
    expect(await repo.poluchit("00000000-0000-0000-0000-000000000000")).toBeNull();
    expect(await repo.poluchit("not-a-uuid")).toBeNull();
    expect(await repo.spisok({ limit: 5, cursor: "not-a-uuid" })).toEqual([]);
  });
});
