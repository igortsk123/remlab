"""T-20261206-21 Б-2: ВСЕ входы замера идут через один установщик `try_polnyj.ustanovit_v_kopii` (ТЗ советника `otvet-271` п. 2–3).

Вход 1 — `nalozhenie_poisk` (поиск формы принят) — в `test_zamer_ustanovka.py`. Здесь два других входа писателя замера T-20261206-18-fix (r3):
  • `nalozhenie_itoga` — поиск НЕ принят, замер итога по привязке итога (`bez_poiska`);
  • `zamer_posle_okon` — план переписан ПОСЛЕ замера (раньше — окнами по ряду), замер делается заново тем же листом и привязкой.
Обрыв проверяется после КАЖДОГО действия установки (точки `try_polnyj._kontrol`), тремя способами (исключение, убитый процесс, файловая система без обмена): прежний комплект из пяти файлов — байт в байт,
или новый целиком; загрузчик либо «не измерено» (вход другой), либо свой замер (вход тот же); следующий замер доводит до нового. Печать — по фактическим входам: подмена привязки после замера → «не измерено»."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.append(str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import sostoyanie as SO  # noqa: E402
import try_etazhi as TE  # noqa: E402
import try_polnyj as TP  # noqa: E402
from test_zamer_ustanovka import FIX, PO_OBMENA, SNAP, TOCHKI, TOCHKI_TOT_ZHE, Ctx, _smenit_plan, _zamok_zanyat, komplekt, musor  # noqa: E402

REZHIMY = ('itog', 'okna')
TOCHKI_MEZHDU = TOCHKI + ['mezhdu-pereimenovaniyami']


class CtxV(Ctx):
    """Контекст шага без принятого поиска: исходный лист покупателя — `plans/s1/plan.png` (его берёт печать `sostoyanie`)."""
    sid = 's1'

    def __init__(self, plans: Path, list_: Path, opus: Path):
        self.plans, self.sheet, self.opus = plans, list_, opus


def _vhod(rezhim: str, opus: Path, plans: Path, list_: Path, fit: dict):
    """Один вызов писателя замера (как его зовёт сборка). → строка причины или None (для `okna` причину берём из замера: функция сама ничего не возвращает)."""
    ctx = CtxV(plans, list_, opus)
    pc = opus / 'plan-clean.json'
    if rezhim == 'itog':
        return TE.nalozhenie_itoga(ctx, pc, list_, fit)
    pt = {'zamer': {'ok': True, 'prichina': None, 'list': str(list_), 'fit': fit, 'bez_poiska': True}}
    TE.zamer_posle_okon(ctx, {'plan': str(pc), 'overlay': {}}, pt, None)
    z = json.loads((opus / 'overlay' / 'zamer.json').read_text(encoding='utf-8'))
    return z.get('prichina') if z.get('ustarel') else None


def _sluchai2(rezhim: str, tochki: list) -> list:
    """`okna` при том же плане ничего не делает (окна план не изменили) — только новый вход; `itog` — и тот же (перемер идёт всегда)."""
    novyj = [pytest.param(rezhim, t, True, id=f'{rezhim}-{t}-vhod-drugoj') for t in tochki]
    if rezhim == 'okna':
        return novyj
    return novyj + [pytest.param(rezhim, t, False, id=f'{rezhim}-{t}-vhod-tot-zhe') for t in tochki if t in TOCHKI_TOT_ZHE or t == 'mezhdu-pereimenovaniyami']


@pytest.fixture(scope='module')
def zagotovka2(tmp_path_factory):
    """Папка итога БЕЗ поиска формы с уже установленным замером итога (прежний комплект) + лист покупателя `plans/s1/plan.png` + привязка итога `overlay/fit.json`."""
    base = tmp_path_factory.mktemp('zamer-vhody')
    opus = base / 'opus'
    shutil.copytree(FIX / 'kazan-14137580', opus, ignore=shutil.ignore_patterns('overlay.do-poiska.json'))
    (opus / 'overlay.json').write_text((FIX / 'kazan-14137580' / 'overlay.do-poiska.json').read_text(encoding='utf-8'), encoding='utf-8')
    fit = json.loads((opus / 'poisk-formy' / 'fit-g2.json').read_text(encoding='utf-8'))
    pl = base / 'plans' / 's1'
    pl.mkdir(parents=True)
    shutil.copyfile(opus / 'poisk-formy' / 'list-poisk.png', pl / 'plan.png')
    shutil.rmtree(opus / 'poisk-formy')
    (opus / 'overlay' / 'fit-poisk.json').unlink()
    (opus / 'overlay' / 'fit.json').write_text(json.dumps(fit), encoding='utf-8')
    assert _vhod('itog', opus, base / 'plans', pl / 'plan.png', fit) is None
    assert SO.zagruzit(opus, list_ishodnyj=pl / 'plan.png').zamer.izmereno
    return base


@pytest.fixture
def rabota2(zagotovka2, tmp_path):
    """→ (opus, plans, list_, fit, STARYJ): копия шаблона; STARYJ — прежний комплект байтами."""
    opus, plans = tmp_path / 'opus', tmp_path / 'plans'
    shutil.copytree(zagotovka2 / 'opus', opus, symlinks=True)
    shutil.copytree(zagotovka2 / 'plans', plans)
    fit = json.loads((opus / 'overlay' / 'fit.json').read_text(encoding='utf-8'))
    return opus, plans, plans / 's1' / 'plan.png', fit, komplekt(opus)


def _zagruzit(opus: Path, list_: Path):
    return SO.zagruzit(opus, list_ishodnyj=list_)


@pytest.mark.parametrize('rezhim', REZHIMY)
def test_tochki_obryva_vhoda(rabota2, monkeypatch, rezhim):
    """Каждое действие установки у обоих входов — точка обрыва, и порядок тот же, что у входа «поиск»: без этого ни одно из испытаний ниже ничего не проверяет."""
    opus, plans, list_, fit, _ = rabota2
    _smenit_plan(opus / 'plan-clean.json')
    seen = []
    monkeypatch.setattr(TP, '_kontrol_hook', seen.append)
    assert _vhod(rezhim, opus, plans, list_, fit) is None
    assert seen == TOCHKI


@pytest.mark.parametrize('rezhim', REZHIMY)
def test_zapis_vhoda_obnovlyaet_vse_pyat_failov_i_ne_ostavlyaet_musora(rabota2, rezhim):
    opus, plans, list_, fit, STARYJ = rabota2
    _smenit_plan(opus / 'plan-clean.json')
    assert _vhod(rezhim, opus, plans, list_, fit) is None
    N = komplekt(opus)
    assert all(N[p] != STARYJ[p] for p in ('overlay/walls.csv', 'overlay/zamer.json', 'overlay.json'))
    S = _zagruzit(opus, list_)
    assert S.zamer.izmereno and S.zamer.osnovanie == 'hesh' and not S.poisk_prinyat and musor(opus) == []
    assert not (opus / 'poisk-formy').exists()


@pytest.mark.parametrize('rezhim,tochka,novyj_vhod', [p for r in REZHIMY for p in _sluchai2(r, TOCHKI)])
def test_isklyuchenie_posle_kazhdogo_dejstviya_vhoda(rabota2, monkeypatch, rezhim, tochka, novyj_vhod):
    opus, plans, list_, fit, STARYJ = rabota2
    if novyj_vhod:
        _smenit_plan(opus / 'plan-clean.json')

    def hook(shag):
        if shag == tochka:
            raise OSError(5, f'обрыв после {shag}')
    monkeypatch.setattr(TP, '_kontrol_hook', hook)
    why = _vhod(rezhim, opus, plans, list_, fit)
    K = komplekt(opus)
    if tochka == PO_OBMENA:                                      # обмен уже был: новый комплект целиком, поздний сбой его не отменяет
        assert why is None
        assert json.loads(K['overlay/zamer.json'])['ustarel'] is False and _zagruzit(opus, list_).zamer.izmereno
    else:                                                        # до обмена: ни один из пяти файлов не тронут; `zamer.json` — прежний или метка «устарел» с причиной
        assert why and 'обрыв' in why
        assert {p: b for p, b in K.items() if p != 'overlay/zamer.json'} == {p: b for p, b in STARYJ.items() if p != 'overlay/zamer.json'}
        assert K['overlay/zamer.json'] == STARYJ['overlay/zamer.json'] or json.loads(K['overlay/zamer.json'])['ustarel'] is True
        Z = _zagruzit(opus, list_).zamer
        if novyj_vhod:
            assert not Z.izmereno and Z.prichina and Z.overlay is None and Z.steny is None
    assert musor(opus) == []
    monkeypatch.setattr(TP, '_kontrol_hook', None)
    assert _vhod(rezhim, opus, plans, list_, fit) is None        # повторный замер доводит до нового
    assert _zagruzit(opus, list_).zamer.izmereno and musor(opus) == []


KOD_UBIT2 = ('import os, sys\nsys.path.insert(0, sys.argv[1])\nsys.path.append(sys.argv[2])\nsys.path.insert(0, sys.argv[3])\nimport json\nfrom pathlib import Path\n'
             'import try_polnyj as TP\nimport test_zamer_ustanovka_vhody as V\nV.TE._zamer_timeout = (lambda z: (lambda: max(z(), 900.0)))(V.TE._zamer_timeout)\n'
             'opus, plans = Path(sys.argv[4]), Path(sys.argv[5])\nlist_ = plans / "s1" / "plan.png"\nfit = json.loads((opus / "overlay" / "fit.json").read_text(encoding="utf-8"))\n'
             'if sys.argv[7] == "bez-obmena":\n    def _net(a, b):\n        raise OSError(38, "нет обмена")\n    TP._obmen = _net\n'
             'TP._kontrol_hook = lambda s: os._exit(9) if s == sys.argv[6] else None\n'
             'V._vhod(sys.argv[8], opus, plans, list_, fit)\nsys.exit(0)\n')


def _ubit2(opus: Path, plans: Path, tochka: str, rezhim_fs: str, rezhim: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, '-c', KOD_UBIT2, str(ROOT / 'tools' / 'floorplan'), str(ROOT / 'tools' / 'floorplan' / 'etazhi'), str(Path(__file__).resolve().parent),
                           str(opus), str(plans), tochka, rezhim_fs, rezhim], capture_output=True, text=True)


@pytest.mark.parametrize('rezhim,tochka', [(r, t) for r in REZHIMY for t in TOCHKI])
def test_ubityj_process_posle_kazhdogo_dejstviya_vhoda_zatem_vosstanovlenie(rabota2, rezhim, tochka):
    """Процесс убит (`os._exit`: ни `finally`, ни метки «устарел»): прежний комплект байт в байт (или новый целиком, если обмен был); загрузчик — «не измерено» (план другой); следующий замер доводит до нового."""
    opus, plans, list_, fit, STARYJ = rabota2
    _smenit_plan(opus / 'plan-clean.json')
    r = _ubit2(opus, plans, tochka, 'obmen', rezhim)
    assert r.returncode == 9, r.stderr[-400:]
    if tochka == PO_OBMENA:
        assert komplekt(opus)['overlay/walls.csv'] != STARYJ['overlay/walls.csv'] and _zagruzit(opus, list_).zamer.izmereno
    else:
        assert komplekt(opus) == STARYJ
        Z = _zagruzit(opus, list_).zamer
        assert not Z.izmereno and 'другого плана' in Z.prichina and Z.overlay is None
    assert (musor(opus) != []) == (tochka != 'nachalo')
    assert _vhod(rezhim, opus, plans, list_, fit) is None
    if tochka == PO_OBMENA:                                      # обмен был: замер уже свежий (`zamer_posle_okon` второй раз ничего не делает), брошенную папку убирает ближайшая любая установка
        TP.ustanovit_v_kopii(opus, lambda st, put: None)
    assert _zagruzit(opus, list_).zamer.izmereno and musor(opus) == []


@pytest.mark.parametrize('rezhim,tochka', [(r, t) for r in REZHIMY for t in TOCHKI_MEZHDU])
def test_ubityj_process_vhoda_bez_obmena_zapasnoj_put(rabota2, rezhim, tochka):
    """Файловая система без обмена: два переименования; обрыв между ними — единственное окно (на месте `opus` нет), следующая установка сперва возвращает прежний комплект целиком."""
    opus, plans, list_, fit, STARYJ = rabota2
    _smenit_plan(opus / 'plan-clean.json')
    r = _ubit2(opus, plans, tochka, 'bez-obmena', rezhim)
    assert r.returncode == 9, r.stderr[-400:]
    if tochka == 'mezhdu-pereimenovaniyami':
        assert not opus.exists() and (opus.parent / (opus.name + TP.PREZHNYJ)).exists()
        S = _zagruzit(opus, list_)
        assert not S.zamer.izmereno and S.zamer.prichina and S.plan is None
        TP.ustanovit_v_kopii(opus, lambda st, put: None)
        assert komplekt(opus) == STARYJ and musor(opus) == []
    elif tochka == PO_OBMENA:
        assert _zagruzit(opus, list_).zamer.izmereno
    else:
        assert komplekt(opus) == STARYJ
    assert _vhod(rezhim, opus, plans, list_, fit) is None
    assert _zagruzit(opus, list_).zamer.izmereno and musor(opus) == []


@pytest.mark.parametrize('rezhim', REZHIMY)
def test_pechat_vhoda_po_fakticheskim_vhodam_podmena_privyazki_posle_zamera_ne_izmereno(rabota2, rezhim):
    """Замер записан и признан своим; потом привязка итога (та, что читает загрузчик) заменена — замер больше не свой: «не измерено» с причиной, числа не отдаются."""
    opus, plans, list_, fit, _ = rabota2
    _smenit_plan(opus / 'plan-clean.json')
    assert _vhod(rezhim, opus, plans, list_, fit) is None
    S = _zagruzit(opus, list_)
    assert S.zamer.izmereno and S.fit_put
    f2 = json.loads(S.fit_put.read_text(encoding='utf-8'))
    f2['scale_px_per_unit_cm'] = float(f2['scale_px_per_unit_cm']) * 1.07
    S.fit_put.write_text(json.dumps(f2, ensure_ascii=False), encoding='utf-8')
    Z = _zagruzit(opus, list_).zamer
    assert not Z.izmereno and Z.prichina and Z.overlay is None and Z.steny is None


@pytest.mark.parametrize('rezhim', REZHIMY)
def test_vhod_zamera_pod_zamkom_chuzhaya_kopiya_ne_snositsya(rabota2, tmp_path, rezhim, monkeypatch):
    """Второй установщик на тот же opus, пока замер стоит посреди наполнения своей копии: ждёт замок, чужую копию не сносит; оба результата на месте."""
    import time
    opus, plans, list_, fit, STARYJ = rabota2
    _smenit_plan(opus / 'plan-clean.json')
    flag = tmp_path / 'flag'
    kod = ('import sys, time\nsys.path.insert(0, sys.argv[1])\nsys.path.append(sys.argv[2])\nsys.path.insert(0, sys.argv[3])\nimport json\nfrom pathlib import Path\n'
           'import try_polnyj as TP\nimport test_zamer_ustanovka_vhody as V\nV.TE._zamer_timeout = (lambda z: (lambda: max(z(), 900.0)))(V.TE._zamer_timeout)\n'
           'opus, plans = Path(sys.argv[4]), Path(sys.argv[5])\nfit = json.loads((opus / "overlay" / "fit.json").read_text(encoding="utf-8"))\n'
           'def hook(s):\n    if s == "zamer-shapka":\n        Path(sys.argv[6]).write_text("v kopii")\n        t = time.time()\n'
           '        while not Path(sys.argv[6] + ".go").exists() and time.time() - t < 600:\n            time.sleep(0.05)\n'
           'TP._kontrol_hook = hook\nV._vhod(sys.argv[7], opus, plans, plans / "s1" / "plan.png", fit)\n')
    zanyat = _zamok_zanyat(monkeypatch, opus, flag)
    p = subprocess.Popen([sys.executable, '-c', kod, str(ROOT / 'tools' / 'floorplan'), str(ROOT / 'tools' / 'floorplan' / 'etazhi'), str(Path(__file__).resolve().parent),
                          str(opus), str(plans), str(flag), rezhim], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        t0 = time.time()
        while not flag.exists():                                                       # событие; срок — только страховка от зависания
            assert p.poll() is None, p.communicate()
            assert time.time() - t0 < 600, 'первый процесс не дошёл до середины установки'
            time.sleep(0.05)
        assert [n for n in musor(opus) if '.ustanovka-' in n]
        TP.ustanovit_v_kopii(opus, lambda st, put: (st / 'vtoroj.txt').write_text('второй', encoding='utf-8'))
    finally:
        Path(f'{flag}.go').write_text('')
        out, err = p.communicate(timeout=600)
    assert p.returncode == 0, err[-500:]
    assert zanyat, 'второй не ждал замок'
    assert (opus / 'vtoroj.txt').exists() and _zagruzit(opus, list_).zamer.izmereno and musor(opus) == []
    assert komplekt(opus)['overlay/walls.csv'] != STARYJ['overlay/walls.csv']


def test_privyazka_podmenena_do_kopii_pod_zamkom_zamer_ne_stavitsya(rabota2, monkeypatch):
    """Фактические входы — по копии под замком: привязка итога сменилась уже ПОСЛЕ расчёта замера, но до копии (между ними — ожидание замка). Печать по копии не сходится с привязкой, по которой считали, —
    замер не ставится (`opus` нетронут, `zamer.json` = «устарел» с причиной), а не признаётся «по хешу» чужой привязки."""
    opus, plans, list_, fit, STARYJ = rabota2
    _smenit_plan(opus / 'plan-clean.json')

    def hook(shag):
        if shag == 'nachalo':
            f2 = dict(fit, scale_px_per_unit_cm=float(fit['scale_px_per_unit_cm']) * 1.07)
            (opus / 'overlay' / 'fit-ruki.json').write_text(json.dumps(f2), encoding='utf-8')
    monkeypatch.setattr(TP, '_kontrol_hook', hook)
    why = _vhod('itog', opus, plans, list_, fit)
    assert why and 'привязка замера' in why, why
    K = komplekt(opus)
    assert {p: b for p, b in K.items() if p != 'overlay/zamer.json'} == {p: b for p, b in STARYJ.items() if p != 'overlay/zamer.json'}
    assert json.loads(K['overlay/zamer.json'])['ustarel'] is True and musor(opus) == []
