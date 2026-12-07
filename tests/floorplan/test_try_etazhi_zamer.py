"""T-20261206-16 (дыры Д1 и Д3 в сборке /try, уборка; разрешение владельца TG 3663 ❓2).

Д1 — после принятого поиска формы `nalozhenie_poisk` обновлял `overlay.png`, `ink.json`, `overlay.json`, а `overlay/walls.csv` (его читает В3: классы стен) оставался от замера ДО поиска и подтяжки
(живой kazan-14137580: walls.csv 06:49, overlay.json 09:36; w3 «доля на чернилах» 0.078 против нынешних ~1.0). Теперь все четыре файла — из одного вызова `overlay_po_poisku` (один план, один лист,
одна привязка), с хешами в `overlay.json['zamer']` и `overlay/zamer.json`; не вышло — замер помечен устаревшим, файлы прежние.
Д3 — `proverki_po_mestu` меряет план ДО подтяжки и подменяла им `col['overlay']`, по которому В3 и целостность судили итоговые стены. Теперь замер до подтяжки — `col['overlay_do_podtyazhki']`
(с пометкой), а `col['overlay']` ставит `zamer_posle_podtyazhki`: замер итоговых стен после подтяжки (или помеченный `ustarel`).

Папки — настоящие итоги T-20261206-12 (`fixtures/zamer_poisk/<лист>`: kazan-14137580, ramenskoe-14604549): план после и до подтяжки, выправленный лист, привязка найденного положения, прежний walls.csv и
overlay.json. `overlay_po_poisku`, `vetka_fit`, `overlay_status` — настоящие (из репо, как в снимке); подменён только стык со снимком воронки в `try_polnyj.po_mestu` (в нём тот же `overlay_po_poisku.kolonka`,
здесь он зовётся напрямую по плану до подтяжки). Каждый тест красный до правки: прежний walls.csv не равен замеру итога; col['overlay'] = замеру до подтяжки."""
import csv
import hashlib
import json
import os
import shutil
import time
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.append(str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import overlay_po_poisku as OP  # noqa: E402
import try_etazhi as TE  # noqa: E402
import try_polnyj as TP  # noqa: E402

SNAP = ROOT / 'tools' / 'floorplan' / 'etazhi' / 'steny' / 'work'          # в репо overlay_status.py и vetka_fit.py лежат рядом — как в снимке
FIX = Path(__file__).resolve().parent / 'fixtures' / 'zamer_poisk'
LISTY = ['kazan-14137580', 'ramenskoe-14604549']
OT = 'план ДО подтяжки (под него искали место); не замер итоговых стен'


class Ctx:
    py = sys.executable
    vdir = SNAP


def sha(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def papka(tmp_path: Path, name: str):
    """`opus` как после шага подтяжки, ДО `nalozhenie_poisk`: прежние overlay.json (замер до поиска) и overlay/walls.csv. → (opus, poisk, старый walls.csv байтами, старый overlay.json текстом)."""
    opus = tmp_path / 'opus'
    shutil.copytree(FIX / name, opus, ignore=shutil.ignore_patterns('overlay.do-poiska.json'))
    staryj = (FIX / name / 'overlay.do-poiska.json').read_text(encoding='utf-8')
    (opus / 'overlay.json').write_text(staryj, encoding='utf-8')
    poisk = {'sheet2': str(opus / 'poisk-formy' / 'list-poisk.png'), 'fit_g2': json.loads((opus / 'poisk-formy' / 'fit-g2.json').read_text(encoding='utf-8'))}
    return opus, poisk, (opus / 'overlay' / 'walls.csv').read_bytes(), staryj


def ids_csv(p: Path) -> set:
    return {r['стена'] for r in csv.DictReader(p.open(encoding='utf-8')) if r.get('длина_px')}


def ids_plana(p: Path) -> set:
    return {w['id'] for lv in json.loads(p.read_text(encoding='utf-8'))['levels'] for w in lv['walls']}


@pytest.mark.parametrize('name', LISTY)
def test_d1_walls_csv_i_overlay_json_ot_odnogo_zamera(tmp_path, name):
    opus, poisk, walls_do, _ = papka(tmp_path, name)
    pc = opus / 'plan-clean.json'
    assert TE.nalozhenie_poisk(Ctx, pc, poisk) is None
    ov = json.loads((opus / 'overlay.json').read_text(encoding='utf-8'))
    wcsv = opus / 'overlay' / 'walls.csv'
    nezav = OP.kolonka(str(SNAP), str(pc), poisk['sheet2'], str(tmp_path / 'nezavisimo'), poisk['fit_g2'])          # тот же план, лист и привязка — отдельный вызов
    assert wcsv.read_bytes() == (tmp_path / 'nezavisimo' / 'walls.csv').read_bytes() != walls_do, 'walls.csv — от замера итога, не прежний'
    assert {k: v for k, v in ov.items() if k not in ('privyazka', 'zamer', 'sostoyanie')} == nezav, 'overlay.json — тот же замер'
    assert ids_csv(wcsv) == ids_plana(pc), 'стены walls.csv — стены плана после подтяжки'
    z = ov['zamer']
    assert z['ustarel'] is False and z['plan_sha256'] == sha(pc) and z['walls_csv_sha256'] == sha(wcsv) and z['fit_sha256'] == sha(opus / 'poisk-formy' / 'fit-g2.json')
    assert z['sheet_sha256'] == sha(poisk['sheet2']) and json.loads((opus / 'overlay' / 'zamer.json').read_text(encoding='utf-8')) == z, 'хеши — и в overlay.json, и в zamer.json'
    assert (opus / 'overlay' / 'walls.do-poiska.csv').read_bytes() == walls_do, 'прежний walls.csv — рядом с суффиксом .do-poiska'


@pytest.mark.parametrize('name', LISTY)
def test_d1_pechat_sostoyanie_i_zagruzchik_t15(tmp_path, name):
    """Писатель замера кладёт в overlay.json печать `sostoyanie` (T-15): загрузчик признаёт замер по хешу; план изменился — «не измерено» с причиной, не ноль."""
    import sostoyanie as SO
    opus, poisk, _, _ = papka(tmp_path, name)
    pc = opus / 'plan-clean.json'
    assert TE.nalozhenie_poisk(Ctx, pc, poisk) is None
    ov = json.loads((opus / 'overlay.json').read_text(encoding='utf-8'))
    fit, _imya = SO.fit_itoga(opus)
    pe = dict(ov[SO.PECHAT])
    assert pe.pop('fit_zamera') == SO.hesh_privyazki(json.loads((opus / 'poisk-formy' / 'fit-g2.json').read_text(encoding='utf-8'))), 'в печати — хеш привязки, по которой мерили'
    assert pe == SO.pechat(json.loads(pc.read_text(encoding='utf-8')), opus / 'poisk-formy' / 'list-poisk.png', fit)
    S = SO.zagruzit(opus)
    assert S.zamer.izmereno and S.zamer.osnovanie == 'hesh', S.zamer.prichina
    assert len(S.zamer.steny) == len(ids_plana(pc)), 'walls.csv — стены плана после подтяжки'
    pc.write_text(pc.read_text(encoding='utf-8').replace('"walls"', '"walls" ', 1), encoding='utf-8')     # план «другой» по хешу (канон JSON тот же — меняем содержимое)
    plan = json.loads(pc.read_text(encoding='utf-8'))
    plan['levels'][0]['walls'][0]['id'] = 'чужая'
    pc.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
    Z = SO.zagruzit(opus).zamer
    assert not Z.izmereno and Z.prichina and Z.overlay is None


@pytest.mark.parametrize('name', LISTY)
def test_d1_prezhnij_walls_csv_ne_ot_plana_posle_podtyazhki(tmp_path, name):
    """Дефект до правки, на настоящей папке: walls.csv от замера до поиска не совпадает с замером итога — классы стен (вход В3) врали."""
    opus, poisk, walls_do, _ = papka(tmp_path, name)
    nezav = OP.kolonka(str(SNAP), str(opus / 'plan-clean.json'), poisk['sheet2'], str(tmp_path / 'nezavisimo'), poisk['fit_g2'])
    assert nezav['overlay_status']
    assert walls_do != (tmp_path / 'nezavisimo' / 'walls.csv').read_bytes()


@pytest.mark.parametrize('name', LISTY)
def test_d1_povtor_sborki_prezhnie_ostayutsya_pervymi(tmp_path, name):
    opus, poisk, walls_do, _ = papka(tmp_path, name)
    pc = opus / 'plan-clean.json'
    assert TE.nalozhenie_poisk(Ctx, pc, poisk) is None and TE.nalozhenie_poisk(Ctx, pc, poisk) is None
    assert (opus / 'overlay' / 'walls.do-poiska.csv').read_bytes() == walls_do, 'второй проход не затирает самый первый walls.csv'


@pytest.mark.parametrize('name', LISTY)
def test_d1_poisk_bez_privyazki_ili_zamer_ne_vyshel_nichego_ne_trogaem(tmp_path, name):
    """−контроль: перемер невозможен (нет привязки найденного положения) — walls.csv, overlay.json, ink.json побайтно прежние, нет walls.do-poiska.csv; zamer.json = «устарел» с хешем плана."""
    opus, poisk, walls_do, staryj = papka(tmp_path, name)
    pc = opus / 'plan-clean.json'
    (opus / 'overlay' / 'ink.json').write_text('{"staroe": 1}', encoding='utf-8')
    why = TE.nalozhenie_poisk(Ctx, pc, {'sheet2': poisk['sheet2'], 'fit_g2': None})
    assert why and 'нет выправленного листа или привязки' in why
    assert (opus / 'overlay' / 'walls.csv').read_bytes() == walls_do and (opus / 'overlay.json').read_text(encoding='utf-8') == staryj
    assert (opus / 'overlay' / 'ink.json').read_text(encoding='utf-8') == '{"staroe": 1}' and not (opus / 'overlay' / 'walls.do-poiska.csv').exists()
    z = json.loads((opus / 'overlay' / 'zamer.json').read_text(encoding='utf-8'))
    assert z == {'ustarel': True, 'prichina': why, 'plan_sha256': sha(pc)}


@pytest.mark.parametrize('name', LISTY)
def test_d1_zamer_ne_proveren_vse_ili_nichego(tmp_path, name):
    """−контроль: лист без чернил → замер «не проверено»: ничего из файлов наложения не заменено (ни кадр, ни walls.csv, ни overlay.json), замер помечен устаревшим."""
    import cv2
    import numpy as np
    opus, poisk, walls_do, staryj = papka(tmp_path, name)
    pc = opus / 'plan-clean.json'
    pust = tmp_path / 'pusto.png'
    cv2.imwrite(str(pust), np.full((600, 800, 3), 255, np.uint8))
    why = TE.nalozhenie_poisk(Ctx, pc, dict(poisk, sheet2=str(pust)))
    assert why and 'не проверено' in why, why
    assert (opus / 'overlay' / 'walls.csv').read_bytes() == walls_do and (opus / 'overlay.json').read_text(encoding='utf-8') == staryj
    assert json.loads((opus / 'overlay' / 'zamer.json').read_text(encoding='utf-8'))['ustarel'] is True


def _po_mestu_do_podtyazhki(tmp_path, monkeypatch, opus, poisk, name):
    """`proverki_po_mestu` с настоящим замером плана ДО подтяжки (тот же `overlay_po_poisku.kolonka`, что внутри `try_polnyj.po_mestu`) → (col после, замер до подтяжки)."""
    plan_do = opus / 'plan-clean.do-podtyazhki.json'
    kol_do = OP.kolonka(str(SNAP), str(plan_do), poisk['sheet2'], str(tmp_path / 'do'), poisk['fit_g2'])
    monkeypatch.setattr(TP, 'po_mestu', lambda ctx, plan, sheet2, fit: {'verdict': 'проверено', 'guard': {'исход': 'готово'}, 'overlay': kol_do, 'do': {}})
    monkeypatch.setattr(TP, 'snimok_ne_repo', lambda vdir: [])
    sw = tmp_path / 'try-po-mestu.json'
    sw.write_text(json.dumps({'po_mestu': {'enabled': True}}), encoding='utf-8')
    col = {'plan': opus / 'plan-clean.json', 'guard': {'исход': 'на правку'}, 'verdict': 'звонок Нал', 'fit': None,
           'overlay': json.loads((FIX / name / 'overlay.do-poiska.json').read_text(encoding='utf-8'))}
    pt = {'stroka': '', 'svodka': {}, 'mesto': {'plan': str(plan_do), 'sheet2': poisk['sheet2'], 'fit': poisk['fit_g2']}}
    return col, pt, kol_do, sw


@pytest.mark.parametrize('name', LISTY)
def test_d3_col_overlay_tolko_zamer_itogovyh_sten_do_podtyazhki_otdelno(tmp_path, monkeypatch, name):
    opus, poisk, _, _ = papka(tmp_path, name)
    pc = opus / 'plan-clean.json'
    col, pt, kol_do, sw = _po_mestu_do_podtyazhki(tmp_path, monkeypatch, opus, poisk, name)
    pt['zamer'] = {'ok': TE.nalozhenie_poisk(Ctx, pc, poisk) is None, 'prichina': None}
    assert pt['zamer']['ok']
    TE.proverki_po_mestu(SimpleNamespace(shagi={}, vdir=tmp_path), col, pt, switch=sw)
    assert col['overlay_do_podtyazhki'] == dict(kol_do, zamer_ot=OT)                         # место ДО подтяжки — отдельно и с пометкой
    assert col['overlay'] != dict(kol_do, zamer_ot=OT) and 'zamer_ot' not in col['overlay']                  # `overlay` проверками до подтяжки не подменён
    TE.zamer_posle_podtyazhki(SimpleNamespace(opus=opus), col, pt)
    post = json.loads((opus / 'overlay.json').read_text(encoding='utf-8'))
    assert col['overlay'] == post and col['overlay']['zamer']['plan_sha256'] == sha(pc) and 'ustarel' not in col['overlay']       # В3-вход = замер после подтяжки
    assert {k: v for k, v in post.items() if k not in ('privyazka', 'zamer', 'sostoyanie')} != kol_do, 'замер итога и замер до подтяжки — разные числа'
    assert col['overlay_do_podtyazhki']['overlay_status'] == kol_do['overlay_status']


@pytest.mark.parametrize('name', LISTY)
def test_d3_hesh_plana_razoshelsya_zamer_pomechen_ustarevshim(tmp_path, monkeypatch, name):
    """−контроль: план изменился после замера (хеш не тот) — `col['overlay']` не выдаётся за замер итога: прежний с `ustarel` и причиной."""
    opus, poisk, _, staryj = papka(tmp_path, name)
    pc = opus / 'plan-clean.json'
    assert TE.nalozhenie_poisk(Ctx, pc, poisk) is None
    pc.write_text(pc.read_text(encoding='utf-8') + '\n', encoding='utf-8')
    col = {'plan': pc, 'overlay': json.loads(staryj)}
    TE.zamer_posle_podtyazhki(SimpleNamespace(opus=opus), col, {'mesto': {}, 'zamer': {'ok': True, 'prichina': None}})
    assert col['overlay']['ustarel'] is True and 'другого плана' in col['overlay']['ustarel_prichina']
    assert {k: v for k, v in col['overlay'].items() if not k.startswith('ustarel')} == json.loads(staryj)


@pytest.mark.parametrize('name', LISTY)
def test_d3_zamer_ne_vyshel_col_pomechen_ustarevshim(tmp_path, name):
    opus, _, _, staryj = papka(tmp_path, name)
    col = {'plan': opus / 'plan-clean.json', 'overlay': json.loads(staryj)}
    TE.zamer_posle_podtyazhki(SimpleNamespace(opus=opus), col, {'mesto': {}, 'zamer': {'ok': False, 'prichina': 'наложение по найденному положению: сбой'}})
    assert col['overlay'] == dict(json.loads(staryj), ustarel=True, ustarel_prichina='наложение по найденному положению: сбой')


@pytest.mark.parametrize('pt', [None, {'stroka': '', 'svodka': {}}])
def test_d3_net_poiska_col_ne_tronut(tmp_path, pt):
    """−контроль: поиск формы не принят (нет `pt['zamer']`) — `col` побайтно прежний, walls.csv не тронут (шаг его не зовёт)."""
    opus, _, walls_do, staryj = papka(tmp_path, 'kazan-14137580')
    col = {'plan': opus / 'plan-clean.json', 'overlay': json.loads(staryj)}
    antes = json.loads(json.dumps({'overlay': col['overlay']}))
    TE.zamer_posle_podtyazhki(SimpleNamespace(opus=opus), col, pt)
    assert {'overlay': col['overlay']} == antes and set(col) == {'plan', 'overlay'}
    assert (opus / 'overlay' / 'walls.csv').read_bytes() == walls_do and not (opus / 'overlay' / 'zamer.json').exists()


class CtxItog(Ctx):
    """Контекст шага без принятого поиска: исходный лист покупателя — `plans/<sid>/plan.png` (его берёт печать `sostoyanie`, как `try_vtoroj_prohod._list_pokupatelya`)."""
    sid = "s1"
    plans = None
    sheet = None


@pytest.mark.parametrize('name', LISTY)
def test_itog_bez_poiska_zamer_perezapisan_po_plane_posle_podtyazhki_i_zagruzchik_priznaet(tmp_path, name):
    """T-18-fix п. 2: поиск формы НЕ принят (нет poisk-formy/, fit-poisk.json), подтяжка переписала plan-clean.json → `nalozhenie_itoga` перемеряет итог: walls.csv, overlay.json, печать sostoyanie, хеши;
    загрузчик (T-15) признаёт замер по хешу, а не «старше входа»; `poisk-formy/` не создаётся (иначе поиск считался бы принятым). До правки: замер старше плана — «замер старше входа»."""
    import sostoyanie as SO
    opus, poisk, walls_do, _ = papka(tmp_path, name)
    fit = poisk["fit_g2"]
    pl = tmp_path / "plans" / "s1"
    pl.mkdir(parents=True)
    list_ = pl / "plan.png"
    shutil.copyfile(poisk["sheet2"], list_)
    shutil.rmtree(opus / "poisk-formy")
    (opus / "overlay" / "fit-poisk.json").unlink()
    pc = opus / "plan-clean.json"
    sleduyushchij = pc.stat().st_mtime + 5

    os.utime(pc, (sleduyushchij, sleduyushchij))                   # подтяжка переписала план ПОСЛЕ замера — как в боевой сборке
    do = SO.zagruzit(opus, list_ishodnyj=list_)
    assert not do.zamer.izmereno and "старше входа" in (do.zamer.prichina or ""), do.zamer.prichina
    ctx = CtxItog()
    ctx.plans = tmp_path / "plans"
    ctx.sheet = list_
    assert TE.nalozhenie_itoga(ctx, pc, list_, fit) is None
    assert not (opus / "poisk-formy").exists(), "без поиска папка поиска не создаётся"
    ov = json.loads((opus / "overlay.json").read_text(encoding="utf-8"))
    wcsv = opus / "overlay" / "walls.csv"
    assert wcsv.read_bytes() != walls_do and ids_csv(wcsv) == ids_plana(pc), "walls.csv — стены плана после подтяжки"
    z = ov["zamer"]
    assert z["ustarel"] is False and z["plan_sha256"] == sha(pc) and z["walls_csv_sha256"] == sha(wcsv)
    assert json.loads((opus / "overlay" / "zamer.json").read_text(encoding="utf-8")) == z
    S = SO.zagruzit(opus, list_ishodnyj=list_)
    assert S.zamer.izmereno and S.zamer.osnovanie == "hesh" and not S.poisk_prinyat, S.zamer.prichina
    assert len(S.zamer.steny) == len(ids_plana(pc))
    # −контроль: замер не вышел (нет листа) — файлы прежние, замер помечен устаревшим с причиной, загрузчик не измерено
    opus2, poisk2, walls_do2, _ = papka(tmp_path / "k", name)
    why = TE.nalozhenie_itoga(ctx, opus2 / "plan-clean.json", tmp_path / "net-lista.png", poisk2["fit_g2"])
    assert why and (opus2 / "overlay" / "walls.csv").read_bytes() == walls_do2
    assert json.loads((opus2 / "overlay" / "zamer.json").read_text(encoding="utf-8"))["ustarel"] is True


@pytest.mark.parametrize('name', LISTY)
def test_itog_okna_pereopisali_plan_posle_zamera_zamer_perezapisan_po_itogovomu_planu(tmp_path, name):
    """T-18-fix п. 2: `okna_po_ryadu` переписывает plan-clean.json ПОСЛЕ замера итога — `zamer_posle_okon` меряет заново тем же листом и привязкой (на переигровке orenburg/krasnodar: «замер от другого плана»);
    план окнами не менялся — замер не трогается (байт в байт)."""
    import sostoyanie as SO
    opus, poisk, _, _ = papka(tmp_path, name)
    pl = tmp_path / "plans" / "s1"
    pl.mkdir(parents=True)
    list_ = pl / "plan.png"
    shutil.copyfile(poisk["sheet2"], list_)
    shutil.rmtree(opus / "poisk-formy")
    (opus / "overlay" / "fit-poisk.json").unlink()
    ctx = CtxItog()
    ctx.plans = tmp_path / "plans"
    ctx.sheet = list_
    pc = opus / "plan-clean.json"
    assert TE.nalozhenie_itoga(ctx, pc, list_, poisk["fit_g2"]) is None
    pt = {"zamer": {"ok": True, "prichina": None, "list": str(list_), "fit": poisk["fit_g2"], "bez_poiska": True}}
    col = {"plan": str(pc), "overlay": {}}
    do = {f: (opus / f).read_bytes() for f in ("overlay.json", "overlay/walls.csv")}
    TE.zamer_posle_okon(ctx, col, pt, None)                                  # окна план не меняли
    assert {f: (opus / f).read_bytes() for f in do} == do and "ustarel" not in col["overlay"]
    plan = json.loads(pc.read_text(encoding="utf-8"))
    plan["okna_po_ryadu_proba"] = 1
    pc.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")                         # окна переписали план
    assert not SO.zagruzit(opus, list_ishodnyj=list_).zamer.izmereno
    TE.zamer_posle_okon(ctx, col, pt, None)
    S = SO.zagruzit(opus, list_ishodnyj=list_)
    assert S.zamer.izmereno and S.zamer.osnovanie == "hesh", S.zamer.prichina
    assert col["overlay"]["zamer"]["plan_sha256"] == TE._sha_plana(pc) and not col["overlay"].get("ustarel")


@pytest.mark.parametrize('name', LISTY)
def test_itog_plan_pereopisan_do_zamera_collect_bez_heshej_perezamer_po_privyazke_itoga(tmp_path, name):
    """T-18-fix п. 2 (sterlitamak/salavat на переигровке): подтяжка ничего не изменила, но правила/правки человека переписали plan-clean.json ПОСЛЕ замера `collect` (в нём хешей нет) — замер старше плана;
    `zamer_posle_okon` перемеряет по привязке итога (`col[fit]`) и листу сборки; загрузчик признаёт замер по хешу."""
    import sostoyanie as SO
    opus, poisk, _, _ = papka(tmp_path, name)
    pl = tmp_path / "plans" / "s1"
    pl.mkdir(parents=True)
    list_ = pl / "plan.png"
    shutil.copyfile(poisk["sheet2"], list_)
    shutil.rmtree(opus / "poisk-formy")
    (opus / "overlay" / "fit-poisk.json").unlink()
    (opus / "overlay" / "fit.json").write_text(json.dumps(poisk["fit_g2"]), encoding="utf-8")
    pc = opus / "plan-clean.json"
    t = time.time() - 50
    os.utime(opus / "overlay.json", (t - 50, t - 50))
    os.utime(pc, (t, t))                                          # план переписан после замера collect
    assert not SO.zagruzit(opus, list_ishodnyj=list_).zamer.izmereno
    ctx = CtxItog()
    ctx.plans = tmp_path / "plans"
    ctx.sheet = list_
    col = {"plan": str(pc), "fit": str(opus / "overlay" / "fit.json"), "overlay": {}}
    TE.zamer_posle_okon(ctx, col, None, None)
    S = SO.zagruzit(opus, list_ishodnyj=list_)
    assert S.zamer.izmereno and S.zamer.osnovanie == "hesh" and not S.poisk_prinyat, S.zamer.prichina
    assert col["overlay"]["zamer"]["plan_sha256"] == TE._sha_plana(pc)


@pytest.mark.parametrize('name', LISTY)
def test_pechat_po_fakticheskim_vhodam_podmena_fit_ruki_posle_peremera_ne_izmereno_i_raznye_vhody_ustarel(tmp_path, monkeypatch, name):
    """Совет 269 условие Б: печать — хеши листа и привязки, по которым МЕРИЛИ; расходятся со входами загрузчика (привязка итога `SO.fit_itoga`, лист покупателя) — замер не пишется, `zamer.json` = «устарел» с причиной.
    −контроль: подменить fit-ruki ПОСЛЕ перемера — загрузчик «не измерено» (печать не сходится). Таймаут перемера (подставной subprocess.run) — «устарел», файлы прежние."""
    import subprocess
    import sostoyanie as SO
    def sobrat(k):
        opus, poisk, walls_do, _ = papka(tmp_path / k, name)
        pl = tmp_path / k / "plans" / "s1"
        pl.mkdir(parents=True)
        list_ = pl / "plan.png"
        shutil.copyfile(poisk["sheet2"], list_)
        shutil.rmtree(opus / "poisk-formy")
        (opus / "overlay" / "fit-poisk.json").unlink()
        ctx = CtxItog()
        ctx.plans = tmp_path / k / "plans"
        ctx.sheet = list_
        return opus, poisk, walls_do, list_, ctx
    # 1. привязка перемера ≠ привязке итога у загрузчика (fit-ruki.json другой масштаб)
    opus, poisk, walls_do, list_, ctx = sobrat("a")
    fr = json.loads((opus / "overlay" / "fit-ruki.json").read_text(encoding="utf-8"))
    fit_chuzhoj = dict(poisk["fit_g2"], scale_px_per_unit_cm=poisk["fit_g2"]["scale_px_per_unit_cm"] * 1.07)
    why = TE.nalozhenie_itoga(ctx, opus / "plan-clean.json", list_, fit_chuzhoj)
    assert why and "привязка замера" in why and (opus / "overlay" / "walls.csv").read_bytes() == walls_do
    assert json.loads((opus / "overlay" / "zamer.json").read_text(encoding="utf-8"))["ustarel"] is True
    # 2. лист перемера ≠ листу покупателя у загрузчика
    opus, poisk, walls_do, list_, ctx = sobrat("b")
    drugoj = tmp_path / "b" / "drugoj.png"
    drugoj.write_bytes(list_.read_bytes() + b"x")
    why = TE.nalozhenie_itoga(ctx, opus / "plan-clean.json", drugoj, poisk["fit_g2"])
    assert why and "лист замера" in why and (opus / "overlay" / "walls.csv").read_bytes() == walls_do
    # 3. подмена fit-ruki после перемера — загрузчик не признаёт замер
    opus, poisk, walls_do, list_, ctx = sobrat("c")
    assert TE.nalozhenie_itoga(ctx, opus / "plan-clean.json", list_, poisk["fit_g2"]) is None
    assert SO.zagruzit(opus, list_ishodnyj=list_).zamer.izmereno
    fr = json.loads((opus / "overlay" / "fit-ruki.json").read_text(encoding="utf-8"))
    fr["scale_px_per_unit_cm"] = fr["scale_px_per_unit_cm"] * 1.05
    (opus / "overlay" / "fit-ruki.json").write_text(json.dumps(fr), encoding="utf-8")
    Z = SO.zagruzit(opus, list_ishodnyj=list_).zamer
    assert not Z.izmereno and "другого входа" in (Z.prichina or ""), Z.prichina
    # 4. таймаут перемера — «устарел», файлы прежние, секунды в ctx.shagi
    opus, poisk, walls_do, list_, ctx = sobrat("d")
    ctx.shagi = {}
    def vis(*a, **k):
        assert k["timeout"] == 120.0
        raise subprocess.TimeoutExpired(a[0], k["timeout"])
    monkeypatch.setattr(TE.subprocess, "run", vis)
    why = TE.nalozhenie_itoga(ctx, opus / "plan-clean.json", list_, poisk["fit_g2"])
    assert why and "TimeoutExpired" in why and (opus / "overlay" / "walls.csv").read_bytes() == walls_do
    assert json.loads((opus / "overlay" / "zamer.json").read_text(encoding="utf-8"))["ustarel"] is True and "perezamer_itoga" in ctx.shagi


@pytest.mark.parametrize('name', LISTY)
def test_pechat_pri_poiske_fit_g2_podmena_posle_zamera_i_chuzhaya_privyazka_pri_zapisi_ne_izmereno(tmp_path, name):
    """Astra 10 (блок Б при ПРИНЯТОМ поиске): замер шёл по `poisk-formy/fit-g2.json`; печать `fit_zamera` обязана совпасть с привязкой листа, которую отдаёт загрузчик (`S.fit_lista`).
    ЗАПИСЬ: привязка замера с другими affine-полями, чем у итога, — загрузчик отдал бы привязку итога, замер «другой привязки» не пишется (файлы прежние, `zamer.json` = устарел).
    ЧТЕНИЕ: подмена fit-g2.json ПОСЛЕ замера (и с теми же affine, и с другими) — «не измерено», не «свежий» замер."""
    import sostoyanie as SO
    opus, poisk, walls_do, _ = papka(tmp_path / 'a', name)                                   # запись: чужая привязка
    chuzhaya = dict(poisk['fit_g2'], scale_px_per_unit_cm=poisk['fit_g2']['scale_px_per_unit_cm'] * 1.07)
    why = TE.nalozhenie_poisk(Ctx, opus / 'plan-clean.json', dict(poisk, fit_g2=chuzhaya))
    assert why and 'привязк' in why and (opus / 'overlay' / 'walls.csv').read_bytes() == walls_do, why
    assert json.loads((opus / 'overlay' / 'zamer.json').read_text(encoding='utf-8'))['ustarel'] is True
    for k, izmenit in (('b', lambda g: dict(g, sheet_px=[g['sheet_px'][0] + 1, g['sheet_px'][1]])),               # чтение: те же affine-поля, другая привязка листа — загрузчик берёт её, не та, по которой мерили
                       ('c', lambda g: dict(g, shift_px=[g['shift_px'][0] + 3, g['shift_px'][1]]))):           # сдвиг на 3 px; affine-поля другие → загрузчик откатывается к привязке итога (= той, по которой мерили в фикстурах) — замер остаётся признанным
        opus, poisk, _, _ = papka(tmp_path / k, name)
        assert TE.nalozhenie_poisk(Ctx, opus / 'plan-clean.json', poisk) is None
        S = SO.zagruzit(opus)
        assert S.zamer.izmereno and S.zamer.osnovanie == 'hesh' and S.poisk_prinyat, S.zamer.prichina
        g2p = opus / 'poisk-formy' / 'fit-g2.json'
        g2p.write_text(json.dumps(izmenit(json.loads(g2p.read_text(encoding='utf-8')))), encoding='utf-8')
        Z = SO.zagruzit(opus).zamer
        if k == 'b':
            assert not Z.izmereno and 'другого входа' in (Z.prichina or '') and 'привязка листа поиска' in (Z.prichina or ''), (k, Z.prichina)
        else:                                                                                                  # fit_lista = fit итога; замер шёл по привязке с тем же хешем (проверено выше при записи) — не ложная тревога
            assert Z.izmereno == (SO.hesh_privyazki(SO.zagruzit(opus).fit_lista) == json.loads((opus / 'overlay.json').read_text(encoding='utf-8'))[SO.PECHAT]['fit_zamera']), (k, Z.prichina)


@pytest.mark.parametrize('ruki', [None, {'fit': None}])
def test_list_bez_privyazki_zamer_ne_izmeren_s_prichinoj_bez_isklyucheniya(tmp_path, monkeypatch, ruki):
    """T-20261207-12 (perm-10586785, «чернил не найдено»): привязки нет, окна переписали план — было «замер после окон не вышел: IsADirectoryError: '.'» и «устарел».
    Стало: «не измерен» с причиной, перемер не запускается, файлы наложения не тронуты, загрузчик отдаёт ту же причину. −контроль перемера при живой привязке — тесты выше."""
    import sostoyanie as SO
    opus, _, _, _ = papka(tmp_path, LISTY[0])
    shutil.rmtree(opus / "poisk-formy")
    (opus / "overlay" / "fit-poisk.json").unlink(missing_ok=True)
    for f in ("fit-ruki.json", "zamer.json"):
        (opus / "overlay" / f).unlink(missing_ok=True)
    (opus / "overlay" / "fit.json").write_text(json.dumps({"found": "не проверено", "причина": "чернил не найдено"}, ensure_ascii=False), encoding="utf-8")
    ov = {"overlay_status": "не проверено", "причина": "чернил не найдено"}
    (opus / "overlay.json").write_text(json.dumps(ov, ensure_ascii=False), encoding="utf-8")
    pc = opus / "plan-clean.json"
    t = time.time() - 50
    os.utime(opus / "overlay.json", (t - 50, t - 50))
    os.utime(pc, (t, t))                                          # план переписан после замера (окна)
    do = {f: (opus / f).read_bytes() for f in ("overlay.json", "overlay/walls.csv")}
    monkeypatch.setattr(TE, "_perezamer", lambda *a, **k: pytest.fail("без привязки перемер не запускается"))
    col = {"plan": str(pc), "fit": None, "overlay": dict(ov)}
    TE.zamer_posle_okon(CtxItog(), col, None, ruki)
    why = col["overlay"]["ne_izmeren"]
    assert why == "не измерен: нет привязки плана к листу (чернил не найдено)"
    assert "ustarel" not in col["overlay"] and col["overlay"]["overlay_status"] == "не проверено"
    assert {f: (opus / f).read_bytes() for f in do} == do
    S = SO.zagruzit(opus)
    assert not S.zamer.izmereno and S.zamer.prichina == why, S.zamer.prichina
