"""Пересчёты Salad, четыре мелочи совета 255 (T-20261205-26). Без сети, денег и Salad: облако и часы подставные. Потолок времени у этих проверок снят (`max_s=10 ** 7`): сами они идут по 53–62 «минуты» подставных часов
рядом с обычным потолком 60 — на нагруженной машине (параллельные pytest в prepush) их упирало в потолок и прогон кончался кодом 1 вместо 0.
  python -m pytest tools/ops/tests/test_salad_recount_t26.py -q
1. имя в `groups.json`, `tiers`, `prices` попадает только ПОСЛЕ create (чужое занятое имя нигде не остаётся);
2. `instances` = None три раза подряд → «машины нет» по сторожу 15 мин (часы не стоят);
3. `--stop`/потолок, пока ждём образ группы ступенью выше → ожидание прервано, `/start` погашенной группе не шлём;
4. `group_names`/`renamed` берут хвост из одной функции `KD.name_tail`."""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_salad_recount as T  # noqa: E402
import test_salad_recount_ladder as L  # noqa: E402

SR, KD = T.SR, T.SR.KD
svoj_reestr = L.svoj_reestr                                       # fixture: свой реестр держателей
tri_stupeni = L.tri_stupeni                                       # fixture: копия правил с тремя ступенями


def groups_file(tmp):
    p = tmp / 'out' / SR.GROUPS_FILE
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


# ---------------------------------------------------------------- 1. имя пишем после create
class Zanyato(L.Lestnica):
    """Первые имена из `busy` заняты чужой группой: create возвращает name_conflict. В момент create снимаем `groups.json`."""

    def __init__(self, tmp, busy, **kw):
        super().__init__(tmp, **kw)
        self.busy, self.seen = set(busy), []

    def create(self, name):
        self.seen.append((name, groups_file(self.tmp)))
        if name in self.busy:
            self.log.append(('conflict', name))
            return False, 'name_conflict', 0.0
        return super().create(name)


def test_imya_v_groups_json_tolko_posle_create(tmp_path):
    spec, _ = T.mk_spec(tmp_path)
    busy = 'trial-recount-1-aa-1'
    cloud = Zanyato(tmp_path, [busy], pusto=())
    run = L.lestnica_run(spec, cloud, tmp_path, L.Vremya(60), rename=SR.renamed, max_s=10 ** 7)
    assert run.execute([busy]) == 0
    first = cloud.seen[0]
    assert first[0] == busy and not (first[1] or []), 'в момент create занятого имени его в groups.json ещё нет (убитый здесь драйвер чужого имени не оставит)'
    new = [n for n, _g in cloud.seen if n != busy]
    assert len(new) == 1 and cloud.seen[1][0] == new[0] and not [n for n in (cloud.seen[1][1] or []) if n in (busy,)], 'и при создании нового имени чужого в списке нет'
    assert groups_file(tmp_path) == [new[0]] and busy not in groups_file(tmp_path), 'после create в списке только наше имя'
    data = json.loads((tmp_path / 'out/summary.json').read_text(encoding='utf-8'))
    assert busy not in data['tiers'] and busy not in data['prices_h'] and busy not in data['billed_s'], 'чужое имя не попадает в tiers/prices/учёт денег'
    assert set(data['tiers']) == {new[0]} and set(data['prices_h']) == {new[0]}
    assert busy not in cloud.stopped() and busy not in run.created, 'чужую группу не гасили'


def test_imya_zanyato_trizhdy_nichego_ne_ostayotsya(tmp_path):
    spec, _ = T.mk_spec(tmp_path)
    names = ['trial-recount-1-aa-1']
    cloud = Zanyato(tmp_path, [])

    class Vsyo(Zanyato):
        def create(self, name):
            self.seen.append((name, groups_file(self.tmp)))
            self.log.append(('conflict', name))
            return False, 'name_conflict', 0.0
    cloud = Vsyo(tmp_path, [])
    run = L.lestnica_run(spec, cloud, tmp_path, L.Vremya(60), rename=SR.renamed, max_s=10 ** 7)
    run.execute(names)
    assert len(cloud.seen) == SR.NAME_TRIES and cloud.stopped() == set()
    assert not groups_file(tmp_path) and not run.tiers and not run.prices, 'занято 3 раза: ни списка, ни учёта, ни гашения'


def test_sozdana_no_ne_zapushchena_imya_v_spiske(tmp_path):
    """Создание отказало НЕ из-за имени (группа могла появиться): имя в списке есть — `--stop` до неё достанет."""
    spec, _ = T.mk_spec(tmp_path)
    cloud = L.Lestnica(tmp_path, pusto=())
    cloud.refuse.add('g')
    run = L.lestnica_run(spec, cloud, tmp_path, L.Vremya(60), max_s=10 ** 7)
    run.execute(['g'])
    assert groups_file(tmp_path) == ['g'] and ('stop', 'g') in cloud.log


# ---------------------------------------------------------------- 2. instances = None
class Molchit(L.Lestnica):
    """`instances` отвечает None (сбой API) `ploho` раз подряд, потом — как обычно."""

    def __init__(self, tmp, ploho, **kw):
        super().__init__(tmp, **kw)
        self.ploho, self.asked = ploho, 0

    def instances(self, name):
        self.asked += 1
        if self.asked <= self.ploho:
            return None
        return super().instances(name)


