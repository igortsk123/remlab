"""Z85 · строка «на каком этапе выкладка» в сводке (tools/direktor/ad2/vykladka.py; директор 21.12 08:45): этап — из deploy-need.sh --status
и прогонов «CI gate»/«Deploy prod» по SHA main; ❗ — только по завершённому факту, «идёт» — ⏳, нет ответа — «?», старое — «нет данных с …»."""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import OKNA, aktivnaya, at, kvit  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, AD2_VYKLADKA — не живой файл)
import dostavka as dv  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402
import vykladka as vk  # noqa: E402

M = 'a1b2c3d4e5' + '0' * 30
NOW = datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc)
POZADI = f'прод ПОЗАДИ main {M[:12]}: изменён код: tools/x.py'


def run(imya, status='completed', concl='success', nachalo=10, konec=8, sha=M):
    return dict(name=imya, head_sha=sha, status=status, conclusion=concl if status == 'completed' else None,
                created_at=(NOW - timedelta(minutes=nachalo)).isoformat(), run_started_at=(NOW - timedelta(minutes=nachalo)).isoformat(),
                updated_at=(NOW - timedelta(minutes=konec)).isoformat())


def e(rc, tekst, runs, main=M):
    return vk.etap(rc, tekst, main, runs, NOW)


def test_na_sajte_i_tolko_doki():
    assert e(0, f'прод не позади main: на {M[:12]}', [run('Deploy prod', konec=30)]) == ('ok', f'на сайте main {M[:9]} с 08:30')
    z, t = e(0, f'прод не позади main: на fff, до main {M[:12]} — только документы/память', [])
    assert z == 'ok' and 'только доки' in t


def test_idyot_nikogda_ne_krasnoe():
    assert e(1, POZADI, [])[0] == 'idyot'                                                                  # CI ещё не виден (только что пуш)
    assert e(1, POZADI, [run('CI gate', status='in_progress', nachalo=6)]) == ('idyot', f'CI идёт 6 мин · main {M[:9]}')
    assert e(1, POZADI, [run('CI gate', konec=3)])[0] == 'idyot'                                           # зелёный, Deploy ещё не стартовал
    assert e(1, POZADI, [run('CI gate', konec=5), run('Deploy prod', status='in_progress', nachalo=2)]) == ('idyot', f'Deploy идёт 2 мин · main {M[:9]}')
    assert e(1, POZADI, [run('CI gate', konec=9), run('Deploy prod', konec=4)])[0] == 'idyot'             # Deploy только что кончился


def test_krasnoe_tolko_po_zavershennomu():
    assert e(1, POZADI, [run('CI gate', concl='failure')]) == ('krasn', f'CI красный на {M[:9]} — выкладка стоит')
    assert e(1, POZADI, [run('CI gate', konec=40)]) == ('idyot', f'CI зелёный, прод позади main {M[:9]} — ждёт кнопки владельца')   # Z104: автодеплой выключен (ADR-0571) — не тревога
    vk.AVTODEPLOJ_VYKLYUCHEN, prezhnee = False, vk.AVTODEPLOJ_VYKLYUCHEN
    try:
        assert e(1, POZADI, [run('CI gate', konec=40)]) == ('krasn', f'CI зелёный 40 мин назад, а Deploy не начат · main {M[:9]}')   # включат обратно — прежняя тревога
    finally:
        vk.AVTODEPLOJ_VYKLYUCHEN = prezhnee
    assert e(1, POZADI, [run('CI gate', konec=20), run('Deploy prod', concl='failure', konec=12)]) == ('krasn', f'Deploy упал на {M[:9]}')
    z, t = e(1, POZADI, [run('CI gate', konec=50), run('Deploy prod', konec=30)])
    assert z == 'krasn' and 'прод позади' in t and 'изменён код' in t
    # прогон ДРУГОГО SHA не считается: красный старый CI не делает этап красным
    assert e(1, POZADI, [run('CI gate', concl='failure', sha='f' * 40), run('CI gate', status='queued', nachalo=1)])[0] == 'idyot'


