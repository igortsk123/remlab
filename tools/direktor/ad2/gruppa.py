#!/usr/bin/env python3
"""AD2 · ГРУППА RemLab (Z165-n4, слово владельца TG 7512–7516, 28.12): выпуск идёт в супергруппу с темами, а не в личку.

Один файл настроек — `~/.local/state/remlab/gruppa-temy.tsv` (AD2_GRUPPA_TEMY): таблица «направление → message_thread_id» (как у директора) и строки
параметров с «#» в начале (табуляция между именем и значением):

    # rezhim    gruppa | lichka        gruppa — выпуск в группу; lichka (по умолчанию, файла нет) — прежний адрес, поведение не меняется
    # chat_id   -1005835219050         чат группы
    # bot       tg-remlab              бот-отправитель в адресе «бот/чат»
    # zapasnoj  tg-remlab/95903801     старый адрес владельца: в режиме lichka, и если группа не настроена
    # vedushchie 4,1 | vse | net       (Z180-n13) какие темы направлений отвечают/маршрутизируются ДО общего включения: пилот одной темы без смены адреса auto; строки нет — по режиму

Адрес «auto» вместо «бот/чат» (ad2-obhod.sh, dostavka.py) — по режиму; переключение группа ↔ личка — одна строка `gruppa.py nastroit --rezhim …`.

В группе (получатель — её чат):
  • общее сообщение (без темы, «General»): короткая сводка + ❓; блок «Детально» из него убирается, вместо него одна строка «Детально — в темах группы»;
  • блок направления N — в тему N отдельным сообщением, ТОЛЬКО если он изменился с последней ПОДТВЕРЖДЁННОЙ отправки (`temy-kvitanciya`);
    текст — из полного вида (/plan: с процентами и номерами задач), файлы <слот>-tema-N.md и манифест <слот>-temy.json рядом с выпуском.

    gruppa.py adresat | pokazat | nastroit --rezhim R [--chat ID] [--bot B] [--zapasnoj A] [--vedushchie 4,1|vse|net|-] | direktor МАШИНА [--primenit]
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

TSV = '~/.local/state/remlab/gruppa-temy.tsv'
UMOLCHANIE = dict(rezhim='lichka', chat_id=None, bot='tg-remlab', zapasnoj='tg-remlab/95903801', vedushchie=None)
REZHIMY = ('gruppa', 'lichka')
ZAGOLOVOK = 'Детально:'
VMESTO = 'Детально — в темах группы'
BLOK = re.compile(r'^(\d+)\\?\. ')                            # «1\. ИИ директор …» (MarkdownV2 экранирует точку)
KONEC_BLOKOV = ('⏸', 'Заметных простоев', 'Потери:', 'По задачам', 'Разбор', 'Как считается', '❓', '🎯', 'снимок ',
                '❗ Без направления', 'Вне состава')          # строки после блоков без пустой между (раскладка задач, вне состава) — общему сообщению, не последней теме
SOSTOYANIE = 'gruppa-sostoyanie.json'


def put(p=None):
    return os.path.expanduser(p or os.environ.get('AD2_GRUPPA_TEMY') or TSV)


def sha(x):
    return hashlib.sha256(x.encode('utf-8', 'replace')).hexdigest()


def prochitat(p=None):
    """→ dict(rezhim, chat_id, bot, zapasnoj, temy={N: dict(thread, imya)}, est_fayl). Нет файла — режим lichka (прежнее поведение)."""
    r = dict(UMOLCHANIE, temy={}, est_fayl=False)
    try:
        with open(put(p), encoding='utf-8') as fh:
            tekst = fh.read()
    except OSError:
        return r
    r['est_fayl'] = True
    for st in tekst.splitlines():
        if st.startswith('#'):
            k, _, v = st[1:].strip().partition('\t')
            k, v = k.strip(), v.strip()
            if k in ('rezhim', 'chat_id', 'bot', 'zapasnoj', 'vedushchie') and v:
                r[k] = v
            continue
        ch = st.split('\t')
        if len(ch) >= 2 and ch[0].strip().isdigit() and ch[1].strip().isdigit():
            r['temy'][int(ch[0])] = dict(thread=int(ch[1]), imya=ch[2].strip() if len(ch) > 2 else '')
    if r['rezhim'] not in REZHIMY:
        r['rezhim'] = 'lichka'                                 # незнакомое слово — безопасный прежний адрес
    return r


def adresat(n=None):
    """Адрес «бот/чат» по режиму: группа настроена и включена — группа, иначе запасной (старый)."""
    n = n or prochitat()
    if n['rezhim'] == 'gruppa' and n['chat_id']:
        return f"{n['bot']}/{n['chat_id']}"
    return n['zapasnoj']


def razreshit(p, n=None):
    """«auto»/«gruppa» → адрес по настройкам; иное — как есть."""
    return adresat(n) if p in ('auto', 'gruppa') else p


def eto_gruppa(poluchatel, n=None):
    n = n or prochitat()
    return bool(n['chat_id'] and poluchatel and '/' in poluchatel and poluchatel.split('/', 1)[1] == n['chat_id'])


def razrezat(stroki):
    """Строки выпуска → (общие строки с одной строкой вместо «Детально», {N: [строки блока]}). Нет «Детально:» — (как есть, {})."""
    if ZAGOLOVOK not in stroki:
        return list(stroki), {}
    i = stroki.index(ZAGOLOVOK)
    bloki, tek, j = {}, None, i + 1
    while j < len(stroki):
        x = stroki[j]
        m = BLOK.match(x)
        if m:
            tek = int(m[1])
            bloki[tek] = [x]
        elif x.strip() == '':
            sled = next((y for y in stroki[j + 1:] if y.strip()), None)
            if sled is None or not BLOK.match(sled):          # пустая строка и дальше не блок — «Детально» кончилось; между блоками пустые строки в тему не идут
                break
        elif tek is None or x.startswith(KONEC_BLOKOV):
            break
        else:
            bloki[tek].append(x)
        j += 1
    if not bloki:                                              # блоков направлений нет (состав не прочитан: «Детально» — строки задач) — текст как есть
        return list(stroki), {}
    return stroki[:i] + [VMESTO] + ([''] if j < len(stroki) and stroki[j].strip() else []) + stroki[j:], bloki


def tekst_temy(blok):
    """Блок направления → текст сообщения в тему: первая строка жирным (MarkdownV2)."""
    return '\n'.join([f'*{blok[0]}*'] + blok[1:])


def sostoyanie(papka):
    try:
        with open(os.path.join(papka, SOSTOYANIE), encoding='utf-8') as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def zapomnit(papka, n, hesh, rid, thread=None, chat=None):
    """Что ушло в тему N — после подтверждения отправки (temy-kvitanciya). Запоминаем и ТЕМУ с чатом: блок, неизменный по тексту, но
    подтверждённый в другую тему (или другой чат), в новую тему всё равно уходит (приёмка Astra 28.12, P1). Атомарно."""
    s = sostoyanie(papka)
    s[str(n)] = dict(sha=hesh, rid=rid)
    if thread is not None:
        s[str(n)]['thread'] = str(thread)
    if chat is not None:
        s[str(n)]['chat'] = str(chat)
    os.makedirs(papka, exist_ok=True)
    tmp = os.path.join(papka, SOSTOYANIE + '.tmp')
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(s, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(papka, SOSTOYANIE))


def podtverzhdeno(prezhnee, k, hesh, thread, chat):
    """Блок k уже подтверждён именно в эту тему этого чата с этим текстом? Старая запись без темы (до 28.12) — по тексту, как раньше."""
    z = prezhnee.get(str(k)) or {}
    if z.get('sha') != hesh:
        return False
    if 'thread' in z and z['thread'] != str(thread):
        return False
    if 'chat' in z and chat is not None and z['chat'] != str(chat):
        return False
    return True


def sobrat(tekst, polnyj, papka, n=None):
    """Выпуск для группы. tekst — короткая сводка, polnyj — полный вид (/plan). → dict(obshchee, temy=[dict(n, thread, imya, tekst, sha, izmenilos)], bez_temy=[N])."""
    n = n or prochitat()
    obshchee, bloki = razrezat(tekst.split('\n'))
    _, polnye = razrezat(polnyj.split('\n'))
    bloki = {k: polnye.get(k) or v for k, v in bloki.items()} if bloki else {}
    prezhnee = sostoyanie(papka)
    temy, bez = [], []
    for k in sorted(bloki):
        tema = n['temy'].get(k)
        if not tema:                                           # темы нет — блок НЕ пропадает: остаётся в общем сообщении (приёмка Astra 28.12, P0)
            bez.append(k)
            obshchee += [''] + [f'*{bloki[k][0]}* — темы в группе нет, детально здесь:'] + bloki[k][1:]
            continue
        t = tekst_temy(bloki[k])
        h = sha(t)
        temy.append(dict(n=k, thread=tema['thread'], imya=tema['imya'], tekst=t, sha=h,
                         izmenilos=not podtverzhdeno(prezhnee, k, h, tema['thread'], n.get('chat_id'))))
    return dict(obshchee='\n'.join(obshchee), temy=temy, bez_temy=bez)


def zapisat_temy(papka, slot, rid, vremya, gs, n=None):
    """Файлы тем (только изменившиеся) и манифест выпуска → dict для JSON выдачи."""
    n = n or prochitat()
    os.makedirs(papka, exist_ok=True)
    out, spisok = [], []
    for t in gs['temy']:
        fayl = None
        if t['izmenilos']:
            fayl = os.path.join(papka, f"{slot.replace(':', '')}-tema-{t['n']}.md")
            with open(fayl, 'w', encoding='utf-8') as fh:
                fh.write(t['tekst'] + '\n')
        spisok.append(dict(n=t['n'], thread_id=t['thread'], imya=t['imya'], fayl=fayl, sha=t['sha'], izmenilos=t['izmenilos']))
    manifest = os.path.join(papka, f"{slot.replace(':', '')}-temy.json")
    with open(manifest, 'w', encoding='utf-8') as fh:
        json.dump(dict(rid=rid, chat_id=n['chat_id'], vremya=vremya, temy=spisok, bez_temy=gs['bez_temy']), fh, ensure_ascii=False, indent=1)
    return dict(chat_id=n['chat_id'], obshchee_thread_id=None, manifest=manifest, temy=[x for x in spisok if x['izmenilos']],
                bez_izmeneniya=[x['n'] for x in spisok if not x['izmenilos']], bez_temy=gs['bez_temy'])


# ── настройка и переключение директора ────────────────────────────────────────────────────────────────────────────────────────────────

def nastroit(rezhim=None, chat=None, bot=None, zapasnoj=None, p=None, vedushchie=None):
    """Меняет строки «#» файла настроек (таблица тем не трогается). Атомарно, копия .bak-gruppa рядом."""
    pp = put(p)
    try:
        with open(pp, encoding='utf-8') as fh:
            stroki = fh.read().split('\n')
    except OSError:
        stroki = ['napravlenie\tmessage_thread_id\timya']
    if vedushchie is not None and vedushchie != '-' and vedushchie not in ('vse', 'net') and not re.fullmatch(r'[1-7](,[1-7])*', vedushchie):
        raise SystemExit('vedushchie: номера тем через запятую (например 4 или 4,1), vse, net или - (убрать строку: темы — по режиму)')
    nov = dict(rezhim=rezhim, chat_id=chat, bot=bot, zapasnoj=zapasnoj, vedushchie=vedushchie if vedushchie != '-' else None)
    if rezhim and rezhim not in REZHIMY:
        raise SystemExit('режим: gruppa или lichka')
    if chat and not re.fullmatch(r'-?\d{5,20}', chat):
        raise SystemExit('chat_id — число')
    est = set()
    for i, st in enumerate(stroki):
        if st.startswith('#'):
            k = st[1:].strip().partition('\t')[0].strip()
            if k == 'vedushchie' and vedushchie == '-':
                stroki[i] = None                                  # «-» — убрать строку: темы снова по режиму
            elif nov.get(k):
                stroki[i] = f'# {k}\t{nov[k]}'
                est.add(k)
    stroki = [x for x in stroki if x is not None]
    shapka = [f'# {k}\t{v}' for k, v in nov.items() if v and k not in est]
    stroki = shapka + stroki if shapka else stroki
    tmp = pp + '.tmp'
    if os.path.exists(pp):
        import shutil
        shutil.copy2(pp, pp + '.bak-gruppa')
    with open(tmp, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(stroki))
    os.replace(tmp, pp)
    return prochitat(p)


