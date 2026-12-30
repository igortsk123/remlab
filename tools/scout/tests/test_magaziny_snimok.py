"""Снимок «Каталог → Магазины» (Z177-n59): пять стадий, четыре состояния, фразы причин, статусы фидов. На заглушках — без базы и сети."""
import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))

import magaziny_snimok as MS  # noqa: E402
import vedomost as VD  # noqa: E402

UTC = datetime.timezone.utc


def _r(**kw):
    r = {'sku': '1:a', 'status': 'active', 'cat_role': 'диван', 'image_url': 'y', 'price_rub': 100, 'mesh_required': True, 'in_stock': True,
         'w_cm': 1, 'd_cm': 1, 'h_cm': 1, 'len_cm': None, 'dia_cm': None, 'stock_evidence_at': '2026-12-01', 'enrichment_status': 'current',
         'source_sha': 'abc', 'verdict': 'ok', 'mesh_status': 'none', 'demand_status': None, 'job_status': None,
         'binding_status': None, 'published_3d': None, 'binding_reason': None}
    r.update(kw)
    return r


def _e(**kw):
    e = {'mid': 1, 'eid': 'a', 'shop': 'x.ru', 'article': 'A1', 'name': 'Диван', 'availability_state': 'in_stock', 'stock_probe_at': None,
         'last_seen': None, 'photo_alive': True, 'foto': 'http://f', 'ssylka': 'http://s', 'price': 100, 'top_style': 'сканди',
         'ima_stili': True, 'page_state': 'alive'}
    e.update(kw)
    return e


def _znaki(t):
    return tuple(t['stadii'][k]['znak'] for k in MS.STADII)


def test_ready_model_on_site():
    t = MS.sobrat_tovar(_r(mesh_status='ready', binding_status='ready', published_3d='true'), _e())
    assert t['sostoyanie'] == 'model_est' and t['v_3d'] and _znaki(t) == ('ok',) * 5 and t['prichina'] == '' and t['priyato'] is True


def test_goden_no_model_queued():
    t = MS.sobrat_tovar(_r(job_status='queued'), _e())
    assert t['sostoyanie'] == 'goden_net_modeli' and _znaki(t) == ('ok', 'ok', 'ok', 'ok', 'wip')
    assert t['prichina'] == 'в очереди на модель'


def test_goden_not_queued_has_reason_phrase():
    t = MS.sobrat_tovar(_r(), _e())
    assert t['sostoyanie'] == 'goden_net_modeli' and t['prichina'] == 'модели ещё нет'


def test_not_required_is_ne_nuzhna():
    t = MS.sobrat_tovar(_r(mesh_required=False), _e())
    assert t['sostoyanie'] == 'ne_nuzhna' and t['stadii']['model']['znak'] == 'na' and t['prichina'] == 'модель не нужна'


def test_stage_order_is_sequential():
    t = MS.sobrat_tovar(_r(in_stock=False), _e())                 # не прошёл выбор → дальше «не дошёл»
    assert _znaki(t)[:4] == ('fail', 'wait', 'wait', 'wait') and t['prichina'] == 'нет в наличии'
    assert t['sostoyanie'] == 'ne_goden'


def test_dims_fail_reason():
    t = MS.sobrat_tovar(_r(w_cm=None), _e())
    assert _znaki(t)[:3] == ('ok', 'ok', 'fail') and t['prichina'] == 'нет габаритов'


def test_no_style_is_not_goden():
    t = MS.sobrat_tovar(_r(), _e(ima_stili=False))
    assert t['sostoyanie'] == 'ne_goden' and t['stadii']['stili']['znak'] == 'wip' and t['prichina'].startswith('ждёт стиль')


def test_enrichment_waits_under_styles():
    t = MS.sobrat_tovar(_r(enrichment_status='stale'), _e())
    assert t['stadii']['stili']['znak'] == 'wip' and t['prichina'] == 'описание устарело' and t['sostoyanie'] == 'ne_goden'


def test_photo_verdict_phrase_no_double_prefix():
    t = MS.sobrat_tovar(_r(verdict='photo_too_small'), _e())
    assert t['stadii']['zagruzka']['znak'] == 'fail' and t['prichina'] == 'фото мелкое'


def test_blocked_reasons_first_by_table_plus_n():
    r = _r(mesh_status='ready', binding_status='blocked', binding_reason='["family_colour_mismatch:a→b","product_mesh_rejected","catalog_dims_missing"]')
    t = MS.sobrat_tovar(r, _e())
    assert t['sostoyanie'] == 'ne_goden' and t['stadii']['model']['znak'] == 'fail' and t['prichina'] == 'забракована +2'


