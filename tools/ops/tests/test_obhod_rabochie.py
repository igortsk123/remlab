"""Z180-n17 (владелец TG 792): obhod_rabochie — обход окон remlab на четырёх машинах. Разбор окна (занят / простаивает N мин / вставка / диалог / оболочка),
выбор окон remlab, адресат строки (ведущий направления рабочего), рассылка не чаще раза в 20 мин, машина без ответа — строка ❗, а не молчаливый ноль. tmux и ssh — подставные."""
import json
import os
import stat
import subprocess
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402

@pytest.fixture(autouse=True)
def domashnyaya_papka_vremennaya(tmp_path, monkeypatch):
    """Тесты не трогают живое ~/.local/state и ~/.local/share (находка r14: main(--json) писал настоящий zhdet-proverok.json)."""
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))


REMLAB = '/home/pakar/igor/remlab'
BUSY = ['● Правлю тест', '✢ Manifesting… (3m 4s · ↓ 3.6k tokens)', '❯ ', '  ⏵⏵ accept edits on (shift+tab to cycle) · esc to interrupt']
IDLE = ['● Готово, сдал', '✻ Cooked for 21s · done {t}', '❯ ', '  ⏵⏵ auto mode on (shift+tab to cycle)']


def okno(s, n, tail, z='', cwd=REMLAB, i='@1', zm=''):
    return f'@@@W|{s}|{n}|{i}|{cwd}\n' + '\n'.join(tail) + f'\n@@@Z\n{z}\n@@@M\n{zm}\n'


def vyvod(now, *okna):
    return f'@@@NOW {now}\n' + ''.join(okna)


def prostoj(t):
    return [x.format(t=t) for x in IDLE]


# ───────────── состояние окна ─────────────
def test_zanyat_po_esc_i_po_taimeru():
    assert O.sostoyanie(BUSY, '18:05')[0] == 'zanyat'
    assert O.sostoyanie(['✢ Manifesting… (3m 4s · ↓ 1k tokens)', '❯ '], '18:05')[0] == 'zanyat'
    assert O.sostoyanie(['✢ Cooking… (45s · ↓ 1k tokens)', '❯ '], '18:05')[0] == 'zanyat'


@pytest.mark.parametrize('done, now, mins', [('5:40 PM', '18:05', 25), ('12:10 AM', '00:30', 20), ('11:50 PM', '00:05', 15), ('6:05 PM', '18:05', 0)])
def test_prostoj_po_vremeni_done_i_chasam_mashiny(done, now, mins):
    vid, m, _ = O.sostoyanie(prostoj(done), now)
    assert vid == 'prostoj' and m == mins


def test_zanyat_tolko_po_esc_bez_taimera():
    assert O.sostoyanie(['✻ Cooked for 5s · done 3:00 PM', '❯ ', '  ⏵⏵ accept edits on (shift+tab to cycle) · esc to interrupt'], '18:05')[0] == 'zanyat'


def test_busy_pobezhdaet_staroe_done_vyshe():
    tail = ['✻ Cooked for 5s · done 3:00 PM', '● Беру следующую'] + BUSY
    assert O.sostoyanie(tail, '18:05')[0] == 'zanyat'


def test_vstavka_dialog_obolochka_zhdet():
    assert O.sostoyanie(['❯ [Pasted text #1 +20 lines]'], '18:05')[0] == 'vstavka'
    assert O.sostoyanie(['Do you want to proceed?', '❯ 1. Yes', 'Esc to cancel'], '18:05')[0] == 'dialog'
    assert O.sostoyanie(['common@router:~/x$'], '18:05')[0] == 'zakryt'
    assert O.sostoyanie(['● Task still running in background', '❯ '], '18:05') == ('zhdet', None, '● Task still running in background')


def test_slovo_Waiting_v_tekste_ne_delaet_okno_zanyatym():
    tail = ['● Waiting for CI is not needed now', '✻ Cooked for 2s · done 5:00 PM', '❯ ']
    assert O.sostoyanie(tail, '18:20') == ('prostoj', 80, '● Waiting for CI is not needed now')


