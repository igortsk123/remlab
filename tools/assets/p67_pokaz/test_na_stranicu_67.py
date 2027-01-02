"""Z4458: тесты na_stranicu_67.py — проверки «Стало» одного товара на странице z167-n60-vse67 (копия, не прод). Всё на синтетической странице в tmp_path.
Запуск: pytest tools/assets/p67_pokaz/test_na_stranicu_67.py  (на cpu1 — через na-azure)."""
import hashlib
import html as HTML
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import na_stranicu_67 as N  # noqa: E402

T = 'n42'


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def _karta(num, bylo, stalo, proba):
    pe = {'was': ['m/o-n%d.glb?v=1' % num, 'Было'], 'new': ['m/n%d.glb?v=1' % num, 'Стало'], 'proba': ['m/p-n%d.glb?v=1' % num, 'Проба']}
    return ('<section class="pair" id="p%d"><h2>товар</h2><div class="row"><figure class="ref"><img src="f/n%d.jpg"></figure><figure>'
            '<model-viewer data-pe="%s" data-src="m/n%d.glb?v=1" camera-controls></model-viewer></figure></div></section>'
            % (num, num, HTML.escape(json.dumps(pe, ensure_ascii=False), quote=True), num))


@pytest.fixture
def mir(tmp_path):
    """страница с двумя карточками (42 — с переключателем, 7 — соседняя), файлы, новая модель и протокол"""
    tek = tmp_path / 'tek'
    (tek / 'm').mkdir(parents=True)
    (tek / 'f').mkdir()
    bylo, stalo_tek, proba = b'B' * 1000, b'S' * 1000, b'P' * 1000
    for num in (42, 7):
        (tek / 'f' / ('n%d.jpg' % num)).write_bytes(b'jpg')
        (tek / 'm' / ('o-n%d.glb' % num)).write_bytes(bylo)
        (tek / 'm' / ('n%d.glb' % num)).write_bytes(stalo_tek)
        (tek / 'm' / ('p-n%d.glb' % num)).write_bytes(proba)
    (tek / 'index.html').write_text('<html><body><main>' + _karta(7, 0, 0, 0) + _karta(42, 0, 0, 0) + '</main></body></html>', encoding='utf-8')
    novaya = b'N' * 1020
    stalo = tmp_path / 'novaya.glb'
    stalo.write_bytes(novaya)
    stage = tmp_path / 'stage.json'
    stage.write_text(json.dumps({'stage': 'tkan', 'product_id': T, 'status': 'OK', 'input_sha256': _sha(stalo_tek), 'output_sha256': _sha(novaya)}), encoding='utf-8')
    return {'tek': str(tek), 'stalo': str(stalo), 'stage': str(stage), 'out': str(tmp_path / 'out'), 'tmp': tmp_path, 'novaya': novaya, 'stalo_tek': stalo_tek}


def _stage_izmenit(mir, **kw):
    d = json.load(open(mir['stage'], encoding='utf-8'))
    d.update(kw)
    open(mir['stage'], 'w', encoding='utf-8').write(json.dumps(d))


def _sobrat(mir, **kw):
    return N.sobrat(mir['tek'], kw.pop('tovar', T), mir['stalo'], mir['stage'], mir['out'], **kw)


