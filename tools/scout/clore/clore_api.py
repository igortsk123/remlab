"""Клиент Clore.ai (api.clore.ai/v1) — второй рынок GPU рядом с Salad (директор 13.12, TG 5865). Только стандартная библиотека, без записи ключа в журналы.

Ключ — из переменной `CLORE_API_KEY` или файла `~/scout-scenes/clore.env` (строка `CLORE_API_KEY=…`); нигде не печатается (`__repr__` и сообщения об ошибках его не содержат).
Цены Clore — в СУТКИ (`usd.on_demand_usd` — USD/сутки; час = сутки / 24); платформа считает по минутам.
Лимиты API: ~1 запрос/с, `create_order` — раз в 5 с, код ответа 5 = «слишком часто» → пауза и повтор. Транспорт подменяется (`transport`) — тесты идут без сети.
Докой не закрыто (проверяет только платная проба, см. `clore_proba.py`): вход в ЧАСТНЫЙ реестр (ghcr) — поля логина в `create_order` не описаны; смысл `command` и `required_price`."""
import json
import os
import datetime
import re
import statistics
import sys
import time
import urllib.error
import urllib.request

API = 'https://api.clore.ai/v1'
KEY_FILE = '~/scout-scenes/clore.env'
SUTKI = 24.0
PAPKA_SPISKOV = '~/remlab-logs/clore'
CHERNYE_FAYLY = ('chernyj-spisok.txt', 'chernyj-spisok.tsv')    # .txt — общий (директор 13.12), .tsv — записи до него
BELYE_FAYLY = ('belyj-spisok.txt', 'belyj-spisok.tsv')
KARANTIN_FAYL = 'karantin-spisok.txt'                           # тот же формат, что chernyj-spisok.txt

# ——— отмена заказа — только по правилам драйвера или с разрешением директора (владелец TG 6471, Z156) ———
OTMENA_RAZRESHENA = '~/.local/state/remlab/clore-otmena-razreshena'     # строки «номер_заказа срок»; срок — секунды unix или ISO (UTC), не дальше 15 мин вперёд
OTMENA_ZHURNAL = '~/.local/state/remlab/clore-otmena.log'
OTMENA_SROK_MAX_S = 900
OTMENA_OTKAZ = 'отмена без слова директора запрещена'
# правила драйвера: не поднялась за предел (30 мин), простой без задания > prostoj_max_min (10), срок держания (12 ч) и служебные пути самого драйвера
PRICHINY_DRAJVERA = frozenset({'ne_podnyalas', 'prostoj', 'srok_derzhaniya', 'drayver_molchit', 'mashina_mertva', 'potolok_deneg', 'konec_progona',
                               'sosed_gruppy', 'gashenie_progona', 'render_svoj_zakaz', 'proba_svoj_zakaz'})
SVOI_VYZOV = ('clore_driver.py', 'clore_driver.py')                     # (файл, вызвавший cancel_order; файл, вызвавший его) — для причин драйвера
VYZOV_ISKLYUCHENIYA = {'proba_svoj_zakaz': ('clore_proba.py', None), 'render_svoj_zakaz': ('clore_driver.py', 'clore_render.py')}
_OTMENA = object()

# ——— защита идущих заказов (директор 27.12, Z163-n9: видеокарты Z167 не потерять) ———
# Файл заводит директор: строки «номер_заказа до_UTC» (unix-секунды или ISO). Пока срок не вышел — заказ НЕЛЬЗЯ отменить НИКАК: ни по правилу драйвера, ни с разрешением
# директора (снять защиту — только убрать строку), и нельзя сократить срок (set_order_* меньше текущего конца). Строка без срока или с мусором вместо срока — защита бессрочная.
ZASHCHISHCHENO = '~/.local/state/remlab/clore-zashchishcheno'
ZASHCHITA_OTKAZ = 'заказ под защитой (clore-zashchishcheno): отмена и сокращение срока запрещены'


