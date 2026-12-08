"""T-20261207-32 / T-20261208-09: промпты владельца v4 (Opus) и v3-2 (Gemini) — слово в слово, типы обоих известны коду; Opus получает ответ Gemini припиской."""
import ast
import hashlib
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

FP = Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'
sys.path.insert(0, str(FP))

import reader_labels6_try as L6  # noqa: E402
import try_etazhi as te  # noqa: E402

OPUS = (FP / 'etazhi' / 'PROMPT.md').read_bytes()
GEMINI = L6.zadanie()
TIPY = json.loads((FP / 'rules' / 'tipy_pomeshchenij.json').read_text(encoding='utf-8'))['tipy']
PRIPISKA = (FP / 'etazhi' / 'PRIPISKA-gemini.md').read_bytes()


def test_teksty_vladelca_slovo_v_slovo():
    """Менять — только с согласия владельца (TG 4408): другой текст = другой sha256 = красный тест."""
    assert hashlib.sha256(OPUS).hexdigest() == '45f2ef700295fc40eb4dd8f058f1fae7230a79b579d0756f937d025a1d6fbc11'
    assert L6.VERSIYA == 'labels9-v3-2-try'
    assert hashlib.sha256(GEMINI.encode('utf-8')).hexdigest() == 'fd04cfe591d5f7fb8dc7a26f9c8edca9a3f994945d6815a92059f8bc23929d95'
    assert hashlib.md5(PRIPISKA).hexdigest() == 'eb852c4826ba5ab2d463687adabd4d5c'
    assert {'labels8c-try', 'labels9-v3-try', 'labels9-v3-1-try'} <= set(L6.ZADANIYA)   # прежние версии не удалены
    assert hashlib.sha256(L6.zadanie('labels9-v3-1-try').encode('utf-8')).hexdigest() == '20604ac1135e6ac1143e59959dd2602c2db8b7b6b7e375f86ccaf7d4693eda33'   # откат цел
    assert L6.zadanie('labels9-v3-try') != GEMINI


def test_tri_pravki_v3_1():
    for s in ('номер — в `name`, площадь — в `area_text` и `area_m2`', 'соответствующие внутренние грани стен', '— отдельное помещение'):
        assert s in GEMINI and s not in L6.zadanie('labels9-v3-try'), s


def test_odin_spisok_tipov_v_oboih_zadaniyah():
    """Opus v4 террасы и веранды не включает — в его списке на один тип меньше; у Gemini v3-2 и в коде «Терраса» остаётся."""
    spisok = re.search(r'Выбирай `name` только из списка: (.+)\.', OPUS.decode('utf-8')).group(1).split(', ')
    assert len(TIPY) == 22 and len({t['tip'] for t in TIPY}) == 22
    assert spisok == [t['tip'] for t in TIPY if t['tip'] != 'Терраса']
    for t in TIPY:
        assert t['tip'] in GEMINI, ('Gemini', t['tip'])


def test_perevod_tipov_v_kody_chitatelya():
    kody = {'living', 'kitchen', 'kitchen_living', 'bedroom', 'bathroom', 'wc', 'hall', 'corridor', 'wardrobe', 'storage', 'study', 'balcony', 'other'}
    for t in TIPY:
        assert L6.tip_chitatelya(t['tip']) == t['chitatel'] and t['chitatel'] in kody, t
        assert t['vid'] in {'living', 'bedroom', 'kitchen', 'bathroom', 'hall', 'outdoor', 'other'}, t
        assert (t['vid'] == 'outdoor') == (t['chitatel'] == 'balcony'), t                # балкон не уходит в общую площадь
    assert L6.tip_chitatelya('Помещение 7') == 'other' and L6.tip_chitatelya(' лоджия ') == 'balcony'
    assert L6.tip_chitatelya('bathroom') is None and L6.tip_chitatelya(None) is None


def test_razbor_otveta_gemini():
    d = L6.kvartiry({'rooms': [{'type': 'Лоджия'}, {'type': 'bathroom'}, {'type': 'Сауна'}]})
    assert [(r.get('type'), r.get('type_ru')) for r in d['rooms']] == [('balcony', 'Лоджия'), ('bathroom', None), ('Сауна', None)]


def _funkciya_runnera(imya):
    src = (FP / 'etazhi' / 'run_sb100.agent.py').read_text(encoding='utf-8')
    fn = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == imya)
    ns = {}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), 'runner', 'exec'), ns)
    return ns[imya], src


def _ctx(tmp_path, umeet=True):
    (tmp_path / 'snap').mkdir()
    (tmp_path / 'snap' / te.RUNNER).write_text('def pripiska_gemini(plans, sid):\n    pass\n' if umeet else 'x = 1\n', encoding='utf-8')
    return SimpleNamespace(plans=tmp_path / 'plans', sid='s1', run=tmp_path / 'run', vdir=tmp_path / 'snap')


def _otvet(ctx):
    p = te.labels6_dir(ctx) / ctx.sid
    p.mkdir(parents=True, exist_ok=True)
    (p / 'raw-T-labels6-try.txt').write_text('```json\n{"plan":"yes","rooms":[{"type":"Кухня","area_text":"9,8"}]}\n```', encoding='utf-8')


def test_opus_poluchaet_otvet_gemini(tmp_path):
    ctx = _ctx(tmp_path)
    assert te.gemini_dlya_opus(ctx, _otvet) == hashlib.md5(PRIPISKA).hexdigest()
    chitat, src = _funkciya_runnera('pripiska_gemini')
    got = chitat(str(ctx.plans), 's1')
    assert got.startswith('\n\n' + PRIPISKA.decode('utf-8'))
    assert re.search(r'"type":"Кухня","area_text":"9,8"', got)                          # слова модели, не наши коды
    assert 'addendum(plans, sid) + pripiska_gemini(plans, sid)' in src and chitat(str(ctx.plans), 'net') == ''


def test_minus_gemini_ne_otvetil_pripiski_net_i_staraya_ne_uhodit(tmp_path):
    ctx = _ctx(tmp_path)
    f = ctx.plans / ctx.sid / te.GEMINI_PRIPISKA_FILE
    f.parent.mkdir(parents=True)
    f.write_text('прошлый ответ', encoding='utf-8')

    def sboj(_c):
        raise RuntimeError('нет сети')
    assert te.gemini_dlya_opus(ctx, sboj) is None and not f.exists()


def test_minus_runner_snimka_ne_chitaet_pripisku_gemini_ne_zovetsya(tmp_path):
    zvali = []
    assert te.gemini_dlya_opus(_ctx(tmp_path, umeet=False), zvali.append) is None and zvali == []


def test_vid_po_imeni_perehodnika_soglasen_s_tablicej():
    """Имя из списка без `use` в плане → тот же вид, что в таблице типов. «Комната» — не здесь: гостиную среди таких комнат выбирает запасное правило переходника."""
    sys.path.insert(0, str(FP / 'etazhi'))
    import plan_to_result as PR
    for t in TIPY:
        if t['tip'] == 'Комната':
            assert PR.living_candidate(t['tip'])
            continue
        assert PR.guess_use({'name': t['tip']}) == t['vid'], t
