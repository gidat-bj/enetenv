"""Tests hors ligne (aucun accès réseau) : normalisation, lieux, thèmes, score, export, API locale."""
import json
import os
import pathlib
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

TMP = tempfile.mkdtemp(prefix="enetenv-test-")
os.environ["ENETENV_DATA"] = TMP
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from enetenv import config, envoi, lieux, net, pipeline, themes  # noqa: E402
from enetenv.db import connexion  # noqa: E402

# Géocodage simulé : quelques lieux connus, tout le reste introuvable
FAUX_LIEUX = {"vedoko, benin": (6.375, 2.395), "kpedekpo, benin": (6.94, 2.60), "godomey, benin": (6.40, 2.33),
              "cotonou, benin": (6.37, 2.42), "carrefour vedoko, benin": (6.375, 2.395)}


class FauxGeo:
    def __init__(self):
        self.requetes = []

    def chercher(self, q):
        self.requetes.append(q)
        r = FAUX_LIEUX.get(net.sans_accents(q))
        return (r[0], r[1], "place", q) if r else None


class TestNet(unittest.TestCase):
    def test_canonique(self):
        self.assertEqual(net.canonique("https://www.Facebook.com/reel/1113690008070906/?mibextid=abc&fbclid=x"),
                         "https://facebook.com/reel/1113690008070906")
        self.assertEqual(net.canonique("https://m.facebook.com/watch?v=12&utm_source=wa"),
                         "https://facebook.com/watch?v=12")

    def test_domaine(self):
        self.assertEqual(net.domaine("https://www.sirat.bj/wp-content/x.pdf"), "sirat.bj")
        self.assertEqual(net.domaine("https://news.lanation.bj/a"), "lanation.bj")
        self.assertEqual(net.domaine("https://www.bbc.co.uk/afrique"), "bbc.co.uk")

    def test_sans_accents_longueur(self):
        t = "Échangeur de Vèdoko à Kpédékpo"
        self.assertEqual(len(net.sans_accents(t)), len(t))
        self.assertEqual(net.sans_accents(t), "echangeur de vedoko a kpedekpo")


class TestLieux(unittest.TestCase):
    def test_objets(self):
        self.assertIn(("pont", "Kpédékpo"),
                      lieux.objets("Travaux de réparation sur le pont de Kpédékpo — fermeture de la RNIE 4"))
        self.assertIn(("carrefour", "Vedoko"), lieux.objets("Travaux de construction de l'échangeur au carrefour VEDOKO"))
        self.assertIn(("echangeur", "Godomey"), lieux.objets("Entretien de la route Échangeur de Godomey vers Akassato"))

    def test_connus(self):
        noms = [n for n, _ in lieux.connus("Inondation à Godomey et à Abomey-Calavi")]
        self.assertEqual(noms[0], "Godomey")          # quartier avant commune
        self.assertIn("Abomey-Calavi", noms)
        self.assertNotIn("Abomey", [n for n, _ in lieux.connus("Inondation à Abomey Calavi")][:1] or [None])

    def test_localiser_prefere_objet(self):
        g = FauxGeo()
        self.assertEqual(lieux.localiser("Pont de Kpédékpo : fermeture, déviation par Cotonou", g)[:2],
                         ("Kpédékpo", "objet"))
        self.assertEqual(lieux.localiser("Pavage de 3 rues à Cotonou", g)[:2], ("Cotonou", "commune"))
        self.assertIsNone(lieux.localiser("Le Togo lance un nouveau port", g))

    def test_lieu_force(self):
        g = FauxGeo()
        self.assertEqual(lieux.localiser("vidéo", g, lieu_force="carrefour Vèdoko")[:2], ("carrefour Vèdoko", "objet"))


class TestThemes(unittest.TestCase):
    def test_themes(self):
        self.assertEqual(themes.theme("Travaux de construction de l'échangeur au carrefour VEDOKO"), "travaux_routiers")
        self.assertEqual(themes.theme("Mise en service du poste de péage de Houègbo"), "peage")
        self.assertEqual(themes.theme("AMI 28 ARCHIVES"), "administratif")
        self.assertEqual(themes.theme("Construction de collecteurs dans le bassin L"), "assainissement")
        self.assertIsNone(themes.theme("Octobre Rose : la SIRAT mobilisée pour la santé des femmes"))


