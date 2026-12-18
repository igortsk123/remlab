"""«Поправить рамкой» на /try, К5 (Z44): воркер `tools/floorplan/dorabotka_try_worker.py` на ФЕЙКОВОЙ модели — без сети и живых вызовов.
Окружение CI-job floorplan. Числа слияния — rules/dorabotka-sliyanie.json, числа воркера — rules/dorabotka-try.json."""
import copy
import hashlib
import io
import json
import sys
import types
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import dorabotka_core as C  # noqa: E402
import dorabotka_try_worker as W  # noqa: E402
import dorabotka_zhurnal as Z  # noqa: E402
from test_dorabotka_sliyanie import FA, FK, FW, el, plan, ramka  # noqa: E402

REZHIM_MD5 = '9b97957bdc8da0a621b2e193754c5cfb'
RAZDEL7_MD5 = 'a9a9a1bcb9f10074f24b59aabe9a2f5d'
R = W.pravila()


def foto():
    from PIL import Image
    im = Image.new('RGB', (1300, 400), (240, 240, 240))
    buf = io.BytesIO()
    im.save(buf, 'JPEG')
    return buf.getvalue()


def sreda(tmp_path, baza=None, **kw):
    papka = tmp_path / 'zadanie'
    papka.mkdir(exist_ok=True)
    d = {'plan_baza': baza or plan(), 'foto': foto(), 'bundle_baza': None, 'istoriya': [], 'lyudi': {}, 'papka_zadaniya': papka, 'vdir': tmp_path / 'vyzov', 'job_id': 'Zadanie'}
    d.update(kw)
    return d


def zapros(oblasti, nomer=1, **kw):
    return {'nomer': nomer, 'oblasti': oblasti, 'request_id': 'rq%d' % nomer, **kw}


def model(izmenit):
    """Фейковая модель: возвращает полный план — копию плана из запроса, к которой применена `izmenit`."""
    vyzovy = []

    def chitat(vdir, tekst, img, dop):
        vyzovy.append({'tekst': tekst, 'dop': dop})
        p = json.loads(tekst.split('Текущий план:\n```json\n')[1].rsplit('\n```', 1)[0])
        izmenit(p)
        return json.dumps(p, ensure_ascii=False)
    chitat.vyzovy = vyzovy
    return chitat


def sdelat(z, tmp_path, chitat, **kw):
    s = kw.pop('sreda', None) or sreda(tmp_path)
    return W.sdelat(z, R, s, chitat=chitat, sborka_result=lambda p: {'plan': p}, **kw), s


# ── промпт ───────────────────────────────────────────────────────────────────────────────────────────────

def test_prompt_md5_i_obyazatelnye_stroki():
    assert hashlib.md5(W.REZHIM_PATH.read_bytes()).hexdigest() == REZHIM_MD5
    import prompty_aktivnye as PA
    t, meta = W.sobrat_prompt_oblast()
    osnova = PA.bajty('opus').decode('utf-8')
    assert meta['prompt_rezhim_md5'] == REZHIM_MD5
    assert meta['prompt_osnova_sha256'] == PA.aktivnye()['opus']['sha256'] and meta['prompt_osnova_versiya'] == PA.aktivnye()['opus']['versiya']
    i1, i7, i8 = (osnova.find(a) for a in ('\n## 1.', '\n## 7.', '\n## 8.'))
    assert t.endswith(osnova[i8:]) and osnova[i1:i7] in t               # разделы 1–6 и 8 активного промпта — без единого изменения
    assert meta['prompt_razdel7_md5'] == RAZDEL7_MD5 and W.RAZDEL7_PATH.read_text(encoding='utf-8').strip('\n') in t
    assert osnova[i7:i8].strip('\n') not in t and 'Мебель и уровни' not in t     # основной раздел 7 заменён разделом 7 доработки
    assert t.count('## 7.') == 1 and t.count('## 8.') == 1
    assert t.count('## 0.') == 1 and t.count('## 1.') == 1
    assert 'Дано одно изображение' not in t
    for s in W.OBYAZATELNO_REZHIM:
        assert s in t


def test_prompt_bez_obyazatelnoj_stroki_ne_sobiraetsya(tmp_path):
    p = tmp_path / 'rezhim.md'
    p.write_text('## 0. Режим доработки (читать первым)\nпусто\n', encoding='utf-8')
    with pytest.raises(ValueError, match='обязательного'):
        W.sobrat_prompt_oblast(rezhim=p)


