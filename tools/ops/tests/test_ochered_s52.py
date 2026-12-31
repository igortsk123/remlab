"""Z180-ochered-s52 (c7; план Астры `T-20261231-ii-direktor/astra-2/otvet.md` § 1 P1, § 6 шаг S49): имя окна — из СВОЕЙ панели ($TMUX_PANE, а не «активной»), сверка с --kto, отказ при расхождении;
shag обязателен перед «жду» и перед освобождением СВОЕЙ задачи окном (взята ≥ SHAG_OBYAZ_MIN мин); последний shag из журнала показывается новому исполнителю вместе с брифом
и не стирается ни освобождением, ни повторным взятием. Настоящая очередь (SQLite во временной папке), без tmux: панель подменяется."""
import os
import subprocess
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import ochered_rabochih as Q  # noqa: E402

T0 = 1798730000
Z = 'Z9001'


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.delenv('OCHERED_OKNO', raising=False)
    monkeypatch.delenv('TMUX_PANE', raising=False)
    monkeypatch.setattr(Q, 'vedushchie_okna', lambda: {'c1', 'r13'})
    return tmp_path


@pytest.fixture
def c():
    c = Q.otkryt()
    Q.dobavit(c, Z, '1', kto='r13', prioritet=5, tekst='бриф: сделать X')
    return c


def _main(capsys, *argv):
    rc = Q.main(list(argv))
    return rc, capsys.readouterr().out


# ---- имя окна ----
def test_okno_iz_okruzheniya_ssh_peredayut_yavno():
    assert Q.okno_iz_tmux({'OCHERED_OKNO': 'common:remlab-p7'}) == 'p7'


def test_okno_iz_paneli_tmux_s_t_a_ne_aktivnoj(monkeypatch):
    vyzovy = []

    def fake(cmd, **kw):
        vyzovy.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout='common:remlab-c7\n', stderr='')
    monkeypatch.setattr(Q.subprocess, 'run', fake)
    assert Q.okno_iz_tmux({'TMUX_PANE': '%43'}) == 'c7'
    assert vyzovy[0][:5] == ['tmux', 'display-message', '-p', '-t', '%43']


def test_s_yavnoj_baze_i_bez_paneli_tmux_ne_trogaem(monkeypatch):
    monkeypatch.setattr(Q.subprocess, 'run', lambda *a, **k: pytest.fail('tmux не должен вызываться'))
    assert Q.okno_iz_tmux({'TMUX_PANE': '%1', 'OCHERED_DB': '/x'}) is None
    assert Q.okno_iz_tmux({}) is None


def test_tmux_upal_ne_sverayem(monkeypatch):
    def boom(*a, **k):
        raise OSError('нет tmux')
    monkeypatch.setattr(Q.subprocess, 'run', boom)
    assert Q.okno_iz_tmux({'TMUX_PANE': '%1'}) is None


def test_sverit_okno_rashozhdenie_otkaz_sovpadenie_ok():
    Q.sverit_okno('p1', okno='common:remlab-p1')
    Q.sverit_okno('remlab-p1', okno='p1')
    with pytest.raises(Q.OcheredError) as e:
        Q.sverit_okno('p2', okno='p1')
    assert 'не совпадает' in str(e.value) and '--kto p1' in str(e.value) and 'TMUX_PANE' in str(e.value)


def test_sverit_okno_vedushchij_i_neopredeleno_ne_proveryayutsya():
    Q.sverit_okno('r13', okno='tg-remlab')
    Q.sverit_okno('direktor', okno='obhod')
    Q.sverit_okno('p2', okno=None)


@pytest.mark.parametrize('okno', ['p1', 'r14', 'c7', 'a5w1', 'a16'])
def test_formaty_rabochih_okon_sveryayutsya(okno):
    with pytest.raises(Q.OcheredError):
        Q.sverit_okno('zzz9', okno=okno)


def test_cli_chuzhoe_imya_otkaz_zadacha_ne_vzyata(c, capsys, monkeypatch):
    monkeypatch.setenv('OCHERED_OKNO', 'p1')
    rc, out = _main(capsys, 'vzyat', '--kto', 'p2', '--napr', '1')
    assert rc == 4 and 'не совпадает' in out and 'p1' in out
    assert Q._zadacha(c, Z)['sost'] == 'gotova'
    rc, out = _main(capsys, 'vzyat', '--kto', 'p1', '--napr', '1')
    assert rc == 0 and Z in out
    assert Q._zadacha(c, Z)['ispolnitel'] == 'p1'


