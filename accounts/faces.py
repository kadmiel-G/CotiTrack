"""
Visages personnalisés : une personne compose le sien, pièce par pièce.

User.portrait contient soit rien (initiales), soit un modèle (« foulard »), soit
un visage composé : « v » suivi d'un caractère par rubrique de FIELDS, qui donne
le rang de l'option choisie. Ces rangs sont enregistrés en base : on peut ajouter
une option à la fin d'une liste, jamais en retirer ni changer l'ordre.

Les pièces sont dessinées dans static/img/visage.svg.
"""

import re
from collections import namedtuple

from django.core.exceptions import ValidationError

Field = namedtuple("Field", "name label options is_color")

SKINS = [
    ("#4f2d1b", "Ébène"), ("#5f3722", "Cacao"), ("#7a4529", "Acajou"), ("#8c5735", "Noisette"),
    ("#9a6040", "Caramel"), ("#b97f58", "Miel"), ("#d3a27c", "Sable"), ("#ecc7a7", "Clair"),
]
HAIR_COLORS = [
    ("#1d1210", "Noir"), ("#4a2a18", "Brun"), ("#a04e1f", "Cuivre"), ("#d9a441", "Blond"),
    ("#8f929e", "Gris"), ("#e4e4ea", "Blanc"), ("#a3124a", "Bissap"),
]
FABRICS = [
    ("#f5b82e", "Or"), ("#a3124a", "Bissap"), ("#12977a", "Vert"), ("#0057e6", "Bleu"),
    ("#ff7a59", "Corail"), ("#021342", "Marine"), ("#7a4fd0", "Violet"), ("#f4f1ea", "Blanc"),
    ("#1f2430", "Noir"),
]
BACKGROUNDS = [
    ("#ffe3d8", "Pêche"), ("#fff0c7", "Jaune"), ("#dfeaff", "Bleu"), ("#fbe1ea", "Rose"),
    ("#d6efe1", "Vert"), ("#e8dfff", "Lilas"),
]


def _styles(*options):
    return [tuple(option.split("|")) for option in options]


FIELDS = [
    Field("peau", "Teint", SKINS, True),
    Field("coiffe", "Coiffure", _styles(
        "tresses|Tresses", "afro|Afro", "chignon|Chignon", "carre|Carré", "long|Longs", "locks|Locks",
        "court|Courts", "ras|Ras", "carree|Coupe haute", "chauve|Sans cheveux",
        "foulard|Foulard", "voile|Voile", "kufi|Bonnet", "casquette|Casquette",
    ), False),
    Field("cheveux", "Couleur des cheveux", HAIR_COLORS, True),
    Field("tissu", "Couleur du tissu", FABRICS, True),
    Field("expression", "Expression", _styles(
        "sourire|Sourire", "rire|Rire", "doux|Calme", "clin|Clin d'œil",
    ), False),
    Field("barbe", "Barbe", _styles("sans|Sans", "barbe|Barbe", "moustache|Moustache", "bouc|Bouc"), False),
    Field("lunettes", "Lunettes", _styles(
        "sans|Sans", "rondes|Rondes", "carrees|Carrées", "soleil|Soleil",
    ), False),
    Field("bijoux", "Boucles d'oreilles", _styles("sans|Sans", "anneaux|Anneaux", "perles|Perles"), False),
    Field("tenue", "Tenue", _styles("simple|Simple", "veste|Veste", "boubou|Boubou", "pagne|Pagne"), False),
    Field("habit", "Couleur de la tenue", FABRICS, True),
    Field("fond", "Fond", BACKGROUNDS, True),
]
FABRIC_STYLES = ["foulard", "voile", "kufi", "casquette"]
_BACKS = ["tresses", "afro", "chignon", "carre", "long", "locks"]
_HAIR_FRONTS = [*_BACKS, "court", "ras", "carree"]

# Pièces, de l'arrière vers l'avant : (dessin, rubrique qui donne la couleur, conditions).
# static/js/visage.js applique la même liste à l'aperçu.
LAYERS = [
    ("fond", "fond", {}),
    *((f"dos-{style}", "cheveux", {"coiffe": [style]}) for style in _BACKS),
    ("dos-voile", "tissu", {"coiffe": ["voile"]}),
    ("buste", "habit", {}),
    ("cou", "peau", {}),
    *((style, None, {"tenue": [style]}) for style in ("veste", "boubou", "pagne")),
    ("tete", "peau", {}),
    *((style, "cheveux", {"barbe": [style]}) for style in ("barbe", "moustache", "bouc")),
    *((style, "cheveux", {"coiffe": [style]}) for style in _HAIR_FRONTS),
    *((style, "tissu", {"coiffe": [style]}) for style in FABRIC_STYLES),
    # Un voile couvre les oreilles : pas de boucles par-dessus.
    *((style, None, {
        "bijoux": [style], "coiffe": [value for value, _ in FIELDS[1].options if value != "voile"],
    }) for style in ("anneaux", "perles")),
    ("yeux", None, {"expression": ["sourire", "doux"]}),
    ("yeux-rieurs", None, {"expression": ["rire"]}),
    ("yeux-clin", None, {"expression": ["clin"]}),
    *((f"lunettes-{style}", None, {"lunettes": [style]}) for style in ("rondes", "carrees", "soleil")),
    ("nez", None, {}),
    ("sourire", None, {"expression": ["sourire", "clin"]}),
    ("rire", None, {"expression": ["rire"]}),
    ("doux", None, {"expression": ["doux"]}),
]

