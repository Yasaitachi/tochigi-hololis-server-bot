import hashlib
import hmac
import asyncio
import re
import secrets
import time
import unicodedata

import discord

from features.db import (
    get_verify_channel_id,
    get_verify_role_id,
    set_verify_role_id,
    issue_second_verify_code,
    get_second_verify_code,
    mark_second_verify_code_used,
    revoke_second_verify_code,
)


class VerifyRoleSelect(discord.ui.Select):
    """第二認証で付与するロールを選択するセレクトメニュー。"""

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
            placeholder="第二認証で付与するロールを選択...",
            min_values=1,
            max_values=1,
            options=options,
            disabled=(len(options) == 1 and options[0].value == "none")
        )

    async def callback(self, interaction: discord.Interaction):
        selected = self.values[0]
        if selected == "none":
            await interaction.response.edit_message(
                content="選択可能なロールがありません。",
                view=None
            )
            return

        role_id = int(selected)
        role = interaction.guild.get_role(role_id) if interaction.guild else None
        set_verify_role_id(interaction.guild_id, role_id)
        role_name = role.name if role else f"ID:{role_id}"
        await interaction.response.edit_message(
            content=f"第二認証で付与するロールを **{role_name}** に設定しました。",
            view=None
        )


class VerifyRoleSelectView(discord.ui.View):
    """第二認証ロール選択セレクトメニューを保持するView。"""

    def __init__(self, guild: discord.Guild, current_role_id: int | None):
        super().__init__(timeout=180)
        self.add_item(VerifyRoleSelect(guild, current_role_id))


def _second_verify_hash(code: str, salt: str) -> str:
    return hmac.new(
        salt.encode("utf-8"),
        code.encode("utf-8"),
        hashlib.sha256
    ).hexdigest()


class VerifyCodeModal(discord.ui.Modal, title="第二認証コード"):
    code = discord.ui.TextInput(
        label="DMで受け取った6桁のコード",
        placeholder="123456",
        required=True,
        min_length=6,
        max_length=6
    )

    async def on_submit(self, interaction: discord.Interaction):
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "サーバー内でのみ利用できます。",
                ephemeral=True
            )
            return

        verify_channel_id = get_verify_channel_id(interaction.guild_id)
        if verify_channel_id is None or interaction.channel_id != verify_channel_id:
            await interaction.response.send_message(
                "認証は専用の認証チャンネルで行ってください。",
                ephemeral=True
            )
            return

        submitted = str(self.code.value)
        submitted = unicodedata.normalize("NFKC", submitted)
        submitted = re.sub(r"[`｀]", "", submitted)
        submitted = re.sub(r"\s+", "", submitted)
        if not submitted.isdigit():
            await interaction.response.send_message(
                "コードは数字6桁で入力してください。",
                ephemeral=True
            )
            return

        record = get_second_verify_code(interaction.guild_id, interaction.user.id)
        if record is None:
            await interaction.response.send_message(
                "認証コードが発行されていません。「認証コードを発行」ボタンを押してください。",
                ephemeral=True
            )
            return

        code_salt, code_hash, expires_at, used_at, _issued_at = record
        now = int(time.time())
        if used_at is not None:
            await interaction.response.send_message(
                "このコードはすでに使用済みです。新しいコードを発行してください。",
                ephemeral=True
            )
            return
        if now >= expires_at:
            await interaction.response.send_message(
                "コードの有効期限（10分）が切れています。「認証コードを発行」ボタンで再発行してください。",
                ephemeral=True
            )
            return
        if not hmac.compare_digest(_second_verify_hash(submitted, code_salt), code_hash):
            await interaction.response.send_message(
                "コードが一致しません。",
                ephemeral=True
            )
            return

        role_id = get_verify_role_id(interaction.guild_id)
        role = interaction.guild.get_role(role_id) if role_id else None
        if role is None:
            await interaction.response.send_message(
                "設定された認証ロールが見つかりません。管理者に確認してください。",
                ephemeral=True
            )
            return

        try:
            if role not in interaction.user.roles:
                await interaction.user.add_roles(role, reason="第二認証コードの確認")
            mark_second_verify_code_used(interaction.guild_id, interaction.user.id, now)
            await interaction.response.send_message(
                f"認証が完了しました！ロール **{role.name}** を付与しました。",
                ephemeral=True
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "Botにロールを付与する権限がありません。Botのロール位置と「ロールの管理」権限を確認してください。",
                ephemeral=True
            )
        except Exception as error:
            await interaction.response.send_message(
                f"認証処理中にエラーが発生しました：{error}",
                ephemeral=True
            )


