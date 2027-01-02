#!/usr/bin/env python3
"""Этап 6 «Хром, зеркала, стекло»: РАЗРЕЗ общего материала по деталям (Z4475, находка Z4440).

ЗАЧЕМ. У 18 из 23 товаров металл/хром/зеркало делит один материал с обивкой или деревом на одном примитиве (модель из одного меша):
числа материала (tools/assets/p67_metall/material_parametry.py) там не поставить — поставишь и на обивку. Этот шаг выделяет грани детали
паспорта класса metal/chrome/mirror/glass в ОТДЕЛЬНЫЙ примитив со СВОИМ материалом (копия исходного: те же числа и те же текстуры).
После него material_parametry видит «свой материал» и ставит числа только детали.

ЧТО НЕ МЕНЯЕТСЯ (проверяет ekvivalentny, тот же код в тестах и в прогоне): вершины и атрибуты (POSITION, NORMAL, UV…) — байт в байт (у сжатых
meshopt-моделей сжатые потоки вершин не перекодируются); набор треугольников каждого меша — тот же (с теми же атрибутами и материалом по
параметрам); картинки, сцена, узлы. Вид модели до смены чисел материала тот же. Меняются только индексы (порядок внутри примитива),
список примитивов/материалов/аксессоров в JSON.

КАК. Несжатые индексы переписываются НА МЕСТЕ (тот же кусок двоичной части): остаток, потом грани каждой детали подряд — вес растёт
только на JSON. Сжатые (EXT_meshopt_compression, режим TRIANGLES — все входные модели p67): поток индексов распаковывается, делится на куски и
каждый кусок сжимается тем же кодеком (node + meshoptimizer, `meshopt_kodek.mjs`); куски кладутся на место старого потока. Вес при этом растёт
на «цену разреза» (кусок не с первой вершины сжимается хуже): больше допуска — отказ с цифрами. Номера граней паспорта относятся к ИСХОДНОМУ порядку
индексов: «позиция → исходный номер грани» записана в extras.razrez_grani каждого получившегося примитива (диапазоны [от, до], включительно).
Новый материал называется «<имя исходного>_<pack_id детали>» — так сборщик p67 называет материал детали, и material_parametry связывает
деталь с ним по имени (по граням после разреза нельзя: у меша уже несколько примитивов).

ГРАНИЦЫ. Грани детали — из faces паспорта или из пака деталей (detali.json: grani {меш: [грани]}), как у material_parametry; только меш из одного
примитива, режим «треугольники», индексы есть (Draco — отказ), индексный аксессор и его bufferView принадлежат одному примитиву, не sparse.
Уже разрезанный GLB (asset.extras.razrez_materiala) повторно не режется: номера граней паспорта к нему уже не относятся.
Вес: результат длиннее исходного больше допуска (по умолчанию 2 %) — отказ, GLB не пишется. Номеров товаров здесь нет. На диск пишет только main().
Тесты: tools/assets/p67_hrom/test_razrez_materiala.py (кодек в них подменён заглушкой — node в тестах не нужен)."""
from __future__ import annotations

import argparse
import copy
import glob
import json
import os
import struct
import subprocess
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'p67_metall'))
import material_parametry as M  # noqa: E402

VES_MAX = 0.02            # результат не длиннее исходного больше чем на 2 %
RAZMER = {5121: 1, 5123: 2, 5125: 4}
FORMAT = {5121: 'B', 5123: 'H', 5125: 'I'}
DRACO = 'KHR_draco_mesh_compression'
MESHOPT = 'EXT_meshopt_compression'
METKA = 'razrez_materiala'


