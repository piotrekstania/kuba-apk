"""Katalog operatu: nazwy, zawartość, kolejność sklejania."""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

import pytest

from app import operaty


def test_ukosnik_w_numerze_staje_sie_kropka():
    """Numer '001/2026' czyta ośrodek, katalog '001.2026' przyjmuje Windows."""
    assert operaty.nazwa_katalogu("001/2026") == "001.2026"
    assert operaty.nazwa_katalogu("12/2026") == "12.2026"


def test_nazwa_bezpieczna_zostawia_polskie_znaki():
    """Nazwa scalonego PDF-a ma być dokładnie numerem roboty — z ogonkami włącznie."""
    nazwa, podmieniono = operaty.nazwa_bezpieczna("P.1234.2026 Sułkowice")
    assert nazwa == "P.1234.2026 Sułkowice"
    assert podmieniono is False


def test_nazwa_bezpieczna_melduje_podmiane_znakow():
    nazwa, podmieniono = operaty.nazwa_bezpieczna("GK/6640:1")
    assert nazwa == "GK-6640-1"
    assert podmieniono is True


def test_nazwa_bezpieczna_ucina_kropke_na_koncu():
    """Windows nie przyjmie katalogu kończącego się kropką."""
    assert operaty.nazwa_bezpieczna("operat.")[0] == "operat"
    assert operaty.nazwa_bezpieczna("")[0] == "operat"


def test_nazwa_dokumentu_obcina_koncowke_wzor():
    assert operaty.nazwa_dokumentu("spis_tresci_wzor") == "spis_tresci.docx"
    assert operaty.nazwa_dokumentu("sprawozdanie_techniczne_wzor") == \
        "sprawozdanie_techniczne.docx"
    assert operaty.nazwa_dokumentu("cos_innego") == "cos_innego.docx"


def test_zalozenie_katalogu_zostawia_opis_i_znacznik(srodowisko):
    katalog, ostrzezenia = operaty.zaloz("001/2026", "GK.6640.1.2026", "spis_tresci_wzor",
                                         {"nr_roboty": "GK.6640.1.2026"})
    assert katalog.name == "001.2026"
    assert ostrzezenia == []
    opis = json.loads((katalog / "operat.json").read_text(encoding="utf-8"))
    assert opis["nr_operatu"] == "001/2026"
    znacznik = katalog / "GK.6640.1.2026"
    assert znacznik.is_file() and znacznik.stat().st_size == 0


def test_zmiana_numeru_roboty_sprzata_stary_znacznik(srodowisko):
    """Przy poprawianiu operatu w katalogu nie mogą leżeć dwa numery naraz."""
    katalog, _ = operaty.zaloz("001/2026", "GK.1.2026", "spis_tresci_wzor", {})
    operaty.zaloz("001/2026", "GK.2.2026", "spis_tresci_wzor", {},
                  poprzedni_numer_roboty="GK.1.2026")
    assert not (katalog / "GK.1.2026").exists()
    assert (katalog / "GK.2.2026").exists()


def test_zakazane_znaki_w_numerze_roboty_daja_ostrzezenie(srodowisko):
    """Przepisy każą nazwać PDF numerem KERG — gdy się nie da, brat ma o tym wiedzieć."""
    _, ostrzezenia = operaty.zaloz("001/2026", "GK/6640/1", "spis_tresci_wzor", {})
    assert len(ostrzezenia) == 1
    assert "GK-6640-1" in ostrzezenia[0]


def test_lista_plikow_do_sklejenia(srodowisko):
    katalog, _ = operaty.zaloz("001/2026", "GK.1.2026", "spis_tresci_wzor", {})
    (katalog / "spis_tresci.docx").write_bytes(b"x")
    (katalog / "sprawozdanie.docx").write_bytes(b"x")
    (katalog / "mapa.pdf").write_bytes(b"x")
    (katalog / "notatka.txt").write_bytes(b"x")          # nie do sklejenia
    (katalog / "~$spis_tresci.docx").write_bytes(b"x")   # plik tymczasowy Worda
    (katalog / operaty.nazwa_wyniku(katalog)).write_bytes(b"x")   # poprzedni wynik

    nazwy = [p.name for p in operaty.pliki(katalog)]
    assert nazwy[0] == "spis_tresci.docx"               # spis treści zawsze pierwszy
    assert set(nazwy) == {"spis_tresci.docx", "sprawozdanie.docx", "mapa.pdf"}
    assert "operat.json" not in nazwy
    assert "GK.1.2026" not in nazwy                     # znacznik bez rozszerzenia


