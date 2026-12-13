"""Пересчёты на Salad: тарифная лестница, уникальные имена групп, `--stop` (T-20261205-21). Без сети, денег и Salad: машины, шлюз и часы — подставные.
  python -m pytest tools/ops/tests/test_salad_recount_ladder.py -q"""
import json
import os
import sys
import time
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_salad_recount as T  # noqa: E402  (подставное облако и задание — те же, что у основных тестов)

SR, KD = T.SR, T.SR.KD
PRICES = {'low': 0.02, 'medium': 0.05, 'high': 0.11}


@pytest.fixture(autouse=True)
def tri_stupeni(tmp_path_factory, monkeypatch):
    """Механика подъёма — на копии правил с тремя ступенями; в боевых только low (TG 5947, tests_tier_ladder.py)."""
    with open(KD.resources_path(), encoding='utf-8') as f:
        pravila = json.load(f)
    pravila['tier_ladder'] = ['low', 'medium', 'high']
    put = tmp_path_factory.mktemp('tri') / 'salad-resources.json'
    put.write_text(json.dumps(pravila, ensure_ascii=False), encoding='utf-8')
    monkeypatch.setattr(KD, 'resources_path', lambda: str(put))


@pytest.fixture(autouse=True)
def svoj_reestr(tmp_path_factory, monkeypatch):
    d = tmp_path_factory.mktemp('reestr')
    monkeypatch.setenv('SALAD_HOLDERS_DIR', str(d))
    return d


class Vremya:
    """Часы прогона: каждый тик цикла сдвигает их на `tik` секунд."""

    def __init__(self, tik):
        self.t, self.tik = 1000.0, tik

    def __call__(self):
        return self.t

    def sleep(self, _s):
        self.t += self.tik
        time.sleep(0.002)


class Lestnica(T.Cloud):
    """Облако, где на тарифах из `pusto` машин не дают (экземпляров нет). Тариф виден по имени: …m — medium, …h — high."""

    def __init__(self, tmp, pusto=('low',), **kw):
        super().__init__(tmp, **kw)
        self.pusto, self.on_wait = set(pusto), None

    @staticmethod
    def tier_of(name):
        return {'m': 'medium', 'h': 'high'}.get(name[-1], 'low')

    def instances(self, name):
        return [] if self.tier_of(name) in self.pusto else [{'state': 'running'}]

    def created(self):
        return [n for what, n in self.log if what == 'create']


def lestnica_run(spec, cloud, tmp, t, say=None, refusal='', **kw):
    said = say if say is not None else []
    cloud.clock = t                                             # время /start — по часам прогона

    def make_ladder(name, base, tier, price, t0):
        return KD.TierLadder(tier, price, t0, lambda up: (PRICES[up], refusal), lambda m: said.append(m), name=name)
    kw.setdefault('max_s', 3600)
    kw.setdefault('silent_s', 1e9)
    return T.mk_run(spec, cloud, tmp, clock=t, sleep=t.sleep, price=PRICES['low'], tier='low', make_ladder=make_ladder, prepare=lambda n, tier: PRICES[tier], **kw)


def summary(tmp):
    return json.loads((tmp / 'out/summary.json').read_text(encoding='utf-8'))


