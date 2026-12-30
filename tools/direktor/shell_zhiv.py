"""Z180-n35 — живой или мёртвый «шелл» окна Claude (подвал «1 shell · ← 3 agents»).

Подвал «N shell» обход принимал за фоновую работу, а шелл бывает мёртвым: `cat` без ввода, `python3 -` без stdin, ssh к команде, которой на удалённой
машине уже нет, петля `while pgrep -f X`, которая находит сама себя. Сверка 30.12 (otchet-sverka.md): 6 окон algor × до 9 проходов «фон» вместо простоя.

Модуль чистый (без tmux/ssh/файлов): SNIPPET_SHELL — строка bash для вставки в SNIPPET обхода (только чтение), razbor_derevo(текст) → процессы,
zhiv_ili_mertv(процессы, порог_мин, удалённые) → ('mertv'|'zhiv'|'neizvestno', причина). Сомнение — 'neizvestno' (= как сейчас, фон).
Интеграция в obhod_rabochie.py — не здесь (правит r13)."""
import os
import re

PORIG_MIN = 30           # лист моложе порога — не мёртв (недавно запущенное ещё может ждать)
CPU_ZHIV = 1.0           # % CPU листа: грузит процессор — живой
UDALENNYJ_HOST = '192.168.0.44'  # pakardev — машина, чей ps передают в udalennye (r ходит туда); ssh на другие хосты (cpu1, algor) не решаем
ZAPAS_TIMEOUT_S = 120    # ssh с `timeout N`: мёртв, если живёт дольше N + запас

# Строка bash для цикла SNIPPET обхода (там $i — id окна tmux): потомки панели одной строкой на процесс «pid|ppid|etimes|pcpu|stat|args».
SNIPPET_SHELL = r'''echo "@@@S"
p=$(tmux list-panes -t "$i" -F '#{pane_pid}' 2>/dev/null | head -1)
[ -n "$p" ] && ps -eo pid=,ppid=,etimes=,pcpu=,stat=,args= 2>/dev/null | awk -v root="$p" '
{ pid=$1; par[pid]=$2; ln[pid]=$0; o[++n]=pid }
END { m[root]=1
  for (k=0;k<10;k++) for (i2=1;i2<=n;i2++) if (m[par[o[i2]]]) m[o[i2]]=1
  for (i2=1;i2<=n;i2++) { q=o[i2]; if (m[q] && q!=root) { a=ln[q]; sub(/^ *[0-9]+ +[0-9]+ +[0-9]+ +[0-9.]+ +[A-Za-z+<]+ +/, "", a)
    split(ln[q], f, " "); print f[1] "|" f[2] "|" f[3] "|" f[4] "|" f[5] "|" substr(a, 1, 900) } } }'
'''

# Для проверки «команда ещё идёт на той машине, куда смотрит ssh» (обычно pakardev): `ps -eo pid=,etimes=,args=`.
SNIPPET_UDALENNYE = "ps -eo pid=,ppid=,etimes=,pcpu=,stat=,args= 2>/dev/null | cut -c1-900"

_STROKA = re.compile(r'^(\d+)\|(\d+)\|(\d+)\|([\d.]+)\|(\S+)\|(.*)$')
_OBERTKA = re.compile(r'shell-snapshots|\beval\b')


def _comm(args):
    t = args.split(None, 1)[0] if args.strip() else ''
    return os.path.basename(t)


def razbor_derevo(tekst):
    """Вывод SNIPPET_SHELL → [{pid, ppid, vozrast (с), cpu, stat, comm, args, deti}]. Чужие и битые строки пропускаются; дети — число прямых потомков в списке."""
    out = []
    for ln in (tekst or '').splitlines():
        m = _STROKA.match(ln.rstrip('\r'))
        if not m:
            continue
        out.append(dict(pid=int(m.group(1)), ppid=int(m.group(2)), vozrast=int(m.group(3)), cpu=float(m.group(4)), stat=m.group(5), args=m.group(6).strip(), comm=_comm(m.group(6)), deti=0))
    pids = {p['pid'] for p in out}
    for p in out:
        if p['ppid'] in pids:
            for q in out:
                if q['pid'] == p['ppid']:
                    q['deti'] += 1
    return out


def razbor_udalennye(tekst):
    """Вывод SNIPPET_UDALENNYE → [{pid, ppid, vozrast, cpu, stat, args, comm}]; строки не того вида (в т.ч. прежний формат без ppid/stat) пропускаются."""
    out = []
    for ln in (tekst or '').splitlines():
        m = re.match(r'^\s*(\d+)\s+(\d+)\s+(\d+)\s+([\d.]+)\s+([A-Za-z][A-Za-z+<>]*)\s+(.*)$', ln.rstrip('\r'))
        if m:
            out.append(dict(pid=int(m.group(1)), ppid=int(m.group(2)), vozrast=int(m.group(3)), cpu=float(m.group(4)), stat=m.group(5), args=m.group(6).strip(), comm=_comm(m.group(6))))
    return out


