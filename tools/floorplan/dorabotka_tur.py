"""Тур версии листа сотни для «Доработать» (T-20261211-dorabotka, совет 262, п.3(г)).

Страница сотни (`/test/etazhi-sotnya-a5/t/`) берёт данные листа из `t/d/<лист>.json`. Файл собирает пачка (`pachka.py`, T-41) так:
`opus_mebel_tur.build('t41-<лист>', result, plan, catalog, ctx)` → `save` (камеры) → пути картинок. Версия, которую делает воркер «Доработать»,
имеет те же входы — `plan.json` (новый ответ нейросети) и `result.json` (сборка листа) — поэтому здесь тот же путь, функция одна на лист:

    tur = sobrat_tur(wd_versii, 'e001-01942f62', katalog, ctx, kartinki)      # dict в формате t/d/<лист>.json

Что НЕ делается: файлы на сервер не кладутся (картинки товара — только те, что уже лежат на странице или на /demo; новых фото тур не заказывает),
деньги и нейросети не тратятся. Нельзя собрать — `NetTura` с причиной; воркер тогда отдаёт версию без тура (страница честно остаётся на прежнем виде).
"""
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCOUT = HERE.parent / 'scout'
IMG_RE = re.compile(r'img/[\w.-]+')
DEMO_URL = 'https://remont-lab.online/demo/'


class NetTura(Exception):
    """Тур этой версии не собрать: причина — в тексте."""


def plan_i_result(wd):
    """(plan, result) версии: ответ нейросети (`plan-clean.json`, иначе `plan.json`, как у пачки) и `result.json` сборки листа."""
    opus = sorted(Path(wd).glob('etazhi/run/try-*/opus'))
    if len(opus) != 1:
        raise NetTura('в папке версии не одна папка ответа (%d)' % len(opus))
    plan_p = next((p for p in (opus[0] / 'plan-clean.json', opus[0] / 'plan.json') if p.is_file()), None)
    res_p = Path(wd) / 'result.json'
    if not plan_p or not res_p.is_file():
        raise NetTura('нет plan.json или result.json версии')
    return json.loads(plan_p.read_text(encoding='utf-8')), json.loads(res_p.read_text(encoding='utf-8'))


def kartinki_stranicy(izvestnye, na_demo, kuda='../dimg/'):
    """Пути картинок тура → пути относительно страницы. `izvestnye` — имена файлов, что уже лежат в `dimg/` страницы; `na_demo(путь)` — есть ли
    плитка на /demo. Есть на странице → `../dimg/<имя>`, есть на /demo → как есть (`img/…`), нет нигде → '' (товар без фото, а не битая картинка).
    Правило пачки (`pachka.kartinki`) без копирования файлов: новых картинок на сервер эта функция не кладёт."""
    def f(o):
        if isinstance(o, dict):
            return {k: f(v) for k, v in o.items()}
        if isinstance(o, list):
            return [f(v) for v in o]
        if not (isinstance(o, str) and IMG_RE.fullmatch(o)):
            return o
        name = o[len('img/'):]
        if name in izvestnye:
            return kuda + name
        return o if na_demo(o) else ''
    return f


def _sku_s_pid(o):
    """Все карточки товара (`sku` с `pid`) внутри тура, на любой глубине."""
    if isinstance(o, dict):
        sk = o.get('sku')
        if isinstance(sk, dict) and sk.get('pid'):
            yield sk
        for v in o.values():
            yield from _sku_s_pid(v)
    elif isinstance(o, list):
        for v in o:
            yield from _sku_s_pid(v)


def foto_iz_tur(papka):
    """pid → {'img', 'swatch'} из готовых туров страницы (`t/d/*.json`). Зачем: у части товаров фото фида не открывается, и пачка докачивала живое фото
    со страницы товара отдельным шагом (`foto2.py`) — в каталоге его нет. Новая версия листа выбирает товары из того же каталога и получила бы их без фото;
    берём то фото, что страница уже показывает у этого товара. Нет папки — пусто (товар без фото остаётся без фото, как в каталоге)."""
    out = {}
    p = Path(os.path.expanduser(papka)) if papka else None
    for f in sorted(p.glob('*.json')) if p and p.is_dir() else []:
        try:
            d = json.loads(f.read_text(encoding='utf-8'))
        except ValueError:
            continue
        for sk in _sku_s_pid(d):
            if sk.get('img') and str(sk['img']).startswith('../dimg/'):
                out.setdefault(sk['pid'], {k: sk[k] for k in ('img', 'swatch') if sk.get(k)})
    return out


