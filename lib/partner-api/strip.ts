// Срез EXIF и метаданных при приёме файла партнёра (план partner-api-01 § «Защита»: «ПДн не берём — EXIF и метаданные PDF
// срезаем при приёме»; П5а). Без внешних пакетов, по устройству формата; изображение не перекодируем — байты картинки те же.
//  • JPEG — убираем APP1 (EXIF, XMP), APP13 (IPTC), APP3–APP12/APP15, APP2 кроме ICC, комментарии и всё после конца картинки
//    (MPF — вторые картинки со своим EXIF). Поворот из EXIF конвейер и так не берёт (PIL без exif_transpose) — видим то же, что раньше.
//  • PNG — tEXt, zTXt, iTXt (там же XMP), eXIf, tIME и всё после IEND. • WebP — куски EXIF и XMP, флаги VP8X.
//  • AVIF — содержимое элементов Exif и XMP (mime application/rdf+xml) зануляем на месте: длины и смещения не двигаются.
//  • PDF — на месте, той же длиной (таблица смещений остаётся верной): строки словаря /Info (и в сжатых потоках объектов),
//    потоки XMP (/Type /Metadata) — пробелами (сжатые — сжатыми пробелами той же длины), EXIF/XMP/комментарии во встроенных JPEG
//    (и под [/FlateDecode /DCTDecode] — пересжатыми той же длины). Данные потоков перескакиваем по /Length.
//    Не трогаем: подписи к пометкам, вложенные файлы — это содержимое документа, не свойства.
// Не разобрали устройство — StripFailed: файл не принимаем (обещание «ПДн не берём» — без исключений).

import { promises as fs } from "node:fs";
import { deflateRawSync, deflateSync, constants as Z, inflateSync } from "node:zlib";
import type { TrialMime } from "@/lib/trial/storage";

export class StripFailed extends Error {}

/** Предел распаковки одного сжатого потока PDF (Z130, r11 25.12): без него PDF в 300 КБ раздувался до сотен МБ (`inflateSync` синхронный и без
 *  предела: 15 МБ файла → до ~15 ГБ, mem_limit приложения 1 ГБ — падало бы всё приложение, не только ручка партнёра). Настоящие потоки малы:
 *  поток объектов — килобайты, JPEG под Flate — размером с сам файл (≤ 15 МБ). Больше предела — файл не принимаем (`StripFailed`, 415). */
export const INFLATE_MAX = 32 * 1024 * 1024;
const inflateCapped = (b: Buffer): Buffer => inflateSync(b, { maxOutputLength: INFLATE_MAX });
const fail = (why: string): never => { throw new StripFailed(why); };

/** Сколько файлов срезается разом на всё приложение (все партнёры вместе): файл читается в память целиком (до 15 МБ × 2–3 копии),
 *  места загрузок считаются по партнёру — без общего предела много партнёров разом уронили бы приложение (mem_limit 1g, приёмка a1 З5).
 *  Остальные ждут очереди: файл уже принят на том, в памяти ждущий не держит ничего. */
export const STRIP_MAX = 3;
const g = globalThis as unknown as { __remlabPartnerStrip?: { n: number; wait: Array<() => void> } };
const gate = () => (g.__remlabPartnerStrip ??= { n: 0, wait: [] });

async function stripSlot(): Promise<() => void> {
  const q = gate();
  if (q.n >= STRIP_MAX) await new Promise<void>((go) => q.wait.push(go));          // место передаёт отпустивший — счёт не меняется
  else q.n++;
  let done = false;
  return () => {
    if (done) return;
    done = true;
    const next = q.wait.shift();
    if (next) next(); else q.n--;
  };
}

/** Файл на томе — без свойств, подменой (читатель не видит половину файла). Возвращает новую длину. */
export async function stripFile(partPath: string, mime: TrialMime): Promise<number> {
  const release = await stripSlot();
  try {
    const src = await fs.readFile(partPath);
    const out = stripMeta(src, mime);
    if (out.equals(src)) return src.length;
    const tmp = `${partPath}.strip`;
    await fs.writeFile(tmp, out, { mode: 0o600 });
    await fs.rename(tmp, partPath);
    return out.length;
  } finally {
    release();
  }
}

