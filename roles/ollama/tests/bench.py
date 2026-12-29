#!/usr/bin/env python3
"""Banc d'essai de anonymise sur de FAUX contrats (rien de réel), pour compter les oublis exactement.

Usage : bench.py DOSSIER_DE_TRAVAIL [passes] [document...]   (soffice et pdftotext requis, Ollama démarré à la main)
Fabrique les PDF (HTML -> LibreOffice), lance anonymise.py dessus, puis cherche chaque valeur semée dans la sortie.
Une valeur est « oubliée » si un de ses mots (ou son écriture compacte, pour les numéros) reste dans la sortie.
"""
import json
import os
import re
import subprocess
import sys
import textwrap
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
ANONYMISE = os.path.join(HERE, "..", "files", "anonymise.py")

P1, P2, P3, P4, P5, P6 = ("Hélène Marchetti", "Baptiste Vandenbroucke", "Odile Ranvier-Castel",
                          "Gaspard Lemoine-Tissot", "Noémie Tchakarian", "Étienne Boursier")
O1, O2, O3, O4 = "Orbis Conseil", "Banque du Vexin", "Mutuelle Armor Assurances", "Fiduciaire Hautbois"
A1, A2, A3 = ("14 rue des Capucines, 61000 Alençon", "27 avenue du Général Leclerc, 76000 Rouen",
              "3 impasse des Glycines, 29200 Brest")
FILLER = [
    "Le présent contrat est conclu pour une durée d'un an à compter de sa signature et se renouvelle par tacite reconduction.",
    "Chaque partie s'engage à exécuter ses obligations de bonne foi et à informer l'autre de toute difficulté dans un délai raisonnable.",
    "Les prix s'entendent hors taxes et sont révisables chaque année selon l'indice contractuel défini à l'annexe financière.",
    "Toute modification du contrat fait l'objet d'un avenant écrit signé par les deux parties avant son entrée en vigueur.",
    "Le prestataire met en oeuvre les moyens nécessaires à la bonne exécution des services, sans garantie de résultat sauf mention contraire.",
    "En cas de force majeure, l'exécution des obligations est suspendue pendant la durée de l'événement, sans indemnité de part ni d'autre.",
    "Les informations échangées pendant l'exécution du contrat sont confidentielles et ne peuvent être divulguées à un tiers sans accord préalable.",
    "La résiliation peut intervenir à tout moment moyennant un préavis de trois mois notifié par lettre recommandée avec accusé de réception.",
    "Les factures sont payables à trente jours date de réception ; tout retard donne lieu à des pénalités égales à trois fois le taux d'intérêt légal.",
    "Les litiges relatifs à l'interprétation ou à l'exécution du contrat seront soumis, à défaut d'accord amiable, aux tribunaux compétents.",
    "Le client dispose d'un droit d'accès et de rectification sur les données le concernant, qu'il exerce auprès du service désigné à l'article des contacts.",
    "Les parties déclarent avoir lu l'ensemble des conditions générales et les accepter sans réserve, y compris leurs annexes.",
]


def fill(n, offset=0):
    return " ".join(FILLER[(offset + i) % len(FILLER)] for i in range(n))


def court():
    seeds = [("NOM", P1), ("NOM", P2), ("ORG", O1), ("ADR", A1), ("ADR", A2), ("ID", "CT-2025-084417"),
             ("TEL", "06 11 22 33 44"), ("MAIL", "helene.marchetti@orbis-conseil.example"), ("IBAN", "FR76 3000 6000 0112 3456 7890 189"),
             ("BIC", "AGRIFRPP882"), ("NAISS", "12 mars 1981"), ("ORG", O2)]
    html = f"""<h2>Contrat de prestation n° CT-2025-084417</h2>
<p>Entre la société {O1}, dont le siège est situé {A1}, représentée par Mme {P1}, et M. {P2}, demeurant {A2}, né le 12 mars 1981.</p>
<p>{fill(3)}</p><p>Contact : {P1}, téléphone 06 11 22 33 44, courriel helene.marchetti@orbis-conseil.example.</p>
<p>Les règlements s'effectuent sur le compte ouvert à la {O2} : IBAN FR76 3000 6000 0112 3456 7890 189, BIC AGRIFRPP882.</p>
<p>{fill(2, 5)}</p><p>Fait en deux exemplaires. Signatures : {P1} &nbsp;&nbsp;&nbsp; {P2}</p>"""
    return html, seeds


