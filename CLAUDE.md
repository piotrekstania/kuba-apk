# Kontekst projektu — dla Claude Code

Ten plik jest wczytywany automatycznie na starcie sesji. Opisuje **po co** powstaje ten
program i **dlaczego** jest zrobiony właśnie tak — reszta (co robi kod) jest w kodzie
i w [README.md](README.md).

## Dla kogo i po co

Odbiorcą jest **brat użytkownika — geodeta**. Nie jest programistą. Ma dostać narzędzie,
które zastępuje ręczne przeklejanie danych do formatek w Wordzie:

1. wypełnia formularz w przeglądarce (dane roboty, położenie działki),
2. dostaje **gotowy plik Worda** — to jest główny produkt, nie PDF,
3. czasem robi z niego PDF i **skleja z innymi PDF-ami** (mapy, skany, załączniki do operatu).

Program ma działać **lokalnie na jego komputerze z Windowsem**. Docelowo jeden plik do
zainstalowania/uruchomienia, bez instalowania Pythona.

## Decyzje już podjęte (nie podważaj ich bez powodu)

| Decyzja | Dlaczego |
| --- | --- |
| Python + serwer lokalny na `127.0.0.1`, interfejs w przeglądarce | wygląda dla użytkownika jak zwykły program, a formularze robi się szybciej w HTML niż w Tkinter/Qt |
| **Nie** PHP na hostingu WordPressa (brat go ma) | na shared hostingu nie ma jak zrobić DOCX→PDF (brak Worda/LibreOffice, `exec()` zwykle zablokowany), dane właścicieli działek i numery KW nie mają wyjeżdżać na współdzielony serwer, a w terenie nie ma internetu |
| **Nie** klasyczna aplikacja desktopowa (Tkinter/Qt) | nic się nie zyskuje, traci się czas na budowanie formularzy |
| docxtpl — szablonem jest **zwykły plik .docx** | brat sam edytuje wygląd dokumentu w Wordzie; gdyby układ dokumentu siedział w kodzie, każda zmiana pieczątki wracałaby do programisty |
| DOCX→PDF przez Worda (COM) albo LibreOffice `--headless` | ta sama ścieżka co szablon, więc PDF wygląda identycznie jak dokument |
| Wordem sterujemy sami przez `pywin32`, **nie** przez `docx2pdf` | `docx2pdf` woła `Dispatch` bez `CoInitialize()`, a trasy FastAPI chodzą w wątkach roboczych — tam to pada; własny kod daje też `ExportAsFixedFormat` (jakość, zakładki) i pewne zamknięcie Worda |
| **Nie** drugi, niezależny generator PDF (ReportLab/WeasyPrint) | oznaczałby dwa szablony do utrzymania, które po pół roku wyglądają inaczej |
| **Nie** konwersja przez API w chmurze | dane osobowe + wymaga internetu |
| SQLite | historia, numeracja, dane TERYT — zero konfiguracji |
| Aktualizacje: program sam pobiera `.zip` z GitHuba przy starcie | brat nie jest programistą; nie ma mowy o `git pull` ani o ręcznym rozpakowywaniu paczek na wierzch, bo prędzej czy później nadpisałby sobie szablony |
| Aktualizacja wstrzymana przez otwarty plik to **pasek na stronie głównej**, nie tylko zdanie w czarnym oknie (`dane/aktualizacja_wstrzymana.txt`) | czarne okno program chowa na pasek zadań chwilę po starcie (pułapka 20), więc brat pracował na starej wersji i nie wiedział, że nowa czeka. Znacznik gasi **aktualizator** (udana aktualizacja, wersja już aktualna, próba nieudana z innego powodu — wtedy nazwa pliku byłaby już nieprawdą), nigdy pokazanie strony — tę pobiera też kontrola startu (pułapka 30); brak internetu go nie rusza, bo nie wiadomo wtedy nic nowego. Znacznik wersji, która już jest zainstalowana, strona pomija. Pułapka 7b: znacznik pisze nowy aktualizator, więc pasek działa od aktualizacji **po** wydaniu, które go przywiozło — tak samo jak samo wstrzymywanie |
| `szablony/` jest **lustrzane**: plik usunięty z repozytorium znika też u brata (`LUSTRZANE` w `aktualizacja.py`) | bez tego szablon po zmianie nazwy zostawał u niego na zawsze i straszył na liście jako pozycja, której nikt już nie utrzymuje — dokładnie to się stało przy `operat_wzor` → `spis_tresci_wzor`. `app/` celowo nie jest lustrzane: kasowanie plików działającego procesu to proszenie się o kłopoty |
| **Jeden katalog `szablony/`**, wersjonowany w repo i nadpisywany przy aktualizacji | decyzja z 31.07.2026, zmiana wcześniejszej: formatki Worda utrzymuje autor, nie brat, więc podział na „wzorcowe” i „jego” tylko przeszkadzał — poprawka szablonu nie docierała do brata, dopóki nie skasował pliku ręcznie. Stara zawartość i tak ląduje w `dane/kopie/` przed każdą aktualizacją |
| Historia zmian jako **plik w repozytorium**, generowany z historii `WERSJA` w gicie | u brata nie ma `.git`, więc commity nie są dla niego żadnym źródłem. Opis dla użytkownika i tak powstaje przy każdym wydaniu w pliku `WERSJA` — `zbuduj_zmiany.py` tylko go zbiera, żeby nikt nie przepisywał tego ręcznie i nie pomylił numeru. **Opis ma stały kształt** (decyzja z 24.08.2026): **same punkty** w dwóch listach — `Zmiany:` i `Nowości:`, każdy punkt od myślnika, bez zdań wstępu. Wydanie to kilkanaście commitów, więc jeden akapit robił się ścianą tekstu, w której nie dało się znaleźć konkretnej zmiany. Rozbiera to `zmiany.rozbierz_opis` — jedno miejsce na obie strony (historia wersji i komunikat po aktualizacji), a opisy sprzed tej zmiany czytają się dalej jako sam wstęp. Okno po aktualizacji pokazuje **wszystkie wydania od ostatniego „OK”** (`dane/wersja_przeczytana.txt`), bo brat uruchamia program co kilka dni i potrafi przeskoczyć kilka wersji naraz — zakres bierzemy z **kolejności wpisów w `ZMIANY.md`**, nigdy z porównywania numerów (pułapka 7c) |
| Menu „Pomoc” na `<details>`, **bez JS-a** | natywny element obsługuje klawiaturę, działa bez skryptów i zamyka się sam przy przejściu na inną stronę. Uwaga: `display: flex` na liście nie psuje ukrywania — przeglądarka i tak nie maluje ani nie klika zawartości zamkniętego `<details>` (sprawdzone `elementFromPoint`) |
| Przy trafionej działce pokazujemy też **powierzchnię, liczoną z obrysu** | ULDK nie oddaje powierzchni osobnym polem (sprawdzone: `area`, `powierzchnia`, `parcel_area` zwracają pustkę), ale oddaje geometrię w `SRID=2180`, czyli w metrycznym PL-1992 — pole liczy się wprost ze współrzędnych (`powierzchnia_z_wkt`), bez przeliczania układów i bez wychodzenia poza bibliotekę standardową. To druga para oczu: numer `123/5` zamiast `123/4` **też istnieje**, więc samo „jest taka działka” tego nie wyłapie, a inna wielkość owszem (zmierzone na sąsiednich działkach: 4159 m² i 5016 m²). Piszemy „ok.”, bo to pole z obrysu, a nie powierzchnia ewidencyjna z rejestru |
| Sprawdzanie numeru działki w ULDK jest **podpowiedzią, nigdy blokadą** | ULDK nie zna wszystkich działek — przy hurtowym pobieraniu obrębów 13 jednostek w ogóle nie odpowiedziało. Komunikat „zły numer” o poprawnej działce nauczyłby brata ignorowania komunikatów, czyli zepsułby też te prawdziwe. Dlatego stan `nieznane` (usługa milczy, brak sieci) jest osobny od `brak` i **nic nie pokazuje**, a `brak` mówi „ewidencja nie zna — sprawdź numer”, na pomarańczowo, nie na czerwono. Formularz zawsze da się wysłać |
| **Układ kafelków zapamiętany w `operat.json`** (`uklad`: kolejność + obroty) | brat składa ten sam operat po kilka razy — po dołożeniu skanu, po poprawce spisu treści — a kolejność i obroty ustawia myszą. Powtarzanie tego za każdym razem to była praca do wyrzucenia. Nowe pliki dokładają się **na końcu** listy, bo `sort` jest stabilny. Świadomie **nie** zapamiętujemy plików pominiętych krzyżykiem: plik ukryty na stałe, o którym program milczy, byłby trudniejszy do odnalezienia niż jedno kliknięcie. Zapis idzie dopiero **po udanym** złożeniu, więc nieudana próba nie kasuje poprzedniego ustawienia. Uwaga: `zaloz()` przepisuje `operat.json` od nowa przy każdym poprawianiu operatu i musi ten klucz przenieść — inaczej literówka w formularzu kasowałaby układ |
| **Jedna lista operatów na stronie głównej**, bez osobnej strony „Złóż PDF” | dwie listy tych samych operatów wyglądały jak pomyłka, a różniły się dokładnie tym, czego nie było widać: strona główna czytała **bazę** i pokazywała **15 najnowszych**, a `/scal` skanował **dysk** i pokazywał **wszystkie**. Scalone: lista bierze historię z bazy i dokłada katalogi z `wyniki/`, których w historii nie ma (znacznik „spoza historii”) — tak wygląda operat przywrócony z archiwum albo skopiowany z innego komputera. Trasa `/scal` została jako przekierowanie na `/`, bo prowadzi do niej kilkanaście przekierowań z obsługi błędów i zakładka w przeglądarce |
| Numer przy poprawianiu bierzemy z `operat.json`, a **gdy folder jest w archiwum — z historii w bazie** | `operat.json` jedzie razem z katalogiem, więc po archiwizacji znikał jedyny znany programowi ślad numeru. Poprawka stawała się wtedy po cichu nowym operatem: brała kolejny numer z licznika i zakładała katalog obok („poprawiam 055, a robi się 060”), a w historii numer zostawał stary — wpis mówił jedno, folder drugie. Numer i numer roboty są w tabeli `dokumenty`, więc jest z czego odtworzyć; generatorowi wystarczają dwa klucze |
| Operat przeniesiony do archiwum **zostaje w historii**, ale oznaczony „w archiwum” i bez przycisku „Złóż PDF” | przeniesienie folderu Eksploratorem nie rusza bazy, więc wpis zostaje — i dobrze, bo brat widzi, że taka robota była. Ale składać nie ma czego: przycisk prowadził do trasy, która po cichu odsyłała na listę, czyli klasyczne „nic się nie stało”. Teraz wiersz ma znacznik, przycisku nie ma, a wejście z zakładki na `/scal/<nazwa>` tłumaczy po polsku, że folder trzeba skopiować z powrotem. To samo przy „Otwórz katalog” |
| Podglądy operatów, których nie ma już w `wyniki/`, kasują się **przy starcie** (`operaty.sprzataj_podglady`) | kasowanie operatu przyciskiem sprzątało po sobie od początku, ale brat **archiwizuje operaty Eksploratorem** i program się o tym nie dowiaduje — PDF-y podglądów zostawały wtedy na zawsze. Podgląd odtwarza się sam przy następnym wejściu na stronę składania, więc pomyłka kosztuje jedną konwersję, a nie utratę danych. Przy okazji: usuwanie operatu kasuje podglądy **po nazwie katalogu**, nie po obiekcie `Path` — operat bywa usuwany z historii wtedy, gdy jego folder już zniknął z dysku |
| W `dane/kopie/` zostaje **pięć ostatnich** kopii, a sprząta się to **przy każdym starcie programu** (`cykl_zycia`) | kopia powstaje przed **każdą** aktualizacją, a wydań bywa kilkanaście dziennie — przy ~1 MB na kopię (u brata z obrębami całej Polski ~5 MB, bo tyle waży wtedy baza) katalog rósłby bez końca; u brata uzbierało się 40 kopii, czyli ~34 MB. Ratunkowa jest zawsze ostatnia: gdy aktualizacja coś zepsuje, widać to od razu, a nie po dziesięciu wydaniach. Limit siedzi w `ILE_KOPII` (`aktualizacja.py`) i `ILE_KOPII_BAZY` (`db.py`) — kopie sprzed migracji schematu sprząta `db`, bo to pojedyncze pliki, a nie katalogi. Kolejność kopii bazy bierze się ze **znacznika czasu w nazwie**, a nie z samej nazwy: w porządku znaków „schemat10” wypada przed „schemat2”, więc od dziesiątego schematu sprzątanie kasowałoby akurat najnowsze, ratunkowe kopie. **Pierwsza wersja sprzątała tylko w `_kopia_zapasowa`, czyli w trakcie aktualizacji — i nie zadziałała** (patrz pułapka 7b): aktualizację wykonuje stary kod, więc sprzątanie ruszyłoby dopiero przy następnej. Porządki na dysku nie mają nic wspólnego z aktualizacją i nie mogą od niej zależeć |
| Wersja schematu bazy w `PRAGMA user_version` + lista `MIGRACJE` | baza u brata to jedyny egzemplarz historii i numeracji; nowy kod na starej bazie musi umieć ją dociągnąć, a nie wywalić się na brakującej kolumnie |
| **Żaden błąd nie wychodzi do przeglądarki po angielsku** — globalne uchwyty w `app/main.py` + `blad.html`, ślad do `dane/bledy.log` | brat nie odróżni `AttributeError` od awarii dysku; ma zobaczyć, co się stało, że jego dane są całe i co ma zrobić. Log to jedyny ślad po awarii, bo okno konsoli zamyka razem z programem |
| TERYT: plik `TERC_Urzedowy` z GUS + obręby z ULDK, **wszystko cache'owane w SQLite** | oficjalna usługa GUS (TERYT ws1) wymaga rejestracji i hasła wysyłanego pocztą przez Urząd Statystyczny — u brata to dyskwalifikacja. Cache jest obowiązkowy, bo w terenie nie ma internetu |
| Obręby dociągane **dla wybranej gminy**, a hurtowo tylko na wyraźne kliknięcie | ULDK oddaje obręby jednej jednostki w jednym zapytaniu (~0,1 s), więc na co dzień nie ma czego pobierać z góry. Przycisk „Pobierz obręby dla całej Polski” (z paskiem postępu) jest dla wyjazdu w teren bez zasięgu: 3240 zapytań, ok. 100 s, 54 tys. obrębów, baza rośnie do ~4,7 MB |
| **Poprawianie operatu nie zużywa numeru** — `?edytuj=<id>` wraca do tego samego katalogu i wpisu w historii | brat będzie poprawiał spis treści i literówki po wygenerowaniu; gdyby każda poprawka brała kolejny numer, numeracja operatów rozjechałaby się w tydzień. „Powiel jako nowy” zostaje osobno, dla kolejnego zlecenia |
| Na stronie głównej tylko szablony z `"glowny": true` | sprawozdanie i protokoły same bez operatu nie istnieją — dokłada się je checkboxem w formularzu. Gdy nikt nie jest oznaczony, pokazujemy wszystkie, żeby świeży zestaw szablonów nie zniknął bez śladu |
| **Dokument, który jest samą pętlą, nie powstaje przy pustej liście** (`"wymaga"` w `.json` szablonu) | wykaz zmian danych budynku bez ani jednego wypełnionego wykazu wychodził jako plik **bez jednej litery**: szedł do konwersji i w składaniu operatu widać go było jako pusty kafelek, po którym nie wiadomo, czy to usterka, czy zapomniane dane. Warunek jest **wpisem w `.json`**, a nie regułą zgadującą po treści pliku — dokument bez `wymaga` zachowuje się dokładnie jak dotąd, a taki, który ma tylko logo i żadnego tekstu, nie zniknie przez pomyłkę. Pominięcie **nie jest ciche**: na stronie operatu staje zdanie, którego dokumentu zabrakło i dlaczego |
| **Poprawianie operatu sprząta dokumenty odznaczone w tej rundzie** (`operaty.usun_dokumenty_programu`) | poprawianie nadpisuje pliki nazwa po nazwie, więc dokument odznaczony w spisie treści (albo pominięty przez `wymaga`) zostawał w katalogu z danymi z poprzedniej rundy — szedł do scalonego PDF-a, choć spis o nim milczał, a przy pustym wykazie program ogłaszał „nie powstał”, mając jego starą wersję na dysku. Sprzątanie zna **wyłącznie nazwy nadawane przez program** (mapy i skany brata zostają), idzie **pod `_BLOKADA_PODGLADU`** — bo wątek podglądów listuje pliki przed blokadą i bez tego odtwarzałby PDF skasowanego dokumentu, a `unlink` pliku otwartego przez Worda dawałby `PermissionError` w środku trasy — i kasuje też podgląd. Dokument, którego wypełnienie **padło**, zostaje: stary plik jest lepszy niż dziura po awarii. Pliku nie do usunięcia (otwarty w Wordzie) nie przemilczamy — ostrzeżenie mówi, że wejdzie do PDF-a |
| **Ta sama sekcja w formularzu, o układzie w dokumencie decyduje znacznik w formatce** — `{%p for %}` daje kolejne strony, `{%tr for %}` kolejne wiersze jednej tabeli | o formie w przeglądarce decyduje **typ pola**, a o dokumencie **znacznik w formatce** — i to są dwie niezależne decyzje. Pole typu `sekcje` daje listę słowników, więc ta sama karta w formularzu może wyjść i jako strona, i jako wiersz — bez nowego typu pola i bez zmian w generatorze. Wykaz działki przeszedł tak z `{%tr for %}` (wiersze jednej tabeli) na `{%p for %}` (strona na działkę, 19.08.2026) **bez ruszania formularza** — wymieniła się sama formatka |
| **Wykaz działki wygląda dokładnie jak wykaz budynku: jedna działka = jedna strona** (decyzja z 19.08.2026, druga tego dnia) | poziomy układ z trzynastoma kolumnami zastąpiła najpierw pionowa tabela po dwa wiersze na działkę, ale brat obejrzał wydruk i wybrał to, co zna z wykazu budynku: atrybut w wierszu, dwie kolumny stanów, osobna strona na każdą działkę, numer działki w nagłówku **swojej** strony. Formatkę buduje z formatki budynku `narzedzia/utworz_wykaz_dzialki.py` — jeden wzorzec na oba dokumenty, więc nie rozjadą się przy następnej poprawce. Numer działki jest **podpolem każdego wykazu** (`dzialka`), a nie polem operatu: skoro każda działka ma własną stronę, to i własny numer. Nazywa się „Działka”, bo identyfikatorem jest dopiero całość — obręb, kropka i numer |
| **W wykazie działki OFU, OZU, OZK i PPU stoją obok siebie** (decyzja z 20.08.2026) | jeden użytek to komplet czterech wartości, a przy PPU jako osobnym, czwartym wierszu tabeli czytało się je w dwóch odległych miejscach — nie było widać, która powierzchnia należy do której klasy. Teraz każdy stan dzieli się na cztery podkolumny, a jeden użytek to jedna linijka we wszystkich naraz. Wiersze bez podziału (numer działki, pole powierzchni ewidencyjnej) mają wartość scaloną przez cztery podkolumny. Tabela ma **tę samą szerokość co tabela wykazu budynku** (8931 twipów) — oba dokumenty leżą w operacie obok siebie. Ten sam układ ma **formularz i strona operatu**: podpole dostaje `podkolumna` obok `wiersz` i `kolumna`, a `Pole.podkolumny` opisuje podział — dzięki temu wpisuje się tam, gdzie potem się czyta, i da się zestawić okiem formularz z gotowym dokumentem |
| **Stan nowy różny od dotychczasowego wchodzi do wykazu na czerwono i grubo** (`generator._zaznacz_zmiany`) | tak brat zaznaczał to dotąd ręcznie w Wordzie i po tym ośrodek czyta, co się zmieniło. Sygnałem jest `{{r … }}` w formatce — podmieniamy **tylko** te klucze, dla których dana formatka ma znacznik RichText, bo RichText w miejscu zwykłego `{{ }}` daje plik, którego Word nie otworzy (pułapka po `app/tekst.py`). Wpis tam, gdzie było pusto, to zmiana; puste pole w stanie nowym **nie** — brak wpisu nie znaczy „wykreślono”. Czerwień ta sama co numeru roboty (`FF0000`). **Jednostką zmiany jest wiersz tabeli, nie pojedyncza komórka** (decyzja z 24.08.2026): użytek to komplet OFU, OZU, OZK i PPU, więc gdy zmieni się choć jedna z tych wartości, cały stan nowy w tym wierszu idzie na czerwono. Przy znakowaniu komórka po komórce brat musiał dopisywać resztę ręcznie w Wordzie — wykaz z jedną czerwoną klasą wśród czarnych sąsiadów wygląda na pomyłkę. Grupę wyznacza **formatka**: klucze złapane w jednym `w:tr` to jedna rzecz, więc wiersze z jedną parą (wykaz budynku) zachowują się jak dotąd i nie trzeba niczego wpisywać do kodu |
| **OFU, OZU, OZK i pole powierzchni użytków są wielolinijkowe** (`typ: "textarea"` w podpolu), a **puste linijki na początku wartości zostają** (`_przytnij_wielolinijkowe` w `main.py`) | jedna działka bywa podzielona na kilka użytków i w wykazie stoją jeden pod drugim, po jednej wartości w linijce. Do dokumentu wchodzą tak samo: `\n` w `<w:t>` Word i LibreOffice łamią jak `<w:br/>` — na tym samym opiera się opis przebiegu prac. Puste linijki nie są śmieciem: brat zsuwa nimi wpis do właściwego wiersza sąsiedniej kolumny (zmiana dotycząca dopiero drugiego użytku) — `strip()` zjadał je po cichu. Ogonowe entery ucinamy nadal, a `\r\n` z przeglądarki schodzi do `\n`. **Komórki tych pól są w formatce wyrównane do góry** (prośba brata, 19.08.2026): środkowanie w pionie rozjeżdżało kolumny przy różnej liczbie linijek — krótsza pływała i linijki nie trzymały poziomu; ogonowych enterów nie trzeba dzięki temu w ogóle. **O wyrównaniu w pionie decyduje treść, nie formatka** (`generator.wyrownaj_komorki_stanow`, po wypełnieniu, przed zapisem): wiersz, w którym któraś komórka stanu ma kilka linijek, idzie do góry — inaczej krótsza kolumna pływa i puste linijki, którymi brat dosuwa wpis do właściwego użytku, przestają cokolwiek znaczyć. Wiersz z jedną wartością po każdej stronie wraca na środek, bo przy górnej krawędzi liczba nie trzymała poziomu z nazwą atrybutu obok (etykieta bywa dwuwierszowa). Formatka nie ma jak tego wiedzieć — liczba linijek jest w danych |
| **Powtarzalna sekcja pól (`typ: "sekcje"`) zamiast wiersza tabeli** — wykaz zmian danych budynku | w jednym operacie bywa kilka wykazów, a każdy to 15 atrybutów w dwóch stanach. Jako pole `tabela` miałby **30 kolumn** i nie dałoby się go wypełnić. Powtarzamy więc komplet pól: jedna karta w formularzu = jeden wykaz = jedna tabela w gotowym pliku. Dane wychodzą w tym samym kształcie co z tabeli (lista słowników), więc `{%p for %}` w Wordzie obsługuje jedno i drugie tak samo. Wykazy jadą **do jednego pliku**, kolejne od nowej strony — łamanie stoi w `{%p if not loop.last %}`, bo po ostatnim zostawiałoby w operacie pustą kartkę |
| **Spis treści jest jedynym włącznikiem dokumentu** (`"dokumenty"` w polu `wybor_wielokrotny`) | pozycja w spisie treści i checkbox „Wygeneruj” w karcie dokumentu pytały o to samo dwa razy i dało się je ustawić sprzecznie — dokument wymieniony w spisie, a pliku brak (albo odwrotnie). Teraz zaznaczenie pozycji **włącza pola tego dokumentu** (`aktywne_gdy: "spis_tresci:<pozycja>"`, obsługiwane przez istniejący mechanizm bez zmian w JS) **i** uruchamia jego wygenerowanie. Szablon wskazany w mapowaniu przestaje się pokazywać w karcie „Inne dokumenty”, żeby nie dało się go włączyć w dwóch miejscach. „Sprawozdanie techniczne” zniknęło z `zawsze` — na stałe zostaje sam spis treści |
| Pole typu `dokumenty` z listą `tylko` — osobna karta na każdy dokument | opcje sprawozdania stały pod wspólną listą checkboxów i wyglądały, jakby dotyczyły ostatniej pozycji. Teraz każdy dokument ma kartę: checkbox „czy generować” i pod nim jego opcje. Pole bez `tylko` zbiera resztę, więc nowy szablon nadal pokazuje się sam — w karcie „Inne dokumenty” |
| Kilka dokumentów naraz: pole typu `dokumenty` w formularzu, lista brana z plików w `szablony/` | operat to kilka plików Worda z tymi samymi danymi. Dodatkowe szablony wypełnia `generator.dopisz_dokument` **tym samym kontekstem**, więc numer operatu jest ten sam, a `auto_numer` nie sięga po kolejny z licznika. Lista jest świadomie niezależna od spisu treści — spis mówi, co w operacie jest, także rzeczy spoza programu |
| **Jeden operat = jeden katalog w `wyniki/`**, nazwany numerem operatu — numer ma postać `001/2026` (tak czyta go ośrodek), a katalog `001.2026` — ukośnik zamieniamy na **kropkę**, bo Windows go w nazwie folderu nie przyjmie, a myślnik czytał się gorzej; robi to `operaty.nazwa_katalogu`; scalony PDF nazywa się dokładnie jak numer roboty | brat i tak dokłada do operatu mapy i szkice Eksploratorem, a przepisy wymagają, żeby gotowy plik nazywał się numerem KERG. Katalog opisuje `operat.json`, żeby przeżył skopiowanie na inny dysk i utratę bazy |
| **Wynik składania nie wraca w odpowiedzi na POST** — POST przekierowuje na stronę układania z komunikatem, a PDF otwiera się z linku `target="_blank"` | formularz z `target="_blank"` bywa blokowany (potwierdzone w przeglądarce podglądu Claude Code: kliknięcie „Złóż PDF” nie robiło nic). Dla brata „nic się nie stało” to najgorszy możliwy objaw; link kliknięty przez człowieka nie jest blokowany nigdy. PDF-y dla nowej karty (złożony operat, PDF pisma, kopia pisma) idą z `Cache-Control: no-store` (`main._pdf_do_karty`), tak jak miniatury: odpowiedź z samym `Last-Modified` Chrome i Edge trzymają jako „świeżą” przez 10% wieku pliku i drugi raz w ogóle nie pytają serwera — operat złożony przedwczoraj, poprawka, „Złóż PDF” i „Otwórz PDF” pokazywały przez kilka godzin dawny PDF (sprawdzone na Chrome 159). Pliku, którego nie da się przeczytać, nie podajemy: `FileResponse` wysyła nagłówki, zanim otworzy plik, więc karta dostawała „200” i zerwane połączenie — teraz dostaje polską stronę z prośbą o zamknięcie czytnika |
| Podglądy PDF robione **z wyprzedzeniem, w tle**, i **wsadowo** — jedno uruchomienie konwertera na komplet dokumentów | najdroższy jest start Worda, nie sam dokument: cztery pliki osobno to cztery starty. Zmierzone na LibreOfficie: 3,55 s → 1,17 s (67% mniej), na Windowsie zysk większy, bo Word startuje wolniej. Konwersja rusza zaraz po wygenerowaniu, więc do wejścia na stronę składania zwykle jest już po wszystkim |
| Miniatury stron przez `pypdfium2` + `Pillow`, renderowane na serwerze | brat układa kolejność myszą, więc musi widzieć, co przeciąga. Renderowanie w przeglądarce oznaczałoby kilkanaście ramek z czytnikiem PDF, które połykają zdarzenia myszy; `pypdfium2` to jedno koło z pip, bez niczego do instalowania w systemie |
| Wygląd formatek nakłada **skrypt** (`ujednolic_wyglad.py`), a nie ręka w Wordzie | dokumenty operatu mają wyglądać jak komplet, a formatki przychodzą pojedynczo i przez lata; ręczne pilnowanie kroju, logo i stopki w każdym pliku z osobna nie ma szans się utrzymać. Skrypt rozpoznaje role akapitów po tym, co w pliku zastaje, więc działa też na formatkach dołożonych później |
| **Skrypt ustala hierarchię, brat ustala akcenty.** `ujednolic_wyglad.py` narzuca już tylko krój, rozmiary tytułu/nagłówka/tekstu, logo i stopkę. Nie rusza: pogrubień (w treści, w etykietach, w tabelach), wyrównania akapitów, rozmiarów w tabelach ani tabulatorów poza wyrównywanym blokiem | ta lista rosła kosztem **czterech** wpadek — skrypt po kolei kasował bratu pogrubienia w treści, pogrubienia etykiet, wybrany rozmiar nagłówka („Spis treści” 11 → 12 pt) i wcięcie zrobione pięcioma tabulatorami. Za każdym razem jego świadomy wybór brałem za niespójność do naprawienia, a poprawianie tego w Wordzie nic nie dawało, bo skrypt cofał to przy następnym uruchomieniu. Zasada: **jak się wahasz, czy coś ujednolicić — nie ujednolicaj**. Jedyny wyjątek to czerwony numer roboty, zawsze pogrubiony |
| **Jedna stopka, przepisywana z `spis_tresci_wzor.docx`** do pozostałych formatek | każda formatka przychodzi z własną kopią firmówki i drobne różnice same się w nich zalęgają: raz kreska jest obramowaniem akapitu, raz wklejonym obrazkiem, raz nazwa ulicy jest z wielkiej litery, raz z małej. Przystanki kolumn liczą się z szerokości **danej** strony — do 19.08.2026 wykaz działki był poziomy i to on wymusił liczenie zamiast wpisania na sztywno |
| Kolumna wartości w blokach „Etykieta: wartość” liczona z **pomiaru najdłuższej etykiety** prawdziwym plikiem czcionki | przystanek wzięty „na oko” albo wpisany na sztywno prędzej czy później wypada przed końcem etykiety — wtedy tabulator ją przeskakuje i ląduje na przypadkowym przystanku domyślnym. Tak właśnie rozjeżdżał się nagłówek wykazów. Mierzy `PIL.ImageFont` po pliku Calibri/Carlito |
| **Bez pliku czcionki skrypt odmawia pracy**, zamiast szacować z liczby znaków | oszacowanie wychodzi inne niż pomiar — zmierzone na obu wykazach: przystanek 3781 → 4371 twipów, czyli kolumna wartości przesunięta o ponad centymetr. Skrypt wypisywał przy tym zwykłe „kolumny: 4” i zapisywał plik, więc uruchomienie go na maszynie bez Calibri/Carlito po cichu przestawiało formatki, których nikt nie prosił o zmianę. Na Linuksie: `sudo apt install fonts-crosextra-carlito` |
| **Calibri**, nie Bahnschrift | Bahnschrift jest tylko na Windowsie i nie ma odpowiednika na Linuksie, więc podglądy PDF u autora łamały się inaczej niż dokumenty u brata. Calibri ma metrycznie zgodne Carlito (`fonts-crosextra-carlito`) — ten sam plik łamie się tak samo po obu stronach |
| **Bez numeracji stron**, jedna stopka na wszystkich stronach i we wszystkich dokumentach | operat i tak jest sklejany z kilkunastu plików w jeden PDF, więc numer strony pojedynczego dokumentu nic nie znaczy, a wprowadza w błąd. Uwaga: pole z numerem siedziało też w **nieużywanej** stopce stron parzystych i wróciłoby przy pierwszej zmianie ustawień — dlatego skrypt nadpisuje wszystkie trzy stopki |
| W wykazie zmian działki numer za kropką wstawia **podpole `dzialka`** — `[{{ polozenie_obreb_teryt }}.{{ dzialka.dzialka }}]`, po jednym w każdej karcie | decyzja zmieniana dwa razy 19.08.2026: najpierw znacznik kończył się kropką i brat dopisywał numer ręcznie w Wordzie; potem numer dostał **jedno pole na cały wykaz** (`wykaz_identyfikator_dzialki`); odkąd każda działka ma własną stronę, tamto pole **zniknęło**, a numer jest podpolem karty — każda strona nosi swój. Nadal **nie jest** tym samym co `{{ nr_dzialki }}` z „Położenia”: tamto opisuje robotę, to konkretny wykaz. Puste podpole zostawia samą kropkę, numer dopisuje się wtedy w Wordzie. Stary klucz w danych operatu sprzed zmiany nigdy nie wraca do formularza — pokazuje się już tylko w „Pozostałych danych” |
| **Liczniki pracy liczą zdarzenia w bazie, a nie pliki na dysku** (`app/statystyki.py`, tabela `zdarzenia`) | pierwsza wersja liczyła zawartość `wyniki/` i myliła się w obie strony: brat przenosi gotowe operaty na dysk archiwalny, więc licznik cofałby się do zera mimo setki zrobionych robót, a pliki, które sam dokłada do katalogu (mapy, skany, wypisy), wpadały jako „wygenerowane przez program”. Baza jest właściwym miejscem, bo `dane/` przeżywa aktualizacje, trafia do `dane/kopie/`, a `SET ile = ile + 1` jest niepodzielne — plik JSON gubiłby zliczenia przy dwóch kartach naraz |
| Statystyki jadą do **arkusza Google** (Apps Script), a nie do Google Analytics ani własnego serwera | do trzech liczb GA4 to armata na muchę: raporty opóźnione o dobę, a odczytanie „ile łącznie” upierdliwe. Arkusz **jest** panelem — autor otwiera go na telefonie i ma tabelę oraz wykres bez pisania frontendu. Endpoint to ~15 linii Apps Scriptu, hostingu zero |
| Wysyłamy **sumy od początku, nie przyrosty** (`app/raport.py`) | zgubiony pakiet nic nie kosztuje, bo następny niesie pełną prawdę — nie ma po co budować kolejki, ponawiania ani potwierdzeń. Przy przyrostach każde nieudane wysłanie gubiłoby dane bezpowrotnie. Raz na uruchomienie, w wątku, z krótkim limitem czasu; wyłącznik `GENERATOR_BEZ_STATYSTYK=1` gasi to bez wydawania nowej wersji |
| Adres i token wysyłki są **jawne w repozytorium** | repo jest publiczne, więc i tak by wyciekły — token jest sitem na przypadkowe boty, a nie zabezpieczeniem. Chroni to, że **sam arkusz zostaje prywatny**. Przy dwóch instalacjach śmieciowy wiersz kasuje się ręcznie |
| Etykieta instalacji: plik → **nazwa komputera** → dopisek „kopia robocza” | bez nazwy komputera wszystkie nieopisane instalacje wyglądają w arkuszu tak samo i trzeba je rozróżniać po losowym identyfikatorze. Nazwa idzie w polu `etykieta`, więc arkusz ani skrypt nie wymagają zmian. `platform.node()`, a **nie** `socket.getfqdn()` — ten drugi odpytuje DNS i przy kiepskiej sieci potrafi zawisnąć. Kopia robocza gita dokłada sobie dopisek, więc maszyna deweloperska nadal oznacza się sama. Uwaga: nazwa komputera zwykle zawiera imię właściciela (`Kuba-PC`), czyli **jest daną osobową** — dlatego mówi o niej wprost pomoc i opis wydania, a `dane/etykieta.txt` pozwala ją nadpisać |
| Historia liczników odtwarzana **raz** przy pierwszym starcie nowej wersji (`zasiej_z_historii`) | brat ma już kilkadziesiąt operatów; licznik od zera wyglądałby na zepsuty. Operaty odtwarzamy z tabeli `dokumenty` (pamięta też te zarchiwizowane), dokumenty i PDF-y z katalogów jeszcze obecnych w `wyniki/` — i **tylko pliki o nazwach nadawanych przez program**, żeby jego własne nie wpadły nawet ten jeden raz |
| **Własne formatki użytkownika leżą w `dane/szablony/<kategoria>/`, nigdy w `szablony/`** (`app/warianty.py`) | `szablony/` jest lustrzane — plik, którego nie ma w repozytorium, znika u brata przy najbliższej aktualizacji. Jego własna formatka wyparowałaby bez śladu, a on dowiedziałby się o tym dopiero po operacie zrobionym ze standardowego wzoru. `dane/` jest nietykalne i wchodzi do kopii zapasowej. **Kategoria** (rodzaj dokumentu) decyduje, jakie pola ma formularz, **wariant** podmienia tylko wypełniany plik — dzięki temu wybór może stać na dole formularza i niczego nie przeładowuje. Wariant z nieznanym znacznikiem dostaje ostrzeżenie przy wgrywaniu, nie blokadę: formatka różniąca się jednym polem to najczęstszy przypadek, a nie błąd |
| **Tabele wykazów zostają z prostymi rogami** (sprawdzone 20.08.2026) | zaokrąglonych krawędzi tabeli w OOXML **nie ma** — Word takiej właściwości nie zna. Jedyne obejście to zdjąć tabeli zewnętrzne krawędzie i narysować dookoła zaokrąglony prostokąt (`prstGeom prst="roundRect"`), zakotwiczony bezwzględnie względem strony. Makieta wyszła ładnie, ale kształt **nie trzyma się tabeli**: jej wysokość zależy od liczby linijek użytków (zmierzone: 100 pt przy trzech, 93,5 pt przy jednym), więc rozmiar ramki trzeba by wyliczać przed rozłożeniem tabeli przez Worda, a każde niedoszacowanie widać jako ramkę odsuniętą od treści. Do tego kształt jest ruchomy w formatce, którą brat sam edytuje. Odrzucone przez niego po obejrzeniu PDF-a |
| **Dane stałe usunięte z programu** — nazwisko, uprawnienia, pieczątka firmy | brat woli mieć je wpisane na sztywno w swoim szablonie Worda; to i tak nie zmienia się między robotami, a jeden ekran mniej to jeden ekran mniej do tłumaczenia. `db.wczytaj_ustawienia` i `zrodlo: "ustawienia"` zostają w kodzie, ale bez interfejsu |
| **Wygląd w stylu Androida (Material 3 Expressive), wersja „B · Ekspresyjny”** (decyzja brata z 23.09.2026) | autor pokazał bratu trzy propozycje w PDF-ach — obecny wygląd obok każdej z nich — i brat wybrał B. **Układ stron i wszystkie przyciski zostały na swoich miejscach**, zmienił się tylko strój: palety tonalne zamiast kresek, pływający pasek u góry, lista operatów z segmentów jak Ustawienia w telefonie, przyciski-pastylki zmieniające kształt pod kursorem, ikony w głównych przyciskach. Dokumentów to nie dotyka i zostało to sprawdzone na efekcie: ten sam operat (prawdziwe formatki, LibreOffice) wygenerowany starym i nowym kodem dał pliki Worda identyczne w każdej części archiwum bajt w bajt, a złożony PDF i podglądy identyczne w tekście i w obrazie każdej strony — także przy wybranym kolorze innym niż domyślny |
| **Kolor programu: sześć motywów w Ustawieniach, zapisany w `dane/motyw.txt`, a nie w tabeli `ustawienia`** (`app/wyglad.py`) | cztery kolory brat widział w PDF-ie z propozycją i chciał je mieć do wyboru; morski i grafitowy doszły, bo prosił o sześć. **Tabela `ustawienia` odpada**, bo `generator.przygotuj_kontekst` zaczyna od `dict(ustawienia)` — każdy klucz stamtąd trafia do danych formatek Worda, a kolor okna nie ma prawa dotknąć dokumentu. Plik obok bazy daje to z samej budowy; przy okazji strona błędu pokazuje się w kolorze nawet przy uszkodzonej bazie, a zepsuty plik daje po prostu kolor domyślny. Motyw to klasa `motyw-*` na `<body>`, kolory siedzą w `style.css` jako zmienne — nowy motyw to jeden blok kolorów i wpis w `MOTYWY`, a to, że oba miejsca się zgadzają, pilnuje test. Napis w kolorze akcentu na jasnym kontenerze ma kontrast co najmniej 4,5:1 w każdym motywie — dlatego niebieski akcent (`#1759cc`) jest ciemniejszy niż niebieski logo |
| **Krój Google Sans Flex jako plik w programie** (`app/web/static/czcionki/`, licencja SIL OFL w `OFL.txt`) | to krój Androida i spora część „androidowego” wyglądu (oś ROND zaokrągla nagłówki). Z pliku, a nie z Google Fonts, bo w terenie nie ma internetu. Dwa pliki woff2 — łacina podstawowa i rozszerzona (w niej są polskie litery), razem ok. 107 KB — pobrane raz z Google Fonts z osiami ROND i wght; przeglądarka ładuje drugi tylko wtedy, gdy na stronie są takie litery |
| **Kafelki przy składaniu PDF-a mają równą wysokość — nazwa pliku zawsze w dwóch linijkach** (`line-clamp`, pełna nazwa w `title`) | kafelek z długą nazwą był wyższy od sąsiadów, a przyciski obrotu skakały z kafelka na kafelek — brat zgłosił to przy składaniu operatu. Dłuższa nazwa kończy się wielokropkiem, całą widać w dymku po najechaniu myszą. Pilnuje tego **pierwszy test w przeglądarce** (`tests/test_przegladarka.py`: stronę z serwera testowego rozkłada Chrome bez okna i mierzy kafelki) — sam HTML tego nie pokazuje |
| **Ikony w przyciskach to SVG wstawiane w HTML przez makro w szablonie** (`app/web/templates/_ikony.html`, w szablonach `{% from "_ikony.html" import ikona %}` i `{{ ikona('nazwa') }}`) | biorą kolor napisu przycisku, więc same pasują do motywu, i działają bez internetu. Tylko przy głównych przyciskach (Nowy operat, Zapisz, Złóż PDF, przyciski strony składania) — przy operatach na liście ich nie ma, bo wiersz przestałby się mieścić. **Makro, a nie funkcja z Pythona** (pułapka 33): funkcja w `env.globals`, której stary proces nie zna, wywracała mu każdą stronę po aktualizacji. Kliknięcie w kreskę ikony trafia w rysunek, a nie w przycisk, dlatego skrypty pytają o przycisk przez `closest('button')`, a `.ik` ma `pointer-events: none` — bez tego obrót kafelka po cichu nie działał. Nieznana nazwa daje pusty rysunek, więc każde wywołanie `ikona('…')` sprawdza test |
| **Lista operatów w wąskim oknie: przyciski schodzą niżej, strona nie przewija się w bok** (`@media (max-width: 1060px)` w `style.css`) | brat pracuje czasem z programem na pół ekranu, obok Worda albo mapy. Luźniejszy wygląd B z długim numerem roboty wypychał listę za prawą krawędź, a węższe okno dostawało poziomy pasek przewijania całej strony. W węższym oknie kolumna akcji bierze całe wolne miejsce, a trzy pierwsze kolumny tylko tyle, ile potrzebują — inaczej tabela rozdzielała luz po równo i przyciski rozsypywały się na trzy piętra obok pustego miejsca. Godzina schodzi pod datę (dwa kawałki bez łamania, nigdy na dywizie), a „Otwórz katalog \| Popraw \| Powiel” jest spięte w `.grupa` i schodzi do drugiej linijki w całości. Poniżej 860 px grupa też może się złamać — mieści się do ok. 830 px, a Windows zabiera jeszcze 17 px na pasek przewijania. Zaokrąglenia liczą się po dzieciach grupy, więc zgadzają się też w wierszach bez któregoś przycisku. Mierzy to `tests/test_przegladarka.py` |
| **Numer operatu wpisany z ręki, który ma już inny operat, nie przechodzi** (strażnik w `POST /generuj`) | nowy operat z cudzym numerem wchodził do katalogu tamtego: przepisywał mu `operat.json` i dokumenty, brał jego mapy i skany za swoje, a „Usuń” jednego kasowało potem katalog obu. Zajęty jest numer z katalogiem w `wyniki/` **albo z wpisem w historii** — operat przeniesiony do archiwum nie ma już katalogu, ale numer nadal jest jego. Numer z licznika jest zawsze świeży (wiersz niżej), więc pilnujemy tylko wpisanego; poprawka z numerem **własnego** operatu to nie zderzenie. Katalog bez `operat.json` (założony przez brata z góry, z mapami na nową robotę) nie jest cudzym operatem — numer z ręki trafia do niego jak dotąd. Z tego samego powodu „Powiel” nie przenosi już numeru wpisanego kiedyś z ręki: numer z licznika w danych i tak nie siedział, ale ręczny siedział i szedł do nowego operatu |
| **Plik otwarty w innym programie to komunikat, co zamknąć — nie awaria** | na Windowsie dokument otwarty w Wordzie i złożony PDF otwarty w czytniku blokują zapis (`PermissionError`). Dotąd „Popraw” szło przez komunikat o literówce w formatce (brat szukał błędu w szablonie, zamiast zamknąć Worda), a składanie kończyło się ogólną stroną błędu. **Usuwanie** zaczyna od zmiany nazwy całego katalogu: Windows odmawia jej, gdy w środku coś jest otwarte, a wtedy jeszcze nic nie zniknęło — `rmtree(ignore_errors=True)` zostawiał pół katalogu, często już bez `operat.json`, i kasował wpis z historii. Formatka dodatkowa, która się nie wczytuje, i plik, którego już nie ma przy składaniu, to ostrzeżenia, a nie wywrócona trasa. Na Linuksie blokadę udaje w testach atrybut „tylko do odczytu” (`tests/test_zderzenia.py`); prawdziwą trzeba raz zobaczyć na Windowsie (lista przed wydaniem) |
| **Licznik nigdy nie wydaje numeru nie większego niż najwyższy znany** (`generator.najwyzszy_znany_numer` → `db.nastepny_numer(co_najmniej=…)`) plus **ostatnia zapora** w `operaty.zaloz(nowy=True)` | licznik wiedział tylko o numerach, które sam wydał. **Nie trzeba było utraty bazy**: wystarczyło raz wpisać numer z ręki wyżej niż licznik, a licznik po dojściu do niego wchodził do cudzego katalogu, nadpisywał mu opis i spis treści, a w historii dwa wpisy z tym samym numerem wskazywały jeden katalog (odtworzone w teście, zanim powstała poprawka). Po utracie bazy to samo działo się już z 001. Teraz kolejny numer to jeden więcej niż najwyższy numer z bieżącego roku z licznika, z historii (także operaty w archiwum) i z katalogów w `wyniki/` (także skopiowanych z innego komputera); rozpoznaje je wzorzec pola (`{numer3}/{rok}`), więc „12/2026” bez zer też się liczy. **Świadomie „od najwyższego”, a nie „pierwszy wolny”** (decyzja z 23.09.2026): po ręcznym 050 licznik idzie od 051 i zostawia lukę, ale luka nic nie psuje, a „pierwszy wolny” po utracie bazy wydałby drugi raz numer operatu z archiwum. Szary numer w pustym polu liczy się tak samo. Katalog bez `operat.json` (założony z góry przez brata) się nie liczy — trafi do niego operat z tym numerem, jak dotąd. Strażnik numeru z ręki porównuje **po wartości** tym samym parserem (`generator.klucz_numeru`), bo „1/2026” obok „001/2026” to osobne katalogi, ale dla ośrodka jeden numer. Więcej niż sześć cyfr to literówka, nie numer — takich parser nie bierze (SQLite nie zmieściłby liczby i każdy następny operat padałby na przepełnieniu). Skoro przeskok jest nieodwracalny, formularz **pyta** (`confirm`), gdy numer z ręki jest o ponad 20 wyższy niż kolejny wolny — literówka „0122” zamiast „012” przesunęłaby numerację na resztę roku — ale tylko przy zmienionym polu, w tym samym roku i dla numeru do sześciu cyfr (inaczej licznika nie przesuwa i pytanie kłamałoby); odmowa zatrzymuje wysyłkę w całości (`stopImmediatePropagation`), inaczej blokada podwójnego „Zapisz” uznałaby formularz za wysłany. Katalogi licznik czyta po samych nazwach (katalog nazywa się numerem), bez otwierania każdego `operat.json` — to się dzieje przy każdym otwarciu formularza; opis czyta tylko dla katalogu, którego nazwa numerem nie jest („005.2026 Kowalski” po archiwizacji, kopia „- Kopia”). Zapora: nowy operat nigdy nie wchodzi do katalogu, w którym leży cudzy `operat.json` — rzuca `KatalogZajety`, niczego nie nadpisuje i oddaje numer. Przy okazji wyszło, że nieudany zapis nowego operatu zostawiał katalog z samym opisem (na liście jako „spoza historii”); `operaty.wycofaj_nowy` sprząta teraz to, co założył `zaloz` |
| **Zmiana numeru przy „Popraw” przenosi cały katalog** (`operaty.przenies`, `db.przenies_operat`) | dotąd poprawka z nowym numerem zakładała katalog obok: dokumenty szły do nowego, mapy brata zostawały w starym, historia mówiła stary numer i wskazywała nowy katalog, a na liście stały dwa wiersze ze starym numerem i żadnego z nowym. Teraz katalog zmienia nazwę w całości (z plikami brata, `operat.json`, ułożeniem kafelków i podglądami), **przed** wypełnianiem dokumentów — plik otwarty w Wordzie blokuje na Windowsie zmianę nazwy katalogu, a wtedy lepiej nie ruszyć niczego (formularz wraca z danymi i mówi, co zamknąć). Nowy numer idzie za katalogiem od razu — do historii, do `operat.json` (`operaty.ustaw_numer`) i do danych formularza, jeśli numer był wpisany z ręki — a formularz po błędzie pokazuje już nowy numer. Bez tego padnięte wypełnianie zostawiało `operat.json` ze starym numerem i następne zwykłe „Popraw” (puste pole) zakładało katalog obok, czyli rozbijało operat drugi raz; numer z ręki wracał do pola i przenosił katalog z powrotem. Katalog o nowej nazwie, który już istnieje, blokuje zmianę (dwóch katalogów nie łączymy) — a komunikat **nie radzi go usuwać**, bo to zwykle folder brata z mapami na inną robotę. Podpowiedź pod polem przy poprawianiu mówi teraz prawdę: puste pole zostawia numer. Złożony PDF jedzie z katalogiem pod tą samą nazwą, ale ma w środku dawny numer — strona operatu mówi, żeby złożyć go jeszcze raz |
| **Stary złożony PDF po zmianie numeru roboty jest usuwany, a nazwy złożonych PDF-ów program pamięta** (`operat.json` → `zlozone`) | kafelkiem nie był tylko PDF nazwany **obecnym** numerem roboty, więc po „Popraw” z nowym numerem stary złożony operat stawał się zwykłym kafelkiem, włączonym jak każdy — i cały wchodził do nowego PDF-a (na próbie 4 strony zamiast 2). Stary plik i tak jest nieaktualny (dawny numer i dawne dokumenty w środku), więc go usuwamy i mówimy o tym na stronie operatu — ale **dopiero po udanym zapisie dokumentu** (`operaty.usun_stary_wynik` w `main.generuj`): kasowany w `zaloz` znikał także wtedy, gdy poprawka padła (spis treści otwarty w Wordzie), a wiadomość przepadała razem z nią. Który plik jest „stary”, liczymy z numeru roboty, jaki **poprawiany wpis** miał w historii — nie z `operat.json`, bo ten bywa cudzy (wspólny katalog po dawnych błędach) i kasowalibyśmy PDF innego operatu — i usuwamy go **raz**, przy tej poprawce, która numer zmienia: wersja odłożona potem przez brata pod tą nazwą (np. wysłana do ośrodka) zostaje. `zlozone` **tylko ukrywa** kafelki, nic z niego nie jest kasowane — `zaloz` dopisuje tam stary wynik, więc nie jest kafelkiem także wtedy, gdy usunąć się go nie da (otwarty w czytniku), i także po złożeniu operatu pod nowym numerem. `zaloz` przepisuje `operat.json` od nowa i **musi przenosić `zlozone`**, jak `uklad`, `notatka` i `osobne_pdf`. Nie obejmuje starych PDF-ów, które już leżą w katalogach po takiej zmianie sprzed tej poprawki — tych program nie odróżni od plików brata |
| **Dwa wpisy w historii z jednym katalogiem: katalog należy do jednego z nich** (`main._wlasciciel_katalogu`) | tak zostawiały dane dawne błędy numeracji — licznik wchodził do cudzego katalogu, a numer wpisany z ręki mógł trafić w numer operatu z archiwum. Właścicielem jest wpis, którego numer roboty stoi w `operat.json` katalogu (przy remisie najnowszy — on zapisywał ostatni). Własność zapisuje się w `operat.json` jako **numer wpisu** (`wpis`: `zaloz` przy poprawianiu — przed dokumentem, bo własność sprawdza się wcześniej — i `operaty.oznacz_wpis` po zapisaniu nowego operatu) i to on rozstrzyga pierwszy: sam numer roboty zmienia się przy poprawianiu, więc nieudana poprawka przerzucała własność na drugi wpis. Na innym komputerze numer wpisu wskazuje obcą bazę: zwykle nie pasuje do żadnego z tutejszych wpisów i się nie liczy, a gdy wskazuje **inny, istniejący** wpis, katalog jest cudzy także wtedy, gdy w historii wskazuje go tylko jeden wpis — tak wygląda katalog skopiowany z laptopa na miejsce operatu, który tu poszedł do archiwum, i „Popraw” tutejszego nadpisałby tamten. „Popraw” **nie-właściciela** bez zmiany numeru dostaje odmowę z podpowiedzią kolejnego numeru, pod którym **nie ma jeszcze katalogu** (dotąd kasował tamtemu złożony PDF i nadpisywał opis i dokumenty), a z nowym numerem dostaje **własny** katalog — cudzego nie przenosi (dotąd przenosił mapy i skany tamtego pod swój numer) i nie wchodzi do katalogu, który już istnieje: literówka „001/2026.” to po zamianie na nazwę ten sam wspólny katalog, a folder założony przez brata z góry to mapy innej roboty. Własność ustala się **przed** strażnikiem numeru, który dla nie-właściciela nie uznaje wspólnego katalogu za „własny”. Właściciel zmieniający numer przenosi katalog w całości — także z plikami, które drugi wpis miał tam sprzed błędu — więc strona operatu mówi, który operat stoi teraz „w archiwum”. „Usuń” wpisu ze wspólnym katalogiem zdejmuje **sam wpis**: dwa wiersze z jednym numerem aż proszą, żeby jeden usunąć, a kasowanie katalogu zabrałoby i tamten operat; pytanie na liście mówi to wprost. Nowe dane takiego stanu już nie wytworzą (licznik i strażnik wyżej) |
| **Aktualizacja jest cała albo wcale** (`aktualizacja._zablokowane`, `_przywroc`, `WERSJA` kopiowana na końcu) | kopiowanie szło plik po pliku i wywracało się na pierwszym, którego nie dało się nadpisać — zwykle na formatce otwartej w Wordzie. Zostawało `app/` już nowe, a `WERSJA` i `requirements.txt` stare: program startował z nowym kodem bez nowych bibliotek, a komunikat mówił „nic nie zostało zepsute”. Teraz **przed** kopiowaniem sprawdzamy, czy każdy plik do nadpisania (i do skasowania w lustrzanym `szablony/`) da się otworzyć do zapisu — Windows odmawia tego dokładnie wtedy, kiedy odmówiłby nadpisania — i przy blokadzie nie ruszamy niczego, a komunikat mówi, który plik zamknąć. Kopia zapasowa powstaje dopiero wtedy, gdy naprawdę kopiujemy (brat przy otwartym Wordzie potrafi uruchomić program kilka razy pod rząd). Kopiowanie, które padnie w połowie z innego powodu (pełny dysk, antywirus), wraca do kopii zrobionej przed chwilą. `WERSJA` idzie na sam koniec: przerwanie, które nie zdąży posprzątać (zamknięte okno, zanik prądu), zostawia stary numer, więc następny start kopiuje wszystko jeszcze raz. Wyjątek **po** skopiowaniu całości (antywirus trzyma plik w katalogu tymczasowym i jego sprzątanie pada) niczego nie cofa — inaczej każdy start ściągałby, instalował i wycofywał to samo. **Pułapka 7b:** aktualizację wykonuje stary kod, więc to wszystko chroni dopiero aktualizacje **po** tej, która to przywiozła |
| **Nieudana instalacja bibliotek nie zatrzymuje startu** (`start.bat`, `uruchom._brakuje_bibliotek`) | `start.bat` kończył się po nieudanym `pip install` i program nie ruszał wcale — w terenie, bez internetu, wystarczyła do tego zmiana w `requirements.txt`, choć stare biblioteki zwykle wystarczają (najczęściej to podbita wersja, a nie nowa biblioteka). Teraz program startuje z tym, co jest, a bez znacznika `.venv\zainstalowane.txt` instalacja dokończy się przy następnym uruchomieniu z internetem. Gdy czegoś naprawdę brakuje, `uruchom.py` importuje `app.main` przed startem serwera i mówi po polsku, której biblioteki brak i że trzeba internetu — zamiast angielskiego śladu stosu. Łapie **każdy** `ImportError`, nie tylko `ModuleNotFoundError`: po nieudanym `pip` częściej zdarza się stara wersja biblioteki przy nowym kodzie („cannot import name …”); błąd importu modułu samego programu (`app.*`) przepuszcza, bo to usterka programu, a nie brak internetu. Kasuje przy tym znacznik `zainstalowane.txt`, żeby następny start z internetem na pewno instalował. Jak zmieniać sam `start.bat` — pułapka 37 |
| **Dane sekcji wyłączonej w formularzu zostają przy „Popraw”** (`main._dane_wylaczonych`, `main._pole_aktywne`) | wyłączonych pól przeglądarka nie wysyła, a zapis nadpisywał dane tym, co przyszło — odznaczenie w spisie treści np. wykazu budynku kasowało wszystkie jego wykazy, a przy ponownym zaznaczeniu karta była pusta. Teraz dane pól wyłączonych, z których przeglądarka **nie przysłała niczego**, przechodzą z poprzedniego wpisu do historii i `operat.json`, a formularz (także po błędzie walidacji) ma je na miejscu. **Do dokumentu nie wchodzą** — kontekst formatek dalej budujemy wyłącznie z tego, co przyszło — i strona operatu też ich nie pokazuje. O tym, co jest wyłączone, `_pole_aktywne` rozstrzyga **dokładnie tak jak skrypt formularza** (`odswiezZaleznosci` w `formularz.html`): łańcuch przełączników, pozycja „zawsze” liczona jak odznaczona (jest wyłączona), przełącznik, którego nie ma, nie wyłącza niczego — zmieniając jedno, zmień drugie. Pole, które przyszło (choćby puste: przeglądarka bez skryptów niczego nie wyszarza), wygrywa, bo brat mógł je świadomie wyczyścić. Gdzie serwer nie wie na pewno, co przeglądarka wyłączyła, uznaje pole za włączone: tabeli i pola TERYT formularz w ogóle nie wyszarza, `klucz:on` nie pasuje do pola wyboru bez `value`, a to, które pozycje listy „dokumenty” formularz pokazuje, zależy od szablonów — takie pola zachowują się jak dawniej. Nowy operat i „Powiel” niczego nie zachowują — mają tylko to, co przyszło. Formularz **po błędzie** dostaje w polach wyłączonych, których przeglądarka nie przysłała, także **wartości startowe** (`_wartosci_startowe`: dzisiejsza data, „Budynek mieszkalny jednorodzinny”) — bez tego brat włączał sekcję po błędzie i miał puste pola tam, gdzie świeży formularz je ma; zachowana wartość wygrywa, a do zapisu i do dokumentu wartości startowe nie idą |
| **Lista wyboru pokazuje zapisaną wartość spoza dzisiejszych opcji** (`formularz.html`, pole `select`) | opcje siedzą w `.json` formatki i zmieniają się z wersjami. Przeglądarka zaznaczała wtedy pierwszą opcję, więc samo „Popraw” + „Zapisz” po cichu zmieniało np. rodzaj pracy. Karta sekcji (`pole_sekcji`) robiła to od dawna, zwykła lista nie |
| **Word ma limit czasu: po 3 minutach jednego kroku strażnik zamyka naszą instancję** (`pdf._Straznik`, `LIMIT_WORDA`) | Word bez okna potrafi stanąć na pytaniu, którego nikt nie widzi (aktywacja Office, naprawa pliku). Konwersja czekała wtedy w nieskończoność pod `_BLOKADA_KONWERSJI` — stawały podglądy i każde następne składanie, aż do zamknięcia programu, a w tle zostawał `WINWORD.EXE`. Zamykamy wyłącznie proces, który po naszym `DispatchEx` pojawił się jako **jedyny nowy** (numery z `tasklist`, zdjęcie przed startem i po nim): dwa nowe naraz to znak, że brat właśnie otworzył swojego Worda, i wtedy nie zamykamy niczego — lepiej czekać niż zamknąć mu niezapisany dokument. Limit liczy się na krok (start z pierwszym dokumentem, potem każdy dokument) z ogromnym zapasem wobec zwykłych 1,5 s. Po zawieszeniu wsad nie próbuje dokumentów pojedynczo Wordem — każdy start stanąłby na tym samym oknie — tylko LibreOffice'em, jeśli jest. **Zawieszenie jest pamiętane** (`PRZERWA_PO_ZAWIESZENIU`, 10 minut): robota w tle — podglądy po „Zapisz” i miniatury na stronie składania (`w_tle=True`) — Worda wtedy nie uruchamia (LibreOffice, jeśli jest, albo od razu zastępnik), bo każda miniatura czekałaby pełny limit, a za nimi „Złóż PDF” — przy czterech dokumentach kwadrans. Składanie, o które brat prosi wprost, próbuje zawsze, a udana konwersja pamięć kasuje. Pod limitem jest też zamykanie Worda, a strażnik, który przy starcie nie znał numeru procesu, szuka go przy następnym odliczeniu, zamiast odpuścić. Kosztuje to dwa wywołania `tasklist` na jedno uruchomienie Worda. Na prawdziwym Wordzie sprawdzają to `test_limit_czasu_*` w `test_word.py` |
| **Składanie PDF-a i zapis operatu chodzą w puli wątków** (`run_in_threadpool` w `POST /scal/{nazwa}` i `POST /generuj/...`) | trasy `async` wołały konwersję, sklejanie i czekanie na blokadę podglądów wprost w pętli zdarzeń, więc dopóki Word pracował — a przy zawieszonym aż do limitu — serwer nie odpowiadał na nic, nawet na otwarcie Pomocy w drugiej karcie, i program wyglądał na zawieszony. Zapisy operatów idą przy tym **po kolei** (`_BLOKADA_ZAPISU`), tak jak wtedy, gdy pętla zdarzeń nie pozwalała im się przepleść — numeracja i zakładanie katalogów tego wymagają. Pozostałe trasy z konwersją są zwykłymi `def`, które FastAPI i tak puszcza w puli. **Trasa `async` nie woła niczego, co może trwać**. Zapisy **`operat.json`** idą pod jedną blokadą (`operaty._BLOKADA_OPISU`): „Złóż PDF” zapisuje tam układ kafelków i skrót PDF-a pisma w chwili, gdy „Popraw” z drugiej karty przepisuje cały plik, a każdy czyta, zmienia i zapisuje całość — bez blokady późniejszy zapis kasował zmianę wcześniejszego (składanie potrafiło cofnąć dane i numer, które „Popraw” właśnie zapisało). Pod tą samą blokadą idzie **odczyt** (`opis`): zapis najpierw obcina plik, a dopiero potem go pisze, więc odczyt w tej chwili dawał pusty opis — „Popraw” bez zmiany numeru brało wtedy bieżący złożony operat za „stary” i go kasowało, a PDF pisma zrobiony przez program wyglądał na cudzy. Pod nią nie bierze się żadnej innej blokady |
| **Logo zostaje w kolorze marki we wszystkich motywach** | znak w nagłówku i ikona karty przeglądarki to jeden plik `logo.svg` (pilnuje tego test) — przekolorowanie znaku pod motyw wymagałoby wstawienia SVG w HTML i rozdzielenia tych źródeł. Znak firmy nie musi zmieniać koloru razem z oknem |
| **Oświadczenie do PINB to dokument poza operatem** (`"poza_operatem": true` w `.json` formatki) | to pismo do urzędu, a nie część teczki — brat wysyła je osobno (prośba z 10.12.2026). Powstaje z tych samych danych i leży w katalogu operatu, ale **nie jest kafelkiem** i nie wchodzi do scalonego PDF-a; „Złóż PDF” robi z niego osobny PDF nazwany jak plik Worda (`oswiadczenie_PINB.pdf`), także wtedy, gdy sam operat się nie złoży, a PDF otwarty w czytniku to komunikat, nie awaria. PDF-a pisma, który ma **treść obecnego pisma**, kolejne „Złóż PDF” **nie** robi od nowa: wyszedłby taki sam, a pod tą nazwą brat może już trzymać kopię podpisaną — po „Popraw” powstaje nowy. O tym, czy PDF jest aktualny, rozstrzyga **odcisk pliku Worda w metadanych PDF-a** (`operaty.ODCISK_PISMA`, liczony przed konwersją), a nie daty plików: katalog z laptopa, któremu spieszy zegar, dawał PDF „nowszy” od poprawionego pisma (do urzędu poszłaby dawna treść), a kopiowanie bez dat robiło z aktualnego PDF-a nieaktualny. Odcisk liczy się z **członów archiwum** `.docx` (nazwa i treść każdego), a nie z bajtów pliku: python-docx zapisuje w zipie bieżący czas, więc „Popraw” bez żadnej zmiany w piśmie dawało inne bajty i podpisana kopia uchodziła za nieaktualną. Ten sam odcisk niesie **podgląd pisma** i PDF powstaje tylko z podglądu o odcisku obecnego pisma — podgląd sprzed poprawki z nowszą datą (przywrócony z kopii, zegar laptopa) szedł dotąd do urzędu, a starsze pismo przywrócone na miejsce nowego dostawało PDF z treścią poprawionej wersji i odciskiem przywróconej, czyli „aktualny”. Podgląd dostaje odcisk tylko wtedy, gdy pismo po konwersji ma nadal ten, który policzono przed nią: zapis przy „Popraw” nie czeka na podgląd (pułapka 40), więc podgląd pisma zmienionego w trakcie konwersji mógłby mieć w środku już nową treść, a odcisk dawnej — i uchodziłby za jej podgląd, gdy brat wróci do dawnej treści. Tak samo PDF pisma przy „Złóż PDF”: po konwersji odcisk liczy się drugi raz, a pismo zmienione w trakcie (druga karta, „Zapisz”) nie dostaje PDF-a, tylko komunikat „złóż PDF jeszcze raz” — dotąd dostawało nową treść z odciskiem dawnej. Gotowy podgląd „Złóż PDF” bierze **bez blokady podglądów**, z bajtów przeczytanych raz (`operaty._tresc_podgladu`: odcisk sprawdzony w tych samych bajtach, z których powstaje PDF), a czekając na blokadę, co pół sekundy zagląda, czy podgląd już jest (`_blokada_albo_podglad`): wsad w tle trzyma blokadę do końca, także trzy minuty na pliku brata, na którym stanął Word, a „Złóż PDF” czekało razem z nim, choć podgląd pisma był gotowy. Dlatego pismo dostaje odcisk zaraz po swojej konwersji (`po_kazdym` w `pdf.docx_na_pdf_wsad`), a nie po całym wsadzie — tak robi Word; LibreOffice przerabia komplet jednym uruchomieniem i oddaje PDF-y dopiero po nim, więc tam „Złóż PDF” czeka na całe uruchomienie (najwyżej do jego limitu, 300 s) — to ścieżka autora i zapasowa, brat ma Worda. „Złóż PDF” nie czeka na wsad tylko wtedy, gdy pliku, na którym wsad stoi, nie ma wśród wybranych kafelków: kafelek bez gotowego podglądu i tak czeka na swój (`jako_pdf`), więc z zaznaczonymi wszystkimi kafelkami składanie czeka jak dotąd. Podgląd pisma leży w **osobnym podkatalogu** podglądów operatu (`operaty.PODGLADY_PISM`): podgląd kafelka nazywa się jak plik bez rozszerzenia, a brat trzyma w katalogu swoje dawne pismo zrobione ręcznie — `oswiadczenie_PINB.doc` — więc wsad robił oba w jedno miejsce i do urzędu szła treść dawnego pisma, z odciskiem obecnego. To samo zderzenie siedziało w katalogu roboczym wsadu LibreOffice'a, który nazywa PDF jak plik bez rozszerzenia: pliki o tej samej nazwie (na Windowsie bez względu na wielkość liter) idą tam osobnymi uruchomieniami (`pdf._grupy_bez_zderzen`), a bez zderzeń wsad jest dalej jednym uruchomieniem. **Pismo bez zmian w treści nie zapisuje się od nowa** (`operaty.ta_sama_tresc` w `generator.dopisz_dokument`, tylko dla pism poza operatem): „Popraw” w części operatu, której w piśmie nie ma (data zakończenia), zapisywało pismo z tą samą treścią i nową datą pliku — a ta data ma mówić, kiedy **pismo** się zmieniło; pismo otwarte w Wordzie kończyło przy tym takie „Popraw” prośbą o zamknięcie Worda. Porównanie idzie zapisem do pamięci przez python-docx (nie `DocxTemplate.save`) i odciskiem treści, nie bajtami. PDF bez odcisku programu oceniamy dwojako. **Zapisany wprost z Worda albo LibreOffice'a** (`operaty._z_edytora` — po producencie i twórcy w metadanych; oba podsuwają przy „Zapisz jako PDF” katalog i nazwę pisma, czyli właśnie tę) ma treść pisma z chwili zapisu, więc rozstrzyga **data**: odcisk z wpisu mówi o PDF-ie programu, który ten plik zastąpił — po nim PDF z Worda zapisany po poprawce pisma wychodził „sprzed ostatniej poprawki”, a każde „Złóż PDF” kazało zmienić mu nazwę. Po poprawce pisma muszą wypadać **obie** daty PDF-a: **data utworzenia z metadanych** (`operaty._chwila_utworzenia` — chwila eksportu, porównywana z datą pliku Worda co do sekundy) i data pliku. Sama data pliku nie wystarcza, bo zmienia ją podpis w czytniku i kopia katalogu bez dat: pismo poprawione wprost w Wordzie (bez „Popraw” i „Złóż PDF”, które zapamiętują ocenę — niżej) i dawny PDF podpisany potem w czytniku wychodził na aktualny, a do urzędu szło pismo sprzed poprawki. Sama data utworzenia też nie (tak było w pierwszej wersji): pendrive FAT32 i ZIP trzymają daty plików w czasie lokalnym bez strefy, więc katalog zapisany zimą i odczytany latem ma daty **obu** plików o godzinę wcześniejsze, a data utworzenia (ze strefą) stoi — dawny PDF zrobiony do godziny przed poprawką wypadał „po” przesuniętej dacie pliku Worda i wychodził na aktualny. Kolejność dat obu plików przesunięcie zostawia, a warunek dodany do warunku może tylko zamienić „aktualny” na „sprzed”. Datę spoza lat 2000–jutro uznajemy za zegar, którego nikt nie ustawił, i bierzemy samą datę pliku; daty utworzenia **skanu** nie bierzemy wcale (wpisuje ją skaner, z własnym zegarem). Odwrotny błąd zostaje świadomie: aktualny PDF z Worda, o którym program nic nie zapamiętał, po kopii katalogu bez dat wychodzi „sprzed ostatniej poprawki” (plik Worda dostaje datę kopii), tak samo PDF zrobiony w Wordzie przed zapisaniem pisma (Ctrl+S dopiero przy zamykaniu — Pomoc mówi, żeby zapisać najpierw) — to kończy się radą zmiany nazwy, a nie dawnym pismem w urzędzie. **Każdy inny** (skan, kopia z programu, który metadanych nie przenosi) leżący pod nazwą PDF-a programu porównujemy z **odciskiem pisma zapisanym przy tamtym PDF-ie** (`osobne_pdf` → `odcisk`), bo skan jest skanem tamtego wydruku — także zrobionym dopiero po poprawce pisma, czego data by nie wyłapała. Jeden fałszywy alarm zostaje świadomie: skan wydruku zrobionego wprost z Worda, z treścią nowszą niż PDF programu — „Złóż PDF” poradzi wtedy zmienić mu nazwę, choć jest aktualny (a nowy PDF pisma wyjdzie taki sam). Bez wpisu — po datach. **Ocenę PDF-a bez odcisku program zapamiętuje, zanim pismo się zmieni** (`operaty.przypnij_pdf_pisma`, w `operat.json` → `osobne_pdf` → `znane`, ostatnie dziesięć), więc oba sposoby wyżej oceniają już tylko plik, o którym nic nie wiadomo — zrobiony po ostatniej zmianie pisma. Zapamiętuje też **kopie pisma** (`oswiadczenie_PINB_podpisane.pdf` — tak Pomoc radzi nazwać podpisany skan): skan trzymany obok i położony z powrotem pod nazwę PDF-a pisma już po „Złóż PDF”, które zrobiło nowy PDF programu, brał odcisk z wpisu, czyli nowego PDF-a. I tylko plik zapisany do końca (`_kompletny_pdf`, znacznik `%%EOF`): PDF, który Word zapisuje w chwili „Złóż PDF”, jest urwany, bez metadanych, więc wyglądał jak skan, a gotowy plik dziedziczył tę ocenę po początku bajtów — świeży eksport był na zawsze „sprzed ostatniej poprawki”. Zapamiętują: „Popraw”, które zmienia treść pisma (przed zapisem), sprzątanie pisma przy zmianie rodzaju pracy (przed usunięciem) i każde „Złóż PDF” (pismo poprawione wprost w Wordzie nie przechodzi przez „Popraw”); **nigdy samo oglądanie strony** (pułapka 30). Ocena idzie za **bajtami** pliku — także jako początek dłuższego, bo podpis w czytniku dopisuje się na końcu pliku — a gdy czytnik przepisał cały plik, za **datą utworzenia z metadanych** razem z twórcą i tytułem (bez daty utworzenia — tylko bajty: same puste pola zrobiłyby z każdego skanu bez metadanych „ten sam plik”). Data pliku kłamała po zmianie pisma w obie strony: dawny PDF z Worda podpisany w czytniku, skopiowany bez dat albo zrobiony na laptopie ze spieszącym zegarem wychodził na aktualny (do urzędu szło pismo sprzed poprawki), a aktualny po powrocie pisma do tej samej treści (rodzaj pracy tam i z powrotem, cofnięta poprawka) — na nieaktualny. Dawny skan odłożony z powrotem pod nazwę PDF-a pisma brał odcisk z wpisu, czyli nowego PDF-a programu, a teraz ma własną ocenę. Plik już znany nie dostaje drugiej oceny — dzisiejsza mogłaby być już po zmianie pisma. Za PDF z Worda uchodzi też PDF z dodatku Acrobata we wstążce Worda (twórca „PDFMaker … for Word”) i wydruk z Worda do PDF-a — poznawany **po samym tytule zadania** „Microsoft Word - …” (`operaty.TYTUL_Z_WORDA`): wydruk nie ma twórcy, sama drukarka „Print To PDF” w producencie nie wystarcza (drukuje się nią też z przeglądarki i Excela), a producenta czytnik może przy zapisie podpisu podmienić na siebie — dawny wydruk przestawał wtedy być „z Worda”, a bez wpisu o PDF-ie programu rozstrzygała data pliku, czyli chwila podpisu. Kształty z Worda 2021 potwierdzone na Windowsie 11.12.2026 („Zapisz jako PDF”: producent i twórca „Microsoft® Word 2021”; wydruk: tytuł „Microsoft Word - oswiadczenie_PINB”, bez rozszerzenia); podpisu w czytniku i PDFMakera nie było tam na czym sprawdzić (lista przed wydaniem). Odcisk pisma pomija **właściwości dokumentu** (`docProps/core.xml`): formatka bez nich dostaje je od python-docx przy każdym zapisie, z godziną zapisu — „Popraw” spoza pisma zapisywało wtedy pismo od nowa, a podpisana kopia się starzała. Odcisk **w pliku** rozstrzyga przed odciskiem z wpisu: wpis mówi o pliku, który program zapisał ostatnio, a pod tą nazwą może już leżeć inny (dawna podpisana kopia odłożona na miejsce). PDF pisma zapisuje się pod nazwą roboczą i dopiero gotowy wchodzi na miejsce (`os.replace`): urwany zapis (pełny dysk) zostawiał niedokończony plik ze świeżą datą, który uchodził potem za aktualny na zawsze. Pismo idzie **po** kafelkach operatu, a gdy na operacie stanął konwerter (Word na niewidocznym oknie), nie startuje go drugi raz (`bez_konwersji`) — to byłyby kolejne trzy minuty czekania i ten sam komunikat dwa razy; pismo z gotowym podglądem powstaje i tak, bez niego komunikat mówi, że zrobi się przy następnym razie. Za to w podglądach robionych w tle pismo idzie **pierwsze** (`przygotuj_podglady`): wsad, w którym Word stanie na pliku dołożonym przez brata, kończy się na tym pliku, a pismo na końcu wsadu nie dostawało podglądu nigdy — każde „Złóż PDF” obiecywało je „przy następnym razie”. Włącza je **rodzaj pracy** (geodezyjna inwentaryzacja powykonawcza), a nie spis treści: zwykła lista wyboru może teraz być przełącznikiem `aktywne_gdy` i mieć mapowanie `dokumenty`, tak samo jak lista wielokrotnego wyboru — `_pole_aktywne` czyta ją dokładnie jak skrypt formularza. Karta jest wyszarzona, a nie ukryta, jak każda wyłączona sekcja. Zmiana rodzaju pracy sprząta pismo i jego PDF (`usun_dokumenty_programu`), a dane karty zostają jak każdej wyłączonej sekcji. PDF pisma program usuwa i nadpisuje **tylko wtedy, gdy to bajt w bajt plik, który sam zapisał** — skrót z chwili zapisu leży w `operat.json` (`osobne_pdf`; `zaloz` go przenosi, jak `uklad`): pod tą nazwą brat trzyma czasem podpisaną kopię albo skan, które zmiana rodzaju pracy kasowała bez śladu, a „Złóż PDF” po poprawce pisma nadpisywało. Sam odcisk tego nie rozstrzyga, bo podpis w czytniku (zapis przyrostowy) przenosi metadane, a skan nie ma ich wcale. Plik, który zostaje — cudzy, zmieniony albo otwarty w czytniku — strona operatu wymienia z nazwy. **PDF, którego nazwa zaczyna się od nazwy pisma** (`oswiadczenie_PINB_podpisane.pdf`, „Oswiadczenie_PINB (1).pdf” — bez względu na wielkość liter), **nie jest kafelkiem** (`operaty._kopia_pisma`), a wymienia go ramka „Poza operatem”, z linkiem (`kopie_pism`): rada „zmień mu nazwę” prowadziła dotąd prosto do kafelka, włączonego jak każdy, więc podpisane pismo do PINB wchodziło do teczki dla ośrodka, w dawnej treści. Plik Worda o takiej nazwie (dawne pismo brata `oswiadczenie_PINB.doc`) zostaje kafelkiem, jak był. Cudzego PDF-a „Złóż PDF” nie nadpisuje, a przy zmienionym piśmie radzi **wolną** nazwę spełniającą tę regułę (`operaty._nazwa_dla_kopii`: `…_podpisane.pdf`, a gdy taki plik już jest, bez względu na wielkość liter — `…_podpisane_2.pdf`; ta sama na stronie i w komunikacie — dotąd Windows pytał brata, czy zastąpić pierwszą kopię); pliku, którego nie da się przeczytać, też nie (nie wiadomo, czyj jest) — prosi wtedy, żeby go zamknąć, a ramka mówi to samo, zamiast obiecywać nowy PDF. Sprawdza to **drugi raz tuż przed podmianą**, pod `_BLOKADA_OPISU`, razem z podmianą i wpisem skrótu: skan zapisany w trakcie składania (czekanie na podglądy potrafi trwać) szedł pod nóż. Pod tą samą blokadą sprawdza, czy pismo jeszcze **jest**: „Popraw” w drugiej karcie, które zmienia rodzaj pracy, kasuje pismo i jego PDF w trakcie konwersji, a „Złóż PDF” kładło potem PDF pisma, którego już nie ma — i nic by go nie sprzątnęło. `usun_dokumenty_programu` kasuje pismo **przed** sprawdzeniem PDF-a, a całe to sprawdzenie (czy PDF jest, czy jest nasz, usunięcie) idzie pod tą blokadą, więc jedno z dwojga zawsze widzi drugie — samo „czy jest” szło dotąd przed blokadą i pierwszy PDF pisma zostawał bez pisma. Pisma, które zniknęło wcześniej (zaraz po liście pism, w trakcie czekania na podgląd albo w trakcie konwersji), „Złóż PDF” nie zamienia na PDF, nie czeka dla niego na podglądy i nic o nim nie mówi — także gdy pod nazwą jego PDF-a leży plik brata, o którym mówiłoby „zmień mu nazwę, a następne Złóż PDF zrobi nowy”: Word nie otwierał pliku, którego nie ma, a brat czytał, że Word pewnie czeka z oknem. Podgląd, którego nie da się usunąć (czyta go w tej chwili „Złóż PDF”, a Windows nie usuwa otwartego pliku), zostaje — `PermissionError` wywracał „Popraw” po usunięciu pisma, a przed zapisem historii. Nazwa robocza PDF-a pisma jest własna dla każdego wywołania — dwa „Złóż PDF” naraz pisały do jednej i zapisywały skrót pliku, który akurat pisało drugie, więc PDF programu uchodził potem za cudzy. PDF nieaktualny strona składania nazywa „sprzed ostatniej poprawki”, zamiast dawać do niego link. Ramka z samymi kopiami (pisma już nie ma) nie mówi o robieniu PDF-ów z plików Worda, a PDF pisma zrobiony przez program, który został bez pisma (był otwarty w czytniku przy zmianie rodzaju pracy), nazywa po imieniu — nie „Twoją kopią”, której „program nie zmienia” (`operaty.pdf_programu`). PDF-a, którego nie da się przeczytać, nie nazywa ani tak, ani tak i nie daje do niego linku — mówi, co zamknąć. Stary proces po aktualizacji (pułapka 33) zapisuje dane karty, ale pisma nie robi (sprawdzone na kodzie wydania 114 z nowymi szablonami) — karta mówi to przy adresacie, zamiast podsuwać „wpisz ręcznie”. Formatkę zbudował z pisma brata `narzedzia/utworz_oswiadczenie_pinb.py` (strój operatu: plik bazowy spisu treści i `ujednolic`); poprawki idą odtąd w Wordzie, w gotowym pliku |
| **Lista PINB = słownik c-KOB z GUNB (kto obsługuje który powiat) + Katalog Podmiotów Publicznych z dane.gov.pl (adresy)**, dostarczana z programem (`szablony/inspektoraty_nadzoru.json`) i odświeżana tylko na kliknięcie | żadne jedno źródło nie ma obu rzeczy naraz. c-KOB to oficjalne przypisanie powiatów, także wspólnych (Chorzów obsługuje Świętochłowice, Rybnik — powiat rybnicki; podobnie Elbląg i Olecko); KPP ma adresy, ale z samych nazw nie da się pewnie powiedzieć, który z dwóch inspektoratów w mieście jest miejski, a który ziemski. Łączy je `inspektoraty.polacz` w czterech krokach (nazwa, siedziba z rozróżnieniem miasto/powiat, podobieństwo, eliminacja) — 376 z 376 z adresem. Każdy krok pilnuje też województwa, a gdy w powiecie siedziby są dwa urzędy — tego, żeby miejski trafił do miasta, a ziemski do powiatu (`pasuje`): Płock i Ostrołęka mają w KPP po dwa inspektoraty o **identycznej** nazwie, rozróżnia je tylko skrytka ePUAP („-M-”, „grodzki”), a dopasowanie po samej nazwie po comiesięcznej zmianie nazwy jednego z nich zamieniało im adresy. Słownik EDB z GUNB odpadł, bo ma pomieszane kody. Lista jedzie z programem, bo KPP to plik ~47 MB: adresaci mają być od pierwszego startu i w terenie bez sieci. Odświeżanie w Ustawieniach idzie w tle, z paskiem i „Przerwij”, a **każda** porażka (brak sieci, **urwane pobieranie** — mniej bajtów, niż zapowiedział serwer: `http.client` nie zgłasza tego błędem, tylko kończy plik, zmieniony układ słownika, brak kolumny, za mało adresów — próg `NAJMNIEJ`, brak TERYT-u) zostawia dotychczasową listę. Tak samo lista, która któremuś powiatowi **zabiera** adres, daje mu inny urząd, daje mu **dwa urzędy naraz** (formularz podpowiadałby wtedy po cichu pierwszy z nich, a komunikat wymienia oba) albo **nie ma go wcale** (wycofany wpis słownika, powiat, który wypadł ze wspólnego wpisu) — `_cofniete`: to wygląda na zmianę w źródłach, a nie w urzędach, a próg `NAJMNIEJ` takiej straty nie widzi. Sprawdzamy po powiatach **obecnej** listy, bo powiat, którego w nowej nie ma, nie byłby sprawdzony przez nic, a komunikat nazywa każdy powiat osobno. Przeprowadzka urzędu (ten sam REGON, inny adres) przechodzi. Przy starcie lista z programu zastępuje bazę, gdy jest nowsza od pobranej z internetu (`stan_na`) **albo z tego samego dnia, ale poprawiona** — skrót pliku inny niż ten, z którym wystartował proces, który listę pobierał (`_odcisk_startowy` — nie skrót pliku z chwili pobrania: drugie uruchomienie skrótu podmienia plik pod działającym programem, pułapka 33, a listę złożył stary kod); bez tego poprawka adresu wydana w tym samym miesiącu nie dochodziła do brata, który listę już raz odświeżył. Gdy w bazie jest lista z programu — gdy zmienił się plik (skrót). **Przed wydaniem** odśwież plik skryptem `narzedzia/zbuduj_liste_pinb.py`, jeśli KPP ma nowszy stan (skrypt wypisuje, co się zmieniło, a pliku z powiatem pod dwoma urzędami nie zapisze — dostarczona lista nie przechodzi przez `_cofniete`; pilnuje jej jeszcze `test_dostarczona_lista_obejmuje_kazdy_powiat_dokladnie_raz`) |
| **Błędy rejestru poprawiamy tylko „dopóki są”** (`POPRAWKI_ADRESU`, `POPRAWKI_NAZWY` w `inspektoraty.py`) | KPP ma pomyłki: PINB w Jaworze stoi tam jako „w Jaworznie”, ulice mają podwójne przedrostki („ul. Aleja …”), Głubczycom i Chodzieży brakuje kawałka adresu (sprawdzone w ogłoszeniach naborów na nabory.kprm.gov.pl). Kolejnych dziewięć (10.12.2026: m.in. Lwówek Śląski, Inowrocław, Sokołów Podlaski, powiat koszaliński) wyszło z porównania z kartami BIP i listami WINB — każdą potwierdziła strona samego urzędu, a w 17 innych sporach rację miał KPP, więc poprawki **nie** robimy na zapas. Poprawka ma klucz REGON **i** dokładny błędny zapis (`jest`) — gdy rejestr sam się poprawi albo inspektorat zmieni adres, nasza poprawka przestaje działać, zamiast nadpisywać nowy, prawdziwy adres starym |
| **Adresat z powiatu działki: co wstawił skrypt, mówi ukryte pole poza kartą** (`wstawione__<klucz>`, `main._dane_wylaczonych`) | skrypt formularza wstawia inspektorat powiatu działki do pustego pola adresata i idzie za zmianą powiatu, ale tylko z tym, co wstawił sam — adres wpisany albo wybrany na liście („Załaduj”) zostaje. Przy wyszarzonej karcie podmienia podpowiedź także w wyłączonym polu, którego przeglądarka nie wysyła, a zapis zachowywał wtedy adres dawnego powiatu — przy następnym „Popraw” uchodził on za wybrany świadomie i pismo szło do złego urzędu. Serwer zgadywał to dotąd z powiatu zapisanego przy operacie, więc operat zapisany bez powiatu nie miał z czego. Teraz ukryte pole (stoi poza kartą, więc przychodzi zawsze) niesie tekst wstawiony przez skrypt, **o ile nadal stoi w polu**: inny niż zapisany — zapisany znika, a puste pole formularz wypełni właściwym urzędem; pusty albo brak pola (stara zakładka, przeglądarka bez skryptów) — zapisany zostaje, bo nic nie wiadomo. **Puste pole adresata skrypt zgłasza napisem `[puste]`**: pusty napis to „nic nie wiadomo” — po zapisie z błędem, który adresata zdjął, formularz wracał z pustym polem, a następne „Zapisz” brało adresata z historii z powrotem i pismo szło do dawnego urzędu. `[puste]` różni się od każdego adresu, więc serwer zdejmuje zapisany tą samą regułą co podpowiedź nowego powiatu. Po błędzie ukryte pole wraca z wartością z wysyłki (`data-znane`): zgadywanie „adres równy pozycji z listy to podpowiedź” brało za nią urząd wybrany świadomie i podmieniało go przy pierwszym wyborze powiatu. „— wybierz —” na liście powiatów to brak powiatu, a nie powiat zapisany przy operacie. Zmiana województwa też — a że skrypt TERYT-u czyści wtedy listę powiatów bez zdarzenia `change`, skrypt adresata słucha jej osobno: inaczej zdanie pod listą podawało dalej urząd dawnego powiatu jako właściwy. Adres z listy, który od tamtej pory się zmienił, zostaje jak wpisany ręcznie (program nie ma po czym go poznać), więc gdy w polu stoi inny adresat niż urząd, który lista podaje dla powiatu działki, **pod listą stoi o tym zdanie** |
| **Formularz otwarty przed aktualizacją: pola, których nie miał, nie kasują danych, a dokument bez swojej karty nie powstaje** (`main._nieobecne`, `WYSYLANE_ZAWSZE`) | brat zostawia formularz otwarty, a program w tym czasie się aktualizuje. „Zapisz” w tej zakładce wysyłał to, co znał stary formularz: oświadczenie do PINB powstawało z samych pustych pól i wyglądało na gotowe do wysłania, a „Popraw” kasowało dane karty i nowe pola „Położenia”, bo nie przyszły. Pola tekstowe, wielolinijkowe, daty i liczby przeglądarka wysyła **zawsze**, gdy stoją w formularzu i są włączone — także puste — więc takie pole, **na pewno** włączone według `_pole_aktywne` (`niepewne=False`), a nieprzysłane, w formularzu nie stało. Pole włączane pozycją listy „dokumenty” na pewno włączone nie jest — czy skrypt je wyszarzył, zależy od szablonów — a uchodziło za nieobecne, gdy dokument odznaczono, i jego dawna treść zostawała w historii. Karta dokumentu (pola z `aktywne_gdy` równym pozycji, która ten dokument uruchamia) jest nieobecna, gdy nieobecne są **wszystkie** jej takie pola — wtedy cała, razem z polami wyboru, których brak sam niczego nie mówi. Pola nieobecne traktujemy jak wyłączone (zachowane przy „Popraw”, wartości startowe w formularzu po błędzie), a dokument nieobecnej karty nie powstaje: strona operatu mówi, że trzeba kliknąć „Popraw” i zapisać jeszcze raz, a poprzednia wersja pliku zostaje. Listy wyboru świadomie poza `WYSYLANE_ZAWSZE` (bez opcji nie wysyła nic), pola `zrodlo: "ustawienia"` też (formularz ich nie rysuje). Kart złożonych z samych sekcji (wykazy) strażnik nie dotyczy — nie ma po czym poznać ich braku |
| **Adresat to pole tekstowe z podpowiedzią, nie zamknięta lista** | rejestr może się mylić, a pismo podpisuje brat — adres musi dać się poprawić przed wydrukiem. Skrypt formularza wstawia inspektorat dla powiatu z „Położenia” **tylko** do pustego pola albo w miejsce własnej, nietkniętej podpowiedzi — poprawki brata nie nadpisze żadna zmiana powiatu. Adresat zapisany przy operacie, który jest dokładnie podpowiedzią dla zapisanego powiatu, liczy się jako własna podpowiedź — inaczej po „Popraw” i „Powiel” zmiana powiatu zostawiała w piśmie stary urząd, a nowy stawał tylko na liście obok. Wyjątki od zachowywania danych wyłączonej sekcji i od zapamiętanej podpowiedzi: podpowiedź **dawnego** powiatu w wyszarzonej karcie po zmianie powiatu nie jest zachowywana (`main._dane_wylaczonych`) — skrypt podmienia ją w wyłączonym polu, którego przeglądarka nie wysyła, a zachowana uchodziłaby przy następnym „Popraw” za wybraną świadomie; puste pole formularz wypełni sam, właściwym urzędem. A gdy operat zapisano bez powiatu, adresat równy pozycji z listy idzie za powiatem, który brat wybierze (po błędzie zapisu o tym, co jest podpowiedzią, mówi już ukryte pole z wysyłki — wiersz wyżej). Przy każdej pozycji listy stoi w nawiasie obsługiwany obszar, bo kilkadziesiąt miast ma dwa inspektoraty (miejski i ziemski). W piśmie nazwa łamie się jak u brata: „Powiatowy Inspektorat / Nadzoru Budowlanego / w …” |
| **Rodzaje zamierzeń budowlanych działają jak opisy sprawozdania** — tabela `zamierzenia`, gotowce w Ustawieniach, wzorcowy „Budynek mieszkalny jednorodzinny” z `szablony/zamierzenia_budowlane.json` | ten sam mechanizm (`biblioteka` przy polu), który brat zna ze sprawozdania. Wzorzec trafia do bazy **raz na pozycję**: skasowany przez brata nie wraca przy aktualizacji |

