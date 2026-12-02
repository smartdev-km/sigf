/* Carte des points géométriques d'un ancien dossier : affiche les points relevés, remplit le formulaire au clic sur la carte
   ou avec la position de l'appareil. Toutes les valeurs venant du serveur sont écrites avec textContent. */
(function () {
  var source = document.getElementById('donnees-points');
  if (!source || !window.L || !window.SIGFCarte) return;
  var cfg = JSON.parse(source.textContent);
  var carte = L.map('carte-points', {scrollWheelZoom: false, maxZoom: 19}).setView([-11.9, 43.9], 8);
  SIGFCarte.fonds(carte, cfg.tuiles);

  var parcelle = cfg.parcelle ? L.geoJSON(cfg.parcelle, {style: {color: '#ffffff', weight: 3, fillColor: '#2a78d6', fillOpacity: 0.25}}).addTo(carte) : null;
  var couche = L.featureGroup().addTo(carte);
  cfg.points.features.forEach(function (f, i) {
    var c = f.geometry.coordinates, p = f.properties;
    var m = L.circleMarker([c[1], c[0]], {radius: 8, color: '#ffffff', weight: 2, fillColor: '#fd7e14', fillOpacity: 1}).addTo(couche);
    m.bindTooltip(String(i + 1) + ' · ' + p.nom, {permanent: true, direction: 'top', offset: [0, -8], className: 'etiquette-point'});
  });

  function recadrer() {
    var ensemble = L.featureGroup([couche].concat(parcelle ? [parcelle] : []));
    var limites = ensemble.getBounds();
    if (limites.isValid()) carte.fitBounds(limites, {maxZoom: 19, padding: [30, 30]});
  }
  var barre = SIGFCarte.outils(carte, {zone: document.getElementById('zone-carte-points'), mesure: document.getElementById('mesure-points'),
                                      recadrer: recadrer, titreRecadrer: 'Recadrer sur les points'});
  recadrer();
  carte.on('click', function () { carte.scrollWheelZoom.enable(); });

  var lat = document.getElementById('pt-lat'), lon = document.getElementById('pt-lon');
  if (!cfg.peut_ajouter || !lat || !lon) return;
  var provisoire = null;
  function placer(la, lo) {
    if (provisoire) carte.removeLayer(provisoire);
    provisoire = L.circleMarker([la, lo], {radius: 7, color: '#0d6efd', weight: 3, fillColor: '#ffffff', fillOpacity: 0.9, dashArray: '3 3'}).addTo(carte);
  }
  carte.on('click', function (ev) {
    if (barre.mesureActive()) return;
    lat.value = ev.latlng.lat.toFixed(6); lon.value = ev.latlng.lng.toFixed(6);
    placer(ev.latlng.lat, ev.latlng.lng);
  });
  var etat = document.getElementById('etat-position');
  document.getElementById('btn-ma-position').addEventListener('click', function () {
    if (!navigator.geolocation) { etat.textContent = 'La géolocalisation n\'est pas disponible sur cet appareil.'; return; }
    etat.textContent = 'Recherche de la position…';
    navigator.geolocation.getCurrentPosition(function (pos) {
      lat.value = pos.coords.latitude.toFixed(6); lon.value = pos.coords.longitude.toFixed(6);
      var prec = document.getElementById('pt-prec'), jour = document.getElementById('pt-date');
      if (prec && pos.coords.accuracy) prec.value = Math.round(pos.coords.accuracy * 10) / 10;
      if (jour && !jour.value) jour.value = new Date().toISOString().slice(0, 10);
      placer(pos.coords.latitude, pos.coords.longitude);
      carte.setView([pos.coords.latitude, pos.coords.longitude], 18);
      etat.textContent = 'Position relevée (± ' + Math.round(pos.coords.accuracy) + ' m). Vérifiez puis ajoutez le point.';
    }, function () {
      etat.textContent = 'Position indisponible (autorisation refusée ou signal GPS absent).';
    }, {enableHighAccuracy: true, timeout: 20000, maximumAge: 0});
  });
})();
