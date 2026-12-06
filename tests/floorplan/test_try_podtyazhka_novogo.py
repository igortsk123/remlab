"""Подключение защиты подтяжки к второму проходу /try (T-20261205-30): `try_podtyazhka_novogo` — точка `podtyazhka_fn` из `try_vtoroj_prohod` под ключом `podtyazhka_novogo`.
$0, без сети: полный путь (`schitat`/`install`) и сборка (`peresobrat`) — заглушки на папках во `tmp_path`; сама защита — настоящий `podtyazhka_posle` на синтетике.
Проверяется: ключ выкл — вызов шага ровно как был (побайтно), ключ вкл — подтяжка зовётся до мерки и решения; мера сайта хуже → ставится план ДО (и его наложение), лучше → ПОСЛЕ (−контроль);
нет входа подтяжки — ничего не зовём; сбой меры или положение по поиску формы — исключение (шаг не заменяет); повторная сборка идёт с `ctx.bez_podtyazhki` и флаг снимается.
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

    def install(self, opus, run, src='polnyj'):
        self.zv.append(('install', src))
        for n in ('plan-clean.json', 'overlay.json'):
            (Path(opus) / n).write_bytes((Path(opus) / src / n).read_bytes())
        return {}

    def peresobrat(self):
        self.zv.append(('peresobrat', getattr(self.ctx, 'bez_podtyazhki', None)))
        plan = json.loads((self.opus / 'plan-clean.json').read_text(encoding='utf-8'))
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
    assert ('peresobrat', True) in m.zv and not hasattr(m.ctx, 'bez_podtyazhki')                      # сборка шла без подтяжки, флаг снят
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
    assert not hasattr(m.ctx, 'bez_podtyazhki') and ('peresobrat', True) not in m.zv                  # план на место раннера не ставили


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
        assert m.ctx.bez_podtyazhki is True
        raise ValueError('сборка упала')
    with pytest.raises(ValueError):
        PN.sdelat(plohaya, polnyj_fn=m.polnyj, install_fn=m.install)(m.ctx, m.col2, {}, {})
    assert not hasattr(m.ctx, 'bez_podtyazhki')


def test_net_zamera_pervogo_prohoda_isklyuchenie_do_scheta(tmp_path):
    m = Mir(tmp_path, pervyj=False)
    with pytest.raises(RuntimeError, match='замера первого прохода'):
        m.vyzvat()
    assert m.zv == [] and not (m.opus / 'podtyazhka-posle' / 'k0').exists() and not hasattr(m.ctx, 'bez_podtyazhki')   # счёт не начат, план на место раннера не ставили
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
        zv.append(getattr(ctx, 'bez_podtyazhki', None))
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
    assert zv == [True] and not hasattr(ctx, 'bez_podtyazhki')
    assert "'ст_по'" in B.steps(tmp_path / 'steps.log')[-1]                                              # сторож получил замер первого прохода («Ст» — по форме первого прохода)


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


def test_podtyazhka_sten_molchit_pri_flage_bez_podtyazhki():
    import try_etazhi as TE
    assert TE.podtyazhka_sten(SimpleNamespace(bez_podtyazhki=True), {'plan': '/net/takogo', 'fit': '/net/takogo'}, None) is None
