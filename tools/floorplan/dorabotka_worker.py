#!/usr/bin/env python3
"""Воркер «Доработать» на этажах (план etazhi-dorabotka-01, T-20261208-23). Соседний с воркером /try цикл, только на DEV.

Задание с сайта (`/api/etazhi/dorabotka/worker`) → лист и план базовой версии → Opus по подписке ТЕМ ЖЕ вызовом, что /try (`opus_agent.one`,
перебор учёток, усилие medium) с промптом: режим доработки `prompty/opus-edit/rezhim.md` + разделы 1–8 АКТИВНОГО промпта Opus (`prompty/AKTIVNYE.json`) → проверка ответа → «вне рамки» и список изменённого по геометрии
(`dorabotka_izmeneniya`, только пометка) → новая версия листа
`<данные>/<страница>/<лист>/v<N>/`: сборка той же `try_etazhi.run_job(phase=build)` на КОПИИ рабочей папки, без новых чтений. Оригиналы не меняются,
ничего не удаляется.

ВЫКЛЮЧЕН по умолчанию: без ETAZHI_DORABOTKA=1 не берёт заданий и модель не зовёт.

  ETAZHI_DORABOTKA=1 python tools/floorplan/dorabotka_worker.py [--odin-raz]
  python tools/floorplan/dorabotka_worker.py proba --stranica … --list … --otvet <файл ответа> --tekst … [--oblast x1,y1,x2,y2] --dannye <папка>
        # сухая проба: вместо нейросети — готовый ответ из файла; сеть и модели не зовутся

Окружение: TRIAL_WORKER_TOKEN, TRIAL_API_URL (как у воркера /try), ETAZHI_DORABOTKA_DANNYE (папка версий)."""
import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import dorabotka_core as C  # noqa: E402
import dorabotka_izmeneniya as I  # noqa: E402
import prompty_aktivnye as PA  # noqa: E402

CFG_PATH = HERE.parent.parent / 'lib' / 'etazhi' / 'dorabotka.json'
REZHIM_PATH = PA.KATALOG_ISHODNYJ / 'opus-edit' / 'rezhim.md'     # «## 0. Режим доработки»; разделы 1–8 — из активного промпта Opus, своей копии нет (владелец TG 6492)
DANNYE_DEFAULT = '~/remlab-logs/etazhi-dorabotka'
OSTAVIT = ('tochki.json', 'breaks.json', 'sverka.json')      # писал раннер у базовой версии; плюс новые answer.txt и plan.json
PAUZA_S = 5.0
PAUZA_POZZHE_S = 600.0
PLAN1_PAUZA_S = 1800.0                    # как часто сверять с сайтом, чьи планы версии 1 ещё не положены


class Pozzhe(Exception):
    """Сейчас нельзя (лимит подписки, нет входа): задание вернуть в очередь."""


class Otkaz(Exception):
    """Задание не выполнить: причина — в тексте."""


def log(msg):
    print('[dorabotka] %s' % msg, flush=True)


def cfg():
    return json.loads(CFG_PATH.read_text(encoding='utf-8'))


def vklyucheno(env=os.environ):
    return env.get('ETAZHI_DORABOTKA') == '1'


def dannye_dir(env=os.environ):
    return Path(os.path.expanduser(env.get('ETAZHI_DORABOTKA_DANNYE') or DANNYE_DEFAULT))


# ── лист и версии ───────────────────────────────────────────────────────────────────────────────────────

def papka_lista(R, stranica, list_):
    """Рабочая папка листа в пачке страницы: точное имя или `<лист>-*` (ровно одна)."""
    koren = (R.get('stranicy') or {}).get(stranica)
    if not koren:
        raise Otkaz('неизвестная страница %r' % stranica)
    koren = Path(os.path.expanduser(koren))
    if (koren / list_).is_dir():
        return koren / list_
    podhodyat = sorted(p for p in koren.glob(list_ + '-*') if p.is_dir())
    if len(podhodyat) != 1:
        raise Otkaz('лист %r: подходящих папок %d' % (list_, len(podhodyat)))
    return podhodyat[0]


