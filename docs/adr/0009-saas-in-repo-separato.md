# ADR 0009 — La versione SaaS sta in un repository privato separato

**Data**: 18/12/2026 · **Stato**: **accettato dall'utente** (discussione sulla pubblicazione come
portfolio, 18/12/2026). Il contratto è aggiornato nello stesso commit (sezione «Decisioni»).

## Contesto
Il repository della v3 diventa pubblico come portfolio. Più avanti l'autore vuole offrire il
programma anche come servizio in abbonamento (SaaS), con parti che non hanno senso o non devono
stare in un'app locale per una sola persona: account e accessi di più utenti, pagamenti, server
esposto su internet, gestione delle chiavi per conto degli utenti, limiti di spesa per utente.
Il contratto v3 vieta oggi alcune di queste cose per l'app locale (vincolo 13: server solo su
`127.0.0.1`; vincolo 7: la chiave solo in `.env`).

## Decisione
- La v3 pubblica resta la **versione self-hosted**: app locale, una persona, la sua chiave di
  Claude, i vincoli del contratto v3 invariati.
- La **versione SaaS** si sviluppa in un **repository privato separato**, con un suo contratto.
  Può riusare il codice della v3 (modello *open core*); le modifiche utili a entrambe nascono nel
  repository pubblico e da lì passano al SaaS, non il contrario.
- Nel repository pubblico non entrano codice, configurazione, segreti, nomi di dominio o documenti
  del SaaS.

## Alternative scartate
- **Un solo repository con un ramo o una cartella SaaS**: il codice privato finirebbe nella
  cronologia pubblica al primo errore di push, e i vincoli dell'app locale (server solo locale,
  chiave in `.env`) andrebbero riscritti con eccezioni.
- **Repository unico privato, nessuna versione pubblica**: si perde il portfolio.

## Conseguenze
- Nessuna modifica al codice ora. La licenza del repository pubblico va scelta tenendo conto di
  questa decisione.
- Quando nascerà il SaaS, il suo repository dichiara da quale versione della v3 parte.