def test_polnaya_sborka_stalo_vstalo_a_bylo_i_sosed_cely(mir):
    p = _sobrat(mir)
    assert p['status'] == 'OK' and p['problemy'] == []
    out = mir['out']
    assert open(os.path.join(out, p['stalo_fajl']), 'rb').read() == mir['novaya']
    html = open(os.path.join(out, 'index.html'), encoding='utf-8').read()
    k = N.naiti_kartochku(html, T)
    pe, _ = N.chitat_pe(k[2])
    assert N.bez_zaprosa(pe['new'][0]) == p['stalo_fajl'] and p['stalo_fajl'].startswith('m/n42-')
    assert pe['was'][0].startswith('m/o-n42.glb') and pe['proba'][0].startswith('m/p-n42.glb')
    assert 'data-src="%s"' % pe['new'][0] in k[2]
    # сосед не тронут, текущая страница не изменилась
    k7_новая = N.naiti_kartochku(html, 'n7')[2]
    k7_старая = N.naiti_kartochku(open(os.path.join(mir['tek'], 'index.html'), encoding='utf-8').read(), 'n7')[2]
    assert k7_новая == k7_старая
    assert open(os.path.join(mir['tek'], 'm', 'n42.glb'), 'rb').read() == mir['stalo_tek']
    assert os.path.isfile(os.path.join(out, 'm', 'o-n42.glb')) and os.path.isfile(os.path.join(out, 'f', 'n7.jpg'))


def test_rezhim_odna_kladet_tolko_nuzhnoe(mir):
    p = _sobrat(mir, rezhim='odna')
    assert p['status'] == 'OK'
    out = mir['out']
    assert not os.path.exists(os.path.join(out, 'm', 'o-n7.glb')) and not os.path.exists(os.path.join(out, 'f', 'n7.jpg'))
    assert os.path.isfile(os.path.join(out, 'm', 'o-n42.glb')) and os.path.isfile(os.path.join(out, 'm', 'p-n42.glb')) and os.path.isfile(os.path.join(out, 'f', 'n42.jpg'))
    assert 'id="p7"' not in open(os.path.join(out, 'index.html'), encoding='utf-8').read()


def test_sha_ne_sovpadaet_s_protokolom_otkaz_i_nichego_ne_pishet(mir):
    _stage_izmenit(mir, output_sha256='0' * 64)
    with pytest.raises(ValueError, match='sha256'):
        _sobrat(mir)
    assert not os.path.exists(mir['out'])


def test_tovar_v_protokole_drugoj(mir):
    _stage_izmenit(mir, product_id='n7')
    with pytest.raises(ValueError, match='product_id'):
        _sobrat(mir)


def test_status_ne_ok(mir):
    _stage_izmenit(mir, status='BRAK', prichina='форма')
    with pytest.raises(ValueError, match='статус BRAK'):
        _sobrat(mir)


def test_ves_bolshe_5_mb_otkaz(mir):
    bol = b'X' * (N.V.MAKS_BAYT + 1)
    open(mir['stalo'], 'wb').write(bol)
    _stage_izmenit(mir, output_sha256=_sha(bol))
    with pytest.raises(ValueError, match='5'):
        _sobrat(mir)


def test_ves_rovno_5_mb_prohodit(mir):
    r = b'X' * N.V.MAKS_BAYT
    open(mir['stalo'], 'wb').write(r)
    _stage_izmenit(mir, output_sha256=_sha(r))
    p = _sobrat(mir)
    assert p['status'] == 'OK' and any('вес +' in s for s in p['preduprezhdeniya'])


def test_rost_bolshe_5_procentov_tolko_pometka(mir):
    r = b'X' * 1100
    open(mir['stalo'], 'wb').write(r)
    _stage_izmenit(mir, output_sha256=_sha(r))
    p = _sobrat(mir)
    assert p['status'] == 'OK'
    assert p['svedeniya']['ves_pometka'] == 'вес +10,0 % к «Было»'
    assert 'вес +10,0 %' in open(os.path.join(mir['out'], 'index.html'), encoding='utf-8').read()


def test_rost_rovno_5_procentov_bez_pometki(mir):
    r = b'X' * 1050
    open(mir['stalo'], 'wb').write(r)
    _stage_izmenit(mir, output_sha256=_sha(r))
    assert 'ves_pometka' not in _sobrat(mir)['svedeniya']


def test_vhod_etapa_ne_ravnyj_pokazannomu_preduprezhdenie(mir):
    _stage_izmenit(mir, input_sha256='a' * 64)
    p = _sobrat(mir)
    assert p['status'] == 'OK' and any('вход этапа' in s for s in p['preduprezhdeniya'])


