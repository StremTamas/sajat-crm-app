import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import math
import os
import random
import re
import smtplib
import socket
import time
import base64

from google.oauth2.service_account import Credentials
import gspread
import pandas as pd
import psycopg2
from psycopg2.extras import RealDictCursor
import streamlit as st

try:
    import dns.resolver

    HAS_DNSPYTHON = True
except ImportError:
    HAS_DNSPYTHON = False

# ==========================================
# 1. OLDAL BEÁLLÍTÁSAI ÉS STÍLUS
# ==========================================
st.set_page_config(
    page_title="Alfa Arrabona CRM",
    page_icon="💼",
    layout="wide",
    initial_sidebar_state="auto",
)

st.markdown(
    """
    <style>
    .stApp {
        background-color: #f8f9fa;
    }
    section[data-testid="stSidebar"] {
        background-color: #0f172a !important;
    }
    @media (min-width: 768px) {
        section[data-testid="stSidebar"][aria-expanded="true"] {
            min-width: 290px !important;
            max-width: 290px !important;
        }
        section[data-testid="stSidebar"] > div:first-child {
            padding-left: 1rem !important;
            padding-right: 1rem !important;
        }
    }
    section[data-testid="stSidebar"] * {
        color: #ffffff !important;
    }
    section[data-testid="stSidebar"] button {
        background-color: #334155 !important;
        color: #ffffff !important;
        border: 1px solid #475569 !important;
        border-radius: 6px !important;
    }
    section[data-testid="stSidebar"] button:hover {
        background-color: #475569 !important;
    }
    .main button {
        color: #0f172a !important;
        font-weight: bold !important;
    }
    .new-lead-card {
        background: linear-gradient(135deg, #7c3aed 0%, #a855f7 100%);
        color: white;
        padding: 15px 20px;
        border-radius: 10px;
        font-weight: bold;
        font-size: 16px;
        margin-bottom: 20px;
        box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1);
    }
    .red-alert-box {
        background-color: #ffe5e5;
        border-left: 5px solid #ff4b4b;
        padding: 15px;
        border-radius: 5px;
        margin-bottom: 10px;
        color: #900000;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

SMTP_SERVER = "smtp.gmail.com"
SMTP_PORT = 465
SENDER_EMAIL = "arrabonainsurance@gmail.com"
SENDER_NAME = "Insurance Arrabona"
SENDER_PASSWORD = "aqzs okrl jewl ypdw"

# --- CRM ÉS E-MAIL KÉPEK LINKEI ---
CRM_LOGO_PATH = "arrabona_logo.png"  # Ha feltöltöd a GitHub repóba az assets mappába
CRM_LOGO_URL = ""  # Vagy ide illeszthetsz egy publikus kép URL-t
LOGO_URL = "https://lh3.googleusercontent.com/d/IDE_JON_A_LOGO_ID"
PORTRAIT_URL = "https://lh3.googleusercontent.com/d/IDE_JON_AZ_ARCKEP_ID"

# --- GOOGLE SHEET AZONOSÍTÓK ---
CRM_BEALLITASOK_SHEET_ID = "1XwKnEFG5w7y0iFhBksiwQn62E3pLQBv0UwK_258T4Ng"

RECRUITMENT_FORM_SPREADSHEET_ID = (
    "1hlFrgfdUDANg1m2gIA6w_10kI5ODQ_TIw8v9-WmYf-g"
)
POSSIBLE_FORM_SHEETS = [
    "Form Responses 1",
    "Űrlapválaszok 1",
    "Form-válaszok 1",
    "Válaszok",
]


# ==========================================
# HELPER: E-MAIL CÍM VALIDÁLÁS (SZINTAXIS + ELÍRÁS + DNS/MX)
# ==========================================
_DOMAIN_CACHE = {}

GYAKORI_ELIRASOK = {
    "gmail.hu": "valószínűleg gmail.com",
    "gmai.com": "valószínűleg gmail.com",
    "gmal.com": "valószínűleg gmail.com",
    "gmial.com": "valószínűleg gmail.com",
    "gmail.co": "valószínűleg gmail.com",
    "freemail.com": "valószínűleg freemail.hu",
    "fremail.hu": "valószínűleg freemail.hu",
    "citromail.com": "valószínűleg citromail.hu",
    "citromal.hu": "valószínűleg citromail.hu",
    "t-online.com": "valószínűleg t-online.hu",
    "indamail.com": "valószínűleg indamail.hu",
}


def validate_email_address(raw_email):
    if not raw_email:
        return False, "", "Üres e-mail cím"

    email_str = str(raw_email).strip().lower()
    email_str = re.sub(r"\s+", "", email_str)

    if email_str.count("@") != 1:
        return False, email_str, "Hiányzó vagy több '@' jel"

    local_part, domain = email_str.split("@", 1)

    if not local_part or not domain or "." not in domain:
        return False, email_str, "Hiányos felhasználónév vagy domain"

    if (
        ".." in email_str
        or local_part.startswith(".")
        or local_part.endswith(".")
    ):
        return False, email_str, "Hibás pontozás a címben"

    if not re.match(r"^[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}$", email_str):
        return (
            False,
            email_str,
            "Érvénytelen karakter (pl. ékezet vagy speciális jel)",
        )

    if domain in GYAKORI_ELIRASOK:
        return (
            False,
            email_str,
            f"Elgépelt domain ({GYAKORI_ELIRASOK[domain]})",
        )

    if domain in _DOMAIN_CACHE:
        mx_ok, mx_reason = _DOMAIN_CACHE[domain]
        return mx_ok, email_str, mx_reason

    try:
        if HAS_DNSPYTHON:
            resolver = dns.resolver.Resolver()
            resolver.lifetime = 5.0
            answers = resolver.resolve(domain, "MX")
            if answers:
                _DOMAIN_CACHE[domain] = (True, "OK")
                return True, email_str, "OK"
            else:
                _DOMAIN_CACHE[domain] = (False, "Nincs MX levelezőszerver")
                return False, email_str, "Nincs MX levelezőszerver"
        else:
            socket.getaddrinfo(domain, None)
            _DOMAIN_CACHE[domain] = (True, "OK")
            return True, email_str, "OK"
    except Exception:
        _DOMAIN_CACHE[domain] = (False, "Nem létező domain / nincs MX rekord")
        return False, email_str, "Nem létező domain / nincs MX rekord"


def format_phone_for_dialing(phone_raw):
    if not phone_raw:
        return ""
    cleaned = re.sub(r"[^\d+]", "", str(phone_raw))
    if cleaned.startswith("06"):
        cleaned = "+36" + cleaned[2:]
    return f"tel:{cleaned}"


def calculate_sla_status(row, sla_hours):
    status = row.get("status")
    assigned_at = row.get("assigned_at")

    if status == "Kiosztva" and pd.notna(assigned_at):
        elapsed_hours = (
            datetime.datetime.now() - pd.to_datetime(assigned_at)
        ).total_seconds() / 3600
        if elapsed_hours >= sla_hours:
            return f"🚨 Késésben ({sla_hours}h+)"
        else:
            return f"⏳ Folyamatban (<{sla_hours}h)"
    elif status == "Új":
        return "🆕 Még nincs kiosztva"
    else:
        return "✅ Kezelve"


# --- ADATBÁZIS CSATLAKOZÁS (POSTGRESQL / SUPABASE) ---
def get_db_connection():
    if "DATABASE_URL" not in st.secrets:
        st.error("⛔ Hiányzik a DATABASE_URL a Streamlit Secrets legfelső sorából!")
        st.stop()
    try:
        conn = psycopg2.connect(
            st.secrets["DATABASE_URL"], cursor_factory=RealDictCursor
        )
        return conn
    except Exception as e:
        st.error(f"❌ Részletes adatbázis csatlakozási hiba: {e}")
        st.stop()


def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            username VARCHAR(255) UNIQUE NOT NULL,
            password VARCHAR(255) NOT NULL,
            name VARCHAR(255) NOT NULL,
            role VARCHAR(100) NOT NULL,
            manager_id INTEGER,
            is_active INTEGER DEFAULT 1
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS leads (
            id SERIAL PRIMARY KEY,
            client_name VARCHAR(255) NOT NULL,
            phone VARCHAR(100),
            email VARCHAR(255),
            address TEXT,
            contact_person VARCHAR(255),
            source VARCHAR(255),
            status VARCHAR(100) DEFAULT 'Új',
            assigned_manager_id INTEGER,
            assigned_advisor_id INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            assigned_at TIMESTAMP,
            notes TEXT
        )
    """)

    cursor.execute(
        "SELECT COUNT(*) AS cnt FROM users WHERE username = %s", ("admin",)
    )
    res = cursor.fetchone()
    if res["cnt"] == 0:
        cursor.execute("""
            INSERT INTO users (username, password, name, role, is_active)
            VALUES ('admin', 'admin123', 'Strem Tamás', 'Igazgató', 1)
        """)
    conn.commit()
    conn.close()


init_db()

# ==========================================
# 2. HIVATALOS ADATFORRÁSOK
# ==========================================
SHEET_SOURCES = [
    {
        "name": "Kivitelezői felelősség-biztosítás felülvizsgálat",
        "id": "16fqyYxBvgG74a1HNrhX6aIaKHF2xDjc4AhzeQgPWGRQ",
        "cooldown_days": 30,
    },
    {
        "name": "Vállalkozói Felmérés Válaszok",
        "id": "1BGe4tQCN-KRIXaONivmqflyrQtXiJ4ozGr4L9LgOPZs",
        "cooldown_days": 30,
    },
    {
        "name": "Ügyfél Évfordulók",
        "id": "1mFO7kg_JXVLbzSA2r7_gqRRLqhpXyaiUgvlCg-EoxHY",
        "condition_col": "felülvizsgálat",
        "condition_val": "igen",
        "cooldown_days": 30,
    },
    {
        "name": "VIG B2B Ügyfélklub Adatbázis",
        "id": "1l3_asDDKdePuZjoFBBV7hiG4EzpBHKy3Rc467yt2uTc",
        "cooldown_days": 30,
    },
    {
        "name": "Promobox ügyfelek",
        "id": "1lvg5SahZ5r9BONF443ZEHj3SIWmxjiNZhbPSU5yj84w",
        "condition_col": "konzultáció_kér",
        "condition_val": "igen",
        "cooldown_days": 30,
    },
]


