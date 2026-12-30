// Старый адрес /lab/mesh-audit?page=N → единая страница проверки: раздел «Все товары», страница N (Z177-q32). Чужое и кривое значение страницы — первая страница.
import { ALL_SECTION } from "./sections";

export function auditToCheckHref(page: string | undefined): string {
  const n = /^[1-9][0-9]{0,5}$/.test(page ?? "") ? Number(page) : 1;
  return `/lab/mesh-check?s=${ALL_SECTION}${n > 1 ? `&p=${n}` : ""}`;
}
