// «Доработать» на этажах (план etazhi-dorabotka-01, T-20261208-23): выключатель, доступ, очередь файлами, потолки, аренда воркера.

import { mkdir, mkdtemp, readdir, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/ratelimit/http", () => ({ guard: async () => null }));

import { POST as reshenie } from "@/app/api/etazhi/dorabotka/reshenie/route";
import { GET as pageGet, POST as pagePost } from "@/app/api/etazhi/dorabotka/route";
import { GET as workerGet, POST as workerPost } from "@/app/api/etazhi/dorabotka/worker/route";
import { GET as w1Get, POST as w1Post } from "@/app/api/etazhi/dorabotka/worker/plan1/route";
import CFG from "@/lib/etazhi/dorabotka.json";
import { dorabotkaIn, dorabotkaIzmenenie, dorabotkaWorkerIn, type DorabotkaIzmenenie } from "@/contracts/etazhi-dorabotka";
import OBRAZEC from "../fixtures/dorabotka-izmeneniya.json";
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
  ishod: "gotovo" as const, id, lease, versiya: 2, plan: { levels: [] }, result: { panels: [] }, bylo: { plan: { levels: [] }, result: { panels: [1] } }, vne: { n: 1, elementy: [{ uroven: "L0", vid: "rooms", id: "r2", chto: "изменён" }] },
  izmeneniya: OBRAZEC as unknown as DorabotkaIzmenenie[], zametki: "доработка: дверь", sek: 12,
});
const get = async (q: string) => (await pageGet(new Request(url(`o=${KEY}&${q}`)))).json();
const listSost = (list = "e001") => get(`stranica=${STR}&list=${list}`);
const svodka = async () => (await get(`stranica=${STR}`)).listy;
const reshit = (b: unknown, q = `o=${KEY}`) =>
  reshenie(new Request(`http://localhost/api/etazhi/dorabotka/reshenie?${q}`, { method: "POST", body: JSON.stringify(b) }));
/** Поставить, взять воркером и ответить: готово (версия `versiya`) или отказ. → id */
async function proiti(over: Record<string, unknown>, versiya: number | null) {
  const { id } = await (await post(body(over))).json();
  const z = (await (await worker()).json()).zadanie;
  expect(z.id).toBe(id);
  await worker(versiya ? { ...gotovo(id, z.lease), versiya } : { ishod: "otkaz", id, lease: z.lease, prichina: "не собрался" });
  return id as string;
}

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
    for (const b of [body({ tekst: "   " }), body({ tekst: "  да " }), body({ tekst: "я".repeat(CFG.tekst_max + 1) }), body({ oblast: { x1: 1, y1: 0, x2: 1, y2: 2 } }),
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
    expect(z.itog.izmeneniya).toEqual(OBRAZEC);                 // контракт не срезает список изменённого
    expect(z.itog.bylo).toEqual({ plan: { levels: [] }, result: { panels: [1] } });   // «Было» доходит до страницы
    expect(z).not.toHaveProperty("lease");
    const h = (await (await pageGet(new Request(url(`o=${KEY}&stranica=${STR}&list=e001`)))).json()).istoriya;
    expect(h).toEqual([expect.objectContaining({
      id, versiya: 2, vne: OBRAZEC.filter((i) => !i.v_ramke).length, tekst: "поправь дверь", uroven: null, reshenie: null, pered_novoj: false, kto: "владелец",
    })]);
  });
});

