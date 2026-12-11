"""Konwersja DOCX -> PDF i łączenie plików PDF.

Kolejność wyboru konwertera:
1. Microsoft Word przez COM — jeśli jest zainstalowany, wygląd 1:1 z dokumentem.
2. LibreOffice w trybie --headless — zapas na komputery bez Worda.

Word sterujemy sami (pywin32), a nie biblioteką docx2pdf, z dwóch powodów:
* docx2pdf woła `Dispatch` bez `CoInitialize()`, a trasy FastAPI wykonują się
  w wątkach roboczych — tam COM nie jest zainicjowany i konwersja pada;
* `ExportAsFixedFormat` daje kontrolę nad jakością PDF-a i zakładkami.
"""
from __future__ import annotations

import csv
import gc
import io
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

from pypdf import PdfReader, PdfWriter

from .config import BAZA, DANE

# Osobny profil LibreOffice — dzięki temu konwersja działa również wtedy,
# gdy użytkownik ma otwarty zwykły LibreOffice.
KATALOG_ROBOCZY = DANE / "konwersja"
KATALOG_ROBOCZY.mkdir(parents=True, exist_ok=True)
PROFIL_LIBREOFFICE = (KATALOG_ROBOCZY / "profil").as_uri()

KANDYDACI_LIBREOFFICE = [
    # 1. wersja przenośna dołożona obok programu — nic nie trzeba instalować
    str(BAZA / "libreoffice" / "program" / "soffice.exe"),
    str(BAZA / "libreoffice" / "App" / "libreoffice" / "program" / "soffice.exe"),
    str(BAZA / "LibreOfficePortable" / "App" / "libreoffice" / "program" / "soffice.exe"),
    str(BAZA / "libreoffice" / "program" / "soffice"),
    # 2. zwykła instalacja w systemie
    "soffice", "libreoffice",
    r"C:\Program Files\LibreOffice\program\soffice.exe",
    r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    "/usr/bin/soffice", "/snap/bin/libreoffice",
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
]

# Konwersje puszczamy pojedynczo, **niezależnie od konwertera**. Word to jedna aplikacja
# na komputerze i dwie równoległe konwersje potrafią sobie zamknąć instancję, a dwa
# LibreOffice'y dzielące ten sam profil blokują się nawzajem. Sprawdzone: strona składania
# pobiera miniatury równolegle i potrafiła zawiesić obie konwersje naraz.
_BLOKADA_KONWERSJI = threading.Lock()

# stałe Worda (nie importujemy makr Office, żeby nie wymagać cache'u typów)
_WD_FORMAT_PDF = 17               # wdExportFormatPDF
_WD_JAKOSC_DRUK = 0               # wdExportOptimizeForPrint
_WD_CALY_DOKUMENT = 0             # wdExportAllDocument
_WD_TRESC_DOKUMENTU = 0           # wdExportDocumentContent
_WD_ZAKLADKI_NAGLOWKI = 1         # wdExportCreateHeadingBookmarks
_WD_NIE_ZAPISUJ = 0               # wdDoNotSaveChanges

# Tyle może trwać jeden krok konwersji Wordem (start Worda razem z pierwszym dokumentem,
# potem każdy kolejny dokument, na końcu zamknięcie). Zwykle to półtorej sekundy, więc
# limit jest z ogromnym zapasem — ma łapać wyłącznie Worda, który stanął na oknie,
# którego nikt nie widzi.
LIMIT_WORDA = 180

# Start Worda, który **padł** po tylu sekundach, to nie zwykły błąd, tylko zawieszenie:
# DCOM przestaje czekać na serwer po ok. dwóch minutach — krócej niż `LIMIT_WORDA` —
# i zostawia uruchomiony, wiszący na oknie `WINWORD.EXE`. Zwykły start trwa kilka sekund,
# a błąd natychmiastowy (Word niezainstalowany, zepsuta rejestracja) nie jest powodem,
# żeby cokolwiek zamykać: nowy proces na liście mógł właśnie otworzyć brat.
START_PODEJRZANY = 30

# Nasz Word powstaje w chwili `DispatchEx`. Proces Worda utworzony wyraźnie później to
# nie nasz — najpewniej brat właśnie otworzył swojego (patrz `_Straznik._ustal_nasz`).
OKNO_STARTU = 15