## Zasada centralna

**Źródłem prawdy jest plik `.docx` w `szablony/`.** Aplikacja czyta z niego tagi Jinja
i **z nich buduje formularz**. Dopisanie `{{ nowe_pole }}` w Wordzie = nowe pole na stronie,
bez zmian w kodzie. Opcjonalny plik `.json` obok szablonu dokłada tylko etykiety, typy,
kolejność i grupy pól.

Jeśli masz pomysł, który wymaga wpisania listy pól konkretnego operatu do kodu Pythona —
to znak, że idziesz pod prąd tej architektury.

## Zasady pracy nad kodem (obowiązują od 01.08.2026)

1. **Żadna zmiana kodu nie idzie do commitu bez zielonego `pytest`.** Nie „uruchomię
   później”, nie „to drobiazg”. U brata aktualizacja instaluje się sama przy starcie,
   więc wypchnięty błąd jest u niego, zanim się o nim dowiesz.
2. **Nowa funkcja = nowy test, w tym samym commicie.** Nie w następnym, nie „jak
   będzie czas”. Test ma sprawdzać zachowanie, na którym zależy użytkownikowi,
   a nie to, że funkcja się wywołuje.
3. **Naprawiony błąd = test, który go łapie.** Najpierw czerwony, potem poprawka.
   Inaczej nie masz dowodu, że naprawiłeś to, co się psuło.