def test_wynik_sklejania_nazywa_sie_numerem_roboty(srodowisko):
    katalog, _ = operaty.zaloz("001/2026", "P.1234.2026.123", "spis_tresci_wzor", {})
    assert operaty.nazwa_wyniku(katalog) == "P.1234.2026.123.pdf"


def test_katalog_po_nazwie_nie_wypuszcza_poza_wyniki(srodowisko):
    """Nazwa z adresu URL nie może wyprowadzić poza `wyniki/`."""
    operaty.zaloz("001/2026", "GK.1.2026", "spis_tresci_wzor", {})
    assert operaty.katalog_po_nazwie("001.2026") is not None
    assert operaty.katalog_po_nazwie("../..") is None
    assert operaty.katalog_po_nazwie("../../etc") is None
    assert operaty.katalog_po_nazwie("nie_ma_takiego") is None


def test_lista_operatow_od_najnowszego(srodowisko):
    operaty.zaloz("001/2026", "GK.1.2026", "spis_tresci_wzor", {})
    operaty.zaloz("002/2026", "GK.2.2026", "spis_tresci_wzor", {})
    # Daty wpisujemy ręcznie: `utworzono` ma dokładność do sekundy, więc dwa operaty
    # założone w tej samej sekundzie mają identyczny klucz sortowania i o kolejności
    # decyduje przypadek (kolejność z `iterdir`). Na dysku brata to bez znaczenia —
    # w teście dawało wynik zależny od maszyny.
    for nazwa, kiedy in (("001.2026", "2026-07-31T09:00:00"),
                         ("002.2026", "2026-08-01T09:00:00")):
        plik = srodowisko.wyniki / nazwa / "operat.json"
        plik.write_text(json.dumps({**json.loads(plik.read_text(encoding="utf-8")),
                                    "utworzono": kiedy}, ensure_ascii=False),
                        encoding="utf-8")
    # katalog bez operat.json nie jest operatem
    (srodowisko.wyniki / "przypadkowy_folder").mkdir()

    lista = operaty.lista()
    assert [o["nr_operatu"] for o in lista] == ["002/2026", "001/2026"]
    assert all("przypadkowy" not in o["katalog"] for o in lista)


def test_podglad_pdf_leży_poza_katalogiem_operatu(srodowisko, bez_konwertera):
    """Inaczej przy następnym sklejaniu ten sam dokument policzyłby się dwa razy."""
    katalog, _ = operaty.zaloz("001/2026", "GK.1.2026", "spis_tresci_wzor", {})
    dokument = katalog / "spis_tresci.docx"
    dokument.write_bytes(b"x")

    wynik = operaty.jako_pdf(dokument)
    assert wynik.exists()
    assert katalog not in wynik.parents
    assert [p.name for p in operaty.pliki(katalog)] == ["spis_tresci.docx"]


def test_pdf_nie_jest_konwertowany_ponownie(srodowisko, bez_konwertera):
    katalog, _ = operaty.zaloz("001/2026", "GK.1.2026", "spis_tresci_wzor", {})
    mapa = katalog / "mapa.pdf"
    mapa.write_bytes(b"%PDF-1.4\n")
    assert operaty.jako_pdf(mapa) == mapa



