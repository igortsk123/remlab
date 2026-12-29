// «Примеры кода» в документации API (Z177-n55, макет v3, владелец TG 656): чистые функции без React — язык, шаги, подстановка ключа, имена файлов, .zip.
// Тексты — `primery-koda-text.ts`. Страница `components/partner-docs/PrimeryKoda.tsx` только показывает то, что считается здесь.

import { PRIMERY_TEXT } from "@/lib/partner-api/primery-koda-text";

/** Метка ключа в тексте примера: страница заменяет её на созданный ключ. */
export const PRIMERY_KEY_MARK = "ВАШ_КЛЮЧ";
/** Где ключ живёт до закрытия вкладки (sessionStorage): не в базе и не на диске — «ключ показываем один раз, не храним». */
export const PRIMERY_KEY_STORE = "rl-primery-key";

export type Lang = keyof typeof PRIMERY_TEXT;
export type Step = 1 | 2 | 3 | 4;

type LangInfo = { id: Lang; tab: string; file: string; mime: string; run: string; need: string; aria: string; withOutput: boolean };

/** Порядок вкладок как в макете; `withOutput` — пример прогнан на стенде, вывод под ним настоящий (cURL печатает ещё и сырые ответы — вывод к нему не прикладываем). */
export const LANGS: readonly LangInfo[] = [
  { id: "curl", tab: "cURL", file: "primer.sh", mime: "text/x-shellscript", run: "bash primer.sh plan.pdf flat-1024", need: "curl, jq", aria: "cURL", withOutput: false },
  { id: "python", tab: "Python", file: "primer.py", mime: "text/x-python", run: "python primer.py plan.pdf flat-1024", need: "Python 3.8+, requests", aria: "Python", withOutput: true },
  { id: "js", tab: "JavaScript", file: "primer-node.mjs", mime: "text/javascript", run: "node primer-node.mjs plan.pdf flat-1024", need: "Node.js 18+", aria: "JavaScript", withOutput: true },
  { id: "php", tab: "PHP", file: "primer.php", mime: "text/x-php", run: "php primer.php plan.pdf flat-1024", need: "PHP 7.4+, curl", aria: "PHP", withOutput: false },
  { id: "csharp", tab: "C#", file: "Primer.cs", mime: "text/x-csharp", run: "dotnet run -- plan.pdf flat-1024", need: ".NET 6+", aria: "C#", withOutput: false },
];
export const DEFAULT_LANG: Lang = "curl"; // как в «Быстром старте»: cURL везде первый (замечание c5 по n55)

export const langInfo = (id: Lang): LangInfo => LANGS.find((l) => l.id === id)!;
export const isLang = (v: unknown): v is Lang => LANGS.some((l) => l.id === v);

export const STEPS: readonly { n: Step; title: string; why: string }[] = [
  { n: 1, title: "Отправить планировку", why: "Отдаёте файл плана — получаете номер задания" },
  { n: 2, title: "Дождаться готовности", why: "Спрашиваем раз в 30 секунд; обычно 4–10 минут" },
  { n: 3, title: "Забрать тур и чертёж", why: "Ссылка на 3D-тур и чертёж (файл SVG)" },
  { n: 4, title: "Если ошибка", why: "Код и подсказка; 429 и 503 — повторить позже" },
];

/** Строки (с 1, включительно), которые подсвечиваются на выбранном шаге. Шаг 4 — функция запроса с разбором ошибки; проверяет тест. */
export const STEP_LINES: Record<Lang, Record<Step, readonly [number, number]>> = {
  curl: { 1: [31, 34], 2: [36, 42], 3: [44, 50], 4: [10, 29] },
  python: { 1: [36, 40], 2: [42, 48], 3: [50, 58], 4: [20, 33] },
  js: { 1: [34, 40], 2: [42, 48], 3: [50, 59], 4: [17, 32] },
  php: { 1: [45, 48], 2: [50, 56], 3: [58, 67], 4: [15, 43] },
  csharp: { 1: [39, 48], 2: [50, 58], 3: [60, 69], 4: [20, 37] },
};

/** Настоящий вывод Python- и JavaScript-примера на стенде (29.12, d1): печатают одно и то же. */
export const STAND_OUTPUT = [
  "Принята, номер g5v5k80Lw5wenawNuxik9w",
  "Статус: queued",
  "Статус: running",
  "…",
  "Статус: ready",
  "Тур: https://rem-lab.online/try/…/tour?quiz=1",
  "Чертёж: plan.svg",
].join("\n");
export const STAND_OUTPUT_LABEL = "Вывод · стенд 29.12";

export const linesOf = (lang: Lang): readonly string[] => PRIMERY_TEXT[lang];

/** Ключ годится для подстановки в код: без пробелов, кавычек и обратной косой — иначе строка примера сломается. */
export const keyOk = (k: unknown): k is string => typeof k === "string" && /^[A-Za-z0-9_.-]{8,200}$/.test(k);

