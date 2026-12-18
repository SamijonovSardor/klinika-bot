# Klinika yordamchisi — AI Telegram bot + Mini App + Meta Conversions API

Klinika uchun Telegram bot: bemorlarning savollariga AI javob beradi, Mini App orqali qabulga yozadi, har bir yozilishni administratorga va Meta'ga (Pixel + Conversions API) yuboradi, reklama manbalari bo'yicha voronkani ko'rsatadi.

**Jonli demo:** [@klinikabotbot](https://t.me/klinikabotbot) · Mini App: `https://141-144-206-174.sslip.io/app` (faqat Telegram ichida ishlaydi)

> "Shifo Demo klinikasi" — o'ylab topilgan klinika; manzil, telefon va narxlar namunaviy.

🎬 **Video (1 daqiqa):** _havola shu yerga qo'shiladi_

## Imkoniyatlar

| | |
|---|---|
| 💬 **AI savol-javob** | O'zbek va rus tilida. Narxlar faqat bazadan olinadi, model ularni o'ylab topmaydi. Tashxis va dori tavsiyasi yo'q, shoshilinch holatda 103 ga yo'naltiradi |
| 📅 **Mini App orqali yozilish** | Xizmat → kun → bo'sh vaqt → ism, telefon. Telegram `initData` imzosi serverda HMAC bilan tekshiriladi |
| 💬 **Chatda yozilish** | Mini App ochilmasa — 5 qadamli zaxira yo'l, telefonni "Raqamni yuborish" tugmasi bilan |
| 👩‍⚕️ **Admin chati** | Har bir yozilish "Tasdiqlash / Bekor qilish" tugmalari bilan keladi, bemorga natija avtomatik boradi |
| 📈 **Meta Pixel + Conversions API** | Har bir yozilish → `Schedule` hodisasi. Shaxsiy ma'lumotlar SHA-256 bilan xeshlanadi, Pixel va server bitta `event_id` bilan yuboradi (deduplication) |
| 📊 **Voronka `/stats`** | Reklama havolasi (`t.me/bot?start=fb_uzi`) bo'yicha: botni ochdi → savol berdi → formani ochdi → yozildi → tasdiqlandi |
| 🔁 **CI/CD** | `main`ga push → GitHub Actions testlarni o'tkazadi → serverga SSH orqali deploy |

## Arxitektura

```mermaid
flowchart LR
    U([Bemor]) -->|savol| TG[Telegram]
    U -->|forma| MA[Mini App<br/>HTML + Pixel]
    TG <-->|polling| BOT

    subgraph VPS["Oracle Cloud · Always Free (1 GB RAM)"]
        CADDY[Caddy<br/>HTTPS] --> BOT
        subgraph BOT["bot konteyneri — bitta Python jarayoni"]
            A[aiogram 3<br/>bot + FSM]
            F[FastAPI<br/>Mini App API]
            DB[(SQLite)]
            A --- DB
            F --- DB
        end
    end

    MA -->|HTTPS| CADDY
    A -->|savol| LLM[Gemini API<br/>yoki Ollama]
    BOT -->|Schedule, xeshlangan| META[Meta CAPI]
    MA -->|Schedule, o'sha event_id| META
    BOT -->|yangi yozilish| ADMIN([Admin chati])
```

**Yozilish oqimi:** Mini App → `POST /api/bookings` → `initData` imzosi tekshiriladi → slot bo'shligi tekshiriladi (bazada unikal indeks ham bor) → SQLite → admin chatiga xabar → fonda Meta CAPI → Mini App'da Pixel `Schedule` xuddi shu `event_id` bilan.

**Nega bot va API bitta jarayonda:** server 1 GB RAM; ikkinchi Python konteyneri bilan xotira sarfi deyarli ikki barobar bo'lardi. Bitta jarayonda ular bitta `Bot` obyekti va bazani bo'lishadi (hozir ~175 MB).

## Meta Conversions API

Har bir yozilishda Meta'ga ketadigan `Schedule` hodisasi:

| Maydon | Qiymat |
|---|---|
| `event_id` | `booking-<id>` — Pixel bilan bir xil, shuning uchun Meta ikkalasini bitta hodisa deb sanaydi |
| `action_source` | `website` (Mini App) yoki `chat` (chatda yozilish) |
| `user_data` | telefon (`998901234567` → SHA-256), Telegram ID, ism, mamlakat — **hammasi xeshlangan**; Mini App'da IP, User-Agent va `_fbp` (Meta talabiga ko'ra xeshlanmaydi) |
| `custom_data` | `value` (xizmat narxi), `currency: UZS`, `content_name` |

Token URL'da emas, so'rov tanasida yuboriladi (loglarga tushmaydi). Server xatosida 3 marta urinadi, natija `bookings.capi_status` ga yoziladi.

Events Manager → Test events: server hodisasi Pixel bilan birlashgan (**Deduplicated**), barcha mijoz parametrlari xeshlangan:

![Meta Test events](docs/meta-test-events.png)

## Ishga tushirish

Kerak: Docker + Docker Compose, 80/443 portlari ochiq server, Telegram bot tokeni, Gemini API kaliti. Meta kalitlari ixtiyoriy — bo'sh bo'lsa bot ishlayveradi, faqat Meta'ga hodisa yuborilmaydi.

```bash
git clone https://github.com/SamijonovSardor/klinika-bot.git && cd klinika-bot
cp .env.example .env        # faqat birinchi marta! keyin .env ni nano bilan tahrirlang
nano .env                   # BOT_TOKEN, GEMINI_API_KEY, ADMIN_CHAT_ID, DOMAIN, META_*
docker compose up -d --build
```

