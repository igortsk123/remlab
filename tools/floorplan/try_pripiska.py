#!/usr/bin/env python3
"""T-pravila-98-c2 (совет 112 § ❗, переделка цикла 1): приписка к заданию Opus (читатель плана) — ТОЛЬКО «какую квартиру рисовать».

Зачем. На листе с двумя и более целыми квартирами таблица Э2 берёт одну (`try_etazhi.odna_kvartira`: выбор человека на Э2 — `komnaty-kvartira.txt`,
`vybor_cheloveka`; нет выбора — квартира, чья сумма ближе к общей из объявления), а Opus не знал какую и мог нарисовать другую: правки человека легли бы
не на ту квартиру. Здесь одна строка по-английски, без чисел человека:
    Trace apartment K of N (counting complete apartments left to right, then top to bottom).

ЧЕГО ЗДЕСЬ НЕТ (нарочно; С1 плана try-skvoznoy-02 и урок 1103: слова и числа человека до рисования агенту не идут, а сторож П4 сверяет план с той же площадью):
  • площади от человека — ни рук, ни слов в таблице, ни текста загрузки (в цикле 1 они были — убраны);
  • комментария человека с Э2 — он живёт только в журнале задания (`komnaty_pravki.comment`), Opus его не получает;
  • площади из объявления: объявление на этом пути в добавку агента сейчас не идёт вовсе (`Ctx.obyavlenie` = '', добавка — заглушка NO_LISTING),
    значит «дубля в dlya_llm» нет, но и нужды нет: какую квартиру рисовать теперь говорит строка K of N; новый вход для Opus + круг со сторожем П4 не заводим.

K и N — из `<задание>/komnaty.json → kvartira` (`{'apartments': N, 'vzyata': K, …}`): это ровно то, что записал `komnaty_step` после вызова `odna_kvartira(…,
vzyat=vybor_cheloveka(wd))` — человек выбрал → его, нет → по умолчанию. Одна запись на таблицу и на приписку: расхождения таблицы и плана быть не может, своей копии
выбора здесь нет. Одна квартира / старый ответ без `apartments` / нет таблицы — `kvartira` пусто — строки нет.

ВЫКЛЮЧАТЕЛЬ: `tools/scout/rules/try-pripiska.json#enabled` (умолчание false). Выкл — `pripisat` не открывает файлов на запись: `listing.json` и задание Opus побайтно как
были. Вызов — из `try_etazhi.run_job` перед агентом. Чистые функции, ничего не бросают, модель не зовут ($0).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
RULES_PATH = HERE.parent / 'scout' / 'rules' / 'try-pripiska.json'
NO_LISTING_START = 'no listing text was provided'


def _load(p):
    try:
        return json.loads(Path(p).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def vklyucheno() -> bool:
    """Выключатель приписки. Нет файла / битый / не `true` — выключено."""
    d = _load(RULES_PATH)
    return isinstance(d, dict) and d.get('enabled') is True


def _int(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def kvartira(wd) -> tuple[int, int] | None:
    """(K, N) из `komnaty.json → kvartira`; одна квартира, нет записи, мусор, K вне 1..N — None."""
    tab = _load(Path(wd) / 'komnaty.json')
    kv = tab.get('kvartira') if isinstance(tab, dict) else None
    if not isinstance(kv, dict):
        return None
    n, k = _int(kv.get('apartments')), _int(kv.get('vzyata'))
    return (k, n) if n is not None and k is not None and n >= 2 and 1 <= k <= n else None


def stroka_kvartiry(k: int, n: int) -> str:
    return 'Trace apartment %d of %d (counting complete apartments left to right, then top to bottom).' % (k, n)


def dobavka(wd) -> dict:
    """→ {'text': строка приписки ('' — добавлять нечего), 'K': int|None, 'N': int|None}."""
    kn = kvartira(wd)
    return {'text': stroka_kvartiry(*kn) if kn else '', 'K': kn[0] if kn else None, 'N': kn[1] if kn else None}


def s_pripiskoj(dlya_llm: str, d: dict) -> str:
    """Добавка агента (`dlya_llm` — объявление или заглушка «no listing text…») + строка приписки. Нечего добавлять — как было, побайтно. Заглушку и текст не заменяем."""
    text = (d or {}).get('text') or ''
    if not text:
        return dlya_llm
    cur = (dlya_llm or '').rstrip()
    if not cur:
        return text
    return cur + (' ' if cur.endswith(('.', ';')) else '. ') + text


def pripisat(ctx) -> dict | None:
    """Дописать строку к `plans/<лист>/listing.json → obyavlenie.dlya_llm` (то, что раннер снимка вставит агенту). Выкл / нет данных / сбой — файл не тронут.
    Повторный вызов тот же результат (уже дописано — не дублируем). → dobavka | None."""
    try:
        if not vklyucheno():
            return None
        d = dobavka(ctx.wd)
        if not d['text']:
            return None
        p = Path(ctx.plans) / ctx.sid / 'listing.json'
        j = _load(p)
        if not isinstance(j, dict):
            return None
        ob = j.get('obyavlenie') if isinstance(j.get('obyavlenie'), dict) else {}
        cur = str(ob.get('dlya_llm') or '')
        if d['text'] in cur:
            return d
        j['obyavlenie'] = {**ob, 'dlya_llm': s_pripiskoj(cur, d)}
        tmp = p.with_name('.listing.json.tmp')
        tmp.write_text(json.dumps(j, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, p)
        return d
    except Exception:  # noqa: BLE001 — приписка служебная: сбой не роняет задание, агент получит добавку как раньше
        return None


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description='приписка Opus: строка «Trace apartment K of N» (печать, без записи)')
    ap.add_argument('workdir')
    a = ap.parse_args()
    print(json.dumps({**dobavka(a.workdir), 'enabled': vklyucheno()}, ensure_ascii=False, indent=1))