/** Текст файла: метка `ВАШ_КЛЮЧ` заменена на ключ (если он есть); конец — перевод строки. */
export function fileText(lang: Lang, key: string | null = null): string {
  const t = linesOf(lang).join("\n") + "\n";
  return key && keyOk(key) ? t.split(PRIMERY_KEY_MARK).join(key) : t;
}

/** Что попадёт в буфер по «Копировать»: ровно то, что на экране. */
export const copyText = fileText;

/** Строка, разрезанная на куски «обычный текст / ключ» — страница красит ключ плашкой. */
export function splitKey(line: string, key: string | null): { t: string; key: boolean }[] {
  const shown = key && keyOk(key) ? key : null;
  const parts = line.split(PRIMERY_KEY_MARK);
  const out: { t: string; key: boolean }[] = [];
  parts.forEach((p, i) => {
    if (p) out.push({ t: p, key: false });
    if (i < parts.length - 1) out.push({ t: shown ?? PRIMERY_KEY_MARK, key: true });
  });
  return out;
}

/** Строка в границах шага (номер с 1). */
export const inStep = (lang: Lang, step: Step, line: number): boolean => line >= STEP_LINES[lang][step][0] && line <= STEP_LINES[lang][step][1];

// ——— .zip без пакетов: файлы «как есть» (без сжатия, метод 0), имена в UTF-8 ———

const CRC = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    t[n] = c >>> 0;
  }
  return t;
})();
export function crc32(b: Uint8Array): number {
  let c = 0xffffffff;
  for (let i = 0; i < b.length; i++) c = CRC[(c ^ b[i]!) & 0xff]! ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

export function makeZip(files: { name: string; text: string }[], now: Date = new Date()): Uint8Array {
  const enc = new TextEncoder();
  const dosTime = (now.getUTCHours() << 11) | (now.getUTCMinutes() << 5) | (now.getUTCSeconds() >> 1);
  const dosDate = (Math.max(now.getUTCFullYear() - 1980, 0) << 9) | ((now.getUTCMonth() + 1) << 5) | now.getUTCDate();
  const parts: Uint8Array[] = [];
  const central: Uint8Array[] = [];
  let offset = 0;
  const u16 = (v: DataView, o: number, n: number) => v.setUint16(o, n, true);
  const u32 = (v: DataView, o: number, n: number) => v.setUint32(o, n >>> 0, true);
  for (const f of files) {
    const name = enc.encode(f.name);
    const data = enc.encode(f.text);
    const crc = crc32(data);
    const head = new Uint8Array(30 + name.length);
    const hv = new DataView(head.buffer);
    u32(hv, 0, 0x04034b50); u16(hv, 4, 20); u16(hv, 6, 0x0800); u16(hv, 8, 0); u16(hv, 10, dosTime); u16(hv, 12, dosDate);
    u32(hv, 14, crc); u32(hv, 18, data.length); u32(hv, 22, data.length); u16(hv, 26, name.length); u16(hv, 28, 0);
    head.set(name, 30);
    const cen = new Uint8Array(46 + name.length);
    const cv = new DataView(cen.buffer);
    u32(cv, 0, 0x02014b50); u16(cv, 4, 20); u16(cv, 6, 20); u16(cv, 8, 0x0800); u16(cv, 10, 0); u16(cv, 12, dosTime); u16(cv, 14, dosDate);
    u32(cv, 16, crc); u32(cv, 20, data.length); u32(cv, 24, data.length); u16(cv, 28, name.length); u32(cv, 42, offset);
    cen.set(name, 46);
    parts.push(head, data);
    central.push(cen);
    offset += head.length + data.length;
  }
  const cenSize = central.reduce((s, c) => s + c.length, 0);
  const end = new Uint8Array(22);
  const ev = new DataView(end.buffer);
  u32(ev, 0, 0x06054b50); u16(ev, 8, files.length); u16(ev, 10, files.length); u32(ev, 12, cenSize); u32(ev, 16, offset);
  const all = [...parts, ...central, end];
  const out = new Uint8Array(all.reduce((s, p) => s + p.length, 0));
  let o = 0;
  for (const p of all) { out.set(p, o); o += p.length; }
  return out;
}

/** Все пять файлов для .zip (с ключом, если он создан). */
export const zipFiles = (key: string | null): { name: string; text: string }[] => LANGS.map((l) => ({ name: l.file, text: fileText(l.id, key) }));
export const ZIP_NAME = "primery-remontlab-api.zip";

// ——— Плашка ключа: три вида (макет v3) ———

/** `have` — у партнёра есть ключ, метка остаётся («ВАШ_КЛЮЧ → ваш ключ · Ключи →»); `none` — ключей нет («Создать ключ»); `filled` — ключ подставлен. */
export type KeyBar = "have" | "none" | "filled";
export function keyBar(input: { key: string | null; serverNone: boolean; created: boolean }): KeyBar {
  if (input.key && keyOk(input.key)) return "filled";
  return input.serverNone && !input.created ? "none" : "have";
}