def test_cli_osvobodit_i_prinyat_za_drugogo_ne_sveryayutsya(c, capsys, monkeypatch):
    Q.vzyat(c, 'p3', napr='1', teper=time.time())
    monkeypatch.setenv('OCHERED_OKNO', 'r13')      # ведущий-рабочий по имени освобождает чужую — это не ошибка имени
    rc, out = _main(capsys, 'osvobodit', Z, '--kto', 'r13', 'окно упало')
    assert rc == 0, out


# ---- shag обязателен ----
def test_zhdet_bez_shaga_posle_10_min_otkaz(c):
    Q.vzyat(c, 'p1', napr='1', teper=T0)
    Q.trebuetsya_shag(c, Z, 'p1', 'ожиданием', teper=T0 + 9 * 60)      # меньше порога — не требуем
    with pytest.raises(Q.OcheredError) as e:
        Q.trebuetsya_shag(c, Z, 'p1', 'ожиданием', teper=T0 + 11 * 60)
    assert f'shag {Z} --kto p1' in str(e.value) and '11 мин' in str(e.value)


def test_zhdet_cli_trebuet_shag_potom_prohodit(c, capsys, monkeypatch):
    chas = [time.time()]
    monkeypatch.setattr(time, 'time', lambda: chas[0])
    Q.vzyat(c, 'p1', napr='1', teper=int(chas[0]))
    chas[0] += 11 * 60
    rc, out = _main(capsys, 'zhdet', Z, '--kto', 'p1', 'Azure')
    assert rc == 4 and 'запиши шаг' in out
    assert Q._zadacha(c, Z)['zhdet_prichina'] in (None, '')
    assert _main(capsys, 'shag', Z, '--kto', 'p1', 'сделал половину; файл a.py; дальше тесты')[0] == 0
    rc, out = _main(capsys, 'zhdet', Z, '--kto', 'p1', 'Azure')
    assert rc == 0, out
    assert Q._zadacha(c, Z)['zhdet_prichina'] == 'Azure'
    assert _main(capsys, 'zhdet', Z, '--kto', 'p1')[0] == 0      # снять «жду» шага не требует


def test_snyatie_zhdu_shaga_ne_trebuet(c, capsys, monkeypatch):
    chas = [time.time()]
    monkeypatch.setattr(time, 'time', lambda: chas[0])
    Q.vzyat(c, 'p1', napr='1', teper=int(chas[0]))
    Q.zhdet(c, Z, 'p1', 'Azure', teper=int(chas[0]) + 30)      # пометка поставлена кодом без ворот (как до s52)
    chas[0] += 15 * 60
    rc, out = _main(capsys, 'zhdet', Z, '--kto', 'p1')      # снять «жду» — шаг не нужен
    assert rc == 0, out
    assert Q._zadacha(c, Z)['zhdet_prichina'] in (None, '')


