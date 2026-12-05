"""Статус наложения зовёт тот же сторож «план стянут в точку», что и подтяжка (T-20261204-52, совет 218 § 2; урок N05: масштаб 0,0026 px/см, остаток 0, доля 1,0 — «легло» 43 из 43).
Под выключателем `guard_privyazka`, в репозитории ВКЛ с 05.12 (пачка «место», T-20261204-68; откат — false). Синтетика; подгонка подменена записью готовых файлов, копии модулей снимка."""
import csv
import json
import sys
from pathlib import Path

import pytest

np = pytest.importorskip('numpy')
cv2 = pytest.importorskip('cv2')

ROOT = Path(__file__).resolve().parents[2]
SNAP = ROOT / 'tools' / 'floorplan' / 'etazhi' / 'steny' / 'work'
for _p in (ROOT / 'tools' / 'floorplan' / 'etazhi', ROOT / 'tools' / 'floorplan', SNAP):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import overlay_status as OV  # noqa: E402
import podtyazhka as PT  # noqa: E402
import privyazka as PV  # noqa: E402

CFG = json.loads((SNAP / 'overlay_status_config.json').read_text(encoding='utf-8'))
VKL = dict(CFG, guard_privyazka=True)
VYKL = dict(CFG, guard_privyazka=False)
PLAN = {'units': 'cm', 'levels': [{'id': 'l1', 'walls': [{'id': 'a', 'from': [0, 0], 'to': [900, 0]}, {'id': 'b', 'from': [900, 0], 'to': [900, 800]}], 'rooms': [], 'openings': []}]}
TOCHKA = {'found': 'frame', 'scale_px_per_unit_cm': 0.00261, 'shift_px': [67.3, 751.2], 'residual_mean_px_capped': 0.0, 'residual_median_px': 0.0, 'inliers_share_le_3px': 1.0,
          'flipy': False, 'sheet_px': [552, 760], 'rot_deg': 0.0, 'rot_center_cm': None}                                  # числа N05
ZDOROVAYA = dict(TOCHKA, scale_px_per_unit_cm=0.5, shift_px=[40.0, 40.0], residual_mean_px_capped=0.9, inliers_share_le_3px=0.8)


def _zamer(tmp_path, monkeypatch, fit, cfg):
    """`_measure_once` с подгонкой, заменённой готовыми файлами: все стены «на чернилах»."""
    (tmp_path / 'plan.json').write_text(json.dumps(PLAN), encoding='utf-8')
    cv2.imwrite(str(tmp_path / 'list.png'), np.full((760, 552), 255, np.uint8))

    def run_fit(plan_path, sheet_path, out_dir):
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / 'fit.json').write_text(json.dumps(fit), encoding='utf-8')
        (out / 'ink.json').write_text(json.dumps({'доля_длины_стен_на_чернилах': 1.0, 'покрыто_стенами_доля': 0.9, 'пропущено_доля': 0.0, 'стен': 2, 'выдуманных': 0, 'слабых_линий': 0}), encoding='utf-8')
        with open(out / 'walls.csv', 'w', encoding='utf-8', newline='') as f:
            w = csv.writer(f)
            w.writerow(['стена', 'длина_px', 'доля_на_чернилах', 'класс', 'между_гранями'])
            w.writerows([['a', '2.3', '1.0', 'на линии', ''], ['b', '2.1', '1.0', 'на линии', '']])
        return 0, ''
    monkeypatch.setattr(OV, '_run_fit', run_fit)
    monkeypatch.setattr(OV, '_zone', lambda *a, **k: {'покрыто_в_зоне': 0.9, 'пропущено_м': 0.0})
    return OV._measure_once(str(tmp_path / 'plan.json'), str(tmp_path / 'list.png'), str(tmp_path / 'out'), cfg)


def test_vyklyuchatel_v_repozitorii_vkl():
    assert CFG['guard_privyazka'] is True and CFG['_why_guard']


def test_vykl_tochka_kak_ranshe(tmp_path, monkeypatch):
    m = _zamer(tmp_path, monkeypatch, TOCHKA, VYKL)
    bez_klyucha = {k: v for k, v in CFG.items() if k not in ('guard_privyazka', '_why_guard')}                              # настройки до правки
    assert 'привязка_вырождена' not in m and OV.column(m, VYKL)['overlay_status'] == 'легло'
    assert json.dumps(OV.column(m, VYKL), ensure_ascii=False) == json.dumps(OV.column(_zamer(tmp_path, monkeypatch, TOCHKA, bez_klyucha), bez_klyucha), ensure_ascii=False)


def test_vkl_tochka_ne_leglo(tmp_path, monkeypatch):
    c = OV.column(_zamer(tmp_path, monkeypatch, TOCHKA, VKL), VKL)
    assert c['overlay_status'] == 'не легло' and c['легло_по_зоне'] is False, c                                           # спасение по зоне не возвращает
    v = c['привязка_вырождена']
    assert v['причина'].startswith('план стянут в точку') and v['доля_листа'] < 0.05


def test_vkl_zdorovaya_privyazka_ne_tronuta(tmp_path, monkeypatch):
    c = OV.column(_zamer(tmp_path, monkeypatch, ZDOROVAYA, VKL), VKL)
    assert c['overlay_status'] == 'легло' and 'привязка_вырождена' not in c, c