def _obertki(procs):
    """Корни шеллов: дети claude вида «bash -c source …shell-snapshots… eval …» (MCP-серверы и прочее не считаем). Нет claude в списке — любые такие обёртки."""
    return [p for p in procs if p['comm'] in ('bash', 'sh') and _OBERTKA.search(p['args']) and ' -c' in p['args'][:40]]


def _potomki(procs, kornj):
    po = {}
    for p in procs:
        po.setdefault(p['ppid'], []).append(p)
    out, st = [], [kornj]
    while st:
        x = st.pop()
        for c in po.get(x['pid'], []):
            out.append(c)
            st.append(c)
    return out


def listya_shellov(procs):
    """[(лист, [предки внутри шелла: родитель … обёртка])]: лист — потомок обёртки без детей."""
    res = []
    by = {p['pid']: p for p in procs}
    for ob in _obertki(procs):
        pot = _potomki(procs, ob)
        for lst in [p for p in pot if p['deti'] == 0]:      # обёртка без детей — шелла ещё/уже нет, неизвестно
            cep, x = [], lst
            while x['ppid'] in by and x['pid'] != ob['pid']:
                x = by[x['ppid']]
                cep.append(x)
            res.append((lst, cep))
    return res


def _raskr(s):
    return s.replace('\\', '')


def _pgrep_sam_sebya(tekst):
    """`while pgrep -f X` / `until ! pgrep -f X`: если X (регулярка) находит саму строку команды, где он написан, петля ждёт сама себя и не кончится никогда.
    Приём [a]13_x (скобка в шаблоне) строку не находит — это не самоссылка."""
    t = _raskr(tekst)
    for m in re.finditer(r'\bpgrep\s+((?:-\S+\s+)*)([\'"]?)([^\s\'";|&)<>]+)\2', t):
        flagi, shablon = m.group(1), m.group(3)
        if 'f' not in re.sub(r'[^a-zA-Z]', '', flagi):
            continue
        try:
            if re.search(shablon, t):
                return shablon
        except re.error:
            continue
    return None


_MONITOR = re.compile(r'\btail\b[^|;&]*\s-\w*[fF]\b')
_KONEC_CAT = re.compile(r'(?:^|;\s*|&&\s*)cat\s*(?:>>?\s*\S+)?\s*$')      # без «| cat»: в конце конвейера cat читает чужой вывод
_SKRIPT = re.compile(r'[\w./~-]+\.(?:sh|py|cjs|mjs|js)\b')
_FILTRY = {'head', 'cut', 'tail', 'wc', 'sort', 'uniq', 'tee', 'cat', 'tr'}


def _filtr(p):
    """Фильтр конвейера (head -5, cut -c1-700 …): читает вывод соседа; tail -f/-F — не фильтр, а слежение."""
    return p['comm'] in _FILTRY and not re.search(r'\s-\w*[fF]\b', p['args'])


_ZHIVYE = {'sleep', 'find', 'pytest', 'py.test', 'node', 'npm', 'pnpm', 'npx', 'vitest', 'tsc', 'git', 'ugrep', 'grep', 'rg', 'awk', 'sed', 'make', 'docker', 'curl', 'wget', 'rsync', 'scp'}


def _norm(s):
    return re.sub(r'[\s\\\'"]+', '', s)


def _nachalo_komandy(args):
    """Текст удалённой команды ssh: после `bash -lc` (так её шлёт r), иначе после «пользователь@хост»."""
    t = _raskr(args)
    i = t.find('bash -lc ')
    if i >= 0:
        return t[i + 9:]
    m = re.search(r'\S+@\S+\s+(.*)$', t)
    return m.group(1) if m else ''


