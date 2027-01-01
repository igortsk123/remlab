#!/usr/bin/env python3
"""Сборщик снимка системы для блока «Система» в «Админе» (M13, план Астры 987; читает `lib/admin/system-snapshot.ts`).

Раз в 5 минут (обёрткой) читает источники и кладёт ОДИН файл-снимок атомарно; страница сайта читает только его.
Правило плана: пропавшие данные — не «всё хорошо». Поэтому по каждому источнику пишутся:
  proverka — время последней ПОПЫТКИ;  uspeh — время последней УСПЕШНОЙ проверки (при сбое остаётся прежним);
  ok — результат последней успешной проверки (True/False);  podpis — короткое значение;  oshibka — почему не прочиталось.
Ответ без явного `ok` (пустой, None, не словарь) — это сбой «пустой ответ», а не успех. Источника нет (не подключён) — `proverka` пуст.
Источники без читателя (машины, копия, тревоги) — честно «нет источника»: читатели добавляются позже, выдумывать их здесь нельзя.

Секретов не читает и не печатает: только публичный /api/health и файл снимка расхода (`raskhod-snimok.json`, поле `sobrano`).

  python3 tools/ops/lk_system_snapshot.py --once --fajl <snimok.json> [--baza URL] [--raskhod <raskhod-snimok.json>]
Код возврата: 0 — снимок записан, 2 — ошибка запуска.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
import ssl
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

VERSIYA = 1
ISTOCHNIKI = ('site', 'db', 'machines', 'spend', 'backup', 'alarms')
FORMAT = '%Y-%m-%dT%H:%M:%SZ'
TAJMAUT_S = 5.0


def utc_stroka(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime(FORMAT)


def novyj_istochnik() -> dict:
    return {'proverka': None, 'uspeh': None, 'ok': None, 'podpis': None, 'oshibka': None}


def primenit(prev: dict | None, rezultat, now: datetime) -> dict:
    """Один источник: `prev` — его прежняя запись, `rezultat` — что вернул читатель.

    None — читателя нет (источник не подключён): прежнее остаётся, новой попытки нет.
    Исключение / строка — попытка была, не прочиталось: `uspeh`/`ok`/`podpis` прежние, `oshibka` с причиной.
    Словарь с `ok` True/False — успех; `uspeh` = `vremya` из ответа (время самих данных), иначе `now`.
    Любое другое — «пустой ответ»: попытка была, успеха нет."""
    zapis = dict(novyj_istochnik())
    if isinstance(prev, dict):
        for k in zapis:
            zapis[k] = prev.get(k)
    if rezultat is None:
        return zapis
    t = utc_stroka(now)
    zapis['proverka'] = t
    if isinstance(rezultat, BaseException):
        zapis['oshibka'] = ('%s: %s' % (type(rezultat).__name__, rezultat))[:200]
        return zapis
    if isinstance(rezultat, str):
        zapis['oshibka'] = rezultat[:200]
        return zapis
    if not isinstance(rezultat, dict) or not isinstance(rezultat.get('ok'), bool):
        zapis['oshibka'] = 'пустой ответ'
        return zapis
    zapis['uspeh'] = rezultat.get('vremya') if isinstance(rezultat.get('vremya'), str) else t
    zapis['ok'] = rezultat['ok']
    zapis['podpis'] = rezultat.get('podpis') if isinstance(rezultat.get('podpis'), str) else None
    zapis['oshibka'] = None
    return zapis


def sobrat(prev: dict | None, rezultaty: dict, now: datetime) -> dict:
    """Весь снимок: `rezultaty` — {id: результат читателя}; ключа нет — читателя нет."""
    staryj = (prev or {}).get('istochniki') if isinstance(prev, dict) and prev.get('v') == VERSIYA else {}
    staryj = staryj if isinstance(staryj, dict) else {}
    return {'v': VERSIYA, 'sobrano': utc_stroka(now),
            'istochniki': {i: primenit(staryj.get(i), rezultaty.get(i), now) for i in ISTOCHNIKI}}


def chitat(put: str) -> dict | None:
    try:
        with open(put, encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def zapisat(put: str, sn: dict) -> None:
    papka = os.path.dirname(put) or '.'
    fd, tmp = tempfile.mkstemp(prefix='.lk-system-', suffix='.tmp', dir=papka)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(sn, f, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(tmp, put)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ── читатели ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def lokalnyj(baza: str) -> bool:
    """Адрес тест-стенда в закрытой сети (localhost, частный IP, *.local) — там сертификат самоподписанный. Боевой адрес — нет."""
    host = (urllib.parse.urlparse(baza).hostname or '').lower()
    if host == 'localhost' or host.endswith('.local'):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback


def kontekst(baza: str) -> ssl.SSLContext:
    """Сертификат проверяем всегда, кроме локального адреса (стенд с самоподписанным)."""
    ctx = ssl.create_default_context()
    if lokalnyj(baza):
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def zdorovje(baza: str) -> dict:
    """`/api/health` → {'site': …, 'db': …}. 503 сайт отдаёт с телом — читаем и его (база упала — это беда, а не «не прочиталось»)."""
    ctx = kontekst(baza)
    try:
        with urllib.request.urlopen(urllib.request.Request(baza.rstrip('/') + '/api/health', headers={'User-Agent': 'remlab-lk-system-snapshot'}),
                                    timeout=TAJMAUT_S, context=ctx) as r:
            telo = r.read(65536)
    except urllib.error.HTTPError as e:
        telo = e.read(65536)
    except Exception as e:  # noqa: BLE001 — любая сетевая беда = «не прочиталось», причина в снимок
        return {'site': e, 'db': e}
    try:
        h = json.loads(telo)
    except ValueError:
        return {'site': 'ответ не JSON', 'db': 'ответ не JSON'}
    if not isinstance(h, dict):
        return {'site': 'пустой ответ', 'db': 'пустой ответ'}
    db = (h.get('checks') or {}).get('db') if isinstance(h.get('checks'), dict) else None
    return {'site': {'ok': h.get('ok') is True, 'podpis': 'версия %s' % h.get('version', '?')},
            # «skipped»/нет поля — про базу ничего не известно: это не успех
            'db': {'ok': db == 'ok', 'podpis': 'отвечает' if db == 'ok' else 'не отвечает'} if db in ('ok', 'fail') else 'проверка базы выключена или пуста'}


def raskhod(put: str | None):
    """Снимок расхода (`snimok_raskhoda.py`): время данных — его `sobrano`. Нет файла/поля — не прочиталось."""
    if not put:
        return None
    d = chitat(put)
    if d is None:
        return 'файл расхода не читается'
    t = d.get('sobrano')
    if not isinstance(t, str):
        return 'в файле расхода нет времени сбора'
    try:
        datetime.strptime(t, FORMAT)
    except ValueError:
        return 'время сбора расхода нечитаемо'
    return {'ok': d.get('oshibka') in (None, ''), 'vremya': t, 'podpis': 'по состоянию на %s' % t}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--once', action='store_true', required=True)
    ap.add_argument('--fajl', required=True, help='куда писать снимок')
    ap.add_argument('--baza', help='адрес сайта для /api/health')
    ap.add_argument('--raskhod', help='raskhod-snimok.json')
    a = ap.parse_args(argv)
    now = datetime.now(timezone.utc)
    rez: dict = {}
    if a.baza:
        rez.update(zdorovje(a.baza))
    rez['spend'] = raskhod(a.raskhod)
    sn = sobrat(chitat(a.fajl), rez, now)
    zapisat(a.fajl, sn)
    print('snimok-sistemy: sobrano=%s ' % sn['sobrano'] + ' '.join('%s=%s' % (i, 'ok' if v['ok'] and not v['oshibka'] else ('oshibka' if v['oshibka'] else '-')) for i, v in sn['istochniki'].items()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
