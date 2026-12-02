"""Anciens dossiers « à compléter sur le terrain » : au moins 2 points géométriques à collecter, affichés sur la carte."""
import io
import re

from app import constants as C
from app.extensions import db
from app.models import AuditLog, Dossier, PointTerrain

from test_mutations import saisir
from test_partages import numero

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


def numeriser(client, points_requis=True, identite="CNI-PT", ile="1", **extra):
    data = {"proprio_nom": "Hachim", "proprio_prenom": "Saïd", "proprio_identite": identite, "ile_id": ile, "commune": "Moroni",
            "reference_archive": "A-2001/3", "annee": "2001", "type_document": ["Titre foncier"], "libelle_document": [""],
            "fichiers": (io.BytesIO(PDF), "titre.pdf"), **extra}
    if points_requis:
        data["points_requis"] = "1"
    r = client.post("/dossiers/ancien/nouveau", content_type="multipart/form-data", data=data)
    assert r.status_code == 302, r.data.decode()
    return int(r.headers["Location"].rstrip("/").split("/")[-1])


def point(client, did, lat="-11.70412", lon="43.25500", **extra):
    return client.post(f"/dossiers/{did}/points", data={"latitude": lat, "longitude": lon, **extra}, follow_redirects=True)


def etat(app, did):
    with app.app_context():
        d = db.session.get(Dossier, did)
        return d.points_requis, len(d.points_actifs), d.incomplet


# ------------------------------------------------------------------ option à la numérisation
def test_formulaire_propose_l_option(app, login):
    page = login("dom").get("/dossiers/ancien/nouveau").data.decode()
    assert 'name="points_requis"' in page and "Dossier à compléter sur le terrain" in page and "2 points géométriques" in page
    assert 'name="points_requis"' not in login("dom").get("/dossiers/nouveau").data.decode()            # seulement pour les anciens dossiers


def test_ancien_dossier_incomplet_a_la_creation(app, login):
    dom = login("dom")
    did = numeriser(dom)
    assert etat(app, did) == (True, 0, True)
    page = dom.get(f"/dossiers/{did}").data.decode()
    assert "Dossier incomplet" in page and "0/2" in page and 'id="points-terrain"' in page and "Ajouter un point" in page
    with app.app_context():
        assert AuditLog.query.filter_by(action="points_terrain_requis").count() == 1
    normal = numeriser(dom, points_requis=False, identite="CNI-N")
    assert etat(app, normal) == (False, 0, False)
    assert "Dossier incomplet" not in dom.get(f"/dossiers/{normal}").data.decode()


# ------------------------------------------------------------------ ajout de points
def test_il_faut_deux_points_pour_completer_le_dossier(app, login):
    dom = login("dom")
    did = numeriser(dom)
    page = point(dom, did, nom="Borne nord", precision_m="3.5", releve_le="2026-11-20", note="Angle du mur").data.decode()
    assert "Point « Borne nord » enregistré (1/2 minimum)" in page and "Incomplet : 1/2 points" in page
    assert etat(app, did) == (True, 1, True)
    page = point(dom, did, lat="-11,70430", lon="43,25520").data.decode()                        # virgule décimale acceptée
    assert "Le dossier est maintenant complet" in page and "Complet : 2 points" in page and "Dossier incomplet" not in page
    assert etat(app, did) == (True, 2, False)
    with app.app_context():
        p1, p2 = PointTerrain.query.order_by(PointTerrain.id).all()
        assert (p1.nom, p1.precision_m, p1.cree_par.username, str(p1.releve_le)) == ("Borne nord", 3.5, "dom", "2026-11-20")
        assert p2.nom == "Point 2" and abs(p2.latitude + 11.7043) < 1e-9
        assert AuditLog.query.filter_by(action="point_terrain_ajoute").count() == 2 and AuditLog.query.filter_by(action="dossier_complete_points").count() == 1
    assert "Complet : 3 points" in point(dom, did, lat="-11.7045", lon="43.2553").data.decode()   # d'autres points restent possibles


def test_validation_des_coordonnees(app, login):
    dom = login("dom")
    did = numeriser(dom)
    assert "obligatoire" in point(dom, did, lat="").data.decode()
    assert "nombre en degrés décimaux" in point(dom, did, lat="abc").data.decode()
    assert "pas situé aux Comores" in point(dom, did, lat="11.70412").data.decode()               # latitude sans le signe moins
    assert "pas situé aux Comores" in point(dom, did, lat="43.255", lon="-11.704").data.decode()  # latitude et longitude inversées
    assert "hors du globe" in point(dom, did, lat="-95").data.decode()
    assert "précision doit être comprise" in point(dom, did, precision_m="5000").data.decode()
    assert "dans le futur" in point(dom, did, releve_le="2099-01-01").data.decode()
    assert "date du relevé est invalide" in point(dom, did, releve_le="31/02/2026").data.decode()
    assert "trop long" in point(dom, did, nom="x" * 81).data.decode()
    assert etat(app, did) == (True, 0, True)
    point(dom, did)
    assert "déjà enregistré" in point(dom, did).data.decode() and etat(app, did)[1] == 1           # même point refusé
    assert "plus de 5 km" in point(dom, did, lat="-11.30", lon="43.28").data.decode() and etat(app, did)[1] == 2