4. **Testu nie „naprawia się” przez rozluźnienie asercji.** Gdy test czerwienieje po
   zmianie, domyślnie to zmiana jest zła, a nie test. Jeśli jednak test opisywał złe
   oczekiwanie — zmień go świadomie i napisz w commicie dlaczego.
5. **Formatek w `szablony/` nie ruszasz bez wyraźnej prośby.** To dopracowane dokumenty
   brata; sprawdzaj `git diff -- szablony/` przed commitem — ma być puste. Skryptów
   `ujednolic_wyglad.py` i `popraw_szablon.py` nie uruchamiasz „przy okazji”.
6. **Zerknij na CI przed podbiciem `WERSJA`.** Zielony krzyżyk po wydaniu to już tylko
   raport ze szkody.
7. **Przed wydaniem przejdź listę z [narzedzia/przed_wydaniem.md](narzedzia/przed_wydaniem.md).**
   Testy nie sprawdzą dwóch rzeczy: prawdziwego Worda (nie ma go w CI) i tego, jak
   dokument wygląda na kartce. Część B tej listy dopisujesz przy każdej rundzie zmian
   i kasujesz po wydaniu.

## Stos

Python 3.11+ (u autora testowane na 3.14), FastAPI + uvicorn, Jinja2, docxtpl (python-docx),
pypdf, SQLite, na Windowsie dodatkowo `pywin32` (Word przez COM). Wersje przypięte
w [requirements.txt](requirements.txt). Bez frontendowego frameworka — czysty HTML
+ trochę waniliowego JS w szablonach.

