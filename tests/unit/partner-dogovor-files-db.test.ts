import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { razbornikZaglushka, RazborError, type Razbornik } from "@/lib/partner/dogovor-razbor";

// Z179, часть 2 — на настоящей Postgres (TEST_DATABASE_URL): загрузка, разбор (заглушка), «было → станет», «Подставить», защита. Модель не вызывается.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "dgvf-";
const ACTOR = "+7 900 ***-**-67";
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
type Lib = {
  repo: typeof import("@/lib/partner/dogovor-repo");
  list: typeof import("@/app/api/admin/partners/[id]/dogovor/route");
  scan: typeof import("@/app/api/admin/partners/[id]/dogovor/[scanId]/route");
  session: typeof import("@/lib/admin/session");
};
let L: Lib;
let n = 0;

const PDF = (extra = "") => Buffer.from(`%PDF-1.4 образец ${extra} ${Math.random()}`);
const PNG = () => Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), Buffer.from(String(Math.random()))]);
const owner = () => `${L.session.ADMIN_COOKIE}=${L.session.signAdminToken(Date.now())!}`;

async function make(over: Partial<{ legal: string; inn: string; kpp: string; no: string; paid: boolean }> = {}): Promise<string> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email, legal_name, inn, kpp, contract_no) values (${id}, ${"Карточка " + n}, 'live', ${`${id}@dgvf.example`}, ${over.legal ?? null}, ${over.inn ?? null}, ${over.kpp ?? null}, ${over.no ?? null})`;
  if (over.paid) await pg`insert into partner_topup_requests (partner_id, qty, unit_rub, sum_rub, invoice_no, invoice_date, buyer, status) values (${id}, 100, 130, 13000, ${"С-" + n}, '2026-12-01', '{}'::jsonb, 'done')`;
  return id;
}
const card = async (id: string) => (await pg`select legal_name, inn, kpp, ogrn, address, contract_no, to_char(contract_date, 'YYYY-MM-DD') as contract_date, contract_signer from partners where id = ${id}`)[0]!;
const count = async (id: string) => Number((await pg`select count(*)::int as n from partner_contract_files where partner_id = ${id}`)[0]!.n);

describe.skipIf(!URL)("Z179: договор партнёра — файл, разбор, подстановка (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = OWN;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      repo: await import("@/lib/partner/dogovor-repo"),
      list: await import("@/app/api/admin/partners/[id]/dogovor/route"),
      scan: await import("@/app/api/admin/partners/[id]/dogovor/[scanId]/route"),
      session: await import("@/lib/admin/session"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_contract_files where partner_id like ${P + "%"}`;
    await pg`delete from partner_topup_requests where partner_id like ${P + "%"}`;
    await pg`delete from admin_audit_log where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  const up = (id: string, name: string, body = PDF(), razbornik: Razbornik = razbornikZaglushka) => L.repo.zagruzit(id, { name, body }, { actor: ACTOR, razbornik });
  const first = async (id: string) => {
    const s = await L.repo.spisok(id);
    if (!s.ok) throw new Error("нет партнёра");
    return s.faily[0]!;
  };

  it("загрузка → разбор: предложение лежит в отдельной строке, а карточка партнёра не изменилась", async () => {
    const id = await make({ legal: "Старое название", inn: "7707083893" });
    const before = await card(id);
    const r = await up(id, "obrazec.pdf");
    expect(r).toMatchObject({ ok: true, povtor: false, status: "predlozheno" });
    expect(await card(id)).toEqual(before);   // ← главное: до «Подставить» в partners ничего
    const f = await first(id);
    expect(f).toMatchObject({ status: "predlozheno", podpisan: "da", fileRemoved: false, name: "obrazec.pdf", mime: "application/pdf" });
    const by = Object.fromEntries(f.stroki!.map((s) => [s.pole, s]));
    expect(by.nazvanie).toMatchObject({ status: "izmenit", bylo: "Старое название", stanet: "ООО «Северный дом»", galochka: true });
    expect(by.inn).toMatchObject({ status: "izmenit", bylo: "7707083893", stanet: "7812345675" });
    expect(by.nomer).toMatchObject({ bylo: null, stanet: "РЛ-17/2026", galochka: true });
    expect(f.costUsd).toBeCloseTo(0.0003, 6);
    const [row] = await pg`select model, tokens_in, tokens_out from partner_contract_files where partner_id = ${id}`;
    expect(row).toMatchObject({ model: "zaglushka", tokens_in: 1800, tokens_out: 150 });
  });

  it("«Подставить»: пишутся только отмеченные поля; журнал «было → стало»; повторное нажатие отказ", async () => {
    const id = await make({ legal: "Старое название", inn: "7707083893" });
    const r = (await up(id, "obrazec.pdf")) as { ok: true; id: number };
    expect(await L.repo.podstavit(id, r.id, ["nomer", "data", "inn"], { actor: ACTOR })).toEqual({ ok: true, polya: ["nomer", "data", "inn"] });
    expect(await card(id)).toMatchObject({ contract_no: "РЛ-17/2026", contract_date: "2026-12-10", inn: "7812345675", legal_name: "Старое название", kpp: null, address: null, contract_signer: null });
    const [a] = await pg`select detail from admin_audit_log where partner_id = ${id} and action = 'partner.dogovor_podstavit'`;
    expect(a!.detail).toMatchObject({ scanId: r.id, polya: { inn: { bylo: "7707083893", stalo: "7812345675" }, nomer: { bylo: null, stalo: "РЛ-17/2026" } } });
    expect(await L.repo.podstavit(id, r.id, ["nazvanie"], { actor: ACTOR })).toEqual({ ok: false, error: "not_proposed" });
    expect((await card(id)).legal_name).toBe("Старое название");
    expect(await first(id)).toMatchObject({ status: "primeneno", appliedFields: { inn: { stalo: "7812345675" } } });
  });

  it("журнал «Админ»: у каждой записи о договоре есть «кто сделал» (общая auditInsert, Z130)", async () => {
    const id = await make({});
    const r1 = (await up(id, "a.pdf")) as { ok: true; id: number };
    expect(await L.repo.podstavit(id, r1.id, ["nomer"], { actor: ACTOR })).toMatchObject({ ok: true });
    const r2 = (await up(id, "b.pdf")) as { ok: true; id: number };
    expect(await L.repo.otklonit(id, r2.id, ACTOR)).toEqual({ ok: true });
    expect(await L.repo.ubratFajl(id, r1.id, ACTOR)).toEqual({ ok: true });
    const rows = await pg`select action, actor from admin_audit_log where partner_id = ${id} and action like 'partner.dogovor_%' order by id`;
    expect(rows.map((x) => x.action)).toEqual(["partner.dogovor_zagruzka", "partner.dogovor_podstavit", "partner.dogovor_zagruzka", "partner.dogovor_otklonen", "partner.dogovor_ubran"]);
    expect(rows.map((x) => x.actor)).toEqual(Array(5).fill(ACTOR));
  });

  it("все поля сразу, включая подписанта; номер без даты — дата в карточке не трогается", async () => {
    const id = await make();
    const r = (await up(id, "obrazec.pdf")) as { ok: true; id: number };
    expect((await L.repo.podstavit(id, r.id, ["nomer", "data", "nazvanie", "inn", "kpp", "ogrn", "adres", "podpisant"], { actor: ACTOR })).ok).toBe(true);
    expect(await card(id)).toMatchObject({ legal_name: "ООО «Северный дом»", inn: "7812345675", kpp: "781201001", ogrn: "1127812345671", contract_no: "РЛ-17/2026", contract_date: "2026-12-10", contract_signer: "Генеральный директор, Петров Пётр Петрович" });
    expect((await card(id)).address).toMatch(/Ломоносова/);
  });

  it("поле с ошибкой проверки (ИНН не сходится) подставить нельзя, остальные не пострадали", async () => {
    const id = await make({ inn: "7707083893" });
    const r = (await up(id, "bad.pdf")) as { ok: true; id: number };
    const f = await first(id);
    expect(f.stroki!.find((s) => s.pole === "inn")).toMatchObject({ status: "oshibka", galochka: false });
    expect(await L.repo.podstavit(id, r.id, ["inn"], { actor: ACTOR })).toEqual({ ok: false, error: "pole_problema" });
    expect(await L.repo.podstavit(id, r.id, ["nomer", "inn"], { actor: ACTOR })).toEqual({ ok: false, error: "pole_problema" });   // всё или ничего
    expect(await card(id)).toMatchObject({ inn: "7707083893", contract_no: null });
    expect(await L.repo.podstavit(id, r.id, ["nomer"], { actor: ACTOR })).toMatchObject({ ok: true });
  });

  it("подпись не видна: без явного подтверждения подставить нельзя; с ним — можно", async () => {
    const id = await make();
    const r = (await up(id, "unsigned.pdf")) as { ok: true; id: number };
    expect((await first(id)).predupr).toMatchObject({ podpis: true });
    expect(await L.repo.podstavit(id, r.id, ["nomer"], { actor: ACTOR })).toEqual({ ok: false, error: "nuzhno_podtverzhdenie" });
    expect((await card(id)).contract_no).toBeNull();
    expect(await L.repo.podstavit(id, r.id, ["nomer"], { actor: ACTOR, podtverdil: true })).toMatchObject({ ok: true });
  });

  it("совпавшее и не найденное подставлять нечего; пустой/кривой список полей — отказ", async () => {
    const id = await make({ legal: "ООО «Северный дом»" });
    const r = (await up(id, "obrazec.pdf")) as { ok: true; id: number };
    expect(await L.repo.podstavit(id, r.id, ["nazvanie"], { actor: ACTOR })).toEqual({ ok: false, error: "bad_pole" });   // совпало
    for (const bad of [[], "nomer", ["nomer", "nomer"], ["password"], [1], null, undefined, ["contract_no"]]) expect(await L.repo.podstavit(id, r.id, bad, { actor: ACTOR }), JSON.stringify(bad)).toEqual({ ok: false, error: "bad_pole" });
    expect(await card(id)).toMatchObject({ contract_no: null });
  });

  it("предупреждение: меняются реквизиты, а у партнёра уже есть оплаченные счета — УПД по ним изменятся", async () => {
    const a = await make({ legal: "Старое", inn: "7707083893", paid: true });
    const b = await make({ legal: "ООО «Северный дом»", inn: "7812345675", kpp: "781201001", paid: true });
    const c = await make({ legal: "Старое", inn: "7707083893" });
    await pg`update partners set ogrn = '1127812345671', address = '191002, г. Санкт-Петербург, ул. Ломоносова, д. 5, оф. 12' where id = ${b}`;
    for (const id of [a, b, c]) await up(id, "obrazec.pdf");
    expect((await first(a)).predupr).toEqual({ podpis: false, oplachennye: true });
    expect((await first(b)).predupr!.oplachennye).toBe(false);   // реквизиты те же, меняются только номер/дата договора
    expect((await first(c)).predupr!.oplachennye).toBe(false);   // оплаченных счетов нет
  });

  it("один и тот же файл второй раз не разбирается; после отклонения и после ошибки — можно снова", async () => {
    const id = await make();
    const body = PDF("повтор");
    let calls = 0;
    const counting: Razbornik = (f) => { calls++; return razbornikZaglushka(f); };
    const r1 = (await up(id, "a.pdf", body, counting)) as { ok: true; id: number };
    const r2 = await up(id, "a-copy.pdf", body, counting);
    expect(r2).toMatchObject({ ok: true, povtor: true, id: r1.id });
    expect([calls, await count(id)]).toEqual([1, 1]);
    expect(await L.repo.otklonit(id, r1.id, ACTOR)).toEqual({ ok: true });
    expect(await L.repo.otklonit(id, r1.id, ACTOR)).toEqual({ ok: false, error: "not_proposed" });
    const r3 = await up(id, "a.pdf", body, counting);
    expect(r3).toMatchObject({ ok: true, povtor: false });
    expect(calls).toBe(2);
    expect(await count(id)).toBe(2);
    expect((await pg`select count(*)::int as n from partner_contract_files where partner_id = ${id} and removed_at is null`)[0]!.n).toBe(1);   // живая строка одна
  });

  it("сбой модели: строка «ошибка» с понятным текстом, карточка цела, повторная загрузка возможна", async () => {
    const id = await make();
    const body = PDF("сбой");
    const r = await up(id, "boom.pdf", body, async () => { throw new RazborError("shlyuz", "Шлюз недоступен."); });
    expect(r).toMatchObject({ ok: true, status: "oshibka", error: "Шлюз недоступен." });
    const r2 = await up(id, "boom.pdf", body, async () => { throw new Error("секрет ИНН 7812345675 внутри"); });
    expect(r2).toMatchObject({ ok: true, status: "oshibka" });
    expect(JSON.stringify(r2)).not.toContain("7812345675");   // чужой текст ошибки на экран не идёт
    const f = await first(id);
    expect(f).toMatchObject({ status: "oshibka", stroki: null });
    expect(await card(id)).toMatchObject({ contract_no: null });
    expect(await up(id, "ok.pdf", body)).toMatchObject({ ok: true, status: "predlozheno" });
  });

  it("тип файла — по первым байтам; пустой, большой, чужой тип — отказ без записи", async () => {
    const id = await make();
    expect(await up(id, "x.pdf", Buffer.alloc(0))).toEqual({ ok: false, error: "bad_file" });
    expect(await up(id, "x.pdf", Buffer.from("MZ исполняемый"))).toEqual({ ok: false, error: "bad_type" });
    expect(await up(id, "x.pdf", Buffer.from("<html>%PDF-</html>"))).toEqual({ ok: false, error: "bad_type" });
    expect(await up(id, "x.pdf", Buffer.concat([Buffer.from("%PDF-"), Buffer.alloc(L.repo.MAX_BAJT)]))).toEqual({ ok: false, error: "too_big" });
    expect(await up(id, "p.png", PNG())).toMatchObject({ ok: true });
    expect((await pg`select mime from partner_contract_files where partner_id = ${id}`)[0]!.mime).toBe("image/png");
    expect(await count(id)).toBe(1);
    expect(await up(`${P}net-takogo`, "x.pdf")).toEqual({ ok: false, error: "not_found" });
  });

  it("потолки: 5 разборов на партнёра за сутки (и неудачные считаются)", async () => {
    const id = await make();
    for (let i = 0; i < 5; i++) expect((await up(id, `f${i}.pdf`)).ok).toBe(true);
    expect(await up(id, "f6.pdf")).toEqual({ ok: false, error: "rate_partner" });
    expect(await count(id)).toBe(5);
    const other = await make();
    expect((await up(other, "g.pdf")).ok).toBe(true);   // у другого партнёра свой счёт
  });

  it("убрать файл: тело обнуляется, строка остаётся, скачать нельзя; предложение ещё можно подставить", async () => {
    const id = await make();
    const r = (await up(id, "obrazec.pdf")) as { ok: true; id: number };
    expect((await L.repo.fayl(id, r.id))!.name).toBe("obrazec.pdf");
    expect(await L.repo.ubratFajl(id, r.id, ACTOR)).toEqual({ ok: true });
    expect(await L.repo.fayl(id, r.id)).toBeNull();
    expect(await L.repo.ubratFajl(id, r.id, ACTOR)).toEqual({ ok: false, error: "no_file" });
    expect(await first(id)).toMatchObject({ fileRemoved: true, status: "predlozheno" });
    expect(await L.repo.podstavit(id, r.id, ["nomer"], { actor: ACTOR })).toMatchObject({ ok: true });
    expect((await pg`select count(*)::int as n from admin_audit_log where partner_id = ${id} and action in ('partner.dogovor_zagruzka','partner.dogovor_ubran','partner.dogovor_podstavit')`)[0]!.n).toBe(3);
  });

  it("чужой партнёр: ни файла, ни подстановки, ни отклонения по чужому номеру разбора", async () => {
    const a = await make();
    const b = await make();
    const r = (await up(a, "obrazec.pdf")) as { ok: true; id: number };
    expect(await L.repo.fayl(b, r.id)).toBeNull();
    expect(await L.repo.podstavit(b, r.id, ["nomer"], { actor: ACTOR })).toEqual({ ok: false, error: "scan_not_found" });
    expect(await L.repo.otklonit(b, r.id, ACTOR)).toEqual({ ok: false, error: "scan_not_found" });
    expect(await L.repo.ubratFajl(b, r.id, ACTOR)).toEqual({ ok: false, error: "scan_not_found" });
    expect((await card(b)).contract_no).toBeNull();
  });

  it("оборванный разбор (завис дольше 3 минут) — на экране «ошибка», файл можно загрузить снова", async () => {
    const id = await make();
    const body = PDF("завис");
    await pg`insert into partner_contract_files (partner_id, file_name, mime, size_bytes, sha256, body, status, uploaded_at)
      values (${id}, 'z.pdf', 'application/pdf', ${body.length}, ${createHash("sha256").update(body).digest("hex")}, ${body}, 'razbor', now() - interval '10 minutes')`;
    expect(await first(id)).toMatchObject({ status: "oshibka", error: expect.stringContaining("прервался") });
    expect(await up(id, "z.pdf", body)).toMatchObject({ ok: true, povtor: false, status: "predlozheno" });
  });

  describe("ручки /api/admin/partners/{id}/dogovor", () => {
    const ctx = (id: string, scanId?: string) => ({ params: Promise.resolve({ id, ...(scanId ? { scanId } : {}) }) }) as never;
    const post = (id: string, body: Buffer, name: string, cookie: string | null = owner(), extra: Record<string, string> = {}) =>
      L.list.POST(new Request(`https://x.test/api/admin/partners/${id}/dogovor`, { method: "POST", body: new Uint8Array(body), headers: { "x-file-name": encodeURIComponent(name), ...(cookie ? { cookie } : {}), ...extra } }), ctx(id));
    const act = (id: string, scanId: number | string, body: unknown, cookie: string | null = owner(), extra: Record<string, string> = {}) =>
      L.scan.POST(new Request(`https://x.test/api/admin/partners/${id}/dogovor/${scanId}`, { method: "POST", body: JSON.stringify(body), headers: { "content-type": "application/json", ...(cookie ? { cookie } : {}), ...extra } }), ctx(id, String(scanId)));

    it("без входа админа — 404 на всё, ничего не записано", async () => {
      const id = await make();
      expect((await post(id, PDF(), "a.pdf", null)).status).toBe(404);
      expect((await L.list.GET(new Request("https://x.test/x"), ctx(id))).status).toBe(404);
      expect((await act(id, 1, { action: "otklonit" }, null)).status).toBe(404);
      expect((await L.scan.GET(new Request("https://x.test/x"), ctx(id, "1"))).status).toBe(404);
      expect(await count(id)).toBe(0);
    });
    it("чужой Origin — 403; кривые id и действия — 400/404", async () => {
      const id = await make();
      expect((await post(id, PDF(), "a.pdf", owner(), { origin: "https://evil.example" })).status).toBe(403);
      expect((await act(id, "abc", { action: "otklonit" })).status).toBe(404);
      expect((await act(id, 1, { action: "что-то" })).status).toBe(400);
      expect((await act(id, 999999, { action: "otklonit" })).status).toBe(404);
    });
    it("загрузка → список → «Подставить» → скачать; коды ответов", async () => {
      process.env.REMLAB_FAKE_AI = "1";
      const id = await make();
      const r = await post(id, PDF("ручка"), "Договор Северный дом.pdf");
      expect(r.status).toBe(200);
      const j = (await r.json()) as { id: number; status: string };
      expect(j.status).toBe("predlozheno");
      const list = (await (await L.list.GET(new Request("https://x.test/x", { headers: { cookie: owner() } }), ctx(id))).json()) as { faily: { stroki: unknown[] }[]; tekushchee: unknown };
      expect(list.faily[0]!.stroki).toHaveLength(8);
      const dl = await L.scan.GET(new Request("https://x.test/x", { headers: { cookie: owner() } }), ctx(id, String(j.id)));
      expect(dl.status).toBe(200);
      expect(dl.headers.get("content-type")).toBe("application/pdf");
      expect(dl.headers.get("content-disposition")).toContain("attachment");
      expect(dl.headers.get("x-content-type-options")).toBe("nosniff");
      expect(Buffer.from(await dl.arrayBuffer()).subarray(0, 5).toString()).toBe("%PDF-");
      expect((await act(id, j.id, { action: "podstavit", polya: ["inn"] })).status).toBe(200);
      expect((await act(id, j.id, { action: "podstavit", polya: ["kpp"] })).status).toBe(409);
      expect((await post(id, Buffer.from("мусор"), "a.pdf")).status).toBe(415);
      expect((await post(id, Buffer.alloc(0), "a.pdf")).status).toBe(400);
      const big = await L.list.POST(new Request(`https://x.test/x`, { method: "POST", body: "x", headers: { cookie: owner(), "content-length": String(L.repo.MAX_BAJT * 2) } }), ctx(id));
      expect(big.status).toBe(413);
      delete process.env.REMLAB_FAKE_AI;
    });
    it("боевой разбор без одобренного промпта: строка «ошибка», сказано почему, карточка цела", async () => {
      delete process.env.REMLAB_FAKE_AI;
      const id = await make();
      const j = (await (await post(id, PDF("без промпта"), "a.pdf")).json()) as { status: string; error: string };
      expect(j.status).toBe("oshibka");
      expect(j.error).toMatch(/не включён/);
      expect((await card(id)).contract_no).toBeNull();
    });
  });
});
