# PriceWatch (OmniWarRoom AI)

> Alerte e-mail ou Slack dès qu'un concurrent change son prix, tombe en rupture de stock ou lance une promo.

PriceWatch est la version commerciale d'OmniWarRoom AI. Elle reprend la collecte web du projet de hackathon et la recentre sur un besoin que les e-commerçants paient : savoir **ce qui a changé** chez leurs concurrents, avec des faits précis (« 49,00 € → 39,00 € ») plutôt qu'un score de menace.

## Fonctionnement

1. Le client colle l'adresse des pages produit de ses concurrents.
2. Le worker relève chaque page à l'intervalle de sa formule, en essayant les sources de la moins chère à la plus chère :

   | Source | Coût | Quand |
   |---|---|---|
   | API publique Shopify (`/products/<handle>.js` et `.json`) ou WooCommerce (Store API) | Gratuit | Pages `/products/…`, `/product/…` ou `/produit/…` |
   | Page HTML en direct, avec l'empreinte réseau de Chrome (`curl_cffi`) | Gratuit | Toutes les pages |
   | API de scraping : ScrapingAnt, ZenRows, ScraperAPI, Scrapfly, ScrapingBee, Bright Data | Offres gratuites mensuelles, puis payant | Seulement si le site bloque la requête directe |
   | LLM Groq sur le texte de la page | Quelques centimes | Seulement si aucun prix n'a été trouvé |

   Les fournisseurs de scraping sont essayés dans l'ordre (modifiable avec `SCRAPER_ORDER`). Si l'un refuse, parce que son quota est épuisé par exemple, on passe au suivant. En cumulant les offres gratuites mensuelles (environ 10 000 requêtes chez ScrapingAnt, 5 000 chez ZenRows et 1 000 chez ScraperAPI en décembre 2026, **à vérifier**), on couvre des milliers de pages bloquées par mois sans payer. Dans une page HTML, le prix est cherché dans les données structurées JSON-LD, puis dans les balises meta, puis dans l'élément « price ».
