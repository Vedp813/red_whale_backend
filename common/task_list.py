"""
Daily Quest Catalog (v2.0):
Every calendar date deterministically maps to a shared global wave entry containing:
  - `task`: Primary real-world mindful quest ("Title: Description")
  - `gentle_task`: Compassionate weather-proof / indoor / low-mobility alternative ("Title: Description")
  - `seed_reflections`: Warm moderated seed reflections so the very first explorer at 12:00 AM feels human warmth
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List

QUEST_CATALOG: List[Dict[str, Any]] = [
    {
        "id": 0,
        "task": "Call an old friend or family member: Spend at least 10 minutes catching up via phone or video call. Reminisce about a shared memory or simply hear how their week is going.",
        "gentle_task": "Send a warm voice note or text: Reach out to someone you care about with a two-sentence voice memo or text sharing a favorite memory of them.",
        "seed_reflections": [
            "Called my cousin after six months and we laughed within thirty seconds.",
            "Sent a voice note to my college roommate while making tea.",
            "Hearing my grandmother's voice slowed my whole evening down.",
        ],
    },
    {
        "id": 1,
        "task": "Unplugged nature walk: Take a 20-minute walk in a park or tree-lined street without headphones. Notice five living details — a leaf pattern, a bird call, shifting clouds.",
        "gentle_task": "Window sky & sound pause: Sit comfortably by a window for 5 minutes with a warm drink and notice three subtle sounds and textures outside.",
        "seed_reflections": [
            "Left my earbuds at home and finally heard the wind through the oaks.",
            "Rainy outside so I watched raindrops race down the window with hot ginger tea.",
            "Spotted two hummingbirds hovering near a balcony planter.",
        ],
    },
    {
        "id": 2,
        "task": "Visit a new local corner: Step into a café, bakery, or small shop you usually walk past and try something simple you have never ordered before.",
        "gentle_task": "Mindful kitchen tasting: Brew a tea, coffee, or spice blend at home slowly, paying full attention to its aroma, warmth, and first three sips.",
        "seed_reflections": [
            "Tried cardamom chai at the tiny bakery two blocks over — pure comfort.",
            "Brewed peppermint tea slowly without looking at a single screen.",
            "Chatted briefly with the baker about sourdough and walked home smiling.",
        ],
    },
    {
        "id": 3,
        "task": "15-minute breath sanctuary: Find a quiet bench or sunlit corner for 15 minutes of unhurried breath awareness, letting passing thoughts drift by like clouds.",
        "gentle_task": "5-minute reclined belly breathing: Lie down or rest back comfortably, place one hand on your chest, and take 20 slow, unhurried breaths.",
        "seed_reflections": [
            "My shoulders dropped two inches by minute five.",
            "Used the gentle reclined breathing after a long shift — slept so peacefully.",
            "Amazing how loud silence feels at first, then how comforting.",
        ],
    },
    {
        "id": 4,
        "task": "Analog puzzle break: Solve a crossword, Sudoku, or paper logic puzzle with a pen instead of scrolling between tasks.",
        "gentle_task": "Three-word memory sketch: Doodle a tiny object on your desk on scrap paper — no artistic pressure, just playful lines for 5 minutes.",
        "seed_reflections": [
            "Finished half a newspaper crossword over lunch and felt genuinely refreshed.",
            "Sketched my chipped coffee mug and noticed curves I never saw before.",
            "Way calmer than doomscrolling during my afternoon break.",
        ],
    },
    {
        "id": 5,
        "task": "Playful rhythm or melody: Spend 15 minutes playing an instrument, humming a new tune, or learning one short dance step just for the joy of movement.",
        "gentle_task": "Eyes-closed full-song listen: Put on one instrumental piece from start to finish with your eyes closed, following a single instrument throughout.",
        "seed_reflections": [
            "Dusted off my acoustic guitar for three chords and my fingers remembered!",
            "Listened to a cello piece in the dark with eyes closed — goosebumps.",
            "Danced around the kitchen while pasta water boiled.",
        ],
    },
    {
        "id": 6,
        "task": "Lighten your space & give: Gather three clean items — books, jackets, or household goods — into a donation bag for a local shelter or neighbor.",
        "gentle_task": "One-drawer calm reset: Clear and neatly arrange a single small drawer, nightstand, or backpack pocket right where you are.",
        "seed_reflections": [
            "Set aside two novels for the neighborhood little free library.",
            "Cleared my nightstand clutter in four minutes — instant visual peace.",
            "Passed along a warm fleece coat I hadn't worn all winter.",
        ],
    },
    {
        "id": 7,
        "task": "Specific gratitude note: Message someone you appreciate and name one specific moment where their kindness helped you.",
        "gentle_task": "Private appreciation card: Write three sentences on paper thanking someone in your life — keep it or photograph it to send whenever ready.",
        "seed_reflections": [
            "Thanked a coworker who covered for me last month and it made her whole day.",
            "Wrote a thank-you note to my older sister.",
            "Small honest words carry so much weight.",
        ],
    },
    {
        "id": 8,
        "task": "Two-sentence field poem: Step outside for ten minutes and write a tiny two-sentence observation about the light, air, or street life around you.",
        "gentle_task": "Cozy room haiku: Capture the quietest detail in your room right now — a lamp glow, rain on glass, a sleeping pet — in three short lines.",
        "seed_reflections": [
            "Wrote three lines about streetlights reflecting on wet pavement.",
            "Captured my cat curled up in a patch of afternoon sun.",
            "Writing tiny observations makes ordinary evenings feel cinematic.",
        ],
    },
    {
        "id": 9,
        "task": "Evening sky watch: Step outdoors after sunset for 10 minutes to trace the moon, planets, or shifting twilight gradient without checking your phone.",
        "gentle_task": "Dim-light lantern wind-down: Turn off bright overhead lights for 15 minutes, sit beside a single soft lamp, and let your eyes rest.",
        "seed_reflections": [
            "Caught Venus shining right above the western roofline.",
            "Cloudy night here, so dimmed every room light and felt instant calm.",
            "Ten quiet minutes under the night sky puts tiny worries in perspective.",
        ],
    },
    {
        "id": 10,
        "task": "Gentle full-body stretch: Unroll a mat or towel for 15 minutes of slow yoga flows, neck rolls, and hamstring stretches.",
        "gentle_task": "Seated shoulder & wrist release: Slowly roll your shoulders, stretch your wrists, and unclench your jaw while seated comfortably.",
        "seed_reflections": [
            "Didn't realize how tight my upper back was until the third stretch.",
            "Did the seated wrist and neck release right at my desk — huge relief.",
            "Slow breathing with gentle forward folds felt wonderful.",
        ],
    },
    {
        "id": 11,
        "task": "Curiosity rabbit-hole: Watch or read one short explainer on a natural phenomenon — ocean currents, fungi networks, or star formation — and jot one wonder.",
        "gentle_task": "One curious question: Think of one everyday thing you take for granted (how clouds float, how whales sing) and read a 3-minute answer.",
        "seed_reflections": [
            "Learned humpback whale songs travel thousands of miles underwater!",
            "Read about bioluminescent deep-sea jellyfish — nature is unreal.",
            "Felt like being a curious kid in science class again.",
        ],
    },
    {
        "id": 12,
        "task": "Three genuine compliments: Offer three sincere, specific compliments today — to a barista, a neighbor, a friend, or a teammate.",
        "gentle_task": "Kindness inward & outward: Write one kind truth to yourself and send one warm encouragement to a friend online.",
        "seed_reflections": [
            "Complimented the crossing guard's cheerful energy and got the biggest grin.",
            "Sent an encouraging note to a friend studying for exams.",
            "Looking for things to praise shifts your whole lens on people.",
        ],
    },
    {
        "id": 13,
        "task": "Neighborhood detour: Walk one block or path you have never taken before and notice an architectural detail, garden, or mural.",
        "gentle_task": "Virtual street-view wander: Drop into a coastal village or mountain trail on a map for 5 minutes and notice the colors of a distant place.",
        "seed_reflections": [
            "Found a hidden mosaic staircase three streets from my apartment!",
            "Explored a tiny fishing harbor in Norway from bed while recovering from a cold.",
            "Novelty was hiding five minutes from my front door.",
        ],
    },
    {
        "id": 14,
        "task": "Unhurried shared break: Invite a coworker, classmate, or housemate for a 15-minute tea or walk where you focus completely on listening.",
        "gentle_task": "Thoughtful check-in question: Ask someone close to you 'What has been giving you energy lately?' and listen warmly to their answer.",
        "seed_reflections": [
            "Had tea on the porch with my neighbor without phones on the table.",
            "Asked my partner what gave him energy this week — sparked a lovely talk.",
            "Listening without rushing to reply feels like a superpower.",
        ],
    },
    {
        "id": 15,
        "task": "Cook or assemble from scratch: Prepare a colorful meal or snack from a cuisine you love, savoring the chopping, sizzling, and plating.",
        "gentle_task": "Artful simple plate: Arrange whatever snack or fruit you already have onto a clean plate nicely and eat it seated without screens.",
        "seed_reflections": [
            "Made lemon garlic pasta from scratch while listening to jazz.",
            "Sliced an apple with cinnamon on a real ceramic plate and ate offline.",
            "Cooking slowly turned dinner prep from a chore into therapy.",
        ],
    },
    {
        "id": 16,
        "task": "Tend something green: Water a houseplant, wipe dust off its leaves, repot an herb, or admire bark and moss on a nearby tree.",
        "gentle_task": "Close-up nature texture: Look closely at a piece of fruit, a wooden tabletop grain, or a small leaf indoors for two quiet minutes.",
        "seed_reflections": [
            "Wiped the leaves on my pothos and spotted three tiny new shoots!",
            "Traced the rings in my wooden desk — decades of growth right there.",
            "Caring for plants quietly grounds my whole morning.",
        ],
    },
    {
        "id": 17,
        "task": "4-2-6 paced ocean breath: Step into fresh air and practice 5 minutes of ocean-wave breathing — inhale 4s, pause 2s, exhale slowly for 6s.",
        "gentle_task": "Three-minute sigh reset: Wherever you are sitting, take 10 physiological sighs (double inhale through nose, long slow exhale).",
        "seed_reflections": [
            "That 6-second exhale melted my post-work tension right away.",
            "Did ten slow sighs before bed — heart rate noticeably calmed down.",
            "Simple breathwork works faster than anything else.",
        ],
    },
    {
        "id": 18,
        "task": "Paper book chapter: Read 15 pages of a physical book or long-form essay in a cozy chair with your phone placed in another room.",
        "gentle_task": "Two offline pages: Read even two pages of a favorite book, poem, or magazine article slowly without checking notifications.",
        "seed_reflections": [
            "Leaving my phone in the hallway made reading feel effortless again.",
            "Read two poems before sleep instead of checking news.",
            "Got completely absorbed in a novel I'd left on the shelf for months.",
        ],
    },
    {
        "id": 19,
        "task": "Quiet helpfulness: Do one unannounced helpful act today — return a stray cart, hold a door patiently, or tidy a shared space.",
        "gentle_task": "Digital kindness cleanup: Leave a thoughtful review for a small creator, author, or local spot you genuinely appreciate.",
        "seed_reflections": [
            "Tidied the shared office coffee station quietly before anyone arrived.",
            "Left a heartfelt review for our neighborhood noodle shop.",
            "Secret small kindnesses feel unexpectedly joyful.",
        ],
    },
    {
        "id": 20,
        "task": "Golden-hour light walk: Step outside during morning or late-afternoon light for 15 minutes and watch how shadows stretch across buildings and trees.",
        "gentle_task": "Sunbeam or lamp warmth: Rest your hands in a patch of window sunlight or beside a warm mug for three peaceful minutes.",
        "seed_reflections": [
            "Caught golden hour hitting the brick buildings — warm amber everywhere.",
            "Overcast day, so held a hot ceramic mug with both hands in silence.",
            "Light changes everything when you actually pause to look.",
        ],
    },
    {
        "id": 21,
        "task": "Family story prompt: Ask an older relative or loved one a question about their younger years (e.g., their favorite childhood summer).",
        "gentle_task": "Record a favorite memory: Write down one vivid childhood memory of your own — sights, smells, and sounds — so you never forget it.",
        "seed_reflections": [
            "My dad told me how he learned to ride a bicycle in 1978!",
            "Jotted down summers at my grandparents' porch with mango slices.",
            "Every person carries a whole library of stories waiting to be asked.",
        ],
    },
    {
        "id": 22,
        "task": "Five phrases in a new tongue: Learn how to say hello, thank you, beautiful day, water, and friend in a language you don't speak.",
        "gentle_task": "One favorite word origin: Look up the etymology of a word you love (like 'serendipity' or 'halcyon') and savor its story.",
        "seed_reflections": [
            "Practiced five Japanese phrases aloud while walking home!",
            "Learned 'halcyon' comes from a mythical bird that calmed ocean waves.",
            "Learning tiny pieces of language wakes up a playful part of the brain.",
        ],
    },
    {
        "id": 23,
        "task": "Fresh-air motion: Go for a relaxed bike spin, brisk stroll, or stair climb that gets your heart beating gently in open air.",
        "gentle_task": "Gentle ankle & spine wakeup: Stand or sit tall, circle your ankles ten times each way, and reach both arms overhead with a deep breath.",
        "seed_reflections": [
            "Took my bike along the river path for twenty breezy minutes.",
            "Stretched tall beside my bed during a rainy afternoon — felt great.",
            "Movement doesn't have to be intense to clear the fog.",
        ],
    },
    {
        "id": 24,
        "task": "Three tiny anchors of gratitude: Write down three ordinary things that went right today — warm water, a green light, a kind smile — and why.",
        "gentle_task": "One good thing right now: Name one physical comfort you are experiencing in this exact second — a soft blanket, clean air, steady breath.",
        "seed_reflections": [
            "Grateful for clean rain, fresh laundry, and a friend's funny voice memo.",
            "Named the warmth of my wool socks after a chilly commute.",
            "Specific tiny gratitudes hit way deeper than generic ones.",
        ],
    },
    {
        "id": 25,
        "task": "Teach an imaginary student: Learn one crisp 5-minute concept in astronomy, history, or music and explain it out loud in your own words.",
        "gentle_task": "Recall three cool facts: Quietly recall three favorite things you know about a topic you love without searching online.",
        "seed_reflections": [
            "Explained how tides follow the moon's orbit out loud while making toast!",
            "Recalled three facts about blue whales — their hearts weigh 400 pounds.",
            "Explaining an idea out loud shows you what really clicked.",
        ],
    },
    {
        "id": 26,
        "task": "Unexpected small treat: Pick up an extra mandarin, flower stem, pastry, or coffee for a friend, roommate, or colleague.",
        "gentle_task": "Share a song that fits: Send one peaceful song to a friend with a short note saying 'Thought you might enjoy this today.'",
        "seed_reflections": [
            "Brought a warm croissant to my roommate and her face lit up.",
            "Shared an acoustic piano track with a friend having a busy week.",
            "Generosity costs pennies when it's thoughtful.",
        ],
    },
    {
        "id": 27,
        "task": "Beginner's hands: Try a tiny physical skill for 15 minutes — folding paper origami, juggling two oranges, whistling, or tying a sailor's knot.",
        "gentle_task": "Non-dominant hand experiment: Brush your teeth, stir your drink, or write your name slowly using your non-dominant hand with full focus.",
        "seed_reflections": [
            "Folded a slightly crooked paper crane from a receipt and loved it!",
            "Wrote my name left-handed — total mindfulness because you have to focus.",
            "Being playful and clumsy at something new is freeing.",
        ],
    },
    {
        "id": 28,
        "task": "Soundtrack from afar: Listen to two songs from another country or era while sitting outside or walking, reading the translated lyrics.",
        "gentle_task": "Ocean ambient escape: Close your eyes for 4 minutes listening to gentle rain or ocean surf, imagining waves rolling up a quiet shore.",
        "seed_reflections": [
            "Listened to Brazilian bossa nova on my evening walk — instant warmth.",
            "Four minutes of ocean surf sounds turned my bedroom into a sanctuary.",
            "Music carries whole worlds across borders.",
        ],
    },
    {
        "id": 29,
        "task": "Handcrafted token: Fold a bookmark, sketch a postcard, or braid a small cord — creating something tangible with your hands.",
        "gentle_task": "Press a leaf or tidy one surface: Smooth and arrange your workspace or place a fallen leaf inside a favorite book.",
        "seed_reflections": [
            "Made a watercolor bookmark on scrap cardstock in ten minutes.",
            "Pressed a bright red maple leaf into my journal.",
            "Touching paper instead of glass feels grounding.",
        ],
    },
    {
        "id": 30,
        "task": "Observe local wildlife quietly: Sit still near trees, water, or a garden for 10 minutes watching birds, squirrels, or insects go about their day.",
        "gentle_task": "Cloud & light drift: Watch clouds or tree branches sway outside your window for 4 unhurried minutes without naming or judging.",
        "seed_reflections": [
            "Watched a sparrow hop between puddles for ten peaceful minutes.",
            "Watched silver clouds drift past my fourth-floor window.",
            "The natural world moves at such a sane pace.",
        ],
    },
    {
        "id": 31,
        "task": "20-minute screen-free twilight: Put every screen on airplane mode for 20 minutes tonight — sit with soft music, tea, or quiet reflection.",
        "gentle_task": "10-minute phone-down pause: Place your phone face-down across the room for 10 minutes right after completing this wave.",
        "seed_reflections": [
            "Best twenty minutes of my entire Tuesday.",
            "Put my phone across the room and actually heard the house settle.",
            "My mind stopped racing within minutes.",
        ],
    },
    {
        "id": 32,
        "task": "Friendly board or card round: Play a quick round of chess, cards, tic-tac-toe, or word association with someone nearby (or on paper).",
        "gentle_task": "Alphabet calm game: Slowly name one peaceful ocean or nature word from A to Z (Anchor, Breeze, Coral…) at an unhurried pace.",
        "seed_reflections": [
            "Played two rounds of cards with my kid brother after dinner!",
            "Did the A-to-Z ocean words in bed and fell asleep around 'Q'.",
            "Playfulness is mindfulness in disguise.",
        ],
    },
    {
        "id": 33,
        "task": "Care package or pantry drop: Set aside non-perishable snacks, water, or toiletries for a community fridge, food bank, or person in need.",
        "gentle_task": "Warm wish meditation: Spend 3 quiet minutes sending silent goodwill to three people — someone you love, a stranger you saw recently, and yourself.",
        "seed_reflections": [
            "Dropped canned soup and granola bars at our neighborhood pantry box.",
            "Practiced the three-person goodwill pause — left my chest feeling lighter.",
            "Connecting to something bigger than our to-do list changes everything.",
        ],
    },
]

# Legacy backward-compatible dict mapping int -> primary task string
TASK_LIST: Dict[int, str] = {entry["id"]: entry["task"] for entry in QUEST_CATALOG}

_EPOCH_ANCHOR = date(2026, 1, 1)


def quest_for_local_date(target_date: date) -> Dict[str, Any]:
    """Deterministically maps any calendar date to a shared global daily quest pair."""
    day_index = (target_date - _EPOCH_ANCHOR).days % len(QUEST_CATALOG)
    entry = QUEST_CATALOG[day_index]
    return {
        "quest_date": target_date.isoformat(),
        "task_id": entry["id"],
        "task": entry["task"],
        "gentle_task": entry["gentle_task"],
        "seed_reflections": list(entry["seed_reflections"]),
    }
