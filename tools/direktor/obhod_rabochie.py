"""Z180-n17 (владелец TG 792 «пинать каждого, особенно algor»): обход ВСЕХ окон рабочих и ведущих remlab на четырёх машинах одной таблицей.

Раньше obhod-rabochie-remlab (скрипт algor 10.12) на router видел только common: «router 0 · algor 0», хотя на algor 19 окон work:remlab-* — 14 стояли.
Теперь: каждая машина (router, algor, common, pakardev) опрашивается одной командой по цепочке ssh из napr.zapusk (как доставка ведущим); не ответила — ❗ строка,
а не молчаливый ноль. Окно remlab — по правилу ad2/okna_imena.okno_rabochego (+ окна remlab-a5w1: допуск имени). Состояние окна — по последним строкам панели:
«esc to interrupt»/таймер «… (3m 4s» — занят; «done ЧЧ:ММ AM|PM» — простаивает с этого времени (по часам той же машины).
Простой ≥ 5 мин → строка ведущему направления этого рабочего в его окно (направление: брифовая строка «[рабочий … ] Zn» из панели → 9-е поле zadachi.tsv → sessii.tsv),
повтор по одному окну — не чаще раза в 20 мин; директору — сводка «окно → ведущий → простой мин» (вывод скрипта, его читает хук obhod-napominanie).
Окно ведущего простаивает — строка ему самому. Рабочий без найденной Z — строка только в сводке («ведущий не определён»).

Z180-n27: ведущий окна — из живых источников, не таблицей. По силе: (1) шапки в панели окна — «[рабочий aN №K от aM] Z…» (№K — направление, aM — окно ведущего) и «[ведущий №K …]» в сообщении ведущего;
(2) Z → направление (реестр, таблица деления); (3) ХОД на pakardev (последние ~1500 строк): «ЧЧ:ММ c2 → d1, a14 · …» — окно ведущего (из sessii.tsv) стоит перед стрелкой, рабочие — после, позднее упоминание побеждает."""
import copy
import datetime
import hashlib
import json
import os
import re
import shlex
import sys

PROEKT = os.environ.get('OBHOD_PROEKT') or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))      # корень репозитория (рядом с tools/)
MASHINY = ('router', 'algor', 'common', 'pakardev')
PORIG_MIN = 5          # директор 19:12 (владелец TG 865): порог простоя 5 мин
POVTOR_MIN = 20
STATE = '~/.local/state/remlab/obhod-rabochie-pinki.json'
PROPUSK = '~/.local/state/remlab/pinok-propusk.txt'      # как у временного pinok-pustym-v2 (директор 29.12 23:47): строка «algor до 03:00» → машину не пинать (лимит недели ≥97 %, ночное правило TG 852/853)
ZADACHI = ('~/.local/share/remlab/zadachi.tsv', '/home/pakar/.local/share/remlab/zadachi.tsv')

SNIPPET = r'''echo "@@@NOW $(date +%H:%M)"
tmux list-windows -a -F '#{session_name}|#{window_name}|#{window_id}|#{pane_current_path}' 2>/dev/null | while IFS='|' read -r s n i p; do
  echo "@@@W|$s|$n|$i|$p"
  echo "@@@C $(tmux display-message -p -t "$i" '#{pane_current_command}' 2>/dev/null)"
  tmux capture-pane -p -t "$i" 2>/dev/null | grep -v '^[[:space:]]*$' | tail -16
  buf=$(tmux capture-pane -p -S -2000 -t "$i" 2>/dev/null)
  echo "@@@Z"
  printf '%s\n' "$buf" | grep -o '\[рабочий [^]]*\] Z[0-9]*' | tail -1
  echo "@@@M"
  printf '%s\n' "$buf" | grep -oiE '\bz[0-9]{2,3}\b' | tr z Z | tail -60 | sort | uniq -c | sort -rn | head -1
  echo "@@@V"
  printf '%s\n' "$buf" | grep -o '\[ведущий №[0-9][^]]*\]' | tail -1
  echo "@@@P"
  tmux capture-pane -p -e -t "$i" 2>/dev/null | grep -a '❯' | tail -1
done
'''
try:
    import shell_zhiv as SZ      # Z180-n35 (r14): живой или мёртвый шелл окна — по дереву процессов, без модели
except ImportError:      # noqa: E722 — модуля нет рядом: обход работает как раньше, «фон» не проверяем
    SZ = None
else:
    SNIPPET = SNIPPET[:-len('done\n')] + (
        '  if tmux capture-pane -p -t "$i" 2>/dev/null | grep -v \'^[[:space:]]*$\' | tail -4 | grep -qE \'[0-9]+ shells?\'; then\n'
        + SZ.SNIPPET_SHELL + '  fi\ndone\n')

MESTO = re.compile(r'Disk quota exceeded|No space left on device|ENOSPC|EDQUOT')      # Z180-n32: окно видит «нет места» — причина простоя, а не лень рабочего
DU_PORIG_MB = 800
LEST_OKNU, LEST_VEDUSHCHEMU, LEST_DIREKTORU, VOPROS_MIN = 6, 12, 20, 10      # Z180-n33: лестница простоя, мин (владелец TG 890/903, Astra napr1 29.12)
PINOK_TEKST = ('[ИИ-директор, автопинок] Окно без шага {m} мин. Правило владельца (TG 873/874): ответа ведущего НЕ ждать — есть очередь: выполни '
               '`ochered-rabochih vzyat --kto <твоё окно> --napr <N>` (после сдачи — `sdat Z --kto <окно> --dalshe --napr <N> "что сделано"`: сдаёт и сразу берёт следующую); '
               'очередь пуста — первый незакрытый пункт своего направления в .memory_bank/plan-zadach.md, который никто не ведёт (ХОД за час); спорное — Астре medium. '
               'Пинок кончается РЕЗУЛЬТАТОМ ОЧЕРЕДИ — одна строка в ХОД: «ВЗЯЛ Z… · срок» / «очередь пуста напр N» / «отказ: <причина>»; '
               '«принято, жду» результатом не считается — пинок повторится. Фоновый прогон — % и время окончания в ХОД, и бери следующий пункт.')
PINOK_VED_TEKST = ('[ИИ-директор, автопинок] Окно без шага {m} мин. Ты — ведущий: из очереди ты не берёшь (vzyat без имени Z тебе не выдаётся) — распиши ≥3 шага в план '
                   'направления (dobavit в очередь рабочим) и/или прими вердикты по сданным задачам (prinyat / vernut); vzyat не звать. Свой пункт по имени закрепляет директор. '
                   'Результат — одна строка в ХОД: «расписала N шагов: Z…» / «принято / возвращено: Z…» / «жду: причина».')
VOPROS_TEKST = ('[ИИ-директор, автопинок] Твой вопрос ждёт ответа {m} мин — ведущему сообщено. Ответа не ждать: возьми другое дело (следующий пункт очереди или первый '
                'незакрытый пункт своего направления в .memory_bank/plan-zadach.md, ХОД за час); `ochered-rabochih vzyat --kto <окно> --napr <N>` и в ХОД одна строка результата очереди: '
                '«ВЗЯЛ Z… · срок» / «очередь пуста» / «отказ: <причина>» («принято, жду» результатом не считается).')
OTVET = re.compile(r'❓|жд[уёе]т? (?:ответа|слова|решения|ответ)|ждём ответа|вопрос (?:ведущему|владельцу|директору)', re.I)
SZHATIE = re.compile(r'Compacting')
SUDO = re.compile(r'\[sudo\] (?:password|пароль)|sudo: a password is required|sudo: необходимо ввести пароль')
# Z180-ochered-s47: окно упёрлось в лимит 5 ч — по ПАНЕЛИ самого окна (а не по машине: у algor данных 5 ч в limity-mashin нет). Образцы с живых окон algor 31.12 11:2x:
#   «  ⚠ Usage limit reached · limit resets 11:40am» / «    Continuing automatically at 11:40am · esc to cancel · /usage-credits to continue now» / «  Opus 5.5 · 5ч 100% · 7д 81% · контекст 26%»
LIMIT5_STATUS = re.compile(r'(?:5ч|5h)\s*(\d{1,3})\s*%')
LIMIT5_SOOBSH = re.compile(r'^\s*(?:⚠\s*)?Usage limit reached\b', re.I)      # якорь начала строки: слова работника «limit reached» в середине строки и «Context limit reached» лимитом 5 ч не считаются
LIMIT5_PRODOLZH = re.compile(r'^\s*Continuing automatically at\s+(\d{1,2}):(\d{2})\s*([ap]m)?', re.I)
LIMIT5_SBROS = re.compile(r'limit resets\s+(\d{1,2}):(\d{2})\s*([ap]m)?', re.I)


def _chm(m):
    h = int(m.group(1))
    if m.group(3):
        h = h % 12 + (12 if m.group(3).lower() == 'pm' else 0)
    return f'{h:02d}:{m.group(2)}'


def limit5_okna(stroki):
    """Окно упёрлось в лимит 5 ч? stroki — непустые строки панели. → None (нет) | 'ЧЧ:ММ' (до какого часа) | '' (лимит есть, час не виден).
    Признак — строка состояния «5ч N %» с N ≥ 100 либо сообщение «Usage limit reached» / «Continuing automatically at …» в начале строки среди последних 12; если строка состояния показывает
    N < 100 — окно уже снова с запасом, оставшееся на экране сообщение лимитом не считается."""
    ch = [x for x in stroki if x.strip()][-12:]
    pct = None
    for x in ch[-4:]:
        m = LIMIT5_STATUS.search(x)
        if m:
            pct = int(m.group(1))
    soobsh = any(LIMIT5_SOOBSH.match(x) or LIMIT5_PRODOLZH.match(x) for x in ch)
    if pct is not None and pct < 100:
        return None
    if not (soobsh or (pct is not None and pct >= 100)):
        return None
    for x in reversed(ch):
        m = LIMIT5_PRODOLZH.match(x) or LIMIT5_SBROS.search(x)
        if m:
            return _chm(m)
    return ''
SROK = re.compile(r'(?:\bдо|срок|окончани\w*|закончит\w*|\bETA|\beta)\s*[≈~:]?\s*(\d{1,2}):(\d{2})')
ITOG_KOD = {8: 'окно директора или советника — решает человек', 3: 'диалог Claude — не трогаю', 4: 'окна нет', 5: 'не готово к вводу (занято или сжимает контекст)', 6: 'в строке ввода набран текст — не трогаю', 7: 'ввод уже пуст'}
PINOK_MIN = 15          # пинок окну — не чаще раза в 15 мин (и между простоями)
POVTOR_BEZ_REZULTATA_MIN, POVTOR_BEZ_REZULTATA_MAKS = 5, 3      # Z180-ochered-s15: пинок без результата очереди (нет vzyata/sdana/zhdet/shag окна после него) повторяется через 5 мин, всего до 3 раз за простой
KOPII_PORIG = 10        # копий git в ~/remlab-wt за час (диск pakardev, директор 29.12 21:05)
KOPII_CMD = 'find ~/remlab-wt -maxdepth 2 -name .git -type f -mmin -60 2>/dev/null | wc -l'
HOD_FAJL = '~/remlab-logs/T-20261225-proverka/hod.txt'
HOD_ZAPIS = '/home/pakar/igor/remlab/tools/direktor/hod_vremya.py'      # Z180-n34: метку [ЧЧ:ММ] по Лондону ставит инструмент записи (текст — со stdin), не наш date
DIR_RAZ_MIN = 60        # одну и ту же ❗ директору в ХОД — не чаще раза в час
OSN_KOPIYA_RAZ_MIN = 30      # Z180-ochered-s13: грязная основная копия — повтор строки директору не чаще раза в 30 мин (osnovnaya_kopiya_chistota.py)
DU_RAZ_MIN = 15
DU_STROKA = 'echo "@@@DU $(du -sm /tmp/claude-$(id -u) 2>/dev/null | cut -f1 | head -1) /tmp/claude-$(id -u)"'
DONE = re.compile(r'done (\d{1,2}):(\d{2}) ([AP]M)')
TIMER = re.compile(r'… \((?:\d+m )?\d+s')
VSTAVKA = re.compile(r'❯ \[Pasted text #\d+')
DIALOG = ('Enter to confirm', 'Esc to cancel', 'Do you want to', 'trust this folder')
OBOLOCHKA = re.compile(r'@\S+:\S*\$\s*$')
OBOLOCHKI = ('bash', 'sh', 'zsh', 'fish', 'dash', 'ksh')      # Z3560: pane_current_command пустой оболочки — claude в окне не запущен
TUI_CLAUDE = ('❯', '⏵', 'esc to interrupt', 'shift+tab', 'for shortcuts', 'ctrl+t', 'bypass permissions', 'auto mode')      # признаки живого экрана claude в последних строках


def bez_sessii_claude(tail, cmd=''):
    """Z3560 (пул 31.12 00:20 выключился на p28: сессия закрыта /exit, окно — пустой bash, выдача шла в него снова и снова): окно БЕЗ живой сессии claude?
    (а) последняя непустая строка экрана — приглашение оболочки «user@host:путь$» (claude в последней строке такого не рисует; старые «done»/спиннер в прокрутке не в счёт);
    (б) передний план окна — оболочка (bash/zsh/…, tmux pane_current_command) и в последних строках нет экрана claude (❯, «esc to interrupt», подвал с режимом). Нет данных о команде — только (а)."""
    stroki = [x for x in tail if x.strip()]
    if not stroki:
        return False
    if OBOLOCHKA.search(stroki[-1]):
        return True
    return str(cmd or '').strip() in OBOLOCHKI and not any(m in x for x in stroki[-6:] for m in TUI_CLAUDE)
IMYA_REMLAB = re.compile(r'remlab-[a-z]\d+\w*')
FON = re.compile(r'· \d+ (shell|monitor|agent|task|background task)s?\b')      # незаконченная фоновая задача в подвале окна: окно не бросило работу, а ждёт
BRIF = re.compile(r'\[рабочий ([^\]]*)\] (Z\d+)')
OT_VEDUSHCHEGO = re.compile(r'\bот\s+(?:remlab-)?([a-z]\d{1,2}(?:w\d{1,2})?)(?![\w-])')      # «[рабочий a4 №7 от a5]» → a5
HOD_CMD = 'tail -n 1500 ~/remlab-logs/T-20261225-proverka/hod.txt'
HOD_STROKA = re.compile(r'^\[?\d{1,2}:\d{2}\]?\s+(?:№\d+\s*·\s*)?(?:№\d\s+)?(?P<ved>[a-z]\d{1,2}(?:w\d{1,2})?)(?:\s*№(?P<lnn>\d))?\s*→\s*(?P<rest>.*)$')      # «19:00 c2 → a8, a14», «[19:43] c1 №4 → …», «[19:56] №5 r12 → …», «[19:54] №90 · c4 → …»; слева может быть и рабочее окно
# Z180-ochered-s27: автор строки ХОД = первое слово после необязательных «ХОД» и «рабочий/ведущий» (бриф «[рабочий d1 algor] Z177-q44» — автор d1, а не слово «рабочий»); общий для всех проверок ниже
# Z180-ochered-s40: автор — только окно по маске (как OT_VEDUSHCHEGO); «№228 · №2 c4 → …» — номера после «№» пропускаются, число окном не читается (ложный «ДУБЛЬ НОМЕРА»)
RE_AVTOR_HOD = re.compile(r'\W*(?:№\s*\d+\W*)*(?:ХОД\W+)?(?:(?:рабочий|ведущий)\W+)?((?:remlab-)?[a-z]\d{1,2}(?:w\d{1,2})?)(?![\w-])', re.I)
HOD_DLYA = re.compile(r'^(?:[A-Z][a-z]{2}\s+\d{1,2}\.\d{1,2}\s+)?\[?\d{1,2}:\d{2}\]?\s+\[?(?P<w>[a-z]\d{1,2}(?:w\d{1,2})?)(?:\s*№\d)?\s+для\s+(?P<ved>[a-z]\d{1,2})(?![\w-])')      # Z180-n30: «19:42 a9 №7 для a5 Z264 готово» — рабочий пишет «для» своего ведущего
HOD_CEL = re.compile(r'\s*(?:(?P<w>[a-z]\d{1,2}(?:w\d{1,2})?)(?:\s*№(?P<nn>\d))?(?:\s*\([^()]*\))?|(?:директору|ведущим|ведущему|владельцу|хозяевам|всем))(?![\w-])\s*(?:,|и(?=\s))?')      # список после стрелки: окна и адресные слова через запятую/«и»; на первом постороннем слове — стоп


def _okna_imena():
    p = PROEKT + '/tools/direktor/ad2'
    if p not in sys.path:
        sys.path.insert(0, p)
    import okna_imena
    return okna_imena


BRIF_RABOCHEGO = re.compile(r'\[рабочий [^\]]*\] Z\d+')


def okno_remlab(sessiya, okno, cwd, z=''):
    """Окно рабочего/ведущего remlab? Правило AD2 (okna_imena.okno_rabochego) + имена вида remlab-a5w1.
    z — строка брифа «[рабочий c5 common] Z177» из прокрутки окна: окно с именем remlab-<буква><номер> и брифом remlab — наше, даже если папка не проект
    (30.12: c5 стоял в /home/common, обход его не видел вовсе — r14 сверка)."""
    try:
        OI = _okna_imena()
        if OI.okno_rabochego(sessiya, okno, cwd):
            return True
        if IMYA_REMLAB.fullmatch(okno or '') and BRIF_RABOCHEGO.search(z or ''):
            return True
        return bool(IMYA_REMLAB.fullmatch(okno or '')) and OI.papka_remlab(cwd) is not False and not any(x in okno for x in OI.SOVETNIK)
    except Exception:  # noqa: BLE001 — модуль правила недоступен: по имени
        return bool(IMYA_REMLAB.fullmatch(okno or '')) or sessiya in ('рабочие', 'rabochie') and 'sovetnik' not in (okno or '')


def razbor(vyvod):
    """Вывод SNIPPET → (время машины 'ЧЧ:ММ' или None, [окна]). Окно: sessiya, okno, id, cwd, tail (строки), z (строка брифа или '')."""
    seichas, okna, tek, rezhim = None, [], None, 'tail'
    for ln in vyvod.splitlines():
        if ln.startswith('@@@NOW '):
            seichas = ln[7:].strip()
        elif ln.startswith('@@@W|'):
            p = ln.split('|', 4)
            tek = dict(sessiya=p[1], okno=p[2], id=p[3], cwd=p[4] if len(p) > 4 else '', tail=[], z='', zm='', v='', p='', sh=[], cmd='')
            okna.append(tek)
            rezhim = 'tail'
        elif ln.startswith('@@@C ') and tek is not None:      # Z3560: команда переднего плана окна (tmux pane_current_command): bash/zsh — claude в окне нет
            tek['cmd'] = ln[5:].strip()
        elif ln.startswith('@@@DU'):
            continue
        elif ln.startswith('@@@Z'):
            rezhim = 'z'
        elif ln.startswith('@@@M'):
            rezhim = 'm'
        elif ln.startswith('@@@V'):
            rezhim = 'v'
        elif ln.startswith('@@@P'):
            rezhim = 'p'
        elif ln.startswith('@@@S'):
            rezhim = 's'
        elif tek is not None:
            if rezhim == 'tail':
                tek['tail'].append(ln)
            elif rezhim == 'p':
                tek['p'] = ln
            elif rezhim == 's':
                tek['sh'].append(ln)
            elif ln.strip() and rezhim == 'z':
                tek['z'] = ln.strip()
            elif ln.strip() and rezhim == 'v':
                tek['v'] = ln.strip()
            elif ln.strip():
                tek['zm'] = ln.split()[-1]          # самый частый номер Zn среди последних упоминаний в окне (запасной способ: бриф уже вышел из прокрутки)
    return seichas, okna


SPINNER = re.compile(r'… \((?:\d+m )?\d+s|\bRunning\b[^\n]{0,60}?(?:…|\.\.\.)\s*(?:\(|·)\s*(?:\d+m )?\d+s')      # «✻ Thinking… (3m 4s · …)», «Running… (12s)», «Running… · 12s»
ESC_PRERVAT = re.compile(r'(?:^\s*|[·(]\s*)esc to interrupt\s*(?:[)·]|$)')      # подвал/спиннер: «· esc to interrupt», «(… · esc to interrupt)»; в тексте фразы — нет


HOOK_GLIF = '✢✻✶✳✽✺✷✸✹·*'
HOOK = re.compile(r'^\s*[' + HOOK_GLIF + r']\s+[^()⎿]{1,60}?… \(.*?running ([\w-]+) hook(?:\s*·\s*(?:(\d+)h\s*)?(?:(\d+)m\s*)?(\d+)s)?')      # строка СПИННЕРА (начинается глифом): цитата в ⎿/diff/ХОД — не хук
HOOK_BASH = r'^[[:space:]]*(✢|✻|✶|✳|✽|✺|✷|✸|✹|·|\*)[[:space:]]+[^()]{1,60}… \(.*running [A-Za-z-]+ hook *· *(([1-9][0-9]*)h|([3-9]|[1-9][0-9]+)m)'      # то же для bash (без многобайтных классов)
HOOK_MIN = 3        # хук (Stop и др.) в спиннере дольше 3 мин — завис (директор 21:4x: a10 «running Stop hook · 34m 52s»)
HOOK_RAZ_MIN = 15   # Esc окну — не чаще раза в 15 мин


def hook_zavis(stroki):
    """«✢ Flambéing… (running Stop hook · 34m 52s)» в строке спиннера (не в прозе «● …»): → (имя хука, минуты) если идёт ≥ HOOK_MIN мин, иначе None."""
    best = None
    for i, x in enumerate(stroki):
        m1 = HOOK.match(x)
        if not m1 or m1.group(4) is None or any(DONE.search(y) for y in stroki[i + 1:]):      # ниже «✻ … done ЧЧ:ММ» — это цитата в продолжении ответа, настоящий спиннер последний (r14 Д8)
            continue
        mins = int(m1.group(2) or 0) * 60 + int(m1.group(3) or 0) + int(m1.group(4)) // 60
        if best is None or mins > best[1]:
            best = (m1.group(1), mins)      # при двух хуках — самый долгий
    return best if best and best[1] >= HOOK_MIN else None


BG_PODVAL = re.compile(r'⏵⏵.*(?:\d+\s+(?:agents?|shells?|tasks?|monitors?)|to manage)')      # подвал при фоновых задачах: «⏵⏵ accept edits on (shift+tab to cycle) · esc to interrupt · ← 3 agents»
BG_BASH = r'⏵⏵.*([0-9]+ +(agents?|shells?|tasks?|monitors?)|to manage)'


def rabotaet(stroki):
    """Z180-n33 (директор 21:31): признак работы — ТОЛЬКО спиннер «… (Nm Ns» / «Running… · Ns» / «esc to interrupt» вне кавычек. Слова «Running now», «…ing…» в прозе ответа
    (строки «● …» и их продолжения без таймера) работой не считаются: окно a5 стояло 22 мин невидимо. Строка ответа «● …» признаком не бывает — спиннер её не начинает."""
    for i, x in enumerate(stroki):
        if x.lstrip().startswith('● ') or re.match(r'\s*⎿\s+[^R\s]', x):      # проза «● …» и вывод/цитата «⎿ …» (кроме «⎿ Running…») — не спиннер (r14 Д7)
            continue
        if BG_PODVAL.search(x):      # подвал с фоновыми агентами/шеллами: «esc to interrupt» в нём — про них, не про ход окна (директор 22:12, a5)
            continue
        if SPINNER.search(x) or ESC_PRERVAT.search(x) or (HOOK.match(x) and not any(DONE.search(y) for y in stroki[i + 1:])):      # хук-цитата выше «done ЧЧ:ММ» — не ход
            return True
    return False


PROMPT_VVODA = re.compile(r'^[\s│]*❯(?!\s*\d+\.)')      # строка ввода «❯ …» (пункт запроса «❯ 1. Yes» — не она)


def dialog_est(stroki):
    """Диалог Claude Code (запрос разрешения, выбор, доверие папке) — фраза-признак в последних 12 строках, НЕ в «● »/«⎿ » и без строки ввода «❯» ниже неё: настоящий запрос закрывает
    поле ввода, а цитата или проза про диалог идёт выше обычной строки ввода (r14 Д1: директор снимает чужой экран и цитирует)."""
    hv = [x for x in stroki if x.strip()][-12:]
    for i, x in enumerate(hv):
        if not any(f in x for f in DIALOG) or x.lstrip().startswith(('● ', '⎿')):
            continue
        if not any(PROMPT_VVODA.match(y) for y in hv[i + 1:]):
            return True
    return False


def sostoyanie(tail, seichas_hm, prompt_e=None):
    """→ (vid, minuty|None, posledniy ход). vid: zanyat | prostoj | vstavka | dialog | zakryt | zhdet. minuty — только у prostoj (по «done ЧЧ:ММ AM|PM» и часам машины)."""
    stroki = [x for x in tail if x.strip()]
    t = '\n'.join(stroki[-12:])
    last = next((x.strip() for x in reversed(stroki) if x.startswith('● ')), '')[:110]
    if VSTAVKA.search(t):
        return 'vstavka', None, last
    if dialog_est(stroki):
        return 'dialog', None, last
    if any(SZHATIE.search(x) for x in stroki[-12:] if not x.lstrip().startswith('● ')):      # Z180-n33: сжимает контекст — не простой, не будим
        return 'szhatie', None, last
    hk = hook_zavis(stroki[-12:])
    if hk:      # спиннер есть, а ход стоит: хук завис — не работа и не простой с пинком, а помеха (Esc окну + ❗ директору)
        return 'hook', hk[1], last
    if rabotaet(stroki[-12:]):
        return 'zanyat', None, last
    m = None
    for m in DONE.finditer(t):
        pass
    mins = None
    if m and seichas_hm and re.fullmatch(r'\d{1,2}:\d{2}', seichas_hm):
        h = int(m.group(1)) % 12 + (12 if m.group(3) == 'PM' else 0)
        nh, nm = (int(x) for x in seichas_hm.split(':'))
        mins = (nh * 60 + nm) - (h * 60 + int(m.group(2)))
        mins = mins + 1440 if mins < 0 else mins
    if limit5_okna(stroki) is not None:      # Z180-ochered-s47: окно упёрлось в лимит 5 ч — не простой: ни пинка, ни выдачи (причина с часом — vid_dlya_vydachi)
        return 'limit5', mins, last
    if MESTO.search(t):      # окно стоит, а в последних строках «Disk quota exceeded» / «No space left» — причина в месте на машине (Z180-n32); минуты простоя сохраняем
        return 'mesto', mins, last
    if SUDO.search(t):       # Z180-n33: общая помеха — ждёт пароль sudo (рабочим нельзя)
        return 'sudo', mins, last
    if vvod_nabran(stroki, prompt_e):  # Z180-n33: в строке ввода набран текст — будить нельзя, он смешается
        return 'vvod', mins, last
    if mins is not None:
        return 'prostoj', mins, last
    if stroki and OBOLOCHKA.search(stroki[-1]):
        return 'zakryt', None, last
    return 'zhdet', None, last


SGR = re.compile(r'\x1b\[([0-9;]*)m')


def podskazka(p):
    """Строка ввода с escape-кодами (tmux capture-pane -e): 'pusto' | 'podskazka' (серый dim-текст Claude Code — не ввод, память tmux-ghost-suggestion) | 'nabrano' (обычный текст)."""
    i = p.find('❯')
    if i < 0:
        return 'pusto'
    dim, nabrano, vidno = False, False, False
    for tok in re.split(r'(\x1b\[[0-9;]*m)', p[i + 1:]):
        m = SGR.fullmatch(tok)
        if m:
            kody = (m.group(1) or '0').split(';')
            if '2' in kody:
                dim = True
            if '0' in kody or '22' in kody:
                dim = False
        elif tok.strip():
            vidno = True
            if not dim:
                nabrano = True
    return 'nabrano' if nabrano else 'podskazka' if vidno else 'pusto'


MONITOR = re.compile(r'monitor|task-notification|<task|background (?:command|task)|Background', re.I)      # события фоновой работы и монитора — не ход окна


def ekran_sig(tail):
    """Подпись содержимого окна по последним строкам разговора (● ✻ ⎿), без полосы состояния: изменилась между обходами — окно между ними работало."""
    s = [x.strip() for x in tail if x.strip().startswith(('● ', '✻', '⎿')) and not MONITOR.search(x)][-6:]
    return hashlib.md5('\n'.join(s).encode('utf-8')).hexdigest()[:12] if s else None


VVOD_NEOTPR_MIN = 2      # набранный текст стоит без изменений дольше 2 мин и без спиннера — не отправлен (директор 22:12: «/compact …» + Enter съела подсказка слэш-команды, a5 стояла 21:43–22:12)
VVOD_BEZ_ENTER = re.compile(r'(?:^|:)(?:tg-[\w-]+|sovetnik[\w-]*)$')      # окна директора и советника: черновик может быть чужой (владелец) — строка директору, Enter не жмём (r14 Д5)
VVOD_RAZ_MIN = 10        # Enter окну — не чаще раза в 10 мин


def vvod_tekst(tail, prompt_e=None):
    """Набранный в строке ввода текст (без escape-кодов), до 200 знаков — подпись «не менялся»."""
    if prompt_e:
        sirov = SGR.sub('', prompt_e)
        i = sirov.find('❯')
        return sirov[i + 1:].replace('\xa0', ' ').strip()[:2000] if i >= 0 else ''
    for x in reversed([x for x in tail if x.strip()]):
        if x.startswith('❯'):
            return x[1:].replace('\xa0', ' ').strip()[:2000]
    return ''


