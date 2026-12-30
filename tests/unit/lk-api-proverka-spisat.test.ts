// Z177-q19 (У3): чистая логика окна «Спишет 1 планировку» — номер на файл, «уже отправляли», окно по режиму, слово, защита от двойного нажатия, договор С2.
import { describe, expect, it } from "vitest";
import {
  Nomera, fileKey, nomerGoden, okno, razmer, slovoVerno, mozhnoDa, nachalo, shag, podskazka,
  zaprosPodtverzhdeniya, zagolovkiSpisaniya, oshibkaSpisaniya, SLOVO_SERVER, type Hod,
} from "@/lib/lk/api-proverka-spisat";

const F = { name: "plan.jpg", size: 870_000, lastModified: 1_767_000_000_000 };
const G = { ...F, name: "plan2.jpg" };
const fixed = () => new Nomera(() => new Date(2026, 11, 30, 14, 5), () => "ab12");

describe("номер заказа — один на файл", () => {
  it("номер по умолчанию стабилен для того же файла и разный для разных", () => {
    const n = fixed();
    const a = n.nomer(F, "");
    expect(a).toBe("proverka-1230-1405-ab12");
    expect(n.nomer(F, "  ")).toBe(a);
    let i = 0; const m = new Nomera(() => new Date(2026, 11, 30, 14, 5), () => `r${++i}`);   // случайная часть каждый раз новая
    const b = m.nomer(F, "");
    expect(m.nomer(F, "")).toBe(b);
    expect(m.nomer(G, "")).not.toBe(b);
    expect(nomerGoden(a) && nomerGoden("ok_1.2:3-4")).toBe(true);
    expect(nomerGoden("a b") || nomerGoden("x".repeat(81))).toBe(false);   // как REF_RE С2
  });
  it("введённый номер важнее и обрезается", () => {
    expect(fixed().nomer(F, "  my-ref-1 ")).toBe("my-ref-1");
  });
  it("ключ файла различает размер и время изменения", () => {
    expect(fileKey(F)).not.toBe(fileKey({ ...F, size: F.size + 1 }));
    expect(fileKey(F)).not.toBe(fileKey({ ...F, lastModified: 1 }));
  });
});

describe("«этот файл уже отправляли»", () => {
  it("предупреждает только при другом номере и только после приёма", () => {
    const n = fixed();
    expect(n.uzhe(F, "r1")).toBeNull();
    n.zapomnit(F, "r1");
    expect(n.uzhe(F, "r1")).toBeNull();          // тем же номером — тот же заказ, не второй
    expect(n.uzhe(F, "r2")).toBe("r1");
    expect(n.uzhe(G, "r2")).toBeNull();          // другой файл
    n.zapomnit(F, "r1");
    n.zapomnit(F, "r2");
    expect(n.uzhe(F, "r2")).toBe("r1");
    expect(n.uzhe(F, "r1")).toBe("r2");
  });
});

describe("окно", () => {
  it("тест: warn.test с числами до → после, без флажка и слова", () => {
    const o = okno({ op: "plans.post", mode: "test", ostatok: 5, ref: "r1", file: F });
    expect(o.tekst).toEqual({ key: "warn.test", vars: { n: 5, m: 4 } });
    expect(o.flazhok).toBeNull();
    expect(o.slovo).toBeNull();
    expect(o.knopka.key).toBe("warn.confirm");
    expect(o.fajl).toEqual({ key: "warn.file", vars: { name: "plan.jpg", size: "850 КБ", ref: "r1" } });
  });
  it("рабочий: warn.live + флажок + слово", () => {
    const o = okno({ op: "plans.post", mode: "live", ostatok: 1 });
    expect(o.tekst).toEqual({ key: "warn.live", vars: { n: 1, m: 0 } });
    expect(o.flazhok?.key).toBe("warn.live.check");
    expect(o.slovo?.key).toBe("warn.live.type");
  });
  it("остаток неизвестен — без чисел; ноль не уходит в минус", () => {
    expect(okno({ op: "plans.post", mode: "test", ostatok: null }).tekst.vars).toBeUndefined();
    expect(okno({ op: "plans.post", mode: "test", ostatok: 0 }).tekst.vars).toEqual({ n: 0, m: 0 });
  });
  it("продление: warn.extend и «Да, продлить», без строки файла и «уже отправляли»", () => {
    const o = okno({ op: "plan.extend", mode: "test", ostatok: 3, ref: "r9", srokDo: "30.12.2027", uzhe: "r1", file: F });
    expect(o.tekst).toEqual({ key: "warn.extend", vars: { ref: "r9", date: "30.12.2027" } });
    expect(o.knopka.key).toBe("warn.confirm.extend");
    expect(o.preduprezhdenie).toBeNull();
    expect(o.fajl).toBeNull();
  });
  it("загрузка уже отправленного файла — warn.twice с прежним номером", () => {
    expect(okno({ op: "plans.post", mode: "test", ostatok: 3, uzhe: "r1" }).preduprezhdenie).toEqual({ key: "warn.twice", vars: { ref: "r1" } });
  });
  it("размер файла", () => {
    expect(razmer(100)).toBe("1 КБ");
    expect(razmer(2.3 * 1024 * 1024)).toBe("2,3 МБ");
  });
});

