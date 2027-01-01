#!/usr/bin/env python3
"""Паспорт деталей товара (Z3199, единый формат 31.12.2026): ОДИН файл на товар — какой материал должен стоять на каждой детали и почему.

ЗАЧЕМ. Раньше каждый исполнитель (ткань, дерево, металл, цвет, пятна) сам решал, «что это за материал», и они расходились:
кожаный вид у «Велюра», хром без блеска, ткань на металле. Теперь материал детали решает ОДИН разбор карточки и записывает в паспорт;
все остальные его ЧИТАЮТ и свой выбор материала не пишут (план Astra §2.4–2.5; слово владельца TG 1757–1760).

КАК. Вход: карточка товара (название, категория, характеристики), детали пака (id, роль, число граней), класс детали по паку (необязательно),
разбор названия на ткань (функция razobrat из material_karty — её передаёт вызывающий, этот модуль её не импортирует), хеши входа и пака.
Приоритет источников: 1 явная характеристика ЭТОЙ детали, 2 название товара, 3 прочие характеристики, 4 категория, 5 класс пака. Признаки GLB не используются.
Остаток пака («обивка» без детали) обивкой автоматически не объявляется: уверенность «косвенная», причина пишется.
Не знаем — material=unknown, status=unknown и причина; вид ткани или породу дерева не выдумываем.

Правила — данные `data/flat3d/pasport-detalej-rules.json`; номеров товаров здесь нет. Ничего не пишет на диск, кроме `zapisat()`. Тесты: tools/assets/tests/test_pasport_detalej.py."""
from __future__ import annotations

import json
import os
import re

H = os.path.dirname(os.path.abspath(__file__))
PRAVILA_PUT = os.path.join(H, '..', '..', 'data', 'flat3d', 'pasport-detalej-rules.json')
SCHEMA_PUT = os.path.join(H, '..', '..', 'data', 'flat3d', 'pasport-detalej.schema.json')
STATUSY = ('planned', 'unknown', 'not_applicable', 'geometry_mismatch')
UVERENNOST = ('yavno', 'kosvenno', 'net')


def zagruzit_pravila(put=None):
    return json.load(open(put or PRAVILA_PUT, encoding='utf-8'))


def _norm(t):
    return re.sub(r'\s+', ' ', str(t or '').lower().replace('ё', 'е')).strip()


def _slovo_v_tekste(slovo, tekst):
    if slovo.startswith('r:'):
        return re.search(slovo[2:].replace('ё', 'е'), tekst) is not None
    return slovo.replace('ё', 'е') in tekst


def material_po_slovam(tekst, pr):
    """материал по словам (металл, дерево, плиты и т. д.; ткани тут нет): (материал, найденное слово) или (None, None)"""
    t = _norm(tekst)
    for slovo, mat in pr['slova_materialov']['список']:
        if _slovo_v_tekste(slovo, t):
            return mat, slovo.replace('r:', '')
    return None, None


def svojstva(material, pr):
    sv = pr['svojstva']
    if material in sv:
        return sv[material]
    if material.startswith(pr['porody']['prefix']):
        return sv['wood_unknown']
    return sv['unknown']


def _polya_semejstva(params, semejstvo, pr):
    """характеристики карточки, относящиеся к семейству деталей: [(имя, значение)], цвета пропускаем"""
    maski = pr['polya_semejstva'].get(semejstvo) or []
    out = []
    for imya, zn in (params or {}).items():
        n = _norm(imya)
        if 'цвет' in n or 'расцветк' in n:
            continue
        sidenie = any(w in n for w in ('спинк', 'сиден', 'сидень'))      # «Материал каркаса: Материал спинки» — про спинку, не про каркас
        if semejstvo == 'obivka':
            if sidenie or any(m in n for m in maski):
                out.append((imya, zn))
        elif not sidenie and any(m in n for m in maski):
            out.append((imya, zn))
    return out


def _tkan_iz_teksta(tekst, razobrat):
    if not tekst or razobrat is None:
        return None
    r = razobrat(str(tekst), None)
    return r if r and r.get('klass') else None