def test_instances_none_tri_raza_podryad_mashiny_net_po_storozhu_15_min(tmp_path):
    spec, _ = T.mk_spec(tmp_path)
    cloud, t = Molchit(tmp_path, 10 ** 6), L.Vremya(60)
    run = L.lestnica_run(spec, cloud, tmp_path, t, max_s=10 ** 7)
    assert run.execute(['g']) == 1
    assert cloud.stopped() == {'g'} and cloud.created() == ['g'], 'группа погашена, выше не поднимались (машины не видно, а не «нет машин на тарифе»)'
    assert any('API не отвечает' in (e['extra'] or '') for e in run.events)
    assert SR.NO_MACHINE_S <= t.t - 1000 <= SR.NO_MACHINE_S + 600, f'ждали по сторожу {SR.NO_MACHINE_S // 60} мин, а не вечно ({(t.t - 1000) / 60:.1f} мин)'
    assert run.free_s < 120, 'часы потолка времени не стояли всё это время'


def test_instances_none_dva_raza_ne_povod(tmp_path):
    spec, _ = T.mk_spec(tmp_path)
    cloud = Molchit(tmp_path, SR.API_FAIL_MAX - 1, pusto=())
    run = L.lestnica_run(spec, cloud, tmp_path, L.Vremya(60), max_s=10 ** 7)
    assert run.execute(['g']) == 0
    assert not any('API не отвечает' in (e['extra'] or '') for e in run.events), 'два сбоя подряд — только ждём'


def test_instances_none_schyotchik_sbrasyvaetsya(tmp_path):
    spec, _ = T.mk_spec(tmp_path)
    cloud = L.Lestnica(tmp_path, pusto=())
    seq = [None, None, [{'state': 'allocating'}], None, None, [{'state': 'allocating'}], None, None]
    real = cloud.instances
    cloud.instances = lambda name: seq.pop(0) if seq else real(name)
    run = L.lestnica_run(spec, cloud, tmp_path, L.Vremya(60), max_s=10 ** 7)
    assert run.execute(['g']) == 0
    assert not any('API не отвечает' in (e['extra'] or '') for e in run.events), 'сбои не подряд — счётчик сбрасывается'


# ---------------------------------------------------------------- 3. --stop во время ожидания образа ступени выше
def test_stop_poka_zhdyom_obraz_start_pogashennoy_gruppe_ne_shlyom(tmp_path):
    spec, _ = T.mk_spec(tmp_path)
    flag = {'stop': False}

    class Zhdyom(L.Lestnica):
        def create(self, name):
            self.log.append(('create', name))
            if name == 'gm':
                flag['stop'] = True                                 # оператор нажал --stop, пока ждём образ
                for _ in range(5):
                    self.on_wait()                                  # здесь должно прерваться
                self.log.append(('start', name))                    # сюда доходить нельзя: это и есть `/start`
            self.machine(name)
            return True, '', self.clock()

    cloud = Zhdyom(tmp_path)
    run = L.lestnica_run(spec, cloud, tmp_path, L.Vremya(300), stop_reason=lambda: 'стоп по команде --stop' if flag['stop'] else '', max_s=10 ** 7)
    rc = run.execute(['g'])
    assert ('start', 'gm') not in cloud.log, '/start погашенной группе не послан'
    assert cloud.created() == ['g', 'gm'] and cloud.stopped() == {'g', 'gm'}, 'недосозданная группа погашена с проверкой'
    assert run.halt == 'стоп по команде --stop' and cloud.on_wait is None and rc in (1, 3)


def test_potolok_poka_zhdyom_obraz_to_zhe_preryvanie(tmp_path):
    """Потолок времени настал во время ожидания образа — то же прерывание: `/start` не шлём, группа погашена."""
    spec, _ = T.mk_spec(tmp_path)
    started, t = [], L.Vremya(300)

    class Zhdyom(L.Lestnica):
        def create(self, name):
            self.log.append(('create', name))
            if name == 'gm':
                for _ in range(3):
                    t.t += 10 ** 5                                  # время вышло, пока ждём образ
                    self.on_wait()
                started.append(name)                                # сюда доходить нельзя
            self.machine(name)
            return True, '', self.clock()

    cloud = Zhdyom(tmp_path)
    run = L.lestnica_run(spec, cloud, tmp_path, t, max_s=3 * 3600)
    run.execute(['g'])
    assert not started and 'gm' in cloud.stopped() and run.halt.startswith('потолок времени')


# ---------------------------------------------------------------- 4. одна функция хвоста
def test_hvost_imeni_iz_odnoy_funktsii(monkeypatch):
    monkeypatch.setattr(KD, 'name_tail', lambda: 'beef')
    assert SR.group_names(2, '1205190000') == [f'{SR.SL.ORPHAN_PREFIX}1205190000-beef-1', f'{SR.SL.ORPHAN_PREFIX}1205190000-beef-2']
    assert SR.renamed('trial-recount-1205190000-aa11-2') == 'trial-recount-1205190000-beef-2'
    assert SR.renamed(SR.group_names(1, '1')[0]).endswith('-1')


def test_new_suffix_krome_togo_ne_dubliruetsya_v_recount():
    src = open(SR.__file__, encoding='utf-8').read()
    assert 'token_hex' not in src and 'import secrets' not in src, 'своей копии случайного хвоста в пересчётах нет'
