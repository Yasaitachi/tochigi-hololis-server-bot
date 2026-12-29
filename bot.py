import os
import datetime
import asyncio

import discord
from discord import app_commands
from discord.ext import tasks, commands
from dotenv import load_dotenv

from features.db import (
    JST,
    REGION_AREAS,
    init_db,
    get_target_forum_id,
    get_support_settings,
    get_verify_role_id,
    get_welcome_channel_id,
    get_mod_log_channel_id,
)
from features.welcome_verify import (
    build_rule_embeds,
    dispatch_welcome_message,
    VerifyRoleSelectView,
    VerifyButtonView,
    WelcomeChannelSelectView,
    WelcomePanelView,
)
from features.live_forum import (
    ForumSelectView,
    AdminPanelView,
    process_scheduled_unlocks,
)
from features.support import (
    can_configure_support,
    SupportSettingsView,
    SupportPanelView,
    TicketCloseView,
)
from features.region_role import (
    RegionRolePanelView,
    resolve_region_role,
)
from features.mod_log import (
    ModLogChannelSelectView,
    send_mod_log,
)

# ==========================================
# 環境変数読み込み
# ==========================================
load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")
if not TOKEN:
    raise RuntimeError("環境変数 DISCORD_TOKEN が設定されていません。.env または環境変数を確認してください。")

raw_guild_id = os.getenv("GUILD_ID", "").strip()
GUILD_ID = int(raw_guild_id) if raw_guild_id.isdigit() else None


# ==========================================
# 統合管理者設定パネル（永続View）
# ==========================================
class MasterAdminPanelView(discord.ui.View):
    """ウェルカム・認証ロール・ライブ感想フォーラム・お問い合わせ・モデレーションログ設定を統合した永続View。"""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="ウェルカム送信先を設定",
        style=discord.ButtonStyle.primary,
        custom_id="master_set_welcome_channel_btn",
        row=0
    )
    async def welcome_channel_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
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
            f"現在のウェルカム送信先：{current_label}\n変更先のチャンネルを選択してください：",
            view=view,
            ephemeral=True
        )

    @discord.ui.button(
        label="認証ロールを設定",
        style=discord.ButtonStyle.success,
        custom_id="master_set_verify_role_btn",
        row=0
    )
    async def verify_role_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("サーバー内でのみ利用できます。", ephemeral=True)
            return
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("このボタンは管理者のみ操作できます。", ephemeral=True)
            return

        current_role_id = get_verify_role_id(interaction.guild_id)
        current_role = interaction.guild.get_role(current_role_id) if current_role_id else None
        role_label = current_role.mention if current_role else "未設定"

        view = VerifyRoleSelectView(interaction.guild, current_role_id)
        await interaction.response.send_message(
            f"現在の認証ロール：{role_label}\n変更するロールを選択してください：",
            view=view,
            ephemeral=True
        )

    @discord.ui.button(
        label="ライブ感想フォーラムを設定",
        style=discord.ButtonStyle.secondary,
        custom_id="master_set_live_forum_btn",
        row=1
    )
    async def live_forum_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("サーバー内でのみ利用できます。", ephemeral=True)
            return
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("このボタンは管理者のみ操作できます。", ephemeral=True)
            return

        current_forum_id = get_target_forum_id(interaction.guild_id)
        current_forum = interaction.guild.get_channel(current_forum_id) if current_forum_id else None
        current_label = f"`{current_forum.name}`" if isinstance(current_forum, discord.ForumChannel) else "未設定"

        view = ForumSelectView(
            interaction.guild,
            current_forum_id if isinstance(current_forum, discord.ForumChannel) else None
        )
        await interaction.response.send_message(
            f"現在の作成先フォーラム：{current_label}\n変更先のフォーラムチャンネルを選択してください：",
            view=view,
            ephemeral=True
        )

    @discord.ui.button(
        label="お問い合わせ設定",
        style=discord.ButtonStyle.secondary,
        custom_id="master_set_support_btn",
        row=1
    )
    async def support_settings_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not can_configure_support(interaction):
            await interaction.response.send_message(
                "この設定は管理者または運営チームロールを持つメンバーのみ操作できます。",
                ephemeral=True
            )
            return

        cat_id, role_id = get_support_settings(interaction.guild_id)
        cat = interaction.guild.get_channel(cat_id) if cat_id else None
        role = interaction.guild.get_role(role_id) if role_id else None

        cat_label = f"`{cat.name}`" if isinstance(cat, discord.CategoryChannel) else "未設定"
        role_label = f"`{role.name}`" if role is not None else "未設定"

        view = SupportSettingsView(
            interaction.guild,
            cat_id if isinstance(cat, discord.CategoryChannel) else None,
            role_id if role is not None else None
        )
        await interaction.response.send_message(
            f"現在のお問い合わせ設定\n・カテゴリ：{cat_label}\n・運営チームロール：{role_label}\n\n変更する項目を選択してください：",
            view=view,
            ephemeral=True
        )

    @discord.ui.button(
        label="モデレーションログ先を設定",
        style=discord.ButtonStyle.danger,
        custom_id="master_set_mod_log_channel_btn",
        row=2
    )
    async def mod_log_channel_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("サーバー内でのみ利用できます。", ephemeral=True)
            return
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("このボタンは管理者のみ操作できます。", ephemeral=True)
            return

        current_ch_id = get_mod_log_channel_id(interaction.guild_id)
        current_ch = interaction.guild.get_channel(current_ch_id) if current_ch_id else None
        current_label = current_ch.mention if isinstance(current_ch, discord.TextChannel) else "未設定"

        view = ModLogChannelSelectView(
            interaction.guild,
            current_ch_id if isinstance(current_ch, discord.TextChannel) else None
        )
        await interaction.response.send_message(
            f"現在のモデレーションログ送信先：{current_label}\n変更先のチャンネルを選択してください：",
            view=view,
            ephemeral=True
        )


