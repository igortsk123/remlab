"""Z180f2 (c6): ВКЛЮЧЕНИЕ и ОТКАТ выдачи задач кодом — как в бою (владелец TG 932/938/940; директор: «включение на одном направлении — только словом директора»).
Включение — файл `~/.local/state/remlab/vydacha-napr.txt` (`printf 7 >` включает направление №7, `all` — все; нет файла — СУХО; откат — удалить файл).
Здесь — настоящие `obhod_rabochie.main` и настоящая очередь (SQLite в tmp), HOME и OCHERED_DB — во временной папке; подставные только tmux/ssh (`napr.zapusk`).
1) `vydacha_vkl`: форматы файла — «7», «7,3», «7 3», «all», пустой, мусор, нет файла, перевод строки, BOM;
2) «живой» цикл: файла нет → круг ничего не берёт; `printf 7` → круг берёт верх очереди №7 и шлёт ОДНУ строку, окно №3 не трогается; файл удалён → следующий круг ничего не берёт, ранее выданное остаётся vzyata;
3) очередь №7 пуста при включённом — одна строка директору (с пометкой «очередь пуста»), не чаще раза в 15 мин;
4) после `snyat` задача не выдаётся (взятую снять нельзя — остаётся vzyata; снятая Z, добавленная заново, выдаётся)."""
import json
import os
import sys
import time
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402


@pytest.fixture(autouse=True)
def vremennoe_zhivoe(tmp_path, monkeypatch):
    """HOME (там файл включения и pinok-propusk.txt) и база очереди — во временной папке: живое состояние не читается и не пишется."""
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))


REMLAB = '/home/pakar/igor/remlab'
BUSY = ['● Правлю тест', '✢ Manifesting… (3m 4s · ↓ 3.6k tokens)', '❯ ', '  ⏵⏵ accept edits on (shift+tab to cycle) · esc to interrupt']
IDLE = ['● Готово, сдал', '✻ Cooked for 21s · done {t}', '❯ ', '  ⏵⏵ auto mode on (shift+tab to cycle)']
VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
HOD_TIHIJ = '[18:00] c2 → директору: готово\n'
KL_VYD = 'vyd algor work:remlab-a9'      # состояние: когда окну a9 выдавали
KL_BEZ = 'dir bez-vydachi'


def okno(s, n, tail, z='', cwd=REMLAB, i='@1'):
    return f'@@@W|{s}|{n}|{i}|{cwd}\n' + '\n'.join(tail) + f'\n@@@Z\n{z}\n@@@M\n\n@@@V\n\n'


def prostoj(t):
    return [x.format(t=t) for x in IDLE]


def okno_a9_n7():
    return okno('work', 'remlab-a9', prostoj('5:40 PM'), z='[рабочий a9 №7 от a5] Z286')      # простой 25 мин при NOW 18:05; направление 7 — по шапке «от a5»


def okno_a8_n3():
    return okno('work', 'remlab-a8', prostoj('5:40 PM'), z='[рабочий a8 №3 от c2] Z287')


def _t(chas, minuta):
    import datetime as _dt
    from zoneinfo import ZoneInfo
    return _dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


def fajl_vkl(tmp_path):
    return tmp_path / 'dom' / '.local' / 'state' / 'remlab' / 'vydacha-napr.txt'      # ровно тот путь, что в бою: ~/.local/state/remlab/vydacha-napr.txt


