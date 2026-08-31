import discord
from discord.ext import commands
from discord import app_commands
import logging
from dotenv import load_dotenv
import os
import json
import webserver
import asyncio
import requests
import time

load_dotenv()
token = os.getenv('DISCORD_TOKEN')
JSONBIN_API_KEY = os.getenv('JSONBIN_API_KEY')
JSONBIN_BIN_ID = os.getenv('JSONBIN_BIN_ID')

if not all([token, JSONBIN_API_KEY, JSONBIN_BIN_ID]): #checks if anything is missing and raises an error in that case
    print("❌ FATAL ERROR: One or more required environment variables are missing.")
    exit()

JSONBIN_URL = f"https://api.jsonbin.io/v3/b/{JSONBIN_BIN_ID}"
HEADERS = {
  'Content-Type': 'application/json',
  'X-Master-Key': JSONBIN_API_KEY
}

handler = logging.FileHandler(filename='discord.log', encoding='utf-8', mode='w')
intents = discord.Intents.default()
intents.presences = True
intents.message_content = True
intents.voice_states = True
intents.members = True
intents.reactions = True

bot = commands.Bot(command_prefix='!', intents=intents)

pending_notifications = set()

def get_guild(): #function to the get the guild ID, used in slash commands to sync quickly
    serverID =config.get("server_id")
    return discord.Object(id=serverID) if serverID else None
loading_failed = False
def load_config(retries = 5):
    global loading_failed
    default_config = {
        "waiting_channelid": None,
        "target_channelid": None,
        "second_target_channelid": None,
        "twotargets": False,
        "targets": [],
        "optin_message_id": None,
        "optin_channel_id": None,
        "wait": 10,
        "server_id": None,
        "notifications_sent": 0,
        "members_moved": 0
    }
    try:
        # Fetch the latest version of the bin
        response = requests.get(f"{JSONBIN_URL}/latest", headers=HEADERS)
        response.raise_for_status()
        data = response.json()['record']

        if data == default_config or not any(data.values()):
            print("Bin is empty. Saving default config.")
            save_config(default_config)
            return default_config

        # Convert IDs from strings to ints for Python usage
        for key in ["waiting_channelid", "target_channelid", "optin_message_id", "server_id", "second_target_channelid", "optin_channel_id"]:
            if data.get(key):
                data[key] = int(data[key])

        data["targets"] = [int(t) for t in data.get("targets", [])]

        return data
    except (requests.exceptions.RequestException, json.JSONDecodeError, KeyError) as e:

        if retries > 0:  # still have attempts left
            print(f"Failed to load config: {e}. Retrying in 60s... ({retries} retries left)")
            time.sleep(60)  # wait a minute for the network to stabilize
            return load_config(retries - 1)  #call load_config again with one less try
        loading_failed = True
        return default_config

def save_config(config_data):
    try:
        # Convert all IDs to strings before saving to JSONBin
        data_to_save = config_data.copy()
        for key in ["waiting_channelid", "target_channelid", "optin_message_id", "server_id", "second_target_channelid", "optin_channel_id"]:
            if data_to_save.get(key) is not None:
                data_to_save[key] = str(data_to_save[key])

        data_to_save["targets"] = [str(t) for t in data_to_save.get("targets", [])]

        response = requests.put(JSONBIN_URL, json=data_to_save, headers=HEADERS)
        response.raise_for_status()
        print("✅ Configuration successfully saved to JSONBin.")
    except requests.exceptions.RequestException as e:
        print(f"❌ Failed to save config to JSONBin: {e}")
config = load_config()

def build_waiting_embed(member: discord.Member) -> discord.Embed:
    embed = discord.Embed(
        description= f"### Status: \n`⏳ Waiting`",
        color=discord.Color.blue(),
    )
    embed.set_thumbnail(url = member.display_avatar)
    embed.add_field(name = "Channel", value = f"<#{config.get("waiting_channelid")}>")
    embed.add_field(name = "Started Waiting", value = f"<t:{int(time.time())}:R>")
    return embed

