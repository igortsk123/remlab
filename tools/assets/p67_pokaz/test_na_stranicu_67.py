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


# ───────────── Z4508: отметки «исправлено конвейером» / «принято вами», счётчики и фильтры ─────────────
STARYJ_SKRIPT = (
    '<script>const TEGI = {"all": "Все", "izm": "Только изменённые", "pere": "Переделываем", "brak": "Брак был", "korpus": "Корпус"};</script>\n'
    '<style>\n  .bd { display: inline-block; }\n</style>\n'
    '<script>\n  const ch = document.getElementById("chips");\n'
    '    const nIzm = secs.filter(x => x.dataset.izm === "1").length;      // владелец TG 1452\n'
    "    ch.innerHTML =\n"
    """      '<div class="crow izc"><b>Изменено ' + nIzm + ' из ' + nVse + '</b></div>' +\n"""
    """      '<div class="crow">' + btn("all", "mode", secs.length) + btn("izm", "mode", nIzm) + (nPere ? btn("pere", "mode", nPere) : '') + '</div>';\n"""
    '    const modeOk = x => st.mode === "all" || (st.mode === "izm" && x.dataset.izm === "1") || (st.mode === "pere" && x.dataset.pere === "1");\n</script>\n')


def _stranica_otm(tek, kartochki, skript=STARYJ_SKRIPT):
    sap = '<html><head>%s</head><body><header>шапка</header><main><div class="sum">67 моделей: 42 с изменениями, остальные без изменений</div>%s</main><footer>конец</footer></body></html>'
    tek.mkdir(parents=True, exist_ok=True)
    (tek / 'index.html').write_text(sap % (skript, ''.join(kartochki)), encoding='utf-8')


def _model(tek, num, baity, prefiks=''):
    (tek / 'm').mkdir(parents=True, exist_ok=True)
    (tek / 'm' / ('%sn%d.glb' % (prefiks, num))).write_bytes(baity)
    return _sha(baity)


def _stage_otm(papka, tovar, sha, status='OK', etap='cvet', imya=None):
    d = papka / (imya or tovar)
    d.mkdir(parents=True, exist_ok=True)
    (d / 'stage.json').write_text(json.dumps({'stage': etap, 'product_id': tovar, 'status': status, 'output_sha256': sha}), encoding='utf-8')


@pytest.fixture
def otm(tmp_path):
    """страница старого формата на 6 карточек: n1 — исправлено конвейером (stage OK, sha = модель на карточке), n2 — stage OK, но на карточке уже другая модель, n3 — старая подмена (data-izm=1),
    n4 — принято по реестру (sha совпал), n5 — в реестре принята другая модель, n6 — stage KEEP. Скрипт страницы старый (nIzm)."""
    tek, st = tmp_path / 'tek', tmp_path / 'stages'
    sha = {n: _model(tek, n, (b'M%d' % n) * 100) for n in range(1, 7)}
    _stage_otm(st, 'n1', sha[1], etap='cvet')
    _stage_otm(st, 'n2', _sha(b'staraya-modeli'), etap='tkan')
    _stage_otm(st, 'n6', sha[6], status='KEEP')
    reestr = tmp_path / 'prinyato.json'
    reestr.write_text(json.dumps({'n4': {'sha256': sha[4], 'kto': 'владелец', 'kogda': '02.01', 'istochnik': 'TG 1'}, 'n5': {'sha256': _sha(b'drugaya'), 'kto': 'владелец'}}), encoding='utf-8')
    _stranica_otm(tek, [_karta_zhivaya(n, '1' if n in (1, 3) else '0') for n in range(1, 7)])
    return dict(tek=str(tek), st=str(st), reestr=str(reestr), out=str(tmp_path / 'out'), sha=sha, tmp=tmp_path)


def _otm(o, **kw):
    return N.otmetit_stranicu(o['tek'], kw.get('st', o['st']), kw.get('reestr', o['reestr']), kw.get('out', o['out']))


