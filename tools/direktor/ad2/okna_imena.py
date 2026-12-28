"""Z127: имена окон рабочих — ОДИН источник для эпизодов, автораздачи и повтора дня.
common/router — «рабочий N» и «rN»; pakardev с 25.12 — rN, cN, rabN (сессия tmux «rabochie»). Раньше шаблон `рабочий \\d+|r\\d+` был скопирован
в шести местах, и окна c3/c6/c7/rab2 выпадали из раздачи и счёта «окно держит задачу». Новое имя окна — править ТОЛЬКО здесь.

Z166 п. 1 (Astra 27.12, ошибка №1): на algor рабочие a1–a4 и d1 — окна remlab-a1…remlab-d1 общей tmux-сессии «work» (там же окна других проектов: claude, mc),
на common — remlab-cN. AD2 смотрел только сессии «рабочие»/«rabochie» и в сводке 09:09 писал «pakardev — 13», а algor не видел вовсе.
Правило окна рабочего (okno_rabochego): окно сессии рабочих (SESSII), кроме советника, ИЛИ окно с именем remlab-<буква><номер> в ЛЮБОЙ сессии.
Z165-n2 (28.12, совет советника): окна «engine рабочий» common (папка /home/common/engine-perf — чужой проект) шли в рабочие по имени сессии. Теперь окно — рабочий remlab,
только если его рабочая папка (cwd записи сессии Claude; для строки OKNA — путь панели tmux) — проект /home/pakar/igor/remlab или его копия git (~/remlab-wt/*, прежние ~/igor/remlab-*);
папка не прочитана — как раньше (окно считается), с пометкой. Правило — papka_remlab ниже; список папок — KORNI_REMLAB, не список имён окон.
Узел (rabochie_uzel.py) идёт по ssh одним файлом и импортировать этот модуль не может — держит копию; тест сверяет её с этим файлом."""
import re

SESSII = ('рабочие', 'rabochie')                            # сессии tmux, где любое окно (кроме советника) — рабочий: common/router «рабочие», pakardev «rabochie»
REMLAB = r'remlab-[a-z]\d+'                                 # окно рабочего remlab в общей сессии (algor «work»: remlab-a1, remlab-d1; common: remlab-c2)
SOVETNIK = ('sovetnik', 'совет')                            # окно советника в сессии рабочих — не рабочий
RAB = r'(?:рабочий \d+|r\d+|c\d+|rab\d+|' + REMLAB + ')'    # имя окна целиком (без группы захвата: вставляется внутрь других шаблонов)
RAB_V_TEKSTE = r'(?:рабочий \d+|\b[rc]\d+\b|\brab\d+\b|\b' + REMLAB + r'\b)'    # то же внутри свободного текста (границы слова)
OKNO_RAB = re.compile(RAB)
OKNO_REMLAB = re.compile(REMLAB)
KORNI_REMLAB = ('/home/pakar/igor/remlab', '/home/pakar/remlab-wt')   # проект и копии git (правило 28.12: копии — в ~/remlab-wt/*); путь = корень или внутри него
PREFIKS_KOPIJ = '/home/pakar/igor/remlab-'                            # прежние копии git рядом с проектом (~/igor/remlab-a1-krestovina …) — тоже remlab


def papka_remlab(cwd):
    """Рабочая папка окна — проект remlab или его копия git? True / False; None — папка не прочитана (пусто, не путь): решает вызывающий — как раньше, с пометкой."""
    c = cwd.strip() if isinstance(cwd, str) else ''
    if not c.startswith('/'):
        return None
    c = c.rstrip('/')
    return any(c == k or c.startswith(k + '/') for k in KORNI_REMLAB) or c.startswith(PREFIKS_KOPIJ)


def okno_rabochego(sessiya, okno, cwd=None):
    """Окно tmux (имя сессии, имя окна, рабочая папка) — окно рабочего remlab? Сессия рабочих — любое окно, кроме советника; другая сессия — только remlab-<буква><номер>.
    Папка известна и не remlab (чужой проект, 28.12 «engine рабочий») — не рабочий в любом случае; папка не прочитана (None) — решает имя, как раньше."""
    okno = okno or ''
    if any(x in okno for x in SOVETNIK):
        return False
    if papka_remlab(cwd) is False:
        return False
    return sessiya in SESSII or bool(OKNO_REMLAB.fullmatch(okno))
