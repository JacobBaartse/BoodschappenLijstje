from datetime import timedelta
from functools import wraps
import os
import sqlite3
from flask import Flask, redirect, render_template_string, request, session, url_for

app = Flask(__name__)

# --- BELANGRIJK: PAS DEZE TWEE REGELS AAN ---
app.secret_key = (
    "Wijzig deze random string."  # Voor cookies
)
MIJN_WACHTWOORD = "password123456"  # Jouw inlogwachtwoord
# -------------------------------------------

STANDAARD_KASTEN = [
    "Koelkast",
    "Vriezer",
    "Voorraadkast",
    "Kruidenkast",
    "Aanrecht / Fruitschaal",
    "Badkamer / Schoonmaak",
    "Overig",
]

# Zorgt ervoor dat je mobiel 365 dagen ingelogd blijft
app.permanent_session_lifetime = timedelta(days=365)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "lijsten.db")


def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lijst TEXT NOT NULL,
            omschrijving TEXT NOT NULL,
            aantal TEXT DEFAULT '1',
            kast TEXT DEFAULT 'Overig',
            klaar INTEGER DEFAULT 0
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS product_kasten (
            product_naam TEXT PRIMARY KEY,
            kast TEXT NOT NULL
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS kasten (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            naam TEXT UNIQUE NOT NULL,
            volgorde INTEGER DEFAULT 0
        )
    """)
    for kolom_sql in [
        "ALTER TABLE items ADD COLUMN aantal TEXT DEFAULT '1'",
        "ALTER TABLE items ADD COLUMN kast TEXT DEFAULT 'Overig'",
    ]:
        try:
            c.execute(kolom_sql)
        except sqlite3.OperationalError:
            pass

    c.execute("SELECT COUNT(*) FROM kasten")
    if c.fetchone()[0] == 0:
        for idx, k in enumerate(STANDAARD_KASTEN):
            c.execute("INSERT OR IGNORE INTO kasten (naam, volgorde) VALUES (?, ?)", (k, idx))
    else:
        c.execute("INSERT OR IGNORE INTO kasten (naam, volgorde) VALUES ('Overig', 999)")

    conn.commit()
    conn.close()


init_db()


def haal_kasten_op(c):
    c.execute("SELECT naam FROM kasten ORDER BY volgorde ASC, id ASC")
    return [r[0] for r in c.fetchall()]


def login_vereist(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get("ingelogd"):
            return redirect(url_for("login"))
        return f(*args, **kwargs)

    return decorated_function


LOGIN_TEMPLATE = """
<!DOCTYPE html>
<html lang="nl">
<head>
  <!-- Koppel het manifest -->
  <link rel="manifest" href="static/manifest.json">
  <meta name="theme-color" content="#000000">

  <!-- Registreer de Service Worker -->
  <script>
    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('static/sw.js');
    }
  </script>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Inloggen</title>
    <style>
        body { font-family: sans-serif; display: flex; justify-content: center; align-items: center; height: 100vh; margin: 0; background-color: #f4f6f8; }
        .login-box { background: white; padding: 30px; border-radius: 8px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); width: 100%; max-width: 320px; text-align: center; }
        h2 { margin-top: 0; color: #333; }
        input { width: 100%; padding: 12px; margin: 8px 0; border: 1px solid #ccc; border-radius: 4px; box-sizing: border-box; font-size: 16px; }
        input[readonly] { background-color: #e9ecef; color: #555; }
        button { width: 100%; padding: 12px; margin-top: 10px; background-color: #007bff; color: white; border: none; border-radius: 4px; font-size: 16px; cursor: pointer; }
        button:hover { background-color: #0069d9; }
        .fout { color: #dc3545; font-size: 14px; margin-bottom: 10px; }
    </style>
</head>
<body>
    <div class="login-box">
        <h2>🔒 Lijsten beveiligd</h2>
        {% if fout %}<div class="fout">{{ fout }}</div>{% endif %}
        <form method="POST" action="/login">
            <input type="text" name="username" value="MijnLijstjes" autocomplete="username" readonly>
            <input type="password" name="wachtwoord" placeholder="Voer wachtwoord in" autocomplete="current-password" required autofocus>
            <button type="submit">Open lijsten</button>
        </form>
    </div>
</body>
</html>
"""

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="nl">
<head>
  <!-- Koppel het manifest -->
  <link rel="manifest" href="static/manifest.json">
  <meta name="theme-color" content="#000000">

  <!-- Registreer de Service Worker -->
  <script>
    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('static/sw.js');
    }
  </script>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Boodschappen & Taken</title>
    <style>
        body { font-family: sans-serif; max-width: 900px; margin: 20px auto; padding: 0 20px; background-color: #f4f6f8; }
        .top-bar { display: flex; justify-content: flex-end; gap: 10px; margin-bottom: 15px; flex-wrap: wrap; }
        .top-knop { color: #555; text-decoration: none; font-size: 14px; background: #e2e6ea; padding: 6px 12px; border-radius: 4px; border: none; cursor: pointer; font-family: sans-serif; display: inline-flex; align-items: center; gap: 5px; }
        .top-knop:hover { background: #d3d9df; }
        .top-knop.actief { background: #28a745; color: white; }
        .top-knop.actief:hover { background: #218838; }
        .kasten-paneel { background: white; padding: 18px 20px; border-radius: 8px; box-shadow: 0 2px 5px rgba(0,0,0,0.08); margin-bottom: 20px; display: none; }
        .kasten-paneel.open { display: block; }
        .kasten-paneel h3 { margin-top: 0; font-size: 16px; color: #333; margin-bottom: 6px; }
        .kasten-uitleg { font-size: 13px; color: #666; margin: 0 0 12px 0; }
        .kast-beheer-lijst { list-style: none; padding: 0; margin: 12px 0 0 0; border-top: 1px solid #eee; }
        .kast-beheer-rij { display: flex; justify-content: space-between; align-items: center; padding: 8px 4px; border-bottom: 1px solid #f0f0f0; }
        .kast-beheer-rij:last-child { border-bottom: none; }
        .kast-naam-label { font-size: 14px; color: #333; font-weight: 500; }
        .kast-volgorde-knoppen { display: flex; align-items: center; gap: 6px; }
        .volgorde-btn { text-decoration: none; background: #e9ecef; color: #333; width: 28px; height: 28px; display: inline-flex; align-items: center; justify-content: center; border-radius: 4px; font-size: 14px; font-weight: bold; }
        .volgorde-btn:hover { background: #ced4da; }
        .volgorde-btn.uit { opacity: 0.3; pointer-events: none; }
        .kast-verwijder-btn { text-decoration: none; color: #dc3545; width: 28px; height: 28px; display: inline-flex; align-items: center; justify-content: center; border-radius: 4px; font-size: 15px; font-weight: bold; margin-left: 6px; }
        .kast-verwijder-btn:hover { background: #f8d7da; }
        .kast-verwijder-placeholder { width: 28px; margin-left: 6px; display: inline-block; }
        .container { display: flex; gap: 30px; flex-wrap: wrap; }
        .kolom { flex: 1; min-width: 300px; background: white; padding: 20px; border-radius: 8px; box-shadow: 0 2px 5px rgba(0,0,0,0.08); }
        h2 { margin-top: 0; color: #333; border-bottom: 2px solid #eee; padding-bottom: 10px; display: flex; justify-content: space-between; align-items: center; }
        .afgevinkt-info { font-size: 13px; font-weight: normal; color: #6c757d; }
        h3.kast-kop { font-size: 14px; text-transform: uppercase; letter-spacing: 0.5px; color: #28a745; background: #eef8f0; padding: 6px 10px; border-radius: 4px; margin: 18px 0 8px 0; display: flex; justify-content: space-between; align-items: center; }
        form.toevoegen { display: flex; gap: 8px; margin-bottom: 8px; flex-wrap: wrap; }
        input[type="text"], select { padding: 10px; border: 1px solid #ccc; border-radius: 4px; font-size: 16px; min-width: 0; background: white; }
        input.omschrijving-veld { flex: 1 1 100px; }
        input.aantal-veld { flex: 0 0 15px; text-align: center; }
        select.kast-veld { flex: 1 1 100px; color: #333; }
        button { padding: 10px 15px; color: white; border: none; border-radius: 4px; cursor: pointer; font-size: 16px; }
        .btn-taken { background-color: #007bff; }
        .btn-taken:hover { background-color: #0069d9; }
        .btn-boodschappen { background-color: #28a745; }
        .btn-boodschappen:hover { background-color: #218838; }

        /* Live kast balk met vorige/volgende knoppen */
        .live-kast-balk {
            display: flex;
            align-items: center;
            justify-content: space-between;
            background: #eef8f0;
            border: 1px solid #c3e6cb;
            color: #155724;
            padding: 8px 10px;
            border-radius: 6px;
            margin-bottom: 12px;
            gap: 8px;
        }
        .kast-nav-btn {
            background: #28a745;
            color: white;
            border: none;
            border-radius: 4px;
            padding: 7px 12px;
            font-size: 14px;
            font-weight: bold;
            cursor: pointer;
            user-select: none;
        }
        .kast-nav-btn:hover { background: #218838; }
        .kast-nav-btn:active { transform: scale(0.96); }
        .live-kast-midden {
            text-align: center;
            flex: 1;
            min-width: 0;
        }
        .live-kast-balk .kast-badge {
            font-weight: bold;
            font-size: 16px;
            display: block;
        }
        .live-kast-balk .kast-status {
            font-size: 11px;
            color: #28a745;
            font-style: italic;
            display: block;
            margin-top: 2px;
        }
        .toon-alle-balk {
            display: flex;
            justify-content: flex-end;
            margin-bottom: 10px;
        }
        .toon-alle-btn {
            background: none;
            border: 1px solid #ccc;
            color: #555;
            font-size: 12px;
            padding: 4px 10px;
            border-radius: 12px;
            cursor: pointer;
        }
        .toon-alle-btn:hover { background: #f0f0f0; }
        .toon-alle-btn.actief {
            background: #28a745;
            color: white;
            border-color: #28a745;
        }

        ul { list-style: none; padding: 0; margin: 0; }
        li.item-rij { padding: 10px 5px; border-bottom: 1px solid #f0f0f0; display: flex; justify-content: space-between; align-items: center; gap: 8px; }
        li.item-rij:last-child { border-bottom: none; }
        .item-tekst { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; flex: 1; min-width: 0; }
        .klaar { text-decoration: line-through; color: #999; }
        .aantal-knoppen { display: inline-flex; align-items: center; background: #e9ecef; border-radius: 14px; padding: 2px 4px; }
        .aantal-knoppen a { text-decoration: none; color: #333; font-weight: bold; width: 22px; height: 22px; display: inline-flex; align-items: center; justify-content: center; border-radius: 50%; font-size: 15px; }
        .aantal-knoppen a:hover { background: #ced4da; }
        .aantal-waarde { font-size: 13px; font-weight: bold; color: #495057; padding: 0 6px; min-width: 14px; text-align: center; }
        .aantal-badge { background: #e9ecef; color: #495057; font-size: 13px; font-weight: bold; padding: 2px 8px; border-radius: 12px; }
        .klaar .aantal-knoppen, .klaar .aantal-badge { opacity: 0.5; }
        .acties { display: flex; align-items: center; white-space: nowrap; gap: 8px; }
        .acties a { text-decoration: none; margin-left: 4px; font-weight: bold; font-size: 18px; }
        .kast-wissel-select { font-size: 12px; padding: 3px 5px; border: 1px solid #ddd; border-radius: 4px; color: #555; background: #f8f9fa; max-width: 30px; cursor: pointer; }
        .vink { color: #28a745; }
        .verwijder { color: #dc3545; }
        .lege-kast-melding { color: #888; text-align: center; padding: 15px 5px; font-size: 14px; font-style: italic; }
    </style>
</head>
<body>
    <div class="top-bar">
        <a href="/wissel_verberg_klaar" class="top-knop {% if verberg_klaar %}actief{% endif %}">
            {% if verberg_klaar %}
                👁️ Toon afgevinkt ({{ verborgen_aantal }})
            {% else %}
                🛒 Winkelmodus
            {% endif %}
        </a>
        {% if not verberg_klaar %}
        <button type="button" class="top-knop" onclick="document.getElementById('kasten-beheer').classList.toggle('open')">🗄️ Kasten</button>
        {% endif %}
    </div>

    {% if not verberg_klaar %}
    <div id="kasten-beheer" class="kasten-paneel {% if beheer_open %}open{% endif %}">
        <h3>🗄️ Eigen kasten &amp; locaties beheren</h3>
        <p class="kasten-uitleg">Gebruik de pijltjes om de volgorde aan te passen (bijv. jouw looproute in de winkel of keuken).</p>
        <form class="toevoegen" action="/kasten/toevoegen" method="POST" style="margin-bottom: 10px;">
            <input type="text" name="naam" class="omschrijving-veld" placeholder="Naam van nieuwe kast (bijv. Kelderkast)..." required>
            <button type="submit" class="btn-boodschappen">Toevoegen</button>
        </form>
        <ul class="kast-beheer-lijst">
            {% for k in kasten %}
            <li class="kast-beheer-rij">
                <span class="kast-naam-label">{{ k }}</span>
                <div class="kast-volgorde-knoppen">
                    <a href="/kasten/verplaats/{{ k | urlencode }}/omhoog" class="volgorde-btn {% if loop.first %}uit{% endif %}" title="Omhoog">↑</a>
                    <a href="/kasten/verplaats/{{ k | urlencode }}/omlaag" class="volgorde-btn {% if loop.last %}uit{% endif %}" title="Omlaag">↓</a>
                    {% if k != 'Overig' %}
                    <a href="/kasten/verwijder/{{ k | urlencode }}" class="kast-verwijder-btn" title="Verwijder kast (items gaan naar Overig)" onclick="return confirm('Kast {{ k | e }} verwijderen? Alle producten verhuizen naar Overig.');">✕</a>
                    {% else %}
                    <span class="kast-verwijder-placeholder"></span>
                    {% endif %}
                </div>
            </li>
            {% endfor %}
        </ul>
    </div>
    {% endif %}

    <div class="container">
        <!-- KOLOM 1: BOODSCHAPPENLIJST -->
        <div class="kolom">
            <h2>
                <span>🛒 Boodschappen</span>
                {% if verberg_klaar and verborgen_boodschappen > 0 %}
                <span class="afgevinkt-info">{{ verborgen_boodschappen }} in mandje</span>
                {% endif %}
            </h2>

            {% if verberg_klaar %}
                <!-- WINKELMODUS: Alle kast-informatie verborgen, alleen nog te kopen producten -->
                <form class="toevoegen" action="/toevoegen/boodschappen" method="POST" style="margin-bottom: 15px;">
                    <input type="text" name="aantal" class="aantal-veld" placeholder="1">
                    <input type="text" name="omschrijving" class="omschrijving-veld" placeholder="Product toevoegen..." required autocomplete="off">
                    <button type="submit" class="btn-boodschappen">+</button>
                </form>

                {% if boodschappen_te_kopen %}
                    <ul>
                        {% for item in boodschappen_te_kopen %}
                        <li class="item-rij">
                            <div class="item-tekst">
                                {% if item[3] %}
                                    {% if item[3].isdigit() %}
                                        <span class="aantal-knoppen">
                                            <a href="/aantal/{{ item[0] }}/min">−</a>
                                            <span class="aantal-waarde">{{ item[3] }}</span>
                                            <a href="/aantal/{{ item[0] }}/plus">+</a>
                                        </span>
                                    {% else %}
                                        <span class="aantal-badge">{{ item[3] }}</span>
                                    {% endif %}
                                {% endif %}
                                <span>{{ item[1] }}</span>
                            </div>
                            <div class="acties">
                                <a class="vink" href="/wissel/{{ item[0] }}" title="Afvinken">✓</a>
                                <a class="verwijder" href="/verwijder/{{ item[0] }}" title="Verwijderen" onclick="return confirm('Weet je zeker dat je {{ item[1] | e }} wilt verwijderen?');">✕</a>
                            </div>
                        </li>
                        {% endfor %}
                    </ul>
                {% else %}
                    <div class="lege-kast-melding">
                        {% if verborgen_boodschappen > 0 %}
                            Alles voor de boodschappen is afgevinkt! 🎉
                        {% else %}
                            Boodschappenlijst is leeg!
                        {% endif %}
                    </div>
                {% endif %}
            {% else %}
                <!-- INVULMODUS: Invullen per kast met live weergave en vorige/volgende -->
                <form class="toevoegen" action="/toevoegen/boodschappen" method="POST">
                    <input type="text" name="aantal" class="aantal-veld" placeholder="1">
                    <input type="text" id="product-input" name="omschrijving" class="omschrijving-veld" placeholder="Product..." required autocomplete="off">
                    <select id="kast-select" name="kast" class="kast-veld">
                        {% for k in kasten %}
                        <option value="{{ k }}" {% if k == actieve_kast %}selected{% endif %}>{{ k }}</option>
                        {% endfor %}
                    </select>
                    <button type="submit" class="btn-boodschappen">+</button>
                </form>

                <!-- Live kast balk met vorige/volgende knoppen -->
                <div class="live-kast-balk">
                    <button type="button" id="btn-vorige-kast" class="kast-nav-btn" title="Vorige kast">◀ Vorige</button>
                    <div class="live-kast-midden">
                        <span class="kast-badge">🗄️ <span id="live-kast-naam">{{ actieve_kast }}</span></span>
                        <span id="live-kast-status" class="kast-status">Inhoud van deze kast</span>
                    </div>
                    <button type="button" id="btn-volgende-kast" class="kast-nav-btn" title="Volgende kast">Volgende ▶</button>
                </div>

                <div class="toon-alle-balk">
                    <button type="button" id="btn-toon-alles" class="toon-alle-btn">📋 Toon alle kasten tegelijk</button>
                </div>

                <div id="kasten-inhoud-container">
                    {% for kast in kasten %}
                        {% set items = gegroepeerde_boodschappen.get(kast, []) %}
                        <div class="kast-sectie" data-kast="{{ kast }}">
                            <h3 class="kast-kop">
                                <span>🗄️ {{ kast }}</span>
                                <span style="font-size: 12px; font-weight: normal;">({{ items | length }})</span>
                            </h3>
                            {% if items %}
                            <ul>
                                {% for item in items %}
                                <li class="item-rij">
                                    <div class="item-tekst {{ 'klaar' if item[2] else '' }}">
                                        {% if item[3] %}
                                            {% if item[3].isdigit() %}
                                                <span class="aantal-knoppen">
                                                    <a href="/aantal/{{ item[0] }}/min">−</a>
                                                    <span class="aantal-waarde">{{ item[3] }}</span>
                                                    <a href="/aantal/{{ item[0] }}/plus">+</a>
                                                </span>
                                            {% else %}
                                                <span class="aantal-badge">{{ item[3] }}</span>
                                            {% endif %}
                                        {% endif %}
                                        <span>{{ item[1] }}</span>
                                    </div>
                                    <div class="acties">
                                        <form action="/wijzig_kast/{{ item[0] }}" method="POST" style="margin: 0;">
                                            <select name="nieuwe_kast" class="kast-wissel-select" onchange="this.form.submit()" title="Verplaats naar andere kast">
                                                {% for k in kasten %}
                                                <option value="{{ k }}" {% if k == item[4] %}selected{% endif %}>{{ k }}</option>
                                                {% endfor %}
                                            </select>
                                        </form>
                                        <a class="vink" href="/wissel/{{ item[0] }}">{{ '↩' if item[2] else '✓' }}</a>
                                        <a class="verwijder" href="/verwijder/{{ item[0] }}" title="Verwijderen" onclick="return confirm('Weet je zeker dat je {{ item[1] | e }} wilt verwijderen?');">✕</a>
                                    </div>
                                </li>
                                {% endfor %}
                            </ul>
                            {% else %}
                            <div class="lege-kast-melding">
                                Nog niets in {{ kast }}. Typ hierboven om iets toe te voegen!
                            </div>
                            {% endif %}
                        </div>
                    {% endfor %}
                </div>
            {% endif %}
        </div>

        <!-- KOLOM 2: TAKENLIJST -->
        <div class="kolom">
            <h2>
                <span>📋 Takenlijst</span>
                {% if verberg_klaar and verborgen_taken > 0 %}
                <span class="afgevinkt-info">{{ verborgen_taken }} klaar</span>
                {% endif %}
            </h2>
            <form class="toevoegen" action="/toevoegen/taken" method="POST">
                <input type="text" name="omschrijving" class="omschrijving-veld" placeholder="Nieuwe taak..." required>
                <button type="submit" class="btn-taken">+</button>
            </form>
            <ul>
                {% for item in taken %}
                <li class="item-rij">
                    <span class="{{ 'klaar' if item[2] else '' }}">{{ item[1] }}</span>
                    <div class="acties">
                        <a class="vink" href="/wissel/{{ item[0] }}">{{ '↩' if item[2] else '✓' }}</a>
                        <a class="verwijder" href="/verwijder/{{ item[0] }}" title="Verwijderen" onclick="return confirm('Weet je zeker dat je deze taak wilt verwijderen?');">✕</a>
                    </div>
                </li>
                {% else %}
                <li class="item-rij" style="color: #888; justify-content: center;">Geen openstaande taken!</li>
                {% endfor %}
            </ul>
        </div>
    </div>

    {% if not verberg_klaar %}
    <script>
        const bekendeKasten = {{ bekende_kasten | tojson }};
        const productInput = document.getElementById('product-input');
        const kastSelect = document.getElementById('kast-select');
        const liveKastNaam = document.getElementById('live-kast-naam');
        const liveKastStatus = document.getElementById('live-kast-status');
        const btnVorigeKast = document.getElementById('btn-vorige-kast');
        const btnVolgendeKast = document.getElementById('btn-volgende-kast');
        const btnToonAlles = document.getElementById('btn-toon-alles');
        const kastSecties = document.querySelectorAll('.kast-sectie');

        let handmatigGekozen = false;
        let toonAlles = sessionStorage.getItem('toonAlles') === '1';

        function slaActieveKastOp(kastNaam) {
            fetch('/set_actieve_kast', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ kast: kastNaam })
            }).catch(() => {});
        }

        function filterZichtbareKast() {
            const geselecteerdeKast = kastSelect.value;
            kastSecties.forEach(sectie => {
                if (toonAlles || sectie.dataset.kast === geselecteerdeKast) {
                    sectie.style.display = 'block';
                } else {
                    sectie.style.display = 'none';
                }
            });
        }

        function updateLiveKastWeergave(statusTekst) {
            liveKastNaam.textContent = kastSelect.value;
            if (statusTekst !== undefined) {
                liveKastStatus.textContent = statusTekst;
            }
            filterZichtbareKast();
        }

        if (toonAlles) {
            btnToonAlles.classList.add('actief');
            btnToonAlles.textContent = '🗄️ Toon alleen gekozen kast';
        }

        updateLiveKastWeergave("Inhoud van deze kast");

        btnToonAlles.addEventListener('click', () => {
            toonAlles = !toonAlles;
            sessionStorage.setItem('toonAlles', toonAlles ? '1' : '0');
            btnToonAlles.classList.toggle('actief', toonAlles);
            btnToonAlles.textContent = toonAlles ? '🗄️ Toon alleen gekozen kast' : '📋 Toon alle kasten tegelijk';
            filterZichtbareKast();
        });

        btnVorigeKast.addEventListener('click', () => {
            const totaal = kastSelect.options.length;
            if (totaal === 0) return;
            kastSelect.selectedIndex = (kastSelect.selectedIndex - 1 + totaal) % totaal;
            handmatigGekozen = true;
            toonAlles = false;
            sessionStorage.setItem('toonAlles', '0');
            btnToonAlles.classList.remove('actief');
            btnToonAlles.textContent = '📋 Toon alle kasten tegelijk';
            slaActieveKastOp(kastSelect.value);
            updateLiveKastWeergave("Handmatig gekozen");
        });

        btnVolgendeKast.addEventListener('click', () => {
            const totaal = kastSelect.options.length;
            if (totaal === 0) return;
            kastSelect.selectedIndex = (kastSelect.selectedIndex + 1) % totaal;
            handmatigGekozen = true;
            toonAlles = false;
            sessionStorage.setItem('toonAlles', '0');
            btnToonAlles.classList.remove('actief');
            btnToonAlles.textContent = '📋 Toon alle kasten tegelijk';
            slaActieveKastOp(kastSelect.value);
            updateLiveKastWeergave("Handmatig gekozen");
        });

        kastSelect.addEventListener('change', () => {
            handmatigGekozen = true;
            slaActieveKastOp(kastSelect.value);
            updateLiveKastWeergave("Handmatig gekozen");
        });

        productInput.addEventListener('input', () => {
            const naam = productInput.value.trim().toLowerCase();

            if (naam === "") {
                handmatigGekozen = false;
                updateLiveKastWeergave("Inhoud van deze kast");
                return;
            }

            if (handmatigGekozen) {
                updateLiveKastWeergave("Handmatig gekozen");
                return;
            }

            if (bekendeKasten[naam]) {
                kastSelect.value = bekendeKasten[naam];
                slaActieveKastOp(kastSelect.value);
                updateLiveKastWeergave("Automatisch herkend ✨");
                return;
            }

            const mogelijkeMatch = Object.keys(bekendeKasten)
                .filter(product => product.startsWith(naam) || product.includes(naam))
                .sort((a, b) => a.length - b.length)[0];

            if (mogelijkeMatch) {
                kastSelect.value = bekendeKasten[mogelijkeMatch];
                slaActieveKastOp(kastSelect.value);
                updateLiveKastWeergave(`Herkend van "${mogelijkeMatch}" ✨`);
            } else {
                updateLiveKastWeergave("Nieuw product (pas evt. kast aan)");
            }
        });
    </script>
    {% endif %}
</body>
</html>
"""


@app.route("/login", methods=["GET", "POST"])
def login():
    fout = None
    if request.method == "POST":
        if request.form.get("wachtwoord") == MIJN_WACHTWOORD:
            session["ingelogd"] = True
            session.permanent = True
            return redirect(url_for("index"))
        else:
            fout = "Onjuist wachtwoord, probeer opnieuw."
    return render_template_string(LOGIN_TEMPLATE, fout=fout)


@app.route("/uitloggen")
def uitloggen():
    session.pop("ingelogd", None)
    return redirect(url_for("login"))


@app.route("/wissel_verberg_klaar")
@login_vereist
def wissel_verberg_klaar():
    session["verberg_klaar"] = not session.get("verberg_klaar", False)
    return redirect(url_for("index"))


@app.route("/set_actieve_kast", methods=["POST"])
@login_vereist
def set_actieve_kast():
    data = request.get_json(silent=True) or {}
    kast = data.get("kast")
    if kast:
        session["actieve_kast"] = kast
    return {"ok": True}


@app.route("/")
@login_vereist
def index():
    beheer_open = request.args.get("beheer") == "1"
    verberg_klaar = session.get("verberg_klaar", False)

    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    kasten = haal_kasten_op(c)

    actieve_kast = session.get("actieve_kast")
    if not actieve_kast or actieve_kast not in kasten:
        actieve_kast = kasten[0] if kasten else "Overig"

    c.execute(
        "SELECT id, omschrijving, klaar FROM items WHERE lijst = 'taken' ORDER BY"
        " klaar, id DESC"
    )
    alle_taken = c.fetchall()

    c.execute(
        "SELECT id, omschrijving, klaar, aantal, kast FROM items WHERE lijst = 'boodschappen'"
        " ORDER BY klaar, id DESC"
    )
    alle_boodschappen = c.fetchall()

    c.execute("SELECT product_naam, kast FROM product_kasten")
    bekende_kasten = dict(c.fetchall())
    conn.close()

    verborgen_taken = sum(1 for item in alle_taken if item[2])
    verborgen_boodschappen = sum(1 for item in alle_boodschappen if item[2])
    verborgen_aantal = verborgen_taken + verborgen_boodschappen

    if verberg_klaar:
        taken = [item for item in alle_taken if not item[2]]
        boodschappen = [item for item in alle_boodschappen if not item[2]]
    else:
        taken = alle_taken
        boodschappen = alle_boodschappen

    gegroepeerd = {k: [] for k in kasten}
    for item in boodschappen:
        kast_naam = item[4] if item[4] in gegroepeerd else "Overig"
        if kast_naam not in gegroepeerd:
            gegroepeerd[kast_naam] = []
        gegroepeerd[kast_naam].append(item)

    return render_template_string(
        HTML_TEMPLATE,
        taken=taken,
        boodschappen_te_kopen=boodschappen,
        gegroepeerde_boodschappen=gegroepeerd,
        kasten=kasten,
        actieve_kast=actieve_kast,
        bekende_kasten=bekende_kasten,
        beheer_open=beheer_open,
        verberg_klaar=verberg_klaar,
        verborgen_aantal=verborgen_aantal,
        verborgen_boodschappen=verborgen_boodschappen,
        verborgen_taken=verborgen_taken,
    )


@app.route("/kasten/toevoegen", methods=["POST"])
@login_vereist
def kast_toevoegen():
    naam = request.form.get("naam", "").strip()
    if naam:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        kasten = haal_kasten_op(c)
        if naam not in kasten:
            if "Overig" in kasten:
                idx = kasten.index("Overig")
                kasten.insert(idx, naam)
            else:
                kasten.append(naam)
            c.execute("INSERT OR IGNORE INTO kasten (naam, volgorde) VALUES (?, ?)", (naam, 0))
            for pos, k_naam in enumerate(kasten):
                c.execute("UPDATE kasten SET volgorde = ? WHERE naam = ?", (pos, k_naam))
        conn.commit()
        conn.close()
    return redirect(url_for("index", beheer=1))


@app.route("/kasten/verplaats/<path:naam>/<richting>")
@login_vereist
def kast_verplaatsen(naam, richting):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    kasten = haal_kasten_op(c)
    if naam in kasten:
        idx = kasten.index(naam)
        if richting == "omhoog" and idx > 0:
            kasten[idx], kasten[idx - 1] = kasten[idx - 1], kasten[idx]
        elif richting == "omlaag" and idx < len(kasten) - 1:
            kasten[idx], kasten[idx + 1] = kasten[idx + 1], kasten[idx]
        for pos, k_naam in enumerate(kasten):
            c.execute("UPDATE kasten SET volgorde = ? WHERE naam = ?", (pos, k_naam))
        conn.commit()
    conn.close()
    return redirect(url_for("index", beheer=1))


@app.route("/kasten/verwijder/<path:naam>")
@login_vereist
def kast_verwijderen(naam):
    if naam and naam != "Overig":
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("DELETE FROM kasten WHERE naam = ?", (naam,))
        c.execute("UPDATE items SET kast = 'Overig' WHERE kast = ?", (naam,))
        c.execute("UPDATE product_kasten SET kast = 'Overig' WHERE kast = ?", (naam,))
        conn.commit()
        conn.close()
    return redirect(url_for("index", beheer=1))


@app.route("/toevoegen/<lijst>", methods=["POST"])
@login_vereist
def toevoegen(lijst):
    omschrijving = request.form.get("omschrijving", "").strip()
    aantal = request.form.get("aantal", "").strip()
    kast = request.form.get("kast")
    if lijst == "boodschappen":
        if not aantal:
            aantal = "1"
        if not kast:
            conn_k = sqlite3.connect(DB_PATH)
            c_k = conn_k.cursor()
            c_k.execute("SELECT kast FROM product_kasten WHERE product_naam = ?", (omschrijving.lower(),))
            rij_k = c_k.fetchone()
            conn_k.close()
            kast = rij_k[0] if rij_k else "Overig"
        else:
            session["actieve_kast"] = kast
    if omschrijving and lijst in ["taken", "boodschappen"]:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute(
            "INSERT INTO items (lijst, omschrijving, aantal, kast) VALUES (?, ?, ?, ?)",
            (
                lijst,
                omschrijving,
                aantal if lijst == "boodschappen" else None,
                kast if lijst == "boodschappen" else None,
            ),
        )
        if lijst == "boodschappen" and request.form.get("kast"):
            c.execute(
                "INSERT OR REPLACE INTO product_kasten (product_naam, kast) VALUES (?, ?)",
                (omschrijving.lower(), kast),
            )
        conn.commit()
        conn.close()
    return redirect(url_for("index"))


@app.route("/wijzig_kast/<int:item_id>", methods=["POST"])
@login_vereist
def wijzig_kast(item_id):
    nieuwe_kast = request.form.get("nieuwe_kast")
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    kasten = haal_kasten_op(c)
    if nieuwe_kast in kasten:
        c.execute("SELECT omschrijving FROM items WHERE id = ?", (item_id,))
        rij = c.fetchone()
        c.execute("UPDATE items SET kast = ? WHERE id = ?", (nieuwe_kast, item_id))
        if rij and rij[0]:
            c.execute(
                "INSERT OR REPLACE INTO product_kasten (product_naam, kast) VALUES (?, ?)",
                (rij[0].strip().lower(), nieuwe_kast),
            )
        conn.commit()
    conn.close()
    return redirect(url_for("index"))


@app.route("/aantal/<int:item_id>/<actie>")
@login_vereist
def aantal_wijzigen(item_id, actie):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT aantal, kast FROM items WHERE id = ?", (item_id,))
    rij = c.fetchone()
    if rij and rij[0] and rij[0].isdigit():
        if rij[1]:
            session["actieve_kast"] = rij[1]
        huidig = int(rij[0])
        if actie == "plus":
            nieuw = huidig + 1
        elif actie == "min":
            nieuw = max(1, huidig - 1)
        else:
            nieuw = huidig
        c.execute("UPDATE items SET aantal = ? WHERE id = ?", (str(nieuw), item_id))
        conn.commit()
    conn.close()
    return redirect(url_for("index"))


@app.route("/wissel/<int:item_id>")
@login_vereist
def wissel(item_id):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT lijst, kast FROM items WHERE id = ?", (item_id,))
    rij = c.fetchone()
    if rij and rij[0] == "boodschappen" and rij[1]:
        session["actieve_kast"] = rij[1]
    c.execute("UPDATE items SET klaar = 1 - klaar WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()
    return redirect(url_for("index"))


@app.route("/verwijder/<int:item_id>")
@login_vereist
def verwijder(item_id):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT lijst, kast FROM items WHERE id = ?", (item_id,))
    rij = c.fetchone()
    if rij and rij[0] == "boodschappen" and rij[1]:
        session["actieve_kast"] = rij[1]
    c.execute("DELETE FROM items WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)