describe("слово и кнопка «Да»", () => {
  it("слово — на языке экрана, без регистра и пробелов по краям", () => {
    expect(slovoVerno(" списать ", "ru")).toBe(true);
    expect(slovoVerno("deduct", "en")).toBe(true);
    expect(slovoVerno("СПИСАТЬ", "en")).toBe(false);
    expect(slovoVerno("СПИСАТ", "ru")).toBe(false);
  });
  it("рабочий режим: нужны и флажок, и слово; тест — сразу", () => {
    const h: Hod = { faza: "okno", flazhok: false, slovo: "" };
    expect(mozhnoDa(h, "test", "ru")).toBe(true);
    expect(mozhnoDa(h, "live", "ru")).toBe(false);
    expect(mozhnoDa({ ...h, flazhok: true }, "live", "ru")).toBe(false);
    expect(mozhnoDa({ ...h, slovo: "СПИСАТЬ" }, "live", "ru")).toBe(false);
    expect(mozhnoDa({ ...h, flazhok: true, slovo: "списать" }, "live", "ru")).toBe(true);
    expect(mozhnoDa({ ...h, faza: "zakryto" }, "test", "ru")).toBe(false);
  });
});

describe("ход и защита от двойного нажатия", () => {
  const da = { k: "da", mode: "test", lang: "ru" } as const;
  it("второе «Да» во время запроса ничего не меняет", () => {
    let h = shag(nachalo(), { k: "otkryt" });
    h = shag(h, da);
    expect(h.faza).toBe("podtverzhdaem");
    expect(shag(h, da)).toBe(h);
    h = shag(h, { k: "nonce" });
    expect(h.faza).toBe("otpravlyaem");
    expect(shag(h, da)).toBe(h);
    expect(shag(h, { k: "otmena" })).toBe(h);   // запрос ушёл — отменить нельзя
    expect(podskazka(h, false)?.key).toBe("warn.sending");
    expect(podskazka(h, true)?.key).toBe("warn.double");
    h = shag(h, { k: "otvet" });
    expect(h).toEqual(nachalo());
    expect(podskazka(h, true)).toBeNull();
  });
  it("рабочий: без слова «Да» не уходит; после ответа флажок и слово сброшены", () => {
    const live = { k: "da", mode: "live", lang: "ru" } as const;
    let h = shag(nachalo(), { k: "otkryt" });
    expect(shag(h, live)).toBe(h);
    h = shag(shag(h, { k: "flazhok", on: true }), { k: "slovo", v: "списать" });
    h = shag(h, live);
    expect(h.faza).toBe("podtverzhdaem");
    expect(shag(h, { k: "slovo", v: "x" })).toBe(h);   // во время запроса поле не меняется
    expect(shag(h, { k: "sboj" })).toEqual(nachalo());
  });
  it("лишние события вне своей фазы игнорируются", () => {
    const z = nachalo();
    expect(shag(z, { k: "nonce" })).toBe(z);
    expect(shag(z, { k: "otvet" })).toBe(z);
    expect(shag(z, { k: "flazhok", on: true })).toBe(z);
    const o = shag(z, { k: "otkryt" });
    expect(shag(o, { k: "otkryt" })).toBe(o);
    expect(shag(o, { k: "otmena" })).toEqual(nachalo());
  });
});

describe("договор С2", () => {
  it("запрос подтверждения: op и ref в адресе, слово сервера только в рабочем", () => {
    const t = zaprosPodtverzhdeniya({ op: "plans.post", ref: "r 1", mode: "test" });
    expect(t.url).toBe("/api/lk/api-proverka/confirm?op=plans.post&ref=r+1");
    expect(t.init.method).toBe("POST");
    expect(t.init.body).toBe("{}");
    const l = zaprosPodtverzhdeniya({ op: "plan.extend", ref: "r1", mode: "live", p: "test-co" });
    expect(l.url).toBe("/api/lk/api-proverka/confirm?op=plan.extend&ref=r1&p=test-co");
    expect(JSON.parse(String(l.init.body))).toEqual({ slovo: SLOVO_SERVER });
    expect(SLOVO_SERVER).toBe("СПИСАТЬ");
  });
  it("nonce → два заголовка; required:false → без заголовков", () => {
    expect(zagolovkiSpisaniya(200, { nonce: "n1", expiresInSec: 120 }, "r1")).toEqual({ ok: true, headers: { "x-proverka-confirm": "n1", "x-proverka-ref": "r1" } });
    expect(zagolovkiSpisaniya(200, { required: false }, "r1")).toEqual({ ok: true, headers: {} });
  });
  it("пустой nonce или отказ — не отправляем", () => {
    expect(zagolovkiSpisaniya(200, { nonce: "" }, "r1").ok).toBe(false);
    expect(zagolovkiSpisaniya(200, null, "r1")).toEqual({ ok: false, oshibka: { key: "err.unknown" } });
    expect(zagolovkiSpisaniya(403, { error: "read_only" }, "r1")).toEqual({ ok: false, oshibka: { key: "err.read_only" } });
    expect(zagolovkiSpisaniya(400, { error: "slovo_required" }, "r1")).toEqual({ ok: false, oshibka: { key: "warn.live.type" } });
  });
  it("отказы списания → свои ключи; прочее — общим подсказкам (null)", () => {
    expect(oshibkaSpisaniya(409, "confirm_required")).toEqual({ key: "err.confirm" });
    expect(oshibkaSpisaniya(409, "confirm_used")).toEqual({ key: "err.confirm" });
    expect(oshibkaSpisaniya(409, "not_ready")).toBeNull();
    expect(oshibkaSpisaniya(403, "forbidden")).toBeNull();
    expect(oshibkaSpisaniya(429, "rate")).toBeNull();
    expect(oshibkaSpisaniya(500, undefined)).toBeNull();
  });
});