def reshit_material(semejstvo, karta, razobrat, klass_paka, pr):
    """материал детали семейства `semejstvo` по приоритету источников. Возвращает dict: material, evidence[], uverennost, prichina"""
    params = karta.get('params') or {}
    nazvanie = karta.get('name') or karta.get('nazvanie') or ''
    ev = []
    mat = None
    uv = 'net'
    # 1. явная характеристика этой детали
    for imya, zn in _polya_semejstva(params, semejstvo, pr):
        if semejstvo == 'obivka':
            r = _tkan_iz_teksta(zn, razobrat)
            if r:
                mat = r['klass']
                ev.append('характеристика «%s»: %s' % (imya, str(zn)[:60]))
                uv = 'yavno'
                break
        m, sl = material_po_slovam(zn, pr)
        if m:
            mat = m
            ev.append('характеристика «%s»: %s' % (imya, str(zn)[:60]))
            uv = 'yavno'
            break
    # 2. название: ткань обивке, хром/металл опорам и каркасу
    razbor_n = razobrat(nazvanie, karta.get('category_path') and [karta.get('category_path')] or None) if razobrat else None
    if semejstvo == 'obivka' and mat is None and razbor_n and razbor_n.get('klass'):
        mat = razbor_n['klass']
        ev.append('название: «%s»' % (razbor_n.get('slovo') or razbor_n['klass']))
        uv = 'yavno'
    if semejstvo in ('opora', 'karkas', 'furnitura') and razbor_n and (razbor_n.get('metall') or {}).get('klass'):
        mn = razbor_n['metall']
        if mat in (None, 'metal'):                      # «Металл» в характеристике + «Хром» в названии = хром; нет характеристики — хром по названию
            mat = 'chrome' if mn['klass'] == 'chrome' else (mat or 'metal')
            ev.append('название: «%s»' % mn.get('slovo', mn['klass']))
            uv = 'yavno'
    # 3. прочие характеристики (общее поле «Материал») — только для обивки и только ткань
    if mat is None and semejstvo == 'obivka':
        for imya, zn in params.items():
            if any(_norm(imya).startswith(o) for o in pr['polya_obshchie']):
                r = _tkan_iz_teksta(zn, razobrat)
                if r:
                    mat = r['klass']
                    ev.append('характеристика «%s»: %s' % (imya, str(zn)[:60]))
                    uv = 'kosvenno'
                    break
    # 4. категория — тип изделия, материала не называет; здесь только подтверждение класса обивки, если оно есть в разборе
    if mat is None and semejstvo == 'obivka' and razobrat is not None:
        rk = razobrat('', [karta.get('category_path'), karta.get('cat_role')])
        if rk and rk.get('klass'):
            mat = rk['klass']
            ev.append('категория: «%s»' % (rk.get('slovo') or rk['klass']))
            uv = 'kosvenno'
    # 5. класс детали по паку
    if mat is None and klass_paka:
        mp = pr['klass_paka_v_material'].get(klass_paka)
        if mp:
            mat = mp
            ev.append('класс пака: %s' % klass_paka)
            uv = 'kosvenno'
    if mat is None:
        return {'material': 'unknown', 'evidence': ev, 'uverennost': 'net', 'prichina': 'в карточке нет материала этой детали, пак его не называет', 'protivorechiya': []}
    return {'material': mat, 'evidence': ev, 'uverennost': uv, 'prichina': None,
            'protivorechiya': _protivorechiya(mat, klass_paka, pr)}


def _protivorechiya(mat, klass_paka, pr):
    """источники ниже по приоритету, которые называют ДРУГОЕ семейство материала, чем выбранное: [{istochnik, material, slovo}]. Выбор не меняют — только фиксируют спор,
    чтобы исполнитель и приёмка видели его (напр. «Дуб/Велюр» в названии стола при классе пака «дерево»)."""
    sam = svojstva(mat, pr)['semejstvo']
    mp = pr['klass_paka_v_material'].get(klass_paka) if klass_paka else None
    if not mp:
        return []
    fam = svojstva(mp, pr)['semejstvo']
    if fam in ('unknown', sam):
        return []
    return [{'istochnik': 'класс пака', 'material': mp, 'slovo': klass_paka}]


