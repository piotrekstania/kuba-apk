"""Oświadczenie do PINB — pismo z danych operatu, które nie jest częścią operatu.

Geodezyjna inwentaryzacja powykonawcza włącza na dole formularza kartę „Oświadczenie
do PINB”. Z niej i z „Położenia” powstaje osobny plik Worda `oswiadczenie_PINB.docx`
w katalogu operatu — nie kafelek przy składaniu i nie strona scalonego PDF-a. „Złóż PDF”
robi z niego osobny `oswiadczenie_PINB.pdf`, nazwany jak plik Worda.

Testy idą na **prawdziwych** formatkach (spis treści i oświadczenie): literówka w tekście
opcji „rodzaj pracy” po jednej stronie i w `aktywne_gdy` po drugiej po cichu wyłączyłaby
całą kartę, a syntetyczny szablon by tego nie zobaczył.
"""
from __future__ import annotations

import builtins
import errno
import hashlib
import html
import io
import itertools
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import types
import zipfile
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import unquote

import pytest
from docx import Document
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (ArrayObject, ByteStringObject, DictionaryObject, NameObject,
                           NullObject, NumberObject, TextStringObject)

from app import db, generator, main, operaty, opisy, pdf, szablony
from test_ujednolic_wyglad import BEZ_CZCIONKI, kolejnosc_schematu, ujw

# Prawdziwy wsad, zanim atrapy z `conftest.py` go podmienią — dla testów, które sprawdzają
# sam wsad LibreOffice'a (na atrapie programu `soffice`, a nie całej konwersji).
_PRAWDZIWY_WSAD = pdf.docx_na_pdf_wsad

KORZEN = Path(__file__).resolve().parent.parent
INWENTARYZACJA = "Geodezyjna inwentaryzacja powykonawcza obiektów budowlanych"
MAPA = "Sporządzenie mapy do celów projektowych"
ADRESAT = ("Powiatowy Inspektorat Nadzoru Budowlanego w Tychach\r\n"
           "ul. Grota-Roweckiego 42\r\n43-100 Tychy")
FORMATKI = ("spis_tresci_wzor.docx", "spis_tresci_wzor.json",
            "oswiadczenie_PINB_wzor.docx", "oswiadczenie_PINB_wzor.json",
            "zamierzenia_budowlane.json")


@pytest.fixture
def pinb(klient, monkeypatch):
    """Klient z prawdziwym spisem treści i formatką oświadczenia oraz kawałkiem TERYT-u."""
    for nazwa in FORMATKI:
        shutil.copy(KORZEN / "szablony" / nazwa, klient.srodowisko.szablony / nazwa)
    jednostki = {"24": "śląskie", "2477": "Tychy", "247701_1": "Tychy"}
    monkeypatch.setattr(generator.teryt, "jednostka",
                        lambda i: {"id": i, "nazwa": jednostki[i]} if i in jednostki else None)
    monkeypatch.setattr(generator.teryt, "obreb",
                        lambda i: {"id": i, "nazwa": "Tychy"} if i == "247701_1.0001" else None)
    return klient


def _formularz(rodzaj: str = INWENTARYZACJA, **pola) -> dict[str, str]:
    """Komplet pól, jaki wysyła przeglądarka (pułapka 13a) — karta PINB tylko wtedy,
    gdy rodzaj pracy ją włącza: wyłączonych pól przeglądarka nie wysyła wcale."""
    dane = {
        "pole__nr_roboty": "GK.6640.77.2026",
        "pole__nr_operatu": "",
        "pole__data_zgloszenia": "2026-11-02",
        "pole__data_zakonczenia": "2026-11-27",
        "pole__rodzaj_pracy": rodzaj,
        "pole__polozenie__wojewodztwo": "24",
        "pole__polozenie__powiat": "2477",
        "pole__polozenie__gmina": "247701_1",
        "pole__polozenie__obreb": "247701_1.0001",
        "pole__nr_dzialki": "123/4",
        "pole__ulica": "Przykładowa",
        "pole__nr_budynku": "12A",
        "pole__nr_lokalu": "",
    }
    if rodzaj == INWENTARYZACJA:
        dane.update({
            "pole__pinb_data": "2026-11-30",
            "pole__pinb_adresat": ADRESAT,
            "pole__pinb_zamierzenie": "Budynek mieszkalny jednorodzinny",
            "pole__pinb_sygnatura": "",
            "pole__pinb_data_wydania": "",
            "pole__pinb_wydana_przez": "",
            "pole__pinb_zgodnosc": "zgodnie",
        })
    dane.update({f"pole__{klucz}": wartosc for klucz, wartosc in pola.items()})
    return dane


def _zapisz(klient, edytuj: int | None = None, dodatkowe: dict | None = None,
            **kwargs) -> dict:
    """`dodatkowe` — pola spoza `pole__`, np. ukryte `wstawione__…` skryptu adresata."""
    adres = "/generuj/spis_tresci_wzor" + (f"?edytuj={edytuj}" if edytuj else "")
    odpowiedz = klient.post(adres, data={**_formularz(**kwargs), **(dodatkowe or {})},
                            follow_redirects=False)
    assert odpowiedz.status_code == 303, odpowiedz.text[-2000:]
    return db.dokumenty()[0] if edytuj is None else db.dokument(edytuj)


def _katalog(klient, wpis) -> Path:
    return klient.srodowisko.wyniki / wpis["katalog"]


def _akapity(plik: Path) -> list[str]:
    """Tekst dokumentu akapit po akapicie — także w komórkach tabel."""
    xml = zipfile.ZipFile(plik).read("word/document.xml").decode("utf-8")
    # docxtpl zamienia „\n” z pola na <w:br/> — w tekście liczymy to jako nową linijkę
    xml = xml.replace("<w:br/>", "<w:t>\n</w:t>")
    return ["".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", akapit))
            for akapit in re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S)]


def _przekreslone(plik: Path) -> list[str]:
    xml = zipfile.ZipFile(plik).read("word/document.xml").decode("utf-8")
    return [tekst for bieg, tekst in re.findall(r"<w:r>(.*?)<w:t[^>]*>([^<]*)</w:t>", xml, flags=re.S)
            if "<w:strike/>" in bieg]


# --- dokument ------------------------------------------------------------------

def test_inwentaryzacja_robi_oswiadczenie_z_danych_karty_i_polozenia(pinb):
    wpis = _zapisz(pinb)

    plik = _katalog(pinb, wpis) / "oswiadczenie_PINB.docx"
    assert plik.is_file()
    akapity = _akapity(plik)
    tekst = "\n".join(akapity)
    assert "Pszczyna, 30.11.2026" in akapity
    # adres linijka po linijce, bez „\r” z przeglądarki
    assert ("Powiatowy Inspektorat Nadzoru Budowlanego w Tychach\nul. Grota-Roweckiego 42\n"
            "43-100 Tychy") in tekst
    assert "\r" not in tekst
    for wartosc in ("Budynek mieszkalny jednorodzinny", "247701_1 Tychy", "Przykładowa", "12A",
                    "123/4", "247701_1.0001 Tychy", "INFORMACJA UPRAWNIONEGO GEODETY"):
        assert wartosc in akapity, wartosc
    assert "-" in akapity, "pusty nr lokalu ma być kreską, jak w piśmie brata"
    assert "{{" not in tekst and "{%" not in tekst


@pytest.mark.parametrize("wybor, skreslone", [("zgodnie", ["niezgodnie"]),
                                               ("niezgodnie", ["zgodnie"]),
                                               ("", [])])
def test_niewybrana_mozliwosc_jest_skreslona(pinb, wybor, skreslone):
    """„zgodnie / niezgodnie*” — w piśmie brata niepotrzebne było skreślone ręcznie.
    Bez wyboru (żądanie bez pola) nie skreślamy niczego: pismo nie może samo stwierdzić
    zgodności, której geodeta nie zaznaczył."""
    wpis = _zapisz(pinb, pinb_zgodnosc=wybor)

    plik = _katalog(pinb, wpis) / "oswiadczenie_PINB.docx"
    assert _przekreslone(plik) == skreslone
    assert any("usytuowany zgodnie / niezgodnie* z projektem" in a for a in _akapity(plik))
    # skreślenie siedzi we właściwościach biegu — Word odrzuca je nie na swoim miejscu
    assert kolejnosc_schematu(plik) == []


def test_inna_praca_nie_robi_oswiadczenia(pinb):
    """Większość operatów to nie inwentaryzacja — strona składania nie mówi o piśmie,
    którego nie ma, a „Złóż PDF” nie próbuje go zamieniać."""
    wpis = _zapisz(pinb, rodzaj=MAPA)
    katalog = _katalog(pinb, wpis)

    assert not (katalog / "oswiadczenie_PINB.docx").exists()
    assert (katalog / "spis_tresci.docx").is_file()
    assert "Poza operatem" not in pinb.get(f"/scal/{wpis['katalog']}").text
    odpowiedz = _zloz(pinb, wpis)
    assert "blad=" not in odpowiedz.headers["location"]
    assert not (katalog / "oswiadczenie_PINB.pdf").exists()


def test_oswiadczenie_nie_jest_kafelkiem_operatu(pinb):
    wpis = _zapisz(pinb)
    katalog = _katalog(pinb, wpis)
    (katalog / "oswiadczenie_PINB.pdf").write_bytes(b"%PDF-1.4 stary")

    nazwy = [p.name for p in operaty.pliki(katalog)]
    strona = pinb.get(f"/scal/{wpis['katalog']}").text

    assert "spis_tresci.docx" in nazwy
    assert "oswiadczenie_PINB.docx" not in nazwy and "oswiadczenie_PINB.pdf" not in nazwy
    assert 'data-nazwa="oswiadczenie_PINB.docx"' not in strona
    assert "Poza operatem" in strona and "oswiadczenie_PINB.pdf" in strona


# --- „Złóż PDF” --------------------------------------------------------------------

def _zloz(klient, wpis, pliki=("spis_tresci.docx",)):
    return klient.post(f"/scal/{wpis['katalog']}", data={"plik": list(pliki)},
                       follow_redirects=False)


def _kafelki_strony(klient, wpis) -> list[str]:
    """Kafelki, które strona składania wysyła, gdy brat niczego nie wyłączy krzyżykiem."""
    strona = klient.get(f"/scal/{wpis['katalog']}").text
    return [html.unescape(nazwa)
            for nazwa in re.findall(r'<input type="hidden" name="plik" value="([^"]*)"', strona)]


def _zloz_jak_strona(klient, wpis):
    """„Złóż PDF” z kompletem kafelków ze strony — tak jak przeglądarka."""
    return _zloz(klient, wpis, pliki=_kafelki_strony(klient, wpis))


def _ramka(klient, wpis) -> str:
    """HTML ramki „Poza operatem” ze strony składania, białe znaki ściśnięte do spacji;
    pusty, gdy ramki nie ma."""
    strona = klient.get(f"/scal/{wpis['katalog']}").text
    if '<div class="osobne">' not in strona:
        return ""
    poczatek = strona.index('<div class="osobne">')
    return re.sub(r"\s+", " ", strona[poczatek:strona.index("</div>", poczatek)])


# Link „Otwórz PDF” do PDF-a pisma — z cudzysłowem, żeby nie łapał kopii `…_podpisane.pdf`.
LINK_PDF_PISMA = '/osobny/oswiadczenie_PINB.pdf"'


def test_zloz_pdf_robi_osobny_pdf_oswiadczenia(pinb):
    wpis = _zapisz(pinb)
    katalog = _katalog(pinb, wpis)

    odpowiedz = _zloz(pinb, wpis)

    assert odpowiedz.status_code == 303 and "blad=" not in odpowiedz.headers["location"]
    osobny = katalog / "oswiadczenie_PINB.pdf"
    assert osobny.is_file()
    assert PdfReader(str(osobny)).metadata.get("/Title") == "oswiadczenie_PINB"
    # operat złożył się bez pisma: atrapa konwersji daje jedną stronę na plik
    assert len(PdfReader(str(katalog / operaty.nazwa_wyniku(katalog))).pages) == 1
    strona = pinb.get(odpowiedz.headers["location"]).text
    link = f'/scal/{wpis["katalog"]}/osobny/oswiadczenie_PINB.pdf'
    assert link in strona
    plik = pinb.get(link)
    assert plik.status_code == 200 and plik.headers["content-type"] == "application/pdf"


def test_osobny_pdf_powstaje_nawet_gdy_operat_sie_nie_zlozy(pinb):
    """Pismo do urzędu nie czeka na teczkę: kłopot ze składaniem operatu (tu: żaden
    kafelek nie został włączony) nie może zatrzymać osobnego PDF-a."""
    wpis = _zapisz(pinb)

    odpowiedz = _zloz(pinb, wpis, pliki=())

    assert "blad=" in odpowiedz.headers["location"]
    assert (_katalog(pinb, wpis) / "oswiadczenie_PINB.pdf").is_file()


def _czytnik_trzyma(podmiana, nazwa: str = "oswiadczenie_PINB.pdf") -> None:
    """PDF otwarty w czytniku na Windowsie: pliku o tej nazwie nie da się ani nadpisać,
    ani podmienić innym — Windows odmawia jednego i drugiego."""
    prawdziwe_polacz, prawdziwe_podmien = pdf.polacz_pdf, os.replace

    def polacz(pliki, cel, *args, **kwargs):
        if Path(cel).name == nazwa:
            raise PermissionError(13, "Permission denied", str(cel))
        return prawdziwe_polacz(pliki, cel, *args, **kwargs)

    def podmien(zrodlo, cel, *args, **kwargs):
        if Path(cel).name == nazwa:
            raise PermissionError(13, "Permission denied", str(cel))
        return prawdziwe_podmien(zrodlo, cel, *args, **kwargs)

    podmiana.setattr(pdf, "polacz_pdf", polacz)
    podmiana.setattr(os, "replace", podmien)


def test_pdf_oswiadczenia_otwarty_w_czytniku_to_komunikat(pinb, monkeypatch):
    wpis = _zapisz(pinb)
    _czytnik_trzyma(monkeypatch)

    odpowiedz = _zloz(pinb, wpis)

    katalog = _katalog(pinb, wpis)
    assert (katalog / operaty.nazwa_wyniku(katalog)).is_file(), "operat miał się złożyć"
    strona = pinb.get(odpowiedz.headers["location"]).text
    assert "Złożone." in strona
    assert "oswiadczenie_PINB.pdf" in strona and "Zamknij" in strona
    assert not [p.name for p in katalog.iterdir() if "czesciowy" in p.name]


def test_urwany_zapis_pdf_pisma_nie_zostaje_w_katalogu(pinb, monkeypatch):
    """Zapis PDF-a pisma przerwany w połowie (pełny dysk) zostawiał w katalogu urwany plik
    ze świeżą datą — a PDF-a nowszego od pisma „Złóż PDF” nie robi od nowa, więc zostawał
    na zawsze, z linkiem „Otwórz PDF” do pliku, który się nie otwiera. A komunikat kazał
    sprawdzać dokument w Wordzie, choć zawinił dysk."""
    wpis = _zapisz(pinb)
    katalog = _katalog(pinb, wpis)
    prawdziwe = pdf.polacz_pdf

    def pelny_dysk(pliki, cel, *args, **kwargs):
        if Path(cel).name.startswith("oswiadczenie_PINB"):
            Path(cel).write_bytes(b"%PDF-1.7\n1 0 obj <<")       # tyle zdążyło się zapisać
            raise OSError(errno.ENOSPC, "No space left on device")
        return prawdziwe(pliki, cel, *args, **kwargs)

    with monkeypatch.context() as podmiana:
        podmiana.setattr(pdf, "polacz_pdf", pelny_dysk)
        adres = unquote(_zloz(pinb, wpis).headers["location"])

    assert "zlozono=1" in adres and "„oswiadczenie_PINB.pdf”" in adres and "miejsce" in adres
    assert "w Wordzie" not in adres
    assert not (katalog / "oswiadczenie_PINB.pdf").exists()
    assert not [p.name for p in katalog.iterdir() if "czesciowy" in p.name]

    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    assert len(PdfReader(str(katalog / "oswiadczenie_PINB.pdf")).pages) == 1


@pytest.mark.parametrize("plik", ["spis_tresci.docx", "operat.json", "..%2Foperat.json",
                                  "nie_ma.pdf"])
def test_adres_osobnego_pdf_nie_wydaje_innych_plikow(pinb, plik):
    wpis = _zapisz(pinb)
    _zloz(pinb, wpis)

    odpowiedz = pinb.get(f"/scal/{wpis['katalog']}/osobny/{plik}", follow_redirects=False)

    assert odpowiedz.status_code in (303, 404)


def test_strona_skladania_mowi_o_nieaktualnym_pdf_po_poprawce(pinb):
    wpis = _zapisz(pinb)
    _zloz(pinb, wpis)
    katalog = _katalog(pinb, wpis)
    stary = katalog / "oswiadczenie_PINB.pdf"
    _postarz(stary)                          # PDF starszy niż poprawiony dokument

    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")

    strona = pinb.get(f"/scal/{wpis['katalog']}").text
    assert "sprzed ostatniej poprawki" in strona


def _postarz(plik: Path, sekund: int = 60) -> None:
    czas = plik.stat().st_mtime - sekund
    os.utime(plik, (czas, czas))


def test_drugie_zloz_pdf_po_poprawce_robi_pismo_od_nowa(pinb):
    """Brat poprawia pismo („wydana przez”) i składa jeszcze raz — do urzędu ma pójść
    nowa treść, a strona przestaje ostrzegać o PDF-ie sprzed poprawki."""
    wpis = _zapisz(pinb)
    _zloz(pinb, wpis)
    osobny = _katalog(pinb, wpis) / "oswiadczenie_PINB.pdf"
    sprzed_poprawki = osobny.read_bytes()
    _postarz(osobny)

    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    odpowiedz = _zloz(pinb, wpis)

    assert "blad=" not in odpowiedz.headers["location"]
    assert osobny.read_bytes() != sprzed_poprawki
    assert PdfReader(str(osobny)).metadata.get("/Title") == "oswiadczenie_PINB"
    assert "sprzed ostatniej poprawki" not in pinb.get(f"/scal/{wpis['katalog']}").text


def _pdf_bez_metadanych() -> bytes:
    """Prawdziwy PDF, jakiego program nie robi — np. skan podpisanego pisma."""
    import io
    zapis = PdfWriter()
    zapis.add_blank_page(width=595, height=842)
    bufor = io.BytesIO()
    zapis.write(bufor)
    return bufor.getvalue()


# Producent i twórca, jakich edytor wpisuje w metadane PDF-a zapisanego wprost z pliku Worda
# (Plik → Zapisz jako → PDF). Word po polsku pisze „dla”, po angielsku „for”.
EDYTORY = [("Microsoft® Word dla Microsoft 365", "Microsoft® Word dla Microsoft 365"),
           ("LibreOffice 24.2.7.2 (X86_64)", "Writer")]


_EKSPORTY = itertools.count(1)


def _data_pdf(kiedy: float) -> str:
    """Data w zapisie PDF-a (`D:RRRRMMDDGGmmSS+01'00'`): czas lokalny ze strefą — tak Word
    wpisuje datę utworzenia."""
    chwila = datetime.fromtimestamp(kiedy).astimezone()
    strefa = chwila.strftime("%z") or "+0000"
    return f"D:{chwila:%Y%m%d%H%M%S}{strefa[:3]}'{strefa[3:]}'"


def _pdf_z_metadanymi(metadane: dict[str, str], kiedy: float | None = None) -> bytes:
    """PDF z tymi metadanymi — taki, jaki daje edytor z pliku Worda: odcisku programu w nim
    nie ma. `kiedy` — chwila eksportu, wpisana jako data utworzenia, jak robi to Word. Bez
    niej data utworzenia jest niepowtarzalnym napisem, którego program nie odczyta jako
    daty (`operaty._chwila_utworzenia`), więc ocenia po dacie pliku, jak PDF bez daty
    utworzenia. Tak czy inaczej każdy ma inne bajty i inną tożsamość: dwa eksporty bajt
    w bajt takie same program wziąłby za jeden plik (`operaty._znana_ocena`) — z `kiedy`
    pilnuje tego sam test, podając różne chwile."""
    if kiedy is None:
        daty = {"/CreationDate": f"bez daty {time.time_ns()} {next(_EKSPORTY)}"}
    else:
        daty = {"/CreationDate": _data_pdf(kiedy), "/ModDate": _data_pdf(kiedy)}
    zapis = PdfWriter()
    zapis.add_blank_page(width=595, height=842)
    zapis.add_metadata({**daty, **metadane})
    bufor = io.BytesIO()
    zapis.write(bufor)
    return bufor.getvalue()


def _pdf_z_edytora(producent: str, tworca: str) -> bytes:
    """PDF, jaki daje Word albo LibreOffice z pliku Worda: odcisku programu w nim nie ma,
    a domyślnie ląduje w katalogu pisma pod jego nazwą — czyli jako `oswiadczenie_PINB.pdf`."""
    return _pdf_z_metadanymi({"/Producer": producent, "/Creator": tworca})


@pytest.mark.parametrize("podpisany", [b"%PDF-1.7 podpisany przez geodete", _pdf_bez_metadanych()],
                         ids=["plik_nieczytelny", "skan"])
def test_zloz_pdf_nie_nadpisuje_aktualnego_pdf_pisma(pinb, monkeypatch, podpisany):
    """PDF zrobiony po ostatnim zapisie pisma wyszedłby taki sam, a pod tą nazwą brat
    trzyma czasem kopię podpisaną w czytniku albo zeskanowaną. Kolejne „Złóż PDF” jej nie
    nadpisuje — ani nie każe zamykać czytnika, w którym ją akurat ogląda."""
    wpis = _zapisz(pinb)
    _zloz(pinb, wpis)
    osobny = _katalog(pinb, wpis) / "oswiadczenie_PINB.pdf"
    osobny.write_bytes(podpisany)

    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    assert osobny.read_bytes() == podpisany

    _czytnik_trzyma(monkeypatch)

    assert "blad=" not in _zloz(pinb, wpis).headers["location"]


@pytest.mark.parametrize("kopia", ["skan", "podpisana"])
def test_zloz_pdf_po_poprawce_nie_nadpisuje_podpisanej_kopii_pisma(pinb, kopia):
    """Podpisana kopia albo skan pod nazwą `oswiadczenie_PINB.pdf`, a potem poprawka pisma:
    „Złóż PDF” nadpisywało taki plik nowym PDF-em — bez śladu, bo to nie kosz. Teraz
    nadpisuje tylko PDF, który samo zapisało, a o cudzym mówi, że wystarczy zmienić mu
    nazwę; po zmianie nazwy powstaje nowy PDF pisma."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    osobny = katalog / "oswiadczenie_PINB.pdf"
    if kopia == "skan":
        osobny.write_bytes(_pdf_bez_metadanych())
        _postarz(osobny)                      # zeskanowany przed poprawką pisma
    else:
        _podpisz_w_czytniku(osobny)
    zostawiony = osobny.read_bytes()

    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    assert "sprzed ostatniej poprawki" in pinb.get(f"/scal/{wpis['katalog']}").text
    adres = unquote(_zloz(pinb, wpis).headers["location"])

    assert osobny.read_bytes() == zostawiony
    assert "„oswiadczenie_PINB.pdf” nie powstał od nowa" in adres and "Zmień mu nazwę" in adres
    osobny.rename(katalog / "oswiadczenie_PINB_podpisane.pdf")
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    assert osobny.is_file() and osobny.read_bytes() != zostawiony
    assert (katalog / "oswiadczenie_PINB_podpisane.pdf").read_bytes() == zostawiony


@pytest.mark.parametrize("kopia", ["skan", "podpisana"])
def test_kopia_pisma_nazwana_jak_radzi_program_nie_wchodzi_do_operatu(pinb, kopia):
    """Cudzego PDF-a pod nazwą PDF-a pisma „Złóż PDF” nie nadpisuje, tylko każe zmienić mu
    nazwę. Pod nazwą z tej rady (`oswiadczenie_PINB_podpisane.pdf`) był to zwykły kafelek,
    włączony jak każdy — i pismo do PINB wchodziło do teczki dla ośrodka przy każdym
    składaniu, w dawnej treści. PDF, którego nazwa zaczyna się od nazwy pisma, kafelkiem
    nie jest; wymienia go ramka „Poza operatem”, z linkiem. A ramka nie obiecuje już
    nowego PDF-a „przy Złóż PDF” tam, gdzie „Złóż PDF” cudzego pliku nie ruszy."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz_jak_strona(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    wynik = katalog / operaty.nazwa_wyniku(katalog)
    stron = pdf.liczba_stron(wynik)
    osobny = katalog / "oswiadczenie_PINB.pdf"
    if kopia == "skan":
        osobny.write_bytes(_pdf_bez_metadanych())
    else:
        _podpisz_w_czytniku(osobny)
    zostawiony = osobny.read_bytes()
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    strona = pinb.get(f"/scal/{wpis['katalog']}").text
    assert "program go nie nadpisze" in strona and "nowy powstanie przy" not in strona

    adres = unquote(_zloz_jak_strona(pinb, wpis).headers["location"])
    rada = re.search(r"np\. na „([^”]+)”", adres).group(1)
    assert rada == "oswiadczenie_PINB_podpisane.pdf"
    osobny.rename(katalog / rada)

    assert rada not in _kafelki_strony(pinb, wpis)
    strona = pinb.get(f"/scal/{wpis['katalog']}").text
    assert "Twoja kopia pisma" in strona and f"/osobny/{rada}" in strona
    assert "blad=" not in _zloz_jak_strona(pinb, wpis).headers["location"]
    assert pdf.liczba_stron(wynik) == stron            # pisma nie ma w złożonym operacie
    assert osobny.is_file() and (katalog / rada).read_bytes() == zostawiony
    assert operaty.kopie_pism(katalog) == [rada]       # nowy PDF programu to nie kopia brata
    otwarta = pinb.get(f"/scal/{wpis['katalog']}/osobny/{rada}")
    assert otwarta.status_code == 200 and otwarta.content == zostawiony


def test_pdf_o_nazwie_pisma_nie_jest_kafelkiem_a_dawne_pismo_worda_jest(pinb):
    """Kopią pisma jest PDF, którego nazwa zaczyna się od nazwy pisma, bez względu na
    wielkość liter (Windows ich nie odróżnia) — także pobrany drugi raz, „(1)”. Dawne
    pismo zrobione ręcznie w Wordzie zostaje kafelkiem, jak było: program nie każe go
    nazywać tak ani inaczej. A link z ramki daje wyłącznie te PDF-y."""
    wpis = _zapisz(pinb)
    katalog = _katalog(pinb, wpis)
    kopie = ["Oswiadczenie_PINB (1).pdf", "oswiadczenie_PINB_podpisane.PDF"]
    for nazwa in [*kopie, "mapa.pdf", "skan_pinb.pdf"]:
        (katalog / nazwa).write_bytes(_pdf_bez_metadanych())
    shutil.copy(katalog / "spis_tresci.docx", katalog / "oswiadczenie_PINB.doc")

    kafelki = {p.name for p in operaty.pliki(katalog)}
    assert {"oswiadczenie_PINB.doc", "mapa.pdf", "skan_pinb.pdf"} <= kafelki
    assert not kafelki & set(kopie)
    assert operaty.kopie_pism(katalog) == kopie
    for obcy in ("mapa.pdf", "oswiadczenie_PINB.doc", "spis_tresci.docx", "operat.json"):
        odpowiedz = pinb.get(f"/scal/{wpis['katalog']}/osobny/{obcy}", follow_redirects=False)
        assert odpowiedz.status_code == 303, obcy