# Okno, na którym stanął Word (aktywacja Office), zwykle pokazuje się przy każdym starcie.
# Po zawieszeniu robota w tle — podglądy po „Zapisz” i miniatury na stronie składania —
# przez tyle sekund Worda nie uruchamia: każda miniatura czekałaby pełny limit, a za nimi
# „Złóż PDF”. Składanie, o które brat prosi wprost, próbuje zawsze, a udana konwersja
# pamięć zawieszenia kasuje.
PRZERWA_PO_ZAWIESZENIU = 600
_zawieszony_o: float | None = None       # time.monotonic() ostatniego zawieszenia


def word_niedawno_stanal() -> bool:
    return (_zawieszony_o is not None
            and time.monotonic() - _zawieszony_o < PRZERWA_PO_ZAWIESZENIU)


class BrakKonwertera(RuntimeError):
    pass


class WordZawieszony(BrakKonwertera):
    """Word nie skończył w `LIMIT_WORDA` i strażnik zamknął naszą instancję."""


class BladPliku(RuntimeError):
    """Plik, którego nie da się przeczytać jako PDF — uszkodzony albo zabezpieczony."""


def sciezka_libreoffice() -> str | None:
    for kandydat in KANDYDACI_LIBREOFFICE:
        znaleziony = shutil.which(kandydat) if os.sep not in kandydat else (
            kandydat if Path(kandydat).exists() else None)
        if znaleziony:
            return znaleziony
    return None


def _word_dostepny() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg

        import win32com.client  # noqa: F401  (bez pywin32 nie ma czym sterować Wordem)
        winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "Word.Application")
        return True
    except Exception:
        return False


def dostepny_konwerter() -> str:
    """Zwraca 'word', 'libreoffice' albo 'brak' — do pokazania w interfejsie."""
    if _word_dostepny():
        return "word"
    if sciezka_libreoffice():
        return "libreoffice"
    return "brak"


def slad(tekst: str) -> None:
    """Wypisuje krok konwersji, gdy włączona jest diagnostyka (`narzedzia/diagnostyka.bat`).

    Z `flush=True`, bo przy twardej awarii Worda bufor nie zdąży się opróżnić i ostatnia
    linia — ta najważniejsza, mówiąca, na czym program stanął — przepadłaby.
    """
    if os.environ.get("GENERATOR_DIAGNOSTYKA") == "1":
        print(f"[konwersja] {tekst}", flush=True)


@contextmanager
def _com():
    """Inicjuje COM dla bieżącego wątku (trasy FastAPI chodzą w puli wątków)."""
    import pythoncom
    pythoncom.CoInitialize()
    try:
        yield
    finally:
        pythoncom.CoUninitialize()


def _procesy_worda() -> set[int]:
    """Numery procesów `WINWORD.EXE` działających w tej chwili (poza Windowsem pusto)."""
    if sys.platform != "win32":
        return set()
    try:
        wynik = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq WINWORD.EXE", "/FO", "CSV", "/NH"],
            capture_output=True, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return set()
    # "WINWORD.EXE","1234","Console","1","123 456 K" — a gdy nie ma żadnego, jedna linijka
    # z informacją w języku systemu, bez cudzysłowów
    return {int(wiersz[1]) for wiersz in csv.reader(
                wynik.stdout.decode("ascii", "replace").splitlines())
            if len(wiersz) > 1 and wiersz[0].lower() == "winword.exe" and wiersz[1].isdigit()}


def _utworzony(pid: int) -> float | None:
    """Kiedy proces powstał (w skali `time.time()`); None, gdy nie da się sprawdzić."""
    if sys.platform != "win32":
        return None
    try:
        import win32api
        import win32process
        uchwyt = win32api.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        try:
            return win32process.GetProcessTimes(uchwyt)["CreationTime"].timestamp()
        finally:
            win32api.CloseHandle(uchwyt)
    except Exception:                     # proces zdążył zniknąć, brak uprawnień
        return None


def _nasz_proces(przed: set[int], po: set[int]) -> int | None:
    """Proces Worda uruchomiony przez nas — tylko gdy jest jedynym nowym.

    Dwa nowe naraz to znak, że brat właśnie otworzył swojego Worda: wtedy lepiej nie
    zamknąć niczego, niż zamknąć mu okno z niezapisanym dokumentem.
    """
    nowe = po - przed
    return next(iter(nowe)) if len(nowe) == 1 else None


def _zamknij_proces(pid: int) -> None:
    try:
        os.kill(pid, signal.SIGTERM)      # na Windowsie to `TerminateProcess`
    except OSError:
        pass                              # zdążył się zamknąć sam