export function stripMeta(buf: Buffer, mime: TrialMime): Buffer {
  switch (mime) {
    case "image/jpeg": return stripJpeg(buf);
    case "image/png": return stripPng(buf);
    case "image/webp": return stripWebp(buf);
    case "image/avif": return stripAvif(buf);
    case "application/pdf": return stripPdf(buf);
  }
}

// ── JPEG ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

/** Сегмент — свойство файла (а не картинки)? m — второй байт метки, p — содержимое после длины. */
function jpegMetaSegment(m: number, p: Buffer): boolean {
  if (m === 0xfe) return true;                                                     // COM
  if (m === 0xe0) return !p.subarray(0, 5).equals(Buffer.from("JFIF\0", "latin1")); // APP0: оставляем только JFIF
  if (m === 0xe2) return !p.subarray(0, 12).equals(Buffer.from("ICC_PROFILE\0", "latin1"));
  if (m === 0xee) return false;                                                    // APP14 Adobe — цветовое преобразование
  return m >= 0xe1 && m <= 0xef;                                                   // APP1 EXIF/XMP, APP13 IPTC, прочие APPn
}

/** SOF0…SOF15, кроме DHT (c4), JPG (c8) и DAC (cc) — заголовок кадра: размеры картинки. */
const isJpegFrame = (m: number): boolean => m >= 0xc0 && m <= 0xcf && m !== 0xc4 && m !== 0xc8 && m !== 0xcc;

function stripJpeg(b: Buffer): Buffer {
  if (b[0] !== 0xff || b[1] !== 0xd8) fail("jpeg: нет начала");
  const out: Buffer[] = [b.subarray(0, 2)];
  let i = 2;
  let frame = false, scan = false;                                                 // был ли заголовок кадра (размеры) и хоть один скан
  for (;;) {
    while (i < b.length && b[i] === 0xff && b[i + 1] === 0xff) i++;               // заполнитель перед меткой
    // обрыв (нет конца картинки) — отказ: файл урезан при отправке, партнёр узнает сразу (Z130 r8, находка 1), а не из `failed` через минуты
    if (i + 2 > b.length) fail("jpeg: нет конца картинки");
    if (b[i] !== 0xff) fail("jpeg: ждали метку");
    const m = b[i + 1]!;
    if (m === 0xd9) {                                                              // конец картинки; хвост (MPF и пр.) — не берём
      if (!frame || !scan) fail("jpeg: конец картинки без кадра или скана");
      out.push(b.subarray(i, i + 2));
      return Buffer.concat(out);
    }
    if ((m >= 0xd0 && m <= 0xd7) || m === 0x01) { out.push(b.subarray(i, i + 2)); i += 2; continue; }
    if (i + 4 > b.length) fail("jpeg: обрыв метки");
    const end = i + 2 + b.readUInt16BE(i + 2);
    if (end > b.length || end < i + 4) fail("jpeg: длина сегмента");
    if (isJpegFrame(m)) {                                                          // SOFn: точность 1 байт, высота и ширина по 2 — нули недопустимы
      if (end < i + 10 || b.readUInt16BE(i + 5) === 0 || b.readUInt16BE(i + 7) === 0) fail("jpeg: заголовок кадра");
      frame = true;
    }
    if (m === 0xda) scan = true;                                                   // скан без кадра ловит проверка на конце картинки (0xd9)
    if (!jpegMetaSegment(m, b.subarray(i + 4, end))) out.push(b.subarray(i, end));
    i = end;
    if (m === 0xda) {                                                              // данные скана — до следующей метки
      let j = i;
      while (j < b.length) {
        if (b[j] === 0xff && j + 1 < b.length) {
          const n = b[j + 1]!;
          if (n === 0x00 || (n >= 0xd0 && n <= 0xd7)) { j += 2; continue; }
          if (n !== 0xff) break;
        }
        j++;
      }
      out.push(b.subarray(i, Math.min(j, b.length)));
      i = j;
    }
  }
}