def test_skan_pod_nazwa_pdf_pisma_jest_aktualny_po_poprawce_spoza_pisma(pinb):
    """Skan bez metadanych pod nazwą PDF-a, który zrobił program, a potem „Popraw” w polu,
    którego w piśmie nie ma. Plik Worda pisma zapisuje się wtedy od nowa, więc po datach
    skan robił się „sprzed ostatniej poprawki”, a każde „Złóż PDF” kazało zmienić mu nazwę.
    Rozstrzyga odcisk pisma z chwili, gdy program robił swój PDF."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    osobny, pismo = katalog / "oswiadczenie_PINB.pdf", katalog / "oswiadczenie_PINB.docx"
    skan = _pdf_bez_metadanych()
    osobny.write_bytes(skan)
    _postarz(osobny)
    odcisk = operaty._odcisk_pliku(pismo)

    _zapisz(pinb, edytuj=wpis["id"], data_zakonczenia="2026-11-28")
    _po_podgladach_w_tle()

    assert operaty._odcisk_pliku(pismo) == odcisk              # pismo bez zmian...
    assert osobny.stat().st_mtime < pismo.stat().st_mtime      # ...a po datach — nieaktualny
    assert "sprzed ostatniej poprawki" not in pinb.get(f"/scal/{wpis['katalog']}").text
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    assert osobny.read_bytes() == skan


def test_skan_dawnego_pisma_zapisany_po_poprawce_jest_nieaktualny(pinb):
    """Program zrobił PDF pisma, „Popraw” zmieniło pismo, a dopiero potem brat zapisał pod
    nazwą PDF-a skan podpisanego wydruku — dawnej wersji. Po datach skan był nowszy od
    pisma, więc uchodził za aktualny i ramka dawała do niego „Otwórz PDF”."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    osobny = katalog / "oswiadczenie_PINB.pdf"
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    skan = _pdf_bez_metadanych()
    osobny.write_bytes(skan)                     # świeża data — nowszy od poprawionego pisma
    assert osobny.stat().st_mtime >= (katalog / "oswiadczenie_PINB.docx").stat().st_mtime

    assert "sprzed ostatniej poprawki" in pinb.get(f"/scal/{wpis['katalog']}").text
    adres = unquote(_zloz(pinb, wpis).headers["location"])
    assert "nie powstał od nowa" in adres and osobny.read_bytes() == skan


@pytest.mark.parametrize("producent, tworca", EDYTORY, ids=["word", "libreoffice"])
def test_pdf_zapisany_z_worda_po_poprawce_pisma_jest_aktualny(pinb, producent, tworca):
    """Program zrobił PDF pisma, „Popraw” zmieniło pismo, a brat — zamiast „Złóż PDF” —
    zapisał pismo z Worda jako PDF. Word podsuwa katalog pisma i jego nazwę, więc na miejsce
    PDF-a programu wchodzi PDF z treścią **obecnego** pisma. Odcisk z wpisu (dawnego PDF-a
    programu) robił z niego „sprzed ostatniej poprawki pisma”, a każde „Złóż PDF” kazało mu
    zmienić nazwę — na „…_podpisane”, choć nikt go nie podpisywał. PDF zapisany wprost
    z pliku Worda ma treść pisma z chwili zapisu, więc o nim rozstrzyga data: kolejna
    zmiana pisma robi go dawnym, jak każdy inny."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    osobny = katalog / "oswiadczenie_PINB.pdf"
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    assert "nowy powstanie przy" in _ramka(pinb, wpis)
    eksport = _pdf_z_edytora(producent, tworca)
    osobny.write_bytes(eksport)                  # Word: Zapisz jako → PDF, „Zastąp”

    ramka = _ramka(pinb, wpis)
    assert LINK_PDF_PISMA in ramka and "sprzed ostatniej poprawki" not in ramka, ramka
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    assert osobny.read_bytes() == eksport

    _postarz(osobny)                             # zapisany przed następną poprawką pisma
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Starosta Bieruńsko-Lędziński")
    _po_podgladach_w_tle()
    assert "sprzed ostatniej poprawki" in _ramka(pinb, wpis)
    adres = unquote(_zloz(pinb, wpis).headers["location"])
    assert "nie powstał od nowa" in adres and osobny.read_bytes() == eksport


@pytest.mark.parametrize("zloz_wczesniej", [False, True], ids=["bez_zloz", "po_zloz"])
@pytest.mark.parametrize("plik", ["skan", "word"])
def test_pdf_brata_bez_wpisu_nie_starzeje_sie_od_popraw_spoza_pisma(pinb, plik,
                                                                     zloz_wczesniej):
    """Skan albo PDF z Worda zapisany pod nazwą PDF-a pisma, **zanim** program zrobił swój —
    wpisu z odciskiem więc nie ma, także po „Złóż PDF”, które aktualnego pliku nie rusza.
    Potem „Popraw” w polu, którego w piśmie nie ma. Plik Worda pisma zapisywał się wtedy od
    nowa, z nową datą: ramka mówiła „sprzed ostatniej poprawki pisma”, a „Złóż PDF” — że
    pismo się zmieniło, i kazało zmienić nazwę podpisanemu pismu, które mogło już być
    w urzędzie. Pismo bez zmian w treści nie zapisuje się teraz od nowa, a zmiana w piśmie
    dalej robi z takiego pliku dawny."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    osobny, pismo = katalog / "oswiadczenie_PINB.pdf", katalog / "oswiadczenie_PINB.docx"
    tresc = _pdf_bez_metadanych() if plik == "skan" else _pdf_z_edytora(*EDYTORY[0])
    osobny.write_bytes(tresc)
    if zloz_wczesniej:
        assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    assert LINK_PDF_PISMA in _ramka(pinb, wpis)
    odcisk = operaty._odcisk_pliku(pismo)

    _zapisz(pinb, edytuj=wpis["id"], data_zakonczenia="2026-11-28")
    _po_podgladach_w_tle()

    assert operaty._odcisk_pliku(pismo) == odcisk                 # w piśmie nic się nie zmieniło
    ramka = _ramka(pinb, wpis)
    assert LINK_PDF_PISMA in ramka and "sprzed ostatniej poprawki" not in ramka, ramka
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    assert osobny.read_bytes() == tresc

    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    assert "sprzed ostatniej poprawki" in _ramka(pinb, wpis)
    adres = unquote(_zloz(pinb, wpis).headers["location"])
    assert "nie powstał od nowa" in adres and osobny.read_bytes() == tresc


def test_dawna_kopia_z_odciskiem_pod_nazwa_pdf_pisma_jest_nieaktualna(pinb):
    """Odcisk w metadanych PDF-a rozstrzyga **przed** odciskiem z wpisu `osobne_pdf`: wpis
    mówi o pliku, który program zapisał ostatnio, a pod tą nazwą może leżeć już inny.
    Brat podpisał PDF pisma w czytniku, „Popraw” zmieniło pismo, po zmianie nazwy kopii
    „Złóż PDF” zrobiło nowy PDF (wpis z nowym odciskiem), a on odłożył pod tę nazwę z powrotem
    podpisaną kopię dawnej treści. Ramka nie może dać do niej „Otwórz PDF” jak do aktualnego
    pisma, a „Złóż PDF” — uznać jej za aktualną."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    osobny = katalog / "oswiadczenie_PINB.pdf"
    _podpisz_w_czytniku(osobny)
    podpisana_dawna = osobny.read_bytes()
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    assert "nie powstał od nowa" in unquote(_zloz(pinb, wpis).headers["location"])
    osobny.rename(katalog / "oswiadczenie_PINB_podpisane.pdf")
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    osobny.write_bytes(podpisana_dawna)            # brat odkłada dawną kopię na miejsce

    [pismo] = operaty.osobne(katalog)
    assert pismo["pdf_aktualny"] is False
    ramka = _ramka(pinb, wpis)
    assert LINK_PDF_PISMA not in ramka and "program go nie nadpisze" in ramka, ramka
    assert "nie powstał od nowa" in unquote(_zloz(pinb, wpis).headers["location"])
    assert osobny.read_bytes() == podpisana_dawna


@pytest.mark.parametrize("zepsuty", [[], "abc", None, {"oswiadczenie_PINB.pdf": "abc"},
                                     {"oswiadczenie_PINB.pdf": {"skrot": 5, "odcisk": ["x"]}},
                                     {"oswiadczenie_PINB.pdf": {}},
                                     {"oswiadczenie_PINB.pdf": {"znane": "abc"}},
                                     {"oswiadczenie_PINB.pdf": {"znane": [
                                         1, None, {"skrot": 5}, {"rozmiar": True},
                                         {"skrot": "x", "rozmiar": "7", "odcisk": None},
                                         {"skrot": "x", "rozmiar": 10 ** 9, "odcisk": "y",
                                          "tozsamosc": ["z"]}]}}],
                         ids=["lista", "napis", "null", "wpis_napis", "zle_typy", "pusty",
                              "znane_napis", "znane_zle_typy"])
@pytest.mark.parametrize("plik", ["programu", "z_worda"])
def test_zepsuty_wpis_osobnych_pdf_nic_nie_wywraca(pinb, zepsuty, plik):
    """`operat.json` poprawiony ręcznie albo urwany zapis: wpis o osobnych PDF-ach nie jest
    tym, czym być powinien (pułapka 36). Ani strona składania, ani „Złóż PDF”, ani
    „Popraw” — także ze zmianą rodzaju pracy, która sprząta pismo — nie mogą się na nim
    wywrócić; PDF bez rozpoznanego wpisu traktujemy jak cudzy, czyli go nie ruszamy.
    PDF zapisany z Worda — bo tylko dla takiego program czyta i dopisuje zapamiętane
    oceny (`znane`)."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    if plik == "z_worda":
        _eksport_z_worda(katalog, _pdf_z_edytora(*EDYTORY[0]))
    plik_opisu = katalog / "operat.json"
    dane = json.loads(plik_opisu.read_text(encoding="utf-8"))
    dane["osobne_pdf"] = zepsuty
    plik_opisu.write_text(json.dumps(dane), encoding="utf-8")

    assert pinb.get(f"/scal/{wpis['katalog']}").status_code == 200
    assert _zloz(pinb, wpis).status_code == 303
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    assert pinb.get(f"/scal/{wpis['katalog']}").status_code == 200
    assert _zloz(pinb, wpis).status_code == 303
    odpowiedz = pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                          data=_formularz(rodzaj=MAPA), follow_redirects=False)
    assert odpowiedz.status_code == 303
    _po_podgladach_w_tle()
    assert pinb.get(f"/scal/{wpis['katalog']}").status_code == 200
    assert pinb.get(f"/dokument/{wpis['id']}").status_code == 200


def test_zmiana_numeru_operatu_zostawia_pdf_pisma_programu(pinb):
    """Zmiana numeru przy „Popraw” przenosi cały katalog, a z nim `operat.json`. PDF pisma,
    który zrobił program, ma być dalej rozpoznawany jako nasz: po zmianie pisma „Złóż PDF”
    robi go od nowa, a nie prosi o zmianę nazwy pliku, który sam zrobił."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    nowy = f"077/{date.today().year}"
    wpis = _zapisz(pinb, edytuj=wpis["id"], nr_operatu=nowy,
                   pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    assert katalog.name == f"077.{date.today().year}"
    osobny = katalog / "oswiadczenie_PINB.pdf"
    assert operaty._osobny_programu(katalog, osobny) is True
    assert "nowy powstanie przy" in _ramka(pinb, wpis)

    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    assert LINK_PDF_PISMA in _ramka(pinb, wpis)
    # PDF zrobiony od nowa z obecnego pisma: niesie jego odcisk
    assert (pdf.metadana(osobny, operaty.ODCISK_PISMA)
            == operaty._odcisk_pliku(katalog / "oswiadczenie_PINB.docx"))


def test_rada_o_nazwie_kopii_wskazuje_wolna_nazwe(pinb):
    """Rada „zmień mu nazwę, np. na oswiadczenie_PINB_podpisane.pdf” padała także wtedy, gdy
    plik o tej nazwie już leżał w katalogu — pierwsza kopia, odłożona tak, jak radził program.
    Brat dostawał wtedy od Windowsa pytanie, czy zastąpić tamten plik. Rada wskazuje nazwę
    wolną, bez względu na wielkość liter (Windows ich nie odróżnia), i tę samą na stronie
    i w komunikacie „Złóż PDF”."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    osobny = katalog / "oswiadczenie_PINB.pdf"
    (katalog / "Oswiadczenie_PINB_Podpisane.pdf").write_bytes(_pdf_bez_metadanych())
    osobny.write_bytes(_pdf_bez_metadanych())               # druga kopia — pod nazwą PDF-a
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()

    ramka = _ramka(pinb, wpis)
    adres = unquote(_zloz(pinb, wpis).headers["location"])

    rada = re.search(r"np\. na „([^”]+)”", adres).group(1)
    assert rada == "oswiadczenie_PINB_podpisane_2.pdf"
    assert f"<code>{rada}</code>" in ramka, ramka


def test_rada_o_nazwie_kopii_omija_wszystkie_zajete_nazwy(pinb):
    """Trzecia podpisana kopia (brat odkłada każdą wersję tak, jak radzi program): rada
    ma ominąć **każdą** zajętą nazwę, także `_2` pisane wielkimi literami — inaczej Windows
    pyta, czy zastąpić drugą kopię, i jedna z nich przepada."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    for nazwa in ("oswiadczenie_PINB_podpisane.pdf", "OSWIADCZENIE_PINB_PODPISANE_2.pdf"):
        (katalog / nazwa).write_bytes(_pdf_bez_metadanych())
    (katalog / "oswiadczenie_PINB.pdf").write_bytes(_pdf_bez_metadanych())
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()

    ramka = _ramka(pinb, wpis)
    adres = unquote(_zloz(pinb, wpis).headers["location"])

    assert "np. na „oswiadczenie_PINB_podpisane_3.pdf”" in adres, adres
    assert "<code>oswiadczenie_PINB_podpisane_3.pdf</code>" in ramka, ramka


def test_skan_zapisany_w_trakcie_skladania_nie_jest_nadpisany(pinb, monkeypatch):
    """„Złóż PDF” sprawdzało, czy PDF pisma jest nasz, **zanim** zaczekało na podglądy
    w tle (wsad potrafi stać minutami) i zrobiło pismo. Skan zapisany w tym czasie pod tą
    nazwą szedł pod nóż, bez słowa. Sprawdzamy drugi raz tuż przed podmianą."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    osobny = katalog / "oswiadczenie_PINB.pdf"
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    _podglad(katalog).unlink()                     # podgląd pisma robi się dopiero teraz
    czeka = _czeka_na_blokade(monkeypatch)
    skan = _pdf_bez_metadanych()
    wyniki: dict = {}
    zloz = threading.Thread(target=lambda: wyniki.update(
        bledy=operaty.zrob_osobne_pdf(katalog)))
    operaty._BLOKADA_PODGLADU.acquire()            # wsad w tle trzyma blokadę
    try:
        zloz.start()
        assert czeka.wait(10)
        osobny.write_bytes(skan)                   # brat zapisuje podpisany skan
    finally:
        operaty._BLOKADA_PODGLADU.release()
        zloz.join(10)

    assert osobny.read_bytes() == skan, wyniki
    assert any("nie powstał od nowa" in blad for blad in wyniki["bledy"]), wyniki


def test_cudzy_pdf_pisma_nie_czeka_na_podglady(pinb, monkeypatch):
    """O cudzym PDF-ie pisma „Złóż PDF” mówi od razu, zanim zacznie czekać na podglądy
    w tle i na konwersję, po których i tak by go nie nadpisało — przy Wordzie stojącym
    na oknie, którego nie widać, to pełny limit czasu na nic."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    (katalog / "oswiadczenie_PINB.pdf").write_bytes(_pdf_bez_metadanych())
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    _podglad(katalog).unlink()
    czeka = _czeka_na_blokade(monkeypatch)

    bledy = operaty.zrob_osobne_pdf(katalog)

    assert not czeka.is_set()
    assert any("nie powstał od nowa" in blad for blad in bledy), bledy


def test_pdf_pisma_w_trakcie_podmiany_nie_uchodzi_za_cudzy(pinb, monkeypatch):
    """„Złóż PDF” podmienia PDF pisma i zaraz zapisuje jego skrót. Kto zajrzał między
    jednym a drugim (strona składania w drugiej karcie, „Popraw” zmieniające rodzaj
    pracy), widział nowy plik ze starym skrótem — PDF programu jako cudzy. Plik i wpis
    czytamy pod tą samą blokadą, pod którą „Złóż PDF” zmienia jedno i drugie."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    osobny = katalog / "oswiadczenie_PINB.pdf"
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    prawdziwe = operaty.zapamietaj_osobny
    podmienione, dalej = threading.Event(), threading.Event()

    def zapamietaj(*args):
        if threading.current_thread().name == "skladanie":
            podmienione.set()                      # nowy plik już stoi, skrótu jeszcze nie ma
            dalej.wait(5)
        return prawdziwe(*args)

    monkeypatch.setattr(operaty, "zapamietaj_osobny", zapamietaj)
    wyniki: dict = {}
    zloz = threading.Thread(target=lambda: wyniki.update(bledy=operaty.zrob_osobne_pdf(katalog)),
                            name="skladanie")
    zajrzyj = threading.Thread(target=lambda: wyniki.update(
        nasz=operaty._osobny_programu(katalog, osobny)))
    zloz.start()
    try:
        assert podmienione.wait(10)
        zajrzyj.start()
        zajrzyj.join(0.3)
    finally:
        dalej.set()
        zloz.join(10)
        zajrzyj.join(10)

    assert wyniki == {"bledy": [], "nasz": True}