def test_model_est_zamechanie_vmesto_prichiny():
    """c2 29.12 п.1: у «Модель есть» причины нет, а «сейчас нет в наличии / пропало фото» — замечание; у остальных `zamechanie` пустое."""
    r = _r(mesh_status='ready', binding_status='ready', published_3d='true', in_stock=False)
    t = MS.sobrat_tovar(r, _e())
    assert t['sostoyanie'] == 'model_est' and t['prichina'] == '' and t['zamechanie'] == 'нет в наличии'
    t = MS.sobrat_tovar(_r(mesh_status='ready', binding_status='ready', published_3d='true'), _e())
    assert t['prichina'] == '' and t['zamechanie'] == ''
    t = MS.sobrat_tovar(_r(in_stock=False), _e())
    assert t['sostoyanie'] == 'ne_goden' and t['prichina'] == 'нет в наличии' and t['zamechanie'] == ''


def test_razmery_ne_soshlis_i_cvet_ne_izmeren():
    """c2 29.12 п.2: коды расхождения размеров модели и паспорта и «цвет меша не измерен» получают русские фразы (не «причина: код»)."""
    for kod in ('family_passport_mismatch:w', 'passport_mismatch:d', 'family_passport_mismatch:h'):
        assert MS.fraza_koda(kod) == 'размеры не сошлись'
    assert MS.fraza_koda('mesh_color_mismatch:unmeasured') == 'цвет не измерен'
    assert MS.fraza_koda('passport_dim_missing:d') == 'нет размера в паспорте'                     # прежнее не сломано
    r = _r(mesh_status='ready', binding_status='blocked', binding_reason='["family_passport_mismatch:w"]')
    t = MS.sobrat_tovar(r, _e())
    assert t['sostoyanie'] == 'ne_goden' and t['prichina'] == 'размеры не сошлись' and t['zamechanie'] == ''


def test_stili_ball_na_tovar_i_porog():
    """c2 29.12 п.1: `stili` — шесть чисел из базы, `stili_goden` — те, что ≥ порога профиля; нет оценок — пусто («нет данных»), не нули."""
    assert MS.STILI_POROG == 6.6
    e = _e(stili=MS.stili_tovara('{"лофт": 8.04, "сканди": 6.6, "джапанди": 3, "лишний": 9}'))
    t = MS.sobrat_tovar(_r(), e)
    assert t['stili'] == {'сканди': 6.6, 'лофт': 8.0, 'джапанди': 3.0} and t['stili_goden'] == ['сканди', 'лофт']
    for bad in ('', 'null', '{}', '{oops', '[1]'):
        assert MS.stili_tovara(bad) == {}
    t = MS.sobrat_tovar(_r(), _e())
    assert t['stili'] == {} and t['stili_goden'] == []


def test_raspisanie_sledujushchij_start_i_cron_sovpadaet_s_crontab():
    """Расписание цикла в снимке = строка `refresh_daily.sh` в `infra/dev/crontab` (иначе поле соврёт после переноса крона)."""
    sej = datetime.datetime(2026, 12, 29, 17, 30, tzinfo=UTC)
    assert MS.sleduyushchij_start(sej) == '2026-12-30T10:40+00:00'
    assert MS.sleduyushchij_start(sej.replace(hour=9)) == '2026-12-29T10:40+00:00'
    path = os.path.join(HERE, '..', '..', '..', 'infra', 'dev', 'crontab')
    if os.path.exists(path):
        line = next((x for x in open(path, encoding='utf-8') if 'refresh_daily' in x and not x.lstrip().startswith('#')), '')
        assert line.startswith('%d %d ' % (MS.ZAPUSK_UTC[1], MS.ZAPUSK_UTC[0])), line


def test_pusto_i_status_slovami():
    """c2 29.12 п.5: магазин без активных товаров — `pusto`; статус — словами («Давно не обновлялся»)."""
    sej = datetime.datetime(2026, 12, 29, 17, 30, tzinfo=UTC)
    t = MS.sobrat_tovar(_r(status='gone'), _e(mid=7))
    m = MS.svodka_magazinov([t], {'7': [{'itog': 'ok', 'prinyato': 0, 'vremya': '2026-11-03 10:40:49+00:00'}]}, sej)[0]
    assert m['pusto'] is True and m['status'] == 'ustarel' and m['status_fraza'] == 'Давно не обновлялся'
    t = MS.sobrat_tovar(_r(), _e(mid=8))
    m = MS.svodka_magazinov([t], {'8': [{'itog': 'ok', 'prinyato': 5, 'vremya': '2026-12-29 11:38:00+00:00'}]}, sej)[0]
    assert m['pusto'] is False and m['status_fraza'] == 'Работает'


