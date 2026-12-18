"""«Доработать» на этажах (план etazhi-dorabotka-01, T-20261208-23): проверка «вне рамки», разбор ответа, сборка версии листа.
Без сети и моделей: вместо нейросети и сборки листа — подмены."""
import copy
import io
import json
import shutil
import subprocess
import sys
import urllib.error
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'
OBRAZEC = Path(__file__).resolve().parents[1] / 'fixtures' / 'dorabotka-izmeneniya.json'
sys.path.insert(0, str(TOOLS))
import dorabotka_core as C  # noqa: E402
import dorabotka_izmeneniya as I  # noqa: E402
import dorabotka_worker as W  # noqa: E402

# две комнаты 4×3 м рядом; рамка — вокруг левой
RAMKA = {'x1': 0.5, 'y1': 0.0, 'x2': 3.0, 'y2': 2.5}


def stena(i, a, b):
    return {'id': i, 'from': a, 'to': b, 'px_from': [a[0] * 100 + 10, a[1] * 100 + 20], 'px_to': [b[0] * 100 + 10, b[1] * 100 + 20], 'thickness': 0.2}


def plan():
    return {'version': 1, 'name': 'План', 'units': 'm', 'sheet_view': 'flat', 'image_px': [900, 400], 'meta': {'notes': ''},
            'levels': [{'id': 'L0', 'height': 2.7,
                        'walls': [stena('top_l', [0, 0], [4, 0]), stena('mid', [4, 0], [4, 3]), stena('top_r', [4, 0], [8, 0]), stena('right', [8, 0], [8, 3])],
                        'openings': [{'id': 'win_l', 'wall': 'top_l', 'type': 'window', 'offset': 1.0, 'width': 1.0},
                                     {'id': 'win_r', 'wall': 'top_r', 'type': 'window', 'offset': 1.0, 'width': 1.0}],
                        'rooms': [{'id': 'r1', 'name': 'Спальня', 'polygon': [[0, 0], [4, 0], [4, 3], [0, 3]]},
                                  {'id': 'r2', 'name': 'Кухня', 'polygon': [[4, 0], [8, 0], [8, 3], [4, 3]]}],
                        'furniture': [{'id': 'f1', 'type': 'кровать', 'room': 'r1', 'center': [1.5, 1.5], 'size': [1.6, 2.0]},
                                      {'id': 'f2', 'type': 'стол', 'room': 'r2', 'center': [6.0, 1.5], 'size': [1.0, 0.8]}],
                        'stairs': []}]}


def chto(vne):
    return {(e['vid'], e['id'], e['chto']) for e in vne['elementy']}


def el(p, vid, ident, lv=0):
    return next(x for x in p['levels'][lv][vid] if x['id'] == ident)


def test_pravka_vnutri_ramki_i_zametki_ne_schitayutsya():
    b = plan()
    el(b, 'rooms', 'r1')['name'] = 'Кабинет'
    el(b, 'openings', 'win_l')['width'] = 1.2
    b['levels'][0]['furniture'] = [x for x in b['levels'][0]['furniture'] if x['id'] != 'f1']
    b['meta']['notes'] = 'доработка: переименовал'
    assert C.vne_ramki(plan(), b, RAMKA) == {'n': 0, 'elementy': []}


def test_izmenenie_propazha_i_dobavlenie_vne_ramki():
    b = plan()
    el(b, 'rooms', 'r2')['name'] = 'Гостиная'
    b['levels'][0]['furniture'] = [x for x in b['levels'][0]['furniture'] if x['id'] != 'f2']
    b['levels'][0]['walls'].append(stena('novaya', [6, 0], [6, 3]))
    el(b, 'walls', 'right')['to'] = [8, 3.1]
    b['levels'][0]['height'] = 3.0
    v = C.vne_ramki(plan(), b, RAMKA)
    assert chto(v) == {('rooms', 'r2', 'изменён'), ('furniture', 'f2', 'пропал'), ('walls', 'novaya', 'добавлен'),
                       ('walls', 'right', 'изменён'), ('level', 'height', 'изменён')}
    assert v['n'] == 5


