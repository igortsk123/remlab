"""Подключение защиты подтяжки к второму проходу /try (T-20261205-30): `try_podtyazhka_novogo` — точка `podtyazhka_fn` из `try_vtoroj_prohod` под ключом `podtyazhka_novogo`.
$0, без сети: полный путь (`schitat`/`install`) и сборка (`peresobrat`) — заглушки на папках во `tmp_path`; сама защита — настоящий `podtyazhka_posle` на синтетике.
Проверяется: ключ выкл — вызов шага ровно как был (побайтно), ключ вкл — подтяжка зовётся до мерки и решения; мера сайта хуже → ставится план ДО (и его наложение), лучше → ПОСЛЕ (−контроль);
нет входа подтяжки — ничего не зовём; сбой меры или положение по поиску формы — исключение (шаг не заменяет); выбранный план отдаётся повторной сборке явно — `ctx.podtyazhka_gotovaya` — и становится выходом шага подтяжки (T-30 fix 2), флаг снимается.
T-30 fix (живая проба sochi 06.12): полный путь по данной привязке ищет замер первого прохода (`ov-storozh.json`) РЯДОМ с мерным планом — заглушка полного пути проверяет это настоящей `try_polnyj.zamer_pervogo`,
а отдельный тест гонит НАСТОЯЩИЙ `try_polnyj.schitat/install` на снимке-заглушке (без подмены `polnyj_fn`); нет замера первого прохода — исключение до счёта."""
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_podtyazhka_posle as TPP  # noqa: E402  (синтетика защиты: _plan, _dt, FIT, заглушки проверок)
import test_try_vtoroj_prohod as TV  # noqa: E402  (Fx и заглушки второго прохода)
from test_try_vtoroj_prohod import fx  # noqa: E402,F401  (фикстура)
import try_podtyazhka_novogo as PN  # noqa: E402
import test_try_polnyj as B  # noqa: E402  (снимок-заглушка и папка прогона настоящего полного пути)
import test_try_po_mestu as TPM  # noqa: E402
import try_polnyj as TP  # noqa: E402

PP = TPP.PP
MERA = {2.06: ('легло', 0.80), 2.0: ('легло', 0.70)}          # мера сайта по положению внутренней стены: ПОСЛЕ (2,0) на линии ниже, чем ДО (2,06)


def _j(p, obj):
    Path(p).write_text(json.dumps(obj, ensure_ascii=False), encoding='utf-8')


def _sborka(ctx, col2):
    """Повторная сборка, как настоящая `build_result`: идёт от копий-входов и ПЕРЕПИСЫВАЕТ `plan-clean.json` планом «до подтяжки» (вход подтяжки), а шаг `podtyazhka_sten` затем либо отдаёт
    выход, выбранный защитой (`ctx.podtyazhka_gotovaya` — настоящая `try_etazhi._podtyazhka_gotovaya`), либо молчит (флага нет — как на коде до T-30 fix 2: затёртый план остаётся)."""
    import try_etazhi as TE
    pc = Path(col2['plan'])
    bak, zp = pc.with_name(PN.BAK), pc.with_name('podtyazhka.json')
    raw = bak.read_text(encoding='utf-8')
    pc.write_text(raw, encoding='utf-8')
    gotov = getattr(ctx, 'podtyazhka_gotovaya', None)
    if gotov is not None:
        TE._podtyazhka_gotovaya({'pc': pc, 'fp': Path(col2['fit']), 'bak': bak, 'zp': zp, 'raw': raw}, gotov)
    return pc


