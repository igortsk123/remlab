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

ВТОРАЯ ЧАСТЬ — проверка кодом «нарисована другая квартира» по ПОЛОЖЕНИЮ точек (T-20261130-dk-kontrol, совет 116, директор router 30.11): `drugaya_kvartira` /
`drugaya_kvartira_v_result`. Площадное условие (доля строк, чья площадь совпала с комнатой плана) УДАЛЕНО: по площадям нельзя отличить свою квартиру от соседней такой же
площади (9 из 18 своих ложно; сумма площадей — то же). Теперь сравниваются КВАРТИРЫ листа между собой: `dolya(a)` = доля точек `pt` ответа 8b квартиры `a` (`komnaty.json →
kvartira.tochki`, точки ВСЕХ квартир, кладёт `try_etazhi.tochki_kvartir`), которые после подгонки плана к чернилам листа (`try_sverka.fit_T` — не зависит ни от одной квартиры;
привязка «по площадям» не берётся: она строится по подписям взятой квартиры — круг) легли внутрь комнат плана (контур + окно `okno_podpisi_m`, как в сверке номеров). Срабатывает, когда
у какой-то другой квартиры `dolya ≥ dolya_drugoj_ne_menshe` и у взятой `≤ dolya_vzyatoj_ne_bolshe`; у каждой считаемой квартиры точек ≥ `min_strok`; иначе молчит (легли обе / не легла ни одна /
середина / нет подгонки по чернилам — безопасная сторона). Срабатывание при `enabled` — «готово» / «проверено частично» → «на правку» с кодом `ДК`; `ten` (тень) — только строка в
журнал задания, итог не трогается. Пороги и оба выключателя — `try-pripiska.json → drugaya_kvartira` (числа в коде не живут). Оба выкл — итог и журнал побайтно как были.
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
    """Блок `drugaya_kvartira` файла правил: {'enabled', 'ten', 'min_strok', 'dolya_drugoj_ne_menshe', 'dolya_vzyatoj_ne_bolshe'}. Нет файла / блока / мусор — {} (выключено)."""
    d = _load(RULES_PATH)
    b = d.get('drugaya_kvartira') if isinstance(d, dict) else None
    return b if isinstance(b, dict) else {}


def dk_vklyucheno(R: dict | None = None) -> bool:
    """Нужно ли вообще считать: включён `enabled` или `ten` (тень). Оба выкл — `try_etazhi.dk_v_result` не открывает ни одного файла."""
    R = R if R is not None else _pravila_dk()
    return R.get('enabled') is True or R.get('ten') is True


def ten_vklyuchena(R: dict | None = None) -> bool:
    return (R if R is not None else _pravila_dk()).get('ten') is True