# ==========================================
# Bot本体クラス
# ==========================================
class LiveBot(commands.Bot):
    """永続View登録・コマンド同期・イベント連携・定期タスクを管理するBot。"""

    def __init__(self):
        intents = discord.Intents.default()
        intents.members = True
        super().__init__(command_prefix="!", intents=intents)
        self._commands_synced = False
        self._commands_sync_lock = asyncio.Lock()

    async def setup_hook(self):
        """DB初期化・永続View登録・定期タスク開始を行う。"""
        init_db()
        self.add_view(AdminPanelView())
        self.add_view(SupportPanelView())
        self.add_view(TicketCloseView())
        self.add_view(VerifyButtonView())
        self.add_view(WelcomePanelView())
        self.add_view(MasterAdminPanelView())
        self.add_view(RegionRolePanelView())
        self.check_unlock_task.start()

    async def _fetch_audit_entry(
        self,
        guild: discord.Guild,
        action: discord.AuditLogAction,
        target_id: int
    ) -> discord.AuditLogEntry | None:
        """直近の監査ログから対象ユーザーに対する操作エントリを取得する。"""
        try:
            async for entry in guild.audit_logs(limit=5, action=action):
                if entry.target and getattr(entry.target, "id", None) == target_id:
                    delta = datetime.datetime.now(datetime.timezone.utc) - entry.created_at
                    if delta.total_seconds() <= 15:
                        return entry
        except discord.Forbidden:
            pass
        except Exception as e:
            print(f"[監査ログ取得エラー] guild={guild.id} action={action}: {e}")
        return None

    async def on_member_update(self, before: discord.Member, after: discord.Member):
        """タイムアウト（コミュニケーション停止）を検知してログを送信する。"""
        if before.guild is None or after.guild is None:
            return

        now_utc = datetime.datetime.now(datetime.timezone.utc)
        was_timed_out = before.timed_out_until is not None and before.timed_out_until > now_utc
        is_timed_out = after.timed_out_until is not None and after.timed_out_until > now_utc

        if not is_timed_out or (was_timed_out and before.timed_out_until == after.timed_out_until):
            return

        entry = await self._fetch_audit_entry(after.guild, discord.AuditLogAction.member_update, after.id)
        moderator = entry.user if entry else None
        reason = entry.reason if entry else None

        until_jst = after.timed_out_until.astimezone(JST).strftime("%Y-%m-%d %H:%M:%S JST")
        await send_mod_log(
            self,
            after.guild,
            action_title="タイムアウト（コミュニケーション停止）",
            color=discord.Color.orange(),
            target_user=after,
            moderator=moderator,
            reason=reason,
            extra_fields=[("解除予定日時", until_jst, False)]
        )

    async def on_member_remove(self, member: discord.Member):
        """メンバー退出時に監査ログを確認し、キックであればログを送信する。"""
        if member.guild is None:
            return

        entry = await self._fetch_audit_entry(member.guild, discord.AuditLogAction.kick, member.id)
        if entry is not None:
            await send_mod_log(
                self,
                member.guild,
                action_title="メンバー キック",
                color=discord.Color.red(),
                target_user=member,
                moderator=entry.user,
                reason=entry.reason
            )

    async def on_member_ban(self, guild: discord.Guild, user: discord.User):
        """メンバーBANを検知してログを送信する。"""
        entry = await self._fetch_audit_entry(guild, discord.AuditLogAction.ban, user.id)
        moderator = entry.user if entry else None
        reason = entry.reason if entry else None

        await send_mod_log(
            self,
            guild,
            action_title="メンバー BAN",
            color=discord.Color.dark_red(),
            target_user=user,
            moderator=moderator,
            reason=reason
        )

    async def sync_target_guilds(self):
        """指定GUILD_IDまたはBot参加中のサーバーへスラッシュコマンドを同期する。"""
        async with self._commands_sync_lock:
            if GUILD_ID:
                guild = discord.Object(id=GUILD_ID)
                self.tree.copy_global_to(guild=guild)
                await self.tree.sync(guild=guild)
                print(f"[コマンド同期] 指定GUILD_ID ({GUILD_ID}) に同期しました。")
            else:
                count = 0
                for guild in self.guilds:
                    try:
                        self.tree.copy_global_to(guild=guild)
                        await self.tree.sync(guild=guild)
                        count += 1
                        print(f"[コマンド同期] {guild.name} ({guild.id}) に同期しました。")
                    except Exception as e:
                        print(f"[コマンド同期エラー] {guild.name} ({guild.id}): {e}")
                print(f"[コマンド同期完了] {count} サーバーに同期しました。")

            self._commands_synced = True

    async def on_ready(self):
        """起動完了時にコマンド同期を実行する。"""
        try:
            await self.sync_target_guilds()
        except Exception as e:
            print(f"[コマンド同期エラー] {e}")
        print(f"ログイン完了: {self.user} (ID: {self.user.id})")

    async def on_member_join(self, member: discord.Member):
        """新規メンバー参加時にウェルカムメッセージを送信する。"""
        await dispatch_welcome_message(self, member)

    @tasks.loop(minutes=1)
    async def check_unlock_task(self):
        """開演時刻を過ぎたロック中フォーラム投稿を自動解除する。"""
        await process_scheduled_unlocks(self)


