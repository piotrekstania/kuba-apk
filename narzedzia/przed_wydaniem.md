# Przed wydaniem — co sprawdzić ręcznie

Testy jadą na Linuksie i w CI, ale **dwóch rzeczy nie sprawdzą**: prawdziwego Worda
(nie ma go na runnerze) i tego, jak dokument wygląda na kartce. U brata aktualizacja
instaluje się sama przy starcie, więc to jest ostatni moment, żeby coś złapać.

Ta lista ma dwie części: **stały rytuał** (część A) i **co doszło w tej rundzie**
(część B — dopisuj przy każdym wydaniu, kasuj po wydaniu). Część C to gotowy tekst
do zlecenia review.

---

## A. Stały rytuał na Windowsie (`E:\git\kuba-apk`)

**Zanim zaczniesz:** otwórz Worda ręcznie i zamknij. Świeża instalacja Office potrafi
pokazać okno aktywacji albo pytanie o domyślny format — wtedy konwersja **wisi**,
zamiast paść, i wygląda to na zawieszony program.

```bat
git pull
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\pytest
```

Potem ścieżka wordowa — **nie równolegle** (`-n auto`), bo Word to jedna aplikacja
na komputerze:

```bat
.venv\Scripts\pytest -m word -v
```

Gdy test padnie w połowie, zajrzyj do Menedżera zadań i ubij zostawionego
`WINWORD.EXE`, zanim uruchomisz następny — inaczej kolejne testy kłamią.
`Windows fatal exception: code 0x800706be` przy każdej konwersji **nie jest awarią**
(opis w CLAUDE.md).

Dalej program:

```bat
start.bat
```

1. **Otwórz każdy wygenerowany `.docx` w prawdziwym Wordzie.** To jest jedyny test,
   który wykrywa złą kolejność elementów w OOXML — LibreOffice składa takie pliki
   do PDF-a bez jednego ostrzeżenia, a Word ich **w ogóle nie otwiera** (pułapka 12d).
   Objaw u brata: przestają powstawać miniatury.
2. **Obejrzyj złożony PDF** — nie liczby, tylko obrazek: podpisy, marginesy, stopka
   na całą szerokość, dokument niepuchnący na kolejną stronę.
3. Złóż operat (`Złóż PDF`) i sprawdź, że po konwersji **nie został**
   `WINWORD.EXE` w Menedżerze zadań.
4. Poprawianie operatu (`Popraw`): dane wracają do formularza, numer
   operatu **się nie zmienia**, katalog ten sam, układ kafelków zapamiętany.

---

## B. Co doszło w tej rundzie

Wszystko od ostatniego wydania — numer i skrót commita znajdziesz w `ZMIANY.md`
i `git log`. Dopisuj punkty przy każdej rundzie zmian, kasuj po wydaniu.

*(pusto — wydanie 2026.12.11-115, oświadczenie do PINB, poszło 11.12 z Linuksa po
sprawdzeniu na Windowsie 11 z Wordem 2021. Sprawdzone tam: pełny `pytest`, `pytest -m word`
12/12 i testy przeglądarkowe w Chrome na Windowsie; pismo otwarte w Wordzie i obejrzane jako
PDF (skreślenie przy „zgodnie” i przy „niezgodnie”, jedna strona, stopka na całą
szerokość); „Złóż PDF” z osobnym PDF-em pisma i bez wiszącego `WINWORD.EXE`; PDF pisma
otwarty w Edge przy „Złóż PDF” (Edge pozwala podmienić plik — bez strony błędu i bez
`*.czesciowy`); pobieranie listy inspektoratów z „Przerwij”; przejście ze starej wersji
(instalacje z bb0f5e5) i stary proces z nowymi szablonami; pismo otwarte w Wordzie przy
zmianie rodzaju pracy i przy „Popraw” spoza pisma; formularz sprzed aktualizacji; dawne
pismo `.doc` obok pisma z programu; kopia `oswiadczenie_PINB_podpisane.pdf` poza operatem;
PDF z „Zapisz jako PDF” i z wydruku na „Microsoft Print to PDF”, przed poprawką pisma i po
niej; `Cache-Control: no-store` przy „Otwórz PDF” (w Chromium); pasek wstrzymanej
aktualizacji z wydania 114 — pojawia się przy formatce otwartej w Wordzie i znika po
udanej aktualizacji. Adresat w wyszarzonej karcie i „Złóż PDF” w trakcie podglądów —
testami, nie ręcznie)*

**Zostało do sprawdzenia przy piśmie do PINB** — na Windowsie testowym nie ma Adobe, a Edge
służył tylko do oglądania. Brat sprawdzi to w praktyce; przy jego pierwszym zgłoszeniu
dotyczącym PDF-a pisma zacznij od tego:
1. **Podpis PDF-a pisma w Acrobat Readerze i w Edge** („Wypełnij i podpisz” albo podpis
   certyfikatem; w Edge rysik albo notatka → Zapisz). Zapisz z właściwości PDF-a (pypdf)
   producenta, aplikację, tytuł i **datę utworzenia** przed podpisem i po nim. Dawny PDF
   z Worda podpisany po poprawce pisma ma dalej dawać „sprzed ostatniej poprawki”;
   podpisany PDF programu przy zmianie rodzaju pracy ma zostać w katalogu. Najgorsza byłaby
   data utworzenia zmieniona na chwilę podpisu — dawny PDF wyszedłby „aktualny”. Gdy
   czytnik zmienia tytuł albo datę utworzenia, popraw `TYTUL_Z_WORDA` /
   `_chwila_utworzenia` w `app/operaty.py` i dane w testach (`EKSPORTY`).
