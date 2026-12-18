"""/try — только ответ нейросети (T-20261208-14; владелец TG 4528 и 4562–4571, 08.12). Наши правки плана выключены; остаются две защиты 3D:
высота потолка в пределах 2,4–3,5 м и окно в низкой стенке балкона (rules/proyomy-v-stene.json — в копии для 3D). Без сети, моделей и данных DEV."""
import importlib.util
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ET = ROOT / 'tools' / 'floorplan' / 'etazhi'
sys.path.insert(0, str(ET))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import dver_balkona  # noqa: E402
import okna_odinakovye  # noqa: E402
import plan_pravila as PP  # noqa: E402
import slipshiesya_dveri  # noqa: E402
import steklo_balkona  # noqa: E402
import test_plan_pravila as TPP  # noqa: E402  — сквозной прогон задания с подменой агента
import plan_to_result as PTR  # noqa: E402
import proemy_lista as PL  # noqa: E402
import try_etazhi as TE  # noqa: E402
import vhod_naruzhu  # noqa: E402

sheet = TPP.sheet                                                   # фикстура листа
VYKLYUCHATELI = ('dver_balkona', 'slipshiesya_dveri', 'steklo_balkona', 'okna_odinakovye', 'lestnica_podezda')   # vhod_naruzhu с 09.12 ВКЛ (страховка входной, владелец TG 4267)
IMENA_VYKL = ('sanuzel_malenkoe', 'bez_podpisi_po_pravilam', 'ulica_po_privedennoj', 'ulica_bez_ploshchadi')


