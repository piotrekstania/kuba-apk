"""Układ strony w prawdziwej przeglądarce — to, czego nie widać w samym HTML-u.

Testy tras sprawdzają, co serwer wysyła, ale nie to, jak przeglądarka to rozłoży.
Tu stronę z serwera testowego zapisujemy do pliku razem z prawdziwym arkuszem stylów
i mierzymy w Chrome (albo Chromium/Edge) bez okna: skrypt na stronie zapisuje wymiary
w atrybucie, a `--dump-dom` oddaje nam gotowe drzewo. Bez przeglądarki test się
pomija — na runnerze CI Chrome jest, więc tam zawsze pilnuje.
"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
from datetime import date

import pytest

from app import db
from app.config import WEB
from test_trasy import FORMULARZ, _dodaj_operat, _prawdziwy_pdf   # tests/ nie jest pakietem

KANDYDACI = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
             "microsoft-edge", "msedge", "chrome")


def _przegladarka() -> str | None:
    for nazwa in KANDYDACI:
        sciezka = shutil.which(nazwa)
        # Chromium ze Snapa ma własny, odizolowany /tmp (jak LibreOffice — pułapka 3):
        # strony zapisanej w `tmp_path` w ogóle nie widzi i test padałby na „nic nie
        # zmierzyła”, zamiast się pominąć
        if sciezka and "/snap/" not in sciezka and not os.path.realpath(sciezka).endswith("/snap"):
            return sciezka
    # Na Windowsie ani Chrome, ani Edge nie leżą w PATH — bez tego cały plik pomijał się
    # po cichu na maszynie, na której program naprawdę chodzi (a `-q` powodu nie pokazuje)
    for zmienna, podkatalog in (("ProgramFiles", r"Google\Chrome\Application\chrome.exe"),
                                ("ProgramFiles(x86)", r"Google\Chrome\Application\chrome.exe"),
                                ("LocalAppData", r"Google\Chrome\Application\chrome.exe"),
                                ("ProgramFiles(x86)", r"Microsoft\Edge\Application\msedge.exe"),
                                ("ProgramFiles", r"Microsoft\Edge\Application\msedge.exe")):
        katalog = os.environ.get(zmienna)
        if katalog and os.path.isfile(os.path.join(katalog, podkatalog)):
            return os.path.join(katalog, podkatalog)
    return None


pytestmark = [pytest.mark.przegladarka,
              pytest.mark.skipif(_przegladarka() is None, reason="brak Chrome/Chromium")]

POMIAR = """<script>
window.addEventListener('load', () => {
  const wynik = (() => { %s })();
  document.documentElement.setAttribute('data-pomiar', JSON.stringify(wynik));
});
</script>"""


def _zmierz(tmp_path, strona: str, skrypt: str, szerokosc: int = 1280):
    """Rozkłada stronę w przeglądarce i oddaje to, co zwrócił `skrypt` (ciało funkcji JS)."""
    statyczne = (WEB / "static").as_uri()
    # /static/... na pliki z dysku; miniatury wyłączone — podgląd ma stałą wysokość,
    # więc brak obrazka niczego w pomiarze nie zmienia
    strona = re.sub(r'(href|src)="/static/([^"?]*)(\?[^"]*)?"',
                    lambda m: f'{m.group(1)}="{statyczne}/{m.group(2)}"', strona)
    strona = re.sub(r'src="/miniatura/[^"]*"', 'src=""', strona)
    plik = tmp_path / f"strona-{szerokosc}.html"
    plik.write_text(strona.replace("</body>", POMIAR % skrypt + "</body>"), encoding="utf-8")
    wynik = subprocess.run(
        [_przegladarka(), "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run",
         f"--user-data-dir={tmp_path / 'profil'}", "--allow-file-access-from-files",
         "--hide-scrollbars", f"--window-size={szerokosc},1600", "--virtual-time-budget=5000",
         "--dump-dom", plik.as_uri()],
        # Chrome pisze drzewo w UTF-8, a `text=True` bez kodowania dekoduje stroną kodową
        # systemu — na polskim Windowsie cp1250, i „Otwórz” wracało jako „OtwĂłrz”
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    znalezione = re.search(r'data-pomiar="([^"]*)"', wynik.stdout)
    assert znalezione, f"przeglądarka nic nie zmierzyła: {wynik.stderr[-800:]}"
    return json.loads(html.unescape(znalezione.group(1)))


KAFELKI = """
  return [...document.querySelectorAll('.kafelek')].map(el => {
    const r = el.getBoundingClientRect();
    const nazwa = el.querySelector('.kafelek-nazwa');
    return {nazwa: el.dataset.nazwa, gora: Math.round(r.top), wysokosc: Math.round(r.height),
            przyciski: Math.round(el.querySelector('.kafelek-akcje').getBoundingClientRect().top - r.top),
            napis: Math.round(nazwa.getBoundingClientRect().height),
            linijka: parseFloat(getComputedStyle(nazwa).lineHeight),
            przyciety: nazwa.scrollHeight > nazwa.clientHeight + 1};
  });
"""


@pytest.mark.parametrize("szerokosc", [1280, 760])
def test_kafelki_maja_rowna_wysokosc_niezaleznie_od_dlugosci_nazwy(klient, tmp_path, szerokosc):
    """Kafelek z długą nazwą pliku był wyższy od sąsiadów, a przyciski obrotu skakały
    z kafelka na kafelek — brat zgłosił to przy składaniu operatu. Nazwa zajmuje teraz
    zawsze dwie linijki (dłuższa kończy się wielokropkiem, pełna jest w dymku), więc
    wszystkie kafelki mają tę samą wysokość, a przyciski stoją w jednej linii.

    Kafelków jest tyle, żeby wyszły co najmniej dwa rzędy: w jednym rzędzie siatka
    i tak wyrównuje wysokości, więc test nie odróżniłby przyciętej nazwy od nieprzyciętej
    — dlatego pytamy też wprost o wysokość samego napisu."""
    _dodaj_operat(klient)
    klient.post("/generuj/spis_tresci_wzor", data=FORMULARZ, follow_redirects=False)
    wpis = db.dokumenty()[0]
    katalog = klient.srodowisko.wyniki / wpis["katalog"]
    # pliki dokładane przez brata Eksploratorem — nazwy bywają krótkie i bardzo długie
    for nazwa in ("a.pdf", "mapa.pdf", "szkic.pdf", "zdjecia.pdf", "wypis.pdf",
                  "Mapa porownania z terenem - skan z 2026-09-01 po poprawkach w osrodku.pdf",
                  "wykaz_wspolrzednych_punktow_szczegolow_terenowych_eksport_z_C-Geo.pdf"):
        _prawdziwy_pdf(katalog / nazwa)

    kafelki = _zmierz(tmp_path, klient.get(f"/scal/{wpis['katalog']}").text, KAFELKI, szerokosc)

    assert len(kafelki) == 8, kafelki
    assert len({k["gora"] for k in kafelki}) >= 2, f"wszystkie kafelki w jednym rzędzie: {kafelki}"
    assert len({k["wysokosc"] for k in kafelki}) == 1, f"kafelki różnej wysokości: {kafelki}"
    assert len({k["przyciski"] for k in kafelki}) == 1, \
        f"przyciski obrotu nie stoją w jednej linii: {kafelki}"
    assert len({k["napis"] for k in kafelki}) == 1, f"nazwy różnej wysokości: {kafelki}"
    assert all(k["napis"] <= 2 * k["linijka"] + 1 for k in kafelki), \
        f"nazwa zajmuje więcej niż dwie linijki: {kafelki}"
    assert any(k["przyciety"] for k in kafelki), "długa nazwa miała się skończyć wielokropkiem"


LISTA = """
  const tabela = document.querySelector('table.lista.operaty').getBoundingClientRect();
  const przycisk = document.querySelector('.naglowek-listy .glowny').getBoundingClientRect();
  const strona = document.documentElement;
  const grupa = [...document.querySelectorAll('.akcje .grupa .wtorny')].map(el => {
    const styl = getComputedStyle(el);
    return {gora: Math.round(el.getBoundingClientRect().top),
            lewy: styl.borderTopLeftRadius, prawy: styl.borderTopRightRadius};
  });
  return {tabela: Math.round(tabela.right), przycisk: Math.round(przycisk.right),
          przewijanie: strona.scrollWidth - strona.clientWidth, grupa};
