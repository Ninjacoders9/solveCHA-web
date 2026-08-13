# SoleCHA — Render-ready website

Brand: **SoleCHA**  
Domain: **solvecha.com**

## Included
- Purple + light-blue glassmorphism landing page
- Login / registration / logout
- Password hashing
- SQLite database
- API key generation with `sc_` prefix
- One-time API key secret reveal
- Revoke / delete keys
- Developer docs page
- Bearer authentication
- `/api/v1/status`
- `/api/v1/detect`
- `render.yaml`
- `Procfile`
- Gunicorn production start command
- `/health` endpoint

## Run locally
```bash
pip install -r requirements.txt
python app.py
```

Open:
```text
http://127.0.0.1:5000
```

## Deploy to Render
1. Upload this project to GitHub.
2. In Render, create a new **Blueprint** from the repo, or a **Web Service**.
3. If using Web Service manually:
   - Runtime: Python
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `gunicorn app:app`
4. Deploy.
5. Render will give you a URL such as:
   `https://solvecha.onrender.com`
6. In Render → Settings → Custom Domains, add:
   `solvecha.com`
   and optionally:
   `www.solvecha.com`
7. Follow the DNS records Render gives you at your domain registrar.

## Important database note
Render free web-service storage is ephemeral. SQLite accounts/API keys may reset after service rebuilds/restarts.

For real users, use one of:
- Render Postgres
- A Render persistent disk on a paid plan
- Another managed Postgres provider

The code is currently a CAPTCHA testing/detection platform scaffold and does not automate solving third-party CAPTCHA challenges.


## v2 visual upgrade
- clearly blinking/pulsing solvecha.com status dot
- animated glass domain chip
- 3D mouse tilt hero card
- floating mascot animation
- orbit rings and scanner beam
- animated grid/background
- hover-lift feature cards and stats
- shimmer buttons
- reduced-motion accessibility support


## v4 additions
- Mobile-first navigation and responsive layout
- $5/month Pro plan
- 200 controlled test requests/day plan display
- Litecoin checkout
- Manual transaction-ID submission
- Owner payment approval page
- Website-to-API health connection

### New Render environment variables
```text
SOLECHA_API_BASE=http://node24.lunes.host:3291
LTC_PAYMENT_ADDRESS=YOUR_LTC_ADDRESS
ADMIN_EMAIL=YOUR_OWNER_ACCOUNT_EMAIL
```

Because the Render website is HTTPS and the current Lunes API endpoint is HTTP, this project checks the upstream API server-side from Flask instead of making the browser directly fetch an insecure HTTP endpoint.

For a production payment flow, use HTTPS for the API and automatic on-chain payment verification rather than trusting a submitted transaction ID.


## v5: Google account system + feature cards

SoleCHA account creation/login now uses Google OAuth/OpenID Connect.

### Render environment variables
```text
GOOGLE_CLIENT_ID=your_web_client_id.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=your_google_client_secret
```

In Google Cloud, create an OAuth 2.0 **Web application** client and add these authorized redirect URIs:

```text
https://solvecha.onrender.com/auth/google/callback
https://solvecha.com/auth/google/callback
```

Add the first one now. Add the custom-domain callback when solvecha.com is connected.

The home-page feature section is now a real responsive card grid with 3D hover lift, icon animation, border glow, and mobile fallback.
