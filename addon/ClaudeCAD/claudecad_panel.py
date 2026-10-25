"""Pannello "Piano ClaudeCAD": mostra il piano del documento attivo come albero.

- si aggiorna da solo (controllo ogni 700 ms della revisione del piano);
- clic su un passo: seleziona gli oggetti collegati nella vista 3D;
- menu contestuale: "Annulla da questo passo in poi..." con conferma e
  "Ripristina i passi annullati" (solo subito dopo un annullamento).
Il pannello compare in View -> Panels come gli altri pannelli di FreeCAD.
"""
import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

import claudecad_ops as ops

DOCK_NAME = "ClaudeCADPlan"
STATUS_LOOK = {
    "planned": ("○", "pianificato", "#808080"),
    "in_progress": ("⟳", "in corso", "#1f6fd1"),
    "done": ("✔", "eseguito", "#2e8b57"),
    "error": ("✖", "errore", "#c0392b"),
    "skipped": ("–", "saltato", "#a0a0a0"),
}

_dock = None


class PlanPanel(QtGui.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._shown_rev = object()
        self._doc_name = None
        layout = QtGui.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        self.title = QtGui.QLabel("Nessun piano")
        font = self.title.font()
        font.setBold(True)
        self.title.setFont(font)
        self.title.setWordWrap(True)
        layout.addWidget(self.title)
        self.tree = QtGui.QTreeWidget()
        self.tree.setColumnCount(1)
        self.tree.setHeaderHidden(True)
        self.tree.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.itemClicked.connect(self._select)
        layout.addWidget(self.tree)
        self.summary = QtGui.QLabel("")
        layout.addWidget(self.summary)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(700)

    # ------------------------------------------------------------ dati
    def refresh(self, force=False):
        try:
            rev = ops.plan_revision()
        except Exception as e:  # documento in chiusura o metadati illeggibili
            rev = ("?", str(e))
        if not force and rev == self._shown_rev:
            return
        self._shown_rev = rev
        self.tree.clear()
        doc = App.ActiveDocument
        self._doc_name = doc.Name if doc else None
        if doc is None:
            self.title.setText("Nessun documento aperto")
            self.summary.setText("")
            return
        try:
            view = ops._plan_view(doc, ops._load_plan(doc))["plan"]
        except Exception as e:
            self.title.setText(f"Piano illeggibile: {e}")
            return
        if view is None:
            self.title.setText(f"{doc.Label}: nessun piano")
            self.summary.setText("")
            return
        self.title.setText(f"Piano: {view['title']}")
        items = {}
        for s in view["steps"]:
            icon, text, color = STATUS_LOOK.get(s["status"], ("?", s["status"], "#000000"))
            item = QtGui.QTreeWidgetItem([f"{icon} {s['id']}  {s['title']}"])
            item.setData(0, QtCore.Qt.UserRole, s["id"])
            item.setForeground(0, QtGui.QBrush(QtGui.QColor(color)))
            tip = [f"Stato: {text}"]
            if s.get("objects"):
                tip.append("Oggetti: " + ", ".join(s["objects"]))
            if s.get("missing_objects"):
                tip.append("Oggetti non piu' presenti: " + ", ".join(s["missing_objects"]))
            if s.get("note"):
                tip.append("Nota: " + s["note"])
            item.setToolTip(0, "\n".join(tip))
            parent = items.get(s.get("parent"))
            if parent is not None:
                parent.addChild(item)
            else:
                self.tree.addTopLevelItem(item)
            items[s["id"]] = item
        for it in items.values():
            it.setExpanded(True)
        self.tree.expandAll()
        c = view["counts"]
        self.summary.setText(f"{c['done']} eseguiti, {c['in_progress']} in corso, "
                             f"{c['planned']} pianificati, {c['error']} in errore")
        if _dock is not None and not _dock.isVisible() and force is False and self._first_plan(doc):
            _dock.show()

    def _first_plan(self, doc):
        key = "_claudecad_shown_" + doc.Name
        if getattr(self, key, False):
            return False
        setattr(self, key, True)
        return True

    # ------------------------------------------------------------ azioni
    def _step_id(self, item):
        return item.data(0, QtCore.Qt.UserRole) if item else None

    def _select(self, item, _col=0):
        doc = App.ActiveDocument
        sid = self._step_id(item)
        if doc is None or sid is None:
            return
        try:
            step = ops._step(ops._load_plan(doc), sid)
        except Exception:
            return
        Gui.Selection.clearSelection()
        for name in step.get("objects", []):
            if doc.getObject(name) is not None:
                Gui.Selection.addSelection(doc.Name, name)

    def _menu(self, pos):
        item = self.tree.itemAt(pos)
        sid = self._step_id(item)
        menu = QtGui.QMenu(self)
        act_sel = menu.addAction("Seleziona gli oggetti del passo")
        act_back = menu.addAction(f"Annulla dal passo {sid} in poi..." if sid is not None
                                  else "Annulla dal passo... (clic su un passo)")
        act_sel.setEnabled(sid is not None)
        act_back.setEnabled(sid is not None)
        act_restore = menu.addAction("Ripristina i passi annullati")
        try:
            ok, info = ops.can_restore()
        except Exception as e:
            ok, info = False, str(e)
        act_restore.setEnabled(bool(ok))
        act_restore.setToolTip(info if not ok else f"rifa {info['operations']} operazioni")
        menu.setToolTipsVisible(True)
        run = getattr(menu, "exec", None) or menu.exec_  # PySide6 / PySide2
        menu.addSeparator()
        act_reload = menu.addAction("Ricarica ClaudeCAD (dopo un aggiornamento)")
        chosen = run(self.tree.viewport().mapToGlobal(pos))
        if chosen is act_reload:
            # dopo la chiusura del menu: la ricarica sostituisce anche questo pannello
            QtCore.QTimer.singleShot(0, _reload_from_menu)
        elif chosen is act_sel:
            self._select(item)
        elif chosen is act_back:
            self._rollback(sid)
        elif chosen is act_restore:
            self._restore()

    def _restore(self):
        box = QtGui.QMessageBox
        try:
            res = ops.restore_rolled_back_steps()
        except Exception as e:
            box.warning(self, "Piano ClaudeCAD", str(e))
            self.refresh(force=True)
            return
        App.Console.PrintMessage(f"ClaudeCAD: ripristinate {len(res['redone'])} operazioni "
                                 f"(passi {', '.join(res['restored_steps'])})\n")
        self.refresh(force=True)

    def _rollback(self, sid):
        box = QtGui.QMessageBox
        msg = (f"Annullare il passo {sid} e tutti i passi successivi?\n\n"
               "Il modello torna allo stato precedente all'avvio del passo; "
               "i passi tornano 'pianificati'.")
        if box.question(self, "Piano ClaudeCAD", msg, box.Yes | box.No, box.No) != box.Yes:
            return
        try:
            res = ops.rollback_to_step(sid, False)
        except PermissionError as e:
            again = box.question(self, "Piano ClaudeCAD",
                                 f"{e}\n\nAnnullare comunque anche le modifiche manuali?",
                                 box.Yes | box.No, box.No)
            if again != box.Yes:
                return
            try:
                res = ops.rollback_to_step(sid, True)
            except Exception as e2:
                box.warning(self, "Piano ClaudeCAD", str(e2))
                return
        except Exception as e:
            box.warning(self, "Piano ClaudeCAD", str(e))
            return
        App.Console.PrintMessage(f"ClaudeCAD: annullate {len(res['undone'])} operazioni "
                                 f"(passi {', '.join(res['reset_steps'])})\n")
        self.refresh(force=True)


def _reload_from_menu():
    import claudecad_rpc
    box = QtGui.QMessageBox
    mw = Gui.getMainWindow()
    try:
        res = claudecad_rpc.reload_addon()
    except Exception as e:
        box.warning(mw, "Piano ClaudeCAD", f"Ricarica non eseguita: {e}")
        return
    msg = f"ClaudeCAD ricaricato: {res['old_version']} -> {res['new_version']}."
    if res.get("warning"):
        msg += "\n\n" + res["warning"]
    if res["old_version"] != res["new_version"]:
        msg += ("\n\nSe e' cambiato anche il server MCP, chiudi l'app Claude con Quit "
                "e riaprila; poi usa una chat nuova.")
    box.information(mw, "Piano ClaudeCAD", msg)


def reinstall():
    """Dopo la ricarica del modulo: sostituisce il contenuto del pannello esistente."""
    global _dock
    mw = Gui.getMainWindow()
    existing = mw.findChild(QtGui.QDockWidget, DOCK_NAME)
    if existing is None:
        return install()
    old = existing.widget()
    if old is not None and hasattr(old, "timer"):
        old.timer.stop()
    existing.setWidget(PlanPanel(existing))
    if old is not None:
        old.deleteLater()
    _dock = existing
    return _dock


def install():
    """Crea il pannello agganciato a destra (una sola volta)."""
    global _dock
    mw = Gui.getMainWindow()
    existing = mw.findChild(QtGui.QDockWidget, DOCK_NAME)
    if existing is not None:
        _dock = existing
        return _dock
    _dock = QtGui.QDockWidget("Piano ClaudeCAD", mw)
    _dock.setObjectName(DOCK_NAME)
    _dock.setWidget(PlanPanel(_dock))
    mw.addDockWidget(QtCore.Qt.RightDockWidgetArea, _dock)
    _dock.hide()  # compare da solo quando il documento attivo ha un piano
    return _dock


def show():
    d = install()
    d.show()
    d.raise_()
    d.widget().refresh(force=True)
