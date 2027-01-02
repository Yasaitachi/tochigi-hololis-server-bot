import os
import datetime
import asyncio
import json

import discord
from discord import app_commands
from discord.ext import tasks, commands
from dotenv import load_dotenv

from features.db import (
    JST,
    REGION_AREAS,
    init_db,
    record_bot_status,
    get_bot_status_history,
    get_target_forum_id,
    get_support_settings,
    get_verify_role_id,
    get_verify_channel_id,
    set_verify_channel_id,
    get_welcome_channel_id,
    get_mod_log_channel_id,
    get_first_verify_settings,
    get_member_stats_channel_ids,
    set_member_stats_channel_ids,
    get_first_verify_channel_user_id,
    get_first_verify_answer,
    set_first_verify_answer,
    get_first_verify_question,
    get_open_first_verify_channels,
    mark_first_verify_channel_closed,
)
from features.welcome_verify import (
    build_rule_embeds,
    dispatch_welcome_message,
    WelcomeChannelSelectView,
    WelcomePanelView,
)
from features.second_verify import (
    VerifyRoleSelectView,
    VerifyButtonView,
)
from features.live_forum import (
    ForumSelectView,
    AdminPanelView,
    process_scheduled_unlocks,
)
from features.simultaneous_watch import (
    SimultaneousWatchPanelView,
    process_simultaneous_watch_updates,
)
from features.support import (
    can_configure_support,
    SupportSettingsView,
    SupportPanelView,
    TicketCloseView,
)
from features.region_role import (
    RegionRolePanelView,
    RegionRoleSettingsView,
    resolve_region_role,
)
from features.mod_log import (
    ModLogChannelSelectView,
    send_mod_log,
    send_bot_update_log,
)
from features.first_verify import (
    FirstVerifyStartView,
    FirstVerifyDecisionView,
    FirstVerifySettingsView,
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
        label="ウェルカム設定",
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
        await interaction.response.defer(ephemeral=True)

        current_ch_id = get_welcome_channel_id(interaction.guild_id)
        current_ch = interaction.guild.get_channel(current_ch_id) if current_ch_id else None
        current_label = current_ch.mention if isinstance(current_ch, discord.TextChannel) else "未設定"

        view = WelcomeChannelSelectView(
            interaction.guild,
            current_ch_id if isinstance(current_ch, discord.TextChannel) else None
        )
        await interaction.followup.send(
            f"現在のウェルカム送信先：{current_label}\n変更先のチャンネルを選択してください：",
            view=view,
            ephemeral=True
        )

    @discord.ui.button(
        label="第二認証ロール",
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
        await interaction.response.defer(ephemeral=True)

        current_role_id = get_verify_role_id(interaction.guild_id)
        current_role = interaction.guild.get_role(current_role_id) if current_role_id else None
        role_label = current_role.mention if current_role else "未設定"

        view = VerifyRoleSelectView(interaction.guild, current_role_id)
        await interaction.followup.send(
            f"現在の認証ロール：{role_label}\n変更するロールを選択してください：",
            view=view,
            ephemeral=True
        )

    @discord.ui.button(
        label="ライブ感想設定",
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
        await interaction.response.defer(ephemeral=True)

        current_forum_id = get_target_forum_id(interaction.guild_id)
        current_forum = interaction.guild.get_channel(current_forum_id) if current_forum_id else None
        current_label = f"`{current_forum.name}`" if isinstance(current_forum, discord.ForumChannel) else "未設定"

        view = ForumSelectView(
            interaction.guild,
            current_forum_id if isinstance(current_forum, discord.ForumChannel) else None
        )
        await interaction.followup.send(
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
        await interaction.response.defer(ephemeral=True)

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
        await interaction.followup.send(
            f"現在のお問い合わせ設定\n・カテゴリ：{cat_label}\n・運営チームロール：{role_label}\n\n変更する項目を選択してください：",
            view=view,
            ephemeral=True
        )

    @discord.ui.button(
        label="モデレーションログ",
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
        await interaction.response.defer(ephemeral=True)

        current_ch_id = get_mod_log_channel_id(interaction.guild_id)
        current_ch = interaction.guild.get_channel(current_ch_id) if current_ch_id else None
        current_label = current_ch.mention if isinstance(current_ch, discord.TextChannel) else "未設定"

        view = ModLogChannelSelectView(
            interaction.guild,
            current_ch_id if isinstance(current_ch, discord.TextChannel) else None
        )
        await interaction.followup.send(
            f"現在のモデレーションログ送信先：{current_label}\n変更先のチャンネルを選択してください：",
            view=view,
            ephemeral=True
        )

    @discord.ui.button(
        label="地域ロール",
        style=discord.ButtonStyle.primary,
        custom_id="master_set_region_roles_btn",
        row=2
    )
    async def region_roles_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("サーバー内でのみ利用できます。", ephemeral=True)
            return
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("このボタンは管理者のみ操作できます。", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        await interaction.followup.send(
            "設定する地域を選択してください：",
            view=RegionRoleSettingsView(interaction.guild),
            ephemeral=True
        )

    @discord.ui.button(
        label="第一認証設定",
        style=discord.ButtonStyle.danger,
        custom_id="master_set_first_verify_btn",
        row=3
    )
    async def first_verify_settings_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("サーバー内でのみ利用できます。", ephemeral=True)
            return
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("このボタンは管理者のみ操作できます。", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        await interaction.followup.send(
            "第一認証のカテゴリ・付与ロール・確認ロールを設定してください：",
            view=FirstVerifySettingsView(interaction.guild),
            ephemeral=True
        )

    @discord.ui.button(
        label="人数表示チャンネルを削除",
        style=discord.ButtonStyle.danger,
        custom_id="master_delete_member_stats_btn",
        row=3
    )
    async def delete_member_stats_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("サーバー内でのみ利用できます。", ephemeral=True)
            return
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("このボタンは管理者のみ操作できます。", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        channel_ids = get_member_stats_channel_ids(interaction.guild.id)
        deleted = 0
        for channel_id in channel_ids:
            if channel_id is None:
                continue
            channel = interaction.guild.get_channel(channel_id)
            if isinstance(channel, discord.VoiceChannel):
                try:
                    await channel.delete(reason="運営パネルから人数表示チャンネルを削除")
                    deleted += 1
                except discord.Forbidden:
                    await interaction.followup.send(
                        "人数表示チャンネルを削除する権限がありません。",
                        ephemeral=True
                    )
                    return
                except discord.NotFound:
                    pass

        set_member_stats_channel_ids(interaction.guild.id, None, None, None)
        await interaction.followup.send(
            f"人数表示チャンネルを {deleted}件削除しました。",
            ephemeral=True
        )

    @discord.ui.button(
        label="設定状況を確認",
        style=discord.ButtonStyle.secondary,
        custom_id="master_check_setup_status_btn",
        row=4
    )
    async def setup_status_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("サーバー内でのみ利用できます。", ephemeral=True)
            return
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("このボタンは管理者のみ操作できます。", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)

        welcome_id = get_welcome_channel_id(interaction.guild_id)
        verify_role_id = get_verify_role_id(interaction.guild_id)
        forum_id = get_target_forum_id(interaction.guild_id)
        cat_id, support_role_id = get_support_settings(interaction.guild_id)
        mod_log_id = get_mod_log_channel_id(interaction.guild_id)
        first_cat_id, first_role_id, first_staff_role_id = get_first_verify_settings(interaction.guild_id)
        second_channel_id = get_verify_channel_id(interaction.guild_id)
        second_channel = interaction.guild.get_channel(second_channel_id) if second_channel_id else None

        question_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "first_verify_questions.json")
        question_file_ok = False
        try:
            with open(question_file, "r", encoding="utf-8") as file:
                question_data = json.load(file)
            question_file_ok = isinstance(question_data, list) and len(question_data) > 0
        except (OSError, json.JSONDecodeError):
            question_file_ok = False

        region_roles_ready = all(
            resolve_region_role(interaction.guild, area) is not None
            for area in REGION_AREAS
        )

        checks = [
            ("ウェルカム送信先", interaction.guild.get_channel(welcome_id) if welcome_id else None),
            ("第二認証ロール", interaction.guild.get_role(verify_role_id) if verify_role_id else None),
            ("第二認証専用チャンネル", second_channel if isinstance(second_channel, discord.TextChannel) else None),
            ("ライブ感想フォーラム", interaction.guild.get_channel(forum_id) if forum_id else None),
            ("お問い合わせカテゴリ", interaction.guild.get_channel(cat_id) if cat_id else None),
            ("お問い合わせ運営ロール", interaction.guild.get_role(support_role_id) if support_role_id else None),
            ("モデレーションログ先", interaction.guild.get_channel(mod_log_id) if mod_log_id else None),
            ("地域ロール（5エリア）", True if region_roles_ready else None),
            ("第一認証カテゴリ", interaction.guild.get_channel(first_cat_id) if first_cat_id else None),
            ("第一認証付与ロール", interaction.guild.get_role(first_role_id) if first_role_id else None),
            ("第一認証確認ロール", interaction.guild.get_role(first_staff_role_id) if first_staff_role_id else None),
            ("第一認証質問ファイル", True if question_file_ok else None),
        ]

        missing = [name for name, value in checks if value is None]
        lines = [
            f"{'✅' if value is not None else '⚠️'} {name}"
            for name, value in checks
        ]
        description = "\n".join(lines)
        if missing:
            description += "\n\n未設定: " + "、".join(missing)

        embed = discord.Embed(
            title="運営設定状況",
            description=description,
            color=discord.Color.green() if not missing else discord.Color.orange()
        )
        await interaction.followup.send(embed=embed, ephemeral=True)



# ==========================================
# Bot本体クラス
# ==========================================
class LiveBot(commands.Bot):
    """永続View登録・コマンド同期・イベント連携・定期タスクを管理するBot。"""

    def __init__(self):
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True
        super().__init__(command_prefix="!", intents=intents)
        self._commands_synced = False
        self._commands_sync_lock = asyncio.Lock()
        self._bot_update_logged = False
        self._started_at = datetime.datetime.now(datetime.timezone.utc)
        self._status_messages: dict[int, int] = {}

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
        self.add_view(FirstVerifyStartView())
        self.add_view(FirstVerifyDecisionView())
        self.add_view(AdminPagerView())
        self.add_view(SimultaneousWatchPanelView())
        self.check_unlock_task.start()
        self.check_simultaneous_watch_task.start()
        self.close_expired_first_verify_task.start()
        self.update_member_stats_task.start()
        self.update_bot_status_task.start()

    def _format_uptime(self) -> str:
        """BOTの起動からの経過時間を表示用文字列で返す。"""
        elapsed = datetime.datetime.now(datetime.timezone.utc) - self._started_at
        total_seconds = max(0, int(elapsed.total_seconds()))
        days, remainder = divmod(total_seconds, 86400)
        hours, remainder = divmod(remainder, 3600)
        minutes, seconds = divmod(remainder, 60)
        if days:
            return f"{days}日 {hours}時間 {minutes}分"
        if hours:
            return f"{hours}時間 {minutes}分 {seconds}秒"
        return f"{minutes}分 {seconds}秒"

    def build_bot_status_embed(self) -> discord.Embed:
        """BOT接続状態を表示するEmbedを作成する。"""
        latency_ms = max(0, round(self.latency * 1000))
        connected = self.is_ready() and self.ws is not None
        bot_is_up = True

        history = get_bot_status_history(90)
        history_by_date = {row[0]: row for row in history}
        today = datetime.datetime.now(JST).date()

        bot_segments = []
        discord_segments = []
        ping_samples = []
        for offset in range(89, -1, -1):
            date = today - datetime.timedelta(days=offset)
            date_text = date.strftime("%Y-%m-%d")
            row = history_by_date.get(date_text)
            if row is None:
                bot_segments.append("░")
                discord_segments.append("░")
                continue

            bot_up, bot_down = row[1], row[2]
            discord_up, discord_down = row[3], row[4]
            ping_total, ping_sample_count = row[5], row[6]

            bot_total = bot_up + bot_down
            discord_total = discord_up + discord_down
            bot_ratio = (bot_up / bot_total * 100) if bot_total else 100
            discord_ratio = (discord_up / discord_total * 100) if discord_total else 100
            if ping_sample_count:
                ping_samples.append(ping_total / ping_sample_count)

            bot_segments.append("▮" if bot_ratio >= 99.5 else ("▰" if bot_ratio >= 95 else "■"))
            if discord_ratio < 95:
                discord_segments.append("■")
            elif discord_ratio < 99.5:
                discord_segments.append("▰")
            else:
                average_ping = ping_total / ping_sample_count if ping_sample_count else latency_ms
                discord_segments.append("▮" if average_ping <= 250 else "▰")

        bot_up = sum(row[1] for row in history)
        bot_down = sum(row[2] for row in history)
        bot_total = bot_up + bot_down
        bot_ratio = bot_up / bot_total * 100 if bot_total else 100.0

        discord_up = sum(row[3] for row in history)
        discord_down = sum(row[4] for row in history)
        discord_total = discord_up + discord_down
        discord_ratio = discord_up / discord_total * 100 if discord_total else 100.0

        average_ping = round(sum(ping_samples) / len(ping_samples)) if ping_samples else latency_ms
        bot_status = "正常" if bot_ratio >= 99.5 else "不安定"
        discord_status = "正常" if discord_ratio >= 99.5 and connected else "切断中"

        embed = discord.Embed(
            title=f"Botステータス",
            color=discord.Color.green() if bot_status == "正常" and discord_status == "正常" else discord.Color.orange()
        )
        embed.add_field(
            name=f"Botの実行  {bot_ratio:.2f}%",
            value=(
                f"`{''.join(bot_segments)}`\n"
                f"`稼働時間: {self._format_uptime()}　{'正常' if bot_status == '正常' else '不安定'}`"
            ),
            inline=False
        )
        embed.add_field(
            name=f"Discordとの接続  {discord_ratio:.2f}%",
            value=(
                f"`応答 {latency_ms}ms（平均 {average_ping}ms）　"
                f"{'正常' if discord_status == '正常' else '切断中'}`\n"
                f"`{''.join(discord_segments)}`"
            ),
            inline=False
        )
        embed.add_field(
            name="期間",
            value="90日前　　　　　　　　　　　今日",
            inline=False
        )
        updated_at = datetime.datetime.now(JST).strftime("%Y/%m/%d %H:%M:%S JST")
        embed.set_footer(text=f"最終更新: {updated_at} ｜ 10秒ごとに更新")
        return embed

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
            if self._commands_synced:
                return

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

        if not self._bot_update_logged:
            self._bot_update_logged = True
            for guild in self.guilds:
                try:
                    await send_bot_update_log(self, guild)
                except Exception as error:
                    print(f"[BOT更新ログ送信エラー] guild={guild.id}: {error}")
        print(f"ログイン完了: {self.user} (ID: {self.user.id})")

    async def on_message(self, message: discord.Message):
        """第一認証専用チャンネルへの通常メッセージを回答として保存する。"""
        if message.author.bot or message.guild is None:
            return

        applicant_id = get_first_verify_channel_user_id(message.channel.id)
        if applicant_id != message.author.id:
            return
        if get_first_verify_answer(message.channel.id):
            await message.reply(
                "回答はすでに送信済みです。運営チームの判定をお待ちください。",
                mention_author=True
            )
            return

        answer_text = message.content.strip()
        if not answer_text:
            await message.reply(
                "テキストで回答してください。",
                mention_author=True
            )
            return

        set_first_verify_answer(message.channel.id, answer_text)
        question = get_first_verify_question(message.channel.id) or "質問ファイルを確認できませんでした"
        await message.channel.send(
            embed=discord.Embed(
                title="第一認証回答",
                description=(
                    f"{message.author.mention} の回答：**{answer_text}**\n"
                    f"質問：{question}\n"
                    "運営チームが内容を確認してください。"
                ),
                color=discord.Color.orange()
            ),
            view=FirstVerifyDecisionView()
        )

    async def on_resumed(self):
        """再接続時はコマンド同期を繰り返さずレート制限を回避する。"""
        return

    async def on_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError
    ):
        """期限切れインタラクションを通常の操作ログと同じノイズから除外する。"""
        original = getattr(error, "original", error)
        if isinstance(original, discord.NotFound) and getattr(original, "code", None) == 10062:
            print(
                f"[インタラクション期限切れ] "
                f"guild={interaction.guild_id} user={interaction.user.id}"
            )
            return
        print(
            f"[スラッシュコマンドエラー] "
            f"guild={interaction.guild_id} user={interaction.user.id}: {error}"
        )

    async def on_member_join(self, member: discord.Member):
        """新規メンバー参加時にウェルカムメッセージを送信する。"""
        await dispatch_welcome_message(self, member)

    async def _update_member_stats(self, guild: discord.Guild):
        """BOTを除く人数を表示ボイスチャンネル名へ反映する。"""
        total_channel_id, staff_channel_id, verify_channel_id = get_member_stats_channel_ids(guild.id)
        if not any((total_channel_id, staff_channel_id, verify_channel_id)):
            return

        members = [member for member in guild.members if not member.bot]
        total_count = len(members)
        _, staff_role_id = get_support_settings(guild.id)
        verify_role_id = get_verify_role_id(guild.id)
        staff_role = guild.get_role(staff_role_id) if staff_role_id else None
        verify_role = guild.get_role(verify_role_id) if verify_role_id else None

        staff_count = sum(
            1 for member in members
            if staff_role is not None and staff_role in member.roles
        )
        verify_count = sum(
            1 for member in members
            if verify_role is not None and verify_role in member.roles
        )

        stats = (
            (total_channel_id, f"メンバー数: {total_count}人"),
            (staff_channel_id, f"運営チーム: {staff_count}人"),
            (verify_channel_id, f"認証済み: {verify_count}人"),
        )
        for channel_id, name in stats:
            if channel_id is None:
                continue
            channel = guild.get_channel(channel_id)
            if isinstance(channel, discord.VoiceChannel) and channel.name != name:
                try:
                    await channel.edit(name=name, reason="人数表示の定期更新")
                except discord.Forbidden:
                    print(f"[人数表示更新エラー] 権限不足: guild={guild.id} channel={channel.id}")
                except discord.HTTPException as e:
                    print(f"[人数表示更新エラー] guild={guild.id} channel={channel.id}: {e}")

    @tasks.loop(minutes=1)
    async def update_member_stats_task(self):
        """全サーバーの人数表示ボイスチャンネルを1分ごと更新する。"""
        for guild in self.guilds:
            await self._update_member_stats(guild)

    @tasks.loop(seconds=10)
    async def update_bot_status_task(self):
        """/botstatusで表示したカードを10秒ごとに更新する。"""
        connected = self.is_ready() and self.ws is not None
        ping_ms = max(0, round(self.latency * 1000))
        record_bot_status(True, connected, ping_ms)
        embed = self.build_bot_status_embed()
        for message_id, channel_id in list(self._status_messages.items()):
            channel = self.get_channel(channel_id)
            if not isinstance(channel, (discord.TextChannel, discord.Thread)):
                self._status_messages.pop(message_id, None)
                continue
            try:
                message = await channel.fetch_message(message_id)
                await message.edit(embed=embed)
            except (discord.NotFound, discord.Forbidden):
                self._status_messages.pop(message_id, None)
            except discord.HTTPException as error:
                print(f"[BOTステータス更新エラー] channel={channel_id}: {error}")

    @tasks.loop(minutes=1)
    async def check_unlock_task(self):
        """開演時刻を過ぎたロック中フォーラム投稿を自動解除する。"""
        await process_scheduled_unlocks(self)

    @tasks.loop(minutes=1)
    async def check_simultaneous_watch_task(self):
        """同時視聴のカテゴリ名変更とチャット解禁を1分ごと処理する。"""
        await process_simultaneous_watch_updates(self)

    @tasks.loop(minutes=1)
    async def close_expired_first_verify_task(self):
        """開始から1時間経過した未審査の第一認証チャンネルを自動削除する。"""
        now = datetime.datetime.now(JST)
        for channel_id, guild_id, user_id, created_at, answer_text in get_open_first_verify_channels():
            try:
                created = datetime.datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S")
                created = created.replace(tzinfo=JST)
            except (TypeError, ValueError):
                continue

            if now < created + datetime.timedelta(hours=1):
                continue
            if answer_text is not None and answer_text.strip():
                continue

            guild = self.get_guild(guild_id)
            if guild is not None:
                member = guild.get_member(user_id)
                if member is not None:
                    try:
                        await member.send(
                            "第一認証の有効期限（1時間）が経過したため、認証チャンネルを閉じました。\n"
                            "必要な場合は第一認証を開始し直してください。"
                        )
                    except discord.Forbidden:
                        pass

            channel = guild.get_channel(channel_id) if guild is not None else None
            if isinstance(channel, discord.TextChannel):
                try:
                    await channel.delete(reason="第一認証の有効期限（1時間）経過")
                except (discord.Forbidden, discord.NotFound):
                    pass
            mark_first_verify_channel_closed(channel_id)


bot = LiveBot()


class AdminPagerView(discord.ui.View):
    """管理者向け設定パネルを左右矢印で切り替える永続View。"""

    CATEGORIES = (
        ("welcome", "ウェルカム"),
        ("second", "第二認証"),
        ("first", "第一認証"),
        ("live", "現地ライブ"),
        ("watch", "同時視聴"),
        ("support", "お問い合わせ"),
        ("modlog", "モデレーションログ"),
        ("region", "地域ロール"),
        ("stats", "人数表示"),
        ("status", "設定状況"),
    )

    def __init__(self, page: int = 0):
        super().__init__(timeout=None)
        self.page = max(0, min(page, len(self.CATEGORIES) - 1))

    def _require_admin(self, interaction: discord.Interaction) -> bool:
        return (
            interaction.guild is not None
            and isinstance(interaction.user, discord.Member)
            and interaction.user.guild_permissions.administrator
        )

    def _build_embed(self, guild: discord.Guild) -> discord.Embed:
        key, label = self.CATEGORIES[self.page]
        embed = discord.Embed(
            title=f"{label}",
            description=f"{self.page + 1} / {len(self.CATEGORIES)}",
            color=discord.Color.blurple()
        )

        if key == "welcome":
            channel_id = get_welcome_channel_id(guild.id)
            channel = guild.get_channel(channel_id) if channel_id else None
            value = channel.mention if isinstance(channel, discord.TextChannel) else "未設定"
        elif key == "second":
            role_id = get_verify_role_id(guild.id)
            role = guild.get_role(role_id) if role_id else None
            value = role.mention if role else "未設定"
        elif key == "first":
            cat_id, role_id, staff_role_id = get_first_verify_settings(guild.id)
            cat = guild.get_channel(cat_id) if cat_id else None
            role = guild.get_role(role_id) if role_id else None
            staff = guild.get_role(staff_role_id) if staff_role_id else None
            value = (
                f"カテゴリ: {cat.name if isinstance(cat, discord.CategoryChannel) else '未設定'}\n"
                f"付与ロール: {role.mention if role else '未設定'}\n"
                f"確認ロール: {staff.mention if staff else '未設定'}"
            )
        elif key == "live":
            forum_id = get_target_forum_id(guild.id)
            forum = guild.get_channel(forum_id) if forum_id else None
            value = forum.mention if isinstance(forum, discord.ForumChannel) else "未設定"
        elif key == "watch":
            value = "「編集」から作成先・アーカイブ先カテゴリと予約管理を開きます。"
        elif key == "support":
            cat_id, role_id = get_support_settings(guild.id)
            cat = guild.get_channel(cat_id) if cat_id else None
            role = guild.get_role(role_id) if role_id else None
            value = (
                f"カテゴリ: {cat.name if isinstance(cat, discord.CategoryChannel) else '未設定'}\n"
                f"運営ロール: {role.mention if role else '未設定'}"
            )
        elif key == "modlog":
            channel_id = get_mod_log_channel_id(guild.id)
            channel = guild.get_channel(channel_id) if channel_id else None
            value = channel.mention if isinstance(channel, discord.TextChannel) else "未設定"
        elif key == "region":
            lines = []
            for area in REGION_AREAS:
                role = resolve_region_role(guild, area)
                lines.append(f"{area}: {role.mention if role else '未設定'}")
            value = "\n".join(lines)
        elif key == "stats":
            channel_ids = get_member_stats_channel_ids(guild.id)
            names = ("合計人数", "運営人数", "認証済み人数")
            lines = []
            for name, channel_id in zip(names, channel_ids):
                channel = guild.get_channel(channel_id) if channel_id else None
                lines.append(f"{name}: {channel.mention if isinstance(channel, discord.VoiceChannel) else '未設定'}")
            value = "\n".join(lines)
        else:
            welcome_id = get_welcome_channel_id(guild.id)
            second_role_id = get_verify_role_id(guild.id)
            forum_id = get_target_forum_id(guild.id)
            cat_id, support_role_id = get_support_settings(guild.id)
            modlog_id = get_mod_log_channel_id(guild.id)
            first_cat_id, first_role_id, first_staff_role_id = get_first_verify_settings(guild.id)
            checks = [
                ("ウェルカム", guild.get_channel(welcome_id) if welcome_id else None),
                ("第二認証ロール", guild.get_role(second_role_id) if second_role_id else None),
                ("現地ライブ", guild.get_channel(forum_id) if forum_id else None),
                ("お問い合わせ", guild.get_channel(cat_id) if cat_id else None),
                ("お問い合わせ運営", guild.get_role(support_role_id) if support_role_id else None),
                ("モデレーションログ", guild.get_channel(modlog_id) if modlog_id else None),
                ("第一認証カテゴリ", guild.get_channel(first_cat_id) if first_cat_id else None),
                ("第一認証ロール", guild.get_role(first_role_id) if first_role_id else None),
                ("第一認証確認ロール", guild.get_role(first_staff_role_id) if first_staff_role_id else None),
            ]
            value = "\n".join(
                f"{'✅' if result is not None else '⚠️'} {name}"
                for name, result in checks
            )

        embed.add_field(name="現在の設定", value=value, inline=False)
        embed.set_footer(text="← / →: カテゴリ切り替え　編集: 設定を変更")
        return embed

    async def _refresh(self, interaction: discord.Interaction):
        if interaction.guild is None:
            return
        await interaction.response.edit_message(
            embed=self._build_embed(interaction.guild),
            view=self
        )

    @discord.ui.button(label="←", style=discord.ButtonStyle.secondary, custom_id="admin_pager_prev", row=0)
    async def previous_page(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._require_admin(interaction):
            await interaction.response.send_message("このボタンは管理者のみ操作できます。", ephemeral=True)
            return
        self.page = (self.page - 1) % len(self.CATEGORIES)
        await self._refresh(interaction)

    @discord.ui.button(label="編集", style=discord.ButtonStyle.primary, custom_id="admin_pager_edit", row=0)
    async def edit_page(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._require_admin(interaction):
            await interaction.response.send_message("このボタンは管理者のみ操作できます。", ephemeral=True)
            return

        guild = interaction.guild
        key = self.CATEGORIES[self.page][0]

        if key == "welcome":
            current_id = get_welcome_channel_id(guild.id)
            current = guild.get_channel(current_id) if current_id else None
            await interaction.response.send_message(
                "ウェルカム送信先を選択してください。",
                view=WelcomeChannelSelectView(guild, current_id if isinstance(current, discord.TextChannel) else None),
                ephemeral=True
            )
        elif key == "second":
            role_id = get_verify_role_id(guild.id)
            await interaction.response.send_message(
                "第二認証ロールを選択してください。",
                view=VerifyRoleSelectView(guild, role_id),
                ephemeral=True
            )
        elif key == "first":
            await interaction.response.send_message(
                "第一認証の設定を選択してください。",
                view=FirstVerifySettingsView(guild),
                ephemeral=True
            )
        elif key == "live":
            forum_id = get_target_forum_id(guild.id)
            forum = guild.get_channel(forum_id) if forum_id else None
            await interaction.response.send_message(
                "現地ライブ感想フォーラムを選択してください。",
                view=ForumSelectView(guild, forum_id if isinstance(forum, discord.ForumChannel) else None),
                ephemeral=True
            )
        elif key == "watch":
            await interaction.response.send_message(
                "同時視聴の管理パネルを開きます。",
                view=SimultaneousWatchPanelView(),
                ephemeral=True
            )
        elif key == "support":
            cat_id, role_id = get_support_settings(guild.id)
            cat = guild.get_channel(cat_id) if cat_id else None
            role = guild.get_role(role_id) if role_id else None
            await interaction.response.send_message(
                f"お問い合わせ設定\n・カテゴリ：{cat.name if isinstance(cat, discord.CategoryChannel) else '未設定'}\n・運営ロール：{role.mention if role else '未設定'}",
                view=SupportSettingsView(guild, cat_id if isinstance(cat, discord.CategoryChannel) else None, role_id if role else None),
                ephemeral=True
            )
        elif key == "modlog":
            channel_id = get_mod_log_channel_id(guild.id)
            channel = guild.get_channel(channel_id) if channel_id else None
            await interaction.response.send_message(
                "モデレーションログ送信先を選択してください。",
                view=ModLogChannelSelectView(guild, channel_id if isinstance(channel, discord.TextChannel) else None),
                ephemeral=True
            )
        elif key == "region":
            await interaction.response.send_message(
                "設定する地域を選択してください。",
                view=RegionRoleSettingsView(guild),
                ephemeral=True
            )
        elif key == "stats":
            await interaction.response.send_message(
                "人数表示チャンネルは `/stats` と `/statsdelete` で作成・削除できます。",
                ephemeral=True
            )
        else:
            await interaction.response.send_message(
                "設定状況は自動更新されます。変更は各カテゴリの「編集」から行ってください。",
                ephemeral=True
            )

    @discord.ui.button(label="→", style=discord.ButtonStyle.secondary, custom_id="admin_pager_next", row=0)
    async def next_page(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._require_admin(interaction):
            await interaction.response.send_message("このボタンは管理者のみ操作できます。", ephemeral=True)
            return
        self.page = (self.page + 1) % len(self.CATEGORIES)
        await self._refresh(interaction)


@bot.tree.command(name="admin", description="管理者設定パネルを開きます")
@app_commands.default_permissions(administrator=True)
async def admin_panel(interaction: discord.Interaction):
    if (
        interaction.guild is None
        or not isinstance(interaction.user, discord.Member)
        or not interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message("このコマンドは管理者のみ利用できます。", ephemeral=True)
        return
    await interaction.response.send_message(
        embed=AdminPagerView()._build_embed(interaction.guild),
        view=AdminPagerView(),
        ephemeral=True
    )


@bot.tree.command(name="botstatus", description="BOTとの接続状態とPingをカードで表示します")
async def bot_status(interaction: discord.Interaction):
    if interaction.guild is None or interaction.channel is None:
        await interaction.response.send_message(
            "サーバー内のチャンネルで実行してください。",
            ephemeral=True
        )
        return

    connected = bot.is_ready() and bot.ws is not None
    ping_ms = max(0, round(bot.latency * 1000))
    record_bot_status(True, connected, ping_ms)
    await interaction.response.send_message(
        embed=bot.build_bot_status_embed()
    )
    try:
        message = await interaction.original_response()
        bot._status_messages[message.id] = message.channel.id
    except discord.HTTPException as error:
        print(f"[BOTステータスカード登録エラー] channel={interaction.channel_id}: {error}")


@bot.tree.command(name="stats", description="人数表示用ボイスチャンネルを作成します")
@app_commands.default_permissions(administrator=True)
async def member_stats_channels(interaction: discord.Interaction):
    if interaction.guild is None or interaction.channel is None:
        await interaction.response.send_message("サーバー内のチャンネルで実行してください。", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)

    existing_ids = get_member_stats_channel_ids(interaction.guild.id)
    channels = []
    for channel_id in existing_ids:
        channel = interaction.guild.get_channel(channel_id) if channel_id else None
        channels.append(channel if isinstance(channel, discord.VoiceChannel) else None)

    names = (
        "メンバー数: 計算中",
        "運営チーム: 計算中",
        "認証済み: 計算中",
    )
    created = []
    for channel, name in zip(channels, names):
        if channel is None:
            try:
                channel = await interaction.guild.create_voice_channel(
                    name=name,
                    category=None,
                    user_limit=0,
                    overwrites={
                        interaction.guild.default_role: discord.PermissionOverwrite(
                            connect=False
                        )
                    },
                    reason="人数表示用ボイスチャンネルの作成"
                )
            except discord.Forbidden:
                await interaction.followup.send(
                    "チャンネル作成権限がありません。Botに「チャンネルの管理」権限を確認してください。",
                    ephemeral=True
                )
                return
            except Exception as error:
                await interaction.followup.send(
                    f"人数表示チャンネル作成中にエラーが発生しました：{error}",
                    ephemeral=True
                )
                return
        elif channel.category is not None:
            try:
                await channel.edit(
                    category=None,
                    reason="人数表示チャンネルをカテゴリ外へ移動"
                )
            except discord.HTTPException:
                pass
        if isinstance(channel, discord.VoiceChannel):
            try:
                await channel.edit(
                    overwrites={
                        interaction.guild.default_role: discord.PermissionOverwrite(
                            connect=False
                        )
                    },
                    reason="人数表示チャンネルを入室不可に設定"
                )
            except discord.HTTPException:
                pass
        created.append(channel)

    set_member_stats_channel_ids(
        interaction.guild.id,
        created[0].id,
        created[1].id,
        created[2].id
    )
    await bot._update_member_stats(interaction.guild)
    await interaction.followup.send(
        "人数表示用ボイスチャンネルを作成しました。\n"
        "・合計メンバー数（BOT除外）\n"
        "・運営チームロール人数\n"
        "・認証ロール人数\n"
        "人数制限は設定していません。更新間隔は1分です。",
        ephemeral=True
    )


@bot.tree.command(name="statsdelete", description="人数表示用ボイスチャンネルを削除します")
@app_commands.default_permissions(administrator=True)
async def member_stats_delete(interaction: discord.Interaction):
    if interaction.guild is None:
        await interaction.response.send_message("サーバー内でのみ利用できます。", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)
    channel_ids = get_member_stats_channel_ids(interaction.guild.id)
    deleted = 0
    for channel_id in channel_ids:
        if channel_id is None:
            continue
        channel = interaction.guild.get_channel(channel_id)
        if isinstance(channel, discord.VoiceChannel):
            try:
                await channel.delete(reason="人数表示チャンネルの削除")
                deleted += 1
            except discord.Forbidden:
                await interaction.followup.send(
                    "人数表示チャンネルを削除する権限がありません。",
                    ephemeral=True
                )
                return
            except discord.NotFound:
                pass

    set_member_stats_channel_ids(interaction.guild.id, None, None, None)
    await interaction.followup.send(
        f"人数表示チャンネルを {deleted}件削除しました。",
        ephemeral=True
    )


@bot.tree.command(name="firstverify", description="第一認証を開始するパネルを設置します")
@app_commands.default_permissions(administrator=True)
async def first_verify_panel(interaction: discord.Interaction):
    if interaction.guild is None or interaction.channel is None:
        await interaction.response.send_message("サーバー内のチャンネルで実行してください。", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)

    embed = discord.Embed(
        title="第一認証",
        description=(
            "下のボタンを押すと、あなたと運営チーム専用の認証チャンネルが作成されます。\n"
            "作成されたチャンネルでランダムな質問1問に回答し、運営の審査を受けてください。"
        ),
        color=discord.Color.orange()
    )
    await interaction.channel.send(embed=embed, view=FirstVerifyStartView())
    await interaction.followup.send("第一認証開始パネルを設置しました。", ephemeral=True)


@bot.tree.command(name="rules", description="ルールパネルを設置します")
@app_commands.default_permissions(administrator=True)
async def rules_panel(interaction: discord.Interaction):
    if interaction.guild is None or interaction.channel is None:
        await interaction.response.send_message("サーバー内のチャンネルで実行してください。", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)
    await interaction.channel.send(embeds=build_rule_embeds())
    await interaction.followup.send("ルールパネルを設置しました。（認証ボタンは専用認証コマンドで設置します）", ephemeral=True)


@bot.tree.command(name="secondverify", description="第2認証ボタンをこのチャンネルに設置し専用認証チャンネルに設定します")
@app_commands.default_permissions(administrator=True)
async def second_verify_panel(interaction: discord.Interaction):
    if interaction.guild is None or interaction.channel is None:
        await interaction.response.send_message("サーバー内のチャンネルで実行してください。", ephemeral=True)
        return

    role_id = get_verify_role_id(interaction.guild_id)
    role = interaction.guild.get_role(role_id) if role_id else None
    if role is None:
        await interaction.response.send_message(
            "認証ロールが未設定です。先に `/admin` の「認証ロールを設定」でロールを設定してください。",
            ephemeral=True
        )
        return

    await interaction.response.defer(ephemeral=True)
    set_verify_channel_id(interaction.guild_id, interaction.channel_id)
    embed = discord.Embed(
        title="サーバー認証",
        description=(
            "「認証コードを発行」を押すと、DMに6桁の認証コードを送信します。\n"
            "DMでコードを確認し、「コードを入力」から認証を完了してください。\n"
            "コードの有効期限は発行から10分です。期限切れの場合は再発行してください。\n"
            "この認証は専用認証チャンネル内でのみ使用できます。"
        ),
        color=discord.Color.green()
    )
    embed.add_field(name="付与ロール", value=role.mention, inline=False)
    await interaction.channel.send(embed=embed, view=VerifyButtonView())
    await interaction.followup.send(
        f"専用認証チャンネルを {interaction.channel.mention} に設定し、認証ボタンを設置しました。",
        ephemeral=True
    )


@bot.tree.command(name="region", description="地域ロール選択パネルを設置します")
@app_commands.default_permissions(administrator=True)
async def region_panel(interaction: discord.Interaction):
    if interaction.guild is None or interaction.channel is None:
        await interaction.response.send_message("サーバー内のチャンネルで実行してください。", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)

    status_lines = []
    for area in REGION_AREAS:
        role = resolve_region_role(interaction.guild, area)
        status_lines.append(f"・**{area}**：{role.mention if role else '未設定'}")
    embed = discord.Embed(
        title="地域ロール 選択パネル",
        description="下のボタンを押すと地域ロールの付与・解除を切り替えられます。\n\n" + "\n".join(status_lines),
        color=discord.Color.blurple()
    )
    await interaction.channel.send(embed=embed, view=RegionRolePanelView())
    await interaction.followup.send("地域ロール選択パネルを設置しました。", ephemeral=True)


@bot.tree.command(name="welcome", description="ウェルカムメッセージ設定パネルを設置します")
@app_commands.default_permissions(administrator=True)
async def welcome_panel(interaction: discord.Interaction):
    if interaction.guild is None or interaction.channel is None:
        await interaction.response.send_message("サーバー内のチャンネルで実行してください。", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)

    embed = discord.Embed(
        title="ウェルカムメッセージ 設定パネル",
        description="新規メンバー参加時のウェルカムメッセージ送信先を設定できます。",
        color=discord.Color.teal()
    )
    await interaction.channel.send(embed=embed, view=WelcomePanelView())
    await interaction.followup.send("ウェルカムメッセージ設定パネルを設置しました。", ephemeral=True)


@bot.tree.command(name="live", description="ライブ感想投稿の管理パネルを設置します")
@app_commands.default_permissions(administrator=True)
async def live_panel(interaction: discord.Interaction):
    if interaction.guild is None or interaction.channel is None:
        await interaction.response.send_message("サーバー内のチャンネルで実行してください。", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)

    embed = discord.Embed(
        title="ライブ感想投稿 管理パネル",
        description="ライブ感想投稿の作成・削除とフォーラム設定を行えます。",
        color=discord.Color.blue()
    )
    await interaction.channel.send(embed=embed, view=AdminPanelView())
    await interaction.followup.send("ライブ感想投稿管理パネルを設置しました。", ephemeral=True)


@bot.tree.command(name="watch", description="同時視聴予約の管理パネルを設置します")
@app_commands.default_permissions(administrator=True)
async def watch_panel(interaction: discord.Interaction):
    if interaction.guild is None or interaction.channel is None:
        await interaction.response.send_message("サーバー内のチャンネルで実行してください。", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)

    embed = discord.Embed(
        title="同時視聴予約 管理パネル",
        description="同時視聴の予約と、連携チャンネル・専用VCの自動準備を行えます。",
        color=discord.Color.blurple()
    )
    await interaction.channel.send(embed=embed, view=SimultaneousWatchPanelView())
    await interaction.followup.send("同時視聴予約管理パネルを設置しました。", ephemeral=True)


@bot.tree.command(name="support", description="お問い合わせパネルを設置します")
@app_commands.default_permissions(administrator=True)
async def support_panel(interaction: discord.Interaction):
    if interaction.guild is None or interaction.channel is None:
        await interaction.response.send_message("サーバー内のチャンネルで実行してください。", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)

    embed = discord.Embed(
        title="お問い合わせパネル",
        description="「お問い合わせをする」ボタンから専用チケットチャンネルを作成できます。",
        color=discord.Color.green()
    )
    await interaction.channel.send(embed=embed, view=SupportPanelView())
    await interaction.followup.send("お問い合わせパネルを設置しました。", ephemeral=True)


if __name__ == "__main__":
    try:
        bot.run(TOKEN)
    except Exception as e:
        print(f"[Bot起動エラー] {e}")