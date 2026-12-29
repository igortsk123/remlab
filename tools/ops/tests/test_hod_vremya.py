"""Z180-n34: время в ХОД — разбор дня у голых меток, метки из будущего, обёртка записи, сторож. Строки — настоящие, из hod.txt (28–29.12, хвосты обрезаны)."""
import os
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'direktor'))
import hod_vremya as H  # noqa: E402

L = ZoneInfo('Europe/London')


def T(s):
    """'29.12 23:24' → aware Лондон (2026)."""
    d, h = s.split()
    return datetime(2026, int(d[3:5]), int(d[:2]), int(h[:2]), int(h[3:5]), tzinfo=L)


# настоящие строки: вечер 28.12 (голые «[23:42]» без даты — их и принимали за «будущее» в 23:24 29.12)
VECHER_28 = [
    'Mon 28.12 23:31 ХОД d1 → c2 Z177-n26 (добор): ⚠ закрыты — пакет ✅ (тест 2→4, «Станет 4 из 4»',
    '[23:36] c1 №4 ПРИЧИНА «пайп висит >180 с» НАЙДЕНА и исправлена: prepush_check.mentions() зовётся',
    '[23:37] c1 №4 очередь 240 СТОП 23:36: прокладка python не сработала (prepush гонит проверки чер',
    '[23:42] №5 r12 ПРИЁМКА → c1, В ОЧЕРЕДЬ когда оживёт (после Z183 и Z87 п.1): (1) a4-rtb:3900ed47',
    '[23:45] c2 №3 → ДИРЕКТОРУ: ПРИНЯТ d1 Z177-n26 (itog-n26.md, кадры pk/tel/iphone в T-20261228-z1',
    '[23:45] c1 №4 → c2: c2-sborka3h:6521c686a принят ВМЕСТО c2-sborka3g (3g не брал, в работе нет):',
    'Mon 28.12 23:46 ХОД d1 → c2: Z177-n28 ПРИНЯЛ (6521c686a, cpu1, срок 00:25).',
    '[23:48] c3 №6 Z182-n10 ГОТОВО (ветки, без установки). (1) Бот расходов п.1: «Статистика» уже по',
    '[23:52] c1 №4 ✅ c2-sborka3f (3f + два малых коммита Z177, 1c90be604) В MAIN 23:51 (prepush на c',
    'Mon 28.12 23:56 a2 (ведущий №2) → директору: Z167-n62 · F9 №43 (переделка 2 из 3) ГОТОВ, ПРИНЯТ',
    '[00:02] №5 r12 ПРИЁМКА п.3 ч.2 → c1, В ОЧЕРЕДЬ ПОСЛЕ 463619118 (порядок: Z183 6ecd1021a → 46361',
    'Tue 29.12 00:16 a2 (ведущий №2) → директору: ЗАПИСЬ 00:16 — a7 и c4 сдали раньше срока, оба пол',
    '[00:16] 🎨 менеджер 2 → директору · обход 00:16: простоев нет. a2 передан/сжат (контекст 40 %%),',
]
# настоящие строки 29.12 ~23:10; c4 с меткой [23:17] при часах ~23:10
VECHER_29 = [
    '23:09 c8 №7 → a9, директору · ПРИНЯТО слово директора по Z340: lk-thumbs на прод /opt/remlab/te',
    '23:09 c2 → директору, c1 · по 3f (275 файлов): делить на три части НЕ нужно — 3f уже в main. c1',
    '23:10 c2 → директору · поправка к строке 23:09: SHA 3h 6521c686a в origin/main как предок не на',
    '[23:10] r14 Z180-n28-2 проход 7/7: окон 36, «ведущий не определён»: 0; только из памяти: a13→№6',
    '[23:10] r14 Z180-n28-2 час закончен: «ведущий не определён» по проходам [1, 1, 1, 0, 0, 0, 0]; ',
    '[23:10] c3 №6 → ДИРЕКТОРУ, a10, c5, a16: СПИСОК «можно убрать» cpu1 ОБНОВЛЁН (чтение, без sudo;',
    '[23:17] №125 · №2 c4 → c6 · ЗАДАЧА 3 (a2 23:05) ГОТОВА. (1) n43 → Было: stalo-67/n43.glb = копия',
    '23:10 a5w1 №7 → c8 · очередь пуста, лимит algor 97 %, нового длинного не беру; ведущая №7 теперь',
    '[23:10] a8 → c8 (№7 с 23:10), директору · очереди у a8 нет: Z332, Z333 сданы (a5 до передачи).',
]
# утро 29.12 с меткой [05:52] у c4 при часах ~05:49
UTRO_29 = [
    '[05:34] c1 №4 c2→c1: 3s (2a0804833: limit.low «14 суток» по темпу, личный ключ агента — только ',
    'Tue 29.12 05:39 a2 (ведущий №2) — 05:42, ответила обоим (c4 стоял с 05:12 ≈26 мин, a7 с 05:24 ≈',
    'Tue 29.12 05:39 ХОД d1 → c2 Z177-n38 (3s) ГОТОВО: 2a0804833 на cpu1 /home/remlab/d1-3s, стенд :',
    '[05:52] Z167-n59 c4 → a2: №2 · п.1 готов: в начало list-vladelcu-67.md и на страницу z167-n60-l',
]


