"""Génère le thème Power BI et les fonds de page du rapport, signés Ahmed Ben Arfa.

Le thème est défini ici une seule fois (couleurs, polices, style des visuels) ; les fonds de
page reprennent ses couleurs, ce qui garde le rapport cohérent si une couleur change.

Sorties, dans `powerbi/theme/` :
  - `theme_livraisons.json` : thème à importer (Affichage > Thèmes > Rechercher des thèmes) ;
  - `fond_page.svg` / `fond_page.png` : bandeau de titre, zone des visuels, pied de page signé ;
  - `fond_page_filtres.svg` / `fond_page_filtres.png` : même fond avec une bande blanche sous
    le titre pour les segments (période de livraison, région) ;
  - `theme_livraisons_avec_fond.json` : le thème avec `fond_page_filtres.png` intégré à chaque
    page, à importer en une fois.

Mise en page (en points de page Power BI 1280 x 720, PNG rendu en 2560 x 1440) :
  - bandeau 0-64 : pictogramme colis à gauche, place du titre à partir de x = 92,
    tracé de tournée discret à droite ;
  - trait d'accent sous le bandeau (64-67) ;
  - bande des segments 74-134 (fond avec filtres seulement) ;
  - zone des visuels jusqu'à 692 ;
  - pied de page 692-720 : source et licence à gauche, signature à droite.

Lancement :
    .\\env\\Scripts\\python.exe scripts\\outils\\generer_theme_powerbi.py
"""

import argparse
import base64
import copy
import json
import logging
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from docs_vers_pdf import find_browser  # noqa: E402

LOGGER = logging.getLogger("theme_powerbi")

ROOT = Path(__file__).resolve().parents[2]
THEME_DIR = ROOT / "powerbi" / "theme"
WIDTH, HEIGHT, SCALE = 1280, 720, 2
HEADER_HEIGHT = 64
FILTER_BAND = (16, 74, 1248, 60)  # x, y, largeur, hauteur : segments avec leur titre
FOOTER_TOP = 692
SIGNATURE = "Groupe Ahmed Ben Arfa"
SOURCES = ("Données : Olist, Brazilian E-Commerce Public Dataset (Kaggle, CC BY-NC-SA 4.0)  ·  "
           "Commandes livrées rejouées via MQTT  ·  Montants dans l'unité de la source")

# Couleurs de structure
NAVY = "#0F2742"          # bandeau, accent des tableaux
INK = "#1B2B3A"           # texte principal
MUTED = "#5B6B7A"         # texte secondaire (axes, légendes, pied de page)
PAGE = "#F3F6F9"          # fond de page
LINE = "#DCE3EA"          # contours des visuels, quadrillage

# Palette des séries : ordre fixe, vérifié pour le daltonisme (écart entre couleurs voisines
# au moins 10,8 en vision protan, 22,9 en vision normale). Le jaune (4e) est sous 3:1 de
# contraste sur blanc : à n'utiliser qu'avec une étiquette de valeur visible.
SERIES = ["#2468C4",  # bleu
          "#E9732C",  # orange
          "#0E9F86",  # sarcelle
          "#E5A100",  # jaune
          "#D9669A",  # magenta
          "#2B8A3E",  # vert
          "#6A4CE2",  # violet
          "#D94848"]  # rouge

# États réservés (jamais utilisés comme couleur de série ordinaire)
GOOD, NEUTRAL, BAD = "#2B8A3E", "#E5A100", "#D94848"


def mix(color, other, share):
    """Mélange deux couleurs hexadécimales ; share = part de `other` (0 à 1)."""
    a = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(other[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * share):02X}" for x, y in zip(a, b))


def solid(color):
    """Couleur pleine au format attendu par les styles de visuels Power BI."""
    return {"solid": {"color": color}}


