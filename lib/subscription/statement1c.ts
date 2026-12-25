// Выписка банка формата 1С (`1CClientBankExchange`): разбор в список платёжных поручений. Чистая функция — без базы и без сети.
// Кодировка файла: UTF-8, Windows-1251 (обычно) или DOS (cp866); берём ту, что сходится, по заголовку `Кодировка=`.

export type BankDoc = { docNo: string; docDate: string; amountKop: number; payerInn: string; payerName: string; receiverInn: string; purpose: string };
export type Statement = { docs: BankDoc[]; skipped: number };

const decode = (buf: Uint8Array, label: string): string => new TextDecoder(label).decode(buf);

/** Текст файла: UTF-8, если он целиком валиден; иначе по значению `Кодировка=` (DOS → cp866, остальное → Windows-1251). */
export function decodeStatement(buf: Uint8Array): string {
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(buf).replace(/^\uFEFF/, "");
  } catch {
    const head = decode(buf.subarray(0, 400), "latin1");
    return /=\s*DOS\b/i.test(head) ? decode(buf, "ibm866") : decode(buf, "windows-1251");
  }
}

const ddmmyyyy = (s: string): string | null => {
  const m = /^(\d{2})\.(\d{2})\.(\d{4})$/.exec(s.trim());
  if (!m) return null;
  const iso = `${m[3]}-${m[2]}-${m[1]}`;
  const d = new Date(`${iso}T00:00:00Z`);
  return Number.isNaN(d.getTime()) || d.toISOString().slice(0, 10) !== iso ? null : iso;
};

/** «19890.00» / «19 890,5» → копейки; не число или не больше нуля → null. */
export function kopecks(s: string): number | null {
  const t = s.replace(/[\s\u00a0]/g, "").replace(",", ".");
  if (!/^\d+(\.\d{1,2})?$/.test(t)) return null;
  const [r, k = ""] = t.split(".");
  const v = Number(r) * 100 + Number(k.padEnd(2, "0"));
  return Number.isSafeInteger(v) && v > 0 ? v : null;
}

/** Разобрать выписку. Берутся только поступления НАМ (`ПолучательИНН` — наш ИНН): списания и чужие строки в счёт `skipped`. Нет заголовка → ошибка. */
export function parseStatement(input: Uint8Array | string, ourInn: string): Statement {
  const text = typeof input === "string" ? input : decodeStatement(input);
  const lines = text.split(/\r?\n/);
  if (!/^\s*1CClientBankExchange/i.test(lines[0] ?? "")) throw new Error("not_1c");
  const docs: BankDoc[] = [];
  let skipped = 0;
  let cur: Record<string, string> | null = null;
  for (const raw of lines) {
    const line = raw.trim();
    if (/^СекцияДокумент/i.test(line)) { cur = {}; continue; }
    if (/^КонецДокумента/i.test(line)) {
      if (cur) {
        const amount = kopecks(cur.Сумма ?? ""), date = ddmmyyyy(cur.Дата ?? "");
        if (cur.ПолучательИНН === ourInn && amount && date && cur.Номер) {
          docs.push({
            docNo: cur.Номер.trim(), docDate: date, amountKop: amount, payerInn: (cur.ПлательщикИНН ?? "").replace(/\D/g, ""),
            payerName: (cur.Плательщик1 ?? cur.Плательщик ?? "").trim(), receiverInn: cur.ПолучательИНН, purpose: (cur.НазначениеПлатежа ?? "").trim(),
          });
        } else skipped++;
      }
      cur = null;
      continue;
    }
    if (!cur) continue;
    const eq = line.indexOf("=");
    if (eq > 0) cur[line.slice(0, eq).trim()] = line.slice(eq + 1);
  }
  return { docs, skipped };
}
