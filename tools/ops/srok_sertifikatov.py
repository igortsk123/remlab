#!/usr/bin/env python3
"""Сторож срока сертификатов (Z101 А11/Д9, владелец TG 4525): прод `remont-lab.online`, новый прод `rem-lab.online`, `www.`, `api.`, `ruapi.`
и тестовый сайт. Раз в сутки (таймер `remlab-srok-sertifikatov.timer` на машине директора) открывает каждое имя снаружи, как браузер,
берёт всю цепочку и проверяет: имя есть в сертификате, до конца срока самого короткого в цепочке (у стенда — и УЦ стенда) ≥ 14 дн.,
и сертификат обновился вовремя (Caddy обновляет сам примерно за 30 дн., стенд — за 20; осталось меньше «obnovlenie_za − 5» → обновление
не проходит, сигнал раньше порога). Плохо → одна строка в окно директора (`tools/direktor/stroka.py`, адресат по `kto.py`).
Имя с `zhdem=false` ещё не выпущено по плану: нет сертификата — не тревога; появился — проверяется как все.
Цели — `infra/server/direktor/srok-sertifikatov.json`. Только чтение: ничего на серверах не меняет, ключей не читает.
    srok_sertifikatov.py [--proba] [--celi ФАЙЛ]     --proba: напечатать итог, директору не слать. Код: 0 — всё хорошо, 1 — есть тревога.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CELI = os.path.join(ROOT, 'infra', 'server', 'direktor', 'srok-sertifikatov.json')
STROKA = os.path.join(ROOT, 'tools', 'direktor', 'stroka.py')
STATE = os.environ.get('SROK_STATE') or os.path.expanduser('~/.local/state/remlab/srok-sertifikatov.json')
PEM = re.compile(r'-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----', re.S)


def openssl(args: list[str], vhod: str = '', timeout: int = 20) -> subprocess.CompletedProcess:
    return subprocess.run(['openssl', *args], input=vhod, capture_output=True, text=True, timeout=timeout)


def cepochka(host: str, port: int, sni: str) -> list[str]:
    """PEM всех сертификатов, которые отдал сервер (без проверки доверия: стенд подписан своим УЦ). Не ответил — []."""
    args = ['s_client', '-connect', f'{host}:{port}', '-showcerts']
    args += ['-servername', sni] if sni else ['-noservername']
    try:
        r = openssl(args, vhod='')
    except subprocess.TimeoutExpired:
        return []
    return PEM.findall(r.stdout)


def razobrat(pem: str) -> dict:
    """{'konec': unix-время notAfter, 'san': текст SAN} одного сертификата."""
    end = openssl(['x509', '-noout', '-enddate'], vhod=pem).stdout.strip().split('=', 1)[-1]
    san = openssl(['x509', '-noout', '-ext', 'subjectAltName'], vhod=pem).stdout
    konec = datetime.strptime(end, '%b %d %H:%M:%S %Y %Z').replace(tzinfo=timezone.utc).timestamp()
    return {'konec': konec, 'san': san}


def ocenit(cel: dict, certs: list[dict], porog: int, zapas: int, seychas: float) -> tuple[str, str]:
    """→ (уровень, текст): уровень 'ok' | 'zhdem' (ещё не выпущен по плану) | 'trevoga'."""
    imya = cel['imya']
    if not certs:
        if not cel.get('zhdem', True):
            return 'zhdem', f'{imya}: ещё не выпущен (ждём: {cel.get("kogda", "по плану")})'
        return 'trevoga', f'{imya}: сертификат не получен — сайт не отвечает по TLS'
    ozhid = cel['ozhid']
    if not re.search(re.escape(ozhid) + r'(,|\s|$)', certs[0]['san']):
        if not cel.get('zhdem', True):
            return 'zhdem', f'{imya}: ещё не выпущен (ждём: {cel.get("kogda", "по плану")}; сейчас отдаётся чужой сертификат)'
        return 'trevoga', f'{imya}: в сертификате нет {ozhid} — отдаётся чужой'
    dni = int((min(c['konec'] for c in certs) - seychas) // 86400)
    if dni < 0:
        return 'trevoga', f'{imya}: сертификат ИСТЁК {-dni} дн. назад'
    if dni < porog:
        return 'trevoga', f'{imya}: до конца срока {dni} дн. (< {porog}) — само не обновилось'
    pozdno = int(cel.get('obnovlenie_za', 30)) - zapas
    if dni < pozdno:
        return 'trevoga', f'{imya}: осталось {dni} дн., а должно было обновиться за {cel.get("obnovlenie_za", 30)} — обновление не проходит'
    return 'ok', f'{imya}: {dni} дн.'


def main(argv=None, poluchit=cepochka, poslat=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--proba', action='store_true')
    ap.add_argument('--celi', default=CELI)
    a = ap.parse_args(argv)
    with open(a.celi, encoding='utf-8') as f:
        cfg = json.load(f)
    seychas = time.time()
    itog = []
    for cel in cfg['celi']:
        certs = [razobrat(p) for p in poluchit(cel['host'], int(cel['port']), cel.get('sni', ''))]
        itog.append(ocenit(cel, certs, int(cfg['porog_dney']), int(cfg['zapas_obnovleniya_dney']), seychas))
    for ur, t in itog:
        print(('❗ ' if ur == 'trevoga' else '· ') + t)
    trevogi = [t for ur, t in itog if ur == 'trevoga']
    try:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        with open(STATE, 'w', encoding='utf-8') as f:
            json.dump({'vremya': int(seychas), 'itog': itog}, f, ensure_ascii=False)
    except OSError:
        pass
    if trevogi and not a.proba:
        stroka = '❗ сертификаты (сторож срока Z101): ' + '; '.join(trevogi)
        if poslat:
            poslat(stroka)
        else:
            r = subprocess.run([sys.executable, STROKA, '--shapka', '[сторож] ', stroka], capture_output=True, text=True, timeout=120)
            if r.returncode != 0:
                print('директору не доставлено: ' + (r.stderr or r.stdout)[-300:], file=sys.stderr)
    return 1 if trevogi else 0


if __name__ == '__main__':
    sys.exit(main())