3. Chaque relevé est comparé au précédent : baisse ou hausse de prix (au-delà d'un seuil réglable), rupture, retour en stock, début ou fin de promo.
4. Les changements sont regroupés en un seul message par client, envoyé par e-mail et/ou Slack, et affichés dans l'interface avec l'historique des prix.

## Formules

| Formule | Prix | Produits suivis | Fréquence |
|---|---|---|---|
| Gratuit | 0 € | 3 | toutes les 24 h |
| Starter | 29 €/mois | 25 | toutes les 6 h |
| Pro | 79 €/mois | 100 | toutes les 3 h |

Les limites sont dans [`pricewatch/config.py`](pricewatch/config.py). Elles restent rentables même dans le pire cas, si chaque relevé d'un client Pro passe par une API payante : 100 produits × 8 relevés × 30 jours = 24 000 requêtes par mois, soit quelques dollars au tarif des API les moins chères (de 0,10 à 0,50 $ les 1 000 requêtes simples selon les comparatifs de fin 2026, **à vérifier**). En pratique, la plupart des relevés passent par les sources gratuites.

## Architecture

```
pricewatch/
├── app.py        Interface client Streamlit (connexion Google, produits, alertes, abonnement)
├── worker.py     Boucle de relevés : python -m pricewatch.worker
├── monitor.py    Relevé d'une cible, comparaison, échéances, envoi des alertes
├── ui.py         Feuille de style et fragments HTML (étiquettes de prix, lignes, alertes)
├── static/fonts/ Polices auto-hébergées : Big Shoulders Display et Figtree (licence OFL)
├── .streamlit/   Thème de l'interface (distinct de celui de la démo)
├── platforms.py  API publiques Shopify et WooCommerce
├── extract.py    Extraction prix / stock / promo (JSON-LD, meta, HTML)
├── llm.py        Extraction par LLM (dernier recours)
├── fetch.py      Requête directe (curl_cffi), API de scraping, refus des adresses internes
├── diff.py       Détection des changements entre deux relevés
├── notify.py     E-mail (SMTP) et Slack
├── billing.py    Abonnements Stripe (Payment Links + lecture de l'API)
├── models.py     Comptes, cibles, relevés, événements
├── db.py         Postgres (DATABASE_URL) ou SQLite en local
└── config.py     Formules et réglages
```

## Lancer en local

```bash
python -m venv .venv && source .venv/bin/activate      # Windows : .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env        # renseigner au moins PRICEWATCH_DEV_EMAIL pour se connecter sans Google
pytest                                  # tests, depuis la racine
python -m pricewatch.worker             # worker, depuis la racine (second terminal)
cd pricewatch && streamlit run app.py   # interface, lancée depuis pricewatch/ pour charger son thème
```

## Mise en production

1. **Hébergement** (Railway ou Render) : le `Procfile` déclare deux processus, `web` (l'interface) et `worker` (les relevés). Lancez les deux, avec une base Postgres attachée (`DATABASE_URL`).
2. **Connexion Google** : créez un ID client OAuth dans Google Cloud Console, puis copiez [`.streamlit/secrets.toml.example`](.streamlit/secrets.toml.example) dans les secrets de l'hébergeur. Ne définissez **jamais** `PRICEWATCH_DEV_EMAIL` en production : cette variable désactive la connexion.
3. **Stripe** :
   - créez deux produits avec un prix mensuel (Starter 29 €, Pro 79 €) et notez leurs ID (`price_...`) dans `STRIPE_PRICE_STARTER` / `STRIPE_PRICE_PRO` ;
   - créez un Payment Link par prix (`STRIPE_LINK_STARTER` / `STRIPE_LINK_PRO`) ;
   - activez le portail client et mettez son lien dans `STRIPE_PORTAL_URL` ;
   - `STRIPE_SECRET_KEY` sert uniquement à lire les abonnements. Une clé restreinte en lecture seule sur Customers et Subscriptions suffit.

   La formule est relue dans Stripe à la connexion, avec le bouton « J'ai payé », et toutes les 6 h par le worker, ce qui applique aussi les résiliations. Le client doit payer avec l'e-mail de son compte Google (il est prérempli dans le lien).
4. **Alertes e-mail** : `MAIL_SENDER` / `MAIL_PASSWORD`, comme pour la démo. Pour un vrai volume, passez à un service d'envoi transactionnel (Brevo, Postmark, Resend).

## Limites connues et points juridiques

- Le relevé du premier « price » de la page HTML peut se tromper sur les pages qui affichent plusieurs produits. Le JSON-LD, présent sur la plupart des boutiques, est prioritaire.
- Les sites qui chargent leur prix en JavaScript sans données structurées ne sont lisibles qu'avec une API de scraping ou le LLM. Certains anti-robots (par exemple sur decathlon.fr) bloquent aussi les requêtes directes avec l'empreinte de Chrome.
- Les prix relevés sont ceux du pays du serveur : Shopify adapte la devise et le prix au visiteur. Pour des clients français, hébergez le worker en Europe.
- Les polices sont servies par l'application elle-même, pas par Google Fonts : l'adresse IP des visiteurs n'est pas transmise à Google.
- Vérifiez les conditions d'utilisation des sites surveillés. PriceWatch ne relève que des pages publiques, à faible fréquence, mais certains sites interdisent toute collecte automatisée.
- Les adresses saisies par les clients sont relevées par le serveur : les adresses internes (localhost, réseau privé, métadonnées cloud) sont refusées, y compris après redirection.

---

# Démo d'origine : OmniWarRoom AI (hackathon)

La démo multi-agents du hackathon reste disponible et inchangée : `streamlit run ui/app.py`.

> **Autonomous Multi-Agent Swarm for Real-Time Competitive Intelligence & Automated Market Countermeasures**

Built for the **Bright Data AI Agents & Web Data Hackathon (Lablab.ai)**.  
Stack: **LangGraph · Groq · Google Gemini · Bright Data MCP · Streamlit**

---

## Overview

OmniWarRoom AI deploys an autonomous swarm of specialized AI agents that continuously monitor competitor ecosystems, evaluate threat levels in real time, and formulate actionable business counter-strategies.

**Dual-track coverage:**
- **GTM Intelligence** — competitor pricing drops, stock levels, aggressive campaigns
- **Risk & Compliance** — market vulnerabilities, product anomalies, customer sentiment crises

---

## Architecture

```
Bright Data Web/SERP (live unblocked data)
        ���
        ▼
┌─────────────────────────────────────────┐
│             LANGGRAPH SWARM             │
│                                         │
│  Scout ──��� Analyst ──► Tactician        │
│  (scrape)  (LLM eval) (if threat ≥ 3)  │
│                │                        │
│           Persistence                   │
│           (Cognee memory)               │
└─────────────────────────────────────────┘
        │
        ▼
Streamlit Dashboard  ·  Email Alert  ·  Voice Briefing
```

**Agents:**
| Agent | Model | Role |
|-------|-------|------|
| Scout | Groq llama-3.1-8b | Live data collection via Bright Data MCP |
| Analyst | Gemini 2.0 Flash + Qwen3-32B | Structured threat scoring (Pydantic) |
| Tactician | Groq llama-3.3-70b | Counter-strategy & ROI plan (threat ≥ 3) |
| Persistence | Cognee | Memory enrichment across cycles |

---

## Features

- Real-time SVG brain visualization with 6 agent states (JS polling, no st.rerun)
- Autonomous worker loop with configurable interval and URL targets
- Email alerts via SMTP (auto-detects server from sender domain: Gmail, mail.fr, etc.)
- Voice command input via Speechmatics REST API
- STRATEGIC ALERT card with expand/collapse toggle
- Full history, journal, and GTM alert feed

---

## Quick Start

### Prerequisites
- Python 3.12+
- A Bright Data account with Web Unlocker + SERP zones
- Groq API key (free tier works)
- Google Gemini API key

### 1. Clone & install

```bash
git clone https://github.com/gracieux-dev/omni-war-room-ai.git
cd omni-war-room-ai
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure environment

```bash
cp .env.example .env
# Edit .env with your API keys
```

Required keys:
```env
GROQ_API_KEY=...
GOOGLE_API_KEY=...
BRIGHT_DATA_API_KEY=...
BRIGHT_DATA_UNLOCKER_ZONE=...
BRIGHT_DATA_SERP_ZONE=...
BRIGHT_DATA_MCP_URL=...
```

Optional:
```env
MAIL_SENDER=you@mail.fr        # Email alerts (auto-detects SMTP from domain)
MAIL_PASSWORD=...
AIML_API_KEY=...               # Tertiary LLM fallback
SPEECHMATICS_API_KEY=...       # Voice command transcription
TRIGGERWARE_API_KEY=...        # GTM webhook integration
```

### 3. Run

```bash
streamlit run ui/app.py
```

Or use the startup script:
```bash
bash start.sh
```

---

## Deployment

### Streamlit Community Cloud
1. Push to GitHub (`.env` is gitignored — add secrets via dashboard)
2. Set main file path: `ui/app.py`
3. Add all env vars in the Secrets section

### Railway / Render
The `Procfile` now starts PriceWatch. To deploy this demo instead, use the start command:
```
streamlit run ui/app.py --server.port $PORT --server.address 0.0.0.0
```
Add env vars in the platform dashboard.

### VPS / Docker
```bash
# Install dependencies
pip install -r requirements.txt

# Copy and fill .env
cp .env.example .env && nano .env

# Start
bash start.sh
```

---

## Project Structure

```
omni-war-room-ai/
├── ui/
│   ├── app.py                  # Streamlit dashboard
│   ├── brain_loader.py         # Brain state file helper
│   ├── brain_component.html    # SVG brain visualization (JS polling)
│   └── static/                 # Static files served by Streamlit
├── agents/
│   ├── agent_graph.py          # LangGraph swarm definition
│   └── schemas.py              # Pydantic output schemas
├── tools/
│   └── bright_data_mcp.py      # Bright Data MCP client
├── data/                       # Runtime data (gitignored)
├── worker.py                   # Autonomous worker loop
├── requirements.txt
├── Procfile                    # Cloud deployment
├── start.sh                    # Local startup
├── .env.example                # Environment template
└── .streamlit/config.toml
```

---

## Notes

- The **autonomous worker** (`worker.py`) is started/stopped from the UI. On cloud platforms without persistent compute, run it as a separate process or background job.
- `pyttsx3` (voice briefing) requires system TTS libraries ��� not available on most cloud platforms. It fails silently if unavailable.
- `cognee` memory uses a local SQLite database inside `.venv` by default — set `COGNEE_DB_PATH` to a writable path for cloud deployments.
