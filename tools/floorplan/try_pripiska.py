#!/usr/bin/env python3
"""T-pravila-98-c2 (совет 112 § ❗, переделка цикла 1): приписка к заданию Opus (читатель плана) — ТОЛЬКО «какую квартиру рисовать».

Зачем. На листе с двумя и более целыми квартирами таблица Э2 берёт одну (`try_etazhi.odna_kvartira`: выбор человека на Э2 — `komnaty-kvartira.txt`,
`vybor_cheloveka`; нет выбора — квартира, чья сумма ближе к общей из объявления), а Opus не знал какую и мог нарисовать другую: правки человека легли бы
не на ту квартиру. Здесь только K и N, без чисел человека. T-20261130-kofn-podacha (совет 118 § 3): они НЕ пишутся строкой внутрь `dlya_llm` (там они доходили до Opus цитатой
«из объявления, может быть неточно» рядом со спорящей фразой «matches these numbers»), а кладутся рядом отдельным ключом `listing.json → obyavlenie.kvartira_kn = {K, N}`;
предложение «This sheet shows N complete apartments. Trace only apartment K (counting complete apartments left to right, then top to bottom); leave the others out.» вне цитаты
ставит `addendum` раннера снимка (versii-kandidat/…-kofn-podacha и потомки; старый раннер ключа не читает — задание у него прежнее). `dlya_llm` не меняется никогда.

ЧЕГО ЗДЕСЬ НЕТ (нарочно; С1 плана try-skvoznoy-02 и урок 1103: слова и числа человека до рисования агенту не идут, а сторож П4 сверяет план с той же площадью):
  • площади от человека — ни рук, ни слов в таблице, ни текста загрузки (в цикле 1 они были — убраны);
  • комментария человека с Э2 — он живёт только в журнале задания (`komnaty_pravki.comment`), Opus его не получает;
  • площади из объявления: объявление на этом пути в добавку агента сейчас не идёт вовсе (`Ctx.obyavlenie` = '', добавка — заглушка NO_LISTING),
    значит «дубля в dlya_llm» нет, но и нужды нет: какую квартиру рисовать теперь говорит ключ K/N; новый вход для Opus + круг со сторожем П4 не заводим.

K и N — из `<задание>/komnaty.json → kvartira` (`{'apartments': N, 'vzyata': K, …}`): это ровно то, что записал `komnaty_step` после вызова `odna_kvartira(…,
vzyat=vybor_cheloveka(wd))` — человек выбрал → его, нет → по умолчанию. Одна запись на таблицу и на приписку: расхождения таблицы и плана быть не может, своей копии
выбора здесь нет. Одна квартира / старый ответ без `apartments` / нет таблицы — `kvartira` пусто — строки нет.

ВЫКЛЮЧАТЕЛЬ: `tools/scout/rules/try-pripiska.json#enabled` (умолчание false). Выкл — `pripisat` не открывает файлов на запись: `listing.json` и задание Opus побайтно как
были. Вызов — из `try_etazhi.run_job` перед агентом. Чистые функции, ничего не бросают, модель не зовут ($0).

ВТОРАЯ ЧАСТЬ — проверка кодом «нарисована другая квартира» (T-20261130-pripiska-chuzhoe, совет 114 § 3, слово директора router 30.11): `drugaya_kvartira` /
`drugaya_kvartira_v_result`. ОДНО условие (слово директора router 30.11): на листе N ≥ 2 квартир доля строк таблицы ВЗЯТОЙ квартиры, чья площадь совпала (±`dopusk_ploshchadi`)
с площадью какой-либо комнаты нарисованного плана, МЕНЬШЕ `dolya_sovpalo` («большинство совпало» — своя квартира; нет — Opus нарисовал другую): «готово» / «проверено частично»
превращается в «на правку» с кодом `ДК`. Площади плана — после масштаба и тем же путём, что строка таблицы в сверке С5 (`try_sverka`: единицы плана → м, контур комнаты по внутренним
граням стен, `vnutr_m2`). Привязка точек к плану НЕ участвует: на spb-10463179 подгонка по чернилам вырождена (масштаб 0,03 px/см, «план» 3,5 % листа) и «мимо» там у своей и у
чужой квартиры одинаково — по привязке своё от чужого не отличить. Зеркальные квартиры (площади почти те же) — большинство совпадёт, (д) молчит: безопасная сторона.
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


KN_KEY = 'kvartira_kn'


def kn_klyuch(d: dict) -> dict | None:
    """Ключ для `listing.json → obyavlenie.kvartira_kn`: {'K': int, 'N': int} (N ≥ 2, 1 ≤ K ≤ N) из `dobavka`; нечего класть — None. `dlya_llm` не участвует."""
    k, n = (d or {}).get('K'), (d or {}).get('N')
    return {'K': k, 'N': n} if _int(k) is not None and _int(n) is not None and n >= 2 and 1 <= k <= n else None


def pripisat(ctx) -> dict | None:
    """Положить K и N ключом `plans/<лист>/listing.json → obyavlenie.kvartira_kn` (его читает `addendum` раннера снимка и ставит предложение вне цитаты); `dlya_llm` НЕ трогаем.
    Выкл / нет данных / сбой — файл не тронут. Повторный вызов тот же результат (ключ уже тот же — файл не пишем). → dobavka | None."""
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
        kn = kn_klyuch(d)
        if kn is None:
            return None
        if ob.get(KN_KEY) == kn:
            return d
        j['obyavlenie'] = {**ob, KN_KEY: kn}
        tmp = p.with_name('.listing.json.tmp')
        tmp.write_text(json.dumps(j, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, p)
        return d
    except Exception:  # noqa: BLE001 — приписка служебная: сбой не роняет задание, агент получит добавку как раньше
        return None


DK_KOD = 'ДК'
DK_TEKST = 'нарисована другая квартира'


def _pravila_dk() -> dict:
    """Блок `drugaya_kvartira` файла правил: {'enabled', 'dolya_sovpalo', 'dopusk_ploshchadi'}. Нет файла / блока / мусор — {} (выключено)."""
    d = _load(RULES_PATH)
    b = d.get('drugaya_kvartira') if isinstance(d, dict) else None
    return b if isinstance(b, dict) else {}


def _dolya(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1 else None


def ploshchadi_plana(plan: dict | None) -> list[float]:
    """Площади комнат плана в м² ПОСЛЕ масштаба (единицы плана → м) по внутренним граням стен — тем же путём, что `vnutr_m2` строки в сверке С5 (`try_sverka`).
    Нет плана / единицы неизвестны — []."""
    import try_sverka as S
    k = S.UNITS.get((plan or {}).get('units') or 'm')
    if k is None:
        return []
    rooms = S.vector_rooms(plan, k)
    return [float(g.area) for g in S.inner_shapes(plan, rooms, k, S.storozh_rules())]


def drugaya_kvartira(kom: dict | None, plan: dict | None, R: dict | None = None) -> dict | None:
    """Нарисована другая квартира? → {'strok', 'sovpalo', 'dolya', 'porog', 'dopusk'} | None. Чистая функция (флаг не читает — его читает `..._v_result`).
    Условия: на листе ≥ 2 квартир (`komnaty.json → kvartira.apartments`); у таблицы взятой квартиры есть строки с напечатанной площадью; доля строк, чья площадь
    совпала (±`dopusk_ploshchadi`) с какой-либо комнатой плана, СТРОГО меньше `dolya_sovpalo`. Порог / допуск не заданы или не 0…1 — молчит; ровно на пороге — молчит."""
    R = R if R is not None else _pravila_dk()
    kv = (kom or {}).get('kvartira') if isinstance(kom, dict) else None
    n = _int(kv.get('apartments')) if isinstance(kv, dict) else None
    porog, dopusk = _dolya(R.get('dolya_sovpalo')), _dolya(R.get('dopusk_ploshchadi'))
    if n is None or n < 2 or porog is None or dopusk is None:
        return None
    z = []
    for s in (kom.get('stroki') or []):
        v = ((s or {}).get('ploshchad') or {}).get('znach') if isinstance(s, dict) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
            z.append(float(v))
    plan_m2 = ploshchadi_plana(plan)
    if not z or not plan_m2:
        return None
    sov = sum(1 for a in z if any(abs(a - b) <= dopusk * max(a, b) for b in plan_m2))
    if sov / len(z) >= porog:
        return None
    return {'strok': len(z), 'sovpalo': sov, 'dolya': round(sov / len(z), 3), 'porog': porog, 'dopusk': dopusk}


def drugaya_kvartira_v_result(res: dict, kom: dict | None, plan: dict | None) -> dict | None:
    """Вызов из `try_etazhi.nomera_v_result`. Выкл (нет блока / `enabled` не true) — `res` не тронут. Сработало и итог листа «готово» / «проверено частично» —
    становится «на правку: нарисована другая квартира»; уже «на правку» — причина добавляется к прежним; «прочитать не удалось» — не трогаем.
    Ничего не бросает. → результат `drugaya_kvartira` | None."""
    try:
        R = _pravila_dk()
        if R.get('enabled') is not True:
            return None
        d = drugaya_kvartira(kom, plan, R)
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
