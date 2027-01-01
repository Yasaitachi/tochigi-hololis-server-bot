import asyncio
import datetime
import re
import random
import json
import os

import discord

from features.db import (
    JST,
    get_first_verify_settings,
    set_first_verify_category_id,
    set_first_verify_role_id,
    set_first_verify_staff_role_id,
    create_first_verify_channel_record,
    get_open_first_verify_channel,
    mark_first_verify_channel_closed,
    get_first_verify_channel_user_id,
    get_verify_channel_id,
    set_first_verify_question,
    get_first_verify_question,
    set_first_verify_answer,
    get_first_verify_answer,
)


FIRST_VERIFY_QUESTION_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "first_verify_questions.json"
)


def load_first_verify_questions() -> list[str]:
    """first_verify_questions.jsonから質問文だけを読み込む。"""
    try:
        with open(FIRST_VERIFY_QUESTION_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
    except FileNotFoundError:
        print(f"[第一認証質問読み込みエラー] ファイルがありません: {FIRST_VERIFY_QUESTION_FILE}")
        return []
    except json.JSONDecodeError as error:
        print(f"[第一認証質問読み込みエラー] JSON形式が不正です: {error}")
        return []
    except OSError as error:
        print(f"[第一認証質問読み込みエラー] 読み込みに失敗しました: {error}")
        return []

    if not isinstance(data, list):
        print("[第一認証質問読み込みエラー] JSONのトップレベルは配列である必要があります。")
        return []

    questions: list[str] = []
    for item in data:
        if isinstance(item, str):
            question = item.strip()
        elif isinstance(item, dict):
            question = str(item.get("question") or item.get("text") or "").strip()
        else:
            question = ""
        if question:
            questions.append(question)
    return questions


class FirstVerifyCategorySelect(discord.ui.Select):
    def __init__(self, guild: discord.Guild, current_category_id: int | None):
        options = [
            discord.SelectOption(
                label=category.name[:100],
                value=str(category.id),
                default=current_category_id == category.id
            )
            for category in guild.categories[:25]
        ]
        if not options:
            options.append(discord.SelectOption(label="カテゴリがありません", value="none"))

        super().__init__(
            placeholder="1. 第一認証チャンネルのカテゴリを選択...",
            options=options,
            min_values=1,
            max_values=1,
            disabled=not guild.categories
        )

    async def callback(self, interaction: discord.Interaction):
        if self.values[0] == "none":
            await interaction.response.edit_message(content="カテゴリが見つかりませんでした。", view=None)
            return
        category_id = int(self.values[0])
        category = interaction.guild.get_channel(category_id)
        set_first_verify_category_id(interaction.guild_id, category_id)
        await interaction.response.edit_message(
            content=f"第一認証チャンネルのカテゴリを **{category.name if category else category_id}** に設定しました。",
            view=None
        )


class FirstVerifyRoleSelect(discord.ui.Select):
    def __init__(self, guild: discord.Guild, current_role_id: int | None):
        options = []
        for role in guild.roles:
            if role.is_default() or role.managed:
                continue
            options.append(
                discord.SelectOption(
                    label=role.name[:100],
                    value=str(role.id),
                    default=current_role_id == role.id
                )
            )
            if len(options) >= 25:
                break
        if not options:
            options.append(discord.SelectOption(label="ロールがありません", value="none"))

        super().__init__(
            placeholder="2. 第一認証で付与するロールを選択...",
            options=options,
            min_values=1,
            max_values=1,
            disabled=len(options) == 1 and options[0].value == "none"
        )

    async def callback(self, interaction: discord.Interaction):
        if self.values[0] == "none":
            await interaction.response.edit_message(content="ロールが見つかりませんでした。", view=None)
            return
        role_id = int(self.values[0])
        role = interaction.guild.get_role(role_id)
        set_first_verify_role_id(interaction.guild_id, role_id)
        await interaction.response.edit_message(
            content=f"第一認証で付与するロールを **{role.name if role else role_id}** に設定しました。",
            view=None
        )


class FirstVerifyStaffRoleSelect(discord.ui.Select):
    def __init__(self, guild: discord.Guild, current_role_id: int | None):
        options = []
        for role in guild.roles:
            if role.is_default() or role.managed:
                continue
            options.append(
                discord.SelectOption(
                    label=role.name[:100],
                    value=str(role.id),
                    default=current_role_id == role.id
                )
            )
            if len(options) >= 25:
                break
        if not options:
            options.append(discord.SelectOption(label="ロールがありません", value="none"))

        super().__init__(
            placeholder="3. 第一認証を確認できる運営ロールを選択...",
            options=options,
            min_values=1,
            max_values=1,
            disabled=len(options) == 1 and options[0].value == "none"
        )

    async def callback(self, interaction: discord.Interaction):
        if self.values[0] == "none":
            await interaction.response.edit_message(content="ロールが見つかりませんでした。", view=None)
            return
        role_id = int(self.values[0])
        role = interaction.guild.get_role(role_id)
        set_first_verify_staff_role_id(interaction.guild_id, role_id)
        await interaction.response.edit_message(
            content=f"第一認証の確認ロールを **{role.name if role else role_id}** に設定しました。",
            view=None
        )


class FirstVerifySettingsView(discord.ui.View):
    def __init__(self, guild: discord.Guild):
        category_id, role_id, staff_role_id = get_first_verify_settings(guild.id)
        super().__init__(timeout=300)
        self.add_item(FirstVerifyCategorySelect(guild, category_id))
        self.add_item(FirstVerifyRoleSelect(guild, role_id))
        self.add_item(FirstVerifyStaffRoleSelect(guild, staff_role_id))


class FirstVerifyAnswerModal(discord.ui.Modal, title="第一認証の回答"):
    answer = discord.ui.TextInput(
        label="ランダム質問への回答",
        placeholder="回答を入力してください",
        required=True,
        max_length=100
    )

    async def on_submit(self, interaction: discord.Interaction):
        if interaction.guild is None or interaction.channel is None:
            await interaction.response.send_message("サーバー内でのみ回答できます。", ephemeral=True)
            return

        applicant_id = get_first_verify_channel_user_id(interaction.channel.id)
        if applicant_id != interaction.user.id:
            await interaction.response.send_message(
                "このチャンネルの認証対象本人だけが回答できます。",
                ephemeral=True
            )
            return

        existing_answer = get_first_verify_answer(interaction.channel.id)
        if existing_answer:
            await interaction.response.send_message(
                "回答はすでに送信済みです。運営チームの判定をお待ちください。",
                ephemeral=True
            )
            return

        answer_text = str(self.answer.value).strip()
        set_first_verify_answer(interaction.channel.id, answer_text)

        question_key = get_first_verify_question(interaction.channel.id)
        question = question_key or "質問ファイルを確認できませんでした"

        await interaction.response.send_message(
            "回答を運営チームへ送信しました。審査をお待ちください。",
            ephemeral=True
        )
        await interaction.channel.send(
            embed=discord.Embed(
                title="第一認証回答",
                description=(
                    f"{interaction.user.mention} の回答：**{answer_text}**\n"
                    f"質問：{question}\n"
                    "運営チームが内容を確認してください。"
                ),
                color=discord.Color.orange()
            )
        )


class FirstVerifyAnswerView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="ランダム質問に回答する",
        style=discord.ButtonStyle.primary,
        custom_id="first_verify_answer_btn",
        row=0
    )
    async def answer_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.channel is None:
            await interaction.response.send_message("チャンネル内でのみ回答できます。", ephemeral=True)
            return

        applicant_id = get_first_verify_channel_user_id(interaction.channel.id)
        if applicant_id != interaction.user.id:
            await interaction.response.send_message(
                "このボタンは認証対象本人のみ使用できます。",
                ephemeral=True
            )
            return

        if get_first_verify_answer(interaction.channel.id):
            await interaction.response.send_message(
                "回答はすでに送信済みです。運営チームの判定をお待ちください。",
                ephemeral=True
            )
            return

        await interaction.response.send_modal(FirstVerifyAnswerModal())