@pytest.mark.parametrize("przerwa", ["po_wpisie", "przed_plikiem"])
def test_pdf_pisma_podmieniony_w_trakcie_zagladania_nie_uchodzi_za_cudzy(pinb, monkeypatch,
                                                                         przerwa):
    """Druga strona tego samego okna: kto przeczytał wpis, a plik dopiero chwilę później,
    trafiał na nowy plik — podmieniony w tym czasie przez „Złóż PDF” — ze starym skrótem.
    Wpis i plik czytamy razem, więc „Złóż PDF” czeka z podmianą, aż zaglądający skończy.
    Przerwa w dwóch miejscach: zaraz po odczycie wpisu (łapie wpis czytany poza blokadą)
    i tuż przed odczytem pliku (łapie plik czytany poza blokadą, gdy wpis jest pod nią)."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    osobny = katalog / "oswiadczenie_PINB.pdf"
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    przeczytal, dalej = threading.Event(), threading.Event()

    def stan():
        if threading.current_thread().name == "zagladanie":
            przeczytal.set()                       # wpis już przeczytany, pliku jeszcze nie
            dalej.wait(5)

    if przerwa == "po_wpisie":
        prawdziwy = operaty._wpis_osobnego

        def wpis_osobnego(*args):
            wynik = prawdziwy(*args)
            stan()
            return wynik

        monkeypatch.setattr(operaty, "_wpis_osobnego", wpis_osobnego)
    else:
        prawdziwe_czytanie = Path.read_bytes

        def read_bytes(sciezka):
            if sciezka == osobny:
                stan()
            return prawdziwe_czytanie(sciezka)

        monkeypatch.setattr(Path, "read_bytes", read_bytes)
    wyniki: dict = {}
    zajrzyj = threading.Thread(target=lambda: wyniki.update(
        nasz=operaty._osobny_programu(katalog, osobny)), name="zagladanie")
    zloz = threading.Thread(target=lambda: wyniki.update(bledy=operaty.zrob_osobne_pdf(katalog)))
    zajrzyj.start()
    try:
        assert przeczytal.wait(10)
        zloz.start()
        zloz.join(1)                   # bez wspólnego odczytu podmiana kończy się tutaj
    finally:
        dalej.set()
        zajrzyj.join(10)
        zloz.join(10)

    assert wyniki == {"nasz": True, "bledy": []}
    assert operaty._osobny_programu(katalog, osobny) is True


def test_dwa_zloz_pdf_naraz_nie_psuja_wpisu_pdf_pisma(pinb, monkeypatch):
    """Dwa „Złóż PDF” naraz (podwójne kliknięcie, druga karta) pisały PDF pisma do jednej
    nazwy roboczej, a skrót liczył się z pliku przeczytanego z dysku — czyli z tego, co
    akurat pisało drugie żądanie. Od tej chwili PDF programu uchodził za cudzy, a drugie
    żądanie dostawało nieprawdziwe „sprawdź, czy jest miejsce na dysku”."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    osobny = katalog / "oswiadczenie_PINB.pdf"
    prawdziwe = pdf.polacz_pdf
    b_w_polowie, b_dalej = threading.Event(), threading.Event()

    def polacz(pliki, cel, *args, **kwargs):
        if not Path(cel).name.endswith(".czesciowy"):
            return prawdziwe(pliki, cel, *args, **kwargs)
        if threading.current_thread().name == "B":
            obok = Path(cel).with_name(Path(cel).name + ".b")
            prawdziwe(pliki, obok, *args, **kwargs)
            dane = obok.read_bytes()
            obok.unlink()
            with open(cel, "wb") as wyjscie:           # jak `polacz_pdf`: open "wb", write
                wyjscie.write(dane[: len(dane) // 2])
                wyjscie.flush()
                b_w_polowie.set()
                b_dalej.wait(5)
                wyjscie.write(dane[len(dane) // 2:])
            return cel
        wynik = prawdziwe(pliki, cel, *args, **kwargs)  # A skończyło pisać...
        assert b_w_polowie.wait(5)                     # ...a B właśnie zaczęło
        return wynik

    monkeypatch.setattr(pdf, "polacz_pdf", polacz)
    wyniki: dict = {}
    a = threading.Thread(target=lambda: wyniki.update(a=operaty.zrob_osobne_pdf(katalog)),
                         name="A")
    b = threading.Thread(target=lambda: wyniki.update(b=operaty.zrob_osobne_pdf(katalog)),
                         name="B")
    a.start()
    b.start()
    a.join(10)
    b_dalej.set()
    b.join(10)

    assert wyniki == {"a": [], "b": []}
    assert operaty._osobny_programu(katalog, osobny) is True
    assert not list(katalog.glob("*.czesciowy"))


@pytest.mark.parametrize("po_poprawce", [True, False], ids=["po_poprawce", "aktualny"])
@pytest.mark.parametrize("podmiana_dozwolona", [False, True])
def test_pdf_pisma_nie_do_odczytu_przy_skladaniu_to_prosba_o_zamkniecie(pinb, monkeypatch,
                                                                         podmiana_dozwolona,
                                                                         po_poprawce):
    """PDF pisma, którego nie da się nawet przeczytać: nie wiadomo, czy to nasz plik.
    „Złóż PDF” go nie zastępuje — mógłby być podpisaną kopią — i mówi, co zamknąć, a nie,
    żeby zmienić nazwę pliku, który program może sam zrobił. Także wtedy, gdy system
    podmiany nie zabrania (plik bez prawa odczytu, OneDrive „tylko online” bez sieci):
    dotąd taki plik znikał bez słowa. Ramka mówi to samo, zamiast obiecywać nowy PDF
    „przy Złóż PDF”, którego „Złóż PDF” nie zrobi, albo dawać link do pliku, którego nie
    da się otworzyć — także PDF-u **aktualnego** (u brata metadanych też nie przeczyta,
    a aktualność mówi odcisk z wpisu). Adres z zakładki daje wtedy polską stronę, a nie
    odpowiedź bez jednego bajtu, czyli zerwaną kartę."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    osobny = katalog / "oswiadczenie_PINB.pdf"
    zrobiony = osobny.read_bytes()
    if po_poprawce:
        _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
        _po_podgladach_w_tle()

    with monkeypatch.context() as podmiana:
        _nie_da_sie_czytac(podmiana, osobny)
        if not podmiana_dozwolona:
            _czytnik_trzyma(podmiana)
        [pismo] = operaty.osobne(katalog)
        adres = unquote(_zloz(pinb, wpis).headers["location"])
        ramka = _ramka(pinb, wpis)
        link = pinb.get(f"/scal/{wpis['katalog']}/osobny/oswiadczenie_PINB.pdf",
                        follow_redirects=False)

    assert pismo["pdf_nieczytelny"] and pismo["pdf_aktualny"] is not po_poprawce
    # aktualnego „Złóż PDF” nie rusza, więc i nie ma o czym mówić
    assert ("Zamknij go" in adres) == po_poprawce and "Zmień mu nazwę" not in adres
    assert osobny.read_bytes() == zrobiony
    assert "nie da się go teraz przeczytać" in ramka, ramka
    assert "nowy powstanie przy" not in ramka and LINK_PDF_PISMA not in ramka
    assert link.status_code == 409 and "nie da się" in link.text, link.status_code


def test_pdf_pisma_z_zegarem_do_przodu_po_poprawce_jest_nieaktualny(pinb):
    """Katalog przyjechał z laptopa, któremu zegar spieszy (strefa ustawiona ręcznie):
    PDF pisma ma datę „z przyszłości”. Poprawka tutaj daje dokument starszy od tego
    PDF-a, więc porównanie dat uznawało dawny PDF za aktualny — strona milczała, „Złóż
    PDF” go nie robił od nowa, a do urzędu poszłaby treść sprzed poprawki."""
    wpis = _zapisz(pinb)
    _zloz(pinb, wpis)
    osobny = _katalog(pinb, wpis) / "oswiadczenie_PINB.pdf"
    przyszlosc = time.time() + 3600
    os.utime(osobny, (przyszlosc, przyszlosc))

    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")

    assert "sprzed ostatniej poprawki" in pinb.get(f"/scal/{wpis['katalog']}").text
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    assert osobny.stat().st_mtime < przyszlosc
    assert "sprzed ostatniej poprawki" not in pinb.get(f"/scal/{wpis['katalog']}").text


def test_pdf_pisma_nie_starzeje_sie_od_samej_daty_dokumentu(pinb):
    """Kopia katalogu programem, który nie przenosi dat, daje plikowi Worda datę kopiowania
    — nowszą niż PDF. Treść jest ta sama, więc PDF pisma dalej jest aktualny: strona nie
    straszy „sprzed ostatniej poprawki”, a „Złóż PDF” nie nadpisuje pliku, który brat mógł
    już podpisać."""
    wpis = _zapisz(pinb)
    _zloz(pinb, wpis)
    katalog = _katalog(pinb, wpis)
    pismo, osobny = katalog / "oswiadczenie_PINB.docx", katalog / "oswiadczenie_PINB.pdf"
    zrobiony = osobny.read_bytes()
    pozniej = time.time() + 120
    os.utime(pismo, (pozniej, pozniej))

    assert "sprzed ostatniej poprawki" not in pinb.get(f"/scal/{wpis['katalog']}").text
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    assert osobny.read_bytes() == zrobiony


# --- PDF pisma spoza programu: ocena zapamiętana, zanim pismo się zmieni -----------------

# Metadane PDF-a zrobionego z pisma poza programem, różnymi drogami: Plik → Zapisz jako →
# PDF w Wordzie i w LibreOffisie, drukarka „Microsoft Print to PDF” (nazwę Worda niesie
# tylko tytuł zadania wydruku) i „Utwórz PDF” z karty Acrobat we wstążce Worda (dodatek
# PDFMaker). Wydruk ma kształt sprawdzony na Windowsie z Wordem 2021 (11.12.2026): tytuł
# bez „.docx”, bo Eksplorator domyślnie ukrywa rozszerzenia. PDFMakera i podpisu
# w czytniku nie było tam na czym sprawdzić (przed_wydaniem.md).
EKSPORTY = {
    "word": {"/Producer": EDYTORY[0][0], "/Creator": EDYTORY[0][1]},
    "libreoffice": {"/Producer": EDYTORY[1][0], "/Creator": EDYTORY[1][1]},
    "print_to_pdf": {"/Producer": "Microsoft: Print To PDF",
                     "/Title": "Microsoft Word - oswiadczenie_PINB"},
    "pdfmaker": {"/Producer": "Adobe PDF Library 23.1.175",
                 "/Creator": "Acrobat PDFMaker 23 for Word"},
}


def _eksport_z_worda(katalog: Path, eksport: bytes) -> bytes:
    """Oś czasu jak u brata: pismo zapisane dwie minuty temu, minutę temu zrobiony z niego
    PDF poza programem (Word: Plik → Zapisz jako → PDF, „Zastąp”) — czyli PDF ma treść
    obecnego pisma."""
    pismo, osobny = katalog / "oswiadczenie_PINB.docx", katalog / "oswiadczenie_PINB.pdf"
    osobny.write_bytes(eksport)
    teraz = time.time()
    os.utime(pismo, (teraz - 120, teraz - 120))
    os.utime(osobny, (teraz - 60, teraz - 60))
    return eksport


def _podpisz_przepisujac(plik: Path) -> None:
    """Podpis w czytniku, który zapisuje cały plik od nowa (nie przyrostowo): metadane
    zostają, data pliku = chwila podpisu, ale dawne bajty nie są już początkiem pliku."""
    zapis = PdfWriter(clone_from=PdfReader(io.BytesIO(plik.read_bytes())))
    zapis.add_metadata({"/Podpisano": "geodeta"})
    bufor = io.BytesIO()
    zapis.write(bufor)
    plik.write_bytes(bufor.getvalue())


@pytest.mark.parametrize("zmiana", ["podpis_w_czytniku", "podpis_z_przepisaniem",
                                    "kopia_bez_dat", "zegar_laptopa"])
@pytest.mark.parametrize("droga", list(EKSPORTY))
def test_dawny_pdf_z_edytora_zostaje_dawny(pinb, droga, zmiana):
    """PDF zrobiony z pisma poza programem, potem „Popraw” zmienia pismo: ramka słusznie
    mówi „sprzed ostatniej poprawki”. Odcisku programu taki PDF nie ma, więc rozstrzygała
    data pliku — a ta zmienia się nie tylko z treścią: podpis w czytniku (data = chwila
    podpisu, także gdy czytnik przepisuje cały plik), kopia katalogu programem, który nie
    przenosi dat, PDF zrobiony na laptopie, któremu spieszy zegar. Dawny PDF wychodził wtedy
    na aktualny: „Otwórz PDF”, „Złóż PDF” milczy, a do urzędu idzie pismo sprzed poprawki.
    Ocenę zapamiętujemy przy poprawce, póki pismo ma jeszcze dawną treść, i idzie ona za
    bajtami pliku, nie za jego datą. Wydruk do PDF-a i PDFMaker dotąd oceniał odcisk
    z wpisu; odkąd rozpoznajemy je jako PDF z Worda (`_z_edytora`), przed tym samym chroni
    je tylko zapamiętana ocena."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    pismo, osobny = katalog / "oswiadczenie_PINB.docx", katalog / "oswiadczenie_PINB.pdf"
    eksport = _eksport_z_worda(katalog, _pdf_z_metadanymi(EKSPORTY[droga]))
    if zmiana == "zegar_laptopa":
        czas = time.time() + 3600                     # zrobiony na laptopie, zegar +1 h
        os.utime(osobny, (czas, czas))
    assert LINK_PDF_PISMA in _ramka(pinb, wpis)               # aktualny — i słusznie
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()

    if zmiana == "podpis_w_czytniku":
        _podpisz_w_czytniku(osobny)
    elif zmiana == "podpis_z_przepisaniem":
        _podpisz_przepisujac(osobny)
        assert not osobny.read_bytes().startswith(eksport)
    elif zmiana == "kopia_bez_dat":
        teraz = time.time()                           # każdy plik z datą kopiowania,
        os.utime(pismo, (teraz, teraz))               # .docx przed .pdf (kolejność liter)
        os.utime(osobny, (teraz + 0.5, teraz + 0.5))
    zostawiony = osobny.read_bytes()

    [stan] = operaty.osobne(katalog)
    assert stan["pdf_aktualny"] is False
    ramka = _ramka(pinb, wpis)
    assert LINK_PDF_PISMA not in ramka and "sprzed ostatniej poprawki" in ramka, ramka
    assert "nie powstał od nowa" in unquote(_zloz(pinb, wpis).headers["location"])
    assert osobny.read_bytes() == zostawiony


@pytest.mark.parametrize("droga", list(EKSPORTY))
def test_dawny_pdf_z_edytora_bez_pdf_programu_podpisany_zostaje_dawny(pinb, droga):
    """Jak wyżej, ale PDF-a programu tu nigdy nie było (brat od razu zapisał pismo z Worda),
    więc nie ma wpisu z odciskiem — także wydruk do PDF-a oceniała tylko data."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    osobny = katalog / "oswiadczenie_PINB.pdf"
    _eksport_z_worda(katalog, _pdf_z_metadanymi(EKSPORTY[droga]))
    assert LINK_PDF_PISMA in _ramka(pinb, wpis)
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()

    _podpisz_w_czytniku(osobny)

    ramka = _ramka(pinb, wpis)
    assert LINK_PDF_PISMA not in ramka and "sprzed ostatniej poprawki" in ramka, ramka
    assert "nie powstał od nowa" in unquote(_zloz(pinb, wpis).headers["location"])


@pytest.mark.parametrize("wczesniej", ["nic", "dawny_eksport"])
@pytest.mark.parametrize("droga", list(EKSPORTY))
def test_swiezy_pdf_z_edytora_po_poprawce_jest_aktualny(pinb, droga, wczesniej):
    """Strażnik w drugą stronę: PDF zrobiony z pisma poza programem **po** poprawce ma
    treść obecnego pisma — jest aktualny, także podpisany w czytniku. Wydruk do PDF-a
    i PDFMaker oceniał dotąd odcisk z wpisu, czyli PDF programu sprzed poprawki: ramka
    mówiła „sprzed ostatniej poprawki”, a „Złóż PDF” kazało zmienić nazwę świeżemu plikowi.
    Gdy pod tą nazwą leżał wcześniej dawny eksport (jego ocenę program zapamiętał przy
    poprawce), nowy jej nie „dziedziczy”."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    osobny = katalog / "oswiadczenie_PINB.pdf"
    if wczesniej == "dawny_eksport":
        _eksport_z_worda(katalog, _pdf_z_metadanymi(EKSPORTY[droga]))
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    osobny.write_bytes(_pdf_z_metadanymi(EKSPORTY[droga]))    # z poprawionego pisma
    assert LINK_PDF_PISMA in _ramka(pinb, wpis)

    _podpisz_w_czytniku(osobny)
    podpisany = osobny.read_bytes()

    ramka = _ramka(pinb, wpis)
    assert LINK_PDF_PISMA in ramka and "sprzed ostatniej poprawki" not in ramka, ramka
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    assert osobny.read_bytes() == podpisany


def test_pdf_od_microsoftu_ale_nie_z_worda_nie_jest_eksportem_pisma(pinb):
    """Po dacie oceniamy tylko PDF z Worda albo z LibreOffice'a — `_z_edytora` wymaga
    **obu** słów, „microsoft” i „word”, a wydruk do PDF-a — tytułu zadania z Worda. Każdy
    inny PDF od Microsoftu (drukarka „Microsoft Print to PDF” wywołana z przeglądarki,
    Excel, aplikacja do skanowania) byłby oceniany po dacie jak eksport pisma z Worda:
    wydruk dawnego pisma zapisany pod jego nazwą po poprawce uchodziłby za aktualny."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    osobny = _katalog(pinb, wpis) / "oswiadczenie_PINB.pdf"
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    osobny.write_bytes(_pdf_z_metadanymi({"/Producer": "Microsoft: Print To PDF",
                                          "/Creator": "Microsoft Edge",
                                          "/Title": "Oświadczenie — Kowalski"}))

    assert operaty.osobne(_katalog(pinb, wpis))[0]["pdf_aktualny"] is False
    assert "sprzed ostatniej poprawki" in _ramka(pinb, wpis)


@pytest.mark.parametrize("kiedy", ["skan_przed_poprawka", "skan_po_poprawce",
                                   "rodzaj_pracy_tam_i_z_powrotem"])
def test_dawny_skan_odlozony_z_powrotem_pod_nazwe_pdf_pisma_jest_nieaktualny(pinb, kiedy):
    """Skan podpisanego wydruku pod nazwą PDF-a pisma, „Popraw” zmienia pismo, „Złóż PDF”
    radzi zmienić skanowi nazwę, brat to robi i „Złóż PDF” robi nowy PDF pisma — wpis
    `osobne_pdf` ma już odcisk nowej treści. Brat odkłada podpisany skan z powrotem pod
    nazwę PDF-a pisma (to jego „prawdziwe”, podpisane pismo). Skan ma dawną treść, a odcisk
    z wpisu — który mówi o nowym PDF-ie programu, nie o tym pliku — robił z niego aktualny:
    „Otwórz PDF”, a „Złóż PDF” milczy. Tak samo, gdy skan wydruku sprzed poprawki zapisał
    dopiero po niej, i gdy pismo zniknęło i wróciło z nową treścią (rodzaj pracy tam
    i z powrotem)."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    osobny = katalog / "oswiadczenie_PINB.pdf"
    skan = _pdf_bez_metadanych()
    if kiedy != "skan_po_poprawce":
        osobny.write_bytes(skan)                    # skan podpisanego wydruku tej treści
    if kiedy == "rodzaj_pracy_tam_i_z_powrotem":
        odpowiedz = pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                              data=_formularz(rodzaj=MAPA), follow_redirects=False)
        assert odpowiedz.status_code == 303
        _po_podgladach_w_tle()
        assert not (katalog / "oswiadczenie_PINB.docx").exists() and osobny.is_file()
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    if kiedy == "skan_po_poprawce":
        osobny.write_bytes(skan)                    # skan wydruku sprzed poprawki
    assert "nie powstał od nowa" in unquote(_zloz(pinb, wpis).headers["location"])
    podpisane = katalog / "oswiadczenie_PINB_podpisane.pdf"
    osobny.rename(podpisane)                        # jak radzi program
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    podpisane.replace(osobny)                       # podpisany skan wraca na miejsce

    [stan] = operaty.osobne(katalog)
    assert stan["pdf_aktualny"] is False
    ramka = _ramka(pinb, wpis)
    assert LINK_PDF_PISMA not in ramka and "program go nie nadpisze" in ramka, ramka
    assert "nie powstał od nowa" in unquote(_zloz(pinb, wpis).headers["location"])
    assert osobny.read_bytes() == skan


@pytest.mark.parametrize("droga", ["rodzaj_pracy_tam_i_z_powrotem", "poprawka_cofnieta"])
def test_aktualny_pdf_z_worda_nie_starzeje_sie_gdy_tresc_pisma_wraca(pinb, droga):
    """PDF zapisany z Worda ma treść obecnego pisma. Potem pismo wraca do **tej samej**
    treści: rodzaj pracy zmieniony i przywrócony (pismo znika i powstaje od nowa) albo
    poprawka pisma cofnięta drugą. Treść pisma jest ta sama co w PDF-ie, ale plik Worda ma
    nową datę — ramka mówiła więc „sprzed ostatniej poprawki pisma”, a „Złóż PDF” kazało
    zmienić nazwę aktualnemu (może już podpisanemu) PDF-owi."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    osobny, pismo = katalog / "oswiadczenie_PINB.pdf", katalog / "oswiadczenie_PINB.docx"
    eksport = _eksport_z_worda(katalog, _pdf_z_edytora(*EDYTORY[0]))
    assert LINK_PDF_PISMA in _ramka(pinb, wpis)
    odcisk = operaty._odcisk_pliku(pismo)

    if droga == "rodzaj_pracy_tam_i_z_powrotem":
        odpowiedz = pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                              data=_formularz(rodzaj=MAPA), follow_redirects=False)
        assert odpowiedz.status_code == 303
        _po_podgladach_w_tle()
        assert not pismo.exists() and osobny.is_file()     # PDF z Worda został
    else:
        _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
        _po_podgladach_w_tle()
    _zapisz(pinb, edytuj=wpis["id"])                         # z powrotem jak było
    _po_podgladach_w_tle()

    assert operaty._odcisk_pliku(pismo) == odcisk            # pismo ma treść tego PDF-a
    ramka = _ramka(pinb, wpis)
    assert LINK_PDF_PISMA in ramka and "sprzed ostatniej poprawki" not in ramka, ramka
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    assert osobny.read_bytes() == eksport


def test_ogladanie_strony_niczego_nie_zapamietuje(pinb):
    """Ocenę PDF-a pisma program zapamiętuje przy „Zapisz” i „Złóż PDF” — nigdy przy samym
    oglądaniu strony. Strony czyta nie tylko brat (otwarta karta, odświeżanie, kontrola
    startu — pułapka 30), a odczyt, który zapisuje `operat.json`, ścigałby się z zapisem
    z drugiej karty."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    _eksport_z_worda(katalog, _pdf_z_edytora(*EDYTORY[0]))
    opis = (katalog / "operat.json").read_bytes()

    for adres in (f"/scal/{wpis['katalog']}", f"/dokument/{wpis['id']}",
                  f"/scal/{wpis['katalog']}/osobny/oswiadczenie_PINB.pdf"):
        assert pinb.get(adres).status_code == 200

    assert (katalog / "operat.json").read_bytes() == opis


def _bez_wlasciwosci(zrodlo: Path, cel: Path) -> None:
    """Kopia formatki bez `docProps/core.xml` — tak wygląda plik Worda z narzędzia, które
    właściwości dokumentu nie zapisuje."""
    cel.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zrodlo) as zin, zipfile.ZipFile(cel, "w", zipfile.ZIP_DEFLATED) as zout:
        for element in zin.infolist():
            dane = zin.read(element.filename)
            if element.filename == "docProps/core.xml":
                continue
            if element.filename == "_rels/.rels":
                dane = re.sub(rb"<Relationship [^>]*core-properties[^>]*/>", b"", dane)
            if element.filename == "[Content_Types].xml":
                dane = re.sub(rb"<Override [^>]*docProps/core\.xml[^>]*/>", b"", dane)
            zout.writestr(element, dane)


def test_formatka_pisma_bez_wlasciwosci_nie_starzeje_podpisanej_kopii(pinb):
    """Własna formatka pisma bez `docProps/core.xml`: docxtpl sięga po właściwości
    dokumentu, a python-docx zakłada wtedy nowe — z godziną zapisu w `dcterms:modified`.
    Odcisk pisma zmieniał się więc przy każdym zapisie, także bez zmiany w treści:
    „Popraw” spoza pisma zapisywało pismo od nowa (`ta_sama_tresc` nigdy nie trafiało),
    a kopia podpisana w czytniku robiła się „sprzed ostatniej poprawki pisma” i „Złóż PDF”
    kazało zmienić jej nazwę."""
    from app import warianty
    _bez_wlasciwosci(pinb.srodowisko.szablony / "oswiadczenie_PINB_wzor.docx",
                     warianty.KATALOG / "oswiadczenie_PINB_wzor" / "moje.docx")
    wybor = {"wariant__oswiadczenie_PINB_wzor": "oswiadczenie_PINB_wzor/moje"}
    wpis = _zapisz(pinb, dodatkowe=wybor)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    osobny, pismo = katalog / "oswiadczenie_PINB.pdf", katalog / "oswiadczenie_PINB.docx"
    assert "docProps/core.xml" in zipfile.ZipFile(pismo).namelist()   # założył python-docx
    _podpisz_w_czytniku(osobny)
    podpisany = osobny.read_bytes()
    odcisk = operaty._odcisk_pliku(pismo)
    time.sleep(1.1)                                    # „Popraw” w innej sekundzie

    _zapisz(pinb, edytuj=wpis["id"], data_zakonczenia="2026-11-28", dodatkowe=wybor)
    _po_podgladach_w_tle()

    assert operaty._odcisk_pliku(pismo) == odcisk, "w piśmie nic się nie zmieniło"
    ramka = _ramka(pinb, wpis)
    assert LINK_PDF_PISMA in ramka and "sprzed ostatniej poprawki" not in ramka, ramka
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    assert osobny.read_bytes() == podpisany


def _popraw_w_wordzie(pismo: Path) -> None:
    """Brat poprawia pismo wprost w Wordzie (dopisek) i zapisuje — bez „Popraw”."""
    dokument = Document(str(pismo))
    dokument.add_paragraph("Dopisek brata.")
    dokument.save(str(pismo))


def test_pismo_poprawione_w_wordzie_po_zloz_pdf_starzeje_dawny_eksport(pinb):
    """Pismo poprawione wprost w Wordzie, bez „Popraw” — program dowiaduje się o tym
    dopiero z pliku. PDF zapisany z Worda wcześniej ma dawną treść: po samej dacie widać to
    tylko do chwili, gdy brat podpisze go w czytniku (data = chwila podpisu). Dlatego ocenę
    PDF-a leżącego pod nazwą pisma zapamiętuje też każde „Złóż PDF”."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    pismo, osobny = katalog / "oswiadczenie_PINB.docx", katalog / "oswiadczenie_PINB.pdf"
    _eksport_z_worda(katalog, _pdf_z_edytora(*EDYTORY[0]))
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]   # aktualny — nie rusza go
    _popraw_w_wordzie(pismo)
    assert "sprzed ostatniej poprawki" in _ramka(pinb, wpis)       # tu data jeszcze wystarcza

    _podpisz_w_czytniku(osobny)

    ramka = _ramka(pinb, wpis)
    assert LINK_PDF_PISMA not in ramka and "sprzed ostatniej poprawki" in ramka, ramka
    assert "nie powstał od nowa" in unquote(_zloz(pinb, wpis).headers["location"])


def _skan(strony: int) -> bytes:
    """Skan bez daty utworzenia w metadanych (część skanerów jej nie wpisuje) — każda
    liczba stron to inny plik."""
    zapis = PdfWriter()
    for _ in range(strony):
        zapis.add_blank_page(width=595, height=842)
    bufor = io.BytesIO()
    zapis.write(bufor)
    return bufor.getvalue()


def test_nowy_skan_bez_daty_utworzenia_nie_bierze_oceny_dawnego(pinb):
    """Skan bez daty utworzenia poznajemy tylko po bajtach. Gdyby tożsamość z metadanych
    składała się z samych pustych pól, każdy taki skan byłby „tym samym plikiem” co dawny:
    skan podpisanego wydruku **nowego** PDF-a pisma brałby ocenę skanu sprzed poprawki,
    a „Złóż PDF” kazałoby zmienić mu nazwę."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    osobny = katalog / "oswiadczenie_PINB.pdf"
    osobny.write_bytes(_skan(1))                       # skan podpisanego wydruku
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    assert "nie powstał od nowa" in unquote(_zloz(pinb, wpis).headers["location"])
    osobny.rename(katalog / "oswiadczenie_PINB_podpisane.pdf")
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]   # nowy PDF pisma
    osobny.write_bytes(_skan(2))                       # skan podpisanego wydruku nowego

    assert operaty.osobne(katalog)[0]["pdf_aktualny"] is True
    assert LINK_PDF_PISMA in _ramka(pinb, wpis)
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]


def test_znana_ocena_po_bajtach_potem_po_tozsamosci():
    """`_znana_ocena`: ten sam plik albo jego dalszy ciąg (podpis dopisany na końcu) —
    wygrywa najdłuższy znany początek, czyli najbliższy przodek; dopiero bez niego
    tożsamość z metadanych, a bez daty utworzenia nic."""
    przodek, potomek = b"%PDF-przodek", b"%PDF-przodek+podpis"
    znane = [
        {"rozmiar": len(przodek), "skrot": operaty._skrot(przodek), "odcisk": "",
         "tozsamosc": ""},
        {"rozmiar": len(potomek), "skrot": operaty._skrot(potomek), "odcisk": "X",
         "tozsamosc": "D:20261210|Word|pismo"},
    ]
    metadane = {"/CreationDate": "D:20261210", "/Creator": "Word", "/Title": "pismo"}

    assert operaty._znana_ocena(znane, potomek, {}) == "X"
    assert operaty._znana_ocena(znane, potomek + b"+drugi podpis", {}) == "X"
    assert operaty._znana_ocena(znane, przodek + b"+inny", {}) == ""
    assert operaty._znana_ocena(znane, b"%PDF-przepisany", metadane) == "X"
    assert operaty._znana_ocena(znane, b"%PDF-przepisany",
                                {**metadane, "/CreationDate": " "}) is None
    assert operaty._znana_ocena(znane, b"%PDF-obcy", {}) is None


@pytest.mark.parametrize("napis, oczekiwana", [
    ("D:20260801143005+02'00'", datetime(2026, 8, 1, 12, 30, 5, tzinfo=timezone.utc)),
    ("D:20260801123005Z", datetime(2026, 8, 1, 12, 30, 5, tzinfo=timezone.utc)),
    ("D:20260801123005Z00'00'", datetime(2026, 8, 1, 12, 30, 5, tzinfo=timezone.utc)),
    ("D:20260801073005-05'00", datetime(2026, 8, 1, 12, 30, 5, tzinfo=timezone.utc)),
    ("20260801143005+0200", datetime(2026, 8, 1, 12, 30, 5, tzinfo=timezone.utc)),
    ("D:20260801", datetime(2026, 8, 1)),
], ids=["word", "utc", "utc_ze_strefa", "na_zachod", "bez_D", "bez_godziny_i_strefy"])
def test_data_utworzenia_z_metadanych(napis, oczekiwana):
    """Data utworzenia PDF-a — chwila eksportu z Worda — w każdym zapisie, jaki dopuszcza
    norma PDF-a: ze strefą (Word), w czasie uniwersalnym, bez godziny. Data bez strefy to
    czas tego komputera."""
    assert operaty._chwila_utworzenia({"/CreationDate": napis}) == oczekiwana.timestamp()


@pytest.mark.parametrize("napis", [
    "", "Microsoft Word", "D:20261301000000Z", "D:20260230000000Z", "D:20260801250000Z",
    "D:20260801120000+25'00'", "D:19800101000000Z", "D:20991231235959Z",
], ids=["pusta", "napis", "miesiac_13", "30_lutego", "godzina_25", "strefa_25h",
        "zegar_z_fabryki", "przyszlosc"])
def test_data_utworzenia_nie_do_uzycia(napis):
    """Daty, której nie ma, nie da się odczytać albo która nie może być chwilą eksportu
    (zegar nieustawiony od wyjęcia z pudełka, rok 2099), program nie używa — taki PDF
    ocenia po dacie pliku, jak dotąd."""
    assert operaty._chwila_utworzenia({"/CreationDate": napis}) is None


@pytest.mark.parametrize("przesuniecie, aktualny", [(0, True), (-1, False)],
                         ids=["ta_sama_sekunda", "sekunde_wczesniej"])
def test_eksport_oceniany_po_dacie_utworzenia_co_do_sekundy(tmp_path, przesuniecie,
                                                             aktualny):
    """Data utworzenia w PDF-ie ma dokładność sekundy, a data pliku Worda — ułamka sekundy:
    eksport z tej samej sekundy, w której pismo zapisano, ma treść obecnego pisma (inaczej
    świeży PDF wychodziłby „sprzed ostatniej poprawki”), a z sekundy wcześniejszej — nie.
    Plik PDF-a zapisuje się chwilę po piśmie, jak przy eksporcie z Worda — jego data też
    musi wypadać po zmianie pisma (`test_dawny_eksport_po_kopii_przez_pendrive_…`)."""
    pismo, osobny = tmp_path / "oswiadczenie_PINB.docx", tmp_path / "oswiadczenie_PINB.pdf"
    pismo.write_bytes(b"pismo")
    osobny.write_bytes(b"pdf")
    zapis_pisma = math.floor(time.time()) - 600 + 0.7
    os.utime(pismo, (zapis_pisma, zapis_pisma))
    os.utime(osobny, (zapis_pisma + 0.2, zapis_pisma + 0.2))
    metadane = {**EKSPORTY["word"],
                "/CreationDate": _data_pdf(math.floor(zapis_pisma) + przesuniecie)}

    ocena = operaty._ocena_bez_pamieci(pismo, osobny, metadane, {})

    assert (ocena == operaty._odcisk_pliku(pismo)) is aktualny


@pytest.mark.parametrize("data_utworzenia", ["D:20100101000000Z", "D:19800101000000Z"],
                         ids=["skan_z_zegarem_skanera", "eksport_z_zegarem_z_fabryki"])
def test_niepewna_data_utworzenia_nie_ocenia_pdf_pisma(tmp_path, data_utworzenia):
    """Datę utworzenia skanu wpisuje skaner, a jego zegar bywa nieustawiony od wyjęcia
    z pudełka — skan, o którym program nic nie wie, oceniamy dalej po dacie pliku; tak
    samo eksport z datą, która nie może być chwilą eksportu. Inaczej skan zrobiony po
    zapisaniu pisma byłby na zawsze „sprzed ostatniej poprawki”."""
    pismo, osobny = tmp_path / "oswiadczenie_PINB.docx", tmp_path / "oswiadczenie_PINB.pdf"
    pismo.write_bytes(b"pismo")
    osobny.write_bytes(b"pdf")
    teraz = time.time()
    os.utime(pismo, (teraz - 120, teraz - 120))
    os.utime(osobny, (teraz - 60, teraz - 60))             # zrobiony po zapisaniu pisma
    producent = ({"/Producer": "skaner"} if data_utworzenia.startswith("D:2010")
                 else EKSPORTY["word"])
    metadane = {**producent, "/CreationDate": data_utworzenia}

    ocena = operaty._ocena_bez_pamieci(pismo, osobny, metadane, {})

    assert ocena == operaty._odcisk_pliku(pismo)


