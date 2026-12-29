// Z177: «Скопировать ссылку покупателя» в «Заданиях» (хвост Б от a3): ссылка — та же, что `tourUrl` в API; показывается, только когда покупателю она уже открывает тур.
import { promises as fs, readFileSync } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { buyerLink, wrapLong } from "@/lib/lk/plans-view";
import { tourPageUrl } from "@/lib/http/origin";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

const done = { status: "done" as const, channel: "lk" as const, legacy: false, confirmed: false };

describe("buyerLink: когда ссылка покупателя работает", () => {
  it("вход по коду включён: кабинет и /try — ждёт подтверждения агента, после него — работает", () => {
    for (const channel of ["lk", "try"] as const) {
      expect(buyerLink({ ...done, channel }, true)).toBe("waits");
      expect(buyerLink({ ...done, channel, confirmed: true }, true)).toBe("ready");
    }
  });
  it("канал API, задание без канала и старое задание: тур открыт сразу, подтверждать некому", () => {
    expect(buyerLink({ ...done, channel: "api" }, true)).toBe("ready");
    expect(buyerLink({ ...done, channel: null }, true)).toBe("ready");
    expect(buyerLink({ ...done, legacy: true }, true)).toBe("ready");
  });
  it("вход по коду выключен: ворот нет — ссылка работает сразу", () => {
    expect(buyerLink(done, false)).toBe("ready");
  });
  it("не готовое задание (идёт, ошибка, срок вышел, снято) — ссылки нет, даже подтверждённой", () => {
    for (const status of ["queued", "running", "failed", "cancelled", "expired", "revoked"] as const) {
      expect(buyerLink({ ...done, status, confirmed: true, channel: "api" }, true)).toBe("none");
    }
  });
});

describe("ссылка — один вид на API и кабинет", () => {
  it("tourPageUrl: адрес/try/<id>/tour?quiz=1", () => {
    expect(tourPageUrl("https://rem-lab.online", "abc")).toBe("https://rem-lab.online/try/abc/tour?quiz=1");
  });
  it("API партнёра строит tourUrl тем же tourPageUrl (одно место)", () => {
    const src = readFileSync(path.join(process.cwd(), "app/api/partner/v1/plans/[id]/route.ts"), "utf8");
    expect(src).toContain("tourPageUrl(tourOrigin(req), j.id)");
    expect(src).not.toContain("/tour?quiz=1`");
  });
});

describe("«Задания»: кнопка на экране", () => {
  const src = readFileSync(path.join(process.cwd(), "components/lk/PlansView.tsx"), "utf8");
  it("ПК и телефон: «Скопировать ссылку покупателя», пока ссылка не работает — подсказка про «Подтвердить планировку»", () => {
    expect(src).toContain("Скопировать ссылку покупателя");
    expect(src.match(/p\.buyerUrl &&/g)?.length).toBeGreaterThanOrEqual(2);
    expect(src.match(/p\.buyerWaits &&/g)?.length).toBeGreaterThanOrEqual(2);
    expect(src).toContain("Подтвердить планировку");
  });
  it("ПК: строки таблицы кэшируются — «Скопировано» зависит от copiedId (d1, n24: на ПК надпись не менялась); кнопка в своей строке, не в ряду «Чертёж/Редактор»", () => {
    expect(src).toContain("dependencies={[copiedId,");
    expect(src).toMatch(/\{p\.buyerUrl && <Button size="sm"[^\n]*\n\s*\{\(p\.canVector \|\| a\.editor\) && \(/);
  });
  it("ПК: длинный слитный «Ваш номер» (try-1-<28 знаков>) и «Автор» переносятся по знакам и ограничены по ширине — столбец действий не обрезается (a6, n27)", () => {
    expect(src).toMatch(/max-w-\[11rem\][^`]*\$\{wrapLong\(p\.yourNumber\)\}`\}\s+data-testid="plan-your-number"/);
    expect(src).toMatch(/max-w-\[11rem\][^`]*\$\{wrapLong\(authorText\(p\)\)\}`\}>/);
    // только слитное слово длиннее 18 знаков переносится «по знакам»: обычные слова и телефон — нет (d1, n30-2)
    expect(wrapLong("try-1-iGMp2D8QKI10QGHXMjKLDO")).toBe("[overflow-wrap:anywhere]");
    expect(wrapLong("Агент1-Константинопольская-ДлинноеИмя")).toBe("[overflow-wrap:anywhere]");
    for (const s of ["Н24 try подтверждено", "Н26 переименовано админом", "79990002011", "", null, undefined]) expect(wrapLong(s)).toBe("");
    // таблица — только от 1440 px (на 1280 и 1024 столбец действий не помещался), ниже — карточки
    expect(src).toContain('hidden min-[1440px]:block');
    expect(src).toContain('min-[1440px]:hidden');
  });
  it("не зависит от прав на деньги и ключи: кнопка не завёрнута в rowActions", () => {
    expect(src).not.toMatch(/a\.\w+ && <Button[^>]*Скопировать ссылку покупателя/);
  });
});

describe("шапка /try: вошедший не видит «Войти в кабинет» (замечание d1, n20)", () => {
  const shell = readFileSync(path.join(process.cwd(), "components/trial/TryShell.tsx"), "utf8");
  const page = readFileSync(path.join(process.cwd(), "app/try/page.tsx"), "utf8");
  it("вошёл — «В кабинет» на «Задания» (вход привёл бы обратно на /try); не вошёл — «Войти в кабинет» на /lk/vhod, как было", () => {
    expect(shell).toMatch(/signedIn \? <Link[^>]*href="\/lk\/zadaniya" data-testid="trial-cabinet-in"/);
    expect(shell).toMatch(/!signedIn \? <Link[^>]*href="\/lk\/vhod" data-testid="trial-cabinet"/);
    expect(page).toContain("signedIn={actor !== null || stopped}");   // Z177-n44: агент остановленной компании тоже вошёл — «В кабинет» (кабинет ему открыт на чтение)
  });
  it("обе надписи на обоих языках", async () => {
    const { textOf } = await import("@/lib/trial/i18n");
    expect(textOf("ru").shell).toMatchObject({ cabinet: "Войти в кабинет", cabinetIn: "В кабинет" });
    expect(textOf("en").shell).toMatchObject({ cabinet: "Partner sign in", cabinetIn: "My cabinet" });
  });
});

const URL_DB = process.env.TEST_DATABASE_URL;
const P = "lkbl-";
type Lib = { plans: typeof import("@/lib/lk/plans"); route: typeof import("@/app/api/lk/plans/route"); lk: typeof import("@/lib/lk/session") };
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

async function make(): Promise<{ id: string; cookie: string }> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email) values (${id}, 'Ссылки', 'live', ${`${id}@lkbl-test.example`})`;
  await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${id}, 'paid', 10, 130)`;
  const [s] = await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${`${id}@lkbl-test.example`}, 'admin') returning id`;
  return { id, cookie: `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s!.id), Date.now())!}` };
}
async function job(partner: string, o: { channel: string | null; legacy?: boolean; confirm?: boolean; status?: string }): Promise<string> {
  const id = `${P}${Math.random().toString(36).slice(2, 12)}${String(++n).padStart(5, "0")}`.slice(0, 22).padEnd(22, "x");
  await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, source_channel, legacy, created_at, result_expires_at, expires_at)
    values (${id}, ${o.status ?? "done"}, 'image/png', 10, ${partner}, ${o.channel}, ${o.legacy === true}, now(), now() + interval '300 days', now() + interval '300 days')`;
  if (o.confirm) {
    await pg`insert into trial_rebuilds (id, job_id, request_id, kind, rooms, base_version, status, progress)
      values (${`${id}-rb`.slice(0, 30)}, ${id}, ${`req-${id}`.slice(0, 30)}, 'edit', '["*"]'::jsonb, 1, 'done', '{"confirm": true}'::jsonb)`;
  }
  return id;
}
const list = async (cookie: string, host = "https://stend.test") => {
  process.env.TOUR_PUBLIC_BASE_URL = host;
  const r = await L.route.GET(new Request("https://stend.test/api/lk/plans", { headers: { cookie } }));
  expect(r.status).toBe(200);
  return ((await r.json()) as { items: Array<{ id: string; buyerUrl: string | null; buyerWaits: boolean }> }).items;
};

