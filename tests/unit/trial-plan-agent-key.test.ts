import { beforeEach, describe, expect, it, vi } from "vitest";

import { editKeyHash } from "@/lib/trial/edit-key";

// «ПРОЙТИСЬ В 3D» В ТУРЕ (T-try-podbiraem, владелец TG 2368; директор 29.11: «ручка плана принимает ?k= наряду с ?o=»): план Этажей (plan.v1) для Planwalk
// отдаётся владельцу по `?o=` (как было) И агенту по ключу правки `?k=` ЭТОГО задания (проверка как у `edits`: хэш в базе). Чужой ключ — 403, никакого
// ключа / ключ не той формы / нет задания — 404. База и файл плана — заглушки (проверяется только решение ручки). Контроль «минус»: на ручке из
// origin/main тесты про `?k=` красные (она знала только `?o=`).
const ID = "A".repeat(22);
const K_GOOD = "g".repeat(22);
const K_FOREIGN = "x".repeat(22);
const OWN = "O".repeat(40);
const PLAN = { version: 1, name: "english description", levels: [{ id: "L1", walls: [] }] };

const state: { access: { keyHash: string | null; confirmed: boolean } | undefined } = { access: undefined };
vi.mock("@/lib/ratelimit/http", () => ({ guard: async () => null }));
// задание партнёра API (`lib/trial/open-id.ts`) здесь не участвует: база подменена, проверку «не партнёр» держит `partner-api-db.test.ts`
vi.mock("@/lib/trial/open-id", async () => { const { validId } = await import("@/lib/trial/http"); return { openTrialId: async (id: string) => validId(id) }; });
vi.mock("@/lib/trial/buyer-gate", () => ({ tourAccess: async () => state.access }));
vi.mock("@/lib/trial/repo-bundle", () => ({ latestBundle: async () => "not_ready" }));   // имена из текущей версии — тест `trial-plan-brodilka-versiya`
vi.mock("@/lib/trial/repo-plan", () => ({
  readPlan: async () => ({ handle: { readFile: async () => JSON.stringify(PLAN), close: async () => undefined }, size: 1 }),
}));

async function get(query: string, id = ID) {
  const { GET } = await import("@/app/api/trial/[id]/plan/route");
  const r = await GET(new Request(`http://app/api/trial/${id}/plan${query}`), { params: Promise.resolve({ id }) });
  return { status: r.status, text: await r.text() };
}

describe("план Этажей для Planwalk: ключ владельца или ключ агента этого задания", () => {
  beforeEach(() => {
    state.access = { keyHash: editKeyHash(K_GOOD), confirmed: false };
    process.env.TRIAL_OWN_KEY = OWN;
  });

  it("ключ владельца ?o= — 200, заголовок плана подменён (как было)", async () => {
    const r = await get(`?o=${OWN}&lang=ru`);
    expect(r.status).toBe(200);
    expect(JSON.parse(r.text).name).toBe("План квартиры");
  });

  it("ключ агента ?k= этого задания — 200, RU и EN заголовок", async () => {
    const ru = await get(`?k=${K_GOOD}&lang=ru`);
    expect(ru.status).toBe(200);
    expect(JSON.parse(ru.text).name).toBe("План квартиры");
    expect(JSON.parse((await get(`?k=${K_GOOD}&lang=en&v=3`)).text).name).toBe("Apartment plan");
  });

  it("ключ агента проходит и до, и после подтверждения планировки", async () => {
    state.access = { keyHash: editKeyHash(K_GOOD), confirmed: true };
    expect((await get(`?k=${K_GOOD}`)).status).toBe(200);
  });

  it("чужой ключ ?k= — 403, тела плана нет", async () => {
    const r = await get(`?k=${K_FOREIGN}`);
    expect(r.status).toBe(403);
    expect(r.text).not.toContain("levels");
  });

  it("у задания нет ключа правки (старое) — любой ?k= — 403", async () => {
    state.access = { keyHash: null, confirmed: false };
    expect((await get(`?k=${K_GOOD}`)).status).toBe(403);
  });

  it("ни ?o=, ни ?k= — 404; ключ не той формы — 404; чужой ?o= и нет ?k= — 404", async () => {
    expect((await get("")).status).toBe(404);
    expect((await get("?k=short")).status).toBe(404);
    expect((await get(`?o=${"Z".repeat(40)}`)).status).toBe(404);
  });

  it("задания нет — 404 даже с ?k=; плохой id — 404", async () => {
    state.access = undefined;
    expect((await get(`?k=${K_GOOD}`)).status).toBe(404);
    expect((await get(`?k=${K_GOOD}`, "bad")).status).toBe(404);
  });
});
