"""Договор частей конвейера (P0-1, `konveyer-noch-razbivka.md` раздел 2). На этом файле стоят все шаги: менять — только по слову директора.

СТАТУС ШАГА — ровно одно из четырёх (`STATUSY`):
  proshla          — проверка выполнена и пройдена;
  ne_proshla       — выполнена и не пройдена (обязательна причина — из словаря `povtor.py`);
  ne_provereno     — нет данных или нет машины (`--suho`, нет файла, сбой сети). НИКОГДА не считается «прошла»;
  ne_primenyaetsya — шаг к товару не относится (причина обязательна: «зеркало — кодом»).

ШАГ — функция `run(tovar: Tovar, kontekst: Kontekst) -> Rezultat`. Вход читает ТОЛЬКО из `tovar.fayl("<имя>")` — файл, записанный
предыдущим шагом (имена — `FAYLY`). Свои файлы пишет в папку товара (`tovar.novyj_put(<имя>)`) и возвращает их в `Rezultat.vyhod`.
Шаг не пишет паспорт и не зовёт другой шаг; поля паспорта верхнего уровня (`vhod`, `put`, `gen`) отдаёт в `Rezultat.pasport`,
запись делает `pasport.py` через `run.py`.

ИТОГ считает `run.py` функцией `schitat_itog` отсюда: «готово» = все обязательные шаги `proshla` или `ne_primenyaetsya` и итоговый
sha файла на диске совпадает с записанным в паспорте. Любая перезапись GLB снимает статусы следующих шагов (`pasport.py`).
"""
import dataclasses
import hashlib
import json
import os
import re
import subprocess

SHEMA = 1                                                                       # версия формата паспорта

STATUSY = ('proshla', 'ne_proshla', 'ne_provereno', 'ne_primenyaetsya')
STATUSY_ITOGA = ('gotovo', 'ne_gotovo', 'ne_provereno')
ZACHTENO = ('proshla', 'ne_primenyaetsya')                                      # что считается выполненным для итога

# логические имена файлов товара → имя на диске (шаг может положить и своё, но логическое имя — из этого списка)
IMYA_FAYLA = {
    'rgba': 'rgba.png',
    'forma_t2': 'forma_t2.glb',          # форма TRELLIS.2 конвейера 5 (лежит в папке прогона, не товара)
    'glb_syroy': 'glb_syroy.glb',
    'glb_forma': 'glb_forma.glb',
    'glb_postavlen': 'glb_postavlen.glb',
    'glb_proekciya': 'glb_proekciya.glb',   # К5.2 P3: форма с цветом, согласованным с фото в развёртке (шаг proekciya, выключен по умолчанию)
    'glb_shvy': 'glb_shvy.glb',
    'glb_cvet': 'glb_cvet.glb',
    'glb': 'glb.glb',
    'glb_tel': 'glb-tel.glb',
    'list': 'list.jpg',
}
FAYLY = tuple(IMYA_FAYLA)
# поставленный файл шага forma (размер карточки и поворот есть, приёмку не прошёл) — единственное, что идёт дальше и при «не проверено»
MOZHNO_BEZ_PROVERKI = ('glb_postavlen',)

SHAGI_PO_UMOLCHANIYU = ('put', 'gen', 'forma', 'cvet', 'upak', 'list')           # порядок живёт в shagi.json; это запас для тестов
POLYA_OT_SHAGA = ('vhod', 'put', 'gen')                                          # поля паспорта верхнего уровня, которые может отдать шаг

SHA_RE = re.compile(r'^[0-9a-f]{64}$')
NOMER_RE = re.compile(r'^(\d+)[:_](\d+)$')                                       # «магазин:хеш» или «магазин_хеш» (имя папки)
KOROTKIJ_RE = re.compile(r'^\d{6}$')


class KontraktError(ValueError):
    """Нарушен договор (плохой статус, нет причины, чужой файл) — это ошибка кода шага, а не брак товара."""


class NetFayla(KontraktError):
    """Шаг просит файл, которого предыдущий шаг не записал. Шаг отвечает на это `ne_provereno`, а не падает."""


class NomerError(ValueError):
    """Номер не разобран или не найден в списке."""