def opus_dir(wd):
    d = sorted(Path(wd).glob('etazhi/run/try-*/opus'))
    if len(d) != 1:
        raise Otkaz('в папке листа %s не одна папка ответа (%d)' % (wd, len(d)))
    return d[0]


def versii_dir(dannye, stranica, wd_lista):
    return Path(dannye) / stranica / wd_lista.name


def wd_versii(R, dannye, stranica, list_, baza):
    wd1 = papka_lista(R, stranica, list_)
    if baza == 1:
        return wd1, wd1
    wd = versii_dir(dannye, stranica, wd1) / ('v%d' % baza) / 'wd'
    if not (wd / 'result.json').is_file():
        raise Otkaz('версии %d у листа нет' % baza)
    return wd1, wd


def novaya_versiya(koren):
    """Следующий свободный номер (с 2); папка создаётся сразу — номер занят, даже если версия потом не соберётся."""
    koren.mkdir(parents=True, exist_ok=True)
    n = max([int(p.name[1:]) for p in koren.glob('v*') if p.name[1:].isdigit()] + [1]) + 1
    (koren / ('v%d' % n)).mkdir()
    return n, koren / ('v%d' % n)


# ── картинка и вызов ────────────────────────────────────────────────────────────────────────────────────

def kartinki(wd, plan, box_px):
    """→ (байты листа как при чтении, байты копии с рамкой | None). Размер листа = plan.image_px: на него завязаны px_from/px_to."""
    from PIL import Image, ImageDraw
    import uvelich as UV
    listy = sorted(Path(wd).glob('etazhi/plans/*/plan.*'))
    if len(listy) != 1:
        raise Otkaz('в папке листа не одна картинка листа (%d)' % len(listy))
    im = Image.open(listy[0])
    if im.mode in ('RGBA', 'LA', 'P'):
        im = im.convert('RGBA')
        im = Image.alpha_composite(Image.new('RGBA', im.size, (255, 255, 255, 255)), im)
    data, _meta = UV.for_model(im.convert('RGB'))
    got = Image.open(io.BytesIO(data))
    nado = tuple(plan.get('image_px') or got.size)
    if got.size != nado:
        got = got.convert('RGB').resize(nado, Image.LANCZOS)
        data = UV.jpeg_bytes(got)
    if box_px is None:
        return data, None
    s = got.convert('RGB')
    ImageDraw.Draw(s).rectangle(box_px, outline=(230, 0, 200), width=max(3, max(s.size) // 300))
    return data, UV.jpeg_bytes(s)


def sobrat_prompt(katalog=None):
    """Промпт правки рамкой = заголовок и вводный абзац активного Opus + режим доработки (`rezhim.md`) + его разделы 1–8 как есть.
    Активный берётся из AKTIVNYE.json (sha256 сверяется): сменили основной промпт — правка рамкой сменилась с ним, копии нет."""
    osnova = PA.bajty('opus', katalog=katalog).decode('utf-8')
    i = osnova.find('\n## 1.')
    if i < 0:
        raise ValueError('в активном промпте Opus нет раздела «## 1.» — правка рамкой не собирается')
    shapka = '\n\n'.join(osnova[:i].strip('\n').split('\n\n')[:2])      # «# Реконструкция…» + вводный абзац; «Дано одно изображение» не берём: при правке их два
    return shapka + '\n\n' + REZHIM_PATH.read_text(encoding='utf-8').strip('\n') + '\n' + osnova[i:]


def zadanie_modeli(prompt, plan, oblast, box_px, uroven, tekst):
    W, H = plan.get('image_px')
    return prompt.replace('{W}', str(W)).replace('{H}', str(H)) + C.dannye(plan, oblast, box_px, uroven, tekst)


def sprosit_opus(vdir, tekst, img, s_ramkoj, R):
    """Тот же вызов, что у /try: `opus_agent.one` (подписка, перебор учёток). Окно лимита не ждём — задание уходит «позже»."""
    import opus_agent as AG
    AG.set_effort(R['usilie'])
    AG.A, AG.OUT = str(vdir / 'vetka-a'), str(vdir)
    AG.TIMEOUT = int(R['srok_popytki_s'])                     # на попытку; у one() их две

    def ne_zhdat(_s):
        raise AG.AgentStop('пятичасовое окно лимита занято')
    AG.sleep = ne_zhdat
    os.makedirs(AG.A, exist_ok=True)
    try:
        AG.preflight(str(vdir), R['usilie'])                  # вход по подписке, а не платным ключом
    except AG.AgentStop as e:
        raise Pozzhe(str(e))
    AG.KUSKI.pop(AG.sha(img), None)                           # рамка прошлого задания по тому же листу не должна уехать в это
    if s_ramkoj:
        AG.KUSKI[AG.sha(img)] = {'pripiska': '', 'kuski': [{
            'podpis': 'Копия того же листа: область доработки обведена рамкой.', 'data': s_ramkoj, 'box': None, 'dolya': None, 'k': 1.0,
            'razmer': None, 'sha256': hashlib.sha256(s_ramkoj).hexdigest(), 'bytes': len(s_ramkoj)}]}
    if not AG.one('dorabotka', 'opus', tekst, img):
        stroki = (vdir / 'vetka-a' / 'calls.jsonl').read_text(encoding='utf-8').splitlines()
        last = json.loads(stroki[-1]) if stroki else {}
        raise (Pozzhe if last.get('stop') else Otkaz)(last.get('error') or 'вызов не удался')
    return (vdir / 'vetka-a' / 'raw' / 'opus' / 'dorabotka.txt').read_text(encoding='utf-8')


# ── сборка новой версии ─────────────────────────────────────────────────────────────────────────────────

def kopiya_s_planom(wd_baza, wd_new, plan, raw):
    """Копия рабочей папки (без отодвинутого у прежних версий); производное базы отодвинуто в `staroe-do-dorabotki/` (не удаляется); в opus — новый ответ."""
    shutil.copytree(wd_baza, wd_new, symlinks=True, ignore=shutil.ignore_patterns('staroe*'))
    staroe = wd_new / 'staroe-do-dorabotki'
    staroe.mkdir()
    for name in ('result.json', 'error.json', 'pipeline.log', 'komnaty.json'):
        if (wd_new / name).exists():
            os.rename(wd_new / name, staroe / name)
    if (wd_new / 'etazhi' / 'out').exists():
        os.rename(wd_new / 'etazhi' / 'out', staroe / 'out')
    opus = opus_dir(wd_new)
    os.rename(opus, staroe / 'opus')
    opus.mkdir()
    for name in OSTAVIT:
        if (staroe / 'opus' / name).is_file():
            shutil.copy(staroe / 'opus' / name, opus / name)
    guard = staroe / 'opus' / 'put-agent' / 'guard.json'
    if not guard.is_file():
        guard = staroe / 'opus' / 'guard.json'
    if guard.is_file():
        shutil.copy(guard, opus / 'guard.json')
    (opus / 'plan.json').write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
    (opus / 'answer.txt').write_text(raw, encoding='utf-8')
    return wd_new


def env_sborki(env=os.environ):
    """Сборка не читает заново: claude подменён /bin/false, наружу не выйти (мёртвый прокси) — платный вызов не пройдёт."""
    out = {k: v for k, v in env.items() if k not in ('TRIAL_ETAZHI_SNAP', 'no_proxy', 'NO_PROXY')}
    # HEAVY_SLOT_PRIO=1 — «человек ждёт» (как у загрузки тура /try): сборка идёт в общую очередь тяжёлого (heavy-slot) и без класса стояла бы
    # за мешами и тестами — на пробе 11.12 сборка e003 простояла в очереди и не уложилась в srok_sborki_s (900 с), человеку — «не получилось»
    out.update(TRIAL_READER='etazhi', PYTHONUNBUFFERED='1', OPUS_AGENT_CLAUDE='/bin/false', HEAVY_SLOT_PRIO='1')
    for k in ('http_proxy', 'https_proxy', 'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'all_proxy'):
        out[k] = 'http://127.0.0.1:9'
    return out


def sobrat(wd, srok_s):
    """Сборка листа в отдельном процессе → result.json (dict). Нет результата — Otkaz с причиной."""
    with open(Path(wd) / 'pipeline.log', 'ab') as lg:
        try:
            rc = subprocess.run([sys.executable, '-B', '-u', str(HERE / 'dorabotka_worker.py'), 'sborka', str(wd)], env=env_sborki(),
                                stdout=lg, stderr=subprocess.STDOUT, timeout=srok_s).returncode
        except subprocess.TimeoutExpired:
            raise Otkaz('сборка листа не уложилась в %d с' % srok_s)
    res = Path(wd) / 'result.json'
    if rc != 0 or not res.is_file():
        err = Path(wd) / 'error.json'
        if err.is_file() and 'DiskLow' in err.read_text(encoding='utf-8'):
            # сторож диска не пустил тяжёлый шаг (мало места на сервере) — не вина просьбы; страница скажет человеку это словами
            raise Otkaz('на сервере не хватает места на диске (сторож DiskLow), сборка не запускалась')
        raise Otkaz('лист не собрался (rc=%s): %s' % (rc, err.read_text(encoding='utf-8')[:300] if err.is_file() else 'см. pipeline.log'))
    return json.loads(res.read_text(encoding='utf-8'))


def sborka_v_processe(wd):
    """Дочерний процесс: `try_etazhi.run_job(phase=build)`; агент не зовётся, подписи — только из сохранённых файлов."""
    import try_etazhi as TE
    import try_polnyj
    wd = Path(wd)
    sid = opus_dir(wd).parent.name

    def iz_fajla(put):
        def f(ctx):
            p = put(ctx)
            return json.loads(p.read_text(encoding='utf-8')) if p.is_file() else None
        return f
    chain = {'agent': lambda ctx: 0, 'polnyj': try_polnyj.step,
             'labels5': iz_fajla(lambda c: c.run / 'vlm2' / c.sid / 'labels5.json'),
             'labels6': iz_fajla(lambda c: TE.labels6_dir(c) / c.sid / 'labels6-try.json')}
    src = wd / 'dorabotka-vhod.png'
    shutil.copy(wd / 'sheet.png', src)
    a = argparse.Namespace(input=str(src), mime='image/png', workdir=str(wd), listing_file=None, sajt_file=None, vlm_root=None, job_id=sid[len('try-'):],
                           cap_usd=0.0, an_cache=None, no_slot=False, cache_only=False, person_file=None, snap=None, runs_dir=None, phase='build')
    return TE.run_job(a, chain=chain)


def sdelat(z, R, dannye, chitat=None, sborka=None, sdelat_tur=None):
    """Одно задание → поля ответа «gotovo». `chitat(vdir, tekst, img, s_ramkoj)`, `sborka(wd, srok)` и `sdelat_tur(wd, лист, …)` — подмены для тестов и сухой пробы."""
    t0 = time.time()
    wd1, wd = wd_versii(R, dannye, z['stranica'], z['list'], int(z.get('baza') or 1))
    staryj = json.loads((opus_dir(wd) / 'plan.json').read_text(encoding='utf-8'))
    oblast, uroven = z['oblast'], z.get('uroven')
    tekst = str(z['tekst']).strip()
    if not tekst or len(tekst) > R['tekst_max']:
        raise Otkaz('текст пуст или длиннее %d знаков' % R['tekst_max'])
    box = None if oblast == 'ves_plan' else C.ramka_px(staryj, oblast, uroven)
    n, vdir = novaya_versiya(versii_dir(dannye, z['stranica'], wd1))
    img, s_ramkoj = kartinki(wd, staryj, box)
    prompt = sobrat_prompt()
    zapros = zadanie_modeli(prompt, staryj, oblast, box, uroven, tekst)
    (vdir / 'zadanie.json').write_text(json.dumps({**{k: z.get(k) for k in ('id', 'stranica', 'list', 'baza', 'uroven', 'oblast', 'tekst')},
                                                   'oblast_px': box, 'prompt_sha256': hashlib.sha256(prompt.encode('utf-8')).hexdigest(),
                                                   'img_sha256': hashlib.sha256(img).hexdigest()}, ensure_ascii=False, indent=1), encoding='utf-8')
    (vdir / 'zapros.txt').write_text(zapros, encoding='utf-8')
    raw = (chitat or (lambda *a: sprosit_opus(*a, R=R)))(vdir, zapros, img, s_ramkoj)
    (vdir / 'otvet.txt').write_text(raw, encoding='utf-8')
    novyj = C.extract_json(raw)
    C.validate_plan(novyj, R['plan_max_bytes'])
    vne = C.vne_ramki(staryj, novyj, oblast, uroven)
    (vdir / 'vne-ramki.json').write_text(json.dumps(vne, ensure_ascii=False, indent=1), encoding='utf-8')
    izm = I.izmeneniya(staryj, novyj, oblast, uroven)
    (vdir / 'izmeneniya.json').write_text(json.dumps(izm, ensure_ascii=False), encoding='utf-8')
    if len(izm) > R['izmeneniya_max']:                       # обрезанный список соврал бы в счёте «вне рамки»
        raise Otkaz('изменений %d — больше потолка %d' % (len(izm), R['izmeneniya_max']))
    kopiya_s_planom(wd, vdir / 'wd', novyj, raw)
    result = (sborka or sobrat)(vdir / 'wd', R['srok_sborki_s'])
    notes = (novyj.get('meta') or {}).get('notes') if isinstance(novyj.get('meta'), dict) else None
    # «Было» на экране рисуется из плана и сборки до правки — тем же кодом, что «Стало» (картинки страницы собраны раньше, по прежним правилам)
    byl = wd / 'result.json'
    bylo = {'bylo': {'plan': staryj, 'result': json.loads(byl.read_text(encoding='utf-8'))}} if byl.is_file() else {}
    tur = tur_versii(z, R, vdir / 'wd', sdelat_tur)
    return {'versiya': n, 'plan': novyj, 'result': result, **bylo, **({'tur': tur} if tur else {}), 'vne': {'n': vne['n'], 'elementy': vne['elementy'][:200]},
            'izmeneniya': izm, 'zametki': str(notes or '')[:4000], 'sek': round(time.time() - t0, 1)}


_TUR_SREDA = {}                    # страница → (каталог, банк, картинки): читаются один раз за жизнь воркера


def tur_versii(z, R, wd, sdelat_tur=None):
    """Тур версии для страниц, чьи листы — туры (`dorabotka.json` → `tur`). Нет настройки страницы → None. Не собрался — None и строка в журнал:
    версия от этого не пропадает, страница после «Оставить» честно покажет прежние данные листа (3D этой версии не будет)."""
    nast = (R.get('tur') or {}).get(z['stranica'])
    if not nast:
        return None
    import dorabotka_tur as DT
    try:
        if z['stranica'] not in _TUR_SREDA:
            _TUR_SREDA[z['stranica']] = DT.zagruzit_okruzhenie(nast)
        kat, ctx, kart = _TUR_SREDA[z['stranica']]
        return (sdelat_tur or DT.sobrat_tur)(wd, z['list'], kat, ctx, kart, R.get('tur_max_bytes') or 3_000_000, kamery_s=nast.get('kamery_s', 600))
    except DT.NetTura as e:
        log('тур версии не собран (%s %s): %s' % (z['stranica'], z['list'], e))
        return None


# ── сайт ────────────────────────────────────────────────────────────────────────────────────────────────

def api(method, body=None, env=os.environ, put=''):
    """`put` — хвост адреса ручки воркера: '' — задания, '/plan1…' — план версии 1 листа."""
    url = env.get('TRIAL_API_URL', 'https://remont-lab.online').rstrip('/') + '/api/etazhi/dorabotka/worker' + put
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body, ensure_ascii=False).encode('utf-8'), method=method,
                                 headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + env.get('TRIAL_WORKER_TOKEN', '')})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode('utf-8'))


