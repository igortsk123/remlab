"""Z180-ochered-s47 (c7): окно, упёршееся в лимит 5 ч, не получает ни пинка, ни выдачи — решает ПАНЕЛЬ самого окна (obhod_rabochie.limit5_okna → vid 'limit5'), а не машина.
Образцы — настоящие строки панелей окон algor (work:remlab-a1…a10) 31.12 ≈ 11:25: «⚠ Usage limit reached · limit resets 11:40am», «Continuing automatically at 11:40am …», «Opus 5.5 · 5ч 100% · 7д 81% · контекст 72%»."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402

REMLAB = '/home/pakar/igor/remlab'
# настоящая панель окна algor work:remlab-a1 на лимите (сообщение, строка «Continuing…», строка ввода, статус)
LIMIT = ['● Z2028-priemka — проверяю сдачу', '✻ Cooked for 21s · done 10:05 AM', '',
         '  ⚠ Usage limit reached · limit resets 11:40am · clau.de/wrap-up', '    Continuing automatically at 11:40am · esc to cancel · /usage-credits to continue now',
         '❯ ', '  Opus 5.5 · 5ч 100% · 7д 81% · контекст 72%']
LIMIT_USECHENNYJ = ['  ⚠ Usage limit reached · limit resets 11:40am', '    Continuing automatically at 11:40am · esc to cancel · /usage-credits to', '  Sonnet 5.5 · 5ч 100% · 7д 81% · контекст 55%']
RABOCHEE = ['● Готово, сдал', '✻ Cooked for 21s · done 10:05 AM', '❯ ', '  Opus 5.5 · 5ч 92% · 7д 80% · контекст 32%']
PUSTO5 = ['● Готово, сдал', '✻ Cooked for 21s · done 10:05 AM', '❯ ', '  Opus 5.5 · 5ч – · 7д – · контекст 0%']


def okno(s, n, tail):
    return f'@@@W|{s}|{n}|@1|{REMLAB}\n' + '\n'.join(tail) + '\n@@@Z\n\n@@@M\n\n@@@V\n\n'


# ---- распознавание ---------------------------------------------------------------------------------------------------------------------------------------------------

def test_limit5_po_nastoyashchej_paneli_algor():
    assert O.limit5_okna(LIMIT) == '11:40' and O.limit5_okna(LIMIT_USECHENNYJ) == '11:40'
    assert O.sostoyanie(LIMIT, '11:25')[0] == 'limit5'      # не «prostoj»: пул и пинок окно не видят
    assert O.sostoyanie(LIMIT_USECHENNYJ, '11:25')[0] == 'limit5'


def test_ne_limit_ostalnye_paneli():
    assert O.limit5_okna(RABOCHEE) is None and O.sostoyanie(RABOCHEE, '11:25')[0] == 'prostoj'      # 5ч 92 % — окно рабочее
    assert O.limit5_okna(PUSTO5) is None and O.sostoyanie(PUSTO5, '11:25')[0] == 'prostoj'       # «5ч –» (нет данных) без сообщения — не лимит
    assert O.limit5_okna(['● в тексте работника: Usage limit reached в середине строки', '❯ ', '  Opus 5.5 · 5ч – · контекст 3%']) is None
    assert O.limit5_okna(['● Context limit reached — нужен /compact', '❯ ']) is None      # контекст — не лимит подписки
    assert O.limit5_okna(['работник пишет: limit reached', '❯ ']) is None


def test_ostavsheesya_soobshchenie_posle_sbrosa_ne_limit():
    """Сообщение ещё на экране, но строка состояния уже «5ч 8 %» — лимит снят."""
    assert O.limit5_okna(['  ⚠ Usage limit reached · limit resets 11:40am', '    Continuing automatically at 11:40am · esc to cancel', '❯ ', '  Opus 5.5 · 5ч 8% · 7д 81% · контекст 72%']) is None


def test_limit_po_statusu_bez_soobshcheniya_i_bez_chasa():
    assert O.limit5_okna(['● ждёт', '❯ ', '  Opus 5.5 · 5ч 100% · 7д 12% · контекст 5%']) == ''      # час не виден — лимит всё равно есть
    assert O.limit5_okna(['  ⚠ Usage limit reached', '❯ ', '  Opus 5.5 · 5ч – · контекст 5%']) == ''


@pytest.mark.parametrize('stroka, chas', [('    Continuing automatically at 11:40am · esc', '11:40'), ('    Continuing automatically at 12:05pm · esc', '12:05'),
                                           ('    Continuing automatically at 12:05am · esc', '00:05'), ('    Continuing automatically at 7:30pm · esc', '19:30'),
                                           ('  ⚠ Usage limit reached · limit resets 8pm'.replace('8pm', '8:00pm'), '20:00')])
def test_chas_snyatiya_v_24_chasovom_vide(stroka, chas):
    assert O.limit5_okna(['  ⚠ Usage limit reached', stroka, '❯ ', '  Opus 5.5 · 5ч 100% · контекст 5%']) == chas


# ---- выдача и обход ----------------------------------------------------------------------------------------------------------------------------------------------------

def test_vyvod_obhoda_okno_na_limite_ne_prostoj():
    vyv = '@@@NOW 11:25\n' + okno('work', 'remlab-a10', LIMIT) + okno('work', 'remlab-a11', RABOCHEE)
    st = {s['okno']: s for s in O.sobrat('algor', vyv)}
    assert st['work:remlab-a10']['vid'] == 'limit5' and st['work:remlab-a10']['lim5_do'] == '11:40'
    assert st['work:remlab-a11']['vid'] == 'prostoj' and st['work:remlab-a11']['lim5_do'] == ''
    assert [s['okno'] for s in O.prostoi(list(st.values()), porog=1)] == ['work:remlab-a11']      # пинки считают только простой — окно на лимите в них нет
    assert 'лимит 5 ч до 11:40' in O.podpis(st['work:remlab-a10'])


def test_vydacha_prichina_okno_na_limite_otsev_do_vydachi(tmp_path, monkeypatch):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    c = Q.otkryt()
    vyv = '@@@NOW 11:25\n' + okno('work', 'remlab-a10', LIMIT)
    s = O.sobrat('algor', vyv)[0]
    s['minuty'] = 90      # простой давно больше любого порога — раньше такое окно получало задачу
    pr, blok = O.vydacha_prichina(s, set(), '[11:00] a2 → ок\n', {}, 0, (), Q, c)
    assert pr == 'vid=limit5 — окно упёрлось в лимит 5 ч (до 11:40)' and blok == []
    s['vid'], s['lim5_do'] = 'prostoj', ''
    assert O.vydacha_prichina(s, set(), '[11:00] a2 → ок\n', {}, 0, (), Q, c)[0] is None      # то же окно без лимита — кандидат (контроль)


def test_okno_na_limite_otdelno_ot_mashiny_i_bez_dannyh_5ch_po_mashine():
    """У algor в limity-mashin данных 5 ч нет (okno5ch_pct=None) — решение по панели каждого окна: два окна одной машины ведут себя по-разному."""
    vyv = '@@@NOW 11:25\n' + okno('work', 'remlab-a1', LIMIT) + okno('work', 'remlab-a2', RABOCHEE)
    vidy = {s['okno']: O.vid_dlya_vydachi(s) for s in O.sobrat('algor', vyv)}
    assert vidy == {'work:remlab-a1': ('limit5', 'до 11:40'), 'work:remlab-a2': ('prostoj', '')}


def test_tolko_stroka_prodolzheniya_bez_statusa():
    assert O.limit5_okna(["    Continuing automatically at 11:40am · esc to cancel", "❯ ", "  Opus 5.5 · 5ч – · контекст 5%"]) == "11:40"