def test_droits_d_ajout(app, login):
    dom = login("dom")
    did = numeriser(dom)
    for qui in ("pub", "dir", "admin", "dom"):                                                    # tous ceux qui numérisent peuvent collecter
        assert point(login(qui), did, lat=f"-11.70{ord(qui[0]) % 9}1").status_code == 200
        assert etat(app, did)[1] >= 1
    assert login("priv1").post(f"/dossiers/{did}/points", data={"latitude": "-11.7", "longitude": "43.2"}).status_code == 404
    assert login("fp").post(f"/dossiers/{did}/points", data={"latitude": "-11.7", "longitude": "43.2"}).status_code in (403, 404)
    normal = numeriser(dom, points_requis=False, identite="CNI-N")
    assert dom.post(f"/dossiers/{normal}/points", data={"latitude": "-11.7", "longitude": "43.2"}).status_code == 403   # collecte non activée
    nouveau = creer(login)
    assert dom.post(f"/dossiers/{nouveau}/points", data={"latitude": "-11.7", "longitude": "43.2"}).status_code == 404  # pas un ancien dossier


def creer(login):
    from conftest import creer_dossier

    return creer_dossier(login("pub"))


def test_les_agents_restent_limites_a_leur_ile(app, login):
    from test_iles import compte

    compte(app, "agent.mwali", C.TOPO_PUBLIC, ile_id=3)
    did = numeriser(login("admin"), ile="1")
    assert login("agent.mwali").post(f"/dossiers/{did}/points", data={"latitude": "-11.7", "longitude": "43.2"}).status_code == 404
    assert login("agent.mwali").get(f"/dossiers/{did}").status_code == 404


def test_dossier_bloque_ne_recoit_pas_de_point(app, login):
    from test_blocages import signaler

    dom = login("dom")
    did = numeriser(dom)
    signaler(dom, did)
    assert dom.post(f"/dossiers/{did}/points", data={"latitude": "-11.7", "longitude": "43.2"}).status_code == 403


# ------------------------------------------------------------------ retrait
def test_retirer_un_point_avec_motif(app, login):
    dom = login("dom")
    did = numeriser(dom)
    point(dom, did, nom="A"); point(dom, did, nom="B", lat="-11.7045", lon="43.2553")
    assert etat(app, did) == (True, 2, False)
    with app.app_context():
        pid = PointTerrain.query.filter_by(nom="B").one().id
    assert login("pub").post(f"/dossiers/{did}/points/{pid}/retirer", data={"motif": "erreur"}).status_code == 403    # le topographe public ne retire pas
    page = dom.post(f"/dossiers/{did}/points/{pid}/retirer", data={"motif": ""}, follow_redirects=True).data.decode()
    assert "motif du retrait est obligatoire" in page and etat(app, did)[1] == 2
    page = dom.post(f"/dossiers/{did}/points/{pid}/retirer", data={"motif": "Mauvais relevé"}, follow_redirects=True).data.decode()
    assert "Le dossier redevient incomplet" in page and etat(app, did) == (True, 1, True) and "Points retirés (1)" in page and "Mauvais relevé" in page
    with app.app_context():
        assert PointTerrain.query.count() == 2                                              # jamais supprimé
        assert AuditLog.query.filter_by(action="point_terrain_retire").count() == 1
    assert "Vous ne pouvez pas retirer ce point" in dom.post(f"/dossiers/{did}/points/{pid}/retirer", data={"motif": "encore"}, follow_redirects=True).data.decode()   # déjà retiré


# ------------------------------------------------------------------ mutations bloquées tant que le dossier est incomplet
def test_pas_de_mutation_tant_que_le_dossier_est_incomplet(app, login):
    from app import mutations as M

    dom = login("dom")
    did = numeriser(dom)
    with app.app_context():
        assert not M.dossier_mutable(db.session.get(Dossier, did))
    assert "Nouvelle mutation" not in dom.get(f"/dossiers/{did}").data.decode()
    point(dom, did); point(dom, did, lat="-11.7045", lon="43.2553")
    with app.app_context():
        assert M.dossier_mutable(db.session.get(Dossier, did))
    assert "Nouvelle mutation" in dom.get(f"/dossiers/{did}").data.decode()


