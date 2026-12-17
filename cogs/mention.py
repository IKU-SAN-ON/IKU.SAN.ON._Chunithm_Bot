import aiohttp
import discord
from discord.ext import commands
from exceptions.rating_check_exceptions import RatingCheckError
from services.extractor_service import extract_rating_from_image, search_constant
from utils.image_util import ImageProcessingError, prepare_image
from views.rating_check import RatingResultView, build_result_embed


class MentionCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        """Handle mentions in messages."""
        if message.author.bot:
            return  # Ignore bot messages

        if not self.bot.user or self.bot.user not in message.mentions:
            return  # Ignore messages that don't mention the bot

        # === This part is intented to handle score checking. ===
        if ("rks" in message.content.lower()) or ("這多少" in message.content):
            attachments = message.attachments

            # This handles the case where the message is a reply to another message
            # with the attachment
            if not attachments and message.reference and message.reference.message_id:
                referenced = message.reference.resolved
                if not isinstance(referenced, discord.Message):
                    try:
                        referenced = await message.channel.fetch_message(
                            message.reference.message_id
                        )
                    except discord.HTTPException:
                        referenced = None
                if isinstance(referenced, discord.Message):
                    attachments = referenced.attachments

            # Check the number of attachments
            if len(attachments) == 0:
                await message.channel.send("什麼什麼多少？阿吉不知道你在說什麼啦 owo")
                return

            if len(attachments) >= 2:
                await message.channel.send("太多圖片了，阿吉的單核CPU要燒掉了 xc")
                return

            attachment = attachments[0]  # Get the first (and only) attachment

            # Check if image is image-like
            if (attachment.content_type is None) or (
                not attachment.content_type.startswith("image/")
            ):
                await message.channel.send("這不是圖片啦，阿吉不會算的啦 xc")
                return

            try:
                img_bytes = await attachment.read()  # Read the image bytes

                # prepare formdata for extractor API
                img, ctype, fname = prepare_image(
                    img_bytes, attachment.content_type, attachment.filename
                )
            except ImageProcessingError:
                await message.channel.send(
                    "阿咧？圖片好像有點問題 對不起阿吉沒辦法算QAQ"
                )
                return

            data = aiohttp.FormData()
            data.add_field(
                "image",
                img,
                filename=fname,
                content_type=ctype,
            )

            try:
                result = await extract_rating_from_image(data)
            except RatingCheckError as error:
                await message.channel.send(
                    "阿吉在算的時候遇到了一些問題xc\n-# 詳細錯誤訊息\n```\n"
                    + error.args[0].get("message", "無法從圖片中提取資料。")
                    + "\n```"
                )
                return

            extracted_name: str | None = result.get("song_name")
            extracted_difficulty: str | None = result.get("difficulty")
            extracted_score: int | None = result.get("score")

            if extracted_difficulty == "WORLDEND":
                await message.channel.send(
                    "這麼強！ :worship: \n可是那個那個... WORLD'S END的定數要怎麼算？owo?"
                )
                return
            if not extracted_name or not extracted_difficulty or not extracted_score:
                await message.channel.send("阿吉沒辦法從圖片中提取完整的資料QAQ")
                return

            try:
                constant_result = await search_constant(
                    extracted_name, extracted_difficulty
                )
            except RatingCheckError as error:
                await message.channel.send(
                    "阿吉找不到這首歌的定數捏QAQ\n-# 詳細錯誤訊息\n```\n"
                    + error.args[0].get("message", "無法搜尋定數。")
                    + "\n```"
                )
                return

            if (
                constant_result.get("success") is False
                or constant_result.get("success") is None
            ):
                await message.channel.send(
                    "阿吉找不到這首歌的定數捏QAQ\n-# 詳細錯誤訊息\n```\n"
                    + constant_result.get("message", "無法搜尋定數。")
                    + "\n```"
                )
                return

            matches = constant_result.get("data") or []
            if not matches:
                await message.channel.send(
                    "阿吉找不到這首歌的定數捏QAQ\n-# 詳細錯誤訊息\n```\n"
                    + constant_result.get("message", "無法搜尋定數。")
                    + "\n```"
                )
                return

            most_confident = matches[0]
            view = RatingResultView(
                matches,
                extracted_difficulty,
                extracted_score,
                message.author.id,
            )
            await message.reply(
                "這首應該是這樣的吧？",
                embed=build_result_embed(
                    most_confident,
                    extracted_difficulty,
                    extracted_score,
                ),
                view=view,
            )


async def add(bot: commands.Bot):
    cog = MentionCog(bot)
    await bot.add_cog(cog)