def vklyuchit(tmp_path, sod):
    p = fajl_vkl(tmp_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(sod if isinstance(sod, bytes) else sod.encode('utf-8'))
    return p


def otkat(tmp_path):
    fajl_vkl(tmp_path).unlink()      # «удалить файл» = откат


def ochered(tmp_path):
    return Q.otkryt(str(tmp_path / 'q.sqlite'))


def sost_z(c):
    return {r['z']: r['sost'] for r in Q.spisok(c, snyatye=True)}


def kto_z(c, z):
    return [r['ispolnitel'] for r in Q.spisok(c, snyatye=True) if r['z'] == z][0]


def main_krug(tmp_path, monkeypatch, capsys, okna, sost=None, argv=()):
    """Один настоящий запуск обхода (`O.main`); → (stdout, calls, состояние-после)."""
    monkeypatch.setattr(O, 'MASHINY', ('algor',))
    monkeypatch.setattr(O, 'STATE', str(tmp_path / 'st.json'))
    monkeypatch.setattr(O, 'WFILE', str(tmp_path / 'zh.json'))
    monkeypatch.setattr(O, 'ZADACHI', (str(tmp_path / 'net.tsv'),))
    monkeypatch.setattr(O, 'vedushchie', lambda put=None: VED7)
    monkeypatch.setattr(O, 'chitat_hod', lambda zv, *a, **k: HOD_TIHIJ)
    if sost is not None:
        (tmp_path / 'st.json').write_text(json.dumps(sost), encoding='utf-8')
    snimok = '@@@NOW 18:05\n' + ''.join(okna)
    calls = []

    def zapusk(m, k, v='', taimaut=0):
        calls.append((m, k))
        if k.startswith('find '):
            return 0, '14\n', ''
        if m == 'algor' and k == 'bash -s':
            return 0, snimok, ''
        return 0, '', ''

    monkeypatch.setitem(sys.modules, 'napr', types.SimpleNamespace(zapusk=zapusk))
    assert O.main(list(argv)) == 0
    out = capsys.readouterr().out
    p = tmp_path / 'st.json'
    return out, calls, (json.loads(p.read_text(encoding='utf-8')) if p.exists() else {})


def vydano_oknu(calls, z):
    """Строки окну: send-keys с номером задачи (выдача, не лестница пинков)."""
    return [k for m, k in calls if m == 'algor' and 'send-keys' in k and z in k]


def v_hod(calls, tekst):
    return [k for m, k in calls if m == 'pakardev' and 'hod_vremya.py' in k and tekst in k]


# ───────────── 1. vydacha_vkl: форматы файла ─────────────
@pytest.mark.parametrize('sod,ozhid', [
    ('7', {'7'}), ('7\n', {'7'}), ('7\r\n', {'7'}), ('\n7\n\n', {'7'}), (' 7 ', {'7'}),
    ('7,3', {'7', '3'}), ('7, 3\n', {'7', '3'}), ('7 3', {'7', '3'}), ('7\n3\n', {'7', '3'}), ('7;3', {'7', '3'}), ('1 2 3 4 5 6 7', set('1234567')),
    ('all', {'all'}), ('all\n', {'all'}), ('all\r\n', {'all'}), ('all 3', {'all', '3'}),
    ('', set()), ('\n', set()), ('   \n\t\n', set()),
    ('абв', set()), ('xyz', set()), ('8', set()), ('0', set()), ('17', set()), ('77', set()), ('777', set()), ('ALL', set()), ('все', set()), ('№7x', set()), ('-', set()),
    ('\ufeff7', {'7'}), ('\ufeff7,3\n', {'7', '3'}), ('\ufeffall\n', {'all'}), ('\ufeff', set()),
])
def test_v1_formaty_fajla_vklyucheniya(tmp_path, sod, ozhid):
    p = vklyuchit(tmp_path, sod)
    assert O.vydacha_vkl(str(p)) == ozhid


def test_v1_net_fajla_eto_None_suho_a_pustoj_i_musor_eto_pustoe_mnozhestvo(tmp_path):
    assert O.vydacha_vkl(str(fajl_vkl(tmp_path))) is None      # не «пусто»: файла нет → None
    assert O.vydacha_vkl(str(tmp_path)) is None      # вместо файла папка — тоже «нет»
    assert O.vydacha_vkl(str(vklyuchit(tmp_path, ''))) == set() and O.vydacha_vkl(str(vklyuchit(tmp_path, 'абв'))) == set()


def test_v1_put_po_umolchaniyu_eto_home_local_state_remlab_vydacha_napr(tmp_path):
    assert O.VYDACHA_VKL == '~/.local/state/remlab/vydacha-napr.txt'
    assert O.vydacha_vkl() is None      # HOME во временной папке — файла нет, живой не читается
    vklyuchit(tmp_path, '7')
    assert O.vydacha_vkl() == {'7'}


def test_v1_pomekha_v_baite_ne_utf8_vydacha_ne_vklyuchaetsya_i_obhod_ne_padaet(tmp_path, monkeypatch, capsys):
    vklyuchit(tmp_path, b'\xff\xfe7\x00')      # не UTF-8 (например, UTF-16 из Windows-редактора): включение не должно сработать «случайно»
    c = ochered(tmp_path)
    Q.dobavit(c, 'Z700', 7, kto='a5')
    out, calls, st = main_krug(tmp_path, monkeypatch, capsys, [okno_a9_n7()])
    assert not vydano_oknu(calls, 'Z700') and sost_z(c) == {'Z700': 'gotova'}      # не включилось
    assert 'ОШИБКА' in out and 'обход продолжается' not in out.split('ОШИБКА')[0]      # ошибка названа строкой, обход жив (вывод дошёл до печати)


@pytest.mark.parametrize('sod,kto_poluchaet', [
    (None, set()), ('', set()), ('абв', set()), ('8\n', set()), ('ALL', set()),
    ('7', {'a9'}), ('7\n', {'a9'}), ('\ufeff7\n', {'a9'}), ('3', {'a8'}), ('7,3', {'a9', 'a8'}), ('7 3', {'a9', 'a8'}), ('3\n7\n', {'a9', 'a8'}), ('all', {'a9', 'a8'}), ('all\n', {'a9', 'a8'}), ('5', set()),
])
def test_v1_kakie_okna_poluchayut_zadachu_pri_kazhdom_formate(tmp_path, monkeypatch, capsys, sod, kto_poluchaet):
    c = ochered(tmp_path)
    Q.dobavit(c, 'Z700', 7, kto='a5')
    Q.dobavit(c, 'Z301', 3, kto='c2')
    if sod is not None:
        vklyuchit(tmp_path, sod)
    out, calls, st = main_krug(tmp_path, monkeypatch, capsys, [okno_a9_n7(), okno_a8_n3()])
    poluchili = {kto_z(c, z) for z in ('Z700', 'Z301') if kto_z(c, z)}
    assert poluchili == kto_poluchaet
    assert len(vydano_oknu(calls, 'Z700')) == (1 if 'a9' in kto_poluchaet else 0) and len(vydano_oknu(calls, 'Z301')) == (1 if 'a8' in kto_poluchaet else 0)


# ───────────── 2. «Живой» цикл: нет файла → printf 7 → удалён ─────────────
def test_v2_zhivoj_cikl_net_fajla_vklyuchili_7_otkatili_okno_n3_ne_trogaetsya(tmp_path, monkeypatch, capsys):
    c = ochered(tmp_path)
    Q.dobavit(c, 'Z700', 7, kto='a5', tekst='верх очереди №7')
    Q.dobavit(c, 'Z701', 7, kto='a5', tekst='вторая №7', prioritet=6)
    Q.dobavit(c, 'Z301', 3, kto='c2', tekst='очередь №3')
    okna = [okno_a9_n7(), okno_a8_n3()]
    # a) файла нет — СУХО: ничего не берёт, ничего не шлёт, в очереди без изменений, состояние выдачи не пишется
    out, calls, st = main_krug(tmp_path, monkeypatch, capsys, okna)
    assert 'сухо: выдал бы Z700' in out and 'сухо: выдал бы Z301' in out
    assert not vydano_oknu(calls, 'Z700') and not vydano_oknu(calls, 'Z301') and not v_hod(calls, 'ВЫДАЧА a')
    assert sost_z(c) == {'Z700': 'gotova', 'Z701': 'gotova', 'Z301': 'gotova'} and KL_VYD not in st
    # б) printf 7 — включили №7: верх очереди №7 → окну a9 ОДНОЙ строкой; окно №3 и очередь №3 не тронуты
    vklyuchit(tmp_path, '7')
    out, calls, st = main_krug(tmp_path, monkeypatch, capsys, okna, sost=st)
    assert 'выдача: algor work:remlab-a9 (№7) — выдана' in out and 'сухо: выдал бы Z301' in out
    assert len(vydano_oknu(calls, 'Z700')) == 1 and not vydano_oknu(calls, 'Z701') and not vydano_oknu(calls, 'Z301')
    assert 'p=work:remlab-a9;' in vydano_oknu(calls, 'Z700')[0]
    assert len(v_hod(calls, 'ВЫДАЧА a9: Z700')) == 1
    assert sost_z(c) == {'Z700': 'vzyata', 'Z701': 'gotova', 'Z301': 'gotova'} and kto_z(c, 'Z700') == 'a9' and kto_z(c, 'Z301') is None
    assert KL_VYD in st
    # в) файл удалён — откат: следующий круг (повторные выдачи окну разрешены, как через 15+ мин) ничего не берёт; ранее выданное остаётся vzyata у a9
    otkat(tmp_path)
    st.pop(KL_VYD)
    out, calls, st = main_krug(tmp_path, monkeypatch, capsys, okna, sost=st)
    assert 'сухо: выдал бы Z701' in out and 'выдана' not in out
    assert not vydano_oknu(calls, 'Z701') and not vydano_oknu(calls, 'Z700') and not v_hod(calls, 'ВЫДАЧА a')
    assert sost_z(c) == {'Z700': 'vzyata', 'Z701': 'gotova', 'Z301': 'gotova'} and kto_z(c, 'Z700') == 'a9'      # задача не потеряна и не отозвана
    assert KL_VYD not in st
    # г) снова включили — вторая задача окну, у которого первая ещё не сдана, НЕ уходит
    vklyuchit(tmp_path, '7')
    out, calls, st = main_krug(tmp_path, monkeypatch, capsys, okna, sost=st)
    assert 'не выдана:' in out and 'уже взята Z700' in out and not vydano_oknu(calls, 'Z701') and sost_z(c)['Z701'] == 'gotova'


def test_v2_vklyucheno_7_a_okno_n3_ne_trogaetsya_dazhe_pri_dlinnoj_ocheredi_n3(tmp_path, monkeypatch, capsys):
    c = ochered(tmp_path)
    for i in range(3):
        Q.dobavit(c, f'Z30{i}', 3, kto='c2', prioritet=1)      # №3 — приоритет выше, но направление не включено
    vklyuchit(tmp_path, '7\n')
    out, calls, st = main_krug(tmp_path, monkeypatch, capsys, [okno_a8_n3()])
    assert 'сухо: выдал бы Z300' in out and not [k for m, k in calls if 'Z300' in k and 'send-keys' in k]
    assert set(sost_z(c).values()) == {'gotova'} and KL_VYD.replace('a9', 'a8') not in st


def test_v2_otkat_ne_otzyvaet_vydannoe_i_vozvrat_vklyucheniya_ne_razdvaivaet(tmp_path, monkeypatch, capsys):
    c = ochered(tmp_path)
    Q.dobavit(c, 'Z700', 7, kto='a5')
    vklyuchit(tmp_path, 'all')
    out, calls, st = main_krug(tmp_path, monkeypatch, capsys, [okno_a9_n7()])
    assert len(vydano_oknu(calls, 'Z700')) == 1
    for _ in range(3):      # откат и снова включение несколько раз подряд
        otkat(tmp_path)
        st.pop(KL_VYD, None)
        out, calls, st = main_krug(tmp_path, monkeypatch, capsys, [okno_a9_n7()], sost=st)
        assert not vydano_oknu(calls, 'Z700')
        vklyuchit(tmp_path, 'all')
        st.pop(KL_VYD, None)
        out, calls, st = main_krug(tmp_path, monkeypatch, capsys, [okno_a9_n7()], sost=st)
        assert not vydano_oknu(calls, 'Z700')      # та же задача второй раз не уходит
    assert sost_z(c) == {'Z700': 'vzyata'} and len(Q.spisok(c)) == 1 and kto_z(c, 'Z700') == 'a9'


@pytest.mark.xfail(reason="НАХОДКА c6: bez_vydachi считает по ХОД, прочитанному ДО выдачи этого круга — окно с только что выданной задачей попадает в «стоят без ВЫДАЧИ»; чинит r13/r14 (исключить окна из vyd_rows с itog «выдана»), потом снять метку", strict=False)
def test_v2_posle_vydachi_v_stroke_direktoru_bez_vydachi_net_etogo_okna(tmp_path, monkeypatch, capsys):
    """Окно ТОЛЬКО ЧТО получило задачу в этом же круге — строки «стоит без ВЫДАЧИ» про него быть не должно (иначе директор получает ложную тревогу рядом с настоящей ВЫДАЧЕЙ)."""
    c = ochered(tmp_path)
    Q.dobavit(c, 'Z700', 7, kto='a5')
    vklyuchit(tmp_path, '7')
    out, calls, st = main_krug(tmp_path, monkeypatch, capsys, [okno_a9_n7()])
    assert len(v_hod(calls, 'ВЫДАЧА a9: Z700')) == 1
    assert not [k for m, k in calls if 'hod_vremya.py' in k and 'без ВЫДАЧИ' in k and 'a9' in k]


# ───────────── 3. Пустая очередь при включённом ─────────────
def test_v3_pustaya_ochered_odna_stroka_direktoru_s_pometkoj_ne_chashche_15_min(tmp_path, monkeypatch, capsys):
    c = ochered(tmp_path)
    Q.dobavit(c, 'Z301', 3, kto='c2')      # у №3 есть, у №7 нет
    vklyuchit(tmp_path, '7')
    out, calls, st = main_krug(tmp_path, monkeypatch, capsys, [okno_a9_n7()])
    assert 'выдача: algor work:remlab-a9 (№7) — очередь направления 7 пуста' in out
    zap = v_hod(calls, 'без ВЫДАЧИ')
    assert len(zap) == 1 and '№7 (очередь пуста): a9 25 мин' in zap[0] and 'ИИ-директор' in zap[0]
    assert not vydano_oknu(calls, 'Z301') and not v_hod(calls, 'ВЫДАЧА a9') and sost_z(c) == {'Z301': 'gotova'}      # окну ничего, чужая очередь цела
    assert KL_BEZ in st and KL_VYD not in st      # окно не «отдыхает»: как только появится задача — выдаётся
    # через 14 мин — молчим; через 16 мин — снова одна строка
    now = time.time()
    _, calls2, _ = main_krug(tmp_path, monkeypatch, capsys, [okno_a9_n7()], sost=dict(st, **{KL_BEZ: now - 14 * 60}))
    assert v_hod(calls2, 'без ВЫДАЧИ') == []
    _, calls3, _ = main_krug(tmp_path, monkeypatch, capsys, [okno_a9_n7()], sost=dict(st, **{KL_BEZ: now - 16 * 60}))
    assert len(v_hod(calls3, 'без ВЫДАЧИ')) == 1 and '№7 (очередь пуста)' in v_hod(calls3, 'без ВЫДАЧИ')[0]


def test_v3_dva_zapuska_podryad_vtoroj_molchit(tmp_path, monkeypatch, capsys):
    vklyuchit(tmp_path, '7')
    out, calls, st = main_krug(tmp_path, monkeypatch, capsys, [okno_a9_n7()])
    assert len(v_hod(calls, 'без ВЫДАЧИ')) == 1
    out2, calls2, st2 = main_krug(tmp_path, monkeypatch, capsys, [okno_a9_n7()], sost=st)
    assert v_hod(calls2, 'без ВЫДАЧИ') == [] and 'очередь направления 7 пуста' in out2      # об очереди печатаем, директору не повторяем


def test_v3_fajla_net_stroka_pro_prostoj_est_pometka_pusta_tolko_esli_ochered_pusta(tmp_path, monkeypatch, capsys):
    out, calls, st = main_krug(tmp_path, monkeypatch, capsys, [okno_a9_n7()])      # файла нет (сухо), очередь №7 пуста — это факт, пометка есть
    zap = v_hod(calls, 'без ВЫДАЧИ')
    assert len(zap) == 1 and '№7 (очередь пуста): a9 25 мин' in zap[0]
    c = ochered(tmp_path)
    Q.dobavit(c, 'Z700', 7, kto='a5')
    out2, calls2, st2 = main_krug(tmp_path, monkeypatch, capsys, [okno_a9_n7()], sost={})      # файла нет, в очереди есть задача: пометки нет — ведущему/директору видно, что задача ждёт
    zap2 = v_hod(calls2, 'без ВЫДАЧИ')
    assert len(zap2) == 1 and '№7: a9 25 мин' in zap2[0] and '(очередь пуста)' not in zap2[0] and sost_z(c) == {'Z700': 'gotova'}


def test_v3_pusta_chuzhaya_ochered_pometka_tolko_u_svoego_napravleniya(tmp_path, monkeypatch, capsys):
    c = ochered(tmp_path)
    Q.dobavit(c, 'Z700', 7, kto='a5')      # у №7 есть; у №3 нет
    vklyuchit(tmp_path, 'all')
    out, calls, st = main_krug(tmp_path, monkeypatch, capsys, [okno_a9_n7(), okno_a8_n3()])
    assert len(vydano_oknu(calls, 'Z700')) == 1
    zap = v_hod(calls, 'без ВЫДАЧИ')
    assert len(zap) == 1 and '№3 (очередь пуста): a8' in zap[0] and '№7 (очередь пуста)' not in zap[0]


# ───────────── 4. После snyat задача не выдаётся ─────────────
def test_v4_snyataya_ne_vydayotsya_okno_poluchaet_sleduyushchuyu_ili_ochered_pusta(tmp_path, monkeypatch, capsys):
    c = ochered(tmp_path)
    Q.dobavit(c, 'Z700', 7, kto='a5', tekst='устарела')
    Q.dobavit(c, 'Z701', 7, kto='a5', tekst='живая', prioritet=6)
    Q.snyat(c, 'Z700', 'a5', 'устарела: сделано другим окном')
    vklyuchit(tmp_path, '7')
    out, calls, st = main_krug(tmp_path, monkeypatch, capsys, [okno_a9_n7()])
    assert not vydano_oknu(calls, 'Z700') and len(vydano_oknu(calls, 'Z701')) == 1      # снятая раньше по приоритету, но не берётся
    assert sost_z(c) == {'Z700': 'snyata', 'Z701': 'vzyata'}


def test_v4_snyali_edinstvennuyu_ochered_pusta_i_pomechena_pustoj(tmp_path, monkeypatch, capsys):
    c = ochered(tmp_path)
    Q.dobavit(c, 'Z700', 7, kto='a5')
    vklyuchit(tmp_path, '7')
    Q.snyat(c, 'Z700', 'a5', 'ложная задача')
    out, calls, st = main_krug(tmp_path, monkeypatch, capsys, [okno_a9_n7()])
    assert 'очередь направления 7 пуста' in out and not vydano_oknu(calls, 'Z700') and sost_z(c) == {'Z700': 'snyata'}
    assert '№7 (очередь пуста): a9' in v_hod(calls, 'без ВЫДАЧИ')[0]


def test_v4_snyat_posle_vydachi_ne_prohodit_vzyataya_ostayotsya_vzyatoj(tmp_path, monkeypatch, capsys):
    c = ochered(tmp_path)
    Q.dobavit(c, 'Z700', 7, kto='a5')
    vklyuchit(tmp_path, '7')
    main_krug(tmp_path, monkeypatch, capsys, [okno_a9_n7()])
    assert sost_z(c) == {'Z700': 'vzyata'}
    with pytest.raises(Q.OcheredError, match='не снимается'):
        Q.snyat(c, 'Z700', 'a5', 'поздно')
    assert sost_z(c) == {'Z700': 'vzyata'} and kto_z(c, 'Z700') == 'a9'      # выданное снятием не отзывается: сначала osvobodit


def test_v4_snyata_i_dobavlena_zanovo_vydayotsya_odin_raz(tmp_path, monkeypatch, capsys):
    c = ochered(tmp_path)
    Q.dobavit(c, 'Z700', 7, kto='a5')
    Q.snyat(c, 'Z700', 'a5', 'ошиблись текстом')
    Q.dobavit(c, 'Z700', 7, kto='a5', tekst='новый текст')
    vklyuchit(tmp_path, '7')
    out, calls, st = main_krug(tmp_path, monkeypatch, capsys, [okno_a9_n7()])
    assert len(vydano_oknu(calls, 'Z700')) == 1 and 'новый текст' in vydano_oknu(calls, 'Z700')[0] and sost_z(c) == {'Z700': 'vzyata'}
    assert [r['dejstvie'] for r in c.execute("SELECT dejstvie FROM sobytiya WHERE z='Z700' ORDER BY id")] == ['dobavlena', 'snyata', 'dobavlena', 'vzyata']


def test_v4_snyatie_na_kruge_vydacha_kruga_snyataya_ne_vidna_vzyat(tmp_path):
    """Уровень ниже main: `vydacha_kruga` на настоящей очереди — снятая не берётся никому ни по какому приоритету."""
    c = ochered(tmp_path)
    Q.dobavit(c, 'Z700', 7, kto='a5', prioritet=1)
    Q.snyat(c, 'Z700', 'a5', 'не нужна')
    calls = []
    s = dict(mashina='algor', okno='work:remlab-a9', vid='prostoj', minuty=20, last='', z='Z286', napravlenie='7', vedN='7')
    rows = O.vydacha_kruga([s], VED7, {}, HOD_TIHIJ, lambda m, k, v: calls.append((m, k)) or 0, {}, _t(7, 30), vkl={'7'}, Q=Q, c=c)
    assert rows[0]['itog'] == 'очередь направления 7 пуста' and rows[0]['pusta'] is True and calls == [] and Q.zapas(c) is not None
    assert sost_z(c) == {'Z700': 'snyata'}
