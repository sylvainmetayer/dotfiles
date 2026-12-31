#!/usr/bin/env python3
"""Anonymise un texte ou un PDF : le modèle local liste les données, Python remplace.

Usage : anonymise.py document.txt|document.pdf > anonyme.txt   (la table de correspondance va sur stderr)
Test  : anonymise.py --selftest
Un PDF est lu par pdftotext (poppler-utils) ; un PDF scanné (page sans texte) est refusé, rien n'est produit.
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import urllib.error
import urllib.request

MODEL = "gemma3:4b-it-qat"
PASSES = 2  # shortcut: la 2e passe (sur le texte déjà masqué) rattrape les oublis du modèle (court : 2 oublis sur 3 essais à 1 passe, 0 à 2) ; une 3e jamais mesurée
CTX = 16384
NUM_PREDICT = 2048  # plafond de la réponse : au-delà (le modèle boucle sur un tableau), le morceau est recoupé
CHUNK = 6000  # caractères par morceau : même à 1 jeton par caractère, invite + réponse tiennent dans CTX
OVERLAP = 600  # une valeur de moins de 600 caractères est entière dans au moins un morceau
MIN_SPLIT = 500  # un morceau plus court dont la réponse reste douteuse fait échouer le document
MIN_PAGE_CHARS = 20  # en dessous, une page est considérée sans texte (scan)
WARNINGS = []  # écrits dans la table (stderr) sous « _avertissements » : stdout reste le texte anonymisé


class Echec(Exception):
    """Rien ne doit sortir : un document à moitié anonymisé est pire qu'aucun."""


class Douteuse(Echec):
    """Réponse du modèle coupée ou illisible : un morceau plus court peut passer."""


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
S = "[ \t\u00a0\u202f.-]"  # séparateurs entre groupes de chiffres, espaces insécables compris
SN = "[ \t\n\u00a0\u202f.-]"  # idem, plus le retour à la ligne : un IBAN coupé par la mise en page
MOIS = "janvier|f[ée]vrier|mars|avril|mai|juin|juillet|ao[ûu]t|septembre|octobre|novembre|d[ée]cembre"
DATE = (rf"\d{{4}}-\d\d-\d\d|\d{{1,2}}(?:er)?[\s/.-]+(?:\d{{1,2}}|{MOIS})[\s/.-]+\d{{2,4}}"
        rf"|(?:(?:{MOIS})\s+)?(?:19|20)\d\d")
VOIES = ("rue|avenue|av|boulevard|blvd|bld|bd|quai|place|impasse|chemin|allées?|route|cours|square|passage"
         "|sentier|ruelle|esplanade|promenade|faubourg|lotissement|résidence|hameau|clos|voie")
