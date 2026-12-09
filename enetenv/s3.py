"""Client S3 minimal (signature AWS v4), suffisant pour Cloudflare R2 et tout stockage compatible S3.

Opérations : envoyer, lire, supprimer un objet ; lister un préfixe (avec tailles). Aucune dépendance externe.
R2 : endpoint https://<id-de-compte>.r2.cloudflarestorage.com, région « auto », adressage par chemin.
"""
import datetime as dt
import hashlib
import hmac
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from . import VERSION

VIDE = hashlib.sha256(b"").hexdigest()


class ErreurS3(Exception):
    pass


def _h(cle, msg):
    return hmac.new(cle, msg.encode(), hashlib.sha256).digest()


def _q(s, sur="-_.~"):
    return urllib.parse.quote(s, safe=sur)


def signer(methode, url, region, acces, secret, corps_sha256, entetes=None, maintenant=None):
    """En-têtes signés (AWS Signature v4, service s3) pour une requête."""
    u = urllib.parse.urlsplit(url)
    t = maintenant or dt.datetime.now(dt.timezone.utc)
    amz, jour = t.strftime("%Y%m%dT%H%M%SZ"), t.strftime("%Y%m%d")
    h = {k.lower(): str(v).strip() for k, v in (entetes or {}).items()}
    h["host"] = u.netloc
    h["x-amz-date"] = amz
    h["x-amz-content-sha256"] = corps_sha256
    noms = sorted(h)
    chemin = "/".join(_q(urllib.parse.unquote(p)) for p in (u.path or "/").split("/")) or "/"
    params = urllib.parse.parse_qsl(u.query, keep_blank_values=True)
    requete = "&".join(f"{_q(k)}={_q(v)}" for k, v in sorted(params))
    canon = "\n".join([methode, chemin, requete, "".join(f"{k}:{h[k]}\n" for k in noms), ";".join(noms), corps_sha256])
    portee = f"{jour}/{region}/s3/aws4_request"
    a_signer = "\n".join(["AWS4-HMAC-SHA256", amz, portee, hashlib.sha256(canon.encode()).hexdigest()])
    k = _h(_h(_h(_h(("AWS4" + secret).encode(), jour), region), "s3"), "aws4_request")
    sig = hmac.new(k, a_signer.encode(), hashlib.sha256).hexdigest()
    h["authorization"] = f"AWS4-HMAC-SHA256 Credential={acces}/{portee}, SignedHeaders={';'.join(noms)}, Signature={sig}"
    return h


class Seau:
    """Un bucket (seau) S3 / R2, avec un préfixe facultatif pour ranger les objets d'eNetenv."""

    def __init__(self, endpoint, bucket, acces, secret, region="auto", prefixe="", timeout=120):
        self.endpoint = endpoint.rstrip("/")
        self.bucket, self.acces, self.secret, self.region = bucket, acces, secret, region or "auto"
        self.prefixe = prefixe.strip("/") + "/" if prefixe.strip("/") else ""
        self.timeout = timeout

    def _url(self, cle="", query=None):
        u = f"{self.endpoint}/{_q(self.bucket)}" + (("/" + "/".join(_q(p) for p in cle.split("/"))) if cle else "")
        return u + ("?" + "&".join(f"{_q(k)}={_q(v)}" for k, v in sorted(query.items())) if query else "")

    def _requete(self, methode, cle="", corps=b"", query=None, entetes=None):
        url = self._url(cle, query)
        sha = hashlib.sha256(corps).hexdigest() if corps else VIDE
        h = signer(methode, url, self.region, self.acces, self.secret, sha, entetes)
        h["user-agent"] = f"eNetenv/{VERSION}"
        req = urllib.request.Request(url, data=corps if methode in ("PUT", "POST") else None, method=methode, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            corps_err = e.read()[:600].decode("utf-8", "replace")
            code = ""
            try:
                code = ET.fromstring(corps_err).findtext("Code") or ""
            except ET.ParseError:
                pass
            raise ErreurS3(f"{methode} {cle or self.bucket} : HTTP {e.code} {code}".strip()) from None
        except urllib.error.URLError as e:
            raise ErreurS3(f"{self.endpoint} injoignable : {e.reason}") from None

    def envoyer(self, cle, octets, type_="application/octet-stream"):
        self._requete("PUT", self.prefixe + cle, octets, entetes={"content-type": type_})

    def lire(self, cle):
        return self._requete("GET", self.prefixe + cle)

    def supprimer(self, cle):
        self._requete("DELETE", self.prefixe + cle)

    def lister(self, sous_prefixe="", tout_le_seau=False):
        """[(clé relative au préfixe, taille)] ; tout_le_seau=True : tout le bucket (pour mesurer l'espace occupé)."""
        p = "" if tout_le_seau else self.prefixe + sous_prefixe
        out, jeton = [], None
        while True:
            q = {"list-type": "2", "max-keys": "1000"}
            if p:
                q["prefix"] = p
            if jeton:
                q["continuation-token"] = jeton
            racine = ET.fromstring(self._requete("GET", query=q))
            ns = racine.tag.split("}")[0] + "}" if racine.tag.startswith("{") else ""
            for c in racine.iter(ns + "Contents"):
                cle = c.findtext(ns + "Key") or ""
                if not tout_le_seau and self.prefixe and cle.startswith(self.prefixe):
                    cle = cle[len(self.prefixe):]
                out.append((cle, int(c.findtext(ns + "Size") or 0)))
            if (racine.findtext(ns + "IsTruncated") or "").lower() != "true":
                return out
            jeton = racine.findtext(ns + "NextContinuationToken")
            if not jeton:
                return out

    def occupe(self):
        """Octets occupés dans tout le bucket (pas seulement par eNetenv)."""
        return sum(t for _c, t in self.lister(tout_le_seau=True))
