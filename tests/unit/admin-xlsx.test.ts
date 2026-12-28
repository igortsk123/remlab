// «Выгрузить в Excel» — настоящий .xlsx (Z144, TG 6338): zip читается, части на месте, CRC верный, шапка/ширина/даты/фильтр/закрепление есть, чужой текст не формула.
import { readFileSync } from "node:fs";
import { inflateRawSync } from "node:zlib";
import { describe, expect, it } from "vitest";
import { buildXlsx, colName, crc32, excelDate } from "@/lib/admin/xlsx";

/** Читает zip по центральному каталогу, как Excel: имя → разжатые байты (и сверяет CRC). */
function unzip(buf: Buffer): Record<string, string> {
  const end = buf.lastIndexOf(Buffer.from([0x50, 0x4b, 0x05, 0x06]));
  expect(end).toBeGreaterThan(0);
  const n = buf.readUInt16LE(end + 10);
  let p = buf.readUInt32LE(end + 16);
  const out: Record<string, string> = {};
  for (let i = 0; i < n; i++) {
    expect(buf.readUInt32LE(p)).toBe(0x02014b50);
    const method = buf.readUInt16LE(p + 10), crc = buf.readUInt32LE(p + 16), csize = buf.readUInt32LE(p + 20), size = buf.readUInt32LE(p + 24);
    const nl = buf.readUInt16LE(p + 28), el = buf.readUInt16LE(p + 30), cl = buf.readUInt16LE(p + 32), off = buf.readUInt32LE(p + 42);
    const name = buf.subarray(p + 46, p + 46 + nl).toString("utf8");
    const ln = buf.readUInt16LE(off + 26), le = buf.readUInt16LE(off + 28);
    const data = buf.subarray(off + 30 + ln + le, off + 30 + ln + le + csize);
    const raw = method === 8 ? inflateRawSync(data) : data;
    expect(raw.length).toBe(size);
    expect(crc32(raw)).toBe(crc);
    out[name] = raw.toString("utf8");
    p += 46 + nl + el + cl;
  }
  return out;
}

const table = {
  sheet: "Загрузки",
  head: ["Дата", "Партнёр", "Номер", "Браузер"],
  rows: [
    [new Date("2026-12-26T16:54:00Z"), "Этажи", "Wx12Yz", "Chrome 131 · Windows"],
    [new Date("2026-07-01T09:05:00Z"), "Сайт /try (без партнёра)", "Ab12Cd", '=HYPERLINK("http://evil","x") & <b>'],
    [null, null, "Ef34Gh", undefined],
  ],
};

describe("buildXlsx: настоящий файл Excel", () => {
  const files = unzip(buildXlsx(table));

  it("есть все части пакета и они разбираются как XML-текст", () => {
    expect(Object.keys(files).sort()).toEqual(["[Content_Types].xml", "_rels/.rels", "xl/_rels/workbook.xml.rels", "xl/styles.xml", "xl/workbook.xml", "xl/worksheets/sheet1.xml"]);
    for (const [name, xml] of Object.entries(files)) expect(xml.startsWith("<?xml"), name).toBe(true);
    expect(files["xl/workbook.xml"]).toContain('sheet name="Загрузки"');
  });

  it("шапка жирная на полосе, первая строка закреплена, есть автофильтр", () => {
    const s = files["xl/worksheets/sheet1.xml"]!;
    expect(s).toContain('<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>');
    expect(s).toContain('<autoFilter ref="A1:D4"/>');
    expect(s).toMatch(/<c r="A1" s="1" t="inlineStr">/);
    expect(files["xl/styles.xml"]).toContain("<b/>");
    expect(files["xl/styles.xml"]).toContain("dd\\.mm\\.yyyy\\ hh:mm");
  });

  it("ширина колонок по тексту, но в пределах", () => {
    const w = [...files["xl/worksheets/sheet1.xml"]!.matchAll(/<col min="(\d)" max="\d" width="([\d.]+)"/g)].map((m) => Number(m[2]));
    expect(w).toHaveLength(4);
    expect(w[0]).toBeGreaterThanOrEqual(10);
    expect(w[1]).toBe("Сайт /try (без партнёра)".length + 3);
    expect(w[3]).toBeLessThanOrEqual(48);
    expect(w[3]).toBe(35 + 3); // самая длинная ячейка колонки — подложный «браузер»
  });

  it("даты — настоящие даты (число Excel по лондонским часам), не текст", () => {
    const s = files["xl/worksheets/sheet1.xml"]!;
    expect(s).toMatch(/<c r="A2" s="2"><v>46382\.70[0-9]+<\/v><\/c>/); // 26.12.2026 16:54 = 46382 + 16:54
    expect(excelDate(new Date("2026-12-26T16:54:00Z"))).toBeCloseTo(46382 + (16 * 60 + 54) / 1440, 5);
    expect(excelDate(new Date("2026-07-01T09:05:00Z"))).toBeCloseTo(46204 + (10 * 60 + 5) / 1440, 5); // летом в Лондоне UTC+1
  });

  it("чужой текст — строка, не формула; спецсимволы экранированы; пустое — пустая ячейка", () => {
    const s = files["xl/worksheets/sheet1.xml"]!;
    expect(s).not.toContain("<f>");
    expect(s).toContain("=HYPERLINK(&quot;http://evil&quot;,&quot;x&quot;) &amp; &lt;b&gt;");
    expect(s).toContain('<c r="A4" s="0"/>');
    expect(s).toContain('<c r="D4" s="0"/>');
  });

  it("служебные символы из чужого браузера не ломают файл", () => {
    const f = unzip(buildXlsx({ sheet: "x/y:z", head: ["A"], rows: [["a\u0000b\u0007c"]] }));
    expect(f["xl/worksheets/sheet1.xml"]).toContain(">abc<");
    expect(f["xl/workbook.xml"]).toContain('sheet name="x y z"');
  });

  it("номера колонок → буквы", () => {
    expect([0, 25, 26, 27, 701, 702].map(colName)).toEqual(["A", "Z", "AA", "AB", "ZZ", "AAA"]);
  });

  it("CRC32 совпадает с эталоном", () => {
    expect(crc32(Buffer.from("123456789"))).toBe(0xcbf43926);
  });
});

describe("«Выгрузить в Excel» подключена к ручке", () => {
  it("ручка отдаёт .xlsx, а не CSV; в журнал пишется факт выгрузки", () => {
    const route = readFileSync("app/api/admin/uploads/export/route.ts", "utf8");
    expect(route).toContain("XLSX_MIME");
    expect(route).toContain('.xlsx"');
    expect(route).not.toMatch(/text\/csv|\.csv"/);
    const lib = readFileSync("lib/admin/uploads.ts", "utf8");
    expect(lib).toContain("buildXlsx(");
    expect(lib).not.toContain("toCsv(");
    expect(lib).toMatch(/['"]uploads.export['"]/);
  });
});