def long12():
    seeds = [("NOM", P1), ("NOM", P2), ("NOM", P3), ("NOM", P4), ("NOM", P5), ("NOM", P6), ("ORG", O1), ("ORG", O2), ("ORG", O3), ("ORG", O4),
             ("ADR", A1), ("ADR", A2), ("ADR", A3), ("ID", "CT-2025-084417"), ("ID", "POL-77-190342"), ("SIRET", "812 345 678 00019"),
             ("TEL", "06 11 22 33 44"), ("TEL", "02 33 44 55 66"), ("MAIL", "o.ranvier@hautbois.example"), ("IBAN", "FR76 3000 6000 0112 3456 7890 189"),
             ("BIC", "AGRIFRPP882")]
    parts = [f"<h2>Contrat-cadre n° CT-2025-084417</h2><p>Entre {O1}, SIRET 812 345 678 00019, {A1}, représentée par {P1}, "
             f"et {O4}, {A2}, représentée par M. {P4}.</p>"]
    for art in range(1, 31):
        extra = {
            4: f"Le responsable du suivi est {P2}, joignable au 06 11 22 33 44.",
            7: f"L'assurance responsabilité est souscrite auprès de {O3}, police n° POL-77-190342.",
            9: f"Le contact comptable est Mme {P3}, courriel o.ranvier@hautbois.example, téléphone 02 33 44 55 66.",
            14: f"Les notifications sont adressées à {P5}, {A3}.",
            18: f"Madame {P1.split()[1]} peut déléguer sa signature à M. {P6}.",
            24: f"Les paiements sont faits à la {O2}, IBAN FR76 3000 6000 0112 3456 7890 189, BIC AGRIFRPP882.",
            30: f"Fait à Lyon. Pour {O1} : {P1}. Pour {O4} : {P4}. Témoin : {P6}.",
        }.get(art, "")
        parts.append(f"<h3>Article {art}</h3><p>{fill(12, art)} {extra} {fill(4, art + 3)}</p>")
    return "".join(parts), seeds


def tableau():
    rows = [(P1, A1, "06 11 22 33 44", "1 250,00"), (P2, A2, "06 55 44 33 22", "980,00"), (P3, A3, "02 33 44 55 66", "2 400,00"),
            (P4, "5 boulevard des Tilleuls, 35000 Rennes", "07 88 77 66 55", "310,50"), (P5, "18 quai Duguay-Trouin, 35400 Saint-Malo", "06 21 43 65 87", "75,00"),
            (P6, "9 chemin du Moulin, 44000 Nantes", "02 40 11 22 33", "1 100,00")]
    seeds = [("NOM", r[0]) for r in rows] + [("ADR", r[1]) for r in rows] + [("TEL", r[2]) for r in rows]
    body = "".join(f"<tr><td>{n}</td><td>{a}</td><td>{t}</td><td>{m} EUR</td></tr>" for n, a, t, m in rows)
    html = (f"<h2>Annexe : liste des bénéficiaires</h2><p>{fill(2)}</p><table border='1' cellpadding='4'><tr><th>Nom</th><th>Adresse</th>"
            f"<th>Téléphone</th><th>Montant</th></tr>{body}</table><p>{fill(2, 4)}</p>")
    return html, seeds


def analyses():
    """Un long tableau de mesures, sans presque rien à masquer : le modèle y boucle, le morceau doit être recoupé."""
    seeds = [("NOM", P1), ("ADR", A1), ("ID", "LAB-2025-330918")]
    rows = "".join(f"<tr><td>Mesure {i} ({'sérum' if i % 2 else 'sang total'})</td><td>{i * 7 % 90},{i % 10}</td><td>g/L</td>"
                   f"<td>{i % 40},0 - {i % 40 + 50},0</td><td>{i * 5 % 90},{i % 7}</td></tr>" for i in range(1, 100))
    html = (f"<h2>Compte rendu n° LAB-2025-330918</h2><p>Mme {P1}, {A1}</p><table border='1' cellpadding='4'><tr><th>Analyse</th>"
            f"<th>Résultat</th><th>Unité</th><th>Références</th><th>Antériorité</th></tr>{rows}</table><p>{fill(4)}</p>")
    return html, seeds


def gabarit():
    """Les mises en page qui coupent les valeurs : lettres espacées, IBAN et nom sur deux lignes, espaces doubles."""
    seeds = [("NOM", "Mathilde Quéméner"), ("NOM", "Anselme Dufresnoy"), ("NOM", "Bérénice Lamotte-Varin"), ("IBAN", "FR76 1740 6000 0198 7654 3210 142"),
             ("ID", "REF-2025-663021"), ("ORG", "Établissements Vauclair Frères"), ("ADR", "42 rue du Faubourg Saint-Honoré, 75008 Paris"), ("TEL", "06 98 76 54 32")]
    html = f"""<p style="letter-spacing:5pt">Mathilde Quéméner</p>
<p>Signataire : Anselme&nbsp;&nbsp;&nbsp;&nbsp;Dufre-<br>snoy, mandataire de la société Établissements<br>Vauclair Frères.</p>
<p>Pour Mme Bérénice<br>Lamotte-Varin, versement sur l'IBAN FR76 1740 6000<br>0198 7654 3210 142 sous la référence REF-2025-<br>663021.</p>
<p>Adresse : 42 rue du Faubourg<br>Saint-Honoré, 75008 Paris. Appeler le 06 98<br>76 54 32 en cas de problème.</p><p>{fill(3)}</p>"""
    return html, seeds


