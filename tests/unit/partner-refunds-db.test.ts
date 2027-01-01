import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z4015 (план Астры №963): схема запросов на возврат остатка деньгами — `db/init/110-partner-refunds.sql` и виды `vozvrat` / `vozvrat_otmena` в 084.
// На НАСТОЯЩЕЙ пустой Postgres (TEST_DATABASE_URL), иначе пропускается. Проверяем: один открытый запрос на компанию (и при одновременной подаче), ключ повтора,
// проверки полей и статусов (каждая по своему имени), связь строк журнала с запросом своей компании, два применения всей схемы поверх строк нового вида
// и откат строками из шапки 110.

const URL = process.env.TEST_DATABASE_URL;
const INIT = path.join(process.cwd(), "db/init");
const P = "z4015-refunds";
const P2 = "z4015-refunds-2";

let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let ready = false;

async function initFiles(): Promise<string[]> {
  return (await fs.readdir(INIT)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort();
}
async function applyAll(): Promise<void> {
  await pg.begin(async (tx) => {
    await tx`select pg_advisory_xact_lock(2026110999)`;
    for (const f of await initFiles()) await tx.unsafe(await fs.readFile(path.join(INIT, f), "utf8"));
  });
}

type Row = Record<string, unknown>;
const GOOD: Row = {
  staff_id: null,
  idem_key: null,
  rezhim: "ves",
  zaprosheno_rub: null,
  qty: 5,
  sum_rub: 650,
  poluchatel: "ООО «Условная компания»",
  inn: "7700000001",
  kpp: "770001001",
  bik: "044525000",
  bank: null,
  rs: "40702810000000000001",
  ks: "30101810000000000001",
  status: "podan",
  prichina: null,
  platezh_no: null,
  platezh_data: null,
  admin_kto: null,
  vzyat_at: null,
  closed_at: null,
};
const NOW = new Date("2027-01-01T12:00:00Z");

async function request(pid: string, o: Row = {}, pakety: unknown = [{ pack_id: 1, qty: 5, unit_rub: 130 }]): Promise<number> {
  const row = { ...GOOD, ...o, partner_id: pid, pakety: pg.json(pakety as never) };
  const [r] = await pg`insert into partner_refund_requests ${pg(row)} returning id`;
  return Number(r!.id);
}
async function pack(pid: string, qty: number): Promise<number> {
  const [r] = await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${pid}, 'paid', ${qty}, 130) returning id`;
  return Number(r!.id);
}
async function line(pid: string, kind: string, qty: number, packId: number | null, reqId: number | null): Promise<number> {
  const [r] = await pg`insert into partner_limit_ledger (partner_id, kind, qty, pack_id, refund_request_id)
    values (${pid}, ${kind}, ${qty}, ${packId}, ${reqId}) returning id`;
  return Number(r!.id);
}
/** Ошибка базы: код и имя нарушенного ограничения (или индекса). */
async function fails(p: Promise<unknown>): Promise<{ code: string; constraint: string }> {
  try {
    await p;
  } catch (e) {
    const err = e as { code?: string; constraint_name?: string };
    return { code: String(err.code), constraint: String(err.constraint_name ?? "") };
  }
  throw new Error("ожидали отказ базы, а запись прошла");
}
const balance = async (pid: string): Promise<number> =>
  Number((await pg`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${pid}`)[0]!.n);
const left = async (packId: number): Promise<number> =>
  Number((await pg`select (qty + coalesce((select sum(c.qty) from partner_limit_ledger c where c.pack_id = ${packId}), 0))::int as l
    from partner_limit_ledger where id = ${packId}`)[0]!.l);

async function clean(): Promise<void> {
  await pg`delete from partner_limit_ledger where partner_id in (${P}, ${P2})`;
  await pg`delete from partner_refund_requests where partner_id in (${P}, ${P2})`;
  await pg`delete from partners where id in (${P}, ${P2})`;
}

describe.skipIf(!URL)("возврат остатка: схема запросов (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 3, onnotice: () => undefined });
    await applyAll();
    ready = true;
  }, TRIAL_DB_LOCK_WAIT_MS);

  beforeEach(async () => {
    await clean();
    await pg`insert into partners (id, name) values (${P}, ${P}), (${P2}, ${P2})`;
  });

  afterAll(async () => {
    if (ready) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("один открытый запрос на компанию: podan и v_rabote держат место, закрытый — нет; у другой компании — свой", async () => {
    const a = await request(P);
    expect(await fails(request(P))).toEqual({ code: "23505", constraint: "partner_refund_requests_open_uq" });
    await request(P2); // другая компания подаёт свободно
    await pg`update partner_refund_requests set status = 'v_rabote', vzyat_at = ${NOW}, admin_kto = 'admin' where id = ${a}`;
    expect(await fails(request(P))).toEqual({ code: "23505", constraint: "partner_refund_requests_open_uq" });
    await pg`update partner_refund_requests set status = 'otpravlen', closed_at = ${NOW}, platezh_no = '17', platezh_data = '2027-01-01' where id = ${a}`;
    const b = await request(P); // прежний закрыт — новый можно
    await pg`update partner_refund_requests set status = 'otozvan', closed_at = ${NOW} where id = ${b}`;
    await request(P);
    const n = await pg`select status, count(*)::int as n from partner_refund_requests where partner_id = ${P} group by status order by status`;
    expect(n.map((r) => `${r.status}:${r.n}`)).toEqual(["otozvan:1", "otpravlen:1", "podan:1"]);
  });

  it("одновременная подача двух запросов одной компании — проходит ровно один", async () => {
    const res = await Promise.allSettled([request(P, { idem_key: "klyuch-aaaa-1" }), request(P, { idem_key: "klyuch-bbbb-2" })]);
    expect(res.filter((r) => r.status === "fulfilled")).toHaveLength(1);
    const bad = res.find((r) => r.status === "rejected") as PromiseRejectedResult;
    expect((bad.reason as { constraint_name?: string }).constraint_name).toBe("partner_refund_requests_open_uq");
    expect(Number((await pg`select count(*)::int as n from partner_refund_requests where partner_id = ${P}`)[0]!.n)).toBe(1);
  });

  it("ключ повтора: тот же ключ той же компании — отказ и после закрытия; у другой компании тот же ключ свободен", async () => {
    const a = await request(P, { idem_key: "povtor-0001" });
    await pg`update partner_refund_requests set status = 'otozvan', closed_at = ${NOW} where id = ${a}`;
    expect(await fails(request(P, { idem_key: "povtor-0001" }))).toEqual({ code: "23505", constraint: "partner_refund_requests_idem_uq" });
    await request(P2, { idem_key: "povtor-0001" });
    await request(P, { idem_key: "povtor-0002" });
    expect(await fails(request(P, { idem_key: "korotk" }))).toMatchObject({ code: "23514" }); // ключ короче 8 знаков
  });

  it("поля: каждая ошибка ловится своей проверкой, верный запрос проходит", async () => {
    const chk = (c: string) => ({ code: "23514", constraint: c });
    const cases: [string, Row, unknown, { code: string; constraint: string }][] = [
      ["ИНН 9 цифр", { inn: "770000000" }, undefined, chk("partner_refund_requests_inn_check")],
      ["ИНН с буквой", { inn: "77000000a1" }, undefined, chk("partner_refund_requests_inn_check")],
      ["КПП 8 цифр", { kpp: "77000100" }, undefined, chk("partner_refund_requests_kpp_check")],
      ["юрлицо без КПП", { kpp: null }, undefined, chk("partner_refund_requests_kpp_ok")],
      ["БИК 8 цифр", { bik: "04452500" }, undefined, chk("partner_refund_requests_bik_check")],
      ["р/с 19 цифр", { rs: "4070281000000000001" }, undefined, chk("partner_refund_requests_rs_check")],
      ["к/с не 30101", { ks: "40702810000000000001" }, undefined, chk("partner_refund_requests_ks_check")],
      ["получатель пустой", { poluchatel: "  " }, undefined, chk("partner_refund_requests_poluchatel_check")],
      ["qty 0", { qty: 0 }, undefined, chk("partner_refund_requests_qty_check")],
      ["сумма 0", { sum_rub: 0 }, undefined, chk("partner_refund_requests_sum_rub_check")],
      ["режим чужой", { rezhim: "vse" }, undefined, chk("partner_refund_requests_rezhim_check")],
      ["«часть» без суммы", { rezhim: "chast" }, undefined, chk("partner_refund_requests_rezhim_ok")],
      ["«часть»: итог больше запрошенного", { rezhim: "chast", zaprosheno_rub: 600 }, undefined, chk("partner_refund_requests_rezhim_ok")],
      ["«весь» с суммой", { zaprosheno_rub: 650 }, undefined, chk("partner_refund_requests_rezhim_ok")],
      ["пакеты пусто", {}, [], chk("partner_refund_requests_pakety_ok")],
      ["пакеты не список", {}, { pack_id: 1 }, chk("partner_refund_requests_pakety_ok")],
      ["статус чужой", { status: "new" }, undefined, chk("partner_refund_requests_status_check")],
    ];
    const got: string[] = [];
    for (const [name, o, pakety, want] of cases) {
      const e = await fails(request(P, o, pakety ?? [{ pack_id: 1, qty: 5, unit_rub: 130 }]));
      if (e.code !== want.code || e.constraint !== want.constraint) got.push(`${name}: ${e.code} ${e.constraint}`);
    }
    expect(got).toEqual([]);
    // верные крайние случаи: ИП (ИНН 12 цифр) без КПП; «часть» с итогом меньше запрошенного (планировки целые)
    await request(P, { inn: "770000000012", kpp: null, rezhim: "chast", zaprosheno_rub: 700, idem_key: "ip-bez-kpp-1" });
  });

  it("статусы: что обязано быть в каждом (причина отказа, платёжка, кто из Админов), иначе отказ", async () => {
    const bad: [string, Row][] = [
      ["podan с причиной", { prichina: "так" }],
      ["podan с Админом", { admin_kto: "admin" }],
      ["v_rabote без времени", { status: "v_rabote", admin_kto: "admin" }],
      ["v_rabote без Админа", { status: "v_rabote", vzyat_at: NOW }],
      ["otpravlen без номера", { status: "otpravlen", vzyat_at: NOW, closed_at: NOW, admin_kto: "admin", platezh_data: "2027-01-01" }],
      ["otpravlen номер пробелом", { status: "otpravlen", vzyat_at: NOW, closed_at: NOW, admin_kto: "admin", platezh_no: " ", platezh_data: "2027-01-01" }],
      ["otpravlen без даты", { status: "otpravlen", vzyat_at: NOW, closed_at: NOW, admin_kto: "admin", platezh_no: "17" }],
      ["otpravlen не из работы", { status: "otpravlen", closed_at: NOW, admin_kto: "admin", platezh_no: "17", platezh_data: "2027-01-01" }],
      ["otklonen без причины", { status: "otklonen", closed_at: NOW, admin_kto: "admin" }],
      ["otklonen причина 2 знака", { status: "otklonen", closed_at: NOW, admin_kto: "admin", prichina: "не" }],
      ["otklonen без времени", { status: "otklonen", admin_kto: "admin", prichina: "нет договора" }],
      ["otklonen с платёжкой", { status: "otklonen", closed_at: NOW, admin_kto: "admin", prichina: "нет договора", platezh_no: "17" }],
      ["otozvan из работы", { status: "otozvan", vzyat_at: NOW, closed_at: NOW }],
      ["otozvan без времени", { status: "otozvan" }],
      ["otozvan Админом", { status: "otozvan", closed_at: NOW, admin_kto: "admin" }],
    ];
    const got: string[] = [];
    for (const [name, o] of bad) {
      const e = await fails(request(P, { ...o, idem_key: null }));
      if (e.constraint !== "partner_refund_requests_status_ok") got.push(`${name}: ${e.code} ${e.constraint}`);
    }
    expect(got).toEqual([]);
    // верные закрытые состояния записываются (каждое закрытое не занимает «открытое» место)
    await request(P, { status: "otpravlen", vzyat_at: NOW, closed_at: NOW, admin_kto: "admin", platezh_no: "17", platezh_data: "2027-01-01" });
    await request(P, { status: "otklonen", closed_at: NOW, admin_kto: "admin", prichina: "нет договора" });
    await request(P, { status: "otklonen", vzyat_at: NOW, closed_at: NOW, admin_kto: "admin", prichina: "реквизиты не сходятся" });
    await request(P, { status: "otozvan", closed_at: NOW });
  });

  it("журнал: vozvrat снимает с пакета, vozvrat_otmena возвращает в тот же; запрос — только у этих видов и только своей компании", async () => {
    const pk = await pack(P, 10);
    const r = await request(P, { qty: 4, sum_rub: 520 }, [{ pack_id: pk, qty: 4, unit_rub: 130 }]);
    await line(P, "vozvrat", -4, pk, r);
    expect([await balance(P), await left(pk)]).toEqual([6, 6]);
    await line(P, "vozvrat_otmena", 4, pk, r);
    expect([await balance(P), await left(pk)]).toEqual([10, 10]);

    const r2 = await request(P2, { qty: 1, sum_rub: 130 });
    const got = {
      bezZaprosa: await fails(line(P, "vozvrat", -1, pk, null)),
      paidSZaprosom: await fails(pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub, refund_request_id) values (${P}, 'paid', 5, 130, ${r})`),
      vozvratPlyus: await fails(line(P, "vozvrat", 1, pk, r)),
      otmenaMinus: await fails(line(P, "vozvrat_otmena", -1, pk, r)),
      bezPaketa: await fails(line(P, "vozvrat", -1, null, r)),
      otmenaBezPaketa: await fails(line(P, "vozvrat_otmena", 1, null, r)),
      chuzhoj: await fails(line(P, "vozvrat", -1, pk, r2)),
      netTakogo: await fails(line(P, "vozvrat", -1, pk, 999_999_999)),
    };
    expect(got).toEqual({
      bezZaprosa: { code: "23514", constraint: "partner_limit_ledger_vozvrat_ok" },
      paidSZaprosom: { code: "23514", constraint: "partner_limit_ledger_vozvrat_ok" },
      vozvratPlyus: { code: "23514", constraint: "partner_limit_ledger_shape_ok" },
      otmenaMinus: { code: "23514", constraint: "partner_limit_ledger_shape_ok" },
      bezPaketa: { code: "23514", constraint: "partner_limit_ledger_shape_ok" },
      otmenaBezPaketa: { code: "23514", constraint: "partner_limit_ledger_shape_ok" },
      chuzhoj: { code: "23503", constraint: "partner_limit_ledger_refund_request_fk" },
      netTakogo: { code: "23503", constraint: "partner_limit_ledger_refund_request_fk" },
    });
    // повтор снятия или отмены по тому же запросу и пакету — отказ (иначе планировки вернутся дважды); другой пакет того же запроса — можно
    expect({
      dvojnayaOtmena: await fails(line(P, "vozvrat_otmena", 4, pk, r)),
      dvojnoeSnyatie: await fails(line(P, "vozvrat", -4, pk, r)),
    }).toEqual({
      dvojnayaOtmena: { code: "23505", constraint: "partner_limit_ledger_vozvrat_uq" },
      dvojnoeSnyatie: { code: "23505", constraint: "partner_limit_ledger_vozvrat_uq" },
    });
    const pk2 = await pack(P, 3);
    await line(P, "vozvrat", -1, pk2, r);
    expect([await balance(P), await left(pk), await left(pk2)]).toEqual([12, 10, 2]);
    // прежние виды живут как раньше: резерв и его возврат за задание — без запроса
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${P}, 'reserve', -1, 'z4015-job-1')`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${P}, 'refund', 1, 'z4015-job-1')`;
    expect(await balance(P)).toBe(12);
    // запрос, на который ссылается журнал, не удалить — деньги не теряют след
    expect(await fails(pg`delete from partner_refund_requests where id = ${r}`)).toMatchObject({ code: "23503" });
    // и компанию с запросом о деньгах не удалить вместе с ним (без cascade)
    expect(await fails(pg`delete from partners where id = ${P2}`)).toEqual({ code: "23503", constraint: "partner_refund_requests_partner_id_fkey" });
  });

  it("схема применяется второй раз поверх строк vozvrat — без ошибок, данные и проверки на месте (деплой не падает)", async () => {
    const pk = await pack(P, 10);
    const r = await request(P, { qty: 3, sum_rub: 390 }, [{ pack_id: pk, qty: 3, unit_rub: 130 }]);
    await line(P, "vozvrat", -3, pk, r);
    await applyAll();
    await pg.unsafe(await fs.readFile(path.join(INIT, "084-partner-srok.sql"), "utf8")); // 084 одной — он пересоздаёт проверки видов
    expect(await balance(P)).toBe(7);
    expect(Number((await pg`select count(*)::int as n from partner_refund_requests where id = ${r}`)[0]!.n)).toBe(1);
    expect(await fails(request(P))).toEqual({ code: "23505", constraint: "partner_refund_requests_open_uq" });
    expect(await fails(line(P, "vozvrat", -1, pk, null))).toEqual({ code: "23514", constraint: "partner_limit_ledger_vozvrat_ok" });
    const names = await pg`select conname from pg_constraint where conrelid = 'partner_limit_ledger'::regclass and conname like 'partner_limit_ledger_%' order by conname`;
    expect(names.map((x) => x.conname)).toEqual(
      expect.arrayContaining(["partner_limit_ledger_kind_ok", "partner_limit_ledger_shape_ok", "partner_limit_ledger_vozvrat_ok", "partner_limit_ledger_refund_request_fk"]),
    );
  });

  it("откат строками из шапки 110 снимает всё своё; прежний 084 без новых видов после него применяется; 110 снова ставится", async () => {
    const src = await fs.readFile(path.join(INIT, "110-partner-refunds.sql"), "utf8");
    const rollback = src
      .split("\n")
      .filter((l) => /^--\s{3}(alter|drop|update) /.test(l))
      .map((l) => l.replace(/^--\s+/, ""));
    expect(rollback).toHaveLength(5);
    const pk = await pack(P, 10);
    const r = await request(P, { qty: 3, sum_rub: 390 }, [{ pack_id: pk, qty: 3, unit_rub: 130 }]);
    await line(P, "vozvrat", -3, pk, r);
    const old084 = (await fs.readFile(path.join(INIT, "084-partner-srok.sql"), "utf8"))
      .replace(", 'vozvrat', 'vozvrat_otmena'", "")
      .replace(/\n\s+or \(kind = 'vozvrat'[^\n]*\n\s+or \(kind = 'vozvrat_otmena'[^\n]*\)\);/, ");");
    expect(old084.replace(/--[^\n]*/g, "")).not.toContain("vozvrat");
    const ROLLBACK = new Error("откат проверен");
    const seen: Record<string, unknown> = {};
    await expect(
      pg.begin(async (tx) => {
        for (const s of rollback) await tx.unsafe(s);
        // снятое по запросу не удалено, а стало корректировкой: остаток тот же
        seen.balance = Number((await tx`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${P}`)[0]!.n);
        seen.adjust = (await tx`select kind, qty, note from partner_limit_ledger where partner_id = ${P} and kind <> 'paid'`).map(
          (x) => `${x.kind} ${x.qty} ${x.note}`,
        );
        seen.table = (await tx`select to_regclass('partner_refund_requests') as t`)[0]!.t;
        seen.column = Number((await tx`select count(*)::int as n from information_schema.columns where table_name = 'partner_limit_ledger' and column_name = 'refund_request_id'`)[0]!.n);
        await tx.unsafe(old084);
        seen.kinds = (await tx`select pg_get_constraintdef(oid) as d from pg_constraint where conname = 'partner_limit_ledger_kind_ok'`)[0]!.d;
        await tx.unsafe(await fs.readFile(path.join(INIT, "084-partner-srok.sql"), "utf8"));
        await tx.unsafe(src);
        seen.back = (await tx`select to_regclass('partner_refund_requests') as t`)[0]!.t;
        throw ROLLBACK; // ничего из пробы не остаётся в базе
      }),
    ).rejects.toBe(ROLLBACK);
    expect(seen.balance).toBe(7);
    expect(seen.adjust).toEqual([`adjust -3 возврат остатка, запрос № ${r}`]);
    expect(await balance(P)).toBe(7); // проба откачена целиком: строка vozvrat на месте
    expect(seen.table).toBeNull();
    expect(seen.column).toBe(0);
    expect(String(seen.kinds)).not.toContain("vozvrat");
    expect(seen.back).toBe("partner_refund_requests");
  });
});