# ── кодек сжатых индексов (node + meshoptimizer) ──────────────────────────────────────────────────────────────────────────────────────
def najti_meshopt():
    """→ папка npm-пакета meshoptimizer: MESHOPT_DIR, иначе node_modules рядом с репозиторием или в ~/repo (pnpm-хранилище)"""
    kand = [os.environ.get('MESHOPT_DIR', '')]
    for koren in (os.path.join(HERE, '..', '..', '..'), os.path.expanduser('~/repo'), os.getcwd()):
        kand += [koren + '/node_modules/meshoptimizer'] + sorted(glob.glob(koren + '/node_modules/.pnpm/meshoptimizer@*/node_modules/meshoptimizer'), reverse=True)
    for k in kand:
        if k and os.path.exists(os.path.join(k, 'meshopt_decoder.mjs')) and os.path.exists(os.path.join(k, 'meshopt_encoder.js')):
            return os.path.abspath(k)
    raise RuntimeError('нет npm-пакета meshoptimizer (задайте MESHOPT_DIR) — сжатые индексы без него не распаковать')


class KodekNode:
    """Индексы режима TRIANGLES: dekodirovat(сжатый поток, число индексов, байт на индекс) → сырые индексы; zakodirovat — обратно."""

    def __init__(self, papka=None):
        self.papka = papka or najti_meshopt()

    def _zapusk(self, rezhim, dannye, schet, razmer):
        p = subprocess.run(['node', os.path.join(HERE, 'meshopt_kodek.mjs'), rezhim, str(schet), str(razmer)], input=dannye, capture_output=True,
                           env=dict(os.environ, MESHOPT_DIR=self.papka), timeout=600)
        if p.returncode != 0:
            raise RuntimeError('кодек meshopt (%s): %s' % (rezhim, p.stderr.decode('utf-8', 'replace')[:300]))
        return p.stdout

    def dekodirovat(self, sjatyj, schet, razmer):
        return self._zapusk('decode', bytes(sjatyj), schet, razmer)

    def zakodirovat(self, syroj, schet, razmer):
        return self._zapusk('encode', bytes(syroj), schet, razmer)


# ── индексы примитива ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _ext(bv):
    return (bv.get('extensions') or {}).get(MESHOPT)


def _telo_bin(kuski):
    return next(d for t, d in kuski if t == b'BIN\x00')


def _chitat_indeksy(js, telo, ai, kodek):
    """→ ([индексы], байт на индекс, сжат ли поток)"""
    a = js['accessors'][ai]
    bv = js['bufferViews'][a['bufferView']]
    ra = RAZMER[a['componentType']]
    e = _ext(bv)
    if e:
        # весь распакованный вид bufferView; аксессор может брать из него кусок со своим byteOffset
        syroj = kodek.dekodirovat(bytes(telo[e['byteOffset']:e['byteOffset'] + e['byteLength']]), e['count'], ra)
        vse = struct.unpack('<%d%s' % (e['count'], FORMAT[a['componentType']]), syroj)
        nach = a.get('byteOffset', 0) // ra
        return list(vse[nach:nach + a['count']]), ra, True
    nach = bv.get('byteOffset', 0) + a.get('byteOffset', 0)
    return list(struct.unpack('<%d%s' % (a['count'], FORMAT[a['componentType']]), bytes(telo[nach:nach + a['count'] * ra]))), ra, False


def _treugolniki(ind):
    return [tuple(ind[i:i + 3]) for i in range(0, len(ind), 3)]


def _diapazony(nomera):
    """[3, 4, 5, 9] → [[3, 5], [9, 9]]"""
    res = []
    for x in nomera:
        if res and res[-1][1] == x - 1:
            res[-1][1] = x
        else:
            res.append([x, x])
    return res


