"""Z203 ч.11 (G5 из Z205/Z252): ориентация корпусной мебели к1 ПЕРЕД привязкой (`konveyer/orient_k1`) — без сети, базы, Salad и денег.
Модель — синтетический корпус с ручками (`korpus_pered._cabinet`) во временном GLB; запись в БД подменена.
  • рубильник `K1_KORPUS_GUARD` не 1 → шаг ничего не делает; не корпус / не принято / нет модели → не ставим;
  • ручки на стороне фото (+Z) → `auto_resolved` (`orienter+korpus_agree`), привязка «можно» — ТОЛЬКО при `K1_KORPUS_FOTO_PROVEREN=1`;
  • форма «неясно», форма хочет другую сторону, допущение не проверено глазом, сторож поворота, сбой свидетеля → `review_pending`, привязка «не ставить»;
  • запись: решение человека в БД не затирается; без `--apply` main в БД не пишет.
    python3 tools/scout/konveyer/tests/test_orient_k1.py          (или pytest)"""
import atexit
import os
import shutil
import sys
import tempfile

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_orient_k1')

import trimesh  # noqa: E402

import korpus_pered as KP  # noqa: E402
import orient_worker as OW  # noqa: E402
from tools.scout.konveyer import orient_k1 as O  # noqa: E402

TMP = tempfile.mkdtemp(prefix='orient-k1-')
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
ON = {O.RUBILNIK: '1'}
ON_GLAZ = {O.RUBILNIK: '1', O.RUBILNIK_GLAZ: '1'}
SKU = '93965:3620374419694125847'
SHA = 'a1b2c3d4e5f60718'


def glb(front):
    parts = KP._cabinet(front) if front else [trimesh.creation.box(extents=(1.0, 1.8, 0.45))]
    p = os.path.join(TMP, f'{front or "glad"}.glb')
    trimesh.Scene(parts).export(p)
    return p


def man(**kw):
    return {'sku': SKU, 'role': 'шкаф', 'job_id': 'k1-test', 'pipeline_version': 'k1v1', 'glb_sha256': 'f' * 64,
            'registry_pipeline': 'k1v1', 'registry_origin': 'konveyer-k1', 'registry_status': 'accepted', **kw}


def test_по_умолчанию_выкл_ничего_не_делает():
    called = []
    for env in ({}, {O.RUBILNIK: '0'}, {O.RUBILNIK: 'true'}, {O.RUBILNIK: ''}):
        r = O.reshit(man(), glb('+z'), env=env, svidetel=lambda *a: called.append(1))
        assert r['status'] == 'vyklyucheno' and r['privyazka'] == 'ne_nuzhno' and r['res'] is None
    assert not called


def test_не_корпус_не_принято_нет_модели():
    assert O.reshit(man(role='диван'), glb('+z'), env=ON_GLAZ, sha16=SHA)['status'] == 'ne_korpus'
    assert O.reshit(man(registry_status='generated'), glb('+z'), env=ON_GLAZ, sha16=SHA)['status'] == 'ne_prinyato'
    assert O.reshit(man(registry_origin='hunyuan'), glb('+z'), env=ON_GLAZ, sha16=SHA)['status'] == 'ne_prinyato'
    r = O.reshit(man(), os.path.join(TMP, 'net.glb'), env=ON_GLAZ, sha16=SHA)
    assert r['status'] == 'net_modeli' and r['privyazka'] == 'ne_stavit'


def test_ручки_на_стороне_фото_и_глаз_проверил_auto():
    r = O.reshit(man(), glb('+z'), env=ON_GLAZ, sha16=SHA)
    assert (r['status'], r['source'], r['privyazka']) == ('auto_resolved', 'orienter+korpus_agree', 'mozhno')
    assert r['rk'] == f'{SKU}|{SHA}|{OW.CONTRACT}' and r['res']['legacy_front_yaw'] == 0
    assert r['res']['evidence']['korpus']['status'] == 'confident'


def test_без_проверки_глазом_даже_уверенная_форма_человеку():
    r = O.reshit(man(), glb('+z'), env=ON, sha16=SHA)
    assert (r['status'], r['source'], r['privyazka']) == ('review_pending', 'k1_ne_proveren_glazom', 'ne_stavit')
    assert r['res']['status'] == 'review_pending'                      # в res тоже не auto: запись не выдаст привязку


def test_неясно_человеку():
    for front in ('-z', None):                                           # ручки сзади (форма видит 180) и гладкий корпус
        r = O.reshit(man(), glb(front), env=ON_GLAZ, sha16=SHA)
        assert (r['status'], r['source'], r['privyazka']) == ('review_pending', 'k1_korpus_neyasno', 'ne_stavit'), front


