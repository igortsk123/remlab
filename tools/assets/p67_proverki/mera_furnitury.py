#!/usr/bin/env python3
"""mera_furnitury.py — Z4310 (этап 5 «Корпус», план Астры №11 «сохранена фурнитура»): мера «фурнитура осталась как была».

Что меряет. Детали-фурнитура по ПАСПОРТУ деталей (роли из правил `data/flat3d/pasport-detalej-rules.json`: семейства `furnitura` — ручки, петли, замки — и `opora` —
ножки, стойки; список ролей берётся оттуда, здесь не дублируется) после ВСЕХ этапов:
  1. цвет: ΔE00 «Стало против Было» по текселям детали (маска — из пака по `pack_ids` паспорта) — медиана ≤ DE_MAX (1,0) И p95 ≤ P95_K × DE_MAX (3,0: перекраска части детали); максимум выводится;
     тексели, общие с НЕ-фурнитурой (которую этапы менять вправе), в зону не входят (число — `stik_tekselej`); общих > OBSHCHIJ_MAX — деталь «общий UV», UNKNOWN;
     мало своих текселей (< MIN_TEKSELEJ) или нет маски — UNKNOWN, не «чисто»;
     контроль (необязательно): «Было» против пересжатого «Было» — шум кодека; если медиана вне допуска, а шум сам вне допуска — UNKNOWN (кодек не даёт судить), не FAIL;
  2. геометрия: отпечаток вершин, индексов и преобразований узлов всей модели до/после (`forma_glb`, по самим GLB, без внешних модулей: любое движение — FAIL; сжатый meshopt
     с разными байтами или нечитаемое — UNKNOWN); у модели одна форма на все детали, ручки и ножки отдельно не режутся;
  3. фурнитуры нет в паспорте — ищем по GLB: мелкие металлические меши (metallicFactor ≥ METALL_MIN, диагональ габарита ≤ MALYJ_GABARIT от модели, мешей в модели ≥ 2);
     найденное — UNKNOWN с причиной (маски паспорта нет — цвет по нему не измерить; человек решает, фурнитура ли это); ничего нет нигде — итог `N/A` «фурнитуры нет».
Итог модели: FAIL (есть FAIL-деталь или форма изменилась) › UNKNOWN (есть неоценённое или форма не сверена) › OK; `N/A` — фурнитуры нет ни в паспорте, ни в GLB.
Пороги рабочие, старт (в правилах проекта их нет; под результат не менять): DE_MAX — из задачи плана; остальные — защита от шума малых деталей.
Ввод-вывод GLB (`proverit_paru`, CLI) — как у защиты соседей (`p67_zashchita/zashchita_sosedej.py`: картинка и маски через внешний tkan_ne_na_metall, cpu1); сама мера (`izmerit`, `itog`, `furnitura_po_glb`) — чистые функции на массивах и словарях.
Номеров товаров в коде нет (только в тестах). Живые файлы не трогает: читает Было/Стало и паспорт, пишет только в --out."""
import hashlib
import json
import os
import struct
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.abspath(os.path.join(HERE, '..'))
sys.path.insert(0, ASSETS)
sys.path.insert(0, os.path.join(ASSETS, 'p67_zashchita'))
import n60_lab_dovodka as L  # noqa: E402  (rgb2lab, de00_arr — одна формула ΔE00 на весь проект)
import pasport_detalej as P  # noqa: E402  (правила ролей)

VERS = hashlib.sha256(open(os.path.abspath(__file__), 'rb').read()).hexdigest()[:16]

DE_MAX = 1.0              # медиана ΔE00 «Стало к Было» по детали, не выше (план Астры №11)
P95_K = 3.0               # p95 ΔE00 ≤ P95_K × DE_MAX: перекрашенная часть детали (медиана её не видит) не проходит
MIN_TEKSELEJ = 20         # меньше своих текселей — деталь «мало», UNKNOWN
OBSHCHIJ_MAX = 0.5        # доля текселей детали, общих с не-фурнитурой; выше — «общий UV», UNKNOWN
METALL_MIN = 0.5          # metallicFactor меша, с которого он считается металлическим (поиск по GLB)
MALYJ_GABARIT = 0.25      # диагональ меша / диагональ модели: мельче — «мелкий»
SEMEJSTVA = ('furnitura', 'opora')


def roli_furnitury(pravila=None):
    """роли деталей пака, чьё семейство — фурнитура/опора: {роль: семейство}; из правил паспорта, не из кода"""
    pr = pravila or P.zagruzit_pravila()
    return {r: s for r, s in pr['roli_semejstva'].items() if s in SEMEJSTVA and r != '_'}


