"""Katalog operatu: jeden folder na jedną robotę.

Każde wygenerowanie dokumentu zakłada w `wyniki/` katalog nazwany **numerem operatu**
i wkłada do niego `spis_tresci.docx`. Brat dorzuca tam potem swoje pliki — mapy, szkice,
skany, wykaz współrzędnych z C-Geo — a na końcu wszystko skleja się w jeden PDF.

**Nazwa scalonego PDF-a musi być dokładnie taka jak numer roboty (KERG)** — tego wymagają
przepisy, więc nie przepuszczamy jej przez `bezpieczna_nazwa`, która gubi polskie znaki.
Podmieniamy wyłącznie znaki, których Windows w nazwie pliku nie przyjmie, i mówimy
o tym głośno, gdy do tego dojdzie.

W katalogu leżą dwa pliki opisujące robotę:

* `operat.json` — źródło prawdy dla programu (numer roboty, numer operatu, data, dane
  z formularza). Dzięki niemu katalog jest samowystarczalny: przeżyje skopiowanie na inny
  dysk i utratę bazy przy reinstalacji,
* pusty plik o nazwie numeru roboty — wyłącznie po to, żeby brat widział numer w Eksploratorze
  bez otwierania czegokolwiek. Nie ma rozszerzenia, więc nigdy nie wejdzie do sklejania.
"""
from __future__ import annotations

import errno
import hashlib
import io
import json
import math
import os
import re
import shutil
import threading
import time
import zipfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import pdf, szablony
from .config import DANE, WYNIKI

PLIK_OPISU = "operat.json"
SPIS_TRESCI = "spis_tresci.docx"      # ten plik zawsze idzie pierwszy przy sklejaniu
SUFIKS_WZORU = "_wzor"

ROZSZERZENIA_PDF = {".pdf"}
ROZSZERZENIA_WORD = {".docx", ".doc", ".rtf", ".odt"}
ROZSZERZENIA_DO_SCALENIA = ROZSZERZENIA_PDF | ROZSZERZENIA_WORD

# Windows nie przyjmie tych znaków w nazwie pliku ani katalogu.
ZNAKI_ZAKAZANE = r'<>:"/\|?*'

# Pliki Worda z katalogu operatu zamieniamy na PDF poza katalogiem — inaczej powstały
# PDF zostałby przy następnym sklejaniu policzony drugi raz, obok swojego .docx.
PODGLADY = DANE / "podglad"

# Pilnuje, żeby ten sam plik nie był konwertowany kilka razy naraz.
_BLOKADA_PODGLADU = threading.Lock()

# Jeden zapis `operat.json` naraz. Plik zmieniają trasy, które chodzą w różnych wątkach:
# „Zapisz” (`zaloz`, `oznacz_wpis`, `ustaw_numer`, `usun_stary_wynik`), „Złóż PDF”
# (`zapisz_uklad`, `zapamietaj_osobny`) i opis operatu (`zapisz_notatke`). Każda czyta
# plik, zmienia go i zapisuje w całości, więc bez blokady zapis, który skończył się
# później, kasował zmianę drugiego — „Złóż PDF” w jednej karcie potrafiło cofnąć w opisie
# dane i numer, które „Popraw” w drugiej właśnie zapisało. Pod nią idzie też **odczyt**
# (`opis`): zapis najpierw obcina plik, a dopiero potem go pisze. RLock, bo piszący
# czytają pod nią przez `opis`, a pomocniki wołają się nawzajem. Pod nią nie bierze się
# żadnej innej blokady, więc z `_BLOKADA_PODGLADU` nie ma jak się zakleszczyć.
_BLOKADA_OPISU = threading.RLock()

# Tyle zapis dokumentu czeka na podgląd, który trzyma jego plik (`zapisz_dokument`).
# Zwykły podgląd kompletu to kilka–kilkanaście sekund; dłużej trzyma tylko Word
# zawieszony na oknie — a na niego czekać do limitu strażnika (minuty) nie ma sensu.
CZEKAJ_NA_PODGLAD = 60


class PlikWPodgladzie(PermissionError):
    """Dokumentu nie da się zapisać, bo trzyma go podgląd robiony w tle — nie Word brata."""


def nazwa_bezpieczna(tekst: str, zapas: str = "operat") -> tuple[str, bool]:
    """Zwraca (nazwa, czy_podmieniono). Zostawia polskie znaki — zmienia tylko zakazane."""
    oczyszczona = "".join("-" if z in ZNAKI_ZAKAZANE or ord(z) < 32 else z for z in tekst)
    oczyszczona = oczyszczona.strip().rstrip(". ")      # Windows nie lubi kropki na końcu
    return (oczyszczona or zapas), oczyszczona != tekst.strip()


class KatalogZajety(Exception):
    """Nowy operat miałby wejść do katalogu, w którym leży już inny operat."""

    def __init__(self, katalog: Path):
        super().__init__(f"Katalog {katalog.name} należy już do innego operatu")
        self.katalog = katalog


# --- zakładanie i opis -------------------------------------------------------

def nazwa_katalogu(nr_operatu: str) -> str:
    """'001/2026' -> '001.2026'.

    Numer operatu zostaje z ukośnikiem — tak wygląda w dokumencie i tak go czyta ośrodek.
    Katalog dostaje w tym miejscu kropkę, bo Windows ukośnika w nazwie folderu nie przyjmie,
    a myślnik czytało się gorzej niż kropka.
    """
    return nazwa_bezpieczna(nr_operatu.replace("/", "."))[0]


def katalog_operatu(nr_operatu: str) -> Path:
    return WYNIKI / nazwa_katalogu(nr_operatu)


def zaloz(nr_operatu: str, nr_roboty: str, szablon: str, dane: dict[str, Any],
          poprzedni_numer_roboty: str = "", nowy: bool = False,
          wpis: int | None = None) -> tuple[Path, list[str]]:
    """Tworzy albo odświeża katalog operatu z opisem.

    Zwraca (katalog, ostrzeżenia dla użytkownika). Wołane też przy poprawianiu operatu —
    wtedy katalog już istnieje i tylko nadpisujemy `operat.json`.

    `nowy=True` (nowy operat, nie poprawka) to ostatnia zapora: katalog, w którym leży
    już `operat.json`, należy do innego operatu, więc zamiast wejść do niego i nadpisać
    mu opis i dokumenty, rzucamy `KatalogZajety`. Licznik takich numerów nie wydaje
    (`generator.najwyzszy_znany_numer`), a numer wpisany z ręki sprawdza strażnik
    w `main.generuj` — zapora jest na to, czego żadne z nich nie przewidziało.
    Katalog bez `operat.json` (założony przez brata z góry, z mapami na nową robotę)
    operatem nie jest i nowy operat do niego wchodzi, jak dotąd.

    `wpis` = numer wpisu w historii, do którego należy katalog (przy poprawianiu) — patrz
    `oznacz_wpis`. Zapisujemy go już tutaj, przed dokumentem: własność sprawdza się przed
    poprawką, więc nieudany zapis nie może jej przerzucić na inny wpis.
    """
    # Ukośnik w nazwie katalogu zamieniamy na kropkę po cichu — to norma, a nie usterka
    # warta straszenia użytkownika.
    ostrzezenia: list[str] = []
    nazwa = nazwa_katalogu(nr_operatu)
    katalog = WYNIKI / nazwa
    if nowy and (katalog / PLIK_OPISU).exists():
        raise KatalogZajety(katalog)
    katalog.mkdir(parents=True, exist_ok=True)

    with _BLOKADA_OPISU:
        poprzedni = opis(katalog)          # przy poprawianiu operatu plik już tu jest
        nowy_opis = {
            "nr_operatu": nr_operatu,
            "nr_roboty": nr_roboty,
            "szablon": szablon,
            "utworzono": datetime.now().isoformat(timespec="seconds"),
            "dane": dane,
        }
        # Układ kafelków zostaje: poprawianie operatu przepisuje ten plik od nowa, a brat
        # ustawiał kolejność i obroty myszą — skasowanie tego przy literówce w formularzu
        # byłoby dla niego niezrozumiałe.
        if poprzedni.get("uklad"):
            nowy_opis["uklad"] = poprzedni["uklad"]
        # Notatka („Opis” w interfejsie) z tego samego powodu. Wpisuje ją `zapisz_notatke`
        # zaraz po wygenerowaniu, więc świadomą zmianę i tak zobaczymy — przenosimy ją tutaj
        # po to, żeby żadne inne wywołanie `zaloz` nie skasowało jej po cichu.
        if poprzedni.get("notatka"):
            nowy_opis["notatka"] = poprzedni["notatka"]
        if wpis is not None or poprzedni.get("wpis") is not None:
            nowy_opis["wpis"] = wpis if wpis is not None else poprzedni["wpis"]
        # Skróty osobnych PDF-ów pism (`zapamietaj_osobny`): bez nich PDF pisma zrobiony
        # przez program przestawałby być rozpoznawany jako nasz i zmiana rodzaju pracy
        # zostawiałaby go w katalogu.
        if isinstance(poprzedni.get(OSOBNE_PDF), dict) and poprzedni[OSOBNE_PDF]:
            nowy_opis[OSOBNE_PDF] = poprzedni[OSOBNE_PDF]
        # Nazwy złożonych PDF-ów też: po nich `pliki()` poznaje, że to wynik składania,
        # a nie plik brata — zgubione, zrobiłyby ze starego operatu kafelek.
        zlozone = _zlozone(poprzedni)
        # Przy poprawianiu numer roboty mógł się zmienić, a razem z nim nazwa złożonego
        # PDF-a. Stary plik zostawał wtedy w katalogu jako zwykły kafelek, włączony jak każdy
        # — i cały operat wchodził do nowego PDF-a. Tutaj tylko go zapisujemy w `zlozone`
        # (to już wystarcza, żeby nie był kafelkiem); usuwa go `usun_stary_wynik` dopiero
        # **po udanym** zapisie dokumentu — kasowany tu znikał także wtedy, gdy poprawka
        # padła (spis treści otwarty w Wordzie), a wiadomość o tym przepadała razem z nią.
        # `zlozone` tylko **ukrywa** kafelki; nic z tej listy nie jest kasowane.
        stary_wynik = (_nazwa_wyniku(str(poprzedni.get("nr_roboty") or ""), katalog)
                       if poprzedni else "")
        if (stary_wynik and stary_wynik.lower() != _nazwa_wyniku(nr_roboty, katalog).lower()
                and (katalog / stary_wynik).is_file() and stary_wynik not in zlozone):
            zlozone.append(stary_wynik)
        if zlozone:
            nowy_opis["zlozone"] = zlozone
        (katalog / PLIK_OPISU).write_text(json.dumps(nowy_opis, ensure_ascii=False, indent=2),
                                          encoding="utf-8")

    # Przy poprawianiu operatu numer roboty mógł się zmienić — stary pusty znacznik
    # trzeba sprzątnąć, żeby w katalogu nie leżały dwa numery naraz.
    if poprzedni_numer_roboty and poprzedni_numer_roboty != nr_roboty:
        stary = katalog / nazwa_bezpieczna(poprzedni_numer_roboty, zapas="")[0]
        # Kasujemy tylko wtedy, gdy plik jest pusty — czyli jest naszym znacznikiem.
        # Sprawdzanie rozszerzenia nic tu nie daje: numer roboty ma kropki, więc
        # „GK.6640.123.2026” wygląda dla Pythona jak plik z rozszerzeniem „.2026”.
        if stary.name and stary.is_file() and stary.stat().st_size == 0:
            stary.unlink(missing_ok=True)

    if nr_roboty:
        znacznik, podmieniono = nazwa_bezpieczna(nr_roboty, zapas="")
        if podmieniono:
            ostrzezenia.append(
                f"Numer roboty „{nr_roboty}” zawiera znaki zabronione w nazwach plików. "
                f"Scalony PDF będzie się nazywał „{znacznik}.pdf”, a nie dokładnie tak jak "
                "numer roboty — sprawdź, czy ośrodek to przyjmie.")
        if znacznik:
            (katalog / znacznik).touch()          # pusty plik, żeby numer było widać w folderze
    return katalog, ostrzezenia