# ---------------------------------------------------------------- подъём по ступеням
def test_net_mashin_podyom_stupenyu(tmp_path):
    spec, _ = T.mk_spec(tmp_path)
    cloud, said = Lestnica(tmp_path), []
    run = lestnica_run(spec, cloud, tmp_path, Vremya(60), said, max_s=1e9)   # потолок времени тут не проверяем: часы подставные (60 тиков×60 с), а расчёт идёт в настоящем подпроцессе — на занятой машине он не успевал за 60 тиков и пачку срезало «потолком времени 60 мин»
    assert run.execute(['trial-recount-1-aa-1']) == 0, run.halt
    assert cloud.created() == ['trial-recount-1-aa-1', 'trial-recount-1-aa-1m']
    assert cloud.log.index(('stop', 'trial-recount-1-aa-1')) < cloud.log.index(('create', 'trial-recount-1-aa-1m')), 'прежняя погашена ДО новой'
    assert cloud.stopped() == set(cloud.created())
    assert any('нет машин 30 мин → medium' in m for m in said)
    data = summary(tmp_path)
    assert data['tiers'] == {'trial-recount-1-aa-1': 'low', 'trial-recount-1-aa-1m': 'medium'} and data['done'] == data['total']
    billed = run.billed_s(run.clock())
    assert billed['trial-recount-1-aa-1'] >= 30 * 60 and run.money() > 0
    assert run.money() == pytest.approx(sum(KD.cost_usd(billed[n], PRICES[data['tiers'][n]]) for n in billed)), 'деньги — по цене своей ступени'
    assert run.money() > sum(KD.cost_usd(billed[n], PRICES['low']) for n in billed)
    assert json.loads((tmp_path / 'out' / SR.GROUPS_FILE).read_text()) == ['trial-recount-1-aa-1']


def test_nigde_net_mashin_do_verha_i_stop(tmp_path):
    """Потолок времени 60 мин не срезает лестницу, пока нет ни одной машины; вся лестница — не дольше своих пределов; всё погашено."""
    spec, _ = T.mk_spec(tmp_path)
    cloud, said, t = Lestnica(tmp_path, pusto=('low', 'medium', 'high')), [], Vremya(60)
    run = lestnica_run(spec, cloud, tmp_path, t, said)
    assert run.execute(['g']) == 1
    assert cloud.created() == ['g', 'gm', 'gh'] and cloud.stopped() == {'g', 'gm', 'gh'} and not run.halt
    assert 300 * 60 <= t.t - 1000 <= KD.ladder_wait_max_min() * 60 + 600
    assert sum(m.startswith(KD.DIRECTOR_MARK) for m in said) == 1
    assert summary(tmp_path)['waited_no_machine_s'] >= 300 * 60


def test_podyom_zapreschyon_zhdyom_i_sdayomsya(tmp_path):
    spec, _ = T.mk_spec(tmp_path)
    cloud, said = Lestnica(tmp_path), []
    run = lestnica_run(spec, cloud, tmp_path, Vremya(300), said, refusal='ворота предела: занято')
    assert run.execute(['g']) == 1
    assert cloud.created() == ['g'] and cloud.stopped() == {'g'} and any('ворота предела' in m for m in said)


def test_stop_ne_podtverzhdyon_vyshe_ne_idyom(tmp_path):
    spec, _ = T.mk_spec(tmp_path)
    cloud = Lestnica(tmp_path)
    cloud.unstoppable.add('g')
    assert lestnica_run(spec, cloud, tmp_path, Vremya(300)).execute(['g']) == 4
    assert cloud.created() == ['g']


@pytest.mark.parametrize('metka', ['потолок денег', 'стоп серии'])
def test_pri_stop_prichine_novuyu_gruppu_ne_sozdayom(tmp_path, metka):
    spec, _ = T.mk_spec(tmp_path)
    cloud = Lestnica(tmp_path)
    run = lestnica_run(spec, cloud, tmp_path, Vremya(300), stop_reason=lambda: metka if ('stop', 'g') in cloud.log else '')
    assert run.execute(['g']) == 1
    assert cloud.created() == ['g'] and run.halt == metka


