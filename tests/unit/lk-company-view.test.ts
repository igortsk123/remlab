import { describe, expect, it } from "vitest";
import { LK_ITEMS, lkItemsFor } from "@/components/lk/menu";
import { checkCompany, cleanAddress, cleanStaffName, companyMissing, ogrnValid } from "@/lib/lk/company-view";

// «Компания» партнёра (Z139): проверки реквизитов без базы. Настоящие номера: ИНН 7707083893 и ОГРН 1027700132195 — организация (10/13),
// ИНН 420221376189 и ОГРНИП 325420500121439 — ИП (12/15).
const ORG = { name: "ООО «Ромашка»", inn: "7707083893", kpp: "770701001", ogrn: "1027700132195", address: "117997, г. Москва, ул. Вавилова, д. 19" };
const IP = { name: "ИП Шубина Ю. А.", inn: "420221376189", kpp: "", ogrn: "325420500121439", address: "652780, Кемеровская обл., г. Гурьевск, ул. Кирова, 59" };

describe("ОГРН: контрольная цифра", () => {
  it("настоящие проходят, с одной изменённой цифрой — нет; длина только 13 или 15", () => {
    expect(ogrnValid("1027700132195")).toBe(true);
    expect(ogrnValid("325420500121439")).toBe(true);
    expect(ogrnValid("1027700132196")).toBe(false);
    expect(ogrnValid("325420500121438")).toBe(false);
    for (const bad of ["", "102770013219", "10277001321950", "abc", "1027700132195 "]) expect(ogrnValid(bad)).toBe(false);
  });
});

describe("реквизиты компании", () => {
  it("организация и ИП проходят; пробелы в номерах не мешают; пустые КПП/ОГРН/адрес — допустимы (экран скажет, чего не хватает)", () => {
    expect(checkCompany(ORG)).toEqual({ ok: true, company: ORG });
    expect(checkCompany(IP)).toEqual({ ok: true, company: IP });
    expect(checkCompany({ ...ORG, inn: "7707 083 893", ogrn: "1027700 132195" })).toEqual({ ok: true, company: ORG });
    expect(checkCompany({ name: ORG.name, inn: ORG.inn })).toEqual({ ok: true, company: { name: ORG.name, inn: ORG.inn, kpp: "", ogrn: "", address: "" } });
  });

  it("первая ошибка — по порядку полей: название, ИНН, КПП, ОГРН, адрес", () => {
    expect(checkCompany({ ...ORG, name: "" })).toEqual({ ok: false, error: "bad_name" });
    expect(checkCompany({ ...ORG, inn: "7707083894" })).toEqual({ ok: false, error: "bad_inn" });
    expect(checkCompany({ ...ORG, kpp: "12345" })).toEqual({ ok: false, error: "bad_kpp" });
    expect(checkCompany({ ...IP, kpp: "770701001" })).toEqual({ ok: false, error: "bad_kpp" });         // КПП у ИП не бывает
    expect(checkCompany({ ...ORG, ogrn: "1027700132196" })).toEqual({ ok: false, error: "bad_ogrn" });
    expect(checkCompany({ ...ORG, ogrn: IP.ogrn })).toEqual({ ok: false, error: "bad_ogrn" });          // ОГРНИП у организации — не тот вид
    expect(checkCompany({ ...IP, ogrn: ORG.ogrn })).toEqual({ ok: false, error: "bad_ogrn" });
    expect(checkCompany({ ...ORG, address: "ул" })).toEqual({ ok: false, error: "bad_address" });
    expect(checkCompany({ ...ORG, address: "а".repeat(301) })).toEqual({ ok: false, error: "bad_address" });
    expect(checkCompany({ ...ORG, address: "<b>x</b> дом 5" })).toEqual({ ok: false, error: "bad_address" });
    expect(checkCompany(null)).toEqual({ ok: false, error: "bad_name" });
  });

  it("чего не хватает для счёта и УПД: у организации нужен и КПП, у ИП — нет", () => {
    expect(companyMissing({})).toEqual(["название", "ИНН", "ОГРН", "юридический адрес"]);
    expect(companyMissing({ name: "x", inn: ORG.inn })).toEqual(["КПП", "ОГРН", "юридический адрес"]);
    expect(companyMissing({ name: "x", inn: IP.inn, ogrn: IP.ogrn, address: IP.address })).toEqual([]);
    expect(companyMissing(ORG)).toEqual([]);
    // адрес для УПД: индекс и регион нужны (тот же разбор, что в окне «УПД» в «Админ») — иначе экран «Компания» говорил бы «всё заполнено», а выгрузка отказывала
    expect(companyMissing({ ...ORG, address: "г. Кемерово, пр. Советский, 10" })).toEqual(["индекс в начале адреса (6 цифр)"]);
    expect(companyMissing({ ...ORG, address: "650000, г. Кемерово, пр. Советский, 10" })).toEqual(["регион в адресе (например «Кемеровская область»)"]);
    expect(companyMissing({ ...ORG, address: "650000, Кемеровская область - Кузбасс, г. Кемерово, пр. Советский, 10" })).toEqual([]);
  });
});

describe("поля сотрудника", () => {
  it("имя: пусто — без имени; до 60 знаков; значки и не-строка — ошибка", () => {
    expect(cleanStaffName(undefined)).toBeNull();
    expect(cleanStaffName("  ")).toBeNull();
    expect(cleanStaffName(" Анна  К. ")).toBe("Анна К.");
    expect(cleanStaffName("а".repeat(61))).toBeUndefined();
    expect(cleanStaffName("<b>")).toBeUndefined();
    expect(cleanStaffName(5)).toBeUndefined();
  });
  it("адрес: пробелы сжимаются", () => {
    expect(cleanAddress("  г.  Москва,   ул. Тверская 1 ")).toBe("г. Москва, ул. Тверская 1");
  });
});

describe("меню кабинета", () => {
  it("«Компания» — администратору (и когда роль неизвестна), бухгалтеру её нет; остальные пункты те же", () => {
    const names = (r: "admin" | "accountant" | undefined) => lkItemsFor(r).map((i) => i.label);
    expect(names("admin")).toContain("Компания");
    expect(names(undefined)).toContain("Компания");
    expect(names("accountant")).not.toContain("Компания");
    expect(names("accountant")).toEqual(LK_ITEMS.filter((i) => i.label !== "Компания").map((i) => i.label));
    expect(LK_ITEMS.find((i) => i.label === "Компания")?.href).toBe("/lk/kompaniya");
  });
});