MOT = r"[ \u00a0]+(?:(?:Dr|Pr|Ste?|Gal|Mal)\.|[\w'’-]+)"
PATTERNS = [
    ("MAIL", r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    ("IDENTIFIANT", r"(?i)\b(?:n[°º]|numéro)\s*:?\s*((?=[A-Z/-]*\d)[A-Z0-9][A-Z0-9/-]{5,}(?:[ \u00a0]\d{2,})*)"),
    ("IBAN", rf"(?i)\b[A-Z]{{2}}\d{{2}}{SN}?[A-Z0-9]{{4}}(?:{SN}?(?=[A-Z]{{0,3}}\d)[A-Z0-9]{{4}}){{1,6}}"
             rf"(?:{SN}?(?=[A-Z]{{0,2}}\d)[A-Z0-9]{{1,3}})?\b"),
    ("BIC", r"(?i)\b(?:BIC|SWIFT)(?:[^\w\n]{1,4}(?:BIC|SWIFT))?[^\w\n]{1,5}([A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)\b"),
    ("CARTE", rf"\b\d{{4}}(?:{SN}?\d{{4}}){{3}}\b"),
    ("SIRET", rf"\b\d{{3}}(?:{SN}?\d{{3}}){{2}}{SN}?\d{{5}}\b"),
    ("SIREN", rf"(?i)\b(?:SIREN|SIRET|RCS)\b[^\d\n]{{0,30}}(\d{{3}}(?:{SN}?\d{{3}}){{2}})\b"),
    ("SECU", rf"(?i)\b[12]{SN}?\d\d{SN}?\d\d{SN}?\d[0-9AB]{SN}?\d{{3}}{SN}?\d{{3}}(?:{SN}?\d\d)?\b"),
    ("TELEPHONE", rf"(?<!\d)(?!\d\d[.-]\d\d[.-](?:19|20)\d\d)"
                  rf"(?:(?:\+|00{S}?)\d{{1,3}}(?:[ \t\n\u00a0\u202f.()-]{{0,3}}\d){{7,12}}|0(?:{SN}?\d){{9}})(?!\d)"),
    ("DATE_NAISSANCE", rf"(?i)(?:\bné(?:e|\(e\)|[.·]e)?s?(?!\w)|\bnee?\s+le\b|\bnaissance\b)[^\d.;]{{0,60}}?({DATE})\b"),
    ("ADRESSE", rf"(?i)\b\d{{1,4}}(?:[ \u00a0]?(?:bis|ter|quater|[A-D]))?,?[ \u00a0]+(?:{VOIES})\b\.?"
                rf"(?:(?:{MOT}){{1,8}}?(?=[ \u00a0]*(?:[,;:.\n()]|\b\d{{5}}\b|$))|(?:{MOT}){{1,4}})"),
    # fin d'une adresse coupée par la mise en page : « Saint-Honoré, 75008 Paris » en début de ligne
    ("ADRESSE", r"(?m)^[A-ZÀ-Ý][\w'’-]+(?:[ \u00a0][A-ZÀ-Ý][\w'’-]+){0,3}(?=,[ \u00a0]*\d{5}\b)"),
    ("ADRESSE", r"\b\d{5}[ \u00a0]+(?!(?:EUR|Euros?|CHF|USD)\b)[A-ZÀ-Ý][\w'’-]+(?:[ -][A-ZÀ-Ý][\w'’-]+)*"),
]


def fold(text):
    """Minuscules sans accents, même longueur que l'original (é -> e)."""
    return "".join(unicodedata.normalize("NFD", c)[0] for c in text).lower()


SPACES = re.compile(r"[\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]")
INVISIBLE = dict.fromkeys(map(ord, "\u00ad\u200b\u200c\u200d\u2060\ufeff"))  # trait d'union conditionnel, espaces nuls
GLYPHS = {"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl", "\ufb05": "st",
          "\ufb06": "st", "\u2010": "-", "\u2011": "-", "\u2212": "-"}
LETTERS = r"(?<!\S)(?:[^\W_] ){3,}[^\W_](?!\S)"  # « D U P O N T » : lettres espacées par la mise en page


def normalize(text):
    """Ramène les artefacts d'un PDF (ou d'un texte copié) à du texte plain : c'est ce que voient regex et modèle."""
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\f", "\n\n")
    text = SPACES.sub(" ", text.translate(INVISIBLE))
    text = re.sub("[\ufb00-\ufb06\u2010\u2011\u2212]", lambda m: GLYPHS[m.group()], text)
    text = re.sub(r"(?<=\w)-[ \t]*\n[ \t]*(?=[a-zà-ÿ])", "", text)  # « con-\ntrat » ; « Jean-\nPierre » reste
    text = re.sub(LETTERS, lambda m: m.group().replace(" ", ""), text)
    text = re.sub(r"[ \t]*\n[ \t]*", "\n", text)
    return re.sub(r"[ \t]{4,}", "\t", re.sub(r"(?<=\S)[ \t]{1,3}(?=\S)", " ", text))  # grands vides : séparateur de colonnes


def value_regex(value):
    """Une valeur trouvée sous une forme se retrouve sous ses variantes : casse, accents, espaces, retours à la ligne."""
    v = fold(value).strip()
    if re.fullmatch(r"[\w./-]+", v) and sum(c.isdigit() for c in v) >= 2 and len(v) >= 5:  # numéro : « AB-12 34 56 »
        return r"(?<!\w)" + r"[\s./-]*".join(map(re.escape, [c for c in v if c.isalnum()])) + r"(?!\w)"
    return r"(?<!\w)" + r"[\s-]+".join(map(re.escape, re.split(r"[\s-]+", v))) + r"(?!\w)"


# mots à majuscule que le modèle prend pour des noms
COURANTS = set("""madame monsieur mademoiselle mme mlle docteur maitre societe entreprise client cliente salarie salariee
employeur employe employee locataire bailleur proprietaire assure assuree titulaire beneficiaire patient patiente gerant
gerante directeur directrice prestataire vendeur vendeuse acheteur acheteuse preneur emprunteur emprunteuse preteur mandant
mandataire representant representante signataire conjoint conjointe notaire signature article contrat""".split())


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
        pattern = re.compile(value_regex(value))
        spans = [m.span() for m in pattern.finditer(fold(text))]
        for start, end in reversed(spans):
            text = text[:start] + self.label(kind, value) + text[end:]
        return text

    @staticmethod
    def plausible(kind, value):
        """Écarte ce que le modèle invente : étiquettes relues, civilités prises pour des noms."""
        if len(value) < 3 or "[" in value or re.fullmatch(r"[A-Z_]+_\d+", value):
            return False
        # un nom de personne a deux mots à majuscule, ou un seul mot qui n'est pas un mot courant (« Madame », « La société » : non)
        words = value.split()
        return kind != "NOM" or sum(w[0].isupper() for w in words) >= 2 or (
            len(words) == 1 and value[0].isupper() and fold(value).strip(".") not in COURANTS)

    def regex_pass(self, text):
        text = normalize(text)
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
        # un nom de famille seul (« Madame Moreau », « B. LEFEVRE ») : chaque mot après le prénom, et le premier
        # s'il est tout en majuscules (« DUPONT Jean »)
        for item in found:
            if item["type"] == "NOM":
                for rank, word in enumerate(item["valeur"].split()):
                    if len(word) >= 4 and (word[0].isupper() if rank else word.isupper() and fold(word) not in COURANTS):
                        text = self.replace(text, "NOM_FAMILLE", word)
        # « Lamotte-Varin » dont le modèle n'a donné qu'une moitié : l'autre moitié accolée par un trait d'union part aussi
        label = r"(\[NOM(?:_FAMILLE)?_\d+\])"
        return re.sub(rf"(?:[A-ZÀ-Ý][\w'’]*-)?{label}(?:-[A-ZÀ-Ý][\w'’]*)?", r"\1", text)


def chat(text):
    body = {
        "model": MODEL, "stream": False, "format": SCHEMA,
        "options": {"temperature": 0, "num_ctx": CTX, "num_predict": NUM_PREDICT},
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": text}],
    }
    req = urllib.request.Request("http://127.0.0.1:11434/api/chat", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            return json.load(r)
    except (urllib.error.URLError, OSError) as e:
        raise Echec(f"Ollama ne répond pas ({e}) : systemctl --user start ollama") from e


def extract(text):
    """Les données d'un morceau ; réponse douteuse : recoupé en morceaux courts, puis en moitiés, jusqu'à MIN_SPLIT."""
    try:
        return extract_once(text)
    except Douteuse:
        if len(text) <= MIN_SPLIT:
            raise
        # d'un coup à 1800 : sur un tableau le modèle répète encore à 3000, et chaque essai raté coûte 50 s
        # une part fait au plus size + overlap caractères, donc toujours moins que text
        size, overlap = (1800, 300) if len(text) > 3000 else (len(text) // 2 + 100, 100)
        return [item for part in chunks(text, size, overlap) for item in extract(part)]


def extract_once(text):
    """Les données listées pour un morceau ; toute réponse douteuse (coupée, trop pleine, illisible) est une erreur."""
    r = chat(text)
    used = r.get("prompt_eval_count", 0) + r.get("eval_count", 0)
    if r.get("done_reason") != "stop" or used >= CTX - 1024:
        raise Douteuse(f"réponse du modèle coupée ou fenêtre pleine (done_reason={r.get('done_reason')}, {used}/{CTX} jetons)")
    try:
        return json.loads(r["message"]["content"])["donnees"]
    except (KeyError, TypeError, ValueError) as e:
        raise Douteuse(f"réponse du modèle illisible : {e}") from e


def chunks(text, size=CHUNK, overlap=OVERLAP):
    """Morceaux de ~size caractères coupés aux lignes, chacun repartant des dernières lignes du précédent."""
    lines = []
    for line in text.split("\n"):
        while len(line) > size:  # ligne géante (texte sans retour à la ligne) : coupée sur un espace
            cut = line.rfind(" ", 0, size) + 1 or size
            lines.append(line[:cut])
            line = line[cut - overlap:] if cut > 2 * overlap else line[cut:]  # la pièce suivante reprend la fin de celle-ci
        lines.append(line)
    out, cur, length = [], [], 0
    for line in lines:
        if cur and length + len(line) + 1 > size:
            out.append("\n".join(cur))
            keep, length = [], 0
            for old in reversed(cur):
                if length + len(old) + 1 > overlap:
                    break
                keep.insert(0, old)
                length += len(old) + 1
            cur = keep
        cur.append(line)
        length += len(line) + 1
    out.append("\n".join(cur))
    return out


def run_tool(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=True).stdout
    except FileNotFoundError as e:
        raise Echec(f"{cmd[0]} introuvable : dnf install poppler-utils (rôle ollama)") from e
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        raise Echec(f"{cmd[0]} a échoué sur le PDF (protégé par mot de passe ?) : {getattr(e, 'stderr', '')}".strip()) from e


def read_pdf(source):
    """Copie le PDF sous un nom sûr (un fichier « -x » ne peut pas passer pour une option des outils poppler)."""
    with tempfile.TemporaryDirectory() as d:  # dossier 0700, supprimé à la sortie
        shutil.copyfile(source, f"{d}/doc.pdf")
        return read_pdf_text(f"{d}/doc.pdf")


def read_pdf_text(path):
    """Le texte d'un PDF, page par page ; une page sans texte (scan) fait échouer, les restes non lus sont signalés."""
    info = run_tool("pdfinfo", path)
    pages = int(re.search(r"^Pages:\s+(\d+)", info, re.M).group(1))
    texts = run_tool("pdftotext", "-layout", "-enc", "UTF-8", path, "-").split("\f")[:-1]
    if len(texts) != pages:
        raise Echec(f"pdftotext a rendu {len(texts)} pages sur {pages}")
    empty = [n for n, t in enumerate(texts, 1) if sum(c.isalnum() for c in t) < MIN_PAGE_CHARS]
    if empty:
        raise Echec("pages sans texte (PDF scanné ? l'OCR n'est pas installé) : " + ", ".join(map(str, empty))
                    + ". Rien n'a été produit : un document partiel ressemblerait à un document complet.")
    if re.search(r"^Form:\s+(AcroForm|XFA)", info, re.M):
        WARNINGS.append("le PDF contient un formulaire : seuls les champs dont l'apparence est dessinée sont lus, relire l'original")
    if re.search(r"[1-9]\d* embedded files?", run_tool("pdfdetach", "-list", path)):
        WARNINGS.append("le PDF contient des pièces jointes : elles ne sont pas lues ni envoyées")
    big = {int(m.group(1)) for m in re.finditer(r"^\s*(\d+)\s+\d+\s+(?:image|stencil)\s+(\d+)\s+(\d+)", run_tool("pdfimages", "-list", path), re.M)
           if max(int(m.group(2)), int(m.group(3))) >= 400 and min(int(m.group(2)), int(m.group(3))) >= 60}  # bandeau large compris
    if big:
        WARNINGS.append("grande image dont le texte éventuel n'est pas lu, sur les pages : " + ", ".join(map(str, sorted(big))))
    return "\n\n".join(texts)


def read_document(path):
    # NOSONAR (S8707) : outil en ligne de commande, il lit le fichier que son utilisateur lui désigne
    with open(path, "rb") as f:  # NOSONAR
        head = f.read(1024)
        if b"%PDF-" in head:
            return read_pdf(path)
        try:
            return (head + f.read()).decode("utf-8")
        except UnicodeDecodeError as e:
            raise Echec(f"ni un PDF ni du texte UTF-8 : {e}") from e


def anonymise(text, extractor=extract):
    """(texte anonymisé, table). Les morceaux se chevauchent ; un seul en échec fait échouer le document."""
    a = Anonymiser()
    result = a.regex_pass(text)
    for _ in range(PASSES):
        found = [item for part in chunks(result) for item in extractor(part)]
        result = a.model_pass(result, found)
    flat = lambda t: re.sub(r"[\W_]+", "", fold(t))
    outflat = flat(result)
    for label, value in a.labels.values():
        if len(flat(value)) >= 6 and flat(value) in outflat:
            WARNINGS.append(f"une forme de {label} est peut-être restée dans le texte (relire)")
    table = dict(a.labels.values())
    if WARNINGS:
        table["_avertissements"] = WARNINGS
        # la table part dans un fichier que personne n'ouvre : le texte lui-même le dit, sans rien révéler
        result = f"[ANONYMISE : {len(WARNINGS)} avertissement(s) dans la table, à lire AVANT d'envoyer ce texte]\n\n{result}"
    return result, table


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
    for text, name in (("Mme Moreau signe.", "Moreau"), ("DUPONT Jean, puis M. Dupont.", "DUPONT Jean"),
                       ("Paul Maitre, locataire. Mme Maitre paiera.", "Paul Maitre")):
        alone = Anonymiser().model_pass(text, [{"type": "NOM", "valeur": name}])
        assert not re.search("oreau|upont|aitre", alone), alone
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
        ("Adresse : 42 rue du Faubourg\nSaint-Honoré, 75008 Paris.", ["Faubourg", "Honoré", "75008"]),
        ("Appeler le 06 98\n76 54 32 ici", ["98", "76 54"]),
        ("Appeler le +33 6 11 22\n33 44 ici", ["11 22", "33 44"]), ("Sécu 1 85 05 78 006 084\n36", ["006", "36"]),
        ("Carte 4970 1012\n3456 7890", ["3456"]), ("SIRET 812 345 678\n00019", ["00019"]),
    ):
        out = Anonymiser().regex_pass(text)
        for leak in leaks:
            assert leak not in out, (leak, out)
    for kept in ("38,40 euros", "le 01.02.2024 10 h", "le 14 juin 2024", "12000 EUR", "12000 euros par an",
                 "il ne reste que 3 mois en 2024", "article 12.3.4", "du 01/01/2024 au 31/12/2024"):
        assert Anonymiser().regex_pass(kept) == kept, (kept, Anonymiser().regex_pass(kept))
    selftest_layout()
    selftest_chunks()
    selftest_pdf()
    print("selftest ok")


def selftest_layout():
    """Les coupures et espaces qu'une mise en page de PDF met dans une valeur."""
    for raw, want in (("ﬁn du con\u00adtrat, o\ufb03ce", "fin du contrat, office"), ("Mont-\nmorency", "Montmorency"),
                      ("Jean-\nPierre", "Jean-\nPierre"), ("M. D U P O N T Jean", "M. DUPONT Jean"),
                      ("a  b\u00a0c\u202fd", "a b c d"), ("a       b", "a\tb"), ("1 2 3", "1 2 3")):
        assert normalize(raw) == want, (raw, normalize(raw))
    a = Anonymiser()
    out = a.regex_pass("IBAN FR76 3000 4000\n0312 3456 7890\n143 ouvert, et FR76\t3000\u00a04000 0312 3456 7890 143")
    assert not re.search(r"FR76|3000|0312|143", out), out
    for form in ("Claire Lefèvre", "CLAIRE  LEFEVRE", "Claire\nLefèvre", "claire-lefèvre", "Claire\u00a0Lefèvre"):
        assert Anonymiser().replace(normalize(form), "NOM", "Claire Lefèvre") == "[NOM_1]", form
    for form in ("AB-123456", "AB 123456", "AB123456", "ab-\n123456", "AB-123 456"):
        assert Anonymiser().replace(normalize(form), "IDENTIFIANT", "AB-123456") == "[IDENTIFIANT_1]", form
    assert Anonymiser().replace("Lefèvres", "NOM", "Lefèvre") == "Lefèvres"  # mot entier seulement
    out = Anonymiser().model_pass("Jean\nDupont signe.", [{"type": "NOM", "valeur": "Jean Dupont"}])
    assert out == "[NOM_1] signe.", out
    out = Anonymiser().model_pass("Mme Bérénice Lamotte-Varin et Anne-Claire Martin", [{"type": "NOM", "valeur": "Bérénice Lamotte"}])
    assert "Varin" not in out and "Lamotte" not in out, out


def selftest_chunks():
    text = "\n".join(f"ligne {i} " + "x" * (i * 7 % 90) for i in range(900)) + "\n" + "mot " * 5000  # + une ligne géante
    parts = chunks(text, 3000, 300)
    assert all(len(c) <= 3300 for c in parts) and len(parts) > 10, [len(c) for c in parts]
    assert all(line in "".join(parts) for line in text.split("\n")[:900])  # aucune ligne perdue
    assert "".join(parts).count("mot ") >= 5000
    for i in range(0, len(text) - 250, 97):  # une valeur de 250 caractères, où qu'elle tombe, est entière quelque part
        value = text[i:i + 250]
        if "\n" in value and "mot " not in value:
            assert any(value in c for c in parts), i
    assert chunks("court") == ["court"]
    giant = "a" * 5988 + " Jean Dupont signe " + "mot " * 1500  # ligne sans retour : une valeur à la coupure reste entière
    assert any("Jean Dupont" in c for c in chunks(giant)), [len(c) for c in chunks(giant)]
    ok = {"message": {"content": '{"donnees": [{"type": "NOM", "valeur": "Jean Dupont"}]}'},
          "done_reason": "stop", "prompt_eval_count": 3000, "eval_count": 50}
    global chat
    saved = chat
    try:
        for bad in ({**ok, "done_reason": "length"}, {**ok, "prompt_eval_count": CTX}, {**ok, "eval_count": 2000, "prompt_eval_count": 14500},
                    {**ok, "message": {"content": '{"donnees": [{"type": "NOM", "val'}}, {**ok, "message": {}}):
            chat = lambda t, r=bad: r
            try:
                extract("x")
            except Echec:
                continue
            raise AssertionError(bad)
        chat = lambda t: ok
        assert extract("x")[0]["valeur"] == "Jean Dupont"
        # le modèle boucle au-delà de 2000 caractères : le morceau est recoupé, chaque nom est vu dans une des moitiés
        names = [f"Nom{i:03d}" for i in range(200)]
        table, seen = "\n".join(f"{n} 12 rue des Lilas" for n in names), []
        chat = lambda t: {**ok, "done_reason": "length"} if len(t) > 2000 else (seen.append(t), ok)[1]
        assert extract(table) and all(any(n in t for t in seen) for n in names), len(seen)
        tries = []

        def down(part):
            tries.append(part)
            raise Echec("Ollama ne répond pas")

        chat = down
        try:
            extract(table)
        except Echec:
            assert len(tries) == 1, tries  # Ollama arrêté : pas de nouvel essai
        else:
            raise AssertionError("Ollama arrêté n'a pas fait échouer le morceau")
    finally:
        chat = saved
    # un morceau en échec fait échouer tout le document, sans rien produire
    calls = []

    def flaky(part):
        calls.append(part)
        if len(calls) == 3:
            raise Echec("coupé")
        return [{"type": "NOM", "valeur": "Jean Dupont"}]

    long_text = "\n".join(f"Jean Dupont signe la page {i}. " + "texte " * 40 for i in range(200))
    try:
        anonymise(long_text, flaky)
    except Echec:
        pass
    else:
        raise AssertionError("un morceau en échec n'a pas fait échouer le document")
    # la valeur trouvée dans un seul morceau est remplacée dans tout le document
    found = [[{"type": "NOM", "valeur": "Jean Dupont"}]] + [[]] * 100
    out, table = anonymise(long_text, lambda part: found.pop(0))
    assert "Dupont" not in out and out.count("[NOM_1]") == 200 and table["[NOM_1]"] == "Jean Dupont", (out[:80], table)
    WARNINGS.append("essai")
    try:
        assert anonymise("texte", lambda part: [])[0].startswith("[ANONYMISE : 1 avertissement")
    finally:
        WARNINGS.clear()


def _mini_pdf(pages):
    """PDF minimal sans dépendance : une page = liste de lignes (liste vide : page sans texte, comme un scan)."""
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", None, b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>"]
    for lines in pages:
        body = "BT /F1 11 Tf 14 TL 40 780 Td " + "".join(
            "(" + line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") Tj T* " for line in lines) + "ET"
        n = len(objs) + 1
        objs += [f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 3 0 R>>>>/Contents {n + 1} 0 R>>".encode(),
                 f"<</Length {len(body)}>>\nstream\n{body}\nendstream".encode("latin-1")]
    objs[1] = f"<</Type/Pages/Count {len(pages)}/Kids[{' '.join(f'{4 + 2 * i} 0 R' for i in range(len(pages)))}]>>".encode()
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offsets)
    return out + xref.encode() + f"trailer\n<</Size {len(objs) + 1}/Root 1 0 R>>\nstartxref\n{len(out)}\n%%EOF\n".encode()


