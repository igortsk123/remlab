"""Z4368 · выдача очереди (vzyat, vzyat_z — рабочий и пул) спрашивает у pakardev флаг «новые копии запрещены» (уборщик Z4339 / kopii_ochered Z4340).
Запрет → задача выдаётся с пометкой в тексте и в событии (bez_kopii); недоступен/таймаут → выдача идёт (fail-open) + «❗ запрет копий не проверен» не чаще раза в 30 мин.
Настоящая очередь (SQLite во временной папке); ssh — подмена (функция или скрипт `ssh` в PATH), живой pakardev не трогается.
  python -m pytest tools/ops/tests/test_kopii_vydacha.py -q
"""
import os
import subprocess
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import kopii_ochered as KO  # noqa: E402
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

BRIEF = 'сделать X · файлы: a.py'
T0 = 1_800_000_000


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'o.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.delenv('OCHERED_KOPII_OFF', raising=False)      # conftest выключает проверку для прочих тестов — здесь она нужна
    monkeypatch.setattr(Q, 'vedushchie_okna', lambda: set())
    Q._kopii_kesh.clear()
    return tmp_path


def ochered(*zz):
    c = Q.otkryt()
    for z in zz:
        Q.dobavit(c, z, 3, tekst=BRIEF, teper=T0 - 100)
    return c


def podmena(monkeypatch, *otvety):
    """KO.zapret_udalenno → ответы по очереди (последний повторяется); → список вызовов."""
    vyzovy = []

    def f(*a, **k):
        vyzovy.append(1)
        return otvety[min(len(vyzovy), len(otvety)) - 1]
    monkeypatch.setattr(KO, 'zapret_udalenno', f)
    return vyzovy


def sobytiya(c, dejstvie):
    return [dict(r) for r in c.execute('SELECT * FROM sobytiya WHERE dejstvie=?', (dejstvie,)).fetchall()]


def test_zapret_est_pometka_v_tekste_i_sobytie_tekst_v_baze_ne_menyaetsya(monkeypatch):
    c = ochered('Z900')
    podmena(monkeypatch, (True, ''))
    r = Q.vzyat(c, 'p9', napr=3, teper=T0, kopii=True)
    assert r['z'] == 'Z900' and r['bez_novoj_kopii'] is True
    assert r['tekst'].startswith(KO.ZAPRET_POMETKA + ' · ') and r['tekst'].endswith(BRIEF)
    assert 'работать в своей существующей' in r['tekst'] and '< 20 ГБ' in r['tekst']
    ev = sobytiya(c, Q.BEZ_KOPII)
    assert len(ev) == 1 and ev[0]['z'] == 'Z900' and ev[0]['kto'] == 'p9' and 'без новой копии' in ev[0]['tekst']
    assert [x['tekst'] for x in Q.spisok(c) if x['z'] == 'Z900'] == [BRIEF]      # в БД бриф прежний


def test_zapreta_net_bez_pometki_i_bez_sobytiya(monkeypatch):
    c = ochered('Z900')
    podmena(monkeypatch, (False, ''))
    r = Q.vzyat(c, 'p9', napr=3, teper=T0, kopii=True)
    assert r['tekst'] == BRIEF and not r.get('bez_novoj_kopii') and not r.get('kopii_stroka')
    assert not sobytiya(c, Q.BEZ_KOPII) and not sobytiya(c, Q.KOPII_NE_PROVEREN)


def test_vzyat_z_pul_tozhe_s_pometkoj(monkeypatch):
    c = ochered('Z900', 'Z901')
    podmena(monkeypatch, (True, ''))
    r = Q.vzyat_z(c, 'p9', 'Z901', teper=T0, metka=Q.METKA_VYDACHA, kopii=True)
    assert r['z'] == 'Z901' and r['tekst'].startswith(KO.ZAPRET_POMETKA)
    assert [e['z'] for e in sobytiya(c, Q.BEZ_KOPII)] == ['Z901']


def test_bez_flaga_kopii_ssh_ne_zovetsya_starye_vyzovy_ne_menyayutsya(monkeypatch):
    c = ochered('Z900')
    vyz = podmena(monkeypatch, (True, ''))
    r = Q.vzyat(c, 'p9', napr=3, teper=T0)
    assert r['tekst'] == BRIEF and not vyz and not sobytiya(c, Q.BEZ_KOPII)


