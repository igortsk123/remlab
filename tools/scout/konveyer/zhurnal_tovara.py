"""Журнал товара — один источник «что с этим товаром уже пробовали и что про него сказали» (T-20261212-15; владелец TG 5204, 5205, «да» TG 5209). Без денег и нейросети.

    python3 -m tools.scout.konveyer.zhurnal_tovara <номер | последние 6 цифр>     # всё по товару: слова, пробы по времени, пути к моделям и кадрам
    python3 -m tools.scout.konveyer.zhurnal_tovara --list                          # товары, где конвейер расходится со словом владельца
    python3 -m tools.scout.konveyer.zhurnal_tovara --sobrat <папка прогона> […]    # дописать прежние прогоны (повторы пропускаются, ничего не удаляется)
    python3 -m tools.scout.konveyer.zhurnal_tovara --zapis <номер> --kto директор --slova '…' [--tg N] [--kadr путь] [--zhdem проверка,проверка]

Откуда строки: пробы — из паспортов прогонов (новый прогон дописывает сам, `run.py`) в `~/remlab-logs/zhurnal-tovara/progony.jsonl` (вне репозитория: прогоны не пачкают
рабочую копию; `REMLAB_ZHURNAL` меняет путь); слова владельца — `etalony-vladelca.json`, `zhurnal-slova.jsonl` рядом и реестр его файлов (`vladelec-fajl`);
вердикты директора — `zhurnal-slova.jsonl` (пишет `--zapis`). Журнал только дописывается.
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
import tempfile
from zoneinfo import ZoneInfo

ZDES = os.path.dirname(os.path.abspath(__file__))
ETALONY = os.path.join(ZDES, 'etalony-vladelca.json')
SLOVA = os.path.join(ZDES, 'zhurnal-slova.jsonl')
KTO = ('владелец', 'директор')
LONDON = ZoneInfo('Europe/London')


def hranilishche() -> str:
    return os.environ.get('REMLAB_ZHURNAL') or os.path.expanduser('~/remlab-logs/zhurnal-tovara/progony.jsonl')


def reestr_fajlov() -> str:
    return os.environ.get('REMLAB_VLADELEC') or os.path.expanduser('~/remlab-logs/vladelec-fajly/index.json')


def _stroki(put: str) -> list[dict]:
    """JSON по строке; нет файла — пусто, битая строка (оборванная запись) пропускается."""
    out = []
    try:
        with open(put, encoding='utf-8') as f:
            for s in f:
                try:
                    z = json.loads(s)
                except ValueError:
                    continue
                if isinstance(z, dict) and z.get('nomer'):
                    out.append(z)
    except FileNotFoundError:
        pass
    return out


def _dopisat_stroku(put: str, z: dict) -> None:
    os.makedirs(os.path.dirname(put) or '.', exist_ok=True)
    with open(put, 'a', encoding='utf-8') as f:
        f.write(json.dumps(z, ensure_ascii=False, sort_keys=True) + '\n')


# ---------- пробы из паспортов ----------

def sposob(d: dict) -> str:
    """Чем делали модель — из паспорта. Незнакомая ветка называется своим именем: новый способ не теряется."""
    g = d.get('gen') or {}
    vetka = str(g.get('vetka') or '')
    if vetka == 'kod':
        return f'кодом ({g.get("model") or "?"})'
    imya = 'Pixal3D (Comfy)' if vetka == 'pixal3d-tex/comfy' else vetka or 'способ не записан'
    if (d.get('put') or {}).get('put') == 'mv':
        imya += ', несколько фото'
    return imya + (f', seed {g["seed"]}' if g.get('seed') is not None else '')


def iz_pasporta(papka: str, d: dict) -> dict | None:
    """Паспорт → строка журнала; None — модели не было и денег не тратили (пробы не было)."""
    from . import stranica as S
    shagi = {z.get('imya'): z for z in d.get('shagi') or []}
    gen = shagi.get('gen') or {}
    if gen.get('status') != 'proshla' and not d.get('dollary_vsego'):
        return None
    stop = S.shag_stop(d)
    pr = str(stop.get('prichina') or (d.get('itog') or {}).get('prichina') or '')
    put = os.path.join(papka, 'pasport.json')
    try:
        kogda = os.path.getmtime(put)
    except OSError:
        return None
    fajl = lambda imya: os.path.join(papka, imya) if os.path.isfile(os.path.join(papka, imya)) else ''  # noqa: E731
    glb = next((fajl(i) for i in ('glb.glb', 'glb_cvet.glb', 'glb_forma.glb', 'glb_syroy.glb') if fajl(i)), '')
    sha = (gen.get('chisla') or {}).get('sha_glb_syroy') or (((gen.get('vyhod') or {}).get('glb_syroy') or ['', ''])[1])[:16]
    kod = pr.split(':')[0].strip() if ':' in pr else ''
    return {'nomer': d['nomer'], 'data': dt.datetime.fromtimestamp(kogda, LONDON).strftime('%Y-%m-%d %H:%M'), 'sposob': sposob(d), 'sha': sha,
            'progon': papka, 'glb': glb, 'kadr': fajl('list.jpg'),
            'konvejer': {'status': (d.get('itog') or {}).get('status') or '', 'shag': stop.get('imya') or '', 'kod': kod, 'slovami': S.razobrat(d)[1]}}


def klyuch(z: dict) -> tuple:
    """Одна и та же модель с тем же вердиктом (повторный обход без генерации) — одна строка."""
    k = z.get('konvejer') or {}
    return z['nomer'], z.get('sposob'), z.get('sha'), k.get('status'), k.get('shag'), k.get('kod')


def vremennaya(papka: str) -> bool:
    """Временная папка (тесты, самопроверки) — не прогон: в общий журнал не пишем."""
    p = os.path.realpath(papka)
    korni = [tempfile.gettempdir(), '/tmp', os.environ.get('REMLAB_TMP'), os.path.expanduser('~/remlab-scratch')]
    return any(k and p.startswith(os.path.realpath(k) + os.sep) for k in korni)


def dopisat(papka: str, d: dict, est: set | None = None) -> bool:
    """Дописать пробу товара в журнал. Уже есть такая — False. Во временной папке без явного `REMLAB_ZHURNAL` не пишет."""
    if not os.environ.get('REMLAB_ZHURNAL') and vremennaya(papka):
        return False
    z = iz_pasporta(papka, d)
    if z is None:
        return False
    est = {klyuch(x) for x in _stroki(hranilishche())} if est is None else est
    if klyuch(z) in est:
        return False
    _dopisat_stroku(hranilishche(), z)
    est.add(klyuch(z))
    return True


def sobrat(papki: list[str]) -> int:
    """Все паспорта прогонов (`<папка>/<товар>/pasport.json`), от старого к новому. → сколько строк добавлено."""
    from . import stranica as S
    vse, _ = S.chitat_progony(papki)
    pary = sorted(((os.path.getmtime(os.path.join(p, 'pasport.json')), p, d) for spisok in vse.values() for p, d in spisok), key=lambda x: (x[0], x[1]))
    est = {klyuch(x) for x in _stroki(hranilishche())}
    return sum(dopisat(p, d, est) for _, p, d in pary)


def proby(nomer: str) -> list[dict]:
    vidennye, out = set(), []
    for z in sorted((z for z in _stroki(hranilishche()) if z['nomer'] == nomer), key=lambda z: z.get('data') or ''):
        if klyuch(z) not in vidennye:
            vidennye.add(klyuch(z))
            out.append(z)
    return out


# ---------- слова ----------

def etalony(put: str | None = None, slova_put: str | None = None) -> list[dict]:
    """Эталоны владельца + его слова из `zhurnal-slova.jsonl` с ожидаемыми проверками: то, по чему проверяется прогон. Один товар — одна запись: новое слово
    заменяет прежнее, проверки складываются."""
    with open(put or ETALONY, encoding='utf-8') as f:
        po_nomeru = {e['nomer']: dict(e) for e in json.load(f)['etalony']}
    for z in _stroki(slova_put or SLOVA):
        if z.get('kto') == 'владелец' and z.get('zhdem'):
            e = po_nomeru.setdefault(z['nomer'], {'nomer': z['nomer'], 'imya': '', 'zhdem': []})
            e.update(slova=z.get('slova') or '', istochnik=f'TG {z["tg"]}' if z.get('tg') else z.get('data') or 'журнал', zhdem=list(dict.fromkeys(e['zhdem'] + z['zhdem'])))
    return list(po_nomeru.values())


def slova(nomer: str) -> list[dict]:
    """Что сказали про товар, по порядку появления: эталоны, файлы владельца, где назван номер, записи `--zapis`. → [{'kto','slova','tg','data','kadr'}]."""
    out = []
    with open(ETALONY, encoding='utf-8') as f:
        for e in json.load(f)['etalony']:
            if e['nomer'] == nomer:
                istochnik = e.get('istochnik') or ''                          # эталон без номера TG — не слово владельца (вердикт директора)
                out.append({'kto': 'владелец' if 'TG' in istochnik else 'директор', 'slova': e['slova'], 'tg': istochnik, 'data': '', 'kadr': ''})
    hvost = nomer.split(':')[-1]
    kak = re.compile(rf'(?<!\d)({re.escape(hvost)}|{re.escape(hvost[-6:])})(?!\d)')
    try:
        with open(reestr_fajlov(), encoding='utf-8') as f:
            fajly = json.load(f)
    except (OSError, ValueError):
        fajly = []
    for z in fajly:
        if kak.search(str(z.get('chto') or '')):
            out.append({'kto': 'файл владельца', 'slova': z['chto'], 'tg': f'TG {z.get("tg")}', 'data': z.get('data') or '', 'kadr': z.get('fajl') or ''})
    for z in _stroki(SLOVA):
        if z['nomer'] == nomer:
            out.append({'kto': z.get('kto'), 'slova': z.get('slova') or '', 'tg': f'TG {z["tg"]}' if z.get('tg') else '', 'data': z.get('data') or '', 'kadr': z.get('kadr') or ''})
    return out


def poslednee_slovo(nomer: str) -> dict | None:
    """Последнее слово ВЛАДЕЛЬЦА по товару — подпись на листе показа."""
    return next((z for z in reversed(slova(nomer)) if z['kto'] == 'владелец'), None)


def zapisat_slovo(nomer: str, kto: str, tekst: str, tg: str = '', kadr: str = '', zhdem: list | None = None) -> dict:
    if kto not in KTO:
        raise ValueError(f'кто: {" | ".join(KTO)}')
    if not tekst.strip():
        raise ValueError('пустые слова')
    z = {'nomer': nomer, 'kto': kto, 'slova': tekst.strip(), 'tg': tg, 'kadr': kadr, 'data': dt.datetime.now(LONDON).strftime('%Y-%m-%d %H:%M')}
    if zhdem:
        from . import sverka_etalon as SV
        net = [x for x in zhdem if x not in SV.PROVERKI]
        if net:
            raise ValueError(f'нет такой проверки: {", ".join(net)}; есть: {", ".join(SV.PROVERKI)}')
        z['zhdem'] = zhdem
    _dopisat_stroku(SLOVA, z)
    return z


# ---------- выдача ----------

def izvestnye() -> dict[str, str]:
    """номер → имя (где имя известно)."""
    out = {z['nomer']: '' for z in _stroki(hranilishche()) + _stroki(SLOVA)}
    out.update({e['nomer']: e.get('imya') or '' for e in etalony()})
    return out


def najti(chto: str) -> str:
    """Полный номер по «магазин:хеш» или последним цифрам; не один — ошибка."""
    if ':' in chto:
        return chto
    est = sorted(n for n in izvestnye() if n.endswith(chto))
    if len(est) != 1:
        raise ValueError(f'по «{chto}» товаров: {len(est)}' + (f' — {", ".join(est)}' if est else ''))
    return est[0]


def rashozhdeniya() -> list[dict]:
    """Товары, где последняя проба конвейера не отвечает слову владельца (проверки — `sverka_etalon.PROVERKI`)."""
    from . import sverka_etalon as SV
    out = []
    for e in etalony():
        pr = proby(e['nomer'])
        if not pr:
            continue
        papka = pr[-1]['progon']
        try:
            with open(os.path.join(papka, 'pasport.json'), encoding='utf-8') as f:
                d = json.load(f)
        except (OSError, ValueError):
            out.append({'nomer': e['nomer'], 'imya': e.get('imya'), 'slova': e['slova'], 'tg': e.get('istochnik'), 'konvejer': pr[-1]['konvejer']['slovami'],
                        'rashoditsya': ['паспорт последней пробы не читается'], 'progon': papka})
            continue
        plohie = [x for x in (SV.PROVERKI[p][1]([(papka, d)], d) for p in e['zhdem']) if x]
        if plohie:
            out.append({'nomer': e['nomer'], 'imya': e.get('imya'), 'slova': e['slova'], 'tg': e.get('istochnik'), 'konvejer': pr[-1]['konvejer']['slovami'],
                        'rashoditsya': plohie, 'progon': papka})
    return out


def tekst_tovara(nomer: str) -> str:
    imya = izvestnye().get(nomer) or ''
    s = [f'{nomer} {imya}'.rstrip(), 'Сказано:']
    for z in slova(nomer):
        hvost = ', '.join(x for x in (z['data'], z['tg']) if x)
        s.append(f'  {z["kto"]}: «{z["slova"]}»' + (f' ({hvost})' if hvost else ''))
        if z['kadr']:
            s.append(f'    кадр: {z["kadr"]}')
    if len(s) == 2:
        s.append('  ничего')
    s.append('Пробы:')
    pr = proby(nomer)
    for z in pr:
        k = z['konvejer']
        s.append(f'  {z["data"]} · {z["sposob"]} · конвейер: {k["status"]}' + (f' ({k["shag"]}{": " + k["kod"] if k["kod"] else ""})' if k['shag'] else '') + f' — {k["slovami"]}')
        s.append(f'    модель: {z["glb"] or "нет"}' + (f' · кадр: {z["kadr"]}' if z['kadr'] else ''))
    if not pr:
        s.append('  нет')
    return '\n'.join(s)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog='python3 -m tools.scout.konveyer.zhurnal_tovara', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('nomer', nargs='?')
    ap.add_argument('--list', action='store_true', help='расхождения «конвейер ≠ владелец»')
    ap.add_argument('--sobrat', nargs='+', metavar='ПАПКА')
    ap.add_argument('--zapis', metavar='НОМЕР')
    ap.add_argument('--kto', choices=KTO)
    ap.add_argument('--slova')
    ap.add_argument('--tg', default='')
    ap.add_argument('--kadr', default='')
    ap.add_argument('--zhdem', default='')
    a = ap.parse_args(argv)
    try:
        if a.sobrat:
            print(f'добавлено строк: {sobrat(a.sobrat)} → {hranilishche()}')
        elif a.zapis:
            if not a.kto or not a.slova:
                ap.error('к --zapis нужны --kto и --slova')
            print(json.dumps(zapisat_slovo(najti(a.zapis), a.kto, a.slova, a.tg, a.kadr, [x for x in a.zhdem.split(',') if x]), ensure_ascii=False))
        elif a.list:
            r = rashozhdeniya()
            for x in r:
                kto = 'владелец' if 'TG' in str(x['tg']) else 'директор'
                print(f'{x["nomer"]} {x["imya"]}: {kto} «{x["slova"]}» ({x["tg"]}) · конвейер: {x["konvejer"]} · расходится: {"; ".join(x["rashoditsya"])}')
            print(f'расхождений: {len(r)}')
        elif a.nomer:
            print(tekst_tovara(najti(a.nomer)))
        else:
            ap.error('нужен номер, --list, --sobrat или --zapis')
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
