"""Poprawianie operatu nie gubi tego, co brat kiedyś wpisał.

Dwie drogi, którymi dane znikały po cichu przy „Popraw”: lista wyboru, w której
zapisanej wartości nie ma już wśród opcji, i sekcja wyłączona odznaczeniem pozycji
w spisie treści — przeglądarka nie wysyła wyłączonych pól, więc zapis kasował ich
zawartość. Dokumenty mają przy tym wychodzić dokładnie takie jak dotąd: wyłączona
sekcja do dokumentu nie wchodzi.
"""
from __future__ import annotations

import json
import re
import zipfile
from datetime import date

import pytest

from app import db, main, operaty, szablony
from test_trasy import FORMULARZ, OPIS_OPERATU   # tests/ nie jest pakietem

OPIS = {
    **OPIS_OPERATU,
    "pola": OPIS_OPERATU["pola"] + [
        {"klucz": "rodzaj", "typ": "select", "opcje": ["pomiar", "wznowienie"]},
        {"klucz": "sprawozdanie", "typ": "checkbox", "etykieta": "Sprawozdanie"},
        {"klucz": "opis_prac", "etykieta": "Opis prac", "aktywne_gdy": "sprawozdanie"},
        {"klucz": "spis", "typ": "wybor_wielokrotny", "opcje": ["Mapa", "Wykaz"],
         "zawsze": ["Mapa"]},
        {"klucz": "wykaz_uwagi", "etykieta": "Uwagi do wykazu", "aktywne_gdy": "spis:Wykaz"},
        {"klucz": "wykaz_zmiany", "typ": "checkbox", "etykieta": "Zmiany",
         "aktywne_gdy": "spis:Wykaz"},
        {"klucz": "wykaz_szczegoly", "etykieta": "Szczegóły", "aktywne_gdy": "wykaz_zmiany"},
    ]}
AKAPITY = ["Robota: {{ nr_roboty }}", "Rodzaj: {{ rodzaj }}", "Opis: {{ opis_prac }}",
           "Uwagi: {{ wykaz_uwagi }}", "Szczegóły: {{ wykaz_szczegoly }}"]


def _szablon(klient):
    klient.srodowisko.dodaj_szablon("spis_tresci_wzor", AKAPITY, opis=OPIS)


def _tekst(klient, wpis) -> str:
    plik = klient.srodowisko.wyniki / wpis["katalog"] / "spis_tresci.docx"
    with zipfile.ZipFile(plik) as archiwum:
        return re.sub(r"<[^>]+>", "", archiwum.read("word/document.xml").decode("utf-8"))


def _wartosc_pola(strona: str, nazwa: str) -> str | None:
    znalezione = re.search(r'name="pole__' + nazwa + r'"[^>]*value="([^"]*)"', strona)
    return znalezione.group(1) if znalezione else None


# --- lista wyboru -------------------------------------------------------------

def test_wartosc_listy_spoza_opcji_zostaje_przy_poprawianiu(klient):
    """Opcje listy siedzą w `.json` formatki i zmieniają się z wersjami programu.
    Wartość zapisana kiedyś, której dziś na liście nie ma, ginęła przy samym otwarciu
    „Popraw”: przeglądarka zaznaczała pierwszą opcję i zapis ją utrwalał. Pole w karcie
    sekcji zachowywało ją od dawna — zwykła lista nie."""
    _szablon(klient)
    klient.post("/generuj/spis_tresci_wzor", follow_redirects=False,
                data={**FORMULARZ, "pole__rodzaj": "pomiar"})
    wpis = db.dokumenty()[0]
    dane = json.loads(wpis["dane_json"])
    dane["rodzaj"] = "podział"                         # wartość sprzed zmiany listy
    db.zaktualizuj_dokument(wpis["id"], wpis["tytul"], dane, wpis["plik_docx"],
                            wpis["katalog"], "")

    strona = klient.get(f"/nowy/spis_tresci_wzor?edytuj={wpis['id']}").text

    lista = strona.split('name="pole__rodzaj"')[1].split("</select>")[0]
    assert '<option value="podział" selected>' in lista
    assert lista.count("selected") == 1


