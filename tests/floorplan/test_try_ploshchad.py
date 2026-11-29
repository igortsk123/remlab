"""T-try-P4-ploshchad: площадь квартиры от человека → сторож П4 (try_ploshchad). Источники по порядку: таблица (руки → слова человека; «план» не берётся) → объявление → текст человека;
нет ничего — молчит с причиной; строка «общая N м²» собирается одним местом и читается регуляркой сторожа снимка; вход агента не меняется."""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'))
import try_etazhi as te  # noqa: E402
import try_ploshchad as tpl  # noqa: E402
import try_pripiska as tpr  # noqa: E402

STAND_RE = re.compile(r'общая\s*([\d,\.]+)')         # регулярка сторожа снимка (storozh.listing_total) — ЭТАЛОН проверки формата, в сборке строки её нет


def tab(src=None, znach=None, person=None, listing=None, plan=None):
    return {'obshchaya': {'ploshchad': {'znach': znach, 'src': src, 'person': person, 'listing': listing, 'plan': plan}}}


def test_hands_beat_everything():
    r = tpl.ploshchad_p4(tab('ruki', 61.5, person=60.0, listing=59.0, plan={'znach': 62.0}), 'Общая площадь 58 м²', 'общая 57 м²')
    assert (r['m2'], r['istochnik'], r['pochemu']) == (61.5, tpl.IST_RUKI, None)


def test_person_words_in_table_beat_listing_and_text():
    r = tpl.ploshchad_p4(tab('plan', 62.0, person=60.0, listing=59.0, plan={'znach': 62.0}), 'Общая площадь 58 м²', 'общая 57 м²')
    assert (r['m2'], r['istochnik']) == (60.0, tpl.IST_SLOVA)


def test_listing_cell_then_listing_text_by_link():
    assert tpl.ploshchad_p4(tab('plan', 62.0, listing=59.0, plan={'znach': 62.0}), 'Общая площадь 58 м²', '')['istochnik'] == tpl.IST_TABLICA_OB
    r = tpl.ploshchad_p4(tab('plan', 62.0, plan={'znach': 62.0}), 'Общая площадь 58 м²', 'общая 57 м²')
    assert (r['m2'], r['istochnik']) == (58.0, tpl.IST_OB)
    assert tpl.ploshchad_p4(None, 'комнат 2; общая 62,6 м²; кухня 9 м²', '')['m2'] == 62.6          # поле ссылки в виде стенда
    assert tpl.ploshchad_p4(None, 'комнат 2; жилая 40 м²; общая 62,6 м²; кухня 9 м²; помещения: спальня 14 м²', '')['m2'] == 62.6   # жилую и кухню не берём


def test_free_text_of_person_when_no_table():
    r = tpl.ploshchad_p4(None, '', 'Квартира 2-комнатная, общая площадь 54,3 м², кухня 9')
    assert (r['m2'], r['istochnik'], r['pochemu']) == (54.3, tpl.IST_TEKST, None)


def test_nothing_at_all_is_silent_with_reason():
    for t in (None, tab(), tab(None, None)):
        r = tpl.ploshchad_p4(t, '', '')
        assert (r['m2'], r['istochnik'], r['pochemu']) == (None, None, tpl.NET_OT_CHELOVEKA)
    assert tpl.NET_OT_CHELOVEKA == 'площади от человека нет'


def test_plan_cell_is_not_a_source_and_has_its_own_reason():
    r = tpl.ploshchad_p4(tab('plan', 62.0, plan={'znach': 62.0, 'tekst': '62'}), '', '')
    assert r['m2'] is None and r['pochemu'] == tpl.TOLKO_S_LISTA == 'площадь только с листа - от человека нет'
    assert tpl.ploshchad_p4(tab('plan', 62.0, plan={'znach': 62.0}), '', 'Общая площадь 54 м²')['m2'] == 54.0      # слова человека есть — берём их, не лист


def test_hands_cleared_value_stops_the_search():
    r = tpl.ploshchad_p4(tab('ruki', None, person=60.0, plan={'znach': 62.0}), 'Общая площадь 58 м²', 'общая 57 м²')
    assert r['m2'] is None and r['pochemu'] == tpl.TOLKO_S_LISTA              # человек убрал площадь — ни объявление, ни текст не подставляем


def test_out_of_range_numbers_are_not_taken():
    assert tpl.ploshchad_p4(tab('ruki', 3.0), '', '')['m2'] is None
    assert tpl.ploshchad_p4(tab('ruki', 90000.0), '', '')['m2'] is None


def test_stroka_format_is_read_by_stand_regex_without_loss():
    for v, text in ((62.6, 'общая 62,6 м²'), (34.0, 'общая 34 м²'), (100.25, 'общая 100,25 м²'), (65.4, 'общая 65,4 м²')):
        s = tpl.stroka_p4(v)
        assert s == text
        assert float(STAND_RE.search(s).group(1).replace(',', '.')) == v
        assert float(STAND_RE.search('кухня 9; ' + s + '; этаж 3').group(1).replace(',', '.')) == v


