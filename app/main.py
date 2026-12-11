"""Aplikacja webowa: formularz -> gotowy .docx / .pdf.

Chodzi lokalnie na komputerze użytkownika (127.0.0.1), więc nie ma logowania
ani multitenancy — to celowe uproszczenie.
"""
from __future__ import annotations

import json
import shutil
import threading
import traceback
from collections import Counter, defaultdict
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse,
                               RedirectResponse, Response)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as BladHTTP

from . import (aktualizacja, db, generator, inspektoraty, miniatury, operaty, opisy, pdf,
               raport, statystyki, szablony, tekst, teryt, warianty, wyglad, zmiany)
from .config import DANE, WEB, WYNIKI


def _pierwsze_pobranie_teryt() -> None:
    """Przy pierwszym uruchomieniu dociąga listę gmin — w tle i po cichu.

    W osobnym wątku, bo start programu nie może czekać na GUS, a brak internetu
    (np. w terenie) nie może go zatrzymać. Gdy się nie uda, w Ustawieniach jest
    przycisk do pobrania ręcznie.
    """
    try:
        if teryt.pusto():
            teryt.aktualizuj_jednostki()
    except Exception:
        pass


def _porzadki() -> None:
    """Sprzątanie po sobie przy starcie: stare kopie zapasowe i osierocone podglądy.

    Wszystko tutaj jest samonaprawcze i nic nie blokuje startu — to porządki, a nie
    funkcja programu. Wisi na starcie, a nie na aktualizacji, bo działać ma także
    u kogoś, kto akurat niczego nie aktualizuje (patrz pułapka 7b).
    """
    try:
        aktualizacja.sprzataj_kopie()
        db.sprzataj_kopie_bazy()
        operaty.sprzataj_podglady()
    except Exception:
        pass


def _wyslij_statystyki() -> None:
    """Trzy liczby do arkusza autora — raz na uruchomienie, w tle i po cichu.

    W osobnym wątku z tego samego powodu co pobieranie TERYT-u: start programu nie
    ma prawa czekać na cudzy serwer. Wyjątek połykamy tutaj, a nie tylko w `raport`,
    żeby żaden ślad stosu nie wyszedł bratu do konsoli.
    """
    try:
        raport.wyslij(aktualizacja.wersja_lokalna()[0], statystyki.podsumowanie())
    except Exception:
        pass


@asynccontextmanager
async def cykl_zycia(_: FastAPI):
    db.init()
    # Liczniki startują od tego, co brat już zrobił — inaczej po aktualizacji
    # zobaczyłby „0 operatów”, mając ich pięćdziesiąt. Robi się to raz.
    statystyki.zasiej_z_historii()
    # Opisy dostarczone z programem — też raz na pozycję, żeby skasowana przez brata
    # nie wracała przy każdym uruchomieniu (patrz `app/opisy.py`).
    try:
        opisy.zasiej()
    except Exception:
        pass                    # wygoda, a nie funkcja — nie ma prawa zatrzymać startu
    # to samo dla wzorcowego rodzaju zamierzenia w oświadczeniu do PINB
    try:
        opisy.zasiej_zamierzenia()
    except Exception:
        pass
    # Lista inspektoratów nadzoru budowlanego jedzie z programem — do bazy trafia przy
    # starcie, a nie przy aktualizacji (pułapka 7b), i bez sieci, więc działa od razu.
    try:
        inspektoraty.zasiej_z_programu()
    except Exception:
        pass
    # Porządki w `dane/kopie/` przy każdym starcie, a nie tylko przy aktualizacji:
    # aktualizację wykonuje kod, który użytkownik już ma, więc sprzątanie wpięte
    # w nią zaczynałoby działać dopiero przy następnej (patrz pułapka 7b).
    _porzadki()
    threading.Thread(target=_pierwsze_pobranie_teryt, daemon=True).start()
    threading.Thread(target=_wyslij_statystyki, daemon=True).start()
    yield


app = FastAPI(title="Generator operatów", lifespan=cykl_zycia)
app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")
widoki = Jinja2Templates(directory=str(WEB / "templates"))
# Formularz sam oznacza pola z numerem działki — skrypt po stronie przeglądarki
# podpowiada przy nich, czy ULDK zna taką działkę.
widoki.env.globals["POLA_DZIALKI"] = szablony.POLA_DZIALKI
# Nowych funkcji globalnych tu nie dokładaj: aktualizacja podmienia szablony także pod
# działającym jeszcze programem, a stary proces ich nie zna — szablon, który je woła,
# wywraca mu każdą stronę. Pomocnicze rzeczy dla szablonów są makrami w szablonach
# (np. ikony w `_ikony.html`). Pilnuje tego test w `tests/test_wyglad.py`.

DZIENNIK_BLEDOW = DANE / "bledy.log"


def wersja_zasobow() -> str:
    """Znacznik do adresów `/static/...`, po którym przeglądarka pozna nowy arkusz.

    Sam numer wersji programu tu nie wystarcza. Przy zwykłej pracy `WERSJA` stoi
    w miejscu (podbija ją dopiero wydanie), więc adres `style.css?v=…` się nie zmienia
    i przeglądarka trzyma stary plik — poprawka wygląda wtedy na niedziałającą, choć
    serwer oddaje już nowy CSS. Kosztowało to jedną rundę poprawek: układ listy operatów
    wyglądał na niezmieniony, bo do przeglądarki nie dojechały nowe reguły.

    Dokładamy więc czas zmiany plików statycznych. Nie zastępujemy nim numeru wersji —
    numer zostaje, bo jest czytelny, gdy trzeba dopasować zgłoszenie brata do wydania.
    Odczyt jest tani (trzy pliki), ale u brata i tak trzymamy wynik: katalog jest tam
    niezmienny przez całe uruchomienie, a aktualizacja restartuje program.

    **W kopii roboczej gita liczymy go za każdym razem.** Przy pracy nad wyglądem plik
    zmienia się co chwilę, a serwer nie ma auto-reloadu — zapamiętany znacznik dawał
    stary adres, przeglądarka brała arkusz z cache i poprawka wyglądała na niedziałającą.
    Kosztowało to dwie rundy „przecież nie wygląda tak samo”, przy czym za pierwszym
    razem podejrzenie padło na CSS, a nie na cache.
    """
    global _ZNACZNIK_ZASOBOW
    if _ZNACZNIK_ZASOBOW is None or aktualizacja.kopia_robocza_gita():
        try:
            najnowszy = max(p.stat().st_mtime for p in (WEB / "static").iterdir()
                            if p.is_file())
            _ZNACZNIK_ZASOBOW = str(int(najnowszy))
        except (OSError, ValueError):      # brak katalogu — trudno, zostaje sam numer
            _ZNACZNIK_ZASOBOW = ""
    return _ZNACZNIK_ZASOBOW


_ZNACZNIK_ZASOBOW: str | None = None


def _co_nowego() -> dict[str, Any] | None:
    """Komunikat po aktualizacji: **wszystkie wydania od ostatniego „OK”**.

    Brat uruchamia program co kilka dni, a wydania idą częściej — potrafi więc
    przeskoczyć z wersji 105 na 110 za jednym startem. Pokazanie samego 110 gubiło
    wszystko, co doszło po drodze, więc okno bierze wpisy z `ZMIANY.md` **do** wersji
    potwierdzonej ostatnim „OK” (bez niej samej).

    Kolejność bierzemy z pliku, a nie z porównywania numerów: `ZMIANY.md` jest od
    najnowszego, a numery wersji porównujemy **wyłącznie na równość** (pułapka 7c —
    `2026.08.06-82` jest w porządku znakowym *mniejsze* niż `2026.08.06.3`).

    Gdy potwierdzonej wersji nie ma w historii (świeża instalacja, dziura w pliku),
    pokazujemy sam wpis wersji zainstalowanej — okno nie ma prawa wysypać na brata
    stu wydań naraz.

    Opis bierzemy **z ZMIANY.md, nie ze znacznika**: znacznik pisze aktualizator
    z wersji, którą użytkownik miał *przed* chwilą (pułapka 7b), a jego
    `_czytaj_wersje` skleja opis w jedną linijkę — okno pokazywało ścianę tekstu
    z myślnikami w środku, choć historia obok miała listy. ZMIANY.md przyjeżdża
    w tej samej paczce co nowy kod, więc wpis świeżo zainstalowanej wersji zawsze
    tam jest; treść ze znacznika zostaje jako zapas na dziurę w historii.
    """
    tresc = aktualizacja.co_nowego()
    if not tresc:
        return None
    wersja, _, opis = tresc.partition("\n")
    wersja = wersja.strip()
    wpisy = zmiany.wpisy()
    przeczytana = aktualizacja.wersja_przeczytana()

    nowe: list[dict[str, Any]] = []
    if przeczytana and any(w["wersja"] == przeczytana for w in wpisy):
        for wpis in wpisy:                       # plik jest od najnowszego
            if wpis["wersja"] == przeczytana:
                break
            nowe.append(wpis)
    else:
        nowe = [w for w in wpisy if w["wersja"] == wersja]

    wydania = [{"wersja": w["wersja"], "wstep": w["wstep"], "grupy": w["grupy"]}
               for w in nowe if w["grupy"] or w["wstep"]]
    if not wydania:                              # dziura w historii — zostaje znacznik
        wydania = [{"wersja": wersja, **zmiany.rozbierz_opis(opis)}]
    return {"wersja": wydania[0]["wersja"], "wydania": wydania}


def _widok(request: Request, nazwa: str, status: int = 200,
           **kontekst: Any) -> HTMLResponse:
    kontekst.setdefault("konwerter", pdf.dostepny_konwerter())
    kontekst.setdefault("wersja", aktualizacja.wersja_lokalna()[0])
    kontekst.setdefault("zasoby", f"{aktualizacja.wersja_lokalna()[0]}-{wersja_zasobow()}")
    kontekst.setdefault("statystyki", statystyki.podsumowanie())
    # kolor programu z Ustawień — `biezacy()` nie rzuca, więc nie zagrozi stronie błędu.
    # Szablony nie mogą na nim polegać: stary proces (patrz wyżej) go nie podaje.
    kontekst.setdefault("motyw", wyglad.biezacy())
    # rok w stopce — liczony przy renderze, nie wpisany: 1 stycznia sam się zmienia
    kontekst.setdefault("rok", date.today().year)
    return widoki.TemplateResponse(request, nazwa, kontekst, status_code=status)


# --- błędy: użytkownik nie jest programistą i nie może zobaczyć angielskiego 500 ----

def zapisz_blad(request: Request, wyjatek: BaseException) -> str:
    """Dopisuje ślad wyjątku do dane/bledy.log i zwraca go do pokazania na stronie.

    Bez tego jedynym śladem po awarii u brata jest okno konsoli, które zamyka razem
    z programem — a wtedy zostaje tylko „nie działa”.
    """
    slad = "".join(traceback.format_exception(wyjatek))
    try:
        with open(DZIENNIK_BLEDOW, "a", encoding="utf-8") as dziennik:
            dziennik.write(f"\n=== {datetime.now():%Y-%m-%d %H:%M:%S} "
                           f"{request.method} {request.url.path} ===\n{slad}")
    except OSError:
        pass                                   # brak miejsca na dysku nie może zjeść komunikatu
    return slad


def strona_bledu(request: Request, naglowek: str, wyjasnienie: str,
                 szczegoly: str = "", status: int = 500) -> HTMLResponse:
    try:
        # Ten sam kontekst co każda inna strona (`_widok`), a nie własny, okrojony:
        # brakowało w nim liczników ze stopki, a odczyt pola z nieistniejącej zmiennej
        # to w Jinja **wyjątek**, nie pustka. Strona błędu leciała więc do zapasowego
        # gołego HTML-a — po polsku, ale bez stylów, nagłówka i menu. Widać to było
        # tylko na prawdziwym błędzie, bo testy sprawdzały samą treść komunikatu.
        return _widok(request, "blad.html", status=status, naglowek=naglowek,
                      wyjasnienie=wyjasnienie, szczegoly=szczegoly)
    except Exception:
        # Sama strona błędu też potrafi paść (np. po nieudanej aktualizacji brakuje
        # pliku szablonu) — wtedy zostaje goły HTML, ale nadal po polsku.
        return HTMLResponse(f"<h1>{naglowek}</h1><p>{wyjasnienie}</p>", status_code=status)


@app.exception_handler(Exception)
def blad_nieprzewidziany(request: Request, wyjatek: Exception) -> HTMLResponse:
    return strona_bledu(
        request,
        "Coś poszło nie tak",
        "Program nie dokończył tej czynności. Twoje dokumenty, szablony i numeracja "
        "są nietknięte — nic nie zostało skasowane. Spróbuj jeszcze raz; jeśli błąd wraca, "
        "rozwiń szczegóły poniżej i pokaż je bratu.",
        zapisz_blad(request, wyjatek),
    )


@app.exception_handler(BladHTTP)
def blad_adresu(request: Request, wyjatek: BladHTTP) -> HTMLResponse:
    if wyjatek.status_code == 404:
        return strona_bledu(
            request, "Nie ma takiej strony",
            "Ten adres nie istnieje. Mógł się zmienić po aktualizacji programu — "
            "wróć na stronę główną i zacznij stamtąd.",
            status=404,
        )
    return strona_bledu(
        request, "Nie udało się otworzyć tej strony",
        f"Program odpowiedział kodem {wyjatek.status_code}. Wróć na stronę główną "
        "i spróbuj jeszcze raz.",
        status=wyjatek.status_code,
    )


@app.exception_handler(RequestValidationError)
def blad_adresu_z_danymi(request: Request, wyjatek: RequestValidationError) -> HTMLResponse:
    """Np. /dokument/abc zamiast /dokument/12 — inaczej poleciałby angielski JSON."""
    return strona_bledu(
        request, "Nie ma takiej strony",
        "Adres jest niepoprawny — wróć na stronę główną i wybierz dokument z listy.",
        status=404,
    )


# --- parsowanie formularza ---------------------------------------------------

def _przytnij_wielolinijkowe(tekst: str) -> str:
    """Jak `strip()`, ale **puste linijki na początku zostają**.

    W wykazach OFU/OZU/OZK stoją w dwóch kolumnach obok siebie i brat wyrównuje
    wartość pustymi enterami do właściwej linijki sąsiedniej kolumny — wpis w stanie
    nowym potrafi dotyczyć dopiero drugiego użytku. `strip()` zjadał te linijki
    po cichu. Koniec ucinamy jak dotąd (ogonowe entery tylko nadmuchują komórkę),
    a `\\r\\n` z przeglądarki sprowadzamy do `\\n` — na tym łamie docxtpl.
    """
    tekst = (tekst or "").replace("\r\n", "\n").replace("\r", "\n")
    return tekst.rstrip().lstrip(" \t")