@pytest.mark.skipif(sys.platform != "win32", reason="wysuwanie okna dotyczy tylko Windowsa")
def test_otwarcie_katalogu_przezywa_awarie_wysuwania_okna(srodowisko, monkeypatch):
    """Wysuwanie okna na wierzch nie może przewrócić samego otwierania katalogu.

    Gdyby `SetForegroundWindow` albo brak pywin32 wywalił wyjątek, brat straciłby
    działającą funkcję w zamian za kosmetykę.
    """
    otwarte = []
    monkeypatch.setattr(operaty.os, "startfile", otwarte.append, raising=False)
    monkeypatch.setattr(operaty, "_na_pierwszy_plan",
                        lambda _: (_ for _ in ()).throw(RuntimeError("brak pywin32")))

    katalog, _ = operaty.zaloz("001/2026", "GK.1.2026", "spis_tresci_wzor", {})
    operaty.otworz_w_systemie(katalog)

    assert otwarte == [katalog]


# --- zapamiętany układ kafelków ---------------------------------------------

def test_zapamietany_uklad_wraca_przy_nastepnym_skladaniu(srodowisko):
    katalog, _ = operaty.zaloz("001/2026", "GK.1.2026", "spis_tresci_wzor", {})
    for nazwa in ("spis_tresci.docx", "mapa.pdf", "szkic.pdf"):
        (katalog / nazwa).write_bytes(b"x")

    operaty.zapisz_uklad(katalog, ["mapa.pdf", "spis_tresci.docx", "szkic.pdf"],
                         {"mapa.pdf": 90})

    ulozone = operaty.pliki_ulozone(katalog)
    assert [p.name for p, _ in ulozone] == ["mapa.pdf", "spis_tresci.docx", "szkic.pdf"]
    assert dict((p.name, kat) for p, kat in ulozone)["mapa.pdf"] == 90


def test_nowy_plik_ladnie_na_koncu_a_nie_w_srodku(srodowisko):
    """Brat dokłada skany Eksploratorem — nie mogą rozbijać ustawionej kolejności."""
    katalog, _ = operaty.zaloz("001/2026", "GK.1.2026", "spis_tresci_wzor", {})
    for nazwa in ("spis_tresci.docx", "mapa.pdf"):
        (katalog / nazwa).write_bytes(b"x")
    operaty.zapisz_uklad(katalog, ["mapa.pdf", "spis_tresci.docx"], {})

    (katalog / "aaa_dolozony_pozniej.pdf").write_bytes(b"x")   # alfabetycznie pierwszy

    assert [p.name for p, _ in operaty.pliki_ulozone(katalog)] == [
        "mapa.pdf", "spis_tresci.docx", "aaa_dolozony_pozniej.pdf"]


def test_znikniety_plik_nie_psuje_ukladu(srodowisko):
    katalog, _ = operaty.zaloz("001/2026", "GK.1.2026", "spis_tresci_wzor", {})
    (katalog / "spis_tresci.docx").write_bytes(b"x")
    operaty.zapisz_uklad(katalog, ["mapa.pdf", "spis_tresci.docx"], {"mapa.pdf": 180})

    assert [p.name for p, _ in operaty.pliki_ulozone(katalog)] == ["spis_tresci.docx"]


def test_poprawienie_operatu_nie_kasuje_ukladu(srodowisko):
    """`zaloz()` przepisuje operat.json od nowa — układ ustawiony myszą ma to przeżyć."""
    katalog, _ = operaty.zaloz("001/2026", "GK.1.2026", "spis_tresci_wzor", {})
    (katalog / "spis_tresci.docx").write_bytes(b"x")
    (katalog / "mapa.pdf").write_bytes(b"x")
    operaty.zapisz_uklad(katalog, ["mapa.pdf", "spis_tresci.docx"], {"mapa.pdf": 270})

    operaty.zaloz("001/2026", "GK.1.2026", "spis_tresci_wzor", {"uwagi": "poprawione"})

    assert [p.name for p, _ in operaty.pliki_ulozone(katalog)] == [
        "mapa.pdf", "spis_tresci.docx"]
    assert operaty.uklad(katalog)["obroty"] == {"mapa.pdf": 270}


