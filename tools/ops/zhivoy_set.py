"""Включение/откат «живого» снимка кода чтения /try (voronka/ZHIVOY) — с договором и сверкой «кандидат против живого» (T-20261204-20, совет 192).
Снимок и откат — ПАРАМЕТРАМИ; ничего не зашито в коде. Пишет указатель voronka/ZHIVOY (2 строки: путь снимка, sha256 его SHA256SUMS) + строку в ZHIVOY-ZHURNAL.md.

  zhivoy_set.py vkl   --snap ПАПКА --sha SHA256 --otkat-snap ПАПКА --otkat-sha SHA256 --osnovanie ТЕКСТ [--menyayu путь,путь] [--repo SHA] [--zapis --podpis ФАЙЛ]
  zhivoy_set.py otkat --snap ПАПКА --sha SHA256 --osnovanie ТЕКСТ [--zapis --istoriya ФАЙЛ]

  --snap       папка снимка: путь от voronka (`versii/…`, `versii-kandidat/…`) или абсолютный; в указатель пишется как задан.
  --sha        ОЖИДАЕМЫЙ sha256 файла SHA256SUMS снимка (обязателен; «из кода» нет). Не сошёлся — СТОП (код 1), указатель не пишется.
  --otkat-*    (только vkl) куда откатывать; откат-снимок сверяется ЦЕЛИКОМ до записи — иначе откат вёл бы в пустоту. Команда отката идёт в журнал.
  --menyayu    (только vkl) файлы, которыми кандидат отличается от живого, — путями от корня снимка, через запятую (ключ можно повторять).
  --prompt-sha (vkl) sha256 НОВОГО текста промпта чтения: кандидат, чей planwalk-src/repo/docs/PROMPT.md отличается от живого, без него (или с другим sha) — СТОП (код 1),
               название файла в сообщении: так обычная сборка/включение не вернёт старый промпт. Замена промпта — prompt_swap.py, он передаёт sha сам.
  --osnovanie  текст основания для журнала (слово владельца/директора); без него запись не делается (код 3).
  --podpis     (vkl) решение кнопки владельца от ворот (Z101 Г5): JSON {deystvie, sha_snimka, sha_vorkera, nonce, srok, chat_id} в каноническом виде и рядом ФАЙЛ.sig
               (`ssh-keygen -Y sign`, ключ ed25519 только у ворот на Hetzner, пространство имён remlab-zhivoy). Проверка — открытым ключом из /etc/remlab-zhivoy/allowed_signers
               (principal remlab-vorota), chat_id владельца — /etc/remlab-zhivoy/chat_id (оба — обычные файлы, на запись только владельцу). vkl --zapis без подписи
               или с неподходящей (не тот ключ/снимок/воркер (--repo — полный SHA)/чат, срок истёк или дальше 36 ч, nonce уже был — `<указатель>.nonce`) — код 4,
               ПОСЛЕ всех проверок выше и ДО записи; nonce тратится до записи указателя. Без --zapis подпись проверяется, если задана. Откат подписи не требует (❓ 40), но с --zapis —
               только на непосредственного предшественника текущего выпуска из защищённой истории приёмщика (--istoriya; по цепочке нельзя), иначе код 4.
               Это страховка от ошибки, не замок: замок — владелец папки указателя (`remlab-zhivoy`), пишет служба-приёмщик (план Z101 Г5).
               Переходный режим (С8, решение директора 23.12): пока папки замка (--zamok, /etc/remlab-zhivoy) нет и подпись кнопки ни разу
               не тратилась (`<указатель>.nonce`), vkl --zapis без --podpis и otkat --zapis без --istoriya пишут как раньше — с громкой
               строкой «ЗАМОК НЕ ВКЛЮЧЁН» в выводе и в журнале; папка появилась — только с подписью/историей, назад не вернуться.
               --osnovanie в журнал идёт одной строкой (переводы строк и управляющие символы → пробел).
БЕЗ --zapis — проверка: всё то же самое, печатает что запишет и строку журнала; ничего не пишет.

При vkl, до записи (при otkat НЕ зовутся — откат не должен упираться в проверку):
  1. договор «репо ↔ снимок» (snimok_dogovor.py этого репо) на кандидате; не «сходится» — СТОП (код 1);
  2. «кандидат против живого» (живой — тот, на кого сейчас указывает указатель): все файлы обеих папок на диске, путь своей папки приведён к одной метке.
     Каждый изменённый, новый и пропавший файл обязан быть назван в --menyayu, а названный — действительно отличаться; иначе ОТКАЗ (код 3).
     Названные идут в строку журнала. Не сравниваются служебные записи сборки в корне (SLUZHEBNYE) и __pycache__.
     Указатель не читается (не с чем сравнить) — СТОП (код 1).

Снимок сверяется ЦЕЛИКОМ (каждый файл ↔ SHA256SUMS) до записи; указатель пишется атомарно (временный файл рядом → os.replace; rm не нужен);
после записи указатель читается обратно тем же zhivoy.verify и должен вести ровно на заданную папку. Журнал дописывается строкой (режим «a»).
Относительный путь в указателе читается от папки, где лежит указатель: указатель вне voronka → нужен абсолютный --snap (иначе СТОП до записи).
Переопределения (для тестов и проб): --voronka, --pointer, --journal.
Запускать из основной копии репо: команда отката в журнале ведёт на тот файл, которым включали.
Коды: 0 готово/проверка прошла · 1 СТОП (не сошлось) · 3 отказ (запись без --osnovanie; отличия не названы или названо лишнее) · 4 нет подписи кнопки владельца или она не подходит; откат не на предшественника из истории."""
import argparse
import hashlib
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import snimok_dogovor as SD  # noqa: E402
import zhivoy as Z  # noqa: E402

