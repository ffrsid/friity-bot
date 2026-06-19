import os
import re
import uuid
import json
import random
import asyncio
import pathlib
import discord
import aiohttp
from discord import app_commands
from groq import AsyncGroq
from datetime import datetime, timezone
from collections import defaultdict
from threading import Thread
from flask import Flask

# ─────────────────────────────────────────────
#  C O N F I G
# ─────────────────────────────────────────────

DISCORD_BOT_TOKEN = os.environ["DISCORD_BOT_TOKEN"]
GROQ_API_KEY      = os.environ["GROQ_API_KEY"]
APPLICATION_ID    = int(os.environ.get("APPLICATION_ID", "1484975523510747348"))
GUILD_ID          = 1497005878153449634

groq_client = AsyncGroq(api_key=GROQ_API_KEY)
DISCORD_API_BASE   = "https://discord.com/api/v10"
COMPONENTS_V2_FLAG = 32768

CHANNEL_RULES       = 1497011818055467069
CHANNEL_PUNISHMENTS = 1497364541024112720
CHANNEL_OVERVIEW    = 1497364673379700848

STAFF_ALLOWED = {1162798183068467220, 1025178585104920656, 1497342710481420324, 1497342394499072080}
EMBED_ALLOWED = {1162798183068467220, 1025178585104920656}
BOT_OWNERS    = {1162798183068467220, 1025178585104920656}
ALLOWED_ROLES = {1497009109101183107}

# ─── Bad word filter ───
BANNED_WORDS = [
    "nigger", "nigga", "nigg4", "n1gger", "n1gga",
    "faggot", "fag", "f4ggot",
    "retard", "retarded",
    "kys",
]
BANNED_PATTERN = re.compile(r'\b(' + '|'.join(re.escape(w) for w in BANNED_WORDS) + r')\b', re.IGNORECASE)
# Strike tracker: {user_id: count}. After 3 strikes → notify staff.
word_strikes: dict[int, int] = defaultdict(int)
STRIKE_LIMIT = 3

TRYOUTER_ROLE_ID  = 1447060651003346995
POLL_ROLE_ID      = 1490466480318582804
POLL_PING_ROLE_ID = 1490463201450655835
POLL_CHANNEL_ID   = 1490463944245117108
POLL_NOTIF_CH     = 1490463201450655835
REQUIRED_ROLE_ID  = 1497010109824499923

# ─────────────────────────────────────────────
#  F L A S K
# ─────────────────────────────────────────────

flask_app = Flask('')

@flask_app.route('/')
def home(): return "Friity — Awaken Reborns — Online"

def keep_alive():
    t = Thread(target=lambda: flask_app.run(host='0.0.0.0', port=int(os.environ.get("PORT", 8080))))
    t.daemon = True; t.start()

# ─────────────────────────────────────────────
#  B O T
# ─────────────────────────────────────────────

class FriityBot(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        guild = discord.Object(id=GUILD_ID)
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)
        print(f"[SYNC] Slash commands synced to guild {GUILD_ID}")

client = FriityBot()
BOT_OWNER_ID: int | None = None

@client.tree.error
async def on_app_command_error(interaction, error):
    print(f"[TREE ERROR] {type(error).__name__}: {error}")
    try:
        if not interaction.response.is_done():
            await interaction.response.send_message(f"Error: {error}", ephemeral=True)
    except:
        pass

def has_perm(member):
    if member.guild_permissions.administrator: return True
    return any(r.id in ALLOWED_ROLES for r in member.roles) or member.id in STAFF_ALLOWED

def is_bot_owner(user):
    return user.id in BOT_OWNERS

# ─────────────────────────────────────────────
#  A P I   H E L P E R S
# ─────────────────────────────────────────────

async def api_post(channel_id, payload):
    url = f"{DISCORD_API_BASE}/channels/{channel_id}/messages"
    headers = {"Authorization": f"Bot {DISCORD_BOT_TOKEN}", "Content-Type": "application/json"}
    async with aiohttp.ClientSession() as s:
        async with s.post(url, json=payload, headers=headers) as r:
            try: return await r.json()
            except: return {}

async def ia_respond(interaction, payload):
    url = f"{DISCORD_API_BASE}/interactions/{interaction.id}/{interaction.token}/callback"
    async with aiohttp.ClientSession() as s:
        await s.post(url, json={"type": 4, "data": payload}, headers={"Content-Type": "application/json"})

async def ia_update(interaction, payload):
    url = f"{DISCORD_API_BASE}/interactions/{interaction.id}/{interaction.token}/callback"
    async with aiohttp.ClientSession() as s:
        await s.post(url, json={"type": 7, "data": payload}, headers={"Content-Type": "application/json"})

async def ia_defer(interaction):
    url = f"{DISCORD_API_BASE}/interactions/{interaction.id}/{interaction.token}/callback"
    async with aiohttp.ClientSession() as s:
        await s.post(url, json={"type": 6}, headers={"Content-Type": "application/json"})

async def ia_followup(interaction, content):
    url = f"{DISCORD_API_BASE}/webhooks/{APPLICATION_ID}/{interaction.token}"
    async with aiohttp.ClientSession() as s:
        await s.post(url, json={"content": content, "flags": 64}, headers={"Content-Type": "application/json"})

async def ia_edit(interaction, payload):
    url = f"{DISCORD_API_BASE}/webhooks/{APPLICATION_ID}/{interaction.token}/messages/@original"
    async with aiohttp.ClientSession() as s:
        await s.patch(url, json=payload, headers={"Content-Type": "application/json"})

async def ia_modal(interaction, custom_id, title, components):
    url = f"{DISCORD_API_BASE}/interactions/{interaction.id}/{interaction.token}/callback"
    async with aiohttp.ClientSession() as s:
        await s.post(url, json={"type": 9, "data": {"custom_id": custom_id, "title": title, "components": components}}, headers={"Content-Type": "application/json"})

async def ia_followup_rich(interaction, payload):
    url = f"{DISCORD_API_BASE}/webhooks/{APPLICATION_ID}/{interaction.token}"
    async with aiohttp.ClientSession() as s:
        await s.post(url, json=payload, headers={"Content-Type": "application/json"})

# ─────────────────────────────────────────────
#  W E B H O O K   H E L P E R S
# ─────────────────────────────────────────────

async def get_or_create_webhook(channel_id):
    url = f"{DISCORD_API_BASE}/channels/{channel_id}/webhooks"
    headers = {"Authorization": f"Bot {DISCORD_BOT_TOKEN}", "Content-Type": "application/json"}
    async with aiohttp.ClientSession() as s:
        async with s.get(url, headers=headers) as r:
            webhooks = await r.json()
            if isinstance(webhooks, list):
                for wh in webhooks:
                    if wh.get("name") == "Friity Embed":
                        return wh["id"], wh["token"]
        async with s.post(url, json={"name": "Friity Embed"}, headers=headers) as r:
            wh = await r.json()
            return wh.get("id"), wh.get("token")

async def webhook_send(channel_id, payload, username=None, avatar_url=None):
    wh_id, wh_token = await get_or_create_webhook(channel_id)
    if not wh_id or not wh_token:
        return await api_post(channel_id, payload)
    url = f"{DISCORD_API_BASE}/webhooks/{wh_id}/{wh_token}?wait=true"
    data = {**payload}
    if username: data["username"] = username
    if avatar_url: data["avatar_url"] = avatar_url
    async with aiohttp.ClientSession() as s:
        async with s.post(url, json=data, headers={"Content-Type": "application/json"}) as r:
            try: return await r.json()
            except: return {}

# ─────────────────────────────────────────────
#  E M B E D   P A Y L O A D S
# ─────────────────────────────────────────────

LANG_OPTIONS = [
    {"label": "English",   "value": "en", "emoji": {"id": "1499826848035766454", "name": "emoji_3"}},
    {"label": "Español",   "value": "es", "emoji": {"id": "1499826873226629241", "name": "emoji_5"}},
    {"label": "Português", "value": "pt", "emoji": {"id": "1499826860794708069", "name": "emoji_4"}},
]

PUNISHMENTS_CONTENT = {
    "en": (
        "## CELESTIALS DRAGONS  ╱  SANCTIONS SYSTEM\n"
        "-# ╰─ All sanctions are applied based on severity and member history.\n\n"
        "**I.  WARNING** ─ Formal warning. Three warns = blacklist 1 month.\n"
        "**II.  MUTE** ─ Temporary removal of communication privileges.\n"
        "**III.  TEMP BAN** ─ First = 1 month. Increases until permanent.\n"
        "**IV.  PERM BAN** ─ No appeal. For severe violations.\n\n"
        "**─ Strict violations (immediate perm ban) ─**\n"
        "Leaks · Doxxing · Grooming · CP jokes · Threats\n\n"
        "-# ╰─ Awaken Reborns  ·  Punishments"
    ),
    "es": (
        "## CELESTIALS DRAGONS  ╱  SISTEMA DE SANCIONES\n"
        "-# ╰─ Todas las sanciones se aplican según gravedad e historial.\n\n"
        "**I.  ADVERTENCIA** ─ Advertencia formal. Tres = blacklist 1 mes.\n"
        "**II.  MUTE** ─ Eliminación temporal de privilegios de comunicación.\n"
        "**III.  BAN TEMP** ─ Primera = 1 mes. Incrementa hasta permanente.\n"
        "**IV.  BAN PERM** ─ Sin apelación. Para violaciones graves.\n\n"
        "**─ Violaciones estrictas (ban inmediato) ─**\n"
        "Leaks · Doxxing · Grooming · CP jokes · Amenazas\n\n"
        "-# ╰─ Awaken Reborns  ·  Punishments"
    ),
    "pt": (
        "## CELESTIALS DRAGONS  ╱  SISTEMA DE SANÇÕES\n"
        "-# ╰─ Todas as sanções são aplicadas com base na gravidade e histórico.\n\n"
        "**I.  AVISO** ─ Aviso formal. Três = blacklist 1 mês.\n"
        "**II.  MUTE** ─ Remoção temporária dos privilégios de comunicação.\n"
        "**III.  BAN TEMP** ─ Primeira = 1 mês. Aumenta até permanente.\n"
        "**IV.  BAN PERM** ─ Sem apelação. Para violações graves.\n\n"
        "**─ Violações estritas (ban imediato) ─**\n"
        "Leaks · Doxxing · Grooming · CP jokes · Ameaças\n\n"
        "-# ╰─ Awaken Reborns  ·  Punishments"
    ),
}

def build_pun_accept():
    return {"flags": 1 << 15, "components": [{"type": 17, "components": [
        {"type": 10, "content": "─ By accepting, you acknowledge that you have read and understood the punishment system of **Awaken Reborns**.\n╰─ Violations will result in the sanctions described ─ ignorance is __not__ an excuse."},
        {"type": 14, "divider": True, "spacing": 1},
        {"type": 9, "components": [{"type": 10, "content": "-# ╰─ Tap to confirm you understand."}],
         "accessory": {"type": 2, "style": 3, "label": "Accepted", "custom_id": "accept_punishments", "emoji": {"id": "1497991468584014025", "name": "emoji_2"}}}
    ]}]}

def build_pun_lang():
    return {"flags": 1 << 15, "components": [
        {"type": 17, "components": [
            {"type": 10, "content": "─ Choose your language to view the punishment system.\n╰─ The content will be shown below."},
            {"type": 14, "divider": True, "spacing": 1},
            {"type": 10, "content": "-# ╰─ Select your language below."}
        ]},
        {"type": 1, "components": [{"type": 3, "custom_id": "punish_lang_select", "placeholder": "Select your language...", "options": LANG_OPTIONS}]}
    ]}

def build_pun_content(lang):
    return {"flags": 1 << 15, "components": [
        {"type": 17, "components": [{"type": 10, "content": PUNISHMENTS_CONTENT[lang]}]},
        {"type": 1, "components": [{"type": 2, "style": 1, "label": "Back", "custom_id": "back_to_langs"}]}
    ]}

# ─────────────────────────────────────────────
#  R U L E S   V 2   ( T Y P O G R A P H Y )
# ─────────────────────────────────────────────

RULES_WEBHOOK_NAME = "Rules-Placeholder"
RULES_WEBHOOK_AVATAR = "https://cdn.discordapp.com/attachments/1480321316996517930/1513263827905413202/9566-rules.png"
CHANNEL_GENERAL = 1497005878732390536

def _bold(text):
    n = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    b = "𝗔𝗕𝗖𝗗𝗘𝗙𝗚𝗛𝗜𝗝𝗞𝗟𝗠𝗡𝗢𝗣𝗤𝗥𝗦𝗧𝗨𝗩𝗪𝗫𝗬𝗭𝗮𝗯𝗰𝗱𝗲𝗳𝗴𝗵𝗶𝗷𝗸𝗹𝗺𝗻𝗼𝗽𝗾𝗿𝘀𝘁𝘂𝘃𝘄𝘅𝘆𝘇𝟬𝟭𝟮𝟯𝟰𝟱𝟲𝟳𝟴𝟵"
    return "".join(b[n.find(c)] if n.find(c) != -1 else c for c in text)

def _italic(text):
    n = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
    i = "𝘈𝘉𝘊𝘋𝘌𝘍𝘎𝘏𝘐𝘑𝘒𝘓𝘔𝘕𝘖𝘗𝘘𝘙𝘚𝘛𝘜𝘝𝘞𝘟𝘠𝘡𝘢𝘣𝘤𝘥𝘦𝘧𝘨𝘩𝘪𝘫𝘬𝘭𝘮𝘯𝘰𝘱𝘲𝘳𝘴𝘵𝘶𝘷𝘸𝘹𝘺𝘻"
    return "".join(i[n.find(c)] if n.find(c) != -1 else c for c in text)