async def update_waiting_messages_embeds(status: str, member: discord.Member = None, target:int = 0) -> None:
    target_channelid = config.get("target_channelid") if target == 1 else config.get("second_target_channelid")
    for message in waiting_messages:
        embed = message.embeds[0]
        if status == "joined":
            embed.description = f"### Status: \n`👥 Joined by {member.display_name}`"
            embed.set_field_at(
                1,
                name = "Started Talking",
                value = f"<t:{int(time.time())}:R>"
            )
            embed.set_field_at(
                0,
                name = "Channel",
                value=f"https://discord.com/channels/{member.guild.id}/{target_channelid}"
            )
            view = build_button_view(member,target_channelid)
            await message.edit(embed=embed, view = view)
        elif status == "left":
            embed.description = f"### Status: \n`❌ Left`"
            embed.remove_field(1)
            await message.edit(embed=embed, view=None)


def build_button_view(member: discord.Member, channel_id:int = config.get('waiting_channelid')) -> discord.ui.View:
    view = discord.ui.View()
    view.add_item(
        discord.ui.Button(
            label = f"Go To Voice Channel",
            style = discord.ButtonStyle.link,
            url = f"https://discord.com/channels/{member.guild.id}/{channel_id}",
            emoji = "🔊"
        )
    )
    return view

print("Loaded config from JSONBin")
@bot.event
async def on_ready():

    print(f"✅ {bot.user} is online!")
    try:
        server_id = config.get("server_id")
        if server_id is not None:
            guild = discord.Object(id=server_id)
            synced = await bot.tree.sync(guild=guild)
            print(f"synced {len(synced)} commands to {server_id}")
        else:
            print("⚠️ No server_id found. Skipping slash command sync.")

        global loading_failed
        if loading_failed:
            if bot.guilds:
                guild = bot.guilds[0]
                channel = next(
                    (c for c in guild.text_channels if c.permissions_for(guild.me).send_messages),
                    None #default if nothing is found
                )
            if bot.guilds and channel:
                admins = [m.mention for m in guild.members if m.guild_permissions.administrator and not m.bot]
                admin_mentions = " ".join(admins)
                await channel.send(f"{admin_mentions} \n🚨 Failed to load config from JSONBin after all retries! Bot is not working now, check JSONBin and redeploy.")
                loading_failed = False


    except Exception as e:
        print(f"Error: {e}")
    bot.loop.create_task(update_status())

@bot.tree.command(name="set_server", description="Sets the server ID", guild=get_guild())
@discord.app_commands.checks.has_permissions(administrator=True)
async def set_server(interaction: discord.Interaction):
    try:
        # Gets the ID of the server where the command was used
        server_id = interaction.guild.id
        config["server_id"] = server_id
        save_config(config)
        await interaction.response.send_message(
            f"✅ Server has been set. Commands will now sync to **{interaction.guild.name}**."
        )
        print(f"Server ID set to: {server_id}")
    except Exception as e:
        print(f"Error setting server ID: {e}")
        await interaction.response.send_message(
            "❌ Failed to set server ID.", ephemeral=True
        )

@bot.command()
async def setserver(ctx):
    try:
        # Gets the ID of the server where the command was used
        server_id = ctx.guild.id
        config["server_id"] = server_id
        save_config(config)
        await ctx.author.send(
            f"✅ Server has been set. Commands will now sync to **{ctx.guild.name}**."
        )
        print(f"Server ID set to: {server_id}")
    except Exception as e:
        print(f"Error setting server ID: {e}")
        await ctx.author.send(
            "❌ Failed to set server ID."
        )

@bot.event
async def update_status():
    await bot.wait_until_ready()  # ensures bot is connected
    while not bot.is_closed():
        await bot.change_presence(
            activity=discord.Activity(
                type=discord.ActivityType.playing,
                name=f" {config['notifications_sent']} DMs | {config['members_moved']} Moved"
            )
        )
        await asyncio.sleep(1200)


@bot.tree.command(name="set_waiting_channel", description="Sets the waiting channel", guild=get_guild())
@discord.app_commands.checks.has_permissions(administrator=True)
async def set_waiting_channel(interaction: discord.Interaction, waitingchannel: discord.VoiceChannel):#function to add the waiting channel from discord
    try:
        config["waiting_channelid"] = waitingchannel.id
        save_config(config)
        await interaction.response.send_message(f"✅ Waiting channel updated to {waitingchannel.name}")
    except Exception as e:
        print(f"Error with waiting channel: {e}")
        await interaction.response.send_message("❌ Failed to update waiting channel.", ephemeral=True)


