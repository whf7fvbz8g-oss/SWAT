# -*- coding: utf-8 -*-
"""
SWAT Discord Bot — نظام إداري للرول بلاي
المزايا:
- لوحة تفاعلية بأزرار تسجيل دخول وخروج وطلب يونت.
- حفظ بيانات المناوبات والطلبات في SQLite تلقائياً.
- تسجيل اسم العسكري والكول ساين واليونت.
- منع تسجيل الدخول مرتين قبل تسجيل الخروج.
- إرسال إشعارات إلى روم السجلات عند ضبط LOG_CHANNEL_ID.

المتطلبات:
    python -m pip install -U discord.py

التشغيل:
1) ضع توكن البوت في متغير البيئة DISCORD_TOKEN.
2) (اختياري) ضع رقم روم السجلات في LOG_CHANNEL_ID.
3) شغّل: python swat_bot.py
"""

import os
import sqlite3
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

DB_FILE = "swat_data.sqlite3"
LOG_CHANNEL_ID = int(os.getenv("LOG_CHANNEL_ID", "0") or 0)

# عدّل أسماء اليونتات حسب تنظيم قطاعك.
UNITS = [
    ("UNIT-01", "اليونت الأول"),
    ("UNIT-02", "اليونت الثاني"),
    ("UNIT-03", "اليونت الثالث"),
    ("UNIT-04", "اليونت الرابع"),
    ("UNIT-05", "اليونت الخامس"),
]


def now_text() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def db_connect():
    return sqlite3.connect(DB_FILE)