def ctx_for(tmp_path, listing_text='', obyavlenie=''):
    sheet = tmp_path / 'in.png'
    sheet.write_bytes(b'x')
    ctx = te.Ctx(tmp_path / 'wd', {'dir': str(tmp_path), 'name': 's', 'sums_sha': 'a' * 64, 'files': 1, 'date': ''}, 'AbCd', sheet, listing_text, lambda s: None, 30.0, sys.executable)
    ctx.obyavlenie = obyavlenie
    ctx.wd.mkdir(parents=True, exist_ok=True)
    (ctx.plans / ctx.sid).mkdir(parents=True, exist_ok=True)
    te.prepare_plans(ctx)                                                    # как до агента: listing.json с добавкой агента
    return ctx


def dlya(ctx):
    return json.loads((ctx.plans / ctx.sid / 'listing.json').read_text(encoding='utf-8'))['obyavlenie']


def test_podgotovit_writes_line_after_agent_and_keeps_agent_input(tmp_path):
    ctx = ctx_for(tmp_path, listing_text='общая площадь 54,3 м²')
    before = dlya(ctx)['dlya_llm']
    assert before == te.NO_LISTING and before.startswith('no listing text was provided')        # константа main = префикс, который знает модуль
    res = tpl.podgotovit(ctx)
    assert res['m2'] == 54.3 and res['istochnik'] == tpl.IST_TEKST and res['zapisano']
    ob = dlya(ctx)
    assert ob['dlya_llm'] == 'общая 54,3 м²' and ob[tpl.AGENT_KEY] == before          # агенту до рисования ушло прежнее, сторожу — строка
    assert float(STAND_RE.search(ob['dlya_llm']).group(1).replace(',', '.')) == 54.3


def test_podgotovit_is_idempotent_and_puts_our_line_first(tmp_path):
    ctx = ctx_for(tmp_path, listing_text='общая площадь 54,3 м²', obyavlenie='комнат 2; общая 50 м²; кухня 9 м²')
    tpl.podgotovit(ctx)
    tpl.podgotovit(ctx)
    ob = dlya(ctx)
    assert ob['dlya_llm'].count('общая') == 2 and ob['dlya_llm'].startswith('общая 50 м²; комнат 2')      # источник — объявление (порядок 2 раньше 3); наша строка первая
    assert ob[tpl.AGENT_KEY] == te.dlya_llm('комнат 2; общая 50 м²; кухня 9 м²')


def test_podgotovit_reads_confirmed_table_of_the_job(tmp_path):
    ctx = ctx_for(tmp_path, listing_text='общая 40 м²')
    (ctx.wd / 'komnaty.json').write_text(json.dumps(tab('ruki', 61.5, person=60.0)), encoding='utf-8')
    res = tpl.podgotovit(ctx)
    assert (res['m2'], res['istochnik']) == (61.5, tpl.IST_RUKI) and dlya(ctx)['dlya_llm'] == 'общая 61,5 м²'


def test_podgotovit_nothing_leaves_listing_untouched_with_reason(tmp_path):
    ctx = ctx_for(tmp_path)
    raw = (ctx.plans / ctx.sid / 'listing.json').read_text(encoding='utf-8')
    res = tpl.podgotovit(ctx)
    assert res['m2'] is None and res['pochemu'] == tpl.NET_OT_CHELOVEKA and not res['zapisano']
    assert (ctx.plans / ctx.sid / 'listing.json').read_text(encoding='utf-8') == raw
    (ctx.wd / 'komnaty.json').write_text(json.dumps(tab('plan', 62.0, plan={'znach': 62.0})), encoding='utf-8')
    assert tpl.podgotovit(ctx)['pochemu'] == tpl.TOLKO_S_LISTA


def test_podgotovit_never_raises_on_broken_table(tmp_path):
    ctx = ctx_for(tmp_path, listing_text='общая 54 м²')
    (ctx.wd / 'komnaty.json').write_text('{не json', encoding='utf-8')
    assert tpl.podgotovit(ctx)['m2'] == 54.0                                # битая таблица — как нет таблицы, дальше по порядку


def test_zapisat_puts_source_in_itog_and_guard(tmp_path):
    opus = tmp_path / 'opus'
    (opus / 'polnyj').mkdir(parents=True)
    (opus / 'guard.json').write_text(json.dumps({'звонки': ['Ст']}), encoding='utf-8')
    (opus / 'polnyj' / 'itog.json').write_text(json.dumps({'verdict': 'x'}), encoding='utf-8')
    itog = {'verdict': 'x'}
    tpl.zapisat(opus, itog, {'m2': 54.3, 'istochnik': tpl.IST_TEKST, 'pochemu': None, 'zapisano': True})
    want = {'m2': 54.3, 'istochnik': tpl.IST_TEKST, 'pochemu': None}
    assert itog[tpl.KEY] == want
    assert json.loads((opus / 'guard.json').read_text(encoding='utf-8')) == {'звонки': ['Ст'], tpl.KEY: want}
    assert json.loads((opus / 'polnyj' / 'itog.json').read_text(encoding='utf-8'))[tpl.KEY] == want


