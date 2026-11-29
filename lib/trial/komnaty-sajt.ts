// «Взято с сайта» под таблицей комнат Э2 (T-try-imya-fajla, владелец TG 2247): воркер нашёл объявление по имени загруженного файла в наших
// index.csv (`tools/floorplan/etazhi/s_sajta.py`) и пустил его числа в таблицу как текст объявления по ссылке. Здесь — только слова строки,
// с тем, откуда число (владелец TG 2357: описание главнее листа, характеристики — ниже):
// «Взято с сайта Этажей: характеристики — общая 87,5 м², кухня 6 м²; описание — Кухня 11,2 м²» + ссылка отдельно. Чисел нет — строки нет.

import type { TrialKomnatySajt } from "@/contracts/trial";
import { textOf, type TrialLang } from "@/lib/trial/i18n";
import { showNum } from "@/lib/trial/komnaty-form";

export function sajtLine(sajt: TrialKomnatySajt | null | undefined, lang: TrialLang): string | null {
  if (!sajt) return null;
  const t = textOf(lang).komnaty;
  const har = ([[t.sajtTotal, sajt.total], [t.sajtLiving, sajt.living], [t.sajtKitchen, sajt.kitchen]] as const)
    .filter(([, v]) => v !== null)
    .map(([w, v]) => `${w} ${showNum(v, lang)} ${t.m2}`);
  const opis = (sajt.opisanie ?? []).map((x) => `${x.name} ${showNum(x.v, lang)} ${t.m2}`);
  const parts = [har.length ? `${t.sajtHar} — ${har.join(", ")}` : null, opis.length ? `${t.sajtOpis} — ${opis.join(", ")}` : null]
    .filter((x): x is string => x !== null);
  return parts.length ? `${t.sajt}: ${parts.join("; ")}` : null;
}