def odczytaj_dane(formularz, szablon: szablony.Szablon) -> dict[str, Any]:
    """Zamienia płaski formularz HTML na słownik z listami dla tabel.

    pole__nr_roboty            -> {"nr_roboty": "..."}
    tab__wykaz__0__nr_punktu   -> {"wykaz": [{"nr_punktu": "..."}, ...]}
    """
    proste: dict[str, Any] = {}
    tabele: dict[str, dict[int, dict[str, str]]] = defaultdict(lambda: defaultdict(dict))
    # `sekcje` to powtarzany **komplet pól** (np. jeden wykaz zmian danych budynku),
    # a nie wiersz tabeli. Dane wychodzą w tym samym kształcie co z tabeli — lista
    # słowników — więc formatka obsługuje jedno i drugie tą samą pętlą `{%p for %}`.
    sekcje: dict[str, dict[int, dict[str, str]]] = defaultdict(lambda: defaultdict(dict))

    for klucz, wartosc in formularz.multi_items():
        if klucz.startswith("pole__"):
            proste[klucz[len("pole__"):]] = wartosc.strip() if isinstance(wartosc, str) else wartosc
        elif klucz.startswith("tab__") or klucz.startswith("sek__"):
            czesci = klucz.split("__")
            if len(czesci) == 4:
                przedrostek, nazwa, indeks, podklucz = czesci
                if indeks.isdigit():
                    gdzie = tabele if przedrostek == "tab" else sekcje
                    gdzie[nazwa][int(indeks)][podklucz] = _przytnij_wielolinijkowe(wartosc)

    for zbior in (tabele, sekcje):
        for nazwa, wiersze in zbior.items():
            uporzadkowane = [wiersze[i] for i in sorted(wiersze)]
            # całkiem puste pomijamy — dołożony i niewypełniony wykaz nie ma po co
            # jechać do dokumentu jako pusta strona
            proste[nazwa] = [w for w in uporzadkowane if any(v for v in w.values())]

    for pole in szablon.pola:
        if pole.typ == "checkbox":
            proste[pole.klucz] = pole.klucz in {k[len("pole__"):] for k in formularz
                                                if k.startswith("pole__")}
        elif pole.typ in ("tabela", "sekcje"):
            proste.setdefault(pole.klucz, [])
        elif pole.typ == "dokumenty":
            proste[pole.klucz] = formularz.getlist(f"pole__{pole.klucz}")
        elif pole.typ == "wybor_wielokrotny":
            # Kolejność bierzemy z listy opcji, nie z formularza, a pozycje „zawsze”
            # dokładamy niezależnie od tego, co przyszło — w formularzu są wyłączone,
            # więc przeglądarka i tak ich nie wysyła.
            zaznaczone = set(formularz.getlist(f"pole__{pole.klucz}"))
            proste[pole.klucz] = [o for o in pole.opcje
                                  if o in zaznaczone or o in pole.zawsze]
        elif pole.typ == "teryt":  # noqa: SIM114 (kolejność gałęzi jest tu czytelniejsza)
            # cztery listy rozwijane przychodzą jako pole__polozenie__gmina itd.;
            # scalamy je w jeden słownik identyfikatorów, żeby walidacja „wymagane”
            # i zapis do historii widziały to jako jedno pole
            czesci = {poziom: proste.pop(f"{pole.klucz}__{poziom}", "")
                      for poziom in ("wojewodztwo", "powiat", "gmina", "obreb")}
            proste[pole.klucz] = czesci if any(czesci.values()) else {}

    # Pola przyjmujące formatowanie przychodzą jako fragment HTML z edytora w przeglądarce.
    # Zdejmujemy z nich wszystko poza pogrubieniem, kursywą, podkreśleniem i złamaniem
    # wiersza: to jedyne, co umiemy wstawić do Worda, a reszta (kolory, czcionki ze
    # skopiowanego Worda, skrypty) rozjechałaby wygląd operatu albo samą stronę.
    for pole in szablon.pola:
        if pole.formatowanie and isinstance(proste.get(pole.klucz), str):
            proste[pole.klucz] = tekst.oczysc(proste[pole.klucz])
        elif pole.typ == "textarea" and isinstance(proste.get(pole.klucz), str):
            # Wielolinijkowe zwykłe pole (adresat pisma do PINB): przeglądarka łamie
            # linijki „\r\n”, a do dokumentu ma iść samo „\n” — na tym łamie docxtpl,
            # tak jak w wykazach (`_przytnij_wielolinijkowe`).
            proste[pole.klucz] = proste[pole.klucz].replace("\r\n", "\n").replace("\r", "\n")

    # Wybór formatek z tabelki na dole. Zapisujemy **wszystkie** pozycje, także te
    # ustawione z powrotem na standardową (pusta wartość): brak klucza znaczyłby
    # „weź domyślną z ustawień”, czyli świadomy powrót do standardu nie przeżyłby
    # poprawiania operatu.
    wybor = {klucz[len(warianty.KLUCZ):]: wartosc.strip()
             for klucz, wartosc in formularz.multi_items()
             if klucz.startswith(warianty.KLUCZ) and isinstance(wartosc, str)}
    if wybor:
        proste["warianty"] = wybor
    return proste


# Typy pól, które mogą włączać inne pola: skrypt formularza szuka przełącznika wśród list
# wyboru i pól wyboru `pole__<klucz>`. Listy „dokumenty” tu nie ma, choć też rysuje pola
# wyboru — to, które pozycje formularz pokazuje, zależy od szablonów, więc serwer nie
# zgaduje i takie pole uznaje za włączone (dane nie są wtedy zachowywane, jak dawniej).
PRZELACZNIKI = ("checkbox", "wybor_wielokrotny", "select")
# Pola, których formularz w ogóle nie wyszarza (nie dostają `data-aktywne-gdy`) —
# przeglądarka wysyła je zawsze.
NIEWYSZARZANE = ("tabela", "teryt")
# Pola, które przeglądarka wysyła zawsze, gdy stoją w formularzu i nie są wyłączone —
# także puste. Takie pole, którego nie przysłała, choć według serwera jest włączone,
# w formularzu w ogóle nie stało (`_nieobecne`). Listy wyboru tu nie ma: bez żadnej
# opcji nie wysyła niczego.
WYSYLANE_ZAWSZE = ("text", "textarea", "date", "number")


def _pole_aktywne(szablon: szablony.Szablon, pole: szablony.Pole, dane: dict[str, Any],
                  _odwiedzone: frozenset[str] = frozenset(), niepewne: bool = True) -> bool:
    """Czy pole jest w formularzu włączone — rozstrzygane dokładnie tak jak w skrypcie
    formularza (`odswiezZaleznosci` w `formularz.html`), bo tylko wtedy wiadomo, czego
    przeglądarka nie wysłała.

    Przełącznik musi być zaznaczony **i sam włączony** (łańcuch zależności), pozycja
    „zawsze” jest zaznaczona na stałe, ale wyłączona, więc skrypt liczy ją jak odznaczoną,
    a przełącznik, którego skrypt nie znajdzie, niczego nie wyłącza.

    `niepewne` — co oddać, gdy serwer nie wie, czy skrypt pole wyszarzył: przełącznikiem
    jest pozycja listy „dokumenty”, a czy ta pozycja stoi w formularzu, zależy od szablonów.
    Do zachowywania danych (`_dane_wylaczonych`) to „włączone”, czyli dane nie zostają,
    jak dawniej. Do szukania pól, których formularz nie miał (`_nieobecne`), „nie wiadomo”
    to nie „na pewno włączone” — pole odznaczonego dokumentu nie przychodzi, bo jest
    wyszarzone, a uchodziło za nieobecne i jego dawna treść zostawała w historii.
    """
    if not pole.aktywne_gdy or pole.typ in NIEWYSZARZANE or pole.klucz in _odwiedzone:
        return True
    # na **pierwszym** dwukropku — wartość listy wyboru może go sama zawierać
    klucz, _, wartosc = pole.aktywne_gdy.partition(":")
    przelacznik = next((p for p in szablon.pola if p.klucz == klucz), None)
    if przelacznik is not None and przelacznik.typ == "dokumenty":
        return niepewne
    if przelacznik is None or przelacznik.typ not in PRZELACZNIKI:
        return True
    if przelacznik.typ == "select":
        # Lista wyboru jest w formularzu zawsze, więc skrypt rozstrzyga zawsze — także
        # o wartości, której na liście nie ma (wtedy pole zostaje wyłączone).
        wybrana = dane.get(klucz)
        wybrana = wybrana if isinstance(wybrana, str) else ""
        zaznaczone = wybrana == wartosc if wartosc else bool(wybrana)
    elif przelacznik.typ == "checkbox":
        if wartosc:                 # pole wyboru bez `value` nie pasuje nawet do `[value="on"]`
            return True
        zaznaczone = bool(dane.get(klucz))
    else:
        if wartosc and wartosc not in przelacznik.opcje:
            return True
        # bez wartości skrypt bierze pierwsze pole wyboru z listy
        wartosc = wartosc or (przelacznik.opcje[0] if przelacznik.opcje else "")
        if not wartosc:
            return True
        if wartosc in przelacznik.zawsze:
            return False
        wybrane = dane.get(klucz)
        zaznaczone = isinstance(wybrane, list) and wartosc in wybrane
    return zaznaczone and _pole_aktywne(szablon, przelacznik, dane,
                                        _odwiedzone | {pole.klucz}, niepewne)


def _wyslane(formularz: Any, klucz: str) -> bool:
    """Czy przeglądarka przysłała cokolwiek z pola `klucz` (wyłączonych nie wysyła wcale)."""
    przedrostki = (f"pole__{klucz}__", f"sek__{klucz}__", f"tab__{klucz}__")
    return any(nazwa == f"pole__{klucz}" or nazwa.startswith(przedrostki)
               for nazwa in formularz.keys())


def _nieobecne(szablon: szablony.Szablon, dane: dict[str, Any],
               formularz: Any) -> tuple[set[str], set[str]]:
    """Pola i karty dokumentów, których formularz w ogóle nie miał.

    Tak wygląda zakładka otwarta jeszcze przed aktualizacją, która je przywiozła: brat
    zostawia formularz otwarty, program w tym czasie się aktualizuje, a „Zapisz” wysyła
    to, co ten stary formularz znał. Oświadczenie do PINB wychodziło wtedy bez adresata,
    daty i decyzji — gotowe do wysłania, bez słowa ostrzeżenia — a „Popraw” kasowało dane
    karty i nowe pola „Położenia”, bo nie przyszły.

    Pole jest nieobecne, gdy przeglądarka wysłałaby je na pewno (`WYSYLANE_ZAWSZE`,
    na pewno włączone — `niepewne=False`), a nie przyszło nic. Karta dokumentu (pola
    włączane pozycją, która ten dokument uruchamia, np. `rodzaj_pracy:…`) jest nieobecna,
    gdy nieobecne są wszystkie jej pola z `WYSYLANE_ZAWSZE` — wtedy cała, razem z polami
    wyboru, których brak sam niczego nie mówi. Zwraca (klucze nieobecnych pól,
    przełączniki nieobecnych kart).
    """
    pola = {pole.klucz for pole in szablon.pola
            if pole.typ in WYSYLANE_ZAWSZE and pole.zrodlo != "ustawienia"
            and _pole_aktywne(szablon, pole, dane, niepewne=False)
            and not _wyslane(formularz, pole.klucz)}
    karty: set[str] = set()
    for pole in szablon.pola:
        for opcja in pole.dokumenty:
            przelacznik = f"{pole.klucz}:{opcja}"
            karta = [p for p in szablon.pola if p.aktywne_gdy == przelacznik]
            zawsze = [p for p in karta if p.typ in WYSYLANE_ZAWSZE and p.zrodlo != "ustawienia"]
            if zawsze and all(p.klucz in pola for p in zawsze):
                karty.add(przelacznik)
    pola |= {p.klucz for p in szablon.pola
             if p.aktywne_gdy in karty and p.zrodlo != "ustawienia"}
    return pola, karty


def _dane_wylaczonych(szablon: szablony.Szablon, dane: dict[str, Any], formularz: Any,
                      poprzednie: Any, nieobecne: set[str] | None = None) -> dict[str, Any]:
    """Wcześniej wpisane dane pól, które są teraz wyłączone — do zachowania przy poprawce.

    Brat odznacza w spisie treści np. wykaz budynku, zapisuje, a przy następnym
    „Popraw” wszystkie jego wykazy były puste: wyłączonych pól przeglądarka nie wysyła,
    a zapis nadpisywał dane tym, co przyszło. Teraz zostają w historii i w `operat.json`,
    a gdy zaznaczy pozycję z powrotem, formularz ma je na miejscu. **Do dokumentu nie
    wchodzą** — tam dalej trafia tylko to, co przyszło z formularza. Tak samo pola,
    których formularz w ogóle nie miał (`nieobecne`, patrz `_nieobecne`).
    """
    if not isinstance(poprzednie, dict):         # pułapka 36
        return {}
    nieobecne = nieobecne or set()
    zachowane = {pole.klucz: poprzednie[pole.klucz] for pole in szablon.pola
                 if pole.klucz in poprzednie
                 and (pole.klucz in nieobecne or not _pole_aktywne(szablon, pole, dane))
                 and not _wyslane(formularz, pole.klucz)}
    # Wyjątek: adresat podpowiedziany przez program dla powiatu działki (oświadczenie do
    # PINB), gdy powiat się zmienił. Skrypt formularza podmienia podpowiedź przy zmianie
    # powiatu także w wyszarzonej karcie, ale tego pola przeglądarka już nie wysyła —
    # zachowana, uchodziłaby przy następnym „Popraw” za wybraną świadomie i pismo
    # poszłoby do urzędu dawnego powiatu. Co pole pokazuje, mówi ukryte `wstawione__…`
    # spoza karty: tekst, który skrypt sam wstawił i który nadal stoi w polu. Inny niż
    # zapisany — pole pokazuje już podpowiedź nowego powiatu, a zapisany adres znika
    # (puste pole formularz wypełni sam, właściwym). Puste pole skrypt zgłasza napisem
    # `[puste]`: różnym od każdego adresu, więc zapisany znika tą samą regułą — dotąd puste
    # pole wysyłało pusty napis i adresat zdjęty przy zapisie z błędem wracał przy
    # następnym „Zapisz”. Pusty albo brak ukrytego pola (stara zakładka, przeglądarka bez
    # skryptów, adres wpisany ręcznie) — nic nie wiadomo, zapisany zostaje.
    # Dotąd serwer zgadywał to z powiatu zapisanego przy operacie, a operat zapisany
    # bez powiatu nie miał z czego zgadywać.
    for pole in szablon.pola:
        if pole.klucz not in zachowane or not pole.biblioteka:
            continue
        wstawione = _bez_konca_linii(formularz.get(f"wstawione__{pole.klucz}"))
        if wstawione and wstawione != _bez_konca_linii(zachowane[pole.klucz]):
            del zachowane[pole.klucz]
    return zachowane


def _wstawione(szablon: szablony.Szablon, formularz: Any) -> dict[str, str]:
    """Ukryte pola skryptu adresata, które przyszły — wracają do formularza po błędzie
    (`data-znane`), żeby skrypt nie zgadywał drugi raz, co sam wstawił."""
    return {pole.klucz: _bez_konca_linii(formularz.get(f"wstawione__{pole.klucz}"))
            for pole in szablon.pola
            if pole.biblioteka and f"wstawione__{pole.klucz}" in formularz.keys()}


def _bez_konca_linii(tekst: Any) -> str:
    return str(tekst or "").replace("\r\n", "\n").strip()


# --- strony ------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
def strona_glowna(request: Request, blad: str | None = None, komunikat: str | None = None):
    # Kafelki tylko dla szablonów oznaczonych jako główne: reszta (sprawozdanie,
    # protokoły) sama bez operatu nie istnieje, dokłada się ją checkboxem w formularzu.
    # Gdy nikt nie jest oznaczony, pokazujemy wszystkie — inaczej po dodaniu pierwszego
    # szablonu bez „glowny” strona byłaby pusta i nie wiadomo dlaczego.
    wszystkie = szablony.lista_szablonow()
    glowne = [s for s in wszystkie if s.glowny] or wszystkie
    return _widok(request, "index.html",
                  szablony=glowne,
                  operaty=_lista_operatow(),
                  blad=blad, komunikat=komunikat,
                  co_nowego=_co_nowego(),   # wraca, dopóki brat nie kliknie „OK”
                  # gasi go aktualizator przy następnym starcie, nie pokazanie strony
                  wstrzymana=aktualizacja.aktualizacja_wstrzymana())


@app.post("/nowosci/przeczytane")
def nowosci_przeczytane():
    # „OK” pod oknem nowości. Dopiero kliknięcie gasi komunikat: kasowanie przy samym
    # odczycie zjadała kontrola startu (`uruchom.serwer_odpowiada` pobiera stronę
    # główną — pułapka 21), a zamknięcie przeglądarki bez „OK” ma zostawić okno
    # na następne wejście.
    # zapamiętujemy potwierdzoną wersję — po niej wiadomo, ile wydań pokazać następnym
    # razem, gdy brat przeskoczy kilka aktualizacji naraz
    aktualizacja.nowosci_przeczytane(aktualizacja.wersja_lokalna()[0])
    return RedirectResponse("/", status_code=303)