/** То же для JPEG внутри PDF — на месте: содержимое сегментов-свойств зануляем, длины те же. Было что чистить — true. */
function blankJpegInPlace(b: Buffer, start: number, end: number): boolean {
  if (b[start] !== 0xff || b[start + 1] !== 0xd8) return false;                   // не JPEG по факту — нечего чистить
  let i = start + 2, hit = false;
  while (i + 4 <= end && b[i] === 0xff) {
    const m = b[i + 1]!;
    if (m === 0xff) { i++; continue; }
    if (m === 0xda || m === 0xd9) break;                                           // дальше — картинка
    if ((m >= 0xd0 && m <= 0xd7) || m === 0x01) { i += 2; continue; }
    const segEnd = i + 2 + b.readUInt16BE(i + 2);
    if (segEnd > end || segEnd < i + 4) break;
    if (jpegMetaSegment(m, b.subarray(i + 4, segEnd)) && b.subarray(i + 4, segEnd).some((x) => x !== 0)) { b.fill(0, i + 4, segEnd); hit = true; }
    i = segEnd;
  }
  return hit;
}

// ── PNG ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

const PNG_SIG = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
const PNG_META = new Set(["tEXt", "zTXt", "iTXt", "eXIf", "tIME"]);

function stripPng(b: Buffer): Buffer {
  if (!b.subarray(0, 8).equals(PNG_SIG)) fail("png: нет подписи");
  const out: Buffer[] = [PNG_SIG];
  let i = 8;
  while (i + 12 <= b.length) {
    const end = i + 12 + b.readUInt32BE(i);
    if (end > b.length) fail("png: длина куска");
    const type = b.toString("latin1", i + 4, i + 8);
    if (!PNG_META.has(type)) out.push(b.subarray(i, end));
    if (type === "IEND") return Buffer.concat(out);
    i = end;
  }
  return fail("png: нет IEND");
}

// ── WebP ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

function stripWebp(b: Buffer): Buffer {
  if (b.toString("latin1", 0, 4) !== "RIFF" || b.toString("latin1", 8, 12) !== "WEBP") fail("webp: нет подписи");
  const riffEnd = Math.min(b.length, 8 + b.readUInt32LE(4));
  const out: Buffer[] = [];
  let i = 12;
  while (i + 8 <= riffEnd) {
    const size = b.readUInt32LE(i + 4);
    const end = i + 8 + size + (size & 1);
    if (i + 8 + size > riffEnd) fail("webp: длина куска");
    const type = b.toString("latin1", i, i + 4);
    if (type === "VP8X") {
      const c = Buffer.from(b.subarray(i, Math.min(end, riffEnd)));
      c[8] = c[8]! & ~0x0c;                                                        // флаги «есть EXIF» и «есть XMP»
      out.push(c);
    } else if (type !== "EXIF" && type !== "XMP ") out.push(b.subarray(i, Math.min(end, riffEnd)));
    i = end;
  }
  const body = Buffer.concat(out);
  const head = Buffer.alloc(12);
  head.write("RIFF", 0, "latin1"); head.writeUInt32LE(4 + body.length, 4); head.write("WEBP", 8, "latin1");
  return Buffer.concat([head, body]);
}

// ── AVIF (ISO BMFF) ─────────────────────────────────────────────────────────────────────────────────────────────────────────

type Box = { type: string; start: number; body: number; end: number };
function boxes(b: Buffer, from: number, to: number): Box[] {
  const r: Box[] = [];
  let i = from;
  while (i + 8 <= to) {
    let size = b.readUInt32BE(i), body = i + 8;
    if (size === 1) { if (i + 16 > to) fail("avif: обрыв"); size = Number(b.readBigUInt64BE(i + 8)); body = i + 16; }
    else if (size === 0) size = to - i;
    if (size < body - i || i + size > to) fail("avif: длина коробки");
    r.push({ type: b.toString("latin1", i + 4, i + 8), start: i, body, end: i + size });
    i += size;
  }
  return r;
}

const EMPTY_EXIF = Buffer.from([0, 0, 0, 0, 0x4d, 0x4d, 0, 0x2a, 0, 0, 0, 8, 0, 0, 0, 0, 0, 0]);

