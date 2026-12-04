<h1 align="center">WHATS OSINT</h1>

<p align="center">
  Suite OSINT WhatsApp: <strong>RapidAPI phone intel</strong> + <strong>WAHA</strong>
  (gruppi, presence, contatti, chat, channels, dossier, metriche di uso).
</p>

<p align="center">
  <strong>Author:</strong> Hackerpunk — PhD Curzi Fernando Lucio<br>
  <a href="https://hackerpunk.it">hackerpunk.it</a> ·
  <a href="https://github.com/hackerpunk2019">@hackerpunk2019</a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white" alt="Python version">
  <img src="https://img.shields.io/badge/WAHA-self--host-green">
  <img src="https://img.shields.io/badge/RapidAPI-optional-blue">
  <img src="https://img.shields.io/badge/Author-Hackerpunk-black">
</p>

---

## Features

### RapidAPI (numero)
- Foto profilo, about/status, business, devices, privacy, OSINT aggregato

### WAHA (sessione lab)
- **Dossier** numero: check-exists, contact, about, pic, presence snapshot, LID resolve (+ enrich RapidAPI)
- **Group invite preview** (`chat.whatsapp.com/...`)
- Dump **gruppi / chat / contatti / channels**
- **Presence monitor** online/offline/typing + JSONL
- **Metriche** fasce: notturna / diurna / pomeridiana / serale + heatmap 24h
- Messaggi chat (lab, account membro)

### UX
- Menu interattivo **Rich**
- CLI non-interattiva per automation
- Report JSON sotto `output/`

---

## Quick start

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # oppure usa .env già presente
```

### 1) RapidAPI (opzionale ma utile)
Imposta `RAPIDAPI_KEY` in `.env`.

### 2) WAHA (consigliato)

```bash
docker compose -f docker-compose.waha.yml up -d
# Dashboard → http://127.0.0.1:3000/dashboard → scan QR (session default)
```

`.env`:

```env
WAHA_URL=http://127.0.0.1:3000
WAHA_SESSION=default
WAHA_API_KEY=change-me
```

### 3) Avvio

```bash
python3 whatsapp-osint.py
```

---

## CLI examples

```bash
# UI interattiva
python3 whatsapp-osint.py

# Health WAHA
python3 whatsapp-osint.py --waha-health --json

# Dossier completo
python3 whatsapp-osint.py --dossier -p 393331234567 --json

# Presence 10 minuti, poll 10s
python3 whatsapp-osint.py --presence -p 393331234567 --duration 600 --interval 10

# Ricalcola metriche da JSONL
python3 whatsapp-osint.py --presence-report output/presence/presence_XXXX.jsonl --json

# Dump sessione
python3 whatsapp-osint.py --waha-groups --json
python3 whatsapp-osint.py --waha-chats --limit 30 --json
python3 whatsapp-osint.py --waha-contacts --json
python3 whatsapp-osint.py --waha-channels --json

# Group invite
python3 whatsapp-osint.py -l 'https://chat.whatsapp.com/XXXX' --json

# Phone RapidAPI only
python3 whatsapp-osint.py -p 393331234567 -q business --json
```

---

## Layout moduli

| File | Ruolo |
|------|--------|
| `whatsapp-osint.py` | Entry + menu Rich + CLI |
| `ui.py` | UI Rich |
| `waha_client.py` | Client HTTP WAHA |
| `ops_waha.py` | Dossier / dump / presence ops |
| `presence_monitor.py` | Collector + metriche fasce |
| `group_osint.py` | Invite parse + provider multipli |
| `phone_osint.py` | RapidAPI phone endpoints |

---

## Presence metrics

Durante `--presence` il tool:
1. fa `subscribe` ai target
2. mantiene la sessione `online`
3. ri-subscribe ogni ~5 minuti
4. scrive eventi in `output/presence/*.jsonl`
5. calcola minuti online per fascia e heatmap oraria UTC

Privacy WhatsApp del target limita last-seen/online se nascosti.

---

## Note

- Ambiente lab autorizzato; usa un numero WA di laboratorio.
- WAHA non è API ufficiale Meta.
- I dump gruppi/chat/contatti riguardano la **sessione collegata**.

---

## Credits & Author

**Hackerpunk — PhD Curzi Fernando Lucio**

- Site: [hackerpunk.it](https://hackerpunk.it)
- GitHub: [@hackerpunk2019](https://github.com/hackerpunk2019)

Upstream inspiration / original WhatsApp OSINT CLI concepts:
thanks to [kinghacker0/WhatsApp-OSINT](https://github.com/kinghacker0/WhatsApp-OSINT)
and [HackUnderway](https://github.com/HackUnderway).

Extended into a RapidAPI + WAHA OSINT suite by Hackerpunk.