"""


@pytest.mark.parametrize("szerokosc, grupa_w_calosci", [(1280, True), (900, True), (700, False)])
def test_lista_operatow_nie_wystaje_poza_strone(klient, tmp_path, szerokosc, grupa_w_calosci):
    """Lista operatów kończy się tam, gdzie przycisk „Nowy operat” — to jedna prawa
    krawędź strony. Przy nowym, luźniejszym wyglądzie długi numer roboty wypychał
    tabelę za tę krawędź, a w oknie na pół ekranu cała strona główna dostawała
    poziomy pasek przewijania. Stary wygląd mieścił się w 900 px — nowy też ma,
    a w jeszcze węższym oknie przyciski schodzą niżej, zamiast przewijać stronę."""
    _dodaj_operat(klient)
    klient.post("/generuj/spis_tresci_wzor",
                data={**FORMULARZ, "pole__nr_roboty": "GK.6640.1.1234.2026"},
                follow_redirects=False)

    wymiary = _zmierz(tmp_path, klient.get("/").text, LISTA, szerokosc)

    assert wymiary["przewijanie"] == 0, f"strona przewija się w bok: {wymiary}"
    assert wymiary["tabela"] <= wymiary["przycisk"], f"lista wystaje za przycisk: {wymiary}"
    # „Otwórz katalog | Popraw | Powiel” to jeden kształt — w wąskim oknie schodzi
    # do drugiej linijki w całości, a nie rozpada się w połowie
    grupa = wymiary["grupa"]
    assert len(grupa) == 3, grupa
    assert [(g["lewy"], g["prawy"]) for g in grupa] == \
        [("18px", "6px"), ("6px", "6px"), ("6px", "18px")], grupa    # pół wysokości, nie 999 px
    if grupa_w_calosci:
        assert len({g["gora"] for g in grupa}) == 1, f"grupa przycisków rozpadła się: {grupa}"


PROBKI = """
  return [...document.querySelectorAll('.motyw-probka')].map(el => {
    const r = el.getBoundingClientRect();
    const nazwa = el.querySelector('.motyw-nazwa');
    const srodek = [...el.querySelectorAll('*')].every(d => {
      const w = d.getBoundingClientRect();
      return w.left >= r.left - 1 && w.right <= r.right + 1;
    });
    return {klasa: el.className, gora: Math.round(r.top), miesci: srodek,
            napis: nazwa.scrollWidth <= nazwa.clientWidth + 1};
  });
"""


@pytest.mark.parametrize("szerokosc", [1280, 900, 600, 380])
def test_probki_koloru_mieszcza_sie_w_swoich_kartach(klient, tmp_path, szerokosc):
    """Sześć próbek w rzędzie ściskało w oknie na pół ekranu „Pomarańczowy” pod
    sąsiednią próbkę, a pasek próbki wystawał poza kartę. Węższe okno ma dostać
    mniej próbek w rzędzie, a każda ma się zmieścić w całości."""
    probki = _zmierz(tmp_path, klient.get("/ustawienia").text, PROBKI, szerokosc)

    assert len(probki) == 6
    assert all(p["miesci"] and p["napis"] for p in probki), f"coś wystaje z próbki: {probki}"


PODWOJNE = """
  const formularz = document.querySelector('form[action^="/generuj/"]');
  // zdarzenie z ręki uruchamia skrypty strony, ale niczego nie wysyła — i o to chodzi
  const wyslij = () => {
    const zdarzenie = new Event('submit', {cancelable: true});
    formularz.dispatchEvent(zdarzenie);
    return zdarzenie.defaultPrevented;
  };
  const pierwsze = wyslij();
  const drugie = wyslij();
  window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}));
  return {pierwsze, drugie, po_powrocie: wyslij()};
"""


def test_drugie_klikniecie_zapisz_nie_wysyla_formularza_drugi_raz(klient, tmp_path):
    """Podwójne kliknięcie „Zapisz” (w Chrome 120–250 ms między kliknięciami) wysyłało
    formularz dwa razy i zakładało dwa operaty z tymi samymi danymi. Drugie wysłanie
    jest odrzucane — ale po powrocie przyciskiem „wstecz” formularz znów ma działać."""
    _dodaj_operat(klient)

    wynik = _zmierz(tmp_path, klient.get("/nowy/spis_tresci_wzor").text, PODWOJNE)

    assert wynik == {"pierwsze": False, "drugie": True, "po_powrocie": False}


KSZTALTY_GRUP = """
  return [...document.querySelectorAll('.akcje .grupa')].map(grupa =>
    [...grupa.querySelectorAll('.wtorny')].map(el => {
      const styl = getComputedStyle(el);
      return [el.textContent.trim(), styl.borderTopLeftRadius, styl.borderTopRightRadius];
    }));
"""


def test_ksztalt_grupy_przyciskow_zgadza_sie_w_kazdym_wierszu(klient, tmp_path):
    """Grupa „Otwórz katalog | Popraw | Powiel” nie w każdym wierszu jest pełna: operat
    w archiwum nie ma czego otwierać, a operat spoza historii ma tylko „Otwórz katalog”.
    Zaokrąglenia liczą się po tym, co w grupie naprawdę stoi — skrajne przyciski mają
    koniec pastylki, a jedyny jest całą pastylką."""
    import shutil

    _dodaj_operat(klient)
    klient.post("/generuj/spis_tresci_wzor", data=FORMULARZ, follow_redirects=False)
    klient.post("/generuj/spis_tresci_wzor", data={**FORMULARZ, "pole__nr_roboty": "GK.2.2026"},
                follow_redirects=False)
    archiwalny = next(w for w in db.dokumenty() if w["tytul"] == "GK.2.2026")
    shutil.rmtree(klient.srodowisko.wyniki / archiwalny["katalog"])      # „do archiwum”
    spoza = klient.srodowisko.wyniki / "777.2026"
    spoza.mkdir()
    (spoza / "operat.json").write_text(
        json.dumps({"nr_operatu": "777/2026", "nr_roboty": "G.99.2026",
                    "utworzono": "2026-07-20T08:00:00", "dane": {}}), encoding="utf-8")

    grupy = _zmierz(tmp_path, klient.get("/").text, KSZTALTY_GRUP)

    # koniec pastylki to pół wysokości przycisku (36 px), a nie 999 px — patrz
    # `test_rogi_nie_ostrzeja_w_trakcie_zmiany_ksztaltu`
    pelna = [["Otwórz katalog", "18px", "6px"], ["Popraw", "6px", "6px"],
             ["Powiel", "6px", "18px"]]
    bez_katalogu = [["Popraw", "18px", "6px"], ["Powiel", "6px", "18px"]]
    sam_katalog = [["Otwórz katalog", "18px", "18px"]]
    assert sorted(grupy, key=len) == [sam_katalog, bez_katalogu, pelna], grupy


WYSOKI_NUMER = """
  const formularz = document.querySelector('form[action^="/generuj/"]');
  const pole = document.getElementById('p_nr_operatu');
  const pytania = [];
  window.confirm = tekst => { pytania.push(tekst); return false; };     // brat klika „Anuluj”
  const wyslij = () => {
    const zdarzenie = new Event('submit', {cancelable: true});
    formularz.dispatchEvent(zdarzenie);
    return zdarzenie.defaultPrevented;
  };
  const rok = new Date().getFullYear();
  pole.value = '0122/' + rok;                     // literówka zamiast 012
  const wysoki = wyslij();
  pole.value = '005/' + rok;                      // numer z ręki niedaleko kolejnego
  const niedaleki = wyslij();
  return {wysoki, niedaleki, pytan: pytania.length, kolejny: pole.dataset.kolejny,
          tresc: pytania[0] || ''};
