# Forex AI Market Analysis Platform

Full-stack **Forex, Metals, Crypto & Synthetic Indices AI Market Analysis Platform** built around:
1. **ICT Judas Swing & Asia → London → New York Daily Session Profiles** (`America/New_York` DST-aware)
2. **RBP (Rejected Breakout & Pullback)** multi-timeframe key-level scanner (`WRW`, `DRD`, `4R4`)
3. **CME FedWatch + Forex Factory News Intelligence** (`USD`, `CAD`, `AUD`)
4. **Telegram Forum-Topic Bot + Firebase Cloud Messaging (FCM)** real-time alerts & session-open alarms

---

## Architecture Overview

```
                      ┌──────────────────────────────────────┐
                      │    Deriv WebSocket Ingestion API     │
                      │ (Metals, Forex, Crypto, Synthetics)  │
                      └──────────────────┬───────────────────┘
                                         │ Live Candles & Historical Backfill
                                         ▼
┌────────────────────────────────────────────────────────────────────────────┐
│                           FASTAPI BACKEND ENGINE                           │
│                                                                            │
│  ┌───────────────────────┐  ┌───────────────────────┐  ┌────────────────┐  │
│  │  Daily Profile & ICT  │  │      RBP Engine       │  │ News Intel     │  │
│  │  Judas Swing Engine   │  │ (WRW · DRD · 4R4)     │  │ CME FedWatch + │  │
│  │ (00:00 NY, 15m/5m/1m  │  │ (QM, V, A, RBS, SBR   │  │ Forex Factory  │  │
│  │  MSS + FVG/OB Entry)  │  │  Closed HTF + LTF BO) │  │ USD / CAD / AUD│  │
│  └───────────┬───────────┘  └───────────┬───────────┘  └───────┬────────┘  │
│              └─────────────────────┐    │    ┌─────────────────┘           │
│                                    ▼    ▼    ▼                             │
│                      ┌─────────────────────────────────┐                   │
│                      │   Notification & Bot Workers    │                   │
│                      │  - FCM High-Priority Push       │                   │
│                      │  - Telegram Forum Topics        │                   │
│                      │  - Session Open Alarms (NY/LDN) │                   │
│                      │  - Bot Commands (/rbp, /profile)│                   │
│                      └────────────────┬────────────────┘                   │
│                                       │                                    │
│   ┌───────────────────────────────────┴────────────────────────────────┐   │
│   │ Async PostgreSQL (asyncpg) / SQLite Local Storage + Firebase Admin │   │
│   └───────────────────────────────────┬────────────────────────────────┘   │
└───────────────────────────────────────┼────────────────────────────────────┘
                                        │ REST APIs + FCM Push
                                        ▼
┌────────────────────────────────────────────────────────────────────────────┐
│                       FLUTTER MOBILE CLIENT (Android / iOS)                │
│                                                                            │
│  - Markets Tab: Watchlist (default XAUUSD, XAGUSD) + per-pair session tag  │
│  - Analysis Tab: Live TradingView + Judas Marked Chart (15M / 5M / 1M),    │
│    Zoom/Pan, Local Time Clocks & Session-Open Alarm                        │
│  - RBP Tab: Independent RBP scanner & watchlist (WRW / DRD / 4R4)          │
│  - Alerts Tab: FCM push history                                            │
│  - News Tab: CME FedWatch Tool chart comparison + Forex Factory calendar   │
└────────────────────────────────────────────────────────────────────────────┘
```

---

## Core Engines & Features

### 1. ICT Judas Swing & Asia → London → New York Daily Profile
Aligned strictly to `America/New_York` (`ZoneInfo("America/New_York")`) with automatic EST/EDT DST handling:
- **NY Midnight Open (`00:00 NY`)**: Tracks the `00:00 NY` opening price as the daily reference anchor.
- **Judas Swing Window (`00:00–05:00 AM NY`)**: Peak manipulation window after **London Open (`03:00 AM NY`)**.
  - **Bullish Judas Swing**: Strong false move *below* `00:00 NY` opening price → sweeps stops → upward `MSS` → retraces into buy-side **FVG** or **Order Block (OB)** → `BUY` with `10–20` pips SL below Judas low.
  - **Bearish Judas Swing**: Strong false move *above* `00:00 NY` opening price → sweeps stops → downward `MSS` → retraces into sell-side **FVG** or **Order Block (OB)** → `SELL` with `10–20` pips SL above Judas high.
- **8 Session Profile Scenarios**:
  - `NY_REVERSAL_BEARISH` / `NY_REVERSAL_BULLISH`
  - `NY_MANIPULATION_BEARISH` / `NY_MANIPULATION_BULLISH`
  - `LONDON_MANIPULATION_NY_CONTINUATION_BULLISH` / `BEARISH`
  - `ACCUMULATION_IN_PROGRESS`
- **Multi-Timeframe Execution (`15m` · `5m` · `1m`)**:
  - Evaluates the selected timeframe (`15m`, `5m`, or `1m`) and aligns OB (last opposite candle before `MSS`) and FVG (impulse imbalance around `MSS`) strictly with the `MSS` direction.
