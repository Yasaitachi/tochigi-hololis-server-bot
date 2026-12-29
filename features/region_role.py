import discord

from features.db import (
    get_region_role_map,
    set_region_role_id,
)


def resolve_region_role(guild: discord.Guild, region_name: str) -> discord.Role | None:
    """DB設定または同名ロールから対象地域のdiscord.Roleを解決する。"""
    role_map = get_region_role_map(guild.id)
    saved_role_id = role_map.get(region_name)
    if isinstance(saved_role_id, int) and saved_role_id > 0:
        role = guild.get_role(saved_role_id)
        if role is not None:
            return role

    matched = discord.utils.get(guild.roles, name=region_name)
    if matched is not None:
        set_region_role_id(guild.id, region_name, matched.id)
        return matched

    return None


class RegionRoleSelect(discord.ui.Select):
    """地域ロールボタンに紐づけるサーバーロールを選択するセレクトメニュー。"""

    def __init__(self, guild: discord.Guild, region_name: str, current_role_id: int | None):
        self.region_name = region_name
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
            placeholder=f"{region_name} に付与するロールを選択...",
            min_values=1,
            max_values=1,
            options=options,
            disabled=(len(options) == 1 and options[0].value == "none")
        )

    async def callback(self, interaction: discord.Interaction):
        """選択された地域ロールをDBに保存する。"""
        selected = self.values[0]
        if selected == "none":
            await interaction.response.edit_message(content="選択可能なロールがありません。", view=None)
            return

        role_id = int(selected)
        role = interaction.guild.get_role(role_id) if interaction.guild else None
        set_region_role_id(interaction.guild_id, self.region_name, role_id)
        role_label = role.mention if role else f"ID:{role_id}"
        await interaction.response.edit_message(
            content=f"**{self.region_name}** ボタンに紐づくロールを {role_label} に設定しました。",
            view=None
        )


class RegionRoleSelectView(discord.ui.View):
    """地域ロール選択セレクトメニューを保持するView。"""

    def __init__(self, guild: discord.Guild, region_name: str, current_role_id: int | None):
        super().__init__(timeout=180)
        self.add_item(RegionRoleSelect(guild, region_name, current_role_id))