def get_gspread_client():
    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]
    if "gcp_service_account" in st.secrets:
        creds = Credentials.from_service_account_info(
            st.secrets["gcp_service_account"], scopes=scopes
        )
    else:
        creds = Credentials.from_service_account_file(
            "credentials.json", scopes=scopes
        )
    return gspread.authorize(creds)


def sync_google_sheets_to_crm():
    new_leads_count = 0
    try:
        client = get_gspread_client()
        conn = get_db_connection()
        cursor = conn.cursor()

        for src in SHEET_SOURCES:
            try:
                spreadsheet = client.open_by_key(src["id"])
                cooldown = int(src.get("cooldown_days", 30))

                for sheet in spreadsheet.worksheets():
                    all_rows = sheet.get_all_values()
                    if len(all_rows) < 2:
                        continue

                    headers = [str(h).strip().lower() for h in all_rows[0]]

                    feldolgozva_col_idx = None
                    for idx, h in enumerate(headers):
                        if h == "feldolgozva" or h == "crm_statusz":
                            feldolgozva_col_idx = idx + 1
                            break

                    if feldolgozva_col_idx is None:
                        feldolgozva_col_idx = len(headers) + 1
                        try:
                            sheet.update_cell(1, feldolgozva_col_idx, "Feldolgozva")
                            time.sleep(0.5)
                        except Exception:
                            pass

                    for i, row_values in enumerate(all_rows[1:], start=2):
                        r = {}
                        for idx, h in enumerate(headers):
                            val = (
                                str(row_values[idx]).strip()
                                if idx < len(row_values)
                                else ""
                            )
                            r[h] = val

                        cond_col = src.get("condition_col", "")
                        cond_val = src.get("condition_val", "")
                        if cond_col:
                            cond_found = False
                            for k, v in r.items():
                                if cond_col in k and cond_val.lower() in v.lower():
                                    cond_found = True
                                    break
                            if not cond_found:
                                continue

                        nev = ""
                        kapcsolattarto = ""
                        email = ""
                        phone = ""
                        feldolgozva = ""
                        extracted_info = []

                        for k, v in r.items():
                            if not email and ("mail" in k or "e-mail" in k):
                                email = v
                            elif not phone and (
                                "telefon" in k or "tel" in k or "mobil" in k
                            ):
                                phone = v
                            elif not kapcsolattarto and "kapcsolattartó" in k:
                                kapcsolattarto = v
                            elif not nev and (
                                "cégnév" in k
                                or "név" in k
                                or "nev" in k
                                or "cég" in k
                                or "ügyfél_neve" in k
                            ):
                                nev = v
                            elif k == "feldolgozva" or k == "crm_statusz":
                                feldolgozva = v.upper()

                        if feldolgozva in [
                            "CRM_OK",
                            "CRM_DUPLICATE_30D",
                            "OK",
                            "IGEN",
                            "FELDOLGOZVA",
                        ]:
                            continue

                        if not email and not nev and not phone and not kapcsolattarto:
                            continue

                        if not nev:
                            if kapcsolattarto:
                                nev = kapcsolattarto
                            elif email:
                                nev = email.split("@")[0].capitalize()

                        if not kapcsolattarto:
                            kapcsolattarto = nev

                        for k, v in r.items():
                            if v and not any(
                                skip in k
                                for skip in [
                                    "időbélyeg",
                                    "timestamp",
                                    "feldolgozva",
                                    "crm_statusz",
                                    "e-mail",
                                    "email",
                                    "telefonszám",
                                    "tel",
                                    "cégnév",
                                    "kapcsolattartó",
                                ]
                            ):
                                extracted_info.append(f"{k.capitalize()}: {v}")

                        auto_notes = (
                            " | ".join(extracted_info)
                            if extracted_info
                            else "Beérkezett kitöltés"
                        )

                        existing = None
                        if email:
                            cursor.execute(
                                f"""
                                SELECT id FROM leads 
                                WHERE email = %s 
                                  AND source = %s 
                                  AND status NOT IN ('Lezárt', 'Sikertelen', 'Terminált')
                                  AND created_at >= NOW() - INTERVAL '{cooldown} days'
                                """,
                                (email, src["name"]),
                            )
                            existing = cursor.fetchone()
                        elif phone:
                            cursor.execute(
                                f"""
                                SELECT id FROM leads 
                                WHERE phone = %s 
                                  AND source = %s 
                                  AND status NOT IN ('Lezárt', 'Sikertelen', 'Terminált')
                                  AND created_at >= NOW() - INTERVAL '{cooldown} days'
                                """,
                                (phone, src["name"]),
                            )
                            existing = cursor.fetchone()

                        if not existing:
                            cursor.execute(
                                """
                                INSERT INTO leads (client_name, phone, email, address, contact_person, source, status, notes)
                                VALUES (%s, %s, %s, '', %s, %s, 'Új', %s)
                                """,
                                (
                                    nev,
                                    phone,
                                    email,
                                    kapcsolattarto,
                                    src["name"],
                                    auto_notes,
                                ),
                            )
                            new_leads_count += 1

                            if feldolgozva_col_idx:
                                try:
                                    sheet.update_cell(i, feldolgozva_col_idx, "CRM_OK")
                                    time.sleep(0.3)
                                except Exception:
                                    pass
                        else:
                            if feldolgozva_col_idx:
                                try:
                                    sheet.update_cell(
                                        i, feldolgozva_col_idx, "CRM_DUPLICATE_30D"
                                    )
                                    time.sleep(0.3)
                                except Exception:
                                    pass

            except Exception as err:
                st.sidebar.error(f"❌ Hiba ({src['name']}): {err}")
                continue

        conn.commit()
        conn.close()
        st.cache_data.clear()
        return new_leads_count

    except Exception as e:
        st.sidebar.error(f"❌ Általános szinkronizációs hiba: {e}")
        return 0


# ==========================================
# 3. KIÉRTÉKELŐ ÉS GYORSÍTÓTÁRAZOTT EGYSÉGEK
# ==========================================
@st.cache_data(ttl=600)
def get_campaign_settings():
    try:
        gc = get_gspread_client()
        sheet = gc.open_by_key(CRM_BEALLITASOK_SHEET_ID).worksheet(
            "CRM_Beallitasok"
        )
        return sheet.get_all_records()
    except Exception as e:
        st.error(f"Hiba a kampány beállítások betöltésekor: {e}")
        return []


@st.cache_data(ttl=120)
def get_cached_users():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, username, name, role, is_active, manager_id FROM users ORDER BY id ASC"
    )
    users = cursor.fetchall()
    conn.close()
    return [dict(u) for u in users]


def send_email_smtp(to_email, subject, html_content):
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"{SENDER_NAME} <{SENDER_EMAIL}>"
    msg["To"] = to_email
    msg.attach(MIMEText(html_content, "html", "utf-8"))

    with smtplib.SMTP_SSL(SMTP_SERVER, SMTP_PORT) as server:
        server.login(SENDER_EMAIL, SENDER_PASSWORD)
        server.sendmail(SENDER_EMAIL, to_email, msg.as_string())


def get_elfogado_email(nev):
    return f"""
    <html>
    <body style="font-family: Arial, sans-serif; font-size: 14px; color: #333333; line-height: 1.6; max-width: 600px; margin: 0 auto; padding: 20px;">
        <div style="text-align: center; margin-bottom: 30px;">
            <img src="{LOGO_URL}" alt="Alfa VIG Logo" style="max-height: 70px;">
        </div>
        <p>Kedves {nev}!</p>
        <p>Köszönjük, hogy kitöltötte a kérdőívünket!</p>
        <p>Örömmel értesítjük, hogy a válaszai alapján a profilja megfelel a győri Alfa VIG értékesítési és tanácsadói csapat elvárásainak.</p>
        <p>Kollégánk 2 munkanapon belül keresni fogja Önt a megadott telefonszámon a személyes interjú időpontjának egyeztetése céljából.</p>
        
        <table style="margin-top: 40px; border-collapse: collapse;">
            <tr>
                <td style="padding-right: 20px; vertical-align: top;">
                    <img src="{PORTRAIT_URL}" alt="Strem Tamás" style="width: 80px; height: 80px; border-radius: 50%; object-fit: cover;">
                </td>
                <td style="vertical-align: middle;">
                    <p style="margin: 0; font-size: 14px; color: #555555;">Üdvözlettel,</p>
                    <p style="margin: 5px 0 0 0; font-size: 16px;"><strong>Strem Tamás</strong></p>
                    <p style="margin: 2px 0 0 0; font-size: 14px; color: #777777;">Területi Igazgató</p>
                    <p style="margin: 2px 0 0 0; font-size: 13px; color: #999999;"><em>Alfa Vienna Insurance Group – Győri Régió</em></p>
                </td>
            </tr>
        </table>
    </body>
    </html>
    """