- **Per-Pair Session & Market-Open Gating**:
  - **Metals (`XAUUSD`, `XAGUSD`)**: Tags `COMEX GOLD` (`08:20–10:00 NY`), pauses signals during daily `ROLLOVER BREAK (17:00-18:00 NY)` and `WEEKEND CLOSED`.
  - **Forex (`USDCAD`, majors)**: Tags `US/CAD MACRO` (`08:30–10:00 NY`), respects `WEEKEND CLOSED`.
  - **Crypto & Synthetics (`BTCUSD`, `R_100`, Step/Jump)**: Active 24/7.

### 2. RBP (Rejected Breakout & Pullback) Scanner
Monitors an independent RBP instrument list (`Instrument.rbp_active`, separate from the Markets watchlist):
- **WRW (Weekly Rejected Weekly)**: Closed `1W` candle rejects MSNR key level → watches for `1D BO` → pullback.
- **DRD (Daily Rejected Daily)**: Closed `1D` candle rejects MSNR key level → watches for `4H BO` or `2H BO` → pullback.
- **4R4 (4H Rejected 4H)**: Closed `4H` candle rejects MSNR key level → watches for `1H BO` or `15m BO` → pullback.
- **MSNR Key Levels**: `QM` (Quasimodo), `V_SHAPE`, `A_SHAPE`, `RBS` (Resistance Become Support), `SBR` (Support Become Resistance).
- Only **fully closed** HTF candles (`is_complete=True` / elapsed bar duration) qualify as a valid rejection.

### 3. News Intelligence (CME FedWatch + Forex Factory)
- **Forex Factory Calendar**: Filtered for `USD`, `CAD`, and `AUD` events with Previous vs. Forecast impact analysis.
- **CME FedWatch Tool Integration**: Fetches live target-rate probability bars (left vs. right bars) and compares them directly against upcoming macro events.

### 4. Telegram Bot, Forum Topics & FCM Push
- **Single Bot, Multiple Forum Topics**:
  - `TELEGRAM_RBP_THREAD_ID`: Routes RBP Key Level Rejected & BO Formed alerts to your RBP Signals topic.
  - `TELEGRAM_PROFILE_THREAD_ID`: Routes Daily Profile signals & Session Open Alarms (`00:00 NY` Judas, `03:00 NY` London, `07:00 NY` New York) to your Daily Profile & News topic.
- **Interactive Bot Commands**:
  - `/rbp` — Scan RBP (`WRW / DRD / 4R4`) across active RBP pairs
  - `/profile` — Asia · London · NY Daily Profile signals
  - `/news` — CME FedWatch + Forex Factory (`USD/CAD/AUD`)
  - `/session` — Active Market Session (`America/New_York` clock & DST UTC windows)
  - `/gold` / `/silver` — `XAUUSD` / `XAGUSD` Daily Profile & RBP snapshot
  - `/pairs` — List Markets & RBP monitored instruments
  - `/status` — Backend, RBP & Daily Profile monitor status

---

## Repository Structure

```
forex-ai-platform/
├── Dockerfile                         # Root Dockerfile for Railway deployment
├── railway.json                       # Railway deployment config
├── render.yaml                        # Render config
├── docs/                              # Strategy PDFs (ICT Judas Swing, MSNR)
│
├── backend/                           # Python FastAPI Backend
│   ├── app/
│   │   ├── main.py                    # FastAPI app + background workers lifespan
│   │   ├── api/
│   │   │   ├── candles.py             # /candles/{symbol}, /candles/summary/watchlist
│   │   │   ├── daily_profile.py       # /profiles/daily, /profiles/daily/{symbol}, /profiles/monitor/*
│   │   │   ├── health.py              # /health
│   │   │   ├── instruments.py         # /instruments, /instruments/catalog, /{symbol}/toggle
│   │   │   ├── news.py                # /news/events, /news/fedwatch, /news/intelligence
│   │   │   ├── notifications.py       # /devices/register, /notifications
│   │   │   ├── rbp.py                 # /rbp/scan, /rbp/{symbol}, /rbp/instruments/*
│   │   │   └── sessions.py            # /sessions/current (NY DST-aware)
│   │   ├── core/                      # Config, database, logging
│   │   ├── models/                    # Instrument, Candle, Notification, Device, EconomicEvent
│   │   ├── schemas/                   # Pydantic request/response models
│   │   └── services/
│   │       ├── candle_service.py      # DB persistence + automatic Deriv historical backfill
│   │       ├── daily_profile/         # DailyProfileEngine, DailyProfileMonitorWorker
│   │       ├── market_data/           # Deriv WebSocket client & full instrument catalog
│   │       ├── news/                  # EconomicCalendarService, FedWatchService, NewsIntelligenceEngine
│   │       ├── notifications/         # NotificationService (FCM + Telegram), TelegramNotifier, BotWorker
│   │       └── rbp/                   # RBPEngine (WRW/DRD/4R4), RBPMonitorWorker
│   ├── tests/                         # Pytest suite (test_rbp_engine.py, test_api_endpoints.py, etc.)
│   └── requirements.txt
│
└── frontend/                          # Flutter Mobile Client
    └── lib/
        ├── main.dart                  # App shell + FCM handlers + deep-link navigation
        ├── models/                    # DailyProfile, SessionState, CandleModel, RBP, News
        ├── screens/
        │   ├── markets_screen.dart    # Watchlist + per-pair live session tags + catalog toggle
        │   ├── analysis_screen.dart   # TradingView + Judas Marked Chart (15M/5M/1M, Zoom/Pan, Alarms)
        │   ├── rbp_screen.dart        # RBP scanner (WRW/DRD/4R4) + independent RBP watchlist
        │   ├── alerts_screen.dart     # Notification history
        │   └── news_screen.dart       # CME FedWatch + Forex Factory (USD/CAD/AUD)
        ├── services/api_service.dart  # HTTP client with caching & deduplication
        └── widgets/
            └── deriv_chart_widget.dart # TradingView WebView + Judas Levels overlay bar
```