class TestPipeline(unittest.TestCase):
    def setUp(self):
        if config.BASE.exists():
            config.BASE.unlink()
        self.con = connexion()
        self.geo = FauxGeo()

    def tearDown(self):
        self.con.close()

    def _eval(self):
        return pipeline.evaluer_tout(self.con, self.geo, 0.7)

    def test_officiel_localise_valide(self):
        pipeline.ajouter(self.con, "sirat", "https://www.sirat.bj/x/vedoko.pdf",
                         "Travaux de construction de l'échangeur au carrefour VEDOKO", domaine_source="sirat.bj")
        self.assertEqual(self._eval(), {"valide": 1})
        m = self.con.execute("SELECT * FROM mention").fetchone()
        self.assertEqual(m["lieu"], "Vedoko")
        self.assertEqual(m["geo_prec"], "objet")
        self.assertGreaterEqual(m["score"], 0.7)

    def test_doublons(self):
        a = pipeline.ajouter(self.con, "gnews", "https://lanation.bj/a?utm_source=x", "Pont de Kpédékpo fermé")
        b = pipeline.ajouter(self.con, "gnews", "https://lanation.bj/a", "Autre titre")
        c = pipeline.ajouter(self.con, "gnews", "https://lanation.bj/b", "Pont de Kpédékpo fermé !")
        self.assertIsNotNone(a)
        self.assertIsNone(b)   # même URL canonique
        self.assertIsNone(c)   # même titre, même site

    def test_presse_puis_corroboration(self):
        pipeline.ajouter(self.con, "gnews", "https://lanation.bj/a", "Godomey : les travaux de la route avancent",
                         publie_le="2026-11-20T10:00:00+00:00")
        self.assertEqual(self._eval(), {"candidat": 1})          # presse 0,4 + quartier 0,2 = 0,6
        pipeline.ajouter(self.con, "gnews", "https://ortb.bj/b", "Route de Godomey : chantier en cours",
                         publie_le="2026-11-25T10:00:00+00:00")
        self._eval()
        statuts = [r[0] for r in self.con.execute("SELECT statut FROM mention ORDER BY id")]
        self.assertEqual(statuts, ["valide", "valide"])          # corroborées : + 0,2

    def test_hors_sujet_sans_lieu_noire(self):
        pipeline.ajouter(self.con, "sirat", "https://sirat.bj/ami28.pdf", "AMI 28 ARCHIVES")
        pipeline.ajouter(self.con, "gnews", "https://x.com/y", "Travaux de route au Togo")
        self.con.execute("INSERT OR REPLACE INTO source (domaine, liste) VALUES ('faux.bj', 'noire')")
        pipeline.ajouter(self.con, "gnews", "https://faux.bj/z", "Échangeur de Godomey effondré")
        self._eval()
        statuts = [r[0] for r in self.con.execute("SELECT statut FROM mention ORDER BY id")]
        self.assertEqual(statuts, ["hors_sujet", "sans_lieu", "rejete"])
        self.assertEqual(self.con.execute("SELECT count(*) FROM mention").fetchone()[0], 3)   # rien supprimé

    def test_export(self):
        pipeline.ajouter(self.con, "manuel", "https://www.facebook.com/reel/1113690008070906",
                         "Avancement de l'échangeur", note="vue du chantier", lieu="carrefour Vèdoko",
                         theme="travaux_routiers")
        self._eval()
        chemin, n = envoi.exporter(self.con)
        self.assertEqual(n, 1)
        lignes = [json.loads(x) for x in open(chemin, encoding="utf-8")]
        self.assertEqual(lignes[0]["producteur"], "enetenv")
        self.assertEqual(lignes[1]["t"], "mention")
        self.assertEqual(lignes[1]["lieu"], "carrefour Vèdoko")
        self.assertEqual(envoi.exporter(self.con), (None, 0))   # déjà exportée
        chemin.unlink()


class TestApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from http.server import ThreadingHTTPServer
        from enetenv import service
        config.preparer()
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), service._Gestionnaire)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def _req(self, chemin, corps=None, jeton=None, hote=None):
        h = {"Content-Type": "application/json"}
        if jeton:
            h["X-Enetenv-Token"] = jeton
        if hote:
            h["Host"] = hote
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{chemin}", headers=h,
                                     data=None if corps is None else json.dumps(corps).encode())
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read()) if chemin.startswith("/api") else r.read()
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_etat_et_page(self):
        code, e = self._req("/api/etat")
        self.assertEqual(code, 200)
        self.assertIn("total", e)
        code, page = self._req("/")
        self.assertIn(b"eNetenv", page)

    def test_post_sans_jeton_refuse(self):
        self.assertEqual(self._req("/api/collecte", {})[0], 403)
        self.assertEqual(self._req("/api/collecte", {}, jeton="faux")[0], 403)

    def test_hote_etranger_refuse(self):
        self.assertEqual(self._req("/api/etat", hote="attaquant.example")[0], 403)


if __name__ == "__main__":
    unittest.main()


class TestSortieRedirigee(unittest.TestCase):
    def test_cp1252_ne_plante_pas(self):
        import subprocess
        env = dict(os.environ, PYTHONIOENCODING="cp1252", ENETENV_DATA=TMP)
        r = subprocess.run([sys.executable, "-m", "enetenv", "config", "gidat.hote", "192.0.2.1"],
                           cwd=pathlib.Path(__file__).resolve().parents[1], env=env, capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr.decode("cp1252", "replace"))
        self.assertIn(b"gidat.hote", r.stdout)


