import asyncio
import datetime
import discord

from features.db import (
    JST,
    get_support_settings,
    set_support_category_id,
    set_support_role_id,
    allocate_next_ticket_number,
    create_support_ticket_record,
    mark_ticket_closed,
    get_support_ticket_creator_id,
)


def can_configure_support(interaction: discord.Interaction) -> bool:
    """管理者または運営チームロール所持者かどうかを判定する。"""
    if interaction.guild is None or not isinstance(interaction.user, discord.Member):
        return False
    if interaction.user.guild_permissions.administrator:
        return True
    _, support_role_id = get_support_settings(interaction.guild_id)
    if support_role_id is None:
        return False
    return any(role.id == support_role_id for role in interaction.user.roles)


class CloseTicketModal(discord.ui.Modal, title="お問い合わせ クローズ確認"):
    """チケットチャンネルをクローズして削除する際の確認ダイアログ。"""

    close_reason = discord.ui.TextInput(
        label="クローズ理由（任意）",
        placeholder="例：対応が完了したため／解決済みのため",
        required=False,
        max_length=300,
        style=discord.TextStyle.paragraph
    )

    async def on_submit(self, interaction: discord.Interaction):
        """クローズ理由を記録し、10秒待機してからチケットチャンネルを削除する。"""
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message("この操作はチケットチャンネル内でのみ実行できます。", ephemeral=True)
            return

        reason_text = self.close_reason.value.strip() or "理由の記載なし"
        await interaction.response.send_message(
            f"お問い合わせをクローズします（理由：{reason_text}）。10秒後にチャンネルを削除します..."
        )

        mark_ticket_closed(channel.id)

        # 送信完了後に10秒間チャンネルを残してから削除処理へ進む
        await asyncio.sleep(10)

        try:
            await channel.delete(reason=f"{interaction.user.name} がチケットをクローズ（理由: {reason_text}）")
        except discord.NotFound:
            pass
        except discord.Forbidden:
            await interaction.followup.send(
                "エラー：チャンネルを削除する権限がありません。Botに「チャンネルの管理」権限があるか確認してください。",
                ephemeral=True
            )
        except Exception as e:
            await interaction.followup.send(f"削除中にエラーが発生しました：{e}", ephemeral=True)


class TicketCloseView(discord.ui.View):
    """チケットチャンネルに設置する永続クローズボタンView。"""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="お問い合わせをクローズする",
        style=discord.ButtonStyle.danger,
        custom_id="close_support_ticket_btn",
        row=0
    )
    async def close_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("サーバー内でのみ利用できます。", ephemeral=True)
            return

        if not interaction.user.guild_permissions.administrator:
            _, support_role_id = get_support_settings(interaction.guild.id)
            creator_id = get_support_ticket_creator_id(interaction.channel_id)
            is_support = support_role_id is not None and any(
                role.id == support_role_id for role in interaction.user.roles
            )
            if not is_support and creator_id != interaction.user.id:
                await interaction.response.send_message(
                    "このチケットをクローズできるのは作成者、運営チームロール、管理者のみです。",
                    ephemeral=True
                )
                return

        await interaction.response.send_modal(CloseTicketModal())