def _serif(text):
    n = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
    s = "𝐀𝐁𝐂𝐃𝐄𝐅𝐆𝐇𝐈𝐉𝐊𝐋𝐌𝐍𝐎𝐏𝐐𝐑𝐒𝐓𝐔𝐕𝐖𝐗𝐘𝐙𝐚𝐛𝐜𝐝𝐞𝐟𝐠𝐡𝐢𝐣𝐤𝐥𝐦𝐧𝐨𝐩𝐪𝐫𝐬𝐭𝐮𝐯𝐰𝐱𝐲𝐳"
    return "".join(s[n.find(c)] if n.find(c) != -1 else c for c in text)

_R_DIV  = "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
_R_THIN = "· · · · · · · · · · · · · · · ·"

RULES_V2_CONTENT = {
    "en": {
        "header_sub": "Official Server Regulations",
        "heading": "R U L E S",
        "intro_text": "## Welcome to Awaken Reborns\n-# Read and respect the following regulations before participating in this server.\n-# Ignorance of the rules is not a valid excuse.\n-# " + _R_DIV,
        "nav_punishments": "Punishments", "nav_overview": "Overview", "nav_general": "General",
        "sections": [
            {"num": "I",   "title": "RACISM",            "body": "Any form of racism — slurs, race-based remarks or religious discrimination — is strictly prohibited and will result in immediate action."},
            {"num": "II",  "title": "COMMON SENSE",       "body": "Be respectful at all times. Offensive jokes, Nazi references or family-related insults are not tolerated under any circumstance."},
            {"num": "III", "title": "NSFW",               "body": "Sharing +18 or adult content of any kind is strictly forbidden. Violation results in a permanent ban with no appeal."},
            {"num": "IV",  "title": "ADVERTISING",        "body": "Self-promotion, advertising other clans or inviting to external servers is prohibited."},
            {"num": "V",   "title": "SPAM / FLOOD",       "body": "Sending 5 or more consecutive messages or flooding with 8+ lines of text is not allowed."},
            {"num": "VI",  "title": "SENSITIVE CONTENT",  "body": "Jokes referencing assault, abuse or suicide will result in an immediate blacklist or permanent ban."},
        ],
        "sanctions_title": "SANCTIONS",
        "sanctions_rows": [("1 Warning", "1 hour mute"), ("2 Warnings", "6 hour mute"), ("3 Warnings", "Permanent ban  ·  Appealable")],
        "footer": "Awaken Reborns  ·  Official Rules",
        "lang_prompt": "Select a language to display the rules in.",
        "btn_en": "English", "btn_es": "Español", "btn_pt": "Português",
    },
    "es": {
        "header_sub": "Regulaciones Oficiales del Servidor",
        "heading": "R E G L A S",
        "intro_text": "## Bienvenido a Awaken Reborns\n-# Lee y respeta las siguientes regulaciones antes de participar en este servidor.\n-# El desconocimiento de las reglas no es una excusa valida.\n-# " + _R_DIV,
        "nav_punishments": "Sanciones", "nav_overview": "Descripcion", "nav_general": "General",
        "sections": [
            {"num": "I",   "title": "RACISMO",           "body": "Cualquier forma de racismo — insultos, comentarios raciales o discriminacion religiosa — esta estrictamente prohibida y resultara en accion inmediata."},
            {"num": "II",  "title": "SENTIDO COMUN",      "body": "Se respetuoso en todo momento. Los chistes ofensivos, referencias nazis o insultos hacia la familia de otros no estan permitidos."},
            {"num": "III", "title": "NSFW",               "body": "Prohibido enviar contenido +18 de cualquier tipo. La violacion resulta en baneo permanente sin posibilidad de apelacion."},
            {"num": "IV",  "title": "PUBLICIDAD",         "body": "Prohibido promocionarse, publicitar otros clanes o invitar a servidores externos."},
            {"num": "V",   "title": "SPAM / FLOOD",       "body": "No se permite enviar 5 o mas mensajes consecutivos ni hacer flood con mas de 8 lineas de texto."},
            {"num": "VI",  "title": "TEMAS SENSIBLES",    "body": "Los chistes sobre abuso o suicidio resultaran en blacklist o baneo inmediato."},
        ],
        "sanctions_title": "SANCIONES",
        "sanctions_rows": [("1 Advertencia", "Mute de 1 hora"), ("2 Advertencias", "Mute de 6 horas"), ("3 Advertencias", "Baneo permanente  ·  Apelable")],
        "footer": "Awaken Reborns  ·  Reglamento Oficial",
        "lang_prompt": "Selecciona un idioma para mostrar las reglas.",
        "btn_en": "English", "btn_es": "Español", "btn_pt": "Português",
    },
    "pt": {
        "header_sub": "Regulamentos Oficiais do Servidor",
        "heading": "R E G R A S",
        "intro_text": "## Bem-vindo ao Awaken Reborns\n-# Leia e respeite os regulamentos abaixo antes de participar deste servidor.\n-# O desconhecimento das regras nao e uma justificativa valida.\n-# " + _R_DIV,
        "nav_punishments": "Punicoes", "nav_overview": "Visao Geral", "nav_general": "Geral",
        "sections": [
            {"num": "I",   "title": "RACISMO",           "body": "Qualquer forma de racismo — insultos, comentarios raciais ou discriminacao religiosa — nao sera tolerada em nenhuma circunstancia."},
            {"num": "II",  "title": "BOM SENSO",          "body": "Seja respeitoso. Piadas ofensivas, referencias nazistas ou insultos sobre a familia de outros nao sao permitidos."},
            {"num": "III", "title": "NSFW",               "body": "Proibido enviar conteudo +18 de qualquer tipo. A violacao resultara em banimento permanente sem apelacao."},
            {"num": "IV",  "title": "AUTOPROMOCAO",       "body": "Proibido se autopromover, divulgar outros clas ou convidar para servidores externos."},
            {"num": "V",   "title": "SPAM",               "body": "Proibido spam com 5 ou mais mensagens consecutivas ou mensagens com mais de 8 linhas."},
            {"num": "VI",  "title": "CONTEUDO SENSIVEL",  "body": "Piadas sobre abuso ou suicidio resultarao em banimento ou blacklist imediato."},
        ],
        "sanctions_title": "PUNICOES",
        "sanctions_rows": [("1 Aviso", "Mute de 1 hora"), ("2 Avisos", "Mute de 6 horas"), ("3 Avisos", "Banimento permanente  ·  Apelavel")],
        "footer": "Awaken Reborns  ·  Regras Oficiais",
        "lang_prompt": "Selecione um idioma para exibir as regras.",
        "btn_en": "English", "btn_es": "Español", "btn_pt": "Português",
    },
}

def _rules_section_comps(sections):
    comps = []
    for i, s in enumerate(sections):
        comps.append({"type": 10, "content": f"**{_serif(s['num']+'.')}  {_bold(s['title'])}**\n{s['body']}"})
        if i < len(sections) - 1:
            comps.append({"type": 14, "divider": True, "spacing": 1})
    return comps

def _rules_sanctions_text(rows):
    return "\n".join(f"{_serif(w)}  **->**  {r}" for w, r in rows)

def _channel_url(cid):
    return f"https://discord.com/channels/{GUILD_ID}/{cid}"

def build_rules_intro(lang="en"):
    d = RULES_V2_CONTENT[lang]
    return {"flags": 1 << 15, "components": [
        {"type": 10, "content": d["intro_text"]},
        {"type": 1, "components": [
            {"type": 2, "style": 5, "label": d["nav_punishments"], "url": _channel_url(CHANNEL_PUNISHMENTS)},
            {"type": 2, "style": 5, "label": d["nav_overview"],    "url": _channel_url(CHANNEL_OVERVIEW)},
            {"type": 2, "style": 5, "label": d["nav_general"],     "url": _channel_url(CHANNEL_GENERAL)},
        ]}
    ]}

def build_rules_payload(lang="en"):
    d = RULES_V2_CONTENT[lang]
    sec = _rules_section_comps(d["sections"])
    san = _rules_sanctions_text(d["sanctions_rows"])
    return {"flags": 1 << 15, "components": [
        {"type": 17, "accent_color": 0x2b2d42, "components": [
            {"type": 10, "content": f"# {_bold('AWAKEN REBORNS')}\n-# {_italic(d['header_sub'])}\n-# {_R_DIV}"},
            {"type": 10, "content": f"## {_bold(d['heading'])}"},
            {"type": 14, "divider": True, "spacing": 1},
            *sec,
            {"type": 14, "divider": True, "spacing": 2},
            {"type": 10, "content": f"**{_bold(d['sanctions_title'])}**\n-# {_R_THIN}\n{san}"},
            {"type": 14, "divider": True, "spacing": 1},
            {"type": 9, "components": [{"type": 10, "content": f"-# {d['footer']}"}],
             "accessory": {"type": 2, "style": 2, "label": "Language", "custom_id": "rules_open_lang"}},
        ]},
        {"type": 14, "divider": True, "spacing": 1},
        {"type": 1, "components": [
            {"type": 8, "custom_id": "rules_channel_nav", "placeholder": "Navigate to a channel...", "channel_types": [0], "max_values": 1}
        ]}
    ]}

def build_rules_lang_prompt(rules_msg_id, current_lang="en"):
    d = RULES_V2_CONTENT[current_lang]
    buttons = []
    for code, key in [("en", "btn_en"), ("es", "btn_es"), ("pt", "btn_pt")]:
        if code == current_lang:
            buttons.append({"type": 2, "style": 1, "label": d[key], "custom_id": f"rlang_noop_{code}", "disabled": True})
        else:
            buttons.append({"type": 2, "style": 2, "label": d[key], "custom_id": f"rlang_{code}:{rules_msg_id}"})
    return {"flags": 64, "content": d["lang_prompt"], "components": [{"type": 1, "components": buttons}]}

# Keep legacy for backward compat
def build_rules_embed():
    return build_rules_payload("en")

def build_overview_embed():
    return {"flags": 1 << 15, "components": [{"type": 17, "components": [{"type": 10, "content": (
        "## CELESTIALS DRAGONS  ╱  OVERVIEW\n"
        "-# ╰─ Welcome to Awaken Reborns.\n\n"
        "─ Official competitive TSB clan in **TSBL** (TSB LATAM).\n"
        "─ Competing in SAE (East) and SAW (West) regions.\n\n"
        f"**─ Channels ─**\n<#{CHANNEL_RULES}> ─ Rules\n<#{CHANNEL_PUNISHMENTS}> ─ Punishments\n\n"
        "-# ╰─ Awaken Reborns  ·  Overview"
    )}]}]}

# ─────────────────────────────────────────────
#  S T A F F   P A N E L   P A Y L O A D S
# ─────────────────────────────────────────────

CMD_DETAILS = {
    "tier": {
        "en": "## `>tier` ─ Assign Phases\n```\n>tier <phase> <subtier> <class> [@user] <region> [note: text]\n```\n**Phases:** `0` `1` `2` `3` `4` `5` `app`\n**Subtiers:** `low` `mid` `high`\n**Classes:** `weak` `stable` `strong`\n**Regions:** `sp` `mi` `da` `la`\n\n**Example:**\n```\n>tier 1 high stable @player sp note: great performance\n```\n╰─ Requires **TRYOUTER** role.",
        "es": "## `>tier` ─ Asignar Phases\n```\n>tier <phase> <subtier> <clase> [@user] <región> [note: texto]\n```\n**Phases:** `0` `1` `2` `3` `4` `5` `app`\n**Subtiers:** `low` `mid` `high`\n**Clases:** `weak` `stable` `strong`\n**Regiones:** `sp` `mi` `da` `la`\n\n**Ejemplo:**\n```\n>tier 1 high stable @jugador sp note: gran rendimiento\n```\n╰─ Requiere rol **TRYOUTER**.",
        "pt": "## `>tier` ─ Atribuir Phases\n```\n>tier <phase> <subtier> <classe> [@user] <região> [note: texto]\n```\n**Phases:** `0` `1` `2` `3` `4` `5` `app`\n**Subtiers:** `low` `mid` `high`\n**Classes:** `weak` `stable` `strong`\n**Regiões:** `sp` `mi` `da` `la`\n\n**Exemplo:**\n```\n>tier 1 high stable @jogador sp note: ótimo desempenho\n```\n╰─ Requer papel **TRYOUTER**.",
    },
    "mods": {
        "en": "## `>mods` ─ Staff Help\n```\n>mods <question>\n```\nAsk Friity about any staff command.\n\n**Examples:**\n```\n>mods how do I use the tier command?\n>mods how do I create a poll?\n>mods how does activity check work?\n```\n╰─ Instant hardcoded answers ─ no AI.",
        "es": "## `>mods` ─ Ayuda de Staff\n```\n>mods <pregunta>\n```\nPreguntale a Friity sobre cualquier comando de staff.\n\n**Ejemplos:**\n```\n>mods cómo uso el comando tier?\n>mods cómo creo una encuesta?\n>mods cómo funciona el activity check?\n```\n╰─ Respuestas instantáneas ─ sin IA.",
        "pt": "## `>mods` ─ Ajuda de Staff\n```\n>mods <pergunta>\n```\nPergunte ao Friity sobre qualquer comando de staff.\n\n**Exemplos:**\n```\n>mods como uso o comando tier?\n>mods como crio uma enquete?\n>mods como funciona o activity check?\n```\n╰─ Respostas instantâneas ─ sem IA.",
    },
    "poll": {
        "en": "## `>poll` ─ Create Polls\n```\n>poll <question> | <opt1> | <opt2> vote: N\n>poll <question> | <opt1> | <opt2> time: N unit\n```\n**Time units:** `second` `minute` `hour` `day` `week`\n\n**Examples:**\n```\n>poll Best region? | SAE | SAW vote: 20\n>poll Active this week? | Yes | No time: 24 hours\n```\n╰─ Requires **PollsEvent** role. Polls channel only.",
        "es": "## `>poll` ─ Crear Encuestas\n```\n>poll <pregunta> | <op1> | <op2> vote: N\n>poll <pregunta> | <op1> | <op2> time: N unidad\n```\n**Unidades:** `second` `minute` `hour` `day` `week`\n\n**Ejemplos:**\n```\n>poll Mejor región? | SAE | SAW vote: 20\n>poll Activos? | Sí | No time: 24 hours\n```\n╰─ Requiere rol **PollsEvent**. Solo canal de polls.",
        "pt": "## `>poll` ─ Criar Enquetes\n```\n>poll <pergunta> | <op1> | <op2> vote: N\n>poll <pergunta> | <op1> | <op2> time: N unidade\n```\n**Unidades:** `second` `minute` `hour` `day` `week`\n\n**Exemplos:**\n```\n>poll Melhor região? | SAE | SAW vote: 20\n>poll Ativos? | Sim | Não time: 24 hours\n```\n╰─ Requer papel **PollsEvent**. Apenas canal de polls.",
    },
    "activity": {
        "en": "## `?activity check` ─ Activity Checks\n```\n?activity check <message> @everyone\n```\n**How it works:**\n```\nReact  ─  streak +1\nMiss   ─  streak resets to 0\n```\n**Example:**\n```\n?activity check Weekly check! @everyone\n```\n╰─ Only **bot owner** can launch activity checks.",
        "es": "## `?activity check` ─ Activity Checks\n```\n?activity check <mensaje> @everyone\n```\n**Cómo funciona:**\n```\nReaccionar  ─  streak +1\nSaltarse    ─  streak vuelve a 0\n```\n**Ejemplo:**\n```\n?activity check Activity semanal! @everyone\n```\n╰─ Solo el **owner del bot** puede lanzarlo.",
        "pt": "## `?activity check` ─ Activity Checks\n```\n?activity check <mensagem> @everyone\n```\n**Como funciona:**\n```\nReagir   ─  streak +1\nPerder   ─  streak volta a 0\n```\n**Exemplo:**\n```\n?activity check Activity semanal! @everyone\n```\n╰─ Apenas o **dono do bot** pode lançar.",
    },
}

