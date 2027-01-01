import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Месячные акты компании (план Астры №969, Б8; Z4021): один акт на компанию и месяц, номер акта — из последовательности, повторная инициализация схемы номера не сбрасывает,
// номер/компания/месяц готового акта не меняются, параллельные акты не получают один номер. Схема — НАСТОЯЩАЯ цепочка `db/init` на ПУСТОЙ Postgres (TEST_DATABASE_URL).
// Без TEST_DATABASE_URL тест пропускается (CI — job с сервисом postgres). Файл акта ищется по имени `*-partner-acts.sql`: номер файла выдаёт директор, тест от него не зависит.

const URL = process.env.TEST_DATABASE_URL;
const P1 = "e2acts-a";
const P2 = "e2acts-b";

let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let actsSql = "";

const initDir = () => path.join(process.cwd(), "db/init");
const files = async () => (await fs.readdir(initDir())).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort();

async function applyAll(): Promise<void> {
  await pg.begin(async (tx) => {
    await tx`select pg_advisory_xact_lock(2026110999)`;
    for (const f of await files()) await tx.unsafe(await fs.readFile(path.join(initDir(), f), "utf8"));
  });
}

const month = (m: string) => `${m}-01`;
const addAct = (partner: string, m: string, extra = "") =>
  pg.unsafe(`insert into partner_month_acts (partner_id, month${extra ? ", " + extra.split("=")[0] : ""}) values ('${partner}', '${month(m)}'${extra ? ", " + extra.split("=")[1] : ""}) returning id, act_no`);
// Уборка тестовых актов: выпущенный акт удалять нельзя, на время уборки защиту от удаления снимаем (в одной транзакции, права владельца таблицы) и возвращаем.
async function clean(): Promise<void> {
  await pg.begin(async (tx) => {
    await tx.unsafe("alter table partner_month_acts disable trigger partner_month_acts_nodel");
    await tx`delete from partner_month_acts where partner_id in (${P1}, ${P2})`;
    await tx.unsafe("alter table partner_month_acts enable trigger partner_month_acts_nodel");
  });
}
const sqlState = async (p: Promise<unknown>): Promise<string> => {
  try {
    await p;
    return "ok";
  } catch (e) {
    return (e as { code?: string }).code ?? "?";
  }
};