# ------------------------------------------------------------------ activer sur un dossier existant
def test_activer_la_collecte_sur_un_ancien_dossier_existant(app, login):
    dom = login("dom")
    did = numeriser(dom, points_requis=False)
    page = dom.get(f"/dossiers/{did}").data.decode()
    assert "Marquer à compléter sur le terrain" in page and "Dossier incomplet" not in page
    r = dom.post(f"/dossiers/{did}/points/activer", follow_redirects=True)
    assert "Incomplet : 0/2 points" in r.data.decode() and etat(app, did) == (True, 0, True)
    assert dom.post(f"/dossiers/{did}/points/activer").status_code == 403                    # déjà activé
    assert login("priv1").post(f"/dossiers/{did}/points/activer").status_code == 404


# ------------------------------------------------------------------ liste, menu et pastilles
def test_liste_des_anciens_et_filtre_des_incomplets(app, login):
    dom = login("dom")
    a = numeriser(dom, identite="CNI-A")                                  # incomplet
    b = numeriser(dom, identite="CNI-B")                                  # complet
    point(dom, b); point(dom, b, lat="-11.7045", lon="43.2553")
    c = numeriser(dom, points_requis=False, identite="CNI-C")             # jamais concerné
    page = dom.get("/dossiers/anciens").data.decode()
    assert "1 dossier" in page and "à compléter sur le terrain" in page and "Incomplet 0/2" in page
    inc = dom.get("/dossiers/anciens?completude=incomplet").data.decode().split("<tbody>")[1]
    assert numero(app, a) in inc and numero(app, b) not in inc and numero(app, c) not in inc
    ok = dom.get("/dossiers/anciens?completude=complet").data.decode().split("<tbody>")[1]
    assert numero(app, a) not in ok and numero(app, b) in ok and numero(app, c) in ok
    menu = page.split('<nav class="sidebar')[1].split("</nav>")[0]
    assert re.search(r"Anciens dossiers<span class=\"badge text-bg-warning float-end\"[^>]*>1</span>", menu)
    accueil = dom.get("/bienvenue").data.decode().split("Accès rapides")[1]
    assert "Anciens dossiers" in accueil and "text-bg-warning" in accueil.split("Anciens dossiers")[1].split("</a>")[0]      # pastille « à compléter »


# ------------------------------------------------------------------ carte
def test_les_points_apparaissent_sur_la_carte_generale(app, login):
    dom = login("dom")
    did = numeriser(dom)
    point(dom, did, nom="Borne nord", precision_m="2")
    donnees = dom.get("/carte/donnees.json").get_json()
    assert donnees["total"] == 0 and len(donnees["points"]["features"]) == 1                 # le dossier n'a pas de tracé : seulement ses points
    f = donnees["points"]["features"][0]
    assert f["geometry"]["coordinates"] == [43.255, -11.70412] and f["properties"]["nom"] == "Borne nord" and f["properties"]["incomplet"] is True
    assert f["properties"]["numero"] == numero(app, did) and f["properties"]["url"] == f"/dossiers/{did}"
    page = dom.get("/carte").data.decode()
    assert 'id="f-points"' in page and "Points terrain" in page
    assert dom.get("/carte/donnees.json?ile=2").get_json()["points"]["features"] == []                # filtre par île
    assert login("priv1").get("/carte/donnees.json").get_json()["points"]["features"] == []         # le topographe privé ne voit pas ces dossiers
    point(dom, did, lat="-11.7045", lon="43.2553")
    assert all(not x["properties"]["incomplet"] for x in dom.get("/carte/donnees.json").get_json()["points"]["features"])
    # un point retiré disparaît de la carte
    with app.app_context():
        pid = PointTerrain.query.order_by(PointTerrain.id).first().id
    dom.post(f"/dossiers/{did}/points/{pid}/retirer", data={"motif": "Erreur"})
    assert len(dom.get("/carte/donnees.json").get_json()["points"]["features"]) == 1


def test_carte_du_dossier_avec_points(app, login):
    dom = login("dom")
    did = numeriser(dom)
    point(dom, did, nom="Borne nord")
    page = dom.get(f"/dossiers/{did}").data.decode()
    assert 'id="carte-points"' in page and 'id="donnees-points"' in page and "carte_points.js" in page and "leaflet.min.js" in page
    assert "Borne nord" in page and "-11.704120" in page and "43.255000" in page
    assert 'id="btn-ma-position"' in page                                                   # bouton « Utiliser ma position »
    assert 'name="points_requis"' not in page


def test_carte_des_points_avec_un_trace_charge_leaflet_une_seule_fois(app, login):
    from test_carte import kml, points, televerser, LON, LAT

    dom = login("dom")
    did = numeriser(dom)
    televerser(dom, did, kml(points(LON, LAT, 60, 40)))
    point(dom, did)
    page = dom.get(f"/dossiers/{did}").data.decode()
    assert page.count("leaflet.min.js") == 1 and 'id="carte-points"' in page and 'id="carte-dossier"' in page
