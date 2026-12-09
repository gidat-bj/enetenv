"""Sauvegarde et restauration, en local et sur une ou plusieurs destinations R2 (ou tout stockage S3).

Une SAUVEGARDE = la base (copie cohérente) + config.json, compressées, CHIFFRÉES (AES-256-GCM, clé dérivée
de ta phrase secrète par scrypt), découpées en morceaux de 32 Mo.
  - une copie locale est toujours gardée (les 3 dernières), même sans aucun R2 ;
  - chaque destination R2 a une PRIORITÉ et une LIMITE que tu fixes (ex. 9,5 Go = « plein ») : les morceaux
    remplissent la destination la plus prioritaire qui a de la place et répond, puis débordent sur la suivante ;
  - option « copies » : chaque morceau est placé sur N destinations différentes (si la place le permet) ;
  - le MANIFESTE (liste des morceaux, empreintes, emplacements) est écrit sur TOUTES les destinations joignables :
    la restauration marche même si l'une d'elles est perdue ;
  - rétention : seules les N dernières sauvegardes sont gardées sur les R2.
Les secrets (clés d'API, clés R2, phrase) et la clé SSH ne sont PAS sauvegardés : à ressaisir après une
restauration sur un nouveau PC. Sans phrase secrète, aucune sauvegarde n'est faite (le reste fonctionne).
"""
import base64
import datetime as dt
import hashlib
import io
import json
import os
import secrets as rnd
import shutil
import sqlite3
import tempfile
import zipfile

from . import VERSION, config, modele, s3
from .db import connexion, etat_ecrire, etat_lire, maintenant

TAILLE_MORCEAU = 32 * 1024 * 1024
LOCAL_A_GARDER = 3
DOSSIER = "sauvegardes"
SCHEMA = """
CREATE TABLE IF NOT EXISTS destination (
  id INTEGER PRIMARY KEY AUTOINCREMENT, nom TEXT NOT NULL,
  endpoint TEXT NOT NULL, bucket TEXT NOT NULL, prefixe TEXT DEFAULT 'enetenv', region TEXT DEFAULT 'auto',
  quota_octets INTEGER NOT NULL, priorite INTEGER NOT NULL DEFAULT 1, actif INTEGER NOT NULL DEFAULT 1,
  utilise_octets INTEGER, mesure_le TEXT, derniere_erreur TEXT, cree_le TEXT, modifie_le TEXT
);
"""
DEFAUT = {"auto": True, "frequence_heures": 24, "retention": 7, "copies": 1}


class ErreurSauvegarde(Exception):
    pass


# ---------------------------------------------------------------------------- réglages et destinations
def reglages():
    return dict(DEFAUT, **(config.charger().get("sauvegarde") or {}))


def regler(d):
    cfg = config.charger()
    r = dict(DEFAUT, **(cfg.get("sauvegarde") or {}))
    if "auto" in d:
        r["auto"] = bool(d["auto"])
    for k, mini, maxi in (("frequence_heures", 1, 24 * 30), ("retention", 1, 365), ("copies", 1, 5)):
        if k in d:
            v = int(d[k])
            if not mini <= v <= maxi:
                raise ValueError(f"{k} : entre {mini} et {maxi}")
            r[k] = v
    cfg["sauvegarde"] = r
    config.sauver(cfg)


def preparer(con):
    con.executescript(SCHEMA)


def _cle_dest(d):
    """Identité stable d'une destination (pour la retrouver après une réinstallation)."""
    return hashlib.sha1(f"{d['endpoint'].rstrip('/')}|{d['bucket']}|{(d['prefixe'] or '').strip('/')}".encode()).hexdigest()[:12]


def destinations(con, actives=False):
    preparer(con)
    sql = "SELECT * FROM destination" + (" WHERE actif = 1" if actives else "") + " ORDER BY priorite, id"
    out = []
    sec = modele.secrets()
    for r in con.execute(sql):
        d = dict(r)
        d["cle"] = _cle_dest(d)
        d["identifiants"] = bool(sec.get(f"r2_{d['id']}_acces") and sec.get(f"r2_{d['id']}_secret"))
        out.append(d)
    return out