def test_net_kartochki_tovara(mir):
    with pytest.raises(ValueError, match='нет карточки'):
        _sobrat(mir, tovar='n99')


def test_net_pereklyuchatelya(mir):
    h = open(os.path.join(mir['tek'], 'index.html'), encoding='utf-8').read().replace('data-pe=', 'data-x=')
    open(os.path.join(mir['tek'], 'index.html'), 'w', encoding='utf-8').write(h)
    with pytest.raises(ValueError, match='переключателя'):
        _sobrat(mir)


def test_net_fajla_bylo(mir):
    os.remove(os.path.join(mir['tek'], 'm', 'o-n42.glb'))
    with pytest.raises(ValueError, match='версии was'):
        _sobrat(mir)


def test_put_versii_s_vykhodom_za_papku_otkaz(mir):
    h = open(os.path.join(mir['tek'], 'index.html'), encoding='utf-8').read().replace('m/o-n42.glb', '../o-n42.glb')
    open(os.path.join(mir['tek'], 'index.html'), 'w', encoding='utf-8').write(h)
    with pytest.raises(ValueError, match='небезопасный'):
        _sobrat(mir)


def test_out_ne_vnutri_tekushchej_i_ne_zanyat(mir):
    with pytest.raises(ValueError, match='совпадает|вложена'):
        N.sobrat(mir['tek'], T, mir['stalo'], mir['stage'], os.path.join(mir['tek'], 'novaya'))
    os.makedirs(mir['out'])
    open(os.path.join(mir['out'], 'x'), 'w').write('1')
    with pytest.raises(ValueError, match='не пуста'):
        _sobrat(mir)


def test_stage_bitoj_json_i_bez_fajla_stalo(mir):
    open(mir['stage'], 'w').write('{не json')
    with pytest.raises(ValueError, match='stage.json'):
        _sobrat(mir)
    os.remove(mir['stalo'])
    with pytest.raises(ValueError):
        _sobrat(mir)


def test_proverka_stranicy_lovit_podmenu_posle_sborki(mir):
    p = _sobrat(mir)
    with open(os.path.join(mir['out'], p['stalo_fajl']), 'wb') as f:
        f.write(b'podmena')
    assert any('sha256' in s for s in N.proverit_stranicu(mir['out'], T, p['svedeniya']))
    with open(os.path.join(mir['out'], 'm', 'o-n42.glb'), 'wb') as f:
        f.write(b'drugoe')
    assert any('«Было»' in s for s in N.proverit_stranicu(mir['out'], T, p['svedeniya']))


def test_main_kody_vozvrata(mir, capsys):
    a = ['--tekushchaya', mir['tek'], '--tovar', T, '--stalo', mir['stalo'], '--stage', mir['stage'], '--out', mir['out'], '--rezhim', 'odna']
    assert N.main(a) == 0
    assert 'статус OK' in capsys.readouterr().out
    assert N.main(a) == 2      # папка уже занята
    assert 'ОТКАЗ' in capsys.readouterr().out


def test_paket_json_i_pometka_na_stranice(mir):
    p = _sobrat(mir)
    pj = json.load(open(os.path.join(mir['out'], 'paket-stalo.json'), encoding='utf-8'))
    assert pj['status'] == 'OK' and pj['svedeniya']['stalo_sha256'] == _sha(mir['novaya'])
    assert 'не прод' in open(os.path.join(mir['out'], 'index.html'), encoding='utf-8').read()
    assert p['rezhim'] == 'polnaya'


# ───────────── Z4490: карточка после подмены берёт статусы и текст «изменено» из stage.json; одна строка Z4458; paket — про подменённый товар ─────────────
PRICHINA = 'цель цвета измерена, сдвиг нужен у групп: g1; сдвиг цвета применён у групп: g1 (ΔE00 к цели после сжатия 0.40), вес ОК'
STARYJ_PLAN = 'изменено: зеркальная дверь достроена, отражение комнаты не запекаем'