def test_zapamietane_oceny_maja_limit_i_nie_powtarzaja_sie(srodowisko):
    """`operat.json` nie puchnie: ocen PDF-ów pisma zostaje `ILE_ZNANYCH`, ostatnich,
    a plik już znany nie dostaje drugiej — inaczej dzisiejsza ocena (po zmianie pisma)
    przykryłaby tę z chwili, gdy pismo miało jeszcze jego treść."""
    katalog, _ = operaty.zaloz("001/2026", "GK.1", "spis_tresci_wzor", {})
    pismo, osobny = katalog / "oswiadczenie_PINB.docx", katalog / "oswiadczenie_PINB.pdf"
    pismo.write_bytes(b"docx")
    pliki = []
    for _ in range(operaty.ILE_ZNANYCH + 2):
        pliki.append(_pdf_z_metadanymi({"/Producer": "skaner"}))
        osobny.write_bytes(pliki[-1])
        operaty.przypnij_pdf_pisma(pismo)
        operaty.przypnij_pdf_pisma(pismo)

    znane = operaty.opis(katalog)[operaty.OSOBNE_PDF]["oswiadczenie_PINB.pdf"]["znane"]
    assert [znany["skrot"] for znany in znane] == [operaty._skrot(p) for p in pliki[2:]]


def _poloz_eksport(katalog, droga: str, teraz: float) -> bytes:
    """Oś czasu jak u brata (`_eksport_z_worda`): pismo zapisane dwie minuty temu, minutę
    temu zrobiony z niego PDF poza programem, pod nazwą PDF-a pisma („Zastąp”) — z datą
    utworzenia, jaką wpisuje Word: chwilą eksportu."""
    pismo, osobny = katalog / "oswiadczenie_PINB.docx", katalog / "oswiadczenie_PINB.pdf"
    eksport = _pdf_z_metadanymi(EKSPORTY[droga], teraz - 60)
    osobny.write_bytes(eksport)
    os.utime(pismo, (teraz - 120, teraz - 120))
    os.utime(osobny, (teraz - 60, teraz - 60))
    return eksport


@pytest.mark.parametrize("zmiana", ["podpis_w_czytniku", "podpis_z_przepisaniem",
                                    "kopia_bez_dat"])
@pytest.mark.parametrize("droga", list(EKSPORTY))
def test_dawny_eksport_po_poprawce_pisma_w_wordzie_bez_zloz_pdf_zostaje_dawny(pinb, droga,
                                                                               zmiana):
    """Brat robi PDF pisma prosto z Worda (Plik → Zapisz jako → PDF; czytnik otwiera go sam
    po zapisie), widzi literówkę, poprawia ją w pliku Worda i zapisuje — a PDF-a zapomina
    zrobić drugi raz. Strona składania słusznie mówi wtedy „sprzed ostatniej poprawki”.
    Ale nim zajrzy do programu, podpisuje w czytniku ten dawny PDF (wciąż otwarty) albo
    kopiuje katalog programem, który nie przenosi dat — i od tej chwili program uznaje
    dawny PDF za aktualny: ramka daje „Otwórz PDF”, „Złóż PDF” milczy, a do urzędu idzie
    pismo z literówką. Pomoc obiecuje, że PDF zapisany z Worda przed poprawką „nie stanie
    się aktualny od tego, że go podpiszesz w czytniku”. Ocenę program zapamiętuje tylko
    przy „Popraw” i „Złóż PDF”, a tu żadnego z nich między eksportem a poprawką w Wordzie
    nie było — więc rozstrzyga data pliku, a tę zmienia podpis i kopiowanie. Data
    utworzenia w metadanych PDF-a (chwila eksportu) się nie zmienia."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    pismo, osobny = katalog / "oswiadczenie_PINB.docx", katalog / "oswiadczenie_PINB.pdf"
    teraz = time.time()
    _poloz_eksport(katalog, droga, teraz)                      # PDF z obecnego pisma
    assert LINK_PDF_PISMA in _ramka(pinb, wpis)               # aktualny — i słusznie

    _popraw_w_wordzie(pismo)                                   # literówka poprawiona w Wordzie
    os.utime(pismo, (teraz - 30, teraz - 30))                  # pół minuty po eksporcie
    assert "sprzed ostatniej poprawki" in _ramka(pinb, wpis)   # tu data jeszcze wystarcza

    if zmiana == "podpis_w_czytniku":
        _podpisz_w_czytniku(osobny)                            # dawny PDF, podpisany teraz
    elif zmiana == "podpis_z_przepisaniem":
        _podpisz_przepisujac(osobny)
    else:
        os.utime(pismo, (teraz, teraz))                        # kopia katalogu bez dat:
        os.utime(osobny, (teraz + 0.5, teraz + 0.5))           # .docx przed .pdf
    zostawiony = osobny.read_bytes()

    [stan] = operaty.osobne(katalog)
    assert stan["pdf_aktualny"] is False, "PDF ma treść sprzed poprawki w Wordzie"
    ramka = _ramka(pinb, wpis)
    assert LINK_PDF_PISMA not in ramka and "sprzed ostatniej poprawki" in ramka, ramka
    assert "nie powstał od nowa" in unquote(_zloz(pinb, wpis).headers["location"])
    assert osobny.read_bytes() == zostawiony


@pytest.mark.parametrize("przeszkoda", ["pdf_nieczytelny", "pismo_skasowane"])
def test_ocena_dawnego_eksportu_nieprzypieta_przy_poprawce_po_podpisie_zostaje_dawna(
        pinb, monkeypatch, przeszkoda):
    """PDF zapisany z Worda leży pod nazwą PDF-a pisma, a brat klika „Popraw” i zmienia coś,
    co wchodzi do pisma. Program ma wtedy zapamiętać ocenę tego PDF-a, zanim pismo się
    zmieni (`przypnij_pdf_pisma`) — ale gdy PDF-a nie da się w tej chwili przeczytać
    (czytnik, który nie daje czytać innym; plik OneDrive „tylko online” bez sieci) albo
    gdy brat skasował wcześniej plik Worda pisma w Eksploratorze, żeby program zrobił go od
    nowa, nie zapamiętuje po cichu niczego, a pismo i tak zapisuje. Strona mówi „sprzed
    ostatniej poprawki” tylko do chwili, gdy brat podpisze ten PDF w czytniku: od tej pory
    dawny PDF jest „aktualny”, „Złóż PDF” milczy, a do urzędu idzie pismo sprzed
    poprawki."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    pismo, osobny = katalog / "oswiadczenie_PINB.docx", katalog / "oswiadczenie_PINB.pdf"
    _poloz_eksport(katalog, "word", time.time())
    assert LINK_PDF_PISMA in _ramka(pinb, wpis)

    with monkeypatch.context() as podmiana:
        if przeszkoda == "pdf_nieczytelny":
            _nie_da_sie_czytac(podmiana, osobny)               # czytnik nie daje go czytać
        else:
            pismo.unlink()                                     # skasowane w Eksploratorze
        _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
        _po_podgladach_w_tle()
    assert pismo.is_file()                                     # pismo już z nową treścią
    assert "sprzed ostatniej poprawki" in _ramka(pinb, wpis)
    _podpisz_w_czytniku(osobny)                                # dawny PDF, podpisany teraz
    zostawiony = osobny.read_bytes()

    [stan] = operaty.osobne(katalog)
    assert stan["pdf_aktualny"] is False, "PDF ma treść sprzed poprawki"
    ramka = _ramka(pinb, wpis)
    assert LINK_PDF_PISMA not in ramka and "sprzed ostatniej poprawki" in ramka, ramka
    assert "nie powstał od nowa" in unquote(_zloz(pinb, wpis).headers["location"])
    assert osobny.read_bytes() == zostawiony


