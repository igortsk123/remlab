"""Сторож реестра исключений /try (T-20261220-isklyucheniya, владелец TG 3704): всё, что код меняет поверх ответа нейросети, записано в одном месте —
`.memory_bank/domain/try-isklyucheniya.md`. Красный, если: появился выключатель или шаг, которого нет ни в документе, ни в списке «ответ не меняет»
(`try_isklyucheniya_prochee.json`); выключатель переключили, а в документе прежнее состояние; место в коде из документа исчезло."""
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / '.memory_bank/domain/try-isklyucheniya.md'
PROCHEE = Path(__file__).with_name('try_isklyucheniya_prochee.json')
MASKI = ['tools/floorplan/etazhi/*.json', 'tools/floorplan/etazhi/rules/*.json'] + [
    f'tools/scout/rules/{m}*.json' for m in ('trial-', 'try-', 'opus-', 'tur-', 'okno-', 'ploshchadi-', 'plan-', 'progulka-')]
# функции, где ответ нейросети превращается в то, что видит человек: каждый новый вызов в них — либо строка документа, либо «ответ не меняет»
SHAGI = [('tools/floorplan/try_etazhi.py', 'build_result'), ('tools/floorplan/etazhi/plan_pravila.py', 'primenit'),
         ('tools/scout/opus_mebel_tur.py', 'sdelat')]
ZAPIS = re.compile(r'`([\w\-]+\.json):([\w.\-]+)=(вкл|выкл)`')
MESTO = re.compile(r'`((?:tools|lib)/[\w\-./]+\.(?:py|html|ts)):([\w.]+)`')


def _vyklyuchateli_v(d: dict, pref: str = ''):
    for k, v in d.items():
        if k.startswith('_'):
            continue
        if isinstance(v, bool):
            if k not in ('enabled', 'vkl') or not pref:
                yield pref + k, v
        elif isinstance(v, dict):
            flag = v.get('enabled', v.get('vkl'))
            if flag is not None:
                yield pref + k, bool(flag)
            yield from _vyklyuchateli_v(v, pref + k + '.')


def vyklyuchateli(root: Path = ROOT) -> dict:
    out = {}
    for maska in MASKI:
        for f in sorted(root.glob(maska)):
            d = json.loads(f.read_text(encoding='utf-8'))
            if isinstance(d, dict):
                out.update({f'{f.name}:{k}': v for k, v in _vyklyuchateli_v(d)})
    return out


def shagi(source: str, imya: str) -> set:
    """Вызовы своих функций внутри функции `imya`: `f` — объявленная в файле или взятая `from модуль import f`, `модуль.f` — своего модуля (не stdlib)."""
    tree = ast.parse(source)
    svoi = {x.name for x in tree.body if isinstance(x, (ast.FunctionDef, ast.ClassDef))}
    moduli = {}
    for x in ast.walk(tree):
        if isinstance(x, ast.Import):
            moduli.update({(a.asname or a.name): a.name for a in x.names if a.name.split('.')[0] not in sys.stdlib_module_names})
        elif isinstance(x, ast.ImportFrom) and (x.module or '').split('.')[0] not in sys.stdlib_module_names | {'shapely'}:
            svoi |= {a.asname or a.name for a in x.names}
    fn = next(x for x in tree.body if isinstance(x, ast.FunctionDef) and x.name == imya)
    out = set()
    for c in ast.walk(fn):
        if not isinstance(c, ast.Call):
            continue
        f = c.func
        if isinstance(f, ast.Name) and f.id in svoi:
            out.add(f.id)
        elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in moduli:
            out.add(f'{moduli[f.value.id]}.{f.attr}')
    return out


def v_dokumente() -> dict:
    return {f'{f}:{k}': s == 'вкл' for f, k, s in ZAPIS.findall(DOC.read_text(encoding='utf-8'))}


def prochee() -> dict:
    return json.loads(PROCHEE.read_text(encoding='utf-8'))


def test_kazhdyj_vyklyuchatel_uchten():
    est, doc, pro = vyklyuchateli(), v_dokumente(), set(prochee()['vyklyuchateli'])
    novye = sorted(set(est) - set(doc) - pro)
    assert not novye, f'новый выключатель без строки: опиши в {DOC.relative_to(ROOT)} (или, если ответ нейросети не меняет, добавь в {PROCHEE.name}): {novye}'
    assert not sorted((set(doc) | pro) - set(est)), f'записаны выключатели, которых нет в правилах: {sorted((set(doc) | pro) - set(est))}'
    assert not sorted(set(doc) & pro), 'выключатель и в документе, и в «ответ не меняет» — оставь в одном месте'


def test_sostoyanie_v_dokumente_sovpadaet():
    est, doc = vyklyuchateli(), v_dokumente()
    raznye = {k: ('вкл' if est[k] else 'выкл') for k, v in doc.items() if k in est and est[k] != v}
    assert not raznye, f'в правилах другое состояние, поправь документ: {raznye}'


def test_kazhdyj_shag_uchten():
    text, pro = DOC.read_text(encoding='utf-8'), set(prochee()['shagi'])
    nazvany = {m for _, m in MESTO.findall(text)} | set(re.findall(r'`([\w.]+)`', text))
    for put, imya in SHAGI:
        novye = sorted(s for s in shagi((ROOT / put).read_text(encoding='utf-8'), imya)
                       if s not in pro and s not in nazvany and s.split('.')[-1] not in nazvany)
        assert not novye, f'{put}:{imya} — новый шаг без строки в реестре исключений (или в {PROCHEE.name}): {novye}'


def test_mesta_v_kode_sushchestvuyut():
    mesta = MESTO.findall(DOC.read_text(encoding='utf-8'))
    assert len(mesta) >= 20
    net = [f'{p}:{s}' for p, s in mesta if not (ROOT / p).is_file() or s.split('.')[-1] not in (ROOT / p).read_text(encoding='utf-8')]
    assert not net, f'в реестре исключений названо место, которого в коде нет: {net}'


def test_pervaya_stroka_balkon_i_imena_fajlov_ne_dvoyatsya():
    stroki = [s for s in DOC.read_text(encoding='utf-8').splitlines() if s.startswith('| ')]
    assert 'балкон' in stroki[1].lower() and 'TG 3704' in stroki[1], 'первая строка таблицы — мебель на балконе (владелец TG 3704)'
    imena = [f.name for m in MASKI for f in ROOT.glob(m)]
    assert len(imena) == len(set(imena)), 'два файла правил с одним именем — в записи `файл:ключ` их не различить'


def test_storozh_lovit_novoe():
    """Отрицательный контроль: новый выключатель и новый шаг видны сторожу."""
    assert dict(_vyklyuchateli_v({'novaya_pravka': {'enabled': True}, 'ploskij': False, '_why': {'enabled': True}})) == {'novaya_pravka': True, 'ploskij': False}
    src = 'import json\nimport novyj_modul as NM\ndef svoya():\n    pass\ndef build_result():\n    json.loads("1")\n    svoya()\n    NM.popravit()\n'
    assert shagi(src, 'build_result') == {'svoya', 'novyj_modul.popravit'}
