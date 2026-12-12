"""Ворота перед показом владельцу: паспорта прогона против эталонов владельца (`etalony-vladelca.json`, T-20261212-11). Только чтение, 0 денег.

    python3 -m tools.scout.konveyer.sverka_etalon --progon <папка> [--progon …] [--otsev <otsev.txt входа> …] [--etalony <файл>]

Код возврата: 0 — всё совпало; 1 — есть расхождения (владельцу не показывать); 2 — сверять нечем (файл эталонов, паспорта).
Паспорт по товару — тот же, что показывает страница (`stranica.vybrat_pasport`). Порогов здесь нет: решают шаги конвейера.
Не проверенное — расхождение: молчание паспорта не значит, что замечание учтено.
"""
import argparse
import os
import sys

from . import stranica as S

ETALONY = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'etalony-vladelca.json')
RESHENO = ('proshla', 'ne_proshla')
NET_RAZMEROV_MCP = ('нет размеров в MCP', 'нет в MCP')     # строки `vhod_mcp`; сверяет тест


def shag(d: dict, imya: str) -> dict:
    return next((z for z in d['shagi'] if z.get('imya') == imya), {})


def na_vhode(d: dict) -> str:
    """Что стало с товаром на входе, словами; пусто — прошёл."""
    z = shag(d, 'put')
    if z.get('status') == 'proshla':
        return ''
    return 'не прошёл вход: ' + (S.chistaya(z.get('prichina'), 90) or 'шаг входа не выполнен')


def forma_ne_brak(spisok: list, d: dict) -> str:
    z = shag(d, 'forma')
    glazom = (z.get('chisla') or {}).get('polosa') == 'glazom' or 'глазом' in str(z.get('prichina'))
    g, nadpis = S.razobrat(d)
    if g == 'forma':
        return nadpis
    if z.get('status') == 'proshla' or (z.get('status') == 'ne_provereno' and glazom):
        return ''
    return 'форма не проверялась'


def cvet_provereno(spisok: list, d: dict) -> str:
    return '' if shag(d, 'cvet').get('status') in RESHENO else 'цвет не проверялся'


def prorezi_provereny(spisok: list, d: dict) -> str:
    v_forme = (shag(d, 'forma').get('chisla') or {}).get('prorezi')                 # прорези — часть формы: пометка у любого другого шага не проверка
    est = shag(d, 'proreza').get('status') in RESHENO or v_forme not in (None, 'ne_provereno')
    return '' if est else 'проверки прорезей в паспорте нет'


def vhodit(spisok: list, d: dict) -> str:
    return na_vhode(d)


def razmery_iz_mcp(spisok: list, d: dict) -> str:
    pr = str(shag(d, 'put').get('prichina'))
    return '' if pr.startswith(NET_RAZMEROV_MCP) else na_vhode(d)


def put_mv(spisok: list, d: dict) -> str:
    put = (d.get('put') or {}).get('put')
    return na_vhode(d) or ('' if put == 'mv' else f'идёт не по нескольким фото (путь: {put or "не записан"})')


def est_model(spisok: list, d: dict) -> str:
    return '' if S.model_tovara(spisok) else 'модели в паспортах нет'


PROVERKI = {  # имя в файле эталонов → (что должно быть, проверка; пустая строка = совпало, иначе что на деле)
    'forma_ne_brak': ('форма не брак', forma_ne_brak),
    'cvet_provereno': ('цвет проверен', cvet_provereno),
    'prorezi_provereny': ('прорези проверены', prorezi_provereny),
    'vhodit': ('проходит вход', vhodit),
    'razmery_iz_mcp': ('размеры из MCP, без них не входит', razmery_iz_mcp),
    'put_mv': ('идёт по нескольким фото', put_mv),
    'est_model': ('модель есть', est_model),
}


def chitat_etalony(put: str) -> list[dict]:
    d = S.chitat_json(put)
    et = (d or {}).get('etalony') if isinstance(d, dict) else None
    if not et:
        raise ValueError(f'эталоны не читаются или пусты: {put}')
    vidali = set()
    for e in et:
        n, zh = e.get('nomer'), e.get('zhdem')
        if not n or n in vidali or not zh or not e.get('slova') or not e.get('istochnik'):
            raise ValueError(f'эталон без номера, слов, источника, ожиданий или повтор номера: {n}')
        chuzhie = [x for x in zh if x not in PROVERKI]
        if chuzhie:
            raise ValueError(f'{n}: неизвестная проверка {chuzhie}')
        vidali.add(n)
    if os.path.abspath(put) == ETALONY:                                          # рабочий набор — вместе со словами из журнала товара
        from . import zhurnal_tovara as ZH
        return ZH.etalony()
    return et


def chitat_otsev(fajly: list[str] | None) -> dict:
    """`otsev.txt` входа (`vhod_mcp`): «номер<TAB>причина» — товар, не вошедший в прогон, паспорта не имеет."""
    out = {}
    for put in fajly or []:
        with open(put, encoding='utf-8') as f:
            for line in f:
                n, _, why = line.rstrip('\n').partition('\t')
                if why:
                    out[n] = why
    return out


def sverit(etalony: list[dict], vse: dict, otsev: dict) -> list[dict]:
    """→ расхождения: [{nomer, imya, slova, istochnik, zhdali, na_dele}]."""
    out = []
    for e in etalony:
        n = e['nomer']
        for imya in e['zhdem']:
            zhdali, fn = PROVERKI[imya]
            if n in otsev:                                  # вход отсеял: совпадает только там, где владелец этого и ждал
                na_dele = '' if imya == 'razmery_iz_mcp' and otsev[n].startswith(NET_RAZMEROV_MCP) else f'вход отсеял: {otsev[n]}'
            elif n not in vse:
                na_dele = 'паспорта нет'
            else:
                na_dele = fn(vse[n], S.vybrat_pasport(vse[n])[1])
            if na_dele:
                out.append({'nomer': n, 'imya': e.get('imya') or n, 'slova': e['slova'], 'istochnik': e['istochnik'], 'zhdali': zhdali, 'na_dele': na_dele})
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description='Сверка паспортов прогона с эталонами владельца')
    ap.add_argument('--progon', action='append', required=True, help='папка прогона (можно несколько)')
    ap.add_argument('--otsev', action='append', help='otsev.txt входа: товары, не вошедшие в прогон')
    ap.add_argument('--etalony', default=ETALONY)
    a = ap.parse_args(argv)
    try:
        etalony = chitat_etalony(a.etalony)
        otsev = chitat_otsev(a.otsev)
    except (OSError, ValueError) as e:
        print(f'СВЕРЯТЬ НЕЧЕМ: {e}')
        return 2
    vse, bitye = S.chitat_progony(a.progon)
    if not vse or bitye:
        print(f'СВЕРЯТЬ НЕЧЕМ: паспортов {len(vse)}, не прочитано {len(bitye)}')
        return 2
    rash = sverit(etalony, vse, otsev)
    for r in rash:
        print(f'РАСХОЖДЕНИЕ …{r["nomer"][-6:]} {r["imya"]}: «{r["slova"]}» ({r["istochnik"]}) → ждали: {r["zhdali"]}; на деле: {r["na_dele"]}')
    tovarov = len({r['nomer'] for r in rash})
    print(f'эталонов {len(etalony)} · совпали {len(etalony) - tovarov} · расходятся {tovarov} (проверок не прошло: {len(rash)})')
    return 1 if rash else 0


if __name__ == '__main__':
    sys.exit(main())
