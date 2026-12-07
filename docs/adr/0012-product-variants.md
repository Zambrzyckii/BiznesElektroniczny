# ADR 0012: Warianty produktów z osobnym stanem magazynowym

- **Status:** zaakceptowana
- **Data:** 2026-12-06

## Kontekst

Wymaganie D3 i issue #40 żądają, żeby co najmniej 5 produktów miało co najmniej 2 warianty do wyboru na karcie produktu. Każdy wariant ma mieć osobny stan magazynowy w zakresie 0-10, a warianty mają działać zaraz po inicjalizacji z czystego klona.

- Sklep źródłowy nie ma wariantów (ADR 0009 zapisuje, że sklep „nie ma cech typu kolor/rozmiar”). Warianty wymyślamy więc sami. Wybraliśmy opakowania zbiorcze tego samego produktu, w których cena i waga rosną razem z liczbą sztuk.
- Stany magazynowe produktów przydziela `import_products.py` w zakresie `0..10` (`compute_stock_quantities`, 20 z 141 produktów jest niedostępnych i ma stan 0). PrestaShop ustawia stan produktu z wariantami na sumę stanów jego wariantów, więc osobne stany wariantów muszą się zmieścić w tym podziale.
- Przewoźnicy z #35 mają zakres wagi od 0 do 50.000001 kg (w `main` `deploy/settings/snapshot.sql:1518-1519`). Pokaz limitu 50 kg (#7) potrzebuje produktu, którego kilka sztuk w koszyku przekracza ten zakres.
- Warianty mają działać po inicjalizacji z czystego klona, więc skrypt musi być idempotentny i działać na świeżym sklepie.

## Rozważane opcje

**Nazwa grupy atrybutów**

| Opcja | Zalety | Wady |
|---|---|---|
| Gramatura | pasuje do pola ze źródła | `format_description_html` dopisuje do opisu produktów z atrybutem „Gramatura” linię „Gramatura: 102 g”, więc grupa o tej nazwie dublowałaby ją i przeczyła jej przy opakowaniu zbiorczym |
| **Opakowanie (wybrana)** | opisuje to, co klient wybiera, i nie koliduje z opisem | nazwa nie pochodzi ze źródła |

**Gdzie tworzyć warianty**

| Opcja | Zalety | Wady |
|---|---|---|
| Rozszerzyć `import_products.py` | jeden skrypt | dłuższy importer, a jego błąd zatrzymałby też import produktów |
| **Osobny `scraper/import_variants.py` (wybrana)** | osobny raport i kod wyjścia, importer produktów zostaje prosty | trzeba pamiętać o kolejności uruchamiania |

Skrypt korzysta z helperów importera. Funkcja zapisu stanu `update_stock_available` w `import_products.py` ma ostatni parametr `id_product_attribute` (domyślnie 0), a importer produktów nadal zapisuje stan produktu z wartością 0.

**Stany wariantów**

| Opcja | Zalety | Wady |
|---|---|---|
| **A. Podział stanu z importu między warianty (wybrana)** | stan produktu zostaje w zakresie 0-10 i równy stanowi z importu, a ponowny import niczego nie psuje | dwa warianty jednego produktu dzielą najwyżej 10 sztuk |
| B. Osobne losowanie 0-10 dla każdego wariantu | najprostszy kod i dosłowne czytanie kryterium | stan produktu na liście w panelu może dojść do 20 i przestaje zgadzać się z importem |

## Decyzja

Grupa atrybutów „Opakowanie” ma typ radio. Każdy z pięciu produktów ma wariant „1 szt.” (domyślny, bez zmiany ceny i wagi) i jedno opakowanie zbiorcze.

| Produkt | Opakowanie | Cena opakowania | Waga opakowania |
|---|---|---|---|
| DK-36 | 12 szt. | 31.08 zł | 0.42 kg |
| DK-85 | 4 szt. | 31.96 zł | 0.68 kg |
| DK-182 | 3 szt. | 31.47 zł | 1.05 kg |
| DK-303 | Karton 125 szt. (25 kg) | 1623.75 zł | 25 kg |
| DK-333 | 6 szt. | 41.94 zł | 0.39 kg |

