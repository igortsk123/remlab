import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

// Z4465 (доделка к Z4378, ДОСТУП): выгрузка CSV товаров — при СБОЕ проверки права (база недоступна, исключение) ручка отвечает отказом, файл не отдаётся.
// В Z4378 выжила поломка D («при сбое базы вход пропускается»): там база настоящая и исправная, сбой не воспроизводился.
// Здесь база подменена: `rows` (запрос «вход отозван?») падает разными способами; подделок не нужно — cookie владельца НАСТОЯЩАЯ, то есть
// единственное, что отличает «пустить» от «не пустить», — как код ведёт себя при сбое. Читаем и ручку `GET /api/admin/magaziny/[mid]/tovary.csv`, и саму проверку
// (`adminTokenLive`, `isAdminRequest`). Выгрузка и счётчик запросов тоже подменены: видно, что при отказе до них дело НЕ дошло (ни файла, ни расхода лимита).
// По коду: `lib/admin/session.ts` → `adminTokenLive` ловит сбой и отвечает «не пускать» (`return false`) — дыры нет, тест фиксирует правильное поведение.
// Без базы и без сети — идёт везде (в отличие от lk-tovary-csv-role-db.test.ts, которому нужна пустая PostgreSQL).

const h = vi.hoisted(() => ({
  rows: vi.fn(),
  guard: vi.fn(),
  handleTovary: vi.fn(),
}));
vi.mock("@/lib/trial/sql", () => ({ rows: h.rows }));
vi.mock("@/lib/ratelimit/http", () => ({ guard: h.guard }));
vi.mock("@/lib/admin/magaziny/handlers", () => ({ handleTovary: h.handleTovary }));

const KEY = "o".repeat(40);
const CSV_BODY = "\uFEFFНазвание;Артикул\r\nСтол;A1\r\n";

describe("Товары: выгрузка CSV — сбой проверки права = отказ", () => {
  let admin: typeof import("@/lib/admin/session");
  let csv: typeof import("@/app/api/admin/magaziny/[mid]/tovary.csv/route");
  const prevKey = process.env.TRIAL_OWN_KEY;
  const mid = { params: Promise.resolve({ mid: "900001" }) };

  beforeAll(async () => {
    process.env.TRIAL_OWN_KEY = KEY;
    admin = await import("@/lib/admin/session");
    csv = await import("@/app/api/admin/magaziny/[mid]/tovary.csv/route");
  });
  afterAll(() => {
    if (prevKey === undefined) delete process.env.TRIAL_OWN_KEY;
    else process.env.TRIAL_OWN_KEY = prevKey;
  });
  beforeEach(() => {
    h.rows.mockReset();
    h.guard.mockReset().mockResolvedValue(null);
    h.handleTovary.mockReset().mockImplementation(
      async () => new Response(CSV_BODY, { status: 200, headers: { "Content-Type": "text/csv; charset=utf-8", "Content-Disposition": 'attachment; filename="tovary-x.csv"' } }),
    );
  });

  const ownerReq = (now = Date.now()) =>
    new Request("https://x.test/api/admin/magaziny/900001/tovary.csv", { headers: { cookie: `${admin.ADMIN_COOKIE}=${admin.signAdminToken(now)!}` } });
  const noFile = async (r: Response) => {
    expect(r.status).toBe(404);
    expect(r.headers.get("content-type") ?? "").not.toMatch(/csv/);
    expect(r.headers.get("content-disposition")).toBeNull();
    expect(await r.text()).not.toContain("Артикул");
    expect(h.handleTovary).not.toHaveBeenCalled();   // выгрузка не собиралась вовсе
    expect(h.guard).not.toHaveBeenCalled();          // и лимит выгрузок не тронут: отказ раньше него
  };

  it("контроль: база исправна и вход не отозван — 200 и файл (значит, отказ ниже — от сбоя, а не «всегда 404»)", async () => {
    h.rows.mockResolvedValue([]);
    const r = await csv.GET(ownerReq(), mid);
    expect(r.status).toBe(200);
    expect(r.headers.get("content-type")).toBe("text/csv; charset=utf-8");
    expect(await r.text()).toContain("Артикул");
    expect(h.rows).toHaveBeenCalledTimes(1);          // проверка «отозван ли вход» действительно спрашивает базу
    expect(h.handleTovary).toHaveBeenCalledTimes(1);
  });

  it("контроль: вход отозван (база вернула строку) — 404, файла нет", async () => {
    h.rows.mockResolvedValue([{ x: 1 }]);
    await noFile(await csv.GET(ownerReq(), mid));
  });

  it("база недоступна (запрос отклонён ошибкой) — 404, файл не отдаётся, настоящая cookie владельца не спасает", async () => {
    h.rows.mockRejectedValue(new Error("connect ECONNREFUSED 127.0.0.1:5432"));
    await noFile(await csv.GET(ownerReq(), mid));
    expect(h.rows).toHaveBeenCalledTimes(1);
  });

  it("запрос к базе бросает исключение сразу (не отклонённое обещание) — 404, а не сбой ручки", async () => {
    h.rows.mockImplementation(() => {
      throw new Error("pool is closed");
    });
    await noFile(await csv.GET(ownerReq(), mid));
  });

  it("сбой не «ошибкой», а чем угодно (строка, null, таймаут) — всё равно отказ", async () => {
    for (const why of ["timeout", null, undefined, { code: "57P01" }]) {
      h.rows.mockReset().mockRejectedValue(why);
      h.handleTovary.mockClear();
      h.guard.mockClear();
      await noFile(await csv.GET(ownerReq(), mid));
    }
  });

  it("после сбоя база ожила — та же cookie снова выгружает (сбой не «запоминается» навсегда, отказ только на время сбоя)", async () => {
    // один и тот же вход в обеих попытках
    const cookie = `${admin.ADMIN_COOKIE}=${admin.signAdminToken(Date.now())!}`;
    const again = () => new Request("https://x.test/api/admin/magaziny/900001/tovary.csv", { headers: { cookie } });
    h.rows.mockRejectedValueOnce(new Error("down"));
    await noFile(await csv.GET(again(), mid));
    h.rows.mockResolvedValue([]);
    expect((await csv.GET(again(), mid)).status).toBe(200);
  });

  it("сама проверка: сбой проверки отозванных — «не пускать» (adminTokenLive и isAdminRequest), при исправной — «пускать»", async () => {
    const now = Date.now();
    const token = admin.signAdminToken(now)!;
    const boom = async () => {
      throw new Error("db down");
    };
    expect(await admin.adminTokenLive(token, now, process.env, boom)).toBe(false);
    expect(await admin.adminTokenLive(token, now, process.env, async () => false)).toBe(true);
    expect(await admin.adminTokenLive(token, now, process.env, async () => true)).toBe(false);
    const req = new Request("https://x.test/x", { headers: { cookie: `${admin.ADMIN_COOKIE}=${token}` } });
    expect(await admin.isAdminRequest(req, now, process.env, boom)).toBe(false);
    expect(await admin.isAdminRequest(req, now, process.env, async () => false)).toBe(true);
  });
});
