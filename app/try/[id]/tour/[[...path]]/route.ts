// `/try/<id>/tour/…` — та же страница `/demo` для загруженного плана (план agent-trial-08). Вся логика и проверки — `lib/trial/tour.ts`;
// данные — последняя опубликованная версия задания (`latestBundle`), запасной — `demo-data.json`. Тур не открывается — человеку
// страница-заглушка на его языке (`?lang=`, иначе язык браузера) со ссылкой на страницу задания (T-20261110-07). Ссылка покупателя
// до «Подтвердить планировку» агента — заглушка «Ссылка не активирована» (`lib/trial/buyer-gate.ts`, T-20261112-40). Снятый / просроченный тур
// партнёра и несуществующий номер — одна заглушка «Эта ссылка больше не действует» (Z177-n40).
import { requestGate } from "@/lib/trial/buyer-gate";
import { langFromAccept, parseLang } from "@/lib/trial/i18n";
import { latestBundle } from "@/lib/trial/repo-bundle";
import { jobView } from "@/lib/trial/repo-public";
import { openTourId } from "@/lib/trial/open-id";
import { sourceRow } from "@/lib/trial/repo-source";
import { tourResponse } from "@/lib/trial/tour";
import { vidTura } from "@/lib/trial/tour-novyj";
import { ensureJobRelease } from "@/lib/trial/tour-bundle";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

export async function GET(req: Request, ctx: { params: Promise<{ id: string; path?: string[] }> }): Promise<Response> {
  const { id, path } = await ctx.params;
  const q = new URL(req.url).searchParams;
  const lang = parseLang(q.get("lang")) ?? langFromAccept(req.headers.get("accept-language"));
  // задание партнёра: тур только живой (готово, не снято, срок не вышел); прочие ручки /try ему закрыты (`open-id.ts`). Закрытый тур отвечает
  // ровно как «нет такого задания» (Z177-n40): покупателю — страница «Эта ссылка больше не действует» вместо сырого JSON; было ли задание — не видно
  if (!(await openTourId(id))) return tourResponse(id, path ?? [], { view: async () => undefined, stub: { lang } });
  return tourResponse(id, path ?? [], { view: jobView, latest: latestBundle, pin: ensureJobRelease, stub: { lang, k: q.get("k") },
    gate: requestGate(req), source: sourceRow, ifNoneMatch: req.headers.get("if-none-match"), keyed: q.has("k"), acceptEncoding: req.headers.get("accept-encoding"),
    vid: vidTura(q, req.headers.get("sec-fetch-dest"), lang) });
}
