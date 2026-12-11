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

### Runda: oświadczenie do PINB (10.12.2026)

Nowa karta w formularzu (włącza ją rodzaj pracy „Geodezyjna inwentaryzacja
powykonawcza…”), piąta formatka `oswiadczenie_PINB_wzor.docx` **poza operatem**,
lista powiatowych inspektoratów nadzoru budowlanego (`app/inspektoraty.py`,
`szablony/inspektoraty_nadzoru.json`), gotowce „rodzaju zamierzenia” w Ustawieniach,
pola ulica / nr budynku / nr lokalu w „Położeniu”. Na Linuksie sprawdzone: pełny
`pytest`, dokumenty operatu z LibreOffice'a identyczne ze starym kodem w każdej części
`.docx`, złożony PDF identyczny w tekście i obrazie każdej strony; pismo obejrzane jako
PDF z LibreOffice'a; **kod wydania 114 z nowymi szablonami** (stary proces po aktualizacji,
pułapka 33): wszystkie strony całe, dane karty PINB się zapisują, pisma stary kod nie robi
— i karta to mówi; testy przeglądarkowe adresata wysyłają to, co zbiera przeglądarka
(`FormData`, z ukrytym polem spoza karty); wsad prawdziwego LibreOffice'a z dawnym pismem
brata `oswiadczenie_PINB.doc` obok pisma z programu: po staremu LibreOffice nadpisywał
jeden PDF drugim („Overwriting…”) i podgląd pisma dostawał przy zgłoszeniu treść dawnego
pisma, teraz idą dwa uruchomienia i każdy PDF ma swoją treść. Na Windowsie:

1. **Wypełnione pismo otwiera się w prawdziwym Wordzie** — `oswiadczenie_PINB.docx`
   z operatu z inwentaryzacją, raz z „zgodnie”, raz z „niezgodnie”. Skreślenie widać
   na właściwym słowie, logo stoi obok daty, adresat z prawej, tabela mieści się na
   stronie, stopka na całą szerokość, wszystko na jednej stronie.
2. **„Złóż PDF” Wordem** robi dwa pliki: PDF operatu (bez pisma w środku) i osobny
   `oswiadczenie_PINB.pdf`; link „Otwórz PDF” w ramce „Poza operatem” go otwiera,
   a po konwersji nie zostaje `WINWORD.EXE`.
3. „Popraw” operatu (np. inna „wydana przez”), potem `oswiadczenie_PINB.pdf` **otwarty
   w czytniku** i „Złóż PDF” — operat się składa, a nad kafelkami stoi komunikat, co
   zamknąć (nie strona błędu). PDF pisma zapisuje się teraz przez plik roboczy
   i podmianę (`os.replace`): Windows przy pliku otwartym w czytniku powinien podmiany
   odmówić — jeśli czytnik pozwala (niektóre otwierają plik z prawem do usunięcia),
   PDF po prostu się podmieni, i to też jest w porządku; **nie** może być strony błędu
   ani żadnego pliku `*.czesciowy` w katalogu. Bez zmiany pisma kolejne
   „Złóż PDF” przy otwartym PDF-ie nie mówi nic: aktualnego pisma program nie robi
   od nowa (rozpoznaje je po odcisku pliku Worda w metadanych PDF-a).
4. Ustawienia → **„Pobierz aktualną listę z internetu”** (inspektoraty): ok. 47 MB
   z dane.gov.pl, pasek postępu w MB, „Przerwij” zatrzymuje od razu i zostawia starą
   listę; drugie pobranie kończy się „Gotowe: 376 inspektoratów…”.
