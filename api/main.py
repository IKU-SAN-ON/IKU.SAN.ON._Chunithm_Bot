"""Private FastAPI service for Discord lookup operations used by the web app.

This service is intentionally small: it exposes only text/announcement channels
for the single configured guild. It has no public ingress; Compose keeps it on
the internal application network and every data endpoint requires BOT_API_KEY.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import os
import re
from typing import Annotated, Any

import httpx
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator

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


class TeamScoresResponse(BaseModel):
    scores: dict[str, int]


class DiscordEmbedField(BaseModel):
    name: str = Field(min_length=1, max_length=256)
    value: str = Field(min_length=1, max_length=1024)
    inline: bool = False


class DiscordEmbed(BaseModel):
    title: str | None = Field(default=None, max_length=256)
    description: str | None = Field(default=None, max_length=4096)
    color: int | None = Field(default=None, ge=0, le=0xFFFFFF)
    fields: list[DiscordEmbedField] = Field(default_factory=list, max_length=25)

    @model_validator(mode="after")
    def has_content(self) -> "DiscordEmbed":
        if not self.title and not self.description and not self.fields:
            raise ValueError("Embed must contain a title, description or fields.")
        return self


class SendDiscordMessageRequest(BaseModel):
    channelId: str = Field(pattern=r"^\d{5,32}$")
    embed: DiscordEmbed


class SendDiscordMessageResponse(BaseModel):
    messageId: str


class DisplayNamesRequest(BaseModel):
    userIds: list[str] = Field(min_length=1, max_length=25)

    @field_validator("userIds")
    @classmethod
    def validate_user_ids(cls, values: list[str]) -> list[str]:
        result: list[str] = []
        for value in values:
            cleaned = value.strip()
            if not re.fullmatch(r"\d{5,32}", cleaned):
                raise ValueError("Invalid Discord user ID.")
            if cleaned not in result:
                result.append(cleaned)
        if not result:
            raise ValueError("At least one user ID is required.")
        return result


class DisplayNamesResponse(BaseModel):
    displayNames: dict[str, str]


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


@app.post("/internal/team-scores/capture", response_model=TeamScoresResponse)
async def capture_team_scores(
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> TeamScoresResponse:
    _require_api_key(x_api_key)

    try:
        from parser.team_course import get_team_course_scores

        raw_scores = await get_team_course_scores()
    except Exception as exc:
        logger.exception("Failed to fetch team course scores")
        raise HTTPException(
            status_code=502, detail="Team scores could not be fetched."
        ) from exc

    if not isinstance(raw_scores, dict):
        raise HTTPException(status_code=502, detail="Team scores are invalid.")
    scores: dict[str, int] = {}
    for raw_name, raw_score in raw_scores.items():
        name = str(raw_name).strip()
        if not name or isinstance(raw_score, bool):
            raise HTTPException(status_code=502, detail="Team scores are invalid.")
        try:
            score = int(raw_score)
        except (TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=502, detail="Team scores are invalid."
            ) from exc
        if score < 0:
            raise HTTPException(status_code=502, detail="Team scores are invalid.")
        scores[name] = score
    if not scores:
        raise HTTPException(status_code=502, detail="No team scores were returned.")

    return TeamScoresResponse(scores=scores)


@app.post("/internal/discord/messages", response_model=SendDiscordMessageResponse)
async def send_discord_message(
    payload: SendDiscordMessageRequest,
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> SendDiscordMessageResponse:
    _require_api_key(x_api_key)

    allowed = _allowed_channel_ids()
    if allowed and payload.channelId not in allowed:
        raise HTTPException(status_code=403, detail="Channel is not allowed.")

    token = os.getenv("DISCORD_TOKEN", "")
    if not token:
        logger.error("DISCORD_TOKEN is not configured")
        raise HTTPException(status_code=503, detail="Service is not configured.")

    embed = payload.embed.model_dump(exclude_none=True)
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(
                f"{DISCORD_API_BASE}/channels/{payload.channelId}/messages",
                headers={
                    "Authorization": f"Bot {token}",
                    "Content-Type": "application/json",
                },
                json={
                    "embeds": [embed],
                    "allowed_mentions": {"parse": []},
                },
            )
    except httpx.HTTPError as exc:
        logger.warning("Failed to reach Discord message API: %s", exc)
        raise HTTPException(status_code=502, detail="Discord is unavailable.") from exc

    if response.status_code != 200:
        logger.warning(
            "Discord message API returned HTTP %s: %s",
            response.status_code,
            response.text[:500],
        )
        raise HTTPException(status_code=502, detail="Discord could not send the message.")

    try:
        message_id = str(response.json()["id"])
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=502, detail="Discord returned an invalid response.") from exc
    if not message_id:
        raise HTTPException(status_code=502, detail="Discord returned an invalid response.")
    return SendDiscordMessageResponse(messageId=message_id)


def _discord_display_name(member: Any) -> str | None:
    if not isinstance(member, dict):
        return None
    user = member.get("user")
    candidates = [
        member.get("nick"),
        user.get("global_name") if isinstance(user, dict) else None,
        user.get("username") if isinstance(user, dict) else None,
    ]
    for candidate in candidates:
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    return None


@app.post("/internal/discord/display-names", response_model=DisplayNamesResponse)
async def get_discord_display_names(
    payload: DisplayNamesRequest,
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> DisplayNamesResponse:
    _require_api_key(x_api_key)

    token = os.getenv("DISCORD_TOKEN", "")
    guild_id = os.getenv("DISCORD_GUILD_ID", "").strip()
    if not token or not guild_id:
        logger.error("DISCORD_TOKEN or DISCORD_GUILD_ID is not configured")
        raise HTTPException(status_code=503, detail="Service is not configured.")

    semaphore = asyncio.Semaphore(5)

    async def fetch_name(client: httpx.AsyncClient, user_id: str) -> tuple[str, str | None]:
        async with semaphore:
            try:
                response = await client.get(
                    f"{DISCORD_API_BASE}/guilds/{guild_id}/members/{user_id}",
                    headers={"Authorization": f"Bot {token}"},
                )
            except httpx.HTTPError:
                return user_id, None
        if response.status_code != 200:
            return user_id, None
        try:
            return user_id, _discord_display_name(response.json())
        except ValueError:
            return user_id, None

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            results = await asyncio.gather(
                *(fetch_name(client, user_id) for user_id in payload.userIds)
            )
    except httpx.HTTPError as exc:
        logger.warning("Failed to reach Discord member API: %s", exc)
        raise HTTPException(status_code=502, detail="Discord is unavailable.") from exc

    display_names = {
        user_id: name for user_id, name in results if name is not None
    }
    return DisplayNamesResponse(displayNames=display_names)
