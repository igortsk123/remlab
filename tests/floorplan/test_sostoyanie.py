"""Загрузчик согласованного состояния задания (T-20261206-15; tools/floorplan/etazhi/sostoyanie.py).
Папка — настоящий итог kazan-14137580 (прогон 100 с заменой, T-20261206-12, `on/run/try-s_FO31vwbWCYhZ8v/opus`): `plan-clean.json` после пластилина, `overlay.json`, `overlay/{fit,fit-ruki,fit-poisk}.json`, `overlay/walls.csv`,
`poisk-formy/{fit-g2.json,list-poisk.png}`. Время файлов в тестах задаётся явно (копирование и git сбрасывают mtime).
В настоящей папке `walls.csv` старше плана (06:49 против 09:36: после поиска формы его не пересчитали, дыра Д1 уборки /try) — загрузчик это видит как «не измерено», а не принимает стены прежнего плана за итоговые."""
import json
import os
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import kadr_proverki as KP  # noqa: E402
import list_plana as LP  # noqa: E402
import plan_ruki as PRK  # noqa: E402
import sostoyanie as SO  # noqa: E402

FIX = ROOT / 'tests' / 'floorplan' / 'fixtures' / 'sostoyanie_kazan14137580' / 'opus'
T0 = 1_780_000_000                                          # секунд; входам — T0, замеру — T0 + 60


def vremya(p: Path, dt: float) -> None:
    os.utime(p, ns=(int((T0 + dt) * 1e9),) * 2)


def papka(tmp_path, zamer_dt=60.0, walls_dt=60.0) -> Path:
    """копия итога; входы (план, привязки, лист поиска) — на T0, overlay.json — на T0+zamer_dt, walls.csv — на T0+walls_dt."""
    opus = tmp_path / 'opus'
    shutil.copytree(FIX, opus)
    for p in opus.rglob('*'):
        if p.is_file():
            vremya(p, 0.0)
    vremya(opus / 'overlay.json', zamer_dt)
    vremya(opus / 'overlay' / 'walls.csv', walls_dt)
    return opus


def s_pechatyu(opus: Path, **kw) -> Path:
    """писатель замера, каким его должен сделать T-16: кладёт в overlay.json печать хешей плана, листа и привязки, по которым считал."""
    S = SO.zagruzit(opus, **kw)
    ov = json.loads((opus / 'overlay.json').read_text(encoding='utf-8'))
    ov[SO.PECHAT] = SO.pechat(S.plan, kw.get('list_ishodnyj') if S.list_put is None else S.list_put, S.fit)
    (opus / 'overlay.json').write_text(json.dumps(ov, ensure_ascii=False), encoding='utf-8')
    vremya(opus / 'overlay.json', 60.0)
    return opus


# --- что отдаёт загрузчик ---------------------------------------------------------------------------------------------------------------------
def test_nastoyashchaya_papka_otdayot_plan_list_privyazku(tmp_path):
    S = SO.zagruzit(papka(tmp_path))
    assert S.plan_put.name == 'plan-clean.json' and S.plan['levels'] and S.plan_hesh
    assert S.fit_imya == 'fit-ruki.json' and S.fit['scale_px_per_unit_cm'] == 0.961813 and S.fit['found'] == 'frame'      # привязка итога — как у сайта (T-20261206-09)
    assert S.poisk_prinyat and S.list_vypryamlen and S.list_put.name == 'list-poisk.png' and S.list_hesh      # поиск формы принят — лист плана выправленный
    assert S.fit_lista['residual_median_px'] == 0.0                                                          # привязка на нём — fit-g2.json, не итоговая
    assert S.fit_hesh and S.fit_hesh == SO.hesh_privyazki(dict(S.fit, residual_median_px=99.0))              # невязки хеш привязки не меняют


def test_bez_poiska_list_ishodnyj_i_prostaya_privyazka(tmp_path):
    opus = papka(tmp_path)
    (opus / 'overlay' / 'fit-poisk.json').unlink()
    g = np.zeros((20, 30), np.uint8)
    S = SO.zagruzit(opus, list_ishodnyj=g)
    assert not S.poisk_prinyat and not S.list_vypryamlen and S.fit_lista == S.fit and S.list_hesh == SO.hesh_lista(g)