# ───────────── выбор окон ─────────────
def test_tolko_okna_remlab():
    out = vyvod('18:05',
                okno('work', 'remlab-a8', BUSY, i='@1'), okno('work', 'remlab-a5w1', BUSY, i='@2'), okno('work', 'claude', BUSY, i='@3'),
                okno('work', 'mc', BUSY, i='@4'), okno('tg-remlab', 'claude', BUSY, i='@5'), okno('рабочие', 'r13', BUSY, i='@6'),
                okno('рабочие', 'sovetnik-remlab', BUSY, i='@7'), okno('рабочие', 'r99', BUSY, cwd='/home/common/engine-perf', i='@8'),
                okno('common', 'remlab-c1', BUSY, i='@9'), okno('common', 'tg-remlab', BUSY, i='@10'))
    imena = sorted(s['okno'] for s in O.sobrat('x', out))
    assert imena == ['common:remlab-c1', 'work:remlab-a5w1', 'work:remlab-a8', 'рабочие:r13']


def test_z_iz_brifa_i_napravlenie(tmp_path, monkeypatch):
    reestr = tmp_path / 'zadachi.tsv'
    reestr.write_text('Z177\tПроцесс\tx\t0\ty\tz\tw\tq\t3\nZ166\tП\tx\t0\ty\tz\tw\tq\t1\nZ5\tП\tx\t0\ty\tz\tw\tq\t\n', encoding='utf-8')
    monkeypatch.setattr(O, 'ZADACHI', (str(reestr),))
    out = vyvod('18:05', okno('work', 'remlab-a8', prostoj('5:40 PM'), z='[рабочий a8 algor] Z177'), okno('work', 'remlab-a9', prostoj('5:40 PM'), z='[рабочий a9 algor] Z5'),
                okno('work', 'remlab-a1', prostoj('5:40 PM'), z='[рабочий a1 algor] Z999'), okno('work', 'remlab-a2', prostoj('5:40 PM')))
    s = {x['okno']: x for x in O.sobrat('algor', out)}
    assert (s['work:remlab-a8']['z'], s['work:remlab-a8']['napravlenie']) == ('Z177', '3')
    assert s['work:remlab-a9']['napravlenie'] is None and s['work:remlab-a1']['napravlenie'] is None and s['work:remlab-a2']['z'] == ''


# ───────────── адресат и рассылка ─────────────
VED = {'1': ('router', 'рабочие:r13'), '3': ('common', 'common:remlab-c2'), '2': ('algor', 'work:remlab-a2')}


def stroka(mashina='algor', okno_='work:remlab-a8', mins=25, n='3', z='Z177', vid='prostoj'):
    return dict(mashina=mashina, okno=okno_, vid=vid, minuty=mins, last='', z=z, napravlenie=n)


def test_adresat_rabochego_vedushchego_i_neizvestnogo():
    assert O.adresat(stroka(), VED) == ('3', 'common', 'common:remlab-c2')
    assert O.adresat(stroka('algor', 'work:remlab-a2', n=None, z=''), VED) == ('2', 'algor', 'work:remlab-a2')       # ведущий сам: строка ему же
    assert O.adresat(stroka(n=None), VED) is None
    assert O.adresat(stroka(n='9'), VED) is None


def test_prostoi_porog_5_min():
    ss = [stroka(mins=4), stroka(okno_='a', mins=5), stroka(okno_='b', mins=45), stroka(okno_='c', vid='zanyat', mins=None), stroka(okno_='d', vid='zhdet', mins=None)]
    assert sorted(s['okno'] for s in O.prostoi(ss)) == ['a', 'b']


def test_razoslat_ne_chashche_20_min_i_tolko_uspeshnye(tmp_path, monkeypatch):
    monkeypatch.setattr(O, 'STATE', str(tmp_path / 'st.json'))
    vyzovy = []

    def zapusk(m, kom, vhod):
        vyzovy.append((m, kom))
        return 0

    s = stroka()
    t0 = 1_000_000.0
    assert O.razoslat([s], VED, zapusk, t0)[0][2] == 'отправлено'
    assert len(vyzovy) == 1 and vyzovy[0][0] == 'common' and 'remlab-c2' in vyzovy[0][1] and 'work:remlab-a8' in vyzovy[0][1] and '25 мин' in vyzovy[0][1]
    assert O.razoslat([s], VED, zapusk, t0 + 19 * 60)[0][2] == 'недавно пинали' and len(vyzovy) == 1
    assert O.razoslat([s], VED, zapusk, t0 + 21 * 60)[0][2] == 'отправлено' and len(vyzovy) == 2