MASHINY = {                                                  # машина → (ssh-адрес | None — эта, каталог вкладки бота remlab); бот читает access.json на каждое сообщение (не static)
    'pakardev': (None, 'tg-remlab'), 'algor': ('algor@192.168.0.33', 'tg-remlab'),
    'common': ('common@192.168.0.45', 'tg-remlab'), 'router': ('common@192.168.0.195', 'tg-remlab')}
PRAVKA = ('import json,os,sys\n'
          'p,g,v=sys.argv[1],sys.argv[2],sys.argv[3]=="1"\n'
          'p=os.path.expanduser(p)\n'
          'a=json.load(open(p,encoding="utf-8"))\n'
          'gr=a.get("groups",{})\n'
          'if g not in gr: print("нет группы в access.json: "+p); sys.exit(3)\n'
          'bylo=gr[g].get("requireMention",True)\n'
          'print(json.dumps(dict(bylo=bylo,stalo=v)))\n'
          'if bylo!=v:\n'
          '  gr[g]["requireMention"]=v\n'
          '  import shutil; shutil.copy2(p,p+".bak-gruppa")\n'
          '  t=p+".tmp"; json.dump(a,open(t,"w",encoding="utf-8"),ensure_ascii=False,indent=2); os.replace(t,p)\n')


