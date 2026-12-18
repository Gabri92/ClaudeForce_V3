# Analisi di CLAUDE.md e REGOLE.md

> **Nota v2 (12/12/2026)**: questo documento contiene l'analisi della v1 e resta valido per le
> scelte che la v2 ha ereditato (fonti, GDPR, scraping educato, fasce, cancellazioni). Le
> motivazioni della v2 (Consulente, NACE, architettura ibrida, mockup, rischi, roadmap) sono nella
> lavagna di progetto (documento privato dell'autore, non incluso); le decisioni prese
> sono riassunte in CLAUDE.md, sezione «Decisioni già prese».

Stato: proposta, nessuna modifica ancora applicata a CLAUDE.md o REGOLE.md.
Come usarlo: si discute un punto alla volta; per ognuno si annota la decisione nella riga **Decisione**.

[REGOLE.md](REGOLE.md) contiene solo il titolo. In [CLAUDE.md](CLAUDE.md) le sezioni "Vincoli", "Per provarlo", "Test" e "Come lavori" sono vuote o appena iniziate.

---

## 1. Buchi che bloccano l'implementazione

### 1.1 Fonte dei dati sulle aziende
"Prende le aziende dell'area dalla mappa" non dice da dove vengono.
- Opzioni realistiche: OpenStreetMap/Overpass (gratuito), Google Places (a pagamento), registri camerali o Registro Imprese, directory come le Pagine Gialle.
- **Proposta**: OpenStreetMap come fonte iniziale (gratis e legale), con un'interfaccia sostituibile.
- Da decidere: quale fonte, e se esiste un budget per le API.
- **Decisione**: DECISO. Ricerca globale a più fonti gratuite, nessuna API a pagamento (niente Google Places, HERE, TomTom, Mapbox, Hunter/Apollo ecc.).
  - Fonti: OpenStreetMap (Overpass), Overture Maps, Foursquare Open Source Places, Wikidata, registri societari aperti per paese (aggiunti solo dove servono), scoperta dal web (Common Crawl, ricerca per parole chiave con metodi gratuiti).
  - Ogni fonte è un modulo con la stessa interfaccia, sostituibile e aggiungibile senza toccare il resto.
  - L'area si divide in celle; si salvano le celle già cercate con data, per riprendere e aggiornare solo ciò che è vecchio.
  - Deduplicazione per dominio del sito, nome normalizzato e distanza tra coordinate.
  - Filtro economico (regole) prima della valutazione approfondita.
  - Cache permanente di ogni risposta e pagina letta; scraping educato (robots.txt, limiti di frequenza, un accesso per dominio alla volta).
  - Paesi iniziali: Spagna, Italia, Paesi Bassi, Germania, Svizzera, Regno Unito, USA. L'elenco deve restare modificabile: paesi aggiungibili e rimovibili da configurazione, senza toccare il codice.
  - Nota sui registri societari (dalla mia conoscenza, da verificare in fase di sviluppo): la copertura aperta è molto diversa da paese a paese. Regno Unito (Companies House) e Svizzera (Zefix) sono i più accessibili; Paesi Bassi parziale; Spagna, Italia, Germania e USA sono più frammentati o a pagamento. Dove non c'è un registro aperto, per quel paese valgono solo le altre fonti (OSM, Overture, Foursquare, Wikidata, Common Crawl).

### 1.2 Come si "cerca sul web"
- Servono un motore di ricerca (con API o no) e una scelta su come leggere le pagine.
- "Meno dipendenze possibili" va in conflitto: la ricerca web richiede quasi sempre un'API o uno scraper.
- **Proposta**: elencare le dipendenze ammesse (client HTTP, parser HTML, libreria per il database).
- **Decisione**: DECISO. Nella prima versione nessun motore di ricerca (né Google, né SearXNG): scrapare i motori viola il vincolo n.1 e le API ufficiali sono a pagamento.
  - Scoperta: le fonti del punto 1.1 più Common Crawl (indice per dominio/paese, poi filtro per parole chiave sul testo delle pagine).
  - Arricchimento: il Ricercatore legge direttamente il sito di ogni azienda (contatti, chi siamo, servizi), rispettando robots.txt.
  - Il motore di ricerca resta un modulo opzionale, spento di default, con la stessa interfaccia delle altre fonti, da aggiungere solo se la copertura risulta insufficiente.
  - Dipendenze ammesse: ancora da elencare quando si sceglie il linguaggio (punto 4.4).

### 1.3 Chi fa la comparazione e come (Analista)
L'Analista deve valutare l'aderenza. Strade possibili:
- regole e keyword;
- un LLM (Claude API);
- embedding.

Mancano:
- la **scala dell'aderenza** (0-100? alta/media/bassa/minima?) e le soglie per le pagine della dashboard;
- i **criteri di punteggio** (settore, dimensione, tecnologie, distanza);
- il formato della **motivazione**: proposta di salvare una frase che spiega perché l'azienda è adatta.
- **Decisione**: DECISO (restano due dettagli minori, in fondo). Approccio ibrido con LLM: regole e keyword scartano subito i casi evidenti (filtro economico), l'LLM valuta solo le aziende restanti. L'uso dell'API LLM a pagamento è ammesso per l'Analista (l'esclusione delle API a pagamento riguarda le fonti di dati).
  - Le aziende scartate dalle regole NON vengono cancellate: vanno nella sezione "bassa aderenza" con il motivo dello scarto.
  - Scala: punteggio 0-100 con quattro fasce per le pagine della dashboard: 75-100 alta, 50-74 media, 25-49 bassa, 0-24 minima (sezione apposita).
  - Criteri: corrispondenza tra servizi del profilo e bisogni dell'azienda, settore, dimensione adatta, vicinanza geografica, segnali di bisogno (es. sito datato, assenza di una certa competenza). Pesi impostabili dall'utente nel profilo, inizialmente uguali.
  - Motivazione: due o tre frasi che spiegano il punteggio, più l'elenco dei criteri che hanno pesato di più.
  - Controllo costi: tetto massimo di spesa LLM per ricerca, impostabile; al raggiungimento si ferma e salva ciò che ha già valutato.
  - LLM: API di Claude, con la chiave personale dell'utente. Il modello è un parametro di `config.toml`, non scritto nel codice.
  - Tetto di spesa predefinito: 10 euro per ricerca, modificabile.
  - Modello predefinito: Haiku 5.5 (`claude-haiku-5-5`), il più economico, per la valutazione di massa; sostituibile da `config.toml` con uno più capace (es. Sonnet 5.5, `claude-sonnet-5-5`).

### 1.4 Come si legge il profilo
- LinkedIn vieta lo scraping, in contraddizione col vincolo n.1.
- **Proposta**: l'utente carica un PDF esportato da LinkedIn, oppure incolla il testo, oppure indica l'URL del portfolio.
- Serve uno **schema del profilo** (competenze, settori, servizi, tariffe, lingue, zona di lavoro).
- La **chat integrata** deve dire quando si attiva (es. mancano campi obbligatori).
- **Decisione**: DECISO. Nessuno scraping di LinkedIn. Tre ingressi, combinabili:
  1. PDF del profilo LinkedIn ("Salva come PDF");
  2. testo incollato;
  3. URL del portfolio (sito pubblico, letto con lo scraping educato già deciso).
  - L'LLM compila lo schema del profilo (competenze, settori, servizi, tariffe, lingue, zona di lavoro); l'utente lo modifica nella dashboard.
  - Campi obbligatori per avviare una ricerca: servizi offerti, settori di interesse, zona di lavoro.
  - La chat integrata si attiva solo quando mancano campi obbligatori e chiede solo quelli.

### 1.5 Database
Non sono indicati il tipo (proposta: SQLite) né lo schema.
- Tabelle minime: `aziende`, `contatti`, `ricerche`, `profilo`.
- Campi per azienda: nome, indirizzo, coordinate, sito, LinkedIn, contatti, punteggio, motivazione, fonte, data di rilevamento, stato.
- Mancano la **deduplicazione** (stessa azienda in due ricerche) e l'**aggiornamento** dei dati vecchi.
- **Decisione**: DECISO. SQLite (un solo file, nessun server).
  - Tabelle:
    - `aziende`: nome, indirizzo, coordinate, sito, LinkedIn, settore, dimensione, fonti, data di rilevamento, punteggio, fascia, motivazione, stato (`nuova`, `contattata`, `archiviata`, `contatto mancante`).
    - `contatti`: collegati all'azienda; tipo (email, telefono, modulo web, LinkedIn), valore, pagina di provenienza.
    - `ricerche`: area, filtri, data, costo LLM, numero di aziende trovate.
    - `celle_cercate`: cella, fonte, data.
    - `profilo`: dati del freelance, con cronologia delle modifiche.
    - `cache`: risposte e pagine già lette, con data.
  - Deduplicazione: un'azienda trovata in più fonti o ricerche resta una sola riga; si riconosce dal dominio del sito, poi da nome e posizione; le fonti si uniscono in un elenco.
  - Aggiornamento: i dati più vecchi di 6 mesi si ricontrollano alla ricerca successiva; il punteggio precedente resta nella cronologia.
  - Nessuna cancellazione: l'applicazione non esegue mai `DELETE` sulle aziende; un'azienda non più interessante cambia solo stato o fascia.

---

## 2. Contraddizioni e punti ambigui

### 2.1 "Trovare sempre un contatto"
A volte non esiste una email pubblica. **Proposta**: l'azienda viene salvata comunque con stato "contatto mancante" e una ricerca ulteriore, senza scartarla (coerente con "non cancellare mai").
- **Decisione**: DECISO.
  - Il Ricercatore cerca in questo ordine: email sul sito (pagina contatti, footer, "chi siamo"), modulo di contatto, telefono, pagina LinkedIn dell'azienda.
  - Sono contatti validi anche modulo web e telefono, non solo l'email.
  - Se non trova nulla l'azienda viene salvata con stato `contatto mancante`; la ricerca del contatto si ritenta alla ricerca successiva.
  - Le aziende `contatto mancante` hanno una pagina apposita nella dashboard.
  - Il "sempre" del contratto diventa: ogni azienda ha un contatto oppure uno stato esplicito che dice perché manca.

### 2.2 "Non cancellare mai"
Vale anche per ricerche e modifiche dell'utente? Come si distingue "archiviata" da "bassa aderenza"?
- **Decisione**: DECISO.
  - Protetti: aziende, contatti, punteggi storici e ricerche. Il codice non esegue mai `DELETE` su queste tabelle. Le modifiche al profilo si salvano con cronologia.
  - *Bassa aderenza*: giudizio dell'Analista (fascia 0-24); cambia se la valutazione cambia.
  - *Archiviata*: scelta dell'utente ("non mi interessa"), indipendente dal punteggio; nascosta dalle pagine normali ma consultabile e ripristinabile.
  - Un'azienda archiviata che ricompare in una ricerca successiva non viene riproposta come nuova e mantiene lo stato.
  - Unica eccezione: la cache (pagine e risposte) si può ripulire perché ricostruibile; va scritto esplicitamente nel contratto.

### 2.3 Filtri
Quali sono? Settore, dimensione, numero di dipendenti, fatturato, tecnologie, distanza? Per ognuno: obbligatorio o no, e se si applica prima o dopo la ricerca.
- **Decisione**: DECISO.

  | Filtro | Obbligatorio | Quando si applica |
  |---|---|---|
  | Area geografica | Sì | Prima: decide dove cercare |
  | Settore / categoria | No | Prima, sulle categorie delle fonti; poi riconfermato dopo la lettura del sito |
  | Parole chiave | No | Dopo, sul testo del sito |
  | Dimensione (micro, piccola, media, grande) | No | Dopo, stimata dal sito e dai registri dove esistono |
  | Tecnologie usate | No | Dopo, rilevate dal sito |
  | Lingua del sito | No | Dopo |
  | Solo aziende con sito web | No | Prima, sui dati delle fonti |
  | Distanza dal punto scelto | No | Prima, dal raggio sulla mappa |

  - I filtri applicati "dopo" non scartano le aziende: abbassano il punteggio o le mettono in "bassa aderenza".
  - Fatturato e numero di dipendenti non sono filtri, perché le fonti gratuite quasi non hanno questi dati.

### 2.4 Mappa
Serve un componente web (Leaflet/OSM). L'area si disegna come poligono o raggio? La barra di ricerca fa geocoding?
- **Decisione**: DECISO.
  - Componente: Leaflet con tile OpenStreetMap (gratuito, senza chiave API); rispettare la policy delle tile pubbliche (uso moderato, attribuzione visibile).
  - Selezione dell'area, tre modi che producono la stessa cosa (un'area GeoJSON):
    1. cerchio: punto più raggio (dà anche il filtro "distanza");
    2. rettangolo o poligono disegnato sulla mappa;
    3. barra di ricerca con geocoding (Nominatim, gratuito, max una richiesta al secondo) che restituisce i confini, restringibili poi.
  - Tetto sulla dimensione dell'area: circa 50 km di raggio o equivalente, con avviso; l'utente può dividere in più ricerche.
  - Prima della valutazione la dashboard mostra quante aziende sono nell'elenco grezzo e il costo LLM stimato, e chiede conferma.

### 2.5 Esecuzione
Ricerca sincrona o in background? Numero massimo di aziende per ricerca? Come si vede l'avanzamento? Con centinaia di aziende può durare minuti.
- **Decisione**: DECISO.
  - In background: la ricerca è un lavoro separato; la dashboard resta usabile e mostra l'avanzamento (fonte in corso, aziende trovate, lette, valutate, costo LLM finora).
  - Fasi con salvataggio immediato: 1) elenco grezzo dalle fonti, 2) lettura dei siti, 3) valutazione. Le aziende compaiono in dashboard man mano.
  - Ripresa: dopo chiusura o errore la ricerca riparte da dove era arrivata (celle cercate e cache).
  - Annullamento: pulsante per fermare; ciò che è già salvato resta.
  - Limite: 500 aziende da valutare con l'LLM per ricerca (modificabile), oltre al tetto di spesa. Le restanti restano nell'elenco grezzo con stato `da valutare` e si possono valutare in seguito.
  - Una ricerca alla volta nella prima versione.