# Zapisy „Złóż PDF” (pierwsze w parze) i zapisy z „Zapisz” albo opisu operatu (drugie),
# z tym, co każdy zostawia w `operat.json`.
SKLADANIE = {
    "uklad": (lambda k: operaty.zapisz_uklad(k, ["mapa.pdf"], {"mapa.pdf": 90}),
              lambda d: d["uklad"]["obroty"] == {"mapa.pdf": 90}),
    "osobny_pdf": (lambda k: operaty.zapamietaj_osobny(k, "oswiadczenie_PINB.pdf", "abc",
                                                       "odc"),
                   lambda d: d[operaty.OSOBNE_PDF] == {
                       "oswiadczenie_PINB.pdf": {"skrot": "abc", "odcisk": "odc"}}),
}
ZAPISZ = {
    "zaloz": (lambda k: operaty.zaloz("001/2026", "GK.1.2026", "spis_tresci_wzor",
                                      {"uwagi": "poprawione"}),
              lambda d: d["dane"] == {"uwagi": "poprawione"}),
    "ustaw_numer": (lambda k: operaty.ustaw_numer(k, "002/2026", "nr_operatu"),
                    lambda d: d["nr_operatu"] == "002/2026"),
    "notatka": (lambda k: operaty.zapisz_notatke(k, "czeka na mapę"),
                lambda d: d["notatka"] == "czeka na mapę"),
    "wpis": (lambda k: operaty.oznacz_wpis(k, 7), lambda d: d["wpis"] == 7),
}


@pytest.mark.parametrize("czeka", ["skladanie", "popraw"])
@pytest.mark.parametrize("skladanie, zapis", [
    ("uklad", "zaloz"), ("osobny_pdf", "zaloz"), ("uklad", "ustaw_numer"),
    ("osobny_pdf", "notatka"), ("uklad", "wpis")])
def test_skladanie_w_trakcie_poprawiania_nie_cofa_opisu_operatu(srodowisko, monkeypatch,
                                                               skladanie, zapis, czeka):
    """„Złóż PDF” zapisuje w `operat.json` układ kafelków i skrót PDF-a pisma, a „Popraw”
    z drugiej karty przepisuje ten plik w tym samym czasie (`zaloz`, nowy numer, numer
    wpisu), tak jak opis operatu. Każdy czyta plik, zmienia go i zapisuje w całości — bez
    blokady zapis, który skończył się później, kasował zmianę drugiego. Z blokadą drugi
    zapis czeka na pierwszy i oba zostają.

    W obie strony (`czeka`): jeden przeczytał i stoi przed zapisem, drugi w tym czasie
    zapisuje w całości. Sama blokada odczytu (`opis`) tego nie załatwia — ona tylko
    każe odczytowi czekać na trwający zapis, a między odczytem a zapisem bez blokady
    zapisu drugi zdąży swoje."""
    katalog, _ = operaty.zaloz("001/2026", "GK.1.2026", "spis_tresci_wzor", {"uwagi": "stare"})
    prawdziwy = operaty.opis
    przeczytal, dalej = threading.Event(), threading.Event()

    def opis(sciezka):
        dane = prawdziwy(sciezka)
        if threading.current_thread().name == czeka and not przeczytal.is_set():
            przeczytal.set()                   # przeczytało i zaraz zapisze
            dalej.wait(5)
        return dane

    monkeypatch.setattr(operaty, "opis", opis)
    (zloz_zapis, zlozone), (popraw_zapis, poprawione) = SKLADANIE[skladanie], ZAPISZ[zapis]
    watki = {"skladanie": threading.Thread(target=zloz_zapis, args=(katalog,), name="skladanie"),
             "popraw": threading.Thread(target=popraw_zapis, args=(katalog,), name="popraw")}
    pierwszy = watki[czeka]
    drugi = watki["popraw" if czeka == "skladanie" else "skladanie"]
    pierwszy.start()
    try:
        assert przeczytal.wait(5)
        drugi.start()
        drugi.join(0.5)                # bez blokady drugi zapis kończy się tutaj
    finally:
        dalej.set()
        pierwszy.join(5)
        drugi.join(5)

    dane = prawdziwy(katalog)
    assert poprawione(dane)
    assert zlozone(dane)