# --- sekcje wyłączone odznaczeniem ---------------------------------------------

def test_odznaczona_sekcja_nie_traci_danych_przy_poprawianiu(klient):
    """Brat odznacza „Sprawozdanie”, zapisuje — i przy następnym „Popraw” opisu prac
    już nie było: wyłączonego pola przeglądarka nie wysyła, a zapis nadpisywał dane
    tym, co przyszło. Teraz dane wyłączonej sekcji zostają w historii, a gdy zaznaczy
    ją z powrotem, formularz ma je na miejscu. Do dokumentu dalej nie wchodzą."""
    _szablon(klient)
    klient.post("/generuj/spis_tresci_wzor", follow_redirects=False,
                data={**FORMULARZ, "pole__sprawozdanie": "on", "pole__opis_prac": "Pomiar"})
    wpis = db.dokumenty()[0]
    assert "Opis: Pomiar" in _tekst(klient, wpis)

    # tak wysyła przeglądarka: bez odznaczonego przełącznika i bez wyłączonego pola
    odpowiedz = klient.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                            data=FORMULARZ, follow_redirects=False)

    assert odpowiedz.status_code == 303
    assert "Pomiar" not in _tekst(klient, wpis), "wyłączona sekcja weszła do dokumentu"
    assert json.loads(db.dokument(wpis["id"])["dane_json"])["opis_prac"] == "Pomiar"
    # `operat.json` ma przeżyć utratę bazy, więc mówi to samo co historia
    opis = klient.srodowisko.wyniki / wpis["katalog"] / "operat.json"
    assert json.loads(opis.read_text(encoding="utf-8"))["dane"]["opis_prac"] == "Pomiar"
    strona = klient.get(f"/nowy/spis_tresci_wzor?edytuj={wpis['id']}").text
    assert _wartosc_pola(strona, "opis_prac") == "Pomiar"


def test_pole_przyslane_przez_przegladarke_nie_jest_zastepowane(klient):
    """Zachowujemy wyłącznie to, czego przeglądarka nie przysłała. Gdy pole przyszło —
    choćby puste, bo przeglądarka bez skryptów niczego nie wyszarza — brat mógł je
    świadomie wyczyścić i zapisujemy to, co przyszło, a nie starą wartość."""
    _szablon(klient)
    klient.post("/generuj/spis_tresci_wzor", follow_redirects=False,
                data={**FORMULARZ, "pole__sprawozdanie": "on", "pole__opis_prac": "Pomiar"})
    wpis = db.dokumenty()[0]

    klient.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}", follow_redirects=False,
                data={**FORMULARZ, "pole__opis_prac": ""})

    assert not json.loads(db.dokument(wpis["id"])["dane_json"]).get("opis_prac")


def test_formularz_po_bledzie_ma_dane_wylaczonej_sekcji(klient):
    """Po „Uzupełnij wymagane pola” formularz wraca z tym, co przyszło — a wyłączonej
    sekcji przeglądarka nie przysłała. Gdyby wróciła pusta, brat zaznaczyłby pozycję
    z powrotem i zobaczył, że opis zniknął, choć w historii nadal jest."""
    _szablon(klient)
    klient.post("/generuj/spis_tresci_wzor", follow_redirects=False,
                data={**FORMULARZ, "pole__sprawozdanie": "on", "pole__opis_prac": "Pomiar"})
    wpis = db.dokumenty()[0]

    strona = klient.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                         data={**FORMULARZ, "pole__nr_roboty": ""}).text

    assert "Uzupełnij wymagane pola" in strona
    assert _wartosc_pola(strona, "opis_prac") == "Pomiar"