def test_hesh_lista_massiv_razmer_tot_zhe_soderzhimoe_drugoe():
    a = np.zeros((20, 30), np.uint8)
    b = a.copy()
    b[3, 4] = 1
    assert SO.hesh_lista(a) != SO.hesh_lista(b) and SO.hesh_lista(a) == SO.hesh_lista(a.copy())


# --- замер: свой / не измерен ------------------------------------------------------------------------------------------------------------------
def test_zamer_svoj_po_vremeni(tmp_path):
    S = SO.zagruzit(papka(tmp_path))
    Z = S.zamer
    assert Z.izmereno and Z.osnovanie == 'vremya' and Z.prichina is None
    assert Z.overlay['на_линии'] == 0.988 and Z.steny and Z.steny[0]['стена'] == 'w1'


def test_nastoyashchaya_papka_kak_est_walls_csv_starshe_plana_ne_izmereno(tmp_path):
    """дыра Д1: после поиска формы overlay.json пересчитан, walls.csv — нет (06:49 против 09:36)."""
    opus = papka(tmp_path, zamer_dt=60.0, walls_dt=-3 * 3600.0)
    Z = SO.zagruzit(opus).zamer
    assert not Z.izmereno and Z.status == 'ne_izmereno' and 'walls.csv' in Z.prichina and 'старше' in Z.prichina
    assert Z.overlay is None and Z.steny is None                     # не ноль и не «плохо»: числа не отдаются


def test_zamer_po_heshu_svoj_i_perezhivaet_kopirovanie_bez_vremeni(tmp_path):
    opus = s_pechatyu(papka(tmp_path))
    Z = SO.zagruzit(opus).zamer
    assert Z.izmereno and Z.osnovanie == 'hesh'
    kopiya = tmp_path / 'kopiya'
    shutil.copytree(opus, kopiya, copy_function=shutil.copyfile)     # без сохранения времени: хеш не зависит от mtime
    for p in kopiya.rglob('*'):
        if p.is_file():
            vremya(p, 0.0)
    vremya(kopiya / 'overlay.json', 0.0)                              # у замера и входов одно время — не «старше»
    vremya(kopiya / 'overlay' / 'walls.csv', 0.0)
    assert SO.zagruzit(kopiya).zamer.izmereno


# --- −контроли: замер чужой ----------------------------------------------------------------------------------------------------------------------
def test_minus_zamer_ot_drugogo_plana_po_heshu(tmp_path):
    opus = s_pechatyu(papka(tmp_path))
    plan = json.loads((opus / 'plan-clean.json').read_text(encoding='utf-8'))
    w = plan['levels'][0]['walls'][0]
    w['to'] = [w['to'][0] + 0.05, w['to'][1]]                          # другой план: одна стена на 5 см длиннее
    (opus / 'plan-clean.json').write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
    vremya(opus / 'plan-clean.json', 0.0)
    Z = SO.zagruzit(opus).zamer
    assert not Z.izmereno and Z.osnovanie == 'hesh' and 'план' in Z.prichina and Z.overlay is None


def test_minus_zamer_starshe_plana_po_vremeni(tmp_path):
    opus = papka(tmp_path)
    vremya(opus / 'plan-clean.json', 120.0)                           # план переписан ПОСЛЕ замера (подтяжка, пластилин)
    Z = SO.zagruzit(opus).zamer
    assert not Z.izmereno and Z.osnovanie == 'vremya' and 'plan-clean.json' in Z.prichina


def test_minus_list_togo_zhe_razmera_no_drugoj_vypryamlennyj(tmp_path):
    opus = s_pechatyu(papka(tmp_path))
    import cv2
    put = opus / 'poisk-formy' / 'list-poisk.png'
    im = cv2.imread(str(put), cv2.IMREAD_UNCHANGED)
    cv2.imwrite(str(put), np.ascontiguousarray(im[::-1]))              # тот же размер, другой лист (перевёрнут)
    assert cv2.imread(str(put), cv2.IMREAD_UNCHANGED).shape == im.shape
    vremya(put, 0.0)
    Z = SO.zagruzit(opus).zamer
    assert not Z.izmereno and Z.osnovanie == 'hesh' and 'лист' in Z.prichina


