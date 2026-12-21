import { beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { workerTokenHash } from "@/lib/trial/auth";

// Z101 (блокер Astra Г5, «обход замка вторым воркером») на НАСТОЯЩЕЙ Postgres, через настоящие ручки claim: токен привязан к службе (workerId),
// старый общий токен после перехода — отказ, при TRIAL_WORKER_SINGLE=1 второй живой запуск того же id — 409.
// Подключается внутрь `describe` файла trial-claim.test.ts (тот чистит таблицы перед каждым тестом).

type Ctx = { pg: ReturnType<typeof postgresT>; seed: () => Promise<{ id: string }> };

const KEYS = ["TRIAL_WORKER_TOKENS", "TRIAL_WORKER_LEGACY", "TRIAL_WORKER_SINGLE", "TRIAL_WORKER_INSTANCE_SEC"] as const;
const TOK_A = "a".repeat(40);        // токен службы dev-A
const TOK_B = "b".repeat(40);        // токен службы dev-B
let OLD = "";                          // общий токен стенда (его кладёт beforeAll trial-claim.test.ts) — читаем перед каждым тестом

export function workerBindDbTests(c: () => Ctx): void {
  beforeEach(() => { OLD = process.env.TRIAL_WORKER_TOKEN ?? ""; });
  const post = async (token: string, body: Record<string, unknown>) => {
    const { POST } = await import("@/app/api/trial/worker/claim/route");
    return POST(new Request("http://app/api/trial/worker/claim", {
      method: "POST", headers: { authorization: `Bearer ${token}`, "content-type": "application/json" }, body: JSON.stringify({ version: "v", ...body }),
    }));
  };
  const named = () => { process.env.TRIAL_WORKER_TOKENS = `dev-A=${workerTokenHash(TOK_A)},dev-B=${workerTokenHash(TOK_B)}`; };
  const jobs = (id: string) => c().pg`select worker_id, status from trial_jobs where id = ${id}`;
  const age = (id: string, sec: number) => c().pg`update trial_workers set last_seen = now() - make_interval(secs => ${sec}) where id = ${id}`;
  const clean = () => { for (const k of KEYS) delete process.env[k]; process.env.TRIAL_WORKER_TOKEN = OLD; };

  describe("токен воркера привязан к службе (Z101, Г5)", () => {
    it("именной токен со своим workerId — работает: задание получено, воркер отмечен", async () => {
      try {
        named();
        const { id } = await c().seed();
        const r = await post(TOK_A, { workerId: "dev-A" });
        expect(r.status).toBe(200);
        expect(((await r.json()) as { job: { id: string } | null }).job?.id).toBe(id);
        expect((await jobs(id))[0]!.worker_id).toBe("dev-A");
        expect((await c().pg`select id from trial_workers`).map((x) => x.id)).toEqual(["dev-A"]);
      } finally { clean(); }
    });

    it("второй воркер с тем же токеном, но под другим id — отказ 403: задание не отдано, в trial_workers он не появился", async () => {
      try {
        named();
        const { id } = await c().seed();
        const r = await post(TOK_A, { workerId: "dev-evil" });
        expect(r.status).toBe(403);
        expect(((await r.json()) as { error: string }).error).toBe("worker_id_mismatch");
        expect((await jobs(id))[0]!.status).toBe("queued");
        expect(await c().pg`select id from trial_workers`).toHaveLength(0);
        // и под id ДРУГОЙ именной службы тоже нельзя: токен A не выдаёт себя за B
        expect((await post(TOK_A, { workerId: "dev-B" })).status).toBe(403);
        // фото-автосъёмка — та же привязка
        const { POST: photos } = await import("@/app/api/trial/worker/photos/claim/route");
        const pr = await photos(new Request("http://app/api/trial/worker/photos/claim", {
          method: "POST", headers: { authorization: `Bearer ${TOK_A}`, "content-type": "application/json" }, body: JSON.stringify({ workerId: "dev-evil" }),
        }));
        expect(pr.status).toBe(403);
      } finally { clean(); }
    });

    it("старый общий токен после перехода — отказ 401 (задание не берёт); с TRIAL_WORKER_LEGACY=1 на время перехода — работает", async () => {
      try {
        named();
        const { id } = await c().seed();
        const old = await post(OLD!, { workerId: "dev-A" });
        expect(old.status).toBe(401);
        expect((await jobs(id))[0]!.status).toBe("queued");
        process.env.TRIAL_WORKER_LEGACY = "1";
        expect((await post(OLD!, { workerId: "dev-whatever" })).status).toBe(200);        // общий токен не привязан, как раньше — только на время перехода
      } finally { clean(); }
    });

    it("TRIAL_WORKER_TOKENS не задан — всё как раньше: общий токен, любой workerId", async () => {
      const { id } = await c().seed();
      const r = await post(OLD!, { workerId: "dev-any" });
      expect(r.status).toBe(200);
      expect(((await r.json()) as { job: { id: string } | null }).job?.id).toBe(id);
    });
  });

  describe("один живой запуск на workerId (TRIAL_WORKER_SINGLE=1, Z101)", () => {
    const I1 = "instance-one-0001", I2 = "instance-two-0002";

    it("пока первый запуск опрашивает — второй с тем же токеном и id получает 409 и задание не берёт; первый работает дальше", async () => {
      try {
        named();
        process.env.TRIAL_WORKER_SINGLE = "1";
        const { id } = await c().seed();
        expect((await post(TOK_A, { workerId: "dev-A", instance: I1, paused: true })).status).toBe(200);     // первый занял id (на паузе — задание не берёт)
        const second = await post(TOK_A, { workerId: "dev-A", instance: I2 });
        expect(second.status).toBe(409);
        expect(((await second.json()) as { error: string }).error).toBe("worker_instance_conflict");
        expect((await jobs(id))[0]!.status).toBe("queued");                                                  // второй ничего не унёс
        const first = await post(TOK_A, { workerId: "dev-A", instance: I1 });
        expect(first.status).toBe(200);
        expect(((await first.json()) as { job: { id: string } | null }).job?.id).toBe(id);
        expect((await c().pg`select instance from trial_workers where id = 'dev-A'`)[0]!.instance).toBe(I1);
      } finally { clean(); }
    });

    it("без номера запуска при включённом режиме — 403 (старый воркер без `instance` не проскочит)", async () => {
      try {
        named();
        process.env.TRIAL_WORKER_SINGLE = "1";
        const r = await post(TOK_A, { workerId: "dev-A" });
        expect(r.status).toBe(403);
        expect(((await r.json()) as { error: string }).error).toBe("worker_instance_required");
      } finally { clean(); }
    });

    it("прежний запуск замолчал дольше окна (перезапуск после сбоя) — новый занимает id, прежний после этого получает 409", async () => {
      try {
        named();
        process.env.TRIAL_WORKER_SINGLE = "1";
        expect((await post(TOK_A, { workerId: "dev-A", instance: I1, paused: true })).status).toBe(200);
        await age("dev-A", 30);
        expect((await post(TOK_A, { workerId: "dev-A", instance: I2, paused: true })).status).toBe(409);     // 30 с < 60 с — ещё живой
        await age("dev-A", 61);
        expect((await post(TOK_A, { workerId: "dev-A", instance: I2, paused: true })).status).toBe(200);     // 61 с > 60 с — занял
        expect((await post(TOK_A, { workerId: "dev-A", instance: I1, paused: true })).status).toBe(409);     // бывший хозяин теперь чужой
        expect((await c().pg`select instance from trial_workers where id = 'dev-A'`)[0]!.instance).toBe(I2);
      } finally { clean(); }
    });

    it("разные службы не мешают друг другу; окно настраивается TRIAL_WORKER_INSTANCE_SEC", async () => {
      try {
        named();
        process.env.TRIAL_WORKER_SINGLE = "1";
        process.env.TRIAL_WORKER_INSTANCE_SEC = "10";
        expect((await post(TOK_A, { workerId: "dev-A", instance: I1, paused: true })).status).toBe(200);
        expect((await post(TOK_B, { workerId: "dev-B", instance: I1, paused: true })).status).toBe(200);     // тот же номер у другой службы — не конфликт
        await age("dev-A", 11);
        expect((await post(TOK_A, { workerId: "dev-A", instance: I2, paused: true })).status).toBe(200);
      } finally { clean(); }
    });

    it("режим выключен — `instance` игнорируется, два запуска одного id не мешают (как раньше)", async () => {
      expect((await post(OLD!, { workerId: "dev-A", instance: I1, paused: true })).status).toBe(200);
      expect((await post(OLD!, { workerId: "dev-A", instance: I2, paused: true })).status).toBe(200);
    });
  });
}