def _prichina_primitiva(js, mi, pr):
    """→ почему примитив резать нельзя, или None"""
    if pr.get('mode', 4) != 4:
        return 'меш %s: режим примитива %s, не треугольники' % (mi, pr.get('mode'))
    if DRACO in (pr.get('extensions') or {}):
        return 'меш %s: геометрия сжата Draco — индексы без распаковки не переписать' % mi
    ai = pr.get('indices')
    if ai is None:
        return 'меш %s: у примитива нет индексов (режем по индексам)' % mi
    a = js['accessors'][ai]
    if a.get('sparse'):
        return 'меш %s: индексный аксессор sparse' % mi
    if a.get('bufferView') is None or a['componentType'] not in RAZMER or a['count'] % 3:
        return 'меш %s: индексный аксессор нестандартный (тип %s, число %s)' % (mi, a.get('componentType'), a.get('count'))
    bv = js['bufferViews'][a['bufferView']]
    e = _ext(bv)
    if e:
        if e.get('mode') != 'TRIANGLES' or e.get('buffer', 0) != 0 or e.get('filter', 'NONE') != 'NONE' or a.get('byteOffset', 0) != 0:
            return 'меш %s: сжатые индексы не в режиме TRIANGLES без фильтра в двоичной части GLB' % mi
        if e.get('count') != a['count'] or e.get('byteStride') != RAZMER[a['componentType']] or a['componentType'] == 5121:
            return 'меш %s: сжатые индексы не совпадают с аксессором (число/шаг)' % mi
    elif bv.get('buffer', 0) != 0 or 'byteStride' in bv:
        return 'меш %s: индексы не в двоичной части GLB' % mi
    if sum(1 for m in js.get('meshes') or [] for p in m.get('primitives') or [] if p.get('indices') == ai) != 1:
        return 'меш %s: индексный аксессор делят несколько примитивов — менять нельзя' % mi
    if sum(1 for x in js['accessors'] if x.get('bufferView') == a['bufferView']) != 1:
        return 'меш %s: bufferView индексов делят несколько аксессоров — менять нельзя' % mi
    return None


# ── разрез ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _imya_materiala(js, mat_i, part, ispolz):
    suf = str((part.get('pack_ids') or [part['part_id']])[0])
    baza = (js['materials'][mat_i].get('name') or 'material') if mat_i is not None else 'material'
    imya, k = '%s_%s' % (baza, suf), 1
    zanyato = {m.get('name') for m in js['materials']} | ispolz
    while imya in zanyato:
        k += 1
        imya = '%s_%s_%d' % (baza, suf, k)
    return imya


def _zamenit_potok(js, telo, bvi, kuski_sjatye):
    """Сжатый поток индексов bufferView bvi заменяется сжатыми кусками (по порядку). Сдвигает остальные куски двоичной части и длину буфера.
    → (новая двоичная часть, [смещение каждого куска]). Поля самих bufferView/аксессоров правит вызывающий."""
    e0 = _ext(js['bufferViews'][bvi])
    start, staraya = e0['byteOffset'], e0['byteLength']
    blok, smesh = b'', []
    for k in kuski_sjatye:
        smesh.append(start + len(blok))
        blok += k + bytes(-len(k) % 4)
    blok += bytes((staraya - len(blok)) % 4)            # тот же остаток «по модулю 4», что был: следующий кусок остаётся выровненным так же
    delta = len(blok) - staraya
    for i, bv in enumerate(js['bufferViews']):
        e = _ext(bv)
        if i == bvi:
            continue
        if e and e.get('buffer', 0) == 0 and e['byteOffset'] >= start + staraya:
            e['byteOffset'] += delta
        elif not e and bv.get('buffer', 0) == 0 and bv.get('byteOffset', 0) >= start + staraya:
            bv['byteOffset'] = bv.get('byteOffset', 0) + delta
    js['buffers'][0]['byteLength'] += delta
    return bytes(telo[:start]) + blok + bytes(telo[start + staraya:]), smesh


