"""Шаг `put` — выбор пути товара (одно фото / несколько) и вход конвейера (P0-4/P0-1, `konveyer-noch-razbivka.md` Р3).

Решение о пути принимают ворота ракурсов ветки p6 (`tools/scout/views_gate.py`, `rules/views-gate.json`): тот же код, что стоит перед платным запуском
`trellis_trial`, вызывается здесь, а не пересказывается. Выбор пишется в паспорт (`put`), и галерея больше не решает.

Что делает:
  1. Берёт вырезку товара `<вырезки>/<магазин_товар>.rgba.png` и сверяет её с меткой происхождения (`inputs.json`: `input_png_sha256`). Нет вырезки или метка
     не совпала — `ne_provereno` (чужую или подменённую руками вырезку в конвейер не берём).
  2. Ракурсы (`views_gate.product_views`): данных нет → `ne_provereno`; ≥ 2 пригодных, но вердикта глазом нет → `ne_provereno` (ворота: «кодом не видно открытые
     дверцы / лежащую подушку»); ≥ 2 пригодных и вердикт есть → путь `mv`: берётся ГОТОВЫЙ вход mv (`<mv_входы>/<товар>.rgba.png`: вырезка + zip видов + позы),
     в нём должно быть ≥ 2 разных вида (`views_gate.job_photos`). Нет входа mv (позы не посчитались) → `ne_provereno`: форму по одному фото вместо mv НЕ подставляем.
  3. Обход ворот — только ключ `obhod` {артикул: причина} в `kontekst.dop` (причина записывается в паспорт, путь тогда `odno`, `obhod: true`).
  4. Кладёт выбранный файл как `rgba` (его читают следующие шаги) и пишет поля паспорта `vhod` (sha фото, маски, размеры) и `put` (путь, причина, ракурсы: есть / взято / почему).

`kontekst.dop`: `vyrezki` (папка вырезок + inputs.json, обязательно), `mv_vhody` (папка входов mv), `views_rules` (файл правил ворот; по умолчанию как у ворот),
`obhod` ({артикул: причина}), `razmery` ({номер: {sh, g, v, istochnik}}).
"""
import hashlib
import json
import os
import shutil
import sys
import zipfile

from . import kontrakt as K

SCOUT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if SCOUT not in sys.path:
    sys.path.insert(0, SCOUT)
import views_gate as VG  # noqa: E402  ворота ракурсов (ветка p6)


def _key(nomer: str) -> str:
    return nomer.replace(':', '_', 1)


