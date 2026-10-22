# ClaudeCAD - avvio automatico del server RPC e del pannello del piano quando la GUI e' pronta.
# Il percorso della cartella viene aggiunto a sys.path da FreeCAD stesso.

def _claudecad_autostart():
    import FreeCAD
    try:
        import claudecad_rpc
        claudecad_rpc.start()
    except Exception as e:
        FreeCAD.Console.PrintError(f"ClaudeCAD: avvio RPC fallito: {e}\n")
    try:
        import claudecad_panel
        claudecad_panel.install()
        FreeCAD.Console.PrintMessage("ClaudeCAD: pannello 'Piano ClaudeCAD' disponibile in View > Panels\n")
    except Exception as e:
        FreeCAD.Console.PrintError(f"ClaudeCAD: pannello del piano non disponibile: {e}\n")


try:
    from PySide import QtCore
    QtCore.QTimer.singleShot(2000, _claudecad_autostart)
except Exception as e:
    import FreeCAD
    FreeCAD.Console.PrintError(f"ClaudeCAD: impossibile programmare l'avvio: {e}\n")
