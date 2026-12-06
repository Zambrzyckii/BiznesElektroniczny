# ADR 0011: Promocje i najniższa cena z 30 dni (Omnibus)

- **Status:** zaakceptowana
- **Data:** 2026-12-06

## Kontekst

Wymaganie D3 mówi o co najmniej 20 produktach z promocją (stara cena, rabat, nowa cena) i o najniższej cenie z 30 dni przed obniżką przy każdej promocji. Promocje mają się odtwarzać przy inicjalizacji z czystego klona.

- `scraper-results/products.json` ma dla 64 produktów pola `old_price_gross` i `lowest_price_30d` (`scraper/models.py:22-23`).
- Import produktów zapisuje jako cenę bazową aktualną cenę ze źródła, czyli cenę promocyjną (`scraper/import_products.py:287`). Ceny w sklepie mają odpowiadać źródłu co do grosza (ADR 0009). Bez dodatkowego kroku te 64 produkty mają więc tylko cenę promocyjną, bez ceny przed obniżką.
- Świeży sklep nie ma historii cen, więc najniższej ceny z 30 dni nie da się wyliczyć z jego własnych danych. Pole `lowest_price_30d` ze źródła różni się od `old_price_gross` w 53 z 64 produktów, bo pochodzi z historii sklepu źródłowego.
- PrestaShop 8.2.8 nie ma w `composer.json` modułu Omnibus. Moduł `ps_specials` w wersji 1.0.3 tylko wyświetla produkty z obniżką w haku `displayHome`.
- Motyw Classic 2.2.0 wyświetla cenę przed obniżką (`regular_price`) i rabat dla produktu z ceną specyficzną. Linii z najniższą ceną nie ma.

## Rozważane opcje

**Model promocji**

| Opcja | Zalety | Wady |
|---|---|---|
| **A (wybrana). Cena stała równa cenie przed obniżką i obniżka kwotowa** | Sklep pokazuje cenę przed obniżką, rabat i cenę ze źródła co do grosza dla wszystkich 64 produktów. Nie zmienia `import_products.py` | W panelu cena bazowa produktu z promocją to cena promocyjna i jej edycja nie zmienia sklepu, bo stała cena promocji ją przesłania |
| B. Rabat procentowy od aktualnej ceny dla 20 pierwszych produktów wg `reference` | Prosty model | Obniżałby ceny poniżej źródła, co łamie zasadę z ADR 0009, a 64 prawdziwe promocje zostałyby bez ceny przed obniżką |
| C. Zmiana ceny bazowej w imporcie produktów na cenę przed obniżką i rabat | Cena bazowa w panelu to cena przed obniżką | Wymaga zmiany `scraper/import_products.py`, której ten PR nie robi |

**Wyświetlanie najniższej ceny z 30 dni**

| Opcja | Zalety | Wady |
|---|---|---|
| **A (wybrana). Dwa małe szablony w motywie potomnym** | Działa od razu po inicjalizacji, bez zależności, stanu modułu i eksportu ustawień | Nie ma prawdziwej historii cen. Wartość jest poprawna, dopóki `old_price_gross` nie zmienia się w trakcie promocji |
| B. Własny moduł w `shop/modules/` z tabelą historii cen | Prawdziwa historia od momentu uruchomienia | Zaczynałby historię od ceny promocyjnej (cena bazowa po imporcie to cena promocyjna), więc po inicjalizacji pokazywałby ją jako najniższą. Wymaga instalacji, wpisu w `deploy/settings/modules.tsv` i pozycji w haku, a odtwarzanie ustawień usuwa pozycje modułów w hakach i wgrywa zapisane (`deploy/settings/hook-positions.sql`). Dużo więcej kodu |
| C. Gotowy moduł `omnibuseufree` (GitHub, Apache-2.0, testowany na PrestaShop 8.0.5 i 8.1.2) | Gotowe rozwiązanie | Nowa zależność (wymaga uzgodnienia w zespole), ta sama potrzeba eksportu co w B, historię zapisuje przy zapisie produktu i po przycisku w panelu, a nie przy imporcie ceny specyficznej. Nie sprawdzono, co pokazuje po inicjalizacji |