class TestCorrectifs013(unittest.TestCase):
    def test_abomey_calavi_est_une_commune(self):
        self.assertEqual(lieux.connus("Abomey-Calavi : bassins de rétention")[0], ("Abomey-Calavi", "commune"))
        self.assertEqual(lieux.connus("Inondation à Calavi")[0], ("Calavi", "quartier"))

    def test_meme_media_deux_domaines_ne_corrobore_pas(self):
        if config.BASE.exists():
            config.BASE.unlink()
        con = connexion()
        pipeline.ajouter(con, "gnews", "https://beninwebtv.com/a", "Godomey : travaux de la route",
                         domaine_source="beninwebtv.com")
        pipeline.ajouter(con, "gnews", "https://beninwebtv.bj/b", "Route de Godomey : le chantier avance",
                         domaine_source="beninwebtv.bj")
        pipeline.evaluer_tout(con, FauxGeo(), 0.7)
        self.assertEqual([r[0] for r in con.execute("SELECT statut FROM mention")], ["candidat", "candidat"])
        con.close()


class TestMiseAJour(unittest.TestCase):
    def _faux_get(self, zip_octets, sha):
        def get(url, **_k):
            if "api.github.com" in url:
                return json.dumps({"tag_name": "v9.9.9", "html_url": "https://github.com/x",
                                   "assets": [{"name": "eNetenv-v9.9.9-windows.zip",
                                               "browser_download_url": "https://x/z.zip",
                                               "digest": f"sha256:{sha}"}]}).encode()
            return zip_octets
        return get

    def _zip(self, noms):
        import io
        import zipfile
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            for n in noms:
                z.writestr(n, "x")
        return b.getvalue()

    def test_versions(self):
        from enetenv import maj
        self.assertGreater(maj._tuple("v0.1.10"), maj._tuple("0.1.9"))

    def test_telechargement_verifie(self):
        import hashlib
        from unittest import mock
        from enetenv import maj
        z = self._zip(["installer.ps1", "enetenv.exe"])
        with mock.patch.object(maj.net, "get", self._faux_get(z, hashlib.sha256(z).hexdigest())), \
                mock.patch.object(maj.os, "name", "posix"):
            self.assertTrue(maj.lancer(echo=lambda *_: None))
        with mock.patch.object(maj.net, "get", self._faux_get(z, "0" * 64)):
            with self.assertRaises(RuntimeError):
                maj.lancer(echo=lambda *_: None)

    def test_chemin_suspect_refuse(self):
        import hashlib
        from unittest import mock
        from enetenv import maj
        z = self._zip(["../evil.ps1", "installer.ps1"])
        with mock.patch.object(maj.net, "get", self._faux_get(z, hashlib.sha256(z).hexdigest())):
            with self.assertRaises(RuntimeError):
                maj.lancer(echo=lambda *_: None)


class TestThemesEtendus(unittest.TestCase):
    def test_exemples(self):
        cas = {
            "Pluie diluvienne à Godomey : plusieurs quartiers sous les eaux": ["inondation", "meteo"],
            "Le pont de Kpédékpo s'est effondré": ["degat_infrastructure"],
            "Un poteau électrique tombé à Akpakpa, la SBEE à pied d'œuvre": ["electricite"],
            "Coupure d'eau à Calavi : la SONEB s'explique": ["eau"],
            "Incendie au marché Dantokpa": ["incendie"],
            "Accident sur la RNIE 1 à Pahou": ["accident"],
            "Perturbation du réseau MTN à Parakou": ["telecom"],
        }
        for titre, attendus in cas.items():
            t = themes.themes(titre)
            for a in attendus:
                self.assertIn(a, t, f"{titre} → {t}")

    def test_etats(self):
        self.assertEqual(themes.etat("Coupure d'électricité : le courant rétabli à Cotonou"), "termine")
        self.assertEqual(themes.etat("Effondrement du pont : la mairie dément, c'est une infox"), "dementi")
        self.assertEqual(themes.etat("Le pont de Kpédékpo s'est effondré"), "incident")
        self.assertEqual(themes.etat("Les travaux de l'échangeur avancent"), "en_cours")
        self.assertEqual(themes.etat("Lancement prochain des travaux de pavage"), "annonce")


