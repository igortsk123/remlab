"""Фото комнат тура этажей заранее (T-20261209-04 п.3; `tools/floorplan/etazhi/render_foto.py`, правила `rules/render-foto.json`).
Без сети, машины рендера и данных DEV (CI, job planner): проверяется то, что шаг делает сам, — отбор комнат, адрес фото, номер задания, выключатель, копирование кадров.
  + комната с предметами получает `photo_ok`, пустая — нет; адрес фото страницы этажей переписан по правилу, чужой адрес и ключ без правила — не тронуты; исходные данные не меняются;
  + номер задания — 22 знака алфавита SPOOL, один и тот же при повторе, разный у разных листов;
  + `enabled=0` — шаг сразу выходит, не трогает ни службу кадров, ни машину;
  + копирование: ключ кадра — из записей службы по отпечатку сцены (последняя готовая побеждает); оба кадра есть — в манифесте; нет кадра, записи или задание не готово — «не дождались»; пропуск с причиной сохраняется;
  − выключатель выключен, а шаг что-то ставит; пустая комната получила фото; переписан чужой адрес."""
import copy
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import render_foto as RF  # noqa: E402

RULES = json.loads((ROOT / 'tools' / 'floorplan' / 'etazhi' / 'rules' / 'render-foto.json').read_text(encoding='utf-8'))
PREF = next(iter(RULES['img_remap']))


@pytest.fixture(autouse=True)
def _chistyj_import(monkeypatch):
    """Z87-n3 шаг 7 (директор): `RF.main`, сторож камер и заказ добавляют в `sys.path` папки scout (`render_gpu`, `salad`, `cycles_probe`) и оставляют в `sys.modules` их модули —
    `salad/pipeline.py` заслонял `tools/floorplan/pipeline.py`, и test_povtor_zapisi в одном запуске падал («module pipeline has no attribute prepare»; CI гоняет папку целиком).
    Каждый тест получает копию `sys.path`; модули, загруженные из `tools/scout` внутри теста, после него выгружаются (те, что были до теста — например `render_tour` — остаются)."""
    monkeypatch.setattr(sys, 'path', list(sys.path))
    before = set(sys.modules)
    yield
    scout = str(ROOT / 'tools' / 'scout')
    for k in set(sys.modules) - before:
        f = getattr(sys.modules.get(k), '__file__', None) or ''
        if f.startswith(scout) or f.replace('/render_gpu/../', '/').startswith(scout):
            sys.modules.pop(k, None)

DATA = {
    'apartment_rooms': [{'id': 'living', 'photo_ok': False}, {'id': 'hall-1', 'photo_ok': False}, {'id': 'other-1', 'photo_ok': True}],
    'variants': [
        {'id': 'opus-living', 'room_id': 'living', 'items': [{'role': 'диван', 'sku': {'sid': 's1', 'img': PREF + 'aa.jpg', 'img_art': 'img/bb.jpg'}}], 'decor': [{'sku': {'img': PREF + 'cc.jpg'}}]},
        {'id': 'opus-hall-1', 'room_id': 'hall-1', 'items': [{'role': 'шкаф', 'sku': {'pid': 'p1:x', 'img': '/other/zz.jpg'}}]},
        {'id': 'opus-other-1', 'room_id': 'other-1', 'items': []},
    ],
}
PARA = [{'name': 'C1', 'x': 100, 'y': 100, 'rot': 0, 'fov': 60}, {'name': 'C2', 'x': 200, 'y': 100, 'rot': 90, 'fov': 60}]
for _v in DATA['variants']:       # как у сотни и перевыпуска: пара ракурсов в данных есть (Z87)
    _v['cams'] = copy.deepcopy(PARA)


def test_prepare_photo_ok_tolko_obstavlennym():
    data, have = RF.prepare(DATA, RULES)
    ok = {r['id']: r['photo_ok'] for r in data['apartment_rooms']}
    assert ok == {'living': True, 'hall-1': True, 'other-1': False}      # пустая комната (даже с photo_ok в данных) — без фото
    assert have == {'living', 'hall-1'}


def test_prepare_adres_foto_perepisan_po_pravilu_chuzhoj_ne_tronut_ishodnik_cel():
    src = copy.deepcopy(DATA)
    data, _ = RF.prepare(src, RULES)
    liv = data['variants'][0]
    assert liv['items'][0]['sku']['img'] == RULES['img_remap'][PREF] + 'aa.jpg'
    assert liv['decor'][0]['sku']['img'] == RULES['img_remap'][PREF] + 'cc.jpg'
    assert liv['items'][0]['sku']['img_art'] == 'img/bb.jpg'              # уже общий адрес — как был
    assert data['variants'][1]['items'][0]['sku']['img'] == '/other/zz.jpg'
    assert src == DATA                                                    # данные листа не меняются
    data2, _ = RF.prepare(src, {**RULES, 'img_remap': {}})
    assert data2['variants'][0]['items'][0]['sku']['img'] == PREF + 'aa.jpg'   # нет правила — адрес прежний


def test_prepare_adres_stranicy_sotni_otnositelnyj_perepisan():
    # данные листов сотни пишут фото товара относительно страницы («../dimg/…») — без этой строки правила комната с таким товаром кадра не получала (T-20261214)
    src = {'apartment_rooms': [{'id': 'living'}], 'variants': [{'id': 'v', 'room_id': 'living', 'items': [{'role': 'диван', 'sku': {'sid': 's1', 'img': '../dimg/aa.jpg'}}]}]}
    data, _ = RF.prepare(src, RULES)
    assert data['variants'][0]['items'][0]['sku']['img'] == 'img/aa.jpg'


def test_reestr_stranicy_kadry_komnaty_po_variantu():
    data = {'variants': [{'id': 'v1', 'room_id': 'hall-1', 'style': 'сканди', 'title': 'Сканди'}]}
    rec = {'frames': {'v1': {'key': 'k', 'C1': 'e001/v1-C1.jpg', 'C2': 'e001/v1-C2.jpg'}}, 'skip': {}, 'missing': ['v2']}
    r = RF.reestr_stranicy(data, rec)['shots']
    assert len(r) == 1 and (r[0]['room_id'], r[0]['variant_id'], r[0]['quality'], r[0]['prebuilt']) == ('hall-1', 'v1', 'render', True)
    assert [(s['camera'], s['url']) for s in r[0]['shots']] == [('C1', 'foto/e001/v1-C1.jpg'), ('C2', 'foto/e001/v1-C2.jpg')]
    assert RF.reestr_stranicy(data, {'frames': {}}) == {'shots': []}


