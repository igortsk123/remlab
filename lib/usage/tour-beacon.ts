// Маяк использования на странице тура покупателя (Z149-s1; шаг 1 плана `T-20261230-z149/plan.md`, сверка a14 п. 1–2).
// Файл маяка один — `components/usage/beacon.js` (его же гоняет тест `usage-events`); здесь он читается с диска (как шрифты счёта, `lib/partner/schet/shrift.ts`;
// в сборку его кладёт `outputFileTracingIncludes` в next.config.mjs) и вставляется в служебный скрипт тура (`injectTour`, `tour-page.ts`).
// Песочница тура режет любые /api/** и подменяет `fetch`/`sendBeacon` ДО страницы, поэтому маяку передаются НАСТОЯЩИЕ функции, взятые до подмены
// (`F` и `B` в служебном скрипте — та же дорога, что у пульса агента `pulseJs`); страница своим кодом по-прежнему не может звать /api/usage/*.
// Аналитика не должна ронять тур: нет файла — маяка нет, страница та же.
// Выключатель сбора — `USAGE_BUYER_TRACK` (пусто = выкл.): выкл. — HTML тура не меняется вовсе (и метка кэша та же); включён — маяк на странице покупателя,
// а какие компании считаются, решает приём (`lib/usage/buyer.ts:buyerTrackOn` — чужим 204 без записи). Режим просмотра агентом/сотрудником — маяка на странице нет.
// Страница в песочнице видит window.RemlabUsage (это нужно разметке тура, Z149-s2): события она отправить может, но только из закрытого списка и в пределах MAX_ROWS_PER_VISIT; прямым fetch/sendBeacon в /api/usage/* — нет (замечание a15 к s1, п. 4).

import { readFileSync } from "node:fs";
import path from "node:path";

/** Путь маяка от корня приложения — та же строка, что в next.config.mjs (`outputFileTracingIncludes`). */
export const BEACON_FILE = "components/usage/beacon.js";

/** Сбор по покупателю включён вообще (любое непустое значение `USAGE_BUYER_TRACK`); по компаниям отбирает приём. */
export function buyerTrackSwitch(env: Record<string, string | undefined> = process.env): boolean {
  return (env.USAGE_BUYER_TRACK ?? "").trim() !== "";
}

let kesh: string | null | undefined;

/** Текст маяка (читается один раз); нет файла — `null` и одна запись в лог. */
export function beaconSource(): string | null {
  if (kesh === undefined) {
    try {
      kesh = readFileSync(path.join(process.cwd(), BEACON_FILE), "utf8");
    } catch {
      kesh = null;
      console.warn(`usage: маяк ${BEACON_FILE} не прочитан — тур открывается без него`);
    }
  }
  return kesh;
}

/** Кусок служебного скрипта тура: маяк + запуск с настоящими `fetch`/`sendBeacon`. Вставляется ВНУТРИ скрипта `injectTour` (там живут `F` и `B`). `id` — уже проверенный номер задания. */
export function beaconJs(id: string): string {
  const src = beaconSource();
  if (!src) return "";
  return `(function(){try{
${src}
if(window.RemlabUsage)window.RemlabUsage.init({job:${JSON.stringify(id)},net:{beacon:typeof B==='function'?B:null,fetch:function(u,o){return F.call(window,u,o);}}});
}catch(e){}})();`;
}
