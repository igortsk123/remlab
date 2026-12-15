"""Паспорт товара — единственное место, где пишется `<папка прогона>/<магазин>_<хеш>/pasport.json` (P0-1, `konveyer-noch-razbivka.md` раздел 2).

Пишет ТОЛЬКО этот модуль, и только атомарно (временный файл рядом → fsync → os.replace): оборванная запись не оставляет пол-файла.
Шаги паспорт не трогают — их `Rezultat` записывает `run.py` через `Pasport.zapisat_shag`. Хеши файлов считает паспорт сам по диску (шаг
не может «объявить» чужой sha).

Поля: `skhema`, `nomer`, `versiya_koda` (git SHA), `vhod` {foto:[sha], maska, razmery:{sh,g,v,istochnik}}, `put` {put: odno|mv, prichina},
`gen` {graf_sha, vesa, vetka, seed, kamera, gpu, zapros_sha}, `shagi` [{imya, status, prichina, chisla, vhod_sha, vyhod:{имя:[путь, sha]},
vremya_s, dollary}], `popytki` [{nomer, prichina}], `dollary_vsego` (накопительно, повтор без пересчёта не добавляет), `itog` {status, prichina,
sha_glb, sha_glb_tel}.

ПРАВИЛА (проверены `tests/test_kontrakt.py`):
  • повтор шага с тем же хешем входа не нужен (`nuzhen_pereschet` → False): стоит 0;
  • сменился хеш входа — шаг пересчитывается; новый выход (другой sha) или другой статус снимает записи ВСЕХ следующих шагов;
  • файл из паспорта изменён или удалён на диске (`proverit_fayly`) — запись этого шага и всех следующих снимается, итог «ne_provereno»;
  • `ne_provereno` после `--suho` не пересчитывается в `--suho`, но при настоящем прогоне пересчитывается.
"""
import copy
import json
import os
import shutil
import time

from . import kontrakt as K
from . import zamok as ZM

IMYA_FAYLA_PASPORTA = 'pasport.json'


def _atomno(put: str, tekst: str) -> None:
    papka = os.path.dirname(put)
    os.makedirs(papka, exist_ok=True)
    tmp = os.path.join(papka, f'.{os.path.basename(put)}.{os.getpid()}.{time.time_ns()}.tmp')
    try:
        with open(tmp, 'x', encoding='utf-8') as f:
            f.write(tekst)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, put)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def zapisat_json_atomno(put: str, obyekt) -> None:
    """Любой JSON прогона (паспорт, svodka.json) — только так: временный файл рядом → fsync → os.replace."""
    _atomno(put, json.dumps(obyekt, ensure_ascii=False, indent=1) + '\n')


def novyj(nomer: str, versiya_koda: str = 'neizvestno') -> dict:
    return {
        'skhema': K.SHEMA, 'nomer': K.polnyj_nomer(nomer), 'versiya_koda': versiya_koda,
        'vhod': {}, 'put': {}, 'gen': {}, 'shagi': [], 'popytki': [], 'dollary_vsego': 0.0,
        'itog': {'status': 'ne_provereno', 'prichina': 'шаги не выполнялись', 'sha_glb': None, 'sha_glb_tel': None},
    }


def dobavit_clore(d: dict, rez) -> None:
    """`dollary_clore` — часть `dollary_vsego`, ушедшая на Clore."""
    if rez.dollary_clore:
        d['dollary_clore'] = round(d.get('dollary_clore', 0.0) + float(rez.dollary_clore), 6)


def proverit_pasport(d: dict) -> list[str]:
    """Список нарушений формата (пусто — паспорт годный)."""
    bad = []
    for k in ('skhema', 'nomer', 'versiya_koda', 'vhod', 'put', 'gen', 'shagi', 'popytki', 'dollary_vsego', 'itog'):
        if k not in d:
            bad.append(f'нет поля {k}')
    if bad:
        return bad
    imena = set()
    for z in d['shagi']:
        im = z.get('imya')
        if not im or im in imena:
            bad.append(f'шаг без имени или повтор имени: {im!r}')
        imena.add(im)
        if z.get('status') not in K.STATUSY:
            bad.append(f'шаг {im}: статус {z.get("status")!r}')
        if z.get('status') != 'proshla' and not str(z.get('prichina', '')).strip():
            bad.append(f'шаг {im}: статус {z.get("status")} без причины')
        if z.get('status') == 'proshla' and not z.get('vhod_sha'):
            bad.append(f'шаг {im}: «прошла» без хеша входа')
        if z.get('status') == 'ne_provereno' and set(z.get('vyhod') or {}) - set(K.MOZHNO_BEZ_PROVERKI):
            bad.append(f'шаг {im}: ne_provereno с файлами')
        for imya_f, pair in (z.get('vyhod') or {}).items():
            if not (isinstance(pair, list) and len(pair) == 2 and K.SHA_RE.match(str(pair[1]))):
                bad.append(f'шаг {im}: выход {imya_f} без [путь, sha]')
    if d['itog'].get('status') not in K.STATUSY_ITOGA:
        bad.append(f'итог: статус {d["itog"].get("status")!r}')
    if d['itog'].get('status') != 'gotovo' and not str(d['itog'].get('prichina', '')).strip():
        bad.append(f'итог {d["itog"].get("status")} без причины')
    for p in d['popytki']:
        if not str(p.get('prichina', '')).strip():
            bad.append(f'попытка {p.get("nomer")}: «повтор не удался» без причины')
    if d['itog'].get('status') == 'gotovo':
        zamena = K.zamenennye(d['shagi'])
        for z in d['shagi']:
            if not K.zachten(z.get('imya'), z, zamena):
                bad.append(f'итог «gotovo», а шаг {z.get("imya")} — {z.get("status")}')
    return bad