def _sostoyanie_udalennoj(q, ud, porog_s, kak):
    """Процесс q найден на удалённой машине → ('zhiv'|'mertv', причина). «Завис в диске»: у q и всех его потомков нет CPU (< CPU_ZHIV), а все листья в состоянии D
    дольше порога — такая команда сама не кончится (a9: grep -r по логам в D 4,7 ч). Любой процесс поддерева с CPU или лист не в D — жива."""
    deti = {}
    for p in ud:
        deti.setdefault(p['ppid'], []).append(p)
    pod, st = [], [q]
    while st:
        x = st.pop()
        pod.append(x)
        st.extend(deti.get(x['pid'], []))
    pod = pod[:200]
    listy = [p for p in pod if p['pid'] not in deti] or [q]
    ok = '%s (pid %d, %d мин)' % (kak, q['pid'], q['vozrast'] // 60)
    if any(p['cpu'] >= CPU_ZHIV for p in pod):
        return 'zhiv', ok
    zavis = [p for p in listy if p['stat'].startswith('D')]
    ostalnye = [p for p in listy if p not in zavis]
    # остальные листья — только конвейерные фильтры (head, cut …) рядом с зависшим: они ждут его вывода и сами ничего не делают
    if zavis and all(_filtr(p) and any(z['ppid'] == p['ppid'] for z in zavis) for p in ostalnye) and min(p['vozrast'] for p in zavis) > porog_s:
        return 'mertv', 'завис в диске (D, CPU<1 %%) %d мин: %s' % (min(p['vozrast'] for p in zavis) // 60, ' '.join(sorted(set(p['comm'] for p in zavis))))
    return 'zhiv', ok


def _udalennaya_zhiva(args, ud, porog_s=PORIG_MIN * 60):
    """('zhiv'|'mertv'|None, причина): жива ли команда ssh на удалённой машине по её ps (ud = razbor_udalennye)."""
    kom = _nachalo_komandy(args)
    if not kom.strip():
        return None, ''
    pref = _norm(kom)[:70]
    svoi = []
    for q in ud:
        a = q['args']
        # прямой запуск скрипта: «bash name.sh», «python3 name.py» — не обёртка bash -lc и не сам ssh
        if q['comm'] in ('bash', 'sh', 'python3', 'python', 'node') and not a.startswith(q['comm'] + ' -') and not a.startswith(q['comm'] + ' -c'):
            svoi.append(q)
    for sk in set(_SKRIPT.findall(kom)):
        nm = os.path.basename(sk)
        for q in svoi:
            toks = q['args'].split()
            if len(toks) >= 2 and os.path.basename(toks[1]) == nm:
                return _sostoyanie_udalennoj(q, ud, porog_s, 'скрипт %s идёт на удалённой машине' % nm)
    for q in ud:
        if q['comm'] in ('ssh',):
            continue
        if pref and len(pref) >= 20 and pref in _norm(q['args']):
            return _sostoyanie_udalennoj(q, ud, porog_s, 'команда ещё идёт на удалённой машине')
    return 'mertv', 'такой команды на удалённой машине нет — ssh завис'


def _list(lst, cep, porog_s, ud):
    a, v = lst['args'], lst['vozrast']
    star = v > porog_s
    if lst['cpu'] >= CPU_ZHIV:
        return 'zhiv', '%s грузит CPU %.1f %%' % (lst['comm'], lst['cpu'])
    tekst = ' '.join([a] + [c['args'] for c in cep])
    vozr_shell = max([v] + [c['vozrast'] for c in cep])
    sam = _pgrep_sam_sebya(tekst)
    if sam:
        if vozr_shell > porog_s:
            return 'mertv', 'петля pgrep -f %s находит сама себя (шелл %d мин)' % (sam, vozr_shell // 60)
        return 'neizvestno', 'петля pgrep -f %s с самоссылкой, но шелл моложе порога' % sam
    if lst['comm'] == 'ssh':
        kom = _raskr(a)
        m = re.search(r'\btimeout\s+(\d+)\b', kom)
        if m and v > int(m.group(1)) + ZAPAS_TIMEOUT_S:
            return 'mertv', 'ssh с timeout %s живёт %d мин — команда давно вышла, ssh завис' % (m.group(1), v // 60)
        if _MONITOR.search(kom):
            return 'zhiv', 'ssh-монитор tail -F/-f'
        if star and _KONEC_CAT.search(_nachalo_komandy(a).strip()):
            return 'mertv', 'ssh: последняя команда — cat без источника ввода (%d мин)' % (v // 60)
        if star and ud is not None and re.search(r'@' + re.escape(UDALENNYJ_HOST) + r'\b', a):     # ps — только той машины, чей он
            r, pr = _udalennaya_zhiva(a, ud, porog_s)
            if r:
                return r, pr
        return 'neizvestno', 'ssh: удалённую сторону не проверяли' if ud is None else 'ssh: не удалось решить'
    if lst['comm'] == 'tail' and re.search(r'\s-\w*[fF]\b', a):
        return 'zhiv', 'tail -F/-f'
    if lst['comm'] in _ZHIVYE or (lst['comm'].startswith('python') and re.search(r'-m\s+pytest\b', a)):
        return 'zhiv', '%s — рабочая команда' % lst['comm']
    if star:
        if lst['comm'] == 'cat' and a.split()[1:] in ([], ['-']):
            return 'mertv', 'cat без аргументов ждёт stdin %d мин' % (v // 60)
        if re.match(r'^python[\d.]*\s+-$', a):
            return 'mertv', 'python3 - ждёт stdin %d мин' % (v // 60)
    return 'neizvestno', '%s: не опознан' % (lst['comm'] or '?')


def zhiv_ili_mertv(procs, porog_min=PORIG_MIN, udalennye=None):
    """Шеллы окна → ('mertv'|'zhiv'|'neizvestno', причина). Живой — хоть один лист живой; мёртвый — ВСЕ листы мёртвы (возраст > порога + признак); иначе neizvestno.
    udalennye — список razbor_udalennye() машины, куда ходят ssh (нужен, чтобы отличить «ssh к живой команде» от «ssh завис»); None — такие ssh остаются neizvestno."""
    listy = listya_shellov(procs)
    if not listy:
        return 'neizvestno', 'шеллов нет'
    res = [_list(lst, cep, porog_min * 60, udalennye) for lst, cep in listy]
    zh = [r for v, r in res if v == 'zhiv']
    if zh:
        return 'zhiv', '; '.join(zh)
    if all(v == 'mertv' for v, _ in res):
        return 'mertv', '; '.join(sorted(set(r for _, r in res)))
    return 'neizvestno', '; '.join(sorted(set(r for _, r in res)))