describe("доработка этажей: решения и версии листа", () => {
  it("список изменённого от воркера (`dorabotka_izmeneniya.py`) проходит контракт; без списка ответ не принят", () => {
    for (const i of OBRAZEC) expect(dorabotkaIzmenenie.safeParse(i).success).toBe(true);
    const bez: Record<string, unknown> = { ...gotovo("a", "b") };
    delete bez.izmeneniya;
    expect(dorabotkaWorkerIn.safeParse(bez).success).toBe(false);
    expect(dorabotkaWorkerIn.safeParse({ ...gotovo("a", "b"), bylo: undefined }).success).toBe(true);   // старый воркер без «было»
  });

  it("готовое без решения держит лист; «Оставить» делает версию текущей, «Вернуть эту» — назад", async () => {
    expect(await svodka()).toEqual([]);
    const id = await proiti({}, 2);
    expect(await svodka()).toEqual([{ list: "e001", id, status: "done", reshenie: null, tekushaya: 1 }]);
    expect((await post(body({ request_id: "req-00000002" }))).status).toBe(409);
    expect(await (await reshit({ id, delo: "ostavit", pered_novoj: true })).json()).toEqual({ ok: true, tekushaya: 2 });
    expect((await reshit({ id, delo: "ostavit" })).status).toBe(200);          // повтор после обрыва связи
    expect((await reshit({ id, delo: "otmenit" })).status).toBe(409);
    expect(await listSost()).toMatchObject({ tekushaya: 2, limit: null, istoriya: [{ reshenie: "ostavleno", pered_novoj: true }] });
    expect(await svodka()).toEqual([{ list: "e001", id, status: "done", reshenie: "ostavleno", tekushaya: 2 }]);

    // рамку рисовали на прежней версии — не принимаем
    expect((await (await post(body({ request_id: "req-00000003", baza: 1 }))).json()).error).toBe("stale");
    const vernut = (versiya: number) => reshit({ stranica: STR, list: "e001", delo: "vernut", versiya });
    expect((await vernut(7)).status).toBe(404);
    expect(await (await vernut(1)).json()).toEqual({ ok: true, tekushaya: 1 });
    expect(await svodka()).toEqual([]);                                        // версия первая, нерешённого нет
    expect(await (await vernut(2)).json()).toEqual({ ok: true, tekushaya: 2 });

    const vtoroj = await proiti({ request_id: "req-00000004", baza: 2 }, 3);
    expect((await (await vernut(1)).json()).error).toBe("busy");
    expect(await (await reshit({ id: vtoroj, delo: "otmenit" })).json()).toEqual({ ok: true, tekushaya: 2 });
    expect((await vernut(3)).status).toBe(404);                                // отменённую не вернуть
    expect((await listSost()).istoriya[1]).toMatchObject({ status: "done", reshenie: "otmeneno" });
  });

  it("отмена из очереди и во время чтения: поздний ответ отброшен, версии нет; сбой не держит лист", async () => {
    const { id } = await (await post(body())).json();
    expect((await reshit({ id, delo: "ostavit" })).status).toBe(409);          // ещё не готово
    const z = (await (await worker()).json()).zadanie;
    expect((await reshit({ id, delo: "otmenit" })).status).toBe(200);
    expect((await reshit({ id, delo: "otmenit" })).status).toBe(200);
    expect((await worker(gotovo(id, z.lease))).status).toBe(409);
    expect((await listSost()).istoriya[0]).toMatchObject({ status: "cancelled", versiya: null, reshenie: null });
    expect(await svodka()).toEqual([]);
    expect((await (await worker()).json()).zadanie).toBeNull();

    const sboj = await proiti({ request_id: "req-00000002" }, null);
    expect(await svodka()).toEqual([expect.objectContaining({ id: sboj, status: "failed", reshenie: null })]);
    expect((await post(body({ request_id: "req-00000003" }))).status).toBe(201);
    expect((await reshit({ id: sboj, delo: "otmenit" })).status).toBe(200);
  });

  it("таймаут: ждёт дольше zhdat_max_s — сбой, лист свободен, воркер его не берёт и поздний ответ не принят", async () => {
    const T0 = new Date("2026-12-08T12:00:00Z"), pozzhe = new Date(T0.getTime() + (CFG.zhdat_max_s + 1) * 1000);
    const a = await postavit(inp(), T0), b = await postavit(inp({ list: "e002", request_id: "req-00000002" }), T0);
    if (!a.ok || !b.ok) throw new Error("не поставилось");
    const vzyatoe = (await vzyat(T0))!;
    expect((await zadanie(a.id, new Date(T0.getTime() + CFG.zhdat_max_s * 1000)))!.status).not.toBe("failed");
    expect(await zakonchit(gotovo(vzyatoe.id, vzyatoe.lease!), pozzhe)).toBe(false);
    expect(await vzyat(pozzhe)).toBeNull();
    for (const id of [a.id, b.id]) expect(await zadanie(id, pozzhe)).toMatchObject({ status: "failed", lease: null, itog: null });
    expect((await postavit(inp({ request_id: "req-00000003" }), pozzhe)).ok).toBe(true);
  });

  it("лист для страницы говорит про исчерпанный потолок", async () => {
    for (let i = 0; i < CFG.chas_max; i++) await postavit(inp({ list: `e${i}`, request_id: `req-hour-${i}` }));
    expect((await listSost("e001")).limit).toBe("limit_hour");
  });

  it("ручки решения и сводки закрыты так же, как постановка", async () => {
    const b = { id: "x".repeat(22), delo: "otmenit" };
    expect((await reshit(b, "o=nope")).status).toBe(404);
    expect((await reshit(b)).status).toBe(404);                                // нет такого задания
    expect((await reshit({ ...b, delo: "udalit" })).status).toBe(400);
    expect((await reshit({ ...b, lishnee: 1 })).status).toBe(400);
    const chuzhoj = new Request(`http://localhost/api/etazhi/dorabotka/reshenie?o=${KEY}`,
      { method: "POST", headers: { origin: "https://example.com" }, body: JSON.stringify(b) });
    expect((await reshenie(chuzhoj)).status).toBe(403);
    expect((await pageGet(new Request(url(`o=${KEY}&stranica=chuzhaya`)))).status).toBe(404);
    expect((await pageGet(new Request(url(`o=${KEY}&stranica=${STR}&list=..%2Fetc`)))).status).toBe(400);
    vi.stubEnv("ETAZHI_DORABOTKA", "");
    expect((await reshit(b)).status).toBe(404);
    expect((await pageGet(new Request(url(`o=${KEY}&stranica=${STR}`)))).status).toBe(404);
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
    expect(await zadanie(p.id, at(2))).toMatchObject({ status: "queued", attempts: 0 });
    let t = 3;
    for (let i = 0; i < CFG.popytki; i++, t += CFG.arenda_s + 1) expect((await vzyat(at(t)))?.id).toBe(p.id);
    expect(await vzyat(at(t))).toBeNull();
    expect(t).toBeLessThan(CFG.zhdat_max_s);                       // закрыли попытки, а не срок ожидания
    expect(await zadanie(p.id, at(t))).toMatchObject({ status: "failed", lease: null, prichina: expect.stringContaining("попытки") });
  });

  it("опоздавший ответ после новой аренды ничего не меняет", async () => {
    const p = await postavit(inp(), at(0));
    if (!p.ok) throw new Error(p.error);
    const a = (await vzyat(at(1)))!;
    const b = (await vzyat(at(CFG.arenda_s + 5)))!;
    const posle = at(CFG.arenda_s + 6);
    expect(await zakonchit(gotovo(p.id, a.lease!), posle)).toBe(false);
    expect(await zakonchit({ ishod: "otkaz", id: p.id, lease: b.lease!, prichina: "лист не собрался" }, posle)).toBe(true);
    expect(await zadanie(p.id, posle)).toMatchObject({ status: "failed", prichina: "лист не собрался" });
  });
});