class TestRelations(unittest.TestCase):
    def setUp(self):
        if config.BASE.exists():
            config.BASE.unlink()
        self.con = connexion()
        self.geo = FauxGeo()

    def tearDown(self):
        self.con.close()

    def _ajouter(self, url, titre, date, dom=None):
        pipeline.ajouter(self.con, "gnews", url, titre, publie_le=date, domaine_source=dom)
        return pipeline.evaluer_tout(self.con, self.geo, 0.7)

    def _m(self, i):
        return self.con.execute("SELECT * FROM mention WHERE id = ?", (i,)).fetchone()

    def test_appui_puis_dementi_officiel(self):
        self._ajouter("https://lanation.bj/a", "Le pont de Kpédékpo s'est effondré", "2026-12-01T08:00:00+00:00")
        self.assertEqual(self._m(1)["statut"], "candidat")                   # presse seule : 0,4 + 0,2
        self._ajouter("https://ortb.bj/b", "Kpédékpo : le pont effondré, la circulation coupée",
                      "2026-12-01T12:00:00+00:00")
        self.assertEqual(self._m(1)["statut"], "valide")                     # appuyée par un autre média
        self.assertEqual(self._m(1)["n_appuis"], 1)
        self.con.execute("UPDATE mention SET deja_envoye = 1, envoye_le = 'x' WHERE id = 1")
        self._ajouter("https://sirat.bj/c", "Pont de Kpédékpo : la SIRAT dément tout effondrement, une infox",
                      "2026-12-02T09:00:00+00:00", dom="sirat.bj")
        m1 = self._m(1)
        self.assertEqual(m1["n_contra"], 1)
        self.assertEqual(m1["statut"], "conteste")                           # démenti officiel
        self.assertIsNone(m1["envoye_le"])                                   # repartira : RETRAIT chez GIDAT
        self.assertEqual(self._m(3)["statut"], "valide")                     # le démenti officiel est validé
        chemin, n = envoi.exporter(self.con)
        lignes = {json.loads(x)["id"]: json.loads(x) for x in list(open(chemin, encoding="utf-8"))[1:]}
        self.assertTrue(lignes[m1["uuid"]]["retire"])
        chemin.unlink()

    def test_evolution_annonce_puis_termine(self):
        self._ajouter("https://lanation.bj/a", "Lancement prochain des travaux du carrefour Vèdoko",
                      "2026-01-10T08:00:00+00:00")
        self._ajouter("https://ortb.bj/b", "Carrefour Vèdoko : l'échangeur inauguré", "2026-11-20T08:00:00+00:00")
        rel = pipeline.relations(self.con, 1)
        self.assertEqual([t for t, _r in rel], ["suit"])

    def test_meme_media_ne_s_appuie_pas(self):
        self._ajouter("https://beninwebtv.com/a", "Inondation à Godomey", "2026-12-01T08:00:00+00:00")
        self._ajouter("https://beninwebtv.bj/b", "Godomey sous les eaux", "2026-12-01T09:00:00+00:00")
        self.assertEqual(pipeline.relations(self.con, 1), [])


class TestFlux(unittest.TestCase):
    RSS = b"""<?xml version="1.0"?><rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/"><channel>
<item><title>Pluie diluvienne &#224; Godomey</title><link>https://www.beninwebtv.com/a/</link>
<pubDate>Fri, 04 Dec 2026 11:55:14 +0000</pubDate>
<description><![CDATA[<p>Plusieurs quartiers <b>sous les eaux</b>. Lire la suite</p>]]></description>
<media:content url="https://img.example/a.jpg" type="image/jpeg"/></item>
<item><title>CAF Awards : le S&#233;n&#233;gal conteste</title><link>https://www.beninwebtv.com/b/</link></item>
</channel></rss>"""
    ATOM = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Incendie au march&#233; Dantokpa</title><link href="https://ex.bj/c"/>
<updated>2026-12-03T10:00:00Z</updated><summary>Le feu a ravag&#233; des boutiques.</summary></entry></feed>"""

    def test_rss_et_atom(self):
        from enetenv import connecteurs
        a = connecteurs.lire_flux(self.RSS)
        self.assertEqual(a[0]["titre"], "Pluie diluvienne à Godomey")
        self.assertEqual(a[0]["resume"], "Plusieurs quartiers sous les eaux.")
        self.assertEqual(a[0]["media"], "https://img.example/a.jpg")
        self.assertTrue(a[0]["publie"].startswith("2026-12-04T11:55:14"))
        b = connecteurs.lire_flux(self.ATOM)
        self.assertEqual((b[0]["lien"], b[0]["publie"][:10]), ("https://ex.bj/c", "2026-12-03"))

    def test_collecte_rss_puis_evaluation(self):
        from unittest import mock
        from enetenv import connecteurs, modele, moteur
        if config.BASE.exists():
            config.BASE.unlink()
        con = connexion()
        cid = modele.categorie_enregistrer(con, {"nom": "Test"})
        rid = modele.requete_enregistrer(con, {"categorie_id": cid, "nom": "flux", "connecteur": "rss",
                                               "params": {"urls": ["https://x/feed"]}, "filtres": []})
        with mock.patch.object(connecteurs.net, "get", lambda *a, **k: self.RSS):
            b = moteur.executer_requete(con, modele.requete(con, rid), lambda *a: None)
        self.assertEqual(b["nouvelles"], 2)
        pipeline.evaluer_tout(con, FauxGeo(), 0.7)
        r = {x["titre"]: x for x in con.execute("SELECT * FROM mention")}
        self.assertEqual(r["Pluie diluvienne à Godomey"]["themes"], "meteo,inondation")
        self.assertEqual(r["Pluie diluvienne à Godomey"]["lieu"], "Godomey")
        self.assertEqual(r["CAF Awards : le Sénégal conteste"]["statut"], "hors_sujet")
        con.close()