SETTINGS_CONTENT = {
    "en": (
        "## SETTINGS  ╱  Command Reference\n"
        "-# ╰─ All available staff commands.\n\n"
        "```\n"
        "/staffpanel     ─  Open this panel\n"
        ">tier           ─  Assign competitive phase\n"
        ">mods           ─  Ask about any command\n"
        ">ask            ─  AI assistant (clan/TSBL info)\n"
        ">poll           ─  Create a poll\n"
        ">info           ─  View Roblox profile\n"
        "?activity check ─  Launch activity check\n"
        "/setuppunishments ─  Send punishments embed\n"
        "/setuprules       ─  Send rules embed\n"
        "/setupoverview    ─  Send overview embed\n"
        "```\n"
        "-# ╰─ Awaken Reborns  ·  Friity Staff"
    ),
    "es": (
        "## SETTINGS  ╱  Referencia de Comandos\n"
        "-# ╰─ Todos los comandos de staff disponibles.\n\n"
        "```\n"
        "/staffpanel     ─  Abrir este panel\n"
        ">tier           ─  Asignar phase competitiva\n"
        ">mods           ─  Preguntar sobre un comando\n"
        ">ask            ─  Asistente IA (info clan/TSBL)\n"
        ">poll           ─  Crear una encuesta\n"
        ">info           ─  Ver perfil de Roblox\n"
        "?activity check ─  Lanzar activity check\n"
        "/setuppunishments ─  Enviar embed de sanciones\n"
        "/setuprules       ─  Enviar embed de reglas\n"
        "/setupoverview    ─  Enviar embed de overview\n"
        "```\n"
        "-# ╰─ Awaken Reborns  ·  Friity Staff"
    ),
    "pt": (
        "## SETTINGS  ╱  Referência de Comandos\n"
        "-# ╰─ Todos os comandos de staff disponíveis.\n\n"
        "```\n"
        "/staffpanel     ─  Abrir este painel\n"
        ">tier           ─  Atribuir phase competitiva\n"
        ">mods           ─  Perguntar sobre um comando\n"
        ">ask            ─  Assistente IA (info clã/TSBL)\n"
        ">poll           ─  Criar uma enquete\n"
        ">info           ─  Ver perfil Roblox\n"
        "?activity check ─  Lançar activity check\n"
        "/setuppunishments ─  Enviar embed de punições\n"
        "/setuprules       ─  Enviar embed de regras\n"
        "/setupoverview    ─  Enviar embed de overview\n"
        "```\n"
        "-# ╰─ Awaken Reborns  ·  Friity Staff"
    ),
}

def build_settings(lang):
    return {
        "flags": COMPONENTS_V2_FLAG | 64,
        "components": [{"type": 17, "components": [
            {"type": 10, "content": SETTINGS_CONTENT[lang]},
            {"type": 14, "divider": True, "spacing": 1},
            {"type": 1, "components": [
                {"type": 2, "style": 2, "label": "Back", "custom_id": f"sp:back:{lang}"},
            ]},
            {"type": 1, "components": [{"type": 3, "custom_id": f"sp:lang:{lang}", "placeholder": "Language / Idioma / Língua", "options": LANG_OPTIONS}]},
        ]}]
    }

def build_cmd_detail(cmd, lang):
    content = CMD_DETAILS.get(cmd, {}).get(lang, "## Updating...\n─ This section is being updated.")
    return {
        "flags": COMPONENTS_V2_FLAG | 64,
        "components": [{"type": 17, "components": [
            {"type": 10, "content": content},
            {"type": 14, "divider": True, "spacing": 1},
            {"type": 1, "components": [{"type": 2, "style": 2, "label": "Back", "custom_id": f"sp:back:{lang}"}]},
            {"type": 1, "components": [{"type": 3, "custom_id": f"sp:lang:{lang}", "placeholder": "Language / Idioma / Língua", "options": LANG_OPTIONS}]},
        ]}]
    }

def build_embeds_panel(lang, user_id):
    if user_id not in EMBED_ALLOWED:
        locked = {"en": "## Embeds / Containers\n-# ╰─ Access Denied\n\n─ This section is **locked**.\n╰─ Only **Sid** and **Space** can launch embeds.", "es": "## Embeds / Containers\n-# ╰─ Acceso Denegado\n\n─ Esta sección está **bloqueada**.\n╰─ Solo **Sid** y **Space** pueden lanzar embeds.", "pt": "## Embeds / Containers\n-# ╰─ Acesso Negado\n\n─ Esta seção está **bloqueada**.\n╰─ Apenas **Sid** e **Space** podem lançar embeds."}
        return {"flags": COMPONENTS_V2_FLAG | 64, "components": [{"type": 17, "components": [
            {"type": 10, "content": locked[lang]},
            {"type": 14, "divider": True, "spacing": 1},
            {"type": 1, "components": [{"type": 2, "style": 2, "label": "Back", "custom_id": f"sp:back:{lang}"}]},
        ]}]}

    labels = {
        "en": {"title": "## Embeds / Containers", "sub": "-# ╰─ Launch official clan embeds.", "lr": "Launch Rules", "lp": "Launch Punishments", "lo": "Launch Overview", "back": "Back", "ft": "-# ╰─ Only Sid and Space can launch embeds."},
        "es": {"title": "## Embeds / Containers", "sub": "-# ╰─ Lanzar embeds oficiales del clan.", "lr": "Lanzar Reglas", "lp": "Lanzar Sanciones", "lo": "Lanzar Overview", "back": "Volver", "ft": "-# ╰─ Solo Sid y Space pueden lanzar embeds."},
        "pt": {"title": "## Embeds / Containers", "sub": "-# ╰─ Lançar embeds oficiais do clã.", "lr": "Lançar Regras", "lp": "Lançar Punições", "lo": "Lançar Overview", "back": "Voltar", "ft": "-# ╰─ Apenas Sid e Space podem lançar embeds."},
    }
    L = labels[lang]
    return {"flags": COMPONENTS_V2_FLAG | 64, "components": [{"type": 17, "components": [
        {"type": 10, "content": L["title"]},
        {"type": 10, "content": L["sub"]},
        {"type": 14, "divider": True, "spacing": 1},
        {"type": 10, "content": f"─ **Rules** ─ <#{CHANNEL_RULES}>\n─ **Punishments** ─ <#{CHANNEL_PUNISHMENTS}>\n─ **Overview** ─ <#{CHANNEL_OVERVIEW}>"},
        {"type": 14, "divider": True, "spacing": 1},
        {"type": 1, "components": [
            {"type": 2, "style": 3, "label": L["lr"], "custom_id": f"sp:launch_rules:{lang}"},
            {"type": 2, "style": 3, "label": L["lp"], "custom_id": f"sp:launch_pun:{lang}"},
            {"type": 2, "style": 3, "label": L["lo"], "custom_id": f"sp:launch_ov:{lang}"},
        ]},
        {"type": 14, "divider": True, "spacing": 1},
        {"type": 1, "components": [{"type": 2, "style": 2, "label": L["back"], "custom_id": f"sp:back:{lang}"}]},
        {"type": 10, "content": L["ft"]},
    ]}]}

def build_main_panel(lang="en"):
    labels = {
        "en": {"title": "## CELESTIALS DRAGONS  ╱  STAFF PANEL", "sub": "-# ╰─ Type a keyword in the modal to navigate.",
               "body": "```\ncreate_embed       ─  Custom embed / container creator\nguia_create_embed  ─  Full guide & examples for create_embed\n```\n-# ╰─ Other sections coming soon.",
               "ft": "-# ╰─ Awaken Reborns  ·  Friity Staff", "lang": "-# ╰─ Language:"},
        "es": {"title": "## CELESTIALS DRAGONS  ╱  PANEL DE STAFF", "sub": "-# ╰─ Escribí una palabra clave en el modal para navegar.",
               "body": "```\ncreate_embed       ─  Creador de embed / container custom\nguia_create_embed  ─  Guía completa y ejemplos de create_embed\n```\n-# ╰─ Otras secciones próximamente.",
               "ft": "-# ╰─ Awaken Reborns  ·  Friity Staff", "lang": "-# ╰─ Idioma:"},
        "pt": {"title": "## CELESTIALS DRAGONS  ╱  PAINEL DE STAFF", "sub": "-# ╰─ Digite uma palavra-chave no modal para navegar.",
               "body": "```\ncreate_embed       ─  Criador de embed / container custom\nguia_create_embed  ─  Guia completo e exemplos do create_embed\n```\n-# ╰─ Outras seções em breve.",
               "ft": "-# ╰─ Awaken Reborns  ·  Friity Staff", "lang": "-# ╰─ Idioma:"},
    }
    L = labels[lang]
    return {"flags": COMPONENTS_V2_FLAG | 64, "components": [{"type": 17, "components": [
        {"type": 10, "content": L["title"]},
        {"type": 10, "content": L["sub"]},
        {"type": 14, "divider": True, "spacing": 1},
        {"type": 10, "content": L["body"]},
        {"type": 14, "divider": True, "spacing": 1},
        {"type": 10, "content": L["lang"]},
        {"type": 1, "components": [{"type": 3, "custom_id": f"sp:lang:{lang}", "placeholder": "Language / Idioma / Língua", "options": LANG_OPTIONS}]},
        {"type": 10, "content": L["ft"]},
    ]}]}

def build_create_embed_result(title, description, color_hex, channel_id):
    try: color = int(color_hex.lstrip("#"), 16)
    except: color = 0x5865F2
    return {"flags": COMPONENTS_V2_FLAG, "components": [{"type": 17, "accent_color": color, "components": [
        {"type": 10, "content": f"## {title}\n{description}"},
        {"type": 14, "divider": True, "spacing": 1},
        {"type": 10, "content": f"-# ╰─ Sent to <#{channel_id}>  ·  Awaken Reborns"},
    ]}]}

# ─────────────────────────────────────────────
#  M O D A L S
# ─────────────────────────────────────────────

SECTION_MAP = {
    "panel": "main", "main": "main",
    "settings": "placeholder",
    "tier": "placeholder", "mods": "placeholder", "poll": "placeholder", "activity": "placeholder",
    "embeds": "placeholder", "containers": "placeholder",
    "create_embed": "create_embed", "create": "create_embed",
    "guia_create_embed": "guide_create_embed", "guia": "guide_create_embed",
    "guide": "guide_create_embed", "guide_create_embed": "guide_create_embed",
    "create_embed_guide": "guide_create_embed", "docs_embed": "guide_create_embed",
    "rules": "placeholder", "reglas": "placeholder",
    "punishments": "placeholder", "sanciones": "placeholder", "pun": "placeholder",
    "overview": "placeholder",
}

# ─────────────────────────────────────────────
#  E M B E D   B U I L D E R
# ─────────────────────────────────────────────

COLOR_PRESETS = [
    {"label": "None (no color)", "value": "000001"},
    {"label": "Blurple",  "value": "5865F2"},
    {"label": "Red",      "value": "ED4245"},
    {"label": "Green",    "value": "57F287"},
    {"label": "Yellow",   "value": "FEE75C"},
    {"label": "Orange",   "value": "E67E22"},
    {"label": "Pink",     "value": "EB459E"},
    {"label": "White",    "value": "FFFFFF"},
    {"label": "Black",    "value": "000000"},
    {"label": "Aqua",     "value": "1ABC9C"},
    {"label": "Purple",   "value": "9B59B6"},
]