- Cena opakowania to cena brutto produktu razy liczba sztuk. Wariant zapisuje różnicę cen netto (`compute_price_impact`), więc cena brutto po zaokrągleniu zgadza się co do grosza. Waga wariantu to różnica względem wagi produktu (`compute_weight_impact`), np. karton DK-303 ma 24.8 kg przy wadze produktu 0.2 kg.
- Wariant ma referencję `DK-<id>-<liczba sztuk>`, np. `DK-303-125`, i po niej skrypt rozpoznaje istniejące warianty. Grupę i jej wartości skrypt rozpoznaje po nazwie.
- Stany liczy `compute_variant_stock`. Dla każdego produktu bierze minima wariantów, a stan do podziału to większa z dwóch liczb, stan produktu z importu (`compute_stock_quantities` z tym samym `--stock-seed`) albo suma minimów. Brakujące sztuki dokłada pojedynczo do losowo wybranych wariantów (`random.Random(seed)`). Minimum „1 szt.” to 1, a kartonu DK-303 to 3, żeby w stanie były trzy kartony potrzebne w #7. Pozostałe opakowania mają minimum 0.
- Zapis stanu wariantu idzie przez `update_stock_available` z identyfikatorem kombinacji, a stan produktu ustawia sam PrestaShop jako sumę wariantów.
- Karton 25 kg na DK-303 jest rozwiązaniem tymczasowym, tak jak VAT zestawów w ADR 0009. Czekamy na zgodę prowadzącego na pokaz limitu 50 kg. Jeśli odmówi, zmieniamy jedną pozycję w `VARIANTS` (`scraper/import_variants.py`).

## Konsekwencje

- Skrypt uruchamiamy po każdym `import_products.py` z tym samym `--stock-seed`. Każda ścieżka inicjalizacji danych (#17, PR #73) musi wywołać `import_variants.py` zaraz po `import_products.py`, a przed czyszczeniem pamięci podręcznej i reindeksacją wyszukiwania, żeby indeks zobaczył warianty.
- Stan produktu równa się stanowi z importu, dopóki minima wariantów go nie podnoszą. Przy domyślnym ziarnie stany wszystkich pięciu produktów były równe sumie ich wariantów po `import_variants.py` i po ponownym `import_products.py`. Minima podnoszą stan DK-303, gdy import da mu 1, 2 albo 3 (suma minimów to 4), a pozostałych czterech tylko wtedy, gdy import da stan 0. Ziarno musi być to samo w obu skryptach.
- Ponowny `import_products.py` zachowuje kombinacje. Trzeci przebieg `import_variants.py` po nim zaktualizował 10 wariantów i niczego nie utworzył.
- Wariant „1 szt.” jest domyślny tylko przy tworzeniu kombinacji. Aktualizacja nie wysyła `default_on`, bo klucz unikalny `product_default (id_product, default_on)` w tabeli `ps_product_attribute` dopuszcza jeden wiersz domyślny na produkt, a wiersze niedomyślne mają NULL. Zmieniony w panelu domyślny wariant przetrwa kolejny import.
- Skrypt niczego nie usuwa. Pozycja usunięta z `VARIANTS` zostaje w sklepie do `down -v`. Nowy wariant dodajemy, dopisując krotkę do `VARIANTS` i uruchamiając skrypt ponownie, albo w panelu.
- Wariant ze stanem 0 można wybrać na karcie produktu, ale przycisk „Dodaj do koszyka” jest wtedy wyłączony (sprawdzone na DK-36, wariant „12 szt.”).
- PrestaShop sam ustawia `product_type` produktu na `combinations`, więc panel pokazuje kombinacje bez dodatkowego zapisu.
- Uprawnienia `combinations`, `product_options` i `product_option_values` dopisuje `deploy/setup-webservice.sh`, więc klucz utworzony wcześniej wymaga ponownego uruchomienia tego skryptu.
- Waga koszyka to według kodu PrestaShop 8.2.x (`Cart::updateProductWeight`) waga produktu plus waga kombinacji razy liczba sztuk. To założenie z kodu źródłowego, nieprzetestowane na koszyku. Dwa kartony ważą wtedy dokładnie 50.000000 kg i mieszczą się w zakresie od 0 do 50.000001 kg. Koszyk w #7 musi więc zawierać wyłącznie kartony, bo każda dodatkowa sztuka przekroczy ten zakres. Prawdziwego koszyka 50 kg nie sprawdzono na tej gałęzi.
