// Разбор инструкции партнёру (`docs/partner-api-v1/README.md`) в блоки страницы «Инструкция для программиста» (Z119, владелец TG 5188).
// Только то, что есть в инструкции: заголовки #/##/###, абзацы, списки «- » и «1. » (продолжение — строкой с отступом), таблицы, блоки ```кода```;
// в строке — `код`, **жирный**, [текст](ссылка). Без сторонних пакетов и без HTML из текста: страница рисует блоки сама.

export type Inline = { t: "text" | "code" | "b"; v: string } | { t: "a"; v: string; href: string };
export type Block =
  | { t: "h"; level: 1 | 2 | 3; text: string; id: string }
  | { t: "p"; inl: Inline[] }
  | { t: "ul" | "ol"; items: Inline[][] }
  | { t: "table"; head: Inline[][]; rows: Inline[][][] }
  | { t: "code"; lang: string; text: string };

/** Якорь раздела: строчные буквы (кириллица тоже), цифры, дефисы. */
export function slug(text: string): string {
  return text
    .toLowerCase()
    .replace(/`/g, "")
    .replace(/[^\p{L}\p{N}]+/gu, "-")
    .replace(/^-+|-+$/g, "");
}

/** Строка → куски: `код` (внутри ничего не разбираем), **жирный**, [текст](ссылка). */
export function inline(s: string): Inline[] {
  const out: Inline[] = [];
  const re = /`([^`]+)`|\*\*([^*]+)\*\*|\[([^\]]+)\]\(([^)\s]+)\)/g;
  let last = 0;
  for (let m = re.exec(s); m; m = re.exec(s)) {
    if (m.index > last) out.push({ t: "text", v: s.slice(last, m.index) });
    if (m[1] !== undefined) out.push({ t: "code", v: m[1] });
    else if (m[2] !== undefined) out.push({ t: "b", v: m[2] });
    else out.push({ t: "a", v: m[3]!.replace(/^`|`$/g, ""), href: m[4]! });
    last = re.lastIndex;
  }
  if (last < s.length) out.push({ t: "text", v: s.slice(last) });
  return out;
}

const cells = (line: string): string[] => line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
const isSep = (line: string): boolean => /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/.test(line);
const LIST = /^(\s*)(-|\d+\.)\s+(.*)$/;

export function parse(md: string): Block[] {
  const L = md.replace(/\r\n/g, "\n").split("\n");
  const out: Block[] = [];
  let i = 0;
  while (i < L.length) {
    const line = L[i]!;
    if (!line.trim()) {
      i++;
      continue;
    }
    const fence = /^```(\S*)\s*$/.exec(line);
    if (fence) {
      const body: string[] = [];
      for (i++; i < L.length && !/^```\s*$/.test(L[i]!); i++) body.push(L[i]!);
      i++;
      out.push({ t: "code", lang: fence[1] ?? "", text: body.join("\n") });
      continue;
    }
    const h = /^(#{1,3})\s+(.*)$/.exec(line);
    if (h) {
      const text = h[2]!.trim();
      out.push({ t: "h", level: h[1]!.length as 1 | 2 | 3, text, id: slug(text) });
      i++;
      continue;
    }
    if (line.trim().startsWith("|") && i + 1 < L.length && isSep(L[i + 1]!)) {
      const head = cells(line).map(inline);
      const rows: Inline[][][] = [];
      for (i += 2; i < L.length && L[i]!.trim().startsWith("|"); i++) rows.push(cells(L[i]!).map(inline));
      out.push({ t: "table", head, rows });
      continue;
    }
    const li = LIST.exec(line);
    if (li) {
      const kind = li[2] === "-" ? "ul" : "ol";
      const items: string[] = [];
      while (i < L.length) {
        const m = LIST.exec(L[i]!);
        if (m && (m[2] === "-" ? "ul" : "ol") === kind && m[1]!.length === 0) {
          items.push(m[3]!);
          i++;
        } else if (L[i]!.trim() && /^\s+/.test(L[i]!) && items.length) {
          items[items.length - 1] += " " + L[i]!.trim();             // продолжение пункта строкой с отступом
          i++;
        } else break;
      }
      out.push({ t: kind, items: items.map(inline) });
      continue;
    }
    const para: string[] = [];
    while (i < L.length && L[i]!.trim() && !/^(```|#{1,3}\s)/.test(L[i]!) && !LIST.exec(L[i]!) && !L[i]!.trim().startsWith("|")) para.push(L[i++]!.trim());
    out.push({ t: "p", inl: inline(para.join(" ")) });
  }
  return out;
}

/** Разделы для оглавления: заголовки второго уровня. */
export const toc = (blocks: Block[]): { id: string; text: string }[] =>
  blocks.flatMap((b) => (b.t === "h" && b.level === 2 ? [{ id: b.id, text: b.text }] : []));
