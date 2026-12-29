"""Z182-n2 · бот @RemLab_Azure_bot: меню из трёх кнопок + «Ещё», «📊 Статистика» читает ТОЛЬКО файл снимка (ни одного вызова Azure), карточка сервиса, «по состоянию на».
Поддельные Telegram и Azure из test_azure_bot_klyuch; живых вызовов нет."""
import json

import test_azure_bot_klyuch as T

B = T.B
PG = T.PG
SN = B.SR
SE = B.ST

SCHET = {'2026-12-22': {'Foundry Models': 5.0, 'Redis Cache': 0.9}, '2026-12-23': {'Foundry Models': 3.0, 'Redis Cache': 0.2}}
GPT = {'2026-12-23': 12.5, '2026-12-22': 4.0}


def snimok(tmp_path, monkeypatch, sn=None):
    p = tmp_path / 'raskhod-snimok.json'
    sn = sn or SN.sobrat(None, SCHET, [], GPT, T.T0)
    SN.zapisat(str(p), sn)
    monkeypatch.setattr(B, 'SNIMOK_FAJL', str(p))
    return p


def test_statistika_iz_fajla_bez_azure(tmp_path, monkeypatch):
    snimok(tmp_path, monkeypatch)
    mir = T.Mir()
    b, _ = T.bot(tmp_path, mir)
    for komanda in ('/statistika', '📊 Статистика'):
        b.obrabotat(T.upd(komanda))
        o = T.otvety(mir)[-1]
        assert 'по состоянию на 23.12 12:00 (Лондон)' in o and 'GPT (Astra и Luna)' in o and 'Salad — нет данных' in o
    assert [m for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u] == []           # ни входа, ни чтения Azure


def test_statistika_net_fajla_chestno(tmp_path, monkeypatch):
    monkeypatch.setattr(B, 'SNIMOK_FAJL', str(tmp_path / 'net.json'))
    mir = T.Mir()
    b, _ = T.bot(tmp_path, mir)
    b.obrabotat(T.cb('statistika'))
    assert 'Данных ещё нет' in T.ekran(mir)
    assert [m for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u] == []


def test_statistika_knopka_kartochka_servisa_i_nazad(tmp_path, monkeypatch):
    snimok(tmp_path, monkeypatch)
    mir = T.Mir()
    b, _ = T.bot(tmp_path, mir)
    b.obrabotat(T.cb('statistika'))
    ds = [k['callback_data'] for r in T.ekran_knopki(mir) for k in r]
    assert 'menu' in ds and any(d.startswith('st:') for d in ds)
    b.obrabotat(T.cb('st:Foundry Models', n=2))
    assert mir.tg[-1][0] == 'editMessageText' and 'GPT' in T.ekran(mir) and 'по состоянию на' in T.ekran(mir)
    assert [m for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u] == []


def test_menyu_tri_knopki_i_esche(tmp_path, monkeypatch):
    snimok(tmp_path, monkeypatch)
    mir = T.Mir()
    b, _ = T.bot(tmp_path, mir)
    b.obrabotat(T.upd('/start'))
    assert [k['text'] for r in mir.tg[-1][1]['reply_markup']['inline_keyboard'] for k in r] == ['📊 Статистика', '💰 Пороги денег', '⛔ Остановить сервис', '⋯ Ещё']
    b.obrabotat(T.cb('esche'))
    nadpisi = [k['text'] for r in T.ekran_knopki(mir) for k in r]
    for nuzhno in ('🔑 Вставить данные Azure', '🛡 Сторож', '🔔 Тревоги', '🔍 Проверить ключ', '📈 Ступень Microsoft', 'ℹ️ Помощь', '🏠 Меню'):
        assert nuzhno in nadpisi, nuzhno


def test_staroe_dostupno_komandami_i_stupen_zhiva(tmp_path, monkeypatch):
    snimok(tmp_path, monkeypatch)
    mir = T.Mir()
    b, _ = T.bot(tmp_path, mir)
    for komanda in ('/status', '/storozh', '/trevogi', '/zapushcheno', '/servisy', '/stupen', '/help'):
        assert komanda in B.KOMANDY or komanda == '/stupen', komanda
    b.obrabotat(T.upd('/stupen'))
    assert T.otvety(mir)                      # прежняя «Статистика» (ступень Microsoft) отвечает, как раньше


