#!/usr/bin/env python3
"""Этап 6 «Хром, зеркала, стекло» без рендера (Z4311): проверить и выставить ПАРАМЕТРЫ материалов GLB у деталей паспорта metal/chrome/mirror/glass.

ЗАЧЕМ. Пока на cpu1 нет Blender, блеск нельзя мерить кадрами (R22, два окружения). Но материал GLB можно прочитать: хром с metallic 0
или зеркало с roughness 0,4 видно без рендера. Этот шаг проверяет числа материала и, если они не те, ставит нужные ЧИСЛА (не текстуру).
Вес модели не растёт: меняется только JSON-часть GLB, двоичная часть (геометрия, картинки) остаётся байт в байт.

ЧТО ДОЛЖНО БЫТЬ (паспорт Z4296, правила pasport-detalej-rules.json: у chrome/mirror/glass тон — пресет материала, рисунка нет):
  хром (chrome)        — metallic ≥ 0,9, roughness ≤ 0,25, baseColor светлый нейтральный (среднее ≥ 0,6, разброс каналов ≤ 0,06), без текстур цвета и metallicRoughness;
  металл (metal, black_metal) — только metallic ≥ 0,9; карту metallicRoughness не судит и не снимает (блеск металла с фото может лежать в ней), тон и шероховатость — с фото, этот шаг их не судит;
  зеркало (mirror)     — metallic = 1, roughness ≤ 0,05, без карты metallicRoughness;
  стекло (glass)       — KHR_materials_transmission с transmissionFactor > 0, либо alphaMode BLEND и альфа baseColor < 1 (альфа при OPAQUE не действует — не стекло).
Карта metallicRoughness умножает числа материала, и без картинки итог не узнать — поэтому у хрома и зеркала карты быть не должно (правка её снимает вместе с выставлением roughness). У металла карта остаётся: roughness там не выставляется, без карты он стал бы матовым (1,0 по умолчанию glTF).

ДЕТАЛЬ → МАТЕРИАЛ GLB. Грани детали: faces паспорта {меш: [грани]} (зеркала Z3200) или pack_ids через пак деталей (detali.json: grani {меш: [грани]}).
Если их нет — материал с именем, оканчивающимся на «_<pack_id>» (так сборщик p67 называет материал детали), уверенность «косвенно».
Материал детали СВОЙ, только если все примитивы с этим материалом целиком принадлежат деталям того же материала паспорта.
Общий материал (хром и обивка одним материалом — одна модель из одного меша) параметрами не лечится: это разрез меша, шаг сборщика;
вердикт net_svoego с причиной, модель не трогаем. Связи детали с GLB нет — вердикт unknown с причиной, не угадываем.

R22 (блеск в двух окружениях, Blender) — всегда UNKNOWN «нет Blender на cpu1»: этот шаг его не заменяет.
Номеров товаров здесь нет. На диск пишет только main() по явным путям. Тесты: tools/assets/p67_metall/test_material_parametry.py."""
from __future__ import annotations

import argparse
import copy
import json
import re
import struct
import sys

SEMEJSTVO = {'chrome': 'chrome', 'metal': 'metal', 'black_metal': 'metal', 'mirror': 'mirror', 'glass': 'glass'}
KHROM_METALLIC_MIN = 0.9
KHROM_ROUGHNESS_MAX = 0.25
SVETLYJ_MIN = 0.6           # среднее R, G, B baseColor
NEJTRALNYJ_RAZBROS = 0.06   # max − min каналов
ZERKALO_ROUGHNESS_MAX = 0.05
METALL_METALLIC_MIN = 0.9
# что ставит правка (числа; пресет зеркала — плиты Z2373: metallic 1, roughness 0,05, цвет 0,75/0,76/0,79)
KHROM = {'metallic': 1.0, 'roughness': 0.15, 'cvet': [0.78, 0.78, 0.8]}
ZERKALO = {'metallic': 1.0, 'roughness': 0.05}
STEKLO = {'metallic': 0.0, 'roughness': 0.05, 'alfa': 0.3}
PRIBAVKA_MAX = 1024         # байт: JSON-часть может вырасти на пару полей; больше — правка отказывается
R22 = 'UNKNOWN: нет Blender на cpu1 — блеск в двух окружениях (R22) не мерили'


