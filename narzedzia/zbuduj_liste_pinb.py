"""Buduje `szablony/inspektoraty_nadzoru.json` — listę PINB dostarczaną z programem.

    python narzedzia/zbuduj_liste_pinb.py
    python narzedzia/zbuduj_liste_pinb.py --slownik ckob.json --katalog export_gov.csv \\
        --stan-na 2026-11-27 --terc TERC_Urzedowy.zip

Bez opcji pobiera wszystko z sieci: słownik GUNB (c-KOB, ok. 100 KB), Katalog Podmiotów
Publicznych z dane.gov.pl (ok. 47 MB) i TERC z GUS-u (nazwy powiatów). Opcje pozwalają
podać pliki pobrane wcześniej.

Łączy je **tym samym kodem** co przycisk „Pobierz aktualną listę” w Ustawieniach
(`app.inspektoraty.polacz`), więc lista z programu i lista pobrana przez brata wychodzą
takie same. Uruchamiaj raz na jakiś czas (Katalog wychodzi co miesiąc), obejrzyj
wypisane zmiany i `git diff`, i commituj razem z wydaniem — program wczyta nową listę
przy pierwszym starcie po aktualizacji.

Uwagi wypisane na końcu („bez adresu”, „nie w słowniku GUNB”) to znak, że któreś
źródło się zmieniło: zwykle nowy inspektorat albo połączenie dwóch. Rozstrzyga się to
poprawką w `app/inspektoraty.py` (`POPRAWKI_ADRESU`, `POPRAWKI_NAZWY`), a nie ręczną
edycją pliku — inaczej następne zbudowanie, a także pobranie listy przez brata,
cofnęłoby poprawkę.
"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

KORZEN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KORZEN))

from app import inspektoraty, teryt  # noqa: E402

CEL = KORZEN / "szablony" / inspektoraty.PLIK


def _powiaty(terc: Path | None) -> dict[tuple[str, str], str]:
    paczka = terc.read_bytes() if terc else teryt._pobierz_terc()
    wiersze, _ = teryt._czytaj_terc(paczka)
    return {(rodzic, nazwa): kod for kod, poziom, rodzic, nazwa, _ in wiersze
            if poziom == "powiat"}


def _zmiany(stare: list[dict], nowe: list[dict]) -> list[str]:
    """Co się zmieniło względem dotychczasowej listy — do obejrzenia przed commitem."""
    przed = {r.get("klucz"): r for r in stare}
    po = {r.get("klucz"): r for r in nowe}
    opis = []
    for klucz in sorted(set(przed) | set(po)):
        a, b = przed.get(klucz), po.get(klucz)
        if a is None:
            opis.append(f"+ {b['nazwa']} ({', '.join(b['powiaty'])})")
        elif b is None:
            opis.append(f"- {a['nazwa']} ({', '.join(a.get('powiaty') or [])})")
        elif a != b:
            pola = [p for p in sorted(set(a) | set(b)) if a.get(p) != b.get(p)]
            opis.append(f"~ {b['nazwa']}: " + "; ".join(
                f"{p}: {a.get(p)!r} → {b.get(p)!r}" for p in pola))
    return opis


def _jako_json(dane: dict) -> str:
    """JSON z jednym inspektoratem w linijce — `git diff` pokazuje wtedy dokładnie,
    który urząd zmienił adres, a nie rozsypane po pliku pojedyncze pola."""
    naglowek = {k: v for k, v in dane.items() if k != "inspektoraty"}
    linie = [json.dumps(r, ensure_ascii=False) for r in dane["inspektoraty"]]
    poczatek = json.dumps(naglowek, ensure_ascii=False, indent=1)[:-2]
    return (poczatek + ',\n "inspektoraty": [\n  ' + ",\n  ".join(linie) + "\n ]\n}\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--slownik", type=Path, help="słownik ckob_nb_pinb (JSON z c-KOB)")
    parser.add_argument("--katalog", type=Path, help="export_gov.csv z dane.gov.pl")
    parser.add_argument("--stan-na", help="dzień, na który jest Katalog (przy --katalog)")
    parser.add_argument("--terc", type=Path, help="paczka TERC_Urzedowy z GUS-u (zip)")
    parser.add_argument("--cel", type=Path, default=CEL)
    args = parser.parse_args()

    if args.katalog and not args.stan_na:
        parser.error("przy --katalog podaj też --stan-na (dzień z dane.gov.pl)")

    wpisy = (inspektoraty.czytaj_slownik(json.loads(args.slownik.read_text(encoding="utf-8")))
             if args.slownik else inspektoraty.pobierz_slownik())
    if args.katalog:
        with open(args.katalog, encoding="utf-8", newline="") as plik:
            wiersze, stan_na = inspektoraty.czytaj_katalog(plik), args.stan_na
    else:
        wiersze, stan_na = inspektoraty.pobierz_katalog()
    powiaty = _powiaty(args.terc)
    rekordy, uwagi = inspektoraty.polacz(wpisy, wiersze, powiaty)

    z_adresem = sum(1 for r in rekordy if r["ulica"])
    if z_adresem < inspektoraty.NAJMNIEJ:
        print(f"Tylko {z_adresem} inspektoratów z adresem — źródło się zmieniło, "
              "pliku nie zapisuję.", file=sys.stderr)
        return 1
    # Ten sam strażnik co przy pobieraniu w Ustawieniach: listę z programu program
    # wczytuje bez porównywania, więc powiat pod dwoma urzędami wszedłby do formularza.
    podwojne = inspektoraty._cofniete([], rekordy, {kod: nazwa for (_, nazwa), kod
                                                    in powiaty.items()})
    if podwojne:
        for linia in podwojne:
            print("BŁĄD:", linia, file=sys.stderr)
        print("Powiat pod kilkoma urzędami — pliku nie zapisuję. Rozstrzygnij to poprawką "
              "w app/inspektoraty.py.", file=sys.stderr)
        return 1

    stare = inspektoraty._czytaj_plik(args.cel.read_bytes())["inspektoraty"] \
        if args.cel.exists() else []
    dane = {
        "opis": "Powiatowe inspektoraty nadzoru budowlanego — adresaci oświadczenia do PINB. "
                "Plik buduje narzedzia/zbuduj_liste_pinb.py; nie poprawiaj go ręcznie.",
        "zrodlo": inspektoraty.ZRODLO,
        "stan_na": stan_na,
        "zbudowano": date.today().isoformat(),
        "inspektoraty": rekordy,
    }
    args.cel.write_text(_jako_json(dane), encoding="utf-8")

    print(f"Zapisano {args.cel}: {len(rekordy)} inspektoratów, {z_adresem} z adresem, "
          f"Katalog na dzień {stan_na}.")
    for linia in _zmiany(stare, rekordy):
        print(" ", linia)
    for uwaga in uwagi:
        print("UWAGA:", uwaga)
    return 0


if __name__ == "__main__":
    sys.exit(main())