class Mir:
    """Папка одного задания: opus/ с планом ПОСЛЕ, входом подтяжки (ДО), журналом, привязкой; заглушки полного пути и сборки; всё, что зовут, — в `zv`."""

    def __init__(self, tmp, mera=None, tyanuli=True, chuzhoj_zhurnal=False, pervyj=True):
        import cv2
        import numpy as np
        self.wd, self.opus, self.run = tmp / 'wd', tmp / 'wd' / 'opus', tmp / 'run'
        for d in (self.wd, self.opus, self.run):
            d.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(self.wd / 'sheet.png'), np.full((400, 500), 255, np.uint8))
        self.do, self.posle = TPP._plan(w5x=2.06), TPP._plan(w5x=2.0)
        self.mera = mera or MERA
        self.zv: list = []
        self.ctx = SimpleNamespace(opus=self.opus, wd=self.wd, run=self.run, sheet=self.wd / 'sheet.png')
        _j(self.opus / 'fit.json', TPP.FIT)
        raw = json.dumps(self.posle, ensure_ascii=False)
        (self.opus / 'plan-clean.json').write_text(raw, encoding='utf-8')
        if tyanuli:
            _j(self.opus / 'plan-clean.do-podtyazhki.json', self.do)
            _j(self.opus / 'podtyazhka.json', {'vyhod_sha': hashlib.sha256((raw + ('x' if chuzhoj_zhurnal else '')).encode('utf-8')).hexdigest()})
        self.col2 = {'plan': str(self.opus / 'plan-clean.json'), 'fit': str(self.opus / 'fit.json'), 'overlay': {}}
        if pervyj:                                                    # полный путь второго прохода по новому плану оставил замер, который видел сторож (`vtoroj-prohod/polnyj/`)
            (self.opus / 'vtoroj-prohod' / 'polnyj').mkdir(parents=True)
            _j(self.opus / 'vtoroj-prohod' / 'polnyj' / 'ov-storozh.json', {'overlay_status': 'легло', 'pervyj': 1})

    def polnyj(self, ctx, plan_path=None, out='polnyj', mesto=None):
        if mesto:
            assert TP.zamer_pervogo(plan_path)['pervyj'] == 1         # как настоящий путь по данной привязке: замер первого прохода — рядом с мерным планом (нет — SystemExit → «не посчитан»)
        plan =json.loads(Path(plan_path).read_text(encoding='utf-8'))
        st, nl = self.mera[round(TPP._w(plan, 'w5')['from'][0], 2)]
        d = self.opus / out
        (d / 'overlay').mkdir(parents=True, exist_ok=True)
        _j(d / 'plan-clean.json', plan)
        _j(d / 'overlay.json', {'overlay_status': st, 'на_линии': nl})
        (d / 'overlay' / 'walls.csv').write_text('стена,класс\n', encoding='utf-8')
        self.zv.append(('polnyj', out, mesto[1:] == (self.ctx.sheet, Path(self.col2['fit'])) if mesto else None))
        return None

    def install(self, opus, run, src='polnyj', **kw):                 # kw — start/snap/sheet из `pasport_kw` (в сборке снимок старта задания есть — T-18-pasport)
        self.zv.append(('install', src))
        for n in ('plan-clean.json', 'overlay.json'):
            (Path(opus) / n).write_bytes((Path(opus) / src / n).read_bytes())
        return {}

    def peresobrat(self):
        self.zv.append(('peresobrat', getattr(self.ctx, 'podtyazhka_gotovaya', None) is not None))
        plan = json.loads(_sborka(self.ctx, self.col2).read_text(encoding='utf-8'))
        return dict(self.col2, w5=TPP._w(plan, 'w5')['from'][0]), {'sobrano': True}

    def fn(self):
        return PN.sdelat(self.peresobrat, polnyj_fn=self.polnyj, install_fn=self.install)

    def vyzvat(self):
        return self.fn()(self.ctx, self.col2, {'res': 1}, {})


@pytest.fixture(autouse=True)
def _zashchita_s_zaglushkami(monkeypatch):
    """Настоящая защита, но с проверками-заглушками (общие проверки и целостность — как в её тестах) и готовым расстоянием до чернил."""
    nastoyashchaya = PP.podtyanut_posle

    def f(plan_do, plan_posle, g, fit, rules=None, **kw):
        kw.setdefault('proverki', TPP._vse_horosho)
        kw.setdefault('celostnost', TPP._celostnost_net)
        kw.setdefault('dt', TPP._dt())
        return nastoyashchaya(plan_do, plan_posle, g, fit, rules, **kw)
    monkeypatch.setattr(PP, 'podtyanut_posle', f)


def test_mera_sajta_nizhe_stavitsya_plan_do_i_ego_nalozhenie(tmp_path):
    m = Mir(tmp_path)
    col2, res2 = m.vyzvat()
    assert col2['w5'] == 2.06 and res2 == {'sobrano': True}                                          # итог — ДО целиком (на линии 0,80 → 0,70 — хуже)
    ust = [z for z in m.zv if z[0] == 'install']
    assert len(ust) == 1 and json.loads((m.opus / ust[0][1] / 'overlay.json').read_text(encoding='utf-8'))['на_линии'] == 0.80   # наложение ДО, не ПОСЛЕ
    assert ('peresobrat', True) in m.zv and not hasattr(m.ctx, 'podtyazhka_gotovaya')                  # сборке выбранный план отдан явно, флаг снят
    zh = json.loads((m.opus / 'vtoroj-prohod' / 'podtyazhka-posle.json').read_text(encoding='utf-8'))
    assert zh['reshenie'] == 'otkat' and 'мера сайта' in zh['prichina']
    assert all(z[2] is True for z in m.zv if z[0] == 'polnyj')                                        # мера считалась по ДАННОЙ привязке и листу