def get_elutasito_email(nev):
    return f"""
    <html>
    <body style="font-family: Arial, sans-serif; font-size: 14px; color: #333333; line-height: 1.6; max-width: 600px; margin: 0 auto; padding: 20px;">
        <div style="text-align: center; margin-bottom: 30px;">
            <img src="{LOGO_URL}" alt="Alfa VIG Logo" style="max-height: 70px;">
        </div>
        <p>Kedves {nev}!</p>
        <p>Köszönjük, hogy időt szánt a kérdőívünk kitöltésére és érdeklődött a győri Alfa VIG karrierlehetőségei iránt.</p>
        <p>Sajnálattal tájékoztatjuk, hogy a jelenlegi nyitott pozícióinkhoz elengedhetetlen a vállalkozói jogviszony keretében történő együttműködés. Mivel Ön jelzése alapján kizárólag főállású/alkalmazotti jogviszonyban gondolkodik, így jelenleg nem tudjuk továbbléptetni a kiválasztási folyamatban.</p>
        <p>Sok sikert kívánunk a további álláskereséséhez!</p>
        
        <table style="margin-top: 40px; border-collapse: collapse;">
            <tr>
                <td style="padding-right: 20px; vertical-align: top;">
                    <img src="{PORTRAIT_URL}" alt="Strem Tamás" style="width: 80px; height: 80px; border-radius: 50%; object-fit: cover;">
                </td>
                <td style="vertical-align: middle;">
                    <p style="margin: 0; font-size: 14px; color: #555555;">Üdvözlettel,</p>
                    <p style="margin: 5px 0 0 0; font-size: 16px;"><strong>Strem Tamás</strong></p>
                    <p style="margin: 2px 0 0 0; font-size: 14px; color: #777777;">Területi Igazgató</p>
                    <p style="margin: 2px 0 0 0; font-size: 13px; color: #999999;"><em>Alfa Vienna Insurance Group – Győri Régió</em></p>
                </td>
            </tr>
        </table>
    </body>
    </html>
    """


def process_form_evaluations():
    try:
        gc = get_gspread_client()
        spreadsheet = gc.open_by_key(RECRUITMENT_FORM_SPREADSHEET_ID)

        sheet = None
        for name in POSSIBLE_FORM_SHEETS:
            try:
                sheet = spreadsheet.worksheet(name)
                break
            except Exception:
                continue

        if sheet is None:
            st.error(
                "⛔ **LEÁLLÍTVA:** A Google Form válaszok munkalap nem található"
                " az 'Értékesítési ügynökség válaszok' táblázatban!"
            )
            return
    except Exception as e:
        st.error(f"Hiba a Google Sheet megnyitásakor: {e}")
        return

    all_values = sheet.get_all_values()
    if len(all_values) < 2:
        st.info("A táblázat még üres, nincs feldolgozható sor.")
        return

    headers = [str(h).strip() for h in all_values[0]]

    if "Kiértékelés_Státusz" in headers:
        statusz_col_idx = headers.index("Kiértékelés_Státusz") + 1
    else:
        statusz_col_idx = len(headers) + 1
        try:
            sheet.update_cell(1, statusz_col_idx, "Kiértékelés_Státusz")
            headers.append("Kiértékelés_Státusz")
            time.sleep(0.5)
        except Exception as e:
            st.error(f"Nem sikerült létrehozni a Kiértékelés_Státusz oszlopot: {e}")
            return

    feldolgozott_count = 0

    with st.spinner("Form válaszok beolvasása és kiértékelése folyamatban..."):
        for i, row_vals in enumerate(all_values[1:], start=2):
            row = {}
            for idx, h in enumerate(headers):
                row[h] = str(row_vals[idx]).strip() if idx < len(row_vals) else ""

            kiertekeles = row.get("Kiértékelés_Státusz", "").strip()

            if kiertekeles not in ["", "Új", "Feldolgozatlan"]:
                continue

            timestamp = ""
            nev = ""
            raw_email = ""
            phone = ""
            vallalkozo_valasz = ""
            megjegyzes_reszek = []

            for col_name, col_val in row.items():
                col_lower = col_name.lower()
                if not col_val:
                    continue

                if "időbélyeg" in col_lower or "timestamp" in col_lower:
                    timestamp = col_val
                elif col_lower == "név":
                    nev = col_val
                elif "e-mail" in col_lower or "email" in col_lower:
                    raw_email = col_val
                elif "telefon" in col_lower:
                    phone = col_val
                elif (
                    "vállalkozói jogviszony" in col_lower
                    or "vállalkozói szándék" in col_lower
                ):
                    vallalkozo_valasz = col_val.lower()
                    megjegyzes_reszek.insert(0, f"{col_name}: {col_val}")
                elif col_name != "Kiértékelés_Státusz":
                    megjegyzes_reszek.append(f"{col_name}: {col_val}")

            if not timestamp or not raw_email or not vallalkozo_valasz:
                continue

            is_valid, email, val_reason = validate_email_address(raw_email)
            if not is_valid:
                st.warning(
                    f"⚠️ **Hibás e-mail cím ({nev} - '{raw_email}'):** {val_reason} — levélküldés kihagyva."
                )
                sheet.update_cell(
                    i, statusz_col_idx, f"Hibás e-mail ({val_reason})"
                )
                continue

            pozitiv_kulcsszavak = [
                "nem jelent gondot",
                "igen",
                "nyitott vagyok",
                "vállalkozó",
                "megoldható",
            ]

            kizaro_kulcsszavak = [
                "kizárólag alkalmazotti",
                "nem szeretnék",
                "nem vállalom",
                "elutasítom",
            ]

            if any(p in vallalkozo_valasz for p in pozitiv_kulcsszavak):
                is_rejected = False
            elif any(k in vallalkozo_valasz for k in kizaro_kulcsszavak):
                is_rejected = True
            elif vallalkozo_valasz.strip() in ["nem", "nem."]:
                is_rejected = True
            else:
                is_rejected = False

            if is_rejected:
                subject = "Tájékoztatás jelentkezésről – Alfa VIG (Győr)"
                html_body = get_elutasito_email(nev)
                uj_sheet_statusz = "Elutasítva (Kizárólag alkalmazotti)"
                uj_crm_statusz = "Nem érdekli / Elutasítva"
                st.warning(
                    f"⛔ **Elutasítva:** {nev} ({email}) — Válasz: '{vallalkozo_valasz}'"
                )
            else:
                subject = (
                    "Jelentkezés elfogadva – Interjú egyeztetés – Alfa VIG (Győr)"
                )
                html_body = get_elfogado_email(nev)
                uj_sheet_statusz = "Elfogadva"
                uj_crm_statusz = "Új"
                st.success(f"✅ **Elfogadva:** {nev} ({email})")

            try:
                send_email_smtp(email, subject, html_body)
                sheet.update_cell(i, statusz_col_idx, uj_sheet_statusz)

                conn = get_db_connection()
                cursor = conn.cursor()
                auto_notes = (
                    " | ".join(megjegyzes_reszek)
                    if megjegyzes_reszek
                    else "Toborzási kérdőív kitöltés"
                )

                try:
                    cursor.execute(
                        "SELECT id FROM leads WHERE email = %s AND source = %s",
                        (email, "Toborzási Kérdőív"),
                    )
                    existing_lead = cursor.fetchone()

                    if existing_lead:
                        cursor.execute(
                            """
                            UPDATE leads 
                            SET status = %s, 
                                notes = CASE 
                                    WHEN COALESCE(notes, '') = '' THEN %s 
                                    ELSE %s 
                                END 
                            WHERE id = %s
                            """,
                            (
                                uj_crm_statusz,
                                auto_notes,
                                auto_notes,
                                existing_lead["id"],
                            ),
                        )
                    else:
                        cursor.execute(
                            """
                            INSERT INTO leads (client_name, phone, email, address, contact_person, source, status, notes)
                            VALUES (%s, %s, %s, '', %s, %s, %s, %s)
                            """,
                            (
                                nev,
                                phone,
                                email,
                                nev,
                                "Toborzási Kérdőív",
                                uj_crm_statusz,
                                auto_notes,
                            ),
                        )

                    conn.commit()
                    feldolgozott_count += 1
                except Exception as err:
                    st.error(f"Hiba az adatbázis mentésekor ({nev}): {err}")
                finally:
                    if conn:
                        conn.close()

                time.sleep(random.randint(3, 6))
            except Exception as err:
                st.error(f"Hiba a levél küldésekor ({nev}): {err}")

    if feldolgozott_count > 0:
        st.cache_data.clear()
        st.balloons()
        st.success(
            f"A kiértékelés lefutott! Összesen {feldolgozott_count} új kitöltő"
            " kapott visszajelzést és bekerült a CRM-be."
        )
    else:
        st.info("Nem található új, kiértékelésre váró kérdőív válasz.")


# ==========================================
# 4. BEJELENTKEZÉS ÉS OLDALSÁV
# ==========================================
if "user" not in st.session_state:
    st.session_state["user"] = None

if not st.session_state["user"]:
    logo_html = ""
    if os.path.exists(CRM_LOGO_PATH):
        with open(CRM_LOGO_PATH, "rb") as img_f:
            b64_logo = base64.b64encode(img_f.read()).decode()
        logo_html = f'<img src="data:image/png;base64,{b64_logo}" style="width: 360px; max-width: 90%; margin-bottom: 10px;">'
    elif CRM_LOGO_URL:
        logo_html = f'<img src="{CRM_LOGO_URL}" style="width: 360px; max-width: 90%; margin-bottom: 10px;">'

    st.markdown(
        f"""
        <style>
        .stApp {{
            background-color: #0f172a !important;
        }}
        header[data-testid="stHeader"] {{
            background-color: transparent !important;
        }}
        div[data-testid="stForm"] {{
            background-color: #ffffff !important;
            padding: 30px !important;
            border-radius: 14px !important;
            box-shadow: 0 20px 25px -5px rgba(0, 0, 0, 0.4) !important;
        }}
        </style>
        <div style="text-align: center; padding-top: 10px; padding-bottom: 15px;">
            {logo_html}
            <h3 style="color: #f8fafc; font-weight: 500; margin-top: 8px; letter-spacing: 0.5px;">
                Alfa Arrabona CRM – Belépés
            </h3>
        </div>
        """,
        unsafe_allow_html=True,
    )

    _, col_center, _ = st.columns([1.2, 1.6, 1.2])
    with col_center:
        with st.form("login_form"):
            username = st.text_input("Felhasználónév (E-mail)")
            password = st.text_input("Jelszó", type="password")
            submitted = st.form_submit_button(
                "Belépés", use_container_width=True, type="primary"
            )

            if submitted:
                conn = get_db_connection()
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT * FROM users WHERE username = %s AND password = %s"
                    " AND is_active = 1",
                    (username.strip(), password.strip()),
                )
                user = cursor.fetchone()
                conn.close()

                if user:
                    st.session_state["user"] = dict(user)
                    st.rerun()
                else:
                    st.error("Hibás felhasználónév vagy jelszó!")
    st.stop()

