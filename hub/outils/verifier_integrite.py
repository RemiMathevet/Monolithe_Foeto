#!/usr/bin/env python3
# SPDX-License-Identifier: CC-BY-NC-SA-4.0 | Hub Light | Monolithe_Foeto
"""Contrôles d'intégrité, de sécurité et de non-régression du dépôt.

    python3 hub/outils/verifier_integrite.py

Vérifie, sans réseau ni dépendance obligatoire hors bibliothèque standard
(et Node / Flask s'ils sont installés sur le poste) :

  · indépendance hors ligne des modules HTML (aucune ressource distante) ;
  · parité octet pour octet entre pack_telephone/ et Macro/ / Radio/ ;
  · syntaxe JavaScript de tous les blocs <script> et fichiers .js (via Node) ;
  · échappement XSS et rendu front (akinator.js, dossiers.html, radio.html) ;
  · non-régression backend (réindexation examen_clinique 0.3.0, NaN/Inf,
    dates BaMaRa mal formées, traversée de chemin sur /photos/, assemblage micro).
"""

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ICI = Path(__file__).resolve().parent
HUB = ICI.parent
APP = HUB / "app"
DEPOT = HUB.parent
sys.path.insert(0, str(APP))
sys.path.insert(0, str(DEPOT / "micro"))

import assembler       # noqa: E402
import bamara          # noqa: E402
import biometrie       # noqa: E402
import ingest          # noqa: E402

DOSSIER = "26P0123"    # numéro fictif déclaré dans .githooks/pre-commit

EXT_RES_RE = re.compile(
    r'<(?:script|link|img|iframe|audio|video|source)\b[^>]*\b(?:src|href)\s*=\s*["\']?(?:https?:|//)[^"\'\s>]+'
    r'|@import\s+(?:url\()?["\']?(?:https?:|//)[^"\'\s)]+'
    r'|url\(\s*["\']?(?:https?:|//)[^"\'\s)]+',
    re.IGNORECASE,
)

PACK_MODULES = [
    "Macro/examen_clinique.html",
    "Macro/biometrie_clinique.html",
    "Radio/radio.html",
    "Macro/autopsie.html",
    "Macro/neuropath.html",
    "Macro/macro_placenta.html",
]