def _stop_all() -> str:
    """Общий рубильник платного (`rules/paid-steps.json: stop_all`, Z512): причина отказа или ''."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if here not in sys.path:
        sys.path.append(here)
    import paid_control
    return paid_control.stop_all()


class CloreError(RuntimeError):
    pass


def _vyzov(glubina: int) -> tuple:
    """Имена файлов двух вызывающих кадров: кто вызвал метод и кто вызвал вызвавшего."""
    out = []
    for k in (glubina, glubina + 1):
        try:
            out.append(os.path.basename(sys._getframe(k).f_code.co_filename))
        except ValueError:
            out.append(None)
    return tuple(out)


def _po_pravilu(prichina: str, vyzov: tuple) -> bool:
    """Причина из правил драйвера И вызов оттуда, откуда её вправе звать (None в шаблоне — любой файл)."""
    if prichina not in PRICHINY_DRAJVERA:
        return False
    return all(w is None or w == f for w, f in zip(VYZOV_ISKLYUCHENIYA.get(prichina, SVOI_VYZOV), vyzov))


def _srok(t: str):
    try:
        return float(t)
    except ValueError:
        pass
    try:
        d = datetime.datetime.fromisoformat(t.replace('Z', '+00:00'))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)).timestamp()


def chitat_klyuch(env=None, path=KEY_FILE) -> str:
    env = os.environ if env is None else env
    k = (env.get('CLORE_API_KEY') or '').strip()
    if k:
        return k
    p = os.path.expanduser(path)
    if os.path.exists(p):
        for s in open(p, encoding='utf-8'):
            if s.startswith('CLORE_API_KEY='):
                return s.split('=', 1)[1].strip().strip('"\'')
    raise CloreError('нет ключа: переменная CLORE_API_KEY или файл ' + path)


def _http(method: str, url: str, headers: dict, body, timeout: int):
    data = None if body is None else json.dumps(body).encode('utf-8')
    req = urllib.request.Request(url, data=data, headers={**headers, **({'Content-Type': 'application/json'} if data else {})}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode('utf-8') or '{}')
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode('utf-8') or '{}')
        except ValueError:
            return e.code, {}


class Clore:
    def __init__(self, key: str, transport=None, sleep=time.sleep, clock=time.time, min_gap_s: float = 1.1, order_gap_s: float = 5.2, papka_spiskov: str = PAPKA_SPISKOV):
        self._key, self.transport, self.sleep, self.clock = key, transport or _http, sleep, clock
        self.papka_spiskov = papka_spiskov                                    # где белый/чёрный списки и карантин: замок `create_order` читает их КАЖДЫЙ раз
        self.min_gap_s, self.order_gap_s, self._last, self._last_order = min_gap_s, order_gap_s, 0.0, 0.0
        self.otmena_fayl, self.otmena_zhurnal = OTMENA_RAZRESHENA, OTMENA_ZHURNAL
        self.zashchita_fayl = ZASHCHISHCHENO

    def __repr__(self):
        return 'Clore(key=<скрыт>)'

    def call(self, method: str, path: str, body=None, timeout: int = 60, retries: int = 4, _otmena=None) -> dict:
        """Один вызов с паузой между запросами и повтором при коде 5 / HTTP 429. Ответ с code != 0 → CloreError (без ключа в тексте).
        `cancel_order` — только через `Clore.cancel_order` (правила отмены там)."""
        if path == 'create_order' and _stop_all():                            # Z512: общий рубильник платного — заказа нет, до сети не доходим
            raise CloreError(f'create_order: {_stop_all()}')
        if path == 'create_order':                                            # Z163 (владелец TG 6732): заказ ТОЛЬКО на белый сервер; чужой, чёрный, карантин, без номера — отказ ДО сети
            otkaz = self.ne_belyj(body)
            if otkaz:
                raise CloreError(f'create_order: {otkaz}')
        if path == 'cancel_order' and self._zashchishchen((body or {}).get('id')):           # защита выше правила драйвера и слова директора: проверка и тут, чтобы не обошли прямым call
            self._zhurnal_otmeny('ОТКАЗ-ЗАЩИТА', (body or {}).get('id'), 'прямой call', '<-'.join(str(x) for x in _vyzov(2)))
            raise CloreError(f'cancel_order: {ZASHCHITA_OTKAZ}')
        if path.startswith('set_order') and isinstance(body, dict) and 'rental_hours' in body:
            otkaz = self._ne_sokrashchat(body)
            if otkaz:
                self._zhurnal_otmeny('ОТКАЗ-ЗАЩИТА-СРОК', body.get('order_id', body.get('id')), f'{path} {body.get("rental_hours")} ч', '<-'.join(str(x) for x in _vyzov(2)))
                raise CloreError(f'{path}: {otkaz}')
        if path == 'cancel_order' and _otmena is not _OTMENA:
            self._zhurnal_otmeny('ОТКАЗ', (body or {}).get('id'), 'прямой call', '<-'.join(str(x) for x in _vyzov(2)))
            raise CloreError(f'cancel_order: {OTMENA_OTKAZ} (прямой вызов call)')
        for n in range(retries + 1):
            gap = self.order_gap_s if path == 'create_order' else self.min_gap_s
            last = self._last_order if path == 'create_order' else self._last
            wait = gap - (self.clock() - last)
            if wait > 0:
                self.sleep(wait)
            code, d = self.transport(method, f'{API}/{path}', {'auth': self._key, 'User-Agent': 'remlab-konveyer/1.0'}, body, timeout)
            now = self.clock()
            self._last = now
            if path == 'create_order':
                self._last_order = now
            if code == 429 or (isinstance(d, dict) and d.get('code') == 5):
                if n < retries:
                    self.sleep(2 ** (n + 1))
                    continue
            if code != 200 and not isinstance(d, dict):
                raise CloreError(f'{path}: HTTP {code}')
            if code >= 400 or (isinstance(d, dict) and d.get('code') not in (0, None)):
                raise CloreError(f'{path}: HTTP {code} code {d.get("code")} {d.get("error", "")}'[:300])
            return d
        raise CloreError(f'{path}: лимит запросов, {retries} повторов')

    def ne_belyj(self, body) -> str | None:
        """Причина отказа в заказе или None, если сервер белый и не в чёрном/карантине. «Нет белой» = не заказываем (владелец 27.12 TG 6732: «бери только из белого списка, если там нет — значит нет»).
        Единый замок для драйвера, проб (`clore_proba`), `belye-30min` и ручных скриптов: идут через `Clore.call`. Обойти — только правкой самого белого списка."""
        sid = (body or {}).get('renting_server') if isinstance(body, dict) else None
        try:
            sid = int(sid)
        except (TypeError, ValueError):
            return 'нет белой: в заказе нет номера сервера — не заказываю'
        if sid in chernyj_spisok(self.papka_spiskov):
            return f'нет белой: сервер {sid} в чёрном списке — не заказываю'
        if sid in karantin_spisok(self.papka_spiskov):
            return f'нет белой: сервер {sid} в карантине — не заказываю'
        if sid not in belyj_spisok(self.papka_spiskov):
            return f'нет белой: сервер {sid} не в белом списке — чужих не заказываю (владелец TG 6732)'
        return None

    def wallets(self) -> dict:
        return {w['name']: w.get('balance') for w in self.call('GET', 'wallets').get('wallets', [])}

    def marketplace(self) -> list:
        return self.call('GET', 'marketplace', timeout=90).get('servers', [])

    def my_orders(self, completed: bool = False) -> list:
        return self.call('GET', 'my_orders' + ('?return_completed=true' if completed else '')).get('orders', [])

    def create_order(self, body: dict) -> dict:
        return self.call('POST', 'create_order', body)

    def set_order_hours(self, order_id, rental_hours: int) -> dict:
        """Продлить (или сократить) идущий заказ БЕЗ перезапуска машины: `rental_hours` — сколько часов всего с начала заказа; не дальше `mrl` сервера
        (дальше — только с `auto_renew`, мы его не включаем). Отказы Clore: `rental_hours_exceeds_mrl`, `renewal_in_progress` (за минуту до конца срока)."""
        return self.call('POST', 'set_order_auto_renew', {'order_id': order_id, 'rental_hours': int(rental_hours)})

    def cancel_order(self, order_id, prichina: str = '') -> dict:
        """Отмена заказа. Проходит, только если (а) её зовёт драйвер по своему правилу (`prichina` из `PRICHINY_DRAJVERA`, вызов из clore_driver.py) или
        (б) директор записал номер заказа в `OTMENA_RAZRESHENA` со сроком ≤ 15 мин. Иначе — отказ и строка в `OTMENA_ZHURNAL`."""
        vyzov = _vyzov(2)
        kto = '<-'.join(str(x) for x in vyzov)
        if self._zashchishchen(order_id):                                     # выше всего: ни правило драйвера, ни разрешение директора защиту не снимают
            self._zhurnal_otmeny('ОТКАЗ-ЗАЩИТА', order_id, prichina, kto)
            raise CloreError(f'cancel_order: {ZASHCHITA_OTKAZ}')
        if self._razresheno_direktorom(order_id):
            self._zhurnal_otmeny('РАЗРЕШЕНО-ДИРЕКТОРОМ', order_id, prichina, kto)
        elif _po_pravilu(prichina, vyzov):
            self._zhurnal_otmeny('ПРАВИЛО-ДРАЙВЕРА', order_id, prichina, kto)
        else:
            self._zhurnal_otmeny('ОТКАЗ', order_id, prichina, kto)
            raise CloreError(f'cancel_order: {OTMENA_OTKAZ}')
        return self.call('POST', 'cancel_order', {'id': order_id}, _otmena=_OTMENA)

    def _zashchishchen(self, order_id) -> bool:
        """Заказ в файле защиты и срок не вышел (или срока нет / не читается). Файла нет — не защищён; файл есть, но не читается — защищены ВСЕ (лучше отказать, чем потерять карту)."""
        try:
            with open(os.path.expanduser(self.zashchita_fayl), encoding='utf-8') as f:
                stroki = f.read().splitlines()
        except FileNotFoundError:
            return False
        except OSError:
            return True
        now = self.clock()
        for st in stroki:
            m = re.match(r'\s*(\d+)(?:\s+(\S+))?', st)
            if not m or m[1] != str(order_id).strip():
                continue
            srok = _srok(m[2]) if m[2] else None
            if srok is None or now < srok:
                return True
        return False

    def _ne_sokrashchat(self, body) -> str | None:
        """Причина отказа, если заказ защищён и новый срок (`rental_hours` от начала заказа) короче текущего конца; иначе None. Текущий конец — `et`, начало — `ct` из my_orders;
        не нашли заказ / нет `et` или `ct` / my_orders не ответил — для защищённого отказ (не знаем, что сокращаем — не трогаем)."""
        oid = body.get('order_id', body.get('id'))
        if not self._zashchishchen(oid):
            return None
        try:
            chasy = float(body['rental_hours'])
            zakaz = next((o for o in self.call('GET', 'my_orders').get('orders', []) if str(o.get('id')) == str(oid).strip()), None)
            ct, et = float(zakaz['ct']), float(zakaz['et'])
        except (CloreError, TypeError, ValueError, KeyError):
            return f'{ZASHCHITA_OTKAZ}; текущий срок заказа неизвестен — не меняю'
        if ct + chasy * 3600 < et:
            return f'{ZASHCHITA_OTKAZ}: {chasy:g} ч короче текущего срока ({(et - ct) / 3600:.2f} ч)'
        return None

    def _razresheno_direktorom(self, order_id) -> bool:
        try:
            with open(os.path.expanduser(self.otmena_fayl), encoding='utf-8') as f:
                stroki = f.read().splitlines()
        except OSError:
            return False
        now = self.clock()
        for st in stroki:
            m = re.match(r'\s*(\d+)\s+(\S+)', st)
            if not m or m[1] != str(order_id).strip():
                continue
            srok = _srok(m[2])
            if srok is not None and now < srok <= now + OTMENA_SROK_MAX_S:
                return True
        return False

    def _zhurnal_otmeny(self, itog: str, order_id, prichina, kto) -> None:
        try:
            p = os.path.expanduser(self.otmena_zhurnal)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, 'a', encoding='utf-8') as f:
                f.write(f'{time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.clock()))}\t{itog}\t{order_id}\t{prichina or "-"}\t{kto}\n')
        except OSError:
            pass


def disk_gb(s: dict) -> float:
    m = re.search(r'([\d.]+)\s*GB', str((s.get('specs') or {}).get('disk', '')))
    return float(m.group(1)) if m else 0.0


def cena_v_sutki(s: dict, moneta: str = 'USD-Blockchain'):
    """USD/сутки (on-demand) или None — сервер не берёт USD или цены нет."""
    if moneta not in (s.get('allowed_coins') or []):
        return None
    return ((s.get('price') or {}).get('on_demand') or {}).get(moneta)


def vhod_mbit(server: dict) -> dict:
    """Вход по замерам Clore: `test_history` — «тип|время|вниз|вверх» (обычно 5 последних), `net.down` — только свежий. Берём МЕНЬШЕЕ из медианы и свежего
    (у 85137 медиана 902 — из старых замеров, свежие 75 и 567)."""
    net = (server.get('specs') or {}).get('net') or {}
    zamery = []
    for z in net.get('test_history') or []:
        p = str(z).split('|')
        try:
            zamery.append((float(p[1]), float(p[2])))
        except (IndexError, ValueError):
            continue
    svezhiy = max(zamery)[1] if zamery else float(net.get('down') or 0)
    mediana = statistics.median(v for _t, v in zamery) if zamery else svezhiy
    return {'vhod': min(mediana, svezhiy), 'mediana': mediana, 'svezhiy': svezhiy}


def _spisok_serverov(papka: str, fayly: tuple) -> dict:
    """{номер сервера: остаток строки} из обоих файлов. Номер — первое число строки, разделитель любой (файл пишут и руками); «#» — комментарий."""
    out: dict = {}
    for imya in fayly:
        try:
            with open(os.path.join(os.path.expanduser(papka), imya), encoding='utf-8', errors='replace') as f:
                for stroka in f:
                    m = re.match(r'\s*(\d+)\b[ \t,;:]*(.*)', stroka.rstrip('\n'))
                    if m:
                        out.setdefault(int(m[1]), m[2])
        except OSError:
            pass
    return out