5. **Przejście ze starej wersji** (instalacja testowa `--z-commita` z wydania 114 —
   pierwszy start od razu aktualizuje, bo `--z-commita` cofa numer w `WERSJA`): po
   starcie lista inspektoratów jest w bazie bez pobierania (Ustawienia: „lista
   dostarczona z programem”), w formularzu karta PINB, a powiat pszczyński podpowiada
   „PINB w Pszczynie”. **Stary proces z nowymi plikami** (pułapka 33) wymaga, żeby stary
   kod najpierw wystartował: na drugiej takiej instalacji wpisz **przed pierwszym
   startem** do `WERSJA` numer, który jest w tej chwili na GitHubie (przed wydaniem:
   `2026.09.23-114`) — aktualizator uzna wersję za aktualną. Zostaw program działający,
   cofnij numer w `WERSJA` i uruchom `start.bat` drugi raz: aktualizacja przejdzie pod
   działającym starym procesem, a jego strony (lista, formularz, Ustawienia, Pomoc)
   nie mogą się wywrócić.
6. `oswiadczenie_PINB.docx` **otwarty w Wordzie**, a w formularzu inny rodzaj pracy
   i „Zapisz” — komunikat mówi, że pisma nie dało się usunąć i że do operatu nie wejdzie
   (a nie „wejdzie do złożonego PDF-a”); po zamknięciu Worda kolejne „Zapisz” je usuwa.
7. **PDF pisma z podglądu Wordem, z odciskiem w metadanych.** Podgląd pisma robi się
   w tle zaraz po „Zapisz”, a odcisk dopisuje do niego `pdf.dopisz_metadane` (pypdf
   przepisuje PDF Worda). Na Linuksie sprawdzone na PDF-ie z LibreOffice'a (metadane
   i treść strony bez zmian); na Windowsie: „Złóż PDF”, potem `oswiadczenie_PINB.pdf`
   w czytniku — otwiera się normalnie, właściwości mają tytuł. Następnie „Popraw”,
   zmiana czegoś **spoza** pisma (np. opisu prac), „Zapisz” i „Złóż PDF”:
   `oswiadczenie_PINB.pdf` **i** `oswiadczenie_PINB.docx` mają **tę samą datę
   modyfikacji** co przedtem (pismo bez zmian w treści nie zapisuje się od nowa), a ramka
   „Poza operatem” nie mówi „sprzed ostatniej poprawki”. To samo z `oswiadczenie_PINB.docx`
   **otwartym w Wordzie**: „Zapisz” nie prosi o zamknięcie Worda. Po zmianie „wydanej
   przez” — nowy PDF (a przy pismie otwartym w Wordzie prośba o zamknięcie, jak dotąd).
8. **Formularz otwarty przed aktualizacją** (instalacja testowa `--z-commita` z wydania
   114, z numerem z GitHuba wpisanym do `WERSJA` przed pierwszym startem — jak w punkcie
   5, inaczej pierwszy start od razu aktualizuje i starego formularza nie zobaczysz):
   otwórz „Nowy operat”, wybierz inwentaryzację, wypełnij, **nie zamykaj karty
   przeglądarki**; zamknij czarne okno, cofnij numer w `WERSJA`, `start.bat` (aktualizacja)
   i dopiero wtedy „Zapisz” w starej karcie. Operat powstaje, a strona operatu mówi,
   że „Oświadczenie do PINB” nie powstało, bo formularz był sprzed aktualizacji.
   „Popraw” — karta PINB jest, z dzisiejszą datą — „Zapisz” robi pismo.
9. **Adresat w wyszarzonej karcie** (na Linuksie w Chrome bez okna, z prawdziwym
   `FormData`; na Windowsie raz ręcznie w Edge): „Popraw” operatu z inwentaryzacją
   z powiatu A, zmiana rodzaju pracy na inny **i** powiatu na B, „Zapisz”; znowu
   „Popraw” i powrót do inwentaryzacji — adresatem jest urząd powiatu B. Adres wpisany
   ręcznie zostaje, a pod listą stoi zdanie, który urząd lista podaje dla powiatu
   działki; po „Załaduj” zdanie znika.