def test_net_otveta_ne_krasnoe():
    assert e(None, '', None)[0] == 'neizv'
    assert e(2, 'нет origin/main', [])[0] == 'neizv'
    assert e(1, f'прод ПОЗАДИ main {M[:12]}: версия сайта не читается', [])[0] == 'neizv'
    assert e(1, POZADI, None)[0] == 'neizv'                                                                # GitHub не ответил
    assert e(1, POZADI, [run('CI gate', concl='cancelled')])[0] == 'neizv'
    assert e(1, POZADI, [run('CI gate', konec=50), run('Deploy prod', concl='cancelled')])[0] == 'neizv'
    z, t = e(1, f'прод ВПЕРЕДИ main: на fff, а main {M[:12]} — его предок (main откатили?)', [])
    assert z == 'neizv' and 'ВПЕРЕДИ' in t


def test_stroka_svodki(tmp_path, monkeypatch):
    f = tmp_path / 'vykladka.json'
    monkeypatch.setenv('AD2_VYKLADKA', str(f))
    monkeypatch.setenv('AD2_REZHIMY', str(tmp_path / 'rezhimy.json'))
    assert vk.stroka_svodki(NOW) is None                                                                   # шаг ещё не писал — строки нет
    for znak, nachalo in (('krasn', '❗ Выкладка: '), ('idyot', '🚀 Выкладка: ⏳ '), ('neizv', '🚀 Выкладка: ? '), ('ok', '🚀 Выкладка: на')):
        f.write_text(json.dumps(dict(vremya=(NOW - timedelta(minutes=20)).isoformat(), znak=znak, tekst='на сайте')), encoding='utf-8')
        assert vk.stroka_svodki(NOW).startswith(nachalo)
    f.write_text(json.dumps(dict(vremya=(NOW - timedelta(hours=4)).isoformat(), znak='krasn', tekst='CI красный')), encoding='utf-8')
    assert vk.stroka_svodki(NOW) == '🚀 Выкладка: ? нет данных с 21.12 05:00'                             # старое не выдаём за текущее, без ❗
    (tmp_path / 'rezhimy.json').write_text('{"p6": "off"}', encoding='utf-8')
    assert vk.stroka_svodki(NOW) is None


def test_obhod_bez_seti_nichego_ne_pishet(tmp_path, monkeypatch):
    monkeypatch.setenv('AD2_VYKLADKA', str(tmp_path / 'v.json'))
    assert vk.obhod(str(tmp_path)) == dict(propusk=True) and not (tmp_path / 'v.json').exists()


def test_obhod_zamer_iz_skripta_i_api(tmp_path, monkeypatch):
    """Замер целиком: подставной deploy-need.sh (код 1, «позади») + runs.json (CI_STATUS_FIXTURE) → файл → строка сводки."""
    repo = tmp_path / 'repo'
    (repo / 'tools' / 'ops').mkdir(parents=True)
    sh = repo / 'tools' / 'ops' / 'deploy-need.sh'
    sh.write_text(f'#!/bin/sh\necho "{POZADI}"\nexit 1\n', encoding='utf-8')
    sh.chmod(0o755)
    g = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')
    for cmd in (['git', 'init', '-q'], ['git', 'commit', '-q', '--allow-empty', '-m', 'x'], ['git', 'update-ref', 'refs/remotes/origin/main', 'HEAD']):
        subprocess.run(cmd, cwd=repo, check=True, env=g)
    main = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=repo, capture_output=True, text=True).stdout.strip()
    fx = tmp_path / 'fx'
    fx.mkdir()
    (fx / 'runs.json').write_text(json.dumps(dict(workflow_runs=[run('CI gate', concl='failure', sha=main)])), encoding='utf-8')
    monkeypatch.setenv('CI_STATUS_FIXTURE', str(fx))
    monkeypatch.setenv('AD2_BEZ_SETI', '0')
    monkeypatch.setenv('AD2_VYKLADKA', str(tmp_path / 'v.json'))
    monkeypatch.setenv('AD2_REZHIMY', str(tmp_path / 'rezhimy.json'))
    z = vk.obhod(str(repo), now=NOW)
    assert z['znak'] == 'krasn' and z['main'] == main and z['rc'] == 1
    assert vk.stroka_svodki(NOW) == f'❗ Выкладка: CI красный на {main[:9]} — выкладка стоит'