current_user = st.session_state["user"]

# Oldalsáv logó megjelenítése, ha elérhető
if os.path.exists(CRM_LOGO_PATH):
    st.sidebar.image(CRM_LOGO_PATH, use_container_width=True)
elif CRM_LOGO_URL:
    st.sidebar.image(CRM_LOGO_URL, use_container_width=True)

st.sidebar.title(f"👤 {current_user['name']}")

active_role_view = current_user["role"]
if current_user["role"] == "Asszisztens":
    active_role_view = st.sidebar.selectbox(
        "🔄 Aktív Nézet:",
        options=["Asszisztens (Összes lead)", "Tanácsadó (Saját leadek)"],
        index=0,
    )
    st.sidebar.caption(f"Eredeti szerepkör: {current_user['role']}")
else:
    st.sidebar.caption(f"Szerepkör: {current_user['role']}")

# Hatékony jogosultsági szint meghatározása
is_director_or_assistant = current_user["role"] == "Igazgató" or (
    current_user["role"] == "Asszisztens"
    and "Összes lead" in active_role_view
)
is_manager = current_user["role"] == "Manager"

# SLA beállítás: csak Igazgató, Asszisztens (teljes nézetben) és Manager látja
if is_director_or_assistant or is_manager:
    sla_hours_setting = st.sidebar.selectbox(
        "⏱️ SLA Figyelmeztető keretidő:",
        options=[12, 24, 36, 48],
        index=1,
        help="Hány óra után jelölje a rendszer pirossal a feldolgozatlan kiosztott leadeket.",
    )
else:
    sla_hours_setting = 24

# Google Sheets szinkronizáló gomb: csak Igazgató és Asszisztens látja
if is_director_or_assistant:
    if st.sidebar.button("🔄 Élő Google Sheets Szinkronizálás"):
        count = sync_google_sheets_to_crm()
        if count > 0:
            st.sidebar.success(f"{count} új valódi lead beolvasva!")
        else:
            st.sidebar.info("Nincs új beolvasható lead.")

if st.sidebar.button("🚪 Kijelentkezés"):
    st.session_state["user"] = None
    st.rerun()

# Szerepkör-alapú menüpontok összeállítása
if is_director_or_assistant:
    menu_options = [
        "Saját Leadek / Dashboard",
        "🗄️ Archívum (Lezárt leadek)",
        "Lead Kiosztás & Visszavétel",
        "🚀 Kampány E-mailek Kiküldése",
        "🗑️ Nyers Leadek Törlése",
        "Új Lead Feltöltés",
        "📥 Toborzási Form Kiértékelés",
        "Felhasználók Kezelése (Jogosultságok)",
        "🔐 Saját Profil & Jelszócsere",
    ]
elif is_manager:
    menu_options = [
        "Saját Leadek / Dashboard",
        "🗄️ Archívum (Lezárt leadek)",
        "Lead Kiosztás & Visszavétel",
        "Új Lead Feltöltés",
        "🔐 Saját Profil & Jelszócsere",
    ]
else:
    # Tanácsadó letisztított menüje
    menu_options = [
        "Saját Leadek / Dashboard",
        "🗄️ Archívum (Lezárt leadek)",
        "Új Lead Feltöltés",
        "🔐 Saját Profil & Jelszócsere",
    ]

menu = st.sidebar.radio("Navigáció", menu_options)

# ==========================================
# 5. MODULOK ÉS NÉZETEK
# ==========================================

if menu in ["Saját Leadek / Dashboard", "🗄️ Archívum (Lezárt leadek)"]:
    is_archive = menu == "🗄️ Archívum (Lezárt leadek)"
    st.title(
        "🗄️ Archívum (Lezárt leadek)"
        if is_archive
        else "📊 Saját Leadek és Visszajelzések"
    )

    conn = get_db_connection()

    if not is_archive:
        cursor = conn.cursor()
        if is_director_or_assistant:
            cursor.execute(
                "SELECT COUNT(*) AS cnt FROM leads WHERE status = 'Új'"
            )
            unassigned_new_count = cursor.fetchone()["cnt"]
            if unassigned_new_count > 0:
                st.markdown(
                    f'<div class="new-lead-card">🎉 ÚJ LEAD GENERÁLÓDOTT! Jelenleg'
                    f" <strong>{unassigned_new_count} db</strong> még kiosztatlan új"
                    " lead várakozik a rendszerben!</div>",
                    unsafe_allow_html=True,
                )
        elif is_manager:
            cursor.execute(
                """
                SELECT COUNT(*) AS cnt FROM leads 
                WHERE assigned_manager_id = %s 
                  AND assigned_advisor_id IS NULL 
                  AND status NOT IN ('Sikeres kötés', 'Lezárt')
                """,
                (current_user["id"],),
            )
            mgr_unassigned_count = cursor.fetchone()["cnt"]
            if mgr_unassigned_count > 0:
                st.markdown(
                    f'<div class="new-lead-card">📋 CSOPORTOS LEAD! Jelenleg'
                    f" <strong>{mgr_unassigned_count} db</strong> csoporton belül"
                    " kiosztásra váró lead található nálad!</div>",
                    unsafe_allow_html=True,
                )

    if is_director_or_assistant:
        query = """
            SELECT l.id, l.client_name, l.phone, l.email, l.address, l.contact_person, 
                   l.source, l.status, l.created_at, l.assigned_at, l.notes,
                   COALESCE(u.name, 'Nincs kiosztva') AS advisor_name
            FROM leads l
            LEFT JOIN users u ON l.assigned_advisor_id = u.id
            ORDER BY l.id DESC
        """
        params = ()
    elif is_manager:
        query = """
            SELECT l.id, l.client_name, l.phone, l.email, l.address, l.contact_person, 
                   l.source, l.status, l.created_at, l.assigned_at, l.notes,
                   COALESCE(u.name, 'Nincs kiosztva') AS advisor_name
            FROM leads l
            LEFT JOIN users u ON l.assigned_advisor_id = u.id
            WHERE l.assigned_advisor_id = %s 
               OR l.assigned_manager_id = %s 
               OR l.assigned_advisor_id IN (SELECT id FROM users WHERE manager_id = %s)
            ORDER BY l.id DESC
        """
        params = (current_user["id"], current_user["id"], current_user["id"])
    else:
        query = """
            SELECT l.id, l.client_name, l.phone, l.email, l.address, l.contact_person, 
                   l.source, l.status, l.created_at, l.assigned_at, l.notes,
                   COALESCE(u.name, 'Nincs kiosztva') AS advisor_name
            FROM leads l
            LEFT JOIN users u ON l.assigned_advisor_id = u.id
            WHERE l.assigned_advisor_id = %s 
            ORDER BY l.id DESC
        """
        params = (current_user["id"],)

    df = pd.read_sql_query(query, conn, params=params)
    conn.close()

    if not df.empty:
        if is_archive:
            df = df[df["status"].isin(["Sikeres kötés", "Lezárt"])]
        else:
            df = df[~df["status"].isin(["Sikeres kötés", "Lezárt"])]

    if not df.empty:
        df["SLA Figyelmeztetés"] = df.apply(
            lambda r: calculate_sla_status(r, sla_hours_setting), axis=1
        )

        st.subheader("🔍 Szűrők és Keresés")
        s_col1, s_col2, s_col3, s_col4 = st.columns([3, 2, 2, 1])

        with s_col1:
            search_term = st.text_input(
                "🔍 Keresés (Név, E-mail, Tel, Megjegyzés):",
                placeholder="Gépelj be egy nevet vagy telefonszámot...",
            )

        with s_col2:
            sources_list = ["Összes forrás"] + sorted(
                list(df["source"].dropna().unique())
            )
            selected_source = st.selectbox(
                "Leadcsoport / Forrás:", options=sources_list
            )

        with s_col3:
            statuses_list = ["Összes státusz"] + sorted(
                list(df["status"].dropna().unique())
            )
            selected_status = st.selectbox("Státusz:", options=statuses_list)

        with s_col4:
            page_size = st.selectbox("Megjelenítés:", [20, 50, 100], index=0)

        filtered_df = df.copy()

        if search_term.strip():
            term = search_term.strip().lower()
            filtered_df = filtered_df[
                filtered_df["client_name"]
                .astype(str)
                .str.lower()
                .str.contains(term, na=False)
                | filtered_df["email"]
                .astype(str)
                .str.lower()
                .str.contains(term, na=False)
                | filtered_df["phone"]
                .astype(str)
                .str.lower()
                .str.contains(term, na=False)
                | filtered_df["notes"]
                .astype(str)
                .str.lower()
                .str.contains(term, na=False)
            ]

        if selected_source != "Összes forrás":
            filtered_df = filtered_df[filtered_df["source"] == selected_source]
        if selected_status != "Összes státusz":
            filtered_df = filtered_df[filtered_df["status"] == selected_status]

        total_items = len(filtered_df)
        total_pages = max(1, math.ceil(total_items / page_size))

        col_p1, col_p2 = st.columns([1, 4])
        with col_p1:
            current_page = st.number_input(
                f"Oldal (1 - {total_pages}):",
                min_value=1,
                max_value=total_pages,
                value=1,
                step=1,
            )

        start_idx = (current_page - 1) * page_size
        end_idx = start_idx + page_size
        paged_df = filtered_df.iloc[start_idx:end_idx].copy()

        paged_df["Hívás"] = paged_df["phone"].apply(format_phone_for_dialing)

        df_display = paged_df.rename(
            columns={
                "id": "ID",
                "SLA Figyelmeztetés": "SLA Státusz",
                "client_name": "Ügyfél / Cégnév",
                "phone": "Telefonszám",
                "Hívás": "Hívás (Tel)",
                "email": "E-mail cím",
                "address": "Cím",
                "contact_person": "Kapcsolattartó",
                "source": "Forrás",
                "status": "Státusz / Visszajelzés",
                "advisor_name": "Felelős Tanácsadó",
                "created_at": "Létrehozva",
                "assigned_at": "Kiosztva (Dátum)",
                "notes": "Infó / Munkatárs Megjegyzése",
            }
        )

        kiemelt_oszlopok = [
            "ID",
            "SLA Státusz",
            "Ügyfél / Cégnév",
            "Kapcsolattartó",
            "Telefonszám",
            "Hívás (Tel)",
        ]

        tobbi_oszlop = [
            kol for kol in df_display.columns if kol not in kiemelt_oszlopok
        ]

        df_display = df_display[kiemelt_oszlopok + tobbi_oszlop]

        all_cols = list(df_display.columns)
        with st.expander("👁️ Megjelenítendő Oszlopok kiválasztása"):
            visible_cols = st.multiselect(
                "Válaszd ki a látható oszlopokat:",
                default=all_cols,
                options=all_cols,
            )

        st.caption(
            f"Összesen **{total_items} db** találat | Megjelenítve:"
            f" {start_idx + 1} - {min(end_idx, total_items)} db"
        )

        display_target = (
            df_display[visible_cols] if visible_cols else df_display
        )

        st.dataframe(
            display_target,
            column_config={
                "Hívás (Tel)": st.column_config.LinkColumn(
                    "Hívás (Tel)", display_text="📞 Tárcsázás"
                )
            },
            use_container_width=True,
        )

        st.divider()
        st.subheader("📝 Lead Státusz & Visszajelzés Frissítése")
        col1, col2, col3 = st.columns([3, 2, 2])

        with col1:
            lead_opts = {
                row["id"]: (
                    f"{row['client_name']} ({row['source']}) - Status:"
                    f" {row['status']}"
                )
                for _, row in filtered_df.iterrows()
            }
            selected_lead_id = (
                st.selectbox(
                    "Válassz leadet a frissítéshez:",
                    options=list(lead_opts.keys()),
                )
                if lead_opts
                else None
            )

        if selected_lead_id:
            sel_lead_row = filtered_df[filtered_df["id"] == selected_lead_id]
            if not sel_lead_row.empty:
                l_data = sel_lead_row.iloc[0]
                raw_phone = l_data.get("phone", "")
                tel_link = format_phone_for_dialing(raw_phone)
                assign_time = l_data.get("assigned_at")
                sla_val = l_data.get("SLA Figyelmeztetés")

                c_info1, c_info2 = st.columns(2)
                with c_info1:
                    if tel_link and raw_phone:
                        st.markdown(
                            f"📞 **Kattintásra hívható:** [{raw_phone}]({tel_link})"
                        )
                    else:
                        st.caption("📞 Nincs megadva telefonszám")
                with c_info2:
                    if pd.notna(assign_time) and assign_time:
                        st.caption(
                            f"⏱️ **Kiosztva:** {assign_time} | **SLA:**"
                            f" {sla_val}"
                        )
                    else:
                        st.caption("⏱️ **Kiosztva:** Még nincs kiosztva")

        with col2:
            new_status = st.selectbox(
                "Új Státusz:",
                [
                    "Kiosztva",
                    "Időpont egyeztetve",
                    "Folyamatban",
                    "Sikeres kötés",
                    "Nem érhető el",
                    "Nem érdekli / Elutasítva",
                    "Lezárt",
                ],
            )
            next_contact_info = ""
            if new_status == "Időpont egyeztetve":
                next_contact_info = st.text_input(
                    "📅 Egyeztetett időpont:",
                    placeholder="pl. 2026.12.08. 10:00",
                )

        with col3:
            new_note = st.text_input("Megjegyzés / Tárgyalási infó:")

        if st.button("Visszajelzés Mentése", type="primary") and selected_lead_id:
            conn = get_db_connection()
            cursor = conn.cursor()

            note_items = []
            if next_contact_info.strip():
                note_items.append(f"📅 Találkozó: {next_contact_info.strip()}")
            if new_note.strip():
                note_items.append(new_note.strip())
            combined_note = " | ".join(note_items)

            if combined_note:
                cursor.execute(
                    """
                    UPDATE leads 
                    SET status = %s, 
                        notes = CASE 
                            WHEN COALESCE(notes, '') = '' THEN %s 
                            ELSE %s || ' || ' || notes 
                        END 
                    WHERE id = %s
                    """,
                    (
                        new_status,
                        combined_note,
                        combined_note,
                        selected_lead_id,
                    ),
                )
            else:
                cursor.execute(
                    "UPDATE leads SET status = %s WHERE id = %s",
                    (new_status, selected_lead_id),
                )
            conn.commit()
            conn.close()
            st.cache_data.clear()
            st.success("Státusz és visszajelzés sikeresen elmentve!")
            st.rerun()
    else:
        st.info("Jelenleg nincs megjeleníthető lead ebben a nézetben.")