def plan_direktora(mashina, n=None):
    """Что менять в access.json каждой машины: у бота директора requireMention=false (слушает группу), у остальных true (только по упоминанию)."""
    n = n or prochitat()
    if mashina not in MASHINY:
        raise SystemExit(f'машина: {", ".join(MASHINY)}')
    if not n['chat_id']:
        raise SystemExit('chat_id группы не задан (gruppa.py nastroit --chat …)')
    return [dict(mashina=m, ssh=MASHINY[m][0], fayl=f'~/.claude/channels/{MASHINY[m][1]}/access.json', chat_id=n['chat_id'], requireMention=(m != mashina))
            for m in MASHINY]


def primenit_plan(plan, run=subprocess.run):
    """Применяет plan_direktora: по ssh (или локально) правит ТОЛЬКО requireMention группы; нет группы в access.json — отказ этой машины. → список строк-итогов."""
    itog = []
    for x in plan:
        v = '0' if x['requireMention'] is False else '1'
        cmd = ['python3', '-I', '-c', PRAVKA, x['fayl'], x['chat_id'], v]
        if x['ssh']:
            cmd = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', x['ssh'], ' '.join(map(__import__('shlex').quote, cmd))]
        pr = run(cmd, capture_output=True, text=True, timeout=30)
        itog.append(f"{x['mashina']}: {'ok ' if pr.returncode == 0 else 'ОТКАЗ '}{(pr.stdout or pr.stderr).strip()[:200]}")
    return itog