def _karta_polnaya(num):
    """карточка как на живой странице: план «изменено», блок автомата прежней модели, «для проверяющего» с файлами и весом"""
    k = _karta(num, 0, 0, 0)
    dop = ('<p class="plan">%s · На вашу оценку. Влияние на соседние детали ещё не проверено</p>'
           '<div class="avt avt-u"><p class="avt-h"><b>Автомат: не подтверждено — прежняя модель.</b></p><div class="avt-c"><span class="avt-b avt-keep">Цвет <i>KEEP</i></span></div>'
           '<details class="avt-d"><summary>что сказал каждый этап</summary><ul><li>Цвет KEEP старый</li></ul></details></div>'
           '<details class="prov"><summary>для проверяющего</summary><p><b>Файлы:</b> изначальная — bylo-67 · с изменениями — p21-podmena</p>'
           '<p><b>Вес 1979708 Б против 1971152 Б (+0,4 %%); дыра в двери достроена кодом</b></p></details>' % STARYJ_PLAN)
    return k.replace('</section>', dop + '</section>').replace('class="pair" id="p%d"' % num, 'class="pair" id="p%d" data-izm="0"' % num)


@pytest.fixture
def mir2(mir):
    """та же страница, но карточки как на живой: план, автомат, «для проверяющего», data-izm=0; stage — этап cvet с причиной"""
    with open(os.path.join(mir['tek'], 'index.html'), 'w', encoding='utf-8') as f:
        f.write('<html><body><main>' + _karta_polnaya(7) + _karta_polnaya(42) + '</main></body></html>')
    _stage_izmenit(mir, stage='cvet', prichina=PRICHINA)
    return mir


def _kartochka(out, tovar=T):
    return N.naiti_kartochku(open(os.path.join(out, 'index.html'), encoding='utf-8').read(), tovar)[2]


def test_izmeneno_i_statusy_iz_stage_json_a_ne_staroe(mir2):
    p = _sobrat(mir2)
    assert p['status'] == 'OK' and p['problemy'] == []
    k = _kartochka(mir2['out'])
    plan = N.PLAN_RE.search(k).group(1)
    assert plan.startswith('изменено: цвет — ') and HTML.escape(PRICHINA) in plan           # текст «изменено» — этап и причина из stage.json
    assert STARYJ_PLAN not in k and 'Цвет KEEP старый' not in k and 'KEEP' not in k         # прежнего текста и прежнего статуса нет
    assert 'На вашу оценку. Влияние на соседние детали ещё не проверено' in plan           # подпись владельцу осталась
    avt = N.AVT_RE.search(k).group(0)
    assert 'Цвет <i>OK</i>' in avt and 'avt-ok' in avt and HTML.escape(PRICHINA) in avt     # статус этапа — из stage.json
    assert 'не подтверждено' in avt and 'годен' not in avt                                  # один этап — не «годен»
    assert len(N.AVT_RE.findall(k)) == 1


def test_tekst_i_status_menyayutsya_s_etapom(mir2):
    _stage_izmenit(mir2, stage='tkan', prichina='ткань: фактура проверена')
    k = (_sobrat(mir2), _kartochka(mir2['out']))[1]
    assert N.PLAN_RE.search(k).group(1).startswith('изменено: ткань — ткань: фактура проверена')
    assert 'Ткань <i>OK</i>' in k and 'Цвет <i>' not in k


def test_flag_izmeneno_i_ves_i_fajly_v_dlya_proveryayushchego(mir2):
    p = _sobrat(mir2)
    k = _kartochka(mir2['out'])
    assert 'data-izm="1"' in N.re.search(r'<section\b[^>]*>', k).group(0)                    # фильтр «Только изменённые» и счётчик берут этот флаг
    k7 = _kartochka(mir2['out'], 'n7')
    assert 'data-izm="0"' in N.re.search(r'<section\b[^>]*>', k7).group(0) and k7 == N.naiti_kartochku(open(os.path.join(mir2['tek'], 'index.html'), encoding='utf-8').read(), 'n7')[2]
    assert 'дыра в двери' not in k and 'p21-podmena' not in k
    assert 'Вес «Стало» %d Б против «Было» 1000 Б' % len(mir2['novaya']) in k and p['stalo_fajl'] in k