def test_proyom_uehal_vmeste_so_stenoj_i_poryadok():
    b = plan()
    el(b, 'walls', 'top_r')['from'] = [4.3, 0]          # стена вне рамки сдвинута: запись проёма та же, а место другое
    b['levels'][0]['rooms'].reverse()
    v = chto(C.vne_ramki(plan(), b, RAMKA))
    assert ('walls', 'top_r', 'изменён') in v and ('openings', 'win_r', 'изменён') in v
    b2 = plan()
    b2['levels'][0]['walls'] = list(reversed(b2['levels'][0]['walls']))
    assert ('walls', 'walls', 'порядок') in chto(C.vne_ramki(plan(), b2, RAMKA))


def test_ves_plan_i_drugoj_etazh():
    a = plan()
    verh = copy.deepcopy(a['levels'][0])
    verh['id'] = 'L1'
    a['levels'].append(verh)
    b = copy.deepcopy(a)
    el(b, 'rooms', 'r1', 1)['name'] = 'Детская'         # та же точка, но другой этаж — вне рамки
    assert chto(C.vne_ramki(a, b, RAMKA)) == {('rooms', 'r1', 'изменён')}
    assert C.vne_ramki(a, b, RAMKA, 'L1')['n'] == 0
    assert C.vne_ramki(a, b, 'ves_plan')['n'] == 0
    with pytest.raises(C.PlanError):
        C.vne_ramki(a, b, RAMKA, 'L9')


def test_id_paneli_stranicy_svoditsya_k_etazhu_plana():
    # лист сотни 020 (18.12): страница шлёт id панели 'p0', в плане этаж 'L0' — отказ «нет этажа» до модели
    a = plan()
    assert C.uroven_ramki(a, 'p0') == 'L0'
    with pytest.raises(C.PlanError):                       # не id панели и не этаж — по-прежнему отказ (опечатка)
        C.uroven_ramki(a, 'L7')
    assert C.ramka_px(a, RAMKA, 'p0') == C.ramka_px(a, RAMKA, 'L0')
    assert C.vne_ramki(a, copy.deepcopy(a), RAMKA, 'p0')['n'] == 0
    verh = copy.deepcopy(a['levels'][0])
    verh['id'] = 'L1'
    a['levels'].append(verh)
    assert (C.uroven_ramki(a, 'p0'), C.uroven_ramki(a, 'p1'), C.uroven_ramki(a, 'L1')) == ('L0', 'L1', 'L1')
    for bad in ('p2', 'L9', ''):
        with pytest.raises(C.PlanError):
            C.uroven_ramki(a, bad)


def test_ramka_v_piksely():
    assert C.ramka_px(plan(), RAMKA) == [60, 20, 310, 270]
    p = plan()
    for w in p['levels'][0]['walls']:
        del w['px_from'], w['px_to']
    with pytest.raises(C.PlanError):
        C.ramka_px(p, RAMKA)


def test_razbor_i_proverka_otveta():
    raw = 'вот\n```json\n%s\n```\n' % json.dumps(plan(), ensure_ascii=False)
    assert C.extract_json(raw) == plan()
    C.validate_plan(plan(), 10**6)
    for plohoj in ('нет плана', '{"a": ', ''):
        with pytest.raises(C.PlanError):
            C.extract_json(plohoj)
    for lomka in (lambda p: p.pop('levels'), lambda p: el(p, 'openings', 'win_l').update(wall='net'),
                  lambda p: p['levels'][0]['walls'].append(stena('mid', [0, 0], [1, 1])), lambda p: el(p, 'rooms', 'r1').update(polygon=[[0, 0]])):
        p = plan()
        lomka(p)
        with pytest.raises(C.PlanError):
            C.validate_plan(p, 10**6)
    with pytest.raises(C.PlanError):
        C.validate_plan(plan(), 100)


def list_na_diske(tmp_path):
    from PIL import Image
    wd = tmp_path / 'rab' / 'e001-abc'
    opus = wd / 'etazhi' / 'run' / 'try-x1' / 'opus'
    opus.mkdir(parents=True)
    (opus / 'plan.json').write_text(json.dumps(plan(), ensure_ascii=False), encoding='utf-8')
    (opus / 'answer.txt').write_text('старый ответ', encoding='utf-8')
    (opus / 'guard.json').write_text('{}', encoding='utf-8')
    (opus / 'plan-clean.json').write_text('{}', encoding='utf-8')
    (wd / 'etazhi' / 'plans' / 'try-x1').mkdir(parents=True)
    Image.new('RGB', (900, 400), 'white').save(wd / 'etazhi' / 'plans' / 'try-x1' / 'plan.png')
    (wd / 'result.json').write_text('{"panels": []}', encoding='utf-8')
    R = dict(W.cfg(), stranicy={'str': str(tmp_path / 'rab')})
    return wd, R


