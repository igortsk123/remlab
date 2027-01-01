"""Z3560 (пятый пункт, директор 00:24): окно БЕЗ живой сессии claude — пустой bash после /exit — не кандидат выдачи: пул не выдаёт ему ни обычную Z, ни карточку приёмки.
Случай 31.12 00:20: p28 закрыт директором (/exit), в окне tmux остался bash; экран ещё хранил строки «done 11:50 PM» старой сессии → окно читалось как «простой 30 мин» и пул снова и снова выдавал ему Z3491/Z3492,
выдача «освобождалась», мерило выключило пул. Теперь vid такого окна = zakryt (obhod_rabochie.bez_sessii_claude), выдача его не видит. Настоящий разбор вывода сборщика (sobrat) и настоящий круг пула."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

T0 = 1_800_000_000
LIMITY = ''.join(f'{m:<9} 10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n' for m in ('algor', 'common', 'router', 'pakardev'))
VED = {'3': ('common', 'common:remlab-c2')}
CWD = '/home/pakar/igor/remlab'

EKRAN_CLAUDE = ['● Готово, сдала Z3100.', '✻ Worked for 2m 3s · done 11:50 PM', '', '❯ ', '  ⏵⏵ auto mode on (shift+tab to cycle)']
# после /exit: экран хранит хвост старой сессии (с «done»), под ним — приглашение оболочки
EKRAN_BASH = ['● Готово, сдала Z3100.', '✻ Worked for 2m 3s · done 11:50 PM', '', 'Resume this session with:', 'claude --resume c9cb9b47', 'pakar@pakardev:~/igor/remlab$']


def okno_vyvoda(sessiya, okno, ekran, cmd=None):
    return '\n'.join([f'@@@W|{sessiya}|{okno}|@1|{CWD}'] + ([f'@@@C {cmd}'] if cmd is not None else []) + ekran + ['@@@Z', '@@@M', '@@@V', '@@@P', ''])


def vyvod(*okna):
    return '@@@NOW 00:20\n' + '\n'.join(okna)


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setenv('PUL_ZHURNAL', str(tmp_path / 'pul-zhurnal.jsonl'))
    monkeypatch.setenv('PUL_KARANTIN', str(tmp_path / 'pul-karantin.json'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    monkeypatch.setattr(O, 'okna_yaml', lambda: {('pakardev', 'p7'): dict(rol='rabochij', napr='3'), ('pakardev', 'p28'): dict(rol='rabochij', napr='3')})
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')
    (tmp_path / 'napr.txt').write_text('3\n', encoding='utf-8')
    return tmp_path


@pytest.fixture
def c():
    return Q.otkryt()


# ───── определение: есть ли в окне живая сессия claude ─────
def test_pustoj_bash_s_dono_v_prokrutke_ne_zhivoj():
    assert O.bez_sessii_claude(EKRAN_BASH, 'bash') is True
    assert O.bez_sessii_claude(EKRAN_BASH) is True      # без данных о команде — по приглашению оболочки


def test_okno_s_claude_zhivoe():
    assert O.bez_sessii_claude(EKRAN_CLAUDE, 'claude') is False
    assert O.bez_sessii_claude(EKRAN_CLAUDE) is False
    assert O.bez_sessii_claude(EKRAN_CLAUDE, '2.1.140') is False      # claude в tmux нередко виден как номер версии/node


def test_claude_pod_obolochkoj_zapuska_ne_schitaetsya_zakrytym():
    assert O.bez_sessii_claude(EKRAN_CLAUDE, 'bash') is False      # старт через скрипт: на переднем плане bash, но экран — claude


def test_obolochka_bez_prompta_no_s_bash_na_perednem_plane():
    assert O.bez_sessii_claude(['bash: Z3491: command not found', 'nvm: ошибка'], 'bash') is True
    assert O.bez_sessii_claude(['bash: Z3491: command not found'], 'node') is False
    assert O.bez_sessii_claude([], 'bash') is False      # пустой экран — «не измерено», не «закрыто» (прежнее поведение)


# ───── разбор вывода сборщика ─────
def test_sobrat_pustoj_bash_vid_zakryt_a_okno_s_claude_prostoj():
    v = vyvod(okno_vyvoda('rabochie', 'p28', EKRAN_BASH, 'bash'), okno_vyvoda('rabochie', 'p7', EKRAN_CLAUDE, 'claude'))
    stroki = {s['okno']: s for s in O.sobrat('pakardev', v)}
    assert stroki['rabochie:p28']['vid'] == 'zakryt' and stroki['rabochie:p28']['minuty'] is None
    assert stroki['rabochie:p7']['vid'] == 'prostoj' and stroki['rabochie:p7']['minuty'] is not None


def test_sobrat_staryj_vyvod_bez_komandy_razbiraetsya_kak_prezhde():
    v = vyvod(okno_vyvoda('rabochie', 'p7', EKRAN_CLAUDE))
    assert [s['vid'] for s in O.sobrat('pakardev', v)] == ['prostoj']


def test_snippet_sobiraet_komandu_okna():
    assert '@@@C' in O.SNIPPET and 'pane_current_command' in O.SNIPPET


# ───── пул ─────
def krug(c, stroki, t=T0):
    return VP.vydacha_pula(stroki, VED, {}, '[07:05] c2 → директору: готово\n', lambda m, k, v='': 0, {}, t, suho=False, vkl={'3'}, Q=Q, c=c,
                           konf=R.proverit_konfig({}), resursy=R.razobrat_limity(LIMITY))


def vydano(rows):
    return {r['okno']: r['z'] for r in rows if r['itog'] == 'выдана'}


@pytest.mark.parametrize('kakaya', ['obychnaya', 'priemka'])
def test_pul_ne_vydaet_pustomu_bash_a_vydaet_oknu_s_claude(c, kakaya):
    if kakaya == 'obychnaya':
        Q.dobavit(c, 'Z3491', 3, kto='dir', prioritet=1, tekst='задача', teper=T0)
        z = 'Z3491'
    else:
        Q.dobavit(c, 'Z3100', 3, kto='dir', prioritet=3, tekst='бриф', teper=T0 - 3600)
        Q.vzyat_z(c, 'p20', 'Z3100', teper=T0 - 1800)
        Q.sdat(c, 'Z3100', 'p20', 'SHA abc123 · отчёт', teper=T0)
        Q.dobavit(c, 'Z3100-priemka', 3, kto='obhod', prioritet=1, tekst='[приёмка] Z3100 v1 · проверить', teper=T0 + 30)
        z = 'Z3100-priemka'
    v = vyvod(okno_vyvoda('rabochie', 'p28', EKRAN_BASH, 'bash'))
    rows = krug(c, O.sobrat('pakardev', v), T0 + 600)
    assert vydano(rows) == {}      # в пустой bash ничего не выдаём
    assert [r for r in rows if r['okno'] == 'pakardev rabochie:p28' and 'закрыто' in r['itog']], [r['itog'] for r in rows]      # и причина названа
    assert c.execute('SELECT sost FROM zadachi WHERE z=?', (z,)).fetchone()[0] == 'gotova'
    v = vyvod(okno_vyvoda('rabochie', 'p28', EKRAN_BASH, 'bash'), okno_vyvoda('rabochie', 'p7', EKRAN_CLAUDE, 'claude'))
    rows = krug(c, O.sobrat('pakardev', v), T0 + 900)
    assert vydano(rows) == {'pakardev rabochie:p7': z}      # окно с claude — получает
