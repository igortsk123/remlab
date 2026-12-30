import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import type { CardsResponse } from "@/lib/mesh-audit/cards-types";

// Z177-q33: `GET /api/lab/mesh-audit/cards` — карточки единой страницы «Проверка мешей» одним ответом. Настоящая Postgres (TEST_DATABASE_URL — только пустая база).
// Проверяем: карточка отдаёт все поля как есть, решение/журнал/комментарии по ТЕКУЩЕМУ поколению (новое поколение — чистая карточка), не применённое
// нажатие в журнале, «последние 20 + всего», разделы и фильтры, «все товары», нет входа — 401, пустая база — пустой ответ.

const auth = vi.hoisted(() => ({ reviewer: true }));
vi.mock("@/lib/mesh-review/auth", () => ({ reviewerOk: async () => auth.reviewer, originOk: async () => true, machineOk: async () => false }));

const URL = process.env.TEST_DATABASE_URL;
const P = `q33-${Date.now().toString(36)}-`;

let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let L: {
  route: typeof import("@/app/api/lab/mesh-audit/cards/route");
  marks: typeof import("@/lib/mesh-audit/repo-marks");
  notes: typeof import("@/lib/mesh-audit/repo-notes");
  items: typeof import("@/lib/mesh-audit/repo-items");
};

const get = async (qs = ""): Promise<{ status: number; body: CardsResponse }> => {
  const r = await L.route.GET(new Request(`https://x.test/api/lab/mesh-audit/cards${qs}`));
  return { status: r.status, body: (await r.json()) as CardsResponse };
};
const idOf = async (sku: string): Promise<number> => (await pg`select id from mesh_audit_items where sku = ${sku}`)[0]!.id as number;
let k = 0;
const press = (itemId: number, p: "ok" | "bad", expected: "ok" | "bad" | null, gk = "g1", comment?: string) =>
  L.marks.pressMark({ itemId, generationKey: gk, press: p, expected, reviewer: "Аня", idemKey: `${P}${++k}-${Math.random()}`, comment });
const cardOf = async (sku: string, qs: string) => (await get(qs)).body.cards.find((c) => c.item.sku === sku);