def okno_zanyato():
    """Лимит подписки не пускает (пятичасовое окно или неделя) — задания не берём: тот же счётчик и те же ворота, что у агента."""
    import opus_agent as AG
    try:
        verdikt, prichina, _s = AG.gate(AG.limit_numbers())
        return None if verdikt == 'ok' else prichina
    except (AG.AgentStop, OSError, subprocess.SubprocessError) as e:
        return 'счётчик лимита не читается: %s' % e


def otdat(zapros, kto, otvet):
    """Ответить сайту. → исход | 'otbrosheno' (запрос отменён или просрочен — версии у человека нет)."""
    try:
        zapros('POST', otvet)
    except urllib.error.HTTPError as e:
        if e.code == 409:
            log('запрос %s отменён или просрочен — ответ отброшен' % kto['id'])
            return 'otbrosheno'
        if e.code not in (400, 413) or otvet['ishod'] != 'gotovo':
            raise
        log('сайт не принял ответ по %s (HTTP %d)' % (kto['id'], e.code))
        return otdat(zapros, kto, {'ishod': 'otkaz', **kto, 'prichina': 'сайт не принял ответ: HTTP %d' % e.code})
    return otvet['ishod']


def shag(R, dannye, zapros=api, delat=sdelat, zanyato=okno_zanyato):
    """Один проход: взять задание и ответить. → 'пусто' | 'ждём' | 'gotovo' | 'otkaz' | 'pozzhe' | 'otbrosheno'."""
    if zanyato():
        return 'ждём'
    z = zapros('GET').get('zadanie')
    if not z:
        return 'пусто'
    kto = {'id': z['id'], 'lease': z['lease']}
    try:
        otvet = {'ishod': 'gotovo', **kto, **delat(z, R, dannye)}
    except Pozzhe as e:
        otvet = {'ishod': 'pozzhe', **kto, 'prichina': str(e)[:2000]}
    except Exception as e:  # noqa: BLE001 — любой сбой задания — отказ с причиной, цикл живёт
        otvet = {'ishod': 'otkaz', **kto, 'prichina': ('%s: %s' % (type(e).__name__, e))[:2000]}
    log('%s %s: %s %s' % (z['stranica'], z['list'], otvet['ishod'], otvet.get('prichina') or
                          'изменений %d, вне рамки %d' % (len(otvet['izmeneniya']), sum(not i['v_ramke'] for i in otvet['izmeneniya']))))
    return otdat(zapros, kto, otvet)