def build_theme():
    """Thème Power BI : couleurs des séries, textes, cartes blanches à coins arrondis.

    Sortie : dictionnaire prêt à écrire en JSON.
    Règle : le dégradé des cartes de chaleur va du clair au foncé sur une seule teinte (bleu),
    pour qu'une valeur plus forte se lise toujours plus foncée.
    """
    return {
        "name": "Livraisons et commandes atypiques",
        "dataColors": SERIES,
        "foreground": INK,
        "foregroundNeutralSecondary": MUTED,
        "foregroundNeutralTertiary": "#9AA7B4",
        "background": "#FFFFFF",
        "backgroundLight": PAGE,
        "backgroundNeutral": LINE,
        "tableAccent": NAVY,
        "hyperlink": SERIES[0],
        "visitedHyperlink": mix(SERIES[0], "#000000", 0.25),
        "good": GOOD,
        "neutral": NEUTRAL,
        "bad": BAD,
        "minimum": "#DCE8F7",
        "center": "#6A9BDB",
        "maximum": mix(SERIES[0], NAVY, 0.6),
        "null": "#C8D1DA",
        "textClasses": {
            "callout": {"fontSize": 26, "fontFace": "Segoe UI Semibold", "color": NAVY},
            "title": {"fontSize": 12, "fontFace": "Segoe UI Semibold", "color": INK},
            "header": {"fontSize": 11, "fontFace": "Segoe UI Semibold", "color": INK},
            "label": {"fontSize": 10, "fontFace": "Segoe UI", "color": MUTED},
        },
        "visualStyles": {
            "page": {"*": {
                "background": [{"color": solid(PAGE), "transparency": 0}],
                "outspace": [{"color": solid("#E6ECF2"), "transparency": 0}],
            }},
            "*": {"*": {
                "background": [{"show": True, "color": solid("#FFFFFF"), "transparency": 0}],
                "border": [{"show": True, "color": solid(LINE), "radius": 8}],
                "dropShadow": [{"show": False}],
                "title": [{"show": True, "fontColor": solid(INK), "fontSize": 11,
                           "fontFamily": "Segoe UI Semibold", "alignment": "left"}],
                "visualHeader": [{"foreground": solid(MUTED), "border": solid(LINE),
                                  "background": solid("#FFFFFF")}],
            }},
            "tableEx": {"*": {
                "columnHeaders": [{"fontColor": solid("#FFFFFF"), "backColor": solid(NAVY),
                                   "fontFamily": "Segoe UI Semibold"}],
                "values": [{"fontColorPrimary": solid(INK), "backColorPrimary": solid("#FFFFFF"),
                            "fontColorSecondary": solid(INK), "backColorSecondary": solid(PAGE)}],
                "grid": [{"gridHorizontalColor": solid(LINE), "gridVerticalColor": solid(LINE)}],
            }},
            "pivotTable": {"*": {
                "columnHeaders": [{"fontColor": solid("#FFFFFF"), "backColor": solid(NAVY),
                                   "fontFamily": "Segoe UI Semibold"}],
                "rowHeaders": [{"fontColor": solid(INK)}],
            }},
            "card": {"*": {
                "labels": [{"color": solid(NAVY), "fontSize": 20, "fontFamily": "Segoe UI Semibold"}],
                "categoryLabels": [{"color": solid(MUTED), "fontSize": 9}],
            }},
            "slicer": {"*": {
                "header": [{"fontColor": solid(INK), "fontFamily": "Segoe UI Semibold"}],
                "items": [{"fontColor": solid(INK)}],
            }},
            # courbes droites entre deux mois : un lissage dessinerait des creux et des pics
            # qui n'existent pas entre deux points mesurés
            "lineChart": {"*": {"lineStyles": [{"lineChartType": "linear", "strokeWidth": 2}]}},
        },
    }