def snimok(d):
    return {str(p.relative_to(d)): p.read_bytes() for p in d.rglob('*') if p.is_file()}


def test_sborka_versii_bez_seti(tmp_path):
    wd, R = list_na_diske(tmp_path)
    do = snimok(wd)
    novyj = plan()
    el(novyj, 'rooms', 'r1')['name'] = 'Кабинет'
    el(novyj, 'rooms', 'r2')['name'] = 'Гостиная'
    novyj['meta']['notes'] = 'доработка: назвал'
    vidno = {}

    def chitat(vdir, tekst, img, s_ramkoj):
        from PIL import Image
        vidno.update(tekst=tekst, razmer=Image.open(io.BytesIO(img)).size, ramka=s_ramkoj is not None and s_ramkoj != img)
        return '```json\n%s\n```' % json.dumps(novyj, ensure_ascii=False)

    def sborka(wd_new, srok):
        assert (W.opus_dir(wd_new) / 'plan.json').read_text(encoding='utf-8') == json.dumps(novyj, ensure_ascii=False)
        (wd_new / 'result.json').write_text('{"panels": [1]}', encoding='utf-8')
        return {'panels': [1]}

    z = {'id': 'z1', 'stranica': 'str', 'list': 'e001', 'baza': 1, 'oblast': RAMKA, 'tekst': 'это кабинет'}
    out = W.sdelat(z, R, tmp_path / 'dannye', chitat=chitat, sborka=sborka)
    assert out['versiya'] == 2 and out['zametki'] == 'доработка: назвал' and out['result'] == {'panels': [1]}
    assert out['bylo'] == {'plan': plan(), 'result': {'panels': []}}            # «Было» на экране — из того же, что и «Стало»
    assert chto(out['vne']) == {('rooms', 'r2', 'изменён')}                    # тронутое вне рамки — пометка, не отказ
    assert kratko(out['izmeneniya']) == [('podpis', 'izmeneno', True), ('podpis', 'izmeneno', False)]
    assert vidno['razmer'] == (900, 400) and vidno['ramka']
    assert '{W}' not in vidno['tekst'] and 'image_px: [900, 400]' in vidno['tekst']
    assert 'oblast_px: [60, 20, 310, 270]' in vidno['tekst'] and '"это кабинет"' in vidno['tekst'] and 'Режим доработки' in vidno['tekst']
    assert snimok(wd) == do                                                    # оригинал листа не тронут
    v2 = tmp_path / 'dannye' / 'str' / 'e001-abc' / 'v2'
    assert not (v2 / 'wd' / 'etazhi' / 'run' / 'try-x1' / 'opus' / 'plan-clean.json').exists()   # прежнее производное отодвинуто…
    assert (v2 / 'wd' / 'staroe-do-dorabotki' / 'opus' / 'plan-clean.json').exists()             # …а не удалено

    # «Доработать ещё»: поверх версии 2 — база берётся из неё, новая — v3
    z2 = dict(z, baza=2, oblast='ves_plan')
    out2 = W.sdelat(z2, R, tmp_path / 'dannye', chitat=lambda *a: json.dumps(novyj, ensure_ascii=False), sborka=sborka)
    assert out2['versiya'] == 3 and out2['vne']['n'] == 0
    assert out2['bylo'] == {'plan': novyj, 'result': {'panels': [1]}}
    with pytest.raises(W.Otkaz):
        W.sdelat(dict(z, baza=9), R, tmp_path / 'dannye', chitat=chitat, sborka=sborka)
    with pytest.raises(W.Otkaz):
        W.sdelat(dict(z, tekst='я' * (R['tekst_max'] + 1)), R, tmp_path / 'dannye', chitat=chitat, sborka=sborka)