def _flagi(html, num):
    tag = N.re.search(r'<section class="pair"[^>]*\bid="p%d"[^>]*>' % num, html).group(0)
    return tuple(N.re.search(r'data-%s="(\d)"' % k, tag).group(1) for k in ('konv', 'prin'))


def test_otmetki_konvejer_i_prinyato_po_sha_modeli_na_kartochke(otm):
    p = _otm(otm)
    assert p['status'] == 'OK' and p['problemy'] == [] and p['vsego'] == 6
    assert (p['ispravleno_konvejerom'], p['prinyato_vami'], p['starye_podmeny']) == (1, 1, 1)      # n1; n4; n3 (data-izm=1 без конвейера); n1 в «старые» не входит
    h = open(os.path.join(otm['out'], 'index.html'), encoding='utf-8').read()
    assert [_flagi(h, n) for n in range(1, 7)] == [('1', '0'), ('0', '0'), ('0', '0'), ('0', '1'), ('0', '0'), ('0', '0')]
    assert h.count('class="bd bd-konv"') == 1 and h.count('class="bd bd-prin"') == 1
    assert 'исправлено конвейером</span>' in N.naiti_kartochku(h, 'n1')[2] and 'принято вами</span>' in N.naiti_kartochku(h, 'n4')[2]
    assert 'title="этап: cvet"' in h and 'владелец · 02.01 · TG 1' in h
    assert '6 моделей: исправлено конвейером 1, принято вами 1, остальные — прежние (старых подмен до конвейера: 1)' in h
    assert p['kartochki']['n1']['etapy'] == ['cvet'] and p['kartochki']['n2']['konv'] is False          # stage OK, а на карточке уже другая модель — не «исправлено»
    assert any(s.startswith('n5:') and 'другая модель' in s for s in p['prinyato_drugoe'])              # принята была другая модель — отметка не ставится, но причина видна


def test_otmetki_stage_ne_ok_i_chuzhoj_tovar_ne_schitayutsya(otm):
    _stage_otm(otm['tmp'] / 'st2', 'n3', otm['sha'][3], status='UNKNOWN')
    _stage_otm(otm['tmp'] / 'st2', 'n4', otm['sha'][3], status='OK', imya='chuzhoj')         # sha есть у n3, но product_id n4 — на n3 не переносится
    p = _otm(otm, st=str(otm['tmp'] / 'st2'), reestr=None)
    assert p['ispravleno_konvejerom'] == 0 and p['prinyato_vami'] == 0 and p['starye_podmeny'] == 2


def test_otmetki_net_fajla_modeli_otmetka_ne_stavitsya_i_prichina_v_pakete(otm):
    os.unlink(os.path.join(otm['tek'], 'm', 'n1.glb'))
    p = _otm(otm)
    assert p['kartochki']['n1']['konv'] is False and p['ispravleno_konvejerom'] == 0
    assert any(s.startswith('n1:') and 'файла модели нет' in s for s in p['net_fajla_modeli'])


def test_otmetki_poslednij_etap_tsepochki_a_rannij_ne_schitaetsya(otm):
    _stage_otm(otm['tmp'] / 'st3', 'n2', _sha(b'M2' * 100), etap='pyatna', imya='a')            # выход этого этапа = модель на карточке
    _stage_otm(otm['tmp'] / 'st3', 'n2', _sha(b'staraya'), etap='cvet', imya='b')
    p = _otm(otm, st=str(otm['tmp'] / 'st3'))
    assert p['kartochki']['n2']['konv'] and p['kartochki']['n2']['etapy'] == ['pyatna']


def test_otmetki_povtor_daet_tu_zhe_stranicu_i_znachki_ne_dublyatsya(otm, tmp_path):
    import shutil
    _otm(otm)
    tek2 = tmp_path / 'tek2'
    shutil.copytree(os.path.join(otm['tek'], 'm'), str(tek2 / 'm'))
    shutil.copyfile(os.path.join(otm['out'], 'index.html'), str(tek2 / 'index.html'))                    # вход — уже размеченная страница
    p2 = N.otmetit_stranicu(str(tek2), otm['st'], otm['reestr'], str(tmp_path / 'out2'))
    assert p2['status'] == 'OK'
    assert open(str(tmp_path / 'out2' / 'index.html'), encoding='utf-8').read() == open(os.path.join(otm['out'], 'index.html'), encoding='utf-8').read()