_CODE = re.compile(r"v[0-9a-z]{%d}" % len(FIELDS))
_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


def encode(parts):
    """{"peau": "#4f2d1b", …} → « v0… ». Une rubrique absente prend la première option."""
    code = "v"
    for field in FIELDS:
        values = [value for value, _ in field.options]
        chosen = parts.get(field.name, values[0])
        if chosen not in values:
            raise ValidationError("Choisis un des visages proposés.")
        code += _DIGITS[values.index(chosen)]
    return code


def decode(code):
    """« v0… » → {"peau": "#4f2d1b", …}, ou None si ce n'est pas un visage composé valide."""
    if not _CODE.fullmatch(code or ""):
        return None
    parts = {}
    for field, digit in zip(FIELDS, code[1:]):
        rank = _DIGITS.index(digit)
        if rank >= len(field.options):
            return None
        parts[field.name] = field.options[rank][0]
    return parts


def layers(parts):
    """Les pièces à dessiner, dans l'ordre : (dessin, couleur ou chaîne vide)."""
    return [
        (symbol, parts[color] if color else "")
        for symbol, color, conditions in LAYERS
        if all(parts[name] in values for name, values in conditions.items())
    ]


# Les huit modèles, en pièces : le point de départ de la personnalisation.
_COMMON = {"expression": "sourire", "barbe": "sans", "lunettes": "sans", "bijoux": "sans", "tenue": "simple"}
PRESETS = {
    "foulard": {**_COMMON, "peau": "#7a4529", "coiffe": "foulard", "tissu": "#f5b82e", "bijoux": "anneaux",
                "habit": "#a3124a", "fond": "#ffe3d8"},
    "voile": {**_COMMON, "peau": "#9a6040", "coiffe": "voile", "tissu": "#12977a", "habit": "#12977a",
              "fond": "#fff0c7"},
    "tresses": {**_COMMON, "peau": "#5f3722", "coiffe": "tresses", "habit": "#f5b82e", "fond": "#dfeaff"},
    "afro": {**_COMMON, "peau": "#7a4529", "coiffe": "chignon", "bijoux": "perles", "habit": "#0057e6",
             "fond": "#fbe1ea"},
    "carre": {**_COMMON, "peau": "#8c5735", "coiffe": "carre", "tenue": "veste", "habit": "#021342",
              "fond": "#ffe3d8"},
    "barbe": {**_COMMON, "peau": "#5f3722", "coiffe": "court", "barbe": "barbe", "tenue": "veste",
              "habit": "#021342", "fond": "#d6efe1"},
    "lunettes": {**_COMMON, "peau": "#7a4529", "coiffe": "carree", "lunettes": "rondes", "habit": "#ff7a59",
                 "fond": "#fbe1ea"},
    "kufi": {**_COMMON, "peau": "#4f2d1b", "coiffe": "kufi", "tissu": "#12977a", "habit": "#12977a",
             "fond": "#dfeaff"},
}


def validate_portrait(value):
    if value and value not in PRESETS and decode(value) is None:
        raise ValidationError("Choisis un des visages proposés.")


def parts_of(portrait):
    """De quoi remplir l'éditeur, que la personne ait un modèle ou un visage composé."""
    start = decode(portrait) or PRESETS.get(portrait) or PRESETS["tresses"]
    return decode(encode(start))


# --- Page de l'éditeur ---

GROUPS = [
    ("visage", "Visage", ["peau", "expression"]),
    ("cheveux", "Coiffure", ["coiffe", "tissu", "cheveux"]),
    ("details", "Détails", ["lunettes", "bijoux", "barbe"]),
    ("tenue", "Tenue", ["tenue", "habit"]),
    ("fond", "Fond", ["fond"]),
]


def editor_groups(parts):
    """Les rubriques et leurs options, prêtes à afficher pour un visage donné."""
    fields = {field.name: field for field in FIELDS}
    return [
        {"name": name, "label": label, "fields": [
            {
                "name": key, "label": fields[key].label, "is_color": fields[key].is_color,
                "options": [
                    {"value": value, "label": text, "chosen": parts[key] == value, "parts": {**parts, key: value}}
                    for value, text in fields[key].options
                ],
            } for key in keys
        ]}
        for name, label, keys in GROUPS
    ]


def editor_data():
    """Les règles de dessin, pour l'aperçu en direct."""
    return {
        "fields": [field.name for field in FIELDS],
        "layers": LAYERS,
        "fabric": FABRIC_STYLES,
        "presets": {name: parts_of(name) for name in PRESETS},
    }
