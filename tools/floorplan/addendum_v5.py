#!/usr/bin/env python3
"""Добавка к заданию рисующего, v5 (T-20261130-risuyushchij-v5; совет 121 § 1в, урок 1103). ИСТОЧНИК функции `addendum` раннера кандидата снимка:
сборщик кандидата вставляет этот текст в `run_sb100.agent.py` вместо прежней `addendum` и сверяет хеш (в CI раннера нет — проверяется здесь).

Функцию `try_etazhi._iz_runnera` исполняет с одними `json`/`os`: всё внутри, никаких констант и импортов модуля.

  • N ≥ 2 квартир на листе (`listing.json → obyavlenie.kvartira_kn` = {K, N}, кладёт try_pripiska): ОДНА строка K of N, без кавычек и без цитаты объявления;
  • иначе — пусто: ни «From the listing», ни заглушки «no listing text…», ни «matches these numbers».
Объявление и его общую площадь рисующему НЕ даём (П4 сверяет план с той же площадью — иначе проверяет сам себя; масштаб по общей считает код после рисования).
Ключ `dlya_llm` в `listing.json` остаётся: `opus_agent.has_addendum` смотрит на ключ, без него лист уйдёт в «отказ без вызова»."""
import json


def addendum(plans, sid):
    d = json.load(open('%s/%s/listing.json' % (plans, sid), encoding='utf-8'))
    ob = d.get('obyavlenie') or {}
    if 'dlya_llm' not in ob:                       # ключ — условие вызова (`opus_agent.has_addendum`: без него лист уходит в «отказ без вызова»); ТЕКСТ объявления и его площадь агенту не отдаём (урок 1103)
        return ''
    kn = ob.get('kvartira_kn')
    k = kn.get('K') if isinstance(kn, dict) else None
    n = kn.get('N') if isinstance(kn, dict) else None
    if isinstance(k, int) and isinstance(n, int) and not isinstance(k, bool) and not isinstance(n, bool) and n >= 2 and 1 <= k <= n:
        return ('\n\nTrace apartment %d of the %d complete apartments on this sheet (counting left to right, then top to bottom); '
                'leave the others out.' % (k, n))
    return ''