def chestnyj_itog(d: dict) -> None:
    """Паспорт, записанный «готовым» при оборванных частях (до 14.12, `K.obryv`), читается как «не проверено» с причиной — не отвергается целиком."""
    itog = d.get('itog') or {}
    z = next((z for z in d.get('shagi') or [] if z.get('status') == 'ne_provereno' and K.obryv(z.get('imya'), z)), None)
    if z and itog.get('status') == 'gotovo':
        itog.update(status='ne_provereno', prichina=f'шаг {z["imya"]}: ne_provereno — {z.get("prichina", "")}'.strip())


NE_SOSTOYALAS = 'переделка не состоялась'   # начало причины в istoriya: такую попытку povtor.peredelok не считает
PREZHNYAYA = 'prezhnyaya'       # копия прежнего результата (паспорт и то, что шаг может переписать) на время пересчёта
ISTORIYA = 'istoriya'           # отвергнутые новые попытки
PREZHNYAYA_MODEL = 'prezhnyaya-model'   # прежние модели, переписанные на месте свежим вердиктом: не удаляем (директор 15.12, тумба 072640)
FAJLY_MODELI = ('glb', 'glb_tel')
SHAG_MODELI = 'gen'              # шаг, дающий НОВУЮ модель (`glb_syroy`)
SBOJ = ('сбой', 'ждёт ресурса')  # начало причины «не проверено», когда шаг не отработал (run.py «сбой шага/пакета», pamyat.ZHDET), а не судил


def sha_modeli(d: dict) -> str | None:
    """Отпечаток модели паспорта — сырой ответ генератора (`glb_syroy`): по нему отличают новую модель от перепроверки той же."""
    for z in d.get('shagi') or []:
        if 'glb_syroy' in (z.get('vyhod') or {}):
            return z['vyhod']['glb_syroy'][1]
    return None


def _prichina_popytki(d: dict) -> str:
    z = next((z for z in d['shagi'] if z['status'] == 'ne_proshla'), None) or next((z for z in d['shagi'] if z['status'] == 'ne_provereno'), None)
    return f'шаг {z["imya"]}: {z.get("prichina", "")}' if z else str(d['itog'].get('prichina', ''))


USTARELO = 'форма изменилась — покраска устарела'


class PasportIzmenyon(K.KontraktError):
    """Паспорт на диске не тот, что читали, или его держит другой прогон: не перезаписываем."""