def _dolya(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1 else None


def _chislo_pt(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float('inf') else None


def tochki_po_kvartiram(kom: dict | None) -> dict[int, list[tuple[float, float]]]:
    """`komnaty.json → kvartira.tochki` {номер квартиры: [[x, y], …]} (сетка листа 0–1000) → {int: [(x, y)]}; мусор пропускается."""
    kv = (kom or {}).get('kvartira') if isinstance(kom, dict) else None
    t = kv.get('tochki') if isinstance(kv, dict) else None
    out: dict[int, list[tuple[float, float]]] = {}
    for k, pts in (t.items() if isinstance(t, dict) else []):
        try:
            a = int(k)
        except (TypeError, ValueError):
            continue
        ok = []
        for p in pts if isinstance(pts, (list, tuple)) else []:
            if isinstance(p, (list, tuple)) and len(p) == 2 and _chislo_pt(p[0]) is not None and _chislo_pt(p[1]) is not None:
                ok.append((float(p[0]), float(p[1])))
        out[a] = ok
    return out


def drugaya_kvartira(kom: dict | None, plan: dict | None, fit: dict | None, sheet_px, R: dict | None = None) -> dict | None:
    """Чья квартира легла на план? → {'vzyata', 'dolya': {apt: [легло, всего]}, 'tochek': {apt: всего}, 'privyazka': вид привязки | None, 'drugaya': apt | None, 'srabotalo': bool,
    'molchit': причина | None, 'vyvod': одно слово для строки тени} | None.
    None — считать нечего: нет `kvartira.tochki` (лист с одной квартирой, старое задание), нет взятой, пороги не заданы / не 0…1. Чистая функция (флаги не читает —
    их читает `..._v_result`). Подгонка — `try_sverka.fit_T` (по чернилам); нет её / нет комнат / размера листа — молчит с причиной."""
    R = R if R is not None else _pravila_dk()
    kv = (kom or {}).get('kvartira') if isinstance(kom, dict) else None
    vz = _int(kv.get('vzyata')) if isinstance(kv, dict) else None
    hi, lo, mn = _dolya(R.get('dolya_drugoj_ne_menshe')), _dolya(R.get('dolya_vzyatoj_ne_bolshe')), _int(R.get('min_strok'))
    pts = tochki_po_kvartiram(kom)
    if vz is None or vz not in pts or hi is None or lo is None or mn is None or mn < 1:
        return None
    out = {'vzyata': vz, 'dolya': {}, 'tochek': {a: len(p) for a, p in pts.items()}, 'privyazka': None, 'drugaya': None, 'srabotalo': False, 'molchit': None, 'vyvod': None}

    def molchu(prichina: str, vyvod: str) -> dict:
        out['molchit'], out['vyvod'] = prichina, vyvod
        return out
    import try_sverka as S
    from shapely.geometry import Point
    k = S.UNITS.get((plan or {}).get('units') or 'm') if isinstance(plan, dict) else None
    if k is None:
        return molchu('единицы плана неизвестны', 'нет данных')
    rooms = S.vector_rooms(plan, k)
    if not rooms:
        return molchu('в плане нет комнат', 'нет данных')
    T = S.fit_T(fit, S.rules()['privyazka'])
    out['privyazka'] = vid_privyazki(T)
    if T is None:
        return molchu('нет надёжной подгонки плана к чернилам листа', 'нет подгонки')
    if not (isinstance(sheet_px, (list, tuple)) and len(sheet_px) == 2 and all(isinstance(v, (int, float)) and v > 0 for v in sheet_px)):
        return molchu('размер листа неизвестен', 'нет данных')
    sw, sh = float(sheet_px[0]), float(sheet_px[1])
    okno = float(S.rules()['okno_podpisi_m'])
    geoms = [r['geom'].buffer(okno) for r in rooms]
    for a, ps in sorted(pts.items()):
        if len(ps) < mn:
            continue
        legli = sum(1 for (x, y) in ps if any(g.contains(Point(T['ax'] * x * sw / 1000.0 + T['bx'], T['ay'] * y * sh / 1000.0 + T['by'])) for g in geoms))
        out['dolya'][a] = [legli, len(ps)]
    if vz not in out['dolya']:
        return molchu('у взятой квартиры меньше %d точек' % mn, 'мало точек')
    d = {a: v[0] / v[1] for a, v in out['dolya'].items()}
    drugie = {a: x for a, x in d.items() if a != vz}
    if not drugie:
        return molchu('нет другой квартиры с достаточным числом точек', 'мало точек')
    luchshaya = max(drugie, key=lambda a: (drugie[a], -a))
    if d[vz] > lo:                                      # взятая легла хоть сколько-то: срабатывать нельзя; слово — для разбора
        if drugie[luchshaya] >= hi:
            return molchu('легли обе', 'обе')
        return molchu('взятая легла', 'своя') if d[vz] >= hi else molchu('середина — не уверены', 'середина')
    if drugie[luchshaya] >= hi:
        out['drugaya'], out['srabotalo'], out['vyvod'] = luchshaya, True, 'другая'
        return out
    return molchu('не легла ни одна', 'не легла') if drugie[luchshaya] <= lo else molchu('середина — не уверены', 'середина')


def vid_privyazki(T: dict | None) -> str:
    """Вид привязки плана к листу для строки тени — ОДНО место. Сейчас: «по чернилам» (`fit_T` дал подгонку) / «нет подгонки». Признак «вырождена» (rab-32, совет 117 § 1)
    придёт сюда же отдельным значением; здесь он НЕ считается."""
    return 'по чернилам' if T else 'нет подгонки'


def stroka_zhurnala(d: dict | None) -> str | None:
    """Строка тени для журнала задания, ОДНА функция (второй копии нет):
    «ДК: взята 2: 0/5; кв. 1: 3/10 | привязка: по чернилам | вывод: середина (середина — не уверены)». Доли — легло/точек у каждой квартиры («—/N» — не считались: нет подгонки
    или точек меньше `min_strok`); вывод — одно слово: другая / своя / середина / не легла (плюс обе / мало точек / нет подгонки / нет данных, когда вывода по положению нет)."""
    if not isinstance(d, dict):
        return None
    tochek = d.get('tochek') or {a: v[1] for a, v in d['dolya'].items()}
    ch = '; '.join(('взята %d' if a == d['vzyata'] else 'кв. %d') % a + ': %s/%d' % (d['dolya'][a][0] if a in d['dolya'] else '—', n) for a, n in sorted(tochek.items(), key=lambda t: (t[0] != d['vzyata'], t[0])))
    pr = d.get('privyazka') or 'не определена'            # до подгонки не дошли (единицы плана / нет комнат)
    pochemu = ('нарисована кв. %d, взята %d' % (d['drugaya'], d['vzyata'])) if d['srabotalo'] else d['molchit']
    return 'ДК: %s | привязка: %s | вывод: %s (%s)' % (ch, pr, d.get('vyvod') or '?', pochemu)


def drugaya_kvartira_v_result(res: dict, kom: dict | None, plan: dict | None, fit: dict | None = None, sheet_px=None) -> dict | None:
    """Вызов из `try_etazhi.dk_v_result`. Оба выключателя (`enabled`, `ten`) выкл — `res` не тронут и ничего не считается. `enabled` и сработало, итог листа «готово» / «проверено частично» —
    становится «на правку: нарисована другая квартира»; уже «на правку» — причина добавляется к прежним; «прочитать не удалось» — не трогаем. `ten` — итог не меняет
    (строку журнала пишет вызывающий). Ничего не бросает. → результат `drugaya_kvartira` | None."""
    try:
        R = _pravila_dk()
        if not dk_vklyucheno(R):
            return None
        d = drugaya_kvartira(kom, plan, fit, sheet_px, R)
        e = res.get('etazhi') if isinstance(res, dict) else None
        if R.get('enabled') is not True or not d or not d['srabotalo'] or not isinstance(e, dict) or e.get('verdict') not in ('ready', 'partial', 'fix'):
            return d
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