@pytest.mark.parametrize('beda,ishod', [(W.Pozzhe('окно занято'), 'pozzhe'), (W.Otkaz('нет листа'), 'otkaz'), (RuntimeError('упало'), 'otkaz')])
def test_shag_otvechaet_sajtu(beda, ishod):
    posty = []

    def zapros(method, body=None):
        if method == 'GET':
            return {'zadanie': {'id': 'a', 'lease': 'l', 'stranica': 's', 'list': 'e1'}}
        posty.append(body)
        return {'ok': True}

    def delat(*_):
        raise beda
    assert W.shag({}, '.', zapros=zapros, delat=delat, zanyato=lambda: None) == ishod
    assert posty[0]['ishod'] == ishod and posty[0]['lease'] == 'l' and posty[0]['prichina']
    assert W.shag({}, '.', zapros=zapros, delat=delat, zanyato=lambda: 'окно 90 %') == 'ждём' and len(posty) == 1


def kratko(izm):
    return [(i['vid'], i['chto'], i['v_ramke']) for i in izm]


# ── список изменённого: по геометрии, не по id ──────────────────────────────────────────────────────────

def test_te_zhe_veshchi_pod_drugimi_id_ne_izmenenie():
    b = plan()
    lv = b['levels'][0]
    for vid in ('walls', 'openings', 'rooms', 'furniture'):
        for x in lv[vid]:
            if vid == 'openings':
                x['wall'] += '_2'
            x['id'] += '_2'
        lv[vid].reverse()
    el(b, 'walls', 'mid_2')['to'] = [4.02, 3]                          # ближе 5 см — та же точка
    el(b, 'rooms', 'r1_2')['polygon'] = [[4, 3], [0, 3], [0, 0], [2, 0], [4, 0]]   # другое начало обхода и точка посреди стороны
    assert I.izmeneniya(plan(), b, RAMKA) == []
    assert C.vne_ramki(plan(), b, RAMKA)['n'] > 0                      # строгая сверка по id это видит — человеку не показываем


def test_rezka_i_skleivanie_sten_ne_izmenenie():
    a, b = plan(), plan()
    b['levels'][0]['walls'] = [x for x in b['levels'][0]['walls'] if x['id'] != 'top_r']
    b['levels'][0]['walls'] += [stena('r1', [4, 0], [6, 0]), stena('r2', [6, 0], [8, 0])]
    b['levels'][0]['openings'][1].update(wall='r1')                    # окно осталось на месте — на первом куске
    assert I.izmeneniya(a, b, RAMKA) == [] and I.izmeneniya(b, a, RAMKA) == []


def test_dver_pri_razvorote_steny_ta_zhe_a_drugaya_storona_net():
    a = plan()
    a['levels'][0]['openings'][1] = {'id': 'd', 'wall': 'top_r', 'type': 'door', 'offset': 1.0, 'width': 1.0, 'hinge': 'start', 'opens_to': 'left'}
    b = copy.deepcopy(a)
    el(b, 'walls', 'top_r').update({'from': [8, 0], 'to': [4, 0]})
    el(b, 'openings', 'd').update(offset=2.0, hinge='end', opens_to='right')
    assert I.izmeneniya(a, b, RAMKA) == []
    el(b, 'openings', 'd').update(opens_to='left')
    assert kratko(I.izmeneniya(a, b, RAMKA)) == [('proem', 'izmeneno', False)]


def stalo_dlya_spiska():
    """Правки разных видов: часть касается рамки (левая комната), часть — нет."""
    b = plan()
    lv = b['levels'][0]
    el(b, 'rooms', 'r1')['name'] = 'Кабинет'
    el(b, 'openings', 'win_l')['width'] = 1.4
    el(b, 'walls', 'right')['to'] = [8, 2.0]
    el(b, 'rooms', 'r2')['area'] = 12.4
    lv['furniture'] = [x for x in lv['furniture'] if x['id'] != 'f2']
    lv['walls'].append(stena('novaya', [6, 1], [6, 3]))
    return b