def parcel_logo(x, y):
    """Pictogramme de colis (cube vu en perspective, ruban central) en traits clairs."""
    stroke = 'stroke="#FFFFFF" stroke-opacity="0.92" stroke-width="1.6" stroke-linejoin="round" fill="none"'
    top = f"{x + 22},{y} {x + 44},{y + 11} {x + 22},{y + 22} {x},{y + 11}"
    left = f"{x},{y + 11} {x + 22},{y + 22} {x + 22},{y + 46} {x},{y + 35}"
    right = f"{x + 44},{y + 11} {x + 22},{y + 22} {x + 22},{y + 46} {x + 44},{y + 35}"
    return f"""  <polygon points="{right}" fill="{SERIES[1]}" fill-opacity="0.35"/>
  <polygon points="{left}" fill="{SERIES[1]}" fill-opacity="0.18"/>
  <polygon points="{top}" {stroke}/>
  <polygon points="{left}" {stroke}/>
  <polygon points="{right}" {stroke}/>
  <polyline points="{x + 11},{y + 5.5} {x + 33},{y + 16.5} {x + 33},{y + 40.5}" stroke="{SERIES[1]}"
            stroke-width="2.4" fill="none" stroke-linejoin="round"/>"""


def route_motif():
    """Tracé de tournée discret à droite du bandeau : départ, étapes, point de livraison."""
    stops = [(905, 44), (968, 30), (1032, 40), (1098, 22), (1160, 33)]
    path = "M " + " L ".join(f"{a},{b}" for a, b in stops)
    dots = "\n".join(f'  <circle cx="{a}" cy="{b}" r="3" fill="{NAVY}" stroke="#FFFFFF" '
                     f'stroke-opacity="0.55" stroke-width="1.4"/>' for a, b in stops[:-1])
    end_x, end_y = stops[-1]
    pin = (f'  <path d="M {end_x},{end_y + 9} C {end_x - 9},{end_y - 2} {end_x - 8},{end_y - 13} '
           f'{end_x},{end_y - 13} C {end_x + 8},{end_y - 13} {end_x + 9},{end_y - 2} {end_x},{end_y + 9} Z" '
           f'fill="{SERIES[1]}" fill-opacity="0.9"/>\n'
           f'  <circle cx="{end_x}" cy="{end_y - 4}" r="3" fill="{NAVY}"/>')
    return (f'  <path d="{path}" fill="none" stroke="#FFFFFF" stroke-opacity="0.35" stroke-width="1.6" '
            f'stroke-dasharray="5 5"/>\n{dots}\n{pin}')


def build_svg(with_filters):
    """SVG d'un fond de page 1280 x 720 ; with_filters ajoute la bande blanche des segments."""
    band = ""
    if with_filters:
        x, y, w, h = FILTER_BAND
        band = f'  <rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="#FFFFFF" stroke="{LINE}"/>'
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}">
  <defs>
    <linearGradient id="bandeau" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0" stop-color="{mix(NAVY, '#000000', 0.3)}"/>
      <stop offset="0.6" stop-color="{NAVY}"/>
      <stop offset="1" stop-color="{mix(NAVY, SERIES[0], 0.3)}"/>
    </linearGradient>
    <radialGradient id="halo" cx="0.9" cy="0" r="0.5" gradientTransform="scale(1 4)">
      <stop offset="0" stop-color="{SERIES[2]}" stop-opacity="0.20"/>
      <stop offset="1" stop-color="{SERIES[2]}" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="accent" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0" stop-color="{SERIES[2]}"/>
      <stop offset="1" stop-color="{SERIES[0]}"/>
    </linearGradient>
  </defs>
  <rect width="{WIDTH}" height="{HEIGHT}" fill="{PAGE}"/>
  <rect width="{WIDTH}" height="{HEADER_HEIGHT}" fill="url(#bandeau)"/>
  <rect width="{WIDTH}" height="{HEADER_HEIGHT}" fill="url(#halo)"/>
{parcel_logo(22, 9)}
  <line x1="80" y1="14" x2="80" y2="50" stroke="#FFFFFF" stroke-opacity="0.25" stroke-width="1"/>
{route_motif()}
  <rect y="{HEADER_HEIGHT}" width="{WIDTH}" height="3" fill="url(#accent)"/>
{band}
  <line x1="24" y1="{FOOTER_TOP}" x2="{WIDTH - 24}" y2="{FOOTER_TOP}" stroke="{LINE}" stroke-width="1"/>
  <text x="24" y="710" font-family="Segoe UI, Arial, sans-serif" font-size="9.5" fill="{MUTED}">{SOURCES}</text>
  <text x="{WIDTH - 24}" y="711" text-anchor="end" fill="{NAVY}">
    <tspan font-family="Segoe UI, Arial, sans-serif" font-size="9.5" fill="{MUTED}">Conception et réalisation</tspan>
    <tspan dx="7" font-family="Segoe Script, Segoe UI, cursive" font-size="15">{SIGNATURE}</tspan>
  </text>
  <rect y="{HEIGHT - 2}" width="{WIDTH}" height="2" fill="url(#accent)"/>