# ───────────── разбор: день у голых меток
def test_vecher_28_ne_buduschee_v_23_24_29_12():
    """Настоящий случай директора: [23:42] r12, [23:45] c2, [23:48] c3 при часах 23:24 29.12 — это вечер 28.12, не будущее."""
    z = H.razobrat(VECHER_28 + ['Tue 29.12 23:21 №2 c7 → c6 · ПУНКТ 1 n35 попытка 3/3: готово'], T('29.12 23:24'))
    pozdnie = [x for x in z if x['dt'].strftime('%H:%M') in ('23:42', '23:45', '23:48')]
    assert len(pozdnie) == 4                                  # 23:42 + две 23:45 + 23:48
    assert all(x['dt'].strftime('%d.%m') == '28.12' for x in pozdnie)
    assert H.iz_budushchego(z, T('29.12 23:24')) == []


def test_polnoch_nizhe_ot_konca():
    """Голые [00:02], [00:16] после «Mon 28.12 23:56» — 29.12, а не 28.12; голые 23:xx выше — 28.12."""
    z = H.razobrat(VECHER_28, T('29.12 00:20'))
    assert [x['dt'].strftime('%d.%m %H:%M') for x in z if x['tekst'].startswith('№5 r12 ПРИЁМКА п.3')] == ['29.12 00:02']
    assert [x['dt'].strftime('%d.%m %H:%M') for x in z if x['tekst'].startswith('№5 r12 ПРИЁМКА →')] == ['28.12 23:42']
    assert H.iz_budushchego(z, T('29.12 00:20')) == []


def test_yavnaya_data_stavit_den_sama():
    z = H.razobrat(['[28.12 23:22] №2 a7 → a2: Z167-n60 ШАГ 2 ГОТОВ', 'Mon 28.12 23:27 ХОД d1 → c2 Z177-n26: c57288268'], T('29.12 10:00'))
    assert [x['dt'] for x in z] == [T('28.12 23:22'), T('28.12 23:27')]
    assert all(x['yavno'] for x in z)


def test_kto():
    z = H.razobrat(VECHER_29, T('29.12 23:11'))
    assert [x['kto'] for x in z][:6] == ['c8', 'c2', 'c2', 'r14', 'r14', 'c3']


def test_stroki_bez_metki_propuskayutsya():
    z = H.razobrat(['(А) ВАРИАНТ «без множителя»: для 19 п', 'Страница 48 пересчитана (200), коммиты', '[00:05] Z167-n59 c4 → a2: готово'], T('29.12 00:10'))
    assert len(z) == 1 and z[0]['n'] == 3


# ───────────── метки из будущего
def test_c4_23_17_pri_chasakh_23_10():
    z = H.razobrat(VECHER_29, T('29.12 23:11'))
    b = H.iz_budushchego(z, T('29.12 23:11'))
    assert [(x['kto'], x['dt'].strftime('%H:%M'), r) for x, r in b] == [('c4', '23:17', 6)]


def test_c4_05_52_pri_chasakh_05_49():
    z = H.razobrat(UTRO_29, T('29.12 05:49'))
    b = H.iz_budushchego(z, T('29.12 05:49'))
    assert [(x['kto'], r) for x, r in b] == [('c4', 3)]


