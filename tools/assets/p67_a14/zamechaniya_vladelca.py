#!/usr/bin/env python3
"""Z4273 (направление 2, владелец TG 2123, 01.01: «не хочу повторять одно и то же 10 раз»): регресс-набор замечаний владельца.

Что делает (платного 0, сеть и запись в боевое не нужны; читает только протоколы интегратора и реестр жалоб Z3884):
  1. Реестр — `reestr_zamechanij.json`: 20 замечаний владельца ZH-01…ZH-20 (TG 1550–1758): жалоба → товары владельца → правило и меры
     (ключи этапа `proverki` протокола интегратора, пороги живут только в proverki_a08.json — здесь чисел порогов нет) → что было на старом файле.
  2. Свод — `zamechaniya-vladelca.json`: замечание → товар → мера → было/стало → закрыто / открыто / вернулось.
       • (а) на товаре владельца: все меры замечания в статусе OK в итоговом протоколе;
       • (б) на всех остальных товарах того же типа деталей: мера (или правило) применима — значит та же ошибка должна быть проверена; FAIL и UNKNOWN
         среди них держат замечание открытым (правило типа, а не номер товара: кто входит в тип, решает применимость правила в протоколе);
       • «закрыто» — и (а), и (б); «вернулось» — замечание, закрытое в прошлом своде, снова не закрыто (залипает, пока не закроется опять);
         «открыто» — ещё ни разу не закрывалось. UNKNOWN и «нет меры» — не закрыто (нельзя доказать, что ошибки нет).
       • строка «ваши замечания: закрыто N из 20, вернулось M» — в поле `svodka.stroka` (для общей сводки Z4251).
  3. Тест CI (`test_zamechaniya_vladelca.py`): закрытое замечание, снова открывшееся, — красный (в синтетических протоколах и в закоммиченном
     `zamechaniya-vladelca.json`: статус «вернулось» там недопустим). Свод с протоколами гоняется на cpu1: `--proverit` даёт код 1 при «вернулось».
  4. Защита «принятое не хуже» (`reshenie_o_podmene`): итоговая модель по каждой мере не хуже «Было» (модель, принятая владельцем на странице);
     иначе автомат её не подменяет и пишет причину (сборщик страницы `sborka_stranicy_a14_c4.py --bylo-mery …` вызывает её в решении о карточке).
Номеров товаров в коде нет: они — только в реестре и тестовых данных.

  python3 zamechaniya_vladelca.py svod --protokoly <папка с nNN/itog-protokol.json> [--proshloe zamechaniya-vladelca.json] [--out файл] [--proverit]
  python3 zamechaniya_vladelca.py ne-huzhe --bylo bylo-mery.json --protokoly <папка> [--out файл]      # по каждому товару: подмена разрешена или нет"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))      # tools/assets: svod_67 — единый источник Q и загрузки протоколов
import svod_67 as SV  # noqa: E402
import vorota_vesa_stranica_v2 as VV  # noqa: E402

REESTR = os.path.join(HERE, 'reestr_zamechanij.json')
ZAKRYTO, OTKRYTO, VERNULOS = 'zakryto', 'otkryto', 'vernulos'
ETAP_PROVERKI = 'proverki'
OK, FAIL, UNKNOWN, NE_PRIMENIMO, NET_PROTOKOLA = 'OK', 'FAIL', 'UNKNOWN', 'NE_PRIMENIMO', 'NET_PROTOKOLA'
VES_OK = VV.proverit_baza(1, 1)[0]             # «ОК» — та же строка, что у ворот веса
EPS = 1e-9
VOSPROIZVEDENO = 'VOSPROIZVEDENO'
STATUSY_MERY = (VOSPROIZVEDENO, 'CHASTICHNO', 'NET_ZAMERA', 'NET_AVTOPROVERKI')    # реестр Z3884: воспроизводит ли мера жалобу владельца


# ---------- чтение ----------
def prochitat_reestr(put=None):
    with open(put or REESTR, encoding='utf-8') as f:
        r = json.load(f)
    zs = r.get('zamechaniya')
    if not isinstance(zs, list) or len(zs) != r.get('zamechanij'):
        raise ValueError('реестр: число замечаний не сходится с заявленным')
    ids = [z.get('id') for z in zs]
    if len(set(ids)) != len(ids):
        raise ValueError('реестр: повторяется номер замечания')
    for z in zs:
        if z.get('rezhim') not in ('mery', 'pravilo', 'ves', 'Q'):
            raise ValueError('реестр %s: режим %r' % (z.get('id'), z.get('rezhim')))
        if z['rezhim'] in ('mery', 'pravilo') and not z.get('mery'):
            raise ValueError('реестр %s: нет мер' % z.get('id'))
        if z.get('mera_vosproizvodit') not in STATUSY_MERY:
            raise ValueError('реестр %s: mera_vosproizvodit %r' % (z.get('id'), z.get('mera_vosproizvodit')))
        if z['rezhim'] != 'Q' and not z.get('tovary_vladelca'):
            raise ValueError('реестр %s: нет товаров владельца' % z.get('id'))
    return r


def prochitat_protokoly(koren):
    """-> ({nNN: протокол}, [ошибки])"""
    net, _lishnie, oshibki = SV.zagruzit_protokoly(koren)
    return {pid: p for pid, (_rel, p, _sha) in net.items()}, list(oshibki)


def _pravila(p):
    for e in reversed((p or {}).get('etapy') or []):
        if e.get('etap') == ETAP_PROVERKI:
            return (e.get('izmereniya') or {}).get('pravila') or {}
    return {}


def _mera_v_protokole(pravila, klyuch):
    """-> (pravilo, запись меры или None): мера ищется по ключу во всех правилах (защита соседей лежит под чужим префиксом)"""
    for pr, v in pravila.items():
        for m in v.get('mery') or []:
            if m.get('klyuch') == klyuch:
                return pr, m
    return None, None


# ---------- статус меры/правила/веса на товаре ----------
def status_mery(p, klyuch, pravilo_zhaloby):
    """-> {'status', 'znachenie', 'etap'}; статус OK | FAIL | UNKNOWN | NE_PRIMENIMO | NET_PROTOKOLA"""
    if p is None:
        return {'status': NET_PROTOKOLA, 'znachenie': None, 'etap': None}
    pravila = _pravila(p)
    if not pravila:
        return {'status': UNKNOWN, 'znachenie': None, 'etap': None, 'prichina': 'в протоколе нет итогов этапа proverki'}
    pr, m = _mera_v_protokole(pravila, klyuch)
    if m is not None:
        if pravila.get(pr, {}).get('status') == NE_PRIMENIMO:
            return {'status': NE_PRIMENIMO, 'znachenie': None, 'etap': None}
        return {'status': m.get('status') or UNKNOWN, 'znachenie': m.get('znachenie'), 'etap': m.get('etap')}
    if pravilo_zhaloby not in pravila:
        return {'status': UNKNOWN, 'znachenie': None, 'etap': None, 'prichina': 'правила %s нет в итогах этапа proverki' % pravilo_zhaloby}
    if pravila[pravilo_zhaloby].get('status') == NE_PRIMENIMO:
        return {'status': NE_PRIMENIMO, 'znachenie': None, 'etap': None}
    return {'status': NE_PRIMENIMO, 'znachenie': None, 'etap': None, 'prichina': 'мера не требуется для этого товара (не в списке мер правила)'}


def _svernut(statusy):
    """несколько мер одного товара → один статус: любой FAIL → FAIL; любой UNKNOWN/NET → UNKNOWN; все применимые OK → OK; ничего применимого → NE_PRIMENIMO"""
    ss = [s for s in statusy if s != NE_PRIMENIMO]
    if not ss:
        return NE_PRIMENIMO
    if FAIL in ss:
        return FAIL
    if all(s == OK for s in ss):
        return OK
    return UNKNOWN


def ocenit_tovar(z, p):
    """-> {'status', 'mery': {ключ: {status, znachenie, etap}}} для замечания z на протоколе p"""
    rezhim = z['rezhim']
    if p is None:
        return {'status': NET_PROTOKOLA, 'mery': {}}
    if rezhim == 'ves':
        ves = p.get('ves') or {}
        b, baza = ves.get('bajt'), ves.get('baza_bajt')
        if not all(isinstance(x, int) and not isinstance(x, bool) for x in (b, baza)):
            return {'status': UNKNOWN, 'mery': {'ves': {'status': UNKNOWN, 'znachenie': None, 'etap': 'ves'}}}
        st, _ = VV.proverit_baza(b, baza)
        s = OK if st == VES_OK else (FAIL if st == 'НАРУШЕНИЕ' else UNKNOWN)
        return {'status': s, 'mery': {'ves': {'status': s, 'znachenie': {'bajt': b, 'baza_bajt': baza}, 'etap': 'ves'}}}
    if rezhim == 'pravilo':
        out = {}
        for pr in z['mery']:
            v = _pravila(p).get(pr)
            out[pr] = {'status': (v or {}).get('status') or UNKNOWN, 'znachenie': None, 'etap': ETAP_PROVERKI}
        return {'status': _svernut([v['status'] for v in out.values()]), 'mery': out}
    out = {k: status_mery(p, k, z['pravilo']) for k in z['mery']}
    return {'status': _svernut([v['status'] for v in out.values()]), 'mery': out}


# ---------- замечание ----------
def _q(protokoly, reestr):
    n = sum(1 for p in protokoly.values() if SV.status_tovara(p)[0] in ('PASS_EDITED', 'PASS_KEEP'))
    iz = int(reestr['q']['iz'])
    return n, iz, n >= int(reestr['q']['min'])


def ocenit_zamechanie(z, protokoly, reestr, proshloe=None):
    """-> запись замечания свода. proshloe — запись этого замечания из прошлого свода или None."""
    proshloe = proshloe or {}
    tovary, tip = [], {'primenimo': 0, 'ok': 0, 'fail': 0, 'unknown': 0, 'fail_spisok': [], 'unknown_spisok': []}
    if z['rezhim'] == 'Q':
        n, iz, ok = _q(protokoly, reestr)
        zapis = {'tovar': 'vse', 'status': OK if ok else FAIL, 'mery': {'Q': {'status': OK if ok else FAIL, 'znachenie': {'proshlo': n, 'iz': iz}, 'etap': 'svod'}}}
        tovary.append(zapis)
        svoi_ok = ok
        tip_chisto = True
    else:
        svoi = {}
        for pid in z['tovary_vladelca']:
            o = ocenit_tovar(z, protokoly.get(pid))
            svoi[pid] = o
            tovary.append({'tovar': pid, 'status': o['status'], 'mery': o['mery']})
        # «применимо, но не OK» — не закрыто: мера для товара владельца не применима = привязка сломана, открыто
        svoi_ok = all(t['status'] == OK for t in tovary)
        for pid, p in sorted(protokoly.items()):
            if pid in svoi:
                continue
            s = ocenit_tovar(z, p)['status']
            if s in (NE_PRIMENIMO, NET_PROTOKOLA):
                continue
            tip['primenimo'] += 1
            if s == OK:
                tip['ok'] += 1
            elif s == FAIL:
                tip['fail'] += 1
                tip['fail_spisok'].append(pid)
            else:
                tip['unknown'] += 1
                tip['unknown_spisok'].append(pid)
        tip_chisto = tip['fail'] == 0 and tip['unknown'] == 0
    # мера, не воспроизводящая жалобу целиком (CHASTICHNO, NET_*), закрыть замечание не может: зелёная мера там не доказывает, что владелец перестал видеть дефект
    mera_polna = z['mera_vosproizvodit'] == VOSPROIZVEDENO
    sejchas = svoi_ok and tip_chisto and mera_polna
    prev_st = proshloe.get('status')
    zakryto_kogda = proshloe.get('zakryto_kogda') or None
    vozvratov = int(proshloe.get('vozvratov') or 0)
    if sejchas:
        status = ZAKRYTO
    elif zakryto_kogda:
        status = VERNULOS
        if prev_st == ZAKRYTO:
            vozvratov += 1
    else:
        status = OTKRYTO
    prich = []
    for t in tovary:
        if t['status'] != OK:
            prich.append('%s: %s' % (t['tovar'], t['status']))
    if not mera_polna:
        prich.append('мера воспроизводит жалобу не полностью (%s): зелёная мера замечание не закрывает' % z['mera_vosproizvodit'])
    if tip['fail']:
        prich.append('тот же тип: FAIL у %d (%s)' % (tip['fail'], ', '.join(tip['fail_spisok'][:8])))
    if tip['unknown']:
        prich.append('тот же тип: не измерено у %d' % tip['unknown'])
    zap = {
        'id': z['id'], 'status': status, 'zakryto_kogda': zakryto_kogda, 'vozvratov': vozvratov,
        'tg': z['tg'], 'slova_vladelca': z['slova_vladelca'], 'detal': z['detal'], 'pravilo': z['pravilo'], 'mery': z['mery'], 'mera_vosproizvodit': z['mera_vosproizvodit'],
        'bylo_na_starom': z['bylo_na_starom'], 'tovary': tovary, 'tip': tip,
        'prichina': '; '.join(prich) if status != ZAKRYTO else '',
    }
    # «было» для каждой меры — значение из прошлого свода (если считали), «стало» — из этого
    was = {t['tovar']: t['mery'] for t in (proshloe.get('tovary') or [])}
    for t in tovary:
        for k, m in t['mery'].items():
            prev = (was.get(t['tovar']) or {}).get(k) or {}
            m['bylo'] = {'status': prev.get('status'), 'znachenie': prev.get('stalo', prev.get('znachenie'))} if prev else None
            m['stalo'] = m.pop('znachenie')
    return zap


def sobrat_svod(reestr, protokoly, proshloe=None, kogda=None):
    proshloe = proshloe or {}
    was = {z['id']: z for z in (proshloe.get('zamechaniya') or [])}
    zs = [ocenit_zamechanie(z, protokoly, reestr, was.get(z['id'])) for z in reestr['zamechaniya']]
    # «закрыто когда» проставляется при первом закрытии, и не меняется
    kogda = kogda if kogda is not None else max((str(p.get('t0') or '') for p in protokoly.values()), default='')
    for z in zs:
        if z['status'] == ZAKRYTO and not z['zakryto_kogda']:
            z['zakryto_kogda'] = kogda
    n = len(zs)
    zak = sum(1 for z in zs if z['status'] == ZAKRYTO)
    vern = sum(1 for z in zs if z['status'] == VERNULOS)
    otk = n - zak - vern
    return {
        'versiya': 'zam-svod-1',
        'kogda': kogda,
        'vhody': {'protokolov': len(protokoly), 'reestr': reestr.get('versiya')},
        'svodka': {'iz': n, 'zakryto': zak, 'otkryto': otk, 'vernulos': vern,
                   'stroka': 'ваши замечания: закрыто %d из %d, вернулось %d' % (zak, n, vern)},
        'zamechaniya': zs,
    }


def vernulis(svod):
    return [z['id'] for z in svod['zamechaniya'] if z['status'] == VERNULOS]


def sostoyanie_dopustimo(svod, reestr=None):
    """Проверка закоммиченного свода (CI): все замечания реестра на месте, статусы из списка, закрытое имеет дату, «вернулось» недопустимо.
    -> список проблем (пусто — хорошо)"""
    pr = []
    reestr = reestr or prochitat_reestr()
    ids = [z['id'] for z in reestr['zamechaniya']]
    est = [z.get('id') for z in svod.get('zamechaniya') or []]
    if est != ids:
        pr.append('состав замечаний свода не равен реестру: %s против %s' % (est, ids))
    for z in svod.get('zamechaniya') or []:
        if z.get('status') not in (ZAKRYTO, OTKRYTO, VERNULOS):
            pr.append('%s: статус %r' % (z.get('id'), z.get('status')))
        if z.get('status') == ZAKRYTO and not z.get('zakryto_kogda'):
            pr.append('%s: закрыто без даты закрытия' % z.get('id'))
        if z.get('status') == VERNULOS:
            pr.append('%s: закрытое замечание снова открылось (вернулось)' % z.get('id'))
    s = svod.get('svodka') or {}
    zs = svod.get('zamechaniya') or []
    if s.get('zakryto') != sum(1 for z in zs if z.get('status') == ZAKRYTO) or s.get('vernulos') != sum(1 for z in zs if z.get('status') == VERNULOS):
        pr.append('числа сводки не сходятся с замечаниями')
    return pr


# ---------- «принятое не хуже» ----------
def _plohost(znak, porog, v):
    """насколько значение хуже идеала направления (меньше — лучше)"""
    if znak in ('<=', '<'):
        return float(v)
    if znak in ('>=', '>'):
        return -float(v)
    if znak == '==':
        return abs(float(v) - float(porog))
    if znak == 'diapazon':
        lo, hi = porog
        return max(0.0, float(lo) - float(v), float(v) - float(hi))
    raise ValueError('знак %r' % (znak,))


def _chislo(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and x == x


def reshenie_o_podmene(bylo, stalo, znaki, dopusk_otn=0.0):
    """Модель, принятая владельцем («Было», меры на ней), заменяется только если по КАЖДОЙ мере «Было» новая не хуже.
    bylo, stalo — {ключ меры: число}; znaki — {ключ: [знак, порог]} (реестр `znaki_mer`).
    Нет меры «после», нет направления у меры «Было», нет самого «Было» — подмена запрещена (не доказано, что не хуже: UNKNOWN ≠ OK).
    -> {'podmena': bool, 'prichiny': [...], 'hudshe': [...], 'sravneno': N}"""
    prichiny, hudshe, n = [], [], 0
    if not bylo:
        return {'podmena': False, 'prichiny': ['нет мер «Было» для товара: не доказано, что новая модель не хуже принятой'], 'hudshe': [], 'sravneno': 0}
    for k in sorted(bylo):
        b = bylo[k]
        if not _chislo(b):
            prichiny.append('%s: в «Было» нет числа' % k)
            continue
        zn = znaki.get(k)
        if not zn:
            prichiny.append('%s: нет направления меры (знак) в реестре — не сравнить' % k)
            continue
        s = (stalo or {}).get(k)
        if not _chislo(s):
            prichiny.append('%s: после правки не измерено, а в «Было» %s — не доказано, что не хуже' % (k, _fmt(b)))
            continue
        n += 1
        pb, ps = _plohost(zn[0], zn[1], b), _plohost(zn[0], zn[1], s)
        if ps > pb + EPS + abs(pb) * dopusk_otn:
            hudshe.append('%s: было %s, стало %s (%s %s)' % (k, _fmt(b), _fmt(s), zn[0], zn[1]))
    prichiny = hudshe + prichiny
    return {'podmena': not prichiny, 'prichiny': prichiny, 'hudshe': hudshe, 'sravneno': n}


def _fmt(x):
    return ('%.6g' % x) if _chislo(x) else str(x)


def stalo_iz_protokola(p):
    """{ключ меры: число} по итогам этапа proverki протокола (None — мера не измерена)"""
    out = {}
    for v in _pravila(p).values():
        for m in v.get('mery') or []:
            out[m.get('klyuch')] = m.get('znachenie') if _chislo(m.get('znachenie')) else None
    return out


def reshenie_po_protokolu(bylo_tovara, p, znaki, dopusk_otn=0.0):
    """то же для сборщика страницы: «Было» товара и протокол → решение"""
    return reshenie_o_podmene(bylo_tovara, stalo_iz_protokola(p) if p else {}, znaki, dopusk_otn)


# ---------- CLI ----------
def _zapisat(obj, put):
    t = json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=False) + '\n'
    if put:
        with open(put, 'w', encoding='utf-8', newline='') as f:
            f.write(t)
    return t


def main(argv=None):
    ap = argparse.ArgumentParser(description='Z4273: замечания владельца — регресс-набор и защита «принятое не хуже»')
    sub = ap.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('svod')
    a.add_argument('--protokoly', required=True)
    a.add_argument('--reestr', default=REESTR)
    a.add_argument('--proshloe')
    a.add_argument('--out')
    a.add_argument('--kogda')
    a.add_argument('--proverit', action='store_true', help='код 1, если есть «вернулось»')
    b = sub.add_parser('ne-huzhe')
    b.add_argument('--bylo', required=True)
    b.add_argument('--protokoly', required=True)
    b.add_argument('--reestr', default=REESTR)
    b.add_argument('--out')
    args = ap.parse_args(argv)
    try:
        reestr = prochitat_reestr(args.reestr)
        protokoly, oshibki = prochitat_protokoly(args.protokoly)
        for e in oshibki:
            print('ошибка чтения:', e)
        if args.cmd == 'svod':
            proshloe = None
            if args.proshloe and os.path.isfile(args.proshloe):
                with open(args.proshloe, encoding='utf-8') as f:
                    proshloe = json.load(f)
            svod = sobrat_svod(reestr, protokoly, proshloe, args.kogda)
            _zapisat(svod, args.out)
            print(svod['svodka']['stroka'])
            for z in svod['zamechaniya']:
                print('%s %-8s %s' % (z['id'], z['status'], z['prichina'][:150]))
            return 1 if args.proverit and vernulis(svod) else 0
        with open(args.bylo, encoding='utf-8') as f:
            bylo = json.load(f)
        itog, zapret = {}, 0
        for pid, p in sorted(protokoly.items()):
            r = reshenie_po_protokolu(bylo.get(pid), p, reestr['znaki_mer'])
            itog[pid] = r
            zapret += 0 if r['podmena'] else 1
        _zapisat({'versiya': 'ne-huzhe-1', 'tovarov': len(itog), 'podmena_zapreshchena': zapret, 'tovary': itog}, args.out)
        print('не хуже «Было»: подмена разрешена у %d из %d, запрещена у %d' % (len(itog) - zapret, len(itog), zapret))
        return 0
    except (ValueError, OSError, KeyError) as e:
        print('ОТКАЗ: %s' % e)
        return 2


if __name__ == '__main__':
    sys.exit(main())