"""


def test_numer_z_reki_duzo_wyzszy_od_kolejnego_wymaga_potwierdzenia(klient, tmp_path):
    """Licznik idzie od najwyższego znanego numeru, więc literówka „0122” zamiast „012”
    przesunęłaby numerację na resztę roku. Przy dużym skoku formularz pyta; odmowa nie
    wysyła formularza, ale też go nie blokuje (blokada podwójnego „Zapisz” nie może
    uznać, że poszedł), a numer niedaleko kolejnego przechodzi bez pytania."""
    _dodaj_operat(klient)

    wynik = _zmierz(tmp_path, klient.get("/nowy/spis_tresci_wzor").text, WYSOKI_NUMER)

    assert wynik["kolejny"] == f"001/{date.today().year}"
    assert wynik["wysoki"] is True and wynik["pytan"] == 1 and "0122/" in wynik["tresc"]
    assert wynik["niedaleki"] is False, "odmowa zablokowała formularz na dobre"


DWA_KLIKNIECIA = """
  const formularz = document.querySelector('form[action^="/generuj/"]');
  const pole = document.getElementById('p_nr_operatu');
  const pytania = [], odpowiedzi = [true, false];    // „OK”, a przy drugim pytaniu „Anuluj”
  window.confirm = tekst => { pytania.push(tekst); return odpowiedzi.shift(); };
  const wyslij = () => {
    const zdarzenie = new Event('submit', {cancelable: true});
    formularz.dispatchEvent(zdarzenie);
    return zdarzenie.defaultPrevented;
  };
  pole.value = '0122/' + new Date().getFullYear();
  const pierwsze = wyslij();                         // potwierdzone, idzie do serwera
  const drugie = wyslij();                           // drugie kliknięcie w trakcie ładowania
  return {pierwsze, drugie, pytan: pytania.length};
"""


def test_drugie_klikniecie_w_trakcie_wysylki_nie_pyta_drugi_raz(klient, tmp_path):
    """Pytanie o wysoki numer stoi przed blokadą podwójnego „Zapisz”, więc pytało przy
    każdym kliknięciu — także wtedy, gdy zatwierdzony formularz był już w drodze.
    „Anuluj” przy drugim pytaniu niczego wtedy nie anulował: operat zapisywał się
    z numerem, z którego brat właśnie zrezygnował."""
    _dodaj_operat(klient)

    wynik = _zmierz(tmp_path, klient.get("/nowy/spis_tresci_wzor").text, DWA_KLIKNIECIA)

    assert wynik["pierwsze"] is False, "potwierdzony formularz nie poszedł"
    assert wynik["drugie"] is True, "drugie kliknięcie wysłało formularz drugi raz"
    assert wynik["pytan"] == 1, "pytanie wróciło przy formularzu, który już poszedł"


NIEZMIENIONY_NUMER = """
  const formularz = document.querySelector('form[action^="/generuj/"]');
  const pole = document.getElementById('p_nr_operatu');
  const pytania = [];
  window.confirm = tekst => { pytania.push(tekst); return false; };
  // wysłany formularz w prawdziwej przeglądarce przechodzi na następną stronę; tu wraca
  // do życia tak jak po „wstecz” — inaczej blokada podwójnego „Zapisz” słusznie uznaje,
  // że już poszedł, i o nic nie pyta
  const odNowa = () => window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}));
  formularz.dispatchEvent(new Event('submit', {cancelable: true}));   // bez zmian w polu
  const bezZmian = pytania.length;
  odNowa();
  pole.value = '0195/' + (new Date().getFullYear() - 1);                // zmieniony, zeszły rok
  formularz.dispatchEvent(new Event('submit', {cancelable: true}));
  const zeszlyRok = pytania.length;
  odNowa();
  pole.value = '0122/' + new Date().getFullYear();
  formularz.dispatchEvent(new Event('submit', {cancelable: true}));
  return {bezZmian, zeszlyRok, poZmianie: pytania.length, wartosc: pole.defaultValue};