def main(argv=None):
    ap = argparse.ArgumentParser(prog='gruppa.py')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('adresat')
    sub.add_parser('pokazat')
    q = sub.add_parser('nastroit')
    q.add_argument('--rezhim')
    q.add_argument('--chat')
    q.add_argument('--bot')
    q.add_argument('--zapasnoj')
    q.add_argument('--vedushchie')
    dd = sub.add_parser('direktor')
    dd.add_argument('mashina')
    dd.add_argument('--primenit', action='store_true')
    x = ap.parse_args(argv)
    if x.cmd == 'adresat':
        print(adresat())
    elif x.cmd == 'pokazat':
        print(json.dumps(prochitat(), ensure_ascii=False, indent=1))
    elif x.cmd == 'nastroit':
        print(json.dumps(nastroit(x.rezhim, x.chat, x.bot, x.zapasnoj, vedushchie=x.vedushchie), ensure_ascii=False))
    elif x.cmd == 'direktor':
        plan = plan_direktora(x.mashina)
        if not x.primenit:
            print('ПОКАЗ (ничего не менялось; применить — добавь --primenit):')
            for p in plan:
                print(f"  {p['mashina']}: {p['fayl']} → groups[{p['chat_id']}].requireMention = {str(p['requireMention']).lower()}")
        else:
            print('\n'.join(primenit_plan(plan)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
