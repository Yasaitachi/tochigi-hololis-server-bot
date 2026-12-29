import discord

from features.db import (
    get_verify_role_id,
    set_verify_role_id,
    get_welcome_channel_id,
    set_welcome_channel_id,
    get_verify_channel_id,
)
from rule_content import RULE_CARDS, RULE_EMBED_FOOTER


def build_welcome_embed(member: discord.Member) -> discord.Embed:
    """新規参加メンバー向けのウェルカムEmbedを生成する。"""
    embed = discord.Embed(
        title="ようこそ栃木ホロリス鯖へ！",
        description=(
            f"{member.mention} **({member.name})** さん、\n"
            "栃木ホロリス鯖へようこそ。\n\n"
            "コミュニケーションには認証が必要になりますので、\n"
            "<#1584060443045929093> に記載されている内容に沿って認証を行ってください。"
        ),
        color=discord.Color.teal()
    )
    if member.display_avatar:
        embed.set_thumbnail(url=member.display_avatar.url)
    return embed


def build_rule_embeds() -> list[discord.Embed]:
    """ルール定義から1枚のカード（単一Embed）を生成する。"""
    if not RULE_CARDS:
        fallback_embed = discord.Embed(
            title="ルールと注意事項",
            description="ルールが設定されていません。",
            color=discord.Color.blue()
        )
        fallback_embed.set_footer(text=RULE_EMBED_FOOTER)
        return [fallback_embed]

    card = RULE_CARDS[0]
    embed = discord.Embed(
        title=card.get("title"),
        description=card.get("description"),
        color=card.get("color", discord.Color.blue().value)
    )
    for field in card.get("fields", []):
        embed.add_field(
            name=field["name"],
            value=field["value"],
            inline=field.get("inline", False)
        )
    embed.set_footer(text=RULE_EMBED_FOOTER)
    return [embed]


async def dispatch_welcome_message(client: discord.Client, member: discord.Member):
    """新規メンバー参加時に設定済みチャンネルへウェルカムEmbedを送信する。"""
    if member.guild is None:
        return

    welcome_ch_id = get_welcome_channel_id(member.guild.id)
    if not welcome_ch_id:
        return

    channel = member.guild.get_channel(welcome_ch_id)
    if not isinstance(channel, discord.TextChannel):
        try:
            fetched = await client.fetch_channel(welcome_ch_id)
            channel = fetched if isinstance(fetched, discord.TextChannel) else None
        except Exception as e:
            print(f"[ウェルカム送信エラー] チャンネル取得失敗 ({welcome_ch_id}): {e}")
            return

    if channel is None:
        return

    try:
        await channel.send(embed=build_welcome_embed(member))
    except discord.Forbidden:
        print(f"[ウェルカム送信エラー] 権限不足: guild={member.guild.id} channel={channel.id}")
    except Exception as e:
        print(f"[ウェルカム送信エラー] guild={member.guild.id} member={member.id}: {e}")


class VerifyRoleSelect(discord.ui.Select):
    """「認証する」ボタンで付与するロールを選択するセレクトメニュー。"""

    def __init__(self, guild: discord.Guild, current_role_id: int | None):
        options = []
        for role in guild.roles:
            if role.is_default() or role.managed:
                continue
            options.append(
                discord.SelectOption(
                    label=role.name[:100],
                    value=str(role.id),
                    default=(current_role_id == role.id)
                )
            )
            if len(options) >= 25:
                break

        if not options:
            options.append(
                discord.SelectOption(
                    label="選択可能なロールがありません",
                    value="none",
                    default=True
                )
            )

        super().__init__(
            placeholder="「認証する」ボタンで付与する認証ロールを選択...",
            min_values=1,
            max_values=1,
            options=options,
            disabled=(len(options) == 1 and options[0].value == "none")
        )

    async def callback(self, interaction: discord.Interaction):
        """選択された認証ロールをDBに保存する。"""
        selected = self.values[0]
        if selected == "none":
            await interaction.response.edit_message(content="選択可能なロールがありません。", view=None)
            return

        role_id = int(selected)
        role = interaction.guild.get_role(role_id) if interaction.guild else None
        set_verify_role_id(interaction.guild_id, role_id)
        role_name = role.name if role else f"ID:{role_id}"
        await interaction.response.edit_message(
            content=f"「認証する」ボタンで付与する認証ロールを **{role_name}** に設定しました。",
            view=None
        )


class VerifyRoleSelectView(discord.ui.View):
    """認証ロール選択セレクトメニューを保持するView。"""

    def __init__(self, guild: discord.Guild, current_role_id: int | None):
        super().__init__(timeout=180)
        self.add_item(VerifyRoleSelect(guild, current_role_id))


