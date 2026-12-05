import json
import os
import logging
import asyncio
from datetime import datetime
from random import choice
from telegram import Update, ReplyKeyboardRemove, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    ConversationHandler,
    ContextTypes,
    filters
)

# ------------------ KONFIGURATSIYA ------------------ #
MOVIES_DB = "data/movies.json"
USERS_DB = "data/users.json"
LOGS_FILE = "data/activity.log"
CONFIG_FILE = "config.json"

# Conversation bosqichlari
ADD_MOVIE_STATES = {
    "TITLE": 0,
    "DESC": 1,
    "GENRE": 2,
    "YEAR": 3,
    "LINK": 4
}

# Admin paneli tugmalari
ADMIN_KEYBOARD = InlineKeyboardMarkup([
    [InlineKeyboardButton("📊 Statistika", callback_data="stats"),
     InlineKeyboardButton("📣 Xabar Yuborish", callback_data="broadcast")],
    [InlineKeyboardButton("🎬 Kinolar Ro'yxati", callback_data="list_movies")]
])

# ------------------ YORDAMCHI FUNKSIYALAR ------------------ #
class Database:
    @staticmethod
    def load_data(filename: str):
        try:
            with open(filename, "r", encoding="utf-8") as f:
                data = json.load(f)
                # Agar fayl ro'yxat emas bo'lsa, yangi ro'yxat yaratish
                if filename == MOVIES_DB and not isinstance(data, list):
                    return []
                return data
        except (FileNotFoundError, json.JSONDecodeError):
            # Kinolar uchun ham ro'yxat qaytarish
            return [] if filename in [MOVIES_DB, USERS_DB] else {}
    
    @staticmethod
    def save_data(data, filename: str):
        """Ma'lumotlarni saqlash"""
        os.makedirs(os.path.dirname(filename), exist_ok=True)
        with open(filename, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)