**Środowisko docelowe (komputer brata) = Windows + Microsoft Office, bez LibreOffice.**
Ścieżka przez LibreOffice zostaje w kodzie jako zapas i dla Linuksa.

Podział maszyn u autora:

| Maszyna | Rola |
| --- | --- |
| Linux | pisanie kodu, `git`, praca z Claude Code; po `apt install python3-venv` przechodzi tu cała ścieżka poza Wordem (PDF-y robi LibreOffice) |
| Windows (`E:\git\kuba-apk`) | kopia robocza gita — sprawdzanie Worda i COM-u |
| Windows, katalog poza gitem | instalacja testowa „jak u brata”: rozpakowany `.zip`, bez `.git`, z aktualizacją z GitHuba; robi ją `narzedzia/instalacja_testowa.py` |

**Aktualizator sam się wyłącza w kopii roboczej gita** (`.git` obok = pomijam) — inaczej
`./start.sh` na Linuksie nadpisałby niezacommitowane zmiany plikami z GitHuba. Wymuszenie:
`GENERATOR_WYMUS_AKTUALIZACJE=1`.

## Uruchomienie

Windows:

```bat
start.bat
```

(zakłada `.venv`, instaluje zależności, startuje serwer i otwiera przeglądarkę na
`http://127.0.0.1:8000`)

