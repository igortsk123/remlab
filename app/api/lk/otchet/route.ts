// Отчёт «планировки за период по офисам и ключам». GET `?from=ГГГГ-ММ-ДД&to=ГГГГ-ММ-ДД` (включительно, по Москве; без параметров — текущий месяц),
// `&format=csv` — файл для акта. Нет сессии — 401; кривой период или длиннее 366 дней — 400 `bad_period`; частота — 429. Видят оба вида сотрудников.

import { json, gate } from "@/lib/lk/gate";
import { lkReport } from "@/lib/lk/otchet";
import { csvOf, defaultPeriod, validPeriod } from "@/lib/lk/otchet-view";

export const dynamic = "force-dynamic";

export async function GET(req: Request): Promise<Response> {
  const g = await gate(req, "lk-otchet", 60, { perm: "finance.view", readStopped: true });   // отчёт — чтение: остановленному он тоже нужен для акта
  if (g instanceof Response) return g;
  const sp = new URL(req.url).searchParams;
  const dflt = defaultPeriod();
  const period = validPeriod(sp.get("from") ?? dflt.from, sp.get("to") ?? dflt.to);
  if (!period) return json({ error: "bad_period" }, 400);
  const rep = await lkReport(g.id, period.from, period.to);
  if (sp.get("format") !== "csv") return json(rep);
  return new Response(csvOf(rep), { status: 200, headers: {
    "Content-Type": "text/csv; charset=utf-8", "Cache-Control": "no-store",
    "Content-Disposition": `attachment; filename="planirovki-${period.from}_${period.to}.csv"`,
  } });
}