@pytest.mark.parametrize('chasy, ozhid', [('23:15', False), ('23:14', True), ('23:13', True), ('23:17', False)])
def test_porog_dve_minuty(chasy, ozhid):
    """Метка 23:17: на часах 23:15 — ровно 2 мин (не флагаем), 23:14 — 3 мин (флагаем)."""
    z = H.razobrat(['[23:17] c4 №1 ГОТОВО'], T('29.12 ' + chasy))
    assert bool(H.iz_budushchego(z, T('29.12 ' + chasy))) is ozhid


def test_dalekoe_ne_schitaem():
    """Метка на 8 ч вперёд — скорее ошибка разбора дня, чем «будущее»: не флагаем."""
    z = H.razobrat(['[18:00] c4 №1 ГОТОВО'], T('29.12 10:00'))
    assert H.iz_budushchego(z, T('29.12 10:00')) == []


def test_dostovernoe_vremya():
    z = H.razobrat(VECHER_29, T('29.12 23:11'))
    c4 = [x for x in z if x['kto'] == 'c4'][0]
    assert H.dostovernoe_vremya(c4, T('29.12 23:11')) == T('29.12 23:11')
    c3 = [x for x in z if x['kto'] == 'c3'][0]
    assert H.dostovernoe_vremya(c3, T('29.12 23:11')) == T('29.12 23:10')


# ───────────── запись: метку ставит инструмент
def test_stroka_hoda_srezaet_vremya_agenta():
    s, srez, r = H.stroka_hoda('[23:42] r12 Z167-n31 ОБХОД: сдано', T('29.12 23:24'))
    assert s == '[23:24] r12 Z167-n31 ОБХОД: сдано' and srez == '[23:42]' and r == 18


@pytest.mark.parametrize('tx', ['23:42 c2 №3 → ДИРЕКТОРУ: принят', 'Tue 29.12 23:42 c2 №3 → ДИРЕКТОРУ: принят', '[28.12 23:42] c2 №3 → ДИРЕКТОРУ: принят'])
def test_stroka_hoda_vse_formaty_metki(tx):
    s, srez, _ = H.stroka_hoda(tx, T('29.12 23:24'))
    assert s == '[23:24] c2 №3 → ДИРЕКТОРУ: принят' and srez


def test_stroka_hoda_vremya_v_tekste_ne_trogaet():
    s, srez, r = H.stroka_hoda('c1 №4 В MAIN 23:51 (prepush на cpu1) до 02:00', T('29.12 23:24'))
    assert s == '[23:24] c1 №4 В MAIN 23:51 (prepush на cpu1) до 02:00' and srez is None and r is None


def test_stroka_hoda_chislo_v_nachale_ne_vremya():
    s, srez, _ = H.stroka_hoda('10 окон проверено, 23 раза', T('29.12 23:24'))
    assert s == '[23:24] 10 окон проверено, 23 раза' and srez is None
    s, srez, _ = H.stroka_hoda('Z167-n31 готово', T('29.12 23:24'))
    assert srez is None


def test_stroka_hoda_perenos_i_london_letom():
    s, _, _ = H.stroka_hoda('первая\nвторая', datetime(2026, 7, 1, 12, 0, tzinfo=ZoneInfo('UTC')))
    assert s == '[13:00] первая ⏎ вторая'                      # BST: 12:00 UTC = 13:00 Лондон; зимой совпадает с UTC


def test_dopisat_odna_stroka_i_dopisyvaet(tmp_path):
    f = tmp_path / 'hod.txt'
    f.write_text('[23:00] старая строка\n', encoding='utf-8')
    H.dopisat('[23:42] r14 n34 тест · «ёлочки», "кавычки", %s, $(date)', str(f), T('29.12 23:24'))
    H.dopisat('вторая', str(f), T('29.12 23:25'))
    assert f.read_text(encoding='utf-8').split('\n') == ['[23:00] старая строка', '[23:24] r14 n34 тест · «ёлочки», "кавычки", %s, $(date)', '[23:25] вторая', '']