function stripAvif(src: Buffer): Buffer {
  const b = Buffer.from(src);
  const meta = boxes(b, 0, b.length).find((x) => x.type === "meta");
  if (!meta) return b;
  const kids = boxes(b, meta.body + 4, meta.end);
  const iinf = kids.find((x) => x.type === "iinf"), iloc = kids.find((x) => x.type === "iloc"), idat = kids.find((x) => x.type === "idat");
  if (!iinf) return b;
  const cstr = (p: number, end: number) => { const z = b.indexOf(0, p); if (z < 0 || z >= end) fail("avif: строка"); return [b.toString("latin1", p, z), z + 1] as const; };

  const metaIds = new Map<number, "exif" | "xmp">();
  const iv = b[iinf.body]!;
  for (const e of boxes(b, iinf.body + 4 + (iv === 0 ? 2 : 4), iinf.end)) {
    if (e.type !== "infe") continue;
    const v = b[e.body]!;
    if (v < 2) continue;                                                            // старые infe без типа элемента — не бывают в AVIF
    let p = e.body + 4;
    const id = v === 2 ? b.readUInt16BE(p) : b.readUInt32BE(p);
    p += (v === 2 ? 2 : 4) + 2;
    const type = b.toString("latin1", p, p + 4);
    p += 4;
    if (type === "Exif") metaIds.set(id, "exif");
    if (type === "mime") {
      const [, q] = cstr(p, e.end);
      const [ct] = cstr(q, e.end);
      if (/^application\/rdf\+xml/i.test(ct)) metaIds.set(id, "xmp");
    }
  }
  if (!metaIds.size) return b;
  if (!iloc) fail("avif: нет iloc");

  const v = b[iloc!.body]!;
  let p = iloc!.body + 4;
  const offSize = b[p]! >> 4, lenSize = b[p]! & 15, baseSize = b[p + 1]! >> 4, idxSize = v === 1 || v === 2 ? b[p + 1]! & 15 : 0;
  p += 2;
  const num = (n: number): number => {
    const x = n === 0 ? 0 : n === 4 ? b.readUInt32BE(p) : n === 8 ? Number(b.readBigUInt64BE(p)) : fail("avif: размер поля");
    p += n;
    return x;
  };
  const count = v < 2 ? b.readUInt16BE(p) : b.readUInt32BE(p);
  p += v < 2 ? 2 : 4;
  for (let k = 0; k < count; k++) {
    const id = v < 2 ? b.readUInt16BE(p) : b.readUInt32BE(p);
    p += v < 2 ? 2 : 4;
    let method = 0;
    if (v === 1 || v === 2) { method = b.readUInt16BE(p) & 15; p += 2; }
    p += 2;                                                                         // data_reference_index
    const base = num(baseSize);
    const extents = b.readUInt16BE(p);
    p += 2;
    for (let x = 0; x < extents; x++) {
      num(idxSize);
      const off = num(offSize), len = num(lenSize);
      const kind = metaIds.get(id);
      if (!kind) continue;
      const at = method === 0 ? base + off : method === 1 && idat ? idat.body + base + off : fail("avif: способ хранения");
      if (len === 0 || at + len > (method === 1 ? idat!.end : b.length)) fail("avif: границы элемента");
      if (kind === "xmp") { b.fill(0x20, at, at + len); continue; }
      // EXIF декодер AVIF проверяет (libavif: «Invalid Exif payload» — файл не откроется): кладём правильный пустой —
      // смещение заголовка 0, TIFF «MM», одна таблица без полей, дальше нули
      b.fill(0, at, at + len);
      if (x === 0) {
        if (len < EMPTY_EXIF.length) fail("avif: короткий Exif");
        EMPTY_EXIF.copy(b, at);
      }
    }
  }
  return b;
}

// ── PDF ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

const WS = new Set([0x00, 0x09, 0x0a, 0x0c, 0x0d, 0x20]);

