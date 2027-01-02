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

Отказы ДО генерации (совет 91 § 3, 0 долл.): тип не 3D (ковёр, картина — `no_3d_gate`), нет ни одного размера, пустая маска, нет пригодного фото → `ne_proshla` с причиной
словами словаря `povtor.py` (пустая вырезка → рычаг «следующее фото»; остальное — стоп без трат). Нет данных (роль, размеры не переданы, ракурсы не проверены) → `ne_provereno`.
Размеры — тем же критерием, что у шага «форма» (ей нужны все три габарита: ширина, высота, глубина; иначе «нет размеров карточки» уже ПОСЛЕ платной генерации — прогон A 12.12, 112923:17736135220876328671, 0,023 долл.):
меньше трёх габаритов и нет `dop['kartochki'][номер]` (razmery_sm или params), из которых форма их достроит → `ne_proshla` «нет размеров в карточке» до генерации.
Попытка переделки — `tovar.popytka` (плоский словарь `povtor.py`; читаем foto_glavnoe, seed_formy_plus, seed_tekstury_plus, put): `foto_glavnoe` > 0 берёт `<вырезки>/<товар>.f<N>.rgba.png` (метка — `inputs.json[товар].foto_dop[N].input_png_sha256`),
`put: "mv"` без второго ракурса — `ne_proshla`; попытка в хеш входа идёт через `shagi.json` (`popytka`), в `vneshnij_vhod` — только размеры. В паспорт `put` для `povtor.py`: `rakursov_raznyh`, `foto_vsego`, `vrashchayushcheesya` (из строки входа).
`foto_vsego` = сколько фото карточки можно взять главным: не меньше пригодных по воротам ракурсов и не меньше 1 + число подряд идущих `foto_dop` (у tvoydom/hoff ворота видят одно фото, а другие лежат в `foto_dop`; Z4492); `rakursov_raznyh` от `foto_dop` не зависит — ворота ракурсов и путь mv не меняются.