class _Straznik:
    """Zamyka naszą instancję Worda, gdy któryś krok konwersji trwa dłużej niż limit.

    Word bez okna potrafi stanąć na pytaniu, którego nikt nie widzi (aktywacja Office,
    naprawa pliku). Konwersja czekała wtedy w nieskończoność, trzymając blokadę
    konwersji — każde następne składanie i każdy podgląd stawały za nią, aż do
    zamknięcia programu, a w tle zostawał `WINWORD.EXE`. Po zamknięciu procesu
    wywołanie COM wraca z błędem i konwersja kończy się komunikatem.
    """

    def __init__(self) -> None:
        self.przed = _procesy_worda()
        self.start = time.time()          # tuż przed `DispatchEx` — patrz `_ustal_nasz`
        self.pid: int | None = None
        self.zadzialal = False
        self._koniec = False
        self._zegar: threading.Timer | None = None

    def zapamietaj_proces(self) -> None:
        self.pid = self._ustal_nasz()

    def _ustal_nasz(self) -> int | None:
        """Nasz proces Worda: nowy względem listy sprzed startu **i** utworzony tuż po
        naszym `DispatchEx`. Sam „jedyny nowy” nie wystarczał: gdy nasz Word zdążył
        zniknąć, a brat w tym czasie otworzył swojego, jedynym nowym był Word brata —
        z niezapisanym dokumentem. Czas utworzenia rozstrzyga też dwa nowe procesy
        naraz. Gdy czasu nie da się sprawdzić, zostaje samo „jedyny nowy”."""
        po = _procesy_worda()
        nowe = po - self.przed
        czasy = {pid: _utworzony(pid) for pid in nowe}
        if nowe and all(czas is not None for czas in czasy.values()):
            po = self.przed | {pid for pid, czas in czasy.items()
                               if czas <= self.start + OKNO_STARTU}
        return _nasz_proces(self.przed, po)

    def odlicz(self) -> None:
        """Zaczyna odliczać limit od nowa — przed każdym krokiem konwersji."""
        if self._zegar is not None:
            self._zegar.cancel()
        self._zegar = threading.Timer(LIMIT_WORDA, self._zamknij)
        self._zegar.daemon = True
        self._zegar.start()

    def stop(self) -> None:
        """Koniec konwersji: zegar, który zdążył już wystartować, niczego nie zamknie —
        numer procesu mógłby wtedy wskazać Worda następnej konwersji."""
        self._koniec = True
        if self._zegar is not None:
            self._zegar.cancel()

    def _zamknij(self) -> None:
        if self._koniec:
            return
        if not self.zamknij_nasz():
            # tuż po starcie procesu może jeszcze nie być na liście — spróbujemy za chwilę
            slad("Word nie odpowiada, ale nie wiem, który proces jest nasz — czekam dalej")
            self.odlicz()

    def zamknij_nasz(self) -> bool:
        """Zamyka nasz proces Worda; False, gdy nie wiadomo, który jest nasz."""
        # start Worda też potrafi stanąć — wtedy numeru procesu jeszcze nie znamy.
        # Raz ustalony zapamiętujemy: liczony od nowa po zamknięciu naszego wskazałby
        # jako „jedyny nowy” Worda, którego brat otworzył w międzyczasie.
        pid = self.pid or self._ustal_nasz()
        if pid is None:
            return False
        self.pid = pid
        slad(f"Word nie odpowiada — zamykam proces {pid}")
        self.zadzialal = True
        _zamknij_proces(pid)
        return True


def _word_odpowiada() -> None:
    global _zawieszony_o
    _zawieszony_o = None


def _word_stanal() -> None:
    global _zawieszony_o
    _zawieszony_o = time.monotonic()


def _bez_zawieszonego_worda(konwerter: str) -> str:
    """Konwerter do roboty w tle: po niedawnym zawieszeniu Worda LibreOffice, jeśli jest,
    a bez niego od razu `WordZawieszony` — zamiast czekać pełny limit na tym samym oknie."""
    if konwerter != "word" or not word_niedawno_stanal():
        return konwerter
    if sciezka_libreoffice():
        return "libreoffice"
    raise WordZawieszony(
        "Microsoft Word niedawno się zawiesił (pewnie czeka z oknem, którego nie widać), "
        "więc podglądy poczekają. Otwórz Worda ręcznie, zamknij to okno i złóż PDF — "
        "po udanym złożeniu podglądy wrócą.")


