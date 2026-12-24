"""Тест сверки правил снимка с main — tools/ops/snimok_pravila.py (T-20261219-staryj-snimok, TG 8103: проба балкона шла из снимка со стопом недели 60 % вместо 97 %).
Временные папки и временный git; живой снимок, сеть и деньги не трогаются.
Порог 60 против 97 отказывает · 97 проходит · JSON-правила (формат не важен) · исключение с причиной / без причины · нет файла в main или в снимке — не расхождение ·
отставание «TG N: причина» · код выхода CLI 0/1/2 · боевой resolve_snapshot: явный снимок отказывает, живой не проверяется, отставание пропускает · сторож живого снимка · настоящий git."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(OPS))
sys.path.insert(0, str(OPS.parent / 'floorplan'))
import snimok_pravila as SP  # noqa: E402
import snimok_sverka as SS  # noqa: E402
import try_etazhi as TE  # noqa: E402

AGENT = 'tools/floorplan/opus_agent.py'
SROKI = 'tools/floorplan/sroki.json'
UCHETKI = 'tools/floorplan/rules/uchetki.json'
MAIN = {
    AGENT: 'WEEK_STOP = 97   # % недели\nFIVE = 80\nprivate = 1\nEFFORTS = ("low", "high")\n',
    SROKI: json.dumps({'a': 1, 'b': [1, 2]}),
    UCHETKI: json.dumps({'porog': {'nedelya': 97}}),
}
SPISOK = {'pravila_json': ['tools/**/rules/*.json', 'tools/**/*_rules.json', 'tools/floorplan/sroki.json'],
          'konstanty_v': [AGENT], 'isklyucheniya': []}


def chitat(files=None):
    f = MAIN if files is None else files
    return lambda put: f[put].encode('utf-8') if put in f else None


def snimok(root: Path, files: dict, name='snap-test') -> Path:
    d = root / name
    for f, t in files.items():
        (d / f).parent.mkdir(parents=True, exist_ok=True)
        (d / f).write_text(t, encoding='utf-8')
    return d


def test_stop_nedeli_60_otkaz(tmp_path):
    d = snimok(tmp_path, {**MAIN, AGENT: MAIN[AGENT].replace('97', '60')})
    r = SP.proverit(d, chitat(), SPISOK)
    assert not r['ok']
    assert r['rashozhdeniya'] == ['%s: WEEK_STOP — в снимке 60, в main 97' % AGENT]


def test_stop_nedeli_97_prohodit(tmp_path):
    r = SP.proverit(snimok(tmp_path, MAIN), chitat(), SPISOK)
    assert r['ok'] and r['rashozhdeniya'] == [] and r['sveren'] == 3


def test_nezakonnye_konstanty_ne_meshayut(tmp_path):
    d = snimok(tmp_path, {**MAIN, AGENT: MAIN[AGENT].replace('private = 1', 'private = 2')})   # имя не из заглавных — не правило
    assert SP.proverit(d, chitat(), SPISOK)['ok']


def test_novaya_konstanta_v_main_ne_v_snimke(tmp_path):
    d = snimok(tmp_path, {**MAIN, AGENT: 'WEEK_STOP = 97\nFIVE = 80\nEFFORTS = ("low", "high")\n'})
    glavnoe = {**MAIN, AGENT: MAIN[AGENT] + 'NOVYJ = 5\n'}
    r = SP.proverit(d, chitat(glavnoe), SPISOK)
    assert r['rashozhdeniya'] == ['%s: NOVYJ — в снимке \'<нет>\', в main 5' % AGENT]


def test_json_pravila_rashodyatsya(tmp_path):
    d = snimok(tmp_path, {**MAIN, UCHETKI: json.dumps({'porog': {'nedelya': 60}})})
    r = SP.proverit(d, chitat(), SPISOK)
    assert r['rashozhdeniya'] == ['%s: файл правил в снимке не такой, как в main' % UCHETKI]


def test_json_format_ne_vazhen(tmp_path):
    d = snimok(tmp_path, {**MAIN, SROKI: json.dumps({'b': [1, 2], 'a': 1}, indent=3)})
    assert SP.proverit(d, chitat(), SPISOK)['ok']


def test_isklyuchenie_s_prichinoj(tmp_path):
    d = snimok(tmp_path, {**MAIN, SROKI: '{"a": 2}'})
    spisok = {**SPISOK, 'isklyucheniya': [{'put': SROKI, 'prichina': 'снимок держит прежние сроки нарочно (T-1)'}]}
    r = SP.proverit(d, chitat(), spisok)
    assert r['ok'] and r['propushcheno'] == [(SROKI, 'снимок держит прежние сроки нарочно (T-1)')]


def test_isklyuchenie_bez_prichiny_otkaz(tmp_path):
    f = tmp_path / 'spisok.json'
    f.write_text(json.dumps({**SPISOK, 'isklyucheniya': [{'put': SROKI, 'prichina': '  '}]}), encoding='utf-8')
    with pytest.raises(SP.NeSvereno):
        SP.zagruzit_spisok(f)


def test_net_fajla_ne_rashozhdenie(tmp_path):
    d = snimok(tmp_path, {SROKI: MAIN[SROKI]})                      # в снимке нет opus_agent.py и uchetki.json — снимок подмножество
    assert SP.proverit(d, chitat(), SPISOK)['ok']
    d2 = snimok(tmp_path, {**MAIN, 'tools/floorplan/novyj_rules.json': '{}'}, name='snap-2')    # файла нет в main — не расхождение
    assert SP.proverit(d2, chitat(), SPISOK)['ok']


def test_net_snimka(tmp_path):
    with pytest.raises(SP.NeSvereno):
        SP.proverit(tmp_path / 'net-takogo', chitat(), SPISOK)


@pytest.mark.parametrize('s,ok', [('TG 8103: проба балкона, снимок нужен старый', True), ('потому что надо', False), ('TG 8103:', False), ('', False)])
def test_otstavanie_format(s, ok):
    assert (SP.otstavanie(s) is not None) is ok
    assert (SP.otstavanie(None, {'SNIMOK_OTSTAVANIE': s}) is not None) is ok


def _cli(monkeypatch, capsys, d, *argv):
    monkeypatch.setattr(SP, 'chitat_main_git', lambda ref, repo=SP.REPO: chitat())
    monkeypatch.setattr(SP, 'zagruzit_spisok', lambda path=SP.SPISOK: SPISOK)
    rc = SP.main([str(d), *argv])
    return rc, capsys.readouterr().out


def test_cli_kody_vyhoda(tmp_path, monkeypatch, capsys):
    staryj = snimok(tmp_path, {**MAIN, AGENT: MAIN[AGENT].replace('97', '60')}, 'staryj')
    rc, out = _cli(monkeypatch, capsys, snimok(tmp_path, MAIN, 'novyj'))
    assert rc == 0 and 'совпадают' in out
    rc, out = _cli(monkeypatch, capsys, staryj)
    assert rc == 1 and 'WEEK_STOP — в снимке 60, в main 97' in out and 'make_snapshot_sha.py' in out
    rc, out = _cli(monkeypatch, capsys, staryj, '--otstavanie', 'TG 8103: нужен старый снимок')
    assert rc == 0 and 'допущено отставанием: TG 8103' in out
    rc, out = _cli(monkeypatch, capsys, staryj, '--otstavanie', 'просто так')
    assert rc == 1
    rc, out = _cli(monkeypatch, capsys, tmp_path / 'net')
    assert rc == 2 and 'не сверены' in out


FILES_SNAP = {TE.RUNNER: 'print(1)\n', 'reader_v2.py': 'x = 2\n', 'plan_to_result.py': 'y = 3\n'}


def _snimok_celyj(root: Path, files: dict) -> Path:
    import hashlib
    d = snimok(root, {**FILES_SNAP, **files}, '20260101-0000-test')
    allf = sorted({**FILES_SNAP, **files})
    (d / 'SHA256SUMS').write_text(''.join('%s  %s\n' % (hashlib.sha256((d / f).read_bytes()).hexdigest(), f) for f in allf), encoding='utf-8')
    return d


def test_resolve_snapshot_yavnyj_staryj_otkaz(tmp_path, monkeypatch):
    monkeypatch.delenv('SNIMOK_OTSTAVANIE', raising=False)
    monkeypatch.setattr(SP, 'chitat_main_git', lambda ref, repo=SP.REPO: chitat())
    monkeypatch.setattr(SP, 'zagruzit_spisok', lambda path=SP.SPISOK: SPISOK)
    d = _snimok_celyj(tmp_path, {AGENT: MAIN[AGENT].replace('97', '60')})
    with pytest.raises(TE.EtazhiError) as e:
        TE.resolve_snapshot(str(d))
    assert e.value.detail.count('WEEK_STOP — в снимке 60, в main 97') == 1 and 'make_snapshot_sha.py' in e.value.detail and e.value.code == 'pipeline_error' and not e.value.retryable
    assert TE.resolve_snapshot(str(_snimok_celyj(tmp_path / 'ok', {AGENT: MAIN[AGENT]})))['name'] == '20260101-0000-test'


def test_resolve_snapshot_otstavanie_propuskaet(tmp_path, monkeypatch):
    monkeypatch.setattr(SP, 'chitat_main_git', lambda ref, repo=SP.REPO: chitat())
    monkeypatch.setattr(SP, 'zagruzit_spisok', lambda path=SP.SPISOK: SPISOK)
    d = _snimok_celyj(tmp_path, {AGENT: MAIN[AGENT].replace('97', '60')})
    monkeypatch.setenv('SNIMOK_OTSTAVANIE', 'TG 8103: проба на старом снимке')
    assert TE.resolve_snapshot(str(d))['dir'] == str(d.resolve())


def test_resolve_snapshot_zhivoj_ne_proveryaetsya(tmp_path, monkeypatch):
    monkeypatch.delenv('SNIMOK_OTSTAVANIE', raising=False)

    def ne_dolzhno(*a, **k):
        raise AssertionError('живой снимок сверяет сторож, а не задание сайта')
    monkeypatch.setattr(SP, 'proverit', ne_dolzhno)
    d = _snimok_celyj(tmp_path, {AGENT: MAIN[AGENT].replace('97', '60')})
    ptr = tmp_path / 'ZHIVOY'
    ptr.write_text(d.name + '\n', encoding='utf-8')
    assert TE.resolve_snapshot(None, str(ptr))['name'] == d.name


def test_resolve_snapshot_main_ne_chitaetsya(tmp_path, monkeypatch):
    monkeypatch.delenv('SNIMOK_OTSTAVANIE', raising=False)
    monkeypatch.setenv('SNIMOK_PRAVILA_REF', 'net-takoj-vetki')
    d = _snimok_celyj(tmp_path, {AGENT: MAIN[AGENT]})
    with pytest.raises(TE.EtazhiError) as e:
        TE.resolve_snapshot(str(d))
    assert 'не сверены с main' in e.value.detail and 'net-takoj-vetki' in e.value.detail


def test_storozh_zhivogo_snimka(tmp_path, monkeypatch):
    monkeypatch.setattr(SP, 'chitat_main_git', lambda ref, repo=SP.REPO: chitat())
    monkeypatch.setattr(SP, 'zagruzit_spisok', lambda path=SP.SPISOK: SPISOK)
    assert SS.pravila_vyshe_main(str(snimok(tmp_path, MAIN, 'novyj'))) == ''
    s = SS.pravila_vyshe_main(str(snimok(tmp_path, {**MAIN, AGENT: MAIN[AGENT].replace('97', '60')}, 'staryj')))
    assert 'WEEK_STOP — в снимке 60, в main 97' in s and 'make_snapshot_sha.py' in s
    assert SS.pravila_vyshe_main(str(tmp_path / 'net')).startswith('правила снимка и main не сверены')


def test_nastoyashchij_git(tmp_path):
    repo = tmp_path / 'repo'
    (repo / 'tools/floorplan').mkdir(parents=True)
    (repo / AGENT).write_text(MAIN[AGENT], encoding='utf-8')
    for c in (['init', '-q', '-b', 'main'], ['add', '.'], ['-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m', 'm']):
        subprocess.run(['git', '-C', str(repo), *c], check=True, capture_output=True)
    ch = SP.chitat_main_git('main', repo)
    assert ch(AGENT).decode() == MAIN[AGENT] and ch('net/takogo.json') is None
    with pytest.raises(SP.NeSvereno):
        SP.chitat_main_git('net-takoj-vetki', repo)('x')
    staryj = snimok(tmp_path, {AGENT: MAIN[AGENT].replace('97', '60')})
    assert SP.proverit(staryj, ch, SPISOK)['rashozhdeniya']


def test_spisok_repo_ne_ustarel():
    """Список в репо жив: образцы находят файлы, файлы-константы существуют, исключения с причинами; репо сверяется с самим собой."""
    spisok = SP.zagruzit_spisok()
    korni = SP.REPO
    assert all((korni / f).is_file() for f in spisok['konstanty_v'])
    for o in spisok['pravila_json']:   # упакованный путь срезов (tools/assets/_data/…) в репо лежит как data/…
        for pre, na in spisok.get('perenosy', []):
            if o.startswith(pre):
                o = na + o[len(pre):]
        assert any(korni.glob(o)), o
    r =SP.proverit(korni, lambda put: (korni / put).read_bytes() if (korni / put).is_file() else None, spisok, ploskij=False)
    assert r['ok'] and r['sveren'] > 50


# ---- Z101: исключения СНИМКА — правила, которых цепочка чтения листа не читает (isklyucheniya_snimka) ----
IMENA = 'tools/floorplan/etazhi/rules/imena.json'
POZY = 'tools/scout/rules/pozy.json'
TRIAL = 'tools/scout/rules/trial-room.json'
DEVDISK = 'tools/scout/rules/dev-disk.json'
SALAD = 'tools/scout/rules/salad-resources.json'
STARYE = {p: json.dumps({'v': 1}) for p in (IMENA, POZY, TRIAL, DEVDISK, SALAD)}
NOVYE = {p: json.dumps({'v': 2}) for p in STARYE}
CEPOCHKA = {   # корни = ключи `skripty` договора; нужные файлы правил цепочка называет сама (как neutral_names, run_manifest, plan_to_result в снимке)
    'run_sb100.agent.py': 'def main():\n    import neutral_names as NN\n',
    'reader_v2.py': 'X = 1\n',
    'plan_to_result.py': "TR = 'tools/scout/rules/trial-room.json'   # тот же файл правил\n",
    'neutral_names.py': "import run_manifest\nV3 = ('tools/floorplan/etazhi/rules/imena.json', 'rules/imena.json')\n",
    'tools/ops/run_manifest.py': "RULES_PATH = 'tools/scout/rules/dev-disk.json'\n",
}
PRICHINA = 'цепочка чтения листа этот файл не читает (тест)'
SPISOK_SN = {'pravila_json': ['tools/**/rules/*.json'], 'konstanty_v': [],
             'isklyucheniya': [], 'isklyucheniya_snimka': [{'obrazec': 'tools/scout/rules/*.json', 'prichina': PRICHINA},
                                                           {'obrazec': 'tools/floorplan/etazhi/rules/*.json', 'prichina': PRICHINA}]}


def _snimok_chteniya(tmp_path, pravila, cepochka=CEPOCHKA):
    return snimok(tmp_path, {**cepochka, **pravila})


def test_snimok_pravilo_ne_iz_cepochki_ne_rashozhdenie(tmp_path):
    d = _snimok_chteniya(tmp_path, {**STARYE})
    glavnoe = {**STARYE, POZY: NOVYE[POZY], SALAD: NOVYE[SALAD]}
    r = SP.proverit(d, chitat(glavnoe), SPISOK_SN, ploskij=False)
    assert r['ok'] and r['rashozhdeniya'] == []
    assert {p for p, _ in r["propushcheno"]} == {POZY, SALAD}
    assert all(pr == PRICHINA for _, pr in r['propushcheno'])


def test_snimok_pravilo_iz_cepochki_sveryaetsya_i_na_nastoyashchem_spiske(tmp_path):
    """Настоящий список из репо: imena / dev-disk / trial-room, которые код цепочки называет, остаются под сверкой; прочее (pozy, salad-resources) — пропуск."""
    d = _snimok_chteniya(tmp_path, {**STARYE})
    r = SP.proverit(d, chitat(NOVYE), SP.zagruzit_spisok(), ploskij=False)
    assert sorted(x.split(':')[0] for x in r['rashozhdeniya']) == sorted([IMENA, DEVDISK, TRIAL])
    assert {p for p, _ in r['propushcheno']} == {POZY, SALAD}


def test_snimok_chtenie_cherez_vtoroj_import_tozhe_sveryaetsya(tmp_path):
    cep = {**CEPOCHKA, 'neutral_names.py': CEPOCHKA['neutral_names.py'] + 'import pomoshnik\n', 'tools/scout/pomoshnik.py': "P = 'tools/scout/rules/pozy.json'\n"}
    d = _snimok_chteniya(tmp_path, {**STARYE}, cep)
    r = SP.proverit(d, chitat({**STARYE, POZY: NOVYE[POZY]}), SPISOK_SN, ploskij=False)
    assert [x.split(':')[0] for x in r['rashozhdeniya']] == [POZY]


def test_snimok_bez_kornej_cepochki_isklyuchenij_net(tmp_path):
    """Папка без скриптов договора (не снимок кода чтения) — сверка строгая, как была."""
    d = snimok(tmp_path, {**STARYE})
    r = SP.proverit(d, chitat({**STARYE, POZY: NOVYE[POZY]}), SPISOK_SN, ploskij=False)
    assert [x.split(':')[0] for x in r['rashozhdeniya']] == [POZY] and r['propushcheno'] == []


def test_kopiya_i_srez_ne_poluchayut_isklyuchenij_snimka(tmp_path):
    """Копия git / code.tar для Salad (osnova есть): правило читает код, который едет вместе с ней — исключения снимка не действуют, даже при корнях цепочки в папке."""
    d = _snimok_chteniya(tmp_path, {**STARYE})
    glavnoe = {**STARYE, POZY: NOVYE[POZY]}
    r = SP.proverit(d, chitat(glavnoe), SPISOK_SN, osnova=chitat(STARYE), ploskij=False)
    assert [x.split(':')[0] for x in r['rashozhdeniya']] == [POZY] and r['propushcheno'] == []


def test_isklyuchenie_snimka_bez_prichiny_otkaz(tmp_path):
    f = tmp_path / 'spisok.json'
    f.write_text(json.dumps({**SPISOK_SN, 'isklyucheniya_snimka': [{'obrazec': 'tools/scout/rules/*.json', 'prichina': ' '}]}), encoding='utf-8')
    with pytest.raises(SP.NeSvereno):
        SP.zagruzit_spisok(f)
    f.write_text(json.dumps({**SPISOK_SN, 'isklyucheniya_snimka': [{'prichina': 'есть'}]}), encoding='utf-8')
    with pytest.raises(SP.NeSvereno):
        SP.zagruzit_spisok(f)


def test_isklyucheniya_snimka_v_repo_zhivye():
    """Каждый образец исключения находит файлы в репо (список не протух), причина не пустая; корни цепочки — ключи договора, и это не пустой список."""
    spisok = SP.zagruzit_spisok()
    assert spisok['isklyucheniya_snimka']
    for x in spisok['isklyucheniya_snimka']:
        assert len(str(x["prichina"]).strip()) > 40 and any(SP.REPO.glob(x['obrazec'])), x['obrazec']
    assert {'run_sb100.agent.py', 'reader_v2.py', 'plan_to_result.py'} <= set(SP.korni_cepochki())



# ---- Z101 / приёмка a1: цепочка доходит и до модулей, загруженных по пути, запущенных подпроцессом, относительных и из пакета ----
def _bez_pozy(cepochka_dop: dict, tmp_path):
    """Снимок с цепочкой CEPOCHKA + добавки; в main правило POZY новее. → строки расхождений (пути правил)."""
    d = _snimok_chteniya(tmp_path, {**STARYE}, {**CEPOCHKA, **cepochka_dop})
    r = SP.proverit(d, chitat({**STARYE, POZY: NOVYE[POZY]}), SPISOK_SN, ploskij=False)
    return [x.split(':')[0] for x in r['rashozhdeniya']], {p for p, _ in r['propushcheno']}


NAZYVAET_POZY = "P = 'tools/scout/rules/pozy.json'\n"
OKNO_PO_PUTI = ("import importlib.util\nimport os\n\n\ndef _okno():\n"
                "    sp = importlib.util.spec_from_file_location('okno', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'okno_lodzhiya.py'))\n"
                "    m = importlib.util.module_from_spec(sp)\n    sp.loader.exec_module(m)\n    return m\n")


def test_modul_zagruzhennyj_po_puti_sveryaetsya(tmp_path):
    """Живой случай a1: neutral_names грузит okno_lodzhiya.py по пути (не import), тот читает правило окна — оно не уходит в исключения."""
    rash, propusk = _bez_pozy({'neutral_names.py': CEPOCHKA['neutral_names.py'] + OKNO_PO_PUTI, 'okno_lodzhiya.py': NAZYVAET_POZY}, tmp_path)
    assert rash == [POZY] and POZY not in propusk


def test_modul_zapushchennyj_podprocessom_sveryaetsya(tmp_path):
    rash, _ = _bez_pozy({'reader_v2.py': "import subprocess\nsubprocess.run(['python', 'dop_skript.py'])\n", 'dop_skript.py': NAZYVAET_POZY}, tmp_path)
    assert rash == [POZY]


def test_put_ishchetsya_ot_papki_nazyvayushchego_faila(tmp_path):
    rash, _ = _bez_pozy({'neutral_names.py': CEPOCHKA['neutral_names.py'] + "X = 'sosed.py'\n", 'tools/scout/sosed.py': NAZYVAET_POZY, 'tools/scout/vyzov.py': "Y = 'sosed.py'\n",
                         'tools/ops/run_manifest.py': CEPOCHKA['tools/ops/run_manifest.py'] + "import vyzov\n"}, tmp_path)
    assert rash == [POZY]          # vyzov.py (tools/scout) назван из цепочки, он называет sosed.py — от СВОЕЙ папки находит


def test_odinakovoe_imya_v_chuzhoj_papke_ne_chastj_cepochki(tmp_path):
    """`worker.py` назван в цепочке, но рядом с ней его нет — а воркер main лежит в tools/floorplan/: по одному имени по всему снимку не подтягиваем."""
    rash, propusk = _bez_pozy({'reader_v2.py': "W = 'worker.py'\n", 'tools/floorplan/worker.py': NAZYVAET_POZY}, tmp_path)
    assert rash == [] and POZY in propusk


def test_otnositelnyj_import_sveryaetsya(tmp_path):
    rash, _ = _bez_pozy({'neutral_names.py': CEPOCHKA['neutral_names.py'] + "import pk.a\n", 'tools/scout/pk/__init__.py': '', 'tools/scout/pk/a.py': 'from . import b\n',
                         'tools/scout/pk/b.py': NAZYVAET_POZY}, tmp_path)
    assert rash == [POZY]


def test_podmodul_paketa_cherez_from_import_sveryaetsya(tmp_path):
    rash, _ = _bez_pozy({'neutral_names.py': CEPOCHKA['neutral_names.py'] + "from pk import sub\n", 'tools/scout/pk/__init__.py': '', 'tools/scout/pk/sub.py': NAZYVAET_POZY}, tmp_path)
    assert rash == [POZY]


def test_put_ishchetsya_i_ot_kornya_snimka(tmp_path):
    """Файл в tools/floorplan называет модуль путём от корня снимка (как api_opus → tools/scout/env_keys.py)."""
    rash, _ = _bez_pozy({'neutral_names.py': CEPOCHKA['neutral_names.py'] + "import api_ish\n", 'tools/floorplan/api_ish.py': "SP = 'tools/scout/ek.py'\n",
                         'tools/scout/ek.py': NAZYVAET_POZY}, tmp_path)
    assert rash == [POZY]