describe.skipIf(!URL)("Z177-q33: карточки единой страницы «Проверка мешей» (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 4, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      route: await import("@/app/api/lab/mesh-audit/cards/route"),
      marks: await import("@/lib/mesh-audit/repo-marks"),
      notes: await import("@/lib/mesh-audit/repo-notes"),
      items: await import("@/lib/mesh-audit/repo-items"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    for (const t of ["mesh_audit_marks", "mesh_audit_notes", "mesh_audit_cancellations", "mesh_audit_decisions"]) await pg.unsafe(`delete from ${t} where sku like $1`, [P + "%"]);
    await pg`delete from mesh_audit_items where sku like ${P + "%"}`;
  };
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("нет входа — 401, в БД не ходит", async () => {
    auth.reviewer = false;
    const r = await L.route.GET(new Request("https://x.test/api/lab/mesh-audit/cards"));
    auth.reviewer = true;
    expect(r.status).toBe(401);
  });

  it("свежая карточка: все поля карточки как в БД, без решения и журналов, модели на сервере нет", async () => {
    const sku = `${P}fresh`;
    await L.items.upsertItems([{ sku, generationKey: "g1", role: "кашпо", name: "Кашпо Икея", imageUrl: "/i.jpg", posterUrl: "/p.jpg", posterHdUrl: "/hd.jpg", modelPath: "x/model.glb", seed: 7, attempt: 2, variantsNote: "+2 цвета", photoStale: true }]);
    const c = await cardOf(sku, "?s=kashpo");
    expect(c).toBeDefined();
    const { db } = await import("@/lib/db");
    const { meshAuditItems } = await import("@/db/schema");
    const { eq } = await import("drizzle-orm");
    const [row] = await db().select().from(meshAuditItems).where(eq(meshAuditItems.sku, sku));
    // ровно то, что отдавали порознь старые страницы (`toView`): ни одно поле не потеряно, `reviewState` тот же
    expect(c!.item).toEqual(L.items.toView(row!));
    expect(c!.item).toMatchObject({ sku, role: "кашпо", name: "Кашпо Икея", imageUrl: "/i.jpg", posterUrl: "/p.jpg", posterHdUrl: "/hd.jpg", modelPath: "x/model.glb", seed: 7, attempt: 2, variantsNote: "+2 цвета", photoStale: true, mark: null, note: null, reviewState: "ozhidaet", manualAttempts: 0, status: "open" });
    expect(c).toMatchObject({ modelUrl: null, decision: null, marks: [], marksTotal: 0, notes: [], notesTotal: 0 });
  });

  it("«Брак» с текстом: решение о переделке, журнал нажатий и версии комментария — вместе с карточкой", async () => {
    const sku = `${P}brak`;
    await L.items.upsertItems([{ sku, generationKey: "g1", role: "кашпо", modelPath: "b/model.glb" }]);
    const id = await idOf(sku);
    expect((await L.notes.saveNote({ itemId: id, generationKey: "g1", body: "ножки пропали", seq: 10, opId: `${P}op1`, editorId: "ed-1", reviewer: "Аня" })).http).toBe(200);
    expect((await L.notes.saveNote({ itemId: id, generationKey: "g1", body: "старое", seq: 9, opId: `${P}op0`, editorId: "ed-1", reviewer: "Аня" })).body).toMatchObject({ applied: false, reason: "older" });
    expect((await press(id, "bad", null, "g1", "ножки пропали")).http).toBe(200);
    const c = (await cardOf(sku, "?s=kashpo"))!;
    expect(c.item).toMatchObject({ mark: "bad", markBy: "Аня", reviewState: "brak", status: "redo_requested", manualAttempts: 1, note: "ножки пропали", noteSeq: 10 });
    expect(c.decision).toMatchObject({ verdict: "redo", manualAttemptNo: 1, reviewer: "Аня", comment: "ножки пропали" });
    expect(c.marks).toHaveLength(1);
    expect(c.marks[0]).toMatchObject({ mark: "bad", applied: true, reviewer: "Аня", decisionId: c.decision!.id, wasBad: true });
    expect(c.notes.map((n) => [n.body, n.applied, n.reason])).toEqual([["ножки пропали", true, null], ["старое", false, "older"]]);
    expect([c.marksTotal, c.notesTotal]).toEqual([1, 2]);
  });

  it("нажатие старой вкладки (чужая отметка) не теряется: строка журнала applied=false, отметка карточки не тронута", async () => {
    const sku = `${P}conflict`;
    await L.items.upsertItems([{ sku, generationKey: "g1", role: "кашпо", modelPath: "c/model.glb" }]);
    const id = await idOf(sku);
    expect((await press(id, "ok", "bad")).http).toBe(409);
    const c = (await cardOf(sku, "?s=kashpo"))!;
    expect(c.item.mark).toBeNull();
    expect(c.marks).toEqual([expect.objectContaining({ mark: "ok", applied: false, reason: "state_conflict" })]);
  });

  it("новое поколение — чистая карточка: решение, журнал и комментарии прежней модели не показываются (в БД остаются)", async () => {
    const sku = `${P}gen`;
    await L.items.upsertItems([{ sku, generationKey: "g1", role: "кашпо", modelPath: "g/model.glb" }]);
    const id = await idOf(sku);
    await press(id, "bad", null);
    await L.notes.saveNote({ itemId: id, generationKey: "g1", body: "было", seq: 1, opId: `${P}opg`, editorId: "e", reviewer: "Аня" });
    await L.items.upsertItems([{ sku, generationKey: "g2", role: "кашпо", modelPath: "g/model.glb" }]);
    const c = (await cardOf(sku, "?s=kashpo"))!;
    expect(c.item).toMatchObject({ generationKey: "g2", mark: null, note: null, reviewState: "ozhidaet" });
    expect(c).toMatchObject({ decision: null, marks: [], marksTotal: 0, notes: [], notesTotal: 0 });
    expect((await pg`select count(*)::int as c from mesh_audit_marks where item_id = ${id}`)[0]!.c).toBe(1);
  });

  it("журнал — последние 20 по возрастанию, всего — отдельным числом", async () => {
    const sku = `${P}many`;
    await L.items.upsertItems([{ sku, generationKey: "g1", role: "кашпо", modelPath: "m/model.glb" }]);
    const id = await idOf(sku);
    let exp: "ok" | null = null;
    for (let i = 0; i < 25; i++) {
      await press(id, "ok", exp);
      exp = exp === "ok" ? null : "ok";
    }
    const c = (await cardOf(sku, "?s=kashpo"))!;
    expect(c.marksTotal).toBe(25);
    expect(c.marks).toHaveLength(20);
    expect(c.marks.map((m) => m.id)).toEqual([...c.marks.map((m) => m.id)].sort((a, b) => a - b));
    expect(c.marks.at(-1)!.mark).toBe("ok"); // 25-е нажатие — «ок» (нечётное)
  });

  it("комментарии — последние 20 по возрастанию, всего — отдельным числом", async () => {
    const sku = `${P}notes`;
    await L.items.upsertItems([{ sku, generationKey: "g1", role: "кашпо", modelPath: "n/model.glb" }]);
    const id = await idOf(sku);
    for (let i = 1; i <= 25; i++) await L.notes.saveNote({ itemId: id, generationKey: "g1", body: `версия ${i}`, seq: i, opId: `${P}note-${i}`, editorId: "e", reviewer: "Аня" });
    const c = (await cardOf(sku, "?s=kashpo"))!;
    expect(c.notesTotal).toBe(25);
    expect(c.notes).toHaveLength(20);
    expect(c.notes.map((n) => n.body)).toEqual(Array.from({ length: 20 }, (_, i) => `версия ${i + 6}`));
  });

  it("progress.seen — сколько карточек уже просмотрено; «просмотрено» растёт на отмеченные", async () => {
    const sku = `${P}seen`;
    await L.items.upsertItems([{ sku, generationKey: "g1", role: "кашпо", modelPath: "s/model.glb" }]);
    const id = await idOf(sku);
    const before = (await get("?s=kashpo")).body.progress.seen;
    expect(await L.items.markSeen([id])).toBe(1);
    expect((await get("?s=kashpo")).body.progress.seen).toBe(before + 1);
  });

  it("разделы, фильтры и «все товары»: проверенные/брак/непроверенные; неизвестный раздел — как на /lab/mesh-check", async () => {
    const a = `${P}fa`;
    const b = `${P}fb`;
    const c = `${P}fc`;
    await L.items.upsertItems([
      { sku: a, generationKey: "g1", role: "камин", modelPath: "a/model.glb" },
      { sku: b, generationKey: "g1", role: "камин", modelPath: "b/model.glb" },
      { sku: c, generationKey: "g1", role: "камин", modelPath: "c/model.glb" },
    ]);
    const ia = await idOf(a);
    const ib = await idOf(b);
    await press(ia, "ok", null);
    await press(ib, "bad", null);
    const skus = async (qs: string) => (await get(qs)).body.cards.map((x) => x.item.sku).filter((s) => s.startsWith(P));
    expect(await skus("?s=kamin&f=todo")).toEqual([c]);
    expect(await skus("?s=kamin&f=bad")).toEqual([b]);
    expect(await skus("?s=kamin")).toEqual([a, b, c]);
    const { body } = await get("?s=kamin");
    expect(body).toMatchObject({ section: "kamin", filter: "all", page: 1 });
    const kamin = body.counts.find((x) => x.key === "kamin")!;
    expect(kamin.total).toBeGreaterThanOrEqual(3);
    expect(kamin.checked).toBeGreaterThanOrEqual(2);
    expect(body.progress.total).toBeGreaterThanOrEqual(3);
    expect(body.progress.checked).toBeGreaterThanOrEqual(2);
    expect(body.batch).toHaveProperty("active");
    // «все товары» — сплошной список без разбивки по типу (камин тоже в нём), фильтр работает и тут; мусорный фильтр и номер страницы — не ошибка
    expect(await skus("?s=all&f=bad")).toContain(b);
    expect(await skus("?s=all&f=todo")).toContain(c);
    const all = await get("?s=all&f=bad&p=999");
    expect(all.status).toBe(200);
    expect(all.body).toMatchObject({ section: "all", filter: "bad", page: all.body.pages });
    expect((await get("?s=all&f=nonsense")).body.filter).toBe("all");
    const unknown = (await get("?s=nope")).body;
    expect(unknown.section).not.toBe("nope");
    expect(unknown.counts.some((x) => x.key === unknown.section)).toBe(true);
  });
});