elif menu == "Lead Kiosztás & Visszavétel":
    st.title("🎯 Lead Kiosztás és Visszavétel")

    if current_user["role"] not in ["Igazgató", "Manager", "Asszisztens"]:
        st.warning("Ehhez a menüponthoz nincs jogosultságod.")
        st.stop()

    st.markdown(
        f"""
        <div class="red-alert-box">
            <strong>🚨 {sla_hours_setting} Órás Elakadt Leadek Riasztása</strong><br>
            Ez a gomb megkeresi azokat a leadeket, amelyeket több mint {sla_hours_setting} órája osztottak ki, de még mindig "Kiosztva" státuszban vannak. Automatikus figyelmeztető e-mailt küld az érintett felelős tanácsadóknak az elmaradt hívásokról.
        </div>
        """,
        unsafe_allow_html=True,
    )

    if st.button(
        f"🚨 KÉSEDELMES TANÁCSADÓK ÉRTESÍTÉSE ({sla_hours_setting} ÓRA)",
        type="primary",
        use_container_width=True,
    ):
        with st.spinner(
            f"{sla_hours_setting} órás leadek keresése és e-mailek küldése..."
        ):
            conn = get_db_connection()
            cursor = conn.cursor()

            cursor.execute(
                f"""
                SELECT l.id, l.client_name, l.assigned_advisor_id, u.name, u.username 
                FROM leads l
                JOIN users u ON l.assigned_advisor_id = u.id
                WHERE l.status = 'Kiosztva' AND l.assigned_at <= NOW() - INTERVAL '{sla_hours_setting} hours'
            """
            )
            stale_leads = cursor.fetchall()

            if not stale_leads:
                st.success(
                    f"🎉 Szuper! Nincsenek {sla_hours_setting} óránál régebbi,"
                    " feldolgozatlan kiosztott leadek."
                )
            else:
                notifications = {}
                for row in stale_leads:
                    adv_id = row["assigned_advisor_id"]
                    if adv_id not in notifications:
                        notifications[adv_id] = {
                            "name": row["name"],
                            "email": row["username"],
                            "leads": [],
                        }
                    notifications[adv_id]["leads"].append(row["client_name"])

                sent_count = 0
                for adv_id, data in notifications.items():
                    lead_list_html = "".join([
                        f"<li><b>{lname}</b></li>" for lname in data["leads"]
                    ])
                    subject = (
                        f"🚨 FIGYELMEZTETÉS: {len(data['leads'])} db"
                        f" feldolgozatlan lead ({sla_hours_setting}+ óra)!"
                    )
                    body = (
                        f"<p>Kedves {data['name']}!</p><p>A CRM rendszerünk"
                        " észlelte, hogy az alábbi ügyfelek / leadek már több"
                        f" mint {sla_hours_setting} órája lettek kiosztva"
                        " számodra, de a státuszuk még nem lett"
                        f" frissítve:</p><ul>{lead_list_html}</ul><p>Kérjük,"
                        " mielőbb lépj be a rendszerbe, vedd fel velük a"
                        " kapcsolatot és frissítsd a státuszukat!</p>"
                    )

                    try:
                        send_email_smtp(data["email"], subject, body)
                        sent_count += 1
                    except Exception as e:
                        st.error(
                            f"Hiba az e-mail küldésekor ({data['name']}): {e}"
                        )

                st.success(
                    f"✅ Riasztás elküldve! {sent_count} munkatárs kapott"
                    " értesítést a késedelmes leadekről."
                )
            conn.close()
            time.sleep(3)
            st.rerun()

    st.divider()

    conn = get_db_connection()
    cursor = conn.cursor()

    if current_user["role"] in ["Igazgató", "Asszisztens"]:
        cursor.execute(
            "SELECT * FROM leads WHERE status != 'Lezárt' AND status !="
            " 'Sikeres kötés' ORDER BY id DESC"
        )
        leads = cursor.fetchall()
    else:
        cursor.execute(
            """SELECT * FROM leads 
               WHERE status != 'Lezárt' AND status != 'Sikeres kötés' 
                 AND (assigned_advisor_id = %s 
                      OR assigned_manager_id = %s 
                      OR assigned_advisor_id IN (SELECT id FROM users WHERE manager_id = %s))
               ORDER BY id DESC""",
            (current_user["id"], current_user["id"], current_user["id"]),
        )
        leads = cursor.fetchall()

    conn.close()

    all_cached_users = get_cached_users()
    if current_user["role"] in ["Igazgató", "Asszisztens"]:
        staff = [u for u in all_cached_users if u.get("is_active") == 1]
    else:
        staff = [
            u
            for u in all_cached_users
            if (
                u["id"] == current_user["id"]
                or u.get("manager_id") == current_user["id"]
            )
            and u.get("is_active") == 1
        ]

    staff_options = {
        s["id"]: f"{s.get('name', 'Névtelen')} ({s.get('role', '')})"
        for s in staff
    }
    staff_options[None] = "-- Nincs kiosztva / Visszavéve --"

    all_sources = ["Összes forrás"] + sorted(
        list(set([l["source"] for l in leads if l["source"]]))
    )
    s_col1, s_col2 = st.columns([3, 1])
    with s_col1:
        filter_source = st.selectbox(
            "🔍 Szűrés Leadcsoport / Forrás szerint a kiosztáshoz:",
            options=all_sources,
        )
    with s_col2:
        kiosztas_page_size = st.selectbox(
            "📄 Oldalméret:", [20, 50, 100], index=0, key="k_page_size"
        )

    if filter_source != "Összes forrás":
        filtered_leads = [l for l in leads if l["source"] == filter_source]
    else:
        filtered_leads = list(leads)

    tab1, tab2 = st.tabs(
        ["⚡ Tömeges Csoportos Kiosztás", "📝 Egyenkénti Kezelés & Visszavétel"]
    )

    with tab1:
        st.subheader("⚡ Tömeges Lead Kiosztás")

        b_col1, b_col2 = st.columns([3, 2])
        with b_col1:
            bulk_target_staff = st.selectbox(
                "Válaszd ki a cél-munkatársat a kijelölt leadekhez:",
                options=list(staff_options.keys()),
                format_func=lambda x: staff_options[x],
                key="bulk_staff_select",
            )

        selected_lead_ids = []

        if not filtered_leads:
            st.info("Nincs kiosztható lead a jelenlegi szűrések alapján.")
        else:
            st.caption(
                "Jelöld ki a csoportosan kiosztandó leadeket (Összesen:"
                f" {len(filtered_leads)} db):"
            )

            select_all = st.checkbox(
                "☑️ **Összes megjelenített lead kijelölése**",
                key="bulk_select_all",
            )

            df_bulk = pd.DataFrame([dict(row) for row in filtered_leads])
            df_bulk = df_bulk[
                ["id", "client_name", "email", "phone", "source", "status", "notes"]
            ]
            df_bulk = df_bulk.rename(
                columns={
                    "client_name": "Név / Cégnév",
                    "email": "E-mail",
                    "phone": "Telefon",
                    "source": "Forrás",
                    "status": "Státusz",
                    "notes": "Infó",
                }
            )

            df_bulk.insert(0, "Kijelölve", select_all)

            edited_df = st.data_editor(
                df_bulk,
                column_config={
                    "Kijelölve": st.column_config.CheckboxColumn(
                        "Kijelölve",
                        help="Jelöld be a kiosztáshoz",
                        default=False,
                    ),
                    "id": None,
                },
                disabled=[
                    "Név / Cégnév",
                    "E-mail",
                    "Telefon",
                    "Forrás",
                    "Státusz",
                    "Infó",
                ],
                hide_index=True,
                use_container_width=True,
                key="bulk_data_editor",
            )

            selected_lead_ids = edited_df[edited_df["Kijelölve"] == True][
                "id"
            ].tolist()

        with b_col2:
            st.write("")
            st.write("")

            if st.button(
                f"🚀 Kijelölt {len(selected_lead_ids)} db lead kiosztása",
                type="primary",
                disabled=len(selected_lead_ids) == 0,
            ):
                if selected_lead_ids:
                    conn = get_db_connection()
                    cursor = conn.cursor()
                    new_stat = (
                        "Kiosztva" if bulk_target_staff is not None else "Új"
                    )

                    placeholders = ",".join(["%s"] * len(selected_lead_ids))

                    if bulk_target_staff is not None:
                        query = f"UPDATE leads SET assigned_advisor_id = %s, status = %s, assigned_at = NOW() WHERE id IN ({placeholders})"
                    else:
                        query = f"UPDATE leads SET assigned_advisor_id = %s, status = %s, assigned_at = NULL WHERE id IN ({placeholders})"

                    params = [bulk_target_staff, new_stat] + selected_lead_ids

                    cursor.execute(query, params)

                    if bulk_target_staff is not None:
                        cursor.execute(
                            "SELECT name, username FROM users WHERE id = %s",
                            (bulk_target_staff,),
                        )
                        t_user = cursor.fetchone()
                        if t_user:
                            t_nev = t_user["name"]
                            t_email = t_user["username"]
                            subject = (
                                f"Új leadek ({len(selected_lead_ids)} db)"
                                " kiosztva részedre - Alfa CRM"
                            )
                            body = (
                                f"<p>Kedves {t_nev}!</p><p>Kiosztásra került"
                                f" részedre <b>{len(selected_lead_ids)} db új"
                                " lead</b> a CRM rendszerben.</p><p>Kérlek, lépj"
                                " be a rendszerbe és kezdd el a"
                                " feldolgozásukat!</p>"
                            )
                            try:
                                send_email_smtp(t_email, subject, body)
                            except Exception:
                                st.warning(
                                    "A leadek kiosztva, de az értesítő e-mailt"
                                    " nem sikerült elküldeni."
                                )

                    conn.commit()
                    conn.close()
                    st.cache_data.clear()

                    st.success(
                        f"Sikeresen kiosztva {len(selected_lead_ids)} db lead,"
                        " és az értesítő e-mail kiküldve!"
                    )
                    time.sleep(1)
                    st.rerun()

    with tab2:
        st.subheader("📝 Leadek Egyenkénti Kezelése")

        if not filtered_leads:
            st.info("Nincs kezelhető lead a jelenlegi szűrések alapján.")
        else:
            k_total_pages = max(
                1, math.ceil(len(filtered_leads) / kiosztas_page_size)
            )
            k_page = st.number_input(
                f"Oldal (1 - {k_total_pages}):",
                min_value=1,
                max_value=k_total_pages,
                value=1,
                step=1,
                key="k_page_num",
            )

            k_start = (k_page - 1) * kiosztas_page_size
            k_end = k_start + kiosztas_page_size
            paged_k_leads = filtered_leads[k_start:k_end]

            staff_name_to_id = {v: k for k, v in staff_options.items()}
            staff_names = list(staff_options.values())

            rows_for_df = []
            for l in paged_k_leads:
                current_staff_name = staff_options.get(
                    l["assigned_advisor_id"], staff_options[None]
                )
                rows_for_df.append({
                    "id": l["id"],
                    "Név / Cégnév": l["client_name"],
                    "E-mail": l["email"],
                    "Telefon": l["phone"],
                    "Forrás": l["source"],
                    "Státusz": l["status"],
                    "Kiosztva": l["assigned_at"] if l.get("assigned_at") else "-",
                    "Infó": l["notes"],
                    "Felelős Tanácsadó": current_staff_name,
                })

            df_single = pd.DataFrame(rows_for_df)

            edited_df_single = st.data_editor(
                df_single,
                column_config={
                    "id": None,
                    "Felelős Tanácsadó": st.column_config.SelectboxColumn(
                        "Felelős Tanácsadó",
                        help="Kattints duplán a felelős módosításához",
                        options=staff_names,
                        required=True,
                    ),
                },
                disabled=[
                    "Név / Cégnév",
                    "E-mail",
                    "Telefon",
                    "Forrás",
                    "Státusz",
                    "Kiosztva",
                    "Infó",
                ],
                hide_index=True,
                use_container_width=True,
                key="single_data_editor",
            )

            st.divider()
            if st.button(
                "💾 Módosítások Mentése", type="primary", use_container_width=True
            ):
                changed_rows = edited_df_single[
                    edited_df_single["Felelős Tanácsadó"]
                    != df_single["Felelős Tanácsadó"]
                ]

                if changed_rows.empty:
                    st.info("Nem történt módosítás a táblázatban.")
                else:
                    conn = get_db_connection()
                    cursor = conn.cursor()
                    sent_emails = 0

                    for _, row in changed_rows.iterrows():
                        lead_id = row["id"]
                        new_staff_name = row["Felelős Tanácsadó"]
                        new_staff_id = staff_name_to_id[new_staff_name]
                        new_stat = (
                            "Kiosztva" if new_staff_id is not None else "Új"
                        )

                        if new_staff_id is not None:
                            cursor.execute(
                                "UPDATE leads SET assigned_advisor_id = %s, status = %s, assigned_at = NOW() WHERE id = %s",
                                (new_staff_id, new_stat, lead_id),
                            )
                        else:
                            cursor.execute(
                                "UPDATE leads SET assigned_advisor_id = %s, status = %s, assigned_at = NULL WHERE id = %s",
                                (new_staff_id, new_stat, lead_id),
                            )

                        if new_staff_id is not None:
                            cursor.execute(
                                "SELECT name, username FROM users WHERE id = %s",
                                (new_staff_id,),
                            )
                            t_user = cursor.fetchone()
                            if t_user:
                                subject = "Új lead kiosztva - Alfa CRM"
                                body = (
                                    f"<p>Kedves {t_user['name']}!</p><p>Kiosztásra"
                                    " került részedre egy új lead a CRM"
                                    " rendszerben.</p><p><b>Ügyfél"
                                    f" neve:</b> {row['Név / Cégnév']}<br><b>Forrás:</b>"
                                    f" {row['Forrás']}</p><p>Kérlek, lépj be a"
                                    " rendszerbe és vedd fel vele a"
                                    " kapcsolatot!</p>"
                                )
                                try:
                                    send_email_smtp(
                                        t_user["username"], subject, body
                                    )
                                    sent_emails += 1
                                except Exception:
                                    pass

                    conn.commit()
                    conn.close()
                    st.cache_data.clear()

                    st.success(
                        f"✅ {len(changed_rows)} db lead sikeresen frissítve,"
                        f" {sent_emails} db értesítő e-mail kiküldve!"
                    )
                    time.sleep(1)
                    st.rerun()