def test_razoslat_nedoshlo_ne_zapominaetsya_i_neizvestnyj_vedushchij(tmp_path, monkeypatch):
    monkeypatch.setattr(O, 'STATE', str(tmp_path / 'st.json'))
    vyzovy = []

    def plokho(m, kom, vhod):
        vyzovy.append(m)
        return 4

    s = stroka()
    assert O.razoslat([s], VED, plokho, 1e6)[0][2] == 'не дошло (код 4)'
    assert O.razoslat([s], VED, plokho, 1e6 + 60)[0][2] == 'не дошло (код 4)' and len(vyzovy) == 2     # повтор сразу: прошлая не дошла
    assert O.razoslat([stroka(n=None)], VED, plokho, 1e6)[0][2] == 'ведущий не определён' and len(vyzovy) == 2


def test_tekst_pinka_rabochemu_i_vedushchemu_samomu():
    adr = ('3', 'common', 'common:remlab-c2')
    assert 'algor work:remlab-a8 (Z177) стоит 25 мин' in O.tekst_pinka(stroka(), adr)
    sam = stroka('common', 'common:remlab-c2', 40, z='')
    assert 'твоё окно' in O.tekst_pinka(sam, ('3', 'common', 'common:remlab-c2')) and '40 мин' in O.tekst_pinka(sam, ('3', 'common', 'common:remlab-c2'))


# ───────────── опрос машин ─────────────
def test_mashina_ne_otvetila_zapis_ob_oshibke_a_ostalnye_idut():
    def zapusk(m, kom, vhod):
        if m == 'algor':
            return 20, ''
        return 0, vyvod('18:05', okno('common' if m == 'common' else 'work', 'remlab-c1', BUSY))

    stroki, oshibki = O.opros(zapusk)
    assert len(oshibki) == 1 and oshibki[0].startswith('algor: не опрошена (код 20)') and 'НЕТ' in oshibki[0]
    assert {s['mashina'] for s in stroki} == {'router', 'common', 'pakardev'}


def test_pustoj_otvet_bez_NOW_tozhe_oshibka():
    stroki, oshibki = O.opros(lambda m, k, v: (0, ''))
    assert stroki == [] and len(oshibki) == 4


def test_pechat_svodka_okno_vedushchij_minuty():
    ss = [stroka(), stroka('router', 'рабочие:r4', 3, n='1', vid='prostoj', z='Z180'), stroka('algor', 'work:remlab-a1', None, vid='zanyat', n=None, z='')]
    itogi = [(ss[0], ('3', 'common', 'common:remlab-c2'), 'отправлено'), (stroka(okno_='work:remlab-a9', mins=12, n=None, z=''), None, 'ведущий не определён')]
    vyv = []
    O.pechat(ss, ['algor: не опрошена (код 20) — окон этой машины в таблице НЕТ'], itogi, vyv.append)
    t = '\n'.join(vyv)
    assert 'Окон remlab 3: router 1 · algor 2 · common 0 · pakardev 0' in t
    assert '❗ algor: не опрошена (код 20)' in t
    assert '❗ algor work:remlab-a8 (Z177) → №3 common:remlab-c2 → 25 мин → отправлено' in t
    assert '❗ algor work:remlab-a9 → ведущий не определён → 12 мин → ведущий не определён' in t


# ───────────── команда строки в окно — с подставным tmux ─────────────
FAKE_TMUX = '''#!/bin/bash
echo "$*" >> "$TMUX_LOG"
case "$1" in
  list-panes) printf '%s\\n' "$FAKE_OKNA" ;;
  capture-pane) printf '%s\\n' "$FAKE_PANE" ;;
esac
exit 0
'''