RAZR_MIN = 2        # запрос разрешения Claude Code стоит дольше 2 мин — окно ждёт человека (директор 29.12: a10 стояло на «Do you want to proceed?», команда с &)
RAZR_VOPROS = re.compile(r'(?:Do you want to|Would you like to) \w+[^\n]{0,80}\?', re.I)
RAZR_PUNKT = re.compile(r'^[\s│]*(?:❯\s*)?1\.\s+Yes')
RAMKA = re.compile(r'[│╭╮╰╯─┌┐└┘]')


def razreshenie(tail):
    """Запрос разрешения Claude Code («Do you want to proceed?» + «1. Yes …») в последних строках окна → текст запрашиваемой команды/правки (без рамок, до 300 знаков) или None.
    Слова «Do you want to» в прозе «● …» без пункта «1. Yes» — не запрос."""
    stroki = [x for x in tail if x.strip()]
    for i in range(len(stroki) - 1, -1, -1):
        if RAZR_VOPROS.search(stroki[i]) and not stroki[i].lstrip().startswith('● ') and any(RAZR_PUNKT.match(x) for x in stroki[i + 1:i + 5]):
            kom = []
            for x in reversed(stroki[:i]):
                if x.lstrip().startswith(('● ', '✻ ', '❯ ')) or set(x.strip()) <= set('─━ '):
                    break
                if x.strip() and set(x.strip()) <= set('╌ '):      # линия под командой: всё, что ниже неё (предупреждение про &, пояснения), в команду не берём
                    kom = []
                    continue
                x = RAMKA.sub(' ', x).strip()
                if x:
                    kom.append(x)
                if len(kom) >= 6:
                    break
            return ' ⏎ '.join(reversed(kom))[:300] or '(текст запроса не виден)'
    return None


def zhdut_razresheniya(stroki, sost, teper):
    """Окно на запросе разрешения дольше RAZR_MIN мин (по обходам: тот же запрос виден и в прошлый раз) → строка директору с текстом команды; сами НЕ нажимаем — решает человек.
    Первое появление — только запоминаем. Окно ушло с запроса — память сбрасывается. → [(ключ, строка)]."""
    rows = []
    for s in stroki:
        k = f'razr {s["mashina"]} {s["okno"]}'
        kom = s.get('razr_t')
        if s['vid'] != 'dialog' or kom is None:
            sost.pop(k, None)
            continue
        e = sost.get(k)
        if not isinstance(e, dict) or e.get('sig') != kom:
            sost[k] = dict(sig=kom, t=teper)
            continue
        mins = int((teper - float(e.get('t', teper))) // 60)
        if mins < RAZR_MIN:
            continue
        z = f' ({s["z"]})' if s.get('z') else ''
        rows.append((f'dir razr {s["mashina"]} {s["okno"]} {hashlib.md5(kom.encode("utf-8")).hexdigest()[:6]}',
                     f'❗ окно {s["mashina"]} {s["okno"]}{z}: ждёт разрешения Claude Code уже {mins} мин («Do you want to proceed?»), команда: «{kom}» — сам не нажимаю, решает человек'))
    return rows


def vvod_nabran(stroki, prompt_e=None):
    """Последняя строка ввода «❯ …» (под ней нет вывода ● / ✻) содержит набранный текст. Есть строка с escape-кодами (prompt_e) — решает она: серая подсказка не ввод."""
    if prompt_e:
        return podskazka(prompt_e) == 'nabrano'
    for i in range(len(stroki) - 1, -1, -1):
        if stroki[i].startswith('❯'):
            return bool(stroki[i][1:].strip()) and not any(x.startswith(('● ', '✻ ')) for x in stroki[i + 1:])
    return False


FON_KONTEKST = re.compile(r'фон|жд[уёе]|ждём|прогон|запущен|идёт|идет|monitor|background|пакет|cpu1|azure|счита|обучен|скач|загруз|задач|слот|очеред|ETA|срок|окончани|закончит', re.I)


def srok_fona(tail, seichas_hm, done_min=None):
    """Срок фоновой работы из последних строк окна («до 22:40», «срок 22:40», «окончание 22:40», «ETA 22:40»): сколько минут ОСТАЛОСЬ (≤ 0 — срок прошёл); не записан — None."""
    t = '\n'.join(x for x in tail if x.strip())
    mm = None
    for ln in t.splitlines()[-12:]:
        for m1 in SROK.finditer(ln):
            if m1.group(0).startswith(('до', 'Do')) and not FON_KONTEKST.search(ln):      # «до 17:00 в офисе» — не срок фона
                continue
            mm = m1
    if not mm or not seichas_hm or not re.fullmatch(r'\d{1,2}:\d{2}', seichas_hm):
        return None
    nh, nm = (int(x) for x in seichas_hm.split(':'))
    if done_min is not None:      # срок записан в последнем ходу (done ЧЧ:ММ): он — ближайшее такое время ПОСЛЕ записи; от записи считаем, сколько осталось
        zapis = (nh * 60 + nm - done_min) % 1440
        return (int(mm.group(1)) * 60 + int(mm.group(2)) - zapis) % 1440 - done_min
    d = int(mm.group(1)) * 60 + int(mm.group(2)) - (nh * 60 + nm)
    return d + 1440 if d < -180 else d - 1440 if d > 1260 else d      # «до 22:40» в 08:00 — сегодня вечером (880), а не просрочено; «ETA 23:50» в 00:10 — просрочено на 20


def napravlenie_po_deleniyu(z):
    """Z177 → '3' по таблице деления Astra (ad2/../astra/delenie-astra-1228.tsv): новые Z (Z195, Z217…) в реестре могут быть без 9-го поля; нет в таблице — None."""
    try:
        p = PROEKT + '/tools/direktor/astra'
        if p not in sys.path:
            sys.path.insert(0, p)
        import delenie
        with open(p + '/delenie-astra-1228.tsv', encoding='utf-8') as f:
            n = delenie.po_zadache(delenie.chitat(f.read())).get(z)
        return str(n) if n else None
    except Exception:  # noqa: BLE001 — таблицы нет или она неразборчива: направление не определено
        return None


def napravlenie_zadachi(z):
    """Z177 → '3' по 9-му полю zadachi.tsv, затем по таблице деления Astra; не нашли — None."""
    for put in ZADACHI:
        try:
            with open(os.path.expanduser(put), encoding='utf-8') as f:
                for ln in f:
                    p = ln.rstrip('\n').split('\t')
                    if p and p[0] == z:
                        if len(p) > 8 and p[8].strip().isdigit():
                            return p[8].strip()
                        break
        except OSError:
            continue
    return napravlenie_po_deleniyu(z)


def tekst_pinka_okna(okno, ved, vopros, mins):
    """Z180-ochered-s39: текст пинка окну — ведущему (окно из vedushchie()) свой («распиши ≥3 шага / прими вердикты»), рабочему — прежний про vzyat; вопрос — как был."""
    if vopros:
        return VOPROS_TEKST.format(m=mins)
    if korotkoe(okno) in {korotkoe(ok) for _m, ok in (ved or {}).values()}:
        return PINOK_VED_TEKST.format(m=mins)
    return PINOK_TEKST.format(m=mins)


def vedushchie(put=None):
    """sessii.tsv → {N: (машина, 'сессия:окно')} только у строк с живым окном «сессия:окно»."""
    put = put or PROEKT + '/tools/direktor/napravleniya/sessii.tsv'
    res = {}
    try:
        for ln in open(put, encoding='utf-8'):
            p = ln.rstrip('\n').split('\t')
            if len(p) >= 3 and p[0].isdigit() and ':' in p[2]:
                res[p[0]] = (p[1], p[2])
    except OSError:
        pass
    return res


def korotkoe(okno):
    """'work:remlab-a14' → 'a14'; 'рабочие:r13' → 'r13'."""
    return re.sub(r'^remlab-', '', (okno or '').split(':', 1)[-1])


def ucheniki_iz_hod(tekst, ved):
    """Z180-n27: текст ХОД (последние строки) → {окно рабочего 'a14': направление '3'}. Ведущий — окно из vedushchie() перед стрелкой, рабочие — список после неё;
    строки идут по порядку — позднее упоминание перезаписывает раннее; окна самих ведущих в ученики не пишем.
    Z180-n30: ещё и строки рабочего своему ведущему — «a9 №7 для a5 …» и «c4 → a2: …» (слева НЕ ведущее окно, справа ровно один ведущий — ученик слева; два разных ведущих —
    неясно, пропускаем). Строка ведущего сильнее строки рабочего: при споре берётся она, а не последняя по времени.
    Z180-n33 1ч-б: метка «№K» у не-ведущего окна («→ c8 №7», «c8 №7 → …») — его направление, сильнее обеих."""
    po_oknu = {korotkoe(ok): n for n, (_m, ok) in ved.items()}
    ot_vedushchih, ot_rabochih, metki = {}, {}, {}
    for ln in (tekst or '').splitlines():
        ln = ln.strip()
        d = HOD_DLYA.match(ln)
        if d:
            if d.group('w') not in po_oknu and d.group('ved') in po_oknu:
                ot_rabochih[d.group('w')] = po_oknu[d.group('ved')]
            continue
        m = HOD_STROKA.match(ln)
        if not m:
            continue
        rest, pos, okna, rassylka = m.group('rest'), 0, [], False
        drugoj_ved = k_dir = False
        while True:
            c = HOD_CEL.match(rest, pos)
            if not c or c.end() == pos:
                break
            pos = c.end()
            k_dir = k_dir or c.group(0).strip().startswith('директору')
            if c.group('w'):
                okna.append(c.group('w'))
                drugoj_ved = drugoj_ved or (c.group('w') in po_oknu and c.group('w') != m.group('ved') and m.group('ved') in po_oknu)
                if c.group('nn') and c.group('nn') in ved and c.group('w') not in po_oknu:      # 1ч-б (r14 otchet-c8): «→ c8 №7» — метка №K у не-ведущего окна и есть его направление
                    metki[c.group('w')] = c.group('nn')
                if c.group('nn') and c.group('w') in po_oknu and m.group('ved') in po_oknu:      # «c1 №4 → c2 №3, a14, a16, r14»: ведущий шлёт ведущему с номером — рассылка (c1 об очереди в main), а не раздача окон (Z180-n33 1ч, r14)
                    rassylka = True
        sleva = m.group('ved')
        if k_dir and drugoj_ved:
            rassylka = True      # 1ч-г: «c1 №4 → a11, a10, c2, директору, r13: …» — извещение, а не раздача окон
        if m.group('lnn') and m.group('lnn') in ved and sleva not in po_oknu:      # «c8 №7 → a5, a5w1, c1»
            metki[sleva] = m.group('lnn')
        if rassylka:
            continue
        if sleva in po_oknu:
            for w in okna:
                if w not in po_oknu:
                    ot_vedushchih[w] = po_oknu[sleva]
        else:
            nn = {po_oknu[w] for w in okna if w in po_oknu}
            if len(nn) == 1:
                ot_rabochih[sleva] = nn.pop()
    return {**ot_rabochih, **ot_vedushchih, **metki}      # метка №K у окна — сильнее любой строки ведущего и рабочего, независимо от времени


def sobrat(mashina, vyvod, udal=None):
    """Строки таблицы одной машины: dict(mashina, okno 'сессия:окно', vid, minuty, last, z, napravlenie)."""
    seichas, okna = razbor(vyvod)
    stroki = []
    for o in okna:
        if not okno_remlab(o['sessiya'], o['okno'], o['cwd'], o.get('z', '')):
            continue
        vid, mins, last = sostoyanie(o['tail'], seichas, o.get('p') or None)
        if bez_sessii_claude(o['tail'], o.get('cmd', '')):      # Z3560: пустой bash — не простой и не работа: окно закрыто, выдача и пинки его не видят
            vid, mins = 'zakryt', None
        mins0, ost = mins, None
        if FON.search('\n'.join([x for x in o['tail'] if x.strip()][-3:])) and vid == 'prostoj':      # Z180-n33: фон — работа, пока срок не прошёл; срока нет — не будим, но в таблице ❗
            ost = srok_fona(o['tail'], seichas, mins0)
            if ost is None or ost > 0:
                vid, mins = 'fon', None
            else:
                mins = min(mins, -ost)      # срок прошёл — зависание, простой считаем от срока
        shell_mertv = ''
        podval = '\n'.join([x for x in o['tail'] if x.strip()][-3:])
        if SZ and vid == 'fon' and o.get('sh') and {m.group(1) for m in FON.finditer(podval)} == {'shell'}:      # мёртвый шелл срок с экрана не защищает (a4 03:2x: «срок 01:00 уже прошёл» читался как завтрашний, cat ждал stdin 9 ч); только шеллы в подвале (монитор/агент — настоящая работа)
            tx = '\n'.join(o['sh'])
            try:
                verd, prich = SZ.zhiv_ili_mertv(SZ.razbor_derevo(tx), udalennye=(udal() if udal and 'ssh' in tx else None))
            except Exception:  # noqa: BLE001 — разбор не удался: «фон» как раньше
                verd, prich = 'neizvestno', ''
            if verd == 'mertv':
                vid, mins, shell_mertv = 'prostoj', mins0, prich
        mz = BRIF.search(o['z'])
        z = mz.group(2) if mz else (o['zm'] if re.fullmatch(r'Z\d{2,3}', o.get('zm', '')) else '')
        mn = re.search(r'№(\d)', mz.group(1)) if mz else None      # «[рабочий a4 №7 от a5] Z228»: ведущий сам вписал своё направление в бриф — запасной путь, пока Z нет в реестре
        fon = bool(FON.search('\n'.join([x for x in o['tail'] if x.strip()][-3:])))
        mot = OT_VEDUSHCHEGO.search(mz.group(1)) if mz else None
        mv = re.search(r'№(\d)', o.get('v', ''))
        stroki.append(dict(razr_t=razreshenie(o['tail']) if vid == 'dialog' else None, vvod_t=vvod_tekst(o['tail'], o.get('p') or None) if vid == 'vvod' else '', shell_mertv=shell_mertv, lim5_do=((limit5_okna(o['tail']) or '') if vid == 'limit5' else ''), mashina=mashina, hook=(hook_zavis(o['tail']) or ('',))[0] if vid == 'hook' else None, fon=fon, fon_srok=ost, mins_done=mins0, ekran=ekran_sig(o['tail']), ot=mot.group(1) if mot else None, vedN=mv.group(1) if mv else None, okno=f'{o["sessiya"]}:{o["okno"]}', vid=vid, minuty=mins, last=last, z=z, napravlenie=(napravlenie_zadachi(z) if z else None) or (mn.group(1) if mn else None)))
    return stroki


def prostoi(stroki, porog=PORIG_MIN):
    return [s for s in stroki if (s['vid'] == 'prostoj' and s['minuty'] is not None and s['minuty'] >= porog)]


def adresat_src(s, ved, hod=None):
    """→ ((N, машина, 'сессия:окно') | None, источник): 'sam' — окно само ведущее; 'sil' — сильный (шапка «[ведущий №K]», «[рабочий … от aM]», помощник aNwK); 'hod' — строка ХОД ведущего (ниже шапки и её памяти, выше реестра);
    'kesh' — запомненный сильный или из ХОД; 'sl' — слабый (Z → направление по реестру: Z163 в панели у a13 даёт №6, а ведущий a2 — r14, Z180-n28-2); слабый действует только пока Z видна в панели — в память не пишется (1ч-в).
    Порядок: сильные (шапка), запомненный сильный, ХОД, запомненный из ХОД, реестр."""
    for n, (m, ok) in ved.items():
        if m == s['mashina'] and ok == s['okno']:
            return (n, m, ok), 'sam'
    n = s.get('vedN')                                                    # шапка «[ведущий №K …]» в панели
    if n and n in ved:
        return (n, *ved[n]), 'sil'
    if s.get('ot'):                                                      # «[рабочий aN №K от aM]»: aM — окно ведущего
        for n, (m, ok) in ved.items():
            if korotkoe(ok) == s['ot']:
                return (n, m, ok), 'sil'
    mw = re.fullmatch(r'(.*remlab-[a-z]\d+)w\d+', s['okno'])         # помощник ведущего (a5w1 → a5): строка — его ведущему
    if mw:
        for n, (m, ok) in ved.items():
            if m == s['mashina'] and ok == mw.group(1):
                return (n, m, ok), 'sil'
    n = s.get('kesh')
    if n and n in ved and s.get('kesh_src') == 'sil':                    # запомненный из шапки/«от aM»/помощника — выше ХОД: ХОД её не затирает (1ч: у a14/a15/a8 ведущий прыгал №3↔№4↔№7)
        return (n, *ved[n]), 'kesh'
    n = (hod or {}).get(korotkoe(s['okno']))                             # ХОД: кого ведущий называл после стрелки
    if n and n in ved:
        return (n, *ved[n]), 'hod'
    n = s.get('kesh')
    if n and n in ved and s.get('kesh_src') == 'hod':                    # запомненный из ХОД — выше реестра
        return (n, *ved[n]), 'kesh'
    n = s.get('napravlenie')                                             # слабый: направление Z по реестру
    if n and n in ved:
        return (n, *ved[n]), 'sl'
    return None, None


def adresat(s, ved, hod=None):
    """Кому строка про простой окна s (см. adresat_src). → (N, машина, 'сессия:окно') или None."""
    return adresat_src(s, ved, hod)[0]


KESH_CHAS = 12      # запомненному ведущему окна верим 12 ч (r14, Z180-n28: a13 определялся в 1–2 проходах, потом шапка ушла из панели — «ведущий не определён»)


def pomnit_vedushchih(stroki, ved, hod, teper):
    """Сухие режимы (--bez-pinkov, --snimok): сообщений и ступеней лестницы не трогают, но память о ведущих (ключи «ved …») пополняют — иначе проверочные проходы её не наполнят."""
    sost = sostoyanie_pinkov()
    do = {k: json.dumps(v) for k, v in sost.items() if k.startswith('ved ')}
    kesh_vedushchih(stroki, ved, hod, sost, teper)
    if do != {k: json.dumps(v) for k, v in sost.items() if k.startswith('ved ')}:
        zapisat_pinki(sost)


def kesh_vedushchih(stroki, ved, hod, sost, teper, zapis=True):
    """Ведущего берём из видимого, но запоминаем в состоянии обхода вместе с ИСТОЧНИКОМ: сильный (шапка, ХОД, помощник) перезаписывает память всегда; слабый (Z → направление по реестру)
    — только если сильного запомненного нет, и сильный не вытесняет. Когда видимого нет — окно получает запомненного (s['kesh'], s['kesh_src']) не дольше KESH_CHAS ч.
    zapis=False — только читаем. Окна самих ведущих не запоминаем."""
    for s in stroki:
        k = f'ved {s["mashina"]} {korotkoe(s["okno"])}'
        e = sost.get(k)
        if isinstance(e, dict) and e.get('n') in ved and 0 <= teper - float(e.get('t', 0) or 0) <= KESH_CHAS * 3600:
            if e.get('src') in ('sil', 'hod'):      # слабая память (Z → реестр, в т.ч. записи прежнего вида без источника) не действует — 1ч-в: a13 держал ложный №6 из-за Z163, давно ушедшего из панели
                s['kesh'], s['kesh_src'] = e['n'], e['src']
            else:
                e = None
            if e and s['kesh_src'] == 'sil' and not e.get('v'):
                s['kesh_src'] = 'hod'      # 1ч: «sil» без версии писал прежний код и в том числе из ХОД (a15/a16/a11/d1/r14 → №4): читаем как память из ХОД, шапка перепишет её с v=2
        else:
            e = None
        adr, src = adresat_src(s, ved, hod)
        if not zapis or not adr or src in ('sam', 'kesh', 'sl'):      # слабое (реестр по Z) в память не пишем
            continue
        sost[k] = dict(n=adr[0], t=teper, src=src, **({'v': 2} if src == 'sil' else {}))      # слабый (реестр) сюда попадает только когда сильного в памяти нет — иначе адресат вернул бы запомненного ('kesh')
    if zapis:
        for k in [k for k, e in sost.items() if k.startswith('ved ') and isinstance(e, dict) and teper - float(e.get('t', 0) or 0) > 2 * KESH_CHAS * 3600]:
            del sost[k]


def tekst_pinka(s, adr):
    kto = f'{s["mashina"]} {s["okno"]}'
    if adr and adr[1] == s['mashina'] and adr[2] == s['okno']:
        return f'[обход рабочих] твоё окно ({kto}) стоит {s["minuty"]} мин без хода — следующая задача по плану или подтверди, что ждёшь.'
    return (f'[обход рабочих] окно {kto}' + (f' ({s["z"]})' if s['z'] else '') + f' стоит {s["minuty"]} мин без хода — дай рабочему задачу из плана или погаси окно (владелец TG 792).')


DIALOG_AWK = ('{if($0 !~ /^[[:space:]]*$/) l[++n]=$0} END{s=n-11; if(s<1)s=1; for(i=s;i<=n;i++){'
              'if(l[i] ~ /Enter to confirm|Esc to cancel/ && l[i] !~ /^[[:space:]]*(●|⎿)/){d=1} '
              'else if(d && l[i] ~ /^[[:space:]│]*❯[[:space:]]*([^0-9[:space:]]|$)/){d=0}} exit !d}')      # диалог внизу экрана (r14 Д9): цитата или старый диалог выше строки ввода — не диалог
BASH_SZHATIE = r'Compacting|Compact conversation'      # Z180-f2-kod5: ведущему — только сжатие контекста мешает, спиннер хода нет
BASH_RABOTA = r'(^[[:space:]]*|[·(] *)esc to interrupt *([)·]|$)|Compacting|… \([0-9]+(m [0-9]+)?s|Running.{0,60}(…|\.\.\.) *(\(|·) *([0-9]+m )?[0-9]+s'      # то же, что rabotaet()+SZHATIE, для bash (код 5)


def komanda_pinka(okno, tekst, zanyato_ok=False):
    """zanyato_ok=True (ступень «ведущему»): код 5 «занято» не возвращаем — ведущие почти всегда в ходе, ступень 12 мин иначе не доходит (лог 30.12: «ведущему: не дошло (код 5)» ×6). Строка в окно: нет окна — код 4; диалог выбора — 3 (клавиши выбрали бы пункт); занято или сжимает контекст — 5; в строке ввода набран текст — 6 (Z180-n33: будим только готовое окно); иначе текст + Enter."""
    win = shlex.quote(okno)
    zan = (f'if tmux capture-pane -p -t "$p" | grep -v "^[[:space:]]*$" | tail -14 | grep -v "^[[:space:]]*●" | grep -vE "^[[:space:]]*⎿ +[^R[:space:]]" | grep -vE {shlex.quote(BG_BASH)} | grep -qE {shlex.quote(BASH_SZHATIE)}; then exit 5; fi; ') if zanyato_ok else (f'if tmux capture-pane -p -t "$p" | grep -v "^[[:space:]]*$" | tail -14 | grep -v "^[[:space:]]*●" | grep -vE "^[[:space:]]*⎿ +[^R[:space:]]" | grep -vE {shlex.quote(BG_BASH)} | grep -qE {shlex.quote(BASH_RABOTA)}; then exit 5; fi; ')      # Z180-f2-kod5: ведущему «занято» не помеха — строка встаёт в очередь его ввода (так же ложатся письма директора и ведущих); окну — по-прежнему только готовому
    return (f'p={win}; tmux list-panes -a -F "#{{session_name}}:#{{window_name}}" 2>/dev/null | grep -qxF "$p" || exit 4; '
            f'if tmux capture-pane -p -t "$p" | awk {shlex.quote(DIALOG_AWK)}; then exit 3; fi; '
            f'{zan}'
            f'if tmux capture-pane -p -e -t "$p" | grep -a "❯" | tail -1 | sed -e "s/\\x1b\\[2m[^\\x1b]*//g" -e "s/\\x1b\\[[0-9;]*m//g" -e "s/\\xc2\\xa0/ /g" -e "s/Press up to edit queued messages.*//" | grep -qE "^[[:space:]]*❯ +[^ ]"; then exit 6; fi; '
            f'tmux send-keys -t "$p" -l -- {shlex.quote(tekst.rstrip() + " " if tekst.rstrip().endswith(";") else tekst)} && tmux send-keys -t "$p" Enter || exit 1; sleep 2; '
            f'if {VVOD_BASH} && ! tmux capture-pane -p -t "$p" | grep -v "^[[:space:]]*$" | tail -14 | grep -v "^[[:space:]]*●" | grep -vE "^[[:space:]]*⎿ +[^R[:space:]]" | grep -vE {shlex.quote(BG_BASH)} | grep -qE {shlex.quote(BASH_RABOTA)}; then tmux send-keys -t "$p" Enter; fi; exit 0')


VVOD_BASH = ('tmux capture-pane -p -e -t "$p" | grep -a "❯" | tail -1 | sed -e "s/\\x1b\\[2m[^\\x1b]*//g" -e "s/\\x1b\\[[0-9;]*m//g" -e "s/\\xc2\\xa0/ /g" -e "s/Press up to edit queued messages.*//" | grep -qE "^[[:space:]]*❯ +[^ ]"')


def komanda_enter(okno):
    """Enter окну с не отправленным текстом: нет окна — 4; диалог — 3; идёт ход (спиннер) — 5; ввод уже пуст — 7; иначе Enter и, если текст остался (подсказка слэш-команды съела первый), ещё один."""
    win = shlex.quote(okno)
    return (f'p={win}; tmux list-panes -a -F "#{{session_name}}:#{{window_name}}" 2>/dev/null | grep -qxF "$p" || exit 4; '
            f'if tmux capture-pane -p -t "$p" | awk {shlex.quote(DIALOG_AWK)}; then exit 3; fi; '
            f'if tmux capture-pane -p -t "$p" | grep -v "^[[:space:]]*$" | tail -14 | grep -v "^[[:space:]]*●" | grep -vE "^[[:space:]]*⎿ +[^R[:space:]]" | grep -vE {shlex.quote(BG_BASH)} | grep -qE {shlex.quote(BASH_RABOTA)}; then exit 5; fi; '
            f'if ! {VVOD_BASH}; then exit 7; fi; '
            f'tmux send-keys -t "$p" Enter; sleep 2; '
            f'if {VVOD_BASH} && ! tmux capture-pane -p -t "$p" | grep -v "^[[:space:]]*$" | tail -14 | grep -v "^[[:space:]]*●" | grep -vE "^[[:space:]]*⎿ +[^R[:space:]]" | grep -vE {shlex.quote(BG_BASH)} | grep -qE {shlex.quote(BASH_RABOTA)}; then tmux send-keys -t "$p" Enter; fi')


def neotpravlennyj_vvod(stroki, zapusk, sost, teper):
    """Окна, где набранный текст стоит без изменений ≥ VVOD_NEOTPR_MIN мин (по обходам) и нет хода: Enter (не чаще раза в VVOD_RAZ_MIN мин) и строка директору.
    Первое появление текста — только запоминаем: человек, который печатает, текст меняет. → [dict(s, itog, kl, dir)]."""
    rows = []
    for s in stroki:
        k = f'vvod {s["mashina"]} {s["okno"]}'
        if s['vid'] != 'vvod' or not s.get('vvod_t'):
            sost.pop(k, None)
            continue
        e = sost.get(k)
        if not isinstance(e, dict) or e.get('sig') != s['vvod_t']:
            sost[k] = dict(sig=s['vvod_t'], t=teper)
            continue
        if teper - float(e.get('t', 0)) < VVOD_NEOTPR_MIN * 60 or teper - float(e.get('enter_t', 0) or 0) < VVOD_RAZ_MIN * 60:
            continue
        rc = 8 if VVOD_BEZ_ENTER.search(s['okno']) else zapusk(s['mashina'], komanda_enter(s['okno']), '')
        itog = 'Enter нажат' if rc == 0 else f'Enter не нажат: {ITOG_KOD.get(rc, f"код {rc}")}'
        if rc == 0:
            e['enter_t'] = teper
        z = f' ({s["z"]})' if s.get('z') else ''
        rows.append(dict(s=s, itog=itog, kl=f'dir vvod {s["mashina"]} {s["okno"]}',
                         dir=f'❗ окно {s["mashina"]} {s["okno"]}{z}: набранный текст «{s["vvod_t"][:80]}» стоит без отправки с {int((teper - float(e.get("t", teper))) // 60)} мин (подсказка слэш-команды часто съедает Enter) — {itog}'))
    return rows


def komanda_esc(okno):
    """Esc окну с зависшим хуком: нет окна — 4; хук уже не висит ≥ 3 мин (в строке спиннера) — 5 (Esc не шлём: он прервал бы ход, а не хук); иначе Escape."""
    win = shlex.quote(okno)
    return (f'p={win}; tmux list-panes -a -F "#{{session_name}}:#{{window_name}}" 2>/dev/null | grep -qxF "$p" || exit 4; '
            f'if ! tmux capture-pane -p -t "$p" | grep -v "^[[:space:]]*$" | tail -14 | grep -qE {shlex.quote(HOOK_BASH)}; then exit 5; fi; '
            f'if {VVOD_BASH}; then exit 6; fi; '
            f'tmux send-keys -t "$p" Escape')


def komanda_diag(okno):
    """Что висит под окном: процессы под pane_pid (хук, ssh, r, node, python) — строка для ❗ директору, чтобы найти причину зависания."""
    win = shlex.quote(okno)
    return (f'p={win}; pid=$(tmux list-panes -a -F "#{{session_name}}:#{{window_name}} #{{pane_pid}}" | awk -v w="$p" \'$1==w{{print $2; exit}}\'); [ -n "$pid" ] || exit 0; '
            f'ps -eo pid,ppid,etimes,cmd --forest 2>/dev/null | grep -E "session-reminder|stop_own_edits|stop-gate| r node|ssh .*192\\.168|memory-audit|precompact" | grep -v grep | cut -c1-120 | head -5')


def propuskaemye_mashiny(put=None):
    """Машины, окнам которых не пишем (первое слово каждой строки файла; чужие слова и пустые строки — не в счёт). Нет файла — никого."""
    try:
        with open(os.path.expanduser(put or PROPUSK), encoding='utf-8') as f:
            return propuskaemye_iz_teksta(f.read())
    except OSError:
        return set()


def propuskaemye_iz_teksta(tx):
    """Тот же разбор, что у propuskaemye_mashiny, но по тексту файла (AD2 на pakardev читает его с router по ssh — Z180-ochered-s49)."""
    return {w for w in ((s.split() or [''])[0] for s in (tx or '').splitlines()) if w in MASHINY}


def okno_v_propuske(mashina, okno, propusk, karta=None, okna_ved=()):
    """Z180-ochered-s49 — ОДНО условие «окно в пропуске» для трёх сторожей (bez_vydachi, AD2 razdaj / razdaj_pusto): окно машины из pinok-propusk.txt шума не даёт —
    КРОМЕ окон ведущих (okna.yaml: rol vedushchij, либо окно из реестра ведущих okna_ved): ведущий остаётся на связи, его простой по-прежнему тревога."""
    if mashina not in (propusk or ()):
        return False
    kr = korotkoe(okno)
    if (karta or {}).get((mashina, kr), {}).get('rol') == 'vedushchij' or (mashina, okno) in okna_ved or (mashina, kr) in okna_ved:
        return False
    return True


PROPUSK_KESH_S = 60
_propusk_kesh = {}      # {'t': epoch, 'v': (propusk, karta)} — AD2 спрашивает на каждом окне круга, а читать router по ssh надо раз в минуту


def propusk_dannye(udalenno=False, teper=None, put_propuska=None, put_karty=None):
    """→ (множество машин пропуска, карта окон okna.yaml | None). Сперва локальные файлы (обход на router); их нет и udalenno=True (AD2 на pakardev) — один ssh на router за оба файла
    (8 с; недоступен — пусто, шума не гасим, как до правки). Кеш на PROPUSK_KESH_S секунд."""
    import time
    t = time.time() if teper is None else teper
    lp, lk = os.path.expanduser(put_propuska or PROPUSK), os.path.expanduser(put_karty or os.environ.get('OKNA_YAML_FILE') or OKNA_YAML)
    udalenno = udalenno and os.environ.get('OBHOD_PROPUSK_SSH', '1') != '0'      # 0 — тесты и проба без сети: ssh не зовём
    kl = (lp, lk, udalenno)
    if _propusk_kesh.get('kl') == kl and t - _propusk_kesh['t'] < PROPUSK_KESH_S:
        return _propusk_kesh['v']
    if os.path.exists(lp) or not udalenno:
        v = (propuskaemye_mashiny(lp), okna_yaml(lk))
    else:
        v = (set(), None)
        try:
            import subprocess
            import kto
            cel = kto.MASHINY['router'].ssh
            r = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', cel, f'cat {PROPUSK} 2>/dev/null; echo @@@OKNA; cat {OKNA_YAML} 2>/dev/null'],
                               capture_output=True, text=True, timeout=20)
            if r.returncode == 0 and '@@@OKNA' in r.stdout:
                a, b = r.stdout.split('@@@OKNA', 1)
                v = (propuskaemye_iz_teksta(a), okna_yaml_iz_teksta(b) if b.strip() else None)
        except Exception:      # noqa: BLE001  # нет связи с router — как до правки: ничего не гасим
            pass
    _propusk_kesh.update(t=t, v=v, kl=kl)
    return v