def test_форма_хочет_другую_сторону_к1_не_верит():
    sv = lambda res, g: {'status': 'confident', 'front': 90}              # noqa: E731
    r = O.reshit(man(), glb('+z'), env=ON_GLAZ, svidetel=sv, sha16=SHA)
    assert (r['status'], r['source'], r['privyazka']) == ('review_pending', 'k1_korpus_ne_foto', 'ne_stavit')
    assert r['res']['status'] == 'review_pending'


def test_сторож_опубликованного_поворота():
    pub = {SKU.replace(':', '_'): {'yaw': 180, 'orient_sig': f'x|{SHA}|y'}}
    r = O.reshit(man(), glb('+z'), env=ON_GLAZ, published=pub, sha16=SHA)
    assert (r['status'], r['source'], r['privyazka']) == ('review_pending', 'yaw_change_guard', 'ne_stavit')
    pub0 = {SKU.replace(':', '_'): {'yaw': 0, 'orient_sig': f'x|{SHA}|y'}}                 # тот же поворот — не мешает
    assert O.reshit(man(), glb('+z'), env=ON_GLAZ, published=pub0, sha16=SHA)['status'] == 'auto_resolved'


def test_сторож_без_прода_смотрит_прежнее_решение_БД():
    """Z314 п.1: прод не прочитан (published=None) — сравниваем с прежним решением БД (old/meta); раньше old не передавался и сторож молчал."""
    rk = f'{SKU}|{SHA}|{OW.CONTRACT}'
    for kw in ({'old': ('auto_resolved', {'legacy_front_yaw': 180})}, {'meta': {rk: ('human_resolved', {'legacy_front_yaw': 180})}}):
        r = O.reshit(man(), glb('+z'), env=ON_GLAZ, published=None, sha16=SHA, **kw)
        assert (r['status'], r['source'], r['privyazka'], r['storozh']) == ('review_pending', 'yaw_change_guard', 'ne_stavit', 'proveren'), kw
    same = O.reshit(man(), glb('+z'), env=ON_GLAZ, sha16=SHA, meta={rk: ('auto_resolved', {'legacy_front_yaw': 0})})
    assert same['status'] == 'auto_resolved' and same['storozh'] == 'proveren' and '⚠' not in same['prichina']
    nov = O.reshit(man(), glb('+z'), env=ON_GLAZ, sha16=SHA, meta={})            # БД прочитана, записи нет — сравнивать не с чем, но сторож отработал
    assert nov['status'] == 'auto_resolved' and nov['storozh'] == 'proveren'


def test_сухо_сторож_не_проверялся_и_это_видно():
    r = O.reshit(man(), glb('+z'), env=ON_GLAZ, sha16=SHA)
    assert (r['status'], r['privyazka'], r['storozh']) == ('auto_resolved', 'mozhno', 'ne_proveryalsya')
    assert 'сторож поворота НЕ проверялся' in r['prichina']


def test_сбой_свидетеля_не_валит_шаг():
    def boom(res, g):
        raise RuntimeError('рендер упал')
    r = O.reshit(man(), glb('+z'), env=ON_GLAZ, svidetel=boom, sha16=SHA)
    assert (r['status'], r['source'], r['privyazka']) == ('review_pending', 'k1_korpus_oshibka', 'ne_stavit')


def test_запись_решение_человека_не_затирается(monkeypatch):
    r = O.reshit(man(), glb('+z'), env=ON_GLAZ, sha16=SHA)
    got = []
    monkeypatch.setattr(OW, 'store', lambda rk, sku, res, *a, **k: got.append((rk, sku, res['status'])))
    monkeypatch.setattr(OW, 'state_index', lambda: (set(), None, {}))
    assert O.zapisat(r) is True and got == [(r['rk'], SKU, 'auto_resolved')]
    got.clear()
    monkeypatch.setattr(OW, 'state_index', lambda: ({r['rk']}, None, {r['rk']: ('human_resolved', {})}))
    assert O.zapisat(r) is False and not got
    assert O.zapisat(O.reshit(man(role='диван'), glb('+z'), env=ON_GLAZ, sha16=SHA)) is False      # нечего писать


def _sklad2(name):
    base = os.path.join(TMP, name)
    for i, sku in enumerate((SKU, '93965:111')):
        sk = os.path.join(base, sku.replace(':', '_'), f'k1-{i}')
        os.makedirs(sk)
        shutil.copy(glb('+z'), os.path.join(sk, 'model.glb'))
        import json
        json.dump(man(sku=sku), open(os.path.join(sk, 'manifest.json'), 'w', encoding='utf-8'))
    return base


