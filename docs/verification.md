# Weryfikacja z czystego klona (#20)

Przed odbiorem prowadzący klonuje repozytorium, uruchamia sklep według README, mierzy metryki i uruchamia skrypt walidacyjny. Każda osoba z zespołu robi to samo na swoim komputerze, bo na odbiorze każdy robi modyfikację na żywo na własnym laptopie.

## Jak

Stary stos zatrzymujemy z `-v`, bo nowy klon ma tę samą nazwę projektu Compose (`deploy`), a więc te same wolumeny i porty. Na Windowsie klon robimy w katalogu domowym WSL, a nie na `/mnt/c` (README, „Uruchomienie”).

```bash
docker compose -f deploy/compose.yaml down -v          # w starym katalogu
START=$(date +%s)
git clone https://github.com/Zambrzyckii/BiznesElektroniczny.git && cd BiznesElektroniczny
cp deploy/.env.example deploy/.env                      # i wpisz hasła oraz PS_WS_KEY
docker compose -f deploy/compose.yaml up -d --wait
sh deploy/init.sh
echo "czas od klonu: $(( $(date +%s) - START )) s"
```

Potem kontrole z README („Kontrole przed odbiorem”), Lighthouse desktop (`--only-categories=performance,accessibility`) i `npx playwright test` w `tests/` trzy razy. Testy E2E uruchamiamy na końcu, bo zamówienia z testów zmieniają stany.

## Wyniki

| Kryterium | Próg | Oliwia | Bartosz | Mateusz |
|---|---|---|---|---|
| data i commit `main` | | 2026-12-07, `ddbab43` | 2026-12-07, `ddbab43` | 2026-12-07, ddbab43 |
| system | | Windows, WSL2 (Ubuntu), Docker Desktop | EndeavourOS (Linux), Docker 29.9.2, Compose 5.6.1 | Fedora Linux 44 (Workstation Edition), Docker version 29.9.2, build 2.fc44 |
| czas od klonu do końca `init.sh` | < 15 min | 303 s | ok. 290 s (`up` 122 s, `init.sh` 162 s), zegarowo 1489 s z edycją `.env` | 256 s |
| `sh deploy/verify.sh` | same `OK` | All checks passed | All checks passed | All checks passed |
| `curl -sI http://localhost` | 301 | 301 | 301 | 301 |
| `npm run checks`: crawler | ≥ 200 stron, 0 błędów 4xx/5xx | 250 stron HTML, 305 zasobów, 0 błędów | 250 stron HTML, 416 zasobów, 0 błędów | 250 unique HTML pages, 305 assets, 0 errors |
| `npm run checks`: błędy JS | 0 | passed | passed | 0 |
| gitleaks | `no leaks found` | no leaks found | no leaks found | no leaks found |
| rozmiar `.git`, pliki > 10 MB | ≤ 200 MB, 0 | 3,9 MB, 0 | 3,9 MB, 0 | 3,9M, 0 |
| Lighthouse desktop | wydajność ≥ 60, dostępność ≥ 85 | 92, 93 | 100, 93 | 100, 93 |
| `npx playwright test` 3 razy | 3/3, każdy ≤ 5 min | 3/3, 27–28 s | 3/3, 19,1 s, 17,9 s, 16,8 s | 3/3: 27.1s, 25.7s, 25.8s |