### 2.6 Utenti
Un solo utente locale o più utenti con login? Presunto: uno solo e locale.
- **Decisione**: DECISO. Un solo utente, locale.
  - L'applicazione gira sul computer dell'utente; la dashboard si apre su `localhost`, raggiungibile solo da lui.
  - Nessun login né gestione di account; profilo unico.
  - Più utenti o accesso da remoto sarebbero un'estensione da progettare a parte; lo schema del database non lo impedisce.
- Nota per il contratto: aggiungere lo stato `da valutare` all'elenco degli stati dell'azienda (punto 1.5).

---

## 3. Vincoli (il punto 2 è vuoto)

Candidati da aggiungere:
- rispettare `robots.txt`, User-Agent identificabile, limite di frequenza delle richieste;
- **GDPR**: i contatti di persone fisiche sono dati personali. Salvare solo contatti aziendali generici (info@, pec@) o anche nominativi? Per quanto tempo?
- niente invio automatico di messaggi ai contatti trovati (solo ricerca);
- chiavi API mai nel codice, ma in `.env`;
- se un'azienda non è leggibile la ricerca continua e l'errore viene registrato.
- **Decisione**: DECISO. Vincoli da scrivere nel contratto:
  1. Scraping solo dove è permesso: rispetto di `robots.txt` e dei termini d'uso, User-Agent identificabile, un solo accesso alla volta per dominio con pausa tra le richieste. Se un sito non lo permette non lo si legge e l'azienda resta con i dati delle fonti.
  2. Niente scraping di LinkedIn né dei motori di ricerca.
  3. Niente API di dati a pagamento. L'unica API a pagamento ammessa è quella dell'LLM per l'Analista, sempre sotto il tetto di spesa.
  4. GDPR: si salvano solo contatti aziendali pubblici (info@, contatti@, pec, telefono, modulo web). Niente nominativi di persone fisiche né email personali.
  5. Nessun invio automatico: il programma non scrive né chiama mai le aziende.
  6. Nessuna cancellazione di aziende, contatti e punteggi (eccezione: la cache, punto 2.2).
  7. Segreti fuori dal codice: la chiave dell'LLM in un file `.env`, escluso da qualsiasi commit.
  8. Errori non bloccanti: se un'azienda o un sito non si legge, l'errore si registra e la ricerca continua.
  9. Rispetto delle fonti aperte: attribuzione di OSM e delle altre fonti nella dashboard, uso moderato di Overpass e Nominatim.