class FirstVerifyDecisionView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    def _is_staff(self, interaction: discord.Interaction) -> bool:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            return False
        if interaction.guild.owner_id == interaction.user.id:
            return True
        if interaction.user.guild_permissions.administrator:
            return True
        _, _, staff_role_id = get_first_verify_settings(interaction.guild.id)
        return staff_role_id is not None and any(role.id == staff_role_id for role in interaction.user.roles)

    async def _decide(self, interaction: discord.Interaction, approved: bool):
        if not self._is_staff(interaction):
            await interaction.response.send_message(
                "このボタンはサーバー管理者、サーバーオーナー、または第一認証確認ロールを持つ運営のみ操作できます。",
                ephemeral=True
            )
            return

        if approved and not get_first_verify_answer(interaction.channel.id if interaction.channel else 0):
            await interaction.response.send_message(
                "認証対象者の回答がまだありません。",
                ephemeral=True
            )
            return

        if not isinstance(interaction.channel, discord.TextChannel):
            await interaction.response.send_message("チャンネル内でのみ操作できます。", ephemeral=True)
            return

        _, first_role_id, _ = get_first_verify_settings(interaction.guild.id)
        first_role = interaction.guild.get_role(first_role_id) if first_role_id else None
        if first_role is None:
            await interaction.response.send_message(
                "第一認証ロールが未設定です。管理者が設定を確認してください。",
                ephemeral=True
            )
            return

        applicant_id = get_first_verify_channel_user_id(interaction.channel.id)

        applicant = interaction.guild.get_member(applicant_id) if applicant_id else None
        if applicant is None:
            await interaction.response.send_message(
                "認証対象ユーザーがサーバー内に見つかりません。",
                ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)
        if approved:
            await applicant.add_roles(first_role, reason="第一認証を承認")
            await interaction.channel.send(
                f"{applicant.mention} 第一認証を承認しました。ロール {first_role.mention} を付与しました。"
            )

            second_verify_channel_id = get_verify_channel_id(interaction.guild.id)
            second_verify_channel = (
                interaction.guild.get_channel(second_verify_channel_id)
                if second_verify_channel_id
                else None
            )
            second_verify_text = (
                f"\n第二認証チャンネル：{second_verify_channel.mention}"
                if isinstance(second_verify_channel, discord.TextChannel)
                else "\n運営から案内される第二認証チャンネルへ進んでください。"
            )
            dm_embed = discord.Embed(
                title="第一認証完了",
                description=(
                    f"{interaction.guild.name} で第一認証が完了しました。\n"
                    "続けて第二認証に進んでください。"
                    f"{second_verify_text}"
                ),
                color=discord.Color.green()
            )
            dm_sent = True
            try:
                await applicant.send(
                    content=f"{applicant.mention}",
                    embed=dm_embed
                )
            except discord.Forbidden:
                dm_sent = False
            except discord.HTTPException:
                dm_sent = False

            if not dm_sent:
                await interaction.channel.send(
                    f"{applicant.mention} DMへ案内を送信できませんでした。"
                    f"{second_verify_text}"
                )

            status = "approved"
        else:
            await interaction.channel.send(
                f"{applicant.mention} 第一認証を認めませんでした。ロールは付与されません。"
            )
            status = "rejected"

        mark_first_verify_channel_closed(interaction.channel.id)
        await interaction.followup.send(
            "第一認証の判定を保存しました。10秒後にチャンネルを削除します。",
            ephemeral=True
        )
        await asyncio.sleep(10)
        try:
            await interaction.channel.delete(reason=f"第一認証 {status}")
        except discord.Forbidden:
            pass
        except discord.NotFound:
            pass

    @discord.ui.button(
        label="第一認証ロールを付与する",
        style=discord.ButtonStyle.success,
        custom_id="first_verify_approve_btn",
        row=0
    )
    async def approve_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._decide(interaction, True)

    @discord.ui.button(
        label="第一認証ロールを付与しない",
        style=discord.ButtonStyle.danger,
        custom_id="first_verify_reject_btn",
        row=0
    )
    async def reject_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._decide(interaction, False)