# ── вне рамок ────────────────────────────────────────────────────────────────────────────────────────────

def test_vrazhdebnyj_otvet_vne_ramok_nol_izmenenij(tmp_path):
    """Модель «исправила» всё подряд: другое окно, мебель, имена, чужую комнату. В итог попало только то, что в рамке; вне — байты базы."""
    baza = plan()

    def vrag(p):
        lv = p['levels'][0]
        el(p, 'openings', 'win1')['offset'] = 1.2                       # в рамке — можно
        el(p, 'openings', 'win3')['offset'] = 2.0                       # вне
        el(p, 'furniture', 'f3')['center'] = [10.5, 1.0]
        el(p, 'rooms', 'r3')['name'] = 'Склад'
        lv['furniture'].append({'id': 'zhuk', 'type': 'стул', 'room': 'r3', 'center': [9, 1], 'size': [0.4, 0.4]})
        lv['walls'] = [w for w in lv['walls'] if w['id'] != 'bot3']
        p['name'] = 'Чужой'
    r, s = sdelat(zapros([ramka(*FW['oblast_m'].values())]), tmp_path, model(vrag), sreda=sreda(tmp_path, baza))
    itog = r['plan']
    assert el(itog, 'openings', 'win1')['offset'] == 1.2
    for vid, i in (('openings', 'win3'), ('furniture', 'f3'), ('rooms', 'r3'), ('walls', 'bot3'), ('walls', 'top3')):
        assert el(itog, vid, i) == el(baza, vid, i)
    assert 'zhuk' not in [f['id'] for f in itog['levels'][0]['furniture']]
    assert itog['name'] == baza['name']
    assert r['otchet']['hash_vne_ok'] is True and r['otchet']['otbrosheno_vne']


def test_tochka_zony_vne_ramki_ushla_daleko_otkaz_i_zhurnal(tmp_path):
    """Свободный конец перегородки (вне рамки) модель утащила на метр: режим otkaz — версии нет, журнал записан с причиной."""
    baza = plan()

    def tashit(p):
        el(p, 'walls', 'sh')['to'] = [2, 1.6]
    with pytest.raises(W.Otkaz) as e:
        sdelat(zapros([ramka(*FA['oblast_m'].values())]), tmp_path, model(tashit), sreda=sreda(tmp_path, baza))
    assert e.value.kod == 'otkaz' and 'за пределами' in e.value.prichina
    meta = json.loads(Z.prochitat(tmp_path / 'zadanie', 1)['fajly']['08-meta.json'].decode('utf-8'))
    assert meta['itog'] == 'otkaz' and meta['prichina'] == e.value.prichina and meta['vne_bolshe_N'] == 'otkaz'


def test_dve_dorabotki_v_raznyh_mestah_pervaya_cela(tmp_path):
    baza = plan()
    r1, s = sdelat(zapros([ramka(*FW['oblast_m'].values())], 1), tmp_path, model(lambda p: el(p, 'openings', 'win1').update(offset=1.3)),
                   sreda=sreda(tmp_path, baza))
    assert el(r1['plan'], 'openings', 'win1')['offset'] == 1.3
    s2 = dict(s, plan_baza=r1['plan'],
              istoriya=[{'nomer': 1, 'ramki': [],'vektor_do': baza, 'vektor_posle': r1['plan']}])
    ch2 = model(lambda p: (el(p, 'rooms', 'r2').update(name='Столовая'), el(p, 'furniture', 'f2').update(center=[6.3, 1.5]),
                           el(p, 'openings', 'win1').update(offset=0.5)))   # второе и мебель — «заодно»
    r2, _ = sdelat(zapros([ramka(*FK['oblast_m'].values())], 2), tmp_path, ch2, sreda=s2)
    assert el(r2['plan'], 'rooms', 'r2')['name'] == 'Столовая'
    assert el(r2['plan'], 'furniture', 'f2') == el(r1['plan'], 'furniture', 'f2')       # мебель в доработке не меняется (К11, раздел 0 v3 п. 6)
    assert el(r2['plan'], 'openings', 'win1') == el(r1['plan'], 'openings', 'win1')      # первая правка не сломана
    vhod = ch2.vyzovy[0]['tekst']                                       # история дошла до модели: что уже правили
    assert '"ispravleno_dorabotkami":{"L0":{"openings":["win1"]}}' in vhod
    assert (tmp_path / 'zadanie' / 'dorabotka' / '01').is_dir() and (tmp_path / 'zadanie' / 'dorabotka' / '02').is_dir()


