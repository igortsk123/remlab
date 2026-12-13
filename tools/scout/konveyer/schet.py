"""Общий счёт денег конвейера по всем папкам партии (директор 13.12): потолок — на конвейер, а не на папку.

В папке счёта — по файлу на папку прогона: `{"papka", "potolok", "potracheno"}`. Траты берём из паспортов этой папки (запомненное число — если папку убрали).
Пока прогон идёт, он держит замок на своём файле, и весь его неистраченный потолок занят для остальных: три группы, пущенные сразу, вместе не выйдут за число конвейера.
"""
import contextlib
import fcntl
import glob
import hashlib
import json
import os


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
def dolya(papka_scheta: str, konvejer: str, papka: str, potolok_konvejera: float, potolok_papki: float, potracheno):
    """→ (потолок этого прогона на его папку, с прежними тратами; строка для журнала). `potracheno(папка)` — траты по паспортам."""
    d = os.path.join(os.path.expanduser(papka_scheta), konvejer)
    os.makedirs(d, exist_ok=True)
    papka = os.path.realpath(papka)
    moj_put = os.path.join(d, hashlib.sha1(papka.encode('utf-8')).hexdigest()[:16] + '.json')
    with open(os.path.join(d, '.obshchij.lock'), 'w') as obshchij:
        fcntl.flock(obshchij, fcntl.LOCK_EX)                                     # счёт и бронь — по одному прогону за раз
        chuzhoe = zanyato = 0.0
        for put in glob.glob(os.path.join(d, '*.json')):
            if put == moj_put:
                continue
            with open(put, 'r+', encoding='utf-8') as f:
                zap = json.load(f)
                p = max(potracheno(zap['papka']), float(zap.get('potracheno', 0.0)))
                chuzhoe += p
                if _zanyat(f):
                    zanyato += max(0.0, float(zap['potolok']) - p)
        moj = open(moj_put, 'a+', encoding='utf-8')
        try:
            fcntl.flock(moj, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            moj.close()
            raise Zanyato(f'папка уже в платном прогоне: {papka}') from None
        moj.seek(0)
        bylo = json.loads(moj.read() or '{}').get('potracheno', 0.0)
        moyo = max(potracheno(papka), float(bylo))
        itog = round(min(potolok_papki, moyo + max(0.0, potolok_konvejera - chuzhoe - zanyato - moyo)), 6)
        _zapisat(moj, {'papka': papka, 'potolok': itog, 'potracheno': moyo})
    stroka = (f'деньги конвейера {konvejer}: потолок {potolok_konvejera:g} долл., потрачено в других папках {chuzhoe:.2f}, занято идущими {zanyato:.2f}, '
              f'здесь потрачено {moyo:.2f} → потолок этой папки {itog:.2f}')
    try:
        yield itog, stroka
    finally:
        _zapisat(moj, {'papka': papka, 'potolok': itog, 'potracheno': max(potracheno(papka), moyo)})
        moj.close()
