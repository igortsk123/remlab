"""Толщина по пикселям при ВКЛ — СКВОЗЬ `try_etazhi.build_result` (T-20261130-tolshchina-po-pikselyam, условие директора router 30.11 перед включением):
поля `thickness_px*` у стен и `tolshchina_lista` в корне `plan-clean.json` не роняют переходник, итог проходит схему контракта `trial-result`,
итог не меняется (переходник читает только `thickness` агента), а в Planwalk («Посмотреть в 3D», строгая схема) эти поля не уходят.
Лист, привязка, план — синтетика `tolshchina_sintez` (листов в репозитории нет); переходник — тот же `plan_to_result.py`, что кладут в снимок."""
import csv
import json
import os
import re
import shutil
import sys
from pathlib import Path

import cv2
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = Path(HERE).resolve().parents[1]
sys.path.insert(0, HERE)
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import pipeline  # noqa: E402,F401 — `pipeline` листа ДО остальных (одноимённый tools/scout/pipeline.py исполняет прогон при импорте)
import plan_edits as PE  # noqa: E402
import test_pipeline as TPL  # noqa: E402 — check() и SCHEMA: выгрузка контракта tests/fixtures/trial-result.schema.json
import test_tolshchina as TT  # noqa: E402
import try_etazhi as TE  # noqa: E402
import worker as wk  # noqa: E402

PLANWALK = ROOT / 'public' / 'vendor' / 'planwalk' / 'planwalk.html'
JOB = 'JOB'


def _plan():
    plan, g, fit = TT._list('zalivka', TT.TRUTH)
    plan.update(version=1, name='skvoz', meta={'source': 'image'})
    plan['levels'][0]['rooms'] = [
        {'id': 'r1', 'name': 'Комната 1', 'polygon': [[0, 0], [300, 0], [300, 400], [0, 400]]},
        {'id': 'r2', 'name': 'Комната 2', 'polygon': [[300, 0], [600, 0], [600, 400], [300, 400]]},
    ]
    return plan, g, fit