def test_ne_otvetil_vydacha_idet_i_stroka_v_hod_ne_chashche_raza_v_30_min(monkeypatch):
    c = ochered('Z900', 'Z901', 'Z902', 'Z903')
    podmena(monkeypatch, (None, 'pakardev не ответил за 5 с'))
    r1 = Q.vzyat(c, 'p1', napr=3, teper=T0, kopii=True)
    assert r1['z'] == 'Z900' and r1['tekst'] == BRIEF and not r1.get('bez_novoj_kopii')      # fail-open: выдали как обычно
    assert r1['kopii_stroka'] == '❗ запрет копий не проверен: pakardev не ответил за 5 с'
    r2 = Q.vzyat(c, 'p2', napr=3, teper=T0 + 10 * 60, kopii=True)
    assert r2['z'] == 'Z901' and not r2.get('kopii_stroka')      # 10 мин — строка уже была
    r3 = Q.vzyat(c, 'p3', napr=3, teper=T0 + 29 * 60, kopii=True)
    assert r3['z'] == 'Z902' and not r3.get('kopii_stroka')
    r4 = Q.vzyat(c, 'p4', napr=3, teper=T0 + 31 * 60, kopii=True)
    assert r4['z'] == 'Z903' and r4['kopii_stroka'].startswith('❗ запрет копий не проверен')      # больше 30 мин — снова
    assert len(sobytiya(c, Q.KOPII_NE_PROVEREN)) == 2


def test_otvet_pakardev_keshiruetsya_na_krug(monkeypatch):
    c = ochered('Z900', 'Z901', 'Z902')
    vyz = podmena(monkeypatch, (True, ''))
    for i, kto in enumerate(('p1', 'p2', 'p3')):
        assert Q.vzyat(c, kto, napr=3, teper=T0 + i * 10, kopii=True)['tekst'].startswith(KO.ZAPRET_POMETKA)
    assert len(vyz) == 1      # три выдачи за 20 с — один ssh
    c2 = ochered('Z910')
    Q.vzyat(c2, 'p4', napr=3, teper=T0 + Q.KOPII_KESH_S + 1, kopii=True)
    assert len(vyz) == 2      # кеш протух — спросили снова


def test_vyklyuchatel_ne_sprashivaet_pakardev(monkeypatch):
    c = ochered('Z900')
    vyz = podmena(monkeypatch, (True, ''))
    monkeypatch.setenv('OCHERED_KOPII_OFF', '1')
    r = Q.vzyat(c, 'p9', napr=3, teper=T0, kopii=True)
    assert r['tekst'] == BRIEF and not vyz and not sobytiya(c, Q.BEZ_KOPII)


def test_isklyuchenie_v_proverke_ne_valit_vydachu(monkeypatch):
    c = ochered('Z900')

    def plokho(*a, **k):
        raise RuntimeError('сломалось')
    monkeypatch.setattr(KO, 'zapret_udalenno', plokho)
    r = Q.vzyat(c, 'p9', napr=3, teper=T0, kopii=True)
    assert r['z'] == 'Z900' and r['tekst'] == BRIEF and 'RuntimeError' in r['kopii_stroka']


def test_zapret_udalenno_razbor_otvetov():
    def runner(rc=0, out='', exc=None):
        def f(cmd, **kw):
            assert kw['timeout'] == 5 and 'BatchMode=yes' in cmd and any(x.startswith('ConnectTimeout=') for x in cmd)
            if exc:
                raise exc
            return subprocess.CompletedProcess(cmd, rc, out, '')
        return f
    assert KO.zapret_udalenno(runner(out='{"zapret": true, "sozdano": 2}')) == (True, '')
    assert KO.zapret_udalenno(runner(out='{"zapret": false}')) == (False, '')
    assert KO.zapret_udalenno(runner(out='{}')) == (False, '')      # файла ещё нет — запрета нет
    assert KO.zapret_udalenno(runner(rc=255))[0] is None
    assert KO.zapret_udalenno(runner(out='не json'))[0] is None
    assert KO.zapret_udalenno(runner(exc=subprocess.TimeoutExpired('ssh', 5)))[1] == 'pakardev не ответил за 5 с'
    assert KO.zapret_udalenno(runner(exc=FileNotFoundError('ssh')))[0] is None