def _tkan_podtverzhdena(karta, razobrat, pr):
    """класс ткани, который подтверждают ДАННЫЕ КАРТОЧКИ (явная характеристика обивки или название с названным классом: велюр, букле…): {material, evidence} или None. Просто «ткань» без класса, общее поле «Материал» и догадки по паку не считаются"""
    if razobrat is None:
        return None
    r = reshit_material('obivka', karta, razobrat, None, pr)
    if r['uverennost'] == 'yavno' and r['material'] not in ('fabric', 'fabric_unknown') and svojstva(r['material'], pr)['semejstvo'] == 'fabric':
        return {'material': r['material'], 'evidence': list(r['evidence'])}
    return None


def _po_tipu_izdeliya(res, rol, tip_txt, bez_obivki, pr):
    """материал крупных панелей корпусной мебели по типу изделия (слабо, приоритет 4), если больше ничего не назвало: panel_unknown без породы и отделки.
    Явная характеристика, название и класс пака сильнее — сюда доходит только «unknown»."""
    mt = pr['bez_obivki_tipy'].get('материал_по_типу')
    if not (bez_obivki and mt and res['material'] == 'unknown' and rol in mt['роли']):
        return res
    slovo = next(w for w in pr['bez_obivki_tipy']['слова'] if w in tip_txt)
    return {'material': mt['material'], 'evidence': list(res['evidence']) + ['тип изделия: «%s» — корпусная мебель, крупные панели из плитного материала (породу и отделку карточка не называет)' % slovo],
            'uverennost': 'kosvenno', 'prichina': None, 'protivorechiya': []}


def _derevo_v_karte(karta, pr):
    """карточка сама называет дерево/древесный материал (название или любая характеристика): слово из slova_materialov с семейством wood"""
    tekst = [karta.get('name') or karta.get('nazvanie') or ''] + [str(v) for v in (karta.get('params') or {}).values()]
    for t in tekst:
        m, sl = material_po_slovam(t, pr)
        if m and svojstva(m, pr)['semejstvo'] == 'wood':
            return True
    return False