/** Конец строки «(…)» с вложенными скобками и экранированием; i — на «(». */
function litEnd(s: string, i: number): number {
  let depth = 0;
  for (let j = i; j < s.length; j++) {
    const c = s[j];
    if (c === "\\") { j++; continue; }
    if (c === "(") depth++;
    else if (c === ")" && --depth === 0) return j;
  }
  return fail("pdf: строка без конца");
}

/** Конец словаря «<<…>>» (с вложенными словарями и строками); i — на «<<». Возвращает индекс после «>>». */
function dictEnd(s: string, i: number): number {
  let depth = 0;
  for (let j = i; j < s.length; j++) {
    const c = s[j];
    if (c === "(") { j = litEnd(s, j); continue; }
    if (c === "%") { while (j < s.length && s[j] !== "\n" && s[j] !== "\r") j++; continue; }
    if (c === "<" && s[j + 1] === "<") { depth++; j++; continue; }
    if (c === ">" && s[j + 1] === ">") { depth--; j++; if (depth === 0) return j + 1; continue; }
    if (c === "<") { const e = s.indexOf(">", j); if (e < 0) fail("pdf: hex без конца"); j = e; }
  }
  return fail("pdf: словарь без конца");
}

/** Все строки в [from, to) — пробелами той же длины; ссылки «N G R» внутри — в refs. */
function blankStrings(b: Buffer, s: string, from: number, to: number, refs?: Set<string>): void {
  for (let j = from; j < to; j++) {
    const c = s[j];
    if (c === "(") { const e = litEnd(s, j); b.fill(0x20, j + 1, e); j = e; continue; }
    if (c === "<" && s[j + 1] === "<") { j++; continue; }
    if (c === "<") { const e = s.indexOf(">", j); if (e < 0 || e > to) fail("pdf: hex без конца"); b.fill(0x20, j + 1, e); j = e; continue; }
  }
  if (refs) for (const m of s.slice(from, to).matchAll(/(\d+)\s+(\d+)\s+R\b/g)) refs.add(`${m[1]} ${m[2]}`);
}

type PdfObj = { num: number; gen: number; at: number; dict: [number, number] | null; data: [number, number] | null };

/** Конец данных потока: по /Length (число или ссылка «N G R» на объект-число), если за ним endstream; иначе — первый endstream. */
function streamEnd(s: string, from: number, dict: string, lens: () => Map<string, number>): number {
  const v = /\/Length\s+(?:(\d+)\s+(\d+)\s+R|(\d+))/.exec(dict);
  const len = v?.[3] !== undefined ? Number(v[3]) : v ? lens().get(`${v[1]} ${v[2]}`) : undefined;
  if (len !== undefined && from + len <= s.length && /^\s*endstream/.test(s.slice(from + len, from + len + 16))) return from + len;
  const e = s.indexOf("endstream", from);
  return e < 0 ? fail("pdf: поток без конца") : e;
}

/** Объекты «N G obj». Данные потоков перескакиваем (по /Length): «N G obj» в картинке или шрифте — не объект; иначе ложный объект
 *  дал бы лишний отказ, а ложный /Type /Metadata затёр бы кусок картинки (приёмка a1 З1). */
function pdfObjects(s: string): PdfObj[] {
  const r: PdfObj[] = [];
  let lenObjs: Map<string, number> | undefined;                                     // объекты-числа для /Length N G R (последний — правка)
  const lens = () => (lenObjs ??= new Map([...s.matchAll(/(?<![0-9])(\d+)\s+(\d+)\s+obj\s+(\d+)\s+endobj/g)].map((m) => [`${m[1]} ${m[2]}`, Number(m[3])])));
  const re = /(?<![0-9])(\d+)\s+(\d+)\s+obj\b/g;
  for (let m = re.exec(s); m; m = re.exec(s)) {
    let i = m.index + m[0].length;
    while (i < s.length && WS.has(s.charCodeAt(i))) i++;
    const o: PdfObj = { num: Number(m[1]), gen: Number(m[2]), at: m.index, dict: null, data: null };
    if (s.startsWith("<<", i)) {
      const e = dictEnd(s, i);
      o.dict = [i, e];
      let k = e;
      while (k < s.length && WS.has(s.charCodeAt(k))) k++;
      if (s.startsWith("stream", k)) {
        k += 6;
        if (s[k] === "\r") k++;
        if (s[k] === "\n") k++;
        o.data = [k, streamEnd(s, k, s.slice(i, e), lens)];
      }
      re.lastIndex = o.data ? o.data[1] : e;
    }
    r.push(o);
  }
  return r;
}

