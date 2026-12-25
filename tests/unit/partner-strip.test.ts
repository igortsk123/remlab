import { promises, readFileSync } from "node:fs";
import path from "node:path";
import { deflateSync, inflateSync } from "node:zlib";
import { describe, expect, it, vi } from "vitest";
import { INFLATE_MAX, STRIP_MAX, StripFailed, stripFile, stripMeta, zlibOfLength } from "@/lib/partner-api/strip";

// Срез EXIF и метаданных PDF при приёме файла партнёра (план partner-api-01 § «Защита», П5а). Образцы — настоящие картинки PIL
// с EXIF (автор, камера, GPS, поворот), XMP, комментарием и ICC (`tests/fixtures/partner-strip/`); PDF собираем здесь: обычный,
// с потоком объектов (PDF 1.5) и с фото внутри. Картинку не перекодируем: байты изображения те же, PDF — той же длины.

const FX = (f: string) => readFileSync(path.join(process.cwd(), "tests/fixtures/partner-strip", f));
const SEKRET = /SEKRET|Exif\0\0|xmpmeta|adobe:ns:meta|GPS/;
const has = (b: Buffer, re: RegExp) => re.test(b.toString("latin1"));

/** Сегменты JPEG до скана: [метка, содержимое]. */
function jpegSegments(b: Buffer): Array<[number, Buffer]> {
  const r: Array<[number, Buffer]> = [];
  for (let i = 2; i + 4 <= b.length && b[i] === 0xff;) {
    const m = b[i + 1]!;
    const end = i + 2 + b.readUInt16BE(i + 2);
    r.push([m, b.subarray(i + 4, end)]);
    if (m === 0xda) break;
    i = end;
  }
  return r;
}
const scan = (b: Buffer) => { const i = b.indexOf(Buffer.from([0xff, 0xda])); return b.subarray(i, b.lastIndexOf(Buffer.from([0xff, 0xd9])) + 2); };

function pngChunks(b: Buffer): Array<[string, Buffer]> {
  const r: Array<[string, Buffer]> = [];
  for (let i = 8; i + 12 <= b.length;) {
    const n = b.readUInt32BE(i);
    r.push([b.toString("latin1", i + 4, i + 8), b.subarray(i + 8, i + 8 + n)]);
    i += 12 + n;
  }
  return r;
}
function webpChunks(b: Buffer): Array<[string, Buffer]> {
  const r: Array<[string, Buffer]> = [];
  for (let i = 12; i + 8 <= b.length;) {
    const n = b.readUInt32LE(i + 4);
    r.push([b.toString("latin1", i, i + 4), b.subarray(i + 8, i + 8 + n)]);
    i += 8 + n + (n & 1);
  }
  return r;
}

// ── PDF ──
const XMP = Buffer.from('<?xpacket begin=""?><x:xmpmeta xmlns:x="adobe:ns:meta/"><dc:creator>SEKRET-PDF-XMP</dc:creator></x:xmpmeta><?xpacket end="w"?>');
const stream = (dict: string, data: Buffer | string) => {
  const d = Buffer.from(data as string, typeof data === "string" ? "latin1" : undefined);
  return Buffer.concat([Buffer.from(`<< ${dict} /Length ${d.length} >>\nstream\n`, "latin1"), d, Buffer.from("\nendstream", "latin1")]);
};
const hex = (t: string) => Buffer.from(t, "latin1").toString("hex");

/** Классический PDF: объекты по номерам + таблица смещений. */
function pdf14(bodies: Record<number, Buffer | string>, trailer: string): Buffer {
  const parts = [Buffer.from("%PDF-1.4\n%\xe2\xe3\xcf\xd3\n", "latin1")];
  let pos = parts[0]!.length;
  const off: Record<number, number> = {};
  const max = Math.max(...Object.keys(bodies).map(Number));
  for (let n = 1; n <= max; n++) {
    if (bodies[n] === undefined) continue;
    off[n] = pos;
    const body = bodies[n]!;
    const p = Buffer.concat([Buffer.from(`${n} 0 obj\n`, "latin1"), typeof body === "string" ? Buffer.from(body, "latin1") : body, Buffer.from("\nendobj\n", "latin1")]);
    parts.push(p);
    pos += p.length;
  }
  let x = `xref\n0 ${max + 1}\n0000000000 65535 f \n`;
  for (let n = 1; n <= max; n++) x += off[n] === undefined ? "0000000000 65535 f \n" : `${String(off[n]).padStart(10, "0")} 00000 n \n`;
  parts.push(Buffer.from(`${x}trailer\n<< /Size ${max + 1} /Root 1 0 R ${trailer} >>\nstartxref\n${pos}\n%%EOF\n`, "latin1"));
  return Buffer.concat(parts);
}

