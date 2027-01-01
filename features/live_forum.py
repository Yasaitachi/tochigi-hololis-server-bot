import datetime
import discord

from features.db import (
    JST,
    get_target_forum_id,
    set_target_forum_id,
    save_live_post,
    get_locked_posts,
    mark_post_unlocked,
    get_managed_posts,
    delete_post_record,
    get_mod_log_channel_id,
)
from features.mod_log import ModLogChannelSelectView
class ForumSelect(discord.ui.Select):
    """ライブ感想投稿の作成先フォーラムチャンネルを選ぶセレクトメニュー。"""

    def __init__(self, guild: discord.Guild, current_forum_id: int | None):
        options = []
        for ch in guild.forums[:25]:
            options.append(
                discord.SelectOption(
                    label=ch.name[:100],
                    value=str(ch.id),
                    default=(current_forum_id == ch.id)
                )
            )

        if not options:
            options.append(
                discord.SelectOption(
                    label="利用可能なフォーラムチャンネルがありません",
                    value="none",
                    default=True
                )
            )

        super().__init__(
            placeholder="投稿を作成するフォーラムチャンネルを選択してください...",
            min_values=1,
            max_values=1,
            options=options,
            disabled=(len(guild.forums) == 0)
        )

    async def callback(self, interaction: discord.Interaction):
        selected = self.values[0]
        if selected == "none":
            await interaction.response.edit_message(
                content="サーバー内にフォーラムチャンネルが見つかりませんでした。",
                view=None
            )
            return

        forum_id = int(selected)
        forum_ch = interaction.guild.get_channel(forum_id)
        set_target_forum_id(interaction.guild_id, forum_id)
        forum_name = forum_ch.name if forum_ch else f"ID:{forum_id}"
        await interaction.response.edit_message(
            content=f"投稿作成先フォーラムを **{forum_name}** に設定しました。",
            view=None
        )


class ForumSelectView(discord.ui.View):
    """フォーラム選択セレクトメニューを保持するView。"""

    def __init__(self, guild: discord.Guild, current_forum_id: int | None):
        super().__init__(timeout=120)
        self.add_item(ForumSelect(guild, current_forum_id))


class DeletePostSelect(discord.ui.Select):
    """管理中のライブ感想投稿を削除するセレクトメニュー。"""

    def __init__(self, posts_rows: list):
        options = []
        for thread_id, _forum_id, live_name, open_time_str, is_unlocked in posts_rows[:25]:
            status = "オープン" if is_unlocked else "ロック中"
            try:
                dt = datetime.datetime.fromisoformat(open_time_str).astimezone(JST)
                time_label = dt.strftime("%m/%d %H:%M")
            except Exception:
                time_label = open_time_str[:16]

            label = f"[{status}] {live_name} ({time_label})"[:100]
            options.append(
                discord.SelectOption(
                    label=label,
                    value=str(thread_id),
                    description=f"ID: {thread_id}"[:100]
                )
            )

        if not options:
            options.append(
                discord.SelectOption(
                    label="削除できる投稿がありません",
                    value="none",
                    default=True
                )
            )

        super().__init__(
            placeholder="削除する投稿を選択してください...",
            min_values=1,
            max_values=1,
            options=options,
            disabled=(len(posts_rows) == 0)
        )

    async def callback(self, interaction: discord.Interaction):
        selected = self.values[0]
        if selected == "none":
            await interaction.response.edit_message(
                content="削除対象の投稿がありません。",
                view=None
            )
            return

        await interaction.response.defer()
        thread_id = int(selected)

        thread = interaction.guild.get_thread(thread_id) or interaction.client.get_channel(thread_id)
        if thread is None:
            try:
                thread = await interaction.client.fetch_channel(thread_id)
            except discord.NotFound:
                thread = None
            except discord.Forbidden:
                await interaction.edit_original_response(
                    content="エラー：投稿を削除する権限がありません。「スレッドの管理」権限を確認してください。",
                    view=None
                )
                return

        try:
            if thread is not None:
                await thread.delete(reason=f"{interaction.user.name} が管理者パネルから削除")
            delete_post_record(thread_id)
            await interaction.edit_original_response(
                content=f"投稿（ID: `{thread_id}`）を削除しました。",
                view=None
            )
        except discord.Forbidden:
            await interaction.edit_original_response(
                content="エラー：投稿を削除する権限がありません。Botに「スレッドの管理」権限があるか確認してください。",
                view=None
            )
        except Exception as e:
            await interaction.edit_original_response(
                content=f"削除中にエラーが発生しました：{e}",
                view=None
            )