10. **„Złóż PDF” w trakcie podglądów w tle** (prawdziwy Word). `pytest -m word` ma teraz
   `test_wsad_zglasza_dokument_zaraz_po_eksporcie_wordem`: podgląd pisma dostaje odcisk
   zaraz po swoim eksporcie, jeszcze w sesji Worda. Ręcznie: do katalogu operatu
   z inwentaryzacją dołóż **jeden albo dwa** duże pliki Worda (np. kopie sprawozdania —
   przy sześciu i więcej miniatury czekające na Worda zajmują przeglądarce wszystkie
   połączenia i samo „Złóż PDF” stanie w kolejce), „Popraw”, **zmień coś w piśmie**
   (np. „wydaną przez” — pismo bez zmiany nie wchodzi do wsadu) i „Zapisz”. Potem:
   (a) od razu „Złóż PDF” z jednym kafelkiem **PDF** (np. dołożona `mapa.pdf`) — strona
   składania wraca, zanim skończą się podglądy dużych plików, a `oswiadczenie_PINB.pdf`
   ma treść pisma po zmianie; (b) jeszcze raz to samo, ale przed „Złóż PDF” poczekaj, aż
   pokaże się miniatura spisu treści (odśwież stronę składania), i złóż z samym spisem
   treści — tak samo. Z zaznaczonymi wszystkimi kafelkami „Złóż PDF” czeka na podglądy
   jak dotąd i to jest w porządku: kafelek bez gotowego podglądu czeka na swój.
