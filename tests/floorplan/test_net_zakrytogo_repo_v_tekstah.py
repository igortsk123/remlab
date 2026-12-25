"""Z118 (решение владельца TG 5518, 25.12): закрытого репозитория нет, промпты /try лежат в репо. Тексты в `tools/floorplan/` и заглушках не должны
говорить обратное. Страж ищет по СЛОВАМ, а не по одной фразе (приёмка r7: правили один текст, два таких же остались). Описание решения —
`tools/floorplan/PRIVATE-PROMPTY.md`, оно исключено."""
import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ISKLYUCHENO = {'tools/floorplan/PRIVATE-PROMPTY.md'}
KORNI = ('tools/floorplan', 'tests/fixtures/private-stub')
# «в публичном репо», «не должно быть в репо», «в закрытом репо/репозитории», «без закрытой папки (промптов)», «клон закрытого репо»
ZAPRET = re.compile(r'в публичном репо|не должно быть в (?:публичном )?репо|в закрытом репо|закрытого репо|без закрытой папки', re.I)


def _fajly():
    out = subprocess.run(['git', '-C', str(REPO), 'ls-files', '--', *KORNI], capture_output=True, text=True, check=True).stdout.split('\n')
    return [p for p in out if p and p not in ISKLYUCHENO and p.endswith(('.py', '.md', '.txt', '.json', '.sample', '.yml'))]


def test_v_tekstah_net_zakrytogo_repo():
    plokhie = []
    for p in _fajly():
        for n, s in enumerate((REPO / p).read_text(encoding='utf-8', errors='replace').split('\n'), 1):
            if ZAPRET.search(s):
                plokhie.append('%s:%d: %s' % (p, n, s.strip()[:120]))
    assert plokhie == [], 'тексты говорят про закрытый репо / «промпты не в репо» — решение владельца TG 5518 обратное:\n' + '\n'.join(plokhie)


def test_zapret_lovit_stariy_tekst():
    for s in ('чего не должно быть в публичном репо', 'настоящие промпты лежат в закрытом репозитории'.replace('репозитории', 'репо'),
              'снимок собран без закрытой папки промптов', 'job с клоном закрытого репо'):
        assert ZAPRET.search(s), s