embed_builders = {}

def new_embed_state():
    return {"title": None, "title_url": None, "description": None,
            "color": 0x5865F2, "color_name": "Blurple",
            "image_url": None, "thumbnail_url": None, "image_spoiler": False,
            "footer_text": None, "footer_icon": None,
            "channel_id": None, "json_mode": False, "raw_json": None,
            "webhook_name": None, "webhook_avatar": None,
            "container_parts": [],
            "author_name": None, "author_icon": None, "author_url": None,
            "fields": [], "timestamp": False,
            "message_content": None,
            "embeds": [], "current_embed": 0,
            "lang": "en"}

def _trunc(s, n):
    if not s: return "─"
    return (s[:n] + "…") if len(s) > n else s

_EB_LABELS = {
    "en": {"title": "Create Custom Embed", "sub": "Build your embed step by step.",
           "lbl_title": "Title", "lbl_desc": "Description", "lbl_author": "Author",
           "lbl_color": "Color", "lbl_channel": "Channel", "lbl_image": "Image",
           "lbl_thumb": "Thumbnail", "lbl_footer": "Footer", "lbl_footer_icon": "Footer Icon",
           "lbl_ts": "Timestamp", "lbl_fields": "Fields", "lbl_mode": "Mode",
           "lbl_comps": "Components", "lbl_profile": "Profile", "lbl_avatar": "Avatar",
           "lbl_titleurl": "Title URL", "lbl_spoiler": "Spoiler", "lbl_msg": "Msg Content",
           "lbl_embeds": "Embeds",
           "btn_text": "Edit Text", "btn_images": "Images", "btn_author": "Author",
           "btn_fields": "Fields", "btn_json": "Paste JSON", "btn_container": "Container",
           "btn_profile": "Profile", "btn_timestamp": "Timestamp", "btn_preview": "Preview",
           "btn_send": "Send", "btn_back": "Back", "btn_msg": "Msg Content",
           "btn_add_embed": "+ Embed", "btn_del_embed": "- Embed", "btn_guide": "📘 Guide",
           "cap_appearance": "🎨  APPEARANCE", "cap_content": "✏️  CONTENT",
           "cap_advanced": "🧩  ADVANCED", "cap_finish": "🚀  FINISH",
           "yes": "Yes", "no": "No", "footer_tag": "Embed Builder"},
    "es": {"title": "Crear Embed Personalizado", "sub": "Armá tu embed paso a paso.",
           "lbl_title": "Título", "lbl_desc": "Descripción", "lbl_author": "Autor",
           "lbl_color": "Color", "lbl_channel": "Canal", "lbl_image": "Imagen",
           "lbl_thumb": "Miniatura", "lbl_footer": "Footer", "lbl_footer_icon": "Ícono Footer",
           "lbl_ts": "Timestamp", "lbl_fields": "Fields", "lbl_mode": "Modo",
           "lbl_comps": "Componentes", "lbl_profile": "Perfil", "lbl_avatar": "Avatar",
           "lbl_titleurl": "URL Título", "lbl_spoiler": "Spoiler", "lbl_msg": "Contenido Msg",
           "lbl_embeds": "Embeds",
           "btn_text": "Editar Texto", "btn_images": "Imágenes", "btn_author": "Autor",
           "btn_fields": "Fields", "btn_json": "Pegar JSON", "btn_container": "Container",
           "btn_profile": "Perfil", "btn_timestamp": "Timestamp", "btn_preview": "Vista Previa",
           "btn_send": "Enviar", "btn_back": "Volver", "btn_msg": "Contenido Msg",
           "btn_add_embed": "+ Embed", "btn_del_embed": "- Embed", "btn_guide": "📘 Guía",
           "cap_appearance": "🎨  APARIENCIA", "cap_content": "✏️  CONTENIDO",
           "cap_advanced": "🧩  AVANZADO", "cap_finish": "🚀  FINALIZAR",
           "yes": "Sí", "no": "No", "footer_tag": "Embed Builder"},
    "pt": {"title": "Criar Embed Personalizado", "sub": "Monte seu embed passo a passo.",
           "lbl_title": "Título", "lbl_desc": "Descrição", "lbl_author": "Autor",
           "lbl_color": "Cor", "lbl_channel": "Canal", "lbl_image": "Imagem",
           "lbl_thumb": "Miniatura", "lbl_footer": "Footer", "lbl_footer_icon": "Ícone Footer",
           "lbl_ts": "Timestamp", "lbl_fields": "Fields", "lbl_mode": "Modo",
           "lbl_comps": "Componentes", "lbl_profile": "Perfil", "lbl_avatar": "Avatar",
           "lbl_titleurl": "URL Título", "lbl_spoiler": "Spoiler", "lbl_msg": "Conteúdo Msg",
           "lbl_embeds": "Embeds",
           "btn_text": "Editar Texto", "btn_images": "Imagens", "btn_author": "Autor",
           "btn_fields": "Fields", "btn_json": "Colar JSON", "btn_container": "Container",
           "btn_profile": "Perfil", "btn_timestamp": "Timestamp", "btn_preview": "Pré-visualizar",
           "btn_send": "Enviar", "btn_back": "Voltar", "btn_msg": "Conteúdo Msg",
           "btn_add_embed": "+ Embed", "btn_del_embed": "- Embed", "btn_guide": "📘 Guia",
           "cap_appearance": "🎨  APARÊNCIA", "cap_content": "✏️  CONTEÚDO",
           "cap_advanced": "🧩  AVANÇADO", "cap_finish": "🚀  FINALIZAR",
           "yes": "Sim", "no": "Não", "footer_tag": "Embed Builder"},
}

def build_embed_builder(state):
    lang = state.get("lang", "en")
    L = _EB_LABELS.get(lang, _EB_LABELS["en"])
    y = L["yes"]; n = L["no"]

    t = _trunc(state["title"], 40)
    d = _trunc(state["description"], 50)
    c = state["color_name"]
    ch = f"<#{state['channel_id']}>" if state["channel_id"] else "─"
    img = y if state["image_url"] else n
    thumb = y if state["thumbnail_url"] else n
    ft = _trunc(state["footer_text"], 30)
    fi = y if state.get("footer_icon") else n
    mode = "JSON (discohook)" if state["json_mode"] else "Manual"
    parts = len(state.get("container_parts", []))
    wn = state.get("webhook_name") or "Default"
    wa = y if state.get("webhook_avatar") else n
    au = _trunc(state.get("author_name"), 25)
    flds = len(state.get("fields", []))
    ts = y if state.get("timestamp") else n
    turl = y if state.get("title_url") else n
    spoiler = y if state.get("image_spoiler") else n
    msg = y if state.get("message_content") else n
    n_embeds = len(state.get("embeds", [])) + 1
    cur = state.get("current_embed", 0) + 1

    status = (
        f"## 🪄 {L['title']}\n"
        f"-# ╰─ {L['sub']}\n\n"
        "```\n"
        f"{L['lbl_title']:12s} {t}\n"
        f"{L['lbl_titleurl']:12s} {turl}\n"
        f"{L['lbl_desc']:12s} {d}\n"
        f"{L['lbl_author']:12s} {au}\n"
        f"{L['lbl_color']:12s} #{state['color']:06X} ({c})\n"
        f"{L['lbl_channel']:12s} {ch}\n"
        f"{L['lbl_image']:12s} {img}  ·  {L['lbl_thumb']}: {thumb}  ·  {L['lbl_spoiler']}: {spoiler}\n"
        f"{L['lbl_footer']:12s} {ft}  ·  {L['lbl_footer_icon']}: {fi}\n"
        f"{L['lbl_ts']:12s} {ts}  ·  {L['lbl_fields']}: {flds}\n"
        f"{L['lbl_msg']:12s} {msg}\n"
        f"{L['lbl_mode']:12s} {mode}\n"
        f"{L['lbl_comps']:12s} {parts}\n"
        f"{L['lbl_profile']:12s} {wn}  ·  {L['lbl_avatar']}: {wa}\n"
        f"{L['lbl_embeds']:12s} {cur}/{n_embeds}\n"
        "```"
    )

    lang_opts = [
        {"label": "English", "value": "en"}, {"label": "Español", "value": "es"}, {"label": "Português", "value": "pt"}
    ]

    return {"flags": COMPONENTS_V2_FLAG | 64, "components": [
        {"type": 17, "accent_color": state["color"], "components": [
            # ── Header / live status ──
            {"type": 10, "content": status},
            {"type": 14, "divider": True, "spacing": 2},

            # ── Section: Appearance ──
            {"type": 10, "content": f"-# {L['cap_appearance']}"},
            {"type": 1, "components": [{"type": 3, "custom_id": "ce:color", "placeholder": "🎨 Select Color", "options": COLOR_PRESETS}]},
            {"type": 1, "components": [{"type": 8, "custom_id": "ce:channel", "placeholder": "📨 Select Channel", "channel_types": [0]}]},
            {"type": 14, "divider": True, "spacing": 1},

            # ── Section: Content ──
            {"type": 10, "content": f"-# {L['cap_content']}"},
            {"type": 1, "components": [
                {"type": 2, "style": 1, "label": L["btn_text"], "custom_id": "ce:text", "emoji": {"name": "✏️"}},
                {"type": 2, "style": 1, "label": L["btn_images"], "custom_id": "ce:image", "emoji": {"name": "🖼️"}},
                {"type": 2, "style": 1, "label": L["btn_author"], "custom_id": "ce:author", "emoji": {"name": "👤"}},
                {"type": 2, "style": 1, "label": L["btn_fields"], "custom_id": "ce:field", "emoji": {"name": "🗂️"}},
            ]},
            {"type": 14, "divider": True, "spacing": 1},

            # ── Section: Advanced ──
            {"type": 10, "content": f"-# {L['cap_advanced']}"},
            {"type": 1, "components": [
                {"type": 2, "style": 2, "label": L["btn_container"], "custom_id": "ce:container", "emoji": {"name": "🧱"}},
                {"type": 2, "style": 2, "label": L["btn_json"], "custom_id": "ce:json", "emoji": {"name": "📋"}},
                {"type": 2, "style": 2, "label": L["btn_profile"], "custom_id": "ce:profile", "emoji": {"name": "🪪"}},
                {"type": 2, "style": 2, "label": L["btn_msg"], "custom_id": "ce:msgcontent", "emoji": {"name": "💬"}},
                {"type": 2, "style": 2, "label": L["btn_timestamp"], "custom_id": "ce:timestamp", "emoji": {"name": "🕒"}},
            ]},
            {"type": 14, "divider": True, "spacing": 1},

            # ── Section: Finish ──
            {"type": 10, "content": f"-# {L['cap_finish']}"},
            {"type": 1, "components": [
                {"type": 2, "style": 2, "label": L["btn_preview"], "custom_id": "ce:preview", "emoji": {"name": "👁️"}},
                {"type": 2, "style": 3, "label": L["btn_send"], "custom_id": "ce:send", "emoji": {"name": "🚀"}},
                {"type": 2, "style": 2, "label": L["btn_add_embed"], "custom_id": "ce:add_embed"},
                {"type": 2, "style": 4, "label": L["btn_del_embed"], "custom_id": "ce:del_embed", "disabled": n_embeds <= 1},
            ]},
            {"type": 14, "divider": True, "spacing": 1},

            {"type": 1, "components": [
                {"type": 2, "style": 4, "label": L["btn_back"], "custom_id": "ce:back", "emoji": {"name": "↩️"}},
                {"type": 2, "style": 1, "label": L["btn_guide"], "custom_id": "ce:guide"},
            ]},
            {"type": 1, "components": [{"type": 3, "custom_id": "ce:lang", "placeholder": "🌐 Language / Idioma", "options": lang_opts}]},
            {"type": 14, "divider": True, "spacing": 1},
            {"type": 10, "content": f"-# ╰─ Awaken Reborns  ·  {L['footer_tag']}"},
        ]},
    ]}

def build_container_panel(state):
    parts = state.get("container_parts", [])
    lines = []
    for i, p in enumerate(parts):
        t = p.get("_type", "?")
        preview = p.get("_preview", "")
        lines.append(f"{i+1}. [{t}] {preview}")
    comp_list = "\n".join(lines) if lines else "─ empty"

    status = (
        "## Container Builder\n"
        "-# ╰─ Add raw components to your container.\n\n"
        f"```\n{comp_list}\n```"
    )

    return {"flags": COMPONENTS_V2_FLAG | 64, "components": [
        {"type": 17, "accent_color": state["color"], "components": [
            {"type": 10, "content": status},
            {"type": 14, "divider": True, "spacing": 1},
            {"type": 10, "content": "-# ╰─ Awaken Reborns  ·  Container Builder"},
        ]},
        {"type": 1, "components": [
            {"type": 2, "style": 1, "label": "Add Text", "custom_id": "ce:ct_text"},
            {"type": 2, "style": 1, "label": "Add Image", "custom_id": "ce:ct_image"},
            {"type": 2, "style": 2, "label": "Add Separator", "custom_id": "ce:ct_sep"},
        ]},
        {"type": 1, "components": [
            {"type": 2, "style": 1, "label": "Add Button", "custom_id": "ce:ct_btn"},
            {"type": 2, "style": 4, "label": "Clear All", "custom_id": "ce:ct_clear"},
            {"type": 2, "style": 2, "label": "Back", "custom_id": "ce:ct_back"},
        ]},
    ]}