"""


def test_pytanie_o_wysoki_numer_nie_dotyczy_zeszlego_roku_ani_niezmienionego_pola(klient,
                                                                                 tmp_path):
    """Poprawka operatu z ręcznym numerem z zeszłego roku pytała przy każdym zapisie
    i twierdziła, że „następne operaty będą numerowane dalej od niego” — nieprawda,
    licznik liczy w bieżącym roku. Niezmienione pole nie pyta w ogóle."""
    from app import db

    _dodaj_operat(klient)
    rok = date.today().year
    klient.post("/generuj/spis_tresci_wzor", follow_redirects=False,
                data={**FORMULARZ, "pole__nr_operatu": f"090/{rok - 1}"})
    wpis = db.dokumenty()[0]

    wynik = _zmierz(tmp_path, klient.get(f"/nowy/spis_tresci_wzor?edytuj={wpis['id']}").text,
                    NIEZMIENIONY_NUMER)

    assert wynik["wartosc"] == f"090/{rok - 1}"
    assert (wynik["bezZmian"], wynik["zeszlyRok"], wynik["poZmianie"]) == (0, 0, 1)


ROGI = """
  // Promienie tak, jak rysuje je przeglądarka: gdy suma promieni na boku przekracza jego
  // długość, wszystkie cztery są skalowane w dół tym samym współczynnikiem (CSS Backgrounds,
  // „overlapping curves”). `getComputedStyle` pokazuje wartości sprzed skalowania.
  const KLUCZE = ['borderTopLeftRadius', 'borderTopRightRadius',
                  'borderBottomRightRadius', 'borderBottomLeftRadius'];
  const rysowane = el => {
    const styl = getComputedStyle(el), prostokat = el.getBoundingClientRect();
    const [lg, pg, pd, ld] = KLUCZE.map(k => parseFloat(styl[k]));
    const f = Math.min(1, prostokat.height / (lg + ld || 1), prostokat.height / (pg + pd || 1),
                       prostokat.width / (lg + pg || 1), prostokat.width / (ld + pd || 1));
    return {lg: lg * f, pg: pg * f, pd: pd * f, ld: ld * f, h: prostokat.height};
  };
  const najmniejszy = el => { const r = rysowane(el); return Math.min(r.lg, r.pg, r.pd, r.ld); };
  const nazwa = el => `${el.tagName.toLowerCase()}.${[...el.classList].join('.')} „${
    el.textContent.trim().slice(0, 20)}”`;

  // Pastylka w spoczynku: rogi co najmniej na pół wysokości (grupa — tylko rogi zewnętrzne,
  // a wewnętrzne lekko zaokrąglone, nie ostre).
  const pastylki = [];
  const pastylka = (el, rogi) => rogi.every(k => rysowane(el)[k] >= rysowane(el).h / 2 - 0.5);
  // w menu tylko pozycje główne — linki z rozwijanej „Pomocy” mają celowo 16 px
  document.querySelectorAll('.konwerter, nav > a, nav > .rozwijane > summary, '
                            + '.akcje .glowny, .akcje .niebezpieczny, '
                            + '.kafelki + .pasek .wtorny, .szczyt .glowny, .szczyt .wtorny, '
                            + '.pasek.do-prawej .glowny, .pasek.do-prawej .wtorny').forEach(el => {
    if (el.getClientRects().length) pastylki.push([nazwa(el), pastylka(el, ['lg', 'pg', 'pd', 'ld'])]);
  });
  document.querySelectorAll('.akcje .grupa, .kafelek-akcje').forEach(grupa => {
    const przyciski = [...grupa.querySelectorAll('.wtorny, button')];
    if (przyciski.length < 2) return;
    const [pierwszy, ostatni] = [przyciski[0], przyciski[przyciski.length - 1]];
    pastylki.push([nazwa(pierwszy), pastylka(pierwszy, ['lg', 'ld'])
                   && rysowane(pierwszy).pg >= 4 && rysowane(pierwszy).pd >= 4]);
    pastylki.push([nazwa(ostatni), pastylka(ostatni, ['pg', 'pd'])
                   && rysowane(ostatni).lg >= 4 && rysowane(ostatni).ld >= 4]);
  });

  // Zmiana kształtu pod kursorem i przy wciśnięciu (do 12 px) — przewijamy animację
  // klatka po klatce i pilnujemy najmniejszego rogu.
  const animacje = [];
  document.querySelectorAll('button, .glowny, .wtorny, nav a, .konwerter').forEach(el => {
    if (!el.getClientRects().length) return;
    if (!getComputedStyle(el).transitionProperty.includes('border-radius')) return;
    const naStart = najmniejszy(el);
    el.style.borderRadius = '12px';
    const przejscia = el.getAnimations();
    przejscia.forEach(a => a.pause());
    const koniec = Math.max(0, ...przejscia.map(a => a.effect.getComputedTiming().endTime));
    let wTrakcie = naStart;
    for (let t = 0; t <= koniec; t += 5) {
      przejscia.forEach(a => { a.currentTime = t; });
      wTrakcie = Math.min(wTrakcie, najmniejszy(el));
    }
    przejscia.forEach(a => a.cancel());
    el.style.borderRadius = '';
    animacje.push([nazwa(el), Math.round(naStart * 10) / 10, Math.round(wTrakcie * 10) / 10,
                   przejscia.length]);
  });
  return {pastylki, animacje};
"""


def test_rogi_nie_ostrzeja_w_trakcie_zmiany_ksztaltu(klient, tmp_path):
    """Pastylka przechodzi pod kursorem (albo przy wciśnięciu) w zaokrąglony prostokąt
    ze sprężystym „przestrzeleniem”. Z promienia 999 px nawet kilka procent przestrzelenia
    to wartość ujemna, którą przeglądarka przycina do zera — rogi robiły się na chwilę
    ostre, zanim się zaokrągliły (brat zauważył to na zielonej plakietce „PDF: …”).
    Pastylka ma więc promień z własnej wysokości, a nie 999 px — w spoczynku wygląda tak
    samo, a w trakcie ruchu żaden róg nie spada poniżej połowy tego, co było i co będzie.
    Przy okazji: z 999 px przeglądarka skalowała w dół **wszystkie** rogi, więc wewnętrzne
    rogi skrajnych przycisków w grupie wychodziły ostre zamiast lekko zaokrąglonych."""
    _dodaj_operat(klient)
    klient.post("/generuj/spis_tresci_wzor", data=FORMULARZ, follow_redirects=False)
    wpis = db.dokumenty()[0]
    _prawdziwy_pdf(klient.srodowisko.wyniki / wpis["katalog"] / "mapa.pdf")

    for adres in ("/", "/nowy/spis_tresci_wzor", f"/dokument/{wpis['id']}",
                  f"/scal/{wpis['katalog']}"):
        wynik = _zmierz(tmp_path, klient.get(adres).text, ROGI)

        assert wynik["animacje"], f"{adres}: nie znaleziono niczego, co zmienia kształt"
        ostre = [a for a in wynik["animacje"] if a[2] < 0.5 * min(a[1], 12)]
        assert not ostre, f"{adres}: rogi ostrzeją w trakcie animacji: {ostre}"
        nie_pastylki = [nazwa for nazwa, jest in wynik["pastylki"] if not jest]
        assert not nie_pastylki, f"{adres}: przestały być pastylkami: {nie_pastylki}"


# --- oświadczenie do PINB: karta włączana rodzajem pracy, adresat z powiatu działki ------

INSPEKTORATY = [
    {"nazwa": "Pszczyna — PINB w Pszczynie", "grupa": "śląskie", "powiaty": "2410",
     "tekst": "Powiatowy Inspektorat Nadzoru Budowlanego w Pszczynie\nul. 3 Maja 10\n"
              "43-200 Pszczyna"},
    {"nazwa": "Tychy — PINB w Tychach", "grupa": "śląskie", "powiaty": "2477",
     "tekst": "Powiatowy Inspektorat Nadzoru Budowlanego w Tychach\nul. Grota-Roweckiego 42\n"
              "43-100 Tychy"},
    {"nazwa": "Bieruń — PINB w Bieruniu", "grupa": "śląskie", "powiaty": "2414",
     "tekst": "Powiatowy Inspektorat Nadzoru Budowlanego w Bieruniu\nul. Przykładowa 1\n"
              "43-150 Bieruń"},
]


def _formatki_pinb(klient, monkeypatch):
    from test_oswiadczenie_pinb import FORMATKI, KORZEN

    from app import main
    for nazwa in FORMATKI:
        shutil.copy(KORZEN / "szablony" / nazwa, klient.srodowisko.szablony / nazwa)
    monkeypatch.setattr(main.inspektoraty, "pozycje", lambda: INSPEKTORATY)


KARTA_PINB = """
  const rodzaj = document.querySelector('select[name="pole__rodzaj_pracy"]');
  const pole = document.getElementById('p_pinb_data');
  const zmien = wartosc => {
    rodzaj.value = wartosc;
    rodzaj.dispatchEvent(new Event('change', {bubbles: true}));
    return pole.disabled;
  };
  return {przed: pole.disabled,
          inwentaryzacja: zmien('Geodezyjna inwentaryzacja powykonawcza obiektów budowlanych'),
          mapa: zmien('Sporządzenie mapy do celów projektowych'),
          zgodnosc: document.querySelector('input[name="pole__pinb_zgodnosc"]:checked').value};
