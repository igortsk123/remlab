// Адрес тура `/try/<id>/tour/`, пока тур не открывается (T-20261110-07): человеку — короткая страница в цветах /try на его языке
// со ссылкой на страницу задания, а не голый текст «not ready». Машинным адресам (`version.json`, `demo-data.json`, файлы
// витрины) — по-прежнему текст (`lib/trial/tour.ts`).

import { noZoomHead } from "@/lib/page/no-zoom";
import { textOf, type TrialLang } from "@/lib/trial/i18n";

/** wait — тур ещё готовится (задание идёт / страница не закрепилась); failed — задание закрыто без тура; expired — срок тура /try вышел;
 *  gone — тура по ссылке нет: такого задания нет, кривой номер или тур партнёра снят / срок вышел (Z177-n40) — ОДНА страница, не выдаёт, было ли задание;
 *  inactive — ссылка покупателя до «Подтвердить планировку» агента (`buyer-gate.ts`): одна фраза владельца, без кнопок. */
export type StubKind = "wait" | "failed" | "gone" | "expired" | "inactive";
export type StubOpts = { lang: TrialLang; k?: string | null };

const ENT: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const esc = (s: string): string => s.replace(/[&<>"']/g, (c) => ENT[c] ?? c);
const KEY_RE = /^[A-Za-z0-9_-]{22}$/;

/** Страница задания `/try/<id>` с языком и ключом агента (ключ — только правильной формы). */
export function statusHref(id: string, o: StubOpts): string {
  const q = new URLSearchParams();
  if (o.k && KEY_RE.test(o.k)) q.set("k", o.k);
  q.set("lang", o.lang);
  return `/try/${encodeURIComponent(id)}?${q.toString()}`;
}

const CSS = `:root{color-scheme:light}*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;padding:24px 16px;
background:rgb(251 248 243);color:rgb(41 37 36);font:16px/1.5 Inter,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{width:100%;max-width:420px;background:#fff;border:1px solid rgb(231 229 228);border-radius:16px;padding:22px 20px;
box-shadow:0 1px 2px rgb(41 37 36/.06),0 4px 16px rgb(41 37 36/.06)}h1{font-size:20px;line-height:1.3;margin:0}
p{margin:8px 0 0;font-size:14px;color:rgb(87 83 78)}a{display:flex;align-items:center;justify-content:center;min-height:48px;
margin-top:12px;border-radius:12px;font-weight:600;text-decoration:none;border:1px solid rgb(176 106 74)}
a.p{background:rgb(176 106 74);color:#fff}a.p:hover{background:rgb(154 90 61)}a.s{color:rgb(154 90 61);background:#fff}
main[data-stub=inactive]{text-align:center;padding:28px 20px}main[data-stub=inactive] h1{font-size:19px;font-weight:600}`;

/** HTML страницы-заглушки; `self` — адрес самого тура (кнопка «Обновить»). */
export function stubHtml(kind: StubKind, id: string, self: string, o: StubOpts): string {
  const t = textOf(o.lang);
  const upload = `/try?lang=${o.lang}`;
  const [title, text, links]: [string, string, Array<[string, string, "p" | "s"]>] =
    kind === "inactive" ? [t.tour.inactive, "", []]
    : kind === "wait" ?[t.tour.waitTitle, t.tour.waitText, [[self, t.tour.refresh, "p"], [statusHref(id, o), t.tour.progress, "s"]]]
      : kind === "failed" ? [t.msg.failedTitle, t.tour.failText, [[upload, t.msg.upload, "p"], [statusHref(id, o), t.tour.status, "s"]]]
        : kind === "expired" ? [t.msg.expiredTitle, t.msg.expiredText, [[upload, t.msg.upload, "p"]]]
          : [t.tour.goneTitle, t.tour.goneText, [["/", t.tour.home, "p"]]];
  const a = links.map(([href, label, c]) => `<a class="${c}" href="${esc(href)}">${esc(label)}</a>`).join("");
  return `<!doctype html><html lang="${o.lang}"><head><meta charset="utf-8">${noZoomHead()}`
    + `<meta name="robots" content="noindex,nofollow"><title>${esc(title)}</title><style>${CSS}</style></head>`
    + `<body><main role="status" data-stub="${kind}"><h1>${esc(title)}</h1>${text ? `<p>${esc(text)}</p>` : ""}${a}</main></body></html>`;
}