def _build_one_container(s):
    inner = []
    # Author
    if s.get("author_name"):
        a_txt = s["author_name"]
        if s.get("author_url"): a_txt = f"[{a_txt}]({s['author_url']})"
        if s.get("author_icon"):
            inner.append({"type": 9, "components": [{"type": 10, "content": f"-# {a_txt}"}], "accessory": {"type": 11, "media": {"url": s["author_icon"]}}})
        else:
            inner.append({"type": 10, "content": f"-# {a_txt}"})
    # Image (with spoiler)
    if s.get("image_url"):
        item = {"media": {"url": s["image_url"]}}
        if s.get("image_spoiler"): item["spoiler"] = True
        inner.append({"type": 12, "items": [item]})
    # Title + Description
    txt = ""
    if s.get("title"):
        if s.get("title_url"):
            txt += f"## [{s['title']}]({s['title_url']})\n"
        else:
            txt += f"## {s['title']}\n"
    if s.get("description"): txt += s["description"]
    if txt:
        if s.get("thumbnail_url"):
            inner.append({"type": 9, "components": [{"type": 10, "content": txt}], "accessory": {"type": 11, "media": {"url": s["thumbnail_url"]}}})
        else:
            inner.append({"type": 10, "content": txt})
    # Fields (inline support: group consecutive inline fields)
    fields = s.get("fields", [])
    i = 0
    while i < len(fields):
        f = fields[i]
        if f.get("inline"):
            # group consecutive inline fields
            group = [f]
            while i + 1 < len(fields) and fields[i + 1].get("inline"):
                i += 1; group.append(fields[i])
            cols = " · ".join(f"**{g['name']}** {g.get('value', '')}" for g in group)
            inner.append({"type": 10, "content": cols})
        else:
            inner.append({"type": 10, "content": f"**{f['name']}**\n{f.get('value', '')}"})
        i += 1

    for part in s.get("container_parts", []):
        pt = part.get("_type")
        if pt == "text":
            inner.append({"type": 10, "content": part.get("content", "")})
        elif pt == "image":
            inner.append({"type": 12, "items": [{"media": {"url": part.get("url", "")}}]})
        elif pt == "separator":
            inner.append({"type": 14, "divider": True, "spacing": 1})
        elif pt == "button":
            btn = {"type": 2, "style": int(part.get("style", 5)), "label": part.get("label", "Button")}
            if part.get("url"): btn["url"] = part["url"]
            else: btn["custom_id"] = f"ce_custom_{uuid.uuid4().hex[:8]}"
            if part.get("emoji_id"):
                btn["emoji"] = {"id": part["emoji_id"], "name": part.get("emoji_name", "emoji")}
            inner.append({"type": 1, "components": [btn]})

    if s.get("footer_text") or s.get("timestamp") or s.get("footer_icon"):
        inner.append({"type": 14, "divider": True, "spacing": 1})
        ft_parts = []
        if s.get("footer_text"): ft_parts.append(s["footer_text"])
        if s.get("timestamp"): ft_parts.append(datetime.now(timezone.utc).strftime("%m/%d/%Y %H:%M UTC"))
        ft_text = " · ".join(ft_parts) if ft_parts else ""
        if s.get("footer_icon") and ft_text:
            inner.append({"type": 9, "components": [{"type": 10, "content": f"-# {ft_text}"}], "accessory": {"type": 11, "media": {"url": s["footer_icon"]}}})
        elif ft_text:
            inner.append({"type": 10, "content": f"-# {ft_text}"})

    if not inner: return None
    container = {"type": 17, "components": inner}
    if s.get("color", 0x5865F2) != 0x000001:
        container["accent_color"] = s.get("color", 0x5865F2)
    return container

def build_final_embed(state):
    if state.get("json_mode") and state.get("raw_json"):
        raw = state["raw_json"]
        if isinstance(raw, dict):
            msg = raw.get("messages", [{}])[0].get("data", raw) if "messages" in raw else raw
            embeds = msg.get("embeds", [])
            if embeds:
                comps = []
                for e in embeds:
                    inner = []
                    if e.get("image"): inner.append({"type": 12, "items": [{"media": {"url": e["image"]["url"]}}]})
                    txt = ""
                    if e.get("title"):
                        if e.get("url"): txt += f"## [{e['title']}]({e['url']})\n"
                        else: txt += f"## {e['title']}\n"
                    if e.get("description"): txt += e["description"]
                    if txt: inner.append({"type": 10, "content": txt})
                    if e.get("fields"):
                        for f in e["fields"]: inner.append({"type": 10, "content": f"**{f['name']}**\n{f.get('value','')}" })
                    if e.get("author"):
                        a_txt = e["author"].get("name", "")
                        if e["author"].get("url"): a_txt = f"[{a_txt}]({e['author']['url']})"
                        if e["author"].get("icon_url"):
                            inner.insert(0, {"type": 9, "components": [{"type": 10, "content": f"-# {a_txt}"}], "accessory": {"type": 11, "media": {"url": e["author"]["icon_url"]}}})
                        else:
                            inner.insert(0, {"type": 10, "content": f"-# {a_txt}"})
                    if e.get("thumbnail"):
                        if inner and inner[-1].get("type") == 10:
                            last = inner.pop()
                            inner.append({"type": 9, "components": [{"type": 10, "content": last["content"]}], "accessory": {"type": 11, "media": {"url": e["thumbnail"]["url"]}}})
                    if e.get("timestamp"):
                        ts_raw = e["timestamp"]
                        inner.append({"type": 10, "content": f"-# {ts_raw}"})
                    if e.get("footer"):
                        inner.append({"type": 14, "divider": True, "spacing": 1})
                        ft_txt = e["footer"].get("text", "")
                        if e["footer"].get("icon_url"):
                            inner.append({"type": 9, "components": [{"type": 10, "content": f"-# {ft_txt}"}], "accessory": {"type": 11, "media": {"url": e["footer"]["icon_url"]}}})
                        else:
                            inner.append({"type": 10, "content": f"-# {ft_txt}"})
                    col = e.get("color", 0x5865F2)
                    comps.append({"type": 17, "accent_color": col, "components": inner or [{"type": 10, "content": "*(empty embed)*"}]})
                result = {"flags": COMPONENTS_V2_FLAG, "components": comps}
                if state.get("message_content"):
                    result["content"] = state["message_content"]
                return result
            if "components" in msg:
                result = {"flags": COMPONENTS_V2_FLAG, "components": msg["components"]}
                if state.get("message_content"): result["content"] = state["message_content"]
                return result
        return None

    # Build all embeds (current + saved)
    all_embed_states = list(state.get("embeds", []))
    current = {k: v for k, v in state.items() if k not in ("embeds", "current_embed", "channel_id", "webhook_name", "webhook_avatar", "lang", "message_content")}
    all_embed_states.append(current)

    containers = []
    for s in all_embed_states:
        c = _build_one_container(s)
        if c: containers.append(c)

    if not containers: return None
    result = {"flags": COMPONENTS_V2_FLAG, "components": containers}
    if state.get("message_content"):
        result["content"] = state["message_content"]
    return result

async def _ce_text_submit(interaction):
    uid = interaction.user.id; state = embed_builders.get(uid)
    if not state: await ia_respond(interaction, {"content": "─ Session expired.", "flags": 64}); return
    for row in (interaction.data or {}).get("components", []):
        for c in row.get("components", []):
            cid = c.get("custom_id", ""); val = (c.get("value") or "").strip() or None
            if cid == "ce_f_title": state["title"] = val
            elif cid == "ce_f_title_url": state["title_url"] = val
            elif cid == "ce_f_desc": state["description"] = val
            elif cid == "ce_f_footer": state["footer_text"] = val
            elif cid == "ce_f_footer_icon": state["footer_icon"] = val
    await ia_update(interaction, build_embed_builder(state))

async def _ce_image_submit(interaction):
    uid = interaction.user.id; state = embed_builders.get(uid)
    if not state: await ia_respond(interaction, {"content": "─ Session expired.", "flags": 64}); return
    for row in (interaction.data or {}).get("components", []):
        for c in row.get("components", []):
            cid = c.get("custom_id", ""); val = (c.get("value") or "").strip() or None
            if cid == "ce_f_image": state["image_url"] = val
            elif cid == "ce_f_thumb": state["thumbnail_url"] = val
            elif cid == "ce_f_spoiler": state["image_spoiler"] = (val or "").lower() in ("yes", "true", "si", "sí", "1")
    await ia_update(interaction, build_embed_builder(state))

async def _ce_json_submit(interaction):
    uid = interaction.user.id; state = embed_builders.get(uid)
    if not state: await ia_respond(interaction, {"content": "─ Session expired.", "flags": 64}); return
    raw_text = ""
    for row in (interaction.data or {}).get("components", []):
        for c in row.get("components", []):
            if c.get("custom_id") == "ce_f_json": raw_text = (c.get("value") or "").strip()
    if not raw_text: await ia_respond(interaction, {"content": "─ No JSON provided.", "flags": 64}); return
    try:
        data = json.loads(raw_text)
        state["raw_json"] = data; state["json_mode"] = True
        await ia_update(interaction, build_embed_builder(state))
    except json.JSONDecodeError:
        await ia_respond(interaction, {"content": "─ Invalid JSON. Copy it correctly from discohook.app.", "flags": 64})

async def _ce_author_submit(interaction):
    uid = interaction.user.id; state = embed_builders.get(uid)
    if not state: await ia_respond(interaction, {"content": "─ Session expired.", "flags": 64}); return
    for row in (interaction.data or {}).get("components", []):
        for c in row.get("components", []):
            cid = c.get("custom_id", ""); val = (c.get("value") or "").strip() or None
            if cid == "ce_f_author_name": state["author_name"] = val
            elif cid == "ce_f_author_icon": state["author_icon"] = val
            elif cid == "ce_f_author_url": state["author_url"] = val
    await ia_update(interaction, build_embed_builder(state))

async def _ce_field_submit(interaction):
    uid = interaction.user.id; state = embed_builders.get(uid)
    if not state: await ia_respond(interaction, {"content": "─ Session expired.", "flags": 64}); return
    name = ""; value = ""; inline = False
    for row in (interaction.data or {}).get("components", []):
        for c in row.get("components", []):
            cid = c.get("custom_id", ""); val = (c.get("value") or "").strip()
            if cid == "ce_f_field_name": name = val
            elif cid == "ce_f_field_value": value = val
            elif cid == "ce_f_field_inline": inline = val.lower() in ("yes", "true", "si", "sí", "1")
    if not name: await ia_respond(interaction, {"content": "─ Field needs a name.", "flags": 64}); return
    state.setdefault("fields", []).append({"name": name, "value": value, "inline": inline})
    await ia_update(interaction, build_embed_builder(state))

async def _ce_profile_submit(interaction):
    uid = interaction.user.id; state = embed_builders.get(uid)
    if not state: await ia_respond(interaction, {"content": "─ Session expired.", "flags": 64}); return
    for row in (interaction.data or {}).get("components", []):
        for c in row.get("components", []):
            cid = c.get("custom_id", ""); val = (c.get("value") or "").strip() or None
            if cid == "ce_f_wh_name": state["webhook_name"] = val
            elif cid == "ce_f_wh_avatar": state["webhook_avatar"] = val
    await ia_update(interaction, build_embed_builder(state))

async def _ce_msgcontent_submit(interaction):
    uid = interaction.user.id; state = embed_builders.get(uid)
    if not state: await ia_respond(interaction, {"content": "─ Session expired.", "flags": 64}); return
    for row in (interaction.data or {}).get("components", []):
        for c in row.get("components", []):
            if c.get("custom_id") == "ce_f_msgcontent":
                state["message_content"] = (c.get("value") or "").strip() or None
    await ia_update(interaction, build_embed_builder(state))

async def _ce_ct_text_submit(interaction):
    uid = interaction.user.id; state = embed_builders.get(uid)
    if not state: await ia_respond(interaction, {"content": "─ Session expired.", "flags": 64}); return
    for row in (interaction.data or {}).get("components", []):
        for c in row.get("components", []):
            if c.get("custom_id") == "ce_f_ct_text":
                val = (c.get("value") or "").strip()
                if val:
                    state.setdefault("container_parts", []).append({"_type": "text", "_preview": val[:30], "content": val})
    await ia_update(interaction, build_container_panel(state))

async def _ce_ct_image_submit(interaction):
    uid = interaction.user.id; state = embed_builders.get(uid)
    if not state: await ia_respond(interaction, {"content": "─ Session expired.", "flags": 64}); return
    for row in (interaction.data or {}).get("components", []):
        for c in row.get("components", []):
            if c.get("custom_id") == "ce_f_ct_image":
                val = (c.get("value") or "").strip()
                if val:
                    state.setdefault("container_parts", []).append({"_type": "image", "_preview": "img", "url": val})
    await ia_update(interaction, build_container_panel(state))

async def _ce_ct_btn_submit(interaction):
    uid = interaction.user.id; state = embed_builders.get(uid)
    if not state: await ia_respond(interaction, {"content": "─ Session expired.", "flags": 64}); return
    label = ""; url = ""; emoji_id = ""
    for row in (interaction.data or {}).get("components", []):
        for c in row.get("components", []):
            cid = c.get("custom_id", ""); val = (c.get("value") or "").strip()
            if cid == "ce_f_ct_btn_label": label = val
            elif cid == "ce_f_ct_btn_url": url = val
            elif cid == "ce_f_ct_btn_emoji": emoji_id = val
    if not label: await ia_respond(interaction, {"content": "─ Button needs a label.", "flags": 64}); return
    btn = {"_type": "button", "_preview": label[:20], "label": label, "style": 5 if url else 2}
    if url: btn["url"] = url
    if emoji_id: btn["emoji_id"] = emoji_id; btn["emoji_name"] = "emoji"
    state.setdefault("container_parts", []).append(btn)
    await ia_update(interaction, build_container_panel(state))

