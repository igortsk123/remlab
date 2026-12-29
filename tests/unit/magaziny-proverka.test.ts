import path from "node:path";
import { beforeEach, describe, expect, it } from "vitest";
import { magaziniOtvet, tovarKartaOtvet, tovaryOtvet } from "@/contracts/magaziny";
import { handleKarta, handleMagaziny, handleTovary, type Deps } from "@/lib/admin/magaziny/handlers";
import { hranilisheNePodklyucheno, type ProverkaStore, type ProverkaZapis } from "@/lib/admin/magaziny/proverka";
import { resetSnapshotCache } from "@/lib/admin/magaziny/snimok";

// Z177-n59е (TG 872, ❓530/❓531): ТОЛЬКО ЧТЕНИЕ статуса проверки — `status_proverki` в списке и карточке, фильтр ?status=, «кто/когда» в карточке.
// Отметки пишет a11, хранилище приёмки — a5; здесь заглушка в памяти. Без хранилища: статус null. Неполный фид (карантин) товары не убирает.

const FIX = path.join(process.cwd(), "tests/fixtures/magaziny");
const NOW = Date.parse("2026-12-29T17:00:00Z");
const HOFF = "900001";
const get = (url: string) => new Request(`https://x.test${url}`);
const MODEL = `${HOFF}_80412311`;   // «Модель есть»
const MODEL2 = `${HOFF}_70005`;     // «Модель есть»
const BEZ = `${HOFF}_70001`;        // «не нужна»

const zapis = (status: "proveren" | "brak"): ProverkaZapis => ({ status, kto: "+7 *** **-45", kogda: "2026-12-29T16:00:00.000Z" });
const nope = async (): Promise<never> => { throw new Error("запись в этом тесте не нужна"); };
const memStore = (data: Record<string, ProverkaZapis> = {}): ProverkaStore => ({ chitat: async () => new Map(Object.entries(data)), proveren: nope, brak: nope, neBrak: nope });
const withStore = (store?: ProverkaStore): Deps => ({ isAdmin: async () => true, dir: FIX, now: NOW, ...(store ? { store } : {}) });
beforeEach(() => resetSnapshotCache());
const list = async (qs: string, d: Deps) => tovaryOtvet.parse(await (await handleTovary(get(`/${qs}`), HOFF, d)).json());

describe("status_proverki и фильтр ?status=", () => {
  it("хранилище не подключено — status_proverki null у всех, фильтр пуст, карточка без отметки", async () => {
    const d = withStore(hranilisheNePodklyucheno);
    const j = await list("", d);
    expect(j.items.length).toBeGreaterThan(0);
    expect(j.items.every((t) => t.status_proverki === null)).toBe(true);
    expect((await list("?status=ozhidaet_proverki", d)).items).toEqual([]);
    const k = tovarKartaOtvet.parse(await (await handleKarta(get("/"), HOFF, MODEL, d)).json());
    expect(k.tovar.status_proverki).toBeNull();
    expect(k.tovar.proverka).toBeNull();
  });

  it("хранилище упало на чтении — список и карточка не падают, статусы null", async () => {
    const d = withStore({ ...memStore(), chitat: async () => { throw new Error("db"); } });
    expect((await list("", d)).items.every((t) => t.status_proverki === null)).toBe(true);
    expect((await handleKarta(get("/"), HOFF, MODEL, d)).status).toBe(200);
  });

  it("отметок нет — «Модель есть» ждёт проверки, остальные null; фильтр отдаёт ровно «Модель есть»", async () => {
    const d = withStore(memStore());
    const j = await list("", d);
    for (const t of j.items) expect(t.status_proverki, t.id).toBe(t.sostoyanie === "model_est" ? "ozhidaet_proverki" : null);
    const f = await list("?status=ozhidaet_proverki", d);
    expect(f.items.map((t) => t.id).sort()).toEqual([MODEL, MODEL2].sort());
    expect(f.naideno).toBe(2);
    expect(f.vsego).toBe(j.vsego);
    expect((await list("?status=proveren", d)).items).toEqual([]);
  });

  it("проверен / брак из хранилища: статусы, фильтры, «кто/когда» в карточке; на не «Модель есть» отметка статуса не даёт", async () => {
    const d = withStore(memStore({ [MODEL]: zapis("proveren"), [MODEL2]: zapis("brak"), [BEZ]: zapis("proveren") }));
    const j = await list("", d);
    expect(j.items.find((t) => t.id === MODEL)!.status_proverki).toBe("proveren");
    expect(j.items.find((t) => t.id === MODEL2)!.status_proverki).toBe("ozhidaet_peredelki");
    expect(j.items.find((t) => t.id === BEZ)!.status_proverki).toBeNull();
    expect((await list("?status=proveren", d)).items.map((t) => t.id)).toEqual([MODEL]);
    expect((await list("?status=ozhidaet_peredelki", d)).items.map((t) => t.id)).toEqual([MODEL2]);
    expect((await list("?status=ozhidaet_proverki", d)).items).toEqual([]);
    const k = tovarKartaOtvet.parse(await (await handleKarta(get("/"), HOFF, MODEL, d)).json());
    expect(k.tovar).toMatchObject({ status_proverki: "proveren", proverka: { kto: "+7 *** **-45", kogda: "2026-12-29T16:00:00.000Z" } });
  });

  it("брак снят в хранилище (записи нет) — снова «ждёт проверки»; фильтр вместе с q и страницами", async () => {
    const d = withStore(memStore({ [MODEL]: zapis("brak") }));
    expect((await list("?status=ozhidaet_peredelki", d)).items.map((t) => t.id)).toEqual([MODEL]);
    const d2 = withStore(memStore());
    expect((await list("?status=ozhidaet_peredelki", d2)).items).toEqual([]);
    expect((await list("?status=ozhidaet_proverki", d2)).naideno).toBe(2);
  });

  it("плохое значение ?status= — 400; не владелец — 404", async () => {
    expect((await handleTovary(get("/?status=ok"), HOFF, withStore())).status).toBe(400);
    expect((await handleTovary(get("/?status=proveren"), HOFF, { ...withStore(memStore()), isAdmin: async () => false })).status).toBe(404);
  });
});

describe("неполный фид (карантин): товары магазина не пропадают", () => {
  it("hoff.ru в карантине (shrunk): в списке все разбираемые строки снимка, карточки открываются; статусы проверки их не прячут", async () => {
    const d = withStore(memStore({ [MODEL]: zapis("brak") }));
    const mag = magaziniOtvet.parse(await (await handleMagaziny(get("/"), d)).json());
    const hoff = mag.magaziny.find((m) => m.id === 900001)!;
    expect(hoff.status).toBe("Карантин");
    const j = await list("", d);
    expect(j.vsego).toBe(7);          // все разбираемые строки файла (восьмая в примере — намеренно битая), ни одна не убрана из-за карантина
    expect(j.naideno).toBe(7);
    for (const t of j.items) expect((await handleKarta(get("/"), HOFF, t.id, d)).status).toBe(200);
    expect(mag.magaziny).toHaveLength(7);   // и магазины: ни один не пропал
    // фильтр по статусу сужает показ, но не «теряет» товар: без фильтра все на месте
    expect((await list("?status=ozhidaet_peredelki", d)).naideno).toBe(1);
    expect((await list("", d)).naideno).toBe(7);
  });
});