def test_mera_sajta_luchshe_stavitsya_posle_kontrol(tmp_path):
    m = Mir(tmp_path, mera={2.06: ('частично', 0.70), 2.0: ('легло', 0.80)})
    col2, _ = m.vyzvat()
    assert col2['w5'] == 2.0
    ust = [z for z in m.zv if z[0] == 'install']
    assert json.loads((m.opus / ust[0][1] / 'overlay.json').read_text(encoding='utf-8'))['на_линии'] == 0.80
    assert json.loads((m.opus / 'vtoroj-prohod' / 'podtyazhka-posle.json').read_text(encoding='utf-8'))['reshenie'] == 'prinyato'


@pytest.mark.parametrize('kak', ['net_vhoda', 'chuzhoj_zhurnal'])
def test_podtyazhka_nichego_ne_sdelala_nichego_ne_zovem(tmp_path, kak):
    m = Mir(tmp_path, tyanuli=(kak != 'net_vhoda'), chuzhoj_zhurnal=(kak == 'chuzhoj_zhurnal'))
    col2, res2 = m.vyzvat()
    assert (col2, res2) == (m.col2, {'res': 1}) and m.zv == []


def test_mera_ne_posschitalas_isklyuchenie(tmp_path):
    m = Mir(tmp_path)
    m.polnyj = lambda *a, **k: 'etazhi: полный путь сторожа не посчитан (rc=1)'
    with pytest.raises(Exception) as e:
        m.vyzvat()
    assert 'мера' in str(e.value) or 'сбой' in str(e.value) or 'полный путь' in str(e.value)
    assert not hasattr(m.ctx, 'podtyazhka_gotovaya') and ('peresobrat', True) not in m.zv                  # план на место раннера не ставили


def test_polozhenie_po_poisku_formy_otkaz_pri_somnenii(tmp_path):
    m = Mir(tmp_path)
    _j(m.opus / 'fit-poisk.json', {'found': 'prinyat', 'scale_px_per_unit_cm': 1.0})
    with pytest.raises(RuntimeError, match='поиска формы'):
        m.vyzvat()
    assert m.zv == []
    _j(m.opus / 'fit-poisk.json', {'found': 'ne_prinyat'})                                            # −контроль: поиск не принят — идём как обычно
    assert m.vyzvat()[0]['w5'] == 2.06


def test_flag_snimaetsya_dazhe_pri_sboe_sborki(tmp_path):
    m = Mir(tmp_path)

    def plohaya():
        assert m.ctx.podtyazhka_gotovaya['plan'] == m.do                                               # выбранный план (ДО: мера хуже) передан явно
        raise ValueError('сборка упала')
    with pytest.raises(ValueError):
        PN.sdelat(plohaya, polnyj_fn=m.polnyj, install_fn=m.install)(m.ctx, m.col2, {}, {})
    assert not hasattr(m.ctx, 'podtyazhka_gotovaya')


def test_vybrannyj_plan_stanovitsya_vyhodom_sborki_sha(tmp_path):
    """T-30 fix 2: повторная сборка затирала выбранный защитой план копиями do-pravil/do-ruki (код 06.12); теперь `plan-clean.json` после `fn` == выбранный защитой план, журнал подтяжки — про него."""
    m = Mir(tmp_path, mera={2.06: ('частично', 0.70), 2.0: ('легло', 0.80)})                         # ПОСЛЕ лучше — выбран ПОСЛЕ, а сборка начинает с плана ДО
    m.vyzvat()
    pc = m.opus / 'plan-clean.json'
    vybran = hashlib.sha256(json.dumps(m.posle, ensure_ascii=False).encode('utf-8')).hexdigest()
    assert hashlib.sha256(pc.read_bytes()).hexdigest() == vybran
    zh = json.loads((m.opus / 'podtyazhka.json').read_text(encoding='utf-8'))
    assert zh['vyhod_sha'] == vybran and zh['zashchita']['sha'] == vybran and zh['zashchita']['reshenie'] == 'prinyato'
    assert json.loads((m.opus / 'plan-clean.do-podtyazhki.json').read_text(encoding='utf-8')) == m.do      # вход шага — план до подтяжки, как у обычной подтяжки


def test_sborka_ne_vzyala_vybrannyj_plan_isklyuchenie(tmp_path):
    """Сборка, которая молчит (выключатель, сбой шага), оставляет затёртый план: защита обязана это увидеть — отказ при сомнении, а не тихая замена."""
    m = Mir(tmp_path, mera={2.06: ('частично', 0.70), 2.0: ('легло', 0.80)})

    def molchit():
        m.zv.append(('peresobrat', None))
        _sborka(SimpleNamespace(), m.col2)                                                              # флага не видит — как `podtyazhka_sten` без выхода
        return m.col2, {}
    with pytest.raises(RuntimeError, match='не взяла план'):
        PN.sdelat(molchit, polnyj_fn=m.polnyj, install_fn=m.install)(m.ctx, m.col2, {}, {})