def detali_furnitury(pasport, pravila=None):
    """детали паспорта с ролью фурнитуры или опоры, в порядке паспорта"""
    roli = roli_furnitury(pravila)
    return [d for d in pasport.get('parts', []) if d.get('role') in roli]


def _lab(rgb):
    return L.rgb2lab(np.asarray(rgb, np.float64))


def _zona(d, masks, drugie):
    """(своя маска, зона измерения, число общих текселей): маска — объединение масок по pack_ids детали; drugie — маски всех деталей, которые этапы менять вправе"""
    kl = [k for k in (d.get('pack_ids') or []) if k in masks]
    if not kl:
        return None, None, 0
    m = np.zeros(masks[kl[0]].shape, bool)
    for k in kl:
        m |= masks[k]
    chuzhie = np.zeros(m.shape, bool)
    for k in drugie:
        chuzhie |= masks[k]
    return m, m & ~chuzhie, int((m & chuzhie).sum())


def v_dopuske(st, de_max=DE_MAX, p95_k=None):
    """медиана ≤ допуска (цвет в целом как был) И p95 ≤ p95_k × допуска (часть детали не перекрашена: медиана такого не видит)"""
    return st['med'] <= de_max and st['p95'] <= (P95_K if p95_k is None else p95_k) * de_max


def _stat(de):
    return dict(med=float(np.median(de)), p95=float(np.percentile(de, 95)), max=float(de.max()))


def izmerit(pasport, masks, bylo, stalo, kontrol=None, de_max=DE_MAX, min_t=MIN_TEKSELEJ, pravila=None):
    """→ строки по деталям-фурнитуре паспорта. bylo/stalo/kontrol — RGB uint8 (H,W,3) одной формы; masks — {id детали пака: bool (H,W)}.
    status строки: OK | FAIL | UNKNOWN; prichina — человеческим языком, если не OK."""
    roli = roli_furnitury(pravila)
    sobstv = {k for d in detali_furnitury(pasport, pravila) for k in (d.get('pack_ids') or [])}
    # «чужие» — маски всех остальных деталей, в т. ч. остатка ('') и деталей модели, которых нет в паспорте
    drugie = [k for k in masks if k not in sobstv]
    rows = []
    for d in detali_furnitury(pasport, pravila):
        row = dict(part_id=d.get('part_id'), role=d.get('role'), semejstvo=roli[d['role']], material=d.get('material'), istochnik='pasport')
        m, zona, stik = _zona(d, masks, drugie)
        if m is None:
            rows.append(dict(row, status='UNKNOWN', tekselej=0, stik_tekselej=0, prichina='нет маски детали (pack_ids %s) — цвет измерить нельзя' % (d.get('pack_ids') or [])))
            continue
        n = int(zona.sum())
        row.update(tekselej=n, stik_tekselej=stik)
        if n < min_t:
            rows.append(dict(row, status='UNKNOWN', prichina='мало своих текселей (%d из %d нужных, общих с другими деталями %d)' % (n, min_t, stik)))
            continue
        if stik > OBSHCHIJ_MAX * (stik + n):
            rows.append(dict(row, status='UNKNOWN', prichina='общий UV с деталями, которые этапы менять вправе (своих текселей %d, общих %d)' % (n, stik)))
            continue
        de = L.de00_arr(_lab(bylo[zona]), _lab(stalo[zona]))
        row['de00'] = _stat(de)
        if kontrol is not None:
            row['kontrol_de00'] = _stat(L.de00_arr(_lab(bylo[zona]), _lab(kontrol[zona])))
        if v_dopuske(row['de00'], de_max):
            rows.append(dict(row, status='OK', prichina=None))
        elif kontrol is not None and not v_dopuske(row['kontrol_de00'], de_max):
            rows.append(dict(row, status='UNKNOWN', prichina='ΔE00 медиана %.2f, p95 %.2f выше допуска, но шум пересжатия «Было» сам выше допуска (медиана %.2f, p95 %.2f) — кодек не даёт судить'
                             % (row['de00']['med'], row['de00']['p95'], row['kontrol_de00']['med'], row['kontrol_de00']['p95'])))
        else:
            rows.append(dict(row, status='FAIL', prichina='цвет фурнитуры изменён: ΔE00 к Было медиана %.2f (допуск %.1f), p95 %.2f (допуск %.1f)'
                             % (row['de00']['med'], de_max, row['de00']['p95'], P95_K * de_max)))
    return rows


# ───────────────────────── поиск фурнитуры по GLB ─────────────────────────