def test_minus_list_ishodnyj_togo_zhe_razmera_no_drugoj(tmp_path):
    opus = papka(tmp_path)
    (opus / 'overlay' / 'fit-poisk.json').unlink()
    a = np.zeros((20, 30), np.uint8)
    b = a.copy()
    b[5, 5] = 255
    s_pechatyu(opus, list_ishodnyj=a)
    assert SO.zagruzit(opus, list_ishodnyj=a).zamer.izmereno
    Z = SO.zagruzit(opus, list_ishodnyj=b).zamer
    assert not Z.izmereno and 'лист' in Z.prichina


def test_minus_zamer_ot_drugoj_privyazki_po_heshu(tmp_path):
    opus = s_pechatyu(papka(tmp_path))
    fr = json.loads((opus / 'overlay' / 'fit-ruki.json').read_text(encoding='utf-8'))
    fr['scale_px_per_unit_cm'] = 0.93164                               # масштаб до правок человека (fit.json) вместо итогового
    (opus / 'overlay' / 'fit-ruki.json').write_text(json.dumps(fr), encoding='utf-8')
    vremya(opus / 'overlay' / 'fit-ruki.json', 0.0)
    Z = SO.zagruzit(opus).zamer
    assert not Z.izmereno and 'привязка' in Z.prichina


def test_minus_net_privyazki(tmp_path):
    opus = papka(tmp_path)
    for n in ('fit-ruki.json', 'fit.json'):
        (opus / 'overlay' / n).unlink()
    S = SO.zagruzit(opus)
    assert S.fit is None and not S.zamer.izmereno and 'нет привязки' in S.zamer.prichina


def test_minus_net_zamera_i_net_plana(tmp_path):
    opus = papka(tmp_path)
    (opus / 'overlay.json').unlink()
    assert 'нет overlay.json' in SO.zagruzit(opus).zamer.prichina
    opus2 = papka(tmp_path / 'b')
    (opus2 / 'plan-clean.json').unlink()
    assert 'нет плана' in SO.zagruzit(opus2).zamer.prichina


# --- потребители берут одно и то же -------------------------------------------------------------------------------------------------------------
def test_tri_potrebitelya_odno_reshenie_na_nastoyashchej_papke(tmp_path):
    opus = papka(tmp_path)
    S = SO.zagruzit(opus)
    fit, imya = KP.itog_fit(opus)
    assert imya == S.fit_imya and fit == S.fit                                       # кадр проверки
    import cv2
    g = np.zeros((1083, 1254), np.uint8)
    L = LP.list_po_progonu(opus, g)                                                   # лист плана
    assert L['vypryamlen'] and L['put'] == str(S.list_put) and L['fit'] == S.fit_lista
    assert PRK.fit_posle_pravok(opus / 'overlay' / 'fit.json', None, None) == opus / 'overlay' / 'fit.json'          # без журнала — привязка до правок, как раньше
    with pytest.raises(ValueError):
        PRK.fit_posle_pravok(opus / 'overlay' / 'fit.json', None, opus / 'net-zhurnala.json')                          # fit-ruki есть, журнала нет — отказ при сомнении
    assert PRK.fit_poisk(opus / 'overlay' / 'fit.json') == SO.fit_poisk(opus / 'overlay' / 'fit.json') == opus / 'overlay' / 'fit-poisk.json'
    assert cv2 is not None


# --- T-20261206-21: загрузчик читает то, что пишет писатель замера (T-16): zamer.json (ustarel) и хеш walls.csv ----------------------------------------
# Настоящая связка: писатель `try_etazhi.nalozhenie_poisk` (настоящий `overlay_po_poisku`, как в test_try_etazhi_zamer.py) на настоящей папке итога kazan-14137580 → `sostoyanie.zagruzit`.
# Подмена walls.csv ставит ему НОВОЕ время: «старше входа» её не ловит — ловит только хеш.
FIX_ZAMER = ROOT / 'tests' / 'floorplan' / 'fixtures' / 'zamer_poisk'
SNAP = ROOT / 'tools' / 'floorplan' / 'etazhi' / 'steny' / 'work'


class _Ctx:
    py = sys.executable
    vdir = SNAP


