"""Z4230: «гонка номеров» — dobavit с авто-номером выдаёт номер и кладёт строку ОДНОЙ транзакцией BEGIN IMMEDIATE.
Раньше novyj-nomer только читал (max+1), а dobavit клал позже: три случая за час, когда два ведущих получили один номер (Z4177/Z4190/Z4203, Z4116, Z4216).
Тесты: один процесс (номер ≥ max по очереди, реестру и ХОД; {Z} в тексте; явный номер как раньше) и НАСТОЯЩАЯ гонка — 2 и 10 отдельных процессов на одной базе, старт по общему флагу.
Только tmp-база (OCHERED_DB), без ssh."""
import os
import subprocess
import sys
import time

import pytest

NAPR_DIR = os.path.join(os.path.dirname(__file__), '..', '..', 'direktor')
sys.path.insert(0, NAPR_DIR)
import ochered_rabochih as Q  # noqa: E402

# Дочерний процесс: ждёт файл-флаг (все стартуют разом), берёт авто-номер и печатает «Z…» или «ОШИБКА: …».
DOCHERNIJ = (
    "import os, sys, time\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "import ochered_rabochih as Q\n"
    "c = Q.otkryt()\n"
    "t0 = time.time()\n"
    "while not os.path.exists(sys.argv[2]) and time.time() - t0 < 60:\n"
    "    pass\n"
    "try:\n"
    "    r = Q.dobavit_avto(c, 3, kto='p' + sys.argv[3], tekst='задача {Z} от ' + sys.argv[3])\n"
    "    print(r['z'] + '|' + r['tekst'])\n"
    "except Exception as e:\n"
    "    print('ОШИБКА: ' + repr(e))\n"
)


@pytest.fixture(autouse=True)
def okruzhenie(tmp_path, monkeypatch):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'o.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))


def _c(*zadachi):
    c = Q.otkryt()
    for z, napr in zadachi:
        Q.dobavit(c, z, napr, kto='x', teper=1000)
    return c


def _gonka(tmp_path, n, krug):
    """n отдельных процессов одновременно просят авто-номер; → список ответов (строки)."""
    flag = tmp_path / f'start{krug}'
    env = dict(os.environ)
    ps = [subprocess.Popen([sys.executable, '-c', DOCHERNIJ, NAPR_DIR, str(flag), f'{krug}_{i}'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env) for i in range(n)]
    time.sleep(1.5)      # все дочерние открыли базу и ждут флага
    flag.write_text('go')
    otvety = []
    for p in ps:
        out, err = p.communicate(timeout=120)
        otvety.append(out.strip() + (' | stderr: ' + err.strip()[-300:] if err.strip() else ''))
    return otvety


# ---------- один процесс ----------

def test_avto_nomer_bolshe_vseh_istochnikov_i_podstanovka_z():
    c = _c(('Z415', 7), ('Z416-s1', 3))
    r = Q.dobavit_avto(c, 3, kto='v2', tekst='сделать {Z}: см. {Z}', reestr='Z419\tx\n', hod='[10:00] a5 ВЫДАЧА a3 Z421 (…)\n')
    assert r['z'] == 'Z422'                                                         # больше очереди (416), реестра (419) и ХОД (421)
    assert r['tekst'] == 'сделать Z422: см. Z422' and r['napr'] == 3 and r['sost'] == 'gotova'
    ev = c.execute("SELECT kto, dejstvie, tekst FROM sobytiya WHERE z='Z422'").fetchall()
    assert [(e['kto'], e['dejstvie']) for e in ev] == [('v2', 'dobavlena')] and ev[0]['tekst'] == 'сделать Z422: см. Z422'
    r2 = Q.dobavit_avto(c, 5)
    assert r2['z'] == 'Z423'                                                        # следующий вызов — следующий номер (без реестра и ХОД — по очереди)


def test_avto_prikaz_ne_teryaet_i_ne_zanimaet_pri_otkaze():
    c = _c(('Z415', 7))
    with pytest.raises(Q.OcheredError):
        Q.dobavit_avto(c, 9)                                                        # направления 9 нет
    with pytest.raises(Q.OcheredError):
        Q.dobavit_avto(c, 3, prioritet=0)
    assert c.execute('SELECT COUNT(*) FROM zadachi').fetchone()[0] == 1 and Q.novyj_nomer(c)['z'] == 'Z416'      # отказ ничего не занял


def test_yavnyj_nomer_kak_ran_she():
    c = _c(('Z415', 7))
    r = Q.dobavit(c, 'Z500', 3, kto='v2', teper=1000, tekst='{Z} остаётся как есть')
    assert r['z'] == 'Z500' and r['tekst'] == '{Z} остаётся как есть'               # явный номер: подстановки нет
    with pytest.raises(Q.OcheredError, match='уже есть в очереди'):
        Q.dobavit(c, 'Z500', 3, kto='v2', teper=1001)                               # занятый — «уже есть»
    assert Q.dobavit_avto(c, 3)['z'] == 'Z501'


def test_komanda_dobavit_bez_nomera_pechataet_vydannyj_pervoj_strokoj(capsys):
    _c(('Z415', 7))
    assert Q.main(['dobavit', '3', '--bez-hod', '--kto', 'v2', '--tekst', 'см. {Z}']) == 0
    pervaya = capsys.readouterr().out.splitlines()[0]
    assert pervaya.startswith('Z416 добавлена (номер выдан автоматически)')
    assert Q.main(['dobavit', '-', '4', '--bez-hod', '--kto', 'v2']) == 0            # форма «dobavit - N»
    assert capsys.readouterr().out.startswith('Z417 добавлена (номер выдан автоматически)')
    c = Q.otkryt()
    assert c.execute("SELECT tekst FROM zadachi WHERE z='Z416'").fetchone()['tekst'] == 'см. Z416'


def test_novyj_nomer_ostavlen_s_podskazkoj_pro_avto(capsys):
    _c(('Z415', 7))
    assert Q.main(['novyj-nomer', '--bez-hod']) == 0
    out = capsys.readouterr().out
    assert out.startswith('Z416\t') and 'dobavit N' in out and '{Z}' in out


# ---------- настоящая гонка: отдельные процессы ----------

@pytest.mark.parametrize('n', [2, 10])
def test_gonka_otdelnyh_processov_vse_nomera_raznye_nikto_ne_teryaetsya(tmp_path, n):
    c = _c(('Z415', 7), ('Z416-s1', 3))
    vse = []
    for krug in range(3):                                                           # гонка вероятностная — три круга подряд на одной базе
        otvety = _gonka(tmp_path, n, krug)
        oshibki = [o for o in otvety if not o.startswith('Z')]
        assert oshibki == [], f'круг {krug}: процессы упали: {oshibki}'
        nomera = [o.split('|')[0] for o in otvety]
        assert len(set(nomera)) == n, f'круг {krug}: совпали номера: {sorted(nomera)}'
        assert all(o.split('|')[1].startswith('задача ' + o.split('|')[0] + ' от ') for o in otvety)      # {Z} в тексте — именно выданный номер
        vse += nomera
    chisla = sorted(int(z[1:]) for z in vse)
    assert chisla == list(range(417, 417 + 3 * n))                                  # подряд, от max+1, без дыр и дублей
    v_bd = sorted(int(r['z'][1:]) for r in c.execute("SELECT z FROM zadachi WHERE z NOT IN ('Z415','Z416-s1')"))
    assert v_bd == chisla                                                           # каждая выданная строка в очереди: никто не потерялся