def test_net_zamera_pervogo_prohoda_isklyuchenie_do_scheta(tmp_path):
    m = Mir(tmp_path, pervyj=False)
    with pytest.raises(RuntimeError, match='замера первого прохода'):
        m.vyzvat()
    assert m.zv == [] and not (m.opus / 'podtyazhka-posle' / 'k0').exists() and not hasattr(m.ctx, 'podtyazhka_gotovaya')   # счёт не начат, план на место раннера не ставили
    (m.opus / 'vtoroj-prohod' / 'polnyj').mkdir(parents=True)
    (m.opus / 'vtoroj-prohod' / 'polnyj' / 'ov-storozh.json').write_text('[1]', encoding='utf-8')                   # не словарь — отказ
    with pytest.raises(RuntimeError, match='замера первого прохода'):
        m.vyzvat()


def test_zamer_pervogo_lezhit_ryadom_s_merenymi_planami(tmp_path):
    m = Mir(tmp_path)
    m.vyzvat()
    rab = m.opus / 'podtyazhka-posle'
    assert json.loads((rab / 'ov-storozh.json').read_text(encoding='utf-8')) == {'overlay_status': 'легло', 'pervyj': 1}
    assert {p.parent for p in rab.glob('k*-plan.json')} == {rab}                                                    # те самые планы, рядом с которыми его ищет полный путь


# настоящий полный путь (try_polnyj.schitat/install → процесс try_polnyj.py → overlay_po_poisku) на снимке-заглушке; «на линии» заглушка берёт из положения стены w5
STUB_OV_NA_LINII = TPM.STUB_OV_MESTO.replace(
    "return {'overlay_status': os.environ.get('STUB_MESTO', 'легло')}",
    "w5 = [w for w in json.load(open(plan_path))['levels'][0]['walls'] if w['id'] == 'w5'][0]\n"
    "    return {'overlay_status': 'легло', 'на_линии': 0.8 if abs(w5['from'][0] - 2.06) < 1e-6 else 0.7}")


def _nastoyashchij_put(tmp_path, monkeypatch, pervyj=True):
    import cv2
    import numpy as np
    assert STUB_OV_NA_LINII != TPM.STUB_OV_MESTO
    monkeypatch.setenv('STUB_LOG', str(tmp_path / 'steps.log'))
    monkeypatch.delenv('STUB_EXT_FAIL', raising=False)
    snap = B.make_snap(tmp_path)
    (snap / 'overlay_status.py').write_text(STUB_OV_NA_LINII, encoding='utf-8')
    plans, run, opus = B.make_run(tmp_path)
    wd = tmp_path / 'wd'
    wd.mkdir()
    cv2.imwrite(str(wd / 'sheet.png'), np.full((400, 500), 255, np.uint8))
    ctx = SimpleNamespace(opus=opus, run=run, plans=plans, sid='try-AbCd', vdir=snap, py=sys.executable, slot=False, timeout_s=120, t={}, root=tmp_path, job_id='j', shagi={},
                          wd=wd, sheet=wd / 'sheet.png')
    do, posle = TPP._plan(w5x=2.06), TPP._plan(w5x=2.0)
    if pervyj:                                                    # первый проход нового плана — настоящий (до подтяжки), как делает второй проход: <opus>/vtoroj-prohod/polnyj
        (opus / 'vtoroj-prohod').mkdir()
        _j(opus / 'vtoroj-prohod' / 'plan.json', do)
        assert TP.schitat(ctx, plan_path=opus / 'vtoroj-prohod' / 'plan.json', out='vtoroj-prohod/polnyj') is None
        assert (opus / 'vtoroj-prohod' / 'polnyj' / 'ov-storozh.json').is_file()
    raw = json.dumps(posle, ensure_ascii=False)
    (opus / 'plan-clean.json').write_text(raw, encoding='utf-8')
    _j(opus / 'plan-clean.do-podtyazhki.json', do)
    _j(opus / 'podtyazhka.json', {'vyhod_sha': hashlib.sha256(raw.encode('utf-8')).hexdigest()})
    _j(opus / 'fit.json', TPP.FIT)
    col2 = {'plan': str(opus / 'plan-clean.json'), 'fit': str(opus / 'fit.json'), 'overlay': {}}
    zv = []

    def peresobrat():
        zv.append(getattr(ctx, 'podtyazhka_gotovaya', None) is not None)
        _sborka(ctx, col2)
        return col2, {'sobrano': True}
    return ctx, opus, col2, PN.sdelat(peresobrat), zv   # polnyj_fn / install_fn НЕ подменены: настоящие try_polnyj.schitat и try_polnyj.install