def test_poka_zhdyom_obraz_stupeni_vyshe_ostalnye_rabotayut(tmp_path):
    spec, _ = T.mk_spec(tmp_path, n=6)
    seen = {}

    class Zhdyom(Lestnica):
        def instances(self, name):
            return [] if name == 'g2' else [{'state': 'running'}]

        def create(self, name):
            if name == 'g2m':
                assert self.on_wait, 'на время подъёма есть кому обслужить остальных'
                do = time.time() + 20
                while run.done_count() < 2 and time.time() < do:
                    self.on_wait()
                    time.sleep(0.01)
                seen['gotovo'] = run.done_count()
            return super().create(name)
    cloud = Zhdyom(tmp_path)
    run = lestnica_run(spec, cloud, tmp_path, Vremya(31 * 60), max_s=1e9)
    run.tick_s = 0.001
    assert run.execute(['g1', 'g2']) == 0
    assert seen['gotovo'] >= 2 and cloud.on_wait is None


def test_ochered_pusta_ne_podnimaemsya(tmp_path):
    spec, _ = T.mk_spec(tmp_path)
    cloud = Lestnica(tmp_path)
    run = lestnica_run(spec, cloud, tmp_path, Vremya(1))
    run.nodes.append(SR.Node('g'))
    node = run.nodes[0]
    node.ladder = types.SimpleNamespace(to='medium', give_up=False, holding=True)
    run.todo.clear()
    run.created.append('g')
    run.wait_machine(node, True)
    assert not run.climbs and node.dead and cloud.stopped() == {'g'}


# ---------------------------------------------------------------- имена групп
def test_dva_zapuska_v_odnu_sekundu_dve_gruppy():
    a, b = SR.group_names(5, '1205174000'), SR.group_names(5, '1205174000')
    assert not set(a) & set(b) and len(set(a)) == 5
    assert all(n.startswith(SR.SL.ORPHAN_PREFIX) and len(n) + 1 <= 63 for n in a), 'префикс сторожа и предел длины имени Salad (с суффиксом ступени)'
    assert SR.renamed(a[0]) != a[0] and SR.renamed(a[0]).endswith('-1')


def test_imya_zanyato_novoe_imya_chuzhuyu_ne_trogaem(tmp_path):
    spec, _ = T.mk_spec(tmp_path)
    busy = 'trial-recount-1205174000-aaaa-1'

    class Zanyato(Lestnica):
        def create(self, name):
            if name == busy:
                self.log.append(('create', name))
                return False, 'name_conflict', 0.0
            return super().create(name)
    cloud = Zanyato(tmp_path, pusto=())
    run = lestnica_run(spec, cloud, tmp_path, Vremya(1), rename=SR.renamed)
    assert run.execute([busy]) == 0
    new = cloud.created()[1]
    assert new != busy and cloud.stopped() == {new}, 'чужую группу не гасим'
    assert ('request_stop', busy) not in cloud.log
    assert json.loads((tmp_path / 'out' / SR.GROUPS_FILE).read_text()) == [new], '--stop чужую не тронет'


def test_imya_zanyato_vse_popytki(tmp_path):
    spec, _ = T.mk_spec(tmp_path)

    class Vsegda(Lestnica):
        def create(self, name):
            self.log.append(('create', name))
            return False, 'name_conflict', 0.0
    cloud = Vsegda(tmp_path)
    assert lestnica_run(spec, cloud, tmp_path, Vremya(1), rename=SR.renamed).execute(['trial-recount-1-aa-1']) == 1
    assert len(cloud.created()) == SR.NAME_TRIES and not cloud.stopped()


class ZanyatoMG:
    def __init__(self):
        self.calls = []

    def api(self, path, method='GET', *a):
        self.calls.append((method, path))
        if method == 'POST' and path == '':
            return 400, {'type': 'name_conflict', 'title': 'Bad Request', 'status': 400}
        return 200, {'name': path.strip('/'), 'current_state': {'status': 'running'}}