---

## Setup & Running Locally

### 1. Backend (FastAPI)

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate  |  macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

#### Key Environment Variables (`backend/.env` or Railway Variables)
- `DATABASE_URL` — PostgreSQL (`postgresql+asyncpg://...`) or SQLite for local dev
- `DERIV_APP_ID` / `DERIV_WS_URL` — Deriv WebSocket market data feed
- `TELEGRAM_BOT_TOKEN` — Telegram Bot token from `@BotFather`
- `TELEGRAM_CHAT_ID` — Group/supergroup ID (e.g. `-1005735772047`)
- `TELEGRAM_RBP_THREAD_ID` — Optional Forum Topic ID for RBP alerts (e.g. `4`)
- `TELEGRAM_PROFILE_THREAD_ID` — Optional Forum Topic ID for Daily Profile & News alerts (e.g. `2`)
- `FIREBASE_SERVICE_ACCOUNT_BASE64` (or `FIREBASE_SERVICE_ACCOUNT_JSON` / `FIREBASE_SERVICE_ACCOUNT_PATH`) — Firebase Admin credentials for FCM push notifications

### 2. Frontend (Flutter)

```bash
cd frontend
flutter pub get
flutter run
```

Ensure `frontend/android/app/google-services.json` is present for Firebase Cloud Messaging on Android.

---

## Testing

### Backend
```bash
cd backend
python -m pytest tests/test_rbp_engine.py tests/test_api_endpoints.py -v
```

### Frontend
```bash
cd frontend
flutter analyze
```

---

## Deployment

### Option A: Free Cloud Hosting (Render + Neon PostgreSQL + UptimeRobot)

#### Step 1: Create a Permanent Free PostgreSQL Database (Neon)
Render's free PostgreSQL expires after 30 days, so use **Neon** for a permanent free database:
1. Sign up free at **neon.tech** and create a new project.
2. Copy the PostgreSQL connection string (`postgresql://...`).
   - Note: [database.py](backend/app/core/database.py) automatically converts `postgresql://` to `postgresql+asyncpg://`, converts `sslmode=require` to `ssl=require`, and strips unsupported `channel_binding=require`.

#### Step 2: Deploy the Backend on Render
1. Push this repository to your GitHub account.
2. Go to **dashboard.render.com** → **New +** → **Web Service** (or **Blueprint** using [render.yaml](render.yaml)).
3. If creating a Web Service manually:
   - **Runtime:** `Docker`
   - **Dockerfile Path:** `backend/Dockerfile`
   - **Docker Context:** `backend`
   - **Health Check Path:** `/health`
   - **Plan:** `Free`
4. Under **Environment Variables**, add:
   - `ENVIRONMENT` = `production`
   - `DATABASE_URL` = `<your Neon connection string>`
   - `DERIV_APP_ID` = `1089`
   - `DERIV_WS_URL` = `wss://api.derivws.com/trading/v1/options/ws/public`
   - `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `TELEGRAM_ENABLED=True`, `TELEGRAM_RBP_THREAD_ID`, `TELEGRAM_PROFILE_THREAD_ID`
   - `FIREBASE_SERVICE_ACCOUNT_BASE64` (for FCM push)
5. Deploy and verify `https://<your-service>.onrender.com/health` returns `"status": "ok"` and `"database": {"status": "healthy"}`.

#### Step 3: Keep Render Awake 24/7 (UptimeRobot)
Render's free web service sleeps after 15 minutes with no HTTP traffic, which pauses background scanners.
1. Create a free account at **uptimerobot.com**.
2. Click **Add New Monitor** → **HTTP(s)**.
3. Enter `https://<your-service>.onrender.com/health`.
4. Set **Monitoring Interval** to **`5 minutes`** and save.

#### Step 4: Point the Flutter App to Your Backend
1. Open [api_service.dart](frontend/lib/services/api_service.dart) and update `baseUrl` and `candidateUrls` to `https://<your-service>.onrender.com`.
2. Build the Android APK:
   ```bash
   cd frontend
   flutter build apk
   ```

---

### Option B: Railway Deployment
Pushing to `main` triggers automatic Docker deployment via [Dockerfile](Dockerfile) and [railway.json](railway.json) with `/health` readiness checks.