# ── GLB: разбор и сборка ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
def razobrat(b):
    """→ (json, [(тип куска, байты)] — все куски после JSON как есть)"""
    if len(b) < 20 or b[:4] != b'glTF':
        raise ValueError('не GLB')
    dlina = struct.unpack('<I', b[8:12])[0]
    n, tip = struct.unpack('<I4s', b[12:20])
    if tip != b'JSON':
        raise ValueError('первый кусок GLB не JSON')
    js = json.loads(b[20:20 + n].decode('utf-8'))
    kuski, pos = [], 20 + n
    while pos + 8 <= min(len(b), dlina):
        ln, t = struct.unpack('<I4s', b[pos:pos + 8])
        kuski.append((t, b[pos + 8:pos + 8 + ln]))
        pos += 8 + ln
    return js, kuski


def sobrat(js, kuski):
    t = json.dumps(js, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    t += b' ' * (-len(t) % 4)
    telo = struct.pack('<I4s', len(t), b'JSON') + t + b''.join(struct.pack('<I4s', len(d), tip) + d for tip, d in kuski)
    return b'glTF' + struct.pack('<II', 2, 12 + len(telo)) + telo


def _chislo_graney(js, pr):
    a = pr.get('indices')
    if a is not None:
        return js['accessors'][a]['count'] // 3
    p = (pr.get('attributes') or {}).get('POSITION')
    return js['accessors'][p]['count'] // 3 if p is not None else 0


def primitivy(js):
    """→ список {mesh, prim, material, granej}"""
    return [{'mesh': str(mi), 'prim': pi, 'material': pr.get('material'), 'granej': _chislo_graney(js, pr)}
            for mi, m in enumerate(js.get('meshes') or []) for pi, pr in enumerate(m.get('primitives') or [])]


# ── деталь → примитивы ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _grani_detali(part, pak):
    """→ ({меш: set(граней)}, откуда) или (None, причина)"""
    if part.get('faces'):
        return {str(k): set(v or []) for k, v in part['faces'].items()}, 'faces паспорта'
    ids = [str(x) for x in part.get('pack_ids') or []]
    if ids and pak:
        po_id = {str(d.get('id')): d for d in pak.get('detali') or []}
        g, net = {}, [i for i in ids if i not in po_id or not po_id[i].get('grani')]
        if not net:
            for i in ids:
                for k, v in po_id[i]['grani'].items():
                    g.setdefault(str(k), set()).update(v)
            return g, 'пак деталей: ' + ', '.join(ids)
    return None, None


def _material_po_imeni(js, part):
    ids = [str(x) for x in part.get('pack_ids') or []]
    nashli = []
    for i, m in enumerate(js.get('materials') or []):
        imya = str(m.get('name') or '')
        if any(re.search(r'(^|[_-])%s$' % re.escape(x), imya) for x in ids):
            nashli.append(i)
    return nashli


def privyazat(js, pasport, pak=None):
    """→ {part_id: {'prim': [(меш, прим)], 'celikom': bool, 'otkuda': str, 'uverennost': 'yavno'|'kosvenno'} или {'net': причина}} для деталей SEMEJSTVO"""
    prims = primitivy(js)
    po_meshu = {}
    for p in prims:
        po_meshu.setdefault(p['mesh'], []).append(p)
    res = {}
    for part in pasport.get('parts') or []:
        if part.get('material') not in SEMEJSTVO:
            continue
        pid = str(part['part_id'])
        g, otkuda = _grani_detali(part, pak)
        if g is not None:
            spisok, celikom, prichina = [], True, None
            for mesh, grani in g.items():
                pp = po_meshu.get(mesh)
                if not pp:
                    prichina = 'меша %s нет в GLB' % mesh
                    break
                if len(pp) > 1:
                    prichina = 'меш %s из %d примитивов — грани детали к примитиву не сопоставить' % (mesh, len(pp))
                    break
                spisok.append((mesh, pp[0]['prim']))
                if len(grani) < pp[0]['granej']:
                    celikom = False
            if not prichina:
                res[pid] = {'prim': spisok, 'celikom': celikom, 'otkuda': otkuda, 'uverennost': 'yavno'}
                continue
        else:
            prichina = None
        mats = _material_po_imeni(js, part)       # граней нет или они неоднозначны — имя материала от сборщика, косвенно
        if len(mats) == 1:
            spisok = [(p['mesh'], p['prim']) for p in prims if p['material'] == mats[0]]
            res[pid] = {'prim': spisok, 'celikom': True, 'uverennost': 'kosvenno',
                        'otkuda': 'имя материала «%s»' % js['materials'][mats[0]].get('name') + (' (по граням нельзя: %s)' % prichina if prichina else '')}
        elif prichina:
            res[pid] = {'net': prichina}
        else:
            res[pid] = {'net': 'нет связи детали с геометрией GLB: ни faces, ни граней в паке, ни материала с именем «…_<pack_id>»'
                        if not mats else 'имя детали носят %d материалов — какой её, не ясно' % len(mats)}
    return res


# ── проверка чисел ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def chisla(mat):
    pbr = (mat or {}).get('pbrMetallicRoughness') or {}
    c = list(pbr.get('baseColorFactor') or [1.0, 1.0, 1.0, 1.0])
    tr = ((mat or {}).get('extensions') or {}).get('KHR_materials_transmission') or {}
    return {'metallic': float(pbr.get('metallicFactor', 1.0)), 'roughness': float(pbr.get('roughnessFactor', 1.0)), 'cvet': c,
            'tekstura_cveta': 'baseColorTexture' in pbr, 'karta_mr': 'metallicRoughnessTexture' in pbr,
            'alphaMode': (mat or {}).get('alphaMode', 'OPAQUE'), 'transmission': float(tr.get('transmissionFactor', 0.0)) if tr else 0.0}


def oshibki(semejstvo, mat):
    """→ список причин, почему числа материала не те (пустой — годен). Значения по умолчанию — как в glTF (metallic и roughness 1, цвет белый)."""
    c = chisla(mat)
    er = []
    if semejstvo in ('chrome', 'mirror') and c['karta_mr']:
        er.append('есть карта metallicRoughness — итог блеска без картинки не узнать')
    if semejstvo == 'chrome':
        if c['metallic'] < KHROM_METALLIC_MIN:
            er.append('metallic %.3g < %.2g' % (c['metallic'], KHROM_METALLIC_MIN))
        if c['roughness'] > KHROM_ROUGHNESS_MAX:
            er.append('roughness %.3g > %.2g' % (c['roughness'], KHROM_ROUGHNESS_MAX))
        if c['tekstura_cveta']:
            er.append('цвет хрома из текстуры, а должен быть пресетом')
        rgb = (list(c['cvet'][:3]) + [1.0] * 3)[:3]
        srednee, razbros = round(sum(rgb) / 3, 6), round(max(rgb) - min(rgb), 6)   # округление: 0,86 − 0,8 в дробях даёт 0,0600…05
        if srednee < SVETLYJ_MIN:
            er.append('цвет тёмный: среднее %.2f < %.2f' % (srednee, SVETLYJ_MIN))
        if razbros > NEJTRALNYJ_RAZBROS:
            er.append('цвет не нейтральный: разброс каналов %.2f > %.2f' % (razbros, NEJTRALNYJ_RAZBROS))
    elif semejstvo == 'metal':
        if c['metallic'] < METALL_METALLIC_MIN:
            er.append('metallic %.3g < %.2g' % (c['metallic'], METALL_METALLIC_MIN))
    elif semejstvo == 'mirror':
        if c['metallic'] != 1.0:
            er.append('metallic %.3g ≠ 1' % c['metallic'])
        if c['roughness'] > ZERKALO_ROUGHNESS_MAX:
            er.append('roughness %.3g > %.2g' % (c['roughness'], ZERKALO_ROUGHNESS_MAX))
    elif semejstvo == 'glass':
        prozrachno = c['transmission'] > 0 or (c['alphaMode'] == 'BLEND' and len(c['cvet']) > 3 and c['cvet'][3] < 1.0)
        if not prozrachno:
            er.append('не прозрачно: нет KHR_materials_transmission и нет alphaMode BLEND с альфой < 1 (alphaMode %s, альфа %.3g)' % (
                c['alphaMode'], c['cvet'][3] if len(c['cvet']) > 3 else 1.0))
    return er


def _postavit(semejstvo, mat):
    """выставить числа материала (на месте); текстуру цвета у хрома и карту metallicRoughness у хрома и зеркала (они же ставят roughness) снимает ссылкой — картинки в GLB остаются, вес не растёт; у металла карта остаётся"""
    pbr = mat.setdefault('pbrMetallicRoughness', {})
    if semejstvo in ('chrome', 'mirror'):
        pbr.pop('metallicRoughnessTexture', None)
    if semejstvo == 'chrome':
        pbr.pop('baseColorTexture', None)
        a = (pbr.get('baseColorFactor') or [1, 1, 1, 1])[3:4] or [1.0]
        pbr.update(metallicFactor=KHROM['metallic'], roughnessFactor=KHROM['roughness'], baseColorFactor=list(KHROM['cvet']) + a)
    elif semejstvo == 'metal':
        pbr['metallicFactor'] = 1.0
    elif semejstvo == 'mirror':
        pbr.update(metallicFactor=ZERKALO['metallic'], roughnessFactor=min(float(pbr.get('roughnessFactor', 1.0)), ZERKALO['roughness']))
    elif semejstvo == 'glass':
        c = list(pbr.get('baseColorFactor') or [1.0, 1.0, 1.0, 1.0])
        c = (c + [1.0] * 4)[:4]
        c[3] = min(c[3], STEKLO['alfa'])
        pbr.update(metallicFactor=STEKLO['metallic'], roughnessFactor=STEKLO['roughness'], baseColorFactor=c)
        mat['alphaMode'] = 'BLEND'


# ── весь товар ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def proverit(glb, pasport, pak=None, ispravit=False):
    """→ (отчёт, новые байты GLB или None). Вердикт детали: ok | ispravleno | ispravit | net_svoego | unknown.
    Правка — только при ispravit=True и только своих материалов; чужие материалы, геометрия и картинки не меняются."""
    js, kuski = razobrat(glb)
    mats = js.get('materials') or []
    iskhod = copy.deepcopy(mats)
    ispravleny = set()
    prims = primitivy(js)
    svyaz = privyazat(js, pasport, pak)
    kind = {str(p['part_id']): SEMEJSTVO[p['material']] for p in pasport.get('parts') or [] if p.get('material') in SEMEJSTVO}
    # кто занимает каждый примитив: детали целиком → их семейства; деталь не целиком → примитив делят с остальным
    zanyat = {}
    for pid, s in svyaz.items():
        for k in s.get('prim') or []:
            zanyat.setdefault(k, set()).add(kind[pid] if s['celikom'] else None)
    detali, pravka = [], False
    for pid, s in svyaz.items():
        sem = kind[pid]
        d = {'part_id': pid, 'material': sem, 'verdict': None, 'prichiny': [], 'materialy_glb': []}
        if 'net' in s:
            d.update(verdict='unknown', prichiny=[s['net']])
            detali.append(d)
            continue
        d['otkuda'], d['uverennost'] = s['otkuda'], s['uverennost']
        mi_det = sorted({p['material'] for p in prims if (p['mesh'], p['prim']) in s['prim']}, key=lambda x: (x is None, x))
        d['materialy_glb'] = [('#%s %s' % (m, mats[m].get('name') or '')).strip() if m is not None else 'без материала' for m in mi_det]
        chuzhie = []
        for m in mi_det:
            polzovateli = [(p['mesh'], p['prim']) for p in prims if p['material'] == m]
            for k in polzovateli:
                if zanyat.get(k) != {sem}:
                    chuzhie.append('материал #%s «%s» стоит и на примитиве меш %s/%s, который не целиком %s' % (
                        m, (mats[m].get('name') if m is not None and m < len(mats) else '') or '', k[0], k[1], sem))
                    break
        if None in mi_det or chuzhie:
            d.update(verdict='net_svoego', prichiny=(chuzhie or ['у примитива детали нет материала'])
                     + ['параметры не ставим: нужен свой материал детали — разрез меша (шаг сборщика), не этот шаг'])
            detali.append(d)
            continue
        er = {m: oshibki(sem, iskhod[m]) for m in mi_det}          # судим по числам ДО правки: две детали одним материалом — обе видят исходное
        d['bylo'] = {('#%d' % m): chisla(iskhod[m]) for m in mi_det}
        if not any(er.values()):
            d['verdict'] = 'ok'
        elif ispravit:
            for m in mi_det:
                if er[m] and m not in ispravleny:
                    _postavit(sem, mats[m])
                    ispravleny.add(m)
            ostalos = [x for m in mi_det for x in oshibki(sem, mats[m])]
            d.update(verdict='ispravleno' if not ostalos else 'ispravit', prichiny=[x for v in er.values() for x in v] + (['после правки: ' + '; '.join(ostalos)] if ostalos else []),
                     stalo={('#%d' % m): chisla(mats[m]) for m in mi_det})
            pravka = True
        else:
            d.update(verdict='ispravit', prichiny=[x for v in er.values() for x in v])
        detali.append(d)
    novyj = sobrat(js, kuski) if pravka else None
    if novyj is not None and len(novyj) > len(glb) + PRIBAVKA_MAX:
        raise ValueError('правка растит вес: %d → %d байт' % (len(glb), len(novyj)))
    itog = {v: sum(1 for d in detali if d['verdict'] == v) for v in ('ok', 'ispravleno', 'ispravit', 'net_svoego', 'unknown')}
    return {'product_id': pasport.get('product_id'), 'detalej': len(detali), 'itog': itog, 'detali': detali, 'r22': R22,
            'ves_bylo': len(glb), 'ves_stalo': len(novyj) if novyj is not None else len(glb),
            'bin_ne_menyalsya': novyj is None or razobrat(novyj)[1] == kuski}, novyj


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--pasport', required=True)
    ap.add_argument('--glb', required=True)
    ap.add_argument('--pak', help='detali.json пака (связь pack_ids → грани)')
    ap.add_argument('--vyhod', help='куда записать исправленный GLB (без ключа — только проверка)')
    ap.add_argument('--otchet', help='куда записать отчёт JSON')
    a = ap.parse_args(argv)
    pas = json.load(open(a.pasport, encoding='utf-8'))
    pak = json.load(open(a.pak, encoding='utf-8')) if a.pak else None
    otchet, novyj = proverit(open(a.glb, 'rb').read(), pas, pak, ispravit=bool(a.vyhod))
    if a.vyhod and novyj is not None:
        open(a.vyhod, 'wb').write(novyj)
    t = json.dumps(otchet, ensure_ascii=False, indent=1)
    if a.otchet:
        open(a.otchet, 'w', encoding='utf-8').write(t)
    print(json.dumps({k: otchet[k] for k in ('product_id', 'detalej', 'itog', 'r22', 'ves_bylo', 'ves_stalo', 'bin_ne_menyalsya')}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
