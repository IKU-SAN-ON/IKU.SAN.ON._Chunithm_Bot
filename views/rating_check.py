import discord
from utils.calculate_rating import calculate_rating
from utils.embed import info_embed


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


class AuthorOnlyView(discord.ui.View):
    """View that is restricted to the invoking user and disables its components on timeout."""

    def __init__(self, author_id: int, *, timeout: float = 600.0):
        super().__init__(timeout=timeout)
        self.author_id = author_id
        # discord.py does not keep a message reference on the view, so we store
        # it explicitly to be able to update the message after a timeout.
        self.message: discord.Message | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.author_id:
            return True

        await interaction.response.send_message(
            "只有指令的使用者可以操作這個選單。", ephemeral=True
        )
        return False

    async def on_timeout(self) -> None:
        for item in self.children:
            if hasattr(item, "disabled"):
                item.disabled = True

        if self.message is None:
            return

        try:
            await self.message.edit(view=self)
        except discord.HTTPException:
            # The message may have been deleted or become otherwise inaccessible.
            pass


async def reject_non_author(
    interaction: discord.Interaction, author_id: int
) -> bool:
    """Reply ephemerally and return True when the interaction is not from the author."""
    if interaction.user.id == author_id:
        return False

    await interaction.response.send_message(
        "只有指令的使用者可以操作這個選單。", ephemeral=True
    )
    return True


class SongSelect(discord.ui.Select):
    def __init__(
        self,
        matches: list[dict],
        difficulty: str,
        score: int,
        author_id: int,
        selected_index: int = 0,
    ):
        self.matches = matches[:25]
        self.difficulty = difficulty
        self.score = score
        self.author_id = author_id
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
        if await reject_non_author(interaction, self.author_id):
            return

        index = int(self.values[0])
        match = self.matches[index]
        embed = build_result_embed(match, self.difficulty, self.score)
        view = RatingResultView(
            self.matches,
            self.difficulty,
            self.score,
            self.author_id,
            selected_index=index,
        )
        view.message = interaction.message

        if self.view is not None:
            self.view.stop()

        await interaction.response.edit_message(embed=embed, view=view)


class RatingResultView(AuthorOnlyView):
    def __init__(
        self,
        matches: list[dict],
        difficulty: str,
        score: int,
        author_id: int,
        selected_index: int = 0,
    ):
        super().__init__(author_id, timeout=600.0)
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
        if await reject_non_author(interaction, self.author_id):
            return

        view = SongSelectView(
            self.matches,
            self.difficulty,
            self.score,
            self.author_id,
            selected_index=self.selected_index,
        )
        view.message = interaction.message

        self.stop()
        await interaction.response.edit_message(view=view)


class SongSelectView(AuthorOnlyView):
    def __init__(
        self,
        matches: list[dict],
        difficulty: str,
        score: int,
        author_id: int,
        selected_index: int = 0,
    ):
        super().__init__(author_id, timeout=600.0)
        self.add_item(
            SongSelect(
                matches,
                difficulty,
                score,
                author_id,
                selected_index=selected_index,
            )
        )