class RegionRoleSettingsView(discord.ui.View):
    """統合管理パネルから地域ロールを1エリアずつ設定するView。"""

    def __init__(self, guild: discord.Guild):
        super().__init__(timeout=180)

    async def _open_region_select(
        self,
        interaction: discord.Interaction,
        region_name: str
    ):
        if interaction.guild is None:
            await interaction.response.send_message("サーバー内でのみ利用できます。", ephemeral=True)
            return
        role = resolve_region_role(interaction.guild, region_name)
        role_id = role.id if role else None
        await interaction.response.send_message(
            f"**{region_name}** に紐づけるロールを選択してください：",
            view=RegionRoleSelectView(interaction.guild, region_name, role_id),
            ephemeral=True
        )

    @discord.ui.button(label="那須エリア", style=discord.ButtonStyle.primary, row=0)
    async def nasu_setting(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._open_region_select(interaction, "那須エリア")

    @discord.ui.button(label="日光エリア", style=discord.ButtonStyle.primary, row=0)
    async def nikko_setting(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._open_region_select(interaction, "日光エリア")

    @discord.ui.button(label="県央エリア", style=discord.ButtonStyle.secondary, row=1)
    async def kenou_setting(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._open_region_select(interaction, "県央エリア")

    @discord.ui.button(label="県東エリア", style=discord.ButtonStyle.secondary, row=1)
    async def kentou_setting(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._open_region_select(interaction, "県東エリア")

    @discord.ui.button(label="県南エリア", style=discord.ButtonStyle.secondary, row=1)
    async def kennan_setting(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._open_region_select(interaction, "県南エリア")


class RegionRolePanelView(discord.ui.View):
    """5つの地域エリアロールをボタンで付与・解除できる永続View。"""

    def __init__(self):
        super().__init__(timeout=None)

    async def _send_ephemeral(self, interaction: discord.Interaction, content: str):
        """未応答でも応答済みでも安全にephemeralメッセージを送信する。"""
        try:
            if not interaction.response.is_done():
                await interaction.response.send_message(content, ephemeral=True)
            else:
                await interaction.followup.send(content, ephemeral=True)
        except Exception as e:
            print(f"[地域ロール応答送信エラー] {e}")

    async def _resolve_member(self, interaction: discord.Interaction) -> discord.Member | None:
        """インタラクションから操作対象のdiscord.Memberを取得（必要に応じてfetch）する。"""
        if interaction.guild is None:
            return None
        if isinstance(interaction.user, discord.Member):
            return interaction.user
        if interaction.user is None:
            return None
        cached = interaction.guild.get_member(interaction.user.id)
        if cached is not None:
            return cached
        try:
            return await interaction.guild.fetch_member(interaction.user.id)
        except Exception as e:
            print(f"[地域ロールメンバー取得エラー] guild={interaction.guild.id} user={interaction.user.id}: {e}")
            return None

    async def _toggle_region_role(self, interaction: discord.Interaction, region_name: str):
        """押下された地域ボタンに対応するロールを付与または解除する。"""
        try:
            if interaction.guild is None:
                await self._send_ephemeral(interaction, "サーバー内でのみ利用できます。")
                return

            member = await self._resolve_member(interaction)
            if member is None:
                await self._send_ephemeral(interaction, "メンバー情報を取得できませんでした。サーバー内で再度お試しください。")
                return

            role = resolve_region_role(interaction.guild, region_name)
            if role is None:
                await self._send_ephemeral(
                    interaction,
                    f"**{region_name}** に対応するロールが見つかりません。\n"
                    f"サーバーに `{region_name}` ロールを作成してください。"
                )
                return

            if role in member.roles:
                await member.remove_roles(role, reason=f"地域ロールボタンによる解除 ({region_name})")
                await self._send_ephemeral(
                    interaction,
                    f"**{region_name}**（{role.mention}）を解除しました。"
                )
            else:
                await member.add_roles(role, reason=f"地域ロールボタンによる付与 ({region_name})")
                await self._send_ephemeral(
                    interaction,
                    f"**{region_name}**（{role.mention}）を付与しました！"
                )
        except discord.Forbidden:
            await self._send_ephemeral(
                interaction,
                "エラー：Botにロールを付与・解除する権限がありません。\n"
                "Botのロールを付与したい地域ロールより上に移動し、「ロールの管理」権限を付与してください。"
            )
        except Exception as e:
            print(f"[地域ロール付与エラー] region={region_name}: {e}")
            await self._send_ephemeral(interaction, f"エラーが発生しました：{e}")

    @discord.ui.button(
        label="那須エリア",
        style=discord.ButtonStyle.primary,
        custom_id="region_role_nasu_btn",
        row=0
    )
    async def nasu_area_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._toggle_region_role(interaction, "那須エリア")

    @discord.ui.button(
        label="日光エリア",
        style=discord.ButtonStyle.primary,
        custom_id="region_role_nikko_btn",
        row=0
    )
    async def nikko_area_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._toggle_region_role(interaction, "日光エリア")

    @discord.ui.button(
        label="県央エリア",
        style=discord.ButtonStyle.secondary,
        custom_id="region_role_kenou_btn",
        row=1
    )
    async def kenou_area_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._toggle_region_role(interaction, "県央エリア")

    @discord.ui.button(
        label="県東エリア",
        style=discord.ButtonStyle.secondary,
        custom_id="region_role_kentou_btn",
        row=1
    )
    async def kentou_area_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._toggle_region_role(interaction, "県東エリア")

    @discord.ui.button(
        label="県南エリア",
        style=discord.ButtonStyle.secondary,
        custom_id="region_role_kennan_btn",
        row=1
    )
    async def kennan_area_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._toggle_region_role(interaction, "県南エリア")