@bot.tree.command(name="set_target_channel", description="Sets the target channel", guild=get_guild())
@discord.app_commands.checks.has_permissions(administrator=True)
async def set_target_channel(interaction: discord.Interaction, targetchannel: discord.VoiceChannel): #function to add the Target channel from discord
    try:
        config["target_channelid"] = targetchannel.id
        save_config(config)
        await interaction.response.send_message(f"✅ Target channel updated to {targetchannel.name}")
    except Exception as e:
        print(f"Error with target channel: {e}")
        await interaction.response.send_message("❌ Failed to update target channel.", ephemeral=True)

@bot.tree.command(name="set_second_target_channel", description="Sets the second target channel", guild=get_guild())
@discord.app_commands.checks.has_permissions(administrator=True)
async def set_second_target_channel(interaction: discord.Interaction, secondtargetchannel: discord.VoiceChannel): #function to add the second Target channel from discord
    try:
        config["second_target_channelid"] = secondtargetchannel.id
        config["twotargets"] = True
        save_config(config)
        await interaction.response.send_message(f"✅ Second Target channel updated to {secondtargetchannel.name}")
    except Exception as e:
        print(f"Error with target channel: {e}")
        await interaction.response.send_message("❌ Failed to update target channel.", ephemeral=True)

@bot.tree.command(name="set_waiting_time", description="Sets the waiting time", guild=get_guild())
@discord.app_commands.checks.has_permissions(administrator=True)
async def set_waiting_time(interaction: discord.Interaction, waittime: int): #function to configure the waiting time from discord
    try:
        config["wait"] = waittime
        save_config(config)
        await interaction.response.send_message(f"✅ Waiting time updated to `{waittime}` seconds")
    except Exception as e:
        print(f"Error with waiting channel: {e}")
        await interaction.response.send_message("❌ Failed to update waiting time.", ephemeral=True)

@bot.tree.command(name="setup_message", description="Sends the setup message", guild=get_guild())
@discord.app_commands.checks.has_permissions(administrator=True)
async def setup_message(interaction: discord.Interaction): #/setup_message sends an embed with two reactions to monitor in the next event for adding people to the .json file
    embed = discord.Embed(
        title="Voice Notification Opt-in",
        description="React with ✅ to get notified when someone is waiting.\nReact with ❌ to stop notifications.",
        color=discord.Color.blue()
    )
    msg = await interaction.channel.send(embed=embed)
    await msg.add_reaction("✅")
    await msg.add_reaction("❌")
    config["optin_message_id"] = msg.id
    config["optin_channel_id"] = msg.channel.id
    save_config(config)

@bot.tree.command(name="config", description="Sends the Config.JSON file to check", guild=get_guild())
@discord.app_commands.checks.has_permissions(administrator=True)
async def cfg(interaction: discord.Interaction): #/config send a message with the full config
    config_dump = json.dumps(config, indent=4)
    await interaction.response.send_message(f"```json\n{config_dump}\n```", ephemeral=True)

waiting_messages = []