# ---------- номера и папки ----------

def razobrat_nomer(s: str) -> tuple[str, str]:
    m = NOMER_RE.match((s or '').strip())
    if not m:
        raise NomerError(f'не номер «магазин:хеш»: {s!r}')
    return m.group(1), m.group(2)


def polnyj_nomer(s: str) -> str:
    magazin, hesh = razobrat_nomer(s)
    return f'{magazin}:{hesh}'


def korotkij_nomer(nomer: str) -> str:
    """Последние 6 цифр хеша."""
    return razobrat_nomer(nomer)[1][-6:]


def papka_tovara(papka_progona: str, nomer: str) -> str:
    magazin, hesh = razobrat_nomer(nomer)
    return os.path.join(papka_progona, f'{magazin}_{hesh}')


def razreshit_nomer(s: str, polnye=()) -> str:
    """Полный номер — как есть (если дан список `polnye` — он обязан там быть). Короткий (6 цифр) — по списку полных, ровно одно совпадение."""
    s = (s or '').strip()
    polnye = list(polnye)
    if KOROTKIJ_RE.match(s):
        nashli = sorted(p for p in polnye if korotkij_nomer(p) == s)
        if not nashli:
            raise NomerError(f'короткий номер {s} не найден в списке полных ({len(polnye)} номеров)')
        if len(nashli) > 1:
            raise NomerError(f'короткий номер {s} неоднозначен: {", ".join(nashli)}')
        return nashli[0]
    pn = polnyj_nomer(s)
    if polnye and pn not in polnye:
        raise NomerError(f'номер {pn} не найден в списке ({len(polnye)} номеров)')
    return pn


def chitat_spisok(put: str, polnye=()) -> list[str]:
    """Файл номеров: по номеру на строку, `#` — комментарий, пустые пропускаются, повторы убираются с сохранением порядка."""
    out, seen = [], set()
    with open(put, encoding='utf-8') as f:
        for stroka in f:
            stroka = stroka.split('#', 1)[0].strip()
            if not stroka:
                continue
            n = razreshit_nomer(stroka.split()[0], polnye)
            if n not in seen:
                seen.add(n)
                out.append(n)
    return out


# ---------- хеши ----------

def sha_soderzhimogo(put: str) -> str:
    """12 знаков содержимого модели: у GLB всё, кроме блока `asset` (метаданные: версия кода, конвейер), — геометрия, UV, текстуры, материалы, узлы;
    у прочих файлов — байты. Пересборка той же модели даёт тот же отпечаток: по нему решение человека не теряется (урок 1360 п. 6)."""
    with open(put, 'rb') as f:
        b = f.read()
    if b[:4] == b'glTF':
        try:
            n = int.from_bytes(b[12:16], 'little')
            j = json.loads(b[20:20 + n])
            j.pop('asset', None)
            b = json.dumps(j, sort_keys=True).encode() + b[20 + n:]
        except (ValueError, AttributeError):                                    # не разобрался — сравниваем байты целиком
            pass
    return hashlib.sha256(b).hexdigest()[:12]


def te_zhe(karta: dict, shas) -> set:
    """`karta` — `soderzhimoe` паспорта (байтовый sha12 → sha12 содержимого). → `shas` плюс все байтовые отпечатки с тем же содержимым."""
    soderzhimoe = {karta[s] for s in shas if s in karta}
    return set(shas) | {s for s, c in karta.items() if c in soderzhimoe}


def sha_fayla(put: str) -> str:
    h = hashlib.sha256()
    with open(put, 'rb') as f:
        for kusok in iter(lambda: f.read(1 << 20), b''):
            h.update(kusok)
    return h.hexdigest()


def sha_dannyh(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str).encode('utf-8')).hexdigest()


def vhod_sha_shaga(imya_shaga: str, versiya_shaga: str, sha_vhodov: dict) -> str:
    """Хеш входа шага: имя, версия кода шага и sha входных файлов. Сменился любой — шаг пересчитывается, не сменился — стоит 0."""
    return sha_dannyh({'shag': imya_shaga, 'versiya': versiya_shaga, 'vhody': dict(sorted(sha_vhodov.items()))})