"""


def test_rodzaj_pracy_wlacza_i_wylacza_karte_pinb(klient, tmp_path, monkeypatch):
    """Skrypt formularza dotąd znał tylko pola wyboru jako włączniki; lista wyboru
    (rodzaj pracy) nie włączała niczego i karta zostawała szara na zawsze."""
    _formatki_pinb(klient, monkeypatch)

    wynik = _zmierz(tmp_path, klient.get("/nowy/spis_tresci_wzor").text, KARTA_PINB)

    assert wynik == {"przed": True, "inwentaryzacja": False, "mapa": True,
                     "zgodnosc": "zgodnie"}


ADRESAT_PINB = """
  const adresat = document.getElementById('p_pinb_adresat');
  const lista = document.getElementById('b_pinb_adresat');
  const powiat = document.querySelector('select[data-poziom="powiat"]');
  const naStart = {adresat: adresat.value, lista: lista.value};
  // brat wybiera w „Położeniu” inny powiat (lista powiatów jest tu pusta — bez serwera)
  powiat.disabled = false;
  powiat.add(new Option('pszczyński', '2410', true, true));
  powiat.dispatchEvent(new Event('change', {bubbles: true}));
  return {naStart, poZmianie: adresat.value};
"""


TYCHY, PSZCZYNA, BIERUN = (INSPEKTORATY[1]["tekst"], INSPEKTORATY[0]["tekst"],
                           INSPEKTORATY[2]["tekst"])


@pytest.mark.parametrize("wejscie", ["edytuj", "kopiuj"])
@pytest.mark.parametrize("zapisany, po_zmianie", [
    ("", PSZCZYNA),
    # wstawiony przez program dla powiatu tego operatu — idzie za powiatem, także po
    # „Popraw” i „Powiel”, choć skrypt nie pamięta już, że to on go wstawił
    (TYCHY, PSZCZYNA),
    # inny urząd z listy, wybrany świadomie — zostaje, jak wpisany ręcznie
    (BIERUN, BIERUN),
    ("Inspektorat wpisany ręcznie", "Inspektorat wpisany ręcznie"),
], ids=["puste", "wstawiony_z_listy", "inny_z_listy", "wpisany_recznie"])
def test_adresat_dobiera_sie_z_powiatu_dzialki(klient, tmp_path, monkeypatch, wejscie,
                                               zapisany, po_zmianie):
    """Puste pole adresata wypełnia się inspektoratem z powiatu działki i idzie za
    zmianą powiatu; wpisanego ręcznie nie ruszamy nigdy."""
    from test_oswiadczenie_pinb import _formularz

    _formatki_pinb(klient, monkeypatch)
    # przeglądarka wysyła wielolinijkowe pole z „\r\n”
    klient.post("/generuj/spis_tresci_wzor", follow_redirects=False,
                data=_formularz(pinb_adresat=zapisany.replace("\n", "\r\n")))
    wpis = db.dokumenty()[0]

    wynik = _zmierz(tmp_path, klient.get(f"/nowy/spis_tresci_wzor?{wejscie}={wpis['id']}").text,
                    ADRESAT_PINB)

    na_start = zapisany or TYCHY
    assert wynik == {"naStart": {"adresat": na_start, "lista": TYCHY}, "poZmianie": po_zmianie}


KROKI_PINB = """
  const adresat = document.getElementById('p_pinb_adresat');
  const lista = document.getElementById('b_pinb_adresat');
  const rodzaj = document.querySelector('select[name="pole__rodzaj_pracy"]');
  const powiat = document.querySelector('select[data-poziom="powiat"]');
  const stan = () => ({adresat: adresat.value, lista: lista.value});
  const ustawRodzaj = wartosc => {
    rodzaj.value = wartosc;
    rodzaj.dispatchEvent(new Event('change', {bubbles: true}));
  };
  const ustawPowiat = (nazwa, kod) => {   // lista powiatów jest tu pusta — bez serwera TERYT
    powiat.disabled = false;
    powiat.add(new Option(nazwa, kod, true, true));
    powiat.dispatchEvent(new Event('change', {bubbles: true}));
  };