describe.skipIf(!URL)("месячные акты: схема partner_month_acts на настоящей Postgres", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 8, onnotice: () => undefined });
    const names = (await files()).filter((n) => /-partner-acts\.sql$/.test(n));
    expect(names, "ровно один файл акта в db/init").toHaveLength(1);
    actsSql = await fs.readFile(path.join(initDir(), names[0]!), "utf8");
    await applyAll();
  }, TRIAL_DB_LOCK_WAIT_MS);

  afterAll(async () => {
    if (pg) {
      await clean();
      await pg`delete from partners where id in (${P1}, ${P2})`;
      await pg.end();
    }
    await dbLock?.release();
  });

  beforeEach(async () => {
    await clean();
    await pg`delete from partners where id in (${P1}, ${P2})`;
    await pg`insert into partners (id, name, mode, email) values (${P1}, 'Акты А (условно)', 'test', 'e2acts-a@e2e-test.example'), (${P2}, 'Акты Б (условно)', 'test', 'e2acts-b@e2e-test.example')`;
  });

  it("акт создаётся черновиком с номером из последовательности; номера разных актов растут и не повторяются", async () => {
    const a = (await addAct(P1, "2026-11"))[0]!;
    const b = (await addAct(P1, "2026-12"))[0]!;
    const c = (await addAct(P2, "2026-12"))[0]!;
    const n = [a, b, c].map((r) => Number(r.act_no));
    expect(new Set(n).size, "номера разные").toBe(3);
    expect(n[1]! > n[0]! && n[2]! > n[1]!, "номера растут по порядку выдачи").toBe(true);
    const [row] = await pg`select status, snapshot, issued_at, contract_no from partner_month_acts where id = ${a.id}`;
    expect(row).toMatchObject({ status: "draft", snapshot: {}, issued_at: null, contract_no: null });
  });

  it("один акт на компанию и месяц: второй тот же месяц той же компании — отказ, другой месяц и другая компания — можно", async () => {
    await addAct(P1, "2026-12");
    expect(await sqlState(addAct(P1, "2026-12"))).toBe("23505");
    expect(await sqlState(addAct(P1, "2027-01"))).toBe("ok");
    expect(await sqlState(addAct(P2, "2026-12"))).toBe("ok");
    const n = (await pg`select count(*)::int as n from partner_month_acts where partner_id = ${P1} and month = '2026-12-01'`)[0]!.n;
    expect(n).toBe(1);
  });

  it("месяц — только первое число; акт несуществующей компании — отказ", async () => {
    expect(await sqlState(pg.unsafe(`insert into partner_month_acts (partner_id, month) values ('${P1}', '2026-12-15')`))).toBe("23514");
    expect(await sqlState(pg.unsafe(`insert into partner_month_acts (partner_id, month) values ('e2acts-net-takoj', '2026-12-01')`))).toBe("23503");
  });

  it("повторная инициализация (файл акта и вся цепочка) не сбрасывает номера и не трогает строки", async () => {
    const a = (await addAct(P1, "2026-10"))[0]!;
    const b = (await addAct(P1, "2026-11"))[0]!;
    await pg.unsafe(actsSql);        // тот же файл ещё раз
    await applyAll();                // и вся цепочка ещё раз
    const rows = await pg`select id, act_no from partner_month_acts where partner_id = ${P1} order by id`;
    expect(rows.map((r) => Number(r.act_no))).toEqual([Number(a.act_no), Number(b.act_no)]);
    const c = (await addAct(P1, "2026-12"))[0]!;
    expect(Number(c.act_no), "следующий номер продолжает ряд, а не начинает с 1").toBeGreaterThan(Number(b.act_no));
  });

  it("удаление акта не отдаёт номер обратно (последовательность, а не «максимум плюс один»)", async () => {
    const a = (await addAct(P1, "2026-09"))[0]!;
    await pg`delete from partner_month_acts where id = ${a.id}`;
    const b = (await addAct(P1, "2026-09"))[0]!;
    expect(Number(b.act_no)).toBeGreaterThan(Number(a.act_no));
  });

  it("номер, компания и месяц акта не меняются; статус только вперёд, выпущенный акт имеет время выпуска", async () => {
    const a = (await addAct(P1, "2026-12"))[0]!;
    expect(await sqlState(pg`update partner_month_acts set act_no = act_no + 1000 where id = ${a.id}`)).toBe("23514");
    expect(await sqlState(pg`update partner_month_acts set month = '2027-01-01' where id = ${a.id}`)).toBe("23514");
    expect(await sqlState(pg`update partner_month_acts set partner_id = ${P2} where id = ${a.id}`)).toBe("23514");
    expect(await sqlState(pg`update partner_month_acts set status = 'issued' where id = ${a.id}`), "выпуск без времени").toBe("23514");
    expect(await sqlState(pg`update partner_month_acts set status = 'issued', issued_at = now(), snapshot = ${pg.json({ total: 7 } as never)} where id = ${a.id}`)).toBe("ok");
    expect(await sqlState(pg`update partner_month_acts set status = 'draft', issued_at = null where id = ${a.id}`), "выпущенный обратно в черновик").toBe("23514");
    const [row] = await pg`select act_no, status, snapshot from partner_month_acts where id = ${a.id}`;
    expect(Number(row!.act_no)).toBe(Number(a.act_no));
    expect(row).toMatchObject({ status: "issued", snapshot: { total: 7 } });
  });

  it("выпущенный акт — документ: снимок, договор и время выпуска не меняются, акт не удаляется; черновик править можно", async () => {
    const a = (await addAct(P1, "2026-12"))[0]!;
    expect(await sqlState(pg`update partner_month_acts set contract_no = 'Д-1', snapshot = ${pg.json({ total: 1 } as never)} where id = ${a.id}`), "черновик правится").toBe("ok");
    await pg`update partner_month_acts set status = 'issued', issued_at = now() where id = ${a.id}`;
    expect(await sqlState(pg`update partner_month_acts set snapshot = ${pg.json({ total: 2 } as never)} where id = ${a.id}`)).toBe("23514");
    expect(await sqlState(pg`update partner_month_acts set contract_no = 'Д-2' where id = ${a.id}`)).toBe("23514");
    expect(await sqlState(pg`update partner_month_acts set issued_at = now() + interval '1 day' where id = ${a.id}`)).toBe("23514");
    expect(await sqlState(pg`delete from partner_month_acts where id = ${a.id}`)).toBe("23514");
    const [row] = await pg`select snapshot, contract_no from partner_month_acts where id = ${a.id}`;
    expect(row).toMatchObject({ snapshot: { total: 1 }, contract_no: "Д-1" });
  });

  it("месяц не зависит от часового пояса сессии", async () => {
    for (const tz of ["Pacific/Auckland", "America/Sao_Paulo", "UTC"]) {
      await clean();
      const r = await pg.begin(async (tx) => {
        await tx.unsafe(`set local time zone '${tz}'`);
        return tx.unsafe(`insert into partner_month_acts (partner_id, month) values ('${P1}', '2026-12-01') returning id`);
      });
      expect(r, tz).toHaveLength(1);
    }
  });

  it("снимок — только объект; статус — только из списка", async () => {
    expect(await sqlState(pg.unsafe(`insert into partner_month_acts (partner_id, month, snapshot) values ('${P1}', '2026-12-01', '[1,2]'::jsonb)`))).toBe("23514");
    expect(await sqlState(pg.unsafe(`insert into partner_month_acts (partner_id, month, status) values ('${P1}', '2026-12-01', 'paid')`))).toBe("23514");
  });

  it("параллельно: десять актов одного месяца одной компании — ровно один проходит; десять разных месяцев — десять разных номеров", async () => {
    const same = await Promise.all(Array.from({ length: 10 }, () => sqlState(addAct(P1, "2026-12"))));
    expect(same.filter((s) => s === "ok")).toHaveLength(1);
    expect(same.filter((s) => s === "23505")).toHaveLength(9);
    const months = ["2025-01", "2025-02", "2025-03", "2025-04", "2025-05", "2025-06", "2025-07", "2025-08", "2025-09", "2025-10"];
    const many = await Promise.all(months.map((m) => addAct(P2, m)));
    const nums = many.map((r) => Number(r[0]!.act_no));
    expect(new Set(nums).size).toBe(10);
  });

  it("откат: объекты снимаются и возвращаются, применение схемы после отката снова даёт рабочую таблицу (откат сбрасывает номера — только для пустой базы)", async () => {
    const rollback = `drop trigger if exists partner_month_acts_nodel on partner_month_acts; drop function if exists partner_month_acts_nodel(); drop trigger if exists partner_month_acts_keep on partner_month_acts; drop function if exists partner_month_acts_keep(); drop table if exists partner_month_acts; drop sequence if exists partner_act_no_seq;`;
    await addAct(P1, "2026-12");
    await pg.begin(async (tx) => {
      await tx.unsafe(rollback);
      const ts = (await tx`select to_regclass('partner_month_acts') as t, to_regclass('partner_act_no_seq') as s`)[0]!;
      expect([ts.t, ts.s]).toEqual([null, null]);
      await tx.unsafe(actsSql);
      const n = (await tx`select count(*)::int as n from partner_month_acts`)[0]!.n;
      expect(n, "после отката и повторного применения таблица пустая").toBe(0);
      const r = await tx.unsafe(`insert into partner_month_acts (partner_id, month) values ('${P1}', '2026-12-01') returning act_no`);
      expect(Number(r[0]!.act_no)).toBe(1);
      throw new Error("__rollback_test__");
    }).catch((e: Error) => {
      if (e.message !== "__rollback_test__") throw e;
    });
    const n = (await pg`select count(*)::int as n from partner_month_acts where partner_id = ${P1}`)[0]!.n;
    expect(n, "тестовая транзакция отменена, акт на месте").toBe(1);
  });
});