---

## 4. Sezioni da completare

### 4.1 Per provarlo
Comando di avvio e un esempio completo: zona piccola, 3 filtri, risultato atteso.
- **Decisione**: DECISO. Tutto dall'interfaccia, tranne la chiave LLM.
  - Avvio: creare l'ambiente e installare le dipendenze (`pip install -r requirements.txt`); copiare `.env.example` in `.env` e inserire la chiave dell'LLM; avviare con `uvicorn` e aprire `http://localhost:8000`.
  - La chiave dell'LLM sta solo nel file `.env` (nessuna pagina "Impostazioni" per inserirla).
  - Nessun file di profilo di esempio da caricare a mano: il profilo si crea dalla pagina "Profilo" (schede: carica PDF, incolla testo, indica URL del portfolio), con campi modificabili e chat per i campi obbligatori mancanti.
  - Esempio completo: caricare il profilo, scegliere sulla mappa una zona piccola (cerchio di ~2 km), impostare 2-3 filtri, avviare e confermare la stima.
  - Risultato atteso: dopo qualche minuto la dashboard mostra le aziende ordinate per punteggio, ognuna con contatto o stato `contatto mancante`, motivazione e fonte; nessuna azienda cancellata; costo LLM entro il tetto.
  - Modalità demo: pulsante "Carica dati di esempio" nell'interfaccia; inserisce un profilo fittizio e aziende già valutate con un LLM simulato, per provare pagine e filtri senza chiave né rete. Anche i test usano l'LLM simulato.
  - Zona di prova: Città metropolitana di Barcellona (confini da geocoding). È molto più grande del cerchio di ~2 km previsto: per l'esempio servono filtri stretti (settore + solo con sito web) e il tetto di 500 aziende valutate dall'LLM; l'elenco grezzo resterà ampio e il resto va in `da valutare`. I test automatici non usano questa zona ma dati di esempio piccoli.
  - Nota: i siti saranno in spagnolo e catalano; il filtro "lingua del sito" e la lettura dell'LLM devono gestirle.