def test_vhod_modeli_vosem_punktov(tmp_path):
    ch = model(lambda p: None)
    s = sreda(tmp_path, lyudi={'L0': {'walls': ['mid1']}})
    sdelat(zapros([ramka(*FW['oblast_m'].values()), {'n': 2, 'uroven': None, 'oblast_m': 'ves_plan'}], 1, tekst='ПОДСУНУТЫЙ-ТЕКСТ'), tmp_path, ch, sreda=s)
    v = ch.vyzovy[0]
    assert v['tekst'].count('## 0. Режим доработки') == 1                                   # 7: промпт
    assert 'омментар' not in v['tekst'] and 'ПОДСУНУТЫЙ-ТЕКСТ' not in v['tekst']   # 7: текста человека нет (TG 6550), слова «комментарий» во входе нет
    assert '"oblast_m":"ves_plan"' in v['tekst'] and '"n":2' in v['tekst']                    # 5: рамки
    assert '"ispravleno_lyudmi":{"L0":{"walls":["mid1"]}}' in v['tekst']                       # 8: люди
    assert 'win1' in v['tekst']                                                                # 6: v_oblasti
    podpisi = [p for p, _b in v['dop']]
    assert len(podpisi) == 2 and 'пурпурными рамками' in podpisi[0] and 'Рисунок текущего плана' in podpisi[1]   # 2 и 3 (лист без пометок — основной)
    assert all(b[:2] == b'\xff\xd8' or b[:4] == b'\x89PNG' for _p, b in v['dop'])


def test_ramki_na_foto_bez_px_degradaciya(tmp_path):
    baza = plan()
    for w in baza['levels'][0]['walls']:
        w.pop('px_from'), w.pop('px_to')
    ch = model(lambda p: None)
    sdelat(zapros([ramka(*FW['oblast_m'].values())]), tmp_path, ch, sreda=sreda(tmp_path, baza))
    assert [p for p, _b in ch.vyzovy[0]['dop']] == ['Рисунок текущего плана в метрах, этаж L0: подписаны id; те же рамки с теми же номерами (границы точные).']


# ── журнал ───────────────────────────────────────────────────────────────────────────────────────────────

def test_zhurnal_polnyj_do_publikacii(tmp_path):
    r, s = sdelat(zapros([ramka(*FW['oblast_m'].values())]), tmp_path, model(lambda p: el(p, 'openings', 'win1').update(offset=1.1)))
    f = Z.prochitat(tmp_path / 'zadanie', 1)['fajly']
    j = lambda n: json.loads(f[n].decode('utf-8'))  # noqa: E731
    meta = j('08-meta.json')
    assert meta['itog'] == 'prinyato' and meta['prompt_rezhim_md5'] == REZHIM_MD5 and meta['prompt_osnova_sha256']
    assert j('07-vektor-posle.json') == r['plan'] and j('02-vektor-do.json') == plan() and f['04-kommentarij.txt'].decode('utf-8') == Z.POPUSTO
    assert f['06-otvet-modeli.txt'] and '## 0. Режим доработки' in f['05-prompt.txt'].decode('utf-8')


def test_sboj_zhurnala_versii_net(tmp_path):
    def slomano(_p, _n, _ch):
        raise Z.ZhurnalOshibka('диск полон')
    with pytest.raises(W.Otkaz) as e:
        sdelat(zapros([ramka(*FW['oblast_m'].values())]), tmp_path, model(lambda p: el(p, 'openings', 'win1').update(offset=1.1)),
               sreda=sreda(tmp_path, zhurnal=slomano))
    assert e.value.kod == 'sbor' and 'журнал' in e.value.prichina


def test_zhurnal_nedostupen_model_ne_zovem(tmp_path):
    ch = model(lambda p: None)
    s = sreda(tmp_path, papka_zadaniya=tmp_path / 'net-takoj-papki')
    with pytest.raises(W.Otkaz) as e:
        sdelat(zapros([ramka(*FW['oblast_m'].values())]), tmp_path, ch, sreda=s)
    assert e.value.kod == 'sbor' and not ch.vyzovy


# ── «позже» ──────────────────────────────────────────────────────────────────────────────────────────────

