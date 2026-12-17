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
from utils.embed import error_embed
from utils.image_util import ImageProcessingError, prepare_image
from views.rating_check import RatingResultView, build_result_embed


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
                    "message",
                    "阿咧？音吉好像遇到了一些問題QAQ\n檢查一下指令格式或是圖片是否正確吧！",
                ),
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
                await interaction.edit_original_response(embed=embed)

            return

        raise error  # Propagate to global handler if unhandled.

    @app_commands.command(
        name="img_check", description="從CHUNITHM結算圖片中計算Rating！"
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
                message="音吉近視好像有點嚴重QAQ\n沒辦法從圖片中提取完整的資料啦xc",
                details="Extractor API returned incomplete data.",
            )

        # search for constant using the extracted data
        constant_result = await search_constant(extracted_name, extracted_difficulty)
        if (
            constant_result.get("success") is False
            or constant_result.get("success") is None
        ):
            raise RatingCheckError(
                message="音吉找不到這首歌的定數捏QAQ\n請確認圖片中的歌曲名稱是否正確！",
                details=f"Web API returned error: {constant_result.get('error')}",
            )

        matches = constant_result.get("data") or []
        if not matches:
            raise RatingCheckError(
                message="音吉找不到這首歌的定數捏QAQ\n請確認圖片中的歌曲名稱是否正確！",
                details="getsongconst returned no matches.",
            )

        most_confident = matches[0]
        embed = build_result_embed(
            most_confident, extracted_difficulty, extracted_score
        )
        view = RatingResultView(
            matches,
            extracted_difficulty,
            extracted_score,
            interaction.user.id,
        )

        view.message = await interaction.followup.send(
            embed=embed, view=view, wait=True
        )


async def add(bot: commands.Bot):
    cog = RatingCheckCog(bot)
    await bot.add_cog(cog)