2. **PDFMaker** (karta „Acrobat” → „Utwórz PDF” we wstążce Worda) — twórca ma zawierać
   „PDFMaker” i „Word”, a świeży PDF po poprawce pisma ma dać „Otwórz PDF”.

Potwierdzone kształty metadanych z Worda 2021: „Zapisz jako PDF” — producent i aplikacja
„Microsoft® Word 2021”, tytuł z właściwości dokumentu („Informacja uprawnionego geodety”,
nie nazwa pliku), data utworzenia równa chwili eksportu (dwa eksporty minutę po sobie mają
różne); wydruk na „Microsoft Print to PDF” — producent „Microsoft: Print To PDF”, bez
aplikacji, tytuł „Microsoft Word - oswiadczenie_PINB” (bez „.docx”, gdy Eksplorator ukrywa
rozszerzenia — tak jest domyślnie), data utworzenia równa chwili wydruku.

**Do zapytania brata** (założenia przyjęte w tej rundzie): data pisma domyślnie
dzisiejsza; „zgodnie” zaznaczone na start; pusty nr lokalu jako kreska; miejscowość
w tabeli to jednostka ewidencyjna z identyfikatorem i nazwą z TERYT-u
(`241005_4 Pszczyna`), jak obręb — w piśmie brata gmina miejska miała dopisek „M.”
(„M. Tychy”), którego TERYT nie ma; „Pszczyna, …” przed datą wpisana na stałe
w formatkę. Do tego: **jak nazywa podpisany skan albo podpisaną kopię oświadczenia
w katalogu operatu?** Program obsługuje teraz zasadę: PDF, którego nazwa zaczyna się od
`oswiadczenie_PINB` (np. `oswiadczenie_PINB_podpisane.pdf`), nie jest kafelkiem i nie wejdzie
do operatu — wymienia go ramka „Poza operatem”. Kopii pod samą nazwą `oswiadczenie_PINB.pdf`
program nie usunie ani nie nadpisze, ale po poprawce pisma poprosi o zmianę jej nazwy.
Skan nazwany inaczej (np. `skan_pinb.pdf`) jest zwykłym kafelkiem i wejdzie do operatu,
jeśli brat go nie wyłączy krzyżykiem — jeśli tak je nazywa, do ustalenia z nim. I czy
**zapisuje PDF pisma z Worda** (Plik → Zapisz jako → PDF) zamiast „Złóż PDF” — program to
obsługuje dla Worda i LibreOffice'a, a także dla wydruku z Worda na „Microsoft Print
to PDF” (obie drogi z Worda potwierdzone na Windowsie) i przycisku Acrobata we wstążce
Worda (jeszcze nie — wyżej).

**Do rozważenia (znalezione w przeglądzie, świadomie niepoprawione):**
1. Sekcja wyczyszczona **i** odznaczona w tym samym zapisie wraca przy ponownym
   zaznaczeniu ze starą treścią (`_dane_wylaczonych` nie odróżni tego od samego
   odznaczenia — przeglądarka nie wysyła wyłączonych pól). Widać to w formularzu,
   więc waga niska; naprawa wymagałaby znacznika z JS przy zmianie wyłączonej sekcji.
2. `wybor_wielokrotny` nie zachowuje zapisanej wartości spoza dzisiejszych opcji
   (filtr jest też w `odczytaj_dane`). Dziś nieosiągalne — wróci przy pierwszej zmianie
   nazwy pozycji spisu treści w `.json`.
3. Jednorazowa luka przy przejściu ze starego `start.bat` (dopisek do pułapki 37).
4. Dwa kafelki Worda o tej samej nazwie bez rozszerzenia (np. `sprawozdanie_techniczne.doc`
   brata obok `sprawozdanie_techniczne.docx` z programu) mają jeden podgląd
   (`jako_pdf`: `PODGLADY/<katalog>/<nazwa bez rozszerzenia>.pdf`), więc jeden z nich
   wchodzi do złożonego PDF-a z treścią drugiego. Stare jak kafelki; dla pisma do PINB
   naprawione osobnym podkatalogiem podglądów (`PODGLADY_PISM`), dla kafelków nie.
   Wsad LibreOffice'a rozdziela już takie pliki na osobne uruchomienia
   (`pdf._grupy_bez_zderzen`), ale wspólna ścieżka podglądu kafelków zostaje.