## Decyzja

- Skrypt `scraper/import_promotions.py` działa po `scraper/import_products.py` i przez Webservice tworzy po jednej cenie specyficznej (`specific_price`) dla każdego produktu, w którym `old_price_gross` jest wyższe niż `price_gross`, w kolejności `reference`. Produkt, w którym cena przed obniżką nie jest wyższa, jest pomijany z ostrzeżeniem w logu.
- Cena specyficzna ma cenę stałą netto policzoną z `old_price_gross` i stawki VAT produktu (`compute_net_price`) oraz obniżkę kwotową brutto równą `old_price_gross` minus `price_gross` (`reduction_type` = `amount`, `reduction_tax` = 1). Obejmuje wszystkie sklepy, waluty, kraje i grupy, od ilości 1, bez dat. Test `test_promotion_prices_round_trip_for_all_scraped_promotions` sprawdza dla każdej wybranej promocji, że cena netto razy (1 + VAT) zaokrągla się do `old_price_gross`, a po odjęciu obniżki do `price_gross`. To rachunek w Pythonie. To, że sklep pokazuje te ceny, sprawdzono na stosie Docker na wszystkich 64 stronach produktów (zob. opis PR-a).
- Skrypt zbiera ceny specyficzne, których wszystkie pola zakresu są równe `PROMOTION_SCOPE` (`parse_existing_promotions`), a potem szuka ich tylko dla wybranych produktów z importu. Dla takiego produktu przy ponownym uruchomieniu aktualizuje promocję przez PUT i nie dubluje jej. Cen specyficznych innych produktów, np. demonstracyjnych, nie dotyka. Cena specyficzna produktu z importu o innym zakresie, np. dla jednego klienta, nie pasuje do wzorca, więc skrypt tworzy obok niej własną promocję. Obie sytuacje pokrywa test `test_end_to_end_create_then_update_without_duplicates`. Promocja dodana ręcznie w panelu dla produktu z importu, z identycznym pełnym zakresem, zostanie przy następnym uruchomieniu nadpisana.
- Klucz Webservice dostaje `specific_prices`: `GET`, `POST`, `PUT` w `deploy/setup-webservice.sh`. Nie ma `DELETE`.
- Najniższą cenę z 30 dni pokazują dwa szablony motywu potomnego w `shop/themes/dobrakaloria/templates/catalog/_partials/`. Plik `product-prices.tpl` dopisuje linię po bloku `product_price` na stronie produktu, a `miniatures/product.tpl` po bloku `product_price_and_shipping` w listach produktów. Obie linie mają postać "Najniższa cena z 30 dni przed obniżką: `{$product.regular_price}`" i pojawiają się tylko, gdy `has_discount` jest prawdziwe.
- Linia pokazuje cenę regularną sprzed obniżki, a nie pole `lowest_price_30d` ze źródła. Sklep nie ma niższej ceny we własnej historii, a wartość ze źródła pochodzi z historii innego sklepu.
- Promocje odtwarza importer, a nie migawka ustawień z ADR 0006. Tabela cen specyficznych nie jest na liście `deploy/settings/tables.txt`.

## Konsekwencje

