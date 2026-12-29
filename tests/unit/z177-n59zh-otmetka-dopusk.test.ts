// Z177-n59ж: допуск к отметке владельца — только владелец; не владельцу 404 (и счётчик частоты не трогается); частота выше предела — 429; пресет и число лежат в porogi.json.
import { describe, expect, it, vi } from "vitest";
import { PRESETS } from "@/lib/ratelimit";
import POROGI from "@/lib/admin/porogi.json";
import { otmetkaDopusk } from "@/lib/admin/magaziny/otmetka";
import { signAdminToken, ADMIN_COOKIE } from "@/lib/admin/session";

const req = (cookie?: string): Request => new Request("https://x.test/otmetka", { method: "POST", headers: cookie ? { cookie } : {} });
const ok = async (): Promise<boolean> => true;
const net = async (): Promise<boolean> => false;
const status = async (r: Response | null): Promise<number | null> => (r ? r.status : null);

describe("Z177-n59ж: допуск к отметке — роль владельца", () => {
  it("владелец в пределах частоты — пускает (null)", async () => {
    const limit = vi.fn(async () => null);
    expect(await otmetkaDopusk(req(), { isAdmin: ok, isOwner: () => true, limit })).toBeNull();
    expect(limit).toHaveBeenCalledTimes(1);
  });
  it("сотрудник «Админ» (не владелец) — 404, счётчик частоты не трогается", async () => {
    const limit = vi.fn(async () => null);
    expect(await status(await otmetkaDopusk(req(), { isAdmin: ok, isOwner: () => false, limit }))).toBe(404);
    expect(limit).not.toHaveBeenCalled();
  });
  it("не вошёл (партнёр, чужой) — 404, даже если «владелец» по маске", async () => {
    const limit = vi.fn(async () => null);
    expect(await status(await otmetkaDopusk(req(), { isAdmin: net, isOwner: () => true, limit }))).toBe(404);
    expect(limit).not.toHaveBeenCalled();
  });
  it("частота выше предела — 429 с Retry-After, запись не доходит", async () => {
    const r = await otmetkaDopusk(req(), {
      isAdmin: ok, isOwner: () => true,
      limit: async () => new Response("slow", { status: 429, headers: { "Retry-After": "30" } }),
    });
    expect(r?.status).toBe(429);
    expect(r?.headers.get("retry-after")).toBe("30");
  });
  it("настоящая проверка роли: cookie владельца из ADMIN_OWNER_PHONES — да; другого администратора — нет; без cookie — нет", async () => {
    const env = { TRIAL_OWN_KEY: "k".repeat(40), ADMIN_PHONES: "79001112233,79004445566", ADMIN_OWNER_PHONES: "79001112233" } as unknown as NodeJS.ProcessEnv;
    const keep = { ...process.env };
    Object.assign(process.env, env);
    try {
      const now = Date.now();
      const tokOwner = signAdminToken(now, process.env, "79001112233");
      const tokStaff = signAdminToken(now, process.env, "79004445566");
      expect(tokOwner && tokStaff).toBeTruthy();
      const dep = { isAdmin: ok, limit: async () => null };
      expect(await otmetkaDopusk(req(`${ADMIN_COOKIE}=${tokOwner}`), dep)).toBeNull();
      expect(await status(await otmetkaDopusk(req(`${ADMIN_COOKIE}=${tokStaff}`), dep))).toBe(404);
      expect(await status(await otmetkaDopusk(req(), dep))).toBe(404);
    } finally {
      for (const k of Object.keys(env)) delete (process.env as Record<string, string | undefined>)[k];
      Object.assign(process.env, keep);
    }
  });
});

describe("Z177-n59ж: частота отметки", () => {
  it("число — в porogi.json, пресет берёт его оттуда: 60 в минуту с адреса", () => {
    expect(POROGI.otmetkaPerMin).toBe(60);
    expect(PRESETS.adminOtmetka("1.2.3.4").rules[0]).toEqual({ key: "admin-otmetka:ip:1.2.3.4", limit: 60, windowSec: 60 });
  });
});
