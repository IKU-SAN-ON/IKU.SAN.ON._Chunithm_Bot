import logging
import os

import discord
from discord import app_commands
from discord.ext import commands
from exceptions import team_course_exceptions
from services.web_auth_service import get_token
from utils.embed import error_embed, info_embed

logger = logging.getLogger("discord.bot.cogs.team_course")

WEB_URL_BASE = os.getenv("WEB_URL_BASE", "http://localhost:3000").rstrip("/")


@app_commands.guild_install()
@app_commands.guild_only()
class TeamCourseCog(commands.GroupCog, name="team-course"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        if isinstance(error, team_course_exceptions.TeamCourseError):
            embed = error_embed(description=error.args[0].get("message"))
            if not interaction.response.is_done():
                await interaction.response.send_message(embed=embed, ephemeral=True)
            else:
                await interaction.edit_original_response(embed=embed, view=None)
            return
        raise error

    @app_commands.command(
        name="browse",
        description="取得連結，開啟團隊課題（主題及課題曲）提案網頁。",
    )
    async def browse(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        token = await get_token(str(interaction.user.id))
        if not token:
            raise team_course_exceptions.TokenFetchException()

        url = f"{WEB_URL_BASE}/team-courses/propose/{token}"
        embed = info_embed(
            title="團隊課題提案",
            description=f"[點擊這裡開啟提案網頁]({url})\n\n{url}",
            fields=[
                (
                    "提示",
                    "連結有效期為 **30 分鐘**。過期後可再次使用 `/team-course browse` 取得新連結。",
                    False,
                )
            ],
        )
        await interaction.followup.send(embed=embed, ephemeral=True)


async def add(bot: commands.Bot):
    await bot.add_cog(TeamCourseCog(bot))
