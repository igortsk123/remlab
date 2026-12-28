import { beforeEach, describe, expect, it, vi } from "vitest";

import { MemoryUsageStore, type JobInfo } from "@/lib/usage/store";

// Z177, зона З: ручки `/api/usage/buyer` и `/api/usage/agent` — коды ответов и что при этом пишется. Журнал — на памяти процесса.

vi.mock("@/lib/ratelimit/http", () => ({ guard: async () => null }));

const JOB = "J".repeat(22);
const KEY = "K".repeat(22);
const SID = "sidsidsid12345";
const job = (o: Partial<JobInfo> = {}): JobInfo => ({ partnerId: "p1", isTest: false, staffId: 7, channel: "lk", status: "done", editKeyHash: null, open: true, ...o });

let store: MemoryUsageStore;
beforeEach(() => {
  store = new MemoryUsageStore();
  (globalThis as unknown as { __remlabUsage?: unknown }).__remlabUsage = store;
  store.jobs.set(JOB, job());
  process.env.USAGE_BUYER_TRACK = "all";
});

const post = (url: string, body: unknown, headers: Record<string, string> = {}) =>
  new Request(`https://remont-lab.online${url}`, { method: "POST", headers: { "content-type": "text/plain", ...headers }, body: typeof body === "string" ? body : JSON.stringify(body) });

describe("POST /api/usage/buyer", () => {
  it("204 и запись; текст как text/plain (sendBeacon) разбирается; устройство из User-Agent, сам заголовок не хранится", async () => {
    const { POST } = await import("@/app/api/usage/buyer/route");
    const res = await POST(post("/api/usage/buyer", { job: JOB, sid: SID, ev: "open" }, { "user-agent": "Mozilla/5.0 (iPad; CPU OS 17_0) Safari" }));
    expect(res.status).toBe(204);
    expect(store.rows).toHaveLength(1);
    expect(store.rows[0]).toMatchObject({ event: "buyer.open", device: "tablet", channel: "buyer" });
    expect(JSON.stringify(store.rows)).not.toContain("Mozilla");
  });

  it("выключено, тур закрыт, задания нет — всё равно 204 (ничего не выдаём), строк нет", async () => {
    const { POST } = await import("@/app/api/usage/buyer/route");
    process.env.USAGE_BUYER_TRACK = "";
    expect((await POST(post("/api/usage/buyer", { job: JOB, sid: SID, ev: "open" }))).status).toBe(204);
    process.env.USAGE_BUYER_TRACK = "all";
    store.jobs.set(JOB, job({ open: false }));
    expect((await POST(post("/api/usage/buyer", { job: JOB, sid: SID, ev: "open" }))).status).toBe(204);
    expect((await POST(post("/api/usage/buyer", { job: "N".repeat(22), sid: SID, ev: "open" }))).status).toBe(204);
    expect(store.rows).toHaveLength(0);
  });

  it("плохое тело — 400, большое — 413, чужой сайт — 403; живая проверка — 204 без записи", async () => {
    const { POST } = await import("@/app/api/usage/buyer/route");
    expect((await POST(post("/api/usage/buyer", "not json"))).status).toBe(400);
    expect((await POST(post("/api/usage/buyer", { job: JOB, sid: SID, ev: "hack" }))).status).toBe(400);
    expect((await POST(post("/api/usage/buyer", { job: JOB, sid: SID, ev: "open", pad: "x".repeat(3000) }))).status).toBe(413);
    expect((await POST(post("/api/usage/buyer", { job: JOB, sid: SID, ev: "open" }, { origin: "https://evil.example" }))).status).toBe(403);
    expect(store.rows).toHaveLength(0);
  });
});

describe("POST /api/usage/agent", () => {
  it("чужой ключ — 403, нет задания — 404, свой — 204 и строка с автором", async () => {
    const { editKeyHash } = await import("@/lib/trial/edit-key");
    store.jobs.set(JOB, job({ editKeyHash: editKeyHash(KEY) }));
    const { POST } = await import("@/app/api/usage/agent/route");
    expect((await POST(post("/api/usage/agent", { job: JOB, k: "X".repeat(22), ev: "editor" }))).status).toBe(403);
    expect((await POST(post("/api/usage/agent", { job: "N".repeat(22), k: KEY, ev: "editor" }))).status).toBe(404);
    expect((await POST(post("/api/usage/agent", { job: JOB, k: KEY, ev: "nope" }))).status).toBe(400);
    expect(store.rows).toHaveLength(0);
    expect((await POST(post("/api/usage/agent", { job: JOB, k: KEY, ev: "editor" }))).status).toBe(204);
    expect(store.rows[0]).toMatchObject({ event: "agent.open_editor", staffId: 7, partnerId: "p1" });
  });
});