def razrezat(glb, pasport, pak=None, kodek=None, ves_max=None):
    """→ (отчёт, новые байты GLB или None). Вердикт детали: razrezan | novyj_material | uzhe_svoj | net (с причиной).
    Режет только детали SEMEJSTVO с гранями (faces паспорта или пак). Отказ по весу или по связности — GLB не возвращается.
    ves_max — допуск роста веса (доля; по умолчанию VES_MAX = 2 %).
    kodek — объект с dekodirovat/zakodirovat (по умолчанию KodekNode, создаётся только если в GLB есть сжатые индексы)."""
    js, kuski = M.razobrat(glb)
    ves_max = VES_MAX if ves_max is None else ves_max
    otchet = {'ves_max': ves_max, 'product_id': pasport.get('product_id'), 'detali': [], 'ves_bylo': len(glb), 'ves_stalo': len(glb)}

    def konec(prichina=None):
        otchet['itog'] = dict(Counter(d['verdict'] for d in otchet['detali']))
        if prichina:
            otchet['otkaz'] = prichina
        return otchet, None

    if ((js.get('asset') or {}).get('extras') or {}).get(METKA):
        return konec('GLB уже разрезан этим шагом — номера граней паспорта к нему не относятся')
    if DRACO in (js.get('extensionsUsed') or []):
        return konec('GLB сжат Draco — индексы без распаковки не переписать')
    ib = [i for i, (t, _d) in enumerate(kuski) if t == b'BIN\x00']
    if not ib:
        return konec('в GLB нет двоичной части')
    telo = bytearray(kuski[ib[0]][1])
    mats = js.setdefault('materials', [])
    meshes = js.get('meshes') or []
    sem = {str(p['part_id']): M.SEMEJSTVO[p['material']] for p in pasport.get('parts') or [] if p.get('material') in M.SEMEJSTVO}

    # 1. грани каждой детали по примитивам ({(меш, 0): {part_id: set(граней)}})
    po_prim, chasti = {}, {}
    for part in pasport.get('parts') or []:
        pid = str(part.get('part_id'))
        if pid not in sem:
            continue
        chasti[pid] = part
        d = {'part_id': pid, 'material': sem[pid], 'verdict': None, 'prichiny': []}
        otchet['detali'].append(d)
        g, otkuda = M._grani_detali(part, pak)
        if g is None:
            d.update(verdict='net', prichiny=['граней детали нет: ни faces паспорта, ни пака деталей с её pack_ids'])
            continue
        d['otkuda'] = otkuda
        zapis = []
        for mesh, grani in g.items():
            if not str(mesh).isdigit() or int(mesh) >= len(meshes):
                d['prichiny'].append('меша %s нет в GLB' % mesh)
                break
            prims = meshes[int(mesh)].get('primitives') or []
            if len(prims) != 1:
                d['prichiny'].append('меш %s из %d примитивов — грани детали к примитиву не сопоставить' % (mesh, len(prims)))
                break
            pr = _prichina_primitiva(js, mesh, prims[0])
            if pr:
                d['prichiny'].append(pr)
                break
            n = js['accessors'][prims[0]['indices']]['count'] // 3
            if not grani or max(grani) >= n or min(grani) < 0:
                d['prichiny'].append('меш %s: номера граней детали вне 0…%d' % (mesh, n - 1))
                break
            zapis.append(((int(mesh), 0), set(grani)))
        if d['prichiny']:
            d['verdict'] = 'net'
            continue
        for k, gr in zapis:
            po_prim.setdefault(k, {})[pid] = gr

    # 2. перекрытия: грань достаётся первой детали паспорта; деталь, оставшаяся без граней, — net (и ни в одном меше не режется)
    for k, dd in po_prim.items():
        zan = set()
        for pid in list(dd):
            dd[pid] = dd[pid] - zan
            zan |= dd[pid]
            if not dd[pid]:
                del dd[pid]
                for d in otchet['detali']:
                    if d['part_id'] == pid and d['verdict'] is None:
                        d.update(verdict='net', prichiny=['все грани детали в меше %s уже отданы другой детали паспорта' % k[0]])
    otmena = {d['part_id'] for d in otchet['detali'] if d['verdict'] == 'net'}
    for k in list(po_prim):
        for pid in list(po_prim[k]):
            if pid in otmena:
                del po_prim[k][pid]
    for k in [k for k, v in po_prim.items() if not v]:
        del po_prim[k]

    # 3. кто пользуется каждым материалом
    polzovateli = {}
    for mi, m in enumerate(meshes):
        for pi, p in enumerate(m.get('primitives') or []):
            polzovateli.setdefault(p.get('material'), set()).add((mi, pi))
    celye = {}                                     # (меш, 0) → part_id, если примитив целиком одна деталь
    for (mi, _p), dd in po_prim.items():
        n = js['accessors'][meshes[mi]['primitives'][0]['indices']]['count'] // 3
        if len(dd) == 1 and len(next(iter(dd.values()))) == n:
            celye[(mi, 0)] = next(iter(dd))

    novye = {}                                     # (part_id, исходный материал) → индекс нового материала
    ispolz = set()
    izmeneno = False
    for (mi, _p), dd in sorted(po_prim.items()):
        pr = meshes[mi]['primitives'][0]
        ai = pr['indices']
        a0 = js['accessors'][ai]
        bv0 = js['bufferViews'][a0['bufferView']]
        if _ext(bv0) is not None and kodek is None:
            try:
                kodek = KodekNode()
            except RuntimeError as er:
                return konec(str(er))
        ind, ra, sjat = _chitat_indeksy(js, telo, ai, kodek)
        tri = _treugolniki(ind)
        zanyaty = set().union(*dd.values())
        ostatok = [i for i in range(len(tri)) if i not in zanyaty]
        gruppy = [(pid, sorted(dd[pid])) for pid in dd]           # порядок паспорта
        isxod_m = pr.get('material')

        def novyj_material(pid, ism):
            if (pid, ism) not in novye:
                m = copy.deepcopy(mats[ism]) if ism is not None else {}
                m['name'] = _imya_materiala(js, ism, chasti[pid], ispolz)
                ispolz.add(m['name'])
                mats.append(m)
                novye[(pid, ism)] = len(mats) - 1
            return novye[(pid, ism)]

        if not ostatok and len(gruppy) == 1:
            # примитив целиком одна деталь: режем нечего; материал свой, если им не пользуется чужой примитив
            pid = gruppy[0][0]
            chuzhoj = [x for x in polzovateli.get(isxod_m, set()) if celye.get((x[0], 0)) != pid]
            d = next(x for x in otchet['detali'] if x['part_id'] == pid)
            if chuzhoj or isxod_m is None:
                pr['material'] = novyj_material(pid, isxod_m)
                izmeneno = True
                if d['verdict'] != 'razrezan':
                    d['verdict'] = 'novyj_material'
                d['prichiny'].append('меш %d: примитив целиком деталь, материал делил с другими — выдан свой' % mi)
            elif d['verdict'] is None:
                d['verdict'] = 'uzhe_svoj'
            continue

        # куски по порядку: остаток, затем детали подряд; первый остаётся исходным примитивом
        kusochki = []                               # (part_id или None, позиция, число граней, исходные номера)
        sd = 0
        if ostatok:
            kusochki.append((None, 0, len(ostatok), ostatok))
            sd = len(ostatok)
        for pid, g in gruppy:
            kusochki.append((pid, sd, len(g), g))
            sd += len(g)
        poryadok = ostatok + [i for _pid, g in gruppy for i in g]
        fm = FORMAT[a0['componentType']]
        acc0 = copy.deepcopy(a0)
        bv_pervyj = a0['bufferView']
        if sjat:
            # сжатый поток: ВСЕ индексы в новом порядке (остаток, детали подряд) сжимаются ОДНИМ потоком — так кодек не теряет «хвост» предыдущего треугольника
            # и вес почти не растёт; куски — аксессоры с byteOffset внутри распакованного вида того же bufferView
            vse = struct.pack('<%d%s' % (3 * len(tri), fm), *[v for i in poryadok for v in tri[i]])
            sjatye = [kodek.zakodirovat(vse, 3 * len(tri), ra)]
            telo_novoe, smesh = _zamenit_potok(js, telo, bv_pervyj, sjatye)
            telo = bytearray(telo_novoe)
            bv0 = js['bufferViews'][bv_pervyj]
            _ext(bv0).update(byteOffset=smesh[0], byteLength=len(sjatye[0]))
        else:
            nach = bv0.get('byteOffset', 0) + acc0.get('byteOffset', 0)
            novye_ind = b''.join(struct.pack('<3%s' % fm, *tri[i]) for i in poryadok)
            telo[nach:nach + len(novye_ind)] = novye_ind
        for n_, (pid, pos, kol, iskh) in enumerate(kusochki):
            if n_ == 0:
                a, tek = a0, pr
            else:
                a = copy.deepcopy(acc0)
                js['accessors'].append(a)
                tek = copy.deepcopy(pr)
                meshes[mi]['primitives'].append(tek)
                tek['indices'] = len(js['accessors']) - 1
            if sjat:
                a['byteOffset'] = pos * 3 * ra
            else:
                a['byteOffset'] = acc0.get('byteOffset', 0) + pos * 3 * ra
            a['count'] = kol * 3
            a.pop('min', None)
            a.pop('max', None)
            tek.setdefault('extras', {})['razrez_grani'] = _diapazony(iskh)
            if pid is not None:
                tek['material'] = novyj_material(pid, isxod_m)
                d = next(x for x in otchet['detali'] if x['part_id'] == pid)
                d['verdict'] = 'razrezan'
                d['prichiny'].append('меш %d: %d из %d граней — в свой примитив со своим материалом «%s»' % (mi, kol, len(tri), mats[tek['material']]['name']))
        izmeneno = True

    for d in otchet['detali']:
        if d['verdict'] is None:
            d['verdict'] = 'net'
            d['prichiny'].append('деталь не обработана')
    if not izmeneno:
        return konec()
    js.setdefault('asset', {}).setdefault('extras', {})[METKA] = 1
    kuski[ib[0]] = (b'BIN\x00', bytes(telo))
    novyj = M.sobrat(js, kuski)
    otchet['ves_stalo'] = len(novyj)
    otchet['ves_prirost'] = round(100.0 * (len(novyj) - len(glb)) / max(len(glb), 1), 2)
    if len(novyj) > len(glb) * (1 + ves_max):
        return konec('вес растёт больше чем на %.0f %%: %d → %d байт (+%.2f %%)' % (ves_max * 100, len(glb), len(novyj), otchet['ves_prirost']))
    eq = ekvivalentny(glb, novyj, kodek)
    otchet['ekvivalentno'] = eq
    if eq:
        return konec('результат не совпал с исходным (%s) — GLB не отдаём' % '; '.join(eq[:3]))
    otchet['itog'] = dict(Counter(d['verdict'] for d in otchet['detali']))
    return otchet, novyj