def test_nastoyashchij_polnyj_put_mera_sajta_nizhe_stavitsya_do(tmp_path, monkeypatch):
    """Падал на коде до фикса: настоящий `schitat(mesto=…)` без `ov-storozh.json` рядом с планом → SystemExit → «не посчитан» → исключение, подтяжка нового не работала (sochi, 06.12)."""
    ctx, opus, col2, fn, zv = _nastoyashchij_put(tmp_path, monkeypatch)
    fn(ctx, col2, {'res': 1}, {})
    zh = json.loads((opus / 'vtoroj-prohod' / 'podtyazhka-posle.json').read_text(encoding='utf-8'))
    assert zh['reshenie'] == 'otkat' and 'мера сайта' in zh['prichina']                                  # на линии ПОСЛЕ 0,70 < ДО 0,80 → весь лист как ДО
    assert json.loads((opus / 'overlay.json').read_text(encoding='utf-8'))['на_линии'] == 0.8           # на место раннера поставлен план ДО и его наложение (настоящий install)
    assert TPP._w(json.loads((opus / 'plan-clean.json').read_text(encoding='utf-8')), 'w5')['from'][0] == 2.06
    assert zv == [True] and not hasattr(ctx, 'podtyazhka_gotovaya')
    assert "'ст_по'" in B.steps(tmp_path / 'steps.log')[-1]                                              # сторож получил замер первого прохода («Ст» — по форме первого прохода)


def test_klyuchi_vykl_walls_csv_ne_chitaetsya_povedenie_kak_do_T07_dazhe_pri_bitom_csv(tmp_path, monkeypatch):
    """Astra п. 7 (T-18-fix): правило 5 (`zashchita_po_stenam`) ВЫКЛ — `walls.csv` для стен не читается вовсе: ошибка чтения не срывает защиту, решение и журнал — как до T-07 (то же, что в тесте выше,
    где чтение исправно). −контроль: чтение, брошенное при включённом ключе, не срывает замер, а пишет причину в `steny_oshibka` журнала."""
    PP = PN._pp()
    zov = []

    def boom(p):
        zov.append(str(p))
        raise UnicodeDecodeError('utf-8', b'\xff', 0, 1, 'битый walls.csv')
    monkeypatch.setattr(PP, 'steny_sajta', boom)
    ctx, opus, col2, fn, zv = _nastoyashchij_put(tmp_path, monkeypatch)
    fn(ctx, col2, {'res': 1}, {})
    zh = json.loads((opus / 'vtoroj-prohod' / 'podtyazhka-posle.json').read_text(encoding='utf-8'))
    assert zov == [] and zh['reshenie'] == 'otkat' and 'мера сайта' in zh['prichina']                    # ровно как при исправном CSV
    assert all('steny' not in z and 'steny_oshibka' not in z for z in zh['mera_sajta_zamery'].values())    # журнал меры — без новых ключей, как до T-07
    m = {'status': 'легло'}
    PN._dobavit_steny(m, dict(PP.load_rules(), zashchita_po_stenam=True), tmp_path / 'walls.csv')          # ВКЛ: чтение зовётся, сбой — в журнал, не исключение
    assert zov and m['steny'] == {} and 'walls.csv не прочитан' in m['steny_oshibka']


def test_nastoyashchij_polnyj_put_bez_zamera_pervogo_otkaz(tmp_path, monkeypatch):
    ctx, opus, col2, fn, zv = _nastoyashchij_put(tmp_path, monkeypatch, pervyj=False)
    with pytest.raises(RuntimeError, match='замера первого прохода'):
        fn(ctx, col2, {'res': 1}, {})
    assert zv == [] and json.loads((opus / 'overlay.json').read_text(encoding='utf-8')) == {'agent': 'overlay'}     # ничего не ставили


# ── ключ podtyazhka_novogo ───────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('r', [None, {}, {'podtyazhka_novogo': False}, {'podtyazhka_novogo': 'true'}, dict(TV.ON)])
def test_klyuch_vykl_ili_net_kw_pusto(r):
    assert PN.vtoroj_kw(r, lambda: None) == {}


def test_klyuch_vkl_daet_funkciyu():
    kw = PN.vtoroj_kw(dict(TV.ON, podtyazhka_novogo=True), lambda: None)
    assert list(kw) == ['podtyazhka_fn'] and callable(kw['podtyazhka_fn'])