Linux/macOS: `./start.sh`

W Claude Code do podglądu w przeglądarce służy `preview_start`; w `.claude/launch.json` są
dwie konfiguracje — **na Windowsie użyj `generator-operatow-windows`** (ścieżka
`.venv\Scripts\python.exe`), na Linuksie `generator-operatow`.

Serwer **nie ma auto-reloadu**. Po zmianie kodu trzeba go zrestartować, inaczej testujesz
starą wersję (autor się na to nadział).

**Sprawdzanie w przeglądarce na osobnej kopii**, żeby nie ruszać własnych `dane/`
i `wyniki/`: `git worktree add <katalog> -b <gałąź>` i serwer z tej kopii
(`env GENERATOR_BEZ_STATYSTYK=1 .venv/bin/python -m uvicorn app.main:app --app-dir <katalog>
--port 8010`) — ścieżki liczą się od katalogu kodu, więc kopia ma własne `dane/` i `wyniki/`,
a uvicorn wprost nie uruchamia aktualizatora. Wyłącznik statystyk, bo inaczej każdy taki
start dopisuje wiersz do arkusza autora.

## Mapa kodu

| Plik | Rola |
| --- | --- |
| `app/config.py` | ścieżki; obsługuje też uruchomienie ze spakowanego `.exe` (dane obok exe, interfejs w paczce) |
| `app/szablony.py` | czyta `.docx` + opcjonalny `.json` → obiekt `Szablon` z listą `Pole`; to tu powstaje formularz |
| `app/generator.py` | wypełnia szablon, numeracja automatyczna, formaty dat, bezpieczne nazwy plików |
| `app/pdf.py` | wykrywanie konwertera, DOCX→PDF, łączenie PDF-ów |
| `app/aktualizacja.py` | pobieranie nowej wersji z GitHuba; **tylko biblioteka standardowa**, bo działa zanim `pip install` dołoży nowe zależności |
| `WERSJA` | 1. linia = numer porównywany z GitHubem, reszta = opis pokazywany bratu raz po aktualizacji |
| `ZMIANY.md` | historia wydań pokazywana na `/pomoc/historia`; **generowana**, nie pisana ręcznie |
| `app/zmiany.py` | czyta `ZMIANY.md` (parser na trzech liniach, format do poprawienia w Notatniku) |
| `narzedzia/wydaj.py` | stempluje wydanie: numer z daty i kolejności, `WERSJA` + `ZMIANY.md` |
| `narzedzia/zbuduj_zmiany.py` | buduje `ZMIANY.md` z historii pliku `WERSJA` w gicie |
| `app/db.py` | SQLite: `dokumenty`, `liczniki`, `zdarzenia`, `teryt_*`, `opisy_sprawozdania`, `zamierzenia`, `inspektoraty` (`ustawienia` bez interfejsu) |
| `app/statystyki.py` | liczniki do stopki: operaty, dokumenty, złożone PDF-y; zliczane w chwili zdarzenia |
| `app/raport.py` | wysyłka tych trzech liczb do arkusza autora; **tylko biblioteka standardowa**, wszystko połykane po cichu |
| `app/teryt.py` | jednostki TERYT z GUS + obręby z ULDK; **tylko biblioteka standardowa** |
| `app/inspektoraty.py` | powiatowe inspektoraty nadzoru budowlanego (adresaci oświadczenia do PINB): łączenie słownika GUNB z KPP, lista w bazie, odświeżanie w tle; **tylko biblioteka standardowa** |
| `app/operaty.py` | katalog operatu: zakładanie, `operat.json` (w tym zapamiętany `uklad`), lista plików do sklejenia; nazwa pliku wynika z nazwy szablonu (`spis_tresci_wzor` → `spis_tresci.docx`) |
| `app/warianty.py` | własne formatki użytkownika: wgrywanie, lista, wybór zapamiętany w ustawieniach i przy operacie |
| `app/tekst.py` | pogrubienie/kursywa/podkreślenie: sanitizacja fragmentu HTML i zamiana na `RichText` |
| `app/opisy.py` | opisy sprawozdania dostarczane z programem (`szablony/opisy_sprawozdania.json`); zasiewane **raz na pozycję** |
| `app/miniatury.py` | podgląd pierwszej strony PDF-a (pypdfium2 + Pillow) |
| `app/main.py` | trasy FastAPI, parsowanie formularza (w tym tabel) |
| `app/wyglad.py` | kolor programu: lista sześciu motywów i wybór zapamiętany w `dane/motyw.txt` (celowo poza tabelą `ustawienia`) |
| `app/web/templates/_ikony.html` | ikony przycisków — kształty SVG i makro `ikona()` (celowo w szablonie, nie w Pythonie — pułapka 33) |
| `app/web/static/style.css` | cały wygląd; palety motywów to bloki `.motyw-*` na górze pliku |
| `app/web/static/czcionki/` | krój Google Sans Flex (woff2) z licencją OFL — program nie sięga po kroje do internetu |
| `app/web/templates/` | widoki; `blad.html` to strona każdego niezłapanego wyjątku, a `pomoc.html` instrukcja dla brata — aktualizuj ją razem z funkcjami |
| `narzedzia/utworz_wzor_szablonu.py` | generuje przykładowy szablon spisu treści do testów; nie nadpisze istniejącego bez `--nadpisz` |
| `narzedzia/utworz_wzor_sprawozdania.py` | szkielet sprawozdania technicznego; też nie nadpisuje istniejącego bez `--nadpisz` |
| `narzedzia/utworz_wzory_wykazow.py` | szkielety obu wykazów zmian danych ewidencyjnych |
| `narzedzia/ujednolic_wyglad.py` | **puść po każdej podmianie formatki**, przed `popraw_szablon.py` — jeden krój, jedno logo, jedna hierarchia we wszystkich dokumentach operatu; nie rusza treści ani czerwieni numeru roboty |
| `narzedzia/popraw_szablon.py` | **puść po każdej podmianie formatki od brata** — nakłada tabulator i wcięcie wiszące w spisie treści oraz przypina podpis do dołu strony |
| `narzedzia/utworz_ikone.py` | robi `app/web/static/logo.ico` z tej samej geometrii co `logo.svg`; Pillow nie czyta SVG, więc kształt jest opisany dwa razy i pilnuje tego test |
| `narzedzia/utworz_oswiadczenie_pinb.py` | zbudował formatkę oświadczenia do PINB z pisma brata, w stroju operatu; nie nadpisze istniejącej bez `--nadpisz` |
| `narzedzia/zbuduj_liste_pinb.py` | buduje `szablony/inspektoraty_nadzoru.json` z sieci (albo z pobranych plików: `--slownik`, `--katalog`) i wypisuje, co się zmieniło |
| `narzedzia/instalacja_testowa.py` | odtwarza instalację brata (zip z GitHuba, bez `.git`), opcja `--stara-wersja` wymusza aktualizację przy starcie, a `--z-commita <sha>` buduje ją ze **starego** kodu — tylko tak sprawdzisz przejście ze starego `start.bat` i aktualizatora na nowe, gdy nowy kod jest już na `main` |
| `szablony/` | formatki Worda, wersjonowane w repo; aktualizacja je podmienia |
| `wyniki/`, `dane/` | dane użytkownika, w `.gitignore` |

Nazwy zmiennych, funkcji i komentarze są **po polsku** — trzymaj tę konwencję, kod czyta
też brat. Interfejs w całości po polsku.

## Pułapki wykryte przy budowie (oszczędzą ci godziny)

1. **docxtpl kasuje cały wiersz/akapit ze znacznikiem.** `{%tr for ... %}` usuwa *cały wiersz
   tabeli*, w którym stoi, a `{%p if ... %}` *cały akapit*. Dlatego pętla po wierszach wymaga
   **czterech** wierszy tabeli: nagłówek, sterujący (`{%tr for %}`), z danymi, zamykający
   (`{%tr endfor %}`). Wstawienie `{%tr for %}` w tej samej komórce co dane kasuje dane.
2. **`DocxTemplate.get_xml()` wymaga wcześniejszego `init_docx(reload=False)`**, inaczej leci
   `AttributeError: 'NoneType' object has no attribute '_element'`.
3. **LibreOffice ze Snapa/Flatpaka ma własny, odizolowany `/tmp`** — plik wyjściowy w
   `tempfile.TemporaryDirectory()` jest dla nas niewidoczny i konwersja „cicho" nie działa.
   Dlatego katalog roboczy konwersji leży w `dane/konwersja/`.
4. **LibreOffice odpala się z osobnym profilem** (`-env:UserInstallation=...`), żeby konwersja
   działała także wtedy, gdy użytkownik ma otwarty zwykły LibreOffice.
5. `domyslnie` przy polu typu `auto_numer` to **wzorzec numeru** (`{numer3}/{rok}`), a nie
   wartość startowa — nie wolno go wstawiać do formularza jako `value`.
6. **COM trzeba zainicjować w każdym wątku.** Konwersja jedzie z trzech miejsc i żadne
   nie jest głównym wątkiem: trasa `/miniatura/...` (zapisana jako `def`, więc FastAPI
   puszcza ją w puli wątków), przygotowanie podglądów w tle (`threading.Thread`
   w `/generuj`) i `POST /scal/{nazwa}`. Bez `pythoncom.CoInitialize()` leci
   `CoInitialize has not been called` — stąd `_com()` w `app/pdf.py`.
7a. **Wydanie stempluje `narzedzia/wydaj.py "opis dla brata"` — nie rób tego ręcznie.**
   Skrypt ustala numer (`rok.miesiąc.dzień-kolejny`, np. `2026.08.06-82`: data z zegara,
   numer po kolei z historii `WERSJA` w gicie), zapisuje `WERSJA` i od razu przebudowuje
   `ZMIANY.md`. Powstał dlatego, że **oba człony wpisywane z ręki już się pomyliły**:
   raz weszła data z poprzedniej sesji (numery doszły do `2026.07.31.40`, choć wydania
   szły już 1 sierpnia), raz numer zajęty przez wydanie zrobione tego dnia na drugim
   komputerze — trzeba było poprawiać po fakcie. Historia wydań musi jechać do brata
   jako plik, bo on nie ma gita; pilnuje tego `test_wydana_wersja_ma_wpis_w_historii`:
   podbita wersja bez wpisu = czerwony test, zanim brat zobaczy „co nowego” i pustą stronę.
7c. **Format numeru wolno zmienić, bo porównanie jest na równość** (`numer == lokalna`),
   nigdy „na większy”. Dlatego przejście z `2026.08.06.3` na `2026.08.06-82` zadziałało
   u brata jak każda inna nowa wersja. Gdyby ktoś kiedyś przerobił to na porównanie
   porządkowe, **aktualizacje stanęłyby po cichu**: `2026.08.06-82` jest w porządku
   znakowym *mniejsze* niż `2026.08.06.3` (dywiz przed kropką), więc program uznałby,
   że ma nowszą wersję. Trzyma to `test_zmiana_formatu_numeru_wyzwala_aktualizacje` —
   sprawdzone, że przy `<=` zamiast `==` świeci na czerwono.
7. **Wydanie = podbicie `WERSJA` + push.** Sam commit nic bratu nie wyśle — porównywany
   jest wyłącznie pierwszy wiersz pliku `WERSJA`. To celowe: decydujesz, kiedy dostaje
   nową wersję. Odwrotna pułapka: podbicie `WERSJA` bez wypchnięcia reszty kodu wyśle
   mu paczkę z gałęzi `main` w stanie, w jakim akurat jest. Numer czytamy z API GitHuba,
   bo `raw.githubusercontent` podawał go z cache jeszcze 3,5 minuty po pushu — paczka
   `.zip` miała już wtedy nowy kod, więc program ogłaszał „wersja aktualna”, mając
   nieaktualną. `raw` został jako zapas na wyczerpany limit API.
7b. **Aktualizację wykonuje kod, który użytkownik ma u siebie — czyli stary.** Jego lista
   `AKTUALIZOWANE` nie zna plików dołożonych w nowym wydaniu, więc **nowy plik nie
   dojeżdża przy tej aktualizacji, która go wprowadza**, tylko przy następnej. Kosztowało
   to `ZMIANY.md`: brat dostał wersję `2026.08.02.8` z gotowym menu „Historia wersji”
   i komunikatem, że pliku z historią nie ma. Test sprawdzający „czy nazwa jest na
   liście” tego nie łapie — patrzy na **nowy** kod, a winny jest stary. Stąd
   `_lista_z_paczki`: listę czytamy z pobranego archiwum (`ast`, bez uruchamiania kodu
   z sieci), a nie z siebie. Kopię zapasową robimy nadal z własnej listy, bo
   zabezpieczamy to, co leży tutaj. Pilnuje tego
   `test_nowy_plik_dojezdza_juz_przy_tej_aktualizacji`.
   **Ta sama pułapka wraca przy każdej zmianie wpiętej w samą aktualizację.** Drugi raz
   kosztowała sprzątanie `dane/kopie/`: kod trafił do brata, ale ponieważ wołało go
   `_kopia_zapasowa`, u niego dalej leżało 40 kopii. Trzeci raz — okno nowości: opis
   w znaczniku skleja w jedną linijkę `_czytaj_wersje` **starego** aktualizatora, więc
   listy punktów rozsypywały się w ścianę tekstu; dlatego `_co_nowego` czyta opis
   z `ZMIANY.md` świeżo przyjechanej paczki, a znacznik jest tylko wyzwalaczem
   z numerem. Wniosek ogólny: **wszystko, co ma
   działać u użytkownika od razu, wieszaj na starcie programu, a nie na aktualizacji.**
8. **Aktualizator nie może importować niczego spoza stdlib.** Chodzi z `.venv`, w którym
   nowych zależności jeszcze nie ma — `start.bat` woła go *przed* `pip install`, właśnie
   po to, żeby nowa wersja mogła dokładać biblioteki.
9. **Aktualizacja nadpisuje `app/` plik po pliku, nie kasując katalogu** — w trakcie
   działa z niego proces, który tę aktualizację przeprowadza.
