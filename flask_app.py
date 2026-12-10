from contextlib import closing
from datetime import timedelta
from functools import wraps
import os
import sqlite3
from flask import Flask, jsonify, redirect, render_template_string, request, session, url_for

app = Flask(__name__)

# --- BELANGRIJK: PAS DEZE TWEE REGELS AAN ---
app.secret_key = "Wijzig deze random string."  # Voor cookies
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


def get_db():
    return closing(sqlite3.connect(DB_PATH))


def init_db():
    with get_db() as conn:
        c = conn.cursor()
        c.execute("""
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lijst TEXT NOT NULL,
                omschrijving TEXT NOT NULL,
                aantal TEXT DEFAULT '1',
                kast TEXT DEFAULT 'Overig',
                klaar INTEGER DEFAULT 0,
                volgorde INTEGER DEFAULT 0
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
        for kolom_sql in (
            "ALTER TABLE items ADD COLUMN aantal TEXT DEFAULT '1'",
            "ALTER TABLE items ADD COLUMN kast TEXT DEFAULT 'Overig'",
            "ALTER TABLE items ADD COLUMN volgorde INTEGER DEFAULT 0",
        ):
            try:
                c.execute(kolom_sql)
                if "volgorde" in kolom_sql:
                    c.execute("UPDATE items SET volgorde = id WHERE volgorde = 0")
            except sqlite3.OperationalError:
                pass

        c.execute("SELECT COUNT(*) FROM kasten")
        if c.fetchone()[0] == 0:
            c.executemany(
                "INSERT OR IGNORE INTO kasten (naam, volgorde) VALUES (?, ?)",
                [(k, idx) for idx, k in enumerate(STANDAARD_KASTEN)],
            )
        else:
            c.execute("INSERT OR IGNORE INTO kasten (naam, volgorde) VALUES ('Overig', 999)")

        conn.commit()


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


PWA_HEAD = """
  <link rel="manifest" href="static/manifest.json">
  <meta name="theme-color" content="#000000">
  <script>
    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('static/sw.js');
    }
  </script>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
