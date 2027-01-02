#!/usr/bin/env python3
"""Z4529 (владелец: готовность = Q полностью годных из 67 по этапам, не «на глаз»): таблица «товар × этапы» и число Q — кодом, из протоколов интегратора.

Откуда что (номеров товаров в коде нет: знаменатель 67 и список 1..67 — это план; всё, чего нет, — «не начат», а не выдуманный OK):
  • этапы — из настройки интегратора `etapy_integratora.json` (`--konfig`, по умолчанию рядом со скриптом): все этапы, кроме «после остановки» (итоговый проверяющий `proverki` — отдельно,
    это сверка, а не этап правки). В настройке сейчас 8 этапов: cvet, zashita, pyatna, tkan, derevo, metall, proverka_dereva, korpus;
  • протоколы — `<папка прогона>/<товар>/itog-protokol.json` (`--prohody`, одна или несколько папок прогонов; одна папка = одна серия). По каждому товару и КАЖДОМУ этапу берётся последняя запись
    этапа среди всех протоколов товара (время запуска `t0` протокола; равные — из более поздней папки в командной строке): прогоны бывают на один этап, тогда остальные этапы берутся из прежних прогонов;
  • статус этапа в таблице: OK · KEEP · FAIL · UNKNOWN · «не начат» (записи нет, либо заглушка / нет исполнителя / не запускался / только в плане) · «неприменимо» (в знаменатель не входит):
    этап помечен неприменимым в самом протоколе (`<этап>.status_koda = neprimenimo` или KEEP с причиной «неприменимо…»), либо у товара есть ПОЛНЫЙ протокол, а
    этапа в нём нет (полный = есть proverki и записи всех этапов «kogda: vsegda»; заглушечный прогон на 2–3 этапа не полный) — интегратор пропускает этапы, не подходящие по паспорту (`primenim`), и записи о них не делает. ОТКАТ считается FAIL (откат не засчитывается как правка);
  • реестр принятых владельцем — `prinyatye_vladelcem.json` (Z4500; `--reestr`; список записей с `tovar` и `sha256` модели): товар принят, если он в реестре. Реестр не читается, битый или
    указан и не найден — отказ (код возврата 2): ворота закрываются, а не открываются. Реестра по умолчанию нет — принятых 0 (с предупреждением);
  • страница `--stranica` (папка показа z167-n60-vse67: `m/<товар>.glb`): у принятого товара на странице должна лежать ИМЕННО принятая модель (sha256 = реестру). Другая модель — «подмена»,
    товар не засчитывается; файла нет — «нет на странице», не засчитывается. Без `--stranica` совпадение не проверяется (в выводе — предупреждение);
  • «полностью годен» = есть хотя бы один применимый этап, все применимые этапы OK или KEEP, и товар принят владельцем (и показана принятая модель, если страница задана).
Q = полностью годные / 67; по этапам — сколько OK, KEEP, FAIL, UNKNOWN, не начато, неприменимо.
Вывод: gotovnost-67.json (для страницы и проверок) и gotovnost-67.md (таблица). Без времени запуска и случайности: один набор входов даёт тот же вывод байт в байт.
Запуск: python3 gotovnost_67.py --prohody <папка> [<папка> …] [--reestr <файл>] [--stranica <папка>] [--konfig <файл>] --out <папка>
Читает только перечисленное, пишет только в --out, ничего не меняет и не публикует; платного 0."""
import argparse
import json
import os
import re
import sys
from collections import OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import svod_67 as S  # noqa: E402

VSEGO = S.VSEGO
KONFIG_PO_UMOLCHANIYU = os.path.join(HERE, 'etapy_integratora.json')
REESTR_PO_UMOLCHANIYU = os.path.join(HERE, '..', 'p67_pokaz', 'prinyatye_vladelcem.json')
ITOG = 'proverki'                                   # итоговый проверяющий: по нему видно, что прогон был полным
NE_NACHAT_STATUSY = {'ZAGLUSHKA': 'этап — заглушка', 'NET_KODA': 'исполнителя этапа нет', 'NE_ZAPUSCHEN': 'этап не запускался (цепочка остановлена раньше)', 'PLAN': 'этап только в плане'}
STATUSY = ('OK', 'KEEP', 'FAIL', 'UNKNOWN', 'NE_NACHAT', 'NEPRIMENIMO')
KRATKO = {'OK': 'OK', 'KEEP': 'KEEP', 'FAIL': 'FAIL', 'UNKNOWN': 'UNK', 'NE_NACHAT': '—', 'NEPRIMENIMO': 'n/a'}
SLOVO = {'OK': 'OK', 'KEEP': 'KEEP', 'FAIL': 'FAIL', 'UNKNOWN': 'UNKNOWN', 'NE_NACHAT': 'не начат', 'NEPRIMENIMO': 'неприменимо'}
SHA_RE = re.compile(r'^[0-9a-f]{64}$')