def sq(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def otvet():
    """Ответ «нейросети», в котором есть повод каждой выключенной правке: слипшиеся двери, вход без стороны открывания, балкон без двери и окон,
    окна 1,40 и 1,48 на одном фасаде, лестница на одноуровневом плане."""
    w = lambda i, a, b, kind='exterior': {'id': i, 'from': list(a), 'to': list(b), 'kind': kind, 'thickness': 0.2}
    walls = [w('t', (0, 0), (8, 0)), w('l', (0, 0), (0, 4)), w('r', (8, 0), (8, 4)), w('b', (0, 4), (8, 4)), w('m', (4, 0), (4, 4), 'interior'),
             w('bb', (0.5, 5.2), (3.5, 5.2)), w('bl', (0.5, 4), (0.5, 5.2)), w('br', (3.5, 4), (3.5, 5.2))]
    openings = [{'id': 'd_entrance', 'wall': 'r', 'type': 'door', 'offset': 1.0, 'width': 0.9, 'opens_to': 'left'},      # вход уже наружу: страховка TG 4267 (vhod_naruzhu) его не трогает
                {'id': 'd1', 'wall': 'm', 'type': 'door', 'offset': 1.0, 'width': 0.6}, {'id': 'd2', 'wall': 'm', 'type': 'door', 'offset': 1.4, 'width': 0.6},
                {'id': 'win1', 'wall': 't', 'type': 'window', 'offset': 1.0, 'width': 1.35}, {'id': 'win2', 'wall': 't', 'type': 'window', 'offset': 5.0, 'width': 1.5}]   # ширины уже из ряда: подгонка проёмов (TG 7427, ВКЛ 17.12) их не трогает, остальное — как дала нейросеть
    rooms = [{'id': 'A', 'name': 'Спальня', 'polygon': sq(0, 0, 4, 4)}, {'id': 'C', 'name': 'Гостиная', 'polygon': sq(4, 0, 8, 4)},
             {'id': 'B', 'name': 'Балкон', 'polygon': sq(0.5, 4, 3.5, 5.2)}]
    return {'units': 'm', 'levels': [{'id': 'L0', 'walls': walls, 'openings': openings, 'rooms': rooms, 'height': 2.7,
                                      'stairs': [{'id': 's1', 'from': [5, 1], 'to': [5, 3], 'width': 1, 'steps': 14}]}]}


def kak_fajl(p):
    return json.dumps(p, ensure_ascii=False)


def test_vhod_naruzhu_vklyuchen_tg4267():
    d = json.loads((ET / 'vhod_naruzhu.json').read_text(encoding='utf-8'))
    assert d['enabled'] is True and d['vsegda'] is True and 'TG 4267' in d['_enabled_why'] and 'TG 4267' in d['_vsegda_why']


def test_zhivye_vyklyuchateli_vykl_s_tg():
    for imya in VYKLYUCHATELI:
        d = json.loads((ET / f'{imya}.json').read_text(encoding='utf-8'))
        assert d['enabled'] is False and 'TG 4562' in d['_enabled_why'], imya
    d = json.loads((ET / 'rules' / 'imena.json').read_text(encoding='utf-8'))
    assert [k for k in IMENA_VYKL if d[k]['enabled'] is not False] == [] and 'TG 4528' in d['_why_vykl_0812']


def test_plan_ravno_otvet_nejroseti_bajt_v_bajt():
    p = otvet()
    do = kak_fajl(p)
    q, h, _src, _notes = PP.primenit(p, 'квартира', podpisi='', ulichnye={'B'})
    assert q is p and kak_fajl(q) == do and h == 2.7


def test_lestnica_ostaetsya_pri_vyklyuchennom_pravile():
    assert PP.lestnica_vklyucheno() is False
    q = PP.primenit(otvet(), 'Продаётся 2-комн. квартира, 5 этаж из 9', podpisi='')[0]
    assert [s['id'] for s in q['levels'][0]['stairs']] == ['s1']


def test_minus_s_vklyuchennymi_pravilami_tot_zhe_plan_menyaetsya(monkeypatch):
    """Контроль: повод у правок в этом плане есть — иначе проверка «байт в байт» ничего не значит."""
    for m in (dver_balkona, vhod_naruzhu, slipshiesya_dveri, steklo_balkona, okna_odinakovye):
        monkeypatch.setitem(m.PRAVILA, 'enabled', True)
    monkeypatch.setattr(PP, 'lestnica_vklyucheno', lambda: True)
    p = otvet()
    do = copy.deepcopy(p)
    q, _h, _src, notes = PP.primenit(p, 'квартира', podpisi='', ulichnye={'B'})
    assert p == do and q != p
    lv = q['levels'][0]
    ids = {o['id'] for o in lv['openings']}
    assert lv['stairs'] == [] and 'd2' not in ids and next(o for o in lv['openings'] if o['id'] == 'd_entrance').get('opens_to')


def test_job_plan_dlya_3d_ravno_otvet_agenta(tmp_path, sheet, monkeypatch):
    """Сквозь задание /try (`try_etazhi.plan_po_pravilam`): план для 3D — ответ агента, копии «до правил» нет."""
    monkeypatch.syspath_prepend(str(ROOT / 'tools' / 'floorplan'))      # соседние тесты ставят вперёд tools/scout, а там свой pipeline.py
    p = TPP.with_level(stairs=[{'id': 's1', 'from': [0, 0], 'to': [0, 3], 'width': 1, 'steps': 14}])
    _res, pc, path = TPP._run(tmp_path, sheet, monkeypatch, p)
    assert pc == p and not path.with_name('plan-clean.do-pravil.json').exists()


# ───────── T-20261208-15: чистка ответа, «два туалета», двери — весь путь ─────────

def _modul(imya, put):
    spec = importlib.util.spec_from_file_location(imya, put)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _chistka_env():
    """Обе копии функции (раннер и try_polnyj) — одна и та же: читают chistka_otveta.json из папки снимка."""
    fp = ROOT / 'tools' / 'floorplan'
    return [_modul('r15', fp / 'etazhi' / 'run_sb100.agent.py').chistka_env, _modul('p15', fp / 'try_polnyj.py').chistka_env]


def test_chistka_po_umolchaniyu_vykl(tmp_path):
    vykl = {'CLEAN_E004': '0', 'CLEAN_NAMES': '0'}
    for f in _chistka_env():
        assert f(str(ROOT / 'tools' / 'floorplan' / 'etazhi')) == vykl             # живой файл репо
        assert f(str(tmp_path)) == vykl                                            # файла в снимке нет
    j = json.loads((ROOT / 'tools' / 'floorplan' / 'etazhi' / 'chistka_otveta.json').read_text(encoding='utf-8'))
    assert all('TG 4562' in j[k]['_enabled_why'] for k in ('clean_e004', 'clean_names'))


def test_chistka_vyklyuchatel_vklyuchaet(tmp_path):
    (tmp_path / 'chistka_otveta.json').write_text(json.dumps({'clean_e004': {'enabled': True}, 'clean_names': {'enabled': True}}), encoding='utf-8')
    for f in _chistka_env():
        assert f(str(tmp_path)) == {'CLEAN_E004': '1', 'CLEAN_NAMES': '1'}


def test_chistka_v_kode_ne_propisana_i_edet_v_snimok():
    for put in ('etazhi/run_sb100.agent.py', 'try_polnyj.py'):
        src = (ROOT / 'tools' / 'floorplan' / put).read_text(encoding='utf-8')
        assert "CLEAN_E004'] = '1'" not in src and "CLEAN_E004='1'" not in src and 'chistka_env(' in src
    assert "'chistka_otveta.json')" in (ROOT / 'tools' / 'ops' / 'make_snapshot_sha.py').read_text(encoding='utf-8')


def _dva_tualeta(monkeypatch, vkl=None):
    """Зовётся ли переименование и что с именами; `vkl` None — живой выключатель."""
    zvali = []

    class Fake:
        @staticmethod
        def dva_tualeta(p, podpisi):
            zvali.append(1)
            p = copy.deepcopy(p)
            p['levels'][0]['rooms'][0]['name'] = 'Ванная'
            return p, [('r', 'Туалет', 'Ванная', 'больший')]

    if vkl is not None:
        monkeypatch.setattr(PP, 'dva_tualeta_vklyucheno', lambda: vkl)
    monkeypatch.setattr(PP, '_neutral_names', lambda: Fake)
    p = otvet()
    for r in p['levels'][0]['rooms'][:2]:
        r['name'] = 'Туалет'
    q = PP.primenit(copy.deepcopy(p), '', podpisi='')[0]
    return zvali, p, q


def test_dva_tualeta_vykl_imena_kak_dal_opus(monkeypatch):
    zvali, bylo, stalo = _dva_tualeta(monkeypatch)
    assert not zvali and [r['name'] for r in stalo['levels'][0]['rooms']] == [r['name'] for r in bylo['levels'][0]['rooms']]


def test_dva_tualeta_vklyuchennoe_pereimenovyvaet(monkeypatch):
    zvali, _bylo, stalo = _dva_tualeta(monkeypatch, vkl=True)
    assert zvali and stalo['levels'][0]['rooms'][0]['name'] == 'Ванная'


def _otvet_s_dveryami():
    p = otvet()
    lv = p['levels'][0]
    w = lv['walls'][0]['id']
    lv['openings'] = [{'id': 'v1', 'wall': w, 'type': 'door', 'offset': 0.3, 'width': 0.9, 'opens_to': 'right', 'hinge': 'end'},
                      {'id': 'v2', 'wall': w, 'type': 'door', 'offset': 1.5, 'width': 0.9}]   # 0,9 — стандарт входа на наружной стене: подгонка проёмов (TG 7427, ВКЛ 17.12) не трогает
    return p


def test_ves_put_plan_bajt_v_bajt(tmp_path, monkeypatch):
    """Раннер (чистка выключена) → правила → шаг проёмов: plan-clean.json = ответ Opus; сторона из ответа — только в итог, где не дана — пусто."""
    otv = _otvet_s_dveryami()
    syroj = json.dumps(otv, ensure_ascii=False, indent=1)
    assert _chistka_env()[0](str(ROOT / 'tools' / 'floorplan' / 'etazhi')) == {'CLEAN_E004': '0', 'CLEAN_NAMES': '0'}   # clean_all снимка при «0» план не трогает
    pc = tmp_path / 'plan-clean.json'
    pc.write_text(syroj, encoding='utf-8')
    posle = PP.primenit(json.loads(syroj), 'квартира', podpisi='', ulichnye={'B'})[0]
    p2, rep = PL.primenit(posle, None, None, [], tj=lambda q: q)
    assert p2 is posle and not rep['otkryvanie'] and not rep['arki']
    assert json.dumps(p2, ensure_ascii=False, indent=1) == syroj and pc.read_text(encoding='utf-8') == syroj
    res = {'panels': [PTR.convert_level(p2['levels'][0], 100.0, 0, [])]}
    assert TE.proemy_v_result(res, {'plan': str(pc)}, None) == 1                       # только v1; лист и привязка не нужны
    sw = [o['swing'] for o in res['panels'][0]['openings'] if 'swing' in o]
    assert len(sw) == 1 and 'h' in sw[0] and pc.read_text(encoding='utf-8') == syroj


def test_storona_i_petlya_kak_dal_opus():
    assert PL.swing_otveta({'opens_to': 'left', 'hinge': 'start'}) == {'side': -1, 'hinge': 'a'}
    assert PL.swing_otveta({'opens_to': 'right', 'hinge': 'end'}) == {'side': 1, 'hinge': 'b'}
    assert PL.swing_otveta({'opens_to': 'right'}) == {'side': 1} and PL.swing_otveta({'hinge': 'start'}) is None
    p = PL.plan_s_otvetom({'levels': [{'openings': [{'id': 'a', 'swing': {'side': 1}}]}]})
    assert 'swing' not in p['levels'][0]['openings'][0]                                # чужую сторону в итог не несём