@bot.event
async def on_voice_state_update(member, before, after): #checks if any member joins the waiting channel with the target role and then moves them to target channel
    if not config['waiting_channelid'] or not config['target_channelid']: # Do nothing if the channels are not configured yet to avoid the bot crashing
        return

    waiting_channel = member.guild.get_channel(config['waiting_channelid'])
    target_channel = member.guild.get_channel(config['target_channelid'])
    second_target_channel = member.guild.get_channel(config['second_target_channelid'])

    if waiting_channel.members and len(waiting_channel.members) > 1: #checks if the channel has more than one member and if the channel does it moves them all to the target channel
        if len(target_channel.members) != 0 and config['twotargets']: #checks if the first target channel has any members, if it does it send the users waiting in the second target channel to avoid unwanted groupings
            for waiting_member in list(waiting_channel.members):
                try:
                    await waiting_member.move_to(second_target_channel)
                    config["members_moved"] += 1
                except discord.Forbidden:
                    print("Missing Move Members permission")
                except Exception as e:
                    print("Move error:", e)
            save_config(config)
            await update_waiting_messages_embeds("joined", member,2)
            waiting_messages.clear()
        else:
            for waiting_member in list(waiting_channel.members):
                try:
                    await waiting_member.move_to(target_channel)
                    config["members_moved"] += 1
                except discord.Forbidden:
                    print("Missing Move Members permission")
                except Exception as e:
                    print("Move error:", e)
            save_config(config)
            await update_waiting_messages_embeds("joined", member,1)
            waiting_messages.clear()

    if after.channel and after.channel.id == config["waiting_channelid"] and before.channel != after.channel: #checks if the channel is the waiting channel and if it has any updates
        user_id = member.id
        if user_id in pending_notifications:
            print("user already pending a notification")
            return
        pending_notifications.add(user_id)
        try:
            await asyncio.sleep(config.get('wait',10))  # this and the next if statement waits the wait time and then checks if the person is still in the channel to prevent fast spamming
            waiting_channel = member.guild.get_channel(config['waiting_channelid'])

            # recheck conditions after the wait
            if (
                    user_id in config["targets"]
                    and member.voice
                    and member.voice.channel
                    and member.voice.channel.id == config["waiting_channelid"]  # still in waiting channel
                    and len(waiting_channel.members) <= 1
            ):
                if user_id in config["targets"] and len(waiting_channel.members) <= 1 :

                    for targetid in config["targets"]: #goes through the target members list and sends them a dm
                         if targetid != member.id:
                             try: #try/except block to prevent the bot from not completing the list if someone blocked it or has dms closed
                                user = await bot.fetch_user(targetid)

                                message = await user.send(
                                    content= f"{member.display_name} is now waiting for you.",
                                    embed = build_waiting_embed(member),
                                    view = build_button_view(member)
                                )
                                waiting_messages.append(message)
                                config["notifications_sent"] += 1
                                await asyncio.sleep(0.5) #waits to try to prevent API limits from discord
                             except discord.Forbidden:
                                 print(f"Could not DM {targetid}: DMs disabled or bot blocked")
                             except discord.NotFound:
                                 print(f"User {targetid} not found")
                             except discord.HTTPException as e:
                                 print(f"Failed to send DM to {targetid}: {e}")
                    user = await bot.fetch_user(user_id)
                    await user.send(f"{len(config['targets']) - 1} DMs sent to let members know you are waiting.")
                    config["notifications_sent"] += 1
                    save_config(config)
            elif user_id not in config["targets"]: # this sends a message if the user that joins is not in the waiting list
                user = await bot.fetch_user(user_id)
                await user.send(
                    f"No notifications sent, Because you are not in the waiting list found in https://discord.com/channels/{config['server_id']}/{config['optin_channel_id']}" +
                    "\nPlease react with \"✅\" to the opt-in message to be able to use the waiting channel")
                config["notifications_sent"] += 1
                save_config(config)

        finally:
           pending_notifications.discard(user_id)

    if before.channel and before.channel.id == config.get('waiting_channelid') and before.channel != after.channel: # this checks if the user left/joined another channel other than the waiting room
        moved_to_target = after.channel and (after.channel.id == config.get('target_channelid') or after.channel.id == config.get('second_target_channelid'))
        if not moved_to_target:
            await update_waiting_messages_embeds("left")
            waiting_messages.clear()

@bot.event
async def on_raw_reaction_add(payload): #adds and removes members from the setup message
    try:
            print(f"[REACTION] user={payload.user_id}, emoji={payload.emoji}, message={payload.message_id}")
            if payload.user_id == bot.user.id: #avoids the bot's id from getting added
                print("bot reaction detected")
                return

            if payload.message_id != config["optin_message_id"]: #checks if the optin message is the one with the reaction event
                print(f"reaction on the non opt in message, opt:{payload.message_id}, msg:{config['optin_message_id']}")
                return

            if str(payload.emoji) == "✅": #adds members when they react
                print("✅ reaction detected")
                if payload.user_id not in config["targets"]:
                    config["targets"].append(payload.user_id)
                    save_config(config)
                    user = await bot.fetch_user(payload.user_id)
                    await user.send("You have successfully been added to the list")
                    print(f"<{payload.user_id}> successfully saved to the list")
                else:
                    user = await bot.fetch_user(payload.user_id)
                    await user.send("You are already in the list")
                    print(f"{payload.user_id} is already in the targets list")

            if str(payload.emoji) == "❌": #removes members by reaction
                if payload.user_id in config["targets"]:
                    config["targets"].remove(payload.user_id)
                    save_config(config)
                    user = await bot.fetch_user(payload.user_id)
                    await user.send("You have successfully been removed from the list")
                    print(f"<{payload.user_id}> deleted from targets")
                else:
                    user = await bot.fetch_user(payload.user_id)
                    await user.send("You are not in the list")
                    print(f"<{payload.user_id}> is not in targets")

    except Exception:
        import traceback
        traceback.print_exc()

webserver.keep_alive()
bot.run(token, log_handler=handler, log_level=logging.DEBUG)