@pytest.mark.parametrize('keep', [True, False])
def test_create_and_start_chuzhuyu_gruppu_ne_gasit(monkeypatch, keep):
    released, stopped = [], []
    monkeypatch.setattr(KD, 'ceiling_admit', lambda *a, **kw: (True, 'ok'))
    monkeypatch.setattr(KD, 'ceiling_release', released.append)
    br = types.SimpleNamespace(stop_and_verify=lambda n: stopped.append(n) or True)
    got = KD.create_and_start(ZanyatoMG(), br, 'g', {'name': 'g'}, say_fn=lambda *a: None, sleep=lambda s: None, keep_conflict=keep)
    if keep:
        assert got == (False, 0.0, 'name_conflict') and not stopped and not released
    else:                                                       # прочие драйверы — как было
        assert got == (False, 0.0, 'create_http_400') and stopped == ['g'] and released == ['g']


def test_chuzhaya_zapis_derzhatelya_ne_perepisyvaetsya(monkeypatch):
    assert SR.SL.HR.write('trial-recount-x-1', 'salad_recount', pid=os.getppid())
    monkeypatch.setattr(SR.KD, 'create_and_start', lambda *a, **kw: pytest.fail('создавать нельзя'))
    cloud = SR.SaladCloud(T.FakeMG([]), None, {'trial-recount-x-1': {}}, 'k')
    assert cloud.create('trial-recount-x-1') == (False, 'name_conflict', 0.0)
    assert SR.SL.HR.read('trial-recount-x-1')['pid'] == os.getppid()


def test_salad_cloud_keep_conflict_i_sluzhba_vo_vremya_ozhidaniya(monkeypatch):
    got = {}

    def create_and_start(MG, BR, name, body, **kw):
        got.update(kw)
        kw['sleep'](0)
        return False, 0.0, 'name_conflict'
    monkeypatch.setattr(SR.KD, 'create_and_start', create_and_start)
    cloud = SR.SaladCloud(T.FakeMG([]), None, {'g': {}}, 'k')
    calls = []
    cloud.on_wait = lambda: calls.append(1)
    assert cloud.create('g') == (False, 'name_conflict', 0.0) and got['keep_conflict'] and calls == [1] and SR.SL.HR.read('g') is None


# ---------------------------------------------------------------- --stop
def fake_salad_modules(monkeypatch, br=None, mg=None):
    br = br or types.ModuleType('bench_run')
    if mg is None:
        mg = types.ModuleType('migrate_groups')
    mg.env_from_file, mg.ghcr_auth = lambda: None, lambda: {}
    monkeypatch.setitem(sys.modules, 'bench_run', br)
    monkeypatch.setitem(sys.modules, 'migrate_groups', mg)


@pytest.mark.parametrize('flag', ['--stop', '--stop-only'])
def test_stop_gasit_vse_stupeni(tmp_path, monkeypatch, flag):
    _spec, path = T.mk_spec(tmp_path)
    out = tmp_path / 'out'
    out.mkdir()
    (out / SR.GROUPS_FILE).write_text(json.dumps(['a-1', 'a-2', 'a-3']))
    est = {'a-1', 'a-1m', 'a-1h', 'a-2', 'a-3m'}                # a-3: нижней нет, ступень выше есть
    stopped = []
    br = types.ModuleType('bench_run')
    br.group_state = lambda n: (200, 'running', {}) if n in est else (404, None, None)
    br.stop_and_verify = lambda n: stopped.append(n) or True
    fake_salad_modules(monkeypatch, br)
    assert SR.main(['run', '--spec', path, '--out', str(out), flag]) == 0
    assert set(stopped) == est and (out / SR.STOP_FILE).exists()
    br.stop_and_verify = lambda n: n != 'a-1m'
    assert SR.main(['run', '--spec', path, '--out', str(out), flag]) == 4, 'не подтвердили — не молчим'


def test_stop_bez_spiska(tmp_path):
    _spec, path = T.mk_spec(tmp_path)
    assert SR.main(['run', '--spec', path, '--out', str(tmp_path / 'net'), '--stop']) == 2


