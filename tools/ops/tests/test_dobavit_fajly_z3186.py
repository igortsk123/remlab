"""Z3186 (r14; слово директора 21:21 по замечанию p20 к Z2887): в живой очереди только 3 из 118 задач имели «файлы:» с путями, и защита от пересечений
(raspredelenie_okon.fajly_zadachi / peresechenie_faylov) не работала. Теперь `ochered-rabochih dobavit` для задачи КОДА без путей в «файлы:» всё равно добавляет, но печатает
«⚠ у Z… нет путей в «файлы:» …» и пишет ОДНУ такую строку в ХОД. Не код (Фигма, приёмка, чтение/замер/служебная) и метка «файлы: нет — причина» — тишина.
Только tmp-база (OCHERED_DB) и tmp-файл ХОД (--hod-fajl); ssh и настоящий ХОД не трогаются.

  bash ~/remlab-logs/na-azure pytest tools/ops/tests/test_dobavit_fajly_z3186.py -q"""
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402

KOD = 'КОД · починить сортировку заявок. Приёмка: список упорядочен.'
S_PUTYAMI = KOD + ' · файлы: tools/direktor/a.py, tools/ops/tests/test_a.py'
PRED = '⚠ у Z700 нет путей в «файлы:»'


@pytest.fixture(autouse=True)
def okruzhenie(tmp_path, monkeypatch):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'o.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: pytest.fail('ssh не должен вызываться в тесте: ' + str(a)))


@pytest.fixture
def hod(tmp_path):
    f = tmp_path / 'hod.txt'
    f.write_text('[10:00] c1 → шапка\n', encoding='utf-8')
    return f


def dob(hod, tekst, z='Z700', *dop):
    """dobavit через CLI с tmp-ХОД; → (код, вывод построчно)."""
    return Q.main(['dobavit', z, '4', '--kto', 'c1', '--tekst', tekst, '--hod-fajl', str(hod), *dop])


def strok_hod(hod):
    return [s for s in hod.read_text(encoding='utf-8').splitlines() if '⚠' in s]


# ---------- главное: код без путей → предупреждение, задача добавлена, одна строка в ХОД ----------

def test_kod_bez_faylov_preduprezhdenie_i_zadacha_dobavlena(hod, capsys):
    assert dob(hod, KOD) == 0
    out = capsys.readouterr().out
    assert out.startswith('Z700 добавлена: направление 4')                                          # не отказ
    assert PRED in out and 'защита от пересечений не сработает' in out and 'файлы: tools/a.py, tools/tests/test_b.py' in out
    assert [x['z'] for x in Q.spisok(Q.otkryt(), napr=4)] == ['Z700']                                # в очереди
    s = strok_hod(hod)
    assert len(s) == 1 and 'c1 → ' + PRED in s[0] and '`' not in s[0]                               # от имени ведущего, без обратных кавычек


def test_s_putyami_tishina(hod, capsys):
    assert dob(hod, S_PUTYAMI) == 0
    assert '⚠' not in capsys.readouterr().out and strok_hod(hod) == []


@pytest.mark.parametrize('tekst', [KOD + ' · файлы: нужно подумать', KOD + ' · файлы: нет', KOD + ' · файлы: нет —', KOD + ' · файлы:'])
def test_slovo_ne_put_i_golaya_metka_bez_prichiny_preduprezhdayut(hod, capsys, tekst):
    assert dob(hod, tekst) == 0
    assert PRED in capsys.readouterr().out and len(strok_hod(hod)) == 1                              # слова без «/» и расширения путём не считаются


@pytest.mark.parametrize('tekst', ['КОД · правка · файлы: нет — Фигма', KOD + ' · КОД без файлов — только текст в памятке', 'правка текста · файлы: нет — проза без кода'])
def test_metka_faylov_net_s_prichinoj_tishina(hod, capsys, tekst):
    assert dob(hod, tekst) == 0
    assert '⚠' not in capsys.readouterr().out and strok_hod(hod) == []


# ---------- не код: Фигма, приёмка, чтение/замер/служебная — тишина ----------

@pytest.mark.parametrize('z, tekst', [
    ('Z700', 'НУЖНА ФИГМА · сверить экран M3 с макетом'),
    ('Z700', 'для c5 · сверить экран M3 с макетом'),
    ('Z700-priemka', 'проверить сдачу Z699'),
    ('Z700', 'приёмка Z1803 для a16 (не автор): посмотреть код'),
    ('Z700', '[приёмщик не автор: не p9] приёмка Z1930 — проверить'),
    ('Z700', 'Z700 · сделать — прочитать /proc/sys/fs/aio-nr, только чтение, ничего не менять'),
    ('Z700', 'служебная napolnit-kron s370 отчёт в файл'),
    ('Z700', 'замер: сколько памяти занято на четырёх машинах'),
])
def test_ne_kod_tishina(hod, capsys, z, tekst):
    assert dob(hod, tekst, z) == 0
    assert '⚠' not in capsys.readouterr().out and strok_hod(hod) == []


def test_metka_kod_pereveshivaet_slovo_chtenie_v_nachale(hod, capsys):
    assert dob(hod, '[без Фигмы] КОД · только чтение из базы заменить на запись') == 0              # «КОД» в начале — код, даже если дальше «чтение»
    assert PRED in capsys.readouterr().out