def test_stroka_z4458_odna_dazhe_pri_povtornoj_podmene(mir2):
    _sobrat(mir2)
    assert len(N.Z4458_RE.findall(_kartochka(mir2['out']))) == 1
    vtoraya = str(mir2['tmp'] / 'out2')
    novaya2 = b'M' * 1010
    open(mir2['stalo'], 'wb').write(novaya2)
    _stage_izmenit(mir2, input_sha256=_sha(mir2['novaya']), output_sha256=_sha(novaya2))
    p2 = N.sobrat(mir2['out'], T, mir2['stalo'], mir2['stage'], vtoraya)                       # подмена поверх уже подменённой страницы
    k = _kartochka(vtoraya)
    assert p2['status'] == 'OK' and len(N.Z4458_RE.findall(k)) == 1 and _sha(novaya2)[:12] in k and _sha(mir2['novaya'])[:12] not in k


def test_paket_stalo_pro_podmenyonnyj_tovar_i_cepochka_ne_pishet_v_chuzhoj(mir2):
    _sobrat(mir2)
    pj1 = os.path.join(mir2['out'], 'paket-stalo.json')
    pervyj = open(pj1, 'rb').read()
    assert json.loads(pervyj)['tovar'] == T
    vtoraya = str(mir2['tmp'] / 'out2')
    novaya7 = b'Q' * 1005
    open(mir2['stalo'], 'wb').write(novaya7)
    _stage_izmenit(mir2, product_id='n7', input_sha256=_sha(mir2['stalo_tek']), output_sha256=_sha(novaya7))
    N.sobrat(mir2['out'], 'n7', mir2['stalo'], mir2['stage'], vtoraya)
    pj2 = json.load(open(os.path.join(vtoraya, 'paket-stalo.json'), encoding='utf-8'))
    assert pj2['tovar'] == 'n7' and pj2['stalo_fajl'].startswith('m/n7-')                      # paket описывает подменённый товар, а не прежний
    assert open(pj1, 'rb').read() == pervyj and not os.path.samefile(pj1, os.path.join(vtoraya, 'paket-stalo.json'))      # прежняя страница не изменилась


def test_proverka_stranicy_lovit_dubl_staryj_tekst_avtomat_i_flag(mir2):
    p = _sobrat(mir2)
    sv = p['svedeniya']
    put = os.path.join(mir2['out'], 'index.html')
    chistaya = open(put, encoding='utf-8').read()
    assert N.proverit_stranicu(mir2['out'], T, sv) == []

    def _isporchennaya(a, b):
        assert a in chistaya, a
        with open(put, 'w', encoding='utf-8') as f:
            f.write(chistaya.replace(a, b))
        return N.proverit_stranicu(mir2['out'], T, sv)
    z = N.Z4458_RE.search(chistaya).group(0)
    assert any('не одна' in s for s in _isporchennaya(z, z + z))                                        # дубль строки Z4458
    assert any('изменено' in s for s in _isporchennaya(HTML.escape(PRICHINA), STARYJ_PLAN))             # текст «изменено» не из stage.json
    assert any('автомата' in s for s in _isporchennaya('avt-ok', 'avt-keep'))                           # статус автомата не из stage.json
    assert any('data-izm' in s for s in _isporchennaya('id="p42" data-izm="1"', 'id="p42" data-izm="0"'))