OPIS_STARTOWE = {
    **OPIS_OPERATU,
    "pola": OPIS_OPERATU["pola"] + [
        {"klucz": "sprawozdanie", "typ": "checkbox", "etykieta": "Sprawozdanie"},
        {"klucz": "metoda", "etykieta": "Metoda", "domyslnie": "GNSS",
         "aktywne_gdy": "sprawozdanie"},
        {"klucz": "data_odbioru", "typ": "date", "etykieta": "Data odbioru",
         "domyslnie": "dzisiaj", "aktywne_gdy": "sprawozdanie"},
        {"klucz": "bazy", "typ": "wybor_wielokrotny", "opcje": ["BDOT500", "GESUT"],
         "domyslne": ["GESUT"], "aktywne_gdy": "sprawozdanie"},
    ]}


@pytest.mark.parametrize("poprawka", [False, True], ids=["nowy", "poprawka"])
def test_formularz_po_bledzie_ma_wartosci_startowe_wylaczonej_sekcji(klient, poprawka):
    """Wyłączonych pól przeglądarka nie wysyła, więc po „Uzupełnij wymagane pola”
    formularz wracał bez ich wartości startowych: brat włączał potem sekcję i dostawał
    puste pola tam, gdzie świeży formularz ma „GNSS” i dzisiejszą datę (w oświadczeniu
    do PINB — datę zgłoszenia i „Budynek mieszkalny jednorodzinny”)."""
    klient.srodowisko.dodaj_szablon("spis_tresci_wzor", AKAPITY, opis=OPIS_STARTOWE)
    adres = "/generuj/spis_tresci_wzor"
    if poprawka:                     # operat zapisany z wyłączoną sekcją, teraz „Popraw”
        klient.post(adres, follow_redirects=False, data=FORMULARZ)
        adres += f"?edytuj={db.dokumenty()[0]['id']}"

    strona = klient.post(adres, data={**FORMULARZ, "pole__nr_roboty": ""}).text

    assert "Uzupełnij wymagane pola" in strona
    assert _wartosc_pola(strona, "metoda") == "GNSS"
    assert _wartosc_pola(strona, "data_odbioru") == date.today().isoformat()
    if not poprawka:
        # przy poprawce lista wraca taka, jak zapisana (pusta) — jak w samym „Popraw”
        assert re.search(r'name="pole__bazy" value="GESUT"\s+checked', strona)
        assert not re.search(r'name="pole__bazy" value="BDOT500"\s+checked', strona)


@pytest.mark.parametrize("przelacznik", [{"pole__sprawozdanie": "on"}, {}],
                         ids=["sekcja_wlaczona", "przegladarka_bez_skryptow"])
def test_wartosc_startowa_nie_zastepuje_tego_co_przyszlo(klient, przelacznik):
    """Wartość startowa wraca tylko w pole, którego przeglądarka nie przysłała. Pole
    wyczyszczone przez brata wraca puste — tak, jak je zostawił; także przy sekcji, która
    dla serwera jest wyłączona, ale przyszła (przeglądarka bez skryptów niczego nie
    wyszarza)."""
    klient.srodowisko.dodaj_szablon("spis_tresci_wzor", AKAPITY, opis=OPIS_STARTOWE)

    strona = klient.post("/generuj/spis_tresci_wzor", data={
        **FORMULARZ, "pole__nr_roboty": "", **przelacznik, "pole__metoda": "",
        "pole__data_odbioru": ""}).text

    assert "Uzupełnij wymagane pola" in strona
    assert _wartosc_pola(strona, "metoda") == ""
    assert _wartosc_pola(strona, "data_odbioru") == ""
    if przelacznik:
        # Odznaczone pola wyboru nie przychodzą wcale, tak samo jak wyłączone — więc
        # o liście rozstrzyga tylko to, czy sekcja jest włączona (jak przy `zachowane`).
        assert not re.search(r'name="pole__bazy" value="GESUT"\s+checked', strona)


