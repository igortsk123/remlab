"""Авто-переделка (P0-8, `konveyer-noch-razbivka.md` § 6, совет 91): «не прошёл — конвейер сам заворачивает на переделку».

Чистые функции без записи на диск и без сети: на вход паспорт товара (словарь `pasport.json`) и контекст, на выход — решение. Петля — в `run.py`
(р.8): после `ne_proshla` зовёт `reshit(pasport, kontekst)`; решение `popytka` → `Pasport.dobavit_popytku(r.popytka_tekst)`, снять шаги с
`shag_vozvrata`, `kontekst.dop['popytka'] = r.parametry`, идти снова. Параметры попытки обязаны входить в хеш входа шагов `put` и `gen`.

ПРАВИЛА (слово владельца TG 5545, совет 91 — менять только по слову директора/советника):
  • пороги проверок не трогаем никогда; одна попытка меняет ОДНО (рычаг из таблицы ниже);
  • на товар не больше 3 генераций (первая + 2 переделки) и не больше 0,35 долл. (потрачено по паспорту + оценка попытки);
  • два одинаковых отказа подряд → стоп (одинаковый = тот же шаг, та же причина и те же числа проверки: рычаг ничего не изменил);
  • сбой сети, таймаут, «нет машины», нет файла от шага генерации — повтор задания: это НЕ попытка и в лимит генераций не идёт (но не больше 3 повторов);
  • второе запасное зерно запрещено (зерно +1 исправило 2 из 8, +2 — 0 из 6): зерно формы — один раз, зерно текстуры — один раз;
  • ступень Salad (low → выше) — не рычаг; разрешение 1536 и другие ветки весов — не рычаги (не проверены, P0-3);
  • неизвестная причина формы/вырезки — стоп без трат («причина вне словаря»), ничего не угадываем.

ПОЛЯ ПАСПОРТА, КОТОРЫЕ ЧИТАЕТ `reshit` (их пишут шаги, этот модуль только читает; нет поля — считаем «нельзя»):
  `put.put` ('odno'|'mv'), `put.rakursov_raznyh` (int, число РАЗНЫХ ракурсов; для mv нужно ≥ 2), `put.vrashchayushcheesya` (bool; вращающееся кресло — только одно фото),
  `put.foto_vsego` (int, фото карточки, которые можно взять главным: пригодные по воротам ракурсов или 1 + подряд идущие `foto_dop` входа — что больше), `dollary_vsego`, `popytki`, `shagi`.

Формат строки попытки (`popytki[i].prichina`, её же и читаем обратно): `shag=forma; kod=trapeciya; rychag=mv; gen=1; otkaz=ab12cd34; usd=0.12 — трапеция → mv`.
"""
import dataclasses
import hashlib
import json
import re

from .kontrakt import na_proverke
from .pasport import NE_SOSTOYALAS

# ---------- лимиты и цены (оценка по плану § 5: ≈ 0,033 долл. за задание на прогретой машине, ≈ 0,12 за товар mv с частями; точную даст ступень A — менять только здесь) ----------
MAX_GENERACIJ = 3                                   # первая + 2 переделки
MAX_ZAMEN_FOTO = 2                                  # put: «следующее фото» и forma: «другое главное фото» — вместе не больше 2 замен на товар
MAX_STUPENEJ_UPAK = 3
MAX_POVTOROV_ZADANIYA = 3                           # gen: сеть/таймаут/нет машины — повтор не попытка, но бесконечным не бывает
ZERNO_FORMY_K3 = 42                                 # = shag_gen_k3.SEED_FORMY (тест сверяет; сам шаг не импортирует константу: правка его файла пересчитала бы все формы платно)
STOIMOST = {
    'mv': 0.12, 'drugoe_foto': 0.08, 'zerno_plus1': 0.08, 'zerno_tekstury': 0.08,
    'pereschet_chastej': 0.013,
    'sleduyushchee_foto': 0.0, 'povtor_koda': 0.0, 'stupen_upak': 0.0, 'povtor_zadaniya': 0.0,
}
MAX_PEREDELOK = 3                                      # владелец TG 3586: на товар не больше трёх переделок, дальше — брак окончательный
NE_PEREDELKA = {'povtor_zadaniya', 'stupen_upak'}        # задание после сбоя сети/машины и ступень сжатия модель не переделывают — в счёт не идут
GENERACIYA = {'mv', 'drugoe_foto', 'zerno_plus1', 'zerno_tekstury'}      # рычаги, которые заново генерируют модель: идут в лимит 3
SHAG_VOZVRATA = {                                                         # с какого шага идти снова
    'mv': 'put', 'drugoe_foto': 'put', 'sleduyushchee_foto': 'put',
    'zerno_plus1': 'gen', 'zerno_tekstury': 'gen', 'povtor_zadaniya': 'gen',
    'povtor_koda': 'forma', 'pereschet_chastej': 'chasti', 'stupen_upak': 'upak',
}

