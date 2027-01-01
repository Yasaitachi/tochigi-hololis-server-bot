import datetime

import discord

from features.db import (
    JST,
    save_simultaneous_watch,
    get_simultaneous_watch_events,
    mark_simultaneous_watch_renamed,
    mark_simultaneous_watch_chat_unlocked,
    get_simultaneous_watch_category_id,
    set_simultaneous_watch_category_id,
)


class CreateSimultaneousWatchModal(discord.ui.Modal, title="同時視聴を予約"):
    event_name = discord.ui.TextInput(
        label="イベント名",
        placeholder="例：〇〇 配信記念",
        required=True,
        max_length=80
    )
    stream_url = discord.ui.TextInput(
        label="配信URL",
        placeholder="例：https://www.youtube.com/watch?v=...",
        required=True,
        max_length=500
    )
    start_time = discord.ui.TextInput(
        label="開始時間（YYYY-MM-DD HH:MM）",
        placeholder="例：2027-01-15 20:00",
        required=True,
        max_length=16
    )

    async def on_submit(self, interaction: discord.Interaction):
        if interaction.guild is None:
            await interaction.response.send_message(
                "サーバー内でのみ利用できます。",
                ephemeral=True
            )
            return

        try:
            start_dt = datetime.datetime.strptime(
                self.start_time.value.strip(),
                "%Y-%m-%d %H:%M"
            ).replace(tzinfo=JST)
        except ValueError:
            await interaction.response.send_message(
                "開始時間は `YYYY-MM-DD HH:MM` 形式で入力してください。",
                ephemeral=True
            )
            return

        url = self.stream_url.value.strip()
        if not (url.startswith("http://") or url.startswith("https://")):
            await interaction.response.send_message(
                "配信URLは http:// または https:// で始めてください。",
                ephemeral=True
            )
            return

        category_id = get_simultaneous_watch_category_id(interaction.guild.id)
        category = (
            interaction.guild.get_channel(category_id)
            if category_id is not None
            else None
        )
        if not isinstance(category, discord.CategoryChannel):
            await interaction.response.send_message(
                "同時視聴の基準カテゴリが未設定です。\n"
                "`/watch` パネルの「作成先カテゴリを設定」からカテゴリを選択してください。",
                ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        try:
            overwrites = {
                interaction.guild.default_role: discord.PermissionOverwrite(
                    view_channel=True,
                    send_messages=False,
                    add_reactions=False
                ),
                interaction.guild.me: discord.PermissionOverwrite(
                    view_channel=True,
                    send_messages=True,
                    manage_channels=True,
                    manage_permissions=True
                )
            }
            text_channel = await interaction.guild.create_text_channel(
                name="連携チャンネル",
                category=category,
                topic=f"{url} | イベント開始: {self.start_time.value.strip()} JST",
                overwrites=overwrites,
                reason=f"{interaction.user.name} が同時視聴を予約"
            )
            voice_channel = await interaction.guild.create_voice_channel(
                name="専用VC",
                category=category,
                reason=f"{interaction.user.name} が同時視聴を予約"
            )

            now = datetime.datetime.now(JST)
            renamed = now >= start_dt - datetime.timedelta(days=1)
            chat_unlocked = now >= start_dt - datetime.timedelta(hours=1)

            if not renamed:
                await category.edit(
                    name="【同時視聴】",
                    reason="同時視聴予約の初期カテゴリ名設定"
                )
            else:
                await category.edit(
                    name=f"【同時視聴】 {self.event_name.value.strip()}"[:100],
                    reason="開始予定1日前のカテゴリ名変更"
                )

            if chat_unlocked:
                await text_channel.set_permissions(
                    interaction.guild.default_role,
                    send_messages=True,
                    add_reactions=True
                )

            save_simultaneous_watch(
                guild_id=interaction.guild.id,
                event_name=self.event_name.value.strip(),
                stream_url=url,
                start_time=start_dt.isoformat(),
                category_id=category.id,
                text_channel_id=text_channel.id,
                voice_channel_id=voice_channel.id,
                renamed=renamed,
                chat_unlocked=chat_unlocked
            )

            embed = discord.Embed(
                title="同時視聴を予約しました",
                description=(
                    f"**イベント名**: {self.event_name.value.strip()}\n"
                    f"**配信URL**: {url}\n"
                    f"**開始時間**: {self.start_time.value.strip()} (JST)"
                ),
                color=discord.Color.blurple()
            )
            embed.add_field(
                name="連携チャンネル",
                value=text_channel.mention,
                inline=True
            )
            embed.add_field(
                name="専用VC",
                value=voice_channel.mention,
                inline=True
            )
            embed.add_field(
                name="チャット解禁",
                value="開始1時間前に自動解禁",
                inline=False
            )

            await interaction.followup.send(embed=embed, ephemeral=True)
        except discord.Forbidden:
            await interaction.followup.send(
                "カテゴリ・チャンネル作成権限がありません。Botに「チャンネルの管理」権限を確認してください。",
                ephemeral=True
            )
        except Exception as error:
            await interaction.followup.send(
                f"同時視聴の準備中にエラーが発生しました：{error}",
                ephemeral=True
            )


class SimultaneousWatchCategorySelect(discord.ui.Select):
    """同時視聴で連携チャンネル・VCを作成する基準カテゴリを選択する。"""

    def __init__(self, guild: discord.Guild, current_category_id: int | None):
        options = [
            discord.SelectOption(
                label=category.name[:100],
                value=str(category.id),
                default=(category.id == current_category_id)
            )
            for category in guild.categories[:25]
        ]
        if not options:
            options.append(
                discord.SelectOption(
                    label="カテゴリがありません",
                    value="none",
                    default=True
                )
            )
        super().__init__(
            placeholder="同時視聴の作成先カテゴリを選択...",
            min_values=1,
            max_values=1,
            options=options,
            disabled=(len(options) == 1 and options[0].value == "none")
        )

    async def callback(self, interaction: discord.Interaction):
        if self.values[0] == "none":
            await interaction.response.edit_message(
                content="選択可能なカテゴリがありません。",
                view=None
            )
            return
        category_id = int(self.values[0])
        category = interaction.guild.get_channel(category_id) if interaction.guild else None
        set_simultaneous_watch_category_id(interaction.guild_id, category_id)
        label = category.name if isinstance(category, discord.CategoryChannel) else f"ID:{category_id}"
        await interaction.response.edit_message(
            content=f"同時視聴の作成先カテゴリを **{label}** に設定しました。",
            view=None
        )


class SimultaneousWatchCategorySelectView(discord.ui.View):
    def __init__(self, guild: discord.Guild, current_category_id: int | None):
        super().__init__(timeout=180)
        self.add_item(SimultaneousWatchCategorySelect(guild, current_category_id))


class SimultaneousWatchPanelView(discord.ui.View):
    """同時視聴予約用の管理パネル。"""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="作成先カテゴリを設定",
        style=discord.ButtonStyle.secondary,
        custom_id="set_simultaneous_watch_category_btn",
        row=0
    )
    async def set_category_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "サーバー内でのみ利用できます。",
                ephemeral=True
            )
            return
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message(
                "このボタンは管理者のみ操作できます。",
                ephemeral=True
            )
            return
        current_category_id = get_simultaneous_watch_category_id(interaction.guild.id)
        current_category = (
            interaction.guild.get_channel(current_category_id)
            if current_category_id is not None
            else None
        )
        current_label = (
            current_category.name
            if isinstance(current_category, discord.CategoryChannel)
            else "未設定"
        )
        await interaction.response.send_message(
            f"現在の作成先カテゴリ：**{current_label}**\n"
            "連携チャンネルと専用VCを作成するカテゴリを選択してください。",
            view=SimultaneousWatchCategorySelectView(
                interaction.guild,
                current_category_id
            ),
            ephemeral=True
        )

    @discord.ui.button(
        label="同時視聴を予約",
        style=discord.ButtonStyle.primary,
        custom_id="create_simultaneous_watch_btn",
        row=0
    )
    async def create_simultaneous_watch_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ):
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "サーバー内でのみ利用できます。",
                ephemeral=True
            )
            return
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message(
                "このボタンは管理者のみ操作できます。",
                ephemeral=True
            )
            return
        await interaction.response.send_modal(CreateSimultaneousWatchModal())