# ───────────── Z4490: живая страница старого формата (data-nw / data-prev) ─────────────
def _karta_zhivaya(num, izm='1'):
    return ('<section class="pair" id="p%d" data-tags="zerkalo" data-pere="0" data-izm="%s"><h2>товар %d</h2><div class="row"><figure class="ref"><img src="f/n%d.jpg"></figure><figure>'
            '<model-viewer data-nw="m/n%d.glb?v=100" data-prev="m/prev-n%d.glb?v=50" data-src="m/n%d.glb?v=100" camera-controls></model-viewer>'
            '<figcaption>Модель · <a href="#" class="prevlnk" onclick="return pp(this)">показать прежнюю версию</a></figcaption></figure></div>'
            '<p class="plan">изменено: зеркальная дверь достроена · На вашу оценку. Влияние на соседние детали ещё не проверено</p>'
            '<details class="prov"><summary>для проверяющего</summary><p><b>Класс (a7):</b> КОРПУСНАЯ</p>'
            '<p><b>Файлы:</b> изначальная — bylo-67 · с изменениями — p21-podmena</p><p><b>Вес 1000 Б против 900 Б (+11 %%); дыра в двери достроена</b></p></details></section>'
            % (num, izm, num, num, num, num, num))


@pytest.fixture
def zh(tmp_path):
    tek = tmp_path / 'tek'
    (tek / 'm').mkdir(parents=True)
    tek_stalo, prezh = b'S' * 1000, b'R' * 900
    for num in (42, 7):
        (tek / 'm' / ('n%d.glb' % num)).write_bytes(tek_stalo)
        (tek / 'm' / ('prev-n%d.glb' % num)).write_bytes(prezh)
    sap = '<html><head><script>function pp(a){return false}</script></head><body><header>счётчик</header><main>%s%s</main><footer>конец</footer></body></html>'
    (tek / 'index.html').write_text(sap % (_karta_zhivaya(7, '0'), _karta_zhivaya(42, '0')), encoding='utf-8')
    novaya = b'N' * 1020
    stalo = tmp_path / 'novaya.glb'
    stalo.write_bytes(novaya)
    stage = tmp_path / 'stage.json'
    stage.write_text(json.dumps({'stage': 'cvet', 'product_id': T, 'status': 'OK', 'input_sha256': _sha(tek_stalo), 'output_sha256': _sha(novaya), 'prichina': PRICHINA}), encoding='utf-8')
    return {'tek': str(tek), 'stalo': str(stalo), 'stage': str(stage), 'out': str(tmp_path / 'out'), 'tmp': tmp_path, 'novaya': novaya, 'tek_stalo': tek_stalo, 'prezh': prezh}


def _sobrat_zh(zh, **kw):
    return N.sobrat_zhivuyu(zh['tek'], kw.pop('tovar', T), zh['stalo'], zh['stage'], zh['out'], kw.pop('versiya', 777))


def test_zhivaya_novaya_na_meste_a_byvshaya_v_prezhnyuyu_sosed_i_strana_celi(zh):
    p = _sobrat_zh(zh)
    assert p['status'] == 'OK' and p['problemy'] == [] and p['fajly'] == ['index.html', 'm/n42.glb', 'm/prev-n42.glb']
    out = zh['out']
    assert open(os.path.join(out, 'm', 'n42.glb'), 'rb').read() == zh['novaya']
    assert open(os.path.join(out, 'm', 'prev-n42.glb'), 'rb').read() == zh['tek_stalo']          # «прежняя версия» = то, что было на странице, не старее
    assert sorted(os.listdir(os.path.join(out, 'm'))) == ['n42.glb', 'prev-n42.glb']             # сосед и прочее не копируются
    h_tek = open(os.path.join(zh['tek'], 'index.html'), encoding='utf-8').read()
    h_new = open(os.path.join(out, 'index.html'), encoding='utf-8').read()
    a, b = N.naiti_kartochku(h_tek, T), N.naiti_kartochku(h_new, T)
    assert h_tek[:a[0]] == h_new[:b[0]] and h_tek[a[1]:] == h_new[b[1]:] and a[2] != b[2]        # вне карточки страница побайтно та же
    k = b[2]
    assert 'data-nw="m/n42.glb?v=777"' in k and 'data-src="m/n42.glb?v=777"' in k and 'data-prev="m/prev-n42.glb?v=777"' in k
    assert open(os.path.join(zh['tek'], 'm', 'n42.glb'), 'rb').read() == zh['tek_stalo']          # текущая страница не изменилась


