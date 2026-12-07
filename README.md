# Sklep dobrakaloria.pl na PrestaShop

Projekt zespołowy z przedmiotu Biznes Elektroniczny. Odtwarzamy sklep internetowy [dobrakaloria.pl](https://dobrakaloria.pl/) na platformie PrestaShop uruchamianej w kontenerach Docker. W etapie 1 powstają scraper danych ze sklepu źródłowego, sklep z zaimportowanymi produktami i testy E2E. W etapie 2 ten sam sklep trafi na klaster Docker Swarm.

Projekt ma charakter edukacyjny i nie jest powiązany z właścicielem sklepu dobrakaloria.pl.

## Wersje

- PrestaShop 8.2.8
- Obraz bazowy `prestashop/prestashop:8.2.8-8.1-apache` z PHP 8.1, z którego `shop/Dockerfile` buduje obraz sklepu dla `linux/amd64`
- MariaDB 10.11 (obraz `mariadb:10.11`)
- Mailpit 1.34.0 (obraz `axllent/mailpit:v1.34.0`)
- nginx 1.30.6 (obraz `nginx:1.30.6`) jako proxy HTTPS

## Uruchomienie

Potrzebny jest Docker z Docker Compose v2 w wersji 2.17 lub nowszej, Python 3 oraz powłoki POSIX `sh` i `bash` (Linux, macOS, WSL lub Git Bash na Windowsie). Porty 80 i 443 na komputerze muszą być wolne, bo proxy publikuje je na hoście, a sklep nie ma własnego portu. Wszystkie komendy uruchamiamy z katalogu głównego repozytorium.

Na Windowsie komendy uruchamiaj w WSL (np. Ubuntu) z włączoną integracją WSL w Docker Desktop, a repozytorium klonuj w katalogu domowym WSL (np. `~/BiznesElektroniczny`), nie na dysku Windows (`/mnt/c/...`). Na `/mnt/c` pliki dostają końce linii Windowsa, terminal potrafi zgubić bieżący katalog, a po zmianie montowanego pliku (np. `deploy/proxy.conf`) Docker Desktop przy `up` zgłasza błąd montowania `file exists`; pomaga wtedy `docker compose -f deploy/compose.yaml down` i ponowne `up`.

1. Skopiuj plik ze zmiennymi i wpisz w nim własne hasła oraz klucz `PS_WS_KEY` (32 znaki alfanumeryczne). Hasło administratora musi mieć od 8 do 72 znaków.

   ```bash
   cp deploy/.env.example deploy/.env
   ```

2. Uruchom sklep (komenda startowa).

   ```bash
   docker compose -f deploy/compose.yaml up -d --wait
   ```

3. Zainicjalizuj dane i konfigurację sklepu (jedna komenda inicjalizacji).

   ```bash
   sh deploy/init.sh
   ```

   Skrypt `deploy/init.sh` jest idempotentny pod względem katalogu (ponowne uruchomienie nie tworzy duplikatów kategorii, produktów, zdjęć, promocji ani wariantów, ale krok z `restore-settings.sh` nadpisuje niewyeksportowane zmiany ustawień zrobione ręcznie w panelu) i może być uruchomiony także po `docker compose -f deploy/compose.yaml up -d` bez flagi `--wait`, bo sam czeka na zakończenie instalacji sklepu i gotowość proxy HTTPS (domyślny limit oczekiwania to `900` s; można go zmienić zmienną środowiskową `INIT_WAIT_TIMEOUT`, np. `INIT_WAIT_TIMEOUT=1200 sh deploy/init.sh`). Po kolei:

   - odtwarza ustawienia sklepu z `deploy/settings/` (`deploy/restore-settings.sh`, zgodnie z ADR 0006),
   - włącza Webservice API i nadaje kluczowi `PS_WS_KEY` minimalne uprawnienia (`deploy/setup-webservice.sh`),
   - usuwa produkty demonstracyjne i puste kategorie demonstracyjne instalatora PrestaShop (`deploy/remove-demo-data.sh`),
   - przygotowuje środowisko Python (używa aktywnego Pythona z zależnościami z `scraper/requirements.txt` albo automatycznie tworzy lokalne `.venv`),
   - pobiera zdjęcia produktów (`scraper/fetch_images.py`): najpierw z archiwum `images.zip` w GitHub Releases (domyślny adres można nadpisać przez `IMAGES_ARCHIVE_URL` w środowisku lub `deploy/.env`), a gdy archiwum jest niedostępne lub niekompletne - pobiera brakujące zdjęcia z adresów źródłowych zapisanych w `scraper-results/images.json`; jeśli części zdjęć nie uda się pobrać, `init.sh` wypisuje ostrzeżenie i kontynuuje import (braki są zliczane w `images_missing`),
   - importuje kategorie, produkty, zdjęcia, promocje i warianty przez Webservice API (`scraper/import_categories.py`, `scraper/import_products.py`, `scraper/import_promotions.py`, `scraper/import_variants.py`),
   - ustawia górne menu na kategorie główne z importu (`deploy/configure-menu.sh`),
   - przebudowuje indeks wyszukiwania i czyści cache PrestaShop.

   Przy nazwie projektu Compose innej niż domyślna ustaw najpierw `COMPOSE_PROJECT_NAME`.

Pierwsze uruchomienie pobiera obrazy, buduje obraz sklepu z `shop/Dockerfile` i instaluje sklep po polsku bez kreatora, co może potrwać kilka minut. Obraz sklepu powstaje dla `linux/amd64`, tak jak na klastrze w etapie 2. Na Macu z Apple Silicon sklep działa w emulacji, więc start trwa dłużej. Komenda z kroku 2 kończy się, gdy baza, sklep i proxy są gotowe, a przy pierwszym uruchomieniu proxy generuje certyfikat self-signed do wolumenu `proxy-certs`. Instalacja wgrywa produkty demonstracyjne PrestaShop, które usuwa krok 3 (`sh deploy/init.sh`).

- Sklep: https://localhost
- Panel administracyjny: `https://localhost/<PS_FOLDER_ADMIN>/`, logowanie wartościami `ADMIN_MAIL` i `ADMIN_PASSWD` z `deploy/.env`
- Interfejs WWW Mailpit z pocztą wysłaną przez sklep: http://localhost:8025

Adres `http://localhost` przekierowuje kodem 301 na HTTPS. Przeglądarka ostrzega o certyfikacie self-signed, dopóki go nie zaakceptujesz.

Porty 80, 443 i 8025 są wystawione tylko na `127.0.0.1`, więc sklep i Mailpit otwierają się wyłącznie na komputerze, na którym działa stos. Docker na Linuksie dodaje własne reguły iptables i omija `ufw`, a Mailpit nie ma logowania, dlatego nie publikujemy tych portów w sieci lokalnej.

Compose szuka pliku `.env` w katalogu pliku podanego w `-f`, dlatego plik leży w `deploy/`. Pozostałe komendy, np. `ps`, `logs` i `down`, też wymagają `-f deploy/compose.yaml` i pliku `deploy/.env`.

Dane bazy i plików sklepu leżą w nazwanych wolumenach Dockera, a nie w katalogu repozytorium. Komenda `docker compose -f deploy/compose.yaml down` zatrzymuje sklep i zachowuje dane. Wartości z `deploy/.env` działają tylko przy pierwszej instalacji. Żeby je zmienić, zacząć od czystego sklepu albo powtórzyć przerwaną pierwszą instalację, uruchom `docker compose -f deploy/compose.yaml down -v`, a potem komendę z kroku 2. Opcja `-v` usuwa wszystkie dane sklepu i certyfikat, a proxy wygeneruje nowy przy następnym starcie.

Sklep zainstalowany przed dodaniem proxy ma w bazie `localhost:8080` i wyłączone SSL, bo `PS_DOMAIN` i `PS_ENABLE_SSL` działają tylko przy pierwszej instalacji. Taki sklep wymaga jednorazowo `down -v` i ponownego kroku 2.

Motyw potomny trzymamy w `shop/themes/`, moduły własne w `shop/modules/`, a logo sklepu w `shop/img/logo.png`. Komenda z kroku 2 za każdym razem przebudowuje obraz sklepu, a przy każdym starcie kontenera skrypt `shop/init-scripts/10-copy-shop-files.sh` kopiuje te katalogi i logo do wolumenu `shop-data` i nadpisuje ich poprzednią wersję. Po zmianie motywu wystarczy więc ponownie uruchomić komendę z kroku 2. Plik usunięty z repozytorium zostaje w wolumenie aż do `down -v`, a zmiany tych plików zrobione w panelu znikają przy następnym starcie.

Motyw potomny `dobrakaloria` dziedziczy po motywie Classic, którego plików nie zmieniamy. Przy każdym starcie kontenera skrypt `shop/init-scripts/20-enable-theme.sh` sprawdza w bazie aktywny motyw i włącza `dobrakaloria` tylko wtedy, gdy aktywny jest inny. Po pierwszym uruchomieniu z czystego klona sklep działa więc już na motywie potomnym. Tekst i link baneru na stronie głównej oraz nazwę jego obrazu zmieniamy w jednym pliku `shop/themes/dobrakaloria/templates/index.tpl`, a sam obraz leży w `shop/themes/dobrakaloria/assets/img/`. Po zmianie wystarczy ponownie uruchomić komendę z kroku 2. Link baneru ma stały identyfikator `homepage-banner`, po którym w etapie 2 mierzymy kliknięcia w GA4, dlatego go nie zmieniamy. Zmiana `shop/themes/dobrakaloria/config/theme.yml` nie trafia do działającego sklepu, bo PrestaShop czyta kopię tego pliku zapisaną w wolumenie. Działa dopiero po `down -v`.

Reguły w `shop/themes/dobrakaloria/assets/css/custom.css` przybliżają układ do sklepu źródłowego. Obejmują widok na szerokości 360 px, tekst baneru pod obrazem na wąskich ekranach i poprawki kontrastu. Szablon `shop/themes/dobrakaloria/templates/_partials/header.tpl` przenosi logo do rzędu z linkiem kontaktowym, kontem i koszykiem. Menu z wyszukiwarką zostaje w osobnym rzędzie poniżej. Szablon wywołuje te same haki co nagłówek Classic i zachowuje identyfikatory `_desktop_` i `_mobile_`, więc zmiany w modułach menu i wyszukiwarki nie wymagają zmiany motywu. Reguła wyrównania tego rzędu w `custom.css` działa tylko na klasie `header-nav-columns` z tego szablonu. Nagłówek zamówienia w Classic ma podobne kolumny i musi zachować własny układ, więc nie rozszerzamy tej reguły na ogólne selektory. Układów stron nie ustawiamy w `theme.yml` motywu potomnego. PrestaShop łączy plik potomny z plikiem Classic tylko na najwyższym poziomie, więc klucz `theme_settings` lub `global_settings` w motywie potomnym zastąpiłby cały blok z Classic.

Cała poczta sklepu trafia do Mailpit i nigdy na prawdziwe adresy. Ustawienia SMTP zapisuje skrypt `deploy/init-scripts/configure-mail.sh` przy starcie kontenera sklepu, więc nie wyklikujemy ich ręcznie. Mailpit trzyma wiadomości tylko do restartu swojego kontenera, dlatego nie restartuj go między rejestracją konta a pokazaniem wiadomości powitalnej. Port 8025 na hoście musi być wolny.

### Konfiguracja Webservice i import danych

Domyślnie wszystkie poniższe kroki wykonuje automatycznie jedna komenda `sh deploy/init.sh` z sekcji „Uruchomienie”. Poniższe polecenia służą do ręcznego uruchamiania pojedynczych etapów (np. podczas pracy nad importerem lub debugowania; skrypty Pythona wymagają zależności z `scraper/requirements.txt`). Wszystkie polecenia czytają `PS_WS_KEY` (32 znaki alfanumeryczne), a skrypty importu także `PS_SHOP_URL` (domyślnie `https://localhost`) i `PS_SSL_VERIFY` (w `deploy/.env.example` ustawione na `false` dla lokalnego certyfikatu self-signed na `localhost`; dla zdalnych hostów `PS_SSL_VERIFY=false` jest ignorowane, chyba że podasz `--insecure`, a `PS_SSL_VERIFY` akceptuje też `true` lub ścieżkę do pliku CA), najpierw ze zmiennych środowiskowych powłoki, a w razie ich braku bezpośrednio jako zwykły tekst z `deploy/.env` - lokalnie wystarczy więc zapisać je w `deploy/.env` bez ręcznego `export`.

Jeśli masz już wcześniejszy plik `deploy/.env` (np. z `PS_SHOP_URL=http://localhost:8080`), przepisz z `deploy/.env.example` linie `PS_SHOP_URL`, `PS_SSL_VERIFY` i opcjonalnie `IMAGES_ARCHIVE_URL`, a następnie ponownie uruchom `./deploy/setup-webservice.sh` (lub cały `sh deploy/init.sh`), aby dodać kluczowi uprawnienia `countries` i `images`.

1. Włącz Webservice i nadaj kluczowi minimalne uprawnienia (`categories` i `products`: `GET`, `POST`, `PUT`; `images`: `GET`, `POST`; `stock_availables`: `GET`, `PUT`; `combinations`: `GET`, `POST`, `PUT`; `product_options` i `product_option_values`: `GET`, `POST`; `countries`, `tax_rule_groups`, `tax_rules`, `taxes`: `GET`; `specific_prices`: `GET`, `POST`, `PUT`). Skrypt odrzuca klucze inne niż 32 znaki alfanumeryczne oraz przykładową wartość z `deploy/.env.example`:

   ```bash
   ./deploy/setup-webservice.sh
   ```

2. Pobierz zdjęcia produktów z GitHub Releases (lub zapasowo z adresów w `scraper-results/images.json`) do `scraper/images/` (obsługuje flagi `--archive-url`, `--manifest`, `--images-dir`, `--skip-archive`):

   ```bash
   python scraper/fetch_images.py
   ```

3. Zaimportuj kategorie z `scraper-results/categories.json` (obsługuje flagi `--categories`, `--shop-url`, `--insecure` i `--ca-bundle`):

   ```bash
   python scraper/import_categories.py
   ```

4. Zaimportuj produkty z `scraper-results/products.json` wraz ze zdjęciami według manifestu `scraper-results/images.json` (pierwsze zdjęcie produktu staje się zdjęciem głównym; obsługuje flagi `--products`, `--images-manifest`, `--images-dir`, `--skip-images`, `--shop-url`, `--stock-seed`, `--insecure` i `--ca-bundle`):

   ```bash
   python scraper/import_products.py
   ```

5. Po imporcie produktów utwórz promocje (obsługuje flagi `--products`, `--shop-url`, `--insecure` i `--ca-bundle`). Uruchamiaj go dopiero po kroku 4, bo skrypt szuka produktów w sklepie po `reference`. Na stosie skonfigurowanym wcześniej uruchom najpierw ponownie `./deploy/setup-webservice.sh`, żeby klucz dostał uprawnienie `specific_prices`:

   ```bash
   python scraper/import_promotions.py
   ```

   Skrypt tworzy jedną promocję dla każdego produktu, którego `old_price_gross` jest wyższe niż `price_gross` w `scraper-results/products.json` (obecnie 64 produkty). Sklep pokazuje wtedy przekreśloną cenę ze źródła sprzed obniżki, rabat i aktualną cenę ze źródła, co do grosza. Skrypt jest idempotentny, więc ponowne uruchomienie aktualizuje promocje i ich nie dubluje. Jego raport zawiera `selected`, `created`, `updated` i `rejected`, a kod wyjścia to 1, gdy cokolwiek odrzucono. Promocje produktów, które po ponownym scrapowaniu straciły cenę przed obniżką, zostają w sklepie, bo klucz nie ma uprawnienia `DELETE` dla `specific_prices`. Cena stała takiej promocji przesłania nową cenę bazową z `import_products.py`, więc produkt dalej pokazuje starą przekreśloną cenę, rabat i starą cenę promocyjną zamiast nowej ceny ze źródła.

   Strona produktu i listy produktów pokazują przy każdej promocji linię "Najniższa cena z 30 dni przed obniżką" z ceną sprzed obniżki. Uzasadnienie jest w `docs/adr/0011-promotions-omnibus.md`. Promocji nie odtwarza migawka ustawień z sekcji "Ustawienia sklepu", tylko ten krok.

6. Po każdym imporcie produktów dodaj warianty. Skrypt tworzy grupę atrybutów „Opakowanie” (typ radio) i warianty pięciu produktów ze stałej `VARIANTS` w `scraper/import_variants.py` (obsługuje flagi `--products`, `--shop-url`, `--stock-seed`, `--insecure` i `--ca-bundle`):

   ```bash
   python scraper/import_variants.py
   ```

   Skrypt jest idempotentny. Grupę i jej wartości dopasowuje po nazwie, a warianty po polu `reference` (`DK-<id>-<liczba sztuk>`). Wariant „1 szt.” staje się domyślny tylko przy tworzeniu, więc domyślny wariant zmieniony w panelu przetrwa kolejny przebieg. Stan magazynowy produktu z importu dzieli między jego warianty (każdy ma `0..10`), dlatego uruchamiaj skrypt po każdym `import_products.py` z tym samym `--stock-seed`. Produkt, którego nie ma w sklepie, jest odrzucany z komunikatem, żeby najpierw uruchomić `import_products.py`. Skrypt niczego nie usuwa. Klucz Webservice utworzony wcześniej nie ma uprawnień do wariantów, więc najpierw ponownie uruchom `./deploy/setup-webservice.sh`. Na końcu skrypt wypisuje raport (`created` i `updated` liczą warianty, `rejected` liczy produkty) wraz z czasem wykonania i kończy się kodem 1, gdy `rejected` jest większe od zera. Lista produktów i uzasadnienie wariantów są w `docs/adr/0012-product-variants.md`.

7. Ustaw górne menu na kategorie główne z importu (identyfikatory kategorii nadaje dopiero import):

   ```bash
   sh deploy/configure-menu.sh
   ```

Wszystkie te polecenia są idempotentne i można je uruchamiać wielokrotnie (ponowne uruchomienie nie dubluje kategorii, produktów ani zdjęć). Produkty są dopasowywane po polu `reference` (`DK-<id>`), stany magazynowe są losowane deterministycznie w zakresie `0..10`, a na końcu skrypt wypisuje raport (`created`, `updated`, `rejected`, `images_uploaded`, `images_skipped`, `images_missing`) wraz z czasem wykonania. Liczniki `created` i `updated` obejmują zapisane produkty, `rejected` zlicza błędy walidacji oraz niepowodzenia zapisu stanu lub wysyłki zdjęć, a brakujące pliki zdjęć na dysku są logowane jako ostrzeżenia i zliczane osobno w `images_missing`.

Menu górne prowadzi do 7 kategorii głównych, a ich podkategorie rozwijają się pod nimi. Identyfikatory kategorii nadaje dopiero import, dlatego menu nie należy do eksportu ustawień. Ustawia je skrypt `deploy/configure-menu.sh`, który `deploy/init.sh` uruchamia po imporcie. Skrypt szuka kategorii po nazwach z `scraper-results/categories.json`. Po ręcznym imporcie to krok 7 z listy powyżej.

Informację o plikach cookies wyświetla motyw `dobrakaloria` przy pierwszej wizycie: szablon `shop/themes/dobrakaloria/templates/_partials/cookie-notice.tpl` i skrypt `shop/themes/dobrakaloria/assets/js/custom.js`. Wybór („Akceptuję wszystkie” albo „Tylko niezbędne”) zapisuje się na 180 dni w cookie `cookie_consent`, a przycisk „Ustawienia cookies” na dole strony pozwala go zmienić. W etapie 2 skrypt GA4 ma się ładować tylko wtedy, gdy `window.cookieConsent()` zwraca `all`.

## Ustawienia sklepu

Ustawienia z "Listy ustawień" w `docs/adr/0006-settings-versioning.md` leżą w repozytorium, w katalogu `deploy/settings/`. Eksport zapisuje je do plików, a odtwarzanie wgrywa je z powrotem do sklepu.

| Plik w `deploy/settings/` | Zawartość |
|---|---|
| `tables.txt` | Lista tabel w migawce. Jest listą dozwolonych pozycji, ręcznie edytowaną |
| `config-keys.txt` | Lista kluczy konfiguracji. Jest listą dozwolonych pozycji, ręcznie edytowaną |
| `snapshot.sql` | Migawka tabel z `tables.txt`, wiersz po wierszu, z opróżnieniem każdej tabeli przed wstawieniem |
| `config.tsv` | Wartości kluczy z `config-keys.txt`, a dla wartości per język także kod języka |
| `modules.tsv` | Nazwy modułów i ich stan, włączony lub wyłączony |
| `hook-positions.sql` | Pozycje modułów w hakach, zapisane przez nazwy modułów i haków |
| `payment-restrictions.sql` | Ograniczenia płatności według przewoźników, krajów i walut, zapisane przez nazwę modułu |
| `carrier-logos/` | Pliki logo przewoźników, które odpowiadają identyfikatorom z migawki |

Motywu nie ma w eksporcie. Włącza go skrypt startowy `shop/init-scripts/20-enable-theme.sh` przy każdym starcie kontenera, a `restore-settings.sh` uruchomiony po nim nadpisałby go wartością z eksportu.

Logo sklepu też nie ma w eksporcie. Skrypt startowy `shop/init-scripts/10-copy-shop-files.sh` kopiuje `shop/img/logo.png` na `img/logo.png` sklepu, a klucz `PS_LOGO` zostaje `logo.png`. Logo zmieniamy, podmieniając ten plik, a nie w panelu. Panel zapisuje wgrane logo pod nową nazwą i usuwa `logo.png`, a eksport nie zapisuje plików obrazów, więc na czystym klonie `PS_LOGO` wskazywałby plik, którego nie ma. Ten sam plik trafia do maili i faktur, bo klucze `PS_LOGO_MAIL` i `PS_LOGO_INVOICE` są puste.

Nowa tabela albo nowy klucz trafia do `tables.txt` lub `config-keys.txt` w tym samym PR, po sprawdzeniu, że nie zawiera danych osobowych ani sekretu. Eksport zapisuje tylko pozycje z "Listy ustawień" w ADR 0006, więc nie zawiera danych klientów, haseł, kluczy API ani wartości z `deploy/.env`. Klucz, który ustawia skrypt startowy z `deploy/init-scripts/` (mechanizm "Skrypt startowy" w ADR 0006), nie trafia na listę, bo `restore-settings.sh` działa po skrypcie i nadpisałby jego wartość starszą z eksportu.

### Kiedy eksportować

Po każdej zmianie ustawienia z listy. Konfigurujesz sklep na stosie odbudowanym z aktualnego `main`, a potem eksportujesz. Zawsze eksportujesz wszystko, nigdy jeden obszar. Zasady opisuje ADR 0006, sekcja "Jak zapisujemy zmiany ustawień".

### Jak eksportować

1. Zacznij od świeżego stosu z aktualnego `main`. Usuń stos razem z wolumenami, uruchom go ponownie i zainicjalizuj sklep jak w krokach 2 i 3 sekcji "Uruchomienie" (to odtwarza ustawienia, usuwa kategorie demo i wgrywa docelowy katalog). Opcja `-v` usuwa wszystkie dane sklepu w tym stosie.

   ```bash
   docker compose -f deploy/compose.yaml down -v
   docker compose -f deploy/compose.yaml up -d --wait
   sh deploy/init.sh
   ```

   Dopiero potem zmień ustawienia w panelu.
2. Z katalogu głównego repozytorium uruchom eksport.

   ```bash
   sh deploy/export-settings.sh
   ```

3. Obejrzyj zmiany.

   ```bash
   git diff deploy/settings
   ```

   Jeśli w diffie jest zmieniona tabela spoza Twojego obszaru, wyeksportuj ponownie ze stosu odtworzonego z `main`.
4. Przed commitem sprawdź katalog gitleaksem. W wersji 8.19 i nowszych użyj `gitleaks dir deploy/settings`, w starszych `gitleaks detect --no-git --source deploy/settings`.

Eksport przerywa się z błędem, jeśli któryś klucz z listy ma wartość ustawioną dla jednego sklepu albo grupy sklepów, bo wtedy nie trafiłby do pliku.

### Jak odtworzyć ustawienia

Na działającym stosie uruchom odtwarzanie.

```bash
sh deploy/restore-settings.sh
```

Robisz to po pierwszej instalacji, po `down -v` i po awarii. Tabele z `snapshot.sql` są opróżniane i wypełniane od nowa, a pozycje w hakach i ograniczenia płatności sklepu o id 1 są usuwane i wgrywane z plików. Klucz z `config-keys.txt` jest ustawiany tylko wtedy, gdy ma wiersz w `config.tsv`. Eksport pomija klucze bez wiersza i z wartością NULL, więc taki klucz zachowuje na docelowym stosie swoją bieżącą wartość. Trwa kilka minut, bo każdy klucz ustawia osobne wywołanie `bin/console`. Skrypt włącza motyw, instaluje i włącza albo wyłącza moduły, wgrywa migawkę, zastępuje wszystkie logo przewoźników w sklepie plikami z repozytorium, ustawia klucze, wgrywa pozycje w hakach i ograniczenia płatności, a na końcu czyści cache. Nigdy nie odinstalowuje modułów. Żeby wyłączyć moduł, wyłącz go w sklepie i wyeksportuj ponownie. Moduł zainstalowany tylko na docelowym stosie, którego nie ma w `modules.tsv`, nie jest odinstalowywany ani wyłączany, ale traci pozycje w hakach, bo odtwarzanie usuwa wszystkie wiersze `ps_hook_module` sklepu przed wgraniem zapisanych. Ponowny eksport pokaże taki moduł w `modules.tsv`.

Po odtworzeniu sprawdź wynik. Uruchom eksport jeszcze raz, a potem `git status --porcelain deploy/settings`. Puste wyjście oznacza, że sklep ma ustawienia z repozytorium. Samo `git diff` pomija pliki nieśledzone, więc nie wykryłoby logo przewoźnika, którego brakuje w repozytorium.

### Wymagania

- Działający stos z `deploy/compose.yaml` i plik `deploy/.env`.
- Powłoka POSIX `sh`, czyli Linux, macOS albo WSL.
- Skrypty same przechodzą do katalogu `deploy/`. Przy nazwie stosu innej niż domyślna ustaw najpierw `COMPOSE_PROJECT_NAME`.

## Kopia zapasowa i odtwarzanie

Kopia obejmuje zrzut bazy, cały katalog sklepu z wolumenu `shop-data` (zdjęcia produktów, moduły, motywy, `app/config/parameters.php`) bez cache i logów oraz plik `deploy/.env`. Eksport ustawień z sekcji „Ustawienia sklepu” to co innego: w repozytorium leżą tylko wybrane ustawienia, bez danych klientów i sekretów, a kopia zapasowa zawiera wszystko i zostaje na Twoim komputerze.

Kopia zawiera hasła i dane klientów, dlatego trafia do katalogu `backups/`, który jest w `.gitignore`. Nie przenoś jej do repozytorium, chmury ani narzędzi AI.

1. Na działającym sklepie utwórz kopię.

   ```bash
   sh deploy/backup.sh
   ```

   Skrypt zapisuje katalog `backups/<data-godzina>/` z plikami `db.sql.gz`, `shop.tar.gz`, `.env`, `manifest.txt` i `checksums.sha256`, a na końcu wypisuje komendę odtworzenia.

2. Odtwórz sklep z kopii, także na czystym klonie.

   ```bash
   sh deploy/restore-backup.sh backups/<data-godzina>
   ```

   Odtwarzanie usuwa obecne dane sklepu (`down -v`), więc pyta o potwierdzenie. Opcja `-y` pomija pytanie. Plik `deploy/.env` musi być taki sam jak w kopii, bo odtworzony `parameters.php` zawiera hasło do bazy z kopii. Gdy `deploy/.env` nie istnieje, skrypt kopiuje go z kopii, a gdy się różni, przerywa. Pliki sklepu trafiają do pustego wolumenu przed startem sklepu, więc obraz pomija instalator, a cały proces trwa kilka minut. Na końcu skrypt sprawdza stronę główną i liczbę produktów oraz wypisuje czas.

## Struktura repozytorium

| Katalog | Zawartość |
|---|---|
| `shop/` | Kod sklepu, motyw i moduły własne, logo, Dockerfile |
| `scraper/` | Scraper i jego testy |
| `scraper-results/` | Wyniki scrapowania w UTF-8 z adresami zdjęć i do 20 przykładowych zdjęć |
| `tests/` | Testy E2E w Playwright |
| `deploy/` | `compose.yaml` oraz skrypty instalacji, inicjalizacji danych, backupu i odtwarzania |
| `docs/` | Dziennik AI w `AI_LOG.md` i decyzje architektoniczne w `docs/adr/` |

## Testy E2E

Testy E2E piszemy w Playwright 1.65.1 w TypeScript. Projekt leży w `tests/` i ma własny `package.json`, a komendy z tej sekcji uruchamiamy z katalogu `tests/`. Potrzebny jest Node.js 20.19+ (lub 22.13+ / 24+, zgodnie z wymaganiami ESLint 10) i działający sklep z sekcji „Uruchomienie”.

1. Jednorazowo zainstaluj zależności i przeglądarkę Chromium.

   ```bash
   npm ci
   npx playwright install chromium
   ```

   Na Linuksie brakujące biblioteki systemowe instaluje `npx playwright install --with-deps chromium`.

2. Uruchom testy.

   ```bash
   npx playwright test
   ```

Testy działają w Chromium w trybie headless i akceptują certyfikat self-signed z proxy. Adres sklepu pochodzi ze zmiennej `BASE_URL`, a bez niej testy używają `https://localhost`. Inny sklep, np. na klastrze w etapie 2, testujesz komendą `BASE_URL=https://adres-sklepu npx playwright test`. W PowerShell zmienną ustawia `$env:BASE_URL="https://adres-sklepu"` przed komendą z kroku 2.

Każde uruchomienie tworzy raport HTML w `tests/playwright-report/` i raport JUnit XML w `tests/test-results/junit.xml`. Nieudany test zostawia w raporcie HTML zrzut ekranu. Raport otwiera komenda `npx playwright show-report`.

Scenariusz z W4 to jeden test w `tests/scenario.spec.ts`. Kroki W4 pokrywają kolejne bloki `test.step()`, więc raport pokazuje przebieg w kolejności. Test obejmuje wszystkie 10 kroków scenariusza W4.

Kroki 1 i 2 scenariusza wymagają sklepu z kategoriami i produktami zaimportowanymi według podrozdziału „Konfiguracja Webservice i import danych”, bo na samych produktach demonstracyjnych test nie znajdzie kategorii ani wyników wyszukiwania. Po otwarciu strony głównej test zamyka baner cookies (jeśli jest widoczny), żeby nie zasłaniał przycisków. Krok 1 otwiera kategorie „Batony” i „Mini batoniki” z mapy strony, więc nie zależy od górnego menu (menu sprawdza `deploy/verify.sh`). Z każdej kategorii dodaje do koszyka pięć różnych produktów (w razie wyczerpania stanów na bieżącej stronie przechodzi na kolejne strony paginacji), na przemian po 1 i 2 sztuki. Krok 2 wpisuje w pole wyszukiwarki pełną nazwę produktu dodanego w kroku 1, którego stan pozwala jeszcze na kolejną sztukę, i sprawdza, że ten produkt jest na liście wyników. Potem dodaje jedną sztukę losowego produktu z wyników. Nazwa trafia do pola, a nie do adresu, bo wejście wprost na `/index.php?controller=search&s=...` przekierowuje na `/szukaj` bez parametru `s`. Po każdym dodaniu test sprawdza okno koszyka, a na końcu porównuje koszyk w sklepie z zawartością, którą sam policzył w trakcie. Pomija produkty, których stan nie wystarcza na daną ilość albo przycisk dodawania do koszyka jest nieaktywny. Samo dodanie produktów do koszyka w krokach 1-2 nie zmienia stanów magazynowych, natomiast złożenie zamówienia w krokach 5-8 zmniejsza stan kupionych produktów w bazie; po wielu przebiegach bez odświeżenia danych ponowne uruchomienie `python scraper/import_products.py` przywraca stany z importu.

Kroki 3 i 4 usuwają z koszyka 3 wybrane produkty (sekwencyjnie, sprawdzając zniknięcie każdego wiersza i zachowanie ilości pozostałych produktów), a następnie rejestrują nowe konto klienta na `/index.php?controller=registration` pod unikalnym adresem `e2e-<timestamp>-<losowy>@example.com`, zaznaczając wymagane zgody formularza. Po rejestracji test sprawdza stan zalogowania w nagłówku sklepu oraz to, że koszyk nadal zawiera te same produkty i ilości.

Kroki 5-8 przechodzą z koszyka do kasy, wypełniają polski adres dostawy (`ul. Testowa 10`, `00-001`, `Warszawa`, Polska `id_country=14`), wybierają po nazwie przewoźnika `Kurier ekspresowy` z #35 (bez zakładania ceny dostawy) oraz płatność przy odbiorze (`ps_cashondelivery` z #34), zaznaczają wymagane zgody regulaminowe i zatwierdzają zamówienie. Na stronie potwierdzenia test sprawdza brak alertów błędu (`.alert-danger`), obecność wybranego przewoźnika w `#order-details` oraz zapisuje numer referencyjny zamówienia w zmiennej `orderReference` na potrzeby kroków 9-10. Każde uruchomienie zostawia w bazie zamówienie z kolejnym numerem faktury (status płatności przy odbiorze ma włączone generowanie faktury), a ponowny import produktów ich nie usuwa - dlatego nie uruchamiaj scenariusza przez `BASE_URL` na klastrze oddawanym do oceny bez zgody zespołu.

Kroki 9-10 przechodzą do historii zamówień (`/index.php?controller=history`), odszukują wiersz zamówienia po zapisanym `orderReference` (bez widocznych alertów `.alert-danger`) i sprawdzają dokładny polski status `Oczekiwanie na płatność przy odbiorze`. Następnie test pobiera fakturę VAT PDF z linku `pdf-invoice` w tym wierszu, sprawdza brak błędu pobierania, rozszerzenie `.pdf` oraz nagłówek `%PDF`, zapisuje plik w katalogu wyników testu i dołącza go jako załącznik (`application/pdf`) do raportu Playwright HTML/JUnit, dzięki czemu można go otworzyć podczas odbioru przez `npx playwright show-report`.

Konfiguracja w `tests/playwright.config.ts` ustawia `retries: 0` (żeby nie ukrywać niestabilności), limit całego przebiegu `globalTimeout: 5 min` oraz limit testu `timeout: 5 min` (zgodnie z W4 <= 5 min), a także `actionTimeout: 15 s`, `navigationTimeout: 30 s` i `expect.timeout: 10 s`. Każdy nieobsłużony błąd JavaScript (`pageerror`) podczas scenariusza kończy test niepowodzeniem (błędy konsoli i zasobów dla metryki W3 sprawdza osobno `npm run checks`).

Kod w `tests/` sprawdza ESLint z `eslint-plugin-playwright` (blokuje m.in. `waitForTimeout`, `setTimeout`, `setInterval` i `networkidle`). Lokalnie uruchamia go `npm run lint` w katalogu `tests/`, a na każdym PR-ze i pushu do `main` pilnuje go workflow `.github/workflows/tests-ci.yml`.

## Kontrole przed odbiorem

Kontrole sprawdzają metryki W3, które prowadzący mierzy przed odbiorem. Uruchamiaj je na sklepie z danymi, po `deploy/init.sh`.

1. Dane w bazie: liczba produktów, brak produktów demo, stany od 0 do 10 (osobno produkty i warianty), 5–20% niedostępnych, co najmniej 4 kategorie główne z co najmniej 2 niepustymi podkategoriami, brak pustych kategorii i poprawne pozycje menu.

   ```bash
   sh deploy/verify.sh
   ```

   Każda linijka kończy się `OK` albo `FAIL`. Przy błędzie skrypt kończy się kodem 1. Zamówienia z testów E2E zmniejszają stany, więc po kilku przebiegach udział niedostępnych może przekroczyć 20%. Ponowny import przywraca stany.

2. Przeglądarka: brak błędów JavaScript na stronie głównej, kategorii, produktu i w koszyku z produktem oraz crawler, który odwiedza co najmniej 200 unikalnych stron HTML (razem z zasobami, które te strony ładują) i szuka odpowiedzi 4xx/5xx oraz angielskich tekstów z instalatora i modułów, w tym bloków `blockreassurance` i opisu zgody `ps_dataprivacy`. Crawler zaczyna od strony głównej i od strony rejestracji, na której jest ten opis. Kontrole działają osobno od scenariusza E2E, więc ich błąd nie psuje przebiegu W4. Komendy uruchamiamy z katalogu `tests/`, po instalacji z sekcji „Testy E2E”.

   ```bash
   npm run checks
   ```

   Adres sklepu przekazujesz zmienną `BASE_URL`, tak jak w testach E2E. `CRAWL_MAX_PAGES` zmienia liczbę stron do odwiedzenia (domyślnie 250), a `CRAWL_MAX` limit wszystkich zapytań razem z zasobami (domyślnie 2500). Raport HTML zapisuje się w `tests/playwright-report/checks/`.

3. Sekrety w całej historii repozytorium.

   ```bash
   docker run --rm -v "$PWD":/repo:ro,z zricethezav/gitleaks:v8.30.1 git /repo --redact -v
   ```

   Oczekiwany wynik to `no leaks found`. Flaga `:ro,z` jest wymagana na systemach z SELinux (np. Fedora) i ignorowana na pozostałych.

4. Rozmiar repozytorium (najwyżej 200 MB) i brak plików większych niż 10 MB w całej historii.

   ```bash
   du -sh .git
   git rev-list --objects --all | git cat-file --batch-check='%(objecttype) %(objectsize) %(rest)' | awk '$1=="blob" && $2>10485760' | wc -l
   ```

   Oczekiwany wynik: rozmiar poniżej `200M` i `0`. Wyniki weryfikacji z czystego klona u każdej osoby są w `docs/verification.md`.

Sklep ma 141 produktów zamiast 1000, bo sklep źródłowy oferował 143 w dniu scrapowania, którego wyniki leżą w `scraper-results/` (28.11.2026), a 2 torby (ID 334 i 335) świadomie pomijamy (`docs/source-analysis.md`, ADR 0009). Mapa strony źródła z 7.12.2026 wymienia już 146 produktów. Różnica to zmiany w asortymencie źródła po scrapowaniu, a dane w repozytorium zostają z tamtego dnia. Wymaganie W3 dopuszcza mniej produktów, gdy źródło ma ich mniej.

## Odbiór

Przygotowanie stanowiska, kolejność prezentacji, sprawdzenia prowadzącego i zasady modyfikacji na żywo opisuje [docs/acceptance.md](docs/acceptance.md).

## Zespół

| Imię i nazwisko | GitHub |
|---|---|
| Bartosz Zambrzycki | [@Zambrzyckii](https://github.com/Zambrzyckii) |
| Mateusz Zbiciak | [@maatiZzz](https://github.com/maatiZzz) |
| Oliwia Pawlędzio | [@SuperAkara](https://github.com/SuperAkara) |

## Sposób pracy

Zasady pracy z gałęziami, pull requestami i recenzjami opisuje [CONTRIBUTING.md](CONTRIBUTING.md). Każde użycie narzędzi AI zapisujemy w [docs/AI_LOG.md](docs/AI_LOG.md).

### Issues

Issues etapu 1 rozpisaliśmy na starcie projektu, idąc po kolei przez wymagania prowadzącego. Traktujemy je jako plan startowy, który aktualizujemy, bo wtedy trudno było ocenić, co okaże się problemem w trakcie pracy. Gdy zakres zadania się zmienia, osoba przypisana poprawia opis issue i dopisuje komentarz z powodem zmiany. Issue, które straciło sens, zamykamy jako „not planned” z komentarzem o powodzie i nie usuwamy go, żeby historia planu została czytelna. Nowe problemy zgłaszamy jako nowe issues, a każde zrealizowane issue kończy się scalonym PR-em.
