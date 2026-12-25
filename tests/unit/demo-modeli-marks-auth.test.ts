import { createHmac } from "node:crypto";
import { beforeEach, describe, expect, it, vi } from "vitest";

// Z126: «Брак» на страницах моделей — вход владельца НАСТОЯЩИЙ (lib/mesh-review/auth не подменён): без куки — 401, с подделанной в тесте кукой
// владельца (подпись от тестового секрета) — 200 и запись. Подменены только next/headers (кука, origin) и слой БД (в тестах проекта нет Postgres).

const env = vi.hoisted(() => ({ cookie: undefined as string | undefined, origin: undefined as string | undefined }));
const db = vi.hoisted(() => ({ rows: vi.fn() }));

vi.mock("next/headers", () => ({
  cookies: async () => ({ get: (n: string) => (n === "mesh_review" && env.cookie !== undefined ? { value: env.cookie } : undefined) }),
  headers: async () => ({ get: (n: string) => (n === "origin" ? (env.origin ?? null) : n === "host" ? "app" : null) }),
}));
vi.mock("@/lib/trial/sql", () => ({ rows: db.rows }));

const SECRET = "test-secret-z126";
const vladelec = () => createHmac("sha256", SECRET).update("mesh-review-ok").digest("hex"); // как lib/mesh-review/auth.ts::cookieValue
const body = { page: "k6-pyatna-z116", item: "112923_17752602959412465373", bad: true };
const post = (b: unknown) => new Request("http://app/api/lab/demo-modeli/marks", { method: "POST", body: JSON.stringify(b), headers: { "content-type": "application/json" } });

async function route() {
  vi.resetModules();
  process.env.MESH_REVIEW_SECRET = SECRET;
  return import("@/app/api/lab/demo-modeli/marks/route");
}

beforeEach(() => {
  env.cookie = undefined;
  env.origin = undefined;
  db.rows.mockReset();
  db.rows.mockResolvedValue([]);
});

describe("«Брак» с настоящим входом владельца", () => {
  it("без куки — 401 и в БД ничего", async () => {
    const { POST, GET } = await route();
    expect((await POST(post(body))).status).toBe(401);
    expect((await GET(new Request("http://app/m?page=k6-pyatna-z116"))).status).toBe(401);
    expect(db.rows).not.toHaveBeenCalled();
  });
  it("чужая кука — 401", async () => {
    env.cookie = "0".repeat(64);
    const { POST } = await route();
    expect((await POST(post(body))).status).toBe(401);
    expect(db.rows).not.toHaveBeenCalled();
  });
  it("секрета в окружении нет — не пускает никого (fail-closed), даже с «правильной» кукой", async () => {
    env.cookie = vladelec();
    vi.resetModules();
    delete process.env.MESH_REVIEW_SECRET;
    const { POST } = await import("@/app/api/lab/demo-modeli/marks/route");
    expect((await POST(post(body))).status).toBe(401);
  });
  it("кука владельца (подделана в тесте) — 200, запись одним оператором с нужной страницей и товаром", async () => {
    env.cookie = vladelec();
    const { POST } = await route();
    const r = await POST(post(body));
    expect(r.status).toBe(200);
    expect(await r.json()).toEqual({ ok: true, item: body.item, bad: true });
    expect(db.rows).toHaveBeenCalledTimes(1);
    const q = JSON.stringify(db.rows.mock.calls[0]);
    expect(q).toContain("demo_modeli_marks");
    expect(q).toContain(body.page);
    expect(q).toContain(body.item);
  });
  it("с кукой, но с чужого сайта — 403; GET с кукой отдаёт список", async () => {
    env.cookie = vladelec();
    env.origin = "https://evil.example";
    const { POST, GET } = await route();
    expect((await POST(post(body))).status).toBe(403);
    expect(db.rows).not.toHaveBeenCalled();
    db.rows.mockResolvedValueOnce([{ item: body.item }]);
    const g = await GET(new Request("http://app/m?page=k6-pyatna-z116"));
    expect(g.status).toBe(200);
    expect(await g.json()).toEqual({ page: "k6-pyatna-z116", bad: [body.item] });
  });
});
