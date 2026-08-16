import os
import asyncio
import logging
import random
import io
import discord
import aiohttp
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv
import yt_dlp
import spotipy
from spotipy.oauth2 import SpotifyClientCredentials

# ==========================================
# 1. SETUP & CONFIGURATION
# ==========================================
load_dotenv()

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
SPOTIFY_CLIENT_ID = os.getenv("SPOTIFY_CLIENT_ID")
SPOTIFY_CLIENT_SECRET = os.getenv("SPOTIFY_CLIENT_SECRET")

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

sp = None
if SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET:
    sp = spotipy.Spotify(auth_manager=SpotifyClientCredentials(
        client_id=SPOTIFY_CLIENT_ID,
        client_secret=SPOTIFY_CLIENT_SECRET
    ))

YTDL_OPTIONS = {
    'format': 'bestaudio/best',
    'noplaylist': True,
    'quiet': True,
    'default_search': 'ytsearch',
    'extractor_args': {'youtube': {'player_client': ['android']}}
}
FFMPEG_OPTIONS = {'before_options': '-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5', 'options': '-vn'}
ytdl = yt_dlp.YoutubeDL(YTDL_OPTIONS)

def format_duration(seconds: int) -> str:
    if not seconds: return "00:00"
    m, s = divmod(seconds, 60)
    h, m = divmod(m, 60)
    if h > 0: return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"

# ==========================================
# 2. IMAGE GENERATION (THE CUSTOM CARD)
# ==========================================
async def generate_music_card(thumbnail_url, title, author, duration_str):
    async with aiohttp.ClientSession() as session:
        async with session.get(thumbnail_url) as resp:
            if resp.status != 200:
                return None
            image_data = await resp.read()

    img = Image.open(io.BytesIO(image_data)).convert("RGBA")
    img = img.resize((800, 250))
    # Blur effect removed as requested
    
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 140))
    img = Image.alpha_composite(img, overlay)
    draw = ImageDraw.Draw(img)

    try:
        font_title = ImageFont.truetype("font.ttf", 40)
        font_small = ImageFont.truetype("font.ttf", 20)
    except IOError:
        font_title = ImageFont.load_default()
        font_small = ImageFont.load_default()

    draw.text((400, 70), author, fill=(200, 200, 200, 255), font=font_small, anchor="mm")
    draw.text((400, 115), title[:30] + ("..." if len(title) > 30 else ""), fill=(255, 255, 255, 255), font=font_title, anchor="mm")
    draw.text((400, 155), "Playing Source : Youtube", fill=(150, 150, 150, 255), font=font_small, anchor="mm")

    bar_x_start = 150
    bar_x_end = 650
    bar_y = 210
    
    draw.line((bar_x_start, bar_y, bar_x_end, bar_y), fill=(100, 100, 100, 255), width=4)
    current_x = bar_x_start + 25 
    draw.line((bar_x_start, bar_y, current_x, bar_y), fill=(255, 255, 255, 255), width=4)
    draw.ellipse((current_x - 6, bar_y - 6, current_x + 6, bar_y + 6), fill=(255, 255, 255, 255))

    draw.text((bar_x_start - 10, bar_y), "00:00", fill=(200, 200, 200, 255), font=font_small, anchor="rm")
    draw.text((bar_x_end + 10, bar_y), duration_str, fill=(200, 200, 200, 255), font=font_small, anchor="lm")

    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    buffer.seek(0)
    return discord.File(buffer, filename="music_card.png")

