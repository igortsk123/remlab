import path from "node:path";
import { beforeEach, describe, expect, it } from "vitest";
import { otmetkaOtvet, tovarKartaOtvet, tovaryOtvet, type Itog } from "@/contracts/magaziny";
import { handleKarta, handleOtmetka, handleTovary, type Deps } from "@/lib/admin/magaziny/handlers";
import { hranilisheNePodklyucheno, type OtmetkaIskhod, type ProverkaStore, type ProverkaZapis } from "@/lib/admin/magaziny/proverka";
import { resetSnapshotCache } from "@/lib/admin/magaziny/snimok";
import { ADMIN_COOKIE, signAdminToken } from "@/lib/admin/session";

// Z177-n59е/л/n99 (TG 872, ❓530/❓531): POST …/otmetka — только владелец (допуск a11 `otmetkaDopusk`), запись «кто/когда», обратимость брака, защита «модель обновилась» (gk).
// Хранилище приёмки — заглушка в памяти с теми же правилами, что у адаптера a11 к мешам a5 (`proverka-store-mesh.ts`; его проверяют z177-n59z-otmetka-mesh-db и mesh-check-db на Postgres).

const FIX = path.join(process.cwd(), "tests/fixtures/magaziny");
const NOW = Date.parse("2026-12-29T17:00:00Z");
const HOFF = "900001";
const TVD = "99272";
const MODEL = `${HOFF}_80412311`;   // «Модель есть»
const MODEL2 = `${HOFF}_70005`;     // «Модель есть»
const BEZ = `${HOFF}_70001`;        // «не нужна»
const gkOf = (id: string): string => `gk-${id}-1`;
const get = (url: string) => new Request(`https://x.test${url}`);
const post = (body: unknown, extra: Record<string, string> = {}) =>
  new Request("https://x.test/otmetka", { method: "POST", headers: { "content-type": "application/json", ...extra }, body: JSON.stringify(body) });

type Mem = ProverkaStore & { data: Map<string, ProverkaZapis & { itog: Itog; gk: string }>; writes: number };

/** Хранилище в памяти по правилам адаптера: gk сверяется всегда; «не брак» без брака и повтор — 200 `povtor`; «проверен» при браке — 409 `brak_stoit`. */
function memStore(): Mem {
  const kto0 = "+7 *** **-45";
  type Z = ProverkaZapis & { itog: Itog; gk: string };
  const data = new Map<string, Z>();
  const go = async (mid: number, eid: string, gk: string, kto: string, plan: (z: Z) => "povtor" | "brak_stoit" | Itog): Promise<OtmetkaIskhod> => {
    const z = data.get(`${mid}_${eid}`);
    if (!z) return { ok: false, http: 404, code: "not_found", error: "нет в приёмке" };
    if (z.gk !== gk) return { ok: false, http: 409, code: "stale", error: "модель обновилась, обновите страницу" };
    const to = plan(z);
    if (to === "brak_stoit") return { ok: false, http: 409, code: "brak_stoit", error: "сначала снимите брак" };
    if (to === "povtor") return { ok: true, kogda: z.kogda, itog: z.itog, gk, povtor: true };
    s.writes++;
    Object.assign(z, { itog: to, status: to === "brak" ? "brak" : "proveren", kto, kogda: new Date(NOW).toISOString() });
    return { ok: true, kogda: z.kogda, itog: z.itog, gk };
  };
  const s: Mem = {
    data,
    writes: 0,
    async chitat(mid: number) {
      return new Map([...data].filter(([k]) => k.startsWith(`${mid}_`)));
    },
    proveren: (mid, eid, kto, gk) => go(mid, eid, gk, kto, (z) => (z.itog === "proveren" || z.itog === "ne_brak" ? "povtor" : z.itog === "brak" || z.itog === "zamena" ? "brak_stoit" : "proveren")),
    brak: (mid, eid, kto, gk) => go(mid, eid, gk, kto, (z) => (z.itog === "brak" || z.itog === "zamena" ? "povtor" : "brak")),
    neBrak: (mid, eid, kto, gk) => go(mid, eid, gk, kto, (z) => (z.itog === "brak" ? "ne_brak" : "povtor")),
  };
  for (const id of [MODEL, MODEL2]) data.set(id, { status: "ozhidaet", kto: kto0, kogda: "2026-12-29T16:00:00.000Z", itog: "ozhidaet", gk: gkOf(id) });
  return s;
}