### 4.2 Test che devono passare
Proposte:
1. nessuna azienda viene mai cancellata;
2. ogni azienda salvata ha almeno un contatto o lo stato "mancante";
3. lo scraping rispetta `robots.txt`;
4. lo stesso input produce lo stesso ordinamento;
5. il profilo modificato dall'utente viene salvato.
- **Decisione**: DECISO. Tutti eseguibili senza rete e senza chiave (LLM e fonti simulati):
  1. Nessuna cancellazione: dopo ricerca, nuova ricerca, archiviazione, ripristino, il numero di aziende, contatti e punteggi non diminuisce.
  2. Ogni azienda salvata ha almeno un contatto oppure lo stato `contatto mancante`.
  3. robots.txt: un sito che vieta l'accesso non viene letto; l'azienda resta con i dati delle fonti.
  4. Scraping educato: mai più di un accesso alla volta per dominio, con la pausa prevista.
  5. Deduplicazione: la stessa azienda da due fonti diventa una sola riga con le fonti unite.
  6. Stessi dati in ingresso, stesso ordine e stesse fasce.
  7. I punteggi 0-24 finiscono nella sezione "bassa aderenza", non vengono scartati.
  8. Tetto di spesa e limite aziende: la ricerca si ferma, salva ciò che ha valutato e lascia il resto `da valutare`.
  9. Ripresa: una ricerca interrotta riparte senza rifare le celle già cercate.
  10. Profilo: le modifiche si salvano con cronologia; senza i campi obbligatori la ricerca non parte.
  11. GDPR: nessun nominativo di persona né email personale viene salvata.
  12. Un'azienda archiviata che ricompare non viene riproposta come nuova.
  13. La chiave dell'LLM non compare nel codice né nei log.

