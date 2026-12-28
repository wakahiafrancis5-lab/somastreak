"""Everything you might want to tune about the game lives here."""

XP_PER_MINUTE = 1
PEEK_PRICE = 100           # coins to see someone outside your rooms until midnight (a good day earns about 25)
XP_GOAL = 20
XP_UPLOAD = 15
XP_QUIZ = 2
XP_FINISH_MATERIAL = 10
XP_CHECKPOINT = 10       # first time you pass a checkpoint
XP_QUEST = 10
COINS_CHALLENGE = 20     # for winning a room challenge
COINS_GOAL = 10
COINS_QUEST = 5
SICK_NOTE_EVERY = 7        # a free sick note every N days of streak
MAX_SICK_NOTES = 3
QUIZ_DAILY_XP_CAP = 30     # correct answers per day that still earn XP
UPLOAD_DAILY_XP_CAP = 3

# field is an attribute of DayLog ("opened" counts items). Three are picked per student per day.
QUESTS = [
    {"key": "m25", "text": "Study for 25 minutes", "icon": "⏱️", "target": 25, "field": "minutes"},
    {"key": "m45", "text": "Study for 45 minutes", "icon": "🧠", "target": 45, "field": "minutes"},
    {"key": "open2", "text": "Open 2 different materials", "icon": "📂", "target": 2, "field": "opened"},
    {"key": "quiz5", "text": "Get 5 quiz answers right", "icon": "🎯", "target": 5, "field": "quiz_correct"},
    {"key": "nudge", "text": "Nudge a lazy friend", "icon": "📣", "target": 1, "field": "nudges_sent"},
    {"key": "upload", "text": "Share a past paper or notes", "icon": "📤", "target": 1, "field": "uploads"},
    {"key": "goal", "text": "Hit your daily goal", "icon": "🔥", "target": 1, "field": "goal_hit"},
]

BADGES = [
    {"key": "first", "icon": "🐣", "name": "It Begins", "how": "Hit your goal once"},
    {"key": "s3", "icon": "🔥", "name": "Warming Up", "how": "3-day streak"},
    {"key": "s7", "icon": "🌋", "name": "Whole Week, Who Are You?", "how": "7-day streak"},
    {"key": "s30", "icon": "👑", "name": "Lecturer Is Scared", "how": "30-day streak"},
    {"key": "s100", "icon": "🏛️", "name": "Name a Building After You", "how": "100-day streak"},
    {"key": "h10", "icon": "⏳", "name": "Chair Warmer", "how": "10 hours studied"},
    {"key": "h50", "icon": "🪑", "name": "The Chair Knows You", "how": "50 hours studied"},
    {"key": "share", "icon": "🎁", "name": "Class Hero", "how": "Share your first material"},
    {"key": "share10", "icon": "📦", "name": "Human Photocopier", "how": "Share 10 materials"},
    {"key": "night", "icon": "🦉", "name": "Night Shift", "how": "Hit your goal after 10pm"},
    {"key": "early", "icon": "🌅", "name": "Before the Cocks", "how": "Hit your goal before 8am"},
    {"key": "pact", "icon": "🤝", "name": "Put Money On It", "how": "Survive a room bet"},
]

SHOP = [
    {"key": "sick_note", "name": "Sick note", "price": 40, "icon": "🩹",
     "text": "Saves your streak if you miss a day. Used automatically. Does not work on bets."},
    {"key": "cap", "name": "Graduation cap", "price": 0, "icon": "🎓", "text": "The dream. Free, because hope is free."},
    {"key": "shades", "name": "Exam shades", "price": 60, "icon": "🕶️", "text": "For people who have done the past papers."},
    {"key": "beanie", "name": "7am lecture beanie", "price": 80, "icon": "🧶", "text": "Warm head, cold lecture hall."},
    {"key": "phones", "name": "Do-not-disturb headphones", "price": 120, "icon": "🎧", "text": "Nothing is playing. It is a lifestyle."},
    {"key": "crown", "name": "First class crown", "price": 300, "icon": "👑", "text": "Heavy is the head that has no supps."},
]

# Friends can only send these, so nudges stay funny and never turn into bullying.
NUDGES = [
    "Your books asked about you. I said you moved.",
    "I am studying. I just wanted you to know that.",
    "Close TikTok. Open page one.",
    "Your streak is on life support. Do something.",
    "The bet is still on. My wallet is ready for you.",
    "Even the library Wi-Fi is working harder than you.",
    "Ten minutes. That's all. Then you can go back to being a potato.",
    "I believe in you. Hurry up before I stop.",
]
