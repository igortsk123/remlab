import { describe, expect, it } from "vitest";
import { POLYA, dataOk, innOk, kppOk, ogrnOk, razobrat, sravnit, type Tekushchee } from "@/lib/partner/dogovor-polya";

// Проверки полей договора (Z179): всё решает код, модель — нет. Значения — известные настоящие реквизиты крупных организаций и вымышленные с верной суммой.

const TODAY = "2026-12-28";

describe("ИНН", () => {
  it("10 знаков с верной контрольной цифрой", () => {
    expect(innOk("7707083893")).toBe(true);   // ПАО Сбербанк
    expect(innOk("7812345675")).toBe(true);   // вымышленный образец пробы
  });
  it("12 знаков с двумя верными контрольными", () => {
    expect(innOk("420221376189")).toBe(true);
    expect(innOk("500100732259")).toBe(true);
  });
  it("не проходит: одна цифра не та, не та длина, буквы, пусто", () => {
    for (const v of ["7707083894", "7707083", "77070838931", "420221376188", "42022137618", "77O7083893", "", "0000000000"]) expect(innOk(v), v).toBe(v === "0000000000");
  });
});

describe("КПП, ОГРН, дата", () => {
  it("КПП — ровно 9 цифр", () => {
    expect(kppOk("770701001")).toBe(true);
    for (const v of ["77070100", "7707010011", "77070100A", ""]) expect(kppOk(v), v).toBe(false);
  });
  it("ОГРН 13 знаков и ОГРНИП 15 знаков с контрольной цифрой", () => {
    expect(ogrnOk("1027700132195")).toBe(true);   // ПАО Сбербанк
    expect(ogrnOk("304500116000157")).toBe(true);   // образец ОГРНИП
    expect(ogrnOk("1027700132196")).toBe(false);
    expect(ogrnOk("304500116000158")).toBe(false);
    expect(ogrnOk("102770013219")).toBe(false);
  });
  it("дата: настоящий день, не из будущего, не раньше 2000", () => {
    expect(dataOk("2026-12-10", TODAY)).toBe(true);
    expect(dataOk("2026-12-28", TODAY)).toBe(true);
    for (const v of ["2026-02-30", "2026-12-29", "1999-12-31", "10.12.2026", "2026-1-5", ""]) expect(dataOk(v, TODAY), v).toBe(false);
  });
});

const ev = (value: unknown, extra: Record<string, unknown> = {}) => ({ value, evidence: "цитата", stranica: 1, uverennost: "vysokaya", ...extra });
const ZAKAZCHIK = {
  nomer: ev("№ РЛ-17/2026"), data: ev("2026-12-10"), nazvanie: ev("ООО «Северный дом»"), inn: ev("7812 345 675"), kpp: ev("781201001"), ogrn: ev("1127812345671"),
  adres: ev("191002, г. Санкт-Петербург, ул. Ломоносова, д. 5"), podpisant_dolzhnost: ev("Генеральный директор", { stranica: 3 }), podpisant_fio: ev("Петров Пётр Петрович", { stranica: 3 }), podpisan: "da",
};
const ogrn13 = (b: string) => b + String(Number(BigInt(b) % 11n % 10n));