"""


# „Zapisz” zbiera to, co przeglądarka naprawdę wysyła: bez pól wyłączonych, z ukrytymi
# (pułapka 13a — formularz zbudowany z ręki sprawdzałby coś innego)
FORMDATA = "return [...new FormData(document.getElementById('operat')).entries()];"
PSZCZYNA_TERYT = dict(polozenie__wojewodztwo="24", polozenie__powiat="2410",
                      polozenie__gmina="241005_4", polozenie__obreb="241005_4.0001")


def _wyslij_jak_przegladarka(klient, adres: str, wpisy, **nadpisz):
    """POST z wpisów `FormData`. Listy TERYT-u są bez serwera puste, więc „Położenie”
    (i to, co test celowo psuje) podmieniamy przez `nadpisz`."""
    dane: dict[str, list[str]] = {}
    for klucz, wartosc in wpisy:
        dane.setdefault(klucz, []).append(wartosc)
    for klucz, wartosc in nadpisz.items():
        dane[f"pole__{klucz}"] = [wartosc]
    return klient.post(adres, data=dane, follow_redirects=False)


@pytest.mark.parametrize("powiat", ["2477", ""], ids=["z_powiatem", "bez_powiatu"])
def test_adresat_po_zmianie_powiatu_w_wyszarzonej_karcie(klient, tmp_path, monkeypatch,
                                                         powiat):
    """„Popraw”: rodzaj pracy zmieniony (karta PINB szara) i powiat działki na pszczyński.
    Przy następnym „Popraw” z powrotem na inwentaryzację w piśmie stał urząd z Tychów:
    podpowiedź dla nowego powiatu powstała tylko w wyszarzonym polu, którego przeglądarka
    nie wysłała, a zapisany dawny adresat uchodził już za wybrany świadomie. Także przy
    operacie zapisanym bez powiatu (samo województwo): serwer zgadywał podpowiedź z powiatu
    zapisanego przy operacie, więc tu nie miał z czego — mówi mu to dopiero ukryte pole
    skryptu, które stoi poza kartą i przychodzi zawsze."""
    from test_oswiadczenie_pinb import INWENTARYZACJA, MAPA, _formularz

    _formatki_pinb(klient, monkeypatch)
    polozenie = {} if powiat else dict(polozenie__powiat="", polozenie__gmina="",
                                       polozenie__obreb="")
    klient.post("/generuj/spis_tresci_wzor", follow_redirects=False,
                data=_formularz(pinb_adresat=TYCHY.replace("\n", "\r\n"), **polozenie))
    wpis = db.dokumenty()[0]
    adres = f"/nowy/spis_tresci_wzor?edytuj={wpis['id']}"
    wpisy = _zmierz(tmp_path, klient.get(adres).text, KROKI_PINB + f"""
      ustawRodzaj({json.dumps(MAPA)});
      ustawPowiat('pszczyński', '2410');
      {FORMDATA}""")
    assert not any(klucz == "pole__pinb_adresat" for klucz, _ in wpisy)   # karta szara
    _wyslij_jak_przegladarka(klient, f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                             wpisy, **PSZCZYNA_TERYT)

    wynik = _zmierz(tmp_path, klient.get(adres).text, KROKI_PINB + f"""
      ustawRodzaj({json.dumps(INWENTARYZACJA)});
      const poWlaczeniu = stan();
      ustawPowiat('bieruńsko-lędziński', '2414');
      return {{poWlaczeniu, poZmianiePowiatu: stan()}};""")

    assert wynik == {"poWlaczeniu": {"adresat": PSZCZYNA, "lista": PSZCZYNA},
                     "poZmianiePowiatu": {"adresat": BIERUN, "lista": BIERUN}}


@pytest.mark.parametrize("zmiana, po_wyborze", [
    ("", PSZCZYNA),
    ("adresat.value = 'Inspektorat wpisany ręcznie';"
     " adresat.dispatchEvent(new Event('input', {bubbles: true}));",
     "Inspektorat wpisany ręcznie"),
    # inny urząd wybrany na liście i wstawiony „Załaduj” — świadomy wybór, jak wpisany
    (f"lista.value = {json.dumps(BIERUN)}; window.confirm = () => true;"
     " document.querySelector('button[data-wklej=\"p_pinb_adresat\"]').click();", BIERUN),
], ids=["z_listy", "wpisany_recznie", "wybrany_swiadomie"])
def test_adresat_po_bledzie_bez_powiatu_idzie_za_powiatem(klient, tmp_path, monkeypatch,
                                                          zmiana, po_wyborze):
    """Brat zmienia województwo (powiat się czyści, podpowiedziany adresat zostaje),
    zapisuje bez numeru roboty i dostaje formularz z błędem. Powiatu na stronie nie ma,
    więc skrypt nie poznawał już, że adresat to jego podpowiedź — po wybraniu powiatu
    w piśmie zostawał urząd z Tychów. Zgadywanie „adres równy pozycji z listy to
    podpowiedź” brało za nią z kolei urząd wybrany świadomie: Bieruń wstawiony „Załaduj”
    znikał przy pierwszym wyborze powiatu. Co skrypt wstawił, wraca teraz z wysyłki."""
    from test_oswiadczenie_pinb import INWENTARYZACJA

    _formatki_pinb(klient, monkeypatch)
    wpisy = _zmierz(tmp_path, klient.get("/nowy/spis_tresci_wzor").text, KROKI_PINB + f"""
      ustawRodzaj({json.dumps(INWENTARYZACJA)});
      ustawPowiat('Tychy', '2477');
      {zmiana}
      {FORMDATA}""")
    przed = dict(wpisy)["pole__pinb_adresat"]
    odpowiedz = _wyslij_jak_przegladarka(
        klient, "/generuj/spis_tresci_wzor", wpisy, nr_roboty="",
        polozenie__wojewodztwo="12", polozenie__powiat="", polozenie__gmina="",
        polozenie__obreb="")
    assert odpowiedz.status_code == 200 and "Uzupełnij wymagane pola" in odpowiedz.text

    wynik = _zmierz(tmp_path, odpowiedz.text, KROKI_PINB + """
      const naStart = stan();
      ustawPowiat('pszczyński', '2410');
      return {naStart: naStart.adresat, poWyborze: stan()};""")

    assert wynik == {"naStart": przed, "poWyborze": {"adresat": po_wyborze,
                                                     "lista": PSZCZYNA}}


def test_adres_wpisany_po_podpowiedzi_w_wyszarzonej_karcie_nie_kasuje_zapisanego(
        klient, tmp_path, monkeypatch):
    """Ukryte pole niesie podpowiedź tylko wtedy, gdy nadal stoi w polu. Brat czyści przy
    „Popraw” swój adres (skrypt wstawia urząd powiatu), wpisuje inny i dopiero potem
    zmienia rodzaj pracy: wyszarzone pole pokazuje jego tekst, nie podpowiedź — zapisany
    adres zostaje, jak przy każdej wyłączonej karcie, zamiast zniknąć jako podpowiedź."""
    from test_oswiadczenie_pinb import MAPA, _formularz

    _formatki_pinb(klient, monkeypatch)
    klient.post("/generuj/spis_tresci_wzor", follow_redirects=False,
                data=_formularz(pinb_adresat="Inspektorat wpisany ręcznie"))
    wpis = db.dokumenty()[0]
    wpisy = _zmierz(tmp_path, klient.get(f"/nowy/spis_tresci_wzor?edytuj={wpis['id']}").text,
                    KROKI_PINB + f"""
      const pisz = tekst => {{
        adresat.value = tekst;
        adresat.dispatchEvent(new Event('input', {{bubbles: true}}));
      }};
      pisz('');
      ustawPowiat('pszczyński', '2410');      // puste pole — skrypt wstawia urząd powiatu
      pisz('Inny adres wpisany ręcznie');
      ustawRodzaj({json.dumps(MAPA)});
      {FORMDATA}""")
    _wyslij_jak_przegladarka(klient, f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}",
                             wpisy, **PSZCZYNA_TERYT)

    zapisane = json.loads(db.dokument(wpis["id"])["dane_json"])
    assert zapisane["pinb_adresat"] == "Inspektorat wpisany ręcznie"


def test_wyczyszczony_powiat_nie_przywraca_urzedu_zapisanego_powiatu(klient, tmp_path,
                                                                     monkeypatch):
    """„Popraw” operatu z Tychów: brat wybiera powiat pszczyński (adresat idzie za nim),
    a potem „— wybierz —”. Skrypt brał wtedy powiat zapisany przy operacie i wstawiał
    z powrotem urząd z Tychów, jakby pola powiatu nikt nie ruszał."""
    from test_oswiadczenie_pinb import _formularz

    _formatki_pinb(klient, monkeypatch)
    klient.post("/generuj/spis_tresci_wzor", follow_redirects=False,
                data=_formularz(pinb_adresat=TYCHY.replace("\n", "\r\n")))
    wpis = db.dokumenty()[0]

    wynik = _zmierz(tmp_path, klient.get(f"/nowy/spis_tresci_wzor?edytuj={wpis['id']}").text,
                    KROKI_PINB + """
      ustawPowiat('pszczyński', '2410');
      const poWyborze = stan();
      powiat.value = '';
      powiat.dispatchEvent(new Event('change', {bubbles: true}));
      return {poWyborze, poWyczyszczeniu: stan()};""")

    assert wynik == {"poWyborze": {"adresat": PSZCZYNA, "lista": PSZCZYNA},
                     "poWyczyszczeniu": {"adresat": PSZCZYNA, "lista": PSZCZYNA}}


WYCZYSC_POWIAT = {
    "wybierz": "powiat.value = ''; powiat.dispatchEvent(new Event('change', {bubbles: true}));",
    # zmiana województwa czyści listę powiatów bez zdarzenia `change` (skrypt TERYT-u)
    "inne_wojewodztwo": """
      const woj = document.querySelector('select[data-poziom="wojewodztwo"]');
      woj.disabled = false;
      woj.add(new Option('małopolskie', '12', true, true));
      woj.dispatchEvent(new Event('change', {bubbles: true}));""",
}


@pytest.mark.parametrize("wyczysc", list(WYCZYSC_POWIAT), ids=list(WYCZYSC_POWIAT))
@pytest.mark.parametrize("drugi_blad", [False, True], ids=["zapis", "drugi_blad"])
def test_adresat_zdjety_przy_bledzie_nie_wraca_przy_nastepnym_zapisie(
        klient, tmp_path, monkeypatch, wyczysc, drugi_blad):
    """„Popraw” operatu z Tychów: rodzaj pracy zmieniony (karta szara), powiat na
    pszczyński (szare pole pokazuje urząd Pszczyny), potem powiat wyczyszczony. Zapis
    z błędem zdejmuje dawny urząd z Tychów i formularz wraca z pustym polem — ale
    następne „Zapisz” tego samego formularza zapisywało go z powrotem, a drugi błąd
    pokazywał go znowu: puste pole nie mówiło serwerowi nic, a serwer liczył od nowa
    z historii, której nieudany zapis nie zmienił."""
    from test_oswiadczenie_pinb import MAPA, _formularz

    _formatki_pinb(klient, monkeypatch)
    klient.post("/generuj/spis_tresci_wzor", follow_redirects=False,
                data=_formularz(pinb_adresat=TYCHY.replace("\n", "\r\n")))
    wpis = db.dokumenty()[0]
    adres = f"/generuj/spis_tresci_wzor?edytuj={wpis['id']}"
    bez_powiatu = dict(polozenie__wojewodztwo="12" if wyczysc == "inne_wojewodztwo" else "24",
                       polozenie__powiat="", polozenie__gmina="", polozenie__obreb="")
    wpisy = _zmierz(tmp_path, klient.get(f"/nowy/spis_tresci_wzor?edytuj={wpis['id']}").text,
                    KROKI_PINB + f"""
      ustawRodzaj({json.dumps(MAPA)});
      ustawPowiat('pszczyński', '2410');
      {WYCZYSC_POWIAT[wyczysc]}
      {FORMDATA}""")
    odpowiedz = _wyslij_jak_przegladarka(klient, adres, wpisy, nr_roboty="", **bez_powiatu)
    assert odpowiedz.status_code == 200 and "Uzupełnij wymagane pola" in odpowiedz.text

    po_bledzie = _zmierz(tmp_path, odpowiedz.text, KROKI_PINB + f"""
      return {{adresat: adresat.value, wpisy: {FORMDATA[len("return "):-1]}}};""")
    assert po_bledzie["adresat"] == ""                   # formularz pokazuje: zdjęty
    odpowiedz = _wyslij_jak_przegladarka(
        klient, adres, po_bledzie["wpisy"], nr_roboty="" if drugi_blad else "GK.6640.77.2026",
        **bez_powiatu)

    if drugi_blad:
        assert odpowiedz.status_code == 200
        assert _zmierz(tmp_path, odpowiedz.text,
                       "return document.getElementById('p_pinb_adresat').value;") == ""
    else:
        assert odpowiedz.status_code == 303
        zapisane = json.loads(db.dokument(wpis["id"])["dane_json"])
        assert not zapisane.get("pinb_adresat"), zapisane.get("pinb_adresat")


def test_zdanie_o_adresacie_znika_po_zmianie_wojewodztwa(klient, tmp_path, monkeypatch):
    """Zmiana województwa czyści listę powiatów bez zdarzenia `change`. Zdanie pod listą
    dalej podawało urząd z Tychów jako właściwy dla powiatu działki — choć powiatu już nie
    ma — i radziło go załadować; wstawiony „Załaduj” zostałby jako wybrany świadomie i nie
    szedłby za powiatem, który brat wybierze. Wpisanego adresu to nie rusza."""
    from test_oswiadczenie_pinb import _formularz

    _formatki_pinb(klient, monkeypatch)
    klient.post("/generuj/spis_tresci_wzor", follow_redirects=False,
                data=_formularz(pinb_adresat="Inspektorat wpisany ręcznie"))
    wpis = db.dokumenty()[0]

    wynik = _zmierz(tmp_path, klient.get(f"/nowy/spis_tresci_wzor?edytuj={wpis['id']}").text,
                    KROKI_PINB + f"""
      const uwaga = document.getElementById('n_pinb_adresat');
      const naStart = !uwaga.hidden;
      {WYCZYSC_POWIAT["inne_wojewodztwo"]}
      return {{naStart, poZmianie: !uwaga.hidden, adresat: adresat.value}};""")

    assert wynik == {"naStart": True, "poZmianie": False,
                     "adresat": "Inspektorat wpisany ręcznie"}


UWAGA_ADRESATA = """
  const uwaga = document.getElementById('n_pinb_adresat');
  const widac = () => uwaga && !uwaga.hidden
    ? uwaga.textContent.replace(/\\s+/g, ' ').trim() : null;
  const naStart = widac();
  window.confirm = () => true;
  document.querySelector('button[data-wklej="p_pinb_adresat"]').click();
  return {naStart, poZaladowaniu: widac(),
          adresat: document.getElementById('p_pinb_adresat').value};