class Pasport:
    def __init__(self, papka: str, d: dict):
        self.papka = papka
        self.put = os.path.join(papka, IMYA_FAYLA_PASPORTA)
        self.d = d

    @classmethod
    def otkryt(cls, papka: str, nomer: str, versiya_koda: str = 'neizvestno') -> 'Pasport':
        """Есть паспорт — читаем (битый или другого товара — ошибка, не затираем); нет — новый (на диск попадёт при первой записи)."""
        put = os.path.join(papka, IMYA_FAYLA_PASPORTA)
        if os.path.exists(put):
            otpechatok = K.sha_fayla(put)                                   # сперва отпечаток: подмена между ним и чтением даст отказ, а не затирание
            with open(put, encoding='utf-8') as f:
                d = json.load(f)
            if d.get('nomer') != K.polnyj_nomer(nomer):
                raise K.KontraktError(f'паспорт в {papka} — товара {d.get("nomer")}, а нужен {nomer}')
            chestnyj_itog(d)
            bad = proverit_pasport(d)
            if bad:
                raise K.KontraktError(f'паспорт {put} не годен: ' + '; '.join(bad[:5]))
            d['versiya_koda'] = versiya_koda
            pas = cls(papka, d)
            pas.na_diske = otpechatok
            pas.zapomnit_soderzhimoe()                              # пока прежние файлы на диске: шаг их перезапишет
            return pas
        pas = cls(papka, novyj(nomer, versiya_koda))
        pas.na_diske = None
        return pas

    # ----- чтение -----

    def zapis(self, imya: str) -> dict | None:
        for z in self.d['shagi']:
            if z['imya'] == imya:
                return z
        return None

    def zapisi(self) -> dict:
        return {z['imya']: z for z in self.d['shagi']}

    def abs_put(self, put: str) -> str:
        return put if os.path.isabs(put) else os.path.join(self.papka, put)

    def fayly(self) -> dict:
        """Логическое имя файла → абсолютный путь по записям шагов (позднее перекрывает раннее). Для `Tovar.fayly`."""
        out = {}
        for z in self.d['shagi']:
            if z['status'] in K.STATUSY:                    # у «не проверено» выходы бывают только из K.MOZHNO_BEZ_PROVERKI
                for imya, (put, _sha) in (z.get('vyhod') or {}).items():
                    out[imya] = self.abs_put(put)
        return out

    def ubrannye(self) -> dict:
        """Файлы, убранные чисткой после листа (`chistka.py`): абсолютный путь → sha из записи. Для хеша входа следующего шага."""
        out = {}
        for z in self.d['shagi']:
            for imya_f, (put, sha) in (z.get('vyhod') or {}).items():
                if imya_f in z.get('ubrano', ()) and not os.path.isfile(self.abs_put(put)):
                    out[self.abs_put(put)] = sha
        return out

    def sha_vyhoda(self, imya_fayla: str) -> str | None:
        for z in reversed(self.d['shagi']):
            pair = (z.get('vyhod') or {}).get(imya_fayla)
            if pair:
                return pair[1]
        return None

    def nuzhen_pereschet(self, imya: str, vhod_sha: str, suho: bool = False) -> bool:
        """Нужно ли считать шаг: записи нет; сменился хеш входа; файл выхода пропал или изменён; `ne_provereno` в настоящем (не --suho) прогоне."""
        z = self.zapis(imya)
        if z is None or z.get('vhod_sha') != vhod_sha:
            return True
        if z['status'] == 'ne_provereno' and not suho:
            return True
        for imya_f, (put, sha) in (z.get('vyhod') or {}).items():
            p = self.abs_put(put)
            if not os.path.isfile(p) and imya_f in z.get('ubrano', ()):
                continue
            if not os.path.isfile(p) or K.sha_fayla(p) != sha:
                return True
        return False

    # ----- запись -----

    def zapomnit_soderzhimoe(self) -> None:
        """`soderzhimoe`: байтовый sha12 → sha12 содержимого (`K.sha_soderzhimogo`) всех GLB, какие были у товара. Зовётся при открытии и перед записью;
        старые записи не удаляются: строка человека ссылается на байты файла, которого уже нет."""
        karta = dict(self.d.get('soderzhimoe') or {})
        for z in self.d.get('shagi') or []:
            for put, sha in (z.get('vyhod') or {}).values():
                p = self.abs_put(put)
                if put.endswith('.glb') and str(sha)[:12] not in karta and os.path.isfile(p):
                    karta[K.sha_fayla(p)[:12]] = K.sha_soderzhimogo(p)
        if karta:
            self.d['soderzhimoe'] = karta

    tolko_chtenie = False                        # --suho по существующему паспорту: считаем в памяти, на диск не пишем ничего

    na_diske = False      # отпечаток файла паспорта на момент чтения или своей записи; None — файла не было; False — не сверяем (собран не через otkryt)
    konflikt = ''         # почему паспорт больше не пишем
    bez_otkaza = False    # движок: вместо исключения — пометка `konflikt`, остальные товары пачки досчитываются

    def _otkazat(self, beda: str) -> None:
        """Чужое не затираем, своё не теряем (в нём могут быть оплаченные шаги): наша версия ложится рядом."""
        kopiya = f'{self.put}.ne-zapisan-{os.getpid()}'
        zapisat_json_atomno(kopiya, self.d)
        self.konflikt, self.tolko_chtenie = f'{beda} — не перезаписываю; моя версия: {os.path.basename(kopiya)}', True
        if not self.bez_otkaza:
            raise PasportIzmenyon(f'{self.put}: {self.konflikt}')

    def _sverit(self) -> bool:
        """Паспорт всё ещё тот, что читали (или писали сами). False — отказ (`konflikt`)."""
        if self.konflikt:
            return False
        if self.na_diske is not False and (K.sha_fayla(self.put) if os.path.isfile(self.put) else None) != self.na_diske:
            self._otkazat('паспорт изменился на диске с момента чтения (другой процесс)')
            return False
        return True

    def zapisat(self) -> None:
        if self.tolko_chtenie:
            return
        with ZM.tovar(self.papka) as moy:
            if not moy:
                self._otkazat('товар сейчас считает другой прогон')
            elif self._sverit():
                self._zapisat()

    def _zapisat(self) -> None:
        self.zapomnit_soderzhimoe()
        bad = proverit_pasport(self.d)
        if bad:
            raise K.KontraktError('паспорт не годен, не пишу: ' + '; '.join(bad[:5]))
        zapisat_json_atomno(self.put, self.d)
        if self.na_diske is not False:
            self.na_diske = K.sha_fayla(self.put)

    def slit_polya(self, polya: dict) -> None:
        """Поля верхнего уровня (`vhod`, `put`, `gen`), которые отдал шаг. Имя «слить» — историческое: поле ЗАМЕНЯЕТСЯ целиком; по частям в одно поле не пишет ни один шаг (git grep 13.12:
        put/vhod — только `shag_put` и `kodom`, gen — `shag_gen*`/`kodom`, каждый отдаёт поле полностью). Нужна дозапись — отдельным явным способом, не слиянием по умолчанию."""
        for k, v in polya.items():
            if k not in K.POLYA_OT_SHAGA:
                raise K.KontraktError(f'поле паспорта {k!r} шаг писать не может')
            self.d[k] = dict(v)          # поле шага — ЦЕЛИКОМ (13.12): условный ключ прошлого запуска (forma_glb, ne_mv, pozy, predupr…) не переживает новый; шаг, не отдавший поле, его не трогает

    def dobavit_popytku(self, prichina: str, parametry: dict | None = None, generaciya: bool = False, vernut_na: str | None = None, otkaz: dict | None = None) -> int:
        """Запись о попытке. `parametry` (переделка run.py) — полный набор параметров по шагам, с которым идёт следующая попытка; `generaciya` — считается в лимит генераций;
        `otkaz` {shag, kod, rychag} — отказ, из-за которого сделана эта переделка (kod — слово причины без чисел): тот же отказ дважды подряд = стоп."""
        if not str(prichina).strip():
            raise K.KontraktError('попытка без причины')
        nomer = len(self.d['popytki']) + 1
        zap = {'nomer': nomer, 'prichina': str(prichina)}
        if parametry is not None:
            zap.update(parametry=parametry, generaciya=bool(generaciya), vernut_na=vernut_na)
        if otkaz is not None:
            zap['otkaz'] = {'shag': str(otkaz.get('shag', '')), 'kod': str(otkaz.get('kod', '')), 'rychag': str(otkaz.get('rychag', ''))}
        self.d['popytki'].append(zap)
        return nomer

    def _sbrosit_itog(self, prichina: str) -> None:
        self.d['itog'] = {'status': 'ne_provereno', 'prichina': prichina, 'sha_glb': None, 'sha_glb_tel': None}

    def snyat_posle(self, imya: str, poryadok, vklyuchaya: bool = False, prichina: str = 'вход изменился') -> list:
        """Снять записи шагов, что идут ПОСЛЕ `imya` по порядку (и сам `imya`, если `vklyuchaya`). → имена снятых."""
        poryadok = list(poryadok)
        if imya not in poryadok:
            raise K.KontraktError(f'шага {imya!r} нет в порядке {poryadok}')
        granica = poryadok.index(imya) + (0 if vklyuchaya else 1)
        snyat_imena = set(poryadok[granica:])
        snyato = [z['imya'] for z in self.d['shagi'] if z['imya'] in snyat_imena]
        if snyato:
            self.d['shagi'] = [z for z in self.d['shagi'] if z['imya'] not in snyat_imena]
            self._sbrosit_itog(f'сняты шаги {", ".join(snyato)}: {prichina}')
        return snyato

    def vyhod_na_meste(self, imya: str) -> bool:
        """Запись шага есть, и каждый её выходной файл лежит на диске с тем же sha (прошедший результат цел)."""
        z = self.zapis(imya)
        if z is None:
            return False
        for imya_f, (put, sha) in (z.get('vyhod') or {}).items():
            p = self.abs_put(put)
            if not os.path.isfile(p) and imya_f in z.get('ubrano', ()):
                continue
            if not os.path.isfile(p) or K.sha_fayla(p) != sha:
                return False
        return True

    def gotov(self) -> bool:
        return self.d['itog'].get('status') == 'gotovo'

    def zapisat_shag(self, imya: str, rez: K.Rezultat, vhod_sha: str, poryadok, dannye_sha: str | None = None, polya: dict | None = None) -> list:
        """Записать результат шага. → имена снятых следующих шагов (новый выход, другой статус — следующие шаги устарели).
        `dannye_sha` — хеш входа БЕЗ версии кода шага: по нему run.py отличает «сменился код» от «сменился вход» (платный шаг при смене одного кода не пересчитывается)."""
        poryadok = list(poryadok)
        if imya not in poryadok:
            raise K.KontraktError(f'шага {imya!r} нет в порядке {poryadok}')
        rez.proverit()
        vyhod = {}
        for imya_f, put in rez.vyhod.items():
            p = os.path.abspath(put)
            rel = os.path.relpath(p, self.papka)
            vyhod[imya_f] = [p if rel.startswith('..') else rel, K.sha_fayla(p)]
        staraya = self.zapis(imya)
        novaya = {'imya': imya, 'status': rez.status, 'prichina': rez.prichina, 'chisla': rez.chisla, 'vhod_sha': vhod_sha,
                  'vyhod': vyhod, 'vremya_s': round(float(rez.vremya_s), 3), 'dollary': round(float(rez.dollary), 6)}
        if dannye_sha:
            novaya['dannye_sha'] = dannye_sha
        novaya.update(polya or {})
        bylo = {k: v[1] for k, v in ((staraya or {}).get('vyhod') or {}).items()}
        stalo = {k: v[1] for k, v in vyhod.items()}
        for k, sha in stalo.items():          # шаг раньше не объявлял файл выходом, но писал его sha в числа: то же содержимое — не «другой результат»
            prezhnij = str(((staraya or {}).get('chisla') or {}).get(f'sha_{k}') or '')
            if k not in bylo and prezhnij and sha.startswith(prezhnij):
                bylo[k] = sha
        izmenilos = staraya is None or staraya['status'] != novaya['status'] or bylo != stalo
        snyato = self.snyat_posle(imya, poryadok, prichina=f'шаг {imya} дал другой результат') if izmenilos else []
        if staraya is None:
            self.d['shagi'].append(novaya)
        else:
            self.d['shagi'][self.d['shagi'].index(staraya)] = novaya
        self.d['shagi'].sort(key=lambda z: poryadok.index(z['imya']) if z['imya'] in poryadok else len(poryadok))
        self.d['dollary_vsego'] = round(self.d['dollary_vsego'] + float(rez.dollary), 6)
        dobavit_clore(self.d, rez)
        self.slit_polya(rez.pasport)
        for pr in rez.popytki:
            self.dobavit_popytku(pr)
        if izmenilos:                                                            # ничего не изменилось — итог не трогаем
            self._sbrosit_itog(f'шаг {imya} пересчитан, итог ещё не посчитан')
        self.zapisat()
        return snyato

    # ----- переделка не заслоняет годную (директор 13.12, шкаф-купе) -----

    def _fayly_shagov(self) -> set:
        """Выходные файлы шагов, лежащие внутри папки товара (чужие пути не копируем и не трогаем)."""
        return {p for z in self.d['shagi'] for p, _ in (z.get('vyhod') or {}).values() if not os.path.isabs(p)}

    def zapomnit_godnuyu(self) -> dict | None:
        """Прогон начинается по товару с готовой моделью (выход `glb`) → паспорт прежнего результата в память (на диск — `sberech_godnuyu` перед шагом,
        который что-то перепишет). Копия прерванного прогона на диске — она и есть прежний результат. → паспорт или None."""
        put = os.path.join(self.papka, PREZHNYAYA, IMYA_FAYLA_PASPORTA)
        if os.path.exists(put):
            with open(put, encoding='utf-8') as f:
                return json.load(f)
        if sha_modeli(self.d) is None and self.sha_vyhoda('glb') is None:            # есть модель (и бракованная) — есть что терять
            return None
        return copy.deepcopy(self.d)

    def sberech_godnuyu(self, staryj: dict, imena: set | None = None) -> bool:
        """Перед запуском шага: паспорт годной и выходы шагов `imena` (None — всех) → в `prezhnyaya/`. Копируем лениво, только то, что шаг может переписать:
        копии всех «готовых» разом — гигабайты и ENOSPC (совет 325). Берётся лишь файл, что на месте ровно тот, что в паспорте годной.
        → False: какого-то из них уже нет или он переписан — вернуть годную целиком нечем."""
        kopiya = os.path.join(self.papka, PREZHNYAYA)
        pasport = os.path.join(kopiya, IMYA_FAYLA_PASPORTA)
        if not os.path.exists(pasport):
            os.makedirs(kopiya, exist_ok=True)
            zapisat_json_atomno(pasport, staryj)
        celaya = True
        for z in staryj['shagi']:
            if imena is not None and z['imya'] not in imena:
                continue
            for imya_f, (rel, sha) in (z.get('vyhod') or {}).items():
                dst = os.path.join(kopiya, rel)
                if os.path.isabs(rel) or os.path.isfile(dst):
                    continue
                src = os.path.join(self.papka, rel)
                if os.path.isfile(src) and K.sha_fayla(src) == sha:
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copy2(src, dst + '.chast')                            # обрезанная копия не должна сойти за полную
                    os.replace(dst + '.chast', dst)
                elif imya_f not in z.get('ubrano', ()):
                    celaya = False
        return celaya

    def zabyt_godnuyu(self) -> None:
        self.otlozhit_prezhnyuyu_model()
        shutil.rmtree(os.path.join(self.papka, PREZHNYAYA), ignore_errors=True)

    def otlozhit_prezhnyuyu_model(self) -> dict | None:
        """Перед удалением `prezhnyaya/`: шаг переписал модель на месте → прежняя переезжает в `prezhnyaya-model/<N>/` и записывается в паспорт
        (`prezhnie_modeli`) — её можно показать и вернуть. Модель на месте та же или такая уже отложена — не копим. → запись или None."""
        kopiya = os.path.join(self.papka, PREZHNYAYA)
        put = os.path.join(kopiya, IMYA_FAYLA_PASPORTA)
        if not os.path.isfile(put):
            return None
        with open(put, encoding='utf-8') as f:
            staryj = json.load(f)
        fayly = {}
        for z in staryj['shagi']:
            for imya_f, (rel, sha) in (z.get('vyhod') or {}).items():
                if imya_f not in FAJLY_MODELI or os.path.isabs(rel) or not os.path.isfile(os.path.join(kopiya, rel)):
                    continue
                est = os.path.join(self.papka, rel)
                if not (os.path.isfile(est) and K.sha_fayla(est) == sha):
                    fayly[imya_f] = [rel, sha]
        spisok = self.d.get('prezhnie_modeli') or []
        if not fayly or any(all((x['fayly'].get(k) or [None, None])[1] == v[1] for k, v in fayly.items()) for x in spisok):
            return None
        n = len(spisok) + 1
        while os.path.exists(os.path.join(self.papka, PREZHNYAYA_MODEL, str(n))):
            n += 1
        papka = os.path.join(PREZHNYAYA_MODEL, str(n))
        for rel, _sha in fayly.values():
            dst = os.path.join(self.papka, papka, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            os.replace(os.path.join(kopiya, rel), dst)
        zapis = {'kogda': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'papka': papka, 'itog': staryj['itog'].get('status'),
                 'prichina': str(staryj['itog'].get('prichina') or '')[:300], 'fayly': fayly}
        self.d['prezhnie_modeli'] = spisok + [zapis]
        self.zapisat()
        return zapis

    def poteryano(self, staryj: dict, poryadok, platnye) -> str:
        """Пересчёт ТОЙ ЖЕ модели не довёл до прежнего результата не из-за брака → что пропало; '' — прежнее держать незачем.
        Не держим: новое «готово»; настоящий брак (свежий вердикт главнее); сменились выход или статус платного шага (другая модель или другой вход).
        Пропажа: записи шага больше нет (пачка оборвана) или прошедший шаг не отработал (`SBOJ`). «Не проверено» как вердикт шага — свежее и главнее."""
        if self.d['itog']['status'] == 'gotovo' or any(z['status'] == 'ne_proshla' and not K.na_proverke(z) for z in self.d['shagi']):
            return ''
        novye = {z['imya']: z for z in self.d['shagi']}
        slepok = lambda z: (z['status'], {k: v[1] for k, v in (z.get('vyhod') or {}).items()})  # noqa: E731
        bylo = [z for z in staryj['shagi'] if z['imya'] in poryadok]
        if any(z['imya'] in platnye and (z['imya'] not in novye or slepok(novye[z['imya']]) != slepok(z)) for z in bylo):
            return ''
        propali = [z['imya'] for z in bylo if z['imya'] not in novye]
        if propali:
            return f'пропали записи {", ".join(propali)}'
        sboj = [z['imya'] for z in bylo if (z['status'] == 'proshla' or K.na_proverke(z)) and novye[z['imya']]['status'] == 'ne_provereno'
                and str(novye[z['imya']].get('prichina') or '').startswith(SBOJ)]
        return f'сбой шага {", ".join(sboj)}' if sboj else ''

    def peredelka_bez_verdikta(self, staryj: dict) -> str:
        """Переделка или перепроход не дали ни новой модели, ни нового вердикта (не дали машину или диск, сеть, позы не посчитаны, фото для рычага кончились)
        → причина: прежнюю модель с её вердиктом не стираем (пуф 138496, 14.12: «ждёт ресурса» затёрло дошедшую модель). Правило (директор 15.12):
        прежняя модель держится, пока нет новой, — был в ней брак или нет (8 товаров к1 «решить глазом» остались без модели). '' — не тот случай:
        есть другая модель; сменились фото карточки (прежняя — от старого входа); шаг «не относится»; переделки в этот раз не было, а товар был «готово»
        (сменился вход — старую не держим, сбой разбирает `poteryano`) или пришёл свежий брак (он главнее); модель та же, а оспоренный шаг отработал заново."""
        byla, est = sha_modeli(staryj), sha_modeli(self.d)
        if byla is None or est not in (None, byla):
            return ''
        foto = (staryj.get('vhod') or {}).get('foto')
        if (self.d.get('vhod') or {}).get('foto', foto) != foto or any(z['status'] == 'ne_primenyaetsya' for z in self.d['shagi']):
            return ''
        brak = lambda z: z['status'] == 'ne_proshla' and not K.na_proverke(z)  # noqa: E731
        glazom = lambda z: (z.get('chisla') or {}).get('polosa') in K.NA_PROVERKE_POLOSY  # noqa: E731
        if est is None:
            if len(self.d['popytki']) <= len(staryj['popytki']) and (staryj['itog']['status'] == 'gotovo' or any(brak(z) for z in self.d['shagi'])):
                return ''
        else:                                                               # модель на месте: держим, только если переделка сняла оспоренный шаг и не судила заново
            sporny = next((z['imya'] for z in staryj['shagi'] if brak(z)), None) or next((z['imya'] for z in staryj['shagi'] if glazom(z)), None)
            novyj = next((z for z in self.d['shagi'] if z['imya'] == sporny), {})
            if (sporny is None or not any('parametry' in p for p in self.d['popytki'])
                    or novyj.get('status') in ('proshla', 'ne_proshla') or glazom(novyj)):
                return ''
        z = next((z for z in self.d['shagi'] if z['status'] != 'proshla'), None)
        chto = f'{z["imya"]}: {str(z.get("prichina") or z["status"])[:200]}' if z else 'записи шагов сняты'
        return f'{NE_SOSTOYALAS} — {chto}'

    def vernut_godnuyu(self, staryj: dict, i_bez_novoj: bool = False, poryadok=(), platnye=(), tolko_poteri: bool = False) -> dict | None:
        """После прогона. Прежний результат (паспорт и файлы) на место в двух случаях: был «готово», а новая модель (другая генерация) не «готово» —
        новая попытка в `istoriya` и `<папка>/istoriya/<N>/`; или пересчёт той же модели оборван либо сорвался (`poteryano`). Та же модель, честно
        перепроверенная новыми правилами, — свежий вердикт главнее; новой модели нет вовсе (сбой машины при новом фото) — прежний результат старого входа
        не держим. `i_bez_novoj` — вернуть «готовую» и без новой модели (сухой прогон, пропуск уже отвергнутого).
        `tolko_poteri` — прогон оборван на середине: возвращаем только потерю, копию иначе НЕ трогаем (досчитает следующий запуск).
        → запись истории, {} (вернули, а новой попытки не было) или {'poterya': …}; None — не возвращали."""
        if not self.tolko_chtenie and not self._sverit():                      # до перемещения файлов: чужой паспорт — чужие и файлы
            return None
        kopiya = os.path.join(self.papka, PREZHNYAYA)
        novyj, novaya_sha, staraya_sha = self.d, sha_modeli(self.d), sha_modeli(staryj)
        po_godnoj = (not tolko_poteri and staryj['itog']['status'] == 'gotovo' and novyj['itog']['status'] != 'gotovo'
                     and (i_bez_novoj or novaya_sha not in (None, staraya_sha)))
        poterya = '' if po_godnoj else (self.peredelka_bez_verdikta(staryj) or self.poteryano(staryj, list(poryadok), set(platnye)))
        if not po_godnoj and not poterya:
            if not tolko_poteri:
                self.zabyt_godnuyu()                                            # свежий вердикт главнее, но прежнюю модель не теряем
            return None
        n = len(staryj.get('istoriya') or []) + 1
        arhiv = os.path.join(ISTORIYA, str(n))
        dengi = round(float(novyj['dollary_vsego']) - float(staryj['dollary_vsego']), 6)
        byla = novaya_sha not in (None, staraya_sha) or dengi > 0              # сухой прогон и пропуск отвергнутого — не попытка
        novye = self._fayly_shagov()
        self.d = copy.deepcopy(staryj)
        starye = self._fayly_shagov()
        otpechatki = {rel: sha for z in staryj['shagi'] for rel, sha in (z.get('vyhod') or {}).values()}
        ubrannye = {z['vyhod'][f][0] for z in staryj['shagi'] for f in z.get('ubrano', ()) if f in (z.get('vyhod') or {})}
        for rel in sorted(novye | starye):
            put, prezhnij = os.path.join(self.papka, rel), os.path.join(kopiya, rel)
            menyalsya = os.path.isfile(put) and not (rel in starye and K.sha_fayla(put) == otpechatki.get(rel))
            if menyalsya and byla:
                os.makedirs(os.path.dirname(os.path.join(self.papka, arhiv, rel)), exist_ok=True)
                shutil.move(put, os.path.join(self.papka, arhiv, rel))
            elif menyalsya and rel in ubrannye:                                 # убранный чисткой промежуточный пересоздан: оставить — «файл изменён»
                os.remove(put)                                                  # и следующий прогон снял бы годной шаги
            if os.path.isfile(prezhnij):
                shutil.copy2(prezhnij, put)
        zapis = {'poterya': poterya} if poterya else {}
        if byla:
            zapis = {**zapis, 'kogda': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'itog': novyj['itog']['status'], 'prichina': _prichina_popytki(novyj), 'papka': arhiv,
                     'dollary': dengi, 'model_byla': bool(novaya_sha), 'popytki': novyj['popytki'][len(staryj['popytki']):],
                     'vhod': {z['imya']: z.get('vhod_sha') for z in novyj['shagi']},
                     'shagi': {z['imya']: {'status': z['status'], 'prichina': z.get('prichina', '')} for z in novyj['shagi']}}
            self.d.setdefault('istoriya', []).append(zapis)
        if novyj.get('prezhnie_modeli'):                                        # отложенное за этот прогон не выпадает из паспорта
            self.d['prezhnie_modeli'] = novyj['prezhnie_modeli']
        self.d['dollary_vsego'] = novyj['dollary_vsego']                        # потраченное не забываем: потолок на товар считается по нему
        if 'dollary_clore' in novyj:
            self.d['dollary_clore'] = novyj['dollary_clore']
        if po_godnoj or byla:                                                   # потеря без трат — паспорт прежний байт в байт
            self.d['versiya_koda'] = novyj['versiya_koda']
        self.zapisat()
        shutil.rmtree(kopiya, ignore_errors=True)
        return zapis

    def vosstanovit_ostatok(self, poryadok, platnye) -> str:
        """Копия от убитого прогона (его `finally` не отработал): пропавший прежний результат возвращаем ДО всякой работы. → что вернули или ''."""
        put = os.path.join(self.papka, PREZHNYAYA, IMYA_FAYLA_PASPORTA)
        if not os.path.isfile(put):
            return ''
        with open(put, encoding='utf-8') as f:
            staryj = json.load(f)
        z = self.vernut_godnuyu(staryj, poryadok=poryadok, platnye=platnye, tolko_poteri=True)
        return (z or {}).get('poterya', '')

    def otvergnuto(self, imya: str, vhod_sha: str) -> bool:
        """Этот вход шага уже давал модель хуже прежней годной — второй раз за него не платим."""
        return any(z.get('model_byla') and (z.get('vhod') or {}).get(imya) == vhod_sha for z in self.d.get('istoriya') or [])

    def proverit_fayly(self, poryadok) -> list:
        """Сверить с диском: файл выхода пропал или его sha не тот → запись этого шага и всех следующих снимается (перезапись GLB снимает приёмку).
        → [(шаг, что не так)]."""
        poryadok = list(poryadok)
        nashli = []
        for z in sorted(self.d['shagi'], key=lambda z: poryadok.index(z['imya']) if z['imya'] in poryadok else len(poryadok)):
            for imya_f, (put, sha) in (z.get('vyhod') or {}).items():
                p = self.abs_put(put)
                if not os.path.isfile(p):
                    if imya_f in z.get('ubrano', ()):
                        continue
                    nashli.append((z['imya'], f'файла {imya_f} нет'))
                    break
                if K.sha_fayla(p) != sha:
                    nashli.append((z['imya'], f'файл {imya_f} изменён после записи'))
                    break
            if nashli:
                break
        if nashli:
            im, pr = nashli[0]
            self.snyat_posle(im, poryadok, vklyuchaya=True, prichina=pr)
            self.zapisat()
        return nashli

    def zapisat_itog(self, obyazatelnye, imya_glb: str = 'glb', imya_glb_tel: str = 'glb_tel') -> dict:
        """Посчитать итог (`kontrakt.schitat_itog`) и записать. sha «на диске» берётся из файла, а не из паспорта."""
        sha_zap = self.sha_vyhoda(imya_glb)
        put = None
        for z in reversed(self.d['shagi']):
            if imya_glb in (z.get('vyhod') or {}):
                put = self.abs_put(z['vyhod'][imya_glb][0])
                break
        sha_disk = K.sha_fayla(put) if put and os.path.isfile(put) else None
        sha_tel = self.sha_vyhoda(imya_glb_tel)
        self.d['itog'] = K.schitat_itog(self.zapisi(), list(obyazatelnye), sha_zap, sha_disk, sha_tel)
        star = [f"{z['imya']}: {z['ustarelo']}" for z in self.d['shagi'] if z.get('ustarelo')]
        if star and self.d['itog']['status'] in ('gotovo', 'ne_provereno'):
            self.d['itog'].update(status='ne_provereno', prichina=f'{USTARELO} ({"; ".join(star)})')
        if self.d['itog']['status'] == 'gotovo':                        # «годен» — только в размере карточки (директор 14.12: два «годен» лежали сырыми)
            from . import sverka_razmera as SR  # noqa: PLC0415
            ne = SR.ne_v_razmer(put, SR.karta(self.d), osi=True)
            if ne:
                self.d['itog'].update(status='ne_provereno', prichina=ne)
        self.zapisat()
        return self.d['itog']