def _zapis(tmp_path, name='kazan-14137580'):
    """папка как после шага подтяжки (прежний замер до поиска) → писатель замера → (opus, poisk, plan-clean.json). Замер записан писателем: overlay.json (печать, `zamer`), overlay/zamer.json, walls.csv."""
    import try_etazhi as TE
    opus = tmp_path / 'opus'
    shutil.copytree(FIX_ZAMER / name, opus, ignore=shutil.ignore_patterns('overlay.do-poiska.json'))
    (opus / 'overlay.json').write_text((FIX_ZAMER / name / 'overlay.do-poiska.json').read_text(encoding='utf-8'), encoding='utf-8')
    poisk = {'sheet2': str(opus / 'poisk-formy' / 'list-poisk.png'), 'fit_g2': json.loads((opus / 'poisk-formy' / 'fit-g2.json').read_text(encoding='utf-8'))}
    pc = opus / 'plan-clean.json'
    assert TE.nalozhenie_poisk(_Ctx, pc, poisk) is None
    return opus, poisk, pc


def _zj(opus: Path) -> dict:
    return json.loads((opus / 'overlay' / 'zamer.json').read_text(encoding='utf-8'))


def test_zapis_pisatelya_zagruzchik_priznayot_svoj_zamer_po_heshu(tmp_path):
    """+контроль всех −контролей ниже: что записал писатель, то загрузчик признаёт (хеш walls.csv в обоих файлах совпал с диском)."""
    opus, _, _ = _zapis(tmp_path)
    ov = json.loads((opus / 'overlay.json').read_text(encoding='utf-8'))
    assert _zj(opus)['ustarel'] is False and _zj(opus)['walls_csv_sha256'] == ov['zamer']['walls_csv_sha256'] == SO._sha((opus / 'overlay' / 'walls.csv').read_bytes())
    Z = SO.zagruzit(opus).zamer
    assert Z.izmereno and Z.osnovanie == 'hesh' and Z.prichina is None and Z.steny


def test_minus_podmenyonnyj_walls_csv_ne_izmereno_s_prichinoj(tmp_path):
    """walls.csv заменён после замера (другие байты, новое время, печать плана/листа/привязки цела): «не измерено» с причиной, числа не отдаются."""
    opus, _, _ = _zapis(tmp_path)
    w = opus / 'overlay' / 'walls.csv'
    w.write_bytes(w.read_bytes() + b'w9,99,99,99\n')
    S = SO.zagruzit(opus)
    Z = S.zamer
    assert not Z.izmereno and Z.status == 'ne_izmereno' and 'walls.csv' in Z.prichina and 'хеш' in Z.prichina
    assert Z.overlay is None and Z.steny is None                                  # не ноль и не «плохо»
    assert S.plan and S.fit and S.list_put                                         # остальное состояние читается как раньше


def test_minus_walls_csv_podmenyon_bez_pechati_tozhe(tmp_path):
    """печати `sostoyanie` нет (запасной путь по времени), но хеш walls.csv записан — подмена всё равно видна."""
    opus, _, _ = _zapis(tmp_path)
    ov = json.loads((opus / 'overlay.json').read_text(encoding='utf-8'))
    ov.pop(SO.PECHAT)
    (opus / 'overlay.json').write_text(json.dumps(ov, ensure_ascii=False), encoding='utf-8')
    assert SO.zagruzit(opus).zamer.izmereno                                         # без подмены — замер свой (по времени)
    (opus / 'overlay' / 'walls.csv').write_text('стена\nw1\n', encoding='utf-8')
    Z = SO.zagruzit(opus).zamer
    assert not Z.izmereno and 'walls.csv' in Z.prichina and 'хеш' in Z.prichina


def test_minus_udalyonnyj_walls_csv_ne_izmereno(tmp_path):
    """хеш записан, а файла нет (потерян после замера): раньше `izmereno` с steny=None, теперь «не измерено» с причиной."""
    opus, _, _ = _zapis(tmp_path)
    (opus / 'overlay' / 'walls.csv').unlink()
    Z = SO.zagruzit(opus).zamer
    assert not Z.izmereno and 'walls.csv нет' in Z.prichina and 'хеш записан' in Z.prichina and Z.overlay is None and Z.steny is None