bot = LiveBot()


@bot.tree.command(name="admin", description="各種設定をまとめて行える管理者向け統合パネルを設置します")
@app_commands.default_permissions(administrator=True)
async def admin_panel(interaction: discord.Interaction):
    """ウェルカム・認証ロール・ライブ感想フォーラム・お問い合わせ・モデレーションログ設定を統合したパネルを設置する。"""
    if interaction.guild is None or interaction.channel is None:
        await interaction.response.send_message("サーバー内のチャンネルで実行してください。", ephemeral=True)
        return

    welcome_ch_id = get_welcome_channel_id(interaction.guild_id)
    welcome_ch = interaction.guild.get_channel(welcome_ch_id) if welcome_ch_id else None
    welcome_label = welcome_ch.mention if isinstance(welcome_ch, discord.TextChannel) else "未設定"

    verify_role_id = get_verify_role_id(interaction.guild_id)
    verify_role = interaction.guild.get_role(verify_role_id) if verify_role_id else None
    verify_label = verify_role.mention if verify_role else "未設定"

    forum_id = get_target_forum_id(interaction.guild_id)
    forum_ch = interaction.guild.get_channel(forum_id) if forum_id else None
    forum_label = f"`{forum_ch.name}`" if isinstance(forum_ch, discord.ForumChannel) else "未設定"

    cat_id, support_role_id = get_support_settings(interaction.guild_id)
    cat_ch = interaction.guild.get_channel(cat_id) if cat_id else None
    support_role = interaction.guild.get_role(support_role_id) if support_role_id else None
    cat_label = f"`{cat_ch.name}`" if isinstance(cat_ch, discord.CategoryChannel) else "未設定"
    support_role_label = f"`{support_role.name}`" if support_role is not None else "未設定"

    mod_log_ch_id = get_mod_log_channel_id(interaction.guild_id)
    mod_log_ch = interaction.guild.get_channel(mod_log_ch_id) if mod_log_ch_id else None
    mod_log_label = mod_log_ch.mention if isinstance(mod_log_ch, discord.TextChannel) else "未設定"

    region_status_lines = []
    for area in REGION_AREAS:
        resolved = resolve_region_role(interaction.guild, area)
        region_status_lines.append(f"・{area}：{resolved.mention if resolved else '未設定'}")
    region_label = "\n".join(region_status_lines)

    embed = discord.Embed(
        title="管理者向け 統合設定パネル",
        description="Botの各種設定をボタンからまとめて変更できます。",
        color=discord.Color.blurple()
    )
    embed.add_field(name="ウェルカム送信先", value=welcome_label, inline=True)
    embed.add_field(name="認証ロール", value=verify_label, inline=True)
    embed.add_field(name="ライブ感想フォーラム", value=forum_label, inline=True)
    embed.add_field(name="お問い合わせカテゴリ", value=cat_label, inline=True)
    embed.add_field(name="運営チームロール", value=support_role_label, inline=True)
    embed.add_field(name="モデレーションログ先", value=mod_log_label, inline=True)
    embed.add_field(name="地域ロール（5エリア）", value=region_label, inline=False)

    await interaction.channel.send(embed=embed, view=MasterAdminPanelView())
    await interaction.response.send_message("管理者向け統合設定パネルを設置しました。", ephemeral=True)