class DeletePostView(discord.ui.View):
    """投稿削除セレクトメニューを保持するView。"""

    def __init__(self, posts_rows: list):
        super().__init__(timeout=120)
        self.add_item(DeletePostSelect(posts_rows))


class CreateLivePostModal(discord.ui.Modal, title="現地ライブ感想 投稿作成"):
    """ライブ情報を入力してフォーラム投稿を作成し、開演時間までロックするモーダル。"""

    live_name = discord.ui.TextInput(
        label="ライブ名（公演名）",
        placeholder="例：〇〇 1st LIVE TOUR",
        required=True,
        max_length=80
    )
    venue = discord.ui.TextInput(
        label="会場",
        placeholder="例：日本武道館",
        required=True,
        max_length=100
    )
    open_time = discord.ui.TextInput(
        label="開演時間（YYYY-MM-DD HH:MM）",
        placeholder="例：2027-01-15 18:00",
        required=True,
        max_length=16
    )
    official_url = discord.ui.TextInput(
        label="公式サイトURL",
        placeholder="例：https://example.com",
        required=False,
        max_length=200
    )

    async def on_submit(self, interaction: discord.Interaction):
        try:
            dt = datetime.datetime.strptime(self.open_time.value.strip(), "%Y-%m-%d %H:%M")
            dt = dt.replace(tzinfo=JST)
        except ValueError:
            await interaction.response.send_message(
                "エラー：開演時間の形式が正しくありません。`2027-01-15 18:00` のように入力してください。",
                ephemeral=True
            )
            return

        guild = interaction.guild
        saved_forum_id = get_target_forum_id(guild.id)
        forum_channel = guild.get_channel(saved_forum_id) if saved_forum_id else None

        if not isinstance(forum_channel, discord.ForumChannel):
            await interaction.response.send_message(
                "エラー：投稿先のフォーラムチャンネルが未設定か、見つかりません。\n先に「作成先フォーラムを設定」からフォーラムを選択してください。",
                ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        now = datetime.datetime.now(JST)
        is_already_open = now >= dt

        raw_live_name = self.live_name.value.strip()
        post_title = (raw_live_name if is_already_open else f"【ロック中】{raw_live_name}")[:100]

        status_note = (
            "現在オープン中です！感想やレポートを投稿してください。"
            if is_already_open
            else f"開演時間（`{self.open_time.value.strip()}` JST）までは投稿がロックされています。"
        )

        post_body = (
            f"**【公演名】** {raw_live_name}\n"
            f"**【会場】** {self.venue.value.strip()}\n"
            f"**【開演時間】** {self.open_time.value.strip()} (JST)\n"
        )
        if self.official_url.value.strip():
            post_body += f"**【公式サイト】** {self.official_url.value.strip()}\n"
        post_body += f"\n{status_note}"

        try:
            created = await forum_channel.create_thread(
                name=post_title,
                content=post_body,
                reason=f"{interaction.user.name} が管理者パネルから作成"
            )
            thread = created.thread

            if not is_already_open:
                await thread.edit(
                    locked=True,
                    archived=False,
                    reason="開演時間前の投稿ロック設定"
                )

            save_live_post(
                thread.id,
                forum_channel.id,
                raw_live_name,
                dt.isoformat(),
                1 if is_already_open else 0,
                None
            )

            scheduled_event_id = None
            if now < dt:
                try:
                    scheduled_event = await guild.create_scheduled_event(
                        name=raw_live_name,
                        description=(
                            f"{post_body}\n"
                            f"現地ライブ会場：{self.venue.value.strip()}"
                        ),
                        start_time=dt,
                        end_time=dt + datetime.timedelta(hours=3),
                        entity_type=discord.EntityType.external,
                        privacy_level=discord.PrivacyLevel.guild_only,
                        location=self.venue.value.strip()
                    )
                    scheduled_event_id = scheduled_event.id
                    save_live_post(
                        thread.id,
                        forum_channel.id,
                        raw_live_name,
                        dt.isoformat(),
                        1 if is_already_open else 0,
                        scheduled_event_id
                    )
                except discord.Forbidden:
                    print(f"[Discordイベント作成エラー] 権限不足: guild={guild.id}")
                except discord.HTTPException as error:
                    print(f"[Discordイベント作成エラー] guild={guild.id}: {error}")

            status_msg = (
                "すでに開演時間を過ぎているため、オープン状態で投稿しました。"
                if is_already_open
                else f"`{self.open_time.value.strip()}` に自動でロックを解除します。"
            )
            await interaction.followup.send(
                f"フォーラム {forum_channel.mention} に投稿 {thread.mention} を作成しました！\n{status_msg}",
                ephemeral=True
            )

        except discord.Forbidden:
            await interaction.followup.send(
                "エラー：Botに「スレッドの作成」「スレッドの管理」「メッセージの送信」などの権限がありません。ロール設定を確認してください。",
                ephemeral=True
            )
        except Exception as e:
            await interaction.followup.send(f"エラーが発生しました：{e}", ephemeral=True)


class AdminPanelView(discord.ui.View):
    """ライブ感想投稿管理パネルの永続ボタンView。"""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="【現地ライブ感想】チャンネルを作成する",
        style=discord.ButtonStyle.primary,
        custom_id="create_live_forum_btn",
        row=0
    )
    async def create_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("このボタンは管理者のみ操作できます。", ephemeral=True)
            return
        await interaction.response.send_modal(CreateLivePostModal())

    @discord.ui.button(
        label="作成先フォーラムを設定",
        style=discord.ButtonStyle.secondary,
        custom_id="set_live_forum_channel_btn",
        row=0
    )
    async def set_forum_button(self, interaction: discord.Interaction, button: discord.ui.Button):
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
        label="投稿を削除",
        style=discord.ButtonStyle.danger,
        custom_id="delete_live_forum_post_btn",
        row=0
    )
    async def delete_post_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("このボタンは管理者のみ操作できます。", ephemeral=True)
            return

        saved_forum_id = get_target_forum_id(interaction.guild_id)
        posts_rows = get_managed_posts(saved_forum_id, limit=25)
        if not posts_rows and saved_forum_id:
            posts_rows = get_managed_posts(None, limit=25)

        view = DeletePostView(posts_rows)
        await interaction.response.send_message(
            "削除するライブ投稿を選択してください：",
            view=view,
            ephemeral=True
        )

    @discord.ui.button(
        label="ログ送信先を設定",
        style=discord.ButtonStyle.secondary,
        custom_id="set_mod_log_channel_btn",
        row=1
    )
    async def set_mod_log_button(self, interaction: discord.Interaction, button: discord.ui.Button):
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


