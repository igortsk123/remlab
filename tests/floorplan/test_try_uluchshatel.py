"""/try С3 улучшатель (`tools/floorplan/try_uluchshatel.py`): шаг только на «плохом» листе, агент — заглушка ($0).

Листы — из прогона проверки листа red3 (`kachestvo-lista/red3/kachestvo-red3.tsv`): плохой kazan-13365680 (под углом), граница kazan-10729389 (мелко),
хороший spb-14863832. Схемы — ответы A8 пробы 21 (`proba-perer/c8/A`): kazan-14560304 прошла проверку чертежа, kazan-10815646 — нет (Ф7).
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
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
    assert U.VERSIYA == 'A9f'                                                                            # по умолчанию A9f (решение директора 29.11, мерка на 20 листах)
    assert U.md5(U.ZADANIE) == U.ZADANIE_MD5 == 'ed5492ed417c5c73200602b9600eac17'                      # задание A9f (A9d + одна фраза: вход наружу, TG 4254) — дословно
    assert U.md5(U.ZADANIYA['A9c'][0]) == U.ZADANIYA['A9c'][1] == '432cce77448083a5d1a0201dc73f2cde'    # A9c — доступно по --versiya, для мерок
    assert U.md5(U.ZADANIYA['A8'][0]) == U.ZADANIYA['A8'][1] == '67b1d30f05da26db86bab4035bf1e439'      # A8 — только для мерки A8 против A9c
    assert U.md5(U.STROKA) == U.STROKA_MD5 == 'a02a78301192e2c0a85c82de943ecaf4'                        # строка Б — STROKA-B3 (ответ 98)
    assert U.md5(U.STANDART) == U.STANDART_MD5 == 'e319ac02904a7643bd48d17788cea4fa'


def test_zadanie_ts_kopiya_toga_zhe():
    """Текст задания для окна владельца (`lib/trial/uluchsh-zadanie.ts`, JSON-строка — в сборку Next не попадают .md) = файл активной версии."""
    ts = (ROOT / 'lib' / 'trial' / 'uluchsh-zadanie.ts').read_text(encoding='utf-8')
    import re
    m = re.search(r'export const ZADANIE = (".*?");\n', ts, re.S)
    assert m, 'нет ZADANIE в uluchsh-zadanie.ts'
    assert hashlib.md5(json.loads(m.group(1)).encode('utf-8')).hexdigest() == U.ZADANIE_MD5
    assert 'export const ZADANIE_MD5 = "%s"' % U.ZADANIE_MD5 in ts and 'export const ZADANIE_VERSIYA = "%s"' % U.VERSIYA in ts


def test_zadanie_podstavlyaet_razmer():
    t = U.zadanie(432, 540)
    assert '{W}' not in t and '{H}' not in t and 'viewBox="0 0 432 540"' in t


def test_zadanie_versii_i_ploshchad():
    """A9c — про толщину стен одним правилом; A8 — прежний. Площадь — строкой в самом конце, нет площади — строки нет."""
    a9, a8 = U.zadanie(432, 540), U.zadanie(432, 540, 'A8')
    assert 'Толщин стен на плане одна, самое большее две' in a9 and 'Толщин стен на плане' not in a8
    assert 'Общая площадь квартиры:' not in a9 and not a9.rstrip().endswith('м²')                # без площади — строки нет
    z = U.zadanie(432, 540, ploshchad=62.6)
    assert z.rstrip('\n').endswith('\n\nОбщая площадь квартиры: 62,6 м²') and z.startswith(a9.split('\n')[0])
    assert U.zadanie(432, 540, ploshchad=54.0).rstrip('\n').endswith('Общая площадь квартиры: 54 м²')
    with pytest.raises(KeyError):
        U.zadanie(432, 540, 'A9b')


def test_ploshchad_iz_obyavleniya_tem_zhe_razborom_chto_p4():
    """Свой разбор не пишем: `try_ploshchad.ploshchad_p4` (поле «общая» выжимки объявления Этажей); нет объявления/числа — None."""
    ob = 'комнат 2; общая 62,6 м²; жилая 40 м²; кухня 9 м²'
    r = U.ploshchad_obyavleniya(ob)
    assert r['m2'] == 62.6 and r['istochnik']
    assert U.stroka_ploshchadi(62.6) == 'Общая площадь квартиры: 62,6 м²'
    assert U.ploshchad_obyavleniya('')['m2'] is None and U.ploshchad_obyavleniya('no listing text was provided')['m2'] is None
    assert U.ploshchad_obyavleniya('общая 3 м²')['m2'] is None                          # вне 10…5000 — не площадь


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


def test_versiya_zadaniya_v_zapisi_shagov_i_ploshchad_v_vyzove(tmp_path, env):
    """Ответы A8 и A9c различаются по записи шагов (promptVersion/params) и по итогу; площадь из объявления — в конце задания, что видит агент."""
    a = Agent()
    rec, wd, _ = go(PLOKHOJ, tmp_path, env, a, obyavlenie='комнат 2; общая 62,6 м²; жилая 40 м²')
    assert rec['zadanie_versiya'] == 'A9f' and rec['zadanie_md5'] == U.ZADANIE_MD5 == 'ed5492ed417c5c73200602b9600eac17' and rec['ploshchad']['m2'] == 62.6   # по умолчанию A9f
    assert a.calls[0][0].rstrip('\n').endswith('Общая площадь квартиры: 62,6 м²')
    assert (U.papka(wd) / 'zadanie.txt').read_text(encoding='utf-8') == a.calls[0][0]
    st = [json.loads(x) for x in U.trace_file(wd, 'JOBtest_uluchsh_000001').read_text(encoding='utf-8').splitlines()][1]
    assert st['promptVersion'] == 'A9f md5 ed5492ed' and st['params']['zadanie'] == 'A9f' and st['params']['ploshchad_m2'] == 62.6
    assert 'Толщин стен на плане одна' in st['promptText']
    a8 = Agent()
    rec8, wd8, _ = go(PLOKHOJ, tmp_path / 'a8', env, a8, versiya='A8')
    st8 = [json.loads(x) for x in U.trace_file(wd8, 'JOBtest_uluchsh_000001').read_text(encoding='utf-8').splitlines()][1]
    assert st8['promptVersion'] == 'A8 md5 67b1d30f' and rec8['zadanie_versiya'] == 'A8' and rec8['ploshchad']['m2'] is None
    assert 'Общая площадь квартиры:' not in a8.calls[0][0] and 'Толщин стен на плане' not in a8.calls[0][0]
    assert len(a.calls) == 1 and len(a8.calls) == 1                     # общий кэш (путь KESH один): версия и площадь — в ключе, A8 не берёт ответ A9c


def test_kesh_uchityvaet_versiyu_i_ploshchad(tmp_path, env):
    a = Agent()
    go(PLOKHOJ, tmp_path, env, a, obyavlenie='общая 62,6 м²')
    rec, _, _ = go(PLOKHOJ, tmp_path / 'b', env, a, obyavlenie='общая 62,6 м²')
    assert rec['kesh'] is True and len(a.calls) == 1                    # то же самое — из кэша
    rec, _, _ = go(PLOKHOJ, tmp_path / 'c', env, a, obyavlenie='общая 70 м²')
    assert rec['kesh'] is False and len(a.calls) == 2                   # другая площадь — другое задание
    rec, _, _ = go(PLOKHOJ, tmp_path / 'd', env, a, versiya='A8')
    assert rec['kesh'] is False and len(a.calls) == 3                   # другая версия — другой ответ


# ── A9c: пустая подпись помещения (data-tip, data-x, data-y) проходит проверку чертежа ───────────────────────

PUSTAYA = '<g class="pomeshchenie" data-nomer="" data-ploshchad="" data-ot-ruki="net" data-tip="%s" data-x="%s" data-y="%s"/>'
PERVAYA = '<g class="pomeshchenie" data-nomer="" data-ploshchad="6.43" data-ot-ruki="net"><text x="190" y="130" font-size="9">Площадь 6.43 м²</text></g>'


def _proverit(tmp_path, svg):
    p = tmp_path / 'shema.svg'
    p.write_text(svg, encoding='utf-8')
    return U.proverka_chertezha(p, 398, 418), p


def test_pustoe_pomeshchenie_prohodit(tmp_path):
    assert PERVAYA in SVG_OK
    r0, _ = _proverit(tmp_path, SVG_OK)
    assert r0['proshla'] and r0['info']['пустых_помещений'] == 0
    svg = SVG_OK.replace(PERVAYA, PUSTAYA % ('komnata', 190, 125))
    r, p = _proverit(tmp_path, svg)
    assert r['proshla'], r['prichiny']
    assert r['info']['пустых_помещений'] == 1
    assert p.read_text(encoding='utf-8') == svg                         # файл схемы не меняется — проверка идёт по копии
    assert not list(tmp_path.glob('*.proverka*'))
    for tip in U.TIPY:
        assert _proverit(tmp_path, SVG_OK.replace(PERVAYA, PUSTAYA % (tip, 190, 125)))[0]['proshla'], tip


@pytest.mark.parametrize('pustaya', [PUSTAYA % ('divan', 190, 125),                 # тип не из списка
                                     PUSTAYA % ('komnata', 999, 125),               # точка вне листа
                                     PUSTAYA % ('komnata', 'x', 125),               # точка не число
                                     PUSTAYA.replace(' data-x="%s" data-y="%s"', '') % 'komnata',   # нет точки
                                     PUSTAYA.replace('data-tip="%s"', '') .replace('%s', '190', 1).replace('%s', '125', 1)])    # нет типа
def test_pustoe_pomeshchenie_s_dyrkoj_ne_prohodit(tmp_path, pustaya):
    r, _ = _proverit(tmp_path, SVG_OK.replace(PERVAYA, pustaya))
    assert not r['proshla'] and any(x.startswith('Ф7') for x in r['prichiny']), r


def test_pustoe_pomeshchenie_s_ploshchadyu_ne_prohodit(tmp_path):
    """Пустая группа с data-ploshchad — нарушение формата (площадь без строки «Площадь», Ф9/Ф7): не маскируем."""
    bad = PUSTAYA.replace('data-ploshchad=""', 'data-ploshchad="5,0"') % ('komnata', 190, 125)
    assert not _proverit(tmp_path, SVG_OK.replace(PERVAYA, bad))[0]['proshla']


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


def _pod_bwrap() -> bool:
    try:
        return 'bwrap' in Path('/proc/self/attr/current').read_text(encoding='utf-8')
    except OSError:
        return False


@pytest.mark.skipif(not shutil.which('google-chrome') and not Path(U.CHROME_DEFAULT).exists(), reason='нет Chrome на машине (в CI — заглушка выше)')
def test_chrome_nastoyashchij(tmp_path):
    out = tmp_path / 'o.png'

    def run(cmd, **kw):
        # Проверки перед пушем идут в bwrap (диски /mnt спрятаны). Там Ubuntu (AppArmor unpriv_bwrap) не даёт Chrome собрать свою
        # песочницу, и он падает с rc=-6 ещё до работы. Только в этом случае и только в тесте — без неё; картинка своя, из репозитория.
        if _pod_bwrap():
            cmd = cmd[:1] + ['--no-sandbox'] + cmd[1:]
        return subprocess.run(cmd, **kw)

    U.svg_v_png(SVG_OK, 398, 418, out, tmp_path / 'tmp', env={'TRY_ULUCHSH_LOCK': str(tmp_path / 'l')}, run=run)
    from PIL import Image
    im = Image.open(out).convert('L')
    assert im.size == (398, 418)
    assert im.getextrema()[0] < 50 and im.getpixel((5, 5)) > 240        # чёрные стены есть, фон белый
    assert list((tmp_path / 'tmp').iterdir()) == []


# ── часть 2: фоновый процесс `job` и копия в фактуру ─────────────────────────────────────────────────────

def _job(tmp_path, env, monkeypatch, agent, **kw):
    wd = tmp_path / "wd"
    wd.mkdir()
    calls = []
    monkeypatch.setattr(U, "agent_opus", lambda snap_dir, effort=U.EFFORT: agent)
    monkeypatch.setattr(U, "svg_v_png", fake_png)
    rec = U.job(wd, "JOBtest_uluchsh_000001", PLOKHOJ, tmp_path / "snap", env={**env, "TRIAL_FAKTURA_DIR": str(tmp_path / "fakt")},
                post_json=lambda path, body: calls.append((path, body["state"], body.get("why"), "webp" in body)) or 200, **kw)
    return rec, wd, calls


def test_job_shlet_sostoyaniya_i_kladet_v_fakturu(tmp_path, env, monkeypatch):
    rec, wd, calls = _job(tmp_path, env, monkeypatch, Agent())
    assert rec["state"] == "ok" and rec["zadanie_versiya"] == "A9f"
    assert calls == [("/api/trial/worker/JOBtest_uluchsh_000001/uluchsh", "wait", None, False), ("/api/trial/worker/JOBtest_uluchsh_000001/uluchsh", "ok", None, True)]
    f = tmp_path / "fakt" / "JOBtest_uluchsh_000001" / "uluchsh"
    assert {p.name for p in f.iterdir()} == {"uluchsh.json", "zadanie.txt", "shema.svg", "uluchsh.webp"}     # агент разбора комментариев увидит улучшенное и задание
    assert json.loads((f / "uluchsh.json").read_text(encoding="utf-8"))["state"] == "ok"


def test_job_sboj_koda_ne_derzhit_chtenie(tmp_path, env, monkeypatch):
    """Любой сбой внутри процесса — итог fail/oshibka в файле и на сервере: чтение не ждёт 3 минуты зря."""
    def boom(prompt, img):
        raise RuntimeError("сломалось")
    rec, wd, calls = _job(tmp_path, env, monkeypatch, boom)
    assert rec["state"] == "fail" and rec["why"] == "oshibka" and "RuntimeError" in rec["text"]
    assert json.loads((U.papka(wd) / "uluchsh.json").read_text(encoding="utf-8"))["state"] == "fail" and calls[-1][1:3] == ("fail", "oshibka")


def test_job_ne_plohoj_list_ne_v_fakturu(tmp_path, env, monkeypatch):
    wd = tmp_path / "wd"
    wd.mkdir()
    rec = U.job(wd, "JOBtest_uluchsh_000001", KHOROSHIJ, tmp_path / "snap", env={**env, "TRIAL_FAKTURA_DIR": str(tmp_path / "fakt")}, post_json=lambda *a: pytest.fail("не плохой — на сервер не шлём"))
    assert rec["state"] is None and not (tmp_path / "fakt").exists()


def test_v_fakturu_ne_pishet_po_chuzhomu_id(tmp_path):
    d = tmp_path / "u"
    d.mkdir()
    (d / "uluchsh.json").write_text("{}")
    U.v_fakturu(d, "../../etc", {"TRIAL_FAKTURA_DIR": str(tmp_path / "fakt")})
    assert not (tmp_path / "fakt").exists()


# ── ворота совмещения (ответ 103 § 4) и задание A9d (ответ 106 § 2.3): синтетика, листов и агента нет ────────────────────────────────────────────

def _cv():
    cv2 = pytest.importorskip('cv2')
    return cv2, pytest.importorskip('numpy')


def _lines_plan(variant=0):
    """(лист, схема): лист — серый фон 245, стены 8 точек, мелкие «подписи»; схема — те же стены чистыми линиями на белом, без подписей. variant 1 — другая планировка."""
    cv2, np = _cv()
    H, W = 960, 1400
    walls = [((150, 110), (1250, 110)), ((1250, 110), (1250, 850)), ((1250, 850), (150, 850)), ((150, 850), (150, 110))]
    inner = [((520, 110), (520, 520)), ((150, 520), (900, 520)), ((900, 110), (900, 850)), ((520, 520), (520, 850)), ((900, 600), (1250, 600))]
    if variant == 1:
        inner = [((400, 110), (400, 700)), ((400, 300), (1250, 300)), ((800, 300), (800, 850)), ((150, 700), (800, 700)), ((1000, 300), (1000, 600))]
    sheet = np.full((H, W, 3), 245, np.uint8)
    schema = np.full((H, W, 3), 255, np.uint8)
    for p, q in walls + inner:
        cv2.line(sheet, p, q, (30, 30, 30), 8)
        cv2.line(schema, p, q, (0, 0, 0), 6)
    for i, (cx, cy) in enumerate([(200, 260), (580, 260), (950, 200), (200, 680), (580, 680), (960, 700)]):
        cv2.putText(sheet, '%.1f m2' % (10 + i * 1.7), (cx, cy), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (30, 30, 30), 2)
    return sheet, schema


def _save(tmp_path, name, img):
    cv2, _ = _cv()
    p = tmp_path / name
    cv2.imwrite(str(p), img)
    return p


def _shift(img, dx, dy, deg=0.0):
    cv2, np = _cv()
    h, w = img.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), deg, 1.0)
    M[0, 2] += dx
    M[1, 2] += dy
    return cv2.warpAffine(img, M, (w, h), flags=cv2.INTER_LINEAR, borderValue=(255, 255, 255))


def test_sovm_ishodnik_protiv_sebya(tmp_path):
    sheet, schema = _lines_plan()
    r = U.sovmeshchenie(_save(tmp_path, 'l.png', sheet), _save(tmp_path, 's.png', schema))
    assert r['legla'] is True and r['pokrytie'] >= 0.99 and r['lishnee'] <= 0.01, r
    assert abs(r['povorot_grad']) < 0.5 and 0.99 <= r['masshtab'] <= 1.01 and r['sdvig'] < 0.005


def test_sovm_ves_u_kak_est_ecc_tolko_dovodit(tmp_path):
    """Схему рисуют в размере листа: ровная схема принимается «как есть» (без ECC); сдвинутая в пределах — берётся результат ECC (коррекция по мерке 29.11)."""
    sheet, schema = _lines_plan()
    lp = _save(tmp_path, 'l.png', sheet)
    assert U.sovmeshchenie(lp, _save(tmp_path, 's0.png', schema))['sovmeshcheno'] == 'как есть'
    assert U.sovmeshchenie(lp, _save(tmp_path, 's1.png', _shift(schema, 20, -14, 1.0)))['sovmeshcheno'] == 'ECC'


def test_po_umolchaniyu_A9d_v_itoge_i_klyuche_kesha_A9c_po_versiya(tmp_path, env):
    """По умолчанию задание A9d (md5 6936f23d) — в итоге, в записи шагов и в ключе кэша; A9c и A8 остаются по `versiya` (для мерок) и получают свой ключ кэша."""
    assert U.VERSIYA == 'A9f' and U.ZADANIE_MD5 == 'ed5492ed417c5c73200602b9600eac17' and sorted(U.ZADANIYA) == ['A8', 'A9c', 'A9d', 'A9e', 'A9f']
    a = Agent()
    rec, wd, _ = go(PLOKHOJ, tmp_path, env, a)
    assert rec['zadanie_versiya'] == 'A9f' and rec['zadanie_md5'] == 'ed5492ed417c5c73200602b9600eac17'
    assert json.loads((U.papka(wd) / 'uluchsh.json').read_text(encoding='utf-8'))['zadanie_md5'] == 'ed5492ed417c5c73200602b9600eac17'
    assert 'data-znak="net"' in a.calls[0][0] and 'как сказано в «Двери»' in a.calls[0][0]                       # агенту ушёл текст A9f (обе вставки A9d + вход наружу)
    rec, _, _ = go(PLOKHOJ, tmp_path / 'b', env, a)
    assert rec['kesh'] is True and len(a.calls) == 1                                                             # тот же ключ — из кэша
    rec9c, _, _ = go(PLOKHOJ, tmp_path / 'c', env, a, versiya='A9c')
    assert rec9c['kesh'] is False and len(a.calls) == 2 and rec9c['zadanie_md5'] == '432cce77448083a5d1a0201dc73f2cde'   # A9c — другой ключ, свой ответ
    assert 'как сказано в «Двери»' not in a.calls[1][0]


def test_sovm_sdvig_v_predelah_sovmeshchaetsya(tmp_path):
    sheet, schema = _lines_plan()
    r = U.sovmeshchenie(_save(tmp_path, 'l.png', sheet), _save(tmp_path, 's.png', _shift(schema, 20, -14, 1.0)))          # ≈ 1,7 % стороны, 1°
    assert r['legla'] is True and r['pokrytie'] >= 0.99 and r['lishnee'] <= 0.01, r                                      # после совмещения — как исходник против себя
    assert 0.005 < r['sdvig'] <= 0.02


def test_sovm_sdvig_5_procentov_predel_i_bez_predela(tmp_path):
    """5 % стороны больше предела 2 % (ответ 103 § 3): с правилами из файла — «не легла: сдвиг»; ECC при этом совмещает — с поднятым пределом числа как у исходника."""
    sheet, schema = _lines_plan()
    lp, sp = _save(tmp_path, 'l.png', sheet), _save(tmp_path, 's.png', _shift(schema, 70, 0))                          # 70 из 1400 = 5 %
    r = U.sovmeshchenie(lp, sp)
    assert r['legla'] is False and 'сдвиг' in r['prichina'], r
    wide = {**U.pravila_sovm(), 'sdvig_max': 0.08}
    r2 = U.sovmeshchenie(lp, sp, wide)
    assert r2['legla'] is True and r2['pokrytie'] >= 0.99 and r2['lishnee'] <= 0.01 and 0.04 < r2['sdvig'] < 0.06, r2


def test_sovm_povorot_bolshe_3_gradusov_ne_legla(tmp_path):
    sheet, schema = _lines_plan()
    r = U.sovmeshchenie(_save(tmp_path, 'l.png', sheet), _save(tmp_path, 's.png', _shift(schema, 0, 0, 7.0)))
    assert r['legla'] is False and ('поворот' in r['prichina'] or 'схема закрывает' in r['prichina']), r


def test_sovm_shema_drugogo_lista_otkaz(tmp_path):
    sheet, _ = _lines_plan(0)
    _, other = _lines_plan(1)
    r = U.sovmeshchenie(_save(tmp_path, 'l.png', sheet), _save(tmp_path, 's.png', other))
    assert r['legla'] is False and r['prichina'], r


def test_sovm_vydumannye_linii_lishnee(tmp_path):
    cv2, _ = _cv()
    sheet, schema = _lines_plan()
    for y in (170, 240, 330, 420, 480, 560, 640, 720, 790):                                                           # много чужих стен — нет на листе
        cv2.line(schema, (170, y), (1230, y + 25), (0, 0, 0), 6)
    r = U.sovmeshchenie(_save(tmp_path, 'l.png', sheet), _save(tmp_path, 's.png', schema))
    assert r['legla'] is False and r['lishnee'] > U.pravila_sovm()['L'] and 'без чернил' in r['prichina'], r


def test_sovm_pustaya_shema_i_net_kartinki(tmp_path):
    cv2, np = _cv()
    sheet, _ = _lines_plan()
    lp = _save(tmp_path, 'l.png', sheet)
    r = U.sovmeshchenie(lp, _save(tmp_path, 's.png', np.full(sheet.shape, 255, np.uint8)))
    assert r['legla'] is False and 'нет линий' in r['prichina']
    assert U.sovmeshchenie(lp, tmp_path / 'net.png')['legla'] is False


def test_sovm_P_i_L_iz_pravil_a_ne_iz_koda(tmp_path):
    sheet, schema = _lines_plan()
    lp, sp = _save(tmp_path, 'l.png', sheet), _save(tmp_path, 's.png', schema)
    base = U.pravila_sovm()
    assert U.sovmeshchenie(lp, sp, {**base, 'P': 1.01})['legla'] is False                                              # P выше возможного — отказ только из-за правила
    assert U.sovmeshchenie(lp, sp, {**base, 'L': -0.01})['legla'] is False
    assert U.sovmeshchenie(lp, sp, {**base, 'P': 0.0, 'L': 1.0})['legla'] is True


def test_sovm_pravila_v_repo_vyklyucheny_i_s_pochemu():
    R = U.pravila_sovm()
    assert R['enabled'] is False and U.sovm_vklyuchen(R) is False and 0 < R['P'] < 1 and 0 < R['L'] < 1
    assert R['_why_enabled'] and R['_why_P'] and R['_why_L'] and R['_why_predely'] and R['_why_ecc']                    # каждое число — с «почему»
    assert (R['povorot_max_grad'], R['masshtab_min'], R['masshtab_max'], R['sdvig_max'], R['ecc_shagov'], R['ecc_dopusk']) == (3.0, 0.95, 1.05, 0.02, 150, 1e-05)


def _wall_png(sheet, wall_only=True):
    """Вместо Chrome: схема = стены самого листа чёрным по белому (идеальная перерисовка) — для проверки включённых ворот на настоящем листе."""
    def f(svg, W, H, out_png, tmp_root, env=None):
        cv2, np = _cv()
        g = cv2.cvtColor(cv2.imread(str(sheet), cv2.IMREAD_COLOR), cv2.COLOR_BGR2GRAY)
        _, wall = U._chernila_lista(g, max(g.shape), U.pravila_sovm())
        tmp_root.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(out_png), (255 * (1 - wall)).astype(np.uint8))
    return f


def test_vorota_vkl_ne_legla_fail_chertezh_chitatel_tolko_ishodnik(tmp_path, env):
    on = {**U.pravila_sovm(), 'enabled': True}
    rec, wd, posts = go(PLOKHOJ, tmp_path, env, Agent(), sovm=on)                                                   # fake_png — белая картинка: линий нет → не легла
    assert rec['state'] == 'fail' and rec['why'] == 'chertezh' and rec['text'].startswith('схема не совпала с вашим планом — строим по исходнику')
    assert rec['sovmeshchenie']['legla'] is False and 'нет линий' in rec['sovmeshchenie']['prichina']
    assert posts[-1][:2] == ('fail', 'chertezh')
    r = U.dlya_chteniya(wd, 0.0, now=1.0)
    assert r['shema'] is None and r['why'] == 'chertezh' and r['zhdat'] is False                                    # читателю — только исходник


def test_vorota_vkl_legla_ulucshenie_ok_i_chisla_v_zapisi(tmp_path, env):
    on = {**U.pravila_sovm(), 'enabled': True}
    rec, wd, posts = go(PLOKHOJ, tmp_path, env, Agent(), sovm=on, svg2png=_wall_png(PLOKHOJ))
    assert rec['state'] == 'ok' and rec['sovmeshchenie']['legla'] is True and rec['sovmeshchenie']['pokrytie'] >= 0.9, rec.get('sovmeshchenie')
    steps = [json.loads(x) for x in U.trace_file(wd, 'JOBtest_uluchsh_000001').read_text(encoding='utf-8').splitlines()]
    assert any('sovmeshchenie' in (s.get('params') or {}) for s in steps)                                         # числа ворот — в записи шагов


def test_vorota_vykl_pobajtno_kak_ranshe(tmp_path, env):
    off = {**U.pravila_sovm(), 'enabled': False}
    rec, wd, posts = go(PLOKHOJ, tmp_path, env, Agent(), sovm=off)
    assert rec['state'] == 'ok' and 'sovmeshchenie' not in rec
    steps = [json.loads(x) for x in U.trace_file(wd, 'JOBtest_uluchsh_000001').read_text(encoding='utf-8').splitlines()]
    assert not any('sovmeshchenie' in (s.get('params') or {}) for s in steps)
    assert 'sovmeshchenie' not in json.loads((wd / 'etazhi' / 'uluchsh' / 'uluchsh.json').read_text(encoding='utf-8'))


def test_vorota_kesh_ne_smeshivaet_vkl_i_vykl(tmp_path, env):
    on = {**U.pravila_sovm(), 'enabled': True}
    off = {**U.pravila_sovm(), 'enabled': False}
    a = Agent()
    r1, _, _ = go(PLOKHOJ, tmp_path / 'a', env, a, sovm=off)
    r2, _, _ = go(PLOKHOJ, tmp_path / 'b', env, a, sovm=on)                                                          # тот же лист, ворота включили — не из кэша «выкл»
    assert r1['kesh'] is False and r2['kesh'] is False and len(a.calls) == 2


def test_zadanie_A9d_dve_vstavki_A9c_ne_tronut():
    a9c, a9d = U.ZADANIYA['A9c'], U.ZADANIYA['A9d']
    assert U.md5(a9c[0]) == a9c[1] == '432cce77448083a5d1a0201dc73f2cde' and U.md5(a9d[0]) == a9d[1] and a9d[1] != a9c[1]
    c, d = a9c[0].read_text(encoding='utf-8'), a9d[0].read_text(encoding='utf-8')
    V1 = ' Ширина двери — ширина разрыва на листе. Дверь, поставленная по правилу (data-znak="net"), — шириной, как другие межкомнатные двери этого листа; других нет — по размерам листа: межкомнатная 0,8 м, в ванную и туалет 0,7 м, входная 0,9 м.'
    assert d.count(V1) == 1 and d.count('шириной, как сказано в «Двери», с data-znak="net".') == 1
    back = d.replace(V1, '').replace('шириной, как сказано в «Двери», ', '')
    assert back == c                                                                                                   # убрали обе вставки — ровно A9c, больше ничего не менялось
    assert 'ближе к углу комнаты.' + V1 in d and 'примерно посередине этой стены, шириной' in d
    t = U.zadanie(432, 540, 'A9d')
    assert 'viewBox="0 0 432 540"' in t and '{W}' not in t and U.VERSIYA == 'A9f'                                      # по умолчанию A9f


# ── A9e (T-20261130-a9e, совет 118 § 3): A9d без выбора квартиры моделью, без дверей «по правилу», без метров, без «толщин одна-две» ─────────────────

A9E_MD5 = 'a5f6f8c0cf02fddfe2adf7f8083ba58a'
A9E_UBRANO = (                                                                                       # фразы, которых в A9e быть не должно (и которые в A9d есть)
    'ближе всего к общей площади квартиры', 'если она дана в конце задания', 'самую крупную целую',
    'Помещения без входа на схеме быть не должно', 'поставь дверь сам', 'data-znak="net"', 'поставлена по правилу',
    'межкомнатная 0,8 м', 'в ванную и туалет 0,7 м', 'входная 0,9 м', 'как сказано в «Двери»',
    'Толщин стен на плане одна, самое большее две',
)
A9E_ODNA_KVARTIRA = 'Рисуй квартиру. Если'


def _a9(v):
    return U.ZADANIYA[v][0].read_text(encoding='utf-8')


def test_a9e_klyuch_zadaniya_po_umolchaniyu_A9d():
    """Ключ `zadanie` в rules.json: по умолчанию (файл, нет ключа, чужая версия, сбой) — A9d; `A9e` — A9e. −контроль: A9d побайтно как был."""
    import json as _j
    assert _j.loads(U.RULES.read_text(encoding='utf-8'))['zadanie'] == 'A9f' and U.VERSIYA == 'A9f' and U.versiya_zadaniya() == 'A9f'
    assert U.versiya_zadaniya({'zadanie': 'A9e'}) == 'A9e' and U.versiya_zadaniya({'zadanie': 'A9d'}) == 'A9d'
    assert U.versiya_zadaniya({}) == 'A9f' and U.versiya_zadaniya({'zadanie': 'A9z'}) == 'A9f' and U.versiya_zadaniya({'zadanie': None}) == 'A9f'
    assert U.md5(U.ZADANIYA['A9d'][0]) == U.ZADANIYA['A9d'][1] == '6936f23d1a66bac74383020ee86cb8cb'
    d = U.zadanie(432, 540)                                                                              # по умолчанию — задание A9f и площадь в конце, как раньше
    assert d == _a9('A9f').replace('{W}', '432').replace('{H}', '540')
    assert U.zadanie(432, 540, ploshchad=62.6).rstrip('\n').endswith('Общая площадь квартиры: 62,6 м²')


def test_a9f_ot_a9d_odna_fraza_vhod_naruzhu():
    """A9f (владелец TG 4254, П1.257): ровно одна фраза — вход в квартиру открывается НАРУЖУ; A9d побайтно как был (md5), остальное не тронуто."""
    d, f = _a9('A9d'), _a9('A9f')
    assert U.md5(U.ZADANIYA['A9d'][0]) == U.ZADANIYA['A9d'][1] == '6936f23d1a66bac74383020ee86cb8cb'
    assert U.md5(U.ZADANIYA['A9f'][0]) == U.ZADANIYA['A9f'][1] == 'ed5492ed417c5c73200602b9600eac17'
    assert d.count('у входной двери — внутрь квартиры') == 1 and f.count('у входной двери — наружу, из квартиры') == 1
    assert 'у входной двери — внутрь квартиры' not in f
    assert f.replace('у входной двери — наружу, из квартиры', 'у входной двери — внутрь квартиры') == d


def test_a9e_tekst_ubrano_i_d_pobajtno():
    assert U.md5(U.ZADANIYA['A9e'][0]) == U.ZADANIYA['A9e'][1] == A9E_MD5
    d, e = _a9('A9d'), _a9('A9e')
    for f in A9E_UBRANO:
        assert f in d and f not in e, f
    assert A9E_ODNA_KVARTIRA in e and 'рисуй все целые квартиры, каждую на своём месте.' in e and 'Нет знака на листе — двери не рисуй.' in e
    assert 'Ширина двери — ширина разрыва на листе.' in e and '(две тонкие линии примерно в 0,5–0,7 м друг от друга без заливки стены)' in e   # шкаф остаётся
    assert 'Полоса внутри квартиры другой толщины или нарисованная иначе — не стена, а мебель' in e                                      # слово владельца 29.11 (TG 2312)
    assert 'data-znak="net"' not in e and '"net" (на листе знака нет' not in e                                                          # data-znak="net" нет нигде (data-ot-ruki="net" — другое, (д))
    assert e[e.index('ПОДПИСИ ПОМЕЩЕНИЙ.'):e.index('ОКНА.')] == d[d.index('ПОДПИСИ ПОМЕЩЕНИЙ.'):d.index('ОКНА.')]   # (д) подписи и цифры — побайтно
    import difflib
    ch = [x for x in difflib.unified_diff(d.splitlines(), e.splitlines(), lineterm='', n=0) if x[:1] in '+-' and x[:3] not in ('---', '+++')]
    assert len(ch) == 10, len(ch)                                                                         # пять строк A9d → пять строк A9e, больше ничего


def test_a9e_bez_ploshchadi_v_zadanii_i_klyuche_kesha(tmp_path, env):
    a = Agent()
    t = U.zadanie(432, 540, 'A9e', 62.6)
    assert t == U.zadanie(432, 540, 'A9e') and 'Общая площадь квартиры:' not in t
    rec, wd, _ = go(PLOKHOJ, tmp_path, env, a, versiya='A9e', obyavlenie='комнат 2; общая 62,6 м²; жилая 40 м²')
    assert rec['state'] == 'ok' and rec['zadanie_versiya'] == 'A9e' and rec['zadanie_md5'] == A9E_MD5
    assert 'Общая площадь квартиры:' not in a.calls[0][0] and (U.papka(wd) / 'zadanie.txt').read_text(encoding='utf-8') == a.calls[0][0]
    st = [json.loads(x) for x in U.trace_file(wd, 'JOBtest_uluchsh_000001').read_text(encoding='utf-8').splitlines()][1]
    assert st['promptVersion'] == 'A9e md5 a5f6f8c0' and st['params']['zadanie'] == 'A9e' and st['params']['ploshchad_m2'] is None
    rec2, _, _ = go(PLOKHOJ, tmp_path / 'b', env, a, versiya='A9e', obyavlenie='комнат 3; общая 80 м²')   # другая площадь — для A9e тот же ключ кэша
    assert rec2['kesh'] is True and len(a.calls) == 1
    rec3, _, _ = go(PLOKHOJ, tmp_path / 'c', env, a, obyavlenie='комнат 2; общая 62,6 м²')                # A9d с площадью — свой ключ, площадь в конце, как раньше
    assert rec3['kesh'] is False and a.calls[1][0].rstrip('\n').endswith('Общая площадь квартиры: 62,6 м²')


# ── A9e не применяется на листе с несколькими квартирами (решение директора 30.11, мерка T-20261130-a9e) ──────

@pytest.fixture
def dva_plana(tmp_path):
    """Лист «два плана рядом»: тот же плохой лист дважды через белую полосу — плохой, с признаком multi_plan (n_big 2, второй 47 % чернил)."""
    import cv2
    import numpy as np
    im = cv2.imread(str(PLOKHOJ))
    out = tmp_path / 'dva.png'
    cv2.imwrite(str(out), np.hstack([im, 255 * np.ones((im.shape[0], 40, 3), np.uint8), im]))
    return out


def test_reshenie_mnogo_planov(dva_plana):
    r = U.reshenie(dva_plana)
    assert r['nuzhno'] is True and r['mnogo_planov'] is True
    assert U.reshenie(PLOKHOJ)['mnogo_planov'] is False and U.reshenie(KHOROSHIJ)['mnogo_planov'] is False


def test_a9e_zapreshchen_na_liste_s_neskolkimi_kvartirami(dva_plana, tmp_path, env):
    """+ : A9e, плохой лист с квартир ≥ 2 → агент не зовётся, схемы нет, на сервер ничего, причина `mnogo_planov`; чтение не ждёт и берёт исходник."""
    a = Agent()
    rec, wd, posts = go(dva_plana, tmp_path, env, a, versiya='A9e')
    assert rec['state'] is None and rec['why'] == 'mnogo_planov' and a.calls == [] and posts == []
    assert not (U.papka(wd) / 'shema.png').exists() and (U.papka(wd) / 'uluchsh.json').is_file()
    r = U.dlya_chteniya(wd, 0.0, now=1.0)                                       # только что загружено — а ждать нечего
    assert r == {'shema': None, 'stroka': None, 'zhdat': False, 'why': 'mnogo_planov'}
    steps = [json.loads(x) for x in U.trace_file(wd, 'JOBtest_uluchsh_000001').read_text(encoding='utf-8').splitlines()]
    assert [x['stepName'] for x in steps] == ['try_uluchsh_reshenie']


def test_a9e_zapret_ne_trogaet_drugoe(dva_plana, tmp_path, env, monkeypatch):
    """− : один план — A9e работает; A9d на листе с двумя квартирами — работает как раньше; выключатель false — A9e работает; ключа нет — запрет есть."""
    a = Agent()
    rec, _, _ = go(PLOKHOJ, tmp_path / 'a', env, a, versiya='A9e')
    assert rec['state'] == 'ok' and len(a.calls) == 1                           # один план
    rec, _, _ = go(dva_plana, tmp_path / 'b', env, a, versiya='A9d')
    assert rec['state'] in ('ok', 'fail') and len(a.calls) == 2                 # другая версия: запрет не про неё
    rules = tmp_path / 'rules.json'
    rules.write_text(json.dumps({'a9e_zapret_mnogo_planov': False}), encoding='utf-8')
    monkeypatch.setattr(U, 'RULES_ZADANIYA', rules)
    rec, _, _ = go(dva_plana, tmp_path / 'c', env, a, versiya='A9e')
    assert rec['state'] in ('ok', 'fail') and rec['why'] != 'mnogo_planov' and len(a.calls) == 3   # выключатель false
    rules.write_text('{}', encoding='utf-8')
    rec, _, _ = go(dva_plana, tmp_path / 'd', env, a, versiya='A9e')
    assert rec['why'] == 'mnogo_planov' and len(a.calls) == 3                   # нет ключа — запрет
    monkeypatch.setattr(U, 'RULES_ZADANIYA', tmp_path / 'net.json')
    assert U.zapret_mnogo_planov('A9e', {'mnogo_planov': True}) is True        # нет файла — запрет
    assert U.zapret_mnogo_planov('A9e', {'mnogo_planov': False}) is False and U.zapret_mnogo_planov('A9d', {'mnogo_planov': True}) is False


def test_rules_json_vyklyuchatel_zapreta_stoit():
    R = json.loads((ROOT / 'tools' / 'floorplan' / 'uluchsh' / 'rules.json').read_text(encoding='utf-8'))
    assert R['a9e_zapret_mnogo_planov'] is True and R['zadanie'] == 'A9f' and R['enabled'] is False        # ворота и версия не менялись