LIMIT_LISTY = 500          # zapas na lata pracy; przy 50 operatach rocznie to długo


def _lista_operatow() -> list[dict[str, Any]]:
    """Jedna lista operatów: historia z bazy **plus** katalogi znalezione w `wyniki/`.

    Sama historia nie wystarcza: operat przywrócony z archiwum na świeżej instalacji
    (albo po utracie `dane/`) leży na dysku, a wpisu w bazie nie ma — bez tego byłby
    poza zasięgiem, bo składanie idzie tylko z listy. Sam dysk też nie wystarcza:
    wpis w historii trzyma dane formularza potrzebne do „Powiel”.

    Wcześniej te dwa źródła miały osobne strony (`/` i `/scal`) i wyglądały jak ta sama
    lista pokazana dwa razy — a różniły się właśnie tym, czego nie było widać.
    """
    wiersze: list[dict[str, Any]] = []
    znane: set[str] = set()
    historia = db.dokumenty(limit=LIMIT_LISTY)
    # katalogi wskazywane przez kilka wpisów (ślad dawnego błędu numeracji) — „Usuń”
    # zdejmuje wtedy sam wpis, a pytanie o potwierdzenie ma to powiedzieć
    wspolne = {k for k, ile in Counter(w["katalog"] for w in historia if w["katalog"]).items()
               if ile > 1}

    for wpis in historia:
        katalog = wpis["katalog"] or ""
        if katalog:
            znane.add(katalog)
        wiersze.append({
            "id": wpis["id"],
            "nr_operatu": wpis["nr_operatu"] or katalog,
            "nr_roboty": wpis["tytul"],
            "katalog": katalog,
            "utworzono": wpis["utworzono"] or "",
            "szablon": wpis["szablon"],
            "notatka": wpis["notatka"] or "",
            "w_historii": True,
            # Operat przeniesiony do archiwum zostaje w historii, ale jego katalogu
            # już nie ma — nie ma więc czego składać. Lista musi to pokazać, zamiast
            # oferować przycisk, który po cichu odsyła z powrotem na listę.
            "na_dysku": bool(katalog) and (WYNIKI / katalog).is_dir(),
            "wspolny": katalog in wspolne,
        })

    for operat in operaty.lista():
        if operat["katalog"] in znane:
            continue
        wiersze.append({
            "id": None,
            "nr_operatu": operat["nr_operatu"],
            "nr_roboty": operat["nr_roboty"],
            "katalog": operat["katalog"],
            "utworzono": operat["utworzono"],
            "szablon": "",
            # operat spoza historii ma notatkę tylko w swoim `operat.json` — dlatego
            # zapisujemy ją w obu miejscach
            "notatka": operat["notatka"],
            "w_historii": False,
            "na_dysku": True,          # ta lista bierze się właśnie ze skanu `wyniki/`
        })

    return sorted(wiersze, key=lambda w: w["utworzono"], reverse=True)


def _szablon_albo_blad(request: Request, identyfikator: str):
    """Zwraca (szablon, None) albo (None, gotowa odpowiedź).

    Szablony edytuje sam użytkownik w Wordzie, więc uszkodzony albo źle otagowany
    plik jest normalną sytuacją — ma dać zrozumiały komunikat, a nie 500.
    """
    try:
        szablon = szablony.szablon_po_id(identyfikator)
    except Exception as blad:
        return None, strona_bledu(
            request, "Nie udało się otworzyć szablonu",
            f"Pliku „{identyfikator}.docx” z katalogu szablony nie da się przeczytać. "
            "Najczęściej znaczy to, że jest otwarty w Wordzie z niezapisanymi zmianami "
            "albo ma literówkę w znaczniku {{ }} lub {% ... %}. Zamknij go w Wordzie "
            "i odśwież tę stronę.",
            zapisz_blad(request, blad),
        )
    if szablon is None:
        return None, RedirectResponse("/", status_code=303)
    return szablon, None


def _przygotuj_podglady_po_cichu(katalog: Path) -> None:
    """Konwersja z wyprzedzeniem — awaria tutaj nie może niczego popsuć.

    Gdy się nie uda, miniatury zrobią się później, na żądanie, tak jak wcześniej.
    """
    try:
        operaty.przygotuj_podglady(katalog)
    except Exception:
        pass


def _listy_dokumentow(szablon: szablony.Szablon) -> dict[str, list[dict[str, str]]]:
    """Dla każdego pola typu `dokumenty` — które szablony ma pokazać.

    Pole z `tylko` bierze wymienione pozycje, więc każdy dokument może mieć własną
    kartę i swoje opcje pod spodem. Pole bez `tylko` zbiera całą resztę — dzięki temu
    nowy szablon wrzucony do `szablony/` nadal pokazuje się sam, choćby w karcie
    „Inne dokumenty”, zamiast zniknąć bez śladu.

    **Uwaga: ta funkcja zmienia przekazany szablon.** Pola, dla których nie zostało nic
    do pokazania, wyrzuca z `szablon.pola` — inaczej w formularzu zostałaby pusta karta
    z samym nagłówkiem. Kto potrzebuje kompletu pól (np. strona operatu, żeby wiedzieć,
    czego *nie* było w formularzu), musi zrobić kopię **przed** tym wywołaniem.
    """
    wszystkie = [s for s in szablony.lista_skrocona() if s["id"] != szablon.id]
    # „Zajęty” to szablon, który ma już swój włącznik gdzie indziej: albo własną kartę
    # (`tylko`), albo pozycję w spisie treści. Bez tego drugiego sprawozdanie i wykazy
    # wróciłyby do karty „Inne dokumenty” i dało się je włączyć w dwóch miejscach naraz.
    zajete = {i for p in szablon.pola if p.typ == "dokumenty" for i in p.tylko}
    zajete |= {i for p in szablon.pola for i in p.dokumenty.values()}

    listy: dict[str, list[dict[str, str]]] = {}
    for pole in szablon.pola:
        if pole.typ != "dokumenty":
            continue
        listy[pole.klucz] = ([s for s in wszystkie if s["id"] in pole.tylko] if pole.tylko
                             else [s for s in wszystkie if s["id"] not in zajete])

    szablon.pola = [p for p in szablon.pola
                    if p.typ != "dokumenty" or listy.get(p.klucz)]
    return listy


def _biblioteki() -> dict[str, list[dict[str, str]]]:
    """Gotowe teksty dla pól z `"biblioteka"` w `.json`, po nazwie biblioteki.

    Każda pozycja: `nazwa` (na liście), `tekst` (co wchodzi do pola), opcjonalnie `grupa`
    (nagłówek na liście — województwo przy inspektoratach) i `powiaty` (kody TERYT, po
    których formularz sam wybiera inspektorat dla powiatu działki).
    """
    biblioteki = {
        "sprawozdanie": [{"nazwa": w["nazwa"], "tekst": w["opis"]}
                         for w in db.opisy_sprawozdania()],
        "zamierzenia": [{"nazwa": w["tekst"], "tekst": w["tekst"]} for w in db.zamierzenia()],
    }
    # Lista inspektoratów to wygoda — jej kłopot (np. uszkodzony wpis) nie może zabrać
    # bratu formularza operatu. Wtedy pole adresata jest po prostu do wpisania ręcznie.
    try:
        biblioteki["pinb"] = inspektoraty.pozycje()
    except Exception:
        biblioteki["pinb"] = []
    return biblioteki


def _warianty_pozycji(szablon: szablony.Szablon) -> list[dict[str, Any]]:
    """Pozycje do tabelki „Formatki” na dole formularza — tylko te z wyborem.

    Kategoria bez ani jednej własnej formatki nie ma czego wybierać, więc się nie
    pokazuje; gdy nie ma ich nigdzie, tabelka znika w całości. Formularz ma być
    do wypełniania, a nie do oglądania list z jedną pozycją.
    """
    kolejnosc = [{"id": szablon.id, "nazwa_dokumentu": szablon.nazwa_dokumentu}]
    kolejnosc += [dokument for lista in _listy_dokumentow(szablon).values()
                  for dokument in lista]

    pozycje, widziane = [], set()
    for pozycja in kolejnosc:
        if pozycja["id"] in widziane:
            continue
        widziane.add(pozycja["id"])
        wlasne = warianty.lista(pozycja["id"])
        if wlasne:
            pozycje.append({**pozycja, "warianty": wlasne})
    return pozycje


def _szczyt_formularza(szablon: szablony.Szablon, poprawiany: Any) -> dict[str, Any]:
    """Numer i data do szczytu formularza — jedno miejsce dla obu wyświetleń.

    Przy poprawianiu numer się nie zmienia i pochodzi z historii (dla szablonu bez
    licznika numerem jest nazwa katalogu — to samo, co pokazuje lista i strona operatu);
    data utworzenia stoi pod nim, żeby szczyt wyglądał jak ten, z którego się przyszło.
    Przy nowym operacie podglądamy numer, który zostanie nadany — to podpowiedź w polu
    „Nr operatu”.

    Liczone osobno od reszty kontekstu, bo powrót na formularz po błędzie („Uzupełnij
    wymagane pola”, literówka w formatce) budował go własnym słownikiem i gubił numer:
    nagłówek przeskakiwał wtedy z „Operat: 001/2026” na „Nowy operat”, a brat miał
    prawo sądzić, że poprawka przepadła i zakłada nowy operat.
    """
    # `kolejny_numer` — numer, który dostałby nowy operat. Przy poprawianiu też:
    # formularz pyta po nim, czy numer wpisany z ręki nie jest literówką (dużo wyższy
    # przesunąłby numerację na resztę roku).
    kolejny = _kolejny_numer(szablon)
    if poprawiany:
        return {"podglad_numeru": (poprawiany["nr_operatu"] or poprawiany["katalog"]
                                   or poprawiany["tytul"]),
                "utworzono": poprawiany["utworzono"] or "", "kolejny_numer": kolejny}
    return {"podglad_numeru": kolejny, "utworzono": "", "kolejny_numer": kolejny}


def _kolejny_numer(szablon: szablony.Szablon,
                   bez_istniejacego_katalogu: bool = False) -> str | None:
    """Numer, który dostanie następny nowy operat — liczony tak samo jak przy nadawaniu,
    żeby szary numer w polu mówił prawdę także wtedy, gdy licznik przeskakuje numery
    wpisane z ręki.

    `bez_istniejacego_katalogu` — do podpowiedzi w odmowie: licznik nie liczy folderów
    bez `operat.json` (brat zakłada je z góry na następną robotę), a podpowiedź ma
    wskazać numer, pod którym nowy katalog naprawdę powstanie, a nie jego folder."""
    for pole in szablon.pola:
        if pole.typ == "auto_numer":
            wzor = pole.domyslnie or "{numer}/{rok}"
            rok = date.today().year
            numer = db.podglad_numeru(szablon.licznik or szablon.id, rok,
                                      co_najmniej=generator.najwyzszy_znany_numer(wzor, rok))
            for kolejny in range(numer, numer + 1000):
                propozycja = wzor.format(numer=kolejny, numer3=f"{kolejny:03d}", rok=rok)
                if not (bez_istniejacego_katalogu
                        and operaty.katalog_operatu(propozycja).exists()):
                    return propozycja
            return None
    return None


def _wlasciciel_katalogu(katalog: Path, wpisy: list[Any]) -> int | None:
    """Który z wpisów wskazujących ten sam katalog jest jego właścicielem.

    Dwa wpisy z jednym katalogiem to ślad dawnego błędu numeracji: licznik wchodził do
    cudzego katalogu, a numer wpisany z ręki mógł trafić w numer operatu z archiwum.
    Katalog należy do tego, czyj numer roboty stoi w jego `operat.json`; przy remisie
    do najnowszego wpisu, bo to on zapisywał go ostatni.
    """
    opis = operaty.opis(katalog)
    # najpierw znacznik zapisany przy udanym zapisie (`operaty.oznacz_wpis`) — numer
    # roboty zmienia się przy poprawianiu i sam nie jest pewnym śladem
    if isinstance(opis.get("wpis"), int) and opis["wpis"] in {w["id"] for w in wpisy}:
        return opis["wpis"]
    nr_roboty = str(opis.get("nr_roboty") or "")
    pasujace = [w["id"] for w in wpisy if (w["tytul"] or "") == nr_roboty]
    return max(pasujace or [w["id"] for w in wpisy], default=None)


def _konflikt_numeru(pole: Any, wpisany: str, poprawiany: Any,
                     wlasny_katalog: str) -> str | None:
    """Opis innego operatu, który ma już numer wpisany z ręki — albo None.

    Zajęty jest numer z katalogiem w `wyniki/` albo z wpisem w historii (także operatu
    przeniesionego do archiwum, którego katalogu tu już nie ma), porównany dosłownie
    i po wartości — „1/2026” to ten sam numer co „001/2026”. Katalog bez `operat.json`
    (założony ręcznie z plikami na nową robotę) nie jest cudzy. `wlasny_katalog` —
    katalog, który naprawdę należy do poprawianego operatu (pusty dla nowego operatu
    i dla wpisu, którego katalog należy do innego — patrz `_wlasciciel_katalogu`).
    """
    zajety = operaty.katalog_po_nazwie(operaty.nazwa_katalogu(wpisany))
    if zajety is not None and zajety.name != wlasny_katalog:
        return f"katalog wyniki\\{zajety.name}"
    inny = db.dokument_z_numerem(wpisany, poza=poprawiany["id"] if poprawiany else None)
    if inny is not None:
        gdzie = ("" if operaty.katalog_po_nazwie(inny["katalog"] or "") else
                 "; jego katalogu nie ma w wyniki — pewnie jest w archiwum")
        return f"nr roboty {inny['tytul'] or '—'}{gdzie}"
    return generator.zajety_numer(pole.domyslnie or "{numer}/{rok}", wpisany,
                                  poza_id=poprawiany["id"] if poprawiany else None,
                                  poza_katalogiem=wlasny_katalog)


def _wartosci_startowe(szablon: szablony.Szablon) -> dict[str, Any]:
    """Wartości, z którymi pola stają w świeżym formularzu.

    Przy typie auto_numer "domyslnie" to wzorzec numeru, a nie wartość (pułapka 5).
    """
    wartosci: dict[str, Any] = {}
    for pole in szablon.pola:
        if pole.domyslne:                    # lista wielokrotnego wyboru z zaznaczeniami na start
            wartosci[pole.klucz] = list(pole.domyslne)
        if not pole.domyslnie or pole.typ == "auto_numer":
            continue
        wartosci[pole.klucz] = (date.today().isoformat()
                                if pole.typ == "date" and pole.domyslnie == "dzisiaj"
                                else pole.domyslnie)
    return wartosci


