"""Автоочистка диска pakardev (Z150-n1, tools/ops/dev_avto.py): порог, лесенка «архив → удаление», пределы, стоп по цели, тревога.
Всё на подставных функциях: ни диск, ни Azure, ни HDD не трогаются. Запуск: `python -m pytest tools/ops/tests/test_dev_avto.py -q`."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dev_avto as D  # noqa: E402

GB = 1 << 30


class FakeL:
    """Подставной logs_archive: кандидаты на HDD, prune_one, alert."""

    def __init__(self, cands, prune_ok=True):
        self.cands = cands
        self.prune_ok = prune_ok
        self.pruned = []
        self.alerts = []

    def rules(self):
        return {'dst': '/mnt/hdd/x', 'src': '~/remlab-logs'}

    def hdd_candidates(self, r, repo):
        return [dict(c) for c in self.cands], [('живая', 'вход живого прогона')]

    def prune_one(self, c, r, repo=None):
        self.pruned.append(c['name'])
        return (self.prune_ok, f'{c["name"]}: удалено' if self.prune_ok else f'❗ {c["name"]}: отказ')

    def alert(self, text):
        self.alerts.append(text)
        return True


class Disk:
    """Свободное место: `/` и HDD; удаление папки с HDD освобождает HDD, перенос на HDD освобождает `/`."""

    def __init__(self, root, hdd, cands=()):
        self.v = {'/': root, '/mnt/hdd/x': hdd}
        self.sizes = {c['name']: c['total'] / GB for c in cands}
        self.moves = 0

    def free(self, p):
        return self.v[p]

    def perenos(self):
        self.moves += 1
        return 0

    def na_hdd_osvobodilos(self, name):
        self.v['/mnt/hdd/x'] += self.sizes[name]


def cand(name, gb, age=30):
    return {'name': name, 'path': '/mnt/hdd/x/' + name, 'total': int(gb * GB), 'age_d': age}


def run(L, disk, apply=True, arhiv=None, **kw):
    logs = []
    arhiv = arhiv or (lambda name, koren: True)

    def prune_with_space(c, r, repo=None):
        ok, msg = FakeL.prune_one(L, c, r, repo)
        if ok:
            disk.na_hdd_osvobodilos(c['name'])
        return ok, msg
    L.prune_one = prune_with_space
    res = D.prohod(L, apply, logs.append, arhiv=arhiv, perenos=disk.perenos, free=disk.free, repo='/repo', **kw)
    return res, logs


def test_mesta_hvataet_molchit():
    L = FakeL([cand('a', 5)])
    d = Disk(28, 43)
    res, logs = run(L, d)
    assert not res['deistvie'] and logs == [] and L.pruned == [] and d.moves == 0


def test_proba_nichego_ne_menyaet_i_govorit_vsegda():
    L = FakeL([cand('a', 5)])
    d = Disk(12, 10)
    arhiv_calls = []
    res, logs = run(L, d, apply=False, arhiv=lambda n, k: arhiv_calls.append(n) or True)
    assert res['deistvie'] and arhiv_calls == [] and L.pruned == [] and d.moves == 0
    assert any('проба' in x for x in logs)
    _, logs2 = run(FakeL([]), Disk(30, 50), apply=False)
    assert any('места хватает' in x for x in logs2)


def test_malo_na_kornevom_hdd_est_mesto_tolko_perenos():
    L = FakeL([cand('a', 5)])
    d = Disk(12, 80)

    def perenos():
        d.moves += 1
        d.v['/'] = 30
        return 0
    logs = []
    res = D.prohod(L, True, logs.append, arhiv=lambda n, k: True, perenos=perenos, free=d.free, repo='/repo')
    assert d.moves == 1 and L.pruned == [] and res['arhiv'] == []


def test_hdd_polon_snachala_arhiv_potom_udalenie_v_poryadke_starshih():
    cs = [cand('novaya', 4, age=15), cand('staraya', 6, age=90), cand('srednyaya', 3, age=40)]
    L = FakeL(cs)
    d = Disk(30, 12, cs)
    order = []
    res, logs = run(L, d, arhiv=lambda n, k: order.append(('arhiv', n)) or True)
    assert res['arhiv'][0] == 'staraya' and L.pruned[0] == 'staraya'
    # каждое удаление идёт строго после архива этой же папки
    assert res['udaleno'] == L.pruned and set(res['udaleno']) == set(res['arhiv'])
    assert order[0] == ('arhiv', 'staraya')


def test_melochi_ne_arhiviruem_i_bolshie_pervymi():
    cs = [cand('kroshka', 0.01, 99), cand('srednyaya', 3, 20), cand('bolshaya', 9, 15)]
    L = FakeL(cs)
    d = Disk(30, 10, cs)
    order = []
    res, logs = run(L, d, arhiv=lambda n, k: order.append(n) or True)
    assert 'kroshka' not in order and order[0] == 'bolshaya'
    L2 = FakeL([cand('kroshka', 0.01, 99)])
    res2, logs2 = run(L2, Disk(30, 10, L2.cands))
    assert res2['arhiv'] == [] and any('освобождать нечего' in x for x in logs2)


def test_arhiv_ne_ok_nichego_ne_udalyaetsya():
    cs = [cand('a', 5, 60), cand('b', 5, 50)]
    L = FakeL(cs)
    d = Disk(30, 10, cs)
    res, logs = run(L, d, arhiv=lambda n, k: n == 'b')
    assert 'a' not in L.pruned and res['otkaz'] == ['a'] and L.pruned == ['b']
    assert any('НЕ УДАЛЯЮ' in x for x in logs)


def test_prune_otkazal_papka_ostayotsya_v_otkazah():
    cs = [cand('a', 5, 60)]
    L = FakeL(cs, prune_ok=False)
    d = Disk(30, 10, cs)
    res, _ = run(L, d)
    assert res['arhiv'] == ['a'] and res['udaleno'] == [] and res['otkaz'] == ['a']


def test_predely_papok_i_gigabaytov():
    cs = [cand(f'p{i}', 2, age=100 - i) for i in range(10)]
    L = FakeL(cs)
    d = Disk(30, 5, cs)
    res, _ = run(L, d, maks_papok=3, maks_gb=100)
    assert len(res['udaleno']) == 3
    cs2 = [cand(f'q{i}', 8, age=100 - i) for i in range(6)]
    L2 = FakeL(cs2)
    res2, _ = run(L2, Disk(30, 5, cs2), maks_papok=10, maks_gb=20)
    assert len(res2['udaleno']) == 2          # 8 + 8 = 16 ≤ 20, третья дала бы 24


def test_stop_kogda_cel_dostignuta():
    cs = [cand("a", 30, 90), cand("b", 5, 80), cand("c", 5, 70)]
    L = FakeL(cs)
    d = Disk(30, 14, cs)
    res, logs = run(L, d, maks_gb=100)
    assert res['udaleno'] == ['a'] and any('цель достигнута' in x for x in logs)     # 14 + 30 = 44 ≥ 40


def test_trevoga_kogda_posle_vsego_men_15():
    L = FakeL([])
    d = Disk(12, 5)
    res, _ = run(L, d)
    assert res['trevoga'] and len(L.alerts) == 1 and '12.0' in L.alerts[0]
    L2 = FakeL([])
    res2, _ = run(L2, Disk(17, 80))
    assert not res2['trevoga'] and L2.alerts == []


def test_posle_osvobozhdeniya_hdd_perenos_eshche_raz():
    cs = [cand('a', 25, 90)]
    L = FakeL(cs)
    d = Disk(12, 10, cs)

    def perenos():
        d.moves += 1
        if d.v['/mnt/hdd/x'] >= 30:
            d.v['/'] = 40
        return 0
    logs = []

    def prune(c, r, repo=None):
        d.na_hdd_osvobodilos(c['name'])
        return True, 'ok'
    L.prune_one = prune
    res = D.prohod(L, True, logs.append, arhiv=lambda n, k: True, perenos=perenos, free=d.free, repo='/repo', maks_gb=100)
    assert res['udaleno'] == ['a'] and d.moves == 1 and any('ещё раз перенос' in x for x in logs)