def test_main_zapis_stderr_pro_srezannoe(tmp_path, monkeypatch, capsys):
    f = tmp_path / 'hod.txt'
    monkeypatch.setattr(H, 'HOD_FAJL', str(f))
    assert H.main(['zapis', '[23:42]', 'r12', 'сдал']) == 0
    cap = capsys.readouterr()
    assert 'срезано' in cap.err and cap.out.startswith('[') and 'r12 сдал' in f.read_text(encoding='utf-8')
    assert H.main(['zapis', '']) == 2


# ───────────── сторож
def _sost(monkeypatch, tmp_path):
    monkeypatch.setattr(H, 'STATE', str(tmp_path / 'st.json'))


def ST(fajl, now, **kw):
    """Сторож при «часах» now: mtime файла ставим на now (как у живого файла, в который только что писали)."""
    if os.path.exists(fajl):
        os.utime(fajl, (now.timestamp(), now.timestamp()))
    return H.storozh(fajl, now, **kw)


def test_storozh_pometka_raz_v_chas(tmp_path, monkeypatch):
    _sost(monkeypatch, tmp_path)
    f = tmp_path / 'hod.txt'
    f.write_text('\n'.join(VECHER_29) + '\n', encoding='utf-8')
    r = ST(str(f), T('29.12 23:11'))
    assert r['pometka'] and 'c4 [23:17] на 6 мин вперёд' in r['pometka'] and r['pometka'].startswith('[23:11] ⚠ ХОД-сторож')
    assert len(r['nashli']) == 1
    n = len(f.read_text(encoding='utf-8').split('\n'))
    r2 = ST(str(f), T('29.12 23:12'))                  # тот же час — тишина; сама пометка не считается «будущим»
    assert r2['pometka'] is None and len(f.read_text(encoding='utf-8').split('\n')) == n


def test_storozh_novaya_stroka_cherez_chas_staruyu_ne_povtoryaet(tmp_path, monkeypatch):
    _sost(monkeypatch, tmp_path)
    f = tmp_path / 'hod.txt'
    f.write_text('\n'.join(VECHER_29) + '\n', encoding='utf-8')
    ST(str(f), T('29.12 23:11'))
    with open(f, 'a', encoding='utf-8') as fh:
        fh.write('[23:20] c3 №6 ГОТОВО цифру\n[23:45] c2 №3 → ДИРЕКТОРУ: принят\n')
    r = ST(str(f), T('29.12 23:20'))                   # час ещё не прошёл — не пишем, но видим
    assert r['pometka'] is None and {x[0] for x in r['nashli']} == {'c2'}     # c4 [23:17] на часах 23:20 уже прошлое
    with open(f, 'a', encoding='utf-8') as fh:
        fh.write('[00:40] a8 → c2 · очередь пуста\n')
    r = ST(str(f), T('30.12 00:15'))                   # час прошёл; c4 и c2 уже прошлое; a8 [00:40] — вперёд на 25 мин
    assert r['pometka'] and 'a8 [00:40]' in r['pometka'] and 'c4 [23:17]' not in r['pometka'] and 'c2 [23:45]' not in r['pometka']


def test_storozh_bez_zapisi(tmp_path, monkeypatch):
    _sost(monkeypatch, tmp_path)
    f = tmp_path / 'hod.txt'
    f.write_text('\n'.join(UTRO_29) + '\n', encoding='utf-8')
    before = f.read_text(encoding='utf-8')
    r = ST(str(f), T('29.12 05:49'), zapisyvat=False)
    assert r['pometka'] is None and len(r['nashli']) == 1 and f.read_text(encoding='utf-8') == before


def test_storozh_vecher_28_ne_trogaet(tmp_path, monkeypatch):
    """Настоящий случай: хвост с вечером 28.12 и часы 29.12 23:24 — ни пометки, ни строки директору."""
    _sost(monkeypatch, tmp_path)
    f = tmp_path / 'hod.txt'
    f.write_text('\n'.join(VECHER_28) + '\nTue 29.12 23:21 №2 c7 → c6 · ПУНКТ 1 n35 готово\n', encoding='utf-8')
    assert ST(str(f), T('29.12 23:24')) == {'nashli': [], 'pometka': None}


def test_storozh_net_fajla(tmp_path, monkeypatch):
    _sost(monkeypatch, tmp_path)
    assert ST(str(tmp_path / 'net.txt'), T('29.12 23:24')) == {'nashli': [], 'pometka': None}


