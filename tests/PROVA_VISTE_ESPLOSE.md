# Prova a mano delle viste esplose (0.11.2)

I test dell'installer (`FreeCADCmd.exe`) girano senza interfaccia grafica: per le viste
esplose verificano solo che senza GUI arrivi un errore chiaro. Questa prova si fa una
volta in FreeCAD 1.1, aperto normalmente, con Claude collegato.

## 1. Assieme di prova (in chat)

> Crea un documento nuovo con tre Body: Flangia (anello Ø80/Ø30, alto 10 mm), Ruota
> (anello Ø50/Ø30, alto 8 mm) e Perno (cilindro Ø30, alto 30 mm). Fai un assieme
> "Gruppo" con i tre pezzi, fissa la Flangia, Ruota appoggiata sopra la Flangia con un
> vincolo Revolute sul foro, Perno coassiale con un Fixed sul fondo della Flangia.

## 2. Vista esplosa automatica

> Crea una vista esplosa automatica lungo Z con gioco 10 mm ed etichette numero_nome,
> poi fammi lo screenshot isometrico della vista esplosa.

Atteso:
- Spostamenti riportati: Perno +20 mm e Ruota +50 mm. La Flangia è il pezzo fisso.
- `interferences` vuoto.
- Nello screenshot i pezzi sono separati e uniti dalle linee tratteggiate di esplosione.
- Ogni pezzo ha un'etichetta («1 - Flangia», «2 - Perno», «3 - Ruota») con la linea di
  richiamo.
- Dopo lo screenshot, nella finestra di FreeCAD l'assieme è montato e non ci sono
  etichette.
- L'elenco Modifica → Annulla non contiene la foto.

## 3. Vista nativa di FreeCAD

Nell'albero, dentro l'assieme, apri «Exploded Views» e fai doppio clic su
«Vista esplosa».
- Si apre il pannello di FreeCAD con gli spostamenti e l'assieme esploso.
- Chiudi con **Annulla**: l'assieme torna montato.

## 4. Tavola esplosa

> Fai la tavola d'assieme con la vista esplosa nell'isometrica, pallini con le
> etichette e la colonna Zona nella distinta. Poi lo screenshot della tavola.

Atteso:
- L'isometrica è esplosa; le viste Front e Top sono montate.
- I pallini hanno il riquadro rettangolare con «1 - Flangia» ecc. e puntano ai pezzi
  esplosi.
- La distinta ha la colonna Zona, con lo stesso riferimento (es. D5) del riquadro del
  foglio in cui sta la punta del pallino.

## 5. Modifica e cancellazione

> Cambia l'etichetta del Perno in "Perno Ø30" e aggiungi una rotazione di 30° attorno
> a Z alla Flangia.

Atteso: le altre etichette restano uguali.

> Elimina la vista esplosa (prima l'anteprima).

Atteso:
- Con la tavola presente la cancellazione è rifiutata, perché la tavola usa la vista.
- Dopo `delete_drawing`, l'anteprima elenca la vista e i suoi spostamenti; con la
  conferma, la vista viene eliminata.

Se un punto non torna, copia la risposta di Claude e il Report view di FreeCAD.