def test_spisok_izmenennogo():
    izm = I.izmeneniya(plan(), stalo_dlya_spiska(), RAMKA)
    assert sorted(kratko(izm)) == sorted([
        ('podpis', 'izmeneno', True), ('proem', 'izmeneno', True), ('stena', 'izmeneno', False), ('stena', 'dobavleno', False),
        ('ploshchad', 'izmeneno', False), ('mebel', 'udaleno', False)])
    po = {(i['vid'], i['chto']): i for i in izm}
    assert po['proem', 'izmeneno']['bylo'] == [[1.0, 0.0], [2.0, 0.0]] and po['proem', 'izmeneno']['stalo'] == [[1.0, 0.0], [2.4, 0.0]]
    assert po['stena', 'izmeneno']['stalo'] == [[8.0, 0.0], [8.0, 2.0]]
    assert po['stena', 'dobavleno']['bylo'] is None and po['mebel', 'udaleno']['stalo'] is None
    assert len(po['mebel', 'udaleno']['bylo']) == 4 and len(po['podpis', 'izmeneno']['stalo']) == 4
    # та же форма разбирается контрактом сайта (tests/unit/etazhi-dorabotka.test.ts читает этот файл)
    assert izm == json.loads(OBRAZEC.read_text(encoding='utf-8'))


def test_spisok_ves_plan_drugoj_etazh_i_novyj_etazh():
    assert all(i['v_ramke'] for i in I.izmeneniya(plan(), stalo_dlya_spiska(), 'ves_plan'))
    a = plan()
    verh = copy.deepcopy(a['levels'][0])
    verh['id'] = 'L1'
    a['levels'].append(verh)
    b = copy.deepcopy(a)
    el(b, 'rooms', 'r1', 1)['name'] = 'Детская'
    assert kratko(I.izmeneniya(a, b, RAMKA)) == [('podpis', 'izmeneno', False)]
    assert kratko(I.izmeneniya(a, b, RAMKA, 'L1')) == [('podpis', 'izmeneno', True)]
    propal = I.izmeneniya(a, plan(), RAMKA)
    assert propal and {(i['uroven'], i['chto'], i['v_ramke']) for i in propal} == {('L1', 'udaleno', False)}


@pytest.mark.parametrize('kod,ishody', [(409, ['gotovo']), (400, ['gotovo', 'otkaz'])])
def test_sajt_ne_prinyal_otvet(kod, ishody):
    posty = []

    def zapros(method, body=None):
        if method == 'GET':
            return {'zadanie': {'id': 'a', 'lease': 'l', 'stranica': 's', 'list': 'e1'}}
        posty.append(body['ishod'])
        if body['ishod'] == 'gotovo':
            raise urllib.error.HTTPError('u', kod, 'x', None, None)
        return {'ok': True}

    r = W.shag({}, '.', zapros=zapros, delat=lambda *_: {'izmeneniya': []}, zanyato=lambda: None)
    assert posty == ishody and r == ('otbrosheno' if kod == 409 else 'otkaz')


def test_vyklyucheno_po_umolchaniyu(monkeypatch, capsys):
    monkeypatch.delenv('ETAZHI_DORABOTKA', raising=False)
    monkeypatch.setattr(W, 'api', lambda *a, **k: pytest.fail('выключенный воркер пошёл на сайт'))
    assert W.main(['--odin-raz']) == 0
    assert 'выключено' in capsys.readouterr().out


def podstavnoj_agent(monkeypatch, tmp_path, chisla=(0, 0, 0, 0)):
    """Настоящий opus_agent (preflight, one, ворота лимита), подменены только программа claude и счётчик."""
    import opus_agent as AG
    for k in ('A', 'OUT', 'EFFORT', 'TIMEOUT', 'sleep'):
        monkeypatch.setattr(AG, k, getattr(AG, k))
    monkeypatch.setattr(AG, 'STATE', {'version': None, 'removed': [], 'preflight': None})
    monkeypatch.setattr(AG, 'KUSKI', {})
    monkeypatch.setattr(AG, 'CWD', str(tmp_path / 'cwd'))
    monkeypatch.setattr(AG, 'find_claude', lambda: '/bin/true')
    monkeypatch.setattr(AG, 'limit_numbers', lambda: chisla)
    for k in ('OPUS_AGENT_FIVE_PAUSE', 'OPUS_AGENT_WEEK_ALLOW', 'OPUS_AGENT_WEEK_HARD'):
        monkeypatch.delenv(k, raising=False)
    vyzovy = []

    def run(cmd, msg, env):
        vyzovy.append((cmd, msg['message']['content']))
        sobytiya = [{'type': 'system', 'subtype': 'init', 'apiKeySource': 'none'},
                    {'type': 'result', 'is_error': False, 'result': 'ответ', 'stop_reason': 'end_turn', 'usage': {'input_tokens': 10, 'output_tokens': 5}}]
        return subprocess.CompletedProcess(cmd, 0, '\n'.join(json.dumps(x) for x in sobytiya), '')
    monkeypatch.setattr(AG, '_run', run)
    return AG, vyzovy


