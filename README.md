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

Potrzebny jest Docker z Docker Compose v2 w wersji 2.17 lub nowszej. Porty 80 i 443 na komputerze muszą być wolne, bo proxy publikuje je na hoście, a sklep nie ma własnego portu. Wszystkie komendy uruchamiamy z katalogu głównego repozytorium.

1. Skopiuj plik ze zmiennymi i wpisz w nim własne hasła oraz klucz `PS_WS_KEY` (32 znaki alfanumeryczne). Hasło administratora musi mieć od 8 do 72 znaków.

   ```bash
   cp deploy/.env.example deploy/.env
   ```

2. Uruchom sklep.

   ```bash
   docker compose -f deploy/compose.yaml up -d --wait
   ```

   Po świeżej instalacji sklep ma ustawienia z repozytorium dopiero po `sh deploy/restore-settings.sh`, opisanym w podrozdziale "Jak odtworzyć ustawienia" sekcji "Ustawienia sklepu".

Pierwsze uruchomienie pobiera obrazy, buduje obraz sklepu z `shop/Dockerfile` i instaluje sklep po polsku bez kreatora, co może potrwać kilka minut. Obraz sklepu powstaje dla `linux/amd64`, tak jak na klastrze w etapie 2. Na Macu z Apple Silicon sklep działa w emulacji, więc start trwa dłużej. Komenda kończy się, gdy baza, sklep i proxy są gotowe. Przy pierwszym uruchomieniu proxy generuje certyfikat self-signed do wolumenu `proxy-certs`. Instalacja wgrywa też produkty demonstracyjne PrestaShop.

- Sklep: https://localhost
- Panel administracyjny: `https://localhost/<PS_FOLDER_ADMIN>/`, logowanie wartościami `ADMIN_MAIL` i `ADMIN_PASSWD` z `deploy/.env`
- Interfejs WWW Mailpit z pocztą wysłaną przez sklep: http://localhost:8025

Adres `http://localhost` przekierowuje kodem 301 na HTTPS. Przeglądarka ostrzega o certyfikacie self-signed, dopóki go nie zaakceptujesz.

Compose szuka pliku `.env` w katalogu pliku podanego w `-f`, dlatego plik leży w `deploy/`. Pozostałe komendy, np. `ps`, `logs` i `down`, też wymagają `-f deploy/compose.yaml` i pliku `deploy/.env`.

Dane bazy i plików sklepu leżą w nazwanych wolumenach Dockera, a nie w katalogu repozytorium. Komenda `docker compose -f deploy/compose.yaml down` zatrzymuje sklep i zachowuje dane. Wartości z `deploy/.env` działają tylko przy pierwszej instalacji. Żeby je zmienić, zacząć od czystego sklepu albo powtórzyć przerwaną pierwszą instalację, uruchom `docker compose -f deploy/compose.yaml down -v`, a potem komendę z kroku 2. Opcja `-v` usuwa wszystkie dane sklepu i certyfikat, a proxy wygeneruje nowy przy następnym starcie.

Sklep zainstalowany przed dodaniem proxy ma w bazie `localhost:8080` i wyłączone SSL, bo `PS_DOMAIN` i `PS_ENABLE_SSL` działają tylko przy pierwszej instalacji. Taki sklep wymaga jednorazowo `down -v` i ponownego kroku 2.

Motyw potomny trzymamy w `shop/themes/`, a moduły własne w `shop/modules/`. Komenda z kroku 2 za każdym razem przebudowuje obraz sklepu, a przy każdym starcie kontenera skrypt `shop/init-scripts/10-copy-shop-files.sh` kopiuje te katalogi do wolumenu `shop-data` i nadpisuje ich poprzednią wersję. Po zmianie motywu wystarczy więc ponownie uruchomić komendę z kroku 2. Plik usunięty z repozytorium zostaje w wolumenie aż do `down -v`, a zmiany tych plików zrobione w panelu znikają przy następnym starcie.

Motyw potomny `dobrakaloria` dziedziczy po motywie Classic, którego plików nie zmieniamy. Przy każdym starcie kontenera skrypt `shop/init-scripts/20-enable-theme.sh` sprawdza w bazie aktywny motyw i włącza `dobrakaloria` tylko wtedy, gdy aktywny jest inny. Po pierwszym uruchomieniu z czystego klona sklep działa więc już na motywie potomnym. Tekst i link baneru na stronie głównej oraz nazwę jego obrazu zmieniamy w jednym pliku `shop/themes/dobrakaloria/templates/index.tpl`, a sam obraz leży w `shop/themes/dobrakaloria/assets/img/`. Po zmianie wystarczy ponownie uruchomić komendę z kroku 2. Link baneru ma stały identyfikator `homepage-banner`, po którym w etapie 2 mierzymy kliknięcia w GA4, dlatego go nie zmieniamy. Zmiana `shop/themes/dobrakaloria/config/theme.yml` nie trafia do działającego sklepu, bo PrestaShop czyta kopię tego pliku zapisaną w wolumenie. Działa dopiero po `down -v`.

