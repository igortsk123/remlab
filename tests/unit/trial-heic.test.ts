import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeEach, describe, expect, it } from "vitest";

import { isHeic } from "@/lib/trial/heic";
import { uploadErrorText } from "@/lib/trial/steps";
import { sniffMime } from "@/lib/trial/storage";
import { receiveUpload } from "@/lib/trial/upload";
import { multipart, streamRequest, uploadParts } from "./_trial-helpers";

// Фото с iPhone (HEIC/HEIF) на /try (Z106, TG 3971): при приёме переводится в JPEG, дальше как JPEG; мусор под видом HEIC — понятный отказ.
// Файл-образец — открытый набор pillow_heif (`tests/images/heif/zPug_3.heic`), 22 КБ, настоящий HEVC.

const DIR = path.join(process.cwd(), ".vitest", `trial-heic-${process.pid}`);
const ID = "H".repeat(22);
const FIXTURE = path.join(process.cwd(), "tests", "fixtures", "heic-zpug-3.heic");
const files = async () => (await fs.readdir(DIR).catch(() => [] as string[])).sort();

const ftyp = (major: string, compat: string[]): Buffer => {
  const body = Buffer.concat([Buffer.from(major, "latin1"), Buffer.alloc(4), ...compat.map((b) => Buffer.from(b, "latin1"))]);
  const head = Buffer.alloc(8);
  head.writeUInt32BE(8 + body.length, 0);
  head.write("ftyp", 4, "latin1");
  return Buffer.concat([head, body]);
};

const send = (file: Buffer) => {
  const m = multipart(uploadParts(file));
  return receiveUpload(streamRequest(m.body, { "content-type": m.type }), DIR, ID);
};

/** Размеры JPEG по первому маркеру SOF — чтобы убедиться, что получилась настоящая картинка, а не просто «ff d8 ff». */
function jpegSize(b: Buffer): { w: number; h: number } | null {
  let i = 2;
  while (i + 9 < b.length) {
    if (b[i] !== 0xff) return null;
    const marker = b[i + 1] ?? 0;
    const len = b.readUInt16BE(i + 2);
    if (marker >= 0xc0 && marker <= 0xcf && marker !== 0xc4 && marker !== 0xc8 && marker !== 0xcc) {
      return { h: b.readUInt16BE(i + 5), w: b.readUInt16BE(i + 7) };
    }
    i += 2 + len;
  }
  return null;
}

describe("isHeic (по первым байтам, тип от клиента не слушаем)", () => {
  it("iPhone-бренды — да; AVIF, JPEG, PNG, мусор — нет", () => {
    expect(isHeic(ftyp("heic", ["mif1", "heic"]))).toBe(true);
    expect(isHeic(ftyp("heix", []))).toBe(true);
    expect(isHeic(ftyp("mif1", ["heic"]))).toBe(true);        // общий бренд + HEVC среди совместимых
    expect(isHeic(ftyp("mif1", ["miaf", "avif"]))).toBe(false); // AVIF под общим брендом — не наш
    expect(isHeic(ftyp("mif1", ["miaf"]))).toBe(false);
    expect(isHeic(ftyp("avif", ["mif1"]))).toBe(false);
    expect(isHeic(Buffer.from([0xff, 0xd8, 0xff, 0xe0, 0, 0, 0, 0, 0, 0, 0, 0]))).toBe(false);
    expect(isHeic(Buffer.from("nope"))).toBe(false);
  });
});

describe("receiveUpload: HEIC → JPEG", () => {
  beforeEach(async () => {
    await fs.rm(DIR, { recursive: true, force: true });
    await fs.mkdir(DIR, { recursive: true });
  });
  afterAll(async () => { await fs.rm(DIR, { recursive: true, force: true }); });

  it("настоящий HEIC: принят, на диске JPEG (того же имени .part), тип image/jpeg, размеры не пустые", async () => {
    const heic = await fs.readFile(FIXTURE);
    expect(sniffMime(heic.subarray(0, 16))).toBeNull();      // до перевода приём такой файл не знал
    const r = await send(heic);
    expect(r.ok).toBe(true);
    if (!r.ok) return;
    expect(r.mime).toBe("image/jpeg");
    expect(await files()).toEqual([`${ID}.part`]);            // временного файла перевода не осталось
    const onDisk = await fs.readFile(r.partPath);
    expect(onDisk.length).toBe(r.bytes);
    expect(sniffMime(onDisk.subarray(0, 16))).toBe("image/jpeg");
    const size = jpegSize(onDisk);
    expect(size && size.w > 0 && size.h > 0).toBe(true);
    expect(r.inputHash).toMatch(/^[0-9a-f]{64}$/);
  });

  it("то же расширение .heic у обычного JPEG не мешает: JPEG идёт как был", async () => {
    const jpg = Buffer.concat([Buffer.from([0xff, 0xd8, 0xff, 0xe0]), Buffer.alloc(200, 1)]);
    const r = await send(jpg);
    expect(r).toMatchObject({ ok: true, mime: "image/jpeg", bytes: jpg.length });
  });

  it("мусор под видом HEIC и сильно обрезанный HEIC — 415 heic_unreadable, на диске пусто", async () => {
    const fake = Buffer.concat([ftyp("heic", ["mif1"]), Buffer.alloc(500, 9)]);
    expect(await send(fake)).toMatchObject({ ok: false, status: 415, error: "heic_unreadable" });
    expect(await files()).toEqual([]);
    const real = await fs.readFile(FIXTURE);
    expect(await send(real.subarray(0, Math.floor(real.length / 10)))).toMatchObject({ ok: false, status: 415, error: "heic_unreadable" });
    expect(await files()).toEqual([]);
  });

  it("не картинка (SVG) по-прежнему 415 unsupported_type", async () => {
    expect(await send(Buffer.from("<svg xmlns='http://www.w3.org/2000/svg'/>"))).toMatchObject({ ok: false, status: 415, error: "unsupported_type" });
    expect(await files()).toEqual([]);
  });
});

describe("тексты для человека (RU/EN, общий словарь steps.ts)", () => {
  it("heic_unreadable — по-русски и по-английски, без слов кода; список типов называет HEIC", () => {
    const ru = uploadErrorText("heic_unreadable", "ru");
    const en = uploadErrorText("heic_unreadable", "en");
    expect(ru).toContain("iPhone");
    expect(ru).not.toContain("heic_unreadable");
    expect(en).toContain("iPhone");
    expect(uploadErrorText("unsupported_type", "ru")).toContain("HEIC");
    expect(uploadErrorText("unsupported_type", "en")).toContain("HEIC");
  });
});