def test_otmetki_skript_stranicy_pereraspisan_a_staryj_schetchik_ushel(otm):
    _otm(otm)
    h = open(os.path.join(otm['out'], 'index.html'), encoding='utf-8').read()
    assert 'nIzm' not in h and '"izm": "Только изменённые"' not in h and 'btn("izm"' not in h
    assert 'Исправлено конвейером \' + nKonv + \' из \' + nVse' in h and 'Принято вами \' + nPrin' in h
    assert 'btn("konv", "mode", nKonv)' in h and 'btn("prin", "mode", nPrin)' in h and 'btn("star", "mode", nStar)' in h
    assert 'st.mode === "konv" && x.dataset.konv === "1"' in h and 'st.mode === "prin" && x.dataset.prin === "1"' in h
    assert 'x.dataset.izm === "1" && x.dataset.konv !== "1"' in h                                     # «старые подмены» — те, что не конвейер
    assert h.count('.bd.bd-konv') == 1


def test_otmetki_nelzya_esli_stranitsa_ustroena_inache(otm, tmp_path):
    bez = STARYJ_SKRIPT.replace('btn("izm", "mode", nIzm)', 'btn("izm2", "mode", nIzm)')
    _stranica_otm(tmp_path / 'tek-b', [_karta_zhivaya(1, '0')], bez)
    (tmp_path / 'tek-b' / 'm').mkdir()
    (tmp_path / 'tek-b' / 'm' / 'n1.glb').write_bytes(b'x')
    with pytest.raises(ValueError, match='0 вхождений'):
        N.otmetit_stranicu(str(tmp_path / 'tek-b'), otm['st'], None, str(tmp_path / 'out-b'))
    assert not os.path.exists(str(tmp_path / 'out-b'))                                              # отказ до записи
    dvazhdy = STARYJ_SKRIPT + STARYJ_SKRIPT.split('<style>')[0]
    _stranica_otm(tmp_path / 'tek-c', [_karta_zhivaya(1, '0')], dvazhdy)
    with pytest.raises(ValueError, match='2 вхождений'):
        N.otmetit_stranicu(str(tmp_path / 'tek-c'), otm['st'], None, str(tmp_path / 'out-c'))


def test_otmetki_otkazy_papka_zanyata_vnutri_stranicy_plohoj_reestr_net_kartochek(otm, tmp_path):
    with pytest.raises(ValueError, match='совпадает'):
        N.otmetit_stranicu(otm['tek'], otm['st'], None, os.path.join(otm['tek'], 'vnutri'))
    os.makedirs(otm['out'])
    open(os.path.join(otm['out'], 'x'), 'w').write('1')
    with pytest.raises(ValueError, match='не пуста'):
        _otm(otm)
    plohoj = tmp_path / 'plohoj.json'
    plohoj.write_text('{"n4": {"kto": "я"}}', encoding='utf-8')
    with pytest.raises(ValueError, match='реестр принятых'):
        _otm(otm, reestr=str(plohoj), out=str(tmp_path / 'o2'))
    (tmp_path / 'pusto').mkdir()
    (tmp_path / 'pusto' / 'index.html').write_text('<html></html>', encoding='utf-8')
    with pytest.raises(ValueError, match='нет карточек'):
        N.otmetit_stranicu(str(tmp_path / 'pusto'), otm['st'], None, str(tmp_path / 'o3'))