def _wordem_wsad(pary: list[tuple[Path, Path]],
                 po_kazdym: Callable[[int], None] | None = None) -> None:
    """Eksportuje kilka dokumentów w **jednej** sesji Worda.

    Najdroższe w konwersji jest uruchomienie Worda, nie sam dokument. Przy operacie
    z czterema plikami osobne uruchomienia kosztowały cztery starty; tutaj jest jeden.
    `po_kazdym(numer)` — po każdym gotowym dokumencie (patrz `docx_na_pdf_wsad`).
    """
    import win32com.client

    with _com():                      # szeregowanie robi już `docx_na_pdf`
        word = None
        straznik = _Straznik()
        try:
            # DispatchEx = własna instancja Worda; nie przejmujemy tej,
            # w której użytkownik ma właśnie otwarte swoje pliki.
            slad(f"otwieram Worda ({len(pary)} dok.)")
            straznik.odlicz()
            start = time.monotonic()
            try:
                word = win32com.client.DispatchEx("Word.Application")
            except Exception:
                # DCOM przestał czekać na Worda, który stanął na oknie, zanim zgłosił się
                # do COM-u (`START_PODEJRZANY`): proces zostaje w tle, a każdy następny
                # podgląd dokładał kolejny. To zawieszenie — zapamiętane zawsze, a proces
                # zamykamy tylko wtedy, gdy wiadomo, że jest nasz, i jeszcze go nie
                # zamknął strażnik (drugi raz liczony „jedyny nowy” to mógłby być Word brata).
                if time.monotonic() - start >= START_PODEJRZANY and not straznik.zadzialal:
                    straznik.zamknij_nasz()
                    _word_stanal()
                raise
            straznik.zapamietaj_proces()
            word.Visible = False
            word.DisplayAlerts = 0                       # wdAlertsNone

            for numer, (zrodlo, cel) in enumerate(pary):
                if numer:                  # pierwszy dokument liczy się razem ze startem
                    straznik.odlicz()
                dokument = None
                # Word pisze PDF prosto do wskazanego pliku, kawałek po kawałku.
                # Gdyby to był plik docelowy, ktoś czytający go w tym momencie
                # (miniatura!) dostałby urwany dokument — istniejący i ze świeżą datą,
                # więc uznany za gotowy. Piszemy obok i podmieniamy jednym ruchem;
                # `os.replace` jest na Windowsie niepodzielne w obrębie jednego dysku.
                roboczy = cel.with_name(cel.name + ".czesciowy")
                try:
                    dokument = word.Documents.Open(
                        str(zrodlo), ReadOnly=True, AddToRecentFiles=False,
                        ConfirmConversions=False, Visible=False,
                    )
                    slad(f"eksportuję do PDF: {cel.name}")
                    dokument.ExportAsFixedFormat(
                        OutputFileName=str(roboczy),
                        ExportFormat=_WD_FORMAT_PDF,
                        OpenAfterExport=False,
                        OptimizeFor=_WD_JAKOSC_DRUK,
                        Range=_WD_CALY_DOKUMENT,
                        Item=_WD_TRESC_DOKUMENTU,
                        IncludeDocProps=True,
                        CreateBookmarks=_WD_ZAKLADKI_NAGLOWKI,
                        DocStructureTags=True,
                        BitmapMissingFonts=True,
                    )
                    os.replace(roboczy, cel)
                finally:
                    if dokument is not None:
                        try:
                            dokument.Close(_WD_NIE_ZAPISUJ)
                        except Exception:
                            pass
                    dokument = None
                    roboczy.unlink(missing_ok=True)   # po nieudanym eksporcie
                if po_kazdym is not None:
                    po_kazdym(numer)
            _word_odpowiada()
        except Exception as blad:
            if straznik.zadzialal:
                _word_stanal()
                raise WordZawieszony(
                    f"Microsoft Word nie skończył w ciągu {max(1, round(LIMIT_WORDA / 60))} "
                    "min — pewnie czeka z oknem, którego nie widać (aktywacja Office, "
                    "pytanie o naprawę pliku). Zamknąłem go. Otwórz Worda ręcznie, zamknij "
                    "to okno i spróbuj jeszcze raz.") from blad
            raise
        finally:
            if word is not None:
                # zamykanie też bywa oknem, którego nikt nie widzi — pod tym samym limitem
                straznik.odlicz()
                try:
                    word.Quit(_WD_NIE_ZAPISUJ)
                except Exception:
                    pass
                # PDF-y już są, ale Word stanął przy zamykaniu i strażnik go zamknął. Bez
                # zapamiętania tego (udana konwersja przed chwilą pamięć skasowała) każdy
                # następny podgląd startował Worda i znowu czekał pełny limit.
                if straznik.zadzialal:
                    _word_stanal()
            straznik.stop()
            # Wskaźniki COM muszą zniknąć, **zanim** wyjdziemy z `_com()`. Zwykłe
            # wyjście z funkcji zwolniłoby je dopiero po `CoUninitialize`, a zwalnianie
            # interfejsu w wątku odłączonym już od COM-u potrafi wywalić cały proces
            # (naruszenie ochrony pamięci, bez żadnego wyjątku w Pythonie).
            word = None
            gc.collect()
            slad("zamknięto Worda")