describe("план версии 1 (plan=1): только чтение файла", () => {
  const PLAN = { plan: { levels: [{ id: "L0", walls: [] }], image_px: [100, 80] }, result: { panels: [{ id: "p0", rooms: [] }] } };
  const kladem = async (list: string, data: string) => {
    await mkdir(path.join(dir, "etazhi-dorabotka", "plan1"), { recursive: true });
    await writeFile(path.join(dir, "etazhi-dorabotka", "plan1", `${STR}__${list}.json`), data, "utf8");
  };
  const plan1Get = (q: string, key = `o=${KEY}`) => pageGet(new Request(`http://localhost/api/etazhi/dorabotka?${key}&${q}`));

  it("файл лежит — страница получает plan и result как есть, и только их", async () => {
    await kladem("e001", JSON.stringify({ ...PLAN }));
    const r = await plan1Get(`stranica=${STR}&list=e001&plan=1`);
    expect(r.status).toBe(200);
    expect(await r.json()).toEqual({ ok: true, ...PLAN });
  });

  it("файла нет, битый, не той формы или велик — 404 no_plan (а не пустой рисунок и не 500)", async () => {
    const net = await plan1Get(`stranica=${STR}&list=e001&plan=1`);
    expect([net.status, (await net.json()).error]).toEqual([404, "no_plan"]);
    const plohie: [string, string][] = [
      ["e002", "{не json"],
      ["e003", JSON.stringify({ plan: { levels: [] }, result: PLAN.result })],
      ["e004", JSON.stringify({ plan: PLAN.plan, result: { panels: [] } })],
      ["e005", JSON.stringify({ ...PLAN, lishnee: 1 })],
      ["e006", JSON.stringify(PLAN) + " ".repeat(8 * 1024 * 1024)],
    ];
    for (const [list, data] of plohie) {
      await kladem(list, data);
      const r = await plan1Get(`stranica=${STR}&list=${list}&plan=1`);
      expect([list, r.status]).toEqual([list, 404]);
    }
  });

  it("те же замки, что у остальных GET: ключ, выключатель, чужая страница, имя листа с обходом папок", async () => {
    await kladem("e001", JSON.stringify(PLAN));
    expect((await plan1Get(`stranica=${STR}&list=e001&plan=1`, "o=nope")).status).toBe(404);
    expect((await plan1Get(`stranica=chuzhaya&list=e001&plan=1`)).status).toBe(404);
    expect((await plan1Get(`stranica=${STR}&list=${encodeURIComponent("../e001")}&plan=1`)).status).toBe(400);
    vi.stubEnv("ETAZHI_DORABOTKA", "");
    expect((await plan1Get(`stranica=${STR}&list=e001&plan=1`)).status).toBe(404);
  });

  describe("кладёт воркер DEV (worker/plan1)", () => {
    const wurl = (q = "") => `http://localhost/api/etazhi/dorabotka/worker/plan1${q}`;
    const wPost = (b: unknown, token = TOKEN) => w1Post(new Request(wurl(), { method: "POST", headers: { authorization: `Bearer ${token}` }, body: JSON.stringify(b) }));
    const wGet = (q: string, token = TOKEN) => w1Get(new Request(wurl(q), { headers: { authorization: `Bearer ${token}` } }));
    const zapis = (over: Record<string, unknown> = {}) => ({ stranica: STR, list: "e001-abc", ...PLAN, ...over });

    it("воркер положил — страница тут же читает те же plan и result; доклад «что уже есть» растёт", async () => {
      expect((await (await wGet(`?stranica=${STR}`)).json()).est).toEqual([]);
      expect((await wPost(zapis())).status).toBe(200);
      expect((await wPost(zapis({ list: "e002-abc" }))).status).toBe(200);
      expect((await (await wGet(`?stranica=${STR}`)).json()).est).toEqual(["e001-abc", "e002-abc"]);
      expect(await (await plan1Get(`stranica=${STR}&list=e001-abc&plan=1`)).json()).toEqual({ ok: true, ...PLAN });
    });

    it("повторная запись заменяет файл целиком; недописанных .part не остаётся", async () => {
      await wPost(zapis());
      const novyj = { plan: { levels: [{ id: "L9" }] }, result: { panels: [{ id: "p9" }] } };
      expect((await wPost(zapis(novyj))).status).toBe(200);
      expect(await (await plan1Get(`stranica=${STR}&list=e001-abc&plan=1`)).json()).toEqual({ ok: true, ...novyj });
      expect((await readdir(path.join(dir, "etazhi-dorabotka", "plan1"))).sort()).toEqual([`${STR}__e001-abc.json`]);
    });

    it("замки: без токена 401, выключено 404, чужая страница 404, негодное тело 400, велик 413 — файл не появляется", async () => {
      expect((await wPost(zapis(), "x")).status).toBe(401);
      expect((await wGet(`?stranica=${STR}`, "x")).status).toBe(401);
      expect((await wPost(zapis({ stranica: "chuzhaya" }))).status).toBe(404);
      expect((await wGet("?stranica=chuzhaya")).status).toBe(404);
      for (const b of [zapis({ list: "../e001" }), zapis({ result: { panels: [] } }), zapis({ plan: { levels: [] } }), zapis({ lishnee: 1 }), { stranica: STR }]) {
        expect((await wPost(b)).status, JSON.stringify(b).slice(0, 60)).toBe(400);
      }
      expect((await wPost(zapis({ result: { panels: [{ x: "я".repeat(9 * 1024 * 1024) }] } }))).status).toBe(413);
      expect((await readdir(path.join(dir, "etazhi-dorabotka")).catch(() => [] as string[])).includes("plan1")).toBe(false);
      vi.stubEnv("ETAZHI_DORABOTKA", "");
      expect((await wPost(zapis())).status).toBe(404);
      expect((await wGet(`?stranica=${STR}`)).status).toBe(404);
    });

    it("страница не может положить план: ключ владельца для POST worker/plan1 не годится", async () => {
      const r = await w1Post(new Request(wurl(`?o=${KEY}`), { method: "POST", body: JSON.stringify(zapis()) }));
      expect(r.status).toBe(401);
    });
  });

  it("ручка ничего не пишет и не меняет прежние ответы: без plan=1 — история листа как была", async () => {
    await kladem("e001", JSON.stringify(PLAN));
    await plan1Get(`stranica=${STR}&list=e001&plan=1`);
    expect(await listSost("e001")).toMatchObject({ ok: true, istoriya: [], tekushaya: 1 });
    expect((await plan1Get(`stranica=${STR}&list=e001&plan=0`)).status).toBe(200);
  });
});