def test_vyzov_opus_tot_zhe_chto_u_try(monkeypatch, tmp_path):
    AG, vyzovy = podstavnoj_agent(monkeypatch, tmp_path)
    assert W.sprosit_opus(tmp_path / 'v2', 'задание', b'list', b'ramka', W.cfg()) == 'ответ'
    cmd, content = vyzovy[-1]
    assert cmd[cmd.index('--model') + 1] == 'claude-opus-5-5' and cmd[cmd.index('--effort') + 1] == 'medium'
    assert [x['type'] for x in content] == ['text', 'image', 'text', 'image'] and content[0]['text'] == 'задание'
    assert AG.TIMEOUT == W.cfg()['srok_popytki_s']
    assert W.sprosit_opus(tmp_path / 'v3', 'весь план', b'list', None, W.cfg()) == 'ответ'
    assert [x['type'] for x in vyzovy[-1][1]] == ['text', 'image']                 # рамка прошлого задания не прилипла


@pytest.mark.parametrize('chisla', [(99, 4_000_000_000, 0, 0), (0, 0, 99, 4_000_000_000)])
def test_limit_podpiski_znachit_pozzhe(monkeypatch, tmp_path, chisla):
    _AG, vyzovy = podstavnoj_agent(monkeypatch, tmp_path, chisla)
    assert W.okno_zanyato()
    with pytest.raises(W.Pozzhe):
        W.sprosit_opus(tmp_path / 'v2', 'задание', b'list', None, W.cfg())
    assert len(vyzovy) == 1                                                        # только контрольный вызов, лист не читали


def test_svobodnyj_limit(monkeypatch, tmp_path):
    podstavnoj_agent(monkeypatch, tmp_path)
    assert W.okno_zanyato() is None


def test_sborka_ne_mozhet_pozvat_model():
    env = W.env_sborki({'TRIAL_ETAZHI_SNAP': '/x', 'no_proxy': '*', 'PATH': '/bin'})
    assert env['OPUS_AGENT_CLAUDE'] == '/bin/false' and env['https_proxy'] == 'http://127.0.0.1:9'
    assert 'TRIAL_ETAZHI_SNAP' not in env and 'no_proxy' not in env


def test_sborka_stanovitsya_v_ochered_kak_chelovek_zhdyot():
    """Человек ждёт у кнопки: сборка идёт в общую очередь тяжёлого с классом 1 (как загрузка тура /try), а не за мешами и тестами (проба 11.12: e003 простояла 15 мин)."""
    assert W.env_sborki({'HEAVY_SLOT_PRIO': '0'})['HEAVY_SLOT_PRIO'] == '1'


# ── план версии 1 на сайт (T-20261210-p-dorabotka): воркер кладёт в своём конвейере, сайт папок пачки не видит ──────────────

PANELI = {'panels': [{'id': 'p0', 'rooms': [{'id': 'r1'}]}]}


def list_s_planom(tmp_path, imya='e001-abc', result=None):
    """Лист на диске + result.json со сборкой (у `list_na_diske` панелей нет)."""
    wd, R = list_na_diske(tmp_path)
    if imya != wd.name:
        wd = wd.rename(wd.parent / imya)
    (wd / 'result.json').write_text(json.dumps(PANELI if result is None else result), encoding='utf-8')
    return wd, R


def test_plan1_lista_plan_i_sborka_kak_est(tmp_path):
    wd, _ = list_s_planom(tmp_path)
    p1 = W.plan1_lista(wd)
    assert p1 == {'plan': plan(), 'result': PANELI}


@pytest.mark.parametrize('result', [{'panels': []}, {}, [1]])
def test_plan1_lista_bez_panelej_none(tmp_path, result):
    wd, _ = list_s_planom(tmp_path, result=result)
    assert W.plan1_lista(wd) is None