def sobrat(karta, detali_paka, razobrat=None, klass_paka_po_detali=None, hesh=None, pravila=None):
    """паспорт деталей одного товара.
    karta — dict карточки (name, category_path, cat_role, params); detali_paka — список из pack/detali.json (id, rol, grani);
    razobrat — функция material_karty.razobrat(nazvanie, kategorii); klass_paka_po_detali — {id детали: класс пака}, «ostatok» — остаток;
    hesh — {'product_id', 'input_sha256', 'pack_sha256'}."""
    pr = pravila or zagruzit_pravila()
    hesh = hesh or {}
    klass_paka_po_detali = klass_paka_po_detali or {}
    klass_paka_do = dict(klass_paka_po_detali)      # как их назвал пак, до поправки класса «мягкая» у корпусной мебели
    chasti = []
    tip_txt = _norm(' '.join(str(karta.get(k) or '') for k in ('category_path', 'cat_role', 'name', 'nazvanie')))
    bez_obivki = any(w in tip_txt for w in pr['bez_obivki_tipy']['слова'])
    if bez_obivki:      # класс пака «мягкая» у шкафа/стола — ошибка класса (слово «Велюр/Букле» в названии), на такие изделия обивку не переносим
        klass_paka_po_detali = {k_: ('korpusnaya' if v_ == 'myagkaya' else v_) for k_, v_ in klass_paka_po_detali.items()}
    tkan_potv = _tkan_podtverzhdena(karta, razobrat, pr) if bez_obivki else None
    for d in detali_paka or []:
        rol = d.get('rol') or ''
        sem = pr['roli_semejstva'].get(rol)
        kp = klass_paka_po_detali.get(d.get('id'))
        if sem is None:
            res = {'material': 'unknown', 'evidence': [], 'uverennost': 'net', 'prichina': 'роль «%s» не описана в правилах' % rol}
        elif sem == 'list':
            # тонкий лист: чем он является, пак не говорит (может быть и панель, и металлическая пластина); решает класс пака, обивкой не объявляем
            if kp == 'metall':
                res = reshit_material('opora', karta, razobrat, kp, pr)
            elif kp in ('korpusnaya', 'derevo'):
                res = reshit_material('korpus', karta, razobrat, kp, pr)
            else:
                res = {'material': 'unknown', 'evidence': [], 'uverennost': 'net', 'prichina': 'тонкий лист: класс пака не назван, по карточке не определить'}
                res = _po_tipu_izdeliya(res, rol, tip_txt, bez_obivki, pr)
            if (kp == 'derevo' and not bez_obivki and res['material'] != 'unknown' and res['evidence'] and all(e.startswith('класс пака') for e in res['evidence'])
                    and _tkan_iz_teksta(karta.get('name') or karta.get('nazvanie'), razobrat) and not _derevo_v_karte(karta, pr)):
                # лист назван деревом ТОЛЬКО паком, а карточка называет обивочную ткань и дерева не называет: это может быть обивка (панель подушки, основание сиденья) — не дерево
                res = {'material': 'unknown', 'evidence': list(res['evidence']), 'uverennost': 'net',
                       'prichina': 'пак назвал лист деревом, в карточке дерева нет, а есть обивка «%s»: лист может быть обивкой — не красить как дерево, решает человек или геометрия' % (_tkan_iz_teksta(karta.get('name') or karta.get('nazvanie'), razobrat).get('slovo') or 'ткань')}
            if res['material'] == 'chrome':        # «Хром» в названии относится к опорам и каркасу; тонкий лист по классу пака — металл без уточнения (на фото у него может не быть бликов)
                res['material'] = 'metal'
                res['evidence'].append('хром по названию не распространён на тонкий лист: назначение листа пак не называет')
            if res['material'] != 'unknown':
                res['uverennost'] = 'kosvenno'
                res['evidence'].append('роль: тонкий лист (назначение по классу пака)' if kp else 'роль: тонкий лист (класс пака не назван)')
        else:
            res = _po_tipu_izdeliya(reshit_material(sem, karta, razobrat, kp, pr), rol, tip_txt, bez_obivki, pr)
        if (tkan_potv and (rol == 'fasad' or klass_paka_do.get(d.get('id')) == 'myagkaya')
                and res['material'] in ('unknown', 'panel_unknown', 'fabric_unknown')):
            # решение Астры (astra-6, владелец TG 1742–1750): у корпусной мебели отдельная деталь «фасад-обивка», если карточка подтверждает ткань, а паспорт выделяет поверхность
            res = {'material': tkan_potv['material'], 'evidence': tkan_potv['evidence'] + ['поверхность выделена паспортом пака (роль «%s», класс «%s»): деталь фасад-обивка' % (rol, klass_paka_do.get(d.get('id')) or '—')],
                   'uverennost': 'kosvenno', 'prichina': None, 'protivorechiya': []}
            rol, sem = 'fasad_obivka', 'obivka'
        chasti.append((d, rol, sem, res))
    # остаток пака: обивка только если карточка называет ткань
    ost_kp = klass_paka_po_detali.get('ostatok')
    res_o = reshit_material('obivka', karta, razobrat, ost_kp, pr)
    if not bez_obivki and res_o['material'] != 'unknown' and svojstva(res_o['material'], pr)['semejstvo'] == 'fabric':
        res_o['uverennost'] = 'kosvenno' if res_o['uverennost'] != 'net' else 'net'
        res_o['evidence'].append('остаток пака: деталей-обивки нет, поверхность вне деталей — обивка по карточке (не доказано геометрией)')
        chasti.append(({'id': 'ostatok', 'grani': None}, 'obivka_ostatok', 'obivka', res_o))
    if not chasti:        # пака деталей нет: поверхность не разобрана — явный статус «неизвестная поверхность», а не молчание
        chasti.append(({'id': 'vse', 'grani': None}, 'neizvestnaya_poverhnost', None,
                       {'material': 'unknown', 'evidence': [], 'uverennost': 'net', 'prichina': 'пака деталей нет: поверхность не разобрана на детали'}))
    semejstva = {svojstva(r['material'], pr)['semejstvo'] for _, _, _, r in chasti if r['material'] != 'unknown'}
    out = []
    for d, rol, sem, r in chasti:
        sv = svojstva(r['material'], pr)
        sam = sv['semejstvo']
        zapret = sorted(x for x in semejstva if x != sam and x in ('fabric', 'wood', 'metal', 'mirror', 'glass', 'leather'))
        out.append({
            'part_id': str(d.get('id')),
            'pack_ids': [str(d['id'])] if rol not in ('obivka_ostatok', 'neizvestnaya_poverhnost') else [],      # id деталей пака (a7), по ним исполнители находят грани
            'role': rol,
            'material': r['material'],
            'evidence': r['evidence'],
            'uverennost': r['uverennost'],
            'texture_required': bool(sv['texture_required']),
            'texture_source': sv['texture_source'],
            'tone_source': sv['tone_source'],
            'protected_from': zapret,
            'status': 'unknown' if r['material'] == 'unknown' else 'planned',
            'prichina': r['prichina'],
            'protivorechiya': r.get('protivorechiya', []),
            'grani': d.get('grani') if isinstance(d.get('grani'), int) else (sum(len(v) for v in d['grani'].values()) if isinstance(d.get('grani'), dict) else None),
        })
    ig, pg = hesh.get('input_granej'), hesh.get('pack_granej')
    sovp = None if (ig is None or pg is None) else (ig == pg)
    if sovp is False:      # индексы граней пака относятся к другой сетке, чем вход: детали по ним трогать нельзя
        for x in out:
            if x['pack_ids'] and x['status'] == 'planned':
                x['status'] = 'geometry_mismatch'
                x['prichina'] = ('пак деталей построен на сетке с %s гранями, а у входа %s: индексы граней не годятся' % (pg, ig))
    return {
        'product_id': hesh.get('product_id'),
        'input_sha256': hesh.get('input_sha256'),
        'pack_sha256': hesh.get('pack_sha256'),
        'rules_version': pr['version'],
        'nazvanie': karta.get('name') or karta.get('nazvanie'),
        'input_source': hesh.get('input_source'),
        'istochnik_koda': hesh.get('istochnik_koda'),
        'input_path': hesh.get('input_path'),
        'input_granej': ig,
        'pack_granej': pg,
        'pack_matches_input': sovp,
        'nazvanie_obrezano': _nazvanie_obrezano(karta.get('name') or karta.get('nazvanie')),
        'nehvatka': (['полное название карточки в наших данных не найдено: класс ткани и материалы из названия не прочесть'] if _nazvanie_obrezano(karta.get('name') or karta.get('nazvanie')) else []),
        'priznaki_izdeliya': _priznaki_izdeliya(karta) + _obivka_korpusnoj(karta, razobrat, bez_obivki, pr, any(x['role'] == 'fasad_obivka' for x in out)),
        'parts': out,
    }


