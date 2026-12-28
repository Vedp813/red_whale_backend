# Red Whale Backend — Render Hosting & APK Guide

FastAPI backend for **Red Whale** with **user-local-timezone daily task unlocks**, streaks, fish coins, optional photo submissions, and zero mandatory Redis/MinIO servers.

---

## 1. Host on Render for Free (~5 Minutes)

### Step A — Create a Free MongoDB Atlas Database
1. Go to https://www.mongodb.com/cloud/atlas/register and create a free **M0** cluster.
2. Under **Database Access**, create a database user (username + password).
3. Under **Network Access**, click **Add IP Address → Allow Access from Anywhere (`0.0.0.0/0`)** so Render can connect.
4. Click **Connect → Drivers** and copy your connection string:
   ```text
   mongodb+srv://<user>:<password>@<cluster>.mongodb.net/?retryWrites=true&w=majority
   ```

### Step B — Copy Your Firebase Credentials as Base64
Run this on your Mac inside `red_whale_backend/`:
```bash
base64 -i config/auth/firebase_credentials.json | tr -d '\n' | pbcopy
```
*(Notice `config/auth/firebase_credentials.json` is `.gitignore`d so your private key is never pushed to GitHub!)*

### Step C — Deploy on Render
1. Push `red_whale_backend` (`https://github.com/Vedp813/red_whale_backend`) to GitHub.
2. Go to https://dashboard.render.com → **New + → Web Service** → connect your GitHub repo.
   - **Runtime**: `Python 3`
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `uvicorn main:app --host 0.0.0.0 --port $PORT`
   - **Instance Type**: `Free`
   - **Health Check Path**: `/health`
3. Under **Environment Variables**, add:
   - `PYTHON_VERSION` = `3.12.8`
   - `ENVIRONMENT` = `production`
   - `MONGODB_URI` = *(your MongoDB Atlas URI from Step A)*
   - `FIREBASE_CREDENTIALS_JSON` = *(paste clipboard from Step B)*
4. Click **Create Web Service**.
5. Once live, open `https://<your-service>.onrender.com/health` in your browser — you should see:
   ```json
   {
     "status": "healthy",
     "detail": "all is well",
     "database": "mongodb",
     "message": "Redwhale's backend is running chakachak"
   }
   ```

---

## 2. Point the Flutter App & Build the `.apk` for Your Friend

1. Update `RedWhale/red_whale/lib/config.dart` with your Render URL:
   ```dart
   const String defaultBaseUrl = 'https://red-whale-backend.onrender.com/api/v1';
   ```
2. Make sure your APK signing key's **SHA-1** fingerprint is added in **Firebase Console → Project Settings (`redwhale-backend`) → Android app (`com.redwhale.app`)** so Google Sign-In works on every Android phone, and download the updated `android/app/google-services.json`.
3. Build the release APK:
   ```bash
   cd ../red_whale
   flutter build apk --release
   ```
4. Share `build/app/outputs/flutter-apk/app-release.apk` with your friend!
