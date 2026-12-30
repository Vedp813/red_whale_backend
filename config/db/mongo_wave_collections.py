from config.db.mongo_db import redwhale_db

reflections_collection = redwhale_db["global_wave_reflections"]
wave_counters_collection = redwhale_db["global_wave_counters"]
media_uploads_collection = redwhale_db["media_uploads_collection"]
deleted_accounts_collection = redwhale_db["deleted_accounts_collection"]