def _konwersja_wordem(zrodlo: Path, cel: Path) -> None:
    _wordem_wsad([(zrodlo.resolve(), _przygotuj_cel(cel))])


def _wstaw_gotowy(zrodlo: Path, cel: Path) -> None:
    """Wstawia gotowy plik na miejsce docelowe jednym ruchem.

    Nigdy nie kopiujemy „w locie” do pliku, o który ktoś może w tej chwili zapytać —
    połowicznie zapisany PDF wygląda dla programu na gotowy (istnieje, ma świeżą datę),
    a przy czytaniu wywala się dopiero na treści.
    """
    try:
        os.replace(zrodlo, cel)                    # ten sam dysk: niepodzielne
    except OSError:
        shutil.move(str(zrodlo), cel)              # inny dysk: nie da się inaczej


def _przygotuj_cel(cel: Path) -> Path:
    cel = cel.resolve()
    cel.parent.mkdir(parents=True, exist_ok=True)
    return cel


def _grupy_bez_zderzen(pary: list[tuple[Path, Path]]) -> list[list[int]]:
    """Numery par podzielone na grupy, w których żadne dwa pliki nie mają tej samej
    nazwy bez rozszerzenia (bez względu na wielkość liter).

    LibreOffice zapisuje PDF w `--outdir` pod nazwą pliku bez rozszerzenia, więc
    `oswiadczenie_PINB.docx` z programu i dawne pismo brata `oswiadczenie_PINB.doc`
    w jednym uruchomieniu dają **jeden** plik: drugi nadpisuje pierwszy, a pętla
    w `_libreoffice_wsad` wstawiała go jako PDF obu — podgląd pisma dostawał treść
    pisma brata i odcisk obecnego (`po_kazdym`), a do urzędu szło dawne pismo, bez słowa
    ostrzeżenia. Wielkość liter się nie liczy, bo na Windowsie `Oswiadczenie_PINB.pdf`
    to ten sam plik. Zwykle wychodzi jedna grupa, czyli jedno uruchomienie, jak dotąd.
    """
    grupy: list[list[int]] = []
    nazwy: list[set[str]] = []
    for numer, (zrodlo, _) in enumerate(pary):
        rdzen = Path(zrodlo).stem.casefold()
        for grupa, zajete in zip(grupy, nazwy):
            if rdzen not in zajete:
                grupa.append(numer)
                zajete.add(rdzen)
                break
        else:
            grupy.append([numer])
            nazwy.append({rdzen})
    return grupy


