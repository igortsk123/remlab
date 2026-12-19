// Адрес тура `/try/<id>/tour` отдаёт оболочку, а карточки комнат, TRIAL() и allVariants — в прежней странице внутри её рамки.
// Утилитам, что читают страницу тура сами (замер, съёмка), нужен `?staryj=1` — прежний тур без оболочки (lib/trial/tour-novyj.ts).
export function bezObolochki(url) {
  const u = new URL(url);
  if (/\/try\/[A-Za-z0-9_-]{22}\/tour\/?$/.test(u.pathname)) u.searchParams.set("staryj", "1");
  return u.href;
}
