// «Доработать» на листе сотни (T-20261210-p-dorabotka; совет 262, п.3(б)): в режиме выбора рамка ставится на SVG версии листа,
// а не на колонку «Наш план», где у сотни iframe тура: у него свои координаты, и рамка ушла бы мимо. Метры для сервера считаются от
// viewBox ЭТОГО SVG (`geom.oblastIz`) — то же, что на странице этажей.

import type { Oblast } from "@/lib/etazhi/stranica/api";
import { oblastIz, viewBoxOf } from "@/lib/etazhi/stranica/geom";
import { stsena, type Stsena, type Vybor } from "@/lib/etazhi/stranica/stsena";
import { svgUrl } from "@/lib/etazhi/stranica/risunok";

/** Рамка черновика → область для ручки в метрах плана. null — рамки нет или у рисунка нет viewBox (считать не от чего). */
export function oblastSvg(v: Vybor, svg: string): Oblast | null {
  const vb = viewBoxOf(svg);
  if (!vb || (!v.ramka && !v.ves)) return null;
  return v.ves ? "ves_plan" : oblastIz(v.ramka!, vb, false);
}

type Opcii = { alt: string; pravit?: boolean; izmeneno?: () => void; sdelat?: typeof stsena };
export type Podmena = { stsena: Stsena; vernut: () => void };

/**
 * Скрыть всё, что сейчас в колонке (iframe тура, подписи), и поставить на его место рисунок версии с рамкой.
 * `vernut` убирает рисунок и возвращает скрытое как было (кнопка «× Отмена», «Отменить», смена листа).
 */
export function podmenitKolonku(kolonka: HTMLElement, svg: string, v: Vybor, o: Opcii): Podmena {
  const bylo = Array.from(kolonka.children) as HTMLElement[];
  const stalo = bylo.map((x) => x.hidden);
  bylo.forEach((x) => { x.hidden = true; });
  const s = (o.sdelat ?? stsena)(svgUrl(svg), o.alt, v, { pravit: o.pravit, izmeneno: o.izmeneno });
  kolonka.append(s);
  let vernuli = false;
  return {
    stsena: s,
    vernut: () => {
      if (vernuli) return;
      vernuli = true;
      s.remove();
      bylo.forEach((x, i) => { x.hidden = stalo[i]!; });
    },
  };
}
