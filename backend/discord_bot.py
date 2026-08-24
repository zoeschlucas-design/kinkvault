"""KinkVault Discord bot — run slash commands inside Discord to archive a channel's
files into the app (documents -> Stories, images/videos -> Media library).

Runs as its own supervisor-managed process. Talks to the FastAPI backend over
localhost using a shared secret (never exposes the bot token to the app frontend).

Slash commands
--------------
/archive           Archive the CURRENT channel's full attachment history
/archive_channel   Archive a chosen channel
/archive_status    Show the latest archive job's progress for this channel
/help              List the commands
"""
import os
import asyncio
import logging

import httpx
import discord
from discord import app_commands
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("discord_bot")

TOKEN = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
SECRET = os.environ.get("DISCORD_BOT_API_SECRET", "").strip()
BACKEND = os.environ.get("BOT_BACKEND_URL", "http://localhost:8001").rstrip("/")

# Remember the most recent job started per channel (for /archive_status).
_last_job = {}  # channel_id(int) -> job_id(str)


def _headers():
    return {"X-Bot-Secret": SECRET}


async def _start_archive(channel_id: str, channel_name: str, invoked_by: str):
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.post(f"{BACKEND}/api/integrations/discord/archive", headers=_headers(),
                         json={"channel_id": str(channel_id), "channel_name": channel_name,
                               "invoked_by": invoked_by})
        r.raise_for_status()
        return r.json()


async def _job_status(job_id: str):
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{BACKEND}/api/integrations/discord/job/{job_id}", headers=_headers())
        r.raise_for_status()
        return r.json()


def _progress_text(name, j):
    return (
        f"📥 **Archiving #{name}**\n"
        f"Scanned **{j.get('scanned',0)}** · 📖 Stories **{j.get('stories',0)}** · "
        f"🎞️ Media **{j.get('media',0)}**\n"
        f"⛔ Blocked **{j.get('stories_blocked',0)}** · ⚠️ Skipped **{j.get('skipped',0)}** · "
        f"❌ Failed **{j.get('failed',0)}**"
    )


class KinkVaultBot(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        register_commands(self.tree)

    async def on_ready(self):
        # Guild-scoped sync is near-instant (global sync can take ~1h).
        for g in self.guilds:
            try:
                self.tree.copy_global_to(guild=g)
                await self.tree.sync(guild=g)
                log.info(f"Synced commands to guild {g.name} ({g.id})")
            except Exception as e:
                log.error(f"Sync failed for guild {g.id}: {e}")
        log.info(f"Logged in as {self.user} — ready in {len(self.guilds)} guild(s)")


client = KinkVaultBot()


async def _run_and_report(interaction: discord.Interaction, channel):
    """Kick off the archive and live-edit the reply with progress."""
    if not _can_manage(interaction):
        await interaction.response.send_message(
            "🚫 You need **Manage Server** permission to archive a channel.", ephemeral=True)
        return
    await interaction.response.defer(thinking=True)
    try:
        started = await _start_archive(channel.id, getattr(channel, "name", str(channel.id)),
                                       str(interaction.user))
    except httpx.HTTPStatusError as e:
        detail = e.response.json().get("detail", str(e)) if e.response is not None else str(e)
        await interaction.followup.send(f"❌ Couldn't start: {detail}")
        return
    except Exception as e:
        await interaction.followup.send(f"❌ Couldn't reach the archive server: {e}")
        return

    job_id = started["job_id"]
    name = started.get("channel_name") or getattr(channel, "name", "channel")
    _last_job[channel.id] = job_id
    await interaction.followup.send(f"📥 Started archiving **#{name}** — I'll keep this updated.")

    for _ in range(600):  # up to ~30 min of polling
        await asyncio.sleep(3)
        try:
            j = await _job_status(job_id)
        except Exception:
            continue
        try:
            if j.get("status") == "completed":
                blocked = j.get("stories_blocked", 0)
                extra = f"\n⛔ {blocked} document(s) blocked (minors) — not archived." if blocked else ""
                await interaction.edit_original_response(
                    content=f"✅ **Archived #{name}** — 📖 {j.get('stories',0)} stories, "
                            f"🎞️ {j.get('media',0)} media (scanned {j.get('scanned',0)}).{extra}")
                return
            await interaction.edit_original_response(content=_progress_text(name, j))
        except Exception:
            pass
    await interaction.edit_original_response(content=f"⏳ Still archiving **#{name}** — use `/archive_status` to check.")


def _can_manage(interaction: discord.Interaction) -> bool:
    perms = getattr(interaction.user, "guild_permissions", None)
    return bool(perms and (perms.manage_guild or perms.administrator))


def register_commands(tree: app_commands.CommandTree):
    @tree.command(name="archive", description="Archive THIS channel's files into the KinkVault archive")
    async def archive(interaction: discord.Interaction):
        await _run_and_report(interaction, interaction.channel)

    @tree.command(name="archive_channel", description="Archive a chosen channel's files into the archive")
    @app_commands.describe(channel="The channel to archive")
    async def archive_channel(interaction: discord.Interaction, channel: discord.TextChannel):
        await _run_and_report(interaction, channel)

    @tree.command(name="archive_status", description="Show the latest archive job for this channel")
    async def archive_status(interaction: discord.Interaction):
        job_id = _last_job.get(interaction.channel_id)
        if not job_id:
            await interaction.response.send_message(
                "No recent archive job for this channel. Run `/archive` first.", ephemeral=True)
            return
        try:
            j = await _job_status(job_id)
        except Exception as e:
            await interaction.response.send_message(f"Couldn't fetch status: {e}", ephemeral=True)
            return
        name = j.get("channel_name") or "channel"
        status = "✅ completed" if j.get("status") == "completed" else "📥 running"
        await interaction.response.send_message(f"{status} — {_progress_text(name, j)}", ephemeral=True)

    @tree.command(name="help", description="List KinkVault archive commands")
    async def help_cmd(interaction: discord.Interaction):
        await interaction.response.send_message(
            "**KinkVault Archive Bot**\n"
            "• `/archive` — archive this channel's files (docs → Stories, media → library)\n"
            "• `/archive_channel channel:` — archive a chosen channel\n"
            "• `/archive_status` — progress of the latest archive here\n"
            "Requires **Manage Server** permission. Content depicting minors is auto-blocked.",
            ephemeral=True)


def main():
    if not TOKEN:
        log.error("DISCORD_BOT_TOKEN not set — bot not starting.")
        return
    if not SECRET:
        log.error("DISCORD_BOT_API_SECRET not set — bot not starting.")
        return
    client.run(TOKEN, log_handler=None)


if __name__ == "__main__":
    main()