@pytest.fixture()
def fake_tmux(tmp_path):
    p = tmp_path / 'tmux'
    p.write_text(FAKE_TMUX, encoding='utf-8')
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return dict(PATH=f'{tmp_path}:{os.environ["PATH"]}', TMUX_LOG=str(tmp_path / 'tmux.log'), tmp=tmp_path)


def vypolnit(fake, kom, okna='work:remlab-a8', pane='❯ '):
    env = dict(os.environ, PATH=fake['PATH'], TMUX_LOG=fake['TMUX_LOG'], FAKE_OKNA=okna, FAKE_PANE=pane)
    return subprocess.run(['bash', '-c', kom], capture_output=True, text=True, env=env).returncode


def test_komanda_pinka_net_okna_dialog_i_uspeh(fake_tmux):
    log = fake_tmux['tmp'] / 'tmux.log'
    kom = O.komanda_pinka('work:remlab-a8', 'проверка: стоишь 25 мин; не «ломай»')
    assert vypolnit(fake_tmux, kom, okna='work:remlab-a1') == 4 and 'send-keys' not in log.read_text(encoding='utf-8')
    assert vypolnit(fake_tmux, kom, pane='Do you want to?\nEnter to confirm') == 3 and 'send-keys' not in log.read_text(encoding='utf-8')
    assert vypolnit(fake_tmux, kom) == 0
    t = log.read_text(encoding='utf-8')
    assert 'send-keys -t work:remlab-a8 -l проверка: стоишь 25 мин; не «ломай»' in t and 'send-keys -t work:remlab-a8 Enter' in t


def test_snippet_zapros_vseh_okon_s_cwd_i_briefom():
    assert 'list-windows -a' in O.SNIPPET and 'pane_current_path' in O.SNIPPET and 'рабочий' in O.SNIPPET and '@@@NOW' in O.SNIPPET


def test_z_iz_chastogo_upominaniya_kogda_brifa_net_v_prokrutke(tmp_path, monkeypatch):
    monkeypatch.setattr(O, 'ZADACHI', (str(tmp_path / 'net-takogo.tsv'),))
    out = vyvod('18:05', okno('work', 'remlab-a15', prostoj('5:40 PM'), zm='     14 Z177'), okno('work', 'remlab-a3', prostoj('5:40 PM'), zm='      3 Zabc'),
                okno('work', 'remlab-a4', prostoj('5:40 PM'), z='[рабочий a4 algor] Z166', zm='  9 Z177'), okno('work', 'remlab-a9', prostoj('5:40 PM'), zm='  2 Z9999'))
    s = {x['okno']: x for x in O.sobrat('algor', out)}
    assert s['work:remlab-a15']['z'] == 'Z177' and s['work:remlab-a15']['napravlenie'] == '3'      # реестра нет — направление по таблице деления Astra
    assert s['work:remlab-a3']['z'] == '' and s['work:remlab-a9']['z'] == ''                      # мусор вместо номера — не угадываем
    assert s['work:remlab-a4']['z'] == 'Z166' and s['work:remlab-a4']['napravlenie'] == '1'       # бриф главнее упоминаний


def test_snippet_upominaniya_z_v_lyubom_registre():
    assert '@@@M' in O.SNIPPET and 'grep -oiE' in O.SNIPPET and 'tr z Z' in O.SNIPPET


def test_pomoshchnik_vedushchego_pinaetsya_cherez_ego_vedushchego():
    ved = {'7': ('algor', 'work:remlab-a5'), '2': ('algor', 'work:remlab-a2')}
    s = dict(mashina='algor', okno='work:remlab-a5w2', napravlenie=None)
    assert O.adresat(s, ved) == ('7', 'algor', 'work:remlab-a5')
    assert O.adresat(dict(mashina='router', okno='work:remlab-a5w2', napravlenie=None), ved) is None      # чужая машина — не угадываем
    assert O.adresat(dict(mashina='algor', okno='work:remlab-a9', napravlenie=None), ved) is None


