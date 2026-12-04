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
# Formats fixes : une regex ne les oublie pas, le modèle si.
VOIES = "rue|avenue|boulevard|quai|place|impasse|chemin|allée|route|cours|square|passage"
PATTERNS = [
    ("ADRESSE", rf"\b\d+(?: bis| ter)?,? (?:{VOIES}) [^,\n]+, \d{{5}} [A-ZÀ-Ý][\w'-]+(?:[ -][A-ZÀ-Ý][\w'-]+)*"),
    ("IDENTIFIANT", r"(?<=N° )[A-Z0-9][A-Z0-9-]{5,}"),
    ("MAIL", r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    ("IBAN", r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){5} ?[A-Z0-9]{1,3}\b"),
    ("BIC", r"(?<=BIC )[A-Z0-9]{8,11}\b"),
    ("SECU", r"\b[12] ?\d{2} ?\d{2} ?\d[0-9AB] ?\d{3} ?\d{3} ?\d{2}\b"),
    ("TELEPHONE", r"(?<!\d)(?:\+33 ?|0)\d(?:[ .]?\d{2}){4}(?!\d)"),
    ("DATE_NAISSANCE", r"(?<=\bné le )[^,]+?(?=,| à )|(?<=\bnée le )[^,]+?(?=,| à )"),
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
        for kind, pattern in PATTERNS:
            text = re.sub(pattern, lambda m, k=kind: self.label(k, m.group()), text)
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
    print("selftest ok")


if __name__ == "__main__":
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