def test_umolchanie_klyucha_vykl_v_kode_vkl_v_pravilah_repo():
    assert TV.V.DEFAULTS['podtyazhka_novogo'] is False                                     # в коде умолчание ВЫКЛ
    assert json.loads((HERE / '..' / '..' / 'tools' / 'scout' / 'rules' / 'try-vtoroj-prohod.json').read_text(encoding='utf-8'))['vtoroj_prohod']['podtyazhka_novogo'] is True  # в репо ВКЛ с 06.12 (ADR-0536)


def test_klyuch_vykl_shag_vtorogo_prohoda_pobajtno_kak_bylo(tmp_path, monkeypatch):
    TV.zamena(monkeypatch, ok=True)
    a, b = TV.Fx(tmp_path / 'a', runs=True), TV.Fx(tmp_path / 'b', runs=True)
    ra = a.go(r=TV.ON)                                                                                 # как до задачи: ничего про подтяжку не передаём
    rb = b.go(r=TV.ON, **PN.vtoroj_kw(TV.ON, lambda: None))                                           # как теперь в try_etazhi при выкл ключе
    def bez_vremeni(o):                                                                                # время шага (`sec`) — часы, не результат: на нагруженной машине 0,0 против 0,1
        return {k: bez_vremeni(v) for k, v in o.items() if k != 'sec'} if isinstance(o, dict) else [bez_vremeni(v) for v in o] if isinstance(o, list) else o
    assert json.dumps(bez_vremeni(ra), sort_keys=True, default=str) == json.dumps(bez_vremeni(rb), sort_keys=True, default=str)
    assert a.state() == b.state() and a.itog()['podtyazhka'] == b.itog()['podtyazhka'] == 'нет подтяжки нового плана'


def test_klyuch_vkl_podtyazhka_zovetsya_do_mery_i_resheniya(tmp_path, monkeypatch):
    seen, calls = [], []
    TV.zamena(monkeypatch, ok=True, seen=seen)
    fx1 = TV.Fx(tmp_path / 'c', runs=True)
    monkeypatch.setattr(PN, 'sdelat', lambda peresobrat, **kw: TV._podtyazhka(fx1, calls))          # настоящую фабрику проверяют тесты выше; тут — что ключ её включает и порядок
    res = fx1.go(r=TV.ON_POD, **PN.vtoroj_kw(TV.ON_POD, lambda: None))
    assert calls == [{'izmereno_do': 1, 'plan': TV.NEW_NAME}] and [m['who'] for m in fx1.mera_calls] == ['old', 'new']      # к подтяжке измерен только нынешний, новый мерят после неё
    assert seen[0][1]['plan']['name'] == TV.POD and res['etazhi']['vtorojProhod']['proverki'][0]['ok'] is True


def test_nemogo_flaga_bez_podtyazhki_bolshe_net():
    """Немой флаг заменён явной передачей `ctx.podtyazhka_gotovaya` (T-30 fix 2): в коде его нет."""
    for f in ('try_etazhi.py', 'try_podtyazhka_novogo.py'):
        assert 'bez_podtyazhki' not in (HERE / '..' / '..' / 'tools' / 'floorplan' / f).read_text(encoding='utf-8')


# ── T-30 fix 2 · привязка нового плана ПОСЛЕ правок человека (проба №4 sochi, 06.12) ─────────────────────────────────────────

import math  # noqa: E402

import test_plan_ruki as TR  # noqa: E402  (синтетика плана и таблицы комнат, настоящий шаг А)
import try_etazhi as TE  # noqa: E402
import plan_ruki as PRK  # noqa: E402

# снимок-заглушка: замер запускает vetka_fit снимка с заданной привязкой (`--frame=x0,y0,s`) — заглушка читает масштаб s и судит, «лежит» ли стена e3 на линии листа (ref_px — её место на листе)
STUB_VF_ARGV = '''MARK = "vetka_fit-снимка"
import json, os, sys
if __name__ == '__main__':
    a = sys.argv[1:]
    out = a[a.index('--out') + 1]
    os.makedirs(out, exist_ok=True)
    json.dump(a, open(os.path.join(out, 'argv.json'), 'w'))
'''
STUB_MEASURE_PO_PRIVYAZKE = '''import sys
PY = sys.executable


def _measure_once(plan_path, sheet, out, cfg):
    rc, err = _run_fit(plan_path, sheet, out)
    assert rc == 0, err
    argv = json.load(open(out + '/argv.json'))
    s = float([a for a in argv if a.startswith('--frame=')][0].split('=', 1)[1].split(',')[2])
    e3 = [w for w in json.load(open(plan_path))['levels'][0]['walls'] if w['id'] == 'e3'][0]
    ok = abs(e3['from'][0] * 100 * s - @REF@) < 3
    _log('measure_mestu s=%r ok=%s' % (s, ok))
    open(out + '/walls.csv', 'w').write('x,y\\n1,2\\n')
    return {'overlay_status': 'легло' if ok else 'не легло', 'на_линии': 0.97 if ok else 0.57}
'''