class VerifyButtonView(discord.ui.View):
    """第二認証のコード発行・入力パネル。"""

    def __init__(self):
        super().__init__(timeout=None)

    def _validate_context(self, interaction: discord.Interaction) -> bool:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            return False
        verify_channel_id = get_verify_channel_id(interaction.guild_id)
        return verify_channel_id is not None and interaction.channel_id == verify_channel_id

    @discord.ui.button(
        label="認証コードを発行",
        style=discord.ButtonStyle.success,
        custom_id="verify_channel_issue_code_btn",
        row=0
    )
    async def issue_code_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._validate_context(interaction):
            await interaction.response.send_message(
                "認証は専用の認証チャンネルで行ってください。",
                ephemeral=True
            )
            return

        role_id = get_verify_role_id(interaction.guild_id)
        role = interaction.guild.get_role(role_id) if role_id else None
        if role is None:
            await interaction.response.send_message(
                "認証ロールが設定されていません。管理者に確認してください。",
                ephemeral=True
            )
            return
        if role in interaction.user.roles:
            await interaction.response.send_message(
                f"認証済みです。ロール **{role.name}** はすでに付与されています。",
                ephemeral=True
            )
            return

        now = int(time.time())
        record = get_second_verify_code(interaction.guild_id, interaction.user.id)
        if record is not None:
            _code_salt, _code_hash, _expires_at, used_at, issued_at = record
            remaining_seconds = issued_at + 60 - now
            if used_at is None and remaining_seconds > 0:
                await interaction.response.send_message(
                    f"認証コードは発行済みです。再発行まであと約 **{remaining_seconds}秒** です。",
                    ephemeral=True
                )
                return

        code = f"{secrets.randbelow(1_000_000):06d}"
        code_salt = secrets.token_hex(16)
        code_hash = _second_verify_hash(code, code_salt)
        expires_at = now + (10 * 60)
        issue_second_verify_code(
            interaction.guild_id,
            interaction.user.id,
            code_salt,
            code_hash,
            now,
            expires_at
        )

        dm_embed = discord.Embed(
            title="第二認証コード",
            description=(
                "次のコードを専用認証チャンネルで入力してください。\n"
                "コードは他人に見せないでください。"
            ),
            color=discord.Color.orange()
        )
        dm_embed.add_field(name="6桁コード", value=f"```{code}```", inline=False)
        dm_embed.add_field(
            name="有効期限",
            value=(
                f"<t:{expires_at}:F>（<t:{expires_at}:R>）"
            ),
            inline=False
        )
        verify_channel_url = (
            f"https://discord.com/channels/{interaction.guild_id}/{interaction.channel_id}"
        )
        dm_embed.add_field(
            name="第二認証チャンネル",
            value=f"[サーバーの第二認証チャンネルへ移動]({verify_channel_url})",
            inline=False
        )

        try:
            await interaction.user.send(
                content=f"{interaction.guild.name} の第二認証コード",
                embed=dm_embed
            )
            button.disabled = True
            try:
                await interaction.message.edit(view=self)
            except (discord.Forbidden, discord.HTTPException, AttributeError):
                pass
            await interaction.response.send_message(
                "認証コードをDMで送信しました。DMを確認して「コードを入力」へ進んでください。",
                ephemeral=True
            )

            async def restore_issue_button():
                await asyncio.sleep(60)
                button.disabled = False
                try:
                    await interaction.message.edit(view=self)
                except (discord.Forbidden, discord.HTTPException, AttributeError):
                    pass

            asyncio.create_task(restore_issue_button())
        except discord.Forbidden:
            revoke_second_verify_code(interaction.guild_id, interaction.user.id)
            await interaction.response.send_message(
                "DMを送信できませんでした。DiscordのサーバーDM設定を許可してください。",
                ephemeral=True
            )

    @discord.ui.button(
        label="認証状況を確認",
        style=discord.ButtonStyle.secondary,
        custom_id="verify_channel_status_btn",
        row=1
    )
    async def status_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._validate_context(interaction):
            await interaction.response.send_message(
                "認証状況は専用認証チャンネルで確認してください。",
                ephemeral=True
            )
            return

        role_id = get_verify_role_id(interaction.guild_id)
        role = interaction.guild.get_role(role_id) if role_id else None
        if role is not None and role in interaction.user.roles:
            await interaction.response.send_message(
                f"認証済みです。ロール **{role.name}** は付与されています。",
                ephemeral=True
            )
            return

        record = get_second_verify_code(interaction.guild_id, interaction.user.id)
        if record is None:
            await interaction.response.send_message(
                "認証コードは未発行です。「認証コードを発行」を押してください。",
                ephemeral=True
            )
            return

        _code_salt, _code_hash, expires_at, used_at, issued_at = record
        now = int(time.time())
        if used_at is not None:
            status = "コードは使用済みです。再認証が必要な場合は新しいコードを発行してください。"
        elif now >= expires_at:
            status = (
                f"コードの有効期限（<t:{expires_at}:F>、<t:{expires_at}:R>）が切れています。\n"
                "「認証コードを発行」で再発行してください。"
            )
        else:
            remaining = expires_at - now
            status = (
                f"コードは有効です。残り約 **{remaining // 60}分** です。\n"
                f"期限：<t:{expires_at}:F>（<t:{expires_at}:R>）"
            )

        await interaction.response.send_message(
            f"{status}\n発行時刻：<t:{issued_at}:F>",
            ephemeral=True
        )

    @discord.ui.button(
        label="コードを入力",
        style=discord.ButtonStyle.primary,
        custom_id="verify_channel_enter_code_btn",
        row=0
    )
    async def enter_code_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._validate_context(interaction):
            await interaction.response.send_message(
                "認証は専用の認証チャンネルで行ってください。",
                ephemeral=True
            )
            return
        await interaction.response.send_modal(VerifyCodeModal())