/** PDF 1.5: объекты 2 (Pages) и 5 (Info) — в сжатом потоке объектов 9, таблица смещений — потоком 11. */
function pdf15(info: string, objstm: (data: Buffer) => [string, Buffer] = (d) => ["/Filter /FlateDecode", deflateSync(d)]): Buffer {
  const o2 = "<< /Type /Pages /Kids [3 0 R] /Count 1 >>";
  const head = `2 0 5 ${o2.length + 1} `;
  const [filter, data] = objstm(Buffer.from(head + o2 + " " + info, "latin1"));
  const objs: Array<[number, Buffer]> = [
    [1, Buffer.from("<< /Type /Catalog /Pages 2 0 R >>", "latin1")],
    [3, Buffer.from("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 48 32] /Contents 8 0 R >>", "latin1")],
    [8, stream("", "0 0 1 rg 4 4 40 24 re f")],
    [9, stream(`/Type /ObjStm /N 2 /First ${head.length} ${filter}`, data)],
  ];
  const parts = [Buffer.from("%PDF-1.5\n%\xe2\xe3\xcf\xd3\n", "latin1")];
  let pos = parts[0]!.length;
  const off: Record<number, number> = {};
  for (const [n, body] of objs) {
    off[n] = pos;
    const p = Buffer.concat([Buffer.from(`${n} 0 obj\n`, "latin1"), body, Buffer.from("\nendobj\n", "latin1")]);
    parts.push(p);
    pos += p.length;
  }
  const row = (t: number, a: number, b: number) => { const r = Buffer.alloc(7); r[0] = t; r.writeUInt32BE(a, 1); r.writeUInt16BE(b, 5); return r; };
  const rows: Buffer[] = [];
  for (let n = 0; n <= 11; n++) {
    if (n === 2) rows.push(row(2, 9, 0));
    else if (n === 5) rows.push(row(2, 9, 1));
    else if (n === 11) rows.push(row(1, pos, 0));
    else rows.push(off[n] !== undefined ? row(1, off[n]!, 0) : row(0, 0, 65535));
  }
  const xs = stream("/Type /XRef /Size 12 /W [1 4 2] /Root 1 0 R /Info 5 0 R", Buffer.concat(rows));
  parts.push(Buffer.from("11 0 obj\n", "latin1"), xs, Buffer.from(`\nendobj\nstartxref\n${pos}\n%%EOF\n`, "latin1"));
  return Buffer.concat(parts);
}

const INFO = `<< /Author (SEKRET-PDF-AVTOR \\(Ivan\\) (Petrov)) /Creator <${hex("SEKRET-PDF-HEX")}> /Producer 7 0 R /CreationDate (D:20261223100000+03'00') >>`;

function pdfWithPhoto(): Buffer {
  return pdf14({
    1: "<< /Type /Catalog /Pages 2 0 R /Metadata 4 0 R >>",
    2: "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    3: "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 48 32] /Resources << /XObject << /Im0 6 0 R >> >> /Contents 8 0 R >>",
    4: stream("/Type /Metadata /Subtype /XML /Filter /FlateDecode", deflateSync(XMP)),
    5: INFO,
    6: stream("/Type /XObject /Subtype /Image /Width 48 /Height 32 /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode", FX("meta.jpg")),
    7: "(SEKRET-PDF-REF)",
    8: stream("", "q 48 0 0 32 0 0 cm /Im0 Do Q"),
    10: stream("/Type /Metadata /Subtype /XML", XMP),
  }, "/Info 5 0 R");
}