# записи сборки о самой папке (шапки, таблицы sha) — цепочка прогона их не исполняет; только в корне снимка
SLUZHEBNYE = {'SHA256SUMS', 'SHA256SUMS-ORIGINALY', 'SNIMOK.md', 'MANIFEST.md', 'KAK-ZAPUSKAT.md', 'FLOORPLAN-SHA.txt'}
PROMPT_V_SNIMKE = 'planwalk-src/repo/docs/PROMPT.md'   # промпт чтения Opus в снимке (тот же путь — make_snapshot_sha.py, prompt_swap.py)
IMYA_SNIMKA = re.compile(r'^\d{8}-\d{4}')
# Z101 Г5: подпись кнопки владельца (ворота на Hetzner, ключ ed25519 только у них; здесь — открытый ключ)
ZAMOK = '/etc/remlab-zhivoy'            # allowed_signers (ключ ворот, namespaces=NS_PODPISI) и chat_id владельца; root, не писать другим
NS_PODPISI = 'remlab-zhivoy'
PODPISANT = 'remlab-vorota'
POLYA_PODPISI = ('deystvie', 'sha_snimka', 'sha_vorkera', 'nonce', 'srok', 'chat_id')
NE_VKLYUCHEN = ('ЗАМОК НЕ ВКЛЮЧЁН (нет %s): запись без подписи кнопки — переходный режим до установки приёмщика, '
                'только по письменному слову владельца в сообщении директора')
SROK_MAKS = 36 * 3600                   # подпись дольше полутора суток вперёд — не наша («ночью 02:00 МСК» укладывается)
GRUPPY = (('изменены', 'изменены'), ('новые', 'новые (в живом нет)'), ('пропали', 'пропали (в кандидате нет)'))


class Stop(Exception):
    pass


class Zamok(Exception):
    """нет подписи кнопки владельца или она не подходит → код 4, указатель не пишется"""


def _fajl_zamka(p, chto):
    try:
        s = os.lstat(p)
    except FileNotFoundError:
        raise Zamok('%s нет: %s' % (chto, p)) from None
    if stat.S_ISLNK(s.st_mode) or not stat.S_ISREG(s.st_mode):
        raise Zamok('%s — не обычный файл (ссылка?): %s' % (chto, p))
    if s.st_mode & 0o022:
        raise Zamok('%s доступен на запись не только владельцу: %s' % (chto, p))
    with open(p, 'rb') as f:
        return f.read()