- Po kroku 4 sekcji "Konfiguracja Webservice i import danych" w README sklep na świeżych wolumenach ma 64 promocje z linią najniższej ceny. Inicjalizacja z czystego klona wymaga tego kroku. Otwarty PR #73 dodaje `deploy/init.sh` z jednym poleceniem inicjalizacji, które musi uruchamiać `import_promotions.py` zaraz po `import_products.py`. Jeśli #73 trafi na `main` pierwszy, ta gałąź dopisuje to wywołanie po scaleniu `main`, przed pushem. Jeśli ten PR trafi pierwszy, wywołanie dopisuje #73. To do uzgodnienia w zespole.
- Linia pokazuje cenę sprzed obniżki, więc dla 53 produktów różni się od `lowest_price_30d` ze źródła. Przykłady z `scraper-results/products.json` to DK-273 (sklep 32,94 zł, źródło 26,35 zł), DK-272 (5,49 zł wobec 4,99 zł) i DK-245 (4,99 zł wobec 3,99 zł). Zmiana ceny w panelu nie zmienia linii, bo szablon nie ma historii cen. Linia pasuje do rzeczywistości tylko, dopóki `old_price_gross` nie zmienia się w trakcie promocji. Jeśli źródło podniesie cenę przed obniżką, następne uruchomienie nadpisze cenę stałą przez PUT (`scraper/import_promotions.py:123-132`), a linia pokaże nową, wyższą cenę zamiast najniższej z 30 dni.
- Promocje produktów, które po ponownym scrapowaniu straciły `old_price_gross`, zostają w sklepie, bo klucz nie ma `DELETE` dla `specific_prices`. Cena stała promocji przesłania nową cenę bazową zapisywaną przez `import_products.py` (`scraper/import_products.py:287`), więc taki produkt dalej pokazuje starą przekreśloną cenę, rabat i starą cenę promocyjną zamiast nowej ceny ze źródła.
- Dla produktów z promocją cena bazowa w panelu to cena promocyjna. Jej zmiana nie wpływa na sklep.
- Dopóki w sklepie są produkty demonstracyjne z instalacji PrestaShop, linię pokazują też dwa z nich, z promocją 20%, bo ich `has_discount` jest prawdziwe. Strona `/promocje` ma wtedy 66 produktów, czyli 64 z importu i 2 demonstracyjne. Otwarty PR #73 uruchamia w `deploy/init.sh` skrypt `remove-demo-data.sh` w kroku [4/7], przed importami, więc po jego scaleniu na takim stosie zostają 64 produkty.
- Przy kolorach domyślnych Classic linia ma kolor `#7a7a7a` na białym tle (kontrast 4,29:1). Po zmianie koloru akapitów z issue #38 wyniesie `#6b6b6b` (5,33:1), o ile ostateczna wersja #38, która ma jeszcze otwarte uwagi z recenzji, zachowa tę wartość. Kontrast zależy więc od koloru akapitów w `custom.css` motywu potomnego, który zmienia issue #38.
- Szablony pochodzą z Classic 2.2.0 (nazwy bloków `product_price` i `product_price_and_shipping`). Aktualizacja motywu Classic wymaga sprawdzenia, czy te bloki nadal istnieją.

## Źródła

Źródła przeczytano przy planowaniu zmiany, na tagu 8.2.8 PrestaShop, tagu 2.2.0 motywu Classic i tagu v1.0.3 modułu `ps_specials`. Działanie szablonów i cen sprawdzono dodatkowo na stosie Docker (zob. opis PR-a).

- https://raw.githubusercontent.com/PrestaShop/PrestaShop/8.2.8/composer.json
- https://raw.githubusercontent.com/PrestaShop/PrestaShop/8.2.8/composer.lock
- https://raw.githubusercontent.com/PrestaShop/PrestaShop/8.2.8/classes/Product.php
- https://raw.githubusercontent.com/PrestaShop/PrestaShop/8.2.8/classes/SpecificPrice.php
- https://raw.githubusercontent.com/PrestaShop/PrestaShop/8.2.8/install-dev/data/db_structure.sql
- https://raw.githubusercontent.com/PrestaShop/PrestaShop/8.2.8/src/Adapter/Presenter/Product/ProductLazyArray.php
- https://raw.githubusercontent.com/PrestaShop/PrestaShop/8.2.8/classes/webservice/WebserviceRequest.php
- https://raw.githubusercontent.com/PrestaShop/PrestaShop/8.2.8/install-dev/fixtures/fashion/data/specific_price.xml
- https://raw.githubusercontent.com/PrestaShop/classic-theme/2.2.0/templates/catalog/_partials/product-prices.tpl
- https://raw.githubusercontent.com/PrestaShop/classic-theme/2.2.0/templates/catalog/_partials/miniatures/product.tpl
- https://raw.githubusercontent.com/PrestaShop/ps_specials/v1.0.3/ps_specials.php
- https://github.com/dominikadamiak/omnibus-eu