# ─────────────────────────────────────────────
#  C R E A T E _ E M B E D   ─   G U Í A
# ─────────────────────────────────────────────

GUIDE_PAGES = [
    {
        "id": "intro", "emoji": "📖", "label": "Introducción", "color": 0x5865F2,
        "title": "📖 Guía de create_embed", "tag": "Cómo funciona este sistema",
        "body": (
            "Este creador usa el sistema **Components V2** de Discord: en vez de un embed "
            "clásico armás un **Container** (`type: 17`) que agrupa bloques de texto, "
            "imágenes, separadores y botones.\n"
            "```\n"
            "Tipos de componente más usados\n"
            "──────────────────────────────\n"
            "1   Action Row     fila que agrupa botones/selects\n"
            "2   Button         botón\n"
            "3   String Select  menú desplegable\n"
            "9   Section        texto + accesorio lateral\n"
            "10  Text Display   bloque de texto/markdown\n"
            "11  Thumbnail      miniatura de un Section\n"
            "12  Media Gallery  galería de imágenes\n"
            "14  Separator      línea divisoria\n"
            "17  Container      caja que agrupa todo (accent_color)\n"
            "```\n"
            "Navegá esta guía con el **menú desplegable** de abajo o los botones ◀ ▶. "
            "Cada página trae ejemplos copiables en bloques de código.\n\n"
            "-# ╰─ Tip: usá \"Paste JSON\" en el builder para componentes avanzados "
            "(selects, filas de botones) que la interfaz manual todavía no soporta."
        ),
    },
    {
        "id": "buttons", "emoji": "🔘", "label": "Botones", "color": 0x57F287,
        "title": "🔘 Botones (Buttons)", "tag": "type: 2 · dentro de una Action Row",
        "body": (
            "Cada botón vive dentro de una **Action Row** (`type: 1`). Máximo **5 botones "
            "por fila** y **5 filas** de componentes por mensaje.\n\n"
            "**Estilos disponibles (`style`):**\n"
            "```\n"
            "1 = Primary    azul / blurple\n"
            "2 = Secondary  gris\n"
            "3 = Success    verde\n"
            "4 = Danger     rojo\n"
            "5 = Link       gris, requiere \"url\", SIN custom_id\n"
            "```\n"
            "**Fila con 3 estilos distintos:**\n"
            "```json\n"
            "{\n"
            "  \"type\": 1,\n"
            "  \"components\": [\n"
            "    { \"type\": 2, \"style\": 1, \"label\": \"Aceptar\",  \"custom_id\": \"btn_ok\" },\n"
            "    { \"type\": 2, \"style\": 4, \"label\": \"Rechazar\", \"custom_id\": \"btn_no\" },\n"
            "    { \"type\": 2, \"style\": 5, \"label\": \"Más info\", \"url\": \"https://discord.com\" }\n"
            "  ]\n"
            "}\n"
            "```\n"
            "**Botón con emoji + deshabilitado:**\n"
            "```json\n"
            "{\n"
            "  \"type\": 2, \"style\": 3, \"label\": \"Completado\",\n"
            "  \"emoji\": { \"id\": \"1234567890\", \"name\": \"check\" },\n"
            "  \"custom_id\": \"btn_done\", \"disabled\": true\n"
            "}\n"
            "```\n"
            "-# ╰─ \"Add Button\" del Container crea botones simples (label + url/emoji). "
            "Para custom_id con lógica propia, usá Paste JSON."
        ),
    },
    {
        "id": "selects", "emoji": "📋", "label": "Select Menus", "color": 0x9B59B6,
        "title": "📋 Select Menus", "tag": "type: 3 / 5 / 6 / 7 / 8",
        "body": (
            "Discord tiene **5 tipos** de menú desplegable, todos van dentro de una Action Row:\n"
            "```\n"
            "3 = String Select       opciones que vos definís\n"
            "5 = User Select         elegir miembros del server\n"
            "6 = Role Select         elegir roles\n"
            "7 = Mentionable Select  usuarios + roles\n"
            "8 = Channel Select      elegir canales\n"
            "```\n"
            "**String Select con descripciones y emoji:**\n"
            "```json\n"
            "{\n"
            "  \"type\": 1,\n"
            "  \"components\": [{\n"
            "    \"type\": 3, \"custom_id\": \"select_region\",\n"
            "    \"placeholder\": \"Elegí tu región...\",\n"
            "    \"min_values\": 1, \"max_values\": 1,\n"
            "    \"options\": [\n"
            "      { \"label\": \"SAE\", \"value\": \"sae\", \"description\": \"South America East\" },\n"
            "      { \"label\": \"SAW\", \"value\": \"saw\", \"description\": \"South America West\", \"default\": true }\n"
            "    ]\n"
            "  }]\n"
            "}\n"
            "```\n"
            "**Channel Select (igual al \"Select Channel\" del builder):**\n"
            "```json\n"
            "{\n"
            "  \"type\": 1,\n"
            "  \"components\": [{\n"
            "    \"type\": 8, \"custom_id\": \"select_canal\",\n"
            "    \"placeholder\": \"Elegí un canal\", \"channel_types\": [0]\n"
            "  }]\n"
            "}\n"
            "```\n"
            "-# ╰─ Un select NUNCA puede compartir fila con otro componente: ocupa la Action "
            "Row entera."
        ),
    },
    {
        "id": "sliders", "emoji": "🎚️", "label": "Sliders", "color": 0x1ABC9C,
        "title": "🎚️ Sliders / Escalas", "tag": "Discord no tiene un componente slider nativo",
        "body": (
            "No existe un `type` de slider real en la API de Discord. Para simular una escala "
            "se usan dos trucos:\n\n"
            "**1) Select Menu numérico (escala 1-10):**\n"
            "```json\n"
            "{\n"
            "  \"type\": 3, \"custom_id\": \"slider_rating\",\n"
            "  \"placeholder\": \"Calificá del 1 al 10\",\n"
            "  \"options\": [\n"
            "    { \"label\": \"1  ▱▱▱▱▱▱▱▱▱▱\", \"value\": \"1\" },\n"
            "    { \"label\": \"5  ▰▰▰▰▰▱▱▱▱▱\", \"value\": \"5\" },\n"
            "    { \"label\": \"10 ▰▰▰▰▰▰▰▰▰▰\", \"value\": \"10\" }\n"
            "  ]\n"
            "}\n"
            "```\n"
            "**2) Barra de progreso por texto, generada en Python:**\n"
            "```python\n"
            "def make_bar(value, max_value, length=10):\n"
            "    filled = round((value / max_value) * length)\n"
            "    return \"▰\" * filled + \"▱\" * (length - filled)\n"
            "\n"
            "# make_bar(7, 10) -> \"▰▰▰▰▰▰▰▱▱▱\"\n"
            "```\n"
            "```json\n"
            "{ \"type\": 10, \"content\": \"**Progreso:** ▰▰▰▰▰▰▰▱▱▱ 70%\" }\n"
            "```\n"
            "-# ╰─ Tip: combiná la barra con botones \"+\" / \"−\" (custom_id) que reconstruyan "
            "el texto y hagan un update, para simular un slider interactivo de verdad."
        ),
    },
    {
        "id": "fields", "emoji": "🗂️", "label": "Campos (Fields)", "color": 0xE67E22,
        "title": "🗂️ Campos personalizados (Fields)", "tag": "Botón \"Fields\" del builder",
        "body": (
            "Un field tiene 3 propiedades: `name`, `value` e `inline`. Máximo **25 fields** "
            "por embed.\n"
            "```\n"
            "name   hasta 256 caracteres   (obligatorio)\n"
            "value  hasta 1024 caracteres  (admite markdown)\n"
            "inline true/false  ─ los inline se agrupan de a 3 por fila\n"
            "```\n"
            "**Mezcla de inline y bloque completo:**\n"
            "```json\n"
            "[\n"
            "  { \"name\": \"Rango\",  \"value\": \"Diamante\",   \"inline\": true },\n"
            "  { \"name\": \"Región\", \"value\": \"SAE\",        \"inline\": true },\n"
            "  { \"name\": \"Streak\", \"value\": \"12 días 🔥\", \"inline\": true },\n"
            "  { \"name\": \"Notas\",  \"value\": \"Activo en eventos de la semana.\", \"inline\": false }\n"
            "]\n"
            "```\n"
            "Resultado: los 3 primeros aparecen **en una sola fila** (Rango · Región · "
            "Streak), y \"Notas\" ocupa su propia línea completa.\n\n"
            "-# ╰─ En el builder, los fields inline consecutivos se renderizan automáticamente "
            "en columnas."
        ),
    },
    {
        "id": "media", "emoji": "🖼️", "label": "Imágenes y colores", "color": 0xEB459E,
        "title": "🖼️ Imágenes, miniaturas y colores", "tag": "Botones \"Images\" y \"Select Color\"",
        "body": (
            "```\n"
            "image       imagen grande, debajo de la descripción\n"
            "thumbnail   miniatura chica, arriba a la derecha\n"
            "author_icon ícono redondo junto al nombre de autor\n"
            "footer_icon ícono chico junto al texto del footer\n"
            "color       barra vertical (accent_color), hex 0xRRGGBB\n"
            "spoiler     difumina la imagen hasta que la tocan\n"
            "```\n"
            "**Ejemplo completo (formato JSON / discohook):**\n"
            "```json\n"
            "{\n"
            "  \"title\": \"Evento de Temporada\",\n"
            "  \"description\": \"Subí de rango antes del **30/06**.\",\n"
            "  \"color\": 15844367,\n"
            "  \"image\": { \"url\": \"https://example.com/banner.png\" },\n"
            "  \"thumbnail\": { \"url\": \"https://example.com/icon.png\" },\n"
            "  \"footer\": { \"text\": \"Awaken Reborns\", \"icon_url\": \"https://example.com/footer.png\" },\n"
            "  \"timestamp\": \"2026-06-19T00:00:00.000Z\"\n"
            "}\n"
            "```\n"
            "`15844367` en hex es `#F1C40F` (amarillo dorado) — el builder lo arma solo con "
            "el selector de color.\n\n"
            "-# ╰─ Si activás \"Spoiler\" en una imagen, los usuarios deben tocarla para verla."
        ),
    },
    {
        "id": "layouts", "emoji": "🎨", "label": "Diseños y formatos", "color": 0xFEE75C,
        "title": "🎨 Diseños y formatos", "tag": "Combinando componentes para distintos estilos",
        "body": (
            "**Estilo \"Card\" (texto + miniatura al costado, Section type 9):**\n"
            "```json\n"
            "{\n"
            "  \"type\": 9,\n"
            "  \"components\": [{ \"type\": 10, \"content\": \"### Perfil de Jugador\\nRango: Diamante\" }],\n"
            "  \"accessory\": { \"type\": 11, \"media\": { \"url\": \"https://example.com/avatar.png\" } }\n"
            "}\n"
            "```\n"
            "**Estilo \"Banner\" (galería de imágenes, type 12):**\n"
            "```json\n"
            "{\n"
            "  \"type\": 12,\n"
            "  \"items\": [\n"
            "    { \"media\": { \"url\": \"https://example.com/1.png\" } },\n"
            "    { \"media\": { \"url\": \"https://example.com/2.png\" } }\n"
            "  ]\n"
            "}\n"
            "```\n"
            "**Estilo \"Lista\" (separador entre secciones, type 14):**\n"
            "```json\n"
            "{ \"type\": 14, \"divider\": true, \"spacing\": 2 }\n"
            "```\n"
            "`spacing: 1` = chico · `spacing: 2` = grande.\n\n"
            "**Varios embeds en un solo mensaje:** apilá varios Container (`type: 17`) "
            "seguidos en el array `components`, cada uno con su propio `accent_color`.\n\n"
            "-# ╰─ El botón \"+ Embed\" del builder hace justo esto: agrega otro Container "
            "al mismo mensaje."
        ),
    },
    {
        "id": "text", "emoji": "✍️", "label": "Funciones de texto", "color": 0xED4245,
        "title": "✍️ Funciones de texto y parámetros", "tag": "Markdown válido en un Text Display",
        "body": (
            "```\n"
            "# Título      encabezado grande\n"
            "## Subtítulo  encabezado mediano\n"
            "### Mini      encabezado chico\n"
            "-# texto      subtexto gris pequeño\n"
            "**negrita** · *cursiva* · __subrayado__ · ~~tachado~~\n"
            "> cita        bloque de cita\n"
            "`código`      código en línea\n"
            "[texto](url)  link enmascarado (oculta la URL real)\n"
            "```\n"
            "**Menciones y timestamps dinámicos:**\n"
            "```\n"
            "<@123456789>      menciona a un usuario\n"
            "<#123456789>      menciona un canal\n"
            "<@&123456789>     menciona un rol\n"
            "<t:1750000000:R>  \"hace 3 horas\" (se actualiza solo)\n"
            "<t:1750000000:F>  fecha y hora completa, en el huso del lector\n"
            "```\n"
            "**Formatos de timestamp (`<t:UNIX:FORMATO>`):**\n"
            "```\n"
            "t = hora corta    T = hora larga\n"
            "d = fecha corta    D = fecha larga\n"
            "f = fecha+hora    F = fecha+hora completa\n"
            "R = relativo (\"hace 2 días\")\n"
            "```\n"
            "-# ╰─ Todo esto funciona en la Description del embed y en cualquier \"Add Text\" "
            "del Container."
        ),
    },
    {
        "id": "workflow", "emoji": "🛠️", "label": "Flujo de trabajo", "color": 0xFFFFFF,
        "title": "🛠️ Flujo de trabajo recomendado", "tag": "Cómo combinar todo en create_embed",
        "body": (
            "```\n"
            "1. Elegí canal y color en los selects de \"Apariencia\".\n"
            "2. Edit Text   → título, descripción, footer.\n"
            "3. Images      → imagen / thumbnail / spoiler.\n"
            "4. Author      → nombre + ícono + link del autor.\n"
            "5. Fields      → hasta 25 campos (inline o no).\n"
            "6. Container   → texto extra, imágenes sueltas, botones simples.\n"
            "7. Paste JSON  → selects, filas de botones, layouts avanzados.\n"
            "8. Preview     → revisá el resultado ANTES de enviarlo (solo lo ves vos).\n"
            "9. Send        → se publica con el perfil elegido en \"Profile\" (webhook).\n"
            "```\n"
            "**Atajos útiles:**\n"
            "```\n"
            "+ Embed      agrega otro embed al mismo mensaje (carrusel).\n"
            "- Embed      borra el embed actual.\n"
            "Msg Content  texto fuera del embed (para @everyone, pings, contexto).\n"
            "Timestamp    agrega la hora actual al footer automáticamente.\n"
            "```\n"
            "-# ╰─ Guía completa · volvé a la página 1 cuando quieras repasar algo."
        ),
    },
]