# ==========================================
# 3. DARK THEME UI BUTTONS
# ==========================================
class PremiumUI(discord.ui.View):
    def __init__(self, bot, guild_id):
        super().__init__(timeout=None)
        self.bot = bot
        self.guild_id = guild_id

    @discord.ui.button(emoji="🔁", style=discord.ButtonStyle.secondary, row=0)
    async def btn_loop(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("🔁 Loop toggled.", ephemeral=True)

    @discord.ui.button(emoji="⏪", style=discord.ButtonStyle.secondary, row=0)
    async def btn_rewind(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("⏪ Rewind feature coming soon.", ephemeral=True)

    @discord.ui.button(emoji="▶️", style=discord.ButtonStyle.secondary, row=0)
    async def btn_playpause(self, interaction: discord.Interaction, button: discord.ui.Button):
        vc = interaction.guild.voice_client
        if vc and vc.is_playing(): vc.pause()
        elif vc and vc.is_paused(): vc.resume()
        await interaction.response.defer()

    @discord.ui.button(emoji="⏩", style=discord.ButtonStyle.secondary, row=0)
    async def btn_skip(self, interaction: discord.Interaction, button: discord.ui.Button):
        vc = interaction.guild.voice_client
        if not vc:
            await interaction.response.defer()
            return

        guild_id = interaction.guild.id
        await interaction.response.send_message("⏭️ Naya song load ho raha hai... (purana baj raha hai)", ephemeral=True)
        
        if not self.bot.queues.get(guild_id) and self.bot.autoplay.get(guild_id):
            self.bot.queues[guild_id] = [get_autoplay_track(self.bot, guild_id)]
            
        if self.bot.queues.get(guild_id):
            query = self.bot.queues[guild_id][0]
            loop = asyncio.get_event_loop()
            try:
                data = await loop.run_in_executor(None, lambda: ytdl.extract_info(query, download=False))
                if 'entries' in data: data = data['entries'][0]
                self.bot.preloaded_data[guild_id] = {'query': query, 'data': data}
            except Exception as e:
                logging.error(f"Skip preload error: {e}")
                
        vc.stop()

    @discord.ui.button(emoji="⏹️", style=discord.ButtonStyle.secondary, row=0)
    async def btn_stop(self, interaction: discord.Interaction, button: discord.ui.Button):
        vc = interaction.guild.voice_client
        if vc: 
            self.bot.queues[self.guild_id].clear()
            await vc.disconnect()
        await interaction.response.defer()

    @discord.ui.button(emoji="🔂", style=discord.ButtonStyle.secondary, row=1)
    async def btn_loop_track(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()

    @discord.ui.button(emoji="🔄", style=discord.ButtonStyle.secondary, row=1)
    async def btn_refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()

    @discord.ui.button(emoji="🔀", style=discord.ButtonStyle.secondary, row=1)
    async def btn_shuffle(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()

# ==========================================
# 4. BOT LOGIC & SETUP
# ==========================================
HINDI_SONGS_DB = [
    "Tum Hi Ho Arijit Singh audio", "Chaleya Jawan", "Kesariya Brahmastra", "Apna Bana Le", "O Maahi Dunki",
    "Heeriye Jasleen", "Satranga Animal", "Pehle Bhi Main", "Husn Anuv Jain", "Tu Hai Kahan AUR",
    "Kabira YJHD", "Zaalima", "Channa Mereya", "Ae Dil Hai Mushkil", "Raabta",
    "Gerua", "Hawayein", "Ghungroo", "Khairiyat",
    "Shayad", "Tujhe Kitna Chahne Lage", "Bekhayali", "Kaise Hua", "Guli Mata",
    "Maan Meri Jaan", "Tu Aake Dekhle", "Kya Mujhe Pyaar Hai", "Tu Jaane Na", "Tera Ban Jaunga",
    "Ve Maahi", "Dil Diyan Gallan", "Agar Tum Saath Ho", "Kalank Title Track", "Namo Namo",
    "Qaafirana", "Janam Janam", "Sanam Re", "Soch Na Sake", "Sab Tera",
    "Baarishein", "Alag Aasmaan", "Choo Lo", "Aoge Tum Kabhi", "Tum Se Hi",
    "Pee Loon", "Iktara", "Tum Mile", "Zara Zara", "Kun Faya Kun",
    "Nadaan Parindey", "Sadda Haq", "Ilahi", "Subhanallah", "Zehnaseeb",
    "Mast Magan", "Samjhawan", "Banjaara", "Galliyan",
    "Humdard", "Sun Saathiya", "Jeena Jeena", "Tere Sang Yaara", "Kaun Tujhe",
    "Pal Pal Dil Ke Paas", "Sajde", "Tere Bina", "Jashn-E-Bahaara", "Bol Do Na Zara",
    "Malang", "Humnava Mere", "Lo Safar", "Duniyaa", "Luka Chuppi",
    "O Saki Saki", "Garmi", "Aankh Marey", "Dilbar", "Bom Diggy Diggy",
    "Kala Chashma", "Kar Gayi Chull", "Abhi Toh Party", "DJ Waley Babu", "Proper Patola",
    "Lamberghini", "High Rated Gabru", "Lahore", "Suit Suit", "Ban Ja Rani",
    "Tareefan", "Makhna", "Jug Jug Jeeve", "Ranjha",
    "Raataan Lambiyan", "Mann Bharryaa 2.0", "Param Sundari", "Tip Tip Barsa", "Chaka Chak",
    "Doobey", "Gehraiyaan", "The Punjaabban", "Deva Deva", "Rasiya",
    "Tere Pyaar Mein", "Pyaar Hota Kayi Baar Hai", "Show Me The Thumka", "Jhoome Jo Pathaan", "Besharam Rang",
    "Tere Vaaste", "Phir Aur Kya Chahiye", "Tere Hawaale", "What Jhumka", "Tum Kya Mile",
    "Ve Kamleya", "Lutt Putt Gaya", "Nikle The Kabhi Hum Ghar Se", "Banda", "Arjan Vailly",
    "Saari Duniya Jalaa Denge", "Hua Main", "Kashmir", "Fitoor", "Aashiqui Aa Gayi",
    "Meri Jaan", "Dhokha", "Pyaar Karte Ho Na", "Baarish Ban Jaana", "Lut Gaye",
    "Dil Ko Karaar Aaya", "Taaron Ke Shehar", "Genda Phool", "Filhall", "Pachtaoge"
]

def get_autoplay_track(bot, guild_id):
    if guild_id not in bot.played_history:
        bot.played_history[guild_id] = []
        
    selected_song = ""
    try:
        if sp:
            pl_id = random.choice(["37i9dQZF1DX0XUfTFmNBRM", "37i9dQZF1DX4sWSpwq3LiO", "37i9dQZF1DXcOFeRJp4PAN", "37i9dQZF1DWZNJXX2UeBij", "37i9dQZF1DXd8cOUiy111p"])
            tracks = sp.playlist_items(pl_id, limit=50)['items']
            random.shuffle(tracks)
            for item in tracks:
                t = item['track']
                q = f"{t['name']} {t['artists'][0]['name']} audio"
                if q not in bot.played_history[guild_id]:
                    selected_song = q
                    break
    except:
        pass
        
    if not selected_song:
        available_songs = [s for s in HINDI_SONGS_DB if s not in bot.played_history[guild_id]]
        if not available_songs:
            bot.played_history[guild_id].clear()
            available_songs = HINDI_SONGS_DB
        selected_song = random.choice(available_songs)
        
    bot.played_history[guild_id].append(selected_song)
    return selected_song

class PremiumMusicBot(commands.Bot):
    def __init__(self):
        # INTENTS FIXED HERE
        intents = discord.Intents.default()
        intents.message_content = True 
        super().__init__(command_prefix="!", intents=intents)
        self.queues = {}
        self.stay_247 = {} # 24/7 System restored
        self.autoplay = {} # Autoplay tracking
        self.last_played_artist = {} # Track last artist for autoplay
        self.preloaded_data = {} # Cache for fast skipping
        self.played_history = {} # Tracks played songs per guild to avoid repeats

    async def on_ready(self):
        logging.info(f"Logged in as {self.user} | Premium Bot Online!")
        await self.change_presence(activity=discord.Activity(type=discord.ActivityType.listening, name="/play | 24/7 Active"))
        await self.tree.sync()
        logging.info("Slash commands synced successfully!")

    async def on_voice_state_update(self, member, before, after):
        # Auto-leave logic for 24/7 mode
        if before.channel is not None and not member.bot:
            vc = member.guild.voice_client
            if vc and len(vc.channel.members) == 1:
                if not self.stay_247.get(member.guild.id, False):
                    await asyncio.sleep(60)
                    if vc and len(vc.channel.members) == 1:
                        await vc.disconnect()

bot = PremiumMusicBot()

async def play_next(guild_id, interaction: discord.Interaction):
    vc = interaction.guild.voice_client
    if not vc: return
    
    if not bot.queues.get(guild_id):
        if bot.autoplay.get(guild_id):
            bot.queues[guild_id] = [get_autoplay_track(bot, guild_id)]
            if interaction.channel:
                await interaction.channel.send("🔀 **Autoplay**: Naya song load ho raha hai...")
        else:
            return

    query = bot.queues[guild_id].pop(0)
    
    try:
        if bot.preloaded_data.get(guild_id) and bot.preloaded_data[guild_id].get('query') == query:
            data = bot.preloaded_data[guild_id]['data']
            bot.preloaded_data[guild_id] = None
        else:
            loop = asyncio.get_event_loop()
            data = await loop.run_in_executor(None, lambda: ytdl.extract_info(query, download=False))
            if 'entries' in data: data = data['entries'][0]

        source = discord.FFmpegPCMAudio(data['url'], **FFMPEG_OPTIONS)
        vc.play(source, after=lambda e: bot.loop.create_task(play_next(guild_id, interaction)))

        title = data.get('title', 'Unknown Title')
        
        # Clean and shorten title
        clean_title = title.split('|')[0].split('-')[0].split('(')[0].strip()
        if len(clean_title) > 35:
            clean_title = clean_title[:32] + "..."
            
        author = data.get('uploader', 'Unknown Artist')
        bot.last_played_artist[guild_id] = author
        duration_str = format_duration(data.get('duration', 0))
        thumbnail = data.get('thumbnail')

        embed = discord.Embed(color=0x181818)
        embed.add_field(name="💿 Now Playing", value=f"[{clean_title}]({data.get('webpage_url')})", inline=True)
        embed.add_field(name="🔴 Author", value=author, inline=True)
        embed.add_field(name="⏱️ Duration", value=duration_str, inline=True)
        
        card_file = await generate_music_card(thumbnail, clean_title, author, duration_str)
        if card_file:
            embed.set_image(url=f"attachment://{card_file.filename}")
        
        embed.set_footer(text=f"Requested by {interaction.user.name}", icon_url=interaction.user.display_avatar.url)
        await interaction.channel.send(embed=embed, file=card_file, view=PremiumUI(bot, guild_id))

    except Exception as e:
        error_msg = str(e)
        logging.error(f"Error: {e}")
        vc = interaction.guild.voice_client
        if vc and vc.is_connected():
            if "Already playing audio" in error_msg:
                return
            if interaction.channel:
                await interaction.channel.send(f"⚠️ Error aayi song play karne mein, next song play kar raha hu...")
            await asyncio.sleep(2)
            await play_next(guild_id, interaction)
        else:
            bot.queues[guild_id].clear()

# ==========================================
# 5. SLASH COMMANDS
# ==========================================
@bot.tree.command(name="play", description="Play a song with premium UI")
async def play(interaction: discord.Interaction, query: str):
    await interaction.response.defer()
    if not interaction.user.voice: return await interaction.followup.send("❌ Join VC first!")
    
    vc = interaction.guild.voice_client
    if not vc: vc = await interaction.user.voice.channel.connect()

    guild_id = interaction.guild.id
    if guild_id not in bot.queues: bot.queues[guild_id] = []
    
    search_query = query
    
    # 🔴 SPOTIFY CHECK SYSTEM 🔴
    if "spotify.com" in query:
        if not sp:
            return await interaction.followup.send("❌ **Error:** Spotify API load nahi hui! Apni .env file check karo.")
        try:
            if "track" in query:
                track = sp.track(query)
                search_query = f"{track['name']} {track['artists'][0]['name']} audio"
            elif "playlist" in query:
                tracks = sp.playlist_items(query, limit=10)['items']
                for item in tracks:
                    t_name = f"{item['track']['name']} {item['track']['artists'][0]['name']} audio"
                    bot.queues[guild_id].append(t_name)
                
                await interaction.followup.send(f"✅ Added {len(tracks)} Spotify tracks.")
                if not vc.is_playing(): await play_next(guild_id, interaction)
                return
            else:
                return await interaction.followup.send("❌ **Error:** Bot abhi sirf Spotify Track ya Playlist support karta hai, Album nahi.")
        except Exception as e:
            return await interaction.followup.send(f"❌ **Spotify Error:** {e}")

    # Agar spotify nahi hai ya query convert ho gayi hai
    bot.queues[guild_id].append(search_query)
    
    if not vc.is_playing():
        await interaction.followup.send("Loading premium UI...")
        await play_next(guild_id, interaction)
    else:
        await interaction.followup.send("📝 Added to queue.")

@bot.tree.command(name="247", description="Toggle 24/7 VC mode")
async def toggle_247(interaction: discord.Interaction):
    # Ye line error ko roki gi 3 second aage ka time dekar
    await interaction.response.defer() 
    
    guild_id = interaction.guild.id
    current_status = bot.stay_247.get(guild_id, False)
    bot.stay_247[guild_id] = not current_status
    
    if bot.stay_247[guild_id]:
        if interaction.user.voice and not interaction.guild.voice_client:
            await interaction.user.voice.channel.connect()
        # send_message ki jagah followup.send use hoga
        await interaction.followup.send("🟢 **24/7 Mode Enabled!**") 
    else:
        await interaction.followup.send("🔴 **24/7 Mode Disabled!**")

@bot.tree.command(name="autoplay", description="Toggle Autoplay for continuous music")
async def toggle_autoplay(interaction: discord.Interaction):
    await interaction.response.defer()
    guild_id = interaction.guild.id
    current_status = bot.autoplay.get(guild_id, False)
    bot.autoplay[guild_id] = not current_status
    
    if bot.autoplay[guild_id]:
        await interaction.followup.send("🔀 **Autoplay Mode Enabled!** Queue end hone par similar songs bajenge.")
        
        if interaction.user.voice:
            vc = interaction.guild.voice_client
            if not vc:
                vc = await interaction.user.voice.channel.connect()
            
            if not vc.is_playing() and not bot.queues.get(guild_id):
                await play_next(guild_id, interaction)
    else:
        await interaction.followup.send("🛑 **Autoplay Mode Disabled!**")

@bot.tree.command(name="anand_fav", description="Play Anand's favorite song!")
async def anand_fav(interaction: discord.Interaction):
    await interaction.response.defer()
    if not interaction.user.voice: return await interaction.followup.send("❌ Join VC first!")
    
    vc = interaction.guild.voice_client
    if not vc: vc = await interaction.user.voice.channel.connect()

    guild_id = interaction.guild.id
    if guild_id not in bot.queues: bot.queues[guild_id] = []
    
    # You can change the song name or URL below
    fav_song = "Perfect Ed Sheeran" 
    bot.queues[guild_id].append(fav_song)
    
    if not vc.is_playing():
        await interaction.followup.send("🎶 **Playing Anand's Favorite Song!**")
        await play_next(guild_id, interaction)
    else:
        await interaction.followup.send("📝 Added Anand's Favorite Song to the queue.")

@bot.tree.command(name="stop", description="Stop music and disconnect")
async def stop(interaction: discord.Interaction):
    vc = interaction.guild.voice_client
    if vc:
        bot.queues[interaction.guild.id] = []
        await vc.disconnect()
        await interaction.response.send_message("⏹️ Disconnected and cleared queue.")
    else:
        await interaction.response.send_message("I am not in a voice channel.", ephemeral=True)

@bot.tree.command(name="ping", description="Check bot latency")
async def ping(interaction: discord.Interaction):
    latency = round(bot.latency * 1000)
    await interaction.response.send_message(f"🏓 Pong! Latency: **{latency}ms**")

# ==========================================
# 6. INSTANT SYNC COMMAND
# ==========================================
@bot.command()
@commands.is_owner()
async def sync(ctx):
    await bot.tree.sync()
    await ctx.send("✅ Slash commands synced successfully!")

bot.run(DISCORD_TOKEN)