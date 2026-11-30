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

ВТОРАЯ ЧАСТЬ — проверка кодом «нарисована другая квартира» (T-20261130-pripiska-chuzhoe, совет 114 § 3, слово директора router 30.11): `drugaya_kvartira` /
`drugaya_kvartira_v_result`. Лист с N ≥ 2 квартирами, привязка ЛЕГЛА (не `net_privyazki`), а большинство точек номеров ВЗЯТОЙ квартиры сверка номеров (`nomera.sverit`)
не нашла в плане (`mimo`, в том числе `vne_plana`) — план Opus нарисован про другое: «готово» превращается в «на правку» с кодом `ДК`. Привязка не легла — молчит
(причину даёт сверка). «Легла» по подгонке к чернилам должна быть ещё и правдоподобной: нарисованный план занимает заметную долю листа (`plan_min_dolya_lista`) — иначе
это вырожденная подгонка на кусочке (spb-10463179: масштаб 0,03 px/см, «план» 3,5 % листа) — не «другая квартира», а провал привязки; такой лист (д) не трогает.
Пороги и свой выключатель — `try-pripiska.json → drugaya_kvartira` (числа в коде не живут). Выкл — итог побайтно как был. Объявление агенту здесь не участвует.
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


DK_KOD = 'ДК'
DK_TEKST = 'нарисована другая квартира'
KAK_CHERNILA = 'по чернилам'           # `privyazka.kak` у `nomera.sverit` / `try_sverka.fit_T` — та же строка (тест сверяет)


def _pravila_dk() -> dict:
    """Блок `drugaya_kvartira` файла правил: {'enabled', 'dolya_mimo', 'plan_min_dolya_lista'}. Нет файла / блока / мусор — {} (выключено)."""
    d = _load(RULES_PATH)
    b = d.get('drugaya_kvartira') if isinstance(d, dict) else None
    return b if isinstance(b, dict) else {}


def _dolya(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1 else None


def dolya_plana_na_liste(plan: dict | None, fit: dict | None, sheet_px) -> float | None:
    """Какую долю листа занимает нарисованный план: рамка всех комнат плана (м) × масштаб подгонки (px на см → ×100 px/м) / размер листа, большая из двух сторон.
    Нет плана / масштаба / размера листа — None (не проверить)."""
    try:
        s = fit.get('scale_px_per_unit_cm')
        w, h = float(sheet_px[0]), float(sheet_px[1])
        pts = [p for lv in plan.get('levels') or [] for r in lv.get('rooms') or [] for p in r.get('polygon') or []]
        if not (isinstance(s, (int, float)) and s > 0 and w > 0 and h > 0 and pts):
            return None
        xs, ys = [float(p[0]) for p in pts], [float(p[1]) for p in pts]
        return max((max(xs) - min(xs)) * s * 100.0 / w, (max(ys) - min(ys)) * s * 100.0 / h)
    except (AttributeError, TypeError, ValueError, IndexError):
        return None


def drugaya_kvartira(kom: dict | None, nsv: dict | None, plan: dict | None = None, fit: dict | None = None, sheet_px=None, R: dict | None = None) -> dict | None:
    """Нарисована другая квартира? → {'tochek', 'mimo', 'dolya', 'porog', 'dolya_plana'} | None. Чистая функция (флаг не читает — его читает `..._v_result`).
    Все условия сразу: на листе ≥ 2 квартир (`komnaty.json → kvartira.apartments`); у сверки номеров есть точки; привязка легла (`itog.net_privyazki` ложь);
    подгонка по чернилам правдоподобна (нарисованный план ≥ `plan_min_dolya_lista` листа; не удалось посчитать — не проверяем: правдоподобие не доказано,
    молчим); доля точек `mimo` (в ней и `vne_plana`) от всех точек СТРОГО больше `dolya_mimo`. Порог не задан — молчит."""
    R = R if R is not None else _pravila_dk()
    kv = (kom or {}).get('kvartira') if isinstance(kom, dict) else None
    n = _int(kv.get('apartments')) if isinstance(kv, dict) else None
    itog = (nsv or {}).get('itog') if isinstance(nsv, dict) else None
    if n is None or n < 2 or not isinstance(itog, dict) or itog.get('net_privyazki'):
        return None
    tochek, mimo = _int(itog.get('tochek')), _int(itog.get('mimo'))
    porog, plan_min = _dolya(R.get('dolya_mimo')), _dolya(R.get('plan_min_dolya_lista'))
    if not tochek or mimo is None or porog is None or plan_min is None or mimo / tochek <= porog:
        return None
    po_chernilam = ((nsv.get('privyazka') or {}).get('kak') == KAK_CHERNILA)           # привязка из `fit.json`; по площадям — пары подписей и комнат, масштаб не вырожден
    dp = dolya_plana_na_liste(plan, fit, sheet_px) if po_chernilam else None
    if po_chernilam and (dp is None or dp < plan_min):
        return None
    return {'tochek': tochek, 'mimo': mimo, 'dolya': round(mimo / tochek, 3), 'porog': porog, 'dolya_plana': None if dp is None else round(dp, 3)}


def drugaya_kvartira_v_result(res: dict, kom: dict | None, nsv: dict | None, plan: dict | None = None, fit: dict | None = None, sheet_px=None) -> dict | None:
    """Вызов из `try_etazhi.nomera_v_result` (там уже есть сверка номеров). Выкл (нет блока / `enabled` не true) — `res` не тронут. Сработало и итог листа «готово» /
    «проверено частично» — становится «на правку: нарисована другая квартира»; уже «на правку» — причина добавляется к прежним; «прочитать не удалось» — не трогаем.
    Ничего не бросает. → результат `drugaya_kvartira` | None."""
    try:
        R = _pravila_dk()
        if R.get('enabled') is not True:
            return None
        d = drugaya_kvartira(kom, nsv, plan, fit, sheet_px, R)
        e = res.get('etazhi') if isinstance(res, dict) else None
        if not d or not isinstance(e, dict) or e.get('verdict') not in ('ready', 'partial', 'fix'):
            return None
        rules = [r for r in (e.get('rules') or []) if isinstance(r, dict)]
        if any(r.get('code') == DK_KOD for r in rules):
            return d
        rules.append({'code': DK_KOD, 'text': DK_TEKST})
        e['rules'] = rules
        e['verdictText'] = (str(e.get('verdictText') or '') + '; ' + DK_TEKST) if e['verdict'] == 'fix' else 'На правку: ' + DK_TEKST
        e['verdict'] = 'fix'
        return d
    except Exception:  # noqa: BLE001 — проверка служебная: сбой не роняет итог, ярлык остаётся как был
        return None


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description='приписка Opus: строка «Trace apartment K of N» (печать, без записи)')
    ap.add_argument('workdir')
    a = ap.parse_args()
    print(json.dumps({**dobavka(a.workdir), 'enabled': vklyucheno()}, ensure_ascii=False, indent=1))
