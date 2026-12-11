"""Buduje formatkę „Oświadczenie do PINB” (informacja uprawnionego geodety) w stylu operatu.

Treść i układ są z pisma, które brat robił dotąd ręcznie (Word z Bahnschriftem, logo
w treści, adresat w tabeli bez krawędzi). Strój — z formatek operatu: ten sam plik
bazowy (logo, stopka, style, marginesy) co spis treści, a na końcu
`ujednolic_wyglad.ujednolic` nakłada krój, rozmiary i przystanki jak wszędzie indziej.

Formatkę buduje skrypt, a nie ręka w Wordzie, żeby było widać, skąd się wzięła każda
komórka tabeli i każdy znacznik — i żeby dało się ją odtworzyć. Poprawki brata idą
potem normalnie, w Wordzie, w gotowym pliku; skrypt nie nadpisze go bez `--nadpisz`.

    python narzedzia/utworz_oswiadczenie_pinb.py [--nadpisz] [--cel plik.docx]
"""
import argparse
import copy
import sys
from pathlib import Path

import docx
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, Twips

KORZEN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KORZEN / "narzedzia"))
sys.path.insert(0, str(KORZEN))
import ujednolic_wyglad  # noqa: E402

BAZA = KORZEN / "szablony" / "spis_tresci_wzor.docx"
CEL = KORZEN / "szablony" / "oswiadczenie_PINB_wzor.docx"

STYL = "Bezodstpw"                     # „Bez odstępów” — jak w pozostałych formatkach
ETYKIETA = Pt(9)                       # podpisy pól w tabeli
WARTOSC = Pt(10)                       # wartości w tabeli, pogrubione

# Siatka tabeli z pisma brata (osiem kolumn), przeskalowana do szerokości tabel wykazów
# (8931 twipów) — dokumenty z jednej teczki mają mieć tabele tej samej szerokości.
KOLUMNY = [500, 1412, 1769, 1421, 1276, 638, 638, 1277]
assert sum(KOLUMNY) == 8931


def _akapit(dokument, biegi=(), wyrownanie=None, rozmiar=Pt(10), wciecie=None):
    """Akapit w stylu „Bez odstępów”. `biegi` = [(tekst, {"b": .., "u": .., "strike": ..})]."""
    akapit = dokument.add_paragraph()
    _styl(akapit)
    # wprost, bo „Bez odstępów” w tych formatkach justuje — a adres wyjustowany
    # rozjeżdża się w linijce na całą szerokość bloku
    akapit.alignment = WD_ALIGN_PARAGRAPH.LEFT if wyrownanie is None else wyrownanie
    if wciecie is not None:
        akapit.paragraph_format.left_indent = wciecie
    if not biegi:
        akapit.add_run("").font.size = rozmiar
    for tekst, cechy in biegi:
        _bieg(akapit, tekst, rozmiar, **cechy)
    return akapit


def _styl(akapit):
    ppr = akapit._p.get_or_add_pPr()
    styl = ppr.find(qn("w:pStyle"))
    if styl is None:
        styl = OxmlElement("w:pStyle")
        ppr.insert(0, styl)
    styl.set(qn("w:val"), STYL)


def _bieg(akapit, tekst, rozmiar, b=False, u=False, strike=False):
    bieg = akapit.add_run(tekst)
    bieg.font.name = ujednolic_wyglad.KROJ
    bieg.font.size = rozmiar
    bieg.bold = b or None
    bieg.underline = u or None
    if strike:
        bieg.font.strike = True
    return bieg


def _krawedzie(komorka):
    tc_pr = komorka._tc.get_or_add_tcPr()
    krawedzie = OxmlElement("w:tcBorders")
    for strona in ("top", "left", "bottom", "right"):
        el = OxmlElement(f"w:{strona}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), "4")
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), "000000")
        krawedzie.append(el)
    # kolejność w tcPr: tcW, gridSpan, vMerge, tcBorders, shd, noWrap, tcMar, ..., vAlign
    nastepne = [e for e in tc_pr if e.tag in (qn("w:shd"), qn("w:noWrap"), qn("w:tcMar"),
                                              qn("w:textDirection"), qn("w:tcFitText"),
                                              qn("w:vAlign"), qn("w:hideMark"))]
    if nastepne:
        nastepne[0].addprevious(krawedzie)
    else:
        tc_pr.append(krawedzie)


def _tresc_komorki(komorka, akapity):
    """`akapity` = lista list biegów; każdy biegi = [(tekst, rozmiar, cechy)]."""
    komorka.paragraphs[0]._p.getparent().remove(komorka.paragraphs[0]._p)
    for biegi in akapity:
        akapit = komorka.add_paragraph()
        _styl(akapit)
        akapit.alignment = WD_ALIGN_PARAGRAPH.LEFT
        if not biegi:
            akapit.add_run("").font.size = ETYKIETA
        for tekst, rozmiar, cechy in biegi:
            _bieg(akapit, tekst, rozmiar, **cechy)


