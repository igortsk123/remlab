"""Уборка записей групп Salad (`tools/ops/salad_cleanup.py`, владелец TG 5262/5264). Без сети и денег: список групп и реестр держателей подставные, репозиторий — временный git.
  python -m pytest tools/ops/tests/test_salad_cleanup.py -q
Что держим: не stopped · имя ЦЕЛИКОМ в коде · держатель (жив / чужая машина) · обновлена < 24 ч · нет времени. Остальное — удалить ЗАПИСЬ группы; образов скрипт не трогает (к реестру не обращается)."""
import json
import os
import re
import subprocess
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import salad_cleanup as SC  # noqa: E402

NOW = time.time()
IMG_H = 'ghcr.io/igortsk123/mesh-hunyuan@sha256:' + 'a' * 64
IMG_P = 'ghcr.io/igortsk123/mesh-pixal3d-trial@sha256:' + 'b' * 64


def iso(hours_ago):
    return time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime(NOW - hours_ago * 3600))


def grp(name, status='stopped', hours=100.0, image=IMG_P, finish=None):
    return {'name': name, 'update_time': iso(hours), 'container': {'image': image},
            'current_state': {'status': status, 'start_time': iso(hours), 'finish_time': iso(finish if finish is not None else hours),
                              'instance_status_counts': {'running_count': 1 if status == 'running' else 0}}}


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / 'repo'
    (r / 'tools').mkdir(parents=True)
    (r / 'docs').mkdir()
    (r / 'tools' / 'drv.py').write_text("POOL = 'render-4090m5'\nPREFIX = 'trial-recount-'\nT = 'trial-q-2'\n", encoding='utf-8')
    (r / 'docs' / 'zametka.md').write_text('trial-only-in-docs упоминается лишь в заметках\n', encoding='utf-8')
    subprocess.run(['git', '-C', str(r), 'init', '-q'], check=True)
    subprocess.run(['git', '-C', str(r), 'add', '-A'], check=True)
    return str(r)


def by_name(rows):
    return {r['name']: r for r in rows}


def test_chto_derzhim_i_chto_udalyaem(repo, tmp_path):
    items = [grp('render-4090m5'),                                    # имя в коде → оставить
             grp('trial-q'),                                          # в коде только `trial-q-2` → это другое имя: удалить
             grp('trial-only-in-docs'),                               # в docs — не код → удалить
             grp('trial-recount-aaa'),                                # префикс в коде ≠ имя → удалить
             grp('trial-run', status='running'),                      # живая → оставить
             grp('trial-dep', status='failed'),                       # любое не stopped → оставить
             grp('trial-fresh', hours=3.0),                           # обновлена 3 ч назад → оставить
             grp('trial-old', hours=300.0),                           # давно, без причин → удалить
             grp('trial-stop-now', hours=500.0, finish=2.0),          # создана давно, но остановлена 2 ч назад → оставить
             {'name': 'trial-nots', 'container': {'image': IMG_P}, 'current_state': {'status': 'stopped'}}]   # нет времён → не рискуем
    rows = by_name(SC.classify(items, repo, str(tmp_path / 'пусто'), 24.0, NOW))
    assert {n for n, r in rows.items() if r['keep']} == {'render-4090m5', 'trial-run', 'trial-dep', 'trial-fresh', 'trial-stop-now', 'trial-nots'}, {n: r['why'] for n, r in rows.items()}
    assert {n for n, r in rows.items() if not r['keep']} == {'trial-q', 'trial-only-in-docs', 'trial-recount-aaa', 'trial-old'}


def test_hunyuan_v_imeni_ostavlyaem_vsegda(repo, tmp_path):
    items = [grp('trial-hunyuan21-x', hours=900.0), grp('Mesh-HUNYUAN-2', hours=900.0), grp('trial-old', hours=900.0)]
    rows = by_name(SC.classify(items, repo, str(tmp_path / 'пусто'), 24.0, NOW))
    assert rows['trial-hunyuan21-x']['keep'] and rows['Mesh-HUNYUAN-2']['keep'] and 'hunyuan' in rows['trial-hunyuan21-x']['why']
    assert not rows['trial-old']['keep']