def test_plan1_lista_net_fajlov_none(tmp_path):
    wd, _ = list_s_planom(tmp_path)
    (wd / 'result.json').unlink()
    assert W.plan1_lista(wd) is None
    assert W.plan1_lista(tmp_path / 'net-takoj') is None


def fake_sajt(est=(), otkaz=None):
    zvali = []

    def zapros(method, body=None, put=''):
        zvali.append((method, put, body))
        if method == 'GET':
            return {'ok': True, 'est': list(est)}
        if otkaz and body['list'] in otkaz:
            raise urllib.error.HTTPError('u', otkaz[body['list']], 'x', None, None)
        return {'ok': True}
    return zapros, zvali


def test_vylozhit_plan1_tolko_nedostayushchie_i_godnye(tmp_path):
    wd, R = list_s_planom(tmp_path)
    rab = wd.parent
    for imya in ('e002-abc', 'e003-abc'):
        shutil.copytree(wd, rab / imya)
    pustoj = rab / 'e004-bez-panelej'
    shutil.copytree(wd, pustoj)
    (pustoj / 'result.json').write_text('{"panels": []}', encoding='utf-8')
    shutil.copytree(wd, rab / 'BadName')                     # имя не по контракту сайта — не посылаем
    (rab / 'ne-papka.txt').write_text('x', encoding='utf-8')
    do = snimok(rab)
    zapros, zvali = fake_sajt(est=['e002-abc'])
    itog = W.vylozhit_plan1(R, zapros=zapros)
    assert itog == {'polozheno': 2, 'propuscheno': 2}
    assert zvali[0] == ('GET', '/plan1?stranica=str', None)
    posty = [(put, b['stranica'], b['list']) for m, put, b in zvali if m == 'POST']
    assert posty == [('/plan1', 'str', 'e001-abc'), ('/plan1', 'str', 'e003-abc')]
    assert set(zvali[1][2]) == {'stranica', 'list', 'plan', 'result'} and zvali[1][2]['result'] == PANELI
    assert snimok(rab) == do                                # папки пачки не изменены


def test_vylozhit_plan1_otkaz_sajta_po_listu_ne_ostanavlivaet(tmp_path):
    wd, R = list_s_planom(tmp_path)
    shutil.copytree(wd, wd.parent / 'e002-abc')
    zapros, zvali = fake_sajt(otkaz={'e001-abc': 400})
    assert W.vylozhit_plan1(R, zapros=zapros) == {'polozheno': 1, 'propuscheno': 1}
    assert [b['list'] for m, _, b in zvali if m == 'POST'] == ['e001-abc', 'e002-abc']
    zapros, _ = fake_sajt(otkaz={'e001-abc': 500})
    with pytest.raises(urllib.error.HTTPError):               # сбой сайта (не отказ по форме) — наружу, цикл воркера подождёт
        W.vylozhit_plan1(R, zapros=zapros)


def test_vylozhit_plan1_net_papki_stranicy_nichego_ne_zovet(tmp_path):
    zapros, zvali = fake_sajt()
    assert W.vylozhit_plan1({'stranicy': {'str': str(tmp_path / 'net')}}, zapros=zapros) == {'polozheno': 0, 'propuscheno': 0}
    assert zvali == []


def test_promt_pravki_polnyj():
    t = W.sobrat_prompt()
    for kusok in ('## 0. Режим доработки', '## 8.', '{W}', '{H}', 'px_from', 'oblast_px', 'ves_plan'):
        assert kusok in t, kusok


def test_promt_pravki_razdely_1_8_iz_aktivnogo_opus():
    """Владелец TG 6492: основной промпт — один на все прогоны; у правки рамкой своей копии разделов 1–8 нет."""
    import prompty_aktivnye as PA
    osnova = PA.bajty('opus').decode('utf-8')
    t = W.sobrat_prompt()
    assert t.endswith(osnova[osnova.find('\n## 1.'):])                      # разделы 1–8 — побайтно активного
    assert t.index('## 0. Режим доработки') < t.index('## 1.') and t.startswith(osnova.split('\n\n')[0])
    assert 'Дано одно изображение' not in t                                  # при правке изображений два: лист и копия с рамкой
    assert t.count('## 0.') == 1 and t.count('## 1.') == 1