@pytest.mark.parametrize("pdf_pisma", ["jest", "usuniety"])
def test_dawny_skan_z_kopii_polozony_pod_nazwe_pdf_pisma_po_zloz_pdf_jest_nieaktualny(
        pinb, pdf_pisma):
    """Brat drukuje PDF pisma, podpisuje go na papierze i skan zapisuje tak, jak radzi
    Pomoc: `oswiadczenie_PINB_podpisane.pdf`. Potem „Popraw” zmienia pismo („wydana
    przez”), a „Złóż PDF” robi nowy PDF pisma. Brat kładzie podpisany skan na miejsce PDF-a
    pisma (to jego „prawdziwe”, podpisane pismo) — a skan ma treść sprzed poprawki. Program
    ocenia go odciskiem z wpisu, czyli nowego PDF-a programu, który skan właśnie zastąpił:
    ramka daje „Otwórz PDF”, „Złóż PDF” milczy, do urzędu idzie dawne pismo. Ten sam skan
    odłożony z powrotem, gdy przy poprawce leżał pod nazwą PDF-a pisma, program poznaje
    (`test_dawny_skan_odlozony_z_powrotem_…`) — leżący obok pod nazwą kopii, jak radzi
    Pomoc, już nie. Także wtedy, gdy PDF-a programu brat już nie ma (`usuniety`): skan
    leży wtedy sam, a „Złóż PDF” po poprawce robi nowy PDF pisma pod wolną nazwą."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    osobny = katalog / "oswiadczenie_PINB.pdf"
    podpisane = katalog / "oswiadczenie_PINB_podpisane.pdf"
    skan = _pdf_bez_metadanych()
    podpisane.write_bytes(skan)                   # skan podpisanego wydruku — jak radzi Pomoc
    if pdf_pisma == "usuniety":
        osobny.unlink()                           # PDF programu skasowany w Eksploratorze

    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]   # nowy PDF pisma
    podpisane.replace(osobny)                     # podpisany skan na miejsce PDF-a pisma

    [stan] = operaty.osobne(katalog)
    assert stan["pdf_aktualny"] is False, "skan ma treść sprzed poprawki"
    ramka = _ramka(pinb, wpis)
    assert LINK_PDF_PISMA not in ramka and "sprzed ostatniej poprawki" in ramka, ramka
    assert "nie powstał od nowa" in unquote(_zloz(pinb, wpis).headers["location"])
    assert osobny.read_bytes() == skan


def test_pdf_zapisywany_w_chwili_zloz_pdf_nie_dostaje_oceny_urwanego_pliku(pinb):
    """Po „Popraw” brat robi PDF poprawionego pisma prosto z Worda („Zastąp”), a „Złóż PDF”
    — kliknięte chwilę wcześniej, bo składanie czeka na Worda przy kafelkach — dochodzi do
    pisma, gdy plik jest zapisany do połowy. Urwany PDF nie ma jeszcze metadanych (są na
    końcu pliku), więc wygląda jak skan, a program zapamiętuje dla niego odcisk dawnego
    PDF-a programu, czyli pisma sprzed poprawki. Gdy zapis się kończy, gotowy plik zaczyna
    się od zapamiętanych bajtów i dziedziczy tę ocenę — po bajtach, przed wszystkim innym.
    Świeży, aktualny PDF jest odtąd na zawsze „sprzed ostatniej poprawki”, a każde „Złóż
    PDF” każe zmienić mu nazwę."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]   # PDF programu z pisma
    katalog = _katalog(pinb, wpis)
    pismo, osobny = katalog / "oswiadczenie_PINB.docx", katalog / "oswiadczenie_PINB.pdf"
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    teraz = time.time()
    os.utime(pismo, (teraz - 60, teraz - 60))         # poprawione pismo zapisane minutę temu
    eksport = _pdf_z_metadanymi(EKSPORTY["word"], teraz - 1)    # z poprawionego pisma
    osobny.write_bytes(eksport[: len(eksport) // 2])  # Word w połowie zapisu…
    _zloz(pinb, wpis)                                 # …gdy „Złóż PDF” dochodzi do pisma
    osobny.write_bytes(eksport)                       # Word skończył

    [stan] = operaty.osobne(katalog)
    assert stan["pdf_aktualny"] is True, "to PDF z obecnego pisma"
    ramka = _ramka(pinb, wpis)
    assert LINK_PDF_PISMA in ramka and "sprzed ostatniej poprawki" not in ramka, ramka
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    assert osobny.read_bytes() == eksport


# FAT32 (typowy pendrive do 32 GB) i ZIP z „Wyślij do → Folder skompresowany” trzymają
# datę pliku w czasie **lokalnym**, bez strefy. Windows przelicza ją na UTC bieżącym
# przesunięciem — więc plik zapisany zimą (CET, +1) i odczytany latem (CEST, +2) ma datę
# o godzinę **wcześniejszą** niż naprawdę (stąd `robocopy /DST`). Przesuwa się data
# każdego pliku w katalogu, a data utworzenia w metadanych PDF-a (ze strefą) — nie.
ZIMA_NA_LATO = -3600


def _przez_pendrive_po_zmianie_czasu(*pliki) -> None:
    """Katalog skopiowany przez pendrive FAT32 (albo ZIP) zimą, odczytany latem."""
    for plik in pliki:
        data = plik.stat().st_mtime + ZIMA_NA_LATO
        os.utime(plik, (data, data))


@pytest.mark.parametrize("droga", list(EKSPORTY))
def test_dawny_eksport_po_kopii_przez_pendrive_po_zmianie_czasu_zostaje_dawny(pinb, droga):
    """Scenariusz jak w `test_dawny_eksport_po_poprawce_pisma_w_wordzie_bez_zloz_pdf_
    zostaje_dawny`: PDF pisma z Worda, literówka poprawiona wprost w Wordzie pół minuty
    później, PDF-a brat nie robi drugi raz — ramka słusznie mówi „sprzed ostatniej
    poprawki”. Potem katalog jedzie pendrive'em FAT32 (albo w ZIP-ie) przez zmianę czasu
    na letni: daty **obu** plików przesuwają się o godzinę wstecz, a data utworzenia
    z metadanych (ze strefą) — nie. Porównana z przesuniętą datą pliku Worda wypadała
    „po” poprawce, więc dawny PDF wychodził na aktualny: „Otwórz PDF”, a „Złóż PDF”
    milczy — choć Pomoc obiecuje, że dawny PDF z Worda nie stanie się aktualny, gdy
    „skopiujesz katalog na inny komputer”. Kolejność dat obu plików zostaje prawdziwa,
    dlatego data pliku PDF-a jest drugim warunkiem."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    pismo, osobny = katalog / "oswiadczenie_PINB.docx", katalog / "oswiadczenie_PINB.pdf"
    teraz = time.time()
    _poloz_eksport(katalog, droga, teraz)                      # PDF z obecnego pisma
    assert LINK_PDF_PISMA in _ramka(pinb, wpis)

    _popraw_w_wordzie(pismo)                                   # literówka poprawiona w Wordzie
    os.utime(pismo, (teraz - 30, teraz - 30))                  # pół minuty po eksporcie
    assert "sprzed ostatniej poprawki" in _ramka(pinb, wpis)   # słusznie

    _przez_pendrive_po_zmianie_czasu(pismo, osobny)
    assert osobny.stat().st_mtime < pismo.stat().st_mtime      # kolejność plików ta sama
    zostawiony = osobny.read_bytes()

    [stan] = operaty.osobne(katalog)
    assert stan["pdf_aktualny"] is False, "PDF ma treść sprzed poprawki w Wordzie"
    ramka = _ramka(pinb, wpis)
    assert LINK_PDF_PISMA not in ramka and "sprzed ostatniej poprawki" in ramka, ramka
    assert "nie powstał od nowa" in unquote(_zloz(pinb, wpis).headers["location"])
    assert osobny.read_bytes() == zostawiony


@pytest.mark.parametrize("droga", list(EKSPORTY))
def test_swiezy_eksport_po_kopii_przez_pendrive_po_zmianie_czasu_zostaje_aktualny(pinb,
                                                                                  droga):
    """W drugą stronę: PDF zrobiony z Worda **po** zapisaniu pisma, ta sama droga przez
    pendrive i zmianę czasu — zostaje aktualny."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    pismo, osobny = katalog / "oswiadczenie_PINB.docx", katalog / "oswiadczenie_PINB.pdf"
    _poloz_eksport(katalog, droga, time.time())                # pismo -120 s, PDF -60 s
    _przez_pendrive_po_zmianie_czasu(pismo, osobny)

    assert operaty.osobne(katalog)[0]["pdf_aktualny"] is True
    assert LINK_PDF_PISMA in _ramka(pinb, wpis)


def test_pdf_z_worda_zrobiony_przed_zapisaniem_pisma_jest_sprzed_poprawki(pinb):
    """Brat poprawia pismo w Wordzie i od razu robi PDF (Plik → Zapisz jako → PDF), bez
    Ctrl+S, a pismo zapisuje dopiero przy zamykaniu Worda. PDF ma treść poprawionego pisma,
    ale plik Worda ma datę **po** nim — po datach nie da się tego odróżnić od dawnego PDF-a
    i dalszych zmian w piśmie, więc program mówi „sprzed ostatniej poprawki” i radzi
    zmienić nazwę. Świadomie: ten błąd kończy się nowym PDF-em pisma, odwrotny — dawnym
    pismem w urzędzie. Pomoc mówi, żeby przed zrobieniem PDF-a zapisać pismo."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    pismo = katalog / "oswiadczenie_PINB.docx"
    teraz = time.time()
    _poloz_eksport(katalog, "word", teraz)          # PDF z treścią z ekranu Worda, -60 s
    _popraw_w_wordzie(pismo)                        # ta sama poprawka, zapisana dopiero
    os.utime(pismo, (teraz - 40, teraz - 40))       # przy zamykaniu Worda, 20 s po PDF-ie

    assert operaty.osobne(katalog)[0]["pdf_aktualny"] is False
    ramka = _ramka(pinb, wpis)
    assert "sprzed ostatniej poprawki" in ramka and "Zmień mu nazwę" in ramka, ramka

def _podpisz_czytnikiem_zmieniajacym_producenta(plik: Path, przepisujac: bool) -> None:
    """Podpis w czytniku, który przy zapisie wpisuje siebie jako producenta; data
    utworzenia i tytuł zostają. `przepisujac` — cały plik od nowa (jak Edge)."""
    if przepisujac:
        zapis = PdfWriter(clone_from=PdfReader(io.BytesIO(plik.read_bytes())))
    else:
        zapis = PdfWriter(io.BytesIO(plik.read_bytes()), incremental=True)
    zapis.add_metadata({"/Producer": "Adobe Acrobat Reader (64-bit) 25.1.20432",
                        "/Podpisano": "geodeta"})
    bufor = io.BytesIO()
    zapis.write(bufor)
    plik.write_bytes(bufor.getvalue())


@pytest.mark.parametrize("czytnik", ["przyrostowo", "przepisujac"])
@pytest.mark.parametrize("droga", ["word", "pdfmaker", "print_to_pdf"])
def test_dawny_pdf_z_worda_podpisany_czytnikiem_zmieniajacym_producenta_zostaje_dawny(
        pinb, droga, czytnik):
    """Brat robi PDF pisma z Worda („Złóż PDF” jeszcze nie klikał, więc programu nie ma
    z czym porównać), poprawia pismo wprost w Wordzie i podpisuje dawny PDF w czytniku,
    który przy zapisie wpisuje jako producenta siebie (czy Acrobat i Edge tak robią — lista
    przed wydaniem). Wydruk na „Microsoft Print to PDF” nie ma twórcy, więc gdyby program
    poznawał go po producencie, przestawałby być PDF-em z Worda i rozstrzygałaby data
    pliku, czyli chwila podpisu — do urzędu szłoby pismo sprzed poprawki. Poznaje go po
    tytule zadania wydruku, który czytnik zostawia; PDF z „Zapisz jako PDF” i z PDFMakera
    ma Worda w twórcy. (LibreOffice'a, który mówi o sobie tylko w producencie, brat nie
    ma.)"""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    pismo, osobny = katalog / "oswiadczenie_PINB.docx", katalog / "oswiadczenie_PINB.pdf"
    teraz = time.time()
    _poloz_eksport(katalog, droga, teraz)                      # PDF z obecnego pisma
    assert LINK_PDF_PISMA in _ramka(pinb, wpis)

    _popraw_w_wordzie(pismo)                                   # literówka poprawiona w Wordzie
    os.utime(pismo, (teraz - 30, teraz - 30))
    assert "sprzed ostatniej poprawki" in _ramka(pinb, wpis)
    _podpisz_czytnikiem_zmieniajacym_producenta(osobny, czytnik == "przepisujac")
    zostawiony = osobny.read_bytes()

    [stan] = operaty.osobne(katalog)
    assert stan["pdf_aktualny"] is False, "PDF ma treść sprzed poprawki w Wordzie"
    ramka = _ramka(pinb, wpis)
    assert LINK_PDF_PISMA not in ramka and "sprzed ostatniej poprawki" in ramka, ramka
    assert "nie powstał od nowa" in unquote(_zloz(pinb, wpis).headers["location"])
    assert osobny.read_bytes() == zostawiony


def _pdf_z_data(wartosc, producent: str = "Microsoft® Word dla Microsoft 365") -> bytes:
    """PDF z Worda, którego `/CreationDate` ma dziwną wartość (dowolny obiekt PDF-a) —
    zapisany przez nieznany program, uszkodzony albo z zegarem, którego nikt nie
    ustawił."""
    zapis = PdfWriter()
    zapis.add_blank_page(width=595, height=842)
    zapis.add_metadata({"/Producer": producent, "/Creator": producent})
    zapis._info.get_object()[NameObject("/CreationDate")] = wartosc
    bufor = io.BytesIO()
    zapis.write(bufor)
    return bufor.getvalue()


DZIWNE_DATY = {
    "bajty": ByteStringObject(b"\xff\xfe\x00\xd8\x00\x00"),
    "utf16": TextStringObject("D:20261210120000+01'00'ą"),
    "liczba": NumberObject(20261210),
    "tablica": ArrayObject([NumberObject(1)]),
    "slownik": DictionaryObject({NameObject("/A"): NumberObject(1)}),
    "null": NullObject(),
    "nul": TextStringObject("D:2026\x00\x00\x001210"),
    "dluga": TextStringObject("D:2026" + "9" * 20000),
    "rok_zero": TextStringObject("D:00000101000000Z"),
    "strefa_99": TextStringObject("D:20261210120000+99'99'"),
}


def _opis_caly(katalog: Path) -> dict:
    return json.loads((katalog / operaty.PLIK_OPISU).read_text(encoding="utf-8"))


def _bez_awarii(pinb, wpis, katalog: Path) -> None:
    """„Złóż PDF” i strona składania przechodzą, `operat.json` jest cały."""
    odpowiedz = _zloz(pinb, wpis)
    assert odpowiedz.status_code == 303, odpowiedz.text[-1500:]
    adres = unquote(odpowiedz.headers["location"])
    assert "Traceback" not in adres and "Error" not in adres, adres
    strona = pinb.get(f"/scal/{wpis['katalog']}")
    assert strona.status_code == 200, strona.text[-1500:]
    dane = _opis_caly(katalog)
    assert dane.get("nr_roboty") == "GK.6640.77.2026"


@pytest.mark.parametrize("gdzie", ["pod_nazwa", "kopia"])
@pytest.mark.parametrize("data", list(DZIWNE_DATY))
def test_dziwna_data_utworzenia_nic_nie_wywraca(pinb, data, gdzie):
    """Data utworzenia, której nie da się odczytać — bajty, liczba, tablica, 20 tysięcy
    cyfr, strefa +99 — pod nazwą PDF-a pisma albo w kopii pisma: „Popraw”, „Złóż PDF”
    i strona składania przechodzą, `operat.json` zostaje cały, a ocena pliku się
    zapamiętuje."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    nazwa = "oswiadczenie_PINB.pdf" if gdzie == "pod_nazwa" else "oswiadczenie_PINB_x.pdf"
    (katalog / nazwa).write_bytes(_pdf_z_data(DZIWNE_DATY[data]))

    popraw = pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                       data=_formularz(pinb_wydana_przez="Prezydent Miasta Tychy"),
                       follow_redirects=False)
    assert popraw.status_code == 303, popraw.text[-1500:]
    _po_podgladach_w_tle()
    _bez_awarii(pinb, wpis, katalog)
    znane = _opis_caly(katalog)[operaty.OSOBNE_PDF]["oswiadczenie_PINB.pdf"]["znane"]
    assert any(z["rozmiar"] == (katalog / nazwa).stat().st_size for z in znane)


@pytest.mark.parametrize("dziwny", ["katalog", "pusty", "nie_pdf", "urwany", "nieczytelny",
                                    "wielkie_litery"])
def test_dziwna_kopia_pisma_nic_nie_wywraca(pinb, monkeypatch, dziwny):
    """Coś, co nazywa się jak kopia pisma, a nią nie jest — katalog, pusty plik, zdjęcie,
    urwany PDF, plik, którego nie da się przeczytać, nazwa wielkimi literami: „Popraw”,
    „Złóż PDF”, strona składania i zmiana rodzaju pracy (sprzątanie zapamiętuje kopie)
    przechodzą."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    kopia = katalog / ("OSWIADCZENIE_PINB_Kopia.PDF" if dziwny == "wielkie_litery"
                       else "oswiadczenie_PINB_kopia.pdf")
    if dziwny == "katalog":
        kopia.mkdir()
        (kopia / "w_srodku.pdf").write_bytes(_pdf_bez_metadanych())
    elif dziwny == "pusty":
        kopia.write_bytes(b"")
    elif dziwny == "nie_pdf":
        kopia.write_bytes(b"\xff\xd8\xff\xe0JFIF" + os.urandom(2000))
    elif dziwny == "urwany":
        kopia.write_bytes(_pdf_bez_metadanych()[:300])
    else:
        kopia.write_bytes(_pdf_bez_metadanych())
    if dziwny == "nieczytelny":
        _nie_da_sie_czytac(monkeypatch, kopia)

    popraw = pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                       data=_formularz(pinb_wydana_przez="Prezydent Miasta Tychy"),
                       follow_redirects=False)
    assert popraw.status_code == 303, popraw.text[-1500:]
    _po_podgladach_w_tle()
    _bez_awarii(pinb, wpis, katalog)
    # zmiana rodzaju pracy: pismo znika, sprzątanie przypina kopie
    zmiana = pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                       data=_formularz(rodzaj=MAPA), follow_redirects=False)
    assert zmiana.status_code == 303, zmiana.text[-1500:]
    _po_podgladach_w_tle()
    assert pinb.get(f"/scal/{wpis['katalog']}").status_code == 200


def _tresc_worda(plik: Path) -> str:
    """Skrót treści dokumentu — niezależny od odcisku, który liczy program."""
    return hashlib.sha256(zipfile.ZipFile(plik).read("word/document.xml")).hexdigest()


def _tresc_pdf(plik: Path) -> str:
    """Z jakiej treści pliku Worda atrapa zrobiła PDF (patrz `_atrapa_z_trescia`)."""
    return str(PdfReader(str(plik)).pages[0].get("/ZrodloStrony"))


def _atrapa_z_trescia(monkeypatch) -> None:
    """Konwersja, której wynik pamięta treść pliku Worda — w słowniku strony, bo strony
    przechodzą przez sklejanie, a metadane pliku nie. Bez tego PDF pisma z dawną treścią
    i z nową wygląda tak samo."""
    from pypdf.generic import NameObject, TextStringObject

    def atrapa(zrodlo, cel=None, w_tle=False):
        cel = Path(cel) if cel else Path(zrodlo).with_suffix(".pdf")
        cel.parent.mkdir(parents=True, exist_ok=True)
        zapis = PdfWriter()
        strona = zapis.add_blank_page(width=595, height=842)
        strona[NameObject("/ZrodloStrony")] = TextStringObject(_tresc_worda(Path(zrodlo)))
        with open(cel, "wb") as wyjscie:
            zapis.write(wyjscie)
        return cel

    monkeypatch.setattr(pdf, "docx_na_pdf", atrapa)
    monkeypatch.setattr(pdf, "docx_na_pdf_wsad", _wsad_z(atrapa))


def _wsad_z(atrapa, pomin=()):
    """Wsad jak `pdf.docx_na_pdf_wsad` Wordem, na pojedynczej atrapie: każdy gotowy
    dokument zgłasza zaraz po jego konwersji (`po_kazdym`). Pliki z `pomin` nie wychodzą."""
    def wsad(pary, po_kazdym=None):
        gotowe = []
        for numer, (zrodlo, cel) in enumerate(pary):
            if Path(zrodlo).name in pomin:
                continue
            gotowe.append(atrapa(zrodlo, cel))
            if po_kazdym is not None:
                po_kazdym(numer)
        return gotowe
    return wsad


def _podglad(katalog: Path) -> Path:
    return operaty._podglad_pisma(katalog / "oswiadczenie_PINB.docx")


def test_podglad_sprzed_poprawki_z_nowsza_data_nie_idzie_do_urzedu(pinb, monkeypatch):
    """Daty plików kłamią: katalog z laptopa, któremu zegar się spóźnia, kopia podglądów
    z innego komputera. Podgląd pisma sprzed poprawki, nowszy według daty od poprawionego
    pisma, uchodził za aktualny — PDF pisma dostawał z niego dawną treść, a w metadane
    odcisk nowej. Strona przestawała ostrzegać, a do urzędu szło pismo sprzed poprawki."""
    _atrapa_z_trescia(monkeypatch)
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    pismo, osobny = katalog / "oswiadczenie_PINB.docx", katalog / "oswiadczenie_PINB.pdf"
    podglad = _podglad(katalog)
    sprzed_poprawki = podglad.read_bytes()

    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    podglad.write_bytes(sprzed_poprawki)
    pozniej = pismo.stat().st_mtime + 600
    os.utime(podglad, (pozniej, pozniej))

    assert "blad=" not in _zloz(pinb, wpis).headers["location"]

    assert _tresc_pdf(osobny) == _tresc_worda(pismo)
    assert "sprzed ostatniej poprawki" not in pinb.get(f"/scal/{wpis['katalog']}").text


def test_nieudany_podglad_pisma_w_tle_nie_uchodzi_za_aktualny(pinb, monkeypatch):
    """Po „Popraw” podgląd pisma robi się w tle od nowa i dostaje odcisk poprawionego
    pisma. Gdy ta konwersja padnie, a stary podgląd zostanie na dysku, odcisk nowego
    pisma trafiłby na podgląd ze starą treścią — i „Złóż PDF” wziąłby go za aktualny."""
    _atrapa_z_trescia(monkeypatch)
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    pismo, osobny = katalog / "oswiadczenie_PINB.docx", katalog / "oswiadczenie_PINB.pdf"
    atrapa = pdf.docx_na_pdf
    # wsad w tle robi wszystko poza pismem (Word stanął akurat na nim)
    monkeypatch.setattr(pdf, "docx_na_pdf_wsad",
                        _wsad_z(atrapa, pomin=("oswiadczenie_PINB.docx",)))

    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()

    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    assert _tresc_pdf(osobny) == _tresc_worda(pismo)


def test_podglad_pisma_zmienionego_w_trakcie_konwersji_nie_dostaje_odcisku(pinb, monkeypatch):
    """Zapis pisma nie czeka na podgląd robiony w tle (pułapka 40), więc „Popraw” może
    wejść w trakcie konwersji. Odcisk policzony przed nią opisuje wtedy inną treść niż ta,
    którą Word mógł wczytać: taki podgląd zostaje bez odcisku, czyli do zrobienia od nowa.
    Z odciskiem dawnej treści uchodziłby za jej podgląd, gdy pismo do niej wróci — i do
    urzędu poszedłby PDF z treścią poprawki, którą brat wycofał."""
    _atrapa_z_trescia(monkeypatch)
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    pismo, osobny = katalog / "oswiadczenie_PINB.docx", katalog / "oswiadczenie_PINB.pdf"
    dawne = pismo.read_bytes()
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    poprawione = pismo.read_bytes()
    pismo.write_bytes(dawne)
    _podglad(katalog).unlink()
    wsad = pdf.docx_na_pdf_wsad

    def poprawka_w_trakcie(pary, po_kazdym=None):
        pismo.write_bytes(poprawione)          # „Popraw” zapisuje pismo w trakcie wsadu
        return wsad(pary, po_kazdym)

    monkeypatch.setattr(pdf, "docx_na_pdf_wsad", poprawka_w_trakcie)
    operaty.przygotuj_podglady(katalog)
    assert pdf.metadana(_podglad(katalog), operaty.ODCISK_PISMA) is None
    monkeypatch.setattr(pdf, "docx_na_pdf_wsad", wsad)
    pismo.write_bytes(dawne)                   # brat wycofuje poprawkę

    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    assert _tresc_pdf(osobny) == _tresc_worda(pismo)


def test_pismo_zmienione_po_eksporcie_a_przed_odciskiem_nie_idzie_do_urzedu(pinb, monkeypatch):
    """Word zamknął już pismo, a odcisk jeszcze nie wszedł do podglądu — „Popraw” z drugiej
    karty może zapisać poprawkę akurat wtedy. Odcisk podglądu liczymy więc **przed**
    konwersją: policzony w chwili stempla opisywałby poprawkę, a podgląd ma treść sprzed
    niej — i „Złóż PDF” wysłałby do urzędu pismo sprzed poprawki jako aktualne."""
    _atrapa_z_trescia(monkeypatch)
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    pismo, osobny = katalog / "oswiadczenie_PINB.docx", katalog / "oswiadczenie_PINB.pdf"
    dawne = pismo.read_bytes()
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    poprawione = pismo.read_bytes()
    pismo.write_bytes(dawne)
    _podglad(katalog).unlink()
    wsad = pdf.docx_na_pdf_wsad

    def poprawka_po_eksporcie(pary, po_kazdym=None):
        def zgloszenie(numer):
            pismo.write_bytes(poprawione)      # „Popraw” trafia między eksport a odcisk
            if po_kazdym is not None:
                po_kazdym(numer)
        return wsad(pary, zgloszenie)

    monkeypatch.setattr(pdf, "docx_na_pdf_wsad", poprawka_po_eksporcie)
    operaty.przygotuj_podglady(katalog)
    monkeypatch.setattr(pdf, "docx_na_pdf_wsad", wsad)

    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    assert _tresc_pdf(osobny) == _tresc_worda(pismo)


def test_pismo_zmienione_w_trakcie_skladania_nie_dostaje_pdf_z_odciskiem_dawnej_tresci(
        pinb, monkeypatch):
    """„Złóż PDF” bez gotowego podglądu pisma: odcisk liczy się przed konwersją, a Word
    czyta plik dopiero po starcie. „Zapisz” z drugiej karty w tym czasie (zapis nie czeka
    na konwersję — pułapka 40) dawał PDF pisma z nową treścią i odciskiem dawnej, a po
    wycofaniu poprawki taki PDF uchodził za aktualny: do urzędu szła treść, którą brat
    wycofał, bez słowa ostrzeżenia."""
    _atrapa_z_trescia(monkeypatch)
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    pismo, osobny = katalog / "oswiadczenie_PINB.docx", katalog / "oswiadczenie_PINB.pdf"
    dawne = pismo.read_bytes()
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    poprawione = pismo.read_bytes()
    pismo.write_bytes(dawne)
    _podglad(katalog).unlink()                 # „Złóż PDF” musi zrobić podgląd sam
    atrapa = pdf.docx_na_pdf

    def zapis_w_trakcie(zrodlo, cel=None, w_tle=False):
        if Path(zrodlo).name == "oswiadczenie_PINB.docx":
            pismo.write_bytes(poprawione)      # druga karta zapisuje, zanim Word wczyta plik
        return atrapa(zrodlo, cel, w_tle)

    monkeypatch.setattr(pdf, "docx_na_pdf", zapis_w_trakcie)
    pierwsze = unquote(_zloz(pinb, wpis).headers["location"])
    monkeypatch.setattr(pdf, "docx_na_pdf", atrapa)
    pismo.write_bytes(dawne)                   # brat wycofuje poprawkę

    assert "w trakcie" in pierwsze and "złóż" in pierwsze.lower()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    assert _tresc_pdf(osobny) == _tresc_worda(pismo)


def test_zloz_pdf_nie_czeka_na_podglady_stojace_na_pliku_brata(pinb, monkeypatch):
    """Podglądy w tle trzymają blokadę przez cały wsad, a pismo dostawało odcisk dopiero
    po całym wsadzie. Gdy Word stał na pliku brata (do limitu strażnika — trzy minuty),
    „Złóż PDF” bez tego kafelka czekało na niego razem z gotowym już podglądem pisma,
    a przeglądarka wyglądała na zawieszoną. Pismo idzie na początek wsadu i odcisk dostaje
    zaraz po swojej konwersji — „Złóż PDF” bierze je bez czekania na resztę wsadu."""
    _atrapa_z_trescia(monkeypatch)
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    shutil.copy(katalog / "spis_tresci.docx", katalog / "zz_mapa.docx")
    atrapa = pdf.docx_na_pdf
    stanal, pusc = threading.Event(), threading.Event()

    def wsad(pary, po_kazdym=None):
        gotowe = []
        for numer, (zrodlo, cel) in enumerate(pary):
            if Path(zrodlo).name == "zz_mapa.docx":
                stanal.set()
                pusc.wait(30)                 # Word stoi na oknie, którego nikt nie widzi
            gotowe.append(atrapa(zrodlo, cel))
            if po_kazdym is not None:
                po_kazdym(numer)
        return gotowe

    monkeypatch.setattr(pdf, "docx_na_pdf_wsad", wsad)
    wynik: dict = {}
    zloz = threading.Thread(target=lambda: wynik.update(odpowiedz=_zloz(pinb, wpis)))
    try:
        _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
        assert stanal.wait(10), "wsad podglądów nie doszedł do pliku brata"
        zloz.start()
        zloz.join(5)
        assert not zloz.is_alive(), "„Złóż PDF” czekało na koniec wsadu podglądów"
    finally:
        pusc.set()
        if zloz.is_alive() or zloz.ident is not None:
            zloz.join(30)
        _po_podgladach_w_tle()

    assert "blad=" not in wynik["odpowiedz"].headers["location"]
    assert _tresc_pdf(katalog / "oswiadczenie_PINB.pdf") == _tresc_worda(
        katalog / "oswiadczenie_PINB.docx")


def _czeka_na_blokade(monkeypatch) -> threading.Event:
    """Zdarzenie: „Złóż PDF” nie miało gotowego podglądu pisma i czeka na blokadę."""
    czeka = threading.Event()
    prawdziwa = operaty._blokada_albo_podglad

    def blokada(*args):
        czeka.set()
        return prawdziwa(*args)

    monkeypatch.setattr(operaty, "_blokada_albo_podglad", blokada)
    return czeka


def test_zloz_pdf_bierze_podglad_pisma_zrobiony_w_trakcie_czekania(pinb, monkeypatch):
    """„Złóż PDF” kliknięte, zanim wsad w tle doszedł do pisma (Word dopiero startuje):
    czekając na blokadę podglądów, zagląda, czy podgląd pisma już jest, i bierze go, gdy
    tylko dostanie odcisk — zamiast czekać na resztę wsadu, która stoi na pliku brata."""
    _atrapa_z_trescia(monkeypatch)
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    shutil.copy(katalog / "spis_tresci.docx", katalog / "zz_mapa.docx")
    (katalog / "mapa.pdf").write_bytes(_pdf_bez_metadanych())    # kafelek bez konwersji
    atrapa = pdf.docx_na_pdf
    ruszyl, start_worda, stanal, pusc = (threading.Event() for _ in range(4))

    def wsad(pary, po_kazdym=None):
        ruszyl.set()
        start_worda.wait(30)                  # Word się dopiero uruchamia
        gotowe = []
        for numer, (zrodlo, cel) in enumerate(pary):
            if Path(zrodlo).name == "zz_mapa.docx":
                stanal.set()
                pusc.wait(30)                 # stoi na oknie, którego nikt nie widzi
            gotowe.append(atrapa(zrodlo, cel))
            if po_kazdym is not None:
                po_kazdym(numer)
        return gotowe

    monkeypatch.setattr(pdf, "docx_na_pdf_wsad", wsad)
    czeka = _czeka_na_blokade(monkeypatch)
    wynik: dict = {}
    zloz = threading.Thread(
        target=lambda: wynik.update(odpowiedz=_zloz(pinb, wpis, pliki=("mapa.pdf",))))
    try:
        _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
        assert ruszyl.wait(10), "wsad podglądów nie ruszył"
        zloz.start()
        assert czeka.wait(10), "„Złóż PDF” nie czekało na podgląd pisma"
        start_worda.set()
        assert stanal.wait(10), "wsad podglądów nie doszedł do pliku brata"
        zloz.join(5)
        assert not zloz.is_alive(), "„Złóż PDF” czekało na koniec wsadu podglądów"
    finally:
        start_worda.set()
        pusc.set()
        if zloz.ident is not None:
            zloz.join(30)
        _po_podgladach_w_tle()

    assert "blad=" not in wynik["odpowiedz"].headers["location"]
    assert _tresc_pdf(katalog / "oswiadczenie_PINB.pdf") == _tresc_worda(
        katalog / "oswiadczenie_PINB.docx")


def test_zloz_pdf_nie_robi_pisma_drugi_raz_po_wsadzie_ktory_je_zrobil(pinb, monkeypatch):
    """„Złóż PDF” czekało na blokadę, a wsad w tle w tym czasie zrobił podgląd pisma
    i skończył: pod blokadą podgląd sprawdzamy drugi raz, zamiast uruchamiać Worda jeszcze
    raz dla tego samego pisma (u brata to kolejne sekundy przed „Złożone.”)."""
    _atrapa_z_trescia(monkeypatch)
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    (katalog / "mapa.pdf").write_bytes(_pdf_bez_metadanych())
    monkeypatch.setattr(operaty, "ZAGLADAJ_CO", 30)     # bez zaglądania — czeka na blokadę
    ruszyl, pusc = threading.Event(), threading.Event()
    wsad_atrapy, atrapa = pdf.docx_na_pdf_wsad, pdf.docx_na_pdf

    def wsad(pary, po_kazdym=None):
        ruszyl.set()
        pusc.wait(30)
        return wsad_atrapy(pary, po_kazdym)

    pisma: list[str] = []

    def docx_na_pdf(zrodlo, cel=None, w_tle=False):
        if Path(zrodlo).name == "oswiadczenie_PINB.docx":
            pisma.append(Path(zrodlo).name)
        return atrapa(zrodlo, cel, w_tle)

    monkeypatch.setattr(pdf, "docx_na_pdf_wsad", wsad)
    monkeypatch.setattr(pdf, "docx_na_pdf", docx_na_pdf)
    czeka = _czeka_na_blokade(monkeypatch)
    wynik: dict = {}
    zloz = threading.Thread(
        target=lambda: wynik.update(odpowiedz=_zloz(pinb, wpis, pliki=("mapa.pdf",))))
    try:
        _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
        assert ruszyl.wait(10), "wsad podglądów nie ruszył"
        zloz.start()
        assert czeka.wait(10), "„Złóż PDF” nie czekało na podgląd pisma"
        pusc.set()
        zloz.join(10)
    finally:
        pusc.set()
        if zloz.ident is not None:
            zloz.join(30)
        _po_podgladach_w_tle()

    assert "blad=" not in wynik["odpowiedz"].headers["location"]
    assert pisma == [], "pismo zrobione drugi raz, choć wsad właśnie zrobił jego podgląd"
    assert _tresc_pdf(katalog / "oswiadczenie_PINB.pdf") == _tresc_worda(
        katalog / "oswiadczenie_PINB.docx")


def _podmien_po_sprawdzeniu(monkeypatch, podglad: Path, obcy: bytes) -> list[bool]:
    """Podgląd pisma podmieniony w tle (`os.replace`, jak robi to wsad) zaraz po tym,
    jak „Złóż PDF” sprawdził w nim odcisk pisma i uznał go za gotowy."""
    prawdziwa = pdf.metadana
    podmienione: list[bool] = []

    def metadana(zrodlo, klucz):
        wynik = prawdziwa(zrodlo, klucz)
        if (not podmienione and wynik and klucz == operaty.ODCISK_PISMA and podglad.exists()
                and (zrodlo == podglad or (isinstance(zrodlo, bytes)
                                           and zrodlo == podglad.read_bytes()))):
            roboczy = podglad.with_name("podmiana.tmp")
            roboczy.write_bytes(obcy)
            os.replace(roboczy, podglad)
            podmienione.append(True)
        return wynik

    monkeypatch.setattr(pdf, "metadana", metadana)
    return podmienione


def test_podglad_podmieniony_po_sprawdzeniu_nie_zmienia_pdf_pisma(pinb, monkeypatch):
    """Gotowy podgląd pisma „Złóż PDF” bierze bez blokady podglądów, więc wsad w tle może
    go podmienić w każdej chwili. Odcisk sprawdzamy i sklejamy **te same**, raz przeczytane
    bajty — sprawdzony plik i sklejony mogłyby być dwoma różnymi plikami, a PDF pisma
    dostałby odcisk pisma i cudzą treść."""
    _atrapa_z_trescia(monkeypatch)
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    obcy = operaty.jako_pdf(katalog / "spis_tresci.docx").read_bytes()
    assert pdf.metadana(_podglad(katalog), operaty.ODCISK_PISMA)
    podmienione = _podmien_po_sprawdzeniu(monkeypatch, _podglad(katalog), obcy)

    assert "blad=" not in _zloz(pinb, wpis).headers["location"]

    assert podmienione
    assert _tresc_pdf(katalog / "oswiadczenie_PINB.pdf") == _tresc_worda(
        katalog / "oswiadczenie_PINB.docx")


def test_podglad_podmieniony_po_zajrzeniu_w_trakcie_czekania_nie_zmienia_pdf_pisma(
        pinb, monkeypatch):
    """To samo na ścieżce czekania: „Złóż PDF” czeka na blokadę podglądów, zagląda do
    podglądu pisma i bierze go, gdy wsad go zrobi — a wsad może go zaraz potem podmienić."""
    _atrapa_z_trescia(monkeypatch)
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    pismo, podglad = katalog / "oswiadczenie_PINB.docx", _podglad(katalog)
    obcy = operaty.jako_pdf(katalog / "spis_tresci.docx").read_bytes()
    podglad.unlink()                                  # gotowego podglądu nie ma
    monkeypatch.setattr(operaty, "ZAGLADAJ_CO", 0.05)
    podmienione = _podmien_po_sprawdzeniu(monkeypatch, podglad, obcy)
    czeka = _czeka_na_blokade(monkeypatch)
    wynik: dict = {}
    zloz = threading.Thread(target=lambda: wynik.update(odpowiedz=_zloz(pinb, wpis)))
    operaty._BLOKADA_PODGLADU.acquire()               # wsad w tle trzyma blokadę
    try:
        zloz.start()
        assert czeka.wait(10)
        # wsad robi podgląd pisma i dopisuje mu odcisk, cały czas pod blokadą
        pdf.docx_na_pdf(pismo, podglad)
        operaty._ostempluj_podglad(pismo, podglad, operaty._odcisk_pliku(pismo))
        zloz.join(10)
        assert not zloz.is_alive()
    finally:
        operaty._BLOKADA_PODGLADU.release()
        zloz.join(30)

    assert "blad=" not in wynik["odpowiedz"].headers["location"]
    assert podmienione
    assert _tresc_pdf(katalog / "oswiadczenie_PINB.pdf") == _tresc_worda(pismo)


def test_skladanie_robi_pismo_pod_blokada_podgladow(pinb, monkeypatch):
    """Bez gotowego podglądu „Złóż PDF” robi pismo samo — pod blokadą podglądów, jak wsad:
    na niej czeka zapis dokumentu, którego Word nie puszcza (pułapka 40). Zrobiony podgląd
    dostaje odcisk, więc następne podglądy w tle pisma drugi raz nie konwertują."""
    _atrapa_z_trescia(monkeypatch)
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    _podglad(katalog).unlink()
    pojedynczo = pdf.docx_na_pdf
    pod_blokada = []

    def konwersja(zrodlo, cel=None, w_tle=False):
        if Path(zrodlo).name == "oswiadczenie_PINB.docx":
            pod_blokada.append(operaty._BLOKADA_PODGLADU.locked())
        return pojedynczo(zrodlo, cel, w_tle)

    monkeypatch.setattr(pdf, "docx_na_pdf", konwersja)
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]

    assert pod_blokada == [True]
    assert pdf.metadana(_podglad(katalog), operaty.ODCISK_PISMA)


def test_zapisz_z_drugiej_karty_czeka_na_pismo_robione_przy_skladaniu(pinb, monkeypatch):
    """„Złóż PDF” robi pismo samo, a brat w drugiej karcie poprawia operat. Word trzyma
    pismo przez całą konwersję (pułapka 40; tutaj udaje to odmowa zapisu), więc zapis
    dostaje odmowę i czeka na blokadę podglądów — a ta musi być wzięta do końca konwersji.
    Inaczej ponowiony zapis trafiał jeszcze w Worda i brat czytał „zamknij Worda”, choć
    nic nie miał otwartego."""
    import docxtpl

    _atrapa_z_trescia(monkeypatch)
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    pismo = katalog / "oswiadczenie_PINB.docx"
    _podglad(katalog).unlink()                       # „Złóż PDF” musi zrobić podgląd sam
    trzymany, konwertuje, odmowa = threading.Event(), threading.Event(), threading.Event()
    atrapa = pdf.docx_na_pdf

    def konwersja(zrodlo, cel=None, w_tle=False):
        if Path(zrodlo).name != "oswiadczenie_PINB.docx":
            return atrapa(zrodlo, cel, w_tle)
        trzymany.set()                               # Word otworzył pismo
        konwertuje.set()
        odmowa.wait(10)                              # zapis z drugiej karty trafił w Worda
        time.sleep(0.5)                              # zdążyłby ponowić, gdyby nie czekał
        try:
            return atrapa(zrodlo, cel, w_tle)
        finally:
            trzymany.clear()                         # Word zamknął pismo

    prawdziwy_zapis = docxtpl.DocxTemplate.save

    def zapis(self, sciezka, *args, **kwargs):
        if Path(sciezka).name == "oswiadczenie_PINB.docx" and trzymany.is_set():
            odmowa.set()
            raise PermissionError(13, "Proces nie może uzyskać dostępu do pliku", str(sciezka))
        return prawdziwy_zapis(self, sciezka, *args, **kwargs)

    monkeypatch.setattr(pdf, "docx_na_pdf", konwersja)
    monkeypatch.setattr(docxtpl.DocxTemplate, "save", zapis)
    wynik: dict = {}
    zloz = threading.Thread(target=lambda: wynik.update(odpowiedz=_zloz(pinb, wpis)))
    zloz.start()
    try:
        assert konwertuje.wait(10), "„Złóż PDF” nie robiło pisma samo"
        odpowiedz = pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                              data=_formularz(pinb_wydana_przez="Prezydent Miasta Tychy"),
                              follow_redirects=False)
    finally:
        odmowa.set()
        zloz.join(30)
        _po_podgladach_w_tle()

    assert not zloz.is_alive()
    assert "otwarty" not in unquote(odpowiedz.headers["location"])
    assert any("Prezydent Miasta Tychy" in akapit for akapit in _akapity(pismo))


def _libreoffice_z_trescia(monkeypatch, robocze: Path, pada_samo: tuple[str, ...] = ()) -> None:
    """Prawdziwy wsad LibreOffice'a (`pdf.docx_na_pdf_wsad`) na atrapie programu `soffice`,
    która zapisuje PDF-y w `--outdir` tak jak prawdziwy: pod nazwą pliku bez rozszerzenia,
    nadpisując plik o tej samej nazwie. PDF pamięta treść pliku Worda (`_tresc_pdf`).
    `pada_samo` — pliki, których nie przerobi pojedyncza konwersja (`_konwersja_libreoffice`,
    czyli ponowienie po nieudanym wsadzie)."""
    from pypdf.generic import NameObject, TextStringObject

    robocze.mkdir(exist_ok=True)
    monkeypatch.setattr(pdf, "sciezka_libreoffice", lambda: "/usr/bin/soffice")
    monkeypatch.setattr(pdf, "dostepny_konwerter", lambda: "libreoffice")
    monkeypatch.setattr(pdf, "KATALOG_ROBOCZY", robocze)

    def uruchom(polecenie, **_):
        katalog = Path(polecenie[polecenie.index("--outdir") + 1])
        for plik in [Path(plik) for plik in polecenie[polecenie.index("--outdir") + 2:]]:
            zapis = PdfWriter()
            strona = zapis.add_blank_page(width=595, height=842)
            strona[NameObject("/ZrodloStrony")] = TextStringObject(_tresc_worda(plik))
            with open(katalog / (plik.stem + ".pdf"), "wb") as wyjscie:
                zapis.write(wyjscie)
        return types.SimpleNamespace(stdout="", stderr="", returncode=0)

    pojedynczo = pdf._konwersja_libreoffice

    def konwersja(zrodlo, cel):
        if Path(zrodlo).name in pada_samo:
            raise pdf.BrakKonwertera("LibreOffice nie utworzył PDF-a.")
        pojedynczo(zrodlo, cel)

    monkeypatch.setattr(pdf.subprocess, "run", uruchom)
    monkeypatch.setattr(pdf, "_konwersja_libreoffice", konwersja)
    monkeypatch.setattr(pdf, "docx_na_pdf_wsad", _PRAWDZIWY_WSAD)


def test_dawne_pismo_brata_nie_podmienia_pisma_we_wsadzie_libreoffice(pinb, monkeypatch,
                                                                      tmp_path):
    """LibreOffice robi komplet podglądów jednym uruchomieniem, do jednego katalogu,
    a PDF nazywa jak plik bez rozszerzenia: pismo z programu i dawne pismo brata
    `oswiadczenie_PINB.doc` dawały jeden plik, więc podgląd pisma dostawał treść pisma
    brata — i zaraz potem odcisk obecnego. Ponowienie pojedynczo naprawiało to po chwili,
    a gdy i ono nie wyszło, do urzędu szło dawne pismo, uznane za aktualne."""
    _atrapa_z_trescia(monkeypatch)               # pojedyncze konwersje przy składaniu
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    pismo = katalog / "oswiadczenie_PINB.docx"
    shutil.copy(katalog / "spis_tresci.docx", katalog / "oswiadczenie_PINB.doc")
    _libreoffice_z_trescia(monkeypatch, tmp_path / "robocze",
                           pada_samo=("oswiadczenie_PINB.docx",))
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()

    assert _tresc_pdf(_podglad(katalog)) == _tresc_worda(pismo)
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    assert _tresc_pdf(katalog / "oswiadczenie_PINB.pdf") == _tresc_worda(pismo)
    assert _tresc_pdf(operaty.jako_pdf(katalog / "oswiadczenie_PINB.doc")) == _tresc_worda(
        katalog / "oswiadczenie_PINB.doc")


def test_plik_brata_o_nazwie_pisma_nie_podmienia_jego_podgladu(pinb, monkeypatch):
    """Brat ma w katalogu swoje dawne pismo, zrobione ręcznie — `oswiadczenie_PINB.doc`,
    bo tak nazywał się jego plik. To zwykły kafelek, a jego podgląd miał tę samą nazwę co
    podgląd pisma z programu: wsad robił oba po kolei w jedno miejsce, więc do urzędu szedł
    PDF z treścią dawnego pisma — z odciskiem obecnego, bez słowa ostrzeżenia."""
    _atrapa_z_trescia(monkeypatch)
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    shutil.copy(katalog / "spis_tresci.docx", katalog / "oswiadczenie_PINB.doc")
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()

    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    assert _tresc_pdf(katalog / "oswiadczenie_PINB.pdf") == _tresc_worda(
        katalog / "oswiadczenie_PINB.docx")
    # a kafelek brata ma podgląd swojej treści
    assert _tresc_pdf(operaty.jako_pdf(katalog / "oswiadczenie_PINB.doc")) == _tresc_worda(
        katalog / "oswiadczenie_PINB.doc")


def test_przywrocone_starsze_pismo_dostaje_swoj_pdf(pinb, monkeypatch):
    """Brat przywraca z kopii starszą wersję pisma, z jej dawną datą. Podgląd poprawionej
    wersji jest od niej nowszy, więc składanie brało go za podgląd przywróconej — PDF miał
    treść poprawionej, a odcisk przywróconej, i nic już o tym nie mówiło."""
    _atrapa_z_trescia(monkeypatch)
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    pismo, osobny = katalog / "oswiadczenie_PINB.docx", katalog / "oswiadczenie_PINB.pdf"
    kopia = pismo.read_bytes()
    _postarz(pismo)                     # kopia ma datę wyraźnie sprzed poprawki
    czas = pismo.stat().st_mtime

    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    pismo.write_bytes(kopia)
    os.utime(pismo, (czas, czas))
    assert "sprzed ostatniej poprawki" in pinb.get(f"/scal/{wpis['katalog']}").text

    assert "blad=" not in _zloz(pinb, wpis).headers["location"]

    assert _tresc_pdf(osobny) == _tresc_worda(pismo)
    assert "sprzed ostatniej poprawki" not in pinb.get(f"/scal/{wpis['katalog']}").text


def _czlony(plik: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(plik) as archiwum:
        return {nazwa: archiwum.read(nazwa) for nazwa in archiwum.namelist()}


def _przestempluj_zip(plik: Path, czas=(2020, 1, 1, 0, 0, 0)) -> None:
    """Ta sama treść, inne daty w nagłówkach archiwum — tak wygląda ten sam dokument
    zapisany przez python-docx w innej chwili (zip pamięta czas co do dwóch sekund, więc
    bez tego test zależałby od tego, czy dwa zapisy trafiły w te same dwie sekundy)."""
    with zipfile.ZipFile(plik) as stary:
        czlony = [(info, stary.read(info.filename)) for info in stary.infolist()]
    with zipfile.ZipFile(plik, "w") as nowy:
        for info, dane in czlony:
            info.date_time = czas
            nowy.writestr(info, dane)


def test_popraw_bez_zmiany_pisma_nie_uniewaznia_jego_pdf(pinb):
    """„Popraw” w części operatu, której w piśmie nie ma (data zakończenia), zapisuje pismo
    na nowo z tą samą treścią — a python-docx wpisuje częściom archiwum godzinę zapisu.
    Odcisk z bajtów pliku uznawał je za zmienione: strona straszyła „sprzed ostatniej
    poprawki”, a „Złóż PDF” nadpisywało PDF, który brat zdążył podpisać."""
    wpis = _zapisz(pinb)
    katalog = _katalog(pinb, wpis)
    pismo, osobny = katalog / "oswiadczenie_PINB.docx", katalog / "oswiadczenie_PINB.pdf"
    _przestempluj_zip(pismo)
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    czytnik = PdfReader(str(osobny))          # podpis w czytniku: metadane zostają
    zapis = PdfWriter()
    for strona in czytnik.pages:
        zapis.add_page(strona)
    zapis.add_metadata({**{k: str(v) for k, v in czytnik.metadata.items()},
                        "/Podpis": "geodeta"})
    with open(osobny, "wb") as wyjscie:
        zapis.write(wyjscie)
    podpisany, czlony, bajty = osobny.read_bytes(), _czlony(pismo), pismo.read_bytes()

    _zapisz(pinb, edytuj=wpis["id"], data_zakonczenia="2026-11-28")
    # treść ta sama, a w zipie dawne daty: program porównał treść, nie bajty, i pisma nie
    # zapisał od nowa (`test_popraw_spoza_pisma_nie_zapisuje_go_od_nowa`)
    assert _czlony(pismo) == czlony and pismo.read_bytes() == bajty

    assert "sprzed ostatniej poprawki" not in pinb.get(f"/scal/{wpis['katalog']}").text
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    assert osobny.read_bytes() == podpisany


def test_popraw_spoza_pisma_nie_zapisuje_go_od_nowa(pinb, monkeypatch):
    """„Popraw” w części operatu, której w piśmie nie ma, zapisywało pismo od nowa — z tą
    samą treścią i nową datą pliku. Data pliku Worda ma mówić, kiedy **pismo** się zmieniło
    (PDF pisma bez odcisku programu, np. skan, porównujemy z nią), a pismo otwarte w Wordzie
    kończyło takie „Popraw” prośbą o zamknięcie Worda, choć w piśmie nic się nie zmieniło.
    Zmiana w piśmie zapisuje je jak dotąd — a otwarte w Wordzie dalej daje tę prośbę."""
    import docxtpl

    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    pismo = katalog / "oswiadczenie_PINB.docx"
    bajty, czas = pismo.read_bytes(), pismo.stat().st_mtime_ns
    prawdziwy_zapis = docxtpl.DocxTemplate.save

    def otwarte_w_wordzie(self, sciezka, *args, **kwargs):
        if isinstance(sciezka, (str, os.PathLike)) and Path(sciezka).name == pismo.name:
            raise PermissionError(13, "Proces nie może uzyskać dostępu do pliku", str(sciezka))
        return prawdziwy_zapis(self, sciezka, *args, **kwargs)

    # podmiana tylko na kawałek testu: `undo()` cofnąłby też ścieżki z fixture (pułapka 34)
    with monkeypatch.context() as podmiana:
        podmiana.setattr(docxtpl.DocxTemplate, "save", otwarte_w_wordzie)
        odpowiedz = pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                              data=_formularz(data_zakonczenia="2026-11-28"),
                              follow_redirects=False)
        _po_podgladach_w_tle()
        strona = pinb.get(odpowiedz.headers["location"]).text
        assert "otwarty w innym programie" not in strona
        assert pismo.read_bytes() == bajty and pismo.stat().st_mtime_ns == czas

        odpowiedz = pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                              data=_formularz(pinb_wydana_przez="Prezydent Miasta Tychy"),
                              follow_redirects=False)
        _po_podgladach_w_tle()
        assert "otwarty w innym programie" in pinb.get(odpowiedz.headers["location"]).text

    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    assert any("Prezydent Miasta Tychy" in akapit for akapit in _akapity(pismo))


def test_awaria_pisma_nie_zatrzymuje_operatu(pinb, monkeypatch):
    """Pismo nie jest częścią operatu: błąd przy jego PDF-ie (tu: COM Worda rzuca czymś
    nieoczekiwanym) to komunikat o piśmie, a operat i tak się składa."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    _podglad(katalog).unlink()                                            # bez podglądu
    prawdziwe = pdf.docx_na_pdf

    def docx_na_pdf(zrodlo, cel=None, w_tle=False):
        if Path(zrodlo).name == "oswiadczenie_PINB.docx":
            raise RuntimeError("(-2147352567, 'Wystąpił wyjątek.', None, None)")
        return prawdziwe(zrodlo, cel, w_tle)

    monkeypatch.setattr(pdf, "docx_na_pdf", docx_na_pdf)

    adres = unquote(_zloz(pinb, wpis).headers["location"])

    assert (katalog / operaty.nazwa_wyniku(katalog)).is_file()
    assert "zlozono=1" in adres and "„oswiadczenie_PINB.docx”" in adres
    assert not (katalog / "oswiadczenie_PINB.pdf").exists()


def _po_podgladach_w_tle() -> None:
    """Czeka na podglądy, które „Zapisz” puszcza w tle — inaczej zrobiłyby się w trakcie
    testu i nie byłoby wiadomo, czy pismo ma gotowy podgląd."""
    for watek in threading.enumerate():
        if getattr(watek, "_target", None) is main._przygotuj_podglady_po_cichu:
            watek.join(10)


@pytest.mark.parametrize("podglad_pisma", [False, True])
def test_word_zawieszony_na_operacie_nie_startuje_drugi_raz_dla_pisma(pinb, monkeypatch,
                                                                      podglad_pisma):
    """Word stanął na oknie, którego nie widać: jedno „Złóż PDF” czeka na nim pełny limit
    czasu. Pismo nie może uruchomić go drugi raz — byłyby to kolejne trzy minuty i ten sam
    komunikat dwa razy. Pismo z gotowym podglądem powstaje mimo to."""
    wpis = _zapisz(pinb)
    katalog = _katalog(pinb, wpis)
    _po_podgladach_w_tle()
    if not podglad_pisma:
        _podglad(katalog).unlink()
    prawdziwe = pdf.docx_na_pdf
    zamieniane = []                       # każde uruchomienie konwertera

    def docx_na_pdf(zrodlo, cel=None, w_tle=False):
        zamieniane.append(Path(zrodlo).name)
        if Path(zrodlo).name == "spis_tresci.docx":
            raise pdf.WordZawieszony("Microsoft Word nie skończył pracy (ZAWIESZONY).")
        return prawdziwe(zrodlo, cel, w_tle)

    monkeypatch.setattr(pdf, "docx_na_pdf", docx_na_pdf)
    spis = katalog / "spis_tresci.docx"              # spis treści bez świeżego podglądu
    os.utime(spis, (spis.stat().st_mtime + 5, spis.stat().st_mtime + 5))

    adres = unquote(_zloz(pinb, wpis).headers["location"])

    assert zamieniane == ["spis_tresci.docx"]
    assert adres.count("ZAWIESZONY") == 1
    osobny = katalog / "oswiadczenie_PINB.pdf"
    if podglad_pisma:
        assert osobny.is_file() and "oswiadczenie_PINB" not in adres
    else:
        assert not osobny.exists()
        assert "nie powstał też „oswiadczenie_PINB.pdf”" in adres


def test_plik_wieszajacy_worda_nie_zatrzymuje_pisma(pinb, monkeypatch):
    """Word staje na pliku dołożonym przez brata (okno naprawy uszkodzonego dokumentu)
    i wsad podglądów kończy się na nim — z samym Wordem, bez LibreOffice'a, każdy następny
    wsad staje w tym samym miejscu. Pismo szło na koniec wsadu, więc jego podgląd nie
    powstawał nigdy, a każde „Złóż PDF” z tym kafelkiem obiecywało pismo „przy następnym
    razie”. Pismo idzie teraz na początek: robi je program, z formatki, którą znamy."""
    wpis = _zapisz(pinb)
    katalog = _katalog(pinb, wpis)
    _po_podgladach_w_tle()
    shutil.rmtree(operaty.PODGLADY / katalog.name)
    shutil.copy(katalog / "spis_tresci.docx", katalog / "opis_mapy.docx")
    atrapa = operaty.pdf.docx_na_pdf

    def wsad(pary, po_kazdym=None):       # jak `pdf.docx_na_pdf_wsad` z samym Wordem
        gotowe = []
        for numer, (zrodlo, cel) in enumerate(pary):
            if Path(zrodlo).name == "opis_mapy.docx":
                return gotowe             # strażnik zamknął Worda, reszta wsadu przepada
            gotowe.append(atrapa(zrodlo, cel))
            if po_kazdym is not None:
                po_kazdym(numer)
        return gotowe

    def pojedynczo(zrodlo, cel=None, w_tle=False):
        if Path(zrodlo).name == "opis_mapy.docx":
            raise pdf.WordZawieszony("Microsoft Word nie skończył pracy (ZAWIESZONY).")
        return atrapa(zrodlo, cel, w_tle)

    monkeypatch.setattr(operaty.pdf, "docx_na_pdf_wsad", wsad)
    monkeypatch.setattr(operaty.pdf, "docx_na_pdf", pojedynczo)

    operaty.przygotuj_podglady(katalog)
    adres = unquote(_zloz(pinb, wpis, pliki=("spis_tresci.docx", "opis_mapy.docx"))
                    .headers["location"])

    assert "ZAWIESZONY" in adres and "nie powstał też" not in adres
    assert (katalog / "oswiadczenie_PINB.pdf").is_file()


# --- poprawianie ---------------------------------------------------------------

def test_zmiana_rodzaju_pracy_sprzata_oswiadczenie_i_jego_pdf(pinb):
    wpis = _zapisz(pinb)
    _zloz(pinb, wpis)
    katalog = _katalog(pinb, wpis)
    assert (katalog / "oswiadczenie_PINB.pdf").is_file()
    assert _podglad(katalog).is_file()

    _zapisz(pinb, edytuj=wpis["id"], rodzaj=MAPA)
    _po_podgladach_w_tle()

    assert not (katalog / "oswiadczenie_PINB.docx").exists()
    assert not (katalog / "oswiadczenie_PINB.pdf").exists()
    assert not _podglad(katalog).exists()
    # dane karty zostają w historii, jak każdej wyłączonej sekcji — wrócą po ponownym
    # wybraniu inwentaryzacji
    dane = json.loads(db.dokument(wpis["id"])["dane_json"])
    assert dane["pinb_adresat"].startswith("Powiatowy Inspektorat Nadzoru Budowlanego")
    formularz = pinb.get(f"/nowy/spis_tresci_wzor?edytuj={wpis['id']}").text
    assert "ul. Grota-Roweckiego 42" in formularz


def _podpisz_w_czytniku(plik: Path) -> None:
    """Podpis w czytniku PDF: zapis przyrostowy (jak PAdES) — dawne bajty zostają, dochodzi
    nowa wersja pliku, a odcisk pisma w metadanych przechodzi dalej."""
    zapis = PdfWriter(io.BytesIO(plik.read_bytes()), incremental=True)
    zapis.add_metadata({"/Podpisano": "geodeta"})
    bufor = io.BytesIO()
    zapis.write(bufor)
    plik.write_bytes(bufor.getvalue())


@pytest.mark.parametrize("kopia", ["skan", "podpisana"])
def test_zmiana_rodzaju_pracy_nie_kasuje_podpisanej_kopii_pisma(pinb, kopia):
    """Pod nazwą `oswiadczenie_PINB.pdf` brat trzyma czasem podpisaną kopię albo skan pisma.
    Zmiana rodzaju pracy kasowała ten plik razem z pismem — bez śladu, bo to nie kosz,
    a katalogi operatów nie wchodzą do kopii zapasowej. Kasujemy tylko PDF, który program
    zapisał i który się od tego czasu nie zmienił; podpisana kopia niesie jeszcze odcisk
    pisma, więc sam odcisk tego nie rozstrzyga. Zostawiony plik nie jest kafelkiem, a strona
    operatu mówi, że został."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    osobny = katalog / "oswiadczenie_PINB.pdf"
    if kopia == "skan":
        osobny.write_bytes(_pdf_bez_metadanych())
    else:
        _podpisz_w_czytniku(osobny)
        assert pdf.metadana(osobny, operaty.ODCISK_PISMA)
    zostawiony = osobny.read_bytes()

    odpowiedz = pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                          data=_formularz(rodzaj=MAPA), follow_redirects=False)
    _po_podgladach_w_tle()

    assert not (katalog / "oswiadczenie_PINB.docx").exists()
    assert osobny.read_bytes() == zostawiony
    adres = unquote(odpowiedz.headers["location"])
    assert "„oswiadczenie_PINB.pdf”" in adres and "nie usunąłem" in adres
    assert "oswiadczenie_PINB.pdf" not in {p.name for p in operaty.pliki(katalog)}
    # nie kafelek, ale nie zniknął bez śladu: wymienia go ramka „Poza operatem”
    assert operaty.kopie_pism(katalog) == ["oswiadczenie_PINB.pdf"]
    assert "/osobny/oswiadczenie_PINB.pdf" in pinb.get(f"/scal/{wpis['katalog']}").text


def _odmowa(podmiana, metoda: str, plik: Path) -> None:
    """Windows odmawia `metoda` (np. `unlink`, `read_bytes`) dla jednego pliku."""
    prawdziwa = getattr(Path, metoda)

    def jak_windows(sciezka, *args, **kwargs):
        if sciezka == plik:
            raise PermissionError(13, "Proces nie może uzyskać dostępu do pliku", str(sciezka))
        return prawdziwa(sciezka, *args, **kwargs)

    podmiana.setattr(Path, metoda, jak_windows)


def _nie_da_sie_czytac(podmiana, plik: Path) -> None:
    """Plik, którego Windows nie daje nawet przeczytać (czytnik z wyłącznym dostępem,
    OneDrive „tylko online” bez sieci): odmawia i `Path.read_bytes`, i `open` — tym otwiera
    plik pypdf (metadane) i serwer, który podaje go przeglądarce."""
    _odmowa(podmiana, "read_bytes", plik)
    prawdziwy = builtins.open

    def open_jak_windows(sciezka, *args, **kwargs):
        if isinstance(sciezka, (str, os.PathLike)) and Path(sciezka) == plik:
            raise PermissionError(13, "Proces nie może uzyskać dostępu do pliku", str(sciezka))
        return prawdziwy(sciezka, *args, **kwargs)

    podmiana.setattr(builtins, "open", open_jak_windows)


@pytest.mark.parametrize("odmawia", ["unlink", "read_bytes"])
def test_pdf_pisma_otwarty_w_czytniku_przy_zmianie_rodzaju_pracy(pinb, monkeypatch, odmawia):
    """PDF pisma, który zrobił program, ale jest otwarty w czytniku: Windows nie da go
    usunąć (albo nawet przeczytać — wtedy nie wiadomo, czy to nasz plik). Zostaje
    w katalogu, a strona operatu mówi, że został — inaczej leżałoby tam nieaktualne
    pismo, o którym program milczy."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)

    with monkeypatch.context() as podmiana:
        _odmowa(podmiana, odmawia, katalog / "oswiadczenie_PINB.pdf")   # nie jego podgląd
        odpowiedz = pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                              data=_formularz(rodzaj=MAPA), follow_redirects=False)
    _po_podgladach_w_tle()

    adres = unquote(odpowiedz.headers["location"])
    assert not (katalog / "oswiadczenie_PINB.docx").exists()
    assert (katalog / "oswiadczenie_PINB.pdf").exists()
    assert "„oswiadczenie_PINB.pdf”" in adres and "otwarty w czytniku PDF" in adres