def _posle_pravok(tmp_path, monkeypatch, total_k=1.08):
    """Настоящий шаг А (`try_etazhi.plan_po_rukam` → `plan_ruki.primenit`): общая площадь человека × total_k → план × k (k ≠ 1), привязка делится на k (`overlay/fit-ruki.json`);
    дальше — как у второго прохода: вход подтяжки (ДО) и её выход (ПОСЛЕ, одна внутренняя стена сдвинута). Замер — настоящий `try_polnyj.schitat` на снимке-заглушке."""
    import cv2
    import numpy as np
    monkeypatch.setenv('STUB_LOG', str(tmp_path / 'steps.log'))
    monkeypatch.delenv('STUB_EXT_FAIL', raising=False)
    snap = B.make_snap(tmp_path)
    ref_px = 800.0                                                          # стена e3 плана до правок: x = 8 м, привязка до правок 1 px/см
    head = TPM.STUB_OV_MESTO.split('def _measure_once')[0]
    (snap / 'overlay_status.py').write_text(head + STUB_MEASURE_PO_PRIVYAZKE.replace('@REF@', repr(ref_px)), encoding='utf-8')
    (snap / 'vetka_fit.py').write_text(STUB_VF_ARGV, encoding='utf-8')
    plans, run, opus = B.make_run(tmp_path)
    wd = tmp_path / 'wd'
    wd.mkdir()
    cv2.imwrite(str(wd / 'sheet.png'), np.full((1000, 1000), 255, np.uint8))
    ctx = SimpleNamespace(opus=opus, run=run, plans=plans, sid='try-AbCd', vdir=snap, py=sys.executable, slot=False, timeout_s=120, t={}, root=tmp_path, job_id='j', shagi={},
                          wd=wd, sheet=wd / 'sheet.png')
    p0 = TR.dva()
    S = PRK.izmereniya(p0, TR.R)['_S']
    (wd / 'komnaty.json').write_text(json.dumps(TR.kom([TR.row(0, 'A', 20.0), TR.row(1, 'B', 12.0)], total=round(S * total_k, 4)), ensure_ascii=False), encoding='utf-8')
    (opus / 'overlay').mkdir(exist_ok=True)
    _j(opus / 'plan-clean.json', p0)
    _j(opus / 'overlay' / 'fit.json', TR.FIT)
    col = {'plan': str(opus / 'plan-clean.json'), 'fit': str(opus / 'overlay' / 'fit.json'), 'overlay': {}}
    ruki = TE.plan_po_rukam(ctx, col)
    assert ruki and ruki['zh']['k'] == pytest.approx(math.sqrt(total_k), abs=1e-5) and ruki['zh']['k'] != 1.0       # настоящий шаг А сжал/растянул план
    (wd / 'ruki.json').write_text(json.dumps(ruki['zh'], ensure_ascii=False), encoding='utf-8')                   # как `build_result`
    do = json.loads((opus / 'plan-clean.json').read_text(encoding='utf-8'))
    posle = json.loads(json.dumps(do))
    for w in posle['levels'][0]['walls']:
        if w['id'] == 'i1':
            w['from'][0] = w['to'][0] = w['from'][0] - 0.05
    (opus / 'vtoroj-prohod').mkdir()
    _j(opus / 'vtoroj-prohod' / 'plan.json', p0)
    assert TP.schitat(ctx, plan_path=opus / 'vtoroj-prohod' / 'plan.json', out='vtoroj-prohod/polnyj') is None       # первый проход нового плана оставил замер для сторожа
    _j(opus / 'plan-clean.do-podtyazhki.json', do)
    raw = json.dumps(posle, ensure_ascii=False)
    (opus / 'plan-clean.json').write_text(raw, encoding='utf-8')
    _j(opus / 'podtyazhka.json', {'vyhod_sha': hashlib.sha256(raw.encode('utf-8')).hexdigest()})
    return ctx, opus, col, do, posle