10. **Word to jedna aplikacja na komputerze.** Konwersje idą pod `threading.Lock`, przez
   `DispatchEx` (własna instancja, nie przejmujemy okna użytkownika), z `Visible = False`
   i `DisplayAlerts = 0`, a `Documents.Open(..., ReadOnly=True)`. Bez `Quit()` w `finally`
   zostaje wiszący proces `WINWORD.EXE`.
11. **`UploadFile` bierz ze Starlette, nie z FastAPI.** `fastapi.UploadFile` jest *podklasą*
   `starlette.datastructures.UploadFile`, a `request.form()` tworzy obiekty klasy nadrzędnej —
   więc `isinstance(plik, fastapi.UploadFile)` jest zawsze fałszem i wgrane pliki znikają
   bez śladu. Kosztowało to działające scalanie załączników (wykryte dopiero testem z curl-em,
   bo formularz nie zgłaszał żadnego błędu).
12a. **Formatowania akapitu nie da się wyklikać raz na zawsze w formatce brata.** Przy każdej
   nowej wersji `.docx` trzeba puścić `narzedzia/popraw_szablon.py`: pozycja spisu treści
   potrzebuje tabulatora zamiast spacji po numerze (inaczej „1.” i „13.” mają różną
   szerokość i tekst startuje w różnych miejscach) oraz wcięcia wiszącego (inaczej
   zawinięta pozycja chowa się pod numerem), a podpis — ramki `w:framePr` z
   `vAnchor="margin" yAlign="bottom"`, żeby stał na dole strony niezależnie od długości
   spisu. Skrypt jest odporny na powtórzenie.
12d. **Kolejność elementów w OOXML jest częścią schematu, a Word tego pilnuje —
   LibreOffice nie.** Dołożenie `<wp:wrapSquare>` na końcu `<wp:anchor>` (zamiast zaraz
   po `effectExtent`) i `<w:spacing>` na końcu `<w:rPr>` (zamiast przed `<w:sz>`) dało
   pliki, które na Linuksie składały się do PDF-a bez jednego ostrzeżenia, a **w Wordzie
   w ogóle się nie otwierały** — u brata objawiło się to tym, że przestały powstawać
   miniatury, bo konwersja nie miała czego otworzyć. Kosztowało to całe wydanie.
   Wniosek: elementy dokładaj **przed** pierwszym, który wg schematu ma iść po nich
   (`_wstaw_przed` w `ujednolic_wyglad.py`), a poprawność sprawdzaj w kodzie
   (`_sprawdz_kolejnosc` odmawia zapisania pliku, który Word odrzuci). **Zielony PDF
   z LibreOffice'a nie jest dowodem, że plik jest poprawny.**
12e. **`<a:ext>` to dwa różne elementy o tej samej nazwie.** W `<a:xfrm>` niesie rozmiar
   obrazka (`cx`/`cy`), ale `<a:ext uri="…">` to pozycja listy rozszerzeń — dopisanie jej
   `cx`/`cy` daje plik nie do otwarcia w Wordzie. `findall(".//a:ext")` łapie oba; trzeba
   schodzić przez `a:xfrm`. Tak samo `<wp:wrapSquare>` **wymaga** atrybutu `wrapText` —
   podmiana oblewania na „gołe” `OxmlElement("wp:wrapSquare")` gubi go po cichu.
   Oba błędy trafiły tylko w spis treści (sprawozdanie ma `wrapTopAndBottom`, który
   niczego nie wymaga), więc objaw wyglądał na „jeden plik zepsuty, drugi działa”.
12f. **`dokument.paragraphs` nie widzi tabel.** Wyznaczając bloki akapitów sąsiadujących
   ze sobą, trzeba iść po `dokument.element.body`, bo tabela stojąca między blokiem
   nagłówkowym a podpisem jest dla pętli po akapitach niewidzialna — oba bloki
   skleiły się wtedy w jeden i podpis wykazu zjechał na lewą stronę kartki.
12g. **Przy dopasowywaniu bloku do szerokości strony zostaw zapas.** Pomiar szerokości
   napisu z pliku czcionki jest dokładny, ale Word łamie wiersz odrobinę wcześniej,
   niż wynika z sumy szerokości znaków. Bez zapasu podpis łamał się o włos i wypychał
   wykaz działki na drugą stronę.
12b. **Word trzyma każdy tabulator w osobnym biegu tekstu.** `"\t\t" in akapit.text` bywa
   prawdą, choć żaden pojedynczy bieg nie zawiera dwóch tabulatorów — `bieg.text.replace`
   nic wtedy nie robi i „poprawka” cicho nie działa (a przy powtórzeniu dokłada kolejny
   przystanek). Nadmiarowe tabulatory trzeba usuwać, idąc przez cały akapit i pamiętając
   ostatni znak z poprzedniego biegu; tak robi `narzedzia/ujednolic_wyglad.py`.
   **Ale zwijaj je wyłącznie w bloku, któremu sam ustawiasz przystanek.** Poza nim
   ciąg tabulatorów to świadome wcięcie: brat wsuwa pięcioma tabulatorami wiersz
   z tolerancjami (`[dl – 0.02 m] / [dh – 0.03 m]`) pod kolumnę wartości, a zwinięcie
   ich do jednego przesuwało mu ten wiersz w lewo przy każdym uruchomieniu skryptu.
12c. **Pusty akapit nie zawsze jest odstępem.** Ten z ramką `w:framePr` to podkładka
   podnosząca przypięty podpis (patrz `popraw_szablon.py`); zmiana jego rozmiaru przesuwa
   podpis na stronie. Przy hurtowym formatowaniu akapity w ramce trzeba pomijać.
13a. **Puste pole z formularza to nie brak pola.** Przeglądarka wysyła każdy `<input>`,
   także pusty, więc `dane.setdefault(klucz, ...)` nic nie zrobi — klucz *jest*, tylko
   z pustym napisem. Kosztowało to numerację: poprawianie operatu brało kolejny numer
   z licznika mimo podstawiania starego. Testując trasy curl-em wysyłaj **komplet pól
   formularza**, łącznie z pustymi, bo inaczej sprawdzasz coś innego niż przeglądarka.
12. **W zagnieżdżonej pętli Jinja `loop` to ta wewnętrzna.** W `formularz.html` numer wiersza
   tabeli trzeba zapamiętać w `{% set %}` przed pętlą po kolumnach — inaczej wszystkie wiersze
   dostają te same nazwy pól (`tab__punkty__0__…`, `__1__…` liczone po kolumnach) i wykaz
   współrzędnych rozsypuje się przy każdym ponownym wyświetleniu formularza: po błędzie
   walidacji i przy „Popraw i wygeneruj ponownie”.
13. **GUS nie ma linku do pliku TERC — jest przycisk ASP.NET.** Trzeba wczytać stronę
   „pliki pełne”, wyciągnąć `__VIEWSTATE` i odesłać POST z `__EVENTTARGET`
   (`ctl00$body$BTERCUrzedowyPobierz`). Działa i nie wymaga konta, ale jest kruche:
   gdy GUS przebuduje stronę, przyjdzie HTML zamiast ZIP-a. Dlatego `app/teryt.py`
   sprawdza nagłówek `PK` i mówi o tym po polsku, zamiast wywalać program —
   a stare dane zostają w bazie nietknięte.
14. **Gmina miejsko-wiejska (RODZ=3) nie jest jednostką ewidencyjną.** W EGiB dzieli się
   na miasto (4) i obszar wiejski (5), i tylko te mają obręby. ULDK odpytane o `_3`
   zwraca po cichu wyłącznie obręby obszaru wiejskiego — czyli listę niepełną. Dlatego
   `_3` w ogóle nie trafia do bazy.
15. **Pole typu `teryt` przychodzi z formularza jako cztery osobne pola**
   (`pole__polozenie__wojewodztwo` … `__obreb`). `odczytaj_dane` scala je w jeden słownik
   pod kluczem pola — inaczej walidacja „wymagane” nigdy by go nie zobaczyła, a historia
   zapisywałaby cztery luźne wartości zamiast jednego wyboru.
16. **Znaczniki wyliczane muszą być wpisane na listę w `szablony.py`.** Wszystko, czego nie
   ma w `.json`, a jest w `.docx`, ląduje w formularzu jako puste pole tekstowe — więc
   `{{ polozenie_gmina }}` czy `{{ data_dokumentu_slownie }}` robiły grupę „Pozostałe pola
   z szablonu” pełną pól, których nikt nie ma wypełniać. Stąd `SUFIKSY_TERYT`, `SUFIKSY_DATY`
   i `POLA_WYLICZANE`; dokładając nowy wyliczany znacznik w `generator.py`, dopisz go tam.
17. **`hidden` w HTML-u nie działa, gdy CSS ustawia `display`.** Reguła
   `button, .glowny, .wtorny { display: inline-block }` przebijała domyślne `[hidden]`
   przeglądarki i przycisk „Przerwij” był widoczny zawsze. Stąd `[hidden] { display: none
   !important }` na górze `style.css`.
18. **Przerwanie puli wątków musi wychodzić z pętli po wynikach.** `ThreadPoolExecutor.map`
   ma już w kolejce wszystkie zadania; gdy zadanie po ustawieniu flagi stopu tylko szybko
   zwraca pustkę, licznik postępu i tak dobija do końca i wygląda to jak udane pobranie.
   Tak samo znacznik „trwa” trzeba postawić **w funkcji startującej, pod zamkiem**, a nie
   w wątku roboczym — inaczej dwa szybkie kliknięcia uruchamiają dwa pobierania naraz.
19. **`with sqlite3.connect(...)` nie zamyka pliku** — zatwierdza transakcję i tyle.
   Na Linuksie otwarty uchwyt nie przeszkadza nawet skasować bazy, więc wyciek połączeń
   przeżył cały rozwój niezauważony; na Windowsie, czyli u brata, każda próba ruszenia
   pliku to `PermissionError`. Stąd `db.polaczenie()` — context manager, który commituje
   **i** zamyka. Pilnuje tego `test_polaczenie_zamyka_plik_bazy`, bo przy samej różnicy
   platform CI tego nie złapie. Wyszło dopiero, gdy testy bazy puszczono na Windowsie.
20. **Windows nie pozwala procesowi w tle wyciągnąć okna na pierwszy plan.** „Otwórz
   katalog” woła `os.startfile`, ale aktywna jest przeglądarka, nie uvicorn — Eksplorator
   otwierał się *za* oknem przeglądarki i tylko migał na pasku zadań, czyli dla brata
   „przycisk nic nie zrobił”. Mylące przy diagnozie: ten sam `os.startfile` uruchomiony
   ze świeżo odpalonego skryptu **wychodzi** na wierzch (proces startujący ma jeszcze
   prawo do planu), więc problem znika, gdy się go testuje poza serwerem. Sprawdzaj to
   przez trasę HTTP. Obejście w `operaty._na_pierwszy_plan`: znaleźć okno klasy
   `CabinetWClass` z nazwą katalogu w tytule, podpiąć się `AttachThreadInput` pod wątek
   okna aktywnego i dopiero wtedy `SetForegroundWindow`. Chodzi w osobnym wątku (okno
   pojawia się z opóźnieniem) i **musi być niemy** — wyjątek w wątku wysypałby bratu
   angielski ślad stosu do konsoli. Skutek uboczny, o którym trzeba pamiętać: skoro
   o wysunięcie prosi nasz proces, Windows wciąga do kolejki aktywacji **jego konsolę**
   i po zamknięciu katalogu na wierzch potrafi wyjść czarne okno serwera zamiast
   przeglądarki. Dlatego zaraz po wysunięciu odsuwamy własną konsolę na spód
   (`_konsole_na_spod`, `SWP_NOACTIVATE`). Uwaga przy diagnozie: objaw zależy od
   kolejności okien i od tego, że użytkownik zamyka katalog **myszą** — programowe
   `WM_CLOSE` w teście wraca do przeglądarki i niczego nie pokaże. Rozstrzygnął to brat:
   **przy zminimalizowanej konsoli problem znika**, bo okno w stanie zminimalizowanym
   nie uczestniczy w kolejce aktywacji. Dlatego `uruchom.py` chowa konsolę sam, po starcie.
21. **„Czy serwer wstał” nie znaczy „port jest zajęty”.** Konsolę wolno schować dopiero
   po udanym starcie — przy nieudanym to okno z komunikatem jest jedynym, co brat ma
   przed oczami. Pierwsza wersja sprawdzała `connect` na port i dała fałszywe „działa”,
   bo portu pilnowała **zapomniana druga kopia programu**; konsola schowała się mimo
   że serwer się nie podniósł. Teraz `uruchom.serwer_odpowiada` pobiera stronę i szuka
   w niej znacznika `Generator operatów`. Pilnuje tego `test_uruchom.py`.
22. **Test, który liczy pliki, liczy też to, co zostawiła po sobie fixture.**
   `test_migracja_zostawia_kopie_bazy` padał raz na kilkanaście przebiegów, i to nie
   na „zero kopii”, jak sugerował komunikat, tylko na **dwie** — `assert len(kopie) == 1`
   pokazuje własny opis w obie strony. Druga kopia była z `db.init()` w fixture
   `srodowisko`: `SCHEMAT` to schemat 1, kolumny `katalog` i `nr_operatu` dokładają
   migracje, więc **świeżo założona baza też przechodziła migrację** i też dostawała
   kopię. Zwykle obie kopie powstawały w tej samej sekundzie, a nazwa ma rozdzielczość
   sekundy — druga nadpisywała pierwszą i wychodziło „jedna”. Gdy trafiły w różne
   sekundy, test padał. Poprawka jest w `db.init()` (świeżej bazy nie ma po co
   kopiować — nie ma w niej czego ratować), a nie w asercji. Wniosek na przyszłość:
   **przy losowym padnięciu sprawdź, czy nie ma wyścigu z zegarem** — nazwa z datą
   co do sekundy zachowuje się inaczej w zależności od tego, kiedy zaczął się test.
   Odtworzenie: pętla po samym teście, ok. 3 padnięcia na 40 przebiegów.
23. **Wątki demoniczne z testu przeżywają test.** `cykl_zycia` startuje pobieranie
   TERYT-u, `/generuj` — przygotowanie podglądów; oba czytają `db.BAZA_DANYCH`
   i `operaty.WYNIKI` **w chwili wywołania**, więc taki wątek po sprzątnięciu
   monkeypatcha pisze do prawdziwych `dane/` i `wyniki/` autora, i to po cichu, bo oba
   łykają każdy wyjątek. Fixture `srodowisko` czeka teraz na nie w swoim sprzątaniu
   (`_zaczekaj_na_watki`), póki podmienione ścieżki jeszcze stoją. Czeka w `srodowisko`,
   a nie w `klient`, bo własny TestClient stawia też `test_word.py`.
24. **Znacznik bez domknięcia nie może odkładać ramki na stosie stylów.** W `app/tekst.py`
   `<br>` trafiał na stos razem ze zwykłymi znacznikami, a że nie ma `</br>`, kolejne
   `</p>` zdejmowało ramkę po nim zamiast po akapicie — styl akapitu zostawał włączony
   **do końca tekstu**. Objaw: wklejka z Worda `<p style="font-weight:700">pierwsza<br>
   druga</p><p>zwykła</p>` wychodziła pogrubiona w całości, a w edytorze wystarczyło
   pogrubić coś, nacisnąć Enter i pisać dalej. Dotyczy każdego pustego znacznika
   (`br`, `img`, `hr`), stąd lista `PUSTE`. Uwaga przy diagnozie: **przypadek bez
   złamania wiersza działa poprawnie**, więc łatwo uznać, że parser jest w porządku.

25. **Test bez fixture `srodowisko` pisze tam, gdzie pokazuje `app.config`.** Testy
   wydanych formatek muszą czytać prawdziwe `szablony/`, więc nie mogą wziąć
   `srodowisko` — i przez to nie miały podmienionej **bazy**. `przygotuj_kontekst`
   rezerwuje numer operatu, więc każde uruchomienie testów podbijało autorowi licznik
   w `dane/operaty.sqlite3` (doszedł do 463 przy czterech operatach w historii).
   Lokalnie nie było tego widać, bo baza istnieje i wszystko przechodziło; **wyszło
   dopiero w CI**, gdzie bazy nie ma w ogóle — dziewięć testów padło na
   `no such table: liczniki`. Wniosek: gdy test wywołuje cokolwiek z `app.db`,
   sprawdź, czy ma podmienioną ścieżkę bazy; strażnikiem jest teraz autouse
   `bez_prawdziwej_bazy` w `conftest.py`. Podmienia **samą ścieżkę** — tabele zakłada
   dopiero fixture `baza`, bo `db.init()` przy każdym z prawie czterystu testów
   wydłużył przebieg na runnerze z 25 s do 2,5 minuty (kilka transakcji sqlite
   z `fsync` na plik). Zapomniana fixture kończy się głośnym `no such table`,
   a nie cichym pisaniem do bazy autora — i o to chodzi.

26. **Nazwa katalogu ze znacznikiem czasu psuje poprawianie operatu.** Gdy szablon nie
   ma licznika, operat nie dostaje numeru i katalog nazywa się wzorcem nazwy pliku plus
   datą **co do sekundy** — a przy poprawianiu znacznik liczył się od nowa, więc
   poprawka trafiająca w następną sekundę zakładała katalog obok. Poprzednie dokumenty,
   razem z mapami dołożonymi ręcznie, zostawały w starym, a wpis w historii wskazywał
   już nowy. W testach wyglądało to na wyścig z wątkiem podglądów: `test_sekcje.py`
   padał ~1 raz na 5 przebiegów, **za każdym razem w innym teście**, bo wszystko
   zależało od tego, czy zegar tyknął między dwoma żądaniami. Teraz przy poprawianiu
   nazwa katalogu bierze się z historii (`poprzedni["katalog"]`), a znacznik zostaje
   tylko dla nowych robót. Wniosek ogólny ten sam co w pułapce 22: **przy losowym
   padnięciu najpierw sprawdź zegar i kolejność, dopiero potem wątki.**

27. **Parser HTML ignoruje pierwszy znak nowej linii po `<textarea>`.** Wartość
   zaczynająca się pustą linijką (brat zsuwa nią wpis OFU do drugiego wiersza
   sąsiedniej kolumny) traciłaby jedną linijkę **przy każdym** „Popraw”
   — po cichu i kumulatywnie, aż wpis wjedzie na złą wysokość. Dlatego makro
   `pole_sekcji` w `formularz.html` wstawia dodatkowe złamanie zaraz po `>`:
   parser zjada to z szablonu, a wartość brata zostaje nietknięta. Drugi zjadacz
   siedział po stronie serwera: `strip()` w `odczytaj_dane` — stąd
   `_przytnij_wielolinijkowe`, które ucina tylko ogon i spacje przed pierwszym
   znakiem, ale nie początkowe entery.

28. **Strona błędu miała własny, okrojony kontekst — i przez to nie była stroną.**
   `strona_bledu` budowała słownik z ręki (`naglowek`, `wyjasnienie`, `konwerter`,
   `wersja`), a `base.html` czyta w stopce `statystyki.operat`. Odczyt **pola**
   z nieistniejącej zmiennej to w Jinja `UndefinedError`, nie pustka — render padał
   i wchodził zapasowy `HTMLResponse` z gołym `<h1>` i `<p>`. Brat dostawał więc
   komunikat po polsku, ale bez stylów, nagłówka i menu, czyli dokładnie wtedy,
   gdy najbardziej potrzebuje drogi powrotnej. Testy tego nie widziały, bo sprawdzały
   samą treść komunikatu, a ta jest w obu wersjach ta sama. Wniosek: **kontekst stron
   buduj jednym miejscem** (`_widok`), a testy stron błędu pytaj o to, czy przyszła
   cała strona (`<!doctype`, znacznik nagłówka, arkusz stylów).

29. **`id()` obiektu lxml nie jest identyfikatorem węzła.** python-docx/lxml tworzą
   obiekty opakowujące węzły XML **w locie**: `akapit.getparent()` daje nowy obiekt,
   który po wyjściu z zasięgu idzie do śmieci, a `id()` bywa potem użyty ponownie dla
   **innego** węzła. Słownik `{id(wiersz): klucze}` scalał więc czasem dwa wiersze
   tabeli w jedną grupę (przy czerwienieniu użytków). Objaw jest podręcznikowo mylący:
   **u autora zielono, w CI czerwono** — inna wersja Pythona, inne momenty zbierania
   śmieci, więc kolizja `id()` trafia gdzie indziej. Trzymaj referencje (lista par
   `(element, dane)`) i porównuj tożsamość, albo klucz po czymś trwałym z samego XML-a.

30. **Stronę główną czyta nie tylko człowiek.** Kontrola startu w `uruchom.py`
   (`serwer_odpowiada`, pułapka 21) pobiera `/` przy każdym uruchomieniu — więc
   jednorazowy znacznik „co nowego”, kasowany **przy odczycie**, znikał, zanim
   przeglądarka w ogóle się otworzyła. Okno nowości nie pokazało się nigdy nikomu,
   kto startuje przez `start.bat`; wyszło dopiero na instalacji testowej „jak
   u brata” — kopia robocza startuje uvicornem wprost, bez tej kontroli, i u autora
   wszystko wyglądało dobrze. Wniosek: **komunikat jednorazowy gaś przy potwierdzeniu
   przez użytkownika (POST z przycisku), nigdy przy samym renderze** — render strony
   nie jest dowodem, że ktoś ją widział.

31. **Pseudoelement z ujemnym `z-index` maluje się nad tłem swojego rodzica, jeśli
   rodzic tworzy kontekst** (`position: sticky` + `z-index`, jak pasek u góry). Pas tła
   dorobiony jako `header::before { z-index: -1 }` miał leżeć pod pastylką, a przeciął
   ją beżowym prostokątem — na szerokim oknie niewidoczny (ten sam kolor co tło strony),
   na wąskim od razu. Pas stoi teraz osobno (`body::before`, `position: fixed`,
   `z-index` między treścią a paskiem).

32. **Zrzut z Chrome'a bez okna zaraz po skoku do kotwicy wychodzi pusty** (`/pomoc#pdf`)
   — przy starym arkuszu stylów dokładnie tak samo, a strona po najmniejszym przewinięciu
   rysuje się normalnie. Tak samo zrzut w podglądzie zaraz po `scrollTo` potrafi pokazać
   pasek w połowie ekranu. To przypadłość zrzutu, nie błąd strony — zanim zaczniesz
   szukać w CSS, porównaj ze starym arkuszem. Prawdziwy problem z kotwicami był inny:
   przyklejony pasek zasłaniał cel przewinięcia, stąd `html { scroll-padding-top }`.

