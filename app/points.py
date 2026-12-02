"""Points géométriques collectés sur le terrain pour COMPLÉTER un ancien dossier.

Un ancien dossier numérisé peut être marqué « à compléter sur le terrain » : il n'est complet qu'avec au moins
C.POINTS_TERRAIN_MINIMUM points géométriques (coordonnées GPS relevées par des agents). Tant qu'il est incomplet, aucune mutation
n'est possible sur ce dossier. Les points apparaissent sur la carte (celle du dossier et la carte générale). Un point n'est jamais
supprimé : il est « retiré » avec un motif.
"""

import math
from datetime import date

from flask import Blueprint, abort, flash, redirect, request, url_for
from flask_login import current_user, login_required

from . import constants as C
from . import geo
from . import workflow as W
from .audit import audit
from .extensions import db
from .models import Dossier, PointTerrain, maintenant

bp = Blueprint("points", __name__)

PRECISION_MAX_M = 1000
DOUBLON_M = 0.5            # deux points à moins de 0,5 m sont considérés comme le même point
ECART_SUSPECT_M = 5000     # un point à plus de 5 km des autres est signalé (coordonnées probablement erronées)


class PointError(Exception):
    """Saisie refusée (message affichable)."""


# --------------------------------------------------------------------------
# Droits
# --------------------------------------------------------------------------
def peut_collecter(user):
    """Qui relève et ajoute des points : ceux qui numérisent les anciens dossiers (agents de terrain compris)."""
    return W.peut_importer_ancien(user)


def peut_ajouter(d, user):
    return (
        d.origine == C.ORIGINE_ANCIEN and d.points_requis and d.statut != C.CLOTURE and not d.est_bloque
        and peut_collecter(user) and W.peut_voir(d, user)
    )


def peut_retirer(d, user):
    """Retirer un point (erreur de relevé) : administrateur, Directeur et Domaine, avec un motif."""
    return peut_ajouter(d, user) and user.role in (C.ADMIN, C.DIRECTEUR, C.DOMAINE)


def peut_activer(d, user):
    """Marquer un ancien dossier existant « à compléter sur le terrain »."""
    return d.origine == C.ORIGINE_ANCIEN and not d.points_requis and d.statut != C.CLOTURE and not d.est_bloque and peut_collecter(user) and W.peut_voir(d, user)


def visible(d, user):
    """La carte « Points géométriques » s'affiche pour les anciens dossiers à compléter (ou qui ont déjà des points)."""
    return d.origine == C.ORIGINE_ANCIEN and (d.points_requis or bool(d.points_actifs) or peut_activer(d, user)) and not W.est_restreint(user)


def nb_incomplets(user):
    """Anciens dossiers à compléter sur le terrain visibles par ce compte (pour les pastilles « à faire »)."""
    if not peut_collecter(user) or W.est_restreint(user):
        return 0
    q = W.dossiers_visibles(user).filter(Dossier.origine == C.ORIGINE_ANCIEN, Dossier.points_requis.is_(True), Dossier.statut != C.CLOTURE)
    return sum(1 for d in q.all() if d.incomplet)


# --------------------------------------------------------------------------
# Lecture et validation
# --------------------------------------------------------------------------
def _nombre(brut, nom):
    texte = (brut or "").strip().replace(",", ".").replace("°", "").replace(" ", "")
    if not texte:
        raise PointError(f"« {nom} » est obligatoire.")
    try:
        valeur = float(texte)
    except ValueError:
        raise PointError(f"« {nom} » doit être un nombre en degrés décimaux (ex. -11.70412).") from None
    if not math.isfinite(valeur):
        raise PointError(f"« {nom} » est invalide.")
    return valeur