def test_derzhatel_zhivoj_i_chuzhoj_derzhat_mertvyj_net(repo, tmp_path):
    items = [grp('g-alive'), grp('g-dead'), grp('g-foreign'), grp('g-none')]
    me = SC.HR.holder_state
    recs = {'g-alive': {'host': 'h', 'pid': 1, 'pid_start': 'x'}, 'g-dead': {'host': 'h', 'pid': 2}, 'g-foreign': {'host': 'другая'}}
    orig = SC.HR.holder_state
    SC.HR.holder_state = lambda rec, host=None, alive_fn=None: {'g-alive': 'alive', 'g-dead': 'dead', 'g-foreign': 'foreign'}[next(k for k, v in recs.items() if v is rec)]
    try:
        rows = by_name(SC.classify(items, repo, None, 24.0, NOW, holders=recs))
    finally:
        SC.HR.holder_state = orig
    assert me is orig
    assert rows['g-alive']['keep'] and rows['g-foreign']['keep'] and not rows['g-dead']['keep'] and not rows['g-none']['keep']


def test_otchyot_schitaet_raznye_obrazy_u_ostavlyaemyh(repo, tmp_path):
    items = [grp('render-4090m5', image=IMG_H), grp('trial-fresh', hours=1.0, image=IMG_P), grp('trial-fresh2', hours=2.0, image=IMG_P),
             grp('trial-old1', image='ghcr.io/x/y@sha256:' + 'c' * 64), grp('trial-old2', image='ghcr.io/x/z@sha256:' + 'd' * 64)]
    rows = SC.classify(items, repo, str(tmp_path / 'пусто'), 24.0, NOW)
    t = SC.report(rows, str(tmp_path / 'таблица.tsv'))
    assert 'ОСТАВИТЬ 3 · УДАЛИТЬ 2' in t and 'у оставляемых групп разных образов 2 (всего в проекте 4' in t, t
    assert 'удаляются только записи групп' in t
    tsv = (tmp_path / 'таблица.tsv').read_text(encoding='utf-8')
    assert tsv.count('\nудалить\t') == 2 and tsv.count('\nоставить\t') == 3


def test_apply_trebuet_sovpadeniya_scheta(repo, tmp_path, monkeypatch, capsys):
    lst = tmp_path / 'g.json'
    lst.write_text(json.dumps({'items': [grp('trial-old1', hours=300.0), grp('trial-old2', hours=300.0)]}), encoding='utf-8')
    assert SC.main(['--groups-file', str(lst), '--repo', repo, '--holders', str(tmp_path / 'пусто')]) == 0       # разбор: код 0, ничего не удалено
    assert 'УДАЛИТЬ 2' in capsys.readouterr().out
    assert SC.main(['--groups-file', str(lst), '--repo', repo, '--apply', '--expect-delete', '2']) == 2            # с файлом (без сети) — отказ
    monkeypatch.setattr(SC, 'api_key', lambda: 'KEY')
    monkeypatch.setattr(SC, '_req', lambda key, path='', method='GET', timeout=60: (200, {'items': [grp('trial-old1', hours=300.0), grp('trial-old2', hours=300.0)]}))
    assert SC.main(['--repo', repo, '--holders', str(tmp_path / 'пусто'), '--apply', '--expect-delete', '1']) == 1  # счёт не совпал — ничего не удаляем
    out = capsys.readouterr().out
    assert 'ОТКАЗ' in out and 'KEY' not in out