@app.get("/nowy/{identyfikator}", response_class=HTMLResponse)
def formularz(request: Request, identyfikator: str, kopiuj: int | None = None,
              edytuj: int | None = None):
    szablon, odpowiedz = _szablon_albo_blad(request, identyfikator)
    if odpowiedz is not None:
        return odpowiedz

    wartosci = _wartosci_startowe(szablon)
    # „Powiel” robi nowy operat z tymi samymi danymi, „Popraw” wraca do tego samego
    zrodlo = db.dokument(edytuj or kopiuj) if (edytuj or kopiuj) else None
    if (edytuj or kopiuj) and zrodlo is None:
        # Stara zakładka z „Popraw” albo „Powiel” po skasowaniu operatu. Formularz brał
        # wtedy kolejny numer z licznika i ogłaszał „Operat: 003/2026”, jakby poprawiał
        # istniejący — a zapis zakładał nowy; „Powiel” otwierał po cichu pusty formularz,
        # jakby nie miał czego skopiować. Nie ma czego, więc wracamy na listę i mówimy to.
        czynnosc = "poprawić" if edytuj else "powielić"
        return RedirectResponse("/?blad=" + quote(
            f"Operatu, który chcesz {czynnosc}, nie ma już w historii — pewnie został "
            "usunięty. Jeśli to nowa robota, zacznij od „Nowy operat”."), status_code=303)
    if zrodlo:
        wartosci.update(json.loads(zrodlo["dane_json"]))
    if kopiuj and zrodlo:
        # „Powiel” to **nowy** operat, więc numeru operatu nie przenosimy nigdy. Numer
        # nadany z licznika w danych i tak nie siedzi, ale wpisany kiedyś ręcznie —
        # siedzi, przychodził tu razem z resztą i szedł drugi raz: nowy operat wchodził
        # wtedy do katalogu starego i nadpisywał mu dokumenty.
        for pole in szablon.pola:
            if pole.typ == "auto_numer":
                wartosci.pop(pole.klucz, None)

    # Wybór formatek: przy poprawianiu i powielaniu bierzemy ten zapisany przy operacie
    # (siedzi w `dane_json`), a przy nowym — ostatnio używany z ustawień.
    wybor_wariantow = dict(warianty.domyslne(db.wczytaj_ustawienia()))
    wybor_wariantow.update(wartosci.get("warianty") or {})

    # Notatka („Opis”) idzie osobno od `wartosci`, bo nie jest daną dokumentu — nie ma
    # jej w szablonie i nigdy nie trafia do treści. Przy „Powiel” bierzemy ją razem
    # z resztą: nowa robota zwykle zaczyna się od tych samych uwag, a skasować łatwiej
    # niż przepisać.
    return _widok(request, "formularz.html", szablon=szablon, wartosci=wartosci,
                  **_szczyt_formularza(szablon, zrodlo if edytuj else None),
                  dzisiaj=date.today().isoformat(),
                  edytuj=edytuj, listy_dokumentow=_listy_dokumentow(szablon),
                  warianty_pozycji=_warianty_pozycji(szablon),
                  wybor_wariantow=wybor_wariantow,
                  opisy_biblioteki=db.opisy_sprawozdania(), biblioteki=_biblioteki(),
                  notatka=(zrodlo["notatka"] or "") if zrodlo else "")


# Zapisy operatów idą po kolei — tak jak wtedy, gdy trasa chodziła w pętli zdarzeń
# i dwa zapisy z natury nie mogły się przepleść. Numeracja, zakładanie i przenoszenie
# katalogów zakładają, że nikt nie pisze obok.
_BLOKADA_ZAPISU = threading.Lock()


@app.post("/generuj/{identyfikator}")
async def generuj(request: Request, identyfikator: str, edytuj: int | None = None):
    formularz_danych = await request.form()
    # Zapis w puli wątków: wołany wprost w trasie `async` czekał w pętli zdarzeń na
    # blokadę podglądów, a gdy podgląd w tle stał na zawieszonym Wordzie, cały program
    # przestawał odpowiadać aż do limitu czasu (tak samo składanie PDF-a, patrz `_scal`).
    return await run_in_threadpool(_generuj_po_kolei, request, identyfikator, edytuj,
                                   formularz_danych)


def _generuj_po_kolei(request: Request, identyfikator: str, edytuj: int | None,
                      formularz_danych: Any):
    with _BLOKADA_ZAPISU:
        return _generuj(request, identyfikator, edytuj, formularz_danych)