describe.skipIf(!URL_DB)("ссылка покупателя в списке «Заданий» (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL_DB!);
    process.env.DATABASE_URL = URL_DB;
    process.env.TRIAL_OWN_KEY = "o".repeat(40);
    process.env.PARTNER_API = "1";
    process.env.TRY_LOGIN = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL_DB!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = { plans: await import("@/lib/lk/plans"), route: await import("@/app/api/lk/plans/route"), lk: await import("@/lib/lk/session") };
  }, TRIAL_DB_LOCK_WAIT_MS);
  const clean = async () => {
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from trial_jobs where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    delete process.env.TOUR_PUBLIC_BASE_URL;
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("кабинет без подтверждения — ссылки нет, «ждёт»; после подтверждения — ссылка стенда; API-задание — ссылка сразу", async () => {
    const a = await make();
    const wait = await job(a.id, { channel: "lk" });
    const ok = await job(a.id, { channel: "try", confirm: true });
    const api = await job(a.id, { channel: "api" });
    const items = await list(a.cookie);
    const by = (id: string) => items.find((i) => i.id === id)!;
    expect(by(wait)).toMatchObject({ buyerUrl: null, buyerWaits: true });
    expect(by(ok)).toMatchObject({ buyerUrl: `https://stend.test/try/${ok}/tour?quiz=1`, buyerWaits: false });
    expect(by(api)).toMatchObject({ buyerUrl: `https://stend.test/try/${api}/tour?quiz=1`, buyerWaits: false });
  });

  it("задание в работе — ни ссылки, ни подсказки; старое (legacy) — ссылка сразу", async () => {
    const a = await make();
    const run = await job(a.id, { channel: "lk", status: "running" });
    const old = await job(a.id, { channel: "lk", legacy: true });
    const items = await list(a.cookie);
    expect(items.find((i) => i.id === run)).toMatchObject({ buyerUrl: null, buyerWaits: false });
    expect(items.find((i) => i.id === old)).toMatchObject({ buyerWaits: false, buyerUrl: expect.stringContaining(`/try/${old}/tour`) });
  });

  it("ссылка идёт на адрес стенда, не на боевой (TOUR_PUBLIC_BASE_URL)", async () => {
    const a = await make();
    const api = await job(a.id, { channel: "api" });
    const items = await list(a.cookie, "https://staging.example");
    expect(items.find((i) => i.id === api)!.buyerUrl).toBe(`https://staging.example/try/${api}/tour?quiz=1`);
    expect(JSON.stringify(items)).not.toContain("rem-lab.online");
  });
});