class Otkaz(Exception):
    pass


def etapy_iz_konfiga(put):
    """→ (имена этапов в порядке настройки без тех, что идут «после остановки»; из них те, что идут при любом паспорте — kogda: vsegda)."""
    try:
        cfg = json.load(open(put, encoding='utf-8'))
        rabochie = [e for e in cfg['etapy'] if not e.get('posle_ostanovki')]
        imena = [e['imya'] for e in rabochie]
        vsegda = [e['imya'] for e in rabochie if e.get('kogda') == 'vsegda']
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Otkaz('настройка этапов %s не читается: %s' % (put, e))
    if not imena:
        raise Otkaz('в настройке этапов %s нет этапов' % put)
    return imena, vsegda


def zagruzit_reestr(put):
    """→ {товар: запись}; любая ошибка — Otkaz (ворота закрыты). Запись: `tovar`, `sha256` (64 знака), остальное — как есть."""
    try:
        spisok = json.load(open(put, encoding='utf-8'))
    except (OSError, ValueError) as e:
        raise Otkaz('реестр принятых %s не читается: %s' % (put, e))
    if not isinstance(spisok, list):
        raise Otkaz('реестр принятых %s: ожидался список записей' % put)
    out = OrderedDict()
    for z in spisok:
        try:
            tov = S.id_tovara(z['tovar'])
            sha = str(z['sha256']).lower()
        except (KeyError, TypeError, ValueError) as e:
            raise Otkaz('реестр принятых %s: плохая запись %r (%s)' % (put, z, e))
        if not SHA_RE.match(sha):
            raise Otkaz('реестр принятых %s: у %s sha256 не из 64 знаков' % (put, tov))
        if tov in out:
            raise Otkaz('реестр принятых %s: товар %s записан дважды' % (put, tov))
        out[tov] = dict(z, tovar=tov, sha256=sha)
    return out


def zagruzit_prohody(papki):
    """→ ({товар: [(t0, номер папки, относительный путь, протокол)]}, ошибки, лишние). Папка прогона без протоколов — не ошибка (предупреждение вызывающему)."""
    po_tovaru, oshibki, lishnie = {}, [], []
    for i, papka in enumerate(papki):
        if not os.path.isdir(papka):
            raise Otkaz('папка прогонов %s не найдена' % papka)
        net, lish, osh = S.zagruzit_protokoly(papka)
        lishnie += ['%s/%s' % (os.path.basename(papka.rstrip('/')), x) for x in lish]
        oshibki += ['%s/%s' % (os.path.basename(papka.rstrip('/')), x) for x in osh]
        for pid, (rel, p, _sha) in net.items():
            po_tovaru.setdefault(pid, []).append((str(p.get('t0') or ''), i, '%s/%s' % (os.path.basename(papka.rstrip('/')), rel), p))
    for pid in po_tovaru:
        po_tovaru[pid].sort(key=lambda x: (x[0], x[1]))          # по возрастанию: последний — самый новый
    return po_tovaru, oshibki, lishnie


def odna_stroka(s, n=160):
    t = ' '.join(str(s or '').split())
    return t if len(t) <= n else t[:n - 1] + '…'


def klass_etapa(e):
    """запись этапа протокола → (статус таблицы, причина)."""
    st = e.get('status')
    prichina = odna_stroka(e.get('prichina'))
    izm = e.get('izmereniya') or {}
    if st == 'OK':
        return 'OK', ''
    if st == 'KEEP':
        if izm.get('%s.status_koda' % e.get('etap')) == 'neprimenimo' or str(e.get('prichina') or '').startswith('неприменимо'):
            return 'NEPRIMENIMO', prichina
        return 'KEEP', prichina
    if st == 'FAIL':
        return 'FAIL', prichina
    if st == 'UNKNOWN':
        return 'UNKNOWN', prichina
    if st == 'OTKAT' or any(p.get('otkat') for p in (e.get('popytki') or []) if isinstance(p, dict)) or 'откат' in str(e.get('prichina') or '').lower():
        return 'FAIL', odna_stroka('откат: %s' % (e.get('prichina') or ''))
    if st in NE_NACHAT_STATUSY:
        return 'NE_NACHAT', NE_NACHAT_STATUSY[st]
    return 'UNKNOWN', odna_stroka('статус этапа «%s»: %s' % (st, e.get('prichina') or ''))


