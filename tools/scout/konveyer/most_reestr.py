"""Мост «принятый человеком файл конвейера к1 → склад → реестр мешей» (Z203, a12 №7 для a5; проект a9 Z197/Z200).

ЗАЧЕМ. Принятые человеком модели к1 до сайта не доходили: реестр (`salad/ingest_registry.py`) читал только склад Hunyuan, а привязка и выкладка берут файл из реестра.
Мост — одно общее правило на любой товар к1 «одно фото»: проверить, что файл ПРИНЯТ ЧЕЛОВЕКОМ, и положить его на склад в том же виде, что у Hunyuan
(`<склад>/<товар>/<задание>/model.glb` + `manifest.json`); дальше `ingest_registry` (с `INGEST_SRC_EXTRA=<склад>`) вносит его в реестр, привязка и выкладка — как у боевых.

ПРАВИЛА.
  * «Принято» — слово человека (`kto` директор|владелец, `itog` «годен») о ИТОГОВОМ файле (`itog.sha_glb`); о форме или сырой модели решение не переносится
    (`reshenie_cheloveka.naiti`: последняя строка о ЭТОМ файле главнее). Оценки программы (цвет, форма) не бракуют — только предупреждения. Нет слова человека — «не принято»,
    не «брак» (бракует только человек).
  * Файл цел: sha256 = `itog.sha_glb` (подмена после «готово» — отказ), заголовок GLB верный.
  * Размеры — только из карточки магазина (`products.w_cm/d_cm/h_cm`); паспорт к1 их не даёт (у шкафа Ш и Г там перепутаны). Нет карточки или размера — отказ.
  * Фото. Привязка сверяет хеш текущего фото магазина (`product_photo_current.source_sha`) с хешем ревизии; у к1 в паспорте хеш ВЫРЕЗКИ — другой. Поэтому в ключ ревизии
    идёт хеш текущего фото магазина, но только если вырезка сделана с него: адрес источника в паспорте (`vhod.foto_url`) совпал с адресом текущего фото по имени картинки.
    Другая картинка — отказ `foto_izmenilos`. Адрес в паспорте не записан — берём «по договору» (вырезка к1 = главная картинка карточки, `foto_mcp`): принимаем, но с предупреждением
    `foto_adres_ne_zapisan` и пометкой в манифесте; если главная картинка карточки уже другая — тот же отказ.
  * У к1 свой `pipeline` (`k1v1`) и происхождение (`konveyer-k1`): с ключом боевой Hunyuan (`v1`) к1 при том же фото затёр бы её запись («текущее» — по времени файла).
  * Мост НИЧЕГО не пишет в базу и на сайт. Сухой прогон (по умолчанию) не пишет и на диск; `--sklad` кладёт файлы на склад (диск), в БД их вносит `ingest_registry` отдельным шагом.

    python -m tools.scout.konveyer.most_reestr --nomer 112923:123 [--nomera файл] [--sklad ДИР]       # без --sklad — только печать
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
from urllib.parse import unquote, urlsplit

from . import kontrakt as K
from . import proishozhdenie as P
from . import reshenie_cheloveka as RC
from . import stranica_konvejerov as SK

KLYUCH = 'k1'
PIPELINE = 'k1v1'
ORIGIN = 'konveyer-k1'
STATUS = 'accepted'
SKLAD = os.path.expanduser('~/remlab-logs/konveyer-75/prinyato/k1')      # без тильды в константе: реестр и галерея читают склад по абсолютному пути (ч.5, Z208 №6)
SKLAD_K51 = os.path.expanduser('~/remlab-logs/konveyer-75/prinyato/k51')      # отдельный склад: к5.1 не смешивается со складом к1 и с боевой галереей
SKLAD_K5 = os.path.expanduser('~/remlab-logs/konveyer-75/prinyato/k5')      # Z4435: конвейер 5 (TRELLIS.2 + Pixal3D), решения человека лежат под ключом k5 — свой склад, с к1, к5.1, к2 и боевой галереей не смешивается
SKLAD_K2 = os.path.expanduser('~/remlab-logs/konveyer-75/prinyato/k2')      # Z453: к2 («одно фото», K07) — тоже свой склад, с к1, к5.1 и боевой галереей не смешивается
RUBILNIK_K51 = 'MOST_K51'     # Z337: профиль «к5.1» выключен по умолчанию; включает только слово директора (`MOST_K51=1`)
RUBILNIK_K5 = 'MOST_K5'       # Z4435: профиль «к5» выключен по умолчанию; включает только слово директора (`MOST_K5=1`)
RUBILNIK_K2 = 'MOST_K2'       # Z453: профиль «к2» выключен по умолчанию; включает только слово директора (`MOST_K2=1`)
RUBILNIKI = {'k51': RUBILNIK_K51, 'k2': RUBILNIK_K2, 'k5': RUBILNIK_K5}     # у каждого профиля кроме k1 свой рубильник
PROFILI = {'k1': ('k1', 'k1v1', 'konveyer-k1', SKLAD), 'k51': ('k51', 'k51v1', 'konveyer-k51', SKLAD_K51),
           'k2': ('k2', 'k2v1', 'konveyer-k2', SKLAD_K2), 'k5': ('k5', 'k5v1', 'konveyer-k5', SKLAD_K5)}
PREFIKS_ZADANIYA = {'k5': 'k5'}      # Z4479: префикс job_id записи склада. У k5 — свой («k5-<sha12>»); у k1, к5.1 и к2 — как было («k1-»): их склады и записи не меняем. Читатели папок склада по префиксу: orient_k1.PREFIKSY_ZADANIJ
PROFILI_S_VESOM = ('k5',)      # Z4435 (Z4428 п.7): вес модели проверяет мост профиля к5; к1, к5.1 и к2 — как было (их поведение не меняем)
IMYA = 'k1'                    # выбранный профиль (ставит `profil`)
NOMER = re.compile(r'^\d{3,7}:\d{6,25}$')
PSQL = ['docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', os.environ.get('REMLAB_DEVDB_NAME', 'remlab'),
        '-q', '-v', 'ON_ERROR_STOP=1', '-t', '-A', '-F', '\x1f']


def profil(imya: str = 'k1') -> None:
    """Выбрать конвейер моста: ключ решения человека, `pipeline`, происхождение, склад. По умолчанию `k1` (как было); `k51` — только с `MOST_K51=1`; `k2` (Z453, K07) — только с `MOST_K2=1`. `k5` (Z4435, решения человека под ключом k5) — только с `MOST_K5=1`, и мост отказывает модель тяжелее потолка веса.
    Свой `pipeline` (`k51v1`, `k2v1`) и `origin` (`konveyer-k51`, `konveyer-k2`) — запись Hunyuan `v1` и ревизия к1 не затираются; дальше реестр, привязка и ориентация берут их из манифеста."""
    global KLYUCH, PIPELINE, ORIGIN, SKLAD, IMYA
    if imya not in PROFILI:
        raise ValueError(f'нет профиля {imya!r}: {sorted(PROFILI)}')
    if imya != 'k1' and os.environ.get(RUBILNIKI[imya]) != '1':
        raise ValueError(f'профиль {imya} выключен: {RUBILNIKI[imya]}=1 — только по слову директора')
    KLYUCH, PIPELINE, ORIGIN, SKLAD = PROFILI[imya]
    IMYA = imya


# ───────────── чистые правила ─────────────
def _imya_kartinki(u) -> str:
    """Имя картинки в адресе без папок, параметров обработки и расширения: ужатая копия (`…/rs:fit:800:600/…/<имя>.jpg`) и оригинал (`…/<имя>.png`) — одно имя."""
    if not u:
        return ''
    kusok = unquote(urlsplit(str(u)).path.rstrip('/').rsplit('/', 1)[-1])
    return os.path.splitext(kusok)[0].lower()


def adres_odin(a, b) -> bool:
    x = _imya_kartinki(a)
    return bool(x) and x == _imya_kartinki(b)


def _glb_celyj(put: str | None) -> bool:
    """Магия glTF, версия 2, длина в заголовке = размеру файла (та же проверка, что `room_bindings.glb_header_ok`; здесь без импорта БД-кода)."""
    try:
        with open(put, 'rb') as f:
            head = f.read(12)
        return len(head) == 12 and head[:4] == b'glTF' and int.from_bytes(head[4:8], 'little') == 2 \
            and int.from_bytes(head[8:12], 'little') == os.path.getsize(put)
    except (OSError, TypeError):
        return False


def _polozhitelnoe(v) -> bool:
    try:
        return float(v) > 0
    except (TypeError, ValueError):
        return False


RT_WEIGHT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rules', 'rt-weight.json')


def maks_bajt() -> int:
    """Потолок веса модели для сайта — ТО ЖЕ ЕДИНСТВЕННОЕ место, что у шага упаковки и проверки P-040: `rules/rt-weight.json:max_bytes` (путь можно подменить `RT_WEIGHT_RULES`, как у `runtime_mesh.weight_rule`).
    Числа 5 МБ в этом файле нет. Нет правила или число не целое > 0 — ValueError (молча не пропускаем)."""
    p = os.environ.get('RT_WEIGHT_RULES') or RT_WEIGHT
    with open(p, encoding='utf-8') as f:
        v = json.load(f).get('max_bytes')
    if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
        raise ValueError(f'{p}: max_bytes — целое > 0')
    return v


def reshit(papka: str, pasport: dict, kartochka: dict | None, foto: dict | None, naiti=None, nomer_arg: str | None = None) -> dict:
    """→ {'nomer', 'prinyato', 'prichiny': [код], 'predupr': [код], 'zapis': {…} | None, 'glb': путь | None}. Ничего не пишет.
    `kartochka` — {'w_cm','d_cm','h_cm','cat_role','image_url_hd'}; `foto` — {'url','sha'} текущего фото магазина; `naiti` — как `reshenie_cheloveka.naiti`;
    `nomer_arg` — номер, по которому выбраны карточка и фото (аргумент): номер в паспорте другой — отказ `nomer_pasporta_ne_sovpadaet` (Z208 №4)."""
    naiti = naiti or RC.naiti
    nomer = str(pasport.get('nomer') or '')
    vhod = pasport.get('vhod') or {}
    r = {'nomer': nomer, 'papka': papka, 'prinyato': False, 'prichiny': [], 'predupr': [], 'zapis': None, 'glb': None}
    pr = r['prichiny']
    if nomer_arg is not None and nomer != nomer_arg:
        pr.append(f'nomer_pasporta_ne_sovpadaet: в паспорте {nomer or "пусто"}, спрошен {nomer_arg}')
    if (pasport.get('put') or {}).get('put') != 'odno':
        pr.append('ne_odno_foto')
    pochemu = P.pochemu_ne_gotovo(papka, pasport)
    glb = P.fajl_shaga(papka, pasport)
    if pochemu:
        pr.append('net_gotovogo_fajla: ' + pochemu)
    elif not _glb_celyj(glb):
        pr.append('fajl_ne_glb')
    else:
        r['glb'] = glb
        if IMYA in PROFILI_S_VESOM and os.path.getsize(glb) > maks_bajt():
            pr.append('model_tyazhelee_potolka: %.1f МБ при потолке %.1f МБ (P-040, rt-weight.json:max_bytes) — на склад не кладём' % (os.path.getsize(glb) / 1048576, maks_bajt() / 1048576))
        res = naiti(KLYUCH, nomer, [glb])
        if not res:
            pr.append('net_resheniya_cheloveka')
        elif res.get('vid') != 'ok':
            pr.append('chelovek_ne_prinyal:' + str(res.get('vid')))
        elif str(res.get('kto') or '').lower() not in SK.ODOBRYAYUT:
            pr.append('reshil_ne_chelovek:' + str(res.get('kto')))
    if not kartochka:
        pr.append('net_kartochki')
    else:
        for k in ('w_cm', 'd_cm', 'h_cm'):
            if not _polozhitelnoe(kartochka.get(k)):
                pr.append('net_razmerov_kartochki:' + k[0])
    osnovanie = None
    if not foto or not foto.get('sha'):
        pr.append('net_foto_magazina')
    elif vhod.get('foto_url'):
        osnovanie = 'adres'
        if not adres_odin(vhod['foto_url'], foto.get('url')):
            pr.append('foto_izmenilos')
    else:
        osnovanie = 'po_dogovoru_image_url_hd'
        r['predupr'].append('foto_adres_ne_zapisan')
        if kartochka and not kartochka.get('image_url_hd'):
            r['predupr'].append('net_image_url_hd_foto_ne_sverena')       # главной картинки карточки нет — сверять не с чем: не тихо (Z208 №5)
        elif kartochka and not adres_odin(kartochka['image_url_hd'], foto.get('url')):
            pr.append('foto_izmenilos')
    for z in pasport.get('shagi') or []:
        if z.get('status') not in ('proshla', 'ne_primenyaetsya'):
            r['predupr'].append(f"shag_{z.get('imya')}:{z.get('status')}")        # оценка программы — справка, на «принято» не влияет
    if pr:
        return r
    sha = K.sha_fayla(glb)
    r['prinyato'] = True
    r['zapis'] = {
        'sku': nomer, 'job_id': PREFIKS_ZADANIYA.get(IMYA, 'k1') + '-' + sha[:12], 'seed': int((pasport.get('gen') or {}).get('seed') or 0), 'role': kartochka.get('cat_role'),
        'pipeline_version': PIPELINE, 'origin': ORIGIN, 'status': STATUS, 'glb_sha256': sha,
        'input': {'input_hash': str(foto['sha'])[:16], 'image_url': foto.get('url'),
                  'dims_cm': {'w': float(kartochka['w_cm']), 'd': float(kartochka['d_cm']), 'h': float(kartochka['h_cm'])},
                  'cutout_sha256': (vhod.get('foto') or [None])[0], 'foto_osnovanie': osnovanie},
        'reshenie': {'kto': str(res.get('kto')), 'pochemu': res.get('pochemu') or ''},
        'istochnik': {'konveyer': KLYUCH, 'pasport': os.path.join(papka, 'pasport.json'), 'glb': glb,
                      'versiya_koda': pasport.get('versiya_koda'), 'graf_sha': (pasport.get('gen') or {}).get('graf_sha')},
    }
    return r


# ───────────── склад на диске ─────────────
def _atomno(put: str, data: bytes) -> None:
    tmp = f'{put}.{os.getpid()}.tmp'
    with open(tmp, 'wb') as f:
        f.write(data)
    os.replace(tmp, put)


def manifest(zapis: dict) -> dict:
    """Манифест в виде Hunyuan (`sku`, `job_id`, `seed`, `role`, `input.{input_hash,image_url,dims_cm}`) + поля реестра (`registry_*`: свой pipeline, происхождение, статус)."""
    return {'sku': zapis['sku'], 'job_id': zapis['job_id'], 'seed': zapis['seed'], 'role': zapis['role'],
            'pipeline_version': zapis['pipeline_version'], 'input': zapis['input'], 'glb_sha256': zapis['glb_sha256'],
            'reshenie': zapis['reshenie'], 'istochnik': zapis['istochnik'],
            'registry_pipeline': zapis['pipeline_version'], 'registry_origin': zapis['origin'], 'registry_status': zapis['status']}


def na_sklad(sklad: str, zapis: dict, glb: str) -> str:
    """Файл, который принял человек, → `<склад>/<товар>/<задание>/` (`model.glb`, `manifest.json`, `sha256.txt`). Только диск, не БД.
    Чужой файл (sha не тот) или другой файл на месте — ValueError, ничего не затираем."""
    sha = zapis['glb_sha256']
    if K.sha_fayla(glb) != sha:
        raise ValueError(f'sha файла {glb} не равна принятой {sha[:12]}: кладу только тот файл, что принял человек')
    kuda = os.path.join(os.path.expanduser(sklad), zapis['sku'].replace(':', '_'), zapis['job_id'])
    model = os.path.join(kuda, 'model.glb')
    if os.path.exists(model):
        if K.sha_fayla(model) != sha:
            raise ValueError(f'на складе {model} другой файл (sha не равна принятой {sha[:12]}): не затираю')
    else:
        os.makedirs(kuda, exist_ok=True)
        tmp = f'{model}.{os.getpid()}.tmp'
        shutil.copyfile(glb, tmp)
        os.replace(tmp, model)
    _atomno(os.path.join(kuda, 'manifest.json'), json.dumps(manifest(zapis), ensure_ascii=False, indent=1).encode('utf-8'))
    _atomno(os.path.join(kuda, 'sha256.txt'), f'{sha}  model.glb\n'.encode('utf-8'))
    return kuda


def _perepisat_status(kuda: str, status: str, pochemu: str) -> None:
    mp = os.path.join(kuda, 'manifest.json')
    with open(mp, encoding='utf-8') as f:
        man = json.load(f)
    man['registry_status'] = status
    man['otzyv'] = pochemu
    _atomno(mp, json.dumps(man, ensure_ascii=False, indent=1).encode('utf-8'))


def kandidaty_otzyva(sklad: str, naiti=None) -> list[dict]:
    """Принятые мостом файлы на складе, о которых человек теперь думает иначе (Z208 №2): последняя строка о ЭТОМ файле — «брак» → `owner_reject`; «проверить», «?»,
    слово не человека или человек больше о нём не судит → `replace_needed`. Статус `accepted` остаётся, только пока слово «годен» человека жив. Ничего не пишет."""
    naiti = naiti or RC.naiti
    out = []
    for mp in sorted(glob.glob(os.path.join(os.path.expanduser(sklad), '*', '*', 'manifest.json'))):
        try:
            with open(mp, encoding='utf-8') as f:
                man = json.load(f)
        except (OSError, ValueError):
            continue
        if man.get('registry_origin') != ORIGIN or man.get('registry_status') != STATUS:
            continue
        kuda = os.path.dirname(mp)
        res = naiti(KLYUCH, str(man.get('sku') or ''), [os.path.join(kuda, 'model.glb')])
        if res and res.get('vid') == 'ok' and str(res.get('kto') or '').lower() in SK.ODOBRYAYUT:
            continue
        if res and res.get('vid') == 'brak':
            novyj, why = 'owner_reject', 'человек поставил «брак»: ' + str(res.get('pochemu') or '')[:80]
        else:
            novyj, why = 'replace_needed', ('слово человека «%s»' % res.get('vid') if res else 'слова человека о файле больше нет')
        out.append({'sku': man.get('sku'), 'kuda': kuda, 'status': novyj, 'pochemu': why})
    return out


def otozvat(sklad: str, naiti=None) -> list[dict]:
    """Снять `accepted` в манифестах склада по `kandidaty_otzyva`; файл не удаляется. Реестр подхватит статус при следующем `ingest_registry`."""
    itog = kandidaty_otzyva(sklad, naiti)
    for x in itog:
        _perepisat_status(x['kuda'], x['status'], x['pochemu'])
    return itog


def vytesnit(sklad: str, zapis: dict) -> list[str]:
    """Принят второй файл того же товара (другой `job_id`): прежние `accepted` того же товара → `replace_needed` (Z208 №8). Текущей в реестре и так служит новейшая модель
    (по mtime файла, а им только что записан новый), но у старой не должно оставаться «принято»."""
    out = []
    for mp in sorted(glob.glob(os.path.join(os.path.expanduser(sklad), zapis['sku'].replace(':', '_'), '*', 'manifest.json'))):
        kuda = os.path.dirname(mp)
        if os.path.basename(kuda) == zapis['job_id']:
            continue
        try:
            with open(mp, encoding='utf-8') as f:
                man = json.load(f)
        except (OSError, ValueError):
            continue
        if man.get('registry_origin') == ORIGIN and man.get('registry_status') == STATUS:
            _perepisat_status(kuda, 'replace_needed', 'принят другой файл этого товара: ' + zapis['job_id'])
            out.append(kuda)
    return out


# ───────────── печать ─────────────
def tablica(itogi: list) -> list[str]:
    """Строка на товар: что появилось бы в реестре или почему не принято."""
    out = []
    for r in itogi:
        if r['prinyato']:
            z = r['zapis']
            t = (f"{r['nomer']} · ПРИНЯТО ({z['reshenie']['kto']}) → склад {z['job_id']}, sha256 {z['glb_sha256'][:16]}, ключ ревизии "
                 f"{z['sku']}|{z['input']['input_hash']}|{z['pipeline_version']}, размеры {z['input']['dims_cm']}")
        else:
            t = f"{r['nomer']} · не принято: " + '; '.join(x[:110] + ('…' if len(x) > 110 else '') for x in r['prichiny'])
        if r['predupr']:
            t += ' · предупреждения: ' + ', '.join(r['predupr'])
        out.append(t + (f" · {r['papka']}" if r.get('papka') else ''))
    return out


# ───────────── чтение базы (только SELECT) ─────────────
def _chtenie(sql: str) -> list[list[str]]:
    r = subprocess.run(PSQL, input='begin read only;\n' + sql + ';\n', capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[:400])
    return [ln.split('\x1f') for ln in r.stdout.strip().split('\n') if ln and ln != 'BEGIN']


def _spisok_sql(nomera) -> str:
    bad = [n for n in nomera if not NOMER.match(n)]
    if bad:
        raise ValueError(f'не номера товара: {bad[:3]}')
    return ','.join("'" + n + "'" for n in nomera)


def iz_bazy(nomera: list[str]) -> tuple[dict, dict]:
    """→ (карточки {номер: {w_cm,d_cm,h_cm,cat_role,image_url_hd}}, фото {номер: {url, sha}}) — SELECT в режиме «только чтение»."""
    if not nomera:
        return {}, {}
    s = _spisok_sql(nomera)
    num = lambda v: float(v) if v not in ('', None) else None  # noqa: E731
    kart = {r[0]: {'w_cm': num(r[1]), 'd_cm': num(r[2]), 'h_cm': num(r[3]), 'cat_role': r[4] or None, 'image_url_hd': r[5] or None}
            for r in _chtenie(f"select shop_mid||':'||external_id, w_cm, d_cm, h_cm, cat_role, image_url_hd from products "
                              f"where shop_mid||':'||external_id in ({s})") if len(r) == 6}
    foto = {r[0]: {'url': r[1], 'sha': r[2]} for r in _chtenie(f"select sku, image_url, source_sha from product_photo_current where sku in ({s})") if len(r) == 3 and r[2]}
    return kart, foto


def pasporta(nomer: str, n: dict | None = None) -> list[str]:
    """Паспорта товара по прогонам к1 из настройки конвейеров."""
    n = n if n is not None else RC._nastrojka()
    k = next((x for x in n.get('konvejery') or [] if x.get('klyuch') == KLYUCH), {})
    return [p for p in (os.path.join(pr, nomer.replace(':', '_'), 'pasport.json') for pr in SK.razvernut(k.get('progony'))) if os.path.isfile(p)]


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--nomer', action='append', default=[])
    ap.add_argument('--nomera', help='файл: номера товаров по строке')
    ap.add_argument('--sklad', nargs='?', const='', help='положить принятые файлы на склад (диск; по умолчанию ничего не пишем; без папки — склад профиля)')
    ap.add_argument('--konveyer', default='k1', choices=sorted(PROFILI), help='k1 (по умолчанию), k51 (нужен MOST_K51=1), k2 (нужен MOST_K2=1) или k5 (нужен MOST_K5=1; потолок веса — rt-weight.json:max_bytes)')
    a = ap.parse_args(argv)
    try:
        profil(a.konveyer)
    except ValueError as e:
        print('отказ:', e)
        return 2
    if a.sklad == '':
        a.sklad = SKLAD
    nomera = list(a.nomer)
    if a.nomera:
        nomera += [x.strip() for x in open(os.path.expanduser(a.nomera), encoding='utf-8') if x.strip()]
    kart, foto = iz_bazy(sorted(set(nomera)))
    itogi = []
    for nomer in nomera:
        try:                                                            # сбой одного номера не прерывает остальных: причина — в итог (Z208 №7)
            puti = pasporta(nomer)
            if not puti:
                itogi.append({'nomer': nomer, 'prinyato': False, 'prichiny': ['net_pasporta_k1'], 'predupr': [], 'zapis': None, 'glb': None})
            for p in puti:
                with open(p, encoding='utf-8') as f:
                    pas = json.load(f)
                itogi.append(reshit(os.path.dirname(p), pas, kart.get(nomer), foto.get(nomer), nomer_arg=nomer))
        except (OSError, ValueError, KeyError, TypeError) as e:
            itogi.append({'nomer': nomer, 'prinyato': False, 'prichiny': [f'oshibka_nomera: {type(e).__name__}: {str(e)[:120]}'], 'predupr': [], 'zapis': None, 'glb': None})
    print('\n'.join(tablica(itogi)))
    if a.sklad:
        for r in itogi:
            if r['prinyato']:
                try:
                    print('склад:', na_sklad(a.sklad, r['zapis'], r['glb']))
                    for k in vytesnit(a.sklad, r['zapis']):
                        print('  заменён прежний принятый файл этого товара:', k)
                except (OSError, ValueError) as e:                      # чужой файл на месте — отказ по номеру, остальные идут дальше
                    print(f"склад: {r['nomer']} · ОТКАЗ записи: {str(e)[:200]}")
        for x in otozvat(a.sklad):
            print(f"отзыв: {x['sku']} → {x['status']} ({x['pochemu']})")
    else:
        for x in kandidaty_otzyva(SKLAD):
            print(f"отозвался бы: {x['sku']} → {x['status']} ({x['pochemu']})")
        print('(сухой прогон: на диск и в базу ничего не записано)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