def lire(form):
    """Valide le formulaire : (nom, latitude, longitude, précision, date de relevé, note)."""
    latitude = _nombre(form.get("latitude"), "Latitude")
    longitude = _nombre(form.get("longitude"), "Longitude")
    e = geo.EMPRISE
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise PointError("Coordonnées hors du globe : vérifiez la latitude et la longitude.")
    if not (e["lat_min"] <= latitude <= e["lat_max"] and e["lon_min"] <= longitude <= e["lon_max"]):
        raise PointError("Ce point n'est pas situé aux Comores : vérifiez les coordonnées (latitude et longitude inversées, signe manquant ?). "
                         "Aux Comores la latitude est négative (environ -11,2 à -12,6) et la longitude positive (environ 43 à 44,8).")
    precision = None
    if (form.get("precision_m") or "").strip():
        precision = _nombre(form.get("precision_m"), "Précision")
        if not 0 <= precision <= PRECISION_MAX_M:
            raise PointError(f"La précision doit être comprise entre 0 et {PRECISION_MAX_M} m.")
    releve = None
    if (form.get("releve_le") or "").strip():
        try:
            releve = date.fromisoformat(form["releve_le"].strip())
        except ValueError:
            raise PointError("La date du relevé est invalide.") from None
        if releve > date.today():
            raise PointError("La date du relevé ne peut pas être dans le futur.")
    nom = " ".join((form.get("nom") or "").split())
    if len(nom) > 80:
        raise PointError("Le nom du point est trop long (80 caractères maximum).")
    note = " ".join((form.get("note") or "").split()) or None
    if note and len(note) > 300:
        raise PointError("La note est trop longue (300 caractères maximum).")
    return nom, latitude, longitude, precision, releve, note


def distance_m(a_lat, a_lon, b_lat, b_lon):
    _, _, d = geo.GEOD.inv(a_lon, a_lat, b_lon, b_lat)
    return d


# --------------------------------------------------------------------------
# Actions
# --------------------------------------------------------------------------
def ajouter(d, user, form):
    """Ajoute un point (sans commit). Retourne (point, avertissements, le dossier vient-il d'être complété ?)."""
    if not peut_ajouter(d, user):
        raise PointError("Vous ne pouvez pas ajouter de point sur ce dossier.")
    nom, lat, lon, precision, releve, note = lire(form)
    existants = d.points_actifs
    for p in existants:
        if distance_m(p.latitude, p.longitude, lat, lon) < DOUBLON_M:
            raise PointError(f"Ce point est déjà enregistré (« {p.nom} »).")
    avertissements = []
    if existants and min(distance_m(p.latitude, p.longitude, lat, lon) for p in existants) > ECART_SUSPECT_M:
        avertissements.append("Ce point est à plus de 5 km des autres points du dossier : vérifiez ses coordonnées.")
    etait_incomplet = d.incomplet
    point = PointTerrain(dossier_id=d.id, nom=nom or f"Point {len(d.points_terrain) + 1}", latitude=lat, longitude=lon,
                         precision_m=precision, releve_le=releve, note=note, cree_par_id=user.id)
    db.session.add(point)
    db.session.flush()
    db.session.refresh(d)
    audit("point_terrain_ajoute", "dossier", d.id, nouveau=f"{point.nom} ({lat:.6f}, {lon:.6f})" + (f" ±{precision:g} m" if precision is not None else ""), user=user)
    complete = etait_incomplet and not d.incomplet
    if complete:
        audit("dossier_complete_points", "dossier", d.id, nouveau=f"{len(d.points_actifs)} points géométriques", user=user)
    return point, avertissements, complete


def retirer(d, point, user, motif):
    if not peut_retirer(d, user) or point.dossier_id != d.id or point.retire_at is not None:
        raise PointError("Vous ne pouvez pas retirer ce point.")
    motif = " ".join((motif or "").split())
    if not motif:
        raise PointError("Le motif du retrait est obligatoire.")
    if len(motif) > 500:
        raise PointError("Le motif est trop long (500 caractères maximum).")
    point.retire_at = maintenant()
    point.retire_par_id = user.id
    point.retire_motif = motif
    db.session.flush()
    db.session.refresh(d)
    audit("point_terrain_retire", "dossier", d.id, ancien=f"{point.nom} ({point.latitude:.6f}, {point.longitude:.6f})", nouveau=motif, user=user)
    return d.incomplet


def points_geojson(d, user=None):
    """Points actifs du dossier, en GeoJSON (longitude, latitude)."""
    return {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [p.longitude, p.latitude]},
             "properties": {"id": p.id, "nom": p.nom, "precision_m": p.precision_m, "numero": d.numero,
                            "url": url_for("main.detail_dossier", dossier_id=d.id), "incomplet": d.incomplet}}
            for p in d.points_actifs
        ],
    }


