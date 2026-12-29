"""Private FastAPI service for Discord lookup operations used by the web app.

This service is intentionally small: it exposes only text/announcement channels
for the single configured guild. It has no public ingress; Compose keeps it on
the internal application network and every data endpoint requires BOT_API_KEY.
"""

from __future__ import annotations

import hmac
import logging
import os
from typing import Annotated, Any

import httpx
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

logger = logging.getLogger("discord.bot.api")

DISCORD_API_BASE = "https://discord.com/api/v10"
TEXT_CHANNEL_TYPES = {0: "text", 5: "announcement"}

app = FastAPI(
    title="IKUSANON Bot Internal API",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


class DiscordChannel(BaseModel):
    id: str
    name: str
    type: str
    category: str | None
    position: int
    nsfw: bool


class DiscordChannelList(BaseModel):
    channels: list[DiscordChannel]


class HealthResponse(BaseModel):
    ok: bool


def _require_api_key(x_api_key: str | None) -> None:
    expected = os.getenv("BOT_API_KEY", "")
    if not expected:
        logger.error("BOT_API_KEY is not configured")
        raise HTTPException(status_code=503, detail="Service is not configured.")
    if not x_api_key or not hmac.compare_digest(x_api_key, expected):
        raise HTTPException(status_code=401, detail="Invalid API key.")


def _allowed_channel_ids() -> set[str]:
    return {
        item.strip()
        for item in os.getenv("BOT_API_ALLOWED_CHANNEL_IDS", "").split(",")
        if item.strip()
    }


def _build_channels(raw_channels: Any) -> list[DiscordChannel]:
    if not isinstance(raw_channels, list):
        raise ValueError("Discord returned an invalid channel list")

    categories = {
        str(channel.get("id")): str(channel.get("name") or "Unknown")
        for channel in raw_channels
        if isinstance(channel, dict) and channel.get("type") == 4
    }
    allowed = _allowed_channel_ids()
    channels: list[DiscordChannel] = []
    for channel in raw_channels:
        if not isinstance(channel, dict):
            continue
        channel_type = channel.get("type")
        if channel_type not in TEXT_CHANNEL_TYPES:
            continue
        channel_id = str(channel.get("id") or "")
        name = channel.get("name")
        if not channel_id or not isinstance(name, str) or not name:
            continue
        if allowed and channel_id not in allowed:
            continue
        parent_id = channel.get("parent_id")
        channels.append(
            DiscordChannel(
                id=channel_id,
                name=name,
                type=TEXT_CHANNEL_TYPES[channel_type],
                category=categories.get(str(parent_id)) if parent_id else None,
                position=int(channel.get("position") or 0),
                nsfw=bool(channel.get("nsfw", False)),
            )
        )
    channels.sort(key=lambda item: (item.category or "", item.position, item.name))
    return channels


@app.get("/healthz", response_model=HealthResponse)
async def healthz() -> HealthResponse:
    return HealthResponse(ok=True)


@app.get("/internal/discord/channels", response_model=DiscordChannelList)
async def list_discord_channels(
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> DiscordChannelList:
    _require_api_key(x_api_key)

    token = os.getenv("DISCORD_TOKEN", "")
    guild_id = os.getenv("DISCORD_GUILD_ID", "").strip()
    if not token or not guild_id:
        logger.error("DISCORD_TOKEN or DISCORD_GUILD_ID is not configured")
        raise HTTPException(status_code=503, detail="Service is not configured.")

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                f"{DISCORD_API_BASE}/guilds/{guild_id}/channels",
                headers={"Authorization": f"Bot {token}"},
            )
    except httpx.HTTPError as exc:
        logger.warning("Failed to reach Discord channel API: %s", exc)
        raise HTTPException(status_code=502, detail="Discord is unavailable.") from exc

    if response.status_code != 200:
        logger.warning(
            "Discord channel API returned HTTP %s", response.status_code
        )
        raise HTTPException(status_code=502, detail="Discord is unavailable.")

    try:
        channels = _build_channels(response.json())
    except (ValueError, TypeError) as exc:
        logger.warning("Invalid Discord channel payload: %s", exc)
        raise HTTPException(status_code=502, detail="Discord is unavailable.") from exc

    return DiscordChannelList(channels=channels)