describe("razobrat: ответ модели → проверенное предложение", () => {
  it("хороший ответ: поля очищены (№ снят, пробелы в ИНН убраны), ошибок нет, подписант собран из должности и ФИО", () => {
    const p = razobrat(ZAKAZCHIK, TODAY);
    expect(p.podpisan).toBe("da");
    expect(p.polya.nomer.value).toBe("РЛ-17/2026");
    expect(p.polya.inn.value).toBe("7812345675");
    expect(p.polya.podpisant).toMatchObject({ value: "Генеральный директор, Петров Пётр Петрович", stranica: 3 });
    expect(POLYA.map((k) => p.polya[k].problema)).toEqual(POLYA.map(() => null));
  });
  it("плохие значения помечаются, а не пропускаются: ИНН/ОГРН/КПП/дата", () => {
    const p = razobrat({ ...ZAKAZCHIK, inn: ev("7812345676"), ogrn: ev("1127812345670"), kpp: ev("78120100"), data: ev("2026-02-30") }, TODAY);
    expect(p.polya.inn.problema).toMatch(/ИНН/);
    expect(p.polya.ogrn.problema).toMatch(/ОГРН/);
    expect(p.polya.kpp.problema).toMatch(/9 цифр/);
    expect(p.polya.data.problema).toMatch(/Дата/);
  });
  it("перекрёстно: у ИП (12 знаков) КПП не бывает; длина ОГРН соответствует ИНН", () => {
    const ip = razobrat({ ...ZAKAZCHIK, inn: ev("420221376189"), kpp: ev("781201001"), ogrn: ev(ogrn13("112781234567")) }, TODAY);
    expect(ip.polya.kpp.problema).toMatch(/ИП/);
    expect(ip.polya.ogrn.problema).toMatch(/15/);
    const org = razobrat({ ...ZAKAZCHIK, ogrn: ev("304500116000157") }, TODAY);
    expect(org.polya.ogrn.problema).toMatch(/13/);
  });
  it("мусор вместо ответа не роняет: всё «не найдено», подпись «не видно»", () => {
    for (const raw of [null, undefined, "строка", 42, [], { nomer: "РЛ-1" }, { inn: { value: 7812345675 } }, { podpisan: "может быть" }]) {
      const p = razobrat(raw, TODAY);
      expect(p.podpisan).toBe("ne_vidno");
      expect(POLYA.every((k) => p.polya[k].value === null || typeof p.polya[k].value === "string")).toBe(true);
    }
    expect(razobrat({ inn: { value: 7812345675 } }, TODAY).polya.inn.value).toBeNull();   // число вместо строки — не значение
  });
  it("подсунутое в договоре не проходит: скобки и управляющие знаки убираются, длина ограничена", () => {
    const p = razobrat({ nazvanie: ev("<script>alert(1)</script>ООО\u0000 «Х»"), adres: ev("а".repeat(900)), nomer: ev("x".repeat(80)) }, TODAY);
    expect(p.polya.nazvanie.value).toBe("script alert(1) /script ООО «Х»");
    expect(p.polya.nazvanie.value).not.toMatch(/[<>\u0000]/);
    expect(p.polya.adres.value!.length).toBe(400);
    expect(p.polya.nomer.value!.length).toBe(40);
  });
  it("нет значения — уверенность «net», проблемы нет; стр. вне 1..999 отбрасывается", () => {
    const p = razobrat({ kpp: { value: null, evidence: "x", stranica: 5000, uverennost: "vysokaya" } }, TODAY);
    expect(p.polya.kpp).toMatchObject({ value: null, uverennost: "net", problema: null, stranica: null });
  });
});

describe("sravnit: «было → станет»", () => {
  const NOW: Tekushchee = { nomer: null, data: null, nazvanie: "ООО «Северный дом»", inn: "7812345675", kpp: "123456789", ogrn: null, adres: null, podpisant: null };
  it("статусы: изменить (с галочкой), совпало (регистр и пробелы не важны), нет, ошибка (без галочки)", () => {
    const p = razobrat({ ...ZAKAZCHIK, nazvanie: ev("ооо  «северный ДОМ»"), kpp: ev("78120100"), ogrn: { value: null } }, TODAY);
    const s = Object.fromEntries(sravnit(p, NOW).map((x) => [x.pole, x]));
    expect(s.nomer).toMatchObject({ status: "izmenit", bylo: null, stanet: "РЛ-17/2026", galochka: true });
    expect(s.nazvanie).toMatchObject({ status: "sovpalo", galochka: false });
    expect(s.inn).toMatchObject({ status: "sovpalo", galochka: false });
    expect(s.kpp).toMatchObject({ status: "oshibka", galochka: false });
    expect(s.ogrn).toMatchObject({ status: "net", galochka: false });
  });
  it("ИНН «было» с пробелами всё равно считается тем же", () => {
    const p = razobrat(ZAKAZCHIK, TODAY);
    expect(sravnit(p, { ...NOW, inn: "7812 345 675" }).find((x) => x.pole === "inn")!.status).toBe("sovpalo");
  });
});