Cała poczta sklepu trafia do Mailpit i nigdy na prawdziwe adresy. Ustawienia SMTP zapisuje skrypt `deploy/init-scripts/configure-mail.sh` przy starcie kontenera sklepu, więc nie wyklikujemy ich ręcznie. Mailpit trzyma wiadomości tylko do restartu swojego kontenera, dlatego nie restartuj go między rejestracją konta a pokazaniem wiadomości powitalnej. Port 8025 na hoście musi być wolny.

### Konfiguracja Webservice i import danych

Gdy sklep jest uruchomiony, włącz Webservice API i zaimportuj kategorie, produkty, zdjęcia oraz promocje (skrypty Pythona wymagają zależności z `scraper/requirements.txt`). Wszystkie polecenia czytają `PS_WS_KEY` (32 znaki alfanumeryczne), a skrypty importu także `PS_SHOP_URL` (domyślnie `https://localhost`) i `PS_SSL_VERIFY` (w `deploy/.env.example` ustawione na `false` dla lokalnego certyfikatu self-signed na `localhost`; dla zdalnych hostów `PS_SSL_VERIFY=false` jest ignorowane, chyba że podasz `--insecure`, a `PS_SSL_VERIFY` akceptuje też `true` lub ścieżkę do pliku CA), najpierw ze zmiennych środowiskowych powłoki, a w razie ich braku bezpośrednio jako zwykły tekst z `deploy/.env` — lokalnie wystarczy więc zapisać je w `deploy/.env` bez ręcznego `export`.

Jeśli masz już wcześniejszy plik `deploy/.env` (np. z `PS_SHOP_URL=http://localhost:8080`), przepisz z `deploy/.env.example` linie `PS_SHOP_URL` i `PS_SSL_VERIFY`, a następnie ponownie uruchom `./deploy/setup-webservice.sh`, aby dodać kluczowi uprawnienia `countries` i `images`.

1. Włącz Webservice i nadaj kluczowi minimalne uprawnienia (`categories` i `products`: `GET`, `POST`, `PUT`; `images`: `GET`, `POST`; `stock_availables`: `GET`, `PUT`; `countries`, `tax_rule_groups`, `tax_rules`, `taxes`: `GET`; `specific_prices`: `GET`, `POST`, `PUT`). Skrypt odrzuca klucze inne niż 32 znaki alfanumeryczne oraz przykładową wartość z `deploy/.env.example`:

   ```bash
   ./deploy/setup-webservice.sh
   ```

2. Zaimportuj kategorie z `scraper-results/categories.json` (obsługuje flagi `--categories`, `--shop-url`, `--insecure` i `--ca-bundle`):

   ```bash
   python scraper/import_categories.py
   ```

3. Przed importem ze zdjęciami rozpakuj archiwum `images.zip` z GitHub Releases do katalogu `scraper/images/` (albo wygeneruj je przez `python scraper/images.py`, albo użyj flagi `--skip-images`, żeby pominąć zdjęcia). Następnie zaimportuj produkty z `scraper-results/products.json` wraz ze zdjęciami według manifestu `scraper-results/images.json` (pierwsze zdjęcie produktu staje się zdjęciem głównym; obsługuje flagi `--products`, `--images-manifest`, `--images-dir`, `--skip-images`, `--shop-url`, `--stock-seed`, `--insecure` i `--ca-bundle`):

   ```bash
   python scraper/import_products.py
   ```

Wszystkie trzy polecenia są idempotentne i można je uruchamiać wielokrotnie (ponowne uruchomienie nie dubluje kategorii, produktów ani zdjęć). Produkty są dopasowywane po polu `reference` (`DK-<id>`), stany magazynowe są losowane deterministycznie w zakresie `0..10`, a na końcu skrypt wypisuje raport (`created`, `updated`, `rejected`, `images_uploaded`, `images_skipped`, `images_missing`) wraz z czasem wykonania. Liczniki `created` i `updated` obejmują zapisane produkty, `rejected` zlicza błędy walidacji oraz niepowodzenia zapisu stanu lub wysyłki zdjęć, a brakujące pliki zdjęć na dysku są logowane jako ostrzeżenia i zliczane osobno w `images_missing`.