def _glb_chunks(data):
    """(json, бинарный блок или b'')"""
    if len(data) < 20 or data[:4] != b'glTF':
        raise ValueError('не GLB')
    dlina, tip = struct.unpack('<II', data[12:20])
    if tip != 0x4E4F534A:
        raise ValueError('первый блок не JSON')
    g = json.loads(data[20:20 + dlina].decode('utf-8'))
    pos, bin_ = 20 + dlina, b''
    if len(data) >= pos + 8:
        d2, t2 = struct.unpack('<II', data[pos:pos + 8])
        if t2 == 0x004E4942:
            bin_ = data[pos + 8:pos + 8 + d2]
    return g, bin_


def _glb_json(data):
    return _glb_chunks(data)[0]


# ───────────────────────── геометрия ─────────────────────────

RAZMER = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
CHISLO = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT2': 4, 'MAT3': 9, 'MAT4': 16}


def _dostup(g, bin_, i):
    """(sha256 элементов аксессора, сжат: bool); бросает ValueError, если прочесть нельзя (разреженный, вне буфера)"""
    ac = g['accessors'][i]
    if ac.get('sparse') or ac.get('bufferView') is None:
        raise ValueError('аксессор %d разреженный или без bufferView' % i)
    bv = g['bufferViews'][ac['bufferView']]
    sz = RAZMER[ac['componentType']] * CHISLO[ac['type']]
    hh = hashlib.sha256()
    hh.update(('%s|%s|%s|%s' % (ac['componentType'], ac['type'], ac['count'], bool(ac.get('normalized')))).encode())
    mp = (bv.get('extensions') or {}).get('EXT_meshopt_compression')
    if mp:                                                                    # сжатый буфер читать нечем: сравниваем его байты как есть
        hh.update(bin_[mp.get('byteOffset', 0):mp.get('byteOffset', 0) + mp['byteLength']])
        return hh.hexdigest(), True
    start = bv.get('byteOffset', 0) + ac.get('byteOffset', 0)
    shag = bv.get('byteStride') or sz
    if start + shag * (ac['count'] - 1) + sz > len(bin_) or ac['count'] < 1:
        raise ValueError('аксессор %d выходит за границы бинарного блока' % i)
    for k in range(ac['count']):
        hh.update(bin_[start + k * shag:start + k * shag + sz])
    return hh.hexdigest(), False


def geometriya(data):
    """→ (отпечаток геометрии, сжата: bool). Отпечаток: хеши POSITION и индексов каждого примитива (порядок примитивов не важен) + преобразования узлов (вершины в мире)"""
    g, bin_ = _glb_chunks(data)
    prim, szhato = [], False
    for me in g.get('meshes') or []:
        for p in me.get('primitives') or []:
            h1, c1 = _dostup(g, bin_, p['attributes']['POSITION'])
            h2, c2 = (_dostup(g, bin_, p['indices']) if p.get('indices') is not None else ('-', False))
            prim.append('%s:%s' % (h1, h2))
            szhato = szhato or c1 or c2
    uzly = [json.dumps({k: u.get(k) for k in ('mesh', 'translation', 'rotation', 'scale', 'matrix', 'children')}, sort_keys=True) for u in g.get('nodes') or []]
    return hashlib.sha256(json.dumps([sorted(prim), uzly], sort_keys=True).encode()).hexdigest(), szhato


def forma_glb(bylo, stalo):
    """форма до/после по самим GLB (байты): ok | FAIL (вершины, индексы или преобразования узлов изменились) | UNKNOWN (нечитаемо или сжато и различается)"""
    try:
        h0, c0 = geometriya(bylo)
        h1, c1 = geometriya(stalo)
    except (ValueError, KeyError, IndexError, TypeError, struct.error) as e:
        return dict(status='UNKNOWN', prichina='геометрию прочесть не удалось: %s: %s' % (type(e).__name__, str(e)[:120]))
    if h0 == h1:
        return dict(status='ok', prichina='')
    if c0 or c1:
        return dict(status='UNKNOWN', prichina='геометрия сжата (meshopt) и байты различаются — изменение геометрии или только другое сжатие, не отличить')
    return dict(status='FAIL', prichina='вершины, индексы или преобразования узлов изменились (отпечаток Было %s… ≠ Стало %s…)' % (h0[:12], h1[:12]))


def _uzel_mash(u):
    """(масштаб по осям, сдвиг) узла; вращение не учитываем (на диагональ габарита почти не влияет)"""
    if u.get('matrix'):
        m = np.array(u['matrix'], float).reshape(4, 4).T        # glTF — по столбцам
        return np.linalg.norm(m[:3, :3], axis=0), m[:3, 3]
    return np.array(u.get('scale') or [1, 1, 1], float), np.array(u.get('translation') or [0, 0, 0], float)