def _ssh_v_path(tmp_path, monkeypatch, telo):
    b = tmp_path / 'bin'
    b.mkdir(exist_ok=True)
    s = b / 'ssh'
    s.write_text('#!/bin/sh\n' + telo + '\n', encoding='utf-8')
    s.chmod(0o755)
    monkeypatch.setenv('PATH', str(b) + os.pathsep + os.environ['PATH'])


def test_ssh_visit_6_s_vydacha_za_5_5_s_i_stroka_v_hod(tmp_path, monkeypatch):
    """Подменный ssh висит 6 с: выдача не ждёт дольше ≤5,5 с и идёт без пометки, в ХОД — «не проверен»."""
    _ssh_v_path(tmp_path, monkeypatch, 'exec sleep 6')
    c = ochered('Z900')
    t = time.monotonic()
    r = Q.vzyat(c, 'p9', napr=3, teper=T0, kopii=True)
    dt = time.monotonic() - t
    assert dt <= 5.5, dt
    assert r['z'] == 'Z900' and r['tekst'] == BRIEF and 'pakardev не ответил за 5 с' in r['kopii_stroka']


def test_ssh_otvechaet_zapret_cherez_nastoyashchij_podprocess(tmp_path, monkeypatch):
    _ssh_v_path(tmp_path, monkeypatch, 'echo \'{"zapret": true}\'')
    c = ochered('Z900')
    r = Q.vzyat(c, 'p9', napr=3, teper=T0, kopii=True)
    assert r['tekst'].startswith(KO.ZAPRET_POMETKA) and not r.get('kopii_stroka')


def test_vse_mesta_vydachi_prosyat_proverku_kopij():
    """Пул (vydacha_pula), обход (obhod_rabochie), CLI (vzyat и sdat --dalshe) берут задачу с kopii=True; сам ssh — один, в kopii_ochered.zapret_udalenno."""
    d = os.path.join(os.path.dirname(__file__), '..', '..', 'direktor')
    for fajl, n in (('vydacha_pula.py', 1), ('obhod_rabochie.py', 2), ('ochered_rabochih.py', 2)):
        tekst = open(os.path.join(d, fajl), encoding='utf-8').read()
        assert tekst.count('kopii=True') == n, (fajl, tekst.count('kopii=True'))