class FirstVerifyStartView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="第一認証を始める",
        style=discord.ButtonStyle.primary,
        custom_id="first_verify_start_btn",
        row=0
    )
    async def start_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("サーバー内でのみ利用できます。", ephemeral=True)
            return

        questions = load_first_verify_questions()
        if not questions:
            await interaction.response.send_message(
                "第一認証の質問ファイルが読み込めません。\n"
                f"管理者は `{os.path.basename(FIRST_VERIFY_QUESTION_FILE)}` を確認してください。",
                ephemeral=True
            )
            return

        category_id, first_role_id, staff_role_id = get_first_verify_settings(interaction.guild.id)
        category = interaction.guild.get_channel(category_id) if category_id else None
        first_role = interaction.guild.get_role(first_role_id) if first_role_id else None
        staff_role = interaction.guild.get_role(staff_role_id) if staff_role_id else None

        if not isinstance(category, discord.CategoryChannel):
            await interaction.response.send_message(
                "第一認証カテゴリが未設定です。管理者に設定を依頼してください。",
                ephemeral=True
            )
            return
        if first_role is None:
            await interaction.response.send_message(
                "第一認証ロールが未設定です。管理者に設定を依頼してください。",
                ephemeral=True
            )
            return
        if first_role in interaction.user.roles:
            await interaction.response.send_message(
                "第一認証はすでに完了しています。このボタンは実行できません。",
                ephemeral=True
            )
            return
        if staff_role is None:
            await interaction.response.send_message(
                "第一認証確認ロールが未設定です。管理者に設定を依頼してください。",
                ephemeral=True
            )
            return

        existing_channel_id = get_open_first_verify_channel(interaction.guild.id, interaction.user.id)
        if existing_channel_id:
            existing = interaction.guild.get_channel(existing_channel_id)
            if isinstance(existing, discord.TextChannel):
                await interaction.response.send_message(
                    f"すでに第一認証チャンネルがあります：{existing.mention}",
                    ephemeral=True
                )
                return

        await interaction.response.defer(ephemeral=True)

        overwrites = {
            interaction.guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.user: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
                embed_links=True
            ),
            staff_role: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
                embed_links=True,
                manage_messages=True
            ),
            interaction.guild.me: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_channels=True,
                manage_permissions=True
            )
        }

        try:
            safe_name = re.sub(r"[^\w一-龯ぁ-んァ-ヶー]", "-", interaction.user.display_name)
            safe_name = re.sub(r"-+", "-", safe_name).strip("-")
            safe_name = safe_name or f"user-{interaction.user.id}"
            channel_name = f"{safe_name}-の認証"[:100]
            channel = await interaction.guild.create_text_channel(
                name=channel_name,
                category=category,
                overwrites=overwrites,
                topic=f"第一認証 | 審査対象: {interaction.user} ({interaction.user.id})",
                reason=f"{interaction.user.name} が第一認証を開始"
            )
            now_str = datetime.datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")
            create_first_verify_channel_record(
                channel.id,
                interaction.guild.id,
                interaction.user.id,
                now_str
            )
            question = random.choice(questions)
            set_first_verify_question(channel.id, question)

            embed = discord.Embed(
                title="第一認証",
                description=(
                    "ランダムに選ばれた問題に回答してください。\n"
                    "回答後、運営チームが確認して承認・却下を行います。\n"
                    "個人情報や外部サイトへの送信は不要です。"
                ),
                color=discord.Color.orange()
            )
            embed.add_field(name="ランダム質問", value=question, inline=False)
            embed.add_field(
                name="審査対象",
                value=f"{interaction.user.mention} (`{interaction.user.id}`)",
                inline=False
            )
            await channel.send(
                content=f"{interaction.user.mention} {staff_role.mention}",
                embed=embed,
                view=FirstVerifyAnswerView()
            )
            await channel.send(
                "運営チーム用判定:",
                view=FirstVerifyDecisionView()
            )
            await interaction.followup.send(
                f"第一認証チャンネル {channel.mention} を作成しました。",
                ephemeral=True
            )
        except discord.Forbidden:
            await interaction.followup.send(
                "チャンネル作成権限がありません。Botに「チャンネルの管理」権限を確認してください。",
                ephemeral=True
            )
        except Exception as error:
            await interaction.followup.send(f"チャンネル作成中にエラーが発生しました：{error}", ephemeral=True)
