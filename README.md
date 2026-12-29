# IKU.SAN.ON._Chunithm_Bot

Discord bot and private internal API for Chunithm team utilities.

## Bot process

`python bot.py` runs the discord.py gateway bot.

Current slash commands include:

- `/boostday ...` — Boost Day proposals and links.
- `/team-course browse` — create a short-lived member link to the web team-course proposal pages.
- `/rating`, `/mention`, and song sync utilities.

## Private bot API

`api/main.py` is a FastAPI service started with:

```sh
python -m uvicorn api.main:app --host 0.0.0.0 --port 8001
```

It is intended only for the private Docker network. It exposes no public port and disables FastAPI documentation routes.

Endpoints:

- `GET /healthz`
- `GET /internal/discord/channels` — text/announcement channels in `DISCORD_GUILD_ID`
- `POST /internal/team-scores/capture` — fetch current CHUNITHM team-course scores through the existing Playwright parser

The two data endpoints require `X-API-Key: $BOT_API_KEY`.

Relevant environment:

```env
DISCORD_TOKEN=
DISCORD_GUILD_ID=
BOT_API_KEY=
BOT_API_ALLOWED_CHANNEL_IDS=
PARSER_SEGA_ID=
PARSER_SEGA_PW=
```

`BOT_API_ALLOWED_CHANNEL_IDS` is an optional comma-separated channel allowlist. It filters both listed channels and message sends. Parser state is stored under `/app/data`; mount that directory writable for both bot containers.
