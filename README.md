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

Gdy sklep jest uruchomiony, włącz Webservice API i zaimportuj kategorie oraz produkty (skrypty Pythona wymagają zależności z `scraper/requirements.txt`). Wszystkie trzy polecenia czytają `PS_WS_KEY` (32 znaki alfanumeryczne), a skrypty importu także `PS_SHOP_URL` (domyślnie `http://localhost:8080`), najpierw ze zmiennych środowiskowych powłoki, a w razie ich braku bezpośrednio jako zwykły tekst z `deploy/.env` — lokalnie wystarczy więc zapisać klucz w `deploy/.env` bez ręcznego `export`.

1. Włącz Webservice i nadaj kluczowi minimalne uprawnienia (`categories` i `products`: `GET`, `POST`, `PUT`; `stock_availables`: `GET`, `PUT`; `tax_rule_groups`, `tax_rules`, `taxes`: `GET`). Skrypt odrzuca klucze inne niż 32 znaki alfanumeryczne oraz przykładową wartość z `deploy/.env.example`:

   ```bash
   ./deploy/setup-webservice.sh
   ```

2. Zaimportuj kategorie z `scraper-results/categories.json` (obsługuje flagi `--categories` i `--shop-url`):

   ```bash
   python scraper/import_categories.py
   ```

3. Zaimportuj produkty z `scraper-results/products.json` z cenami netto/VAT, wagą i stanami magazynowymi (obsługuje flagi `--products`, `--shop-url` i `--stock-seed`, domyślnie `42`):

   ```bash
   python scraper/import_products.py
   ```

Wszystkie trzy polecenia są idempotentne i można je uruchamiać wielokrotnie. Produkty są dopasowywane po polu `reference` (`DK-<id>`), a stany magazynowe są losowane deterministycznie w zakresie `0..10`.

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
