"""Session state that must survive reloading the addon.

This module is never reloaded by reload_addon: the session code and the
transaction numbering stay the same, so rollback and restore of plan steps
keep working after a reload.
"""
import uuid

SESSION = uuid.uuid4().hex[:8]
next_seq = [1]