/** zlib-поток ровно в len байт. Сначала полностью правильный: заголовок + сжатое (не последний блок, с выравниванием) + хранимые
 *  блоки пробелов-добивки + adler32 (пробелы в конце потока объектов и XMP — пустое место). Не влез (добивке нужно около 10 байт) —
 *  обычное сжатие и пробелы после конца потока внутри /Length: читатели PDF (poppler, pdf.js) дочитывают поток до конца сжатого.
 *  Не влезло и так — null. */
export function zlibOfLength(plain: Buffer, len: number): Buffer | null {
  return zlibPadded(plain, len) ?? zlibTrailing(plain, len);
}

function zlibTrailing(plain: Buffer, len: number): Buffer | null {
  const z = deflateSync(plain, { level: 9 });
  return z.length > len ? null : Buffer.concat([z, Buffer.alloc(len - z.length, 0x20)]);
}

function zlibPadded(plain: Buffer, len: number): Buffer | null {
  const raw = deflateRawSync(plain, { level: 9, finishFlush: Z.Z_SYNC_FLUSH });
  const room = len - 6 - raw.length;                                                // под блоки добивки: 5 байт заголовка + до 65535 данных
  const k = Math.max(1, Math.ceil(room / 65540));
  const fill = room - 5 * k;
  if (fill < 0) return null;
  const parts: Buffer[] = [Buffer.from([0x78, 0xda]), raw];
  for (let i = 0, left = fill; i < k; i++) {
    const n = Math.min(65535, left);
    const h = Buffer.alloc(5);
    h[0] = i === k - 1 ? 1 : 0;
    h.writeUInt16LE(n, 1);
    h.writeUInt16LE(~n & 0xffff, 3);
    parts.push(h, Buffer.alloc(n, 0x20));
    left -= n;
  }
  const tail = Buffer.alloc(4);
  tail.writeUInt32BE(adler32(Buffer.concat([plain, Buffer.alloc(fill, 0x20)])), 0);
  parts.push(tail);
  return Buffer.concat(parts);
}

function adler32(b: Buffer): number {
  let a = 1, c = 0;
  for (let i = 0; i < b.length; i++) { a = (a + b[i]!) % 65521; c = (c + a) % 65521; }
  return ((c << 16) | a) >>> 0;
}