# ── приписка Opus: общая площадь + комментарий человека с Э2 (T-pravila-98-dobavki, otvet-98б § 5 п.1) ────────────────────────────────────────

NO_LISTING = te.NO_LISTING


def _wd(tmp_path, tab_=None, comment=None):
    if tab_ is not None:
        (tmp_path / 'komnaty.json').write_text(json.dumps(tab_, ensure_ascii=False), encoding='utf-8')
    if comment is not None:
        (tmp_path / tpr.COMMENT_FILE).write_text(comment, encoding='utf-8')
    return tmp_path


def test_pripiska_area_from_listing(tmp_path):
    d = tpr.dobavka(_wd(tmp_path), 'комнат 2; общая 62,6 м²; кухня 9 м²', '')
    assert d['text'] == 'Apartment total area: 62.6 m2 (from the listing).'
    assert (d['ploshchad']['m2'], d['ploshchad']['ot'], d['kommentarij']) == (62.6, 'from the listing', None)


def test_pripiska_area_from_person_hands_words_and_text(tmp_path):
    assert tpr.dobavka(_wd(tmp_path, tab('ruki', 61.5, listing=59.0)), 'общая 58 м²', '')['text'] == 'Apartment total area: 61.5 m2 (from the person).'   # руки главнее
    assert tpr.dobavka(_wd(tmp_path, tab('plan', 62.0, person=60.0, listing=59.0, plan={'znach': 62.0})), 'общая 58 м²', '')['text'] == \
        'Apartment total area: 60 m2 (from the person).'                                                                                 # слова человека в таблице — выше объявления
    assert tpr.dobavka(tmp_path / 'net-papki', '', 'Квартира, общая площадь 54,3 м²')['text'] == 'Apartment total area: 54.3 m2 (from the person).'   # только свободный текст


def test_pripiska_no_data_no_line_and_unchanged_addendum(tmp_path):
    """Нет площади и комментария — строки нет (не «0»), добавка агента побайтно прежняя; цифра с самого листа (клетка «план») площадью не считается."""
    d = tpr.dobavka(_wd(tmp_path, tab('plan', 62.0, plan={'znach': 62.0})), '', '')
    assert d['text'] == '' and d['ploshchad'] == {'m2': None, 'ot': None, 'istochnik': None}
    assert tpr.s_pripiskoj(NO_LISTING, d) == NO_LISTING and tpr.s_pripiskoj('комнат 2; общая 62,6 м²', d) == 'комнат 2; общая 62,6 м²'
    assert tpr.dobavka(tmp_path / 'net-papki', 'общая 3 м²', '')['text'] == ''                      # вне пределов квартиры — не площадь


def test_pripiska_comment_verbatim(tmp_path):
    d = tpr.dobavka(_wd(tmp_path, comment='  Моя квартира —\n слева,   обведена красным  \n'), '', '')
    assert d['kommentarij'] == 'Моя квартира — слева, обведена красным'
    assert d['text'] == 'Comment from the person (verbatim): Моя квартира — слева, обведена красным'
    assert len(tpr.kommentarij(_wd(tmp_path, comment='я' * 5000))) == tpr.COMMENT_MAX
    assert tpr.kommentarij(_wd(tmp_path, comment=' \n ')) is None and tpr.kommentarij(tmp_path / 'net-papki') is None


def test_pripiska_area_and_comment_into_addendum(tmp_path):
    wd = _wd(tmp_path, comment='квартира слева')
    d = tpr.dobavka(wd, 'комнат 2; общая 62,6 м²', '')
    assert d['text'].splitlines() == ['Apartment total area: 62.6 m2 (from the listing).', 'Comment from the person (verbatim): квартира слева']
    assert tpr.s_pripiskoj('комнат 2; общая 62,6 м²', d) == 'комнат 2; общая 62,6 м²\n' + d['text']       # после объявления
    assert tpr.s_pripiskoj(NO_LISTING, d) == d['text']                                                  # заглушка заменена: объявления нет, приписка есть
    assert tpr.s_pripiskoj('', d) == d['text']
    assert tpr.chisla_m2(55.0) == '55' and tpr.chisla_m2(62.6) == '62.6' and tpr.chisla_m2(54.25) == '54.25'


def test_pripiska_regex_of_guard_still_reads_first_total(tmp_path):
    """Сторож снимка берёт ПЕРВОЕ «общая N» из listing.json: английская строка приписки его не сбивает (в ней нет слова «общая»)."""
    d = tpr.dobavka(_wd(tmp_path), 'комнат 2; общая 62,6 м²', '')
    assert STAND_RE.search(tpr.s_pripiskoj('комнат 2; общая 62,6 м²', d)).group(1) == '62,6'