def test_otmetki_proverka_stranicy_lovit_porchu(otm):
    p = _otm(otm)
    put = os.path.join(otm['out'], 'index.html')
    chistaya = open(put, encoding='utf-8').read()
    assert N.proverit_otmetki(otm['tek'], otm['out'], p) == []

    def _s(a, b):
        assert a in chistaya, a
        open(put, 'w', encoding='utf-8').write(chistaya.replace(a, b, 1))
        return N.proverit_otmetki(otm['tek'], otm['out'], p)
    assert any('data-konv' in s for s in _s('id="p1" data-tags="zerkalo" data-pere="0" data-izm="1" data-konv="1"', 'id="p1" data-tags="zerkalo" data-pere="0" data-izm="1" data-konv="0"'))
    assert any('значок' in s for s in _s('<span class="bd bd-prin"', '<span class="bd bd-xxx"'))
    assert any('изменилась не только отметками' in s for s in _s('<h2>товар 2</h2>', '<h2>товар 2 (правка)</h2>'))
    assert any('вне карточек' in s for s in _s('<footer>конец</footer>', '<footer>другое</footer>'))
    assert any('nIzm' in s for s in _s('const nKonv', 'const nIzm = 0; const nKonv'))
    assert any('строка' in s and 'счётчикам' in s for s in _s('принято вами 1, остальные', 'принято вами 2, остальные'))
    open(put, 'w', encoding='utf-8').write(chistaya)
    assert N.proverit_otmetki(otm['tek'], otm['out'], p) == []


def test_otmetki_format_bylo_stalo_proba_beryot_model_new(tmp_path):
    tek, st = tmp_path / 'tek', tmp_path / 'st'
    (tek / 'm').mkdir(parents=True)
    sha = {}
    for pref in ('o-', 'p-', ''):
        sha[pref] = _model(tek, 42, (b'X' + pref.encode()) * 50, pref)
    _stage_otm(st, T, sha[''], etap='tkan')
    _stranica_otm(tek, [_karta(42, 0, 0, 0)])
    p = N.otmetit_stranicu(str(tek), str(st), None, str(tmp_path / 'out'))
    assert p['kartochki'][T]['konv'] and p['kartochki'][T]['model'] == 'm/n42.glb' and p['status'] == 'OK'


def test_otmetki_title_znachka_ekraniruetsya(otm):
    open(otm['reestr'], 'w', encoding='utf-8').write(json.dumps({'n4': {'sha256': otm['sha'][4], 'kto': 'в "кавычках" <b>', 'istochnik': 'x'}}))
    _otm(otm)
    h = open(os.path.join(otm['out'], 'index.html'), encoding='utf-8').read()
    assert '&quot;кавычках&quot; &lt;b&gt;' in h and '<b>' not in N.re.search(r'class="bd bd-prin"[^>]*>', h).group(0)


def test_otmetki_main_kod_vozvrata_i_vyvod(otm, capsys):
    a = ['--rezhim', 'otmetki', '--tekushchaya', otm['tek'], '--stage-papka', otm['st'], '--prinyato', otm['reestr'], '--out', otm['out']]
    assert N.main(a) == 0
    v = capsys.readouterr().out
    assert 'страница 6 · исправлено конвейером 1 · принято вами 1 · старых подмен 1 · статус OK' in v and 'принято другое' in v
    assert N.main(a) == 2 and 'ОТКАЗ' in capsys.readouterr().out                                    # папка занята
    with pytest.raises(SystemExit):
        N.main(['--rezhim', 'otmetki', '--tekushchaya', otm['tek'], '--out', otm['out'] + '2'])    # нет --stage-papka
    with pytest.raises(SystemExit):
        N.main(['--tekushchaya', otm['tek'], '--out', otm['out'] + '3'])                            # прежние режимы по-прежнему требуют товар, модель и протокол