class TestFiltres(unittest.TestCase):
    def setUp(self):
        from enetenv import filtres as F
        self.F = F

    def test_traduction_google(self):
        f = self.F.normaliser([{"type": "tous_mots", "valeur": "pont, route"}, {"type": "phrase", "valeur": ["pont effondré"]},
                               {"type": "un_de", "valeur": ["Cotonou", "Abomey-Calavi"]}, {"type": "exclure", "valeur": "football"},
                               {"type": "site", "valeur": ["lanation.bj", "ortb.bj"]}, {"type": "periode_jours", "valeur": "7"},
                               {"type": "tous_mots", "valeur": ""}, {"type": "inconnu", "valeur": "x"}])
        self.assertEqual(len(f), 6)
        q = self.F.requete_google(f)
        self.assertEqual(q, 'pont route "pont effondré" (Cotonou OR Abomey-Calavi) -football '
                            '(site:lanation.bj OR site:ortb.bj) when:7d')
        self.assertIn("(domain:lanation.bj OR domain:ortb.bj)", self.F.requete_gdelt(f))

    def test_verification_locale(self):
        f = self.F.normaliser([{"type": "un_de", "valeur": ["inondation", "pluie"]}, {"type": "exclure", "valeur": "Lomé"},
                               {"type": "site", "valeur": "beninwebtv.com"}, {"type": "motif", "valeur": ["telephone"]}])
        ok = {"titre": "Inondation à Godomey", "resume": "Appelez le 01 97 00 00 00", "domaine": "beninwebtv.com"}
        self.assertEqual(self.F.verifier(ok, f), (True, None))
        self.assertFalse(self.F.verifier(dict(ok, domaine="x.com"), f)[0])
        self.assertFalse(self.F.verifier(dict(ok, titre="Inondation à Lomé"), f)[0])
        self.assertFalse(self.F.verifier(dict(ok, resume="rien"), f)[0])
        self.assertTrue(self.F.verifier(dict(ok, domaine="www.beninwebtv.com".removeprefix("www.")), f)[0])

    def test_regex_invalide_refusee(self):
        with self.assertRaises(ValueError):
            self.F.normaliser([{"type": "regex", "valeur": "(non fermé"}])

    def test_extraction(self):
        d = self.F.extraire("Communiqué N°148/2026 : fermeture de la RNIE 4 au PK 35+375 sur 15,6 km, coût 2,5 milliards FCFA, "
                            "numéro vert 7414, le 13 décembre 2026 de 00h à 6h ; 120 ménages sinistrés")
        self.assertEqual(d["communique"], ["n°148/2026"])
        self.assertEqual(d["route"], ["rnie 4"])
        self.assertEqual(d["pk"], ["pk 35+375"])
        self.assertEqual(d["numero_vert"], ["7414"])
        self.assertIn("2,5 milliards fcfa", d["montant"])
        self.assertIn("13 decembre 2026", d["date"])
        self.assertIn("120 menages", d["nombre_personnes"][0])


class TestModele(unittest.TestCase):
    def setUp(self):
        if config.BASE.exists():
            config.BASE.unlink()
        self.con = connexion()

    def tearDown(self):
        self.con.close()

    def test_migration_de_l_existant(self):
        from enetenv import modele
        noms = [c["nom"] for c in modele.categories(self.con)]
        self.assertIn("Officiel", noms)
        self.assertIn("Google Actualités", noms)
        sirat = [r for r in modele.requetes(self.con) if r["connecteur"] == "wordpress"][0]
        self.assertEqual(sirat["params"]["site"], "https://www.sirat.bj")

    def test_requete_invalide(self):
        from enetenv import modele
        cid = modele.categorie_enregistrer(self.con, {"nom": "X"})
        with self.assertRaises(ValueError):
            modele.requete_enregistrer(self.con, {"categorie_id": cid, "nom": "r", "connecteur": "rss", "params": {}})
        with self.assertRaises(ValueError):
            modele.requete_enregistrer(self.con, {"categorie_id": cid, "nom": "r", "connecteur": "nimporte", "params": {}})

    def test_theme_de_categorie_et_apercu(self):
        from unittest import mock
        from enetenv import connecteurs, modele, moteur
        cid = modele.categorie_enregistrer(self.con, {"nom": "Marchés", "themes": ["marches"]})
        rid = modele.requete_enregistrer(self.con, {"categorie_id": cid, "nom": "flux", "connecteur": "rss",
                                                    "params": {"urls": ["https://x"]},
                                                    "filtres": [{"type": "tous_mots", "valeur": "Dantokpa"}]})
        self.con.commit()
        rss = (b'<rss><channel><item><title>Le march\xc3\xa9 Dantokpa rouvre</title><link>https://a.bj/1</link></item>'
               b'<item><title>Autre sujet</title><link>https://a.bj/2</link></item></channel></rss>')
        with mock.patch.object(connecteurs.net, "get", lambda *a, **k: rss):
            ap = moteur.tester({"connecteur": "rss", "params": {"urls": ["https://x"]},
                                "filtres": [{"type": "tous_mots", "valeur": "Dantokpa"}]})
            self.assertEqual((ap["gardes"], ap["ecartes"]), (1, 1))
            self.assertEqual(self.con.execute("SELECT count(*) FROM mention").fetchone()[0], 0)   # rien enregistré
            moteur.executer_requete(self.con, modele.requete(self.con, rid), lambda *a: None)
        pipeline.evaluer_tout(self.con, FauxGeo(), 0.7)
        m = self.con.execute("SELECT * FROM mention").fetchone()
        self.assertEqual(m["themes"], "marches")      # thème donné par la catégorie
        self.assertEqual(modele.stats_requetes(self.con)[rid]["n"], 1)


