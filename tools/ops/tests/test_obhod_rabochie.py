"""Z180-n17 (владелец TG 792): obhod_rabochie — обход окон remlab на четырёх машинах. Разбор окна (занят / простаивает N мин / вставка / диалог / оболочка),
выбор окон remlab, адресат строки (ведущий направления рабочего), рассылка не чаще раза в 20 мин, машина без ответа — строка ❗, а не молчаливый ноль. tmux и ssh — подставные."""
import json
import os
import re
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


def okno(s, n, tail, z='', cwd=REMLAB, i='@1', zm='', v=''):
    return f'@@@W|{s}|{n}|{i}|{cwd}\n' + '\n'.join(tail) + f'\n@@@Z\n{z}\n@@@M\n{zm}\n@@@V\n{v}\n'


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
    assert 'pakardev 0 · свободно 1 (простой от 5 мин)' in t      # из таблицы только a8 (25 мин); r4 3 мин и занятое не в счёте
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
    sl = tmp_path / 'sleep'      # паузы в командах (sleep 2) в тестах не ждём
    sl.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    sl.chmod(sl.stat().st_mode | stat.S_IEXEC)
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
    assert 'send-keys -t work:remlab-a8 -l -- проверка: стоишь 25 мин; не «ломай»' in t and 'send-keys -t work:remlab-a8 Enter' in t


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


# ───────────── Z180-n27: ведущий окна из живых источников (шапка → Z → ХОД) ─────────────
VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}

# строки ХОД как они есть (формат — «ведущий → рабочие · текст», время с «[]» и без, номер сообщения, №K после окна) → кого и чьим учеником записываем
HOD_STROKI = [
    ('19:00 c2 → a8, a14, a11, a10, c1 …', {'a8': '3', 'a14': '3', 'a11': '3', 'a10': '3'}),                  # c1 — сам ведущий, в ученики не идёт
    ('19:50 c2 → d1, a14, a16 · очередь выдана', {'d1': '3', 'a14': '3', 'a16': '3'}),
    ('19:55 c2 → a11, a8, a16 · решение директора по отметкам принято', {'a11': '3', 'a8': '3', 'a16': '3'}),
    ('19:46 c2 → директору, c3 · базу для d1 поднимать НЕ нужно: d1 держит свою', {}),                         # адресное слово пропущено, c3 — ведущий, d1 после «·» — текст
    ('19:51 c2 → директору · a11 не стоял: сделал защиту', {}),                                                 # «·» обрывает список
    ('19:47 c2 → директору, a14, ведущим, a16 · итог', {'a14': '3', 'a16': '3'}),                               # адресные слова не рвут список
    ('[19:57] №90 · c2 → a14 · n17 готово', {'a14': '3'}),                                                      # номер сообщения перед ведущим
    ('[19:43] c1 №4 → r13 №1, r14: n18б уже внутри пакета C', {}),                                    # ведущий шлёт ведущему r13 №1 — рассылка; r14 ему не ученик (1ч, r14: ложное «r14 → №4»)
    ('[19:52] c1 №4 → c3 №6, a5 №7, c2 №3: порядок очередей изменён', {}),                                     # одни ведущие
    ('19:31 c1 → a1: принято в очередь', {'a1': '4'}),
    ('19:20 a5 №7 → a9, a12, a3 · очередь на вечер', {'a9': '7', 'a12': '7', 'a3': '7'}),
    ('19:21 a5 №7 → a5w1, a5w2 · помощники', {'a5w1': '7', 'a5w2': '7'}),
    ('19:30 a2 → a7, a13, c4 · разбор', {'a7': '2', 'a13': '2', 'c4': '2'}),
    ('[19:30] №5 r12 → a4 · проверь тур', {'a4': '5'}),                                                         # «№5» перед окном — номер направления
    ('19:33 c2 → a8 и a14 готово', {'a8': '3', 'a14': '3'}),
    ('19:34 c2 → a14-n59 ветка не окно', {}),
    ('[19:56] №5 r12 → директору: ❓498 принято', {}),
    ('19:51 a5 №7 → директору: a9 запущена (esc-статус работает)', {}),                                         # после «:» — текст
    ('[19:35] c3 №6 → хозяевам папок на cpu1 (a7, c4, a2, a4)', {}),                                           # постороннее слово — стоп
    ('19:42 a8 → c2: n56 цикл 2 читающая приёмка готова', {'a8': '3'}),                                         # n30: слева рабочий, справа один ведущий — ученик слева
    ('[19:51] a11 → a14: подключи otmetkaDopusk', {}),                                                          # справа не ведущий
    ('[19:54] №90 · c4 → a2 · n17 НОЖКИ ЦВЕТОМ С ФОТО', {'c4': '2'}),                                           # №90 — номер сообщения
    ('[19:54] a1 → c1, c2 · cpu1 свободно 14 ГБ', {}),                                                          # два разных ведущих — неясно, пропускаем
    ('19:42 a9 №7 для a5 Z264 готово: файл', {'a9': '7'}),                                                      # n30: «для aM»
    ('19:36 a5w1 №7 для a5 Z250 готово: файл', {'a5w1': '7'}),
    ('[19:51] a1 → c2 · Z177-n86е К ВЛИВАНИЮ', {'a1': '3'}),
    ('19:55 a8 → c2, a5: Z177-n59к принято в очередь', {}),                                                     # c2 и a5 — два ведущих
    ('19:56 a8 → директору, c2: готово', {'a8': '3'}),                                                          # адресное слово не мешает
    ('19:57 a11 → a14, c2 №3: готово', {'a11': '3'}),                                                           # рабочий в списке не мешает, ведущий один
    ('19:58 c4 → a2-n17 ветка', {}),                                                                            # ветка — не окно
    ('19:59 a5 №7 для a2 готово', {}),                                                                          # слева ведущий — не ученик
    ('   19:43 a9 №7 для a5 Z265 готово  ', {'a9': '7'}),                                                       # пробелы по краям строки
    ('Tue 29.12 19:37 [a3 №7 для a5 Z257 готово] (чтение + сухой)', {'a3': '7'}),                              # живой вид у a3: день, дата и «[» перед окном
    ('Tue 29.12 19:37 [a3 №7 для a14 Z257 готово]', {}),
    ('19:00 a5w1 → a5 · сдала Z250', {'a5w1': '7'}),                                                          # помощник слева стрелкой
    ('19:59 a9 для a5-n3 ветка', {}),                                                                           # ветка — не окно
    ('19:59 a9 для директора', {}),                                                                           # справа не окно
    ('19:59 a9 для a14 готово', {}),                                                                            # справа не ведущий
    ('просто текст без стрелки c2 → a8', {}),
]


@pytest.mark.parametrize('stroka_hod, ozhidanie', HOD_STROKI)
def test_ucheniki_iz_hod_kazhdaya_stroka(stroka_hod, ozhidanie):
    assert O.ucheniki_iz_hod(stroka_hod, VED7) == ozhidanie


def test_ucheniki_iz_hod_pozdnee_upominanie_pobezhdaet():
    t = '19:00 c2 → a14, a8 · раз\n19:30 c1 → a14 · два\n19:40 a2 → a8 · три\n[19:50] a5 №7 → a14\n'
    assert O.ucheniki_iz_hod(t, VED7) == {'a14': '7', 'a8': '2'}
    assert O.ucheniki_iz_hod('19:30 c1 → a14\n19:00 c2 → a14\n', VED7) == {'a14': '3'}      # по порядку строк в файле, не по цифрам времени (ночью часы идут по кругу)


def test_ucheniki_iz_hod_vedushchij_ne_uchenik_dazhe_pri_upominanii():
    r = O.ucheniki_iz_hod('19:00 c2 → c1, a5, r13, r12, c3, a2, a14\n', VED7)
    assert r == {'a14': '3'}


def test_ucheniki_iz_hod_pustoj_i_net_vedushchih():
    assert O.ucheniki_iz_hod('', VED7) == {} and O.ucheniki_iz_hod(None, VED7) == {}
    assert O.ucheniki_iz_hod('19:00 c2 → a14\n', {}) == {}


def test_ucheniki_iz_hod_okno_vedushchego_bez_remlab_i_s_nim():
    ved = {'3': ('common', 'common:remlab-c2'), '1': ('router', 'рабочие:r13')}
    assert O.ucheniki_iz_hod('19:00 c2 → a1\n19:01 r13 → a2\n', ved) == {'a1': '3', 'a2': '1'}


def test_ucheniki_iz_hod_stroka_vedushchego_silnee_stroki_rabochego_v_lyubom_poryadke():
    a = '19:00 c1 → a1 · бери\n19:30 a1 → c2 · принял\n'                      # рабочий написал позже — ведущий всё равно сильнее
    b = '19:00 a1 → c2 · принял\n19:30 c1 → a1 · бери\n'
    assert O.ucheniki_iz_hod(a, VED7) == {'a1': '4'} and O.ucheniki_iz_hod(b, VED7) == {'a1': '4'}


def test_ucheniki_iz_hod_stroki_rabochego_pozdnee_pobezhdaet():
    t = '19:00 a9 №7 для a5 Z1\n19:10 a9 → c2 · Z2\n19:20 a9 №2 для a2 Z3\n'
    assert O.ucheniki_iz_hod(t, VED7) == {'a9': '2'}
    assert O.ucheniki_iz_hod('19:20 a9 №2 для a2 Z3\n19:00 a9 → c2\n', VED7) == {'a9': '3'}      # по порядку строк


def test_ucheniki_iz_hod_a9_i_c4_kak_v_zhivom_hod():
    t = ('19:42 a9 №7 для a5 Z264 готово: ~/remlab-logs/T-20261229-z264/prevyu-v-lk.md\n'
         '[20:00] №92 · c4 → a2 · КОРПУСНЫЕ С ТКАНЕВОЙ ЧАСТЬЮ — по фото\n'
         '19:56 a8 → c2, a5: принято в очередь\n19:54 c5 → c2 · ПРОШУ входы по ролям\n')
    assert O.ucheniki_iz_hod(t, VED7) == {'a9': '7', 'c4': '2', 'c5': '3'}
    hod = O.ucheniki_iz_hod(t, VED7)
    assert O.adresat(dlya_hod('work:remlab-a9'), VED7, hod) == ('7', 'algor', 'work:remlab-a5')
    assert O.adresat(dlya_hod('common:remlab-c4', mashina='common'), VED7, hod) == ('2', 'algor', 'work:remlab-a2')
    assert O.adresat(dlya_hod('work:remlab-a8'), VED7, hod) is None                                  # два ведущих — не угадываем


def dlya_hod(okno_, **kw):
    return dict(mashina=kw.pop('mashina', 'algor'), okno=okno_, vid='prostoj', minuty=25, last='', z=kw.pop('z', ''), napravlenie=kw.pop('n', None), **kw)


def test_adresat_zapasnoj_put_po_hod():
    hod = O.ucheniki_iz_hod('19:00 c2 → a8, a14, a10, a11\n19:01 c1 → a1\n19:02 a2 → a7, a13, c4\n19:03 r12 → a4\n19:04 a5 №7 → a3, a9, a12\n', VED7)
    assert O.adresat(dlya_hod('work:remlab-a14'), VED7, hod) == ('3', 'common', 'common:remlab-c2')
    assert O.adresat(dlya_hod('work:remlab-a1'), VED7, hod) == ('4', 'common', 'common:remlab-c1')
    assert O.adresat(dlya_hod('work:remlab-a13'), VED7, hod) == ('2', 'algor', 'work:remlab-a2')
    assert O.adresat(dlya_hod('work:remlab-a4'), VED7, hod) == ('5', 'router', 'рабочие:r12')
    assert O.adresat(dlya_hod('work:remlab-a3'), VED7, hod) == ('7', 'algor', 'work:remlab-a5')
    assert O.adresat(dlya_hod('common:remlab-a10'), VED7, hod) == ('3', 'common', 'common:remlab-c2')       # окно на другой машине: ведущий тот же
    assert O.adresat(dlya_hod('work:remlab-a99'), VED7, hod) is None
    assert O.adresat(dlya_hod('work:remlab-a14'), VED7) is None and O.adresat(dlya_hod('work:remlab-a14'), VED7, {}) is None


def test_adresat_hod_ne_sil_nee_reestra_pomoshchnika_i_samogo_vedushchego():
    hod = {'a14': '2', 'a5w1': '2', 'a2': '1'}
    assert O.adresat(dlya_hod('work:remlab-a14', n='3'), VED7, hod)[0] == '2'                                  # ХОД ведущего (прямое назначение) сильнее реестра Z → направление (r14, a13)
    assert O.adresat(dlya_hod('work:remlab-a14', n='3'), VED7, {})[0] == '3'                                   # без ХОД — реестр
    assert O.adresat(dlya_hod('work:remlab-a5w1'), VED7, hod)[0] == '7'                                        # помощник — ведущему по имени
    assert O.adresat(dlya_hod('work:remlab-a2'), VED7, hod)[0] == '2'                                          # окно само ведущее — строка ему
    assert O.adresat(dlya_hod('work:remlab-a14'), VED7, {'a14': '9'}) is None                                  # направления нет среди ведущих — не угадываем


def test_shapka_ot_aM_silnee_hod_i_reestra():
    out = vyvod('18:05', okno('work', 'remlab-a14', prostoj('5:40 PM'), z='[рабочий a14 №3 от c2] Z177'), okno('work', 'remlab-a3', prostoj('5:40 PM'), z='[рабочий a3 №7 от a5] Z228'),
                okno('work', 'remlab-a9', prostoj('5:40 PM'), z='[рабочий a9 algor] Z9999'))
    s = {x['okno']: x for x in O.sobrat('algor', out)}
    assert s['work:remlab-a14']['ot'] == 'c2' and s['work:remlab-a3']['ot'] == 'a5' and s['work:remlab-a9']['ot'] is None
    hod = {'a3': '3', 'a14': '1', 'a9': '4'}                                                                   # ХОД спорит с шапкой — выигрывает шапка
    assert O.adresat(s['work:remlab-a14'], VED7, hod) == ('3', 'common', 'common:remlab-c2')
    assert O.adresat(s['work:remlab-a3'], VED7, hod) == ('7', 'algor', 'work:remlab-a5')
    assert O.adresat(s['work:remlab-a9'], VED7, hod) == ('4', 'common', 'common:remlab-c1')                    # шапки «от» нет — ХОД
    reestr = dict(s['work:remlab-a3'], napravlenie='1')                                                        # реестр говорит 1, шапка — a5: шапка (1) сильнее Z (2)
    assert O.adresat(reestr, VED7, hod) == ('7', 'algor', 'work:remlab-a5')


def test_shapka_vedushchij_nomer_iz_soobshcheniya_vedushchego():
    out = vyvod('18:05', okno('work', 'remlab-a11', prostoj('5:40 PM'), v='[ведущий №3 c2]'), okno('work', 'remlab-a12', prostoj('5:40 PM'), v=''))
    assert '@@@V' in O.SNIPPET and "grep -o '\\[ведущий №" in O.SNIPPET
    s = {x['okno']: x for x in O.sobrat('algor', out)}
    assert s['work:remlab-a11']['vedN'] == '3' and s['work:remlab-a12']['vedN'] is None
    assert O.adresat(s['work:remlab-a11'], VED7, {'a11': '4'}) == ('3', 'common', 'common:remlab-c2')
    assert O.adresat(dlya_hod('work:remlab-a11', vedN='9'), VED7, {'a11': '4'})[0] == '4'                    # №K не из ведущих — не берём, идём дальше по источникам


def test_ot_aM_ne_ves_tekst_i_ne_vetka():
    assert O.OT_VEDUSHCHEGO.search('a4 №7 от a5').group(1) == 'a5'
    assert O.OT_VEDUSHCHEGO.search('a4 №7 от remlab-c2').group(1) == 'c2'
    assert O.OT_VEDUSHCHEGO.search('a4 №7 от a5w1').group(1) == 'a5w1'
    assert O.OT_VEDUSHCHEGO.search('a4 algor') is None and O.OT_VEDUSHCHEGO.search('a4 от a5-n3') is None


def test_razoslat_pinaet_po_hod_a_bez_hod_pishet_ne_opredelen(tmp_path, monkeypatch):
    monkeypatch.setattr(O, 'STATE', str(tmp_path / 'st.json'))
    vyzovy = []

    def zapusk(m, kom, vhod):
        vyzovy.append((m, kom))
        return 0

    s = dlya_hod('work:remlab-a14', z='')
    assert O.razoslat([s], VED7, zapusk, 1e6)[0][2] == 'ведущий не определён' and vyzovy == []
    r = O.razoslat([s], VED7, zapusk, 1e6, hod={'a14': '3'})[0]
    assert r[1] == ('3', 'common', 'common:remlab-c2') and r[2] == 'отправлено' and vyzovy[0][0] == 'common' and 'remlab-c2' in vyzovy[0][1]


def test_chitat_hod_nedostupen_ne_padaet():
    assert O.chitat_hod(lambda m, k, v: (0, '19:00 c2 → a14\n')) == '19:00 c2 → a14\n'
    assert O.chitat_hod(lambda m, k, v: (20, '')) == '' and O.chitat_hod(lambda m, k, v: (1, 'мусор')) == ''
    assert O.chitat_hod(lambda m, k, v: (0, None)) == ''

    def upal(m, k, v):
        raise OSError('нет связи')

    assert O.chitat_hod(upal) == ''
    vyz = []
    O.chitat_hod(lambda m, k, v: vyz.append((m, k)) or (0, ''))
    assert vyz == [('pakardev', 'tail -n 1500 ~/remlab-logs/T-20261225-proverka/hod.txt')]


def _main_bez_pinkov(tmp_path, monkeypatch, capsys, hod_otvet):
    monkeypatch.setattr(O, 'mesto_mashin_obhoda', lambda *a, **k: None)      # Z180-ochered-s19: df по машинам здесь не при чём (считаем обращения к pakardev) — свой тест ниже
    monkeypatch.setattr(O, 'MASHINY', ('algor',))
    monkeypatch.setattr(O, 'STATE', str(tmp_path / 'st.json'))
    monkeypatch.setattr(O, 'WFILE', str(tmp_path / 'zh.json'))
    monkeypatch.setattr(O, 'ZADACHI', (str(tmp_path / 'net.tsv'),))
    monkeypatch.setattr(O, 'vedushchie', lambda put=None: VED7)
    monkeypatch.setattr(O, 'modul_sbornoj', lambda: types.SimpleNamespace(sbornaya_obhoda=lambda *a, **k: (None, None), pechat_adresatov=lambda r: []))      # Z180-f3: сигнал заливки читает свой файл на pakardev — здесь считаем только запросы ХОД
    out = vyvod('18:05', okno('work', 'remlab-a14', prostoj('5:40 PM')), okno('work', 'remlab-a8', prostoj('5:40 PM')), okno('work', 'remlab-a2', prostoj('5:40 PM')))
    calls = []

    def zapusk(m, k, v='', taimaut=0):
        calls.append(m)
        return (0, out, '') if m == 'algor' else hod_otvet

    sys.modules['napr'] = types.SimpleNamespace(zapusk=zapusk)
    assert O.main(['--bez-pinkov']) == 0
    return capsys.readouterr().out, calls


def test_main_hod_odin_raz_za_obhod_i_tablica(tmp_path, monkeypatch, capsys):
    txt, calls = _main_bez_pinkov(tmp_path, monkeypatch, capsys, (0, '19:00 c2 → a14, a8 · очередь\n19:10 c1 → a8\n', ''))
    assert calls.count('pakardev') == 1
    assert 'algor work:remlab-a14 → №3 common:remlab-c2 → 25 мин' in txt and 'algor work:remlab-a8 → №4 common:remlab-c1 → 25 мин' in txt
    assert 'algor work:remlab-a2 → №2 work:remlab-a2 → 25 мин' in txt                                          # окно ведущего — строка ему самому


def test_main_hod_nedostupen_obhod_ne_padaet(tmp_path, monkeypatch, capsys):
    txt, calls = _main_bez_pinkov(tmp_path, monkeypatch, capsys, (20, '', 'нет связи'))
    assert 'algor work:remlab-a14 → ведущий не определён' in txt and 'algor work:remlab-a8 → ведущий не определён' in txt
    assert 'work:remlab-a2 → №2' in txt


def test_main_pechataet_stroku_mesto_df_v_kazhdyj_obhod_i_suho_ne_pishet(tmp_path, monkeypatch, capsys):
    """Z180-ochered-s19: в каждый обход — «место: …»; проба --bez-pinkov читает df по-настоящему (подставной транспорт), но состояния не пишет."""
    monkeypatch.setattr(O, 'MASHINY', ('algor',))
    monkeypatch.setattr(O, 'STATE', str(tmp_path / 'st.json'))
    monkeypatch.setattr(O, 'WFILE', str(tmp_path / 'zh.json'))
    monkeypatch.setattr(O, 'modul_sbornoj', lambda: types.SimpleNamespace(sbornaya_obhoda=lambda *a, **k: (None, None), pechat_adresatov=lambda r: []))
    df = '@@@ /\n/dev/sda1 100000000 99000000 1500000 99% /\n'
    calls = []

    def zapusk(m, k, v='', taimaut=0):
        calls.append((m, taimaut))
        return (0, df, '') if 'df -Pk' in k else (0, vyvod('18:05', okno('work', 'remlab-a14', BUSY)), '')
    sys.modules['napr'] = types.SimpleNamespace(zapusk=zapusk)
    assert O.main(['--bez-pinkov']) == 0
    txt = capsys.readouterr().out
    assert 'место: router 1.4 ❗❗ · common 1.4 ❗❗ · algor 1.4 ❗❗ · pakardev / 1.4 ❗❗' in txt      # 1 500 000 КБ = 1,43 ГБ; строка в сухом режиме печатается
    assert any(t == 4 for m, t in calls if m == 'router')      # df — с таймаутом 4 с
    st = tmp_path / 'st.json'
    assert 'mesto-zamer' not in (st.read_text(encoding='utf-8') if st.exists() else '')      # сухой режим замер в состояние не пишет (память о ведущих — прежнее исключение)


