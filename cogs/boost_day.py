import logging
import os
from datetime import date

import discord
from discord import app_commands
from discord.ext import commands
from exceptions import boost_day_exceptions
from services.boost_day_service import get_month_proposals, get_user_proposals
from services.web_auth_service import get_token
from utils.calendar_image_utils import generate_all_calendar, generate_self_calendar
from utils.date_utils import is_month_key_format
from utils.embed import error_embed, info_embed

WEB_URL_BASE = os.getenv("WEB_URL_BASE", "http://localhost:3000")

logger = logging.getLogger("discord.bot.cogs.boost_day")


@app_commands.guild_install()
@app_commands.guild_only()
class BoostDayCog(commands.GroupCog, name="boostday"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def month_key_parser(self, month: str | None) -> str:
        """Parse month key from input or default to current month."""
        today = date.today()

        if month is None:
            month_key = f"{today.year}-{today.month:02d}"
        else:
            if not is_month_key_format(month):
                raise boost_day_exceptions.InvalidMonthFormatException()
            month_key = month

        return month_key

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: discord.app_commands.AppCommandError,
    ) -> None:
        """Global error handler for app commands in this cog."""

        if isinstance(error, boost_day_exceptions.BoostDayError):
            embed = error_embed(
                description=error.args[0].get(
                    "message",
                    "阿咧？音吉好像遇到了一些問題QAQ\n檢查一下指令格式是否正確吧！",
                )
            )
            # cater for footer limitations
            if (
                len(error_msg := f"詳細錯誤訊息：{error.args[0].get('details', '')}")
                <= 2048
            ):
                embed.set_footer(text=error_msg)

            if not interaction.response.is_done():
                await interaction.response.send_message(embed=embed, ephemeral=True)
            else:
                await interaction.edit_original_response(embed=embed, view=None)

            return

        raise error  # Propagate to global handler if unhandled.

    @app_commands.command(name="get_propose_link", description="獲取提案加成日超連結。")
    async def boost_day_get_propose_link(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        token = await get_token(str(interaction.user.id))
        if token is None:
            raise boost_day_exceptions.TokenFetchException()

        propose_url = f"{WEB_URL_BASE}/input/{token}"
        embed = info_embed(
            title="加成日提案超連結 ദ്ദി(˵ •̀ ᴗ - ˵ ) ✧",
            description=f"點擊超連結去提案網頁！{propose_url}",
        )
        embed.add_field(
            name="提示.ᐟ.ᐟ",
            value="超連結有效期是**30**分鐘喔！如果太久沒按，連結可是會失效的～",
            inline=False,
        )
        await interaction.followup.send(embed=embed, ephemeral=True)

    @app_commands.command(
        name="view_self", description="查看自己在指定月份的所有加成日提案 。"
    )
    @app_commands.rename(month="月份")
    @app_commands.describe(month="欲查詢的月份，格式為 YYYY-MM，預設為本月")
    async def my_boost_proposals(
        self, interaction: discord.Interaction, month: str | None = None
    ):
        await interaction.response.defer(ephemeral=True)

        month_key = await self.month_key_parser(
            month if month else f"{date.today().year}-{date.today().month:02d}"
        )

        proposals = await get_user_proposals(interaction.user.id, month_key)

        if not proposals:
            embed = info_embed(
                title="好像...沒有？",
                description=f"你在`{month_key}`好像沒有加成日提案呢！",
                color=discord.Color.blue(),
            )
            await interaction.followup.send(embed=embed, ephemeral=True)
            return

        year_int, month_int = map(int, month_key.split("-"))
        highlight_days = [p.target_date.day for p in proposals]

        calendar_png = generate_self_calendar(year_int, month_int, set(highlight_days))
        calendar_file = discord.File(calendar_png, filename="calendar.png")

        embed = info_embed(
            title=f"{month_key}的加成日提案",
            description="嘻嘻，找到啦～\n請查看以下日曆圖，框框有藍色背景日期就是你提案的日期喔！",
        )
        embed.set_image(url=f"attachment://{calendar_file.filename}")

        await interaction.followup.send(embed=embed, file=calendar_file, ephemeral=True)


@app_commands.default_permissions(manage_roles=True)
@app_commands.guild_install()
@app_commands.guild_only()
class BoostDayAdminCog(commands.GroupCog, name="boostday-admin"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def month_key_parser(self, month: str | None) -> str:
        """Parse month key from input or default to current month."""
        today = date.today()

        if month is None:
            month_key = f"{today.year}-{today.month:02d}"
        else:
            if not is_month_key_format(month):
                raise boost_day_exceptions.InvalidMonthFormatException()
            month_key = month

        return month_key

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: discord.app_commands.AppCommandError,
    ) -> None:
        """Global error handler for app commands in this cog."""

        if isinstance(error, boost_day_exceptions.BoostDayError):
            embed = error_embed(
                description=error.args[0].get(
                    "message",
                    "阿咧？音吉好像遇到了一些問題QAQ\n檢查一下輸入是否正確吧！",
                )
            )

            if not interaction.response.is_done():
                await interaction.response.send_message(embed=embed, ephemeral=True)
            else:
                await interaction.edit_original_response(embed=embed, view=None)

            return

        raise error  # Propagate to global handler if unhandled.

    @app_commands.command(
        name="view_all", description="查看指定月份的所有加成日提案 。"
    )
    @app_commands.rename(month="月份")
    @app_commands.describe(month="欲查詢的月份，格式為 YYYY-MM，預設為本月")
    async def boost_proposals(
        self, interaction: discord.Interaction, month: str | None = None
    ):
        month_key = await self.month_key_parser(month)
        proposals = await get_month_proposals(month_key)

        if not proposals:
            embed = info_embed(
                title="沒有加成日提案呢～",
                description=f"{month_key}沒有任何加成日提案。是不是忘記叫團員投票了？owo",
                color=discord.Color.blue(),
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return
        else:
            count_of_days = {}
            for p in proposals:
                day = p.target_date.day
                count_of_days[day] = count_of_days.get(day, 0) + 1

            year_int, month_int = map(int, month_key.split("-"))
            calendar_png = generate_all_calendar(year_int, month_int, count_of_days)
            calendar_file = discord.File(calendar_png, filename="calendar.png")

            embed = info_embed(
                title=f"{month_key}的加成日提案統計",
                description="統計完成！\n請團長大人（？）查看以下日曆圖！",
                fields=[
                    (
                        "説明 .ᐟ.ᐟ",
                        "日曆圖中框框背景的綠色越亮，就代表那天收到的提案數量越多！\n\n框框裏右方的數字表示那天有多少提案數量！\n\n看到可愛的吉娃娃了嗎？這代表那天的提案數量在本月排名前二，是阿吉私人推薦的加成日定案喔！",
                        False,
                    ),
                ],
            )
            embed.set_image(url=f"attachment://{calendar_file.filename}")

            await interaction.response.send_message(
                embed=embed, file=calendar_file, ephemeral=True
            )


async def add(bot: commands.Bot):
    await bot.add_cog(BoostDayCog(bot))
    await bot.add_cog(BoostDayAdminCog(bot))


async def remove(bot: commands.Bot):
    await bot.remove_cog("BoostDayCog")
    await bot.remove_cog("BoostDayAdminCog")
