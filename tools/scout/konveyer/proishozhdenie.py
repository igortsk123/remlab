"""Происхождение модели и «готово» по хешу файла (T-20261212-z78; канва конвейера, шаги 6 и 8; план konveyer-75-vse-01, З8). ОДИН источник для всех счётчиков.

МЕТКА. Шаг «upak» пишет в итоговый GLB (основной и телефонный) `asset.extras.remlab`: товар, конвейер, версия кода, путь и генерация из паспорта, шаги с их хешами
входа, хеши фото. Времени в метке нет: тот же вход даёт те же байты. Паспорт только читается (пишет его `pasport.py`).

«ГОТОВО» — это не наличие файла: итог паспорта «gotovo» И sha итогового GLB на диске равен `itog.sha_glb`. Подменили файл — «готово» пропадает само.

Счётчик:
  python -m tools.scout.konveyer.proishozhdenie --reestr tools/scout/rules/konvejery-75.json      # строка на конвейер (spisok и modeli — из реестра)
  python -m tools.scout.konveyer.proishozhdenie --spisok <файл номеров> '<маска .glb>' …
  python -m tools.scout.konveyer.proishozhdenie --metka <файл.glb>                                # что записано в файле
  python -m tools.scout.konveyer.proishozhdenie --vosstanovit <файл.glb> --po <журнал>:<строка>  # запись задним числом, если паспорт о файле не знает
`--json` — числа машиной.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import struct
import sys
import time

try:
    from . import kontrakt as K
except ImportError:                                   # отдельный запуск и тесты из папки konveyer
    import kontrakt as K

SKHEMA_METKI = 1
VOSSTANOVLENO = 'proishozhdenie.json'                   # запись задним числом рядом с файлом; паспорт прогона не правится
ZAPAS_METKI = 16384                                   # на столько байт меток может стать тяжелее файл: шаг «upak» держит этот запас под пределом веса
_JSON_CHUNK = 0x4E4F534A
_NOMER = re.compile(r'(?<!\d)(\d{4,7})[:_](\d{6,})(?!\d)')


# ───────────── метка в GLB ─────────────
def _razobrat_glb(data: bytes) -> tuple[dict, bytes]:
    """→ (JSON, все байты после JSON-куска как есть). Не GLB — ValueError."""
    if len(data) < 20 or data[:4] != b'glTF':
        raise ValueError('не GLB')
    n, tip = struct.unpack('<II', data[12:20])
    if tip != _JSON_CHUNK or 20 + n > len(data):
        raise ValueError('не GLB: первым куском должен быть JSON')
    return json.loads(data[20:20 + n]), data[20 + n:]


def postavit(put: str, metka: dict) -> None:
    """Записать метку в `asset.extras.remlab` на месте (атомарно). Куски с геометрией и картинками не трогаются — те же байты."""
    with open(put, 'rb') as f:
        data = f.read()
    j, hvost = _razobrat_glb(data)
    j.setdefault('asset', {'version': '2.0'}).setdefault('extras', {})['remlab'] = metka
    js = json.dumps(j, separators=(',', ':')).encode('utf-8')
    js += b' ' * ((4 - len(js) % 4) % 4)
    vyhod = struct.pack('<4sII', b'glTF', 2, 20 + len(js) + len(hvost)) + struct.pack('<II', len(js), _JSON_CHUNK) + js + hvost
    if len(vyhod) - len(data) > ZAPAS_METKI:
        raise ValueError(f'метка тяжелее запаса: {len(vyhod) - len(data)} байт из {ZAPAS_METKI}')
    tmp = f'{put}.{os.getpid()}.metka'
    try:
        with open(tmp, 'wb') as f:
            f.write(vyhod)
        os.replace(tmp, put)
    finally:
        if os.path.exists(tmp):                                                     # запись не удалась (диск полон): обрезка рядом с товаром не нужна
            os.unlink(tmp)


def prochitat(put: str) -> dict | None:
    with open(put, 'rb') as f:
        j, _ = _razobrat_glb(f.read())
    return ((j.get('asset') or {}).get('extras') or {}).get('remlab')


def metka(tovar, kontekst=None) -> dict:
    """Метка для файла товара по его паспорту (его записи шагов ДО упаковки) и входному `glb_cvet`."""
    d = _pasport(tovar.papka) or {}
    dop = getattr(kontekst, 'dop', None) or {}
    progon = getattr(kontekst, 'papka_progona', None) or os.path.dirname(os.path.normpath(tovar.papka))
    cvet = tovar.fayly.get('glb_cvet')
    return {'skhema': SKHEMA_METKI, 'tovar': tovar.nomer,
            'konvejer': str(dop.get('konvejer') or os.path.basename(os.path.normpath(progon))),
            'versiya_koda': getattr(kontekst, 'versiya_koda', 'neizvestno'),
            'put': (d.get('put') or {}).get('put'), 'gen': d.get('gen') or {},
            'foto_sha': (d.get('vhod') or {}).get('foto') or [],
            'shagi': [{'shag': z.get('imya'), 'status': z.get('status'), 'vhod_sha': z.get('vhod_sha')} for z in d.get('shagi') or [] if z.get('imya') not in ('upak', 'list')],
            'vhod_upak_sha': K.sha_fayla(cvet) if cvet and os.path.isfile(cvet) else None}


# ───────────── «готово» по хешу ─────────────
def _pasport(papka: str) -> dict | None:
    try:
        with open(os.path.join(papka, 'pasport.json'), encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and isinstance(d.get('shagi'), list) else None


def fajl_shaga(papka: str, d: dict, imya: str = 'glb') -> str | None:
    """Путь файла с логическим именем по записям паспорта (позднее перекрывает раннее)."""
    for z in reversed(d.get('shagi') or []):
        para = (z.get('vyhod') or {}).get(imya)
        if para:
            return para[0] if os.path.isabs(para[0]) else os.path.join(papka, para[0])
    return None


def pochemu_ne_gotovo(papka: str, d: dict) -> str:
    """'' — «готово» подтверждено файлом на диске; иначе причина."""
    itog = d.get('itog') or {}
    if itog.get('status') != 'gotovo':
        return itog.get('prichina') or 'итог не «готово»'
    put = fajl_shaga(papka, d)
    if not itog.get('sha_glb') or not put or not os.path.isfile(put):
        return 'нет итогового файла или его sha'
    if K.sha_fayla(put) != itog['sha_glb']:
        return 'итоговый файл изменён после «готово» (sha не совпал)'
    return ''


def nomer(s: str) -> str | None:
    m = _NOMER.findall(s)
    return f'{m[-1][0]}:{m[-1][1]}' if m else None


# ───────────── запись задним числом ─────────────
def _vosstanovlennye(papka: str, n: str) -> dict:
    """{путь: sha} из записей задним числом про товар `n`."""
    try:
        with open(os.path.join(papka, VOSSTANOVLENO), encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    if d.get('nomer') != n:
        return {}
    return {os.path.normpath(os.path.join(papka, imya)): z.get('sha') for imya, z in (d.get('fajly') or {}).items()}


def vosstanovit(fajl: str, po: str) -> dict:
    """Записать происхождение файла, о котором паспорт молчит. `po` — «журнал:строка» с «товар <номер> done … <ответ нейросети .glb>»:
    номер в строке — тот же товар, и sha названного там файла равна sha `fajl`. Нет такого доказательства — ValueError, записи не будет."""
    zhurnal, _, nom_stroki = po.rpartition(':')
    with open(zhurnal, encoding='utf-8', errors='replace') as f:
        stroki = f.read().splitlines()
    tekst = stroki[int(nom_stroki) - 1] if nom_stroki.isdigit() and 0 < int(nom_stroki) <= len(stroki) else ''
    n = nomer(fajl)
    m = re.search(r'товар (\S+) done\b.*?(/\S+\.glb)', tekst)
    if not n or not m or m[1] != n:
        raise ValueError(f'строка журнала не про готовый ответ по товару {n}: {po}')
    sha = K.sha_fayla(fajl)
    if not os.path.isfile(m[2]) or K.sha_fayla(m[2]) != sha:
        raise ValueError(f'файл из строки журнала не тот же, что {fajl}: sha не совпала или файла нет')
    papka = os.path.dirname(os.path.abspath(fajl))
    put = os.path.join(papka, VOSSTANOVLENO)
    d = {'nomer': n, 'fajly': {}}
    if os.path.isfile(put):
        with open(put, encoding='utf-8') as f:
            d = json.load(f)
        if d.get('nomer') != n:
            raise ValueError(f'в {put} записан другой товар: {d.get("nomer")}')
    zapis = {'sha': sha, 'istochnik': m[2], 'zhurnal': po, 'stroka': tekst[:200],
             'data': time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(os.path.getmtime(m[2]))), 'pometka': f'восстановлено по журналу {po}'}
    d['fajly'][os.path.basename(fajl)] = zapis
    tmp = f'{put}.{os.getpid()}.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, put)
    return zapis


def _bez_razmera(put: str | None, spisok: set) -> set:
    """Товары, которые не гнали: в карточке нет размера (слово владельца TG 5663). Файл .jsonl тот же, что пометки страницы."""
    if not put or not os.path.isfile(os.path.expanduser(put)):
        return set()
    with open(os.path.expanduser(put), encoding='utf-8') as f:
        return {z['nomer'] for z in (json.loads(x) for x in f if x.strip()) if z.get('nomer') in spisok}


def schet(maski: list, spisok: set) -> dict:
    """Товары списка по файлам `.glb` из масок → {'modelej', 'gotovo', 'bez_zapisi', 'podmeneny', 'vosstanovleno'} (множества номеров).
    modelej — есть файл, sha которого записан в паспорте рядом или задним числом (`vosstanovit`; такие отдельно в vosstanovleno); gotovo — подтверждено `pochemu_ne_gotovo`; bez_zapisi — файл есть, а паспорта о нём нет
    (старые прогоны): в модели не входит; podmeneny — паспорт записал файл с этим именем, но с другим sha."""
    out = {k: set() for k in ('modelej', 'gotovo', 'bez_zapisi', 'podmeneny', 'vosstanovleno')}
    po_pasportu: set = set()
    po_papkam: dict = {}
    for maska in maski or []:
        for p in glob.iglob(os.path.expanduser(maska), recursive=True):
            n = nomer(p)
            if n in spisok and os.path.isfile(p) and os.path.getsize(p) > 5000:
                po_papkam.setdefault((os.path.dirname(p), n), set()).add(p)
    for (papka, n), fajly in po_papkam.items():
        d = _pasport(papka)
        if d is not None and d.get('nomer') != n:
            d = None
        zadnim = _vosstanovlennye(papka, n)
        zapisano = {}
        for z in (d or {}).get('shagi') or []:
            for put, sha in (z.get('vyhod') or {}).values():
                zapisano[os.path.normpath(put if os.path.isabs(put) else os.path.join(papka, put))] = sha
        for p in fajly:
            sha, kuda = zapisano.get(os.path.normpath(p)), po_pasportu
            if sha is None:
                sha, kuda = zadnim.get(os.path.normpath(os.path.abspath(p))), out['vosstanovleno']
            if sha is None:
                out['bez_zapisi'].add(n)
            elif K.sha_fayla(p) != sha:
                out['podmeneny'].add(n)
            else:
                out['modelej'].add(n)
                kuda.add(n)
        if d is not None and not pochemu_ne_gotovo(papka, d):
            out['gotovo'].add(n)
    out['vosstanovleno'] -= po_pasportu
    out['bez_zapisi'] -= out['modelej']
    return out


def stroka(klyuch: str, s: dict, vsego: int) -> str:
    t = f'{klyuch}: моделей {len(s["modelej"])}/{vsego} · готово {len(s["gotovo"])}'
    if s.get('vosstanovleno'):
        t += f' · из них запись восстановлена по журналу {len(s["vosstanovleno"])}'
    if s.get('bez_razmera'):
        t += f' · не гнали: нет размера {len(s["bez_razmera"])}'
    if s['bez_zapisi']:
        t += f' · файлов без записи в паспорте {len(s["bez_zapisi"])}'
    if s['podmeneny']:
        t += f' · ❗ файл изменён после записи {len(s["podmeneny"])}'
    return t


def _spisok(put: str) -> set:
    with open(os.path.expanduser(put), encoding='utf-8') as f:
        return {n for n in (nomer(x) for x in f) if n}


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--reestr')
    ap.add_argument('--spisok')
    ap.add_argument('--metka')
    ap.add_argument('--vosstanovit')
    ap.add_argument('--po')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('maski', nargs='*')
    a = ap.parse_args(argv)
    if a.metka:
        print(json.dumps(prochitat(a.metka), ensure_ascii=False, indent=1))
        return 0
    if a.vosstanovit:
        if not a.po:
            ap.error('к --vosstanovit нужен --po <журнал>:<строка>')
        print(json.dumps(vosstanovit(a.vosstanovit, a.po), ensure_ascii=False))
        return 0
    if a.reestr:
        with open(a.reestr, encoding='utf-8') as f:
            r = json.load(f)
        spisok = _spisok(a.spisok or r['spisok'])
        zadaniya = [(k['klyuch'], k.get('modeli') or []) for k in r['konvejery']]
        razmer = {k['klyuch']: k.get('bez_razmera') for k in r['konvejery']}
    elif a.spisok and a.maski:
        spisok, zadaniya, razmer = _spisok(a.spisok), [('счёт', a.maski)], {}
    else:
        ap.error('нужен --reestr, либо --spisok и маски, либо --metka')
    itogi = {klyuch: schet(maski, spisok) for klyuch, maski in zadaniya}
    for klyuch, s in itogi.items():
        s['bez_razmera'] = _bez_razmera(razmer.get(klyuch), spisok) - s['modelej']
    if a.json:
        print(json.dumps({'vsego': len(spisok), 'konvejery': {k: {n: sorted(v) for n, v in s.items()} for k, s in itogi.items()}}, ensure_ascii=False))
    else:
        print('\n'.join(stroka(k, s, len(spisok)) for k, s in itogi.items()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