def _libreoffice_wsad(pary: list[tuple[Path, Path]],
                      po_kazdym: Callable[[int], None] | None = None) -> None:
    """To samo co wyżej, ale LibreOffice'em: jedno uruchomienie na komplet plików
    (więcej tylko przy plikach o tej samej nazwie — `_grupy_bez_zderzen`).

    LibreOffice oddaje PDF-y dopiero po przerobieniu całego kompletu, więc `po_kazdym`
    przychodzi po nim — inaczej niż w Wordzie, który zgłasza każdy dokument zaraz po
    jego eksporcie."""
    soffice = sciezka_libreoffice()
    if not soffice:
        raise BrakKonwertera(
            "Nie znaleziono ani Microsoft Word, ani LibreOffice. "
            "Zainstaluj LibreOffice (darmowy), żeby generować PDF-y."
        )
    for grupa in _grupy_bez_zderzen(pary):
        slad(f"LibreOffice startuje ({len(grupa)} dok.)")
        # Katalog roboczy wewnątrz projektu, a nie w /tmp: LibreOffice ze Snapa/Flatpaka
        # ma własny, odizolowany /tmp i gotowe pliki byłyby dla nas niewidoczne.
        with tempfile.TemporaryDirectory(dir=KATALOG_ROBOCZY) as tymczasowy:
            wynik = subprocess.run(
                [soffice, "--headless", "--norestore", "--nolockcheck",
                 f"-env:UserInstallation={PROFIL_LIBREOFFICE}",
                 "--convert-to", "pdf", "--outdir", tymczasowy]
                + [str(pary[numer][0]) for numer in grupa],
                capture_output=True, text=True, timeout=300,
            )
            for numer in grupa:
                zrodlo, cel = pary[numer]
                powstaly = Path(tymczasowy) / (zrodlo.stem + ".pdf")
                if not powstaly.exists():
                    raise BrakKonwertera(
                        f"LibreOffice nie utworzył PDF-a z {zrodlo.name}.\n"
                        f"{wynik.stdout}\n{wynik.stderr}")
                _wstaw_gotowy(powstaly, _przygotuj_cel(cel))
                slad(f"LibreOffice skończył: {cel.name}")
                if po_kazdym is not None:
                    po_kazdym(numer)


def _konwersja_libreoffice(zrodlo: Path, cel: Path) -> None:
    slad(f"LibreOffice startuje dla {zrodlo.name}")
    soffice = sciezka_libreoffice()
    if not soffice:
        raise BrakKonwertera(
            "Nie znaleziono ani Microsoft Word, ani LibreOffice. "
            "Zainstaluj LibreOffice (darmowy), żeby generować PDF-y."
        )
    # Katalog roboczy wewnątrz projektu, a nie w /tmp: LibreOffice ze Snapa/Flatpaka
    # ma własny, odizolowany /tmp i gotowy plik byłby dla nas niewidoczny.
    with tempfile.TemporaryDirectory(dir=KATALOG_ROBOCZY) as tymczasowy:
        wynik = subprocess.run(
            [soffice, "--headless", "--norestore", "--nolockcheck",
             f"-env:UserInstallation={PROFIL_LIBREOFFICE}",
             "--convert-to", "pdf", "--outdir", tymczasowy, str(zrodlo)],
            capture_output=True, text=True, timeout=180,
        )
        powstaly = Path(tymczasowy) / (zrodlo.stem + ".pdf")
        if not powstaly.exists():                       # awaryjnie: cokolwiek co powstało
            inne = list(Path(tymczasowy).glob("*.pdf"))
            powstaly = inne[0] if inne else powstaly
        if not powstaly.exists():
            raise BrakKonwertera(
                f"LibreOffice nie utworzył PDF-a.\n{wynik.stdout}\n{wynik.stderr}")
        _wstaw_gotowy(powstaly, _przygotuj_cel(cel))
        slad(f"LibreOffice skończył: {cel.name}")


def docx_na_pdf(zrodlo: Path, cel: Path | None = None, w_tle: bool = False) -> Path:
    """`w_tle` — podgląd albo miniatura, a nie składanie, o które brat prosi wprost."""
    cel = cel or zrodlo.with_suffix(".pdf")
    konwerter = dostepny_konwerter()
    slad(f"{zrodlo.name} -> {cel.name}, konwerter: {konwerter}")

    if konwerter == "brak":
        raise BrakKonwertera(
            "Nie znaleziono ani Microsoft Word, ani LibreOffice. "
            "Zainstaluj jeden z nich, żeby generować PDF-y."
        )
    if w_tle:
        konwerter = _bez_zawieszonego_worda(konwerter)

    with _BLOKADA_KONWERSJI:
        _konwertuj(zrodlo, cel, konwerter)

    if not cel.exists():
        raise BrakKonwertera(f"Konwersja się nie powiodła — nie powstał plik {cel.name}.")
    return cel