def wycofaj_nowy(katalog: Path, usun_katalog: bool) -> None:
    """Sprząta po nowym operacie, którego dokument nie powstał.

    Zdejmujemy wyłącznie to, co założył `zaloz`: `operat.json` i pusty znacznik
    z numerem roboty, a sam katalog tylko wtedy, gdy to my go założyliśmy i został
    pusty — pliki brata (np. w katalogu założonym przez niego z góry) zostają.
    Niemo: wołane w trakcie obsługi błędu, więc nie może przykryć go własnym.
    """
    try:
        with _BLOKADA_OPISU:
            nr_roboty = str(opis(katalog).get("nr_roboty") or "")
            (katalog / PLIK_OPISU).unlink(missing_ok=True)
        znacznik = katalog / nazwa_bezpieczna(nr_roboty, zapas="")[0] if nr_roboty else None
        if znacznik and znacznik.is_file() and znacznik.stat().st_size == 0:
            znacznik.unlink()
        if usun_katalog and not any(katalog.iterdir()):
            katalog.rmdir()
    except OSError:
        pass


def nazwa_dokumentu(id_szablonu: str) -> str:
    """'spis_tresci_wzor' -> 'spis_tresci.docx'.

    Każdy szablon robi w katalogu operatu swój plik, nazwany tak jak szablon.
    Końcówkę „_wzor” obcinamy: to znak, że formatka jest do podmiany na własną,
    a nie część nazwy dokumentu.
    """
    rdzen = (id_szablonu[:-len(SUFIKS_WZORU)] if id_szablonu.endswith(SUFIKS_WZORU)
             else id_szablonu)
    return nazwa_bezpieczna(rdzen or id_szablonu, zapas="dokument")[0] + ".docx"