def _vkl(pf):
    return json.loads(pf.read_text()).get('servisy_vkl', {})


def test_ostanovit_servis_ot_knopki_do_zapisi(tmp_path):
    mir = T.Mir()
    b, pf, _zh = T.bot_porogi(tmp_path, mir)
    b.obrabotat(T.cb('ostanovit'))
    ds = [k['callback_data'] for r in T.ekran_knopki(mir) for k in r]
    assert {'sv:gpt', 'sv:cpu', 'stop', 'menu'} <= set(ds) and len(ds) == 13 + 2 + 1 and 'fl:boevoj_ostanovka' in ds and 'fl:cpu_vo_progon' not in ds and 'Остановленных сервисов нет' in T.ekran(mir)
    b.obrabotat(T.cb('sv:gpt', n=2))
    assert 'Остановить: Сервис «GPT»' in T.ekran(mir) and _vkl(pf) == {}                  # вопрос показан, файл ещё не тронут
    tok = T.zapros_id(mir)
    b.obrabotat(T.cb('pg_da:' + tok, n=3))
    assert _vkl(pf) == {'gpt': False} and 'остановлен' in T.ekran(mir) and 'Контроллер не примет' in T.ekran(mir)
    assert PG.proverit(json.loads(pf.read_text())) == []                                    # файл по-прежнему годен для контроллера и сторожа
    assert [m for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u] == []
    b.obrabotat(T.cb('ostanovit', n=4))
    assert 'Остановлены сейчас: GPT' in T.ekran(mir) and '▶️ GPT' in [k['text'] for r in T.ekran_knopki(mir) for k in r]


def test_vklyuchit_obratno_zhdet_15_minut_i_otmena_ne_trogaet(tmp_path):
    mir = T.Mir()
    b, pf, _zh = T.bot_porogi(tmp_path, mir)
    p = json.loads(pf.read_text())
    p['servisy_vkl'] = {'gpt': False}
    pf.write_text(json.dumps(p))
    b.obrabotat(T.cb('sv:gpt'))
    assert 'Включить: Сервис «GPT»' in T.ekran(mir) and '15 минут' in T.ekran(mir)
    b.obrabotat(T.cb('pg_da:' + T.zapros_id(mir), n=2))
    assert _vkl(pf) == {'gpt': False} and 'Вступит в' in T.ekran(mir)                      # включение — только через 15 минут
    b.obrabotat(T.cb('sv:cpu', n=3))
    assert 'Остановить: Сервис «Обычные машины»' in T.ekran(mir)                           # остановка соседнего сервиса не ждёт
    b.obrabotat(T.cb('pg_net:' + T.zapros_id(mir), n=4))
    assert _vkl(pf) == {'gpt': False}


def test_servis_cherez_set_i_chuzhoe_imya_ne_prohodyat(tmp_path):
    mir = T.Mir()
    b, pf, _zh = T.bot_porogi(tmp_path, mir)
    do = pf.read_text()
    b.obrabotat(T.upd('/set servisy_vkl.gpt 0'))
    assert 'Как менять порог' in T.otvety(mir)[-1] and 'servisy_vkl' not in T.otvety(mir)[-1] and pf.read_text() == do
    for dannye in ('sv:net_takogo', 'sv:', 'pg:servisy_vkl.gpt'):
        b.obrabotat(T.cb(dannye, n=5))
    assert pf.read_text() == do


def test_ostanovit_bez_fajla_porogov_chestno_i_stop_vsyo_ostayotsya(tmp_path):
    mir = T.Mir()
    b, _ = T.bot(tmp_path, mir, porogi_file=str(tmp_path / 'net.json'))
    b.obrabotat(T.cb('ostanovit'))
    ds = [k['callback_data'] for r in T.ekran_knopki(mir) for k in r]
    assert ds == ['stop', 'menu'] and 'Файл порогов не прочитал' in T.ekran(mir)


