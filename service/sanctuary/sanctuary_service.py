"""
Fish Coin Ocean Sanctuary Economy Service (v2.0):
  1. Streak Buoy Shield (`5 Fish Coins`, max 2 active buoys)
  2. Ocean Depth Themes (`10–25 Fish Coins`: Sunlight Coral, Kelp Forest, Bioluminescent Abyss, Aurora Arctic)
  3. Reef Companions (`15 Fish Coins`: Sea Turtle, Manta Ray, Sea Otter)
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import HTTPException, status

from config.db.mongo_users_collection import users_collection
from service.auth.login import handle_user_login_and_registration

MAX_ACTIVE_BUOY_SHIELDS = 2
BUOY_SHIELD_COST = 5

OCEAN_THEMES_CATALOG: Dict[str, Dict[str, Any]] = {
    "classic_deep": {"id": "classic_deep", "name": "Classic Deep Ocean", "cost": 0},
    "sunlight_coral": {"id": "sunlight_coral", "name": "Sunlight Coral", "cost": 10},
    "kelp_forest": {"id": "kelp_forest", "name": "Kelp Forest", "cost": 15},
    "bioluminescent_abyss": {"id": "bioluminescent_abyss", "name": "Bioluminescent Abyss", "cost": 20},
    "aurora_arctic": {"id": "aurora_arctic", "name": "Aurora Arctic", "cost": 25},
}

REEF_COMPANIONS_CATALOG: Dict[str, Dict[str, Any]] = {
    "sea_turtle": {"id": "sea_turtle", "name": "Friendly Sea Turtle", "cost": 15},
    "manta_ray": {"id": "manta_ray", "name": "Gentle Manta Ray", "cost": 15},
    "sea_otter": {"id": "sea_otter", "name": "Playful Sea Otter", "cost": 15},
}


async def get_sanctuary_state(
    user_data: Dict[str, Any],
    tz_offset_minutes: Optional[int] = None,
    tz_name: Optional[str] = None,
) -> Dict[str, Any]:
    user = await handle_user_login_and_registration(
        user_data,
        tz_offset_minutes=tz_offset_minutes,
        tz_name=tz_name,
    )
    return {
        "fish_coins": int(user.get("fish_coins", 0)),
        "buoy_shields": int(user.get("buoy_shields", 0)),
        "max_buoy_shields": MAX_ACTIVE_BUOY_SHIELDS,
        "buoy_shield_cost": BUOY_SHIELD_COST,
        "unlocked_themes": list(user.get("unlocked_themes") or ["classic_deep"]),
        "active_theme": user.get("active_theme") or "classic_deep",
        "unlocked_companions": list(user.get("unlocked_companions") or []),
        "active_companion": user.get("active_companion"),
        "themes_catalog": list(OCEAN_THEMES_CATALOG.values()),
        "companions_catalog": list(REEF_COMPANIONS_CATALOG.values()),
    }


async def unlock_sanctuary_item(
    user_data: Dict[str, Any],
    item_type: str,
    item_id: str,
    tz_offset_minutes: Optional[int] = None,
    tz_name: Optional[str] = None,
) -> Dict[str, Any]:
    user = await handle_user_login_and_registration(
        user_data,
        tz_offset_minutes=tz_offset_minutes,
        tz_name=tz_name,
    )
    uid = user["uid"]
    coins = int(user.get("fish_coins", 0))

    if item_type == "buoy_shield":
        shields = int(user.get("buoy_shields", 0))
        if shields >= MAX_ACTIVE_BUOY_SHIELDS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="You already have the maximum of 2 active Streak Buoy Shields.",
            )
        if coins < BUOY_SHIELD_COST:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Need {BUOY_SHIELD_COST} Fish Coins to unlock a Streak Buoy Shield.",
            )
        new_coins = coins - BUOY_SHIELD_COST
        new_shields = shields + 1
        await users_collection.update_one(
            {"uid": uid},
            {"$set": {"fish_coins": new_coins, "buoy_shields": new_shields}},
        )
        user["fish_coins"] = new_coins
        user["buoy_shields"] = new_shields
        return user

    if item_type == "theme":
        theme_entry = OCEAN_THEMES_CATALOG.get(item_id)
        if not theme_entry:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown Ocean Depth Theme.")
        unlocked = list(user.get("unlocked_themes") or ["classic_deep"])
        if item_id in unlocked:
            await users_collection.update_one({"uid": uid}, {"$set": {"active_theme": item_id}})
            user["active_theme"] = item_id
            return user

        cost = int(theme_entry["cost"])
        if coins < cost:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Need {cost} Fish Coins to unlock {theme_entry['name']}.",
            )
        unlocked.append(item_id)
        new_coins = coins - cost
        await users_collection.update_one(
            {"uid": uid},
            {
                "$set": {
                    "fish_coins": new_coins,
                    "unlocked_themes": unlocked,
                    "active_theme": item_id,
                }
            },
        )
        user["fish_coins"] = new_coins
        user["unlocked_themes"] = unlocked
        user["active_theme"] = item_id
        return user

    if item_type == "companion":
        comp_entry = REEF_COMPANIONS_CATALOG.get(item_id)
        if not comp_entry:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown Reef Companion.")
        unlocked_comp = list(user.get("unlocked_companions") or [])
        if item_id in unlocked_comp:
            await users_collection.update_one({"uid": uid}, {"$set": {"active_companion": item_id}})
            user["active_companion"] = item_id
            return user

        cost = int(comp_entry["cost"])
        if coins < cost:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Need {cost} Fish Coins to invite {comp_entry['name']}.",
            )
        unlocked_comp.append(item_id)
        new_coins = coins - cost
        await users_collection.update_one(
            {"uid": uid},
            {
                "$set": {
                    "fish_coins": new_coins,
                    "unlocked_companions": unlocked_comp,
                    "active_companion": item_id,
                }
            },
        )
        user["fish_coins"] = new_coins
        user["unlocked_companions"] = unlocked_comp
        user["active_companion"] = item_id
        return user

    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported sanctuary item_type.")


async def equip_sanctuary_item(
    user_data: Dict[str, Any],
    item_type: str,
    item_id: Optional[str],
    tz_offset_minutes: Optional[int] = None,
    tz_name: Optional[str] = None,
) -> Dict[str, Any]:
    user = await handle_user_login_and_registration(
        user_data,
        tz_offset_minutes=tz_offset_minutes,
        tz_name=tz_name,
    )
    uid = user["uid"]

    if item_type == "theme":
        unlocked = list(user.get("unlocked_themes") or ["classic_deep"])
        if not item_id or item_id not in unlocked:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Theme is not unlocked yet.")
        await users_collection.update_one({"uid": uid}, {"$set": {"active_theme": item_id}})
        user["active_theme"] = item_id
        return user

    if item_type == "companion":
        if not item_id or item_id == "none":
            await users_collection.update_one({"uid": uid}, {"$set": {"active_companion": None}})
            user["active_companion"] = None
            return user
        unlocked_comp = list(user.get("unlocked_companions") or [])
        if item_id not in unlocked_comp:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Companion is not unlocked yet.")
        await users_collection.update_one({"uid": uid}, {"$set": {"active_companion": item_id}})
        user["active_companion"] = item_id
        return user

    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported sanctuary item_type.")
