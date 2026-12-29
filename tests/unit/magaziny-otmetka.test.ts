import path from "node:path";
import { beforeEach, describe, expect, it } from "vitest";
import { otmetkaOtvet, tovarKartaOtvet, tovaryOtvet } from "@/contracts/magaziny";
import { handleKarta, handleOtmetka, handleTovary, type Deps } from "@/lib/admin/magaziny/handlers";
import type { Otmetka, ProverkaStore, ProverkaZapis } from "@/lib/admin/magaziny/proverka";
import { resetSnapshotCache } from "@/lib/admin/magaziny/snimok";
import { ADMIN_COOKIE, signAdminToken } from "@/lib/admin/session";

// Z177-n59е/л (TG 872, ❓530/❓531): POST …/otmetka — только владелец (допуск a11 `otmetkaDopusk`), запись «кто/когда», обратимость брака.
// Хранилище приёмки — заглушка в памяти (адаптер a11 к мешам a5 ставится на интерфейс ProverkaStore).

const FIX = path.join(process.cwd(), "tests/fixtures/magaziny");
const NOW = Date.parse("2026-12-29T17:00:00Z");
const HOFF = "900001";
const TVD = "99272";
const MODEL = `${HOFF}_80412311`;   // «Модель есть»
const MODEL2 = `${HOFF}_70005`;     // «Модель есть»
const BEZ = `${HOFF}_70001`;        // «не нужна»
const get = (url: string) => new Request(`https://x.test${url}`);
const post = (body: unknown, extra: Record<string, string> = {}) =>
  new Request("https://x.test/otmetka", { method: "POST", headers: { "content-type": "application/json", ...extra }, body: JSON.stringify(body) });

function memStore(): ProverkaStore & { data: Map<number, Map<string, ProverkaZapis>>; writes: number } {
  const s = {
    data: new Map<number, Map<string, ProverkaZapis>>(),
    writes: 0,
    async chitat(mid: number) {
      return new Map(s.data.get(mid) ?? []);
    },
    async zapisat(mid: number, modelId: string, status: Otmetka, kto: string, kogda: string) {
      s.writes++;
      if (!s.data.has(mid)) s.data.set(mid, new Map());
      s.data.get(mid)!.set(modelId, { status, kto, kogda });
    },
    async snyat(mid: number, modelId: string) {
      s.writes++;
      s.data.get(mid)?.delete(modelId);
    },
  };
  return s;
}

let store: ReturnType<typeof memStore>;
let owner: Deps;
const stranger = (): Deps => ({ ...owner, dopusk: { isAdmin: async () => true, isOwner: () => false, limit: async () => null } });
beforeEach(() => {
  resetSnapshotCache();
  store = memStore();
  owner = { isAdmin: async () => true, dir: FIX, now: NOW, store, kto: () => "+7 *** **-45", dopusk: { isAdmin: async () => true, isOwner: () => true, limit: async () => null } };
});
const list = async (qs: string, d: Deps = owner) => tovaryOtvet.parse(await (await handleTovary(get(`/${qs}`), HOFF, d)).json());
const otm = (id: string, action: string, d: Deps = owner, extra: Record<string, string> = {}) => handleOtmetka(post({ action }, extra), HOFF, id, d);

describe("POST …/otmetka — запись, обратимость", () => {
  it("«проверен»: запись «кто/когда», в списке и карточке; фильтр; ответ по контракту", async () => {
    const r = await otm(MODEL, "proveren");
    expect(r.status).toBe(200);
    expect(otmetkaOtvet.parse(await r.json())).toEqual({ ok: true, id: MODEL, status_proverki: "proveren", kto: "+7 *** **-45", kogda: "2026-12-29T17:00:00.000Z" });
    expect(store.data.get(900001)!.get(MODEL)).toEqual({ status: "proveren", kto: "+7 *** **-45", kogda: "2026-12-29T17:00:00.000Z" });
    expect((await list("?status=proveren")).items.map((t) => t.id)).toEqual([MODEL]);
    expect((await list("?status=ozhidaet_proverki")).items.map((t) => t.id)).toEqual([MODEL2]);
    const k = tovarKartaOtvet.parse(await (await handleKarta(get("/"), HOFF, MODEL, owner)).json());
    expect(k.tovar).toMatchObject({ status_proverki: "proveren", proverka: { kto: "+7 *** **-45", kogda: "2026-12-29T17:00:00.000Z" } });
  });

  it("«брак» → ждёт переделки; «не брак» снимает брак — снова ждёт проверки, записи нет", async () => {
    expect(otmetkaOtvet.parse(await (await otm(MODEL, "brak")).json()).status_proverki).toBe("ozhidaet_peredelki");
    expect((await list("?status=ozhidaet_peredelki")).items.map((t) => t.id)).toEqual([MODEL]);
    const r = otmetkaOtvet.parse(await (await otm(MODEL, "ne_brak")).json());
    expect(r).toMatchObject({ status_proverki: "ozhidaet_proverki", kto: null, kogda: null });
    expect(store.data.get(900001)!.has(MODEL)).toBe(false);
    expect((await list("?status=ozhidaet_peredelki")).items).toEqual([]);
    expect((await list("?status=ozhidaet_proverki")).items).toHaveLength(2);
  });

  it("«не брак» не снимает «проверен» и без отметки ничего не пишет (200)", async () => {
    await otm(MODEL, "proveren");
    const w = store.writes;
    expect(otmetkaOtvet.parse(await (await otm(MODEL, "ne_brak")).json()).status_proverki).toBe("proveren");
    expect(otmetkaOtvet.parse(await (await otm(MODEL2, "ne_brak")).json())).toMatchObject({ status_proverki: "ozhidaet_proverki", kto: null });
    expect(store.writes).toBe(w);
  });

  it("последнее слово владельца: брак поверх «проверен» и обратно", async () => {
    await otm(MODEL, "proveren");
    await otm(MODEL, "brak");
    expect((await list("")).items.find((t) => t.id === MODEL)!.status_proverki).toBe("ozhidaet_peredelki");
    await otm(MODEL, "proveren");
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
      expect(store.data.get(900001)!.get(MODEL)!.kto).toMatch(/\*/);   // маска, не номер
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
    expect((await handleOtmetka(post({ action: "удалить" }), HOFF, MODEL, owner)).status).toBe(400);
    expect((await handleOtmetka(post({}), HOFF, MODEL, owner)).status).toBe(400);
    expect((await handleOtmetka(new Request("https://x.test/o", { method: "POST", body: "не json" }), HOFF, MODEL, owner)).status).toBe(400);
    expect((await otm(`${HOFF}_нет-такого`, "proveren")).status).toBe(404);
    expect((await handleOtmetka(post({ action: "proveren" }), "5", MODEL, owner)).status).toBe(404);
    expect((await handleOtmetka(post({ action: "proveren" }), TVD, MODEL, owner)).status).toBe(404);
    const r = await otm(BEZ, "proveren");
    expect(r.status).toBe(409);
    expect(await r.json()).toEqual({ error: "net_modeli" });
    expect(store.writes).toBe(0);
  });

  it("хранилище не подключено — владелец получает 503, а не молчаливое «ок»", async () => {
    const d: Deps = { ...owner, store: undefined };
    for (const a of ["proveren", "brak", "ne_brak"]) {
      const r = await otm(MODEL, a, d);
      expect(r.status, a).toBe(503);
      expect(await r.json()).toEqual({ error: "hranilishche_ne_podklyucheno" });
    }
  });
});