let store: Mem;
let owner: Deps;
const stranger = (): Deps => ({ ...owner, dopusk: { isAdmin: async () => true, isOwner: () => false, limit: async () => null } });
beforeEach(() => {
  resetSnapshotCache();
  store = memStore();
  owner = { isAdmin: async () => true, dir: FIX, now: NOW, store, kto: () => "+7 *** **-45", dopusk: { isAdmin: async () => true, isOwner: () => true, limit: async () => null } };
});
const list = async (qs: string, d: Deps = owner) => tovaryOtvet.parse(await (await handleTovary(get(`/${qs}`), HOFF, d)).json());
const otm = (id: string, action: string, d: Deps = owner, extra: Record<string, string> = {}, gk: string = gkOf(id)) => handleOtmetka(post({ action, gk }, extra), HOFF, id, d);
const itogOf = async (id: string) => (await list("")).items.find((t) => t.id === id)!.itog;

describe("POST …/otmetka — запись, обратимость", () => {
  it("«проверен»: запись «кто/когда», в списке и карточке; фильтр; ответ по контракту", async () => {
    const r = await otm(MODEL, "proveren");
    expect(r.status).toBe(200);
    expect(otmetkaOtvet.parse(await r.json())).toEqual({ ok: true, id: MODEL, status_proverki: "proveren", itog: "proveren", kto: "+7 *** **-45", kogda: "2026-12-29T17:00:00.000Z", gk: gkOf(MODEL) });
    expect(store.data.get(MODEL)).toMatchObject({ status: "proveren", kto: "+7 *** **-45", kogda: "2026-12-29T17:00:00.000Z" });
    expect((await list("?status=proveren")).items.map((t) => t.id)).toEqual([MODEL]);
    expect((await list("?status=ozhidaet_proverki")).items.map((t) => t.id)).toEqual([MODEL2]);
    const k = tovarKartaOtvet.parse(await (await handleKarta(get("/"), HOFF, MODEL, owner)).json());
    expect(k.tovar).toMatchObject({ status_proverki: "proveren", itog: "proveren", gk: gkOf(MODEL), proverka: { kto: "+7 *** **-45", kogda: "2026-12-29T17:00:00.000Z" } });
  });

  it("список и карточка отдают itog и gk: без отметки — ozhidaet и ключ модели; не «Модель есть» — null", async () => {
    const j = await list("");
    expect(j.items.find((t) => t.id === MODEL)).toMatchObject({ itog: "ozhidaet", gk: gkOf(MODEL) });
    expect(j.items.find((t) => t.id === BEZ)).toMatchObject({ itog: null, gk: null });
    const k = tovarKartaOtvet.parse(await (await handleKarta(get("/"), HOFF, MODEL2, owner)).json());
    expect(k.tovar).toMatchObject({ itog: "ozhidaet", gk: gkOf(MODEL2), proverka: null });
  });

  it("«брак» → ждёт переделки; «не брак» — итог «не брак» (статус проверен), контракт различает", async () => {
    expect(otmetkaOtvet.parse(await (await otm(MODEL, "brak")).json())).toMatchObject({ status_proverki: "ozhidaet_peredelki", itog: "brak" });
    expect((await list("?status=ozhidaet_peredelki")).items.map((t) => t.id)).toEqual([MODEL]);
    const r = otmetkaOtvet.parse(await (await otm(MODEL, "ne_brak")).json());
    expect(r).toMatchObject({ status_proverki: "proveren", itog: "ne_brak" });
    expect(await itogOf(MODEL)).toBe("ne_brak");
    expect((await list("?status=ozhidaet_peredelki")).items).toEqual([]);
  });

  it("повторное нажатие — 200 без записи и без ошибки (двойной клик «Не брак», «Брак», «Проверен»)", async () => {
    await otm(MODEL, "proveren");
    await otm(MODEL2, "brak");
    const w = store.writes;
    const a = otmetkaOtvet.parse(await (await otm(MODEL, "proveren")).json());
    const b = otmetkaOtvet.parse(await (await otm(MODEL2, "brak")).json());
    const c = await otm(MODEL, "ne_brak");   // брака нет — ничего не меняет
    expect(c.status).toBe(200);
    expect([a.povtor, b.povtor, otmetkaOtvet.parse(await c.json()).povtor]).toEqual([true, true, true]);
    expect(store.writes).toBe(w);
  });

  it("«проверен» при браке — 409 brak_stoit: сперва «Не брак»", async () => {
    await otm(MODEL, "brak");
    const r = await otm(MODEL, "proveren");
    expect(r.status).toBe(409);
    expect(await r.json()).toMatchObject({ error: "brak_stoit" });
    await otm(MODEL, "ne_brak");
    expect((await otm(MODEL, "proveren")).status).toBe(200);
  });

  it("модель обновилась между показом и кликом: ключ из экрана не совпал → 409 stale, ничего не записано", async () => {
    const r = await otm(MODEL, "proveren", owner, {}, "gk-старый");
    expect(r.status).toBe(409);
    expect(await r.json()).toMatchObject({ error: "stale", detail: "модель обновилась, обновите страницу" });
    for (const a of ["brak", "ne_brak"]) expect((await otm(MODEL, a, owner, {}, "gk-старый")).status, a).toBe(409);
    expect(store.writes).toBe(0);
  });

  it("ключа модели в теле нет — 400 (старый экран без gk не пишет вслепую)", async () => {
    expect((await handleOtmetka(post({ action: "proveren" }), HOFF, MODEL, owner)).status).toBe(400);
    expect((await handleOtmetka(post({ action: "proveren", gk: "" }), HOFF, MODEL, owner)).status).toBe(400);
    expect(store.writes).toBe(0);
  });

  it("итог «замена»: статус списка — ждёт переделки, itog = zamena, «Проверен» нельзя", async () => {
    store.data.get(MODEL)!.itog = "zamena";
    store.data.get(MODEL)!.status = "brak";
    expect(await itogOf(MODEL)).toBe("zamena");
    expect((await list("")).items.find((t) => t.id === MODEL)!.status_proverki).toBe("ozhidaet_peredelki");
    expect(otmetkaOtvet.parse(await (await otm(MODEL, "brak")).json())).toMatchObject({ itog: "zamena", status_proverki: "ozhidaet_peredelki", povtor: true });
    expect((await otm(MODEL, "proveren")).status).toBe(409);
  });

  it("последнее слово владельца: «проверен», затем «брак» невозможен без обратного хода — только через «Не брак»", async () => {
    await otm(MODEL, "proveren");
    await otm(MODEL, "brak");
    expect(await itogOf(MODEL)).toBe("brak");
    await otm(MODEL, "ne_brak");
    expect((await list("")).items.find((t) => t.id === MODEL)!.status_proverki).toBe("proveren");
  });
});