def _nazvanie_obrezano(nazvanie):
    """название оборвано («… (Ткань:»): класс ткани и материалы из него не прочесть; нужен источник полного названия"""
    t = str(nazvanie or '').strip()
    return bool(t) and (t.count('(') > t.count(')') or t.endswith(':'))


def _priznaki_izdeliya(karta):
    """признаки изделия целиком, названные карточкой, но без привязки к детали пака: пока геометрию не нашёл другой этап, материалом детали не становятся.
    Сейчас — зеркала («(2 зеркала)» в названии, характеристика «Зеркало»): [{material, kolichestvo, istochnik, slovo}]"""
    out = []
    istochniki = [('название', karta.get('name') or karta.get('nazvanie') or '')]
    for imya, zn in (karta.get('params') or {}).items():
        istochniki.append(('характеристика «%s»' % imya, '%s %s' % (imya, zn)))
    for ist, tekst in istochniki:
        t = re.sub(r'зеркальн\w*\s+сборк\w*', '', _norm(tekst))      # «зеркальная сборка» — симметричная сборка мебели, не зеркало
        m = re.search(r'(\d+)\s*зеркал', t)
        if m or 'зеркал' in t:
            out.append({'material': 'mirror', 'kolichestvo': int(m.group(1)) if m else None, 'istochnik': ist, 'slovo': m.group(0) if m else 'зеркал'})
            break
    return out