def test_v_korotkoj_svodke_i_v_plane(tmp_path, monkeypatch):
    """Строка встаёт в короткую сводку (перед ❓, предел MAKS_STROK не растёт) и в полную (/plan) — под строкой рабочих. Z104: в короткую — пока идёт или красная."""
    akt, dom = aktivnaya(tmp_path)
    f = tmp_path / 'vykladka.json'
    monkeypatch.setenv('AD2_VYKLADKA', str(f))
    monkeypatch.setenv('AD2_REZHIMY', str(tmp_path / 'rezhimy.json'))
    f.write_text(json.dumps(dict(vremya=at('09:00').isoformat(), znak='idyot', tekst=f'CI идёт 6 мин · main {M[:9]}')), encoding='utf-8')
    r = dv.vydat(akt, 'dir-A', at('09:02'), tmp_path / 'vyp', okna=OKNA, koren=dom, voprosy=['❓ 118 · Z1 · выкладывать? — советую да'])        # старая запись с номером задачи
    korot = open(r['fayl'], encoding='utf-8').read().splitlines()
    poln = open(r['fayl_plan'], encoding='utf-8').read().splitlines()
    assert len(korot) <= sv.MAKS_STROK_SHABLON and '❓ 118 · выкладывать? — советую да' in korot and any(x.startswith('🚀 Выкладка') for x in korot)
    assert korot.index('⛔️ Что мешает работе') < next(n for n, x in enumerate(korot) if x.startswith('🚀 Выкладка')) < korot.index('❓ 118 · выкладывать? — советую да')
    assert any(x.startswith('🚀 Выкладка: ⏳ CI идёт 6 мин') for x in korot)
    assert any(x.startswith('🚀 Выкладка: ⏳ CI идёт 6 мин') for x in poln)


def test_vykladka_v_pokoe_ne_vladelcu_krasnaya_vladelcu(tmp_path, monkeypatch):
    """Z104 (директор: ❓17): «🚀 Выкладка» владельцу — только пока идёт или красная; «на сайте main …» и «?» — директору (JSON, stderr), не в сводку."""
    akt, dom = aktivnaya(tmp_path)
    f = tmp_path / 'vykladka.json'
    monkeypatch.setenv('AD2_VYKLADKA', str(f))
    monkeypatch.setenv('AD2_REZHIMY', str(tmp_path / 'rezhimy.json'))
    f.write_text(json.dumps(dict(vremya=at('09:00').isoformat(), znak='ok', tekst=f'на сайте main {M[:9]}')), encoding='utf-8')
    r = dv.vydat(akt, 'dir-A', at('09:02'), tmp_path / 'vyp', okna=OKNA, koren=dom)
    assert 'Выкладка' not in open(r['fayl'], encoding='utf-8').read() and any('🚀 Выкладка: на сайте main' in x for x in r['direktoru'])
    kvit(akt, r['vypusk'], '9005')
    f.write_text(json.dumps(dict(vremya=at('09:15').isoformat(), znak='krasn', tekst=f'CI красный на {M[:9]} — выкладка стоит')), encoding='utf-8')
    r = dv.vydat(akt, 'dir-A', at('09:17'), tmp_path / 'vyp2', okna=OKNA, koren=dom)
    assert '❗ Выкладка: CI красный' in open(r['fayl'], encoding='utf-8').read() and not any('Выкладка' in x for x in r['direktoru'])