class TestV04(unittest.TestCase):
    def setUp(self):
        if config.BASE.exists():
            config.BASE.unlink()
        self.con = connexion()

    def tearDown(self):
        self.con.close()

    def test_theme_personnalise_et_desactive(self):
        themes.enregistrer(self.con, {"code": "marches", "libelle": "Marchés", "mots": "marche*, dantokpa"})
        themes.enregistrer(self.con, {"code": "incendie", "libelle": "Incendie", "actif": False})
        self.con.commit()
        themes.recharger(self.con, forcer=True)
        t = themes.themes("Incendie au marché Dantokpa")
        self.assertIn("marches", t)
        self.assertNotIn("incendie", t)
        themes.reinitialiser(self.con, "incendie")
        self.con.commit()
        themes.recharger(self.con, forcer=True)
        self.assertIn("incendie", themes.themes("Incendie au marché Dantokpa"))
        with self.assertRaises(ValueError):
            themes.enregistrer(self.con, {"code": "x", "libelle": "X", "mode": "regex", "mots": "(oups"})

    def test_lieu_personnel_prioritaire(self):
        lieux.lieu_enregistrer(self.con, {"nom": "carrefour Vèdoko", "alias": "Vedoko, Vèdoko", "type": "objet",
                                          "lat": 6.3801, "lon": 2.3912})
        self.con.commit()
        lieux.recharger(self.con)
        g = FauxGeo()
        r = lieux.localiser("Les travaux de l'échangeur de Vèdoko avancent", g)
        self.assertEqual(r, ("carrefour Vèdoko", "objet", 6.3801, 2.3912))
        self.assertEqual(g.requetes, [])           # pas besoin d'OpenStreetMap
        with self.assertRaises(ValueError):
            lieux.lieu_enregistrer(self.con, {"nom": "Paris", "lat": 48.8, "lon": 2.3})

    def test_connecteur_json(self):
        from unittest import mock
        from enetenv import connecteurs
        rep = json.dumps({"data": {"items": [
            {"headline": "Coupure d'eau à Calavi", "link": "https://api.x/1", "ts": 1765180800,
             "src": {"name": "Agence X"}},
            {"headline": "sans lien"}]}}).encode()
        vu = {}

        def faux_get(url, **k):
            vu["url"], vu["entetes"] = url, k.get("entetes")
            return rep
        params = {"url": "https://api.x/search?q={q}&key={secret:api_x}", "entetes": ["X-Cle: {secret:api_x}"],
                  "chemin_liste": "data.items", "champ_titre": "headline", "champ_lien": "link", "champ_date": "ts",
                  "champ_source": "src.name"}
        with mock.patch.object(connecteurs.net, "get", faux_get):
            arts, _c, info = connecteurs.chercher("json", params, [{"type": "tous_mots", "valeur": ["eau"]}], {},
                                                  {"secrets": {"api_x": "S3CRET"}})
        self.assertEqual(len(arts), 1)
        self.assertEqual((arts[0]["titre"], arts[0]["source_nom"]), ("Coupure d'eau à Calavi", "Agence X"))
        self.assertTrue(arts[0]["publie"].startswith("2025-12-08"))
        self.assertIn("key=S3CRET", vu["url"])
        self.assertEqual(vu["entetes"]["X-Cle"], "S3CRET")
        self.assertNotIn("S3CRET", info["url"])      # jamais affiché dans l'aperçu
        with self.assertRaises(ValueError):
            connecteurs.chercher("json", dict(params, url="https://a/{secret:inconnu}"), [], {}, {"secrets": {}})

    def test_score_reglable(self):
        cfg = config.charger()
        cfg["score"]["base"]["presse"] = 0.9
        config.sauver(cfg)
        try:
            pipeline.ajouter(self.con, "gnews", "https://lanation.bj/z", "Inondation à Godomey")
            pipeline.evaluer_tout(self.con, FauxGeo(), 0.7)
            self.assertEqual(self.con.execute("SELECT statut FROM mention").fetchone()[0], "valide")
        finally:
            cfg["score"]["base"]["presse"] = 0.4
            config.sauver(cfg)