def _generuj(request: Request, identyfikator: str, edytuj: int | None, formularz_danych: Any):
    szablon, odpowiedz = _szablon_albo_blad(request, identyfikator)
    if odpowiedz is not None:
        return odpowiedz

    dane = odczytaj_dane(formularz_danych, szablon)
    wybor_wariantow = dane.get("warianty") or {}
    # Notatka stoi poza `pole__`, więc nie miesza się z danymi szablonu i nie może
    # przypadkiem zderzyć się ze znacznikiem o tej samej nazwie w formatce Worda.
    notatka = str(formularz_danych.get("notatka") or "").strip()

    poprawiany = db.dokument(edytuj) if edytuj else None
    nieobecne, nieobecne_karty = _nieobecne(szablon, dane, formularz_danych)
    zachowane = (_dane_wylaczonych(szablon, dane, formularz_danych,
                                   json.loads(poprawiany["dane_json"] or "{}"), nieobecne)
                 if poprawiany else {})
    komunikat = None
    if edytuj and poprawiany is None:
        # „Zapisz” w starej zakładce, gdy operat już skasowano. Dotąd szło to dalej jako
        # nowy operat — pod pozorem poprawki, z kolejnym numerem z licznika. Danych
        # nie wyrzucamy (brat właśnie je wpisał), ale formularz wraca już jako nowy
        # i mówi dlaczego; dopiero następne „Zapisz” założy operat.
        edytuj = None
        komunikat = ("Operatu, który poprawiałeś, nie ma już w historii — pewnie został "
                     "usunięty. Wpisane dane zostały tutaj; „Zapisz” założy go teraz "
                     "jako nowy operat, z kolejnym numerem.")

    # Pola wyłączone, których przeglądarka nie przysłała, wracają do formularza po błędzie
    # z wartością startową — jak w świeżym formularzu. Bez tego brat włączał sekcję
    # (np. przełączał rodzaj pracy na inwentaryzację) i dostawał pustą datę zgłoszenia
    # i pusty rodzaj zamierzenia. Wartość z poprzedniego wpisu (`zachowane`) wygrywa,
    # a do zapisu i do dokumentu wartości startowe nie idą. To samo dla pól, których
    # formularz nie miał wcale (zakładka sprzed aktualizacji) — wracają już w karcie.
    pola = {pole.klucz: pole for pole in szablon.pola}
    startowe = {klucz: wartosc for klucz, wartosc in _wartosci_startowe(szablon).items()
                if (klucz in nieobecne or not _pole_aktywne(szablon, pola[klucz], dane))
                and not _wyslane(formularz_danych, klucz)}

    # wspólne dla obu powrotów na formularz — po błędzie ma wrócić komplet, razem
    # z numerem operatu, wybranymi formatkami i notatką, żeby nic nie trzeba było
    # ustawiać drugi raz ani zgadywać, czy to nadal ta sama robota
    powrot = dict(szablon=szablon, wartosci={**dane, **startowe, **zachowane}, edytuj=edytuj,
                  **_szczyt_formularza(szablon, poprawiany),
                  dzisiaj=date.today().isoformat(),
                  listy_dokumentow=_listy_dokumentow(szablon),
                  warianty_pozycji=_warianty_pozycji(szablon),
                  wybor_wariantow=wybor_wariantow, notatka=notatka,
                  opisy_biblioteki=db.opisy_sprawozdania(), biblioteki=_biblioteki(),
                  wstawione=_wstawione(szablon, formularz_danych))
    if komunikat:
        return _widok(request, "formularz.html", **powrot, blad=komunikat)

    # `auto_numer` pomijamy: pole zostaje puste celowo, bo numer nadaje program przy
    # generowaniu. Oznaczenie go jako wymaganego ma sens tylko po to, żeby w formularzu
    # stała gwiazdka — inaczej każda próba kończyłaby się „uzupełnij wymagane pola”.
    brakujace = [p.etykieta for p in szablon.pola
                 if p.wymagane and p.zrodlo != "ustawienia" and p.typ != "auto_numer"
                 and not dane.get(p.klucz)]
    if brakujace:
        return _widok(request, "formularz.html", **powrot,
                      blad="Uzupełnij wymagane pola: " + ", ".join(brakujace))

    # --- numer operatu i katalog poprawianego operatu -------------------------------
    pole_numeru = next((p for p in szablon.pola if p.typ == "auto_numer"), None)
    nowy_numer = str(dane.get(pole_numeru.klucz) or "").strip() if pole_numeru else ""
    stary_katalog = (operaty.katalog_po_nazwie(poprawiany["katalog"] or "")
                     if poprawiany else None)

    # Dane po dawnych błędach numeracji: ten sam katalog wskazuje w historii kilka wpisów,
    # a należy do jednego (`_wlasciciel_katalogu`). Poprawka „nie swojego” wpisu kasowała
    # tamtemu złożony PDF i nadpisywała opis, a z nowym numerem przenosiła jego katalog
    # pod swój numer. Nie-właściciel dostaje teraz własny katalog pod nowym numerem —
    # i tylko pod takim, którego katalogu jeszcze nie ma: literówka „001/2026.” to po
    # zamianie na nazwę ten sam wspólny katalog, a folder założony przez brata z góry
    # to mapy innej roboty.
    #
    # To samo, gdy znacznik właściciela w `operat.json` wskazuje **inny, istniejący** wpis:
    # tak wygląda katalog skopiowany z innego komputera na miejsce operatu, który tu
    # poszedł do archiwum — w historii jest jeden wpis, więc bez tego nikt by własności
    # nie sprawdził, a „Popraw” nadpisałby opis i dokument tamtego operatu. Znacznik
    # usuniętego wpisu nie wskazuje niczego i się nie liczy.
    wspolni: list[Any] = []             # inne wpisy wskazujące ten sam katalog
    cudzy_katalog = None
    if stary_katalog is not None:
        wpisy = db.wpisy_z_katalogiem(poprawiany["katalog"])
        wspolni = [w for w in wpisy if w["id"] != poprawiany["id"]]
        znacznik = operaty.opis(stary_katalog).get("wpis")
        obcy_znacznik = (isinstance(znacznik, int) and znacznik != poprawiany["id"]
                         and db.dokument(znacznik) is not None)
        if ((wspolni and _wlasciciel_katalogu(stary_katalog, wpisy) != poprawiany["id"])
                or (not wspolni and obcy_znacznik)):
            cudzy_katalog, stary_katalog = stary_katalog, None
            # numer roboty z samego katalogu — przy katalogu z innego komputera znacznik
            # wskazuje tu zupełnie inny operat niż ten, który w katalogu naprawdę leży
            nr_roboty_katalogu = str(operaty.opis(cudzy_katalog).get("nr_roboty") or "—")
            istniejacy = (operaty.katalog_operatu(nowy_numer)
                          if nowy_numer and operaty.katalog_operatu(nowy_numer).exists() else None)
            if not nowy_numer or nowy_numer == (poprawiany["nr_operatu"] or "") or istniejacy:
                propozycja = _kolejny_numer(szablon, bez_istniejacego_katalogu=True)
                return _widok(request, "formularz.html", **powrot, blad=(
                    f"Katalog wyniki\\{cudzy_katalog.name} należy do innego operatu z tym "
                    f"samym numerem (nr roboty {nr_roboty_katalogu}) — to ślad dawnego błędu "
                    "numeracji albo katalog skopiowany z innego komputera. "
                    + (f"Katalog wyniki\\{istniejacy.name} też już istnieje. "
                       if istniejacy is not None and istniejacy.name != cudzy_katalog.name else "")
                    + "Wpisz temu operatowi nowy numer, którego katalogu jeszcze nie ma"
                    + (f" (np. {propozycja})" if propozycja else "")
                    + " — dostanie własny katalog, a tamten zostanie nietknięty. Jeśli ten numer "
                    "należy się właśnie temu operatowi, popraw tamten operat i nadaj nowy "
                    "numer jemu. Nic nie zostało zmienione; wpisane dane zostały tutaj."))
    wlasny_katalog = stary_katalog.name if stary_katalog is not None else ""

    # Numer operatu wpisany ręcznie, który ma już **inny** operat: nowy wszedłby do jego
    # katalogu, przepisał mu `operat.json` i dokumenty, a jego mapy i skany wziął za
    # swoje (a „Usuń” jednego kasowało potem katalog obu). Numer z licznika jest zawsze
    # świeży (`generator.najwyzszy_znany_numer`), więc pilnujemy tylko wpisanego.
    # Zajęty jest numer z katalogiem w `wyniki/` **albo z wpisem w historii** — operat
    # przeniesiony do archiwum nie ma już katalogu, ale numer nadal jest jego — porównany
    # dosłownie i po wartości. Własny numer i własny katalog poprawianego operatu
    # to nie zderzenie; wpis bez własnego katalogu (wyżej) żadnego katalogu nie ma.
    for pole in szablon.pola:
        wpisany = str(dane.get(pole.klucz) or "").strip() if pole.typ == "auto_numer" else ""
        if not wpisany or (poprawiany and cudzy_katalog is None
                           and wpisany == (poprawiany["nr_operatu"] or "")):
            continue
        konflikt = _konflikt_numeru(pole, wpisany, poprawiany, wlasny_katalog)
        if konflikt:
            return _widok(request, "formularz.html", **powrot, blad=(
                f"Numer {wpisany} ma już inny operat ({konflikt}). "
                f"Zostaw pole „{pole.etykieta}” puste — program nada kolejny wolny numer "
                "— albo wpisz inny. Jeśli chcesz poprawić tamten operat, kliknij przy nim "
                "„Popraw” na liście. Wpisane dane zostały tutaj."))

    # Zmiana numeru przy poprawianiu. Katalog nazywa się numerem, więc przenosimy go
    # w całości pod nowy — z mapami i skanami brata, ułożeniem kafelków, opisem
    # i podglądami. Dotąd poprawka zakładała katalog obok: dokumenty szły do nowego,
    # mapy zostawały w starym, a historia mówiła stary numer i wskazywała nowy katalog.
    # Przenosimy **przed** wypełnianiem dokumentów: plik otwarty w Wordzie blokuje
    # zmianę nazwy, a wtedy lepiej nie ruszyć niczego, niż zostawić operat w pół drogi.
    przeniesiono = False
    if (nowy_numer and stary_katalog is not None
            and operaty.nazwa_katalogu(nowy_numer) != stary_katalog.name):
        nowa_nazwa = operaty.nazwa_katalogu(nowy_numer)
        try:
            przeniesiony = operaty.przenies(stary_katalog, nowa_nazwa)
        except FileExistsError:
            # Taki katalog bez `operat.json` to zwykle folder brata z mapami na inną
            # robotę — rada „usuń go” byłaby tu groźna.
            return _widok(request, "formularz.html", **powrot, blad=(
                f"Nie mogę zmienić numeru na {nowy_numer}: katalog wyniki\\{nowa_nazwa} już "
                "istnieje — pewnie założyłeś go wcześniej na inną robotę. Wpisz inny numer "
                "albo przenieś pliki z tamtego katalogu ręcznie. Nic nie zostało zmienione; "
                "wpisane dane zostały tutaj."))
        except OSError as blad:
            zapisz_blad(request, blad)
            return _widok(request, "formularz.html", **powrot, blad=(
                f"Nie mogę zmienić numeru operatu: któryś plik z katalogu "
                f"wyniki\\{stary_katalog.name} jest otwarty w innym programie (np. w Wordzie "
                "albo w czytniku PDF) albo sam katalog jest otwarty. Zamknij go i kliknij "
                "„Zapisz” jeszcze raz. Nic nie zostało zmienione; wpisane dane zostały tutaj."))
        # Numer idzie za katalogiem od razu — do `operat.json`, historii i danych
        # formularza. Gdyby wypełnianie niżej padło, następne zwykłe „Popraw” wzięłoby
        # stary numer z `operat.json` (albo z pola) i rozbiło operat na dwa katalogi.
        # Z tego samego powodu formularz po błędzie ma już pokazywać nowy numer.
        try:
            operaty.ustaw_numer(przeniesiony, nowy_numer, pole_numeru.klucz)
        except OSError as blad:
            zapisz_blad(request, blad)
        db.przenies_operat(poprawiany["id"], nowy_numer, przeniesiony.name, pole_numeru.klucz)
        poprawiany = db.dokument(poprawiany["id"])
        powrot.update(_szczyt_formularza(szablon, poprawiany))
        przeniesiono = True

    # Katalog poprawianego operatu leży w archiwum: przenosić nie było czego, a dokumenty
    # z nowym numerem trafią do nowego katalogu — mapy zostają w archiwum pod starym
    # numerem, którego historia już nie zna (ostrzeżenie niżej, po udanym zapisie).
    katalog_w_archiwum = (poprawiany["katalog"] or ""
                          if poprawiany and stary_katalog is None and cudzy_katalog is None
                          else "")

    poprzedni_opis = None
    if poprawiany:
        katalog_poprzedni = (None if cudzy_katalog is not None
                             else operaty.katalog_po_nazwie(poprawiany["katalog"] or ""))
        poprzedni_opis = operaty.opis(katalog_poprzedni) if katalog_poprzedni else None
        if not (poprzedni_opis or {}).get("nr_operatu"):
            # Operat przeniesiony do archiwum: `operat.json` pojechał razem z folderem,
            # ale numer i tak znamy — siedzi w historii. Bez tego poprawka brała kolejny
            # numer z licznika i zakładała nowy katalog obok: „poprawiam 055, a robi się
            # 060”. Zjadała przy tym numer, którego już nikt nie odzyska.
            poprzedni_opis = {"nr_operatu": poprawiany["nr_operatu"] or "",
                              "nr_roboty": poprawiany["tytul"] or ""}
        # Nazwa katalogu z historii — dla szablonów bez licznika to jedyny ślad, po którym
        # poprawka trafi tam, gdzie leżą poprzednie dokumenty (`operat.json` jej nie ma).
        # `wpis` — katalog zapamięta, do którego wpisu należy (`operaty.oznacz_wpis`)
        poprzedni_opis = {**poprzedni_opis, "wpis": poprawiany["id"],
                          "katalog": ("" if cudzy_katalog is not None
                                      else poprawiany["katalog"] or "")}

    try:
        plik, kontekst, ostrzezenia = generator.generuj(
            warianty.z_wariantem(szablon, wybor_wariantow.get(szablon.id, "")),
            dane, db.wczytaj_ustawienia(), poprzedni_opis, zachowane=zachowane)
    except operaty.KatalogZajety as blad:
        # Ostatnia zapora (`operaty.zaloz`): nic nie zostało nadpisane, a numer z licznika
        # wrócił do puli. Wyjściem jest numer wpisany z ręki — ten sprawdza strażnik wyżej.
        etykieta = next((p.etykieta for p in szablon.pola if p.typ == "auto_numer"),
                        "Nr operatu")
        return _widok(request, "formularz.html", **powrot, blad=(
            f"Katalog wyniki\\{blad.katalog.name} należy już do innego operatu — nic nie "
            f"zostało nadpisane. Wpisz w polu „{etykieta}” inny, wolny numer i kliknij "
            "„Zapisz” jeszcze raz. Wpisane dane zostały tutaj."))
    except operaty.PlikWPodgladzie as blad:
        # Podgląd robiony w tle nie skończył się w `CZEKAJ_NA_PODGLAD` — Word pewnie
        # stanął (`operaty.zapisz_dokument`). Samo „zamknij Worda” byłoby zwykle nieprawdą,
        # ale plik mógł też mieć otwarty brat, a tego po odmowie nie odróżnimy — stąd oba.
        zapisz_blad(request, blad)
        return _widok(request, "formularz.html", **powrot, blad=(
            f"Nie udało się zapisać dokumentu „{Path(blad.filename or '').name or 'operatu'}” "
            "— program robi jeszcze podglądy stron, a Microsoft Word nie odpowiada. Jeśli masz "
            "ten dokument otwarty w Wordzie, zamknij go; potem kliknij „Zapisz” jeszcze raz "
            "za kilka minut. Wpisane dane zostały tutaj."))
    except PermissionError as blad:
        # Dokument otwarty w Wordzie (np. po „Popraw” prosto z otwartego pliku). Dotąd
        # szło to przez komunikat o literówce w formatce i brat szukał błędu w szablonie,
        # zamiast zamknąć Worda.
        zapisz_blad(request, blad)
        return _widok(request, "formularz.html", **powrot, blad=(
            f"Nie udało się zapisać dokumentu „{Path(blad.filename or '').name or 'operatu'}” "
            "— jest otwarty w innym programie, pewnie w Wordzie. Zamknij go i kliknij "
            "„Zapisz” jeszcze raz. Wpisane dane zostały tutaj."))
    except Exception as blad:
        # Wracamy na formularz z kompletem wpisanych danych — utrata wykazu współrzędnych
        # przez literówkę w szablonie byłaby gorsza niż sam błąd.
        zapisz_blad(request, blad)
        return _widok(request, "formularz.html", **powrot,
                      blad=f"Nie udało się wypełnić szablonu „{szablon.nazwa}”. Zwykle "
                           "znaczy to, że w pliku .docx jest literówka w znaczniku "
                           "{{ }} albo {% ... %}. Twoje dane zostały tutaj — popraw "
                           f"szablon w Wordzie i kliknij ponownie. Szczegóły: {blad}")

    # Dodatkowe dokumenty do tego samego katalogu, wypełnione tym samym kontekstem.
    # Awaria któregoś nie może przekreślić dokumentu głównego, który już jest na dysku —
    # zgłaszamy ją jako ostrzeżenie na stronie operatu.
    katalog = plik.parent
    if poprawiany:
        # stary złożony PDF — liczony z numeru roboty, jaki **ten** wpis miał w historii
        # przed poprawką, i dopiero teraz, po udanym zapisie dokumentu
        ostrzezenia += operaty.usun_stary_wynik(katalog, poprawiany["tytul"] or "")
    if przeniesiono and wspolni:
        inne = ", ".join(f"{w['nr_operatu'] or '—'} (nr roboty {w['tytul'] or '—'})"
                         for w in wspolni)
        ostrzezenia.append(
            f"Stary katalog tego operatu wskazywał w historii także operat {inne}. Jego pliki, "
            "jeśli jakieś tam miał, przyjechały tu razem z katalogiem, a on sam stoi teraz "
            "na liście jako „w archiwum”.")
    if przeniesiono and (katalog / operaty.nazwa_wyniku(katalog)).is_file():
        # złożony PDF przyjechał z katalogiem, ale w środku ma dawny numer operatu
        ostrzezenia.append(
            f"Numer operatu się zmienił, a złożony PDF „{operaty.nazwa_wyniku(katalog)}” "
            "ma w środku dawny numer. Złóż operat jeszcze raz.")
    if cudzy_katalog is not None:
        ostrzezenia.append(
            f"Ten operat dzielił katalog wyniki\\{cudzy_katalog.name} z innym operatem o tym "
            f"samym numerze — dostał teraz własny katalog wyniki\\{katalog.name}. Mapy i skany "
            f"zostały w {cudzy_katalog.name}; przenieś ręcznie te, które należą do tego operatu.")
    if katalog_w_archiwum and katalog.name != katalog_w_archiwum:
        ostrzezenia.append(
            f"Katalogu wyniki\\{katalog_w_archiwum} nie ma w wyniki — pewnie jest w archiwum, "
            "więc nie było czego przenieść pod nowy numer. Dokumenty powstały w nowym katalogu "
            f"wyniki\\{katalog.name}, a mapy i skany zostały w archiwum w {katalog_w_archiwum}: "
            "przenieś je tutaj ręcznie. Starego folderu nie przywracaj do wyniki obok — "
            "wróciłby na listę jako osobny operat.")
    # zaznaczenia zbieramy ze wszystkich pól typu „dokumenty” — każdy dokument
    # ma swoją kartę, więc pól jest kilka
    # Co wygenerować: pozycje zaznaczone w spisie treści (mapowanie `dokumenty` w .json)
    # plus pola typu `dokumenty`, które zostały dla szablonów bez własnej pozycji w spisie.
    wybrane_szablony = [identyfikator
                        for pole in szablon.pola if pole.typ == "dokumenty"
                        for identyfikator in (dane.get(pole.klucz) or [])]
    bez_karty: list[str] = []
    for pole in szablon.pola:
        if not pole.dokumenty:
            continue
        # Lista wyboru (rodzaj pracy → oświadczenie do PINB) daje jeden napis, spis treści
        # listę zaznaczeń. Napis przechodzony jak lista szedłby po literach i nie trafiał
        # w żaden dokument — po cichu.
        zaznaczone = dane.get(pole.klucz) or []
        if isinstance(zaznaczone, str):
            zaznaczone = [zaznaczone]
        for opcja in zaznaczone:
            if opcja not in pole.dokumenty:
                continue
            # karty tego dokumentu formularz nie miał (`_nieobecne`): pismo z samych pustych
            # pól wyglądałoby na gotowe, więc nie powstaje, a strona mówi, co zrobić
            (bez_karty if f"{pole.klucz}:{opcja}" in nieobecne_karty
             else wybrane_szablony).append(pole.dokumenty[opcja])
    wypelnionych = 1                      # dokument główny już powstał
    aktualne = {plik.name}                # dokumenty tej rundy — reszta programowych to starocie
    for identyfikator_pominietego in bez_karty:
        nazwa_pliku = operaty.nazwa_dokumentu(str(identyfikator_pominietego))
        try:
            pominiety = szablony.szablon_po_id(str(identyfikator_pominietego))
        except Exception:
            pominiety = None
        nazwa = pominiety.nazwa if pominiety is not None else str(identyfikator_pominietego)
        poprzedni = (katalog / nazwa_pliku).is_file()
        ostrzezenia.append(
            f"Dokument „{nazwa}” "
            + ("nie został poprawiony" if poprzedni else "nie powstał")
            + ": formularz był otwarty jeszcze przed aktualizacją programu i nie miał karty "
              "tego dokumentu"
            + (", więc w katalogu zostaje jego poprzednia wersja" if poprzedni else "")
            + ". Kliknij „Popraw”, uzupełnij kartę i zapisz jeszcze raz.")
        # jak przy awarii: stary plik zostaje (sprzątanie odznaczonych by go skasowało)
        aktualne.add(nazwa_pliku)
    for identyfikator_dodatkowego in wybrane_szablony:
        # Formatka dodatkowa, która się nie wczytuje (niedokończony `.docx`, błąd w `.json`),
        # to ostrzeżenie — jak każda inna awaria dokumentu dodatkowego. Czytana poza `try`
        # wywracała całą trasę **po** wygenerowaniu spisu treści: operat bez wpisu
        # w historii, zużyty numer, a każda kolejna próba zjadała następny.
        try:
            dodatkowy = szablony.szablon_po_id(str(identyfikator_dodatkowego))
        except Exception as blad:
            zapisz_blad(request, blad)
            ostrzezenia.append(
                f"Nie udało się wczytać formatki „{identyfikator_dodatkowego}” — dokument "
                "nie powstał. Sprawdź ten plik w katalogu szablony. Reszta operatu jest gotowa.")
            # jak przy każdej awarii: stary plik z poprzedniej rundy zostaje (niżej
            # sprzątanie odznaczonych wzięłoby go za odznaczony i skasowało)
            aktualne.add(operaty.nazwa_dokumentu(str(identyfikator_dodatkowego)))
            continue
        if dodatkowy is None or dodatkowy.id == szablon.id:
            continue
        # Dokument, który jest samą pętlą po pustej liście, wyszedłby jako plik bez
        # jednej litery — w składaniu operatu widać go wtedy jako pusty kafelek i nie
        # wiadomo, czy to usterka, czy zapomniane dane. Mówimy o tym wprost.
        if dodatkowy.wymaga and not dane.get(dodatkowy.wymaga):
            ostrzezenia.append(
                f"„{dodatkowy.nazwa}” nie powstał, bo nie wypełniłeś ani jednej pozycji. "
                "Uzupełnij dane i popraw operat, a dokument się dołoży.")
            continue
        try:
            generator.dopisz_dokument(
                warianty.z_wariantem(dodatkowy, wybor_wariantow.get(dodatkowy.id, "")),
                kontekst, katalog)
            wypelnionych += 1
            aktualne.add(operaty.nazwa_dokumentu(dodatkowy.id))
        except Exception as blad:
            zapisz_blad(request, blad)
            if isinstance(blad, operaty.PlikWPodgladzie):
                ostrzezenia.append(
                    f"Nie udało się zapisać dokumentu „{dodatkowy.nazwa}” — program robi jeszcze "
                    "podglądy stron, a Microsoft Word nie odpowiada. Jeśli masz ten dokument "
                    "otwarty w Wordzie, zamknij go; potem popraw operat jeszcze raz za kilka "
                    "minut. Do tego czasu w katalogu zostaje jego poprzednia wersja.")
            elif isinstance(blad, PermissionError):
                ostrzezenia.append(
                    f"Nie udało się zapisać dokumentu „{dodatkowy.nazwa}” — jest otwarty "
                    "w innym programie, pewnie w Wordzie. Zamknij go i popraw operat jeszcze "
                    "raz; do tego czasu w katalogu zostaje jego poprzednia wersja.")
            else:
                ostrzezenia.append(
                    f"Nie udało się wygenerować dokumentu „{dodatkowy.nazwa}” — sprawdź "
                    f"znaczniki w pliku {dodatkowy.plik.name}. Reszta operatu jest gotowa.")
            # awaria to nie odznaczenie — stary plik zostaje, bo jest lepszy niż dziura
            aktualne.add(operaty.nazwa_dokumentu(dodatkowy.id))

    # Poprawianie nadpisuje pliki nazwa po nazwie, więc dokument odznaczony w tej
    # rundzie (albo pominięty przez `wymaga`) zostawał w katalogu z danymi
    # z poprzedniej — szedł potem do scalonego PDF-a, choć spis treści o nim milczał,
    # a przy pustym wykazie program ogłaszał „nie powstał”, mając jego starą wersję
    # na dysku. Sprzątamy wyłącznie nazwy nadawane przez program: mapy i skany
    # dołożone Eksploratorem zostają.
    if poprawiany:
        programowe = {operaty.nazwa_dokumentu(s["id"]) for s in szablony.lista_skrocona()}
        poza_operatem = operaty.poza_operatem()
        osobne_pdf = {pdf_pisma.lower() for _, pdf_pisma in poza_operatem.values()}
        for nazwa in operaty.usun_dokumenty_programu(katalog, programowe - aktualne):
            if nazwa.lower() in osobne_pdf:
                # PDF pisma, którego program nie zrobił albo który zmienił się po złożeniu
                # (podpisana kopia, skan), albo otwarty w czytniku — został, a brat ma
                # wiedzieć, że został
                ostrzezenia.append(
                    f"W katalogu operatu został „{nazwa}”. Pisma do tego operatu program "
                    "teraz nie robi, ale tego pliku nie usunąłem: to nie jest PDF zrobiony "
                    "przez program albo zmienił się po złożeniu (np. podpisana kopia albo "
                    "skan), albo jest otwarty w czytniku PDF. Do złożonego operatu nie "
                    "wejdzie — strona składania pokazuje go w ramce „Poza operatem”. Usuń "
                    "go ręcznie, jeśli jest niepotrzebny.")
                continue
            # albo otwarty w Wordzie brata, albo trzymany przez podgląd na Wordzie, który
            # stanął — po czasie oczekiwania tego nie odróżnimy
            if nazwa.lower() in poza_operatem:
                # pismo do urzędu do teczki nie wchodzi, ale „Złóż PDF” robi z niego
                # osobny PDF, dopóki leży w katalogu
                ostrzezenia.append(
                    f"Nie udało się usunąć nieaktualnego pisma „{nazwa}” — jest otwarte "
                    "w Wordzie albo program robi jeszcze jego podgląd. Zamknij je i usuń "
                    "z katalogu operatu ręcznie (albo popraw operat jeszcze raz za kilka "
                    "minut). Do złożonego operatu nie wejdzie, ale dopóki leży w katalogu, "
                    "„Złóż PDF” robi z niego osobny PDF.")
                continue
            ostrzezenia.append(
                f"Nie udało się usunąć nieaktualnego pliku „{nazwa}” — jest otwarty w Wordzie "
                "albo program robi jeszcze jego podgląd. Zamknij go i usuń z katalogu operatu "
                "ręcznie (albo popraw operat jeszcze raz za kilka minut), inaczej wejdzie "
                "do złożonego PDF-a.")

    # Wybrane formatki zostają domyślne na **następny** operat. Wybór dla tego operatu
    # siedzi w jego `operat.json` (razem z danymi formularza), więc „Popraw” wróci
    # do formatek, którymi ten operat naprawdę powstał.
    warianty.zapamietaj(wybor_wariantow)

    # Podglądy robimy w tle, zaraz po wygenerowaniu. Zanim brat przejdzie na stronę
    # składania, PDF-y zwykle są już gotowe i miniatury pokazują się od razu.
    threading.Thread(target=_przygotuj_podglady_po_cichu, args=(katalog,),
                     daemon=True).start()

    # Poprawianie operatu **nie jest** nowym operatem — tak samo jak nie zużywa numeru.
    # Dokumenty liczymy za każdym razem, bo za każdym razem program je naprawdę wypełnia.
    statystyki.zlicz(statystyki.DOKUMENT, wypelnionych)
    if not poprawiany:
        statystyki.zlicz(statystyki.OPERAT)

    # Notatka do `operat.json` — po `zaloz()`, które przepisuje ten plik od nowa.
    operaty.zapisz_notatke(katalog, notatka)

    tytul = kontekst.get("nr_roboty") or katalog.name
    if poprawiany:
        db.zaktualizuj_dokument(poprawiany["id"], str(tytul), {**dane, **zachowane},
                                f"{katalog.name}/{plik.name}", katalog.name, notatka,
                                nr_operatu=str(kontekst.get("nr_operatu") or katalog.name))
        dokument_id = poprawiany["id"]
    else:
        dokument_id = db.zapisz_dokument(
            szablon.id, str(tytul), f"{katalog.name}/{plik.name}", dane, katalog.name,
            str(kontekst.get("nr_operatu") or katalog.name), notatka)
        try:
            operaty.oznacz_wpis(katalog, dokument_id)
        except OSError as blad:
            # znacznik nie jest krytyczny — operat już jest w historii, a strona błędu
            # namawiałaby do drugiego „Zapisz”, czyli do drugiego operatu
            zapisz_blad(request, blad)
    adres = f"/dokument/{dokument_id}"
    if ostrzezenia:
        adres += "?blad=" + quote(" ".join(ostrzezenia))
    return RedirectResponse(adres, status_code=303)