def sostoyanie_pinkov():
    try:
        return json.load(open(os.path.expanduser(STATE), encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def zapisat_pinki(d):
    put = os.path.expanduser(STATE)
    try:
        os.makedirs(os.path.dirname(put), exist_ok=True)
        json.dump(d, open(put, 'w', encoding='utf-8'), ensure_ascii=False)
    except OSError:
        pass


def razoslat(spisok, ved, zapusk, teper, povtor_min=POVTOR_MIN, sost=None, hod=None, dop=''):
    """Строки ведущим по списку простоев. zapusk(машина, команда, вход) → код. Не чаще раза в povtor_min мин на окно. → [(строка простоя, адресат, итог)]."""
    sost = sostoyanie_pinkov() if sost is None else sost
    itogi = []
    for s in spisok:
        adr = adresat(s, ved, hod)
        if not adr:
            itogi.append((s, None, 'ведущий не определён'))
            continue
        kluch = f'{s["mashina"]} {s["okno"]}'
        if teper - sost.get(kluch, 0) < povtor_min * 60:
            itogi.append((s, adr, 'недавно пинали'))
            continue
        rc = zapusk(adr[1], komanda_pinka(adr[2], tekst_pinka(s, adr) + dop, zanyato_ok=True), '')
        if rc == 0:
            sost[kluch] = teper
        itogi.append((s, adr, 'отправлено' if rc == 0 else f'не дошло (код {rc})'))
    zapisat_pinki(sost)
    return itogi


def prichina(s):
    """Почему окно стоит — для строки ведущему и директору."""
    if OTVET.search(s['last']):
        return f'ждёт ответа на вопрос — «{s["last"]}»'
    if s.get('zhdet_s'):
        return f'ждёт ввода, строки «done» нет (после сжатия контекста?) — последняя строка: «{s["last"]}»'
    if s.get('shell_mertv'):
        return f'в подвале «shell», но он мёртв ({s["shell_mertv"]}); сдал, новой задачи нет — последняя строка: «{s["last"]}»'
    if s.get('fon_srok') is not None and s['fon_srok'] <= 0:
        return f'фоновая работа: срок вышел {-s["fon_srok"]} мин назад, прогон завис или не записал итог'
    return f'сдал, новой задачи нет — последняя строка: «{s["last"]}»'


def sbros_lestnicy(stroki, sost):
    """Окно снова не в простое — лестница для него начнётся заново."""
    for s in stroki:
        if s['vid'] != 'prostoj':
            sost.pop(f'lest {s["mashina"]} {s["okno"]}', None)


def zhdet_v_prostoj(stroki, sost, teper):
    """Z180-n33 1ц (r14, a3/a4/a5w1 04:02–05:00): после авто-сжатия контекста строки «done ЧЧ:ММ» в окне нет — окно было zhdet («время неизвестно»): ни фон, ни лестница, ❗ без минут по 12 прогонов.
    Теперь такое окно — простой: минуты от ПЕРВОГО вида (ключ «zh <машина> <окно>» в состоянии), смена экрана — начинается заново, как у остальных. Лестница 6/12/20 и защиты пинка те же (код 5/6 — занято/набран текст).
    Окно не в zhdet (работает, есть done…) — ключ сбрасывается. → число окон, ставших простоем."""
    n = 0
    for s in stroki:
        k = f'zh {s["mashina"]} {s["okno"]}'
        if s['vid'] != 'zhdet':
            if s['vid'] != 'prostoj' or not s.get('zhdet_s'):
                sost.pop(k, None)
            continue
        z = sost.get(k)
        sig = s.get('ekran') or 'bez-ekrana'      # экран из одних монитор/background-строк даёт ekran=None (r14: 0 из 82) — подпись-заглушка, смена на настоящий экран сбросит счёт
        if not (isinstance(z, dict) and z.get('sig') == sig and z.get('t')):
            z = {'t': teper, 'sig': sig}
            sost[k] = z
        s['vid'], s['minuty'], s['zhdet_s'] = 'prostoj', int((teper - z['t']) // 60), True
        n += 1
    return n


def primenit_zhdet(stroki, teper, zapis=True):
    """zhdet_v_prostoj по состоянию обхода; записывает состояние только при zapis и только если ключи «zh …» изменились. → число окон, ставших простоем."""
    sost = sostoyanie_pinkov()
    do = json.dumps({k: v for k, v in sost.items() if k.startswith('zh ')}, sort_keys=True)
    n = zhdet_v_prostoj(stroki, sost, teper)
    if zapis and do != json.dumps({k: v for k, v in sost.items() if k.startswith('zh ')}, sort_keys=True):
        zapisat_pinki(sost)
    return n


def lestnica(stroki, ved, hod, zapusk, teper, sost, est_rezultat=None):
    """Z180-n33: простой окна — лестница. 6 мин — само окно (если готово принять ввод); 12 мин — ведущему с причиной; 20 мин — ❗ директору (строка в ХОД).
    Вопрос, ждущий ответа, — ведущему уже с 10 мин, окну — «возьми другое». Каждая ступень — один раз за простой; пинок окну — не чаще раза в 15 мин и между простоями.
    est_rezultat(s, t0) → был ли у окна ход в очереди после t0 (Z180-ochered-s15): нет — пинок повторяется через POVTOR_BEZ_REZULTATA_MIN мин (до POVTOR_BEZ_REZULTATA_MAKS раз); None — повтора нет.
    Минуты простоя — свои (с момента, когда мы увидели простой; первый раз — по «done»): экран изменился между обходами — окно работало, простой начался заново.
    → [dict(s, okno, ved, dir, min)]."""
    rows = []
    def _prodolzhaetsya(s):
        zz = sost.get(f'lest {s["mashina"]} {s["okno"]}')
        return bool(s.get('ekran') and isinstance(zz, dict) and zz.get('sig') == s['ekran'])
    kand = [s for s in stroki if s['vid'] == 'prostoj' and s['minuty'] is not None and (s['minuty'] >= LEST_OKNU or _prodolzhaetsya(s))]
    for s in kand:
        k = f'lest {s["mashina"]} {s["okno"]}'
        zap = dict(sost.get(k)) if isinstance(sost.get(k), dict) else {}
        sig = s.get('ekran')
        if zap and sig and zap.get('sig') and zap['sig'] != sig:      # экран изменился — между обходами окно работало: простой с нуля
            # …но если «done» свежее прошлого замера (работа кончилась после него), простой идёт с этого «done», а не с нуля: иначе окно, которое в таблице стоит 10 мин,
            # в лестнице получало 0 и ступени сдвигались на те же 10 мин (круг 02:15 30.12: c2 и c5; подпись в состоянии осталась от прошлого простоя)
            posle_zamera = bool(zap.get('t')) and s['minuty'] * 60 <= teper - zap['t'] + 60      # «done» не старее прошлого замера (с запасом минуты — done знаем по минутам: r14 Н1, ответ в ту же/следующую минуту)
            zap = {'r1_t': zap.get('r1_t', 0), 'ep_t': teper - s['minuty'] * 60 if posle_zamera else teper}
        elif zap and s['minuty'] < zap.get('m', 0) - 2 and not (sig and zap.get('sig') == sig):      # «done» свежее, а экран тот же — был только отклик монитора: простой идёт                # «done» стал свежее — то же самое
            zap = {'r1_t': zap.get('r1_t', 0), 'ep_t': teper - s['minuty'] * 60}
        if 'ep_t' not in zap:
            zap['ep_t'] = teper - s['minuty'] * 60
        svoi = int((teper - zap['ep_t']) // 60)
        mins = svoi if (sig and zap.get('sig') == sig and s['minuty'] < zap.get('m', 0) - 2) else min(s['minuty'], svoi)
        vopros = bool(OTVET.search(s['last']))
        row = dict(s=s, okno=None, ved=None, dir=None, min=mins)
        if mins >= LEST_OKNU and 'r1' not in zap and teper - zap.get('r1_t', 0) >= PINOK_MIN * 60:
            rc = zapusk(s['mashina'], komanda_pinka(s['okno'], tekst_pinka_okna(s['okno'], ved, vopros, mins)), '')
            if rc == 0:
                zap['r1'] = zap['r1_t'] = teper
                zap['r1_n'] = 1
            row['okno'] = 'отправлено' if rc == 0 else f'не отправлено: {ITOG_KOD.get(rc, f"код {rc}")}'
        elif (est_rezultat and 'r1' in zap and mins >= LEST_OKNU and zap.get('r1_n', 1) < POVTOR_BEZ_REZULTATA_MAKS
              and teper - zap.get('r1_t', 0) >= POVTOR_BEZ_REZULTATA_MIN * 60 and not est_rezultat(s, zap.get('r1_t', 0))):
            rc = zapusk(s['mashina'], komanda_pinka(s['okno'], tekst_pinka_okna(s['okno'], ved, vopros, mins)), '')
            if rc == 0:
                zap['r1_t'] = teper
                zap['r1_n'] = zap.get('r1_n', 1) + 1
            row['okno'] = (f'повтор {zap.get("r1_n", 1)}: нет результата очереди · ' + ('отправлено' if rc == 0 else f'не отправлено: {ITOG_KOD.get(rc, f"код {rc}")}'))
        if 'r2' not in zap and mins >= (VOPROS_MIN if vopros else LEST_VEDUSHCHEMU):
            adr = adresat(s, ved, hod)
            if adr and adr[1] == s['mashina'] and adr[2] == s['okno']:
                zap['r2'] = teper      # окно само ведущее — ему уже написали
                zap['r2_itog'] = 'окно само ведущее'
            else:
                dop = f' Причина: {prichina(s)}.' + (' Ответь рабочему или спроси Астру (astra-napravlenie.sh) — рабочий пока берёт другое дело.' if vopros else '')
                r = razoslat([s], ved, zapusk, teper, sost=sost, hod=hod, dop=dop)[0]
                if r[2] == 'отправлено':      # «недавно пинали», «не дошло» и «ведущий не определён» ступень не закрывают — следующий обход попробует снова (сообщений при этом нет)
                    zap['r2'] = teper
                    zap['r2_itog'] = r[2]
                elif r[2] == 'ведущий не определён':
                    zap['r2_itog'] = r[2]
                row['ved'] = (f'№{r[1][0]}: ' if r[1] else '') + r[2]
            row['ved'] = row['ved'] or zap.get('r2_itog')
        if mins >= LEST_DIREKTORU:
            adr = adresat(s, ved, hod)
            row['dir'] = (f'❗ окно {s["mashina"]} {s["okno"]}' + (f' ({s["z"]})' if s['z'] else '') + f' стоит {mins} мин, ступени пройдены (окну: {("да" if "r1" in zap else "нет")}, '
                          f'ведущему{" №" + adr[0] if adr else " — не определён"}: {zap.get("r2_itog") or "нет"}); причина: {prichina(s)}')
        zap['m'] = s['minuty']
        zap['sig'] = sig
        zap['t'] = teper
        sost[k] = zap
        rows.append(row)
    return rows


def rezultat_ocheredi_fn():
    """Z180-ochered-s15: → функция (s, t0) → True, если у окна s после t0 есть запись очереди vzyata/sdana/zhdet/shag (результат очереди есть); сбой чтения — True (не повторяем вслепую).
    Очередь живёт на router: обход запущен не там или базы нет — None (повтора пинка нет, как раньше)."""
    try:
        import ochered_rabochih as Q
        if not Q.dostupna():
            return None
        c = Q.otkryt_chtenie()
    except Exception:      # noqa: BLE001
        return None

    def est(s, t0):
        try:
            return c.execute("SELECT 1 FROM sobytiya WHERE kto=? AND t>=? AND dejstvie IN ('vzyata','sdana','zhdet','shag') LIMIT 1", (Q.kto_norm(korotkoe(s['okno'])), int(t0))).fetchone() is not None
        except Exception:      # noqa: BLE001
            return True
    return est


def zavisshie_hooki(stroki, zapusk, zapusk_vyvod, sost, teper):
    """Окна с зависшим хуком (vid 'hook'): Esc окну — не чаще раза в HOOK_RAZ_MIN мин (и только пока хук висит); директору — одна строка в час на окно с процессами под окном.
    Ведущему не пишем: рабочий не виноват и не простаивает по своей воле. → [dict(s, esc, kl, dir)]."""
    rows = []
    for s in stroki:
        if s['vid'] != 'hook':
            continue
        k = f'hook {s["mashina"]} {s["okno"]}'
        esc = 'уже нажимали'
        diag = ''
        if teper - float(sost.get(k, 0) or 0) >= HOOK_RAZ_MIN * 60:
            rc = zapusk(s['mashina'], komanda_esc(s['okno']), '')
            esc = 'Esc нажат' if rc == 0 else f'Esc не нажат: {ITOG_KOD.get(rc, f"код {rc}")}' if rc != 5 else 'Esc не нужен: хук уже не висит'
            if rc == 0:
                sost[k] = teper
            try:
                rc2, out = zapusk_vyvod(s['mashina'], komanda_diag(s['okno']), '')
                diag = ' | '.join(x.strip() for x in (out or '').splitlines() if x.strip())[:300] if rc2 == 0 else ''
            except Exception:      # noqa: BLE001
                diag = ''
        z = f' ({s["z"]})' if s.get('z') else ''
        rows.append(dict(s=s, esc=esc, kl=f'dir hook {s["mashina"]} {s["okno"]}',
                         dir=f'❗ окно {s["mashina"]} {s["okno"]}{z}: хук «{s.get("hook") or "Stop"}» висит {s["minuty"]} мин (спиннер идёт, хода нет) — {esc}; под окном: {diag or "ничего не нашёл"}; список процессов выше, подробности — ХОД'))
    return rows


def kopii_git(zapusk_vyvod):
    """Сколько копий git создано в ~/remlab-wt на pakardev за последний час; не ответил — None."""
    try:
        rc, out = zapusk_vyvod('pakardev', KOPII_CMD, '')
        return int((out or '').strip().splitlines()[-1]) if rc == 0 else None
    except (OSError, ValueError, IndexError):
        return None


def mesto_tmp_stroki(zapusk_vyvod, sost=None, teper=None):
    """Z180-ochered-s12: /tmp pakardev занят больше порога → [(ключ, строка директору)] со списком «чьё» (mesto_tmp_storozh); только чтение; сбой — пусто, обход не падает.
    sost/teper — строку писали меньше 30 мин назад: pakardev не опрашиваем вовсе (du по /tmp не каждые 5 мин)."""
    try:
        import mesto_tmp_storozh
        return mesto_tmp_storozh.stroki_direktoru(zapusk_vyvod, sost=sost, teper=teper)
    except Exception:  # noqa: BLE001
        return []


def pomehi_stroki(stroki, du, kopii):
    """Общая помеха — ОДНА строка директору на причину и машину со списком окон, без ожидания 20 мин: нет места (n32), ждут пароль sudo, много копий git. → [(ключ, строка)]."""
    out = []
    for ms in mesto_stroki(stroki, du):
        mm = re.search(r'МЕСТО (\S+?):', ms)
        out.append((f'dir mesto {mm.group(1) if mm else "?"} ' + ('du' if ' МБ ' in ms else 'okna'), ms))
    for m in MASHINY:
        okna = sorted(s['okno'].split(':', 1)[-1] for s in stroki if s['mashina'] == m and s['vid'] == 'sudo')
        if okna:
            out.append((f'dir sudo {m}', f'❗ ПОМЕХА {m}: в окнах {len(okna)} шт. ({", ".join(okna)}) ждут пароль sudo — рабочим sudo нельзя; нужно слово директора или снять запрос'))
    if kopii is not None and kopii > KOPII_PORIG:
        out.append(('dir kopii', f'❗ pakardev: за последний час создано копий git в ~/remlab-wt: {kopii} (больше {KOPII_PORIG}) — по ~256 МБ каждая, это диск; '
                                 f'одна своя копия на окно, влитые и чистые убирать git worktree remove'))
    return out


BEZ_VYDACHI_MIN = 15        # окно стоит дольше 15 мин и ведущий не написал «ВЫДАЧА» про него в ХОД — директору (владелец TG 928, директор 30.12 07:18)
MERA_DIR_RAZ_MIN = 30        # Z180-ochered-s9: ❗ про меру «система работает» — не чаще раза в 30 мин
BEZ_VYDACHI_RAZ_MIN = 15    # одна строка-список на круг, повтор того же ключа — не чаще раза в 15 мин
HOD_VREMYA = re.compile(r'^\[?(?:(?:[A-Z][a-z]{2}\s+)?\d{1,2}\.\d{1,2}\s+)?(\d{1,2}):(\d{2})\]?')      # «[06:52] …», «06:52 …», «Wed 30.12 05:00 …»


def minuta_londona(teper):
    """Минута суток по Лондону (так ставит метки hod-zapis)."""
    from zoneinfo import ZoneInfo
    d = datetime.datetime.fromtimestamp(teper, ZoneInfo('Europe/London'))
    return d.hour * 60 + d.minute


def bez_vydachi(stroki, hod_tekst, ved, hod, teper, porog=BEZ_VYDACHI_MIN, pustye=(), vydany=(), bez_otveta=(), propusk=(), karta=None):
    """Z180-n36 (директор 30.12): окна, стоящие дольше porog мин, про которые с начала простоя в ХОД нет строки с «ВЫДАЧА» и названием окна → ОДНА строка директору со списком
    по ведущим (не по окну); у направления, где очередь задач пуста (pustye), — пометка «очередь пуста» (Z180-n36, пункт 3). Окна самих ведущих не в счёт (они раздают, им не раздают). ХОД недоступен (пусто) — молчим: не знаем. → (ключ, строка) | None."""
    if not hod_tekst:
        return None
    okna_ved = {(m, ok) for m, ok in ved.values()}
    kand = [s for s in stroki if s['vid'] == 'prostoj' and s['minuty'] is not None and (s['minuty'] > porog or f'{s["mashina"]} {s["okno"]}' in bez_otveta) and (s['mashina'], s['okno']) not in okna_ved
            and f'{s["mashina"]} {s["okno"]}' not in vydany and not okno_v_propuske(s['mashina'], s['okno'], propusk, karta, okna_ved)]      # Z180-ochered-s49: окна машин из pinok-propusk.txt (кроме ведущих) не считаем; vydany — окна, которым ВЫДАЧА ушла в этом круге (ХОД читали до неё); bez_otveta (Z180-ochered-s8) — выдача ≥10 мин назад, окно не ответило: строка ВЫДАЧА его не оправдывает
    if not kand:
        return None
    seichas = minuta_londona(teper)
    vydachi = []
    for ln in hod_tekst.splitlines():
        if 'ВЫДАЧА' in ln:
            m = HOD_VREMYA.match(ln.strip())
            if m:
                vydachi.append((int(m.group(1)) * 60 + int(m.group(2)), ln))
    bez = []
    for s in kand:
        if zhdu_do(hod_tekst, korotkoe(s['okno']), teper):      # окно честно написало «ЖДУ … до ЧЧ:ММ» — не стоит «без выдачи», а ждёт
            continue
        rx = re.compile(r'(?<![\w-])' + re.escape(korotkoe(s['okno'])) + r'(?![\w-])')
        if f'{s["mashina"]} {s["okno"]}' in bez_otveta:
            bez.append(dict(s, bez_otveta=True))      # ВЫДАЧА была, но «приступил» нет — это не «выдано», а выдача впустую
        elif not any((seichas - t) % 1440 <= s['minuty'] + 2 and rx.search(ln) for t, ln in vydachi):
            bez.append(s)
    if not bez:
        return None
    po_ved = {}
    for s in sorted(bez, key=lambda x: -x['minuty']):
        a = adresat(s, ved, hod)
        po_ved.setdefault(f'№{a[0]}' if a else 'ведущий не определён', []).append(f'{korotkoe(s["okno"])} {s["minuty"]} мин' + (' (окно не ответило на выдачу)' if s.get('bez_otveta') else ''))      # слова «ВЫДАЧА» рядом с именем окна тут быть не должно: bez_vydachi прочтёт свою же строку из ХОД как выдачу
    spisok = '; '.join(f'{k}' + (' (очередь пуста)' if k[1:] in {str(p) for p in pustye} else '') + ': ' + ', '.join(v) for k, v in sorted(po_ved.items()))
    return ('dir bez-vydachi', f'❗ {len(bez)} окон стоят дольше {porog} мин без ВЫДАЧИ в ХОД — {spisok}; ведущие не раздают: дайте задачи из плана или погасите окна')


VYDACHA_MIN = 10          # простой ≥10 мин и про окно нет ВЫДАЧА/ВЗЯЛ в ХОД → сторож сам выдаёт верхнюю готовую задачу очереди направления окна (владелец TG 932 «кодом все пинаться должно»)
VYDACHA_SRC = ('sil',)     # источники направления окна, по которым можно выдавать: шапка в панели сейчас
VYDACHA_HOD_MIN = 15      # «про окно в ХОД» — за последние 15 мин
VYDACHA_PAUZA_VZYATA_MIN = 60      # Z180-f2-pauza-vzyata: отказ «у окна уже взята Zn» — окну пауза 60 мин и строка отказа один раз (a5w2: шумело каждый круг)
VYDACHA_OKNU_MIN = 15     # одному окну не чаще раза в 15 мин (при неудаче — повтор через 5)
VYDACHA_VKL = '~/.local/state/remlab/vydacha-napr.txt'      # номера направлений через пробел или «all»; нет файла — сухо (печатает «выдал бы», ничего не берёт и не шлёт). Включает директор своим словом


def vydacha_vkl(put=None):
    """→ множество строк-направлений ('1', …) или {'all'}; None — файла нет (сухо)."""
    try:
        with open(os.path.expanduser(put or VYDACHA_VKL), encoding='utf-8') as f:
            return set(re.findall(r'\b(all|[1-7])\b', f.read()))
    except OSError:
        return None


HOD_SDAL = re.compile(r'\b(?:СДАЛ[АИ]?|СДАН[АОЫ]?|ГОТОВО)\b', re.I)      # окно сообщило, что сдало
HOD_Z = re.compile(r'\bZ\d+[\w-]*', re.I)


VYDACHA_OTVET_MIN = 10      # Z180-ochered-s8: выдача обходом без ответа окна (ни шага/«жду»/сдачи в очереди, ни своей строки в ХОД) ≥10 мин — окно считается простаивающим, а не «занятым»


def posledn_sdacha_okna(c, kto, teper, minut=VYDACHA_HOD_MIN):
    """Z180-ochered-s8: время (epoch) последней СДАЧИ задачи окном kto за последние minut мин (событие «sdana» в очереди) или None. Ничего не пишет; сбой чтения — None (держим как раньше)."""
    if c is None:
        return None
    try:
        import ochered_rabochih as Q
        for r in c.execute("SELECT t, kto FROM sobytiya WHERE dejstvie='sdana' AND t>=? ORDER BY id DESC", (int(teper) - minut * 60,)):
            if Q.kto_norm(r['kto']) == Q.kto_norm(kto):
                return int(r['t'])
    except Exception:      # noqa: BLE001
        return None
    return None


def vydacha_derzhit(sost, k, kto, hod_tekst, teper, c=None):
    """Z180-ochered-s8 (дыра 6): рано ли ещё выдавать окну. Замок «не чаще раза в VYDACHA_OKNU_MIN» (sost[k]) и 15-минутное «про окно в ХОД» (hod_pro_okno) НЕ действуют после БЫСТРОЙ СДАЧИ:
    окно сдало задачу (sdana в очереди) позже выдачи — оно свободно, держать его незачем. Строки ХОД «ВЗЯЛ/ВЫДАЧА» старше этой сдачи не считаются, новые — считаются. → True — не трогать."""
    t_vyd = float(sost.get(k, 0) or 0)
    t_sd = posledn_sdacha_okna(c, kto, teper)
    zamok = teper - t_vyd < VYDACHA_OKNU_MIN * 60 and not (t_sd is not None and t_sd >= t_vyd)
    if zamok:
        return True
    ne_ranshe = None if t_sd is None else (teper - t_sd) / 60.0
    return hod_pro_okno(hod_tekst, kto, teper, ne_ranshe_min=ne_ranshe)


def okno_pisalo_posle(hod_tekst, kto, teper, minut):
    """Есть ли в ХОД за последние minut мин строка, автор которой — окно kto (признак «приступил»: ВЗЯЛ, ЖДУ, шаг, вопрос — любая своя строка)."""
    seichas = minuta_londona(teper)
    for ln in (hod_tekst or '').splitlines():
        m = HOD_VREMYA.match(ln.strip())
        if not m or (seichas - (int(m.group(1)) * 60 + int(m.group(2)))) % 1440 > minut:
            continue
        avtor = RE_AVTOR_HOD.match(ln.strip()[m.end():])
        if avtor and avtor.group(1).lower() == kto.lower():
            return True
    return False


def vydachi_bez_otveta(c, Q, hod_tekst, teper, minut=VYDACHA_OTVET_MIN):
    """Z180-ochered-s8 (дыры 3, 5): → {kto: [dict(z, napr, minut)]} — задачи, ВЗЯТЫЕ ОБХОДОМ (метка выдачи) за окном, у которых последнее событие — эта выдача старше minut мин, и окно за это время
    не написало в ХОД ни строки (нет «приступил»). Такое окно — не «занято», а простаивает: вызывающие считают его в простоях и мере, директору — в списке «без выдачи». Очередь только читаем; сбой — {}."""
    out = {}
    if c is None or Q is None:
        return out
    try:
        for r in c.execute("SELECT z, napr, ispolnitel FROM zadachi WHERE sost='vzyata' AND COALESCE(zhdet_prichina,'')='' ORDER BY id"):
            kto = Q.kto_norm(r['ispolnitel'])
            ev = c.execute("SELECT t, kto, dejstvie, tekst FROM sobytiya WHERE z=? ORDER BY id DESC LIMIT 1", (r['z'],)).fetchone()
            if not ev or ev['dejstvie'] != 'vzyata' or (ev['tekst'] or '') != Q.METKA_VYDACHA or Q.kto_norm(ev['kto']) != kto:
                continue
            prosh = (int(teper) - int(ev['t'])) // 60
            if prosh < minut or okno_pisalo_posle(hod_tekst, kto, teper, min(prosh + 1, 24 * 60 - 1)):
                continue
            out.setdefault(kto, []).append(dict(z=r['z'], napr=int(r['napr']), minut=int(prosh)))
    except Exception:      # noqa: BLE001
        return {}
    return out


def okna_bez_otveta(stroki, hod_tekst, teper):
    """Z180-ochered-s8: {«машина окно»} простаивающих окон, которым обход выдал задачу ≥VYDACHA_OTVET_MIN мин назад, а они не ответили (см. vydachi_bez_otveta). Очередь только на чтение;
    не router / очередь не открылась / сбой — пусто (тревога по-старому)."""
    try:
        import ochered_rabochih as Q
        if not Q.dostupna() or not hod_tekst:
            return set()
        po = vydachi_bez_otveta(Q.otkryt_chtenie(), Q, hod_tekst, teper)
        return {f'{s["mashina"]} {s["okno"]}' for s in stroki if s.get('vid') == 'prostoj' and Q.kto_norm(korotkoe(s['okno'])) in po}
    except Exception:      # noqa: BLE001
        return set()


def hod_pro_okno(hod_tekst, imya, teper, minut=VYDACHA_HOD_MIN, ne_ranshe_min=None):
    """Есть ли в ХОД за последние minut мин строка с «ВЫДАЧА» или «ВЗЯЛ» и именем окна (целым словом).
    Z180-f2 (ретро выдачи 09:23–10:25: 12 кругов простоя из 57 подавлены зря): строка ВЗЯЛ/ВЫДАЧА больше не держит окно, если ПОСЛЕ неё само окно (автор строки)
    написало СДАЛ/СДАНО/СДАН/ГОТОВО про ту же Z (в строке ВЗЯЛ нет Z — про любую); ВЗЯЛ другой Z и СДАЛ без Z или с другой Z — держат, как раньше."""
    seichas = minuta_londona(teper)
    rx = re.compile(r'(?<![\w-])' + re.escape(imya) + r'(?![\w-])')
    aktivnye = []      # по строке ВЗЯЛ/ВЫДАЧА: множество её Z (пустое — «про любую»)
    for ln in (hod_tekst or '').splitlines():
        m = HOD_VREMYA.match(ln.strip())
        if not m or (seichas - (int(m.group(1)) * 60 + int(m.group(2)))) % 1440 > minut:
            continue
        if ne_ranshe_min is not None and (seichas - (int(m.group(1)) * 60 + int(m.group(2)))) % 1440 > ne_ranshe_min + 1:
            continue      # строка старше быстрой сдачи окна (Z180-ochered-s8) — окно с тех пор свободно
        up = ln.upper()
        if ('ВЫДАЧА' in up or 'ВЗЯЛ' in up) and rx.search(ln):
            aktivnye.append({z.upper() for z in HOD_Z.findall(ln)})
            continue
        tek = ln.strip()[m.end():]
        avtor = RE_AVTOR_HOD.match(tek)
        if aktivnye and avtor and avtor.group(1).lower() == imya.lower() and HOD_SDAL.search(tek):
            zs = {z.upper() for z in HOD_Z.findall(tek)}
            aktivnye = [a for a in aktivnye if not (a and zs & a) and a]
    return bool(aktivnye)


ZHDU_SROK = re.compile(r'\bдо\s+(?:\d{1,2}\.\d{1,2}\s+)?(\d{1,2}):(\d{2})[\s.;)]*$', re.I)      # только «до ЧЧ:ММ» В КОНЦЕ строки (не «срок», не из середины текста: «срок 09:00» чужой приёмки — не ожидание)
ZHDU_POTOLOK_MIN = 180      # ждём не дольше 3 ч от самой строки: забытая «ЖДУ … до 23:00» выдачу на сутки не глушит


def zhdu_do(hod_tekst, imya, teper, potolok=ZHDU_POTOLOK_MIN):
    """Z180-n33ф2: окно ждёт слот/кнопку/влив — выдавать не надо. Его ПОСЛЕДНЯЯ строка в ХОД «ЖДУ <что> · до ЧЧ:ММ» (окно — автор строки) ещё не истекла (не дольше potolok мин от строки).
    Нет срока, срок в прошлом (дальше 12 ч вперёд — вчерашний), СДАЛ/СДАН/ГОТОВО/ЗАКРЫТ/ОТКАЗ/ОСВОБОДИЛ про ту же Z — не ждёт; полночь учтена. «ВЗЯЛ … срок» — не ожидание (его держит hod_pro_okно 15 мин)."""
    seichas = minuta_londona(teper)
    zhd = None      # (ждёт ли ещё, Z строки)
    for ln in (hod_tekst or '').splitlines():
        m = HOD_VREMYA.match(ln.strip())
        if not m:
            continue
        tek = ln.strip()[m.end():]
        avtor = RE_AVTOR_HOD.match(tek)
        if not (avtor and avtor.group(1).lower() == imya.lower()):
            continue
        t = int(m.group(1)) * 60 + int(m.group(2))
        if re.search(r'\bЖДУ\b', tek, re.I):
            sroki = [o for o in ((int(a) * 60 + int(b) - t) % 1440 for a, b in ZHDU_SROK.findall(tek)) if 0 < o <= 720]
            z = re.search(r'\bЖДУ\b.*?\b(Z\d+[\w-]*)', tek, re.I)
            zhd = (min(max(sroki), potolok) - (seichas - t) % 1440 > 0, z.group(1) if z else '') if sroki else None
        elif zhd and re.search(r'СДАЛ|СДАН|ГОТОВО|ЗАКРЫТ|ОТКАЗ|ОСВОБОДИЛ', tek) and (not zhd[1] or zhd[1] in tek):
            zhd = None
    return bool(zhd and zhd[0])


def tekst_vydachi(s, z):
    """Строка в окно: первая часть — как требует бриф рабочему («[рабочий W машина] Z… · …»), потом указатель задачи и как сдать. Одна строка (Enter один раз)."""
    kto = korotkoe(s['okno'])
    odna = lambda x: ' '.join(str(x or '').split())[:400]      # перевод строки в тексте задачи ушёл бы в окно несколькими сообщениями (r14, п.6)
    return (f'[рабочий {kto} {s["mashina"]}] {z["z"]} · {odna(z.get("tekst")) or "бриф у ведущего направления " + str(z["napr"])}'
            + (f' · срок {odna(z["srok"])}' if z.get('srok') else '') + (f' · возвращена: {odna(z["vozvrat"])}' if z.get('vozvrat') else '')
            + f' · выдано обходом из очереди направления {z["napr"]} (владелец TG 932). Сдача: ssh -o BatchMode=yes common@192.168.0.195 /home/common/.local/bin/ochered-rabochih '
              f'sdat {z["z"]} --kto {kto} --dalshe --napr {z["napr"]} "что сделано" (сдаёт и сразу берёт следующую; последнюю строку вывода «строка в ХОД: …» впиши в ХОД: Z взята / очередь пуста / отказ); '
              f'шаг — shag; жду приёмки — не стой (sdat --dalshe уже взяла следующую; иначе vzyat --kto {kto} --napr {z["napr"]}).')


VYDACHA_ISTORIYA_CHAS = 24        # Z421: собственная работа окна в очереди за сутки — признак направления
VYDACHA_HOD_CHAS = 4              # Z421 (r14 п.2): «последняя ВЫДАЧА окну в ХОД» старше 4 ч адресом не служит
VYDACHA_SPOR_MIN = 30             # Z421: «спор направления» в ХОД про одно окно — не чаще раза в 30 мин


def istoriya_napr(c, kto, teper, Q, chasov=VYDACHA_ISTORIYA_CHAS):
    """Z421: направление последней задачи очереди, которую это окно брало или сдавало за chasov ч (не освобождённой потом). Нет записей или очередь недоступна — None."""
    try:
        r = c.execute("SELECT e.napr FROM sobytiya e WHERE e.kto=? AND e.dejstvie IN ('vzyata','sdana') AND e.napr IS NOT NULL AND e.t>? "
                      "AND NOT EXISTS (SELECT 1 FROM sobytiya o WHERE o.z=e.z AND o.dejstvie='osvobozhdena' AND o.id>e.id) ORDER BY e.t DESC, e.id DESC LIMIT 1",
                      (Q.kto_norm(kto), int(teper) - int(chasov * 3600))).fetchone()
    except Exception:      # noqa: BLE001
        return None
    return str(r[0]) if r and r[0] is not None else None


def vydacha_v_hod(hod_tekst, kto, ved, teper, chasov=VYDACHA_HOD_CHAS):
    """Z421 (r14 п.2): направление ПОСЛЕДНЕЙ строки ХОД «ВЫДАЧА <окно>…» (имя целым словом, не старше chasov ч): «из очереди направления N» (строка обхода) или — у ручной
    строки ведущего «[ЧЧ:ММ] c2 → …: ВЫДАЧА a11 …» — направление её автора-ведущего. №K из середины текста не берём; последняя строка решает: старую не ищем. Нет — None."""
    seichas = minuta_londona(teper)
    rx = re.compile(r'ВЫДАЧА\s+' + re.escape(kto) + r'(?![\w-])')
    last = None
    for ln in (hod_tekst or '').splitlines():
        ln = ln.strip()
        m = HOD_VREMYA.match(ln)
        if not m:
            continue
        tek = ln[m.end():]
        if rx.search(tek):
            last = ((seichas - (int(m.group(1)) * 60 + int(m.group(2)))) % 1440, tek)
    if last is None or last[0] > chasov * 60:
        return None
    if not re.search(r'ВЫДАЧА\s+' + re.escape(kto) + r'(?![\w-])\W{0,3}Z\d', last[1]):      # r14: последняя строка без Z (итог, «стоял 20 мин») — адреса нет, и старую не ищем
        return None
    mm = re.search(r'направления\s+([1-7])\b', last[1])
    if mm:
        return mm.group(1)
    av = RE_AVTOR_HOD.match(last[1])
    if av:
        for n, (_, ok) in ved.items():
            if korotkoe(ok) == av.group(1).lower():
                return str(n)
    return None


def svoya_stroka_hod(hod_tekst, kto, ved):
    """Z421: направление из ПОСЛЕДНЕЙ собственной строки окна в ХОД «[ЧЧ:ММ] <окно> → c1 №4, c5, директору …»: явная пара «<ведущий> №K», где окно ведущего номера K — это его же ведущий.
    Если в строке пары называют разные направления или пар нет — None."""
    rx = re.compile(r'^\[\d\d:\d\d\]\s+' + re.escape(kto) + r'(?:\s+№\s*[1-7])?\s*→\s*(.*)$')
    last = None
    for ln in (hod_tekst or '').splitlines():
        m = rx.match(ln.strip())
        if m:
            last = m.group(1)
    if last is None:
        return None
    nums = set()
    for imya, n in re.findall(r'(?<![\w-])([a-z]+\d+)\s*№\s*([1-7])\b', last):
        if n in ved and korotkoe(ved[n][1]) == imya:
            nums.add(n)
    return nums.pop() if len(nums) == 1 else None


def napravlenie_vydachi(s, ved, hod, hod_tekst, kto, c, teper, Q):
    """Z421 (владелец ❓542, TG 1025): направление окна для ВЫДАЧИ задачи из очереди. Шапка в панели («[рабочий … №K от aM]», помощник aNwK) решает сразу; иначе:
    СВОИ признаки — история очереди окна за сутки (vzyata/sdana, не освобождённая) и его последняя «ВЫДАЧА» в ХОД; решают, если не спорят друг с другом (по ним окно реально работало);
    слабые — ХОД (hod), запомненное (kesh), реестр Z (sl): без своих признаков решают, если ≥2 согласны или запомнено из шапки; один слабый — не выдаём; спор — не выдаём.
    → (N | None, источник, пояснение): N=None и источник 'spor' — спор (в ХОД ведущим), 'slabyj' — один слабый признак, 'net' — признаков нет."""
    v = {str(k): x for k, x in ved.items()}
    adr, src = adresat_src(s, ved, hod)
    if adr and src == 'sil':
        return str(adr[0]), 'sil', ''
    svoi = {}
    n = istoriya_napr(c, kto, teper, Q)
    if n:
        svoi['очередь'] = n
    n = vydacha_v_hod(hod_tekst, kto, v, teper)
    if n:
        svoi['строка ХОД'] = n
    kn = str(s.get('kesh') or '')
    if kn in v and s.get('kesh_src') == 'sil':
        svoi['шапка-память'] = kn
    if svoi:
        raznye = sorted(set(svoi.values()))
        if len(raznye) > 1:
            return None, 'spor', 'свои признаки спорят: ' + ', '.join(f'{k} №{x}' for k, x in svoi.items())
        return raznye[0], 'история', ', '.join(f'{k} №{x}' for k, x in svoi.items())
    sl = {}
    hn = str((hod or {}).get(kto) or '')
    if hn in v:
        sl['ХОД'] = hn
    sv = svoya_stroka_hod(hod_tekst, kto, v)      # та же строка уже в hod: в согласие НЕ считаем, только как противоречие
    rn = str(s.get('napravlenie') or '')
    if rn in v:
        sl['реестр'] = rn
    if not sl:
        return None, 'net', ''
    spor = dict(sl)
    if sv:
        spor['своя строка'] = sv
    raznye = sorted(set(sl.values()))
    if len(set(spor.values())) > 1:
        return None, 'spor', 'слабые признаки спорят: ' + ', '.join(f'{k} №{x}' for k, x in spor.items())
    if len(sl) >= 2:
        return raznye[0], 'слабые согласны', ', '.join(f'{k} №{x}' for k, x in sl.items())
    return raznye[0], 'slabyj', ', '.join(f'{k} №{x}' for k, x in sl.items())


def pauza_vzyata(sost, kv, teper, Q, c, kto):
    """Окно в паузе после отказа «уже взята Zn» (меньше VYDACHA_PAUZA_VZYATA_MIN мин назад)? Пауза снимается, как только у окна не осталось взятой задачи без «жду» — сдал, освободили: выдача снова вправе. Чтение очереди упало — пауза держится."""
    t = float(sost.get(kv, 0) or 0)
    if not t or teper - t >= VYDACHA_PAUZA_VZYATA_MIN * 60:
        return False
    try:
        svoya = [r for r in Q.spisok(c) if r['sost'] == 'vzyata' and r['ispolnitel'] == kto and not r.get('zhdet_prichina')]
    except Exception:      # noqa: BLE001
        return True
    if svoya:
        return True
    sost.pop(kv, None)
    return False


OKNA_YAML = '~/.local/state/remlab/okna.yaml'      # Z180-ochered-s21 (Astra 30.12, TG 1349): постоянная карта окон — машина, окно, роль, родное направление; главнее панели, ХОД и истории; ведущих исключает по роли
MESTO_GB_MIN = 1.0      # «ПРОСТОЙ ИЗ-ЗА МЕСТА» не причина, если на машине свободно ≥ 1 ГБ (устаревшая ошибка в панели)
MESTO_DF_CMD = "df -Pk \"$HOME\" /tmp 2>/dev/null | awk 'NR>1{print $4}' | sort -n | head -1"
PARA_ZAPRET_MIN = 15      # недоставка (rc≠0): пара окно+Z не выдаётся 15 мин (само окно может взять другую задачу)
OKNA_POLYA = {'mashina': 'mashina', 'машина': 'mashina', 'okno': 'okno', 'окно': 'okno', 'rol': 'rol', 'роль': 'rol', 'napr': 'napr', 'направление': 'napr', 'rodnoe_napr': 'napr', 'родное_направление': 'napr', 'figma': 'figma', 'фигма': 'figma'}      # Z2834: figma: да — окно с записью в Фигму (raspredelenie_okon.okna_s_figmoj)
ROLI_VED = ('vedushchij', 'vedushchaya', 'ведущий', 'ведущая', 'lead', 'veduschij')


def okna_yaml(put=None):
    """Карта окон okna.yaml → {(машина, 'a9'): dict(rol 'vedushchij'|'rabochij', napr 'N'|'')}. Файла нет или не читается — None (не то же, что пустая карта). Библиотек нет: разбирается узкий вид
    `okna:` + список `- mashina: algor` / `okno: a9` / `rol: rabochij` / `napr: 4` (русские имена полей тоже; # — комментарий; кавычки по краям значения снимаются). Кривые записи (без машины/окна) пропускаются."""
    p = os.path.expanduser(put or os.environ.get('OKNA_YAML_FILE') or OKNA_YAML)
    try:
        with open(p, encoding='utf-8') as f:
            tx = f.read()
    except OSError:
        return None
    return okna_yaml_iz_teksta(tx)


def okna_yaml_iz_teksta(tx):
    """Разбор текста okna.yaml (тот же, что у okna_yaml; Z180-ochered-s49 — AD2 получает текст с router по ssh)."""
    karta, cur = {}, None

    def zakryt():
        if cur and cur.get('mashina') and cur.get('okno'):
            rol = 'vedushchij' if cur.get('rol', '').lower() in ROLI_VED else 'rabochij'
            n = cur.get('napr', '')
            karta[(cur['mashina'], korotkoe(cur['okno']))] = dict(rol=rol, napr=n if re.fullmatch(r'[1-9]', n) else '')
            if 'figma' in cur:      # Z2834: ключ есть только у записей с полем figma (прежние сравнения dict(rol, napr) не ломаются)
                karta[(cur['mashina'], korotkoe(cur['okno']))]['figma'] = cur['figma'].strip().lower() in ('da', 'да', 'yes', 'true', '1', 'y')

    for ln in tx.splitlines():
        st = ln.split('#', 1)[0].strip()
        if not st or st == 'okna:':
            continue
        if st == '-' or st.startswith('- '):
            zakryt()
            cur = {}
            st = st[1:].strip()
            if not st:
                continue
        if cur is None:
            continue
        k, sep, v = st.partition(':')
        if sep and k.strip().lower() in OKNA_POLYA:
            cur[OKNA_POLYA[k.strip().lower()]] = v.strip().strip('\'"')
    zakryt()
    return karta


def mesto_svobodno(zapusk_vyvod, mashiny):
    """Свободно ГБ на машинах (минимум по $HOME и /tmp). Нет ответа / битый вывод — машины в словаре нет (дальше: нет данных = простой)."""
    gb = {}
    for m in mashiny:
        try:
            rc, out = zapusk_vyvod(m, MESTO_DF_CMD, '')
        except Exception:      # noqa: BLE001
            continue
        chisla = [x for x in (out or '').split() if x.isdigit()]
        if rc == 0 and chisla:
            gb[m] = int(chisla[-1]) / 1048576.0
    return gb


def vid_dlya_vydachi(s, mesto_gb=None):
    """Вид окна для выдачи → (vid, пояснение). «Место» при ≥ MESTO_GB_MIN ГБ свободно или без данных — простой; мёртвый фоновый шелл — простой."""
    vid = s['vid']
    if vid == 'mesto':
        gb = (mesto_gb or {}).get(s['mashina'])
        if gb is None or gb >= MESTO_GB_MIN:
            return 'prostoj', ''
        return 'mesto', f'на машине свободно {gb:.1f} ГБ'
    if s.get('shell_mertv') and vid in ('fon', 'zanyat'):
        return 'prostoj', ''
    if vid == 'limit5':
        return 'limit5', ('до ' + s['lim5_do']) if s.get('lim5_do') else ''
    return vid, ''


VID_TXT = {'zanyat': 'работает', 'fon': 'фоновая работа идёт', 'zakryt': 'окно закрыто (оболочка)', 'zhdet': 'простой не измерен', 'dialog': 'диалог Claude — нужен человек', 'sudo': 'ждёт пароль sudo',
           'vvod': 'в строке ввода набран текст — не будим', 'hook': 'завис хук', 'vstavka': 'вставка не отправлена', 'mesto': 'нет места на машине', 'prostoj': 'простой', 'limit5': 'окно упёрлось в лимит 5 ч'}


def aktivnye_okna(Q, c, kto):
    """SQLite: Z, взятые окном kto и не помеченные «жду» (активные; больше одной у окна быть не может). Чтение упало — None («неизвестно»: действует прежний замок по ХОД)."""
    try:
        return [r['z'] for r in Q.spisok(c) if r['sost'] == 'vzyata' and r['ispolnitel'] == kto and not r.get('zhdet_prichina')]
    except Exception:      # noqa: BLE001
        return None


def dostig_poroga(minuty, porog, vpered=0):
    """Z180-ochered-s54: единое сравнение простоя с порогом (источник — raspredelenie_okon.dostig_poroga); пул и сторож берут минуты из ОДНОЙ метки s['minuty']."""
    import raspredelenie_okon as _R
    return _R.dostig_poroga(minuty, porog, vpered)


def vydacha_prichina(s, okna_ved, hod_tekst, sost, teper, propusk, Q, c, mesto_gb=None, karta=None, porog=VYDACHA_MIN, vpered=0):
    """Z180-ochered-s21: почему окну сейчас НЕ выдаём → (причина | None, [блокирующие Z]); None — окно кандидат на выдачу. Порядок: ведущий (по роли карты или по реестру) · машина propusk · вид окна ·
    простой < порога · занятость по SQLite (активная задача без «жду» — блокирует; ХОД её не подменяет; 15-мин замок и пауза «уже взята» — только если очередь не прочиталась) · «ЖДУ … до ЧЧ:ММ» в ХОД."""
    kto = korotkoe(s['okno'])
    zap = (karta or {}).get((s['mashina'], kto)) or {}
    if zap.get('rol') == 'vedushchij' or (s['mashina'], s['okno']) in okna_ved:
        return 'ведущий — задачи из очереди ему не выдают', []
    if s['mashina'] in propusk:
        return 'машина в списке пропуска (pinok-propusk.txt)', []
    vid, prim = vid_dlya_vydachi(s, mesto_gb)
    if vid != 'prostoj':
        return f'vid={vid} — {VID_TXT.get(vid, "не простой")}' + (f' ({prim})' if prim else ''), []
    if not dostig_poroga(s['minuty'], porog, vpered):      # Z180-ochered-s54: единое сравнение, vpered — «дойдёт до порога раньше следующего круга». Z180-ochered-s45: порог приходит от пула (porog_prostoya), по умолчанию прежние VYDACHA_MIN
        return f'простой {"не измерен" if s["minuty"] is None else str(s["minuty"]) + " мин"} — меньше порога {porog} мин', []
    k = f'vyd {s["mashina"]} {s["okno"]}'
    akt = aktivnye_okna(Q, c, kto)
    if akt:
        return 'у окна взята активная задача (без «жду») — вторую не выдаём', akt
    if akt is None and vydacha_derzhit(sost, k, kto, hod_tekst, teper, c):      # Z180-ochered-s8: после быстрой сдачи замок 15 мин не действует
        return f'замок: выдача окну или своя строка ВЗЯЛ/ВЫДАЧА в ХОД за последние {VYDACHA_HOD_MIN} мин (очередь не прочиталась)', []
    if zhdu_do(hod_tekst, kto, teper):
        return 'окно ждёт срока: «ЖДУ … до ЧЧ:ММ» в ХОД ещё не истекло', []
    if akt is None and pauza_vzyata(sost, f'vzy {s["mashina"]} {s["okno"]}', teper, Q, c, kto):
        return f'пауза {VYDACHA_PAUZA_VZYATA_MIN} мин после отказа «у окна уже взята задача»', []
    return None, []


def zapret_pary(sost, mashina, okno, teper):
    """Z окна, у которых недавно (< PARA_ZAPRET_MIN мин) не дошла выдача: ключи «par машина окно Z»; просроченные снимаются."""
    pref = f'par {mashina} {okno} '
    bany = set()
    for key in [k_ for k_ in sost if isinstance(k_, str) and k_.startswith(pref)]:
        if teper - float(sost.get(key) or 0) < PARA_ZAPRET_MIN * 60:
            bany.add(key[len(pref):])
        else:
            sost.pop(key, None)
    return bany


def vydacha_kruga(stroki, ved, hod, hod_tekst, zapusk, sost, teper, propusk=(), suho=False, vkl=None, Q=None, c=None, mesto_gb=None, karta=None):
    """Z180-n36 фаза 2б + Z180-ochered-s21: КАЖДОМУ окну каждого обхода — строка «выдача: машина окно (№N) — причина» (молчаливых пропусков нет, включая ведущих, окна < порога и занятые).
    Кандидат — простой ≥ VYDACHA_MIN мин, занятость решает SQLite (vydacha_prichina), направление — из okna.yaml (главнее панели/ХОД/истории), иначе прежний разбор; тогда верхняя готовая задача очереди направления
    (vzyat от имени окна → строка в окно; не дошло — сразу обратно в готовые, пара окно+Z на 15 мин в запрете). Не включено (нет vydacha-napr.txt) или suho — только «выдал бы».
    → [dict(okno, napr, z, itog, hod, pusta[, molch])]; hod — строка в ХОД (только при выдаче); molch=True — строка-причина «не выдаю»."""
    rows = []
    if Q is None or c is None:
        return rows
    okna_ved = {(m, ok) for m, ok in ved.values()}
    razresheno = vkl if vkl is not None else vydacha_vkl()
    karta_f = okna_yaml() if karta is None else karta
    karta_d = karta_f or {}
    nomera = {str(x) for x in ved}

    def net(s, prichina, blok=()):
        zap = karta_d.get((s['mashina'], korotkoe(s['okno']))) or {}
        rows.append(dict(okno=f'{s["mashina"]} {s["okno"]}', napr=zap.get('napr') or s.get('vedN') or s.get('napravlenie') or '?', z=None,
                         itog='не выдаю: ' + prichina + (' · блокирует ' + ', '.join(blok) if blok else ''), hod=None, pusta=False, molch=True))

    for s in stroki:
        if not hod_tekst:
            net(s, 'ХОД не прочитан (пусто) — выдачу не веду')
            continue
        kto = korotkoe(s['okno'])
        pr, blok = vydacha_prichina(s, okna_ved, hod_tekst, sost, teper, propusk, Q, c, mesto_gb, karta_d)
        if pr:
            net(s, pr, blok)
            continue
        k = f'vyd {s["mashina"]} {s["okno"]}'
        kv = f'vzy {s["mashina"]} {s["okno"]}'
        nk = (karta_d.get((s['mashina'], kto)) or {}).get('napr') or ''
        if nk in nomera:      # карта окон главнее панели/ХОД/истории
            napr, src, pochemu = nk, 'karta', f'okna.yaml №{nk}'
        else:
            napr, src, pochemu = napravlenie_vydachi(s, ved, hod, hod_tekst, kto, c, teper, Q)
        if napr is None and src == 'net':
            net(s, 'нет направления: ни шапки в панели, ни истории очереди, ни строки ХОД; ' + ('окна нет в okna.yaml' if karta_f is not None else 'карты okna.yaml нет'))
            continue
        row = dict(okno=f'{s["mashina"]} {s["okno"]}', napr=napr or '?', z=None, itog='', hod=None, pusta=False)
        rows.append(row)
        if napr is None and src == 'spor':      # Z421: спор — не выдаём; одна строка в ХОД ведущим (не чаще раза в 30 мин на окно)
            row['itog'] = f'не выдаю: направление окна спорное ({pochemu}); нужна шапка «[рабочий … №K от aM]»'
            ks = f'vsp {s["mashina"]} {s["okno"]}'
            if not suho and teper - float(sost.get(ks, 0) or 0) >= VYDACHA_SPOR_MIN * 60:
                sost[ks] = teper
                row['hod'] = f'АДРЕС ОКНА {kto} СПОРНЫЙ ({pochemu}); ведущим: поставьте окну в первой строке шапку «[рабочий {kto} … №K от aM]» — тогда задачи из очереди пойдут кодом'
            continue
        if src == 'slabyj':      # один слабый признак (ХОД/память/реестр) — чужая очередь хуже простоя (r14 п.1)
            row['napr'] = napr
            row['itog'] = f'не выдаю: направление окна определено слабым признаком ({pochemu}), нужна шапка «[рабочий … №K от aM]» или запись в okna.yaml'
            continue
        vkl_n = bool(razresheno) and not suho and ('all' in razresheno or napr in razresheno)
        gotovye = [r for r in Q.spisok(c, napr=napr) if r['sost'] in ('gotova', 'vozvrashchena')]
        bany = zapret_pary(sost, s['mashina'], s['okno'], teper)
        chuzhie = {r['z']: a for r in gotovye for a in [Q.chuzhoj_adres(c, r, kto) or Q.vozvrat_chuzhomu(c, r, kto, int(teper))] if a}      # Z180-ochered-s25: «для aN» — чужому окну не выдаём
        srochnye = {r['z']: sr for r in gotovye for sr in [Q.zhdet_srok(c, r, int(teper))] if sr}      # Z180-ochered-s29: внешний срок в будущем — до срока не выдаём
        dostupnye = [r for r in gotovye if r['z'] not in bany and r['z'] not in chuzhie and r['z'] not in srochnye]
        zhdut_ad = ', '.join([f'для {a}, ждёт адресата: {z}' for z, a in list(chuzhie.items())[:4]] + [f'{Q.ozhidanie_tekst(sr)}: {z}' for z, sr in list(srochnye.items())[:4]])
        if not vkl_n:
            row['z'] = dostupnye[0]['z'] if dostupnye else None
            row['pusta'] = not gotovye
            row['itog'] = ('сухо: выдал бы ' + dostupnye[0]['z']) if dostupnye else (f'сухо: очередь направления {napr} пуста' if not gotovye else (f'сухо: не выдал бы — {zhdut_ad}' if (chuzhie or srochnye) and not bany else 'сухо: все готовые в запрете пары или ждут адресата (недоставка < 15 мин назад)'))
            continue
        if gotovye and not dostupnye:
            chasti = ([zhdut_ad] if chuzhie or srochnye else []) + (['все готовые задачи направления в запрете пары окно+Z (недоставка < 15 мин назад)'] if bany else [])
            row['itog'] = 'не выдаю: ' + ' · '.join(chasti)
            row['molch'] = True
            continue
        try:
            if bany:      # были недоставки: берём конкретную Z вне запрета, а не «верхнюю»
                z = Q.vzyat_z(c, kto, dostupnye[0]['z'], teper=int(teper), metka=Q.METKA_VYDACHA, kopii=True)
            else:
                z = Q.vzyat(c, kto, napr=napr, teper=int(teper), metka=Q.METKA_VYDACHA, kopii=True)
        except Q.OcheredError as e:
            row['itog'] = f'не выдана: {e}'
            if isinstance(e, (Q.UzheVzyataError, Q.PetlyaError)) and not suho:
                sost[kv] = teper      # строка отказа — один раз, дальше пауза VYDACHA_PAUZA_VZYATA_MIN
            continue
        if not z:
            row['itog'] = f'очередь направления {napr} пуста'
            row['pusta'] = True
            continue
        row['z'] = z['z']
        try:
            rc = zapusk(s['mashina'], komanda_pinka(s['okno'], tekst_vydachi(s, z)), '')
        except BaseException:      # r14 п.2: упали между «взяла» и «отправила» (в т. ч. SIGTERM cron-таймаута) — задача не должна повиснуть у окна
            try:
                Q.osvobodit(c, z['z'], 'obhod', 'выдача оборвалась исключением', teper=int(teper))
            except Exception:      # noqa: BLE001
                pass
            raise
        if rc == 20:      # r14 п.3: таймаут и «нет связи» — один код; строка могла дойти после send-keys — не освобождаем и не перевыдаём (двойная выдача хуже), ведущему — строка ХОД
            sost[k] = teper
            row['itog'] = 'ответ не получен (таймаут или ssh) — задача осталась взятой за окном, проверь окно'
            row['hod'] = f'ВЫДАЧА {kto}: {z["z"]} (из очереди направления {napr}, обход; ответ не получен — проверьте окно, не взяло — освободите: ochered-rabochih osvobodit)'
        elif rc == 0:
            sost[k] = teper
            row['itog'] = 'выдана'
            row['hod'] = f'ВЫДАЧА {kto}: {z["z"]} (из очереди направления {napr}, обход) — {" ".join(str(z.get("tekst") or "").split())[:140]}' + (f' · {z["kopii_stroka"]}' if z.get('kopii_stroka') else '')      # Z4368
        else:
            try:
                Q.osvobodit(c, z['z'], 'obhod', f'выдача не дошла: {ITOG_KOD.get(rc, f"код {rc}")}', teper=int(teper))
            except Q.OcheredError as e:
                row['itog'] = f'не дошла и не освобождена: {e}'
                continue
            sost[f'par {s["mashina"]} {s["okno"]} {z["z"]}'] = teper      # Z180-ochered-s21: пара окно+Z — в запрет на PARA_ZAPRET_MIN мин; окно само может взять другую
            row['itog'] = f'не дошла: {ITOG_KOD.get(rc, f"код {rc}")} — задача снова готова (пара окно+{z["z"]} в запрете {PARA_ZAPRET_MIN} мин)'
    return rows


GIT_CONFIG_CMD = 'git -C /home/pakar/igor/remlab config --local --get-regexp "^core\\.(worktree|bare|hookspath|sparsecheckout|gitdir)$"; true'
GIT_CONFIG_RAZ_MIN = 15


def git_config_strazh(zapusk_vyvod):
    """Директор 30.12 07:28: core.worktree в ОБЩЕМ .git/config (Z392 a11, 07:18–07:28) подменил дерево во всех копиях. Поэтому каждый круг смотрим общий config pakardev:
    core.worktree, core.hooksPath, core.sparseCheckout, core.gitdir и core.bare=true — ❗ директору сразу (core.bare=false — норма). Не ответил/пусто — молчим. → (ключ, строка) | None."""
    try:
        rc, out = zapusk_vyvod('pakardev', GIT_CONFIG_CMD, '')
    except OSError:
        return None
    if rc != 0:
        return None
    bad = []
    for ln in (out or '').splitlines():
        k, _, v = ln.strip().partition(' ')
        k = k.lower()
        if k == 'core.bare' and v.strip().lower() in ('false', '0', 'no', 'off', ''):
            continue
        if k.startswith('core.'):
            bad.append(f'{k}={v.strip()[:80]}')
    if not bad:
        return None
    return ('dir git-config', '❗ ОБЩИЙ git config pakardev (/home/pakar/igor/remlab/.git/config) изменён: ' + ', '.join(bad)
            + ' — git во всех копиях может читать и писать чужую папку; не коммитить и не пушить, снять: git config --unset <ключ> (правило директора 30.12: общий config не менять никогда)')


PETLYA_STROKA_MIN = 30      # Z180-ochered-s20: строка ведущему «окно крутит vzyat/osvobodit» — не чаще раза в 30 мин на окно


def petlya_stroki(c, ved, teper):
    """Z180-ochered-s20: события «petlya» очереди (vzyat отказал окну: 3+ освобождений за 5 мин) за последние 30 мин → [(ключ, строка ведущему направления)]; одна строка на окно."""
    import ochered_rabochih as Q
    rows, videno = [], set()
    for e in c.execute("SELECT kto, napr, z, t FROM sobytiya WHERE dejstvie='petlya' AND t>? ORDER BY id DESC", (int(teper) - PETLYA_STROKA_MIN * 60,)):
        kto = Q.kto_norm(e['kto'])
        if kto in videno:
            continue
        videno.add(kto)
        vv = ved.get(str(e['napr']))
        komu = korotkoe(vv[1]) if vv else f'ведущему №{e["napr"]}'
        rows.append((f'petlya {kto}', f'→ {komu} · окно {kto} крутит vzyat/osvobodit: проверь цикл (3 и более освобождений за 5 мин, последняя {e["z"]}; vzyat окну на паузе 10 мин; '
                                      f'«для aN» чужие окна не берут)'))
    return rows


VED_VZYAL_MIN = 60      # Z180-ochered-s39: события «vedushchij_vzyal» берём за последний час; одна строка в ХОД на (ведущий, Z)


def vedushchij_vzyal_stroki(c, teper):
    """Z180-ochered-s39: ведущий взял задачу ПО ИМЕНИ (vzyat_z) → [(ключ, строка в ХОД)]: «ведущий r12 взял по имени Z… (№N)». Рабочему (не из vedushchie()) события не пишутся."""
    import ochered_rabochih as Q
    rows, videno = [], set()
    for e in c.execute("SELECT kto, napr, z, t FROM sobytiya WHERE dejstvie=? AND t>? ORDER BY id", (Q.VEDUSHCHIJ_VZYAL, int(teper) - VED_VZYAL_MIN * 60)):
        kto = Q.kto_norm(e['kto'])
        if (kto, e['z']) in videno:
            continue
        videno.add((kto, e['z']))
        rows.append((f'ved-vzyal {kto} {e["z"]}', f'ведущий {kto} взял по имени {e["z"]} (№{e["napr"]}) · не из очереди: закреплено директором/ведущим'))
    return rows


PAUZA_VED_RAZ_MIN = 120      # Z4333: строка ведущему про снятую зависимость или сомнение — не чаще раза в 2 ч на задачу


def pauza_s48_obhoda(ved, teper, suho=False):
    """Z4333: перед выдачей — снять кодом выдача-паузы s48, у которых все названные Z приняты и других условий нет (suho — только показать, очередь на чтение);
    строки ведущим (ждёт снятую Z; приняты, но есть условие) и мерило пула «в паузе N (зря M)». Очередь только на router; любой сбой — в строку, обход идёт дальше.
    → (разбужено [dict(z, napr, zavisimosti, hod)], строки [(ключ, строка ведущему)], мерило | None, ошибка | None)."""
    try:
        import ochered_rabochih as Q
        if not Q.dostupna():
            return [], [], None, None
        t = int(teper)
        if suho:
            c = Q.otkryt_chtenie()
            bud = [dict(z=d['z'], napr=d['napr'], zavisimosti=d['zavisimosti'], hod=f'разбудил бы {d["z"]} (зависимости {" ".join(d["zavisimosti"])} приняты)')
                   for d in Q.pauzy_s48(c, t) if d['vid'] == 'budit']
        else:
            c = Q.otkryt()
            bud = Q.avto_razbudit(c, t)
        stroki = []
        for kl, napr, tx in Q.pauza_stroki_vedushchemu(c, t):
            vv = (ved or {}).get(str(napr))
            stroki.append((kl, f'→ {korotkoe(vv[1]) if vv else "ведущему №" + str(napr)} · {tx}'))
        return bud, stroki, Q.pauza_mera_stroka(c, t), None
    except Exception as e:      # noqa: BLE001
        return [], [], None, f'{type(e).__name__}: {e}'[:200]


def vedushchij_vzyal_obhoda(teper):
    """Обёртка для main (как petlya_obhoda): очередь — только на router, читаем; любой сбой — в строку. → (строки, ошибка|None)."""
    try:
        import ochered_rabochih as Q
        if not Q.dostupna():
            return [], None
        return vedushchij_vzyal_stroki(Q.otkryt_chtenie(), teper), None
    except Exception as e:      # noqa: BLE001
        return [], f'{type(e).__name__}: {e}'[:200]


def petlya_obhoda(ved, teper):
    """Обёртка для main: очередь — только на router (читаем, не пишем); любой сбой — в строку, обход идёт дальше. → (строки, ошибка|None)."""
    try:
        import ochered_rabochih as Q
        if not Q.dostupna():
            return [], None
        return petlya_stroki(Q.otkryt_chtenie(), ved, teper), None
    except Exception as e:      # noqa: BLE001
        return [], f'{type(e).__name__}: {e}'[:200]


def vydacha_obhoda(stroki, ved, hod, hod_tekst, zapusk, sost, teper, propusk=(), suho=False, zapusk_vyvod=None):
    """Обёртка выдачи для main: очередь рабочих есть только на router (Q.dostupna()); любой сбой — в строку «ОШИБКА», обход идёт дальше. → (строки, ошибка|None)."""
    try:
        import ochered_rabochih as Q
        if not Q.dostupna():
            return [], None
        mesto_gb = None
        if zapusk_vyvod is not None:      # Z180-vydacha-molch (в): «ПРОСТОЙ ИЗ-ЗА МЕСТА» — причина, только если на машине правда мало места
            mm = sorted({s['mashina'] for s in stroki if s['vid'] == 'mesto' and s['minuty'] is not None and s['minuty'] >= VYDACHA_MIN})
            if mm:
                mesto_gb = mesto_svobodno(zapusk_vyvod, mm)
        if zapusk_vyvod is not None:      # Z180-f3-naznachenie: общий пул окон — только при vydacha-pul.txt = on и разобранном конфиге пула; иначе (None) — прежняя выдача
            import vydacha_pula as VP
            rows_p, osh_p = VP.vydacha_pula_obhoda(stroki, ved, hod, hod_tekst, zapusk, zapusk_vyvod, sost, teper, propusk=propusk, suho=suho, mesto_gb=mesto_gb)
            if osh_p:
                print(f'выдача: {osh_p} — выдаю по-старому')
            if rows_p is not None:
                return rows_p, None
        return vydacha_kruga(stroki, ved, hod, hod_tekst, zapusk, sost, teper, propusk=propusk, suho=suho, Q=Q, c=(Q.otkryt_chtenie() if suho else Q.otkryt()), mesto_gb=mesto_gb), None
    except Exception as e:      # noqa: BLE001
        return [], f'{type(e).__name__}: {e}'[:200]

VYDACHA_SUHO_KRUGOV = 2          # Z180-ochered-s14: столько штатных кругов подряд «сухо: выдал бы» на ВЫКЛЮЧЕННОМ направлении — и ❗ директору
VYDACHA_SUHO_RAZ_MIN = 30        # одна и та же тревога по направлению — не чаще раза в 30 мин
VYDACHA_SUHO_KRUG_MIN_S = 120    # два вызова ближе 2 мин — один круг (повторный замер не копит счёт)
VYDACHA_SUHO_SPISOK = 6          # сколько «окно → Z» перечислить в строке (остальные — «и ещё N»)


def rezhim_vydachi(vkl=None, pul=None):
    """Z180-ochered-s14: постоянная строка режима «выдача: 1,3 · пул: выкл» (в сводку директора каждый раз). vkl — как у vydacha_vkl() (None — файла нет → «выкл»); pul — bool | None (None — прочитать сам).
    Любой сбой чтения — «?», строка не роняет вызывающего."""
    try:
        v = vydacha_vkl() if vkl is None else vkl
        if not v:
            vs = 'выкл'
        elif 'all' in v:
            vs = 'все'
        else:
            vs = ','.join(sorted(v, key=int))
    except Exception:      # noqa: BLE001
        vs = '?'
    try:
        if pul is None:
            import raspredelenie_okon as _R
            pul = _R.pul_vkluchen()
        ps = 'вкл' if pul else 'выкл'
    except Exception:      # noqa: BLE001
        ps = '?'
    return f'выдача: {vs} · пул: {ps}'


def vydacha_suho_trevoga(vyd_rows, sost, teper, suho=False, vkl=None):
    """Z180-ochered-s14 (Astra по выдаче 30.12): обход ДВА штатных круга подряд говорит «сухо: выдал бы Z» на ВЫКЛЮЧЕННОМ направлении — это возможности выдачи, которые молча пропадают.
    → [(ключ, строка ❗ директору, raz_min)] — на каждое такое направление не чаще раза в 30 мин: «Автовыдача выключена №N. За M мин пропущено K возможностей выдачи. окно → Z… Включение: vydacha-vkl N».
    Счёт кругов — sost['vs'][N]; сбрасывается, когда направление включили (и таймер повтора тоже) или спрос исчез (круг без «выдал бы»). suho (явный --vydacha-suho) — тишина и состояние не трогаем.
    Любой сбой — [] (обход не падает)."""
    if suho:
        return []
    try:
        razresheno = vydacha_vkl() if vkl is None else vkl
        suhie = {}
        for r in vyd_rows or ():
            if r.get('z') and str(r.get('itog') or '').startswith('сухо: выдал бы') and str(r.get('napr')).isdigit():
                suhie.setdefault(int(r['napr']), []).append((r['okno'], r['z']))
        vs = sost.get('vs')
        if not isinstance(vs, dict):
            vs = sost['vs'] = {}
        for n in list(vs):      # спрос исчез или направление включили — счёт заново
            if int(n) not in suhie or (razresheno and ('all' in razresheno or str(n) in razresheno)):
                vs.pop(n, None)
                if razresheno and ('all' in razresheno or str(n) in razresheno):
                    sost.pop(f'vsuho {n}', None)      # включили — следующая пауза выдачи снова даст тревогу сразу
        itogi = []
        for n, pary in sorted(suhie.items()):
            if razresheno and ('all' in razresheno or str(n) in razresheno):
                continue      # включено — «выдал бы» тут не бывает, но не тревожим при любом раскладе
            st = vs.get(str(n))
            if not isinstance(st, dict) or not st.get('t0'):
                st = vs[str(n)] = dict(k=0, t0=teper, last=0.0, pary={})
            if teper - float(st.get('last') or 0) >= VYDACHA_SUHO_KRUG_MIN_S or not st['k']:
                st['k'] += 1
                st['last'] = teper
            for okno, z in pary:
                st['pary'][okno] = z
            if st['k'] < VYDACHA_SUHO_KRUGOV:
                continue
            spisok = [f'{o} → {z}' for o, z in sorted(st['pary'].items())]
            ostalo = len(spisok) - VYDACHA_SUHO_SPISOK
            minut = max(1, int((teper - float(st['t0'])) // 60))
            itogi.append((f'vsuho {n}', f'❗ Автовыдача выключена №{n}. За {minut} мин пропущено {len(spisok)} возможностей выдачи. ' + '; '.join(spisok[:VYDACHA_SUHO_SPISOK])
                          + (f'; и ещё {ostalo}' if ostalo > 0 else '') + f'. Включение: vydacha-vkl {n}', VYDACHA_SUHO_RAZ_MIN))
        return itogi
    except Exception:      # noqa: BLE001
        return []


Z_DVAZHDY_MIN = 60              # Z180-f2-nomera: строки ХОД «ВЗЯЛ/ВЫДАЧА окно Z…» за последний час
Z_DVAZHDY_RAZ_MIN = 24 * 60     # одна и та же пара окно+Z — не чаще раза в сутки («один раз»)
RE_Z_VYDACHA = re.compile(r'ВЫДАЧА\s+([\w-]+)\W{0,3}(Z\d[\w-]*)')
RE_Z_POMOSHCH = re.compile(r'(?i)глаз|приёмк|приемк|помо[гщ]|ревью|второй взгляд')      # «ВЗЯЛ Z421 чужой глаз», приёмка, помощь — вторая пара рук на ту же Z законна, это не дубль номера
RE_Z_VZYAL = re.compile(r'\bВЗЯЛА?\s+(Z\d[\w-]*)')


RE_Z_S3_PRIEMKA = re.compile(r'(.+)-priemka\d*')


def s5_vedet_okno(c, z, okno_n):
    """Z180-ochered-s35: z — имя s3-приёмки «<Z>-priemka[N]»: пул выдаёт сдачу на проверку (s5) окну ПОД ЭТИМ ЖЕ именем, а в очереди одноимённая s3-строка может лежать старой (vozvrashchena/gotova).
    Окно проверяет сдачу <Z> через s5, если в priemka_proverka есть строка этого окна по <Z> (любого статуса: идёт, дан вердикт, версия устарела) — это не «одна Z у двух». Нет таблицы/строки — False."""
    m = RE_Z_S3_PRIEMKA.fullmatch(z or '')
    if not m or not okno_n:
        return False
    try:
        return c.execute('SELECT 1 FROM priemka_proverka WHERE z=? AND proveryayushchij=? LIMIT 1', (m.group(1), okno_n)).fetchone() is not None
    except Exception:      # noqa: BLE001 — старая схема без таблицы проверок
        return False


def _osvobodila_sama(c, z, okno_n, teper, minut, posle_t=None):
    """Z2834: у Z за последние minut мин (окно строк ХОД стража) есть событие osvobozhdena ЭТОГО окна (само освободило, либо ведущий: «была у <окно>; …») — выданная ему Z вернулась в очередь, и строка «выдана <окно>» устарела; новый исполнитель — не дубль.
    Нет события (окно сдало/держит) — False: настоящий дубль остаётся дублем.
    posle_t (Z2834, возврат p15): начало минуты строки выдачи в ХОД (epoch) — считается ТОЛЬКО освобождение после неё; освобождение ДО строки выдачи не «спасает» (выдана → освободила → выдана снова → взяла не та = настоящий дубль)."""
    t0 = int(teper) - int(minut) * 60
    if posle_t is not None:
        t0 = max(t0, int(posle_t))
    try:
        return c.execute("SELECT 1 FROM sobytiya WHERE z=? AND dejstvie='osvobozhdena' AND (kto=? OR tekst LIKE ?) AND t>=? LIMIT 1", (z, okno_n, 'была у ' + okno_n + ';%', t0)).fetchone() is not None
    except Exception:      # noqa: BLE001 — нет таблицы/колонки в старой схеме: страж работает как раньше
        return False


def z_dvazhdy(hod_tekst, ved, hod, teper, Q, c, minut=Z_DVAZHDY_MIN):
    """Z180-f2-nomera (Z419: a5 выдала a5w1 мимо очереди, а в очереди Z419 — у a4 №5): строка ХОД за час «ВЫДАЧА <окно> Z…» или «<окно> … ВЗЯЛ Z…» (автор — не окно ведущего), а эта Z в очереди
    у ДРУГОГО окна (взята/на приёмке) либо лежит готовой в очереди другого направления (направление окна — hod). → [(ключ, строка для ХОД)]: ведущим обоих направлений, один раз.
    В тексте нет слов ВЫДАЧА/ВЗЯЛ и имени окна рядом с ними: иначе hod_pro_okno примет строку за выдачу (урок Z421)."""
    seichas = minuta_londona(teper)
    vedushchie_okna = {korotkoe(ok) for _m, ok in ved.values()}
    nazv = {str(k): korotkoe(ok) for k, (_m, ok) in ved.items()}
    itog, videli = [], set()
    chisla = [int(mm.group(1)) for zz, in c.execute('SELECT z FROM zadachi WHERE sozd_t>=?', (int(teper) - 24 * 3600,)) for mm in [re.fullmatch(r'Z(\d{3,4})', zz)] if mm]
    nizhnyaya = min(chisla) if chisla else None      # номера, выданные за сутки очередью: все простые Z≥этого, которых в очереди нет, — «не из очереди» (старые Z135…Z306 в очереди не живут)
    for ln in (hod_tekst or '').splitlines():
        ln = ln.strip()
        m = HOD_VREMYA.match(ln)
        if not m or (seichas - (int(m.group(1)) * 60 + int(m.group(2)))) % 1440 > minut:
            continue
        tek = ln[m.end():]
        if RE_Z_POMOSHCH.search(tek):
            continue
        pary = [(mm.group(1), mm.group(2), 'выдана') for mm in RE_Z_VYDACHA.finditer(tek)]
        av = RE_AVTOR_HOD.match(tek)
        mz = RE_Z_VZYAL.search(tek)
        if av and mz and av.group(1) not in vedushchie_okna and mz.start() - av.end() <= 60:
            pary.append((av.group(1), mz.group(1), 'взята'))
        for okno, z, kak in pary:
            if (okno, z) in videli:
                continue
            videli.add((okno, z))
            r = c.execute('SELECT * FROM zadachi WHERE z=?', (z,)).fetchone()
            okno_n = Q.kto_norm(okno)
            if not r:
                mp = re.fullmatch(r'Z(\d{3,4})', z)
                if mp and nizhnyaya is not None and nizhnyaya <= int(mp.group(1)) <= Q.NOMER_MAX:
                    nr = str(hod.get(okno_n) or hod.get(okno) or '')
                    kogo = f'ведущему №{nr} ({nazv.get(nr, "?")})' if nr.isdigit() else 'ведущему окна'
                    itog.append((f'z-ne-iz-ocheredi {z}', f'❗ {z} не из очереди: окно {okno_n} записало её в ХОД [{m.group(1)}:{m.group(2)}], а в очереди такого номера нет (сегодняшние номера идут с Z{nizhnyaya}); '
                                                          f'{kogo}: ochered-rabochih dobavit → vzyat; свободный номер даст «ochered-rabochih dobavit N» без Z'))
                continue
            ispoln = Q.kto_norm(r['ispolnitel'])
            nr = str(hod.get(okno_n) or hod.get(okno) or '')
            if s5_vedet_okno(c, z, okno_n):      # Z180-ochered-s35: это проверка сдачи через s5 у этого окна, старая s3-строка с тем же именем — не второй хозяин
                continue
            t_stroki = int(teper) - int(teper) % 60 - ((seichas - (int(m.group(1)) * 60 + int(m.group(2)))) % 1440) * 60      # начало минуты строки ХОД (по Лондону, метки hod-zapis)
            if kak == 'выдана' and _osvobodila_sama(c, z, okno_n, teper, minut, posle_t=t_stroki):      # Z2834 (Z2428 19:45–19:47): выдана p12 → p12 освободила → взяла p3 — это не вторая хозяйка
                continue
            if r['sost'] in ('vzyata', 'na_priemke') and ispoln and ispoln != okno_n:
                pochemu = f'в очереди она {"на приёмке" if r["sost"] == "na_priemke" else "взята"} окном {ispoln} (направление {r["napr"]})'
            elif r['sost'] in ('gotova', 'vozvrashchena') and nr.isdigit() and int(nr) != int(r['napr']):
                pochemu = f'в очереди она лежит готовой у направления {r["napr"]}, а окно {okno_n} — направления {nr}'
            else:
                continue
            ved_a = nazv.get(str(r['napr']), '?')
            ved_b = nazv.get(nr, '?') if nr else '?'
            kogo = f'ведущему №{r["napr"]} ({ved_a})' if str(r['napr']) == nr or not nr.isdigit() else f'ведущим №{r["napr"]} ({ved_a}) и №{nr} ({ved_b})'
            tx = (f'❗ ДУБЛЬ НОМЕРА {z}: в ХОД [{m.group(1)}:{m.group(2)}] строка «{kak}» про окно {okno_n}, но {pochemu}; {kogo}: одна Z у двух — '
                  f'сверьте, кто работает, и свободный номер без гонки даёт «ochered-rabochih dobavit N --tekst \'… {{Z}} …\'» (номер и вставка одной транзакцией; «novyj-nomer» только подсказывает)')
            itog.append((f'z-dvazhdy {okno_n} {z}', tx))
    return itog


def z_dvazhdy_obhoda(hod_tekst, ved, hod, teper):
    """Обёртка для main: очередь — только на router; любой сбой — в строку, обход идёт дальше. → (строки, ошибка|None)."""
    try:
        import ochered_rabochih as Q
        if not Q.dostupna():
            return [], None
        return z_dvazhdy(hod_tekst, ved, hod or {}, teper, Q, Q.otkryt()), None
    except Exception as e:      # noqa: BLE001
        return [], f'{type(e).__name__}: {e}'[:200]


ZRYA_MIN = 60           # Z180-ochered-s17: «ждёт» без единой своей строки окна в ХОД ≥ 60 мин — числится зря
ZRYA_RAZ_MIN = 60       # одну и ту же строку «снять» про окно — не чаще раза в час


def okno_pisalo_v_hod(hod_tekst, imya, teper, minut=ZRYA_MIN):
    """Z180-ochered-s17: есть ли в ХОД за последние minut мин СТРОКА САМОГО окна (имя — автор: «[ЧЧ:ММ] a15 …», «ЧЧ:ММ [рабочий a15 №3] …», «a15 → …», «ХОД a14 → …» — так пишут a14, d1, a10). Упоминание окна чужой строкой не считается."""
    seichas = minuta_londona(teper)
    rx = re.compile(r'^\W*(?:рабочий\s+|ХОД\s+)?' + re.escape(imya) + r'(?![\w-])', re.I)
    for ln in (hod_tekst or '').splitlines():
        m = HOD_VREMYA.match(ln.strip())
        if not m or (seichas - (int(m.group(1)) * 60 + int(m.group(2)))) % 1440 > minut:
            continue
        if rx.match(ln.strip()[m.end():]):
            return True
    return False


def zhdut_zrya(c, hod_tekst, teper, Q, porog=None, minut=ZRYA_MIN, vedushchie_okna=()):
    """Z180-ochered-s17: окна, у которых ≥ порога задач в «жду» (приёмки пула не считаются) и ни одной своей строки в ХОД за minut мин — они числятся зря (перекос 19:46: a15 держал 9 «жду»).
    Окна-ведущие (vedushchie_okna — короткие имена из sessii.tsv: a2, a5…) в «числятся зря» не входят: они пишут «ПРИНЯЛА a2», «№5 r12 →», а не «a2 →». Только чтение очереди.
    → [dict(okno, zadachi=[Z…], hod='❗ снять: …')], по окну одна строка, порядок по числу задач."""
    porog = porog or Q.VZYATO_PREDEL_OKNA
    rows = []
    for r in c.execute("SELECT DISTINCT ispolnitel FROM zadachi WHERE sost='vzyata' AND ispolnitel IS NOT NULL ORDER BY ispolnitel").fetchall():
        okno = r['ispolnitel']
        if korotkoe(okno) in vedushchie_okna:
            continue
        zhd = [z for z, zh, vn in Q.vzyato_okna_vnesh(c, okno, teper) if zh and not vn]      # Z180-ochered-s29: внешнее ожидание (правило предела s28) в «числятся зря» не входит
        if len(zhd) < porog or okno_pisalo_v_hod(hod_tekst, okno, teper, minut):
            continue
        rows.append(dict(okno=okno, zadachi=zhd, hod=f'❗ снять: окно {okno} держит {len(zhd)} задач в «жду» ({", ".join(zhd)}) без своей строки в ХОД ≥ {minut} мин — числятся зря; ведущему: osvobodit каждую или вернуть окну в работу'))
    return sorted(rows, key=lambda x: -len(x['zadachi']))


def zhdut_zrya_obhoda(hod_tekst, teper, ved=None):
    """Обёртка для main: очередь — только на router (чтение); любой сбой — в строку, обход идёт дальше. → (строки, ошибка|None)."""
    try:
        import ochered_rabochih as Q
        if not Q.dostupna():
            return [], None
        return zhdut_zrya(Q.otkryt_chtenie(), hod_tekst, teper, Q, vedushchie_okna={korotkoe(ok) for _m, ok in (ved or {}).values()}), None
    except Exception as e:      # noqa: BLE001
        return [], f'{type(e).__name__}: {e}'[:200]


PROSTOJ_ZADACHA_MIN = 1      # Z180-ochered-s37/s44 → Z2490 (16:28, простой 44 %): окно простаивает ≥ 1 мин с ВЗЯТОЙ задачей без «жду» — пинок «У тебя взята Z…: первая строка. Продолжай сейчас…» (было 5, s44 — 10, s37 — 15); одна константа на весь обход; 2 пинка без движения → ведущему направления
PROSTOJ_OTVET_MIN = 30      # …и 30 мин после пинка ни sdana / osvobozhdena / zhdet / vzyata / priemka-verdikt — обход освобождает задачу сам
PSZ = 'psz '      # состояние: ключ на окно, значение {t: время пинка, z: [(Z, 'vzyata'|'priemka')]}; снимается, когда окно перестало быть «простой + взятая»
PSZ_T = 'pszt '      # время последнего пинка окну — не чаще PINOK_MIN на то же состояние (Z2490: новое взятие / шаг / «жду» — новое состояние, пинок сразу)
PSZ_SIG = 'pszs '      # Z2490: подпись состояния, на которое окну уже писали: {pod: [[Z, id последнего события окна по Z]], t} — один пинок на состояние
PSZ_OTVET = ('sdana', 'osvobozhdena', 'zhdet', 'vzyata', 'priemka-verdikt', 'shag')      # события очереди, которые считаются ответом окна на пинок (Z2490: и shag — счёт пинков сбрасывается); текст в окне и движение экрана — НЕ ответ (Z180-ochered-s41)
PSZ_PRICHINA = 'простой с задачей'
PSZ_STROKA_ZNAKOV = 200      # Z2490: сколько знаков первой строки задачи идёт в пинок «продолжай Z…»
PSZ_PINKOV_VEDUSHCHEMU = 2      # Z2490: после стольких пинков по паре (окно, Z) без движения — одно сообщение ведущему направления задачи


def pervaya_stroka_zadachi(c, z, znakov=PSZ_STROKA_ZNAKOV):
    """Z2490: первая непустая строка текста задачи (≤ znakov знаков, «…» при обрезке); нет задачи или текста — ''."""
    try:
        r = c.execute('SELECT tekst FROM zadachi WHERE z=?', (z,)).fetchone()
    except Exception:      # noqa: BLE001
        return ''
    for ln in str((r['tekst'] if r else '') or '').splitlines():
        ln = ' '.join(ln.split())
        if ln:
            return ln if len(ln) <= znakov else ln[:znakov - 1].rstrip() + '…'
    return ''


def tekst_prostoya_s_zadachej(kto, zs, minut, pervaya='', nomer=1, proverka=False):
    """Z2490 (16:28): «У тебя взята Z…: <первая строка ≤200>. Продолжай сейчас; препятствие — zhdet с причиной; готово — sdat --dalshe». proverka=True — активная проверка сдачи (s5): продолжение проверки, вердикт — priemka-verdikt."""
    spisok = ', '.join(zs)
    z1 = zs[0]
    povtor = f' (пинок {nomer})' if nomer > 1 else ''
    if proverka:
        return (f'[ИИ-директор, автопинок] У тебя идёт проверка сдачи {spisok}' + (f': {pervaya}' if pervaya else '') + f'{povtor}. Продолжай сейчас; вердикт — `ochered-rabochih priemka-verdikt {z1} --kto {kto} --itog PASS|CHANGES …`; '
                f'препятствие — `zhdet {z1} --kto {kto} "причина"`. Нет ответа {PROSTOJ_OTVET_MIN} мин — обход закроет проверку сам (причина «{PSZ_PRICHINA}»), она уйдёт другому окну.')
    return (f'[ИИ-директор, автопинок] У тебя взята {spisok}' + (f': {pervaya}' if pervaya else '') + f'{povtor}. Продолжай сейчас; препятствие — `ochered-rabochih zhdet {z1} --kto {kto} "причина"`; '
            f'готово — `ochered-rabochih sdat {z1} --kto {kto} --dalshe "результат"`; не твоя — `osvobodit {z1} --kto {kto}`. Окно стоит {minut} мин без шага; '
            f'нет ответа {PROSTOJ_OTVET_MIN} мин — обход освободит задачу сам (причина «{PSZ_PRICHINA}»). '
            f'Перед zhdet и osvobodit (задача у тебя 10 мин и дольше) запиши `ochered-rabochih shag {z1} --kto {kto} "что сделано, где результат, что дальше"` — иначе очередь откажет, а новый исполнитель начнёт с нуля.')


def _derzhit_okno(Q, c, kto):
    """Что «взято» окном: [(Z, 'vzyata')] — vzyata без «жду»; [(Z, 'priemka')] — активная проверка сдачи (priemka_proverka, s5). «Жду» взятой не считается."""
    zs = []
    for r in c.execute("SELECT z, shag_t FROM zadachi WHERE sost='vzyata' AND ispolnitel=? AND COALESCE(zhdet_prichina,'')='' ORDER BY id", (kto,)).fetchall():
        e = c.execute('SELECT t FROM sobytiya WHERE z=? ORDER BY id DESC LIMIT 1', (r['z'],)).fetchone()      # взятие, шаг, пометка — любое событие задачи: свежую (только что выданную) не будим
        zs.append((r['z'], 'vzyata', int(e['t']) if e else int(r['shag_t'] or 0)))
    zs += [(p['z'], 'priemka', int(p['priznak_t'] or 0)) for p in Q.priemka_aktivnye(c) if Q.kto_norm(p['kto']) == kto and p['z'] not in {x[0] for x in zs}]
    return zs


def _otvet_posle(Q, c, kto, t0):
    """Было ли у окна kto событие-ответ в очереди строго после t0."""
    for e in c.execute('SELECT kto, dejstvie FROM sobytiya WHERE t>? AND dejstvie IN (%s)' % ','.join('?' * len(PSZ_OTVET)), (int(t0),) + PSZ_OTVET):
        if Q.kto_norm(e['kto']) == kto:
            return True
    return False


def _podpis_sostoyaniya(Q, c, kto, zs):
    """Z2490: подпись «состояния» окна по его взятым — [[Z, id]]: id последнего события окна по этой Z (vzyata / shag / zhdet / sdana / osvobozhdena / priemka-verdikt);
    у активной проверки (s5) — минус id строки priemka_proverka. Новое взятие (в т. ч. той же Z), шаг, «жду» — другая подпись → пинок сразу, а не раз в 15 мин; без перемен — один пинок."""
    pod = []
    for z, vid, _t in zs:
        if vid == 'priemka':
            r = c.execute("SELECT id FROM priemka_proverka WHERE z=? AND status='aktivna' ORDER BY id DESC LIMIT 1", (z,)).fetchone()
            pod.append([z, -int(r['id']) if r else 0])
            continue
        mx = 0
        for e in c.execute('SELECT id, kto FROM sobytiya WHERE z=? AND dejstvie IN (%s) ORDER BY id DESC' % ','.join('?' * len(PSZ_OTVET)), (z,) + PSZ_OTVET):
            if Q.kto_norm(e['kto']) == kto:
                mx = int(e['id'])
                break
        pod.append([z, mx])
    return pod


def _pinok_aktualen(Q, c, kto, nomera, pod):
    """Z2490: перед самой отправкой — окно по-прежнему держит ровно эти задачи и подпись не сменилась (шаг / «жду» / сдача / освобождение за это время) → иначе пинок устарел и не уходит."""
    zs = _derzhit_okno(Q, c, kto)
    return [z for z, _v, _t in zs] == list(nomera) and _podpis_sostoyaniya(Q, c, kto, zs) == pod


def _pinok_derzhitsya(Q, c, kto, sost, klyuch):
    """Есть состояние пинка окна, задача всё ещё у него и после пинка в очереди нет ни одного действия окна → состояние держим (иначе малый простой после ответа текстом
    стирает его и следующий простой ≥ 10 мин даёт новый пинок вместо освобождения — круг s41)."""
    zap = sost.get(klyuch)
    return bool(isinstance(zap, dict) and zap.get('t') and _derzhit_okno(Q, c, kto) and not _otvet_posle(Q, c, kto, zap['t']))


def prostoj_s_zadachej(stroki, ved, teper, Q, c, sost, zapusk=None, suho=False, propusk=(), porog=PROSTOJ_ZADACHA_MIN, otvet=PROSTOJ_OTVET_MIN, pinok_min=PINOK_MIN, hod_tekst=None):
    """Z180-ochered-s37 (директор 05:50; окна c6 18 мин и c7 20 мин стояли с взятой задачей без «жду»: пул «вторую не выдаём», напоминания нет).
    «Взятая» = vzyata без zhdet_prichina ИЛИ активная проверка priemka_proverka окна. Простой окна ≥ porog (1, Z2490) мин с такой задачей → один пинок «У тебя взята Z…: первая строка. Продолжай сейчас…» на состояние (ключ: окно + Z + версия взятия;
    то же состояние — повтор не раньше pinok_min мин, новое взятие / шаг / «жду» — пинок сразу; перед отправкой состояние перепроверяется, устаревший отменяется;
    ведущим, окнам машин из propusk и окнам, где работа идёт, не шлём). Через otvet (30) мин после пинка без sdana / osvobozhdena / zhdet / vzyata / priemka-verdikt окна
    (текст в окне и движение экрана ответом не считаются) — Q.osvobodit(«простой с задачей») → готова; активную проверку закрывает Q.priemka_otpustit. Окна, чьи взятые все в «жду», не трогаются.
    suho — очередь только на чтение, окну и в состояние не пишет. → [dict(okno, z=[Z…], napr, minuty, itog, osvobozhdeno, hod)]."""
    vedushchie = {Q.kto_norm(korotkoe(v[1])) for v in (ved or {}).values() if v and len(v) > 1}
    okna = {}
    for s in stroki:
        okna.setdefault(Q.kto_norm(korotkoe(s['okno'])), s)
    rows, derzhim = [], set()
    for kto, s in okna.items():
        if s['vid'] != 'prostoj' or not dostig_poroga(s['minuty'], porog) or kto in vedushchie or s['mashina'] in propusk:
            if _pinok_derzhitsya(Q, c, kto, sost, PSZ + kto) and kto not in vedushchie and s['mashina'] not in propusk:
                derzhim.add(PSZ + kto)      # Z180-ochered-s41: ответ ТЕКСТОМ двигает экран и простой становится < порога — состояние пинка не стираем, пока в очереди нет действия окна
            continue
        zs = _derzhit_okno(Q, c, kto)
        if not zs:
            continue
        stoit = min(s['minuty'], (teper - min(t for _z, _v, t in zs)) / 60)      # простой С ЗАДАЧЕЙ: не дольше, чем она у окна без событий (только что выданная задача окну не «простой»)
        if stoit < porog:
            if _pinok_derzhitsya(Q, c, kto, sost, PSZ + kto):
                derzhim.add(PSZ + kto)
            continue
        klyuch = PSZ + kto
        derzhim.add(klyuch)
        nomera = [z for z, _v, _t in zs]
        pod = _podpis_sostoyaniya(Q, c, kto, zs)      # Z2490: ключ пинка = окно + Z + версия взятия (id последних событий окна)
        proverka = all(v == 'priemka' for _z, v, _t in zs)      # у окна только активная проверка сдачи (s5) — текст про продолжение проверки
        napr = ''
        r0 = c.execute('SELECT napr FROM zadachi WHERE z=?', (nomera[0],)).fetchone()
        if r0:
            napr = str(r0['napr'])
        row = dict(okno=kto, z=nomera, napr=napr, minuty=s['minuty'], itog='', osvobozhdeno=False, hod='')
        zap = sost.get(klyuch)
        if isinstance(zap, dict) and zap.get('z') and [x[0] for x in zap['z']] != nomera and not _otvet_posle(Q, c, kto, zap['t']):      # Z2490: пара (окно, Z) другая — счёт пинков начинается заново
            zap = None
            if not suho:
                sost.pop(klyuch, None)
        if isinstance(zap, dict) and zap.get('t'):
            proshlo = (teper - zap['t']) / 60
            tl = zap.get('tl') or zap['t']      # время последнего пинка (Z2490: их два)
            chislo = int(zap.get('n') or 1)
            ot_poslednego = teper - tl >= pinok_min * 60
            ved_itog = ''
            if proshlo < otvet and chislo < PSZ_PINKOV_VEDUSHCHEMU and ot_poslednego and not _otvet_posle(Q, c, kto, zap['t']):
                if suho or zapusk is None:
                    row['itog'] = 'сухо: написал бы окну второй пинок'
                else:
                    cmd = komanda_pinka(s['okno'], tekst_prostoya_s_zadachej(kto, nomera, s['minuty'], pervaya_stroka_zadachi(c, nomera[0]), chislo + 1, proverka))
                    if not _pinok_aktualen(Q, c, kto, nomera, pod):      # Z2490: состояние окна сменилось, пока собирали пинок — устаревший не шлём
                        row['itog'] = 'пинок отменён: состояние окна сменилось'      # состояние первого пинка держим: следующий круг сам увидит ответ окна и снимет его
                    else:
                        rc = zapusk(s['mashina'], cmd, '')
                        if rc == 0:
                            zap = dict(zap, n=chislo + 1, tl=teper)
                            sost[klyuch] = zap
                            sost[PSZ_T + kto] = teper
                            row['itog'] = f'пинок {chislo + 1} отправлен'
                        else:
                            row['itog'] = f'второй пинок не дошёл (код {rc})'
            elif proshlo < otvet and not _otvet_posle(Q, c, kto, zap['t']):
                row['itog'] = f'пинок {int(proshlo)} мин назад — ждём ответа'
            if (chislo >= PSZ_PINKOV_VEDUSHCHEMU and not zap.get('ved') and (ot_poslednego or proshlo >= otvet) and not _otvet_posle(Q, c, kto, zap['t'])
                    and not okno_pisalo_posle(hod_tekst, kto, teper, min(int(proshlo) + 1, 24 * 60 - 1))):      # Z2490: два пинка без действия в очереди и без строки в ХОД → ведущему направления задачи (не директору), один раз на пару
                adr = ((ved or {}).get(int(napr)) or (ved or {}).get(napr)) if napr else None
                if suho or zapusk is None:
                    ved_itog = f'сухо: написал бы ведущему №{napr}'
                elif not adr:
                    ved_itog = f'ведущий направления {napr} не определён'
                else:
                    tx = (f'[обход рабочих] окно {kto} ({s["mashina"]}) стоит {s["minuty"]} мин с взятой {", ".join(nomera)} и не ответило на {chislo} пинка подряд (ни одного действия в очереди и ни одной строки в ХОД). '
                          f'Задача {nomera[0]}: {pervaya_stroka_zadachi(c, nomera[0])} — обход освободит её сам («{PSZ_PRICHINA}»), если окно не ответит; посмотри окно.')
                    cmd = komanda_pinka(adr[1], tx, zanyato_ok=True)
                    if not _pinok_aktualen(Q, c, kto, nomera, pod):      # Z2490: окно за это время двинулось — ведущему не пишем
                        ved_itog = f'ведущему №{napr}: отменено, состояние окна сменилось'
                    else:
                        rc = zapusk(adr[0], cmd, '')
                        if rc == 0:
                            zap = dict(zap, ved=teper)
                            sost[klyuch] = zap
                            ved_itog = f'ведущему №{napr}: отправлено'
                        else:
                            ved_itog = f'ведущему №{napr}: не дошло (код {rc})'
            if row['itog']:
                pass
            elif _otvet_posle(Q, c, kto, zap['t']):
                row['itog'] = 'окно ответило после пинка'      # только действие в очереди; ответ текстом в окне (экран двигался) ответом не считается — иначе окно пинают по кругу и не освобождают
                derzhim.discard(klyuch)
            else:
                otv = int(proshlo)
                itogi = []
                for z, vid, _t in zs:
                    pr = f'{PSZ_PRICHINA}: окно {kto} {s["minuty"]} мин без шага, пинок {otv} мин назад без ответа'
                    if suho:
                        itogi.append(f'{z} — сухо: освободил бы')
                        continue
                    try:
                        if vid == 'priemka':
                            Q.priemka_otpustit(c, z, kto, pr, teper=int(teper))
                        else:
                            Q.osvobodit(c, z, 'obhod', pr, teper=int(teper))
                        itogi.append(f'{z} — освобождена' + (' (проверка закрыта)' if vid == 'priemka' else ''))
                        row['osvobozhdeno'] = True
                    except Exception as e:      # noqa: BLE001
                        itogi.append(f'{z} — ОШИБКА {type(e).__name__}: {e}'[:160])
                row['itog'] = '; '.join(itogi)
                if row['osvobozhdeno']:
                    row['hod'] = f'❗ окно {kto} стояло {s["minuty"]} мин с взятой {", ".join(nomera)} и не ответило на пинок {otv} мин — задача освобождена кодом («{PSZ_PRICHINA}»), вернулась в готовые'
                    derzhim.discard(klyuch)
            if ved_itog:
                row['itog'] = (row['itog'] + '; ' if row['itog'] else '') + ved_itog
        elif teper - float(sost.get(PSZ_T + kto, 0) or 0) < pinok_min * 60 and (sost.get(PSZ_SIG + kto) or {}).get('pod', pod) == pod:      # Z2490: то же состояние — не чаще PINOK_MIN; новое взятие / шаг / «жду» — пинок сразу
            row['itog'] = f'пинали меньше {pinok_min} мин назад'
        elif suho or zapusk is None:
            row['itog'] = 'сухо: написал бы окну'
        else:
            cmd = komanda_pinka(s['okno'], tekst_prostoya_s_zadachej(kto, nomera, s['minuty'], pervaya_stroka_zadachi(c, nomera[0]), 1, proverka))
            if not _pinok_aktualen(Q, c, kto, nomera, pod):      # Z2490: между расчётом и отправкой окно двинулось (шаг / «жду» / сдача) — пинок устарел, не шлём
                row['itog'] = 'пинок отменён: состояние окна сменилось'
                derzhim.discard(klyuch)
            else:
                rc = zapusk(s['mashina'], cmd, '')
                if rc == 0:
                    sost[klyuch] = dict(t=teper, z=[list(x[:2]) for x in zs], n=1, tl=teper, pod=pod)
                    sost[PSZ_T + kto] = teper
                    sost[PSZ_SIG + kto] = dict(pod=pod, t=teper)
                    row['itog'] = 'пинок отправлен'
                else:
                    row['itog'] = f'не дошло (код {rc})'
                    derzhim.discard(klyuch)
        rows.append(row)
    if not suho:
        for k in [k for k in sost if isinstance(k, str) and k.startswith(PSZ) and k not in derzhim and k[len(PSZ):] in okna]:      # окно видно и уже не «простой + взятая» (или ответило / освобождено)
            del sost[k]
    return rows


def prostoj_s_zadachej_obhoda(stroki, ved, zapusk, sost, teper, suho=False, propusk=(), hod_tekst=None):
    """Обёртка для main: очередь — только на router; любой сбой — в строку, обход идёт дальше. → (строки, ошибка|None)."""
    try:
        import ochered_rabochih as Q
        if not Q.dostupna():
            return [], None
        return prostoj_s_zadachej(stroki, ved, teper, Q, (Q.otkryt_chtenie() if suho else Q.otkryt()), sost, zapusk=zapusk, suho=suho, propusk=propusk, hod_tekst=hod_tekst), None
    except Exception as e:      # noqa: BLE001
        return [], f'{type(e).__name__}: {e}'[:200]


AVTOSDAT_MIN = 60      # Z180-f3-avtosdat: строки ХОД «СДАЛ Z…» за последний час
SDAT_SLOVO = re.compile(r'\b(?:СДАЛ[АИ]?|СДАН[АОЫ]?)\b', re.I)
SDAT_NE = re.compile(r'(?i)\bне\s+(?:\S+\s+)?$')      # «не сдал», «не полностью сдано» — не сдача
SDAT_CHASTICHNO = re.compile(r'(?i)(?:частичн\w*|часть|подготовк\w*|этап\w*|шаг\w*|черновик\w*|схем\w*)\s+$')      # «ПОДГОТОВКА СДАНА (код — после SHA)» — часть, не вся задача (живая проба 30.12 12:16, a12 Z458)
SDAT_BLIZKO = 30      # Z и слово сдачи — рядом: не дальше 30 знаков, без «;», скобок и конца предложения между ними («Z415 (взята; замер 12:00). Приёмки q10 сданы» — не сдача Z415)


SDAT_SPISOK = re.compile(r'(?i)^\s*(?:,|/|\+|и|а\s+также)?\s*$')      # Z3974: между номерами ОДНОГО списка — только запятая, «и», «/», «+» («Z430 и Z431 СДАНЫ», «СДАЛ Z1, Z2»); любой другой текст — уже другая мысль


def _gap_blizko(gap):
    return len(gap) <= SDAT_BLIZKO and not re.search(r'[;()]|\.\s', gap)


# Z4122 (замечание 2 приёмки Z3974, p18): диапазон номеров «Z1983–Z1987 сданы», «сданы Z2266–2268», «Z1983-Z1987», «Z10…Z12» — ОДИН элемент списка, который разворачивается во все номера;
# раньше «–» не входило в список, и начало диапазона терялось. Дефис — только «Z…-Z…» (у «Z3954-приёмка», «Z180-ochered-s55» дефис — часть имени задачи); длинное тире «—» — не диапазон (в ХОД
# это «Z2648 — 3 поломки»). Диапазон задом наперёд или длиннее SDAT_DIAPAZON — не засчитывается целиком (ни один номер). Чужие номера из середины диапазона отсеет avtosdat: сдаёт только исполнитель.
SDAT_DIAPAZON = 30
HOD_Z_DIAPAZON = re.compile(r'\bZ(\d+)(?:(?:–|…|\.\.)Z?|\s*(?:–|…|\.\.)\s*Z|-Z)(\d+)\b', re.I)      # с пробелами вокруг тире — только с «Z» справа: «Z1983 – 5 поломок» не диапазон


def _nomera_v_stroke(tek):
    """Номера строки по порядку: [(начало, конец, [Z…])]. Диапазон — один элемент со всеми номерами (или пустым списком, если он негодный); остальные Z — как HOD_Z."""
    el = []
    for m in HOD_Z_DIAPAZON.finditer(tek):
        a, b = m.group(1), m.group(2)
        if len(b) < len(a):      # «Z2266–68» — конец без старших цифр
            b = a[:len(a) - len(b)] + b
        a, b = int(a), int(b)
        el.append((m.start(), m.end(), [f'Z{n}' for n in range(a, b + 1)] if 0 < b - a <= SDAT_DIAPAZON else []))
    zanyato = [(s, e) for s, e, _ in el]
    for m in HOD_Z.finditer(tek):
        if not any(s <= m.start() < e for s, e in zanyato):
            el.append((m.start(), m.end(), ['Z' + m.group(0)[1:]]))
    return sorted(el)


def z_u_slova_sdachi(tek):
    """Номера Z, которые строка ХОД называет сданными. Z3974 (01.01 11:36, «Z3956 сдана, Z3912 в ожидании Z3911» засчитало сданной и Z3912): каждое слово сдачи берёт номера ОДНОГО списка рядом с собой,
    а не все Z в пределах 30 знаков. Причастие (СДАНА/СДАНО/СДАНЫ) согласуется с номером — ищем номера ДО слова, и только если их нет — сразу ПОСЛЕ («СДАНО Z458»); глагол (СДАЛ/СДАЛА/СДАЛИ) —
    наоборот: «СДАЛ Z440», а без номера после — «Z430 СДАЛ». Список — номера через запятую/«и»/«/»/«+»; номер за другим текстом («Z3912 в ожидании») в список не входит. «не сдал», «частично сдано» — не сдача.
    Z4122 (замечание 1 приёмки Z3974, p18): причастие с номером ВПЛОТНУЮ справа («ВЗЯЛ Z500 · СДАНО Z430», «Z3912 в ожидании, сдана Z3956») берёт правый номер, если левый отделён от слова не только
    пробелами — ближайший к слову сдачи, а не первый в строке; «Z430 сдана» / «Z430 и Z431 сданы Z432» (левый вплотную) — как раньше, левый. Диапазоны — см. _nomera_v_stroke."""
    itog = set()
    zs = _nomera_v_stroke(tek)
    for mm in SDAT_SLOVO.finditer(tek):
        pre = tek[:mm.start()]
        if SDAT_NE.search(pre) or SDAT_CHASTICHNO.search(pre):
            continue
        do = [z for z in zs if z[1] <= mm.start()]
        posle = [z for z in zs if z[0] >= mm.end()]

        def spisok_do():
            if not do or not _gap_blizko(tek[do[-1][1]:mm.start()]):
                return []
            res, i = [do[-1]], len(do) - 2
            while i >= 0 and SDAT_SPISOK.match(tek[do[i][1]:res[-1][0]]):
                res.append(do[i])
                i -= 1
            return res

        def spisok_posle():
            if not posle or not _gap_blizko(tek[mm.end():posle[0][0]]):
                return []
            res, i = [posle[0]], 1
            while i < len(posle) and SDAT_SPISOK.match(tek[res[-1][1]:posle[i][0]]):
                res.append(posle[i])
                i += 1
            return res

        prichastie = mm.group(0).lower().startswith('сдан')
        vplotnuyu = bool(posle) and not tek[mm.end():posle[0][0]].strip()      # «СДАЛ Z440» — номер сразу за глаголом (только пробелы)
        levyj_vplotnuyu = bool(do) and not tek[do[-1][1]:mm.start()].strip()      # «Z430 сдана» — номер сразу перед словом
        if prichastie:
            sprava_ryadom = bool(posle) and re.fullmatch(r'\s*:?\s*', tek[mm.end():posle[0][0]]) is not None      # «СДАНО Z430», «СДАНО: Z430»
            vybor = (spisok_posle() if sprava_ryadom and not levyj_vplotnuyu else []) or spisok_do() or spisok_posle()
        else:
            vybor = (spisok_posle() if vplotnuyu else []) or spisok_do() or spisok_posle()
        for el in vybor:
            itog.update(el[2])
    return itog


def avtosdat(hod_tekst, teper, Q, c, minut=AVTOSDAT_MIN, suho=False):
    """Z180-f3-avtosdat (за час «уже взята» ×14: окна сдали в ХОД, а очередь не знала): строка ХОД «<окно> … СДАЛ/СДАНА/СДАНО Zn», где Zn в очереди ВЗЯТА ЭТИМ ЖЕ окном (автор строки) → sdat Zn --kto окно.
    Чужая Z, Z не взята (на приёмке / принята / готова) — молча; СДАЛ старше последней ВЗЯЛ той же Z (задачу вернули и взяли заново) — не сдача; «не сдал» — не сдача.
    suho — ничего не пишет, только что сдал бы. → [dict(okno, z, tekst, itog)]; сбой одной сдачи — в itog, остальные идут дальше."""
    seichas = minuta_londona(teper)
    rows, videli = [], set()
    for ln in (hod_tekst or '').splitlines():
        ln = ln.strip()
        m = HOD_VREMYA.match(ln)
        if not m:
            continue
        vozr = (seichas - (int(m.group(1)) * 60 + int(m.group(2)))) % 1440
        if vozr > minut:
            continue
        tek = ln[m.end():]
        av = RE_AVTOR_HOD.match(tek)
        zs = z_u_slova_sdachi(tek)
        if not zs:      # есть Z — значит есть и слово: автор строки найден
            continue
        if not av:      # Z180-ochered-s40: автор — не окно (номер, слово) — строку не считаем
            continue
        kto = Q.kto_norm(av.group(1))
        for z in sorted(zs):
            if (kto, z) in videli:
                continue
            r = c.execute('SELECT * FROM zadachi WHERE z=?', (z,)).fetchone()
            if not r or r['sost'] != 'vzyata' or Q.kto_norm(r['ispolnitel']) != kto:
                continue
            ev = c.execute("SELECT t FROM sobytiya WHERE z=? AND dejstvie='vzyata' ORDER BY id DESC LIMIT 1", (z,)).fetchone()
            if ev and vozr > (teper - ev['t']) / 60 + 1:      # СДАЛ раньше, чем её взяли заново
                continue
            videli.add((kto, z))
            rez = f'сдана по строке ХОД [{m.group(1)}:{m.group(2)}]: ' + tek.strip()[:200]
            if suho:
                itog = 'сухо: сдал бы'
            else:
                try:
                    Q.sdat(c, z, kto, rez, teper=teper)
                    itog = 'сдана (на приёмке)'
                except Exception as e:      # noqa: BLE001
                    itog = f'ОШИБКА {type(e).__name__}: {e}'[:200]
            rows.append(dict(okno=kto, z=z, tekst=rez, itog=itog))
    return rows


def avtosdat_obhoda(hod_tekst, teper, suho=False):
    """Обёртка для main: очередь — только на router; любой сбой — в строку, обход идёт дальше. → (строки, ошибка|None)."""
    try:
        import ochered_rabochih as Q
        if not Q.dostupna():
            return [], None
        return avtosdat(hod_tekst, teper, Q, (Q.otkryt_chtenie() if suho else Q.otkryt()), suho=suho), None
    except Exception as e:      # noqa: BLE001
        return [], f'{type(e).__name__}: {e}'[:200]


def avtopriem_obhoda(teper, suho=False, okr=None):
    """Z180-ochered-s53: периодический автоприём по PASS (avtopriem.py) — каждый круг обхода, но ТОЛЬКО при включённом ключе (по умолчанию выкл, включает директор); suho и ключ выкл — ничего не делает
    и по ssh не ходит (сухой список — ochered-rabochih avtopriem). Очередь — только на router; любой сбой — в строку, обход идёт дальше. → (строки, ошибка|None)."""
    try:
        import ochered_rabochih as Q
        import avtopriem as A
        if suho or not A.klyuch_vkl() or not Q.dostupna():
            return [], None
        propusk, otmecheno = [], []
        prinyato = A.primenit(Q.otkryt(), okr or A.Udalennoe(), teper=teper, propushcheno=propusk, otmecheno=otmecheno)
        return ([A.stroka_prinyatiya(d) for d in prinyato] + [f'нужен ведущий: {d["z"]} — {d["prichina"]}' for d in propusk]
                + [f'проверена, можно вливать: {d["z"]}, SHA {d["sha"]}' for d in otmecheno]), None
    except Exception as e:      # noqa: BLE001
        return [], f'{type(e).__name__}: {e}'[:200]


PUSTO_PINOK_MIN = 60       # Z436: повтор пинка ведущему про пустую очередь — не чаще раза в час на направление
PUSTO_DIR_MIN = 20         # …а если очередь так и пуста через 20 мин после пинка — ❗ директору
PUSTO_PUNKTOV = 5
SVERKA_KOM = ('d=$(ls -dt ~/remlab-logs/T-*-sverka 2>/dev/null | head -1); for f in "$d"/napr-[1-7].md; do [ -f "$f" ] && { echo "=== NAPR ${f##*/napr-}"; cat "$f"; }; done; '
              'echo "=== SVODKA"; cat ~/.local/state/remlab/svodka-obhoda.md 2>/dev/null')      # pakardev: файлы сверки направлений napr-K.md (самая свежая папка T-*-sverka) и сводка обхода
RE_SVODKA_NAPR = re.compile(r'^\s*([1-7])\.\s(.*)$', re.M)
RE_PROCENT = re.compile(r'—\s*(\d{1,3})\s*%')
RE_IZ = re.compile(r'(\d+)\s+из\s+(\d+)')      # 30.12 11:25 сводка перешла с «— 88 %» на «в main 11 из 23»: берём оба вида
RE_NE_NACHATO = re.compile(r'(?i)не\s+начат')
RE_PUNKT = re.compile(r'^\s*(?:\d+[.)]\s|\|\s*\d+\s*\||[-*•]\s)')      # пункт сверки: «5. …», «| 5 | …», «- …» (napr-1…7.md, 30.12); строки без маркера — шапки, легенда, итоги
RE_NE_PUNKT = re.compile(r'(?i)^(?:итог\w*|пунктов|запас\w*|легенд\w*|метки|не\s+начато\b)')      # итоговая строка или легенда после маркера («- Не начато → в очередь: 1 …»)
RE_ZHDET_VLADELCA = re.compile(r'(?i)жд[её]т\s+(?:слова\s+|решения\s+)?владельца')
RE_UZHE_V_OCHEREDI = re.compile(r'(?i)(?:в\s+очеред\w+(?:\s+кодом)?(?:\s*№\s*\d+)?|очередь|→|положен\w*)\s*:?\s*Z\d{2,4}|не\s+планируется|решает\s+владелец|слов\w*\s+владельца')      # «не начато → в очередь Z163-…», «→Z177-q5», «положено Z441», «не планируется» — пункт уже в очереди или не наш (живая проба 30.12: 18 из 31 пункта)


def procenty_napravlenij(svodka):
    """«3. Кабинет (c2) — 84 %: …» или «3. Кабинет (c2) — в main 15 из 44: …» в svodka-obhoda.md → {3: 84}, {3: 34}; строка без процента и без «X из Y» — направления нет в словаре (процент неизвестен)."""
    res = {}
    for n, tail in RE_SVODKA_NAPR.findall(svodka or ''):
        m = RE_PROCENT.search(tail)
        z = RE_IZ.search(tail)
        if m:
            res[int(n)] = int(m.group(1))
        elif z and int(z.group(2)) > 0:
            res[int(n)] = int(100 * int(z.group(1)) / int(z.group(2)))
    return res


def punkty_ne_nachato(tekst, kolvo=PUSTO_PUNKTOV):
    """Строки файла сверки направления со словами «не начато», кроме «ждёт владельца»: → [короткий текст пункта] (маркеры списка и таблицы срезаны, до 90 знаков)."""
    res = []
    for ln in (tekst or '').splitlines():
        if RE_PUNKT.match(ln) and RE_NE_NACHATO.search(ln) and not RE_ZHDET_VLADELCA.search(ln) and not RE_UZHE_V_OCHEREDI.search(ln):
            t_ = re.sub(r'^[\s|>*#\-•\d.)]+', '', ln).strip(' |')
            if RE_NE_PUNKT.match(t_):
                continue
            res.append(t_[:90] + ('…' if len(t_) > 90 else ''))
    return res[:kolvo]


def razbor_sverki(vyvod):
    """Вывод SVERKA_KOM → ({N: процент}, {N: текст napr-N.md})."""
    chasti = re.split(r'^=== (NAPR \d\S*|SVODKA)\s*$', vyvod or '', flags=re.M)
    sverka, svodka = {}, ''
    for i in range(1, len(chasti) - 1, 2):
        if chasti[i] == 'SVODKA':
            svodka = chasti[i + 1]
        else:
            sverka[int(chasti[i].split()[1][0])] = chasti[i + 1]
    return procenty_napravlenij(svodka), sverka


def pustaya_ochered(zapas, pct, sverka, ved, zapusk, sost, teper, suho=False):
    """Z436 (владелец TG 1084: «задач почти нет, а направления не 100 %»): очередь направления пуста (нет готовых и возвращённых), по сводке оно <100 %, а в его файле сверки есть пункты «не начато» без «ждёт владельца» →
    пинок ведущему «положи в очередь: пункты …» (раз в час); очередь пуста ещё PUSTO_DIR_MIN мин после пинка (не дошёл — от первого замера) — ❗ директору. Очередь снова непуста / направление 100 % / пунктов нет — счёт сбрасывается.
    suho — только строки, ни пинка, ни состояния. → [dict(napr, pct, punkty, itog, dir|None, kl)]."""
    rows = []
    for n in range(1, 8):
        kl = f'pust {n}'
        d = (zapas or {}).get(n)
        punkty = punkty_ne_nachato((sverka or {}).get(n, ''))
        p_ = (pct or {}).get(n)
        if not d or d['zapas'] != 0 or (p_ is not None and p_ >= 100) or not punkty:      # процент неизвестен (формат сводки сменился) — пункты «не начато» в сверке сами говорят, что 100 % нет
            if not suho:
                sost.pop(kl, None)
            continue
        st = dict(sost.get(kl)) if isinstance(sost.get(kl), dict) else {'t': teper}
        pct_t = f'{p_} %' if p_ is not None else 'не 100 %'
        row = dict(napr=n, pct=p_, pct_t=pct_t, punkty=punkty, itog='', dir=None, kl=kl)
        adr = ved.get(n) or ved.get(str(n))
        if suho:
            row['itog'] = 'сухо: пинок ведущему не шлём'
        elif not adr:
            row['itog'] = 'ведущий не определён'
        elif st.get('pinok') and teper - st['pinok'] < PUSTO_PINOK_MIN * 60:
            row['itog'] = 'недавно пинали'
        else:
            tx = (f'[обход рабочих] очередь направления {n} пуста, а направление готово на {pct_t} (сводка): положи в очередь (ochered-rabochih dobavit … {n}) пункты «не начато» из сверки: '
                  + '; '.join(punkty) + ' — или напиши в ХОД, что направление ждёт владельца (владелец TG 1084).')
            rc = zapusk(adr[0], komanda_pinka(adr[1], tx, zanyato_ok=True), '')
            row['itog'] = 'отправлено' if rc == 0 else f'не дошло (код {rc})'
            if rc == 0:
                st['pinok'] = teper
        ot = st.get('pinok') or st['t']
        if not suho and teper - ot >= PUSTO_DIR_MIN * 60:
            row['dir'] = (f'❗ очередь направления {n} пуста уже {int((teper - ot) // 60)} мин при {pct_t}: ведущий не положил пункты сверки («{punkty[0]}»' + (f' и ещё {len(punkty) - 1}' if len(punkty) > 1 else '')
                          + ') — положить в очередь или записать в ХОД, что направление ждёт владельца')
        if not suho:
            sost[kl] = st
        rows.append(row)
    return rows


def pustaya_ochered_obhoda(zapusk, zapusk_vyvod, ved, sost, teper, suho=False):
    """Обёртка для main: очередь — только на router, файлы — pakardev; любой сбой — строка ошибки, обход идёт дальше. → (rows, ошибка|None)."""
    try:
        import ochered_rabochih as Q
        if not Q.dostupna():
            return [], None
        rc, out = zapusk_vyvod('pakardev', SVERKA_KOM, '')
        if rc != 0:
            return [], f'файлы сверки/сводки не прочитаны (код {rc})'
        pct, sverka = razbor_sverki(out)
        return pustaya_ochered(Q.zapas(Q.otkryt_chtenie() if suho else Q.otkryt()), pct, sverka, ved, zapusk, sost, teper, suho=suho), None
    except Exception as e:      # noqa: BLE001
        return [], f'{type(e).__name__}: {e}'[:200]


def modul_svodki():
    import svodka_prostoev
    return svodka_prostoev


def okna_priemki(stroki, ved):
    """Z180-ochered-s3b: число рабочих окон по направлениям — предел готовых приёмок (окон × 2); сбой подсчёта не должен ронять обход (тогда предел по умолчанию)."""
    try:
        return modul_priemki().okna_po_napravleniyam(stroki, ved)
    except Exception:      # noqa: BLE001
        return None


def prostoyat_priemki(stroki, ved):
    """Z180-ochered-s30: простаивающие ≥10 мин рабочие окна по направлениям — вторая часть предела готовых приёмок; сбой подсчёта не должен ронять обход."""
    try:
        return modul_priemki().prostoyat_po_napravleniyam(stroki, ved)
    except Exception:      # noqa: BLE001
        return None


def modul_priemki():
    """Z180-ochered-s3: приёмка задачами — отдельный модуль (сам импортирует этот файл, поэтому — лениво)."""
    import priemka_zadachami
    return priemka_zadachami


def modul_verdiktov():
    """Z180-ochered-s10: вердикты приёмки ведущему пачкой и эскалации — отдельный модуль (сам импортирует этот файл, поэтому — лениво)."""
    import priemka_verdikty
    return priemka_verdikty


def modul_vozvrata():
    """Z180-f3-vozvrat-zavisshih: возврат взятой обходом и не доведённой до окна задачи — отдельный модуль (он сам импортирует этот файл, поэтому — лениво)."""
    import vozvrat_zavisshih
    return vozvrat_zavisshih


def modul_vzyatoj():
    """Z180-ochered-s18: взятая окном и молчащая ≥ 60 мин задача → окну строка «пометь ждёт или сдай» — отдельный модуль (лениво, как соседние)."""
    import vzyata_bez_raboty
    return vzyata_bez_raboty


def svodka_obhoda(stroki, ved, hod, hod_tekst, zapusk_vyvod, sost, teper, propusk=(), suho=False):
    """Z180-f3-svodka-prostoev: тонкая обёртка (модуль грузится лениво; любой сбой — строка ошибки, обход идёт). → (результат | None, ошибка | None)."""
    try:
        return modul_svodki().svodka_prostoev_obhoda(stroki, ved, hod, hod_tekst, zapusk_vyvod, sost, teper, propusk=propusk, suho=suho)
    except Exception as e:      # noqa: BLE001
        return None, f'{type(e).__name__}: {e}'[:200]


def modul_sbornoj():
    """Z180-f3-avtosbornaya: сигнал заливки — отдельный модуль signal_sbornoj.py (он сам импортирует этот файл, поэтому — лениво)."""
    import signal_sbornoj
    return signal_sbornoj


def modul_avtosborki():
    """Z180-ochered-s56: общая пачка директора и запись сдачи после PASS — avtosborka_c1.py (он импортирует этот файл, поэтому — лениво)."""
    import avtosborka_c1
    return avtosborka_c1


def modul_zhdet():
    """Z180-ochered-s22: автоматический zhdet по подтверждённому событию — модуль zhdet_po_sobytiyu.py (он сам импортирует этот файл, поэтому — лениво)."""
    import zhdet_po_sobytiyu
    return zhdet_po_sobytiyu


def modul_mesto():
    """Z180-ochered-s19: место на дисках всех машин — отдельный модуль mesto_mashin.py (лениво, как соседи)."""
    import mesto_mashin
    return mesto_mashin


def mesto_mashin_obhoda(zapusk4, stroki, sost, teper, suho, pisat_dir, bot, pech=print):
    """Z180-ochered-s19: строка «место: …» в каждый обход; < 5 ГБ — ❗ директору в ХОД, < 2 ГБ — ещё владельцу ботом; любой сбой — строка ошибки, обход идёт.
    zapusk4(машина, команда) → (код, вывод) с таймаутом 4 с; pisat_dir([(ключ, текст)], раз_в_мин); bot(текст) → ушло ли. В сухом режиме ничего не пишет и не шлёт."""
    try:
        for ln in modul_mesto().obhod(zapusk4, stroki, sost, teper, suho, pisat_dir, bot):
            pech(ln)
    except Exception as e:      # диск — подсказка, не причина ронять обход
        pech(f'место: ОШИБКА {type(e).__name__}: {e} — обход продолжается')


def pisat_direktoru(stroki_dir, zapusk, sost, teper, raz_min=DIR_RAZ_MIN):
    """❗ директору — строкой в ХОД (pakardev); одну и ту же — не чаще раза в raz_min мин. → [(строка, итог)]."""
    itogi = []
    for kl, tx in stroki_dir:
        if teper - float(sost.get(kl, 0) or 0) < raz_min * 60:
            itogi.append((tx, 'недавно писали'))
            continue
        kom = f'printf %s {shlex.quote("ИИ-директор " + tx)} | python3 {HOD_ZAPIS} zapis'      # метка по Лондону и «одна запись — одна строка» (перенос → « ⏎ ») — в инструменте (n34)
        rc = zapusk('pakardev', kom, '')
        if rc == 0:
            sost[kl] = teper
        itogi.append((tx, 'записано в ХОД' if rc == 0 else f'не записано (код {rc})'))
    return itogi


PUL_OTKAT_NAPOMNIT_MIN = 30      # Z4407: пока пул выключен сам — напоминание в окно директора раз в столько минут
PUL_OTKAT_OKNA = ('пул: откат',)


def pul_otkat_direktoru(vyd_rows, sost, teper, suho=False, run=None, pul_vkl=None):
    """Z4407 (01.01 21:17: пул выключился сам из-за дубля, ❗ лежала только в ХОД, 1 ч 40 мин никто не выдавал, ~20 окон простаивали):
    самовыключение пула (строка круга «пул: откат» с ❗) — СРАЗУ вставкой в окно директора (puls.stroka_direktoru, как пульс и авто-Астра), не только в ХОД; не дошло — повтор в следующий обход;
    пока пул выключен — напоминание раз в PUL_OTKAT_NAPOMNIT_MIN мин («выключен уже N мин»), включили — состояние сбрасывается. pul_vkl — bool | None (None — прочитать vydacha-pul.txt).
    Состояние — в sost ('pul-otkat-t' когда выключился, 'pul-otkat-poslano' последняя удачная отправка, 'pul-otkat-tx' текст). Сухой обход ничего не шлёт. → [(строка, итог)]."""
    if suho:
        return []
    itogi = []
    if run is None:
        import subprocess
        run = subprocess.run
    import puls
    novye = [r['hod'] for r in vyd_rows if r.get('okno') in PUL_OTKAT_OKNA and str(r.get('hod') or '').startswith('❗')]
    if novye:
        sost['pul-otkat-t'] = float(teper)
        sost['pul-otkat-tx'] = novye[0]
        sost['pul-otkat-poslano'] = 0.0
    elif sost.get('pul-otkat-t'):
        if pul_vkl is None:
            import raspredelenie_okon
            pul_vkl = raspredelenie_okon.pul_vkluchen()
        if pul_vkl:
            for k in ('pul-otkat-t', 'pul-otkat-tx', 'pul-otkat-poslano'):
                sost.pop(k, None)
            return itogi
    else:
        return itogi
    poslano = float(sost.get('pul-otkat-poslano') or 0)
    if poslano and teper - poslano < PUL_OTKAT_NAPOMNIT_MIN * 60:
        return itogi
    minut = int((teper - float(sost['pul-otkat-t'])) // 60)
    tx = sost['pul-otkat-tx'] if not poslano else f'❗ ПУЛ ВСЁ ЕЩЁ ВЫКЛЮЧЕН (уже {minut} мин, окна без выдачи): {sost["pul-otkat-tx"].lstrip("❗ ")}'
    prichina = puls.stroka_direktoru(tx, shapka='[пул] ', run=run)
    if prichina == '':
        sost['pul-otkat-poslano'] = float(teper)
    itogi.append((tx, 'вставлено в окно директора' if prichina == '' else f'в окно директора не дошло: {prichina}'))
    return itogi


def pisat_vozvrat(vz_rows, zapusk, sost, teper):
    """Z180-f3-vozvrat-zavisshih: строка «ВОЗВРАТ окно: …» в ХОД по каждой реально возвращённой задаче (у «сухо» строки нет — пишется только настоящий возврат). → [(строка, итог)]."""
    itogi = []
    for r in vz_rows:
        if r.get('hod'):
            itogi += pisat_direktoru([(f'vozvrat-hod {r["okno"]} {r["z"]}', r['hod'])], zapusk, sost, teper, raz_min=0)
    return itogi


def opros(zapusk_vyvod, du_nuzhno=(), du=None):
    """Все машины: zapusk_vyvod(машина, команда, вход) → (код, вывод). → (строки, [❗ про машины без ответа]).
    du_nuzhno — машины, где заодно мерить du /tmp/claude-<uid>; du — словарь, куда кладём {машина: (МБ, путь)} (Z180-n32)."""
    stroki, oshibki = [], []
    ud_kesh = []

    def udal():
        """ps pakardev для ssh-шеллов окон — один раз за проход, только когда понадобился; нет ответа — None (такие ssh остаются «неизвестно»)."""
        if not ud_kesh:
            try:
                rc_, out_ = zapusk_vyvod('pakardev', 'bash -s', SZ.SNIPPET_UDALENNYE)
                ud_kesh.append(SZ.razbor_udalennye(out_) if rc_ == 0 and SZ else None)
            except Exception:  # noqa: BLE001
                ud_kesh.append(None)
        return ud_kesh[0]
    for m in MASHINY:
        skript = SNIPPET.replace('\n', '\n' + DU_STROKA + '\n', 1) if m in du_nuzhno else SNIPPET
        rc, out = zapusk_vyvod(m, 'bash -s', skript)
        if du is not None and m in du_nuzhno:
            md = re.search(r'^@@@DU (\d+) (\S+)', out, re.M)
            if md:
                du[m] = (int(md.group(1)), md.group(2))
        if rc != 0 or '@@@NOW' not in out:
            oshibki.append(f'{m}: не опрошена (код {rc}) — окон этой машины в таблице НЕТ')
            continue
        stroki += sobrat(m, out, udal)
    return stroki, oshibki


WAIT = re.compile(r'(жду|ждёт|ждем|ждём|не дождал|очеред|heavy-slot|prepush|досчит|прогон .* идёт|проверк)', re.I)      # как у старого скрипта (владелец 10.12 TG 5012/5014/5016)
WFILE = '~/.local/state/remlab/zhdet-proverok.json'
ZHDET_MIN = 30


def zhdet_proverok(stroki, sost, teper):
    """Сколько минут подряд у окна одна и та же последняя строка про ожидание проверок. Проставляет s['wait'] (мин; None — не ждёт); → новое состояние {окно: {last, t}}."""
    novoe = {}
    for s in stroki:
        s['wait'] = None
        if s['last'] and WAIT.search(s['last']):
            kluch = f'{s["mashina"]} {s["okno"]}'
            nach = sost.get(kluch, {}).get('t', teper) if sost.get(kluch, {}).get('last') == s['last'] else teper
            novoe[kluch] = {'last': s['last'], 't': nach}
            s['wait'] = int((teper - nach) // 60)
    return novoe


def chitat_zhdet():
    try:
        return json.load(open(os.path.expanduser(WFILE), encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def zapisat_zhdet(d):
    try:
        put = os.path.expanduser(WFILE)
        os.makedirs(os.path.dirname(put), exist_ok=True)
        json.dump(d, open(put, 'w', encoding='utf-8'), ensure_ascii=False)
    except OSError:
        pass


def podpis(s):
    vid = {'zanyat': 'занят', 'prostoj': f'простаивает {s["minuty"]} мин' + (' (строки «done» нет — минуты от первого вида)' if s.get('zhdet_s') else '') + (f' — фоновый шелл мёртв ({s["shell_mertv"]})' if s.get('shell_mertv') else ''), 'vstavka': 'ждёт ввода — вставка НЕ отправлена (нажать Enter)', 'dialog': 'диалог Claude — нужен человек',
           'mesto': 'ПРОСТОЙ ИЗ-ЗА МЕСТА (Disk quota exceeded / No space left)', 'sudo': 'ПОМЕХА: ждёт пароль sudo', 'szhatie': 'сжимает контекст (не простой)', 'limit5': f'лимит 5 ч до {s.get("lim5_do") or "?"} — не простой: не будим, задачу не выдаём',
           'vvod': 'в строке ввода набран текст — не трогаю', 'hook': f'ЗАВИС ХУК ({s["minuty"]} мин «running … hook») — Esc окну и ❗ директору', 'fon': 'фоновая работа' + (f' до срока (осталось {s["fon_srok"]} мин)' if s.get('fon_srok') is not None else ' — срок не записан (записать срок и % в ХОД)'), 'zakryt': 'закрыт (оболочка)', 'zhdet': 'ждёт ввода (время простоя неизвестно)'}[s['vid']]
    return vid


def mesto_stroki(stroki, du=None):
    """Z180-n32: строки «❗ МЕСТО <машина> …» — по машине одна (окна с «Disk quota exceeded» / «No space left») и по du /tmp/claude-<uid> > 800 МБ."""
    out = []
    for m in MASHINY:
        okna = sorted(s['okno'].split(':', 1)[-1] for s in stroki if s['mashina'] == m and s['vid'] == 'mesto')
        if okna:
            out.append(f'❗ МЕСТО {m}: в окнах {len(okna)} шт. ({", ".join(okna)}) видно «Disk quota exceeded / No space left» — это НЕ простой рабочих, ведущим строки не шлю; чистить /tmp и место на машине')
        mb = (du or {}).get(m)
        if mb and mb[0] > DU_PORIG_MB:
            out.append(f'❗ МЕСТО {m}: {mb[1]} = {mb[0]} МБ (больше {DU_PORIG_MB} МБ) — на машине растёт временная папка Claude, почистить до квоты')
    return out


def pechat(stroki, oshibki, itogi, pech=print, du=None, lest=None, dir_itogi=None):
    def cnt(m):
        return sum(1 for s in stroki if s['mashina'] == m)
    pech(f'СТРОКА ДЛЯ СВОДКИ (TG 4833): 👷 Окон remlab {len(stroki)}: ' + ' · '.join(f'{m} {cnt(m)}' for m in MASHINY) + f' · свободно {len(prostoi(stroki))} (простой от {PORIG_MIN} мин)')
    for o in oshibki:
        pech(f'❗ {o}')
    for ms in mesto_stroki(stroki, du):
        pech(ms)
    if lest is not None:
        pech(f'=== ЛЕСТНИЦА ПРОСТОЯ: {LEST_OKNU} мин — окну · {LEST_VEDUSHCHEMU} — ведущему с причиной · {LEST_DIREKTORU} — ❗ директору (вопрос — ведущему с {VOPROS_MIN}) ===')
        if not lest:
            pech(f'нет окон, простаивающих ≥ {LEST_OKNU} мин')
        for r in sorted(lest, key=lambda x: -(x['s']['minuty'] or 0)):
            s = r['s']
            pech(f'❗ {s["mashina"]} {s["okno"]}' + (f' ({s["z"]})' if s['z'] else '') + f' → {r["min"]} мин → окну: {r["okno"] or "уже писали"} · ведущему: {r["ved"] or "—"} · директору: {"в строке ниже" if r["dir"] else "—"}')
    else:
        pech('=== ПРОСТОЙ ≥ 5 МИН (окно → ведущий → простой мин → строка ведущему) ===')
        if not itogi:
            pech('нет окон, простаивающих ≥ 5 мин')
    for s, adr, itog in sorted(itogi, key=lambda x: -(x[0]['minuty'] or 0)):
        ved = f'№{adr[0]} {adr[2]}' if adr else 'ведущий не определён'
        pech(f'❗ {s["mashina"]} {s["okno"]}' + (f' ({s["z"]})' if s['z'] else '') + f' → {ved} → {s["minuty"]} мин → {itog}')
    zhdut = [s for s in stroki if (s.get('wait') or 0) >= ZHDET_MIN]
    pech(f'=== ЖДЁТ ПРОВЕРОК ≥ {ZHDET_MIN} МИН (одна и та же строка про ожидание; параллельно — следующая часть задачи) ===')
    if not zhdut:
        pech('нет таких окон')
    for s in sorted(zhdut, key=lambda x: -x['wait']):
        pech(f'❗ {s["mashina"]} {s["okno"]} — ждёт проверок {s["wait"]} мин — {s["last"]}')
    if dir_itogi is not None:
        pech('=== ❗ ДИРЕКТОРУ (строкой в ХОД) ===')
        if not dir_itogi:
            pech('нет')
        for tx, itog in dir_itogi:
            pech(f'{tx} → {itog}')
    pech('=== ВСЕ окна remlab ===')
    for s in sorted(stroki, key=lambda x: (x['mashina'], x['okno'])):
        flag = '❗' if s['vid'] in ('vstavka', 'dialog', 'zhdet', 'mesto', 'sudo') or (s['vid'] == 'fon' and s.get('fon_srok') is None) or (s['vid'] == 'prostoj' and s['minuty'] >= PORIG_MIN) else ' '
        pech(f'{flag} {s["mashina"]} {s["okno"]} — {podpis(s)}' + (f' — {s["last"]}' if s['last'] else ''))
    if not stroki:
        pech('❗ ни одного окна рабочих не найдено')


def chitat_hod(zapusk_vyvod):
    """ХОД с pakardev одним запросом за обход → текст; недоступен (любая ошибка) — '' (обход не падает, окна без ведущего остаются «не определён»)."""
    try:
        rc, out = zapusk_vyvod('pakardev', HOD_CMD, '')
    except Exception:  # noqa: BLE001
        return ''
    return out if rc == 0 and isinstance(out, str) else ''


SNIMOK_OSHIBKA = None      # причина последнего сбоя записи снимков (r14: не глотать молча) — печатается и уходит директору строкой


def zapisat_snimok(stroki, ved, hod):
    """Z180-n33 фаза 2: снимок состояния окон для мер часовой сводки (очередь рабочих, таблица snimki). Только на router и только если очередь доступна;
    сбой обход не роняет (от очереди он не зависит), но причина — в SNIMOK_OSHIBKA и в строке директору. → число записанных окон."""
    global SNIMOK_OSHIBKA
    SNIMOK_OSHIBKA = None
    try:
        import ochered_rabochih as Q
        if not Q.dostupna():
            return 0      # обход запущен не на router: очередь только там (в --snimok это видно в выводе)
        veduschie = {f'{m} {ok}' for m, ok in ved.values()}
        sn = []
        for s in stroki:
            adr = adresat(s, ved, hod)
            sn.append(dict(s, napravlenie=adr[0] if adr else s.get('napravlenie')))
        Q.zapisat_snimki(Q.otkryt(), sn, veduschie=veduschie)
        return len(sn)
    except Exception as e:      # noqa: BLE001
        SNIMOK_OSHIBKA = f'{type(e).__name__}: {e}'[:200]
        return 0


def zagolovok_progona(now=None):
    """Z180-n33 1т (Н3, r14): первая строка каждого прогона — «[ЧЧ:ММ] обход» по Лондону из часов машины (hod_vremya.seychas, не из агента): в obhod-rabochie.log (cron >>) прогоны без времени не привязать к кругу."""
    import hod_vremya
    return f'[{(hod_vremya._aware(now) if now else hod_vremya.seychas()).strftime("%H:%M")}] обход'


SUHIE_REZHIMY = ('--bez-pinkov', '--vydacha-suho', '--snimok', '--sbornaya-suho')      # сухие режимы: замер диска (du-mb) в состояние не пишут (Z180-f2-du-mb); память о ведущих — осознанное исключение (pomnit_vedushchih)


def suhoj_rezhim(argv):
    return any(k in argv for k in SUHIE_REZHIMY)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    bez_pinkov = '--bez-pinkov' in argv
    if '--json' not in argv and '--snimok' not in argv:      # --json читает obhod-sobytie как чистый JSON; --snimok — «сухой» круг фазы 3
        print(zagolovok_progona(), flush=True)      # до опроса: время — старт прогона, а не конец (опрос 4 машин до 1–2 мин)
    sys.path.insert(0, PROEKT + '/tools/direktor/napravleniya')
    import napr

    def zapusk_vyvod(m, kom, vhod):
        rc, out, _ = napr.zapusk(m, kom, vhod, taimaut=90)
        return rc, out

    def zapusk4(m, kom):      # Z180-ochered-s19: df по машинам — таймаут 4 с, чтобы обход не стал дольше
        rc, out, _ = napr.zapusk(m, kom, '', taimaut=modul_mesto().TAIMAUT)
        return rc, out

    def bot_vladelcu(tekst):      # Z180-ochered-s19: владельцу — тем же napr-bot-send на router, что napr-otvet (тема 1)
        rc, _, _ = napr.zapusk('router', f'python3 "$HOME/.local/bin/napr-bot-send" --napr 1 --metka {shlex.quote("💾 Место на диске")} --tema 1', tekst, taimaut=30)
        return rc == 0

    teper = datetime.datetime.now().timestamp()
    sost_du = sostoyanie_pinkov()
    nuzhno = tuple(m for m in MASHINY if teper - sost_du.get(f'du {m}', 0) >= DU_RAZ_MIN * 60)
    du = {}
    stroki, oshibki = opros(zapusk_vyvod, nuzhno, du)
    if du and not suhoj_rezhim(argv):      # проба не должна сдвигать «последний замер» — иначе живой обход пропустит свой (Z180-f2-du-mb)
        sost_du = sostoyanie_pinkov()
        for m in du:
            sost_du[f'du {m}'] = teper
            sost_du[f'du-mb {m}'] = list(du[m])
        zapisat_pinki(sost_du)
    for m in MASHINY:      # между замерами — прошлое значение (раз в 15 мин меряем, а печатаем каждый обход)
        if m not in du and isinstance(sost_du.get(f'du-mb {m}'), list) and len(sost_du[f'du-mb {m}']) == 2:
            du[m] = tuple(sost_du[f'du-mb {m}'])
    if '--vydacha-suho' not in argv:      # проба ничего не пишет
        zapisat_zhdet(zhdet_proverok(stroki, chitat_zhdet(), teper))
    if '--json' in argv:        # для obhod-sobytie (кроме него вызова нет): окна как есть, без пинков; who — «машина имя-окна», как у старого скрипта
        print(json.dumps(dict(rows=[dict(who=f'{s["mashina"]} {s["okno"].split(":", 1)[-1]}', st=(f'простаивает {s["minuty"]} мин — НЕТ МЕСТА (Disk quota exceeded)' if s['vid'] == 'mesto' and s['minuty'] is not None else (f'простаивает {s["mins_done"]} мин' if s['vid'] == 'fon' and s.get('mins_done') is not None else podpis(s))) if s['vid'] != 'zhdet' else 'ждёт ввода', last=s['last'],
                                        wait=s.get('wait'), fon=s.get('fon', False)) for s in stroki], down=[o.split(':')[0] for o in oshibki]), ensure_ascii=False))
        return 0
    itogi = []
    primenit_zhdet(stroki, teper, '--bez-pinkov' not in argv and '--snimok' not in argv and '--vydacha-suho' not in argv)      # сухие режимы минут «с первого вида» не копят
    spisok = prostoi(stroki)
    ved = vedushchie()
    hod_tekst = chitat_hod(zapusk_vyvod) if spisok else ''
    hod = ucheniki_iz_hod(hod_tekst, ved) if spisok else {}
    if '--snimok' in argv:      # «сухой» круг (фаза 3): только снимок окон для мер, ни одной строки окнам, ведущим и директору
        hod = hod or ucheniki_iz_hod(chitat_hod(zapusk_vyvod), ved)
        pomnit_vedushchih(stroki, ved, hod, teper)
        n = zapisat_snimok(stroki, ved, hod)
        import ochered_rabochih as _Q
        if not n and not SNIMOK_OSHIBKA and not _Q.dostupna():
            return (print('снимок: 0 окон — обход запущен не на router, очередь рабочих только там') or 1)
        print(f'снимок: {n} окон' + (f' — ОШИБКА записи: {SNIMOK_OSHIBKA}' if SNIMOK_OSHIBKA else ''))
        return 1 if SNIMOK_OSHIBKA else 0
    if '--sbornaya-suho' in argv:      # проба сигнала заливки на файле-фикстуре: ничего не шлём и не пишем (время «сейчас» — необязательный ЧЧ:ММ по Лондону)
        i = argv.index('--sbornaya-suho')
        if i + 1 >= len(argv):
            return (print('--sbornaya-suho ФАЙЛ [ЧЧ:ММ]') or 2)
        tekst = open(argv[i + 1], encoding='utf-8').read()
        if i + 2 < len(argv) and re.fullmatch(r'\d{1,2}:\d{2}', argv[i + 2]):
            from zoneinfo import ZoneInfo
            h, mi = (int(x) for x in argv[i + 2].split(':'))
            teper = datetime.datetime.now(ZoneInfo('Europe/London')).replace(hour=h, minute=mi, second=0, microsecond=0).timestamp()
        res, osh = modul_sbornoj().sbornaya_obhoda(None, zapusk_vyvod, stroki, ved, hod, {}, teper, suho=True, fajl='@@@MTIME ' + str(teper) + '\n' + tekst)
        print('\n'.join(res['stroki'] + modul_sbornoj().pechat_adresatov(res)) if res else f'сборная: ОШИБКА {osh}')
        return 0
    if '--vydacha-suho' in argv:      # проба фазы 2б на живом журнале (директор: «проба --suho, без выдачи»): ни окнам, ни в очередь, ни в состояние, ни в ХОД; память ведущих только читаем
        sost = sostoyanie_pinkov()
        kesh_vedushchih(stroki, ved, hod, sost, teper, zapis=False)
        vr, osh = vydacha_obhoda(stroki, ved, hod, hod_tekst, None, {}, teper, propuskaemye_mashiny(), suho=True, zapusk_vyvod=zapusk_vyvod)
        print(f'выдача (сухо): окон к выдаче {len(vr)}' + (f' — ОШИБКА {osh}' if osh else '') + ('' if vr or osh else ' (нет окон ≥ 10 мин без ВЗЯЛ/ВЫДАЧА в ХОД за 15 мин или очередь недоступна на этой машине)'))
        for r in vr:
            print(f'  {r["okno"]} (№{r["napr"]}) — {r["itog"]}')
        bv = bez_vydachi(stroki, hod_tekst, ved, hod, teper, pustye={str(r['napr']) for r in vr if r.get('pusta')}, bez_otveta=okna_bez_otveta(stroki, hod_tekst, teper),
                         propusk=propuskaemye_mashiny(), karta=okna_yaml())
        print(bv[1] if bv else f'без ВЫДАЧИ дольше {BEZ_VYDACHI_MIN} мин: нет')
        vz_rows, vz_osh = modul_vozvrata().vozvrat_obhoda(stroki, hod_tekst, teper, suho=True)      # Z180-f3-vozvrat-zavisshih: проба, очередь только на чтение
        pr_rows, pr_osh = modul_priemki().priemka_obhoda(teper, suho=True, okna=okna_priemki(stroki, ved), stroki=stroki, hod_tekst=hod_tekst, prostoyat=prostoyat_priemki(stroki, ved))      # Z180-ochered-s3: проба, очередь только на чтение
        print('приёмка задачами (сухо): ' + ('ОШИБКА ' + pr_osh if pr_osh else ('нет' if not pr_rows else f'{len(pr_rows)}')))
        for r in pr_rows:
            print(f'  {r["z"]} (№{r["napr"]}) — {r["itog"]}')
        vk_rows, vk_schet, vk_osh = modul_verdiktov().verdikty_obhoda(ved, None, {}, teper, suho=True)      # Z180-ochered-s10: проба, ничего не шлёт и не отмечает
        print('вердикты приёмки (сухо): ' + ('ОШИБКА ' + vk_osh if vk_osh else (vk_schet or 'очередь недоступна на этой машине')))
        for r in vk_rows:
            print(f'  №{r["napr"]} {r["vid"]} — {r["itog"]}')
        pz_bud, pz_str, pz_mera, pz_osh = pauza_s48_obhoda(ved, teper, suho=True)      # Z4333: проба — кого разбудил бы, строки ведущим, мерило; очередь только на чтение
        print('пауза s48 (сухо): ' + ('ОШИБКА ' + pz_osh if pz_osh else (pz_mera or 'очередь недоступна на этой машине')))
        for r in pz_bud:
            print(f'  {r["hod"]}')
        for _kl, tx in pz_str:
            print(f'  {tx}')
        zr_rows, zr_osh = zhdut_zrya_obhoda(hod_tekst, teper, ved)      # Z180-ochered-s17: проба, очередь только на чтение, в ХОД ничего не пишет
        print('числятся зря (сухо): ' + ('ОШИБКА ' + zr_osh if zr_osh else ('нет' if not zr_rows else f'окон {len(zr_rows)}')))
        for r in zr_rows:
            print(f'  {r["okno"]} — {len(r["zadachi"])} в «жду»: {", ".join(r["zadachi"])}')
        print('возврат зависших (сухо): ' + ('ОШИБКА ' + vz_osh if vz_osh else ('нет' if not vz_rows else f'{len(vz_rows)}')))
        for r in vz_rows:
            print(f'  {r["okno"]} {r["z"]} (№{r["napr"]}) — {r["itog"]}')
        ps_rows, ps_osh = prostoj_s_zadachej_obhoda(stroki, ved, None, {}, teper, suho=True, propusk=propuskaemye_mashiny())      # Z180-ochered-s37: проба, очередь только на чтение
        print('простой с задачей (сухо): ' + ('ОШИБКА ' + ps_osh if ps_osh else ('нет' if not ps_rows else f'{len(ps_rows)}')))
        for r in ps_rows:
            print(f'  {r["okno"]} {", ".join(r["z"])} (№{r["napr"]}) — {r["itog"]}')
        vb_rows, vb_osh = modul_vzyatoj().vzyata_obhoda(stroki, ved, hod_tekst, None, {}, teper, suho=True, propusk=propuskaemye_mashiny())      # Z180-ochered-s18: проба, окну не пишет, очередь только на чтение
        print('взятые без работы (сухо): ' + ('ОШИБКА ' + vb_osh if vb_osh else modul_vzyatoj().schetchik(vb_rows)))
        for r in vb_rows:
            print(f'  {r["okno"]} {r["z"]} (№{r["napr"]}) — {r["itog"]}')
        sp_res, sp_osh = svodka_obhoda(stroki, ved, hod, hod_tekst, zapusk_vyvod, sost, teper, propuskaemye_mashiny(), suho=True)      # Z180-f3-svodka-prostoev: проба, состояние не пишется
        if sp_osh:
            print(f'простои (сухо): ОШИБКА {sp_osh}')
        elif sp_res:
            print('простои (сухо): окна сейчас —' + (' нет простаивающих' if not sp_res['okna'] else ''))
            for ln in modul_svodki().pechat_okon(sp_res['okna']):
                print(ln)
            print('простои (сухо): строка в ХОД была бы: ' + sp_res['stroka'])
            pz = sp_res.get('pokazatel') or {}
            print('показатель (сухо): ' + (pz.get('oshibka') or pz.get('stroka') or 'нет данных'))
            if (sp_res.get('mera') or {}).get('stroka'):
                print('мера (сухо): ' + sp_res['mera']['stroka'])
            if (sp_res.get('mera') or {}).get('dir'):
                print('мера (сухо): директору было бы: ' + sp_res['mera']['dir'])
        gc = git_config_strazh(zapusk_vyvod)
        print(gc[1] if gc else 'общий git config pakardev: чисто')
        try:
            import osnovnaya_kopiya_chistota as OK
            ok = OK.proverit(zapusk_vyvod, teper, {})      # Z180-ochered-s13: проба — пустое состояние, ничего не пишем
        except Exception:      # noqa: BLE001
            ok = None
        print(ok[1] if ok else 'основная копия pakardev: чисто по отслеживаемым (или моложе 10 мин)')
        return 0
    if bez_pinkov:
        pu_rows, pu_oshibka = pustaya_ochered_obhoda(None, zapusk_vyvod, ved, {}, teper, suho=True)      # проба Z436 без пинков и без записи состояния
        for r in pu_rows:
            print(f'очередь №{r["napr"]} пуста при {r["pct_t"]}, пинок ведущему был бы: пункты — ' + '; '.join(r['punkty']))
        if pu_oshibka:
            print(f'очередь пуста: проба не удалась — {pu_oshibka}')
        sb_res, sb_osh = modul_sbornoj().sbornaya_obhoda(None, zapusk_vyvod, stroki, ved, hod, copy.deepcopy(sostoyanie_pinkov()), teper, suho=True)      # Z180-f3-avtosbornaya: очередь, возраст, причина, адресаты и тексты — без рассылки и без записи
        if sb_res or sb_osh:
            print('\n'.join(sb_res['stroki'] + modul_sbornoj().pechat_adresatov(sb_res)) if sb_res else f'сборная: проба не удалась — {sb_osh}')
        sd_rows, sd_oshibka = avtosdat_obhoda(hod_tekst, teper, suho=True)      # Z180-f3-avtosdat: проба, в очередь не пишет
        for r in sd_rows:
            print(f'автосдача (сухо): {r["okno"]} {r["z"]} — {r["itog"]}: {r["tekst"]}')
        if sd_oshibka:
            print(f'автосдача: проба не удалась — {sd_oshibka}')
        zh_rows, zh_schet, zh_oshibka = modul_zhdet().zhdet_obhoda([s for s in stroki if s['mashina'] not in propuskaemye_mashiny()], hod_tekst, None, zapusk_vyvod, teper, suho=True)      # Z180-ochered-s22: проба, в очередь не пишет
        for r in zh_rows:
            print(f'zhdet по событию (сухо): {r["okno"]} {r["z"]} — {r["deistvie"]}: {r["itog"]}')
        if zh_schet:
            print(f'взятые (сухо): {zh_schet}')
        if zh_oshibka:
            print(f'zhdet по событию: проба не удалась — {zh_oshibka}')
        ps_rows, ps_oshibka = prostoj_s_zadachej_obhoda(stroki, ved, None, copy.deepcopy(sostoyanie_pinkov()), teper, suho=True, propusk=propuskaemye_mashiny())      # Z180-ochered-s37: проба, ничего не шлёт и не освобождает
        for r in ps_rows:
            print(f'простой с задачей (сухо): {r["okno"]} {", ".join(r["z"])} (№{r["napr"]}) — {r["itog"]}')
        if ps_oshibka:
            print(f'простой с задачей: проба не удалась — {ps_oshibka}')
        mesto_mashin_obhoda(zapusk4, stroki, {}, teper, True, None, None)      # Z180-ochered-s19: проба — диски читает по-настоящему, ничего не пишет и не шлёт
        pomnit_vedushchih(stroki, ved, hod, teper)
        itogi = [(s, adresat(s, ved, hod), 'не пинали (--bez-pinkov)') for s in spisok]
        pechat(stroki, oshibki, itogi, du=du)
        return 0
    zapusk = lambda m, k, v: napr.zapusk(m, k, v, taimaut=60)[0]
    sost = sostoyanie_pinkov()
    sbros_lestnicy(stroki, sost)
    kesh_vedushchih(stroki, ved, hod, sost, teper)
    propusk = propuskaemye_mashiny()
    if propusk:
        print('пинки не шлём (лимит недели, pinok-propusk.txt): ' + ', '.join(sorted(propusk)))
    sb_res, sb_osh = modul_sbornoj().sbornaya_obhoda(zapusk, zapusk_vyvod, [s for s in stroki if s['mashina'] not in propusk], ved, hod, sost, teper)      # Z180-f3-avtosbornaya: до лестницы — окна с ждущими пачками «ждут сборную», простой им не считается
    ozhid = sb_res['ozhidayut'] if sb_res else set()
    av_rows, av_osh = modul_avtosborki().avto_obhoda(sb_res, zapusk, zapusk_vyvod, [s for s in stroki if s['mashina'] not in propusk], ved, hod, sost, teper)      # Z180-ochered-s56: ≥6 разных пачек старше 60 мин → резерв под одним номером, объявление в ХОД, ведущим и авторам
    for r in av_rows:
        print(f'общая пачка: {r["tekst"]} — {r["itog"]}')
    if av_osh:
        print(f'общая пачка: ОШИБКА {av_osh} — обход продолжается')
    pa_rows, pa_osh = modul_avtosborki().pass_obhoda(zapusk_vyvod, sost, teper)      # Z180-ochered-s56: вердикт PASS ждёт ведущего → сдача (Z, версия, полный SHA, автор, время с датой) дописана в очередь c1
    for r in pa_rows:
        print(f'сдача в очередь c1: {r["z"]} — {r["itog"]}')
    if pa_osh:
        print(f'сдача в очередь c1: ОШИБКА {pa_osh} — обход продолжается')
    rows = lestnica([s for s in modul_sbornoj().ozhidayut_sbornuyu(stroki, ozhid, sost) if s['mashina'] not in propusk], ved, hod, zapusk, teper, sost, est_rezultat=rezultat_ocheredi_fn())
    zapisat_snimok(stroki, ved, hod or ucheniki_iz_hod(chitat_hod(zapusk_vyvod), ved))
    hk_rows = zavisshie_hooki(stroki, zapusk, zapusk_vyvod, sost, teper)
    vv_rows = neotpravlennyj_vvod(stroki, zapusk, sost, teper)
    rz_rows = zhdut_razresheniya(stroki, sost, teper)
    stroki_dir = pomehi_stroki(stroki, du, kopii_git(zapusk_vyvod)) + [(r['kl'], r['dir']) for r in hk_rows] + [(r['kl'], r['dir']) for r in vv_rows] + rz_rows + ([('dir snimki', f'❗ снимки очереди (меры часовой сводки) не записаны: {SNIMOK_OSHIBKA}')] if SNIMOK_OSHIBKA else []) + [(f'dir stoyat {r["s"]["mashina"]} {r["s"]["okno"]}', r['dir']) for r in rows if r['dir']]
    dir_itogi = pisat_direktoru(stroki_dir, zapusk, sost, teper)
    dir_itogi += pisat_direktoru(mesto_tmp_stroki(zapusk_vyvod, sost, teper), zapusk, sost, teper, raz_min=30)      # Z180-ochered-s12: место в /tmp pakardev — не чаще раза в 30 мин (mesto_tmp_storozh.RAZ_MIN)
    sd_rows, sd_oshibka = avtosdat_obhoda(hod_tekst, teper)      # Z180-f3-avtosdat: ДО выдачи — сдавшее окно освобождается в этом же круге
    for r in sd_rows:
        print(f'автосдача: {r["okno"]} {r["z"]} — {r["itog"]}')
    if sd_oshibka:
        print(f'автосдача: ОШИБКА {sd_oshibka} — обход продолжается')
    ap_rows, ap_oshibka = avtopriem_obhoda(teper)      # Z180-ochered-s53: автоприём по PASS — только при включённом ключе
    for ln in ap_rows:
        print(f'автоприём: {ln}')
    if ap_oshibka:
        print(f'автоприём: ОШИБКА {ap_oshibka} — обход продолжается')
    vz_rows, vz_oshibka = modul_vozvrata().vozvrat_obhoda(stroki, hod_tekst, teper)      # Z180-f3-vozvrat-zavisshih: взятая выдачей и не дошедшая до окна — назад в готовые ДО выдачи этого круга
    for r in vz_rows:
        print(f'возврат: {r["okno"]} {r["z"]} (№{r["napr"]}) — {r["itog"]}')
    dir_itogi += pisat_vozvrat(vz_rows, zapusk, sost, teper)
    if vz_oshibka:
        print(f'возврат: ОШИБКА {vz_oshibka} — обход продолжается')
    zh_rows, zh_schet, zh_oshibka = modul_zhdet().zhdet_obhoda([s for s in stroki if s['mashina'] not in propusk], hod_tekst, zapusk, zapusk_vyvod, teper)      # Z180-ochered-s22: ждёт подтверждённое событие — zhdet с причиной (слот окна свободен для выдачи); событие прошло — снят
    for r in zh_rows:
        print(f'zhdet по событию: {r["okno"]} {r["z"]} — {r["deistvie"]}: {r["itog"]}')
        if r.get('hod'):
            dir_itogi += pisat_direktoru([(f'zhdet-hod {r["z"]}', r['hod'])], zapusk, sost, teper, raz_min=60)
    if zh_schet:
        print(f'взятые: {zh_schet}')
    if zh_oshibka:
        print(f'zhdet по событию: ОШИБКА {zh_oshibka} — обход продолжается')
    ps_rows, ps_oshibka = prostoj_s_zadachej_obhoda(stroki, ved, zapusk, sost, teper, propusk=propusk, hod_tekst=hod_tekst)      # Z180-ochered-s37/s44 → Z2490: простой ≥5 мин с взятой задачей без «жду» → пинок; 30 мин без ответа → osvobodit кодом (ДО выдачи этого круга)
    for r in ps_rows:
        print(f'простой с задачей: {r["okno"]} {", ".join(r["z"])} (№{r["napr"]}) — {r["itog"]}')
        if r.get('hod'):
            dir_itogi += pisat_direktoru([(f'psz-hod {r["okno"]}', r['hod'])], zapusk, sost, teper, raz_min=0)
    if ps_oshibka:
        print(f'простой с задачей: ОШИБКА {ps_oshibka} — обход продолжается')
    vb_rows, vb_oshibka = modul_vzyatoj().vzyata_obhoda(stroki, ved, hod_tekst, zapusk, sost, teper, propusk=propusk)      # Z180-ochered-s18: взятая без строки окна в ХОД ≥ 60 мин → окну «пометь ждёт или сдай»; очередь только на чтение
    for r in vb_rows:
        print(f'взятая без работы: {r["okno"]} {r["z"]} (№{r["napr"]}) — {r["itog"]}')
    print(modul_vzyatoj().schetchik(vb_rows))
    if vb_oshibka:
        print(f'взятая без работы: ОШИБКА {vb_oshibka} — обход продолжается')
    pr_rows, pr_oshibka = modul_priemki().priemka_obhoda(teper, okna=okna_priemki(stroki, ved), stroki=stroki, hod_tekst=hod_tekst, prostoyat=prostoyat_priemki(stroki, ved))      # Z180-ochered-s3: сданное без приёмки ≥15 мин → задача «<Z>-priemka» в очередь направления (до выдачи: её сразу может взять свободное окно)
    for r in pr_rows:
        print(f'приёмка задачами: {r["z"]} (№{r["napr"]}) — {r["itog"]}')
    if pr_oshibka:
        print(f'приёмка задачами: ОШИБКА {pr_oshibka} — обход продолжается')
    vk_rows, vk_schet, vk_oshibka = modul_verdiktov().verdikty_obhoda(ved, zapusk, sost, teper)      # Z180-ochered-s10: вердикты приёмки ждут ведущего → пачка / служебная (10 мин) / директору (20 мин); очередь только на чтение
    for r in vk_rows:
        print(f'вердикты приёмки: №{r["napr"]} {r["vid"]} — {r["itog"]}')
    if vk_schet:
        print(vk_schet)
    if vk_oshibka:
        print(f'вердикты приёмки: ОШИБКА {vk_oshibka} — обход продолжается')
    pz_bud, pz_str, pz_mera, pz_osh = pauza_s48_obhoda(ved, teper)      # Z4333: до выдачи — снять паузы s48 с принятыми зависимостями (строка «РАЗБУДИЛ …» в ХОД), строки ведущим раз в 2 ч, мерило пула
    for r in pz_bud:
        print(f'пауза s48: {r["hod"]}')
        dir_itogi += pisat_direktoru([(f'razbudil {r["z"]}', r['hod'])], zapusk, sost, teper, raz_min=0)
    for kl, tx in pz_str:
        print(f'пауза s48: {tx}')
        dir_itogi += pisat_direktoru([(kl, tx)], zapusk, sost, teper, raz_min=PAUZA_VED_RAZ_MIN)
    if pz_mera:
        print(f'пул: {pz_mera}')
    if pz_osh:
        print(f'пауза s48: ОШИБКА {pz_osh} — обход продолжается')
    vyd_rows, vyd_oshibka = vydacha_obhoda(stroki, ved, hod, hod_tekst, zapusk, sost, teper, propusk, zapusk_vyvod=zapusk_vyvod)
    for r in vyd_rows:
        print(f'выдача: {r["okno"]} (№{r["napr"]}) — {r["itog"]}')
        if r.get('hod'):
            dir_itogi += pisat_direktoru([(f'vyd-hod {r["okno"]} {r["z"]}', r['hod'])], zapusk, sost, teper, raz_min=0)
    if vyd_oshibka:
        print(f'выдача: ОШИБКА {vyd_oshibka} — обход продолжается без выдачи')
    try:      # Z4407: пул выключился сам — сразу в окно директора (не только в ХОД) и напоминание, пока выключен; сбой отправки обход не роняет
        for tx, itog in pul_otkat_direktoru(vyd_rows, sost, teper):
            print(f'пул выключен сам → директору: {itog}: {tx[:160]}')
    except Exception as e:      # noqa: BLE001
        print(f'пул выключен сам → директору: ОШИБКА {type(e).__name__}: {e} — обход продолжается')
    print('РЕЖИМ ВЫДАЧИ: ' + rezhim_vydachi())      # Z180-ochered-s14: постоянная строка в сводку директора
    for kl, tx, raz in vydacha_suho_trevoga(vyd_rows, sost, teper):
        print(f'выдача (тревога): {tx}')
        dir_itogi += pisat_direktoru([(kl, tx)], zapusk, sost, teper, raz_min=raz)
    pl_rows, pl_osh = petlya_obhoda(ved, teper)      # Z180-ochered-s20: окно крутит vzyat/osvobodit — строка ведущему, не чаще раза в 30 мин на окно
    for kl, tx in pl_rows:
        print(f'петля vzyat/osvobodit: {tx}')
        dir_itogi += pisat_direktoru([(kl, tx)], zapusk, sost, teper, raz_min=PETLYA_STROKA_MIN)
    if pl_osh:
        print(f'петля vzyat/osvobodit: ОШИБКА {pl_osh} — обход продолжается')
    vv_rows, vv_osh = vedushchij_vzyal_obhoda(teper)      # Z180-ochered-s39: ведущий взял по имени — строка в ХОД (один раз на ведущего и Z)
    for kl, tx in vv_rows:
        print(f'ведущий по имени: {tx}')
        dir_itogi += pisat_direktoru([(kl, tx)], zapusk, sost, teper, raz_min=24 * 60)
    if vv_osh:
        print(f'ведущий по имени: ОШИБКА {vv_osh} — обход продолжается')
    sp_res, sp_osh = svodka_obhoda(stroki, ved, hod, hod_tekst, zapusk_vyvod, sost, teper, propusk)      # Z180-f3-svodka-prostoev: замер простоев; строка в ХОД — раз в час, без пинков
    if sp_res and sp_res['zapisano']:
        print('простои: строка за час записана в ХОД')
    if sp_res and sp_res['oshibka']:
        print(f'простои: {sp_res["oshibka"]}')
    if sp_res and sp_res.get('pokazatel'):      # Z180-f3-pokazatel: суточная строка (после 07:00 по Лондону, раз в сутки)
        if sp_res['pokazatel']['zapisano']:
            print('показатель: суточная строка записана в ХОД')
        if sp_res['pokazatel']['oshibka']:
            print(f'показатель: {sp_res["pokazatel"]["oshibka"]}')
    mp_res = (sp_res or {}).get('mera') or {}      # Z180-ochered-s9: мера «система работает» — строка в сводку обхода; ≥3 два обхода подряд или ≥6 сразу — ❗ директору
    if mp_res.get('stroka'):
        print(mp_res['stroka'])
    if mp_res.get('oshibka'):
        print(f'мера «система работает»: ОШИБКА {mp_res["oshibka"]} — обход продолжается')
    if mp_res.get('dir'):
        dir_itogi += pisat_direktoru([('dir mera-prostoev', mp_res['dir'])], zapusk, sost, teper, raz_min=MERA_DIR_RAZ_MIN)
    if sp_osh:
        print(f'простои: ОШИБКА {sp_osh} — обход продолжается')
    zd_rows, zd_oshibka = z_dvazhdy_obhoda(hod_tekst, ved, hod, teper)
    for kl, tx in zd_rows:
        print(f'номер Z: {tx}')
        dir_itogi += pisat_direktoru([(kl, tx)], zapusk, sost, teper, raz_min=Z_DVAZHDY_RAZ_MIN)
    if zd_oshibka:
        print(f'номер Z: ОШИБКА {zd_oshibka} — обход продолжается')
    zr_rows, zr_oshibka = zhdut_zrya_obhoda(hod_tekst, teper, ved)      # Z180-ochered-s17: окно держит ≥3 «жду» без своей строки в ХОД ≥60 мин — «снять» ведущему и в сводку «числятся зря»
    if zr_rows:
        print(f'числятся зря: окон {len(zr_rows)}, задач {sum(len(r["zadachi"]) for r in zr_rows)}')
    for r in zr_rows:
        print(f'числятся зря: {r["okno"]} — {len(r["zadachi"])} в «жду»: {", ".join(r["zadachi"])}')
        dir_itogi += pisat_direktoru([(f'zrya {r["okno"]}', r['hod'])], zapusk, sost, teper, raz_min=ZRYA_RAZ_MIN)
    if zr_oshibka:
        print(f'числятся зря: ОШИБКА {zr_oshibka} — обход продолжается')
    pu_rows, pu_oshibka = pustaya_ochered_obhoda(zapusk, zapusk_vyvod, ved, sost, teper)
    for r in pu_rows:
        print(f'очередь №{r["napr"]} пуста при {r["pct_t"]}: {r["itog"]}')
        if r['dir']:
            dir_itogi += pisat_direktoru([(f'pust-dir {r["napr"]}', r['dir'])], zapusk, sost, teper, raz_min=PUSTO_PINOK_MIN)
    if pu_oshibka:
        print(f'очередь пуста: ОШИБКА {pu_oshibka} — обход продолжается')
    if sb_res:
        for ln in sb_res['stroki'] + modul_sbornoj().pechat_adresatov({'adresaty': sb_res['adresaty']}):
            print(ln)
        for kl, tx, raz in sb_res['dir']:
            dir_itogi += pisat_direktoru([(kl, tx)], zapusk, sost, teper, raz_min=raz)
    if sb_osh:
        print(f'сборная: ОШИБКА {sb_osh} — обход продолжается')
    gc = git_config_strazh(zapusk_vyvod)
    if gc:
        dir_itogi += pisat_direktoru([gc], zapusk, sost, teper, raz_min=GIT_CONFIG_RAZ_MIN)
    try:
        import osnovnaya_kopiya_chistota as OK
        ok = OK.proverit(zapusk_vyvod, teper, sost)
    except Exception:      # noqa: BLE001  # сбой проверки не роняет обход
        ok = None
    if ok:
        dir_itogi += pisat_direktoru([ok], zapusk, sost, teper, raz_min=OSN_KOPIYA_RAZ_MIN)      # Z180-ochered-s13: основная копия грязная по отслеживаемым >10 мин — список файлов и возраст
    pustye = {str(r['napr']) for r in vyd_rows if r.get('pusta')}
    bv = bez_vydachi(stroki, hod_tekst, ved, hod, teper, pustye=pustye, vydany={r['okno'] for r in vyd_rows if r.get('hod')}, bez_otveta=okna_bez_otveta(stroki, hod_tekst, teper),
                     propusk=propuskaemye_mashiny(), karta=okna_yaml())
    if bv:
        dir_itogi += pisat_direktoru([bv], zapusk, sost, teper, raz_min=BEZ_VYDACHI_RAZ_MIN)      # отдельно: список — раз в 15 мин, а не в час
    mesto_mashin_obhoda(zapusk4, stroki, sost, teper, False, lambda pary, raz: pisat_direktoru(pary, zapusk, sost, teper, raz_min=raz), bot_vladelcu)      # Z180-ochered-s19: место на дисках всех машин
    zapisat_pinki(sost)
    pechat(stroki, oshibki, [], du=du, lest=rows, dir_itogi=dir_itogi)
    return 0


if __name__ == '__main__':
    sys.exit(main())