def test_pozzhe_ne_tratit_popytku(tmp_path):
    def zanyato(*_a):
        raise W.Pozzhe('окно занято')
    with pytest.raises(W.Pozzhe):
        sdelat(zapros([ramka(*FW['oblast_m'].values())]), tmp_path, zanyato)
    assert not [p for p in (tmp_path / 'zadanie' / 'dorabotka').iterdir()]      # журнал не занят: номер правки свободен


def test_sprosit_opus_okno_zanyato_pozzhe(tmp_path, monkeypatch):
    class Stop(Exception):
        pass
    ag = types.ModuleType('opus_agent')
    ag.AgentStop, ag.KUSKI, ag.sleep = Stop, {}, None
    ag.set_effort = lambda e: None
    ag.sha = lambda b: hashlib.sha256(b).hexdigest()

    def preflight(_d, _e):
        raise Stop('окно')
    ag.preflight = preflight
    monkeypatch.setitem(sys.modules, 'opus_agent', ag)
    with pytest.raises(W.Pozzhe):
        W.sprosit_opus(tmp_path / 'v', 'текст', b'img', [], R)


def test_vyklyuchatel_po_umolchaniyu():
    assert W.vklyucheno({}) is False and W.vklyucheno({'TRIAL_DORABOTKA': '1'}) is True


# ── мебель и 3D вне зоны ─────────────────────────────────────────────────────────────────────────────────

def bundle(*komnaty):
    return {'trial': {'panels': [{'id': 'p0', 'rooms': [{'id': rid, 'src_id': src} for rid, src in komnaty]}]}}


def test_komnaty_vne_karta_po_src_id():
    baza = plan()
    zona = {'L0': {'rooms': ['r1']}}
    staryj = bundle(('a', 'r1'), ('b', 'r2'), ('c', 'r3'))
    novye = [{'panel': 'p0', 'src_id': 'r1', 'id': 'x'}, {'panel': 'p0', 'src_id': 'r2', 'id': 'y'}, {'panel': 'p0', 'src_id': 'r3', 'id': 'z'}]
    assert W.komnaty_vne(staryj, novye, baza, zona) == {'y': 'b', 'z': 'c'}              # комната в зоне (r1) заново; вне — под прежним id


def test_tur_vne_zony_perenos_i_proverka(tmp_path, monkeypatch):
    baza = plan()
    vyzovy = []
    storozh = types.ModuleType('dorabotka_storozh')

    class OtkazPerenosa(Exception):
        def __init__(self, prichina):
            super().__init__(prichina)
            self.prichina = prichina
    storozh.OtkazPerenosa = OtkazPerenosa
    storozh.perenesti = lambda st, nov, vne: vyzovy.append(('perenesti', dict(vne)))
    storozh.proverit = lambda st, nov, vne: (vyzovy.append(('proverit', dict(vne))), storozh.narusheniya)[1]
    storozh.narusheniya = []
    monkeypatch.setitem(sys.modules, 'dorabotka_storozh', storozh)
    staryj = bundle(('a', 'r1'), ('b', 'r2'), ('c', 'r3'))
    sborka = {}

    def tur(result, p, bundle_baza, vne):
        sborka['vne'] = dict(vne)
        return {'novyj': True}
    kom = lambda res, p: [{'panel': 'p0', 'src_id': 'r1', 'id': 'a'}, {'panel': 'p0', 'src_id': 'r2', 'id': 'b'}, {'panel': 'p0', 'src_id': 'r3', 'id': 'c'}]  # noqa: E731
    r, _ = sdelat(zapros([ramka(*FW['oblast_m'].values())]), tmp_path, model(lambda p: el(p, 'openings', 'win1').update(offset=1.1)),
                  sreda=sreda(tmp_path, baza, bundle_baza=staryj), komnaty_novye=kom, sborka_tur=tur)
    assert r['tur'] == {'novyj': True} and sborka['vne'] == {'c': 'c'}      # r1 — зона, r2 — связанная (вершина в узле стены зоны) → заново; вне — только r3
    assert [v[0] for v in vyzovy] == ['perenesti', 'proverit']
    storozh.narusheniya.append({'komnata': 'b'})                          # сторож байтов нашёл расхождение — версии нет
    with pytest.raises(W.Otkaz) as e:
        sdelat(zapros([ramka(*FW['oblast_m'].values())], 2), tmp_path, model(lambda p: el(p, 'openings', 'win1').update(offset=1.2)),
               sreda=sreda(tmp_path, baza, bundle_baza=staryj), komnaty_novye=kom, sborka_tur=tur)
    assert e.value.kod == 'sbor' and '3D вне выделенного' in e.value.prichina


