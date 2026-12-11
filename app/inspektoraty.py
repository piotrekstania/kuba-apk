"""Powiatowe inspektoraty nadzoru budowlanego — adresaci oświadczenia do PINB.

Skąd lista. Ogólnopolskiego wykazu PINB z adresami w jednym miejscu nie ma, więc
składamy go z dwóch oficjalnych źródeł, oba bez logowania i bez klucza:

* **słownik GUNB z systemu c-KOB** (`ckob_nb_pinb`, ok. 100 KB) mówi, który inspektorat
  jest właściwy dla którego powiatu — po kodzie TERYT. Tym samym słownikiem c-KOB wskazuje
  PINB dla obiektu, więc zna też inspektoraty wspólne dla dwóch powiatów (Chorzów
  obsługuje Świętochłowice, Rybnik — powiat rybnicki, Olecko — gołdapski). Adresów nie ma;
* **Katalog Podmiotów Publicznych** (Centralny Ośrodek Informatyki, dane.gov.pl, zbiór
  3520, co miesiąc nowy plik CSV, ok. 47 MB) daje nazwę urzędu i adres siedziby.

Łączy je `polacz`. Lista jedzie z programem w `szablony/inspektoraty_nadzoru.json`
(buduje ją `narzedzia/zbuduj_liste_pinb.py`, tym samym kodem) i przy starcie trafia do
bazy, więc działa od pierwszego uruchomienia i bez internetu. Przycisk w Ustawieniach
odświeża ją prosto ze źródeł, w tle i z paskiem postępu — plik ma 47 MB, a w terenie
łącze bywa słabe. Gdy któreś źródło zawiedzie albo zmieni układ, w bazie zostaje to,
co było: nową listę zapisujemy dopiero wtedy, gdy jest cała.

Adres z listy jest tylko **podpowiedzią** do pola adresata: do pisma wchodzi to, co stoi
w polu, więc pomyłkę w źródle da się poprawić w formularzu.

**Tylko biblioteka standardowa** (jak `teryt.py`) — moduł nie potrzebuje niczego z pip.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import threading
import unicodedata
import urllib.request
from datetime import datetime
from typing import Any, Callable

from . import db
from .config import SZABLONY

PLIK = "inspektoraty_nadzoru.json"
URL_SLOWNIK = "https://c-kob.gunb.gov.pl/api/dictionaries?codes=ckob_nb_pinb&archival=false"
URL_ZASOBY = "https://api.dane.gov.pl/1.4/datasets/3520/resources?per_page=20&sort=-data_date"
LIMIT_CZASU = 60                # na jedno czytanie z sieci, nie na całe pobieranie
# Tyle inspektoratów musi przyjść, żeby uznać źródło za całe (jest ich ok. 376 na 380
# powiatów). Mniej = urwany plik albo zmieniony układ — wtedy zostaje stara lista.
NAJMNIEJ = 300

ZRODLO = ("słownik GUNB (c-KOB) i Katalog Podmiotów Publicznych "
          "(dane.gov.pl, zbiór 3520)")
PRZEDROSTEK = "Powiatowy Inspektorat Nadzoru Budowlanego"

WOJEWODZTWA = {
    "02": "dolnośląskie", "04": "kujawsko-pomorskie", "06": "lubelskie", "08": "lubuskie",
    "10": "łódzkie", "12": "małopolskie", "14": "mazowieckie", "16": "opolskie",
    "18": "podkarpackie", "20": "podlaskie", "22": "pomorskie", "24": "śląskie",
    "26": "świętokrzyskie", "28": "warmińsko-mazurskie", "30": "wielkopolskie",
    "32": "zachodniopomorskie",
}

KOLUMNY = ("Nazwa podmiotu", "Status", "Typ podmiotu", "Podtyp podmiotu", "REGON",
           "Województwo siedziby", "Powiat siedziby", "Miasto siedziby",
           "Kod pocztowy siedziby", "Poczta siedziby", "Ulica siedziby",
           "Numer budynku siedziby", "Numer lokalu siedziby", "Adresy elektroniczne (ESP)")

# Usterki w Katalogu, sprawdzone w ogłoszeniach o naborze (nabory.kprm.gov.pl) i BIP-ach.
# Każda poprawka działa tylko dopóty, dopóki Katalog podaje **dokładnie** ten sam błędny
# wpis (`jest`) — gdy go poprawi albo urząd się przeniesie, bierzemy to, co mówi Katalog.
POPRAWKI_ADRESU = {
    # Katalog gubi ulicę — został sam numer 4
    "531421331": {"jest": "|4||48-100|Głubczyce|",
                  "ulica": "ul. Powstańców 4", "kod": "48-100", "miejscowosc": "Głubczyce"},
    # siedziba we wsi Milcz, poczta w Chodzieży — Katalog poczty nie podaje
    "570798350": {"jest": "|4b||64-800|Milcz|",
                  "ulica": "Milcz 4b", "kod": "64-800", "miejscowosc": "Chodzież"},
    # Poniższe wyszły z porównania z kartami katalogu BIP i wykazami WINB-ów, a każdą
    # sprawdzono na stronie samego inspektoratu (10.12.2026). W 17 innych sporach rację
    # miał Katalog — adresy z kart bywają starsze niż przeprowadzka.
    # Sokołów Podlaski: BIP PINB i karta BIP — 3A pok. 19; numeru 4 nie podaje nikt
    "711587182": {"jest": "ul. Oleksiaka Wichury|4||08-300|Sokołów Podlaski|",
                  "ulica": "ul. Oleksiaka Wichury 3A pok. 19", "kod": "08-300",
                  "miejscowosc": "Sokołów Podlaski"},
    # Lwówek Śląski: BIP PINB i wykaz WINB Wrocław — 25D, nie 25 A
    "230826791": {"jest": "al. Wojska Polskiego|25 A||59-600|Lwówek Śląski|",
                  "ulica": "al. Wojska Polskiego 25D", "kod": "59-600",
                  "miejscowosc": "Lwówek Śląski"},
    # Inowrocław: BIP PINB, wykaz WINB Bydgoszcz i nabór z 08.2026 — 38, nie 28
    "092380040": {"jest": "al. Ratuszowa|28||88-100|Inowrocław|",
                  "ulica": "al. Ratuszowa 38", "kod": "88-100", "miejscowosc": "Inowrocław"},
    # Siedlce (powiat): wszystkie teksty PINB i rejestr adresów — kod 08-110
    "711586969": {"jest": "ul. Józefa Piłsudskiego|40||08-100|Siedlce|",
                  "ulica": "ul. Józefa Piłsudskiego 40", "kod": "08-110",
                  "miejscowosc": "Siedlce"},
    # Kędzierzyn-Koźle: BIP PINB — kod 47-220 (ulica Damrota w ogóle nie ma 47-224)
    "531421360": {"jest": "ul. Konstantego Damrota|30||47-224|Kędzierzyn-Koźle|",
                  "ulica": "ul. Konstantego Damrota 30", "kod": "47-220",
                  "miejscowosc": "Kędzierzyn-Koźle"},
    # Częstochowa (powiat): spis PNA i najnowsze pisma PINB — cała ul. Sobieskiego to 42-217
    "151405783": {"jest": "ul. Jana III Sobieskiego|9||42-200|Częstochowa|",
                  "ulica": "ul. Jana III Sobieskiego 9", "kod": "42-217",
                  "miejscowosc": "Częstochowa"},
    # Choszczno: BIP PINB i nabór z 10.2025 — 27A
    "811792476": {"jest": "ul. Bolesława Chrobrego|27||73-200|Choszczno|",
                  "ulica": "ul. Bolesława Chrobrego 27A", "kod": "73-200",
                  "miejscowosc": "Choszczno"},
    # Goleniów: BIP PINB (11.2026) i wykaz WINB Szczecin — lokal 9A, nie 49A
    "811792128": {"jest": "ul. Stanisława Mikołajczyka|42|49A|72-100|Goleniów|",
                  "ulica": "ul. Stanisława Mikołajczyka 42/9A", "kod": "72-100",
                  "miejscowosc": "Goleniów"},
    # powiat koszaliński: Katalog daje budynek inspektoratu **miejskiego** (Andersa 34),
    # a ogłoszenia o naborze samego urzędu (2021, 2022, 09.2025) — siedzibę w starostwie,
    # z tym samym telefonem, który Katalog ma przy tym wpisie
    "330980566": {"jest": "ul. Władysława Andersa|34||75-626|Koszalin|",
                  "ulica": "ul. Racławicka 13", "kod": "75-620", "miejscowosc": "Koszalin"},
}
POPRAWKI_NAZWY = {
    # Jaworzno to inne miasto, w innym województwie — adres jest z Jawora
    "390682320": ("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO W JAWORZNIE",
                  "Powiatowy Inspektorat Nadzoru Budowlanego w Jaworze"),
    # samo „w Krakowie” myli się z inspektoratem miejskim (ul. Wielicka)
    "351595375": ("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO W KRAKOWIE",
                  "Powiatowy Inspektorat Nadzoru Budowlanego dla Powiatu Krakowskiego "
                  "Ziemskiego w Krakowie"),
    "811865867": ("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO POWIAT POLICE",
                  "Powiatowy Inspektorat Nadzoru Budowlanego w Policach"),
    "014990859": ("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO WARSZAWSKI ZACHODNI",
                  "Powiatowy Inspektorat Nadzoru Budowlanego Powiatu Warszawskiego "
                  "Zachodniego"),
}


class BladPobierania(RuntimeError):
    """Źródło nie odpowiedziało albo oddało coś innego niż zwykle — lista zostaje stara."""


class Przerwane(Exception):
    """Brat kliknął „Przerwij” — nic się nie zapisuje, lista zostaje stara."""


_stop = threading.Event()


# --- pobieranie ------------------------------------------------------------------

def _pobierz_json(adres: str) -> Any:
    zadanie = urllib.request.Request(adres, headers={"Accept": "application/json"})
    with urllib.request.urlopen(zadanie, timeout=LIMIT_CZASU) as odpowiedz:
        return json.loads(odpowiedz.read().decode("utf-8"))


def czytaj_slownik(dane: Any) -> list[dict[str, Any]]:
    """Wpisy słownika GUNB: `{klucz, nazwa, powiaty}` — bez archiwalnych i testowych."""
    try:
        wpisy = dane[0]["entries"]
    except (KeyError, IndexError, TypeError) as blad:
        raise BladPobierania("Słownik inspektoratów GUNB przyszedł w innym układzie niż zwykle "
                             "— lista zostaje bez zmian.") from blad
    wynik = []
    for wpis in wpisy if isinstance(wpisy, list) else []:
        # „isArchvial” to literówka w samym API GUNB — sprawdzamy obie pisownie
        if not isinstance(wpis, dict) or wpis.get("isArchvial") or wpis.get("isArchival"):
            continue
        powiaty = [str(t) for t in wpis.get("teryts") or []
                   if re.fullmatch(r"\d{4}", str(t)) and str(t) != "0000"]
        if powiaty:
            wynik.append({"klucz": str(wpis.get("dictionaryEntryCode") or ""),
                          "nazwa": " ".join(str(wpis.get("value") or "").split()),
                          "powiaty": powiaty})
    if len(wynik) < NAJMNIEJ:
        raise BladPobierania(f"Słownik GUNB podał tylko {len(wynik)} inspektoratów — wygląda na "
                             "urwany. Lista zostaje bez zmian; spróbuj później.")
    return wynik


def pobierz_slownik() -> list[dict[str, Any]]:
    try:
        dane = _pobierz_json(URL_SLOWNIK)
    except Exception as blad:
        raise BladPobierania("Nie udało się pobrać słownika inspektoratów z GUNB (c-KOB). "
                             "Sprawdź, czy komputer ma internet.") from blad
    return czytaj_slownik(dane)


def czytaj_katalog(strumien) -> list[dict[str, str]]:
    """Wiersze powiatowych inspektoratów z pliku Katalogu Podmiotów Publicznych.

    Plik ma ok. 88 tys. wierszy wszystkich podmiotów publicznych; czytamy go strumieniem
    i zostawiamy kilkaset. Inny nagłówek niż zwykle = błąd, a nie pusta lista.
    """
    czytnik = csv.reader(strumien, delimiter=";")
    try:
        naglowek = next(czytnik)
    except StopIteration:
        raise BladPobierania("Plik Katalogu Podmiotów Publicznych jest pusty.") from None
    indeks = {nazwa.strip().lstrip("﻿"): nr for nr, nazwa in enumerate(naglowek)}
    brakuje = [nazwa for nazwa in KOLUMNY if nazwa not in indeks]
    if brakuje:
        raise BladPobierania("Katalog Podmiotów Publicznych ma inny układ niż zwykle (brak "
                             f"kolumn: {', '.join(brakuje)}) — lista zostaje bez zmian.")
    wynik = []
    for wiersz in czytnik:
        if len(wiersz) < len(naglowek):
            continue
        if (wiersz[indeks["Typ podmiotu"]] != "inspektoraty nadzoru budowlanego"
                or wiersz[indeks["Podtyp podmiotu"]] != "powiatowe"):
            continue
        wynik.append({nazwa: wiersz[indeks[nazwa]].strip() for nazwa in KOLUMNY})
    return wynik


class _Licznik(io.RawIOBase):
    """Strumień z sieci, który po drodze liczy bajty (pasek postępu) i słucha „Przerwij”."""

    def __init__(self, zrodlo, krok: Callable[[int], None] | None):
        self._zrodlo, self._krok = zrodlo, krok
        self.przeczytane = 0

    def readable(self) -> bool:
        return True

    def readinto(self, bufor) -> int:
        if _stop.is_set():
            raise Przerwane()
        dane = self._zrodlo.read(len(bufor))
        bufor[:len(dane)] = dane
        self.przeczytane += len(dane)
        if self._krok:
            self._krok(len(dane))
        return len(dane)


def pobierz_katalog(rozmiar: Callable[[int], None] | None = None,
                    krok: Callable[[int], None] | None = None
                    ) -> tuple[list[dict[str, str]], str]:
    """(wiersze PINB z najnowszego Katalogu, dzień, na który jest aktualny).

    `rozmiar` dostaje rozmiar pliku w bajtach, zanim pobieranie ruszy, `krok` — ile
    bajtów przyszło od ostatniego razu.
    """
    try:
        zasoby = _pobierz_json(URL_ZASOBY)
        # Pole „format” bywa „txt”, choć plik to i tak CSV — liczy się rozszerzenie pliku.
        # Starsze miesiące bywały w xlsx; tych nie czytamy.
        zasob = next(z["attributes"] for z in zasoby["data"]
                     if str(z["attributes"].get("file_url") or "").lower().endswith(".csv"))
        adres = zasob.get("download_url") or zasob["file_url"]
        stan_na = str(zasob.get("data_date") or "")[:10]
        wielkosc = int(zasob.get("file_size") or 0)
    except Exception as blad:
        raise BladPobierania("Nie udało się znaleźć Katalogu Podmiotów Publicznych na "
                             "dane.gov.pl. Sprawdź, czy komputer ma internet.") from blad
    try:
        with urllib.request.urlopen(adres, timeout=LIMIT_CZASU) as odpowiedz:
            zapowiedziane = int(odpowiedz.headers.get("Content-Length") or 0)
            if rozmiar:
                rozmiar(zapowiedziane or wielkosc)
            licznik = _Licznik(odpowiedz, krok)
            tekst = io.TextIOWrapper(io.BufferedReader(licznik), encoding="utf-8", newline="")
            wiersze = czytaj_katalog(tekst)
        # Serwer, który zamknie połączenie w połowie, nie zawsze daje błąd: `read` oddaje
        # wtedy po prostu koniec pliku. Bez tego sprawdzenia urwany Katalog uchodziłby
        # za cały — a w nim brakuje adresów i (gorzej) części urzędów do porównania.
        if zapowiedziane and licznik.przeczytane < zapowiedziane:
            raise BladPobierania("Pobieranie Katalogu Podmiotów Publicznych urwało się "
                                 f"(przyszło {licznik.przeczytane * 100 // zapowiedziane}% "
                                 "pliku) — lista zostaje bez zmian. Spróbuj jeszcze raz.")
    except (BladPobierania, Przerwane):
        raise
    except Exception as blad:
        raise BladPobierania("Pobieranie Katalogu Podmiotów Publicznych przerwało się (to plik "
                             "ok. 47 MB) — spróbuj jeszcze raz.") from blad
    return wiersze, stan_na


# --- łączenie ----------------------------------------------------------------------

def _bez_ogonkow(tekst: str) -> str:
    tekst = tekst.replace("ł", "l").replace("Ł", "L")
    tekst = "".join(z for z in unicodedata.normalize("NFKD", tekst)
                    if not unicodedata.combining(z))
    return " ".join(tekst.upper().replace("-", " - ").replace("–", " - ").split())


def _nazwa_urzedu(nazwa_organu: str) -> str:
    """Słownik GUNB nazywa **organ** („Powiatowy Inspektor…”), a pismo idzie do urzędu."""
    return re.sub(r"\bInspektor\b", "Inspektorat", nazwa_organu)


_MALE = {"w", "we", "dla", "na", "nad", "prawach", "i", "z", "ze", "pod"}


def pisownia(nazwa: str) -> str:
    """„POWIATOWY INSPEKTORAT … W BIELSKU-BIAŁEJ” → „Powiatowy Inspektorat … w Bielsku-Białej”.

    Katalog pisze nazwy wersalikami. Wielką literą zaczyna się każde słowo poza
    przyimkami — także człony nazw miast po dywizie; „m. st.” to „m.st.”, w „na prawach
    powiatu” powiat jest pospolity, a samotny dywiz między słowami to półpauza.
    """
    slowa = []
    for numer, slowo in enumerate(nazwa.split()):
        male = slowo.lower()
        if slowo in ("-", "–"):
            slowa.append("–")
        elif male in ("m.", "st.", "m.st.") or (numer and male in _MALE):
            slowa.append(male)
        else:
            slowa.append("-".join(czesc[:1].upper() + czesc[1:].lower()
                                  for czesc in slowo.split("-")))
    tekst = " ".join(slowa).replace("m. st.", "m.st.")
    return tekst.replace("na prawach Powiatu", "na prawach powiatu")


def _surowy_adres(wiersz: dict[str, str]) -> str:
    return "|".join(wiersz[k] for k in ("Ulica siedziby", "Numer budynku siedziby",
                                         "Numer lokalu siedziby", "Kod pocztowy siedziby",
                                         "Miasto siedziby", "Poczta siedziby"))


_RODZAJE_ULIC = ("Aleja", "Aleje", "Plac", "Rynek", "Osiedle", "Skwer", "Bulwar")


def _ulica(ulica: str) -> str:
    """Katalog dokleja czasem „ul.” do nazwy, która sama mówi, czym jest: „ul. Aleja Leśna”,
    „al. Aleje Jana Pawła II”, „pl. Plac Zwycięstwa”. Na kopercie zostaje sama nazwa."""
    ulica = " ".join(ulica.split())
    przedrostek, _, reszta = ulica.partition(" ")
    if przedrostek.lower() in ("ul.", "al.", "pl.", "os.") and \
            reszta.split(" ", 1)[0] in _RODZAJE_ULIC:
        ulica = reszta
    return re.sub(r'"([^"]+)"', "„\\1”", ulica)


def _adres(wiersz: dict[str, str]) -> tuple[str, str, str]:
    """(pierwsza linijka adresu, kod pocztowy, miejscowość poczty)."""
    poprawka = POPRAWKI_ADRESU.get(wiersz["REGON"])
    if poprawka and poprawka["jest"] == _surowy_adres(wiersz):
        return poprawka["ulica"], poprawka["kod"], poprawka["miejscowosc"]
    numer = wiersz["Numer budynku siedziby"]
    if wiersz["Numer lokalu siedziby"]:
        numer += "/" + wiersz["Numer lokalu siedziby"]
    miasto = wiersz["Miasto siedziby"]
    # bez ulicy (siedziba we wsi) adres to „Miejscowość numer”
    pierwsza = " ".join(f"{_ulica(wiersz['Ulica siedziby']) or miasto} {numer}".split())
    return pierwsza, wiersz["Kod pocztowy siedziby"], wiersz["Poczta siedziby"] or miasto


def _nazwa(wiersz: dict[str, str]) -> str:
    poprawka = POPRAWKI_NAZWY.get(wiersz["REGON"])
    if poprawka and poprawka[0] == " ".join(wiersz["Nazwa podmiotu"].split()):
        return poprawka[1]
    return pisownia(wiersz["Nazwa podmiotu"])


def _obszar(powiaty: list[str], nazwy: dict[str, str]) -> str:
    """„powiat pszczyński”, „miasto Tychy” — czym się inspektorat zajmuje, z TERC-u."""
    czesci = []
    for kod in powiaty:
        nazwa = nazwy.get(kod, "")
        if nazwa:
            czesci.append(f"powiat {nazwa}" if nazwa[:1].islower() else f"miasto {nazwa}")
    return ", ".join(czesci)


_MIEJSKI = re.compile(r"\bMIAST|GRODZK|M\. ?ST\.|NA PRAWACH POWIATU|W MIESCIE")
# słowa, które są w nazwie każdego inspektoratu i niczego nie rozróżniają
_WSPOLNE = {"POWIATOWY", "INSPEKTOR", "INSPEKTORAT", "NADZORU", "BUDOWLANEGO", "W", "WE",
            "DLA", "-", "POWIATU", "POWIAT", "POWIECIE", "MIASTA", "NA", "PRAWACH",
            "M.", "ST."}


def _miejski(wiersz: dict[str, str]) -> bool:
    esp = wiersz["Adresy elektroniczne (ESP)"].upper()
    return bool(_MIEJSKI.search(_bez_ogonkow(wiersz["Nazwa podmiotu"]))) or "-M-" in esp \
        or "GRODZK" in esp


def _podobienstwo(a: str, b: str) -> float:
    """Jaka część wyróżniających słów obu nazw się zgadza. Słowa liczą się za zgodne, gdy
    mają wspólny początek co najmniej 5 liter — „Grudziądzu” i „grudziądzkiego” to ta sama
    miejscowość w dwóch formach."""
    slowa_a = {s for s in _bez_ogonkow(a).split() if s not in _WSPOLNE}
    slowa_b = {s for s in _bez_ogonkow(b).split() if s not in _WSPOLNE}
    if not slowa_a or not slowa_b:
        return 0.0

    def zgodne(x: str, y: str) -> bool:
        n = 0
        while n < min(len(x), len(y)) and x[n] == y[n]:
            n += 1
        return x == y or n >= 5

    trafione = sum(1 for s in slowa_a if any(zgodne(s, t) for t in slowa_b))
    return trafione / max(len(slowa_a), len(slowa_b))


def polacz(wpisy: list[dict[str, Any]], wiersze: list[dict[str, str]],
           powiaty_teryt: dict[tuple[str, str], str]) -> tuple[list[dict[str, Any]], list[str]]:
    """Łączy słownik GUNB (który PINB dla którego powiatu) z Katalogiem (adresy).

    `powiaty_teryt` = {(kod województwa, nazwa powiatu z TERC-u): kod powiatu} — Katalog
    podaje powiat siedziby nazwą w tej samej konwencji co TERC. Kolejno, każdy krok tylko
    dla tego, czego poprzedni nie rozstrzygnął:

    1. ta sama nazwa (organ → urząd, bez ogonków i wielkości liter);
    2. siedziba w powiecie, którym inspektorat się zajmuje — a gdy w mieście na prawach
       powiatu siedzą dwa (miejski i powiatu ziemskiego), miejski poznajemy po nazwie
       albo adresie skrytki ESP;
    3. podobieństwo nazw w tym samym województwie („w Grudziądzu” — „powiatu
       grudziądzkiego”);
    4. eliminacja: w województwie został jeden wpis bez pary i jeden adres — to para.

    Zwraca (rekordy, uwagi). Wpis bez pary też jest rekordem (z nazwą, bez adresu):
    podpowiedź urzędu dla powiatu jest cenniejsza niż jej brak.

    Każdy krok przepuszcza tylko pary, które **mogą** być prawdziwe (`pasuje`): urząd siedzi
    w tym samym województwie, a w mieście, w którym siedzą dwa, miejski idzie do miasta,
    a ziemski do powiatu. Dziś pary wychodzą i bez tego — ale Katalog wychodzi co miesiąc
    i wystarczy, że zmieni nazwę jednego z dwóch płockich urzędów, żeby krok pierwszy
    zamienił je adresami, a nic by tego nie zgłosiło.
    """
    kody_woj = {nazwa: kod for kod, nazwa in WOJEWODZTWA.items()}
    nazwy_powiatow = {kod: nazwa for (_, nazwa), kod in powiaty_teryt.items()}
    aktywne = [dict(w) for w in wiersze if w.get("Status", "ACTIVE") == "ACTIVE"]
    w_powiecie: dict[str, int] = {}
    for wiersz in aktywne:
        wojewodztwo = kody_woj.get(wiersz["Województwo siedziby"].lower(), "")
        wiersz["_woj"] = wojewodztwo
        wiersz["_powiat"] = powiaty_teryt.get((wojewodztwo, wiersz["Powiat siedziby"]), "")
        if wiersz["_powiat"]:
            w_powiecie[wiersz["_powiat"]] = w_powiecie.get(wiersz["_powiat"], 0) + 1

    para: dict[str, dict[str, str]] = {}
    zajete: set[int] = set()

    def miejski_wpis(wpis) -> bool:
        return int(wpis["powiaty"][0][2:]) >= 61          # 61+ to miasta na prawach powiatu

    def pasuje(wpis, wiersz) -> bool:
        if wiersz["_woj"] != wpis["powiaty"][0][:2]:
            return False
        if w_powiecie.get(wiersz["_powiat"], 0) > 1:
            return _miejski(wiersz) == miejski_wpis(wpis)
        return True

    def przypisz(wpis, wiersz):
        para[wpis["klucz"]] = wiersz
        zajete.add(id(wiersz))

    def wolne():
        return [w for w in aktywne if id(w) not in zajete]

    po_nazwie: dict[str, list] = {}
    for wiersz in aktywne:
        po_nazwie.setdefault(_bez_ogonkow(wiersz["Nazwa podmiotu"]), []).append(wiersz)
    for wpis in wpisy:
        kandydaci = po_nazwie.get(_bez_ogonkow(_nazwa_urzedu(wpis["nazwa"])), [])
        if len(kandydaci) == 1 and id(kandydaci[0]) not in zajete \
                and pasuje(wpis, kandydaci[0]):
            przypisz(wpis, kandydaci[0])

    for wpis in wpisy:
        if wpis["klucz"] in para:
            continue
        kandydaci = [w for w in wolne() if w["_powiat"] in wpis["powiaty"] and pasuje(wpis, w)]
        if len(kandydaci) > 1:
            kandydaci = [w for w in kandydaci if _miejski(w) == miejski_wpis(wpis)]
        if len(kandydaci) == 1:
            przypisz(wpis, kandydaci[0])

    for wpis in wpisy:
        if wpis["klucz"] in para:
            continue
        oceny = sorted(((_podobienstwo(wpis["nazwa"], w["Nazwa podmiotu"]), n, w)
                        for n, w in enumerate(wolne()) if pasuje(wpis, w)),
                       key=lambda x: (-x[0], x[1]))
        if oceny and oceny[0][0] >= 0.5 and (len(oceny) == 1 or oceny[0][0] > oceny[1][0]):
            przypisz(wpis, oceny[0][2])

    for wojewodztwo in WOJEWODZTWA:
        bez_pary = [w for w in wpisy if w["klucz"] not in para
                    and w["powiaty"][0][:2] == wojewodztwo]
        bez_wpisu = [w for w in wolne() if w["_woj"] == wojewodztwo]
        if len(bez_pary) == 1 and len(bez_wpisu) == 1 and pasuje(bez_pary[0], bez_wpisu[0]):
            przypisz(bez_pary[0], bez_wpisu[0])

    rekordy, uwagi = [], []
    for wpis in sorted(wpisy, key=lambda w: w["powiaty"][0]):
        wiersz = para.get(wpis["klucz"])
        rekord = {"klucz": wpis["klucz"], "regon": "", "nazwa": _nazwa_urzedu(wpis["nazwa"]),
                  "ulica": "", "kod": "", "miejscowosc": "",
                  "wojewodztwo": wpis["powiaty"][0][:2], "powiaty": list(wpis["powiaty"]),
                  "obszar": _obszar(wpis["powiaty"], nazwy_powiatow)}
        if wiersz is None:
            uwagi.append(f"bez adresu w Katalogu: {wpis['nazwa']} ({', '.join(wpis['powiaty'])})")
        else:
            ulica, kod, miejscowosc = _adres(wiersz)
            rekord.update(regon=wiersz["REGON"], nazwa=_nazwa(wiersz), ulica=ulica, kod=kod,
                          miejscowosc=miejscowosc)
        rekordy.append(rekord)
    for wiersz in wolne():
        uwagi.append(f"w Katalogu, ale nie w słowniku GUNB: {wiersz['Nazwa podmiotu']}")
    return rekordy, uwagi


# --- lista w programie ---------------------------------------------------------------

_KOLEJNOSC_PL = str.maketrans({"ą": "a~", "ć": "c~", "ę": "e~", "ł": "l~", "ń": "n~",
                               "ó": "o~", "ś": "s~", "ź": "z~", "ż": "z~~"})


def _klucz_pl(tekst: str) -> str:
    """Kolejność alfabetyczna po polsku — zwykłe sortowanie stawia „Łódź” za „Żorami”."""
    return tekst.casefold().translate(_KOLEJNOSC_PL)


def adresat(rekord: dict[str, Any]) -> str:
    """Tekst do pola adresata. Nazwę łamiemy tak jak brat w swoich pismach:
    „Powiatowy Inspektorat / Nadzoru Budowlanego / w Tychach”, pod nią ulica, kod i poczta."""
    nazwa = str(rekord.get("nazwa") or "")
    if nazwa.startswith(PRZEDROSTEK + " "):
        nazwa = "Powiatowy Inspektorat\nNadzoru Budowlanego\n" + nazwa[len(PRZEDROSTEK) + 1:]
    poczta = " ".join(f"{rekord.get('kod') or ''} {rekord.get('miejscowosc') or ''}".split())
    return "\n".join(linia for linia in (nazwa, str(rekord.get("ulica") or ""), poczta) if linia)


def _etykieta(rekord: dict[str, Any]) -> str:
    """Pozycja na liście: miejscowość pierwsza (da się ją wybrać z klawiatury), skrót
    nazwy i obszar — w miastach na prawach powiatu siedzą po dwa inspektoraty."""
    nazwa = str(rekord.get("nazwa") or "")
    if nazwa.startswith(PRZEDROSTEK + " "):
        nazwa = "PINB " + nazwa[len(PRZEDROSTEK) + 1:]
    etykieta = " — ".join(c for c in (str(rekord.get("miejscowosc") or ""), nazwa) if c)
    return f"{etykieta} ({rekord['obszar']})" if rekord.get("obszar") else etykieta


def _czytaj_plik(tresc: bytes) -> dict[str, Any]:
    try:
        dane = json.loads(tresc.decode("utf-8"))
    except ValueError:
        dane = None
    if not isinstance(dane, dict) or not isinstance(dane.get("inspektoraty"), list):
        return {"inspektoraty": [], "stan_na": ""}
    rekordy = [r for r in dane["inspektoraty"] if isinstance(r, dict) and r.get("nazwa")]
    return {**dane, "inspektoraty": rekordy, "stan_na": str(dane.get("stan_na") or "")}


def z_pliku() -> dict[str, Any]:
    """Lista dostarczona z programem. Zły albo brakujący plik = pusta lista, nie awaria."""
    try:
        return _czytaj_plik((SZABLONY / PLIK).read_bytes())
    except OSError:
        return {"inspektoraty": [], "stan_na": ""}


def _z_bazy() -> list[dict[str, Any]]:
    with db.polaczenie() as con:
        wiersze = con.execute("SELECT * FROM inspektoraty").fetchall()
    return [{**dict(w), "powiaty": [p for p in (w["powiaty"] or "").split(",") if p]}
            for w in wiersze]


def _stan_bazy() -> dict[str, str]:
    with db.polaczenie() as con:
        return {w["klucz"]: w["wartosc"]
                for w in con.execute("SELECT klucz, wartosc FROM inspektoraty_stan")}


def _zapisz(rekordy: list[dict[str, Any]], stan_na: str, skad: str, skrot: str = "") -> None:
    """Podmienia listę w bazie — w jednej transakcji, więc nigdy nie zostaje połowa."""
    with db.polaczenie() as con:
        con.execute("DELETE FROM inspektoraty")
        con.executemany(
            "INSERT OR REPLACE INTO inspektoraty (klucz, regon, nazwa, ulica, kod, miejscowosc,"
            " wojewodztwo, powiaty, obszar) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(str(r.get("klucz") or r["nazwa"]), str(r.get("regon") or ""), str(r["nazwa"]),
              str(r.get("ulica") or ""), str(r.get("kod") or ""),
              str(r.get("miejscowosc") or ""), str(r.get("wojewodztwo") or ""),
              ",".join(str(p) for p in r.get("powiaty") or []), str(r.get("obszar") or ""))
             for r in rekordy])
        for klucz, wartosc in (("stan_na", stan_na), ("skad", skad), ("skrot", skrot),
                               ("zapisano", datetime.now().isoformat(timespec="seconds"))):
            con.execute("INSERT INTO inspektoraty_stan (klucz, wartosc) VALUES (?, ?)"
                        " ON CONFLICT(klucz) DO UPDATE SET wartosc = excluded.wartosc",
                        (klucz, wartosc))


def _skrot_pliku() -> str:
    """Odcisk listy dostarczonej z programem — pusty, gdy pliku nie ma."""
    try:
        return hashlib.sha256((SZABLONY / PLIK).read_bytes()).hexdigest()
    except OSError:
        return ""


# Odcisk listy z programu z chwili startu (ustawia go `zasiej_z_programu`, wołane przy
# starcie). Do zapisania przy liście pobranej z internetu — patrz `aktualizuj`.
_odcisk_startowy: str | None = None


def zasiej_z_programu() -> int:
    """Wczytuje do bazy listę dostarczoną z programem. Zwraca, ile wczytał (0 = nic).

    Wczytuje, gdy w bazie nie ma żadnej listy, gdy lista z programu się zmieniła (autor
    poprawił adres) albo gdy jest świeższa niż ta pobrana kiedyś z internetu.

    Listę pobraną przez brata z internetu zostawia, gdy jest świeższa — albo równie świeża
    i program nie przywiózł od tamtej pory nowej listy. Przy liście z internetu `skrot` to
    odcisk listy z programu **z chwili pobrania**: poprawka autora z tego samego miesiąca
    Katalogu (adres sprawdzony na stronie urzędu) zmienia plik, a nie datę — bez tego
    nie dotarłaby do nikogo, kto choć raz kliknął „Pobierz aktualną listę”.
    Woła to start programu: krótkie i bez sieci. Zapamiętuje przy tym odcisk pliku, z którym
    proces wystartował (`_odcisk_startowy`).
    """
    global _odcisk_startowy
    try:
        tresc = (SZABLONY / PLIK).read_bytes()
    except OSError:
        _odcisk_startowy = ""
        return 0
    skrot = hashlib.sha256(tresc).hexdigest()
    _odcisk_startowy = skrot
    plik = _czytaj_plik(tresc)
    if not plik["inspektoraty"]:
        return 0
    zapisany = _stan_bazy()
    if _z_bazy():
        if zapisany.get("skad") == "internet":
            stan_na = zapisany.get("stan_na", "")
            if stan_na > plik["stan_na"] or (stan_na == plik["stan_na"]
                                             and zapisany.get("skrot") == skrot):
                return 0
        elif zapisany.get("skrot") == skrot:
            return 0
    _zapisz(plik["inspektoraty"], plik["stan_na"], "program", skrot)
    return len(plik["inspektoraty"])


def pozycje() -> list[dict[str, str]]:
    """Pozycje listy w formularzu, pogrupowane województwami i po polsku alfabetycznie:
    `nazwa` (etykieta na liście), `tekst` (adresat pisma), `grupa` (województwo)
    i `powiaty` (kody TERYT po przecinku — po nich formularz dobiera adresata sam)."""
    rekordy = _z_bazy() or z_pliku()["inspektoraty"]
    rekordy = sorted(rekordy, key=lambda r: (str(r.get("wojewodztwo") or ""),
                                            _klucz_pl(str(r.get("miejscowosc") or "")),
                                            _klucz_pl(str(r.get("nazwa") or ""))))
    return [{"nazwa": _etykieta(r), "tekst": adresat(r),
             "grupa": WOJEWODZTWA.get(str(r.get("wojewodztwo") or ""), ""),
             "powiaty": ",".join(str(p) for p in r.get("powiaty") or [])} for r in rekordy]


def stan() -> dict[str, Any]:
    """Co program ma u siebie — do pokazania w Ustawieniach."""
    zapisany = _stan_bazy()
    rekordy = _z_bazy()
    return {"inspektoratow": len(rekordy),
            "bez_adresu": sum(1 for r in rekordy if not r.get("ulica")),
            "stan_na": zapisany.get("stan_na", ""), "skad": zapisany.get("skad", ""),
            "zapisano": zapisany.get("zapisano", ""), "trwa": postep()["trwa"]}


# --- odświeżanie ze źródeł, w tle ----------------------------------------------------

_postep: dict[str, Any] = {"trwa": False, "etap": "", "pobrano": 0, "wszystkich": 0,
                           "blad": "", "komunikat": "", "przerwane": False, "koniec": ""}
_zamek = threading.Lock()


def postep() -> dict[str, Any]:
    with _zamek:
        return dict(_postep)


def _ustaw(**zmiany) -> None:
    with _zamek:
        _postep.update(zmiany)


def _dodaj(bajty: int) -> None:
    with _zamek:
        _postep["pobrano"] += bajty


def przerwij() -> None:
    _stop.set()


def _powiaty_z_bazy() -> dict[tuple[str, str], str]:
    with db.polaczenie() as con:
        wiersze = con.execute(
            "SELECT id, rodzic, nazwa FROM teryt_jednostki WHERE poziom = 'powiat'").fetchall()
    return {(w["rodzic"], w["nazwa"]): w["id"] for w in wiersze}


_URZEDY = {2: "dwa urzędy", 3: "trzy urzędy", 4: "cztery urzędy"}


def _cofniete(stare: list[dict[str, Any]], nowe: list[dict[str, Any]],
              nazwy: dict[str, str] | None = None) -> list[str]:
    """Powiaty z adresem w obecnej liście, które w nowej tracą adres, dostają inny urząd
    albo nie mają żadnego, oraz powiaty, które w nowej stoją pod kilkoma urzędami naraz.
    `nazwy` = {kod powiatu: nazwa z TERC-u}, do komunikatu.

    Przy pobieraniu z internetu to znak, że coś poszło nie tak (Katalog zmienił nazwy
    albo układ i łączenie się pomyliło, słownik GUNB zgubił wpis), a nie zwykła zmiana:
    przeprowadzka urzędu zmienia adres, nie numer REGON, a każdy powiat ma swój
    inspektorat. Taką listę odrzucamy — prawdziwą zmianę przydziału przywiezie lista
    z programu, którą autor buduje i ogląda przed wydaniem.

    Idziemy po powiatach **obecnej** listy: powiat, którego w nowej nie ma wcale, inaczej
    nie byłby przez nic sprawdzony. Każdy powiat nazywamy osobno — urząd dwóch miast
    dawał dwa razy ten sam napis z obydwoma.

    Powiat pod **dwoma** urzędami odrzucamy zawsze, także taki, którego obecna lista nie
    ma: to pomyłka źródła albo łączenia, a nie zmiana w urzędach. Sprawdzanie brało dla
    powiatu ostatni urząd z nowej listy i przepuszczało resztę, a formularz podpowiada
    **pierwszy** pasujący — pismo szłoby do sąsiedniego powiatu.
    """
    po: dict[str, list[dict[str, Any]]] = {}
    for rekord in nowe:
        for powiat in rekord.get("powiaty") or []:
            po.setdefault(powiat, []).append(rekord)
    opis = []
    for powiat, urzedy in sorted(po.items()):
        if len(urzedy) > 1:
            wymienione = "; ".join(str(r.get("nazwa") or "") for r in urzedy)
            opis.append(f"{_obszar([powiat], nazwy or {}) or powiat} — "
                        f"{_URZEDY.get(len(urzedy), f'{len(urzedy)} urzędów')} naraz "
                        f"({wymienione})")
    for byl in stare:
        if not byl.get("ulica"):
            continue
        powiaty = byl.get("powiaty") or []
        for powiat in powiaty:
            nazwa = (_obszar([powiat], nazwy or {})
                     or (byl.get("obszar") if len(powiaty) == 1 else "") or powiat)
            if len(po.get(powiat) or []) > 1:
                continue                        # już wymieniony wyżej
            jest = (po.get(powiat) or [None])[0]
            if jest is None:
                opis.append(f"{nazwa} — bez urzędu")
            elif not jest.get("ulica"):
                opis.append(f"{nazwa} — bez adresu")
            elif byl.get("regon") and jest.get("regon") and byl["regon"] != jest["regon"]:
                opis.append(f"{nazwa} — inny urząd ({jest.get('nazwa')})")
    return opis


def aktualizuj() -> tuple[int, str, list[str]]:
    """Pobiera oba źródła, łączy i podmienia listę w bazie. Zwraca (ile, stan na, uwagi).

    Stara lista zostaje, dopóki nowa nie jest cała: najpierw wszystko pobieramy
    i sprawdzamy, dopiero potem zapisujemy — jedną transakcją. „Cała” znaczy też:
    żaden powiat nie traci adresu ani urzędu, który ma w obecnej liście (`_cofniete`).
    """
    powiaty = _powiaty_z_bazy()
    if not powiaty:
        raise BladPobierania("Najpierw pobierz listę jednostek TERYT (niżej na tej stronie) — "
                             "bez niej program nie przypisze inspektoratów do powiatów.")
    _ustaw(etap="Pobieram słownik inspektoratów z GUNB…")
    wpisy = pobierz_slownik()
    if _stop.is_set():
        raise Przerwane()
    _ustaw(etap="Pobieram Katalog Podmiotów Publicznych z dane.gov.pl…")
    wiersze, stan_na = pobierz_katalog(rozmiar=lambda n: _ustaw(wszystkich=n), krok=_dodaj)
    _ustaw(etap="Łączę adresy z powiatami…")
    rekordy, uwagi = polacz(wpisy, wiersze, powiaty)
    z_adresem = sum(1 for r in rekordy if r["ulica"])
    if z_adresem < NAJMNIEJ:
        raise BladPobierania(f"Z Katalogu udało się połączyć tylko {z_adresem} adresów — "
                             "źródło wygląda na zmienione. Lista zostaje bez zmian.")
    cofniete = _cofniete(_z_bazy(), rekordy, {kod: nazwa for (_, nazwa), kod in powiaty.items()})
    if cofniete:
        przyklady = "; ".join(cofniete[:3]) + ("…" if len(cofniete) > 3 else "")
        raise BladPobierania(
            f"Pobrana lista różni się od obecnej w {len(cofniete)} "
            f"{'powiecie' if len(cofniete) == 1 else 'powiatach'} ({przyklady}). Wygląda to na "
            "zmianę w źródłach, a nie w urzędach, więc zostaje obecna lista — poprawiona "
            "przyjdzie z aktualizacją programu.")
    if _stop.is_set():
        raise Przerwane()
    # Odcisk listy z programu, z którą **ten proces** wystartował, a nie tej, która akurat
    # leży na dysku: drugie uruchomienie skrótu podmienia pliki pod działającym programem
    # (pułapka 33), a listę złożył tutejszy kod. Odcisk nowego pliku przy liście złożonej
    # starym kodem kazałby po ponownym uruchomieniu uznać poprawkę z aktualizacji za
    # uwzględnioną — i nie dotarłaby, dopóki kolejne wydanie nie zmieni pliku drugi raz.
    odcisk = _odcisk_startowy if _odcisk_startowy is not None else _skrot_pliku()
    _zapisz(rekordy, stan_na or datetime.now().date().isoformat(), "internet", odcisk)
    return len(rekordy), stan_na, uwagi


def _aktualizuj_w_tle(zglos: Callable[[BaseException], Any] | None) -> None:
    """Chodzi w osobnym wątku; stan czyta przeglądarka przez `postep()`. Niemy — wyjątek
    w wątku wysypałby bratu angielski ślad stosu do konsoli."""
    try:
        ile, stan_na, _ = aktualizuj()
        _ustaw(komunikat=f"Gotowe: {ile} inspektoratów, adresy z Katalogu Podmiotów "
                         f"Publicznych na dzień {stan_na}.")
    except Przerwane:
        _ustaw(przerwane=True)
    except BladPobierania as blad:
        _ustaw(blad=str(blad))
    except Exception as blad:
        try:
            if zglos:
                zglos(blad)
        except Exception:
            pass
        _ustaw(blad="Pobieranie listy inspektoratów się nie udało — lista zostaje bez zmian. "
                    "Szczegóły zapisały się w dane\\bledy.log.")
    finally:
        _ustaw(trwa=False, etap="", koniec=datetime.now().isoformat(timespec="seconds"))
        _stop.clear()


def uruchom_aktualizacje(zglos: Callable[[BaseException], Any] | None = None) -> bool:
    """False = już trwa, drugiego nie startujemy.

    Znacznik „trwa” stawiamy tutaj, pod zamkiem, a nie w wątku roboczym — inaczej dwa
    szybkie kliknięcia puściłyby dwa pobierania naraz (tak jak przy obrębach w `teryt`).
    """
    with _zamek:
        if _postep["trwa"]:
            return False
        _postep.update({"trwa": True, "etap": "Startuję…", "pobrano": 0, "wszystkich": 0,
                        "blad": "", "komunikat": "", "przerwane": False, "koniec": ""})
    _stop.clear()
    threading.Thread(target=_aktualizuj_w_tle, args=(zglos,), daemon=True,
                     name="inspektoraty").start()
    return True