def test_apply_без_ключа_записи_отказ(monkeypatch, capsys):
    base = _sklad2('sklad-bez-klyucha')
    boom = lambda *a, **k: (_ for _ in ()).throw(AssertionError('без K1_KORPUS_ZAPIS нельзя ни читать, ни писать'))     # noqa: E731
    for f in ('store', 'state_index', 'published_orient'):
        monkeypatch.setattr(OW, f, boom)
    for k, v in ON_GLAZ.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv(O.RUBILNIK_ZAPIS, raising=False)
    assert O.main(['--sklad', base, '--apply']) == 2
    assert 'отказ' in capsys.readouterr().out


def test_apply_читает_БД_один_раз_и_сторож_работает_без_прода(monkeypatch, capsys):
    """Z314 п.1+п.4: на весь склад ОДИН state_index; прод не прочитан (None) → сторож по прежнему решению БД: перед меняется → review_pending."""
    base = _sklad2('sklad-apply')
    rk0 = None
    calls, got = [], []
    sha0 = OW._sha16(os.path.join(base, SKU.replace(':', '_'), 'k1-0', 'model.glb'))
    rk0 = f'{SKU}|{sha0}|{OW.CONTRACT}'
    monkeypatch.setattr(OW, 'published_orient', lambda: None)
    def idx():
        calls.append(1)
        return set(), None, {rk0: ('auto_resolved', {'legacy_front_yaw': 180})}
    monkeypatch.setattr(OW, 'state_index', idx)
    monkeypatch.setattr(OW, 'store', lambda rk, sku, res, *a, **k: got.append((sku, res['status'], res['source'])))
    for k, v in {**ON_GLAZ, O.RUBILNIK_ZAPIS: '1'}.items():
        monkeypatch.setenv(k, v)
    assert O.main(['--sklad', base, '--apply']) == 0
    assert len(calls) == 1, 'state_index на каждую модель — сотни запросов на большом складе'
    by = dict((s, (st, so)) for s, st, so in got)
    assert by[SKU] == ('review_pending', 'yaw_change_guard')        # прежнее решение БД 180, новое 0 → сторож остановил
    assert by['93965:111'][0] == 'auto_resolved'                     # записи БД нет — сравнивать не с чем
    assert 'ЗАПИСЬ' in capsys.readouterr().out


def test_main_без_apply_в_бд_не_пишет(monkeypatch, capsys):
    sk = os.path.join(TMP, 'sklad', SKU.replace(':', '_'), 'k1-abc')
    os.makedirs(sk)
    shutil.copy(glb('+z'), os.path.join(sk, 'model.glb'))
    import json
    json.dump(man(), open(os.path.join(sk, 'manifest.json'), 'w', encoding='utf-8'))
    monkeypatch.setattr(OW, 'store', lambda *a, **k: (_ for _ in ()).throw(AssertionError('запись без --apply')))
    monkeypatch.setattr(OW, 'published_orient', lambda: (_ for _ in ()).throw(AssertionError('прод читать без --apply не надо')))
    for k, v in ON_GLAZ.items():
        monkeypatch.setenv(k, v)
    assert O.main(['--sklad', os.path.join(TMP, 'sklad'), '--out', os.path.join(TMP, 'o.json')]) == 0
    out = capsys.readouterr().out
    assert 'auto_resolved' in out and 'привязка: можно' in out and 'в БД не писал' in out
    assert 'сторож опубликованного поворота НЕ проверялся' in out and 'сторож поворота НЕ проверялся' in out
    assert json.load(open(os.path.join(TMP, 'o.json')))[0]['status'] == 'auto_resolved'
    assert O.main(['--sklad', os.path.join(TMP, 'sklad'), '--nomer', '1:1']) == 1                   # такого номера нет
    monkeypatch.delenv(O.RUBILNIK)
    assert O.main(['--sklad', os.path.join(TMP, 'sklad')]) == 0 and 'выключен' in capsys.readouterr().out


def test_sklad_modeli_berut_papki_k1_i_k5_a_chuzhie_net(tmp_path):
    """Z4479: склад к5 кладёт записи под `k5-<sha12>`, к1 и к5.1 — под `k1-<sha12>`; ориентация читает оба префикса и не трогает прочие папки."""
    import json
    for pf, sku in (('k1-aaaaaaaaaaaa', '1:1'), ('k5-bbbbbbbbbbbb', '2:2'), ('zzz-cccccccccccc', '3:3'), ('abc', '4:4')):
        d = tmp_path / sku.replace(':', '_') / pf
        d.mkdir(parents=True)
        (d / 'manifest.json').write_text(json.dumps({'sku': sku}), encoding='utf-8')
    assert [m['sku'] for m, _ in O.sklad_modeli(str(tmp_path))] == ['1:1', '2:2']
    assert [m['sku'] for m, _ in O.sklad_modeli(str(tmp_path), {'2:2'})] == ['2:2']


if __name__ == '__main__':
    sys.exit(pytest.main([__file__, '-q', '-p', 'no:cacheprovider']))