def test_jid_alfavit_spool_stabilen_i_razlichen():
    a, b = RF.jid_of('e001-01942f62'), RF.jid_of('e002-044ee918')
    assert re.fullmatch(r'[A-Za-z0-9_-]{22}', a) and a == RF.jid_of('e001-01942f62') and a != b


def test_vyklyuchatel_enabled_0_nichego_ne_delaet(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv('ETAZHI_FOTO_OUT', str(tmp_path))                   # карточка прогона RUN.json (@carded) — во временную папку, не в рабочую
    monkeypatch.setattr(RF, 'rules', lambda path=None: {**RF.DEFAULTS, 'enabled': 0})
    monkeypatch.delitem(sys.modules, 'render_tour', raising=False)
    assert RF.main(['e001-x']) == 0                                       # даже листа нет — до чтения данных не доходит
    assert 'выключен' in capsys.readouterr().out and 'render_tour' not in sys.modules


def test_copy_frames_kluch_iz_zapisej_sluzhby_po_otpechatku(tmp_path):
    res, out, jobs = tmp_path / 'res', tmp_path / 'out', tmp_path / 'jobs.json'
    for key, cams in (('k1', ('C1', 'C2')), ('k2', ('C1',)), ('k4', ('C1', 'C2'))):
        (res / key).mkdir(parents=True)
        for c in cams:
            (res / key / f'{c}.jpg').write_bytes(b'x')
    jobs.write_text(json.dumps({'jobs': {
        'a': {'hash': 'd1', 'status': 'done', 'key': 'old', 'ts': '1'}, 'b': {'hash': 'd1', 'status': 'done', 'key': 'k1', 'ts': '2'},      # последняя запись побеждает
        'c': {'hash': 'd2', 'status': 'done', 'key': 'k2', 'ts': '1'},                                                                      # у k2 нет C2 — не готов
        'd': {'hash': 'd4', 'status': 'failed', 'key': 'k4', 'ts': '1'},
        'e': {'hash': 'd5', 'status': 'done', 'key': 'k5old', 'ts': '1'}, 'f': {'hash': 'd5', 'status': 'queued', 'key': 'k5new', 'ts': '2'}}}), encoding='utf-8')   # новое задание (свет другой, ключ другой) не готово — старые кадры не берём                                              # задание не done — не готов
    rec = RF.copy_frames('e001', {'v1': 'd1', 'v2': 'd2', 'v3': 'd3', 'v4': 'd4', 'v6': 'd5'}, {'v5': 'причина'}, str(res), str(out), str(jobs))
    assert list(rec['frames']) == ['v1'] and rec['frames']['v1']['key'] == 'k1' and rec['frames']['v1']['C2'] == 'e001/v1-C2.jpg'
    assert rec['missing'] == ['v2', 'v3', 'v4', 'v6'] and rec['skip'] == {'v5': 'причина'}      # нет кадра / нет записи / не готово — «не дождались», не падение
    assert (out / 'e001' / 'v1-C1.jpg').is_file() and (out / 'e001' / 'v1-C2.jpg').is_file() and not (out / 'e001' / 'v2-C1.jpg').exists()


def test_key_of_digest_net_zapisi_ili_net_faila():
    assert RF.key_of_digest('d', '/net/takogo/jobs.json') == ''


def test_key_of_digest_novoe_zadanie_vazhnee_staryh_gotovyh(tmp_path):
    jobs = tmp_path / 'jobs.json'
    jobs.write_text(json.dumps({'jobs': {'a': {'hash': 'd', 'status': 'done', 'key': 'old', 'ts': '1'}, 'b': {'hash': 'd', 'status': 'running', 'key': 'new', 'ts': '2'}}}), encoding='utf-8')
    assert RF.key_of_digest('d', str(jobs)) == ''
    jobs.write_text(json.dumps({'jobs': {'a': {'hash': 'd', 'status': 'done', 'key': 'old', 'ts': '1'}, 'b': {'hash': 'd', 'status': 'done', 'key': 'new', 'ts': '2'}}}), encoding='utf-8')
    assert RF.key_of_digest('d', str(jobs)) == 'new'



def test_batches_pachki_ne_rezhut_list_i_ne_bolshe_limita():
    plan = {f'e{i}': ({}, {f'v{j}': 'd' for j in range(n)}, {}) for i, n in enumerate((3, 3, 4, 7, 12, 1))}
    out = RF.batches(plan, 10)
    assert out == [['e0', 'e1', 'e2'], ['e3'], ['e4'], ['e5']]            # 3+3+4=10 влезло; 7+12 не влезло вместе; лист больше лимита (12) — своя пачка
    assert RF.batches({}, 10) == []
    assert RF.batches({'a': ({}, {'v': 'd'}, {})}, 10) == [['a']]


def test_spent_today_net_sostoyaniya_nol():
    assert RF.spent_today() >= 0.0


def test_key_of_digest_klyuch_kotoryj_sluzhba_poschitaet_seychas(tmp_path, monkeypatch):
    import types
    ri = types.SimpleNamespace(frame_key=lambda d, r, p: f'{d}|{r}|{p}', renderer_digest=lambda b: 'R:' + b, preset_digest=lambda pr: 'P:' + pr)
    rx = types.SimpleNamespace(preset=lambda: 'now')
    monkeypatch.setitem(sys.modules, 'render_input', ri)
    monkeypatch.setitem(sys.modules, 'render_exec', rx)
    res, jobs = tmp_path / 'res', tmp_path / 'jobs.json'
    jobs.write_text(json.dumps({'jobs': {'a': {'hash': 'd1', 'status': 'done', 'key': 'old', 'ts': '1', 'result': {'versions': {'blender': 'b5'}}}}}), encoding='utf-8')
    assert RF.key_of_digest('d1', str(jobs)) == 'd1|R:b5|P:now'              # старый готовый ключ 'old' (другая программа) не берётся
    assert RF.ready_keys({'v': 'd1'}, str(res), str(jobs)) == {}              # новых кадров ещё нет в кэше — не готов
    (res / 'd1|R:b5|P:now').mkdir(parents=True)
    for c in ('C1', 'C2'):
        (res / 'd1|R:b5|P:now' / f'{c}.jpg').write_bytes(b'x')
    assert RF.ready_keys({'v': 'd1'}, str(res), str(jobs)) == {'v': 'd1|R:b5|P:now'}


def test_foto_net_komnata_s_predmetami_bez_kadra_nazvana_s_prichinoj():
    data = {'variants': [
        {'id': 'opus-living', 'room_id': 'living', 'items': [{'role': 'диван'}]},
        {'id': 'opus-kitchen-1', 'room_id': 'kitchen-1', 'items': [{'role': 'кухня-ряд'}]},
        {'id': 'opus-bath-1', 'room_id': 'bath-1', 'items': [{'role': 'ванна'}]},
        {'id': 'opus-hall-1', 'room_id': 'hall-1', 'items': [{'role': 'шкаф'}]},
        {'id': 'opus-empty', 'room_id': 'empty', 'items': []},
        {'id': 'opus-bed-1', 'room_id': 'bed-1', 'items': [{'role': 'кровать'}]}]}
    rec = {'frames': {'opus-living': {}}, 'skip': {'opus-kitchen-1': 'снимок не принят: предмет без ключа каталога (серая коробка)'}, 'missing': ['opus-hall-1']}
    net = RF.foto_net(data, rec)
    assert net == {'kitchen-1': 'снимок не принят: предмет без ключа каталога (серая коробка)', 'bath-1': 'кадров нет', 'hall-1': 'не дождались кадров', 'bed-1': 'кадров нет'}
    assert 'living' not in net and 'empty' not in net                    # с кадром и пустая — не в списке
    rec['foto_net'] = net
    s = RF.itog_foto('e089', data, rec)
    assert s.startswith('e089: комнат с фото 1 из 5') and '❗ без фото:' in s and 'kitchen-1 — снимок не принят' in s


def test_foto_net_vse_komnaty_s_kadrom_stroka_bez_trevogi():
    data = {'variants': [{'id': 'v1', 'room_id': 'living', 'items': [{}]}, {'id': 'v2', 'room_id': 'living', 'items': [{}]}]}
    rec = {'frames': {'v2': {}}, 'skip': {'v1': 'x'}, 'missing': []}     # в комнате два варианта — достаточно кадра одного
    rec['foto_net'] = RF.foto_net(data, rec)
    assert rec['foto_net'] == {} and RF.itog_foto('e1', data, rec) == 'e1: комнат с фото 1 из 1'
    assert RF.itog_foto('e2', {'variants': []}, {'frames': {}, 'skip': {}, 'missing': [], 'foto_net': {}}) == 'e2: комнат с фото 0 из 0'


def test_foto_po_umolchaniyu_tolko_salad_processor_ne_zapasnoj():
    src = (ROOT / 'tools' / 'floorplan' / 'etazhi' / 'render_foto.py').read_text(encoding='utf-8')
    assert RF.EXECUTOR == 'salad-gpu' and 'local-cpu' not in RF.EXECUTOR
    assert "setdefault('RENDER_EXECUTOR', EXECUTOR)" in src               # по умолчанию — константа, своего значения с процессором в коде шага нет
    assert 'local-cpu' not in src.split('def main(')[1].split('def ', 1)[0]


class _RT:
    """Подделка `render_tour`: что позвали; `ok` — принят ли заказ."""
    def __init__(self, ok=True):
        self.calls, self.ok = [], ok

    def begin(self, jid, py, log=None):
        self.calls.append(('begin', jid))

    def publish(self, jid, data, tag, log=None):
        self.calls.append(('publish', jid, tag, json.loads(data)))
        return self.ok


def test_zakaz_kadrov_rasstavil_zakaz_est_odna_obshchaya_funktsiya():
    rt = _RT()
    n = RF.zakaz_kadrov('J' * 22, DATA, rt, 'py', RULES, log=lambda *a: None)
    assert n == 2 and [c[0] for c in rt.calls] == ['begin', 'publish']       # машина включена, заказ ушёл: комнат с предметами 2 (гостиная, прихожая)
    sent = rt.calls[1][3]
    assert {r['id']: r['photo_ok'] for r in sent['apartment_rooms']} == {'living': True, 'hall-1': True, 'other-1': False}


# ——— Z87 п.4 (28.12): машина включается ТОЛЬКО если есть кадр не из кэша (живая проба: заказ без новых ключей включил её и сжёг прогрев)
def _kadry(monkeypatch, digs, gotovo):
    """Подмена: что за кадры ждёт заказ (`frames_of`) и какие из них уже лежат в кэше (`ready_keys`)."""
    monkeypatch.setattr(RF, 'frames_of', lambda data, name, log=print: (dict(digs), {}))
    monkeypatch.setattr(RF, 'ready_keys', lambda d, results, jobs: {v: 'k' + v for v in d if v in gotovo})


def test_est_novye_klyuchi_vse_v_kehshe_net_i_est_novyj_da(monkeypatch):
    digs = {'v1': 'd1', 'v2': 'd2', 'v3': 'd3'}
    _kadry(monkeypatch, digs, {'v1', 'v2', 'v3'})
    assert RF.est_novye_klyuchi('J' * 22, {}, log=lambda *a: None) is False
    _kadry(monkeypatch, digs, {'v1', 'v2'})                    # одна комната правлена — её кадра в кэше нет
    assert RF.est_novye_klyuchi('J' * 22, {}, log=lambda *a: None) is True
    _kadry(monkeypatch, digs, set())
    assert RF.est_novye_klyuchi('J' * 22, {}, log=lambda *a: None) is True


def test_est_novye_klyuchi_snimkov_net_ili_sboj_schita_vklyuchaet_kak_ranshe(monkeypatch):
    _kadry(monkeypatch, {}, set())
    assert RF.est_novye_klyuchi('J' * 22, {}, log=lambda *a: None) is True       # ни один снимок не принят (сбой сборки?) — «всё готово» не доказано, как раньше
    logs = []

    def boom(data, name, log=print):
        raise RuntimeError('нет модулей')
    monkeypatch.setattr(RF, 'frames_of', boom)
    assert RF.est_novye_klyuchi('J' * 22, {}, log=logs.append) is True           # не посчитали — как раньше, включаем
    assert logs and 'как раньше' in logs[0]


def test_zakaz_kadrov_vse_kadry_v_kehshe_mashinu_ne_vklyuchaet_zakaz_ushel(monkeypatch):
    _kadry(monkeypatch, {'opus-living': 'd1', 'opus-hall-1': 'd2'}, {'opus-living', 'opus-hall-1'})
    rt, logs = _RT(), []
    n = RF.zakaz_kadrov('J' * 22, copy.deepcopy(DATA), rt, 'py', RULES, log=logs.append)
    assert [c[0] for c in rt.calls] == ['publish'] and n == 2                    # begin нет; публикация есть: служба ответит «готово» из кэша, статус комнат ведётся
    assert any('машину не включаю' in x for x in logs)


def test_zakaz_kadrov_est_novyj_klyuch_mashina_vklyuchena_rovno_odin_raz(monkeypatch):
    _kadry(monkeypatch, {'opus-living': 'd1', 'opus-hall-1': 'd2'}, {'opus-living'})   # прихожая правлена: её кадра нет
    rt = _RT()
    n = RF.zakaz_kadrov('J' * 22, copy.deepcopy(DATA), rt, 'py', RULES, log=lambda *a: None)
    assert [c[0] for c in rt.calls] == ['begin', 'publish'] and n == 2
    assert sum(1 for c in rt.calls if c[0] == 'begin') == 1


def test_zakaz_kadrov_mashina_reshaetsya_posle_pary_i_storozha_do_publikatsii():
    src = (ROOT / 'tools' / 'floorplan' / 'etazhi' / 'render_foto.py').read_text(encoding='utf-8')
    body = src[src.index('def zakaz_kadrov'):]
    assert body.index('dopisat_rakursy(') < body.index('est_novye_klyuchi(') < body.index('rt.begin(') < body.index('rt.publish(')
    assert body.count('rt.begin(') == 1


def test_zakaz_kadrov_kontroli_net_predmetov_vyklyuchen_ili_net_modulya():
    pustaya = {'apartment_rooms': [{'id': 'living'}], 'variants': [{'id': 'v', 'room_id': 'living', 'items': []}]}
    rt = _RT()
    assert RF.zakaz_kadrov('J' * 22, pustaya, rt, 'py', RULES, log=lambda *a: None) == 0 and rt.calls == []   # без предметов машину не будим
    rt = _RT()
    assert RF.zakaz_kadrov('J' * 22, DATA, rt, 'py', {**RULES, 'enabled': 0}, log=lambda *a: None) == 0 and rt.calls == []
    assert RF.zakaz_kadrov('J' * 22, DATA, None, 'py', RULES, log=lambda *a: None) == 0
    assert RF.zakaz_kadrov('J' * 22, DATA, _RT(ok=False), 'py', RULES, log=lambda *a: None) == 0   # службе не положили — «заказано» не говорим


def test_posle_rasstanovki_vkl_v_pravilah_i_net_vtorogo_puti():
    assert int(RULES['posle_rasstanovki']) == 1 and int(RF.DEFAULTS['enabled']) == 1
    src = (ROOT / 'tools' / 'floorplan' / 'etazhi' / 'render_foto.py').read_text(encoding='utf-8')
    assert src.count('RT.publish(') == 0 and src.count('rt.publish(') == 1      # заказ кадров ставит только zakaz_kadrov


# ── Z87 (21.12, тур eULbxMEy): версия с расстановки воркера /try без ракурсов — снимок отказывал по всем комнатам, машину включали зря ──
BEZ = {'apartment_rooms': [{'id': 'living'}, {'id': 'hall-1'}],
       'variants': [{'id': 'opus-living', 'room_id': 'living', 'items': [{'role': 'диван', 'sku': {'sid': 's1'}}]},
                    {'id': 'opus-hall-1', 'room_id': 'hall-1', 'items': [{'role': 'шкаф', 'sku': {'pid': 'p1:x'}}]},
                    {'id': 'opus-pusto', 'room_id': 'other-1', 'items': []}]}


def _cams_fn(calls, fail=False):
    def fn(root, path, jobs, budget):
        calls.append((jobs, budget))
        if fail:
            raise RuntimeError('node не нашёлся')
        d = json.load(open(path, encoding='utf-8'))
        for v in d['variants']:
            if v.get('items'):
                v.update({'cams': copy.deepcopy(PARA), 'cam_level': 1})
        json.dump(d, open(path, 'w', encoding='utf-8'))
        return 'ракурсы окна в данных: вариантов 2 из 3'
    return fn


def test_dopisat_rakursy_pary_uzhe_est_nichego_ne_schitaet():
    calls = []
    got, left = RF.dopisat_rakursy(DATA, cams_fn=_cams_fn(calls, fail=True), log=lambda *a: None)
    assert got is DATA and left == 0 and calls == []            # сотня / перевыпуск: данные те же, расчёт не зовут


def test_dopisat_rakursy_dopisyvaet_variantam_s_predmetami_ishodnik_cel():
    calls, log = [], []
    src = copy.deepcopy(BEZ)
    got, left = RF.dopisat_rakursy(src, cams_fn=_cams_fn(calls), log=log.append)
    assert left == 0 and len(calls) == 1
    assert [len(v.get('cams') or []) for v in got['variants']] == [2, 2, 0]       # у пустой комнаты пары нет и не нужна
    assert src == BEZ and any('ракурсы окна' in x for x in log)                  # исходные данные не тронуты, строка расчёта в журнале


def test_dopisat_rakursy_sboj_ne_valit_zakaz_a_viden_v_zhurnale():
    log = []
    got, left = RF.dopisat_rakursy(copy.deepcopy(BEZ), cams_fn=_cams_fn([], fail=True), log=log.append)
    assert left == 2 and any('не досчитаны' in x and 'node' in x for x in log)


def test_kontrakt_snimka_pare_beretsya_iz_varianta():
    """Корень Z87: `eligible_snaps` на данных воркера — 0 снимков (bad_cams). Настоящая проверка на данных тура eULbxMEy — вручную (отчёт Z87): здесь — контракт снимка читает `cams` варианта."""
    src = (ROOT / 'tools' / 'scout' / 'render_snapshot.py').read_text(encoding='utf-8')
    assert "base.get('cams')" in src and 'bad_cams' in src            # снимок берёт пару из варианта и без неё отказывает: поэтому пара нужна до заказа


def test_zakaz_kadrov_bez_rakursov_mashinu_ne_budit_stroka_v_zhurnale(monkeypatch):
    log, rt = [], _RT()
    monkeypatch.setattr(RF, 'dopisat_rakursy', lambda d, log=print, **k: (d, 2))
    assert RF.zakaz_kadrov('J' * 22, copy.deepcopy(BEZ), rt, 'py', RULES, log=log.append) == 0
    assert rt.calls == [] and any('автофото не заказано: нет ракурсов' in x for x in log)


def test_zakaz_kadrov_dopisal_rakursy_zakaz_ushel_s_paroj(monkeypatch):
    import types
    rt = _RT()
    calls = []
    fake = types.ModuleType('cams_par')
    fake.cams = _cams_fn(calls)
    monkeypatch.setitem(sys.modules, 'cams_par', fake)              # расчёт ракурсов — подмена модуля (без node)
    n = RF.zakaz_kadrov('J' * 22, copy.deepcopy(BEZ), rt, 'py', RULES, log=lambda *a: None)
    assert n == 2 and [c[0] for c in rt.calls] == ['begin', 'publish'] and len(calls) == 1
    assert [len(v.get('cams') or []) for v in rt.calls[1][3]['variants']] == [2, 2, 0]    # служба кадров получила данные с парой


def test_zakaz_kadrov_rakursy_do_vklyucheniya_mashiny():
    src = (ROOT / 'tools' / 'floorplan' / 'etazhi' / 'render_foto.py').read_text(encoding='utf-8')
    body = src[src.index('def zakaz_kadrov'):]
    assert body.index('dopisat_rakursy(') < body.index('rt.begin(')                          # сперва пара, потом машина


# ---- Z87 (23.12): сторож камер — «камера не подменена рендером» (`tools/scout/cam_guard.py`)
_SHKAF = {'role': 'шкаф', 'x': 75, 'y': 80, 'w': 100, 'd': 60, 'rot': 0, 'h': 205}


def _kamery_data(c2):
    return {'room': {'w': 450, 'd': 293}, 'variants': [{'id': 'v1', 'room_id': 'bedroom', 'items': [_SHKAF],
            'cams': [{'name': 'C1', 'x': 400, 'y': 150, 'rot': 270, 'fov': 78}, {'name': 'C2', 'fov': 78, **c2}]}]}


def test_storozh_kamer_nazyvaet_podmenu():
    lines = []
    got = RF.storozh_kamer(_kamery_data({'x': 75, 'y': 136, 'rot': 180}), log=lines.append)         # C2 в 26 см от шкафа
    assert [(g['variant'], g['name']) for g in got] == [('v1', 'C2')]
    assert len(lines) == 1 and 'сторож камер' in lines[0] and 'v1 C2' in lines[0] and 'ближе 60' in lines[0]


def test_storozh_kamer_molchit_kogda_kamery_celi():
    lines = []
    assert RF.storozh_kamer(_kamery_data({'x': 300, 'y': 150, 'rot': 270}), log=lines.append) == [] and lines == []


def test_storozh_kamer_ne_valit_zakaz(monkeypatch):
    import types
    mod = types.ModuleType('cam_guard')
    mod.log_data = lambda data, log=print: (_ for _ in ()).throw(RuntimeError('сломан'))
    monkeypatch.setitem(sys.modules, 'cam_guard', mod)
    lines = []
    assert RF.storozh_kamer({}, log=lines.append) == [] and 'недоступен' in lines[0]


def test_zakaz_kadrov_storozh_do_vklyucheniya_mashiny():
    src = (ROOT / 'tools' / 'floorplan' / 'etazhi' / 'render_foto.py').read_text(encoding='utf-8')
    body = src[src.index('def zakaz_kadrov'):]
    assert body.index('dopisat_rakursy(') < body.index('storozh_kamer(') < body.index('rt.begin(')   # после пары, до машины; заказ не блокирует (возврат не проверяется)


# ——— Z87 (директор 28.12): подменённую камеру не показываем — вместо кадра статус человеческим языком

class _RTK:
    """Подставной `render_tour`: что заказали — в списке; машину не трогаем."""
    def __init__(self):
        self.calls = []

    def begin(self, jid, py, log=print):
        self.calls.append(('begin', jid))

    def publish(self, jid, data, tag, log=print):
        self.calls.append(('publish', jid, json.loads(data.decode('utf-8') if isinstance(data, bytes) else data)))
        return True


def _s_kameroj(*, tesno: bool):
    """Гостиная 400×300 с диваном. tesno=True: камера C1 стоит в 20 см от шкафа 200 см (рендер подменил бы), tesno=False — шкаф далеко."""
    cams = [{'name': 'C1', 'x': 100, 'y': 150, 'rot': 90, 'fov': 70, 'pose': 3}, {'name': 'C2', 'x': 300, 'y': 150, 'rot': 270, 'fov': 70, 'pose': 3}]
    shkaf = {'role': 'шкаф', 'x': 120 if tesno else 380, 'y': 150 if tesno else 40, 'w': 40, 'd': 40, 'h': 200, 'rot': 0, 'sku': {'sid': 's2'}}
    return {'room': {'w': 400, 'd': 300}, 'apartment_rooms': [{'id': 'living'}],
            'variants': [{'id': 'opus-living', 'room_id': 'living', 'items': [shkaf], 'cams': cams}]}


def test_kamera_podmena_variant_ne_zakazyvaetsya_status_lyudyam(tmp_path):
    rt, logs = _RTK(), []
    n = RF.zakaz_kadrov('K' * 22, _s_kameroj(tesno=True), rt, 'py', RULES, log=logs.append, status_dir=str(tmp_path))
    assert n == 0 and rt.calls == [], 'подмена камеры — кадр не заказан, машину не будим'
    st = json.loads((tmp_path / 'foto-kamery.json').read_text(encoding='utf-8'))
    room = st['rooms']['living']
    assert room['variants'] == ['opus-living'] and 'C1' in room['cams']
    assert room['ru'].startswith('Фото этой комнаты пока нет') and 'вплотную к мебели' in room['ru'] and 'opus' not in room['ru'] and 'C1' not in room['ru'], 'человеческим языком, без кодов'
    assert room['en'].startswith('No photo of this room yet')
    assert any('❗ фото не заказано по камере' in x for x in logs) and any('сторож камер' in x for x in logs)


def test_kamera_cela_zakaz_idyot_kak_ranshe(tmp_path):
    rt = _RTK()
    n = RF.zakaz_kadrov('K' * 22, _s_kameroj(tesno=False), rt, 'py', RULES, log=lambda *a: None, status_dir=str(tmp_path))
    assert n == 1 and [c[0] for c in rt.calls] == ['begin', 'publish']
    assert not (tmp_path / 'foto-kamery.json').exists(), 'нет подмены — статуса нет'


def test_kamera_vyklyuchatel_kak_est_vozvrashchaet_prezhnee(tmp_path):
    rt = _RTK()
    n = RF.zakaz_kadrov('K' * 22, _s_kameroj(tesno=True), rt, 'py', {**RULES, 'kamery_podmena': 'kak_est'}, log=lambda *a: None, status_dir=str(tmp_path))
    assert n == 1 and len(rt.calls) == 2 and not (tmp_path / 'foto-kamery.json').exists()
    assert json.loads((ROOT / 'tools' / 'floorplan' / 'etazhi' / 'rules' / 'render-foto.json').read_text(encoding='utf-8'))['kamery_podmena'] == 'ne_pokazyvat'


def test_kamera_odna_komnata_iz_dvuh_ostalnaya_zakazyvaetsya(tmp_path):
    d = _s_kameroj(tesno=True)
    cela = _s_kameroj(tesno=False)['variants'][0]
    cela = {**cela, 'id': 'opus-bedroom-1', 'room_id': 'bedroom-1'}
    d['variants'].append(cela)
    d['apartment_rooms'].append({'id': 'bedroom-1'})
    d['rooms_geo'] = {'living': {'w': 400, 'd': 300}, 'bedroom-1': {'w': 400, 'd': 300}}
    rt = _RTK()
    n = RF.zakaz_kadrov('K' * 22, d, rt, 'py', RULES, log=lambda *a: None, status_dir=str(tmp_path))
    assert n == 1
    sent = rt.calls[1][2]
    assert [v['id'] for v in sent['variants']] == ['opus-bedroom-1'] and {r['id']: r['photo_ok'] for r in sent['apartment_rooms']} == {'living': False, 'bedroom-1': True}
    assert set(json.loads((tmp_path / 'foto-kamery.json').read_text(encoding='utf-8'))['rooms']) == {'living'}


# ——— Z87-n3: «подмена» — только то, что рендер реально переставит; тесная комната (переставить некуда) заказ не снимает

def test_z87n3_tesnaya_vannaya_ne_podmena_kadr_zakazyvaetsya(tmp_path):
    """Тур 25.12: ванные и кухню сторож назвал «подменёнными» (камера не проходит правила кадра), но во всей комнате нет точки не ближе 30 см к стене и 60 см к мебели —
    рендер (`shell_geom.pick_view`) возвращает None и камеру не двигает: кадр снят оттуда, где окно 3D. Раньше такие комнаты убирались из заказа; теперь — строка «тесно», заказ идёт."""
    bath = {'w': 81.6, 'd': 163.2}
    toilet = {'role': 'унитаз', 'x': 42.1, 'y': 42.9, 'w': 40, 'd': 65, 'rot': 0, 'h': 80}
    cams = [{'name': 'C1', 'x': 25, 'y': 138, 'rot': 15, 'fov': 110, 'pose': 3}, {'name': 'C2', 'x': 57, 'y': 138, 'rot': 315, 'fov': 110, 'pose': 3}]
    data = {'room': bath, 'variants': [{'id': 'b1', 'room_id': 'living', 'items': [toilet], 'cams': cams}]}
    lines = []
    found = RF.storozh_kamer(data, log=lines.append)
    assert found == []
    assert not any('❗' in x for x in lines) and sum('тесно' in x for x in lines) == 2, lines
    prep, net = RF.kamery_otkaz(data, found)
    assert net == {} and [v['id'] for v in prep['variants']] == ['b1']


# ——— Z87-n3 шаг 4: статус комнат тура для страницы («готово N из M», причина, предметы без модели)

sys.path.insert(0, str(ROOT / 'tools' / 'scout'))
import render_tour as RTR  # noqa: E402


class _RTS(_RTK):
    """Подставной `render_tour` со статусом комнат: что воркер записал для страницы."""
    def __init__(self):
        super().__init__()
        self.status = None

    def status_write(self, jid, rooms, spool=None, log=print):
        self.status = (jid, rooms)
        return True


def test_z87n3_status_komnat_otkaz_zapisan_s_kodom_i_tekstom(tmp_path):
    rt = _RTS()
    n = RF.zakaz_kadrov('K' * 22, _s_kameroj(tesno=True), rt, 'py', RULES, log=lambda *a: None, status_dir=str(tmp_path))
    assert n == 0 and rt.calls == []
    jid, rooms = rt.status
    assert jid == 'K' * 22 and list(rooms) == ['living']
    r = rooms['living']
    assert r['variants'] == [] and r['refused']['variants'] == ['opus-living']
    assert re.match(r'^[a-z_]{1,40}$', r['refused']['code']) and r['refused']['code'] == 'camera_near_furniture'
    assert r['refused']['ru'].startswith('Фото этой комнаты пока нет') and r['refused']['en'].startswith('No photo of this room yet')


def test_z87n3_status_komnat_vse_zakazano_i_chast_otkazov(tmp_path):
    ok = _RTS()
    assert RF.zakaz_kadrov('K' * 22, _s_kameroj(tesno=False), ok, 'py', RULES, log=lambda *a: None, status_dir=str(tmp_path)) == 1
    assert ok.status[1] == {'living': {'variants': ['opus-living']}}, 'ничего не снято — комната заказана, причин нет'
    d = _s_kameroj(tesno=True)
    cela = {**_s_kameroj(tesno=False)['variants'][0], 'id': 'opus-bedroom-1', 'room_id': 'bedroom-1'}
    d['variants'].append(cela)
    d['apartment_rooms'].append({'id': 'bedroom-1'})
    d['rooms_geo'] = {'living': {'w': 400, 'd': 300}, 'bedroom-1': {'w': 400, 'd': 300}}
    mix = _RTS()
    assert RF.zakaz_kadrov('K' * 22, d, mix, 'py', RULES, log=lambda *a: None, status_dir=str(tmp_path)) == 1
    rooms = mix.status[1]
    assert rooms['bedroom-1'] == {'variants': ['opus-bedroom-1']} and rooms['living']['variants'] == [] and rooms['living']['refused']['code'].startswith('camera_')


def test_z87n3_status_publichnyj_gotovo_n_iz_m_prichina_imena_bez_modeli(tmp_path):
    jid = 'S' * 22
    rooms = {
        'living': {'variants': ['v1', 'v2']},
        'kitchen': {'variants': ['v3']},
        'bath': {'variants': [], 'refused': {'variants': ['v4'], 'code': 'camera_view', 'ru': 'нет фото', 'en': 'no photo'}},
    }
    assert RTR.status_write(jid, rooms, str(tmp_path)) and RTR.status_write('плохой номер', rooms, str(tmp_path)) is False
    st = RTR.status_read(jid, str(tmp_path))
    assert st and set(st['rooms']) == {'living', 'kitchen', 'bath'} and RTR.status_read('x' * 22, str(tmp_path)) is None
    pub = RTR.status_public(st, {'v1': True, 'v3': False}, {'v1': ['Торшер', 'Торшер'], 'v2': ['Ковёр']})
    by = {x['room']: x for x in pub['rooms']}
    assert (pub['total'], pub['ready']) == (3, 1)
    assert by['living']['state'] == 'ready' and by['living']['no_model'] == ['Торшер', 'Ковёр'], 'имена без повторов'
    assert by['kitchen']['state'] == 'waiting' and by['bath']['state'] == 'refused'
    assert by['bath']['code'] == 'camera_view' and by['bath']['ru'] == 'нет фото' and by['bath']['en'] == 'no photo'
    assert RTR.status_public(None) == {'total': 0, 'ready': 0, 'rooms': []}
    bad = RTR.status_public({'rooms': {'r': {'variants': [], 'refused': {'code': 'Плохой Код!', 'ru': 'x', 'en': 'y'}}}})
    assert bad['rooms'][0]['code'] == 'camera_view', 'код вне ^[a-z_]{1,40}$ заменяется'
    many = RTR.status_public({'rooms': {'r': {'variants': ['a']}}}, {'a': True}, {'a': [f'n{i}' for i in range(20)]})
    assert len(many['rooms'][0]['no_model']) == RTR.NO_MODEL_MAX


def test_z87n3_status_warmer_gotovo_po_kesh_i_net_zapisi(tmp_path):
    class Store:
        def cached(self, key):
            return {'no_model': ['Торшер']} if key == 'k1' else ({} if key == 'k2' else None)

    class Q:
        store = Store()

    w = RTR.TourWarmer(Q(), None, {}, None, None, spool=str(tmp_path), log=lambda *a: None)
    jid = 'W' * 22
    assert w.status_of(jid) == {'total': 0, 'ready': 0, 'rooms': []}, 'воркер ничего не записал — пусто, страница как раньше'
    RTR.status_write(jid, {'a': {'variants': ['va']}, 'b': {'variants': ['vb']}, 'c': {'variants': ['vc']}}, str(tmp_path))
    w.keys[jid] = {'va': 'k1', 'vb': 'k2', 'vc': 'k3'}
    out = {x['room']: x for x in w.status_of(jid)['rooms']}
    assert out['a']['state'] == 'ready' and out['a']['no_model'] == ['Торшер'] and out['b']['state'] == 'ready' and out['c']['state'] == 'waiting'
    assert (w.status_of(jid)['total'], w.status_of(jid)['ready']) == (3, 2)


def test_z87n3_status_ruchka_servisa_tolko_s_vnutrennim_klyuchom():
    src = (ROOT / 'tools' / 'scout' / 'draft_service.py').read_text(encoding='utf-8')
    i = src.index("if path == '/render/cycles/tour-status':")
    body = src[i:src.index("if path == '/render/cycles/stats':", i)]
    assert '_internal_ok(self.headers.get(' in body and body.index('_internal_ok') < body.index('tour-status?trial='), 'сперва ключ, потом чтение'
    assert "_cy_proxy('GET', '/tour-status?trial=' + jid)" in body, 'прод передаёт DEV, как остальные ручки рендера'
    assert '^[A-Za-z0-9_-]{22}$' in body


# ——— Z87-n3 шаг 7: комната, где НИ У ОДНОГО предмета нет модели, не заказывается (статус `no_models`); часть без модели — комната как была

def _predmet(role, x, *, model):
    """Предмет варианта: model=False — коробка габарита (`strategy: opus_box`, у `sku` нет ни `sid`, ни `pid`, ни `msid`), True — товар каталога."""
    it = {'role': role, 'x': x, 'y': 40, 'w': 30, 'd': 30, 'h': 80, 'rot': 0}
    it.update({'sku': {'sid': 's-' + role}} if model else {'strategy': 'opus_box', 'sku': {'name': role.capitalize() + ' · 30×30 см'}})
    return it


def _kvartira_bez_modelej():
    """Три комнаты по 400×300: ванная (все предметы без модели), кухня (часть без модели), спальня (все с моделями). Камеры далеко от мебели — сторож камер молчит."""
    cams = _s_kameroj(tesno=False)['variants'][0]['cams']
    rooms = [('bathroom-1', 'Ванная', 'Bathroom', [('унитаз', False), ('ванна', False), ('раковина', False)]),
             ('kitchen-1', 'Кухня', 'Kitchen', [('кухня-ряд', False), ('стол', True)]),
             ('bedroom-1', 'Спальня', 'Bedroom', [('кровать', True)])]
    return {'apartment_rooms': [{'id': i, 'titleRu': ru, 'titleEn': en} for i, ru, en, _ in rooms],
            'rooms_geo': {i: {'w': 400, 'd': 300} for i, *_ in rooms}, 'room': {'w': 400, 'd': 300},
            'variants': [{'id': 'opus-' + i, 'room_id': i, 'cams': cams, 'items': [_predmet(r, 330 - 60 * n, model=m) for n, (r, m) in enumerate(its)]} for i, _, _, its in rooms]}


def test_z87n3_s7_komnata_bez_modelej_ne_zakazyvaetsya_status_s_imenami(tmp_path):
    d = _kvartira_bez_modelej()
    d['apartment_rooms'], d['variants'] = d['apartment_rooms'][:1], d['variants'][:1]
    rt, logs = _RTS(), []
    n = RF.zakaz_kadrov('K' * 22, d, rt, 'py', RULES, log=logs.append, status_dir=str(tmp_path))
    assert n == 0 and rt.calls == [], 'заказывать нечего — машину не будим'
    r = rt.status[1]['bathroom-1']
    assert r['variants'] == [] and r['refused']['variants'] == ['opus-bathroom-1'] and r['refused']['code'] == 'no_models'
    assert r['refused']['ru'] == 'Для комнаты «Ванная» пока нет 3D-моделей: унитаз, ванна, раковина.'
    assert r['refused']['en'] == 'No 3D models yet for the room "Bathroom": унитаз, ванна, раковина.'
    assert any('нет моделей' in x for x in logs)


def test_z87n3_s7_chast_bez_modelej_komnata_ostayotsya_i_sosedi_zakazyvayutsya(tmp_path):
    d = _kvartira_bez_modelej()
    rt = _RTS()
    n = RF.zakaz_kadrov('K' * 22, d, rt, 'py', RULES, log=lambda *a: None, status_dir=str(tmp_path))
    assert n == 2
    sent = rt.calls[1][2]
    assert sorted(v['id'] for v in sent['variants']) == ['opus-bedroom-1', 'opus-kitchen-1'], 'кухня с одной коробкой — в заказе как была'
    assert {r['id']: r['photo_ok'] for r in sent['apartment_rooms']} == {'bathroom-1': False, 'kitchen-1': True, 'bedroom-1': True}
    rooms = rt.status[1]
    assert rooms['kitchen-1'] == {'variants': ['opus-kitchen-1']} and rooms['bedroom-1'] == {'variants': ['opus-bedroom-1']}
    assert rooms['bathroom-1']['variants'] == [] and rooms['bathroom-1']['refused']['code'] == 'no_models'
    pub = RTR.status_public({'rooms': rooms}, {'opus-kitchen-1': True, 'opus-bedroom-1': False}, {'opus-kitchen-1': ['кухня-ряд']})
    by = {x['room']: x for x in pub['rooms']}
    assert (by['bathroom-1']['state'], by['bathroom-1']['code']) == ('refused', 'no_models') and by['bathroom-1']['ru'].startswith('Для комнаты «Ванная»')
    assert by['kitchen-1']['state'] == 'ready' and by['kitchen-1']['no_model'] == ['кухня-ряд'] and by['bedroom-1']['state'] == 'waiting'
    assert (pub['total'], pub['ready']) == (3, 1)


def test_z87n3_s7_bez_modelej_odna_komnata_dva_varianta_i_obshchee_pravilo():
    d = _kvartira_bez_modelej()
    kuh = d['variants'][1]
    d['variants'].append({**kuh, 'id': 'opus-kitchen-1-b', 'items': [_predmet('холодильник', 330, model=False)]})
    prep, net = RF.bez_modelej_otkaz(d)
    assert sorted(net) == ['bathroom-1', 'kitchen-1'] and net['kitchen-1']['variants'] == ['opus-kitchen-1-b']
    assert 'opus-kitchen-1' in [v['id'] for v in prep['variants']] and 'opus-kitchen-1-b' not in [v['id'] for v in prep['variants']], 'вариант с моделью остаётся'
    full = _s_kameroj(tesno=False)
    same, none = RF.bez_modelej_otkaz(full)
    assert same is full and none == {}, 'все с моделями — данные те же'
    ps, n2 = RF.bez_modelej_otkaz({'apartment_rooms': [], 'variants': [{'id': 'v', 'room_id': 'x', 'items': [_predmet('шкаф', 10, model=False)]}]})
    assert n2['x']['ru'] == 'Для этой комнаты пока нет 3D-моделей: шкаф.' and ps['variants'] == []
    src = (ROOT / 'tools' / 'floorplan' / 'etazhi' / 'render_foto.py').read_text(encoding='utf-8')
    i = src.index('def bez_modelej_otkaz')
    body = src[i:src.index('\ndef ', i + 5)]
    assert not re.search(r"bathroom|kitchen|ванн|кухн", body.split('"""', 2)[2]), 'правило общее: имён комнат в коде нет'


def test_z87n3_s7_komnata_i_bez_modelej_i_kamera_prichina_kamery(tmp_path):
    d = _s_kameroj(tesno=True)
    d['apartment_rooms'] = [{'id': 'living', 'titleRu': 'Гостиная', 'titleEn': 'Living'}]
    d['variants'].append({**d['variants'][0], 'id': 'opus-living-b', 'items': [_predmet('диван', 330, model=False)]})
    rt = _RTS()
    n = RF.zakaz_kadrov('K' * 22, d, rt, 'py', RULES, log=lambda *a: None, status_dir=str(tmp_path))
    assert n == 0 and rt.calls == []
    assert rt.status[1]['living']['refused']['code'].startswith('camera_'), 'причину, которую можно исправить (камера), не прячем за «нет моделей»'