def _build(tmp_path, monkeypatch, vkl):
    """Папка задания как после агента (opus/plan-clean.json, guard.json, overlay/{fit.json,walls.csv}, лист) → build_result. → (результат, plan-clean.json)."""
    plan, g, fit = _plan()
    sid = 'try-' + JOB
    snap = tmp_path / 'snap'
    snap.mkdir()
    shutil.copy(ROOT / 'tools' / 'floorplan' / 'etazhi' / 'plan_to_result.py', snap / 'plan_to_result.py')
    opus = tmp_path / 'etazhi' / 'run' / sid / 'opus'
    (opus / 'overlay').mkdir(parents=True)
    (opus / 'plan-clean.json').write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
    (opus / 'guard.json').write_text(json.dumps({'исход': 'готово'}, ensure_ascii=False), encoding='utf-8')
    fit['sheet_px'] = [int(g.shape[1]), int(g.shape[0])]
    (opus / 'overlay' / 'fit.json').write_text(json.dumps(fit), encoding='utf-8')
    with (opus / 'overlay' / 'walls.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['стена', 'длина_px', 'доля_на_чернилах', 'класс'])
        for x in plan['levels'][0]['walls']:
            w.writerow([x['id'], 100, 1.0, 'на линии'])
    sheet = tmp_path / 'sheet.png'
    cv2.imwrite(str(sheet), g)
    sw = tmp_path / 'steny.json'
    sw.write_text(json.dumps({'tolshchina_po_pikselyam': vkl}), encoding='utf-8')
    monkeypatch.setattr(TE, 'STENY_RULES', sw)
    ctx = TE.Ctx(tmp_path, {'dir': str(snap), 'name': 'snap-test', 'sums_sha': 'a' * 64, 'date': '2026-11-30'}, JOB, sheet, '', None, 60.0, sys.executable)
    res = TE.build_result(ctx, TE.collect(ctx), None)
    return res, json.loads((opus / 'plan-clean.json').read_text(encoding='utf-8'))


def test_vkl_skvoz_build_result_itog_po_kontraktu(tmp_path, monkeypatch):
    """ВКЛ: поля в плане есть, переходник отработал, итог проходит схему trial-result (та же сверка, что у pipeline) и ручную проверку переходника."""
    res, plan = _build(tmp_path, monkeypatch, True)
    ws = plan['levels'][0]['walls']
    assert all(w.get('thickness_px_ok') is True for w in ws) and plan['tolshchina_lista']['exterior'] == pytest.approx(0.30, abs=0.02), plan
    assert TPL.check(TPL.SCHEMA, res) == [], TPL.check(TPL.SCHEMA, res)[:5]
    import plan_to_result
    assert plan_to_result.check_result(res) == []
    assert res['panels'] and res['panels'][0]['walls'] and res['panels'][0]['rooms']


def test_vkl_ne_menyaet_itog(tmp_path, monkeypatch):
    """Итог (панели, масштаб, флаги) при ВКЛ тот же, что при ВЫКЛ: переходник и страница читают `thickness` агента, не `thickness_px*` (это работа А3)."""
    (tmp_path / 'vykl').mkdir()
    (tmp_path / 'vkl').mkdir()
    a, pa = _build(tmp_path / 'vykl', monkeypatch, False)
    b, pb = _build(tmp_path / 'vkl', monkeypatch, True)
    assert not any('thickness_px' in w for w in pa['levels'][0]['walls']) and 'tolshchina_lista' not in pa      # ВЫКЛ — ничего не пишет
    no_axes = lambda panels: [{k: v for k, v in p.items() if k != 'wallAxes'} for p in panels]      # noqa: E731 — оси стен для А3 сравниваем отдельно
    for k in ('scale', 'units', 'version'):
        assert json.dumps(a[k], sort_keys=True) == json.dumps(b[k], sort_keys=True), k
    assert json.dumps(no_axes(a['panels']), sort_keys=True) == json.dumps(no_axes(b['panels']), sort_keys=True), 'panels'
    # А3 (T-20261130-kosye-steny-3d): оси стен несут толщину по пикселям (`tp`, `ok`) только при ВКЛ; остальное в осях — то же, `t` — агента
    strip = lambda axes: [{k: v for k, v in x.items() if k not in ('tp', 'ok')} for x in axes]      # noqa: E731
    for pa_, pb_ in zip(a['panels'], b['panels']):
        assert strip(pa_['wallAxes']) == strip(pb_['wallAxes'])
        assert not any('tp' in x or 'ok' in x for x in pa_['wallAxes']) and any('tp' in x for x in pb_['wallAxes'])
    assert a['flags'] == b['flags']
    assert [w['thickness'] for w in pa['levels'][0]['walls']] == [w['thickness'] for w in pb['levels'][0]['walls']]      # агент цел


def _planwalk_keys():
    """Допустимые ключи plan.v1 из строгой схемы просмотрщика (`additionalProperties:!1`): {корень, этаж, стена, проём, комната: [ключи]}."""
    t = PLANWALK.read_text(encoding='utf-8')

    def block(i):
        d = 0
        for j in range(i, len(t)):
            d += (t[j] == '{') - (t[j] == '}')
            if d == 0:
                return t[i:j + 1]
        raise ValueError('скобки схемы Planwalk не сошлись')

    def top(obj):
        keys, d, i = [], 0, 0
        while i < len(obj):
            c = obj[i]
            if c == '"':
                i = obj.index('"', i + 1) + 1
                continue
            if c in '{[':
                d += 1
            elif c in '}]':
                d -= 1
            elif d == 1 and obj[i - 1] in '{,':
                m = re.match(r'[A-Za-z_][A-Za-z0-9_]*(?=:)', obj[i:])
                if m:
                    keys.append(m.group(0))
                    i += len(m.group(0))
                    continue
            i += 1
        return keys

    out = {}
    for name in ('wall', 'opening', 'room', 'level'):
        m = re.search(r'(?<![A-Za-z_$])%s:\{type:"object"' % name, t)
        assert m, f'в planwalk.html не нашёл схему «{name}» — формат вендорного файла изменился, поправь разбор'
        b = block(m.start() + len(name) + 1)
        k = b.index('properties:{')
        assert 'additionalProperties:!1' in b[:k], name
        out[name] = top(block(m.start() + len(name) + 1 + k + len('properties:')))
    m = re.search(r'additionalProperties:!1,properties:\{version:\{const:1\}', t)
    assert m, 'в planwalk.html не нашёл схему корня плана'
    out['root'] = top(block(m.start() + len('additionalProperties:!1,properties:')))
    return out


def test_razbor_shemy_planwalk_nahodit_klyuchi():
    """Страховка разбора: у стены есть from/to/thickness, у корня levels — иначе тест ниже проверял бы пустоту."""
    k = _planwalk_keys()
    assert {'id', 'from', 'to', 'thickness', 'kind'} <= set(k['wall']) and {'version', 'levels', 'units'} <= set(k['root']), k


def test_plan_dlya_prosmotrshchika_bez_sluzhebnyh_poley(tmp_path, monkeypatch):
    """После ВКЛ в plan-clean.json лишние для Planwalk ключи ЕСТЬ; `ubrat_sluzhebnoe` убирает их, остальное побайтно; ключи плана ⊆ схема просмотрщика."""
    _, plan = _build(tmp_path, monkeypatch, True)
    pw = _planwalk_keys()

    def lishnie(p):
        out = [('root', k) for k in p if k not in pw['root']]
        for lv in p['levels']:
            out += [('level', k) for k in lv if k not in pw['level']]
            for kind, key in (('wall', 'walls'), ('opening', 'openings'), ('room', 'rooms')):
                out += [(kind, k) for x in lv.get(key) or [] for k in x if k not in pw[kind]]
        return sorted(set(out))

    assert lishnie(plan) == [('root', 'tolshchina_lista'), ('wall', 'thickness_px'), ('wall', 'thickness_px_n'), ('wall', 'thickness_px_ok'),
                             ('wall', 'thickness_px_vid')], lishnie(plan)
    snimok = json.dumps(plan, sort_keys=True)
    chist = PE.ubrat_sluzhebnoe(plan)
    assert json.dumps(plan, sort_keys=True) == snimok                                                 # исходный объект не тронут
    assert lishnie(chist) == [], lishnie(chist)
    ws0, ws1 = plan['levels'][0]['walls'], chist['levels'][0]['walls']
    assert [(w['id'], w['from'], w['to'], w['kind'], w['thickness']) for w in ws0] == [(w['id'], w['from'], w['to'], w['kind'], w['thickness']) for w in ws1]
    assert chist['levels'][0]['rooms'] == plan['levels'][0]['rooms'] and chist['levels'][0]['openings'] == plan['levels'][0]['openings']


def test_voker_shlet_plan_bez_sluzhebnyh_poley(tmp_path, monkeypatch):
    """Воркер (`send_plan` → `_plan_out`) отправляет на сервер план без `thickness_px*` и `tolshchina_lista`; файл на диске цел."""
    (tmp_path / 'run').mkdir()
    _, plan = _build(tmp_path / 'run', monkeypatch, True)
    w = wk.Worker(wk.Cfg(base=tmp_path), api=object())
    got = []
    w._post = lambda path, body, tries=5: got.append((path, body)) or 200
    wd = tmp_path / 'run'
    assert w.send_plan(JOB, wd) is True
    sent = got[0][1]['plan']
    assert 'tolshchina_lista' not in sent
    assert not [k for x in sent['levels'][0]['walls'] for k in x if k.startswith('thickness_px')]
    assert [x['thickness'] for x in sent['levels'][0]['walls']] == [x['thickness'] for x in plan['levels'][0]['walls']]
    assert 'tolshchina_lista' in json.loads(w.plan_file(wd, JOB).read_text(encoding='utf-8'))