def chernyj_spisok(papka: str = PAPKA_SPISKOV) -> dict:
    """Эти серверы не берём."""
    return _spisok_serverov(papka, CHERNYE_FAYLY)


def belyj_spisok(papka: str = PAPKA_SPISKOV) -> dict:
    """Проверенные нашей работой: берём первыми и не отсеиваем по рейтингу и входу. `.txt` пишут руками, `.tsv` — драйвер; номеров в коде нет."""
    return _spisok_serverov(papka, BELYE_FAYLY)


def karantin_spisok(papka: str = PAPKA_SPISKOV) -> dict:
    """Машины с проблемой (не чёрный список): берём, только если чистых под отбор не попало (`bez_karantina`)."""
    return _spisok_serverov(papka, (KARANTIN_FAYL,))


def bez_karantina(otobrannye: list, papka: str = PAPKA_SPISKOV) -> list:
    """Из отобранных — только чистые; нет ни одной чистой — все (они из карантина). Зовётся ПОСЛЕ всех фильтров отбора (владелец TG 5717).
    Две переменные окружения, по умолчанию не заданы (тогда поведение прежнее): CLORE_NE_BRAT="id id …" — эти машины не берём вообще (заняты другой работой);
    CLORE_BEZ_KARANTINA=1 — карантин запасным не берём (нет чистых — нет машины)."""
    karantin = karantin_spisok(papka)
    chuzhie = {x for x in (os.environ.get('CLORE_NE_BRAT') or '').replace(',', ' ').split() if x}
    svobodnye = [s for s in otobrannye if str(s.get('id')) not in chuzhie]
    chistye = [s for s in svobodnye if s.get('id') not in karantin]
    if os.environ.get('CLORE_BEZ_KARANTINA') == '1':
        return chistye
    return chistye or list(svobodnye)