def test_ne_bolshe_ramok_chem_v_nastrojkah(tmp_path):
    ramok = [ramka(0.5, -0.5, 1.5, 0.5, n=i + 1) for i in range(W.sajt()['ramok_max'] + 1)]
    with pytest.raises(W.Otkaz) as e:
        sdelat(zapros(ramok), tmp_path, model(lambda p: None))
    assert e.value.kod == 'sbor'


def test_izmenennye_id():
    a = plan()
    b = copy.deepcopy(a)
    el(b, 'openings', 'win1')['offset'] = 1.5
    b['levels'][0]['furniture'].append({'id': 'nov', 'type': 'стул', 'room': 'r1', 'center': [1, 1], 'size': [0.4, 0.4]})
    assert W.izmenennye_id(a, b) == {'L0': {'openings': ['win1'], 'furniture': ['nov']}}


# ══ К5б (Z44, промпт v3, N процессов) ═════════════════════════════════════════════════════════════════════

from test_dorabotka_sliyanie import S, sdvinut_top1, svyaz_ids  # noqa: E402


def _katalog_podmena(monkeypatch, osnova):
    """Подменяет активный промпт Opus текстом `osnova`; → его sha256."""
    import prompty_aktivnye as PA
    b = osnova.encode('utf-8')
    sha = hashlib.sha256(b).hexdigest()
    monkeypatch.setattr(PA, 'bajty', lambda kto, versiya=None, katalog=None: b)
    monkeypatch.setattr(PA, 'aktivnye', lambda katalog=None: {'opus': {'versiya': 'vT', 'sha256': sha}})
    return sha


def test_prompt_sha_osnovnogo_ne_tot_ne_sobiraetsya():
    with pytest.raises(ValueError, match='не тот'):
        W.sobrat_prompt_oblast(sha_proverennyj='0' * 64)
    assert R['osnova_sha256_proverennyj'] == W.sobrat_prompt_oblast()[1]['prompt_osnova_sha256']      # закреплённый в rules = активный


def test_prompt_yakorya_razdela_7_fail_closed(monkeypatch):
    import prompty_aktivnye as PA
    osnova = PA.bajty('opus').decode('utf-8')
    sha = _katalog_podmena(monkeypatch, osnova)
    t, _m = W.sobrat_prompt_oblast(sha_proverennyj=sha)                  # подменённый, но целый — собирается
    assert '## 7. Уровни и лестницы' in t
    for plokho, chto in ((osnova.replace('\n## 7.', '\n## 7-', 1), 'встречается 0'), (osnova.replace('\n## 8.', '\n## 7.', 1), 'встречается 2'),
                         (osnova.replace('\n## 8.', '\n## 8-', 1), 'встречается 0')):
        sha2 = _katalog_podmena(monkeypatch, plokho)
        with pytest.raises(ValueError, match=chto):
            W.sobrat_prompt_oblast(sha_proverennyj=sha2)
    sha3 = _katalog_podmena(monkeypatch, osnova)
    with pytest.raises(ValueError, match='не тот'):
        W.sobrat_prompt_oblast(sha_proverennyj='f' * 64)
    assert sha3                                                         # (подмена жива до конца теста)


def test_prompt_razdel7_bez_obyazatelnogo_ne_sobiraetsya(tmp_path):
    p = tmp_path / 'r7.md'
    p.write_text('## 7. Уровни и лестницы\nпусто\n', encoding='utf-8')
    with pytest.raises(ValueError, match='обязательного'):
        W.sobrat_prompt_oblast(razdel7=p)


def test_prompt_sdelat_s_drugim_osnovnym_otkaz_do_modeli(tmp_path, monkeypatch):
    import prompty_aktivnye as PA
    _katalog_podmena(monkeypatch, PA.bajty('opus').decode('utf-8') + '\nлишнее\n')
    ch = model(lambda p: None)
    with pytest.raises(W.Otkaz) as e:
        sdelat(zapros([ramka(*FW['oblast_m'].values())]), tmp_path, ch, sreda=sreda(tmp_path))
    assert e.value.kod == 'sbor' and 'не собирается' in e.value.prichina and not ch.vyzovy