def test_napravlenie_iz_nomera_v_brife_kogda_z_net_v_reestre(tmp_path, monkeypatch):
    monkeypatch.setattr(O, 'ZADACHI', (str(tmp_path / 'net-takogo.tsv'),))
    out = vyvod('18:05', okno('work', 'remlab-a4', prostoj('5:40 PM'), z='[рабочий a4 №7 от a5] Z228'), okno('work', 'remlab-a2', prostoj('5:40 PM'), z='[рабочий a2 algor] Z9999'))
    s = {x['okno']: x for x in O.sobrat('algor', out)}
    assert s['work:remlab-a4']['z'] == 'Z228' and s['work:remlab-a4']['napravlenie'] == '7'
    assert s['work:remlab-a2']['z'] == 'Z9999' and s['work:remlab-a2']['napravlenie'] is None


def test_json_dlya_obhod_sobytie_kak_u_starogo_skripta(monkeypatch, capsys):
    out = vyvod('18:05', okno('work', 'remlab-a1', prostoj('5:40 PM')[:3] + ['  ⏵⏵ auto mode on · 1 shell · ↓ to manage']), okno('work', 'remlab-a2', BUSY, z='[рабочий a2 algor] Z1'))
    monkeypatch.setattr(O, 'MASHINY', ('algor', 'common'))
    sys.modules['napr'] = types.SimpleNamespace(zapusk=lambda m, k, v, taimaut=0: (0, out, '') if m == 'algor' else (1, '', ''))
    assert O.main(['--json']) == 0
    d = json.loads(capsys.readouterr().out)
    assert d['down'] == ['common']
    r = {x['who']: x for x in d['rows']}
    assert set(r) == {'algor remlab-a1', 'algor remlab-a2'}
    assert r['algor remlab-a1']['st'] == 'простаивает 25 мин' and r['algor remlab-a2']['st'] == 'занят'
    assert set(r['algor remlab-a1']) == {'who', 'st', 'last', 'wait', 'fon'} and r['algor remlab-a1']['wait'] is None and r['algor remlab-a2']['wait'] is None
    assert r['algor remlab-a1']['fon'] is True and r['algor remlab-a2']['fon'] is False


def test_zhdet_proverok_schitaetsya_po_odnoj_i_toj_zhe_stroke():
    s = lambda last: [dict(mashina='algor', okno='work:remlab-a1', last=last), dict(mashina='algor', okno='work:remlab-a2', last='● Правлю код')]
    st1 = s('● Жду результат prepush на cpu1')
    sost = O.zhdet_proverok(st1, {}, 1000.0)
    assert st1[0]['wait'] == 0 and st1[1]['wait'] is None and list(sost) == ['algor work:remlab-a1']      # не ждущее окно в состояние не пишем
    st2 = s('● Жду результат prepush на cpu1')
    sost = O.zhdet_proverok(st2, sost, 1000.0 + 31 * 60)
    assert st2[0]['wait'] == 31
    st3 = s('● Жду очередь heavy-slot')                                                                  # строка другая — счёт заново
    O.zhdet_proverok(st3, sost, 1000.0 + 40 * 60)
    assert st3[0]['wait'] == 0


def test_pechat_pokazyvaet_zhdet_proverok_ot_30_min():
    out = []
    a = dict(mashina='algor', okno='work:remlab-a1', vid='zanyat', minuty=None, last='● Жду prepush', z='', napravlenie=None, wait=45)
    b = dict(mashina='algor', okno='work:remlab-a2', vid='zanyat', minuty=None, last='● Жду prepush', z='', napravlenie=None, wait=29)
    O.pechat([a, b], [], [], out.append)
    txt = chr(10).join(out)
    assert 'ждёт проверок 45 мин' in txt and 'ждёт проверок 29 мин' not in txt


def test_testy_ne_pishut_v_zhivoe_sostoyanie(tmp_path):
    assert os.path.expanduser(O.WFILE).startswith(str(tmp_path)) and os.path.expanduser(O.STATE).startswith(str(tmp_path))
    assert not os.path.exists(os.path.expanduser('~/.local/state/remlab/zhdet-proverok.json'))