def docx_na_pdf_wsad(pary: list[tuple[Path, Path]],
                     po_kazdym: Callable[[int], None] | None = None) -> list[Path]:
    """Konwertuje komplet dokumentów w jednym uruchomieniu konwertera.

    Zwraca listę tych, które się udały. Pojedyncza wywrotka nie przekreśla reszty:
    to jest używane do przygotowania podglądów w tle, więc lepiej mieć trzy miniatury
    z czterech niż żadnej.

    `po_kazdym(numer)` — wołane po każdym gotowym dokumencie (numer jego pary). Word
    zgłasza go zaraz po eksporcie, zanim ruszy następny; LibreOffice przerabia komplet
    jednym uruchomieniem, więc zgłasza wszystkie dopiero po nim. Przy ponowieniach
    pojedynczo każdy zaraz po swojej konwersji (wtedy drugi raz: PDF jest już inny).
    Podgląd pisma dostaje dzięki temu w Wordzie odcisk od razu, a nie po całym wsadzie,
    który potrafi stać na pliku brata do limitu strażnika — a „Złóż PDF” czekało na niego
    razem z gotowym podglądem pisma. Błąd zgłoszenia nie zatrzymuje wsadu.
    """
    if not pary:
        return []

    def zglos(numer: int) -> None:
        if po_kazdym is None:
            return
        try:
            po_kazdym(numer)
        except Exception as blad:
            slad(f"zgłoszenie gotowego dokumentu nie wyszło: {blad}")

    konwerter = dostepny_konwerter()
    slad(f"wsad: {len(pary)} dok., konwerter: {konwerter}")
    if konwerter == "brak":
        raise BrakKonwertera("Nie znaleziono ani Microsoft Word, ani LibreOffice.")
    try:
        konwerter = _bez_zawieszonego_worda(konwerter)       # wsad to zawsze robota w tle
    except WordZawieszony:
        return [c for _, c in pary if c.exists()]

    with _BLOKADA_KONWERSJI:
        try:
            if konwerter == "word":
                _wordem_wsad([(z.resolve(), _przygotuj_cel(c)) for z, c in pary], zglos)
            else:
                _libreoffice_wsad(pary, zglos)
        except Exception as blad:
            if isinstance(blad, WordZawieszony):
                # Word uruchomiony drugi raz stanąłby na tym samym oknie — pojedynczo
                # próbujemy już tylko LibreOffice'em, a bez niego poddajemy się od razu,
                # zamiast czekać limit czasu przy każdym dokumencie z osobna
                if not sciezka_libreoffice():
                    return [c for _, c in pary if c.exists()]
                konwerter = "libreoffice"
            slad(f"wsad nie wyszedł ({blad}) — próbuję pojedynczo")
            for numer, (zrodlo, cel) in enumerate(pary):
                # Każde ponowienie Wordem to nowy start Worda. Gdy któreś stanęło na oknie
                # (albo wsad zawiesił się dopiero przy zamykaniu), następne stanęłyby na
                # tym samym — każde na pełny limit, pod blokadą, na której czeka składanie.
                if konwerter == "word" and word_niedawno_stanal():
                    if not sciezka_libreoffice():
                        break
                    konwerter = "libreoffice"
                try:
                    _konwertuj(zrodlo, cel, konwerter)
                except Exception:
                    continue
                zglos(numer)
    return [c for _, c in pary if c.exists()]


def _konwertuj(zrodlo: Path, cel: Path, konwerter: str) -> None:
    """Sama konwersja — wołana już pod blokadą, więc nigdy nie chodzi równolegle."""
    if konwerter == "word":
        try:
            _konwersja_wordem(zrodlo, cel)
        except Exception as blad:
            # Word bywa zajęty (otwarte okno dialogowe, aktualizacja Office) —
            # jeśli obok jest LibreOffice, próbujemy nim, zamiast poddawać się.
            slad(f"Word nie dał rady ({blad}) — próbuję LibreOffice")
            if sciezka_libreoffice():
                _konwersja_libreoffice(zrodlo, cel)
            elif isinstance(blad, WordZawieszony):
                raise                   # ma już własny, pełny komunikat
            else:
                raise BrakKonwertera(
                    f"Microsoft Word nie zrobił PDF-a: {blad}\n"
                    "Sprawdź, czy Word nie czeka z otwartym oknem (np. aktywacja "
                    "albo pytanie o zapis) i spróbuj ponownie."
                ) from blad
    else:
        _konwersja_libreoffice(zrodlo, cel)


def _czytaj(plik: Path | bytes) -> PdfReader:
    """PDF z pliku albo z bajtów przeczytanych wcześniej — te drugie tam, gdzie plik
    może zostać podmieniony między sprawdzeniem a odczytem (podgląd pisma, który robi
    się w tle: sprawdzamy i sklejamy te same bajty)."""
    return PdfReader(io.BytesIO(plik)) if isinstance(plik, bytes) else PdfReader(str(plik))


