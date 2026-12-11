// «Доработать» на странице сотни (T-20261211-dorabotka): тур версии листа — воркер кладёт его в ответ «готово», сайт хранит и отдаёт ТОЛЬКО
// тур показанной версии отдельным запросом (`?tur=1`); в общий ответ задания он не входит. Версия 1 / нет тура / чужая страница — 404.

import { mkdtemp, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/ratelimit/http", () => ({ guard: async () => null }));

import { POST as reshenie } from "@/app/api/etazhi/dorabotka/reshenie/route";
import { GET as pageGet, POST as pagePost } from "@/app/api/etazhi/dorabotka/route";
import { GET as workerGet, POST as workerPost } from "@/app/api/etazhi/dorabotka/worker/route";
import CFG from "@/lib/etazhi/dorabotka.json";
import { dorabotkaWorkerIn } from "@/contracts/etazhi-dorabotka";

const KEY = "k".repeat(40);
const TOKEN = "worker-token";
const STR = Object.keys(CFG.stranicy)[0]!;
const TUR = { rooms_geo: [1, 2, 3], variants: [{ id: "v1" }], trial: { panels: [] }, marker: "tur-versii-2" };
let dir = "";

beforeEach(async () => {
  dir = await mkdtemp(path.join(os.tmpdir(), "dorabotka-tur-"));
  vi.stubEnv("TRIAL_DIR", dir);
  vi.stubEnv("TRIAL_OWN_KEY", KEY);
  vi.stubEnv("TRIAL_WORKER_TOKEN", TOKEN);
  vi.stubEnv("ETAZHI_DORABOTKA", "1");
});
afterEach(async () => {
  vi.unstubAllEnvs();
  await rm(dir, { recursive: true, force: true });
});

const url = (q: string) => `http://localhost/api/etazhi/dorabotka?${q}`;
const post = (b: unknown) => pagePost(new Request(url(`o=${KEY}`), { method: "POST", body: JSON.stringify(b) }));
const worker = (b?: unknown) => {
  const req = new Request("http://localhost/api/etazhi/dorabotka/worker", {
    method: b ? "POST" : "GET", headers: { authorization: `Bearer ${TOKEN}` }, body: b ? JSON.stringify(b) : undefined,
  });
  return b ? workerPost(req) : workerGet(req);
};
const get = (q: string, key = `o=${KEY}`) => pageGet(new Request(url(`${key}&${q}`)));
const reshit = (b: unknown) => reshenie(new Request(`http://localhost/api/etazhi/dorabotka/reshenie?o=${KEY}`, { method: "POST", body: JSON.stringify(b) }));
const gotovo = (id: string, lease: string, over: Record<string, unknown> = {}) => ({
  ishod: "gotovo" as const, id, lease, versiya: 2, plan: { levels: [] }, result: { panels: [] }, vne: { n: 0, elementy: [] }, izmeneniya: [], zametki: "", sek: 3, ...over,
});
/** Поставить доработку листа, отдать воркеру и ответить «готово» (с туром или без). → id задания */
async function sdelat(list: string, over: Record<string, unknown> = {}, baza = 1, versiya = 2) {
  const { id } = await (await post({ stranica: STR, list, baza, oblast: { x1: 0, y1: 0, x2: 2, y2: 2 }, tekst: "поправь дверь", request_id: `req-${list}-${versiya}` })).json();
  const z = (await (await worker()).json()).zadanie;
  expect((await worker(gotovo(id, z.lease, { versiya, ...over }))).status).toBe(200);
  return id as string;
}

describe("тур версии листа", () => {
  it("контракт принимает необязательное поле tur; не-словарь отвергает", () => {
    expect(dorabotkaWorkerIn.safeParse(gotovo("a", "b")).success).toBe(true);
    expect(dorabotkaWorkerIn.safeParse(gotovo("a", "b", { tur: TUR })).success).toBe(true);
    expect(dorabotkaWorkerIn.safeParse(gotovo("a", "b", { tur: "строка" })).success).toBe(false);
    expect(dorabotkaWorkerIn.safeParse(gotovo("a", "b", { tur: [1] })).success).toBe(false);
  });

  it("версия 1 и пока не оставлено — тура нет (404 no_tur); «Оставить» открывает; «Вернуть» первую — снова нет", async () => {
    const q = `stranica=${STR}&list=e001&tur=1`;
    expect(await (await get(q)).json()).toEqual({ ok: false, error: "no_tur" });
    const id = await sdelat("e001", { tur: TUR });
    expect((await get(q)).status).toBe(404);                                   // готово, но человек ещё не решил — показана версия 1
    expect((await reshit({ id, delo: "ostavit" })).status).toBe(200);
    const r = await get(q);
    expect(r.status).toBe(200);
    expect(await r.json()).toEqual({ ok: true, versiya: 2, tur: TUR });
    expect((await reshit({ stranica: STR, list: "e001", delo: "vernut", versiya: 1 })).status).toBe(200);
    expect((await get(q)).status).toBe(404);
    expect((await reshit({ stranica: STR, list: "e001", delo: "vernut", versiya: 2 })).status).toBe(200);
    expect((await (await get(q)).json()).tur.marker).toBe("tur-versii-2");
  });

  it("версия оставлена, а тура воркер не собрал — ответ без тура (страница возьмёт файл листа), а не тур чужой версии", async () => {
    const id = await sdelat("e002");
    await reshit({ id, delo: "ostavit" });
    const j = await (await get(`stranica=${STR}&list=e002&tur=1`)).json();
    expect(j).toEqual({ ok: true, versiya: 2 });                              // 200 без тура: страница берёт файл листа, а версию запоминает для «устарело»
  });

  it("тур каждого листа свой; версия 3 заменяет тур версии 2", async () => {
    const a = await sdelat("e001", { tur: { marker: "a2" } });
    await reshit({ id: a, delo: "ostavit" });
    const b = await sdelat("e003", { tur: { marker: "b2" } });
    await reshit({ id: b, delo: "ostavit" });
    const c = await sdelat("e001", { tur: { marker: "a3" } }, 2, 3);
    await reshit({ id: c, delo: "ostavit" });
    expect((await (await get(`stranica=${STR}&list=e001&tur=1`)).json()).tur.marker).toBe("a3");
    expect((await (await get(`stranica=${STR}&list=e003&tur=1`)).json()).tur.marker).toBe("b2");
  });

  it("в общий ответ задания и состояния листа тур не попадает", async () => {
    const id = await sdelat("e001", { tur: TUR });
    const z = await (await get(`id=${id}`)).json();
    expect(z.zadanie.itog.versiya).toBe(2);
    expect(JSON.stringify(z)).not.toContain("tur-versii-2");
    expect(JSON.stringify(await (await get(`stranica=${STR}&list=e001`)).json())).not.toContain("tur-versii-2");
  });

  it("доступ: без ключа 404, чужая страница 404, плохое имя листа 400, при выключателе 404", async () => {
    const id = await sdelat("e001", { tur: TUR });
    await reshit({ id, delo: "ostavit" });
    expect((await get(`stranica=${STR}&list=e001&tur=1`, "o=nope")).status).toBe(404);
    expect((await get(`stranica=chuzhaya&list=e001&tur=1`)).status).toBe(404);
    expect((await get(`stranica=${STR}&list=${encodeURIComponent("../e001")}&tur=1`)).status).toBe(400);
    vi.stubEnv("ETAZHI_DORABOTKA", "");
    expect((await get(`stranica=${STR}&list=e001&tur=1`)).status).toBe(404);
  });

  it("потолок размера: тур до tur_max_bytes проходит ручку воркера, сверх — отказ тела", async () => {
    const { id } = await (await post({ stranica: STR, list: "e004", baza: 1, oblast: { x1: 0, y1: 0, x2: 2, y2: 2 }, tekst: "поправь дверь", request_id: "req-e004-big" })).json();
    const z = (await (await worker()).json()).zadanie;
    const ogromnyj = { pad: "x".repeat(CFG.tur_max_bytes + CFG.plan_max_bytes * 5 + 10) };
    expect((await worker(gotovo(id, z.lease, { tur: ogromnyj }))).status).toBeGreaterThanOrEqual(400);
    const bolshoj = { pad: "x".repeat(Math.floor(CFG.tur_max_bytes * 0.9)) };
    expect((await worker(gotovo(id, z.lease, { tur: bolshoj }))).status).toBe(200);
  });
});
