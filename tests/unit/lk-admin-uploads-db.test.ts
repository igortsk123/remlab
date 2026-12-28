import { promises as fs } from "node:fs";
import path from "node:path";
import { inflateRawSync } from "node:zlib";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// «Админ → Все загрузки» на НАСТОЯЩЕЙ Postgres (T-20261223-lk-dizajn, кадр 5): ручки видны только владельцу, список новые первыми, активация по подтверждению
// агента, фильтры, поиск по номеру, страницы по 20, счётчики, выгрузка с записью в журнал; ключей и текста объявления в ответе нет.
// Гоняется только при TEST_DATABASE_URL (CI — job с сервисом postgres), иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const KEY = "o".repeat(40);
const P = "lkup-";

type Lib = {
  list: typeof import("@/app/api/admin/uploads/route");
  exp: typeof import("@/app/api/admin/uploads/export/route");
  mark: typeof import("@/app/api/admin/uploads/[id]/test/route");
  card: typeof import("@/app/api/admin/uploads/[id]/route");
  session: typeof import("@/lib/admin/session");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

const owner = () => `${L.session.ADMIN_COOKIE}=${L.session.signAdminToken(Date.now())!}`;
const get = (qs = "", cookie: string | null = owner()) => L.list.GET(new Request(`https://x.test/api/admin/uploads?${qs}`, { headers: cookie ? { cookie } : {} }));
const body = async (qs = "") => (await get(qs)).json() as Promise<{ items: { id: string; short: string; partnerName: string | null; status: string; activation: string; activatedAt: string | null; createdAt: string }[]; total: number; page: number; pages: number; stats: Record<string, number>; partners: { id: string; name: string }[]; access: boolean }>;
const csv = (qs = "") => L.exp.GET(new Request(`https://x.test/api/admin/uploads/export?${qs}`, { headers: { cookie: owner() } }));

type J = { status?: string; partner?: string | null; key?: boolean; confirmed?: boolean; ago?: string; listing?: string; ref?: string | null; isTest?: boolean; channel?: string | null; staff?: number | null; keyId?: string | null };
async function job(id: string, o: J = {}) {
  await pg`insert into trial_jobs (id, status, partner_id, edit_key_hash, input_mime, input_bytes, listing_text, created_at, partner_ref, is_test, source_channel, created_by_staff_id, api_key_id)
    values (${P + id}, ${o.status ?? "done"}, ${o.partner ?? null}, ${o.key === false ? null : "h".repeat(64)}, 'image/png', 10, ${o.listing ?? null}, now() - ${o.ago ?? "1 second"}::interval, ${o.ref ?? null}, ${o.isTest ?? false}, ${o.channel ?? null}, ${o.staff ?? null}, ${o.keyId ?? null})`;
  if (o.confirmed) {
    await pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, status, kind, progress, created_at)
      values (${P + id + "-r"}, ${P + id}, ${"req-" + id + "-12345"}, '["*"]'::jsonb, 1, 'done', 'edit', '{"confirm": true}'::jsonb, now() - ${o.ago ?? "1 second"}::interval + interval '2 minutes')`;
  }
}

describe.skipIf(!URL)("админка: все загрузки (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = KEY;
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) {
        await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
      }
    });
    L = {
      list: await import("@/app/api/admin/uploads/route"),
      exp: await import("@/app/api/admin/uploads/export/route"),
      mark: await import("@/app/api/admin/uploads/[id]/test/route"),
      card: await import("@/app/api/admin/uploads/[id]/route"),
      session: await import("@/lib/admin/session"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from trial_access_log where job_id like ${P + "%"}`;
    await pg`delete from trial_rebuilds where job_id like ${P + "%"}`;
    await pg`delete from trial_jobs where id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
    await pg`delete from admin_audit_log where action = 'uploads.export'`;
  };
  const partner = async (id: string, name: string) => {
    await pg`insert into partners (id, name, mode) values (${P + id}, ${name}, 'live')`;
    return P + id;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("без входа владельца обе ручки отвечают 404, с чужой cookie — тоже", async () => {
    expect((await get("", null)).status).toBe(404);
    expect((await get("", "lk_admin=1800000000000." + "0".repeat(64))).status).toBe(404);
    expect((await L.exp.GET(new Request("https://x.test/api/admin/uploads/export"))).status).toBe(404);
    expect((await get()).status).toBe(200);
  });

  it("новые первыми; партнёр по названию, свободная проба без партнёра; активация — по подтверждению агента", async () => {
    const pa = await partner("a", "Сайт «Квартиры 24»");
    await job("old", { partner: pa, ago: "3 hours", key: true, confirmed: true });
    await job("mid", { partner: pa, ago: "2 hours", key: true });
    await job("new", { partner: null, ago: "1 hour", key: false });
    const d = (await body(`partner=${pa}`)).items.map((i) => i.activation);
    expect(d).toEqual(["no", "yes"]);
    const all = await body("q=lkup-");
    expect(all.items.map((i) => i.id)).toEqual([P + "new", P + "mid", P + "old"]);
    expect(all.items.map((i) => i.partnerName)).toEqual([null, "Сайт «Квартиры 24»", "Сайт «Квартиры 24»"]);
    expect(all.items.map((i) => i.activation)).toEqual(["open", "no", "yes"]);
    const yes = all.items.find((i) => i.activation === "yes")!;
    expect(yes.activatedAt).toBeTruthy();
    expect(new Date(yes.activatedAt!).getTime() - new Date(yes.createdAt).getTime()).toBeGreaterThan(60_000);
    expect(all.items.find((i) => i.activation === "no")!.activatedAt).toBeNull();
  });

  it("в ответе нет ключа агента, текста объявления и полного номера в подписях", async () => {
    await job("secret", { listing: "Продаётся квартира, КВ-48213, звоните", confirmed: true });
    const raw = await (await get("q=lkup-secret")).text();
    expect(raw).not.toContain("hhhhhhhh");
    expect(raw).not.toContain("КВ-48213");
    expect(raw).not.toContain("edit_key");
    expect(raw).not.toContain("listing");
    expect((await body("q=lkup-secret")).items[0]!.short).toBe("lkup-s");
  });

  it("фильтры: статус, партнёр, активация, период, поиск по началу номера", async () => {
    const pa = await partner("a", "Партнёр A");
    await job("1", { partner: pa, status: "failed", ago: "1 second" });
    await job("2", { partner: pa, status: "done", ago: "2 days", confirmed: true });
    await job("3", { partner: null, status: "queued", ago: "40 days" });
    await job("4", { partner: null, status: "done", ago: "1 second", key: false });
    const ids = async (qs: string) => (await body(`q=lkup-&${qs}`)).items.map((i) => i.id.slice(P.length)).sort();
    expect(await ids("")).toEqual(["1", "2", "3", "4"]);                  // по умолчанию — всё время: админ видит ВСЁ (Z144, TG 6004)
    expect(await ids("period=all")).toEqual(["1", "2", "3", "4"]);
    expect(await ids("period=30d")).toEqual(["1", "2", "4"]);
    expect(await ids("period=7d")).toEqual(["1", "2", "4"]);
    expect(await ids("period=today")).toEqual(["1", "4"]);
    expect(await ids("status=failed")).toEqual(["1"]);
    expect(await ids(`partner=${pa}`)).toEqual(["1", "2"]);
    expect(await ids("partner=none")).toEqual(["3", "4"]);
    expect(await ids("act=yes")).toEqual(["2"]);
    expect(await ids("act=no")).toEqual(["1", "3"]);                    // без ключа («открыта») ни в «активированы», ни в «не активированы»
    expect(await ids("status=nonsense")).toEqual(["1", "2", "3", "4"]);   // чужое значение = «все»
    expect((await body("q=lkup-3&period=all")).items).toHaveLength(1);
    expect((await body("q=nothing-like-this")).items).toHaveLength(0);
    expect((await body("q=%25&period=all")).items).toHaveLength(0);  // «%» в поиске — просто символ, не маска
  });

  it("страницы по 20: 45 загрузок → 3 страницы, на последней 5; страница за краем — последняя", async () => {
    const pa = await partner("a", "Много");
    for (let i = 0; i < 45; i++) await job(String(i).padStart(2, "0"), { partner: pa, ago: `${i + 1} minutes` });
    const p1 = await body(`partner=${pa}`);
    expect([p1.total, p1.pages, p1.page, p1.items.length]).toEqual([45, 3, 1, 20]);
    const p3 = await body(`partner=${pa}&page=3`);
    expect([p3.page, p3.items.length]).toEqual([3, 5]);
    const far = await body(`partner=${pa}&page=99`);
    expect([far.page, far.items.length]).toEqual([3, 5]);
    expect(new Set([...p1.items, ...(await body(`partner=${pa}&page=2`)).items, ...p3.items].map((i) => i.id)).size).toBe(45);
  });

  it("счётчики: за 30 дней, сегодня, активировали, в работе, в очереди, ошибок; список партнёров для фильтра", async () => {
    const before = (await body()).stats;
    const pa = await partner("a", "Счёт");
    await job("1", { partner: pa, status: "done", confirmed: true });
    await job("2", { partner: pa, status: "queued" });
    await job("3", { partner: pa, status: "running" });
    await job("4", { partner: pa, status: "failed" });
    await job("5", { partner: pa, status: "done", ago: "40 days", confirmed: true });
    const d = await body();
    const diff = (k: string) => d.stats[k]! - before[k]!;
    expect([diff("n30"), diff("today"), diff("activated30"), diff("busy"), diff("queued"), diff("failed30")]).toEqual([4, 4, 1, 2, 1, 1]);
    expect(d.partners.find((p) => p.id === pa)?.name).toBe("Счёт");
    expect(d.access).toBe(false);
  });

  const seen = (id: string, event: string, ip: string, ua: string | null, at = "1 second") =>
    pg`insert into trial_access_log (job_id, event, ip, user_agent, at) values (${P + id}, ${event}, ${ip}, ${ua}, now() - ${at}::interval)`;
  const CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";
  const SAFARI = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.2 Mobile/15E148 Safari/604.1";
  type Item = { id: string; uploadIp: string | null; browser: string | null; confirmIp: string | null; confirmBrowser: string | null };
  const items = async (qs: string) => ((await (await get(qs)).json()) as { items: Item[] }).items;

  it("IP и браузер берутся из журнала доступа: первая загрузка и первое подтверждение; нет записи — null (прочерк)", async () => {
    await job("1", { confirmed: true });
    await job("2");
    await seen("1", "upload", "203.0.113.7", CHROME, "10 minutes");
    await seen("1", "upload", "203.0.113.99", SAFARI, "5 minutes");   // повторная запись не затирает первую
    await seen("1", "confirm", "198.51.100.9", SAFARI, "3 minutes");
    await seen("1", "key_view", "192.0.2.1", CHROME);                   // просмотр ключа админом — не загрузка
    const raw = await (await get("q=lkup-")).json() as { items: (Item & { id: string })[] };
    const one = raw.items.find((i) => i.id === P + "1")!;
    const two = raw.items.find((i) => i.id === P + "2")!;
    expect(one).toMatchObject({ uploadIp: "203.0.113.7", browser: "Chrome 131 · Windows", confirmIp: "198.51.100.9" });
    expect(one.confirmBrowser).toContain("Safari");
    expect(two).toMatchObject({ uploadIp: null, browser: null, confirmIp: null, confirmBrowser: null });
  });

  it("поиск по IP: точный и по началу, по IP загрузки и подтверждения; не похожее на IP ищется только по номеру", async () => {
    await job("1");
    await job("2");
    await job("3");
    await seen("1", "upload", "203.0.113.7", CHROME);
    await seen("2", "upload", "10.0.0.5", CHROME);
    await seen("2", "confirm", "203.0.113.55", SAFARI);
    await seen("3", "key_view", "203.0.113.1", CHROME);
    const ids = async (q: string) => (await items("q=" + encodeURIComponent(q))).map((i) => i.id).sort();
    expect(await ids("203.0.113.")).toEqual([P + "1", P + "2"]);
    expect(await ids("203.0.113.7")).toEqual([P + "1"]);
    expect(await ids("10.0.0.5")).toEqual([P + "2"]);
    expect(await ids("203.0.113.%")).toEqual([]);   // % — не символ IP: шаблон не пускаем
  });

  it("метка «тест»: тестовый партнёр, номер объявления z…/test…/proba…, метка админа; у человека её нет; кнопкой снимается только своя", async () => {
    const pt = await partner("t", "Тестовый");
    await pg`update partners set mode = 'test' where id = ${pt}`;
    const pl = await partner("l", "Живой");
    await job("1", { partner: pt });                       // тестовый партнёр
    await job("2", { partner: pl, ref: "z130-r11-ready-3" }); // подпись наших проверок
    await job("3", { partner: pl, ref: "Квартира на Ленина" });  // настоящий партнёр, настоящее объявление
    await job("4", { partner: null, isTest: true });       // метка админа
    await job("5", { partner: null });                     // человек на /try
    await job("6", { partner: pl, ref: "Test-кухня" });    // «Test-…» без учёта регистра
    await job("7", { partner: pl, ref: "zoloto-17" });     // начинается с «z», но не наш номер
    const items = (await body("period=all&q=lkup-")).items as unknown as { id: string; isTest: boolean }[];
    const t = Object.fromEntries(items.map((i) => [i.id.slice(P.length), i.isTest]));
    expect(t).toEqual({ "1": true, "2": true, "3": false, "4": true, "5": false, "6": true, "7": false });
    // кнопка: ставит и снимает метку админа
    const post = (id: string, b: unknown, cookie = owner()) => L.mark.POST(new Request(`https://x.test/api/admin/uploads/${P + id}/test`, { method: "POST", headers: { cookie, "Content-Type": "application/json", origin: "https://x.test" }, body: JSON.stringify(b) }), { params: Promise.resolve({ id: P + id }) });
    expect((await post("5", { test: true })).status).toBe(200);
    expect((await pg`select is_test from trial_jobs where id = ${P + "5"}`)[0]!.is_test).toBe(true);
    expect((await post("5", { test: false })).status).toBe(200);
    expect((await pg`select is_test from trial_jobs where id = ${P + "5"}`)[0]!.is_test).toBe(false);
    expect((await post("5", { test: "да" })).status).toBe(400);
    expect((await post("5", { test: true }, "")).status).toBe(404);   // не владелец — как будто ручки нет
    // у «автоматического» теста снять нечем: флаг админа снят, а метка осталась
    await post("1", { test: false });
    const [c] = (await body("period=all&q=" + encodeURIComponent(P + "1"))).items as unknown as { isTest: boolean }[];
    expect(c!.isTest).toBe(true);
  });

  it("Z177: «Автор», «Канал», «ID ключа» — сотрудник по имени, ключ компании, посетитель сайта, задание до миграции — прочерк; номер ключа только у API", async () => {
    const pa = await partner("a", "Агентство");
    const [st] = await pg`insert into partner_staff (partner_id, phone, name, role) values (${pa}, '79990009999', 'Иван Агентов', 'agent') returning id`;
    const sid = Number(st!.id);
    await job("a1", { partner: pa, channel: "lk", staff: sid, ago: "1 minute" });
    await job("a2", { partner: pa, channel: "api", keyId: "0123456789abcdef", ago: "2 minutes" });
    await job("a3", { partner: pa, channel: "api", staff: sid, keyId: "fedcba9876543210", ago: "3 minutes" });
    await job("a4", { partner: null, channel: "public", ago: "4 minutes" });
    await job("a5", { partner: pa, ago: "5 minutes" });
    const r = await body(`q=${P}a&period=all`);   // один запрос: общий счётчик частоты на все файлы с этой базой
    const by = new Map((r.items as unknown as { id: string; author: string | null; channel: string | null; keyId: string | null }[]).map((i) => [i.id.slice(P.length), i]));
    expect(by.get("a1")).toMatchObject({ author: "Иван Агентов", channel: "lk", keyId: null });
    expect(by.get("a2")).toMatchObject({ author: "Ключ компании", channel: "api", keyId: "0123456789abcdef" });
    expect(by.get("a3")).toMatchObject({ author: "Иван Агентов", channel: "api", keyId: "fedcba9876543210" });
    expect(by.get("a5")).toMatchObject({ author: null, channel: null, keyId: null });
    expect(by.get("a4")).toMatchObject({ author: "Посетитель сайта", channel: "public" });
    const card = await (await L.card.GET(new Request(`https://x.test/api/admin/uploads/${P}a3`, { headers: { cookie: owner() } }), { params: Promise.resolve({ id: P + "a3" }) })).json();
    expect(card).toMatchObject({ author: "Иван Агентов", channel: "api", keyId: "fedcba9876543210" });
    await pg`delete from trial_jobs where id like ${P + "a%"}`;
    await pg`delete from partner_staff where id = ${sid}`;
  });

  it("выгрузка: настоящий .xlsx, те же фильтры, строки совпадают со списком, метка «тест», факт выгрузки — в журнале", async () => {
    const pa = await partner("a", "Сайт; «Квартиры»");
    await pg`update partners set mode = 'test' where id = ${pa}`;
    await job("1", { partner: pa, status: "done", confirmed: true });
    await job("2", { partner: pa, status: "failed" });
    const r = await csv(`partner=${pa}&status=done`);
    expect(r.status).toBe(200);
    expect(r.headers.get("content-type")).toBe("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
    expect(r.headers.get("content-disposition")).toMatch(/^attachment; filename="zagruzki-\d{4}-\d{2}-\d{2}\.xlsx"$/);
    const buf = Buffer.from(await r.arrayBuffer());
    expect([...buf.subarray(0, 2)]).toEqual([0x50, 0x4b]);   // «PK» — zip, как у настоящего xlsx
    const end = buf.lastIndexOf(Buffer.from([0x50, 0x4b, 0x05, 0x06]));
    let p = buf.readUInt32LE(end + 16), sheet = "";
    for (let i = 0; i < buf.readUInt16LE(end + 10); i++) {
      const nl = buf.readUInt16LE(p + 28), off = buf.readUInt32LE(p + 42), cs = buf.readUInt32LE(p + 20);
      if (buf.subarray(p + 46, p + 46 + nl).toString() === "xl/worksheets/sheet1.xml") {
        const start = off + 30 + buf.readUInt16LE(off + 26) + buf.readUInt16LE(off + 28);
        sheet = inflateRawSync(buf.subarray(start, start + cs)).toString("utf8");
      }
      p += 46 + nl + buf.readUInt16LE(p + 30) + buf.readUInt16LE(p + 32);
    }
    expect(sheet).toContain("<t xml:space=\"preserve\">Партнёр</t>");
    expect(sheet).toContain("Сайт; «Квартиры»");
    expect((sheet.match(/<row /g) ?? []).length).toBe(2);   // шапка + одна строка (status=done)
    expect(sheet).toContain(">тест</t>");
    expect(sheet).toContain(">Готово</t>");
    expect(sheet).toContain(">Активирована</t>");
    for (const h of ["Автор", "Канал", "ID ключа"]) expect(sheet).toContain(`<t xml:space="preserve">${h}</t>`);
    expect(sheet).toContain('<autoFilter ref="A1:N2"/>');
    expect(sheet).not.toContain("hhhhhhhh");
    const [a] = await pg`select detail from admin_audit_log where action = 'uploads.export'`;
    expect(a!.detail).toMatchObject({ rows: 1, filters: { partner: pa, status: "done" } });
  });
});
