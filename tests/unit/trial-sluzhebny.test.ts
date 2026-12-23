import { readFileSync } from "node:fs";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SLUZHEBNY_KNOPKA, sluzhebnyHref, sluzhebnyTarget, sluzhebnyVisible } from "@/lib/trial/sluzhebny";
import { textOf } from "@/lib/trial/i18n";

// «СЛУЖЕБНЫЙ РЕЖИМ» (владелец 30.11, TG 2363): кнопка на итоговой странице /try → ручка /api/trial/<id>/sluzhebny → 302 на страницу проверки с СЕРВЕРНЫМ
// ключом. Один выключатель `SLUZHEBNY_KNOPKA` на кнопку и ручку («потом просто кнопку убрать»). Ключ — подставной, настоящий не читается.
const ID = "A".repeat(22);
const K = "k".repeat(22);
const OWN = "Z".repeat(40);                                   // подставной ключ владельца
const jobs: { v: unknown } = { v: { reader: "etazhi" } };
vi.mock("@/lib/ratelimit/http", () => ({ guard: async () => null }));
// задание партнёра API (`lib/trial/open-id.ts`) здесь не участвует: база подменена, проверку «не партнёр» держит `partner-api-db.test.ts`
vi.mock("@/lib/trial/open-id", async () => { const { validId } = await import("@/lib/trial/http"); return { openTrialId: async (id: string) => validId(id) }; });
vi.mock("@/lib/trial/repo-public", () => ({ jobView: async () => jobs.v }));

async function get(query = "", id = ID) {
  const { GET } = await import("@/app/api/trial/[id]/sluzhebny/route");
  return GET(new Request(`http://app/api/trial/${id}/sluzhebny${query}`), { params: Promise.resolve({ id }) });
}

describe("кнопка «Служебный режим»: когда видна", () => {
  it("вкл по умолчанию (слово владельца); путь Этажей и нет ключа владельца в адресе → видна", () => {
    expect(SLUZHEBNY_KNOPKA).toBe(true);
    expect(sluzhebnyVisible("etazhi", null)).toBe(true);
    expect(sluzhebnyVisible("etazhi", "короткий")).toBe(true);        // кривой `o` — как нет
  });
  it("−контроль: выключатель выкл, не путь Этажей, или ключ владельца уже в адресе — кнопки нет", () => {
    expect(sluzhebnyVisible("etazhi", null, false)).toBe(false);
    expect(sluzhebnyVisible("legacy", null)).toBe(false);
    expect(sluzhebnyVisible("etazhi", OWN)).toBe(false);               // страница проверки и так открыта
  });
  it("адрес ручки: ключ правки (если форма та) едет дальше, чужая форма — нет; надпись RU и EN", () => {
    expect(sluzhebnyHref(ID, K)).toBe(`/api/trial/${ID}/sluzhebny?k=${K}`);
    expect(sluzhebnyHref(ID, "x")).toBe(`/api/trial/${ID}/sluzhebny`);
    expect(sluzhebnyHref(ID)).toBe(`/api/trial/${ID}/sluzhebny`);
    expect(textOf("ru").done.staff).toBe("Служебный режим");
    expect(textOf("en").done.staff).toBe("Staff mode");
  });
  it("ключа в коде страницы нет; кнопка и ручка берут решение из ОДНОГО места (по коду)", () => {
    const page = readFileSync("components/trial/TrialResult.tsx", "utf8");
    expect(page).not.toMatch(/TRIAL_OWN_KEY/);
    expect(page).toContain("sluzhebnyVisible(job.reader, o)");
    expect(page).toContain("const hold = sluzhebnyVisible(job.reader, o)");     // кнопка есть, но «готово» не держит (TG 6643)
    expect(page).toContain("if (ask) return;");                                  // переход — и при hold; не уводим лишь задание с вопросом о площадях/размерах
    expect(page).not.toContain("if (ask || hold) return;");
    expect(page).toContain("waitSum ? OPEN_TOUR_DELAY_MS : 0");                // готово → переход сразу (TG 6643); ждём лишь сводку площадей
    expect(page).toContain("{opening ? null : <a ");                           // кнопка — запасная, после OPEN_TOUR_DELAY_MS
    const status = readFileSync("components/trial/TrialStatus.tsx", "utf8");     // страница «тура не вышло» у задания Этажей — кнопка и там
    expect(status).toContain("sluzhebnyVisible(job.reader, owner)");
    expect(status).not.toMatch(/TRIAL_OWN_KEY/);
    const route = readFileSync("app/api/trial/[id]/sluzhebny/route.ts", "utf8");
    expect(route).toContain("sluzhebnyTarget(id, editKeyParam(req))");
    expect(route).toContain("...TRIAL_HEADERS");
    expect(route).not.toMatch(/console\./);                            // ключ в журналы не пишем
  });
});