# ── проверка «ничего не потеряно» ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _kanon(t):
    i = t.index(min(t))
    return t[i:] + t[:i]           # кодек индексов может повернуть треугольник (та же грань, другая первая вершина)


def _kartochka_treugolnikov(js, telo, kodek):
    """→ {меш: Counter(треугольник с атрибутами и параметрами материала)}"""
    res = {}
    for mi, m in enumerate(js.get('meshes') or []):
        c = Counter()
        for p in m.get('primitives') or []:
            mat = copy.deepcopy((js.get('materials') or [])[p['material']]) if p.get('material') is not None else None
            if mat is not None:
                mat.pop('name', None)
            if not mat:
                mat = None        # нет материала и пустой материал — одно и то же (значения по умолчанию glTF)
            klyuch = json.dumps([p.get('attributes'), p.get('mode', 4), mat], sort_keys=True)
            if p.get('indices') is None:
                continue
            ind, _ra, _s = _chitat_indeksy(js, telo, p['indices'], kodek)
            for t in _treugolniki(ind):
                c[(klyuch, _kanon(t))] += 1
        res[mi] = c
    return res


def _kusok_bv(telo, bv):
    e = _ext(bv)
    if e:
        return ('s', e.get('mode'), e.get('count'), e.get('byteStride'), e.get('filter'), bytes(telo[e['byteOffset']:e['byteOffset'] + e['byteLength']]))
    if bv.get('buffer', 0) != 0:
        return ('-', bv.get('byteOffset'), bv.get('byteLength'))
    return ('r', bytes(telo[bv.get('byteOffset', 0):bv.get('byteOffset', 0) + bv['byteLength']]))