`kontekst.dop`: `vyrezki` (папка вырезок + inputs.json, обязательно), `mv_vhody` (папка входов mv), `views_rules` (файл правил ворот; по умолчанию как у ворот),
`obhod` ({артикул: причина}), `razmery` ({номер: {sh, g, v, istochnik}}).
`nalichie` ({номер: {v_nalichii: bool, na_datu: "ГГГГ-ММ-ДД"}}) — наличие из products.in_stock; читается ТОЛЬКО при `rules/put-nalichie.json → on` (по умолчанию выкл): свежая запись «нет в наличии» → `ne_provereno` без вырезки и трат (Z4569).
"""
import datetime
import glob
import hashlib
import json
import os
import re
import shutil
import sys
import zipfile

from . import kodom as KD
from . import razmery_istochniki as RI
from . import kontrakt as K

SCOUT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if SCOUT not in sys.path:
    sys.path.insert(0, SCOUT)
import views_gate as VG  # noqa: E402  ворота ракурсов (ветка p6)
from . import klass_foto as KF  # noqa: E402
import no_3d_gate as NG  # noqa: E402  тип не 3D (ковёр, картина): единый сторож
import asset_strategy as AS  # noqa: E402  канон `no_3d_roles` — единственный список ролей «рисует код»
import dimless as DL  # noqa: E402  текстиль без высоты по природе — единый источник правила «2 из 3»
from tools.scout.konveyer import zerkalo_zalivka as ZZ  # noqa: E402  зеркало на фасаде — ровным тоном до генерации
import views_glaz as VGL  # noqa: E402  «глаз» нейросетью вместо ручных записей verdicts (T-20261212-06): одна точка вызова ниже


NALICHIE_PRAVILA = os.path.join(SCOUT, 'rules', 'put-nalichie.json')
NALICHIE_UMOLCH = {'on': False, 'srok_dnej': 3}


def nalichie_pravila(put: str | None = None) -> dict:
    """Рубильник «товар не в наличии — модель не делаем» (Z4569): одно место — rules/put-nalichie.json (on, srok_dnej). Файла нет/не читается → выкл."""
    p = put or os.environ.get('PUT_NALICHIE_RULES') or NALICHIE_PRAVILA
    try:
        with open(p, encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    out = dict(NALICHIE_UMOLCH)
    out.update({k: v for k, v in (d if isinstance(d, dict) else {}).items() if not k.startswith('_')})
    return out


def nalichie_zapis(dop: dict, nomer: str, pr: dict) -> tuple:
    """→ (v_nalichii: bool | None, aktualno: bool, na_datu). None — данных нет (нет записи, не bool, нет/кривая дата при сроке > 0, запись старше срока): шаг работает как раньше, это не отказ.
    Сегодня — dop['segodnya'] (для тестов) или дата машины."""
    zap = ((dop or {}).get('nalichie') or {}).get(nomer)
    if not isinstance(zap, dict) or not isinstance(zap.get('v_nalichii'), bool):
        return None, False, None
    na_datu = zap.get('na_datu')
    srok = pr.get('srok_dnej')
    if isinstance(srok, (int, float)) and not isinstance(srok, bool) and srok > 0:
        try:
            seg = datetime.date.fromisoformat(str((dop or {}).get('segodnya') or datetime.date.today().isoformat()))
            dn = (seg - datetime.date.fromisoformat(str(na_datu))).days
        except ValueError:
            return None, False, na_datu
        if dn < 0 or dn > srok:
            return None, False, na_datu
    return zap['v_nalichii'], True, na_datu


def _net_v_nalichii(dop: dict, nomer: str):
    """Результат ne_provereno, если рубильник включён и свежая запись говорит «нет в наличии»; иначе None (шаг идёт как раньше)."""
    pr = nalichie_pravila((dop or {}).get('nalichie_pravila'))
    if pr.get('on') is not True:
        return None
    v, aktualno, na_datu = nalichie_zapis(dop, nomer, pr)
    if v is False and aktualno:
        return K.ne_provereno(f'нет в наличии (на {na_datu}) — модель не делаем', chisla={'v_nalichii': 0})
    return None


def _key(nomer: str) -> str:
    return nomer.replace(':', '_', 1)


STROKA_FOTO = os.path.join('put-foto', 'stroka.json')      # в папке товара: строка inputs.json под вырезку другого фото


def stroka_popytki(tovar, row, rgba):
    """Строка inputs.json под ту вырезку, которую шаг put положил товару: главное фото — строка входа, другое фото (переделка) — своя, из папки товара.
    Ни одна метка не совпала — строка входа как есть: сверка метки дальше откажет. Читают все, кто отдаёт вырезку в форму или краску."""
    if not row or not rgba or not os.path.isfile(rgba) or not getattr(tovar, 'papka', None):
        return row
    sha = K.sha_fayla(rgba)
    if row.get('input_png_sha256') in (None, sha):
        return row
    try:
        with open(os.path.join(tovar.papka, STROKA_FOTO), encoding='utf-8') as f:
            svoya = json.load(f)
    except (OSError, ValueError):
        return row
    return svoya if svoya.get('input_png_sha256') == sha else row


def _foto_dop_chislo(row: dict) -> int:
    """Сколько ДРУГИХ фото карточки можно взять главным: подряд идущие №1, №2, … в `inputs.json[товар].foto_dop`, у каждого есть метка `input_png_sha256`. Дыра в нумерации (№2 нет, №3 есть) обрывает счёт:
    `foto_glavnoe` ходит по порядку, недостижимые номера рычагу обещать нельзя. Это кандидаты на ГЛАВНОЕ фото, а не ракурсы для mv — ворота ракурсов их не считают."""
    dop = row.get('foto_dop')
    if not isinstance(dop, dict):
        return 0
    k = 0
    while isinstance(dop.get(str(k + 1)), dict) and dop[str(k + 1)].get('input_png_sha256'):
        k += 1
    return k


def _narezat(tovar, row: dict, role: str, pv: dict, r: dict, n: int, dst: str, pravila_vorot) -> tuple:
    """Вырезка другого фото №n из пригодных ракурсов тем же модулем, что главного (бесплатно) → (строка, '') или (None, причина)."""
    drugie = [u['view'] for u in pv['usable'] if u.get('view') not in ('v0.png', 'card')]
    if n > len(drugie):
        return None, f'пригодных других фото {len(drugie)}, нужно №{n}'
    from . import vhod_mcp as VM
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    return VM.vhod_iz_mcp(tovar.nomer, role, row, VG.foto_dir(r), dst, pravila_vorot, kadr=drugie[n - 1])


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


def _vrashchaetsya(row: dict, r: dict) -> bool:
    """Вращающееся кресло — только одно фото (канва): на разных фото основание повёрнуто по-разному, mv собирает лишние ролики. Правило — views-gate.json «vrashchayushcheesya»."""
    if row.get('vrashchayushcheesya'):
        return True
    p = r.get('vrashchayushcheesya') or {}
    rol = str(row.get('role') or '').lower()
    if rol in p.get('roli_vsegda', ()):
        return True
    return rol in p.get('roli_po_imeni', ()) and bool(re.search(p.get('imya') or '(?!)', str(row.get('name') or ''), re.I))


def _foto_ok_iz_vhoda(row: dict, pv: dict) -> tuple:
    """З4: `row['foto_ok']` (пишет вход 1а, `vhod_mcp.foto_ok`) → `pv['usable']` вместо живого пересчёта ворот. Хоть один файл изменился (нет файла / хеш не тот) — список устарел,
    берём живые ворота, причина в журнале. Список и живые ворота расходятся — берём список, расхождение в журнале (`foto_ok_rashozhdenie`). → (pv, поля журнала)."""
    spisok = row.get('foto_ok')
    if not isinstance(spisok, list):
        return pv, {}
    ok = []
    for e in spisok:
        p = str((e or {}).get('path') or '')
        if not (os.path.isfile(p) and e.get('sha256') == K.sha_fayla(p)):
            return pv, {'foto_ok_iz': 'zhivye_vorota', 'foto_ok_ustarelo': str((e or {}).get('view') or p)}
        ok.append({'view': e['view'], 'path': p})
    zhivye = [u['view'] for u in pv['usable']]
    info = {'foto_ok_iz': 'vhod_1a', 'foto_ok': [u['view'] for u in ok]}
    if sorted(zhivye) != sorted(u['view'] for u in ok):
        info['foto_ok_rashozhdenie'] = {'vhod': [u['view'] for u in ok], 'zhivye_vorota': zhivye}
    return {**pv, 'usable': ok}, info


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

def popytka_tovara(tovar) -> dict:
    """Параметры попытки переделки — ОДИН договор (приёмка 94, P1-1): плоский накопительный словарь `povtor.parametry_popytki` в `tovar.popytka`; шаг читает только
    `tovar.popytka.get('<ключ>')` с ключами povtor.py: foto_glavnoe, seed_formy_plus, seed_tekstury_plus, put. Нет попытки (первая генерация) — нули.
    В хеш входа шага попытка идёт не отсюда: ключи на шаг — в `shagi.json` (поле `popytka`), хеш считает `run.py`."""
    p = getattr(tovar, 'popytka', None)
    if not isinstance(p, dict):
        p = {}
    return {'foto': int(p.get('foto_glavnoe') or 0), 'seed': int(p.get('seed_formy_plus') or 0),
            'seed_tex': int(p.get('seed_tekstury_plus') or 0), 'put': p.get('put') or None}


def _razmery(dop: dict, row: dict, nomer: str):
    """→ (словарь размеров или None, источник данных есть ли). Размеры — из `dop["razmery"][номер]`, иначе из строки входа."""
    mapa = dop.get('razmery')
    rz = (mapa or {}).get(nomer) if isinstance(mapa, dict) else None
    rz = rz or row.get('razmery')
    return rz, (isinstance(mapa, dict) or 'razmery' in row)


def _razmerov(rz) -> int:
    """Сколько из трёх габаритов (sh, g, v) известно. Подушка, настенная полка — в карточке два: это не «нет размеров», пропорции по двум всё равно проверяются."""
    n = 0
    for x in ('sh', 'g', 'v'):
        try:
            n += float((rz or {})[x]) > 0
        except (TypeError, KeyError, ValueError):
            pass
    return n


def kodom_tekst(role) -> str:
    """Строка канона (`asset_strategy.NO_3D_LINE`) + «плоскость рисует код» (ковёр — procedural_plane, картина — wall_art): не «не годен», а не для нейросети."""
    return AS.NO_3D_LINE.format(role=role) + '; плоскость рисует код (ковёр — procedural_plane, картина — wall_art), в нейросеть не идёт'


def _kodom(role) -> bool:
    """Роль из канона `no_3d_roles` (rules/asset-strategies.json; ковёр, картина): модель не делаем, плоскость рисует код. Своего списка ролей здесь нет."""
    return bool(AS.is_no_3d(role))


def _tekstil_2_iz_3(role, rz) -> bool:
    """Текстиль без высоты по природе (`dimless.bez_vysoty_po_prirode`: подушка, плед, шторы) и известны ширина с глубиной: 2 из 3 достаточно (слово владельца TG 5048)."""
    if not DL.bez_vysoty_po_prirode(role):
        return False
    try:
        return float((rz or {}).get('sh') or 0) > 0 and float((rz or {}).get('g') or 0) > 0 and not float((rz or {}).get('v') or 0) > 0
    except (TypeError, ValueError):
        return False


def _forma_dostroit(kontekst, nomer: str) -> bool:
    """Достроит ли шаг «форма» габариты сам — по ЕГО же коду (`shag_forma.kartochka`): из dop["kartochki"][номер] (razmery_sm / params). Паспорт put ещё не записан — подставной товар без паспорта."""
    from types import SimpleNamespace
    from . import shag_forma as F
    return bool(F.kartochka(SimpleNamespace(nomer=nomer, papka=os.path.join(os.sep, 'nonexistent-put-probe')), kontekst).get('card_cm'))


def _kak_est(path: str, row: dict, r: dict) -> str:
    """'' — вход не «как есть» (резали сетью) или чистая родная альфа класса «готово»; иначе причина."""
    if ((row.get('origin') or {}).get('mask') or {}).get('source') != 'divan-mcp-alpha':
        return ''
    if row.get('klass') != 'gotovo':
        return f'класс кадра «{row.get("klass") or "не определён"}», а не «готово»'
    try:
        from PIL import Image
        with Image.open(path) as im:
            return KF.kak_est_mozhno(im, r)
    except OSError as e:
        return f'вырезка не читается ({type(e).__name__})'


def priznaki_ne_tovar(path: str, size: int = 480) -> dict | None:
    """Признаки формы вырезки для слоя «не товар» (Z4561, замер на 217 вырезках): `fill` — доля силуэта в прямоугольнике его рамки, `black` — доля почти чёрного (макс. канал < 40) внутри силуэта.
    Только PIL (без numpy, шаг идёт и там, где numpy нет); мерка на миниатюре ≤ `size` px, маска — альфа > 127. Пустая маска или не читается → None."""
    from PIL import Image, ImageChops
    try:
        with Image.open(path) as im0:
            im = im0.convert('RGBA')
    except OSError:
        return None
    im.thumbnail((size, size))
    r, g, b, a = im.split()
    maska = a.point(lambda v: 255 if v > 127 else 0)
    bbox = maska.getbbox()
    if not bbox:
        return None
    ploshchad = (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])
    v_maske = maska.histogram()[255]
    temnoe = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v < 40 else 0)
    chernoe = ImageChops.darker(temnoe, maska).histogram()[255]
    return {'fill': round(v_maske / ploshchad, 3), 'black': round(chernoe / v_maske, 3)}


def ne_tovar_kod(role, pr: dict, cfg: dict) -> tuple:
    """Код-слой «главное фото — не товар» (бесплатно): → (подозрение, причина). Пороги — по типам, из правила `views-gate.json → ne_tovar.kod` (список слоёв: `roli`, `fill_min`/`fill_max`, `black_min`);
    тип без слоя не трогаем. Это только «подозрение» (замер Z4561: ложные тревоги 3 из 15 прямоугольных) — кадр не бракуем, решает следующее фото или глаз."""
    rol = str(role or '').lower()
    for sloj in (cfg.get('kod') or []):
        if rol not in [str(x).lower() for x in sloj.get('roli') or []] or not pr:
            continue
        ok = []
        if 'fill_min' in sloj:
            ok.append(pr['fill'] >= float(sloj['fill_min']))
        if 'fill_max' in sloj:
            ok.append(pr['fill'] < float(sloj['fill_max']))
        if 'black_min' in sloj:
            ok.append(pr['black'] >= float(sloj['black_min']))
        if ok and all(ok):
            return True, f'{sloj.get("imya") or "код-слой"}: заполнение рамки {pr["fill"]}, чёрного {pr["black"]}'
    return False, ''


def ne_tovar_glaz(cut: str, role, cfg: dict) -> tuple:
    """Глаз-слой «не товар» — ЗАГОТОВКА (выкл): один вопрос «на кадре предмет целиком, а не упаковка, этикетка, набор с вещами, отражение комнаты?» к `views_glaz` — не подключён
    (не измерен на кадрах директора, Z4561 § 5). Всегда «нет подозрения»; включить его можно только отдельной задачей, когда подключён ответ глаза."""
    return False, ''


def ne_tovar(cut: str, role, cfg: dict) -> tuple:
    """«Главное фото — не товар» (упаковка, набор с вещами, отражение вместо предмета, не тот тип; Z4561, цель 1 №7): → (подозрение, сработавшие слои, причина, признаки).
    Рубильник `cfg.on` (по умолчанию выкл — тогда не зовётся). Вырезка не читается или пуста → нет подозрения (пустую ловит `_vyrezka_pusta`)."""
    pr = priznaki_ne_tovar(cut, int(cfg.get('razmer_px') or 480))
    sloi, prichiny = [], []
    if pr:
        da, pch = ne_tovar_kod(role, pr, cfg)
        if da:
            sloi.append('kod'), prichiny.append(pch)
    da, pch = ne_tovar_glaz(cut, role, cfg)
    if da:
        sloi.append('glaz'), prichiny.append(pch)
    return bool(sloi), sloi, '; '.join(prichiny), pr or {}


def _vyrezka_pusta(path: str) -> bool:
    """Вырезка без единого непрозрачного пикселя — генерировать нечего (рычаг `следующее фото`, 0 долл.)."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            a = im.convert('RGBA').getchannel('A')
            return a.getbbox() is None
    except Exception:  # noqa: BLE001 — не прочли: пустой не объявляем, шаг дальше решит по воротам
        return False