describe("POST …/otmetka — права и отказы", () => {
  it("сотрудник «Админ», партнёр, не вошедший — 404, ничего не записано", async () => {
    expect((await otm(MODEL, "proveren", stranger())).status).toBe(404);
    expect((await otm(MODEL, "proveren", { ...owner, dopusk: { isAdmin: async () => false, isOwner: () => true, limit: async () => null } })).status).toBe(404);
    // настоящий допуск, без подстановок: пустой запрос и чужая cookie кабинета — тоже 404
    const real: Deps = { dir: FIX, now: NOW, store };
    for (const extra of [{}, { cookie: "lk_session=zzz" }, { cookie: `${ADMIN_COOKIE}=chuzhaya` }] as Record<string, string>[]) expect((await otm(MODEL, "proveren", real, extra)).status).toBe(404);
    expect(store.writes).toBe(0);
  });

  it("настоящая роль: cookie владельца из ADMIN_OWNER_PHONES пишет, cookie другого администратора — 404", async () => {
    const env = { TRIAL_OWN_KEY: "k".repeat(40), ADMIN_PHONES: "79001112233,79004445566", ADMIN_OWNER_PHONES: "79001112233" } as unknown as NodeJS.ProcessEnv;
    const keep = { ...process.env };
    Object.assign(process.env, env);
    try {
      const now = Date.now();
      const tokOwner = signAdminToken(now, process.env, "79001112233");
      const tokStaff = signAdminToken(now, process.env, "79004445566");
      const dep: Deps = { dir: FIX, now: NOW, store, dopusk: { isAdmin: async () => true, limit: async () => null } };
      expect((await otm(MODEL, "proveren", dep, { cookie: `${ADMIN_COOKIE}=${tokStaff}` })).status).toBe(404);
      expect(store.writes).toBe(0);
      const r = await otm(MODEL, "proveren", dep, { cookie: `${ADMIN_COOKIE}=${tokOwner}` });
      expect(r.status).toBe(200);
      expect(store.data.get(MODEL)!.kto).toMatch(/\*/);   // маска, не номер
    } finally {
      for (const k of Object.keys(env)) delete (process.env as Record<string, string | undefined>)[k];
      Object.assign(process.env, keep);
    }
  });

  it("частота выше предела — 429, запись не доходит", async () => {
    const d: Deps = { ...owner, dopusk: { isAdmin: async () => true, isOwner: () => true, limit: async () => new Response("slow", { status: 429, headers: { "Retry-After": "30" } }) } };
    const r = await otm(MODEL, "proveren", d);
    expect(r.status).toBe(429);
    expect(store.writes).toBe(0);
  });

  it("чужой Origin — 403; кривое тело — 400; нет товара/магазина — 404; не «Модель есть» — 409", async () => {
    expect((await otm(MODEL, "proveren", owner, { origin: "https://evil.example" })).status).toBe(403);
    expect((await handleOtmetka(post({ action: "удалить", gk: "x" }), HOFF, MODEL, owner)).status).toBe(400);
    expect((await handleOtmetka(post({}), HOFF, MODEL, owner)).status).toBe(400);
    expect((await handleOtmetka(new Request("https://x.test/o", { method: "POST", body: "не json" }), HOFF, MODEL, owner)).status).toBe(400);
    expect((await otm(`${HOFF}_нет-такого`, "proveren")).status).toBe(404);
    expect((await handleOtmetka(post({ action: "proveren", gk: "x" }), "5", MODEL, owner)).status).toBe(404);
    expect((await handleOtmetka(post({ action: "proveren", gk: "x" }), TVD, MODEL, owner)).status).toBe(404);
    const r = await otm(BEZ, "proveren");
    expect(r.status).toBe(409);
    expect(await r.json()).toEqual({ error: "net_modeli" });
    expect(store.writes).toBe(0);
  });

  it("товара нет в приёмке мешей — 404 со своим кодом not_found, а не «неверная фраза»", async () => {
    store.data.delete(MODEL);
    const r = await otm(MODEL, "proveren");
    expect(r.status).toBe(404);
    expect(await r.json()).toMatchObject({ error: "not_found" });
  });

  it("хранилище не подключено — владелец получает 503, а не молчаливое «ок»", async () => {
    const d: Deps = { ...owner, store: hranilisheNePodklyucheno };
    for (const a of ["proveren", "brak", "ne_brak"]) {
      const r = await otm(MODEL, a, d);
      expect(r.status, a).toBe(503);
      expect(await r.json()).toEqual({ error: "hranilishche_ne_podklyucheno" });
    }
  });
});
