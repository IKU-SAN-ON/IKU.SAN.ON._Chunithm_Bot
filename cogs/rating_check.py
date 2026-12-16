import aiohttp
import discord
from discord import app_commands
from discord.ext import commands
from exceptions.rating_check_exceptions import (
    ImageTooLarge,
    RatingCheckError,
    WorldEndNotSupported,
)
from services.extractor_service import extract_rating_from_image, search_constant
from utils.calculate_rating import calculate_rating
from utils.embed import error_embed, info_embed
from utils.image_util import ImageProcessingError, prepare_image


def build_result_embed(match: dict, difficulty: str, score: int) -> discord.Embed:
    rating = calculate_rating(score, match["constant"])
    is_unknown = match["unknown"]

    embed = info_embed(title="Rating 計算結果")
    embed.add_field(
        name="偵測到的歌曲",
        value=f"{match['title']} | {difficulty}",
        inline=False,
    )
    embed.add_field(name="偵測到的分數", value=f"{score:,}")
    embed.add_field(
        name="預計定數", value=f"{match['constant']:.1f}", inline=False
    )
    embed.add_field(name="計算出的 Rating", value=f"{rating:.2f}", inline=False)
    embed.set_footer(
        text="數據庫中貌似沒有找到定數呢～上面的是保底R值" if is_unknown else ""
    )
    return embed


class SongSelect(discord.ui.Select):
    def __init__(
        self,
        matches: list[dict],
        difficulty: str,
        score: int,
        selected_index: int = 0,
    ):
        self.matches = matches[:25]
        self.difficulty = difficulty
        self.score = score
        options = [
            discord.SelectOption(
                label=str(match["title"])[:100],
                description=f"定數 {match['constant']:.1f}",
                value=str(index),
                default=index == selected_index,
            )
            for index, match in enumerate(self.matches)
        ]
        super().__init__(
            placeholder="請選擇正確的歌曲",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction: discord.Interaction):
        index = int(self.values[0])
        match = self.matches[index]
        embed = build_result_embed(match, self.difficulty, self.score)
        view = RatingResultView(
            self.matches, self.difficulty, self.score, selected_index=index
        )
        await interaction.response.edit_message(embed=embed, view=view)


class RatingResultView(discord.ui.View):
    def __init__(
        self,
        matches: list[dict],
        difficulty: str,
        score: int,
        selected_index: int = 0,
    ):
        super().__init__(timeout=600.0)
        self.matches = matches[:25]
        self.difficulty = difficulty
        self.score = score
        self.selected_index = selected_index

        button = discord.ui.Button(
            label="選取歌曲", style=discord.ButtonStyle.secondary
        )
        button.callback = self.select_song
        self.add_item(button)

    async def select_song(self, interaction: discord.Interaction):
        view = discord.ui.View(timeout=600.0)
        view.add_item(
            SongSelect(
                self.matches,
                self.difficulty,
                self.score,
                selected_index=self.selected_index,
            )
        )
        await interaction.response.edit_message(view=view)


@app_commands.guild_install()
@app_commands.guild_only()
class RatingCheckCog(commands.GroupCog, name="rating"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: discord.app_commands.AppCommandError,
    ) -> None:
        """Global error handler for app commands in this cog."""

        if isinstance(error, RatingCheckError):
            embed = error_embed(
                description=error.args[0].get(
                    "message", "執行指令時發生錯誤，請檢查輸入並重試。"
                ),
            )

            if not interaction.response.is_done():
                await interaction.response.send_message(embed=embed, ephemeral=True)
            else:
                await interaction.edit_original_response(embed=embed)

            return

        raise error  # Propagate to global handler if unhandled.

    @app_commands.command(
        name="img_check", description="從 CHUNITHM 結算圖片中計算 Rating 結果。"
    )
    @app_commands.describe(image="CHUNITHM 結算圖片")
    async def rating_check(
        self, interaction: discord.Interaction, image: discord.Attachment
    ):
        # defer deployment
        await interaction.response.defer()

        # prepare payload for extractor API
        try:
            image_bytes, content_type, filename = prepare_image(
                await image.read(), image.content_type, image.filename
            )
        except ImageProcessingError:
            raise ImageTooLarge

        data = aiohttp.FormData()
        data.add_field(
            "image",
            image_bytes,
            filename=filename,
            content_type=content_type,
        )
        result = await extract_rating_from_image(data)

        extracted_name: str | None = result.get("song_name")
        extracted_difficulty: str | None = result.get("difficulty")
        extracted_score: int | None = result.get("score")

        if extracted_difficulty == "WORLDEND":
            raise WorldEndNotSupported()
        if not extracted_name or not extracted_difficulty or not extracted_score:
            raise RatingCheckError(
                message="無法從圖片中提取資料。",
                details="Extractor API returned incomplete data.",
            )

        # search for constant using the extracted data
        constant_result = await search_constant(extracted_name, extracted_difficulty)
        if (
            constant_result.get("success") is False
            or constant_result.get("success") is None
        ):
            raise RatingCheckError(
                message="無法搜尋定數。",
                details=f"Web API returned error: {constant_result.get('error')}",
            )

        matches = constant_result.get("data") or []
        if not matches:
            raise RatingCheckError(
                message="找不到符合的歌曲，請確認圖片中的歌曲名稱是否正確。",
                details="getsongconst returned no matches.",
            )

        most_confident = matches[0]
        embed = build_result_embed(
            most_confident, extracted_difficulty, extracted_score
        )
        view = RatingResultView(matches, extracted_difficulty, extracted_score)

        await interaction.followup.send(embed=embed, view=view)


async def add(bot: commands.Bot):
    cog = RatingCheckCog(bot)
    await bot.add_cog(cog)