4. Po imporcie produktów utwórz promocje (obsługuje flagi `--products`, `--shop-url`, `--insecure` i `--ca-bundle`). Uruchamiaj go dopiero po kroku 3, bo skrypt szuka produktów w sklepie po `reference`. Na stosie skonfigurowanym wcześniej uruchom najpierw ponownie `./deploy/setup-webservice.sh`, żeby klucz dostał uprawnienie `specific_prices`:

   ```bash
   python scraper/import_promotions.py
   ```

   Skrypt tworzy jedną promocję dla każdego produktu, którego `old_price_gross` jest wyższe niż `price_gross` w `scraper-results/products.json` (obecnie 64 produkty). Sklep pokazuje wtedy przekreśloną cenę ze źródła sprzed obniżki, rabat i aktualną cenę ze źródła, co do grosza. Skrypt jest idempotentny, więc ponowne uruchomienie aktualizuje promocje i ich nie dubluje. Jego raport zawiera `selected`, `created`, `updated` i `rejected`, a kod wyjścia to 1, gdy cokolwiek odrzucono. Promocje produktów, które po ponownym scrapowaniu straciły cenę przed obniżką, zostają w sklepie, bo klucz nie ma uprawnienia `DELETE` dla `specific_prices`. Cena stała takiej promocji przesłania nową cenę bazową z `import_products.py`, więc produkt dalej pokazuje starą przekreśloną cenę, rabat i starą cenę promocyjną zamiast nowej ceny ze źródła.

   Strona produktu i listy produktów pokazują przy każdej promocji linię "Najniższa cena z 30 dni przed obniżką" z ceną sprzed obniżki. Uzasadnienie jest w `docs/adr/0011-promotions-omnibus.md`. Promocji nie odtwarza migawka ustawień z sekcji "Ustawienia sklepu", tylko ten krok.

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

Nowa tabela albo nowy klucz trafia do `tables.txt` lub `config-keys.txt` w tym samym PR, po sprawdzeniu, że nie zawiera danych osobowych ani sekretu. Eksport zapisuje tylko pozycje z "Listy ustawień" w ADR 0006, więc nie zawiera danych klientów, haseł, kluczy API ani wartości z `deploy/.env`. Klucz, który ustawia skrypt startowy z `deploy/init-scripts/` (mechanizm "Skrypt startowy" w ADR 0006), nie trafia na listę, bo `restore-settings.sh` działa po skrypcie i nadpisałby jego wartość starszą z eksportu.

### Kiedy eksportować

Po każdej zmianie ustawienia z listy. Konfigurujesz sklep na stosie odbudowanym z aktualnego `main`, a potem eksportujesz. Zawsze eksportujesz wszystko, nigdy jeden obszar. Zasady opisuje ADR 0006, sekcja "Jak zapisujemy zmiany ustawień".

### Jak eksportować

1. Zacznij od świeżego stosu z aktualnego `main`. Usuń stos razem z wolumenami, uruchom go ponownie jak w kroku 2 sekcji "Uruchomienie" i odtwórz ustawienia. Opcja `-v` usuwa wszystkie dane sklepu w tym stosie.

   ```bash
   docker compose -f deploy/compose.yaml down -v
   docker compose -f deploy/compose.yaml up -d --wait
   sh deploy/restore-settings.sh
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

## Struktura repozytorium

| Katalog | Zawartość |
|---|---|
| `shop/` | Kod sklepu, motyw i moduły własne, Dockerfile |
| `scraper/` | Scraper i jego testy |
| `scraper-results/` | Wyniki scrapowania w UTF-8 z adresami zdjęć i do 20 przykładowych zdjęć |
| `tests/` | Testy E2E w Playwright |
| `deploy/` | `compose.yaml` oraz skrypty instalacji, inicjalizacji danych, backupu i odtwarzania |
| `docs/` | Dziennik AI w `AI_LOG.md` i decyzje architektoniczne w `docs/adr/` |

## Testy E2E

Testy E2E piszemy w Playwright 1.65.1 w TypeScript. Projekt leży w `tests/` i ma własny `package.json`, a komendy z tej sekcji uruchamiamy z katalogu `tests/`. Potrzebny jest Node.js 20 lub nowszy i działający sklep z sekcji „Uruchomienie”.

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

Scenariusz z W4 to jeden test w `tests/scenario.spec.ts`. Każdy krok scenariusza to osobne `test.step()`, więc raport pokazuje kroki w kolejności. Kolejne kroki dopisujemy na końcu tego testu.

## Zespół

| Imię i nazwisko | GitHub |
|---|---|
| Bartosz Zambrzycki | [@Zambrzyckii](https://github.com/Zambrzyckii) |
| Mateusz Zbiciak | [@maatiZzz](https://github.com/maatiZzz) |
| Iga Pawłowska | [@czlowiek2650](https://github.com/czlowiek2650) |
| Oliwia Pawlędzio | [@SuperAkara](https://github.com/SuperAkara) |

## Sposób pracy

Zasady pracy z gałęziami, pull requestami i recenzjami opisuje [CONTRIBUTING.md](CONTRIBUTING.md). Każde użycie narzędzi AI zapisujemy w [docs/AI_LOG.md](docs/AI_LOG.md).

### Issues

Issues etapu 1 rozpisaliśmy na starcie projektu, idąc po kolei przez wymagania prowadzącego. Traktujemy je jako plan startowy, który aktualizujemy, bo wtedy trudno było ocenić, co okaże się problemem w trakcie pracy. Gdy zakres zadania się zmienia, osoba przypisana poprawia opis issue i dopisuje komentarz z powodem zmiany. Issue, które straciło sens, zamykamy jako „not planned” z komentarzem o powodzie i nie usuwamy go, żeby historia planu została czytelna. Nowe problemy zgłaszamy jako nowe issues, a każde zrealizowane issue kończy się scalonym PR-em.
