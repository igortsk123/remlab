"""T-20261204-68 Б2 (совет 230): после принятого поиска формы проверки, зависящие от места, читают статус той привязки, по которой показан план.

Снимок — заглушка из `test_try_polnyj` плюс замер по заданной привязке; `overlay_po_poisku.py` настоящий. Проверяется стык: план проверок тот же, что в первый раз (повторно не
чистится), мерится план поиска (до подтяжки), меняется только замер; числа 2б/2в не зовутся; результат первого прохода не перетирается; выключатель ВЫКЛ или поиска нет — `col` не тронут; любой сбой — прежние проверки."""
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import test_try_polnyj as B

te, tp = B.te, B.tp
ROOT = Path(__file__).resolve().parents[2]
STUB_OV_MESTO = B.STUB_OV.replace('def column(m):', 'def column(m, cfg=None):') + '''

PY = None


def load_cfg():
    return {}


def _measure_once(plan_path, sheet, out, cfg):
    _log('measure_mestu plan_cleaned=%s sheet=%s' % (json.load(open(plan_path)).get('cleaned'), os.path.basename(sheet)))
    os.makedirs(out, exist_ok=True)
    open(out + '/walls.csv', 'w').write('x,y\\n1,2\\n')
    return {'overlay_status': os.environ.get('STUB_MESTO', 'легло')}
'''
FIT = {'shift_px': [1, 2], 'scale_px_per_unit_cm': 0.5}
col_do = {'verdict': 'звонок Нал', 'guard': {'исход': 'на правку'}, 'overlay': {'overlay_status': 'не легло'}, 'plan': 'p.json', 'fit': None}
ZAMER_OT = 'план ДО подтяжки (под него искали место); не замер итоговых стен'                  # пометка замера «до подтяжки» (T-20261206-16 Д3)
PT = {'stroka': '', 'svodka': {}, 'mesto': {'plan': '/net/plan.json', 'sheet2': '/net/list.png', 'fit': FIT}}


@pytest.fixture
def log(tmp_path, monkeypatch):
    p = tmp_path / 'steps.log'
    monkeypatch.setenv('STUB_LOG', str(p))
    monkeypatch.delenv('STUB_EXT_FAIL', raising=False)
    monkeypatch.delenv('STUB_MESTO', raising=False)
    return p


def prohod(tmp_path):
    """Первый проход настоящим try_polnyj по снимку-заглушке + план поиска и выправленный лист → (ctx, opus, plan_mesta, sheet2)."""
    snap = B.make_snap(tmp_path)
    (snap / 'overlay_status.py').write_text(STUB_OV_MESTO, encoding='utf-8')
    plans, run, opus = B.make_run(tmp_path)
    r = B.run_main(snap, run, plans)
    assert r.returncode == 0, r.stdout + r.stderr
    plan_mesta = opus / 'plan-clean.do-podtyazhki.json'
    plan_mesta.write_text(json.dumps({'cleaned': 'do-podtyazhki'}), encoding='utf-8')
    sheet2 = tmp_path / 'list-poisk.png'
    sheet2.write_bytes(b'p')
    ctx = SimpleNamespace(opus=opus, run=run, plans=plans, sid='try-AbCd', vdir=snap, py=sys.executable, slot=False, timeout_s=120, t={}, root=tmp_path, job_id='j', shagi={})
    return ctx, opus, plan_mesta, sheet2


def snimok_papki(d: Path) -> dict:
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(d.rglob('*')) if p.is_file()}


