// «Доработать» на этажах (план etazhi-dorabotka-01, T-20261208-23): выключатель, доступ, очередь файлами, потолки, аренда воркера.

import { mkdtemp, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/ratelimit/http", () => ({ guard: async () => null }));

import { GET as pageGet, POST as pagePost } from "@/app/api/etazhi/dorabotka/route";
import { GET as workerGet, POST as workerPost } from "@/app/api/etazhi/dorabotka/worker/route";
import CFG from "@/lib/etazhi/dorabotka.json";
import { dorabotkaIn } from "@/contracts/etazhi-dorabotka";
import { postavit, vzyat, zadanie, zakonchit } from "@/lib/etazhi/dorabotka";

const KEY = "k".repeat(40);
const TOKEN = "worker-token";
const STR = Object.keys(CFG.stranicy)[0]!;
let dir = "";

beforeEach(async () => {
  dir = await mkdtemp(path.join(os.tmpdir(), "dorabotka-"));
  vi.stubEnv("TRIAL_DIR", dir);
  vi.stubEnv("TRIAL_OWN_KEY", KEY);
  vi.stubEnv("TRIAL_WORKER_TOKEN", TOKEN);
  vi.stubEnv("ETAZHI_DORABOTKA", "1");
});
afterEach(async () => {
  vi.unstubAllEnvs();
  await rm(dir, { recursive: true, force: true });
});

const body = (over: Record<string, unknown> = {}) => ({
  stranica: STR, list: "e001", oblast: { x1: 0, y1: 0, x2: 2, y2: 2 }, tekst: "поправь дверь", request_id: "req-00000001", ...over,
});
const inp = (over: Record<string, unknown> = {}) => dorabotkaIn.parse(body(over));
const url = (q = `o=${KEY}`) => `http://localhost/api/etazhi/dorabotka?${q}`;
const post = (b: unknown, q?: string) => pagePost(new Request(url(q), { method: "POST", body: JSON.stringify(b) }));
const worker = (b?: unknown, token = TOKEN) => {
  const req = new Request("http://localhost/api/etazhi/dorabotka/worker", {
    method: b ? "POST" : "GET", headers: { authorization: `Bearer ${token}` }, body: b ? JSON.stringify(b) : undefined,
  });
  return b ? workerPost(req) : workerGet(req);
};
const gotovo = (id: string, lease: string) => ({
  ishod: "gotovo" as const, id, lease, versiya: 2, plan: { levels: [] }, result: { panels: [] }, vne: { n: 1, elementy: [{ uroven: "L0", vid: "rooms", id: "r2", chto: "изменён" }] },
  zametki: "доработка: дверь", sek: 12,
});

describe("доработка этажей: ручки", () => {
  it("выключено — 404 у страницы и у воркера, даже с ключами", async () => {
    vi.stubEnv("ETAZHI_DORABOTKA", "");
    expect((await post(body())).status).toBe(404);
    expect((await pageGet(new Request(url(`o=${KEY}&stranica=${STR}&list=e001`)))).status).toBe(404);
    expect((await worker()).status).toBe(404);
  });

  it("без ключа владельца — 404, чужой источник — 403, без токена воркера — 401", async () => {
    expect((await post(body(), "o=nope")).status).toBe(404);
    const chuzhoj = new Request(url(), { method: "POST", headers: { origin: "https://example.com" }, body: JSON.stringify(body()) });
    expect((await pagePost(chuzhoj)).status).toBe(403);
    expect((await worker(undefined, "x")).status).toBe(401);
  });

  it("негодное тело: пустой текст, слишком длинный, пустая рамка, лишнее поле", async () => {
    for (const b of [body({ tekst: "   " }), body({ tekst: "я".repeat(CFG.tekst_max + 1) }), body({ oblast: { x1: 1, y1: 0, x2: 1, y2: 2 } }),
      body({ list: "../etc" }), body({ lishnee: 1 })]) expect((await post(b)).status).toBe(400);
    expect((await post(body({ stranica: "chuzhaya" }))).status).toBe(404);
  });

  it("поставить → воркер берёт → отдаёт итог → страница видит его и историю", async () => {
    const r = await post(body());
    expect(r.status).toBe(201);
    const { id } = await r.json();
    expect((await post(body())).status).toBe(200); // тот же request_id — то же задание
    expect((await post(body({ request_id: "req-00000002" }))).status).toBe(409); // лист занят

    const taken = (await (await worker()).json()).zadanie;
    expect(taken).toMatchObject({ id, list: "e001", baza: 1, uroven: null, tekst: "поправь дверь" });
    expect((await (await worker()).json()).zadanie).toBeNull();
    expect((await worker({ ...gotovo(id, "чужая") })).status).toBe(409);
    expect((await worker(gotovo(id, taken.lease))).status).toBe(200);

    const z = (await (await pageGet(new Request(url(`o=${KEY}&id=${id}`)))).json()).zadanie;
    expect(z.status).toBe("done");
    expect(z.itog).toMatchObject({ versiya: 2, vne: { n: 1 } });
    expect(z).not.toHaveProperty("lease");
    const h = (await (await pageGet(new Request(url(`o=${KEY}&stranica=${STR}&list=e001`)))).json()).istoriya;
    expect(h).toEqual([expect.objectContaining({ id, versiya: 2, vne: 1, tekst: "поправь дверь" })]);
  });
});

describe("доработка этажей: очередь", () => {
  const T0 = Date.parse("2026-12-08T12:00:00Z");
  const at = (sec: number) => new Date(T0 + sec * 1000);

  it("потолок в час и в сутки", async () => {
    for (let i = 0; i < CFG.chas_max; i++) expect((await postavit(inp({ list: `e${i}`, request_id: `req-hour-${i}` }), at(i))).ok).toBe(true);
    expect(await postavit(inp({ list: "e99", request_id: "req-hour-x" }), at(60))).toEqual({ ok: false, error: "limit_hour" });
    let n = CFG.chas_max;
    for (let h = 1; n < CFG.sutki_max; h++)
      for (let i = 0; i < CFG.chas_max && n < CFG.sutki_max; i++, n++)
        expect((await postavit(inp({ list: `d${n}`, request_id: `req-day-${n}0` }), at(h * 3700 + i))).ok).toBe(true);
    expect(await postavit(inp({ list: "e100", request_id: "req-day-xx" }), at(80_000))).toEqual({ ok: false, error: "limit_day" });
  });

  it("«позже» не тратит попытку; брошенное задание берётся снова, а после потолка попыток — отказ", async () => {
    const p = await postavit(inp(), at(0));
    if (!p.ok) throw new Error(p.error);
    const a = (await vzyat(at(1)))!;
    expect(await zakonchit({ ishod: "pozzhe", id: p.id, lease: a.lease!, prichina: "окно занято" }, at(2))).toBe(true);
    expect(await zadanie(p.id)).toMatchObject({ status: "queued", attempts: 0 });
    let t = 3;
    for (let i = 0; i < CFG.popytki; i++, t += CFG.arenda_s + 1) expect((await vzyat(at(t)))?.id).toBe(p.id);
    expect(await vzyat(at(t))).toBeNull();
    expect(await zadanie(p.id)).toMatchObject({ status: "failed", lease: null });
  });

  it("опоздавший ответ после новой аренды ничего не меняет", async () => {
    const p = await postavit(inp(), at(0));
    if (!p.ok) throw new Error(p.error);
    const a = (await vzyat(at(1)))!;
    const b = (await vzyat(at(CFG.arenda_s + 5)))!;
    expect(await zakonchit(gotovo(p.id, a.lease!))).toBe(false);
    expect(await zakonchit({ ishod: "otkaz", id: p.id, lease: b.lease!, prichina: "лист не собрался" })).toBe(true);
    expect(await zadanie(p.id)).toMatchObject({ status: "failed", prichina: "лист не собрался" });
  });
});