def test_vhod_modeli_svyazannye_i_zamorozheno(tmp_path):
    baza = plan()
    vo = S.v_oblasti(baza, [FW])
    ch = model(lambda p: None)
    r, _ = sdelat(zapros([ramka(*FW['oblast_m'].values())]), tmp_path, ch, sreda=sreda(tmp_path, baza, lyudi={'L0': {'openings': ['win1']}}))
    t = ch.vyzovy[0]['tekst']
    assert 'v_oblasti — id элементов, которые можно менять (JSON): %s\n' % json.dumps(vo['razreshennye'], separators=(',', ':')) in t
    assert 'svyazannye — id связанных элементов, которые следуют за изменяемыми только в узлах (JSON): %s\n' % json.dumps(vo['svyazannye'], separators=(',', ':')) in t
    assert 'mid1' in vo['svyazannye'] and 'f1' not in vo['razreshennye']  # мебели в списках нет
    meta = json.loads(Z.prochitat(tmp_path / 'zadanie', 1)['fajly']['08-meta.json'].decode('utf-8'))
    assert meta['v_oblasti'] == len(vo['razreshennye']) and meta['svyazannye'] == len(vo['svyazannye']) and meta['zamorozheno'] == 1
    assert meta['prompt_razdel7_md5'] == RAZDEL7_MD5 and r['predupr'] is not None


def test_zamorozheno_iz_lyudej():
    assert W.zamorozheno_iz_lyudej(None) == [] and W.zamorozheno_iz_lyudej({}) == []
    assert W.zamorozheno_iz_lyudej({'L0': {'walls': ['a', 'b'], 'openings': ['b', 'c']}, 'L1': {'rooms': ['d']}}) == ['a', 'b', 'c', 'd']
    assert W.zamorozheno_iz_lyudej(['x', 'x', 'y']) == ['x', 'y']


def test_ispravlennoe_lyudmi_ostayotsya_kak_v_baze(tmp_path):
    baza = plan()
    r, _ = sdelat(zapros([ramka(*FW['oblast_m'].values())]), tmp_path, model(lambda p: (el(p, 'openings', 'win1').update(offset=1.2), el(p, 'walls', 'top1').update(thickness=0.3))),
                  sreda=sreda(tmp_path, baza, lyudi={'L0': {'walls': ['top1']}}))
    assert el(r['plan'], 'walls', 'top1') == el(baza, 'walls', 'top1')              # стена, исправленная человеком, — опора
    assert el(r['plan'], 'openings', 'win1')['offset'] == 1.2                       # прочее в зоне — правится
    assert [x['id'] for x in r['otchet']['zamorozheno_popytki']] == ['top1']


def test_zakonnyj_sdvig_steny_s_uzlom_ne_otkaz_v_rezhime_otkaz(tmp_path):
    """Стена зоны сдвинута на 20 см, связанные (стены и комнаты с концом в узле) пошли за ней: режим otkaz версию НЕ отклоняет, связанные в итоге сдвинуты."""
    assert R['vne_bolshe_N'] == 'otkaz'
    baza = plan()
    r, _ = sdelat(zapros([ramka(*FW['oblast_m'].values())]), tmp_path, model(lambda p: sdvinut_top1(p, 0.2)),
                  sreda=sreda(tmp_path, baza))
    itog = r['plan']
    assert el(itog, 'walls', 'top1')['from'] == [0.0, 0.2] and el(itog, 'walls', 'mid1')['from'] == [4.0, 0.2] and el(itog, 'walls', 'left')['from'] == [0.0, 0.2]
    assert {'mid1', 'left', 'top2', 'r2'} <= svyaz_ids(r['otchet']) and r['otchet']['hash_vne_ok'] is True


def test_svyazannyj_uzel_ushel_dalshe_N_otkaz(tmp_path):
    """Связанная стена ушла от узла зоны на метр: слияние отбрасывает её (остаётся по базе) — а различия итога otvet/baza нет, поэтому не отказ и вне зоны ничего не уехало."""
    baza = plan()
    r, _ = sdelat(zapros([ramka(*FW['oblast_m'].values())]), tmp_path, model(lambda p: el(p, 'walls', 'mid1').update(**{'from': [4.0, 1.0]})), sreda=sreda(tmp_path, baza))
    assert el(r['plan'], 'walls', 'mid1') == el(baza, 'walls', 'mid1') and r['otchet']['hash_vne_ok'] is True


def test_zona_3d_zona_i_svyazannye():
    z = W.zona_3d({'zona': {'L0': {'rooms': ['r1'], 'walls': ['w']}}, 'svyazannye': {'L0': {'rooms': ['r2', 'r1']}, 'L1': {'rooms': ['q']}}})
    assert z == {'L0': {'rooms': ['r1', 'r2']}, 'L1': {'rooms': ['q']}}
    assert W.zona_3d({}) == {}


