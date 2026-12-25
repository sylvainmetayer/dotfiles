#!/usr/bin/env python3
"""Anonymise un texte : le modèle local liste les données, Python remplace.

Usage : anonymise.py document.txt > anonyme.txt   (la table de correspondance va sur stderr)
Test  : anonymise.py --selftest
"""
import json
import re
import sys
import unicodedata
import urllib.request

MODEL = "gemma3:4b-it-qat"
PASSES = 1  # shortcut: une 2e passe n'a rien rattrapé sur le contrat de test, à remonter si un vrai document fuit
TYPES = ["NOM", "ADRESSE", "ORGANISME", "IDENTIFIANT"]
SYSTEM = (
    "Tu extrais les données personnelles d'un document français. Recopie chaque valeur "
    "EXACTEMENT comme elle est écrite dans le texte. Types : NOM (toute personne citée, "
    "prénom et nom, sans civilité, y compris les représentants et les signataires), "
    "ADRESSE (numéro, voie, code postal, ville), ORGANISME (société, banque, cabinet), "
    "IDENTIFIANT (numéro de contrat, RCS, SIRET). Ignore ce qui est déjà entre crochets. "
    "N'extrais ni les montants, ni les durées, ni les dates."
)
SCHEMA = {
    "type": "object",
    "properties": {"donnees": {"type": "array", "items": {
        "type": "object",
        "properties": {"type": {"type": "string", "enum": TYPES}, "valeur": {"type": "string"}},
        "required": ["type", "valeur"],
    }}},
    "required": ["donnees"],
}
# Formats fixes : une regex ne les oublie pas, le modèle si. Un motif avec un groupe ne masque que
# ce groupe. Dans le doute on masque trop : une fuite coûte plus cher qu'un mot perdu.
# shortcut: ville en minuscules, code postal étranger et boîte postale restent au modèle.
S = "[ \u00a0\u202f.-]"  # séparateurs entre groupes de chiffres, espaces insécables compris
MOIS = "janvier|f[ée]vrier|mars|avril|mai|juin|juillet|ao[ûu]t|septembre|octobre|novembre|d[ée]cembre"
DATE = (rf"\d{{4}}-\d\d-\d\d|\d{{1,2}}(?:er)?[\s/.-]+(?:\d{{1,2}}|{MOIS})[\s/.-]+\d{{2,4}}"
        rf"|(?:(?:{MOIS})\s+)?(?:19|20)\d\d")
VOIES = ("rue|avenue|av|boulevard|blvd|bld|bd|quai|place|impasse|chemin|allées?|route|cours|square|passage"
         "|sentier|ruelle|esplanade|promenade|faubourg|lotissement|résidence|hameau|clos|voie")
