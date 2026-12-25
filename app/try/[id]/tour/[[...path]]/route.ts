// `/try/<id>/tour/…` — та же страница `/demo` для загруженного плана (план agent-trial-08). Вся логика и проверки — `lib/trial/tour.ts`;
// данные — последняя опубликованная версия задания (`latestBundle`), запасной — `demo-data.json`. Тур не открывается — человеку
// страница-заглушка на его языке (`?lang=`, иначе язык браузера) со ссылкой на страницу задания (T-20261110-07). Ссылка покупателя
// до «Подтвердить планировку» агента — заглушка «Ссылка не активирована» (`lib/trial/buyer-gate.ts`, T-20261112-40).
import { requestGate } from "@/lib/trial/buyer-gate";
import { langFromAccept, parseLang } from "@/lib/trial/i18n";
import { latestBundle } from "@/lib/trial/repo-bundle";
import { jobView } from "@/lib/trial/repo-public";
import { fail } from "@/lib/trial/http";
import { openTourId } from "@/lib/trial/open-id";
import { sourceRow } from "@/lib/trial/repo-source";
import { tourResponse } from "@/lib/trial/tour";
import { vidTura } from "@/lib/trial/tour-novyj";
import { ensureJobRelease } from "@/lib/trial/tour-bundle";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

export async function GET(req: Request, ctx: { params: Promise<{ id: string; path?: string[] }> }): Promise<Response> {
  const { id, path } = await ctx.params;
  if (!(await openTourId(id))) return fail(404, "not_found");   // задание партнёра: тур только живой (готово, не снято, срок не вышел); прочие ручки /try ему закрыты (`open-id.ts`)
  const q = new URL(req.url).searchParams;
  const lang = parseLang(q.get("lang")) ?? langFromAccept(req.headers.get("accept-language"));
  return tourResponse(id, path ?? [], { view: jobView, latest: latestBundle, pin: ensureJobRelease, stub: { lang, k: q.get("k") },
    gate: requestGate(req), source: sourceRow, ifNoneMatch: req.headers.get("if-none-match"), keyed: q.has("k"), acceptEncoding: req.headers.get("accept-encoding"),
    vid: vidTura(q, req.headers.get("sec-fetch-dest"), lang) });
}