def test_zametki_myagkie_predupr_ne_otkaz(tmp_path):
    ramki = [{'n': 1}, {'n': 2}]
    assert W.proverit_zametki('доработка: ок\nрамка 1: совпадает с листом\nРамка 2: изменено — окно', ramki, {'dobavleno': 0}) == []
    p = W.proverit_zametki('доработка: ок\nрамка 1: совпадает', ramki, {'dobavleno': 1})
    assert p == ['в meta.notes нет строки «рамка 2:»', 'строк «добавлено:» в meta.notes 0, принято слиянием 1']
    assert W.proverit_zametki('рамка 1: a\nрамка 2: b\nдобавлено: win9 — окно', ramki, {'dobavleno': 1}) == []
    assert len(W.proverit_zametki(None, ramki, {})) == 2
    r, _ = sdelat(zapros([ramka(*FW['oblast_m'].values())]), tmp_path, model(lambda p: (el(p, 'openings', 'win1').update(offset=1.1), p['meta'].update(notes='без строки по рамке'))),
                  sreda=sreda(tmp_path))
    assert r['predupr'] == ['в meta.notes нет строки «рамка 1:»'] and r['zametki'] == 'без строки по рамке'      # версия есть: предупреждение, не отказ
    meta = json.loads(Z.prochitat(tmp_path / 'zadanie', 1)['fajly']['08-meta.json'].decode('utf-8'))
    assert meta['itog'] == 'prinyato' and meta['zametki_predupr'] == r['predupr']


def test_processov_v_pravilah(tmp_path):
    assert W.pravila()['processov'] == 4 and 1 <= R['processov'] <= 5 and W.sajt()
    for plohoe in (0, 6, '4', True, None):
        p = tmp_path / 'pravila.json'
        p.write_text(json.dumps(dict(R, processov=plohoe)), encoding='utf-8')
        with pytest.raises(W.Otkaz):
            W.pravila(p)


def _zadanie_parallelno(tmp_path, imya, offset, job_id=None, pozzhe=False):
    papka = tmp_path / imya
    papka.mkdir()
    return {'imya': imya, 'offset': offset, 'job_id': job_id or imya, 'sreda': sreda(tmp_path / imya, plan(), papka_zadaniya=papka, vdir=tmp_path / imya / 'vyzov', job_id=job_id or imya),
            'zapros': zapros([ramka(*FW['oblast_m'].values())], 1), 'pozzhe': pozzhe, 'marker': tmp_path}


def _delat_parallelno(z):
    """Дочерний процесс: фейковая модель ждёт, пока в общей папке появится метка второго задания (доказательство, что идут одновременно)."""
    import os
    import time as _t
    mk = z['marker']

    def chitat(vdir, tekst, img, dop):
        if z['pozzhe']:
            raise W.Pozzhe('окно занято')
        (mk / ('metka-%s-%d' % (z['imya'], os.getpid()))).write_text('x')
        for _ in range(100):
            if len(list(mk.glob('metka-*'))) >= 2:
                break
            _t.sleep(0.05)
        p = json.loads(tekst.split('Текущий план:\n```json\n')[1].rsplit('\n```', 1)[0])
        el(p, 'openings', 'win1')['offset'] = z['offset']
        return json.dumps(p, ensure_ascii=False)
    (z['sreda']['papka_zadaniya']).mkdir(exist_ok=True)
    return W.sdelat(z['zapros'], R, z['sreda'], chitat=chitat, sborka_result=lambda p: {'plan': p})


def test_dva_parallelnyh_sdelat_ne_delyat_sostoyaniya(tmp_path):
    z = [_zadanie_parallelno(tmp_path, 'a', 1.1), _zadanie_parallelno(tmp_path, 'b', 1.3)]
    itogi = W.vypolnit_parallelno(z, dict(R, processov=2), _delat_parallelno)
    assert [x[0] for x in itogi] == ['ok', 'ok']
    pa, pb = itogi[0][1], itogi[1][1]
    assert el(pa['plan'], 'openings', 'win1')['offset'] == 1.1 and el(pb['plan'], 'openings', 'win1')['offset'] == 1.3     # ответы не перепутаны
    assert len(list(tmp_path.glob('metka-*'))) == 2                                                                       # шли одновременно (каждая ждала метку другой)
    assert pa['zhurnal'] != pb['zhurnal'] and pa['zhurnal'].startswith(str(tmp_path / 'a')) and pb['zhurnal'].startswith(str(tmp_path / 'b'))
    for imya, off in (('a', 1.1), ('b', 1.3)):
        f = Z.prochitat(tmp_path / imya, 1)['fajly']
        assert json.loads(f['07-vektor-posle.json'].decode('utf-8'))['levels'][0]['openings'][0]['offset'] == off