def test_zamer_daleko_ot_nachala_ne_otmenyaet_preduprezhdenie(hod, capsys):
    assert dob(hod, 'Починить сортировку заявок. ' + 'и ещё раз сортировку. ' * 12 + ' Потом замер.') == 0       # «замер» дальше 200 знаков — смысл задачи в начале
    assert PRED in capsys.readouterr().out


def test_pustoj_tekst_tishina(hod, capsys):
    assert dob(hod, '') == 0
    assert '⚠' not in capsys.readouterr().out and strok_hod(hod) == []


# ---------- в ХОД — одно предупреждение, не на каждую ----------

def test_v_hod_odna_stroka_na_zadachu_povtora_net(hod):
    c = Q.otkryt()
    r = Q.dobavit(c, 'Z700', 4, kto='c1', tekst=KOD)
    zap = []
    pred, zapisano = Q.predupredit_bez_putej(c, r, 'c1', hod_tekst=hod.read_text(encoding='utf-8'), pisat=lambda s: zap.append(s) or True)
    assert pred.startswith(PRED) and zapisano is True and len(zap) == 1
    hod.write_text(hod.read_text(encoding='utf-8') + zap[0] + '\n', encoding='utf-8')
    pred2, zapisano2 = Q.predupredit_bez_putej(c, r, 'c1', hod_tekst=hod.read_text(encoding='utf-8'), pisat=lambda s: zap.append(s) or True)
    assert pred2.startswith(PRED) and zapisano2 is False and len(zap) == 1                          # на экране — да, в ХОД второй раз — нет


def test_dve_zadachi_dve_stroki_kazhdaya_odin_raz(hod, capsys):
    assert dob(hod, KOD, 'Z700') == 0 and dob(hod, KOD, 'Z701') == 0
    s = strok_hod(hod)
    assert len(s) == 2 and 'Z700' in s[0] and 'Z701' in s[1]                                         # по одной на задачу, у других задач не повторяются


def test_bez_hod_pechataet_no_ne_pishet(hod, capsys):
    assert Q.main(['dobavit', 'Z700', '4', '--kto', 'c1', '--tekst', KOD, '--bez-hod']) == 0
    out = capsys.readouterr().out
    assert PRED in out and 'в ХОД не записано' in out and strok_hod(hod) == []


def test_sboj_zapisi_v_hod_ne_roniaet_dobavit(hod, capsys, monkeypatch):
    monkeypatch.setattr(Q, '_hod_zapisat', lambda s, f=None: False)
    assert dob(hod, KOD) == 0
    out = capsys.readouterr().out
    assert out.startswith('Z700 добавлена') and PRED in out and 'в ХОД не записано' in out
    assert [x['z'] for x in Q.spisok(Q.otkryt(), napr=4)] == ['Z700']


def test_bez_flagov_hod_pishetsya_cherez_hod_zapis_po_ssh(tmp_path, capsys, monkeypatch):
    vyzovy = []

    def fake(cmd, **kw):
        vyzovy.append((cmd, kw.get('input')))
        return subprocess.CompletedProcess(cmd, 0, stdout='[10:00] c1 → шапка\n', stderr='')

    monkeypatch.setattr(subprocess, 'run', fake)
    assert Q.main(['dobavit', 'Z700', '4', '--kto', 'c1', '--tekst', KOD]) == 0
    zapisi = [(cmd, inp) for cmd, inp in vyzovy if inp]
    assert len(zapisi) == 1 and zapisi[0][0][-1].endswith('hod-zapis') and zapisi[0][0][0] == 'ssh'
    assert 'c1 → ' + PRED in zapisi[0][1] and 'в ХОД не записано' not in capsys.readouterr().out    # текст — со stdin, метку времени ставит hod-zapis


# ---------- одна регулярка «файлы:» на dobavit и fajly_zadachi ----------

def test_fajly_est_i_fajly_zadachi_odin_istochnik(monkeypatch):
    tx = 'КОД · правка · файлы: a/b.py, c/'
    assert R.fajly_est(tx) and R.fajly_zadachi(dict(tekst=tx)) == R.fajly_iz_teksta(tx) == {'a/b.py', 'c/'}
    assert not R.fajly_est(KOD) and R.fajly_zadachi(dict(tekst=KOD)) == set()
    monkeypatch.setattr(R, 'fajly_iz_teksta', lambda t: {'x/y.py'})                                  # подмена ОДНОЙ функции меняет и защиту, и предупреждение
    assert R.fajly_zadachi(dict(tekst=KOD)) == {'x/y.py'} and R.fajly_est(KOD)
    assert Q.pred_bez_putej(Q.otkryt(), 'Z700', KOD) == ''


def test_fajly_net_s_prichinoj_trebuet_prichinu():
    assert R.fajly_net_s_prichinoj('файлы: нет — Фигма') and R.fajly_net_s_prichinoj('КОД без файлов — причина') and R.fajly_net_s_prichinoj('Файлы: нет - текст')
    assert not R.fajly_net_s_prichinoj('файлы: нет') and not R.fajly_net_s_prichinoj('файлы: нет —') and not R.fajly_net_s_prichinoj(KOD)


# ---------- справка и ошибка использования ----------

def test_spravka_i_oshibka_ispolzovaniya_dayut_format(capsys):
    assert Q.main(['--help']) == 0
    assert 'файлы: tools/a.py, tools/tests/test_b.py' in capsys.readouterr().out
    assert Q.main(['dobavit']) == 2
    out = capsys.readouterr().out
    assert 'не хватает или неверны параметры' in out and 'файлы: tools/a.py, tools/tests/test_b.py' in out and 'файлы: нет — причина' in out