# ---------- словарь причин: код → шаг, ключевые слова (в нижнем регистре), порядок рычагов ----------
# Группа дыр: (1) mv, (2) другое фото главным, (3) зерно +1 — последним и только если первых двух нет (зерно +1 не лечит дыры: 2 из 8).
_DYRA = ('mv', 'drugoe_foto', 'zerno_plus1')
_PEREKOS = ('zerno_plus1', 'mv', 'drugoe_foto')
PRICHINY = {
    # put — до генерации, 0 долл.
    'vyrezka_pustaya':      {'shag': 'put',   'slova': ('вырезка пуст', 'маска пуст', 'пустая вырезка', 'пустая маска'), 'rychagi': ('sleduyushchee_foto',)},
    'vyrezka_oborvana':     {'shag': 'put',   'slova': ('оборван',), 'rychagi': ('sleduyushchee_foto',)},
    'foto_melkoe':          {'shag': 'put',   'slova': ('мельче', 'мелкое фото', 'фото мелк', 'мало пикселей'), 'rychagi': ('sleduyushchee_foto',)},
    'foto_s_lishnim':       {'shag': 'put',   'slova': ('фото с лишним', 'лишнее на фото', 'лишнее в кадре'), 'rychagi': ('sleduyushchee_foto',)},
    # gen — повтор задания, не попытка
    # к4: форма оплачена, покраски нет — повтор задания снова платит за форму, поэтому рычагов НЕТ (код ставит шаг в chisla['kod']; словами не ищем: у к3 форма берётся готовой)
    'pokraska_ne_doshla':   {'shag': 'gen',   'slova': (), 'rychagi': ()},
    # драйвер не взял товар в пачку (ворота фото, метка входа, нет формы): повтор того же входа даст тот же отказ
    'otkaz_drajvera':       {'shag': 'gen',   'slova': (), 'rychagi': ()},
    'sovmeshchenie':        {'shag': 'gen',   'slova': ('совмещение формы с фото',), 'rychagi': ('drugoe_foto',)},   # к3, TG 5602: IoU < 0,90 — в покраску не идёт
    # к3 проверяет форму внутри gen: отказ формы («dyra: …», «proporcii: …») — брак модели, не техсбой. mv нет: шаг gen к3 берёт одно фото. Зерно +1 — последним и один раз.
    'forma_na_gen':         {'shag': 'gen',   'slova': (), 'rychagi': ('drugoe_foto', 'zerno_plus1')},
    'net_fajla':            {'shag': 'gen',   'slova': ('нет файла', 'файл не записан', 'нет результата'), 'rychagi': ('povtor_zadaniya',)},
    'set':                  {'shag': 'gen',   'slova': ('сбой сети', 'сеть', 'connection', 'обрыв'), 'rychagi': ('povtor_zadaniya',)},
    'taimaut':              {'shag': 'gen',   'slova': ('таймаут', 'timeout', 'не дождались'), 'rychagi': ('povtor_zadaniya',)},
    'net_mashiny':          {'shag': 'gen',   'slova': ('нет машины', 'машина не', 'машину не'), 'rychagi': ('povtor_zadaniya',)},
    # forma
    'ne_po_razmeram':       {'shag': 'forma', 'slova': ('размерами каталога',), 'rychagi': _DYRA},   # форма корпуса не сходится с Ш×В×Г каталога (forma_razmery.py, брак кодом — владелец TG 4332)
    'povorot_v_plane':      {'shag': 'forma', 'slova': ('повёрнут', 'повернут', 'в плане 90', '90°'), 'rychagi': ('povtor_koda',)},
    'dyra':                 {'shag': 'forma', 'slova': ('дыр', 'сквозное отверстие'), 'rychagi': _DYRA},
    'net_polki':            {'shag': 'forma', 'slova': ('нет полки', 'нет перегородки', 'нет полок', 'перегородк'), 'rychagi': _DYRA},
    'neverna_glubina':      {'shag': 'forma', 'slova': ('глубин',), 'rychagi': _DYRA},
    'proporcii':            {'shag': 'forma', 'slova': ('пропорц',), 'rychagi': _DYRA},
    'trapeciya':            {'shag': 'forma', 'slova': ('трапец',), 'rychagi': _DYRA},
    'visyashchaya_nozhka':  {'shag': 'forma', 'slova': ('вися', 'висит', 'ножка не', 'нога не'), 'rychagi': _DYRA},
    'lishnij_kusok':        {'shag': 'forma', 'slova': ('лишний', 'лишний кусок', 'отдельный кусок', 'отдельные куски'), 'rychagi': _PEREKOS},
    'naklon':               {'shag': 'forma', 'slova': ('наклон',), 'rychagi': _PEREKOS},
    'perekos':              {'shag': 'forma', 'slova': ('перекос',), 'rychagi': _PEREKOS},
    'forma_drugoe':         {'shag': 'forma', 'slova': (), 'rychagi': _DYRA},               # шаг формы не узнал причину и сам отправил её по пути группы А (приёмка 94): рычаги — как у дыры
    # cvet (форму не трогаем)
    'cvet':                 {'shag': 'cvet',  'slova': ('цвет', 'δe', 'мерка', 'не с фото'), 'rychagi': ('pereschet_chastej', 'zerno_tekstury')},
    # upak
    'detali_propali':       {'shag': 'upak',  'slova': ('детал', 'ручк', 'канавк'), 'rychagi': ('stupen_upak',)},
    'ssim':                 {'shag': 'upak',  'slova': ('ssim',), 'rychagi': ('stupen_upak',)},
    'ves':                  {'shag': 'upak',  'slova': ('байт', 'вес', 'больше 5'), 'rychagi': ('stupen_upak',)},
}
NEIZVESTNO = 'neizvestno'
_PO_UMOLCHANIYU = {'cvet': 'cvet', 'upak': 'ves', 'gen': 'net_fajla'}   # у этих шагов рычаг не зависит от причины (gen — техсбой, качество модели судит forma): неизвестная причина → общий код шага
_ORDER_FORMA_KLYUCHEJ = ('ne_po_razmeram', 'povorot_v_plane', 'net_polki', 'dyra', 'neverna_glubina', 'proporcii', 'trapeciya', 'visyashchaya_nozhka', 'perekos', 'naklon', 'lishnij_kusok')


