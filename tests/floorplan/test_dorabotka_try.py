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

REZHIM_MD5 = '9ba78bb849e44e062c12235d67837b05'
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
    assert t.endswith(osnova[osnova.find('\n## 1.'):])                  # разделы 1–8 активного промпта — без единого изменения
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
    ch2 = model(lambda p: (el(p, 'furniture', 'f2').update(center=[6.3, 1.5]), el(p, 'openings', 'win1').update(offset=0.5)))   # второе — «заодно»
    r2, _ = sdelat(zapros([ramka(*FK['oblast_m'].values())], 2), tmp_path, ch2, sreda=s2)
    assert el(r2['plan'], 'furniture', 'f2')['center'] == [6.3, 1.5]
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
    assert r['tur'] == {'novyj': True} and sborka['vne'] == {'b': 'b', 'c': 'c'}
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