def test_pdf_programu_bez_pisma_nie_jest_kopia_brata(pinb, monkeypatch):
    """PDF pisma, który zrobił program, został po zmianie rodzaju pracy (był otwarty
    w czytniku, więc nie dał się usunąć). Ramka „Poza operatem” nazywała go „Twoją kopią
    pisma” i obiecywała, że program jej nie zmienia — a brat żadnej kopii nie robił, a gdy
    pismo wróci, „Złóż PDF” zrobi ten PDF od nowa. Kopia brata obok zostaje kopią."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    kopia = katalog / "oswiadczenie_PINB_podpisane.pdf"
    kopia.write_bytes(_pdf_bez_metadanych())

    with monkeypatch.context() as podmiana:
        _odmowa(podmiana, "unlink", katalog / "oswiadczenie_PINB.pdf")
        pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                  data=_formularz(rodzaj=MAPA), follow_redirects=False)
    _po_podgladach_w_tle()
    assert not (katalog / "oswiadczenie_PINB.docx").exists()
    assert operaty._osobny_programu(katalog, katalog / "oswiadczenie_PINB.pdf") is True

    ramka = _ramka(pinb, wpis)
    wiersz_pdf = re.search(r"<li>(?:(?!</li>).)*oswiadczenie_PINB\.pdf</code>.*?</li>", ramka)
    wiersz_kopii = re.search(r"<li>(?:(?!</li>).)*oswiadczenie_PINB_podpisane\.pdf</code>.*?</li>",
                             ramka)
    assert wiersz_pdf and wiersz_kopii, ramka
    assert "zrobiony przez program" in wiersz_pdf.group(0)
    assert "Twoja kopia" not in wiersz_pdf.group(0) and "nie zmienia" not in wiersz_pdf.group(0)
    assert "Twoja kopia pisma" in wiersz_kopii.group(0)
    assert LINK_PDF_PISMA in wiersz_pdf.group(0)


def test_ramka_z_samymi_kopiami_nie_obiecuje_pdf_pisma(pinb):
    """Po zmianie rodzaju pracy pisma nie ma, a kopia brata zostaje — w ramce „Poza
    operatem”. Nagłówek ramki mówił przy tym, że „Złóż PDF” robi z każdego pisma osobny PDF
    o nazwie pliku Worda: pliku Worda nie ma, a kopii program nie rusza."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    (katalog / "oswiadczenie_PINB.pdf").write_bytes(_pdf_bez_metadanych())
    pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}", data=_formularz(rodzaj=MAPA),
              follow_redirects=False)
    _po_podgladach_w_tle()

    ramka = _ramka(pinb, wpis)
    assert "Twoja kopia pisma" in ramka
    assert "robi z każdego osobny PDF" not in ramka and "plik Worda" not in ramka, ramka
    assert "nie wchodzą do złożonego PDF-a" in ramka


def _wiersz_ramki(ramka: str, nazwa: str) -> str:
    """Pozycja ramki „Poza operatem” (`<li>…</li>`) z plikiem `nazwa` w `<code>`."""
    znalezione = re.search(r"<li>(?:(?!</li>).)*" + re.escape(nazwa) + r"</code>.*?</li>",
                           ramka, re.S)
    assert znalezione, ramka
    return znalezione.group(0)


@pytest.mark.parametrize("sposob", ["odmowa", "bez_prawa_odczytu"])
def test_nieczytelny_pdf_programu_bez_pisma_nie_jest_kopia_brata(pinb, monkeypatch, sposob):
    """PDF pisma, który zrobił program, jest otwarty w programie, który nie daje go nawet
    przeczytać, a brat zmienia rodzaj pracy: pismo znika, PDF zostaje — i dobrze. Ale ramka
    „Poza operatem” nazywała go wtedy „Twoją kopią pisma”, której „program nie zmienia”,
    i dawała link „Otwórz” do pliku, którego serwer nie przeczyta (200 i zerwane
    połączenie, w czarnym oknie angielski ślad stosu). Ma mówić to samo co przy PDF-ie
    pisma, które jest — co zamknąć, bez linku — a po zamknięciu czytnika: PDF programu.
    Odmowę Windowsa udajemy, a plik bez prawa odczytu jest prawdziwy (tylko Linux i nie
    jako root — root czyta wszystko, a Windows atrybutem czytania nie zabrania)."""
    if sposob == "bez_prawa_odczytu" and (os.name != "posix" or os.geteuid() == 0):
        pytest.skip("prawa odczytu odbiera tylko chmod na Linuksie, i to nie rootowi")
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    osobny = katalog / "oswiadczenie_PINB.pdf"
    adres_pdf = f"/scal/{wpis['katalog']}/osobny/oswiadczenie_PINB.pdf"

    with monkeypatch.context() as podmiana:
        if sposob == "odmowa":
            _nie_da_sie_czytac(podmiana, osobny)
        else:
            osobny.chmod(0)
        try:
            pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                      data=_formularz(rodzaj=MAPA), follow_redirects=False)
            _po_podgladach_w_tle()
            assert not (katalog / "oswiadczenie_PINB.docx").exists() and osobny.exists()
            wiersz = _wiersz_ramki(_ramka(pinb, wpis), "oswiadczenie_PINB.pdf")
            link = pinb.get(adres_pdf, follow_redirects=False)
        finally:
            osobny.chmod(0o644)

    assert "Twoja kopia" not in wiersz and "program jej nie zmienia" not in wiersz, wiersz
    assert "nie da się go teraz przeczytać" in wiersz and adres_pdf not in wiersz, wiersz
    # adres z zakładki albo starej karty: polska strona, a nie 200 bez jednego bajtu
    assert link.status_code == 409 and "nie da się" in link.text, link.status_code
    wiersz = _wiersz_ramki(_ramka(pinb, wpis), "oswiadczenie_PINB.pdf")   # czytnik zamknięty
    assert "zrobiony przez program" in wiersz and adres_pdf in wiersz, wiersz


def _swieza_w_pamieci_przegladarki(naglowki) -> float:
    """Ile sekund przeglądarka poda tę odpowiedź z własnej pamięci, nie pytając serwera
    (RFC 9111, 4.2.1–4.2.2; tak liczy Chromium): bez `Cache-Control` i `Expires`, a z
    `Last-Modified` — 10% wieku pliku."""
    zasady = naglowki.get("cache-control", "").lower()
    if "no-store" in zasady or "no-cache" in zasady:
        return 0.0
    if "max-age=" in zasady:
        return float(zasady.split("max-age=")[1].split(",")[0])
    if "expires" in naglowki or "last-modified" not in naglowki:
        return 0.0
    teraz = (parsedate_to_datetime(naglowki["date"]) if "date" in naglowki
             else datetime.now(timezone.utc))
    return max(0.0, (teraz - parsedate_to_datetime(naglowki["last-modified"])).total_seconds()
               / 10)