@app.get("/dokument/{dokument_id}", response_class=HTMLResponse)
def dokument(request: Request, dokument_id: int, blad: str | None = None):
    wiersz = db.dokument(dokument_id)
    if wiersz is None:
        return RedirectResponse("/", status_code=303)
    dane = json.loads(wiersz["dane_json"])
    # Pole TERYT jest w bazie słownikiem identyfikatorów — na stronie ma się pokazać
    # to, co człowiek rozpozna, a nie „4 wiersze”.
    czytelne = {
        klucz: (generator.pola_teryt(klucz, wartosc)[klucz]
                if isinstance(wartosc, dict) and "obreb" in wartosc else wartosc)
        for klucz, wartosc in dane.items()
    }

    # Surowy zapis wyboru formatek wygląda na liście danych jak „1 wierszy” — zdejmujemy
    # go stąd, ale niżej pokazujemy w osobnej grupie, po ludzku.
    czytelne.pop("warianty", None)

    szablon = szablony.szablon_po_id(wiersz["szablon"] or "")
    # Uwaga: `_listy_dokumentow` **przycina `szablon.pola`** — wyrzuca pola typu
    # `dokumenty`, dla których nie ma czego pokazać. Robi to dla formularza (żeby nie
    # została pusta karta z samym nagłówkiem), ale tutaj potrzebujemy pełnej listy pól,
    # bo właśnie tym przyciętym trzeba się zająć. Stąd kopia zrobiona **przed** wywołaniem.
    pola = list(szablon.pola) if szablon else []
    listy = _listy_dokumentow(szablon) if szablon else {}
    nazwy_dokumentow = {d["id"]: d["nazwa_dokumentu"] for d in szablony.lista_skrocona()}

    for pole in pola:
        # Dane wyłączonej sekcji (np. wykaz odznaczony w spisie treści) zostają w historii
        # na wypadek ponownego zaznaczenia, ale w dokumentach ich nie ma — tu też nie.
        if not _pole_aktywne(szablon, pole, dane):
            czytelne.pop(pole.klucz, None)
            continue
        # Numer operatu nadaje program przy generowaniu, więc w danych z formularza jest
        # **pusty** — i musi taki zostać, bo te dane wracają do formularza przy „Powiel
        # jako nowy”; wpisany tam numer zostałby użyty drugi raz zamiast wziąć kolejny
        # z licznika. Ale na tej stronie pusta krata przy numerze operatu wygląda jak
        # usterka, więc pokazujemy numer, który operat naprawdę dostał — z bazy.
        if pole.typ == "auto_numer" and not czytelne.get(pole.klucz):
            czytelne[pole.klucz] = wiersz["nr_operatu"] or ""

        elif pole.typ == "dokumenty":
            # Pole bez `tylko` zbiera dokumenty, których nie wziął żaden inny kafelek.
            # Gdy wszystkie są już rozdane, nie ma z czego wybierać i **formularz w ogóle
            # go nie pokazuje** — więc na liście wpisanych danych też nie ma czego pokazać.
            # Zostawała po nim krata „0 wierszy”, czyli informacja o niczym.
            if not listy.get(pole.klucz):
                czytelne.pop(pole.klucz, None)
                continue
            # a wybrane dokumenty piszemy tak, jak nazywa je reszta programu,
            # zamiast identyfikatorami plików („sprawozdanie_techniczne_wzor”)
            czytelne[pole.klucz] = "; ".join(
                nazwy_dokumentow.get(str(i), str(i)) for i in (czytelne.get(pole.klucz) or []))

    grupy = _dane_w_grupach(pola, czytelne)
    uzyte = _uzyte_formatki(dane.get("warianty") or {}, nazwy_dokumentow)
    if uzyte:
        grupy.append({"nazwa": "Użyte formatki", "pola": uzyte})

    # Czy katalog jest na dysku — liczone tak samo jak na liście: operat przeniesiony
    # do archiwum zostaje w historii, ale nie ma czego składać ani kasować z dysku.
    # `wspolny` — ten sam warunek co w trasie `usun`: katalog wskazywany jeszcze przez
    # inny wpis zostaje na dysku, więc pytanie przy „Usuń” nie może straszyć jego
    # skasowaniem (na liście mówiło już prawdę, tutaj jeszcze nie).
    return _widok(request, "dokument.html", dokument=wiersz, blad=blad, grupy=grupy,
                  na_dysku=bool(wiersz["katalog"]) and (WYNIKI / wiersz["katalog"]).is_dir(),
                  wspolny=(bool(wiersz["katalog"])
                           and len(db.wpisy_z_katalogiem(wiersz["katalog"])) > 1))


def _uzyte_formatki(wybor: dict[str, str],
                    nazwy_dokumentow: dict[str, str]) -> list[dict[str, Any]]:
    """Które dokumenty powstały z **własnej** formatki, a nie ze standardowej.

    Standardowych nie wymieniamy: to domyślny stan i wypisywanie go przy każdym operacie
    byłoby szumem. Ale gdy operat wyszedł z własnej formatki, po samym dokumencie nie
    widać tego z niczego — a to jest właśnie ta informacja, której szuka się po miesiącu,
    gdy operat wygląda inaczej niż pozostałe.

    Formatkę można w międzyczasie usunąć. Piszemy o tym wprost, bo poprawianie takiego
    operatu wróci już do standardowej i dokument wyjdzie inny niż leżący na dysku.
    """
    pozycje: list[dict[str, Any]] = []
    for kategoria, identyfikator in sorted(wybor.items()):
        if not identyfikator:
            continue                      # standardowa formatka — nie ma o czym pisać
        nazwa = identyfikator.partition(warianty.ROZDZIELNIK)[2] or identyfikator
        if warianty.plik(identyfikator) is None:
            nazwa += " (formatka już usunięta)"
        pozycje.append({"klucz": nazwy_dokumentow.get(kategoria, kategoria),
                        "wartosc": nazwa})
    return pozycje


def _wypelnione_sekcje(pole: szablony.Pole, wartosc: Any) -> list[dict[str, Any]]:
    """Powtarzalne sekcje rozpisane na to, co naprawdę wpisano.

    Bez tego strona operatu pokazywała przy wykazach samo „2 wierszy” — liczbę, po której
    nie da się sprawdzić ani numeru działki, ani co się w niej zmieniło. A po to właśnie
    wchodzi się w gotowy operat: żeby zobaczyć, z czym się go oddało.

    Puste atrybuty pomijamy. Wykaz budynku ma ich piętnaście, a wypełnione bywają dwa —
    reszta byłaby ścianą kresek zasłaniającą to, co istotne.
    """
    if pole.typ != "sekcje" or not isinstance(wartosc, list):
        return []
    kolumny = [k.get("klucz", "") for k in pole.kolumny]
    nazwa = pole.etykieta_pozycji or "Pozycja"

    sekcje: list[dict[str, Any]] = []
    for numer, wpis in enumerate(wartosc, start=1):
        if not isinstance(wpis, dict):
            continue
        # pola dotyczące całej pozycji (numer działki) — nad tabelą stanów, tak jak
        # w formularzu i jak w nagłówku strony w gotowym dokumencie
        # Etykieta zostaje w danych — widok decyduje, czy ją pokazać: przy sekcji
        # z tabelą wartość dopisuje się do nagłówka („Działka 1: 119/80”, bo etykieta
        # powtarzałaby wyraz z nagłówka), a w sekcji płaskiej, gdzie tabeli nie ma,
        # pary „etykieta: wartość” są jedyną treścią.
        wspolne = [{"etykieta": pod.get("etykieta_krotka") or pod.get("etykieta", pod["klucz"]),
                    "wartosc": str(wpis.get(pod["klucz"], "") or "")}
                   for pod in pole.podpola_wspolne if wpis.get(pod["klucz"])]
        # Wiersz z podziałem (OFU, OZU, OZK, PPU) daje po jednej komórce na podkolumnę
        # w każdym stanie — tak samo jak w dokumencie i w formularzu.
        podkolumny = [k.get("klucz", "") for k in pole.podkolumny]
        wiersze = []
        for wiersz in pole.wiersze_sekcji:
            if wiersz["podzial"]:
                komorki = [str(wpis.get(
                    wiersz["podzial"].get(kolumna, {}).get(podkolumna, {}).get("klucz", ""),
                    "") or "") for kolumna in kolumny for podkolumna in podkolumny]
            else:
                komorki = [str(wpis.get(wiersz["pola"][k]["klucz"], "") or "")
                           if k in wiersz["pola"] else "" for k in kolumny]
            if any(komorki):
                wiersze.append({"etykieta": wiersz["etykieta"], "komorki": komorki,
                                "podzielony": bool(wiersz["podzial"])})
        if not kolumny:          # sekcja bez układu tabelarycznego — płaska lista pól
            # tylko podpola z `wiersz`: te bez niego są już wyżej w `wspolne`
            # i wypisane drugi raz robiłyby z podglądu echo
            wiersze = [{"etykieta": pod.get("etykieta", pod["klucz"]),
                        "komorki": [str(wpis.get(pod["klucz"], "") or "")]}
                       for pod in pole.podpola
                       if pod.get("wiersz") and wpis.get(pod["klucz"])]
        if wiersze or wspolne:
            sekcje.append({"naglowek": f"{nazwa} {numer}", "wspolne": wspolne,
                           "wiersze": wiersze})
    return sekcje


def _dane_w_grupach(pola: list[szablony.Pole],
                    wartosci: dict[str, Any]) -> list[dict[str, Any]]:
    """Wpisane dane w kolejności i grupach **z opisu szablonu**, a nie z bazy.

    Dane w bazie leżą w kolejności, w jakiej przyszły z formularza, więc na stronie
    operatu numer roboty sąsiadował z opisem przebiegu, a daty stały w trzech miejscach.
    Kolejność i grupy są już opisane w pliku `.json` obok szablonu — to samo, po czym
    formularz układa karty — więc bierzemy je stamtąd. Zmiana układu nie wymaga wtedy
    ruszania kodu, dokładnie tak jak przy formularzu.

    Pola, których nie ma w szablonie (dane po skasowanym polu, ślad po starszej wersji
    formatki), lądują na końcu — lepiej pokazać je bez grupy niż zgubić.
    """
    # Grupy scalamy po nazwie, tak samo jak `Szablon.grupy` przy budowaniu formularza:
    # pole tej samej grupy dopisane na końcu szablonu ma trafić do niej, a nie założyć
    # drugiego bloku o tym samym nagłówku. Kolejność bloków wyznacza pierwsze wystąpienie.
    grupy: dict[str, list[dict[str, Any]]] = {}
    uzyte: set[str] = set()

    # `html` mówi widokowi, że wartość wolno pokazać jako HTML. Zaznaczamy tak **wyłącznie**
    # pola opisane w szablonie jako przyjmujące formatowanie — ich treść przeszła przez
    # `tekst.oczysc`. Reszta zostaje eskejpowana, bo bierze się wprost z tego, co ktoś
    # wpisał, i nawias trójkątny w uwagach nie ma prawa stać się znacznikiem.
    def dopisz(nazwa: str, klucz: str, html: bool = False, sekcje: list | None = None,
               kolumny: list | None = None, podkolumny: list | None = None,
               etykieta: str = "") -> None:
        grupy.setdefault(nazwa, []).append(
            {"klucz": klucz, "etykieta": etykieta or klucz,
             "wartosc": wartosci[klucz], "html": html,
             "sekcje": sekcje or [], "kolumny": kolumny or [],
             "podkolumny": podkolumny or []})
        uzyte.add(klucz)

    for pole in pola:
        if pole.klucz in wartosci and pole.klucz not in uzyte:
            # Etykieta z opisu szablonu — ta sama, którą brat widzi w formularzu.
            # Klucz techniczny („wykazy_dzialek”) nic mu nie mówi; zostaje przy polach
            # spoza szablonu, bo tam nie ma czego wziąć.
            dopisz(pole.grupa, pole.klucz, html=pole.formatowanie,
                   etykieta=pole.etykieta,
                   sekcje=_wypelnione_sekcje(pole, wartosci[pole.klucz]),
                   kolumny=[k.get("etykieta", "") for k in pole.kolumny],
                   podkolumny=[k.get("etykieta", "") for k in pole.podkolumny])
    for klucz in wartosci:
        if klucz not in uzyte:
            dopisz("Pozostałe dane", klucz)
    return [{"nazwa": nazwa, "pola": lista} for nazwa, lista in grupy.items()]


@app.post("/dokument/{dokument_id}/otworz-katalog")
def otworz_katalog_dokumentu(request: Request, dokument_id: int, powrot: str | None = None):
    # Skąd przyszło kliknięcie, tam wracamy: z listy operatów na listę, ze strony
    # operatu na stronę operatu. Brat kliknął „Otwórz katalog”, a nie „pokaż operat” —
    # strona zmieniająca się pod Eksploratorem wyglądała jak pomyłka. Cel jest wybierany
    # z dwóch wpisanych tu adresów, a nie brany z formularza, żeby nie dało się nim
    # odesłać nigdzie indziej.
    cel = "/" if powrot == "lista" else f"/dokument/{dokument_id}"
    wiersz = db.dokument(dokument_id)
    if wiersz is None:
        # Stara karta po skasowaniu operatu — komunikat o archiwum mówiłby „wpis
        # w historii zostaje” nad listą, na której tego wpisu już nie ma.
        return RedirectResponse("/?blad=" + quote(
            "Tego operatu nie ma już w historii — pewnie został usunięty."), status_code=303)
    katalog = operaty.katalog_po_nazwie(wiersz["katalog"] or "")
    if katalog is None:
        return RedirectResponse(cel + "?blad=" + quote(
            "Katalogu tego operatu nie ma już w wyniki — pewnie przeniesiony "
            "do archiwum. Wpis w historii zostaje, ale nie ma czego otworzyć."),
            status_code=303)
    return _otworz(request, katalog, cel)