def destination_enregistrer(con, d):
    preparer(con)
    endpoint = (d.get("endpoint") or "").strip().rstrip("/")
    if endpoint and not endpoint.startswith("http"):
        endpoint = f"https://{endpoint}.r2.cloudflarestorage.com"   # identifiant de compte R2 seul
    if not endpoint.startswith("https://"):
        raise ValueError("endpoint invalide (https://<compte>.r2.cloudflarestorage.com ou identifiant de compte)")
    bucket = (d.get("bucket") or "").strip()
    if not bucket:
        raise ValueError("nom du bucket obligatoire")
    try:
        quota = int(float(str(d.get("quota_go")).replace(",", ".")) * 1024 ** 3)
    except (TypeError, ValueError):
        raise ValueError("limite (Go) obligatoire, ex. 9.5") from None
    if quota <= 0:
        raise ValueError("la limite doit être positive")
    vals = ((d.get("nom") or bucket).strip(), endpoint, bucket, (d.get("prefixe") or "enetenv").strip("/ "),
            (d.get("region") or "auto").strip(), quota, int(d.get("priorite") or 1), 1 if d.get("actif", True) else 0,
            maintenant())
    if d.get("id"):
        con.execute("""UPDATE destination SET nom = ?, endpoint = ?, bucket = ?, prefixe = ?, region = ?, quota_octets = ?,
                       priorite = ?, actif = ?, modifie_le = ? WHERE id = ?""", (*vals, int(d["id"])))
        i = int(d["id"])
    else:
        i = con.execute("""INSERT INTO destination (nom, endpoint, bucket, prefixe, region, quota_octets, priorite, actif,
                           modifie_le, cree_le) VALUES (?,?,?,?,?,?,?,?,?,?)""", (*vals, maintenant())).lastrowid
    if d.get("acces"):
        modele.secret_ecrire(f"r2_{i}_acces", d["acces"].strip())
    if d.get("secret"):
        modele.secret_ecrire(f"r2_{i}_secret", d["secret"].strip())
    return i


def destination_supprimer(con, i):
    """Retire la destination de la configuration (ses objets restent dans le bucket) et oublie ses clés."""
    con.execute("DELETE FROM destination WHERE id = ?", (i,))
    modele.secret_ecrire(f"r2_{i}_acces", "")
    modele.secret_ecrire(f"r2_{i}_secret", "")


def seau(d):
    sec = modele.secrets()
    a, s = sec.get(f"r2_{d['id']}_acces"), sec.get(f"r2_{d['id']}_secret")
    if not a or not s:
        raise ErreurSauvegarde(f"{d['nom']} : clés d'accès absentes")
    return s3.Seau(d["endpoint"], d["bucket"], a, s, d.get("region") or "auto", d.get("prefixe") or "")


def mesurer(con, d):
    """Espace occupé dans le bucket ; enregistré pour l'affichage. Renvoie (octets, erreur)."""
    try:
        o = seau(d).occupe()
        con.execute("UPDATE destination SET utilise_octets = ?, mesure_le = ?, derniere_erreur = NULL WHERE id = ?",
                    (o, maintenant(), d["id"]))
        return o, None
    except Exception as e:   # noqa: BLE001
        con.execute("UPDATE destination SET derniere_erreur = ? WHERE id = ?", (str(e)[:300], d["id"]))
        return None, str(e)


def tester(con, i):
    """Écrit, relit et supprime un petit objet, puis mesure l'espace occupé."""
    d = next((x for x in destinations(con) if x["id"] == i), None)
    if not d:
        raise ValueError("destination inconnue")
    b = seau(d)
    cle = f"{DOSSIER}/.test-{rnd.token_hex(4)}"
    b.envoyer(cle, b"eNetenv")
    if b.lire(cle) != b"eNetenv":
        raise ErreurSauvegarde("relecture différente")
    b.supprimer(cle)
    o, err = mesurer(con, d)
    con.commit()
    return {"ok": True, "utilise_octets": o, "quota_octets": d["quota_octets"]}