def test_stadii_nesut_metku_vremeni_ili_pusto():
    """c2 29.12 п.4: у стадии — `s`, метка исходных данных (наличие, фото, оценка стилей, модель); нет метки — None («нет данных»)."""
    t = MS.sobrat_tovar(_r(), _e(vremena={'vybor': '2026-12-29 10:00:00+00', 'stili': '2026-12-28 16:31:57+00'}))
    assert t['stadii']['vybor']['s'] == '2026-12-29 10:00:00+00' and t['stadii']['stili']['s'] == '2026-12-28 16:31:57+00'
    assert t['stadii']['gabarity']['s'] is None and t['stadii']['model']['s'] is None
    assert MS.sobrat_tovar(_r(), _e())['stadii']['vybor']['s'] is None


def test_vhod_v_etap_tochno_tolko_posle_smeny():
    """c2/владелец 29.12 п.4: «в этапе с» — сравнение с прошлым снимком; первый раз — `vidim_s`, смена знака — `tochno`, без смены время держится."""
    t1 = MS.sobrat_tovar(_r(in_stock=False), _e())
    s1 = datetime.datetime(2026, 12, 29, 17, 0, tzinfo=UTC)
    st = MS.vhod_v_etap([t1], {}, s1)
    assert t1['etap'] == 'vybor' and t1['etap_s'] == '2026-12-29T17:00:00+00:00' and t1['etap_vk'] == 'vidim_s'
    t2 = MS.sobrat_tovar(_r(in_stock=False), _e())                     # тот же знак: время держится, точность не растёт
    MS.vhod_v_etap([t2], st, s1 + datetime.timedelta(hours=1))
    assert t2['etap_s'] == '2026-12-29T17:00:00+00:00' and t2['etap_vk'] == 'vidim_s'
    t3 = MS.sobrat_tovar(_r(), _e())                                   # появилось наличие: знак сменился — теперь точно
    st3 = MS.vhod_v_etap([t3], st, s1 + datetime.timedelta(hours=2))
    assert t3['stadii']['vybor']['v'] == '2026-12-29T19:00:00+00:00' and t3['stadii']['vybor']['vk'] == 'tochno'
    assert t3['etap'] == 'model' and st3[t3['sku']][0][0] == 'ok'
    assert MS.vhod_v_etap([MS.sobrat_tovar(_r(), _e())], {'1:a': 'мусор'}, s1)                       # битое состояние не роняет


def test_spisok_fidov_s_adresom_i_pusto_pravilo(tmp_path, monkeypatch):
    """Владелец 29.12 п.3/5: у магазина список его фидов с адресом (Гдеслон — по хешу, свой загрузчик — без адреса); правило «Пусто» названо."""
    h = 'a' * 40
    p = tmp_path / 'f.json'
    p.write_text(json.dumps({h: {'state': 'fresh', 'offers': 5, 'yml_date': '2026-12-29 13:00', 'mids': [7]}, 'hoff': {'state': 'fresh', 'offers': 9, 'mids': [8]}}))
    monkeypatch.setenv('SCOUT_FEED_FRESHNESS', str(p))
    fs = MS.fajly_fidov()
    assert fs[0]['adres'] == 'https://export.gdeslon.ru/uploads/exports/' + h + '.xml.zip' and fs[0]['istochnik'] == 'Гдеслон'
    assert fs[1]['adres'] is None and 'advcake' in fs[1]['istochnik']
    sej = datetime.datetime(2026, 12, 29, 17, 30, tzinfo=UTC)
    m = MS.svodka_magazinov([MS.sobrat_tovar(_r(), _e(mid=7))], {}, sej, fs)[0]
    assert [f['fid'] for f in m['fidy_spisok']] == ['a' * 10] and 'нет ни одного активного товара' in MS.PUSTO_PRAVILO


def test_unknown_code_is_shown_not_hidden():
    assert MS.fraza_koda('zzz_new_code') == 'причина: zzz_new_code'
    assert MS.fraza('site_blocked:x', '["zzz_new_code"]') == 'причина: zzz_new_code'


def test_truncated_reasons_do_not_crash():
    assert MS.kody_modeli('["a","b') == ['a', 'b']
    assert MS.kody_modeli('') == [] and MS.kody_modeli('null') == []


