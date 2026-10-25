"""Stato di sessione che deve sopravvivere alla ricarica dell'addon.

Questo modulo non viene mai ricaricato da reload_addon: il codice di sessione e
la numerazione delle transazioni restano gli stessi, cosi' annullamento e
ripristino dei passi del piano continuano a funzionare dopo una ricarica.
"""
import uuid

SESSION = uuid.uuid4().hex[:8]
next_seq = [1]