def test_zachowana_wartosc_wygrywa_z_wartoscia_startowa(klient):
    """Sekcja wyłączona przy „Popraw”: po błędzie wraca to, co brat wpisał kiedyś
    (tachimetr), a nie wartość startowa ze świeżego formularza (GNSS)."""
    klient.srodowisko.dodaj_szablon("spis_tresci_wzor", AKAPITY, opis=OPIS_STARTOWE)
    klient.post("/generuj/spis_tresci_wzor", follow_redirects=False, data={
        **FORMULARZ, "pole__sprawozdanie": "on", "pole__metoda": "Tachimetr",
        "pole__data_odbioru": "2026-03-02", "pole__bazy": "BDOT500"})
    wpis = db.dokumenty()[0]

    strona = klient.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                         data={**FORMULARZ, "pole__nr_roboty": ""}).text

    assert "Uzupełnij wymagane pola" in strona
    assert _wartosc_pola(strona, "metoda") == "Tachimetr"
    assert _wartosc_pola(strona, "data_odbioru") == "2026-03-02"
    assert re.search(r'name="pole__bazy" value="BDOT500"\s+checked', strona)
    assert not re.search(r'name="pole__bazy" value="GESUT"\s+checked', strona)


def test_wartosci_startowe_nie_wchodza_do_zapisu(klient):
    """Wartości startowe wracają tylko do formularza po błędzie — w zapisanym operacie
    wyłączonej sekcji zostaje to, co przyszło (nowy operat niczego nie zachowuje)."""
    klient.srodowisko.dodaj_szablon("spis_tresci_wzor", AKAPITY + ["Metoda: {{ metoda }}"],
                                    opis=OPIS_STARTOWE)

    klient.post("/generuj/spis_tresci_wzor", follow_redirects=False, data=FORMULARZ)

    wpis = db.dokumenty()[0]
    zapisane = json.loads(db.dokument(wpis["id"])["dane_json"])
    assert "metoda" not in zapisane and "data_odbioru" not in zapisane
    assert "GNSS" not in _tekst(klient, wpis)


def test_wartosci_startowe_nie_wchodza_do_zapisu_przy_poprawce(klient):
    """To samo przy „Popraw”: sekcja wyłączona od początku dostaje wartości startowe tylko
    w formularzu po błędzie. Zapisane przy operacie wyglądałyby jak wpisane przez brata —
    i zostałyby z nim na zawsze, bo wyłączonych pól przeglądarka nie wysyła."""
    klient.srodowisko.dodaj_szablon("spis_tresci_wzor", AKAPITY + ["Metoda: {{ metoda }}"],
                                    opis=OPIS_STARTOWE)
    klient.post("/generuj/spis_tresci_wzor", follow_redirects=False, data=FORMULARZ)
    wpis = db.dokumenty()[0]

    klient.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}", follow_redirects=False,
                data=FORMULARZ)

    zapisane = json.loads(db.dokument(wpis["id"])["dane_json"])
    assert "metoda" not in zapisane and "data_odbioru" not in zapisane
    opis = operaty.opis(klient.srodowisko.wyniki / wpis["katalog"])
    assert "metoda" not in opis["dane"] and "data_odbioru" not in opis["dane"]


def test_strona_operatu_nie_pokazuje_danych_wylaczonej_sekcji(klient):
    """Zachowane dane nie wchodzą do dokumentu, więc strona operatu, która mówi, co w nim
    jest, też ich nie pokazuje — inaczej brat szukałby w dokumencie opisu, którego tam nie ma."""
    _szablon(klient)
    klient.post("/generuj/spis_tresci_wzor", follow_redirects=False,
                data={**FORMULARZ, "pole__sprawozdanie": "on", "pole__opis_prac": "Pomiar"})
    wpis = db.dokumenty()[0]
    assert "Pomiar" in klient.get(f"/dokument/{wpis['id']}").text

    klient.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}", data=FORMULARZ,
                follow_redirects=False)

    assert "Pomiar" not in klient.get(f"/dokument/{wpis['id']}").text


