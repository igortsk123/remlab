#!/usr/bin/env python3
"""Z3199: паспорта деталей на все 67 -> <папка>/<nNN>.parts.json + свод svod.tsv. Только чтение входов.
Запуск (pakardev, пути данных — константы ниже): nice -n 19 timeout 120 python3 -I tools/assets/pasporta_67.py <корень копии с pasport_detalej.py> <путь material_karty.py> <папка вывода> <коммит material_karty (p20)>
Снимок паспортов кладут НОВОЙ папкой pasporta-<короткий SHA кода>/ (старые не перезаписывают). Вход зеркал — pasporta_67_zerkala.json рядом."""
import csv
import hashlib
import json
import os
import sys

WT, MK, OUT, KOD_P20 = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
sys.path.insert(0, os.path.join(WT, 'tools', 'assets'))
sys.path.insert(0, os.path.dirname(MK))
import material_karty as MKR  # noqa: E402
import pasport_detalej as PD  # noqa: E402

ARH = '/mnt/hdd/remlab-logs-arhiv/T-20261227-noch67'
N41 = os.path.expanduser('~/igor/remlab/z163-tmp/n41')
PACK = os.path.expanduser('~/remlab-logs/T-20261228-material-foto/a7-n60/out-cvet4')
BYLO = os.path.expanduser('~/remlab-logs/T-20261228-material-foto/n60/bylo-67')
BAZA = {}      # n -> (источник, путь): вход конвейера = последняя допустимая версия (manifest-67-baza.tsv, столбец 14; Z3401, слово v2); Было — только для сверки дефектов
for r_ in csv.reader(open(N41 + '/p67/manifest-67-baza.tsv', encoding='utf-8'), delimiter='\t'):
    if r_[0].isdigit():
        BAZA[int(r_[0])] = (r_[13].split(':', 1)[0], r_[13].rsplit(':', 1)[1])


def granej_glb(path):
    import struct
    with open(path, 'rb') as f:
        f.read(12)
        ln, _tp = struct.unpack('<II', f.read(8))
        j = json.loads(f.read(ln).decode('utf-8'))
    acc, t = j.get('accessors', []), 0
    for m in j.get('meshes', []):
        for pm in m.get('primitives', []):
            t += acc[pm['indices'] if 'indices' in pm else pm['attributes']['POSITION']]['count'] // 3
    return t

man = json.load(open(ARH + '/manifest-67.json', encoding='utf-8'))
kar = json.load(open(ARH + '/materialy/kartochki-67.json', encoding='utf-8'))
f5 = {}
for r in csv.DictReader(open(N41 + '/p67/f5-vybor.tsv', encoding='utf-8'), delimiter='\t'):
    f5.setdefault(r['id'], {})[r['chast']] = r['tip_klass']


def sha(p):
    if not os.path.exists(p):
        return None
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


pr = PD.zagruzit_pravila()
KOD_SHA = hashlib.sha256(open(MK, 'rb').read()).hexdigest()
ZV = {k: v for k, v in json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pasporta_67_zerkala.json'), encoding='utf-8')).items() if k != '_'}
svod = []
bad = 0
for m in man:
    nn = 'n%d' % m['n']
    k = dict(kar.get(m['polnyj_id']) or {})
    k.setdefault('name', m['nazvanie'])
    if not k.get('name'):
        k['name'] = m['nazvanie']
    pk = PACK + '/pack-%s/detali.json' % nn
    pkj = json.load(open(pk, encoding='utf-8')) if os.path.exists(pk) else {}
    detali = pkj.get('detali', [])
    istochnik, vhod = BAZA[m['n']]
    pg = sum(x['granej'] for x in pkj.get('meshes', [])) if pkj.get('meshes') else None
    p = PD.sobrat(k, detali, razobrat=MKR.razobrat, klass_paka_po_detali=f5.get(nn, {}),
                  hesh={'product_id': nn, 'input_sha256': sha(vhod), 'pack_sha256': sha(pk), 'input_source': istochnik, 'input_path': vhod, 'input_granej': granej_glb(vhod), 'pack_granej': pg,
                        'istochnik_koda': {'material_karty_commit': KOD_P20, 'material_karty_sha256': KOD_SHA}}, pravila=pr)
    zv = ZV.get(nn)
    if zv:
        p, otk = PD.dobavit_zerkala(p, zv['chasti'], pr, podtverzhdeno_chelovekom=zv.get('podtverzhdeno') or False)
        for o_ in otk:
            print(nn, 'ЗЕРКАЛО ОТКАЗ:', o_, file=sys.stderr)
    er = PD.proverit(p, pr)
    if er:
        bad += 1
        print(nn, 'ОШИБКИ:', er[:3], file=sys.stderr)
    PD.zapisat(p, OUT)
    mats = {}
    for x in p['parts']:
        mats[x['material']] = mats.get(x['material'], 0) + 1
    svod.append((nn, m['nazvanie'][:60], len(p['parts']), sum(1 for x in p['parts'] if x['status'] == 'unknown'),
                 ' '.join('%s×%d' % (a, b) for a, b in sorted(mats.items())), 'нет карточки' if not kar.get(m['polnyj_id']) else '', 'material_karty %s' % KOD_P20))
with open(OUT + '/svod.tsv', 'w', encoding='utf-8') as f:
    f.write('товар\tназвание\tдеталей\tне определено\tматериалы\tпримечание\tistochnik_koda\n')
    for r in svod:
        f.write('\t'.join(str(x) for x in r) + '\n')
tot = sum(r[2] for r in svod)
unk = sum(r[3] for r in svod)
print('товаров %d, деталей %d, материал не определён у %d (%.0f %%), паспортов с ошибками схемы %d' % (len(svod), tot, unk, 100.0 * unk / max(tot, 1), bad))