class CreateSupportTicketModal(discord.ui.Modal, title="お問い合わせフォーム"):
    """お問い合わせ内容と詳細を受け取り、専用チケットチャンネルを作成するモーダル。"""

    subject = discord.ui.TextInput(
        label="お問い合わせ内容",
        placeholder="例：ロール付与について／イベントに関する質問",
        required=True,
        max_length=120
    )
    detail = discord.ui.TextInput(
        label="詳細",
        placeholder="詳しい状況やご希望をご記入ください。",
        required=True,
        max_length=1500,
        style=discord.TextStyle.paragraph
    )
    image_note = discord.ui.TextInput(
        label="※画像は作成されたチャンネルで送付してください",
        placeholder="この欄は入力不要です（画像は作成されたチャンネルで送付してください）",
        required=False,
        max_length=200
    )

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message("サーバー内でのみ利用できます。", ephemeral=True)
            return

        category_id, support_role_id = get_support_settings(guild.id)
        category = guild.get_channel(category_id) if category_id else None
        support_role = guild.get_role(support_role_id) if support_role_id else None

        if not isinstance(category, discord.CategoryChannel):
            await interaction.response.send_message(
                "エラー：お問い合わせカテゴリが未設定です。「お問い合わせ設定」からカテゴリを選択してください。",
                ephemeral=True
            )
            return

        if support_role is None:
            await interaction.response.send_message(
                "エラー：運営チームロールが未設定です。「お問い合わせ設定」から運営チームロールを選択してください。",
                ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        ticket_num = allocate_next_ticket_number(guild.id)
        channel_name = f"ticket-{ticket_num:04d}"

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.user: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
                embed_links=True
            ),
            support_role: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
                embed_links=True,
                manage_messages=True
            ),
            guild.me: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_channels=True,
                manage_permissions=True
            )
        }

        try:
            ticket_channel = await guild.create_text_channel(
                name=channel_name,
                category=category,
                overwrites=overwrites,
                topic=f"お問い合わせ #{ticket_num:04d} | 作成者: {interaction.user} ({interaction.user.id})",
                reason=f"{interaction.user.name} がお問い合わせを作成"
            )

            now_str = datetime.datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")
            embed = discord.Embed(
                title=f"お問い合わせ {channel_name}",
                description=(
                    "運営チームからの返信をお待ちください。画像は作成されたチャンネルで送付してください。\n"
                    "対応終了時は下のボタンからクローズできます。"
                ),
                color=discord.Color.green()
            )
            embed.add_field(name="お問い合わせ者", value=f"{interaction.user.mention} (`{interaction.user.id}`)", inline=False)
            embed.add_field(name="お問い合わせ内容", value=self.subject.value.strip(), inline=False)
            embed.add_field(name="詳細", value=self.detail.value.strip(), inline=False)
            embed.set_footer(text=f"作成日時: {now_str} JST")

            await ticket_channel.send(
                content=f"{interaction.user.mention} {support_role.mention}",
                embed=embed,
                view=TicketCloseView()
            )

            create_support_ticket_record(
                ticket_channel.id,
                guild.id,
                ticket_num,
                interaction.user.id,
                self.subject.value.strip(),
                self.detail.value.strip(),
                now_str
            )

            await interaction.followup.send(
                f"お問い合わせチャンネル {ticket_channel.mention} を作成しました！画像は作成されたチャンネルで送付してください。",
                ephemeral=True
            )

        except discord.Forbidden:
            await interaction.followup.send(
                "エラー：Botに「チャンネルの管理」または「ロールの管理」権限がありません。サーバー権限を確認してください。",
                ephemeral=True
            )
        except Exception as e:
            await interaction.followup.send(f"エラーが発生しました：{e}", ephemeral=True)


class SupportCategorySelect(discord.ui.Select):
    """お問い合わせチケットを作成するカテゴリを選択するセレクトメニュー。"""

    def __init__(self, guild: discord.Guild, current_category_id: int | None):
        options = []
        for cat in guild.categories[:25]:
            options.append(
                discord.SelectOption(
                    label=cat.name[:100],
                    value=str(cat.id),
                    default=(current_category_id == cat.id)
                )
            )

        if not options:
            options.append(
                discord.SelectOption(
                    label="サーバー内にカテゴリがありません",
                    value="none",
                    default=True
                )
            )

        super().__init__(
            placeholder="1. お問い合わせカテゴリを選択...",
            min_values=1,
            max_values=1,
            options=options,
            disabled=(len(guild.categories) == 0)
        )

    async def callback(self, interaction: discord.Interaction):
        selected = self.values[0]
        if selected == "none":
            await interaction.response.edit_message(content="カテゴリが見つかりませんでした。")
            return

        cat_id = int(selected)
        cat = interaction.guild.get_channel(cat_id)
        set_support_category_id(interaction.guild_id, cat_id)
        cat_name = cat.name if cat else f"ID:{cat_id}"
        await interaction.response.edit_message(
            content=f"お問い合わせカテゴリを **{cat_name}** に保存しました。続けて運営チームロールも選択してください。"
        )


class SupportRoleSelect(discord.ui.Select):
    """お問い合わせチケットを閲覧できる運営チームロールを選択するセレクトメニュー。"""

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
            placeholder="2. 運営チームロールを選択...",
            min_values=1,
            max_values=1,
            options=options,
            disabled=(len(options) == 1 and options[0].value == "none")
        )

    async def callback(self, interaction: discord.Interaction):
        selected = self.values[0]
        if selected == "none":
            await interaction.response.edit_message(content="選択可能なロールがありません。")
            return

        role_id = int(selected)
        role = interaction.guild.get_role(role_id)
        set_support_role_id(interaction.guild_id, role_id)
        role_name = role.name if role else f"ID:{role_id}"
        await interaction.response.edit_message(
            content=f"運営チームロールを **{role_name}** に保存しました。"
        )


class SupportSettingsView(discord.ui.View):
    """お問い合わせカテゴリ・運営チームロール設定UIをまとめるView。"""

    def __init__(self, guild: discord.Guild, current_category_id: int | None, current_role_id: int | None):
        super().__init__(timeout=180)
        self.add_item(SupportCategorySelect(guild, current_category_id))
        self.add_item(SupportRoleSelect(guild, current_role_id))


class SupportPanelView(discord.ui.View):
    """お問い合わせパネルに設置する永続ボタンView（参加者向け）。"""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="お問い合わせをする",
        style=discord.ButtonStyle.primary,
        custom_id="open_support_ticket_btn",
        row=0
    )
    async def open_ticket_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(CreateSupportTicketModal())