def _inputs(papka: str) -> dict:
    p = os.path.join(papka or '', 'inputs.json')
    try:
        with open(p, encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _rules(kontekst: K.Kontekst) -> dict:
    return VG.rules((kontekst.dop or {}).get('views_rules'))


def _foto_shas(put: str) -> list[str]:
    """sha каждого РАЗНОГО вида во входе: одиночная вырезка — её sha; с приклеенным zip — sha видов из `transforms.json` (копии одного кадра — один вид)."""
    try:
        with zipfile.ZipFile(put) as z:
            names = set(z.namelist())
            meta = json.loads(z.read('transforms.json')) if 'transforms.json' in names else None
            shas = []
            for f in (meta or {}).get('frames', []):
                if isinstance(f, dict) and f.get('file_path') in names:
                    h = hashlib.sha256(z.read(f['file_path'])).hexdigest()
                    if h not in shas:
                        shas.append(h)
            if shas:
                return shas
    except (zipfile.BadZipFile, OSError, ValueError, KeyError):
        pass
    return [K.sha_fayla(put)]


def vneshnij_vhod(tovar: K.Tovar, kontekst: K.Kontekst) -> dict:
    """Внешний вход шага для хеша (`run.py`): сменилась вырезка, вход mv, правила/вердикты ворот или обход — шаг пересчитывается; нет — стоит 0."""
    dop = kontekst.dop or {}
    k = _key(tovar.nomer)
    sha = {}
    for imya, papka in (('vyrezka', dop.get('vyrezki')), ('mv', dop.get('mv_vhody'))):
        p = os.path.join(papka or '', k + '.rgba.png')
        sha[imya] = K.sha_fayla(p) if papka and os.path.isfile(p) else 'net'
    try:
        sha['pravila'] = K.sha_fayla(dop.get('views_rules') or os.environ.get('VIEWS_GATE_RULES') or VG.RULES)
    except OSError:
        sha['pravila'] = 'net'
    sha['obhod'] = (dop.get('obhod') or {}).get(VG.norm(tovar.nomer), '')
    return sha


def run(tovar: K.Tovar, kontekst: K.Kontekst) -> K.Rezultat:
    dop = kontekst.dop or {}
    k, nomer = _key(tovar.nomer), tovar.nomer
    vyrezki = dop.get('vyrezki')
    if not vyrezki:
        return K.ne_provereno('не задана папка вырезок (kontekst.dop["vyrezki"])')
    cut = os.path.join(vyrezki, k + '.rgba.png')
    if not os.path.isfile(cut):
        return K.ne_provereno(f'нет вырезки товара: {cut} (шаг входа не подготовлен)')
    row = _inputs(vyrezki).get(nomer)
    if not row:
        return K.ne_provereno('у вырезки нет записи с меткой происхождения (inputs.json): чужую вырезку не берём')
    sha_cut = K.sha_fayla(cut)
    if row.get('input_png_sha256') != sha_cut:
        return K.ne_provereno('метка происхождения не совпала с файлом вырезки (файл менялся после записи метки): не берём')
    try:
        r = _rules(kontekst)
    except (OSError, ValueError) as e:
        return K.ne_provereno(f'правила ворот не читаются: {type(e).__name__}: {str(e)[:100]}')
    pv = VG.product_views(nomer, row, r)
    n_av = len(pv['usable'])
    zhurnal = {'est': n_av, 'prigodnye': [u['view'] for u in pv['usable']], 'otvergnuty': pv['rejected'], 'glazom': pv['eye'], 'primechanie': pv['note']}
    chisla = {'rakursov_est': n_av}
    if not pv['known']:
        return K.ne_provereno(f'ракурсы не проверены: {pv["note"]}', chisla=chisla)
    multi = n_av >= int(r['min_usable'])
    mv_papka = dop.get('mv_vhody')
    mv_file = os.path.join(mv_papka, k + '.rgba.png') if mv_papka else ''
    if multi and mv_file and os.path.isfile(mv_file):
        inputs_dir, ist = mv_papka, mv_file
    else:
        inputs_dir, ist = vyrezki, cut
    bypass = [f'{a}={p}' for a, p in (dop.get('obhod') or {}).items()]
    log = []
    errs, rep = VG.check_launch([nomer], {nomer: row}, bypass_items=bypass, r=r, say=lambda *a: log.append(' '.join(str(x) for x in a)), inputs_dir=inputs_dir)
    rep = rep[0] if rep else {}
    verdikt = rep.get('verdict')
    chisla.update(foto_v_zadanii=rep.get('taken', 0))
    zhurnal['vzyato'] = rep.get('taken', 0)
    zhurnal['vzyato_iz'] = rep.get('taken_from', '')
    if verdikt in ('refused', 'unchecked') or errs:
        prichina = rep.get('reason') or '; '.join(errs) or 'ворота ракурсов отказали'
        if multi and not os.path.isfile(mv_file or '/nonexistent') and verdikt == 'refused':
            prichina += f'; готового входа mv нет ({mv_file or "папка mv_vhody не задана"}) — позы не посчитаны, форму по одному фото вместо mv не подставляем'
        return K.ne_provereno(prichina, chisla=chisla)
    if verdikt == 'zagotovka_mv':                                                   # ключа --zagotovka-mv конвейер не передаёт; на всякий случай — не принимаем
        return K.ne_provereno('ворота вернули «заготовка для mv»: итоговую форму по одному фото конвейер не принимает', chisla=chisla)
    obhod = verdikt == 'bypass'
    put = 'mv' if (multi and not obhod) else 'odno'
    if put == 'mv' and rep.get('taken', 0) < 2:
        return K.ne_provereno('путь mv выбран, но в задании меньше двух видов', chisla=chisla)
    if obhod:
        prichina_puti = f'обход ворот с причиной: {rep.get("reason")}'
    elif put == 'mv':
        prichina_puti = f'пригодных ракурсов {n_av} ({", ".join(zhurnal["prigodnye"])}), вердикт глазом есть, в задании {rep.get("taken")} вида: {rep.get("taken_from")}'
    else:
        prichina_puti = f'пригодных ракурсов {n_av}: одно фото законно' + (f' ({pv["note"]})' if pv['note'] else '')
    dst = tovar.novyj_put('rgba')
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(ist, dst)
    vhod = {'foto': _foto_shas(dst), 'maska': K.sha_fayla(dst), 'istochnik': os.path.basename(os.path.dirname(os.path.abspath(ist)))}
    rz = (dop.get('razmery') or {}).get(nomer)
    if rz:
        vhod['razmery'] = rz
    return K.Rezultat(status='proshla', chisla=chisla, vyhod={'rgba': dst},
                      pasport={'vhod': vhod, 'put': {'put': put, 'prichina': prichina_puti, 'rakursy': zhurnal, 'obhod': obhod}})