def polacz_pdf(pliki: list[Path | bytes], cel: Path,
               etykiety: dict[Path, str] | None = None,
               obroty: dict[Path, int] | None = None,
               tytul: str = "", metadane: dict[str, str] | None = None) -> Path:
    """Skleja PDF-y w podanej kolejności.

    `etykiety` to nazwy do pokazania użytkownikowi — pliki robocze mają na dysku
    nazwy ze znacznikiem czasu, a on musi rozpoznać swój załącznik po tym, jak
    go sam nazwał.

    `tytul` wpisujemy w metadane gotowego pliku. Bez niego czytnik PDF-a nazywa
    kartę i panel stron ostatnim członem adresu — u brata wychodziło z tego „wynik”.
    Tytuł jedzie razem z plikiem, więc numer roboty widać też we właściwościach
    dokumentu po wysłaniu go do ośrodka. `metadane` — inne wpisy do metadanych
    (klucze jak w PDF-ie, z ukośnikiem), np. odcisk dokumentu, z którego plik powstał.
    Plik może być podany bajtami (`_czytaj`).
    """
    if not pliki:
        raise ValueError("Nie wskazano żadnych plików do połączenia.")
    zapis = PdfWriter()
    for plik in pliki:
        # Nazwa pliku w komunikacie jest tu najważniejsza: przy sklejaniu kilkunastu
        # załączników użytkownik musi wiedzieć, który z nich jest do wymiany.
        kat = (obroty or {}).get(plik, 0) % 360
        try:
            for strona in _czytaj(plik).pages:
                if kat:
                    strona.rotate(kat)      # obrót zapisany w PDF-ie, bez przerysowywania
                zapis.add_page(strona)
        except Exception as blad:
            raise BladPliku(
                f"Nie udało się odczytać pliku „{_etykieta(plik, etykiety)}” "
                "jako PDF. Bywa tak, gdy plik jest uszkodzony, niedokończony albo "
                "zabezpieczony hasłem — otwórz go i zapisz jeszcze raz jako PDF."
            ) from blad
    wpisy = {"/Title": tytul} if tytul else {}
    wpisy.update(metadane or {})
    if wpisy:
        zapis.add_metadata(wpisy)
    cel.parent.mkdir(parents=True, exist_ok=True)
    with open(cel, "wb") as wyjscie:
        zapis.write(wyjscie)
    return cel


def _etykieta(plik: Path | bytes, etykiety: dict[Path, str] | None) -> str:
    if isinstance(plik, bytes):
        return "PDF"
    return (etykiety or {}).get(plik, plik.name)


def dopisz_metadane(plik: Path, wpisy: dict[str, str]) -> None:
    """Dopisuje wpisy do metadanych gotowego PDF-a, nie ruszając stron ani reszty metadanych.

    Zapis idzie obok, pod nazwą roboczą, i dopiero gotowy podstawiamy na miejsce
    (`os.replace`): urwany w połowie nie może udawać gotowego pliku. Plik czytamy w całości
    do pamięci, więc w chwili podmiany nie jest u nas otwarty (Windows by odmówił).
    """
    zapis = PdfWriter(clone_from=PdfReader(str(plik)))
    zapis.add_metadata(wpisy)
    roboczy = plik.with_name(plik.name + ".czesciowy")
    try:
        with open(roboczy, "wb") as wyjscie:
            zapis.write(wyjscie)
        os.replace(roboczy, plik)
    finally:
        try:
            roboczy.unlink(missing_ok=True)
        except OSError:
            pass


def metadana(plik: Path | bytes, klucz: str) -> str | None:
    """Wpis z metadanych PDF-a albo None — gdy go nie ma albo pliku nie da się odczytać.
    Plik może być podany bajtami (`_czytaj`)."""
    try:
        wartosc = (_czytaj(plik).metadata or {}).get(klucz)
    except Exception:
        return None
    return None if wartosc is None else str(wartosc)


def metadane(plik: Path | bytes) -> dict[str, str]:
    """Wszystkie wpisy metadanych PDF-a (klucze z ukośnikiem, jak w PDF-ie) — plik czytany
    raz, a nie przy każdym kluczu. Pusty słownik, gdy ich nie ma albo pliku nie da się
    odczytać."""
    try:
        dane = _czytaj(plik).metadata or {}
        return {str(klucz): str(dane[klucz]) for klucz in dane}
    except Exception:
        return {}


def liczba_stron(plik: Path) -> int:
    try:
        return len(PdfReader(str(plik)).pages)
    except Exception:
        return 0
