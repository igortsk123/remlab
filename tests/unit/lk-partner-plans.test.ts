import { describe, expect, it } from "vitest";
import { DEFAULT_QUERY, FILTER_LABEL, LABEL_MAX, STATUS_LABEL, cleanLabel, daysWord, fmtCreated, fmtDate, fmtStamp, isFiltered, leftText, parseQuery, shortId, toParams } from "@/lib/lk/plans-view";

// Экран «Задания» кабинета партнёра — чистые функции (T-20261223-lk-dizajn, правки 2 и 3 владельца, TG 5225): подписи, фильтры, «Ваш номер», срок тура словами.

describe("«Номер задания» и подписи", () => {
  it("номер задания — первые 6 знаков нашего номера; слова статусов — по макету", () => {
    expect(shortId("a9F3k2Zq81LmPx0RtUvWyB")).toBe("a9F3k2");
    expect(STATUS_LABEL).toMatchObject({ done: "Готово", running: "В работе", queued: "В очереди", failed: "Ошибка", expired: "Истёк срок", revoked: "Снято" });
  });
});

describe("DEF-2812-006: одно слово на одно состояние в обоих кабинетах", () => {
  it("«идёт чтение» везде «В работе»: кабинет партнёра (подпись и фильтр) и «Админ» совпадают", async () => {
    const admin = await import("@/lib/admin/uploads-view");
    expect(STATUS_LABEL.running).toBe("В работе");
    expect(FILTER_LABEL.busy).toBe(STATUS_LABEL.running);
    expect(admin.STATUS_LABEL.running).toBe(STATUS_LABEL.running);
    for (const k of ["done", "queued", "failed", "cancelled", "expired"] as const) expect(admin.STATUS_LABEL[k]).toBe(STATUS_LABEL[k]);
  });
});

describe("«Ваш номер»", () => {
  it("лишние пробелы и переносы сжимаются; пусто → null (вернуть номер из API)", () => {
    expect(cleanLabel("  заказ   7714 ")).toBe("заказ 7714");
    expect(cleanLabel("a\nb")).toBe("a b");
    expect(cleanLabel("   ")).toBeNull();
    expect(cleanLabel("")).toBeNull();
    expect(cleanLabel(null)).toBeNull();
  });
  it("не строка, длиннее 64, знаки < > и управляющие — отказ (undefined)", () => {
    expect(cleanLabel(7714)).toBeUndefined();
    expect(cleanLabel(undefined)).toBeUndefined();
    expect(cleanLabel("x".repeat(LABEL_MAX))).toBe("x".repeat(LABEL_MAX));
    expect(cleanLabel("x".repeat(LABEL_MAX + 1))).toBeUndefined();
    expect(cleanLabel("<b>1</b>")).toBeUndefined();
    expect(cleanLabel("a\u0000b")).toBeUndefined();
  });
});

describe("срок тура словами", () => {
  it("склонение: 1 день, 2 дня, 5 дней, 11 дней, 21 день, 22 дня, 111 дней", () => {
    const w = (n: number) => `${n} ${daysWord(n)}`;
    expect([1, 2, 4, 5, 11, 12, 14, 20, 21, 22, 25, 101, 111].map(w)).toEqual([
      "1 день", "2 дня", "4 дня", "5 дней", "11 дней", "12 дней", "14 дней", "20 дней", "21 день", "22 дня", "25 дней", "101 день", "111 дней",
    ]);
  });
  it("«осталось N дней» / «остался 1 день» / «срок вышел»; не готовое — пусто", () => {
    expect(leftText(28)).toBe("осталось 28 дней");
    expect(leftText(22)).toBe("осталось 22 дня");
    expect(leftText(21)).toBe("остался 21 день");
    expect(leftText(11)).toBe("осталось 11 дней");
    expect(leftText(1)).toBe("остался 1 день");
    expect(leftText(0)).toBe("срок вышел");
    expect(leftText(-3)).toBe("срок вышел");
    expect(leftText(null)).toBeNull();
  });
  it("даты — один вид, как в «Админе», по Москве: «22 янв 2027», «23 дек, 14:20»; в 22:30 UTC уже следующий день", () => {
    expect(fmtDate("2027-01-22T10:00:00Z")).toBe("22 янв 2027");
    expect(fmtDate("2026-12-31T22:30:00Z")).toBe("1 янв 2027");
    expect(fmtCreated("2026-12-23T11:20:00Z")).toBe("23 дек, 14:20");
    expect(fmtStamp("2026-12-24T16:32:00Z")).toBe("24 дек 2026, 19:32");
    expect(fmtCreated("2026-05-09T09:05:00Z")).toBe("9 мая, 12:05");
  });
});

describe("разбор адреса экрана", () => {
  it("незнакомое значение — по умолчанию; поиск обрезается до 40 знаков; страница — целое ≥ 1", () => {
    expect(parseQuery(new URLSearchParams("status=lol&page=-3&q=%20x%20"))).toEqual({ filter: "all", q: "x", page: 1 });
    expect(parseQuery(new URLSearchParams("status=busy&page=3&q=" + "z".repeat(60)))).toEqual({ filter: "busy", q: "z".repeat(40), page: 3 });
    expect(parseQuery(new URLSearchParams("page=1.5")).page).toBe(1);
  });
  it("то, что равно умолчанию, в адрес не пишем; «фильтры включены» — только при статусе или поиске", () => {
    expect(toParams(DEFAULT_QUERY).toString()).toBe("");
    expect(toParams({ filter: "failed", q: "a b", page: 2 }).toString()).toBe("status=failed&q=a+b&page=2");
    expect(isFiltered(DEFAULT_QUERY)).toBe(false);
    expect(isFiltered({ ...DEFAULT_QUERY, page: 4 })).toBe(false);
    expect(isFiltered({ ...DEFAULT_QUERY, q: "7" })).toBe(true);
  });
});