# Коды, которыми шаги называют свои отказы сами (приёмка 94): сводим к словарю. Упаковка: P_DETAL/P_RAZMER/P_SSIM из `shag_upak.py`.
ALIASY = {'detal_poteryana_pri_szhatii': 'detali_propali', 'bolshe_predela': 'ves', 'ssim_nizkiy': 'ssim'}


def _kod_shaga(shag: str, kod) -> str | None:
    kod = ALIASY.get(kod, kod)
    return kod if kod in PRICHINY and PRICHINY[kod]['shag'] == shag else None


def klassificirovat(shag: str, prichina: str = '', chisla: dict | None = None) -> str:
    """Причина отказа шага → код из `PRICHINY` (или `neizvestno`). Явный код главнее слов: «kod=trapeciya …», «proporcii: …» (так пишет шаг формы),
    `chisla['kod']` / `chisla['prichina_kod']`; названия кодов упаковки — через `ALIASY`."""
    tekst = re.sub(r'^(брак|замечание)\s*:\s*', '',str(prichina or '').strip().lower())   # общая постановка пишет «брак: dyra: …» — без этого 17 отказов формы к2 были «вне словаря» (14.12)
    m = re.match(r'^(?:kod\s*[=:]\s*)?([a-z_0-9]+)\s*(?:[:;]|$)', tekst)
    if m and _kod_shaga(shag, m.group(1)):
        return _kod_shaga(shag, m.group(1))
    if isinstance(chisla, dict):
        for kl in ('kod', 'prichina_kod'):
            if _kod_shaga(shag, chisla.get(kl)):
                return _kod_shaga(shag, chisla.get(kl))
    if shag == 'gen':                                                       # явный код формы на gen — не «нет файла»: повтор того же задания дал бы тот же брак
        yavnye = [m.group(1) if m else None] + ([chisla.get('kod'), chisla.get('prichina_kod')] if isinstance(chisla, dict) else [])
        if any(_kod_shaga('forma', k) for k in yavnye if k):
            return 'forma_na_gen'
    kandidaty = [k for k in (_ORDER_FORMA_KLYUCHEJ if shag == 'forma' else PRICHINY) if PRICHINY[k]['shag'] == shag]
    for k in kandidaty:
        if any(s in tekst for s in PRICHINY[k]['slova']):
            return k
    return _PO_UMOLCHANIYU.get(shag, NEIZVESTNO)