def opis(katalog: Path) -> dict[str, Any]:
    """Zawartość `operat.json`; pusty słownik, gdy pliku nie ma albo jest zepsuty.

    Także gdy w środku jest poprawny JSON, ale nie słownik (`[]`, `null` — ręczna edycja,
    przerwany zapis): każde wywołanie woła potem `.get`, a lista operatów, formularz
    i licznik czytają opisy wszystkich katalogów naraz, więc jeden taki plik
    wywracał całą stronę.

    Czytamy pod `_BLOKADA_OPISU`: zapis (`write_text`) obcina plik, zanim go zapisze, więc
    odczyt w tej chwili dawał pusty słownik. „Popraw” w jednej karcie i „Złóż PDF” w drugiej
    wystarczały, żeby `usun_stary_wynik` uznał za stary bieżący złożony operat i go
    skasował („numer roboty się zmienił”, choć się nie zmienił), żeby `_scal` złożył operat
    pod nazwą katalogu, a PDF pisma zrobiony przez program wyglądał na cudzy.
    """
    try:
        with _BLOKADA_OPISU:
            dane = json.loads((katalog / PLIK_OPISU).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return dane if isinstance(dane, dict) else {}


def usun_stary_wynik(katalog: Path, dawny_nr_roboty: str) -> list[str]:
    """Usuwa złożony PDF z dawnym numerem roboty **poprawianego wpisu**. Zwraca zdania
    dla brata.

    Wołane **po udanym** zapisie dokumentu przy poprawianiu, z numerem roboty, jaki ten
    wpis miał w historii przed poprawką. Stary złożony PDF jest nieaktualny (dawny numer
    w nazwie i w środku) — zostawiony, wyglądałby na gotowy operat. Liczymy go z historii,
    a nie z `operat.json`: tamten plik bywa cudzy (dwa wpisy z jednym katalogiem po
    dawnych błędach), a wtedy kasowalibyśmy PDF innego operatu. Kasujemy raz — przy tej
    poprawce, która zmienia numer roboty — więc plik, który brat odłoży potem pod tą
    nazwą (wersja wysłana do ośrodka), zostaje. Obecnego wyniku nie ruszamy: nadpisze
    go następne „Złóż PDF”. Plik, którego nie da się usunąć (otwarty w czytniku),
    zostaje, ale trafia do `zlozone`, więc nie wejdzie do nowego PDF-a.
    """
    obecny = nazwa_wyniku(katalog)
    dawny = _nazwa_wyniku(dawny_nr_roboty, katalog) if dawny_nr_roboty else ""
    plik = katalog / dawny
    if not dawny or dawny.lower() == obecny.lower() or not plik.is_file():
        return []
    try:
        plik.unlink()
    except OSError:
        with _BLOKADA_OPISU:
            dane = opis(katalog)
            if dane and dawny not in _zlozone(dane):
                dane["zlozone"] = _zlozone(dane) + [dawny]
                (katalog / PLIK_OPISU).write_text(json.dumps(dane, ensure_ascii=False, indent=2),
                                                  encoding="utf-8")
        return [f"Numer roboty się zmienił, ale stary złożony PDF „{dawny}” jest otwarty "
                "w innym programie (pewnie w czytniku PDF) i został w katalogu. Zamknij go "
                "i usuń ręcznie — do nowego PDF-a i tak nie wejdzie."]
    return [f"Numer roboty się zmienił, więc usunąłem stary złożony PDF „{dawny}” — miał "
            f"w sobie dawny numer. Złóż operat jeszcze raz, żeby powstał „{obecny}”."]


def oznacz_wpis(katalog: Path, dokument_id: int) -> None:
    """Zapisuje w `operat.json`, do którego wpisu w historii należy katalog.

    Dwa wpisy z jednym katalogiem zostawiały dawne błędy numeracji; do tej pory
    własność poznawaliśmy tylko po numerze roboty, a ten zmienia się przy poprawianiu
    — nieudana poprawka przerzucała ją na drugi wpis. Numer wpisu jest trwały
    (`main._wlasciciel_katalogu` sprawdza go najpierw). Na innym komputerze wskazuje
    obcą bazę, ale wtedy nie pasuje do żadnego z wpisów i po prostu się nie liczy.
    """
    with _BLOKADA_OPISU:
        dane = opis(katalog)
        if not dane or dane.get("wpis") == dokument_id:
            return
        dane["wpis"] = dokument_id
        (katalog / PLIK_OPISU).write_text(json.dumps(dane, ensure_ascii=False, indent=2),
                                          encoding="utf-8")


def ustaw_numer(katalog: Path, nr_operatu: str, klucz: str) -> None:
    """Wpisuje nowy numer do `operat.json` katalogu przeniesionego pod nowy numer.

    Zaraz po przeniesieniu, jeszcze przed wypełnianiem dokumentów: gdyby wypełnianie
    padło, następne zwykłe „Popraw” wzięłoby stary numer z `operat.json` i założyło
    katalog obok. Numer wpisany kiedyś z ręki siedzi też w danych formularza (`klucz`).
    """
    with _BLOKADA_OPISU:
        dane = opis(katalog)
        if not dane:
            return
        dane["nr_operatu"] = nr_operatu
        if isinstance(dane.get("dane"), dict) and dane["dane"].get(klucz):
            dane["dane"][klucz] = nr_operatu
        (katalog / PLIK_OPISU).write_text(json.dumps(dane, ensure_ascii=False, indent=2),
                                          encoding="utf-8")


def usun_dokumenty_programu(katalog: Path, nazwy: set[str]) -> list[str]:
    """Kasuje wskazane dokumenty programu razem z ich podglądami. Zwraca to,
    czego usunąć **nie zdołała** — np. plik otwarty przez brata w Wordzie — i osobne
    PDF-y pism, które zostały: otwarte w czytniku albo nie takie, jakie zrobił program
    (`_osobny_programu`).

    Pismo poza operatem kasujemy **przed** sprawdzeniem jego PDF-a, a całe to sprawdzenie
    — czy PDF jest, czy jest nasz, usunięcie — idzie pod `_BLOKADA_OPISU`: „Złóż PDF”
    z drugiej karty podmienia PDF pisma pod tą samą blokadą tylko wtedy, gdy plik Worda
    pisma jeszcze jest (`zrob_osobne_pdf`). Albo więc widzimy już jego nowy PDF (i kasujemy
    go jako programowy), albo ono widzi, że pisma nie ma. Samo pytanie „czy PDF jest” szło
    dotąd przed blokadą: trafione między sprawdzeniem pisma a podmianą w „Złóż PDF”
    mówiło „nie ma”, a chwilę później w katalogu leżał PDF pisma, którego już nie ma.
    Zanim pismo zniknie, program zapamiętuje ocenę PDF-a, który leży pod jego nazwą
    (`przypnij_pdf_pisma`) — gdy pismo wróci z inną treścią, ten PDF nie uchodzi za nowy.

    Podgląd, którego nie da się usunąć, zostaje: czyta go właśnie „Złóż PDF”, miniatura
    albo sklejanie, a Windows nie usuwa pliku otwartego przez kogoś innego. `PermissionError`
    wywracał dotąd trasę **po** usunięciu pisma, a **przed** zapisem historii — w historii
    zostawał dawny rodzaj pracy, na dysku już nowy. Zostawiony podgląd nikomu nie szkodzi:
    podgląd pisma bierze się tylko z odciskiem obecnej treści, a podgląd kafelka — tylko
    nowszy od dokumentu.

    Do sprzątania po poprawianiu operatu: pliki nadpisują się nazwa po nazwie, więc
    dokument odznaczony w tej rundzie (albo pominięty przez `wymaga`) zostawał
    w katalogu z danymi z poprzedniej — szedł potem do scalonego PDF-a, choć spis
    treści o nim milczał. Wołający podaje wyłącznie nazwy nadawane przez program
    (`nazwa_dokumentu`), więc mapy i skany dołożone ręcznie są poza zasięgiem.

    Pod `_BLOKADA_PODGLADU`, bo konwersja podglądów chodzi w tle: bez blokady
    kasowalibyśmy plik, który Word ma właśnie otwarty (na Windowsie `PermissionError`
    w środku trasy), a wątek podglądów odtwarzałby PDF skasowanego dokumentu.
    Blokadę bierzemy **tylko wtedy, gdy jest co kasować**: nazwy to wszystkie formatki
    spoza tej rundy, zwykle nieistniejące, a każde „Zapisz” przy poprawianiu stało
    dotąd za całą konwersją podglądów z poprzedniego zapisu — przy zawieszonym Wordzie
    do limitu strażnika. Pod blokadą sprawdzamy jeszcze raz, jak `przygotuj_podglady`.
    """
    istniejace = [nazwa for nazwa in sorted(nazwy) if (katalog / nazwa).is_file()]
    if not istniejace:
        return []
    # Podgląd na zawieszonym Wordzie trzyma blokadę minutami, a my siedzimy pod blokadą
    # zapisów — bez limitu stało każde następne „Zapisz”. Po limicie pliki zostają,
    # a wołający mówi o nich tak samo jak o pliku otwartym w Wordzie.
    if not _BLOKADA_PODGLADU.acquire(timeout=CZEKAJ_NA_PODGLAD):
        return istniejace
    zostawione: list[str] = []
    try:
        for nazwa in istniejace:
            plik = katalog / nazwa
            if not plik.is_file():
                continue
            osobny = poza_operatem().get(nazwa.lower())
            if osobny:
                przypnij_pdf_pisma(plik)
            try:
                plik.unlink()
            except OSError:
                zostawione.append(nazwa)          # zostaje jak przed poprawką — bez awarii
                continue
            podglad = (_podglad_pisma(plik) if osobny
                       else PODGLADY / katalog.name / (plik.stem + ".pdf"))
            try:
                podglad.unlink(missing_ok=True)
            except OSError:
                pass                              # czytany w tej chwili — patrz wyżej
            # Osobny PDF pisma poza operatem (np. oświadczenia do PINB) bez swojego
            # dokumentu byłby nieaktualnym pismem w katalogu. Kasujemy go tylko razem
            # z dokumentem, który program zrobił — PDF-a bez dokumentu nie ruszamy —
            # i tylko wtedy, gdy to bajt w bajt PDF, który program zapisał. Pod tą nazwą
            # brat trzyma czasem podpisaną kopię albo skan pisma: kasowane przy zmianie
            # rodzaju pracy znikały bez śladu (to nie kosz, a `wyniki/` nie wchodzi do
            # kopii zapasowej). Zostawiony nic nie psuje: kafelkiem nie jest (`pliki`).
            if not osobny:
                continue
            sciezka = katalog / osobny[1]
            with _BLOKADA_OPISU:
                if not sciezka.is_file():
                    continue
                if _osobny_programu(katalog, sciezka) is not True:
                    zostawione.append(sciezka.name)
                    continue
                try:
                    sciezka.unlink()
                except OSError:
                    zostawione.append(sciezka.name)       # otwarty w czytniku PDF
    finally:
        _BLOKADA_PODGLADU.release()
    return zostawione


def zapisz_dokument(dokument: Any, plik: Path) -> None:
    """Zapisuje wypełniony dokument Worda (`dokument.save`) w katalogu operatu.

    Plik bywa trzymany przez **nasz własny** podgląd: wątek w tle konwertuje dokumenty
    zaraz po „Zapisz”, a Word otwiera je „tylko do odczytu”, ale bez prawa zapisu dla
    innych (sprawdzone na prawdziwym Wordzie). Szybkie „Popraw” → „Zapisz” trafiało
    wtedy na `PermissionError`, a brat czytał „zamknij Worda”, choć żadnego nie miał
    otwartego. Przy odmowie czekamy więc na koniec podglądu i próbujemy jeszcze raz,
    już pod blokadą, żeby następny podgląd nie wszedł w pół zapisu. Druga odmowa to
    naprawdę Word brata — idzie dalej zwykłym `PermissionError`. Gdy podgląd nie kończy
    się w `CZEKAJ_NA_PODGLAD` (Word stanął na oknie), `PlikWPodgladzie` — z własnym
    komunikatem, bo „zamknij Worda” byłoby tu nieprawdą.

    Bez blokady przy zwykłym zapisie: brana zawsze, kazałaby każdemu „Zapisz” czekać
    na cały komplet podglądów, także gdy żaden nie dotyczy tego pliku.
    """
    try:
        dokument.save(plik)
        return
    except PermissionError:
        if not _BLOKADA_PODGLADU.acquire(timeout=CZEKAJ_NA_PODGLAD):
            raise PlikWPodgladzie(
                errno.EACCES, "Dokument trzyma podgląd robiony w tle", str(plik)) from None
    try:
        dokument.save(plik)
    finally:
        _BLOKADA_PODGLADU.release()


def zapisz_notatke(katalog: Path, tekst: str) -> None:
    """Notatka brata do operatu — w interfejsie „Opis”.

    Do dokumentu nie wchodzi: to jego własne uwagi do roboty (co jeszcze zostało,
    na co czeka), a nie dane do wypełnienia formatki. Trzymamy ją **i** w bazie,
    **i** tutaj, z tego samego powodu co numer operatu: `operat.json` jedzie razem
    z katalogiem, więc notatka przeżyje skopiowanie na inny dysk i utratę bazy,
    a wpis w historii przeżyje przeniesienie katalogu do archiwum.

    Osobno od `zaloz`, bo notatka nie ma nic wspólnego z wypełnianiem dokumentów
    i nie ma po co przechodzić przez generator.
    """
    with _BLOKADA_OPISU:
        dane = opis(katalog)
        if not dane:                     # katalogu nie ma albo plik jest połamany
            return
        dane["notatka"] = tekst
        (katalog / PLIK_OPISU).write_text(json.dumps(dane, ensure_ascii=False, indent=2),
                                          encoding="utf-8")


def lista() -> list[dict[str, Any]]:
    """Katalogi operatów, od najnowszego. Rozpoznajemy je po pliku operat.json."""
    wynik = []
    for sciezka in WYNIKI.iterdir() if WYNIKI.is_dir() else []:
        if not sciezka.is_dir() or not (sciezka / PLIK_OPISU).exists():
            continue
        dane = opis(sciezka)
        wynik.append({
            "katalog": sciezka.name,
            "nr_operatu": dane.get("nr_operatu", sciezka.name),
            "nr_roboty": dane.get("nr_roboty", ""),
            "utworzono": dane.get("utworzono", ""),
            "notatka": dane.get("notatka", ""),
        })
    return sorted(wynik, key=lambda o: o["utworzono"], reverse=True)


def numery_katalogow() -> list[str]:
    """Nazwy katalogów operatów w `wyniki/` — z nich licznik czyta zajęte numery.

    Operaty skopiowane z innego komputera albo przywrócone po utracie bazy są tylko
    tutaj, a ich numery też są zajęte. Katalog bez `operat.json` nie jest operatem
    (brat zakłada czasem folder na nową robotę z góry) i się nie liczy. Same nazwy
    (katalog nazywa się numerem), bez czytania opisów: wołane przy każdym otwarciu
    formularza, a przy kilkuset operatach czytanie każdego `operat.json` było widać.
    """
    return [sciezka.name for sciezka in (WYNIKI.iterdir() if WYNIKI.is_dir() else [])
            if sciezka.is_dir() and (sciezka / PLIK_OPISU).is_file()]


def przenies(katalog: Path, nowa_nazwa: str) -> Path:
    """Przenosi katalog operatu pod nową nazwę (nowy numer operatu) i zwraca nowy.

    Jedzie wszystko: pliki brata, `operat.json` (układ kafelków, opis) i podglądy —
    dotąd zmiana numeru przy poprawianiu zakładała katalog obok i rozbijała operat na dwa.
    `FileExistsError`, gdy katalog o tej nazwie już jest (dwóch katalogów nie łączymy).
    Inny `OSError`, gdy Windows nie pozwala, bo w środku jest plik otwarty w Wordzie albo
    w czytniku — wtedy nic się nie zmienia. Pod `_BLOKADA_PODGLADU`, bo wątek podglądów
    może akurat konwertować coś z tego katalogu.
    """
    cel = WYNIKI / nowa_nazwa
    # bez limitu podgląd na zawieszonym Wordzie trzymałby tu zapis minutami (albo bez
    # końca); `PlikWPodgladzie` to `OSError`, więc wołający mówi „plik otwarty, nic nie
    # zostało zmienione” — i tak właśnie jest
    if not _BLOKADA_PODGLADU.acquire(timeout=CZEKAJ_NA_PODGLAD):
        raise PlikWPodgladzie(errno.EACCES, "Katalog trzyma podgląd robiony w tle", str(katalog))
    try:
        if cel.exists():               # Linux przemianowałby na pusty katalog bez słowa
            raise FileExistsError(errno.EEXIST, "Katalog już istnieje", str(cel))
        katalog.rename(cel)
        stare = PODGLADY / katalog.name
        if stare.is_dir():
            # resztki po operacie, który kiedyś miał ten numer, nie mogą udawać podglądów
            shutil.rmtree(PODGLADY / nowa_nazwa, ignore_errors=True)
            try:
                stare.rename(PODGLADY / nowa_nazwa)
            except OSError:
                shutil.rmtree(stare, ignore_errors=True)       # odtworzą się same
    finally:
        _BLOKADA_PODGLADU.release()
    return cel


def katalog_po_nazwie(nazwa: str) -> Path | None:
    """Zamienia nazwę z adresu na katalog — z blokadą wyjścia poza `wyniki/`."""
    kandydat = (WYNIKI / nazwa).resolve()
    if WYNIKI.resolve() not in kandydat.parents or not (kandydat / PLIK_OPISU).exists():
        return None
    return kandydat


# --- pliki w katalogu --------------------------------------------------------

def _nazwa_wyniku(nr_roboty: str, katalog: Path) -> str:
    return nazwa_bezpieczna(nr_roboty or katalog.name, zapas=katalog.name)[0] + ".pdf"


def nazwa_wyniku(katalog: Path) -> str:
    """Nazwa scalonego PDF-a: dokładnie numer roboty (przepisy), z .pdf na końcu."""
    return _nazwa_wyniku(str(opis(katalog).get("nr_roboty") or ""), katalog)


def _zlozone(dane: dict[str, Any]) -> list[str]:
    """Nazwy PDF-ów złożonych przez program w tym katalogu (`operat.json` → `zlozone`)."""
    zapisane = dane.get("zlozone")
    return [n for n in zapisane if isinstance(n, str)] if isinstance(zapisane, list) else []


def pliki(katalog: Path) -> list[Path]:
    """Co idzie do sklejenia: PDF-y i dokumenty Worda, spis treści zawsze pierwszy.

    Pomijamy opis operatu, pusty znacznik z numerem roboty (nie ma rozszerzenia)
    i wyniki sklejania — obecny i każdy wcześniejszy, który złożył program (`zlozone`),
    żeby stary operat nie wpadł do nowego. Pomijamy też pisma poza operatem i ich kopie
    trzymane przez brata (`_kopia_pisma`) — te wymienia ramka „Poza operatem”.
    """
    if not katalog.is_dir():
        return []
    dane = opis(katalog)
    wyniki_scalania = {_nazwa_wyniku(str(dane.get("nr_roboty") or ""), katalog).lower()}
    wyniki_scalania |= {nazwa.lower() for nazwa in _zlozone(dane)}
    # pismo do urzędu (oświadczenie do PINB) leży obok, ale do teczki nie należy
    poza = poza_operatem()
    wyniki_scalania |= {nazwa.lower() for para in poza.values() for nazwa in para}
    rdzenie = _rdzenie_pism(poza)
    znalezione = [
        p for p in katalog.iterdir()
        if p.is_file()
        and p.suffix.lower() in ROZSZERZENIA_DO_SCALENIA
        and p.name != PLIK_OPISU
        and p.name.lower() not in wyniki_scalania
        and not _kopia_pisma(p, rdzenie)
        and not p.name.startswith("~$")
    ]
    return sorted(znalezione, key=lambda p: (p.name != SPIS_TRESCI, p.name.lower()))


def uklad(katalog: Path) -> dict[str, Any]:
    """Zapamiętany układ kafelków: `{"kolejnosc": [...], "obroty": {nazwa: kąt}}`."""
    zapisany = opis(katalog).get("uklad")
    return zapisany if isinstance(zapisany, dict) else {}


def zapisz_uklad(katalog: Path, kolejnosc: list[str], obroty: dict[str, int]) -> None:
    """Zapamiętuje ustawienie kafelków po udanym złożeniu PDF-a.

    Brat układa kolejność myszą i obraca skany, które przyszły bokiem — przy drugim
    składaniu tego samego operatu (a poprawia je regularnie) nie ma powodu, żeby
    robił to od nowa.

    Świadomie **nie** zapamiętujemy plików pominiętych krzyżykiem: plik ukryty na stałe,
    o którym program milczy, byłby trudniejszy do odnalezienia niż jedno kliknięcie.
    Pominięty pokaże się więc znowu, na końcu listy — jak każdy nowy.
    """
    with _BLOKADA_OPISU:
        dane = opis(katalog)
        if not dane:                       # katalog bez operat.json to nie jest nasz operat
            return
        dane["uklad"] = {
            "kolejnosc": list(kolejnosc),
            "obroty": {nazwa: int(kat) % 360 for nazwa, kat in obroty.items()
                       if int(kat) % 360},
            "zapisano": datetime.now().isoformat(timespec="seconds"),
        }
        (katalog / PLIK_OPISU).write_text(json.dumps(dane, ensure_ascii=False, indent=2),
                                          encoding="utf-8")


def pliki_ulozone(katalog: Path) -> list[tuple[Path, int]]:
    """Pliki w zapamiętanej kolejności, każdy ze swoim obrotem; nowe na końcu.

    `sort` jest stabilny, więc pliki, których nie było przy poprzednim składaniu,
    zachowują między sobą kolejność z `pliki()` (spis treści pierwszy, potem alfabet)
    i lądują za tymi, które brat już ustawił.
    """
    zapamietany = uklad(katalog)
    miejsca = {nazwa: numer for numer, nazwa in enumerate(zapamietany.get("kolejnosc") or [])}
    obroty = zapamietany.get("obroty") or {}

    pozycje = pliki(katalog)
    pozycje.sort(key=lambda p: miejsca.get(p.name, len(miejsca)))
    return [(p, int(obroty.get(p.name, 0)) % 360) for p in pozycje]


# --- dokumenty poza operatem -------------------------------------------------
#
# Pismo do urzędu robione z danych operatu (oświadczenie do PINB) leży w katalogu
# operatu, ale do teczki nie należy: nie jest kafelkiem przy składaniu i nie wchodzi
# do scalonego PDF-a. „Złóż PDF” robi z niego **osobny** PDF nazwany jak plik Worda.
# Które dokumenty to są, mówi `"poza_operatem": true` w `.json` formatki.

def poza_operatem() -> dict[str, tuple[str, str]]:
    """{nazwa dokumentu małymi literami: (nazwa dokumentu, nazwa jego osobnego PDF-a)}."""
    wynik = {}
    for s in szablony.lista_skrocona():
        if s.get("poza_operatem"):
            dokument = nazwa_dokumentu(s["id"])
            wynik[dokument.lower()] = (dokument, Path(dokument).stem + ".pdf")
    return wynik


def _rdzenie_pism(poza: dict[str, tuple[str, str]]) -> list[str]:
    """Nazwy pism poza operatem (`poza_operatem`) bez rozszerzenia, małymi literami
    (`oswiadczenie_pinb`)."""
    return [Path(dokument).stem.lower() for dokument, _ in poza.values()]


def _kopia_pisma(plik: Path, rdzenie: list[str]) -> bool:
    """Czy to PDF pisma poza operatem trzymany przez brata: nazwa zaczyna się od nazwy
    pisma (`oswiadczenie_PINB_podpisane.pdf`, `oswiadczenie_PINB (1).pdf`).

    Podpisaną kopię albo skan program każe zapisać właśnie tak, gdy pod nazwą PDF-a pisma
    leży cudzy plik (`zrob_osobne_pdf`) — a pod każdą inną nazwą był to zwykły kafelek,
    włączony jak każdy, więc pismo do PINB wchodziło do teczki dla ośrodka. Tylko PDF-y:
    dawne pismo zrobione ręcznie w Wordzie (`oswiadczenie_PINB.doc`) zostaje kafelkiem,
    jak było, bo program nie każe go nazywać tak ani inaczej.
    """
    nazwa = plik.name.lower()
    return (plik.suffix.lower() in ROZSZERZENIA_PDF
            and any(nazwa.startswith(rdzen) for rdzen in rdzenie))


def kopie_pism(katalog: Path) -> list[str]:
    """PDF-y pism poza operatem, które trzyma brat (`_kopia_pisma`), bez PDF-ów, które
    ramka „Poza operatem” pokazuje i tak — przy swoim piśmie (`osobne`).

    Kafelkami nie są, a plik ukryty bez śladu byłby trudniejszy do znalezienia niż
    kafelek, więc wymienia je ta ramka. Także PDF pisma, które zniknęło (zmiana rodzaju
    pracy): program usuwa tylko PDF, który sam zrobił, a cudzy zostaje.
    """
    if not katalog.is_dir():
        return []
    poza = poza_operatem()
    rdzenie = _rdzenie_pism(poza)
    pokazane = {pdf_pisma.lower() for dokument, pdf_pisma in poza.values()
                if (katalog / dokument).is_file()}
    znalezione = [p.name for p in katalog.iterdir()
                  if p.is_file() and _kopia_pisma(p, rdzenie)
                  and p.name.lower() not in pokazane and not p.name.startswith("~$")]
    return sorted(znalezione, key=str.lower)


# Wpis w metadanych osobnego PDF-a i podglądu pisma: odcisk treści pliku Worda,
# z którego PDF powstał.
ODCISK_PISMA = "/ZrodloPisma"


def _odcisk_pliku(plik: Path) -> str:
    """Odcisk **treści** pliku Worda: części archiwum po nazwie, bez dat z nagłówków zipa.

    python-docx wpisuje każdej części archiwum godzinę zapisu, więc to samo pismo
    zapisane drugi raz ma inne bajty. Odcisk z bajtów uznawał więc za zmienione pismo,
    którego „Popraw” nie ruszyło (poprawka daty zakończenia, której w piśmie nie ma):
    strona straszyła „sprzed ostatniej poprawki”, a „Złóż PDF” nadpisywało PDF, który
    brat mógł już podpisać. Plik, który nie jest archiwum, dostaje odcisk z bajtów;
    pusty napis = pliku nie da się przeczytać.
    """
    try:
        dane = plik.read_bytes()
    except OSError:
        return ""
    return _odcisk_bajtow(dane)


# Właściwości dokumentu (autor, daty utworzenia i zmiany) — nie należą do treści pisma.
# Formatka bez tego członu dostaje go od python-docx przy każdym zapisie, z godziną zapisu.
WLASCIWOSCI_DOKUMENTU = "docProps/core.xml"


def _odcisk_bajtow(dane: bytes) -> str:
    """Odcisk treści pliku Worda podanego bajtami (`_odcisk_pliku`).

    Bez właściwości dokumentu (`WLASCIWOSCI_DOKUMENTU`): formatka, która ich nie ma
    (wariant z narzędzia, które ich nie zapisuje), dostaje je od python-docx przy każdym
    zapisie — z godziną zapisu. Odcisk zmieniał się wtedy przy każdym „Popraw”, także bez
    zmiany w piśmie: pismo zapisywało się od nowa (`ta_sama_tresc` nie trafiało nigdy),
    a podpisana kopia robiła się „sprzed ostatniej poprawki”."""
    try:
        with zipfile.ZipFile(io.BytesIO(dane)) as archiwum:
            skrot = hashlib.sha256()
            for nazwa in sorted(archiwum.namelist()):
                if nazwa == WLASCIWOSCI_DOKUMENTU:
                    continue
                skrot.update(nazwa.encode("utf-8") + b"\0")
                skrot.update(hashlib.sha256(archiwum.read(nazwa)).digest())
            return skrot.hexdigest()
    except Exception:
        return hashlib.sha256(dane).hexdigest()


def ta_sama_tresc(dokument: Any, plik: Path) -> bool:
    """Czy wypełniony dokument (python-docx `Document`) ma tę samą treść co plik na dysku
    (`_odcisk_pliku`) — wtedy nie ma po co zapisywać go od nowa.

    Dla pism poza operatem (`generator.dopisz_dokument`): „Popraw” w części operatu,
    której w piśmie nie ma (data zakończenia), zapisywało pismo od nowa z tą samą treścią,
    a nową datą pliku. Ta data ma mówić, kiedy **pismo** się zmieniło — PDF pisma bez
    odcisku programu, o którym program nic nie zapamiętał (skan, PDF zapisany z Worda),
    porównujemy z nią (`_ocena_bez_pamieci`), więc każda poprawka daty zakończenia robiła
    z niego „sprzed ostatniej poprawki”.
    A pismo otwarte w Wordzie kończyło takie „Popraw” prośbą o zamknięcie Worda, choć
    w piśmie nic się nie zmieniało.

    Zapis do pamięci — plik na dysku zostaje nietknięty — przez python-docx wprost:
    `DocxTemplate.save` dokłada do zapisu coś swojego tylko przy podmianie obrazków, której
    formatki pism nie używają, więc wynik jest ten sam co przy zapisie do pliku. Cokolwiek
    pójdzie nie tak, odpowiedź brzmi „nie” — dokument zapisze się wtedy jak dotąd.
    """
    odcisk = _odcisk_pliku(plik) if plik.is_file() else ""
    if not odcisk:
        return False
    bufor = io.BytesIO()
    try:
        dokument.save(bufor)
    except Exception:
        return False
    return _odcisk_bajtow(bufor.getvalue()) == odcisk


# Po tym poznajemy PDF zrobiony wprost z pliku Worda: Word i LibreOffice (Plik → Zapisz
# jako → PDF) wpisują się w metadane PDF-a jako producent albo twórca („Microsoft® Word
# 2021” — sprawdzone na Windowsie, „Microsoft® Word dla Microsoft 365”, „Microsoft®
# Office Word 2007”, „LibreOffice 24.2”), a dodatek Acrobata we wstążce Worda jako
# twórca („Acrobat PDFMaker 23 for Word”).
EDYTORY_PDF = (("microsoft", "word"), ("pdfmaker", "word"), ("libreoffice",), ("openoffice",))

# Wydruk z Worda do PDF-a („Microsoft Print to PDF”, drukarka PDF24 albo Adobe PDF) nie ma
# twórcy, a o Wordzie mówi w nim tylko tytuł zadania wydruku: „Microsoft Word -
# oswiadczenie_PINB” (sprawdzone na Windowsie z Wordem 2021; przy rozszerzeniach
# widocznych w Eksploratorze dochodzi pewnie „.docx” — przedrostek obejmuje oba). Po tym
# tytule go poznajemy — po samym tytule. Drukarka wpisuje
# się jako producent, ale ani ona nie wystarcza (tą drukarką drukuje się też
# z przeglądarki, Excela, aplikacji do skanów), ani nie jest potrzebna: czytnik, w którym
# brat podpisuje potem PDF, może przy zapisie wpisać jako producenta siebie, a tytuł
# zostawić (czy Acrobat i Edge tak robią — lista przed wydaniem). Dawny wydruk przestawał
# wtedy uchodzić za PDF z Worda i bez wpisu o PDF-ie programu rozstrzygała data pliku,
# czyli chwila podpisu: wychodził na aktualny.
TYTUL_Z_WORDA = "microsoft word - "


def _z_edytora(metadane: dict[str, str]) -> bool:
    """Czy PDF zrobiono wprost z pliku Worda (`EDYTORY_PDF`, wydruk z Worda do PDF-a)."""
    opis = " ".join(metadane.get(klucz, "") for klucz in ("/Producer", "/Creator")).lower()
    if any(all(slowo in opis for slowo in edytor) for edytor in EDYTORY_PDF):
        return True
    return metadane.get("/Title", "").strip().lower().startswith(TYTUL_Z_WORDA)


# Data utworzenia w metadanych PDF-a: „D:RRRRMMDDGGmmSS” ze strefą („+01'00'”, „Z”);
# wszystko po roku jest w normie PDF-a opcjonalne.
_DATA_PDF = re.compile(r"(?:D:)?(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?"
                       r"(?:(Z)|([+-])(\d{2})'?(\d{2})?)?")

# Data utworzenia sprzed tej chwili albo z przyszłości to zegar, którego nikt nie ustawił,
# a nie chwila eksportu — taki PDF oceniamy po dacie pliku, jak PDF bez daty utworzenia.
NAJWCZESNIEJSZA_DATA_PDF = datetime(2000, 1, 1, tzinfo=timezone.utc).timestamp()
ZAPAS_NA_ZEGAR = 24 * 3600


def _chwila_utworzenia(metadane: dict[str, str]) -> float | None:
    """Data utworzenia PDF-a z metadanych (`/CreationDate`) jako znacznik czasu; None —
    nie ma jej, nie da się jej odczytać albo nie wygląda na prawdziwą."""
    dopasowanie = _DATA_PDF.match(metadane.get("/CreationDate", "").strip())
    if not dopasowanie:
        return None
    rok, miesiac, dzien, godzina, minuta, sekunda, zulu, znak, godzin, minut = (
        dopasowanie.groups())
    try:
        strefa = None                   # bez strefy: czas tego komputera
        if zulu:
            strefa = timezone.utc
        elif znak:
            przesuniecie = timedelta(hours=int(godzin), minutes=int(minut or 0))
            strefa = timezone(przesuniecie if znak == "+" else -przesuniecie)
        chwila = datetime(int(rok), int(miesiac or 1), int(dzien or 1), int(godzina or 0),
                          int(minuta or 0), int(sekunda or 0), tzinfo=strefa).timestamp()
    except (ValueError, OverflowError, OSError):
        return None
    if not NAJWCZESNIEJSZA_DATA_PDF <= chwila <= time.time() + ZAPAS_NA_ZEGAR:
        return None
    return chwila


def _pdf_pisma_aktualny(docx: Path, osobny: Path) -> bool:
    """Czy osobny PDF ma treść obecnego pliku Worda (`_ocena_pdf_pisma`)."""
    if not osobny.is_file():
        return False
    ocena = _ocena_pdf_pisma(docx, osobny)
    return bool(ocena) and ocena == _odcisk_pliku(docx)


def _ocena_pdf_pisma(docx: Path, osobny: Path) -> str:
    """Odcisk treści pisma, którą ma PDF leżący pod nazwą PDF-a pisma; pusty napis — nie
    wiadomo albo wiadomo, że to treść sprzed zmiany pisma.

    PDF zrobiony przez program niesie odcisk pliku Worda, z którego powstał, i to on
    rozstrzyga: daty plików kłamią po skopiowaniu katalogu z komputera, któremu spieszy
    zegar (dawny PDF wyglądał wtedy na nowszy od poprawionego pisma), i po kopiowaniu,
    które nie przenosi dat (aktualny PDF wyglądał na starszy). Kopia podpisana w czytniku
    (zapis przyrostowy) niesie go dalej. Odcisk w pliku idzie **przed** wszystkim, co mówi
    wpis `osobne_pdf`: wpis mówi o pliku, który program zapisał ostatnio, a pod tą nazwą
    może już leżeć inny — dawna podpisana kopia odłożona na miejsce.

    PDF bez odcisku (zapisany z Worda, skan, podpisana kopia) bierze ocenę **zapamiętaną**
    (`przypnij_pdf_pisma`): zanim pismo się zmieni, program zapisuje, jaką treść ma plik
    leżący wtedy pod tą nazwą — po jego bajtach i dacie utworzenia z metadanych, a nie po
    dacie pliku. Data pliku zmienia się nie tylko z treścią: podpis w czytniku (także taki,
    który przepisuje cały plik), kopia katalogu bez dat, PDF z laptopa, któremu spieszy
    zegar — dawny PDF wychodził wtedy na aktualny, „Złóż PDF” milczało, a do urzędu szło
    pismo sprzed poprawki. Ocena idzie za bajtami, więc nie myli się też, gdy treść pisma
    **wraca** (rodzaj pracy tam i z powrotem, cofnięta poprawka): PDF z tą treścią znowu
    jest aktualny, choć plik Worda ma nową datę. I nie przenosi się na inny plik: dawny
    skan odłożony z powrotem pod tę nazwę ma swoją ocenę, a nie odcisk nowego PDF-a
    programu z wpisu.

    Plik, o którym nic nie wiadomo (powstał po ostatniej zmianie pisma), ocenia
    `_ocena_bez_pamieci`.
    """
    try:
        tresc = osobny.read_bytes()
    except OSError:
        tresc = None                    # otwarty w programie, który nie daje czytać
    metadane = pdf.metadane(tresc) if tresc is not None else {}
    odcisk = metadane.get(ODCISK_PISMA)
    if odcisk is not None:
        return odcisk
    wpis = _wpis_osobnego(osobny.parent, osobny.name)
    if tresc is not None:
        znana = _znana_ocena(_znane(wpis), tresc, metadane)
        if znana is not None:
            return znana
    return _ocena_bez_pamieci(docx, osobny, metadane, wpis)


def _ocena_bez_pamieci(docx: Path, osobny: Path, metadane: dict[str, str],
                       wpis: dict[str, Any]) -> str:
    """Ocena PDF-a bez odcisku programu, o którym program nic nie zapamiętał — czyli
    zrobionego **po** ostatniej zmianie pisma (`przypnij_pdf_pisma` zapamiętuje każdy,
    który leżał pod tą nazwą, zanim pismo się zmieniło).

    Zrobiony wprost z pliku Worda (`_z_edytora` — Word i LibreOffice podsuwają przy
    „Zapisz jako PDF” katalog i nazwę pisma, czyli właśnie tę) ma treść pisma z chwili
    zapisu, więc rozstrzyga data. Wpis `osobne_pdf` mówi tu o PDF-ie programu, który ten
    plik zastąpił: po nim PDF zapisany z Worda po poprawce pisma wychodził „sprzed
    ostatniej poprawki”, a każde „Złóż PDF” kazało zmienić mu nazwę. Po poprawce pisma
    muszą wypadać **obie** daty PDF-a: **data utworzenia z metadanych**
    (`_chwila_utworzenia`) i data pliku. Data utworzenia to chwila eksportu, której nie
    zmienia ani podpis w czytniku, ani kopia katalogu bez dat — a data pliku zmienia się
    z każdym z nich: pismo poprawione wprost w Wordzie (bez „Popraw” i „Złóż PDF”, które
    zapamiętują ocenę) i dawny PDF podpisany potem w czytniku wychodził na aktualny,
    a do urzędu szło pismo sprzed poprawki. Tak samo po „Popraw”, przy którym oceny nie
    dało się zapamiętać (PDF otwarty w programie, który nie daje go czytać; plik Worda
    skasowany w Eksploratorze). Data pliku zostaje drugim warunkiem, bo przesuwa się
    razem z datą pliku Worda, a data utworzenia nie: pendrive FAT32 i ZIP trzymają daty
    plików w czasie lokalnym, bez strefy, więc katalog zapisany zimą i odczytany latem ma
    daty obu plików o godzinę wcześniejsze. Ich kolejność zostaje prawdziwa, ale dawny
    PDF zrobiony do godziny przed poprawką pisma miał datę utworzenia „po” przesuniętej
    dacie pliku Worda — i wychodził na aktualny. Odwrotny błąd zostaje świadomie:
    aktualny PDF z Worda, o którym program nic nie zapamiętał, po kopii katalogu bez dat
    (plik Worda dostaje datę kopii) wychodzi „sprzed ostatniej poprawki”, tak samo PDF
    zrobiony w Wordzie przed zapisaniem pisma (Ctrl+S dopiero przy zamykaniu) — po datach
    nie odróżnimy go od dawnego, a to kończy się radą zmiany nazwy, a nie dawnym pismem
    w urzędzie. Data utworzenia ma dokładność sekundy, więc porównujemy ją z datą pliku
    Worda co do sekundy. Bez niej — po samej dacie pliku.

    Każdy inny — skan, kopia z programu, który metadanych nie przenosi — leżący pod nazwą
    PDF-a, który zrobił program, ma odcisk pisma z chwili, gdy program robił ten PDF
    (`osobne_pdf`): skan jest skanem tamtego wydruku, także zrobionym dopiero po poprawce
    pisma. Fałszywy alarm zostaje w jednym przypadku: skan wydruku zrobionego wprost
    z Worda z treścią nowszą niż PDF programu — „Złóż PDF” poradzi wtedy zmienić mu nazwę,
    choć jest aktualny, a nowy PDF pisma i tak będzie taki sam. Bez wpisu (programowego
    PDF-a tu nie było) — po dacie pliku. Daty utworzenia skanu nie bierzemy: wpisuje ją
    skaner, a zegar skanera bywa nieustawiony od wyjęcia z pudełka.
    """
    z_edytora = _z_edytora(metadane)
    if not z_edytora:
        zapamietany = wpis.get("odcisk")
        if isinstance(zapamietany, str) and zapamietany:
            return zapamietany
    try:
        zmiana_pisma = docx.stat().st_mtime
        aktualny = osobny.stat().st_mtime >= zmiana_pisma
        utworzony = _chwila_utworzenia(metadane) if z_edytora else None
        if aktualny and utworzony is not None:
            aktualny = utworzony >= math.floor(zmiana_pisma)
        if aktualny:
            return _odcisk_pliku(docx)
    except OSError:
        pass                            # plik zniknął w tej chwili (druga karta, Eksplorator)
    return ""


# Ile ocen PDF-ów pisma pamiętamy (`przypnij_pdf_pisma`) — ostatnie, bo po nie brat sięga:
# każda to inny plik, który leżał pod nazwą PDF-a pisma albo obok jako kopia pisma, gdy
# pismo się zmieniało.
ILE_ZNANYCH = 10


def _znane(wpis: dict[str, Any]) -> list[dict[str, Any]]:
    """Zapamiętane oceny z wpisu `osobne_pdf` — tylko te, które mają poprawny kształt
    (`operat.json` poprawiony ręcznie albo urwany zapis: pułapka 36)."""
    znane = wpis.get("znane")
    if not isinstance(znane, list):
        return []
    wynik = []
    for znany in znane:
        if not isinstance(znany, dict):
            continue
        rozmiar, skrot = znany.get("rozmiar"), znany.get("skrot")
        odcisk, tozsamosc = znany.get("odcisk"), znany.get("tozsamosc", "")
        if (type(rozmiar) is int and rozmiar > 0 and isinstance(skrot, str) and skrot
                and isinstance(odcisk, str) and isinstance(tozsamosc, str)):
            wynik.append({"rozmiar": rozmiar, "skrot": skrot, "odcisk": odcisk,
                          "tozsamosc": tozsamosc})
    return wynik


def _tozsamosc(metadane: dict[str, str]) -> str:
    """Po czym poznać ten sam PDF, gdy czytnik przepisał go w całości (podpis, notatka):
    data utworzenia z metadanych — eksport z Worda dostaje chwilę eksportu, a przepisanie
    pliku jej nie zmienia — z twórcą i tytułem. Pusty napis, gdy daty utworzenia nie ma."""
    utworzony = metadane.get("/CreationDate", "").strip()
    if not utworzony:
        return ""
    return "|".join((utworzony, metadane.get("/Creator", ""), metadane.get("/Title", "")))


def _znana_ocena(znane: list[dict[str, Any]], tresc: bytes,
                 metadane: dict[str, str]) -> str | None:
    """Zapamiętana ocena tego pliku (`przypnij_pdf_pisma`) albo None, gdy go nie znamy.

    Najpierw po bajtach: ten sam plik albo jego dalszy ciąg — podpis w czytniku dopisuje
    się na końcu pliku (zapis przyrostowy), więc znany plik jest wtedy początkiem nowego;
    przy kilku pasujących wygrywa najdłuższy, czyli najbliższy przodek. Potem po
    tożsamości z metadanych (`_tozsamosc`) — gdy czytnik przepisał cały plik."""
    pasujace = [znany for znany in znane if znany["rozmiar"] <= len(tresc)
                and _skrot(tresc[:znany["rozmiar"]]) == znany["skrot"]]
    if pasujace:
        return max(reversed(pasujace), key=lambda znany: znany["rozmiar"])["odcisk"]
    tozsamosc = _tozsamosc(metadane)
    if tozsamosc:
        for znany in reversed(znane):
            if znany["tozsamosc"] == tozsamosc:
                return znany["odcisk"]
    return None


def _kompletny_pdf(tresc: bytes) -> bool:
    """Czy PDF jest zapisany do końca — kończy się znacznikiem `%%EOF`.

    Plik, który Word albo czytnik zapisuje właśnie w tej chwili, jest urwany: nie ma
    jeszcze metadanych (stoją na końcu), więc wygląda jak skan i dostałby ocenę z wpisu,
    czyli dawnego PDF-a programu. A gotowy plik zaczyna się od tych samych bajtów, więc
    tę ocenę by odziedziczył (`_znana_ocena`) — świeży PDF z Worda byłby na zawsze
    „sprzed ostatniej poprawki”."""
    return tresc.rstrip(b" \t\r\n\f\x00").endswith(b"%%EOF")


def _pdfy_pisma(docx: Path) -> list[Path]:
    """PDF-y, które mogą mieć treść tego pisma: PDF pod jego nazwą i kopie trzymane przez
    brata (`_kopia_pisma` — Pomoc radzi tak nazwać podpisany skan); każda z nich może
    potem wrócić pod nazwę PDF-a pisma."""
    katalog = docx.parent
    osobny = katalog / (docx.stem + ".pdf")
    rdzen = docx.stem.lower()
    try:
        kopie = [plik for plik in katalog.iterdir()
                 if plik.name.lower() != osobny.name.lower() and not plik.name.startswith("~$")
                 and _kopia_pisma(plik, [rdzen]) and plik.is_file()]
    except OSError:
        kopie = []
    return [osobny, *sorted(kopie, key=lambda plik: plik.name.lower())]


def przypnij_pdf_pisma(docx: Path) -> None:
    """Zapamiętuje w `operat.json`, jaką treść pisma ma PDF leżący pod nazwą PDF-a pisma —
    zanim pismo się zmieni (`_ocena_pdf_pisma`) — i każda kopia pisma trzymana przez brata
    (`_pdfy_pisma`).

    Wołają to: „Popraw”, które zmienia treść pisma (`generator.dopisz_dokument`, przed
    zapisem), sprzątanie pisma przy zmianie rodzaju pracy (`usun_dokumenty_programu`,
    przed usunięciem) i „Złóż PDF” (`zrob_osobne_pdf`) — to ostatnie dla pisma zmienionego
    poza programem, w Wordzie. Nigdy samo oglądanie strony: czyta ją nie tylko brat
    (pułapka 30), a odczyt, który zapisuje `operat.json`, ścigałby się z zapisem z drugiej
    karty.

    Kopie, bo podpisany skan zapisany obok (`oswiadczenie_PINB_podpisane.pdf`, jak radzi
    Pomoc) brat potrafi potem położyć z powrotem pod nazwę PDF-a pisma — już po „Złóż
    PDF”, które zrobiło nowy PDF programu. Skan nie ma odcisku, więc brał odcisk z wpisu,
    czyli nowego PDF-a: ramka dawała „Otwórz PDF”, a do urzędu szło dawne pismo.

    Pomijamy PDF z odciskiem programu (ten mówi sam za siebie), plik już znany — jego
    ocena jest z chwili, gdy pismo miało jeszcze tę treść, a dzisiejsza mogłaby być już
    po zmianie — i plik zapisywany w tej chwili (`_kompletny_pdf`). Niemo: bez
    zapamiętanej oceny zostaje ocena po dacie, jak dotąd.
    """
    if not docx.is_file():
        return
    katalog = docx.parent
    osobny = katalog / (docx.stem + ".pdf")
    with _BLOKADA_OPISU:
        dane = opis(katalog)
        if not dane:
            return
        zapisane = dane.get(OSOBNE_PDF)
        zapisane = zapisane if isinstance(zapisane, dict) else {}
        wpis = zapisane.get(osobny.name)
        wpis = wpis if isinstance(wpis, dict) else {}
        znane = _znane(wpis)
        przybylo = False
        for plik in _pdfy_pisma(docx):
            try:
                tresc = plik.read_bytes()
            except OSError:
                continue                # nie ma go albo nie da się go przeczytać
            if not _kompletny_pdf(tresc):
                continue                # zapisywany w tej chwili (Word, czytnik)
            metadane = pdf.metadane(tresc)
            if metadane.get(ODCISK_PISMA) is not None:
                continue
            if _znana_ocena(znane, tresc, metadane) is not None:
                continue
            znane.append({"rozmiar": len(tresc), "skrot": _skrot(tresc),
                          "odcisk": _ocena_bez_pamieci(docx, plik, metadane, wpis),
                          "tozsamosc": _tozsamosc(metadane)})
            przybylo = True
        if not przybylo:
            return
        dane[OSOBNE_PDF] = {**zapisane, osobny.name: {**wpis, "znane": znane[-ILE_ZNANYCH:]}}
        try:
            (katalog / PLIK_OPISU).write_text(json.dumps(dane, ensure_ascii=False, indent=2),
                                              encoding="utf-8")
        except OSError:
            pass


# Wpis w `operat.json`: {nazwa osobnego PDF-a: {"skrot": SHA-256 pliku, który zapisał
# program, "odcisk": odcisk pisma, z którego ten plik zrobił, "znane": zapamiętane oceny
# innych plików, które leżały pod tą nazwą albo obok jako kopie pisma
# (`przypnij_pdf_pisma`)}}.
OSOBNE_PDF = "osobne_pdf"


def _skrot(dane: bytes) -> str:
    return hashlib.sha256(dane).hexdigest()


def _wpis_osobnego(katalog: Path, nazwa: str) -> dict[str, Any]:
    """Wpis o osobnym PDF-ie pisma z `operat.json` (`zapamietaj_osobny`); pusty, gdy go nie ma."""
    zapisane = opis(katalog).get(OSOBNE_PDF)
    wpis = zapisane.get(nazwa) if isinstance(zapisane, dict) else None
    return wpis if isinstance(wpis, dict) else {}


def zapamietaj_osobny(katalog: Path, nazwa: str, skrot: str, odcisk: str) -> None:
    """Zapisuje w `operat.json` skrót osobnego PDF-a pisma, który program właśnie zrobił,
    i odcisk pisma, z którego go zrobił.

    Po skrócie `_osobny_programu` poznaje, że plik pod tą nazwą jest nasz i niezmieniony.
    Odcisk pisma w metadanych tego nie mówi: podpisana w czytniku kopia (zapis
    przyrostowy) niesie go dalej, a skan nie ma go wcale. Odcisk z wpisu mówi za to, czy
    skan zapisany pod tą nazwą jest jeszcze aktualny (`_ocena_bez_pamieci`). Zapamiętane
    oceny innych plików (`znane`) zostają: dawny skan odłożony potem z powrotem pod tę
    nazwę ma mieć swoją ocenę, a nie odcisk nowego PDF-a. Niemo: bez wpisu plik po prostu
    zostanie w katalogu, gdy pismo przestanie być potrzebne.
    """
    with _BLOKADA_OPISU:
        dane = opis(katalog)
        if not dane:
            return
        zapisane = dane.get(OSOBNE_PDF)
        zapisane = zapisane if isinstance(zapisane, dict) else {}
        stary = zapisane.get(nazwa)
        nowy: dict[str, Any] = {"skrot": skrot, "odcisk": odcisk}
        znane = _znane(stary) if isinstance(stary, dict) else []
        if znane:
            nowy["znane"] = znane
        dane[OSOBNE_PDF] = {**zapisane, nazwa: nowy}
        try:
            (katalog / PLIK_OPISU).write_text(json.dumps(dane, ensure_ascii=False, indent=2),
                                              encoding="utf-8")
        except OSError:
            pass


def _osobny_programu(katalog: Path, plik: Path) -> bool | None:
    """Czy osobny PDF pisma to dokładnie ten plik, który zapisał program. None — nie da
    się go przeczytać (otwarty w programie, który nie pozwala nawet czytać): nie wiadomo.

    Wpis i plik czytamy pod `_BLOKADA_OPISU`, pod którą „Złóż PDF” podmienia jedno i drugie
    — inaczej trafialibyśmy w nowy plik ze starym wpisem."""
    with _BLOKADA_OPISU:
        skrot = _wpis_osobnego(katalog, plik.name).get("skrot")
        try:
            tresc = plik.read_bytes()
        except OSError:
            return None
    return isinstance(skrot, str) and _skrot(tresc) == skrot


def pdf_programu(katalog: Path, nazwa: str) -> bool | None:
    """Czy PDF o tej nazwie w katalogu operatu to bajt w bajt plik, który zapisał program
    (`_osobny_programu`) — np. PDF pisma, które zniknęło przy zmianie rodzaju pracy, a jego
    PDF był wtedy otwarty w czytniku. Ramka „Poza operatem” nie nazywa go kopią brata.
    None — nie da się go przeczytać: nie wiadomo, czyj jest, więc ramka nie nazywa go ani
    tak, ani tak (była to „Twoja kopia”, której „program nie zmienia”), tylko mówi, co
    zamknąć, i nie daje linku do pliku, którego serwer nie przeczyta."""
    return _osobny_programu(katalog, katalog / nazwa)


def _nazwa_dla_kopii(katalog: Path, rdzen: str) -> str:
    """Nazwa, pod którą radzimy odłożyć cudzy PDF pisma: `<rdzeń>_podpisane.pdf`, a gdy plik
    o tej nazwie już jest — `<rdzeń>_podpisane_2.pdf`, `_3`… Rada „np. na …_podpisane.pdf”
    padała też wtedy, gdy leżała tam pierwsza kopia, odłożona tak, jak radził program —
    i Windows pytał brata, czy ją zastąpić. Wielkość liter się nie liczy, bo Windows
    jej w nazwach nie odróżnia."""
    try:
        zajete = {p.name.lower() for p in katalog.iterdir()}
    except OSError:
        zajete = set()
    nazwa, numer = f"{rdzen}_podpisane.pdf", 2
    while nazwa.lower() in zajete:
        nazwa, numer = f"{rdzen}_podpisane_{numer}.pdf", numer + 1
    return nazwa


def osobne(katalog: Path) -> list[dict[str, Any]]:
    """Dokumenty poza operatem, które leżą w katalogu, z ich osobnymi PDF-ami.

    `pdf_aktualny` = PDF jest i ma treść obecnego dokumentu (`_pdf_pisma_aktualny`);
    po „Popraw” stary PDF ma jeszcze dawną treść, dopóki „Złóż PDF” nie zrobi go na nowo.
    `pdf_cudzy` = pod nazwą PDF-a leży plik, którego program nie zrobił albo który zmienił
    się po złożeniu (podpisana kopia, skan) — takiego „Złóż PDF” nie nadpisze.
    `pdf_nieczytelny` = PDF jest, ale nie da się go przeczytać (otwarty w programie, który
    nie pozwala nawet czytać) — „Złóż PDF” go nie ruszy, dopóki go brat nie zamknie.
    `rada` = wolna nazwa, pod którą odłożyć cudzy PDF (`_nazwa_dla_kopii`).
    """
    if not katalog.is_dir():
        return []
    nazwy = {s["id"]: s["nazwa_dokumentu"] for s in szablony.lista_skrocona()
             if s.get("poza_operatem")}
    wynik = []
    for identyfikator, nazwa in nazwy.items():
        docx = katalog / nazwa_dokumentu(identyfikator)
        if not docx.is_file():
            continue
        osobny = katalog / (docx.stem + ".pdf")
        pdf_jest = osobny.is_file()
        nasz = _osobny_programu(katalog, osobny) if pdf_jest else None
        wynik.append({"nazwa": nazwa, "docx": docx, "pdf": osobny, "pdf_jest": pdf_jest,
                      "pdf_aktualny": _pdf_pisma_aktualny(docx, osobny),
                      "pdf_cudzy": pdf_jest and nasz is False,
                      "pdf_nieczytelny": pdf_jest and nasz is None,
                      "rada": _nazwa_dla_kopii(katalog, docx.stem)})
    return wynik


# Podglądy pism leżą w osobnym podkatalogu podglądów operatu. Podgląd kafelka nazywa się
# jak plik bez rozszerzenia, a brat trzyma w katalogu operatu swoje dawne pismo zrobione
# ręcznie — `oswiadczenie_PINB.doc`, bo tak nazywał się jego plik. Ten sam podgląd dla obu
# znaczył, że wsad robił je po kolei w jedno miejsce i do urzędu szła treść dawnego pisma.
# To samo zderzenie było w katalogu roboczym wsadu LibreOffice'a — tam rozdziela je
# `pdf._grupy_bez_zderzen`.
PODGLADY_PISM = "poza_operatem"


def _podglad_pisma(docx: Path) -> Path:
    return PODGLADY / docx.parent.name / PODGLADY_PISM / (docx.stem + ".pdf")


def _tresc_podgladu(podglad: Path, odcisk: str) -> bytes | None:
    """Treść podglądu pisma, jeśli powstał z tej treści pisma — niesie w metadanych jej
    odcisk. Inaczej None.

    Data podglądu tego nie mówi: podgląd sprzed poprawki bywa nowszy od poprawionego
    pisma (katalog z laptopa, któremu zegar się spóźnia), a pismo przywrócone z kopii
    ma datę starszą od podglądu wersji, którą zastąpiło. PDF pisma zrobiony z takiego
    podglądu dostawał w metadane odcisk obecnego pisma i dawną treść — a wtedy nic już
    nie ostrzegało, że do urzędu idzie nie to pismo.

    Plik czytamy raz i odcisk sprawdzamy w tych samych bajtach, z których potem powstaje
    PDF pisma: podglądy w tle podmieniają plik w każdej chwili (`os.replace`), więc
    sprawdzenie pliku i osobny odczyt mogłyby trafić w dwa różne pliki.
    """
    if not odcisk:
        return None
    try:
        tresc = podglad.read_bytes()
    except OSError:
        return None
    return tresc if pdf.metadana(tresc, ODCISK_PISMA) == odcisk else None


def _podglad_z_tresci(docx: Path, odcisk: str) -> bool:
    """Czy podgląd pisma powstał z tej treści (`_tresc_podgladu`)."""
    return _tresc_podgladu(_podglad_pisma(docx), odcisk) is not None


# Co ile „Złóż PDF”, czekając na blokadę podglądów, zagląda, czy podgląd pisma już jest.
ZAGLADAJ_CO = 0.5


@contextmanager
def _blokada_albo_podglad(podglad: Path, odcisk: str):
    """Czeka na `_BLOKADA_PODGLADU`, a w trakcie czekania zagląda, czy podgląd pisma
    z tej treści już jest. Daje jego treść — wtedy blokady nie bierze — albo None:
    wtedy blokada jest nasza do końca bloku `with`.

    Podglądy w tle trzymają blokadę przez cały wsad, a ten potrafi stać na pliku brata
    do limitu strażnika (trzy minuty). Pismo idzie we wsadzie pierwsze i odcisk dostaje
    zaraz po swojej konwersji, więc „Złóż PDF” bierze je chwilę później, zamiast czekać
    na resztę wsadu z gotowym już podglądem pisma.
    """
    while not _BLOKADA_PODGLADU.acquire(timeout=ZAGLADAJ_CO):
        tresc = _tresc_podgladu(podglad, odcisk)
        if tresc is not None:
            yield tresc
            return
    try:
        yield None
    finally:
        _BLOKADA_PODGLADU.release()


def _ostempluj_podglad(docx: Path, podglad: Path, odcisk: str) -> None:
    """Wpisuje w świeżo zrobiony podgląd pisma odcisk treści, z której powstał — tylko gdy
    plik Worda nie zmienił się w trakcie konwersji. Nieudany wpis zostawia podgląd bez
    odcisku, czyli do zrobienia od nowa: nigdy podgląd z odciskiem innej treści."""
    if not odcisk or _odcisk_pliku(docx) != odcisk:
        return
    try:
        pdf.dopisz_metadane(podglad, {ODCISK_PISMA: odcisk})
    except Exception:
        pass


def _przeszkoda_osobnego(katalog: Path, cel: Path) -> str | None:
    """Dlaczego nie wolno zapisać nowego PDF-a pisma pod `cel` — albo None, gdy wolno:
    pliku nie ma albo to bajt w bajt PDF, który zrobił program (`_osobny_programu`)."""
    if not cel.exists():
        return None
    nasz = _osobny_programu(katalog, cel)
    if nasz is None:
        # nie wiadomo, czy to nasz plik — nadpisany, mógłby być podpisaną kopią brata
        return (f"„{cel.name}” nie powstał od nowa: nie da się go nawet przeczytać — jest "
                "pewnie otwarty w czytniku PDF albo w innym programie. Zamknij go i złóż "
                "jeszcze raz.")
    if nasz is False:
        return (f"„{cel.name}” nie powstał od nowa: pod tą nazwą leży plik, którego program "
                "nie zrobił albo który zmienił się po złożeniu (np. podpisana kopia albo "
                "skan), a pismo od tamtej pory się zmieniło. Nie nadpisałem go. Zmień mu "
                f"nazwę, np. na „{_nazwa_dla_kopii(katalog, cel.stem)}” — PDF-y, których "
                f"nazwa zaczyna się od „{cel.stem}”, nie wchodzą do operatu — a następne "
                "„Złóż PDF” zrobi nowy PDF pisma.")
    return None


def zrob_osobne_pdf(katalog: Path, zglos=None, bez_konwersji: bool = False) -> list[str]:
    """Robi osobne PDF-y dokumentów poza operatem. Zwraca komunikaty o tym, co się
    **nie** udało — operat i tak się złoży, a pismo poprawi się przy następnym razie.

    PDF bierzemy z podglądu (zwykle gotowy, bo podglądy robią się w tle zaraz po
    „Zapisz”) i przepuszczamy przez sklejanie jednego pliku: dostaje tytuł równy nazwie
    pliku, tak jak złożony operat dostaje numer roboty — po nim czytnik nazywa kartę.
    Podgląd bierzemy tylko taki, który powstał z obecnej treści pisma
    (`_tresc_podgladu`) — każdy inny robimy od nowa. Gotowy bierzemy **bez** blokady
    podglądów, tak jak `jako_pdf` bierze gotowe podglądy kafelków: sprawdzamy i sklejamy
    te same, raz przeczytane bajty, więc podmiana pliku w tle niczego nie pomiesza,
    a „Złóż PDF” nie czeka na wsad stojący na pliku brata (`_blokada_albo_podglad`).
    Konwersja idzie już pod blokadą, jak w `jako_pdf`.

    PDF-a, który ma treść obecnego pisma (`_pdf_pisma_aktualny`), **nie** robimy od nowa:
    wyszedłby taki sam, a pod tą nazwą brat może już trzymać kopię podpisaną albo
    zeskanowaną — nadpisanie jej byłoby ciche. Nowy PDF powstaje, gdy go nie ma albo
    treść pisma zmieniła się przez „Popraw”.

    `bez_konwersji` — składanie operatu właśnie padło, bo konwerter nie działa (Word
    stanął na oknie, którego nie widać, albo żadnego nie ma). Pismo z gotowym podglądem
    i tak powstaje, ale konwersji drugi raz nie zaczynamy: skończyłaby się tak samo,
    a przy zawieszonym Wordzie kosztowałaby drugi pełny limit czasu.

    PDF zapisujemy obok, pod nazwą roboczą, i dopiero gotowy podstawiamy pod właściwą
    (`os.replace`). Zapis urwany w połowie (pełny dysk) zostawiał w katalogu niedokończony
    plik ze świeżą datą — a taki uchodził potem za aktualny i nie powstawał już nigdy.
    PDF dostaje w metadanych odcisk pliku Worda (`ODCISK_PISMA`), liczony **przed**
    konwersją. Pismo zmienione w trakcie konwersji („Zapisz” z drugiej karty nie czeka na
    nią — pułapka 40) dawałoby PDF z nową treścią i odciskiem dawnej, a po wycofaniu
    poprawki taki PDF uchodziłby za aktualny. Dlatego po konwersji odcisk liczymy drugi
    raz i przy różnicy PDF-a nie robimy — brat dostaje komunikat, żeby złożyć jeszcze raz.

    Skrót gotowego pliku idzie do `operat.json` (`zapamietaj_osobny`): po nim poznajemy,
    że PDF pod tą nazwą jest nasz, a nie podpisana kopia czy skan. Cudzego PDF-a nie
    nadpisujemy także po poprawce pisma — szedł dotąd pod nóż bez śladu (to nie kosz) —
    ani takiego, którego nie da się przeczytać (nie wiadomo, czyj jest). Brat dostaje
    zdanie, jak go nazwać, żeby nie wszedł do operatu (`_kopia_pisma`). Sprawdzamy to
    **drugi raz tuż przed podmianą**, pod `_BLOKADA_OPISU`, razem z podmianą i wpisem
    skrótu: między pierwszym sprawdzeniem a końcem konwersji mijają sekundy, a przy
    wsadzie stojącym na pliku brata minuty — skan zapisany w tym czasie pod tą nazwą
    szedł pod nóż. Nazwa robocza jest własna dla każdego wywołania: dwa „Złóż PDF” naraz
    (podwójne kliknięcie, druga karta) pisały do jednej i skrót liczył się z pliku, który
    akurat pisało drugie — od tej pory PDF programu uchodził za cudzy.

    Pod tą samą blokadą sprawdzamy też, czy pismo jeszcze **jest**: „Popraw” w drugiej
    karcie, które zmienia rodzaj pracy, kasuje pismo i jego PDF w trakcie konwersji —
    a sprawdzenie „pliku nie ma, wolno” kładło potem PDF pisma, którego już nie ma, i nic
    by go nie sprzątnęło. `usun_dokumenty_programu` kasuje PDF tylko razem z pismem,
    a sprawdza go — w całości — pod tą samą blokadą, więc jedno z dwojga zawsze widzi
    drugie. Pismo, które zniknęło wcześniej — po liście pism, w trakcie czekania na
    podgląd — nie idzie do konwersji: Word nie otworzyłby pliku, którego nie ma, a brat
    czytał, że Word pewnie czeka z oknem, i szukał okna, którego nie ma, przy piśmie,
    którego program już nie robi. O piśmie, które zniknęło, nie mówimy nic — także nie
    obiecujemy jego PDF-a „przy następnym Złóż PDF”.

    Przy każdym piśmie najpierw zapamiętujemy ocenę PDF-a, który leży pod jego nazwą,
    i kopii pisma (`przypnij_pdf_pisma`): pismo zmienione poza programem — w Wordzie — nie
    przechodzi przez „Popraw”, które robi to przed każdą zmianą.
    """
    bledy = []
    for dokument in osobne(katalog):
        docx, cel = dokument["docx"], dokument["pdf"]
        przypnij_pdf_pisma(docx)
        if dokument["pdf_aktualny"]:
            continue
        przeszkoda = _przeszkoda_osobnego(katalog, cel)
        if przeszkoda:
            if docx.is_file():                # o piśmie, które zniknęło, nie mówimy nic
                bledy.append(przeszkoda)
            continue
        roboczy = cel.with_name(f"{cel.name}.{threading.get_ident()}.czesciowy")
        try:
            odcisk = _odcisk_pliku(docx)
            if not docx.is_file():
                continue                      # pisma już nie ma — „Popraw” w drugiej karcie
            podglad = _podglad_pisma(docx)
            tresc = _tresc_podgladu(podglad, odcisk)
            if tresc is None and bez_konwersji:
                if docx.is_file():
                    bledy.append(f"Z tego samego powodu nie powstał też „{cel.name}” — "
                                 "zrobi się przy następnym „Złóż PDF”.")
                continue
            if tresc is None:
                with _blokada_albo_podglad(podglad, odcisk) as gotowy:
                    # pod blokadą drugi raz: wsad mógł skończyć, zanim ją wzięliśmy
                    tresc = gotowy if gotowy is not None else _tresc_podgladu(podglad, odcisk)
                    if tresc is None and not docx.is_file():
                        continue              # zniknęło w trakcie czekania na podgląd
                    if tresc is None:
                        podglad.parent.mkdir(parents=True, exist_ok=True)
                        pdf.docx_na_pdf(docx, podglad)
                        if _odcisk_pliku(docx) != odcisk:
                            if docx.is_file():
                                bledy.append(f"„{cel.name}” nie powstał: „{docx.name}” "
                                             "zmienił się w trakcie robienia PDF-a — złóż "
                                             "PDF jeszcze raz.")
                            continue
                        _ostempluj_podglad(docx, podglad, odcisk)
                        tresc = podglad.read_bytes()
            pdf.polacz_pdf([tresc], roboczy, tytul=cel.stem, metadane={ODCISK_PISMA: odcisk})
            skrot = _skrot(roboczy.read_bytes())
            with _BLOKADA_OPISU:
                if not docx.is_file():
                    continue                  # pisma już nie ma — PDF-a też nie robimy
                przeszkoda = _przeszkoda_osobnego(katalog, cel)
                if przeszkoda:
                    bledy.append(przeszkoda)
                    continue
                os.replace(roboczy, cel)
                zapamietaj_osobny(katalog, cel.name, skrot, odcisk)
        except PermissionError:
            bledy.append(f"Nie udało się zapisać „{cel.name}” — jest otwarty "
                         "w czytniku PDF albo w innym programie. Zamknij go i złóż jeszcze raz.")
        except pdf.BrakKonwertera as blad:
            if docx.is_file():                # zniknięte w trakcie konwersji: nie ma o czym mówić
                bledy.append(f"„{docx.name}” nie zamienił się na PDF: {blad}")
        except OSError as blad:
            if zglos is not None:
                zglos(blad)
            bledy.append(f"Nie udało się zapisać „{cel.name}” na dysku — sprawdź, czy jest "
                         "na nim miejsce, i złóż jeszcze raz.")
        except Exception as blad:
            if not docx.is_file():
                continue                      # zniknęło w trakcie konwersji
            if zglos is not None:
                zglos(blad)                   # ślad do dane/bledy.log — wołający zna żądanie
            bledy.append(f"Nie udało się zrobić PDF-a z „{docx.name}”. Otwórz ten "
                         "plik w Wordzie i sprawdź, czy wyświetla się normalnie.")
        finally:
            try:
                roboczy.unlink(missing_ok=True)
            except OSError:
                pass
    return bledy


def _aktualny(cel: Path, zrodlo: Path) -> bool:
    return cel.exists() and cel.stat().st_mtime >= zrodlo.stat().st_mtime


def jako_pdf(plik: Path, w_tle: bool = False) -> Path:
    """PDF danego pliku — sam siebie dla .pdf, a dla Worda konwersja z pamięcią podręczną.

    Wynik konwersji leży poza katalogiem operatu, żeby brat nie musiał patrzeć
    na duplikaty i żeby sklejanie nie policzyło tego samego dokumentu dwa razy.
    `w_tle` — miniatura, a nie składanie (patrz `pdf.PRZERWA_PO_ZAWIESZENIU`).
    """
    if plik.suffix.lower() in ROZSZERZENIA_PDF:
        return plik

    cel = PODGLADY / plik.parent.name / (plik.stem + ".pdf")
    if _aktualny(cel, plik):
        return cel

    with _BLOKADA_PODGLADU:
        # Sprawdzamy drugi raz, już pod blokadą. Strona składania pobiera miniatury
        # równolegle, więc bez tego kilka wątków widziało „brak w pamięci podręcznej”
        # naraz i każdy uruchamiał własną konwersję tego samego pliku — czyli Worda
        # tyle razy, ile było żądań.
        if _aktualny(cel, plik):
            return cel
        cel.parent.mkdir(parents=True, exist_ok=True)
        return pdf.docx_na_pdf(plik, cel, w_tle=w_tle)


def przygotuj_podglady(katalog: Path) -> int:
    """Robi z góry PDF-y wszystkich dokumentów Worda w katalogu operatu.

    Wołane w tle zaraz po wygenerowaniu dokumentów. Bez tego pierwsze wejście na stronę
    składania czekało na konwersję każdego pliku po kolei — a to właśnie tam widać
    miniatury. Teraz konwersja dzieje się, gdy brat i tak jeszcze klika po formularzu.
    """
    # Dokumenty poza operatem też: ich osobny PDF przy „Złóż PDF” bierze się z podglądu,
    # więc konwersja w tej samej sesji Worda co reszta oszczędza jeden start Worda.
    # I idą **pierwsze**: wsad, w którym Word stanie na pliku dołożonym przez brata, kończy
    # się na tym pliku — a pismo na końcu wsadu nie dostawało wtedy podglądu nigdy, i każde
    # „Złóż PDF” obiecywało je „przy następnym razie”. Pismo robi program z formatki, którą
    # znamy, więc na nim wsad nie stanie.
    #
    # Podgląd pisma jest aktualny, gdy powstał z obecnej treści (`_podglad_z_tresci`),
    # a nie gdy jest nowszy od pliku — z niego robi się PDF, który idzie do urzędu.
    pisma = [d["docx"] for d in osobne(katalog)]
    do_zrobienia = [(p, _podglad_pisma(p) if p in pisma
                     else PODGLADY / katalog.name / (p.stem + ".pdf"))
                    for p in pisma + pliki(katalog) if p.suffix.lower() in ROZSZERZENIA_WORD]
    do_zrobienia = [(z, c) for z, c in do_zrobienia
                    if not (_podglad_z_tresci(z, _odcisk_pliku(z)) if z in pisma
                            else _aktualny(c, z))]
    if not do_zrobienia:
        return 0
    with _BLOKADA_PODGLADU:
        # Listę filtrujemy drugi raz, już pod blokadą: między spisaniem plików a wzięciem
        # zamka poprawianie operatu mogło sprzątnąć odznaczony dokument — konwersja
        # skasowanego pliku by padła, a jego podgląd wróciłby zza grobu.
        do_zrobienia = [(z, c) for z, c in do_zrobienia if z.is_file()]
        # Odcisk pisma liczymy przed konwersją, a dostaje go tylko podgląd, który wsad
        # właśnie zrobił (`po_kazdym`) — zaraz po jego konwersji, a nie po całym wsadzie:
        # „Złóż PDF” bierze gotowy podgląd bez czekania na resztę (`_blokada_albo_podglad`).
        # Dawny podgląd, którego wsad nie zrobił od nowa (Word stanął wcześniej), zostaje
        # ze swoim odciskiem, więc za podgląd obecnej treści nie uchodzi.
        odciski = {zrodlo: _odcisk_pliku(zrodlo) for zrodlo, _ in do_zrobienia
                   if zrodlo in pisma}

        def ostempluj(numer: int) -> None:
            zrodlo, cel = do_zrobienia[numer]
            if zrodlo in odciski and cel.exists():
                _ostempluj_podglad(zrodlo, cel, odciski[zrodlo])

        return len(pdf.docx_na_pdf_wsad(do_zrobienia, po_kazdym=ostempluj))


def usun_podglady(katalog: Path | str) -> None:
    """Kasuje podglądy jednego operatu. Przyjmuje katalog albo samą jego nazwę.

    Nazwa jest tu potrzebna, bo operat bywa kasowany z historii wtedy, gdy jego
    katalogu już nie ma — a podglądy zostają i nikt po nich nie sprząta.
    """
    import shutil
    nazwa = katalog.name if isinstance(katalog, Path) else str(katalog)
    if nazwa:
        shutil.rmtree(PODGLADY / nazwa, ignore_errors=True)


def sprzataj_podglady() -> int:
    """Kasuje podglądy operatów, których już nie ma w `wyniki/`. Zwraca ile usunięto.

    Program sprząta podglądy, gdy operat kasuje się przyciskiem — ale brat **przenosi
    gotowe operaty na dysk archiwalny Eksploratorem**, a o tym program się nie dowiaduje.
    PDF-y podglądów zostawały wtedy na zawsze: katalog `dane/podglad/` rósł mimo
    znikających operatów.

    Wołane przy każdym starcie programu, z tego samego powodu co sprzątanie kopii:
    ma działać u kogoś, kto niczego nie kasuje w programie, tylko robi porządki
    w Eksploratorze.

    Podgląd odtwarza się sam przy następnym wejściu na stronę składania, więc jedyne
    ryzyko pomyłki to jedna konwersja więcej — nie utrata danych.
    """
    import shutil
    usuniete = 0
    for katalog in PODGLADY.iterdir() if PODGLADY.is_dir() else []:
        if katalog.is_dir() and not (WYNIKI / katalog.name).is_dir():
            shutil.rmtree(katalog, ignore_errors=True)
            usuniete += 1
    return usuniete


def _okno_katalogu(nazwa: str):
    """Uchwyt okna Eksploratora pokazującego dany katalog (albo None).

    Okna folderów mają klasę `CabinetWClass`, a nazwa katalogu jest w tytule. Numery
    operatów („001.2026”) są na tyle charakterystyczne, że nie trafimy w cudze okno.
    """
    import win32gui

    znalezione = []

    def sprawdz(uchwyt, _):
        if (win32gui.GetClassName(uchwyt) == "CabinetWClass"
                and win32gui.IsWindowVisible(uchwyt)
                and nazwa in win32gui.GetWindowText(uchwyt).lower()):
            znalezione.append(uchwyt)

    win32gui.EnumWindows(sprawdz, None)
    return znalezione[0] if znalezione else None


def _konsole_na_spod(win32gui, win32con) -> None:
    """Odsuwa czarne okno serwera na sam spód kolejki okien.

    O wysunięcie Eksploratora prosi **nasz** proces, więc Windows wciąga jego konsolę
    do kolejki aktywacji: po zamknięciu katalogu na wierzch potrafi wyjść czarne okno
    zamiast przeglądarki, w której brat pracował. Konsola nie jest mu do niczego
    potrzebna poza zamknięciem programu, więc jej miejsce jest na spodzie.

    `SWP_NOACTIVATE` jest tu istotne: przesuwamy okno w kolejce, ale go nie aktywujemy.
    """
    try:
        import win32console
        konsola = win32console.GetConsoleWindow()
    except Exception:
        return
    if not konsola:                       # uruchomienie bez konsoli (pythonw, usługa)
        return
    try:
        win32gui.SetWindowPos(
            konsola, win32con.HWND_BOTTOM, 0, 0, 0, 0,
            win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE)
    except Exception:
        pass


def _na_pierwszy_plan(katalog: Path) -> None:
    """Wyciąga okno otwartego katalogu przed pozostałe okna.

    Windows **nie pozwala** procesowi w tle zabrać pierwszego planu, a nasz serwer
    właśnie takim procesem jest: aktywna jest przeglądarka, nie uvicorn. Bez tego
    Eksplorator otwiera się za oknem przeglądarki i miga tylko na pasku zadań —
    z punktu widzenia brata „przycisk nic nie zrobił”. (Sprawdzone: przez trasę HTTP
    okno nigdy nie wychodziło na wierzch, choć ten sam `os.startfile` wywołany
    z świeżo uruchomionego skryptu wychodził — bo tamten proces miał prawo do planu).

    Obejście: podpinamy swoją kolejkę wejścia pod wątek okna, które plan ma teraz,
    i dopiero wtedy prosimy o wysunięcie. Chodzi w osobnym wątku, bo okno Eksploratora
    pojawia się z opóźnieniem, a odpowiedź HTTP nie ma na co czekać.
    """
    import time

    try:
        import win32con
        import win32gui
        import win32process
    except ImportError:
        return                                 # bez pywin32 zostaje zachowanie jak dotąd

    nazwa = katalog.name.lower()
    koniec = time.monotonic() + 3.0            # tyle wystarcza na start Eksploratora
    while time.monotonic() < koniec:
        try:
            uchwyt = _okno_katalogu(nazwa)
        except Exception:
            return
        if uchwyt:
            podpiete = False
            watek_aktywnego = watek_celu = 0
            try:
                aktywne = win32gui.GetForegroundWindow()
                watek_aktywnego = win32process.GetWindowThreadProcessId(aktywne)[0]
                watek_celu = win32process.GetWindowThreadProcessId(uchwyt)[0]
                if watek_aktywnego and watek_aktywnego != watek_celu:
                    podpiete = bool(win32process.AttachThreadInput(
                        watek_aktywnego, watek_celu, True))
                win32gui.ShowWindow(uchwyt, win32con.SW_RESTORE)   # gdy był zminimalizowany
                win32gui.BringWindowToTop(uchwyt)
                win32gui.SetForegroundWindow(uchwyt)
                _konsole_na_spod(win32gui, win32con)
            except Exception:
                # SetForegroundWindow potrafi odmówić i to nie jest awaria programu —
                # katalog jest otwarty, tyle że w tle.
                pass
            finally:
                if podpiete:
                    try:
                        win32process.AttachThreadInput(watek_aktywnego, watek_celu, False)
                    except Exception:
                        pass
            return
        time.sleep(0.15)


def _wysun_po_cichu(katalog: Path) -> None:
    """Opakowanie wątku: wysuwanie okna to kosmetyka i nie ma prawa nic wypisać.

    Wyjątek w wątku roboczym nie przewróciłby programu, ale wysypałby bratu do konsoli
    angielski ślad stosu — a to jest dokładnie to, czego w tym programie nie robimy.
    """
    try:
        _na_pierwszy_plan(katalog)
    except Exception:
        pass


def otworz_w_systemie(sciezka: Path) -> None:
    """Otwiera katalog w Eksploratorze (albo odpowiedniku na Linuksie/macOS).

    Program chodzi na komputerze użytkownika, więc „serwer” i „biurko” to ta sama
    maszyna — okno otworzy się tam, gdzie siedzi brat. Nie czekamy na zamknięcie
    okna, więc `Popen` bez `wait()`.
    """
    import subprocess
    import sys

    if sys.platform == "win32":
        os.startfile(sciezka)                                    # noqa: S606 (tylko Windows)
        # Wysunięcie okna nie może przewrócić otwierania katalogu: gdy zawiedzie
        # (brak pywin32, inna wersja Windowsa), katalog i tak jest otwarty — po prostu
        # w tle, czyli tak jak było wcześniej.
        try:
            threading.Thread(target=_wysun_po_cichu, args=(sciezka,), daemon=True).start()
        except Exception:
            pass
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(sciezka)])
    else:
        subprocess.Popen(["xdg-open", str(sciezka)])