def etapy_tovara(protokoly, imena, vsegda):
    """protokoly — записи товара по возрастанию времени → {этап: dict(status, prichina, istochnik, t0)}."""
    def polon(p):                        # полный = есть итоговая сверка и записи ВСЕХ этапов «всегда»: так устроен интегратор с полной настройкой (заглушечный прогон на 2–3 этапа — не полный)
        imena_p = {e.get('etap') for e in p.get('etapy') or []}
        return ITOG in imena_p and set(vsegda) <= imena_p
    polnyj = next((z for z in reversed(protokoly) if polon(z[3])), None)
    out = OrderedDict()
    for imya in imena:
        nayd = None
        for t0, _i, rel, p in reversed(protokoly):
            for e in p.get('etapy') or []:
                if e.get('etap') == imya:
                    nayd = (t0, rel, e)
                    break
            if nayd:
                break
        if nayd:
            st, pr = klass_etapa(nayd[2])
            out[imya] = dict(status=st, prichina=pr, istochnik=nayd[1], t0=nayd[0])
        elif polnyj:
            out[imya] = dict(status='NEPRIMENIMO', prichina='в полном протоколе этапа нет: по паспорту не нужен', istochnik=polnyj[2], t0=polnyj[0])
        else:
            out[imya] = dict(status='NE_NACHAT', prichina='записи этапа нет ни в одном прогоне', istochnik=None, t0=None)
    return out


def sha_modeli_na_stranice(stranica, tovar):
    put = os.path.join(stranica, 'm', '%s.glb' % tovar)
    return S.sha_faila(put) if os.path.isfile(put) else None


def gotovnost(po_tovaru, imena, reestr, stranica=None, vsegda=()):
    """→ dict итога (без времени запуска)."""
    tovary = OrderedDict()
    for n in range(1, VSEGO + 1):
        tov = 'n%02d' % n
        zapisi = po_tovaru.get(tov) or []
        et = etapy_tovara(zapisi, imena, vsegda)
        primenimo = [k for k, v in et.items() if v['status'] != 'NEPRIMENIMO']
        ne_ok = [k for k in primenimo if et[k]['status'] not in ('OK', 'KEEP')]
        pochemu = []
        if not zapisi:
            pochemu.append('нет протокола')
        if not primenimo:
            pochemu.append('нет применимых этапов')
        for k in (ne_ok if zapisi else []):          # без протокола причина одна — «нет протокола»
            pochemu.append('этап %s: %s%s' % (k, SLOVO[et[k]['status']], (' — ' + et[k]['prichina']) if et[k]['prichina'] else ''))
        prinyat = reestr.get(tov)
        na_stranice = None
        if prinyat is None:
            pochemu.append('не принят владельцем')
        elif stranica is not None:
            sha = sha_modeli_na_stranice(stranica, tov)
            if sha is None:
                na_stranice = 'net'
                pochemu.append('принятой модели нет на странице')
            elif sha != prinyat['sha256']:
                na_stranice = 'podmena'
                pochemu.append('на странице не принятая модель (sha256 другой)')
            else:
                na_stranice = 'sovpadaet'
        tovary[tov] = OrderedDict([
            ('protokolov', len(zapisi)), ('etapy', et), ('primenimo', len(primenimo)),
            ('prinyat_vladelcem', None if prinyat is None else OrderedDict((k, prinyat.get(k)) for k in ('sha256', 'data', 'tg') if k in prinyat)),
            ('na_stranice', na_stranice), ('polnostyu_godyen', not pochemu), ('pochemu_net', pochemu)])
    po_etapam = OrderedDict()
    for imya in imena:
        c = OrderedDict((s, 0) for s in STATUSY)
        for t in tovary.values():
            c[t['etapy'][imya]['status']] += 1
        c['primenimo'] = VSEGO - c['NEPRIMENIMO']
        po_etapam[imya] = c
    q = sum(1 for t in tovary.values() if t['polnostyu_godyen'])
    return OrderedDict([
        ('versiya', 'gotovnost-67-1'), ('vsego', VSEGO), ('etapy', list(imena)), ('Q', q), ('Q_dolya', round(q / VSEGO, 4)),
        ('prinyato_vladelcem', sum(1 for t in tovary.values() if t['prinyat_vladelcem'] is not None)),
        ('s_protokolom', sum(1 for t in tovary.values() if t['protokolov'])),
        ('po_etapam', po_etapam), ('tovary', tovary)])