elif menu == "🚀 Kampány E-mailek Kiküldése":
    st.title("🚀 Kampány E-mailek Dinamikus Kiküldése")

    if not is_director_or_assistant:
        st.warning("Nincs jogosultságod ehhez a menüponthoz.")
        st.stop()

    st.write(
        "Válaszd ki a kampányt, írd meg az üzenetet, és küldd ki a Google"
        " Sheetben beállított arculattal és képekkel!"
    )

    settings_data = get_campaign_settings()

    if not settings_data:
        st.warning(
            "⚠️ Nem sikerült beolvasni a kampány beállításokat. Ellenőrizd a"
            " Google Sheet ID-t és hogy létezik-e a 'CRM_Beallitasok' fül!"
        )
    else:
        campaign_names = [
            s.get("Kampány neve", "")
            for s in settings_data
            if s.get("Kampány neve")
        ]

        selected_campaign = st.selectbox(
            "1. Válaszd ki a Kampányt / Modult:", options=campaign_names
        )

        current_setting = next(
            (
                s
                for s in settings_data
                if s.get("Kampány neve") == selected_campaign
            ),
            None,
        )

        if current_setting:
            with st.expander(
                "📋 Kattints ide a Google Sheetben megadott arculat /"
                " beállítások ellenőrzéséhez",
                expanded=False,
            ):
                st.write(f"**Tárgy:** {current_setting.get('E-mail Tárgya', '')}")
                st.write(
                    f"**Aláíró:** {current_setting.get('Aláíró Neve', '')} -"
                    f" {current_setting.get('Aláíró Titulusa', '')}"
                )
                colA, colB = st.columns(2)
                with colA:
                    st.caption("Fő fotó (Fejléc):")
                    fofoto = current_setting.get("Fő fotó URL", "")
                    if fofoto and str(fofoto).strip().startswith("http"):
                        st.image(fofoto.strip(), width=150)
                    else:
                        st.info(
                            "Nincs megadva érvényes Fő fotó URL a Google"
                            " Sheetben."
                        )
                with colB:
                    st.caption("Aláíró portré:")
                    portre = current_setting.get("Aláíró Fotó URL", "")
                    if portre and str(portre).strip().startswith("http"):
                        st.image(portre.strip(), width=80)
                    else:
                        st.info("Nincs megadva érvényes Aláíró fotó URL.")

            st.subheader("2. E-mail szövegének megírása")
            message_body = st.text_area(
                "Írd be az üzenet szövegét. A bekezdéseket és sortöréseket a"
                " rendszer automatikusan formázza a levélben:",
                height=250,
                placeholder=(
                    "Kedves [Név]! (A megszólítást a rendszer automatikusan"
                    " beilleszti a név alapján!)\n\nÖrömmel értesítjük..."
                ),
            )

            st.subheader("3. Címzettek kiválasztása")
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute(
                "SELECT * FROM leads WHERE (status = 'Új' OR status = 'Kiosztva')"
                " AND email != ''"
            )
            all_leads = cursor.fetchall()
            conn.close()

            lead_opts = {
                l["id"]: f"[{l['source']}] {l['client_name']} ({l['email']})"
                for l in all_leads
            }

            default_leads = [
                l["id"] for l in all_leads if l["source"] == selected_campaign
            ]

            selected_lead_ids = st.multiselect(
                "A rendszer alapból felajánlja a kampányhoz tartozó aktív"
                " leadeket (de a listát szabadon módosíthatod):",
                options=list(lead_opts.keys()),
                format_func=lambda x: lead_opts[x],
                default=default_leads,
            )

            st.divider()

            if st.button("📧 Levelek Kiküldése most", type="primary"):
                if not message_body.strip():
                    st.error("Kérlek, írj valamilyen szöveget az e-mailbe!")
                elif not selected_lead_ids:
                    st.warning("Nincs kiválasztva egyetlen címzett sem!")
                else:
                    with st.spinner("Levelek ellenőrzése és kiküldése folyamatban..."):
                        sent_count = 0
                        skipped_count = 0
                        for lid in selected_lead_ids:
                            lead = next(l for l in all_leads if l["id"] == lid)
                            raw_email_to = lead["email"]
                            nev = lead["client_name"]

                            is_valid, email_to, val_reason = (
                                validate_email_address(raw_email_to)
                            )
                            if not is_valid:
                                skipped_count += 1
                                st.warning(
                                    f"⛔ Kihagyva ({nev} - '{raw_email_to}'): {val_reason}"
                                )
                                continue

                            formatted_body = message_body.replace("\n", "<br>")

                            html_content = f"""
                            <html>
                            <body style="font-family: Arial, sans-serif; font-size: 14px; color: #333333; line-height: 1.6; max-width: 600px; margin: 0 auto; padding: 20px;">
                                <div style="text-align: center; margin-bottom: 30px;">
                                    <img src="{current_setting.get('Fő fotó URL', '')}" alt="Kampány Kép" style="max-height: 150px;">
                                </div>
                                <p>Kedves {nev}!</p>
                                <p>{formatted_body}</p>
                                <table style="margin-top: 40px; border-collapse: collapse;">
                                    <tr>
                                        <td style="padding-right: 20px; vertical-align: top;">
                                            <img src="{current_setting.get('Aláíró Fotó URL', '')}" alt="Profilkép" style="width: 80px; height: 80px; border-radius: 50%; object-fit: cover;">
                                        </td>
                                        <td style="vertical-align: middle;">
                                            <p style="margin: 0; font-size: 14px; color: #555555;">Üdvözlettel,</p>
                                            <p style="margin: 5px 0 0 0; font-size: 16px;"><strong>{current_setting.get('Aláíró Neve', '')}</strong></p>
                                            <p style="margin: 2px 0 0 0; font-size: 14px; color: #777777;">{current_setting.get('Aláíró Titulusa', '')}</p>
                                        </td>
                                    </tr>
                                </table>
                            </body>
                            </html>
                            """
                            try:
                                send_email_smtp(
                                    email_to,
                                    current_setting.get("E-mail Tárgya", ""),
                                    html_content,
                                )
                                sent_count += 1
                                time.sleep(random.uniform(1.0, 2.0))
                            except Exception as e:
                                st.error(
                                    f"Hiba a levél küldésekor ({email_to}): {e}"
                                )

                        if sent_count > 0:
                            st.balloons()
                        st.success(
                            f"Folyamat kész! {sent_count} db e-mail sikeresen"
                            f" kiküldve, {skipped_count} db hibás cím"
                            " kiszűrve."
                        )