@pytest.mark.parametrize("co", ["pismo", "wynik", "kopia"])
def test_pdf_do_otwarcia_nie_zostaje_w_pamieci_przegladarki(pinb, co):
    """Operat złożony w poniedziałek, w środę „Otwórz PDF”, poprawka, „Złóż PDF” i drugie
    „Otwórz PDF”: odpowiedź z PDF-em nie miała `Cache-Control`, a miała `Last-Modified`,
    więc Chrome i Edge trzymały ją jako „świeżą” przez 10% wieku pliku (tu: prawie pięć
    godzin) i drugi raz w ogóle nie pytały serwera — pokazywały dawne pismo, a brat je
    drukował. Sprawdzone na Chrome 159. Miniatury mają `no-store` od dawna, PDF-y nie
    miały: ani PDF pisma, ani złożony operat, ani kopia pisma."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    (katalog / "oswiadczenie_PINB_podpisane.pdf").write_bytes(_pdf_bez_metadanych())
    dwie_doby_temu = time.time() - 2 * 86400
    for plik in katalog.iterdir():
        os.utime(plik, (dwie_doby_temu, dwie_doby_temu))
    adres = {"pismo": f"/scal/{wpis['katalog']}/osobny/oswiadczenie_PINB.pdf",
             "wynik": f"/scal/{wpis['katalog']}/wynik",
             "kopia": f"/scal/{wpis['katalog']}/osobny/oswiadczenie_PINB_podpisane.pdf"}[co]

    odpowiedz = pinb.get(adres)

    assert odpowiedz.status_code == 200
    assert odpowiedz.headers["content-type"] == "application/pdf"
    assert _swieza_w_pamieci_przegladarki(odpowiedz.headers) == 0, dict(odpowiedz.headers)


def test_kopia_pisma_po_zmianie_rodzaju_pracy_nie_jest_kafelkiem(pinb):
    """Kopia nazwana tak, jak radzi program (`oswiadczenie_PINB_podpisane.pdf`), zostaje
    poza operatem także wtedy, gdy pisma już nie ma (zmiana rodzaju pracy) — pomoc mówi
    „taki PDF nie jest kafelkiem”, bez warunku. Reguła liczona tylko dla pism, których plik
    Worda leży w katalogu, przechodziła cały `pytest`, a kopia wchodziła do teczki dla
    ośrodka."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz_jak_strona(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    wynik = katalog / operaty.nazwa_wyniku(katalog)
    stron = pdf.liczba_stron(wynik)
    kopia = katalog / "oswiadczenie_PINB_podpisane.pdf"
    (katalog / "oswiadczenie_PINB.pdf").rename(kopia)
    pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}", data=_formularz(rodzaj=MAPA),
              follow_redirects=False)
    _po_podgladach_w_tle()
    assert not (katalog / "oswiadczenie_PINB.docx").exists()

    assert kopia.name not in {p.name for p in operaty.pliki(katalog)}
    assert kopia.name not in _kafelki_strony(pinb, wpis)
    assert operaty.kopie_pism(katalog) == [kopia.name]
    assert "blad=" not in _zloz_jak_strona(pinb, wpis).headers["location"]
    assert pdf.liczba_stron(wynik) == stron


def test_zloz_pdf_w_trakcie_zmiany_rodzaju_pracy_nie_zostawia_pdf_pisma_bez_pisma(
        pinb, monkeypatch):
    """„Złóż PDF” w jednej karcie skleja PDF pisma, a w drugiej „Popraw” zmienia rodzaj
    pracy: pismo i jego PDF znikają. Sprawdzenie tuż przed podmianą widziało „pliku nie ma
    — wolno” i kładło PDF pisma, którego już nie ma. Ramka nazywała go potem „Twoją kopią
    pisma”, a program nie sprzątnąłby go nigdy (PDF pisma kasuje tylko razem z plikiem
    Worda)."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]
    katalog = _katalog(pinb, wpis)
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    prawdziwe = pdf.polacz_pdf
    skleja, dalej = threading.Event(), threading.Event()

    def polacz(pliki, cel, *args, **kwargs):
        if Path(cel).name.endswith(".czesciowy"):
            skleja.set()                       # treść pisma już jest, zaraz pójdzie na dysk
            dalej.wait(10)
        return prawdziwe(pliki, cel, *args, **kwargs)

    monkeypatch.setattr(pdf, "polacz_pdf", polacz)
    wyniki: dict = {}
    zloz = threading.Thread(target=lambda: wyniki.update(bledy=operaty.zrob_osobne_pdf(katalog)))
    zloz.start()
    try:
        assert skleja.wait(10)
        odpowiedz = pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                              data=_formularz(rodzaj=MAPA), follow_redirects=False)
        assert odpowiedz.status_code == 303
    finally:
        dalej.set()
        zloz.join(10)
    _po_podgladach_w_tle()

    assert not (katalog / "oswiadczenie_PINB.docx").exists()
    assert not (katalog / "oswiadczenie_PINB.pdf").exists()
    assert operaty.kopie_pism(katalog) == [] and wyniki == {"bledy": []}
    assert not list(katalog.glob("*.czesciowy"))


def test_pdf_pisma_nie_zostaje_bez_pisma_gdy_zmiana_rodzaju_pracy_trafi_w_podmiane(
        pinb, monkeypatch):
    """Pierwsze „Złóż PDF” po zapisaniu operatu (PDF-a pisma jeszcze nie ma) jest już pod
    `_BLOKADA_OPISU`, pismo widziało, a do podmiany zostały mu mikrosekundy — w tej chwili
    „Popraw” z drugiej karty zmienia rodzaj pracy: kasuje pismo i sprawdza PDF pisma.
    Sprawdzenie, czy ten PDF w ogóle jest, szło **poza** blokadą: PDF-a jeszcze nie było,
    więc nie było czego sprzątać, a chwilę później „Złóż PDF” kładło PDF pisma, którego już
    nie ma — i nic by go nie sprzątnęło.

    „Popraw” zapamiętuje przed usunięciem pisma ocenę jego PDF-a (`przypnij_pdf_pisma`)
    pod tą samą blokadą, więc samo to rozdziela oba wątki, gdy „Złóż PDF” jest już w środku
    podmiany. Okno jest zaraz potem: „Popraw” zapamiętało, „Złóż PDF” wchodzi pod blokadę
    i widzi pismo, a „Popraw” je usuwa i pyta o PDF — dlatego czeka tu za zapamiętaniem."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    pismo, osobny = katalog / "oswiadczenie_PINB.docx", katalog / "oswiadczenie_PINB.pdf"
    assert pismo.is_file() and not osobny.exists()      # pierwszy PDF pisma
    assert _podglad(katalog).is_file()                  # „Złóż PDF” nie czeka na podglądy

    prawdziwa_przeszkoda = operaty._przeszkoda_osobnego
    pod_blokada, dalej = threading.Event(), threading.Event()

    def przeszkoda(katalog_, cel):
        # drugie sprawdzenie w `zrob_osobne_pdf` — już pod blokadą, po `docx.is_file()`
        if threading.current_thread().name == "skladanie" and operaty._BLOKADA_OPISU._is_owned():
            pod_blokada.set()
            dalej.wait(10)
        return prawdziwa_przeszkoda(katalog_, cel)

    prawdziwe_przypnij = operaty.przypnij_pdf_pisma
    przypiete = threading.Event()

    def przypnij(docx):
        prawdziwe_przypnij(docx)
        if sys._getframe(1).f_code.co_name == "usun_dokumenty_programu":
            przypiete.set()               # „Popraw” zapamiętało ocenę, zaraz usunie pismo…
            pod_blokada.wait(10)          # …gdy „Złóż PDF” będzie już w środku podmiany

    prawdziwe_usun = operaty.usun_dokumenty_programu
    po_usuwaniu = threading.Event()

    def usun(katalog_, nazwy):
        try:
            return prawdziwe_usun(katalog_, nazwy)
        finally:
            po_usuwaniu.set()

    monkeypatch.setattr(operaty, "_przeszkoda_osobnego", przeszkoda)
    monkeypatch.setattr(operaty, "przypnij_pdf_pisma", przypnij)
    monkeypatch.setattr(operaty, "usun_dokumenty_programu", usun)
    wyniki: dict = {}
    popraw = threading.Thread(target=lambda: wyniki.update(popraw=pinb.post(
        f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}", data=_formularz(rodzaj=MAPA),
        follow_redirects=False)))
    zloz = threading.Thread(target=lambda: wyniki.update(bledy=operaty.zrob_osobne_pdf(katalog)),
                            name="skladanie")
    popraw.start()
    try:
        assert przypiete.wait(10), "„Popraw” nie doszło do sprzątania pisma"
        zloz.start()
        assert pod_blokada.wait(10), "„Złóż PDF” nie doszło do podmiany"
        po_usuwaniu.wait(3)               # z blokadą „Popraw” czeka tu na „Złóż PDF”
    finally:
        dalej.set()
        pod_blokada.set()
        zloz.join(10)
        popraw.join(10)
    _po_podgladach_w_tle()

    assert wyniki["popraw"].status_code == 303
    assert not pismo.exists()
    assert not osobny.exists(), "PDF pisma bez pisma — ramka: " + _ramka(pinb, wpis)


# Prawdziwa konwersja (z blokadą konwersji i komunikatami `_konwertuj`) — zanim atrapa
# z `conftest.py` ją podmieni. W testach pod nią stoi atrapa samego Worda.
_PRAWDZIWE_DOCX_NA_PDF = pdf.docx_na_pdf


def _word_jak_com(monkeypatch, bez_konwertera) -> list[str]:
    """Word przez COM: `Documents.Open` na pliku, którego nie ma, rzuca wyjątek — a brat
    czyta potem, że Word pewnie czeka z oknem. Zwraca listę uruchomień konwersji."""
    uruchomienia: list[str] = []

    def word(zrodlo, cel):
        uruchomienia.append(Path(zrodlo).name)
        if not Path(zrodlo).exists():
            raise RuntimeError("(-2147352567, 'Wystąpił wyjątek.', (0, 'Microsoft Word', "
                               "'Nie można odnaleźć tego pliku.', None, 0, -2146823114), None)")
        bez_konwertera(zrodlo, cel)

    monkeypatch.setattr(pdf, "dostepny_konwerter", lambda: "word")
    monkeypatch.setattr(pdf, "sciezka_libreoffice", lambda: None)
    monkeypatch.setattr(pdf, "_konwersja_wordem", word)
    monkeypatch.setattr(pdf, "docx_na_pdf", _PRAWDZIWE_DOCX_NA_PDF)
    return uruchomienia


def test_zloz_pdf_po_zniknieciu_pisma_w_trakcie_czekania_nie_uruchamia_worda(
        pinb, monkeypatch, bez_konwertera):
    """„Złóż PDF” bez gotowego podglądu pisma czeka na blokadę podglądów (wsad w tle trzyma
    ją do końca). W tym czasie „Popraw” w drugiej karcie zmienia rodzaj pracy i kasuje
    pismo — a „Złóż PDF” sprawdzało, czy pismo jeszcze jest, dopiero tuż przed podmianą
    PDF-a: zamieniało więc na PDF plik, którego nie ma. Word go nie otwierał, a brat czytał,
    że Word pewnie czeka z oknem, i szukał okna, którego nie ma, przy piśmie, którego
    program już nie robi."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    _podglad(katalog).unlink()                     # „Złóż PDF” musi zrobić podgląd sam
    uruchomienia = _word_jak_com(monkeypatch, bez_konwertera)

    prawdziwa_blokada = operaty._blokada_albo_podglad
    czeka, usunieto = threading.Event(), threading.Event()

    def blokada(*args):
        czeka.set()                                # wsad w tle trzyma blokadę podglądów
        usunieto.wait(10)
        return prawdziwa_blokada(*args)

    monkeypatch.setattr(operaty, "_blokada_albo_podglad", blokada)
    wyniki: dict = {}
    zloz = threading.Thread(target=lambda: wyniki.update(odpowiedz=_zloz(pinb, wpis)))
    zloz.start()
    try:
        assert czeka.wait(10), "„Złóż PDF” nie czekało na podgląd pisma"
        popraw = pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                           data=_formularz(rodzaj=MAPA), follow_redirects=False)
        assert popraw.status_code == 303
        assert not (katalog / "oswiadczenie_PINB.docx").exists()
    finally:
        usunieto.set()
        zloz.join(10)
    _po_podgladach_w_tle()

    adres = unquote(wyniki["odpowiedz"].headers["location"])
    assert "oswiadczenie_PINB" not in adres and "okn" not in adres, adres
    assert "oswiadczenie_PINB.docx" not in uruchomienia
    assert not (katalog / "oswiadczenie_PINB.pdf").exists()


def _pauza_po_liscie_pism(monkeypatch) -> tuple[threading.Event, threading.Event]:
    """Zatrzymuje `zrob_osobne_pdf` zaraz po `osobne()` — tylko tam, nigdzie indziej.
    Poszerza okno, które w programie trwa milisekundy: od listy pism do blokady podglądów."""
    prawdziwe = operaty.osobne
    po_liscie, dalej = threading.Event(), threading.Event()

    def osobne(katalog):
        wynik = prawdziwe(katalog)
        if sys._getframe(1).f_code.co_name == "zrob_osobne_pdf" and not po_liscie.is_set():
            po_liscie.set()
            dalej.wait(10)
        return wynik

    monkeypatch.setattr(operaty, "osobne", osobne)
    return po_liscie, dalej


@pytest.mark.parametrize("bez_konwersji", [False, True], ids=["zloz", "bez_konwersji"])
def test_zloz_pdf_po_zniknieciu_pisma_zaraz_po_liscie_nie_robi_go(pinb, monkeypatch,
                                                                  bez_konwertera,
                                                                  bez_konwersji):
    """To samo okno tuż po liście pism, z gotowym podglądem pisma (Popraw skasuje go razem
    z pismem) i prawdziwą blokadą podglądów: Word nie może ruszyć dla pisma, którego już
    nie ma. Na ścieżce `bez_konwersji` (operat nie złożył się, bo stanął konwerter)
    komunikat obiecywał PDF pisma „przy następnym Złóż PDF” — a pisma już nie ma
    i następne „Złóż PDF” nic o nim nie powie."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    pismo = katalog / "oswiadczenie_PINB.docx"
    assert pismo.is_file() and _podglad(katalog).is_file()        # podgląd pisma gotowy
    uruchomienia = _word_jak_com(monkeypatch, bez_konwertera)
    po_liscie, dalej = _pauza_po_liscie_pism(monkeypatch)

    wyniki: dict = {}
    zloz = threading.Thread(target=lambda: wyniki.update(
        bledy=operaty.zrob_osobne_pdf(katalog, bez_konwersji=bez_konwersji)))
    zloz.start()
    try:
        assert po_liscie.wait(10), "„Złóż PDF” nie doszło do pism"
        popraw = pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                           data=_formularz(rodzaj=MAPA), follow_redirects=False)
        assert popraw.status_code == 303
        assert not pismo.exists() and not _podglad(katalog).exists()
    finally:
        dalej.set()
        zloz.join(10)
    _po_podgladach_w_tle()

    assert wyniki["bledy"] == []
    assert "oswiadczenie_PINB.docx" not in uruchomienia
    assert not _podglad(katalog).exists()
    assert not (katalog / "oswiadczenie_PINB.pdf").exists()


@pytest.mark.parametrize("pdf_pod_nazwa", ["skan_brata", "nieczytelny"])
def test_zloz_pdf_nie_obiecuje_pdf_pisma_ktore_zniknelo_zaraz_po_liscie(pinb, monkeypatch,
                                                                         pdf_pod_nazwa):
    """Brat ma pod nazwą `oswiadczenie_PINB.pdf` skan podpisanego wydruku (albo PDF pisma
    otwarty w czytniku, który nie daje go nawet czytać), a pismo od tamtej pory poprawił.
    W jednej karcie klika „Złóż PDF”, w drugiej „Popraw” zmienia rodzaj pracy — pismo
    znika, a plik pod nazwą PDF-a zostaje (cudzego program nie usuwa i słusznie).

    Runda 8 ustaliła: o piśmie, które zniknęło, „Złóż PDF” nie mówi nic — także nie
    obiecuje jego PDF-a przy następnym razie. Ale gdy pismo znika zaraz po liście pism
    (to samo okno co w `test_zloz_pdf_po_zniknieciu_pisma_zaraz_po_liscie_nie_robi_go`),
    a pod nazwą PDF-a leży plik brata, sprawdzenie „cudzy / nieczytelny” idzie **przed**
    pierwszym sprawdzeniem, czy pismo jeszcze jest. Strona składania mówi wtedy: „Zmień
    mu nazwę … a następne Złóż PDF zrobi nowy PDF pisma” albo „Zamknij go i złóż jeszcze
    raz”. Brat zmienia nazwę skanu albo zamyka czytnik, składa drugi raz — i nic się nie
    dzieje, bo pisma już nie ma; a ramka obok nazywa ten sam plik jego kopią pisma.
    Dane w teście są zmyślone."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    assert "blad=" not in _zloz(pinb, wpis).headers["location"]      # PDF pisma programu
    katalog = _katalog(pinb, wpis)
    pismo, osobny = katalog / "oswiadczenie_PINB.docx", katalog / "oswiadczenie_PINB.pdf"
    if pdf_pod_nazwa == "skan_brata":
        osobny.write_bytes(_pdf_bez_metadanych())    # skan podpisanego wydruku
    _zapisz(pinb, edytuj=wpis["id"], pinb_wydana_przez="Prezydent Miasta Tychy")
    _po_podgladach_w_tle()
    if pdf_pod_nazwa == "nieczytelny":
        _nie_da_sie_czytac(monkeypatch, osobny)      # czytnik z wyłącznym dostępem
    # dopóki pismo jest, „Złóż PDF” słusznie mówi o tym pliku: jest nieaktualny i nie nasz
    [stan] = operaty.osobne(katalog)
    assert stan["pdf_jest"] and not stan["pdf_aktualny"]
    assert stan["pdf_cudzy"] or stan["pdf_nieczytelny"]
    zostawiony = osobny.stat().st_size

    po_liscie, dalej = _pauza_po_liscie_pism(monkeypatch)
    wyniki: dict = {}
    zloz = threading.Thread(target=lambda: wyniki.update(odpowiedz=_zloz(pinb, wpis)))
    zloz.start()
    try:
        assert po_liscie.wait(10), "„Złóż PDF” nie doszło do pism"
        popraw = pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                           data=_formularz(rodzaj=MAPA), follow_redirects=False)
        assert popraw.status_code == 303
        assert not pismo.exists() and osobny.exists()     # plik brata został, i słusznie
    finally:
        dalej.set()
        zloz.join(10)
    _po_podgladach_w_tle()

    assert osobny.stat().st_size == zostawiony          # nikt go nie nadpisał
    adres = unquote(wyniki["odpowiedz"].headers["location"])
    assert "zlozono=1" in adres                          # operat się złożył
    # o piśmie, którego już nie ma, ani słowa — tym bardziej obietnicy jego PDF-a
    assert "oswiadczenie_PINB" not in adres, adres


def test_zloz_pdf_po_zniknieciu_pisma_nie_czeka_na_podglady(pinb, monkeypatch):
    """Pismo zniknęło zaraz po liście pism, a wsad podglądów w tle stoi (Word na oknie,
    którego nie widać — do limitu strażnika). „Złóż PDF” czekałoby na niego minutami,
    żeby po wszystkim stwierdzić, że pisma nie ma: sprawdza to od razu."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    po_liscie, dalej = _pauza_po_liscie_pism(monkeypatch)
    wyniki: dict = {}
    zloz = threading.Thread(target=lambda: wyniki.update(bledy=operaty.zrob_osobne_pdf(katalog)))
    zloz.start()
    try:
        assert po_liscie.wait(10), "„Złóż PDF” nie doszło do pism"
        popraw = pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                           data=_formularz(rodzaj=MAPA), follow_redirects=False)
        assert popraw.status_code == 303
        _po_podgladach_w_tle()
        assert operaty._BLOKADA_PODGLADU.acquire(timeout=10)      # wsad w tle stoi
        try:
            dalej.set()
            zloz.join(5)
            assert not zloz.is_alive(), "„Złóż PDF” czeka na podglądy pisma, którego nie ma"
        finally:
            operaty._BLOKADA_PODGLADU.release()
    finally:
        dalej.set()
        zloz.join(10)
    assert wyniki["bledy"] == []


@pytest.mark.parametrize("konwersja", ["udana", "brak_konwertera", "inny_blad"])
def test_pismo_usuniete_w_trakcie_konwersji_nie_daje_komunikatu(pinb, monkeypatch, konwersja):
    """„Popraw” w drugiej karcie zmienia rodzaj pracy w chwili, gdy „Złóż PDF” robi PDF
    z pisma: pismo znika w trakcie konwersji. Konwersja albo się udaje (plik był już
    wczytany), albo pada, bo pliku nie ma — w obu razach nie ma o czym mówić: ani „zmienił
    się w trakcie”, ani „nie zamienił się na PDF”, ani „otwórz go w Wordzie”, a do dziennika
    błędów nic nie idzie."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    pismo = katalog / "oswiadczenie_PINB.docx"
    _podglad(katalog).unlink()                       # „Złóż PDF” musi zrobić podgląd sam
    atrapa = pdf.docx_na_pdf

    def konwersja_w_trakcie_popraw(zrodlo, cel=None, *args, **kwargs):
        if Path(zrodlo) == pismo:
            pismo.unlink()                           # „Popraw” w drugiej karcie
            if konwersja == "brak_konwertera":
                raise pdf.BrakKonwertera("Microsoft Word nie zrobił PDF-a: nie można "
                                         "odnaleźć tego pliku.")
            if konwersja == "inny_blad":
                raise RuntimeError("Nie można odnaleźć tego pliku.")
        return atrapa(zrodlo, cel, *args, **kwargs)

    monkeypatch.setattr(pdf, "docx_na_pdf", konwersja_w_trakcie_popraw)
    zgloszone: list = []

    bledy = operaty.zrob_osobne_pdf(katalog, zgloszone.append)

    assert bledy == [] and zgloszone == []
    assert not (katalog / "oswiadczenie_PINB.pdf").exists()


def test_pismo_usuniete_przy_szukaniu_podgladu_nie_dostaje_obietnicy(pinb, monkeypatch):
    """Składanie operatu padło na konwerterze (`bez_konwersji`), a pismo znika dokładnie
    wtedy, gdy „Złóż PDF” szuka jego gotowego podglądu („Popraw” w drugiej karcie zmienia
    rodzaj pracy): obietnica „zrobi się przy następnym Złóż PDF” dotyczyłaby pisma, którego
    już nie ma — a następne „Złóż PDF” nic by o nim nie powiedziało."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    pismo = katalog / "oswiadczenie_PINB.docx"
    _podglad(katalog).unlink()                       # gotowego podglądu pisma nie ma
    prawdziwa = operaty._tresc_podgladu

    def tresc_podgladu(podglad, odcisk):
        pismo.unlink(missing_ok=True)                # „Popraw” w drugiej karcie
        return prawdziwa(podglad, odcisk)

    monkeypatch.setattr(operaty, "_tresc_podgladu", tresc_podgladu)

    assert operaty.zrob_osobne_pdf(katalog, bez_konwersji=True) == []


ODMOWA_WINDOWSA = ("Proces nie może uzyskać dostępu do pliku, ponieważ jest on używany "
                   "przez inny proces")


def test_zapisz_przy_czytanym_podgladzie_pisma_konczy_sie_i_zapisuje_historie(pinb,
                                                                             monkeypatch):
    """„Złóż PDF” bierze gotowy podgląd pisma **bez** blokady podglądów (`_tresc_podgladu`
    czyta plik), a „Popraw” z drugiej karty, które zmienia rodzaj pracy, kasuje ten podgląd.
    Windows nie usuwa pliku, który ktoś ma otwarty (Python otwiera bez FILE_SHARE_DELETE):
    `PermissionError` wywracał trasę na stronę błędu „nic nie zostało skasowane” — **po**
    skasowaniu pisma, a **przed** zapisem historii: w historii zostawał dawny rodzaj pracy,
    na dysku już nowy. Linux usuwa otwarte pliki, więc udajemy Windowsa: `unlink` odmawia,
    dopóki podgląd jest naprawdę otwarty (prawdziwe `open` w podmienionym `read_bytes`)."""
    wpis = _zapisz(pinb)
    _po_podgladach_w_tle()
    katalog = _katalog(pinb, wpis)
    podglad = _podglad(katalog)
    assert podglad.is_file() and not (katalog / "oswiadczenie_PINB.pdf").exists()
    otwarte: set[str] = set()
    otwarty, proba = threading.Event(), threading.Event()
    prawdziwe_czytanie, prawdziwe_usuwanie = Path.read_bytes, Path.unlink

    def read_bytes(sciezka):
        if sciezka == podglad and threading.current_thread().name == "skladanie":
            with open(sciezka, "rb") as plik:
                otwarte.add(str(sciezka))
                try:
                    otwarty.set()
                    proba.wait(10)                 # trzyma plik, dopóki ktoś go nie usuwa
                    return plik.read()
                finally:
                    otwarte.discard(str(sciezka))
        return prawdziwe_czytanie(sciezka)

    def unlink(sciezka, *args, **kwargs):
        if str(sciezka) in otwarte:
            proba.set()
            raise PermissionError(13, ODMOWA_WINDOWSA, str(sciezka))
        return prawdziwe_usuwanie(sciezka, *args, **kwargs)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    monkeypatch.setattr(Path, "unlink", unlink)
    wyniki: dict = {}
    zloz = threading.Thread(target=lambda: wyniki.update(bledy=operaty.zrob_osobne_pdf(katalog)),
                            name="skladanie")
    zloz.start()
    try:
        assert otwarty.wait(10), "„Złóż PDF” nie sięgnęło po gotowy podgląd pisma"
        odpowiedz = pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                              data=_formularz(rodzaj=MAPA), follow_redirects=False)
    finally:
        proba.set()
        zloz.join(10)
    _po_podgladach_w_tle()

    dane = json.loads(db.dokument(wpis["id"])["dane_json"])
    assert odpowiedz.status_code == 303, (odpowiedz.status_code, dane["rodzaj_pracy"])
    assert dane["rodzaj_pracy"] == MAPA
    assert not (katalog / "oswiadczenie_PINB.docx").exists()
    # „Złóż PDF” w tej chwili też nie robi PDF-a pisma, którego już nie ma
    assert not (katalog / "oswiadczenie_PINB.pdf").exists()
    assert wyniki.get("bledy") == []