def _ekzemplyary(g):
    """[(имя меша, материал, мировой bbox min, max)] по узлам сцены; меш без узла (редко) — один экземпляр без преобразования"""
    out = []
    uzly = g.get('nodes') or []
    ispolz = set()
    for u in uzly:
        if u.get('mesh') is None:
            continue
        ispolz.add(u['mesh'])
        sc, tr = _uzel_mash(u)
        for nm, mat, lo, hi in _korobki_mesha(g, u['mesh']):
            a, b = lo * sc + tr, hi * sc + tr
            out.append((u.get('name') or nm, mat, np.minimum(a, b), np.maximum(a, b)))
    for i in range(len(g.get('meshes') or [])):
        if i not in ispolz:
            for nm, mat, lo, hi in _korobki_mesha(g, i):
                out.append((nm, mat, lo, hi))
    return out


def _korobki_mesha(g, i):
    me = g['meshes'][i]
    res = []
    for pr in me.get('primitives') or []:
        ac = (g.get('accessors') or [])[pr['attributes']['POSITION']]
        if 'min' in ac and 'max' in ac:
            res.append((me.get('name') or 'mesh%d' % i, pr.get('material'), np.array(ac['min'], float), np.array(ac['max'], float)))
    return res


def furnitura_po_glb(data, metall_min=METALL_MIN, malyj=MALYJ_GABARIT):
    """→ (кандидаты, сведения). Кандидат — мелкий металлический меш модели: dict(imya, metallicFactor, zadan, dolya_gabarita). Мешей меньше двух — искать нечего (вся модель — один меш)."""
    g = _glb_json(data)
    ekz = _ekzemplyary(g)
    if len(ekz) < 2:
        return [], dict(meshej=len(ekz), prichina='в модели меньше двух мешей — мелкие детали отдельно не выделены')
    lo = np.min([e[2] for e in ekz], axis=0)
    hi = np.max([e[3] for e in ekz], axis=0)
    diag = float(np.linalg.norm(hi - lo))
    if diag <= 0:
        return [], dict(meshej=len(ekz), prichina='габарит модели нулевой')
    mats = g.get('materials') or []
    kand = []
    for nm, mat, a, b in ekz:
        pbr = (mats[mat].get('pbrMetallicRoughness') or {}) if mat is not None and mat < len(mats) else {}
        mf = float(pbr.get('metallicFactor', 1.0))
        dolya = float(np.linalg.norm(b - a)) / diag
        if mf >= metall_min and dolya <= malyj:
            kand.append(dict(imya=nm, metallicFactor=mf, zadan='metallicFactor' in pbr, dolya_gabarita=round(dolya, 3)))
    return kand, dict(meshej=len(ekz), diag=diag)


def stroki_po_glb(kand):
    return [dict(part_id=None, role=None, semejstvo=None, material=None, istochnik='glb', imya=k['imya'], status='UNKNOWN', tekselej=None, stik_tekselej=None,
                 prichina='фурнитура найдена по GLB (мелкий металлический меш «%s», metallicFactor %.2f%s, %.0f %% габарита модели), в паспорте такой детали нет — маски нет, цвет по ней не измерить; фурнитура ли это, решает человек'
                 % (k['imya'], k['metallicFactor'], '' if k['zadan'] else ', не задан — по умолчанию glTF', 100 * k['dolya_gabarita'])) for k in kand]


# ───────────────────────── итог ─────────────────────────

def itog(rows, forma=None):
    """forma — dict(status: ok|FAIL|UNKNOWN, prichina) или None (не сверялась). → (OK|FAIL|UNKNOWN|N/A, причины[])"""
    if not rows:
        return 'N/A', ['фурнитуры нет: в паспорте деталей с ролью ручка/петля/замок/ножка нет, мелких металлических мешей в GLB тоже']
    pr = []
    fail = [r for r in rows if r['status'] == 'FAIL']
    ne = [r for r in rows if r['status'] == 'UNKNOWN']
    for r in fail + ne:
        pr.append('%s: %s' % (r.get('part_id') or r.get('imya') or 'деталь', r['prichina']))
    if forma is None:
        pr.append('геометрия не сверена (нет данных о форме)')
    elif forma['status'] == 'FAIL':
        pr.append('геометрия изменилась: %s' % forma['prichina'])
    elif forma['status'] == 'UNKNOWN':
        pr.append('геометрия не сверена: %s' % forma['prichina'])
    if fail or (forma and forma['status'] == 'FAIL'):
        return 'FAIL', pr
    if ne or forma is None or forma['status'] != 'ok':
        return 'UNKNOWN', pr
    return 'OK', pr


