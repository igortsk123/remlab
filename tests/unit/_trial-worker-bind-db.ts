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

    // Astra v3.6 § 2 («живой воркер теряет исключительность при долгом задании», worker.py:640–649): при pool_max=1 воркер обрабатывает задание
    // синхронно и НЕ опрашивает — молчит дольше окна, но heartbeat продлевает аренду. Второй запуск не должен занять id, пока аренда жива.
    describe("долгое задание: молчание воркера — не повод занять его id", () => {
      const lease = (id: string, sec: number) => c().pg`update trial_jobs set lease_until = now() + make_interval(secs => ${sec}) where id = ${id}`;

      it("первый ведёт задание и молчит > 60 с, аренда продлевается — второй запуск 409 и ничего не уносит; аренда кончилась — id свободен", async () => {
        try {
          named();
          process.env.TRIAL_WORKER_SINGLE = "1";
          const { id } = await c().seed();
          const other = await c().seed();                                                                      // второе задание ждёт в очереди
          const first = await post(TOK_A, { workerId: "dev-A", instance: I1 });
          expect(((await first.json()) as { job: { id: string } | null }).job?.id).toBe(id);                  // первый взял задание и ушёл в обработку (опроса нет)
          await age("dev-A", 120);                                                                             // давно молчит: окно 60 с вышло
          await lease(id, 50);                                                                                 // но heartbeat продлевает аренду
          const second = await post(TOK_A, { workerId: "dev-A", instance: I2 });
          expect(second.status).toBe(409);
          expect(((await second.json()) as { error: string }).error).toBe("worker_instance_conflict");
          expect((await jobs(other.id))[0]!.status).toBe("queued");                                            // второй чужого задания не взял
          expect((await c().pg`select instance from trial_workers where id = 'dev-A'`)[0]!.instance).toBe(I1); // строка осталась за первым
          expect((await post(TOK_A, { workerId: "dev-A", instance: I1, paused: true })).status).toBe(200);     // первый, вернувшись к опросу, свой
          await age("dev-A", 120);
          await lease(id, -2);                                                                                 // первый умер: аренда истекла
          expect((await post(TOK_A, { workerId: "dev-A", instance: I2, paused: true })).status).toBe(200);     // теперь id свободен
          expect((await post(TOK_A, { workerId: "dev-A", instance: I1, paused: true })).status).toBe(409);     // бывший хозяин — чужой
        } finally { clean(); }
      });

      it("задание закончено (аренда снята) и воркер молчит дольше окна — id свободен, держать нечем", async () => {
        try {
          named();
          process.env.TRIAL_WORKER_SINGLE = "1";
          const { id } = await c().seed();
          expect((await post(TOK_A, { workerId: "dev-A", instance: I1 })).status).toBe(200);
          await c().pg`update trial_jobs set status = 'done', lease_until = null where id = ${id}`;
          await age("dev-A", 120);
          expect((await post(TOK_A, { workerId: "dev-A", instance: I2, paused: true })).status).toBe(200);
        } finally { clean(); }
      });

      it("аренда пересборки держит id так же, как аренда задания; чужое id аренда не держит", async () => {
        try {
          named();
          process.env.TRIAL_WORKER_SINGLE = "1";
          const { id } = await c().seed();
          expect((await post(TOK_A, { workerId: "dev-A", instance: I1, paused: true })).status).toBe(200);
          expect((await post(TOK_B, { workerId: "dev-B", instance: I1, paused: true })).status).toBe(200);
          await c().pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, status, attempt, lease_token, lease_until, worker_id)
            values (${"r".repeat(22)}, ${id}, 'req-0000001', '["*"]'::jsonb, 1, 'running', 1, ${"t".repeat(24)}, now() + interval '50 seconds', 'dev-A')`;
          await age("dev-A", 120);
          await age("dev-B", 120);
          expect((await post(TOK_A, { workerId: "dev-A", instance: I2, paused: true })).status).toBe(409);     // у dev-A пересборка идёт
          expect((await post(TOK_B, { workerId: "dev-B", instance: I2, paused: true })).status).toBe(200);     // у dev-B — нет
        } finally { clean(); }
      });
    });
  });

  // Z101 (Astra v3.6 § 2, автофото): съёмщик — отдельная служба: постоянный id, свой секрет (TRIAL_PHOTO_TOKENS), SINGLE и на photos/claim.
  describe("автофото: свой токен, постоянный id, один живой запуск (Z101)", () => {
    const TOK_P = "p".repeat(40);
    const PK = ["TRIAL_PHOTO_TOKENS"] as const;
    const photoEnv = () => { named(); process.env.TRIAL_PHOTO_TOKENS = `dev-host-photos=${workerTokenHash(TOK_P)}`; };
    const cleanP = () => { clean(); for (const k of PK) delete process.env[k]; };
    const I1 = "photoinst-0000001", I2 = "photoinst-0000002";
    const photos = async (route: "claim", token: string, body: Record<string, unknown>): Promise<Response> => {
      const m = await import("@/app/api/trial/worker/photos/claim/route");
      return m.POST(new Request(`http://app/api/trial/worker/photos/${route}`, { method: "POST",
        headers: { authorization: `Bearer ${token}`, "content-type": "application/json" }, body: JSON.stringify(body) }));
    };
    const held = async (jobId: string, worker: string, leaseSec: number, status = "leased") => {
      const id = `b${Math.random().toString(36).slice(2, 12)}`;
      await c().pg`insert into trial_photo_batches (id, job_id, rebuild_id, bundle_version, status, attempt, lease_token, lease_until, worker_id)
        select ${id}, id, ${`rb-${id}`}, bundle_version, ${status}, 1, ${"t".repeat(24)}, now() + make_interval(secs => ${leaseSec}), ${worker}
        from trial_jobs where id = ${jobId}`;
      return id;
    };

    it("токен съёмщика: ручки photos/* — только он (токен воркера → 401), ручки воркера заданий он не открывает (401), тур открывают оба", async () => {
      try {
        photoEnv();
        const { id } = await c().seed();
        expect((await photos("claim", TOK_P, { workerId: "dev-host-photos" })).status).toBe(200);
        expect((await photos("claim", TOK_A, { workerId: "dev-A" })).status).toBe(401);            // токен воркера заданий на photos/* больше не годится
        expect((await photos("claim", OLD, { workerId: "dev-A" })).status).toBe(401);              // общий — тем более
        expect((await post(TOK_P, { workerId: "dev-host-photos" })).status).toBe(401);             // токен съёмщика — не воркер заданий
        expect((await jobs(id))[0]!.status).toBe("queued");
        const { requestGate } = await import("@/lib/trial/buyer-gate");
        const gate = (t: string) => requestGate(new Request("http://app/try/x/tour", { headers: { authorization: `Bearer ${t}` } })).creds.worker;
        expect([gate(TOK_P), gate(TOK_A), gate("x".repeat(40))]).toEqual([true, true, false]);       // тур открывают оба токена, чужой — нет
      } finally { cleanP(); }
    });

    it("id съёмщика привязан к токену: с чужим id — 403 (и с PID-id, как раньше ставил съёмщик), с постоянным — 200", async () => {
      try {
        photoEnv();
        const pidId = await photos("claim", TOK_P, { workerId: "dev-host-12345" });
        expect(pidId.status).toBe(403);
        expect(((await pidId.json()) as { error: string }).error).toBe("worker_id_mismatch");
        expect((await photos("claim", TOK_P, { workerId: "dev-host-photos" })).status).toBe(200);
      } finally { cleanP(); }
    });

    it("TRIAL_PHOTO_TOKENS не задан — как раньше: photos/* открывает токен воркера, id любой", async () => {
      expect((await photos("claim", OLD, { workerId: "dev-host-777" })).status).toBe(200);
    });

    it("TRIAL_WORKER_SINGLE=1: без номера запуска — 403; пока id держит живую партию — второй запуск 409; аренда кончилась — 200", async () => {
      try {
        photoEnv();
        process.env.TRIAL_WORKER_SINGLE = "1";
        const { id } = await c().seed();
        const noInst = await photos("claim", TOK_P, { workerId: "dev-host-photos" });
        expect(noInst.status).toBe(403);
        expect(((await noInst.json()) as { error: string }).error).toBe("worker_instance_required");
        expect((await photos("claim", TOK_P, { workerId: "dev-host-photos", instance: I1 })).status).toBe(200);   // партий нет — null
        const b = await held(id, "dev-host-photos", 600);                                                        // первый запуск взял партию
        const second = await photos("claim", TOK_P, { workerId: "dev-host-photos", instance: I2 });
        expect(second.status).toBe(409);
        expect(((await second.json()) as { error: string }).error).toBe("worker_instance_conflict");
        await c().pg`update trial_photo_batches set lease_until = now() - interval '2 seconds' where id = ${b}`;     // первый умер, аренда истекла
        expect((await photos("claim", TOK_P, { workerId: "dev-host-photos", instance: I2 })).status).toBe(200);
      } finally { cleanP(); }
    });

    it("claimAutoBatch(…, single): живая партия id не даёт взять вторую даже внутри запроса (гонка двух заявок); без single — берёт", async () => {
      const a = await import("@/lib/trial/auto-photos-lease");
      const j1 = await c().seed(), j2 = await c().seed();
      await c().pg`update trial_jobs set status = 'done', lease_until = null where id in (${j1.id}, ${j2.id})`;
      await held(j1.id, "dev-w", 600);
      await held(j2.id, "dev-other", 600, "queued");                                                            // готовая к выдаче партия другого тура
      await c().pg`update trial_photo_batches set worker_id = null, lease_token = null, lease_until = null where status = 'queued'`;
      expect(await a.autoBatchHeld("dev-w")).toBe(true);
      expect(await a.autoBatchHeld("dev-nobody")).toBe(false);
      expect(await a.claimAutoBatch("dev-w", true)).toBeNull();                                                  // single: занят
      expect((await a.claimAutoBatch("dev-w", false))?.jobId).toBe(j2.id);                                       // прежнее поведение — берёт
    });

    // Z101-Г (Astra v3.7, блокер 2): НАСТОЯЩАЯ параллельность — две заявки разом из пула соединений, две свободные партии разных туров.
    // Без сериализации по workerId обе видят «живой аренды нет» и берут разные строки (skip locked): красный на b760828ca.
    const twoFree = async () => {
      const j1 = await c().seed(), j2 = await c().seed();
      await c().pg`update trial_jobs set status = 'done', lease_until = null where id in (${j1.id}, ${j2.id})`;
      const b1 = await held(j1.id, "x", 600, "queued"), b2 = await held(j2.id, "x", 600, "queued");
      const reset = () => c().pg`update trial_photo_batches set status = 'queued', worker_id = null, lease_token = null, lease_until = null,
        instance = null, attempt = 1, next_run_at = now() - interval '1 second' where id in (${b1}, ${b2})`;
      await reset();
      return { reset, ids: [b1, b2] };
    };
    const leasedBy = async (w: string) => (await c().pg`select id from trial_photo_batches where worker_id = ${w} and status = 'leased'`).length;

    it("две ОДНОВРЕМЕННЫЕ заявки одного id при двух свободных партиях — выдана ровно одна (40 кругов)", async () => {
      const a = await import("@/lib/trial/auto-photos-lease");
      const { reset } = await twoFree();
      for (let round = 0; round < 40; round++) {
        await reset();
        const got = await Promise.all([a.claimAutoBatch("dev-race", true, `inst-${round}-a`), a.claimAutoBatch("dev-race", true, `inst-${round}-b`)]);
        expect(got.filter(Boolean), `круг ${round}`).toHaveLength(1);
        expect(await leasedBy("dev-race")).toBe(1);
      }
    });

    it("разные id берут свои партии параллельно (замок — по id, не общий); без single — прежнее поведение, обе заявки берут", async () => {
      const a = await import("@/lib/trial/auto-photos-lease");
      const { reset } = await twoFree();
      await reset();
      const two = await Promise.all([a.claimAutoBatch("dev-p1", true, "i-p1"), a.claimAutoBatch("dev-p2", true, "i-p2")]);
      expect(two.filter(Boolean)).toHaveLength(2);
      await reset();
      const legacy = await Promise.all([a.claimAutoBatch("dev-legacy"), a.claimAutoBatch("dev-legacy")]);
      expect(legacy.filter(Boolean)).toHaveLength(2);
    });

    it("ручка photos/claim: два одновременных запуска одного id — один 200 с партией, другой 409; номер запуска записан и сравнивается", async () => {
      try {
        photoEnv();
        process.env.TRIAL_WORKER_SINGLE = "1";
        const { reset } = await twoFree();
        for (let round = 0; round < 15; round++) {
          await reset();
          const rs = await Promise.all([photos("claim", TOK_P, { workerId: "dev-host-photos", instance: I1 }),
            photos("claim", TOK_P, { workerId: "dev-host-photos", instance: I2 })]);
          const codes = rs.map((r) => r.status).sort();
          expect(codes, `круг ${round}`).toEqual([200, 409]);
          const win = rs.find((r) => r.status === 200)!, lose = rs.find((r) => r.status === 409)!;
          expect(((await win.json()) as { batch: unknown }).batch).not.toBeNull();
          expect(((await lose.json()) as { error: string }).error).toBe("worker_instance_conflict");
          const [row] = await c().pg`select instance from trial_photo_batches where worker_id = 'dev-host-photos' and status = 'leased'`;
          expect([I1, I2]).toContain(row!.instance);                                                              // записан тот, кто выиграл
        }
        // тот же запуск, не сдавший партию, второй не получит — отдельный код; чужой запуск — conflict
        const [row] = await c().pg`select instance from trial_photo_batches where worker_id = 'dev-host-photos' and status = 'leased'`;
        const mine = row!.instance as string, other = mine === I1 ? I2 : I1;
        const again = await photos("claim", TOK_P, { workerId: "dev-host-photos", instance: mine });
        expect(again.status).toBe(409);
        expect(((await again.json()) as { error: string }).error).toBe("worker_batch_held");
        expect(((await (await photos("claim", TOK_P, { workerId: "dev-host-photos", instance: other })).json()) as { error: string }).error).toBe("worker_instance_conflict");
      } finally { cleanP(); }
    });
  });
}