@bot.tree.command(name="region", description="地域ロールをボタンで付与・解除できるパネルを設置します")
@app_commands.default_permissions(administrator=True)
async def region_panel(interaction: discord.Interaction):
    """那須・日光・県央・県東・県南エリアの地域ロールボタンパネルを設置する。"""
    if interaction.guild is None or interaction.channel is None:
        await interaction.response.send_message("サーバー内のチャンネルで実行してください。", ephemeral=True)
        return

    status_lines = []
    for area in REGION_AREAS:
        role = resolve_region_role(interaction.guild, area)
        status_lines.append(f"・**{area}**：{role.mention if role else '未設定'}")

    embed = discord.Embed(
        title="地域ロール 選択パネル",
        description=(
            "下のボタンを押すと、該当する地域ロールの付与・解除を切り替えられます。\n"
            "複数選択や解除もボタンからいつでも行えます。\n\n"
            + "\n".join(status_lines)
        ),
        color=discord.Color.blurple()
    )
    await interaction.channel.send(embed=embed, view=RegionRolePanelView())
    await interaction.response.send_message("地域ロール選択パネルを設置しました。", ephemeral=True)


@bot.tree.command(name="welcome", description="ウェルカムメッセージの送信先を設定するパネルを設置します")
@app_commands.default_permissions(administrator=True)
async def join_message(interaction: discord.Interaction):
    """ウェルカムメッセージ設定パネルを設置する。"""
    if interaction.guild is None or interaction.channel is None:
        await interaction.response.send_message("サーバー内のチャンネルで実行してください。", ephemeral=True)
        return

    current_ch_id = get_welcome_channel_id(interaction.guild_id)
    current_ch = interaction.guild.get_channel(current_ch_id) if current_ch_id else None
    current_label = current_ch.mention if isinstance(current_ch, discord.TextChannel) else "未設定"

    embed = discord.Embed(
        title="ウェルカムメッセージ 設定パネル",
        description=(
            "新規メンバーがサーバーに参加したときに送信するウェルカムメッセージの送信先チャンネルを設定できます。\n"
            f"現在の送信先：{current_label}"
        ),
        color=discord.Color.teal()
    )
    await interaction.channel.send(embed=embed, view=WelcomePanelView())
    await interaction.response.send_message("ウェルカムメッセージ設定パネルを設置しました。", ephemeral=True)