def kanon_podpisi(d):
    """байты решения кнопки, которые подписывают ворота: JSON, ключи по алфавиту, без пробелов, \\n в конце"""
    return (json.dumps(d, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n').encode('utf-8')


def nonce_fajl(pointer):
    return pointer + '.nonce'


def zamok_vklyuchen(zamok, pointer):
    """С8 (решение директора 23.12): замок включён, если есть папка замка ИЛИ подпись кнопки уже тратилась (`<указатель>.nonce`) —
    после первого включения назад в переходный режим не вернуться, даже если папку убрать"""
    return os.path.lexists(zamok) or os.path.lexists(nonce_fajl(pointer))


def odna_stroka(s):
    """текст в строку журнала: переводы строк и управляющие символы → пробел (С7: не вписать в журнал поддельных строк)"""
    return ' '.join(re.sub('[\x00-\x1f\x7f\x85\u2028\u2029]', ' ', str(s)).split())


def sha_zakrytogo(snap):
    """SHA закрытого репо, из которого собран снимок (строка «- закрытый репо: …, SHA **…**» его MANIFEST.md — пишет make_snapshot_sha); нет — None.
    Один источник для prompt_swap и журнала ZHIVOY: SHA воркера (--repo) — основной репо, наложение промптов закрытого репо — эта строка (Z101)."""
    try:
        with open(os.path.join(snap, 'MANIFEST.md'), encoding='utf-8') as f:
            m = re.search(r'закрытый репо: .*?SHA \*\*([0-9a-f]{40})\*\*', f.read())
    except OSError:
        return None
    return m.group(1) if m else None


def proverit_podpis(podpis, zamok, pointer, sha, repo, now=None, run=subprocess.run):
    """Решение кнопки `podpis` (JSON в каноническом виде) + подпись `podpis.sig` (ssh-keygen -Y sign ключом ворот):
    подпись ключом из `zamok/allowed_signers`, ровно поля POLYA_PODPISI, действие vkl, sha снимка = --sha, SHA воркера = --repo, chat_id = `zamok/chat_id`,
    срок не истёк и не дальше SROK_MAKS, nonce ещё не использован (`<указатель>.nonce`). → решение; иначе Zamok с причиной."""
    if not podpis:
        raise Zamok('нет подписи кнопки владельца (--podpis): включение на прод /try — только кнопкой «Да, выложить»')
    allowed = os.path.join(zamok, 'allowed_signers')
    _fajl_zamka(allowed, 'открытый ключ ворот')
    try:
        vladelec = int(_fajl_zamka(os.path.join(zamok, 'chat_id'), 'chat_id владельца').decode().strip())
    except ValueError:
        raise Zamok('chat_id владельца в %s — не число' % zamok) from None
    try:
        with open(podpis, 'rb') as f:
            dannye = f.read()
        sig_put = podpis + '.sig'
        if os.path.islink(sig_put):
            raise Zamok('подпись — ссылка: %s' % sig_put)
        r = run(['ssh-keygen', '-Y', 'verify', '-f', allowed, '-I', PODPISANT, '-n', NS_PODPISI, '-s', sig_put],
                input=dannye, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        raise Zamok('подпись не читается или не проверяется: %s' % e) from None
    if r.returncode:
        raise Zamok('подпись не ключа ворот или решение изменено: %s'
                    % ((r.stderr or b'') + (r.stdout or b'')).decode(errors='replace').strip()[-160:])
    try:
        d = json.loads(dannye.decode('utf-8'))
    except ValueError:
        raise Zamok('решение кнопки — не JSON') from None
    if not isinstance(d, dict) or sorted(d) != sorted(POLYA_PODPISI):
        raise Zamok('поля решения не те: %s (нужны %s)' % (sorted(d) if isinstance(d, dict) else type(d).__name__, ', '.join(POLYA_PODPISI)))
    if d['deystvie'] != 'vkl':
        raise Zamok('подписано действие %r, а не включение' % d['deystvie'])
    if d['sha_snimka'] != sha:
        raise Zamok('подписан снимок sha256 %s…, а включают %s…' % (str(d['sha_snimka'])[:12], sha[:12]))
    if not re.fullmatch(r'[0-9a-f]{40}', str(d['sha_vorkera'])) or d['sha_vorkera'] != repo:
        raise Zamok('подписан воркер %s, а включают с --repo %s' % (str(d['sha_vorkera'])[:12], (repo or '—')[:12]))
    if type(d['chat_id']) is not int or d['chat_id'] != vladelec:
        raise Zamok('подписано не из чата владельца (chat_id %s)' % d['chat_id'])
    now = time.time() if now is None else now
    if type(d['srok']) is not int or d['srok'] < now:
        raise Zamok('срок подписи истёк (%s)' % d['srok'])
    if d['srok'] - now > SROK_MAKS:
        raise Zamok('срок подписи дальше %d ч — не принимаю' % (SROK_MAKS // 3600))
    if not re.fullmatch(r'[0-9a-f]{32,64}', str(d['nonce'])):
        raise Zamok('nonce не 32–64 hex')
    try:
        with open(nonce_fajl(pointer), encoding='utf-8') as f:
            byli = {ln.strip() for ln in f}
    except FileNotFoundError:
        byli = set()
    if d['nonce'] in byli:
        raise Zamok('nonce %s… уже использован — повтор нажатия не принимаю' % d['nonce'][:12])
    return d


def istoriya_chitat(put):
    """защищённая история выпусков /try (пишет только приёмщик `zhivoy_prinyat.py`, пользователь remlab-zhivoy): JSON-строки
    {n, deystvie vkl|otkat, faza nachato|gotovo|otkaz|sorvano, nonce, snap, sha, prev_snap, prev_sha, sha_vorkera, at}. Файл — обычный, на запись только владельцу."""
    if not put:
        raise Zamok('нет защищённой истории выпусков (--istoriya): откат /try — только на предшественника из неё')
    out = []
    for i, ln in enumerate(_fajl_zamka(put, 'история выпусков').decode('utf-8').splitlines(), 1):
        if not ln.strip():
            continue
        try:
            z = json.loads(ln)
        except ValueError:
            raise Zamok('история выпусков, строка %d — не JSON' % i) from None
        if not isinstance(z, dict) or z.get('deystvie') not in ('vkl', 'otkat') or z.get('faza') not in ('nachato', 'gotovo', 'otkaz', 'sorvano'):
            raise Zamok('история выпусков, строка %d — не запись выпуска' % i)
        out.append(z)
    return out


def predshestvennik(istoriya, pointer):
    """→ (папка, sha256) непосредственного предшественника текущего выпуска — единственное, куда разрешён откат без кнопки (❓ 40).
    Отказ (Zamok): истории нет/пусто; последнее действие не закончено (сперва восстановление); последний выпуск — уже откат (по цепочке нельзя);
    указатель не на последнем выпуске истории; у выпуска нет предшественника."""
    vse = istoriya_chitat(istoriya)
    if vse and vse[-1]['faza'] == 'nachato':
        raise Zamok('последнее действие истории не закончено (%s, nonce %s) — сперва восстановление приёмщиком' % (vse[-1]['deystvie'], vse[-1].get('nonce')))
    gotovo = [z for z in vse if z['faza'] == 'gotovo']
    if not gotovo:
        raise Zamok('в истории нет ни одного выпуска — откатывать не на что')
    last = gotovo[-1]
    if last['deystvie'] == 'otkat':
        raise Zamok('последний выпуск — уже откат; повторный откат по цепочке запрещён (другой снимок — только кнопкой)')
    try:
        cur, cur_sha = Z.read_pointer(pointer)
    except Z.ZhivoyError as e:
        raise Zamok('указатель не читается: %s' % e) from None
    if cur != os.path.realpath(str(last.get('snap'))) or cur_sha != last.get('sha'):
        raise Zamok('указатель (%s) не на последнем выпуске истории (%s) — откат не по истории' % (os.path.basename(cur), os.path.basename(str(last.get('snap')))))
    if not last.get('prev_snap') or not re.fullmatch(r'[0-9a-f]{64}', str(last.get('prev_sha'))):
        raise Zamok('у последнего выпуска нет предшественника в истории')
    return os.path.realpath(last['prev_snap']), last['prev_sha']


def potratit_nonce(pointer, nonce):
    """до записи указателя: сбой после этого — решение потрачено, нужна новая кнопка (повтора не будет)"""
    with open(nonce_fajl(pointer), 'a', encoding='utf-8') as f:
        f.write(nonce + '\n')
        f.flush()
        os.fsync(f.fileno())


def md5_of(p):
    return hashlib.md5(open(p, 'rb').read()).hexdigest() if os.path.isfile(p) else 'нет файла'


def london_now():
    try:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo('Europe/London')).strftime('%Y-%m-%d %H:%M')
    except Exception:  # noqa: BLE001 — без tzdata: UTC (зимой = Лондон)
        return time.strftime('%Y-%m-%d %H:%M', time.gmtime()) + ' UTC'


def resolve(voronka, snap_arg):
    """путь снимка от voronka (или абсолютный) → realpath"""
    s = snap_arg.rstrip('/')
    return os.path.realpath(s if os.path.isabs(s) else os.path.join(voronka, s))


def proverit(voronka, snap_arg, want_sha):
    """снимок целиком: папка есть, sha256(SHA256SUMS) == want, каждый файл ↔ SHA256SUMS. → (абсолютный путь, число файлов). Через временный указатель с абсолютным путём."""
    snap = resolve(voronka, snap_arg)
    if not re.fullmatch(r'[0-9a-f]{64}', want_sha or ''):
        raise Stop('ожидаемый sha256 %r — не 64 hex' % (want_sha or '')[:70])
    sums = snap + '/SHA256SUMS'
    if not os.path.isfile(sums):
        raise Stop('нет %s' % sums)
    got = Z.sha_file(sums)
    if got != want_sha:
        raise Stop('sha256(SHA256SUMS) %s = %s ≠ ожидаемому %s — не пишу' % (os.path.basename(snap), got, want_sha))
    with tempfile.TemporaryDirectory(prefix='zhivoy-proverka-') as td:
        tmp_ptr = os.path.join(td, 'ZHIVOY')
        with open(tmp_ptr, 'w', encoding='utf-8') as f:
            f.write('%s\n%s\n' % (snap, want_sha))
        try:
            Z.verify(tmp_ptr, files=True)
        except Z.ZhivoyError as e:
            raise Stop('снимок %s не сходится: %s' % (snap, e))
    with open(sums, encoding='utf-8') as f:
        n = sum(1 for ln in f if re.match(r'^[0-9a-f]{64}\s{2}\S', ln))
    return snap, n


def _metki(snap):
    """что в файлах снимка означает «моя папка»: полный путь (как задан и realpath) и имя вида ГГГГММДД-ЧЧММ…; только целиком, не как начало чужого имени"""
    real = os.path.realpath(snap)
    out = sorted({os.path.abspath(snap), real}, key=len, reverse=True)
    if IMYA_SNIMKA.match(os.path.basename(real)):
        out.append(os.path.basename(real))
    return [re.compile(re.escape(os.fsencode(s)) + rb'(?![A-Za-z0-9_-])') for s in out]


def soderzhimoe(snap):
    """{путь от корня снимка: sha256 содержимого, где путь своей папки заменён меткой} — по файлам НА ДИСКЕ (не по SHA256SUMS)"""
    root = os.path.realpath(snap)
    metki = _metki(snap)
    out = {}

    def beda(e):
        raise Stop('не читается папка снимка: %s' % e)

    for cur, dirs, names in os.walk(root, onerror=beda):
        dirs[:] = [d for d in dirs if d != '__pycache__']
        for n in names + [d for d in dirs if os.path.islink(os.path.join(cur, d))]:
            p = os.path.join(cur, n)
            rel = os.path.relpath(p, root)
            if rel in SLUZHEBNYE:
                continue
            try:
                if os.path.islink(p):
                    data = b'link:' + os.fsencode(os.readlink(p))
                else:
                    with open(p, 'rb') as f:
                        data = f.read()
            except OSError as e:
                raise Stop('не читается файл снимка: %s' % e)
            for m in metki:
                data = m.sub(b'@SNAP', data)
            out[rel] = hashlib.sha256(data).hexdigest()
    return out


def sravnit(zhivoj, kandidat):
    """→ {'изменены': [...], 'новые': [...], 'пропали': [...]}"""
    a, b = soderzhimoe(zhivoj), soderzhimoe(kandidat)
    return {'изменены': sorted(r for r in set(a) & set(b) if a[r] != b[r]),
            'новые': sorted(set(b) - set(a)),
            'пропали': sorted(set(a) - set(b))}


def razobrat_menyayu(znacheniya):
    return {os.path.normpath(x.strip()) for v in znacheniya or [] for x in v.split(',') if x.strip()}


def storozh_vkl(pointer, snap, menyayu, prompt_sha=None):
    """договор + «кандидат против живого»; печатает отчёт. → (код 0|1|3, хвост строки журнала)"""
    try:
        zhivoj, _sha = Z.read_pointer(pointer)
    except Z.ZhivoyError as e:
        raise Stop('не с чем сравнить кандидата — указатель живого снимка не читается: %s' % e)
    if not os.path.isdir(zhivoj):
        raise Stop('не с чем сравнить кандидата — живого снимка нет: %s' % zhivoj)
    try:
        Z.verify(pointer, files=True)
    except Z.ZhivoyError as e:
        print('ВНИМАНИЕ · живой снимок не сходится со своей записью (сравниваю с тем, что на диске): %s' % e)
    dog = SD.proverit(snap=snap)
    print('договор (snimok_dogovor): %s' % {0: 'сходится', 1: 'РАСХОЖДЕНИЕ', 2: 'не проверено'}[dog['rc']])
    for x in dog['oshibki']:
        print('  ✗ %s' % x)
    for x in dog['ne_prochitano']:
        print('  ? %s' % x)
    raz = sravnit(zhivoj, snap)
    vse = {r for k, _ in GRUPPY for r in raz[k]}
    print('кандидат против живого %s: отличий %d' % (os.path.basename(zhivoj), len(vse)))
    for k, zagolovok in GRUPPY:
        if raz[k]:
            print('  %s — %d:' % (zagolovok, len(raz[k])))
            for r in raz[k]:
                print('    %s%s' % (r, '' if r in menyayu else '   ← не назван'))
    ne_nazvany, lishnie = sorted(vse - menyayu), sorted(menyayu - vse)
    if dog['rc'] != 0:
        print('СТОП · договор «репо ↔ снимок» не сходится — не включаю')
        return 1, ''
    if any(PROMPT_V_SNIMKE in raz[k] for k, _ in GRUPPY):   # промпт чтения: смена только заявленная, с sha256 нового текста (T-20261211-snimok-238)
        try:
            novyj = hashlib.sha256(open(os.path.join(snap, PROMPT_V_SNIMKE), 'rb').read()).hexdigest()
        except OSError:
            novyj = None
        if novyj is None or novyj != (prompt_sha or '').lower():
            print('СТОП · %s отличается от живого (sha256 %s), а замена промпта не заявлена: --prompt-sha %s — похоже на откат промпта; не включаю'
                  % (PROMPT_V_SNIMKE, (novyj or 'файла нет')[:12], 'не задан' if not prompt_sha else 'другой (%s)' % prompt_sha[:12]))
            return 1, ''
    if ne_nazvany:
        print('ОТКАЗ · не названо в --menyayu файлов: %d. Каждый проверить и назвать: --menyayu %s' % (len(ne_nazvany), shlex.quote(','.join(ne_nazvany))))
    if lishnie:
        print('ОТКАЗ · названы в --menyayu, но не отличаются от живого: %s' % ', '.join(lishnie))
    if ne_nazvany or lishnie:
        return 3, ''
    spisok = '; '.join('%s: %s' % (k, ', '.join(raz[k])) for k, _ in GRUPPY if raz[k]) or 'без отличий'
    return 0, ' · договор снимка: сходится · против живого %s — %s' % (os.path.basename(zhivoj), spisok)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('mode', choices=['vkl', 'otkat'])
    ap.add_argument('--snap', required=True)
    ap.add_argument('--sha', required=True)
    ap.add_argument('--otkat-snap')
    ap.add_argument('--otkat-sha')
    ap.add_argument('--menyayu', action='append', metavar='ПУТЬ,ПУТЬ', help='(vkl) все отличия кандидата от живого, путями от корня снимка')
    ap.add_argument('--prompt-sha', metavar='SHA256', help='(vkl) sha256 нового текста промпта чтения; нужен, если кандидат меняет %s (его даёт prompt_swap.py); иначе СТОП' % PROMPT_V_SNIMKE)
    ap.add_argument('--osnovanie', default='')
    ap.add_argument('--repo', default='—', help='SHA репо снимка (для журнала)')
    ap.add_argument('--zapis', action='store_true')
    ap.add_argument('--podpis', metavar='ФАЙЛ', help='(vkl) решение кнопки владельца (JSON) от ворот; подпись — ФАЙЛ.sig. Без неё vkl --zapis — код 4')
    ap.add_argument('--zamok', default=ZAMOK, help=argparse.SUPPRESS)   # папка allowed_signers + chat_id (для тестов)
    ap.add_argument('--istoriya', metavar='ФАЙЛ', help='защищённая история выпусков приёмщика; otkat --zapis — только на предшественника из неё, иначе код 4')
    ap.add_argument('--voronka', default=Z.VORONKA)
    ap.add_argument('--pointer')
    ap.add_argument('--journal')
    a = ap.parse_args(argv)
    vor = os.path.abspath(a.voronka)
    pointer = os.path.abspath(a.pointer or (os.environ.get('ZHIVOY_FILE') or vor + '/ZHIVOY'))
    journal = os.path.abspath(a.journal or vor + '/ZHIVOY-ZHURNAL.md')
    me = os.path.abspath(__file__)
    hvost = ''
    try:
        if a.mode == 'vkl' and not (a.otkat_snap and a.otkat_sha):
            raise Stop('vkl: нужны --otkat-snap и --otkat-sha (куда откатывать) — без отката не включаю')
        snap, n = proverit(vor, a.snap, a.sha)
        warn = ''
        otk = None
        if a.mode == 'vkl':
            otk, _n = proverit(vor, a.otkat_snap, a.otkat_sha)
            if os.path.isfile(pointer):
                try:
                    cur, _s = Z.read_pointer(pointer)
                    if cur != otk:
                        warn = 'ВНИМАНИЕ · сейчас указатель на %s, а откат ведёт на %s — это не «возврат к тому, что было»' % (cur, otk)
                except Z.ZhivoyError as e:
                    warn = 'ВНИМАНИЕ · текущий указатель не читается: %s' % e
        rel = a.snap.rstrip('/')
        via_pointer = os.path.realpath(rel if os.path.isabs(rel) else os.path.join(os.path.dirname(pointer), rel))
        if via_pointer != snap:
            raise Stop('указатель %s читал бы %s, а не %s — относительный путь считается от папки указателя; дайте абсолютный --snap' % (pointer, via_pointer, snap))
        if a.mode == 'vkl':
            kod, hvost = storozh_vkl(pointer, snap, razobrat_menyayu(a.menyayu), a.prompt_sha)
            if kod:
                if warn:
                    print(warn)
                return kod
    except Stop as e:
        print('СТОП · %s' % e)
        return 1
    before = md5_of(pointer)
    old_txt = open(pointer, encoding='utf-8').read().strip().replace('\n', ' | ') if os.path.isfile(pointer) else 'нет файла'
    now = london_now()
    osn = odna_stroka(a.osnovanie)                     # С7: основание — одной строкой журнала
    reshenie, zamok_net, perehod = None, None, ''
    zamok_est = zamok_vklyuchen(a.zamok, pointer)
    if a.zapis and not zamok_est and ((a.mode == 'vkl' and not a.podpis) or (a.mode == 'otkat' and not a.istoriya)):
        perehod = NE_VKLYUCHEN % a.zamok               # С8: до установки приёмщика — как раньше, но громко; папка замка появилась — назад нельзя
        print('ВНИМАНИЕ · %s' % perehod)
    elif a.mode == 'vkl' and (a.zapis or a.podpis):   # Г5: после проверок порядка, до записи; откат — без кнопки (❓ 40)
        try:
            reshenie = proverit_podpis(a.podpis, a.zamok, pointer, a.sha, a.repo)
            hvost += ' · кнопка владельца: nonce %s, chat_id %s, срок %s' % (reshenie['nonce'], reshenie['chat_id'],
                                                                           time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(reshenie['srok'])))
        except Zamok as e:
            zamok_net = str(e)
    if a.mode == 'otkat' and a.zapis and not perehod:  # Г2: откат без кнопки — только на предшественника из защищённой истории
        try:
            cel = predshestvennik(a.istoriya, pointer)
            if cel != (snap, a.sha):
                raise Zamok('откат разрешён только на предшественника текущего выпуска (%s, sha256 %s…), а задан %s'
                            % (os.path.basename(cel[0]), cel[1][:12], os.path.basename(snap)))
        except Zamok as e:
            zamok_net = str(e)
    if a.mode == 'vkl':
        cmd = '%s -I %s otkat --snap %s --sha %s --osnovanie %s%s --zapis' % (
            shlex.quote(sys.executable), shlex.quote(me), shlex.quote(a.otkat_snap), a.otkat_sha, shlex.quote('откат'),
            ' --istoriya %s' % shlex.quote(a.istoriya) if a.istoriya else '')
        zakr = sha_zakrytogo(snap)                     # наложение промптов закрытого репо — в журнал рядом с SHA воркера (Z101)
        line = ('- %s (Лондон) · ВКЛЮЧЕНИЕ · снимок %s (файлов %d) · SHA репо %s%s · sha256(SHA256SUMS) %s · основание: %s · указатель до: md5 %s (%s) · '
                'откат одной командой: `%s` → указатель %s, sha256(SHA256SUMS) %s (сверен целиком до записи)%s'
                % (now, rel, n, a.repo, ' · закрытый репо %s' % zakr if zakr else '', a.sha, osn or '—', before, old_txt, cmd, a.otkat_snap.rstrip('/'),
                   a.otkat_sha, hvost))
    else:
        line = ('- %s (Лондон) · ОТКАТ · снимок %s (файлов %d) · sha256(SHA256SUMS) %s · основание: %s · указатель до: md5 %s (%s)'
                % (now, rel, n, a.sha, osn or '—', before, old_txt))
    if perehod:
        line += ' · ' + perehod
    go = a.zapis and bool(osn) and zamok_net is None
    print('%s: указатель %s\n  было: md5 %s · %s\n  станет: %s | %s\n  снимок сверен целиком: %d файлов%s\n  журнал %s:\n%s'
          % ('ЗАПИСЫВАЮ' if go else 'СУХО (ничего не пишу)', pointer, before, old_txt, rel, a.sha, n,
             (' · откат-снимок сверен целиком' if otk else ''), journal, line))
    if warn:
        print(warn)
    if a.zapis and not osn:
        print('ОТКАЗ · запись без --osnovanie (слово владельца/директора для журнала) не делаю')
        return 3
    if zamok_net:
        print('ОТКАЗ (код 4) · %s — указатель не пишу' % zamok_net)
        return 4
    if not go:
        return 0
    if reshenie:
        potratit_nonce(pointer, reshenie['nonce'])
    with open(pointer + '.new', 'w', encoding='utf-8') as f:
        f.write('%s\n%s\n' % (rel, a.sha))
    os.replace(pointer + '.new', pointer)
    with open(journal, 'a', encoding='utf-8') as j:
        j.write(line + '\n')
    try:
        snap2, sha2 = Z.verify(pointer, files=False)
    except Z.ZhivoyError as e:
        print('СТОП · после записи указатель не читается: %s' % e)
        return 1
    if snap2 != snap or sha2 != a.sha:
        print('СТОП · после записи указатель ведёт на %s (%s), ожидали %s (%s)' % (snap2, sha2, snap, a.sha))
        return 1
    print('ГОТОВО · указатель %s → %s (sha256 %s) · проверка чтением: сошлось' % (pointer, snap2, sha2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
