// Отчёт «Планировки за период по офисам и ключам» (Z134, договор: акт за период). Чистые функции без базы — их зовут и сервер, и экран.
// Что считаем: планировки, которые СПИСАНЫ из пакета в периоде (строка журнала «charge» — списание по готовому результату; готовность, а не отправка)
// и продления тура на 365 дней («extend», тоже по одной планировке). Сутки — по Москве, как в договоре.

export type ReportRow = {
  /** Код офиса из поля `office` (пусто — «без офиса»). */
  office: string;
  /** Название ключа (или его начало); null — задание принято до учёта ключей. */
  key: string | null;
  keyActive: boolean;
  plans: number;
  extends: number;
};
export type Report = { from: string; to: string; rows: ReportRow[]; totalPlans: number; totalExtends: number };

export const NO_OFFICE = "без офиса";
export const NO_KEY = "ключ не указан";
const DAY = /^(\d{4})-(\d{2})-(\d{2})$/;
export const MAX_DAYS = 366;

/** Дата «ГГГГ-ММ-ДД» (настоящий день календаря) или null. */
export function validDay(s: unknown): string | null {
  if (typeof s !== "string") return null;
  const m = DAY.exec(s);
  if (!m) return null;
  const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
  return d.toISOString().slice(0, 10) === s ? s : null;
}

/** Период `from…to` включительно (оба — дни по Москве). Перевёрнутый, длиннее года или с чужой датой — null. */
export function validPeriod(from: unknown, to: unknown): { from: string; to: string } | null {
  const a = validDay(from);
  const b = validDay(to);
  if (!a || !b || a > b) return null;
  const days = (Date.parse(`${b}T00:00:00Z`) - Date.parse(`${a}T00:00:00Z`)) / 86_400_000 + 1;
  return days <= MAX_DAYS ? { from: a, to: b } : null;
}

/** Текущий месяц по Москве: с первого числа по сегодня. */
export function defaultPeriod(now: Date = new Date()): { from: string; to: string } {
  const msk = new Date(now.getTime() + 3 * 3_600_000).toISOString().slice(0, 10);
  return { from: `${msk.slice(0, 8)}01`, to: msk };
}

export const keyTitle = (r: Pick<ReportRow, "key" | "keyActive">): string => (r.key === null ? NO_KEY : r.keyActive ? r.key : `${r.key} (отозван)`);

/** Строки отчёта → итоги. Порядок: офис (без офиса — последним), потом ключ. */
export function buildReport(from: string, to: string, rows: ReportRow[]): Report {
  const sorted = [...rows].sort((a, b) => {
    const ao = a.office === "" ? 1 : 0;
    const bo = b.office === "" ? 1 : 0;
    return ao - bo || a.office.localeCompare(b.office) || keyTitle(a).localeCompare(keyTitle(b));
  });
  return { from, to, rows: sorted, totalPlans: sorted.reduce((n, r) => n + r.plans, 0), totalExtends: sorted.reduce((n, r) => n + r.extends, 0) };
}

const ddmmyyyy = (d: string): string => `${d.slice(8, 10)}.${d.slice(5, 7)}.${d.slice(0, 4)}`;
export const periodLabel = (from: string, to: string): string => `${ddmmyyyy(from)} – ${ddmmyyyy(to)}`;

/** Ячейка CSV: кавычки и формулы (=, +, -, @) в начале — безопасно для Excel; разделитель «;» (русский Excel). */
function cell(v: string | number): string {
  const s = String(v);
  const safe = /^[=+\-@\t\r]/.test(s) && typeof v === "string" ? `'${s}` : s;
  return /[;"\r\n]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe;
}

/** Выгрузка для акта: Excel открывает сразу (BOM + «;»). Последняя строка — итого; планировок и продлений отдельно и вместе. */
export function csvOf(rep: Report): string {
  const head = ["Офис", "Ключ", "Планировок", "Продлений тура", "Списано из пакета"];
  const lines = [[`Планировки за период ${periodLabel(rep.from, rep.to)} (по Москве)`], head];
  for (const r of rep.rows) lines.push([r.office || NO_OFFICE, keyTitle(r), String(r.plans), String(r.extends), String(r.plans + r.extends)]);
  lines.push(["Итого", "", String(rep.totalPlans), String(rep.totalExtends), String(rep.totalPlans + rep.totalExtends)]);
  return `\uFEFF${lines.map((l) => l.map(cell).join(";")).join("\r\n")}\r\n`;
}