# ---------- строка попытки ----------

_NE_V_OTPECHATKE = re.compile(r'(^|_)(vremya|time|sha|usd|dollar|dollary|stoimost|den[gi]|popytk|popytki|rychag)', re.I)     # время, sha, деньги, попытки (приёмка 95, P2)


def _chisla_dlya_otpechatka(x):
    """Числа проверки без времени, sha, денег и `popytka*` (они меняются и при пустом повторе); дробные — до 2 знаков."""
    if isinstance(x, dict):
        return {k: _chisla_dlya_otpechatka(v) for k, v in x.items() if not _NE_V_OTPECHATKE.search(str(k))}
    if isinstance(x, (list, tuple)):
        return [_chisla_dlya_otpechatka(v) for v in x]
    if isinstance(x, float):
        return round(x, 2)
    return x


def otpechatok_otkaza(shag: str, kod: str, chisla: dict | None) -> str:
    """Короткий отпечаток отказа: шаг + причина + числа проверки (без времени, sha, денег, `popytka*`; дробные до 2 знаков).
    Рычаг ничего не изменил → отпечаток тот же → «два одинаковых отказа подряд»."""
    s = json.dumps([shag, kod, _chisla_dlya_otpechatka(chisla or {})], sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(s.encode('utf-8')).hexdigest()[:8]


def tekst_popytki(shag: str, kod: str, rychag: str, otkaz: str, usd: float, poyasnenie: str = '') -> str:
    s = f'shag={shag}; kod={kod}; rychag={rychag}; gen={1 if rychag in GENERACIYA else 0}; otkaz={otkaz}; usd={usd:.3f}'
    return s + (f' — {poyasnenie}' if poyasnenie else '')


def razobrat_popytku(tekst: str) -> dict:
    """Обратно: строка попытки → словарь. Чужая строка (без `shag=`) → {} (в счёт лимитов не входит, но номер занимает)."""
    golova = str(tekst or '').split(' — ', 1)[0]
    out = {}
    for kusok in golova.split(';'):
        if '=' in kusok:
            k, v = kusok.split('=', 1)
            out[k.strip()] = v.strip()
    if 'shag' not in out or 'rychag' not in out:
        return {}
    out['gen'] = 1 if out.get('gen') == '1' else 0
    try:
        out['usd'] = float(out.get('usd', 0))
    except ValueError:
        out['usd'] = 0.0
    return out


# ---------- состояние по паспорту ----------

def peredelok(*pasporta: dict) -> int:
    """Сколько раз модель товара уже переделывали: попытки паспортов и те, что ушли в `istoriya` (откат к прежней годной их из `popytki` убирает).
    Паспортов товара несколько (по конвейерам и пачкам); одна и та же попытка, скопированная в соседнюю папку, считается один раз."""
    teksty = set()
    for pas in pasporta:
        popytki = list(pas.get('popytki') or [])
        for x in pas.get('istoriya') or []:
            if str(x.get('poterya') or '').startswith(NE_SOSTOYALAS):        # переделка не состоялась (сбой машины) — не в счёт (otvet-62 §1)
                continue
            popytki += x.get('popytki') or []
        teksty |= {t for t in (z.get('prichina', '') for z in popytki) if razobrat_popytku(t).get('rychag') not in (None, *NE_PEREDELKA)}
    return len(teksty)


def sostoyanie(pasport: dict) -> dict:
    """Что уже пробовали (из `popytki` паспорта) и сколько потрачено. Первая генерация — всегда одна (до всяких попыток)."""
    ps = [razobrat_popytku(p.get('prichina', '')) for p in (pasport.get('popytki') or [])]
    ps = [p for p in ps if p]
    schet = lambda r: sum(1 for p in ps if p['rychag'] == r)
    return {
        'popytki': ps,
        'generacij': 1 + sum(p['gen'] for p in ps),
        'mv_byl': schet('mv') > 0 or (pasport.get('put') or {}).get('put') == 'mv',
        'zamen_foto': schet('sleduyushchee_foto') + schet('drugoe_foto'),
        'zerno_formy': schet('zerno_plus1'),
        'zerno_tekstury': schet('zerno_tekstury'),
        'pereschet': schet('pereschet_chastej'),
        'povtor_koda': schet('povtor_koda'),
        'povtorov_zadaniya': schet('povtor_zadaniya'),
        'stupenej_upak': schet('stupen_upak'),
        'dollary': float(pasport.get('dollary_vsego') or 0.0),
        'posledniy_otkaz': ps[-1].get('otkaz') if ps else None,
    }


def mv_dostupen(pasport: dict, st: dict) -> bool:
    put = pasport.get('put') or {}
    if str((pasport.get('gen') or {}).get('vetka') or '').startswith('hunyuan-forma'):    # к3 делает форму по одному фото: «mv» взял бы готовую форму — платная покраска на том же дефекте
        return False
    return (not st['mv_byl']) and (not put.get('vrashchayushcheesya')) and int(put.get('rakursov_raznyh') or 0) >= 2


def foto_dostupno(pasport: dict, st: dict) -> bool:
    return st['zamen_foto'] < MAX_ZAMEN_FOTO and int((pasport.get('put') or {}).get('foto_vsego') or 1) > 1 + st['zamen_foto']


def _zerno_uzhe_menyali(pasport: dict) -> bool:
    """Форма к3 уже считалась не на первом зерне мимо `popytki` (ручные пачки 43/44): паспорт помнит зерно — ещё одно было бы вторым запасным.
    Зерно ФОРМЫ паспорт помнит только у формы без покраски; у покрашенной модели `gen.seed` — зерно покраски (12345), про форму он молчит."""
    g = pasport.get('gen') or {}
    return str(g.get('vetka') or '').startswith('hunyuan-forma без покраски') and int(g.get('seed') or 0) > ZERNO_FORMY_K3


def rychag_dostupen(rychag: str, pasport: dict, st: dict) -> bool:
    """Можно ли этим рычагом СЕЙЧАС (не использован, есть чем, не упёрлись в предел рычага). Лимиты денег и генераций — отдельно в `reshit`."""
    if rychag == 'mv':
        return mv_dostupen(pasport, st)
    if rychag in ('drugoe_foto', 'sleduyushchee_foto'):
        return foto_dostupno(pasport, st)
    if rychag == 'zerno_plus1':
        return st['zerno_formy'] < 1 and not _zerno_uzhe_menyali(pasport)     # второе запасное зерно запрещено
    if rychag == 'zerno_tekstury':
        return st['zerno_tekstury'] < 1
    if rychag == 'pereschet_chastej':
        return st['pereschet'] < 1
    if rychag == 'povtor_koda':
        return st['povtor_koda'] < 1
    if rychag == 'povtor_zadaniya':
        return st['povtorov_zadaniya'] < MAX_POVTOROV_ZADANIYA
    if rychag == 'stupen_upak':
        return st['stupenej_upak'] < MAX_STUPENEJ_UPAK
    return False


def parametry_popytki(rychag: str, st: dict, nomer: int) -> dict:
    """Параметры для `kontekst.dop['popytka']`: накопительные (прежние смены остаются), новая — ровно одна. Входят в хеш входа `put`/`gen`."""
    p = {
        'nomer': nomer, 'rychag': rychag,
        'put': 'mv' if (st['mv_byl'] or rychag == 'mv') else None,                 # None — как решили ворота ракурсов
        'foto_glavnoe': st['zamen_foto'] + (1 if rychag in ('drugoe_foto', 'sleduyushchee_foto') else 0),   # 0 — первое
        'seed_formy_plus': st['zerno_formy'] + (1 if rychag == 'zerno_plus1' else 0),
        'seed_tekstury_plus': st['zerno_tekstury'] + (1 if rychag == 'zerno_tekstury' else 0),
        'chasti_po_materialam': (st['pereschet'] + (1 if rychag == 'pereschet_chastej' else 0)) > 0,
        'stupen_upak': st['stupenej_upak'] + (1 if rychag == 'stupen_upak' else 0),
        'povorot_kodom': (st['povtor_koda'] + (1 if rychag == 'povtor_koda' else 0)) > 0,
        'povtor_zadaniya': st['povtorov_zadaniya'] + (1 if rychag == 'povtor_zadaniya' else 0),
    }
    if rychag == 'zerno_tekstury':
        p['luchshee_iz_dvuh_po_merke'] = True                                      # цвет: из старого и нового зерна текстуры берём лучшее по мерке
    return p


# ---------- решение ----------

@dataclasses.dataclass
class Reshenie:
    reshenie: str                        # 'popytka' | 'stop' | 'ne_provereno'
    kod: str = ''
    shag_otkaza: str = ''
    prichina: str = ''                   # для итога «не годен: …» и для директора — по-русски, с числами
    rychag: str = ''
    shag_vozvrata: str = ''
    parametry: dict = dataclasses.field(default_factory=dict)
    popytka_tekst: str = ''              # строка для `Pasport.dobavit_popytku`
    schitaetsya_generaciej: bool = False
    stoimost_ocenka: float = 0.0

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


def pervyj_otkaz(pasport: dict) -> dict | None:
    """Первый шаг паспорта со статусом `ne_proshla` (после отказа следующие шаги не идут, он единственный)."""
    for z in pasport.get('shagi') or []:
        if z.get('status') == 'ne_proshla' and not na_proverke(z):
            return z
    return None


def _stop(kod: str, shag: str, prichina: str) -> Reshenie:
    return Reshenie('stop', kod=kod, shag_otkaza=shag, prichina=f'не годен: {prichina}')


def reshit(pasport: dict, kontekst, otkaz: dict | None = None) -> Reshenie:
    """Что делать с товаром после отказа. `otkaz` — отказ вместо паспортного (брак глазом директора: {'shag','kod' из словаря,'chisla'?}); без него — первый `ne_proshla`."""
    z = otkaz or pervyj_otkaz(pasport)
    if not z:
        return Reshenie('stop', prichina='нет отказа шага — переделывать нечего')
    shag = z.get('shag') or z.get('imya') or ''
    chisla = z.get('chisla') or {}
    kod = _kod_shaga(shag, z.get('kod')) or klassificirovat(shag, z.get('prichina', ''), chisla)
    if not otkaz and chisla.get('bez_peredelki'):      # брак, за переделку которого без слова директора платить нельзя (брак человека, новое правило формы)
        return Reshenie('ne_provereno', kod=kod, shag_otkaza=shag, prichina=str(chisla['bez_peredelki']))
    st = sostoyanie(pasport)
    tekst_otkaza = str(z.get('prichina') or kod)
    if kod == 'forma_na_gen':                                               # код один на все огрехи формы — в отпечаток идут сами огрехи, иначе «дыра» и «наклон» выглядят одинаково
        ogrehi = sorted(k for k in set(re.findall(r'([a-z_0-9]+):', tekst_otkaza.lower())) if _kod_shaga('forma', k))
        otpechatok = otpechatok_otkaza(shag, kod, {**chisla, 'ogrehi': ogrehi})
    else:
        otpechatok = otpechatok_otkaza(shag, kod, chisla)

    if kod == NEIZVESTNO or kod not in PRICHINY:
        return _stop(NEIZVESTNO, shag, f'причина вне словаря (шаг {shag}: «{tekst_otkaza[:80]}») — разбор человеком, деньги не тратились')
    if PRICHINY[kod]['shag'] != shag:
        return _stop(kod, shag, f'причина {kod} не относится к шагу {shag} — это ошибка кода, не брак товара')
    if st['posledniy_otkaz'] == otpechatok:
        return _stop(kod, shag, f'два одинаковых отказа подряд ({kod}, те же числа): рычаг «{st["popytki"][-1]["rychag"]}» ничего не изменил — стоп. {tekst_otkaza[:120]}')

    if not PRICHINY[kod]['rychagi']:
        return _stop(kod, shag, f'платное задание не повторяем; отказ: {tekst_otkaza[:160]}')

    nomer = len(pasport.get('popytki') or []) + 1
    sdelano = peredelok(pasport)
    for rychag in PRICHINY[kod]['rychagi']:
        if (sdelano >= MAX_PEREDELOK and rychag not in NE_PEREDELKA) or not rychag_dostupen(rychag, pasport, st):
            continue
        gen = rychag in GENERACIYA
        cena = STOIMOST[rychag]
        if gen and st['generacij'] >= MAX_GENERACIJ:
            return _stop(kod, shag, f'исчерпан лимит {MAX_GENERACIJ} генераций (первая + 2 переделки); отказ: {tekst_otkaza[:120]}')
        if cena > 0 and getattr(kontekst, 'suho', False):
            return Reshenie('ne_provereno', kod=kod, shag_otkaza=shag, rychag=rychag, prichina=f'сухой прогон: переделка «{rychag}» стоит денег и не запускается')
        poyasn = f'{kod} → {rychag}'
        vernut = SHAG_VOZVRATA[rychag]
        if vernut == 'chasti' and not any(zp.get('imya') == 'chasti' for zp in pasport.get('shagi') or []):
            vernut = 'cvet'                                   # к1/к2: отдельного шага частей нет, части строит сам шаг цвета
        return Reshenie(
            'popytka', kod=kod, shag_otkaza=shag, prichina=poyasn, rychag=rychag, shag_vozvrata=vernut,
            parametry=parametry_popytki(rychag, st, nomer), popytka_tekst=tekst_popytki(shag, kod, rychag, otpechatok, cena, poyasn),
            schitaetsya_generaciej=gen, stoimost_ocenka=cena)
    if sdelano >= MAX_PEREDELOK:
        return _stop(kod, shag, f'брак окончательный: переделок уже {sdelano}, больше {MAX_PEREDELOK} не делаем (владелец TG 3586); {tekst_otkaza[:140]}')
    if kod in ('forma_na_gen', 'sovmeshchenie'):                            # не «не годен»: модель есть, решает человек (глаз/владелец)
        gde = 'замены фото исчерпаны' if st['zamen_foto'] else 'нет другого фото'
        return Reshenie('ne_provereno', kod=kod, shag_otkaza=shag, prichina=f'{gde} — ждёт глаза/владельца; отказ: {tekst_otkaza[:120]}')
    return _stop(kod, shag, _ischerpano(kod, shag, pasport, st, tekst_otkaza))


def _ischerpano(kod: str, shag: str, pasport: dict, st: dict, tekst_otkaza: str) -> str:
    probovali = [p['rychag'] for p in st['popytki']] or ['ничего']
    if shag == 'put':
        gde = 'нет пригодного фото'
    elif shag == 'cvet':
        gde = 'цвет'
    elif shag == 'upak':
        gde = 'вес'
    elif shag == 'gen':
        gde = 'сбой задания не проходит повторами'
    else:
        gde = f'форма ({kod})'
    return f'{gde}: способы исчерпаны, пробовали: {", ".join(probovali)}; отказ: {tekst_otkaza[:120]}'