class VerifyButtonView(discord.ui.View):
    """専用認証チャンネルに設置する永続「認証する」ボタンView。"""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="認証する",
        style=discord.ButtonStyle.success,
        custom_id="verify_channel_accept_btn",
        row=0
    )
    async def verify_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        """専用チャンネル内で押下ユーザーの認証ロールを付与する。"""
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("サーバー内でのみ利用できます。", ephemeral=True)
            return

        verify_channel_id = get_verify_channel_id(interaction.guild_id)
        if verify_channel_id is None or interaction.channel_id != verify_channel_id:
            await interaction.response.send_message(
                "認証は専用の認証チャンネルで行ってください。",
                ephemeral=True
            )
            return

        role_id = get_verify_role_id(interaction.guild_id)
        if not role_id:
            await interaction.response.send_message(
                "認証ロールがまだ設定されていません。管理者が設定を行ってください。",
                ephemeral=True
            )
            return

        role = interaction.guild.get_role(role_id)
        if role is None:
            await interaction.response.send_message(
                "設定された認証ロールが見つかりません。管理者に確認してください。",
                ephemeral=True
            )
            return

        try:
            if role in interaction.user.roles:
                await interaction.response.send_message(
                    f"認証済みです。ロール **{role.name}** はすでに付与されています。",
                    ephemeral=True
                )
            else:
                await interaction.user.add_roles(role, reason="認証ボタンによる認証ロール付与")
                await interaction.response.send_message(
                    f"認証が完了しました！ロール **{role.name}** を付与しました。",
                    ephemeral=True
                )
        except discord.Forbidden:
            await interaction.response.send_message(
                "エラー：Botにロールを付与・解除する権限がありません。Botのロール位置と「ロールの管理」権限を確認してください。",
                ephemeral=True
            )
        except Exception as e:
            await interaction.response.send_message(f"エラーが発生しました：{e}", ephemeral=True)


class WelcomeChannelSelect(discord.ui.Select):
    """ウェルカムメッセージを送信するテキストチャンネルを選択するセレクトメニュー。"""

    def __init__(self, guild: discord.Guild, current_channel_id: int | None):
        options = []
        for ch in guild.text_channels[:25]:
            options.append(
                discord.SelectOption(
                    label=f"#{ch.name}"[:100],
                    value=str(ch.id),
                    default=(current_channel_id == ch.id)
                )
            )

        if not options:
            options.append(
                discord.SelectOption(
                    label="利用可能なテキストチャンネルがありません",
                    value="none",
                    default=True
                )
            )

        super().__init__(
            placeholder="ウェルカムメッセージを送信するチャンネルを選択...",
            min_values=1,
            max_values=1,
            options=options,
            disabled=(len(guild.text_channels) == 0)
        )

    async def callback(self, interaction: discord.Interaction):
        """選択されたチャンネルをDBに保存し、確認メッセージを返す。"""
        selected = self.values[0]
        if selected == "none":
            await interaction.response.edit_message(
                content="サーバー内にテキストチャンネルが見つかりませんでした。",
                view=None
            )
            return

        channel_id = int(selected)
        ch = interaction.guild.get_channel(channel_id) if interaction.guild else None
        set_welcome_channel_id(interaction.guild_id, channel_id)
        ch_label = ch.mention if isinstance(ch, discord.TextChannel) else f"ID:{channel_id}"
        await interaction.response.edit_message(
            content=f"ウェルカムメッセージの送信先を {ch_label} に設定しました。",
            view=None
        )


class WelcomeChannelSelectView(discord.ui.View):
    """ウェルカムチャンネル選択セレクトメニューを保持するView。"""

    def __init__(self, guild: discord.Guild, current_channel_id: int | None):
        super().__init__(timeout=180)
        self.add_item(WelcomeChannelSelect(guild, current_channel_id))


class WelcomePanelView(discord.ui.View):
    """ウェルカムメッセージ設定パネルの永続ボタンView。"""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="送信先チャンネルを設定",
        style=discord.ButtonStyle.primary,
        custom_id="set_welcome_channel_btn",
        row=0
    )
    async def set_channel_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        """管理者向けに送信先チャンネル選択UIを表示する。"""
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("サーバー内でのみ利用できます。", ephemeral=True)
            return
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("このボタンは管理者のみ操作できます。", ephemeral=True)
            return

        current_ch_id = get_welcome_channel_id(interaction.guild_id)
        current_ch = interaction.guild.get_channel(current_ch_id) if current_ch_id else None
        current_label = current_ch.mention if isinstance(current_ch, discord.TextChannel) else "未設定"

        view = WelcomeChannelSelectView(
            interaction.guild,
            current_ch_id if isinstance(current_ch, discord.TextChannel) else None
        )
        await interaction.response.send_message(
            f"現在の送信先チャンネル：{current_label}\n変更先のチャンネルを選択してください：",
            view=view,
            ephemeral=True
        )