def _serveur_s3():
    """Serveur S3 local (moto) si disponible, sinon None (les tests R2 sont alors ignorés)."""
    try:
        from moto.server import ThreadedMotoServer
    except ImportError:
        return None
    srv = ThreadedMotoServer(ip_address="127.0.0.1", port=0)
    srv.start()
    return srv


class TestSauvegardes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = _serveur_s3()
        if cls.srv:
            h, p = cls.srv.get_host_and_port()
            cls.endpoint = f"http://{h}:{p}"

    @classmethod
    def tearDownClass(cls):
        if cls.srv:
            cls.srv.stop()

    def setUp(self):
        if config.BASE.exists():
            config.BASE.unlink()
        import shutil
        shutil.rmtree(config.DATA / "sauvegardes", ignore_errors=True)
        shutil.rmtree(config.PRIVE, ignore_errors=True)
        from enetenv import modele
        modele.secret_ecrire("sauvegarde_phrase", "une phrase assez longue")
        self.con = connexion()
        pipeline.ajouter(self.con, "gnews", "https://lanation.bj/svg", "Inondation à Godomey")
        self.con.commit()

    def tearDown(self):
        self.con.close()

    def test_sans_r2_copie_locale_chiffree(self):
        from enetenv import sauvegarde
        m = sauvegarde.sauvegarder()
        self.assertFalse(m["complet_r2"])
        part = (config.DATA / "sauvegardes" / m["id"] / "part-0001.bin").read_bytes()
        self.assertTrue(part.startswith(b"ENV1"))
        self.assertNotIn(b"SQLite", part)                      # chiffré
        self.assertEqual(sauvegarde.lister()["sauvegardes"][0]["id"], m["id"])

    def test_sans_phrase_refuse(self):
        from enetenv import modele, sauvegarde
        modele.secret_ecrire("sauvegarde_phrase", "")
        with self.assertRaises(sauvegarde.ErreurSauvegarde):
            sauvegarde.sauvegarder()

    def test_r2_debordement_basculement_restauration(self):
        if not self.srv:
            self.skipTest("moto absent")
        from unittest import mock
        import shutil
        from enetenv import s3, sauvegarde
        for b in ("seau-a", "seau-b"):
            seau = s3.Seau(self.endpoint, b, "test", "test", "us-east-1")
            seau._requete("PUT")                                # création du bucket
        # A : prioritaire mais petite (≈ 2 morceaux), B : grande ; C : injoignable (bascule)
        ida = sauvegarde.destination_enregistrer(self.con, {"nom": "A", "endpoint": self.endpoint.replace("http", "https"),
                                                           "bucket": "seau-a", "quota_go": "0.000002", "priorite": 1,
                                                           "acces": "test", "secret": "test", "region": "us-east-1"})
        idb = sauvegarde.destination_enregistrer(self.con, {"nom": "B", "endpoint": self.endpoint.replace("http", "https"),
                                                           "bucket": "seau-b", "quota_go": "1", "priorite": 2,
                                                           "acces": "test", "secret": "test", "region": "us-east-1"})
        sauvegarde.destination_enregistrer(self.con, {"nom": "C", "endpoint": "https://127.0.0.1:9", "bucket": "x",
                                                      "quota_go": "1", "priorite": 0, "acces": "t", "secret": "t"})
        # moto parle http : on remet l'endpoint réel (l'enregistrement exige https)
        self.con.execute("UPDATE destination SET endpoint = ? WHERE id IN (?, ?)", (self.endpoint, ida, idb))
        self.con.commit()
        with mock.patch.object(sauvegarde, "TAILLE_MORCEAU", 1024):
            m = sauvegarde.sauvegarder()
        self.assertTrue(m["complet_r2"])
        cles = {v["nom"]: k for k, v in m["destinations"].items()}
        self.assertNotIn("C", cles)                             # injoignable : écartée
        places = [e for x in m["morceaux"] for e in x["emplacements"]]
        self.assertIn(cles["A"], places)                        # A remplie d'abord…
        self.assertIn(cles["B"], places)                        # …puis débordement sur B
        self.assertLess(places.count(cles["A"]), len(m["morceaux"]))
        # Restauration depuis les R2 seuls (copie locale supprimée), après avoir modifié la base
        shutil.rmtree(config.DATA / "sauvegardes" / m["id"])
        self.con.execute("DELETE FROM mention")
        self.con.commit()
        self.con.close()
        r = sauvegarde.restaurer(m["id"])
        self.assertTrue(r["ok"])
        self.con = connexion()
        self.assertEqual(self.con.execute("SELECT titre FROM mention").fetchone()[0], "Inondation à Godomey")
        with self.assertRaises(sauvegarde.ErreurSauvegarde):
            sauvegarde.restaurer(m["id"], phrase="mauvaise phrase secrète")


