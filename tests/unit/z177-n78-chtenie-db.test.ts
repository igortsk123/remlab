import { promises as fs } from "node:fs";
import path from "node:path";
import { inflateRawSync } from "node:zlib";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z177-n78/n82/n83 (владелец TG 688/695/697): «Админ → Загрузки» — колонка «Наш канал»: Подписка · учётка … / API · сумма / Запись / Кэш / не записано. ТОЛЬКО владельцу. На настоящем Postgres.
// Источник — trial_jobs.read_source (Z195-Э2), сумма и «ушло на API из-за нехватки подписки» — из read_calls, имя нашей подписки — read_calls.acc (миграция 103).
const URL = process.env.TEST_DATABASE_URL;
const P = "n78-";

type Lib = { uploads: typeof import("@/lib/admin/uploads"); view: typeof import("@/lib/admin/uploads-view") };
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

async function job(id: string, readSource: string | null, ago = "1 minute") {
  await pg`insert into trial_jobs (id, status, input_mime, input_bytes, created_at, read_source) values (${P + id}, 'done', 'image/png', 10, now() - ${ago}::interval, ${readSource})`;
}
async function call(jobId: string, id: string, o: { path?: string; state?: string; usd?: number | null; transition?: boolean; acc?: string } = {}) {
  await pg`insert into read_calls (id, job_id, path, state, usd, transition, opened_at, acc) values (${P + id}, ${P + jobId}, ${o.path ?? "api"}, ${o.state ?? "settled"}, ${o.usd ?? null}, ${o.transition ?? false}, now(), ${o.acc ?? null})`;
}
const list = async (read = "all", owner = true) => {
  const r = await L.uploads.listUploads({ ...L.view.DEFAULT_QUERY, period: "all", q: P, read } as never, { owner });
  return new Map(r.items.map((i) => [i.id.slice(P.length), i]));
};
const xlsxText = (xlsx: Buffer): string => {
  let text = "";
  for (let i = 0; i + 30 < xlsx.length; i++) {
    if (xlsx.readUInt32LE(i) !== 0x04034b50) continue;
    const method = xlsx.readUInt16LE(i + 8), csz = xlsx.readUInt32LE(i + 18), nl = xlsx.readUInt16LE(i + 26), el = xlsx.readUInt16LE(i + 28);
    const start = i + 30 + nl + el;
    if (method === 8 && csz > 0) text += inflateRawSync(xlsx.subarray(start, start + csz)).toString("utf8");
  }
  return text;
};