def test_otmetki_title_etapa_ekraniruetsya_i_schetchiki_paketa_sverayutsya_s_stranitsej(otm):
    _stage_otm(otm['tmp'] / 'st4', 'n1', otm['sha'][1], etap='tk"an<i>')
    p = _otm(otm, st=str(otm['tmp'] / 'st4'))
    h = open(os.path.join(otm['out'], 'index.html'), encoding='utf-8').read()
    assert 'title="этап: tk&quot;an&lt;i&gt;"' in h and '<i>' not in N.re.search(r'class="bd bd-konv"[^>]*>', h).group(0)
    assert N.proverit_otmetki(otm['tek'], otm['out'], p) == []
    assert any('data-prin=1' in s and 'счётчику' in s for s in N.proverit_otmetki(otm['tek'], otm['out'], dict(p, prinyato_vami=p['prinyato_vami'] + 1)))
    assert any('data-konv=1' in s and 'счётчику' in s for s in N.proverit_otmetki(otm['tek'], otm['out'], dict(p, ispravleno_konvejerom=p['ispravleno_konvejerom'] + 1)))


# ───────────── Z4553: добивка тестов режима otmetki (приёмка c8 Z4508: выжили 7 поломок m05, m13, m15, m18, m21, m26, m27) ─────────────
def _stage_syroj(papka, imya, soderzhimoe):
    d = papka / imya
    d.mkdir(parents=True, exist_ok=True)
    (d / 'stage.json').write_bytes(soderzhimoe if isinstance(soderzhimoe, bytes) else soderzhimoe.encode('utf-8'))


def _schitat(out):
    return open(os.path.join(out, 'index.html'), encoding='utf-8').read(), json.load(open(os.path.join(out, 'paket-otmetok.json'), encoding='utf-8'))


def test_otmetki_m05_prinyato_bez_fajla_modeli_ne_stanovitsya_prinyatym(otm):
    """реестр знает sha принятой модели, но файла модели на странице нет: сравнить не с чем — «принято вами» не ставится ни флагом, ни значком, ни счётчиком, причина видна"""
    os.unlink(os.path.join(otm['tek'], 'm', 'n4.glb'))
    p = _otm(otm)
    assert p['kartochki']['n4']['prin'] is False and p['kartochki']['n4']['sha256'] is None and p['prinyato_vami'] == 0
    h, paket = _schitat(otm['out'])
    assert _flagi(h, 4) == ('0', '0') and 'bd-prin' not in N.naiti_kartochku(h, 'n4')[2] and h.count('class="bd bd-prin"') == 0
    assert 'принято вами 0,' in h and paket['prinyato_vami'] == 0
    assert any(s.startswith('n4:') and 'файла модели нет' in s for s in p['net_fajla_modeli'])
    assert any(s.startswith('n4:') and 'другая модель' in s for s in p['prinyato_drugoe'])          # в реестре она есть, но на карточке «нет файла» — это видно, а не молча пропадает
    assert p['status'] == 'OK'                                                                        # нет файла у одной карточки — пометка, не отказ всей страницы


def _stranica_1_2_3(tmp_path):
    """8 карточек с разными числами: исправлено конвейером 1 (n1), принято вами 2 (n2, n3), старых подмен 3 (n4, n5, n6; у n1 тоже data-izm=1, но он — конвейер и в «старые» не входит), остальные n7, n8"""
    tek, st = tmp_path / 'tek', tmp_path / 'stages'
    sha = {n: _model(tek, n, (b'Q%d' % n) * 60) for n in range(1, 9)}
    _stage_otm(st, 'n1', sha[1])
    reestr = tmp_path / 'prinyato.json'
    reestr.write_text(json.dumps({'n2': {'sha256': sha[2], 'kto': 'в'}, 'n3': {'sha256': sha[3], 'kto': 'в'}}), encoding='utf-8')
    _stranica_otm(tek, [_karta_zhivaya(n, '1' if n in (1, 4, 5, 6) else '0') for n in range(1, 9)])
    return dict(tek=str(tek), st=str(st), reestr=str(reestr), out=str(tmp_path / 'out'), sha=sha, tmp=tmp_path)