# ───────────── Z4368 круг 2 (CHANGES p24): выжившие поломки Q3, Q7, Q11, Q9 ─────────────
def test_q3_ssh_komanda_cat_sost_json_i_zapasnoe_echo_pustoj_json(monkeypatch):
    """Без «2>/dev/null || echo {}» на pakardev без sost.json каждая выдача давала бы ложное «не проверен» (cat падает → код ≠ 0)."""
    uvideno = []

    def f(cmd, **kw):
        uvideno.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, '{}', '')
    assert KO.zapret_udalenno(f) == (False, '')
    cmd = uvideno[0]
    assert cmd[0] == 'ssh' and 'pakar@192.168.0.44' in cmd and cmd[-1].startswith('cat ~/.local/state/uborka-kopij-v3/sost.json')
    assert cmd[-1].endswith('2>/dev/null || echo {}') and cmd[-1] == 'cat ~/.local/state/uborka-kopij-v3/sost.json 2>/dev/null || echo {}'
    assert 'BatchMode=yes' in cmd and 'ConnectTimeout=4' in cmd
    # ssh-команда выполняется на pakardev оболочкой: без файла — «{}» и код 0, а не ошибка
    r = subprocess.run(['sh', '-c', cmd[-1].replace('~/.local/state/uborka-kopij-v3/sost.json', '/nonexistent/sost.json')], capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip() == '{}'


def test_q7_cli_vzyat_pechataet_stroku_kopii_pered_rezultatom(monkeypatch, capsys):
    c = ochered('Z900')
    podmena(monkeypatch, (None, 'pakardev не ответил за 5 с'))
    rc = Q.main(['vzyat', '--kto', 'p9', '--napr', '3'])
    hod = [x for x in capsys.readouterr().out.splitlines() if x.startswith('строка в ХОД: ')]
    assert rc in (0, None) and len(hod) == 2
    assert hod[0] == 'строка в ХОД: ❗ запрет копий не проверен: pakardev не ответил за 5 с' and 'ВЗЯЛ Z900' in hod[1]
    assert [x['z'] for x in Q.spisok(c) if x['sost'] == 'vzyata'] == ['Z900']


def test_q7_cli_sdat_dalshe_pechataet_stroku_kopii_pered_rezultatom(monkeypatch, capsys):
    c = ochered('Z900', 'Z901')
    Q.vzyat(c, 'p9', napr=3)      # без kopii — у p9 уже взята Z900, сдаём её и берём следующую
    podmena(monkeypatch, (None, 'ssh до pakardev: код 255'))
    rc = Q.main(['sdat', 'Z900', '--kto', 'p9', '--dalshe', '--napr', '3', 'сделано'])
    out = capsys.readouterr().out.splitlines()
    hod = [x for x in out if x.startswith('строка в ХОД: ')]
    assert rc == 0 and len(hod) == 2 and 'Z900: sdat — записано' in out
    assert hod[0] == 'строка в ХОД: ❗ запрет копий не проверен: ssh до pakardev: код 255' and 'ВЗЯЛ Z901' in hod[1]


def test_q11_pul_vydacha_stroka_v_hod_s_pometkoj_i_s_kopii_stroka(tmp_path, monkeypatch):
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')
    ved = {'3': ('common', 'common:remlab-c2')}
    res = R.razobrat_limity('algor    10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n')
    konf = R.proverit_konfig({})
    c = ochered('Z900', 'Z901')
    calls = []

    def zapusk(m, k, v=''):
        calls.append(k)
        return 0

    def krug(okno, teper):
        s = dict(mashina='algor', okno='work:remlab-' + okno, vid='prostoj', minuty=12, last='', z='Z177', napravlenie='3', vedN='3')
        return VP.vydacha_pula([s], ved, {}, '[07:05] c2 → директору: готово\n', zapusk, {}, teper, suho=False, vkl={'3'}, Q=Q, c=c, konf=konf, resursy=res, zamok=None, karta=None)
    # 1) запрет: пометка в строке, которую получает окно, и в строке ВЫДАЧА
    podmena(monkeypatch, (True, ''))
    r1 = [r for r in krug('a1', T0) if r['itog'] == 'выдана']
    assert len(r1) == 1 and KO.ZAPRET_POMETKA[:30] in r1[0]['hod'] and '❗' not in r1[0]['hod'] and KO.ZAPRET_POMETKA[:30] in calls[0]
    # 2) не проверен (спустя больше минуты — кеш протух): выдача идёт, строка ❗ в конце строки ВЫДАЧА
    podmena(monkeypatch, (None, 'pakardev не ответил за 5 с'))
    r2 = [r for r in krug('a8', T0 + 120) if r['itog'] == 'выдана']
    assert len(r2) == 1 and r2[0]['hod'].startswith('ВЫДАЧА a8: Z901') and r2[0]['hod'].endswith(' · ❗ запрет копий не проверен: pakardev не ответил за 5 с')
    assert KO.ZAPRET_POMETKA[:30] not in r2[0]['hod']


def test_q9_kesh_60_s_cherez_61_s_vtoroj_ssh_cherez_59_net(monkeypatch):
    c = ochered('Z900', 'Z901', 'Z902')
    vyz = podmena(monkeypatch, (False, ''))
    Q.vzyat(c, 'p1', napr=3, teper=T0, kopii=True)
    Q.vzyat(c, 'p2', napr=3, teper=T0 + 59, kopii=True)
    assert len(vyz) == 1      # 59 с — ответ из кеша
    Q.vzyat(c, 'p3', napr=3, teper=T0 + 61, kopii=True)
    assert len(vyz) == 2      # 61 с — кеш протух, ssh идёт снова
    assert Q.KOPII_KESH_S == 60