"""


@pytest.mark.parametrize("zapisany, uwaga", [
    ("Inspektorat wpisany ręcznie", True),
    # adres z listy, który od tamtej pory się zmienił (lista odświeżona w Ustawieniach)
    (TYCHY.replace("ul. Grota-Roweckiego 42", "ul. Stara 1"), True),
    (TYCHY, False),
    ("", False),
], ids=["wpisany_recznie", "dawny_adres_z_listy", "adres_z_listy", "puste"])
def test_uwaga_gdy_adresat_nie_jest_inspektoratem_powiatu(klient, tmp_path, monkeypatch,
                                                          zapisany, uwaga):
    """Adresat inny niż inspektorat powiatu działki zostaje, bo mógł być wybrany świadomie
    — także adres z listy, który od tamtej pory się zmienił, a tego okiem nie widać.
    Pod listą stoi więc zdanie, który urząd lista podaje dla powiatu działki i jak go
    wstawić; znika, gdy w polu jest właśnie on."""
    from test_oswiadczenie_pinb import _formularz

    _formatki_pinb(klient, monkeypatch)
    klient.post("/generuj/spis_tresci_wzor", follow_redirects=False,
                data=_formularz(pinb_adresat=zapisany.replace("\n", "\r\n")))
    wpis = db.dokumenty()[0]

    wynik = _zmierz(tmp_path, klient.get(f"/nowy/spis_tresci_wzor?edytuj={wpis['id']}").text,
                    UWAGA_ADRESATA)

    if uwaga:
        assert "Tychy — PINB w Tychach" in wynik["naStart"]
        assert "Załaduj" in wynik["naStart"]
    else:
        assert wynik["naStart"] is None
    assert wynik["poZaladowaniu"] is None and wynik["adresat"] == TYCHY


ZALADUJ_DRUGI_RAZ = """
  const edytor = document.getElementById('e_opis_przebiegu');
  const lista = document.getElementById('b_opis_przebiegu');
  const zaladuj = document.querySelector('button[data-wklej="p_opis_przebiegu"]');
  const pozycja = document.querySelector(
    'input[name="pole__spis_tresci"][value="Sprawozdanie techniczne"]');
  if (!pozycja.checked) {                         // sekcja sprawozdania włączona
    pozycja.checked = true;
    pozycja.dispatchEvent(new Event('change', {bubbles: true}));
  }
  lista.value = lista.options[0].value;
  let pytania = 0;
  window.confirm = () => { pytania += 1; return false; };   // brat klika „Anuluj”
  zaladuj.click();
  const poPierwszym = {tresc: edytor.innerHTML, pytania};
  zaladuj.click();                                // ta sama pozycja, nic nie zmienione
  const poDrugim = {tresc: edytor.innerHTML, pytania};
  edytor.innerHTML = edytor.innerHTML.replace('GNSS', '<strong>GNSS</strong>');
  edytor.dispatchEvent(new Event('input', {bubbles: true}));
  zaladuj.click();                                // po pogrubieniu słowa
  return {poPierwszym, poDrugim, poPogrubieniu: {tresc: edytor.innerHTML, pytania}};