# ── Z163-n1 / Z182 этап Д: Salad и Clore из файла счётчика + ❗ ворот в бот ──
def salad_fajl(tmp_path, monkeypatch, vozrast_s=0, vorota=None, ok=True, machines=1):
    d = {'v': 1, 'at': T.T0.timestamp() - vozrast_s,
         'salad': {'ok': ok, 'machines': machines, 'running': 1, 'usd_h': 0.5, 'za_chas': 0.5, 'za_sutki': 3.1, 'hvatit_h': None, 'ostatok': None, 'groups': []},
         'clore': {'ok': True, 'zakazov': 0, 'balans_usd': 19.07, 'usd_sutki': None, 'cena_chitaetsya': True}, 'vorota': vorota or {}}
    p = tmp_path / 'salad-clore.json'
    p.write_text(json.dumps(d, ensure_ascii=False))
    monkeypatch.setenv('GUARD_SALAD_CLORE', str(p))
    return p


def test_statistika_pokazyvaet_salad_i_clore_iz_fajla(tmp_path, monkeypatch):
    snimok(tmp_path, monkeypatch)
    salad_fajl(tmp_path, monkeypatch, vozrast_s=300)
    mir = T.Mir()
    b, _ = T.bot(tmp_path, mir)
    b.obrabotat(T.upd('/statistika'))
    o = T.otvety(mir)[-1]
    assert 'Salad — за 24 ч ≈3,10 · сейчас ≈0,50 $/ч · машин 1 (работают 1)' in o and 'Clore — заказов 0 · баланс 19,07 $' in o and 'Salad: живых машин' not in o and 'ворот' not in o
    assert [m for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u] == []


def test_vorota_salad_naverhu_i_odno_soobshchenie_raz_v_2_chasa(tmp_path, monkeypatch):
    snimok(tmp_path, monkeypatch)
    tekst = '❗ Salad: живых машин 2 при допустимых 1'
    salad_fajl(tmp_path, monkeypatch, vorota={'mashin': tekst}, machines=2)
    mir = T.Mir()
    b, _ = T.bot(tmp_path, mir)
    b.obrabotat(T.upd('/statistika'))
    assert T.otvety(mir)[-1].startswith(tekst)
    st = {}
    b.napominanie_salad(st)
    b.napominanie_salad(st)
    assert T.otvety(mir).count(tekst) == 1 and len(st['salad_vorota']) == 1       # сообщением — один раз, не два
    st['salad_vorota']['mashin'] -= 3 * 3600                                       # прошло 3 часа — повтор
    b.napominanie_salad(st)
    assert T.otvety(mir).count(tekst) == 2
    salad_fajl(tmp_path, monkeypatch)                                              # вернулось в норму — сброс
    b.napominanie_salad(st)
    assert st['salad_vorota'] == {}


def test_schetchik_salad_molchit_i_net_fajla(tmp_path, monkeypatch):
    snimok(tmp_path, monkeypatch)
    salad_fajl(tmp_path, monkeypatch, vozrast_s=3 * 3600)
    mir = T.Mir()
    b, _ = T.bot(tmp_path, mir)
    st = {}
    b.napominanie_salad(st)
    assert 'Счётчик Salad молчит' in T.otvety(mir)[-1]
    b.obrabotat(T.upd('/statistika'))
    assert 'данные устарели' in T.otvety(mir)[-1]
    monkeypatch.setenv('GUARD_SALAD_CLORE', str(tmp_path / 'net.json'))
    n = len(T.otvety(mir))
    b.napominanie_salad({})
    b.obrabotat(T.upd('/statistika'))
    assert len(T.otvety(mir)) == n + 1 and 'Salad — нет данных' in T.otvety(mir)[-1]      # молчим про отсутствие файла, но экран честно «нет данных»


def test_salad_api_ne_prochitan_ne_nol(tmp_path, monkeypatch):
    snimok(tmp_path, monkeypatch)
    salad_fajl(tmp_path, monkeypatch, ok=False)
    mir = T.Mir()
    b, _ = T.bot(tmp_path, mir)
    b.obrabotat(T.upd('/statistika'))
    assert 'API Salad не прочитан' in T.otvety(mir)[-1]


# ── Z182-n3: флаги «боевая остановка» и «CPU во время прогона» ──
def _porogi_i_puls(tmp_path, mir, **puls):
    pf_dir = tmp_path / 'porogi-dir'
    pf_dir.mkdir(exist_ok=True)
    pf = pf_dir / 'porogi.json'
    pf.write_text(json.dumps(PG.PO_UMOLCHANIYU))
    b, _ = T.bot(tmp_path, mir, porogi_file=str(pf), porogi_log=str(tmp_path / 'porogi-pravki.log'), puls_file=str(T.puls_fajl(tmp_path, **puls)))
    return b, pf