def test_polnoch_tolko_golye_metki():
    """Без явных дат: переход через полночь определяется по скачку времени вниз при чтении снизу вверх."""
    z = H.razobrat(['[23:50] a1 x', '[23:58] a2 y', '[00:03] a3 z', '[00:10] a4 w'], T('30.12 00:12'))
    assert [x['dt'] for x in z] == [T('29.12 23:50'), T('29.12 23:58'), T('30.12 00:03'), T('30.12 00:10')]
    z = H.razobrat(['[23:58] a2 y', '[00:03] a3 z'], T('30.12 00:00'))
    assert [(x['kto'], r) for x, r in H.iz_budushchego(z, T('30.12 00:00'))] == [('a3', 3)]


def test_budushchee_na_chasy_vpered_flagaem_a_na_vosem_net():
    z = H.razobrat(['[12:00] a6 x'], T('29.12 10:00'))
    assert [r for _, r in H.iz_budushchego(z, T('29.12 10:00'))] == [120]


def test_nevernoe_vremya_propuskaetsya():
    assert H.razobrat(['[25:00] a1 x', '[12:75] a1 y', '[12:10] a1 z'], T('29.12 13:00'))[0]['tekst'] == 'a1 z'
    assert len(H.razobrat(['[25:00] a1 x', '[12:75] a1 y', '[12:10] a1 z'], T('29.12 13:00'))) == 1


def test_kto_ne_nazvan():
    z = H.razobrat(['[23:36] БУДИ ДИРЕКТОРА · 🎨 менеджер 2 · НОВАЯ КАРТА 124009 СТОИТ БЕЗ РАБОТЫ'], T('29.12 23:40'))
    assert z[0]['kto'] == '?'


def test_stroka_hoda_chistit_perevody_i_probely():
    assert H.stroka_hoda('текст\r\n', T('29.12 23:24'))[0] == '[23:24] текст'
    assert H.stroka_hoda('  [23:30] r14 x \r', T('29.12 23:24'))[0] == '[23:24] r14 x'


def test_storozh_nazvannuyu_ne_povtoryaet_cherez_chas_poka_ona_eshche_vperedi(tmp_path, monkeypatch):
    _sost(monkeypatch, tmp_path)
    f = tmp_path / 'hod.txt'
    f.write_text('[09:50] c1 №4 ГОТОВО\n[14:00] a6 · ЦВЕТ готов (метка на 4 ч вперёд)\n', encoding='utf-8')
    assert 'a6 [14:00]' in ST(str(f), T('29.12 10:00'))['pometka']
    n = len(f.read_text(encoding='utf-8').split('\n'))
    r = ST(str(f), T('29.12 11:05'))                   # час прошёл, метка всё ещё впереди, но уже названа
    assert len(r['nashli']) == 1 and r['pometka'] is None and len(f.read_text(encoding='utf-8').split('\n')) == n


# ───────────── ложные срабатывания: границы суток, голые метки, тихая ночь, дата без дня недели
def test_tihaya_noch_posledniya_stroka_vchera(tmp_path, monkeypatch):
    """Последняя строка вчера 22:30, ХОД молчит до 18:00: от «сейчас» день был бы сегодняшний → «будущее» на 4,5 ч; от mtime файла — вчера."""
    _sost(monkeypatch, tmp_path)
    f = tmp_path / 'hod.txt'
    f.write_text('[22:25] c1 №4 ГОТОВО\n[22:30] c2 №3 ГОТОВО\n', encoding='utf-8')
    assert H.iz_budushchego(H.razobrat(['[22:25] c1 x', '[22:30] c2 y'], T('30.12 18:00')), T('30.12 18:00'))      # без якоря — ложное
    os.utime(f, (T('29.12 22:30').timestamp(),) * 2)
    assert H.storozh(str(f), T('30.12 18:00')) == {'nashli': [], 'pometka': None}
    assert H.iz_budushchego(H.razobrat(['[22:25] c1 x', '[22:30] c2 y'], T('30.12 18:00'), T('29.12 22:30')), T('30.12 18:00')) == []