def test_otmetki_m13_m15_schetchiki_prinyato_i_starye_ne_pereputany_chisla_1_2_3(tmp_path):
    o = _stranica_1_2_3(tmp_path)
    p = _otm(o)
    assert (p['vsego'], p['ispravleno_konvejerom'], p['prinyato_vami'], p['starye_podmeny']) == (8, 1, 2, 3)
    h, paket = _schitat(o['out'])
    assert (paket['ispravleno_konvejerom'], paket['prinyato_vami'], paket['starye_podmeny']) == (1, 2, 3)        # то, что ушло в paket-otmetok.json
    assert '8 моделей: исправлено конвейером 1, принято вами 2, остальные — прежние (старых подмен до конвейера: 3)' in h    # то, что видит владелец
    assert h.count(' data-konv="1"') == 1 and h.count(' data-prin="1"') == 2
    assert sorted(n for n in range(1, 9) if _flagi(h, n)[1] == '1') == [2, 3]
    assert sorted(n for n in range(1, 9) if 'data-izm="1"' in N.re.search(r'<section class="pair"[^>]*\bid="p%d"[^>]*>' % n, h).group(0) and _flagi(h, n)[0] != '1') == [4, 5, 6]
    assert N.proverit_otmetki(o['tek'], o['out'], p) == []
    assert N.proverit_otmetki(o['tek'], o['out'], dict(p, starye_podmeny=2, prinyato_vami=3))          # числа местами — проверка страницы это ловит (строка «sum» по счётчикам)


def test_otmetki_m18_nebezopasnyj_put_modeli_otkaz_model_ne_chitaetsya(otm, tmp_path):
    """data-nw ведёт за пределы страницы (../), в абсолютный путь и по схеме: файл читать нельзя, даже если он есть и stage/реестр на него согласны"""
    (tmp_path / 'chuzhoj').mkdir()
    sh = _sha(b'CH' * 30)
    (tmp_path / 'chuzhoj' / 'n1.glb').write_bytes(b'CH' * 30)
    for plohoj in ('../chuzhoj/n1.glb', str(tmp_path / 'chuzhoj' / 'n1.glb'), 'file:///etc/passwd', 'm/../../chuzhoj/n1.glb'):
        tek = tmp_path / ('tek-%d' % abs(hash(plohoj)))
        (tek / 'm').mkdir(parents=True)
        karta = _karta_zhivaya(1, '0').replace('data-nw="m/n1.glb?v=100"', 'data-nw="%s?v=100"' % plohoj)
        _stranica_otm(tek, [karta])
        st = tmp_path / ('st-%d' % abs(hash(plohoj)))
        _stage_otm(st, 'n1', sh)
        reestr = tmp_path / ('r-%d.json' % abs(hash(plohoj)))
        reestr.write_text(json.dumps({'n1': {'sha256': sh}}), encoding='utf-8')
        p = N.otmetit_stranicu(str(tek), str(st), str(reestr), str(tmp_path / ('out-%d' % abs(hash(plohoj)))))
        assert p['kartochki']['n1']['konv'] is False and p['kartochki']['n1']['prin'] is False and p['kartochki']['n1']['sha256'] is None, plohoj
        assert any(s.startswith('n1:') and 'небезопасный путь' in s for s in p['net_fajla_modeli']), plohoj
    assert N.sha_modeli_kartochki(str(tmp_path), _karta_zhivaya(1, '0').replace('m/n1.glb?v=100', '../chuzhoj/n1.glb?v=100'))[1:] == (None, 'небезопасный путь модели')
    put, sha, pr = N.sha_modeli_kartochki(otm['tek'], _karta_zhivaya(1, '0'))                         # обычный путь по-прежнему читается
    assert (put, pr) == ('m/n1.glb', '') and sha == otm['sha'][1]