def _obivka_korpusnoj(karta, razobrat, bez_obivki, pr, est_detal=False):
    """ткань в названии корпусного изделия (шкаф, стол…): деталью не становится (правило 67: у корпусных ткани нет), но не теряется — признак изделия
    с пометкой спора: «корпусная с обивкой» (слово владельца TG 1742–1750 «ткань в названии — обрабатывать» спорит со старым правилом; решает Астра)"""
    if not bez_obivki or razobrat is None:
        return []
    r = razobrat(karta.get('name') or karta.get('nazvanie') or '', None)
    if not (r and r.get('klass') and svojstva(r['klass'], pr)['semejstvo'] == 'fabric'):
        return []
    return [{'material': r['klass'], 'kolichestvo': None, 'istochnik': 'название', 'slovo': r.get('slovo'),
             'spor': None if est_detal else 'ткань в названии корпусной мебели, а поверхности фасада/обивки в паспорте нет (или класс ткани не подтверждён) — однотон'}]


def dobavit_zerkala(pasport, chasti, pravila=None, podtverzhdeno_chelovekom=False):
    """добавить в паспорт зеркальные детали, найденные геометрией (p21: острова UV/грани). chasti — список dict:
    {part_id, faces (dict меш→[грани] или None), uv_islands ([строки] или None), evidence ([строки]), uverennost, peresekaetsya_s ([part_id паспорта, чьи грани зеркало перекрывает])}.
    Правило: зеркало записывается, только если карточка называет зеркало (priznaki_izdeliya) либо человек подтвердил; грани зеркала вычитаются из перекрытых деталей
    (поле subtract у зеркала, зеркало сильнее металла: pravila['prioritet_peresecheniya']). Возвращает (паспорт, список отказов)."""
    pr = pravila or zagruzit_pravila()
    otkazy = []
    est = any(x.get('material') == 'mirror' for x in pasport.get('priznaki_izdeliya') or [])
    if not est and not podtverzhdeno_chelovekom:
        return pasport, ['%s: карточка не называет зеркало и человек не подтвердил — зеркалом не записываем (бракует только человек)' % c.get('part_id') for c in chasti]
    ids = {p['part_id'] for p in pasport['parts']}
    sv = svojstva('mirror', pr)
    for c in chasti:
        pid = str(c.get('part_id'))
        if pid in ids:
            otkazy.append('%s: part_id уже есть в паспорте' % pid)
            continue
        if not c.get('faces') and not c.get('uv_islands'):
            otkazy.append('%s: у зеркала нет ни граней, ни островов UV — геометрии нет' % pid)
            continue
        per = [str(x) for x in (c.get('peresekaetsya_s') or [])]
        if any(x not in ids for x in per):
            otkazy.append('%s: peresekaetsya_s называет детали, которых нет в паспорте' % pid)
            continue
        pasport['parts'].append({
            'part_id': pid, 'pack_ids': [], 'role': 'zerkalo', 'material': 'mirror',
            'evidence': (list(c.get('evidence') or []) + (['карточка называет зеркало: %s' % pasport['priznaki_izdeliya'][0]['slovo']] if est else [])
                         + (['зеркало подтвердил человек: %s' % (podtverzhdeno_chelovekom if isinstance(podtverzhdeno_chelovekom, str) else 'да')] if podtverzhdeno_chelovekom else [])),
            'uverennost': c.get('uverennost') if c.get('uverennost') in UVERENNOST else 'kosvenno',
            'texture_required': bool(sv['texture_required']), 'texture_source': sv['texture_source'], 'tone_source': sv['tone_source'],
            'protected_from': ['fabric', 'wood', 'leather'], 'status': 'planned', 'prichina': None, 'protivorechiya': [],
            'grani': None, 'faces': c.get('faces'), 'uv_islands': c.get('uv_islands'), 'subtract': per,
        })
        for q in pasport['parts']:         # ткань не наносится там, где есть зеркало: пересечение должно быть нулевым, иначе однотон и причина
            if q['part_id'] in per and svojstva(q['material'], pr)['semejstvo'] == 'fabric':
                su = svojstva('unknown', pr)
                q.update(material='unknown', status='unknown', uverennost='net', texture_required=bool(su['texture_required']), texture_source=su['texture_source'], tone_source=su['tone_source'],
                         prichina='поверхность пересекается с зеркалом %s: ткань не наносится, однотон' % pid)
        ids.add(pid)
    return pasport, otkazy