/** Таблица смещений после среза верна: каждое смещение указывает на «N 0 obj». */
function xrefOk(b: Buffer): boolean {
  const s = b.toString("latin1");
  const t = s.slice(s.lastIndexOf("xref\n") + 5);
  const [first, count] = t.split("\n")[0]!.split(" ").map(Number) as [number, number];
  const rows = t.split("\n").slice(1, 1 + count);
  return rows.every((r, k) => r.endsWith("f ") || s.startsWith(`${first + k} 0 obj`, Number(r.slice(0, 10))));
}
const streamData = (b: Buffer, n: number) => {
  const s = b.toString("latin1");
  const at = s.indexOf(`\n${n} 0 obj\n`);
  const len = Number(/\/Length (\d+)/.exec(s.slice(at, at + 400))![1]);
  const d = s.indexOf("stream\n", at) + 7;
  return b.subarray(d, d + len);
};

describe("срез метаданных — картинки", () => {
  it("образцы и правда с метаданными (иначе тест ничего не доказывает)", () => {
    for (const f of ["meta.jpg", "meta.png", "meta.webp", "meta.avif"]) expect(has(FX(f), /SEKRET-AVTOR/), f).toBe(true);
    expect(has(FX("meta.jpg"), /SEKRET-XMP/) && has(FX("meta.jpg"), /SEKRET-COMMENT/)).toBe(true);
  });

  it("JPEG: без EXIF, XMP, комментария и хвоста после конца; ICC и JFIF на месте; скан — те же байты", () => {
    const src = Buffer.concat([FX("meta.jpg"), Buffer.from("MPF-HVOST SEKRET-TRAILER", "latin1")]);
    const out = stripMeta(src, "image/jpeg");
    expect(has(out, SEKRET)).toBe(false);
    expect(jpegSegments(out).filter(([m]) => m >= 0xe0 && m <= 0xef || m === 0xfe).map(([m, p]) => [m, p.toString("latin1", 0, 4)]))
      .toEqual([[0xe0, "JFIF"], [0xe2, "ICC_"]]);
    expect(jpegSegments(out).map(([m]) => m).filter((m) => m < 0xe0 || m > 0xef && m !== 0xfe))
      .toEqual(jpegSegments(src).map(([m]) => m).filter((m) => m < 0xe0 || m > 0xef && m !== 0xfe));
    expect(scan(out).equals(scan(FX("meta.jpg")))).toBe(true);
    expect(out.subarray(-2).equals(Buffer.from([0xff, 0xd9]))).toBe(true);
    expect(stripMeta(out, "image/jpeg").equals(out)).toBe(true);                    // повтор ничего не меняет
  });

  it("PNG: без tEXt/zTXt/iTXt/eXIf/tIME и хвоста; IHDR, IDAT, iCCP — те же", () => {
    const src = Buffer.concat([FX("meta.png"), Buffer.from("SEKRET-TRAILER", "latin1")]);
    const out = stripMeta(src, "image/png");
    expect(has(out, SEKRET)).toBe(false);
    const keep = pngChunks(src).filter(([t]) => !["tEXt", "zTXt", "iTXt", "eXIf", "tIME"].includes(t));
    expect(pngChunks(FX("meta.png")).map(([t]) => t)).toEqual(expect.arrayContaining(["tEXt", "zTXt", "iTXt", "eXIf", "iCCP"]));
    expect(pngChunks(out)).toEqual(keep.slice(0, keep.findIndex(([x]) => x === "IEND") + 1));
    expect(out.length).toBe(8 + pngChunks(out).reduce((n, [, d]) => n + 12 + d.length, 0));
  });

  it("WebP: без кусков EXIF и XMP, флаги VP8X сняты, размер RIFF верный; картинка и ICC — те же", () => {
    const src = FX("meta.webp");
    const out = stripMeta(src, "image/webp");
    expect(has(out, SEKRET)).toBe(false);
    expect(webpChunks(src).map(([t]) => t)).toEqual(expect.arrayContaining(["VP8X", "EXIF", "XMP "]));
    expect(webpChunks(out).map(([t]) => t)).toEqual(webpChunks(src).map(([t]) => t).filter((t) => t !== "EXIF" && t !== "XMP "));
    expect(webpChunks(out).find(([t]) => t === "VP8X")![1][0]! & 0x0c).toBe(0);
    expect(webpChunks(out).find(([t]) => t === "VP8X")![1][0]! & 0x20).toBe(0x20);   // ICC остался
    expect(out.readUInt32LE(4)).toBe(out.length - 8);
    const img = (b: Buffer) => webpChunks(b).find(([t]) => t === "VP8 " || t === "VP8L")![1];
    expect(img(out).equals(img(src))).toBe(true);
  });

  it("AVIF: Exif — правильный пустой (декодер проверяет его, иначе файл не откроется), XMP — пробелы; на месте: длина та же", () => {
    const src = FX("meta.avif");
    const out = stripMeta(src, "image/avif");
    expect([has(src, /II\*\0|MM\0\*/), has(src, /xmpmeta/)]).toEqual([true, true]);   // в образце EXIF (заголовок TIFF) и XMP
    expect(has(out, /SEKRET|xmpmeta|adobe:ns:meta|II\*\0/)).toBe(false);
    expect(out.toString("latin1").split("MM\0*").length - 1).toBe(1);                // один заголовок TIFF — наш пустой
    expect(out.includes(Buffer.from([0, 0, 0, 0, 0x4d, 0x4d, 0, 0x2a, 0, 0, 0, 8, 0, 0, 0, 0, 0, 0]))).toBe(true);
    expect(out.length).toBe(src.length);
    let changed = 0;
    for (let i = 0; i < src.length; i++) if (src[i] !== out[i]) changed++;
    expect(changed).toBeGreaterThan(50);
    expect(changed).toBeLessThan(src.length / 2);
  });

  it("Z130: JPEG — обрыв и порча заголовка отвергаются при приёме; целый файл и «хвост» после конца принимаются", () => {
    const j = FX("meta.jpg");
    const sos = j.indexOf(Buffer.from([0xff, 0xda]));
    const sof = j.indexOf(Buffer.from([0xff, 0xc0]));
    expect(sof).toBeGreaterThan(0);
    expect(() => stripMeta(j, "image/jpeg")).not.toThrow();
    expect(() => stripMeta(Buffer.concat([j, Buffer.from("хвост")]), "image/jpeg")).not.toThrow();           // после конца — не берём, не отказ
    expect(stripMeta(Buffer.concat([j, Buffer.from("хвост")]), "image/jpeg").equals(stripMeta(j, "image/jpeg"))).toBe(true);
    for (const cut of [j.length - 2, j.length - 1, Math.floor(j.length / 2), sos + 30, sos + 3]) {
      expect(() => stripMeta(j.subarray(0, cut), "image/jpeg"), `обрезан до ${cut} из ${j.length}`).toThrow(StripFailed);
    }
    const noSize = Buffer.from(j);
    noSize.writeUInt16BE(0, sof + 7);                                                                          // ширина 0
    expect(() => stripMeta(noSize, "image/jpeg")).toThrow(StripFailed);
    const noSof = Buffer.from(j);
    noSof[sof + 1] = 0xfe;                                                                                     // SOF превращён в комментарий: кадра нет
    expect(() => stripMeta(noSof, "image/jpeg")).toThrow(StripFailed);
    expect(() => stripMeta(Buffer.from([0xff, 0xd8, 0xff, 0xd9]), "image/jpeg")).toThrow(StripFailed);        // начало и конец, картинки нет
  });

  it("сломанное устройство — отказ, а не «как есть» (обещание «ПДн не берём»)", () => {
    const j = FX("meta.jpg");
    expect(() => stripMeta(Buffer.concat([j.subarray(0, 4), Buffer.from([0xff, 0xff])]), "image/jpeg")).toThrow(StripFailed);
    expect(() => stripMeta(Buffer.from([0xff, 0xd8, 0x00, 0x00]), "image/jpeg")).toThrow(StripFailed);
    const p = FX("meta.png");
    for (const m of ["image/png", "image/webp", "image/jpeg", "application/pdf"] as const) expect(() => stripMeta(FX(m === "image/jpeg" ? "meta.png" : "meta.jpg"), m)).toThrow(StripFailed);
    expect(() => stripMeta(Buffer.concat([Buffer.alloc(8), p.subarray(8)]), "image/png")).toThrow(StripFailed);   // куски целы, подписи нет
    expect(() => stripMeta(p.subarray(0, p.length - 12), "image/png")).toThrow(StripFailed);
    expect(() => stripMeta(p.subarray(0, 40), "image/png")).toThrow(StripFailed);
    const w = Buffer.from(FX("meta.webp"));
    w.writeUInt32LE(9999, 16);
    expect(() => stripMeta(w, "image/webp")).toThrow(StripFailed);
  });
});