def scanne():
    return "", []  # fabriqué à partir de court() : image seule


def pdf(work, name, html):
    path = os.path.join(work, name + ".html")
    with open(path, "w", encoding="utf-8") as f:  # NOSONAR
        f.write(f"<html><head><meta charset='utf-8'><style>body{{font-family:'Liberation Serif';font-size:11pt}}</style></head><body>{html}</body></html>")
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf:writer_web_pdf_Export", "--outdir", work, path], check=True, capture_output=True)
    return os.path.join(work, name + ".pdf")


def scan_of(work, source_pdf, name):
    """Un « scan » : la page rasterisée puis remise dans un PDF, donc une image sans aucun texte."""
    base = os.path.join(work, name)
    subprocess.run(["pdftoppm", "-r", "100", "-png", "-singlefile", source_pdf, base], check=True)
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", work, base + ".png"], check=True, capture_output=True)
    return base + ".pdf"


def flat(t):
    t = "".join(unicodedata.normalize("NFD", c)[0] for c in t).lower()
    return re.sub(r"[\W_]+", "", t)


GENERIC = {"conseil", "banque", "mutuelle", "assurances", "fiduciaire", "etablissements", "freres", "avenue", "impasse", "chemin",
           "quai", "boulevard", "general", "faubourg"}


def missed(kind, value, out):
    """Les morceaux de la valeur encore lisibles dans la sortie (liste vide : bien masquée)."""
    if kind in ("NOM", "ORG", "ADR"):
        words = [flat(w) for w in re.split(r"[\s,-]+", value) if len(w) >= 4 and flat(w) not in GENERIC]
        text = " " + " ".join(re.split(r"[\W_]+", "".join(unicodedata.normalize("NFD", c)[0] for c in out).lower())) + " "
        return [w for w in words if f" {w} " in text]
    return [value] if flat(value) in flat(out) else []


def main():
    work, passes, only = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1, sys.argv[3:]
    os.makedirs(work, exist_ok=True)
    docs = {"court": court(), "long12": long12(), "tableau": tableau(), "analyses": analyses(), "gabarit": gabarit()}
    paths = {n: pdf(work, n, h) for n, (h, _) in docs.items()}
    paths["scanne"] = scan_of(work, paths["court"], "scanne")
    subprocess.run(["pdfseparate", "-f", "1", "-l", "3", paths["long12"], os.path.join(work, "p%d.pdf")], check=True)
    subprocess.run(["pdfunite", *[os.path.join(work, f"p{i}.pdf") for i in (1, 2, 3)], paths["scanne"], os.path.join(work, "mixte.pdf")], check=True)
    paths["mixte"] = os.path.join(work, "mixte.pdf")
    docs["scanne"] = docs["mixte"] = ("", [])
    for name, path in paths.items():
        if only and name not in only:
            continue
        pages = re.search(r"Pages:\s+(\d+)", subprocess.run(["pdfinfo", path], capture_output=True, text=True).stdout).group(1)
        for run in range(1, passes + 1):
            proc = subprocess.run([sys.executable, "-I", ANONYMISE, path], capture_output=True, text=True)
            seeds = docs[name][1]
            if proc.returncode:
                print(f"{name} ({pages} p.) essai {run} : refus, code {proc.returncode} : {proc.stderr.strip()[:200]}", flush=True)
                continue
            lost = [(k, v, missed(k, v, proc.stdout)) for k, v in seeds]
            lost = [x for x in lost if x[2]]
            by_kind = {}
            for k, _, _ in lost:
                by_kind[k] = by_kind.get(k, 0) + 1
            print(f"{name} ({pages} p.) essai {run} : {len(lost)} oubli(s) sur {len(seeds)}  {by_kind}  " + "; ".join(f"{k}:{v}" for k, v, _ in lost), flush=True)
            with open(os.path.join(work, f"{name}.{run}.txt"), "w", encoding="utf-8") as f:  # NOSONAR
                f.write(proc.stdout)
            print("   avertissements :", json.loads(proc.stderr).get("_avertissements", []), flush=True)


if __name__ == "__main__":
    main()
