# ADR 0004 — Licenze delle fonti di dati e uso commerciale

> **Superato dalla v3 (15/12/2026).** Riguardava una fonte della v2 (Nominatim, Overpass, Overture, Common Crawl, OpenStreetMap) che la v3 non usa: il codice è stato tolto. Resta come storia della decisione.

**Data**: 15/12/2026 · **Stato**: **proposto**, da approvare dall'utente. Non è un parere legale:
prima di un uso commerciale serve la revisione di un avvocato. Le licenze sotto sono quelle
che l'autore ricorda e **vanno verificate** alla data di ogni release (colonna «Da verificare»).

## Contesto
Oggi il programma è uno strumento personale e locale. Se diventasse un prodotto commerciale
(servizio ospitato, elenchi ceduti ad altri) le licenze dei dati e le policy dei servizi
pubblici diventerebbero obblighi veri. Questo ADR fissa l'inventario e il modo di tenere i dati,
così la scelta resta aperta senza lavoro da rifare.

## Inventario
| Fonte | Licenza (da verificare) | Obblighi principali | Nota per l'uso commerciale |
|---|---|---|---|
| OpenStreetMap (Overpass) | ODbL 1.0 | Attribuzione «© OpenStreetMap contributors»; condivisione alla pari del database derivato se lo si distribuisce | Un elenco-prodotto richiede solo attribuzione; un database derivato ceduto è il caso grigio |
| Overture Maps, luoghi | CDLA Permissive 2.0 (altri temi: licenze diverse) | Attribuzione come da release | Controllare la licenza di ogni release e tema |
| Wikidata | CC0 | Nessuno | Nessun vincolo |
| Nominatim pubblico | ODbL sui dati; policy d'uso del servizio | Max 1 richiesta/s, User-Agent, niente uso intensivo | Per un servizio: istanza propria |
| Overpass pubblico | ODbL; policy d'uso | Uso moderato | Per un servizio: istanza propria o estratti locali |
| Common Crawl | Termini d'uso; i contenuti restano dei proprietari | Si estraggono fatti, non si ripubblicano testi | Come per i siti |
| Siti delle aziende | Diritti dei proprietari, `robots.txt`, termini | Solo contatti aziendali pubblici (GDPR) | Revisione legale su GDPR e diritto sui database |
| Claude API | Termini commerciali Anthropic | Chiave dell'utente | Con la chiave del cliente, i costi non passano da noi |

## Decisione proposta
1. **Nessun cambio ora**: l'uso resta personale e locale; le eccezioni di `robots.txt`
   (ADR 0001 e 0003) valgono solo così.
2. **Strati separabili**: ogni azienda tiene già l'elenco delle fonti (`sources`). Non si
   fondono mai i dati in modo che lo strato OSM non sia più distinguibile.
3. **Attribuzione** delle fonti nell'interfaccia (già presente) e, in futuro, negli
   export.
4. **Inventario in `reference/`**: quando serve, un file con licenza, testo di attribuzione e
   obbligo di condivisione per fonte, con data di verifica.
5. **Per un prodotto**: estratti OSM e dati Overture in locale (niente endpoint pubblici),
   geocoder proprio. Un geocoder commerciale a pagamento richiederebbe di cambiare il vincolo 3
   del contratto. Prima del lancio: revisione legale (ODbL sugli elenchi ceduti, GDPR).
6. **Alternativa più semplice**: restare «porta la tua chiave e i tuoi dati» (il programma gira
   dal cliente), che riduce gli obblighi di redistribuzione.

## Conseguenze
- Nessun codice cambia con questo ADR.
- Le decisioni 5 e 6 sono critiche (spese, vincoli del contratto) e restano all'utente.