class TestRobots(unittest.TestCase):
    """Un petit site local : accueil → 2 pages, un PDF, une page interdite par robots.txt, un lien externe."""
    @classmethod
    def setUpClass(cls):
        import http.server
        import functools
        cls.dossier = tempfile.mkdtemp(prefix="site-")
        d = pathlib.Path(cls.dossier)
        (d / "robots.txt").write_text("User-agent: *\nDisallow: /prive/\n")
        (d / "index.html").write_text("""<html><head><title>Accueil Mairie</title></head><body>
          <nav><a href="/menu.html">menu</a></nav>
          <a href="/inondation.html">Inondation</a> <a href="/travaux.html#x">Travaux</a>
          <a href="/docs/communique.pdf">Communiqué N°12 sur le pavage</a> <a href="/prive/secret.html">privé</a>
          <a href="http://localhost:{port}/externe.html">ailleurs</a></body></html>""", encoding="utf-8")
        (d / "inondation.html").write_text("""<html><head><title>Inondation à Godomey</title>
          <meta property="article:published_time" content="2026-12-08T10:00:00+01:00"></head>
          <body><script>var x=1</script><p>Les eaux ont envahi plusieurs maisons à Godomey. Jules Mahounou a témoigné.</p></body></html>""", encoding="utf-8")
        (d / "travaux.html").write_text("<html><title>Travaux de pavage</title><p>Pavage à Akpakpa.</p></html>", encoding="utf-8")
        (d / "externe.html").write_text("<html><title>Page externe</title><p>Rien.</p></html>", encoding="utf-8")
        (d / "prive").mkdir()
        (d / "prive" / "secret.html").write_text("<html><title>secret</title></html>", encoding="utf-8")
        (d / "docs").mkdir()
        (d / "docs" / "communique.pdf").write_bytes(b"%PDF-1.4")
        h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=cls.dossier)
        h.log_message = lambda *a: None
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
        cls.port = cls.srv.server_address[1]
        idx = d / "index.html"
        idx.write_text(idx.read_text(encoding="utf-8").replace("{port}", str(cls.port)), encoding="utf-8")
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        if config.BASE.exists():
            config.BASE.unlink()
        from enetenv import robot
        robot._robots.clear()
        robot._dernier.clear()
        self.con = connexion()
        self.con.execute("UPDATE robot SET actif = 0")
        self.base = f"http://127.0.0.1:{self.port}/"

    def tearDown(self):
        self.con.close()

    def _explorer(self, perimetre):
        from unittest import mock
        from enetenv import robot
        robot.enregistrer(self.con, {"nom": "test", "perimetre": perimetre, "graines": self.base, "profondeur": 2})
        self.con.commit()
        with mock.patch.object(robot, "_delai", lambda d: 0):
            for _ in range(30):
                if robot.pas(self.con, None) is None:
                    break
        return {r["url"].replace(self.base, "/").replace(f"http://localhost:{self.port}/", "EXT/"): r["etat"]
                for r in self.con.execute("SELECT * FROM page WHERE robot_id = (SELECT max(id) FROM robot)")}

    def test_benin_respecte_robots_et_perimetre(self):
        pages = self._explorer("benin")
        self.assertEqual(pages["/inondation.html"], "ok")
        self.assertEqual(pages["/travaux.html"], "ok")           # fragment retiré
        self.assertEqual(pages["/docs/communique.pdf"], "pdf")   # noté, pas téléchargé
        self.assertEqual(pages["/prive/secret.html"], "interdit")  # robots.txt respecté
        self.assertIn("/menu.html", pages)                       # menus suivis (rubriques du site), texte non indexé
        self.assertNotIn("EXT/externe.html", pages)              # hors périmètre Bénin
        pdf = self.con.execute("SELECT titre FROM page WHERE url LIKE '%communique.pdf'").fetchone()[0]
        self.assertIn("Communiqué N°12", pdf)

    def test_monde_suit_les_liens_externes(self):
        pages = self._explorer("monde")
        self.assertEqual(pages.get("EXT/externe.html"), "ok")

    def test_recherche_et_requete_sur_l_index(self):
        from enetenv import modele, moteur
        self._explorer("benin")
        cid = modele.categorie_enregistrer(self.con, {"nom": "Moi"})
        rid = modele.requete_enregistrer(self.con, {"categorie_id": cid, "nom": "nom", "connecteur": "index",
                                                    "params": {"robot": "tous"},
                                                    "filtres": [{"type": "phrase", "valeur": "jules mahounou"}]})
        self.con.commit()
        b = moteur.executer_requete(self.con, modele.requete(self.con, rid), lambda *a: None)
        self.assertEqual(b["nouvelles"], 1)
        m = self.con.execute("SELECT * FROM mention").fetchone()
        self.assertEqual(m["titre"], "Inondation à Godomey")
        self.assertTrue(m["publie_le"].startswith("2026-12-08"))
        b2 = moteur.executer_requete(self.con, modele.requete(self.con, rid), lambda *a: None)
        self.assertEqual(b2["articles"], 0)                       # ensuite : seulement les pages nouvelles/modifiées