"""


def test_zaladuj_drugi_raz_pyta_o_zmienione_formatowanie(klient, tmp_path):
    """„Załaduj” nie pyta, gdy w polu jest już dokładnie ta pozycja — przy rodzaju
    zamierzenia wstawionym na start pytanie byłoby o nic. Przy polu z formatowaniem
    porównanie szło jednak po samym tekście: pogrubione przez brata słowo nie zmieniało
    tekstu, więc ponowne „Załaduj” zdejmowało pogrubienie bez pytania."""
    from test_oswiadczenie_pinb import FORMATKI, KORZEN

    for nazwa in FORMATKI:
        shutil.copy(KORZEN / "szablony" / nazwa, klient.srodowisko.szablony / nazwa)
    db.dodaj_opis_sprawozdania("Pomiar", "Pomiar wykonano metodą GNSS.")

    wynik = _zmierz(tmp_path, klient.get("/nowy/spis_tresci_wzor").text, ZALADUJ_DRUGI_RAZ)

    assert wynik["poPierwszym"] == {"tresc": "Pomiar wykonano metodą GNSS.", "pytania": 0}
    assert wynik["poDrugim"] == {"tresc": "Pomiar wykonano metodą GNSS.", "pytania": 0}
    assert wynik["poPogrubieniu"] == {
        "tresc": "Pomiar wykonano metodą <strong>GNSS</strong>.", "pytania": 1}


SASIAD = """
  const adresat = document.getElementById('p_pinb_adresat');
  const powiat = document.querySelector('select[data-poziom="powiat"]');
  powiat.disabled = false;
  powiat.add(new Option('Świętochłowice', '2476', true, true));
  powiat.dispatchEvent(new Event('change', {bubbles: true}));
  return {adresat: adresat.value,
          wybrany: document.getElementById('b_pinb_adresat').selectedOptions[0].textContent};
"""


def test_adresat_z_listy_programu_dla_powiatu_bez_wlasnego_inspektoratu(klient, tmp_path):
    """Na prawdziwej liście z programu: Świętochłowice nie mają własnego inspektoratu,
    obsługuje je Chorzów — skrypt formularza musi to znaleźć w `data-powiaty`
    z dwoma kodami, a adresat ma wyjść złamany tak jak w pismach brata."""
    from test_oswiadczenie_pinb import FORMATKI, KORZEN

    from app import inspektoraty
    for nazwa in FORMATKI + (inspektoraty.PLIK,):
        shutil.copy(KORZEN / "szablony" / nazwa, klient.srodowisko.szablony / nazwa)
    inspektoraty.zasiej_z_programu()

    wynik = _zmierz(tmp_path, klient.get("/nowy/spis_tresci_wzor").text, SASIAD)

    assert wynik == {
        "adresat": "Powiatowy Inspektorat\nNadzoru Budowlanego\nw Chorzowie\n"
                   "pl. Powstańców Śląskich 1\n41-500 Chorzów",
        "wybrany": "Chorzów — PINB w Chorzowie (miasto Chorzów, miasto Świętochłowice)"}


SPIS_WLACZA = """
  const pozycja = wartosc => document.querySelector(
    `input[type=checkbox][name="pole__spis_tresci"][value="${CSS.escape(wartosc)}"]`);
  const przelacz = (wartosc, stan) => {
    const p = pozycja(wartosc);
    p.checked = stan;
    p.dispatchEvent(new Event('change', {bubbles: true}));
  };
  // czy **wszystkie** pola sekcji są wyłączone (true), włączone (false), czy pół na pół
  const stan = wybor => {
    const pola = [...document.querySelectorAll(wybor)].map(x => x.disabled);
    if (!pola.length) return 'brak pól';
    return pola.every(Boolean) ? true : pola.some(Boolean) ? 'mieszane' : false;
  };
  const sekcje = {
    'Sprawozdanie techniczne': ['#p_opis_przebiegu', 'input[name="pole__bazy"]'],
    'Wykaz zmian danych ewidencyjnych budynku': ['[name^="sek__wykazy_budynkow__"]'],
    'Wykaz zmian danych ewidencyjnych': ['[name^="sek__wykazy_dzialek__"]'],
  };
  const wynik = {};
  for (const [nazwa, wybory] of Object.entries(sekcje)) {
    const zbadaj = () => wybory.map(stan);
    przelacz(nazwa, true);
    const zaznaczona = zbadaj();
    przelacz(nazwa, false);
    const odznaczona = zbadaj();
    przelacz(nazwa, true);
    wynik[nazwa] = {zaznaczona, odznaczona, znowu: zbadaj()};
  }
  return wynik;
"""


def test_pozycje_spisu_tresci_wlaczaja_swoje_karty(klient, tmp_path, monkeypatch):
    """Przełączniki pisane dotąd tylko pod pola wyboru dostały w tym wydaniu listę wyboru
    (rodzaj pracy włącza kartę PINB). Stare włączniki — pozycje spisu treści dla
    sprawozdania i obu wykazów — muszą dalej włączać i wyłączać swoje karty: zostawione
    szare przy zaznaczonej pozycji nie dałyby się wypełnić, a przeglądarka nie wysłałaby
    ich danych i operat powstałby z pustym sprawozdaniem."""
    _formatki_pinb(klient, monkeypatch)

    wynik = _zmierz(tmp_path, klient.get("/nowy/spis_tresci_wzor").text, SPIS_WLACZA)

    for nazwa, stany in wynik.items():
        liczba = len(stany["zaznaczona"])
        assert stany == {"zaznaczona": [False] * liczba, "odznaczona": [True] * liczba,
                         "znowu": [False] * liczba}, nazwa


LANCUCH = """
  const pole = nazwa => document.querySelector(`[name="pole__${nazwa}"]`);
  const ustaw = (nazwa, stan) => {
    pole(nazwa).checked = stan;
    pole(nazwa).dispatchEvent(new Event('change', {bubbles: true}));
  };
  const wynik = {};
  ustaw('glowny', true); ustaw('zalezny', true);
  wynik.oba = pole('opis').disabled;
  ustaw('glowny', false);
  // „zależny” ma jeszcze ptaszka, ale sam jest wyłączony — więc „opis” też
  wynik.bezGlownego = [pole('zalezny').checked, pole('zalezny').disabled, pole('opis').disabled];
  return wynik;
"""


def test_wylaczony_przelacznik_wylacza_dalej_jak_odznaczony(klient, tmp_path):
    """Zależności bywają łańcuchowe: przełącznik wyłączony przez swój własny włącznik
    liczy się jak odznaczony, choć ma jeszcze ptaszka — tak samo rozstrzyga serwer
    (`main._pole_aktywne`)."""
    klient.srodowisko.dodaj_szablon(
        "lancuch_wzor", ["{{ glowny }} {{ zalezny }} {{ opis }}"],
        opis={"nazwa": "Łańcuch", "glowny": True, "pola": [
            {"klucz": "glowny", "typ": "checkbox"},
            {"klucz": "zalezny", "typ": "checkbox", "aktywne_gdy": "glowny"},
            {"klucz": "opis", "aktywne_gdy": "zalezny"}]})

    wynik = _zmierz(tmp_path, klient.get("/nowy/lancuch_wzor").text, LANCUCH)

    assert wynik == {"oba": False, "bezGlownego": [True, True, True]}