def test_parallelno_pozzhe_ne_oshibka_i_ne_trogaet_drugih(tmp_path):
    z = [_zadanie_parallelno(tmp_path, 'a', 1.1, pozzhe=True), _zadanie_parallelno(tmp_path, 'b', 1.3)]
    for k in ('metka-ostalnoe',):                                       # вторая метка есть заранее: «b» не ждёт ту, что не придёт
        (tmp_path / k).write_text('x')
    itogi = W.vypolnit_parallelno(z, dict(R, processov=2), _delat_parallelno)
    assert itogi[0] == ('pozzhe', 'окно занято') and itogi[1][0] == 'ok'
    assert not (tmp_path / 'a' / Z.PAPKA).exists() or not list((tmp_path / 'a' / Z.PAPKA).iterdir())      # журнал «позже» не пишет


def test_parallelno_otkaz_i_padenie_processa_ne_ronyayut_ostalnyh(tmp_path):
    def delat(z):
        if z == 'otkaz':
            raise W.Otkaz('нет', 'sbor')
        if z == 'padenie':
            import os
            os._exit(3)
        if z == 'oshibka':
            raise RuntimeError('boom')
        return z
    itogi = W.vypolnit_parallelno(['otkaz', 'padenie', 'oshibka', 'ok'], dict(R, processov=3), delat)
    assert itogi[0] == ('otkaz', 'нет', 'sbor') and itogi[1][0] == 'oshibka' and itogi[2] == ('oshibka', 'RuntimeError: boom') and itogi[3] == ('ok', 'ok')


def test_parallelno_odin_job_ne_odnovremenno(tmp_path):
    import time as _t

    def delat(z):
        t0 = _t.time()
        _t.sleep(0.3)
        return (z['n'], t0, _t.time())
    itogi = W.vypolnit_parallelno([{'n': 0, 'job_id': 'J'}, {'n': 1, 'job_id': 'J'}, {'n': 2, 'job_id': 'K'}], dict(R, processov=3), delat)
    (_, s0, e0), (_, s1, e1), (_, s2, e2) = (x[1] for x in itogi)
    assert s1 >= e0 and s2 < e0                                          # второй запрос того же задания ждёт первого; другое задание идёт сразу


def test_ramka_za_konturom_strochka_v_zadanie_i_id_paneli():
    # TG 7702: рамку тянут за контур (балкон не нарисован); страница шлёт id панели p0 — этаж плана L0
    b = plan()
    za = W.ramki_dlya_modeli(b, [ramka(5, -1.5, 6, -0.5, uroven="p0")])
    vnutri = W.ramki_dlya_modeli(b, [ramka(5, 0.5, 6, 1.5, uroven="p0")])
    assert za[0]["uroven"] == "L0" and vnutri[0]["uroven"] == "L0"
    assert W.ramka_za_konturom(b, za) and not W.ramka_za_konturom(b, vnutri)
    vo = {"razreshennye": [], "svyazannye": []}
    assert W.ZA_KONTUROM in W.zadanie_modeli("P", b, za, vo, {}, "лист")
    assert W.ZA_KONTUROM not in W.zadanie_modeli("P", b, vnutri, vo, {}, "лист")
    assert not W.ramka_za_konturom(b, W.ramki_dlya_modeli(b, [{"n": 1, "uroven": None, "oblast_m": "ves_plan"}]))


def test_ramka_px_rezhet_po_kartinke_a_celikom_za_kraem_net_pikselej():
    b = plan()
    assert C.ramka_px(b, {"x1": -2, "y1": -2, "x2": 1, "y2": 1})[:2] == [0, 0]
    with pytest.raises(C.PlanError):
        C.ramka_px(b, {"x1": 1, "y1": -3, "x2": 2, "y2": -2.5})
    assert W.ramki_dlya_modeli(b, [ramka(1, -3, 2, -2.5)])[0]["oblast_px"] is None