def test_dane_sekcji_pozycji_spisu_i_lancuch_przelacznikow_zostaja(klient):
    """To samo dla pozycji spisu treści (`spis:Wykaz`) i dla łańcucha: przełącznik,
    który sam jest wyłączony, liczy się jak odznaczony (tak samo jak w przeglądarce),
    więc zależne od niego pole też zachowuje dane."""
    _szablon(klient)
    klient.post("/generuj/spis_tresci_wzor", follow_redirects=False, data={
        **FORMULARZ, "pole__spis": "Wykaz", "pole__wykaz_uwagi": "Dwa budynki",
        "pole__wykaz_zmiany": "on", "pole__wykaz_szczegoly": "Nowa bryła"})
    wpis = db.dokumenty()[0]

    klient.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}", data=FORMULARZ,
                follow_redirects=False)

    zapisane = json.loads(db.dokument(wpis["id"])["dane_json"])
    assert zapisane["wykaz_uwagi"] == "Dwa budynki"
    assert zapisane["wykaz_zmiany"] is True and zapisane["wykaz_szczegoly"] == "Nowa bryła"
    tekst = _tekst(klient, wpis)
    assert "Dwa budynki" not in tekst and "Nowa bryła" not in tekst


def test_pole_aktywne_czyta_przelaczniki_jak_przegladarka():
    """Serwer musi rozstrzygać o aktywności tak samo jak skrypt formularza — inaczej
    zachowałby dane pól, które przeglądarka wysłała, albo zgubił te, których nie wysłała.
    Pozycja „zawsze” jest w formularzu wyłączona (zaznaczona na stałe), więc skrypt
    traktuje ją jak odznaczoną; nieznany przełącznik niczego nie wyłącza."""
    from app import szablony

    pola = {p["klucz"]: szablony.Pole(etykieta=p["klucz"], **{
                k: v for k, v in p.items()
                if k in ("klucz", "typ", "opcje", "zawsze", "aktywne_gdy")})
            for p in OPIS["pola"]}
    szablon = szablony.Szablon(id="x", plik=None, nazwa="x", pola=list(pola.values()))
    aktywne = lambda klucz, dane: main._pole_aktywne(szablon, pola[klucz], dane)  # noqa: E731

    assert aktywne("opis_prac", {"sprawozdanie": True})
    assert not aktywne("opis_prac", {"sprawozdanie": False})
    assert aktywne("wykaz_uwagi", {"spis": ["Mapa", "Wykaz"]})
    assert not aktywne("wykaz_uwagi", {"spis": ["Mapa"]})
    assert not aktywne("wykaz_szczegoly", {"spis": ["Mapa"], "wykaz_zmiany": True})
    assert aktywne("wykaz_szczegoly", {"spis": ["Wykaz"], "wykaz_zmiany": True})
    zawsze = szablony.Pole(klucz="z", etykieta="z", aktywne_gdy="spis:Mapa")
    assert not main._pole_aktywne(szablon, zawsze, {"spis": ["Mapa"]})
    obcy = szablony.Pole(klucz="o", etykieta="o", aktywne_gdy="nie_ma_takiego")
    assert main._pole_aktywne(szablon, obcy, {})