def versiya_koda(repo: str | None = None) -> str:
    """git SHA рабочей копии; «-gryaznoe», если в tools/scout/konveyer есть непроведённые правки; нет git — «neizvestno»."""
    repo = repo or os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
    try:
        sha = subprocess.run(['git', '-C', repo, 'rev-parse', 'HEAD'], capture_output=True, text=True, timeout=20).stdout.strip()
        if not re.match(r'^[0-9a-f]{40}$', sha):
            return 'neizvestno'
        gryaz = subprocess.run(['git', '-C', repo, 'status', '--porcelain', '--', 'tools/scout/konveyer'], capture_output=True, text=True, timeout=20).stdout.strip()
        return sha + ('-gryaznoe' if gryaz else '')
    except (OSError, subprocess.SubprocessError):
        return 'neizvestno'


KOD_PARTII = ('tools/scout', 'tools/assets', 'tools/ops', 'salad')            # код и правила, которыми считается партия
NE_KOD = ('tools/scout/rules/dev-disk.json',)                                 # замер диска машины: меняется в рабочей копии сам


def ne_s_main(repo: str | None = None) -> str:
    """'' — из этой копии можно платный прогон: HEAD есть в origin/main и в коде нет непроведённых правок; иначе причина (владелец TG 5677)."""
    repo = repo or os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
    try:
        if subprocess.run(['git', '-C', repo, 'merge-base', '--is-ancestor', 'HEAD', 'origin/main'], capture_output=True, timeout=30).returncode != 0:
            return 'HEAD не в origin/main (ветка не влита, нет origin/main или git)'
        r = subprocess.run(['git', '-C', repo, 'status', '--porcelain', '--untracked-files=all', '--', *KOD_PARTII, *(f':(exclude){p}' for p in NE_KOD)],
                           capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        return f'git не отвечает: {type(e).__name__}'
    if r.returncode != 0:
        return 'git status не отвечает'
    gryaz = [s[3:] for s in r.stdout.splitlines() if '__pycache__' not in s]
    return f'в коде непроведённые правки: {", ".join(gryaz[:4])}' if gryaz else ''


# ---------- товар, контекст, результат ----------

@dataclasses.dataclass
class Tovar:
    nomer: str                                                                  # полный «магазин:хеш»
    papka: str                                                                  # папка товара: <прогон>/<магазин>_<хеш>
    fayly: dict = dataclasses.field(default_factory=dict)                       # логическое имя → путь; заполняет run.py из паспорта
    popytka: dict = dataclasses.field(default_factory=dict)                     # параметры текущей попытки по шагам {шаг: {...}}; ставит run.py (петля переделки), шаг читает свою часть
    razresheno: frozenset | None = None                                         # имена, которые шаг вправе читать (`vhod` из shagi.json); None — без ограничения (тесты)
    postavlen_pri_neproverennom: bool = True                                    # False — за формой платный шаг по её файлу: при «не проверено» поставленный файл НЕ становится входом шагов до платного (он пишется, 6а)
    ubrano: dict = dataclasses.field(default_factory=dict)                      # путь убранного чисткой файла → sha (chistka.py); ставит run.py

    def korotkij(self) -> str:
        return korotkij_nomer(self.nomer)

    def novyj_put(self, imya: str) -> str:
        """Куда шагу писать свой файл с логическим именем."""
        if imya not in IMYA_FAYLA:
            raise KontraktError(f'нет такого имени файла: {imya!r} (есть: {", ".join(FAYLY)})')
        return os.path.join(self.papka, IMYA_FAYLA[imya])

    def fayl(self, imya: str) -> str:
        """Файл, записанный предыдущим шагом. Нет — `NetFayla` (шаг отвечает `ne_provereno`)."""
        if imya not in IMYA_FAYLA:
            raise KontraktError(f'нет такого имени файла: {imya!r} (есть: {", ".join(FAYLY)})')
        if self.razresheno is not None and imya not in self.razresheno:
            raise KontraktError(f'шаг читает файл «{imya}», которого нет в его `vhod` (shagi.json): {sorted(self.razresheno)} — иначе смена файла не пересчитает шаг')
        put = self.fayly.get(imya)
        if not put or not os.path.isfile(put):
            raise NetFayla(f'нет файла «{imya}» от предыдущих шагов')
        return put


BEZ_POTOLKA = float('inf')   # «потолка денег нет» (владелец TG 6234): в rules/konvejery-75.json potolok_dollary = null. Расход считается и пишется как прежде


BEZ_PREDELA_DRAJVERU = 1e6   # ключ --cap у драйверов обязателен: без потолка им идёт это число, по деньгам они машину не гасят (гасят время и «без хода»)


def cap_drajveru(p: float) -> float:
    return min(p, BEZ_PREDELA_DRAJVERU)


PRICHINA_POTOLOK = 'потолок денег'   # начало причины «не проверено: не хватило денег» — пишет run.py, считает страница (строка «стоит: потолок папки N»)


def potolok_chislom(p: float):
    """Потолок для файлов (в JSON бесконечности нет): None — потолка нет."""
    return None if p == BEZ_POTOLKA else p


@dataclasses.dataclass
class Kontekst:
    papka_progona: str
    suho: bool = False                                                          # без Salad: шаги, которым нужна машина, отвечают ne_provereno
    potolok: float = 15.0                                                       # потолок денег на прогон, долл.; BEZ_POTOLKA — нет (так по боевым правилам)
    potracheno: float = 0.0                                                     # уже потрачено в этом прогоне на Salad, долл. — с ним сравнивается `potolok`
    potracheno_clore: float = 0.0                                               # на Clore — отдельно, потолка нет (директор 13.12)
    versiya_koda: str = 'neizvestno'
    dop: dict = dataclasses.field(default_factory=dict)                         # прочее для шагов (список полных номеров, пути и т.п.)
    clore_platno: bool = False                                                  # платный прогон на Clore: заказы Clore общий потолок не режет (TG 6165)
    potolok_serii: float | None = None                                          # --potolok задан явно (проба): его держит и драйвер Clore (TG 2671)

    def ostatok(self) -> float:
        return max(0.0, self.potolok - self.potracheno)

    def mozhno_potratit(self, dollary: float) -> bool:
        return (not self.suho) and self.potracheno + dollary <= self.potolok + 1e-9


@dataclasses.dataclass
class Rezultat:
    status: str
    prichina: str = ''
    chisla: dict = dataclasses.field(default_factory=dict)                      # числа проверки (углы, ΔE, байты…) — в паспорт как есть
    vyhod: dict = dataclasses.field(default_factory=dict)                       # логическое имя файла → путь (записал сам шаг)
    vremya_s: float = 0.0
    dollary: float = 0.0
    dollary_clore: float = 0.0                                                  # часть `dollary`, ушедшая на Clore: в потолок конвейера не входит
    pasport: dict = dataclasses.field(default_factory=dict)                     # только ключи из POLYA_OT_SHAGA
    popytki: list = dataclasses.field(default_factory=list)                     # причины новых попыток (строки) — в паспорт «popytki»

    def __post_init__(self):
        """`vyhod`: имя → путь. Шаги, читавшие запись паспорта (`{имя: [путь, sha]}`), отдают пару — принимаем её и сводим к пути; sha из пары
        обязан совпасть с файлом (паспорт всё равно пересчитает sha по диску сам)."""
        for imya, v in list(self.vyhod.items()):
            if isinstance(v, (list, tuple)) and len(v) == 2 and isinstance(v[0], str):
                if os.path.isfile(v[0]) and v[1] and sha_fayla(v[0]) != v[1]:
                    raise KontraktError(f'файл «{imya}»: sha в паре не совпал с файлом {v[0]!r}')
                self.vyhod[imya] = v[0]

    def proverit(self) -> 'Rezultat':
        """Договор: возвращает себя или поднимает KontraktError."""
        if self.status not in STATUSY:
            raise KontraktError(f'статус {self.status!r} не из {STATUSY}')
        if self.status != 'proshla' and not str(self.prichina).strip():
            raise KontraktError(f'статус {self.status} без причины')
        if self.status == 'ne_provereno' and set(self.vyhod) - set(MOZHNO_BEZ_PROVERKI):
            raise KontraktError('ne_provereno не может отдавать файлы (непроверенное не должно выглядеть проверенным)')
        for imya, put in self.vyhod.items():
            if imya not in IMYA_FAYLA:
                raise KontraktError(f'файл с именем {imya!r} не из {FAYLY}')
            if not isinstance(put, str) or not os.path.isfile(put):
                raise KontraktError(f'файл «{imya}» не записан: {put!r}')
        for k in self.pasport:
            if k not in POLYA_OT_SHAGA:
                raise KontraktError(f'шаг не пишет поле паспорта {k!r} (можно: {", ".join(POLYA_OT_SHAGA)})')
        if self.dollary < 0 or self.vremya_s < 0 or not 0 <= self.dollary_clore <= self.dollary + 1e-9:
            raise KontraktError('отрицательные деньги или время')
        try:
            json.dumps([self.chisla, self.pasport, self.popytki], ensure_ascii=False)
        except TypeError as e:
            raise KontraktError(f'числа или поля паспорта не сохраняются в JSON: {e}') from e
        return self


def ne_provereno(prichina: str, **kw) -> Rezultat:
    return Rezultat(status='ne_provereno', prichina=prichina, **kw)


def ne_primenyaetsya(prichina: str, **kw) -> Rezultat:
    return Rezultat(status='ne_primenyaetsya', prichina=prichina, **kw)


# ---------- «не прошла», но не брак ----------
NA_PROVERKE_POLOSY = ('glazom', 'ne_provereno')


NET_KLYUCHA = 'нет ключа шлюза (копия без .env?)'        # своя причина, не «форму проверить не смогли» (директор 13.12)


PRICHINA_NET_V_PORYADKE = 'в порядке шагов этого запуска его нет'   # run.py пишет в itog.prichina, stranica.py узнаёт по ней группу «Переделку не пробовали»


def net_klyucha(z: dict | None) -> bool:
    """Шаг не прошёл, потому что нейросеть не спрошена из-за ключа: по причине или по числам старых паспортов."""
    if not z or not (z.get('status') == 'ne_provereno' or na_proverke(z)):      # готовый брак остаётся браком
        return False
    return str(z.get('prichina') or '').startswith(NET_KLYUCHA) or 'нет VERCEL_AI_GATEWAY_KEY' in json.dumps(z.get('chisla') or {}, ensure_ascii=False)


def otmetit_net_klyucha(rez, shagi: dict | None) -> None:
    """`shagi` — отчёт постановки: `pered_vlm` не смог спросить нейросеть из-за ключа → причина начинается с `NET_KLYUCHA`."""
    bez_braka = rez.status == 'ne_provereno' or na_proverke({'status': rez.status, 'chisla': rez.chisla})
    if bez_braka and any('VERCEL_AI_GATEWAY_KEY' in str(x.get('prichina')) for x in (shagi or {}).get('pered_vlm') or []):
        rez.prichina = f'{NET_KLYUCHA}: {rez.prichina}'[:600]


def na_proverke(z: dict | None) -> bool:
    """Запись формы, где брака НЕТ: «не прошла» значит «решает глаз» или «не проверено» (`chisla.polosa` постановки, shag_forma_post). Статус не `ne_provereno`, потому что
    шаг отдаёт поставленный файл, а непроверенному файлы отдавать нельзя. Итог товара, страница и переделка читают признак отсюда."""
    return bool(z) and z.get('status') == 'ne_proshla' and (z.get('chisla') or {}).get('polosa') in NA_PROVERKE_POLOSY


# ---------- бракует только человек (владелец TG 3780–3788) ----------
POMETKA_S = 'pometka_vmesto_braka_s'      # ключ порядка шагов: с этого шага (модель уже есть) отказ проверки программы — пометка, не брак


def posle_modeli(imya: str, cfg: dict | None) -> bool:
    """Шаг стоит после генерации `gen` — модель уже есть: его причина отказа пишется без слова «брак» во ВСЕХ конвейерах
    (владелец TG 4260/4285, директор 22.12 ❓11: шаги конвейера «брак» не пишут никогда, бракует только кнопка человека)."""
    por = list((cfg or {}).get('poryadok') or [])
    return 'gen' in por and imya in por and por.index(imya) > por.index('gen')


def nachalo_pometki(cfg: dict | None) -> str | None:
    """С какого шага отказ проверки — пометка «решает человек» (статус glazom, без автоматической переделки): `cfg[POMETKA_S]`."""
    return (cfg or {}).get(POMETKA_S) or None


def pometka_vmesto_braka(imya: str, cfg: dict | None) -> bool:
    """В этом порядке шагов отказ проверки шага `imya` — пометка: шаг стоит в порядке не раньше `nachalo_pometki(cfg)`.
    Шаги до него (размеры из MCP, генерация) остаются как были: модели ещё нет, там «не дошёл», а не брак."""
    por = list((cfg or {}).get('poryadok') or [])
    s = nachalo_pometki(cfg)
    return bool(s) and s in por and imya in por and por.index(imya) >= por.index(s)


_SLOVO_BRAK = re.compile(r'(?<![А-Яа-яЁё])(?<!не )([Зз]а)?([Бб])рак(ован\w*|а|ом|у|е|и|ов)?(?![А-Яа-яЁё])')
_PADEZH = {None: 'замечание', '': 'замечание', 'а': 'замечания', 'ом': 'замечанием', 'у': 'замечанию', 'е': 'замечании', 'и': 'замечания', 'ов': 'замечаний'}


def razmernyj_brak(prichina) -> bool:
    """Размерный брак формы (`forma_razmery.BRAK` или код `ne_po_razmeram`): исключение владельца TG 4332 (ADR-0578) — код бракует САМ, слово «брак»
    в такой причине остаётся (его читают povtor и итог товара). Слово берётся из forma_razmery — один источник."""
    t = str(prichina or '').strip()
    try:
        try:
            from tools.scout.konveyer import forma_razmery as FRZ
        except ImportError:
            import forma_razmery as FRZ  # type: ignore
    except ImportError:                                # pragma: no cover — нет numpy: лучше оставить причину как есть, чем стереть
        return 'размерами каталога' in t or bool(re.match(r'(?i)(?:kod\s*[=:]\s*)?ne_po_razmeram\b', t))
    return t.startswith(FRZ.BRAK) or bool(re.match(r'(?i)(?:kod\s*[=:]\s*)?ne_po_razmeram\b', t))


def bez_slova_brak(tekst: str) -> str:
    """Причина отказа программы без слова «брак» (бракует только человек): «брак: dyra: …» → «замечание: dyra: …» (так же пишет постановка формы, `ZAMECHANIE`),
    «забракована» → «отмечена». Коды причины (латиница) и числа не трогаются; «не брак» остаётся как есть. Размерный брак формы (`razmernyj_brak`) не переписывается."""
    if razmernyj_brak(tekst):
        return str(tekst or '')
    def zam(m):
        if m.group(1):
            return ('О' if m.group(1)[0] == 'З' else 'о') + 'тмечена'
        slovo = _PADEZH.get(m.group(3) if not (m.group(3) or '').startswith('ован') else '', 'замечание')
        return slovo[0].upper() + slovo[1:] if m.group(2) == 'Б' else slovo
    return _SLOVO_BRAK.sub(zam, str(tekst or ''))


def v_pometku(imya: str, rez, cfg: dict | None) -> bool:
    """Отказ проверки программы → пометка «решает человек»: статус остаётся `ne_proshla` (файл шага идёт дальше), полоса — `glazom`
    (`na_proverke`: итог не «не готово», переделки за деньги нет, товар не останавливается), прежняя полоса — `chisla.polosa_koda`,
    `chisla.pometka_koda` — для страницы. Причина — без слова «брак» (`bez_slova_brak`); коды в её начале остаются для страницы и povtor.
    Причина без слова «брак» — у ЛЮБОГО отказа после генерации во всех конвейерах (`posle_modeli`), и там, где пометки нет (статус и переделка
    прежние). True — запись стала пометкой."""
    if rez.status == 'ne_proshla' and (posle_modeli(imya, cfg) or pometka_vmesto_braka(imya, cfg)):
        rez.prichina = bez_slova_brak(rez.prichina)
    if rez.status != 'ne_proshla' or not pometka_vmesto_braka(imya, cfg) or na_proverke({'status': rez.status, 'chisla': rez.chisla}):
        return False
    rez.chisla = dict(rez.chisla or {})
    rez.chisla['polosa_koda'] = rez.chisla.get('polosa')
    rez.chisla['polosa'] = 'glazom'
    rez.chisla['pometka_koda'] = True
    return True


# ---------- итог товара ----------

def ne_izmereno(z: dict | None) -> list:
    """Обязательные измерения, которые у прошедшего шага не состоялись (`chisla.ne_izmereno`): файл шаг отдал, но «прошёл» тут не значит «проверен»."""
    return [str(x) for x in (z.get('chisla') or {}).get('ne_izmereno') or []] if z and z.get('status') == 'proshla' else []


def zamenennye(zapisi) -> set:
    """Шаги, которые ЭТОМУ товару не нужны: прошедший шаг назвал их в `chisla.zamenyaet` (цвет одноцветного товара заменяет получение частей)."""
    return {imya for z in zapisi if z.get('status') == 'proshla' for imya in (z.get('chisla') or {}).get('zamenyaet') or []}


def obryv(imya: str, z: dict) -> bool:
    """Дорога частей оборвана: PartLLM не спросили или ответа нет (в записи нет `chisla.chastej`). Такое заменить нечем — товар не «готово», причина
    остаётся в итоге (директор 14.12: банкетка к5 — группа Salad занята, PartLLM не запускался, а товар стал «готов» по цвету одним материалом)."""
    return imya == 'chasti' and 'chastej' not in (z.get('chisla') or {})


def zachten(imya: str, z: dict, zamena=()) -> bool:
    """Шаг выполнен для итога. Заменить можно только «не проверено», и не обрыв дороги (`obryv`); брак заменой не снимается."""
    if z.get('status') == 'ne_provereno' and imya in zamena and not obryv(imya, z):
        return True
    return z.get('status') in ZACHTENO and not ne_izmereno(z)


def schitat_itog(zapisi: dict, obyazatelnye, sha_zapisannyj: str | None, sha_na_diske: str | None, sha_tel: str | None = None) -> dict:
    """Итог по записям шагов (`zapisi`: имя шага → запись паспорта). «Готово» — только когда все обязательные шаги и все записанные необязательные (швы, части)
    `proshla`/`ne_primenyaetsya` и sha итогового GLB на диске равен записанному в паспорте. `ne_provereno` и отсутствие записи обязательного НИКОГДА не дают «готово»."""
    itog = {'status': 'ne_provereno', 'prichina': '', 'sha_glb': sha_zapisannyj, 'sha_glb_tel': sha_tel}
    shagi = list(obyazatelnye) + [imya for imya in zapisi if imya not in obyazatelnye]     # как проверка паспорта: «готово» с незачтённым шагом не пишется
    for imya in shagi:
        z = zapisi.get(imya)
        if z is not None and z.get('status') == 'ne_proshla' and not na_proverke(z):
            itog.update(status='ne_gotovo', prichina=f'шаг {imya}: {z.get("prichina", "")}'.strip())
            return itog
    zamena = zamenennye(zapisi.values())
    for imya in shagi:
        z = zapisi.get(imya)
        if z is None:
            itog['prichina'] = f'шаг {imya} не выполнялся'
            return itog
        if not zachten(imya, z, zamena):
            if ne_izmereno(z):
                itog['prichina'] = f'шаг {imya}: не проверено — {"; ".join(ne_izmereno(z))}'
                return itog
            chto = 'на проверке' if na_proverke(z) else z.get('status')
            itog['prichina'] = f'шаг {imya}: {chto} — {z.get("prichina", "")}'.strip()
            return itog
    if not sha_zapisannyj or not sha_na_diske:
        itog['prichina'] = 'нет итогового файла или его sha'
    elif sha_zapisannyj != sha_na_diske:
        itog['prichina'] = 'итоговый файл изменён после проверки (sha не совпал)'
    else:
        itog.update(status='gotovo', prichina='')
    return itog