def dobavit_foto(tur, foto):
    """Товарам тура без `img` ставит фото из `foto` (см. `foto_iz_tur`); у кого фото есть — не трогает. → tur."""
    for sk in _sku_s_pid(tur):
        f = foto.get(sk['pid'])
        if f and not sk.get('img'):
            sk.update(f)
    return tur


def na_demo_po_seti(vyzov=urllib.request.urlopen):
    """Есть ли плитка на /demo: HEAD к /demo/<путь>. 404 — нет; сеть не ответила — тоже «нет» (не уверены — картинку не обещаем). Ответы запоминаются."""
    kesh = {}

    def est(p):
        if p not in kesh:
            try:
                vyzov(urllib.request.Request(DEMO_URL + p, method='HEAD', headers={'User-Agent': 'check'}), timeout=30)
                kesh[p] = True
            except urllib.error.HTTPError as e:
                kesh[p] = e.code != 404
            except (urllib.error.URLError, OSError):
                kesh[p] = False
        return kesh[p]
    return est


def sobrat_tur(wd, list_, katalog, ctx, kartinki, max_bytes=3_000_000, build=None, save=None, kamery_s=None):
    """Тур версии `wd` листа `list_` → dict (то, что лежит в `t/d/<лист>.json`). `build`/`save` — подмены для теста (по умолчанию `opus_mebel_tur`)."""
    plan, result = plan_i_result(wd)
    if build is None or save is None:
        for p in (str(SCOUT), str(HERE)):
            if p not in sys.path:
                sys.path.insert(0, p)
        import opus_mebel_tur as O
        import trial_bundle as TB
        build, save = build or O.build, save or O.save
        if kamery_s:
            TB.CAMS_ROUND_S, TB.CAMS_MAX_S = min(120.0, float(kamery_s)), float(kamery_s)
    try:
        data, _stats = build('t41-%s' % list_, result, plan, katalog, ctx)
        with tempfile.TemporaryDirectory() as t:
            out = os.path.join(t, 'tur.json')
            save(data, out)
            gotovo = json.loads(Path(out).read_text(encoding='utf-8'))
    except NetTura:
        raise
    except Exception as e:  # noqa: BLE001 — любая причина = «тура нет», версия от этого не пропадает
        raise NetTura('%s: %s' % (type(e).__name__, str(e)[:300]))
    gotovo = kartinki(gotovo)
    if not isinstance(gotovo.get('variants'), list) or not gotovo.get('trial'):
        raise NetTura('в собранном туре нет variants/trial — не формат страницы')
    if len(json.dumps(gotovo, ensure_ascii=False, separators=(',', ':')).encode('utf-8')) > max_bytes:
        raise NetTura('тур больше %d байт' % max_bytes)
    return gotovo


def zagruzit_okruzhenie(nastrojka):
    """Каталог и банк, общие на пачку (читаются один раз за жизнь воркера). `nastrojka` — запись страницы из `dorabotka.json` → `tur`.
    → (katalog, ctx, kartinki). Нет файла каталога — NetTura."""
    kat = Path(os.path.expanduser(nastrojka['katalog']))
    if not kat.is_file():
        raise NetTura('нет файла каталога %s' % kat)
    for p in (str(SCOUT), str(HERE)):
        if p not in sys.path:
            sys.path.insert(0, p)
    import trial_bundle as TB
    dimg = Path(os.path.expanduser(nastrojka.get('dimg') or ''))
    izvestnye = {x.name for x in dimg.iterdir()} if nastrojka.get('dimg') and dimg.is_dir() else set()
    puti = kartinki_stranicy(izvestnye, na_demo_po_seti())
    foto = foto_iz_tur(nastrojka.get('tury'))
    return json.loads(kat.read_text(encoding='utf-8')), TB.default_ctx(), lambda t: dobavit_foto(puti(t), foto)