describe.skipIf(!URL)("Z177-n78/n82/n83: «Загрузки» — колонка «Наш канал», только владельцу (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = { uploads: await import("@/lib/admin/uploads"), view: await import("@/lib/admin/uploads-view") };
  }, TRIAL_DB_LOCK_WAIT_MS);
  const clean = async () => { await pg`delete from trial_jobs where id like ${P + "%"}`; };
  beforeEach(clean);
  afterAll(async () => { if (dbLock) await clean(); await pg?.end(); await dbLock?.release(); });

  it("подписка с именем учётки, денег нет; API — сумма из read_calls; запись, кэш; старое без источника — «не записано»", async () => {
    await job("sub", "subscription", "1 minute");
    await call("sub", "c1", { path: "subscription", usd: null, acc: "alg" });
    await job("api", "api", "2 minutes");
    await call("api", "c2", { path: "api", usd: 0.07, transition: true });
    await call("api", "c3", { path: "api", usd: 0.05 });
    await call("api", "c4", { path: "api", state: "void", usd: 9 });                  // запроса не было — в сумму не входит
    await job("rec", "record", "3 minutes");
    await job("cac", "cache", "4 minutes");
    await job("old", null, "5 minutes");
    const by = await list();
    expect(by.get("sub")).toMatchObject({ readSource: "subscription", readLabel: "Подписка · учётка alg", readUsd: null });
    expect(by.get("api")).toMatchObject({ readSource: "api", readLabel: "API · 0,12 долл.", readUsd: 0.12 });
    expect(by.get("api")!.readHint).toContain("Подписки не хватило");                 // был переход из-за нехватки подписки
    expect(by.get("rec")).toMatchObject({ readSource: "record", readLabel: "Запись" });
    expect(by.get("cac")).toMatchObject({ readSource: "cache", readLabel: "Кэш" });
    expect(by.get("old")).toMatchObject({ readSource: null, readLabel: "не записано" });   // честно: ничего не придумываем
    expect(by.get("sub")).not.toHaveProperty("readTag");                               // тег Э2 слит в колонку
  });

  it("дом не отвечал (api_home_down) — API с подсказкой; api без записанной суммы — без суммы, не «0,00»", async () => {
    await job("hd", "api_home_down");
    await call("hd", "c1", { usd: 0.2 });
    await job("nz", "api");
    await call("nz", "c2", { usd: null, state: "sent" });
    const by = await list();
    expect(by.get("hd")).toMatchObject({ readLabel: "API · 0,20 долл." });
    expect(by.get("hd")!.readHint).toContain("Дом не отвечал");
    expect(by.get("nz")!.readLabel).toBe("API");
  });

  it("источник не записан, но вызовы в учёте есть — показываем по вызовам; подписка с платным кусочком — «Подписка · учётка … + API»", async () => {
    await job("d1", null);
    await call("d1", "c1", { path: "subscription", acc: "pak" });
    await job("d2", null);
    await call("d2", "c2", { usd: 0.3 });
    await job("mx", "subscription");
    await call("mx", "c3", { path: "subscription", acc: "com" });
    await call("mx", "c5", { path: "subscription", acc: "alg" });
    await call("mx", "c4", { usd: 0.1, transition: true });
    const by = await list();
    expect(by.get("d1")!.readLabel).toBe("Подписка · учётка pak");
    expect(by.get("d2")!.readLabel).toBe("API · 0,30 долл.");
    expect(by.get("mx")!.readLabel).toBe("Подписка · учётка alg, com + API · 0,10 долл.");
  });

  it("фильтр «Наш канал»: подписка / API / запись (запись и кэш вместе); счётчик страниц по фильтру", async () => {
    await job("s", "subscription");
    await job("a", "api");
    await job("h", "api_home_down");
    await job("r", "record");
    await job("c", "cache");
    await job("o", null);
    const ids = async (read: string) => [...(await list(read)).keys()].sort();
    expect(await ids("all")).toEqual(["a", "c", "h", "o", "r", "s"]);
    expect(await ids("subscription")).toEqual(["s"]);
    expect(await ids("api")).toEqual(["a", "h"]);
    expect(await ids("record")).toEqual(["c", "r"]);
    const r = await L.uploads.listUploads({ ...L.view.DEFAULT_QUERY, q: P, read: "api" } as never, { owner: true });
    expect(r.total).toBe(2);
  });

  it("выгрузка в Excel: у владельца столбец «Наш канал» с теми же подписями; у сотрудника столбца и сумм нет", async () => {
    await job("s", "subscription");
    await job("a", "api");
    await call("a", "c1", { usd: 0.4 });
    const { xlsx, count } = await L.uploads.exportUploads({ ...L.view.DEFAULT_QUERY, q: P } as never, "test", { owner: true });
    expect(count).toBe(2);
    const text = xlsxText(xlsx);
    expect(text).toContain("Наш канал");
    expect(text).toContain("Подписка");
    expect(text).toContain("API · 0,40 долл.");
    const staff = xlsxText((await L.uploads.exportUploads({ ...L.view.DEFAULT_QUERY, q: P } as never, "test", { owner: false })).xlsx);
    expect(staff).not.toContain("Наш канал");
    expect(staff).not.toContain("0,40");
  });

  it("сотрудник (не владелец): в ответе нет read_source / acc / usd, фильтр «Наш канал» не действует; владелец — всё есть", async () => {
    await job("s", "subscription");
    await call("s", "c1", { path: "subscription", acc: "alg" });
    await job("a", "api");
    await call("a", "c2", { usd: 0.4 });
    const staff = await L.uploads.listUploads({ ...L.view.DEFAULT_QUERY, q: P, read: "api" } as never, { owner: false });
    expect(staff.owner).toBe(false);
    expect(staff.items.map((i) => i.id.slice(P.length)).sort()).toEqual(["a", "s"]);       // фильтр по нашему каналу сотруднику не действует
    const body = JSON.stringify(staff);
    for (const k of ["readSource", "readLabel", "readHint", "readKind", "readUsd", "read_source", "alg", "0.4", "usd"]) expect(body).not.toContain(k);
    const own = await L.uploads.listUploads({ ...L.view.DEFAULT_QUERY, q: P, read: "api" } as never, { owner: true });
    expect(own.owner).toBe(true);
    expect(own.items.map((i) => i.id.slice(P.length))).toEqual(["a"]);
    expect(JSON.stringify(own)).toContain("readSource");
    expect(JSON.stringify(own)).toContain("0.4");
  });

  it("по входу: владелец (ADMIN_OWNER_PHONES) получает поля; другой сотрудник и вход без телефона — нет; одинаковая маска у двух администраторов или нет переменной — никто", async () => {
    await job("s", "subscription");
    await call("s", "c1", { path: "subscription", acc: "alg" });
    const save = { k: process.env.TRIAL_OWN_KEY, a: process.env.ADMIN_PHONES, o: process.env.ADMIN_OWNER_PHONES };
    try {
      process.env.TRIAL_OWN_KEY = "k".repeat(40);
      process.env.ADMIN_PHONES = "+7 900 111-22-33, +7 900 111-22-44";
      process.env.ADMIN_OWNER_PHONES = "+7 900 111-22-33";
      const route = await import("@/app/api/admin/uploads/route");
      const { ADMIN_COOKIE, signAdminToken } = await import("@/lib/admin/session");
      const ask = async (phone?: string) => {
        const tok = signAdminToken(Date.now(), process.env, phone)!;
        const res = await route.GET(new Request(`https://x.test/api/admin/uploads?q=${P}`, { headers: { cookie: `${ADMIN_COOKIE}=${tok}` } }));
        expect(res.status).toBe(200);
        return res.text();
      };
      const o = await ask("79001112233");
      expect(o).toContain("readLabel");
      expect(o).toContain("Подписка · учётка alg");
      for (const t of [await ask("79001112244"), await ask()]) {                      // другой сотрудник; cookie без телефона
        expect(t).not.toContain("readLabel");
        expect(t).not.toContain("alg");
        expect(t).toContain('"owner":false');
      }
      process.env.ADMIN_PHONES = "+7 900 111-22-33, +7 900 555-22-33";                // у двух администраторов одна маска «+7 900 ***-**-33»
      expect(await ask("79001112233")).not.toContain("readLabel");
      process.env.ADMIN_PHONES = "+7 900 111-22-33";
      delete process.env.ADMIN_OWNER_PHONES;                                          // переменной нет — владельца нет
      expect(await ask("79001112233")).not.toContain("readLabel");
    } finally {
      for (const [n, v] of [["TRIAL_OWN_KEY", save.k], ["ADMIN_PHONES", save.a], ["ADMIN_OWNER_PHONES", save.o]] as const) { if (v === undefined) delete process.env[n]; else process.env[n] = v; }
    }
  });

  it("партнёру в кабинете (список «Задания») поля чтения не отдаются никогда", async () => {
    await pg`insert into partners (id, name, mode) values (${P + "p"}, 'n78 партнёр', 'live') on conflict (id) do nothing`;
    await job("s", "api");
    await call("s", "c1", { usd: 0.4, acc: "alg" });
    await pg`update trial_jobs set partner_id = ${P + "p"} where id = ${P + "s"}`;
    try {
      const plans = await import("@/lib/lk/plans");
      const r = await plans.listPlans(P + "p", { filter: "all", q: "", page: 1 } as never);
      expect(r.items.length).toBe(1);
      const body = JSON.stringify(r);
      for (const k of ["read_source", "readSource", "readLabel", "usd", "acc", "alg", "0.4"]) expect(body).not.toContain(k);
    } finally {
      await pg`update trial_jobs set partner_id = null where id = ${P + "s"}`;
      await pg`delete from partners where id = ${P + "p"}`;
    }
  });
});
