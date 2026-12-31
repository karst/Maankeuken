# Maankeuken

Self-hosted recipe book, meal planner and kitchen inventory, in Material 3 Expressive. Dutch and
English. A sibling of [Maanbegroting](https://github.com/karst/maanbegroting).

- **Recipes** per appliance: air fryer, Instant Pot, oven, stove, microwave, raw, deep fry, mix.
- **Import** from TikTok, YouTube, Instagram, Pinterest, recipe sites, photos and text.
- **Meal prep** advice for every recipe: cook ahead or prep raw, and how long both keep.
- **Planning** per week, with batches that feed several days.
- **Groceries** for the week: what the planned meals need, minus what you have.
- **Accounts** for the family: a recipe book for each, and one browser with everyone's recipes.
- **Inventory** from receipts, that goes down when you finish a recipe.

## Run

You only need the compose file and a `.env`. GitHub builds the image for Intel/AMD and ARM.

```sh
mkdir -p ~/docker/maankeuken && cd ~/docker/maankeuken
curl -fsSLO https://raw.githubusercontent.com/karst/maankeuken/main/docker-compose.yml
curl -fsSL https://raw.githubusercontent.com/karst/maankeuken/main/.env.example -o .env
docker compose up -d
```

If the repository is private, copy both files by hand and run `docker login ghcr.io` first.

Then open <http://localhost:8747> and choose a name and password. Do that right away: until then, whoever
opens the app first owns it. From another device you need an HTTPS reverse proxy, as with
Maanbegroting.

Update with `docker compose pull && docker compose up -d`. Do that when a video site stops working:
the image is rebuilt every week with the newest yt-dlp. Your data is in the `app_data` volume.

To build it yourself: `docker build -t ghcr.io/karst/maankeuken .`

## Accounts

The first account is the manager. Others tap **Request an account** on the login page, and can log in
once the manager approves. The Android app shows the manager a notification for that. It asks the
server about every fifteen minutes, and Android can make that longer while the phone is not used.

- Everyone has their own recipe book. A new recipe also appears under **Everyone's**, where others
  can add it to theirs. Changing someone else's recipe makes an own version of it.
- The plan, groceries and pantry belong to a kitchen. Everyone starts with their own; the manager
  can let people share one.
- Under **Settings, Accounts**, the manager can limit tokens per day, week or month. A recipe or
  receipt that the AI reads costs one. Failed downloads, recipes that someone fetched before and
  recipes you write yourself cost nothing.
- Only the manager sees receipts from Maanbegroting.

Upgrading from the version with one password: everything you had belongs to the manager, who is called
**admin** until you change the name in the settings. The password stays the same. A copy of the
database from before the upgrade stays next to it in the volume.

## On your phone

Open the site in Chrome on Android and choose **Install app**. After that Maankeuken is in the share
menu of TikTok, YouTube and Instagram. On an iPhone, copy the link and paste it in the app.

### Android app

There is also a small app on the [releases page](https://github.com/karst/maankeuken/releases), for
Android 13 and newer. It asks for the https address of your server once, and then shows the same
website. You can share links to it, and photos too. New versions of Maankeuken need no new app.

To change the address later, hold the icon of the app and choose **Change address**.

Without a key of your own, every build is signed with a new one, and Android then only installs a
newer version after you remove the old one. You only have to log in again. To avoid that, make a
key once and give it to GitHub:

```sh
keytool -genkeypair -keystore key.p12 -alias maankeuken -keyalg RSA -keysize 3072 -validity 10000
base64 -w0 key.p12 | gh secret set ANDROID_KEYSTORE --repo karst/maankeuken
gh secret set ANDROID_KEYSTORE_PASSWORD --repo karst/maankeuken
```

## What can be imported

| Source | Without AI | With AI |
| --- | --- | --- |
| Recipe sites | Yes | Yes, translated and in metric units |
| Pinterest | When the pin leads to a recipe site | Also from the picture of the pin |
| Videos | When the caption has the ingredients and method, or links to a recipe | Also from subtitles and up to 12 stills |
| Photos | Clearly printed text | Also handwriting, and an estimate from a photo of the dish |
| Receipts | Yes, with text recognition on this machine | Yes, with better names |

Turn AI on with `ANTHROPIC_API_KEY`, or `AI_BASE_URL` and `AI_MODEL` for something like Ollama. A
video in which the recipe is only spoken, without subtitles, cannot be read.

Instagram, and sometimes TikTok, only show videos after a login. Export the cookies of a logged-in
browser to a `cookies.txt` (Netscape format) and copy it into the volume:
`docker compose cp cookies.txt app:/data/cookies.txt`. That file gives access to the account, so
use a spare one. Without it, paste the caption or import screenshots.

## Receipts from Maanbegroting

1. Create a token: `openssl rand -hex 32`.
2. Put it in the `.env` of Maanbegroting as `KITCHEN_TOKEN`, and here as `MAANBEGROTING_TOKEN`.
3. Set `MAANBEGROTING_URL` to its https address, and restart both with `docker compose up -d`.

Receipts that you confirm in Maanbegroting then wait under **Inventory**. Maankeuken only gets the
shop, the date and the products.

## How long food keeps

The days come from fixed rules in `backend/storage.py`, never from the AI:

- cooked: 2 days in the fridge and 3 months in the freezer, as the Voedingscentrum advises. In the
  settings you can choose 3 days, from the American guidance of 3 to 4;
- raw: 1 day for poultry, minced meat and fish, 3 for whole cuts of meat, the short end of the
  guidance on [foodsafety.gov](https://www.foodsafety.gov/food-safety-charts/cold-food-storage-charts).
  Days for cut vegetables and fruit are estimates of quality.

How good a dish still is after reheating is an estimate. The date on the package always comes first.

## Develop

Needs Python 3.13, Node 22, ffmpeg, and Tesseract with Dutch and English.

```sh
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest
uvicorn backend.main:create_app --factory --reload
```

The website, in a second terminal:

```sh
cd frontend
npm ci
npm run dev
```

| Path | Contents |
| --- | --- |
| `backend/foods.py` | Which names are the same food, and how amounts convert |
| `backend/storage.py` | Meal prep advice |
| `backend/auth.py`, `accounts.py` | Logging in; tokens and shared kitchens |
| `backend/shopping.py` | Shopping list, stock and leftovers |
| `backend/importer.py` | From link, text or photos to a recipe |
| `backend/video.py`, `page.py`, `web.py` | Fetching videos and pages |
| `backend/receipts.py` | Reading receipts |
| `backend/ai.py` | Claude, or anything with the OpenAI chat API |
| `backend/db.py` | Database and its versions |
| `backend/main.py` | Endpoints |
| `android/` | The Android app; `build.sh` makes it |
| `frontend/src/` | React app; texts are in `i18n.ts` |
