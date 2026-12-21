"""Читатели a-папок сотни и фон-бандлов (Z95 п.5, директор 21.12): a-папка — снимок ПЕРВОЙ сборки, живой тур ушёл от неё (сотня: 100 из 100 расходятся). Каждый код, который
её читает, назван в `a_papki_chitateli.json` и отнесён к виду; новый читатель без записи — красный тест (иначе он молча покажет или соберёт по устаревшему)."""
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REG = json.loads((Path(__file__).with_name('a_papki_chitateli.json')).read_text(encoding='utf-8'))
# путь к a-папке: glob('a*…'), .glob("a*"), фон-бандл `bundle-*-fon.json`, ответ чтения `plan-clean` из рабочей папки задания
CHITAET = re.compile(r"""glob\(\s*['"]a\*|['"]a\*['"]|bundle-\*-fon|etazhi/run/try-\*""")


def _chitateli() -> set:
    files = subprocess.run(['git', 'ls-files', 'tools/*.py'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    out = set()
    for f in files:
        if '/tests/' in f or '/tests_' in f or Path(f).name.startswith(('test_', 'tests_')):
            continue
        txt = (ROOT / f).read_text(encoding='utf-8', errors='replace')
        if any(CHITAET.search(ln) for ln in txt.splitlines() if not ln.lstrip().startswith(('#', '"""', "'''"))):
            out.add(f)
    return out


def test_kazhdyj_chitatel_a_papok_nazvan_i_otnesen_k_vidu():
    nashli = _chitateli()
    zapisano = set(REG['files'])
    assert nashli - zapisano == set(), ('новый читатель a-папок или фон-бандла без записи в tests/floorplan/a_papki_chitateli.json: ' + ', '.join(sorted(nashli - zapisano)) +
                                        ' — a-папка устаревает; отнеси к виду (`_kak`): берёшь только неменяющееся, сверяешь с живой версией или честно показываешь «по старой сборке»')
    assert zapisano - nashli == set(), 'запись есть, читателя в коде нет (удалён/переименован): ' + ', '.join(sorted(zapisano - nashli))
    for f, z in REG['files'].items():
        assert z['kak'] in REG['_kak'] and len(z.get('pochemu', '')) > 30, f


def test_bylo_tolko_s_resheniem_direktora():
    """Вид «bylo» (читает устаревшее и показывает как есть) допустим только пока открыт п.3: не больше одной записи, и в причине названо решение."""
    bylo = [f for f, z in REG['files'].items() if z['kak'] == 'bylo']
    assert len(bylo) <= 1 and all('п.3' in REG['files'][f]['pochemu'] for f in bylo)