class Logger:
    def __init__(self):
        self.logger = logging.getLogger("films.activity")
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False
        if not self.logger.handlers:
            os.makedirs(os.path.dirname(LOGS_FILE), exist_ok=True)
            handler = logging.FileHandler(LOGS_FILE, encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
            self.logger.addHandler(handler)
    
    def log_activity(self, action: str, user_id: int):
        """Harakatlarni logga yozish"""
        self.logger.info(f"User {user_id} {action} at {datetime.now()}")

# ------------------ ASOSIY BOT KLASSI ------------------ #
class MovieBot:
    def __init__(self):
        self.config = self.load_config()
        self.db = Database()
        self.logger = Logger()
        self.app = ApplicationBuilder().token(self.config["token"]).build()
        self._register_handlers()

    def _register_handlers(self):
        """Handlerlarni ro'yxatdan o'tkazish"""
        conv_handler = ConversationHandler(
            entry_points=[CommandHandler("addmovie", self.add_movie_start)],
            states={
                ADD_MOVIE_STATES["TITLE"]: [
                    MessageHandler(filters.TEXT, self.add_movie_title)
                ],
                ADD_MOVIE_STATES["DESC"]: [
                    MessageHandler(filters.TEXT, self.add_movie_desc)
                ],
                ADD_MOVIE_STATES["GENRE"]: [
                    MessageHandler(filters.TEXT, self.add_movie_genre)
                ],
                ADD_MOVIE_STATES["YEAR"]: [
                    MessageHandler(filters.TEXT, self.add_movie_year)
                ],
                ADD_MOVIE_STATES["LINK"]: [
                    MessageHandler(filters.TEXT, self.add_movie_link)
                ],
            },
            fallbacks=[CommandHandler("cancel", self.cancel)],
        )

        handlers = [
            CommandHandler("start", self.start),
            CommandHandler("help", self.help_command),
            CommandHandler("search", self.search_movie),
            CommandHandler("random", self.random_movie),
            CommandHandler("list", self.list_movies),
            CommandHandler("admin", self.admin_panel),
            CommandHandler("broadcast", self.broadcast_message),
            conv_handler
        ]

        for handler in handlers:
            self.app.add_handler(handler)

    @staticmethod
    def load_config():
        token = os.environ.get("TELEGRAM_BOT_TOKEN")
        admin_id = os.environ.get("TELEGRAM_ADMIN_ID")
        if token is None or admin_id is None:
            try:
                with open(CONFIG_FILE, encoding="utf-8") as config_file:
                    local_config = json.load(config_file)
            except FileNotFoundError:
                local_config = {}
            except (OSError, ValueError):
                raise ValueError("Could not read config.json as JSON.") from None
            if not isinstance(local_config, dict):
                raise ValueError("config.json must contain a JSON object.")
            if token is None:
                token = local_config.get("token")
            if admin_id is None:
                admin_id = local_config.get("admin_id")

        if not isinstance(token, str) or not token.strip():
            raise ValueError("Set TELEGRAM_BOT_TOKEN or add a token to your local config.json.")
        if isinstance(admin_id, bool) or not isinstance(admin_id, (int, str)):
            raise ValueError("Set TELEGRAM_ADMIN_ID to a positive integer or update your local config.json.")
        try:
            admin_id = int(admin_id)
        except ValueError:
            admin_id = 0
        if admin_id <= 0:
            raise ValueError("Set TELEGRAM_ADMIN_ID to a positive integer or update your local config.json.")
        return {"token": token.strip(), "admin_id": admin_id}

    def is_admin(self, user_id: int) -> bool:
        """Admin tekshiruvi"""
        return user_id == self.config["admin_id"]

    # ------------------ ADMIN FUNKSIYALARI ------------------ #
    async def admin_panel(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if self.is_admin(update.effective_user.id):
            await update.message.reply_text(
                "🏠 Admin Panel",
                reply_markup=ADMIN_KEYBOARD
            )
        else:
            await update.message.reply_text("⚠️ Ruxsat yo'q!")

    async def add_movie_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        if self.is_admin(update.effective_user.id):
            await update.message.reply_text("🎥 Kino sarlavhasini kiriting:")
            return ADD_MOVIE_STATES["TITLE"]
        await update.message.reply_text("⚠️ Ruxsat yo'q!")
        return ConversationHandler.END

    async def add_movie_title(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        context.user_data["title"] = update.message.text
        await update.message.reply_text("📝 Kino tavsifini kiriting:")
        return ADD_MOVIE_STATES["DESC"]

    async def add_movie_desc(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        context.user_data["desc"] = update.message.text
        await update.message.reply_text("🏷️ Janrni kiriting:")
        return ADD_MOVIE_STATES["GENRE"]

    async def add_movie_genre(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        context.user_data["genre"] = update.message.text
        await update.message.reply_text("📅 Chiqarilgan yilini kiriting:")
        return ADD_MOVIE_STATES["YEAR"]

    async def add_movie_year(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        if not update.message.text.isdigit():
            await update.message.reply_text("🚫 Noto'g'ri format! Qayta kiriting:")
            return ADD_MOVIE_STATES["YEAR"]
        context.user_data["year"] = update.message.text
        await update.message.reply_text("🔗 Telegram kanal linkini yuboring:")
        return ADD_MOVIE_STATES["LINK"]

    async def add_movie_link(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        link = update.message.text
        if not link.startswith(("https://t.me/", "t.me/")):
            await update.message.reply_text("🚫 Noto'g'ri link! Qayta kiriting:")
            return ADD_MOVIE_STATES["LINK"]
        
        movies = self.db.load_data(MOVIES_DB)
        new_movie = {
            "id": len(movies) + 1,
            "title": context.user_data["title"],
            "description": context.user_data["desc"],
            "genre": context.user_data["genre"],
            "year": context.user_data["year"],
            "link": link,
            "added_by": update.effective_user.id,
            "timestamp": str(datetime.now())
        }
        movies.append(new_movie)
        self.db.save_data(movies, MOVIES_DB)
        
        await update.message.reply_text("✅ Kino muvaffaqiyatli qo'shildi!")
        self.logger.log_activity("added movie", update.effective_user.id)
        return ConversationHandler.END

    async def broadcast_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if self.is_admin(update.effective_user.id):
            message = " ".join(context.args)
            if not message:
                await update.message.reply_text("📝 Xabar matnini kiriting: /broadcast <xabar>")
                return
            
            users = self.db.load_data(USERS_DB)
            success, failed = 0, 0
            
            await update.message.reply_text("⏳ Xabar yuborilmoqda...")
            
            for user_id in users:
                try:
                    await context.bot.send_message(
                        chat_id=user_id,
                        text=f"📢 Admin xabari:\n\n{message}"
                    )
                    success += 1
                except Exception as e:
                    failed += 1
                    self.logger.logger.error(f"Xatolik {user_id}: {str(e)}")
                
                await asyncio.sleep(0.1)
            
            await update.message.reply_text(
                f"✅ Xabar yetkazildi: {success} ta\n"
                f"❌ Muvaffaqiyatsiz: {failed} ta"
            )
        else:
            await update.message.reply_text("⚠️ Ruxsat yo'q!")

    # ------------------ FOYDALANUVCHI FUNKSIYALARI ------------------ #
    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user_id = update.effective_user.id
        users = self.db.load_data(USERS_DB)
        
        if not isinstance(users, list):
            users = []
        
        if user_id not in users:
            users.append(user_id)
            self.db.save_data(users, USERS_DB)
            self.logger.log_activity("registered", user_id)
        
        text = (
            "🎬 Kino Botiga Xush Kelibsiz!\n\n"
            "🔍 Kino qidirish: /search <nomi>\n"
            "🎲 Tasodifiy kino: /random\n"
            "📃 Barcha kinolar: /list\n"
            "ℹ️ Yordam: /help"
        )
        
        if self.is_admin(user_id):
            text += "\n\n👑 Admin Panel: /admin"
        
        await update.message.reply_text(text)

    async def search_movie(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = " ".join(context.args).lower()
        movies = self.db.load_data(MOVIES_DB)
        
        results = [
            m for m in movies
            if query in m["title"].lower() or 
            query in m["description"].lower()
        ][:5]
        
        if not results:
            await update.message.reply_text("😔 Hech nima topilmadi!")
            return
        
        response = "🔍 Topilgan kinolar:\n\n" + "\n\n".join(
            [f"🎬 {m['title']} ({m['year']})\n"
             f"📝 {m['description']}\n"
             f"🔗 {m['link']}\n"
             f"🏷️ #{m['genre']}" 
             for m in results]
        )
        
        await update.message.reply_text(response)
        self.logger.log_activity("searched", update.effective_user.id)

    async def random_movie(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        movies = self.db.load_data(MOVIES_DB)
        if not movies:
            await update.message.reply_text("😔 Hali kinolar mavjud emas!")
            return
        
        movie = choice(movies)
        response = (
            f"🎲 Tasodifiy kino:\n\n"
            f"🎬 {movie['title']} ({movie['year']})\n"
            f"📝 {movie['description']}\n"
            f"🔗 {movie['link']}"
        )
        await update.message.reply_text(response)

    async def list_movies(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        movies = self.db.load_data(MOVIES_DB)
        if not movies:
            await update.message.reply_text("😔 Hali kinolar mavjud emas!")
            return
        
        response = "📃 Barcha kinolar:\n\n" + "\n".join(
            [f"{i+1}. {m['title']} ({m['year']})" for i, m in enumerate(movies)]
        )
        await update.message.reply_text(response)

    async def help_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        text = (
            "📖 Buyruqlar ro'yxati:\n\n"
            "/start - Botni boshlash\n"
            "/search <nomi> - Kino qidirish\n"
            "/random - Tasodifiy kino\n"
            "/list - Barcha kinolar\n"
            "/help - Yordam\n\n"
            "👑 Admin buyruqlari:\n"
            "/admin - Panel\n"
            "/addmovie - Kino qo'shish\n"
            "/broadcast - Xabar yuborish"
        )
        await update.message.reply_text(text)

    async def cancel(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        await update.message.reply_text("🚫 Jarayon bekor qilindi.")
        return ConversationHandler.END

    def run(self):
        self.app.run_polling()

if __name__ == "__main__":
    try:
        bot = MovieBot()
    except ValueError as error:
        raise SystemExit(str(error)) from None
    bot.run()