def proverit(pasport, pravila=None):
    """проверка паспорта без внешних библиотек: список ошибок (пустой — паспорт годен). Тот же набор правил, что в pasport-detalej.schema.json."""
    pr = pravila or zagruzit_pravila()
    er = []
    for k in ('product_id', 'input_sha256', 'pack_sha256', 'rules_version', 'parts'):
        if k not in pasport:
            er.append('нет поля %s' % k)
    if pasport.get('rules_version') != pr['version']:
        er.append('rules_version %r не %r' % (pasport.get('rules_version'), pr['version']))
    ids = set()
    for p in pasport.get('parts') or []:
        pid = p.get('part_id')
        if pid in ids:
            er.append('part_id %s повторён' % pid)
        ids.add(pid)
        for k in ('part_id', 'role', 'material', 'evidence', 'texture_required', 'texture_source', 'tone_source', 'protected_from', 'status'):
            if k not in p:
                er.append('%s: нет поля %s' % (pid, k))
        if p.get('status') not in STATUSY:
            er.append('%s: status %r' % (pid, p.get('status')))
        if p.get('texture_source') not in ('photo', 'library', 'pbr', 'keep'):
            er.append('%s: texture_source %r' % (pid, p.get('texture_source')))
        if p.get('tone_source') not in ('photo', 'material_preset', 'keep'):
            er.append('%s: tone_source %r' % (pid, p.get('tone_source')))
        if p.get('material') == 'unknown' and p.get('status') != 'unknown':
            er.append('%s: материал неизвестен, а status %r' % (pid, p.get('status')))
        if p.get('material') != 'unknown' and not p.get('evidence'):
            er.append('%s: материал %s без доказательства' % (pid, p.get('material')))
        sam = svojstva(p.get('material') or 'unknown', pr)['semejstvo']
        if sam in p.get('protected_from', []):
            er.append('%s: деталь защищена от собственного семейства %s' % (pid, sam))
        if p.get('uverennost') not in UVERENNOST:
            er.append('%s: uverennost %r' % (pid, p.get('uverennost')))
        if p.get('material') == 'mirror' and not (p.get('faces') or p.get('uv_islands')) and not p.get('pack_ids'):
            er.append('%s: зеркало без геометрии (ни pack_ids, ни faces, ни uv_islands)' % pid)
    for p in pasport.get('parts') or []:
        for s_ in p.get('subtract') or []:
            if s_ not in ids:
                er.append('%s: subtract называет несуществующую деталь %s' % (p.get('part_id'), s_))
            elif s_ == p.get('part_id'):
                er.append('%s: subtract называет саму деталь' % s_)
    return er


def zapisat(pasport, papka):
    """паспорт -> <папка>/<товар>.parts.json (единственное место записи); возвращает путь"""
    os.makedirs(papka, exist_ok=True)
    put = os.path.join(papka, '%s.parts.json' % pasport['product_id'])
    json.dump(pasport, open(put, 'w', encoding='utf-8'), ensure_ascii=False, indent=1, sort_keys=False)
    return put