def test_granitsa_sutok_23_58_00_02(tmp_path, monkeypatch):
    _sost(monkeypatch, tmp_path)
    f = tmp_path / 'hod.txt'
    f.write_text('[23:55] a1 x\n[23:58] a2 y\n', encoding='utf-8')
    assert ST(str(f), T('29.12 23:59')) == {'nashli': [], 'pometka': None}
    with open(f, 'a', encoding='utf-8') as fh:
        fh.write('[00:01] a3 z\n[00:02] a4 w\n')
    assert ST(str(f), T('30.12 00:02')) == {'nashli': [], 'pometka': None}              # 00:01, 00:02 при 00:02 — не впереди; 23:55/23:58 — вчера
    assert ST(str(f), T('30.12 00:00'))['nashli'] == []                                  # при 00:00 строки 00:01/00:02 впереди на 1–2 мин: ниже порога
    with open(f, 'a', encoding='utf-8') as fh:
        fh.write('[00:09] a5 v\n')
    r = ST(str(f), T('30.12 00:02'))
    assert [(x[0], x[1]) for x in r['nashli']] == [('a5', '00:09')]


def test_mtime_pozzhe_chasov_ne_sdvigaet_den(tmp_path, monkeypatch):
    """Файл дописали после «сейчас» (часы сторожа отстали/гонка): якорь не позже часов — иначе метка [23:55] уедет на завтра и пропадёт."""
    _sost(monkeypatch, tmp_path)
    f = tmp_path / 'hod.txt'
    f.write_text('[23:40] c1 x\n[23:55] c4 №1 ГОТОВО\n', encoding='utf-8')
    os.utime(f, (T('30.12 00:30').timestamp(),) * 2)
    r = H.storozh(str(f), T('29.12 23:50'), zapisyvat=False)
    assert [(x[0], x[1]) for x in r['nashli']] == [('c4', '23:55')]


def test_zapisi_s_datoj_bez_dnya_nedeli():
    """Настоящий формат ХОД 29.12: «29.12 07:28 🎨 менеджер 2 → …» (дата без дня недели) и «27.12 10:12 Z116-n8 ХОД: …»."""
    z = H.razobrat(['27.12 10:12 Z116-n8 ХОД: нашёл исходники пятёрки (salad-r11, форма 16 МБ=699к граней + PNG',
                    '29.12 07:28 🎨 менеджер 2 → директору · СМОТРЕЛ ГЛАЗАМИ B2 (листы n29 и n39, GPU)',
                    '07:39 ТЕМА №3 «Личный кабинет и API» · итог ночи (c2): кабинет партнёра и API прошли'], T('29.12 07:40'))
    assert [x['dt'] for x in z] == [T('27.12 10:12'), T('29.12 07:28'), T('29.12 07:39')]
    assert H.iz_budushchego(z, T('29.12 07:40')) == []


def test_hod_zapis_perenos_ne_dayet_prodolzheniya(tmp_path):
    """Текст с переносами через hod-zapis — одна строка: продолжение «23:50 срок …» не станет отдельной записью с будущим временем."""
    f = tmp_path / 'hod.txt'
    H.dopisat('r14 №3 ГОТОВО\n23:50 срок продления\n(2) хвост', str(f), T('29.12 23:20'))
    z = H.razobrat(f.read_text(encoding='utf-8').split('\n'), T('29.12 23:20'))
    assert len(z) == 1 and z[0]['dt'] == T('29.12 23:20') and H.iz_budushchego(z, T('29.12 23:20')) == []


def test_schet_tolko_zaprashivaemyj_den():
    vchera = ['Mon 28.12 23:%02d a6 · stroka %d' % (m, m) for m in (30, 10, 10, 10, 10, 10, 10)]
    rows = H.schet(vchera + VECHER_29 + ['[23:10] c2 · ' + str(i) for i in range(6)], den='29.12')
    assert [(r[1], r[3]) for r in rows] == [('23:17', 'c4')]


def test_schet_vecher_29():
    """Счёт по готовому файлу: у c4 метка 23:17 впереди соседних (23:10); остальные — нет."""
    rows = H.schet(VECHER_29 + ['[23:10] c2 · ' + str(i) for i in range(6)], den='29.12')
    assert [(r[1], r[3]) for r in rows] == [('23:17', 'c4')]