@bot.tree.command(name="rules", description="ルールを表示し、「認証する」ボタンで認証ロールを付与するメッセージを設置します")
@app_commands.default_permissions(administrator=True)
async def rule_panel(interaction: discord.Interaction):
    """カード形式のルールEmbedと永続「認証する」ボタンを設置し、認証ロール選択UIを返す。"""
    if interaction.guild is None or interaction.channel is None:
        await interaction.response.send_message("サーバー内のチャンネルで実行してください。", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)

    verify_role_id = get_verify_role_id(interaction.guild_id)
    verify_role = interaction.guild.get_role(verify_role_id) if verify_role_id else None
    role_text = verify_role.mention if verify_role else "未設定（下のセレクトメニューから選択してください）"

    rule_embeds = build_rule_embeds()
    await interaction.channel.send(embeds=rule_embeds, view=VerifyButtonView())

    view = VerifyRoleSelectView(interaction.guild, verify_role_id)
    await interaction.followup.send(
        f"カード形式のルールと「認証する」ボタンを設置しました。\n"
        f"現在の認証ロール：{role_text}\n変更する場合は下から選択してください：",
        view=view,
        ephemeral=True
    )


@bot.tree.command(name="live", description="ライブ感想投稿の作成・削除を行うダッシュボードを設置します")
@app_commands.default_permissions(administrator=True)
async def live_dashboard(interaction: discord.Interaction):
    """ライブ感想投稿の管理パネルを設置する。"""
    if interaction.guild is None or interaction.channel is None:
        await interaction.response.send_message("サーバー内のチャンネルで実行してください。", ephemeral=True)
        return

    embed = discord.Embed(
        title="ライブ感想投稿 管理パネル",
        description=(
            "1. **作成先フォーラムを設定** から投稿を作るフォーラムチャンネルを選びます。\n"
            "2. **【現地ライブ感想】チャンネルを作成する** からライブ情報を入力すると、選択したフォーラム内に投稿が作成されます。\n"
            "3. **投稿を削除** から作成した投稿を削除できます。\n"
            "開演時間までは投稿がロックされ、時間になると自動でオープンします。"
        ),
        color=discord.Color.blue()
    )
    await interaction.channel.send(embed=embed, view=AdminPanelView())
    await interaction.response.send_message("パネルを設置しました。", ephemeral=True)


@bot.tree.command(name="add-dashbord", description="旧コマンド互換: ライブ感想投稿ダッシュボードを設置します")
@app_commands.default_permissions(administrator=True)
async def legacy_add_dashbord(interaction: discord.Interaction):
    """移行中のDiscordクライアント向けに旧コマンド名を一時的に互換する。"""
    await live_dashboard(interaction)


@bot.tree.command(name="dashboard", description="旧コマンド互換: ライブ感想投稿ダッシュボードを設置します")
@app_commands.default_permissions(administrator=True)
async def legacy_dashboard(interaction: discord.Interaction):
    """移行中のDiscordクライアント向けに旧コマンド名を一時的に互換する。"""
    await live_dashboard(interaction)


@bot.tree.command(name="support", description="お問い合わせパネルを設置します")
@app_commands.default_permissions(administrator=True)
async def support_panel(interaction: discord.Interaction):
    """お問い合わせパネルを設置する。"""
    if interaction.guild is None or interaction.channel is None:
        await interaction.response.send_message("サーバー内のチャンネルで実行してください。", ephemeral=True)
        return

    embed = discord.Embed(
        title="お問い合わせパネル",
        description=(
            "下の「**お問い合わせをする**」ボタンから内容と詳細を入力すると、専用のチケットチャンネルが作成されます。\n"
            "作成したチャンネルは、ご本人と運営チームのみ閲覧できます。"
        ),
        color=discord.Color.green()
    )
    await interaction.channel.send(embed=embed, view=SupportPanelView())
    await interaction.response.send_message("お問い合わせパネルを設置しました。", ephemeral=True)


if __name__ == "__main__":
    try:
        bot.run(TOKEN)
    except Exception as e:
        print(f"[Bot起動エラー] {e}")