def test_apply_udalyaet_tolko_zapisi_stopped_i_ne_pechataet_klyuch(repo, tmp_path, monkeypatch, capsys):
    calls = []
    state = {'trial-old1': grp('trial-old1', hours=300.0), 'trial-old2': grp('trial-old2', hours=300.0)}
    state['trial-old2']['current_state']['status'] = 'running'          # к моменту удаления ожила — пропуск, DELETE не шлём

    def fake(key, path='', method='GET', timeout=60):
        calls.append((method, path))
        if path == '':
            return 200, {'items': [grp('trial-old1', hours=300.0), grp('trial-old2', hours=300.0)]}
        g = state.get(path.strip('/'))
        return (200, g) if method == 'GET' else (202, {})
    monkeypatch.setattr(SC, 'api_key', lambda: 'СЕКРЕТНЫЙ-КЛЮЧ')
    monkeypatch.setattr(SC, '_req', fake)
    code = SC.main(['--repo', repo, '--holders', str(tmp_path / 'пусто'), '--apply', '--expect-delete', '2', '--sleep', '0', '--log', str(tmp_path / 'журнал.txt')])
    out = capsys.readouterr().out
    assert code == 0 and 'удалено 1, пропущено 1, ошибок 0 из 2' in out, out
    assert ('DELETE', '/trial-old1') in calls and ('DELETE', '/trial-old2') not in calls
    assert 'СЕКРЕТНЫЙ-КЛЮЧ' not in out and 'СЕКРЕТНЫЙ-КЛЮЧ' not in (tmp_path / 'журнал.txt').read_text(encoding='utf-8')
    assert not [c for c in calls if 'ghcr' in c[1] or 'registry' in c[1]], 'реестр образов не трогаем'


def test_stop_posle_10_oshibok_podryad(repo, tmp_path, monkeypatch):
    drop = [{'name': f'g{i}'} for i in range(15)]
    monkeypatch.setattr(SC, '_req', lambda key, path='', method='GET', timeout=60: (500, {}))
    done, skipped, errs = SC.apply_delete('k', drop, 0, None)
    assert (done, errs) == (0, 10)


def test_imena_iz_origin_main_i_vetok_a_ne_rabochego_dereva(tmp_path):
    r = str(tmp_path / "repo2")
    os.makedirs(os.path.join(r, "tools"))
    g = lambda *a: subprocess.run(["git", "-C", r, "-c", "user.email=t@t", "-c", "user.name=t", *a], check=True, capture_output=True)
    subprocess.run(["git", "init", "-q", "-b", "main", r], check=True)
    open(os.path.join(r, "tools", "a.py"), "w").write("POOL = \"pool-in-main\"\n")
    g("add", "-A"); g("commit", "-qm", "base"); g("update-ref", "refs/remotes/origin/main", "HEAD")
    g("checkout", "-qb", "feat"); open(os.path.join(r, "tools", "b.py"), "w").write("X = \"pool-in-branch\"\nY = \"pool-in-branch-2\"\n")
    g("add", "-A"); g("commit", "-qm", "feat")
    g("checkout", "-q", "main"); g("checkout", "-qb", "work"); os.unlink(os.path.join(r, "tools", "a.py")); open(os.path.join(r, "tools", "c.py"), "w").write("Z = \"pool-only-worktree\"\n")
    g("add", "-A"); g("commit", "-qm", "work")
    got = SC.names_in_code(["pool-in-main", "pool-in-branch", "pool-in-branch-2", "pool-only-worktree", "pool-nowhere"], r)
    assert got == {"pool-in-main", "pool-in-branch", "pool-in-branch-2", "pool-only-worktree"}, got
    assert SC.names_in_code(["pool-in-branch"], r, refs=False) == set()


def _obraz(d8, repo='mesh-pixal3d-trial'):
    return f'ghcr.io/igortsk123/{repo}@sha256:{d8}' + '0' * 56


def test_obrazy_zhivyh_konvejerov_ne_udalyaem(repo, tmp_path):
    z = SC.chitat_zashchitu()
    zhivye = [grp(f'trial-pixal3d-tex-{d}', hours=900.0, image=_obraz(d)) for d in ('3d554a2a', '46478ae2', '63e09c65', '18f58234', 'bb42eb56')]
    zhivye += [grp('trial-vbmv-1', hours=900.0, image=_obraz('12345678', 'x')), grp('g1', hours=900.0, image=_obraz('12345678', 'mesh-comfy-trial')),
               grp('g2', hours=900.0, image='ghcr.io/igortsk123/mesh-pixal3d-trial:pixal3d-bw'), grp('render-4090m9', hours=900.0, image=_obraz('e3ecc53b', 'render-blender'))]
    chuzhie = [grp('trial-recount-1', hours=900.0, image=_obraz('54515998', 'mesh-try-recount')), grp('trial-pixal3d-tex-old', hours=900.0, image=_obraz('d5296109'))]
    rows = by_name(SC.classify(zhivye + chuzhie, repo, str(tmp_path / 'пусто'), 24.0, NOW, zashchita=z))
    assert all(rows[g['name']]['keep'] for g in zhivye), {n: r['why'] for n, r in rows.items()}
    assert not any(rows[g['name']]['keep'] for g in chuzhie)
    assert 'к2' in rows['trial-pixal3d-tex-46478ae2']['why']