5. Niestabilny test na prawdziwym Wordzie (11.12.2026, Windows):
   `test_limit_czasu_przerywa_trwajace_wywolanie_worda` padł raz w pełnym przebiegu na
   `assert liczba_wordow() == przed` (0 == 1), a powtórka przeszła. Test przed nim
   (`test_limit_czasu_zamyka_tylko_naszego_worda`) zamyka „Worda brata” przez
   `obcy.Quit()`, a proces znika z listy z opóźnieniem — wpada do `przed` i znika
   w trakcie testu. Kod programu jest w porządku; do utwardzenia sam test: poprzedni ma
   czekać, aż jego Word zniknie (asercji nie luzować). Do tego czasu przy takim padnięciu
   powtórz `pytest -m word`.

**Zostało do obejrzenia okiem** (z wydania 112) — tego testy ani przeglądarka nie sprawdzą:
otworzyć **złożony PDF w prawdziwym czytniku** i potwierdzić, że karta, panel stron
i pole „Tytuł” we właściwościach pokazują numer roboty, a plik otwiera się normalnie.
Metadane dopisujemy przy sklejaniu, więc gdyby coś poszło nie tak, ucierpiałby cały
operat, a `pypdf` w testach czyta tylko sam siebie (sprawdzone pypdf-em na Windowsie:
tytuł = numer roboty; panel przeglądarki Claude'a PDF-ów nie wyświetla).

---

## C. Zlecenie review (do wklejenia Fable)

> Zrób przegląd kodu zmian z zakresu `f245783..HEAD` w tym repozytorium
> (`git log --oneline f245783..HEAD`, `git diff f245783..HEAD`) — to wszystko, co
> przyszło po ostatnim wydaniu (`2026.12.11-115`). Kontekst projektu jest w `CLAUDE.md` —
> przeczytaj go najpierw, zwłaszcza listę pułapek i zasady pracy nad kodem.
> Odpowiadaj po polsku.
>
> Odbiorcą programu jest geodeta, nie programista, a aktualizacja instaluje się
> u niego sama przy starcie — więc szukam **błędów, które on zobaczy**, a nie
> uwag o stylu.
>
> Na czym się skup — **te punkty dopisujesz pod bieżącą rundę** (skasuj po wydaniu
> razem z częścią B). Poniżej zostaje to, o co warto pytać przy każdej rundzie:
> 1. `app/main.py` — dane operatu bywają starsze niż dzisiejszy szablon: pole
>    skasowane, zmieniony typ, wpis niebędący słownikiem. Czy któraś ścieżka wywala
>    stronę zamiast pominąć dane?
> 2. Szablony HTML — czy znaczniki domykają się przy **każdej** kombinacji danych,
>    a wzorzec do klonowania kart ma dokładnie to samo co karta pierwsza?
> 3. Kontekst stron budowany poza `_widok` — brak jednej zmiennej to w Jinja wyjątek,
>    nie pustka, i strona po cichu leci do zapasowego gołego HTML-a (pułapka 28).
> 4. Cokolwiek jednorazowego — czy gaśnie dopiero po **potwierdzeniu przez
>    użytkownika**, i czy działa **przy pierwszej** aktualizacji, która to wprowadza?
>    (pułapki 7b, 21 i 30 — ta seria kosztowała trzy wydania).
> 5. Cokolwiek, co mierzy okno albo stronę w JS — czy pomiar nie leci, zanim okno ma
>    docelowy rozmiar? Wyszło na przycisku „do góry”: `innerHeight` przy wykonaniu
>    skryptu bywa mniejszy niż po `load`.
> 6. Cokolwiek, co zapamiętuje węzły XML — nie po `id()` obiektu lxml (pułapka 29).
> 7. Testy dołożone w tej rundzie — czy sprawdzają zachowanie, czy tylko to, że kod
>    się wykonał; czy któryś zostawia pliki w prawdziwych `dane/`/`wyniki/`
>    (pułapka 25)?

> Czego **nie** zgłaszać: nazw po polsku (to konwencja projektu), braku typów
> generycznych, sugestii przejścia na framework frontendowy, propozycji drugiego
> generatora PDF — te decyzje są opisane w `CLAUDE.md` wraz z powodami.
>
> Format odpowiedzi: lista znalezisk, każde z `plik:linia`, jednym zdaniem co jest
> nie tak i **konkretnym scenariuszem**, przy jakich danych to wybuchnie. Jeśli
> czegoś nie jesteś pewien, napisz to wprost zamiast zgadywać.

Alternatywa dla całej gałęzi: `/code-review ultra` (uruchamiasz go sam — jest płatny
i nie mogę go odpalić za ciebie).

---

## Po zielonym review

Opis pisze się w stałym kształcie: **same punkty**, w dwóch listach, bez zdań wstępu.
Najwygodniej podać go przez wejście standardowe (`-`), bo wtedy nie trzeba walczyć
z cudzysłowami:

```bat
.venv\Scripts\python narzedzia\wydaj.py "opis dla brata"
```

```bash
.venv/bin/python narzedzia/wydaj.py - <<'OPIS'
Zmiany:
- co działa inaczej niż dotąd

Nowości:
- co doszło
OPIS
```

Numer i `ZMIANY.md` stempluje skrypt — **nie wpisuj ich ręcznie** (oba człony już się
kiedyś pomyliły). Potem `git push`, i dopiero to wysyła nową wersję do brata.