</svg>
"""


def render_png(browser, svg_text, png_path):
    """Rend le SVG en PNG avec le navigateur sans fenêtre, à l'échelle SCALE.

    Sortie : (largeur, hauteur) du PNG ; erreur si le fichier manque ou n'a pas la bonne taille.
    """
    page = ("<!DOCTYPE html><html><head><meta charset='utf-8'><style>html,body{margin:0;padding:0;"
            f"overflow:hidden}}svg{{display:block}}</style></head><body>{svg_text}</body></html>")
    with tempfile.TemporaryDirectory() as tmp:
        html_path = Path(tmp) / "fond.html"
        html_path.write_text(page, encoding="utf-8")
        command = [str(browser), "--headless=new", "--disable-gpu", "--hide-scrollbars",
                   f"--user-data-dir={Path(tmp) / 'profil'}", f"--window-size={WIDTH},{HEIGHT}",
                   f"--force-device-scale-factor={SCALE}", f"--screenshot={png_path}", html_path.as_uri()]
        if png_path.exists():
            png_path.unlink()
        subprocess.run(command, check=True, capture_output=True, timeout=120)
    if not png_path.is_file():
        raise RuntimeError(f"PNG non produit : {png_path}")
    header = png_path.read_bytes()[16:24]
    size = (int.from_bytes(header[:4], "big"), int.from_bytes(header[4:], "big"))
    if size != (WIDTH * SCALE, HEIGHT * SCALE):
        raise RuntimeError(f"Taille du PNG inattendue : {size}")
    return size


def theme_with_background(theme, png_path):
    """Copie du thème avec le fond intégré à chaque page (image en base64)."""
    full = copy.deepcopy(theme)
    full["name"] = theme["name"] + " (avec fond)"
    data = base64.b64encode(png_path.read_bytes()).decode("ascii")
    page = full["visualStyles"]["page"]["*"]
    page["background"] = [{"image": {"name": png_path.stem, "url": f"data:image/png;base64,{data}",
                                     "scaling": "Fit"}, "transparency": 0}]
    return full


def write_json(path, data):
    """Écrit un JSON lisible en UTF-8, fin de ligne finale comprise."""
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    """Point d'entrée : thème -> SVG -> PNG -> thème avec fond."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--browser", help="Chemin de msedge.exe ou chrome.exe")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    THEME_DIR.mkdir(parents=True, exist_ok=True)
    browser = find_browser(args.browser)

    theme = build_theme()
    write_json(THEME_DIR / "theme_livraisons.json", theme)
    for name, with_filters in (("fond_page", False), ("fond_page_filtres", True)):
        svg_text = build_svg(with_filters)
        (THEME_DIR / f"{name}.svg").write_text(svg_text, encoding="utf-8")
        size = render_png(browser, svg_text, THEME_DIR / f"{name}.png")
        LOGGER.info("Fond %s.png : %d x %d", name, *size)
    write_json(THEME_DIR / "theme_livraisons_avec_fond.json",
               theme_with_background(theme, THEME_DIR / "fond_page_filtres.png"))
    LOGGER.info("Thème : %s ; thème avec fond : %s", THEME_DIR / "theme_livraisons.json",
                THEME_DIR / "theme_livraisons_avec_fond.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
