import datetime
import discord
import os
import subprocess

from features.db import (
    JST,
    get_mod_log_channel_id,
    set_mod_log_channel_id,
)


async def send_mod_log(
    client: discord.Client,
    guild: discord.Guild,
    action_title: str,
    color: discord.Color,
    target_user: discord.abc.User,
    moderator: discord.abc.User | None = None,
    reason: str | None = None,
    extra_fields: list[tuple[str, str, bool]] | None = None
):
    """タイムアウト・キック・BANのログを指定チャンネルへ送信する。"""
    log_channel_id = get_mod_log_channel_id(guild.id)
    if not log_channel_id:
        return

    channel = guild.get_channel(log_channel_id)
    if not isinstance(channel, discord.TextChannel):
        try:
            fetched = await client.fetch_channel(log_channel_id)
            channel = fetched if isinstance(fetched, discord.TextChannel) else None
        except Exception as e:
            print(f"[モデレーションログ送信エラー] チャンネル取得失敗 ({log_channel_id}): {e}")
            return

    if channel is None:
        return

    now_str = datetime.datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S JST")
    embed = discord.Embed(
        title=action_title,
        color=color,
        timestamp=datetime.datetime.now(JST)
    )
    embed.add_field(
        name="対象ユーザー",
        value=f"{target_user.mention} (`{target_user}` / ID: `{target_user.id}`)",
        inline=False
    )
    mod_text = (
        f"{moderator.mention} (`{moderator}` / ID: `{moderator.id}`)"
        if moderator is not None
        else "不明（監査ログ未取得）"
    )
    embed.add_field(name="実行者", value=mod_text, inline=False)

    if extra_fields:
        for name, value, inline in extra_fields:
            embed.add_field(name=name, value=value, inline=inline)

    embed.add_field(name="理由", value=reason or "理由の記載なし", inline=False)
    embed.set_footer(text=f"発生日時: {now_str}")
    if getattr(target_user, "display_avatar", None):
        embed.set_thumbnail(url=target_user.display_avatar.url)

    try:
        await channel.send(embed=embed)
    except discord.Forbidden:
        print(f"[モデレーションログ送信エラー] 権限不足: guild={guild.id} channel={channel.id}")
    except Exception as e:
        print(f"[モデレーションログ送信エラー] guild={guild.id} target={target_user.id}: {e}")


async def send_bot_update_log(
    client: discord.Client,
    guild: discord.Guild
):
    """BOT起動時に現在のGitコミット情報をモデレーションログへ通知する。"""
    log_channel_id = get_mod_log_channel_id(guild.id)
    if not log_channel_id:
        return

    channel = guild.get_channel(log_channel_id)
    if not isinstance(channel, discord.TextChannel):
        try:
            fetched = await client.fetch_channel(log_channel_id)
            channel = fetched if isinstance(fetched, discord.TextChannel) else None
        except Exception as error:
            print(f"[BOT更新ログ送信エラー] チャンネル取得失敗 ({log_channel_id}): {error}")
            return

    if channel is None:
        return

    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        commit_hash = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=project_root,
            capture_output=True,
            text=True,
            timeout=5,
            check=True
        ).stdout.strip()
        commit_subject = subprocess.run(
            ["git", "log", "-1", "--pretty=%s"],
            cwd=project_root,
            capture_output=True,
            text=True,
            timeout=5,
            check=True
        ).stdout.strip()
    except (subprocess.SubprocessError, OSError) as error:
        commit_hash = "取得失敗"
        commit_subject = f"Git情報を取得できませんでした: {error}"

    now_str = datetime.datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S JST")
    embed = discord.Embed(
        title="BOT更新通知",
        description="BOTが起動し、現在のGitコミットを確認しました。",
        color=discord.Color.blurple(),
        timestamp=datetime.datetime.now(JST)
    )
    embed.add_field(name="コミット", value=f"`{commit_hash}`", inline=True)
    embed.add_field(name="コミット概要", value=commit_subject or "不明", inline=False)
    embed.set_footer(text=f"起動日時: {now_str}")

    try:
        await channel.send(embed=embed)
    except discord.Forbidden:
        print(f"[BOT更新ログ送信エラー] 権限不足: guild={guild.id} channel={channel.id}")
    except Exception as error:
        print(f"[BOT更新ログ送信エラー] guild={guild.id}: {error}")


class ModLogChannelSelect(discord.ui.Select):
    """タイムアウト・キック・BANログを送信するテキストチャンネルを選択するセレクトメニュー。"""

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
            placeholder="モデレーションログを送信するチャンネルを選択...",
            min_values=1,
            max_values=1,
            options=options,
            disabled=(len(guild.text_channels) == 0)
        )

    async def callback(self, interaction: discord.Interaction):
        """選択されたログチャンネルをDBに保存する。"""
        selected = self.values[0]
        if selected == "none":
            await interaction.response.edit_message(
                content="サーバー内にテキストチャンネルが見つかりませんでした。",
                view=None
            )
            return

        channel_id = int(selected)
        ch = interaction.guild.get_channel(channel_id) if interaction.guild else None
        set_mod_log_channel_id(interaction.guild_id, channel_id)
        ch_label = ch.mention if isinstance(ch, discord.TextChannel) else f"ID:{channel_id}"
        await interaction.response.edit_message(
            content=f"タイムアウト・キック・BANログの送信先を {ch_label} に設定しました。",
            view=None
        )


class ModLogChannelSelectView(discord.ui.View):
    """モデレーションログチャンネル選択セレクトメニューを保持するView。"""

    def __init__(self, guild: discord.Guild, current_channel_id: int | None):
        super().__init__(timeout=180)
        self.add_item(ModLogChannelSelect(guild, current_channel_id))