def _zapis_obcina_i_czeka(monkeypatch, watek: str):
    """`Path.write_text` jak w bibliotece — `open(..., "w")` obcina plik od razu, potem
    `write` — tylko z przerwą między jednym a drugim, w wątku o tej nazwie."""
    prawdziwy = Path.write_text
    obcieto, dalej = threading.Event(), threading.Event()

    def zapis(sciezka, dane, encoding=None, errors=None, newline=None):
        if sciezka.name == operaty.PLIK_OPISU and threading.current_thread().name == watek:
            with open(sciezka, "w", encoding=encoding, errors=errors, newline=newline) as plik:
                obcieto.set()
                dalej.wait(5)
                return plik.write(dane)
        return prawdziwy(sciezka, dane, encoding=encoding, errors=errors, newline=newline)

    monkeypatch.setattr(Path, "write_text", zapis)
    return obcieto, dalej


def test_odczyt_opisu_czeka_na_trwajacy_zapis(srodowisko, monkeypatch):
    """Zapis `operat.json` obcina plik, zanim go zapisze, a odczyt w tej chwili dawał
    pusty opis — z którego potem liczyło się, który złożony PDF jest „stary” i czy PDF
    pisma jest nasz. Odczyt czeka na koniec zapisu."""
    katalog, _ = operaty.zaloz("001/2026", "GK.1.2026", "spis_tresci_wzor", {"uwagi": "x"})
    obcieto, dalej = _zapis_obcina_i_czeka(monkeypatch, "zapis")
    zapis = threading.Thread(target=operaty.zapisz_notatke, args=(katalog, "czeka na mapę"),
                             name="zapis")
    wynik: dict = {}
    czytanie = threading.Thread(target=lambda: wynik.update(opis=operaty.opis(katalog)))
    zapis.start()
    try:
        assert obcieto.wait(5)
        czytanie.start()
        czytanie.join(0.3)
        assert czytanie.is_alive(), wynik          # czeka, zamiast czytać obcięty plik
    finally:
        dalej.set()
        zapis.join(5)
        czytanie.join(5)

    assert wynik["opis"]["nr_roboty"] == "GK.1.2026"
    assert wynik["opis"]["notatka"] == "czeka na mapę"


def test_poprawka_bez_zmiany_numeru_nie_kasuje_zlozonego_operatu_w_trakcie_skladania(
        srodowisko, monkeypatch):
    """„Złóż PDF” w jednej karcie zapisuje układ kafelków, a „Popraw” w drugiej, bez zmiany
    numeru roboty, woła `usun_stary_wynik`. Z obciętego `operat.json` wychodził pusty numer
    roboty, więc bieżący złożony operat — np. wersja wysłana do ośrodka — uchodził za
    „stary” i znikał, a brat czytał, że numer roboty się zmienił."""
    katalog, _ = operaty.zaloz("001/2026", "GK.1.2026", "spis_tresci_wzor", {"uwagi": "x"})
    zlozony = katalog / "GK.1.2026.pdf"
    zlozony.write_bytes(b"%PDF-1.4 wersja wyslana do osrodka")
    obcieto, dalej = _zapis_obcina_i_czeka(monkeypatch, "skladanie")
    zloz = threading.Thread(target=operaty.zapisz_uklad,
                            args=(katalog, ["spis_tresci.docx"], {}), name="skladanie")
    komunikaty: dict = {}
    popraw = threading.Thread(target=lambda: komunikaty.update(
        k=operaty.usun_stary_wynik(katalog, "GK.1.2026")))          # numer bez zmian
    zloz.start()
    try:
        assert obcieto.wait(5)
        popraw.start()
        popraw.join(0.3)
    finally:
        dalej.set()
        zloz.join(5)
        popraw.join(5)

    assert zlozony.is_file(), komunikaty
    assert komunikaty == {"k": []}