### 4.3 Come lavori
Esempi: piano prima del codice, passi piccoli, commit frequenti, nessuna dipendenza nuova senza chiedere, domande invece di assunzioni.
- **Decisione**: DECISO.
  1. Leggere CLAUDE.md ogni volta che si pianifica. CLAUDE.md rimanda a REGOLE.md, STRUTTURA.md e CONVENZIONI.md, che vanno letti con lui.
  2. Piano breve prima del codice per ogni parte (Ricercatore, Analista, Gestore database, Dashboard), ma SENZA attendere il via libera: si procede in autonomia. **Aggiornato**: non ci si ferma a ogni passo; ci si ferma solo per le decisioni critiche (vedi sotto).
  3. Una parte alla volta, nell'ordine database → fonti e Ricercatore → Analista → dashboard, ognuna con i suoi test funzionanti prima della successiva.
  - **Decisioni critiche** (qui si blocca e si chiede):
    - aggiungere una nuova libreria o dipendenza;
    - introdurre un'API o servizio a pagamento, o scegliere tra a pagamento e alternativa gratuita;
    - qualsiasi cosa che violi o richieda di cambiare un vincolo del contratto (scraping, GDPR, cancellazioni, spese);
    - cambiare lo schema del database in modo non compatibile con i dati già salvati;
    - azioni esterne o irreversibili (installare software, richieste a servizi esterni non previsti, push o pubblicazioni);
    - ambiguità nel contratto che cambia il comportamento visibile all'utente e non ha un default ovvio.
  - Per tutto il resto (scelte di implementazione, nomi, struttura interna, dettagli reversibili) si decide in autonomia e si annota la scelta nel riepilogo di fine parte.
  4. Test insieme al codice, tra quelli del punto 4.2.
  5. Nessuna dipendenza nuova senza chiedere, oltre a quelle ammesse (punto 4.4).
  6. Domande invece di assunzioni se qualcosa nel contratto non è chiaro, ma solo per le decisioni critiche sopra; per i dettagli reversibili si sceglie e si annota.
  7. Niente azioni esterne senza avviso: non installare né eseguire nulla di esterno e non fare richieste a servizi esterni senza dirlo; per le prove si usano dati simulati.
  8. Commit solo su richiesta, con messaggi chiari, uno per passo concluso.
  9. A fine di ogni parte: riepilogo di cosa è fatto, cosa è testato e cosa no, con i problemi trovati.
  10. Struttura del progetto e architettura: definite in STRUTTURA.md e CONVENZIONI.md (da scrivere, vedi sotto), non nel contratto.
