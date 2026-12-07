# Odbiór etapu 1

Dokument prowadzi zespół przez przygotowanie stanowiska, prezentację i sprawdzenia prowadzącego. Komendy uruchamiamy z katalogu głównego repozytorium w powłoce `sh` (Linux, macOS albo WSL).

## 1. Oddanie wersji (najpóźniej 72 h przed spotkaniem)

Regulamin wymaga 48 h, zostawiamy dobę zapasu. Po tagu niczego nie scalamy.

- [ ] Wszystkie PR-y etapu scalone, CI na `main` zielone.
- [ ] Weryfikacja z czystego klona (#20) przeszła na najnowszym `main` u każdej osoby.
- [ ] Ponowny import przywrócił stany po testach, a `sh deploy/verify.sh` daje same `OK`.
- [ ] Dane ze sklepu źródłowego odświeżone najpóźniej tydzień przed odbiorem: scraper uruchomiony bez cache, a zmienione ceny lub zdjęcia trafiły do `scraper-results/` i do `images.zip` (prowadzący porównuje 10 losowych produktów ze sklepem źródłowym w dniu odbioru).
- [ ] Tag `etap1` na `main` i release z dołączonym `images.zip` (release `etap1` staje się „latest”, a `deploy/init.sh` pobiera zdjęcia z „latest”).
- [ ] Link `https://github.com/Zambrzyckii/BiznesElektroniczny/releases/latest/download/images.zip` pobiera archiwum.
- [ ] Konto testowe klienta: `klient.testowy@example.com`. Hasło trzymamy w menedżerze haseł zespołu, nie w repozytorium.
- [ ] Hasła z `deploy/.env` i panelu poza repozytorium (gitleaks: `no leaks found`).
- [ ] Każda osoba: co najmniej 3 scalone PR-y jako autor, 3 jako recenzent i 2 wpisy w `docs/AI_LOG.md`.
- [ ] Refleksja zespołu na końcu `docs/AI_LOG.md`.

## 2. Stanowisko (5–10 minut przed prezentacją)

| Co | Jak | Sprawdzenie |
|---|---|---|
| Sklep | `docker compose -f deploy/compose.yaml up -d --wait` | `docker compose -f deploy/compose.yaml ps`: `db`, `shop`, `mailpit` i `proxy` mają `healthy` |
| Dane | `sh deploy/init.sh` (jeśli sklep jest świeży) | `sh deploy/verify.sh`: same `OK` |
| Testy E2E | w `tests/`: `npm ci` i `npx playwright install chromium` (raz) | `npx playwright test --list` pokazuje scenariusz |

Karty przeglądarki, w tej kolejności:
1. Repozytorium na GitHubie (lista PR-ów, zakładka Actions).
2. https://localhost (sklep).
3. `https://localhost/<PS_FOLDER_ADMIN>/` (panel, zalogowany).
4. http://localhost:8025 (Mailpit).
5. `tests/playwright-report/index.html` (ostatni raport E2E).
6. `docs/AI_LOG.md` na GitHubie.

Okna terminala:
1. Logi sklepu: `docker compose -f deploy/compose.yaml logs -f shop`.
2. Komendy prezentacji (katalog główny repozytorium).
3. Katalog `tests/` do uruchomienia E2E.

Pliki otwarte w edytorze: `README.md`, `deploy/compose.yaml`, `deploy/proxy.conf`, `scraper/parsers.py`, `scraper/models.py`, `scraper/import_products.py`, `tests/scenario.spec.ts`, `docs/adr/`.

## 3. Prezentacja (do 10 minut)

| Czas | Część | Co pokazujemy | Kto |
|---|---|---|---|
| 0:00–2:00 | Repozytorium | issues, PR-y z review, CI, etykieta `ai-assisted`, ADR-y, AI_LOG | |
| 2:00–5:00 | Sklep oczami klienta | strona główna z banerem, menu, wyszukiwarka, karta produktu, koszyk, zamówienie z płatnością przy odbiorze, mail w Mailpit | |
| 5:00–7:00 | Architektura kontenerów | `deploy/compose.yaml`: proxy HTTPS, sklep, baza, Mailpit, wolumeny; przekierowanie 301 | |
| 7:00–9:00 | Ładowanie danych | scraper → `scraper-results/` → `deploy/init.sh` → import przez Webservice API | |
| 9:00–10:00 | Testy E2E na żywo | `npx playwright test` w `tests/`, raport | |

## 4. Sprawdzenia prowadzącego: gotowe kroki

### Darmowa dostawa (powyżej 2000 zł) i limit wagi (powyżej 50 kg)

Progi pokazujemy wariantem „Karton 125 szt. (25 kg)” produktu DK-303 (ADR 0012). Karton kosztuje 1623,75 zł i waży 25 kg, a `import_variants.py` zostawia w stanie co najmniej 3 kartony. Przewoźnicy z #35 mają zakres wagi od 0 do 50,000001 kg.

| Koszyk | Wartość | Waga | Oczekiwany wynik |
|---|---|---|---|
| 2 kartony DK-303 | 3247,50 zł | 50 kg | darmowa dostawa (koszt 0 zł), przewoźnik jest dostępny |
| 3 kartony DK-303 | 4871,25 zł | 75 kg | przy wyborze dostawy brak przewoźnika dla tego koszyka |

Koszyk zawiera wyłącznie kartony, bo każda dodatkowa sztuka przy 2 kartonach przekroczy zakres 50 kg. Karton znajdziemy w wyszukiwarce po nazwie produktu DK-303 albo po referencji wariantu:

```bash
docker compose -f deploy/compose.yaml exec -T db sh -c 'mariadb -u"$MARIADB_USER" -p"$MARIADB_PASSWORD" "$MARIADB_DATABASE"' <<'SQL'
SELECT pa.id_product, pl.name, pa.reference, sa.quantity
FROM ps_product_attribute pa
JOIN ps_product_lang pl ON pl.id_product = pa.id_product AND pl.id_shop = 1
  AND pl.id_lang = (SELECT CAST(value AS UNSIGNED) FROM ps_configuration WHERE name = 'PS_LANG_DEFAULT' LIMIT 1)
JOIN ps_stock_available sa ON sa.id_product_attribute = pa.id_product_attribute
WHERE pa.reference = 'DK-303-125';
SQL
```

Oczekiwany wynik: jeden wiersz z referencją `DK-303-125` i stanem co najmniej 3.

- Po pokazie: usuń kartony z koszyka (nie składaj zamówienia, żeby nie zmieniać stanów).

Karton jest rozwiązaniem tymczasowym (ADR 0012). Jeśli prowadzący go nie zaakceptuje, progi pokazujemy koszykiem z kilku zwykłych produktów. Listę generujemy po imporcie, bo ceny i stany zależą od danych:

```bash
docker compose -f deploy/compose.yaml exec -T db sh -c 'mariadb -u"$MARIADB_USER" -p"$MARIADB_PASSWORD" "$MARIADB_DATABASE"' <<'SQL'
SELECT p.id_product, pl.name, ROUND(p.price * (1 + t.rate / 100), 2) AS brutto, p.weight, sa.quantity
FROM ps_product p
JOIN ps_product_lang pl ON pl.id_product = p.id_product AND pl.id_shop = 1
  AND pl.id_lang = (SELECT CAST(value AS UNSIGNED) FROM ps_configuration WHERE name = 'PS_LANG_DEFAULT' LIMIT 1)
JOIN ps_stock_available sa ON sa.id_product = p.id_product AND sa.id_product_attribute = 0
LEFT JOIN ps_tax_rule tr ON tr.id_tax_rules_group = p.id_tax_rules_group AND tr.id_country = (SELECT id_country FROM ps_country WHERE iso_code = 'PL')
LEFT JOIN ps_tax t ON t.id_tax = tr.id_tax
WHERE p.active = 1 AND sa.quantity > 0
ORDER BY brutto DESC
LIMIT 15;
SQL
```

- Darmowa dostawa: dodaj kolejno produkty z góry listy w ilości ze stanu, aż wartość koszyka przekroczy 2000 zł. Oczekiwany wynik: koszt dostawy 0 zł.
- Limit wagi: posortuj tę samą listę po `p.weight DESC` i dodawaj produkty, aż waga przekroczy 50 kg. Oczekiwany wynik: przy wyborze dostawy brak przewoźnika dla tego koszyka.

### Przekierowanie HTTP na HTTPS

```bash
curl -sI http://localhost
```

Oczekiwany wynik: `HTTP/1.1 301 Moved Permanently` i `Location: https://localhost/`.

### Ponowny import (idempotencja, D2)

```bash
sh deploy/init.sh
sh deploy/verify.sh
```

Oczekiwany wynik: liczba produktów bez zmian, 0 duplikatów, raport importu pokazuje aktualizacje zamiast nowych produktów.

### Odtworzenie z kopii (D4, do 10 minut)

```bash
sh deploy/backup.sh
sh deploy/restore-backup.sh -y backups/<data-godzina>
```

Oczekiwany wynik: skrypt kończy się komunikatem `Restore finished in <czas>s`, a czas jest poniżej 600 s.

### Metryki

| Metryka | Komenda | Oczekiwany wynik |
|---|---|---|
| dane w bazie (W3) | `sh deploy/verify.sh` (po testach E2E najpierw `sh deploy/init.sh`, bo zamówienia z testów zmniejszają stany) | same `OK` |
| błędy HTTP i JS (W3) | `npm run checks` w `tests/` | 2 testy zielone |
| Lighthouse Performance (W3) | `npx lighthouse@13 https://localhost --preset=desktop --only-categories=performance --chrome-flags="--headless=new --ignore-certificate-errors"` | ≥ 60 |
| Lighthouse Accessibility (D1) | to samo z `--only-categories=accessibility` | ≥ 85 |
| testy E2E (W4) | `npx playwright test` w `tests/`, 3 razy | 3 z 3 zielone, każdy przebieg ≤ 5 min |
| sekrety (W1) | `docker run --rm -v "$PWD":/repo zricethezav/gitleaks:v8.30.1 git /repo --redact -v` | `no leaks found` |

## 5. Modyfikacja na żywo

Każda osoba pracuje na własnym komputerze, na sklepie uruchomionym lokalnie z wersji `etap1`.

```bash
git fetch --tags
git switch -c live/<login> etap1
```

- Zmiany robimy tylko na tej gałęzi i jej **nie wypychamy**. Wypchnięta gałąź zostaje w historii repozytorium i w skanie gitleaks.
- Do narzędzi AI wklejamy tylko kod i komunikaty błędów z zamaskowanymi hasłami (`***`). Nie wklejamy wyniku `docker compose config`, `docker inspect` ani `deploy/.env`.
- Po zadaniu wracamy: `git switch main` i `git branch -D live/<login>`.

Przykładowe zadania z regulaminu i gdzie zacząć:

| Zadanie | Gdzie |
|---|---|
| Próg darmowej dostawy 1500 zł | panel: Wysyłka → Preferencje (`PS_SHIPPING_FREE_PRICE`), pokaz w koszyku |
| Nowy atrybut w scraperze | `scraper/parsers.py`, `scraper/models.py`, test w `scraper/tests/` |
| Krok E2E dla strony Regulamin | `tests/scenario.spec.ts` |
| Zepsuta zmienna lub port w kontenerze | `deploy/compose.yaml`, `deploy/.env`, `docker compose -f deploy/compose.yaml logs <usługa>` |
| Treść lub link baneru | `shop/themes/dobrakaloria/templates/index.tpl`, potem `docker compose -f deploy/compose.yaml up -d --wait` |
| Nowy wariant produktu | panel: Katalog → Produkty → Kombinacje albo nowa krotka w `VARIANTS` w `scraper/import_variants.py` i `python scraper/import_variants.py` |
