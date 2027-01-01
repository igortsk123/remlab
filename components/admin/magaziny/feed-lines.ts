// Строки карточки фида (Z4220, №167, состояние fid экрана M4): чистая сборка из настоящего ответа ручки `fidy` — без React, сети и часов.
// Правило экрана: чего данные не дали — пишем «нет данных» (или «Не запускался», «—») СЕРЫМ; «нет данных» не бывает зелёным и не подменяется нулём.
// Подписи и порядок строк — состояние `fid` макета vozdukh/m4 (`maket-vse/sverka-en-dannye/izvlecheno.json`, фикстура Z3099).

import type { Fid } from "@/contracts/magaziny";
import { fmtDateTime } from "@/lib/admin/dates";
import { num, numOrNone } from "@/components/admin/magaziny/model";

export type FeedLine = { label: string; value: string; /** Данных нет: значение рисуем серым, обычным весом. */ muted: boolean; /** Строка-ссылка («Товары фида ›»). */ link: boolean };

const line = (label: string, value: string, muted = false, link = false): FeedLine => ({ label, value, muted, link });

/** Дата файла приходит из снимка без пояса («2026-12-29 13:18»). Сервер читает такие даты как UTC (`toIso` в `lib/admin/magaziny/snimok.ts`); здесь то же правило,
 *  иначе браузер прочёл бы её в своём поясе и владелец из другого пояса увидел бы другое время. Дата с поясом остаётся как есть. */
export function asUtc(s: string): string {
  const m = /^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})(:\d{2})?$/.exec(s.trim());
  return m ? `${m[1]}T${m[2]}${m[3] ?? ":00"}Z` : s;
}

/** Семь строк карточки фида по порядку макета. `nalichie` — «в наличии» магазина (`null` — фид наличие не отдаёт). */
export function feedLines(feed: Fid, domain: string, nalichie: number | null | undefined): FeedLine[] {
  const was = feed.poslednij_uspeshnyj.prinyato;
  const ok = feed.poslednij_uspeshnyj.kogda;
  const fajl = feed.fajl;
  return [
    line("Адрес", feed.url ?? `${domain}/…`),
    feed.sleduyushchij_start ? line("Следующий запуск", fmtDateTime(feed.sleduyushchij_start)) : line("Следующий запуск", "нет данных", true),
    fajl
      ? line("Файл фида", `${fajl.offerov === 0 ? "пусто" : `${num(fajl.offerov)} предложений`}${fajl.data_fajla ? ` · ${fmtDateTime(asUtc(fajl.data_fajla))}` : ""}`)
      : line("Файл фида", "нет данных", true),
    feed.zagruzhen ? line("Последний запуск", fmtDateTime(feed.zagruzhen)) : line("Последний запуск", "Не запускался", true),
    ok ? line("Последний успешный", `${fmtDateTime(ok)}${was !== null ? ` · ${num(was)}` : ""}`) : line("Последний успешный", `—${was !== null ? ` · ${num(was)}` : ""}`, true),
    line("Наличие в фиде", numOrNone(nalichie ?? null), (nalichie ?? null) === null),
    line("Товары фида", num(feed.tovarov), false, true),
  ];
}
