"""Z3401 (Z-A01, c4): ВОРОТА ВЕСА ПО БАЗЕ — копия -v2 прежнего vorota_vesa_stranica.py (Z2303). Слово владельца TG 1551 + Астра §1.1/R23:
суммарно ≤ +5 % к НЕИЗМЕНЯЕМОЙ базе (версии «до сегодняшних замен») и ≤ 5 МБ — а НЕ к предыдущей промежуточной замене (так накопительный рост n45 +4,66 % → +6,79 % проходил).
Проверяет ВСЕ карточки страницы (а не только пары data-nw/data-prev): у каждой берёт отображаемый файл (data-src) и сравнивает с базой из manifest-67-baza.tsv.
Пороги берёт ТОЛЬКО из vorota_vesa.py (единый источник; здесь своих чисел нет). Номеров товаров в коде нет; n45 — только в тесте.

Запуск:  python3 vorota_vesa_stranica_v2.py manifest-67-baza.tsv [адрес-страницы | --papka <папка со страницей, где m/*.glb>]  > vorota-vesa-baza.tsv ; код 1, если есть нарушение/нет базы.
Из кода: proverit_baza(novyj_bajt, baza_bajt) -> (статус, причина); статус ОК | НАРУШЕНИЕ | НЕТ_БАЗЫ. Платного 0; сеть — только HEAD (длина файла), модели не читает."""
import csv
import os
import re
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vorota_vesa as V  # noqa: E402

UA = {'User-Agent': 'c4-z3401'}
URL = 'https://remont-lab.online/test/z167-n60-vse67/'


def proverit_baza(novyj, baza):
    """novyj, baza — размеры в байтах (None/0 — нет). -> (статус, причина). Те же формулы, что vorota_vesa.proverit, но база — неизменяемая."""
    if not novyj:
        return 'НЕТ_БАЗЫ', 'нет размера отображаемого файла'
    if novyj > V.MAKS_BAYT:
        return 'НАРУШЕНИЕ', 'файл %d Б больше %d Б (5 МБ)' % (novyj, V.MAKS_BAYT)
    if not baza:
        return 'НЕТ_БАЗЫ', 'в манифесте нет базы веса — сравнить не с чем (UNKNOWN, автоматическая замена заблокирована)'
    if novyj * 100 > baza * (100 + V.MAKS_PRIROST_PROC):
        return 'НАРУШЕНИЕ', 'тяжелее базы на %s %% (%d Б против базы %d Б), допустимо не больше +%d %% (максимум %d Б)' % (
            ('%.2f' % ((novyj - baza) * 100 / baza)).replace('.', ','), novyj, baza, V.MAKS_PRIROST_PROC, baza * (100 + V.MAKS_PRIROST_PROC) // 100)
    return 'ОК', 'ОК: %d Б против базы %d Б, разница %s %%' % (novyj, baza, ('%+.2f' % ((novyj - baza) * 100 / baza)).replace('.', ','))


def prochitat_manifest(put):
    """-> {n(int): {'baza_bajt': int|None, 'cel': 'm/nNN.glb'|None, 'strok': dict}}"""
    res = {}
    with open(put, encoding='utf-8', newline='') as f:
        for row in csv.DictReader(f, delimiter='\t'):
            n = int(re.sub(r'\D', '', row['n']))
            bb = row.get('baza_bajt', '').strip()
            res[n] = {'baza_bajt': int(bb) if bb.isdigit() else None, 'strok': row}
    return res


def kartochki(html):
    """-> {n: 'm/…glb' отображаемый файл (data-src без ?v=)}. Берёт каждую карточку страницы, не только пары."""
    res = {}
    for num, tel in re.findall(r'<section class="pair" id="[pb](\d+)"(.*?)</section>', html, re.S):    # p<N> — обычная карточка, b<N> — карточка с разрывом (исходная модель)
        m = re.search(r'data-src="([^"?]+)', tel)
        if m:
            res[int(num)] = m.group(1)
    return res


def dlina(url_ili_put):
    if os.path.isfile(url_ili_put):
        return os.path.getsize(url_ili_put)
    r = urllib.request.urlopen(urllib.request.Request(url_ili_put, headers=UA, method='HEAD'), timeout=30)
    return int(r.headers.get('Content-Length') or 0) or None


def prognat(manifest, html, kuda):
    """kuda — адрес страницы (с «/» в конце) или папка. -> список строк (n, файл, байт, база, статус, причина); ИТОГ проверено N из len(manifest)."""
    kart = kartochki(html)
    out = []
    for n in sorted(manifest):
        f = kart.get(n)
        if not f:
            out.append((n, '', None, manifest[n]['baza_bajt'], 'НЕТ_КАРТОЧКИ', 'на странице нет отображаемого файла этой модели (проверить секцию вне pair)'))
            continue
        try:
            b = dlina(kuda + f)
        except Exception as e:  # noqa: BLE001
            out.append((n, f, None, manifest[n]['baza_bajt'], 'НЕТ_БАЗЫ', 'не получила размер: %s' % str(e)[:60]))
            continue
        st, why = proverit_baza(b, manifest[n]['baza_bajt'])
        out.append((n, f, b, manifest[n]['baza_bajt'], st, why))
    return out


def main(argv):
    if len(argv) < 2:
        print('python3 vorota_vesa_stranica_v2.py manifest-67-baza.tsv [адрес | --papka <папка>]')
        return 2
    man = prochitat_manifest(argv[1])
    if len(argv) >= 4 and argv[2] == '--papka':
        kuda = argv[3].rstrip('/') + '/'
        html = open(kuda + 'index.html', encoding='utf-8').read()
    else:
        kuda = argv[2] if len(argv) > 2 else URL
        html = urllib.request.urlopen(urllib.request.Request(kuda, headers=UA), timeout=30).read().decode('utf-8', 'replace')
    rows = prognat(man, html, kuda)
    print('n\tфайл\tбайт\tбаза_байт\tстатус\tпричина')
    for r in rows:
        print('\t'.join('' if x is None else str(x) for x in r))
    ok = sum(1 for r in rows if r[4] == 'ОК')
    bad = [r for r in rows if r[4] != 'ОК']
    print('# проверено %d из %d записей манифеста: ОК %d, не ОК %d' % (len(rows), len(man), ok, len(bad)))
    return 0 if not bad else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