async def process_scheduled_unlocks(client: discord.Client):
    """開演時刻を過ぎたロック中フォーラム投稿のロック解除とタイトル更新を行う。"""
    now = datetime.datetime.now(JST)
    try:
        rows = get_locked_posts()
    except Exception as e:
        print(f"[自動解除DB取得エラー] {e}")
        return

    for thread_id, _forum_channel_id, live_name, open_time_str in rows:
        try:
            open_dt = datetime.datetime.fromisoformat(open_time_str)
            if open_dt.tzinfo is None:
                open_dt = open_dt.replace(tzinfo=JST)
            else:
                open_dt = open_dt.astimezone(JST)

            if now >= open_dt:
                thread = client.get_channel(thread_id)
                if thread is None:
                    try:
                        thread = await client.fetch_channel(thread_id)
                    except discord.NotFound:
                        delete_post_record(thread_id)
                        continue
                    except Exception as e:
                        print(f"[自動解除スレッド取得エラー] thread_id={thread_id}: {e}")
                        continue

                if isinstance(thread, discord.Thread):
                    new_name = (live_name or thread.name.replace("【ロック中】", "").strip())[:100]
                    await thread.edit(
                        name=new_name,
                        locked=False,
                        archived=False,
                        reason="開演時刻経過による自動ロック解除"
                    )

                mark_post_unlocked(thread_id)
        except Exception as e:
            print(f"[自動解除処理エラー] thread_id={thread_id}: {e}")