describe("срез метаданных — PDF", () => {
  it("свойства документа, XMP (сжатый и нет) и EXIF фото внутри — вычищены; длина и таблица смещений те же", () => {
    const src = pdfWithPhoto();
    expect(has(src, /SEKRET-PDF-AVTOR/) && has(src, /SEKRET-PDF-REF/) && has(src, /SEKRET-AVTOR/) && has(inflateSync(streamData(src, 4)), /SEKRET-PDF-XMP/)).toBe(true);
    const out = stripMeta(src, "application/pdf");
    expect(out.length).toBe(src.length);
    expect(xrefOk(src) && xrefOk(out)).toBe(true);
    expect(has(out, /SEKRET/)).toBe(false);
    expect([has(src, new RegExp(hex("SEKRET"))), has(out, new RegExp(hex("SEKRET")))]).toEqual([true, false]);   // hex-строка
    expect(inflateSync(streamData(out, 4)).toString("latin1").trim()).toBe("");      // XMP — правильный сжатый поток пробелов
    expect(streamData(out, 10).toString("latin1").trim()).toBe("");
    const photo = streamData(out, 6);
    expect(has(photo, /Exif\0\0|SEKRET|xmpmeta/)).toBe(false);
    expect(scan(photo).equals(scan(FX("meta.jpg")))).toBe(true);                       // картинка — те же байты
    expect(photo.includes(Buffer.from("ICC_PROFILE\0", "latin1"))).toBe(true);
    const s = out.toString("latin1");
    expect(s).toContain("/Author (");                                                // ключи на месте, значения — пробелы
    expect(/\/Author \(\s+\)/.test(s)).toBe(true);
    expect(s.slice(s.indexOf("1 0 obj"), s.indexOf("4 0 obj"))).toBe(src.toString("latin1").slice(s.indexOf("1 0 obj"), s.indexOf("4 0 obj")));
    expect(stripMeta(out, "application/pdf").equals(out)).toBe(true);
  });

  it("PDF 1.5: /Info в сжатом потоке объектов — вычищен, поток пересжат той же длины, соседний объект цел", () => {
    const src = pdf15(INFO.replace("/Producer 7 0 R ", ""));
    const before = inflateSync(streamData(src, 9)).toString("latin1");
    expect(before).toContain("SEKRET-PDF-AVTOR");
    const out = stripMeta(src, "application/pdf");
    expect(out.length).toBe(src.length);
    expect(streamData(out, 9).length).toBe(streamData(src, 9).length);
    const after = inflateSync(streamData(out, 9)).toString("latin1");                // adler32 сходится — иначе inflate бросит
    expect(after).not.toMatch(/SEKRET/);
    expect(after.slice(0, before.indexOf("<< /Author"))).toBe(before.slice(0, before.indexOf("<< /Author")));
    expect(after.trimEnd().length).toBe(before.length);
    expect(out.subarray(0, out.indexOf("9 0 obj")).equals(src.subarray(0, src.indexOf("9 0 obj")))).toBe(true);
  });

  it("PDF 1.5: несжатый поток объектов — чистим на месте", () => {
    const src = pdf15(INFO.replace("/Producer 7 0 R ", ""), (d) => ["", d]);
    const out = stripMeta(src, "application/pdf");
    expect([out.length, has(src, /SEKRET/), has(out, /SEKRET/)]).toEqual([src.length, true, false]);
  });

  it("PDF: JPEG под [/FlateDecode /DCTDecode] — EXIF вычищен, поток пересжат той же длины; незнакомая цепочка — отказ (приёмка a1 З1)", () => {
    const photo = (filter: string, data: Buffer) => pdf14({
      1: "<< /Type /Catalog /Pages 2 0 R >>",
      2: "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
      3: "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 48 32] /Resources << /XObject << /Im0 6 0 R >> >> /Contents 8 0 R >>",
      6: stream(`/Type /XObject /Subtype /Image /Width 48 /Height 32 /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter ${filter}`, data),
      8: stream("", "q 48 0 0 32 0 0 cm /Im0 Do Q"),
    }, "");
    const src = photo("[/FlateDecode /DCTDecode]", deflateSync(FX("meta.jpg")));
    expect(has(inflateSync(streamData(src, 6)), /Exif\0\0|SEKRET/)).toBe(true);
    const out = stripMeta(src, "application/pdf");
    expect([out.length, xrefOk(out), streamData(out, 6).length]).toEqual([src.length, true, streamData(src, 6).length]);
    const jpg = inflateSync(streamData(out, 6));                                       // правильный сжатый поток: inflate не бросает
    expect(has(jpg, /Exif\0\0|SEKRET|xmpmeta/)).toBe(false);
    expect(scan(jpg).equals(scan(FX("meta.jpg")))).toBe(true);                         // картинка — те же байты
    expect(jpg.includes(Buffer.from("ICC_PROFILE\0", "latin1"))).toBe(true);
    expect(stripMeta(out, "application/pdf").equals(out)).toBe(true);                 // второй срез ничего не меняет
    expect(() => stripMeta(photo("[/ASCIIHexDecode /DCTDecode]", Buffer.from(FX("meta.jpg").toString("hex") + ">", "latin1")), "application/pdf")).toThrow(StripFailed);
  });

  it("PDF: «бомба» — сжатый поток, раздувающийся сверх предела, — отказ, а не сотни МБ в памяти приложения (Z130, r11 25.12)", () => {
    const razdut = (n: number) => deflateSync(Buffer.alloc(n, 0x20), { level: 9 });                  // n пробелов → десятки КБ сжатых
    // JPEG под [/FlateDecode /DCTDecode]: раздувается сверх предела; раньше — распаковывался целиком и файл принимался
    const photo = (data: Buffer) => pdf14({
      1: "<< /Type /Catalog /Pages 2 0 R >>",
      2: "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
      3: "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 48 32] /Resources << /XObject << /Im0 6 0 R >> >> /Contents 8 0 R >>",
      6: stream("/Type /XObject /Subtype /Image /Width 48 /Height 32 /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter [/FlateDecode /DCTDecode]", data),
      8: stream("", "q 48 0 0 32 0 0 cm /Im0 Do Q"),
    }, "");
    const bomba = photo(razdut(INFLATE_MAX + 1));
    expect(bomba.length).toBeLessThan(200_000);
    expect(() => stripMeta(bomba, "application/pdf")).toThrow(StripFailed);
    // поток объектов (там /Info): раздут хвостом пробелов; раньше — /Info находился и файл принимался
    const objstm = pdf15(INFO.replace("/Producer 7 0 R ", ""), (d) => ["/Filter /FlateDecode", deflateSync(Buffer.concat([d, Buffer.alloc(INFLATE_MAX, 0x20)]), { level: 9 })]);
    expect(() => stripMeta(objstm, "application/pdf")).toThrow(StripFailed);
    // обычные файлы предел не задевает: потоки в пределе проходят (JPEG под Flate — в тесте выше, поток объектов — здесь)
    const norm = pdf15(INFO.replace("/Producer 7 0 R ", ""), (d) => ["/Filter /FlateDecode", deflateSync(Buffer.concat([d, Buffer.alloc(1_000_000, 0x20)]))]);
    expect(() => stripMeta(norm, "application/pdf")).not.toThrow();
  });

  it("PDF: «N G obj» внутри данных потока — не объект: данные перескакиваем по /Length (и по ссылке N G R) (приёмка a1 З1)", () => {
    const fake = "q 1 0 0 1 0 0 cm\nendstream\n12 0 obj\n<< /Type /Metadata /Subtype /XML >>\nstream\nKARTINKA-DANNYE-0123456789\nQ";
    const direct = pdf14({ 1: "<< /Type /Catalog /Pages 2 0 R >>", 2: "<< /Type /Pages /Kids [] /Count 0 >>", 8: stream("", fake) }, "");
    const ref = pdf14({
      1: "<< /Type /Catalog /Pages 2 0 R >>", 2: "<< /Type /Pages /Kids [] /Count 0 >>",
      8: `<< /Length 9 0 R >>\nstream\n${fake}\nendstream`, 9: String(fake.length),
    }, "");
    for (const src of [direct, ref]) {
      expect(src.toString("latin1")).toContain("KARTINKA-DANNYE");
      expect(stripMeta(src, "application/pdf").equals(src)).toBe(true);               // ложный /Metadata не затёр данные
    }
  });

  it("PDF: неверная /Length (больше и меньше настоящей) — конец потока по endstream, /Info после потока вычищен (приёмка a1 Т-Y4)", () => {
    const data = "q 1 0 0 1 0 0 cm\nQ";
    const info = "<< /Author (SEKRET-Y4-AVTOR) /Producer (SEKRET-Y4-PROG) >>";
    const make = (len: number) => pdf14({
      1: "<< /Type /Catalog /Pages 2 0 R >>", 2: "<< /Type /Pages /Kids [] /Count 0 >>",
      3: `<< /Length ${String(len).padStart(4, "0")} >>\nstream\n${data}\nendstream`, 4: info,
    }, "/Info 4 0 R");
    const probe = make(0).toString("latin1");
    const from = probe.indexOf("stream\n") + "stream\n".length;
    const past = probe.indexOf("xref") - from;                                      // /Length «до таблицы смещений» — перескочила бы весь объект /Info
    expect(probe.indexOf("4 0 obj")).toBeGreaterThan(from);
    expect(past).toBeLessThan(10000);
    for (const len of [past, data.length - 5]) {
      const src = make(len);
      expect(has(src, /SEKRET-Y4/)).toBe(true);
      const out = stripMeta(src, "application/pdf");
      expect(out.length).toBe(src.length);
      expect(xrefOk(out)).toBe(true);
      expect(has(out, /SEKRET-Y4/)).toBe(false);                                    // /Info найден и вычищен
      expect(out.toString("latin1")).toContain(`stream\n${data}\nendstream`);       // данные потока — те же
    }
  });

  it("PDF: /Info не найти (поток объектов в незнакомом сжатии) — отказ", () => {
    const src = pdf15(INFO.replace("/Producer 7 0 R ", ""), (d) => ["/Filter /LZWDecode", d]);
    expect(() => stripMeta(src, "application/pdf")).toThrow(StripFailed);
  });

  it("срез — разом не больше STRIP_MAX файлов на всё приложение, остальные ждут; сбой чтения место отпускает (приёмка a1 З5)", async () => {
    const clean = stripMeta(FX("meta.png"), "image/png");
    const gates: Array<(fail?: boolean) => void> = [];
    const spy = vi.spyOn(promises, "readFile").mockImplementation((() =>
      new Promise<Buffer>((ok, no) => gates.push((fail) => (fail ? no(new Error("eio")) : ok(clean))))) as never);
    const tick = () => new Promise((r) => setTimeout(r, 20));
    try {
      const runs = Array.from({ length: STRIP_MAX + 2 }, (_, i) => stripFile(`/net/takogo/${i}.part`, "image/png"));
      const first = runs[0]!.catch((e: Error) => e.message);
      await tick();
      expect(gates.length).toBe(STRIP_MAX);                                            // двое ждут, файл не читают
      gates[0]!(true);
      await tick();
      expect([await first, gates.length]).toEqual(["eio", STRIP_MAX + 1]);              // сбой отпустил место — следующий пошёл
      for (let k = 1; k < STRIP_MAX + 2; k++) { while (!gates[k]) await tick(); gates[k]!(); }
      expect(await Promise.all(runs.slice(1))).toEqual(Array(STRIP_MAX + 1).fill(clean.length));
      const more = Array.from({ length: STRIP_MAX + 1 }, (_, i) => stripFile(`/net/takogo/m${i}.part`, "image/png"));
      await tick();
      expect(gates.length).toBe(2 * STRIP_MAX + 2);                                    // места свободны все и не больше STRIP_MAX
      for (let k = STRIP_MAX + 2; k < 2 * STRIP_MAX + 3; k++) { while (!gates[k]) await tick(); gates[k]!(); }
      await Promise.all(more);
    } finally {
      spy.mockRestore();
    }
  });

  it("сжатое той же длины: правильный поток с добивкой; не влезает добивка — обычный поток и пробелы после; не влезает ничто — null", () => {
    const plain = Buffer.from("abc ".repeat(2000), "latin1");
    for (const len of [64, 200, 70_000, 200_000]) {
      const z = zlibOfLength(plain, len)!;
      expect(z.length).toBe(len);
      expect(inflateSync(z).toString("latin1").trimEnd()).toBe(plain.toString("latin1").trimEnd());
    }
    const tight = deflateSync(plain, { level: 9 }).length;
    const z = zlibOfLength(plain, tight + 2)!;
    expect([z.length, inflateSync(z.subarray(0, tight)).equals(plain)]).toEqual([tight + 2, true]);
    expect(zlibOfLength(plain, tight - 1)).toBeNull();
    expect(zlibOfLength(Buffer.alloc(0), 11)!.length).toBe(11);
  });
});