def _merki(monkeypatch):
    """Защита подтяжки — заглушка: мерит оба плана (ДО и ПОСЛЕ) мерой сайта и ставит ДО. Проверяется ПРИВЯЗКА мерки, а не решение защиты (оно — в её тестах)."""
    def f(plan_do, plan_posle, g, fit, rules=None, mera_sajta=None, **kw):
        mera_sajta(plan_do)
        mera_sajta(plan_posle)
        return plan_do, {'reshenie': 'otkat', 'prichina': 'проба привязки'}
    monkeypatch.setattr(PP, 'podtyanut_posle', f)


def test_mera_nastoyashchego_plana_posle_pravok_po_fit_ruki_legla(tmp_path, monkeypatch):
    """Падал на коде до фикса 2: мерка шла по `fit.json` (масштаб без поправки на k), а план уже умножен на k → стена e3 на 31 px мимо линии, «не легло» (sochi: 13/30 вместо 29/30)."""
    ctx, opus, col, do, posle = _posle_pravok(tmp_path, monkeypatch)
    _merki(monkeypatch)
    col2 = dict(col)
    fn = PN.sdelat(lambda: (_sborka(ctx, col2), (col2, {}))[1])
    fn(ctx, col2, {'res': 1}, {})
    zh = json.loads((opus / 'vtoroj-prohod' / 'podtyazhka-posle.json').read_text(encoding='utf-8'))
    mery = list(zh['mera_sajta_zamery'].values())
    assert len(mery) == 2 and all({k: m[k] for k in ('status', 'na_linii')} == {'status': 'легло', 'na_linii': 0.97} for m in mery), mery                 # до и после — на линиях листа, как у сырого
    fr = json.loads((opus / 'overlay' / 'fit-ruki.json').read_text(encoding='utf-8'))
    assert fr['scale_px_per_unit_cm'] == pytest.approx(TR.FIT['scale_px_per_unit_cm'] / math.sqrt(1.08), abs=1e-5)  # привязка с поправкой, не голая fit.json
    assert "s=%r" % fr['scale_px_per_unit_cm'] in (tmp_path / 'steps.log').read_text(encoding='utf-8')            # и замер шёл именно по ней


def test_privyazka_posle_pravok_odno_pravilo_dlya_vseh(tmp_path, monkeypatch):
    """Одно место решения: шаги сборки (`_fit_posle_pravok`) и защита подтяжки нового плана берут ту же привязку; чужой/остаточный `fit-ruki.json` — отказ."""
    ctx, opus, col, do, posle = _posle_pravok(tmp_path, monkeypatch)
    zh_path = Path(ctx.wd) / PRK.RUKI_ZHURNAL
    ruki = {'fit': str(opus / 'overlay' / 'fit-ruki.json')}
    assert TE._fit_posle_pravok(col, ruki) == Path(ruki['fit'])                                                    # сборка — как раньше: fit из шага А
    assert TE._fit_posle_pravok(col, None) == Path(col['fit']) and TE._fit_posle_pravok({}, None) == Path('')
    assert PRK.fit_posle_pravok(col['fit'], None, zh_path) == Path(ruki['fit'])                                    # защита (после сборки): fit-ruki.json, согласованный с журналом
    assert PRK.fit_posle_pravok(col['fit'], None, None) == Path(col['fit'])                                        # журнала не дали — только сама привязка
    fr = opus / 'overlay' / 'fit-ruki.json'
    fit = json.loads(fr.read_text(encoding='utf-8'))
    _j(fr, dict(fit, scale_px_per_unit_cm=fit['scale_px_per_unit_cm'] * 1.05))                                      # остаток другого прохода: масштаб не от этих правок
    with pytest.raises(ValueError, match='не от этих правок'):
        PRK.fit_posle_pravok(col['fit'], None, zh_path)
    zh_path.unlink()
    with pytest.raises(ValueError, match='не сверить'):
        PRK.fit_posle_pravok(col['fit'], None, zh_path)
    fr.unlink()                                                                                                    # правок человека не было — fit-ruki.json нет: сама привязка
    assert PRK.fit_posle_pravok(col['fit'], None, zh_path) == Path(col['fit'])


def test_zashchita_otkaz_pri_nesvoej_privyazke_pravok(tmp_path, monkeypatch):
    ctx, opus, col, do, posle = _posle_pravok(tmp_path, monkeypatch)
    _merki(monkeypatch)
    fr = opus / 'overlay' / 'fit-ruki.json'
    _j(fr, dict(json.loads(fr.read_text(encoding='utf-8')), scale_px_per_unit_cm=0.5))
    col2 = dict(col)
    with pytest.raises(RuntimeError, match='привязка нового плана после правок'):
        PN.sdelat(lambda: (col2, {}))(ctx, col2, {'res': 1}, {})
    assert not (opus / 'podtyazhka-posle' / 'k0').exists()                                                         # счёт не начат