# ---------------------------------------------------------------------------- chiffrement
def _cle(phrase, sel):
    return hashlib.scrypt(phrase.encode(), salt=sel, n=2 ** 15, r=8, p=1, maxmem=128 * 1024 * 1024, dklen=32)


def _chiffrer(cle, ident, n, donnees):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = rnd.token_bytes(12)
    return b"ENV1" + nonce + AESGCM(cle).encrypt(nonce, donnees, f"{ident}:{n}".encode())


def _dechiffrer(cle, ident, n, blob):
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if blob[:4] != b"ENV1":
        raise ErreurSauvegarde("format de morceau inconnu")
    try:
        return AESGCM(cle).decrypt(blob[4:16], blob[16:], f"{ident}:{n}".encode())
    except InvalidTag:
        raise ErreurSauvegarde("phrase secrète incorrecte, ou morceau altéré") from None


# ---------------------------------------------------------------------------- sauvegarder
def _archive():
    """Zip en mémoire : copie cohérente de la base (VACUUM INTO) + config.json. Renvoie (octets, contenu)."""
    tmp = tempfile.mkdtemp(prefix="enetenv-svg-")
    try:
        copie = os.path.join(tmp, "enetenv.db")
        con = sqlite3.connect(config.BASE, timeout=60)
        con.execute("VACUUM INTO ?", (copie,))
        con.close()
        c2 = sqlite3.connect(copie)
        contenu = {t: c2.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                   for t in ("mention", "categorie", "requete") if
                   c2.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (t,)).fetchone()}
        c2.close()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            z.write(copie, "enetenv.db")
            if config.FICHIER_CONFIG.exists():
                z.write(config.FICHIER_CONFIG, "config.json")
            z.writestr("LISEZMOI.txt", f"Sauvegarde eNetenv {VERSION} du {maintenant()}\n")
        return buf.getvalue(), contenu
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _dossier_local():
    d = config.DATA / DOSSIER
    d.mkdir(parents=True, exist_ok=True)
    return d