11. **Dawne pismo brata w katalogu**: kopia pisma zapisana jako `oswiadczenie_PINB.doc`
   (tak nazywał się jego plik) obok pisma z programu, „Popraw” → „Zapisz” → „Złóż PDF”.
   Kafelek `oswiadczenie_PINB.doc` pokazuje swoją treść, a `oswiadczenie_PINB.pdf` —
   treść pisma z programu (podgląd pisma leży teraz w `dane\podglad\<katalog>\poza_operatem\`).
12. **Podpisana kopia pisma w katalogu.** „Złóż PDF”, potem `oswiadczenie_PINB.pdf`
   otwarty w czytniku (Acrobat Reader: „Wypełnij i podpisz” albo podpis certyfikatem),
   zapisany pod tą samą nazwą i zamknięty. Zmiana rodzaju pracy na inny i „Zapisz”:
   pismo Worda znika, a podpisany PDF **zostaje**, strona operatu wymienia go z nazwy.
   Powrót do inwentaryzacji, zmiana „wydanej przez”, „Zapisz” i „Złóż PDF”: podpisanego
   PDF-a program **nie nadpisuje**, nad kafelkami stoi, żeby zmienić mu nazwę, np. na
   `oswiadczenie_PINB_podpisane.pdf`. Po zmianie nazwy Eksploratorem i odświeżeniu strony
   składania ten plik **nie jest kafelkiem**, tylko stoi w ramce „Poza operatem” jako
   „Twoja kopia pisma” z linkiem „Otwórz”, który go otwiera; „Złóż PDF” robi nowy PDF pisma,
   a złożony operat ma **tyle stron co przedtem** (podpisanego pisma w nim nie ma — przejrzyj
   strony). Na koniec skan zapisany pod samą nazwą `oswiadczenie_PINB.pdf` (zamiast
   programowego PDF-a) i „Popraw” w czymś **spoza** pisma (np. data zakończenia): ramka nie
   mówi „sprzed ostatniej poprawki”, a „Złóż PDF” nie prosi o zmianę nazwy. Na Linuksie
   sprawdzone na kopii podpisanej przyrostowo pypdf-em (tak zapisuje podpis Acrobat) i na
   skanie bez metadanych — czytnik, który przy zapisie przepisuje cały plik, też musi tu dać
   „zostaje”. Gdy w katalogu leży już `oswiadczenie_PINB_podpisane.pdf`, rada mówi
   `oswiadczenie_PINB_podpisane_2.pdf` — na stronie i w komunikacie ta sama.
13. **PDF pisma zapisany z Worda.** „Złóż PDF”, potem „Popraw” ze zmianą „wydanej przez”
   (ramka: „sprzed ostatniej poprawki”). Otwórz `oswiadczenie_PINB.docx` w Wordzie,
   Plik → Zapisz jako → PDF, ta sama nazwa i katalog, „Zastąp”. Po odświeżeniu strony
   składania ramka daje „Otwórz PDF”, a „Złóż PDF” **nie** prosi o zmianę nazwy i pliku nie
   rusza. Program rozpoznaje taki PDF po metadanych: w czytniku (Plik → Właściwości)
   „Producent PDF” albo „Aplikacja” mają zawierać „Microsoft” i „Word” — **zapisz, co tam
   dokładnie stoi**, bo na Linuksie sprawdzone tylko na metadanych wpisanych z ręki
   (`Microsoft® Word dla Microsoft 365`). Potem jeszcze jedna zmiana „wydanej przez”
   i „Złóż PDF”: tamten PDF jest już nieaktualny, a program go nie nadpisuje, tylko radzi
   zmienić mu nazwę.
   **Dawny PDF nie może się „odmłodzić”** (runda 8): ten nieaktualny PDF otwórz w Acrobat
   Readerze, „Wypełnij i podpisz” → zapisz pod tą samą nazwą; potem to samo w Edge
   (rysik albo notatka → Zapisz — Edge przepisuje cały plik). Po każdym zapisie i odświeżeniu
   strony ramka dalej mówi „sprzed ostatniej poprawki”, a „Złóż PDF” radzi zmienić nazwę.
   Przed tym program zapisuje ocenę pliku po jego bajtach i po dacie utworzenia z metadanych
   — sprawdź we właściwościach PDF-a z Worda, że **data utworzenia jest chwilą eksportu**
   (dwa eksporty minutę po sobie mają różne), bo na tym stoi rozpoznanie pliku przepisanego
   w całości i ocena PDF-a, o którym program nic nie zapamiętał (runda 9). Sprawdź to też
   bez programu pomiędzy: PDF z Worda, potem poprawka **wprost w Wordzie** i Ctrl+S, potem
   podpis tego dawnego PDF-a w Acrobacie i w Edge — za każdym razem „sprzed ostatniej
   poprawki”. Po każdym podpisie zapisz z właściwości PDF-a producenta, aplikację, tytuł
   i **datę utworzenia**. Najgorsza byłaby zmieniona data utworzenia (= chwila podpisu):
   program wziąłby ją za chwilę eksportu i zapamiętanej oceny po niej nie pozna — dawny PDF
   wyszedłby „aktualny”; zgłoś to. Zmieniony sam producent nic nie psuje (program poznaje
   PDF z Worda także po aplikacji i po tytule wydruku).

   I jeszcze dwie drogi z Worda, z metadanymi do zapisania (także **datą utworzenia** —
   testy zakładają, że to chwila eksportu): Plik → Drukuj → „Microsoft Print to PDF” pod
   nazwą `oswiadczenie_PINB.pdf` (program oczekuje tytułu „Microsoft Word -
   oswiadczenie_PINB.docx” — po nim poznaje wydruk z Worda; producent „Microsoft: Print To
   PDF”) oraz — jeśli brat ma Acrobata — karta „Acrobat” → „Utwórz PDF” (twórca
   z „PDFMaker” i „Word”). Po poprawce pisma świeży PDF z każdej drogi ma dać „Otwórz PDF”,
   a sprzed poprawki — „sprzed ostatniej poprawki”, także po podpisie w Acrobacie i w Edge
   (wydruk do PDF-a przejdź tą samą drogą co „Zapisz jako PDF”: wydruk, poprawka wprost
   w Wordzie i Ctrl+S, podpis dawnego wydruku). Gdy metadane wyglądają inaczej, popraw
   `EDYTORY_PDF` / `TYTUL_Z_WORDA` w `app/operaty.py` i dane w testach (`EKSPORTY`).

   Na koniec PDF zrobiony **przed** zapisaniem pisma: popraw coś w Wordzie, od razu Plik →
   Zapisz jako → PDF („Zastąp”), bez Ctrl+S, a pismo zapisz przy zamykaniu Worda. Ramka
   powie „sprzed ostatniej poprawki” — to świadome (po datach nie da się tego odróżnić od
   dawnego PDF-a), Pomoc mówi, żeby zapisać pismo przed zrobieniem PDF-a. Sprawdź tylko,
   że komunikat jest zrozumiały.
14. **„Otwórz PDF” po ponownym złożeniu pokazuje nowy PDF** (Edge, runda 8). Operat
   złożony co najmniej dzień wcześniej (albo przestaw datę plików w katalogu): „Otwórz PDF”
   przy złożonym operacie i przy oświadczeniu, zamknij karty; „Popraw” ze zmianą **numeru
   działki** (stoi i w spisie treści, i w piśmie — „wydana przez” jest tylko w piśmie),
   „Zapisz”, „Złóż PDF” i znowu oba „Otwórz PDF” — w obu nowa treść. Dotąd Edge
   podawał dawny PDF z pamięci przez 10% wieku pliku (sprawdzone na Chrome 159). W narzędziach
   deweloperskich (F12 → Sieć) odpowiedź ma mieć `Cache-Control: no-store`.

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
obsługuje (punkt 13) dla Worda i LibreOffice'a, a od rundy 8 także dla wydruku z Worda
na „Microsoft Print to PDF” i przycisku Acrobata we wstążce Worda — te dwie drogi trzeba
jeszcze potwierdzić na Windowsie.

*(pusto — wydanie 2026.09.23-114 poszło 23.09 z Windowsa. Sprawdzone tam na instalacjach
„jak u brata” z commitów wydań 113 i 112, z prawdziwym Wordem i prawdziwymi blokadami
plików: przejście ze starego `start.bat` na nowy (także podmiana pliku w trakcie pracy —
nic nie doczytane), drugi i trzeci start, aktualizacja przy formatce otwartej w Wordzie,
`pip` bez sieci, brakująca biblioteka, czcionki, kolor po restarcie, lista na pół ekranu,
zmiana numeru operatu i numeru roboty przy plikach zamkniętych i otwartych, pytanie przy
wysokim numerze, „Popraw”/„Usuń” przy otwartym pliku, zapis w trakcie podglądu na
prawdziwym Wordzie, `pytest -m word` 11/11 i testy przeglądarkowe w Chrome na Windowsie)*

**Do sprawdzenia przy następnym wydaniu** (działa dopiero od aktualizacji **po** 114 —
pułapka 7b): na instalacji testowej z wersją 114 otwórz w Wordzie
`szablony\spis_tresci_wzor.docx`, cofnij numer w `WERSJA` i uruchom `start.bat` — na liście
operatów ma stać czerwony pasek z nazwą tego pliku. Po zamknięciu Worda i starcie
aktualizacja przechodzi, a pasek znika.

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

**Zostało do obejrzenia okiem** (z wydania 112) — tego testy ani przeglądarka nie sprawdzą:
otworzyć **złożony PDF w prawdziwym czytniku** i potwierdzić, że karta, panel stron
i pole „Tytuł” we właściwościach pokazują numer roboty, a plik otwiera się normalnie.
Metadane dopisujemy przy sklejaniu, więc gdyby coś poszło nie tak, ucierpiałby cały
operat, a `pypdf` w testach czyta tylko sam siebie (sprawdzone pypdf-em na Windowsie:
tytuł = numer roboty; panel przeglądarki Claude'a PDF-ów nie wyświetla).

---

## C. Zlecenie review (do wklejenia Fable)

> Zrób przegląd kodu zmian z zakresu `cd4b92d..HEAD` w tym repozytorium
> (`git log --oneline cd4b92d..HEAD`, `git diff cd4b92d..HEAD`) — to wszystko, co
> przyszło po ostatnim wydaniu (`2026.09.23-114`). Kontekst projektu jest w `CLAUDE.md` —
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
> 8. Ta runda: `app/inspektoraty.py` — czy **każda** porażka odświeżania listy (brak
>    sieci, inny układ słownika GUNB albo pliku KPP, przerwanie) zostawia starą listę,
>    a łączenie źródeł nie przypisze powiatowi cudzego inspektoratu (pary miasto/powiat).
> 9. Ta runda: dokument **poza operatem** (`poza_operatem` w `.json`) — czy nigdzie nie
>    wjeżdża do scalonego PDF-a ani na kafelek, a sprzątanie przy zmianie rodzaju pracy
>    nie rusza plików brata.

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