describe("ручка /api/trial/<id>/sluzhebny", () => {
  const saved = process.env.TRIAL_OWN_KEY;
  beforeEach(() => { jobs.v = { reader: "etazhi" }; process.env.TRIAL_OWN_KEY = OWN; });
  afterEach(() => { if (saved === undefined) delete process.env.TRIAL_OWN_KEY; else process.env.TRIAL_OWN_KEY = saved; });

  it("цель: серверный ключ на страницу проверки; ключ правки дописывается; выкл / нет ключа / короткий ключ → null", () => {
    expect(sluzhebnyTarget(ID, null, { TRIAL_OWN_KEY: OWN } as unknown as NodeJS.ProcessEnv)).toBe(`/try/${ID}/check?o=${OWN}`);
    expect(sluzhebnyTarget(ID, K, { TRIAL_OWN_KEY: OWN } as unknown as NodeJS.ProcessEnv)).toBe(`/try/${ID}/check?o=${OWN}&k=${K}`);
    expect(sluzhebnyTarget(ID, null, { TRIAL_OWN_KEY: OWN } as unknown as NodeJS.ProcessEnv, false)).toBeNull();       // выключатель выкл
    expect(sluzhebnyTarget(ID, null, {} as NodeJS.ProcessEnv)).toBeNull();                                           // ключа на сервере нет
    expect(sluzhebnyTarget(ID, null, { TRIAL_OWN_KEY: "short" } as unknown as NodeJS.ProcessEnv)).toBeNull();        // короче 32 — пропуска нет ни у кого
  });
  it("302 на страницу проверки; ключ только в Location; заголовки no-store и no-referrer", async () => {
    const r = await get(`?k=${K}`);
    expect(r.status).toBe(302);
    expect(r.headers.get("location")).toBe(`/try/${ID}/check?o=${OWN}&k=${K}`);
    expect(r.headers.get("cache-control")).toBe("private, no-store");
    expect(r.headers.get("referrer-policy")).toBe("no-referrer");
    expect(await r.text()).toBe("");                                   // в теле ключа нет
  });
  it("404: нет ключа на сервере / короткий ключ / нет задания / задание не путём Этажей / кривой id / срок вышел", async () => {
    delete process.env.TRIAL_OWN_KEY;
    expect((await get()).status).toBe(404);
    process.env.TRIAL_OWN_KEY = "short";
    expect((await get()).status).toBe(404);
    process.env.TRIAL_OWN_KEY = OWN;
    jobs.v = undefined;
    expect((await get()).status).toBe(404);
    jobs.v = { reader: "legacy" };
    expect((await get()).status).toBe(404);
    jobs.v = "expired";
    expect((await get()).status).toBe(404);
    jobs.v = { reader: "etazhi" };
    expect((await get("", "кривой")).status).toBe(404);
    expect((await get()).status).toBe(302);                            // контроль: всё на месте — 302
  });
  it("ключ не попадает в тело отказа", async () => {
    jobs.v = undefined;
    const r = await get();
    expect(await r.text()).not.toContain(OWN);
  });
});