def ekvivalentny(glb_a, glb_b, kodek=None):
    """→ список расхождений (пустой — ничего не потеряно): все bufferView, кроме индексных, те же байт в байт (сжатые — по сжатому потоку); неиндексные
    аксессоры те же; набор треугольников каждого меша с теми же атрибутами и тем же материалом (по параметрам) тот же; сцена, узлы, картинки,
    текстуры, сэмплеры те же."""
    ja, ka = M.razobrat(glb_a)
    jb, kb = M.razobrat(glb_b)
    ba, bb = _telo_bin(ka), _telo_bin(kb)
    er = []
    for k in ('scene', 'scenes', 'nodes', 'images', 'textures', 'samplers', 'skins', 'animations', 'cameras', 'extensionsUsed', 'extensionsRequired'):
        if ja.get(k) != jb.get(k):
            er.append('изменён раздел %s' % k)
    prims_a = [p for m in ja.get('meshes') or [] for p in m.get('primitives') or [] if p.get('indices') is not None]
    indeksnye_bv = {ja['accessors'][p['indices']]['bufferView'] for p in prims_a}
    indeksnye_acc = {p['indices'] for p in prims_a}
    if len(jb['bufferViews']) < len(ja['bufferViews']) or len(jb['accessors']) < len(ja['accessors']):
        er.append('bufferView или аксессоров стало меньше')
    else:
        for i, bv in enumerate(ja['bufferViews']):
            if i not in indeksnye_bv and _kusok_bv(ba, bv) != _kusok_bv(bb, jb['bufferViews'][i]):
                er.append('bufferView %d (вершины/атрибуты/картинки) изменился' % i)
        for i, a in enumerate(ja['accessors']):
            if i not in indeksnye_acc and a != jb['accessors'][i]:
                er.append('аксессор %d изменился' % i)
    if len(ja.get('meshes') or []) != len(jb.get('meshes') or []):
        er.append('число мешей другое')
    else:
        if kodek is None and any(_ext(bv) for bv in ja['bufferViews'] + jb['bufferViews']):
            kodek = KodekNode()
        ta, tb = _kartochka_treugolnikov(ja, ba, kodek), _kartochka_treugolnikov(jb, bb, kodek)
        for mi in ta:
            if ta[mi] != tb[mi]:
                er.append('меш %d: набор треугольников/атрибутов/материала не тот' % mi)
    return er


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--pasport', required=True)
    ap.add_argument('--glb', required=True)
    ap.add_argument('--pak', help='detali.json пака (связь pack_ids → грани)')
    ap.add_argument('--vyhod', help='куда записать разрезанный GLB (без ключа — только отчёт)')
    ap.add_argument('--otchet', help='куда записать отчёт JSON')
    ap.add_argument('--ves-max', type=float, default=None, help='допуск роста веса, доля (по умолчанию %s)' % VES_MAX)
    a = ap.parse_args(argv)
    pas = json.load(open(a.pasport, encoding='utf-8'))
    pak = json.load(open(a.pak, encoding='utf-8')) if a.pak else None
    otchet, novyj = razrezat(open(a.glb, 'rb').read(), pas, pak, None, a.ves_max)
    if a.vyhod and novyj is not None:
        open(a.vyhod, 'wb').write(novyj)
    if a.otchet:
        open(a.otchet, 'w', encoding='utf-8').write(json.dumps(otchet, ensure_ascii=False, indent=1))
    print(json.dumps({k: otchet.get(k) for k in ('product_id', 'itog', 'ves_bylo', 'ves_stalo', 'ves_prirost', 'otkaz')}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
