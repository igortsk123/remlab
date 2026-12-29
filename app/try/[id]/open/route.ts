import { agentActorOfRequest } from "@/lib/trial/agent-actor";
import { agentLinkOf } from "@/lib/trial/agent-link";
import { tryLoginOn } from "@/lib/trial/agent-switch";
import { TRIAL_HEADERS } from "@/lib/trial/config";
import { validId } from "@/lib/trial/http";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Z177 · зона Г. Постоянный адрес редактора для кабинета: `GET /try/<id>/open` → вошедшему (по cookie кабинета) 302 на его ссылку `/try/<id>?k=…`;
// без входа — на `/lk/vhod?next=/try/<id>/open` (вернёмся сюда после входа). Адрес без ключа можно хранить в закладках и показывать в списке заданий.
// Заголовки: `no-store` и `no-referrer` — ссылка с ключом не должна оседать в кэше и в Referer. Выключено (`TRY_LOGIN` не 1) — 404.
const text = (status: number, body: string): Response => new Response(body, { status, headers: { ...TRIAL_HEADERS, "content-type": "text/plain; charset=utf-8" } });
const esc = (s: string): string => s.replace(/&/g, "&amp;").replace(/</g, "&lt;");
/** Отказ человеку: короткая страница с viewport (на телефоне — крупно), а не голый текст. */
const page = (status: number, body: string): Response => new Response(
  `<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Редактор</title></head>` +
  `<body style="font:18px/1.5 system-ui,sans-serif;margin:0;padding:24px;color:#101828"><p>${esc(body)}</p></body></html>`,
  { status, headers: { ...TRIAL_HEADERS, "content-type": "text/html; charset=utf-8" } });
const to = (location: string): Response => new Response(null, { status: 302, headers: { ...TRIAL_HEADERS, location } });

const WHY: Record<string, string> = {
  forbidden: "У вас нет права править это задание.", not_found: "Задание не найдено.", not_editable: "Это задание по API: править его в редакторе нельзя.",
  gone: "Ссылка снята или срок её вышел.", not_saved: "Ключ редактора для этого задания не сохранён. Создайте задание заново.",
  keys_not_configured: "Редактор временно недоступен.", no_secret: "Редактор временно недоступен.",
};

export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (!tryLoginOn()) return text(404, "Not found");
  const { id } = await ctx.params;
  if (!validId(id)) return text(404, "Not found");
  const actor = await agentActorOfRequest(req);
  if (!actor) return to(`/lk/vhod?next=${encodeURIComponent(`/try/${id}/open`)}`);
  const r = await agentLinkOf(id, actor);
  if (!r.ok) return page(r.status, WHY[r.error] ?? "Не получилось открыть редактор.");
  return to(r.url);
}