def _pole(etykieta, wartosc):
    """Komórka „podpis nad wartością” — tak jak w piśmie brata."""
    return [[(etykieta, ETYKIETA, {})], [(wartosc, WARTOSC, {"b": True})]]


def _tabela(dokument):
    wiersze = [
        # (komórki: (zakres kolumn siatki, treść))
        [((0, 1), [[("A", ETYKIETA, {"b": True})]]),
         ((1, 8), [[("DANE IDENTYFIKACYJNE BUDOWY", ETYKIETA, {"b": True})]])],
        [((0, 8), [[("Określić rodzaj całego zamierzenia budowlanego, rodzaj obiektu "
                     "lub zespołu obiektów", ETYKIETA, {})],
                   [],
                   [("{{ pinb_zamierzenie }}", WARTOSC, {"b": True})]])],
        [((0, 2), _pole("Miejscowość", "{{ polozenie_gmina_teryt }} {{ polozenie_gmina }}")),
         ((2, 5), _pole("Ulica", "{{ ulica or '-' }}")),
         ((5, 7), _pole("Nr", "{{ nr_budynku or '-' }}")),
         ((7, 8), _pole("Nr lokalu", "{{ nr_lokalu or '-' }}"))],
        [((0, 3), _pole("Nr działki / działek", "{{ nr_dzialki }}")),
         ((3, 8), _pole("Obręb", "{{ polozenie_obreb_teryt }} {{ polozenie_obreb }}"))],
        [((0, 4), _pole("Sygnatura decyzji o pozwoleniu na budowę / sygnatura zgłoszenia",
                        "{{ pinb_sygnatura }}")),
         ((4, 6), _pole("Data wydania", "{{ pinb_data_wydania }}")),
         ((6, 8), _pole("Wydana przez", "{{ pinb_wydana_przez }}"))],
    ]
    tabela = dokument.add_table(rows=len(wiersze), cols=len(KOLUMNY))
    tabela.alignment = WD_TABLE_ALIGNMENT.CENTER
    tabela.autofit = False
    tbl_pr = tabela._tbl.tblPr
    for stary in tbl_pr.findall(qn("w:tblStyle")):
        tbl_pr.remove(stary)
    szerokosc = tbl_pr.find(qn("w:tblW"))
    if szerokosc is None:
        szerokosc = OxmlElement("w:tblW")
        tbl_pr.append(szerokosc)
    szerokosc.set(qn("w:w"), str(sum(KOLUMNY)))
    szerokosc.set(qn("w:type"), "dxa")
    uklad = OxmlElement("w:tblLayout")
    uklad.set(qn("w:type"), "fixed")
    # tblLayout stoi po tblW/jc/tblCellSpacing/tblInd/tblBorders/shd, przed tblCellMar/tblLook
    # marginesy komórek jak w piśmie brata, trochę szersze z boków — bez nich tekst
    # dotyka krawędzi
    marginesy = OxmlElement("w:tblCellMar")
    for strona, wartosc in (("top", 40), ("left", 85), ("bottom", 40), ("right", 85)):
        el = OxmlElement(f"w:{strona}")
        el.set(qn("w:w"), str(wartosc))
        el.set(qn("w:type"), "dxa")
        marginesy.append(el)
    for stary in tbl_pr.findall(qn("w:tblCellMar")):
        tbl_pr.remove(stary)
    nastepne = [e for e in tbl_pr if e.tag == qn("w:tblLook")]
    if nastepne:
        nastepne[0].addprevious(uklad)
        nastepne[0].addprevious(marginesy)
    else:
        tbl_pr.append(uklad)
        tbl_pr.append(marginesy)
    for kolumna, szer in zip(tabela._tbl.tblGrid.findall(qn("w:gridCol")), KOLUMNY):
        kolumna.set(qn("w:w"), str(szer))

    for nr, komorki in enumerate(wiersze):
        wiersz = tabela.rows[nr]
        for (od, do), tresc in komorki:
            komorka = wiersz.cells[od]
            if do - od > 1:
                komorka = komorka.merge(wiersz.cells[do - 1])
            komorka.width = Twips(sum(KOLUMNY[od:do]))
            _krawedzie(komorka)
            # podpis i wartość od góry komórki — `generator.wyrownaj_komorki_stanow` i tak
            # ustawia tak komórki z dwoma akapitami, a tu ma być jednakowo w całej tabeli
            komorka.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.TOP
            _tresc_komorki(komorka, tresc)
    # wiersz z sygnaturą zostaje wyższy — w piśmie brata było tam miejsce na dopisek
    wysokosc = OxmlElement("w:trHeight")
    wysokosc.set(qn("w:val"), "850")
    tabela.rows[4]._tr.get_or_add_trPr().append(wysokosc)
    return tabela