def main():
    ok = rate = 0

    def chk(nom, cond, detail=""):
        nonlocal ok, rate
        if cond:
            ok += 1
            print(f"  ok   {nom}")
        else:
            rate += 1
            print(f"  RATÉ {nom}" + (f" — {detail}" if detail else ""))

    # 1. Invariant hors ligne
    print("Indépendance hors ligne")
    html_files = sorted(p for p in DEPOT.rglob("*.html") if ".git" not in p.parts)
    fuites = []
    for p in html_files:
        m = EXT_RES_RE.search(p.read_text(encoding="utf-8", errors="replace"))
        if m:
            fuites.append(f"{p.relative_to(DEPOT)}: {m.group(0)[:80]}")
    chk(f"aucune ressource externe dans {len(html_files)} HTML", not fuites, "; ".join(fuites[:3]))

    # 2. Parité pack_telephone
    print("Pack téléphone")
    empr = {}
    for ligne in (DEPOT / "pack_telephone" / "EMPREINTES.txt").read_text(encoding="utf-8").splitlines():
        if ligne.strip():
            h, nom = ligne.split(None, 1)
            empr[nom.strip()] = h.strip()
    for rel in PACK_MODULES:
        src = DEPOT / rel
        dst = DEPOT / "pack_telephone" / src.name
        b_src, b_dst = src.read_bytes(), dst.read_bytes()
        chk(f"parité {rel}", b_src == b_dst and empr.get(src.name) == hashlib.sha256(b_src).hexdigest())

    # 3. Contrats modules & assembleur
    print("Contrats modules et assembleur")
    for rel in ("admin/administratif.html", "Radio/radio.html", "Macro/examen_clinique.html",
                "Macro/biometrie_clinique.html", "Macro/autopsie.html", "Macro/neuropath.html",
                "Macro/macro_placenta.html", "micro/micro.html", "micro/grille_poumon.html"):
        txt = (DEPOT / rel).read_text(encoding="utf-8")
        chk(f"{rel} expose relire()", bool(re.search(r'\bfunction\s+relire\s*\(', txt)))

    radio_txt = (DEPOT / "Radio/radio.html").read_text(encoding="utf-8")
    chk("radio.html : « agenesie sacree » → HP:0010305", '["agenesie sacree"], code:"HP:0010305"' in radio_txt)

    # micro/assembler.py : apostrophe dans un titre et base -presence
    chk("assembler.nom_base détecte -presence",
        assembler.nom_base('var MODULE="grille_x"; var ETATS = "presence"; var DB_NAME = "foeto-" + MODULE;', "grille_x")
        == "foeto-grille_x-presence")
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        g = td / "grille_test.html"
        g.write_text('<!DOCTYPE html><title>Grille de lecture — Cœur d\'essai</title>'
                     '<script>var MODULE="grille_test"; var VERSION="1.0.0";</script>', encoding="utf-8")
        ancien_ici = assembler.ICI
        try:
            assembler.ICI = td
            sortie, _ = assembler.assembler(["test"], td / "out.html")
            out_txt = sortie.read_text(encoding="utf-8")
            m = re.search(r"var ORGANES = (\[.*?\]);", out_txt)
            chk("assembler.py sérialise les apostrophes en JSON valide",
                bool(m) and json.loads(m.group(1))[0]["nom"] == "Cœur d'essai")
        finally:
            assembler.ICI = ancien_ici

    # 4. Backend : ingest, biometrie, bamara
    print("Backend (ingest, biometrie, bamara)")
    chk("ingest.num rejette NaN et Inf",
        ingest.num(float("nan")) is None and ingest.num("inf") is None and ingest.num("-inf") is None)
    chk("biometrie.z rejette NaN et Inf",
        biometrie.z(float("nan"), 10, 2) is None and biometrie.z(10, float("inf"), 2) is None)
    chk("bamara.date_bamara tolère une date mal formée",
        bamara.date_bamara("death_date", "err")["death_date_year"] is None
        and bamara.date_bamara("death_date", "2026-xx-01")["death_date_year"] is None)

    with tempfile.TemporaryDirectory() as tmp:
        racine = Path(tmp)
        ingest.arborescence(racine)
        cx, _ = ingest.ouvrir(racine / "hub.sqlite")
        ingest.migrer(cx, APP / "migrations", bavard=False)
        doc_v1 = {
            "schema_version": "0.3.0", "module": "examen_clinique", "module_version": "2.2.0",
            "dossier": DOSSIER, "operateur": "RM", "exported_at": "2026-01-02T10:00:00.000Z",
            "trame_attendue": 15,
            "retention": {"maroun": 2, "genest": "12h", "genest_h": 12, "genest_libelle": "≥ 12 h"},
            "etages": [{"id": "tete", "titre": "Tête", "items": [
                {"id": "yeux", "label": "Yeux", "etat": "anormal",
                 "anomalies": [{"label": "Télécanthus", "hpo_id": "HP:0000506"}],
                 "vu_normal": [], "precisions": None}
            ]}],
            "cliches_libres": [],
        }
        doc_v0 = dict(doc_v1, exported_at="2026-01-01T10:00:00.000Z",
                      retention={"maroun": 1, "genest": "6h", "genest_h": 6, "genest_libelle": "≥ 6 h"})
        e1, m1, sid1 = ingest.ingerer(cx, racine, json.dumps(doc_v1).encode(), f"{DOSSIER}_examen_clinique.json")
        # Export plus ancien arrivant après (déclenche re-indexation de courante)
        e0, m0, sid0 = ingest.ingerer(cx, racine, json.dumps(doc_v0).encode(), f"{DOSSIER}_examen_clinique (1).json")
        cx.commit()
        faites, sans_ad, _ = ingest.reindexer(cx, bavard=False)
        ingest.rendre_courante(cx, sid0)
        grade = cx.execute("SELECT grade_maceration FROM examen_clinique_retention WHERE saisie_id=?", (sid0,)).fetchone()[0]
        cx.close()
        chk("examen_clinique 0.3.0 : retard + --reindex + rendre_courante sans IntegrityError",
            e1 == "info" and e0 == "info" and faites == 2 and sans_ad == 0 and grade == 1,
            f"e1={e1} e0={e0} faites={faites} grade={grade}")

    # 5. Serveur Flask (sécurité /photos/ et /api/rejets/)
    try:
        import serveur as hub_serveur
    except SystemExit:
        hub_serveur = None
    if hub_serveur is not None:
        print("Serveur Flask (sécurité)")
        with tempfile.TemporaryDirectory() as tmp:
            racine = Path(tmp) / "hub"
            ingest.arborescence(racine)
            cx, _ = ingest.ouvrir(racine / "hub.sqlite")
            ingest.migrer(cx, APP / "migrations", bavard=False)
            cx.close()
            # Dossier frère commençant par le même préfixe « photos »
            secret = racine / "photos_secret"
            secret.mkdir()
            (secret / "fuite.txt").write_text("CONFIDENTIEL", encoding="utf-8")
            (racine / "photos" / "ok.jpg").write_bytes(b"\xff\xd8\xff\xd9")

            app = hub_serveur.creer_app(racine, DEPOT)
            cl = app.test_client()
            r_trav = cl.get("/photos/../photos_secret/fuite.txt", headers={"Host": "127.0.0.1:5005"})
            r_ok = cl.get("/photos/ok.jpg", headers={"Host": "127.0.0.1:5005"})
            chk("/photos/ bloque la traversée vers dossier frère photos_secret/",
                r_trav.status_code in (403, 404) and b"CONFIDENTIEL" not in r_trav.data,
                f"status={r_trav.status_code}")
            chk("/photos/ sert un cliché légitime", r_ok.status_code == 200)

            # Reprise de rejet : refuse .txt et n'écrase pas un fichier existant dans arrivee/
            (racine / "rejets" / "20260101-100000_cas.json").write_text("{}", encoding="utf-8")
            (racine / "rejets" / "20260101-100000_cas.json.txt").write_text("motif", encoding="utf-8")
            (racine / "arrivee" / "cas.json").write_text('{"existant":1}', encoding="utf-8")
            r_txt = cl.post("/api/rejets/20260101-100000_cas.json.txt/reprendre", headers={"Host": "127.0.0.1:5005"})
            r_rep = cl.post("/api/rejets/20260101-100000_cas.json/reprendre", headers={"Host": "127.0.0.1:5005"})
            chk("/api/rejets/ refuse les fichiers motif .txt", r_txt.status_code == 404)
            chk("/api/rejets/ n'écrase pas un fichier existant dans arrivee/",
                r_rep.status_code == 200
                and (racine / "arrivee" / "cas.json").read_text(encoding="utf-8") == '{"existant":1}'
                and (racine / "arrivee" / "cas-2.json").is_file())

    # 6. Syntaxe JS & contrôles XSS/front via Node (si présent)
    node = shutil.which("node")
    if node:
        print("JavaScript (syntaxe + XSS + rendu via Node)")
        js_check = r"""
const fs = require('fs'), path = require('path'), vm = require('vm');
const REPO = process.argv[1];
const results = [];
function chk(name, cond, detail) { results.push({ name, ok: !!cond, detail: detail || '' }); }

// a) Syntaxe de tous les <script> HTML et .js
function walk(dir, acc = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    if (e.name === '.git') continue;
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, acc); else acc.push(p);
  }
  return acc;
}
const all = walk(REPO);
let synErrs = [];
for (const f of all.filter(x => x.endsWith('.html'))) {
  const html = fs.readFileSync(f, 'utf8');
  const re = /<script\b([^>]*)>([\s\S]*?)<\/script>/gi;
  let m, i = 0;
  while ((m = re.exec(html)) !== null) {
    i++;
    if (/type\s*=\s*["']?(text\/plain|application\/json)/i.test(m[1]) || /\bsrc\s*=/i.test(m[1])) continue;
    try { new vm.Script(m[2], { filename: path.relative(REPO, f) + '#' + i }); }
    catch (e) { synErrs.push(path.relative(REPO, f) + '#' + i + ': ' + e.message); }
  }
}
for (const f of all.filter(x => x.endsWith('.js'))) {
  try { new vm.Script(fs.readFileSync(f, 'utf8'), { filename: path.relative(REPO, f) }); }
  catch (e) { synErrs.push(path.relative(REPO, f) + ': ' + e.message); }
}
chk('syntaxe JS de tous les HTML et JS (' + all.filter(x => x.endsWith('.html') || x.endsWith('.js')).length + ' fichiers)',
    synErrs.length === 0, synErrs.slice(0, 3).join(' ; '));

// b) akinator.js : akEsc & akJs échappent les guillemets et balises
const akSrc = fs.readFileSync(path.join(REPO, 'hub/app/web/akinator.js'), 'utf8');
const akCtx = { window: {}, document: { getElementById: () => null, querySelectorAll: () => [] }, console };
vm.runInNewContext(akSrc, akCtx);
const payload = '" onfocus="alert(1)\'<b>';
const escaped = akCtx.akEsc(payload);
chk('akinator.akEsc échappe " \' < > &',
    !escaped.includes('"') && !escaped.includes("'") && !escaped.includes('<') && escaped.includes('&quot;') && escaped.includes('&#39;'));
const jsArg = akCtx.akJs(payload);
chk('akinator.akJs protège les attributs onclick', !jsArg.includes('"') && !jsArg.includes("'"));

// c) dossiers.html : helpers libelleChip, cheminSur, rendreEtages, rendreArbre, md
const dosHtml = fs.readFileSync(path.join(REPO, 'hub/app/dossiers.html'), 'utf8');
const dosScript = Array.from(dosHtml.matchAll(/<script[^>]*>([\s\S]*?)<\/script>/gi), m => m[1])
  .sort((a, b) => b.length - a.length)[0];
// Extraction des fonctions pures top-level sans exécuter le boot DOM
function extractFn(src, name) {
  const lines = src.split('\n');
  const startIdx = lines.findIndex(l => new RegExp('^function ' + name + '\\s*\\(').test(l));
  if (startIdx < 0) throw new Error('fonction introuvable : ' + name);
  if (/\}$/.test(lines[startIdx].trim())) return lines[startIdx];
  const endIdx = lines.findIndex((l, i) => i > startIdx && l === '}');
  if (endIdx < 0) throw new Error('fin de fonction introuvable : ' + name);
  return lines.slice(startIdx, endIdx + 1).join('\n');
}
const fnNames = ['esc', 'js', 'libelleChip', 'cheminSur', 'lisible', 'dateVariable', 'tuile', 'rendreEtages', 'rendreArbre', 'md'];
const sandbox = { ENVELOPPE: ['schema_version'], console };
for (const fn of fnNames) {
  vm.runInNewContext(extractFn(dosScript, fn), sandbox);
}
const htmlEtages = sandbox.rendreEtages({
  etages: [{ id: 't', titre: 'Tête', items: [{ id: 'y', label: 'Yeux', etat: 'anormal',
    anomalies: [{ label: 'Télécanthus', hpo_id: 'HP:0000506' }, { label: '<img src=x>', hpo_id: null }] }] }]
});
chk('dossiers.rendreEtages rend {label, hpo_id} sans [object Object] et échappe HTML',
    htmlEtages.includes('Télécanthus') && !htmlEtages.includes('[object Object]') && !htmlEtages.includes('<img src=x>'));
chk('dossiers.cheminSur rejette javascript:/data: et accepte photos/...',
    sandbox.cheminSur('javascript:alert(1)') === '' && sandbox.cheminSur('data:text/html,x') === ''
    && sandbox.cheminSur('//evil.example/x') === '' && sandbox.cheminSur('photos/26P0123/a.jpg') === 'photos/26P0123/a.jpg');
let arbreOk = false;
try { sandbox.rendreArbre({ x: [null, { a: 1 }] }); arbreOk = true; } catch (e) {}
chk('dossiers.rendreArbre tolère un tableau commençant par null', arbreOk);
let mdOk = false;
try { sandbox.md('|---|---|\n|---|\n'); mdOk = true; } catch (e) {}
chk('dossiers.md tolère un tableau sans ligne de données', mdOk);

process.stdout.write(JSON.stringify(results));
"""
        r = subprocess.run([node, "-e", js_check, str(DEPOT)], capture_output=True, text=True, check=False)
        if r.returncode != 0:
            chk("exécution des contrôles Node", False, r.stderr.strip()[:200])
        else:
            for item in json.loads(r.stdout):
                chk(item["name"], item["ok"], item.get("detail", ""))

    print(f"\n{ok} vérification(s) passée(s), {rate} en échec.")
    return 1 if rate else 0


if __name__ == "__main__":
    raise SystemExit(main())