def test_karta_nieobecna_tylko_po_polach_ktore_przegladarka_wysyla_zawsze():
    """Karta dokumentu jest nieobecna (zakładka sprzed aktualizacji), gdy przeglądarka nie
    przysłała żadnego z jej pól, które wysyła zawsze — wtedy nieobecna jest cała, razem
    z polem wyboru. Karta bez takich pól (same sekcje wykazów albo pola z ustawień, których
    formularz nie rysuje) nie ma po czym się rozpoznać i nieobecna nie jest nigdy: inaczej
    wykaz z wypełnionymi kartami nie powstawałby przy żadnym zapisie."""
    karta = "spis:Pismo"
    pola = [
        szablony.Pole(klucz="spis", etykieta="spis", typ="wybor_wielokrotny",
                      opcje=["Pismo", "Wykaz", "Stałe"],
                      dokumenty={"Pismo": "pismo", "Wykaz": "wykaz", "Stałe": "stale"}),
        szablony.Pole(klucz="data", etykieta="data", typ="date", aktywne_gdy=karta),
        szablony.Pole(klucz="adres", etykieta="adres", typ="textarea", aktywne_gdy=karta),
        szablony.Pole(klucz="wybor", etykieta="wybor", typ="radio", aktywne_gdy=karta),
        szablony.Pole(klucz="pieczatka", etykieta="p", zrodlo="ustawienia", aktywne_gdy=karta),
        szablony.Pole(klucz="wykazy", etykieta="w", typ="sekcje", aktywne_gdy="spis:Wykaz"),
        szablony.Pole(klucz="firma", etykieta="f", zrodlo="ustawienia", aktywne_gdy="spis:Stałe"),
    ]
    szablon = szablony.Szablon(id="x", plik=None, nazwa="x", pola=pola)
    dane = {"spis": ["Pismo", "Wykaz", "Stałe"]}

    assert main._nieobecne(szablon, dane, {"pole__spis": "Pismo"}) == (
        {"data", "adres", "wybor"}, {karta})
    # karta była — choćby pusta
    assert main._nieobecne(szablon, dane, {"pole__spis": "Pismo", "pole__data": "",
                                           "pole__adres": ""}) == (set(), set())
    # wyłączona karta to nie brak karty
    assert main._nieobecne(szablon, {"spis": []}, {}) == (set(), set())


def test_pole_wlaczane_lista_dokumentow_nie_uchodzi_za_nieobecne():
    """Pozycja listy „dokumenty” też włącza pola, ale czy skrypt formularza je wyszarzył,
    zależy od szablonów — `_pole_aktywne` nie zgaduje i mówi „włączone”. Dla `_nieobecne`
    to za mało: pole wyszarzone odznaczonym dokumentem nie przychodzi, więc uchodziło za
    nieobecne (zakładka sprzed aktualizacji) i jego dawna treść zostawała w historii."""
    dokumenty = szablony.Pole(klucz="dokumenty", etykieta="d", typ="dokumenty")
    uwagi = szablony.Pole(klucz="uwagi_pisma", etykieta="u", aktywne_gdy="dokumenty:pismo_wzor")
    # zależne od zależnego — łańcuch też przechodzi przez listę „dokumenty”
    dalej = szablony.Pole(klucz="dalej", etykieta="d", aktywne_gdy="przelacznik")
    przelacznik = szablony.Pole(klucz="przelacznik", etykieta="p", typ="checkbox",
                                aktywne_gdy="dokumenty:pismo_wzor")
    zwykle = szablony.Pole(klucz="zwykle", etykieta="z")
    szablon = szablony.Szablon(id="x", plik=None, nazwa="x",
                               pola=[dokumenty, uwagi, przelacznik, dalej, zwykle])

    assert main._nieobecne(szablon, {"dokumenty": [], "przelacznik": True}, {}) == (
        {"zwykle"}, set())


OPIS_Z_PISMEM = {
    **OPIS_OPERATU,
    "pola": OPIS_OPERATU["pola"] + [
        {"klucz": "dokumenty", "typ": "dokumenty", "etykieta": "Wygeneruj też"},
        {"klucz": "uwagi_pisma", "etykieta": "Uwagi do pisma",
         "aktywne_gdy": "dokumenty:pismo_wzor"},
    ]}