def _ne_proshla(prichina: str, **kw) -> K.Rezultat:
    return K.Rezultat(status='ne_proshla', prichina=prichina, **kw)


def _forma_dlya_poz(nomer: str, dop: dict) -> str:
    """Готовая форма товара для запасного пути поз: `dop['pozy_forma'][nomer]`, иначе папки `dop['pozy_formy']` по порядку (`<k>.glb`, затем самый свежий `<k>-*.glb`); нет — ''."""
    p = (dop.get('pozy_forma') or {}).get(nomer)
    if p:
        return p
    k = _key(nomer)
    for papka in dop.get('pozy_formy') or []:
        papka = os.path.expanduser(papka)
        if os.path.isfile(os.path.join(papka, k + '.glb')):
            return os.path.join(papka, k + '.glb')
        svezhie = sorted(glob.glob(os.path.join(glob.escape(papka), k + '-*.glb')), key=os.path.getmtime)
        if svezhie:
            return svezhie[-1]
    return ''


def vneshnij_vhod(tovar: K.Tovar, kontekst: K.Kontekst) -> dict:
    """Внешний вход шага для хеша (`run.py`): сменилась вырезка, вход mv, правила/вердикты ворот, обход, размеры или попытка товара — шаг пересчитывается; нет — стоит 0."""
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
    forma = _forma_dlya_poz(tovar.nomer, dop)
    if forma and os.path.isfile(forma):                                       # формы нет — хеш прежний; появилась или сменилась — позы считаются заново
        sha['pozy_forma'] = K.sha_fayla(forma)
    if VGL.aktiven(dop, VGL.config(dop.get('glaz_pravila'))):                  # глаз выключен — хеш прежний байт в байт; включён — смена настройки пересчитывает шаг
        sha['glaz'] = K.sha_dannyh(VGL.config(dop.get('glaz_pravila')))
    if ZZ.aktiven(dop, ZZ.config(dop.get('zerkalo_pravila'))):                  # то же для заливки зеркала
        sha['zerkalo'] = K.sha_dannyh(ZZ.config(dop.get('zerkalo_pravila')))
    sha['razmery'] = (dop.get('razmery') or {}).get(tovar.nomer) if isinstance(dop.get('razmery'), dict) else None
    pr_n = nalichie_pravila(dop.get('nalichie_pravila'))
    if pr_n.get('on') is True:                                                 # рубильник выкл — хеш прежний байт в байт; включён — запись наличия и её свежесть пересчитывают шаг
        v_n, akt_n, _ = nalichie_zapis(dop, tovar.nomer, pr_n)
        sha['nalichie'] = [v_n, akt_n]
    return sha