def test_minus_ustarel_posle_neudachnogo_peremera_ne_izmereno_prichina_iz_fajla(tmp_path):
    """второй перемер не вышел (нет привязки найденного положения): писатель пометил `zamer.json` = ustarel, файлы замера прежние (и сами по себе «свежие»). Загрузчик: не измерено, причина — из файла писателя."""
    import try_etazhi as TE
    opus, poisk, pc = _zapis(tmp_path)
    assert SO.zagruzit(opus).zamer.izmereno
    why = TE.nalozhenie_poisk(_Ctx, pc, {'sheet2': poisk['sheet2'], 'fit_g2': None})
    assert why and _zj(opus)['ustarel'] is True
    Z = SO.zagruzit(opus).zamer
    assert not Z.izmereno and 'устаревш' in Z.prichina and why in Z.prichina and Z.overlay is None and Z.steny is None


def test_minus_ustarel_na_prezhnej_papke_bez_pechati(tmp_path):
    """папка со старым замером (без печати и хешей, как до T-16) + `zamer.json` = ustarel: раньше загрузчик решал по времени и признавал замер; теперь — не измерено с причиной файла."""
    opus = papka(tmp_path)
    assert SO.zagruzit(opus).zamer.izmereno
    (opus / 'overlay' / 'zamer.json').write_text(json.dumps({'ustarel': True, 'prichina': 'перемер не вышел: нет листа', 'plan_sha256': 'x'}, ensure_ascii=False), encoding='utf-8')
    Z = SO.zagruzit(opus).zamer
    assert not Z.izmereno and 'перемер не вышел: нет листа' in Z.prichina and Z.overlay is None


def test_minus_komplekt_smeshan_hesh_v_zamer_json_i_overlay_json_raznye(tmp_path):
    """обрыв установки: `zamer.json` от одного замера, `overlay.json[zamer]` от другого — комплект смешан, «не измерено»."""
    opus, _, _ = _zapis(tmp_path)
    z = _zj(opus)
    z['walls_csv_sha256'] = '0' * 64
    (opus / 'overlay' / 'zamer.json').write_text(json.dumps(z, ensure_ascii=False), encoding='utf-8')
    Z = SO.zagruzit(opus).zamer
    assert not Z.izmereno and 'смешан' in Z.prichina


def test_minus_zamer_json_ne_chitaetsya(tmp_path):
    opus, _, _ = _zapis(tmp_path)
    (opus / 'overlay' / 'zamer.json').write_text('{oborvano', encoding='utf-8')
    Z = SO.zagruzit(opus).zamer
    assert not Z.izmereno and 'zamer.json не читается' in Z.prichina


def test_staraya_papka_bez_zamer_json_i_hesha_kak_prezhde(tmp_path):
    """старые папки (нет `zamer.json`, нет хеша) — прежнее поведение: решает порядок времени; новые проверки им не мешают."""
    opus = papka(tmp_path)
    assert not (opus / 'overlay' / 'zamer.json').exists()
    assert SO.zagruzit(opus).zamer.izmereno


# --- поправки Astra 06.12 (otvet-2 § 1): нет walls.csv — не измерено и без хеша; противоречивые метаданные; восстановленное целиком прежнее состояние — не отказ ----------------
def _komplekt(opus: Path) -> dict:
    """замер как набор файлов писателя: overlay.json, overlay/zamer.json, overlay/walls.csv (байты)."""
    return {p: (opus / p).read_bytes() for p in ('overlay.json', 'overlay/zamer.json', 'overlay/walls.csv')}


def _vernut(opus: Path, komplekt: dict) -> None:
    for p, b in komplekt.items():
        (opus / p).write_bytes(b)


def test_minus_net_walls_csv_bez_zapisannogo_hesha_ne_izmereno(tmp_path):
    """старая папка (ни печати, ни хеша), walls.csv нет: раньше `izmereno` со steny=None, теперь «не измерено» с причиной (стен замера нет)."""
    opus = papka(tmp_path)
    assert SO.zagruzit(opus).zamer.izmereno
    (opus / 'overlay' / 'walls.csv').unlink()
    Z = SO.zagruzit(opus).zamer
    assert not Z.izmereno and 'walls.csv нет' in Z.prichina and 'хеш записан' not in Z.prichina and Z.overlay is None and Z.steny is None


def test_minus_metadannye_protivorechat_plan_v_dvuh_failah(tmp_path):
    opus, _, _ = _zapis(tmp_path)
    z = _zj(opus)
    z['plan_sha256'] = '1' * 64
    (opus / 'overlay' / 'zamer.json').write_text(json.dumps(z, ensure_ascii=False), encoding='utf-8')
    Z = SO.zagruzit(opus).zamer
    assert not Z.izmereno and 'смешан' in Z.prichina and 'plan_sha256' in Z.prichina


