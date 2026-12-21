import { describe, expect, it } from "vitest";
import { POST as claimPost } from "@/app/api/trial/worker/claim/route";
import { workerAuth, workerBound, workerIdent, workerInstanceSec, workerSingleOn, workerTokenHash, workerTokens } from "@/lib/trial/auth";

// Z101 (блокер Astra Г5): токен воркера привязан к службе. Здесь — без базы: разбор настройки, отказы до обращения к БД.
// С базой (настоящие ручки, один живой запуск на id) — `_trial-worker-bind-db.ts` внутри trial-claim.test.ts.

const A = "a".repeat(40), B = "b".repeat(40), OLD = "o".repeat(40);
const hdr = (t?: string) => new Headers(t === undefined ? {} : { authorization: `Bearer ${t}` });
const env = (extra: Record<string, string> = {}) => ({ TRIAL_WORKER_TOKENS: `dev-A=${workerTokenHash(A)},dev-B=${workerTokenHash(B)}`, ...extra });

describe("именные токены воркера — разбор и проверка (Z101)", () => {
  it("хеш sha256 в hex; в env лежит только хеш, сам токен не нужен", () => {
    expect(workerTokenHash("abc")).toBe("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
    expect(JSON.stringify(env())).not.toContain(A);
  });

  it("токен узнаётся по имени; чужой, пустой и без Bearer — denied", () => {
    expect(workerIdent(hdr(A), env())).toEqual({ auth: "ok", name: "dev-A" });
    expect(workerIdent(hdr(B), env())).toEqual({ auth: "ok", name: "dev-B" });
    expect(workerIdent(hdr("c".repeat(40)), env())).toEqual({ auth: "denied", name: null });
    expect(workerIdent(hdr(""), env()).auth).toBe("denied");
    expect(workerIdent(hdr(), env()).auth).toBe("denied");
    expect(workerIdent(new Headers({ authorization: A }), env()).auth).toBe("denied");   // без слова Bearer
    expect(workerAuth(hdr(A), env())).toBe("ok");
  });

  it("старый общий токен после перехода — denied; только с TRIAL_WORKER_LEGACY=1 живёт (и не привязан)", () => {
    expect(workerIdent(hdr(OLD), env({ TRIAL_WORKER_TOKEN: OLD }))).toEqual({ auth: "denied", name: null });
    expect(workerIdent(hdr(OLD), env({ TRIAL_WORKER_TOKEN: OLD, TRIAL_WORKER_LEGACY: "1" }))).toEqual({ auth: "ok", name: null });
    expect(workerIdent(hdr(OLD), env({ TRIAL_WORKER_TOKEN: OLD, TRIAL_WORKER_LEGACY: "0" })).auth).toBe("denied");
    expect(workerIdent(hdr(A), env({ TRIAL_WORKER_TOKEN: OLD })).name).toBe("dev-A");
  });

  it("нет TRIAL_WORKER_TOKENS — прежнее поведение (общий токен, fail-closed без токена)", () => {
    expect(workerIdent(hdr(OLD), { TRIAL_WORKER_TOKEN: OLD })).toEqual({ auth: "ok", name: null });
    expect(workerIdent(hdr("x"), { TRIAL_WORKER_TOKEN: OLD }).auth).toBe("denied");
    expect(workerIdent(hdr(OLD), {}).auth).toBe("unconfigured");
    expect(workerIdent(hdr(OLD), { TRIAL_WORKER_TOKENS: "" }).auth).toBe("unconfigured");
  });

  it("опечатка в TRIAL_WORKER_TOKENS не оживляет общий токен молча: ручки закрыты (503)", () => {
    const bad = { TRIAL_WORKER_TOKEN: OLD, TRIAL_WORKER_TOKENS: "dev-A=не-хеш,=" + "0".repeat(64) + ",bad name=" + "1".repeat(64) };
    expect(workerTokens(bad)).toEqual([]);
    expect(workerIdent(hdr(OLD), bad).auth).toBe("unconfigured");
  });

  it("хеш в верхнем регистре и пробелы вокруг записей принимаются; повтор имени — любой из токенов", () => {
    const e = { TRIAL_WORKER_TOKENS: ` dev-A=${workerTokenHash(A).toUpperCase()} , dev-A=${workerTokenHash(B)}` };
    expect(workerIdent(hdr(A), e).name).toBe("dev-A");
    expect(workerIdent(hdr(B), e).name).toBe("dev-A");        // две записи одной службы — окно ротации: старый и новый токен вместе
  });

  it("workerBound: именной токен — только со своим workerId (403 worker_id_mismatch), общий — не привязан", async () => {
    const req = (t: string) => new Request("http://app/x", { method: "POST", headers: { authorization: `Bearer ${t}` } });
    const e = env({ TRIAL_WORKER_TOKEN: OLD, TRIAL_WORKER_LEGACY: "1" });
    expect(workerBound(req(A), "dev-A", e)).toBeNull();
    const bad = workerBound(req(A), "dev-evil", e)!;
    expect(bad.status).toBe(403);
    expect(((await bad.json()) as { error: string }).error).toBe("worker_id_mismatch");
    expect(workerBound(req(A), "dev-B", e)!.status).toBe(403);
    expect(workerBound(req(OLD), "что-угодно", e)).toBeNull();
  });

  it("съёмщик автофото (Z101): с TRIAL_PHOTO_TOKENS ручки photos/* — только его токены, ручки воркера он не открывает, тур (any) — оба; без него — как раньше", () => {
    const P = "p".repeat(40);
    const e = env({ TRIAL_PHOTO_TOKENS: `dev-host-photos=${workerTokenHash(P)}`, TRIAL_WORKER_TOKEN: OLD });
    expect(workerIdent(hdr(P), e, "photos")).toEqual({ auth: "ok", name: "dev-host-photos" });
    expect(workerIdent(hdr(A), e, "photos").auth).toBe("denied");                        // токен воркера заданий на photos/* — нет
    expect(workerIdent(hdr(OLD), e, "photos").auth).toBe("denied");                      // общий — нет (и без LEGACY, и с ним ниже)
    expect(workerIdent(hdr(P), e).auth).toBe("denied");                                  // токен съёмщика на ручках воркера — нет
    expect(workerIdent(hdr(P), e, "worker").auth).toBe("denied");
    expect(workerIdent(hdr(A), e, "worker")).toEqual({ auth: "ok", name: "dev-A" });
    expect(workerIdent(hdr(P), e, "any")).toEqual({ auth: "ok", name: "dev-host-photos" });
    expect(workerIdent(hdr(A), e, "any")).toEqual({ auth: "ok", name: "dev-A" });
    expect(workerIdent(hdr("c".repeat(40)), e, "any").auth).toBe("denied");
    expect(workerIdent(hdr(OLD), { ...e, TRIAL_WORKER_LEGACY: "1" }, "photos").auth).toBe("ok");   // окно перехода — общий токен ещё живой
    // PHOTO не задан → photos/* принимают токены воркера, как до этой правки
    const noPhoto = env({ TRIAL_WORKER_TOKEN: OLD });
    expect(workerIdent(hdr(A), noPhoto, "photos")).toEqual({ auth: "ok", name: "dev-A" });
    expect(workerIdent(hdr(P), noPhoto, "any").auth).toBe("denied");
    expect(workerAuth(hdr(P), e, "photos")).toBe("ok");
    expect(workerAuth(hdr(P), {}, "photos")).toBe("unconfigured");
    // только съёмщик настроен: ручки воркера закрыты (503), photos и тур — работают
    const onlyPhoto = { TRIAL_PHOTO_TOKENS: `dev-host-photos=${workerTokenHash(P)}` };
    expect(workerIdent(hdr(P), onlyPhoto, "worker").auth).toBe("unconfigured");
    expect(workerIdent(hdr(P), onlyPhoto, "photos").auth).toBe("ok");
    expect(workerIdent(hdr(P), onlyPhoto, "any").auth).toBe("ok");
    expect(workerTokens(e, "TRIAL_PHOTO_TOKENS")).toEqual([{ name: "dev-host-photos", hash: workerTokenHash(P) }]);
  });

  it("workerBound со scope photos: токен съёмщика — только со своим id (PID-id — 403)", async () => {
    const P = "p".repeat(40);
    const e = { TRIAL_PHOTO_TOKENS: `dev-host-photos=${workerTokenHash(P)}` };
    const req = new Request("http://app/x", { method: "POST", headers: { authorization: `Bearer ${P}` } });
    expect(workerBound(req, "dev-host-photos", e, "photos")).toBeNull();
    const bad = workerBound(req, "dev-host-4242", e, "photos")!;
    expect(bad.status).toBe(403);
    expect(((await bad.json()) as { error: string }).error).toBe("worker_id_mismatch");
  });

  it("настройки режима «один запуск»: включается только «1»; окно 60 с по умолчанию, 5–3600 с", () => {
    expect(workerSingleOn({})).toBe(false);
    expect(workerSingleOn({ TRIAL_WORKER_SINGLE: "true" })).toBe(false);
    expect(workerSingleOn({ TRIAL_WORKER_SINGLE: "1" })).toBe(true);
    expect(workerInstanceSec({})).toBe(60);
    expect(workerInstanceSec({ TRIAL_WORKER_INSTANCE_SEC: "10" })).toBe(10);
    expect(workerInstanceSec({ TRIAL_WORKER_INSTANCE_SEC: "1" })).toBe(60);
    expect(workerInstanceSec({ TRIAL_WORKER_INSTANCE_SEC: "99999" })).toBe(3600);
    expect(workerInstanceSec({ TRIAL_WORKER_INSTANCE_SEC: "abc" })).toBe(60);
  });
});

describe("ручка claim: отказы до обращения к базе (Z101)", () => {
  const prev = { ...process.env };
  const call = (token: string, workerId: string, extra: Record<string, unknown> = {}) =>
    claimPost(new Request("http://app/api/trial/worker/claim", { method: "POST", headers: { authorization: `Bearer ${token}`, "content-type": "application/json" }, body: JSON.stringify({ workerId, ...extra }) }));
  const restore = () => { for (const k of ["TRIAL_WORKER_TOKEN", "TRIAL_WORKER_TOKENS", "TRIAL_WORKER_LEGACY", "TRIAL_WORKER_SINGLE"]) { if (prev[k] === undefined) delete process.env[k]; else process.env[k] = prev[k]; } };

  it("второй воркер с тем же токеном под чужим id — 403; прежний общий токен — 401; без номера запуска при SINGLE — 403", async () => {
    try {
      process.env.TRIAL_WORKER_TOKENS = env().TRIAL_WORKER_TOKENS;
      process.env.TRIAL_WORKER_TOKEN = OLD;
      delete process.env.TRIAL_WORKER_LEGACY;
      const second = await call(A, "dev-evil");
      expect(second.status).toBe(403);
      expect(((await second.json()) as { error: string }).error).toBe("worker_id_mismatch");
      expect((await call(OLD, "dev-A")).status).toBe(401);
      expect((await call("x".repeat(40), "dev-A")).status).toBe(401);
      process.env.TRIAL_WORKER_SINGLE = "1";
      const noInst = await call(A, "dev-A");
      expect(noInst.status).toBe(403);
      expect(((await noInst.json()) as { error: string }).error).toBe("worker_instance_required");
    } finally { restore(); }
  });

  it("номер запуска проверяется контрактом: короткий/с пробелом — 400", async () => {
    try {
      process.env.TRIAL_WORKER_TOKEN = OLD;
      delete process.env.TRIAL_WORKER_TOKENS;
      expect((await call(OLD, "dev-A", { instance: "short" })).status).toBe(400);
      expect((await call(OLD, "dev-A", { instance: "has space in it" })).status).toBe(400);
    } finally { restore(); }
  });
});