@pytest.mark.parametrize("pismo", [True, False], ids=["podglad_pisma", "podglad_kafelka"])
def test_usun_dokumenty_programu_nie_rzuca_przy_podgladzie_nie_do_usuniecia(srodowisko,
                                                                           monkeypatch, pismo):
    """`usun_dokumenty_programu` zwraca to, czego nie usunęła — a nie wywraca trasy.
    Podgląd, którego Windows nie da usunąć (czyta go „Złóż PDF”, miniatura albo
    sklejanie), zostaje: podgląd pisma bierze się tylko z odciskiem obecnej treści, a podgląd
    kafelka — tylko nowszy od dokumentu, więc nikomu nie zaszkodzi."""
    katalog, _ = operaty.zaloz("001/2026", "GK.1", "spis_tresci_wzor", {})
    nazwa = "oswiadczenie_PINB.docx" if pismo else "sprawozdanie.docx"
    (katalog / nazwa).write_bytes(b"docx")
    if pismo:
        monkeypatch.setattr(operaty, "poza_operatem", lambda: {
            "oswiadczenie_pinb.docx": ("oswiadczenie_PINB.docx", "oswiadczenie_PINB.pdf")})
        podglad = operaty._podglad_pisma(katalog / nazwa)
    else:
        podglad = operaty.PODGLADY / katalog.name / "sprawozdanie.pdf"
    podglad.parent.mkdir(parents=True, exist_ok=True)
    podglad.write_bytes(b"%PDF-1.4")
    prawdziwe_usuwanie = Path.unlink

    def unlink(sciezka, *args, **kwargs):           # podgląd trzymany przez czytający wątek
        if sciezka == podglad:
            raise PermissionError(13, ODMOWA_WINDOWSA, str(sciezka))
        return prawdziwe_usuwanie(sciezka, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", unlink)

    assert operaty.usun_dokumenty_programu(katalog, {nazwa}) == []
    assert not (katalog / nazwa).exists()


def test_pismo_otwarte_w_wordzie_przy_zmianie_rodzaju_pracy(pinb, monkeypatch):
    """Pismo otwarte w Wordzie nie da się usunąć. Komunikat mówi, co z nim będzie —
    a nie, że „wejdzie do złożonego PDF-a”, bo do operatu pismo nie wchodzi nigdy."""
    wpis = _zapisz(pinb)
    katalog = _katalog(pinb, wpis)
    prawdziwe_usuwanie = Path.unlink

    def jak_windows(sciezka, *args, **kwargs):
        if sciezka.name == "oswiadczenie_PINB.docx":
            raise PermissionError(13, "Proces nie może uzyskać dostępu do pliku", str(sciezka))
        return prawdziwe_usuwanie(sciezka, *args, **kwargs)

    with monkeypatch.context() as podmiana:
        podmiana.setattr(Path, "unlink", jak_windows)
        odpowiedz = pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                              data=_formularz(rodzaj=MAPA), follow_redirects=False)

    adres = unquote(odpowiedz.headers["location"])
    assert (katalog / "oswiadczenie_PINB.docx").exists()
    assert "„oswiadczenie_PINB.docx”" in adres and "Zamknij je" in adres
    assert "wejdzie do złożonego PDF-a" not in adres
    assert "osobny PDF" in adres


def test_pdf_bez_dokumentu_programu_zostaje(pinb):
    """PDF o tej nazwie, którego program nie zrobił (np. pismo zrobione dawniej ręcznie
    i odłożone do katalogu), zostaje — kasujemy osobny PDF tylko razem z dokumentem."""
    wpis = _zapisz(pinb, rodzaj=MAPA)
    reczny = _katalog(pinb, wpis) / "oswiadczenie_PINB.pdf"
    reczny.write_bytes(b"%PDF-1.4 reczny")

    _zapisz(pinb, edytuj=wpis["id"], rodzaj=MAPA)

    assert reczny.read_bytes() == b"%PDF-1.4 reczny"


def test_podglad_w_tle_obejmuje_oswiadczenie(pinb):
    """PDF pisma bierze się przy „Złóż PDF” z podglądu — robionego w tle po „Zapisz”,
    w tej samej sesji Worda co reszta dokumentów."""
    wpis = _zapisz(pinb)

    operaty.przygotuj_podglady(_katalog(pinb, wpis))

    assert _podglad(_katalog(pinb, wpis)).is_file()


# --- formularz -----------------------------------------------------------------

def test_karta_pinb_jest_na_dole_i_wlacza_ja_rodzaj_pracy(pinb):
    strona = pinb.get("/nowy/spis_tresci_wzor").text

    karty = re.findall(r"<legend>([^<]+)</legend>", strona)
    assert karty[-1] == "Oświadczenie do PINB", karty
    karta = strona.split("<legend>Oświadczenie do PINB</legend>")[1].split("</fieldset>")[0]
    wlacznik = f'data-aktywne-gdy="rodzaj_pracy:{INWENTARYZACJA}"'
    for klucz in ("pinb_data", "pinb_adresat", "pinb_zamierzenie", "pinb_sygnatura",
                  "pinb_data_wydania", "pinb_wydana_przez", "pinb_zgodnosc"):
        assert f'name="pole__{klucz}"' in karta, klucz
    assert karta.count(wlacznik) == 7
    assert re.search(r'name="pole__pinb_zgodnosc" value="zgodnie"\s+checked', karta)
    assert 'value="niezgodnie"\n' in karta or re.search(r'value="niezgodnie"\s+>', karta)
    assert "Budynek mieszkalny jednorodzinny</textarea>" in karta


def test_formularz_po_bledzie_ma_wartosci_startowe_wylaczonej_karty(pinb):
    """Brat zaczyna operat od innego rodzaju pracy, zapomina o numerze roboty i dopiero
    w formularzu po błędzie przełącza rodzaj na inwentaryzację. Karta PINB była wtedy
    wyłączona, więc nie przyszła — i wracała bez dzisiejszej daty i bez „Budynek
    mieszkalny jednorodzinny”, choć świeży formularz ma je od razu."""
    strona = pinb.post("/generuj/spis_tresci_wzor",
                       data=_formularz(rodzaj="Sporządzenie mapy do celów projektowych",
                                       nr_roboty="")).text

    assert "Uzupełnij wymagane pola" in strona
    karta = strona.split("<legend>Oświadczenie do PINB</legend>")[1].split("</fieldset>")[0]
    assert re.search(r'name="pole__pinb_data"[^>]*value="' + date.today().isoformat() + '"',
                     karta)
    assert "Budynek mieszkalny jednorodzinny</textarea>" in karta
    assert re.search(r'name="pole__pinb_zgodnosc" value="zgodnie"\s+checked', karta)


def _ze_starej_karty(**pola) -> dict[str, str]:
    """Formularz otwarty w przeglądarce jeszcze przed aktualizacją, która przywiozła kartę
    PINB: rodzaj pracy „inwentaryzacja” był na liście od dawna, ale pól karty — ani ulicy
    i numerów w „Położeniu” — ten formularz nie miał, więc nic z nich nie przychodzi."""
    dane = _formularz(rodzaj=MAPA, **pola)
    dane["pole__rodzaj_pracy"] = INWENTARYZACJA
    for klucz in ("ulica", "nr_budynku", "nr_lokalu"):
        dane.pop(f"pole__{klucz}")
    return dane


def test_formularz_sprzed_aktualizacji_nie_robi_pustego_pisma(pinb):
    """Pismo z karty, której formularz nie miał, wychodziło bez adresata, daty i decyzji
    — gotowe do wysłania, bez słowa ostrzeżenia. Operat powstaje, pismo nie, a strona
    mówi, co zrobić."""
    odpowiedz = pinb.post("/generuj/spis_tresci_wzor", data=_ze_starej_karty(),
                          follow_redirects=False)

    assert odpowiedz.status_code == 303
    wpis = db.dokumenty()[0]
    katalog = _katalog(pinb, wpis)
    assert (katalog / "spis_tresci.docx").is_file()
    assert not (katalog / "oswiadczenie_PINB.docx").exists()
    adres = unquote(odpowiedz.headers["location"])
    assert "„Oświadczenie do PINB” nie powstał" in adres and "przed aktualizacją" in adres
    assert "Popraw" in adres


def test_poprawka_z_formularza_sprzed_aktualizacji_zostawia_pismo_i_dane_karty(pinb):
    """To samo przy „Popraw”: pismo z poprzedniego zapisu zostaje na dysku (nie było czym
    go zastąpić), a dane karty przy operacie — jak dane karty wyłączonej."""
    wpis = _zapisz(pinb, pinb_sygnatura="AB.123.2026", pinb_zgodnosc="niezgodnie")
    pismo = _katalog(pinb, wpis) / "oswiadczenie_PINB.docx"
    przed = _czlony(pismo)

    odpowiedz = pinb.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                          data=_ze_starej_karty(), follow_redirects=False)

    assert "przed aktualizacją" in unquote(odpowiedz.headers["location"])
    assert _czlony(pismo) == przed
    zapisane = json.loads(db.dokument(wpis["id"])["dane_json"])
    assert zapisane["pinb_sygnatura"] == "AB.123.2026"
    assert zapisane["pinb_data"] == "2026-11-30"
    # pole wyboru — jego brak sam nic nie mówi, ale karta przyszła bez niczego
    assert zapisane["pinb_zgodnosc"] == "niezgodnie"
    # nowe pola „Położenia” — tego formularz też nie miał
    assert (zapisane["ulica"], zapisane["nr_budynku"]) == ("Przykładowa", "12A")


def test_formularz_sprzed_aktualizacji_po_bledzie_ma_karte_z_wartosciami_startowymi(pinb):
    """Po błędzie formularz wraca już w nowej postaci, z kartą — i ma ją dostać taką, jak
    świeży formularz: z dzisiejszą datą i standardowym rodzajem zamierzenia."""
    strona = pinb.post("/generuj/spis_tresci_wzor", data=_ze_starej_karty(nr_roboty="")).text

    assert "Uzupełnij wymagane pola" in strona
    karta = strona.split("<legend>Oświadczenie do PINB</legend>")[1].split("</fieldset>")[0]
    assert re.search(r'name="pole__pinb_data"[^>]*value="' + date.today().isoformat() + '"',
                     karta)
    assert "Budynek mieszkalny jednorodzinny</textarea>" in karta
    assert re.search(r'name="pole__pinb_zgodnosc" value="zgodnie"\s+checked', karta)


def test_pusta_karta_z_nowego_formularza_robi_pismo(pinb):
    """Granica strażnika: karta, którą formularz miał, przychodzi zawsze — także pusta.
    Z niej pismo powstaje jak dotąd (brat uzupełni je po zapisie)."""
    puste = {klucz: "" for klucz in ("pinb_data", "pinb_adresat", "pinb_zamierzenie",
                                     "pinb_sygnatura", "pinb_data_wydania",
                                     "pinb_wydana_przez")}

    wpis = _zapisz(pinb, **puste)

    assert (_katalog(pinb, wpis) / "oswiadczenie_PINB.docx").is_file()


def _dwa_inspektoraty(klient, monkeypatch) -> tuple[str, str]:
    """Lista z dwoma urzędami (Tychy, Pszczyna) i TERYT obu powiatów. Zwraca teksty
    adresatów, jakie formularz wstawia w pole: (Tychy, Pszczyna)."""
    from app import inspektoraty
    tychy = {"klucz": "t", "regon": "t", "nazwa": "Powiatowy Inspektorat Nadzoru Budowlanego "
             "w Tychach", "ulica": "ul. Przykładowa 1", "kod": "43-100", "miejscowosc": "Tychy",
             "wojewodztwo": "24", "powiaty": ["2477"], "obszar": "miasto Tychy"}
    pszczyna = dict(tychy, klucz="p", regon="p", nazwa="Powiatowy Inspektorat Nadzoru "
                    "Budowlanego w Pszczynie", kod="43-200", miejscowosc="Pszczyna",
                    powiaty=["2410"], obszar="powiat pszczyński")
    inspektoraty._zapisz([tychy, pszczyna], "2026-11-27", "program")
    jednostki = {"24": "śląskie", "2477": "Tychy", "247701_1": "Tychy", "2410": "pszczyński",
                 "241005_4": "Pszczyna"}
    monkeypatch.setattr(generator.teryt, "jednostka",
                        lambda i: {"id": i, "nazwa": jednostki[i]} if i in jednostki else None)
    monkeypatch.setattr(generator.teryt, "obreb",
                        lambda i: {"id": i, "nazwa": "obręb"} if i.endswith(".0001") else None)
    return inspektoraty.adresat(tychy), inspektoraty.adresat(pszczyna)


PSZCZYNA = dict(polozenie__powiat="2410", polozenie__gmina="241005_4",
                polozenie__obreb="241005_4.0001")


def _wstawione(tekst: str) -> dict[str, str]:
    """Ukryte pole skryptu adresata: co skrypt sam wstawił do pola (podpowiedź dla powiatu
    działki). Leży poza wyszarzaną kartą, więc przeglądarka wysyła je zawsze — z „\r\n”."""
    return {"wstawione__pinb_adresat": tekst.replace("\n", "\r\n")}


@pytest.mark.parametrize("zapisany_powiat", [True, False], ids=["z_powiatem", "bez_powiatu"])
def test_podpowiedz_adresata_dawnego_powiatu_nie_zostaje_w_wylaczonej_karcie(
        pinb, monkeypatch, zapisany_powiat):
    """Brat zmienia przy „Popraw” rodzaj pracy (karta PINB szarzeje) i powiat działki.
    Skrypt formularza podmienia wtedy podpowiedzianego adresata także w wyszarzonej karcie,
    ale wyłączonego pola przeglądarka nie wysyła — zapis zachowywał więc urząd dawnego
    powiatu, a przy następnym „Popraw” ten uchodził za wybrany świadomie i zostawał
    w piśmie. Podpowiedź dawnego powiatu znika: puste pole formularz wypełni sam.

    Co pole pokazuje, mówi ukryte pole z tekstem wstawionym przez skrypt. Serwer zgadywał
    to dotąd z powiatu zapisanego przy operacie — a operat zapisany bez powiatu (samo
    województwo) nie miał z czego, i urząd z Tychów zostawał dla działki w Pszczynie."""
    tychy, pszczyna = _dwa_inspektoraty(pinb, monkeypatch)
    polozenie = {} if zapisany_powiat else dict(polozenie__powiat="", polozenie__gmina="",
                                                polozenie__obreb="")
    wpis = _zapisz(pinb, pinb_adresat=tychy.replace("\n", "\r\n"), **polozenie)

    _zapisz(pinb, edytuj=wpis["id"], rodzaj=MAPA, dodatkowe=_wstawione(pszczyna), **PSZCZYNA)

    zapisane = json.loads(db.dokument(wpis["id"])["dane_json"])
    assert zapisane["polozenie"]["powiat"] == "2410"
    assert not zapisane.get("pinb_adresat")
    strona = pinb.get(f"/nowy/spis_tresci_wzor?edytuj={wpis['id']}").text
    assert re.search(r'name="pole__pinb_adresat"[^>]*>\s*</textarea>', strona)


@pytest.mark.parametrize("zmiana", ["adresat_wpisany", "ten_sam_powiat", "bez_skryptu"])
def test_adresat_w_wylaczonej_karcie_zostaje(pinb, monkeypatch, zmiana):
    """Znika wyłącznie podpowiedź dawnego powiatu. Adresat wpisany albo poprawiony ręcznie
    zostaje także po zmianie powiatu (skrypt nic w pole nie wstawił — ukryte pole puste),
    a podpowiedź zostaje, dopóki powiat się nie zmienił (skrypt wstawił dokładnie ją).
    Bez ukrytego pola serwer nie wie, co pole pokazuje — zostawia zapisane."""
    tychy, _ = _dwa_inspektoraty(pinb, monkeypatch)
    adresat = tychy + "\nul. Inna 5" if zmiana == "adresat_wpisany" else tychy
    wpis = _zapisz(pinb, pinb_adresat=adresat)

    polozenie = PSZCZYNA if zmiana != "ten_sam_powiat" else {}
    ukryte = {"adresat_wpisany": _wstawione(""), "ten_sam_powiat": _wstawione(tychy),
              "bez_skryptu": {}}[zmiana]
    _zapisz(pinb, edytuj=wpis["id"], rodzaj=MAPA, dodatkowe=ukryte, **polozenie)

    assert json.loads(db.dokument(wpis["id"])["dane_json"])["pinb_adresat"] == adresat


def test_stary_proces_pokazuje_karte_pinb_bez_list(pinb, monkeypatch):
    """Brat klika skrót drugi raz przy działającym programie: aktualizacja podmienia
    szablony stron i formatki, a stary proces zostaje w pamięci (pułapka 33). Formularz
    z prawdziwą kartą PINB ma przyjść cały — bez list, których ten proces nie zna,
    i bez odsyłania do Ustawień, w których u niego tej sekcji nie ma. Ustawienia nie
    mogą pokazać formularza „Dodaj rodzaj”: wysłany do starego procesu kończyłby się
    stroną „nie ma takiej strony”."""
    from test_wyglad import cala_strona, udawaj_stary_proces

    wpis = _zapisz(pinb)
    udawaj_stary_proces(monkeypatch)

    for adres in ("/nowy/spis_tresci_wzor", f"/nowy/spis_tresci_wzor?edytuj={wpis['id']}"):
        strona = pinb.get(adres).text
        assert cala_strona(strona), adres
        karta = strona.split("<legend>Oświadczenie do PINB</legend>")[1].split("</fieldset>")[0]
        assert 'name="pole__pinb_adresat"' in karta and 'name="pole__pinb_zgodnosc"' in karta
        assert karta.count("po ponownym uruchomieniu") == 2, "adresat i rodzaj zamierzenia"
        # stary proces zapisze dane karty, ale pisma nie zrobi — „wpisz ręcznie” przy
        # adresacie sugerowało, że to wystarczy
        assert len(re.findall(r"pismo powstanie przy\s+najbliższym", karta)) == 1
        assert karta.count("Do tego czasu wpisz ręcznie") == 1, "zostaje przy rodzaju zamierzenia"
        assert "/ustawienia#inspektoraty" not in karta and "/ustawienia#zamierzenia" not in karta
    ustawienia = pinb.get("/ustawienia").text
    assert cala_strona(ustawienia)
    assert 'action="/ustawienia/zamierzenia"' not in ustawienia
    assert "Ustawienia oświadczenia pojawią się po ponownym uruchomieniu" in ustawienia
    assert cala_strona(pinb.get(f"/scal/{wpis['katalog']}").text)


def test_nowy_proces_nie_mowi_o_ponownym_uruchomieniu(pinb):
    strona = pinb.get("/nowy/spis_tresci_wzor").text
    ustawienia = pinb.get("/ustawienia").text

    assert "po ponownym uruchomieniu" not in strona
    assert "po ponownym uruchomieniu" not in ustawienia
    assert 'action="/ustawienia/zamierzenia"' in ustawienia


def test_rodzaj_pracy_mowi_ze_wlacza_karte(pinb):
    """Karta na samym dole jest szara, dopóki rodzaj pracy jej nie włączy — podpowiedź
    pod listą mówi, który. Lista wyboru dotąd gubiła podpowiedzi z `.json` po cichu."""
    strona = pinb.get("/nowy/spis_tresci_wzor").text

    pole = strona.split('<select id="p_rodzaj_pracy"')[1].split("</div>")[0]
    assert ('<p class="podpowiedz">Geodezyjna inwentaryzacja powykonawcza włącza kartę '
            '„Oświadczenie do PINB” na dole formularza.</p>') in pole


def test_ulica_i_numery_sa_w_polozeniu(pinb):
    strona = pinb.get("/nowy/spis_tresci_wzor").text
    polozenie = strona.split("<legend>Położenie</legend>")[1].split("</fieldset>")[0]

    for klucz in ("ulica", "nr_budynku", "nr_lokalu"):
        assert f'name="pole__{klucz}"' in polozenie, klucz


def test_wlacznik_karty_i_dokumentu_trafia_w_opcje_rodzaju_pracy():
    """Tekst opcji siedzi w `.json` trzy razy: na liście, w `aktywne_gdy` i w mapowaniu
    dokumentu. Poprawka literówki w jednym miejscu wyłączyłaby po cichu kartę albo pismo."""
    opis = json.loads((KORZEN / "szablony" / "spis_tresci_wzor.json").read_text(encoding="utf-8"))
    pola = {p["klucz"]: p for p in opis["pola"]}
    rodzaj = pola["rodzaj_pracy"]

    assert set(rodzaj["dokumenty"]) <= set(rodzaj["opcje"])
    for identyfikator in rodzaj["dokumenty"].values():
        assert (KORZEN / "szablony" / f"{identyfikator}.docx").is_file()
    wlaczane = [p for p in opis["pola"] if p.get("aktywne_gdy", "").startswith("rodzaj_pracy:")]
    assert wlaczane
    for pole in wlaczane:
        assert pole["aktywne_gdy"].partition(":")[2] in rodzaj["opcje"], pole["klucz"]
    # słowa w znacznikach formatki muszą być dokładnie opcjami radia — inaczej żadne
    # nie trafi i pismo wyjdzie bez skreślenia
    xml = zipfile.ZipFile(KORZEN / "szablony" / "oswiadczenie_PINB_wzor.docx").read(
        "word/document.xml").decode("utf-8")
    porownania = set(re.findall(r"pinb_zgodnosc == &apos;([^&]+)&apos;|pinb_zgodnosc == '([^']+)'", xml))
    assert {a or b for a, b in porownania} == set(pola["pinb_zgodnosc"]["opcje"])


def test_pole_aktywne_czyta_liste_wyboru_jak_przegladarka():
    pola = [szablony.Pole(klucz="rodzaj", etykieta="Rodzaj", typ="select",
                          opcje=["a", "b: z dwukropkiem"]),
            szablony.Pole(klucz="karta", etykieta="Karta", aktywne_gdy="rodzaj:a"),
            szablony.Pole(klucz="druga", etykieta="Druga", aktywne_gdy="rodzaj:b: z dwukropkiem"),
            szablony.Pole(klucz="dowolna", etykieta="Dowolna", aktywne_gdy="rodzaj"),
            szablony.Pole(klucz="lancuch", etykieta="Łańcuch", typ="checkbox",
                          aktywne_gdy="rodzaj:a"),
            szablony.Pole(klucz="dalej", etykieta="Dalej", aktywne_gdy="lancuch")]
    szablon = szablony.Szablon(id="x", plik=None, nazwa="x", pola=pola)
    aktywne = lambda klucz, dane: main._pole_aktywne(  # noqa: E731
        szablon, next(p for p in pola if p.klucz == klucz), dane)

    assert aktywne("karta", {"rodzaj": "a"})
    assert not aktywne("karta", {"rodzaj": "b: z dwukropkiem"})
    assert aktywne("druga", {"rodzaj": "b: z dwukropkiem"})       # pierwszy dwukropek dzieli
    assert not aktywne("karta", {})
    assert aktywne("dowolna", {"rodzaj": "a"}) and not aktywne("dowolna", {"rodzaj": ""})
    assert aktywne("dalej", {"rodzaj": "a", "lancuch": True})
    assert not aktywne("dalej", {"rodzaj": "b: z dwukropkiem", "lancuch": True})


def test_strona_operatu_pokazuje_karte_tylko_przy_inwentaryzacji(pinb):
    wpis = _zapisz(pinb)
    assert "Oświadczenie do PINB" in pinb.get(f"/dokument/{wpis['id']}").text

    _zapisz(pinb, edytuj=wpis["id"], rodzaj=MAPA)

    strona = pinb.get(f"/dokument/{wpis['id']}").text
    assert "Grota-Roweckiego" not in strona, "dane wyłączonej karty nie są w dokumentach"


# --- gotowe rodzaje zamierzeń ----------------------------------------------------

def test_wzorcowy_rodzaj_zamierzenia_zasiewa_sie_raz(pinb):
    assert opisy.zasiej_zamierzenia() == 1
    assert [w["tekst"] for w in db.zamierzenia()] == ["Budynek mieszkalny jednorodzinny"]
    db.usun_zamierzenie(db.zamierzenia()[0]["id"])

    assert opisy.zasiej_zamierzenia() == 0
    assert db.zamierzenia() == [], "skasowany przez brata nie może wracać"


def test_rodzaje_zamierzen_w_ustawieniach_i_w_formularzu(pinb):
    pinb.post("/ustawienia/zamierzenia", data={"tekst": "  Budynek   gospodarczy "})
    pinb.post("/ustawienia/zamierzenia", data={"tekst": "Budynek gospodarczy"})
    pinb.post("/ustawienia/zamierzenia", data={"tekst": "   "})

    assert [w["tekst"] for w in db.zamierzenia()] == ["Budynek gospodarczy"]
    assert "Budynek gospodarczy" in pinb.get("/ustawienia").text
    formularz = pinb.get("/nowy/spis_tresci_wzor").text
    lista = formularz.split('id="b_pinb_zamierzenie"')[1].split("</select>")[0]
    assert ">Budynek gospodarczy</option>" in lista

    pinb.post("/ustawienia/zamierzenia/usun", data={"zamierzenie": str(db.zamierzenia()[0]["id"])})
    assert db.zamierzenia() == []
    assert "/ustawienia#zamierzenia" in pinb.get("/nowy/spis_tresci_wzor").text


def test_oswiadczenie_liczy_sie_jako_dokument(pinb):
    from app import statystyki

    _zapisz(pinb)

    assert statystyki.podsumowanie()[statystyki.DOKUMENT] == 2       # spis treści + pismo


# --- formatka ------------------------------------------------------------------

SKRYPT = KORZEN / "narzedzia" / "utworz_oswiadczenie_pinb.py"


def test_skrypt_nie_nadpisuje_formatki_bez_nadpisz(tmp_path):
    """Poprawki brata idą potem w Wordzie, w gotowym pliku — ponowne uruchomienie skryptu
    nie może ich po cichu zjeść."""
    cel = tmp_path / "oswiadczenie_PINB_wzor.docx"
    cel.write_bytes(b"poprawiona w Wordzie")

    wynik = subprocess.run([sys.executable, str(SKRYPT), "--cel", str(cel)],
                           capture_output=True, text=True, encoding="utf-8")

    assert wynik.returncode != 0 and "--nadpisz" in wynik.stderr
    assert cel.read_bytes() == b"poprawiona w Wordzie"


@BEZ_CZCIONKI
def test_skrypt_buduje_formatke_ktora_word_otworzy(tmp_path):
    """Formatkę składa skrypt (tabela z krawędziami, scalenia, skreślenia) — a LibreOffice
    zrobi PDF także z pliku, którego Word nie otworzy (pułapka 12d)."""
    sys.path.insert(0, str(KORZEN / "narzedzia"))
    import utworz_oswiadczenie_pinb as budowa

    cel = tmp_path / "oswiadczenie_PINB_wzor.docx"
    budowa.zbuduj(cel)

    assert kolejnosc_schematu(cel) == []
    assert ujw._sprawdz_kolejnosc(Document(cel)) == []
    assert _znaczniki(cel) == _znaczniki(KORZEN / "szablony" / cel.name)


def _znaczniki(plik: Path) -> set[str]:
    xml = zipfile.ZipFile(plik).read("word/document.xml").decode("utf-8")
    tekst = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", xml))
    return set(re.findall(r"\{[{%].*?[%}]\}", tekst))