"""

LOGIN_TEMPLATE = f"""
<!DOCTYPE html>
<html lang="nl">
<head>
    {PWA_HEAD}
    <title>Inloggen</title>
    <style>
        body {{ font-family: sans-serif; display: flex; justify-content: center; align-items: center; height: 100vh; margin: 0; background-color: #f4f6f8; }}
        .login-box {{ background: white; padding: 30px; border-radius: 8px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); width: 100%; max-width: 320px; text-align: center; }}
        h2 {{ margin-top: 0; color: #333; }}
        input {{ width: 100%; padding: 12px; margin: 8px 0; border: 1px solid #ccc; border-radius: 4px; box-sizing: border-box; font-size: 16px; }}
        input[readonly] {{ background-color: #e9ecef; color: #555; }}
        button {{ width: 100%; padding: 12px; margin-top: 10px; background-color: #007bff; color: white; border: none; border-radius: 4px; font-size: 16px; cursor: pointer; }}
        button:hover {{ background-color: #0069d9; }}
        .fout {{ color: #dc3545; font-size: 14px; margin-bottom: 10px; }}
    </style>
</head>
<body>
    <div class="login-box">
        <h2>🔒 Lijsten beveiligd</h2>
        {{% if fout %}}<div class="fout">{{{{ fout }}}}</div>{{% endif %}}
        <form method="POST" action="/login">
            <input type="text" name="username" value="MijnLijstjes" autocomplete="username" readonly>
            <input type="password" name="wachtwoord" placeholder="Voer wachtwoord in" autocomplete="current-password" required autofocus>
            <button type="submit">Open lijsten</button>
        </form>
    </div>
</body>
</html>
"""

HTML_TEMPLATE = f"""
<!DOCTYPE html>
<html lang="nl">
<head>
    {PWA_HEAD}
    <title>Boodschappen & Taken</title>
    <style>
        html, body {{ overflow-anchor: none; }}
        body {{ font-family: sans-serif; max-width: 900px; margin: 20px auto; padding: 0 20px; background-color: #f4f6f8; }}
        .top-bar {{ display: flex; justify-content: flex-end; gap: 10px; margin-bottom: 15px; flex-wrap: wrap; }}
        .top-knop {{ color: #555; text-decoration: none; font-size: 14px; background: #e2e6ea; padding: 6px 12px; border-radius: 4px; border: none; cursor: pointer; font-family: sans-serif; display: inline-flex; align-items: center; gap: 5px; }}
        .top-knop:hover {{ background: #d3d9df; }}
        .top-knop.actief {{ background: #28a745; color: white; }}
        .top-knop.actief:hover {{ background: #218838; }}
        .kasten-paneel {{ background: white; padding: 18px 20px; border-radius: 8px; box-shadow: 0 2px 5px rgba(0,0,0,0.08); margin-bottom: 20px; display: none; }}
        .kasten-paneel.open {{ display: block; }}
        .kasten-paneel h3 {{ margin-top: 0; font-size: 16px; color: #333; margin-bottom: 6px; }}
        .kasten-uitleg {{ font-size: 13px; color: #666; margin: 0 0 12px 0; }}
        .kast-beheer-lijst {{ list-style: none; padding: 0; margin: 12px 0 0 0; border-top: 1px solid #eee; }}
        .kast-beheer-rij {{ display: flex; justify-content: space-between; align-items: center; padding: 8px 4px; border-bottom: 1px solid #f0f0f0; }}
        .kast-beheer-rij:last-child {{ border-bottom: none; }}
        .kast-naam-label {{ font-size: 14px; color: #333; font-weight: 500; }}
        .kast-volgorde-knoppen {{ display: flex; align-items: center; gap: 6px; }}
        .volgorde-btn {{ text-decoration: none; background: #e9ecef; color: #333; width: 28px; height: 28px; display: inline-flex; align-items: center; justify-content: center; border-radius: 4px; font-size: 14px; font-weight: bold; }}
        .volgorde-btn:hover {{ background: #ced4da; }}
        .volgorde-btn.uit {{ opacity: 0.3; pointer-events: none; }}
        .kast-verwijder-btn {{ text-decoration: none; color: #dc3545; width: 28px; height: 28px; display: inline-flex; align-items: center; justify-content: center; border-radius: 4px; margin-left: 6px; }}
        .kast-verwijder-btn:hover {{ background: #f8d7da; }}
        .kast-verwijder-placeholder {{ width: 28px; margin-left: 6px; display: inline-block; }}
        .container {{ display: flex; gap: 30px; flex-wrap: wrap; }}
        .kolom {{ flex: 1; min-width: 300px; background: white; padding: 20px; border-radius: 8px; box-shadow: 0 2px 5px rgba(0,0,0,0.08); }}
        h2 {{ margin-top: 0; color: #333; border-bottom: 2px solid #eee; padding-bottom: 10px; display: flex; justify-content: space-between; align-items: center; }}
        form.toevoegen {{ display: flex; gap: 8px; margin-bottom: 8px; flex-wrap: wrap; }}
        input[type="text"], select {{ padding: 10px; border: 1px solid #ccc; border-radius: 4px; font-size: 16px; min-width: 0; background: white; }}
        input.omschrijving-veld {{ flex: 1 1 100px; }}
        input.aantal-veld {{ flex: 0 0 15px; text-align: center; }}
        select.kast-veld {{ flex: 1 1 100px; color: #333; }}
        button {{ padding: 10px 15px; color: white; border: none; border-radius: 4px; cursor: pointer; font-size: 16px; }}
        .btn-taken {{ background-color: #007bff; }}
        .btn-taken:hover {{ background-color: #0069d9; }}
        .btn-boodschappen {{ background-color: #28a745; }}
        .btn-boodschappen:hover {{ background-color: #218838; }}

        .live-kast-balk {{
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
        }}
        .kast-nav-btn {{
            background: #28a745;
            color: white;
            border: none;
            border-radius: 4px;
            padding: 7px 12px;
            font-size: 14px;
            font-weight: bold;
            cursor: pointer;
            user-select: none;
        }}
        .kast-nav-btn:hover {{ background: #218838; }}
        .kast-nav-btn:active {{ transform: scale(0.96); }}
        .live-kast-midden {{
            text-align: center;
            flex: 1;
            min-width: 0;
        }}
        .live-kast-balk .kast-badge {{
            font-weight: bold;
            font-size: 16px;
            display: block;
        }}

        ul {{ list-style: none; padding: 0; margin: 0; }}
        li.item-rij {{ padding: 10px 5px; border-bottom: 1px solid #f0f0f0; display: flex; justify-content: space-between; align-items: center; gap: 8px; }}
        li.item-rij:last-child {{ border-bottom: none; }}
        .item-tekst {{ display: flex; align-items: center; flex-wrap: wrap; gap: 8px; min-width: 0; }}
        .klaar .product-naam {{ text-decoration: line-through; color: #999; }}
        .aantal-knoppen {{ display: inline-flex; align-items: center; background: #e9ecef; border-radius: 14px; padding: 2px 4px; }}
        .aantal-knoppen button {{ background: transparent; border: none; color: #333; font-weight: bold; width: 22px; height: 22px; padding: 0; display: inline-flex; align-items: center; justify-content: center; border-radius: 50%; font-size: 15px; cursor: pointer; touch-action: manipulation; }}
        .aantal-knoppen button:hover {{ background: #ced4da; }}
        .aantal-waarde {{ font-size: 13px; font-weight: bold; color: #495057; padding: 0 6px; min-width: 14px; text-align: center; }}
        .aantal-badge {{ background: #e9ecef; color: #495057; font-size: 13px; font-weight: bold; padding: 2px 8px; border-radius: 12px; }}
        .klaar .aantal-knoppen, .klaar .aantal-badge {{ opacity: 0.5; }}
        .acties {{ display: flex; align-items: center; white-space: nowrap; gap: 8px; }}
        .acties .icoon-knop {{ margin-left: 4px; }}
        .icoon-knop {{ text-decoration: none; border: none; padding: 0; cursor: pointer; display: inline-flex; align-items: center; justify-content: center; width: 28px; height: 28px; border-radius: 50%; line-height: 1; touch-action: manipulation; }}
        .vink-knop {{ color: #28a745; background: #eaf7ed; }}
        .vink-knop:hover {{ background: #d4edda; }}
        .undo-knop {{ color: #6c757d; background: #e9ecef; }}
        .undo-knop:hover {{ background: #dee2e6; color: #333; }}
        .verwijder-knop {{ color: #dc3545; background: #fdf0f1; }}
        .verwijder-knop:hover {{ background: #f8d7da; }}
        .kast-wissel-select {{ font-size: 12px; padding: 3px 5px; border: 1px solid #ddd; border-radius: 4px; color: #555; background: #f8f9fa; max-width: 30px; cursor: pointer; }}
        .lege-kast-melding {{ color: #888; text-align: center; padding: 15px 5px; font-size: 14px; font-style: italic; }}
        .taak-volgorde-btn {{
            background: #e9ecef;
            color: #333;
            border: none;
            width: 26px;
            height: 26px;
            padding: 0;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            border-radius: 4px;
            font-size: 13px;
            font-weight: bold;
            cursor: pointer;
            touch-action: manipulation;
        }}
        .taak-volgorde-btn:hover {{ background: #ced4da; }}
        #taken-lijst li:first-child .taak-omhoog,
        #taken-lijst li:last-child .taak-omlaag {{
            opacity: 0.3;
            pointer-events: none;
        }}
    </style>
</head>
<body>
    <div class="top-bar">
        <a href="/wissel_verberg_klaar" class="top-knop {{% if verberg_klaar %}}actief{{% endif %}}">
            {{% if verberg_klaar %}}👁️ Thuis{{% else %}}🛒 Winkel{{% endif %}}
        </a>
        {{% if not verberg_klaar %}}
        <button type="button" class="top-knop" onclick="document.getElementById('kasten-beheer').classList.toggle('open')">🗄️ Kasten</button>
        {{% endif %}}
    </div>

    {{% if not verberg_klaar %}}
    <div id="kasten-beheer" class="kasten-paneel {{% if beheer_open %}}open{{% endif %}}">
        <h3>🗄️ Eigen kasten &amp; locaties beheren</h3>
        <p class="kasten-uitleg">Gebruik de pijltjes om de volgorde aan te passen (bijv. jouw looproute in de winkel of keuken).</p>
        <form class="toevoegen" action="/kasten/toevoegen" method="POST" style="margin-bottom: 10px;">
            <input type="text" name="naam" class="omschrijving-veld" placeholder="Naam van nieuwe kast (bijv. Kelderkast)..." required>
            <button type="submit" class="btn-boodschappen">Toevoegen</button>
        </form>
        <ul class="kast-beheer-lijst">
            {{% for k in kasten %}}
            <li class="kast-beheer-rij">
                <span class="kast-naam-label">{{{{ k }}}}</span>
                <div class="kast-volgorde-knoppen">
                    <a href="/kasten/verplaats/{{{{ k | urlencode }}}}/omhoog" class="volgorde-btn {{% if loop.first %}}uit{{% endif %}}" title="Omhoog">↑</a>
                    <a href="/kasten/verplaats/{{{{ k | urlencode }}}}/omlaag" class="volgorde-btn {{% if loop.last %}}uit{{% endif %}}" title="Omlaag">↓</a>
                    {{% if k != 'Overig' %}}
                    <a href="/kasten/verwijder/{{{{ k | urlencode }}}}" class="kast-verwijder-btn" title="Verwijder kast (items gaan naar Overig)" onclick="return confirm('Kast {{{{ k | e }}}} verwijderen? Alle producten verhuizen naar Overig.');">
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>
                    </a>
                    {{% else %}}
                    <span class="kast-verwijder-placeholder"></span>
                    {{% endif %}}
                </div>
            </li>
            {{% endfor %}}
        </ul>
    </div>
    {{% endif %}}

    <div class="container">
        <!-- KOLOM 1: BOODSCHAPPENLIJST -->
        <div class="kolom">
            {{% if verberg_klaar %}}
                <form class="toevoegen toevoegen-ajax" data-lijst="boodschappen" action="/toevoegen/boodschappen" method="POST" style="margin-bottom: 15px;">
                    <input type="text" name="aantal" class="aantal-veld" placeholder="1">
                    <input type="text" name="omschrijving" class="omschrijving-veld" placeholder="Product toevoegen..." required autocomplete="off">
                    <button type="submit" class="btn-boodschappen">+</button>
                </form>

                {{% if boodschappen_te_kopen %}}
                    <ul id="winkel-lijst">
                        {{% for item in boodschappen_te_kopen %}}
                        <li class="item-rij">
                            <div class="item-tekst">
                                {{% if item[3] %}}
                                    {{% if item[3].isdigit() %}}
                                        <span class="aantal-knoppen">
                                            <button type="button" class="aantal-ajax" data-url="/aantal/{{{{ item[0] }}}}/min" title="Minder">−</button>
                                            <span class="aantal-waarde">{{{{ item[3] }}}}</span>
                                            <button type="button" class="aantal-ajax" data-url="/aantal/{{{{ item[0] }}}}/plus" title="Meer">+</button>
                                        </span>
                                    {{% else %}}
                                        <span class="aantal-badge">{{{{ item[3] }}}}</span>
                                    {{% endif %}}
                                {{% endif %}}
                                <span class="product-naam">{{{{ item[1] }}}}</span>
                                <button type="button" class="icoon-knop vink-knop wissel-ajax" data-url="/wissel/{{{{ item[0] }}}}" title="Afvinken">
                                    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>
                                </button>
                            </div>
                        </li>
                        {{% endfor %}}
                    </ul>
                {{% else %}}
                    <div id="winkel-lege-melding" class="lege-kast-melding">
                        {{% if verborgen_boodschappen > 0 %}}
                            Alles voor de boodschappen is afgevinkt! 🎉
                        {{% else %}}
                            Boodschappenlijst is leeg!
                        {{% endif %}}
                    </div>
                {{% endif %}}
            {{% else %}}
                <form class="toevoegen toevoegen-ajax" data-lijst="boodschappen" action="/toevoegen/boodschappen" method="POST">
                    <input type="text" name="aantal" class="aantal-veld" placeholder="1">
                    <input type="text" id="product-input" name="omschrijving" class="omschrijving-veld" placeholder="Product..." required autocomplete="off">
                    <select id="kast-select" name="kast" class="kast-veld">
                        {{% for k in kasten %}}
                        <option value="{{{{ k }}}}" {{% if k == actieve_kast %}}selected{{% endif %}}>{{{{ k }}}}</option>
                        {{% endfor %}}
                    </select>
                    <button type="submit" class="btn-boodschappen">+</button>
                </form>

                <div class="live-kast-balk">
                    <button type="button" id="btn-vorige-kast" class="kast-nav-btn" title="Vorige kast">◀ Vorige</button>
                    <div class="live-kast-midden">
                        <span class="kast-badge">🗄️ <span id="live-kast-naam">{{{{ actieve_kast }}}}</span></span>
                    </div>
                    <button type="button" id="btn-volgende-kast" class="kast-nav-btn" title="Volgende kast">Volgende ▶</button>
                </div>

                <div id="kasten-inhoud-container">
                    {{% set kasten_dict = gegroepeerde_boodschappen | default({{}}) %}}
                    {{% for kast in kasten %}}
                        {{% set items = kasten_dict.get(kast, []) %}}
                        <div class="kast-sectie" data-kast="{{{{ kast }}}}">
                            {{% if items %}}
                            <ul>
                                {{% for item in items %}}
                                <li class="item-rij">
                                    <div class="item-tekst {{{{ 'klaar' if item[2] else '' }}}}">
                                        {{% if item[3] %}}
                                            {{% if item[3].isdigit() %}}
                                                <span class="aantal-knoppen">
                                                    <button type="button" class="aantal-ajax" data-url="/aantal/{{{{ item[0] }}}}/min" title="Minder">−</button>
                                                    <span class="aantal-waarde">{{{{ item[3] }}}}</span>
                                                    <button type="button" class="aantal-ajax" data-url="/aantal/{{{{ item[0] }}}}/plus" title="Meer">+</button>
                                                </span>
                                            {{% else %}}
                                                <span class="aantal-badge">{{{{ item[3] }}}}</span>
                                            {{% endif %}}
                                        {{% endif %}}
                                        <span class="product-naam">{{{{ item[1] }}}}</span>
                                        {{% if item[2] %}}
                                        <button type="button" class="icoon-knop undo-knop wissel-ajax" data-url="/wissel/{{{{ item[0] }}}}" title="Terugzetten">
                                            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 5.5 5.5v0a5.5 5.5 0 0 1-5.5 5.5H11"/></svg>
                                        </button>
                                        {{% else %}}
                                        <button type="button" class="icoon-knop vink-knop wissel-ajax" data-url="/wissel/{{{{ item[0] }}}}" title="Afvinken">
                                            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>
                                        </button>
                                        {{% endif %}}
                                    </div>
                                    <div class="acties">
                                        <form action="/wijzig_kast/{{{{ item[0] }}}}" method="POST" style="margin: 0;">
                                            <select name="nieuwe_kast" class="kast-wissel-select" onchange="this.form.submit()" title="Verplaats naar andere kast">
                                                {{% for k in kasten %}}
                                                <option value="{{{{ k }}}}" {{% if k == item[4] %}}selected{{% endif %}}>{{{{ k }}}}</option>
                                                {{% endfor %}}
                                            </select>
                                        </form>
                                        <button type="button" class="icoon-knop verwijder-knop verwijder-ajax" data-url="/verwijder/{{{{ item[0] }}}}" data-confirm="Weet je zeker dat je {{{{ item[1] | e }}}} wilt verwijderen?" title="Verwijderen">
                                            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>
                                        </button>
                                    </div>
                                </li>
                                {{% endfor %}}
                            </ul>
                            {{% else %}}
                            <div class="lege-kast-melding">
                                Nog niets in {{{{ kast }}}}. Typ hierboven om iets toe te voegen!
                            </div>
                            {{% endif %}}
                        </div>
                    {{% endfor %}}
                </div>
            {{% endif %}}
        </div>

        <!-- KOLOM 2: TAKENLIJST -->
        <div class="kolom">
            <h2>
                <span>📋 Takenlijst</span>
            </h2>
            <form class="toevoegen toevoegen-ajax" data-lijst="taken" action="/toevoegen/taken" method="POST">
                <input type="text" name="omschrijving" class="omschrijving-veld" placeholder="Nieuwe taak..." required autocomplete="off">
                <button type="button" class="btn-taken toevoegen-knop">+</button>
            </form>
            <ul id="taken-lijst">
                {{% for item in taken %}}
                <li class="item-rij">
                    <div class="item-tekst">
                        <span>{{{{ item[1] }}}}</span>
                    </div>
                    <div class="acties">
                        <button type="button" class="taak-volgorde-btn taak-omhoog taak-verplaats-ajax" data-url="/taken/verplaats/{{{{ item[0] }}}}/omhoog" data-richting="omhoog" title="Omhoog">↑</button>
                        <button type="button" class="taak-volgorde-btn taak-omlaag taak-verplaats-ajax" data-url="/taken/verplaats/{{{{ item[0] }}}}/omlaag" data-richting="omlaag" title="Omlaag">↓</button>
                        <button type="button" class="icoon-knop verwijder-knop verwijder-ajax" data-url="/verwijder/{{{{ item[0] }}}}" data-confirm="Weet je zeker dat je deze taak wilt verwijderen?" title="Verwijderen">
                            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>
                        </button>
                    </div>
                </li>
                {{% else %}}
                <li class="item-rij lege-taken-rij" style="color: #888; justify-content: center;">Geen openstaande taken!</li>
                {{% endfor %}}
            </ul>
        </div>
    </div>

    {{% if not verberg_klaar %}}
    <script>
        const bekendeKasten = {{{{ bekende_kasten | default({{}}) | tojson }}}};
        const productInput = document.getElementById('product-input');
        const kastSelect = document.getElementById('kast-select');
        const liveKastNaam = document.getElementById('live-kast-naam');
        const btnVorigeKast = document.getElementById('btn-vorige-kast');
        const btnVolgendeKast = document.getElementById('btn-volgende-kast');
        const kastSecties = document.querySelectorAll('.kast-sectie');

        let handmatigGekozen = false;

        function slaActieveKastOp(kastNaam) {{
            fetch('/set_actieve_kast', {{
                method: 'POST',
                headers: {{ 'Content-Type': 'application/json' }},
                body: JSON.stringify({{ kast: kastNaam }})
            }}).catch(() => {{}});
        }}

        function updateLiveKastWeergave() {{
            const geselecteerdeKast = kastSelect.value;
            liveKastNaam.textContent = geselecteerdeKast;
            kastSecties.forEach(sectie => {{
                sectie.style.display = (sectie.dataset.kast === geselecteerdeKast) ? 'block' : 'none';
            }});
        }}

        updateLiveKastWeergave();

        function wisselKast(stap) {{
            const totaal = kastSelect.options.length;
            if (totaal === 0) return;
            kastSelect.selectedIndex = (kastSelect.selectedIndex + stap + totaal) % totaal;
            handmatigGekozen = true;
            slaActieveKastOp(kastSelect.value);
            updateLiveKastWeergave();
        }}

        btnVorigeKast.addEventListener('click', () => wisselKast(-1));
        btnVolgendeKast.addEventListener('click', () => wisselKast(1));

        kastSelect.addEventListener('change', () => {{
            handmatigGekozen = true;
            slaActieveKastOp(kastSelect.value);
            updateLiveKastWeergave();
        }});

        productInput.addEventListener('input', () => {{
            const naam = productInput.value.trim().toLowerCase();

            if (naam === "") {{
                handmatigGekozen = false;
                return;
            }}

            if (handmatigGekozen) return;

            let gevondenKast = bekendeKasten[naam];
            if (!gevondenKast) {{
                const mogelijkeMatch = Object.keys(bekendeKasten)
                    .filter(product => product.startsWith(naam) || product.includes(naam))
                    .sort((a, b) => a.length - b.length)[0];
                if (mogelijkeMatch) {{
                    gevondenKast = bekendeKasten[mogelijkeMatch];
                }}
            }}

            if (gevondenKast && kastSelect.value !== gevondenKast) {{
                kastSelect.value = gevondenKast;
                slaActieveKastOp(gevondenKast);
                updateLiveKastWeergave();
            }}
        }});
    </script>
    {{% endif %}}

    <script>
        const isWinkelModus = {{{{ verberg_klaar | default(false) | tojson }}}};
        const alleKasten = {{{{ kasten | default([]) | tojson }}}};
        const VINK_SVG = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>';
        const UNDO_SVG = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 5.5 5.5v0a5.5 5.5 0 0 1-5.5 5.5H11"/></svg>';
        const VERWIJDER_SVG = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>';

        function maakAantalElement(id, aantal) {{
            if (!aantal) return null;
            if (/^[0-9]+$/.test(aantal)) {{
                const span = document.createElement('span');
                span.className = 'aantal-knoppen';

                const minBtn = document.createElement('button');
                minBtn.type = 'button';
                minBtn.className = 'aantal-ajax';
                minBtn.dataset.url = `/aantal/${{id}}/min`;
                minBtn.title = 'Minder';
                minBtn.textContent = '−';

                const valSpan = document.createElement('span');
                valSpan.className = 'aantal-waarde';
                valSpan.textContent = aantal;

                const plusBtn = document.createElement('button');
                plusBtn.type = 'button';
                plusBtn.className = 'aantal-ajax';
                plusBtn.dataset.url = `/aantal/${{id}}/plus`;
                plusBtn.title = 'Meer';
                plusBtn.textContent = '+';

                span.append(minBtn, valSpan, plusBtn);
                return span;
            }}
            const badge = document.createElement('span');
            badge.className = 'aantal-badge';
            badge.textContent = aantal;
            return badge;
        }}

        function maakBoodschapRij(item, metActies) {{
            const li = document.createElement('li');
            li.className = 'item-rij';

            const tekstDiv = document.createElement('div');
            tekstDiv.className = 'item-tekst';

            const aantalEl = maakAantalElement(item.id, item.aantal);
            if (aantalEl) tekstDiv.appendChild(aantalEl);

            const naamSpan = document.createElement('span');
            naamSpan.className = 'product-naam';
            naamSpan.textContent = item.omschrijving;

            const vinkBtn = document.createElement('button');
            vinkBtn.type = 'button';
            vinkBtn.className = 'icoon-knop vink-knop wissel-ajax';
            vinkBtn.dataset.url = `/wissel/${{item.id}}`;
            vinkBtn.title = 'Afvinken';
            vinkBtn.innerHTML = VINK_SVG;

            tekstDiv.append(naamSpan, vinkBtn);
            li.appendChild(tekstDiv);

            if (metActies) {{
                const actiesDiv = document.createElement('div');
                actiesDiv.className = 'acties';

                const form = document.createElement('form');
                form.action = `/wijzig_kast/${{item.id}}`;
                form.method = 'POST';
                form.style.margin = '0';

                const select = document.createElement('select');
                select.name = 'nieuwe_kast';
                select.className = 'kast-wissel-select';
                select.title = 'Verplaats naar andere kast';
                select.addEventListener('change', () => form.submit());

                alleKasten.forEach(k => {{
                    const opt = document.createElement('option');
                    opt.value = k;
                    opt.textContent = k;
                    if (k === item.kast) opt.selected = true;
                    select.appendChild(opt);
                }});
                form.appendChild(select);

                const delBtn = document.createElement('button');
                delBtn.type = 'button';
                delBtn.className = 'icoon-knop verwijder-knop verwijder-ajax';
                delBtn.dataset.url = `/verwijder/${{item.id}}`;
                delBtn.dataset.confirm = `Weet je zeker dat je ${{item.omschrijving}} wilt verwijderen?`;
                delBtn.title = 'Verwijderen';
                delBtn.innerHTML = VERWIJDER_SVG;

                actiesDiv.append(form, delBtn);
                li.appendChild(actiesDiv);
            }}
            return li;
        }}

        function maakTaakRij(item) {{
            const li = document.createElement('li');
            li.className = 'item-rij';

            const tekstDiv = document.createElement('div');
            tekstDiv.className = 'item-tekst';

            const naamSpan = document.createElement('span');
            naamSpan.textContent = item.omschrijving;
            tekstDiv.appendChild(naamSpan);

            const actiesDiv = document.createElement('div');
            actiesDiv.className = 'acties';

            const omhoogBtn = document.createElement('button');
            omhoogBtn.type = 'button';
            omhoogBtn.className = 'taak-volgorde-btn taak-omhoog taak-verplaats-ajax';
            omhoogBtn.dataset.url = `/taken/verplaats/${{item.id}}/omhoog`;
            omhoogBtn.dataset.richting = 'omhoog';
            omhoogBtn.title = 'Omhoog';
            omhoogBtn.textContent = '↑';

            const omlaagBtn = document.createElement('button');
            omlaagBtn.type = 'button';
            omlaagBtn.className = 'taak-volgorde-btn taak-omlaag taak-verplaats-ajax';
            omlaagBtn.dataset.url = `/taken/verplaats/${{item.id}}/omlaag`;
            omlaagBtn.dataset.richting = 'omlaag';
            omlaagBtn.title = 'Omlaag';
            omlaagBtn.textContent = '↓';

            const delBtn = document.createElement('button');
            delBtn.type = 'button';
            delBtn.className = 'icoon-knop verwijder-knop verwijder-ajax';
            delBtn.dataset.url = `/verwijder/${{item.id}}`;
            delBtn.dataset.confirm = 'Weet je zeker dat je deze taak wilt verwijderen?';
            delBtn.title = 'Verwijderen';
            delBtn.innerHTML = VERWIJDER_SVG;

            actiesDiv.append(omhoogBtn, omlaagBtn, delBtn);
            li.append(tekstDiv, actiesDiv);
            return li;
        }}

        async function verstuurToevoegenForm(form) {{
            const omschrInput = form.querySelector('input[name="omschrijving"]');
            const aantalInput = form.querySelector('input[name="aantal"]');
            const kastInput = form.querySelector('select[name="kast"]');

            const omschrijving = (omschrInput ? omschrInput.value : '').trim();
            if (!omschrijving) return;

            const aantal = aantalInput ? (aantalInput.value.trim() || '1') : null;
            const kast = kastInput ? kastInput.value : 'Overig';
            const payload = {{
                omschrijving: omschrijving,
                aantal: aantalInput ? aantalInput.value.trim() : '',
                kast: kastInput ? kastInput.value : ''
            }};

            const scrollY = window.scrollY;
            if (omschrInput) {{
                omschrInput.blur();
                omschrInput.value = '';
            }}
            if (aantalInput) {{
                aantalInput.blur();
                aantalInput.value = '';
            }}

            const tijdelijkItem = {{
                id: 'tmp-' + Date.now(),
                omschrijving: omschrijving,
                aantal: aantal,
                kast: kast
            }};

            let gemaakteRij = null;
            if (form.dataset.lijst === 'taken') {{
                const takenLijst = document.getElementById('taken-lijst');
                const legeRij = takenLijst.querySelector('.lege-taken-rij');
                if (legeRij) legeRij.remove();
                gemaakteRij = maakTaakRij(tijdelijkItem);
                takenLijst.prepend(gemaakteRij);
            }} else if (isWinkelModus) {{
                let winkelLijst = document.getElementById('winkel-lijst');
                if (!winkelLijst) {{
                    winkelLijst = document.createElement('ul');
                    winkelLijst.id = 'winkel-lijst';
                    const melding = form.parentElement.querySelector('.lege-kast-melding');
                    if (melding) {{
                        melding.replaceWith(winkelLijst);
                    }} else {{
                        form.parentElement.appendChild(winkelLijst);
                    }}
                }}
                gemaakteRij = maakBoodschapRij(tijdelijkItem, false);
                winkelLijst.prepend(gemaakteRij);
            }} else {{
                const sectie = Array.from(document.querySelectorAll('.kast-sectie'))
                    .find(s => s.dataset.kast === kast);
                if (sectie) {{
                    let ul = sectie.querySelector('ul');
                    if (!ul) {{
                        ul = document.createElement('ul');
                        const melding = sectie.querySelector('.lege-kast-melding');
                        if (melding) {{
                            melding.replaceWith(ul);
                        }} else {{
                            sectie.appendChild(ul);
                        }}
                    }}
                    gemaakteRij = maakBoodschapRij(tijdelijkItem, true);
                    ul.prepend(gemaakteRij);
                }}
                if (typeof bekendeKasten !== 'undefined' && kast) {{
                    bekendeKasten[omschrijving.toLowerCase()] = kast;
                }}
                if (typeof handmatigGekozen !== 'undefined') {{
                    handmatigGekozen = false;
                }}
            }}

            requestAnimationFrame(() => {{
                window.scrollTo(0, scrollY);
            }});

            try {{
                const res = await fetch(form.action, {{
                    method: 'POST',
                    credentials: 'same-origin',
                    headers: {{
                        'Content-Type': 'application/json',
                        'X-Requested-With': 'XMLHttpRequest'
                    }},
                    body: JSON.stringify(payload)
                }});
                if (!res.ok) return;
                const data = await res.json();
                if (data.ok && data.item && gemaakteRij) {{
                    const echteRij = form.dataset.lijst === 'taken'
                        ? maakTaakRij(data.item)
                        : maakBoodschapRij(data.item, !isWinkelModus);
                    gemaakteRij.replaceWith(echteRij);
                }}
            }} catch {{}}
        }}

        document.addEventListener('submit', (e) => {{
            const form = e.target.closest('form.toevoegen-ajax');
            if (!form) return;
            e.preventDefault();
            verstuurToevoegenForm(form);
        }});

        document.addEventListener('click', (e) => {{
            const toevoegKnop = e.target.closest('.toevoegen-knop');
            if (toevoegKnop) {{
                e.preventDefault();
                const form = toevoegKnop.closest('form.toevoegen-ajax');
                if (form) verstuurToevoegenForm(form);
                return;
            }}

            const wisselKnop = e.target.closest('.wissel-ajax');
            if (wisselKnop) {{
                e.preventDefault();
                const url = wisselKnop.dataset.url;
                const rij = wisselKnop.closest('li.item-rij');
                const itemTekst = rij.querySelector('.item-tekst');
                const wasKlaar = itemTekst.classList.contains('klaar');
                const wordtKlaar = !wasKlaar;

                if (isWinkelModus && wordtKlaar) {{
                    const ul = rij.parentElement;
                    rij.remove();
                    if (ul && ul.children.length === 0) {{
                        const melding = document.createElement('div');
                        melding.className = 'lege-kast-melding';
                        melding.textContent = 'Alles voor de boodschappen is afgevinkt! 🎉';
                        ul.replaceWith(melding);
                    }}
                }} else {{
                    itemTekst.classList.toggle('klaar', wordtKlaar);
                    if (wordtKlaar) {{
                        wisselKnop.classList.remove('vink-knop');
                        wisselKnop.classList.add('undo-knop');
                        wisselKnop.title = 'Terugzetten';
                        wisselKnop.innerHTML = UNDO_SVG;
                    }} else {{
                        wisselKnop.classList.remove('undo-knop');
                        wisselKnop.classList.add('vink-knop');
                        wisselKnop.title = 'Afvinken';
                        wisselKnop.innerHTML = VINK_SVG;
                    }}
                }}

                fetch(url, {{
                    method: 'POST',
                    credentials: 'same-origin',
                    headers: {{ 'X-Requested-With': 'XMLHttpRequest' }}
                }}).catch(() => {{}});
                return;
            }}

            const aantalKnop = e.target.closest('.aantal-ajax');
            if (aantalKnop) {{
                e.preventDefault();
                const url = aantalKnop.dataset.url;
                const waardeSpan = aantalKnop.parentElement.querySelector('.aantal-waarde');
                const huidig = parseInt(waardeSpan.textContent, 10) || 1;
                const nieuw = url.endsWith('/plus') ? huidig + 1 : Math.max(1, huidig - 1);
                waardeSpan.textContent = nieuw;

                fetch(url, {{
                    method: 'POST',
                    credentials: 'same-origin',
                    headers: {{ 'X-Requested-With': 'XMLHttpRequest' }}
                }}).catch(() => {{}});
                return;
            }}

            const verplaatsTaakKnop = e.target.closest('.taak-verplaats-ajax');
            if (verplaatsTaakKnop) {{
                e.preventDefault();
                const rij = verplaatsTaakKnop.closest('li.item-rij');
                const richting = verplaatsTaakKnop.dataset.richting;

                if (richting === 'omhoog' && rij.previousElementSibling) {{
                    rij.parentElement.insertBefore(rij, rij.previousElementSibling);
                }} else if (richting === 'omlaag' && rij.nextElementSibling) {{
                    rij.parentElement.insertBefore(rij.nextElementSibling, rij);
                }} else {{
                    return;
                }}

                fetch(verplaatsTaakKnop.dataset.url, {{
                    method: 'POST',
                    credentials: 'same-origin',
                    headers: {{ 'X-Requested-With': 'XMLHttpRequest' }}
                }}).catch(() => {{}});
                return;
            }}

            const verwijderKnop = e.target.closest('.verwijder-ajax');
            if (verwijderKnop) {{
                e.preventDefault();
                const bericht = verwijderKnop.dataset.confirm;
                if (bericht && !confirm(bericht)) return;

                const url = verwijderKnop.dataset.url;
                const rij = verwijderKnop.closest('li.item-rij');
                const ul = rij.parentElement;
                rij.remove();

                if (ul && ul.children.length === 0) {{
                    if (ul.id === 'taken-lijst') {{
                        const legeRij = document.createElement('li');
                        legeRij.className = 'item-rij lege-taken-rij';
                        legeRij.style.cssText = 'color: #888; justify-content: center;';
                        legeRij.textContent = 'Geen openstaande taken!';
                        ul.appendChild(legeRij);
                    }} else {{
                        const sectie = ul.closest('.kast-sectie');
                        const kastNaam = sectie ? sectie.dataset.kast : 'deze kast';
                        const melding = document.createElement('div');
                        melding.className = 'lege-kast-melding';
                        melding.textContent = `Nog niets in ${{kastNaam}}. Typ hierboven om iets toe te voegen!`;
                        ul.replaceWith(melding);
                    }}
                }}

                fetch(url, {{
                    method: 'POST',
                    credentials: 'same-origin',
                    headers: {{ 'X-Requested-With': 'XMLHttpRequest' }}
                }}).catch(() => {{}});
            }}
        }});
    </script>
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
        fout = "Onjuist wachtwoord, probeer opnieuw."
    return render_template_string(LOGIN_TEMPLATE, fout=fout)


@app.route("/wissel_verberg_klaar")
@login_vereist
def wissel_verberg_klaar():
    session["verberg_klaar"] = not session.get("verberg_klaar", False)
    return redirect(url_for("index"))


@app.route("/set_actieve_kast", methods=["POST"])
@login_vereist
def set_actieve_kast():
    data = request.get_json(silent=True) or {}
    if data.get("kast"):
        session["actieve_kast"] = data["kast"]
    return {"ok": True}


@app.route("/")
@login_vereist
def index():
    beheer_open = request.args.get("beheer") == "1"
    verberg_klaar = session.get("verberg_klaar", False)

    with get_db() as conn:
        c = conn.cursor()
        kasten = haal_kasten_op(c)

        actieve_kast = session.get("actieve_kast")
        if not actieve_kast or actieve_kast not in kasten:
            actieve_kast = kasten[0] if kasten else "Overig"

        c.execute("SELECT id, omschrijving FROM items WHERE lijst = 'taken' ORDER BY volgorde DESC, id DESC")
        taken = c.fetchall()

        c.execute("SELECT id, omschrijving, klaar, aantal, kast FROM items WHERE lijst = 'boodschappen' ORDER BY id DESC")
        alle_boodschappen = c.fetchall()

        c.execute("SELECT product_naam, kast FROM product_kasten")
        bekende_kasten = dict(c.fetchall())

    verborgen_boodschappen = sum(1 for item in alle_boodschappen if item[2])
    boodschappen = [item for item in alle_boodschappen if not item[2]] if verberg_klaar else alle_boodschappen

    gegroepeerd = {k: [] for k in kasten}
    for item in boodschappen:
        kast_naam = item[4] if item[4] in gegroepeerd else "Overig"
        gegroepeerd.setdefault(kast_naam, []).append(item)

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
        verborgen_boodschappen=verborgen_boodschappen,
    )


@app.route("/kasten/toevoegen", methods=["POST"])
@login_vereist
def kast_toevoegen():
    naam = request.form.get("naam", "").strip()
    if naam:
        with get_db() as conn:
            c = conn.cursor()
            kasten = haal_kasten_op(c)
            if naam not in kasten:
                idx = kasten.index("Overig") if "Overig" in kasten else len(kasten)
                kasten.insert(idx, naam)
                c.execute("INSERT OR IGNORE INTO kasten (naam, volgorde) VALUES (?, ?)", (naam, 0))
                c.executemany(
                    "UPDATE kasten SET volgorde = ? WHERE naam = ?",
                    [(pos, k_naam) for pos, k_naam in enumerate(kasten)],
                )
                conn.commit()
    return redirect(url_for("index", beheer=1))


@app.route("/kasten/verplaats/<path:naam>/<richting>")
@login_vereist
def kast_verplaatsen(naam, richting):
    with get_db() as conn:
        c = conn.cursor()
        kasten = haal_kasten_op(c)
        if naam in kasten:
            idx = kasten.index(naam)
            if richting == "omhoog" and idx > 0:
                kasten[idx], kasten[idx - 1] = kasten[idx - 1], kasten[idx]
            elif richting == "omlaag" and idx < len(kasten) - 1:
                kasten[idx], kasten[idx + 1] = kasten[idx + 1], kasten[idx]
            c.executemany(
                "UPDATE kasten SET volgorde = ? WHERE naam = ?",
                [(pos, k_naam) for pos, k_naam in enumerate(kasten)],
            )
            conn.commit()
    return redirect(url_for("index", beheer=1))


@app.route("/kasten/verwijder/<path:naam>")
@login_vereist
def kast_verwijderen(naam):
    if naam and naam != "Overig":
        with get_db() as conn:
            c = conn.cursor()
            c.execute("DELETE FROM kasten WHERE naam = ?", (naam,))
            c.execute("UPDATE items SET kast = 'Overig' WHERE kast = ?", (naam,))
            c.execute("UPDATE product_kasten SET kast = 'Overig' WHERE kast = ?", (naam,))
            conn.commit()
    return redirect(url_for("index", beheer=1))


@app.route("/toevoegen/<lijst>", methods=["POST"])
@login_vereist
def toevoegen(lijst):
    data = request.get_json(silent=True) or {}
    omschrijving = (data.get("omschrijving") if data else request.form.get("omschrijving", "")).strip()
    nieuw_item = None
    if omschrijving and lijst in ("taken", "boodschappen"):
        with get_db() as conn:
            c = conn.cursor()
            if lijst == "boodschappen":
                ruw_aantal = data.get("aantal", "") if data else request.form.get("aantal", "")
                aantal = ruw_aantal.strip() or "1"
                form_kast = data.get("kast") if data else request.form.get("kast")
                if form_kast:
                    kast = form_kast
                    session["actieve_kast"] = kast
                    c.execute(
                        "INSERT OR REPLACE INTO product_kasten (product_naam, kast) VALUES (?, ?)",
                        (omschrijving.lower(), kast),
                    )
                else:
                    c.execute("SELECT kast FROM product_kasten WHERE product_naam = ?", (omschrijving.lower(),))
                    rij = c.fetchone()
                    kast = rij[0] if rij else "Overig"
                volgorde = 0
            else:
                aantal, kast = None, None
                c.execute("SELECT COALESCE(MAX(volgorde), 0) + 1 FROM items WHERE lijst = 'taken'")
                volgorde = c.fetchone()[0]

            c.execute(
                "INSERT INTO items (lijst, omschrijving, aantal, kast, volgorde) VALUES (?, ?, ?, ?, ?)",
                (lijst, omschrijving, aantal, kast, volgorde),
            )
            nieuw_item = {
                "id": c.lastrowid,
                "omschrijving": omschrijving,
                "aantal": aantal,
                "kast": kast,
            }
            conn.commit()
    if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"ok": True, "item": nieuw_item})
    return redirect(url_for("index"))


@app.route("/wijzig_kast/<int:item_id>", methods=["POST"])
@login_vereist
def wijzig_kast(item_id):
    nieuwe_kast = request.form.get("nieuwe_kast")
    with get_db() as conn:
        c = conn.cursor()
        if nieuwe_kast in haal_kasten_op(c):
            c.execute("SELECT omschrijving FROM items WHERE id = ?", (item_id,))
            rij = c.fetchone()
            c.execute("UPDATE items SET kast = ? WHERE id = ?", (nieuwe_kast, item_id))
            if rij and rij[0]:
                c.execute(
                    "INSERT OR REPLACE INTO product_kasten (product_naam, kast) VALUES (?, ?)",
                    (rij[0].strip().lower(), nieuwe_kast),
                )
            conn.commit()
    return redirect(url_for("index"))


@app.route("/aantal/<int:item_id>/<actie>", methods=["GET", "POST"])
@login_vereist
def aantal_wijzigen(item_id, actie):
    nieuw = None
    with get_db() as conn:
        c = conn.cursor()
        c.execute("SELECT aantal, kast FROM items WHERE id = ?", (item_id,))
        rij = c.fetchone()
        if rij and rij[0] and rij[0].isdigit():
            if rij[1]:
                session["actieve_kast"] = rij[1]
            huidig = int(rij[0])
            nieuw = huidig + 1 if actie == "plus" else max(1, huidig - 1) if actie == "min" else huidig
            c.execute("UPDATE items SET aantal = ? WHERE id = ?", (str(nieuw), item_id))
            conn.commit()
    if request.method == "POST" or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"ok": True, "aantal": str(nieuw) if nieuw is not None else None})
    return redirect(url_for("index"))


@app.route("/wissel/<int:item_id>", methods=["GET", "POST"])
@login_vereist
def wissel(item_id):
    nieuwe_status = 0
    with get_db() as conn:
        c = conn.cursor()
        c.execute("SELECT lijst, kast, klaar FROM items WHERE id = ?", (item_id,))
        rij = c.fetchone()
        if rij:
            if rij[0] == "boodschappen" and rij[1]:
                session["actieve_kast"] = rij[1]
            nieuwe_status = 1 - rij[2]
            c.execute("UPDATE items SET klaar = ? WHERE id = ?", (nieuwe_status, item_id))
            conn.commit()
    if request.method == "POST" or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"ok": True, "klaar": nieuwe_status})
    return redirect(url_for("index"))


@app.route("/taken/verplaats/<int:item_id>/<richting>", methods=["POST"])
@login_vereist
def taak_verplaatsen(item_id, richting):
    with get_db() as conn:
        c = conn.cursor()
        c.execute("SELECT id FROM items WHERE lijst = 'taken' ORDER BY volgorde DESC, id DESC")
        taak_ids = [r[0] for r in c.fetchall()]

        if item_id in taak_ids:
            idx = taak_ids.index(item_id)
            if richting == "omhoog" and idx > 0:
                taak_ids[idx], taak_ids[idx - 1] = taak_ids[idx - 1], taak_ids[idx]
            elif richting == "omlaag" and idx < len(taak_ids) - 1:
                taak_ids[idx], taak_ids[idx + 1] = taak_ids[idx + 1], taak_ids[idx]

            totaal = len(taak_ids)
            c.executemany(
                "UPDATE items SET volgorde = ? WHERE id = ?",
                [(totaal - pos, t_id) for pos, t_id in enumerate(taak_ids)],
            )
            conn.commit()
    return jsonify({"ok": True})


@app.route("/verwijder/<int:item_id>", methods=["GET", "POST"])
@login_vereist
def verwijder(item_id):
    with get_db() as conn:
        c = conn.cursor()
        c.execute("SELECT lijst, kast FROM items WHERE id = ?", (item_id,))
        rij = c.fetchone()
        if rij and rij[0] == "boodschappen" and rij[1]:
            session["actieve_kast"] = rij[1]
        c.execute("DELETE FROM items WHERE id = ?", (item_id,))
        conn.commit()
    if request.method == "POST" or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"ok": True})
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)