@pytest.mark.parametrize('fit,zhdu', [
    (TOCHKA, 'план занимает'),
    (dict(ZDOROVAYA, residual_mean_px_capped=0.0, inliers_share_le_3px=1.0), 'вырожденная подгонка'),    # (б) без (а)
    (ZDOROVAYA, None),
])
def test_odin_storozh_u_statusa_i_podtyazhki(fit, zhdu):
    R = PT.load_rules()
    _, prichina, _ = PV.vyrozhdena(PLAN, fit, PV.porogi())
    _, u_statusa, _ = PV.vyrozhdena(PLAN, fit, PV.porogi(), ostatok=False)
    assert u_statusa == (prichina if zhdu == 'план занимает' else None)                                  # статус берёт только долю листа
    u_podtyazhki = PT.privyazka_ne_goditsya(PLAN, fit, None, R)
    assert (prichina is None) if zhdu is None else prichina.startswith(zhdu)
    assert (u_podtyazhki or {}).get('prichina') == prichina
    assert PV.porogi() == R                                                                              # пороги — из того же файла


def test_vkl_idealnaya_podgonka_chistogo_chertezha_ostaetsya(tmp_path, monkeypatch):
    """048: компьютерный чертёж лёг идеально (остаток 0,02, доля 1,0), план занимает треть листа — это не точка."""
    c = OV.column(_zamer(tmp_path, monkeypatch, dict(ZDOROVAYA, residual_mean_px_capped=0.02, inliers_share_le_3px=1.0), VKL), VKL)
    assert c['overlay_status'] == 'легло' and 'привязка_вырождена' not in c, c


def test_sudit_ne_po_chemu():
    assert PV.vyrozhdena(PLAN, {'shift_px': [0, 0]}, PV.porogi()) == (None, None, None)
    assert PT.privyazka_ne_goditsya({'levels': []}, TOCHKA, None, PT.load_rules()) is None


def test_net_porogov_gromko(monkeypatch, tmp_path):
    monkeypatch.setattr(PV, 'PRAVILA', (str(tmp_path / 'net.json'),))
    with pytest.raises(FileNotFoundError):
        PV.porogi()


def test_povtor_blednogo_lista_ne_predpochitaet_tochku(monkeypatch):
    """как есть — обычный «не легло», копия 4c стянулась в точку (доли 1,0): брать копию нельзя."""
    obychnyj = {'на_линии': 0.3, 'покрыто': 0.1, 'покрыто_в_зоне': 0.1, 'доля_точек_3px': 0.4}
    tochka = {'на_линии': 1.0, 'покрыто': 0.9, 'покрыто_в_зоне': 0.9, 'доля_точек_3px': 1.0, 'привязка_вырождена': {'причина': 'x', 'доля_листа': 0.0}}
    otvety = [dict(obychnyj), dict(tochka)]
    monkeypatch.setattr(OV, '_measure_once', lambda *a, **k: otvety.pop(0))
    monkeypatch.setattr(OV, '_pale', lambda *a, **k: True)
    monkeypatch.setattr(OV, '_make_4c', lambda sheet, out: out)
    m = OV.measure('plan.json', 'sheet.png', 'out', VKL)
    assert m['вход'] == 'как есть (4c не лучше)' and 'привязка_вырождена' not in m


def _blednyj(monkeypatch, kak_est, kopiya, cfg):
    """`measure` на бледном листе: замеры «как есть» и копии 4c подменены; → (итог, число замеров)."""
    otvety, schet = [dict(kak_est), dict(kopiya)], []
    monkeypatch.setattr(OV, '_measure_once', lambda *a, **k: (schet.append(a[2]), otvety.pop(0))[1])
    monkeypatch.setattr(OV, '_pale', lambda *a, **k: True)
    monkeypatch.setattr(OV, '_make_4c', lambda sheet, out: out)
    monkeypatch.setattr(OV, '_no_room_hint', lambda *a, **k: [])
    return OV.measure('plan.json', 'sheet.png', 'out', cfg), len(schet)


_OBSHCHEE = {'plan': 'plan.json', 'покрыто_в_зоне': 0.9, 'доля_точек_3px': 1.0, 'лишнее_м': 0.0, 'пропущено_м': 0.0}
_V_TOCHKE = dict(_OBSHCHEE, на_линии=1.0, покрыто=0.19, привязка_вырождена={'причина': 'план стянут в точку: x', 'доля_листа': 0.0})
_HOROSHAYA_KOPIYA = dict(_OBSHCHEE, на_линии=0.85, покрыто=0.61)


def test_vkl_tochka_kak_est_status_kopii_ne_berem(monkeypatch):
    """урок N05 (T-20261204-63): сторож снял привязку «как есть», копия 4c «легло» — но дальше путь идёт по привязке «как есть», значит «легло» писать нельзя."""
    m, zamerov = _blednyj(monkeypatch, _V_TOCHKE, _HOROSHAYA_KOPIYA, VKL)
    c = OV.column(m, VKL)
    assert c['overlay_status'] == 'не легло' and c['легло_по_зоне'] is False, c
    assert c['вход'] == 'как есть (привязка негодна, повтор 4c не принят)' and 'привязка_вырождена' in c and zamerov == 1


def test_vykl_blednyj_list_beret_kopiyu_kak_ranshe(monkeypatch):
    """без сторожа ключа `привязка_вырождена` нет: обычное «не легло» + лучшая копия → берётся копия, как было."""
    kak_est = dict(_OBSHCHEE, на_линии=0.3, покрыто=0.1, покрыто_в_зоне=0.1)
    m, zamerov = _blednyj(monkeypatch, kak_est, _HOROSHAYA_KOPIYA, CFG)
    assert m['вход'] == '4c' and OV.column(m, CFG)['overlay_status'] == 'легло' and zamerov == 2
