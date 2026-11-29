#!/usr/bin/env python3
"""T-pravila-98-dobavki (а): общая площадь квартиры и комментарий человека с Э2 → приписка читателя Opus (правило владельца TG 2310, otvet-98б § 5 п.1).

Зачем. Правило Opus v3/v4 «несколько целых квартир, ни одна не выделена — взять ту, чья площадь ближе к общей из задания» не работает, пока в приписке нет
площади, а слова «как найти вашу квартиру» (поле под таблицей Э2, `komnaty_tablica.ekran → manyApts`) некуда идти. Здесь — ЕДИНСТВЕННОЕ место сборки этих строк;
чистые функции, ничего не бросают, модель не зовут ($0).

Площадь — тем же разбором, что у сторожа П4 (`try_ploshchad.ploshchad_p4`: руки → слова человека в таблице → объявление по ссылке → текст человека; клетка «план»
с самого листа НЕ берётся — Opus читает лист сам). Нет ни от человека, ни из объявления — строки нет (не «0», не «?»).
Строка по-английски (задание Opus на английском): `Apartment total area: 62.6 m2 (from the person | from the listing).`

Комментарий — файл `<задание>/komnaty-comment.txt` (его кладёт воркер при «Далее», `komnaty.comment` из claim), дословно: только пробелы и переводы строк
сворачиваются в один пробел (как у `dlya_llm`), не длиннее COMMENT_MAX; кодом не разбирается. Нет файла / пусто — строки нет.

Куда ложится: к строке объявления в `plans/<лист>/listing.json → obyavlenie.dlya_llm` (`s_pripiskoj`): заглушка «no listing text was provided…» заменяется строками
приписки, иначе строки идут после текста объявления. Вызов — из `try_etazhi.prepare_plans`.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
COMMENT_FILE = 'komnaty-comment.txt'
COMMENT_MAX = 1000
OT_CHELOVEKA = 'from the person'
OT_OBYAVLENIYA = 'from the listing'


def _p4():
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    import try_ploshchad
    return try_ploshchad


def _load(p: Path):
    try:
        return json.loads(Path(p).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def chisla_m2(m2: float) -> str:
    """62.6 → «62.6», 55.0 → «55» (точка, до сотых, без хвостовых нулей)."""
    return ('%.2f' % float(m2)).rstrip('0').rstrip('.')


def stroka_ploshchadi(m2: float, ot: str) -> str:
    return 'Apartment total area: %s m2 (%s).' % (chisla_m2(m2), ot)


def stroka_kommentariya(text: str) -> str:
    return 'Comment from the person (verbatim): %s' % text


def ploshchad(wd, obyavlenie: str = '', person_text: str = '') -> dict:
    """→ {'m2': float|None, 'ot': 'from the person'|'from the listing'|None, 'istochnik': str|None}. Ничего не бросает."""
    try:
        P4 = _p4()
        tab = _load(Path(wd) / 'komnaty.json')
        r = P4.ploshchad_p4(tab if isinstance(tab, dict) else None, obyavlenie or '', person_text or '')
    except Exception:  # noqa: BLE001 — сбой разбора не роняет задание: строки просто нет
        return {'m2': None, 'ot': None, 'istochnik': None}
    if r.get('m2') is None:
        return {'m2': None, 'ot': None, 'istochnik': None}
    chelovek = {P4.IST_RUKI, P4.IST_SLOVA, P4.IST_TEKST}
    return {'m2': float(r['m2']), 'ot': OT_CHELOVEKA if r['istochnik'] in chelovek else OT_OBYAVLENIYA, 'istochnik': r['istochnik']}


def kommentarij(wd) -> str | None:
    """Комментарий человека с Э2 из `<задание>/komnaty-comment.txt`: пробелы свёрнуты, не длиннее COMMENT_MAX; нет файла / пусто — None."""
    try:
        raw = (Path(wd) / COMMENT_FILE).read_text(encoding='utf-8')
    except OSError:
        return None
    t = ' '.join(raw.split())[:COMMENT_MAX].strip()
    return t or None


def dobavka(wd, obyavlenie: str = '', person_text: str = '') -> dict:
    """→ {'text': строки приписки через перевод строки ('' — добавлять нечего), 'ploshchad': {...}, 'kommentarij': str|None}."""
    pl = ploshchad(wd, obyavlenie, person_text)
    kom = kommentarij(wd)
    lines = []
    if pl['m2'] is not None:
        lines.append(stroka_ploshchadi(pl['m2'], pl['ot']))
    if kom:
        lines.append(stroka_kommentariya(kom))
    return {'text': '\n'.join(lines), 'ploshchad': pl, 'kommentarij': kom}


def s_pripiskoj(dlya_llm: str, d: dict) -> str:
    """Добавка агента (`dlya_llm` — объявление или заглушка «no listing text…») + строки приписки. Нечего добавлять — как было, побайтно."""
    text = (d or {}).get('text') or ''
    if not text:
        return dlya_llm
    if not (dlya_llm or '').strip() or _p4()._no_listing(dlya_llm):
        return text
    return dlya_llm.rstrip() + '\n' + text


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description='приписка Opus: площадь + комментарий (печать, без записи)')
    ap.add_argument('workdir')
    ap.add_argument('--obyavlenie', default='')
    ap.add_argument('--person', default='')
    a = ap.parse_args()
    print(json.dumps(dobavka(a.workdir, a.obyavlenie, a.person), ensure_ascii=False, indent=1))