def test_apply_perecheryvaet_obraz_po_svezhemu_chteniyu(monkeypatch, capsys):
    """В разборе группа «чужая», а к удалению на ней уже образ к2 — DELETE не шлём."""
    calls = []

    def fake(key, path='', method='GET', timeout=60):
        calls.append(method)
        return 200, grp('trial-x', image=_obraz('46478ae2'))
    monkeypatch.setattr(SC, '_req', fake)
    assert SC.apply_delete('k', [{'name': 'trial-x'}], 0, None) == (0, 1, 0)
    assert calls == ['GET'] and 'защита' in capsys.readouterr().out


def test_bez_spiska_obrazov_nichego_ne_udalyaem(repo, tmp_path, monkeypatch, capsys):
    lst = tmp_path / 'g.json'
    lst.write_text(json.dumps({'items': [grp('trial-old1', hours=300.0)]}), encoding='utf-8')
    bitый = tmp_path / 'z.json'
    bitый.write_text('{}', encoding='utf-8')
    orig = SC.chitat_zashchitu
    monkeypatch.setattr(SC, 'chitat_zashchitu', lambda put=None: orig(str(bitый)))
    assert SC.main(['--groups-file', str(lst), '--repo', repo]) == 2 and 'ничего не удаляю' in capsys.readouterr().out


def test_obrazy_iz_koda_konvejera_est_v_spiske():
    """Каждый образ, который запускает код конвейера (shag_gen.py и др.), защищён — чтением того же кода, без второй записи в списке."""
    z = SC.chitat_zashchitu()
    d = os.path.join(HERE, '..', '..', 'scout', 'konveyer')
    obrazy = []
    for f in sorted(os.listdir(d)):
        if f.endswith(('.py', '.json')):
            with open(os.path.join(d, f), encoding='utf-8') as fh:
                obrazy += [(f, m) for m in re.findall(r'ghcr\.io/[a-z0-9/_-]+@sha256:[0-9a-f]{64}', fh.read())]
    assert obrazy, 'в коде конвейера не нашлось ни одного образа — проверка пуста'
    bez = [(f, i) for f, i in obrazy if not SC.prichina_zashchity('trial-x', i, z)]
    assert not bez, bez


def test_novyj_obraz_v_kode_zashchishchen_bez_zapisi_v_spiske(tmp_path):
    """Конвейер завёл образ только в коде (как к6 0f5b0467 22.12) — чистка его уже не удалит; список json не нужен для него."""
    papka = tmp_path / 'konveyer'
    papka.mkdir()
    (papka / 'shag_gen.py').write_text("K9_IMAGE = '" + _obraz('c0ffee99') + "'\n", encoding='utf-8')
    z = SC.chitat_zashchitu(papka=str(papka))
    assert 'c0ffee99' not in json.load(open(SC.ZASHCHITA, encoding='utf-8'))['digest8']
    assert 'shag_gen.py' in SC.prichina_zashchity('trial-x', _obraz('c0ffee99'), z)
    assert 'Hunyuan' in SC.prichina_zashchity('trial-x', _obraz('bb42eb56'), z)          # записи списка вне кода — по-прежнему
    rows = by_name(SC.classify([grp('trial-k9-1', hours=900.0, image=_obraz('c0ffee99'))], 'нет', str(tmp_path / 'пусто'), 24.0, NOW,
                               in_code=set(), holders={}, zashchita=z))
    assert rows['trial-k9-1']['keep']


def test_kod_konvejera_bez_obrazov_nichego_ne_udalyaem(tmp_path):
    """Чтение кода конвейера ничего не нашло (переименовали папку, сломали шаблон) — отказ, а не «защищать нечего»."""
    papka = tmp_path / 'konveyer'
    papka.mkdir()
    (papka / 'shag_gen.py').write_text("IMAGE = 'ghcr.io/x/y:tag'\n", encoding='utf-8')
    with pytest.raises(ValueError):
        SC.chitat_zashchitu(papka=str(papka))
