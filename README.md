# Films — Telegram Kino Bot

**Python va SQLite asosida qurilgan to'liq o'zbekcha Telegram kino va serial tomosha qilish boti.**

Foydalanuvchilar kino kodi, nomi, janri, top-ro'yxatlar yoki inline qidiruv orqali filmlarni topib, **botning o'zida video ko'rinishida** (yoki Telegram kanal havolasi orqali) tomosha qila oladi. Admin esa barcha jarayonlarni to'liq ishlaydigan `/admin` panelidan boshqaradi.

## Imkoniyatlar

### Foydalanuvchilar uchun
- **Kino kodi va tezkor qidiruv:** Chatga shunchaki kod (`42`) yoki kino nomini yuborish, `/search <nomi>`, hamda deep-link (`/start movie_42`).
- **Botning o'zida tomosha qilish:** Video/hujjat `file_id` orqali to'g'ridan-to'g'ri streaming video yuborish va `t.me/` kanal havolalarini qo'llab-quvvatlash.
- **Seriallar va qismlar:** Fasl va qismlar bo'yicha sahifalangan menyu orqali har bir qismni alohida ko'rish.
- **Katalog va kashfiyot:** Tugmali sahifalash (`🎬 Barcha kinolar`), `🎭 Janrlar`, `🔥 Top kinolar` (ko'rishlar va reyting bo'yicha), `🎲 Tasodifiy kino`.
- **Shaxsiy kabinet:** `⭐ Saqlanganlar`, `🕘 Ko'rilganlar` tarixi, 1–5 yulduzli baholash va `📩 Kino buyurtma` yuborish.
- **Inline rejim:** Istalgan chatda `@bot_nomi <kino>` yozib do'stlarga kino kartasini ulashish.

### Admin uchun
- **To'liq `/admin` paneli:** Statistika (jami va 7 kunlik faol foydalanuvchilar, kinolar, qismlar, ko'rishlar, top 5 kinolar), kinolarni boshqarish, xabar tarqatish, majburiy obuna va buyurtmalar.
- **9 bosqichli kino qo'shish ustasi (`/addmovie`):** Video fayl, poster rasm, til/sifat, janr, yil, `t.me/` havola va avtomatik yoki maxsus kod (ixtiyoriy bosqichlarni bir tugmada o'tkazish mumkin).
- **Tahrirlash va seriallar:** Istalgan kino maydonini yangilash, o'chirish, hamda fasl/qismlar qo'shish.
- **Majburiy obuna boshqaruvi:** Kanallarni qo'shish/o'chirish va bir tugma bilan yoqib-o'chirish.
- **Kontent himoyasi (`protect_content`):** Videolarni forward/saqlashdan himoyalash rejimini yoqish/o'chirish.
- **Xabar tarqatish (`/broadcast` yoki admin paneldan):** Matn, rasm yoki video xabarlarni `RetryAfter` va `Forbidden` xatolarini inobatga olib barcha faol foydalanuvchilarga yuborish.
- **Arxiv kanaldan avtomatik qo'shish (ixtiyoriy):** `TELEGRAM_ARCHIVE_CHANNEL_ID` sozlansa, arxiv kanalga tashlangan videolar avtomatik katalogga indekslanadi.
- **Avtomatik JSON → SQLite migratsiya:** Avvalgi `data/movies.json` va `data/users.json` ma'lumotlari birinchi ishga tushirishda avtomatik `data/films.db` ga ko'chiriladi.

## Ishga tushirish

Talablar: Python 3.11+, BotFather'dan olingan bot tokeni va Telegram admin ID.

```bash
git clone https://github.com/JumayevJ/Films.git
cd Films
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

### Sozlash

**A usul — Muhit o'zgaruvchilari (tavsiya):**

```bash
export TELEGRAM_BOT_TOKEN="replace-with-your-bot-token"
export TELEGRAM_ADMIN_ID="123456789"
# Ixtiyoriy:
# export TELEGRAM_ADMIN_IDS="123456789,987654321"
# export TELEGRAM_ARCHIVE_CHANNEL_ID="-1001234567890"
python main.py
```

**B usul — `config.json`:** [`config.example.json`](config.example.json) faylidan `config.json` nusxa olib `token` va `admin_id` ni kiriting, so'ng `python main.py` ni ishga tushiring. Muhit o'zgaruvchilari ustunlikka ega.

## Buyruqlar

| Buyruq | Vazifasi |
| --- | --- |
| `/start` | Asosiy menyu (yoki `/start movie_<kod>`) |
| `/search <so'rov>` | Kino nomi, tavsifi, janri yoki kodi bo'yicha qidirish |
| `/list` | Sahifalangan barcha kinolar ro'yxati |
| `/random` | Tasodifiy kino tavsiyasi |
| `/help` | Qo'llanma va buyruqlar |
| `/admin` | Admin boshqaruv paneli |
| `/addmovie` | Yangi kino qo'shish |
| `/broadcast <xabar>` | Barcha foydalanuvchilarga xabar yuborish |
| `/cancel` | Faol jarayonni bekor qilish |

## Tuzilishi

| Fayl / Papka | Mas'uliyat |
| --- | --- |
| [`main.py`](main.py) | `MovieBot` yig'uvchisi va polling ishga tushirish |
| [`kinobot/config.py`](kinobot/config.py) | Muhit va JSON konfiguratsiyasini yuklash hamda tekshirish |
| [`kinobot/database.py`](kinobot/database.py) | SQLite sxemasi, CRUD, qidiruv, reyting, saqlanganlar, tarix va JSON migratsiyasi |
| [`kinobot/validators.py`](kinobot/validators.py) | Yil, URL/`t.me/`, kod va matn tekshiruvlari |
| [`kinobot/formatters.py`](kinobot/formatters.py) | HTML karta formatlash, limitlar va inline tugmalar |
| [`kinobot/services/subscription.py`](kinobot/services/subscription.py) | Majburiy kanal obunasini tekshirish |
| [`kinobot/handlers/user.py`](kinobot/handlers/user.py) | Foydalanuvchi menyusi, qidiruv, tomosha qilish, buyurtma va inline rejim |
| [`kinobot/handlers/admin.py`](kinobot/handlers/admin.py) | Admin paneli, kino/serial qo'shish-tahrirlash, broadcast va kanallar |
| [`tests/`](tests/) va [`test_main.py`](test_main.py) | Unit va integratsiya testlari |

## Testlar

```bash
python -m unittest discover -v
```