def test_every_ledger_reason_has_a_phrase():
    """Любая причина ведомости (`vedomost.classify`) получает русскую фразу, а не «причина: …» — иначе экран покажет код."""
    prichiny = set()
    base = _r()
    for kw in ({'status': 'archived'}, {'status': 'missing'}, {'cat_role': ''}, {'image_url': None}, {'price_rub': 0}, {'mesh_required': False},
               {'enrichment_status': 'stale'}, {'enrichment_status': 'pending'}, {'w_cm': None}, {'in_stock': False}, {'stock_evidence_at': None},
               {'source_sha': None}, {'verdict': None}, {'verdict': 'photo_too_small'}, {'verdict': 'collage'}, {'verdict': 'tiny_object'},
               {'verdict': 'bad_cutout'}, {'mesh_status': 'rejected'}, {'mesh_status': 'quarantine'}, {'mesh_status': 'stale'},
               {'job_status': 'queued'}, {'demand_status': 'wanted'}, {},
               {'mesh_status': 'ready', 'binding_status': 'ready'}, {'mesh_status': 'ready', 'binding_status': 'ready', 'published_3d': 'true'},
               {'mesh_status': 'ready'}):
        prichiny.add(VD.classify({**base, **kw})['reason'])
    for p in prichiny:
        assert not MS.fraza(p, '["catalog_dims_missing"]').startswith('причина:'), p


def test_fraza_koda_table_covers_documented_codes():
    for kod, ozhid in (('orientation_review_pending', 'ждёт поворота'), ('rep:orientation_review_pending', 'ждёт поворота'),
                       ('passport_dim_missing:w', 'нет размера в паспорте'), ('family_passport_dim_missing:h', 'нет размера в паспорте'),
                       ('catalog_dims_missing', 'нет габаритов'), ('family_colour_mismatch:a→b', 'цвет не совпал'),
                       ('appearance_unverified', 'вид не проверен'), ('rep:owner_verdict:redo', 'забракована'), ('mesh_quarantine:cut', 'вырезка не прошла')):
        assert MS.fraza_koda(kod) == ozhid, kod


def _zap(itog, prinyato, vremya, bylo=100):
    return {'data': vremya[:10], 'vremya': vremya, 'vzyato': prinyato, 'prinyato': prinyato, 'dubli': 0, 'bylo': bylo, 'procent': None,
            'itog': itog, 'karantin': itog != 'ok', 'prinuditelno': False}


def test_feed_status():
    now = datetime.datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
    assert MS.status_fida([], now) == ('net_zapuskov', None)
    assert MS.status_fida([_zap('ok', 90, '2026-12-29 11:00:00+00')], now)[0] == 'ok'
    assert MS.status_fida([_zap('shrunk', 50, '2026-12-29 11:00:00+00'), _zap('ok', 90, '2026-12-28 11:00:00+00')], now) == ('karantin', '2026-12-28 11:00:00+00')
    assert MS.status_fida([_zap('ok', 90, '2026-12-20 11:00:00+00')], now)[0] == 'ustarel'
    assert MS.status_fida([_zap('ok', 0, '2026-11-03 11:00:00+00')], now) == ('ustarel', None)       # «принято 0» не считается успешным забором


def test_runs_percent_and_quarantine():
    runs = [{'mid': '5', 'run_date': '2026-12-29', 'created_at': '2026-12-29 10:00:00+00', 'raw': '120', 'accepted': '80', 'dubli': '0',
             'bylo': '100', 'verdict': 'shrunk', 'forced': 'f', 'end': 'e'}]
    z = MS.zapuski(runs)['5'][0]
    assert z['procent'] == 80.0 and z['karantin'] is True and z['itog'] == 'shrunk'


def test_shop_summary_counts():
    ts = [MS.sobrat_tovar(_r(mesh_status='ready', binding_status='ready', published_3d='true'), _e()),
          MS.sobrat_tovar(_r(job_status='queued'), _e()),
          MS.sobrat_tovar(_r(mesh_required=False), _e())]
    s = MS.svodka_magazinov(ts, {'1': [_zap('ok', 90, '2026-12-29 11:00:00+00')]}, datetime.datetime(2026, 12, 29, 12, 0, tzinfo=UTC))[0]
    assert s['tovarov'] == 3 and s['v_3d'] == 1 and s['status'] == 'ok' and s['model_prinyato'] == 1
    assert s['sostoyaniya'] == {'model_est': 1, 'goden_net_modeli': 1, 'ne_goden': 0, 'ne_nuzhna': 1}


def test_priyato_tolko_published_3d_true_a_ne_false():
    """Принята = ready + привязка ready + published_3d=true; 'false' (boolean из базы текстом) — не принята, хотя ведомость даёт `done`."""
    pub = MS.sobrat_tovar(_r(mesh_status='ready', binding_status='ready', published_3d='true'), _e())
    net = MS.sobrat_tovar(_r(mesh_status='ready', binding_status='ready', published_3d='false'), _e())
    assert pub['priyato'] is True and net['priyato'] is False and net['sostoyanie'] == 'model_est'
    assert MS.opublikovana({'published_3d': 'f'}) is False and MS.opublikovana({'published_3d': None}) is False and MS.opublikovana({'published_3d': True}) is True


def test_json_is_serialisable():
    t = MS.sobrat_tovar(_r(), _e())
    assert json.loads(json.dumps(t, ensure_ascii=False))['sku'] == '1:a'