# ---------------------------------------------------------------- сквозной run --apply
def skvoznoj(tmp_path, monkeypatch, cloud):
    """Настоящий `main run --apply`: подставные только Salad (образ, цены, тело группы, облако). Тело группы проверяется настоящими воротами тарифа."""
    spec, path = T.mk_spec(tmp_path)
    code = T.code_of(spec)
    fake_salad_modules(monkeypatch)
    bodies, ledger, said = {}, [], []

    def group_body(name, image, tier, *a, **kw):
        refusal = KD.tier_refusal({'tier': 'low'}, tier)
        assert refusal is None, refusal
        bodies[name] = tier
        return {'name': name}
    for name, value in (('check_image', lambda *a: (True, 'ok', 1)), ('resource_profile', lambda w: {'card': 'c', 'card_fallbacks': []}),
                        ('gpu_class', lambda mg, card, tier: (f'id-{tier}', PRICES[tier])), ('profile_resources', lambda *a: {'cpu': 8}), ('group_body', group_body),
                        ('require_slot', lambda: None), ('series_bind', lambda k: None), ('series_stop_reason', lambda: ''), ('ceiling_admit', lambda *a, **kw: (True, '')),
                        ('ledger_append', lambda rec: ledger.append(rec)), ('ladder_rules', lambda path=None: (['low', 'medium', 'high'], 0.002, 0.5))):
        monkeypatch.setattr(SR.KD, name, value)
    monkeypatch.setattr(SR.KW, 'bundle', lambda w: (['c'], 'z'))
    monkeypatch.setattr(SR, 'code_pack', lambda *a: 'eA==')
    monkeypatch.setattr(SR, 'code_body', lambda *a: code)
    monkeypatch.setattr(SR, 'install_signals', lambda: None)
    monkeypatch.setattr(SR, 'guard_problem', lambda: '')
    monkeypatch.setattr(SR, 'say', lambda *a: said.append(' '.join(map(str, a))))
    monkeypatch.setenv('SALAD_API_KEY', 'k')

    def salad_cloud(MG, BR, ready, key, say):
        cloud.bodies = ready
        return cloud
    monkeypatch.setattr(SR, 'SaladCloud', salad_cloud)
    monkeypatch.setitem(SR.Run.__init__.__kwdefaults__, 'tick_s', 0.02)
    argv = ['run', '--spec', path, '--out', str(tmp_path / 'out'), '--image', 'i', '--groups', '2', '--cap', '0.3', '--apply']
    return argv, bodies, ledger, said


def test_run_start_low_i_podyom_cherez_vorota(tmp_path, monkeypatch):
    cloud = Lestnica(tmp_path)
    argv, bodies, ledger, said = skvoznoj(tmp_path, monkeypatch, cloud)
    assert SR.main(argv) == 0, said[-8:]
    low = [n for n, tier in bodies.items() if tier == 'low']
    up = [n for n, tier in bodies.items() if tier == 'medium']
    assert len(low) == 2 and up and all(n[:-1] in low for n in up), bodies
    assert cloud.created()[:2] == low and ledger[0]['groups'] == cloud.created() and cloud.stopped() == set(cloud.created())
    assert not KD._GRANTED, 'право на ступени выше снято'


def test_run_vidit_metku_stop(tmp_path, monkeypatch):
    out = tmp_path / 'out'

    class PosleStopa(Lestnica):
        def instances(self, name):
            (out / SR.STOP_FILE).write_text('x')                # команда --stop пришла, пока драйвер жив
            return super().instances(name)
    cloud = PosleStopa(tmp_path, pusto=('low', 'medium', 'high'))
    argv, _bodies, _ledger, said = skvoznoj(tmp_path, monkeypatch, cloud)
    assert SR.main(argv) == 1
    assert len(cloud.created()) == 2 and cloud.stopped() == set(cloud.created()) and any('--stop' in m for m in said)
    assert SR.main(argv) == 2, 'в папку с метками прошлого прогона второй раз не пишем'