- Nuovi file da creare: STRUTTURA.md (struttura del progetto) e CONVENZIONI.md (architettura e convenzioni di codice). Il contratto ne riporta i riferimenti.

### 4.4 Stack
TypeScript o Python va scelto ora, perché cambia il resto. **Proposta**: Python (FastAPI o http.server) con SQLite e HTML/JS semplice.
- **Decisione**: DECISO. Python + FastAPI, SQLite, HTML/JS semplice.
  - Dipendenze ammesse: FastAPI + Uvicorn (server), httpx (client HTTP), selectolax o BeautifulSoup (HTML), anthropic (LLM dell'Analista), pypdf (PDF del profilo), pytest (test); lato browser Leaflet da file locale.
  - Tutto il resto è libreria standard (`sqlite3`, `urllib.robotparser`, ecc.).
  - Ogni dipendenza nuova va chiesta prima.
  - Chiude anche il punto 1.2: elenco delle dipendenze ammesse.
  - Ancora aperto: modello LLM e valore predefinito del tetto di spesa (punto 1.3).

---

## 5. Cosa mettere in REGOLE.md

Il file è vuoto. Le regole valgono per tutti i progetti, non solo questo. Esempi:
- lingua di commenti e messaggi (italiano?);
- stile del codice e convenzioni di nome;
- come vuoi i commit;
- dubbio: chiedere o scegliere un default?;
- non installare né eseguire nulla di esterno senza avviso;
- dove salvare dati e file temporanei.
- **Decisione**: DECISO.
  - Lingua: tutto ciò che riguarda la codebase è in inglese: nomi di cartelle, file, moduli, funzioni, variabili, tabelle e campi, commenti, messaggi di commit, testi di test. Per il resto (comunicazione con l'utente, documenti come CLAUDE.md, REGOLE.md, ANALISI.md, testi dell'interfaccia) si usa l'italiano.
  - Nel dubbio: chiedere. Nessun default scelto in autonomia.
  - Conseguenza: le bozze STRUTTURA.md e CONVENZIONI.md usano nomi italiani nel codice (`ricercatore`, `analista`, `gestore.py`, `aziende`, `contatti`, ...) e vanno tradotte in inglese. I nomi dei ruoli nel contratto restano in italiano.
  - Nomi nel codice (traduzione approvata):
    - ruoli: Ricercatore → `researcher`, Analista → `analyst`, Gestore database → `db_manager` (file `manager.py` nel modulo `database`), Dashboard → `dashboard`;
    - termini: fonti → `sources`, celle → `cells`, aziende/contatti/ricerche → `companies`/`contacts`/`searches`, profilo → `profile`, cache → `cache`;
    - stati: `new`, `to_evaluate`, `contacted`, `archived`, `contact_missing`;
    - fasce: `high`, `medium`, `low`, `minimal`;
    - i campi dei JSON passano in inglese (`name`, `address`, `score`, `rationale`, ...);
    - i testi mostrati all'utente nell'interfaccia restano in italiano.
  - Stile: formattazione e controlli con ruff (dipendenza di sviluppo, aggiunta all'elenco di 4.4), righe fino a 100 caratteri.
  - Già deciso altrove, da riportare in REGOLE.md: non installare né eseguire nulla di esterno senza avviso (4.3); dati e file temporanei in `data/`, fuori da git (STRUTTURA.md).

---

## Le cinque decisioni che sbloccano quasi tutto

1. **Fonte delle aziende**: OpenStreetMap va bene?
2. **Linguaggio**: Python o TypeScript?
3. **Valutazione dell'aderenza**: regole, LLM o entrambi?
4. **Profilo**: PDF/testo/URL al posto dello scraping di LinkedIn?
5. **Contatti**: solo aziendali o anche nominativi?