def test_minus_zamer_json_est_a_v_overlay_json_net_zamer(tmp_path):
    """обрыв установки: `zamer.json` новый, `overlay.json` прежний (без `zamer`) — смесь."""
    opus, _, _ = _zapis(tmp_path)
    ov = json.loads((opus / 'overlay.json').read_text(encoding='utf-8'))
    ov.pop('zamer')
    (opus / 'overlay.json').write_text(json.dumps(ov, ensure_ascii=False), encoding='utf-8')
    Z = SO.zagruzit(opus).zamer
    assert not Z.izmereno and 'смешан' in Z.prichina and 'overlay/zamer.json есть' in Z.prichina


def test_minus_v_overlay_json_zamer_est_a_zamer_json_net(tmp_path):
    opus, _, _ = _zapis(tmp_path)
    (opus / 'overlay' / 'zamer.json').unlink()
    Z = SO.zagruzit(opus).zamer
    assert not Z.izmereno and 'смешан' in Z.prichina and 'overlay.json[zamer] есть' in Z.prichina


def test_minus_zamer_json_plan_ne_tot_chto_seichas(tmp_path):
    """хеш плана записан писателем, а план на диске уже другой (печати `sostoyanie` нет — запасной путь): не измерено, причина называет план."""
    opus, _, pc = _zapis(tmp_path)
    ov = json.loads((opus / 'overlay.json').read_text(encoding='utf-8'))
    ov.pop(SO.PECHAT)
    (opus / 'overlay.json').write_text(json.dumps(ov, ensure_ascii=False), encoding='utf-8')
    assert SO.zagruzit(opus).zamer.izmereno
    plan = json.loads(pc.read_text(encoding='utf-8'))
    plan['levels'][0]['walls'][0]['id'] = 'чужая'
    pc.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
    Z = SO.zagruzit(opus).zamer
    assert not Z.izmereno and 'другого плана' in Z.prichina


def test_vosstanovlennoe_celikom_prezhnee_sostoyanie_ne_otkaz(tmp_path):
    """после сбоя установки откатили ВЕСЬ прежний согласованный комплект (те же байты трёх файлов, тот же план, лист, привязка) — это свой замер, не «не измерено»."""
    opus, _, _ = _zapis(tmp_path)
    staryj = _komplekt(opus)
    (opus / 'overlay' / 'walls.csv').write_text('стена\nw1\n', encoding='utf-8')                  # установка дошла до walls.csv…
    z = _zj(opus)
    z['walls_csv_sha256'] = SO._sha(b'novyj')
    (opus / 'overlay' / 'zamer.json').write_text(json.dumps(z, ensure_ascii=False), encoding='utf-8')     # …и до zamer.json
    assert not SO.zagruzit(opus).zamer.izmereno                                                   # промежуточное состояние — не измерено
    _vernut(opus, staryj)                                                                         # восстановили целиком
    Z = SO.zagruzit(opus).zamer
    assert Z.izmereno and Z.osnovanie == 'hesh' and Z.steny and Z.prichina is None


def test_minus_vosstanovlen_ne_ves_komplekt_ili_vhody_uzhe_drugie(tmp_path):
    """восстановлено не всё (нет walls.csv) — отказ; восстановлено всё, но план уже другой — отказ: отказ только по несовпадению с тем, что есть сейчас."""
    opus, _, pc = _zapis(tmp_path)
    staryj = _komplekt(opus)
    chast = {k: v for k, v in staryj.items() if k != 'overlay/walls.csv'}
    (opus / 'overlay' / 'walls.csv').write_text('стена\nw1\n', encoding='utf-8')
    _vernut(opus, chast)
    assert not SO.zagruzit(opus).zamer.izmereno                                                   # walls.csv — чужой
    _vernut(opus, staryj)
    assert SO.zagruzit(opus).zamer.izmereno
    plan = json.loads(pc.read_text(encoding='utf-8'))
    plan['levels'][0]['walls'][0]['id'] = 'чужая'
    pc.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')                         # план после подтяжки уже другой
    Z = SO.zagruzit(opus).zamer
    assert not Z.izmereno and Z.prichina and Z.overlay is None