def _pozy(nomer: str, usable: list, cut: str, row: dict, mv_papka: str, dop: dict) -> dict:
    """Позы для входа mv (`pozy.py`): numpy/torch подгружаются только здесь — без них шаг работает как раньше (отказ «нет входа mv» с причиной)."""
    try:
        from . import pozy as P
        r = P.pravila(dop.get('pozy_pravila'))
        return P.posty(nomer, usable, cut, row, mv_papka, r, forma_glb=_forma_dlya_poz(nomer, dop), zapusk=dop.get('pozy_zapusk'))
    except Exception as e:                       # нет numpy/правил — позы не посчитаны, причина в отказе
        return {'status': 'ne_poschitano', 'istochnik': '', 'vidy': [], 'vhod': '', 'prichina': f'позы не посчитаны: {type(e).__name__}: {str(e)[:120]}'}


def run(tovar: K.Tovar, kontekst: K.Kontekst) -> K.Rezultat:
    dop = kontekst.dop or {}
    k, nomer = _key(tovar.nomer), tovar.nomer
    pop = popytka_tovara(tovar)
    vyrezki = dop.get('vyrezki')
    role0 = (_inputs(vyrezki).get(nomer) or {}).get('role') or (dop.get('roli') or {}).get(nomer)       # тип проверяем раньше вырезки: ковёр и картине вырезка не нужна
    if KD.mozhet(role0):                                                        # настенное зеркало и картина — модель кодом (TG 4348/4349)
        r_kod = KD.vhod(tovar, kontekst, role0)
        if r_kod is not None:
            return r_kod
    KD.zabyt(tovar)
    if KD.ploskij(role0, (dop.get('razmery') or {}).get(nomer)):                # ковёр, плед, покрывало, полка-доска — плоскость с фото (TG 5625, 5589)
        r_kov = KD.vhod_kover(tovar, kontekst, role0)
        if r_kov is not None:
            return r_kov
        if not KD.kover(role0):                                                 # ковёр без кадра ловит канон «не 3D» ниже
            return _ne_proshla(f'тип не 3D: «{role0}» — только плоскостью кодом (TG 5589), а кадра для неё нет')
    if _kodom(role0):
        return K.ne_primenyaetsya(kodom_tekst(role0))
    if role0:
        keep0, itog0 = NG.gate([nomer], rows={nomer: {'role': role0}}, say=lambda *a: None, roles_db=lambda s: {}, who='konveyer.put')
        if not keep0 and not itog0.get('no_3d_role_unknown'):
            return _ne_proshla(f'тип не 3D: роль «{role0}» — в 3D не делаем (ковёр; слово владельца TG 4964/4611)')
    r_net = _net_v_nalichii(dop, nomer)                                          # Z4569: нет в наличии (рубильник, свежая запись) — модель не платим; выкл/нет данных — как раньше
    if r_net is not None:
        return r_net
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
    # --- отказы входа ДО генерации (совет 91 § 3): тип не 3D, нет размеров — «не годен с причиной», без трат
    if _kodom(row.get('role')):
        return K.ne_primenyaetsya(kodom_tekst(row.get('role')))
    keep, itog = NG.gate([nomer], rows={nomer: row}, say=lambda *a: None, roles_db=lambda s: {}, who='konveyer.put')
    if not keep:
        if itog.get('no_3d_role_unknown'):
            return K.ne_provereno('роль товара не определена (нет `role` в inputs.json): без роли в 3D не отправляем')
        return _ne_proshla(f'тип не 3D: роль «{row.get("role", "?")}» — в 3D не делаем (ковёр; слово владельца TG 4964/4611)')
    rz, est_dannye = _razmery(dop, row, nomer)
    rz = RI.dobrat(rz, nomer, dop) if est_dannye or rz else rz                     # недостающее: вторая таблица → MCP → страница магазина (TG 5667)
    if not _razmerov(rz) and not est_dannye:
        return K.ne_provereno('размеры не переданы шагу (kontekst.dop["razmery"]): проверить, что они есть, нечем')
    tekstil2 = _tekstil_2_iz_3(role0 or row.get('role'), rz)                      # подушка/плед/шторы без высоты — норма (dimless), высоту даст модель на шаге «форма»
    dekor = DL.mozhno_bez_razmerov(role0 or row.get('role'))                       # напольное — только с тремя мерами, без них лишь декор (владелец TG 5663)
    if _razmerov(rz) < 3 and not dekor and not _forma_dostroit(kontekst, nomer):
        return _ne_proshla(f'нет размеров в карточке: известно {_razmerov(rz)} из 3 габаритов (ширина, высота, глубина) — напольное без всех трёх не пускаем, ждёт размера; генерацию не запускаем')
    if _vyrezka_pusta(cut):
        return _ne_proshla('вырезка пустая: на маске нет ни одного пикселя товара', chisla={'foto_glavnoe': pop['foto']})
    try:
        r = _rules(kontekst)
    except (OSError, ValueError) as e:
        return K.ne_provereno(f'правила ворот не читаются: {type(e).__name__}: {str(e)[:100]}')
    kak_est = _kak_est(cut, row, r)                                                  # классы кадра (TG 5608–5611): родная альфа «как есть» — только класс «готово» и чистая на деле
    if kak_est:
        return K.ne_provereno(f'вход «как есть» не принят: {kak_est} — при сомнении нужна вырезка сетью (шаг входа пересобрать)')
    cfg_nt, ne_t, pop_isxod = r.get('ne_tovar') or {}, {}, pop
    if cfg_nt.get('on') and pop['foto'] == 0:                                        # «главное фото — не товар» (Z4577): подозрение → следующее фото карточки, иначе «нужен глаз»; рубильник выкл — этого кода нет
        role_nt = role0 or row.get('role')
        podozr, sloi, pch_nt, pr_nt = ne_tovar(cut, role_nt, cfg_nt)
        ne_t = {'podozrenie': podozr, 'priznaki': pr_nt}
        if podozr:
            ne_t.update(sloi=sloi, prichina=pch_nt, otkloneno=[])
            vybrano = 0
            for n in range(1, _foto_dop_chislo(row) + 1) if pop['put'] != 'mv' else ():
                alt_nt = os.path.join(vyrezki, f'{k}.f{n}.rgba.png')
                meta_nt = (row.get('foto_dop') or {}).get(str(n)) or {}
                if not os.path.isfile(alt_nt) or meta_nt.get('input_png_sha256') != K.sha_fayla(alt_nt):
                    ne_t['otkloneno'].append(f'№{n}: нет вырезки или метка не совпала')
                    continue
                podozr_n, _, pch_n, _ = ne_tovar(alt_nt, role_nt, cfg_nt)
                if podozr_n:
                    ne_t['otkloneno'].append(f'№{n}: тоже подозрение ({pch_n})')
                    continue
                vybrano = n
                break
            if not vybrano:
                return K.ne_provereno(f'главное фото — не товар: нужен глаз директора ({pch_nt}); другого годного фото нет '
                                      f'(foto_dop: {_foto_dop_chislo(row)}) — не брак, бракует только человек', chisla={'ne_tovar': ne_t})
            ne_t['foto_vzyato'] = vybrano
            pop_isxod, pop = pop, {**pop, 'foto': vybrano}                         # дальше — обычная «попытка: другое главное фото №N» (вырезка и метка уже проверены)
    pv = VG.product_views(nomer, row, r)
    r, pv, glaz = VGL.primenit(nomer, row, r, pv, kontekst)          # «глаз» нейросетью (только если dop['glaz'] и нет ручной записи); сбой → как раньше, ne_provereno ниже
    pv, foto_ok_info = _foto_ok_iz_vhoda(row, pv)                     # З4: список ✓ кадров, записанный входом 1а, главнее живого пересчёта (кадры не менялись — хеши совпали)
    n_av = len(pv['usable'])
    zhurnal = {'est': n_av, 'prigodnye': [u['view'] for u in pv['usable']], 'otvergnuty': pv['rejected'], 'glazom': pv['eye'], 'primechanie': pv['note'], **foto_ok_info}
    chisla = {'rakursov_est': n_av, 'razmerov_iz_3': _razmerov(rz), **VGL.chisla(glaz)}
    if isinstance(rz, dict) and rz.get('rashozhdeniya'):
        chisla['razmery_rashozhdeniya'] = rz['rashozhdeniya']                        # источник добора спорит с заданной мерой карточки: оставлена карточка (Z4494) — виден глазу в паспорте
    if glaz:
        zhurnal['glaz'] = glaz
    if pv.get('kto'):
        zhurnal['kto_smotrel'] = pv['kto']
    if dekor and not tekstil2 and _razmerov(rz) < 3:
        chisla['pometka'] = 'нет размера в MCP — размер не сверен'
    if tekstil2:
        chisla['tretij_s_modeli'] = 'высота: текстиль без высоты по природе — берётся с модели на шаге «форма», не выдумывается'
    if not pv['known']:
        return K.ne_provereno(f'ракурсы не проверены: {pv["note"]}', chisla=chisla)
    bypass = [f'{a}={p}' for a, p in (dop.get('obhod') or {}).items() if VG.norm(a) == VG.norm(nomer)]      # только СВОЙ ключ: чужой ворота считают опечаткой и валят put (приёмка 97 P1-1)
    obhod_nol = ''
    if n_av == 0:
        if not bypass:
            return _ne_proshla(f'нет пригодного фото: ни один кадр карточки не прошёл ворота ракурсов ({pv["note"] or "см. otvergnuty"})', chisla=chisla)
        obhod_nol = bypass[0].partition('=')[2]            # обход этого товара при нуле пригодных (вердикт директора: v0 годен, правило ошиблось) — путь «одно фото» из вырезки (приёмка 97 P1-2)
    multi = n_av >= int(r['min_usable'])
    mv_papka = dop.get('mv_vhody')
    mv_file = os.path.join(mv_papka, k + '.rgba.png') if mv_papka else ''
    inputs_dir, ist = vyrezki, cut
    if pop['put'] == 'mv' and not multi:
        return _ne_proshla(f'нет второго ракурса для mv: пригодных ракурсов {n_av}', chisla=chisla)
    kruzhitsya = _vrashchaetsya(row, r)
    odno_iz_za_vrashcheniya = multi and kruzhitsya                                   # снимаем multi здесь: ни готовый вход mv, ни подсчёт поз такому креслу не нужны
    multi = multi and not kruzhitsya
    if pop['foto'] > 0 and pop['put'] != 'mv':                                      # попытка «следующее/другое главное фото»: одно другое фото вместо первого
        alt = os.path.join(vyrezki, f'{k}.f{pop["foto"]}.rgba.png')
        stage = os.path.join(tovar.papka, 'put-foto')
        ist = os.path.join(stage, k + '.rgba.png')
        if os.path.isfile(alt):                                                     # вырезка уже приготовлена входом
            meta = ((row.get('foto_dop') or {}).get(str(pop['foto'])) or {})
            if meta.get('input_png_sha256') != K.sha_fayla(alt):
                return K.ne_provereno(f'у фото №{pop["foto"]} нет метки происхождения или она не совпала (inputs.json: foto_dop): не берём')
            if cfg_nt.get('on') and not ne_t.get('foto_vzyato'):                   # переделка сама просит другое фото (рычаг povtor) — его тоже проверяем на «не товар»
                podozr_a, sloi_a, pch_a, pr_a = ne_tovar(alt, role0 or row.get('role'), cfg_nt)
                ne_t = {'podozrenie': podozr_a, 'priznaki': pr_a, 'foto_popytki': pop['foto']}
                if podozr_a:
                    return K.ne_provereno(f'фото №{pop["foto"]} — тоже не товар: нужен глаз директора ({pch_a}) — не брак, бракует только человек', chisla={'ne_tovar': {**ne_t, 'sloi': sloi_a, 'prichina': pch_a}})
            os.makedirs(stage, exist_ok=True)
            shutil.copyfile(alt, ist)
            stroka = {**row, **meta}
        else:                                                                       # режем сами: раньше такую вырезку не готовил никто, рычаг был мёртв (14.12)
            try:
                stroka, pochemu = _narezat(tovar, row, role0 or row.get('role'), pv, r, pop['foto'], ist, dop.get('views_rules'))
            except Exception as e:  # noqa: BLE001 — нет сети вырезки, битый кадр: не брак товара
                return K.ne_provereno(f'вырезка фото №{pop["foto"]} не посчиталась: {type(e).__name__}: {str(e)[:150]}')
            if not stroka:
                return _ne_proshla(f'нет пригодного фото: {pochemu}', chisla=chisla)
        if _vyrezka_pusta(ist):
            return _ne_proshla(f'вырезка пустая: фото №{pop["foto"]} без пикселей товара', chisla=chisla)
        with open(os.path.join(tovar.papka, STROKA_FOTO), 'w', encoding='utf-8') as f:
            json.dump(stroka, f, ensure_ascii=False, indent=1)
        inputs_dir = stage
        bypass = [*bypass, f'{VG.norm(nomer)}=переделка: другое главное фото №{pop["foto"]} (совет 91, слово владельца TG 5545)']
        multi = False
    elif multi and mv_file and os.path.isfile(mv_file):
        inputs_dir, ist = mv_papka, mv_file
    pozy_otvet = None
    if multi and mv_file and not os.path.isfile(mv_file) and inputs_dir == vyrezki and dop.get('pozy') is not False:     # позы САМИ (T-20261212-pozy): VGGT по фото, силуэт формы — запасной
        pozy_otvet = _pozy(nomer, pv['usable'], cut, row, mv_papka, dop)
        if pozy_otvet['status'] == 'ok' and os.path.isfile(mv_file):
            inputs_dir, ist = mv_papka, mv_file
    ne_mv = ''                                                                      # совет 315 P1: 2+ фото, позы не посчитались → модель по ОДНОМУ фото с пометкой «не mv: причина», в счёт mv не идёт (TG 5625: брак до модели)
    if odno_iz_za_vrashcheniya:
        ne_mv = 'вращающееся кресло — только одно фото'
        bypass = [*bypass, f'{VG.norm(nomer)}=не mv: {ne_mv}']
    if multi and pv['eye'] and inputs_dir != mv_papka and not (mv_file and os.path.isfile(mv_file)):
        if pop['put'] == 'mv':                                                      # попытка переделки требует именно mv — одним фото её не подменяем
            return K.ne_provereno(f'позы не посчитаны, mv невозможен: {(pozy_otvet or {}).get("prichina") or "нет входа mv"}', chisla=chisla)
        ne_mv = ((pozy_otvet or {}).get('prichina') or f'готового входа mv нет ({mv_file or "папка mv_vhody не задана"})')[:300]
        bypass = [*bypass, f'{VG.norm(nomer)}=не mv: {ne_mv}']
        multi = False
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
        if pozy_otvet and pozy_otvet['status'] != 'ok':
            prichina += f'; {pozy_otvet["prichina"]}'
        return K.ne_provereno(prichina, chisla=chisla)
    if verdikt == 'zagotovka_mv':                                                   # ключа --zagotovka-mv конвейер не передаёт; на всякий случай — не принимаем
        return K.ne_provereno('ворота вернули «заготовка для mv»: итоговую форму по одному фото конвейер не принимает', chisla=chisla)
    obhod = verdikt == 'bypass' or bool(obhod_nol)
    put = 'mv' if (multi and not obhod) else 'odno'
    if put == 'mv' and rep.get('taken', 0) < 2:
        return K.ne_provereno('путь mv выбран, но в задании меньше двух видов', chisla=chisla)
    # P2 приёмки 92: «взято» сверяем и с числом пригодных, не только с «≥ 2» — потерянные виды видны в паспорте
    zhurnal['vzyato_menshe_prigodnyh'] = bool(put == 'mv' and rep.get('taken', 0) < n_av)
    if obhod:
        prichina_puti = f'обход ворот с причиной: {rep.get("reason") or obhod_nol}' + ('; пригодных кадров 0, берём вырезку главного фото' if obhod_nol else '')
    elif put == 'mv':
        prichina_puti = f'пригодных ракурсов {n_av} ({", ".join(zhurnal["prigodnye"])}), вердикт глазом есть, в задании {rep.get("taken")} вида: {rep.get("taken_from")}'
        if zhurnal['vzyato_menshe_prigodnyh']:
            prichina_puti += f' — ВНИМАНИЕ: пригодных {n_av}, во входе mv только {rep.get("taken")}'
    else:
        prichina_puti = f'пригодных ракурсов {n_av}: одно фото законно' + (f' ({pv["note"]})' if pv['note'] else '')
    if inputs_dir != vyrezki and inputs_dir != mv_papka:
        prichina_puti += f'; попытка переделки: другое главное фото №{pop["foto"]}'
    dst = tovar.novyj_put('rgba')
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(ist, dst)
    zerkalo = ZZ.primenit(dst, role0 or row.get('role'), row.get('name') or '', kontekst) if put != 'mv' else {}   # вход mv (несколько видов) не трогаем
    foto = _foto_shas(dst)
    vhod = {'foto': foto, 'maska': K.sha_fayla(dst), 'istochnik': os.path.basename(os.path.dirname(os.path.abspath(ist))), 'razmery': rz}
    pasport_put = {'put': put, 'prichina': prichina_puti, 'rakursy': zhurnal, 'obhod': obhod,
                   'rakursov_raznyh': len(foto) if put == 'mv' else n_av, 'foto_vsego': max(n_av, 1 + _foto_dop_chislo(row)),
                   'vrashchayushcheesya': kruzhitsya, 'popytka': pop_isxod}
    if ne_t:
        pasport_put['ne_tovar'] = ne_t                                              # только при включённом рубильнике: есть ли подозрение, какой слой, какое фото взято вместо главного
    if zerkalo:
        pasport_put['zerkalo'] = zerkalo
    if ne_mv:
        pasport_put['ne_mv'] = ne_mv                                                # пометка модели: сделана по одному фото, в счёт mv не входит
        pasport_put['prichina'] = f'не mv: {ne_mv}; одно фото (главное)'
    if pozy_otvet and pozy_otvet['status'] == 'ok':
        pasport_put['pozy'] = {'istochnik': pozy_otvet['istochnik'], 'prichina': pozy_otvet['prichina'], 'vidy': pozy_otvet['vidy']}
    return K.Rezultat(status='proshla', chisla=chisla, vyhod={'rgba': dst}, pasport={'vhod': vhod, 'put': pasport_put})