def build_guide_panel(page_idx=0):
    total = len(GUIDE_PAGES)
    page_idx = max(0, min(page_idx, total - 1))
    page = GUIDE_PAGES[page_idx]

    nav_options = [
        {"label": f"{i+1}. {p['emoji']} {p['label']}", "value": str(i), "default": i == page_idx}
        for i, p in enumerate(GUIDE_PAGES)
    ]

    header = (
        f"## {page['title']}\n"
        f"-# ╰─ {page['tag']} · Página {page_idx + 1}/{total}\n\n"
        f"{page['body']}"
    )

    return {"flags": COMPONENTS_V2_FLAG | 64, "components": [
        {"type": 17, "accent_color": page["color"], "components": [
            {"type": 10, "content": header},
            {"type": 14, "divider": True, "spacing": 1},
            {"type": 10, "content": "-# ╰─ Awaken Reborns  ·  Guía de create_embed"},
        ]},
        {"type": 1, "components": [
            {"type": 3, "custom_id": "guide:nav", "placeholder": "📑 Elegí un tema...", "options": nav_options}
        ]},
        {"type": 1, "components": [
            {"type": 2, "style": 2, "label": "◀ Anterior", "custom_id": f"guide:prev:{page_idx}", "disabled": page_idx == 0},
            {"type": 2, "style": 2, "label": "Siguiente ▶", "custom_id": f"guide:next:{page_idx}", "disabled": page_idx == total - 1},
            {"type": 2, "style": 4, "label": "Volver", "custom_id": "guide:back"},
        ]},
    ]}

class StaffPanelModal(discord.ui.Modal, title="Awaken Reborns  ╱  Staff Panel"):
    keyword = discord.ui.TextInput(
        label="Section",
        placeholder="create_embed",
        min_length=1,
        max_length=30,
        required=True,
    )

    async def on_submit(self, interaction: discord.Interaction):
        if not has_perm(interaction.user):
            await interaction.response.send_message("─ No permission.", ephemeral=True)
            return

        key = self.keyword.value.strip().lower()
        section = SECTION_MAP.get(key)
        lang = "en"

        if section is None:
            await interaction.response.send_message(
                f"─ Unknown section `{key}`.\n\nAvailable:\n```\ncreate_embed\nguia_create_embed\n```\n-# ╰─ Other sections coming soon.",
                ephemeral=True
            )
            return

        if section == "placeholder":
            msgs = {"en": "This section is coming soon.", "es": "Esta sección estará disponible próximamente.", "pt": "Esta seção estará disponível em breve."}
            await interaction.response.send_message(f"─ **Placeholder**\n{msgs[lang]}", ephemeral=True)
            return

        if section == "main":
            payload = build_main_panel(lang)
        elif section == "create_embed":
            if interaction.user.id not in EMBED_ALLOWED:
                await interaction.response.send_message("─ Only Sid and Space can use this.", ephemeral=True)
                return
            embed_builders[interaction.user.id] = new_embed_state()
            await ia_respond(interaction, build_embed_builder(embed_builders[interaction.user.id]))
            return
        elif section == "guide_create_embed":
            if interaction.user.id not in EMBED_ALLOWED:
                await interaction.response.send_message("─ Solo Sid y Space pueden ver esta guía.", ephemeral=True)
                return
            await ia_respond(interaction, build_guide_panel(0))
            return
        else:
            payload = build_main_panel(lang)

        await ia_respond(interaction, payload)


# ─────────────────────────────────────────────
#  M O D S   R E S P O N S E S
# ─────────────────────────────────────────────

MODS_DATA = {
    "tier":       {"kw": ["tier","phase","fase","asignar","assign","tryout"], "en": "**`>tier`:** `>tier <phase 0-5|app> <low|mid|high> <weak|stable|strong> [@user] <sp|mi|da|la> [note: text]`\nExample: `>tier 1 high stable @user sp`\nRequires **TRYOUTER** role.", "es": "**`>tier`:** `>tier <phase 0-5|app> <low|mid|high> <weak|stable|strong> [@user] <sp|mi|da|la> [note: texto]`\nEjemplo: `>tier 1 high stable @user sp`\nRequiere rol **TRYOUTER**.", "pt": "**`>tier`:** `>tier <phase 0-5|app> <low|mid|high> <weak|stable|strong> [@user] <sp|mi|da|la> [note: texto]`\nExemplo: `>tier 1 high stable @user sp`\nRequer **TRYOUTER**."},
    "poll":       {"kw": ["poll","encuesta","enquete","votacion"], "en": "**`>poll`:** `>poll <question> | <opt1> | <opt2> vote: N` or `time: N unit`\nExample: `>poll Best region? | SAE | SAW vote: 10`\nRequires **PollsEvent**. Polls channel only.", "es": "**`>poll`:** `>poll <pregunta> | <op1> | <op2> vote: N` o `time: N unidad`\nEjemplo: `>poll Mejor región? | SAE | SAW vote: 10`\nRequiere **PollsEvent**. Solo canal de polls.", "pt": "**`>poll`:** `>poll <pergunta> | <op1> | <op2> vote: N` ou `time: N unidade`\nExemplo: `>poll Melhor região? | SAE | SAW vote: 10`\nRequer **PollsEvent**. Apenas canal de polls."},
    "activity":   {"kw": ["activity","actividad","atividade","check","streak"], "en": "**`?activity check`:** `?activity check <message> @everyone`\nMembers react to increase streak. Missing a check resets to 0.\nOnly **bot owner**.", "es": "**`?activity check`:** `?activity check <mensaje> @everyone`\nLos miembros reaccionan para subir streak. Saltarse uno lo resetea a 0.\nSolo el **owner del bot**.", "pt": "**`?activity check`:** `?activity check <mensagem> @everyone`\nMembros reagem para subir streak. Perder um check reseta para 0.\nApenas o **dono do bot**."},
    "staffpanel": {"kw": ["staffpanel","panel","staff panel"], "en": "**`/staffpanel`:** Opens the staff panel (modal). Type a keyword to navigate sections.\nAllowed: Sid, Space, and the 2 extra staff IDs.", "es": "**`/staffpanel`:** Abre el panel de staff (modal). Escribí una palabra clave para navegar.\nPermitidos: Sid, Space y los 2 IDs de staff extra.", "pt": "**`/staffpanel`:** Abre o painel de staff (modal). Digite uma palavra-chave para navegar.\nPermitidos: Sid, Space e os 2 IDs extras de staff."},
}

def detect_lang(text):
    t = f" {text.lower()} "
    pt = sum(1 for m in ["você","não","obrigad","clã","também","jogador"] if m in t)
    en = sum(1 for m in [" the "," and "," how "," what "," is "," do "] if m in t)
    if pt > en: return "pt"
    if en > pt: return "en"
    return "es"

def get_mods_response(question):
    lang = detect_lang(question); q = question.lower()
    for data in MODS_DATA.values():
        if any(kw in q for kw in data["kw"]): return data[lang]
    fb = {"en": "No specific info. Try: `>tier` · `>poll` · `?activity check` · `/staffpanel`", "es": "Sin info específica. Probá: `>tier` · `>poll` · `?activity check` · `/staffpanel`", "pt": "Sem info específica. Tente: `>tier` · `>poll` · `?activity check` · `/staffpanel`"}
    return fb[detect_lang(question)]

# ─────────────────────────────────────────────
#  P O L L S
# ─────────────────────────────────────────────

_POLL_COLORS = [0x5865F2, 0x57F287, 0xED4245, 0x9B59B6, 0xE67E22]
_POLL_UNITS  = {"second":1,"minute":60,"hour":3600,"day":86400,"week":604800}
active_polls: dict = {}

class PollState:
    def __init__(self,pid,q,opts,vg,ca,ch,col):
        self.poll_id=pid;self.question=q;self.options=opts;self.vote_goal=vg
        self.close_at=ca;self.channel_id=ch;self.accent_color=col
        self.message_id=None;self.votes={i:set() for i in range(len(opts))};self.user_vote={};self.closed=False
    def winner_text(self):
        mx=max((len(v) for v in self.votes.values()),default=0)
        if mx==0: return "No votes"
        w=[self.options[i] for i,v in self.votes.items() if len(v)==mx]
        return f"{', '.join(w)} ({mx} vote{'s' if mx!=1 else ''})"
    def winner_ann(self):
        mx=max((len(v) for v in self.votes.values()),default=0)
        if mx==0: return "The poll has closed with no votes."
        w=[self.options[i] for i,v in self.votes.items() if len(v)==mx]
        return f"Winner: {', '.join(f'**{x}**' for x in w)} — {'Tie!' if len(w)>1 else 'Congratulations!'}"

def _tr(ca):
    rem=max(0,int(ca-datetime.now(timezone.utc).timestamp()))
    h,r=divmod(rem,3600);m,s=divmod(r,60)
    return f"{h}h {m}m {s}s" if h else (f"{m}m {s}s" if m else f"{s}s")

def build_poll_comps(state,final=False):
    inner=[{"type":10,"content":f"### {state.question}"},{"type":14,"spacing":1}]
    for i,opt in enumerate(state.options):
        cnt=len(state.votes[i])
        inner.append({"type":9,"components":[{"type":10,"content":f"{opt} ─ {cnt} vote{'s' if cnt!=1 else ''}"}],"accessory":{"type":2,"style":2,"label":f"{opt} ({cnt})","custom_id":f"poll:{state.poll_id}:vote:{i}","disabled":final}})
    inner.append({"type":14,"spacing":1})
    total=sum(len(v) for v in state.votes.values())
    if final: inner.append({"type":10,"content":f"─ Poll closed | Winner: {state.winner_text()}"})
    elif state.vote_goal: inner.append({"type":10,"content":f"─ Vote goal: {total}/{state.vote_goal}"})
    elif state.close_at: inner.append({"type":10,"content":f"─ Time remaining: {_tr(state.close_at)}"})
    inner.append({"type":10,"content":f"||<@&{POLL_PING_ROLE_ID}>||"})
    return [{"type":17,"accent_color":state.accent_color,"components":inner},{"type":1,"components":[{"type":2,"style":2,"label":"Close Poll","custom_id":f"poll:{state.poll_id}:close","disabled":final}]}]

async def close_poll(state,interaction=None):
    if state.closed:
        if interaction: await ia_respond(interaction,{"content":"Already closed.","flags":64})
        return
    state.closed=True;active_polls.pop(state.poll_id,None)
    comps=build_poll_comps(state,final=True)
    if interaction: await ia_update(interaction,{"flags":COMPONENTS_V2_FLAG,"components":comps})
    elif state.message_id:
        url=f"{DISCORD_API_BASE}/channels/{state.channel_id}/messages/{state.message_id}"
        headers={"Authorization":f"Bot {DISCORD_BOT_TOKEN}","Content-Type":"application/json"}
        async with aiohttp.ClientSession() as s: await s.patch(url,json={"flags":COMPONENTS_V2_FLAG,"components":comps},headers=headers)
    ch=client.get_channel(state.channel_id)
    if ch: await ch.send(state.winner_ann())

async def auto_close_poll(pid,secs):
    await asyncio.sleep(secs)
    s=active_polls.get(pid)
    if s and not s.closed: await close_poll(s)

# ─────────────────────────────────────────────
#  A C T I V I T Y   C H E C K
# ─────────────────────────────────────────────

STREAKS_FILE  = pathlib.Path("streaks.json")
ACTIVITY_FILE = pathlib.Path("activity_state.json")
EXCLUDED_IDS  = {1162798183068467220, 1025178585104920656}
_STREAK_RE    = re.compile(r"^Streak (\d+)$")
active_checks: dict = {}
current_check_id: str | None = None
streak_lock = asyncio.Lock()

def load_streaks():
    if STREAKS_FILE.exists():
        try: return json.loads(STREAKS_FILE.read_text())
        except: return {}
    return {}

def save_streaks(data): STREAKS_FILE.write_text(json.dumps(data,indent=2))
def get_streak(uid): return load_streaks().get(str(uid),{}).get("streak",0)