elif menu == "🗑️ Nyers Leadek Törlése":
    st.title("🗑️ Nyers/Hibás Leadek Szelektív Törlése")

    if not is_director_or_assistant:
        st.warning("Nincs jogosultságod ehhez a menüponthoz.")
        st.stop()

    conn = get_db_connection()
    df_new = pd.read_sql_query(
        "SELECT * FROM leads WHERE status = 'Új' ORDER BY id DESC", conn
    )

    if df_new.empty:
        st.info("Jelenleg nincs 'Új' státuszú, kiosztatlan lead a rendszerben.")
    else:
        st.write(
            "Válaszd ki azokat a hibás vagy felesleges leadeket, amiket"
            " **véglegesen** törölni szeretnél az adatbázisból:"
        )

        selected_ids_to_delete = []
        for _, row in df_new.iterrows():
            chk = st.checkbox(
                f"[{row['source']}] {row['client_name']} ({row['email']}) - Tel:"
                f" {row['phone']} - Infó: {row['notes']}",
                key=f"del_{row['id']}",
            )
            if chk:
                selected_ids_to_delete.append(row["id"])

        st.divider()
        if st.button("🗑️ Kijelölt leadek végleges törlése", type="primary"):
            if selected_ids_to_delete:
                cursor = conn.cursor()
                placeholders = ",".join(["%s"] * len(selected_ids_to_delete))
                cursor.execute(
                    f"DELETE FROM leads WHERE id IN ({placeholders})",
                    selected_ids_to_delete,
                )
                conn.commit()
                st.cache_data.clear()
                st.success(
                    f"{len(selected_ids_to_delete)} db lead sikeresen törölve!"
                )
                time.sleep(1)
                st.rerun()
            else:
                st.warning("Nem jelöltél ki egyetlen leadet sem a törléshez!")
    conn.close()