MOT = r"[ \u00a0]+(?:(?:Dr|Pr|Ste?|Gal|Mal)\.|[\w'’-]+)"
PATTERNS = [
    ("MAIL", r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    ("IDENTIFIANT", r"(?i)\b(?:n[°º]|numéro)\s*:?\s*((?=[A-Z/-]*\d)[A-Z0-9][A-Z0-9/-]{5,}(?:[ \u00a0]\d{2,})*)"),
    ("IBAN", rf"(?i)\b[A-Z]{{2}}\d{{2}}{S}?[A-Z0-9]{{4}}(?:{S}?(?=[A-Z]{{0,3}}\d)[A-Z0-9]{{4}}){{1,6}}"
             rf"(?:{S}?(?=[A-Z]{{0,2}}\d)[A-Z0-9]{{1,3}})?\b"),
    ("BIC", r"(?i)\b(?:BIC|SWIFT)(?:[^\w\n]{1,4}(?:BIC|SWIFT))?[^\w\n]{1,5}([A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)\b"),
    ("CARTE", rf"\b\d{{4}}(?:{S}?\d{{4}}){{3}}\b"),
    ("SIRET", rf"\b\d{{3}}(?:{S}?\d{{3}}){{2}}{S}?\d{{5}}\b"),
    ("SIREN", rf"(?i)\b(?:SIREN|SIRET|RCS)\b[^\d\n]{{0,30}}(\d{{3}}(?:{S}?\d{{3}}){{2}})\b"),
    ("SECU", rf"(?i)\b[12]{S}?\d\d{S}?\d\d{S}?\d[0-9AB]{S}?\d{{3}}{S}?\d{{3}}(?:{S}?\d\d)?\b"),
    ("TELEPHONE", rf"(?<!\d)(?!\d\d[.-]\d\d[.-](?:19|20)\d\d)"
                  rf"(?:(?:\+|00{S}?)\d{{1,3}}(?:[ \u00a0\u202f.()-]{{0,3}}\d){{7,12}}|0(?:{S}?\d){{9}})(?!\d)"),
    ("DATE_NAISSANCE", rf"(?i)(?:\bné(?:e|\(e\)|[.·]e)?s?(?!\w)|\bnee?\s+le\b|\bnaissance\b)[^\d.;]{{0,60}}?({DATE})\b"),
    ("ADRESSE", rf"(?i)\b\d{{1,4}}(?:[ \u00a0]?(?:bis|ter|quater|[A-D]))?,?[ \u00a0]+(?:{VOIES})\b\.?"
                rf"(?:(?:{MOT}){{1,8}}?(?=[ \u00a0]*(?:[,;:.\n()]|\b\d{{5}}\b|$))|(?:{MOT}){{1,4}})"),
    ("ADRESSE", r"\b\d{5}[ \u00a0]+(?!(?:EUR|Euros?|CHF|USD)\b)[A-ZÀ-Ý][\w'’-]+(?:[ -][A-ZÀ-Ý][\w'’-]+)*"),
]


def fold(text):
    """Minuscules sans accents, même longueur que l'original (é -> e)."""
    return "".join(unicodedata.normalize("NFD", c)[0] for c in text).lower()


class Anonymiser:
    def __init__(self):
        self.labels, self.counters = {}, {}

    def label(self, kind, value):
        key = fold(value)
        if key not in self.labels:
            self.counters[kind] = self.counters.get(kind, 0) + 1
            self.labels[key] = (f"[{kind}_{self.counters[kind]}]", value)
        return self.labels[key][0]

    def replace(self, text, kind, value):
        """Remplace toutes les formes de value (casse et accents ignorés), mot entier."""
        pattern = re.compile(r"(?<!\w)" + re.escape(fold(value)) + r"(?!\w)")
        spans = [m.span() for m in pattern.finditer(fold(text))]
        for start, end in reversed(spans):
            text = text[:start] + self.label(kind, value) + text[end:]
        return text

    @staticmethod
    def plausible(kind, value):
        """Écarte ce que le modèle invente : étiquettes relues, civilités prises pour des noms."""
        if len(value) < 3 or "[" in value or re.fullmatch(r"[A-Z_]+_\d+", value):
            return False
        # un nom de personne a au moins deux mots à majuscule (« Madame », « La société » : non)
        return kind != "NOM" or sum(w[0].isupper() for w in value.split()) >= 2

    def regex_pass(self, text):
        text = unicodedata.normalize("NFC", text)  # « é » en deux caractères dans certains PDF
        for kind, pattern in PATTERNS:
            def mask(m, k=kind):
                value = m.group(m.lastindex or 0)
                return m.group().replace(value, self.label(k, value))
            text = re.sub(pattern, mask, text)
        return text

    def model_pass(self, text, found):
        found = [i for i in found if self.plausible(i["type"], i["valeur"].strip())]
        # les plus longues d'abord : « Claire Lefèvre » avant « Lefèvre »
        for item in sorted(found, key=lambda i: -len(i["valeur"])):
            text = self.replace(text, item["type"], item["valeur"].strip())
        # un nom de famille seul (« Madame Moreau », « B. LEFEVRE ») : chaque mot du nom après le prénom
        for item in found:
            if item["type"] == "NOM":
                for word in item["valeur"].split()[1:]:
                    if len(word) >= 4 and word[0].isupper():
                        text = self.replace(text, "NOM_FAMILLE", word)
        return text


def extract(text):
    body = {
        "model": MODEL, "stream": False, "format": SCHEMA,
        "options": {"temperature": 0, "num_ctx": 16384},
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": text}],
    }
    req = urllib.request.Request("http://127.0.0.1:11434/api/chat", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(json.load(r)["message"]["content"])["donnees"]


def selftest():
    a = Anonymiser()
    text = ("Mme Claire Lefèvre épouse Moreau, née le 12 novembre 1975 à Rennes, tél. 06 39 98 77 30, "
            "c.moreau@exemple.fr. Compte de M. B. LEFEVRE, IBAN FR76 3000 4000 0312 3456 7890 143. "
            "Madame Moreau paie 38,40 euros le 14 juin 2024.")
    out = a.model_pass(a.regex_pass(text), [{"type": "NOM", "valeur": "Claire Lefèvre épouse Moreau"}])
    for leak in ("Lefèvre", "LEFEVRE", "Moreau", "1975", "06 39", "FR76", "exemple"):
        assert leak not in out, (leak, out)
    noise = [{"type": "NOM", "valeur": v} for v in ("Madame", "La société", "Lu et approuvé", "TELEPHONE_1")]
    assert a.model_pass("Madame X, la société Y, lu et approuvé", noise) == "Madame X, la société Y, lu et approuvé"
    assert "quai" not in a.regex_pass("situé 8 quai Duguay-Trouin, 35400 Saint-Malo, sauf")
    for kept in ("38,40 euros", "14 juin 2024", "Rennes"):
        assert kept in out, (kept, out)
    # données inventées : (texte, morceaux qui ne doivent pas rester)
    for text, leaks in (
        ("Tél. 06-39-98-77-30.", ["39", "77"]), ("Tél. +33(0)6 39 98 77 30", ["39", "77"]),
        ("Tél. +33 6.39.98.77.30", ["39"]), ("Tél. 0639 98 77 30 ou 0 639 987 730", ["98", "987"]),
        ("Tél. 06\u00a039\u00a098\u00a077\u00a030", ["39", "77"]), ("Tél. +32 470 12 34 56", ["470", "56"]),
        ("iban fr76 3000 4000 0312 3456 7890 143", ["76", "3000", "143"]),
        ("BE68 5390 0754 7034 sera débité", ["BE68", "7034"]), ("NL91 ABNA 0417 1643 00", ["NL91", "1643", "00"]),
        ("DE89 3704 0044 0532 0130 00", ["DE89", "0044", "0130"]), ("BIC : AGRIFRPP882", ["AGRI"]),
        ("Code BIC/SWIFT: AGRIFRPP", ["AGRI"]), ("Carte 4970 1012 3456 7890", ["4970", "7890"]),
        ("SIRET 732 829 320 00074", ["732", "00074"]), ("RCS Rennes B 732 829 320", ["732", "320"]),
        ("1 75 11 35 238 001 42", ["75", "238", "42"]), ("Contrat n° AB-123456", ["123456"]),
        ("né(e) le 12/11/1975", ["1975"]), ("Né le 12/11/1975 à Rennes", ["1975"]), ("NÉE LE 12.11.1975", ["1975"]),
        ("née le 12 novembre 1975.", ["novembre", "1975"]), ("Date de naissance : 1975-11-12", ["1975"]),
        ("née à Rennes le 1er août 1975", ["1975"]), ("ne\u0301e le 12 mai 1975", ["1975"]),
        ("8 rue de la Paix\n35000 Rennes", ["Paix", "35000", "Rennes"]), ("12 bis, av. du Dr. Martin", ["Martin"]),
        ("habite 8 rue des lilas depuis toujours", ["lilas"]),
    ):
        out = Anonymiser().regex_pass(text)
        for leak in leaks:
            assert leak not in out, (leak, out)
    for kept in ("38,40 euros", "le 01.02.2024 10 h", "le 14 juin 2024", "12000 EUR", "12000 euros par an",
                 "il ne reste que 3 mois en 2024", "article 12.3.4", "du 01/01/2024 au 31/12/2024"):
        assert Anonymiser().regex_pass(kept) == kept, (kept, Anonymiser().regex_pass(kept))
    print("selftest ok")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage : anonymise document.txt > anonyme.txt 2> table.json  (ou --selftest)")
    if sys.argv[1] == "--selftest":
        sys.exit(selftest())
    anonymiser = Anonymiser()
    # NOSONAR (S8707) : outil en ligne de commande, il lit le fichier que son utilisateur lui désigne
    result = anonymiser.regex_pass(open(sys.argv[1], encoding="utf-8").read())  # NOSONAR
    for _ in range(PASSES):
        result = anonymiser.model_pass(result, extract(result))
    json.dump(dict(anonymiser.labels.values()), sys.stderr,
              ensure_ascii=False, indent=1)
    sys.stdout.write(result)