def test_otmetki_m21_main_kod_vozvrata_1_pri_problemakh_stranicy(otm, capsys, monkeypatch):
    """собранная страница не прошла собственную проверку: код возврата 1 (не 0), статус PROBLEMY, причина напечатана и лежит в paket-otmetok.json"""
    monkeypatch.setattr(N, 'proverit_otmetki', lambda tek, out, paket: ['карточка n1: искусственная поломка'])
    a = ['--rezhim', 'otmetki', '--tekushchaya', otm['tek'], '--stage-papka', otm['st'], '--prinyato', otm['reestr'], '--out', otm['out']]
    assert N.main(a) == 1
    v = capsys.readouterr().out
    assert 'статус PROBLEMY' in v and 'ПРОБЛЕМА/пометка: карточка n1: искусственная поломка' in v
    assert json.load(open(os.path.join(otm['out'], 'paket-otmetok.json'), encoding='utf-8'))['status'] == 'PROBLEMY'
    monkeypatch.undo()                                                                                # без поломки — 0 (на чистой странице, не на той, где только что писали)
    a2 = a[:-1] + [otm['out'] + '-2']
    assert N.main(a2) == 0 and 'статус OK' in capsys.readouterr().out


def test_otmetki_m26_bityj_stage_json_tovar_propuskaetsya_s_prichinoj_obkhod_ne_padaet(otm):
    """рядом с хорошим stage.json n1 лежат: мусор, обрезанный json, не UTF-8, список вместо объекта, пустой файл — ни один не роняет обход и не даёт отметку, хороший работает, причина видна"""
    st = otm['tmp'] / 'st-bityj'
    _stage_otm(st, 'n1', otm['sha'][1], etap='cvet', imya='a-khoroshij')
    _stage_syroj(st, 'b-musor', 'это не json {')
    _stage_syroj(st, 'c-obrezan', '{"stage": "cvet", "product_id": "n3", "status": "OK", "output_sha256": "')
    _stage_syroj(st, 'd-ne-utf8', b'\xff\xfe\x00{"product_id": "n3"}')
    _stage_syroj(st, 'e-spisok', '[1, 2, 3]')
    _stage_syroj(st, 'f-pusto', '')
    p = _otm(otm, st=str(st))
    assert p['status'] == 'OK' and p['kartochki']['n1']['konv'] is True and p['ispravleno_konvejerom'] == 1
    assert p['kartochki']['n3']['konv'] is False and p['kartochki']['n3']['etapy'] == []
    propusk = '\n'.join(p['stage_propushcheno'])
    for imya in ('b-musor', 'c-obrezan', 'd-ne-utf8', 'f-pusto'):
        assert imya in propusk, imya                                                                  # причина для каждого нечитаемого указана
    assert 'e-spisok' not in propusk and len(p['stage_propushcheno']) == 4                           # читаемый, но чужой формат — просто не считается, не «ошибка чтения»
    assert all('не читается' in s for s in p['stage_propushcheno'])


def test_otmetki_m27_stage_ok_bez_output_sha256_ne_ispravleno(otm):
    """stage OK, но без sha выхода (нет поля / пусто / null / нет product_id): сверить с моделью на карточке нечем — отметка «исправлено конвейером» не ставится"""
    st = otm['tmp'] / 'st-bez-sha'
    _stage_syroj(st, 'a', json.dumps({'stage': 'cvet', 'product_id': 'n1', 'status': 'OK'}))
    _stage_syroj(st, 'b', json.dumps({'stage': 'cvet', 'product_id': 'n2', 'status': 'OK', 'output_sha256': ''}))
    _stage_syroj(st, 'c', json.dumps({'stage': 'cvet', 'product_id': 'n3', 'status': 'OK', 'output_sha256': None}))
    _stage_syroj(st, 'd', json.dumps({'stage': 'cvet', 'status': 'OK', 'output_sha256': otm['sha'][1]}))
    p = _otm(otm, st=str(st))
    assert p['ispravleno_konvejerom'] == 0 and not any(v['konv'] for v in p['kartochki'].values())
    h, _ = _schitat(otm['out'])
    assert ' data-konv="1"' not in h and 'class="bd bd-konv"' not in h
    assert 'исправлено конвейером 0,' in h
    assert p['starye_podmeny'] == 2                                                                   # n1 и n3 (data-izm=1) остаются «старыми подменами»: без sha отметки нет