@app.post("/scal/{nazwa}/otworz-katalog")
def otworz_katalog_operatu(request: Request, nazwa: str, powrot: str | None = None):
    # `powrot=lista` — z wiersza „spoza historii” na liście (operat bez wpisu w bazie,
    # więc trasa po identyfikatorze nie ma jak go znaleźć); wraca na listę jak reszta.
    katalog = operaty.katalog_po_nazwie(nazwa)
    if katalog is None:
        return _brak_katalogu(nazwa)     # archiwum albo nowy numer — ta sama rada co przy składaniu
    return _otworz(request, katalog, "/" if powrot == "lista" else f"/scal/{quote(nazwa)}")


def _otworz(request: Request, katalog: Path, powrot: str) -> RedirectResponse:
    """Otwiera katalog w Eksploratorze. Program chodzi u brata, więc okno wyskoczy u niego."""
    try:
        operaty.otworz_w_systemie(katalog)
    except Exception as blad:
        zapisz_blad(request, blad)
        return RedirectResponse(
            powrot + "?blad=" + quote(
                "Nie udało się otworzyć katalogu. Znajdziesz go ręcznie: "
                f"wyniki\\{katalog.name}"),
            status_code=303)
    return RedirectResponse(powrot, status_code=303)


@app.post("/dokument/{dokument_id}/usun")
def usun(dokument_id: int):
    """Kasuje operat razem z katalogiem — czyli także z plikami dołożonymi ręcznie.

    Strona pyta o potwierdzenie, podając nazwę katalogu i liczbę plików w środku,
    żeby nikt nie skasował map i skanów w ciemno.
    """
    wiersz = db.dokument(dokument_id)
    if wiersz:
        katalog = operaty.katalog_po_nazwie(wiersz["katalog"] or "")
        # Katalog wskazywany jeszcze przez inny wpis (ślad dawnego błędu numeracji) ma
        # w środku pliki obu operatów. Dwa wiersze z jednym numerem aż proszą, żeby jeden
        # usunąć — a kasowanie katalogu zabrałoby i tamten operat. Znika sam wpis.
        # Wspólny liczymy z historii, a nie z `katalog_po_nazwie`: w folderze bez
        # `operat.json` szło to dalej do kasowania dokumentów wpisu — należących też
        # do tamtego operatu — choć pytanie przed „Usuń” obiecywało, że nic nie zniknie.
        if wiersz["katalog"] and len(db.wpisy_z_katalogiem(wiersz["katalog"])) > 1:
            db.usun_dokument(dokument_id)
            return RedirectResponse("/?komunikat=" + quote(
                f"Usunąłem operat {wiersz['nr_operatu'] or wiersz['katalog']} z historii. "
                f"Katalog wyniki\\{wiersz['katalog']} zostawiłem, bo wskazuje go też inny operat."),
                status_code=303)
        # Podglądy kasujemy po nazwie, nie po katalogu: operat bywa usuwany z historii
        # wtedy, gdy jego folder brat już przeniósł do archiwum — a wtedy `katalog`
        # jest `None` i podglądy zostawałyby na zawsze.
        if katalog is not None:
            # Plik otwarty w Wordzie albo w czytniku PDF nie daje się na Windowsie skasować,
            # a `rmtree(ignore_errors=True)` zostawiał wtedy pół katalogu — często już bez
            # `operat.json`, więc niewidocznego dla programu — i kasował wpis z historii.
            # Dlatego najpierw zmieniamy nazwę całego katalogu: Windows odmawia, gdy w środku
            # coś jest otwarte, a wtedy jeszcze nic nie zniknęło.
            do_usuniecia = katalog.with_name(f"{katalog.name}.usuwany-{datetime.now():%H%M%S}")
            try:
                katalog.rename(do_usuniecia)
            except OSError:
                return RedirectResponse("/?blad=" + quote(
                    f"Nie usunąłem operatu {wiersz['nr_operatu'] or katalog.name} — któryś plik "
                    f"z katalogu {katalog.name} jest otwarty w innym programie (np. w Wordzie "
                    "albo w czytniku PDF) albo sam katalog jest otwarty. Zamknij go i kliknij "
                    "„Usuń” jeszcze raz. Nic nie zostało skasowane."), status_code=303)
            shutil.rmtree(do_usuniecia, ignore_errors=True)
        operaty.usun_podglady(wiersz["katalog"] or "")
        if katalog is None:
            for nazwa in (wiersz["plik_docx"], wiersz["plik_pdf"]):
                if nazwa:
                    (WYNIKI / nazwa).unlink(missing_ok=True)
        db.usun_dokument(dokument_id)
    return RedirectResponse("/", status_code=303)


# --- łączenie PDF ------------------------------------------------------------
#
# Sklejamy zawartość **katalogu operatu**, a nie pliki wybierane z dysku: brat wkłada
# tam swoje mapy i szkice zwykłym Eksploratorem, więc program ma tylko pokazać, co
# w folderze leży, pozwolić ustawić kolejność myszą i obrócić to, co przyszło bokiem.

@app.get("/scal")
def scal_lista(blad: str | None = None):
    """Została po osobnej stronie z listą operatów — dziś lista jest jedna, na `/`.

    Trasy nie kasujemy: prowadzi tu kilkanaście przekierowań z obsługi błędów, zakładka
    w przeglądarce brata i „Wróć do listy” ze starych stron. Ma po prostu odesłać tam,
    gdzie ta lista jest teraz, razem z komunikatem, jeśli jakiś był.
    """
    return RedirectResponse("/?blad=" + quote(blad) if blad else "/", status_code=303)


def _brak_katalogu(nazwa: str) -> RedirectResponse:
    """Adres katalogu, którego w `wyniki/` nie ma — zakładka, karta otwarta obok, „wstecz”.

    Odesłanie bez słowa wygląda jak zepsuty program. Przyczyny są dwie i po samym adresie
    nie odróżnimy jednej od drugiej: operat przeniesiony do archiwum albo przeniesiony pod
    nowy numer przy „Popraw” (katalog nazywa się numerem). Sama rada o archiwum odsyłała
    w drugim przypadku tam, gdzie nic nie ma.
    """
    return RedirectResponse("/?blad=" + quote(
        f"Operatu „{nazwa}” nie ma w katalogu wyniki pod tą nazwą. Jeśli zmieniałeś mu "
        "numer, jest na liście pod nowym numerem. Jeśli przeniosłeś go do archiwum, skopiuj "
        "folder z powrotem, żeby złożyć z niego PDF."), status_code=303)


@app.get("/scal/{nazwa}", response_class=HTMLResponse)
def scal_katalog(request: Request, nazwa: str, blad: str | None = None,
                 zlozono: bool = False):
    katalog = operaty.katalog_po_nazwie(nazwa)
    if katalog is None:
        return _brak_katalogu(nazwa)
    # liczby stron nie liczymy: dla plików Worda wymagałaby konwersji całej listy,
    # a miniatury i tak dociągają się leniwie, dopiero gdy przeglądarka o nie poprosi
    # Kolejność i obroty zapamiętane przy poprzednim składaniu; nowe pliki na końcu.
    pozycje = [{"nazwa": p.name, "word": p.suffix.lower() != ".pdf", "obrot": kat}
               for p, kat in operaty.pliki_ulozone(katalog)]
    nazwa_pliku = operaty.nazwa_wyniku(katalog)
    osobne = [{"nazwa": d["nazwa"], "docx": d["docx"].name, "pdf": d["pdf"].name,
               "pdf_jest": d["pdf_jest"], "pdf_aktualny": d["pdf_aktualny"],
               "pdf_cudzy": d["pdf_cudzy"], "pdf_nieczytelny": d["pdf_nieczytelny"],
               "rada": d["rada"]}
              for d in operaty.osobne(katalog)]
    # PDF pisma, które zniknęło (zmiana rodzaju pracy), bywa PDF-em programu, a nie kopią
    # brata — ramka nie może mu obiecywać, że „program jej nie zmienia”. Pliku, którego nie
    # da się przeczytać, nie nazywa ani tak, ani tak, i nie daje do niego linku.
    kopie = []
    for nazwa_kopii in operaty.kopie_pism(katalog):
        programu = operaty.pdf_programu(katalog, nazwa_kopii)
        kopie.append({"nazwa": nazwa_kopii, "programu": programu is True,
                      "nieczytelna": programu is None})
    return _widok(request, "scal_katalog.html", katalog=katalog.name,
                  opis=operaty.opis(katalog), pozycje=pozycje,
                  wynik=nazwa_pliku, wynik_gotowy=(katalog / nazwa_pliku).exists(),
                  osobne=osobne, kopie=kopie, zlozono=zlozono, blad=blad)


@app.get("/miniatura/{nazwa}/{plik}")
def miniatura(request: Request, nazwa: str, plik: str, obrot: int = 0):
    """PNG pierwszej strony — dokumenty Worda są po drodze zamieniane na PDF."""
    katalog = operaty.katalog_po_nazwie(nazwa)
    if katalog is None:
        return RedirectResponse("/scal", status_code=303)
    zrodlo = katalog / Path(plik).name            # sama nazwa, żeby nie wyjść z katalogu
    if not zrodlo.is_file():
        return RedirectResponse("/scal", status_code=303)
    try:
        obrazek = miniatury.miniatura(operaty.jako_pdf(zrodlo, w_tle=True), obrot)
    except pdf.BrakKonwertera:
        return Response(status_code=204)          # brak konwertera: strona pokaże zastępnik
    except Exception as blad:
        zapisz_blad(request, blad)
        return Response(status_code=204)
    return Response(obrazek, media_type="image/png",
                    headers={"Cache-Control": "no-store"})


def _pdf_do_karty(request: Request, plik: Path) -> Response:
    """PDF dla nowej karty przeglądarki: złożony operat, PDF pisma, kopia pisma.

    `no-store`, jak miniatury: odpowiedź bez `Cache-Control`, a z `Last-Modified`,
    Chrome i Edge trzymają jako „świeżą” przez 10% wieku pliku i drugi raz w ogóle nie
    pytają serwera. Operat złożony przedwczoraj, poprawka, „Złóż PDF” i „Otwórz PDF”
    pokazywały więc przez kilka godzin dawny PDF — a brat go drukował (sprawdzone na
    Chrome 159).

    Plik, którego nie da się przeczytać (czytnik z wyłącznym dostępem, OneDrive „tylko
    online” bez sieci), daje polską stronę. `FileResponse` wysyła nagłówki, zanim otworzy
    plik, więc karta dostawała „200” i zerwane połączenie, a czarne okno — angielski
    ślad stosu.
    """
    try:
        with open(plik, "rb"):
            pass
    except OSError:
        return strona_bledu(
            request, "Nie da się otworzyć tego PDF-a",
            f"Pliku „{plik.name}” nie da się teraz przeczytać — jest pewnie otwarty "
            "w czytniku PDF albo w innym programie, który nie pozwala go czytać. Zamknij "
            "go i otwórz PDF jeszcze raz. Program pliku nie ruszał.", status=409)
    return FileResponse(plik, filename=plik.name, media_type="application/pdf",
                        content_disposition_type="inline",
                        headers={"Cache-Control": "no-store"})


@app.get("/scal/{nazwa}/wynik")
def scal_wynik(request: Request, nazwa: str):
    """Złożony PDF pod stałym adresem — stąd otwiera go nowa karta."""
    katalog = operaty.katalog_po_nazwie(nazwa)
    if katalog is None:
        # link „Otwórz PDF” ze starej karty otwiera nową — goła lista w niej to „nic się
        # nie stało”
        return _brak_katalogu(nazwa)
    plik = katalog / operaty.nazwa_wyniku(katalog)
    if not plik.exists():
        return RedirectResponse(f"/scal/{quote(nazwa)}", status_code=303)
    return _pdf_do_karty(request, plik)


@app.get("/scal/{nazwa}/osobny/{plik}")
def scal_osobny(request: Request, nazwa: str, plik: str):
    """Osobny PDF pisma poza operatem (np. oswiadczenie_PINB.pdf) albo kopia pisma, którą
    trzyma brat (`operaty.kopie_pism`) — otwiera go nowa karta.

    Podajemy wyłącznie te PDF-y, po samej nazwie: adres nie może posłużyć do wyciągnięcia
    czegokolwiek innego z katalogu ani spoza niego.
    """
    katalog = operaty.katalog_po_nazwie(nazwa)
    if katalog is None:
        return _brak_katalogu(nazwa)
    for dokument in operaty.osobne(katalog):
        if dokument["pdf"].name == Path(plik).name and dokument["pdf_jest"]:
            return _pdf_do_karty(request, dokument["pdf"])
    if Path(plik).name in operaty.kopie_pism(katalog):
        return _pdf_do_karty(request, katalog / Path(plik).name)
    return RedirectResponse(f"/scal/{quote(nazwa)}", status_code=303)


@app.post("/scal/{nazwa}")
async def scal_wykonaj(request: Request, nazwa: str):
    katalog = operaty.katalog_po_nazwie(nazwa)
    if katalog is None:
        # „Złóż PDF” ze starej karty — dotąd ciche odesłanie na listę, czyli „nic się
        # nie stało”
        return _brak_katalogu(nazwa)

    formularz_danych = await request.form()
    # Konwersja i sklejanie idą w puli wątków. Wołane wprost w trasie `async` zatrzymywały
    # pętlę zdarzeń serwera: dopóki Word pracował (sekundy, a gdy stanął na oknie
    # dialogowym — aż do limitu czasu), program nie odpowiadał na nic, nawet na otwarcie
    # Pomocy w drugiej karcie, i wyglądał na zawieszony.
    return await run_in_threadpool(_scal, request, nazwa, katalog, formularz_danych)


def _scal(request: Request, nazwa: str, katalog: Path, formularz_danych: Any) -> RedirectResponse:
    kolejnosc = formularz_danych.getlist("plik")          # nazwy w kolejności ustawionej myszą
    dostepne = {p.name: p for p in operaty.pliki(katalog)}

    # Pisma poza operatem (oświadczenie do PINB) dostają osobny PDF niezależnie od
    # składania: kłopot z którymś kafelkiem operatu nie może zatrzymać pisma, które idzie
    # do urzędu osobno. Robimy je **po** kafelkach — gdy Word stanął na operacie, pismo nie
    # uruchamia go drugi raz (kolejne trzy minuty czekania i ten sam komunikat dwa razy).
    def osobne_pdf(bez_konwersji: bool = False) -> list[str]:
        return operaty.zrob_osobne_pdf(katalog, lambda blad: zapisz_blad(request, blad),
                                       bez_konwersji=bez_konwersji)

    def niepowodzenie(tresc: str, bez_konwersji: bool = False):
        tresc = " ".join([tresc, *osobne_pdf(bez_konwersji)])
        return RedirectResponse(f"/scal/{quote(nazwa)}?blad={quote(tresc)}", status_code=303)

    wybrane: list[Path] = []
    obroty: dict[Path, int] = {}
    etykiety: dict[Path, str] = {}
    uklad_kolejnosc: list[str] = []          # do zapamiętania w operat.json
    uklad_obroty: dict[str, int] = {}
    zniknely: list[str] = []                 # kafelki, których plików już nie ma
    for pozycja in kolejnosc:
        zrodlo = dostepne.get(pozycja)
        if zrodlo is None:
            # Plik przemianowany albo przeniesiony Eksploratorem, zanim strona się
            # odświeżyła. Składamy bez niego, ale nie po cichu — inaczej „Złożone.”
            # wyglądało na komplet, a po przeładowaniu plik stał na liście jak dołączony.
            zniknely.append(str(pozycja))
            continue
        try:
            gotowy = operaty.jako_pdf(zrodlo)
        except pdf.BrakKonwertera as blad:
            return niepowodzenie(str(blad), bez_konwersji=True)
        except Exception as blad:
            zapisz_blad(request, blad)
            return niepowodzenie(
                f"Nie udało się zamienić pliku „{zrodlo.name}” na PDF. "
                "Otwórz go i sprawdź, czy wyświetla się normalnie.")
        wybrane.append(gotowy)
        etykiety[gotowy] = zrodlo.name
        try:
            obroty[gotowy] = int(formularz_danych.get(f"obrot__{pozycja}") or 0)
        except ValueError:
            obroty[gotowy] = 0
        uklad_kolejnosc.append(zrodlo.name)
        uklad_obroty[zrodlo.name] = obroty[gotowy]

    if not wybrane:
        return niepowodzenie("Nie wybrano żadnych plików do połączenia.")

    wynik = katalog / operaty.nazwa_wyniku(katalog)
    try:
        # tytuł = numer roboty: po nim czytnik nazywa kartę przeglądarki
        pdf.polacz_pdf(wybrane, wynik, etykiety, obroty, tytul=wynik.stem)
    except pdf.BladPliku as blad:
        return niepowodzenie(str(blad))
    except PermissionError:
        # Poprzedni wynik otwarty w czytniku PDF (Windows blokuje wtedy zapis). Dotąd
        # kończyło się to ogólną stroną błędu, a ponowienie niczego nie zmieniało.
        return niepowodzenie(
            f"Nie udało się zapisać „{wynik.name}” — poprzednia wersja jest otwarta w czytniku "
            "PDF albo w innym programie. Zamknij ją i kliknij „Złóż PDF” jeszcze raz.")
    statystyki.zlicz(statystyki.PDF)      # dopiero tutaj: PDF naprawdę leży na dysku
    # Układ zapamiętujemy po udanym złożeniu — nieudana próba nie ma prawa nadpisać
    # tego, co brat ustawił poprzednio.
    operaty.zapisz_uklad(katalog, uklad_kolejnosc, uklad_obroty)
    # Nie odsyłamy pliku prosto w odpowiedzi na POST: formularz z target="_blank" bywa
    # blokowany i wtedy kliknięcie „Złóż PDF” nie robi *nic*, co dla brata wygląda jak
    # zepsuty program. Wracamy więc na stronę układania z potwierdzeniem, a gotowy PDF
    # otwiera się w nowej karcie zwykłym linkiem — tego żadna przeglądarka nie blokuje.
    adres = f"/scal/{quote(nazwa)}?zlozono=1"
    uwagi = osobne_pdf()
    if zniknely:
        uwagi.insert(0, "Bez plików, których nie ma już w katalogu (pewnie zmieniona nazwa): "
                     + ", ".join(zniknely) + ". Sprawdź kafelki po odświeżeniu strony i złóż "
                     "jeszcze raz, jeśli miały wejść.")
    if uwagi:
        adres += "&blad=" + quote(" ".join(uwagi))
    return RedirectResponse(adres, status_code=303)