def proverit(pasport, masks, bylo, stalo, forma, glb_stalo=None, kontrol=None, de_max=DE_MAX):
    """вся мера на готовых данных: детали паспорта → при их отсутствии поиск по GLB → итог. → dict(status, prichiny, rows, forma, izmereniya)"""
    rows = izmerit(pasport, masks, bylo, stalo, kontrol=kontrol, de_max=de_max)
    sved = {}
    if not rows and glb_stalo is not None:
        kand, sved = furnitura_po_glb(glb_stalo)
        rows = stroki_po_glb(kand)
    st, pr = itog(rows, forma)
    return dict(status=st, prichiny=pr, rows=rows, forma=forma, izmereniya=dict(de_max=de_max, vers_koda=VERS, glb=sved))


# ───────────────────────── ввод-вывод (cpu1) ─────────────────────────

def proverit_paru(W, nid, bylo_put, stalo_put, pasport_put, kontrol=True):
    """одна пара GLB (Было → Стало) по паспорту; маски и картинки — как в защите соседей (внешние модули, cpu1)"""
    import zashchita_sosedej as Z
    T = Z._tkan()
    pas = json.load(open(pasport_put, encoding='utf-8'))
    try:
        a0, a1 = Z.atlas_glb(T, bylo_put), Z.atlas_glb(T, stalo_put)
    except (KeyError, IndexError, ValueError) as e:                           # в GLB нет цветовой картинки или она не читается
        return dict(status='UNKNOWN', prichiny=['цветовую картинку из GLB прочесть не удалось (%s: %s) — цвет фурнитуры не измерен' % (type(e).__name__, e)], rows=[], izmereniya={})
    if a0.shape != a1.shape:
        return dict(status='UNKNOWN', prichiny=['размер картинки разный %s и %s' % (a0.shape, a1.shape)], rows=[], izmereniya={})
    g, det, zam = T.geometriya_i_detali(W, nid)
    if g is None:
        return dict(status='UNKNOWN', prichiny=['нет масок деталей: %s' % zam], rows=[], izmereniya={})
    UV, F = g
    h, w = a0.shape[:2]
    masks, _ = T.maski_detalej(UV[F] * np.array([w, h]), det, (h, w))
    kon = None
    if kontrol:
        try:
            kon, _q = T.kontrol_shuma(bylo_put, os.path.getsize(bylo_put))
        except AssertionError:
            kon, _q = Z.perekodirovat(a0, os.path.getsize(bylo_put))
    d0, d1 = open(bylo_put, 'rb').read(), open(stalo_put, 'rb').read()
    return proverit(pas, masks, a0, a1, forma_glb(d0, d1), glb_stalo=d1, kontrol=kon)


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(description='Мера «фурнитура сохранена» (Z4310): --pid --bylo --in (Стало, после всех этапов) --pasport --out')
    ap.add_argument('--pid', required=True)
    ap.add_argument('--bylo', required=True, help='«Было» — GLB до этапов')
    ap.add_argument('--in', dest='vhod', required=True, help='Стало — итоговый GLB после всех этапов')
    ap.add_argument('--pasport', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--w', default='/mnt/a2/n41k/n60')
    ap.add_argument('--bez-kontrolya', action='store_true')
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    net = [p for p in (a.bylo, a.vhod, a.pasport) if not os.path.isfile(p)]
    if net:
        r = dict(status='UNKNOWN', prichiny=['нет файла: %s' % ', '.join(net)], rows=[], izmereniya={})
    else:
        try:
            r = proverit_paru(a.w, a.pid, a.bylo, a.vhod, a.pasport, kontrol=not a.bez_kontrolya)
        except Exception as e:  # noqa: BLE001 — любая ошибка = UNKNOWN с причиной, не «чисто»
            r = dict(status='UNKNOWN', prichiny=['ошибка: %s: %s' % (type(e).__name__, e)], rows=[], izmereniya={})
    os.makedirs(a.out, exist_ok=True)
    doc = dict(stage='mera_furnitury', product_id=a.pid, status=r['status'], prichina='; '.join(r['prichiny']), detali=r['rows'], forma=r.get('forma'), izmereniya=r.get('izmereniya', {}),
               vers_koda=VERS)
    json.dump(doc, open(os.path.join(a.out, 'mera_furnitury.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
    print(a.pid, r['status'], '; '.join(r['prichiny'])[:300])
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