def test_te_zhe_proverki_po_najdennomu_mestu(tmp_path, log):
    ctx, opus, plan_mesta, sheet2 = prohod(tmp_path)
    pervyj = snimok_papki(opus / 'polnyj')
    log.write_text('', encoding='utf-8')
    r = tp.po_mestu(ctx, plan_mesta, sheet2, FIT)
    assert not isinstance(r, str), r
    s = B.steps(log)
    assert s == ['words plan.png', 'measure_mestu plan_cleaned=do-podtyazhki sheet=list-poisk.png', 'with_walls', "guard overlay=легло ov=['overlay_status', 'walls', 'вход', 'ст_по']"]
    assert r['guard']['plan_cleaned'] == 1                                                  # проверки — по прежнему плану, не по плану поиска; повторной чистки и чисел 2б/2в нет
    assert r['overlay']['overlay_status'] == 'легло' and r['verdict'] == 'проверено'
    assert r['do']['verdict'] == 'звонок Ст'                                                # что было в первый раз — рядом
    assert snimok_papki(opus / 'polnyj') == pervyj and ctx.t['polnyj_mestu'] >= 0           # первый проход не перетёрт
    assert json.loads((opus / 'guard.json').read_text(encoding='utf-8'))['звонки'] == []     # на место раннера не подкладываем


def test_prinyatyj_plan_proveryalshchika_gpt(tmp_path, log):
    """проверяльщик GPT принял свой план — проверки видели его, повтор берёт тот же."""
    ctx, opus, plan_mesta, sheet2 = prohod(tmp_path)
    gpt = opus / 'proverka-gpt' / 'polnyj'
    gpt.mkdir(parents=True)
    (gpt / 'itog.json').write_text(json.dumps({'verdict': 'проверено'}), encoding='utf-8')
    (gpt / 'plan-clean.json').write_text(json.dumps({'cleaned': 'gpt'}), encoding='utf-8')
    (gpt / 'ov-storozh.json').write_text(json.dumps({'overlay_status': 'легло'}), encoding='utf-8')     # настоящий путь пишет его сам (schitat → compute)
    (opus / 'proverka-gpt' / 'itog.json').write_text(json.dumps({'prinyato': True}), encoding='utf-8')
    r = tp.po_mestu(ctx, plan_mesta, sheet2, FIT)
    assert not isinstance(r, str), r
    assert r['guard']['plan_cleaned'] == 'gpt'


def test_net_pervogo_prohoda_ili_vhodov_prichina(tmp_path, log):
    ctx, opus, plan_mesta, sheet2 = prohod(tmp_path)
    net = 'нет плана поиска, выправленного листа или привязки'
    assert tp.po_mestu(ctx, tmp_path / 'net.json', sheet2, FIT) == net
    assert tp.po_mestu(ctx, plan_mesta, tmp_path / 'net.png', FIT) == net
    assert tp.po_mestu(ctx, plan_mesta, sheet2, None) == net
    ctx.opus = tmp_path / 'pusto'
    assert tp.po_mestu(ctx, plan_mesta, sheet2, FIT).startswith('нет результата первого прохода')


def test_ne_provereno_po_mestu_prichina_a_ne_staryj_itog(tmp_path, log, monkeypatch):
    ctx, opus, plan_mesta, sheet2 = prohod(tmp_path)
    assert not isinstance(tp.po_mestu(ctx, plan_mesta, sheet2, FIT), str)
    monkeypatch.setenv('STUB_MESTO', 'не проверено')
    r = tp.po_mestu(ctx, plan_mesta, sheet2, FIT)
    assert isinstance(r, str) and 'не посчитан' in r, r                                     # прошлый удачный итог за свежий не сходит