33. **Aktualizacja podmienia szablony pod działającym jeszcze programem.** Brat zostawia
   program w schowanym oknie i klika skrót drugi raz: `start.bat` aktualizuje pliki,
   a stary proces zostaje w pamięci ze starym kodem Pythona — **ale Jinja sama wczytuje
   zmienione szablony z dysku**, a style i skrypty i tak serwuje z plików. Szablon wołający
   coś, czego stary proces nie zna (funkcja w `env.globals`, nowa zmienna kontekstu użyta
   w pętli albo wywołana), wywracał wtedy **każdą** stronę, łącznie ze stroną błędu —
   wyszło w przeglądzie przed wydaniem wyglądu B, kiedy ikony były jeszcze funkcją z
   Pythona. Zasady: pomocnicze rzeczy dla szablonów robi się **makrami w szablonach**;
   nowa zmienna kontekstu ma mieć w szablonie zapas (`or 'domyślna'`, `is defined`).
   Pilnują tego `test_szablony_nie_polegaja_na_nowych_funkcjach_z_pythona` i
   `test_stary_proces_z_nowymi_szablonami_nie_wywraca_stron`. Od tego wydania
   `uruchom.py` rozpoznaje, że program już działa, i zamiast drugiego serwera otwiera
   przeglądarkę z prośbą o zamknięcie starego okna.

34. **`monkeypatch.undo()` w teście cofa także podmiany zrobione przez fixture.**
   `srodowisko` i `bez_prawdziwego_motywu` podmieniają ścieżki tym samym, jednym na test
   obiektem `monkeypatch` — więc `undo()` w środku testu przywraca **prawdziwe** `dane/`
   i dalsza część testu czyta (albo pisze) pliki autora. Wyszło na teście koloru: po
   `undo()` przeczytał kolor z `dane/motyw.txt` kopii roboczej zamiast swojego. Podmiana
   tylko na kawałek testu to `with monkeypatch.context() as podmiana:`.

35. **Numer z licznika nie może być w teście wpisany razem z rokiem.** Licznik liczy
   w bieżącym roku, więc asercja `== "001/2026"` przechodzi do 31 grudnia, a 1 stycznia
   czerwienieje bez żadnej zmiany w kodzie — i to akurat wtedy, gdy nikt nie pamięta,
   skąd się wzięła. Numery z licznika buduj z `date.today().year` (`ROK` w
   `test_numeracja.py` i `test_zderzenia.py`); numer **wpisany z ręki** może mieć rok
   na sztywno, byle test nie zakładał, że licznik go zna albo nie zna.

36. **Poprawny JSON to nie zawsze słownik.** `json.loads` na `operat.json` z `[]` albo
   `null` (ręczna edycja, przerwany zapis) nie rzuca wyjątku, tylko oddaje listę albo
   `None` — a każde wywołanie woła potem `.get`. Dopóki opisy katalogów czytała sama
   lista operatów, jeden taki plik wywracał stronę główną; odkąd czyta je też licznik
   numerów, wywracał także formularz i zapis nowego operatu. `operaty.opis` oddaje
   więc pusty słownik dla wszystkiego, co słownikiem nie jest.

37. **cmd czyta `start.bat` po kawałku, a aktualizator podmienia go w trakcie.** cmd
   wykonuje plik wsadowy linijka po linijce, za każdym razem sięgając do pliku na dysku,
   i pamięta tylko, na którym **bajcie** skończył. Aktualizator jest wołany **z**
   `start.bat` i ten plik nadpisuje — po jego wyjściu cmd czyta dalej od tego samego
   bajtu, ale już w nowym pliku. Dlatego wszystko do wiersza
   `.venv\Scripts\python -m app.aktualizacja` włącznie jest **zamrożone bajt w bajt**
   (skrót sprawdza `test_poczatek_start_bat_do_aktualizacji_jest_zamrozony`): zmiana
   choćby komentarza przed tym wierszem przesunęłaby bajty i cmd trafiłby w środek
   jakiejś linijki nowego pliku. Gdyby początek naprawdę trzeba było zmienić — w dwóch
   wydaniach: najpierw nowy kod za tym wierszem, dopiero potem porządki przed nim.
   Reszta to **jeden blok w nawiasach**, który cmd wczytuje w całości przed wykonaniem,
   zakończony `exit /b` — potem cmd do pliku już nie sięga, więc nie przeszkadza mu
   podmiana `start.bat` przez drugie uruchomienie w czasie pracy programu. W bloku nie ma
   komentarzy ani nawiasów w tekstach `echo` (jedno i drugie potrafi rozbić blok),
   a zmienne `%…%` rozwinęłyby się raz, przy wczytaniu całego bloku.
   Sprawdzone na Windowsie (23.09.2026) przejściem ze `start.bat` z wydania 113:
   aktualizacja, nowy blok, drugi start i podmiana pliku na śmieci w trakcie pracy
   programu — okno nie doczytało ani linijki. **Jedna luka zostaje, jednorazowo:** okno
   ze **starym** `start.bat`, w którym serwer działa od wcześniej, stoi za wierszem
   `uruchom.py` (bajt 2384 starego pliku, a w nowym to środek komentarza). Jeśli w tym
   czasie drugie uruchomienie przyniesie nowy plik, a pierwszy serwer skończy się inaczej
   niż zamknięciem okna (Ctrl+C i „N”, awaria), cmd wypisze „'chamiany' is not
   recognized…” i uruchomi program jeszcze raz. Bez szkody i tylko przy tym przejściu —
   od nowego pliku chroni blok z `exit /b` — więc świadomie tego nie łatamy.

38. **Sprawdzając, czy test łapie błąd, pilnuj plików `.pyc`.** Python uznaje
   skompilowany `.pyc` za aktualny, gdy zgadza się **czas modyfikacji źródła co do
   sekundy i jego rozmiar**. Dwie kolejne „mutacje” tej samej długości zapisane w tej
   samej sekundzie (np. `if isinstance(blad, X):` → `if False:` w dwóch miejscach tego
   samego pliku) dają więc test uruchomiony na kodzie **poprzedniej** mutacji — zielony
   wynik, choć test działa. Wyszło przy sprawdzaniu strażnika Worda. Puszczając testy na
   zepsutym kodzie, ustaw `PYTHONPYCACHEPREFIX` na świeży katalog przy każdym
   uruchomieniu, a po wszystkim skasuj `__pycache__`.

39. **Promień 999 px i sprężyna nie idą w parze.** Pastylka zmieniająca kształt pod
   kursorem albo przy wciśnięciu (`999px` → `12px`) animuje się sprężyną
   (`--sprezyna`, przestrzelenie ok. 10% drogi). Przy drodze 987 px już 1% przestrzelenia
   to wartość ujemna, którą przeglądarka przycina do zera — rogi na chwilę robiły się
   **ostre**, zanim się zaokrągliły (brat zauważył to na zielonej plakietce „PDF: …”).
   Drugi skutek tego samego: gdy suma promieni na boku przekracza jego długość,
   przeglądarka skaluje w dół **wszystkie cztery** rogi tym samym współczynnikiem — więc
   przy `999px 6px 6px 999px` wewnętrzne rogi przycisków w grupie wychodziły ostre zamiast
   lekko zaokrąglonych. Dlatego pastylka, która zmienia kształt, ma promień z własnej
   wysokości (pół wysokości albo trochę więcej); wyższe przyciski podają go przez
   `--pastylka` — ustawiony wprost `border-radius` z mocniejszym selektorem przebiłby
   `:active` i przycisk przestałby reagować kształtem. `999px` zostaje tylko tam, gdzie
   nic się nie animuje. Pilnuje tego `test_rogi_nie_ostrzeja_w_trakcie_zmiany_ksztaltu`:
   przewija animację klatka po klatce (`getAnimations()` + `currentTime`) i liczy rogi
   tak, jak rysuje je przeglądarka — `getComputedStyle` pokazuje wartości sprzed
   skalowania.

40. **Word robiący podgląd trzyma dokument bez prawa zapisu dla innych.**
   `Documents.Open(..., ReadOnly=True)` brzmi niewinnie, ale sprawdzone na prawdziwym
   Wordzie: zapis python-docx do tego pliku w tym czasie to `PermissionError`, a eksport
   i tak daje starą treść. Podgląd rusza w tle zaraz po „Zapisz”, więc szybkie „Popraw”
   → „Zapisz” dostawało „dokument otwarty w Wordzie — zamknij go”, choć brat żadnego
   nie miał otwartego; trzymał go program. Dlatego dokumenty zapisuje
   `operaty.zapisz_dokument`: przy odmowie czeka na koniec podglądu (`_BLOKADA_PODGLADU`,
   najwyżej `CZEKAJ_NA_PODGLAD`) i próbuje jeszcze raz, a gdy podgląd stoi na zawieszonym
   Wordzie — `PlikWPodgladzie` z własnym komunikatem. Blokady **nie** bierzemy przy
   każdym zapisie: kazałaby każdemu „Zapisz” czekać na komplet podglądów. Z tego samego
   powodu `usun_dokumenty_programu` bierze ją tylko wtedy, gdy ma co kasować. Wszystko,
   co czeka na tę blokadę w trasie zapisu (zapis dokumentu, sprzątanie, `przenies`),
   czeka **z limitem**: siedzi pod `_BLOKADA_ZAPISU`, więc bez limitu podgląd na
   zawieszonym Wordzie wstrzymywał każde następne „Zapisz”. Komunikaty mówią o obu
   możliwościach (nasz podgląd albo Word brata), bo po samej odmowie ich nie odróżnimy.
   Na Linuksie (LibreOffice) tego nie widać — LO nie blokuje pliku.

42. **„Jedyny nowy `WINWORD.EXE`” to za mało, żeby zamknąć proces.** Strażnik ustalał
   swój proces jako jedyny nowy względem listy sprzed startu. Gdy nasz Word zdążył
   zniknąć, a brat w tym czasie otworzył swojego, jedynym nowym był **Word brata**
   z niezapisanym dokumentem — a policzony drugi raz po zamknięciu naszego, wskazywał
   go na pewno. Dlatego `_Straznik._ustal_nasz` sprawdza też **czas utworzenia**
   procesu (`_utworzony`, pywin32): nasz powstaje w chwili `DispatchEx`, proces
   utworzony później niż `OKNO_STARTU` to nie nasz. Raz ustalony numer jest
   zapamiętywany, a zamknięty proces nie jest szukany drugi raz. Przy okazji rozstrzyga
   to dwa nowe procesy naraz, na których strażnik dotąd czekał bez końca. W testach
   atrapa zwraca „czas nieznany” — zmyślone numery procesów trafiałyby na Windowsie
   w prawdziwe procesy komputera.

41. **Testy chodzące na Windowsie autora sprawdzają czasem co innego niż w CI.** Trzy
   przypadki z jednej rundy (23.09.2026): `subprocess.run(text=True)` bez `encoding`
   dekoduje stroną kodową systemu (na polskim Windowsie cp1250), więc UTF-8 z Chrome'a
   wracało jako „OtwĂłrz” — test przeglądarkowy czerwony tylko na Windowsie. Atrybut
   „tylko do odczytu” (`chmod`) **nie** udaje pliku otwartego w Wordzie: `os.access`
   widzi atrybut, a uchwytu Worda nie, więc test na atrybucie przepuściłby sprawdzanie,
   które u brata nie zauważy otwartej formatki — na Windowsie blokadę robi prawdziwy
   uchwyt z `FILE_SHARE_READ` (`_OtwartyWWordzie` w `test_aktualizacja.py`). A Chrome
   i Edge nie leżą w `PATH`, więc testy przeglądarkowe pomijały się po cichu — szukamy
   ich też w standardowych katalogach instalacji.

## Stan na teraz — przetestowane end-to-end

Formularz → `.docx` → PDF → sklejenie kilku PDF-ów w jeden. Działa: powtarzalne wiersze tabeli
(z wklejaniem z Excela), sekcje warunkowe, automatyczna numeracja (`001/2026`), daty w formacie
`31.07.2026` i `31 lipca 2026 r.`, powielanie poprzedniego dokumentu, historia.

**Wszystkie cztery formatki operatu to prawdziwe dokumenty brata**, po przejściu
`ujednolic_wyglad.py` i `popraw_szablon.py`: spis treści, sprawozdanie techniczne
oraz wykazy zmian danych ewidencyjnych dotyczące budynku i działki — oba pionowe
i zbudowane tak samo (od 19.08.2026 wykaz działki powstaje z formatki budynku,
jedna działka na stronę). Wygląd sprawdzony na Wordzie
u brata — po serii poprawek,
w których to on decydował o pogrubieniach, a skrypt o reszcie.

Piąta formatka, **oświadczenie do PINB** (10.12.2026), nie należy do operatu: to pismo,
które brat robił dotąd ręcznie w Wordzie, przebudowane skryptem
`utworz_oswiadczenie_pinb.py` na strój operatu (logo, stopka, krój, tabela tej samej
szerokości co w wykazach). Mieści się na jednej stronie.

Spis treści mieści się na jednej stronie A4 z kompletem 13 pozycji, a podpis zostaje
przypięty do dołu strony niezależnie od jego długości. Sprawozdanie zajmuje dwie strony
i świadomie **nie walczymy o jedną** — przy dłuższym opisie przebiegu i tak by się nie
zmieściło (decyzja brata). Oba wykazy mieszczą się na jednej.

Formatki przeszły kilka rund poprawek brata. Przy każdej podmianie sprawdzaj nie tylko
to, czy skrypt się wykonał, ale **czy nie cofnął jego zmian** — najprościej porównaniem
biegów tekstu przed i po (pogrubienia, wyrównanie, liczba tabulatorów, liczba akapitów).
Cztery razy okazało się, że cofnął.

Wykrywanie konwertera PDF: Word (COM) → LibreOffice zainstalowany → LibreOffice przenośny
w katalogu `libreoffice/` obok programu. Stan widać w prawym górnym rogu aplikacji.

Ścieżka wordowa sprawdzona na Windows 11 + Office 16.0 (Python 3.14): formularz → `.docx` →
PDF (ok. 1,5 s na dokument) → złożenie operatu przez `POST /scal/{katalog}`. Po konwersji nie zostaje proces
`WINWORD.EXE`. Gdy Word wywali się w trakcie, kod próbuje jeszcze LibreOffice’em (jeśli jest),
a jak go nie ma — pokazuje po polsku, że Word czeka pewnie z otwartym oknem dialogowym.

Aktualizacja sprawdzona na symulacji (skrypt jednorazowy, podstawione `file://` zamiast
GitHuba, instalacja z bazą + własnym szablonem brata): przeżywają baza, historia, licznik
numeracji, `wyniki/` i oba jego szablony; przychodzi nowy kod, nowe
`requirements.txt` i brakujące wzorce; powstaje kopia w `dane/kopie/`. Sprawdzone też
ścieżki „brak internetu" i „wersja aktualna" — obie kończą się startem programu.
Świeża instalacja i aktualizacja `.venv` przez `start.bat`: też przetestowane.

Pole typu `teryt` sprawdzone od końca do końca: pierwsze uruchomienie ściąga z GUS-u 3636
jednostek (16 województw / 380 powiatów / 3240 jednostek ewidencyjnych, rejestr na 2026-01-01)
w tle, bez blokowania startu; kaskada w przeglądarce zawęża listy, obręby dociągają się
z ULDK przy pierwszym wybraniu gminy (0,12 s) i potem lecą z bazy (0,03 s). Wybór przeżywa
błąd walidacji i „Popraw i wygeneruj ponownie”. Do dokumentu wchodzą nazwy i identyfikatory
osobnymi znacznikami (`{{ polozenie_obreb }}` = Baczków, `{{ polozenie_obreb_teryt }}` =
120102_2.0001).

Pobieranie obrębów dla całej Polski przetestowane w przeglądarce: 3240 jednostek w ok. 100 s
(4 zapytania naraz), 54 251 obrębów w 3227 jednostkach — 13 jednostek ULDK nie zna i to
normalne. Pasek postępu, przerwanie w połowie i „Pobierz brakujące” (wznawia tylko to,
czego nie ma) działają; drugie kliknięcie w trakcie nie startuje drugiego pobierania.

Sprawdzanie numeru działki działa na żywym ULDK (02.08.2026): `120101_1.0006.6002` →
„✓ Jest taka działka w ewidencji”, numer zmyślony → pomarańczowe „ewidencja nie zna”,
kilka numerów w jednym polu (`6002, 999999`) → wskazany ten zły. Formularz przez cały
czas da się wysłać. Uwaga przy diagnozie: **`GetParcelById` dokłada do „-1 brak wyników”
własny komunikat o „błędnym formacie odpowiedzi XML”** — to bałagan po stronie GUGiK-u,
a nie objaw naszego błędu; patrzymy wyłącznie na kod w pierwszej linii. Przykład
z ich dokumentacji (`141201_1.0001.1/2`) też zwraca „brak wyników”, więc nie nadaje się
na test poprawności formatu — do sprawdzenia bierz identyfikator z `GetParcelByXY`.

Numer operatu jest **rezerwowany przed wypełnieniem szablonu** (musi wejść do treści
dokumentu), a po nieudanym generowaniu oddawany przez `db.zwolnij_numer` — warunkowym
`UPDATE ... WHERE stan = ?`, żeby nie cofnąć licznika, który w międzyczasie ruszył dalej.
Sprawdzone: trzy nieudane próby między dwoma dobrymi dokumentami dają `001` i `002`,
bez dziury.

