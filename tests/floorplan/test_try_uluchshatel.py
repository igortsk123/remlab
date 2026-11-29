"""/try С3 улучшатель (`tools/floorplan/try_uluchshatel.py`): шаг только на «плохом» листе, агент — заглушка ($0).

Листы — из прогона проверки листа red3 (`kachestvo-lista/red3/kachestvo-red3.tsv`): плохой kazan-13365680 (под углом), граница kazan-10729389 (мелко),
хороший spb-14863832. Схемы — ответы A8 пробы 21 (`proba-perer/c8/A`): kazan-14560304 прошла проверку чертежа, kazan-10815646 — нет (Ф7).
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))

import try_uluchshatel as U  # noqa: E402

DATA = Path(__file__).resolve().parent / 'data' / 'try_uluchsh'
PLOKHOJ, GRANICA, KHOROSHIJ = DATA / 'plokhoj.jpeg', DATA / 'granica.png', DATA / 'khoroshij.jpeg'
SVG_OK = (DATA / 'shema-proshla.svg').read_text(encoding='utf-8')         # 398×418
SVG_NE = (DATA / 'shema-ne-proshla.svg').read_text(encoding='utf-8')      # 512×512


def razmer(svg: str, w0: int, h0: int, W: int, H: int) -> str:
    """Схема пробы под размер листа теста (лист больше схемы — все точки внутри)."""
    return (svg.replace('viewBox="0 0 %d %d" width="%d" height="%d"' % (w0, h0, w0, h0), 'viewBox="0 0 %d %d" width="%d" height="%d"' % (W, H, W, H))
            .replace('<rect id="fon" x="0" y="0" width="%d" height="%d"' % (w0, h0), '<rect id="fon" x="0" y="0" width="%d" height="%d"' % (W, H)))


class Agent:
    def __init__(self, svg=SVG_OK, w0=398, h0=418, raw=None, exc=None):
        self.calls, self.svg, self.w0, self.h0, self.raw, self.exc = [], svg, w0, h0, raw, exc

    def __call__(self, prompt, img):
        self.calls.append((prompt, img))
        if self.exc:
            raise self.exc
        if self.raw is not None:
            return self.raw
        import re
        m = re.search(r'viewBox="0 0 (\d+) (\d+)"', prompt)
        return 'Вот схема:\n```svg\n%s\n```' % razmer(self.svg, self.w0, self.h0, int(m.group(1)), int(m.group(2)))


def fake_png(svg, W, H, out_png, tmp_root, env=None):
    """Вместо Chrome: белая картинка W×H (сам Chrome — отдельный тест, если есть на машине)."""
    from PIL import Image
    tmp_root.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', (W, H), 'white').save(out_png)


class Posts(list):
    def __call__(self, state, why, webp):
        self.append((state, why, None if webp is None else Path(webp).name))


@pytest.fixture
def env(tmp_path):
    return {'TRIAL_ULUCHSH': 'on', 'TRY_ULUCHSH_KESH': str(tmp_path / 'kesh'), 'TRY_ULUCHSH_LOCK': str(tmp_path / 'chrome.lock')}


def go(sheet, tmp_path, env, agent, **kw):
    wd = tmp_path / ('wd-' + Path(sheet).stem)
    wd.mkdir(parents=True, exist_ok=True)
    posts = Posts()
    rec = U.uluchshit(sheet, wd, 'JOBtest_uluchsh_000001', agent=agent, post=posts, svg2png=kw.pop('svg2png', fake_png), env=env, **kw)
    return rec, wd, posts


# ── копии пробы 21 побайтно ──────────────────────────────────────────────────────────────────────────────────

def test_kopii_md5():
    assert U.md5(U.ZADANIE) == U.ZADANIE_MD5 == '67b1d30f05da26db86bab4035bf1e439'
    assert U.md5(U.STROKA) == U.STROKA_MD5 == 'e59f94e626dbfe45a809de05de09e322'
    assert U.md5(U.STANDART) == U.STANDART_MD5 == 'e319ac02904a7643bd48d17788cea4fa'


def test_zadanie_ts_kopiya_toga_zhe():
    """Текст A8 для окна владельца (`lib/trial/uluchsh-zadanie.ts`, JSON-строка — в сборку Next не попадают .md) = файл задания."""
    ts = (ROOT / 'lib' / 'trial' / 'uluchsh-zadanie.ts').read_text(encoding='utf-8')
    import re
    m = re.search(r'export const ZADANIE_A8 = (".*?");\n', ts, re.S)
    assert m, 'нет ZADANIE_A8 в uluchsh-zadanie.ts'
    assert hashlib.md5(json.loads(m.group(1)).encode('utf-8')).hexdigest() == U.ZADANIE_MD5
    assert U.ZADANIE_MD5 in ts


def test_zadanie_podstavlyaet_razmer():
    t = U.zadanie(432, 540)
    assert '{W}' not in t and '{H}' not in t and 'viewBox="0 0 432 540"' in t


# ── решение: только плохой ──────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('sheet,verdict,nuzhno', [(PLOKHOJ, 'плохой', True), (GRANICA, 'граница', False), (KHOROSHIJ, 'хороший', False)])
def test_reshenie_tri_lista(sheet, verdict, nuzhno):
    r = U.reshenie(sheet)
    assert (r['verdict'], r['nuzhno']) == (verdict, nuzhno)


def test_reshenie_ne_chitaetsya(tmp_path):
    p = tmp_path / 'x.png'
    p.write_bytes(b'not an image')
    assert U.reshenie(p)['nuzhno'] is False


@pytest.mark.parametrize('sheet', [GRANICA, KHOROSHIJ])
def test_ne_plokhoj_agent_ne_zovetsya(sheet, tmp_path, env):
    a = Agent()
    rec, wd, posts = go(sheet, tmp_path, env, a)
    assert rec['state'] is None and a.calls == [] and posts == []
    assert not (U.papka(wd) / 'shema.png').exists()
    steps = [json.loads(x) for x in U.trace_file(wd, 'JOBtest_uluchsh_000001').read_text(encoding='utf-8').splitlines()]
    assert [s['stepName'] for s in steps] == ['try_uluchsh_reshenie']


def test_plokhoj_ulucshen(tmp_path, env):
    a = Agent()
    rec, wd, posts = go(PLOKHOJ, tmp_path, env, a)
    assert rec['state'] == 'ok' and rec['why'] is None and len(a.calls) == 1, rec
    prompt, img = a.calls[0]
    assert 'viewBox="0 0 432 540"' in prompt and img[:2] == b'\xff\xd8'
    d = U.papka(wd)
    for n in ('shema.png', 'shema.svg', 'uluchsh.webp', 'zadanie.txt', 'uluchsh.json'):
        assert (d / n).is_file(), n
    assert not (d / 'tmp').exists() or not any((d / 'tmp').iterdir())
    from PIL import Image
    assert Image.open(d / 'shema.png').size == (432, 540)
    assert (d / 'uluchsh.webp').read_bytes()[8:12] == b'WEBP'
    assert posts == [('wait', None, None), ('ok', None, 'uluchsh.webp')]
    steps = [json.loads(x) for x in U.trace_file(wd, 'JOBtest_uluchsh_000001').read_text(encoding='utf-8').splitlines()]
    assert [s['stepName'] for s in steps] == ['try_uluchsh_reshenie', 'try_uluchshatel']
    assert steps[1]['status'] == 'ok' and steps[1]['costUsd'] == 0.0 and steps[1]['promptText'].startswith('Нарисуй план')


def test_vyklyuchatel_vykl(tmp_path, env):
    a = Agent()
    rec, wd, posts = go(PLOKHOJ, tmp_path, {**env, 'TRIAL_ULUCHSH': 'off'}, a)
    assert rec['state'] == 'off' and a.calls == [] and posts == [('off', None, None)]
    assert U.vklyuchen({}) is False                       # по умолчанию выключен (директор 29.11)


def test_chertezh_ne_proshel(tmp_path, env):
    rec, wd, posts = go(PLOKHOJ, tmp_path, env, Agent(svg=SVG_NE, w0=512, h0=512))
    # 512×512 больше листа 432×540 по ширине → либо Ф-граница, либо Ф7; важно: fail/chertezh, причина словами
    assert rec['state'] == 'fail' and rec['why'] == 'chertezh' and rec['text'], rec
    assert posts[-1][:2] == ('fail', 'chertezh')


@pytest.mark.parametrize('raw,why', [
    ('нет схемы', 'oshibka'),
    ('<!DOCTYPE svg [<!ENTITY x "y">]><svg xmlns="http://www.w3.org/2000/svg">&x;</svg>', 'chertezh'),
    ('<svg>' + 'a' * (U.SVG_MAX + 1) + '</svg>', 'chertezh'),
])
def test_plokhoj_otvet(raw, why, tmp_path, env):
    rec, wd, posts = go(PLOKHOJ, tmp_path, env, Agent(raw=raw))
    assert (rec['state'], rec['why']) == ('fail', why), rec
    assert not (U.papka(wd) / 'shema.png').exists()


def test_agent_sboj_i_limit(tmp_path, env):
    rec, _, _ = go(PLOKHOJ, tmp_path, env, Agent(exc=U.Otkaz('limit', 'лимит подписки: 5h')))
    assert (rec['state'], rec['why']) == ('fail', 'limit')
    rec, _, _ = go(PLOKHOJ, tmp_path / 'b', env, Agent(exc=U.Otkaz('oshibka', 'агент: сбой')))
    assert (rec['state'], rec['why']) == ('fail', 'oshibka')


def test_kesh_po_kartinke(tmp_path, env):
    a = Agent()
    go(PLOKHOJ, tmp_path, env, a)
    rec2, wd2, posts2 = go(PLOKHOJ, tmp_path / 'vtoroj', env, a)
    assert len(a.calls) == 1 and rec2['state'] == 'ok' and rec2['kesh'] is True
    assert (U.papka(wd2) / 'shema.png').is_file() and posts2 == [('ok', None, 'uluchsh.webp')]


def test_sboj_ne_kesh(tmp_path, env):
    a = Agent(exc=U.Otkaz('oshibka', 'x'))
    go(PLOKHOJ, tmp_path, env, a)
    go(PLOKHOJ, tmp_path / 'vtoroj', env, a)
    assert len(a.calls) == 2


def test_potolok_sutok(tmp_path, env):
    runs = tmp_path / 'runs'
    runs.mkdir()
    import time
    now = time.time()
    (runs / 'etazhi-runs.jsonl').write_text(''.join(json.dumps({'t': now, 'job': 'j%d' % i}) + '\n' for i in range(100)), encoding='utf-8')
    a = Agent()
    rec, _, posts = go(PLOKHOJ, tmp_path, env, a, runs_base=runs, numbers=lambda: (10, 0, 10, 0))
    assert (rec['state'], rec['why']) == ('fail', 'potolok') and a.calls == [] and posts == [('fail', 'potolok', None)]


def test_progon_v_potolok_otdelnoj_strokoj(tmp_path, env):
    runs = tmp_path / 'runs'
    go(PLOKHOJ, tmp_path, env, Agent(), runs_base=runs, numbers=lambda: (10, 0, 10, 0))
    rows = [json.loads(x) for x in (runs / 'etazhi-runs.jsonl').read_text(encoding='utf-8').splitlines()]
    assert len(rows) == 1 and rows[0]['shag'] == 'uluchsh' and rows[0]['job'] == 'JOBtest_uluchsh_000001'


def test_pyatichasovoe_okno(tmp_path, env):
    import time
    a = Agent()
    rec, _, _ = go(PLOKHOJ, tmp_path, env, a, runs_base=tmp_path / 'runs', numbers=lambda: (90, int(time.time()) + 3600, 10, 0))
    assert (rec['state'], rec['why']) == ('fail', 'limit') and a.calls == []


# ── чтение: ждать не дольше 3 мин ─────────────────────────────────────────────────────────────────────────────

def test_dlya_chteniya(tmp_path, env):
    wd = tmp_path / 'wd'
    assert U.dlya_chteniya(wd, 1000.0, now=1010.0)['zhdat'] is True                     # шаг ещё не записал итог
    assert U.dlya_chteniya(wd, 1000.0, now=1000.0 + U.WAIT_MAX_S + 1)['why'] == 'vremya'
    rec, wd, _ = go(PLOKHOJ, tmp_path, env, Agent())
    r = U.dlya_chteniya(wd, 0.0, now=1.0)
    assert r['shema'].endswith('shema.png') and r['stroka'] == str(U.STROKA) and r['zhdat'] is False
    rec, wd2, _ = go(KHOROSHIJ, tmp_path, env, Agent())
    assert U.dlya_chteniya(wd2, 0.0, now=1.0) == {'shema': None, 'stroka': None, 'zhdat': False, 'why': None}
    rec, wd3, _ = go(PLOKHOJ, tmp_path / 'c', {**env, 'TRIAL_ULUCHSH': 'off'}, Agent())
    assert U.dlya_chteniya(wd3, 0.0, now=1.0)['shema'] is None


# ── Chrome: безопасность и чистка ─────────────────────────────────────────────────────────────────────────────

def test_chrome_bez_dostupa_k_fajlam(tmp_path):
    cmd = U.chrome_cmd('/usr/bin/google-chrome', tmp_path / 'p', tmp_path / 'x.html', tmp_path / 'x.png', 10, 20)
    assert not any('allow-file-access' in c for c in cmd)
    assert '--user-data-dir=' + str(tmp_path / 'p') in cmd and '--window-size=10,20' in cmd
    html = U.html_dlya('<svg xmlns="http://www.w3.org/2000/svg"/>', 10, 20)
    assert 'data:image/svg+xml;base64,' in html and '<svg' not in html


def test_chrome_vremennaya_papka_udalyaetsya(tmp_path):
    from PIL import Image

    def run(cmd, **kw):
        png = Path([c for c in cmd if c.startswith('--screenshot=')][0].split('=', 1)[1])
        Image.new('RGB', (40, 30), 'white').save(png)
        prof = Path([c for c in cmd if c.startswith('--user-data-dir=')][0].split('=', 1)[1])
        prof.mkdir(parents=True)
        (prof / 'Cookies').write_text('x')
        return type('P', (), {'returncode': 0})()
    out = tmp_path / 'out.png'
    U.svg_v_png('<svg/>', 40, 30, out, tmp_path / 'tmp', env={'TRY_ULUCHSH_LOCK': str(tmp_path / 'l')}, run=run)
    assert out.is_file() and list((tmp_path / 'tmp').iterdir()) == []


def test_chrome_razmer_ne_tot(tmp_path):
    from PIL import Image

    def run(cmd, **kw):
        png = Path([c for c in cmd if c.startswith('--screenshot=')][0].split('=', 1)[1])
        Image.new('RGB', (41, 30), 'white').save(png)
        return type('P', (), {'returncode': 0})()
    with pytest.raises(U.Otkaz) as e:
        U.svg_v_png('<svg/>', 40, 30, tmp_path / 'o.png', tmp_path / 'tmp', env={'TRY_ULUCHSH_LOCK': str(tmp_path / 'l')}, run=run)
    assert e.value.why == 'oshibka' and list((tmp_path / 'tmp').iterdir()) == []


@pytest.mark.skipif(not shutil.which('google-chrome') and not Path(U.CHROME_DEFAULT).exists(), reason='нет Chrome на машине (в CI — заглушка выше)')
def test_chrome_nastoyashchij(tmp_path):
    out = tmp_path / 'o.png'
    U.svg_v_png(SVG_OK, 398, 418, out, tmp_path / 'tmp', env={'TRY_ULUCHSH_LOCK': str(tmp_path / 'l')})
    from PIL import Image
    im = Image.open(out).convert('L')
    assert im.size == (398, 418)
    assert im.getextrema()[0] < 50 and im.getpixel((5, 5)) > 240        # чёрные стены есть, фон белый
    assert list((tmp_path / 'tmp').iterdir()) == []
