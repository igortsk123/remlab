"""Общий счёт денег конвейера по всем папкам партии (директор 13.12): потолок — на конвейер, а не на папку.

В счёте — папки, по которым страница считает конвейер (`konvejery.json` → `progony` по `klyuch`), и все папки партий, записанные в папке счёта
(по файлу на папку: `{"papka", "potolok", "potracheno"}`). Траты берём из паспортов (запомненное число — если папку убрали).
Пока прогон идёт, он держит замок на своём файле, и весь его неистраченный потолок занят для остальных: три группы, пущенные сразу, вместе не выйдут за число конвейера.
"""
import contextlib
import fcntl
import glob
import hashlib
import json
import os

NASTROJKA_STRANICY = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'konvejery.json')


def papki_konvejera(konvejer: str) -> list:
    """Папки прогонов конвейера — тот же список, что у `stranica_konvejerov` (пути с ~ и *)."""
    with open(NASTROJKA_STRANICY, encoding='utf-8') as f:
        maski = [m for k in json.load(f)['konvejery'] if k['klyuch'] == konvejer for m in k.get('progony') or []]
    return sorted({p for m in maski for p in glob.glob(os.path.expanduser(m), recursive=True)})


def vse_papki_konvejerov(nastrojka: str | None = None) -> list:
    with open(nastrojka or NASTROJKA_STRANICY, encoding='utf-8') as f:
        klyuchi = [k['klyuch'] for k in json.load(f)['konvejery']]
    return sorted({p for k in klyuchi for p in papki_konvejera(k)})


def probnaya(papka: str) -> bool:
    """Папка пробы (имя или имя родителя с «proba»: k5-proba1, kodom-proba/progon — либо `dop.proba`): её попытки в счёт переделок товара не идут.
    `--potolok` в паспорте не записан; в боевые папки такие прогоны не пускает `run.proba_v_boevuyu`."""
    if any('proba' in c for c in os.path.normpath(papka).split(os.sep)[-2:]):
        return True
    try:
        with open(os.path.join(papka, 'dop.json'), encoding='utf-8') as f:
            return json.load(f).get('proba') is True
    except (OSError, ValueError, AttributeError):
        return False


def pasporta_tovara(nomer: str, papki: list) -> list:
    """Паспорта одного товара из боевых папок прогонов; пробы, битый или чужой файл — мимо."""
    out = []
    for d in papki:
        if probnaya(d):
            continue
        try:
            with open(os.path.join(d, nomer.replace(':', '_', 1), 'pasport.json'), encoding='utf-8') as f:
                out.append(json.load(f))
        except (OSError, ValueError):
            continue
    return out


class Zanyato(RuntimeError):
    """Эта папка уже в платном прогоне."""


def _zapisat(f, d: dict) -> None:
    f.seek(0)
    f.truncate()
    json.dump(d, f, ensure_ascii=False)
    f.flush()


def _zanyat(f) -> bool:
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return True
    fcntl.flock(f, fcntl.LOCK_UN)
    return False


@contextlib.contextmanager
def dolya(papka_scheta: str, konvejer: str, papka: str, potolok_konvejera: float, potolok_papki: float, potracheno, papki=(), clore=lambda p: 0.0):
    """→ (потолок этого прогона на его папку, с прежними тратами; строка для журнала). `potracheno(папка)` — траты Salad по паспортам, `clore(папка)` — Clore:
    они только в строке журнала и в счёте, потолок с ними не сравнивается (директор 13.12)."""
    d = os.path.join(os.path.expanduser(papka_scheta), konvejer)
    os.makedirs(d, exist_ok=True)
    papka = os.path.realpath(papka)
    moj_put = os.path.join(d, hashlib.sha1(papka.encode('utf-8')).hexdigest()[:16] + '.json')
    with open(os.path.join(d, '.obshchij.lock'), 'w') as obshchij:
        fcntl.flock(obshchij, fcntl.LOCK_EX)                                     # счёт и бронь — по одному прогону за раз
        chuzhoe = zanyato = chuzhoj_clore = 0.0
        uchteny = {papka}
        for put in glob.glob(os.path.join(d, '*.json')):
            if put == moj_put:
                continue
            with open(put, 'r+', encoding='utf-8') as f:
                zap = json.load(f)
                uchteny.add(zap['papka'])
                p = max(potracheno(zap['papka']), float(zap.get('potracheno', 0.0)))
                chuzhoe += p
                chuzhoj_clore += max(clore(zap['papka']), float(zap.get('clore', 0.0)))
                if _zanyat(f):
                    zanyato += max(0.0, float(zap.get('potolok') or 0.0) - p)   # None — идущий прогон без потолка, брони у него нет
        for p in {os.path.realpath(x) for x in papki} - uchteny:                 # прогоны до этого счёта и пробы: папки страницы конвейера
            chuzhoe += potracheno(p)
            chuzhoj_clore += clore(p)
        moj = open(moj_put, 'a+', encoding='utf-8')
        try:
            fcntl.flock(moj, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            moj.close()
            raise Zanyato(f'папка уже в платном прогоне: {papka}') from None
        moj.seek(0)
        bylo = json.loads(moj.read() or '{}')
        moyo = max(potracheno(papka), float(bylo.get('potracheno', 0.0)))
        moj_clore = max(clore(papka), float(bylo.get('clore', 0.0)))
        bez = potolok_konvejera == float('inf')                                  # потолка конвейера нет (TG 6234): счёт ведём, не режем (inf − inf не считаем)
        itog = potolok_papki if bez else round(min(potolok_papki, moyo + max(0.0, potolok_konvejera - chuzhoe - zanyato - moyo)), 6)
        zapomnit = None if itog == float('inf') else itog
        _zapisat(moj, {'papka': papka, 'potolok': zapomnit, 'potracheno': moyo, 'clore': moj_clore})
    if bez:
        ruchnoj = '' if zapomnit is None else f'; предел этой папки задан руками: {itog:.2f}'
        stroka = (f'деньги конвейера {konvejer}: потолка нет; потрачено Salad: в других папках {chuzhoe:.2f}, здесь {moyo:.2f}; '
                  f'Clore: в других папках {chuzhoj_clore:.2f}, здесь {moj_clore:.2f}{ruchnoj}')
    else:
        stroka = (f'деньги конвейера {konvejer}: потолок {potolok_konvejera:g} долл., потрачено в других папках {chuzhoe:.2f}, занято идущими {zanyato:.2f}, '
                  f'здесь потрачено {moyo:.2f} → потолок этой папки {itog:.2f}; это всё Salad, '
                  f'Clore мимо потолка: в других папках {chuzhoj_clore:.2f}, здесь {moj_clore:.2f}')
    try:
        yield itog, stroka
    finally:
        _zapisat(moj, {'papka': papka, 'potolok': zapomnit, 'potracheno': max(potracheno(papka), moyo), 'clore': max(clore(papka), moj_clore)})
        moj.close()
