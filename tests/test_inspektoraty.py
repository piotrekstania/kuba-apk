"""Lista inspektoratów nadzoru budowlanego — adresatów oświadczenia do PINB.

Czego pilnujemy, w kolejności od najbardziej bolesnego:

* **pismo nie idzie do złego urzędu** — każdy powiat ma dokładnie jeden inspektorat,
  a w miastach na prawach powiatu, gdzie siedzą dwa (miejski i powiatu ziemskiego),
  każdy dostaje swój adres;
* **nieudane pobranie nie zabiera listy** — brak internetu, zmieniony plik źródła albo
  „Przerwij” zostawiają w bazie to, co było;
* lista dostarczona z programem trafia do bazy przy starcie, ale **nie zastępuje
  świeższej, pobranej przez brata**;
* dostarczony plik jest kompletny (380 powiatów), a jego adresy zgadzają się z tym,
  co brat pisze w swoich pismach.

Sieci nie ma: GUNB i dane.gov.pl podstawia `_Siec`, a cały przebieg przez trasy
(start w tle, postęp, wynik) idzie na tych samych podstawionych odpowiedziach.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import time
from pathlib import Path

import pytest

from app import db, inspektoraty

KORZEN = Path(__file__).resolve().parent.parent
PLIK = KORZEN / "szablony" / inspektoraty.PLIK

NAGLOWEK = list(inspektoraty.KOLUMNY) + ["Telefon"]


def _wiersz(nazwa, wojewodztwo, powiat, miasto, ulica, numer, kod, regon,
            status="ACTIVE", poczta="", lokal="", esp="", typ="inspektoraty nadzoru budowlanego",
            podtyp="powiatowe"):
    return {"Nazwa podmiotu": nazwa, "Status": status, "Typ podmiotu": typ,
            "Podtyp podmiotu": podtyp, "REGON": regon, "Województwo siedziby": wojewodztwo,
            "Powiat siedziby": powiat, "Miasto siedziby": miasto, "Kod pocztowy siedziby": kod,
            "Poczta siedziby": poczta, "Ulica siedziby": ulica, "Numer budynku siedziby": numer,
            "Numer lokalu siedziby": lokal, "Adresy elektroniczne (ESP)": esp, "Telefon": "1"}


# Nazwy i adresy jak w prawdziwych źródłach — z ich usterkami (organ zamiast urzędu,
# „Bielsko-Białej” z GUNB-u, siedziba inspektoratu ziemskiego w mieście na prawach powiatu).
SLOWNIK = [
    {"klucz": "sla_ty", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego w Tychach",
     "powiaty": ["2477"]},
    {"klucz": "sla_ps", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego w Pszczynie",
     "powiaty": ["2410"]},
    {"klucz": "sla_bb", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego dla miasta "
                                 "Bielsko-Białej", "powiaty": ["2461"]},
    {"klucz": "sla_bi", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego dla powiatu "
                                 "bielskiego w Bielsko-Białej", "powiaty": ["2402"]},
    {"klucz": "sla_ch", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego w Chorzowie",
     "powiaty": ["2463", "2476"]},
    {"klucz": "kuj_gr", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego w Grudziądzu",
     "powiaty": ["0406"]},
    {"klucz": "kuj_gm", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego Miasta Grudziądza",
     "powiaty": ["0462"]},
]
KATALOG = [
    _wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO W TYCHACH", "śląskie", "Tychy",
            "Tychy", "ul. Stefana Grota-Roweckiego", "42", "43-100", "1"),
    _wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO W PSZCZYNIE", "śląskie", "pszczyński",
            "Pszczyna", "ul. Wojciecha Korfantego", "6", "43-200", "2"),
    _wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO DLA MIASTA BIELSKA-BIAŁEJ", "śląskie",
            "Bielsko-Biała", "Bielsko-Biała", "pl. Ratuszowy", "9", "43-300", "3"),
    _wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO DLA POWIATU BIELSKIEGO", "śląskie",
            "Bielsko-Biała", "Bielsko-Biała", "ul. Piastowska", "40", "43-300", "4"),
    _wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO W CHORZOWIE", "śląskie", "Chorzów",
            "Chorzów", "pl. Powstańców Śląskich", "1", "41-500", "5"),
    _wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO POWIATU GRUDZIĄDZKIEGO",
            "kujawsko-pomorskie", "Grudziądz", "Grudziądz", "ul. Małomłyńska", "1", "86-300", "6"),
    _wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO MIASTA GRUDZIĄDZA",
            "kujawsko-pomorskie", "Grudziądz", "Grudziądz", "ul. marsz. Józefa Piłsudskiego",
            "51", "86-300", "7"),
    # wycofany z Katalogu — nie może dostać żadnego powiatu
    _wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO W TYCHACH-STARYCH", "śląskie", "Tychy",
            "Tychy", "ul. Stara", "1", "43-100", "8", status="WITHDRAWN"),
    # wojewódzki to nie adresat oświadczenia
    _wiersz("ŚLĄSKI WOJEWÓDZKI INSPEKTORAT NADZORU BUDOWLANEGO", "śląskie", "Katowice",
            "Katowice", "ul. Jagiellońska", "25", "40-032", "9", podtyp="wojewódzkie"),
]
POWIATY = {("24", "Tychy"): "2477", ("24", "pszczyński"): "2410", ("24", "Bielsko-Biała"): "2461",
           ("24", "bielski"): "2402", ("24", "Chorzów"): "2463",
           ("24", "Świętochłowice"): "2476", ("04", "grudziądzki"): "0406",
           ("04", "Grudziądz"): "0462"}


def _polacz(slownik=SLOWNIK, katalog=KATALOG, powiaty=POWIATY):
    """Tą samą drogą co program: wiersze z pliku Katalogu czyta `czytaj_katalog`, więc
    to on, a nie test, odsiewa inspektoraty wojewódzkie i inne podmioty."""
    wiersze = inspektoraty.czytaj_katalog(io.StringIO(_csv(katalog).decode("utf-8"),
                                                      newline=""))
    rekordy, uwagi = inspektoraty.polacz(slownik, wiersze, powiaty)
    return {tuple(r["powiaty"]): r for r in rekordy}, uwagi


# --- łączenie słownika GUNB z Katalogiem ----------------------------------------------

def test_kazdy_powiat_dostaje_swoj_inspektorat_z_adresem():
    rekordy, uwagi = _polacz()

    assert uwagi == []
    adresy = {powiaty: (r["nazwa"], r["ulica"]) for powiaty, r in rekordy.items()}
    assert adresy == {
        ("2477",): ("Powiatowy Inspektorat Nadzoru Budowlanego w Tychach",
                    "ul. Stefana Grota-Roweckiego 42"),
        ("2410",): ("Powiatowy Inspektorat Nadzoru Budowlanego w Pszczynie",
                    "ul. Wojciecha Korfantego 6"),
        ("2461",): ("Powiatowy Inspektorat Nadzoru Budowlanego dla Miasta Bielska-Białej",
                    "pl. Ratuszowy 9"),
        ("2402",): ("Powiatowy Inspektorat Nadzoru Budowlanego dla Powiatu Bielskiego",
                    "ul. Piastowska 40"),
        ("2463", "2476"): ("Powiatowy Inspektorat Nadzoru Budowlanego w Chorzowie",
                           "pl. Powstańców Śląskich 1"),
        ("0406",): ("Powiatowy Inspektorat Nadzoru Budowlanego Powiatu Grudziądzkiego",
                    "ul. Małomłyńska 1"),
        ("0462",): ("Powiatowy Inspektorat Nadzoru Budowlanego Miasta Grudziądza",
                    "ul. marsz. Józefa Piłsudskiego 51"),
    }


def test_dwa_inspektoraty_w_jednym_miescie_nie_zamieniaja_sie_adresami():
    """W Bielsku-Białej siedzą oba inspektoraty, a nazwy z GUNB-u i z Katalogu różnią
    się odmianą („Bielsko-Białej” — „Bielska-Białej”). Zamiana par wysłałaby pismo
    o działce w Jasienicy do inspektoratu miejskiego."""
    rekordy, _ = _polacz(slownik=list(reversed(SLOWNIK)), katalog=list(reversed(KATALOG)))

    assert rekordy[("2461",)]["ulica"] == "pl. Ratuszowy 9"
    assert rekordy[("2402",)]["ulica"] == "ul. Piastowska 40"
    assert rekordy[("2461",)]["obszar"] == "miasto Bielsko-Biała"
    assert rekordy[("2402",)]["obszar"] == "powiat bielski"


def test_inspektorat_dwoch_powiatow_mowi_o_obu():
    rekordy, _ = _polacz()

    assert rekordy[("2463", "2476")]["obszar"] == "miasto Chorzów, miasto Świętochłowice"


def test_wycofany_ani_wojewodzki_nie_dostaja_powiatu():
    rekordy, _ = _polacz()

    regony = {r["regon"] for r in rekordy.values()}
    assert "8" not in regony and "9" not in regony


def test_z_katalogu_zostaja_same_inspektoraty_powiatowe():
    """Katalog to 88 tys. podmiotów publicznych; wojewódzki inspektorat i szkoła z tej samej
    ulicy nie mogą dojść do łączenia — w prawdziwym Katalogu wojewódzki z Krakowa zabierał
    powiatowi krakowskiemu adres."""
    katalog = KATALOG + [_wiersz("SZKOŁA PODSTAWOWA NR 1", "śląskie", "Tychy", "Tychy",
                                 "ul. Szkolna", "1", "43-100", "11", typ="szkoły")]

    wiersze = inspektoraty.czytaj_katalog(io.StringIO(_csv(katalog).decode("utf-8"),
                                                      newline=""))

    assert sorted(w["REGON"] for w in wiersze) == ["1", "2", "3", "4", "5", "6", "7", "8"]


# Miasta z dwoma inspektoratami, których Katalog nie rozróżnia nazwą, i Jaworzno, którego
# nazwę Katalog daje też urzędowi z Jawora (inne województwo) — jak w prawdziwym Katalogu.
SLOWNIK_PODOBNE = [
    {"klucz": "maz_pl", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego w Płocku",
     "powiaty": ["1419"]},
    {"klucz": "maz_pc", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego w Płocku - mieście "
                                 "na prawach powiatu", "powiaty": ["1462"]},
    {"klucz": "maz_os", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego w Ostrołęce",
     "powiaty": ["1415"]},
    {"klucz": "maz_or", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego dla miasta Ostrołęka",
     "powiaty": ["1461"]},
    {"klucz": "sla_ja", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego w Jaworznie",
     "powiaty": ["2468"]},
    {"klucz": "dol_ja", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego w Jaworze",
     "powiaty": ["0205"]},
]
KATALOG_PODOBNE = [
    _wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO W PŁOCKU", "mazowieckie", "Płock",
            "Płock", "ul. Kazimierza Wielkiego", "6", "09-400", "21",
            esp="/PINBPlockgrodzki/SkrytkaESP"),
    _wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO W PŁOCKU", "mazowieckie", "Płock",
            "Płock", "ul. Kostrogaj", "1", "09-400", "22", esp="/PINBPlock/SkrytkaESP"),
    _wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO W OSTROŁĘCE", "mazowieckie", "Ostrołęka",
            "Ostrołęka", "ul. gen. Tadeusza Kościuszki", "21", "07-410", "23",
            esp="/PINB-M-OSTROLEKA/SkrytkaESP"),
    _wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO W OSTROŁĘCE", "mazowieckie", "Ostrołęka",
            "Ostrołęka", "ul. Szpitalna", "15", "07-410", "24",
            esp="/PINBOstroleka-z/SkrytkaESP"),
    _wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO W JAWORZNIE", "śląskie", "Jaworzno",
            "Jaworzno", "ul. Inwalidów Wojennych", "14", "43-600", "25"),
    _wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO W JAWORZNIE", "dolnośląskie",
            "jaworski", "Jawor", "ul. Księcia Józefa Poniatowskiego", "25", "59-400", "26"),
]
POWIATY_PODOBNE = {("14", "płocki"): "1419", ("14", "Płock"): "1462",
                   ("14", "ostrołęcki"): "1415", ("14", "Ostrołęka"): "1461",
                   ("24", "Jaworzno"): "2468", ("02", "jaworski"): "0205"}
ULICE_PODOBNE = {"1419": "ul. Kostrogaj 1", "1462": "ul. Kazimierza Wielkiego 6",
                 "1415": "ul. Szpitalna 15", "1461": "ul. gen. Tadeusza Kościuszki 21",
                 "2468": "ul. Inwalidów Wojennych 14",
                 "0205": "ul. Księcia Józefa Poniatowskiego 25"}


def _ulice(rekordy):
    return {powiaty[0]: r["ulica"] for powiaty, r in rekordy.items()}


@pytest.mark.parametrize("odwroc", [False, True])
def test_urzedy_o_tej_samej_nazwie_dostaja_wlasciwe_powiaty(odwroc):
    """W Płocku i w Ostrołęce oba urzędy nazywają się w Katalogu tak samo — miejski poznaje
    się tylko po skrytce ESP. Zamiana wysłałaby pismo o działce w powiecie do urzędu
    miejskiego (to dwa różne organy)."""
    slownik = list(reversed(SLOWNIK_PODOBNE)) if odwroc else SLOWNIK_PODOBNE
    katalog = list(reversed(KATALOG_PODOBNE)) if odwroc else KATALOG_PODOBNE

    rekordy, uwagi = _polacz(slownik, katalog, POWIATY_PODOBNE)

    assert _ulice(rekordy) == ULICE_PODOBNE
    assert uwagi == []


@pytest.mark.parametrize("zmiana", [
    # urząd powiatu ziemskiego dostaje w Katalogu pełniejszą nazwę — wtedy jedyny urząd
    # „w Płocku” to miejski, a krok „ta sama nazwa” nie może go dać powiatowi płockiemu
    ("22", "POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO DLA POWIATU PŁOCKIEGO"),
    ("24", "POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO POWIATU OSTROŁĘCKIEGO"),
])
@pytest.mark.parametrize("odwroc", [False, True])
def test_nowa_nazwa_jednego_z_dwoch_urzedow_nie_zamienia_ich_adresami(zmiana, odwroc):
    regon, nazwa = zmiana
    katalog = [dict(w, **{"Nazwa podmiotu": nazwa}) if w["REGON"] == regon else w
               for w in KATALOG_PODOBNE]
    slownik = list(reversed(SLOWNIK_PODOBNE)) if odwroc else SLOWNIK_PODOBNE

    rekordy, _ = _polacz(slownik, list(reversed(katalog)) if odwroc else katalog,
                         POWIATY_PODOBNE)

    assert _ulice(rekordy) == ULICE_PODOBNE


def test_urzad_z_innego_wojewodztwa_nie_dostaje_powiatu_po_nazwie():
    """Bez wiersza z Jaworzna jedynym urzędem „w Jaworznie” zostaje Katalogowy błąd —
    urząd z Jawora, z województwa dolnośląskiego. Jaworzno nie może dostać jego adresu."""
    katalog = [w for w in KATALOG_PODOBNE if w["REGON"] != "25"]

    rekordy, uwagi = _polacz(SLOWNIK_PODOBNE, katalog, POWIATY_PODOBNE)

    assert rekordy[("2468",)]["ulica"] == ""
    assert rekordy[("0205",)]["ulica"] == "ul. Księcia Józefa Poniatowskiego 25"
    assert any("Jaworznie" in u for u in uwagi)


@pytest.mark.parametrize("odwroc", [False, True])
def test_blednie_nazwany_urzad_z_tego_samego_wojewodztwa_nie_zabiera_powiatu(odwroc):
    """Pomyłka jak Jawor „w Jaworznie”, tylko w jednym województwie: urząd z Mikołowa
    zapisany w Katalogu jako „w Myszkowie”. Dwóch urzędów o nazwie z przypisania nie
    rozstrzyga sama nazwa — dopiero siedziba. Wzięcie pierwszego z brzegu dałoby
    Myszkowowi adres z Mikołowa, a województwo tego nie wyłapie."""
    slownik = [
        {"klucz": "sla_mi", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego w Mikołowie",
         "powiaty": ["2408"]},
        {"klucz": "sla_my", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego w Myszkowie",
         "powiaty": ["2409"]},
    ]
    katalog = [
        _wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO W MYSZKOWIE", "śląskie", "mikołowski",
                "Mikołów", "ul. Przykładowa", "1", "43-190", "31"),
        _wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO W MYSZKOWIE", "śląskie", "myszkowski",
                "Myszków", "ul. Kazimierza Pułaskiego", "42", "42-300", "32"),
    ]
    powiaty = {("24", "mikołowski"): "2408", ("24", "myszkowski"): "2409"}

    rekordy, _ = _polacz(list(reversed(slownik)) if odwroc else slownik,
                         list(reversed(katalog)) if odwroc else katalog, powiaty)

    assert _ulice(rekordy) == {"2408": "ul. Przykładowa 1", "2409": "ul. Kazimierza Pułaskiego 42"}


# Pomyłki Katalogu, które łapie dopiero sprawdzanie pary (`pasuje`) w krokach 2–4. Na
# dzisiejszych danych żaden z tych kroków nie trafia w złą parę — ale Katalog wychodzi co
# miesiąc, a usunięcie sprawdzania z któregoś kroku nie zmieniało dotąd wyniku żadnego testu.
PLOCK_MIEJSKI = dict(esp="/PINBPlockgrodzki/SkrytkaESP")
PLOCK_ZIEMSKI = dict(esp="/PINBPlock/SkrytkaESP")


def test_krok_siedziby_nie_daje_miastu_urzedu_powiatu_ziemskiego():
    """Katalog zapisał miejski urząd z Płocka pod nazwą siedleckiego, więc miejski
    przypadł Siedlcom (to samo województwo, oba miejskie — tego nie rozstrzygnie nic).
    W siedzibie, czyli w Płocku, zostaje wtedy sam urząd powiatu płockiego: miasto
    nie może go dostać tylko dlatego, że jest jedynym wolnym urzędem w mieście."""
    slownik = [
        {"klucz": "maz_pl", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego w Płocku",
         "powiaty": ["1419"]},
        {"klucz": "maz_pc", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego w Płocku - mieście "
                                     "na prawach powiatu", "powiaty": ["1462"]},
        {"klucz": "maz_si", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego dla miasta Siedlce",
         "powiaty": ["1464"]},
    ]
    katalog = [
        _wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO DLA MIASTA SIEDLCE", "mazowieckie",
                "Płock", "Płock", "ul. Kazimierza Wielkiego", "6", "09-400", "41", **PLOCK_MIEJSKI),
        _wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO DLA POWIATU PŁOCKIEGO", "mazowieckie",
                "Płock", "Płock", "ul. Kostrogaj", "1", "09-400", "42"),
    ]
    powiaty = {("14", "płocki"): "1419", ("14", "Płock"): "1462", ("14", "Siedlce"): "1464"}

    for odwroc in (False, True):
        rekordy, _ = _polacz(list(reversed(slownik)) if odwroc else slownik,
                             list(reversed(katalog)) if odwroc else katalog, powiaty)

        ulice = _ulice(rekordy)
        assert (ulice["1419"], ulice["1462"]) == ("ul. Kostrogaj 1", ""), odwroc


def test_krok_podobienstwa_nie_daje_powiatowi_urzedu_miejskiego():
    """Słownik GUNB zgubił wpis miejskiego urzędu w Płocku, a w Katalogu oba płockie urzędy
    nazywają się tak samo. Powiat płocki dostaje swój urząd po nazwie — ale tylko dlatego,
    że miejski (poznany po skrytce ESP) w ogóle nie wchodzi do porównania. Bez tego oba
    pasują równie dobrze i powiat zostaje bez adresu."""
    slownik = [{"klucz": "maz_pl", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego w Płocku",
                "powiaty": ["1419"]}]
    katalog = [w for w in KATALOG_PODOBNE if w["REGON"] in ("21", "22")]

    for odwroc in (False, True):
        rekordy, _ = _polacz(slownik, list(reversed(katalog)) if odwroc else katalog,
                             POWIATY_PODOBNE)

        assert _ulice(rekordy) == {"1419": "ul. Kostrogaj 1"}, odwroc


def test_krok_podobienstwa_nie_siega_do_innego_wojewodztwa():
    """„w Jeleniej Górze” i „w Zielonej Górze” mają połowę wyróżniających słów wspólną,
    a to wystarcza, żeby krok podobieństwa uznał je za parę. Gdy wiersza z Jeleniej Góry
    w Katalogu zabraknie, powiat karkonoski nie może dostać adresu urzędu z lubuskiego."""
    slownik = [{"klucz": "dol_jg", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego "
                                            "w Jeleniej Górze", "powiaty": ["0206"]}]
    katalog = [_wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO W ZIELONEJ GÓRZE", "lubuskie",
                       "Zielona Góra", "Zielona Góra", "ul. Podgórna", "7", "65-001", "61")]
    powiaty = {("02", "karkonoski"): "0206", ("08", "Zielona Góra"): "0862"}

    rekordy, uwagi = _polacz(slownik, katalog, powiaty)

    assert rekordy[("0206",)]["ulica"] == ""
    assert any("ZIELONEJ" in u for u in uwagi)


def test_eliminacja_nie_daje_powiatowi_urzedu_miejskiego():
    """Ostatni krok paruje to, co w województwie zostało: jeden wpis bez adresu i jeden
    wolny wiersz. Katalog zapisał urząd powiatu płockiego pod nazwą siedleckiego, więc
    na koniec zostają powiat płocki i miejski urząd z Płocka — to dwa różne organy,
    i pismo o działce w powiecie nie może pójść do miejskiego."""
    slownik = [
        {"klucz": "maz_pl", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego w Płocku",
         "powiaty": ["1419"]},
        {"klucz": "maz_si", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego w Siedlcach",
         "powiaty": ["1418"]},
    ]
    katalog = [
        _wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO W PŁOCKU", "mazowieckie", "Płock",
                "Płock", "ul. Kazimierza Wielkiego", "6", "09-400", "51", **PLOCK_MIEJSKI),
        _wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO W SIEDLCACH", "mazowieckie", "Płock",
                "Płock", "ul. Kostrogaj", "1", "09-400", "52", **PLOCK_ZIEMSKI),
    ]
    powiaty = {("14", "płocki"): "1419", ("14", "Płock"): "1462", ("14", "siedlecki"): "1418"}

    for odwroc in (False, True):
        rekordy, _ = _polacz(list(reversed(slownik)) if odwroc else slownik,
                             list(reversed(katalog)) if odwroc else katalog, powiaty)

        assert rekordy[("1419",)]["ulica"] == "", odwroc


def test_brak_pary_nie_gubi_inspektoratu_i_jest_zgloszony():
    """Inspektorat ze słownika bez adresu w Katalogu zostaje na liście z samą nazwą —
    podpowiedź urzędu jest lepsza niż żadna — a budujący listę dostaje uwagę."""
    slownik = SLOWNIK + [{"klucz": "sla_nowy", "powiaty": ["2479"],
                          "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego w Żorach"}]
    katalog = KATALOG + [_wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO W GOŁDAPI",
                                 "warmińsko-mazurskie", "gołdapski", "Gołdap", "ul. Nowa",
                                 "1", "19-500", "10")]

    rekordy, uwagi = _polacz(slownik, katalog)

    assert rekordy[("2479",)]["nazwa"] == "Powiatowy Inspektorat Nadzoru Budowlanego w Żorach"
    assert rekordy[("2479",)]["ulica"] == ""
    assert any("Żorach" in u for u in uwagi)
    assert any("GOŁDAPI" in u for u in uwagi)


@pytest.mark.parametrize("ulica, numer, lokal, wynik", [
    ("ul. Aleja Leśna", "2", "", "Aleja Leśna 2"),
    ("al. Aleje Jana Pawła II", "23", "", "Aleje Jana Pawła II 23"),
    ("pl. Plac Zwycięstwa", "37", "", "Plac Zwycięstwa 37"),
    ('ul. gen. Augusta Emila Fieldorfa "Nila"', "15", "", "ul. gen. Augusta Emila Fieldorfa „Nila” 15"),
    ("ul. Podgórna", "5", "120", "ul. Podgórna 5/120"),
    ("", "12", "", "Milówka 12"),                     # siedziba we wsi bez ulic
])
def test_adres_wyglada_jak_na_kopercie(ulica, numer, lokal, wynik):
    wiersz = _wiersz("X", "śląskie", "żywiecki", "Milówka", ulica, numer, "34-360", "77",
                     lokal=lokal)

    assert inspektoraty._adres(wiersz)[0] == wynik


def test_poprawka_adresu_dziala_tylko_na_znany_blad():
    """Katalog gubi ulicę Głubczyc — poprawiamy to, ale gdy Katalog sam to naprawi albo
    urząd się przeniesie, nowy adres z Katalogu wygrywa z naszą poprawką."""
    zepsuty = _wiersz("PINB", "opolskie", "głubczycki", "Głubczyce", "", "4", "48-100",
                      "531421331")
    nowy = _wiersz("PINB", "opolskie", "głubczycki", "Głubczyce", "ul. Nowa", "8", "48-100",
                   "531421331")

    assert inspektoraty._adres(zepsuty) == ("ul. Powstańców 4", "48-100", "Głubczyce")
    assert inspektoraty._adres(nowy) == ("ul. Nowa 8", "48-100", "Głubczyce")


def test_poprawka_nazwy_dziala_tylko_na_znany_blad():
    jawor = _wiersz("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO W JAWORZNIE", "dolnośląskie",
                    "jaworski", "Jawor", "ul. Poniatowskiego", "25", "59-400", "390682320")
    przemianowany = dict(jawor, **{"Nazwa podmiotu": "POWIATOWY INSPEKTORAT NADZORU "
                                                     "BUDOWLANEGO DLA POWIATU JAWORSKIEGO"})

    assert inspektoraty._nazwa(jawor) == "Powiatowy Inspektorat Nadzoru Budowlanego w Jaworze"
    assert inspektoraty._nazwa(przemianowany) == ("Powiatowy Inspektorat Nadzoru Budowlanego "
                                                  "dla Powiatu Jaworskiego")


@pytest.mark.parametrize("wersaliki, wynik", [
    ("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO W BIELSKU-BIAŁEJ",
     "Powiatowy Inspektorat Nadzoru Budowlanego w Bielsku-Białej"),
    ("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO DLA M. ST. WARSZAWY",
     "Powiatowy Inspektorat Nadzoru Budowlanego dla m.st. Warszawy"),
    ("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO DLA MIASTA NA PRAWACH POWIATU W KOSZALINIE",
     "Powiatowy Inspektorat Nadzoru Budowlanego dla Miasta na prawach powiatu w Koszalinie"),
    ("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO W KRAKOWIE - POWIAT GRODZKI",
     "Powiatowy Inspektorat Nadzoru Budowlanego w Krakowie – Powiat Grodzki"),
    ("POWIATOWY INSPEKTORAT NADZORU BUDOWLANEGO WE WŁOCŁAWKU",
     "Powiatowy Inspektorat Nadzoru Budowlanego we Włocławku"),
])
def test_nazwa_z_wersalikow(wersaliki, wynik):
    assert inspektoraty.pisownia(wersaliki) == wynik


def test_adresat_jest_zlamany_jak_w_pismach_brata():
    """Tak wygląda adresat w oświadczeniu, które brat dotąd pisał ręcznie."""
    rekord = {"nazwa": "Powiatowy Inspektorat Nadzoru Budowlanego w Tychach",
              "ulica": "ul. Stefana Grota-Roweckiego 42", "kod": "43-100",
              "miejscowosc": "Tychy"}

    assert inspektoraty.adresat(rekord) == ("Powiatowy Inspektorat\nNadzoru Budowlanego\n"
                                            "w Tychach\nul. Stefana Grota-Roweckiego 42\n"
                                            "43-100 Tychy")


# --- lista w programie: wczytanie przy starcie, pozycje formularza ---------------------

def _rekord(klucz, nazwa, miejscowosc, wojewodztwo, powiaty, obszar="", ulica="ul. Długa 1"):
    return {"klucz": klucz, "regon": klucz, "nazwa": nazwa, "ulica": ulica, "kod": "00-001",
            "miejscowosc": miejscowosc, "wojewodztwo": wojewodztwo, "powiaty": powiaty,
            "obszar": obszar}


def _plik_listy(katalog: Path, rekordy, stan_na="2026-11-27") -> Path:
    plik = katalog / inspektoraty.PLIK
    plik.write_text(json.dumps({"stan_na": stan_na, "inspektoraty": rekordy},
                               ensure_ascii=False), encoding="utf-8")
    return plik


LISTA = [
    _rekord("a", "Powiatowy Inspektorat Nadzoru Budowlanego w Zgierzu", "Zgierz", "10", ["1020"]),
    _rekord("b", "Powiatowy Inspektorat Nadzoru Budowlanego w Łasku", "Łask", "10", ["1005"]),
    _rekord("c", "Powiatowy Inspektorat Nadzoru Budowlanego w Kutnie", "Kutno", "10", ["1002"]),
    _rekord("d", "Powiatowy Inspektorat Nadzoru Budowlanego w Tychach", "Tychy", "24", ["2477"],
            obszar="miasto Tychy"),
    _rekord("e", "Powiatowy Inspektorat Nadzoru Budowlanego w Bolesławcu", "Bolesławiec", "02",
            ["0201"]),
]


@pytest.fixture
def uruchom(srodowisko, monkeypatch):
    """Start programu (cykl życia aplikacji) — bez pobierania TERYT-u z sieci."""
    from fastapi.testclient import TestClient

    from app import main
    monkeypatch.setattr(main.teryt, "pusto", lambda: False)

    def start():
        with TestClient(main.app, raise_server_exceptions=False) as klient_testowy:
            return klient_testowy.get("/").status_code
    return start


def test_start_programu_wczytuje_liste_z_programu(srodowisko, uruchom):
    _plik_listy(srodowisko.szablony, LISTA)

    assert uruchom() == 200
    stan = inspektoraty.stan()
    assert (stan["inspektoratow"], stan["stan_na"], stan["skad"]) == (5, "2026-11-27", "program")
    assert inspektoraty.zasiej_z_programu() == 0          # ta sama lista — nic do roboty


def test_poprawiona_lista_z_programu_zastepuje_poprzednia(srodowisko):
    """Autor poprawił adres w liście, a Katalog jest z tego samego miesiąca — liczy się
    treść pliku, nie sama data."""
    _plik_listy(srodowisko.szablony, LISTA)
    inspektoraty.zasiej_z_programu()
    poprawiona = [dict(LISTA[3], ulica="ul. Grota-Roweckiego 42")] + LISTA[:3]
    _plik_listy(srodowisko.szablony, poprawiona)

    assert inspektoraty.zasiej_z_programu() == 4
    assert any("Grota-Roweckiego" in p["tekst"] for p in inspektoraty.pozycje())


@pytest.mark.parametrize("stan_z_internetu, plik_od_pobrania, zostaje", [
    ("2026-12-30", "inny", True),       # świeższa niż lista z programu
    ("2026-11-27", "ten sam", True),    # równie świeża, program nie przywiózł nic nowego
    ("2026-11-27", "inny", False),      # równie świeża, ale autor poprawił potem listę
    ("2026-10-29", "ten sam", False),   # starsza
])
def test_lista_pobrana_przez_brata_wygrywa_ze_starsza_z_programu(
        srodowisko, stan_z_internetu, plik_od_pobrania, zostaje):
    """Przy liście z internetu baza pamięta odcisk listy z programu z chwili pobrania.
    Do 10.12.2026 ta sama data wystarczała, żeby lista z internetu wygrała — i poprawka
    autora z tego samego miesiąca Katalogu nie docierała do nikogo, kto raz ją pobrał."""
    plik = _plik_listy(srodowisko.szablony, LISTA)
    skrot = hashlib.sha256(plik.read_bytes()).hexdigest() if plik_od_pobrania == "ten sam" \
        else "odcisk wcześniejszej listy z programu"
    inspektoraty._zapisz([_rekord("z", "Powiatowy Inspektorat Nadzoru Budowlanego w Żorach",
                                  "Żory", "24", ["2479"])], stan_z_internetu, "internet", skrot)

    inspektoraty.zasiej_z_programu()

    nazwy = [p["nazwa"] for p in inspektoraty.pozycje()]
    assert (nazwy == ["Żory — PINB w Żorach"]) is zostaje


@pytest.mark.parametrize("tresc", ["to nie jest JSON", "[]", '{"inspektoraty": "nie lista"}',
                                   b"\xff\xfe zle kodowanie"])
def test_zepsuty_plik_listy_nie_rusza_bazy_ani_startu(srodowisko, uruchom, tresc):
    inspektoraty._zapisz(LISTA[:1], "2026-11-27", "program", "stary")
    plik = srodowisko.szablony / inspektoraty.PLIK
    plik.write_bytes(tresc if isinstance(tresc, bytes) else tresc.encode("utf-8"))

    assert uruchom() == 200
    assert inspektoraty.zasiej_z_programu() == 0
    assert len(inspektoraty.pozycje()) == 1


def test_pozycje_po_wojewodztwach_i_po_polsku_alfabetycznie(srodowisko):
    """Zwykłe sortowanie stawia „Łask” za „Zgierzem”."""
    _plik_listy(srodowisko.szablony, LISTA)
    inspektoraty.zasiej_z_programu()

    pozycje = inspektoraty.pozycje()

    assert [(p["grupa"], p["nazwa"].split(" — ")[0]) for p in pozycje] == [
        ("dolnośląskie", "Bolesławiec"), ("łódzkie", "Kutno"), ("łódzkie", "Łask"),
        ("łódzkie", "Zgierz"), ("śląskie", "Tychy")]
    tychy = pozycje[-1]
    assert tychy["nazwa"] == "Tychy — PINB w Tychach (miasto Tychy)"
    assert tychy["powiaty"] == "2477"
    assert tychy["tekst"].startswith("Powiatowy Inspektorat\nNadzoru Budowlanego\nw Tychach\n")


def test_bez_bazy_pozycje_biora_sie_z_pliku(srodowisko):
    _plik_listy(srodowisko.szablony, LISTA)

    assert len(inspektoraty.pozycje()) == len(LISTA)


# --- pobieranie z internetu, w tle -----------------------------------------------------

def _csv(wiersze, naglowek=NAGLOWEK) -> bytes:
    bufor = io.StringIO()
    bufor.write(";".join(naglowek) + "\r\n")
    for w in wiersze:
        bufor.write(";".join(f'"{w.get(k, "")}"' for k in naglowek) + "\r\n")
    return bufor.getvalue().encode("utf-8")


class _Odpowiedz(io.BytesIO):
    def __init__(self, tresc: bytes, przed_czytaniem=None, zapowiedziane=None):
        super().__init__(tresc)
        self.headers = {"Content-Length": str(len(tresc) if zapowiedziane is None
                                              else zapowiedziane)}
        self._przed = przed_czytaniem

    def read(self, *args):
        if self._przed:
            self._przed()
        return super().read(*args)


class _Siec:
    """Podstawia GUNB i dane.gov.pl: słownik, listę plików Katalogu i sam plik CSV."""

    def __init__(self, slownik=SLOWNIK, katalog=KATALOG, csv=None, przed_czytaniem=None):
        self.slownik = [{"details": {}, "entries": [
            {"dictionaryEntryCode": w["klucz"], "value": w["nazwa"], "teryts": w["powiaty"],
             "isArchvial": False} for w in slownik]}]
        self.csv = csv if csv is not None else _csv(katalog)
        self.przed_czytaniem = przed_czytaniem
        self.urwij_po = None            # tyle bajtów pliku przychodzi, zapowiedź jest na cały
        self.adresy = []

    def __call__(self, zadanie, timeout=None):
        adres = getattr(zadanie, "full_url", zadanie)
        self.adresy.append(adres)
        if adres == inspektoraty.URL_SLOWNIK:
            return _Odpowiedz(json.dumps(self.slownik).encode())
        if adres == inspektoraty.URL_ZASOBY:
            return _Odpowiedz(json.dumps({"data": [
                {"attributes": {"file_url": "https://dane.example/stary.xlsx",
                                "data_date": "2026-12-01"}},
                {"attributes": {"file_url": "https://dane.example/export_gov.csv",
                                "download_url": "https://dane.example/zasob/1/file",
                                "data_date": "2026-11-27", "file_size": len(self.csv)}},
            ]}).encode())
        if adres == "https://dane.example/zasob/1/file":
            if self.urwij_po is not None:
                return _Odpowiedz(self.csv[:self.urwij_po], self.przed_czytaniem,
                                  zapowiedziane=len(self.csv))
            return _Odpowiedz(self.csv, self.przed_czytaniem)
        raise OSError(f"nieznany adres w teście: {adres}")


@pytest.fixture
def siec(srodowisko, monkeypatch):
    """Podstawiona sieć, powiaty w TERYT-cie i mały próg kompletności (jest 7 inspektoratów,
    a nie 376). Stara lista w bazie, żeby było widać, czy nieudane pobranie jej nie rusza —
    z urzędem, który podstawione źródła też znają: powiat, którego pobrana lista nie ma
    wcale, zatrzymuje pobranie (`_cofniete`)."""
    with db.polaczenie() as con:
        con.executemany("INSERT INTO teryt_jednostki (id, poziom, rodzic, nazwa)"
                        " VALUES (?, 'powiat', ?, ?)",
                        [(kod, woj, nazwa) for (woj, nazwa), kod in POWIATY.items()])
    inspektoraty._zapisz([dict(LISTA[3], regon="1")], "2026-10-29", "program", "stary")
    monkeypatch.setattr(inspektoraty, "NAJMNIEJ", 5)
    zrodla = _Siec()
    monkeypatch.setattr(inspektoraty.urllib.request, "urlopen", zrodla)
    return zrodla


def _zaczekaj(klient, limit=10.0):
    koniec = time.monotonic() + limit
    while time.monotonic() < koniec:
        postep = klient.get("/inspektoraty/postep").json()
        if not postep["trwa"]:
            return postep
        time.sleep(0.02)
    pytest.fail("pobieranie listy inspektoratów nie skończyło się")


def test_pobranie_z_internetu_podmienia_liste(klient, siec):
    odpowiedz = klient.post("/inspektoraty/aktualizuj").json()
    postep = _zaczekaj(klient)

    assert odpowiedz["ruszylo"] is True
    assert postep["blad"] == "" and "7 inspektoratów" in postep["komunikat"]
    assert postep["pobrano"] == postep["wszystkich"] == len(siec.csv)
    stan = inspektoraty.stan()
    assert (stan["inspektoratow"], stan["stan_na"], stan["skad"]) == (7, "2026-11-27", "internet")
    # plik xlsx z nowszą datą pominięty — czytamy tylko CSV
    assert "https://dane.example/stary.xlsx" not in siec.adresy
    ustawienia = klient.get("/ustawienia").text
    assert 'id="inspektoraty"' in ustawienia and "pobrane 20" in ustawienia


@pytest.mark.parametrize("zepsuj, komunikat", [
    (lambda s: setattr(s, "csv", _csv(KATALOG, [k for k in NAGLOWEK if k != "REGON"])),
     "inny układ niż zwykle"),
    (lambda s: setattr(s, "csv", b""), "jest pusty"),
    (lambda s: setattr(s, "slownik", {"blad": "zmieniony układ"}), "innym układzie"),
    (lambda s: setattr(s, "csv", _csv(KATALOG[:2])), "tylko 2 adresów"),
])
def test_zle_zrodlo_nie_zabiera_starej_listy(klient, siec, zepsuj, komunikat):
    zepsuj(siec)

    klient.post("/inspektoraty/aktualizuj")
    postep = _zaczekaj(klient)

    assert komunikat in postep["blad"]
    stan = inspektoraty.stan()
    assert (stan["inspektoratow"], stan["skad"], stan["stan_na"]) == (1, "program", "2026-10-29")


def test_urwany_katalog_nie_zastepuje_listy(klient, siec):
    """Serwer zamyka połączenie w połowie pliku, a `read` oddaje wtedy zwykły koniec
    pliku, bez błędu. Urwanie tuż za ostatnim inspektoratem daje listę, która wygląda
    na całą — o tym, że nie jest, mówi dopiero zapowiedziana długość pliku."""
    siec.urwij_po = siec.csv.rindex(b"\r\n", 0, siec.csv.index("TYCHACH-STARYCH".encode())) + 2

    klient.post("/inspektoraty/aktualizuj")
    postep = _zaczekaj(klient)

    assert "urwało się" in postep["blad"]
    stan = inspektoraty.stan()
    assert (stan["inspektoratow"], stan["skad"], stan["stan_na"]) == (1, "program", "2026-10-29")


def _pobierz(klient):
    klient.post("/inspektoraty/aktualizuj")
    return _zaczekaj(klient)


@pytest.mark.parametrize("zmien, komunikat", [
    # urząd zniknął z Katalogu (albo jego wiersz się nie połączył) — powiat traci adres
    (lambda katalog: [w for w in katalog if w["REGON"] != "2"], "powiat pszczyński — bez adresu"),
    # ten sam adres pod innym numerem REGON: to inny urząd, nie przeprowadzka
    (lambda katalog: [dict(w, REGON="99") if w["REGON"] == "1" else w for w in katalog],
     "miasto Tychy — inny urząd"),
])
def test_pobrana_lista_nie_zabiera_powiatom_adresu_ani_urzedu(klient, siec, zmien, komunikat):
    """Gdy Katalog zmieni nazwy albo układ, łączenie może się pomylić po cichu — dwa urzędy
    zamienią się adresami albo któryś powiat zostanie bez adresu. Pobranie z internetu nie
    może tego przenieść do listy: prawdziwą zmianę przydziału przywiezie lista z programu."""
    assert _pobierz(klient)["blad"] == ""
    przed = inspektoraty.pozycje()
    siec.csv = _csv(zmien(KATALOG))

    postep = _pobierz(klient)

    assert komunikat in postep["blad"] and "zostaje obecna lista" in postep["blad"]
    assert inspektoraty.pozycje() == przed


@pytest.mark.parametrize("zmien, komunikat", [
    # słownik GUNB wycofał wpis (albo go zgubił) — powiat nie ma w nowej liście nikogo
    (lambda slownik: [w for w in slownik if w["klucz"] != "sla_ps"],
     "powiat pszczyński — bez urzędu"),
    # ze wspólnego wpisu dwóch miast wypadło jedno
    (lambda slownik: [dict(w, powiaty=["2463"]) if w["klucz"] == "sla_ch" else w
                      for w in slownik], "miasto Świętochłowice — bez urzędu"),
], ids=["wpis_wycofany", "powiat_wypadl_ze_wspolnego"])
def test_pobrana_lista_nie_gubi_powiatow(klient, siec, zmien, komunikat):
    """Każdy powiat ma swój inspektorat, więc powiat, którego w pobranej liście nie ma
    wcale, to zawsze usterka źródła. Sprawdzanie patrzyło tylko na powiaty z nowej listy —
    taki, który z niej zniknął, przechodził bez słowa („Gotowe: 6 inspektoratów”),
    a formularz przestawał podpowiadać mu urząd."""
    assert _pobierz(klient)["blad"] == ""
    przed = inspektoraty.pozycje()
    siec.slownik = _Siec(slownik=zmien(SLOWNIK)).slownik

    postep = _pobierz(klient)

    assert komunikat in postep["blad"] and "zostaje obecna lista" in postep["blad"]
    assert inspektoraty.pozycje() == przed


def test_wspolny_urzad_bez_adresu_wymienia_kazdy_powiat_raz(klient, siec):
    """Urząd dwóch miast (Chorzów ze Świętochłowicami) traci wiersz w Katalogu. Komunikat
    wymieniał dwa razy ten sam napis z obu miastami — po jednym na każdy powiat."""
    assert _pobierz(klient)["blad"] == ""
    siec.csv = _csv([w for w in KATALOG if w["REGON"] != "5"])

    blad = _pobierz(klient)["blad"]

    assert "w 2 powiatach" in blad
    assert blad.count("miasto Chorzów") == 1 and blad.count("miasto Świętochłowice") == 1


TYCHY_NOWE = {"klucz": "sla_tn", "nazwa": "Powiatowy Inspektor Nadzoru Budowlanego "
                                          "w Tychach-Nowych", "powiaty": ["2477"]}


@pytest.mark.parametrize("zmien, komunikat, pobrana_wczesniej", [
    # wpis Pszczyny dostaje też Tychy, a wpis Tychów zostaje. Sprawdzanie brało dla
    # powiatu ostatni urząd z listy — tu akurat Tychy, więc przechodziło, a formularz
    # podpowiadał pierwszy z dwóch: Pszczynę, dla działki w Tychach
    (lambda slownik: [dict(w, powiaty=["2410", "2477"]) if w["klucz"] == "sla_ps" else w
                      for w in slownik], "miasto Tychy — dwa urzędy naraz", True),
    # nowy wpis bez pary w Katalogu, przed wpisem Tychów: bez adresu, więc na liście
    # formularza stoi pierwszy (pusta miejscowość) i to on byłby podpowiedzią
    (lambda slownik: [TYCHY_NOWE] + slownik, "miasto Tychy — dwa urzędy naraz", True),
    # powiat, którego obecna lista nie ma — dwa urzędy to usterka źródła i bez porównania
    (lambda slownik: [dict(w, powiaty=["2410", "2402"]) if w["klucz"] == "sla_ps" else w
                      for w in slownik], "powiat bielski — dwa urzędy naraz", False),
], ids=["drugi_urzad_z_adresem", "dopisany_bez_adresu", "powiat_spoza_obecnej_listy"])
def test_powiat_w_dwoch_urzedach_zatrzymuje_pobranie(klient, siec, zmien, komunikat,
                                                    pobrana_wczesniej):
    """Każdy powiat ma jeden inspektorat. Pobrana lista, w której powiat stoi pod dwoma
    urzędami, to pomyłka źródła (albo łączenia) — i to taka, której nie widać: formularz
    bierze pierwszy pasujący urząd, więc pismo szłoby do sąsiedniego powiatu, a po
    poprawce w słowniku GUNB następne pobranie odmawiałoby jako „inny urząd”."""
    if pobrana_wczesniej:
        assert _pobierz(klient)["blad"] == ""
    przed = inspektoraty.pozycje()
    siec.slownik = _Siec(slownik=zmien(SLOWNIK)).slownik

    postep = _pobierz(klient)

    assert komunikat in postep["blad"] and "zostaje obecna lista" in postep["blad"]
    # powiat raz, w jednym zdaniu — nie drugi raz jako „inny urząd” czy „bez adresu”
    assert postep["blad"].count(komunikat.split(" — ")[0]) == 1
    assert inspektoraty.pozycje() == przed


def test_przeprowadzka_urzedu_przechodzi(klient, siec):
    """Nowy adres tego samego urzędu to właśnie to, po co brat pobiera listę."""
    assert _pobierz(klient)["blad"] == ""
    siec.csv = _csv([dict(w, **{"Ulica siedziby": "ul. Bielska", "Numer budynku siedziby": "3"})
                     if w["REGON"] == "2" else w for w in KATALOG])

    assert _pobierz(klient)["blad"] == ""
    assert any("ul. Bielska 3" in p["tekst"] for p in inspektoraty.pozycje())


def test_poprawka_autora_dociera_mimo_pobranej_listy(klient, siec, srodowisko):
    """Brat pobrał listę z internetu, a autor poprawił potem adres w liście z programu —
    z tego samego miesiąca Katalogu. Data się nie zmienia, plik tak: poprawka ma dotrzeć.

    Program startuje tu **z** listą (`zasiej_z_programu`): przy pobranej liście zapisuje
    się odcisk listy z chwili startu, a nie z chwili pobrania — patrz test niżej."""
    tychy = dict(LISTA[3], regon="1")       # ten sam urząd co w podstawionych źródłach
    _plik_listy(srodowisko.szablony, [tychy], stan_na="2026-11-27")
    inspektoraty.zasiej_z_programu()
    assert _pobierz(klient)["blad"] == ""
    assert inspektoraty.zasiej_z_programu() == 0        # program nie przywiózł nic nowego

    _plik_listy(srodowisko.szablony, [dict(tychy, ulica="ul. Grota-Roweckiego 42")],
                stan_na="2026-11-27")

    assert inspektoraty.zasiej_z_programu() == 1
    assert inspektoraty.stan()["skad"] == "program"


def test_pobranie_w_starym_procesie_nie_zatrzymuje_poprawki_z_aktualizacji(
        klient, siec, srodowisko, monkeypatch):
    """Pułapka 33: program działa ze starym kodem, a drugie uruchomienie skrótu podmieniło
    już pliki — w tym listę z programu, poprawioną przez autora w tym samym miesiącu
    Katalogu. Pobranie skończone w starym procesie zapisywało odcisk **nowego** pliku,
    choć listę złożył stary kod; po ponownym uruchomieniu poprawka uchodziła za
    uwzględnioną i nie docierała, dopóki kolejne wydanie nie zmieniło pliku jeszcze raz."""
    tychy = dict(LISTA[3], regon="1", ulica="ul. Stefana Grota-Roweckiego 42")
    _plik_listy(srodowisko.szablony, [tychy], stan_na="2026-11-27")
    inspektoraty.zasiej_z_programu()                      # start programu
    # aktualizacja w trakcie pracy: poprawiony adres, Katalog z tego samego dnia
    _plik_listy(srodowisko.szablony, [dict(tychy, ulica="ul. Stefana Grota-Roweckiego 42A")],
                stan_na="2026-11-27")
    assert _pobierz(klient)["blad"] == ""                  # pobiera jeszcze stary proces

    monkeypatch.setattr(inspektoraty, "_odcisk_startowy", None, raising=False)  # nowy proces

    assert inspektoraty.zasiej_z_programu() == 1
    assert any("Grota-Roweckiego 42A" in p["tekst"] for p in inspektoraty.pozycje())


def test_brak_internetu_to_komunikat_po_polsku(klient, siec, monkeypatch):
    def bez_sieci(*args, **kwargs):
        raise OSError("[Errno -3] Temporary failure in name resolution")
    monkeypatch.setattr(inspektoraty.urllib.request, "urlopen", bez_sieci)

    klient.post("/inspektoraty/aktualizuj")
    postep = _zaczekaj(klient)

    assert "Sprawdź, czy komputer ma internet" in postep["blad"]
    assert "Errno" not in postep["blad"]
    assert inspektoraty.stan()["inspektoratow"] == 1


def test_przerwij_zatrzymuje_pobieranie_od_razu_i_zostawia_stara_liste(klient, siec):
    """Plik ma 47 MB, więc „Przerwij” ma zatrzymać pobieranie od razu, a nie po ściągnięciu
    całości. Prawdziwy Katalog to dziesiątki tysięcy innych podmiotów — tu kilka tysięcy."""
    szkoly = [_wiersz(f"SZKOŁA PODSTAWOWA NR {n}", "śląskie", "Tychy", "Tychy", "ul. Szkolna",
                      str(n), "43-100", str(1000 + n), typ="szkoły") for n in range(3000)]
    siec.csv = _csv(KATALOG + szkoly)
    siec.przed_czytaniem = inspektoraty.przerwij

    klient.post("/inspektoraty/aktualizuj")
    postep = _zaczekaj(klient)

    assert postep["przerwane"] is True and postep["blad"] == ""
    assert 0 < postep["pobrano"] < postep["wszystkich"] / 10
    assert inspektoraty.stan()["skad"] == "program"


def test_drugie_klikniecie_nie_startuje_drugiego_pobierania(klient, siec):
    import threading
    puszczaj = threading.Event()
    siec.przed_czytaniem = lambda: puszczaj.wait(5)

    pierwsze = klient.post("/inspektoraty/aktualizuj").json()
    drugie = klient.post("/inspektoraty/aktualizuj").json()
    puszczaj.set()
    _zaczekaj(klient)

    assert (pierwsze["ruszylo"], drugie["ruszylo"]) == (True, False)
    assert siec.adresy.count(inspektoraty.URL_SLOWNIK) == 1


def test_bez_teryt_mowi_co_zrobic(klient, siec):
    with db.polaczenie() as con:
        con.execute("DELETE FROM teryt_jednostki")

    klient.post("/inspektoraty/aktualizuj")
    postep = _zaczekaj(klient)

    assert "Najpierw pobierz listę jednostek TERYT" in postep["blad"]
    assert siec.adresy == []


def test_nieoczekiwany_blad_trafia_do_dziennika(klient, siec, srodowisko, monkeypatch):
    def awaria(*args):
        raise KeyError("Powiat siedziby")
    monkeypatch.setattr(inspektoraty, "polacz", awaria)

    klient.post("/inspektoraty/aktualizuj")
    postep = _zaczekaj(klient)

    assert "dane\\bledy.log" in postep["blad"] and "KeyError" not in postep["blad"]
    assert "KeyError" in (srodowisko.dane / "bledy.log").read_text(encoding="utf-8")
    assert inspektoraty.stan()["skad"] == "program"


# --- lista dostarczana z programem ---------------------------------------------------

@pytest.fixture(scope="module")
def dostarczona():
    return json.loads(PLIK.read_text(encoding="utf-8"))


def test_dostarczona_lista_obejmuje_kazdy_powiat_dokladnie_raz(dostarczona):
    powiaty = [p for r in dostarczona["inspektoraty"] for p in r["powiaty"]]

    assert len(powiaty) == len(set(powiaty)) == 380
    assert re.fullmatch(r"\d{4}-\d\d-\d\d", dostarczona["stan_na"])


def test_dostarczona_lista_ma_pelne_adresy(dostarczona):
    klucze = {"klucz", "regon", "nazwa", "ulica", "kod", "miejscowosc", "wojewodztwo",
              "powiaty", "obszar"}
    for r in dostarczona["inspektoraty"]:
        assert set(r) == klucze, r
        assert r["nazwa"].startswith(inspektoraty.PRZEDROSTEK + " "), r
        assert r["nazwa"] != r["nazwa"].upper(), r
        assert r["ulica"] and r["miejscowosc"] and r["obszar"], r
        assert re.fullmatch(r"\d\d-\d\d\d", r["kod"]), r
        assert r["wojewodztwo"] in inspektoraty.WOJEWODZTWA, r
        assert all(p[:2] == r["wojewodztwo"] for p in r["powiaty"]), r
        assert not re.match(r"(ul|al|pl)\. (Aleja|Aleje|Plac|Rynek|Osiedle)\b", r["ulica"]), r
        assert '"' not in r["ulica"], r


@pytest.mark.parametrize("powiat, nazwa, adres", [
    # adres, który brat wpisywał dotąd ręcznie w swoim oświadczeniu
    ("2477", "Powiatowy Inspektorat Nadzoru Budowlanego w Tychach",
     "ul. Stefana Grota-Roweckiego 42, 43-100 Tychy"),
    ("2410", "Powiatowy Inspektorat Nadzoru Budowlanego w Pszczynie",
     "ul. Wojciecha Korfantego 6, 43-200 Pszczyna"),
    # Świętochłowice nie mają własnego inspektoratu — obsługuje je Chorzów
    ("2476", "Powiatowy Inspektorat Nadzoru Budowlanego w Chorzowie",
     "pl. Powstańców Śląskich 1, 41-500 Chorzów"),
    # powiat rybnicki obsługuje inspektorat miejski
    ("2412", "Powiatowy Inspektorat Nadzoru Budowlanego dla Miasta Rybnika",
     "ul. Jankowicka 1, 44-200 Rybnik"),
    # Katalog pisze „w Jaworznie”, a adres jest z Jawora (dolnośląskie)
    ("0205", "Powiatowy Inspektorat Nadzoru Budowlanego w Jaworze",
     "ul. Księcia Józefa Poniatowskiego 25, 59-400 Jawor"),
    ("2402", "Powiatowy Inspektorat Nadzoru Budowlanego dla Powiatu Bielskiego",
     "ul. Piastowska 40, 43-300 Bielsko-Biała"),
    ("2461", "Powiatowy Inspektorat Nadzoru Budowlanego dla Miasta Bielska-Białej",
     "pl. Ratuszowy 9, 43-300 Bielsko-Biała"),
    # Katalog się myli — sprawdzone na stronach samych inspektoratów (10.12.2026),
    # poprawki w `POPRAWKI_ADRESU`
    ("1429", "Powiatowy Inspektorat Nadzoru Budowlanego w Sokołowie Podlaskim",
     "ul. Oleksiaka Wichury 3A pok. 19, 08-300 Sokołów Podlaski"),
    ("0212", "Powiatowy Inspektorat Nadzoru Budowlanego w Lwówku Śląskim",
     "al. Wojska Polskiego 25D, 59-600 Lwówek Śląski"),
    ("0407", "Powiatowy Inspektorat Nadzoru Budowlanego w Inowrocławiu",
     "al. Ratuszowa 38, 88-100 Inowrocław"),
    ("1426", "Powiatowy Inspektorat Nadzoru Budowlanego w Siedlcach",
     "ul. Józefa Piłsudskiego 40, 08-110 Siedlce"),
    ("1603", "Powiatowy Inspektorat Nadzoru Budowlanego w Powiecie Kędzierzyńsko-Kozielskim",
     "ul. Konstantego Damrota 30, 47-220 Kędzierzyn-Koźle"),
    ("2404", "Powiatowy Inspektorat Nadzoru Budowlanego w Częstochowie",
     "ul. Jana III Sobieskiego 9, 42-217 Częstochowa"),
    # powiat koszaliński — Katalog daje mu budynek inspektoratu miejskiego
    ("3209", "Powiatowy Inspektorat Nadzoru Budowlanego w Koszalinie",
     "ul. Racławicka 13, 75-620 Koszalin"),
    ("3261", "Powiatowy Inspektorat Nadzoru Budowlanego dla Miasta na prawach powiatu "
             "w Koszalinie", "ul. Władysława Andersa 34, 75-950 Koszalin"),
    ("3202", "Powiatowy Inspektorat Nadzoru Budowlanego w Choszcznie",
     "ul. Bolesława Chrobrego 27A, 73-200 Choszczno"),
    ("3204", "Powiatowy Inspektorat Nadzoru Budowlanego w Goleniowie",
     "ul. Stanisława Mikołajczyka 42/9A, 72-100 Goleniów"),
    # tu rację miał Katalog, a karty BIP i wykazy WINB-ów podają adres sprzed przeprowadzki
    ("1005", "Powiatowy Inspektorat Nadzoru Budowlanego w Łowiczu",
     "ul. Nowa 5, 99-400 Łowicz"),
    # w Płocku oba inspektoraty nazywają się tak samo (WINB rozróżnia je dopiskiem „(g)”
    # i „(z)”, a ogłoszenia o naborze nie robią tego wcale) — o urzędzie mówi adres
    ("1462", "Powiatowy Inspektorat Nadzoru Budowlanego w Płocku",
     "ul. Kazimierza Wielkiego 6, 09-400 Płock"),
    ("1419", "Powiatowy Inspektorat Nadzoru Budowlanego w Płocku",
     "ul. Kostrogaj 1, 09-400 Płock"),
])
def test_dostarczona_lista_kieruje_do_wlasciwego_urzedu(dostarczona, powiat, nazwa, adres):
    rekord = next(r for r in dostarczona["inspektoraty"] if powiat in r["powiaty"])

    assert (rekord["nazwa"], f"{rekord['ulica']}, {rekord['kod']} {rekord['miejscowosc']}") \
        == (nazwa, adres)


def test_formularz_ma_liste_inspektoratow_z_programu(klient, srodowisko):
    """Od pierwszego uruchomienia, bez internetu: lista z programu trafia do bazy przy
    starcie, a formularz pokazuje ją z podziałem na województwa."""
    from test_oswiadczenie_pinb import FORMATKI
    for nazwa in FORMATKI + (inspektoraty.PLIK,):
        shutil.copy(KORZEN / "szablony" / nazwa, srodowisko.szablony / nazwa)
    inspektoraty.zasiej_z_programu()

    strona = klient.get("/nowy/spis_tresci_wzor").text

    lista = strona[strona.index('id="b_pinb_adresat"'):]
    lista = lista[:lista.index("</select>")]
    assert lista.count("<optgroup") == 16
    assert lista.count("<option") == len(json.loads(PLIK.read_text(encoding="utf-8"))
                                         ["inspektoraty"])
    assert 'data-powiaty="2463,2476"' in lista
    assert "Pszczyna — PINB w Pszczynie (powiat pszczyński)" in lista
    ustawienia = klient.get("/ustawienia").text
    assert "lista dostarczona z programem" in ustawienia


@pytest.mark.parametrize("zmien, zapisany", [
    (lambda slownik: slownik, True),
    (lambda slownik: [dict(w, powiaty=["2410", "2477"]) if w["klucz"] == "sla_ps" else w
                      for w in slownik], False),
], ids=["zwykla_lista", "powiat_pod_dwoma_urzedami"])
def test_skrypt_nie_zapisuje_listy_z_powiatem_pod_dwoma_urzedami(tmp_path, monkeypatch, capsys,
                                                                 zmien, zapisany):
    """Listę z programu program wczytuje przy starcie bez porównywania z obecną, więc
    strażnik z pobierania w Ustawieniach musi stać też w skrypcie, który ją buduje."""
    import sys
    sys.path.insert(0, str(KORZEN / "narzedzia"))
    import zbuduj_liste_pinb as budowa

    slownik = tmp_path / "ckob.json"
    slownik.write_text(json.dumps(_Siec(slownik=zmien(SLOWNIK)).slownik), encoding="utf-8")
    katalog = tmp_path / "export_gov.csv"
    katalog.write_bytes(_csv(KATALOG))
    cel = tmp_path / inspektoraty.PLIK
    monkeypatch.setattr(budowa, "_powiaty", lambda terc: POWIATY)
    monkeypatch.setattr(inspektoraty, "NAJMNIEJ", 5)
    monkeypatch.setattr(sys, "argv", ["zbuduj_liste_pinb.py", "--slownik", str(slownik),
                                      "--katalog", str(katalog), "--stan-na", "2026-11-27",
                                      "--cel", str(cel)])

    wynik = budowa.main()

    assert (wynik == 0) == zapisany and cel.exists() == zapisany
    assert ("miasto Tychy — dwa urzędy naraz" in capsys.readouterr().err) != zapisany