def test_obroty_zerowe_nie_smieca_w_pliku(srodowisko):
    katalog, _ = operaty.zaloz("001/2026", "GK.1.2026", "spis_tresci_wzor", {})
    operaty.zapisz_uklad(katalog, ["a.pdf", "b.pdf"], {"a.pdf": 0, "b.pdf": 360})
    assert operaty.uklad(katalog)["obroty"] == {}


# --- podglądy po operatach, których już nie ma -------------------------------

def test_podglady_znikaja_gdy_operat_przeniesiony_do_archiwum(srodowisko, bez_konwertera):
    """Brat archiwizuje operaty Eksploratorem — program się o tym nie dowiaduje.

    Podglądy zostawały wtedy na zawsze: `dane/podglad/` rósł mimo znikających operatów.
    Kasowanie przyciskiem w programie sprzątało po sobie, ale on tego przycisku
    do archiwizacji nie używa.
    """
    import shutil

    katalog, _ = operaty.zaloz("001/2026", "GK.1.2026", "spis_tresci_wzor", {})
    (katalog / "spis_tresci.docx").write_bytes(b"x")
    operaty.jako_pdf(katalog / "spis_tresci.docx")
    podglad = operaty.PODGLADY / katalog.name
    assert podglad.is_dir(), "podgląd w ogóle nie powstał — test sprawdza co innego"

    shutil.rmtree(katalog)                       # „przeniósł do archiwum”

    assert operaty.sprzataj_podglady() == 1
    assert not podglad.exists()


def test_sprzatanie_nie_rusza_podgladow_zywych_operatow(srodowisko, bez_konwertera):
    katalog, _ = operaty.zaloz("001/2026", "GK.1.2026", "spis_tresci_wzor", {})
    (katalog / "spis_tresci.docx").write_bytes(b"x")
    operaty.jako_pdf(katalog / "spis_tresci.docx")

    assert operaty.sprzataj_podglady() == 0
    assert (operaty.PODGLADY / katalog.name).is_dir()


def test_usuniecie_operatu_bez_katalogu_tez_kasuje_podglady(klient):
    """Operat skasowany z historii, gdy jego folder już wcześniej zniknął z dysku."""
    import shutil

    from app import db

    katalog, _ = operaty.zaloz("001/2026", "GK.1.2026", "spis_tresci_wzor", {})
    (operaty.PODGLADY / katalog.name).mkdir(parents=True)
    (operaty.PODGLADY / katalog.name / "spis_tresci.pdf").write_bytes(b"%PDF-1.4\n")
    identyfikator = db.zapisz_dokument("spis_tresci_wzor", "GK.1.2026",
                                       f"{katalog.name}/spis_tresci.docx", {},
                                       katalog.name, "001/2026")
    shutil.rmtree(katalog)                       # folder już przeniesiony do archiwum

    klient.post(f"/dokument/{identyfikator}/usun", follow_redirects=False)

    assert not (operaty.PODGLADY / "001.2026").exists()


# --- zapis dokumentu, który trzyma nasz własny podgląd -------------------------
#
# Word robiący podgląd w tle otwiera dokument „tylko do odczytu”, ale **bez prawa
# zapisu dla innych** (sprawdzone na prawdziwym Wordzie: `Documents.Open(ReadOnly=True)`
# i zapis python-docx w tym czasie → `PermissionError`). Szybkie „Popraw” → „Zapisz”
# dostawało wtedy „zamknij Worda”, choć brat żadnego nie miał otwartego.

class _DokumentBlokowany:
    """Dokument, którego zapis odmawia, dopóki `trzymany` jest ustawione."""

    def __init__(self, trzymany):
        self.trzymany = trzymany
        self.proby = 0

    def save(self, sciezka):
        self.proby += 1
        if self.trzymany.is_set():
            raise PermissionError(13, "Proces nie może uzyskać dostępu do pliku", str(sciezka))
        with open(sciezka, "wb") as plik:
            plik.write(b"docx")


