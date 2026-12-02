import json


def test_application_installable_publique(app):
    c = app.test_client()                                                       # sans être connecté : le navigateur doit pouvoir tout lire
    m = c.get("/static/manifest.webmanifest")
    assert m.status_code == 200
    d = json.loads(m.data)
    assert d["display"] == "standalone" and d["start_url"] == "/" and d["short_name"] == "SIGF"
    for icone in d["icons"]:
        assert c.get(icone["src"]).status_code == 200
    sw = c.get("/sw.js")
    assert sw.status_code == 200 and sw.headers["Service-Worker-Allowed"] == "/"
    assert b'rel="manifest"' in c.get("/login").data


def test_controle_hebergeur_sans_connexion(app):
    r = app.test_client().get("/healthz")
    assert r.status_code == 200 and r.data == b"ok"