def _versiya(v) -> tuple:
    try:
        return tuple(int(x) for x in str(v).split('.')[:2])
    except ValueError:
        return ()


def podhodyat(servers: list, gpu: str = '1x NVIDIA GeForce RTX 5090', disk_min: float = 60, ram_min: float = 32, down_min: float = 300,
              ocenok: int = 5, mrl_min: int = 3, reyting_min: float = 4.5, cuda_min: float = 12.8, papka: str = PAPKA_SPISKOV, belye_lyubaya_karta: bool = False) -> list:
    """Свободные 1-карточные серверы нужной карты: диск, ОЗУ, вход (меньшее из медианы замеров и свежего), рейтинг ≥4,5 от ≥5 оценок (TG 6158; по «надёжности» Clore не отсеиваем),
    хватает аренды, не в чёрном списке (`chernyj_spisok`; карантин здесь не отсеивается — это делает `bez_karantina` после всех фильтров). Сервер из белого (`belyj_spisok`) проходит без отсева по рейтингу и входу — остальное как у всех. Дешёвые первыми. Боевые числа драйвер берёт из rules/clore.json и передаёт сюда."""
    out, chernye, belye = [], chernyj_spisok(papka), belyj_spisok(papka)
    for s in servers:
        if s.get('id') in chernye:
            continue
        sp = s.get('specs') or {}
        if s.get('rented'):
            continue
        if str(sp.get('gpu') or '').strip() != gpu and not (belye_lyubaya_karta and s.get('id') in belye):     # белый (поднимался и отвечал) — любая карта, когда карту не просили явно
            continue
        cuda = _versiya(s.get('cuda_version'))
        if cuda and cuda < _versiya(cuda_min):                    # карточка без версии не отсеивается: окончательно проверит nvidia-smi после входа
            continue
        c, proveren = cena_v_sutki(s), s.get('id') in belye
        if not c or disk_gb(s) < disk_min or (sp.get('ram') or 0) < ram_min or (s.get('mrl') or 0) < mrl_min:
            continue
        r = s.get('rating') or {}
        if not proveren and (vhod_mbit(s)['vhod'] < down_min or (r.get('cnt') or 0) < ocenok or float(r.get('avg') or 0) < reyting_min):
            continue
        out.append(s)
    return sorted(out, key=lambda s: (cena_v_sutki(s), -(s.get('reliability') or 0)))
