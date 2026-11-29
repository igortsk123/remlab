// «Взято с сайта» под таблицей комнат Э2 (T-try-imya-fajla, владелец TG 2247): воркер нашёл объявление по имени загруженного файла в наших
// index.csv (`tools/floorplan/etazhi/s_sajta.py`) и пустил его числа в таблицу как текст объявления по ссылке. Здесь — только слова строки:
// «Взято с сайта Этажей: общая 87,5 м², кухня 12 м²» + ссылка отдельно. Чисел нет — строки нет (по одной ссылке нечего показывать).

import type { TrialKomnatySajt } from "@/contracts/trial";
import { textOf, type TrialLang } from "@/lib/trial/i18n";
import { showNum } from "@/lib/trial/komnaty-form";

export function sajtLine(sajt: TrialKomnatySajt | null | undefined, lang: TrialLang): string | null {
  if (!sajt) return null;
  const t = textOf(lang).komnaty;
  const parts = ([[t.sajtTotal, sajt.total], [t.sajtLiving, sajt.living], [t.sajtKitchen, sajt.kitchen]] as const)
    .filter(([, v]) => v !== null)
    .map(([w, v]) => `${w} ${showNum(v, lang)} ${t.m2}`);
  return parts.length ? `${t.sajt}: ${parts.join(", ")}` : null;
}