def init_db():
    with db_connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS attendance (
                user_id INTEGER PRIMARY KEY,
                username TEXT NOT NULL,
                callsign TEXT NOT NULL,
                unit TEXT,
                status TEXT NOT NULL,
                login_at TEXT,
                logout_at TEXT
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS unit_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT NOT NULL,
                callsign TEXT NOT NULL,
                unit TEXT NOT NULL,
                reason TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'قيد المراجعة',
                created_at TEXT NOT NULL
            )
        """)


class SWATBot(commands.Bot):
    async def setup_hook(self):
        init_db()
        self.add_view(SWATPanelView())
        await self.tree.sync()


intents = discord.Intents.default()
bot = SWATBot(command_prefix="!", intents=intents)


async def send_log(guild: discord.Guild | None, message: str):
    if not guild or not LOG_CHANNEL_ID:
        return
    channel = guild.get_channel(LOG_CHANNEL_ID)
    if channel is None:
        try:
            channel = await guild.fetch_channel(LOG_CHANNEL_ID)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return
    if isinstance(channel, discord.TextChannel):
        try:
            await channel.send(message)
        except discord.HTTPException:
            pass


class LoginModal(discord.ui.Modal, title="تسجيل دخول — SWAT"):
    callsign = discord.ui.TextInput(
        label="اسم العسكري / الكول ساين",
        placeholder="مثال: SWAT-01",
        max_length=40,
    )
    unit = discord.ui.TextInput(
        label="اليونت الحالي (اختياري)",
        placeholder="مثال: UNIT-01",
        required=False,
        max_length=30,
    )

    async def on_submit(self, interaction: discord.Interaction):
        with db_connect() as db:
            row = db.execute(
                "SELECT status FROM attendance WHERE user_id = ?",
                (interaction.user.id,),
            ).fetchone()

            if row and row[0] == "داخل الخدمة":
                await interaction.response.send_message(
                    "أنت مسجل دخول بالفعل. سجّل خروجك أولاً قبل بدء مناوبة جديدة.",
                    ephemeral=True,
                )
                return

            callsign = str(self.callsign.value).strip()
            unit = str(self.unit.value).strip() or "غير محدد"
            db.execute("""
                INSERT INTO attendance
                    (user_id, username, callsign, unit, status, login_at, logout_at)
                VALUES (?, ?, ?, ?, 'داخل الخدمة', ?, NULL)
                ON CONFLICT(user_id) DO UPDATE SET
                    username=excluded.username,
                    callsign=excluded.callsign,
                    unit=excluded.unit,
                    status='داخل الخدمة',
                    login_at=excluded.login_at,
                    logout_at=NULL
            """, (interaction.user.id, interaction.user.name, callsign, unit, now_text()))

        await interaction.response.send_message(
            f"🟢 تم تسجيل دخولك بنجاح.\n**الكول ساين:** {callsign}\n**اليونت:** {unit}",
            ephemeral=True,
        )
        await send_log(
            interaction.guild,
            f"🟢 **تسجيل دخول SWAT**\nالعسكري: {interaction.user.mention}\n"
            f"الكول ساين: **{callsign}**\nاليونت: **{unit}**\nالوقت: `{now_text()}`",
        )


class UnitReasonModal(discord.ui.Modal):
    def __init__(self, unit_code: str, unit_label: str):
        super().__init__(title=f"طلب {unit_code}")
        self.unit_code = unit_code
        self.unit_label = unit_label
        self.callsign = discord.ui.TextInput(
            label="اسم العسكري / الكول ساين",
            max_length=40,
            placeholder="اكتب اسمك العسكري",
        )
        self.reason = discord.ui.TextInput(
            label="سبب طلب اليونت",
            style=discord.TextStyle.paragraph,
            max_length=500,
            placeholder="اكتب سبب تقديم الطلب",
        )
        self.add_item(self.callsign)
        self.add_item(self.reason)

    async def on_submit(self, interaction: discord.Interaction):
        callsign = str(self.callsign.value).strip()
        reason = str(self.reason.value).strip()

        with db_connect() as db:
            cursor = db.execute("""
                INSERT INTO unit_requests
                    (user_id, username, callsign, unit, reason, status, created_at)
                VALUES (?, ?, ?, ?, ?, 'قيد المراجعة', ?)
            """, (
                interaction.user.id,
                interaction.user.name,
                callsign,
                self.unit_code,
                reason,
                now_text(),
            ))
            request_id = cursor.lastrowid

        await interaction.response.send_message(
            f"📡 تم استلام طلبك إلى **{self.unit_code} — {self.unit_label}**.\n"
            "حالة الطلب: **قيد المراجعة** من القيادة.",
            ephemeral=True,
        )
        await send_log(
            interaction.guild,
            f"📡 **طلب يونت جديد**\nرقم الطلب: `#{request_id}`\n"
            f"العسكري: {interaction.user.mention}\nالكول ساين: **{callsign}**\n"
            f"اليونت: **{self.unit_code} — {self.unit_label}**\n"
            f"السبب: {reason}\nالحالة: **قيد المراجعة**",
        )


class UnitSelect(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(label=label, value=code, description=f"تقديم طلب إلى {code}")
            for code, label in UNITS
        ]
        super().__init__(
            placeholder="اختر اليونت المطلوب",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="swat:unit_select",
        )

    async def callback(self, interaction: discord.Interaction):
        code = self.values[0]
        label = next((label for unit_code, label in UNITS if unit_code == code), code)
        await interaction.response.send_modal(UnitReasonModal(code, label))


class UnitSelectView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=180)
        self.add_item(UnitSelect())


class SWATPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="تسجيل دخول",
        style=discord.ButtonStyle.success,
        emoji="🟢",
        custom_id="swat:login",
    )
    async def login_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(LoginModal())

    @discord.ui.button(
        label="تسجيل خروج",
        style=discord.ButtonStyle.danger,
        emoji="🔴",
        custom_id="swat:logout",
    )
    async def logout_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        with db_connect() as db:
            row = db.execute(
                "SELECT callsign, status FROM attendance WHERE user_id = ?",
                (interaction.user.id,),
            ).fetchone()

            if not row or row[1] != "داخل الخدمة":
                await interaction.response.send_message(
                    "لا يوجد لك تسجيل دخول نشط حالياً.",
                    ephemeral=True,
                )
                return

            callsign = row[0]
            db.execute("""
                UPDATE attendance
                SET status='خارج الخدمة', logout_at=?
                WHERE user_id=?
            """, (now_text(), interaction.user.id))

        await interaction.response.send_message(
            f"🔴 تم تسجيل خروجك بنجاح يا **{callsign}**.",
            ephemeral=True,
        )
        await send_log(
            interaction.guild,
            f"🔴 **تسجيل خروج SWAT**\nالعسكري: {interaction.user.mention}\n"
            f"الكول ساين: **{callsign}**\nالوقت: `{now_text()}`",
        )

    @discord.ui.button(
        label="طلب يونت",
        style=discord.ButtonStyle.primary,
        emoji="📡",
        custom_id="swat:unit",
    )
    async def unit_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(
            "اختر اليونت الذي ترغب بتقديم طلب الانضمام إليه:",
            view=UnitSelectView(),
            ephemeral=True,
        )


@bot.tree.command(name="panel", description="إرسال لوحة قطاع SWAT")
@app_commands.checks.has_permissions(manage_guild=True)
async def panel(interaction: discord.Interaction):
    embed = discord.Embed(
        title="𝐒𝐖𝐀𝐓",
        description=(
            "**نظام إدارة أفراد القطاع**\n\n"
            "🟢 **تسجيل دخول:** تسجيل بداية المناوبة.\n"
            "🔴 **تسجيل خروج:** إنهاء المناوبة.\n"
            "📡 **طلب يونت:** تقديم طلب انضمام إلى يونت.\n\n"
            "يرجى استخدام الخيارات بدقة والالتزام بالتعليمات الإدارية."
        ),
        color=discord.Color.dark_blue(),
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text="SWAT • نظام إداري للرول بلاي")
    await interaction.response.send_message(embed=embed, view=SWATPanelView())


@panel.error
async def panel_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.MissingPermissions):
        message = "ليس لديك صلاحية إدارة السيرفر لإرسال لوحة SWAT."
    else:
        message = "حدث خطأ أثناء تنفيذ الأمر."
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)


@bot.event
async def on_ready():
    print(f"تم تشغيل بوت SWAT: {bot.user}")


if __name__ == "__main__":
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise SystemExit(
            "لم يتم العثور على DISCORD_TOKEN. أضف توكن البوت إلى متغيرات البيئة ثم أعد التشغيل."
        )
    bot.run(token)