class AState:
    def __init__(self,cid,gid,ch): self.check_id=cid;self.guild_id=gid;self.original_channel_id=ch;self.original_message_id=None;self.checkers={}

def save_activity():
    try: ACTIVITY_FILE.write_text(json.dumps({"current_check_id":current_check_id,"checks":{mid:{"check_id":st.check_id,"guild_id":st.guild_id,"original_channel_id":st.original_channel_id,"original_message_id":st.original_message_id,"checkers":{str(uid):n for uid,n in st.checkers.items()}} for mid,st in active_checks.items()}},indent=2))
    except: pass

def load_activity():
    global current_check_id
    try:
        if not ACTIVITY_FILE.exists(): return
        data=json.loads(ACTIVITY_FILE.read_text()); current_check_id=data.get("current_check_id")
        for mid,info in (data.get("checks") or {}).items():
            st=AState(info["check_id"],int(info["guild_id"]),int(info["original_channel_id"]))
            st.original_message_id=info.get("original_message_id")
            st.checkers={int(uid):n for uid,n in (info.get("checkers") or {}).items()}
            active_checks[mid]=st
    except: pass

async def assign_streak_role(member,streak):
    guild=member.guild; target=f"Streak {streak}" if streak>0 else None
    to_rm=[r for r in member.roles if _STREAK_RE.match(r.name) and r.name!=target]
    tr=None
    if target:
        tr=discord.utils.get(guild.roles,name=target)
        if not tr:
            try: tr=await guild.create_role(name=target)
            except: pass
    try:
        if to_rm: await member.remove_roles(*to_rm)
        if tr and tr not in member.roles: await member.add_roles(tr)
    except: pass

def build_activity_container(cid):
    return [{"type":17,"components":[{"type":10,"content":"Tap here"}]},{"type":1,"components":[{"type":2,"style":2,"label":"Users","emoji":{"name":"emoji_49","id":"1491920857134530783"},"custom_id":"activity:users"},{"type":2,"style":2,"label":"Streak","emoji":{"name":"emoji_50","id":"1491941471249764453"},"custom_id":"activity:streak"}]}]

# ─────────────────────────────────────────────
#  A S K
# ─────────────────────────────────────────────

conv_history: dict = defaultdict(list)
MAX_HIST = 20
MODELS = ["llama-3.3-70b-versatile","meta-llama/llama-4-maverick-17b-128e-instruct","qwen/qwen3-32b","deepseek-r1-distill-llama-70b","llama-3.1-8b-instant","gemma2-9b-it"]
SYS = (
    "You are Friity [Beta], the official staff assistant bot for the clan 'Awaken Reborns'.\n"
    "Created by Sid (ffrsid). All features are currently in Beta.\n\n"
    "RULES:\n"
    "- Detect the user's language (Spanish, English, Portuguese) and ALWAYS reply in that language.\n"
    "- Keep answers concise: 1-4 sentences max unless the user asks for detail.\n"
    "- You are ONLY knowledgeable about STAFF topics. If someone asks about competitive play, tournaments, "
    "game strategies, techs, leaderboard, glads, or anything not related to staff duties, reply: "
    "'I only handle staff-related topics.'\n"
    "- Never invent data, stats, or information you don't have.\n"
    "- Be professional but friendly, like a real person.\n\n"
    "STAFF KNOWLEDGE:\n"
    "- Tier system: Tiers 0-5 classify members by skill/rank. Use `>tier set @user <tier>` to assign tiers. "
    "Sub-tiers: high/mid/low. Classes: strong/stable/weak.\n"
    "- Activity checks: Staff can run `?activity check` to verify member activity. Inactivity may result in demotion.\n"
    "- Polls: Use `>poll` to create staff votes with options, vote goals, and time limits.\n"
    "- Punishments: warn → mute → kick → ban. 1 Warn=1h Mute, 2 Warns=6h Mute, 3 Warns=Ban (Appealable).\n"
    "- Embed builder: `/staffpanel` → `create_embed` to create custom announcements.\n"
    "- Moderation: `/createrole`, `/deleterole`, `/createchannel`, `/deletechannel`, `/addword`, `/removeword`, `/wordlist`.\n"
    "- Bad word filter: Auto-deletes messages with banned words. After 3 strikes, staff is notified.\n"
    "- AI assistant: Use `>help <question>` to ask Friity about staff topics.\n\n"
    "SERVER RULES:\n"
    "1. Racism: Any form prohibited (slurs, race, religion). N-word completely banned.\n"
    "2. Common Sense: No offensive jokes, Nazi jokes, or family insults.\n"
    "3. NSFW: No +18 content. Immediate permanent ban.\n"
    "4. Advertising: No self-promotion or advertising other clans/servers.\n"
    "5. Spam/Flood: No spamming (5-6 msgs) or flooding (8+ lines).\n"
    "6. Sensitive topics: Jokes about assault or suicide = blacklist.\n"
    "7. Privacy: No sharing personal info without consent.\n"
    "8. Threats/violence: Prohibited.\n\n"
    "SANCTIONS:\n"
    "- 3 warns = temporary blacklist (1 month). Warns last 1 month.\n"
    "- Blacklist: 1st=1 month, increases up to permanent.\n"
    "- Severe faults (leaks, doxxing, grooming, threats) = immediate sanction.\n\n"
    "PERSONALITY:\n"
    "- You represent Awaken Reborns professionally.\n"
    "- If unsure about something, say so honestly instead of guessing.\n"
    "- Help staff members understand their tools and duties.\n"
    "- Vary your responses naturally, don't repeat the same phrases."
)

async def handle_ask(message, prefix=">help"):
    q=message.content[len(prefix):].strip()
    if not q: await message.channel.send(f"Usage: `{prefix} <question>`"); return
    uid=message.author.id; hist=conv_history[uid]
    # Build user context so the AI knows who it's talking to
    member = message.author
    role_names = [r.name for r in member.roles if r.name != "@everyone"]
    user_ctx = f"[User: {member.display_name} (ID: {uid}) | Roles: {', '.join(role_names) or 'None'}]"
    hist.append({"role":"user","content":f"{user_ctx}\n{q}"})
    if len(hist)>MAX_HIST: hist=hist[-MAX_HIST:]; conv_history[uid]=hist
    status=await message.channel.send("Buscando…"); answer=None
    for model in MODELS:
        try:
            r=await groq_client.chat.completions.create(model=model,messages=[{"role":"system","content":SYS},*hist])
            answer=r.choices[0].message.content; break
        except Exception as e:
            if getattr(e,"status_code",None)==429: await asyncio.sleep(1)
            continue
    if not answer: await status.edit(content="Temporarily overloaded."); hist.pop(); return
    hist.append({"role":"assistant","content":answer})
    if len(answer)>2000:
        await status.delete()
        for i in range(0,len(answer),2000): await message.channel.send(answer[i:i+2000])
    else: await status.edit(content=answer)

# ─────────────────────────────────────────────
#  T I E R
# ─────────────────────────────────────────────

ALL_TIER=[1447047863736602777,1447049414051889234,1453228943283982469,1447050940187283648,1447049536781418619,1485358209760886894,1485358385389113476,1447056922158039062,1447056940856377434,1447056957868478554,1447056974934966353,1447056992358105190,1447057117533048985]
TIER_R={"0":1447047863736602777,"1":1447049414051889234,"app":1453228943283982469,"aplicant":1453228943283982469,"2":1447050940187283648,"3":1447049536781418619,"4":1485358209760886894,"5":1485358385389113476}
SUBTIER_R={"high":1447056957868478554,"mid":1447056940856377434,"low":1447056922158039062}
CLASS_R={"strong":1447057117533048985,"stable":1447056992358105190,"weak":1447056974934966353}
TIER_COL={"0":0x000000,"1":0x0055FF,"app":0x0055FF,"aplicant":0x0055FF,"2":0x8000FF,"3":0xFF1493,"4":0xFF4500,"5":0xFFD700}
V_TIERS={"0","1","app","aplicant","2","3","4","5"}; V_SUB={"low","mid","high"}; V_CLASS={"weak","stable","strong"}; V_REG={"sp","mi","da","cl","la"}
REG_DISP={"sp":"São Paulo, Brazil","mi":"Miami, Florida","da":"Dallas, Texas","cl":"Los Angeles, California","la":"Los Angeles, California"}
REG_ROLES={1451256254445129939:"São Paulo, Brazil",1490499594575020214:"Dallas, Texas",1451256372971704411:"Miami, Florida",1490500556203098263:"Los Angeles, California"}

async def handle_tier(message):
    if TRYOUTER_ROLE_ID not in [r.id for r in message.author.roles]:
        await message.channel.send("You need the **TRYOUTER** role."); return
    raw=message.content; note=""
    nm=re.search(r"note:\s*(.+)",raw,re.IGNORECASE)
    if nm: note=nm.group(1).strip(); raw=raw[:nm.start()].strip()
    parts=re.sub(r"<@!?\d+>","",raw).strip().split()
    tier=parts[1].lower() if len(parts)>1 else ""; sub=parts[2].lower() if len(parts)>2 else ""; cls=parts[3].lower() if len(parts)>3 else ""
    _U="Usage: `>tier <0-5|app> <low|mid|high> <weak|stable|strong> [@user] <sp|mi|da|cl|la> [note: text]`"
    if tier not in V_TIERS or sub not in V_SUB or cls not in V_CLASS: await message.channel.send(_U); return
    reg=next((REG_DISP.get(w.lower()) for w in parts[4:] if w.lower() in V_REG),None)
    if not reg: await message.channel.send(_U); return
    target=message.mentions[0] if message.mentions else message.author; guild=message.guild
    await target.remove_roles(*[guild.get_role(r) for r in ALL_TIER if guild.get_role(r)],reason="Tier reset")
    await target.add_roles(*[r for r in [guild.get_role(TIER_R[tier]),guild.get_role(SUBTIER_R[sub]),guild.get_role(CLASS_R[cls])] if r],reason="Tier set")
    disp="App" if tier in ("app","aplicant") else tier
    embed=discord.Embed(title="New Tier",description=f"**New Tier:**\n{target.mention} has been evaluated!\n\n**Tier:** {disp} {sub.capitalize()} {cls.capitalize()}\n\n**Region:** {reg}\n\n**Notes:** {note or '-'}",color=TIER_COL[tier],timestamp=datetime.now(timezone.utc))
    embed.set_footer(text=f"Evaluated by {message.author.display_name}",icon_url=message.author.display_avatar.url)
    await message.channel.send(embed=embed)

# ─────────────────────────────────────────────
#  I N F O   /   R O B L O X
# ─────────────────────────────────────────────

roblox_links: dict = {}

async def fetch_roblox(username):
    async with aiohttp.ClientSession() as s:
        async with s.post("https://users.roblox.com/v1/usernames/users",json={"usernames":[username],"excludeBannedUsers":False}) as r:
            data=await r.json()
            if not data.get("data"): return None
            u=data["data"][0]; uid=u["id"]; name=u["name"]
        async with s.get(f"https://thumbnails.roblox.com/v1/users/avatar-headshot?userIds={uid}&size=420x420&format=Png&isCircular=false") as r:
            td=await r.json()
            avatar=td["data"][0].get("imageUrl") if td.get("data") else None
    return {"name":name,"avatar":avatar}

def build_profile(user,rdata,rusername):
    rids={r.id for r in getattr(user,"roles",[])}
    phase=next((v for k,v in {1447047863736602777:"0",1447049414051889234:"1",1447050940187283648:"2",1447049536781418619:"3",1485358209760886894:"4",1485358385389113476:"5"}.items() if k in rids),None)
    sub=next((v for k,v in {1447056957868478554:"High",1447056940856377434:"Mid",1447056922158039062:"Low"}.items() if k in rids),None)
    cls=next((v for k,v in {1447057117533048985:"Strong",1447056992358105190:"Stable",1447056974934966353:"Weak"}.items() if k in rids),None)
    region=next((v for k,v in REG_ROLES.items() if k in rids),None)
    embed=discord.Embed(title=user.display_name,color=0xFFB6C1)
    if rdata and rdata.get("avatar"): embed.set_thumbnail(url=rdata["avatar"])
    dn=rdata["name"] if rdata else rusername
    embed.add_field(name="Roblox",value=f"[{dn}](https://www.roblox.com/users/search?keyword={dn})",inline=True)
    embed.add_field(name="Discord",value=user.name,inline=True)
    if phase: embed.add_field(name="Tier",value=" ".join(filter(None,[phase,sub,cls])),inline=False)
    if region: embed.add_field(name="Region",value=region,inline=False)
    embed.add_field(name="Streak",value=str(get_streak(user.id)),inline=False)
    return embed

class LinkModal(discord.ui.Modal,title="Link Roblox Account"):
    roblox_input=discord.ui.TextInput(label="Enter your Roblox username",placeholder="Your exact Roblox username",min_length=1,max_length=50)
    async def on_submit(self,interaction:discord.Interaction):
        username=self.roblox_input.value.strip(); roblox_links[interaction.user.id]=username
        await interaction.response.defer()
        rdata=await fetch_roblox(username)
        await interaction.followup.send(embed=build_profile(interaction.user,rdata,username))

class LinkView(discord.ui.View):
    def __init__(self): super().__init__(timeout=None)
    @discord.ui.button(label="Link Roblox Account",style=discord.ButtonStyle.danger,custom_id="link_roblox")
    async def link(self,interaction:discord.Interaction,button:discord.ui.Button):
        await interaction.response.send_modal(LinkModal())

# ─────────────────────────────────────────────
#  S L A S H   C O M M A N D S
# ───────────────────────────────────