function stripPdf(src: Buffer): Buffer {
  const b = Buffer.from(src);
  const s = b.toString("latin1");
  if (!s.startsWith("%PDF-")) fail("pdf: нет подписи");                             // как у определения типа (`sniffMime`)
  const objs = pdfObjects(s);
  const byRef = new Map<string, PdfObj[]>();
  for (const o of objs) { const k = `${o.num} ${o.gen}`; byRef.set(k, [...(byRef.get(k) ?? []), o]); }
  const key = (o: PdfObj) => (o.dict ? s.slice(o.dict[0], o.dict[1]) : "");
  const intOf = (v: string | undefined): number | null => (v && /^\d+$/.test(v) ? Number(v) : null);
  const filterOf = (o: PdfObj) => {
    const d = key(o);
    const m = /\/Filter\s*(\[[^\]]*\]|\/[A-Za-z0-9]+)/.exec(d);
    return { filters: m ? [...m[1]!.matchAll(/\/([A-Za-z0-9]+)/g)].map((x) => x[1]!) : [], parms: /\/DecodeParms/.test(d) };
  };

  // 1. /Info — строки свойств документа (автор, программа, название, даты)
  const infoRefs = new Set<string>([...s.matchAll(/\/Info\s+(\d+)\s+(\d+)\s+R/g)].map((m) => `${m[1]} ${m[2]}`));
  const inStreams = new Set<number>();
  const strRefs = new Set<string>();
  for (const r of infoRefs) {
    const found = byRef.get(r);
    if (found?.length) { for (const o of found) if (o.dict) blankStrings(b, s, o.dict[0], o.dict[1], strRefs); }
    else inStreams.add(Number(r.split(" ")[0]));
  }
  for (const r of strRefs) for (const o of byRef.get(r) ?? []) {                     // строки, вынесенные в отдельные объекты
    if (o.data || infoRefs.has(r)) continue;
    const e = s.indexOf("endobj", o.at);
    if (e > 0) blankStrings(b, s, o.at, e);
  }
  // 1б. /Info в сжатом потоке объектов (PDF 1.5+)
  if (inStreams.size) {
    for (const o of objs) {
      if (!o.data || !/\/Type\s*\/ObjStm/.test(key(o))) continue;
      const first = intOf(/\/First\s+(\d+)/.exec(key(o))?.[1]), n = intOf(/\/N\s+(\d+)/.exec(key(o))?.[1]);
      const { filters, parms } = filterOf(o);
      if (first === null || n === null) continue;
      const raw = !filters.length;                                                  // несжатый поток объектов — чистим прямо в файле
      let plain: Buffer;
      try {
        if (!raw && (filters.length !== 1 || filters[0] !== "FlateDecode" || parms)) throw new Error("filter");
        plain = raw ? b.subarray(o.data[0], o.data[1]) : inflateCapped(b.subarray(o.data[0], o.data[1]));
      } catch { continue; }                                                         // не разобрали (или раздувается сверх предела) — не нашли /Info → отказ ниже
      const ps = plain.toString("latin1");
      const head = ps.slice(0, first!).trim().split(/\s+/).map(Number);
      let hit = false;
      for (let k = 0; k < n!; k++) {
        if (!inStreams.has(head[2 * k]!)) continue;
        const from = first! + head[2 * k + 1]!, to = k + 1 < n! ? first! + head[2 * k + 3]! : ps.length;
        blankStrings(plain, ps, from, to);
        inStreams.delete(head[2 * k]!);
        hit = true;
      }
      if (!hit || raw) continue;
      const z = zlibOfLength(plain, o.data[1] - o.data[0]);
      if (!z) fail("pdf: поток объектов не уложить в прежнюю длину");
      z!.copy(b, o.data[0]);
    }
    if (inStreams.size) fail("pdf: объект /Info не найден");
  }
  // 2. XMP — потоки /Type /Metadata (документа, страниц, картинок); 3. EXIF во встроенных JPEG
  for (const o of objs) {
    if (!o.data) continue;
    const d = key(o);
    const [a, e] = o.data;
    const { filters, parms } = filterOf(o);
    if (/\/Type\s*\/Metadata\b/.test(d) || /\/Subtype\s*\/XML\b/.test(d)) {
      if (!filters.length) b.fill(0x20, a, e);
      else if (filters.length === 1 && filters[0] === "FlateDecode" && !parms) {
        const z = zlibOfLength(Buffer.alloc(0), e - a);
        if (z) z.copy(b, a); else b.fill(0x20, a, e);                                // крошечный поток — пустое место
      } else fail("pdf: XMP в незнакомом сжатии");
    } else if (filters.includes("DCTDecode")) {
      if (filters.length === 1) blankJpegInPlace(b, a, e);
      else if (filters.length === 2 && filters[0] === "FlateDecode" && !parms) {      // JPEG, сжатый ещё раз (приёмка a1 З1)
        let jpg: Buffer;
        try { jpg = inflateCapped(b.subarray(a, e)); } catch { return fail("pdf: сжатый JPEG не распаковать (или он больше предела распаковки)"); }
        if (blankJpegInPlace(jpg, 0, jpg.length)) {
          const z = zlibOfLength(jpg, e - a);
          if (!z) fail("pdf: сжатый JPEG не уложить в прежнюю длину");
          z!.copy(b, a);
        }
      } else fail("pdf: JPEG в незнакомом сжатии");                                   // свойства фото не прочесть — не берём
    }
  }
  return b;
}