def contexte(d, user):
    """Données de la carte « Points géométriques (terrain) » de la fiche d'un ancien dossier ; None si elle ne s'affiche pas."""
    from . import carte as Cm

    if not visible(d, user):
        return None
    g = d.geometrie_courante
    actifs = d.points_actifs
    return {
        "requis": bool(d.points_requis),
        "incomplet": d.incomplet,
        "minimum": C.POINTS_TERRAIN_MINIMUM,
        "nb": len(actifs),
        "points": actifs,
        "retires": [p for p in d.points_terrain if p.retire_at is not None],
        "peut_ajouter": peut_ajouter(d, user),
        "peut_retirer": peut_retirer(d, user),
        "peut_activer": peut_activer(d, user),
        "donnees": {
            "tuiles": Cm.tuiles(),
            "points": points_geojson(d),
            "parcelle": {"type": "Feature", "geometry": __import__("json").loads(g.geojson), "properties": {}} if g else None,
            "peut_ajouter": peut_ajouter(d, user),
            "minimum": C.POINTS_TERRAIN_MINIMUM,
        },
        "charger_leaflet": g is None,          # sinon la carte du tracé (plus haut dans la page) a déjà chargé Leaflet
        "avec_trace": g is not None,
    }


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------
def _dossier_ou_404(dossier_id):
    d = db.session.get(Dossier, dossier_id)
    if d is None or not W.peut_voir(d, current_user) or W.est_restreint(current_user) or d.origine != C.ORIGINE_ANCIEN:
        abort(404)
    return d


@bp.route("/dossiers/<int:dossier_id>/points", methods=["POST"])
@login_required
def route_ajouter(dossier_id):
    d = _dossier_ou_404(dossier_id)
    if not peut_ajouter(d, current_user):
        abort(403)
    try:
        point, avertissements, complete = ajouter(d, current_user, request.form)
        db.session.commit()
        flash(f"Point « {point.nom} » enregistré ({len(d.points_actifs)}/{C.POINTS_TERRAIN_MINIMUM} minimum).", "success")
        if complete:
            flash("Le dossier est maintenant complet : il a au moins " f"{C.POINTS_TERRAIN_MINIMUM} points géométriques.", "success")
        for a in avertissements:
            flash(a, "warning")
    except PointError as e:
        db.session.rollback()
        flash(str(e), "danger")
    return redirect(url_for("main.detail_dossier", dossier_id=d.id) + "#points-terrain")


@bp.route("/dossiers/<int:dossier_id>/points/<int:point_id>/retirer", methods=["POST"])
@login_required
def route_retirer(dossier_id, point_id):
    d = _dossier_ou_404(dossier_id)
    point = db.session.get(PointTerrain, point_id)
    if point is None or point.dossier_id != d.id:
        abort(404)
    if not peut_retirer(d, current_user):
        abort(403)
    try:
        redevient_incomplet = retirer(d, point, current_user, request.form.get("motif"))
        db.session.commit()
        flash("Point retiré." + (" Le dossier redevient incomplet : il manque des points." if redevient_incomplet else ""), "warning" if redevient_incomplet else "success")
    except PointError as e:
        db.session.rollback()
        flash(str(e), "danger")
    return redirect(url_for("main.detail_dossier", dossier_id=d.id) + "#points-terrain")


@bp.route("/dossiers/<int:dossier_id>/points/activer", methods=["POST"])
@login_required
def route_activer(dossier_id):
    d = _dossier_ou_404(dossier_id)
    if not peut_activer(d, current_user):
        abort(403)
    d.points_requis = True
    audit("points_terrain_requis", "dossier", d.id, nouveau=f"Dossier à compléter sur le terrain ({C.POINTS_TERRAIN_MINIMUM} points minimum)")
    db.session.commit()
    flash("Dossier marqué « à compléter sur le terrain » : il sera complet avec au moins " f"{C.POINTS_TERRAIN_MINIMUM} points géométriques.", "success")
    return redirect(url_for("main.detail_dossier", dossier_id=d.id) + "#points-terrain")