def _podglad_trzyma(trzymany, sekund: float):
    """Wątek podglądu: trzyma blokadę podglądów i plik, potem puszcza oba. Zwraca wątek
    — test ma go dołączyć, bo blokada przeżywająca test zawiesza następny."""
    import threading
    import time

    zajete = threading.Event()

    def podglad():
        with operaty._BLOKADA_PODGLADU:
            zajete.set()
            time.sleep(sekund)
            trzymany.clear()

    watek = threading.Thread(target=podglad, daemon=True)
    watek.start()
    assert zajete.wait(2)
    return watek


def test_zapis_pliku_trzymanego_przez_nasz_podglad_czeka_na_koniec_podgladu(tmp_path):
    import threading

    trzymany = threading.Event()
    trzymany.set()
    watek = _podglad_trzyma(trzymany, 0.3)
    dokument = _DokumentBlokowany(trzymany)

    try:
        operaty.zapisz_dokument(dokument, tmp_path / "spis_tresci.docx")
    finally:
        watek.join(3)

    assert (tmp_path / "spis_tresci.docx").read_bytes() == b"docx"
    assert dokument.proby == 2


def test_plik_otwarty_przez_brata_od_razu_konczy_sie_bledem(tmp_path):
    """Bez podglądu w toku odmowa to naprawdę jego Word — bez czekania i bez zmiany
    komunikatu („zamknij go i kliknij Zapisz jeszcze raz”)."""
    import threading
    import time

    trzymany = threading.Event()
    trzymany.set()
    start = time.monotonic()

    with pytest.raises(PermissionError) as blad:
        operaty.zapisz_dokument(_DokumentBlokowany(trzymany), tmp_path / "spis_tresci.docx")

    assert not isinstance(blad.value, operaty.PlikWPodgladzie)
    assert time.monotonic() - start < 1


def test_podglad_na_zawieszonym_wordzie_nie_trzyma_zapisu_bez_konca(tmp_path, monkeypatch):
    """Word, który stanął przy podglądzie, trzyma plik do limitu strażnika (minuty).
    Zapis nie czeka tyle — kończy się własnym komunikatem, a nie „zamknij Worda”."""
    import threading
    import time

    monkeypatch.setattr(operaty, "CZEKAJ_NA_PODGLAD", 0.2)
    trzymany = threading.Event()
    trzymany.set()
    watek = _podglad_trzyma(trzymany, 1.5)
    start = time.monotonic()

    try:
        with pytest.raises(operaty.PlikWPodgladzie):
            operaty.zapisz_dokument(_DokumentBlokowany(trzymany), tmp_path / "spis_tresci.docx")
        czas = time.monotonic() - start
    finally:
        watek.join(3)

    assert czas < 1


def test_sprzatanie_i_zmiana_numeru_nie_czekaja_bez_konca_na_podglad(srodowisko, monkeypatch):
    """Podgląd na zawieszonym Wordzie trzyma blokadę minutami — a sprzątanie odznaczonych
    dokumentów i zmiana numeru czekały na nią bez limitu, pod blokadą zapisów, więc stało
    też każde następne „Zapisz”. Po limicie: plik zostaje (wołający o nim mówi), a zmiana
    numeru kończy się tym samym „nic nie zostało zmienione” co przy pliku w Wordzie."""
    import threading
    import time

    monkeypatch.setattr(operaty, "CZEKAJ_NA_PODGLAD", 0.2)
    katalog, _ = operaty.zaloz("001/2026", "GK.1", "spis_tresci_wzor", {})
    (katalog / "sprawozdanie.docx").write_bytes(b"docx")
    trzymany = threading.Event()
    trzymany.set()
    watek = _podglad_trzyma(trzymany, 1.5)
    try:
        start = time.monotonic()
        zostawione = operaty.usun_dokumenty_programu(katalog, {"sprawozdanie.docx", "brak.docx"})
        with pytest.raises(OSError):
            operaty.przenies(katalog, "005.2026")
        czas = time.monotonic() - start
    finally:
        watek.join(3)

    assert zostawione == ["sprawozdanie.docx"]
    assert (katalog / "sprawozdanie.docx").exists() and katalog.exists()
    assert not (operaty.WYNIKI / "005.2026").exists()
    assert czas < 1.2