## Testy

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
```

Chodzą w kilkanaście sekund, bez sieci i bez Worda (konwersja jest podmieniana na atrapę;
jeden test oznaczony markerem `konwerter` używa prawdziwego LibreOffice'a, gdy jest).
Żaden test nie dotyka prawdziwych `wyniki/` i `dane/` — `tests/conftest.py` podmienia
ścieżki **w każdym module z osobna**, bo `from .config import WYNIKI` przywiązuje je
do modułu w chwili importu. Samą bazę chroni dodatkowo fixture **autouse**
`bez_prawdziwej_bazy`: testy sprawdzające wydane formatki celowo nie biorą `srodowisko`
(bo ono podmienia `szablony/` na pusty katalog), więc bez tego szły do bazy autora
i przy każdym uruchomieniu podbijały mu licznik numeracji — patrz pułapka 25.

Co pilnują, w kolejności od najbardziej bolesnych doświadczeń:

| Plik | Czego pilnuje |
| --- | --- |
| `test_ujednolic_wyglad.py` | że skrypt **nie cofa decyzji brata** (pogrubienia w treści i w etykietach, rozmiar nagłówka, ciąg tabulatorów), jest idempotentny, a wydane formatki przechodzą kontrolę kolejności OOXML (także pełną kolejność właściwości akapitu, biegu, tabeli, komórki i sekcji) — czyli otworzą się w Wordzie |
| `test_szablony.py` | że każda formatka daje się wczytać, nic nie wpada do „Pozostałych pól”, a **dokumenty dodatkowe nie używają znaczników, których formularz nie zbiera** (to najcichszy sposób zepsucia operatu: puste miejsce zamiast błędu) |
| `test_generator.py` | numeracja bez dziur, poprawianie nieznużywające numeru, formaty dat, brak `{{ }}` w gotowym pliku |
| `test_aktualizacja.py` | że `dane/` i `wyniki/` przeżywają, szablony są lustrzane, a nieudana aktualizacja zostawia działający program (GitHub podstawiony przez `file://`); że **plik otwarty w innym programie nie zostawia połowicznej aktualizacji**, awaria w połowie wraca do poprzedniej wersji, a przerwana nie zmienia numeru w `WERSJA`; że nieudane sprzątanie po udanym kopiowaniu nie cofa aktualizacji |
| `test_db.py` | migracje starej bazy bez utraty historii i licznika; że kopia powstaje **przed** migracją i tylko wtedy, a nie przy zakładaniu bazy od zera; że połączenie **zamyka plik** (inaczej Windows blokuje bazę); że sprzątanie kopii bazy liczy czas, a nie kolejność liter („schemat10” < „schemat2”) |
| `test_word.py` | ścieżka przez Worda (COM) — tylko Windows z Office, nigdy w CI; opis niżej |
| `test_trasy.py` | formularz → operat przez HTTP, polskie strony błędów, brak wyjścia poza `wyniki/` |
| `test_operaty.py`, `test_pdf.py` | nazwy katalogów i plików, kolejność sklejania, komunikat przy uszkodzonym PDF; strażnik czasu Worda na atrapie COM (**zamyka tylko nasz proces**, nie zamyka niczego, gdy nowych jest kilka, pilnuje też zamykania Worda, po zawieszeniu nie startuje go drugi raz, a **przez 10 minut podglądy i miniatury go nie ruszają**, choć składanie próbuje) i że **składanie ani zapis operatu nie zamrażają reszty programu**, a zapisy dalej idą po kolei; że wsad zgłasza każdy gotowy dokument — Word zaraz po jego eksporcie, LibreOffice po swoim uruchomieniu, przy ponowieniach pojedynczo każdy po swojej konwersji — a błąd zgłoszenia nie zatrzymuje wsadu ani nie spycha go na ponowienia pojedynczo; że w LibreOffice'ie **pliki o tej samej nazwie** (pismo z programu i dawne pismo brata `oswiadczenie_PINB.doc`, także różniące się wielkością liter) idą osobnymi uruchomieniami, a bez zderzeń wsad zostaje jednym; że zapisy `operat.json` przy „Złóż PDF” i przy „Popraw” **nie cofają się nawzajem**, a odczyt **czeka na trwający zapis** (z obciętego pliku „Popraw” bez zmiany numeru kasowało bieżący złożony operat) |
| `test_statystyki.py` | że licznik **nie cofa się po archiwizacji** operatu i **nie rośnie** od plików dołożonych przez brata — na tym wyłożyła się pierwsza wersja |
| `test_uruchom.py` | że konsola chowa się **tylko po udanym starcie** i że obcy serwer na porcie nie uchodzi za nasz program; że **początek `start.bat` do wiersza aktualizacji jest zamrożony**, reszta to jeden blok, a nieudany `pip` nie kończy startu; że brak biblioteki — także za stara wersja — to polski komunikat, a błąd importu w samym programie nie udaje braku biblioteki |
| `test_zmiany.py` | że `ZMIANY.md` **jedzie do brata przy aktualizacji** i że wydana wersja ma swój wpis w historii |
| `test_warianty.py` | że własna formatka **przeżywa aktualizację** i że poprawianie operatu bierze tę formatkę, którą naprawdę powstał, a nie dzisiejszą domyślną |
| `test_uldk.py` | że milczenie ULDK **nie wygląda jak zły numer** — najważniejszy test w tym pliku |
| `test_teryt.py` | że zmiana strony GUS-u **nie czyści bazy** (przychodzi HTML zamiast ZIP-a), że gmina miejsko-wiejska nie wchodzi do listy, że obręby lecą z bazy zamiast z sieci i że przerwane pobieranie hurtowe **nie dobija paska do końca** |
| `test_opisy_wzorcowe.py` | że opis dostarczony z programem pojawia się sam po aktualizacji, ale **skasowany przez brata nie wraca** i nie nadpisuje jego własnej kopii |
| `test_sekcje.py` | że kilka wykazów w jednym operacie daje kilka tabel, każdą z własnymi danymi i nagłówkiem, a łamanie strony stoi **między** nimi, nie po ostatnim |
| `test_tekst.py` | że do dokumentu wchodzi **tylko** pogrubienie, kursywa i podkreślenie, a `{{r }}` w formatce jest konieczne — przy zwykłym `{{ }}` powstaje plik, którego Word nie otworzy; pilnuje też, żeby styl akapitu **nie rozlewał się** za złamanie wiersza (patrz pułapka 24) |
| `test_miniatury.py` | że pdfium nie jest wołany dwoma wątkami naraz (objawem jest zgaszony program, nie wyjątek) i że plik niebędący PDF-em nie wywraca strony składania |
| `test_wyglad.py` | że **kolor programu nie zmienia dokumentów** (ten sam operat poprawiony po zmianie koloru daje pliki Worda identyczne bajt w bajt, a tabela `ustawienia` — czyli dane formatek — nie zmienia się w ogóle), że wybór obowiązuje na każdej stronie — także na stronie błędu — a zepsuty plik koloru daje kolor domyślny, że każdy motyw z listy ma paletę w arkuszu; że **stary proces z nowymi szablonami nie wywraca stron** (pułapka 33); do tego ikony (każda wołana nazwa ma kształt) i podświetlona zakładka |
| `test_przegladarka.py` | układ mierzony w prawdziwej przeglądarce (Chrome/Chromium bez okna, `--dump-dom`): **kafelki przy składaniu PDF-a mają równą wysokość** niezależnie od długości nazwy pliku (w co najmniej dwóch rzędach — w jednym siatka wyrównuje wysokości sama i test niczego by nie odróżnił), **lista operatów nie wystaje poza stronę** przy 1280, 900 i 700 px, próbki koloru mieszczą się w kartach, drugie „Zapisz” nie wysyła formularza drugi raz, a numer z ręki dużo wyższy niż kolejny wymaga potwierdzenia (odmowa nie blokuje formularza); że **rogi nie ostrzeją w trakcie zmiany kształtu**, a pastylki zostają pastylkami (pułapka 39); że **rodzaj pracy włącza kartę PINB**, adresat idzie za powiatem działki (także po „Popraw” i „Powiel”), a wpisanego ręcznie albo wybranego z listy innego urzędu nie rusza — także po błędzie, gdy formularz wraca bez powiatu; że podpowiedź zmieniona w wyszarzonej karcie **dochodzi do serwera** (`FormData` z ukrytym polem, także przy operacie bez powiatu), „— wybierz —” nie przywraca urzędu zapisanego powiatu, a adresat inny niż urząd powiatu działki ma pod listą zdanie — gasnące po zmianie województwa; że **adresat zdjęty przy zapisie z błędem nie wraca** przy następnym „Zapisz” ani drugim błędzie; że **pozycje spisu treści dalej włączają swoje karty**, a przełącznik wyłączony przez swój włącznik wyłącza dalej — skrypt przełączników przerobiono pod listę wyboru. Pomija się sam, gdy nie ma przeglądarki (i przy Chromium ze Snapa, który nie widzi `/tmp`); na runnerze CI Chrome jest |
| `test_instalacja_testowa.py` | że instalacja testowa z `--z-commita` powstaje z paczki starego commita i ma cofnięty numer — inaczej `start.bat` uznałby ją za aktualną i przejścia nie dałoby się sprawdzić |
| `test_poprawianie.py` | że „Popraw” nie gubi danych: **wartość listy spoza dzisiejszych opcji** zostaje, a **dane sekcji wyłączonej w spisie treści** przeżywają zapis (w historii, w `operat.json` i w formularzu po błędzie), choć do dokumentu i na stronę operatu nie wchodzą; że formularz po błędzie ma w wyłączonych polach **wartości startowe** (dzisiejsza data, „GNSS”), ale nie w polu wyczyszczonym przez brata i nie w zapisie — także przy „Popraw”; `_pole_aktywne` czyta przełączniki tak jak skrypt formularza, a tam, gdzie przeglądarka pola nie wyłącza (tabela, TERYT, `klucz:on`, lista „dokumenty”), nie zgaduje — a pole włączane pozycją listy „dokumenty” nie uchodzi za nieobecne, więc dane odznaczonego dokumentu nie zostają |
| `test_zderzenia.py` | że to, co brat robi obok programu, nie psuje operatów: **numer wpisany z ręki nie wchodzi do cudzego katalogu**, „Powiel” go nie przenosi, dokument otwarty w Wordzie i PDF otwarty w czytniku dają komunikat, co zamknąć (a nie „literówkę w formatce” ani stronę błędu), **usuwanie przy otwartym pliku nie kasuje niczego**, zepsuta formatka dodatkowa zostawia stary plik i nie zjada numeru, nieudany nowy operat nie zostawia katalogu z samym opisem, a **stary złożony PDF po zmianie numeru roboty nie wchodzi do nowego** (także gdy jest otwarty w czytniku i usunąć się go nie da) |
| `test_numeracja.py` | że **licznik nie wydaje numeru, który ktoś już ma** — wpisanego kiedyś z ręki (także bez zer: „1/2026” to „001/2026”), z historii (także operatu w archiwum), z katalogu po utracie bazy — i że szary numer w formularzu to ten, który operat naprawdę dostanie; że zapora nie wpuszcza nowego operatu do cudzego katalogu; że **zmiana numeru przy „Popraw” przenosi cały katalog** (z mapami i ułożeniem kafelków), przy otwartym pliku nie rusza niczego, a po padniętym wypełnianiu następna poprawka nie rozbija operatu; że na danych po dawnych błędach (**dwa wpisy, jeden katalog**) „Popraw” i „Usuń” nie ruszają operatu, do którego katalog należy — także przy literówce w numerze, przy folderze założonym przez brata i po nieudanym zapisie; że stary złożony PDF znika raz, przy zmianie numeru roboty **tego** wpisu |
| `test_oswiadczenie_pinb.py` | że pismo do PINB powstaje tylko przy inwentaryzacji, z danych karty i „Położenia”, **nie jest kafelkiem ani stroną scalonego PDF-a**, a „Złóż PDF” robi osobny PDF nazwany jak plik Worda — także gdy operat się nie złoży (PDF otwarty w czytniku to komunikat) — ale **aktualnego nie nadpisuje** (kopia podpisana zostaje, także skan bez metadanych), po „Popraw” robi go od nowa — także gdy PDF przyjechał z komputera ze spieszącym zegarem, a sama data pliku Worda go nie postarza; urwany zapis nie zostaje w katalogu, a pełny dysk to komunikat o dysku, nie o Wordzie; plik dołożony przez brata, na którym staje Word, nie zabiera pismu podglądu; awaria pisma nie zatrzymuje operatu, a Word zawieszony na operacie **nie startuje drugi raz** dla pisma; że stary proces z nowymi szablonami pokazuje kartę bez list, mówi, że pismo powstanie dopiero po ponownym uruchomieniu, i nie podsuwa formularza, którego nie obsłuży; że po błędzie wyszarzona karta ma datę i „Budynek mieszkalny jednorodzinny”, a podpowiedź adresata dawnego powiatu nie zostaje w wyszarzonej karcie (wpisany ręcznie adresat zostaje, a bez ukrytego pola — zapisany); że **formularz sprzed aktualizacji** (bez karty) nie robi pustego pisma, przy „Popraw” zostawia pismo i dane karty, a po błędzie pokazuje kartę z wartościami startowymi — pusta karta z nowego formularza robi pismo jak dotąd; że PDF pisma powstaje **z podglądu o treści obecnego pisma** (podgląd sprzed poprawki z nowszą datą nie idzie do urzędu, starsze pismo przywrócone na miejsce dostaje swój PDF, pismo zmienione w trakcie konwersji — w tle albo przy „Złóż PDF”, także tuż po eksporcie, zanim podgląd dostał odcisk — nie dostaje PDF-a z odciskiem dawnej treści), a „Popraw” bez zmiany w piśmie nie unieważnia jego PDF-a; że **„Złóż PDF” nie czeka na wsad podglądów stojący na pliku brata** (gdy tego pliku nie ma wśród wybranych kafelków), sam robi pismo pod blokadą podglądów i skleja te bajty podglądu, które sprawdził — także gdy wsad podmieni plik zaraz potem; że plik brata nazwany jak pismo (`oswiadczenie_PINB.doc`) nie podmienia podglądu pisma, także we wsadzie LibreOffice'a; że skreśla się tylko niewybrana możliwość (bez wyboru — nic), zmiana rodzaju pracy sprząta pismo i jego PDF, ale nie dane karty — a PDF tylko taki, jaki zapisał program: **skan i kopia podpisana w czytniku zostają**, nie nadpisuje ich też „Złóż PDF” po poprawce pisma, a strona operatu mówi, że zostały (tak samo PDF otwarty w czytniku) — a formatkę i wypełnione pismo Word otworzy (pełna kolejność właściwości OOXML); że **kopia pisma nazwana tak, jak radzi program, nie wchodzi do operatu** (PDF o nazwie zaczynającej się od nazwy pisma nie jest kafelkiem i wymienia go ramka „Poza operatem”, z linkiem, a dawne pismo Worda zostaje kafelkiem), skan pod nazwą PDF-a programu nie robi się nieaktualny od „Popraw” spoza pisma (a skan dawnej treści zapisany po poprawce nie uchodzi za aktualny), a cudzego PDF-a „Złóż PDF” nie nadpisuje także wtedy, gdy pojawi się w trakcie składania albo nie da się go przeczytać, i mówi o nim, zanim zacznie czekać na podglądy; że dwa „Złóż PDF” naraz i zaglądanie w trakcie podmiany nie robią z PDF-a programu cudzego; że PDF pisma **zapisany z Worda albo LibreOffice'a** po poprawce pisma jest aktualny, dopóki pismo znów się nie zmieni, a **pismo bez zmian w treści nie zapisuje się od nowa** — skan i PDF z Worda bez wpisu nie starzeją się od „Popraw” spoza pisma, a pismo otwarte w Wordzie takiego „Popraw” nie blokuje; że dawna kopia z odciskiem odłożona pod nazwę PDF-a pisma nie uchodzi za aktualną, a rada o nazwie kopii wskazuje **wolną** nazwę; że „Złóż PDF” w trakcie zmiany rodzaju pracy nie zostawia PDF-a pisma bez pisma, a kopia nazwana jak radzi program nie staje się kafelkiem, gdy pisma już nie ma; że ramka nie obiecuje nowego PDF-a w miejsce nieczytelnego, przy samych kopiach nie mówi o pismach, a PDF programu bez pisma nie jest „Twoją kopią”; że zepsuty wpis `osobne_pdf` niczego nie wywraca, a zmiana numeru operatu nie robi z PDF-a programu cudzego; że **dawny PDF z Worda nie staje się aktualny** od podpisu w czytniku (przyrostowego i przepisującego cały plik), kopii bez dat ani zegara laptopa — także wydruk do PDF-a i PDFMaker — świeży jest aktualny, a aktualny zostaje aktualny, gdy treść pisma wraca; że dawny skan odłożony z powrotem nie bierze odcisku nowego PDF-a programu — także trzymany przedtem jako kopia pisma — nowy skan bez daty utworzenia nie bierze oceny dawnego, pismo poprawione wprost w Wordzie postarza dawny eksport także bez „Złóż PDF” pomiędzy, a po podpisie, kopii bez dat i pendrivie FAT32 przez zmianę czasu zostaje on dawny (obie daty PDF-a: data utworzenia z metadanych, w każdym zapisie strefy, co do sekundy, i data pliku; zegar skanera i data spoza lat 2000–jutro się nie liczą) — także wydruk z Worda podpisany w czytniku, który podmienia producenta — PDF zapisywany w chwili „Złóż PDF” nie dostaje oceny urwanego pliku, dziwna data utworzenia (bajty, liczba, 20 tysięcy cyfr) i coś, co się tylko nazywa jak kopia pisma (katalog, zdjęcie, urwany PDF), niczego nie wywracają, a samo oglądanie strony niczego nie zapisuje; że „Złóż PDF” w trakcie zmiany rodzaju pracy nie uruchamia Worda dla skasowanego pisma, nie czeka dla niego na podglądy i nie obiecuje jego PDF-a (także gdy pod jego nazwą leży skan brata albo plik nie do odczytu), a podgląd czytany w tej chwili nie wywraca „Popraw”; że PDF dla karty nie zostaje w pamięci przeglądarki, a nieczytelny daje polską stronę zamiast zerwanego połączenia i nie jest w ramce ani „Twoją kopią”, ani PDF-em programu |
| `test_inspektoraty.py` | że każdy powiat dostaje swój inspektorat (także wspólne i pary miasto/powiat), poprawki rejestru działają tylko na znany błąd, urzędy o **tej samej nazwie** (Płock, Ostrołęka), urząd z innego województwa i urząd błędnie nazwany w Katalogu nie zabierają sobie powiatów — także po zmianie nazwy jednego z nich, lista z programu wchodzi do bazy przy starcie (a zepsuty plik nie rusza ani bazy, ani startu), **nieudane, przerwane albo urwane odświeżanie zostawia starą listę** — tak samo lista, która zabiera powiatowi adres albo urząd, **daje mu dwa urzędy** (skrypt budujący listę takiej nie zapisze) albo **gubi powiat w ogóle** — poprawiona lista z programu dochodzi mimo pobranej z tego samego dnia (także pobranej przez stary proces po aktualizacji), sprawdzanie pary w krokach 2–4 łączenia ma test na każdy krok, „Przerwij” zatrzymuje pobieranie od razu, a dołączona lista ma wszystkie 380 powiatów z adresami |

Testy stabilności formatek **pomijają się bez czcionki Calibri/Carlito**
(`sudo apt install fonts-crosextra-carlito`), bo bez niej `ujednolic_wyglad.py` w ogóle
odmawia pracy. W CI czcionka jest instalowana, więc tam ten strażnik zawsze działa.

Testy chodzą w GitHub Actions przy każdym pushu na `main` — [.github/workflows/testy.yml](.github/workflows/testy.yml).
**Zerknij na wynik, zanim podbijesz `WERSJA`**: u brata aktualizacja instaluje się sama
przy starcie, więc czerwony test po wydaniu jest już tylko raportem ze szkody.

### Testy ścieżki wordowej — `tests/test_word.py`

Napisane i przechodzące na Windows 11 + Office 16.0 (Python 3.14, 01.08.2026).
**Nie da się ich sprawdzić na Linuksie ani w CI** — na runnerze nie ma Worda, więc
`.github/workflows/testy.yml` pomija je przez `-m "not konwerter and not word"`.
Uruchamiasz je ręcznie przed każdym wydaniem dotykającym `app/pdf.py`:

```bat
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\pytest -m word -v
```

Przed pierwszym uruchomieniem **otwórz Worda ręcznie i zamknij** — świeża instalacja Office
potrafi pokazać okno aktywacji albo pytanie o domyślny format, a wtedy konwersja wisi,
zamiast paść. To samo dotyczy komputera brata.

| Test | Czego pilnuje |
| --- | --- |
| `test_konwersja_pojedyncza` | PDF ma treść dokumentu i **nie zostaje plik `*.czesciowy`** |
| `test_nie_zostaje_wiszacy_word` | liczba procesów `WINWORD.EXE` nie rośnie — bez `Quit()` w `finally` mnożą się w tle |
| `test_konwersja_z_watku_roboczego` | konwersja z puli wątków; to jest **powód, dla którego nie ma docx2pdf** |
| `test_dwie_konwersje_naraz` | `_BLOKADA_KONWERSJI`; żaden PDF nie jest urwany |
| `test_wsad_uruchamia_worda_tylko_raz` | że Word startuje **raz** na komplet dokumentów. Liczymy uruchomienia (`DispatchEx`), nie czas: pierwsza wersja porównywała czasy i raz na jakiś czas czerwieniała bez regresji — przy rozgrzanym Wordzie i obciążonej maszynie wyszło 13,95 s wobec 16,97 s, tuż przy progu. Zysk jest realny (zmierzone przy czterech dokumentach: **26,5 s → 4,2 s**, na LibreOfficie 3,55 s → 1,17 s), ale zegar zależy od tego, co akurat robi komputer, a liczba startów wyłącznie od naszego kodu. Sprawdzone, że licznik ma zęby: wsadem 1 start, po kolei 4 |
| `test_zakladki_z_naglowkow` | `CreateBookmarks` — brak zauważy dopiero ktoś otwierający operat w czytniku |
| `test_awaria_worda_*` | zejście na LibreOffice, a bez niego polski komunikat o oknie dialogowym |
| `test_trasa_scal_prawdziwym_wordem` | cała ścieżka przez HTTP: operat → `POST /scal` → PDF o nazwie numeru roboty |

Dwie rzeczy, które wyglądają na awarię, a nią nie są:

1. **`Windows fatal exception: code 0x800706be`** wypisywane przy każdej konwersji.
   To `RPC_S_CALL_FAILED` — pierwszorzutowy wyjątek SEH przy zwalnianiu wskaźnika COM
   po `Quit()`, czyli po zniknięciu procesu Worda (`app/pdf.py`, `word = None`).
   Przechwytuje go pywin32, PDF powstaje, proces kończy się zerem. Widać go tylko
   dlatego, że pytest włącza `faulthandler`; aplikacja go nie włącza, więc brat tego
   nie zobaczy. **Nie wyciszaj tego** — prawdziwa awaria to niezerowy kod wyjścia
   albo czerwona asercja, a `faulthandler` jest tu wart więcej niż cisza.
2. Testu nie puszczaj równolegle (`-n auto`) — Word to jedna aplikacja na komputerze,
   równoległość testowałaby wtedy samą siebie, a nie kod.

Gdy test padnie w połowie, **zajrzyj do Menedżera zadań** i ubij zostawionego
`WINWORD.EXE`, zanim uruchomisz kolejny — inaczej następne testy kłamią.
Diagnostyka: `narzedzia\diagnostyka.bat` ustawia `GENERATOR_DIAGNOSTYKA=1`, wtedy
`pdf.slad()` wypisuje każdy krok konwersji.

Czego test nie zastąpi, a trzeba zrobić okiem: **obejrzeć złożony PDF** po konwersji Wordem
i porównać z tym z LibreOffice'a. Wszystkie usterki formatek z lipca (podpis zjeżdżający
w lewo, dokument puchnący na drugą stronę, stopka kończąca się w dwóch trzecich szerokości)
widać było dopiero na obrazku, a nie w liczbach.

## Co dalej — kolejka

1. **Dokładanie kolejnej formatki** (przepis, bo to się będzie powtarzać): wrzuć `.docx`
   do `szablony/` pod nazwą `<coś>_wzor.docx`, sprawdź, czy brat wstawił tagi `{{ }}`,
   i puść `ujednolic_wyglad.py`, a potem `popraw_szablon.py`. Checkbox w formularzu
   pojawi się sam. Obowiązkowo **obejrzyj złożony PDF**, a nie same liczby — wszystkie
   usterki tej serii (podpis zjeżdżający w lewo, dokument puchnący na drugą stronę,
   stopka kończąca się w dwóch trzecich szerokości) widać było dopiero na obrazku.
   Orientacja nie wymaga niczego dodatkowego: szerokości liczą się z rozmiaru
   strony danego pliku. `utworz_wzory_wykazow.py` zostaje jako generator szkieletu.
2. ~~Wczytywanie wykazu współrzędnych z pliku~~ — **odpada** (ustalone z bratem 02.08.2026).
   Wykaz robi w C-Geo, generuje z niego PDF i dokłada go do operatu jak każdy inny
   załącznik. Program nie ma po co znać formatu C-Geo, a pole tabelaryczne w formularzu
   zostaje dla przypadków, w których wpisuje kilka punktów z ręki.
2a. ~~Sprawdzanie numeru działki przez ULDK~~ — **zrobione** 02.08.2026, opis niżej.
3. ~~Paczka `.exe` dla Windowsa~~ — **odpuszczone** (decyzja z 02.08.2026). Instalacja
   przez `start.bat` działa i sama się aktualizuje, więc pakowanie w `.exe` rozwiązywałoby
   problem, którego nie ma, a dokładało ostrzeżenia SmartScreen i osobną ścieżkę budowania.
   **Python zostaje wymaganiem wstępnym.** Obsługa `sys.frozen` w `app/config.py` zostaje —
   nie przeszkadza, a gdyby temat wrócił, to gotowy punkt zaczepienia (pamiętaj wtedy
   o `--hidden-import win32com.client` i `--hidden-import pythoncom`, bez nich konwersja
   PDF w `.exe` nie ruszy).
4. Kolejne typy dokumentów (protokół, szkic, sprawozdanie) — każdy to nowy plik w `szablony/`.
5. Pokrycie testami tego, czego dziś nie ruszają. ~~Sieć do GUS-u i ULDK~~ oraz
   ~~renderowanie miniatur~~ — **zrobione** 10.08.2026 (`test_teryt.py`,
   `test_miniatury.py`; odpowiedzi GUS-u i ULDK podstawiane, pdfium sprawdzany atrapą
   dokumentu). Zostaje: Word przez COM (ma testy, ale chodzą tylko na Windowsie
   — patrz `test_word.py`) i układanie kolejności myszą w przeglądarce, bo to jedyna
   rzecz w programie, której nie da się dotknąć inaczej niż przeglądarką.

## Pytania otwarte do brata

- Które dokumenty poza operatem technicznym są mu potrzebne?
- Czy numeracja operatów ma być ciągła w roku, czy per rodzaj roboty?

Odpowiedziane:

- ~~Skąd bierze wykaz współrzędnych?~~ — z C-Geo, ale **jako gotowy PDF**, który dokłada
  do operatu jak każdy załącznik (02.08.2026). Parsera formatów geodezyjnych nie robimy.
- ~~Ma Microsoft Worda?~~ — tak, Office 16.0; ścieżka przez COM jest sprawdzona.