def sauvegarder(log=lambda *a: None):
    """Fait une sauvegarde complète. Renvoie le manifeste."""
    phrase = modele.secrets().get("sauvegarde_phrase")
    if not phrase:
        raise ErreurSauvegarde("aucune phrase secrète de sauvegarde (Sauvegardes > Phrase secrète)")
    reg = reglages()
    ident = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + rnd.token_hex(3)
    archive, contenu = _archive()
    sel = rnd.token_bytes(16)
    cle = _cle(phrase, sel)
    morceaux = [archive[i:i + TAILLE_MORCEAU] for i in range(0, len(archive), TAILLE_MORCEAU)] or [b""]
    chiffres = [_chiffrer(cle, ident, n + 1, m) for n, m in enumerate(morceaux)]
    man = {"format": 1, "id": ident, "cree": maintenant(), "version": VERSION, "taille_archive": len(archive),
           "sha256_archive": hashlib.sha256(archive).hexdigest(), "sel": base64.b64encode(sel).decode(),
           "contenu": contenu, "copies_voulues": reg["copies"], "destinations": {}, "morceaux": []}

    # --- copie locale (toujours)
    loc = _dossier_local() / ident
    loc.mkdir()
    for n, c in enumerate(chiffres, 1):
        (loc / f"part-{n:04d}.bin").write_bytes(c)

    # --- destinations R2 : priorité, place restante, bascule si l'une ne répond pas
    con = connexion()
    try:
        dests = []
        for d in destinations(con, actives=True):
            if not d["identifiants"]:
                continue
            o, err = mesurer(con, d)
            if err:
                log("avert", f"sauvegarde : destination {d['nom']} injoignable ({err})")
                continue
            dests.append(dict(d, libre=d["quota_octets"] - o, seau=seau(d)))
        con.commit()
        for d in dests:
            man["destinations"][d["cle"]] = {"nom": d["nom"], "bucket": d["bucket"]}
        for n, c in enumerate(chiffres, 1):
            entree = {"n": n, "taille": len(c), "sha256": hashlib.sha256(c).hexdigest(), "emplacements": []}
            for d in dests:
                if len(entree["emplacements"]) >= reg["copies"]:
                    break
                if d["libre"] < len(c) or d.get("hs"):
                    continue
                try:
                    d["seau"].envoyer(f"{DOSSIER}/{ident}/part-{n:04d}.bin", c)
                    d["libre"] -= len(c)
                    entree["emplacements"].append(d["cle"])
                except Exception as e:   # noqa: BLE001 — on bascule sur la destination suivante
                    d["hs"] = True
                    log("avert", f"sauvegarde : {d['nom']} a échoué ({e}), bascule sur la suivante")
            man["morceaux"].append(entree)
        man["complet_r2"] = bool(dests) and all(m["emplacements"] for m in man["morceaux"])
        man["copies_atteintes"] = min((len(m["emplacements"]) for m in man["morceaux"]), default=0)
        texte = json.dumps(man, ensure_ascii=False, indent=1).encode()
        (loc / "manifeste.json").write_bytes(texte)
        for d in dests:
            if not d.get("hs"):
                try:
                    d["seau"].envoyer(f"{DOSSIER}/{ident}/manifeste.json", texte, "application/json")
                except Exception as e:   # noqa: BLE001
                    log("avert", f"sauvegarde : manifeste non écrit sur {d['nom']} ({e})")
        _retention_r2(dests, reg["retention"], log)
        for d in dests:
            mesurer(con, d)
        etat_ecrire(con, "derniere_sauvegarde", man["cree"])
        etat_ecrire(con, "derniere_sauvegarde_bilan", json.dumps({
            "id": ident, "taille": sum(len(c) for c in chiffres), "r2": man["complet_r2"],
            "copies": man["copies_atteintes"], "destinations": len(dests)}))
        con.commit()
    finally:
        con.close()
    _retention_locale()
    if dests and not man["complet_r2"]:
        log("avert", "sauvegarde : certains morceaux n'ont trouvé aucune place sur les R2 (copie locale seulement)")
    log("info", f"sauvegarde {ident} : {len(chiffres)} morceau(x), {sum(len(c) for c in chiffres) // 1024} Ko"
        + (f", sur {len(dests)} destination(s) R2" if dests else ", locale seulement (aucune destination R2)"))
    return man


def _retention_locale():
    ids = sorted(p.name for p in _dossier_local().iterdir() if p.is_dir())
    for vieux in ids[:-LOCAL_A_GARDER]:
        shutil.rmtree(_dossier_local() / vieux, ignore_errors=True)


def _retention_r2(dests, garder, log):
    for d in dests:
        if d.get("hs"):
            continue
        try:
            objets = d["seau"].lister(f"{DOSSIER}/")
            ids = sorted({c.split("/")[1] for c, _t in objets if c.count("/") >= 2 and not c.split("/")[1].startswith(".")})
            for vieux in ids[:-garder]:
                for c, _t in objets:
                    if c.startswith(f"{DOSSIER}/{vieux}/"):
                        d["seau"].supprimer(c)
        except Exception as e:   # noqa: BLE001
            log("avert", f"sauvegarde : rétention impossible sur {d['nom']} ({e})")


def due():
    reg = reglages()
    if not reg["auto"] or not modele.secrets().get("sauvegarde_phrase"):
        return False
    con = connexion()
    try:
        der = etat_lire(con, "derniere_sauvegarde")
    finally:
        con.close()
    if not der:
        return True
    return (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(der)).total_seconds() >= reg["frequence_heures"] * 3600