def test_klyuch_mesta_trebuet_svoj_vyhod(tmp_path):
    r = subprocess.run([sys.executable, '-I', str(ROOT / 'tools' / 'floorplan' / 'try_polnyj.py'), '--snap', 'x', '--run', 'x', '--sid', 'x', '--plans', 'x',
                        '--mesto-list', 'a.png', '--mesto-fit', 'f.json', '--mesto-plan', 'p.json'], capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and 'первого прохода не перетираем' in r.stderr


def test_st_sudyat_po_zameru_pervogo_prohoda(tmp_path, log):
    """совет 235 § 2: повтор отдаёт сторожу новый замер места и рядом — замер первого прохода для «Ст»; без него — отказ (прежние проверки)."""
    ctx, opus, plan_mesta, sheet2 = prohod(tmp_path)
    pervyj = json.loads((opus / 'polnyj' / 'ov-storozh.json').read_text(encoding='utf-8'))
    assert pervyj['overlay_status'] and 'ст_по' not in pervyj
    r = tp.po_mestu(ctx, plan_mesta, sheet2, FIT)
    assert not isinstance(r, str), r
    assert "'ст_по'" in B.steps(log)[-1]
    (opus / 'polnyj' / 'ov-storozh.json').rename(opus / 'polnyj' / 'ov-storozh.net')
    r = tp.po_mestu(ctx, plan_mesta, sheet2, FIT)
    assert isinstance(r, str) and 'не посчитан' in r, r


def _stena(n, klass):
    return {'стена': n, 'класс': klass, 'длина_px': 100.0, 'длина_м': 3.0}


# Настоящий storozh — своим процессом, как прочие его тесты в CI: модули чужих папок, которых в репо нет, — пустые (их `finish` не зовёт), words_on_sheet — замороженная копия репо.
_ZVONKI = """import json, sys, types
for name in ('nc_eval', 'vetka_a_eval', 'vetka_a_cmp_bd'):
    sys.modules[name] = types.ModuleType(name)
sys.path.insert(0, sys.argv[1])
import storozh
assert storozh.__file__.startswith(sys.argv[1]), storozh.__file__
d = json.load(sys.stdin)
print(json.dumps([storozh.finish({'класс': 'А'}, [], [], 'легло', rules=d['rules'], ov=ov)['звонки'] for ov in d['ov']]))
"""


def _storozh_finish(rules, ovs) -> list:
    """→ списки звонков `storozh.finish` по каждому замеру наложения."""
    env = dict(os.environ, VORONKA_DIR=str(ROOT / 'tools' / 'scout' / 'salad' / 'ocr' / 'frozen'), PYTHONDONTWRITEBYTECODE='1')
    env.pop('SB_RULES', None)
    r = subprocess.run([sys.executable, '-c', _ZVONKI, str(ROOT / 'tools' / 'floorplan' / 'etazhi')], input=json.dumps({'rules': rules, 'ov': ovs}), env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize('bylo,stalo,zvonok', [
    ('выдуманная', 'на линии', True),        # 027: первый проход звонил «Ст» — звонок остаётся, хотя по найденному месту стены на линиях
    ('на линии', 'выдуманная', False),       # 065: в первый раз «Ст» не было — по найденному месту новый не ставится
])
def test_st_storozha_iz_pervogo_prohoda(bylo, stalo, zvonok):
    rules = {'walls_fail': {'mode': 'on', 'feature': 'Ст', 'statuses': ['легло'], 'fabricated_share_min': 0.15, 'extra_m_min': 8.0, 'on_line_min': 0.6},
             'overlay_fail': {'enabled': True, 'feature': 'Нал', 'fail_statuses': ['не легло']}}
    novyj = {'overlay_status': 'легло', 'на_линии': 0.9, 'стены': [_stena('w1', stalo), _stena('w2', 'на линии')]}
    pervyj = {'overlay_status': 'легло', 'на_линии': 0.9, 'стены': [_stena('w1', bylo), _stena('w2', 'на линии')]}
    s_pervym, bez_klyucha, ne_leglo = _storozh_finish(rules, [dict(novyj, ст_по=pervyj), novyj, dict(novyj, ст_по=dict(pervyj, overlay_status='не легло'))])
    assert ('Ст' in s_pervym) is zvonok, s_pervym
    assert ('Ст' in bez_klyucha) is (stalo == 'выдуманная')    # без ключа — как было
    assert 'Ст' not in ne_leglo                               # в первый раз план не лёг — «Ст» тогда не считался


# ── выключатель и подстановка в итог ──────────────────────────────────────────────────────────────────────────

def _vkl(tmp_path, on=True) -> Path:
    p = tmp_path / 'try-po-mestu.json'
    p.write_text(json.dumps({'po_mestu': {'enabled': on}}), encoding='utf-8')
    return p


def _nelzya(*a, **k):
    raise AssertionError('повтор проверок не должен зваться')


def test_vyklyuchatel_v_repozitorii_vkl_vmeste_so_storozhem_poiska():
    """С 05.12 в репозитории ВКЛ (пачка «место», T-20261204-68; откат — false). Б2 снимает звонок везде, где поиск принят, поэтому ВКЛ только вместе со сторожем поиска (А2)."""
    doc = json.loads(te.PO_MESTU_RULES.read_text(encoding='utf-8'))
    a2 = json.loads((Path(te.__file__).parent / 'etazhi' / 'rules' / 'vypryamlenie.json').read_text(encoding='utf-8'))
    assert doc['po_mestu']['enabled'] is True and 'ВКЛ с 05.12' in doc['_why']
    assert a2['vkl_storozh_poiska'] is True


@pytest.mark.parametrize('pt,on', [(PT, False), (None, True), ({'stroka': '', 'svodka': {}}, True)])
def test_vykl_ili_bez_poiska_col_ne_tronut(tmp_path, monkeypatch, pt, on):
    monkeypatch.setattr(tp, 'po_mestu', _nelzya)
    col = json.loads(json.dumps(col_do))
    ctx = SimpleNamespace(shagi={})
    te.proverki_po_mestu(ctx, col, pt, switch=_vkl(tmp_path, on))
    assert col == col_do and ctx.shagi == {}                                                # ни значений, ни новых ключей времени: итог побайтно прежний


def test_vkl_s_poiskom_zamenyaet_ocenku_mesta(tmp_path, monkeypatch):
    novoe = {'verdict': 'проверено', 'guard': {'исход': 'готово'}, 'overlay': {'overlay_status': 'легло'}, 'do': {}}
    zvali = []
    monkeypatch.setattr(tp, 'po_mestu', lambda ctx, plan, sheet2, fit: (zvali.append((plan, sheet2, fit)), novoe)[1])
    monkeypatch.setattr(tp, 'snimok_ne_repo', lambda vdir: [])
    col = json.loads(json.dumps(col_do))
    te.proverki_po_mestu(SimpleNamespace(shagi={}, vdir=tmp_path), col, PT, switch=_vkl(tmp_path))
    assert zvali == [('/net/plan.json', '/net/list.png', FIT)]
    assert col == dict(col_do, verdict='проверено', guard={'исход': 'готово'}, overlay_do_podtyazhki=dict(novoe['overlay'], zamer_ot=ZAMER_OT))      # Д3: `overlay` — как был
    assert col['overlay'] == col_do['overlay']
    assert te.human_guard(col['verdict'], col['guard'])['state'] == 'ready' and te.human_guard(col_do['verdict'], col_do['guard'])['state'] == 'fix'


@pytest.mark.parametrize('sboj', ['строка', 'исключение'])
def test_sboj_povtora_ostavlyaet_prezhnie_proverki(tmp_path, monkeypatch, sboj):
    def f(*a, **k):
        if sboj == 'исключение':
            raise RuntimeError('нет cv2')
        return 'счёт не вышел'
    monkeypatch.setattr(tp, 'po_mestu', f)
    monkeypatch.setattr(tp, 'snimok_ne_repo', lambda vdir: [])
    col = json.loads(json.dumps(col_do))
    te.proverki_po_mestu(SimpleNamespace(shagi={}, vdir=tmp_path), col, PT, switch=_vkl(tmp_path))
    assert col == col_do


# ── снимок = репо (совет 237 § 3) ─────────────────────────────────────────────────────────────────────────────

def _svezhij_snimok(d: Path) -> Path:
    """снимок так, как его кладёт сборщик: файлы `REPO_MAP` из репо + правки путей."""
    sys.path.append(str(ROOT / 'tools' / 'ops'))
    import make_snapshot_sha as sborshchik
    import make_snapshot_sha_pravki as pravki
    for src, dst in sborshchik.REPO_MAP:
        p = d / dst
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(pravki.apply(dst, (ROOT / src).read_text(encoding='utf-8'), str(d.resolve())), encoding='utf-8')
    return d


def test_svezhij_snimok_sovpadaet_chtenie_ne_v_schet(tmp_path):
    d = _svezhij_snimok(tmp_path / 'snap')
    assert tp.snimok_ne_repo(d) == []
    (d / 'plan_to_result.py').write_text('drugoe', encoding='utf-8')            # переходник сайта и чтение — не проверки
    assert tp.snimok_ne_repo(d) == []
    (d / 'overlay_status_config.json').write_text('{}', encoding='utf-8')       # выключатель в снимке не тот, что в репо
    (d / 'privyazka.py').rename(d / 'privyazka.net')
    assert tp.snimok_ne_repo(d) == ['overlay_status_config.json', 'privyazka.py']


def test_staryj_snimok_i_vkl_stop_strokoj(tmp_path, monkeypatch):
    d = _svezhij_snimok(tmp_path / 'snap')
    p = d / 'storozh.py'
    novyj = p.read_text(encoding='utf-8')
    assert "'ст_по'" in novyj
    p.write_text(novyj.replace("'ст_по'", "'net_takogo'"), encoding='utf-8')    # сторож без «Ст по первому проходу»
    zhurnal = []
    monkeypatch.setattr(te, 'log', zhurnal.append)
    monkeypatch.setattr(tp, 'po_mestu', _nelzya)
    col = json.loads(json.dumps(col_do))
    ctx = SimpleNamespace(shagi={}, vdir=d)
    te.proverki_po_mestu(ctx, col, PT, switch=_vkl(tmp_path))
    assert col == col_do and ctx.shagi == {}
    assert len(zhurnal) == 1 and 'СТОП' in zhurnal[0] and 'storozh.py' in zhurnal[0] and 'сбой' not in zhurnal[0], zhurnal


@pytest.mark.parametrize('status,verim', [('легло', True), ('частично', False), ('не легло', False), ('не проверено', False)])
def test_ne_leglo_po_mestu_verdikt_pervogo_prohoda(tmp_path, monkeypatch, status, verim):
    """ворота (паспорт поиска, 009): принятый поиск, а по найденному положению не «легло» — вердикт, сторож и замер первого прохода остаются, в журнале строка."""
    novoe = {'verdict': 'проверено', 'guard': {'исход': 'готово'}, 'overlay': {'overlay_status': status}, 'do': {}}
    zhurnal = []
    monkeypatch.setattr(te, 'log', zhurnal.append)
    monkeypatch.setattr(tp, 'po_mestu', lambda *a: novoe)
    monkeypatch.setattr(tp, 'snimok_ne_repo', lambda vdir: [])
    col = json.loads(json.dumps(col_do))
    te.proverki_po_mestu(SimpleNamespace(shagi={}, vdir=tmp_path), col, PT, switch=_vkl(tmp_path))
    assert tp.mesto_podtverzhdeno(novoe['overlay']) is verim
    assert col == (dict(col_do, verdict='проверено', guard={'исход': 'готово'}, overlay_do_podtyazhki=dict(novoe['overlay'], zamer_ot=ZAMER_OT)) if verim else col_do), zhurnal
    assert len([s for s in zhurnal if 'приёмка поиска формы' in s]) == (0 if verim else 1), zhurnal


def test_vorota_bez_zamera():
    assert not tp.mesto_podtverzhdeno(None) and not tp.mesto_podtverzhdeno({})