def test_zhivaya_tekst_flag_i_provera_iz_stage_json_a_ne_staroe(zh):
    p = _sobrat_zh(zh)
    k = N.naiti_kartochku(open(os.path.join(zh['out'], 'index.html'), encoding='utf-8').read(), T)[2]
    assert 'изменено: цвет подогнан под фото · На вашу оценку. Влияние на соседние детали ещё не проверено' in k
    assert 'data-izm="1"' in k and 'зеркальная дверь' not in k and 'дыра в двери' not in k and 'p21-podmena' not in k
    assert 'Вес %d Б против 1000 Б (+2,00 %%)' % len(zh['novaya']) in k and HTML.escape(PRICHINA) in k and p['svedeniya']['stalo_sha256'][:12] in k
    assert 'data-izm="0"' in N.naiti_kartochku(open(os.path.join(zh['out'], 'index.html'), encoding='utf-8').read(), 'n7')[2]      # сосед: флаг не тронут


def test_zhivaya_otkazy_i_nichego_ne_pishet(zh):
    d = json.load(open(zh['stage'], encoding='utf-8'))
    for izm, ozhid in (({'status': 'BRAK'}, 'статус BRAK'), ({'product_id': 'n7'}, 'product_id'), ({'output_sha256': '0' * 64}, 'sha256')):
        open(zh['stage'], 'w', encoding='utf-8').write(json.dumps(dict(d, **izm)))
        with pytest.raises(ValueError, match=ozhid):
            _sobrat_zh(zh)
        assert not os.path.exists(zh['out'])
    open(zh['stage'], 'w', encoding='utf-8').write(json.dumps(d))
    with pytest.raises(ValueError, match='нет карточки'):
        _sobrat_zh(zh, tovar='n99')
    bol = b'X' * (N.V.MAKS_BAYT + 1)
    open(zh['stalo'], 'wb').write(bol)
    open(zh['stage'], 'w', encoding='utf-8').write(json.dumps(dict(d, output_sha256=_sha(bol))))
    with pytest.raises(ValueError, match='5'):
        _sobrat_zh(zh)
    assert not os.path.exists(zh['out'])


def test_zhivaya_ne_zhivoj_format_i_net_prezhnej_versii(zh):
    h = open(os.path.join(zh['tek'], 'index.html'), encoding='utf-8').read()
    open(os.path.join(zh['tek'], 'index.html'), 'w', encoding='utf-8').write(h.replace('onclick="return pp(this)"', ''))
    with pytest.raises(ValueError, match='не живой формат'):
        _sobrat_zh(zh)
    open(os.path.join(zh['tek'], 'index.html'), 'w', encoding='utf-8').write(h)
    os.unlink(os.path.join(zh['tek'], 'm', 'prev-n42.glb'))
    with pytest.raises(ValueError, match='файла нет на странице'):
        _sobrat_zh(zh)


def test_zhivaya_nebezopasnyj_put_otkaz(zh):
    h = open(os.path.join(zh['tek'], 'index.html'), encoding='utf-8').read()
    open(os.path.join(zh['tek'], 'index.html'), 'w', encoding='utf-8').write(h.replace('data-prev="m/prev-n42.glb?v=50"', 'data-prev="../prev-n42.glb?v=50"', 1))
    with pytest.raises(ValueError, match='небезопасный путь'):
        _sobrat_zh(zh)