def test_podskazka_dlya_udalyonnyh_okon_pro_OCHERED_OKNO(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv('OCHERED_DB', raising=False)
    monkeypatch.setattr(Q, 'dostupna', lambda: False)
    assert Q.main(['vzyat', '--kto', 'p1']) == 5
    assert 'OCHERED_OKNO=$(tmux display-message -p -t $TMUX_PANE' in capsys.readouterr().out


def test_osvobozhdenie_svoej_bez_shaga_otkaz_s_shagom_ok(c, capsys, monkeypatch):
    chas = [time.time()]
    monkeypatch.setattr(time, 'time', lambda: chas[0])
    Q.vzyat(c, 'p1', napr='1', teper=int(chas[0]))
    chas[0] += 12 * 60
    rc, out = _main(capsys, 'osvobodit', Z, '--kto', 'p1', 'отказ: не моё')
    assert rc == 4 and 'запиши шаг' in out and Q._zadacha(c, Z)['sost'] == 'vzyata'
    _main(capsys, 'shag', Z, '--kto', 'p1', 'прочитала бриф, не моя область')
    rc, out = _main(capsys, 'osvobodit', Z, '--kto', 'p1', 'отказ: не моё')
    assert rc == 0 and Q._zadacha(c, Z)['sost'] == 'gotova'


def test_osvobozhdenie_vedushchim_i_obhodom_bez_shaga_ok(c, capsys, monkeypatch):
    chas = [time.time()]
    monkeypatch.setattr(time, 'time', lambda: chas[0])
    Q.vzyat(c, 'p1', napr='1', teper=int(chas[0]))
    chas[0] += 60 * 60
    rc, out = _main(capsys, 'osvobodit', Z, '--kto', 'obhod', 'окно упало')
    assert rc == 0, out


def test_osvobozhdenie_korotkoe_do_10_min_ok(c, capsys, monkeypatch):
    chas = [time.time()]
    monkeypatch.setattr(time, 'time', lambda: chas[0])
    Q.vzyat(c, 'p1', napr='1', teper=int(chas[0]))
    chas[0] += 5 * 60
    assert _main(capsys, 'osvobodit', Z, '--kto', 'p1', 'не моё')[0] == 0


def test_shag_proshlogo_vladeniya_ne_zachityvaetsya_novomu(c):
    Q.vzyat(c, 'p1', napr='1', teper=T0)
    Q.shag(c, Z, 'p1', 'первый шаг', teper=T0 + 60)
    Q.osvobodit(c, Z, 'p1', 'перенос', teper=T0 + 120)
    Q.vzyat(c, 'p2', napr='1', teper=T0 + 200)
    with pytest.raises(Q.OcheredError):
        Q.trebuetsya_shag(c, Z, 'p2', 'ожиданием', teper=T0 + 200 + 11 * 60)


# ---- контекст новому исполнителю ----
def test_posledniy_shag_vidit_novyj_ispolnitel_posle_osvobozhdeniya(c, capsys):
    Q.vzyat(c, 'p1', napr='1', teper=T0)
    Q.shag(c, Z, 'p1', 'готов парсер; тесты в ~/wt/p1; осталось подключить пул', teper=T0 + 600)
    Q.osvobodit(c, Z, 'p1', 'окно упало', teper=T0 + 700)
    assert Q._zadacha(c, Z)['shag'] == 'освобождена'      # столбец — статус, контекст — в журнале
    rc, out = _main(capsys, 'vzyat', '--kto', 'p2', '--napr', '1')
    assert rc == 0 and 'бриф: сделать X' in out
    assert 'последний шаг (p1' in out and 'осталось подключить пул' in out
    assert out.index('бриф: сделать X') < out.index('последний шаг')


def test_posledniy_shag_pokazyvaetsya_i_pri_povtornom_vzyatii_i_v_sdat_dalshe(c, capsys):
    Q.vzyat(c, 'p1', napr='1', teper=T0)
    Q.shag(c, Z, 'p1', 'шаг A', teper=T0 + 10)
    Q.shag(c, Z, 'p1', 'шаг B — последний', teper=T0 + 20)
    Q.osvobodit(c, Z, 'p1', 'перенос', teper=T0 + 30)
    Q.dobavit(c, 'Z9002', '1', kto='r13', prioritet=1, tekst='другая, старшая по приоритету')
    Q.vzyat(c, 'p2', napr='1', teper=T0 + 40)      # p2 берёт Z9002, потом сдаёт её с --dalshe и получает Z9001 с контекстом p1
    assert Q._zadacha(c, 'Z9002')['ispolnitel'] == 'p2'
    rc, out = _main(capsys, 'sdat', 'Z9002', '--kto', 'p2', '--dalshe', '--napr', '1', 'готово')
    assert rc == 0 and Z in out and 'бриф: сделать X' in out
    assert 'шаг B — последний' in out and 'шаг A' not in out      # берётся самый поздний, после освобождения и повторного взятия
    assert 'последний шаг (p1' in out


def test_pervoe_vzyatie_bez_shagov_stroki_net(c, capsys):
    rc, out = _main(capsys, 'vzyat', '--kto', 'p1', '--napr', '1')
    assert rc == 0 and 'последний шаг' not in out
    assert Q.stroka_kontekst(c, Z) == '' and Q.posl_shag(c, Z) is None


def test_komanda_kontekst(c, capsys):
    rc, out = _main(capsys, 'kontekst', Z)
    assert rc == 0 and 'шагов по этой задаче ещё не записано' in out
    Q.vzyat(c, 'p1', napr='1', teper=T0)
    Q.shag(c, Z, 'p1', 'вот контекст', teper=T0 + 5)
    rc, out = _main(capsys, 'kontekst', Z)
    assert 'бриф: сделать X' in out and 'вот контекст' in out