SLUG_RE = re.compile(r'^[a-z0-9][a-z0-9-]{0,79}$')      # как dorabotkaSlug в контракте сайта


def plan1_lista(wd):
    """Версия 1 листа из рабочей папки — {'plan', 'result'} как у «было» в `sdelat`: plan.json ответа нейросети и result.json сборки.
    Нет файлов, не разбираются, нет этажей или панелей (страница сотни нарисовала бы пустоту) — None."""
    try:
        plan = json.loads((opus_dir(wd) / 'plan.json').read_text(encoding='utf-8'))
        result = json.loads((Path(wd) / 'result.json').read_text(encoding='utf-8'))
    except (Otkaz, OSError, ValueError):
        return None
    if not (isinstance(plan, dict) and plan.get('levels') and isinstance(result, dict) and result.get('panels')):
        return None
    return {'plan': plan, 'result': result}


def vylozhit_plan1(R, zapros=api):
    """Положить на сайт план версии 1 листов, которых там ещё нет (сайт на другой машине и папок пачки не видит; их читает страница сотни:
    `GET /api/etazhi/dorabotka?…&plan=1`). Только чтение с диска и POST; модель не зовётся, подписка не тратится, файлы пачки не меняются.
    → {'polozheno': N, 'propuscheno': M}. Отказ сайта по одному листу (4xx) — строка в журнал и дальше; обрыв связи — наружу."""
    itog = {'polozheno': 0, 'propuscheno': 0}
    for stranica, koren in sorted((R.get('stranicy') or {}).items()):
        koren = Path(os.path.expanduser(koren))
        if not koren.is_dir():
            continue
        est = set(zapros('GET', None, put='/plan1?stranica=' + urllib.parse.quote(stranica, safe='')).get('est') or [])
        for wd in sorted(p for p in koren.iterdir() if p.is_dir() and p.name not in est):
            p1 = plan1_lista(wd) if SLUG_RE.match(wd.name) else None
            if not p1:
                itog['propuscheno'] += 1
                continue
            try:
                zapros('POST', {'stranica': stranica, 'list': wd.name, **p1}, put='/plan1')
            except urllib.error.HTTPError as e:
                if e.code not in (400, 404, 413):
                    raise
                log('план версии 1 %s %s: сайт не принял (HTTP %d)' % (stranica, wd.name, e.code))
                itog['propuscheno'] += 1
                continue
            itog['polozheno'] += 1
    return itog


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ['sborka']:
        return sborka_v_processe(argv[1])
    R = cfg()
    if argv[:1] == ['proba']:
        ap = argparse.ArgumentParser()
        for k in ('--stranica', '--list', '--otvet', '--tekst', '--dannye'):
            ap.add_argument(k, required=True)
        ap.add_argument('--oblast', help='x1,y1,x2,y2 в метрах; нет — весь план')
        ap.add_argument('--baza', type=int, default=1)
        a = ap.parse_args(argv[1:])
        obl = dict(zip(('x1', 'y1', 'x2', 'y2'), map(float, a.oblast.split(',')))) if a.oblast else 'ves_plan'
        z = {'id': 'proba', 'stranica': a.stranica, 'list': a.list, 'baza': a.baza, 'oblast': obl, 'tekst': a.tekst}
        out = sdelat(z, R, a.dannye, chitat=lambda *_: Path(a.otvet).read_text(encoding='utf-8'))
        print(json.dumps({'versiya': out['versiya'], 'vne': out['vne']['n'], 'izmeneniy': len(out['izmeneniya']), 'sek': out['sek'],
                          'комнат': sum(len(p.get('rooms') or []) for p in out['result'].get('panels') or [])}, ensure_ascii=False))
        return 0
    ap = argparse.ArgumentParser()
    ap.add_argument('--odin-raz', action='store_true')
    a = ap.parse_args(argv)
    if not vklyucheno():
        log('выключено (ETAZHI_DORABOTKA≠1) — заданий не беру')
        return 0
    if not os.environ.get('TRIAL_WORKER_TOKEN'):
        log('нет TRIAL_WORKER_TOKEN в окружении — выход')
        return 2
    t_plan1 = None
    while True:
        if t_plan1 is None or time.time() - t_plan1 >= PLAN1_PAUZA_S:         # план версии 1 — в конвейере воркера, модель не нужна
            t_plan1 = time.time()
            try:
                itog = vylozhit_plan1(R)
                if itog['polozheno']:
                    log('план версии 1 положен на сайт: %(polozheno)d, пропущено %(propuscheno)d' % itog)
            except (urllib.error.URLError, OSError, ValueError) as e:
                log('план версии 1: сайт не отвечает: %s' % e)
        try:
            r = shag(R, dannye_dir())
        except (urllib.error.URLError, OSError, ValueError) as e:
            log('сайт не отвечает: %s' % e)
            r = 'пусто'
        if a.odin_raz:
            return 0
        time.sleep(PAUZA_POZZHE_S if r in ('ждём', 'pozzhe') else PAUZA_S)


if __name__ == '__main__':
    sys.exit(main())