def _flag(pf, k):
    return json.loads(pf.read_text()).get(k)


def test_boevaya_ostanovka_vklyuchaetsya_srazu_posle_podtverzhdeniya_i_otkatyvaetsya(tmp_path):
    mir = T.Mir()
    b, pf = _porogi_i_puls(tmp_path, mir)
    b.obrabotat(T.cb('ostanovit'))
    assert 'fl:boevoj_ostanovka' in [k['callback_data'] for r in T.ekran_knopki(mir) for k in r] and 'Включить боевую остановку' in ' '.join(k['text'] for r in T.ekran_knopki(mir) for k in r)
    assert 'только читает' in T.ekran(mir) and 'Включить боевую остановку' in T.ekran(mir)
    b.obrabotat(T.cb('fl:boevoj_ostanovka', n=2))
    assert 'Боевая остановка сервисов: включить?' in T.ekran(mir) and 'НАСТОЯЩИМИ' in T.ekran(mir) and 'Вступит сразу' in T.ekran(mir) and _flag(pf, 'boevoj_ostanovka') is None
    b.obrabotat(T.cb('pg_da:' + T.zapros_id(mir), n=3))
    assert _flag(pf, 'boevoj_ostanovka') is True and 'теперь включено' in T.ekran(mir)             # без 15 минут ожидания: это не ослабление
    assert PG.proverit(json.loads(pf.read_text())) == [] and PG.boevoj_ostanovka(json.loads(pf.read_text()))
    b.obrabotat(T.cb('fl:boevoj_ostanovka', n=4))                                                    # откат тем же путём
    assert 'выключить' in T.ekran(mir)
    b.obrabotat(T.cb('pg_da:' + T.zapros_id(mir), n=5))
    assert _flag(pf, 'boevoj_ostanovka') is False and 'Сторож снова только читает' in T.ekran(mir)
    assert [m for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u] == []


def test_ekran_ostanovki_govorit_pravdu_pro_boevoj_rezhim_po_pulsu(tmp_path):
    mir = T.Mir()
    b, pf = _porogi_i_puls(tmp_path, mir, ostanovki='boevye')
    p = json.loads(pf.read_text())
    p['boevoj_ostanovka'] = True
    pf.write_text(json.dumps(p))
    b.obrabotat(T.cb('ostanovit'))
    t = T.ekran(mir)
    assert 'Боевая остановка ВКЛЮЧЕНА' in t and 'Прод-сайт и закреплённая Salad не гасятся никогда' in t and 'только читает' not in t
    assert 'Выключить боевую остановку' in ' '.join(k['text'] for r in T.ekran_knopki(mir) for k in r)
    b.obrabotat(T.cb('sv:cpu', n=2))
    assert 'остановит и то, что уже работает' in T.ekran(mir) and 'Всё равно остановить' in T.ekran(mir)


def test_knopka_vse_ravno_ostanovit_cpu_tolko_kogda_storozh_zhdet_progon_i_cpu_ostanovlena(tmp_path):
    mir = T.Mir()
    b, pf = _porogi_i_puls(tmp_path, mir, ostanovki='boevye', progon_zhdet={'resurs': 'remlab-cpu1', 'cpu_pct': 40.0})
    b.obrabotat(T.cb('ostanovit'))
    assert 'fl:cpu_vo_progon' not in [k['callback_data'] for r in T.ekran_knopki(mir) for k in r]    # CPU не остановлена кнопкой — «всё равно» не нужно
    p = json.loads(pf.read_text())
    p['servisy_vkl'] = {'cpu': False}
    pf.write_text(json.dumps(p))
    b.obrabotat(T.cb('ostanovit', n=2))
    assert 'fl:cpu_vo_progon' in [k['callback_data'] for r in T.ekran_knopki(mir) for k in r] and 'идёт прогон' in T.ekran(mir)
    b.obrabotat(T.cb('fl:cpu_vo_progon', n=3))
    assert 'посреди прогона' in T.ekran(mir)
    b.obrabotat(T.cb('pg_da:' + T.zapros_id(mir), n=4))
    assert _flag(pf, 'cpu_vo_progon') is True
    b.obrabotat(T.cb('ostanovit', n=5))
    assert 'fl:cpu_vo_progon' not in [k['callback_data'] for r in T.ekran_knopki(mir) for k in r]    # разрешено — кнопку убираем


