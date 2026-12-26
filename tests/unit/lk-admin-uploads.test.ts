import { describe, expect, it } from "vitest";
import { PER_PAGE, DEFAULT_QUERY, browserLabel, csvCell, fmtDateTime, isFiltered, parseQuery, shortId, toCsv, toParams } from "@/lib/admin/uploads-view";

// «Админ → Все загрузки» (кадры 5, 5б): разбор фильтров, подпись браузера, дата, выгрузка для Excel.

describe("фильтры из адреса", () => {
  it("пустой адрес — значения по умолчанию: всё время (админ видит ВСЁ, Z144 TG 6004), всё остальное «все», первая страница", () => {
    expect(parseQuery(new URLSearchParams())).toEqual(DEFAULT_QUERY);
    expect(DEFAULT_QUERY.period).toBe("all");
    expect(PER_PAGE).toBe(20);
  });

  it("незнакомые значения не доходят до базы: статус, период, активация, страница", () => {
    const q = parseQuery(new URLSearchParams("status=drop table&period=forever&act=maybe&page=-3"));
    expect(q).toMatchObject({ status: "all", period: "all", act: "all", page: 1 });
    expect(parseQuery(new URLSearchParams("page=2.5")).page).toBe(1);
    expect(parseQuery(new URLSearchParams("page=7")).page).toBe(7);
  });

  it("поиск обрезается пробелами и 40 знаками", () => {
    expect(parseQuery(new URLSearchParams("q=%20%20a9F3k2%20")).q).toBe("a9F3k2");
    expect(parseQuery(new URLSearchParams("q=" + "x".repeat(100))).q).toHaveLength(40);
  });

  it("туда и обратно: что равно умолчанию — в адрес не пишется", () => {
    expect(toParams(DEFAULT_QUERY).toString()).toBe("");
    const q = { ...DEFAULT_QUERY, q: "203.0.113", status: "failed" as const, partner: "none", act: "yes" as const, period: "today" as const, page: 3 };
    expect(parseQuery(toParams(q))).toEqual(q);
    expect(toParams(q, false).has("page")).toBe(false);
  });

  it("isFiltered: страница и умолчания — не фильтр, поиск и статус — фильтр", () => {
    expect(isFiltered({ ...DEFAULT_QUERY, page: 4 })).toBe(false);
    expect(isFiltered({ ...DEFAULT_QUERY, q: "a" })).toBe(true);
    expect(isFiltered({ ...DEFAULT_QUERY, period: "30d" })).toBe(true);
  });
});

describe("подписи", () => {
  it("номер — первые 6 знаков", () => {
    expect(shortId("a9F3k2QwErTyUiOpAsDfGh")).toBe("a9F3k2");
  });

  it("дата — «23 дек, 14:20» по Лондону (зимой он равен UTC, летом на час впереди)", () => {
    expect(fmtDateTime("2026-12-23T14:20:00Z")).toBe("23 дек, 14:20");
    expect(fmtDateTime("2026-07-01T08:05:00Z")).toBe("1 июл, 09:05");
    expect(fmtDateTime("2026-11-20T09:12:30Z")).toBe("20 ноя, 09:12");
  });
});

describe("браузер из User-Agent", () => {
  const ua = {
    chromeWin: "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    edgeWin: "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.2903.70",
    safariIphone: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1",
    chromeAndroid: "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
    firefoxMac: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:133.0) Gecko/20100101 Firefox/133.0",
    chromeIos: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/131.0.6778.73 Mobile/15E148 Safari/604.1",
    safariMac: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15",
  };

  it("узнаёт основные браузеры и системы, как в кадре 5", () => {
    expect(browserLabel(ua.chromeWin)).toBe("Chrome 131 · Windows");
    expect(browserLabel(ua.edgeWin)).toBe("Edge 131 · Windows");
    expect(browserLabel(ua.safariIphone)).toBe("Safari 18 · iPhone");
    expect(browserLabel(ua.chromeAndroid)).toBe("Chrome 131 · Android");
    expect(browserLabel(ua.firefoxMac)).toBe("Firefox 133 · Mac");
    expect(browserLabel(ua.chromeIos)).toBe("Chrome 131 · iPhone");
    expect(browserLabel(ua.safariMac)).toBe("Safari 18 · Mac");
  });

  it("пусто — прочерк (null); незнакомое — «Другой браузер», а не кусок чужой строки", () => {
    expect(browserLabel(null)).toBeNull();
    expect(browserLabel("   ")).toBeNull();
    expect(browserLabel("curl/8.5.0")).toBe("Другой браузер");
    expect(browserLabel("<script>alert(1)</script>")).toBe("Другой браузер");
  });
});

describe("выгрузка для Excel", () => {
  it("текст, похожий на формулу, получает апостроф; кавычки и «;» экранируются", () => {
    expect(csvCell("=HYPERLINK(\"http://x\")")).toBe("\"'=HYPERLINK(\"\"http://x\"\")\"");
    expect(csvCell("+7 999")).toBe("'+7 999");
    expect(csvCell("-1")).toBe("'-1");
    expect(csvCell("@cmd")).toBe("'@cmd");
    expect(csvCell("Дом; Ремонт")).toBe("\"Дом; Ремонт\"");
    expect(csvCell(null)).toBe("");
    expect(csvCell(42)).toBe("42");
    expect(csvCell("Квартиры 24")).toBe("Квартиры 24");
  });

  it("файл: метка UTF-8, разделитель «;», строки через CRLF", () => {
    const csv = toCsv(["Дата", "Номер"], [["23 дек, 14:20", "a9F3k2"], ["1 июл, 09:05", null]]);
    expect(csv.startsWith("\ufeffДата;Номер\r\n")).toBe(true);
    expect(csv.split("\r\n")).toEqual(["\ufeffДата;Номер", "23 дек, 14:20;a9F3k2", "1 июл, 09:05;", ""]);
  });
});