def zbuduj(cel: Path) -> None:
    dokument = docx.Document(BAZA)
    cialo = dokument.element.body
    logo = None
    for element in list(cialo):
        if element.tag == qn("w:sectPr"):
            continue
        if logo is None and element.tag == qn("w:p") and element.findall(".//" + qn("wp:anchor")):
            logo = element          # zostaje: to samo logo, ta sama kotwica co w spisie treści
            continue
        cialo.remove(element)
    if logo is None:
        raise SystemExit(f"W {BAZA.name} nie ma logo — nie mam z czego zbudować formatki.")

    prawo, srodek, wyjustuj = (WD_ALIGN_PARAGRAPH.RIGHT, WD_ALIGN_PARAGRAPH.CENTER,
                               WD_ALIGN_PARAGRAPH.JUSTIFY)
    b = {"b": True}

    # data obok logo, jak „Pszczyna, …” w spisie treści — `_oblewanie` stawia logo z boku,
    # gdy następny akapit jest wyrównany do prawej
    _akapit(dokument, [("Pszczyna, ", {}), ("{{ pinb_data }}", b)], prawo)
    for _ in range(5):
        _akapit(dokument)
    _akapit(dokument, [("Uprawniony geodeta:", {})])
    _akapit(dokument, [("Imię:\t", {}), ("Jakub", b)])
    _akapit(dokument, [("Nazwisko:\t", {}), ("Stania", b)])
    _akapit(dokument, [("Uprawnienia zawodowe:\t", {}), ("23266 (1,2,3,4)", b)])
    for _ in range(3):
        _akapit(dokument)
    # adresat po prawej, jak w piśmie brata (tam: tabela bez krawędzi wcięta o 5866 twipów);
    # wiersze dzieli sam tekst z formularza — każda linijka adresu w osobnej linii
    _akapit(dokument, [("{{ pinb_adresat }}", b)], rozmiar=Pt(12), wciecie=Twips(5103))
    for _ in range(4):
        _akapit(dokument)
    # Podtytuł tego samego rozmiaru co tytuł — `ujednolic` bierze wtedy oba za jeden blok
    # tytułu (jak dwa wiersze tytułu wykazu). Jako 12 pt zostałby nagłówkiem i stał
    # 14 pt pod tytułem, oderwany od niego. U brata oba wiersze też miały jeden rozmiar.
    _akapit(dokument, [("INFORMACJA UPRAWNIONEGO GEODETY", b)], srodek, rozmiar=Pt(14))
    _akapit(dokument, [("zgodnie z art. 57 ust. 1 pkt 5 Prawo Budowlane", b)], srodek,
            rozmiar=Pt(14))
    _akapit(dokument)
    _tabela(dokument)
    _akapit(dokument)
    # Skreślenie niewybranej możliwości („zgodnie / niezgodnie*”) robią znaczniki biegów
    # {%r %}: docxtpl usuwa cały bieg ze znacznikiem, więc z każdej pary zostaje jeden
    # bieg — skreślony albo zwykły. Każde słowo skreśla się **tylko** wtedy, gdy wybrano
    # to drugie: bez wyboru (pusta wartość) pismo nie może samo stwierdzić zgodności,
    # której geodeta nie zaznaczył — zostaje „zgodnie / niezgodnie*” do skreślenia ręcznie.
    s = {"b": True, "strike": True}
    _akapit(dokument, [
        ("Niniejszym informuję że ww. obiekt budowlany jest usytuowany ", b),
        ("{%r if pinb_zgodnosc == 'niezgodnie' %}", b), ("zgodnie", s),
        ("{%r else %}", b), ("zgodnie", b), ("{%r endif %}", b),
        (" / ", b),
        ("{%r if pinb_zgodnosc == 'zgodnie' %}", b), ("niezgodnie", s),
        ("{%r else %}", b), ("niezgodnie", b), ("{%r endif %}", b),
        ("* z projektem zagospodarowania działki lub terenu.", b),
    ], wyjustuj)

    wlasciwosci = dokument.core_properties
    wlasciwosci.title = "Informacja uprawnionego geodety"
    wlasciwosci.subject = ""
    wlasciwosci.author = ""
    wlasciwosci.last_modified_by = ""
    wlasciwosci.keywords = ""
    wlasciwosci.comments = ""
    wlasciwosci.revision = 1

    cel.parent.mkdir(parents=True, exist_ok=True)
    dokument.save(cel)
    podsumowanie = ujednolic_wyglad.ujednolic(cel, ujednolic_wyglad._stopka_wzorcowa())
    print(f"{cel}: " + ", ".join(f"{k} {v}" for k, v in podsumowanie.items() if v))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cel", type=Path, default=CEL)
    parser.add_argument("--nadpisz", action="store_true",
                        help="zastąp istniejący plik (bez tego skrypt go nie ruszy)")
    argumenty = parser.parse_args()
    if argumenty.cel.exists() and not argumenty.nadpisz:
        raise SystemExit(f"{argumenty.cel} już jest — poprawki rób w Wordzie; "
                         "żeby zbudować go od nowa, dodaj --nadpisz.")
    zbuduj(argumenty.cel)
