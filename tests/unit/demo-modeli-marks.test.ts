import { beforeEach, describe, expect, it, vi } from "vitest";

// Ручка «Брак» страниц демо моделей (Z98): вход владельца, разбор тела, желаемое состояние. Слой БД подменён (в тестах проекта нет Postgres).

const auth = vi.hoisted(() => ({ reviewer: true, origin: true }));
const repo = vi.hoisted(() => ({ badItems: vi.fn(), setMark: vi.fn() }));

vi.mock("@/lib/mesh-review/auth", () => ({ reviewerOk: async () => auth.reviewer, originOk: async () => auth.origin }));
vi.mock("@/lib/trial/sql", () => ({ rows: vi.fn() }));

import { ITEM_RE, MarkBody, PAGE_RE } from "@/lib/demo-modeli/marks";

vi.mock("@/lib/demo-modeli/marks", async (orig) => ({ ...(await orig<typeof import("@/lib/demo-modeli/marks")>()), badItems: repo.badItems, setMark: repo.setMark }));

import { GET, POST } from "@/app/api/lab/demo-modeli/marks/route";

const post = (body: BodyInit) => new Request("http://app/api/lab/demo-modeli/marks", { method: "POST", body, headers: { "content-type": "application/json" } });
const ok = { page: "demo-modeli-1221", item: "112923_11848980074285368946", bad: true };

beforeEach(() => {
  auth.reviewer = true;
  auth.origin = true;
  repo.badItems.mockReset();
  repo.setMark.mockReset();
});

describe("разбор тела", () => {
  it("страница и товар — только безопасные символы, bad — булево, лишних полей нет", () => {
    expect(MarkBody.safeParse(ok).success).toBe(true);
    expect(MarkBody.safeParse({ ...ok, bad: "true" }).success).toBe(false);           // желаемое состояние, не строка
    expect(MarkBody.safeParse({ ...ok, extra: 1 }).success).toBe(false);
    expect(MarkBody.safeParse({ ...ok, page: "../etc" }).success).toBe(false);
    expect(MarkBody.safeParse({ ...ok, item: "a b" }).success).toBe(false);
    expect(PAGE_RE.test("Demo")).toBe(false);
    expect(ITEM_RE.test("112923_1")).toBe(true);
  });
});

describe("POST /api/lab/demo-modeli/marks", () => {
  it("без входа — 401, чужой сайт — 403, в БД ничего не уходит", async () => {
    auth.reviewer = false;
    expect((await POST(post(JSON.stringify(ok)))).status).toBe(401);
    auth.reviewer = true;
    auth.origin = false;
    expect((await POST(post(JSON.stringify(ok)))).status).toBe(403);
    expect(repo.setMark).not.toHaveBeenCalled();
  });
  it("кривое тело — 400", async () => {
    expect((await POST(post("{"))).status).toBe(400);
    expect((await POST(post(JSON.stringify({ ...ok, bad: 1 })))).status).toBe(400);
    expect(repo.setMark).not.toHaveBeenCalled();
  });
  it("брак записывается как есть; снятие — тем же запросом с bad=false", async () => {
    repo.setMark.mockResolvedValue(undefined);
    const r = await POST(post(JSON.stringify(ok)));
    expect(r.status).toBe(200);
    expect(await r.json()).toEqual({ ok: true, item: ok.item, bad: true });
    await POST(post(JSON.stringify({ ...ok, bad: false })));
    expect(repo.setMark).toHaveBeenNthCalledWith(2, { ...ok, bad: false });
  });
});

describe("GET /api/lab/demo-modeli/marks", () => {
  it("без входа — 401; без имени страницы — 400", async () => {
    auth.reviewer = false;
    expect((await GET(new Request("http://app/m?page=demo-modeli-1221"))).status).toBe(401);
    auth.reviewer = true;
    expect((await GET(new Request("http://app/m"))).status).toBe(400);
    expect((await GET(new Request("http://app/m?page=../x"))).status).toBe(400);
  });
  it("отдаёт товары в браке и не кэшируется (отметка видна после перезагрузки)", async () => {
    repo.badItems.mockResolvedValue(["112923_1", "112923_2"]);
    const r = await GET(new Request("http://app/m?page=demo-modeli-1221"));
    expect(r.status).toBe(200);
    expect(r.headers.get("cache-control")).toBe("no-store");
    expect(await r.json()).toEqual({ page: "demo-modeli-1221", bad: ["112923_1", "112923_2"] });
    expect(repo.badItems).toHaveBeenCalledWith("demo-modeli-1221");
  });
});