def test_dane_pola_wylaczonego_odznaczonym_dokumentem_nie_zostaja(klient):
    """Jak dawniej (przed `_nieobecne`): dokument odznaczony na liście „dokumenty” zabiera
    ze sobą dane pól, które włączał — nie zostają w historii i strona operatu ich nie
    pokazuje, skoro dokumentu już nie ma. Serwer nie wie na pewno, czy formularz je
    wyszarzył, więc niczego tu nie zachowuje."""
    klient.srodowisko.dodaj_szablon("spis_tresci_wzor", ["Robota: {{ nr_roboty }}"],
                                    opis=OPIS_Z_PISMEM)
    klient.srodowisko.dodaj_szablon("pismo_wzor", ["Uwagi: {{ uwagi_pisma }}"])
    klient.post("/generuj/spis_tresci_wzor", follow_redirects=False,
                data={**FORMULARZ, "pole__dokumenty": "pismo_wzor",
                      "pole__uwagi_pisma": "Uwaga do pisma"})
    wpis = db.dokumenty()[0]
    assert (klient.srodowisko.wyniki / wpis["katalog"] / "pismo.docx").is_file()

    # „Popraw”: pismo odznaczone, więc skrypt wyszarza uwagi i przeglądarka ich nie wysyła
    odpowiedz = klient.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                            follow_redirects=False, data=FORMULARZ)

    assert odpowiedz.status_code == 303
    assert "uwagi_pisma" not in json.loads(db.dokument(wpis["id"])["dane_json"])
    assert "Uwaga do pisma" not in klient.get(f"/dokument/{wpis['id']}").text


def test_pole_aktywne_nie_zgaduje_tego_czego_przegladarka_nie_wylacza():
    """Gdzie skrypt formularza pola nie wyszarza, serwer nie może uznać go za wyłączone —
    inaczej przywróciłby dane, które brat świadomie wyczyścił, a strona operatu ukryłaby
    dane, które weszły do dokumentu. Tak jest z tabelą i polem TERYT (formularz nie daje
    im `data-aktywne-gdy`), z `klucz:on` (pole wyboru bez `value` nie pasuje do
    `[value="on"]`) i z pozycją listy „dokumenty” (czy formularz ją pokazuje, zależy od
    szablonów — tego serwer tu nie zgaduje)."""
    from app import szablony

    przelacznik = szablony.Pole(klucz="spr", etykieta="spr", typ="checkbox")
    dokumenty = szablony.Pole(klucz="dok", etykieta="dok", typ="dokumenty")
    szablon = szablony.Szablon(id="x", plik=None, nazwa="x", pola=[przelacznik, dokumenty])
    aktywne = lambda **pole: main._pole_aktywne(  # noqa: E731
        szablon, szablony.Pole(klucz="p", etykieta="p", **pole), {"spr": False, "dok": []})

    assert not aktywne(aktywne_gdy="spr")                        # zwykłe pole: wyłączone
    assert aktywne(typ="tabela", aktywne_gdy="spr")
    assert aktywne(typ="teryt", aktywne_gdy="spr")
    assert aktywne(aktywne_gdy="spr:on")
    assert aktywne(aktywne_gdy="dok:sprawozdanie_techniczne_wzor")
    assert aktywne(aktywne_gdy="dok")


def test_poprawka_przy_danych_niebedacych_slownikiem(klient):
    """Pułapka 36: poprawny JSON to nie zawsze słownik. Wpis z `null` w danych (ręczna
    edycja bazy, przerwany zapis) nie może wywracać poprawki — zachowywać nie ma czego."""
    _szablon(klient)
    klient.post("/generuj/spis_tresci_wzor", follow_redirects=False, data=FORMULARZ)
    wpis = db.dokumenty()[0]
    with db.polaczenie() as polaczenie:
        polaczenie.execute("UPDATE dokumenty SET dane_json = 'null' WHERE id = ?", (wpis["id"],))

    odpowiedz = klient.post(f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}", data=FORMULARZ,
                            follow_redirects=False)

    assert odpowiedz.status_code == 303
