"""T-try-P4-ploshchad: площадь квартиры от человека → сторож П4 (try_ploshchad). Источники по порядку: таблица (руки → слова человека; «план» не берётся) → объявление → текст человека;
нет ничего — молчит с причиной; строка «общая N м²» собирается одним местом и читается регуляркой сторожа снимка; вход агента не меняется."""
import hashlib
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


def _kazan_spb(nm):
    """Таблицы по квартирам настоящим KT.build — как в test_obshchaya_kvartiry (листы test_labels8b: kazan-10643283, spb-10463179)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import komnaty_tablica as KT
    import test_labels8b as TL
    src, ob = {'kazan': (TL.KAZAN_10643283, TL.KAZAN_OBYAVLENIE), 'spb': (TL.SPB_10463179, TL.SPB_OBYAVLENIE)}[nm]
    _, kv = te.odna_kvartira(src, ob)
    var = te.varianty_kvartir(src, kv, lambda s: KT.build(s, [], person_text='', listing_text=ob, chitatel=None, person_parsed=None, edits=None), ob)
    return [v['tab'] for v in var['varianty']], ob


def test_chuzhaya_obshchaya_kazan_kv2_p4_molchit_kv1_kak_ranshe():
    """Совет 114 § ❗: kazan-10643283, объявление 82,3 м² — квартира 1 листа (83,35). Взята кв. 2 (40,38) — П4 общую объявления не берёт и молчит с причиной;
    сумму комнат листа не подставляет. Взята кв. 1 — сверяет с объявлением, как раньше. −контроль: до правки кв. 2 брала 82,3 («таблица: объявление»)."""
    (t1, t2), ob = _kazan_spb('kazan')
    assert t2['obshchaya']['ploshchad']['listing'] == 82.3                     # клетка держит чужую общую — именно её П4 брала
    r2 = tpl.ploshchad_p4(t2, ob, '')
    assert (r2['m2'], r2['istochnik'], r2['pochemu']) == (None, None, 'общая объявления — другой квартиры на листе')
    r1 = tpl.ploshchad_p4(t1, ob, '')
    assert (r1['m2'], r1['istochnik'], r1['pochemu']) == (82.3, tpl.IST_TABLICA_OB, None)


def test_chuzhaya_obshchaya_spb_obe_kvartiry_molchat():
    """spb-10463179: 56,5 в объявлении, квартиры 39,6 и 39,9 — общая не совпала ни с одной (> 10 %), П4 молчит у обеих (таблица уже сложила общую из комнат — её П4 не берёт)."""
    tabs, ob = _kazan_spb('spb')
    for t in tabs:
        assert t['obshchaya']['ploshchad']['kvartira'] and t['obshchaya']['ploshchad']['src'] == 'calc'
        r = tpl.ploshchad_p4(t, ob, '')
        assert (r['m2'], r['pochemu']) == (None, tpl.CHUZHAYA)


def _mnogo(summy, vzyata, **kl):
    t = tab(**kl)
    t['kvartira'] = {'apartments': len(summy), 'vzyata': vzyata, 'summy': {str(i + 1): s for i, s in enumerate(summy)}}
    return t


def test_chuzhaya_tekst_po_ssylke_tozhe_ne_beryotsya():
    r = tpl.ploshchad_p4(_mnogo([83.35, 40.38], 2, src='plan', znach=40.38), 'комнат 3; общая 82,3 м²; жилая 46,6 м²', '')
    assert (r['m2'], r['pochemu']) == (None, tpl.CHUZHAYA)
    assert tpl.ploshchad_p4(_mnogo([83.35, 40.38], 1, src='plan', znach=83.35), 'комнат 3; общая 82,3 м²', '')['m2'] == 82.3


def test_chuzhaya_ruki_i_slova_cheloveka_glavnee():
    assert tpl.ploshchad_p4(_mnogo([83.35, 40.38], 2, src='ruki', znach=41.0, listing=82.3), 'общая 82,3 м²', '')['istochnik'] == tpl.IST_RUKI
    assert tpl.ploshchad_p4(_mnogo([83.35, 40.38], 2, src='plan', znach=40.38, person=40.0, listing=82.3), '', '')['istochnik'] == tpl.IST_SLOVA
    r = tpl.ploshchad_p4(_mnogo([83.35, 40.38], 2, src='plan', znach=40.38, listing=82.3), '', 'общая площадь 40 м²')
    assert (r['m2'], r['istochnik']) == (40.0, tpl.IST_TEKST)                     # свободный текст человека — его слова, берём


def test_chuzhaya_granica_desyat_procentov_i_odna_kvartira_kak_bylo():
    R = json.loads(tpl.KVARTIRA_VYBOR.read_text(encoding='utf-8'))
    d = float(R['sovpadenie_dolya'])
    assert d == 0.10
    assert not tpl.drugoj_kvartiry(40.0 * (1 + d) - 0.01, 40.0) and tpl.drugoj_kvartiry(40.0 * (1 + d) + 0.01, 40.0)
    assert not tpl.drugoj_kvartiry(82.3, None)                                   # одна квартира — суммы нет, правило не действует
    r = tpl.ploshchad_p4(tab('plan', 40.38, listing=82.3), 'общая 82,3 м²', '')     # таблица без kvartira (одна квартира) — как было
    assert (r['m2'], r['istochnik']) == (82.3, tpl.IST_TABLICA_OB)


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


# ── приписка Opus: «Trace apartment K of N», НИЧЕГО от человека (T-pravila-98-c2, совет 112 § ❗; С1 и урок 1103) ──────────────────────────────

NO_LISTING = te.NO_LISTING
TRACE_2_OF_2 = 'Trace apartment 2 of 2 (counting complete apartments left to right, then top to bottom).'
PROMPT = 'You turn a floor plan image into a JSON file.\nRules…\n'


def _dve():
    return {'plan': 'yes', 'rooms': [
        {'name': 'Кухня', 'area_text': '9,8', 'area_m2': 9.8, 'pt': [200, 300], 'apt': 1},
        {'name': 'Комната', 'area_text': '20,1', 'area_m2': 20.1, 'pt': [250, 400], 'apt': 1},
        {'name': 'Кухня', 'area_text': '8,0', 'area_m2': 8.0, 'pt': [700, 300], 'apt': 2},
        {'name': 'Комната', 'area_text': '17,5', 'area_m2': None, 'pt': [750, 400], 'apt': 2}],
        'dims': [], 'totals': [], 'apartments': 2}


def rules(tmp_path, monkeypatch, enabled):
    """Файл выключателя во временной папке; enabled None — файла нет."""
    p = tmp_path / 'rules-try-pripiska.json'
    if enabled is not None:
        p.write_text(json.dumps({'_why': 'тест', 'enabled': enabled}), encoding='utf-8')
    monkeypatch.setattr(tpr, 'RULES_PATH', p)


def kv_v_tablicu(ctx, kv, **extra):
    (ctx.wd / 'komnaty.json').write_text(json.dumps({'kvartira': kv, **extra}, ensure_ascii=False), encoding='utf-8')


def listing_bytes(ctx):
    return (ctx.plans / ctx.sid / 'listing.json').read_bytes()


def opus_text_stary(ctx):
    """Что раннер ZHIVOY (до T-20261130-kofn-podacha) вставлял агенту: независимая копия СТАРОЙ `addendum` (PROMPT + добавка по listing.json) — эталон «N = 1 побайтно»."""
    d = json.loads((ctx.plans / ctx.sid / 'listing.json').read_text(encoding='utf-8'))
    t = (d.get('obyavlenie') or {}).get('dlya_llm')
    return PROMPT + ('\n\nFrom the listing of this apartment (in Russian, may be inexact): "%s". The sheet may show several apartments or only a part of a floor; '
                     'trace only the apartment that matches these numbers. If a number is not listed, do not assume it is absent.' % t)


def opus_text(ctx):
    """Что раннер снимка …-kofn-podacha вставит агенту: независимая копия НОВОЙ `addendum` (PROMPT + добавка по listing.json; K/N — ключ `obyavlenie.kvartira_kn`, вне цитаты)."""
    ob = json.loads((ctx.plans / ctx.sid / 'listing.json').read_text(encoding='utf-8')).get('obyavlenie') or {}
    t, kn = ob.get('dlya_llm'), ob.get('kvartira_kn')
    k, n = (kn.get('K'), kn.get('N')) if isinstance(kn, dict) else (None, None)
    if not (isinstance(k, int) and isinstance(n, int) and not isinstance(k, bool) and not isinstance(n, bool) and n >= 2 and 1 <= k <= n):
        return opus_text_stary(ctx)
    pick = 'This sheet shows %d complete apartments. Trace only apartment %d (counting complete apartments left to right, then top to bottom); leave the others out.' % (n, k)
    if str(t or '').startswith('no listing text was provided'):
        return PROMPT + '\n\n%s. The sheet may show several apartments or only a part of a floor. %s' % (t, pick)
    return PROMPT + ('\n\nFrom the listing of this apartment (in Russian, may be inexact): "%s". The sheet may show several apartments or only a part of a floor. '
                     'If a number is not listed, do not assume it is absent. %s' % (t, pick))


def storozh_cheloveka(text, chelovek):
    """Сторож: в тексте Opus нет ничего человеческого — ни его чисел/слов, ни строк площади и комментария. → список нарушений ([] — чисто)."""
    bad = [x for x in chelovek if x in text]
    bad += [s for s in ('Comment from the person', 'Apartment total area', 'from the person') if s in text]
    return bad


def test_pripiska_flag_off_listing_json_and_opus_text_byte_for_byte(tmp_path, monkeypatch):
    ctx = ctx_for(tmp_path)
    kv_v_tablicu(ctx, {'apartments': 2, 'vzyata': 2})
    was, was_text = listing_bytes(ctx), opus_text(ctx)
    for enabled in (False, None):                                        # false и «файла нет» — выключено
        rules(tmp_path, monkeypatch, enabled)
        assert tpr.vklyucheno() is False and tpr.pripisat(ctx) is None
        assert listing_bytes(ctx) == was and opus_text(ctx) == was_text   # отпечаток «Задание» (sha256 текста) тот же
    assert hashlib.sha256(opus_text(ctx).encode()).hexdigest() == hashlib.sha256(was_text.encode()).hexdigest()


def test_pripiska_flag_in_repo_is_on():
    """С 17.12.2026 приписка «K of N» ВКЛЮЧЕНА в репозитории (владелец TG 6354; мерка 30.11 kofn: 6/6 и 3/3 против 3/6 и 0/3). Проверка «другая квартира» — свой выключатель, не тронут (выкл)."""
    d = json.loads(Path(tpr.__file__).resolve().parent.parent.joinpath('scout', 'rules', 'try-pripiska.json').read_text(encoding='utf-8'))
    assert d['enabled'] is True and 'ВКЛЮЧЕНО 17.12.2026' in d['_why']
    assert d['drugaya_kvartira']['enabled'] is False
    assert tpr.vklyucheno() is True                                      # то, что читает код из репозитория


def test_pripiska_flag_on_two_apartments_puts_kn_key_not_a_line_in_dlya_llm(tmp_path, monkeypatch):
    """T-20261130-kofn-podacha (совет 118 § 3): N ≥ 2 → в `dlya_llm` строки «Trace apartment» НЕТ (он прежний), K и N лежат рядом ключом `kvartira_kn`;
    предложение вне цитаты ставит раннер снимка (здесь — независимая копия его `addendum`)."""
    rules(tmp_path, monkeypatch, True)
    ctx = ctx_for(tmp_path)
    kv_v_tablicu(ctx, {'apartments': 2, 'vzyata': 2, 'po_umolchaniyu': 2})
    was, was_text = dlya(ctx), opus_text(ctx)
    d = tpr.pripisat(ctx)
    assert d == {'text': TRACE_2_OF_2, 'K': 2, 'N': 2}
    ob = dlya(ctx)
    assert ob['dlya_llm'] == NO_LISTING == was['dlya_llm'] and 'Trace apartment' not in ob['dlya_llm']      # заглушку и текст не трогаем, строки внутри нет
    assert ob[tpr.KN_KEY] == {'K': 2, 'N': 2} and {k: v for k, v in ob.items() if k != tpr.KN_KEY} == was       # изменился ровно один ключ
    text = opus_text(ctx)
    assert text != was_text and 'Trace apartment' not in text and 'matches these numbers' not in text
    assert text.endswith('This sheet shows 2 complete apartments. Trace only apartment 2 (counting complete apartments left to right, then top to bottom); leave the others out.')
    assert 'From the listing' not in text and '"' not in text.split('\n\n', 1)[1]                              # заглушка — без кавычек «из объявления»
    after = listing_bytes(ctx)
    assert tpr.pripisat(ctx) == d and listing_bytes(ctx) == after                                              # повтор — без записи
    assert text.count('Trace only apartment') == 1


def test_pripiska_kn_key_with_listing_text_sentence_is_outside_the_quote(tmp_path, monkeypatch):
    rules(tmp_path, monkeypatch, True)
    ctx = ctx_for(tmp_path, obyavlenie='комнат 2; общая 62,6 м²')
    kv_v_tablicu(ctx, {'apartments': 3, 'vzyata': 1})
    tpr.pripisat(ctx)
    ob = dlya(ctx)
    assert ob['dlya_llm'] == 'комнат 2; общая 62,6 м²' and ob[tpr.KN_KEY] == {'K': 1, 'N': 3}                 # объявление нетронуто
    text = opus_text(ctx)
    cited = text.split('"')[1]                                                                                 # то, что внутри кавычек объявления
    assert cited == 'комнат 2; общая 62,6 м²' and 'apartment' not in cited
    assert 'matches these numbers' not in text and text.endswith('Trace only apartment 1 (counting complete apartments left to right, then top to bottom); leave the others out.')
    assert 'This sheet shows 3 complete apartments.' in text


def test_pripiska_one_apartment_text_is_byte_for_byte_the_old_one(tmp_path, monkeypatch):
    """−контроль (д): N = 1 / нет данных / мусор — ключа нет, `listing.json` и собранный текст побайтно как раньше (и с заглушкой, и с объявлением)."""
    rules(tmp_path, monkeypatch, True)
    for obyav in ('', 'комнат 2; общая 62,6 м²'):
        for kv in (None, {'apartments': 1, 'vzyata': 1}, {'apartments': 2}, {'apartments': 2, 'vzyata': 3}):
            sub = tmp_path / ('o' if obyav else 's')
            sub.mkdir(exist_ok=True)
            ctx = ctx_for(sub, obyavlenie=obyav)
            if kv is not None:
                kv_v_tablicu(ctx, kv)
            was = listing_bytes(ctx)
            assert tpr.pripisat(ctx) is None and listing_bytes(ctx) == was and tpr.KN_KEY not in dlya(ctx)
            assert opus_text(ctx) == opus_text_stary(ctx)
            assert hashlib.sha256(opus_text(ctx).encode()).hexdigest() == hashlib.sha256(opus_text_stary(ctx).encode()).hexdigest()


def test_pripiska_kn_key_survives_p4_rewrite_of_listing(tmp_path, monkeypatch):
    """П4 (`try_ploshchad.podgotovit`) после агента переписывает `dlya_llm` и пишет весь `obyavlenie` назад — ключ K/N не теряется (его же читает `try_etazhi._dobavki`)."""
    rules(tmp_path, monkeypatch, True)
    ctx = ctx_for(tmp_path, listing_text='общая площадь 54,3 м²')
    kv_v_tablicu(ctx, {'apartments': 2, 'vzyata': 1})
    tpr.pripisat(ctx)
    tpl.podgotovit(ctx)
    ob = dlya(ctx)
    assert ob['dlya_llm'] == 'общая 54,3 м²' and ob[tpl.AGENT_KEY] == NO_LISTING and ob[tpr.KN_KEY] == {'K': 1, 'N': 2}


def test_pripiska_one_apartment_or_no_data_no_line_file_untouched(tmp_path, monkeypatch):
    rules(tmp_path, monkeypatch, True)
    ctx = ctx_for(tmp_path)
    was = listing_bytes(ctx)
    assert tpr.pripisat(ctx) is None                                                                  # нет komnaty.json
    for kv in (None, {}, {'apartments': 1, 'vzyata': 1}, {'apartments': 2}, {'vzyata': 1}, {'apartments': True, 'vzyata': 1}, {'apartments': 2, 'vzyata': True},
               {'apartments': 2, 'vzyata': 0}, {'apartments': 2, 'vzyata': 3}, {'apartments': '2', 'vzyata': '1'}, 'x'):
        kv_v_tablicu(ctx, kv)
        assert tpr.pripisat(ctx) is None and listing_bytes(ctx) == was, kv
    (ctx.wd / 'komnaty.json').write_text('{битый', encoding='utf-8')
    assert tpr.pripisat(ctx) is None and listing_bytes(ctx) == was                                    # битая таблица — не роняет, строки нет


def test_pripiska_k_is_human_choice_else_default_from_router1_functions(tmp_path, monkeypatch):
    """K — то, что записал komnaty_step после `odna_kvartira(…, vzyat=vybor_cheloveka(wd))`: выбор человека (`komnaty-kvartira.txt`) → он, нет файла → по объявлению."""
    rules(tmp_path, monkeypatch, True)
    ctx = ctx_for(tmp_path)
    was = listing_bytes(ctx)
    for fajl, want in ((None, 2), ('1', 1), ('2', 2), ('9', 2)):                                          # по объявлению (25,4 м²) — квартира 2; 9 — нет такой, по умолчанию
        (ctx.plans / ctx.sid / 'listing.json').write_bytes(was)
        if fajl is not None:
            (ctx.wd / te.KVARTIRA_FAJL).write_text(fajl, encoding='utf-8')
        _, kv = te.odna_kvartira(_dve(), 'Общая площадь 25,4 м²', '', vzyat=te.vybor_cheloveka(ctx.wd))
        kv_v_tablicu(ctx, kv)
        tpr.pripisat(ctx)
        assert dlya(ctx)[tpr.KN_KEY] == {'K': want, 'N': 2} and 'Trace apartment' not in dlya(ctx)['dlya_llm'], fajl


def test_storozh_opus_gets_nothing_from_the_person(tmp_path, monkeypatch):
    """Сторож (совет 112 § ❗ п.4): человек ввёл 99 м² руками, словами, в тексте загрузки и комментарием — в тексте задания Opus «99» нет, строк площади и комментария нет;
    только K of N."""
    rules(tmp_path, monkeypatch, True)
    ctx = ctx_for(tmp_path, listing_text='Квартира, общая площадь 99 м²')                          # слова человека при загрузке
    kv_v_tablicu(ctx, {'apartments': 2, 'vzyata': 2, 'po_umolchaniyu': 2},
                 obshchaya={'ploshchad': {'znach': 99.0, 'src': 'ruki', 'person': 99.0, 'listing': None, 'plan': None}})   # руки
    (ctx.wd / 'komnaty-pravki.json').write_text(json.dumps([{'tip': 'obshchaya', 'znach': 99}]), encoding='utf-8')
    (ctx.wd / 'komnaty-comment.txt').write_text('Моя квартира на 99 м², слева', encoding='utf-8')            # комментарий Э2 (файл, как в версии 1)
    (ctx.wd / 'komnaty-kvartira.txt').write_text('2', encoding='utf-8')
    tpr.pripisat(ctx)
    text = opus_text(ctx)
    assert 'Trace only apartment 2 (counting' in text
    assert storozh_cheloveka(text, ('99', 'Моя квартира', 'слева')) == []
    assert 'Apartment total area' not in text and 'Comment from the person' not in text


def test_minus_storozh_is_red_on_old_cycle1_text():
    """−контроль самого сторожа: текст, каким его собирала приписка цикла 1 (041e3c68e: площадь от человека + комментарий дословно), — красный."""
    old = PROMPT + '"Apartment total area: 99 m2 (from the person).\nComment from the person (verbatim): Моя квартира на 99 м², слева"'
    assert set(storozh_cheloveka(old, ('99', 'Моя квартира'))) >= {'99', 'Моя квартира', 'Comment from the person', 'Apartment total area', 'from the person'}
    assert storozh_cheloveka(PROMPT + '"' + NO_LISTING + '. ' + TRACE_2_OF_2 + '"', ('99',)) == []


def test_pripiska_module_has_no_person_branches():
    """Из модуля убрано всё человеческое: ни площади от человека, ни комментария (их функций нет)."""
    for name in ('ploshchad', 'kommentarij', 'stroka_ploshchadi', 'stroka_kommentariya', 'COMMENT_FILE', 'COMMENT_MAX', 'OT_CHELOVEKA'):
        assert not hasattr(tpr, name), name
    assert tpr.stroka_kvartiry(3, 4) == 'Trace apartment 3 of 4 (counting complete apartments left to right, then top to bottom).'


def test_pripiska_empty_choice_file_is_default_and_k_is_vzyata_not_po_umolchaniyu(tmp_path, monkeypatch):
    """Формат router-1: `komnaty-kvartira.txt` — одна строка, номер от 1; ПУСТОЙ файл = человек не выбирал → по умолчанию. В приписку идёт `vzyata` (выбор человека), не `po_umolchaniyu`."""
    rules(tmp_path, monkeypatch, True)
    ctx = ctx_for(tmp_path)
    was = listing_bytes(ctx)
    for fajl, want_k in (('', 2), ('\n', 2), ('1\n', 1)):                                  # по объявлению (25,4 м²) по умолчанию — 2; человек выбрал 1
        (ctx.plans / ctx.sid / 'listing.json').write_bytes(was)
        (ctx.wd / te.KVARTIRA_FAJL).write_text(fajl, encoding='utf-8')
        _, kv = te.odna_kvartira(_dve(), 'Общая площадь 25,4 м²', '', vzyat=te.vybor_cheloveka(ctx.wd))
        assert kv['po_umolchaniyu'] == 2 and kv['vzyata'] == want_k
        kv_v_tablicu(ctx, kv)
        assert tpr.pripisat(ctx) == {'text': tpr.stroka_kvartiry(want_k, 2), 'K': want_k, 'N': 2}, repr(fajl)


def test_pripiska_no_match_with_listing_k_is_vzyata_even_without_default(tmp_path, monkeypatch):
    """После kvartira-knopka (861c4f93f, порог 10 %): общая из объявления не совпала ни с одной квартирой → `po_umolchaniyu` = None, `vybor_nuzhen`. В приписку всё равно идёт `vzyata`: выбор человека, а у старого задания без файла — ближайшая квартира."""
    rules(tmp_path, monkeypatch, True)
    ctx = ctx_for(tmp_path)
    was = listing_bytes(ctx)
    for fajl in ('', '1\n', '2\n'):
        (ctx.plans / ctx.sid / 'listing.json').write_bytes(was)
        (ctx.wd / te.KVARTIRA_FAJL).write_text(fajl, encoding='utf-8')
        _, kv = te.odna_kvartira(_dve(), 'Общая площадь 90 м²', '', vzyat=te.vybor_cheloveka(ctx.wd))
        assert kv['po_umolchaniyu'] is None and kv.get('vybor_nuzhen') is True and kv['vzyata'] in (1, 2)
        if fajl.strip():
            assert kv['vzyata'] == int(fajl)
        kv_v_tablicu(ctx, kv)
        assert tpr.pripisat(ctx) == {'text': tpr.stroka_kvartiry(kv['vzyata'], 2), 'K': kv['vzyata'], 'N': 2}, repr(fajl)
