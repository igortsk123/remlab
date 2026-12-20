"""AD2 · сценарии E01–E03, E08, E11, E14–E18 (tools/direktor/ad2/scenarii.py и razbor/prognoz/nablyudatel/sovetnik; T-20261217-ai-director-2).
Подставной срез, каждая проверка — на своей копии базы; узел директора и git — подставные. Каждый сценарий проходит, и на
подложенной ошибке не проходит (E02 с совпавшим алиасом, E11 при здоровом узле — ok)."""
import os
import subprocess
import sys
from datetime import datetime, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_svodka import mir  # noqa: E402  (remlab_tmp.use и путь к ad2 — в test_ad2_import)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import nablyudeniya as nab  # noqa: E402
import scenarii as sc  # noqa: E402

NOW = datetime(2026, 12, 18, 10, 2, tzinfo=timezone.utc)


def baza(tmp_path, imya):
    (tmp_path / imya).mkdir()
    db, dom = mir(tmp_path / imya)
    nab.sobrat(db, NOW, koren=dom, okna={'algor': [], 'pakardev': ['рабочий p1']})
    return db


def test_e01_e02_e03(tmp_path):
    r1 = sc.e01(baza(tmp_path, 'a'))
    assert r1['prohod'] and r1['kandidaty'] == ['Z2']                # TG 6268 у Z2 нет в журнале — пробел, потом решение
    assert sc.e02(baza(tmp_path, 'b'))['prohod']
    r3 = sc.e03(baza(tmp_path, 'c'))
    assert r3['prohod'] and r3['versiy_vhoda'] == 2 and r3['a_odin_klyuch']


def test_e08_e18(tmp_path):
    r = sc.e08_e18(baza(tmp_path, 'a'), task='Z1')
    assert r['E08']['prohod'] and r['E08']['redakcii'] == [40, 70]
    assert r['E18']['prohod'] and r['E18']['na_15_min']['deystvie'] == 'observe' and r['E18']['posle_sroka']['deystvie'] == 'diagnose'


def test_e08_na_baze_gde_uzhe_est_operaciya(tmp_path, monkeypatch):
    """20.12: E08 требовал пустую таблицу операций и упал на живой базе после первой настоящей выдачи (Z96)."""
    db = baza(tmp_path, 'a')
    sc.e15(db)                                                              # оставляет в базе одну операцию
    r = sc.e08_e18(db, task='Z2')['E08']
    assert r['prohod'] and r['operacij_do'] == 1
    zamer = sc.pg.zamer

    def s_zakazom(c, *a):                                                   # прогноз, который сам что-то заказал, не проходит
        c.execute("INSERT INTO operations SELECT 'lishnyaya','lishnyaya',payload_hash,payload_ref,decision,permit,action,target,units,"
                  "'queued',created FROM operations LIMIT 1")
        return zamer(c, *a)
    db2 = baza(tmp_path, 'b')
    sc.e15(db2)
    monkeypatch.setattr(sc.pg, 'zamer', s_zakazom)
    r2 = sc.e08_e18(db2, task='Z2')['E08']
    assert not r2['prohod'] and not r2['operacii_te_zhe']


def test_e11(tmp_path):
    db = baza(tmp_path, 'a')
    zdorov = dict(mashina='algor', service=True, session=True, signal_file=True, mtime=int(NOW.timestamp()) - 120)
    r = sc.e11(db, zdorov, NOW)
    assert r['prohod'] and r['vyvody']['seychas'] in ('ok', 'check-sources') and r['vyvody']['uzel_otklyuchen_nochyu'] == 'external-alert'
    assert r['vyvody']['fayl_ubran'] == 'diagnose' and r['vyvody']['sessiya_zavershena'] == 'diagnose'


def test_e14(tmp_path):
    repo = tmp_path / 'git'
    repo.mkdir()
    g = lambda *a: subprocess.check_output(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *a], cwd=repo, text=True).strip()  # noqa: E731
    g('init', '-q')
    for n in range(5):
        (repo / 'f').write_text(str(n), encoding='utf-8'); g('add', 'f'); g('commit', '-qm', str(n))
    baza_sha, nash, chuzhoj = g('rev-parse', 'HEAD~1'), g('rev-parse', 'HEAD'), g('rev-parse', 'HEAD~3')
    r = sc.e14(baza(tmp_path, 'a'), str(repo), baza_sha, nash, chuzhoj)
    assert r['prohod'] and r['izmeneniy'] and 'разрешения нет' in r['bez_prava']['tekst'] and r['chuzhoj']['sha'] == chuzhoj


def test_e15_e16_e17(tmp_path):
    r15 = sc.e15(baza(tmp_path, 'a'), task='Z1')
    assert r15['prohod'] and r15['zakazov'] == 1 and r15['lishnij_variant'] == 'отказ: scope'
    assert sc.e16(baza(tmp_path, 'b'))['prohod']
    r17 = sc.e17(baza(tmp_path, 'c'), task='Z1')
    assert r17['prohod'] and r17['broni'][2].startswith('отказ') and r17['sovmestnoe_derevo_check_z44']


def test_nablyudatel_uzel_iz_plana(tmp_path):
    import nablyudatel as nb
    p = tmp_path / "plan.md"
    p.write_text("Директор: algor (проверка)\n", encoding="utf-8")
    vyzov = []
    def run(argv, **kw):
        vyzov.append(argv)
        return subprocess.CompletedProcess(argv, 0, "S1 1797000000\n", "")
    f = nb.fakty_uzla(run=run, plan=str(p))
    assert f["mashina"] == "algor" and vyzov[0][-2] == "algor@192.168.0.33" and f["mtime"] == 1797000000
    p.write_text("Директор: router\nДиректор: algor\n", encoding="utf-8")
    try:
        nb.fakty_uzla(run=run, plan=str(p))
    except nb.KTO.NeOpredelen:
        pass
    else:
        raise AssertionError("две строки «Директор:» — не выбирать")
