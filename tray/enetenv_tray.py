"""Icône eNetenv dans la zone de notification Windows (en bas à droite).

Elle ne collecte rien elle-même : elle interroge le service (127.0.0.1) toutes les 20 s.
  vert   service actif, pas d'erreur
  orange collecte en cours
  rouge  service arrêté ou dernière collecte en erreur
Clic droit : état, tableau de bord, collecter, envoyer à GIDAT, dossier des données, journal.
"""
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request
import webbrowser

import pystray
from PIL import Image, ImageDraw, ImageFont

from enetenv import VERSION, config

COULEURS = {"ok": (52, 168, 83), "occupe": (251, 188, 4), "erreur": (234, 67, 53)}
_etat = {"code": "erreur", "texte": "démarrage…", "detail": "", "maj": None}


def _api(chemin, corps=None, timeout=10):
    port = config.charger().get("port", 8766)
    req = urllib.request.Request(f"http://127.0.0.1:{port}{chemin}",
                                 data=None if corps is None else json.dumps(corps).encode(),
                                 headers={"X-Enetenv-Token": config.jeton(), "Content-Type": "application/json"},
                                 method="GET" if corps is None else "POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def _image(code):
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, 62, 62), fill=COULEURS[code])
    try:
        police = ImageFont.truetype("segoeuib.ttf", 40)
    except OSError:
        police = ImageFont.load_default()
    d.text((32, 30), "e", fill="white", font=police, anchor="mm")
    return img


def _rafraichir(icone):
    while True:
        try:
            e = _api("/api/etat")
            m = e["mentions"]
            if e.get("derniere_erreur"):
                code, texte = "erreur", f"⚠ {e['derniere_erreur'][:60]}"
            elif e.get("en_cours"):
                code, texte = "occupe", "collecte en cours…"
            else:
                code, texte = "ok", f"actif · dernier cycle {(e.get('dernier_cycle') or 'jamais')[:16].replace('T', ' ')}"
            detail = (f"{e['total']} mentions · {m.get('valide', 0)} validées · {e['a_envoyer']} à envoyer")
            maj = e.get("maj_dispo")
        except (urllib.error.URLError, ConnectionError, TimeoutError, ValueError, KeyError):
            code, texte, detail, maj = "erreur", "service arrêté ou injoignable", "services.msc → eNetenv", None
        if (code, texte, detail, maj) != (_etat["code"], _etat["texte"], _etat["detail"], _etat["maj"]):
            if maj and maj != _etat["maj"]:
                try:
                    icone.notify(f"Version {maj} disponible : clic droit sur l'icône → Mettre à jour", "eNetenv")
                except Exception:   # noqa: BLE001
                    pass
            _etat.update(code=code, texte=texte, detail=detail, maj=maj)
            icone.icon = _image(code)
            icone.title = f"eNetenv {VERSION}\n{texte}\n{detail}"[:127]
            icone.update_menu()
        time.sleep(20)


def _action(chemin, titre):
    def f(icone, _item):
        def tache():
            try:
                r = _api(chemin, {}, timeout=900)
                msg = r.get("erreur") and f"✗ {r['erreur']}" or r.get("message") or \
                    (f"{r['envoyes']} export(s) envoyé(s)" if "envoyes" in r else "fait")
            except Exception as e:   # noqa: BLE001
                msg = f"✗ service injoignable ({e})"
            try:
                icone.notify(msg[:250], titre)
            except Exception:   # noqa: BLE001
                pass
        threading.Thread(target=tache, daemon=True).start()
    return f


def _ouvrir(chemin):
    def f(_i, _it):
        if os.name == "nt":
            os.startfile(chemin)   # noqa: S606
        else:
            subprocess.Popen(["xdg-open", str(chemin)])
    return f


def _mettre_a_jour(_i, _it):
    """Lance « enetenv.exe update » dans une console : on y voit le téléchargement, puis Windows
    demande l'autorisation d'installer."""
    import sys
    exe = os.path.join(os.path.dirname(sys.executable), "enetenv.exe") if getattr(sys, "frozen", False) else "enetenv"
    subprocess.Popen([exe, "update"], creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))


def main():
    menu = pystray.Menu(
        pystray.MenuItem(lambda _i: f"eNetenv · {_etat['texte']}", None, enabled=False),
        pystray.MenuItem(lambda _i: _etat["detail"] or "—", None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Ouvrir le tableau de bord",
                         lambda *_: webbrowser.open(f"http://127.0.0.1:{config.charger().get('port', 8766)}/"),
                         default=True),
        pystray.MenuItem("Collecter maintenant", _action("/api/collecte", "eNetenv · collecte")),
        pystray.MenuItem("Envoyer à GIDAT", _action("/api/envoi", "eNetenv · envoi")),
        pystray.MenuItem(lambda _i: f"Mettre à jour ({_etat['maj']})" if _etat["maj"] else "Rechercher une mise à jour",
                         _mettre_a_jour),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Dossier des données", _ouvrir(config.DATA)),
        pystray.MenuItem("Journal", _ouvrir(config.JOURNAUX / "enetenv.log")),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Fermer l'icône (le service continue)", lambda i, _it: i.stop()),
    )
    icone = pystray.Icon("eNetenv", _image("erreur"), f"eNetenv {VERSION}", menu)
    threading.Thread(target=_rafraichir, args=(icone,), daemon=True).start()
    icone.run()


if __name__ == "__main__":
    main()