# ---------------------------------------------------------------------------- lister et restaurer
def lister():
    """Toutes les sauvegardes connues : locales et sur chaque destination R2 (fusionnées par identifiant)."""
    out = {}
    for p in sorted(_dossier_local().iterdir()):
        f = p / "manifeste.json"
        if f.exists():
            try:
                m = json.loads(f.read_text(encoding="utf-8"))
                out[m["id"]] = dict(m, ou=["local"])
            except (OSError, ValueError, KeyError):
                pass
    con = connexion()
    try:
        erreurs = []
        for d in destinations(con, actives=True):
            if not d["identifiants"]:
                continue
            try:
                b = seau(d)
                for c, _t in b.lister(f"{DOSSIER}/"):
                    if not c.endswith("/manifeste.json"):
                        continue
                    ident = c.split("/")[1]
                    if ident not in out:
                        m = json.loads(b.lire(c))
                        out[ident] = dict(m, ou=[])
                    out[ident]["ou"].append(d["nom"])
            except Exception as e:   # noqa: BLE001
                erreurs.append(f"{d['nom']} : {e}")
    finally:
        con.close()
    liste = sorted(out.values(), key=lambda m: m["id"], reverse=True)
    for m in liste:
        m.pop("sel", None)
    return {"sauvegardes": liste, "erreurs": erreurs}


def _recuperer_morceau(ident, n, attendu, dests, local):
    f = local / f"part-{n:04d}.bin" if local else None
    if f and f.exists():
        b = f.read_bytes()
        if hashlib.sha256(b).hexdigest() == attendu:
            return b
    for d in dests:
        try:
            b = d["seau"].lire(f"{DOSSIER}/{ident}/part-{n:04d}.bin")
            if hashlib.sha256(b).hexdigest() == attendu:
                return b
        except Exception:   # noqa: BLE001 — essayer la destination suivante
            continue
    raise ErreurSauvegarde(f"morceau {n} introuvable ou altéré sur toutes les destinations")


def restaurer(ident, phrase=None, log=lambda *a: None):
    """Remplace la base et config.json par la sauvegarde ident. L'ancienne base est gardée à côté."""
    phrase = phrase or modele.secrets().get("sauvegarde_phrase")
    if not phrase:
        raise ErreurSauvegarde("phrase secrète nécessaire pour restaurer")
    local = _dossier_local() / ident
    man = None
    if (local / "manifeste.json").exists():
        man = json.loads((local / "manifeste.json").read_text(encoding="utf-8"))
    con = connexion()
    try:
        dests = []
        for d in destinations(con, actives=True):
            if d["identifiants"]:
                dests.append(dict(d, seau=seau(d)))
    finally:
        con.close()
    if man is None:
        for d in dests:
            try:
                man = json.loads(d["seau"].lire(f"{DOSSIER}/{ident}/manifeste.json"))
                break
            except Exception:   # noqa: BLE001
                continue
    if man is None:
        raise ErreurSauvegarde("manifeste introuvable (ni en local, ni sur les destinations)")
    cle = _cle(phrase, base64.b64decode(man["sel"]))
    archive = b"".join(_dechiffrer(cle, ident, m["n"], _recuperer_morceau(ident, m["n"], m["sha256"], dests,
                                                                           local if local.exists() else None))
                       for m in man["morceaux"])
    if hashlib.sha256(archive).hexdigest() != man["sha256_archive"]:
        raise ErreurSauvegarde("archive reconstituée différente de l'originale")
    tmp = tempfile.mkdtemp(prefix="enetenv-rest-")
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            z.extract("enetenv.db", tmp)
            cfg = json.loads(z.read("config.json")) if "config.json" in z.namelist() else None
        verif = sqlite3.connect(os.path.join(tmp, "enetenv.db"))
        if verif.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ErreurSauvegarde("base restaurée corrompue")
        verif.close()
        horo = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        garde = config.BASE.with_name(f"enetenv.avant-restauration-{horo}.db")
        if config.BASE.exists():
            c = sqlite3.connect(config.BASE)
            c.execute("VACUUM INTO ?", (str(garde),))
            c.close()
        for suffixe in ("-wal", "-shm"):
            p = config.BASE.with_name(config.BASE.name + suffixe)
            if p.exists():
                p.unlink()
        shutil.copyfile(os.path.join(tmp, "enetenv.db"), config.BASE)
        if cfg:
            actuel = config.charger()
            cfg["port"] = actuel.get("port", cfg.get("port"))   # garder le port de ce PC
            config.sauver(cfg)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    log("info", f"restauration de la sauvegarde {ident} (ancienne base gardée : {garde.name})")
    return {"ok": True, "ancienne_base": garde.name, "contenu": man.get("contenu")}