async def process_simultaneous_watch_updates(client: discord.Client):
    """同時視聴のカテゴリ名変更とチャット解禁を自動処理する。"""
    now = datetime.datetime.now(JST)

    for event in get_simultaneous_watch_events():
        (
            guild_id,
            event_name,
            _stream_url,
            start_time_str,
            category_id,
            text_channel_id,
            _voice_channel_id,
            renamed,
            chat_unlocked,
        ) = event

        try:
            start_dt = datetime.datetime.fromisoformat(start_time_str)
            if start_dt.tzinfo is None:
                start_dt = start_dt.replace(tzinfo=JST)
            else:
                start_dt = start_dt.astimezone(JST)
        except (TypeError, ValueError):
            continue

        guild = client.get_guild(guild_id)
        if guild is None:
            continue

        try:
            category = guild.get_channel(category_id)
            if isinstance(category, discord.CategoryChannel) and not renamed:
                if now >= start_dt - datetime.timedelta(days=1):
                    await category.edit(
                        name=f"【同時視聴】 {event_name}"[:100],
                        reason="開始予定1日前のカテゴリ名変更"
                    )
                    mark_simultaneous_watch_renamed(category_id)

            text_channel = guild.get_channel(text_channel_id)
            if isinstance(text_channel, discord.TextChannel) and not chat_unlocked:
                if now >= start_dt - datetime.timedelta(hours=1):
                    await text_channel.set_permissions(
                        guild.default_role,
                        send_messages=True,
                        add_reactions=True
                    )
                    mark_simultaneous_watch_chat_unlocked(category_id)
        except discord.Forbidden:
            print(f"[同時視聴自動更新エラー] 権限不足: guild={guild_id}")
        except (discord.HTTPException, discord.NotFound) as error:
            print(f"[同時視聴自動更新エラー] guild={guild_id}: {error}")