def test_main_hod_ne_zaprashivaetsya_esli_nikto_ne_stoit(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(O, 'mesto_mashin_obhoda', lambda *a, **k: None)      # Z180-ochered-s19: см. _main_bez_pinkov
    monkeypatch.setattr(O, 'MASHINY', ('algor',))
    monkeypatch.setattr(O, 'STATE', str(tmp_path / 'st.json'))
    monkeypatch.setattr(O, 'WFILE', str(tmp_path / 'zh.json'))
    monkeypatch.setattr(O, 'modul_sbornoj', lambda: types.SimpleNamespace(sbornaya_obhoda=lambda *a, **k: (None, None), pechat_adresatov=lambda r: []))
    calls = []
    sys.modules['napr'] = types.SimpleNamespace(zapusk=lambda m, k, v='', taimaut=0: calls.append(m) or (0, vyvod('18:05', okno('work', 'remlab-a14', BUSY)), ''))
    assert O.main(['--bez-pinkov']) == 0 and calls == ['algor']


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


# ───────────── Z180-n32: нет места на машине — не простой рабочих ─────────────
KVOTA = ["● Пишу файл", "  ⎿  Error: Disk quota exceeded", "✻ Cooked for 9s · done 5:40 PM", "❯ ", "  ⏵⏵ auto mode on (shift+tab to cycle)"]


def test_mesto_vmesto_prostoya_i_minuty_sohranyayutsya():
    assert O.sostoyanie(KVOTA, "18:05") == ("mesto", 25, "● Пишу файл")
    assert O.sostoyanie([x.replace("Disk quota exceeded", "No space left on device") for x in KVOTA], "18:05")[0] == "mesto"
    assert O.sostoyanie(prostoj("5:40 PM"), "18:05")[0] == "prostoj"      # без ошибки — обычный простой


def test_mesto_zanyatomu_oknu_ne_meshaet():
    assert O.sostoyanie(KVOTA + ["✢ Manifesting… (3m 4s · ↓ 3.6k tokens)"], "18:05")[0] == "zanyat"


def test_mesto_ne_rassylaetsya_vedushchim_i_pechataetsya_odnoj_strokoj_na_mashinu():
    ss = [stroka(okno_="work:remlab-a1", vid="mesto", mins=25), stroka(okno_="work:remlab-a2", vid="mesto", mins=30), stroka(okno_="work:remlab-a3", mins=40)]
    assert [s["okno"] for s in O.prostoi(ss)] == ["work:remlab-a3"]
    out = []
    O.pechat(ss, [], [], out.append)
    strs = [x for x in out if x.startswith("❗ МЕСТО")]
    assert len(strs) == 1 and "algor" in strs[0] and "ведущим строки не шлю" in strs[0] and "2 шт." in strs[0]


def test_du_bolshe_800_mb_dayet_stroku_a_menshe_net():
    ss = [stroka(okno_="work:remlab-a3", mins=1)]
    out = []
    O.pechat(ss, [], [], out.append, du={"algor": (1203, "/tmp/claude-1000"), "common": (800, "/tmp/claude-1001"), "router": (12, "/tmp/claude-1000")})
    strs = [x for x in out if x.startswith("❗ МЕСТО")]
    assert len(strs) == 1 and "algor" in strs[0] and "1203 МБ" in strs[0]      # ровно 800 — не тревога


def test_opros_du_tolko_u_nuzhnyh_mashin_i_marker_ne_lomaet_razbor():
    zapuski = []
    def zv(m, kom, vhod):
        zapuski.append((m, "@@@DU" in vhod))
        return 0, "@@@NOW 18:05\n@@@DU 950 /tmp/claude-1000\n" + okno("work", "remlab-a1", KVOTA)
    du = {}
    stroki, oshibki = O.opros(zv, ("algor",), du)
    assert dict(zapuski)["algor"] is True and dict(zapuski)["router"] is False
    assert du == {"algor": (950, "/tmp/claude-1000")} and oshibki == []
    assert [s["vid"] for s in stroki if s["mashina"] == "algor"] == ["mesto"]


def test_json_dlya_sobytie_mesto_vidno_kak_prostoj_s_pometkoj(monkeypatch, capsys):
    out = vyvod("18:05", okno("work", "remlab-a1", KVOTA))
    monkeypatch.setattr(O, "MASHINY", ("algor",))
    sys.modules["napr"] = types.SimpleNamespace(zapusk=lambda m, k, v, taimaut=0: (0, out, ""))
    assert O.main(["--json"]) == 0
    r = json.loads(capsys.readouterr().out)["rows"][0]
    assert r["st"] == "простаивает 25 мин — НЕТ МЕСТА (Disk quota exceeded)"


def test_du_meryaetsya_raz_v_15_min_i_mezhdu_zameramy_beretsya_staroe(monkeypatch, capsys):
    otvety = []
    def zv(m, kom, vhod):
        if kom == "bash -s":      # запрос ХОД идёт отдельной командой — его не считаем
            otvety.append("@@@DU" in vhod)
        return 0, "@@@NOW 18:05\n" + ("@@@DU 1500 /tmp/claude-1000\n" if "@@@DU" in vhod else "") + okno("work", "remlab-a1", prostoj("5:40 PM"))
    monkeypatch.setattr(O, "MASHINY", ("algor",))
    sys.modules["napr"] = types.SimpleNamespace(zapusk=lambda m, k, v, taimaut=0: zv(m, k, v) + ("",))
    assert O.main(["--json"]) == 0      # живой замер пишет состояние (сухие режимы — нет, см. следующий тест)
    assert O.main(["--bez-pinkov"]) == 0
    assert otvety == [True, False]      # второй обход через секунды — du не мерим
    teksty = capsys.readouterr().out
    assert teksty.count("1500 МБ") == 1      # но прошлое значение в сводке остаётся


def test_suhoj_rezhim_du_mb_ne_pishetsya_v_sostoyanie_i_zhivoj_zamer_ne_sbivaetsya(tmp_path, monkeypatch, capsys):
    """Z180-f2-du-mb: --bez-pinkov мерит du, печатает, но ключи «du …»/«du-mb …» в pinki.json не пишет; следующий живой обход меряет сам."""
    otvety = []

    def zv(m, kom, vhod):
        if kom == "bash -s":
            otvety.append("@@@DU" in vhod)
        return 0, "@@@NOW 18:05\n" + ("@@@DU 1500 /tmp/claude-1000\n" if "@@@DU" in vhod else "") + okno("work", "remlab-a1", prostoj("5:40 PM"))
    monkeypatch.setattr(O, "MASHINY", ("algor",))
    monkeypatch.setattr(O, "STATE", str(tmp_path / "st.json"))
    sys.modules["napr"] = types.SimpleNamespace(zapusk=lambda m, k, v, taimaut=0: zv(m, k, v) + ("",))
    assert O.main(["--bez-pinkov"]) == 0
    assert O.main(["--bez-pinkov"]) == 0
    assert otvety == [True, True]      # состояния нет — каждая проба меряет заново
    assert capsys.readouterr().out.count("1500 МБ") == 2      # но печатает замер
    sost = json.loads((tmp_path / "st.json").read_text(encoding="utf-8")) if (tmp_path / "st.json").exists() else {}
    assert not [k for k in sost if k.startswith("du")]
    assert O.main(["--json"]) == 0      # живой обход: замер и запись
    assert otvety == [True, True, True]
    sost = json.loads((tmp_path / "st.json").read_text(encoding="utf-8"))
    assert sost["du-mb algor"][0] == 1500 and sost["du algor"] > 0
    assert O.main(["--bez-pinkov"]) == 0 and otvety[-1] is False      # свежий замер живого обхода проба читает, не мерит


@pytest.mark.parametrize("rezhim", ["--vydacha-suho", "--snimok"])
def test_drugie_suhie_rezhimy_du_mb_tozhe_ne_pishut(tmp_path, monkeypatch, capsys, rezhim):
    monkeypatch.setenv("OCHERED_DB", str(tmp_path / "o.sqlite"))
    monkeypatch.setattr(O, "MASHINY", ("algor",))
    monkeypatch.setattr(O, "STATE", str(tmp_path / "st.json"))
    monkeypatch.setattr(O, "vedushchie", lambda put=None: VED7)
    monkeypatch.setattr(O, "zapisat_snimok", lambda *a, **k: 0)
    sys.modules["napr"] = types.SimpleNamespace(zapusk=lambda m, k, v="", taimaut=0: (0, "@@@NOW 18:05\n" + ("@@@DU 1500 /tmp/claude-1000\n" if "@@@DU" in v else "") + okno("work", "remlab-a1", prostoj("5:40 PM")), "") if k == "bash -s" else (0, "", ""))
    O.main([rezhim])
    sost = json.loads((tmp_path / "st.json").read_text(encoding="utf-8")) if (tmp_path / "st.json").exists() else {}
    assert not [k for k in sost if k.startswith("du")]


def test_suhoj_rezhim_spisok_rezhimov():
    for k in ("--bez-pinkov", "--vydacha-suho", "--snimok", "--sbornaya-suho"):
        assert O.suhoj_rezhim([k]) and O.suhoj_rezhim(["--json", k])
    assert not O.suhoj_rezhim([]) and not O.suhoj_rezhim(["--json"]) and not O.suhoj_rezhim(["--suho-net"])


def test_marker_du_ne_popadaet_v_okno():
    out = "@@@NOW 18:05\n" + okno("work", "remlab-a1", KVOTA) + "@@@DU 5 /tmp/x\n"
    _, okna = O.razbor(out)
    assert okna[0]["v"] == "" and okna[0]["zm"] == "" and not any("@@@DU" in x for x in okna[0]["tail"])


def test_okno_bez_mesta_pomecheno_vosklitsatelnym_znakom_v_tablice():
    out = []
    O.pechat([stroka(okno_="work:remlab-a1", vid="mesto", mins=25)], [], [], out.append)
    assert any(x.startswith("❗ algor work:remlab-a1 —") for x in out)


def test_testy_ne_pishut_v_zhivoe_sostoyanie(tmp_path):
    assert os.path.expanduser(O.WFILE).startswith(str(tmp_path)) and os.path.expanduser(O.STATE).startswith(str(tmp_path))
    assert not os.path.exists(os.path.expanduser('~/.local/state/remlab/zhdet-proverok.json'))


def test_svobodno_ne_schitaet_zanyatyh_korotkie_i_mesto():
    ss = [stroka(mins=4), stroka(mins=5), stroka(vid='zanyat', mins=None), stroka(vid='mesto', mins=30), stroka(mins=60)]
    out = []
    O.pechat(ss, [], [], out.append)
    assert 'свободно 2 (простой от 5 мин)' in out[0]



# ───────────── Z180-n33 фаза 1: состояния окна, готовность к вводу, лестница 6/12/20, общая помеха ─────────────
def _idle(prompt='❯ ', t='5:40 PM'):
    return ['● Готово, сдал', f'✻ Cooked for 21s · done {t}', prompt, '  ⏵⏵ auto mode on (shift+tab to cycle)']


def test_sostoyanie_vvod_szhatie_sudo_i_staraya_stroka_vvoda_ne_vvod():
    assert O.sostoyanie(_idle('❯ набираю письмо'), '18:05') == ('vvod', 25, '● Готово, сдал')
    assert O.sostoyanie(['❯ старое сообщение владельца', '● Ответ', '✻ Cooked for 9s · done 5:40 PM', '❯ ', '  ⏵⏵ auto'], '18:05')[0] == 'prostoj'      # ❯ в истории — не ввод
    assert O.sostoyanie(['✻ Compacting conversation… (esc to interrupt)', '❯ '], '18:05')[0] == 'szhatie'
    assert O.sostoyanie(['● Ставлю', '[sudo] password for pakar:'] + _idle()[1:], '18:05')[0] == 'sudo'
    assert O.sostoyanie(_idle(), '18:05')[0] == 'prostoj'
    assert O.sostoyanie(['❯ старое сообщение', '● Ответ', '✻ Cooked for 9s · done 5:40 PM', '  ⏵⏵ auto mode on'], '18:05')[0] == 'prostoj'      # последняя ❯ — из истории, под ней вывод


def test_srok_fona_ostalos_proshlo_polnoch_i_net_sroka():
    assert O.srok_fona(['● Жду прогон, до 22:40'], '18:05') == 275
    assert O.srok_fona(['● Прогон идёт, срок 17:50'], '18:05') == -15
    assert O.srok_fona(['● окончание 00:10'], '23:50') == 20 and O.srok_fona(['● ETA 23:50'], '00:10') == -20
    assert O.srok_fona(['● Прогон идёт'], '18:05') is None and O.srok_fona(['● до 22:40'], 'мусор') is None


def _fon(sroka):
    return ['● Жду прогон' + sroka, '✻ Cooked for 21s · done 5:40 PM', '❯ ', '  ⏵⏵ auto mode on · 1 shell · ↓ to manage']


def test_fon_so_srokom_ne_prostoj_bez_sroka_ne_budim_srok_proshel_zavis():
    s = {x['okno']: x for x in O.sobrat('algor', vyvod('18:05', okno('work', 'remlab-a1', _fon(', до 18:30')), okno('work', 'remlab-a2', _fon('')), okno('work', 'remlab-a3', _fon(', до 17:50'))))}
    assert s['work:remlab-a1']['vid'] == 'fon' and s['work:remlab-a1']['fon_srok'] == 25
    assert s['work:remlab-a2']['vid'] == 'fon' and s['work:remlab-a2']['fon_srok'] is None
    assert s['work:remlab-a3']['vid'] == 'prostoj' and s['work:remlab-a3']['minuty'] == 15      # срок вышел 15 мин назад, а не 25 от «done»
    assert [x['okno'] for x in O.prostoi(list(s.values()))] == ['work:remlab-a3']


def test_komanda_pinka_zanyato_szhatie_i_nabran_tekst_ne_budyat(fake_tmux):
    log = fake_tmux['tmp'] / 'tmux.log'
    kom = O.komanda_pinka('work:remlab-a8', 'проверка')
    assert vypolnit(fake_tmux, kom, pane='✻ Compacting conversation… (esc to interrupt)\n❯ ') == 5
    assert vypolnit(fake_tmux, kom, pane='✢ Manifesting… (3m 4s · ↓ 3.6k tokens)\n❯ ') == 5
    assert vypolnit(fake_tmux, kom, pane='✻ Cooked for 9s · done 5:40 PM\n❯ набрано что-то') == 6
    assert vypolnit(fake_tmux, kom, pane='❯ старое\n● Ответ\n✻ Cooked for 9s · done 5:40 PM\n❯ ') == 0      # история с ❯ — не помеха
    assert 'send-keys -t work:remlab-a8 -l' in log.read_text(encoding='utf-8') and log.read_text(encoding='utf-8').count('Enter') == 1      # только последний вызов дошёл до ввода


def _l_ved(adr=True):
    return VED7 if adr else {}


def test_lestnica_6_okno_12_vedushchij_s_prichinoj_20_direktoru_kazhdaya_odin_raz():
    vyz = []

    def zapusk(m, k, v):
        vyz.append((m, k))
        return 0

    sost = {}
    s = stroka(okno_='work:remlab-a8', mins=7, n='3', z='Z286')
    s['last'] = '● Сдал Z286'
    r = O.lestnica([s], VED7, {}, zapusk, 1e6, sost)
    assert [x[0] for x in vyz] == ['algor'] and 'автопинок' in vyz[0][1] and r[0]['okno'] == 'отправлено' and r[0]['ved'] is None and r[0]['dir'] is None      # 7 мин — только окну
    s['minuty'] = 13
    r = O.lestnica([s], VED7, {}, zapusk, 1e6 + 360, sost)
    assert [x[0] for x in vyz] == ['algor', 'common'] and r[0]['okno'] is None and 'remlab-c2' in vyz[1][1] and 'Причина: сдал, новой задачи нет' in vyz[1][1] and 'Сдал Z286' in vyz[1][1]
    s['minuty'] = 21
    r = O.lestnica([s], VED7, {}, zapusk, 1e6 + 840, sost)
    assert len(vyz) == 2 and r[0]['okno'] is None and r[0]['ved'] is None      # окну и ведущему повторно не пишем
    assert r[0]['dir'].startswith('❗ окно algor work:remlab-a8 (Z286) стоит 21 мин') and 'ведущему №3: отправлено' in r[0]['dir'] and 'Сдал Z286' in r[0]['dir']


def test_lestnica_vopros_vedushchemu_s_10_min_a_okno_beret_drugoe_i_ved_ne_opredelen():
    vyz = []
    sost = {}
    s = stroka(okno_='work:remlab-a8', mins=11, n=None, z='')
    s['last'] = '● ❓ жду ответа: какой вариант?'
    r = O.lestnica([s], VED7, {}, lambda m, k, v: vyz.append((m, k)) or 0, 1e6, sost)
    assert len(vyz) == 1 and 'вопрос ждёт ответа 11 мин' in vyz[0][1].replace('Твой вопрос ждёт', 'вопрос ждёт') and 'возьми другое дело' in vyz[0][1]
    assert r[0]['ved'] == 'ведущий не определён'      # без ведущего: не молчим, директору уйдёт с 20 мин, а сейчас — в таблице
    assert O.lestnica([s], VED7, {}, lambda m, k, v: vyz.append((m, k)) or 0, 1e6 + 60, sost)[0]['ved'] == 'ведущий не определён' and len(vyz) == 1 and 'r2' not in sost['lest algor work:remlab-a8']      # ступень не закрыта (появится ведущий — дойдёт), сообщений нет
    s2 = stroka(okno_='work:remlab-a9', mins=11, n='3', z='Z1')
    s2['last'] = '● ❓ вопрос: как поступить?'
    O.lestnica([s2], VED7, {}, lambda m, k, v: vyz.append((m, k)) or 0, 1e6, sost)
    assert 'common' == vyz[-1][0] and 'Астру' in vyz[-1][1] and 'возьми' not in vyz[-1][1] and 'берёт другое дело' in vyz[-1][1]


def test_lestnica_ne_dostavilos_povtor_na_sleduyushchem_obhode_i_sbros_kogda_okno_zanyalos():
    sost = {}
    s = stroka(mins=7)
    assert O.lestnica([s], VED7, {}, lambda m, k, v: 6, 1e6, sost)[0]['okno'] == 'не отправлено: в строке ввода набран текст — не трогаю'
    vyz = []
    assert O.lestnica([s], VED7, {}, lambda m, k, v: vyz.append(k) or 0, 1e6 + 300, sost)[0]['okno'] == 'отправлено' and len(vyz) == 1      # не дошло — пробуем снова
    O.sbros_lestnicy([stroka(vid='zanyat', mins=None)], sost)
    assert 'lest algor work:remlab-a8' not in sost
    sost2 = {'lest algor work:remlab-a8': {'r1': 1, 'r2': 1, 'm': 40}}
    s3 = stroka(mins=7)      # время простоя стало меньше — окно работало между обходами: лестница заново
    assert O.lestnica([s3], VED7, {}, lambda m, k, v: 0, 5e6, sost2)[0]['okno'] == 'отправлено'


def test_pomehi_sem_okon_odna_trevoga_na_mashinu_i_prichinu_bez_ozhidaniya():
    ss = [stroka(okno_=f'work:remlab-a{i}', vid='mesto', mins=3) for i in range(1, 8)] + [stroka('common', 'common:remlab-c1', vid='sudo', mins=2), stroka('common', 'common:remlab-c2', vid='sudo', mins=2)]
    assert len(O.pomehi_stroki(ss, None, 3)) == 2      # 7 окон без места и 2 с sudo — всего ДВЕ строки (по причине и машине)
    r = dict(O.pomehi_stroki(ss, None, 3))
    assert sorted(r) == ['dir mesto algor okna', 'dir sudo common']
    assert '7 шт.' in r['dir mesto algor okna'] and '2 шт.' in r['dir sudo common'] and 'пароль sudo' in r['dir sudo common']
    assert 'dir kopii' in dict(O.pomehi_stroki([], None, 11)) and 'dir kopii' not in dict(O.pomehi_stroki([], None, 10))


def test_kopii_git_chislo_i_otkazy_i_zapis_direktoru_v_hod():
    assert O.kopii_git(lambda m, k, v: (0, '12\n')) == 12
    assert O.kopii_git(lambda m, k, v: (0, '')) is None and O.kopii_git(lambda m, k, v: (255, '12')) is None and O.kopii_git(lambda m, k, v: (0, 'мусор')) is None
    vyz = []
    sost = {}
    zapusk = lambda m, k, v: vyz.append((m, k)) or 0
    st = [('dir kopii', '❗ много копий (50%) git')]
    assert O.pisat_direktoru(st, zapusk, sost, 1e6) == [(st[0][1], 'записано в ХОД')]
    assert vyz[0][0] == 'pakardev' and 'ИИ-директор' in vyz[0][1] and vyz[0][1].endswith('hod_vremya.py zapis') and 'date -u' not in vyz[0][1]
    assert O.pisat_direktoru(st, zapusk, sost, 1e6 + 59 * 60)[0][1] == 'недавно писали' and O.pisat_direktoru(st, zapusk, sost, 1e6 + 61 * 60)[0][1] == 'записано в ХОД'
    assert O.pisat_direktoru(st, lambda m, k, v: 255, {}, 1e6)[0][1] == 'не записано (код 255)'


def _main_lest(tmp_path, monkeypatch, capsys, okna, sost=None, vedushchiy_nedostupen=False):
    monkeypatch.setattr(O, 'MASHINY', ('algor',))
    monkeypatch.setattr(O, 'STATE', str(tmp_path / 'st.json'))
    monkeypatch.setattr(O, 'WFILE', str(tmp_path / 'zh.json'))
    monkeypatch.setattr(O, 'ZADACHI', (str(tmp_path / 'net.tsv'),))
    monkeypatch.setattr(O, 'vedushchie', lambda put=None: VED7)
    if sost is not None:
        (tmp_path / 'st.json').write_text(json.dumps(sost), encoding='utf-8')
    out = vyvod('18:05', *okna)
    calls = []

    def zapusk(m, k, v='', taimaut=0):
        calls.append((m, k))
        if k.startswith('find '):
            return 0, '14\n', ''
        if m == 'algor' and k == 'bash -s':
            return 0, out, ''
        if 'a5' in k and vedushchiy_nedostupen and 'send-keys' in k:
            return 4, '', ''
        return 0, '', ''

    sys.modules['napr'] = types.SimpleNamespace(zapusk=zapusk)
    assert O.main([]) == 0
    return capsys.readouterr().out, calls


def test_main_lestnica_do_kontsa_bez_povtornykh_soobshchenij_i_ne_trogaet_zanyatykh(tmp_path, monkeypatch, capsys):
    okna = [okno('work', 'remlab-a8', prostoj('5:40 PM'), z='[рабочий a8 №3 от a5] Z286'), okno('work', 'remlab-a2', BUSY), okno('work', 'remlab-a3', prostoj('5:40 PM')[:2] + ['❯ набираю'] + prostoj('5:40 PM')[3:]),
            okno('work', 'remlab-a4', ['● Работаю', '✻ Compacting conversation… (esc to interrupt)', '❯ '])]
    out, calls = _main_lest(tmp_path, monkeypatch, capsys, okna)
    sends = [c for c in calls if 'send-keys' in c[1]]
    assert len(sends) == 2 and 'work:remlab-a8' in sends[0][1] and 'автопинок' in sends[0][1] and 'work:remlab-a5' in sends[1][1] and 'Причина' in sends[1][1]      # окну, затем (25 мин ≥ 12) ведущему a5
    assert not any(('remlab-a2' in c[1] or 'remlab-a3' in c[1] or 'remlab-a4' in c[1]) and 'send-keys' in c[1] for c in calls)      # занят / набран текст / сжатие — не трогаем
    assert any('ИИ-директор' in c[1] and 'стоит 25 мин' in c[1] for c in calls) and 'ЛЕСТНИЦА ПРОСТОЯ' in out and 'ДИРЕКТОРУ' in out      # 25 мин ≥ 20 — директору сразу
    n = len(calls)
    out2, calls2 = _main_lest(tmp_path, monkeypatch, capsys, okna, sost=json.loads((tmp_path / 'st.json').read_text(encoding='utf-8')))
    assert not [c for c in calls2 if 'send-keys' in c[1] or 'printf' in c[1]]      # второй обход — ни одного повторного сообщения
    assert 'окну: уже писали' in out2


def test_main_vedushchij_nedostupen_ne_ostanavlivaet_lestnicu(tmp_path, monkeypatch, capsys):
    okna = [okno('work', 'remlab-a8', prostoj('5:40 PM'), z='[рабочий a8 №3 от a5] Z286')]
    out, calls = _main_lest(tmp_path, monkeypatch, capsys, okna, vedushchiy_nedostupen=True)
    assert 'не дошло (код 4)' in out and any('ИИ-директор' in c[1] and 'ведущему №' in c[1] and 'нет' in c[1] for c in calls)      # ведущий не получил — директору сказано
    st = json.loads((tmp_path / 'st.json').read_text(encoding='utf-8'))
    assert 'r2' not in st['lest algor work:remlab-a8']      # следующий обход попробует ещё раз


def test_main_bez_pinkov_ne_pishet_ni_okna_ni_hod(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(O, 'MASHINY', ('algor',))
    monkeypatch.setattr(O, 'STATE', str(tmp_path / 'st.json'))
    monkeypatch.setattr(O, 'WFILE', str(tmp_path / 'zh.json'))
    monkeypatch.setattr(O, 'vedushchie', lambda put=None: VED7)
    calls = []

    def zapusk(m, k, v='', taimaut=0):
        calls.append(k)
        return (0, vyvod('18:05', okno('work', 'remlab-a8', prostoj('5:40 PM'))), '') if k == 'bash -s' else (0, '', '')

    sys.modules['napr'] = types.SimpleNamespace(zapusk=zapusk)
    assert O.main(['--bez-pinkov']) == 0
    assert not any('send-keys' in k or 'printf' in k for k in calls) and not (tmp_path / 'st.json').exists()


def test_lestnica_okno_samo_vedushchee_vtoroj_stroki_emu_ne_pishem():
    vyz = []
    s = stroka(okno_="work:remlab-a2", mins=13, n=None, z="")
    r = O.lestnica([s], VED7, {}, lambda m, k, v: vyz.append((m, k)) or 0, 1e6, {})
    assert len(vyz) == 1 and r[0]["ved"] == "окно само ведущее" and r[0]["okno"] == "отправлено"      # ведущий №2 — само окно: одна строка, не две




# ───────────── Z180-n33 фаза 1б: правки по чужому глазу r14 (серая подсказка, новый простой после короткого шага, «недавно пинали», срок фона) ─────────────
GHOST = '\x1b[39m❯ \x1b[2mпринято, ❓1 да, жди\x1b[0m'
TYPED = '\x1b[39m❯ \x1b[0mнабранный текст'


def test_podskazka_seraya_ne_vvod_a_nabrannyj_tekst_vvod():
    assert O.podskazka(GHOST) == 'podskazka'
    assert O.podskazka(TYPED) == 'nabrano'
    assert O.podskazka('❯ ') == 'pusto' and O.podskazka('\x1b[1m❯\x1b[0m \x1b[7m \x1b[0m') == 'pusto'      # курсор-блок — не текст
    assert O.podskazka('❯ привет') == 'nabrano'
    assert O.podskazka('\x1b[2m❯ \x1b[0mтекст') == 'nabrano'      # серым был только значок, текст обычный


def test_sostoyanie_s_podskazkoj_prostoj_a_s_nabrannym_vvod():
    lines = _idle('❯ принято, ❓1 да, жди')
    assert O.sostoyanie(lines, '18:05', GHOST)[0] == 'prostoj'
    assert O.sostoyanie(lines, '18:05', TYPED)[0] == 'vvod'
    assert O.sostoyanie(lines, '18:05')[0] == 'vvod'      # escape-кодов нет — по тексту, осторожно: не будим


def test_snippet_prinosit_stroku_vvoda_s_escape_kodami_i_razbor_ee_chitaet():
    assert '@@@P' in O.SNIPPET and 'capture-pane -p -e' in O.SNIPPET
    out = vyvod('18:05', okno('work', 'remlab-a8', _idle('❯ принято, жди'), v='') + f'@@@P\n{GHOST}\n')
    assert O.sobrat('algor', out)[0]['vid'] == 'prostoj'
    out = vyvod('18:05', okno('work', 'remlab-a8', _idle('❯ набранный текст'), v='') + f'@@@P\n{TYPED}\n')
    assert O.sobrat('algor', out)[0]['vid'] == 'vvod'


def test_komanda_pinka_podskazka_ne_pomeha_a_nabrannyj_tekst_da(fake_tmux):
    kom = O.komanda_pinka('work:remlab-a8', 'проверка')
    assert vypolnit(fake_tmux, kom, pane=GHOST) == 0
    assert vypolnit(fake_tmux, kom, pane=TYPED) == 6


def test_srok_fona_do_22_40_v_08_00_eto_vperedi_a_ne_prosrocheno():
    assert O.srok_fona(['● фон: до 22:40'], '08:00') == 880
    assert O.srok_fona(['● фон: до 22:40'], '04:00') == 1120
    assert O.srok_fona(['● фон: до 12:00'], '13:00') == -60
    assert O.srok_fona(['● ETA 23:50'], '00:10') == -20 and O.srok_fona(['● фон: до 00:10'], '23:50') == 20


def _vyz():
    vyz = []
    return vyz, (lambda m, k, v: vyz.append((m, k)) or 0)


def test_lestnica_posle_korotkogo_shaga_prostoj_nachinaetsya_zanovo_i_ping_ne_chashche_15_min():
    vyz, zapusk = _vyz()
    sost = {}
    s = stroka(mins=7)
    s['ekran'] = 'aaa'
    assert O.lestnica([s], VED7, {}, zapusk, 1e6, sost)[0]['okno'] == 'отправлено'      # 1-й пинок окну
    s2 = stroka(mins=40)      # «done» не обновилось после короткого шага — минуты стали БОЛЬШЕ, но экран другой
    s2['ekran'] = 'bbb'
    r = O.lestnica([s2], VED7, {}, zapusk, 1e6 + 300, sost)[0]
    assert r['okno'] is None and r['ved'] is None and r['min'] == 0 and len(vyz) == 1      # простой с нуля: ни окну, ни ведущему сразу
    r = O.lestnica([s2], VED7, {}, zapusk, 1e6 + 300 + 7 * 60, sost)[0]
    assert r['min'] == 7 and r['okno'] is None and len(vyz) == 1      # 7 мин нового простоя, но прошлый пинок окну был 12 мин назад — не чаще 15
    r = O.lestnica([s2], VED7, {}, zapusk, 1e6 + 1000, sost)[0]
    assert r['okno'] == 'отправлено' and len(vyz) == 2      # второй пинок окну — после 15 мин
    assert O.lestnica([s2], VED7, {}, zapusk, 1e6 + 1060, sost)[0]['okno'] is None      # третьего пинка окну нет


def test_lestnica_ekran_bez_izmenenij_minuty_idut_dalshe_i_bez_ekrana_prezhnee_povedenie():
    vyz, zapusk = _vyz()
    sost = {}
    s = stroka(mins=7)
    s['ekran'] = 'aaa'
    O.lestnica([s], VED7, {}, zapusk, 1e6, sost)
    s['minuty'] = 15
    r = O.lestnica([s], VED7, {}, zapusk, 1e6 + 480, sost)[0]
    assert r['min'] == 15 and r['ved'] is not None and len(vyz) == 2      # экран тот же — простой продолжается: 12+ мин — ведущему


def test_lestnica_nedavno_pinali_vedushchego_ne_schitaetsya_otpravlennym_i_direktoru_nel_zya_da():
    vyz, zapusk = _vyz()
    s = stroka(mins=25, n='3')
    sost = {'algor work:remlab-a8': 1e6 - 60}      # прошлый пинок ведущему (старым путём) — минуту назад
    r = O.lestnica([s], VED7, {}, zapusk, 1e6, sost)[0]
    assert r['ved'].endswith('недавно пинали') and 'r2' not in sost['lest algor work:remlab-a8']      # ступень не закрыта — повторим, когда можно
    assert 'ведущему №3: нет' in r['dir'] and 'ведущему №3: да' not in r['dir']
    assert O.lestnica([s], VED7, {}, zapusk, 1e6 + 1300, sost)[0]['ved'].endswith('отправлено') and sost['lest algor work:remlab-a8']['r2_itog'] == 'отправлено'


# ───────────── Z180-n33 1в: ловушка «Running now» в прозе (директор 21:31) ─────────────
PROZA = ['● Running now — запускаю тесты, потом Sautéing… и Running tests дальше', '  Running now: ещё раз проверю; esc to interrupt не нужен', '  идёт Cogitating… вроде (как обычно)', '❯ ', '  ⏵⏵ bypass permissions on · done 05:30 PM']


def test_proza_s_running_now_i_ing_ne_rabota_okno_prostoj():
    assert O.sostoyanie(PROZA, '06:00')[0] == 'prostoj'
    assert O.sostoyanie(['● Сейчас Running… (12s) в логе было', '❯ ', '  done 05:30 PM'], '06:00')[0] == 'prostoj'      # строка ответа «● …» — не спиннер
    assert O.sostoyanie(['  Окно пишет: «esc to interrupt» — признак работы', '❯ ', '  done 05:30 PM'], '06:00')[0] == 'prostoj'      # цитата в кавычках


def test_spinner_i_running_s_taimerom_i_esc_to_interrupt_ostayutsya_rabotoj():
    for ln in ('✻ Cogitating… (3m 4s · ↓ 1.2k tokens)', '  ⎿  Running… (12s)', '  · Running tests… · 45s', '  ⏵⏵ accept edits on · esc to interrupt', '✶ Thinking… (5s · esc to interrupt)'):
        assert O.sostoyanie(['● ответ', ln, '❯ ', '  done 05:30 PM'], '06:00')[0] == 'zanyat', ln


# ───────────── Z180-n33 фаза 2: обход пишет снимки окон в очередь (для мер часовой сводки) ─────────────
def _snimki_vse(db):
    import sqlite3
    c = sqlite3.connect(db)
    return c.execute('SELECT mashina, okno, napr, rol, vid FROM snimki ORDER BY okno').fetchall()


def test_main_snimok_pishet_tolko_snimki_ni_odnogo_soobshcheniya(tmp_path, monkeypatch, capsys):
    db = str(tmp_path / 'o.sqlite')
    monkeypatch.setenv('OCHERED_DB', db)
    monkeypatch.setattr(O, 'MASHINY', ('algor',))
    monkeypatch.setattr(O, 'STATE', str(tmp_path / 'st.json'))
    monkeypatch.setattr(O, 'WFILE', str(tmp_path / 'zh.json'))
    monkeypatch.setattr(O, 'ZADACHI', (str(tmp_path / 'net.tsv'),))
    monkeypatch.setattr(O, 'vedushchie', lambda put=None: VED7)
    out = vyvod('18:05', okno('work', 'remlab-a8', prostoj('5:40 PM'), z='[рабочий a8 №3 от a5] Z286'), okno('work', 'remlab-a5', BUSY), okno('work', 'remlab-a2', BUSY))
    calls = []

    def zapusk(m, k, v='', taimaut=0):
        calls.append(k)
        return (0, out, '') if k == 'bash -s' and m == 'algor' else (0, '', '')

    sys.modules['napr'] = types.SimpleNamespace(zapusk=zapusk)
    assert O.main(['--snimok']) == 0
    assert 'снимок: 3 окон' in capsys.readouterr().out
    assert not any('send-keys' in k or 'printf' in k for k in calls) and all(k.startswith('ved ') for k in (json.loads((tmp_path / 'st.json').read_text(encoding='utf-8')) if (tmp_path / 'st.json').exists() else {}))      # «сухой» круг: никому не пишем, ступени и пинки не трогаем (только память о ведущих)
    rows = _snimki_vse(db)
    assert ('algor', 'work:remlab-a8', 7, 'rabochij', 'prostoj') in rows and ('algor', 'work:remlab-a5', 7, 'vedushchij', 'zanyat') in rows and ('algor', 'work:remlab-a2', 2, 'vedushchij', 'zanyat') in rows


def test_main_lestnica_tozhe_pishet_snimok_a_bez_ocheredi_obhod_ne_padaet(tmp_path, monkeypatch, capsys):
    db = str(tmp_path / 'o.sqlite')
    monkeypatch.setenv('OCHERED_DB', db)
    _main_lest(tmp_path, monkeypatch, capsys, [okno('work', 'remlab-a8', prostoj('5:40 PM'), z='[рабочий a8 №3 от a5] Z286')])
    assert len(_snimki_vse(db)) == 1
    import ochered_rabochih as Q
    monkeypatch.setattr(Q, 'otkryt', lambda put=None: (_ for _ in ()).throw(OSError('диск полон')))
    assert O.zapisat_snimok([stroka()], VED7, {}) == 0      # сбой очереди не ломает обход


def test_snimok_ne_na_router_ne_pishet(tmp_path, monkeypatch):
    monkeypatch.delenv('OCHERED_DB', raising=False)
    import ochered_rabochih as Q
    monkeypatch.setattr(Q.socket, 'gethostname', lambda: 'algor')
    assert O.zapisat_snimok([stroka()], VED7, {}) == 0


# ───────────── Z180-n33 1г: второй проход r14 (NBSP, ведущий не определён, Compacting в прозе, посторонние «до ЧЧ:ММ», срок от записи, монитор) ─────────────
NBSP_PUSTO = '❯\xa0'
NBSP_TEKST = '❯\xa0набранный текст'


def test_komanda_pinka_nerazryvnyj_probel_posle_znaka_vvoda(fake_tmux):
    kom = O.komanda_pinka('work:remlab-a8', 'проверка')
    assert vypolnit(fake_tmux, kom, pane=NBSP_PUSTO) == 0      # пустой ввод живого окна: ❯ + U+00A0
    assert vypolnit(fake_tmux, kom, pane=NBSP_TEKST) == 6      # набранный текст после такого же пробела — не будим
    assert vypolnit(fake_tmux, kom, pane='❯ набранный текст') == 6


def test_sostoyanie_nbsp_pustoj_vvod_prostoj_i_nbsp_tekst_vvod():
    assert O.sostoyanie(_idle(NBSP_PUSTO), '18:05')[0] == 'prostoj'
    assert O.sostoyanie(_idle(NBSP_TEKST), '18:05')[0] == 'vvod'
    assert O.sostoyanie(_idle(NBSP_PUSTO), '18:05', '\x1b[39m❯\xa0\x1b[7m \x1b[0m')[0] == 'prostoj'


OBRAZCY_RABOTY = [
    (['● ответ', '✻ Cogitating… (3m 4s · ↓ 1.2k tokens)', '❯ '], True), (['● ответ', '  ⎿  Running… (12s)', '❯ '], True), (['● ответ', '  · Running tests… · 45s', '❯ '], True),
    (['● ответ', '  ⏵⏵ accept edits on · esc to interrupt', '❯ '], True), (['● ответ', '✶ Thinking… (5s · esc to interrupt)', '❯ '], True),
    (['● Running now — запускаю', '  идёт Cogitating… вроде', '❯ '], False), (['● ответ про esc to interrupt', '  Окно пишет: «esc to interrupt» — признак', '❯ '], False),
    (['● Compacting в тексте ответа', '❯ '], False), (['✻ Compacting conversation…', '❯ '], True),
]


@pytest.mark.parametrize('stroki,rabota', OBRAZCY_RABOTY)
def test_kod_5_bash_ravnyj_priznaku_raboty_python(fake_tmux, stroki, rabota):
    py = O.rabotaet(stroki) or any(O.SZHATIE.search(x) for x in stroki if not x.lstrip().startswith('● '))
    assert py == rabota
    assert (vypolnit(fake_tmux, O.komanda_pinka('work:remlab-a8', 'проверка'), pane='\n'.join(stroki)) == 5) == rabota


def test_szhatie_v_proze_ne_szhatie():
    assert O.sostoyanie(['● Compacting в тексте', '❯ ', '  done 05:30 PM'], '06:00')[0] == 'prostoj'
    assert O.sostoyanie(['✻ Compacting conversation…', '❯ ', '  done 05:30 PM'], '06:00')[0] == 'szhatie'


def test_srok_fona_postoronnee_do_chm_ne_srok():
    assert O.srok_fona(['● до 17:00 в офисе у владельца'], '12:00') is None
    assert O.srok_fona(['● фон: прогон до 17:00'], '12:00') == 300
    assert O.srok_fona(['● ETA 17:00 в офисе'], '12:00') == 300      # ETA/срок — всегда срок


def test_srok_fona_ot_zapisi_starshe_3_chasov_eto_prosrocheno_a_ne_zavtra():
    # «до 08:00» записано в 06:00 (done 06:00), сейчас 12:00 → просрочено на 240 мин, а не «завтра в 08:00»
    assert O.srok_fona(['● фон: прогон до 08:00'], '12:00', 360) == -240
    assert O.srok_fona(['● фон: прогон до 22:40'], '08:00', 60) == 880      # записано в 07:00 → вечером, впереди
    assert O.srok_fona(['● фон: до 22:40'], '23:50', 170) == -70      # записано в 21:00 → 22:40 прошло
    assert O.srok_fona(['● фон: до 00:10'], '23:50', 10) == 20      # через полночь


def test_sobrat_fon_prosrochennyj_srok_starshe_3_chasov_zavisanie():
    okna = vyvod('12:00', okno('work', 'remlab-a8', ['● фон: прогон до 08:00', '❯ ', '  ⏵⏵ bypass · 1 shell', '  done 06:00 AM']))
    s = O.sobrat('algor', okna)[0]
    assert s['vid'] == 'prostoj' and s['minuty'] == 240


def test_ekran_sig_sobytiya_monitora_ne_menyayut_podpis_i_prostoj_idet(tmp_path):
    a = ['● Сдал Z286', '❯ ']
    b = ['● Сдал Z286', '● Monitor event: ничего нового', '❯ ']
    assert O.ekran_sig(a) == O.ekran_sig(b) and O.ekran_sig(a) != O.ekran_sig(['● Сдал Z287', '❯ '])
    vyz = []
    zapusk = lambda m, k, v: vyz.append((m, k)) or 0
    sost = {}
    s = stroka(mins=10)
    s['ekran'] = O.ekran_sig(a)
    O.lestnica([s], VED7, {}, zapusk, 1e6, sost)
    s2 = stroka(mins=1)      # монитор «разбудил» окно на минуту: done свежее, а экран тот же
    s2['ekran'] = O.ekran_sig(b)
    r = O.lestnica([s2], VED7, {}, zapusk, 1e6 + 300, sost)[0]
    assert r['min'] >= 10      # простой не обнулился


# ───────────── Z180-n33 1д: зависший хук «running Stop hook · 34m 52s» (директор: a10 стояла 35 мин) ─────────────
HOOK_34 = ['  done 05:30 PM', '● Сдал Z286', '✢ Flambéing… (running Stop hook · 34m 52s)', '❯ ', '  ⏵⏵ accept edits on · esc to interrupt']


def test_hook_visit_bolshe_3_min_eto_zavisanie_a_do_3_min_rabota():
    assert O.sostoyanie(HOOK_34, '06:05')[0] == 'hook' and O.sostoyanie(HOOK_34, '06:05')[1] == 34
    assert O.sostoyanie(['✢ Flambéing… (running Stop hook · 2m 59s)', '❯ '], '06:05')[0] == 'zanyat'
    assert O.sostoyanie(['✢ Flambéing… (running Stop hook · 52s)', '❯ '], '06:05')[0] == 'zanyat'
    assert O.sostoyanie(['✢ Flambéing… (running Stop hook · 3m 0s)', '❯ '], '06:05')[0] == 'hook'
    assert O.sostoyanie(['✢ Работаю… (running PreToolUse hook · 10m 5s)', '❯ '], '06:05')[0] == 'hook'      # любой хук


def test_hook_v_proze_ne_hook():
    assert O.sostoyanie(['● Нашёл: «running Stop hook · 34m 52s» — это хук завис', '❯ ', '  done 05:30 PM'], '06:00')[0] == 'prostoj'


def test_sobrat_hook_idet_v_tablicu_s_podpisyu_i_ne_v_prostoi():
    out = vyvod('18:05', okno('work', 'remlab-a10', HOOK_34))
    s = O.sobrat('algor', out)[0]
    assert s['vid'] == 'hook' and s['minuty'] == 34 and s['hook'] == 'Stop' and 'ЗАВИС ХУК (34 мин' in O.podpis(s)
    assert O.prostoi([s]) == []


def test_komanda_esc_tolko_poka_hook_visit(fake_tmux):
    log = fake_tmux['tmp'] / 'tmux.log'
    kom = O.komanda_esc('work:remlab-a8')
    assert vypolnit(fake_tmux, kom, okna='work:remlab-a1', pane='\n'.join(HOOK_34)) == 4
    assert vypolnit(fake_tmux, kom, pane='✢ Работаю… (running Stop hook · 1m 5s)\n❯ ') == 5      # ещё меньше 3 мин
    assert vypolnit(fake_tmux, kom, pane='● Нашёл: running Stop hook · 34m 52s\n❯ ') == 5      # проза
    assert vypolnit(fake_tmux, kom, pane='✻ Cogitating… (3m 4s · esc to interrupt)\n❯ ') == 5      # другой спиннер — Esc прервал бы живой ход
    assert 'send-keys' not in log.read_text(encoding='utf-8')
    assert vypolnit(fake_tmux, kom, pane='\n'.join(HOOK_34)) == 0
    assert 'send-keys -t work:remlab-a8 Escape' in log.read_text(encoding='utf-8')


def _hook_s(**kw):
    s = stroka(okno_='work:remlab-a10', mins=34, z='Z286')
    s.update(vid='hook', hook='Stop')
    s.update(kw)
    return s


def test_zavisshie_hooki_esc_raz_v_15_min_i_stroka_direktoru_s_processami():
    vyz, sost = [], {}

    def zapusk(m, k, v):
        vyz.append((m, k))
        return 0

    def vyv(m, k, v):
        return 0, '  3345 3021  2100 node tools/session-reminder.mjs . --block\n 3346 3345 2100 ssh pakar@192.168.0.44 node\n'

    r = O.zavisshie_hooki([_hook_s()], zapusk, vyv, sost, 1e6)
    assert len(vyz) == 1 and vyz[0][0] == 'algor' and 'Escape' in vyz[0][1] and r[0]['esc'] == 'Esc нажат'
    assert r[0]['dir'].startswith('❗ окно algor work:remlab-a10 (Z286): хук «Stop» висит 34 мин') and 'session-reminder' in r[0]['dir'] and 'Esc нажат' in r[0]['dir'] and r[0]['kl'] == 'dir hook algor work:remlab-a10'
    r = O.zavisshie_hooki([_hook_s()], zapusk, vyv, sost, 1e6 + 600)
    assert len(vyz) == 1 and r[0]['esc'] == 'уже нажимали'      # в течение 15 мин второй Esc не шлём
    r = O.zavisshie_hooki([_hook_s()], zapusk, vyv, sost, 1e6 + 1000)
    assert len(vyz) == 2      # через 15 мин хук всё ещё висит — Esc снова


def test_zavisshie_hooki_esc_ne_nuzhen_i_ne_nazhat_i_ostalnye_okna_ne_trogayutsya():
    vyz = []
    r = O.zavisshie_hooki([_hook_s(), stroka(okno_='work:remlab-a8', mins=30)], lambda m, k, v: vyz.append(k) or 5, lambda m, k, v: (0, ''), {}, 1e6)
    assert len(r) == 1 and r[0]['esc'] == 'Esc не нужен: хук уже не висит' and len(vyz) == 1 and 'ничего не нашёл' in r[0]['dir']
    r = O.zavisshie_hooki([_hook_s()], lambda m, k, v: 4, lambda m, k, v: (_ for _ in ()).throw(OSError('нет связи')), {}, 1e6)
    assert 'окна нет' in r[0]['esc'] and 'ничего не нашёл' in r[0]['dir']      # сбой диагностики не ломает круг


def test_main_hook_esc_okny_i_odna_stroka_direktoru_a_vedushchemu_nichego(tmp_path, monkeypatch, capsys):
    okna = [okno('work', 'remlab-a8', HOOK_34, z='[рабочий a8 №3 от a5] Z286'), okno('work', 'remlab-a2', BUSY)]
    out, calls = _main_lest(tmp_path, monkeypatch, capsys, okna)
    esc = [c for c in calls if 'Escape' in c[1]]
    assert len(esc) == 1 and esc[0][0] == 'algor'
    assert any('ИИ-директор' in c[1] and 'хук «Stop» висит 34 мин' in c[1] for c in calls)
    assert not [c for c in calls if 'send-keys' in c[1] and 'Escape' not in c[1]]      # ни окну, ни ведущему обычных строк
    assert 'ЗАВИС ХУК' in out
    n = len(calls)
    out2, calls2 = _main_lest(tmp_path, monkeypatch, capsys, okna, sost=json.loads((tmp_path / 'st.json').read_text(encoding='utf-8')))
    assert not [c for c in calls2 if 'Escape' in c[1] or 'printf' in c[1]]      # второй круг: ни Esc, ни ХОД повторно


def test_snimok_sboj_ne_molchit_oshibka_v_stroke_direktoru_i_kod_1(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'o.sqlite'))
    import ochered_rabochih as Q
    monkeypatch.setattr(Q, 'otkryt', lambda put=None: (_ for _ in ()).throw(OSError('диск полон')))
    out, calls = _main_lest(tmp_path, monkeypatch, capsys, [okno('work', 'remlab-a8', BUSY)])
    assert O.SNIMOK_OSHIBKA == 'OSError: диск полон'
    assert any('ИИ-директор' in c[1] and 'снимки очереди' in c[1] and 'диск полон' in c[1] for c in calls)
    monkeypatch.setattr(O, 'STATE', str(tmp_path / 'st2.json'))
    sys.modules['napr'] = types.SimpleNamespace(zapusk=lambda m, k, v='', taimaut=0: (0, vyvod('18:05', okno('work', 'remlab-a8', BUSY)), '') if k == 'bash -s' else (0, '', ''))
    assert O.main(['--snimok']) == 1 and 'ОШИБКА записи: OSError: диск полон' in capsys.readouterr().out


# ───────────── Z180-n33 3-й проход r14: цитата хука не хук ─────────────
CITATA = ['  ⎿  [21:52] r13 №1 Z180-n33: зависший Stop-хук (✢ Flambéing… (running Stop hook · 34m 52s)) ...', '+# хук «running Stop hook · 34m 52s» в спиннере', '  grep running Stop hook · 40m 1s', '  ⎿  ✢ Flambéing… (running Stop hook · 34m 52s)']


def test_citata_hooka_v_vyvode_instrumenta_ne_hook_ni_u_zhduschego_ni_u_rabotayuschego_okna():
    assert O.sostoyanie(CITATA + ['❯ ', '  done 05:30 PM'], '06:00')[0] == 'prostoj'      # ждёт — цитата не делает его ни hook, ни занятым
    assert O.sostoyanie(CITATA + ['✻ Cogitating… (3m 4s · esc to interrupt)', '❯ '], '06:00')[0] == 'zanyat'      # работает — не hook
    assert O.rabotaet(CITATA) is False and O.hook_zavis(CITATA) is None


def test_hook_chasy_defis_i_samyj_dolgij_iz_dvuh():
    assert O.sostoyanie(['✢ Работаю… (running Stop hook · 1h 2m 3s)', '❯ '], '06:05')[:2] == ('hook', 62)
    assert O.sostoyanie(['✢ Работаю… (running pre-commit hook · 5m 3s)', '❯ '], '06:05')[:2] == ('hook', 5)
    assert O.hook_zavis(['✢ Раз… (running Stop hook · 4m 0s)', '✻ Два… (running Stop hook · 12m 9s)', '✢ Три… (running Stop hook · 5m 0s)']) == ('Stop', 12)


def test_hook_do_3_min_togda_okno_rabotaet_a_v_proze_i_citate_net():
    assert O.rabotaet(['✢ Работаю… (running Stop hook · 40s)']) is True
    assert O.rabotaet(['  ⎿  running Stop hook · 40s']) is False


def test_komanda_esc_ne_zhmet_na_citatu_v_rabotayuschem_okne(fake_tmux):
    log = fake_tmux['tmp'] / 'tmux.log'
    kom = O.komanda_esc('work:remlab-a8')
    pane = '\n'.join(CITATA + ['✻ Cogitating… (3m 4s · esc to interrupt)', '❯ '])
    assert vypolnit(fake_tmux, kom, pane=pane) == 5 and 'send-keys' not in log.read_text(encoding='utf-8')
    assert vypolnit(fake_tmux, kom, pane='\n'.join(CITATA + ['❯ '])) == 5
    assert vypolnit(fake_tmux, kom, pane='✢ Работаю… (running Stop hook · 2m 59s)\n❯ ') == 5
    assert vypolnit(fake_tmux, kom, pane='✢ Работаю… (running pre-commit hook · 1h 2m 3s)\n❯ ') == 0      # часы и дефис — висит
    assert vypolnit(fake_tmux, kom, pane='  ⎿  ' + HOOK_34[2] + '\n❯ ') == 5


def test_hook_v_mere_ustranimyj_prostoj_a_dir_stroka_bez_imeni_r13():
    s = dict(_hook_s(), minuty=34)
    r = O.zavisshie_hooki([s], lambda m, k, v: 0, lambda m, k, v: (0, ''), {}, 1e6)
    assert 'r13' not in r[0]['dir'] and 'ХОД' in r[0]['dir']


# ───────────── Z180-n28 итог r14: ведущий запоминается ─────────────
def test_kesh_vedushchego_okno_bez_shapki_poluchaet_zapomnennogo_na_12_chasov():
    sost = {}
    s1 = stroka('algor', 'work:remlab-a13', n='2')
    O.kesh_vedushchih([s1], VED7, {'a13': '2'}, sost, 1_000_000)      # ведущий назван в ХОД — запоминаем
    assert sost['ved algor a13'] == {'n': '2', 't': 1_000_000, 'src': 'hod'}
    s2 = stroka('algor', 'work:remlab-a13', n=None, z='')      # шапка ушла из панели, строки ХОД нет
    assert O.adresat(s2, VED7) is None
    O.kesh_vedushchih([s2], VED7, {}, sost, 1_000_000 + 3 * 3600)
    assert s2['kesh'] == '2' and O.adresat(s2, VED7) == ('2', 'algor', 'work:remlab-a2')
    s3 = stroka('algor', 'work:remlab-a13', n=None, z='')
    O.kesh_vedushchih([s3], VED7, {}, sost, 1_000_000 + 13 * 3600)      # старше 12 ч — не верим
    assert 'kesh' not in s3 and O.adresat(s3, VED7) is None


def test_kesh_vidimoe_vazhnee_zapomnennogo_ved_okno_ne_zapominaetsya_i_chuzhie_okna_ne_putayutsya():
    sost = {'ved algor a13': {'n': '2', 't': 1_000_000, 'src': 'hod'}}
    s = stroka('algor', 'work:remlab-a13', n='3')
    s['vedN'] = '3'      # теперь шапка называет другого ведущего — берём его и обновляем память
    O.kesh_vedushchih([s], VED7, {}, sost, 1_000_500)
    assert O.adresat(s, VED7)[0] == '3' and sost['ved algor a13']['n'] == '3'
    ved_okno = stroka('algor', 'work:remlab-a2', n=None, z='')
    O.kesh_vedushchih([ved_okno], VED7, {}, sost, 1_000_500)
    assert 'ved algor a2' not in sost
    drugoj = stroka('common', 'common:remlab-a13', n=None, z='')      # то же короткое имя на другой машине — другая запись
    O.kesh_vedushchih([drugoj], VED7, {}, sost, 1_000_600)
    assert 'kesh' not in drugoj


def test_kesh_sukhoj_rezhim_ne_pishet_i_staroe_chistitsya():
    sost = {'ved algor a13': {'n': '2', 't': 1_000_000}}
    s = stroka('algor', 'work:remlab-a8', n='3')
    O.kesh_vedushchih([s], VED7, {}, sost, 1_000_100, zapis=False)
    assert 'ved algor a8' not in sost
    sost['ved algor a99'] = {'n': '2', 't': 1_000_000}
    O.kesh_vedushchih([], VED7, {}, sost, 1_000_000 + 25 * 3600)
    assert 'ved algor a99' not in sost and 'ved algor a13' not in sost


def test_main_ved_ne_opredelyon_zamenyaetsya_zapomnennym_i_stroka_idet_vedushchemu(tmp_path, monkeypatch, capsys):
    import time
    okna = [okno('work', 'remlab-a13', prostoj('5:40 PM'))]      # шапки нет — раньше «ведущий не определён»
    out, calls = _main_lest(tmp_path, monkeypatch, capsys, okna, sost={'ved algor a13': {'n': '2', 't': time.time() - 3600, 'src': 'hod'}})
    assert 'ведущий не определён' not in out
    assert any('send-keys' in k and 'remlab-a2' in k for m, k in calls)
    assert json.loads((tmp_path / 'st.json').read_text(encoding='utf-8'))['ved algor a13']['n'] == '2'
    out, calls = _main_lest(tmp_path, monkeypatch, capsys, okna, sost={})      # без памяти — по-старому
    assert 'ведущий не определён' in out and not any('send-keys' in k and 'remlab-a2' in k for m, k in calls)


def test_suhoj_rezhim_bez_pinkov_popolnyaet_pamyat_o_vedushchikh_i_nichego_bolshe(tmp_path, monkeypatch, capsys):
    okna = [okno('work', 'remlab-a8', prostoj('5:40 PM'), z='[рабочий a8 №3 от a5] Z286')]
    monkeypatch.setattr(O, 'MASHINY', ('algor',))
    monkeypatch.setattr(O, 'STATE', str(tmp_path / 'st.json'))
    monkeypatch.setattr(O, 'WFILE', str(tmp_path / 'zh.json'))
    monkeypatch.setattr(O, 'ZADACHI', (str(tmp_path / 'net.tsv'),))
    monkeypatch.setattr(O, 'vedushchie', lambda put=None: VED7)
    sys.modules['napr'] = types.SimpleNamespace(zapusk=lambda m, k, v='', taimaut=0: (0, vyvod('18:05', *okna), '') if (m == 'algor' and k == 'bash -s') else (0, '14\n' if k.startswith('find ') else '', ''))
    assert O.main(['--bez-pinkov']) == 0
    d = json.loads((tmp_path / 'st.json').read_text(encoding='utf-8'))
    assert d['ved algor a8']['n'] == '7' and all(k.startswith('ved ') or k.startswith('du') for k in d)


# ───────────── Z180-n33: подвал «esc to interrupt · ← 3 agents» и не отправленный ввод (директор 22:12, a5) ─────────────
A5_PODVAL = ['● Состояние сохранено', '✻ Cogitated for 1m 27s · done 9:28 PM', '❯ /compact сохрани роль ведущей №7 и правила ночи', '  ⏵⏵ accept edits on (shift+tab to cycle) · esc to interrupt · ← 3 agents']


def test_podval_s_fonovymi_agentami_ne_rabota_okno_a5_s_nenazhatym_enter_vidno():
    assert O.rabotaet(A5_PODVAL) is False
    assert O.sostoyanie(A5_PODVAL, '22:10')[0] == 'vvod'      # раньше «занято» из-за подвала с агентами — окно 29 минут не попадало ни в один список
    assert O.sostoyanie(A5_PODVAL[:2] + ['❯ ', '  ⏵⏵ accept edits on (shift+tab to cycle) · esc to interrupt · ← 3 agents'], '22:10') == ('prostoj', 42, '● Состояние сохранено')
    assert O.rabotaet(['  ⏵⏵ accept edits on (shift+tab to cycle) · 1 shell · esc to interrupt · ↓ to manage']) is False
    assert O.rabotaet(BUSY) is True      # обычный подвал без фоновых задач — как было
    assert O.rabotaet(['✢ Manifesting… (3m 4s · ↓ 3.6k tokens)', '❯ ', '  ⏵⏵ accept edits on (shift+tab to cycle) · esc to interrupt · ← 3 agents']) is True      # спиннер есть — работа при любом подвале


def test_komanda_pinka_i_enter_podval_s_agentami_ne_zanyatost(fake_tmux):
    log = fake_tmux['tmp'] / 'tmux.log'
    pane = '\n'.join(['● Готово', '✻ Cooked for 21s · done 5:40 PM', '❯ ', '  ⏵⏵ accept edits on (shift+tab to cycle) · esc to interrupt · ← 3 agents'])
    assert vypolnit(fake_tmux, O.komanda_pinka('work:remlab-a8', 'проверка'), pane=pane) == 0 and 'send-keys -t work:remlab-a8 Enter' in log.read_text(encoding='utf-8')
    busy = '\n'.join(['● Правлю', '✢ Manifesting… (3m 4s · ↓ 3.6k tokens)', '❯ ', '  ⏵⏵ accept edits on (shift+tab to cycle) · esc to interrupt · ← 3 agents'])
    assert vypolnit(fake_tmux, O.komanda_pinka('work:remlab-a8', 'проверка'), pane=busy) == 5


def test_vvod_tekst_iz_okna_i_iz_stroki_s_escape():
    assert O.vvod_tekst(A5_PODVAL) == '/compact сохрани роль ведущей №7 и правила ночи'
    assert O.vvod_tekst(['❯\xa0набираю', '  ⏵⏵']) == 'набираю'
    assert O.vvod_tekst(IDLE) == ''
    assert O.vvod_tekst([], '\x1b[39m❯ \x1b[2mподсказка\x1b[0m') == 'подсказка'      # (для vid=vvod сюда попадает только набранное)


def _vv(**kw):
    s = stroka('algor', 'work:remlab-a5', n='7', z='')
    s.update(vid='vvod', minuty=25, vvod_t='/compact сохрани роль', **kw)
    return s


def test_neotpravlennyj_vvod_pervyj_raz_zapominaem_tekst_menyaetsya_ne_zhmem_ne_menyaetsya_2_min_enter_i_stroka_direktoru():
    sost, vyz = {}, []
    zap = lambda m, k, v='': vyz.append((m, k)) or 0
    assert O.neotpravlennyj_vvod([_vv()], zap, sost, 1e6) == [] and vyz == []      # первый раз — только запомнили
    s2 = _vv()
    s2['vvod_t'] = '/compact сохрани роль и правила'      # текст изменился — человек печатает
    assert O.neotpravlennyj_vvod([s2], zap, sost, 1e6 + 300) == [] and vyz == []
    assert O.neotpravlennyj_vvod([s2], zap, sost, 1e6 + 360) == [] and vyz == []      # прошло меньше 2 мин с изменения
    r = O.neotpravlennyj_vvod([s2], zap, sost, 1e6 + 300 + 121)
    assert len(vyz) == 1 and 'send-keys -t "$p" Enter' in vyz[0][1] and vyz[0][0] == 'algor'
    assert r[0]['itog'] == 'Enter нажат' and r[0]['dir'].startswith('❗ окно algor work:remlab-a5: набранный текст «/compact сохрани роль и правила» стоит без отправки с 2 мин') and r[0]['kl'] == 'dir vvod algor work:remlab-a5'
    assert O.neotpravlennyj_vvod([s2], zap, sost, 1e6 + 300 + 121 + 300) == [] and len(vyz) == 1      # Enter не чаще раза в 10 мин
    assert len(O.neotpravlennyj_vvod([s2], zap, sost, 1e6 + 300 + 121 + 601)) == 1 and len(vyz) == 2


def test_neotpravlennyj_vvod_okno_zanyalos_ili_ochistilos_pamyat_sbrasyvaetsya_i_kody_otkaza():
    sost = {}
    zap = lambda m, k, v='': 5
    O.neotpravlennyj_vvod([_vv()], zap, sost, 1e6)
    assert 'vvod algor work:remlab-a5' in sost
    ok = stroka('algor', 'work:remlab-a5', n='7', z='')
    O.neotpravlennyj_vvod([ok], zap, sost, 1e6 + 60)
    assert 'vvod algor work:remlab-a5' not in sost
    O.neotpravlennyj_vvod([_vv()], zap, sost, 2e6)
    r = O.neotpravlennyj_vvod([_vv()], zap, sost, 2e6 + 130)
    assert r[0]['itog'].startswith('Enter не нажат: не готово к вводу') and 'enter_t' not in sost['vvod algor work:remlab-a5']      # отказ — не считается нажатием, повторим в следующий обход
    assert O.ITOG_KOD[7] and O.ITOG_KOD[4]


def test_komanda_enter_kody_i_nazhatie_dvazhdy_esli_tekst_ostalsya(fake_tmux):
    log = fake_tmux['tmp'] / 'tmux.log'
    kom = O.komanda_enter('work:remlab-a8')
    assert vypolnit(fake_tmux, kom, okna='work:remlab-a1', pane='❯ x') == 4
    assert vypolnit(fake_tmux, kom, pane='Do you want to?\nEnter to confirm') == 3
    assert vypolnit(fake_tmux, kom, pane='✢ Manifesting… (3m 4s · ↓ 3.6k tokens)\n❯ /compact abc') == 5      # идёт ход — не жмём
    assert vypolnit(fake_tmux, kom, pane='● Готово\n❯ \n  ⏵⏵ auto') == 7      # ввод уже пуст
    assert 'send-keys' not in log.read_text(encoding='utf-8')
    assert vypolnit(fake_tmux, kom, pane='\n'.join(A5_PODVAL)) == 0      # подвал с агентами — не занятость
    assert log.read_text(encoding='utf-8').count('send-keys -t work:remlab-a8 Enter') == 2      # текст остался (фейк не меняется) — второй Enter


def test_main_vvod_enter_okno_a5_i_stroka_direktoru(tmp_path, monkeypatch, capsys):
    import time
    okna = [okno('work', 'remlab-a5', ['● Состояние сохранено', '✻ Cogitated for 1m 27s · done 5:28 PM', '❯ /compact сохрани роль', '  ⏵⏵ accept edits on (shift+tab to cycle) · esc to interrupt · ← 3 agents'])]
    out, calls = _main_lest(tmp_path, monkeypatch, capsys, okna, sost={'vvod algor work:remlab-a5': {'sig': '/compact сохрани роль', 't': time.time() - 400}})
    assert any('send-keys -t "$p" Enter' in k and 'remlab-a5' in k and 'esc to interrupt' not in k for m, k in calls) or any('remlab-a5' in k and 'Enter; sleep 2' in k for m, k in calls)
    assert any('ИИ-директор' in k and 'набранный текст' in k for m, k in calls)


# ───────────── Z180-n28-2 (r14): слабый источник (Z → направление по реестру) не вытесняет сильного ─────────────
def test_a13_reestr_dayot_6_a_khod_i_pamyat_govoryat_2_vedushchij_2():
    a13 = stroka('algor', 'work:remlab-a13', n='6', z='Z163')      # в панели Z163, реестр даёт направление 6
    assert O.adresat(a13, VED7, {'a13': '2'})[0] == '2'      # ХОД «a2 → a13» — прямое назначение ведущего — выше реестра
    assert O.adresat_src(a13, VED7, {'a13': '2'})[1] == 'hod' and O.adresat_src(a13, VED7, {})[1] == 'sl'
    sost = {}
    O.kesh_vedushchih([a13], VED7, {'a13': '2'}, sost, 1_000_000)      # увидели ХОД — запомнили сильного
    assert sost['ved algor a13'] == {'n': '2', 't': 1_000_000, 'src': 'hod'}
    a13b = stroka('algor', 'work:remlab-a13', n='6', z='Z163')      # ХОД из окна обзора ушёл, остался только реестр
    O.kesh_vedushchih([a13b], VED7, {}, sost, 1_000_000 + 3600)
    assert O.adresat(a13b, VED7, {})[0] == '2' and O.adresat_src(a13b, VED7, {})[1] == 'kesh'      # запомненный сильный выше реестра
    assert sost['ved algor a13'] == {'n': '2', 't': 1_000_000, 'src': 'hod'}      # слабый источник память не перезаписал и срок не продлил


def test_silnyj_istochnik_perezapisyvaet_pamyat_a_slabyj_tolko_esli_silnogo_net():
    sost = {'ved algor a13': {'n': '2', 't': 1_000_000, 'src': 'sil'}}
    shapka = stroka('algor', 'work:remlab-a13', n=None, z='')
    shapka['vedN'] = '3'      # шапка теперь называет другого — сильный новый выигрывает
    O.kesh_vedushchih([shapka], VED7, {}, sost, 1_000_500)
    assert O.adresat(shapka, VED7)[0] == '3' and sost['ved algor a13'] == {'n': '3', 't': 1_000_500, 'src': 'sil', 'v': 2}
    sl = {'ved algor a9': {'n': '2', 't': 1_000_000, 'src': 'sl'}}
    s = stroka('algor', 'work:remlab-a9', n='6')
    O.kesh_vedushchih([s], VED7, {}, sl, 1_000_100)      # реестр по Z в память не пишется (1ч-в) и старую слабую запись не обновляет
    assert sl['ved algor a9'] == {'n': '2', 't': 1_000_000, 'src': 'sl'} and 'kesh' not in s and O.adresat_src(s, VED7)[1] == 'sl'
    staraya = {'ved algor a9': {'n': '2', 't': 1_000_000}}      # запись прежнего вида (без источника) — слабая, не действует
    s2 = stroka('algor', 'work:remlab-a9', n=None, z='')
    O.kesh_vedushchih([s2], VED7, {}, staraya, 1_000_100)
    assert 'kesh' not in s2 and O.adresat(s2, VED7) is None


def test_silnyj_zapomnennyj_starshe_12_chasov_ne_deistvuet_i_reestr_snova_vedet():
    sost = {'ved algor a13': {'n': '2', 't': 1_000_000, 'src': 'sil'}}
    a13 = stroka('algor', 'work:remlab-a13', n='6', z='Z163')
    O.kesh_vedushchih([a13], VED7, {}, sost, 1_000_000 + 13 * 3600)
    assert O.adresat(a13, VED7)[0] == '6' and 'kesh' not in a13 and 'ved algor a13' in sost      # Z163 видна — реестр на этот проход; старая сильная запись истекла


# ───────────── Z180-n33: запрос разрешения Claude Code дольше 2 мин (директор, a10) ─────────────
RAZR_A10 = ['● Запускаю прогон в фоне', ' Bash command', '', '   nohup ssh cpu1 python3 /home/azureuser/proba.py > /tmp/p.log 2>&1 &', '   Фоновый прогон на cpu1', '', ' Do you want to proceed?', ' ❯ 1. Yes', '   2. Yes, and don\'t ask again for nohup commands in /home/pakar', '   3. No, and tell Claude what to do differently (esc)', '', '  ⏵⏵ accept edits on (shift+tab to cycle)']


def test_razreshenie_tekst_komandy_iz_zaprosa_a_proza_i_ramki():
    assert O.razreshenie(RAZR_A10) == 'Bash command ⏎ nohup ssh cpu1 python3 /home/azureuser/proba.py > /tmp/p.log 2>&1 & ⏎ Фоновый прогон на cpu1'
    ramka = ['╭────────────╮', '│ Bash command │', '│   git push origin main │', '╰────────────╯', ' Do you want to proceed?', ' ❯ 1. Yes', '   2. No']
    assert O.razreshenie(ramka) == 'Bash command ⏎ git push origin main'
    assert O.razreshenie(['● Do you want to proceed? — спросил я владельца', '❯ 1. Yes был ответ', '❯ ']) is None      # проза
    assert O.razreshenie(['Do you want to proceed?', 'и всё']) is None      # нет пункта «1. Yes»
    assert O.razreshenie(IDLE) is None
    assert O.razreshenie(['Do you want to make this edit to a.py?', ' ❯ 1. Yes', '   2. No']) == '(текст запроса не виден)'


def test_sostoyanie_zapros_razresheniya_eto_dialog_a_razr_t_zapisyvaetsya_v_stroku_okna():
    assert O.sostoyanie(RAZR_A10, '23:10')[0] == 'dialog'
    out = vyvod('23:10', okno('work', 'remlab-a10', RAZR_A10, z='[рабочий a10 №3 от c2] Z286'))
    s = O.sobrat('algor', out)[0]
    assert s['vid'] == 'dialog' and s['razr_t'].startswith('Bash command ⏎ nohup ssh cpu1')


def _dlg(razr='Bash command ⏎ nohup x &'):
    s = stroka('algor', 'work:remlab-a10', n='3', z='Z286')
    s.update(vid='dialog', minuty=None, razr_t=razr)
    return s


def test_zhdut_razresheniya_pervyj_raz_zapominaem_2_min_stroka_direktoru_s_tekstom_komandy():
    sost = {}
    assert O.zhdut_razresheniya([_dlg()], sost, 1e6) == []
    assert O.zhdut_razresheniya([_dlg()], sost, 1e6 + 100) == []      # меньше 2 мин
    r = O.zhdut_razresheniya([_dlg()], sost, 1e6 + 130)
    assert len(r) == 1 and r[0][0].startswith('dir razr algor work:remlab-a10 ')
    assert r[0][1] == '❗ окно algor work:remlab-a10 (Z286): ждёт разрешения Claude Code уже 2 мин («Do you want to proceed?»), команда: «Bash command ⏎ nohup x &» — сам не нажимаю, решает человек'
    assert O.zhdut_razresheniya([_dlg('другая команда')], sost, 1e6 + 400) == []      # другой запрос — отсчёт заново
    assert O.zhdut_razresheniya([_dlg('другая команда')], sost, 1e6 + 400 + 125)[0][1].count('уже 2 мин') == 1


def test_zhdut_razresheniya_okno_ushlo_pamyat_sbrasyvaetsya_dialog_bez_zaprosa_ne_zhdet_cheloveka():
    sost = {}
    O.zhdut_razresheniya([_dlg()], sost, 1e6)
    assert 'razr algor work:remlab-a10' in sost
    O.zhdut_razresheniya([stroka('algor', 'work:remlab-a10', n='3')], sost, 1e6 + 60)
    assert 'razr algor work:remlab-a10' not in sost
    d = _dlg(None)      # «Enter to confirm» без запроса разрешения — не наш случай
    O.zhdut_razresheniya([d], sost, 1e6)
    assert O.zhdut_razresheniya([d], sost, 1e6 + 500) == [] and not sost


def test_main_zapros_razresheniya_stroka_direktoru_i_nichego_oknu(tmp_path, monkeypatch, capsys):
    import time
    okna = [okno('work', 'remlab-a10', RAZR_A10, z='[рабочий a10 №3 от c2] Z286')]
    out, calls = _main_lest(tmp_path, monkeypatch, capsys, okna, sost={'razr algor work:remlab-a10': {'sig': O.razreshenie(RAZR_A10), 't': time.time() - 400}})
    assert any('ИИ-директор' in k and 'ждёт разрешения Claude Code' in k and 'nohup ssh cpu1' in k for m, k in calls)
    assert not any('remlab-a10' in k and ('send-keys' in k or 'Enter' in k) and 'ИИ-директор' not in k for m, k in calls)      # окну ничего не жмём и не пишем


# ───────────── Z180-n33 1к: дефекты чужого глаза r14 (Д1–Д8), настоящие экраны ─────────────
PODVAL_A10 = '  ⏵⏵ accept edits on · 3 shells · esc to interrupt · ← 3 agents · ↓ to manage'


def test_d6_zhivoj_podval_a10_3_shells_esc_to_interrupt_agents_manage_ne_rabota(fake_tmux):
    ekran = ['● Сдал Z999, жду проверку', '', '✻ Brewed for 5m 18s · done 11:14 PM · 3 shells still running', '', '─' * 40, '❯\xa0', '─' * 40, '  Sonnet 5.5 · 5ч 79% · 7д 97%', PODVAL_A10]
    assert O.sostoyanie(ekran, '23:20')[0] == 'prostoj'
    for podval in ('  ⏵⏵ accept edits on · 1 shell · ← 3 agents · ↓ to manage', '  ⏵⏵ accept edits on (shift+tab to cycle) · ← 3 agents', '  ⏵⏵ accept edits on (shift+tab to cycle) · esc to interrupt · ← 1 agent'):
        assert O.sostoyanie(ekran[:-1] + [podval], '23:20')[0] == 'prostoj'
    assert O.sostoyanie(ekran[:-1] + ['  ⏵⏵ accept edits on (shift+tab to cycle) · esc to interrupt'], '23:20')[0] == 'zanyat'      # настоящий ход: «esc to interrupt» без фоновых задач
    kom = O.komanda_pinka('work:remlab-a8', 'x')
    assert vypolnit(fake_tmux, kom, pane='\n'.join(ekran)) == 0      # в bash тот же подвал не «занято» (код 5 не уходит)


def test_d7_tsitata_v_vyvode_instrumenta_ne_spinner(fake_tmux):
    podval = '  ⏵⏵ accept edits on (shift+tab to cycle)'
    a3 = ['  ⎿  [22:12] директор: подвал «x · esc to interrupt · ← 3 agents» не работа', '', '✻ Cooked for 41s · done 11:30 PM', '❯\xa0', podval]
    a4 = ['  ⎿  ✻ Thinking… (3m 4s · esc to interrupt)', '', '✻ Cooked for 41s · done 11:30 PM', '❯\xa0', podval]
    assert O.sostoyanie(a3, '23:35')[0] == 'prostoj' and O.sostoyanie(a4, '23:35')[0] == 'prostoj'
    assert O.sostoyanie(['  ⎿  Running… (12s)', '❯ ', podval], '23:35')[0] == 'zanyat'      # настоящий ход инструмента
    assert O.sostoyanie(['✻ Thinking… (3m 4s · esc to interrupt)', '❯ ', podval], '23:35')[0] == 'zanyat'
    assert vypolnit(fake_tmux, O.komanda_pinka('work:remlab-a8', 'x'), pane='\n'.join(a4)) == 0      # bash тоже не видит цитату как работу


def test_d1_proza_i_tsitata_do_you_want_to_ne_dialog():
    podval = '  ⏵⏵ accept edits on (shift+tab to cycle)'
    e1 = ['● Спросил у владельца: Do you want to proceed? — он ответил 1. Yes', '', '✻ Cooked for 41s · done 11:30 PM', '❯\xa0', '', podval]
    e2 = ['  ⎿  == remlab-a10', '     Do you want to proceed?', '     ❯ 1. Yes', '     2. No', '     Esc to cancel · Tab to amend', '✻ Thinking… (14s · esc to interrupt)', '❯\xa0', '  ⏵⏵ accept edits on (shift+tab to cycle) · esc to interrupt']
    assert O.sostoyanie(e1, '23:35')[0] == 'prostoj' and O.sostoyanie(e2, '23:35')[0] == 'zanyat'
    e3 = ['  ⎿  == remlab-a10', '     Do you want to proceed?', '     ❯ 1. Yes', '     2. No', '     Esc to cancel · Tab to amend', '', '✻ Cooked for 41s · done 11:30 PM', '❯\xa0', podval]      # цитата, ход стоит
    assert O.sostoyanie(e3, '23:35')[0] == 'prostoj'
    assert O.sostoyanie(RAZR_A10, '23:35')[0] == 'dialog'      # настоящий запрос по-прежнему диалог
    assert O.sostoyanie(['Do you trust this folder?', ' ❯ 1. Yes, proceed', '   2. No, exit', ' Enter to confirm · Esc to cancel'], '23:35')[0] == 'dialog'


def test_d2_zapros_plana_i_mcp_lovyatsya_razreshenie():
    plan = ['● Я составил план.', ' Would you like to proceed?', ' ❯ 1. Yes, auto-accept edits', '   2. Yes, manually approve edits', '   3. No, keep planning', ' ctrl-g to edit in Notepad · Esc to cancel']
    assert O.sostoyanie(plan, '23:35')[0] == 'dialog' and O.razreshenie(plan) == '(текст запроса не виден)'
    mcp = ['● mcp__x(a)', ' Do you want to use mcp__x__tool?', ' ❯ 1. Yes', '   2. No', ' Esc to cancel']
    assert O.sostoyanie(mcp, '23:35')[0] == 'dialog' and O.razreshenie(mcp) == '(текст запроса не виден)'


def test_d3_komanda_zaprosa_bez_preduprezhdeniya_pro_amper():
    ekran = ['● Запускаю', ' Bash command', '', "   r 'cd x && echo bg'", '   Фон', '╌╌╌╌╌╌╌╌╌╌╌╌', ' This command uses the `&` background operator, which defers execution', '', ' Do you want to proceed?', ' ❯ 1. Yes', '   2. No']
    assert O.razreshenie(ekran) == "Bash command ⏎ r 'cd x && echo bg' ⏎ Фон"


def test_d4_novyj_zapros_v_tom_zhe_okne_novaya_stroka_direktoru_v_khod():
    a = O.zhdut_razresheniya([_dlg('cmd X')], {'razr algor work:remlab-a10': {'sig': 'cmd X', 't': 1e6 - 400}}, 1e6)
    b = O.zhdut_razresheniya([_dlg('cmd Y')], {'razr algor work:remlab-a10': {'sig': 'cmd Y', 't': 1e6 - 400}}, 1e6)
    assert a[0][0] != b[0][0] and a[0][0].startswith('dir razr algor work:remlab-a10 ')


def test_d5_vvod_podpis_po_vsemu_tekstu_i_okna_direktora_bez_enter():
    dlinnyj = 'x' * 250
    assert O.vvod_tekst(['❯ ' + dlinnyj + ' a']) != O.vvod_tekst(['❯ ' + dlinnyj + ' b'])      # хвост после 200-го знака виден
    zapuski = []

    def zapusk(m, k, v='', taimaut=0):
        zapuski.append(k)
        return 0
    for okno_ in ('рабочие:r13', 'common:tg-remlab', 'common:sovetnik-remlab'):
        s = stroka('algor', okno_, mins=None, n='1', vid='vvod')
        s['vvod_t'] = '[директор] черновик'
        sost = {f'vvod algor {okno_}': {'sig': '[директор] черновик', 't': 1e6 - 400}}
        r = O.neotpravlennyj_vvod([s], zapusk, sost, 1e6)
        if okno_ == 'рабочие:r13':
            assert r and r[0]['itog'] == 'Enter нажат' and zapuski
        else:
            assert r and r[0]['itog'].startswith('Enter не нажат: окно директора или советника') and len(zapuski) == 1      # новых вызовов нет


def test_d8_tsitata_hooka_v_prodolzhenii_otveta_ne_hook_i_esc_ne_idet_v_okno_s_tekstom(fake_tmux):
    podval = '  ⏵⏵ accept edits on (shift+tab to cycle)'
    e = ['● Вот пример:', '  ✢ Flambéing… (running Stop hook · 34m 52s)', '', '✻ Cooked for 41s · done 11:30 PM', '❯\xa0', podval]
    assert O.sostoyanie(e, '23:35')[0] == 'prostoj'
    nastoyashchij = ['✻ Cooked for 41s · done 11:30 PM', '● Сдал', '✢ Flambéing… (running Stop hook · 34m 52s)', '❯ ', podval]
    assert O.sostoyanie(nastoyashchij, '23:35')[0] == 'hook'
    kom = O.komanda_esc('work:remlab-a8')
    assert vypolnit(fake_tmux, kom, okna='work:remlab-a8', pane='\n'.join(HOOK_34[1:3] + ['❯ набираю ответ', podval])) == 6      # человек печатает — Esc не шлём


# ───────────── Z180-n33 1к: доставка (r14, otchet-dostavka Д9–Д14) ─────────────
def test_d9_kod_3_tolko_dlya_dialoga_vnizu_ekrana_tsitata_i_staryj_dialog_vyshe_vvoda_ne_blokiruyut(fake_tmux):
    kom = O.komanda_pinka('work:remlab-a8', 'x')
    prosa = ['● В диалоге внизу пишет Esc to cancel · Tab to amend — это я цитирую', '', '✻ Cooked for 41s · done 11:30 PM', '❯ ']
    staryj = ['Enter to confirm · Esc to cancel', '(старый диалог, закрыт)', '● работа продолжена', '❯ ']
    assert vypolnit(fake_tmux, kom, pane='\n'.join(prosa)) == 0 and vypolnit(fake_tmux, kom, pane='\n'.join(staryj)) == 0
    assert vypolnit(fake_tmux, kom, pane='\n'.join(RAZR_A10[:-2] + [' Esc to cancel · Tab to amend'])) == 3      # настоящий запрос разрешения — 3
    assert vypolnit(fake_tmux, kom, pane='\n'.join(['Do you trust this folder?', ' ❯ 1. Yes, proceed', '   2. No, exit', ' Enter to confirm · Esc to cancel'])) == 3
    assert vypolnit(fake_tmux, O.komanda_enter('work:remlab-a8'), pane='\n'.join(prosa)) == 7      # Enter: окно не в диалоге, ввод пуст


def test_d10_d11_d14_tekst_s_defisom_tochkoj_s_zapyatoj_i_proverkoj_enter():
    kom = O.komanda_pinka('work:remlab-a8', '- пункт;')
    assert 'send-keys -t "$p" -l -- ' in kom and "'- пункт; '" in kom      # «--» от флага, «;» не в конце
    assert "'пункт.'" in O.komanda_pinka('work:remlab-a8', 'пункт.')      # без «;» текст не меняется
    assert 'Enter || exit 1; sleep 2;' in kom and kom.count('tmux send-keys -t "$p" Enter') == 2      # Enter, через 2 с проверка: текст остался и хода нет — ещё раз


def test_d13_zapis_v_khod_cherez_hod_vremya_metka_po_londonu_perenos_v_odnu_stroku(tmp_path, monkeypatch):
    monkeypatch.setattr(O, 'HOD_ZAPIS', os.path.join(os.path.dirname(O.__file__), 'hod_vremya.py'))
    fajl = tmp_path / 'hod.txt'
    tekst = 'первая\nвторая "кавычки" 100% $(date) \'апостроф\''

    def zapusk(m, k, v='', taimaut=0):
        return subprocess.run(['bash', '-c', k], env=dict(os.environ, HOD_FAJL=str(fajl)), capture_output=True, text=True).returncode
    assert O.pisat_direktoru([('k', tekst)], zapusk, {}, 1e6) == [(tekst, 'записано в ХОД')]
    stroki = fajl.read_text(encoding='utf-8').splitlines()
    assert len(stroki) == 1 and re.match(r'^\[\d\d:\d\d\] ИИ-директор первая', stroki[0])
    assert '"кавычки" 100% $(date) \'апостроф\'' in stroki[0]


def test_d1_d5_dobavka_prosa_bez_vvoda_nizhe_i_podpis_vvoda_iz_prompt_e():
    assert O.sostoyanie(['● Цитирую диалог: Esc to cancel · Tab to amend', 'и всё, ввода ниже нет'], '23:35')[0] != 'dialog'      # проза «● » сама по себе не диалог
    assert O.sostoyanie(['  ⎿  Esc to cancel · Tab to amend', 'и всё, ввода ниже нет'], '23:35')[0] != 'dialog'
    dlinnyj = 'x' * 250
    assert O.vvod_tekst([], '❯ ' + dlinnyj + ' a') != O.vvod_tekst([], '❯ ' + dlinnyj + ' b')      # подпись по всему тексту и в ветке с escape-кодами


def test_d9_proza_s_esc_to_cancel_bez_vvoda_nizhe_ne_dialog_dlya_bash(fake_tmux):
    kom = O.komanda_pinka('work:remlab-a8', 'x')
    assert vypolnit(fake_tmux, kom, pane='● Цитирую: Esc to cancel · Tab to amend\nконец') == 0
    assert vypolnit(fake_tmux, kom, pane='  ⎿  Esc to cancel · Tab to amend\nконец') == 0


def test_n1_dialog_na_korotkoj_paneli_pustye_stroki_ne_schitayutsya(fake_tmux):
    pusto = [''] * 20
    trust = ['Do you trust this folder?', ' ❯ 1. Yes, proceed', '   2. No, exit', ' Enter to confirm · Esc to cancel']
    assert vypolnit(fake_tmux, O.komanda_pinka('work:remlab-a8', 'x'), pane='\n'.join(trust + pusto)) == 3
    assert vypolnit(fake_tmux, O.komanda_enter('work:remlab-a8'), pane='\n'.join(trust + pusto)) == 3
    spinner = ['✻ Thinking… (3m 4s · esc to interrupt)', '❯ ']
    assert vypolnit(fake_tmux, O.komanda_pinka('work:remlab-a8', 'x'), pane='\n'.join(spinner + pusto)) == 5      # занято видно и под пустыми строками


def test_propuskaemye_mashiny_chitaet_pervoe_slovo_i_ne_padaet_bez_fajla(tmp_path):
    f = tmp_path / 'propusk.txt'
    f.write_text('algor до 03:00\n# common\n\n  router\nneizvestnaya до 01:00\n', encoding='utf-8')
    assert O.propuskaemye_mashiny(str(f)) == {'algor', 'router'}
    assert O.propuskaemye_mashiny(str(tmp_path / 'net.txt')) == set()


def test_main_mashina_iz_propuska_ne_poluchaet_pinkov_a_drugie_poluchayut(tmp_path, monkeypatch, capsys):
    okna = [okno('work', 'remlab-a8', prostoj('5:40 PM'), z='[рабочий a8 №3 от a5] Z286')]
    f = tmp_path / 'propusk.txt'
    f.write_text('algor до 03:00\n', encoding='utf-8')
    monkeypatch.setattr(O, 'PROPUSK', str(f))
    out, calls = _main_lest(tmp_path, monkeypatch, capsys, okna)
    assert not [c for c in calls if 'send-keys' in c[1] or 'стоит' in c[1]]      # лимит ≥97 % — окну, ведущему и директору про этот простой не пишем
    assert 'пинки не шлём' in out and 'algor' in out
    f.write_text('# никого\n', encoding='utf-8')
    out2, calls2 = _main_lest(tmp_path, monkeypatch, capsys, okna)
    assert [c for c in calls2 if 'send-keys' in c[1]] and 'пинки не шлём' not in out2


@pytest.fixture(autouse=True)
def _bez_boevogo_propuska(tmp_path, monkeypatch):
    monkeypatch.setattr(O, "PROPUSK", str(tmp_path / "net-propuska.txt"))      # боевой pinok-propusk.txt машины тестам не мешает


def test_n7_okno_s_imenem_remlab_i_brifom_v_chuzhoj_papke_vidno_a_bez_brifa_net():
    brif = '[рабочий c5 common] Z177'
    assert O.okno_remlab('common', 'remlab-c5', '/home/common', brif) is True      # c5 стоял в /home/common — обход его не видел (r14, сверка 30.12)
    assert O.okno_remlab('common', 'remlab-c5', '/home/common', '') is False and O.okno_remlab('common', 'remlab-c5', '/home/common') is False
    assert O.okno_remlab('common', 'remlab-c5', '/home/common/engine-perf', '[ведущий №1] напр') is False      # чужой проект без брифа remlab — по-прежнему не наше
    assert O.okno_remlab('common', 'bash', '/home/common', brif) is False and O.okno_remlab('рабочие', 'sovetnik-remlab', '/home/common', brif) is False      # без имени remlab-<буква><номер> бриф сам не делает окно нашим; советник — не рабочий


def test_n7_obhod_vidit_okno_s_brifom_v_chuzhoj_papke():
    out = vyvod('18:05', okno('common', 'remlab-c5', prostoj('5:40 PM'), z='[рабочий c5 common] Z177', cwd='/home/common', i='@1'), okno('common', 'remlab-c9', prostoj('5:40 PM'), cwd='/home/common', i='@2'))
    assert [s['okno'] for s in O.sobrat('common', out)] == ['common:remlab-c5']


def test_lestnica_staryj_sig_v_sostoyanii_no_done_svezhee_zamera_prostoj_idyot_s_done_a_ne_s_nulya():
    vyz, zapusk = _vyz()
    sost = {}
    s = stroka(mins=7)
    s['ekran'] = 'aaa'
    assert O.lestnica([s], VED7, {}, zapusk, 1e6, sost)[0]['okno'] == 'отправлено'      # простой №1, пинок окну
    s2 = stroka(mins=10)      # потом окно поработало, закончило 10 мин назад; прошлый замер — 20 мин назад (обход его не видел: окно не стояло ≥6 мин)
    s2['ekran'] = 'bbb'
    r = O.lestnica([s2], VED7, {}, zapusk, 1e6 + 20 * 60, sost)[0]
    assert r['min'] == 10 and r['okno'] == 'отправлено'      # прошло ≥15 мин с прошлого пинка: простой идёт 10 мин, а не 0 (круг 02:15 30.12: c2, c5)


def test_lestnica_novyj_ekran_srazu_posle_zamera_vse_ravno_s_nulya_kak_ran_she():
    vyz, zapusk = _vyz()
    sost = {}
    s = stroka(mins=7)
    s['ekran'] = 'aaa'
    O.lestnica([s], VED7, {}, zapusk, 1e6, sost)
    s2 = stroka(mins=40)
    s2['ekran'] = 'bbb'
    assert O.lestnica([s2], VED7, {}, zapusk, 1e6 + 300, sost)[0]['min'] == 0      # done не обновилось (40 мин при 5 мин с замера) — работа без «done», с нуля
    s3 = stroka(mins=7)      # 7 мин при 5 мин с замера: «done» старше прошлого замера — работа без свежего «done», с нуля
    s3['ekran'] = 'ccc'
    assert O.lestnica([s3], VED7, {}, zapusk, 1e6 + 600, sost)[0]['min'] == 0


def _posle_pinka(mins2, proshlo_s, mins1=12):
    """Окно простояло mins1 мин (экран aaa, пинок), потом поработало; через proshlo_s секунд простой mins2 мин на другом экране → минуты простоя в лестнице."""
    vyz, zapusk = _vyz()
    sost = {}
    s = stroka(mins=mins1)
    s['ekran'] = 'aaa'
    O.lestnica([s], VED7, {}, zapusk, 1e6, sost)
    s2 = stroka(mins=mins2)
    s2['ekran'] = 'bbb'
    return O.lestnica([s2], VED7, {}, zapusk, 1e6 + proshlo_s, sost)[0]['min']


def test_lestnica_done_v_tu_zhe_i_sleduyushchuyu_minutu_posle_zamera_tozhe_svezhee_r14_n1():
    assert _posle_pinka(10, 600) == 10      # c2 02:05→02:15: замер 12 мин, done в ту же минуту — таблица 10
    assert _posle_pinka(9, 600) == 9        # done минутой позже — 9
    assert _posle_pinka(8, 600) == 8 and _posle_pinka(7, 600) == 7


def test_lestnica_novyj_ekran_a_done_to_zhe_ne_svezhee_s_nulya_r14_n1():
    assert _posle_pinka(22, 600) == 0      # те же 12 + 10 = 22 мин: «done» то же, экран плавает — работа без done, с нуля
    assert _posle_pinka(21, 600) == 0      # дрожание часов −1 мин
    assert _posle_pinka(13, 600) == 0      # done старее замера на 3 мин
    assert _posle_pinka(12, 600) == 0      # done старее прошлого замера больше чем на минуту — работа без свежего done
    assert _posle_pinka(11, 600) == 11     # ровно минута запаса на минутное разрешение done


def test_lestnica_sostoyanie_bez_polya_t_staroe_povedenie_bez_oshibki_r14_n1():
    vyz, zapusk = _vyz()
    s = stroka(mins=10)
    s['ekran'] = 'bbb'
    sost = {f'lest {s["mashina"]} {s["okno"]}': {'sig': 'aaa', 'm': 12, 'ep_t': 1e6 - 720, 'r1_t': 1e6 - 720}}      # состояние до 1п: замера t нет
    assert O.lestnica([s], VED7, {}, zapusk, 1e6 + 600, sost)[0]['min'] == 0


def test_1t_zagolovok_progona_format_i_london_a_ne_utc():
    import datetime as dt
    assert O.zagolovok_progona(dt.datetime(2026, 12, 30, 3, 9, 41, tzinfo=dt.timezone.utc)) == '[03:09] обход'      # зима: Лондон = UTC
    assert O.zagolovok_progona(dt.datetime(2026, 7, 1, 23, 30, tzinfo=dt.timezone.utc)) == '[00:30] обход'      # лето: BST, час вперёд и день уже другой — не часы UTC
    assert re.fullmatch(r'\[\d{2}:\d{2}\] обход', O.zagolovok_progona())      # без аргумента — часы машины через hod_vremya, не от агента


def test_1t_zagolovok_beretsya_iz_hod_vremya_seychas(tmp_path, monkeypatch, capsys):
    import datetime as dt
    import hod_vremya
    monkeypatch.setattr(hod_vremya, 'seychas', lambda: dt.datetime(2026, 12, 30, 4, 7, tzinfo=hod_vremya.LONDON))
    txt, _ = _main_bez_pinkov(tmp_path, monkeypatch, capsys, (0, '', ''))
    assert txt.splitlines()[0] == '[04:07] обход'      # первая строка прогона — до таблицы и до строк про простой
    assert 'work:remlab-a14' in txt


def test_1t_json_i_snimok_bez_zagolovka(tmp_path, monkeypatch, capsys):
    out = vyvod('18:05', okno('work', 'remlab-a1', BUSY, z='[рабочий a1 algor] Z1'))
    monkeypatch.setattr(O, 'MASHINY', ('algor',))
    monkeypatch.setattr(O, 'STATE', str(tmp_path / 'st.json'))
    monkeypatch.setattr(O, 'WFILE', str(tmp_path / 'zh.json'))
    sys.modules['napr'] = types.SimpleNamespace(zapusk=lambda m, k, v='', taimaut=0: (0, out, ''))
    assert O.main(['--json']) == 0
    txt = capsys.readouterr().out
    assert not txt.startswith('[') and json.loads(txt)['rows']      # obhod-sobytie читает весь вывод как JSON
    O.main(['--snimok'])
    assert not re.match(r'\[\d{2}:\d{2}\] обход$', capsys.readouterr().out.splitlines()[0])


OB_SH = "/bin/bash -c source /home/x/.claude/shell-snapshots/snapshot-bash-1.sh 2>/dev/null || true && eval 'komanda'"


def _sh(*listy):
    """Секция @@@S окна: обёртка шелла и листья (args, возраст с, cpu) — как печатает SNIPPET_SHELL."""
    s = ['@@@S', '100|1|100000|0.0|Ss|' + OB_SH]
    for i, (a, v, c) in enumerate(listy):
        s.append('%d|100|%d|%s|S|%s' % (200 + i, v, c, a))
    return '\n'.join(s) + '\n'


def test_n35_snippet_dobavlyaet_derevo_shella_tolko_oknam_s_podvalom_shell_i_bash_ego_prinimaet():
    assert '@@@S' in O.SNIPPET and "grep -qE '[0-9]+ shells?'" in O.SNIPPET and O.SNIPPET.rstrip().endswith('done')
    r = subprocess.run(['bash', '-n'], input=O.SNIPPET, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_n35_razbor_skladyvaet_derevo_shella_v_okno():
    _, okna = O.razbor(vyvod('18:05', okno('work', 'remlab-a1', _fon('')) + _sh(('cat', 10800, '0.0'))))
    assert len(okna) == 1 and okna[0]['sh'][0].startswith('100|1|') and len(okna[0]['sh']) == 2 and okna[0]['tail'][0].startswith('● Жду')


def test_n35_myortvyj_shell_v_podvale_delaet_fon_prostoem_s_prichinoj_a_zhivoj_ostaetsya_fonom():
    mertv = vyvod('18:05', okno('work', 'remlab-a3', _fon('')) + _sh(('cat', 10800, '0.0')))
    s = O.sobrat('algor', mertv)[0]
    assert s['vid'] == 'prostoj' and s['minuty'] == 25 and 'cat' in s['shell_mertv']
    assert 'фоновый шелл мёртв' in O.podpis(s) and 'но он мёртв' in O.prichina(s)
    zhiv = vyvod('18:05', okno('work', 'remlab-a3', _fon('')) + _sh(('sleep 2580', 100, '0.0')))
    s = O.sobrat('algor', zhiv)[0]
    assert s['vid'] == 'fon' and s['shell_mertv'] == ''
    mlad = vyvod('18:05', okno('work', 'remlab-a3', _fon('')) + _sh(('cat', 60, '0.0')))      # шелл моложе порога — не мёртв
    assert O.sobrat('algor', mlad)[0]['vid'] == 'fon'


def test_n35_podval_s_monitorom_ne_perebivaetsya_myortvym_shellom():
    mon = _fon('')
    mon[3] = '  ⏵⏵ auto mode on · 1 shell · 1 monitor · ↓ to manage'
    s = O.sobrat('algor', vyvod('18:05', okno('work', 'remlab-a3', mon) + _sh(('cat', 10800, '0.0'))))[0]
    assert s['vid'] == 'fon'      # монитор — настоящая работа, шелл не решает
    s = O.sobrat('algor', vyvod('18:05', okno('work', 'remlab-a3', _fon(''))))[0]
    assert s['vid'] == 'fon'      # дерева нет (модуль не сработал/шелл ушёл) — как раньше


def test_n35_ps_pakardev_nuzhen_tolko_dlya_ssh(monkeypatch):
    zv = []
    mertv_cat = vyvod('18:05', okno('work', 'remlab-a3', _fon('')) + _sh(('cat', 10800, '0.0')))
    O.sobrat('algor', mertv_cat, lambda: zv.append(1))
    assert zv == []      # без ssh ps pakardev не нужен
    ssh = vyvod('18:05', okno('work', 'remlab-a3', _fon('')) + _sh(('ssh pakar@192.168.0.44 sleep 5000', 10800, '0.0')))
    O.sobrat('algor', ssh, lambda: zv.append(1) or None)
    assert zv == [1]
    monkeypatch.setattr(O, 'MASHINY', ('algor',))
    st, osh = O.opros(lambda m, k, v: (0, mertv_cat), (), None)
    assert [s['vid'] for s in st] == ['prostoj'] and osh == []      # опрос машины собирает дерево шелла и считает мёртвым


def test_n35_opros_beryot_ps_pakardev_odin_raz_i_otlichaet_zhivuyu_ssh_komandu_ot_propavshej(monkeypatch):
    monkeypatch.setattr(O, 'MASHINY', ('algor', 'common', 'pakardev'))
    okna = vyvod('18:05', okno('work', 'remlab-a3', _fon('')) + _sh(('ssh pakar@192.168.0.44 sleep 5000; echo marker-dolgoj-komandy', 10800, '0.0')), okno('work', 'remlab-a4', _fon('')) + _sh(('ssh pakar@192.168.0.44 sleep 5000; echo marker-dolgoj-komandy', 10800, '0.0')))
    vyz = []

    def zapusk(m, k, v):
        vyz.append((m, v == O.SZ.SNIPPET_UDALENNYE))
        if v == O.SZ.SNIPPET_UDALENNYE:
            return 0, PS_PAKARDEV
        return (0, okna) if m in ('algor', 'common') else (0, '@@@NOW 18:05\n')
    global PS_PAKARDEV
    PS_PAKARDEV = '  500 1 9000 0.0 S sleep 5000; echo marker-dolgoj-komandy\n'
    st, _ = O.opros(zapusk, (), None)
    assert [s['vid'] for s in st] == ['fon'] * 4 and sum(1 for x in vyz if x[1]) == 1      # ps pakardev снят один раз на все окна
    vyz.clear()
    PS_PAKARDEV = '  1 0 100 0.0 S init\n'
    st, _ = O.opros(zapusk, (), None)
    assert [s['vid'] for s in st] == ['prostoj'] * 4 and sum(1 for x in vyz if x[1]) == 1      # команды на pakardev нет — ssh мёртв


def test_n35_ps_pakardev_ne_otvetil_ssh_ostaetsya_neizvestnym_a_ne_mertvym(monkeypatch):
    monkeypatch.setattr(O, 'MASHINY', ('algor',))
    okna = vyvod('18:05', okno('work', 'remlab-a3', _fon('')) + _sh(('ssh pakar@192.168.0.44 sleep 5000; echo marker-dolgoj-komandy', 10800, '0.0')))

    def zapusk(m, k, v):
        if v == O.SZ.SNIPPET_UDALENNYE:
            return 255, '  1 0 100 0.0 S init\n'      # ssh к pakardev упал, но вывод похож на ps
        return 0, okna
    st, _ = O.opros(zapusk, (), None)
    assert [s['vid'] for s in st] == ['fon']


def test_n35_myortvyj_shell_srok_s_ekrana_ne_zashchishchaet_r14_n1r1():
    for sroka in (', до 18:30', ' (пересчёт, срок 01:00 уже прошёл)'):
        s = O.sobrat('algor', vyvod('18:05', okno('work', 'remlab-a4', _fon(sroka)) + _sh(('cat', 10800, '0.0'))))[0]
        assert s['vid'] == 'prostoj' and 'cat' in s['shell_mertv'], sroka
        z = O.sobrat('algor', vyvod('18:05', okno('work', 'remlab-a4', _fon(sroka)) + _sh(('sleep 2580', 100, '0.0'))))[0]
        assert z['vid'] == 'fon' and z['shell_mertv'] == '', sroka      # живой шелл со сроком — по-прежнему фон


# ───────────── Z180-n33 1ч (r14): ведущий a14/a15/a8 прыгал №3↔№4↔№7 ─────────────
def test_1ch_rassylka_c1_o_vlitii_ne_razdacha_okon():
    rassylka = '[04:02] c1 №4 → c2 №3, a14, a16, r14: КОПИЯ ГОТОВА, жду К ВЛИВАНИЮ\n'
    assert O.ucheniki_iz_hod(rassylka, VED7) == {}      # ведущий №3 с номером в адресах — рассылка коллегам
    assert O.ucheniki_iz_hod('[04:08] c1 №4 → c2 №3, a1, a8, a10, d1, a11, a16: ЛК-добавки собраны\n', VED7) == {}
    assert O.ucheniki_iz_hod('19:00 c2 №3 → a14, a8\n', VED7) == {'a14': '3', 'a8': '3'}      # номер у отправителя — обычная раздача
    assert O.ucheniki_iz_hod('19:00 c2 → a14, a8 №9\n', VED7) == {'a14': '3', 'a8': '3'}      # «№9» у рабочего — не ведущий, не рассылка
    assert O.ucheniki_iz_hod(rassylka + '19:10 c2 → a14\n', VED7) == {'a14': '3'}      # раздача после рассылки — берём её, рассылка не мешает


def test_1ch_hod_ne_zatiraet_pamyat_iz_shapki_i_pomechen_istochnikom_hod():
    s = stroka('algor', 'work:remlab-a14', n='3', z='')
    s['vedN'] = '3'      # шапка в панели: №3
    sost = {}
    O.kesh_vedushchih([s], VED7, {}, sost, 1_000_000)
    assert sost['ved algor a14'] == {'n': '3', 't': 1_000_000, 'src': 'sil', 'v': 2}
    bez_shapki = stroka('algor', 'work:remlab-a14', n='3', z='')
    O.kesh_vedushchih([bez_shapki], VED7, {'a14': '4'}, sost, 1_000_600)      # шапка ушла, ХОД называет №4 — память из шапки выше
    assert O.adresat_src(bez_shapki, VED7, {'a14': '4'}) == ((('3', 'common', 'common:remlab-c2')), 'kesh')
    assert sost['ved algor a14'] == {'n': '3', 't': 1_000_000, 'src': 'sil', 'v': 2}      # ХОД её не затёр и срок не продлил
    novyj = stroka('algor', 'work:remlab-a15', n='6', z='')
    sost2 = {}
    O.kesh_vedushchih([novyj], VED7, {'a15': '3'}, sost2, 1_000_000)
    assert sost2['ved algor a15'] == {'n': '3', 't': 1_000_000, 'src': 'hod'}      # из ХОД — помечено «hod», не «sil»
    O.kesh_vedushchih([novyj], VED7, {'a15': '7'}, sost2, 1_000_300)
    assert sost2['ved algor a15'] == {'n': '7', 't': 1_000_300, 'src': 'hod'}      # новый ХОД перезаписывает память из ХОД
    pust = stroka('algor', 'work:remlab-a15', n='6', z='')
    O.kesh_vedushchih([pust], VED7, {}, sost2, 1_000_400)
    assert O.adresat_src(pust, VED7, {}) == (('7', 'algor', 'work:remlab-a5'), 'kesh')      # ХОД ушёл из окна обзора — память из ХОД выше реестра (№6)


# ───────────── Z180-n33 1ц (r14, a3/a4/a5w1): «ждёт ввода» без done после сжатия контекста — простой от первого вида ─────────────
def _zh(okno_='work:remlab-a3', ekran='e1'):
    s = stroka('algor', okno_, mins=None, n='7', z='', vid='zhdet')
    s['ekran'], s['last'] = ekran, 'Task still running'
    return s


def test_1ts_zhdet_minuty_ot_pervogo_vida_smena_ekrana_nachinaet_zanovo():
    sost = {}
    s = _zh()
    assert O.zhdet_v_prostoj([s], sost, 1_000_000) == 1
    assert (s['vid'], s['minuty'], s['zhdet_s']) == ('prostoj', 0, True) and sost['zh algor work:remlab-a3'] == {'t': 1_000_000, 'sig': 'e1'}
    s2 = _zh()
    O.zhdet_v_prostoj([s2], sost, 1_000_000 + 7 * 60 + 30)
    assert s2['minuty'] == 7 and sost['zh algor work:remlab-a3']['t'] == 1_000_000      # первый вид не двигается
    s3 = _zh(ekran='e2')
    O.zhdet_v_prostoj([s3], sost, 1_000_000 + 9 * 60)
    assert s3['minuty'] == 0 and sost['zh algor work:remlab-a3'] == {'t': 1_000_000 + 9 * 60, 'sig': 'e2'}      # экран изменился — окно шевелилось


def test_1ts_zhdet_bez_ekrana_tozhe_prostoj_zaglushka_a_rabota_sbrasyvaet_klyuch():
    sost = {}
    bez = _zh(ekran=None)
    assert O.zhdet_v_prostoj([bez], sost, 1e6) == 1 and bez['vid'] == 'prostoj' and sost['zh algor work:remlab-a3']['sig'] == 'bez-ekrana'      # экран из одной строки «● Task … background» (r14: 0 из 82)
    bez2 = _zh(ekran=None)
    O.zhdet_v_prostoj([bez2], sost, 1e6 + 5 * 60)
    assert bez2['minuty'] == 5      # заглушка не меняется — минуты идут
    nastoyashchij = _zh(ekran='e9')
    O.zhdet_v_prostoj([nastoyashchij], sost, 1e6 + 6 * 60)
    assert nastoyashchij['minuty'] == 0      # появился настоящий экран — окно шевелилось, счёт заново
    zanyat = stroka('algor', 'work:remlab-a3', vid='zanyat', mins=None)
    O.zhdet_v_prostoj([zanyat], sost, 1e6 + 7 * 60)
    assert sost == {}      # окно поработало — следующий вид «ждёт ввода» снова с нуля
    s = _zh()
    O.zhdet_v_prostoj([s], sost, 1e6 + 600)
    assert s['minuty'] == 0
    drugoe = stroka('algor', 'work:remlab-a4', vid='prostoj', mins=9)
    O.zhdet_v_prostoj([drugoe], sost, 1e6 + 600)      # обычный простой чужого окна ключей не создаёт
    assert set(sost) == {'zh algor work:remlab-a3'} and drugoe['minuty'] == 9


def test_1ts_zhdet_idet_po_lestnice_okno_potom_vedushchij_i_podpis():
    vyz, zapusk = _vyz()
    sost = {}
    st = {}
    s = _zh()
    O.zhdet_v_prostoj([s], st, 1e6)
    assert O.lestnica([s], VED7, {}, zapusk, 1e6, sost) == [] or not vyz      # 0 мин — рано
    s7 = _zh()
    O.zhdet_v_prostoj([s7], st, 1e6 + 7 * 60)
    r = O.lestnica([s7], VED7, {}, zapusk, 1e6 + 7 * 60, sost)[0]
    assert r['okno'] == 'отправлено' and r['min'] == 7 and len(vyz) == 1      # шестая минута пройдена — пинок окну
    assert 'строки «done» нет' in O.podpis(s7) and 'после сжатия контекста' in O.prichina(s7)


def test_1ts_main_v_suhom_rezhime_zh_ne_pishet_a_tablica_pokazyvaet_prostoj(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(O, 'MASHINY', ('algor',))
    monkeypatch.setattr(O, 'STATE', str(tmp_path / 'st.json'))
    monkeypatch.setattr(O, 'WFILE', str(tmp_path / 'zh.json'))
    monkeypatch.setattr(O, 'ZADACHI', (str(tmp_path / 'net.tsv'),))
    monkeypatch.setattr(O, 'vedushchie', lambda put=None: VED7)
    out = vyvod('18:05', okno('work', 'remlab-a3', ['● Task "x" still running in background', '❯ ', '  ⏵⏵ auto mode on (shift+tab to cycle)']))
    sys.modules['napr'] = types.SimpleNamespace(zapusk=lambda m, k, v='', taimaut=0: (0, out, ''))
    assert O.main(['--bez-pinkov']) == 0
    assert 'remlab-a3' in capsys.readouterr().out
    assert not any(k.startswith('zh ') for k in json.load(open(O.STATE))) if os.path.exists(O.STATE) else True      # --bez-pinkov минуты «с первого вида» не копит


def test_1ch_staraya_pamyat_sil_bez_versii_chitaetsya_kak_iz_hod_a_shapka_pishet_s_versiej():
    legacy = {'ved algor a15': {'n': '4', 't': 1_000_000, 'src': 'sil'}}      # так писал прежний код из ХОД (c1 №4 → …, a15)
    s = stroka('algor', 'work:remlab-a15', n='6', z='')
    O.kesh_vedushchih([s], VED7, {}, legacy, 1_000_100)
    assert s['kesh_src'] == 'hod' and O.adresat_src(s, VED7, {})[1] == 'kesh'      # памяти уже нет шапки — ХОД/реестр не затираются старой записью
    s2 = stroka('algor', 'work:remlab-a15', n='6', z='')
    O.kesh_vedushchih([s2], VED7, {'a15': '3'}, legacy, 1_000_200)
    assert O.adresat_src(s2, VED7, {'a15': '3'}) == (('3', 'common', 'common:remlab-c2'), 'hod')      # свежий ХОД выше старой sil без версии
    assert legacy['ved algor a15'] == {'n': '3', 't': 1_000_200, 'src': 'hod'}
    sh = stroka('algor', 'work:remlab-a15', n='6', z='')
    sh['vedN'] = '7'
    O.kesh_vedushchih([sh], VED7, {}, legacy, 1_000_300)
    assert legacy['ved algor a15'] == {'n': '7', 't': 1_000_300, 'src': 'sil', 'v': 2}      # шапка пишет с версией
    novaya = {'ved algor a15': {'n': '7', 't': 1_000_000, 'src': 'sil', 'v': 2}}
    s3 = stroka('algor', 'work:remlab-a15', n='6', z='')
    O.kesh_vedushchih([s3], VED7, {'a15': '4'}, novaya, 1_000_100)
    assert O.adresat_src(s3, VED7, {'a15': '4'}) == (('7', 'algor', 'work:remlab-a5'), 'kesh')      # версия 2 — настоящая память из шапки, выше ХОД



def test_1ts_primenit_zhdet_pishet_tolko_pri_zapis_i_tolko_pri_izmenenii(tmp_path, monkeypatch):
    monkeypatch.setattr(O, 'STATE', str(tmp_path / 'st.json'))
    zapisi = []
    monkeypatch.setattr(O, 'zapisat_pinki', lambda d: zapisi.append(dict(d)))
    assert O.primenit_zhdet([_zh()], 1e6, zapis=False) == 1 and zapisi == []      # сухой режим — ни строки в состояние
    assert O.primenit_zhdet([_zh()], 1e6, zapis=True) == 1 and len(zapisi) == 1 and 'zh algor work:remlab-a3' in zapisi[0]
    monkeypatch.setattr(O, 'sostoyanie_pinkov', lambda: dict(zapisi[0]))
    assert O.primenit_zhdet([_zh()], 1e6 + 120, zapis=True) == 1 and len(zapisi) == 1      # тот же первый вид и экран — ничего не меняется, не пишем
    s = _zh()
    O.primenit_zhdet([s], 1e6 + 120, zapis=True)
    assert s['minuty'] == 2
    assert O.primenit_zhdet([stroka('algor', 'work:remlab-a3', vid='zanyat', mins=None)], 1e6 + 180, zapis=True) == 0 and len(zapisi) == 2 and 'zh algor work:remlab-a3' not in zapisi[1]      # окно поработало — ключ ушёл


def test_1ch_b_metka_u_ne_vedushchego_okna_sama_ego_napravlenie():
    assert O.ucheniki_iz_hod('[04:20] c1 №4 → c8 №7, директору: влито', VED7) == {'c8': '7'}      # r14 otchet-c8, вид 1
    assert O.ucheniki_iz_hod('[04:21] c8 №7 → a5, a5w1, c1: готово', VED7) == {'c8': '7'}      # вид 3: метка слева
    # метка сильнее строки ведущего независимо от порядка по времени
    tekst = '[04:20] c1 №4 → c8 №7, директору\n[04:22] c1 №4 → c8, a14: влито\n'
    assert O.ucheniki_iz_hod(tekst, VED7) == {'c8': '7', 'a14': '4'}
    assert O.ucheniki_iz_hod('[04:20] c1 №4 → a14, c8\n[04:22] c1 №4 → c8 №7\n', VED7) == {'a14': '4', 'c8': '7'}
    # метка у ведущего не меняет карту (рассылка), метка с неизвестным направлением игнорируется
    assert O.ucheniki_iz_hod('[04:20] c1 №4 → c2 №3, a14\n', VED7) == {}
    assert O.ucheniki_iz_hod('19:00 c2 → a14, a8 №9\n', VED7) == {'a14': '3', 'a8': '3'}
    assert O.ucheniki_iz_hod('[04:21] a8 №9 → a5, a5w1\n', VED7) == {'a8': '7'}      # №9 нет среди ведущих — метка не читается, обычное правило рабочего


def test_1ch_v_reestr_po_Z_ne_pomnitsya_a13_ne_poluchaet_lozhnyj_6_posle_uhoda_Z():
    sost = {}
    a13 = stroka('algor', 'work:remlab-a13', n='6', z='Z163')      # в панели Z163 (чужая задача c3) — реестр даёт №6 на этот проход
    O.kesh_vedushchih([a13], VED7, {}, sost, 1_000_000)
    assert O.adresat_src(a13, VED7)[1] == 'sl' and sost == {}      # слабое в память не пишем
    a13b = stroka('algor', 'work:remlab-a13', n=None, z='')      # Z ушла из панели — адресата нет (в таблице «ведущий не определён», строка директору), c3 не будят
    O.kesh_vedushchih([a13b], VED7, {}, sost, 1_000_000 + 600)
    assert O.adresat(a13b, VED7) is None
    stary = {'ved algor a13': {'n': '6', 't': 1_000_000, 'src': 'sl'}}      # слабая запись, оставшаяся от прежнего кода, не действует
    a13c = stroka('algor', 'work:remlab-a13', n=None, z='')
    O.kesh_vedushchih([a13c], VED7, {}, stary, 1_000_000 + 600)
    assert O.adresat(a13c, VED7) is None


# ───────────── Z180-n36: окно стоит >15 мин без «ВЫДАЧА» в ХОД → список директору одной строкой за круг ─────────────
def _t_london(chas, minuta):
    import datetime as _dt
    from zoneinfo import ZoneInfo
    return _dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


def _bv(stroki, hod_tekst, teper=None, hod=None):
    return O.bez_vydachi(stroki, hod_tekst, VED7, hod or {}, teper or _t_london(7, 30))


def test_n36_bez_vydachi_spisok_po_vedushchim_odnoj_strokoj():
    a1 = stroka('algor', 'work:remlab-a1', mins=22)
    a10 = stroka('algor', 'work:remlab-a10', mins=17)
    a8 = stroka('algor', 'work:remlab-a8', mins=9)      # меньше порога
    k, tx = _bv([a1, a10, a8], '[07:05] c2 → директору: готово\n', hod={'a1': '3', 'a10': '3'})
    assert k == 'dir bez-vydachi' and tx.count('\n') == 0
    assert '2 окон' in tx and '№3: a1 22 мин, a10 17 мин' in tx and 'a8' not in tx


def test_n36_vydacha_posle_nachala_prostoya_spasaet_okno_a_staraya_net():
    a1 = stroka('algor', 'work:remlab-a1', mins=22)      # встала в 07:08
    assert _bv([a1], '[07:20] c2 → a1: ВЫДАЧА a1: Z177-n90\n') is None      # выдача после начала простоя
    assert _bv([a1], '[06:30] c2 → a1: ВЫДАЧА a1: Z177-n90\n') is not None      # выдача до простоя окна — это не про текущий простой
    assert _bv([a1], '[07:20] c2 → a14: ВЫДАЧА a14: Z177-n91\n') is not None      # про другое окно
    assert _bv([a1], '[07:20] c2 → a1: ВЗЯЛ a1: Z177-n90\n') is not None      # слово «ВЫДАЧА» обязательно


def test_n36_granitsy_imen_okon_a5_ne_a5w1_i_formy_vremeni_hod():
    a5w1 = stroka('algor', 'work:remlab-a5w1', mins=20)
    assert _bv([a5w1], '07:20 a5 → a5w1: ВЫДАЧА\n') is None      # имя совпало целиком
    assert _bv([a5w1], '07:20 a5 → a5w2: ВЫДАЧА\n') is not None      # a5w2 — другое окно
    assert _bv([a5w1], 'Wed 30.12 07:20 a5 → a5w1: ВЫДАЧА\n') is None      # форма с днём недели
    a14 = stroka('algor', 'work:remlab-a14', mins=20)
    assert _bv([a14], '[07:20] c2 → a141: ВЫДАЧА\n') is not None      # a141 ≠ a14


def test_n36_okna_vedushchikh_ne_v_schete_hod_nedostupen_molchim_cherez_polnoch():
    ved_okno = stroka('algor', 'work:remlab-a2', mins=40)      # a2 — ведущий №2
    assert _bv([ved_okno], '[07:00] x\n') is None
    a1 = stroka('algor', 'work:remlab-a1', mins=20)
    assert _bv([a1], '') is None and _bv([a1], None) is None      # ХОД не прочитан — не знаем, молчим
    assert _bv([stroka('algor', 'work:remlab-a1', mins=20, vid='zanyat')], '[07:00] x\n') is None
    a1 = stroka('algor', 'work:remlab-a1', mins=60)      # простой с 23:45, выдача в 23:50, сейчас 00:45
    assert _bv([a1], '[23:50] c2 → a1: ВЫДАЧА\n', teper=_t_london(0, 45)) is None
    assert _bv([a1], '[22:50] c2 → a1: ВЫДАЧА\n', teper=_t_london(0, 45)) is not None
    assert _bv([stroka('algor', 'work:remlab-a1', mins=20, n=None, z='')], '[07:00] x\n', hod={})[1].count('ведущий не определён') == 1


def test_n36_main_odna_stroka_direktoru_za_krug_raz_v_15_min(tmp_path, monkeypatch, capsys):
    okna = [okno('work', 'remlab-a8', prostoj('5:40 PM'), z='[рабочий a8 №3 от a5] Z286'), okno('work', 'remlab-a10', prostoj('5:40 PM'), z='[рабочий a10 №3 от c2] Z177')]
    monkeypatch.setattr(O, 'BEZ_VYDACHI_MIN', 4)
    monkeypatch.setattr(O, 'bez_vydachi', lambda *a, **k: ('dir bez-vydachi', '❗ 2 окон стоят без ВЫДАЧИ — №3: a8 20 мин, a10 17 мин'))
    out, calls = _main_lest(tmp_path, monkeypatch, capsys, okna)
    zap = [k for m, k in calls if 'hod_vremya.py' in k and 'без ВЫДАЧИ' in k]
    assert len(zap) == 1 and '№3: a8 20 мин' in zap[0]
    out2, calls2 = _main_lest(tmp_path, monkeypatch, capsys, okna, sost=json.loads((tmp_path / 'st.json').read_text(encoding='utf-8')))
    assert not [k for m, k in calls2 if 'без ВЫДАЧИ' in k]      # тот же ключ — не чаще раза в 15 мин


def test_n36_porog_rovno_15_min_ne_spisok_16_spisok():
    assert _bv([stroka('algor', 'work:remlab-a1', mins=15)], '[07:00] x\n') is None
    assert _bv([stroka('algor', 'work:remlab-a1', mins=16)], '[07:00] x\n') is not None


def test_n36_vydacha_u_samogo_nachala_prostoya_schitaetsya():
    a1 = stroka('algor', 'work:remlab-a1', mins=22)      # встала в 07:08, выдача 07:10 (20 мин назад) и 07:07 (23 мин — с запасом 2 мин)
    assert _bv([a1], '[07:10] c2 → a1: ВЫДАЧА\n') is None and _bv([a1], '[07:07] c2 → a1: ВЫДАЧА\n') is None
    assert _bv([a1], '[07:03] c2 → a1: ВЫДАЧА\n') is not None


# ---- Z180-n36 фаза 2б: выдача задачи стоящему окну кодом (владелец TG 932) ----

import ochered_rabochih as Q  # noqa: E402


def _q(tmp_path):
    return Q.otkryt(str(tmp_path / 'q.sqlite'))


def _vyd(tmp_path, stroki, hod_tekst, c=None, vkl=None, rc=0, suho=False, sost=None, propusk=(), teper=None, calls=None, silno=True, vse=False):
    c = c or _q(tmp_path)
    if silno:      # направление окна — по шапке в панели (источник sil), как у настоящих рабочих
        stroki = [dict(s, vedN=s.get('napravlenie')) for s in stroki]
    sost = {} if sost is None else sost
    calls = [] if calls is None else calls

    def zapusk(m, k, v=''):
        calls.append((m, k))
        if isinstance(rc, BaseException):
            raise rc
        return rc

    rows = O.vydacha_kruga(stroki, VED7, {}, hod_tekst, zapusk, sost, teper or _t_london(7, 30), propusk=propusk, suho=suho, vkl=vkl, Q=Q, c=c, karta={})
    if not vse:      # Z180-ochered-s21: строки отказов («не выдаю: …», molch) — на каждое окно; старые тесты смотрят только выдачи и ошибки
        rows = [r for r in rows if not r.get('molch')]
    return rows, calls, sost, c


HOD_TIHIJ = '[07:05] c2 → директору: готово\n'


def test_n36b_vydacha_suho_vydal_by_i_nichego_ne_beryot(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2', tekst='первая')
    rows, calls, sost, _ = _vyd(tmp_path, [stroka('algor', 'work:remlab-a1', mins=12)], HOD_TIHIJ, c=c, vkl=None)
    assert len(rows) == 1 and rows[0]['itog'] == 'сухо: выдал бы Z500' and not rows[0]['pusta'] and not rows[0].get('hod')
    assert calls == [] and sost == {} and Q.spisok(c, napr=3)[0]['sost'] == 'gotova'
    rows2, calls2, _, _ = _vyd(tmp_path, [stroka('algor', 'work:remlab-a1', mins=12)], HOD_TIHIJ, c=c, vkl={'3'}, suho=True)      # включено, но обход «сухой»
    assert rows2[0]['itog'].startswith('сухо:') and calls2 == [] and Q.spisok(c, napr=3)[0]['sost'] == 'gotova'


def test_n36b_vydacha_vklyuchena_beryot_verkhnyuyu_i_shlyot_okno_i_pishet_v_hod(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z501', 3, kto='c2', prioritet=5, tekst='вторая')
    Q.dobavit(c, 'Z500', 3, kto='c2', prioritet=1, tekst='первая по плану', srok='12:00')
    Q.dobavit(c, 'Z777', 2, kto='a2', prioritet=1, tekst='чужое направление')
    rows, calls, sost, _ = _vyd(tmp_path, [stroka('algor', 'work:remlab-a1', mins=12)], HOD_TIHIJ, c=c, vkl={'3'})
    assert rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z500' and rows[0]['hod'].startswith('ВЫДАЧА a1: Z500')
    assert len(calls) == 1 and calls[0][0] == 'algor'
    k = calls[0][1]
    assert 'Z500' in k and 'первая по плану' in k and 'срок 12:00' in k and 'ochered-rabochih' in k and '[рабочий a1 algor]' in k and 'Z777' not in k
    z = {r['z']: r for r in Q.spisok(c)}
    assert z['Z500']['sost'] == 'vzyata' and z['Z500']['ispolnitel'] == 'a1' and z['Z501']['sost'] == 'gotova' and z['Z777']['sost'] == 'gotova'
    assert sost['vyd algor work:remlab-a1'] == _t_london(7, 30)


def test_n36b_vydacha_pustaya_ochered_pomechaet_napravlenie_i_ne_shlyot(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z777', 2, kto='a2', tekst='чужое')
    for vkl in (None, {'3'}):
        rows, calls, _, _ = _vyd(tmp_path, [stroka('algor', 'work:remlab-a1', mins=12)], HOD_TIHIJ, c=c, vkl=vkl)
        assert rows[0]['pusta'] and 'пуста' in rows[0]['itog'] and calls == []
    assert Q.spisok(c, napr=2)[0]['sost'] == 'gotova'      # чужую не взяли


def test_n36b_vydacha_nuzhen_vzyal_ili_vydacha_za_15_min_porog_10_ne_okna_vedushchikh_ne_propusk(tmp_path, monkeypatch):
    monkeypatch.setattr(O, 'aktivnye_okna', lambda *a: None)      # очередь не прочиталась — действует прежний запрет по ХОД (при чистом SQLite его нет, см. test_vydacha_molch)
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    a1 = stroka('algor', 'work:remlab-a1', mins=12)
    assert _vyd(tmp_path, [a1], '[07:20] a1 №3: ВЗЯЛ Z9 · 09:00\n', c=c, vkl={'3'})[0] == []             # 10 мин назад — взял сам
    assert _vyd(tmp_path, [a1], '[07:25] c2 → a1 ВЫДАЧА Z9\n', c=c, vkl={'3'})[0] == []
    assert len(_vyd(tmp_path, [a1], '[07:10] a1 №3: ВЗЯЛ Z9 · 09:00\n', c=c, vkl=None)[0]) == 1          # 20 мин назад — уже старое
    assert len(_vyd(tmp_path, [a1], '[07:20] a10 №3: ВЗЯЛ Z9 · 09:00\n[07:25] a11: ВЫДАЧА Z9\n', c=c, vkl=None)[0]) == 1      # про другие окна — не в счёт (a1 ≠ a10/a11)
    assert _vyd(tmp_path, [stroka('algor', 'work:remlab-a1', mins=9)], HOD_TIHIJ, c=c, vkl=None)[0] == []      # меньше 10 мин
    assert len(_vyd(tmp_path, [stroka('algor', 'work:remlab-a1', mins=10)], HOD_TIHIJ, c=c, vkl=None)[0]) == 1      # ровно 10 — уже можно
    assert _vyd(tmp_path, [stroka('algor', 'work:remlab-a2', mins=30, n=None, z='')], HOD_TIHIJ, c=c, vkl={'all'})[0] == []      # окно ведущего (a2 — №2)
    assert _vyd(tmp_path, [a1], HOD_TIHIJ, c=c, vkl={'all'}, propusk={'algor'})[0] == []       # машина в pinok-propusk
    assert _vyd(tmp_path, [a1], '', c=c, vkl={'all'})[0] == []                                  # ХОД не прочитан — не знаем, молчим
    assert _vyd(tmp_path, [stroka('algor', 'work:remlab-a1', mins=30, n=None, z='')], HOD_TIHIJ, c=c, vkl={'all'})[0] == []       # направление не определено
    assert Q.spisok(c, napr=3)[0]['sost'] == 'gotova'


def test_n36b_vydacha_tolko_vkljuchyonnye_napravleniya_i_all(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    a1 = stroka('algor', 'work:remlab-a1', mins=12)
    assert _vyd(tmp_path, [a1], HOD_TIHIJ, c=c, vkl={'2', '7'})[2] == {} and Q.spisok(c, napr=3)[0]['sost'] == 'gotova'      # №3 не включено → сухо
    assert _vyd(tmp_path, [a1], HOD_TIHIJ, c=c, vkl=set())[2] == {}                                                         # пустой файл — выключено
    rows, calls, _, _ = _vyd(tmp_path, [a1], HOD_TIHIJ, c=c, vkl={'all'})
    assert rows[0]['itog'] == 'выдана' and len(calls) == 1


def test_n36b_vydacha_ne_doshla_zadacha_snova_gotova_povtor_cherez_5_min(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    a1 = stroka('algor', 'work:remlab-a1', mins=12)
    rows, calls, sost, _ = _vyd(tmp_path, [a1], HOD_TIHIJ, c=c, vkl={'3'}, rc=5)
    assert 'не дошла' in rows[0]['itog'] and not rows[0].get('hod') and Q.spisok(c, napr=3)[0]['sost'] == 'gotova' and Q.spisok(c, napr=3)[0]['ispolnitel'] is None
    assert O.VYDACHA_OKNU_MIN == 15 and sost == {'par algor work:remlab-a1 Z500': _t_london(7, 30)}      # Z180-ochered-s21: запрет пары окно+Z на 15 мин (окно целиком не молчит)
    assert _vyd(tmp_path, [a1], HOD_TIHIJ, c=c, vkl={'3'}, sost=sost, teper=_t_london(7, 34))[0] == []                       # единственная Z в запрете
    assert _vyd(tmp_path, [a1], HOD_TIHIJ, c=c, vkl={'3'}, sost=sost, teper=_t_london(7, 44))[0] == []
    rows2, _, _, _ = _vyd(tmp_path, [a1], HOD_TIHIJ, c=c, vkl={'3'}, sost=sost, teper=_t_london(7, 45))                       # 15 мин — можно
    assert rows2[0]['itog'] == 'выдана' and Q.spisok(c, napr=3)[0]['sost'] == 'vzyata'


def test_n36b_vydacha_odnomu_oknu_ne_chashche_15_min_i_nelzya_dve_vzyatykh(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    Q.dobavit(c, 'Z501', 3, kto='c2')
    a1 = stroka('algor', 'work:remlab-a1', mins=12)
    r1, _, sost, _ = _vyd(tmp_path, [a1], HOD_TIHIJ, c=c, vkl={'3'})
    assert r1[0]['itog'] == 'выдана'
    for chas_min in ((7, 40), (7, 46)):      # Z180-ochered-s21: Z500 не сдана — каждый круг строка «блокирует Z500», вторая не выдаётся, 15-мин замка нет
        r3, calls3, _, _ = _vyd(tmp_path, [a1], HOD_TIHIJ, c=c, vkl={'3'}, sost=sost, teper=_t_london(*chas_min), vse=True)
        assert r3[0]['itog'].startswith('не выдаю: у окна взята активная задача') and r3[0]['itog'].endswith('блокирует Z500') and calls3 == [] and Q.spisok(c, napr=3)[1]['sost'] == 'gotova'


def test_n36b_vozvrashchennaya_zadacha_vydaetsya_s_prichinoj(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2', tekst='делай')
    Q.vzyat(c, 'a9', napr=3)
    Q.sdat(c, 'Z500', 'a9', 'сделал')
    Q.vernut(c, 'Z500', 'c2', 'нет теста на границу')
    rows, calls, _, _ = _vyd(tmp_path, [stroka('algor', 'work:remlab-a9', mins=12)], HOD_TIHIJ, c=c, vkl={'3'})
    assert rows[0]['itog'] == 'выдана' and 'возвращена: нет теста на границу' in calls[0][1]


def test_n36b_bez_vydachi_pomechaet_pustuyu_ochered(tmp_path):
    a1 = stroka('algor', 'work:remlab-a1', mins=22)
    k, tx = O.bez_vydachi([a1], HOD_TIHIJ, VED7, {}, _t_london(7, 30), pustye={'3'})
    assert '№3 (очередь пуста): a1 22 мин' in tx
    k, tx = O.bez_vydachi([a1], HOD_TIHIJ, VED7, {}, _t_london(7, 30), pustye={'2'})
    assert '№3: a1 22 мин' in tx and 'очередь пуста' not in tx
    k, tx = O.bez_vydachi([a1], HOD_TIHIJ, VED7, {}, _t_london(7, 30))
    assert 'очередь пуста' not in tx


def test_n36b_vydacha_vkl_chitaet_fajl_nomerov_i_all(tmp_path):
    f = tmp_path / 'v.txt'
    assert O.vydacha_vkl(str(f)) is None
    f.write_text('# включено 3 и 7\n3 7\n', encoding='utf-8')
    assert O.vydacha_vkl(str(f)) == {'3', '7'}
    f.write_text('all\n', encoding='utf-8')
    assert O.vydacha_vkl(str(f)) == {'all'}
    f.write_text('', encoding='utf-8')
    assert O.vydacha_vkl(str(f)) == set()


def test_n36b_hod_pro_okno_granitsy_imen_i_vremya_cherez_polnoch():
    t = _t_london(0, 5)
    assert O.hod_pro_okno('[23:55] a1: ВЗЯЛ Z1\n', 'a1', t)            # 10 мин назад через полночь
    assert not O.hod_pro_okno('[23:40] a1: ВЗЯЛ Z1\n', 'a1', t)        # 25 мин
    assert not O.hod_pro_okno('[00:03] a10: ВЗЯЛ Z1\n[00:04] a1: готово\n', 'a1', t)      # другое окно / нет слова ВЗЯЛ
    assert O.hod_pro_okno('Wed 30.12 00:02 a1 №3: ВЫДАЧА Z1\n', 'a1', t)


def test_n36b_main_vydacha_suho_bez_fajla_i_vklyuchena_s_failom(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 3, kto='c2', tekst='первая по плану')
    monkeypatch.setattr(O, 'chitat_hod', lambda zv, *a, **k: '[18:00] c2 → директору: готово\n')
    okna = [okno('work', 'remlab-a8', prostoj('5:40 PM'), z='[рабочий a8 №3 от c2] Z286')]
    out, calls = _main_lest(tmp_path, monkeypatch, capsys, okna)
    assert 'выдача: algor work:remlab-a8 (№3) — сухо: выдал бы Z500' in out
    assert not [k for m, k in calls if 'Z500' in k] and Q.spisok(c, napr=3)[0]['sost'] == 'gotova'
    d = tmp_path / 'dom' / '.local' / 'state' / 'remlab'
    d.mkdir(parents=True)
    (d / 'vydacha-napr.txt').write_text('3\n', encoding='utf-8')
    out2, calls2 = _main_lest(tmp_path, monkeypatch, capsys, okna)
    assert 'выдача: algor work:remlab-a8 (№3) — выдана' in out2
    assert len([k for m, k in calls2 if m == 'algor' and 'Z500' in k]) == 1
    assert len([k for m, k in calls2 if m == 'pakardev' and 'ВЫДАЧА a8: Z500' in k]) == 1
    assert Q.spisok(c, napr=3)[0]['sost'] == 'vzyata'


def test_n36b_main_sboj_ocheredi_ne_roni_obhod(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'net-papki' / 'x' / 'q.sqlite') + '/')      # путь-«каталог»: sqlite не откроет
    monkeypatch.setattr(O, 'chitat_hod', lambda zv, *a, **k: '[18:00] x\n')
    monkeypatch.setattr(Q, 'otkryt', lambda put=None: (_ for _ in ()).throw(RuntimeError('база сломана')))
    out, calls = _main_lest(tmp_path, monkeypatch, capsys, [okno('work', 'remlab-a8', prostoj('5:40 PM'), z='[рабочий a8 №3 от a5] Z286')])
    assert 'выдача: ОШИБКА RuntimeError: база сломана' in out


# ---- Z180-n36 3: сторож общего git config (директор 30.12 07:28) ----

def _gc(out, rc=0):
    return O.git_config_strazh(lambda m, k, v: (rc, out))


def test_n36c_git_config_norma_core_bare_false_molchit():
    assert _gc('') is None and _gc('core.bare false\n') is None and _gc('core.bare False\n') is None
    assert _gc('core.worktree /x\n', rc=255) is None      # не ответил — не знаем


def test_n36c_git_config_opasnye_klyuchi_dayut_stroku():
    for ln in ('core.worktree /home/pakar/remlab-logs/T-1/t', 'core.hookspath /tmp/h', 'core.bare true', 'core.sparsecheckout true', 'core.gitdir /x'):
        r = _gc('core.bare false\n' + ln + '\n')
        assert r and r[0] == 'dir git-config' and ln.split()[0] in r[1] and '\n' not in r[1]
    r = _gc('core.worktree /a\ncore.hookspath /b\n')
    assert 'core.worktree=/a' in r[1] and 'core.hookspath=/b' in r[1]


def test_n36c_git_config_komanda_ishchet_tolko_core_klyuchi_obshchego_config():
    import re as _re
    assert '--local' in O.GIT_CONFIG_CMD and '/home/pakar/igor/remlab' in O.GIT_CONFIG_CMD and O.GIT_CONFIG_CMD.rstrip().endswith('true')
    rx = _re.compile(r'"\^(.*)\$"').search(O.GIT_CONFIG_CMD).group(1)
    for k, ok in (('core.worktree', 1), ('core.bare', 1), ('core.hookspath', 1), ('branch.worktree-x.remote', 0), ('extensions.worktreeconfig', 0), ('core.worktreeprune', 0)):
        assert bool(_re.fullmatch(rx, k)) == bool(ok), k


def test_n36c_main_git_config_odna_stroka_direktoru_za_15_min(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(O, 'GIT_CONFIG_CMD', 'git-config-proba')
    okna = [okno('work', 'remlab-a8', BUSY)]
    monkeypatch.setattr(O, 'chitat_hod', lambda zv, *a, **k: '[18:00] x\n')
    seen = []
    orig = O.git_config_strazh
    monkeypatch.setattr(O, 'git_config_strazh', lambda zv: seen.append(1) or ('dir git-config', '❗ ОБЩИЙ git config pakardev: core.worktree=/t'))
    out, calls = _main_lest(tmp_path, monkeypatch, capsys, okna)
    zap = [k for m, k in calls if 'hod_vremya.py' in k and 'core.worktree=/t' in k]
    assert seen and len(zap) == 1
    out2, calls2 = _main_lest(tmp_path, monkeypatch, capsys, okna, sost=json.loads((tmp_path / 'st.json').read_text(encoding='utf-8')))
    assert not [k for m, k in calls2 if 'core.worktree=/t' in k]


def test_n36d_vydacha_suho_pechataet_i_ne_trogaet_ni_okna_ni_ochered_ni_sostoyanie_ni_hod(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 3, kto='c2', tekst='первая по плану')
    monkeypatch.setattr(O, 'chitat_hod', lambda zv, *a, **k: '[18:00] c2 → директору: готово\n')
    d = tmp_path / 'dom' / '.local' / 'state' / 'remlab'
    d.mkdir(parents=True)
    (d / 'vydacha-napr.txt').write_text('all\n', encoding='utf-8')      # даже «включено» — проба ничего не берёт
    okna = [okno('work', 'remlab-a8', prostoj('5:40 PM'), z='[рабочий a8 №3 от c2] Z286')]
    monkeypatch.setattr(O, 'MASHINY', ('algor',))
    monkeypatch.setattr(O, 'STATE', str(tmp_path / 'st.json'))
    monkeypatch.setattr(O, 'WFILE', str(tmp_path / 'zh.json'))
    monkeypatch.setattr(O, 'ZADACHI', (str(tmp_path / 'net.tsv'),))
    monkeypatch.setattr(O, 'vedushchie', lambda put=None: VED7)
    out = vyvod('18:05', *okna)
    calls = []

    def zapusk(m, k, v='', taimaut=0):
        calls.append((m, k))
        if k.startswith('find '):
            return 0, '14\n', ''
        if m == 'algor' and k == 'bash -s':
            return 0, out, ''
        if 'config --local' in k:
            return 0, 'core.bare false\ncore.worktree /x/t\n', ''
        return 0, '', ''

    rec = {}
    orig_p, orig_k = O.primenit_zhdet, O.kesh_vedushchih
    monkeypatch.setattr(O, 'primenit_zhdet', lambda st, t, z=True: rec.__setitem__('zhdet', z) or orig_p(st, t, z))
    monkeypatch.setattr(O, 'kesh_vedushchih', lambda st, v, h, so, t, zapis=True: rec.__setitem__('kesh', zapis) or orig_k(st, v, h, so, t, zapis=zapis))
    sys.modules['napr'] = types.SimpleNamespace(zapusk=zapusk)
    assert O.main(['--vydacha-suho']) == 0
    assert rec == {'zhdet': False, 'kesh': False}      # проба не копит «ждание» и не пишет память ведущих
    o = capsys.readouterr().out
    assert 'выдача (сухо): окон к выдаче 1' in o and 'algor work:remlab-a8 (№3) — сухо: выдал бы Z500' in o and 'core.worktree=/x/t' in o
    assert not [k for m, k in calls if 'send-keys' in k or 'hod_vremya' in k or 'hod-zapis' in k]
    assert Q.spisok(c, napr=3)[0]['sost'] == 'gotova'
    assert not (tmp_path / 'st.json').exists()


def test_n36e_hod_pro_okno_rovno_15_min_schitaetsya_16_net_i_levaya_granitsa_imeni():
    t = _t_london(7, 30)
    assert O.hod_pro_okno('[07:15] a1: ВЗЯЛ Z1\n', 'a1', t) and not O.hod_pro_okno('[07:14] a1: ВЗЯЛ Z1\n', 'a1', t)
    assert not O.hod_pro_okno('[07:25] ba1: ВЗЯЛ Z1\n', 'a1', t) and not O.hod_pro_okno('[07:25] x-a1: ВЗЯЛ Z1\n', 'a1', t)
    assert O.hod_pro_okno('[07:25] (a1) ВЗЯЛ Z1\n', 'a1', t)


def test_n36e_git_config_chuzhie_stroki_ne_trevozhat():
    assert _gc('branch.worktree-x.remote origin\nextensions.worktreeconfig true\n') is None


def test_n36e_vydacha_obhoda_ne_na_router_molchit_i_ne_otkryvaet_ochered(tmp_path, monkeypatch):
    monkeypatch.delenv('OCHERED_DB', raising=False)
    monkeypatch.setattr(Q.socket, 'gethostname', lambda: 'pakardev')
    monkeypatch.setattr(Q, 'otkryt', lambda put=None: (_ for _ in ()).throw(RuntimeError('не должна открываться')))
    assert O.vydacha_obhoda([stroka('algor', 'work:remlab-a1', mins=12)], VED7, {}, HOD_TIHIJ, None, {}, _t_london(7, 30)) == ([], None)


def test_f3_avtosdat_v_main_do_vydachi_i_v_proba_bez_pinkov_sukho(tmp_path, monkeypatch, capsys):
    poryadok = []
    monkeypatch.setattr(O, 'chitat_hod', lambda zv, *a, **k: '[18:00] a8 Z286 СДАЛ\n')
    monkeypatch.setattr(O, 'avtosdat_obhoda', lambda hod_tekst, teper, suho=False: poryadok.append(('sdat', suho, hod_tekst)) or ([dict(okno='a8', z='Z286', tekst='сдана по строке ХОД', itog='сдана (на приёмке)')], None))
    monkeypatch.setattr(O, 'vydacha_obhoda', lambda *a, **k: poryadok.append(('vydacha',)) or ([], None))
    okna = [okno('work', 'remlab-a8', prostoj('5:40 PM'), z='[рабочий a8 №3 от c2] Z286')]
    out, _ = _main_lest(tmp_path, monkeypatch, capsys, okna)
    assert [p[0] for p in poryadok] == ['sdat', 'vydacha'] and poryadok[0][1] is False and 'СДАЛ' in poryadok[0][2]      # автосдача раньше выдачи: сдавшее окно освобождается в этом же круге
    assert 'автосдача: a8 Z286 — сдана (на приёмке)' in out
    poryadok.clear()
    monkeypatch.setattr(O, 'avtosdat_obhoda', lambda hod_tekst, teper, suho=False: poryadok.append(('sdat', suho)) or ([dict(okno='a8', z='Z286', tekst='сдана по строке ХОД', itog='сухо: сдал бы')], None))
    sys.modules['napr'] = types.SimpleNamespace(zapusk=lambda m, k, v='', taimaut=0: (0, vyvod('18:05', *okna) if m == 'algor' and k == 'bash -s' else '', ''))
    assert O.main(['--bez-pinkov']) == 0
    out2 = capsys.readouterr().out
    assert poryadok == [('sdat', True)] and 'автосдача (сухо): a8 Z286 — сухо: сдал бы' in out2


def test_f3_avtosdat_oshibka_obertki_ne_ronyaet_obhod(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(O, 'chitat_hod', lambda zv, *a, **k: '[18:00] x\n')
    monkeypatch.setattr(O, 'avtosdat_obhoda', lambda hod_tekst, teper, suho=False: ([], 'RuntimeError: нет базы'))
    okna = [okno('work', 'remlab-a8', prostoj('5:40 PM'), z='[рабочий a8 №3 от c2] Z286')]
    out, _ = _main_lest(tmp_path, monkeypatch, capsys, okna)
    assert 'автосдача: ОШИБКА RuntimeError: нет базы — обход продолжается' in out and 'ЛЕСТНИЦА ПРОСТОЯ' in out


def test_n36e_main_pustaya_ochered_popadaet_v_stroku_direktoru(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setattr(O, 'chitat_hod', lambda zv, *a, **k: '[18:00] x\n')
    okna = [okno('work', 'remlab-a8', prostoj('5:40 PM'), z='[рабочий a8 №3 от c2] Z286')]
    out, calls = _main_lest(tmp_path, monkeypatch, capsys, okna)
    zap = [k for m, k in calls if 'hod_vremya.py' in k and 'без ВЫДАЧИ' in k]
    assert len(zap) == 1 and '№3 (очередь пуста): a8' in zap[0]


# ---- Z180-n36 2б, условия r14 (otchet-vydacha.md): слабый ведущий, исключение, таймаут, текст, формы ХОД ----

def test_n36f_vydacha_tolko_po_shapke_v_paneli_slabyj_priznak_ne_vydayot(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z400', 4, kto='c1', tekst='чужая очередь')
    Q.dobavit(c, 'Z500', 3, kto='c2')
    a11 = stroka('algor', 'work:remlab-a11', mins=12, n=None, z='')
    rows, calls, sost, _ = _vyd(tmp_path, [a11], HOD_TIHIJ, c=c, vkl={'all'}, silno=False)      # направление у него только из ХОД/памяти
    hod = {'a11': '4'}
    c2 = _q(tmp_path)
    rows = O.vydacha_kruga([a11], VED7, hod, HOD_TIHIJ, lambda m, k, v='': calls.append((m, k)) or 0, {}, _t_london(7, 30), vkl={'all'}, Q=Q, c=c2)
    assert rows and rows[0]['napr'] == '4' and rows[0]['itog'].startswith('не выдаю') and rows[0]['z'] is None and not rows[0]['pusta']
    assert calls == [] and {r['z']: r['sost'] for r in Q.spisok(c2)} == {'Z400': 'gotova', 'Z500': 'gotova'}


def test_n36f_ispolnenie_mezhdu_vzyat_i_otpravkoj_zadacha_vozvrashchaetsya(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    with pytest.raises(OSError):
        _vyd(tmp_path, [stroka('algor', 'work:remlab-a1', mins=12)], HOD_TIHIJ, c=c, vkl={'3'}, rc=OSError('ssh упал'))
    z = Q.spisok(c, napr=3)[0]
    assert z['sost'] == 'gotova' and z['ispolnitel'] is None


def test_n36f_taymaut_kod_20_zadacha_ostayotsya_u_okna_i_pishetsya_v_hod(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    Q.dobavit(c, 'Z501', 3, kto='c2')
    rows, calls, sost, _ = _vyd(tmp_path, [stroka('algor', 'work:remlab-a1', mins=12)], HOD_TIHIJ, c=c, vkl={'3'}, rc=20)
    assert 'ответ не получен' in rows[0]['itog'] and rows[0]['hod'].startswith('ВЫДАЧА a1: Z500') and 'проверьте окно' in rows[0]['hod']
    assert {r['z']: (r['sost'], r['ispolnitel']) for r in Q.spisok(c, napr=3)} == {'Z500': ('vzyata', 'a1'), 'Z501': ('gotova', None)}
    assert sost['vyd algor work:remlab-a1'] == _t_london(7, 30)
    rows2, calls2, _, _ = _vyd(tmp_path, [stroka('algor', 'work:remlab-a9', mins=12)], HOD_TIHIJ, c=c, vkl={'3'}, rc=0)      # другому окну — следующую, не ту же
    assert rows2[0]['z'] == 'Z501'


def test_n36f_tekst_v_okno_odna_stroka_i_ne_dlinnee_400(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2', tekst='первая\nвторая\r\nтретья ' + 'я' * 600, srok='12:00\n13:00')
    rows, calls, _, _ = _vyd(tmp_path, [stroka('algor', 'work:remlab-a1', mins=12)], HOD_TIHIJ, c=c, vkl={'3'})
    k = calls[0][1]
    tx = O.tekst_vydachi(stroka('algor', 'work:remlab-a1', mins=12), Q.spisok(c, napr=3)[0])
    assert '\n' not in tx and '\r' not in tx and 'первая вторая третья ' in tx and 'срок 12:00 13:00' in tx
    assert len(tx.split(' · ')[1]) == 400 and tx.split(' · ')[1].endswith('я')
    assert rows[0]['hod'].count('\n') == 0


def test_n36f_hod_pro_okno_registr_i_formy_s_datoj():
    t = _t_london(7, 30)
    assert O.hod_pro_okno('[30.12 07:25] a1: взял Z1\n', 'a1', t) and O.hod_pro_okno('[07:25] a1: Выдача Z1\n', 'a1', t)
    assert O.hod_pro_okno('Wed 30.12 07:25 a1: ВЗЯЛ\n', 'a1', t) and O.hod_pro_okno('07:25 a1: ВЗЯЛ\n', 'a1', t)
    assert not O.hod_pro_okno('[30.12 06:25] a1: взял Z1\n', 'a1', t)


# ---- Z180-n33 1ч-г: ложный a11 №4 из строк c1 (r14, a11-stroki.txt) ----

def test_n36g_stroki_c1_07_24_i_07_27_a11_a10_ne_uchenik_c1():
    hod = ('[07:24] c1 №4 → a11 (Z392), c2 №3, директору, r13: ❗ core.worktree в общем .git/config УЖЕ СЛОМАЛ очередь 340\n'
           '[07:27] c1 №4 → a11, a10, c2, директору, r13: core.worktree СНЯТ (07:27) — спасибо. Z365 ставлю заново очередью 341\n')
    r = O.ucheniki_iz_hod(hod, VED7)
    assert 'a11' not in r and 'a10' not in r


def test_n36g_razdacha_vedushchego_po_prezhnemu_i_skobka_ne_obryvaet_spisok():
    r = O.ucheniki_iz_hod('[07:24] c2 → a8 (Z286), a14, директору: взяли\n[07:25] a5 → a15, a16\n', VED7)
    assert r.get('a8') == '3' and r.get('a14') == '3' and r.get('a15') == '7' and r.get('a16') == '7'


def test_n36g_skobka_posle_okna_ne_teryaet_sleduyushchih_adresatov():
    r = O.ucheniki_iz_hod('[07:24] c2 → a8 (Z286, срочно), a14 (Z9), a15\n', VED7)
    assert r.get('a8') == '3' and r.get('a14') == '3' and r.get('a15') == '3'


def test_n36g_vedushchij_plus_direktoru_plus_drugoj_vedushchij_rassylka_bez_direktoru_razdacha():
    assert 'a8' not in O.ucheniki_iz_hod('[07:24] c2 → a8, a2, директору: готово\n', VED7)
    assert O.ucheniki_iz_hod('[07:24] c2 → a8, a2: готово\n', VED7).get('a8') == '3'      # без «директору» — раздача, как в Z180-n27
    assert O.ucheniki_iz_hod('[07:24] c2 → a8, директору: готово\n', VED7).get('a8') == '3'
    assert O.ucheniki_iz_hod('[07:24] c2 → a8, c2, директору: готово\n', VED7).get('a8') == '3'      # своё же окно в списке — не «другой ведущий»