def selftest_pdf():
    page = ["Contrat n° AB-123456 entre Mme Claire Lef\xe8vre et la soci\xe9t\xe9 Orion Conseil, " + "bla " * 10]
    with tempfile.TemporaryDirectory() as d:
        def write(name, data):
            with open(f"{d}/{name}", "wb") as f:  # NOSONAR
                f.write(data)
            return f"{d}/{name}"
        text = read_document(write("a.pdf", _mini_pdf([page, ["Page deux : Jean Dupont signe ici, bonne fin."]])))
        assert not WARNINGS, WARNINGS  # ni formulaire, ni pièce jointe, ni image
        assert "Claire Lefèvre" in text and "Jean Dupont" in text and "AB-123456" in text, text
        scanned = write("b.pdf", _mini_pdf([page, [], page, []]))
        try:
            read_document(scanned)
        except Echec as e:
            assert "2, 4" in str(e), e
        else:
            raise AssertionError("un PDF dont des pages n'ont pas de texte est passé")
        assert read_document(write("c.txt", "Texte é simple".encode())) == "Texte é simple"
        try:
            read_document(write("d.bin", b"\xff\xfe\x00binaire"))
        except Echec:
            pass
        else:
            raise AssertionError("un binaire est passé pour du texte")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage : anonymise document.txt|document.pdf > anonyme.txt 2> table.json  (ou --selftest)")
    if sys.argv[1] == "--selftest":
        sys.exit(selftest())
    try:
        out, table = anonymise(read_document(sys.argv[1]))
    except Echec as e:
        sys.exit(f"anonymise : {e}")
    json.dump(table, sys.stderr, ensure_ascii=False, indent=1)
    sys.stdout.write(out)