# --- ustawienia --------------------------------------------------------------
#
# Dane stałe geodety (nazwisko, uprawnienia, firma) miały tu swój formularz, ale brat
# woli mieć je wpisane na sztywno w swoich szablonach Worda — i ma rację, bo to i tak
# jego pieczątka, a nie coś, co zmienia się między robotami. Ustawienia zostają dla
# rzeczy, które program musi trzymać u siebie: danych TERYT.

@app.get("/ustawienia", response_class=HTMLResponse)
def ustawienia_formularz(request: Request, komunikat: str | None = None,
                         blad: str | None = None):
    return _widok(request, "ustawienia.html", komunikat=komunikat, blad=blad,
                  motywy=wyglad.MOTYWY,
                  teryt_stan=teryt.stan(), rodzaje=szablony.lista_skrocona(),
                  wlasne_formatki=warianty.wszystkie(),
                  opisy_sprawozdania=db.opisy_sprawozdania(),
                  zamierzenia=db.zamierzenia(), inspektoraty_stan=inspektoraty.stan())


# --- kolor programu ----------------------------------------------------------

@app.post("/ustawienia/wyglad")
async def zapisz_wyglad(request: Request):
    """Zapamiętuje kolor programu. Dotyczy tylko okna programu — dokumenty zostają
    takie same (dlaczego osobny plik, a nie tabela ustawień: `app/wyglad.py`)."""
    formularz_danych = await request.form()
    klucz = str(formularz_danych.get("motyw") or "")
    try:
        wyglad.zapisz(klucz)
    except ValueError:
        return RedirectResponse(
            "/ustawienia?blad=" + quote("Nie ma takiego koloru — wybierz jedną z próbek."),
            status_code=303)
    except OSError:
        return RedirectResponse(
            "/ustawienia?blad=" + quote("Nie udało się zapisać koloru w pliku dane\\motyw.txt. "
                                        "Sprawdź, czy na dysku jest miejsce i czy ten plik "
                                        "nie jest oznaczony jako „tylko do odczytu” (prawy "
                                        "przycisk myszy → Właściwości), i spróbuj jeszcze raz."),
            status_code=303)
    # Bez kotwicy `#wyglad`: karta koloru stoi na samej górze Ustawień, a przewinięcie
    # do niej chowało komunikat „Kolor programu: …” nad krawędzią okna.
    return RedirectResponse(
        "/ustawienia?komunikat=" + quote(f"Kolor programu: {wyglad.MOTYWY[klucz].lower()}."),
        status_code=303)


# --- opisy sprawozdania ------------------------------------------------------

@app.post("/ustawienia/opisy")
async def dodaj_opis(request: Request):
    """Dokłada gotowy opis do biblioteki. Oba pola muszą być wypełnione.

    Nazwa jest do rozpoznania opisu na liście, więc pusta nie ma sensu; pusty opis
    to pozycja, która niczego nie wstawi. Zamiast zapisywać takie wpisy i zostawiać
    brata z zagadką, mówimy o tym wprost.
    """
    formularz_danych = await request.form()
    nazwa = str(formularz_danych.get("nazwa") or "").strip()
    # Opis przychodzi z edytora, czyli jako fragment HTML — przepuszczamy go przez
    # `tekst.oczysc`, bo wraca potem na stronę jako HTML i jedzie do dokumentu.
    opis = tekst.oczysc(str(formularz_danych.get("opis") or ""))

    if not nazwa or not tekst.na_zwykly_tekst(opis):
        brakuje = "nazwę" if not nazwa else "treść opisu"
        return RedirectResponse(
            "/ustawienia?blad=" + quote(f"Uzupełnij {brakuje} — bez tego opisu nie zapiszę."),
            status_code=303)

    db.dodaj_opis_sprawozdania(nazwa, opis)
    return RedirectResponse(
        "/ustawienia?komunikat=" + quote(f"Opis „{nazwa}” zapisany.") + "#opisy",
        status_code=303)


@app.post("/ustawienia/opisy/usun")
async def usun_opis(request: Request):
    formularz_danych = await request.form()
    try:
        opis_id = int(str(formularz_danych.get("opis") or ""))
    except ValueError:
        return RedirectResponse("/ustawienia#opisy", status_code=303)

    db.usun_opis_sprawozdania(opis_id)
    return RedirectResponse(
        "/ustawienia?komunikat=" + quote("Opis usunięty.") + "#opisy", status_code=303)


# --- rodzaje zamierzeń budowlanych (oświadczenie do PINB) --------------------

@app.post("/ustawienia/zamierzenia")
async def dodaj_zamierzenie(request: Request):
    """Dokłada gotowy rodzaj zamierzenia. Pustego nie zapisujemy — nic by nie wstawił —
    a takiego, który już jest, nie dublujemy: dwie identyczne pozycje na liście
    wyglądałyby na błąd."""
    formularz_danych = await request.form()
    wpis = " ".join(str(formularz_danych.get("tekst") or "").split())
    if not wpis:
        return RedirectResponse(
            "/ustawienia?blad=" + quote("Wpisz rodzaj zamierzenia — pustego nie zapiszę.")
            + "#zamierzenia", status_code=303)
    if wpis in {w["tekst"] for w in db.zamierzenia()}:
        return RedirectResponse(
            "/ustawienia?komunikat=" + quote(f"„{wpis}” już jest na liście.") + "#zamierzenia",
            status_code=303)
    db.dodaj_zamierzenie(wpis)
    return RedirectResponse(
        "/ustawienia?komunikat=" + quote(f"Rodzaj „{wpis}” zapisany.") + "#zamierzenia",
        status_code=303)


@app.post("/ustawienia/zamierzenia/usun")
async def usun_zamierzenie(request: Request):
    formularz_danych = await request.form()
    try:
        zamierzenie_id = int(str(formularz_danych.get("zamierzenie") or ""))
    except ValueError:
        return RedirectResponse("/ustawienia#zamierzenia", status_code=303)
    db.usun_zamierzenie(zamierzenie_id)
    return RedirectResponse(
        "/ustawienia?komunikat=" + quote("Rodzaj usunięty.") + "#zamierzenia", status_code=303)


# --- własne formatki ---------------------------------------------------------

@app.post("/ustawienia/formatki")
async def dodaj_formatke(request: Request):
    """Przyjmuje wgrany plik .docx jako kolejny wariant wybranego rodzaju dokumentu."""
    formularz_danych = await request.form()
    kategoria = str(formularz_danych.get("kategoria") or "")
    przeslany = formularz_danych.get("plik")

    # UploadFile bierzemy ze Starlette, nie z FastAPI: `request.form()` tworzy obiekty
    # klasy nadrzędnej, więc `isinstance(..., fastapi.UploadFile)` jest zawsze fałszem
    # i wgrany plik znika bez śladu (kosztowało to już raz działające scalanie).
    if not isinstance(przeslany, UploadFile) or not przeslany.filename:
        return RedirectResponse(
            "/ustawienia?blad=" + quote("Nie wybrano pliku."), status_code=303)

    try:
        wariant, ostrzezenia = warianty.dodaj(kategoria, przeslany.filename, przeslany.file)
    except warianty.BladWariantu as blad:
        return RedirectResponse("/ustawienia?blad=" + quote(str(blad)), status_code=303)
    except Exception as blad:
        zapisz_blad(request, blad)
        return RedirectResponse(
            "/ustawienia?blad=" + quote("Nie udało się wgrać tego pliku."), status_code=303)

    komunikat = f"Dodano formatkę „{wariant['nazwa']}”. Wybierzesz ją na dole formularza."
    if ostrzezenia:
        return RedirectResponse("/ustawienia?blad=" + quote(" ".join(ostrzezenia)),
                                status_code=303)
    return RedirectResponse("/ustawienia?komunikat=" + quote(komunikat), status_code=303)


@app.post("/ustawienia/formatki/usun")
async def usun_formatke(request: Request):
    """Kasuje plik formatki. Operaty nią zrobione zostają nietknięte."""
    formularz_danych = await request.form()
    identyfikator = str(formularz_danych.get("wariant") or "")
    if warianty.usun(identyfikator):
        return RedirectResponse(
            "/ustawienia?komunikat=" + quote(
                "Formatka usunięta. Gotowe operaty zostają bez zmian — kasujemy tylko "
                "wzór na przyszłość."), status_code=303)
    return RedirectResponse("/ustawienia?blad=" + quote("Nie ma już takiej formatki."),
                            status_code=303)


@app.post("/tekst/oczysc")
async def tekst_oczysc(request: Request):
    """Czyści wklejony fragment HTML — woła to edytor w przeglądarce przy każdym wklejeniu.

    Edytor mógłby czyścić sam, ale wtedy lista dozwolonych znaczników istniałaby dwa razy
    (raz w JS, raz tutaj) i po pierwszej zmianie zaczęłaby się rozjeżdżać. Tak zostaje
    jedna, ta sprawdzona testami; program chodzi na `127.0.0.1`, więc to jest kilka
    milisekund. Gdy zapytanie padnie, edytor wkleja czysty tekst — patrz `formularz.html`.
    """
    dane = await request.json()
    return JSONResponse({"html": tekst.oczysc(str(dane.get("html") or ""))})


# --- TERYT: listy do pól kaskadowych i pobieranie danych ---------------------

@app.get("/teryt/lista")
def teryt_lista(poziom: str, rodzic: str | None = None):
    """Zasila listy rozwijane w formularzu. Zwraca JSON, bo woła to JavaScript."""
    if poziom not in ("wojewodztwo", "powiat", "gmina"):
        return JSONResponse({"pozycje": [], "blad": "Nieznany poziom podziału."},
                            status_code=400)
    return JSONResponse({"pozycje": teryt.potomkowie(rodzic or None, poziom)})


@app.get("/teryt/dzialka")
def teryt_dzialka(obreb: str, numery: str):
    """Czy ULDK zna te działki. `numery` bywa listą: „123/4, 123/5”.

    Podpowiedź, nigdy blokada — dlatego stan „nieznane” (ULDK milczy) jest osobny
    od „brak” i nie może wyglądać jak błąd numeru.
    """
    wyniki = []
    for numer in [n.strip() for n in numery.replace(";", ",").split(",") if n.strip()][:10]:
        wyniki.append({"numer": numer, **teryt.sprawdz_dzialke(obreb, numer)})
    return JSONResponse({"wyniki": wyniki})


@app.get("/teryt/obreby")
def teryt_obreby(gmina: str):
    """Obręby jednostki ewidencyjnej — z bazy albo, przy pierwszym razie, z GUGiK-u."""
    try:
        return JSONResponse({"pozycje": teryt.obreby(gmina)})
    except teryt.BladPobierania as blad:
        return JSONResponse({"pozycje": [], "blad": str(blad)})


@app.post("/teryt/aktualizuj")
def teryt_aktualizuj(request: Request):
    try:
        ile, stan_na = teryt.aktualizuj_jednostki()
        komunikat = (f"Pobrano listę jednostek TERYT: {ile} pozycji "
                     f"(rejestr GUS na dzień {stan_na}).")
    except teryt.BladPobierania as blad:
        return RedirectResponse(f"/ustawienia?blad={quote(str(blad))}", status_code=303)
    except Exception as blad:
        zapisz_blad(request, blad)
        return RedirectResponse(
            "/ustawienia?blad=" + quote("Nie udało się pobrać listy TERYT. "
                                        "Szczegóły zapisały się w dane\\bledy.log."),
            status_code=303)
    return RedirectResponse(f"/ustawienia?komunikat={quote(komunikat)}", status_code=303)


@app.post("/inspektoraty/aktualizuj")
def inspektoraty_aktualizuj(request: Request):
    """Startuje pobieranie listy inspektoratów nadzoru budowlanego — 47 MB, więc w tle."""
    ruszylo = inspektoraty.uruchom_aktualizacje(lambda blad: zapisz_blad(request, blad))
    return JSONResponse({"ruszylo": ruszylo, "postep": inspektoraty.postep()})


@app.get("/inspektoraty/postep")
def inspektoraty_postep():
    return JSONResponse(inspektoraty.postep())


@app.post("/inspektoraty/przerwij")
def inspektoraty_przerwij():
    inspektoraty.przerwij()
    return JSONResponse({"postep": inspektoraty.postep()})


@app.post("/teryt/obreby-wszystkie")
def teryt_obreby_wszystkie(od_nowa: bool = False):
    """Startuje pobieranie obrębów dla całej Polski — trwa kilka minut, więc w tle."""
    return JSONResponse({"ruszylo": teryt.uruchom_pobieranie_obrebow(od_nowa),
                         "postep": teryt.postep()})


@app.get("/teryt/postep")
def teryt_postep():
    return JSONResponse(teryt.postep())


@app.post("/teryt/przerwij")
def teryt_przerwij():
    teryt.przerwij_pobieranie()
    return JSONResponse({"postep": teryt.postep()})


@app.post("/teryt/zapomnij-obreby")
def teryt_zapomnij_obreby():
    """Kasuje zapamiętane obręby — pobiorą się na nowo przy następnym wyborze gminy."""
    with db.polacz() as con:
        con.execute("DELETE FROM teryt_obreby")
    return RedirectResponse(
        "/ustawienia?komunikat=" + quote("Zapamiętane obręby wyczyszczone — pobiorą się "
                                         "na nowo, gdy wybierzesz gminę."),
        status_code=303)


@app.get("/pomoc", response_class=HTMLResponse)
def pomoc(request: Request):
    return _widok(request, "pomoc.html")


@app.get("/pomoc/historia", response_class=HTMLResponse)
def historia_wersji(request: Request):
    return _widok(request, "historia.html", wpisy=zmiany.wpisy())