def test_vklyuchenie_cpu_obratno_sbrasyvaet_slovo_pro_progon(tmp_path):
    mir = T.Mir()
    b, pf = _porogi_i_puls(tmp_path, mir)
    p = json.loads(pf.read_text())
    p.update(servisy_vkl={'cpu': False}, cpu_vo_progon=True)
    pf.write_text(json.dumps(p))
    b._primenit_porog(p, B.SERVIS_PREFIKS + 'cpu', False, True, posle_ozhidaniya=True)
    r = json.loads(pf.read_text())
    assert r['servisy_vkl'] == {'cpu': True} and 'cpu_vo_progon' not in r and PG.proverit(r) == []


def test_flagi_ne_menyayutsya_cherez_set_i_pg(tmp_path):
    mir = T.Mir()
    b, pf = _porogi_i_puls(tmp_path, mir)
    do = pf.read_text()
    b.obrabotat(T.upd('/set boevoj_ostanovka 1'))
    assert 'Как менять порог' in T.otvety(mir)[-1] and 'boevoj_ostanovka' not in T.otvety(mir)[-1] and pf.read_text() == do
    for dannye in ('pg:boevoj_ostanovka', 'pg:cpu_vo_progon', 'fl:chto_to_drugoe', 'fl:'):
        b.obrabotat(T.cb(dannye, n=7))
    assert pf.read_text() == do


def test_predel_sutok_80_odno_soobshchenie_v_sutki_i_nichego_ne_ostanavlivaet(tmp_path, monkeypatch):
    """Владелец TG 870 (❓536): ❗ при ≥ 80 долл. за сегодня по нашему расчёту; раз в сутки; платное бот не трогает (в Azure — ни одного вызова)."""
    snimok(tmp_path, monkeypatch, SN.sobrat(None, SCHET, [], {'2026-12-23': 85.0, '2026-12-22': 4.0}, T.T0))
    mir = T.Mir()
    b, _ = T.bot(tmp_path, mir)
    st = {}
    b.predel_sutok(st)
    b.predel_sutok(st)
    o = [t for t in T.otvety(mir) if 'выше 80' in t]
    assert len(o) == 1 and '≈87' in o[0] and '<b>Расход Azure за сегодня' in o[0] and 'GPT' in o[0] and 'не останавливаю' in o[0]
    assert st['predel_sutok']['den'] == '2026-12-23'
    st['predel_sutok']['den'] = '2026-12-22'                                        # прошли сутки — снова
    b.predel_sutok(st)
    assert len([t for t in T.otvety(mir) if 'выше 80' in t]) == 2
    assert [m for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u] == []       # ни одного вызова Azure: только сообщение


def test_predel_sutok_nizhe_80_staryj_snimok_i_net_fajla_molchat(tmp_path, monkeypatch):
    from datetime import timedelta
    snimok(tmp_path, monkeypatch, SN.sobrat(None, SCHET, [], {'2026-12-23': 60.0}, T.T0))          # 60 + 3,2 < 80
    mir = T.Mir()
    b, _ = T.bot(tmp_path, mir)
    b.predel_sutok({})
    assert not [t for t in T.otvety(mir) if 'выше 80' in t]
    snimok(tmp_path, monkeypatch, SN.sobrat(None, SCHET, [], {'2026-12-23': 85.0}, T.T0 - timedelta(days=1)))   # снимок не за сегодня
    b.predel_sutok({})
    assert not [t for t in T.otvety(mir) if 'выше 80' in t]
    monkeypatch.setattr(B, 'SNIMOK_FAJL', str(tmp_path / 'net.json'))
    b.predel_sutok({})
    assert not [t for t in T.otvety(mir) if 'выше 80' in t]


def test_predel_sutok_vyzyvaetsya_iz_oprosa():
    import inspect
    assert 'self.predel_sutok(state)' in inspect.getsource(B.Bot.opros) and SE.PREDEL_SUTOK_VLADELCU == 80.0
