# Copy Carbon — deploy (organizer-only)

Controllo rapido dell'istanza esposta. **Non** fa parte dell'handout dei
giocatori: resta nel repo come strumento organizzatori.

L'istanza è un container dell'immagine `wpctf2026-challenges:copy-carbon`
(buildata da `../build.sh`), che contiene la **flag reale** presa da
`../flag.txt` nel file `/reports/maintenance_report.txt`. I giocatori si
collegano in TCP ed eseguono la loro catena open/read/write contro di essa.

## Accendere / spegnere

```bash
cd deploy

./instance.sh up          # avvia sulla porta 9999 (raggiungibile in LAN)
./instance.sh up 1337     # avvia su una porta diversa
./instance.sh status      # è accesa? su quale porta?
./instance.sh logs        # segui i log (Ctrl-C per staccarti)
./instance.sh down        # spegni e rimuovi il container
./instance.sh restart     # down + up
./instance.sh rebuild     # ribuilda l'immagine (dopo che cambi flag.txt) + up
```

## Opzioni

Variabili d'ambiente opzionali:

| Var    | Default   | Effetto                                                        |
|--------|-----------|----------------------------------------------------------------|
| `PORT` | `9999`    | porta host esposta                                             |
| `BIND` | `0.0.0.0` | indirizzo host; `127.0.0.1` la tiene **solo locale** (non LAN) |

Esempi:

```bash
PORT=1337 ./instance.sh up          # porta 1337
BIND=127.0.0.1 ./instance.sh up     # solo in locale, non esposta ai colleghi
```

## Note

- Se cambi la flag (`../flag.txt`), rigenera l'immagine: `./instance.sh rebuild`.
  Altrimenti l'istanza continua a servire la vecchia flag.
- `up` builda l'immagine automaticamente solo se manca; per forzare il rebuild
  usa `rebuild`.
- Richiede `docker` (o `podman`) utilizzabile dall'utente corrente.
- Verifica veloce lato giocatore: `nc <host> <porta>` deve mostrare il menu
  `=== Copy Carbon backup console ===`.