def test_zhivaya_rost_vesa_bolshe_5_procentov_tolko_pometka(zh):
    bol = b'B' * 1100                                                     # +10 % к модели на странице (1000 Б)
    open(zh['stalo'], 'wb').write(bol)
    d = json.load(open(zh['stage'], encoding='utf-8'))
    open(zh['stage'], 'w', encoding='utf-8').write(json.dumps(dict(d, output_sha256=_sha(bol))))
    p = _sobrat_zh(zh)
    assert p['status'] == 'OK' and any('вес +10,00 %' in s for s in p['preduprezhdeniya'])
    assert 'ves_pometka' in p['svedeniya']


def test_zhivaya_net_strok_dlya_proveryayushchego_otkaz(zh):
    h = open(os.path.join(zh['tek'], 'index.html'), encoding='utf-8').read()
    open(os.path.join(zh['tek'], 'index.html'), 'w', encoding='utf-8').write(h.replace('<p><b>Вес 1000 Б против 900 Б (+11 %); дыра в двери достроена</b></p>', '', 2))
    with pytest.raises(ValueError, match='«Файлы» и «Вес»'):
        _sobrat_zh(zh)
    assert not os.path.exists(zh['out'])


def test_zhivaya_proverka_lovit_isporchennoe(zh):
    p = _sobrat_zh(zh)
    sv = p['svedeniya']
    put = os.path.join(zh['out'], 'index.html')
    chistaya = open(put, encoding='utf-8').read()
    assert N.proverit_zhivuyu(zh['tek'], zh['out'], T, sv) == []

    def _s(a, b):
        assert a in chistaya, a
        open(put, 'w', encoding='utf-8').write(chistaya.replace(a, b, 1))
        return N.proverit_zhivuyu(zh['tek'], zh['out'], T, sv)
    assert any('вне карточки' in s for s in _s('<footer>конец</footer>', '<footer>другое</footer>'))
    assert any('data-izm' in s for s in _s('id="p42" data-tags="zerkalo" data-pere="0" data-izm="1"', 'id="p42" data-tags="zerkalo" data-pere="0" data-izm="0"'))
    assert any('из stage.json' in s for s in _s('цвет подогнан под фото', 'зеркальная дверь достроена'))
    assert any('без версии' in s for s in _s('data-src="m/n42.glb?v=777"', 'data-src="m/n7.glb?v=777"'))
    assert any('sha256 и веса' in s for s in _s(sv['stalo_sha256'][:12], 'aaaaaaaaaaaa'))
    open(put, 'w', encoding='utf-8').write(chistaya)
    open(os.path.join(zh['out'], 'm', 'prev-n42.glb'), 'wb').write(b'drugoe')
    assert any('прежняя версия' in s and 'sha256' in s for s in N.proverit_zhivuyu(zh['tek'], zh['out'], T, sv))
    open(os.path.join(zh['out'], 'm', 'n42.glb'), 'wb').write(b'podmena')
    assert any('новая модель' in s for s in N.proverit_zhivuyu(zh['tek'], zh['out'], T, sv))


def test_zhivaya_main_i_preduprezhdenie_vhod_ne_ravnyj(zh, capsys):
    d = json.load(open(zh['stage'], encoding='utf-8'))
    open(zh['stage'], 'w', encoding='utf-8').write(json.dumps(dict(d, input_sha256='1' * 64)))
    a = ['--tekushchaya', zh['tek'], '--tovar', T, '--stalo', zh['stalo'], '--stage', zh['stage'], '--out', zh['out'], '--rezhim', 'zhivaya', '--versiya', '5']
    assert N.main(a) == 0
    vyvod = capsys.readouterr().out
    assert 'статус OK' in vyvod and 'm/n42.glb' in vyvod and 'цепочка идёт не от показанной' in vyvod
    assert N.main(a) == 2 and 'ОТКАЗ' in capsys.readouterr().out                    # папка занята


def test_porogi_iz_edinogo_istochnika():
    assert N.V.MAKS_BAYT == 5 * 1024 * 1024 and N.V.MAKS_PRIROST_PROC == 5
    assert 'n4' not in open(os.path.join(os.path.dirname(N.__file__), 'na_stranicu_67.py'), encoding='utf-8').read().split('"""')[2]