`DOMAIN` uchun domen shart emas: `<ip-tire-bilan>.sslip.io` (masalan, `141-144-206-174.sslip.io`) — Caddy unga Let's Encrypt sertifikatini o'zi oladi. `ADMIN_CHAT_ID` ni bilish uchun botga `/myid` yozing.

### Sozlamalar (`.env`)

| O'zgaruvchi | Tavsif |
|---|---|
| `BOT_TOKEN` | @BotFather tokeni |
| `ADMIN_CHAT_ID` | Yozilishlar keladigan chat (shaxsiy yoki guruh) |
| `LLM_PROVIDER` | `gemini` (standart) yoki `ollama` |
| `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_FALLBACK_MODEL` | Asosiy model band bo'lsa (503) zaxira modelga o'tiladi |
| `OLLAMA_URL`, `OLLAMA_MODEL` | Model serverning o'zida (`docker compose --profile local-llm up -d`) |
| `DOMAIN` | Mini App va HTTPS domeni |
| `META_PIXEL_ID`, `META_CAPI_TOKEN` | Events Manager → Dataset → Settings |
| `META_TEST_EVENT_CODE` | Faqat sinov paytida; ishlab chiqarishda bo'sh |

### Buyruqlar

| Buyruq | Kim uchun | Nima qiladi |
|---|---|---|
| `/start` | hamma | Menyu. `/start fb_uzi` — reklama manbasi saqlanadi |
| `/myid` | hamma | Chat ID (admin chatini sozlash uchun) |
| `/cancel` | hamma | Chatdagi yozilishni bekor qilish |
| `/stats`, `/stats 7` | faqat admin chati | Voronka: butun davr yoki oxirgi N kun |

## Testlar va deploy

```bash
docker compose run --rm -v ./tests:/app/tests bot python -m unittest discover -s tests -v
```

17 ta test: `initData` imzosi (soxta, eskirgan, boshqa token), telefon formatlari, Meta'ga ochiq shaxsiy ma'lumot ketmasligi, token URL'da emasligi, xato tokenda qayta urinmaslik, voronka hisobi, ilova importi.

**CI/CD** ([.github/workflows/deploy.yml](.github/workflows/deploy.yml)): `main`ga har push → testlar → [deploy.sh](deploy.sh) serverda `git pull` + `docker compose up -d --build` + sog'liq tekshiruvi. Deploy kaliti serverda **faqat** `deploy.sh` ni ishga tushira oladi (`authorized_keys`: `command="…/deploy.sh",no-pty,no-port-forwarding`) — kalit sizib chiqsa ham serverda shell ochib bo'lmaydi.

## Loyiha tuzilishi

```
app/
  main.py          bot + FastAPI'ni bitta jarayonda ishga tushiradi
  bot.py           menyu, AI savol-javob
  chat_booking.py  chatda yozilish (FSM) va admin tugmalari
  booking.py       yozilish qoidalari: ish vaqti, slotlar, telefon, admin xabari
  webapp.py        Mini App API
  webauth.py       Telegram initData HMAC tekshiruvi
  meta.py          Meta Conversions API
  stats.py         /stats voronka
  llm.py           Gemini / Ollama provayderlari
  prompt.py        tizim prompti (qoidalar + narxlar bazadan)
  db.py            SQLite sxemasi va so'rovlar
  static/index.html  Mini App
seed/              klinika ma'lumotlari va xizmatlar
tests/
```

## Cheklovlar va ongli qarorlar

- **Telegram `fbclid` uzatmaydi.** Reklama bosilishi va yozilish o'rtasidagi aniq bog'liqlik yo'q; Meta foydalanuvchini faqat xeshlangan telefon, Telegram ID va (Mini App'da) `_fbp` orqali taniydi. O'rnini `/start` parametri bo'yicha o'z voronkamiz qoplaydi.
- **Gemini bepul tarifi.** Ba'zan 503 "high demand" qaytaradi yoki kechikadi: har so'rovga 15 s chegara, keyin zaxira modelga o'tish. Odatiy javob 1–5 s, eng yomon holatda ~20 s.
- **Ollama** compose'da tayyor (`--profile local-llm`), lekin bu serverda sinab ko'rilmagan: 1 GB RAM 3B model uchun yetmaydi (kamida 6–8 GB kerak).
- **Suhbat tarixi** xotirada (oxirgi 3 savol-javob), bot qayta ishga tushsa tozalanadi. Savol matnlari bazaga yozilmaydi — faqat voronka hodisasi.
- **Shaxsiy ma'lumotlar.** Ism va telefon SQLite'da saqlanadi. O'zbekiston qonunchiligiga ko'ra fuqarolarning shaxsiy ma'lumotlari O'zbekiston hududidagi serverlarda saqlanishi kerak — haqiqiy klinika uchun mahalliy hosting kerak bo'ladi (demo Oracle Cloud Amsterdam'da).
- **Bitta shifokor modeli.** Har bir xizmatning har bir 30 daqiqalik slotiga bitta bemor; shifokorlar jadvali yo'q.

## Keyingi qadamlar

- **Odoo CRM:** har bir yozilishni XML-RPC orqali lead sifatida yuborish (`booking.create_booking` dagi bitta chaqiruv).
- Qabuldan bir kun oldin bemorga eslatma.
- Admin uchun veb-panel: yozilishlar ro'yxati va voronka grafigi.
- CAPI'da yuborilmay qolgan hodisalarni davriy qayta yuborish.

## Stek

Python 3.12 · aiogram 3 · FastAPI · uvicorn · SQLite (aiosqlite) · httpx · Gemini API / Ollama · Caddy · Docker Compose · GitHub Actions · Oracle Cloud Always Free