elif menu == "Új Lead Feltöltés":
    st.title("➕ Új Lead Manuális Hozzáadása")
    with st.form("new_lead_form"):
        client_name = st.text_input("Ügyfél / Cégnév")
        phone = st.text_input("Telefonszám")
        email = st.text_input("E-mail cím")
        address = st.text_input("Cím / Székhely")

        source_type = st.selectbox(
            "Forrás típusa:",
            [
                "Egyedi Feladat / Lead",
                "Kivitelezői felelősség-biztosítás felülvizsgálat",
                "Promobox Kampány",
                "Vállalkozói Felmérés",
                "Ügyfélklub",
                "Évfordulós Felülvizsgálat",
                "Személyes Ajánlás",
            ],
        )

        lead_subject = st.text_input(
            "Tárgy / Feladat megnevezése (opcionális):",
            placeholder=(
                "pl. Flotta biztosítás, Szeptemberi Networking Est, Céges vagyon stb."
            ),
        )

        manual_note = st.text_area(
            "Kezdeti megjegyzés / Igényelt biztosítás típusa:",
            placeholder=(
                "pl. Flotta biztosítás iránt érdeklődik, jövő héten hívható."
            ),
        )

        submitted = st.form_submit_button("Lead Rögzítése", type="primary")

        if submitted and client_name:
            clean_email = email.strip()
            if clean_email:
                is_valid, clean_email, val_reason = validate_email_address(
                    clean_email
                )
                if not is_valid:
                    st.error(
                        f"⛔ Érvénytelen e-mail cím ('{email}'): {val_reason}. Kérlek, javítsd rögzítés előtt!"
                    )
                    st.stop()

            note_parts = []
            if lead_subject.strip():
                note_parts.append(f"Tárgy: {lead_subject.strip()}")
            if manual_note.strip():
                note_parts.append(manual_note.strip())
            final_note = " | ".join(note_parts)

            # Ha tanácsadó rögzít saját leadet, azonnal hozzárendeljük
            if not is_director_or_assistant and not is_manager:
                init_status = "Kiosztva"
                init_advisor = current_user["id"]
                init_assigned_at = datetime.datetime.now()
            else:
                init_status = "Új"
                init_advisor = None
                init_assigned_at = None

            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO leads (client_name, phone, email, address, source, status, assigned_advisor_id, assigned_at, notes)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    client_name,
                    phone,
                    clean_email,
                    address,
                    source_type,
                    init_status,
                    init_advisor,
                    init_assigned_at,
                    final_note,
                ),
            )
            conn.commit()
            conn.close()
            st.cache_data.clear()
            st.success(
                f"Új lead sikeresen rögzítve! (Forrás: {source_type})"
            )

elif menu == "📥 Toborzási Form Kiértékelés":
    st.title("📋 Toborzási Kérdőív Kiértékelés")

    if not is_director_or_assistant:
        st.warning("Nincs jogosultságod ehhez a menüponthoz.")
        st.stop()

    st.write(
        "Kattints az alábbi gombra a beérkezett Google Form válaszok manuális"
        " kiértékeléséhez, a visszajelző levelek kiküldéséhez és a CRM-be való rögzítéshez:"
    )

    if st.button("📥 Form válaszok kiértékelése", type="primary"):
        process_form_evaluations()

elif menu == "Felhasználók Kezelése (Jogosultságok)":
    st.title("👥 Felhasználók Kezelése & Jogosultságok")

    if not is_director_or_assistant:
        st.error("Csak az Igazgató és az Asszisztens kezelheti a felhasználókat.")
        st.stop()

    st.subheader("📋 Rendszerben lévő munkatársak")
    conn = get_db_connection()
    df_users = pd.read_sql_query(
        """
        SELECT u.id AS "ID", u.name AS "Név", u.username AS "Felhasználónév (Email)", 
               u.role AS "Szerepkör", m.name AS "Felettes Manager",
               CASE WHEN u.is_active = 1 THEN 'Aktív' ELSE 'Inaktív' END AS "Státusz"
        FROM users u
        LEFT JOIN users m ON u.manager_id = m.id
        ORDER BY u.id ASC
        """,
        conn,
    )
    conn.close()

    if not df_users.empty:
        st.dataframe(df_users, use_container_width=True)
    else:
        st.info("Még nincsenek rögzített munkatársak.")

    st.divider()

    st.subheader("✏️ Munkatárs Adatainak Módosítása & Jelszó Beállítása")

    all_users = get_cached_users()
    managers = [
        u
        for u in all_users
        if u.get("role") in ["Igazgató", "Manager"] and u.get("is_active") == 1
    ]

    manager_opts = {
        m["id"]: f"{m.get('name', 'Névtelen')} ({m.get('role', '')})"
        for m in managers
    }
    manager_opts[None] = "Nincs (Főigazgató alá tartozik)"

    user_opts = {
        u.get("id"): (
            f"{u.get('name', 'Névtelen')} ({u.get('username', 'Nincs email')}) -"
            f" {u.get('role', 'Nincs szerepkör')}"
        )
        for u in all_users
        if u and u.get("id")
    }

    if user_opts:
        selected_edit_id = st.selectbox(
            "Válaszd ki a módosítandó munkatársat:", options=list(user_opts.keys())
        )

        selected_user = next(
            (u for u in all_users if u.get("id") == selected_edit_id), None
        )

        if selected_user:
            with st.form("edit_user_form"):
                edit_name = st.text_input(
                    "Teljes Név", value=selected_user.get("name", "")
                )
                edit_username = st.text_input(
                    "Felhasználónév (E-mail cím)",
                    value=selected_user.get("username", ""),
                )

                edit_new_pw = st.text_input(
                    "Új jelszó beállítása (Hagyd üresen, ha nem akarod"
                    " módosítani):",
                    type="password",
                )

                roles = ["Manager", "Tanácsadó", "Asszisztens", "Igazgató"]
                current_role = selected_user.get("role", "Tanácsadó")
                role_idx = (
                    roles.index(current_role) if current_role in roles else 1
                )

                edit_role = st.selectbox(
                    "Szerepkör",
                    options=roles,
                    index=role_idx,
                )

                current_mgr = selected_user.get("manager_id")
                mgr_options = list(manager_opts.keys())
                mgr_idx = (
                    mgr_options.index(current_mgr)
                    if current_mgr in mgr_options
                    else mgr_options.index(None)
                )

                edit_manager = st.selectbox(
                    "Felettes Manager / Igazgató:",
                    options=mgr_options,
                    index=mgr_idx,
                    format_func=lambda x: manager_opts[x],
                )

                edit_active = st.checkbox(
                    "Aktív felhasználó (Beléphet a rendszerbe)",
                    value=bool(selected_user.get("is_active", 1)),
                )

                submit_edit = st.form_submit_button(
                    "Módosítások Mentése", type="primary"
                )

                if submit_edit:
                    try:
                        conn = get_db_connection()
                        cursor = conn.cursor()

                        if edit_new_pw.strip():
                            cursor.execute(
                                """
                                UPDATE users 
                                SET name = %s, username = %s, password = %s, role = %s, manager_id = %s, is_active = %s
                                WHERE id = %s
                                """,
                                (
                                    edit_name.strip(),
                                    edit_username.strip(),
                                    edit_new_pw.strip(),
                                    edit_role,
                                    edit_manager,
                                    1 if edit_active else 0,
                                    selected_edit_id,
                                ),
                            )
                        else:
                            cursor.execute(
                                """
                                UPDATE users 
                                SET name = %s, username = %s, role = %s, manager_id = %s, is_active = %s
                                WHERE id = %s
                                """,
                                (
                                    edit_name.strip(),
                                    edit_username.strip(),
                                    edit_role,
                                    edit_manager,
                                    1 if edit_active else 0,
                                    selected_edit_id,
                                ),
                            )

                        conn.commit()
                        conn.close()
                        st.cache_data.clear()
                        st.success(
                            f"Munkatárs adatai sikeresen frissítve: {edit_name}"
                        )
                        st.rerun()
                    except Exception as e:
                        st.error(f"Hiba a frissítés során: {e}")

    st.divider()

    st.subheader("➕ Új Munkatárs Hozzáadása")
    with st.form("add_user_form"):
        new_username = st.text_input("Felhasználónév (E-mail)")
        new_name = st.text_input("Munkatárs Teljes Neve")
        new_password = st.text_input("Kezdő Jelszó", type="password")
        new_role = st.selectbox(
            "Szerepkör", ["Manager", "Tanácsadó", "Asszisztens"]
        )

        selected_manager = st.selectbox(
            "Felettes Manager / Igazgató:",
            options=list(manager_opts.keys()),
            format_func=lambda x: manager_opts[x],
            key="new_user_mgr",
        )

        if st.form_submit_button("Felhasználó Létrehozása", type="primary"):
            if new_username and new_password and new_name:
                try:
                    conn = get_db_connection()
                    cursor = conn.cursor()
                    cursor.execute(
                        """
                        INSERT INTO users (username, password, name, role, manager_id, is_active)
                        VALUES (%s, %s, %s, %s, %s, 1)
                        """,
                        (
                            new_username.strip(),
                            new_password.strip(),
                            new_name.strip(),
                            new_role,
                            selected_manager,
                        ),
                    )
                    conn.commit()
                    conn.close()
                    st.cache_data.clear()
                    st.success(f"Munkatárs sikeresen hozzáadva: {new_name}")
                    st.rerun()
                except Exception as e:
                    st.error(f"Hiba a létrehozás során: {e}")

elif menu == "🔐 Saját Profil & Jelszócsere":
    st.title("🔐 Saját Profil & Jelszómódosítás")
    st.write(
        f"Bejelentkezve mint: **{current_user['name']}**"
        f" ({current_user['username']})"
    )

    with st.form("change_password_form"):
        old_pw = st.text_input("Jelenlegi jelszó", type="password")
        new_pw = st.text_input("Új jelszó", type="password")
        new_pw_confirm = st.text_input(
            "Új jelszó megerősítése", type="password"
        )
        submit_pw = st.form_submit_button("Jelszó Módosítása", type="primary")

        if submit_pw:
            if old_pw != current_user["password"]:
                st.error("A jelenlegi jelszó nem megfelelő!")
            elif new_pw != new_pw_confirm:
                st.error("A két új jelszó nem egyezik meg!")
            elif len(new_pw) < 6:
                st.warning(
                    "Az új jelszónak legalább 6 karakter hosszúnak kell lennie!"
                )
            else:
                conn = get_db_connection()
                cursor = conn.cursor()
                cursor.execute(
                    "UPDATE users SET password = %s WHERE id = %s",
                    (new_pw.strip(), current_user["id"]),
                )
                conn.commit()
                conn.close()
                st.session_state["user"]["password"] = new_pw.strip()
                st.cache_data.clear()
                st.success("Jelszavadat sikeresen megváltoztattad!")
