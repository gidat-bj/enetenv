/* eNetenv — tableau de bord (sans dépendance, servi en local par le service) */
"use strict";

// ------------------------------------------------------------------ outils
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const lienSur = u => /^https?:\/\//i.test(u || "") ? esc(u) : "#";
const nb = n => (n ?? 0).toLocaleString("fr-FR");
const pct = x => x == null ? "—" : Math.round(x * 100) + " %";
function quand(iso, court) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (isNaN(d)) return esc(iso);
  return d.toLocaleString("fr-FR", court ? { day: "2-digit", month: "2-digit", year: "2-digit" }
    : { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
}
function depuis(iso) {
  if (!iso) return "jamais";
  const s = (Date.now() - new Date(iso)) / 1000;
  if (s < 90) return "à l'instant";
  if (s < 3600) return `il y a ${Math.round(s / 60)} min`;
  if (s < 86400) return `il y a ${Math.round(s / 3600)} h`;
  return `il y a ${Math.round(s / 86400)} j`;
}
async function api(chemin) {
  const r = await fetch(chemin);
  const j = await r.json();
  if (!r.ok || (j && j.erreur && !Array.isArray(j))) throw new Error(j.erreur || r.statusText);
  return j;
}
async function post(chemin, corps = {}) {
  const r = await fetch(chemin, { method: "POST", headers: { "X-Enetenv-Token": window.JETON, "Content-Type": "application/json" }, body: JSON.stringify(corps) });
  const j = await r.json();
  if (!r.ok || j.erreur) throw new Error(j.erreur || r.statusText);
  return j;
}
function toast(msg, type = "") {
  const t = document.createElement("div");
  t.className = "toast " + type;
  t.textContent = msg;
  $("#toasts").append(t);
  setTimeout(() => t.remove(), type === "err" ? 7000 : 3500);
}
async function action(fn, okMsg) {
  try { const r = await fn(); if (okMsg) toast(okMsg, "ok"); return r; }
  catch (e) { toast("✗ " + e.message, "err"); throw e; }
}
const STATUTS = { valide: "validée", candidat: "candidate", conteste: "contestée", sans_lieu: "sans lieu", hors_sujet: "hors sujet", rejete: "rejetée", nouveau: "nouvelle" };
const ETATS = { annonce: "annoncé", en_cours: "en cours", termine: "terminé / rétabli", incident: "incident", dementi: "démenti" };
const badge = s => `<span class="badge b-${esc(s || "nouveau")}">${esc(STATUTS[s || "nouveau"] || s)}</span>`;
const badgeEtat = e => e ? `<span class="badge b-${esc(e)}">${esc(ETATS[e] || e)}</span>` : "";

const ICONES = {
  vue: '<path d="M3 13h8V3H3zm0 8h8v-6H3zm10 0h8V11h-8zm0-18v6h8V3z"/>',
  mentions: '<path d="M4 5h16v2H4zm0 6h16v2H4zm0 6h10v2H4z"/>',
  categories: '<path d="M4 4h7v7H4zm9 0h7v7h-7zM4 13h7v7H4zm9 3.5a3.5 3.5 0 1 0 7 0 3.5 3.5 0 1 0-7 0"/>',
  sources: '<path d="M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20m6.9 6h-3a15 15 0 0 0-1.4-3.9A8 8 0 0 1 18.9 8M12 4c.8 1.2 1.5 2.5 1.9 4h-3.8c.4-1.5 1.1-2.8 1.9-4M4.3 14a8 8 0 0 1 0-4h3.4a16 16 0 0 0 0 4zm.8 2h3a15 15 0 0 0 1.4 3.9A8 8 0 0 1 5.1 16M8 8H5.1a8 8 0 0 1 4.4-3.9A15 15 0 0 0 8 8m4 12c-.8-1.2-1.5-2.5-1.9-4h3.8c-.4 1.5-1.1 2.8-1.9 4m2.3-6H9.7a14 14 0 0 1 0-4h4.6a14 14 0 0 1 0 4m.2 5.9a15 15 0 0 0 1.4-3.9h3a8 8 0 0 1-4.4 3.9m1.8-5.9a16 16 0 0 0 0-4h3.4a8 8 0 0 1 0 4z"/>',
  themes: '<path d="M12 2 2 7l10 5 10-5zm-8.6 9.3L2 12l10 5 10-5-1.4-.7L12 14.6zm0 5L2 17l10 5 10-5-1.4-.7L12 19.6z"/>',
  lieux: '<path d="M12 2a7 7 0 0 0-7 7c0 5.2 7 13 7 13s7-7.8 7-13a7 7 0 0 0-7-7m0 9.5A2.5 2.5 0 1 1 12 6.5a2.5 2.5 0 0 1 0 5"/>',
  robots: '<path d="M12 2a2 2 0 0 1 1 3.7V7h4a3 3 0 0 1 3 3v8a3 3 0 0 1-3 3H7a3 3 0 0 1-3-3v-8a3 3 0 0 1 3-3h4V5.7A2 2 0 0 1 12 2M9 11.5a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3m6 0a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3M9 17v1.5h6V17zM1 12h2v4H1zm20 0h2v4h-2z"/>',
  sauvegardes: '<path d="M19.35 10.04A7.49 7.49 0 0 0 5.35 8.04 6 6 0 0 0 6 20h13a5 5 0 0 0 .35-9.96M14 13v4h-4v-4H7l5-5 5 5z"/>',
  journal: '<path d="M6 2h9l5 5v15H6zm8 1.5V8h4.5M8 12h8v1.5H8zm0 4h8v1.5H8z"/>',
  reglages: '<path d="M19.4 13a7.5 7.5 0 0 0 0-2l2.1-1.6-2-3.5-2.5 1a7.6 7.6 0 0 0-1.7-1L15 3h-4l-.4 2.9a7.6 7.6 0 0 0-1.7 1l-2.5-1-2 3.5L6.6 11a7.5 7.5 0 0 0 0 2l-2.1 1.6 2 3.5 2.5-1c.5.4 1.1.7 1.7 1L11 21h4l.4-2.9c.6-.3 1.2-.6 1.7-1l2.5 1 2-3.5zM13 15.5a3.5 3.5 0 1 1 0-7 3.5 3.5 0 0 1 0 7"/>',
  suivi: '<path d="M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20m0 4a6 6 0 1 0 0 12 6 6 0 0 0 0-12m0 4a2 2 0 1 0 0 4 2 2 0 0 0 0-4z"/>',
};
const ico = n => `<svg class="ico" viewBox="0 0 24 24" fill="currentColor">${ICONES[n] || ""}</svg>`;

const NAV = [
  ["vue", "Vue d'ensemble", "#/"],
  ["mentions", "Mentions", "#/mentions"],
  ["categories", "Catégories", "#/categories"],
  ["sources", "Sources", "#/sources"],
  ["robots", "Robots", "#/robots"],
  ["themes", "Thèmes", "#/themes"],
  ["lieux", "Lieux", "#/lieux"],
  ["sauvegardes", "Sauvegardes", "#/sauvegardes"],
  "sep",
  ["suivi", "Opportunités", "/suivi"],
  ["journal", "Journal", "#/journal"],
  ["reglages", "Réglages", "#/reglages"],
];

let SCHEMAS = null;
async function schemas() { return SCHEMAS ||= await api("/api/schemas"); }
let ETAT = null;

// ------------------------------------------------------------------ cadre : navigation, état, tiroir
function dessinerNav(route) {
  $("#nav").innerHTML = NAV.map(n => n === "sep" ? '<div class="sep"></div>' :
    `<a href="${n[2]}"${n[2].startsWith("#") ? "" : ' target="_blank" rel="noopener"'} class="${route === n[0] || (route === "categorie" && n[0] === "categories") ? "actif" : ""}">${ico(n[0])}<span>${esc(n[1])}</span>${n[0] === "mentions" && ETAT ? `<span class="compteur">${nb(ETAT.total)}</span>` : ""}</a>`).join("");
}
function titre(t, s) { $("#titre-page").innerHTML = `<h1>${esc(t)}</h1>${s ? `<p>${esc(s)}</p>` : ""}`; }

async function rafraichirEtat() {
  try {
    ETAT = await api("/api/etat");
    const p = $("#pastille");
    if (ETAT.derniere_erreur) { p.className = "pastille erreur"; p.textContent = "erreur : " + ETAT.derniere_erreur.slice(0, 50); }
    else if (ETAT.en_cours) { p.className = "pastille occupe"; p.textContent = "collecte en cours…"; }
    else { p.className = "pastille ok"; p.textContent = "actif · " + depuis(ETAT.dernier_cycle); }
    $("#side-bas").innerHTML = `<b>v${esc(ETAT.version)}</b> · ${nb(ETAT.requetes_actives)} requête(s) active(s)` +
      (ETAT.requetes_erreur ? `<br><span style="color:var(--orange)">⚠ ${ETAT.requetes_erreur} en erreur</span>` : "") +
      (ETAT.maj_dispo ? `<span class="maj">⬆ ${esc(ETAT.maj_dispo)} disponible<br><small>enetenv update</small></span>` : "");
    const lien = $(`#nav a[href="#/mentions"] .compteur`);
    if (lien) lien.textContent = nb(ETAT.total);
  } catch { const p = $("#pastille"); p.className = "pastille erreur"; p.textContent = "service injoignable"; }
}

function ouvrirTiroir(html) {
  $("#tiroir").innerHTML = html;
  $("#tiroir").hidden = false;
  $("#voile").hidden = false;
  $("#tiroir").scrollTop = 0;
}
function fermerTiroir() { $("#tiroir").hidden = true; $("#voile").hidden = true; }
$("#voile").onclick = fermerTiroir;
document.addEventListener("keydown", e => { if (e.key === "Escape") fermerTiroir(); });

$("#btn-collecter").onclick = () => action(() => post("/api/collecte"), "Collecte lancée").then(rafraichirEtat);
$("#btn-envoyer").onclick = async () => {
  const b = $("#btn-envoyer"); b.disabled = true;
  try { const r = await post("/api/envoi"); toast(`✔ ${r.envoyes} export(s) envoyé(s) à GIDAT`, "ok"); }
  catch (e) { toast("✗ " + e.message, "err"); }
  b.disabled = false; rafraichirEtat();
};

// ------------------------------------------------------------------ graphiques (SVG)
function grapheBarres(jours, cats) {
  const parJour = {};
  const n = 30;
  const auj = new Date();
  const liste = [];
  for (let i = n - 1; i >= 0; i--) { const d = new Date(auj - i * 864e5); liste.push(d.toISOString().slice(0, 10)); }
  liste.forEach(j => parJour[j] = {});
  jours.forEach(l => { if (parJour[l.jour]) parJour[l.jour][l.cat] = l.n; });
  const max = Math.max(1, ...liste.map(j => Object.values(parJour[j]).reduce((a, b) => a + b, 0)));
  const L = 760, H = 200, bw = L / n;
  let barres = "";
  liste.forEach((j, i) => {
    let y = H;
    cats.forEach(c => {
      const v = parJour[j][c.id] || 0;
      if (!v) return;
      const h = v / max * (H - 16);
      y -= h;
      barres += `<rect x="${i * bw + 3}" y="${y}" width="${bw - 6}" height="${h}" rx="3" fill="${esc(c.couleur)}"><title>${j} · ${esc(c.nom)} : ${v}</title></rect>`;
    });
  });
  const axes = [0, .5, 1].map(f => `<line x1="0" x2="${L}" y1="${H - f * (H - 16)}" y2="${H - f * (H - 16)}" stroke="rgba(255,255,255,.06)"/><text x="${L}" y="${H - f * (H - 16) - 4}" fill="#6b7387" font-size="10" text-anchor="end">${Math.round(max * f)}</text>`).join("");
  const dates = [0, 10, 20, 29].map(i => `<text x="${i * bw + bw / 2}" y="${H + 14}" fill="#6b7387" font-size="10" text-anchor="middle">${liste[i].slice(8, 10)}/${liste[i].slice(5, 7)}</text>`).join("");
  return `<svg class="graphe" viewBox="0 0 ${L} ${H + 18}" preserveAspectRatio="none">${axes}${barres}${dates}</svg>
    <div class="legende">${cats.map(c => `<span><i style="background:${esc(c.couleur)}"></i>${esc(c.nom)}</span>`).join("")}</div>`;
}
function anneau(statuts) {
  const ordre = [["valide", "#34d399"], ["candidat", "#fbbf24"], ["conteste", "#fb923c"], ["sans_lieu", "#64748b"], ["hors_sujet", "#334155"], ["rejete", "#f87171"], ["nouveau", "#475569"]];
  const total = ordre.reduce((a, [k]) => a + (statuts[k] || 0), 0) || 1;
  let a0 = -Math.PI / 2, arcs = "";
  ordre.forEach(([k, c]) => {
    const v = statuts[k] || 0;
    if (!v) return;
    const a1 = a0 + v / total * Math.PI * 2 - 0.0001;
    const g = a1 - a0 > Math.PI ? 1 : 0;
    const p = (a, r) => `${80 + r * Math.cos(a)} ${80 + r * Math.sin(a)}`;
    arcs += `<path d="M${p(a0, 70)} A70 70 0 ${g} 1 ${p(a1, 70)} L${p(a1, 48)} A48 48 0 ${g} 0 ${p(a0, 48)}Z" fill="${c}"><title>${STATUTS[k]} : ${v}</title></path>`;
    a0 = a1;
  });
  return `<div class="flex" style="gap:20px"><svg viewBox="0 0 160 160" width="150" height="150">${arcs}<text x="80" y="78" text-anchor="middle" fill="#f2f4f8" font-size="24" font-weight="700">${nb(total)}</text><text x="80" y="96" text-anchor="middle" fill="#6b7387" font-size="11">30 jours</text></svg>
    <div>${ordre.filter(([k]) => statuts[k]).map(([k, c]) => `<div style="margin:5px 0;font-size:12.5px"><i style="display:inline-block;width:10px;height:10px;border-radius:3px;background:${c};margin-right:8px"></i>${STATUTS[k]} <b style="margin-left:6px">${nb(statuts[k])}</b></div>`).join("")}</div></div>`;
}

// ------------------------------------------------------------------ pages
const PAGES = {};

PAGES.vue = async () => {
  titre("Vue d'ensemble", "Ce que la veille a trouvé, et ce qu'elle en a retenu");
  const [e, st, cats, jl] = await Promise.all([api("/api/etat"), api("/api/stats?jours=30"), api("/api/categories"), api("/api/journal?n=8")]);
  const m = e.mentions;
  const sch = await schemas();
  const kpi = (v, l, c, s) => `<div class="carte kpi"><div class="barre" style="background:${c}"></div><div class="val">${v}</div><div class="lib">${l}</div>${s ? `<div class="sous">${s}</div>` : ""}</div>`;
  const enErreur = cats.flatMap(c => c.requetes.filter(r => r.actif && !r.archive && r.derniere_erreur).map(r => ({ ...r, cat: c })));
  const maxT = Math.max(1, ...st.themes.map(t => t.n));
  $("#vue").innerHTML = `
    <div class="grille g-kpi">
      ${kpi(nb(e.total), "mentions collectées", "var(--accent)", `${nb(e.requetes_actives)} requêtes actives`)}
      ${kpi(nb(m.valide || 0), "validées", "var(--vert)", "envoyables à GIDAT")}
      ${kpi(nb(e.a_envoyer), "à envoyer", "var(--accent-2)", "dernier envoi " + depuis(e.dernier_envoi))}
      ${kpi(nb(m.candidat || 0), "candidates", "var(--jaune)", "en attente d'un appui")}
      ${kpi(nb(m.conteste || 0), "contestées", "var(--orange)", "contredites")}
      ${kpi(e.requetes_erreur ? "⚠ " + e.requetes_erreur : "0", "requêtes en erreur", e.requetes_erreur ? "var(--rouge)" : "var(--gris)", "dernier cycle " + depuis(e.dernier_cycle))}
    </div>
    <div class="grille g-2">
      <div class="carte"><h2>Mentions trouvées par jour et par catégorie</h2>${grapheBarres(st.jours, cats.filter(c => !c.archive))}</div>
      <div class="carte"><h2>Statuts (30 jours)</h2>${anneau(st.statuts)}</div>
    </div>
    <div class="grille g-2b" style="margin-top:16px">
      <div class="carte"><h2>Thèmes les plus présents</h2><div class="barres-h">${st.themes.map(t => `<div class="l"><span>${esc(sch.themes[t.theme] || t.theme)}</span><div class="piste"><div class="rempli" style="width:${t.n / maxT * 100}%"></div></div><span class="droite">${nb(t.n)}</span></div>`).join("") || '<div class="vide">Pas encore de thème.</div>'}</div></div>
      <div class="carte"><h2>${enErreur.length ? "Requêtes en erreur" : "Activité récente"}</h2>
        ${enErreur.length ? enErreur.map(r => `<div class="journal-l erreur"><time>${esc(r.cat.nom)}</time><span><a href="#/categorie/${r.cat.id}">${esc(r.nom)}</a> — ${esc(r.derniere_erreur)}</span></div>`).join("")
        : jl.map(l => `<div class="journal-l ${esc(l.niveau)}"><time>${quand(l.le)}</time><span>${esc(l.message)}</span></div>`).join("")}
      </div>
    </div>`;
};

// ---------- mentions
PAGES.mentions = async (q) => {
  titre("Mentions", "Tout ce que les requêtes ont trouvé — rien n'est jamais supprimé");
  const [cats, sch] = await Promise.all([api("/api/categories"), schemas()]);
  const opt = (v, l, sel) => `<option value="${esc(v)}" ${sel ? "selected" : ""}>${esc(l)}</option>`;
  $("#vue").innerHTML = `
    <div class="outils">
      <input class="recherche" id="f-q" placeholder="Rechercher (titre, lieu, site)…" value="${esc(q.q || "")}">
      <select id="f-categorie">${opt("", "Toutes les catégories")}${cats.map(c => opt(c.id, c.nom, q.categorie == c.id)).join("")}</select>
      <select id="f-statut">${opt("", "Tous les statuts")}${Object.entries(STATUTS).filter(([k]) => k !== "nouveau").map(([k, l]) => opt(k, l, q.statut === k)).join("")}</select>
      <select id="f-theme">${opt("", "Tous les thèmes")}${Object.entries(sch.themes).map(([k, l]) => opt(k, l, q.theme === k)).join("")}</select>
      <select id="f-etat">${opt("", "Tous les états")}${Object.entries(ETATS).map(([k, l]) => opt(k, l, q.etat === k)).join("")}</select>
      <span class="espace"></span>
      <button class="btn primaire" id="b-ajouter">+ Ajouter un lien</button>
    </div>
    <div class="carte" style="padding:0"><div id="t-mentions"></div></div>
    <div class="pagination" id="pagi"></div>`;
  const etatF = { ...q, offset: +(q.offset || 0) };
  const charger = async () => {
    const p = new URLSearchParams(Object.entries({ n: 50, ...etatF }).filter(([, v]) => v !== "" && v != null));
    const r = await api("/api/mentions?" + p);
    $("#t-mentions").innerHTML = r.lignes.length ? `<table class="tab"><thead><tr><th>Statut</th><th>Publié</th><th>Titre</th><th>Thèmes · état</th><th>Lieu</th><th>Source</th></tr></thead><tbody>
      ${r.lignes.map(m => `<tr class="cliquable" data-id="${m.id}">
        <td>${badge(m.statut)}<br><small>#${m.id} · ${m.score ?? "—"}</small></td>
        <td><small>${quand(m.publie_le || m.collecte_le, true)}</small></td>
        <td><div class="titre">${esc(m.titre)}</div>${(m.n_appuis || m.n_contra) ? `<small>⇄ ${m.n_appuis || 0} appui(s)${m.n_contra ? ` · <span style="color:var(--orange)">⚠ ${m.n_contra}</span>` : ""}</small>` : ""}</td>
        <td><small>${esc((m.themes || "").split(",").filter(Boolean).map(t => sch.themes[t] || t).join(", ") || "—")}</small><br>${badgeEtat(m.etat)}</td>
        <td>${esc(m.lieu || "—")}<br><small>${esc(m.geo_prec || "")}</small></td>
        <td><small>${esc(m.source_nom || m.domaine)}</small></td></tr>`).join("")}</tbody></table>` : '<div class="vide">Aucune mention pour ces filtres.</div>';
    $$("#t-mentions tr[data-id]").forEach(tr => tr.onclick = () => ouvrirMention(+tr.dataset.id, charger));
    const fin = Math.min(etatF.offset + 50, r.total);
    $("#pagi").innerHTML = `${nb(r.total ? etatF.offset + 1 : 0)}–${nb(fin)} sur ${nb(r.total)}
      <button class="btn petit" id="p-prec" ${etatF.offset ? "" : "disabled"}>‹</button><button class="btn petit" id="p-suiv" ${fin < r.total ? "" : "disabled"}>›</button>`;
    $("#p-prec").onclick = () => { etatF.offset = Math.max(0, etatF.offset - 50); charger(); };
    $("#p-suiv").onclick = () => { etatF.offset += 50; charger(); };
  };
  let minuterie;
  $("#f-q").oninput = e => { clearTimeout(minuterie); minuterie = setTimeout(() => { etatF.q = e.target.value; etatF.offset = 0; charger(); }, 300); };
  ["categorie", "statut", "theme", "etat"].forEach(k => $("#f-" + k).onchange = e => { etatF[k] = e.target.value; etatF.offset = 0; charger(); });
  $("#b-ajouter").onclick = () => formulaireAjout(charger);
  await charger();
};

async function ouvrirMention(id, apres) {
  const [m, rel, sch] = await Promise.all([api("/api/mention?id=" + id), api("/api/relations?id=" + id), schemas()]);
  const ths = (m.themes || "").split(",").filter(Boolean);
  const don = Object.entries(m.donnees || {});
  ouvrirTiroir(`
    <div class="entete"><div><h2>${esc(m.titre)}</h2><div class="flex" style="margin-top:8px">${badge(m.statut)} ${badgeEtat(m.etat)} <span class="gris">#${m.id} · score ${m.score ?? "—"}</span></div></div>
      <button class="btn icone" onclick="fermerTiroir()">✕</button></div>
    <p><a href="${lienSur(m.url)}" target="_blank" rel="noopener noreferrer">Ouvrir la source ↗</a>${m.media_url ? ` · <a href="${lienSur(m.media_url)}" target="_blank" rel="noopener noreferrer">image / vidéo associée ↗</a>` : ""}</p>
    ${m.resume ? `<div class="carte" style="padding:12px 14px;color:var(--texte-2)">${esc(m.resume)}</div>` : ""}
    ${m.note ? `<p><i>« ${esc(m.note)} »</i></p>` : ""}
    <div class="section"><h3>Revue</h3><div class="flex">
      <button class="btn vert" data-s="valide">✔ Valider</button><button class="btn danger" data-s="rejete">✗ Rejeter</button>
      <button class="btn" data-s="">↺ Automatique</button><button class="btn" id="b-lieu">📍 Corriger le lieu</button></div>
      ${m.statut_force ? '<small class="gris">Statut fixé à la main.</small>' : ""}</div>
    <div class="section"><h3>Détails</h3><dl class="kv">
      <dt>Source</dt><dd>${esc(m.source_nom || "")} <span class="gris">${esc(m.domaine)}</span></dd>
      <dt>Publié</dt><dd>${quand(m.publie_le)}</dd><dt>Collecté</dt><dd>${quand(m.collecte_le)}</dd>
      <dt>Thèmes</dt><dd>${ths.map(t => `<span class="puce">${esc(sch.themes[t] || t)}</span>`).join("") || "—"}</dd>
      <dt>Lieu</dt><dd>${esc(m.lieu || "—")} <span class="gris">${esc(m.geo_prec || "")}${m.lieu_force ? " · fixé à la main" : ""}</span>${m.lat ? ` <span class="gris mono">${(+m.lat).toFixed(4)}, ${(+m.lon).toFixed(4)}</span>` : ""}</dd>
      <dt>Raison</dt><dd class="gris">${esc(m.raison || "—")}</dd>
      <dt>Trouvée par</dt><dd>${m.requetes.map(r => `<span class="puce"><i style="background:${esc(r.couleur)}"></i>${esc(r.categorie)} › ${esc(r.nom)}</span>`).join("") || (m.collecteur === "manuel" ? "ajout manuel" : "—")}</dd>
      <dt>GIDAT</dt><dd>${m.envoye_le && !String(m.envoye_le).startsWith("export:") ? "envoyée " + quand(m.envoye_le) : m.envoye_le ? "export en attente" : "non envoyée"}</dd>
    </dl></div>
    ${don.length ? `<div class="section"><h3>Données extraites</h3>${don.map(([k, v]) => `<div style="margin:4px 0"><span class="gris" style="display:inline-block;width:170px">${esc(sch.motifs[k] || k)}</span>${v.map(x => `<span class="puce mono">${esc(x)}</span>`).join("")}</div>`).join("")}</div>` : ""}
    <div class="section"><h3>Autres sources sur ce sujet (${rel.length})</h3>
      ${rel.length ? rel.map(r => `<div class="journal-l"><time>${{ appuie: "✔ appuie", contredit: "⚠ contredit", suit: "→ suite" }[r.type] || r.type}</time><span>${quand(r.publie_le, true)} · ${badgeEtat(r.etat)} <a href="#" data-m="${r.id}">${esc(r.titre)}</a> <span class="gris">${esc(r.domaine)}</span></span></div>`).join("") : '<div class="gris">Aucune autre mention proche pour l\'instant.</div>'}
    </div>`);
  $$("#tiroir [data-s]").forEach(b => b.onclick = async () => {
    await action(() => post("/api/mention", { id, statut: b.dataset.s }), "Mention réévaluée");
    ouvrirMention(id, apres); apres && apres();
  });
  $("#b-lieu").onclick = async () => {
    const l = prompt("Lieu précis (ex. carrefour Vèdoko, pont de Kpédékpo). Vide = automatique :", m.lieu_force ? m.lieu : "");
    if (l === null) return;
    await action(() => post("/api/mention", { id, lieu: l.trim() }), "Lieu mis à jour");
    ouvrirMention(id, apres); apres && apres();
  };
  $$("#tiroir [data-m]").forEach(a => a.onclick = e => { e.preventDefault(); ouvrirMention(+a.dataset.m, apres); });
}
window.fermerTiroir = fermerTiroir;

async function formulaireAjout(apres) {
  const sch = await schemas();
  ouvrirTiroir(`<div class="entete"><div><h2>Ajouter un lien</h2><p class="gris">TikTok, Facebook, X, article… : ce que les requêtes ne peuvent pas collecter seules.</p></div><button class="btn icone" onclick="fermerTiroir()">✕</button></div>
    <label class="champ"><span>Lien *</span><input id="a-url" placeholder="https://…"></label>
    <label class="champ"><span>Ce que montre le lien</span><input id="a-note" placeholder="ex. forte pluie, rues inondées"><small>Sert de titre si la page n'est pas lisible.</small></label>
    <div class="ligne-champs"><label class="champ"><span>Lieu précis</span><input id="a-lieu" placeholder="ex. carrefour Vèdoko"></label>
    <label class="champ"><span>Date de publication</span><input id="a-date" type="date"></label></div>
    <label class="champ"><span>Thème</span><select id="a-theme"><option value="">automatique</option>${Object.entries(sch.themes).filter(([k]) => k !== "administratif").map(([k, l]) => `<option value="${k}">${esc(l)}</option>`).join("")}</select></label>
    <button class="btn primaire" id="a-ok">Ajouter</button>`);
  $("#a-ok").onclick = async () => {
    const r = await action(() => post("/api/ajouter", { url: $("#a-url").value.trim(), note: $("#a-note").value.trim() || null, lieu: $("#a-lieu").value.trim() || null, date: $("#a-date").value || null, theme: $("#a-theme").value || null }));
    if (r.doublon) toast("Déjà connu (même lien ou même titre).");
    else { toast("✔ Ajouté", "ok"); fermerTiroir(); apres && apres(); ouvrirMention(r.id, apres); }
  };
}

// ---------- catégories
PAGES.categories = async () => {
  titre("Catégories", "Chaque catégorie regroupe des requêtes ; chaque requête combine une source et des filtres");
  const cats = await api("/api/categories");
  const actives = cats.filter(c => !c.archive), archivees = cats.filter(c => c.archive);
  const carte = c => {
    const reqs = c.requetes.filter(r => !r.archive);
    const err = reqs.filter(r => r.actif && r.derniere_erreur).length;
    return `<div class="carte cat ${c.actif ? "" : "inactif"}" data-c="${c.id}"><div class="bande" style="background:${esc(c.couleur)}"></div>
      <h3>${esc(c.nom)}</h3><p>${esc(c.description || "")}</p>
      <div class="chiffres"><div><b>${nb(c.n_mentions)}</b><span>mentions</span></div><div><b>${reqs.filter(r => r.actif).length}/${reqs.length}</b><span>requêtes actives</span></div>
      ${err ? `<div><b style="color:var(--rouge)">⚠ ${err}</b><span>en erreur</span></div>` : ""}</div></div>`;
  };
  $("#vue").innerHTML = `<div class="grille g-cartes">${actives.map(carte).join("")}<div class="carte nouvelle" id="c-nouvelle">+ Nouvelle catégorie</div></div>
    ${archivees.length ? `<h2 class="gris" style="font-size:13px;margin:28px 0 12px">ARCHIVÉES</h2><div class="grille g-cartes">${archivees.map(carte).join("")}</div>` : ""}`;
  $$("[data-c]").forEach(e => e.onclick = () => location.hash = "#/categorie/" + e.dataset.c);
  $("#c-nouvelle").onclick = () => editeurCategorie(null);
};

PAGES.categorie = async (q, id) => {
  const cats = await api("/api/categories");
  const c = cats.find(x => x.id == id);
  if (!c) { location.hash = "#/categories"; return; }
  const sch = await schemas();
  titre(c.nom, c.description || "");
  const reqs = c.requetes.filter(r => !r.archive), arch = c.requetes.filter(r => r.archive);
  const ligne = r => {
    const s = r.stats || {};
    return `<tr><td><div class="titre">${esc(r.nom)}</div><small>${esc(sch.connecteurs[r.connecteur]?.libelle || r.connecteur)} · ${r.filtres.length} filtre(s)</small>
      ${r.derniere_erreur ? `<br><small style="color:var(--rouge)">⚠ ${esc(r.derniere_erreur)}</small>` : ""}</td>
      <td>${r.archive ? '<span class="badge">archivée</span>' : `<label class="interrupteur"><input type="checkbox" data-actif="${r.id}" ${r.actif ? "checked" : ""}> ${r.actif ? "active" : "en pause"}</label>`}</td>
      <td><small>${depuis(r.derniere_execution)}</small>${r.dernier_bilan ? `<br><small>+${r.dernier_bilan.nouvelles} · ${r.dernier_bilan.articles} lus</small>` : ""}</td>
      <td class="droite">${nb(s.n)}<br><small>${nb(s.n7)} sur 7 j</small></td>
      <td class="droite">${nb(s.valide)}</td>
      <td class="droite" title="validées + candidates / total">${pct(s.utile)}</td>
      <td class="droite"><div class="flex" style="justify-content:flex-end">
        <button class="btn petit" data-lancer="${r.id}" title="Lancer maintenant">▶</button>
        <button class="btn petit" data-edit="${r.id}">Modifier</button>
        <a class="btn petit" href="#/mentions?requete=${r.id}">Mentions</a>
        <button class="btn petit icone" data-arch="${r.id}" data-a="${r.archive ? 0 : 1}" title="${r.archive ? "Restaurer" : "Archiver"}">${r.archive ? "↺" : "🗄"}</button></div></td></tr>`;
  };
  $("#vue").innerHTML = `
    <div class="outils"><span class="puce"><i style="background:${esc(c.couleur)}"></i>${nb(c.n_mentions)} mentions</span>
      ${c.themes.length ? `<span class="gris">thèmes donnés : </span>${c.themes.map(t => `<span class="puce">${esc(sch.themes[t] || t)}</span>`).join("")}` : ""}
      <span class="gris">fréquence : ${c.intervalle_minutes ? c.intervalle_minutes + " min" : "réglage général"}</span>
      <span class="espace"></span>
      <a class="btn" href="#/mentions?categorie=${c.id}">Voir les mentions</a>
      <button class="btn" id="c-edit">Modifier la catégorie</button>
      <button class="btn" id="c-arch">${c.archive ? "Restaurer" : "Archiver"}</button>
      <button class="btn primaire" id="r-nouvelle">+ Nouvelle requête</button></div>
    <div class="carte" style="padding:0">${reqs.length ? `<table class="tab"><thead><tr><th>Requête</th><th>État</th><th>Dernier passage</th><th class="droite">Mentions</th><th class="droite">Validées</th><th class="droite">Utile</th><th></th></tr></thead><tbody>${reqs.map(ligne).join("")}</tbody></table>` : '<div class="vide">Aucune requête. Crée la première avec « + Nouvelle requête ».</div>'}</div>
    ${arch.length ? `<h2 class="gris" style="font-size:13px;margin:24px 0 10px">REQUÊTES ARCHIVÉES</h2><div class="carte" style="padding:0"><table class="tab"><tbody>${arch.map(ligne).join("")}</tbody></table></div>` : ""}`;
  $("#c-edit").onclick = () => editeurCategorie(c);
  $("#c-arch").onclick = async () => { await action(() => post("/api/categorie/archiver", { id: c.id, archive: !c.archive }), c.archive ? "Catégorie restaurée" : "Catégorie archivée (ses mentions restent)"); route(); };
  $("#r-nouvelle").onclick = () => editeurRequete(null, c.id);
  $$("[data-edit]").forEach(b => b.onclick = () => editeurRequete(c.requetes.find(r => r.id == b.dataset.edit), c.id));
  $$("[data-lancer]").forEach(b => b.onclick = async () => { await action(() => post("/api/collecte", { requete_id: +b.dataset.lancer }), "Requête lancée en arrière-plan"); setTimeout(route, 4000); });
  $$("[data-arch]").forEach(b => b.onclick = async () => { await action(() => post("/api/requete/archiver", { id: +b.dataset.arch, archive: b.dataset.a === "1" })); route(); });
  $$("[data-actif]").forEach(x => x.onchange = async () => {
    const r = c.requetes.find(r => r.id == x.dataset.actif);
    await action(() => post("/api/requete", { ...r, actif: x.checked }), x.checked ? "Requête activée" : "Requête en pause"); route();
  });
};

async function editeurCategorie(c) {
  const sch = await schemas();
  const ths = new Set(c?.themes || []);
  ouvrirTiroir(`<div class="entete"><div><h2>${c ? "Modifier la catégorie" : "Nouvelle catégorie"}</h2><p class="gris">Un sujet de veille : ses requêtes, ses thèmes, sa fréquence.</p></div><button class="btn icone" onclick="fermerTiroir()">✕</button></div>
    <div class="ligne-champs"><label class="champ"><span>Nom *</span><input id="c-nom" value="${esc(c?.nom || "")}" placeholder="ex. Inondations Grand Nokoué"></label>
    <label class="champ"><span>Couleur</span><input id="c-coul" type="color" value="${esc(c?.couleur || "#60a5fa")}" style="height:38px;padding:3px"></label></div>
    <label class="champ"><span>Description</span><input id="c-desc" value="${esc(c?.description || "")}"></label>
    <label class="champ"><span>Fréquence (minutes)</span><input id="c-iv" type="number" min="15" value="${esc(c?.intervalle_minutes || "")}" placeholder="vide = réglage général"><small>Chaque requête peut aussi avoir sa propre fréquence.</small></label>
    <div class="champ"><span style="display:block;font-size:12px;color:var(--texte-2);margin-bottom:6px;font-weight:550">Thèmes donnés aux mentions dont le thème n'est pas reconnu</span>
      <div id="c-ths">${Object.entries(sch.themes).filter(([k]) => k !== "administratif").map(([k, l]) => `<label class="puce"><input type="checkbox" value="${k}" ${ths.has(k) ? "checked" : ""}> ${esc(l)}</label>`).join("")}</div>
      <input id="c-ths-libres" style="margin-top:8px;width:100%" placeholder="Thèmes personnalisés, séparés par des virgules (ex. marches, ecoles)" value="${esc([...ths].filter(t => !sch.themes[t]).join(", "))}"></div>
    <label class="interrupteur" style="margin:6px 0 18px"><input type="checkbox" id="c-actif" ${c?.actif === 0 ? "" : "checked"}> catégorie active</label><br>
    <button class="btn primaire" id="c-ok">Enregistrer</button>`);
  $("#c-ok").onclick = async () => {
    const themes = [...$$("#c-ths input:checked").map(x => x.value), ...$("#c-ths-libres").value.split(",").map(x => x.trim().toLowerCase().replace(/\s+/g, "_")).filter(Boolean)];
    const r = await action(() => post("/api/categorie", { id: c?.id, nom: $("#c-nom").value, description: $("#c-desc").value, couleur: $("#c-coul").value, intervalle_minutes: $("#c-iv").value || null, themes, actif: $("#c-actif").checked }), "Catégorie enregistrée");
    fermerTiroir();
    location.hash = "#/categorie/" + r.id;
    route();
  };
}

// ---------- éditeur de requête : source + filtres + test
function champConnecteur(ch, val) {
  const v = val ?? ch.defaut ?? "";
  const id = "p-" + ch.cle;
  let input;
  if (ch.type === "choix") input = `<select id="${id}">${ch.choix.map(o => `<option ${o == v ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>`;
  else if (ch.type === "multichoix") input = `<div id="${id}">${ch.choix.map(o => `<label class="puce"><input type="checkbox" value="${esc(o)}" ${(v || []).includes(o) ? "checked" : ""}> ${esc(o)}</label>`).join("")}</div>`;
  else if (ch.type === "booleen") return `<label class="interrupteur champ"><input type="checkbox" id="${id}" ${v ? "checked" : ""}> ${esc(ch.libelle)}</label>${ch.aide ? `<small class="gris" style="display:block;margin:-8px 0 12px">${esc(ch.aide)}</small>` : ""}`;
  else if (ch.type === "liste") input = `<textarea id="${id}" placeholder="une adresse par ligne">${esc((Array.isArray(v) ? v : [v]).filter(Boolean).join("\n"))}</textarea>`;
  else input = `<input id="${id}" type="${ch.type === "nombre" ? "number" : "text"}" value="${esc(v)}">`;
  return `<label class="champ"><span>${esc(ch.libelle)}${ch.requis ? " *" : ""}</span>${input}${ch.aide ? `<small>${esc(ch.aide)}</small>` : ""}</label>`;
}
function lireConnecteur(sch) {
  const p = {};
  sch.champs.forEach(ch => {
    const e = $("#p-" + ch.cle);
    if (!e) return;
    if (ch.type === "multichoix") p[ch.cle] = $$("input:checked", e).map(x => x.value);
    else if (ch.type === "booleen") p[ch.cle] = e.checked;
    else if (ch.type === "liste") p[ch.cle] = e.value.split("\n").map(x => x.trim()).filter(Boolean);
    else if (ch.type === "nombre") p[ch.cle] = e.value === "" ? null : +e.value;
    else p[ch.cle] = e.value.trim();
  });
  return p;
}
function ligneFiltre(f, S) {
  const t = S.filtres[f.type] || { nature: "texte" };
  const v = f.valeur;
  let input;
  if (t.nature === "booleen") input = `<label class="interrupteur"><input type="checkbox" class="f-val" checked disabled> oui</label>`;
  else if (f.type === "motif") input = `<div class="f-val">${Object.entries(S.motifs).map(([k, l]) => `<label class="puce"><input type="checkbox" value="${k}" ${(v || []).includes(k) ? "checked" : ""}> ${esc(l)}</label>`).join("")}</div>`;
  else if (t.nature === "nombre") input = `<input class="f-val" type="number" min="1" value="${esc(v ?? "")}">`;
  else input = `<input class="f-val" value="${esc(Array.isArray(v) ? v.join(", ") : (v ?? ""))}" placeholder="${t.nature === "termes" ? "séparés par des virgules" : ""}">`;
  return `<div class="filtre" data-type="${esc(f.type)}">
    <select class="f-type">${Object.entries(S.filtres).map(([k, x]) => `<option value="${k}" ${k === f.type ? "selected" : ""}>${esc(x.libelle)}</option>`).join("")}</select>
    ${input}<button class="btn petit icone danger f-suppr" title="Retirer">✕</button><div class="aide">${esc(t.aide || "")}</div></div>`;
}
function lireFiltres(S) {
  return $$("#filtres .filtre").map(d => {
    const type = $(".f-type", d).value, nat = S.filtres[type]?.nature;
    let valeur;
    if (nat === "booleen") valeur = true;
    else if (type === "motif") valeur = $$(".f-val input:checked", d).map(x => x.value);
    else valeur = $(".f-val", d).value;
    return { type, valeur };
  });
}

async function editeurRequete(r, catId) {
  const S = await schemas();
  const cats = await api("/api/categories");
  let conn = r?.connecteur || "gnews";
  let filtres = r?.filtres?.length ? r.filtres : [{ type: "tous_mots", valeur: [] }];
  ouvrirTiroir(`<div class="entete"><div><h2>${r ? "Modifier la requête" : "Nouvelle requête"}</h2><p class="gris">Choisis une source, combine des filtres, teste, puis enregistre.</p></div><button class="btn icone" onclick="fermerTiroir()">✕</button></div>
    <div class="ligne-champs"><label class="champ"><span>Nom *</span><input id="r-nom" value="${esc(r?.nom || "")}" placeholder="ex. Pluie à Cotonou"></label>
    <label class="champ"><span>Catégorie</span><select id="r-cat">${cats.filter(c => !c.archive).map(c => `<option value="${c.id}" ${c.id == (r?.categorie_id || catId) ? "selected" : ""}>${esc(c.nom)}</option>`).join("")}</select></label></div>
    <div class="ligne-champs"><label class="champ"><span>Source</span><select id="r-conn">${Object.entries(S.connecteurs).map(([k, c]) => `<option value="${k}" ${k === conn ? "selected" : ""}>${esc(c.libelle)}</option>`).join("")}</select></label>
    <label class="champ"><span>Fréquence (minutes)</span><input id="r-iv" type="number" min="15" value="${esc(r?.intervalle_minutes || "")}" placeholder="vide = celle de la catégorie"></label></div>
    <p class="gris" id="r-aide" style="margin-top:-4px"></p>
    <div id="r-params"></div>
    <div class="section"><h3>Filtres <span class="gris" style="text-transform:none;letter-spacing:0">— tous doivent être satisfaits</span></h3><div id="filtres"></div>
      <button class="btn petit" id="f-plus">+ Ajouter un filtre</button></div>
    <label class="interrupteur" style="margin-bottom:16px"><input type="checkbox" id="r-actif" ${r?.actif === 0 ? "" : "checked"}> requête active</label>
    <div class="flex"><button class="btn" id="r-test">▶ Tester</button><button class="btn primaire" id="r-ok">Enregistrer</button></div>
    <div id="r-res" class="section"></div>`);
  const dessinerParams = () => {
    const sc = S.connecteurs[conn];
    $("#r-aide").textContent = sc.aide || "";
    $("#r-params").innerHTML = sc.champs.map(ch => champConnecteur(ch, r?.connecteur === conn ? r.params[ch.cle] : undefined)).join("");
  };
  const dessinerFiltres = () => {
    $("#filtres").innerHTML = filtres.map(f => ligneFiltre(f, S)).join("") || '<p class="gris">Aucun filtre.</p>';
    $$("#filtres .f-type").forEach((s, i) => s.onchange = () => { filtres = lireFiltres(S); filtres[i] = { type: s.value, valeur: null }; dessinerFiltres(); });
    $$("#filtres .f-suppr").forEach((b, i) => b.onclick = () => { filtres = lireFiltres(S); filtres.splice(i, 1); dessinerFiltres(); });
  };
  dessinerParams(); dessinerFiltres();
  $("#r-conn").onchange = e => { conn = e.target.value; dessinerParams(); };
  $("#f-plus").onclick = () => { filtres = lireFiltres(S); filtres.push({ type: "tous_mots", valeur: [] }); dessinerFiltres(); };
  const lire = () => ({ id: r?.id, nom: $("#r-nom").value, categorie_id: +$("#r-cat").value, connecteur: conn,
    params: lireConnecteur(S.connecteurs[conn]), filtres: lireFiltres(S), intervalle_minutes: $("#r-iv").value || null, actif: $("#r-actif").checked });
  $("#r-test").onclick = async () => {
    $("#r-res").innerHTML = '<p class="gris">Recherche en cours… (aucun résultat n\'est enregistré)</p>';
    try {
      const b = await post("/api/requete/tester", lire());
      const raisons = Object.entries(b.raisons || {}).map(([k, v]) => `${esc(k)} (${v})`).join(" · ");
      $("#r-res").innerHTML = `<h3>Résultat du test</h3>
        ${b.info?.requete ? `<div class="apercu-req">${esc(b.info.requete)}</div>` : ""}
        <p>${nb(b.articles)} article(s) lu(s) · <b style="color:var(--vert)">${nb(b.gardes)} gardé(s)</b> · ${nb(b.ecartes)} écarté(s)${raisons ? ` <span class="gris">— ${raisons}</span>` : ""}</p>
        ${b.info?.erreurs?.length ? `<p style="color:var(--orange)">⚠ ${b.info.erreurs.map(esc).join("<br>")}</p>` : ""}
        <table class="tab res-test"><thead><tr><th></th><th>Titre</th><th>Thèmes · lieu</th><th>Données</th></tr></thead><tbody>
        ${(b.apercu || []).map(a => `<tr><td><span class="ok-x ${a.garde ? "oui" : "non"}">${a.garde ? "✓" : "✗"}</span></td>
          <td><a href="${lienSur(a.lien)}" target="_blank" rel="noopener noreferrer">${esc(a.titre)}</a><br><small>${esc(a.source_nom || a.domaine)} · ${quand(a.publie, true)}${a.deja ? " · déjà connue" : ""}${a.raison ? " · " + esc(a.raison) : ""}</small></td>
          <td><small>${esc((a.themes || []).map(t => S.themes[t] || t).join(", "))}</small>${a.lieu ? `<br>📍 ${esc(a.lieu)}` : ""}</td>
          <td><small>${Object.entries(a.donnees || {}).map(([k, v]) => `${esc(S.motifs[k] || k)} : ${esc(v.slice(0, 2).join(", "))}`).join("<br>")}</small></td></tr>`).join("")}</tbody></table>`;
    } catch (e) { $("#r-res").innerHTML = `<p style="color:var(--rouge)">✗ ${esc(e.message)}</p>`; }
  };
  $("#r-ok").onclick = async () => {
    await action(() => post("/api/requete", lire()), "Requête enregistrée");
    fermerTiroir(); route();
  };
}

// ---------- sources (domaines)
PAGES.sources = async () => {
  titre("Sources", "Les sites qui ont publié des mentions, et leur fiabilité");
  const ls = await api("/api/sources");
  const types = ["officielle", "presse", "social", "autre"];
  $("#vue").innerHTML = `<div class="outils"><input class="recherche" id="s-q" placeholder="Filtrer les sites…"></div>
    <div class="carte" style="padding:0"><table class="tab"><thead><tr><th>Site</th><th>Type</th><th>Liste</th><th class="droite">Mentions</th><th class="droite">Validées</th></tr></thead><tbody id="s-t">
    ${ls.map(s => `<tr data-d="${esc(s.domaine)}"><td class="titre">${esc(s.domaine)}</td>
      <td><select data-type>${["", ...types].map(t => `<option value="${t}" ${s.type === t || (!s.type && !t) ? "selected" : ""}>${t || "—"}</option>`).join("")}</select></td>
      <td><select data-liste>${[["", "neutre"], ["blanche", "liste blanche"], ["noire", "liste noire"]].map(([v, l]) => `<option value="${v}" ${(s.liste || "") === v ? "selected" : ""}>${l}</option>`).join("")}</select></td>
      <td class="droite">${nb(s.n)}</td><td class="droite">${nb(s.valides)}</td></tr>`).join("")}</tbody></table></div>`;
  $("#s-q").oninput = e => $$("#s-t tr").forEach(tr => tr.hidden = !tr.dataset.d.includes(e.target.value.toLowerCase()));
  $$("#s-t tr").forEach(tr => {
    const maj = () => action(() => post("/api/source", { domaine: tr.dataset.d, type: $("[data-type]", tr).value || null, liste: $("[data-liste]", tr).value || null }), "Source mise à jour, mentions réévaluées");
    $("[data-type]", tr).onchange = maj; $("[data-liste]", tr).onchange = maj;
  });
};

// ---------- thèmes
PAGES.themes = async () => {
  titre("Thèmes", "Ce qui classe chaque mention — modifie les mots-clés, désactive, ou crée tes propres thèmes");
  const ls = await api("/api/themes");
  $("#vue").innerHTML = `<div class="outils"><span class="gris">Les modifications s'appliquent aux nouvelles mentions ; « Réappliquer » recalcule celles qui ne sont pas encore envoyées.</span><span class="espace"></span>
      <button class="btn" id="t-appl">↻ Réappliquer à l'existant</button><button class="btn primaire" id="t-nouv">+ Nouveau thème</button></div>
    <div class="carte" style="padding:0"><table class="tab"><thead><tr><th>Thème</th><th>Reconnu par</th><th>État</th><th></th></tr></thead><tbody>
    ${ls.map(t => { const p = t.perso; const actif = !p || p.actif;
      return `<tr><td><div class="titre">${esc(p?.libelle || t.libelle)}</div><small class="mono">${esc(t.code)}</small> ${t.base ? "" : '<span class="badge b-valide">personnel</span>'}${t.base && p ? '<span class="badge b-candidat">modifié</span>' : ""}</td>
        <td><small class="mono">${esc(p?.mots || (t.base ? "(règles de base)" : ""))}</small>${p?.objets ? `<br><small class="gris">+ objet : ${esc(p.objets)}</small>` : ""}</td>
        <td>${actif ? '<span class="badge b-valide">actif</span>' : '<span class="badge">désactivé</span>'}</td>
        <td class="droite"><div class="flex" style="justify-content:flex-end"><button class="btn petit" data-t="${esc(t.code)}">Modifier</button>${t.base && p ? `<button class="btn petit" data-reinit="${esc(t.code)}">Rétablir</button>` : ""}</div></td></tr>`; }).join("")}
    </tbody></table></div>`;
  $("#t-nouv").onclick = () => editeurTheme(null);
  $("#t-appl").onclick = async () => { await action(() => post("/api/themes/appliquer"), "Réévaluation lancée en arrière-plan"); };
  $$("[data-t]").forEach(b => b.onclick = () => editeurTheme(ls.find(t => t.code === b.dataset.t)));
  $$("[data-reinit]").forEach(b => b.onclick = async () => { await action(() => post("/api/theme/reinitialiser", { code: b.dataset.reinit }), "Définition de base rétablie"); route(); });
};
function editeurTheme(t) {
  const p = t?.perso || {};
  ouvrirTiroir(`<div class="entete"><div><h2>${t ? "Modifier le thème" : "Nouveau thème"}</h2><p class="gris">${t?.base ? "Thème de base : tes mots-clés remplacent les règles de base (vide = garder les règles de base)." : "Un thème à toi, envoyé tel quel à GIDAT."}</p></div><button class="btn icone" onclick="fermerTiroir()">✕</button></div>
    <div class="ligne-champs"><label class="champ"><span>Libellé *</span><input id="t-lib" value="${esc(p.libelle || t?.libelle || "")}" placeholder="ex. Marchés"></label>
    <label class="champ"><span>Code</span><input id="t-code" value="${esc(t?.code || "")}" ${t ? "disabled" : ""} placeholder="ex. marches (déduit du libellé si vide)"></label></div>
    <label class="champ"><span>Type de règle</span><select id="t-mode"><option value="mots">mots-clés</option><option value="regex" ${p.mode === "regex" ? "selected" : ""}>expression régulière</option></select>
      <small>Mots-clés : séparés par des virgules, sans souci d'accents ni de majuscules ; « * » = n'importe quelle fin (inond* → inondation, inondé…).</small></label>
    <label class="champ"><span>Le texte doit contenir</span><textarea id="t-mots" placeholder="ex. marche*, dantokpa, etal*, commercant*">${esc(p.mots || "")}</textarea></label>
    <label class="champ"><span>ET aussi (facultatif)</span><textarea id="t-obj" placeholder="ex. pont, route, batiment — le thème exige alors les deux">${esc(p.objets || "")}</textarea></label>
    ${t?.base ? `<div class="carte" style="padding:10px 12px"><small class="gris">Règle de base :</small><div class="mono" style="font-size:11.5px;color:var(--texte-3);word-break:break-all">${esc(t.motif_base)}${t.objets_base ? "<br>+ " + esc(t.objets_base) : ""}</div></div>` : ""}
    <label class="interrupteur" style="margin:16px 0"><input type="checkbox" id="t-actif" ${p.actif === 0 ? "" : "checked"}> thème actif</label><br>
    <label class="interrupteur" style="margin-bottom:16px"><input type="checkbox" id="t-reev"> réappliquer tout de suite aux mentions non envoyées</label><br>
    <button class="btn primaire" id="t-ok">Enregistrer</button>`);
  $("#t-ok").onclick = async () => {
    await action(() => post("/api/theme", { code: t?.code || $("#t-code").value, libelle: $("#t-lib").value, mode: $("#t-mode").value, mots: $("#t-mots").value, objets: $("#t-obj").value, actif: $("#t-actif").checked, reevaluer: $("#t-reev").checked }), "Thème enregistré");
    SCHEMAS = null; fermerTiroir(); route();
  };
}

// ---------- lieux
PAGES.lieux = async () => {
  titre("Lieux", "Ton répertoire : prioritaire sur OpenStreetMap — ajoute des lieux, corrige ceux qui sont mal placés");
  const d = await api("/api/lieux");
  $("#vue").innerHTML = `<div class="grille g-2b">
    <div class="carte" style="padding:0"><div class="flex" style="padding:14px 16px"><h2 style="margin:0">Répertoire personnel (${d.perso.length})</h2><span class="espace"></span><button class="btn primaire petit" id="l-nouv">+ Ajouter un lieu</button></div>
      ${d.perso.length ? `<table class="tab"><tbody>${d.perso.map(l => `<tr><td><div class="titre">${esc(l.nom)}</div><small>${esc(l.type)}${l.alias ? " · aussi : " + esc(l.alias) : ""}</small></td>
        <td><small class="mono">${(+l.lat).toFixed(5)}, ${(+l.lon).toFixed(5)}</small><br><a class="gris" href="https://www.openstreetmap.org/?mlat=${l.lat}&mlon=${l.lon}#map=17/${l.lat}/${l.lon}" target="_blank" rel="noopener noreferrer">voir la carte ↗</a></td>
        <td>${l.actif ? "" : '<span class="badge">désactivé</span>'}</td><td class="droite"><button class="btn petit" data-l="${l.id}">Modifier</button></td></tr>`).join("")}</tbody></table>` : '<div class="vide">Aucun lieu personnel. Ajoute un carrefour, un pont, un marché… avec ses coordonnées : il sera reconnu dans les titres et placé exactement.</div>'}</div>
    <div class="carte" style="padding:0"><div style="padding:14px 16px"><h2 style="margin:0">Appris d'OpenStreetMap</h2><small class="gris">Si un lieu est mal placé, « Corriger » le copie dans ton répertoire avec les bonnes coordonnées.</small></div>
      <table class="tab"><tbody>${d.appris.map(g => `<tr><td><div class="titre">${esc(g.requete.replace(/, benin$/, ""))}</div><small>${esc((g.nom || "").slice(0, 70))}</small></td>
        <td class="droite"><small>${nb(g.n)} mention(s)</small><br><a class="gris" href="https://www.openstreetmap.org/?mlat=${g.lat}&mlon=${g.lon}#map=16/${g.lat}/${g.lon}" target="_blank" rel="noopener noreferrer">carte ↗</a></td>
        <td class="droite"><button class="btn petit" data-corr="${esc(g.requete)}" data-lat="${g.lat}" data-lon="${g.lon}">Corriger</button></td></tr>`).join("")}</tbody></table></div></div>`;
  $("#l-nouv").onclick = () => editeurLieu(null);
  $$("[data-l]").forEach(b => b.onclick = () => editeurLieu(d.perso.find(l => l.id == b.dataset.l)));
  $$("[data-corr]").forEach(b => b.onclick = () => editeurLieu({ nom: b.dataset.corr.replace(/, benin$/, ""), lat: +b.dataset.lat, lon: +b.dataset.lon, type: "objet" }, true));
};
function editeurLieu(l, correction) {
  ouvrirTiroir(`<div class="entete"><div><h2>${l?.id ? "Modifier le lieu" : correction ? "Corriger un lieu" : "Nouveau lieu"}</h2><p class="gris">Reconnu dans les titres et résumés (nom et autres noms), placé à ces coordonnées.</p></div><button class="btn icone" onclick="fermerTiroir()">✕</button></div>
    <div class="ligne-champs"><label class="champ"><span>Nom *</span><input id="l-nom" value="${esc(l?.nom || "")}" placeholder="ex. carrefour Vèdoko"></label>
    <label class="champ"><span>Type</span><select id="l-type">${["objet", "quartier", "commune"].map(t => `<option ${l?.type === t ? "selected" : ""}>${t}</option>`).join("")}</select></label></div>
    <label class="champ"><span>Autres noms (séparés par des virgules)</span><input id="l-alias" value="${esc(l?.alias || "")}" placeholder="ex. Vedoko, échangeur de Vèdoko"></label>
    <div class="flex" style="margin-bottom:14px"><input id="l-q" placeholder="Chercher sur OpenStreetMap…" style="flex:1"><button class="btn" id="l-cherch">Chercher</button></div>
    <div id="l-res"></div>
    <div class="ligne-champs"><label class="champ"><span>Latitude *</span><input id="l-lat" value="${esc(l?.lat ?? "")}" placeholder="ex. 6.3801"></label>
    <label class="champ"><span>Longitude *</span><input id="l-lon" value="${esc(l?.lon ?? "")}" placeholder="ex. 2.3912"></label></div>
    <small class="gris" style="display:block;margin:-6px 0 14px">Astuce : sur openstreetmap.org ou Google Maps, un clic droit sur l'endroit exact donne ses coordonnées.</small>
    <label class="interrupteur" style="margin-bottom:16px"><input type="checkbox" id="l-actif" ${l?.actif === 0 ? "" : "checked"}> lieu actif</label><br>
    <button class="btn primaire" id="l-ok">Enregistrer</button>`);
  $("#l-q").value = l?.nom || "";
  $("#l-cherch").onclick = async () => {
    $("#l-res").innerHTML = '<p class="gris">…</p>';
    try {
      const r = await post("/api/lieu/chercher", { q: $("#l-q").value });
      $("#l-res").innerHTML = r.length ? r.map((x, i) => `<div class="journal-l" style="cursor:pointer" data-i="${i}"><time class="mono">${x.lat.toFixed(4)}, ${x.lon.toFixed(4)}</time><span>${esc(x.nom)} <span class="gris">(${esc(x.type)})</span></span></div>`).join("") : '<p class="gris">Rien trouvé.</p>';
      $$("#l-res [data-i]").forEach(e => e.onclick = () => { const x = r[+e.dataset.i]; $("#l-lat").value = x.lat; $("#l-lon").value = x.lon; });
    } catch (e) { $("#l-res").innerHTML = `<p style="color:var(--rouge)">✗ ${esc(e.message)}</p>`; }
  };
  $("#l-ok").onclick = async () => {
    await action(() => post("/api/lieu", { id: l?.id, nom: $("#l-nom").value, type: $("#l-type").value, alias: $("#l-alias").value, lat: $("#l-lat").value.replace(",", "."), lon: $("#l-lon").value.replace(",", "."), actif: $("#l-actif").checked }), "Lieu enregistré — réévaluation en arrière-plan");
    fermerTiroir(); route();
  };
}

// ---------- robots d'exploration
PAGES.robots = async () => {
  titre("Robots", "Ton propre index du web : le robot Bénin d'abord, le robot Monde ensuite");
  const e = await api("/api/robots");
  const R = e.reglages;
  const tot = k => e.robots.reduce((a, r) => a + (r[k] || 0), 0);
  const kpi = (v, l, c, sous) => `<div class="carte kpi"><div class="barre" style="background:${c}"></div><div class="val">${v}</div><div class="lib">${l}</div>${sous ? `<div class="sous">${sous}</div>` : ""}</div>`;
  const carte = r => `<div class="carte cat ${r.actif ? "" : "inactif"}" data-r="${r.id}"><div class="bande" style="background:${r.perimetre === "benin" ? "var(--vert)" : "var(--accent)"}"></div>
    <div class="flex"><h3 style="margin:0">${esc(r.nom)}</h3><span class="espace"></span><span class="badge ${r.perimetre === "benin" ? "b-valide" : ""}">${r.perimetre === "benin" ? "Bénin" : "Monde"}</span>${r.actif ? "" : '<span class="badge">en pause</span>'}</div>
    <p>priorité ${r.priorite} · profondeur ${r.profondeur} · ${nb(r.pages_par_site)} pages max par site</p>
    <div class="chiffres"><div><b>${nb(r.indexees)}</b><span>indexées</span></div><div><b>${nb(r.a_visiter)}</b><span>à visiter</span></div><div><b>${nb(r.sites)}</b><span>sites</span></div><div><b>${nb(r.pdf)}</b><span>PDF</span></div></div>
    <small class="gris" style="display:block;margin-top:10px">${nb(r.par_heure)} page(s) la dernière heure · ${nb(r.interdites)} interdite(s) par les sites · ${nb(r.erreurs)} erreur(s) · dernière visite ${depuis(r.derniere_visite)}</small></div>`;
  $("#vue").innerHTML = `
    <div class="grille g-kpi">
      ${kpi(nb(tot("indexees")), "pages indexées", "var(--vert)", `${nb(tot("pdf"))} PDF repérés`)}
      ${kpi(nb(tot("a_visiter")), "pages à visiter", "var(--accent)", "file d'attente")}
      ${kpi(nb(tot("par_heure")), "visites la dernière heure", "var(--accent-2)", `limite ${R.pages_par_minute}/min`)}
      ${kpi(R.actif ? "en marche" : "en pause", "exploration", R.actif ? "var(--vert)" : "var(--gris)", "robots.txt respecté · 1 page/s par site")}
    </div>
    <div class="grille g-2b" style="margin-bottom:16px">
      <div class="carte"><h2>Réglages</h2>
        <label class="interrupteur champ"><input type="checkbox" id="rb-actif" ${R.actif ? "checked" : ""}> exploration active</label>
        <label class="champ"><span>Pages par minute (tous robots)</span><input id="rb-ppm" type="number" min="1" max="600" value="${R.pages_par_minute}"><small>30 = 1 800 pages/heure. Baisse si ta connexion est limitée ; chaque site reste à 1 page/s au plus.</small></label>
        <button class="btn primaire" id="rb-ok">Enregistrer</button></div>
      <div class="carte"><h2>Chercher dans l'index</h2>
        <div class="flex"><input id="ix-q" style="flex:1" placeholder='ex. inondation Godomey, ou "Jules Mahounou" entre guillemets'><select id="ix-p"><option value="">tous</option><option value="benin">Bénin</option><option value="monde">Monde</option></select><button class="btn" id="ix-go">Chercher</button></div>
        <div id="ix-res" style="margin-top:10px"></div>
        <small class="gris">Pour une veille continue, crée une requête avec la source « Index des robots ».</small></div>
    </div>
    <div class="outils"><h2 class="gris" style="font-size:13px;margin:0">ROBOTS</h2><span class="espace"></span><button class="btn" id="rb-nouv">+ Nouveau robot</button></div>
    <div class="grille g-cartes" style="margin-bottom:16px">${e.robots.map(carte).join("")}</div>
    <div class="carte" style="padding:0"><div style="padding:14px 16px"><h2 style="margin:0">Sites explorés</h2></div>
      <table class="tab"><thead><tr><th>Site</th><th class="droite">Pages</th><th class="droite">Indexées</th><th class="droite">Interdites</th><th>Dernière visite</th></tr></thead><tbody>
      ${e.sites.map(x => `<tr><td class="titre">${esc(x.domaine)}</td><td class="droite">${nb(x.n)}</td><td class="droite">${nb(x.ok)}</td><td class="droite">${x.interdit ? `<span style="color:var(--orange)">${nb(x.interdit)}</span>` : "0"}</td><td><small>${depuis(x.vu)}</small></td></tr>`).join("") || '<tr><td colspan="5" class="vide">Pas encore de visite.</td></tr>'}</tbody></table></div>`;
  $("#rb-ok").onclick = () => action(() => post("/api/robot/reglages", { actif: $("#rb-actif").checked, pages_par_minute: +$("#rb-ppm").value }), "Réglages des robots enregistrés").then(route);
  $("#rb-nouv").onclick = () => editeurRobot(null);
  $$("[data-r]").forEach(c => c.onclick = () => editeurRobot(e.robots.find(r => r.id == c.dataset.r)));
  const go = async () => {
    const q = $("#ix-q").value.trim(); if (!q) return;
    $("#ix-res").innerHTML = '<p class="gris">…</p>';
    try {
      const r = await api(`/api/robots/chercher?q=${encodeURIComponent(q)}&perimetre=${$("#ix-p").value}`);
      $("#ix-res").innerHTML = r.pages.length ? r.pages.map(x => `<div class="journal-l" style="display:block"><a href="${lienSur(x.url)}" target="_blank" rel="noopener noreferrer">${esc(x.titre || x.url)}</a> <span class="gris">${esc(x.domaine)}${x.etat === "pdf" ? " · PDF" : ""}</span><br><small class="gris">${esc(x.extrait || "")}</small></div>`).join("") : '<p class="gris">Rien dans l\'index pour l\'instant.</p>';
    } catch (er) { $("#ix-res").innerHTML = `<p style="color:var(--rouge)">✗ ${esc(er.message)}</p>`; }
  };
  $("#ix-go").onclick = go; $("#ix-q").onkeydown = ev => { if (ev.key === "Enter") go(); };
};
function editeurRobot(r) {
  ouvrirTiroir(`<div class="entete"><div><h2>${r ? "Modifier le robot" : "Nouveau robot"}</h2><p class="gris">Il part des adresses de départ et suit les liens, dans son périmètre.</p></div><button class="btn icone" onclick="fermerTiroir()">✕</button></div>
    <div class="ligne-champs"><label class="champ"><span>Nom *</span><input id="ro-nom" value="${esc(r?.nom || "")}"></label>
    <label class="champ"><span>Périmètre</span><select id="ro-per"><option value="benin">Bénin : sites .bj et sites autorisés</option><option value="monde" ${r?.perimetre === "monde" ? "selected" : ""}>Monde : suit aussi les liens externes</option></select></label></div>
    <label class="champ"><span>Adresses de départ (une par ligne)</span><textarea id="ro-gr" style="min-height:140px" placeholder="https://www.exemple.bj/">${esc(r?.graines || "")}</textarea><small>Page d'accueil ou page d'actualités d'un site : le robot suit ses liens.</small></label>
    <label class="champ" id="ro-dom-l"><span>Sites autorisés en plus (Bénin), un par ligne</span><textarea id="ro-dom" placeholder="ex. beninwebtv.com (un site béninois qui n'est pas en .bj)">${esc(r?.domaines || "")}</textarea><small>Les sites des adresses de départ sont autorisés d'office, ainsi que tous les sites en .bj.</small></label>
    <div class="ligne-champs"><label class="champ"><span>Profondeur</span><input id="ro-prof" type="number" min="0" max="10" value="${esc(r?.profondeur ?? 3)}"><small>Nombre de clics depuis le départ.</small></label>
    <label class="champ"><span>Pages max par site</span><input id="ro-max" type="number" min="10" value="${esc(r?.pages_par_site ?? 2000)}"></label></div>
    <div class="ligne-champs"><label class="champ"><span>Priorité</span><input id="ro-prio" type="number" min="0" value="${esc(r?.priorite ?? 1)}"><small>1 = exploré en premier (Bénin).</small></label>
    <label class="interrupteur champ" style="margin-top:28px"><input type="checkbox" id="ro-actif" ${r?.actif === 0 ? "" : "checked"}> robot actif</label></div>
    <button class="btn primaire" id="ro-ok">Enregistrer</button>`);
  const maj = () => $("#ro-dom-l").hidden = $("#ro-per").value !== "benin";
  $("#ro-per").onchange = maj; maj();
  $("#ro-ok").onclick = async () => {
    await action(() => post("/api/robot", { id: r?.id, nom: $("#ro-nom").value, perimetre: $("#ro-per").value, graines: $("#ro-gr").value, domaines: $("#ro-dom").value, profondeur: +$("#ro-prof").value, pages_par_site: +$("#ro-max").value, priorite: +$("#ro-prio").value, actif: $("#ro-actif").checked }), "Robot enregistré");
    fermerTiroir(); route();
  };
}

// ---------- sauvegardes
const taille = o => o == null ? "—" : o >= 1024 ** 3 ? (o / 1024 ** 3).toFixed(2) + " Go" : o >= 1024 ** 2 ? (o / 1024 ** 2).toFixed(1) + " Mo" : Math.max(1, Math.round(o / 1024)) + " Ko";
PAGES.sauvegardes = async (q) => {
  titre("Sauvegardes", "Copie chiffrée en local, et sur tes R2 avec priorité, limite et débordement");
  const e = await api("/api/sauvegardes" + (q.distant ? "?distant=1" : ""));
  const r = e.reglages;
  const dest = d => {
    const pc = d.utilise_octets != null ? Math.min(100, d.utilise_octets / d.quota_octets * 100) : null;
    return `<tr><td><div class="titre">${esc(d.nom)}</div><small class="mono">${esc(d.bucket)}${d.prefixe ? "/" + esc(d.prefixe) : ""}</small><br><small>${esc(d.endpoint)}</small></td>
      <td class="droite">${d.priorite}</td>
      <td style="min-width:200px">${pc != null ? `<div class="barres-h"><div class="piste"><div class="rempli" style="width:${pc}%;${pc > 90 ? "background:var(--rouge)" : ""}"></div></div></div><small>${taille(d.utilise_octets)} sur ${taille(d.quota_octets)} (plein à ${taille(d.quota_octets)})</small>` : `<small>limite ${taille(d.quota_octets)} · pas encore mesuré</small>`}</td>
      <td>${!d.actif ? '<span class="badge">désactivée</span>' : !d.identifiants ? '<span class="badge b-rejete">clés absentes</span>' : d.derniere_erreur ? `<span class="badge b-rejete" title="${esc(d.derniere_erreur)}">erreur</span><br><small style="color:var(--rouge)">${esc(d.derniere_erreur.slice(0, 80))}</small>` : '<span class="badge b-valide">prête</span>'}</td>
      <td class="droite"><div class="flex" style="justify-content:flex-end"><button class="btn petit" data-test="${d.id}">Tester</button><button class="btn petit" data-mod="${d.id}">Modifier</button><button class="btn petit danger" data-sup="${d.id}">Retirer</button></div></td></tr>`;
  };
  $("#vue").innerHTML = `
    <div class="grille g-kpi">
      <div class="carte kpi"><div class="barre" style="background:${e.erreur ? "var(--rouge)" : "var(--vert)"}"></div><div class="val" style="font-size:20px">${e.derniere ? depuis(e.derniere) : "jamais"}</div><div class="lib">dernière sauvegarde</div><div class="sous">${e.bilan ? `${taille(e.bilan.taille)} · ${e.bilan.destinations ? `${e.bilan.copies} copie(s) sur R2` : "locale seulement"}` : ""}</div></div>
      <div class="carte kpi"><div class="barre" style="background:var(--accent)"></div><div class="val" style="font-size:20px">${r.auto ? "toutes les " + r.frequence_heures + " h" : "manuelle"}</div><div class="lib">fréquence</div><div class="sous">garder ${r.retention} sauvegarde(s) · ${r.copies} copie(s)</div></div>
      <div class="carte kpi"><div class="barre" style="background:var(--accent-2)"></div><div class="val">${e.destinations.filter(d => d.actif).length}</div><div class="lib">destination(s) R2</div><div class="sous">${e.destinations.length ? "par ordre de priorité" : "aucune : copie locale seulement"}</div></div>
    </div>
    ${e.erreur ? `<div class="carte" style="border-color:rgba(248,113,113,.4);margin-bottom:16px;color:#fecaca">⚠ ${esc(e.erreur)}</div>` : ""}
    ${!e.phrase ? `<div class="carte" style="border-color:rgba(251,191,36,.4);margin-bottom:16px">⚠ <b>Aucune phrase secrète</b> : les sauvegardes sont désactivées tant qu'elle n'est pas définie (le reste d'eNetenv fonctionne normalement).</div>` : ""}
    <div class="outils"><button class="btn primaire" id="sv-go" ${e.phrase && !e.en_cours ? "" : "disabled"}>${e.en_cours ? "Sauvegarde en cours…" : "Sauvegarder maintenant"}</button><span class="espace"></span><button class="btn" id="d-nouv">+ Ajouter une destination R2</button></div>
    <div class="carte" style="padding:0;margin-bottom:16px">${e.destinations.length ? `<table class="tab"><thead><tr><th>Destination</th><th class="droite">Priorité</th><th>Espace</th><th>État</th><th></th></tr></thead><tbody>${e.destinations.map(dest).join("")}</tbody></table>` : '<div class="vide">Aucune destination R2. Les sauvegardes restent locales (dans le dossier des données) jusqu\'à ce que tu en ajoutes une.</div>'}</div>
    <div class="grille g-2b">
      <div class="carte"><h2>Phrase secrète ${e.phrase ? '<span class="badge b-valide">définie</span>' : '<span class="badge b-candidat">absente</span>'}</h2>
        <p class="gris" style="margin-top:-6px">Elle chiffre chaque sauvegarde. <b style="color:var(--jaune)">Sans elle, aucune restauration n'est possible</b> : note-la ailleurs que sur ce PC.</p>
        <div class="ligne-champs"><input id="ph-1" type="password" placeholder="12 caractères au moins"><input id="ph-2" type="password" placeholder="confirmation"></div>
        <button class="btn primaire" id="ph-ok" style="margin-top:10px">${e.phrase ? "Changer la phrase" : "Définir la phrase"}</button>
        ${e.phrase ? '<small class="gris" style="display:block;margin-top:8px">Changer la phrase ne rechiffre pas les anciennes sauvegardes : elles gardent l\'ancienne.</small>' : ""}</div>
      <div class="carte"><h2>Réglages</h2>
        <label class="interrupteur champ"><input type="checkbox" id="sr-auto" ${r.auto ? "checked" : ""}> sauvegarde automatique</label>
        <div class="ligne-champs"><label class="champ"><span>Toutes les (heures)</span><input id="sr-freq" type="number" min="1" value="${r.frequence_heures}"></label>
        <label class="champ"><span>Sauvegardes gardées sur R2</span><input id="sr-ret" type="number" min="1" value="${r.retention}"></label></div>
        <label class="champ"><span>Copies de chaque morceau</span><input id="sr-cop" type="number" min="1" max="5" value="${r.copies}"><small>1 = débordement simple ; 2 ou plus = chaque morceau sur plusieurs destinations (si la place le permet).</small></label>
        <button class="btn primaire" id="sr-ok">Enregistrer</button></div>
    </div>
    <div class="carte" style="margin-top:16px;padding:0"><div class="flex" style="padding:14px 16px"><h2 style="margin:0">Sauvegardes disponibles</h2><span class="espace"></span><a class="btn petit" href="#/sauvegardes?distant=1">${q.distant ? "↻ Actualiser" : "Lister (local + R2)"}</a></div>
      ${!q.distant ? '<div class="vide">Clique « Lister » pour interroger les destinations R2.</div>' : (e.sauvegardes || []).length ? `<table class="tab"><thead><tr><th>Sauvegarde</th><th>Contenu</th><th>Taille</th><th>Où</th><th></th></tr></thead><tbody>
        ${e.sauvegardes.map(m => `<tr><td><div class="titre">${quand(m.cree)}</div><small class="mono">${esc(m.id)} · v${esc(m.version)}</small></td>
          <td><small>${Object.entries(m.contenu || {}).map(([k, v]) => `${nb(v)} ${esc({ mention: "mentions", categorie: "catégories", requete: "requêtes" }[k] || k)}`).join(" · ")}</small></td><td>${taille(m.taille_archive)}</td>
          <td>${m.ou.map(o => `<span class="puce">${esc(o)}</span>`).join("")}</td>
          <td class="droite"><button class="btn petit" data-rest="${esc(m.id)}">Restaurer</button></td></tr>`).join("")}</tbody></table>` : '<div class="vide">Aucune sauvegarde trouvée.</div>'}
      ${(e.erreurs || []).map(x => `<p style="color:var(--rouge);padding:0 16px">⚠ ${esc(x)}</p>`).join("")}</div>`;
  $("#sv-go").onclick = async () => { await action(() => post("/api/sauvegarde/lancer"), "Sauvegarde lancée en arrière-plan"); setTimeout(route, 3000); };
  $("#ph-ok").onclick = async () => {
    if ($("#ph-1").value !== $("#ph-2").value) return toast("Les deux saisies sont différentes.", "err");
    await action(() => post("/api/sauvegarde/phrase", { phrase: $("#ph-1").value }), "Phrase secrète enregistrée"); route();
  };
  $("#sr-ok").onclick = async () => { await action(() => post("/api/sauvegarde/reglages", { auto: $("#sr-auto").checked, frequence_heures: +$("#sr-freq").value, retention: +$("#sr-ret").value, copies: +$("#sr-cop").value }), "Réglages enregistrés"); route(); };
  $("#d-nouv").onclick = () => editeurDestination(null);
  $$("[data-mod]").forEach(b => b.onclick = () => editeurDestination(e.destinations.find(d => d.id == b.dataset.mod)));
  $$("[data-test]").forEach(b => b.onclick = async () => { b.disabled = true; try { const x = await post("/api/destination/tester", { id: +b.dataset.test }); toast(`✔ Écriture, lecture et suppression réussies · ${taille(x.utilise_octets)} occupés`, "ok"); } catch (er) { toast("✗ " + er.message, "err"); } route(); });
  $$("[data-sup]").forEach(b => b.onclick = async () => { if (!confirm("Retirer cette destination ? Ses fichiers restent dans le bucket ; ses clés sont oubliées.")) return; await action(() => post("/api/destination/supprimer", { id: +b.dataset.sup }), "Destination retirée"); route(); });
  $$("[data-rest]").forEach(b => b.onclick = async () => {
    const c = prompt(`Restaurer ${b.dataset.rest} ?\n\nLa base actuelle sera remplacée (une copie est gardée à côté). Tape RESTAURER pour confirmer :`);
    if (c !== "RESTAURER") return;
    const x = await action(() => post("/api/sauvegarde/restaurer", { id: b.dataset.rest, confirmation: c }), "Restauration terminée");
    toast(`Ancienne base gardée : ${x.ancienne_base}`); rafraichirEtat(); route();
  });
};
function editeurDestination(d) {
  ouvrirTiroir(`<div class="entete"><div><h2>${d ? "Modifier la destination" : "Nouvelle destination R2"}</h2><p class="gris">Cloudflare R2 (ou tout stockage compatible S3). Clé d'API R2 : droits « lecture et écriture d'objets » sur ce bucket.</p></div><button class="btn icone" onclick="fermerTiroir()">✕</button></div>
    <div class="ligne-champs"><label class="champ"><span>Nom</span><input id="d-nom" value="${esc(d?.nom || "")}" placeholder="ex. R2 principal"></label>
    <label class="champ"><span>Priorité</span><input id="d-prio" type="number" min="0" value="${esc(d?.priorite ?? 1)}"><small>1 = utilisée en premier.</small></label></div>
    <label class="champ"><span>Identifiant de compte R2, ou adresse complète</span><input id="d-end" value="${esc(d?.endpoint || "")}" placeholder="ex. 3f9c…a1 ou https://3f9c…a1.r2.cloudflarestorage.com"></label>
    <div class="ligne-champs"><label class="champ"><span>Bucket *</span><input id="d-bucket" value="${esc(d?.bucket || "")}"></label>
    <label class="champ"><span>Dossier dans le bucket</span><input id="d-pref" value="${esc(d?.prefixe ?? "enetenv")}"></label></div>
    <div class="ligne-champs"><label class="champ"><span>Considérer plein à (Go) *</span><input id="d-quota" value="${d ? (d.quota_octets / 1024 ** 3).toFixed(2) : "9.5"}"><small>Gratuit R2 : 10 Go. Au-delà de cette limite, les morceaux vont sur la destination suivante.</small></label>
    <label class="champ"><span>Région</span><input id="d-reg" value="${esc(d?.region || "auto")}"></label></div>
    <div class="ligne-champs"><label class="champ"><span>ID de clé d'accès ${d?.identifiants ? '<span class="badge b-valide">enregistrée</span>' : ""}</span><input id="d-acc" type="password" placeholder="${d?.identifiants ? "vide = garder" : ""}"></label>
    <label class="champ"><span>Clé secrète</span><input id="d-sec" type="password" placeholder="${d?.identifiants ? "vide = garder" : ""}"></label></div>
    <label class="interrupteur" style="margin-bottom:16px"><input type="checkbox" id="d-actif" ${d?.actif === 0 ? "" : "checked"}> destination active</label><br>
    <button class="btn primaire" id="d-ok">Enregistrer</button>`);
  $("#d-ok").onclick = async () => {
    const r = await action(() => post("/api/destination", { id: d?.id, nom: $("#d-nom").value, priorite: +$("#d-prio").value, endpoint: $("#d-end").value, bucket: $("#d-bucket").value, prefixe: $("#d-pref").value, quota_go: $("#d-quota").value, region: $("#d-reg").value, acces: $("#d-acc").value, secret: $("#d-sec").value, actif: $("#d-actif").checked }), "Destination enregistrée");
    fermerTiroir();
    try { const x = await post("/api/destination/tester", { id: r.id }); toast(`✔ Connexion réussie · ${taille(x.utilise_octets)} occupés`, "ok"); } catch (er) { toast("✗ Test : " + er.message, "err"); }
    route();
  };
}

// ---------- journal
PAGES.journal = async () => {
  titre("Journal", "Ce que le service a fait, et ce qui a échoué");
  const jl = await api("/api/journal?n=400");
  $("#vue").innerHTML = `<div class="carte">${jl.map(l => `<div class="journal-l ${esc(l.niveau)}"><time>${quand(l.le)}</time><span>${esc(l.message)}</span></div>`).join("") || '<div class="vide">Journal vide.</div>'}</div>`;
};

// ---------- réglages
PAGES.reglages = async () => {
  titre("Réglages", "Fonctionnement du service, envoi à GIDAT, secrets");
  const r = await api("/api/reglages");
  const v = r.valeurs;
  $("#vue").innerHTML = `<div class="grille g-2b">
    <div class="carte"><h2>Collecte</h2>
      <label class="champ"><span>Fréquence par défaut (minutes)</span><input id="g-iv" type="number" min="15" value="${esc(v.intervalle_minutes)}"><small>Utilisée par les catégories et requêtes sans fréquence propre.</small></label>
      <label class="champ"><span>Seuil de validation (0 à 1)</span><input id="g-seuil" type="number" step="0.05" min="0.1" max="1" value="${esc(v.seuil)}"><small>Score à partir duquel une mention est validée et envoyée à GIDAT.</small></label>
      <label class="champ"><span>Contact pour OpenStreetMap (e-mail)</span><input id="g-contact" value="${esc(v.contact)}"></label>
      <label class="interrupteur champ"><input type="checkbox" id="g-push" ${v.push_auto ? "checked" : ""}> envoyer automatiquement à GIDAT après chaque collecte</label>
      <button class="btn primaire" id="g-ok">Enregistrer</button></div>
    <div class="carte"><h2>Serveur GIDAT</h2>
      <label class="champ"><span>Adresse</span><input id="g-hote" value="${esc(v.gidat?.hote || "")}"></label>
      <div class="ligne-champs"><label class="champ"><span>Utilisateur</span><input id="g-util" value="${esc(v.gidat?.utilisateur || "root")}"></label>
      <label class="champ"><span>Port SSH</span><input id="g-port" type="number" value="${esc(v.gidat?.port || 22)}"></label></div>
      <button class="btn primaire" id="gi-ok">Enregistrer</button></div>
    <div class="carte"><h2>Secrets</h2><p class="gris" style="margin-top:-6px">Stockés à part, lisibles uniquement par le service. Jamais réaffichés.</p>
      <label class="champ"><span>Clé d'API YouTube ${r.secrets.youtube_cle ? '<span class="badge b-valide">renseignée</span>' : '<span class="badge">absente</span>'}</span><input id="s-yt" type="password" placeholder="${r.secrets.youtube_cle ? "laisser vide pour garder la clé actuelle" : "clé de la console Google Cloud"}"></label>
      <div class="flex"><button class="btn primaire" id="s-ok">Enregistrer la clé</button>${r.secrets.youtube_cle ? '<button class="btn danger" id="s-suppr">Supprimer</button>' : ""}</div></div>
    <div class="carte" style="grid-column:1/-1"><h2>Score</h2><p class="gris" style="margin-top:-6px">Comment une mention gagne ou perd de la confiance. Enregistrer réévalue tout ce qui n'est pas encore envoyé.</p>
      <div class="grille" style="grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:12px">
      ${Object.entries(r.score.base).map(([k, x]) => `<label class="champ"><span>Base : source ${esc(k)}</span><input type="number" step="0.05" data-sc="base.${k}" value="${x}"></label>`).join("")}
      <label class="champ"><span>Liste blanche</span><input type="number" step="0.05" data-sc="liste_blanche" value="${r.score.liste_blanche}"></label>
      ${Object.entries(r.score.precision).map(([k, x]) => `<label class="champ"><span>Lieu : ${esc(k)}</span><input type="number" step="0.05" data-sc="precision.${k}" value="${x}"></label>`).join("")}
      <label class="champ"><span>Appui d'un autre média</span><input type="number" step="0.05" data-sc="appui" value="${r.score.appui}"></label>
      <label class="champ"><span>Bonus à partir de 2 médias</span><input type="number" step="0.05" data-sc="appui_2_medias" value="${r.score.appui_2_medias}"></label>
      <label class="champ"><span>Contradiction (source aussi fiable)</span><input type="number" step="0.05" data-sc="contradiction_forte" value="${r.score.contradiction_forte}"></label>
      <label class="champ"><span>Contradiction (source moins fiable)</span><input type="number" step="0.05" data-sc="contradiction_faible" value="${r.score.contradiction_faible}"></label>
      <label class="champ"><span>Distance « même lieu » (m)</span><input type="number" step="100" data-sc="distance_m" value="${r.score.distance_m}"></label>
      <label class="champ"><span>Fenêtre d'appui (jours)</span><input type="number" data-sc="fenetre_jours" value="${r.score.fenetre_jours}"></label>
      <label class="champ"><span>Fenêtre incident (jours)</span><input type="number" data-sc="fenetre_incident_jours" value="${r.score.fenetre_incident_jours}"></label></div>
      <div class="flex"><button class="btn primaire" id="sc-ok">Enregistrer et réévaluer</button><button class="btn" id="sc-def">Valeurs par défaut</button></div></div>
    <div class="carte"><h2>Autres secrets</h2><p class="gris" style="margin-top:-6px">Pour les API JSON : utilisables avec {secret:nom} dans l'adresse ou les en-têtes d'une requête.</p>
      ${Object.keys(r.secrets).filter(k => k !== "youtube_cle" && !k.startsWith("r2")).map(k => `<div class="flex" style="margin-bottom:6px"><span class="puce mono">${esc(k)}</span><button class="btn petit danger" data-sup="${esc(k)}">Supprimer</button></div>`).join("") || '<p class="gris">Aucun.</p>'}
      <div class="ligne-champs"><input id="sx-nom" placeholder="nom (ex. api_meteo)"><input id="sx-val" type="password" placeholder="valeur"></div>
      <button class="btn primaire" id="sx-ok" style="margin-top:10px">Ajouter le secret</button></div>
    <div class="carte"><h2>À propos</h2><dl class="kv"><dt>Version</dt><dd>${esc(ETAT?.version || "")}</dd><dt>Données</dt><dd class="mono">${esc(r.donnees)}</dd><dt>Tableau de bord</dt><dd class="mono">http://127.0.0.1:${esc(v.port)}</dd></dl>
      <div class="flex" style="margin-top:14px"><button class="btn" id="m-ok">Rechercher une mise à jour</button><span id="m-res" class="gris"></span></div></div></div>`;
  $("#g-ok").onclick = () => action(() => post("/api/reglages", { valeurs: { intervalle_minutes: +$("#g-iv").value, seuil: +$("#g-seuil").value, contact: $("#g-contact").value.trim(), push_auto: $("#g-push").checked } }), "Réglages enregistrés");
  $("#gi-ok").onclick = () => action(() => post("/api/reglages", { valeurs: { "gidat.hote": $("#g-hote").value.trim(), "gidat.utilisateur": $("#g-util").value.trim(), "gidat.port": +$("#g-port").value } }), "Serveur GIDAT enregistré");
  $("#s-ok").onclick = async () => { const k = $("#s-yt").value.trim(); if (!k) return; await action(() => post("/api/secret", { cle: "youtube_cle", valeur: k }), "Clé enregistrée"); route(); };
  if ($("#s-suppr")) $("#s-suppr").onclick = async () => { await action(() => post("/api/secret", { cle: "youtube_cle", valeur: "" }), "Clé supprimée"); route(); };
  const lireScore = () => { const o = JSON.parse(JSON.stringify(r.score)); $$("[data-sc]").forEach(i => { const [a, b] = i.dataset.sc.split("."); if (b) o[a][b] = +i.value; else o[a] = +i.value; }); return o; };
  $("#sc-ok").onclick = () => action(() => post("/api/score", { score: lireScore() }), "Score enregistré — réévaluation en arrière-plan");
  $("#sc-def").onclick = async () => { await action(() => post("/api/score", { score: r.score_defaut }), "Valeurs par défaut rétablies"); route(); };
  $("#sx-ok").onclick = async () => { await action(() => post("/api/secret", { cle: $("#sx-nom").value.trim(), valeur: $("#sx-val").value }), "Secret enregistré"); route(); };
  $$("[data-sup]").forEach(b => b.onclick = async () => { await action(() => post("/api/secret", { cle: b.dataset.sup, valeur: "" }), "Secret supprimé"); route(); });
  $("#m-ok").onclick = async () => { $("#m-res").textContent = "…"; try { const x = await post("/api/maj"); $("#m-res").textContent = x.maj_dispo ? `⬆ ${x.maj_dispo} disponible : lance « enetenv update »` : "À jour."; } catch (e) { $("#m-res").textContent = "✗ " + e.message; } };
};

// ------------------------------------------------------------------ routeur
async function route() {
  const h = location.hash.replace(/^#\/?/, "");
  const [chemin, qs] = h.split("?");
  const [page, id] = (chemin || "vue").split("/");
  const q = Object.fromEntries(new URLSearchParams(qs || ""));
  const nom = PAGES[page] ? page : "vue";
  dessinerNav(nom);
  try { await PAGES[nom](q, id); }
  catch (e) { $("#vue").innerHTML = `<div class="carte" style="color:var(--rouge)">✗ ${esc(e.message)}</div>`; }
}
window.addEventListener("hashchange", () => { fermerTiroir(); route(); });
rafraichirEtat().then(route);
setInterval(rafraichirEtat, 10000);