def tablica_md(g):
    imena = g['etapy']
    s = ['# Готовность: Q = %d из %d (полностью годны)' % (g['Q'], g['vsego']), '',
         'Полностью годен = все применимые этапы OK или KEEP и товар принят владельцем (на странице — именно принятая модель). Принято владельцем: %d, с протоколом: %d.' % (g['prinyato_vladelcem'], g['s_protokolom']), '',
         '## По этапам', '', '| этап | OK | KEEP | FAIL | UNKNOWN | не начат | неприменимо |', '|---|---|---|---|---|---|---|']
    for imya in imena:
        c = g['po_etapam'][imya]
        s.append('| %s | %d | %d | %d | %d | %d | %d |' % (imya, c['OK'], c['KEEP'], c['FAIL'], c['UNKNOWN'], c['NE_NACHAT'], c['NEPRIMENIMO']))
    s += ['', '## По товарам', '', '| товар | %s | принят | годен | что мешает |' % ' | '.join(imena), '|---|%s---|---|---|' % ('---|' * len(imena))]
    for tov, t in g['tovary'].items():
        yach = [KRATKO[t['etapy'][i]['status']] for i in imena]
        mesh = '; '.join(t['pochemu_net'][:2]) + (' (+%d)' % (len(t['pochemu_net']) - 2) if len(t['pochemu_net']) > 2 else '')
        s.append('| %s | %s | %s | %s | %s |' % (tov, ' | '.join(yach), 'да' if t['prinyat_vladelcem'] else 'нет', 'ДА' if t['polnostyu_godyen'] else 'нет', mesh.replace('|', '/')))
    return '\n'.join(s) + '\n'


def main(argv=None):
    ap = argparse.ArgumentParser(description='Z4529: готовность Q/67 кодом')
    ap.add_argument('--prohody', nargs='+', required=True, help='папки прогонов: <папка>/<товар>/itog-protokol.json; порядок — от старых к новым (для равных t0)')
    ap.add_argument('--reestr', help='реестр принятых владельцем (prinyatye_vladelcem.json); нет — принятых 0')
    ap.add_argument('--stranica', help='папка страницы показа (m/<товар>.glb): проверка, что показана принятая модель')
    ap.add_argument('--konfig', default=KONFIG_PO_UMOLCHANIYU, help='etapy_integratora.json')
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    preduprezhdeniya = []
    try:
        imena, vsegda = etapy_iz_konfiga(a.konfig)
        if a.reestr:
            reestr = zagruzit_reestr(a.reestr)
        elif os.path.exists(REESTR_PO_UMOLCHANIYU):
            reestr = zagruzit_reestr(REESTR_PO_UMOLCHANIYU)
        else:
            reestr = OrderedDict()
            preduprezhdeniya.append('реестра принятых владельцем нет — принятых 0')
        if a.stranica is not None and not os.path.isdir(a.stranica):
            raise Otkaz('папка страницы %s не найдена' % a.stranica)
        po_tovaru, oshibki, lishnie = zagruzit_prohody(a.prohody)
    except Otkaz as e:
        print('ОТКАЗ: %s' % e, file=sys.stderr)
        return 2
    if a.stranica is None:
        preduprezhdeniya.append('страница не задана — совпадение принятой модели со страницей не проверено')
    if not po_tovaru:
        preduprezhdeniya.append('протоколов нет ни в одной папке прогонов')
    g = gotovnost(po_tovaru, imena, reestr, a.stranica, vsegda)
    g['oshibki_protokolov'] = oshibki
    g['lishnie_protokoly'] = lishnie
    g['preduprezhdeniya'] = preduprezhdeniya
    g['reestr_lishnie'] = sorted(t for t in reestr if not 1 <= int(t[1:]) <= VSEGO)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, 'gotovnost-67.json'), 'w', encoding='utf-8') as f:
        json.dump(g, f, ensure_ascii=False, indent=1)
        f.write('\n')
    with open(os.path.join(a.out, 'gotovnost-67.md'), 'w', encoding='utf-8') as f:
        f.write(tablica_md(g))
    print('Q = %d из %d (принято владельцем %d, с протоколом %d)' % (g['Q'], g['vsego'], g['prinyato_vladelcem'], g['s_protokolom']))
    for imya in imena:
        c = g['po_etapam'][imya]
        print('  %-16s OK %2d · KEEP %2d · FAIL %2d · UNKNOWN %2d · не начат %2d · неприменимо %2d' % (imya, c['OK'], c['KEEP'], c['FAIL'], c['UNKNOWN'], c['NE_NACHAT'], c['NEPRIMENIMO']))
    for p in preduprezhdeniya + oshibki:
        print('  ! %s' % p)
    return 0


if __name__ == '__main__':
    sys.exit(main())
