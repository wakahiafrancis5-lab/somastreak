"""
Everything Korongo the marabou stork says.

Each line is (tone, text). say() skips lines this student has heard lately and avoids using the
same tone twice in a row, so he sounds different every visit. Add your own lines anywhere below.

Tones:  dry (sarcastic)  drama (the world is ending)  hype (your biggest fan)
        soft (kind, slightly guilt-tripping)  auntie (you know the one)  coach (short orders)
Words you can use: {name} {left} {goal} {streak} {day} {gone} {unit} {days}, and in peek_* {them} {price} {short}
"""
import random
import zlib

from django.utils import timezone

LINES = {
    # ---------- first visit ever ----------
    "new": [
        ("hype", "{name}! Fresh start, clean timer, zero regrets. Let's ruin some past papers."),
        ("dry", "So you're the new one. I'm Korongo. I count your minutes and I judge."),
        ("auntie", "Welcome, {name}. Have you eaten? Good. Now open a book."),
        ("coach", "Day one. {goal}. Start now, thank yourself at exam time."),
    ],
    # ---------- back after some days ----------
    "away": [
        ("dry", "{gone} days, {name}. I assumed you'd graduated."),
        ("drama", "You're ALIVE! I had started writing the eulogy. It was short."),
        ("soft", "I kept your seat warm for {gone} days. It's okay. Just sit."),
        ("auntie", "{gone} days, no call, no message. And your books are here crying."),
        ("coach", "Forget the {gone} days. Today: {left}. Go."),
        ("dry", "Look what the exam season dragged in."),
        ("hype", "The comeback starts today. I'm getting the music ready."),
    ],
    "long_gone": [
        ("dry", "{gone} days. I've been talking to the empty chair. It listens better than you."),
        ("drama", "{gone} DAYS. I sold your desk. I named the spider in your notes."),
        ("soft", "It's been {gone} days. No lecture from me. Ten minutes and we're friends again."),
        ("auntie", "{gone} days! Even the neighbour's child has finished your syllabus."),
        ("coach", "{gone} days out. Doesn't matter. One page. Now."),
    ],
    # ---------- nothing studied yet today ----------
    "dawn": [
        ("dry", "It's still dark and you're here, {name}? Either discipline or an exam."),
        ("hype", "Before the sun! You're terrifying and I love it."),
        ("soft", "Quiet house, quiet phone. This is the best hour. Use it."),
        ("auntie", "Up already? This one will buy their mother a house."),
        ("coach", "Everyone's asleep. Get ahead."),
        ("dry", "Early bird gets the degree. I would know, I'm a bird."),
    ],
    "morning": [
        ("dry", "Hello {name}. That degree won't earn itself."),
        ("auntie", "Morning, {name}. Tea first, then page one. In that order. Quickly."),
        ("dry", "Your future employer just asked how today is going. What do I say?"),
        ("hype", "New day, {name}! Yesterday can't touch you. Open something."),
        ("coach", "{goal}. If you start now you're free by lunch. Probably."),
        ("soft", "No rush. Just one page before the day gets loud."),
        ("drama", "The timer says zero. ZERO. I can hear it echoing."),
        ("dry", "You came by choice? Let me sit down."),
        ("auntie", "I told everyone you're serious this semester. Don't embarrass me."),
        ("coach", "Phone down. Book up. Begin."),
        ("hype", "I had a dream you got a first class. Let's not make me a liar."),
    ],
    "afternoon": [
        ("dry", "Half the day is gone and your timer says zero. Just observing."),
        ("auntie", "Lunch was lovely, I'm sure. Now, the notes."),
        ("dry", "The semester is moving, {name}. You are not."),
        ("drama", "I've been standing here since morning. On one leg. For YOU."),
        ("soft", "Sleepy hour, I know. Try ten minutes. You can stop after ten."),
        ("coach", "Afternoon slump is a myth lazy people invented. {left}. Go."),
        ("hype", "Plenty of day left! Most legends start at about this time. I checked. Kind of."),
        ("dry", "Nice of you to drop by. The notes were starting to think it was personal."),
        ("auntie", "You're resting? From what?"),
        ("coach", "One topic before evening. Pick it. Open it."),
    ],
    "evening": [
        ("dry", "The sun has set on your excuses, {name}."),
        ("auntie", "Supper can wait. Actually no, eat. Then come straight back."),
        ("hype", "Evening shift! {left} and the day still counts."),
        ("soft", "Long day? Same. Let's do a small, honest bit together."),
        ("drama", "The day is slipping away and it's looking right at you."),
        ("coach", "{left} left. Start before the series starts."),
        ("dry", "Zero minutes. But I'm sure the group chat was very educational."),
        ("auntie", "The lights are on, the food is hot, the book is closed. Explain."),
        ("coach", "Two sittings. One before supper, one after. Move."),
    ],
    "night": [
        ("dry", "I thought you were going to laze around all day long. Anyway, let's save the semester."),
        ("dry", "NOW you remember school. Sit down, {name}, we have work to do."),
        ("drama", "The day is DYING, {name}. {left} and we can still bring it back."),
        ("soft", "It's late and you still came. That counts for something. Let's read."),
        ("coach", "{left}. No speeches. Open the notes."),
        ("auntie", "All day I said nothing. I'm still saying nothing. I'm just looking at you."),
        ("dry", "Oh look who it is. {left} between you and a clean conscience."),
        ("hype", "Last-minute heroes are still heroes. Cape on, {name}!"),
        ("drama", "Midnight is coming and it does not negotiate."),
        ("soft", "We don't talk about today. We just open the notes and move."),
    ],
    "midnight": [
        ("dry", "It's past midnight. New day though, so technically you're early."),
        ("auntie", "Studying at this hour? Fine. But promise me you'll sleep."),
        ("soft", "Only you, me and the fridge are awake. Short session, then bed."),
        ("coach", "Twenty good minutes. Then sleep. Tired brains don't save files."),
        ("drama", "The night is dark and full of unsolved tutorial questions."),
    ],
    "sunday": [
        ("auntie", "It's Sunday, {name}. Pray, eat, revise."),
        ("dry", "Sunday is for rest. After {left} of reading."),
        ("soft", "Easy Sunday. Tea, a blanket, and just a little bit of notes."),
        ("coach", "Win Sunday and Monday can't scare you."),
        ("drama", "Monday is standing right outside. I can see its shoes under the door."),
    ],
    "friday": [
        ("dry", "Friday plans? Yes: {left} with me, then you may leave."),
        ("hype", "Finish {left} now and dance with a clear conscience tonight!"),
        ("auntie", "They're going out. You're going up. Sit."),
        ("coach", "Work first. Weekend second. {left}."),
        ("soft", "Do a bit now. Saturday you will be so grateful."),
    ],
    "exam": [
        ("dry", "{unit} is {days}. I'm not panicking. Are you panicking?"),
        ("coach", "{unit}: {days}. Past papers. Now."),
        ("drama", "{unit} is {days} and it has been asking for you BY NAME."),
        ("soft", "{unit} is {days}. You have time. Not a lot, but enough if we start."),
        ("auntie", "{unit} is {days} and you're relaxed like the examiner is your uncle."),
        ("hype", "{unit} is {days}. Let's walk in there and be a problem."),
    ],
    # ---------- some progress ----------
    "going": [
        ("hype", "You started! That's the hard part. {left} to go."),
        ("dry", "Don't look at your phone. Unless this is your phone. Then keep looking."),
        ("dry", "{left} left. That's a couple of matatu rides."),
        ("dry", "I'm not saying I'm proud. I'm saying keep going."),
        ("auntie", "Look at you, {name}, behaving like a whole graduate."),
        ("coach", "Good. Don't stop. {left}."),
        ("soft", "Steady is better than fast. You're doing fine."),
        ("drama", "You've begun. The syllabus has started sweating."),
        ("hype", "Look at that bar move! Give me more of that."),
        ("auntie", "I may tell people about you after all."),
        ("coach", "Drink water. Back in two minutes. {left} left."),
    ],
    "close": [
        ("dry", "{left} left. Quit now and I will tell your friends."),
        ("drama", "So close I can smell the gown. {left}, {name}!"),
        ("dry", "{left}. You've waited longer for chips."),
        ("coach", "{left}. Finish it."),
        ("hype", "Final stretch! The crowd is on its feet! It's just me, but I'm on my feet!"),
        ("soft", "Just {left}. You can do anything for {left}."),
        ("auntie", "{left} and you want to stop? I didn't raise a quitter. I didn't raise you at all, but still."),
    ],
    # ---------- finished ----------
    "done": [
        ("dry", "Goal done. Go outside. Touch grass. You've earned it."),
        ("hype", "PAID IN FULL! Day {streak}, {name}!"),
        ("dry", "You did it and nobody even had to shout."),
        ("drama", "Somewhere, a lecturer felt a disturbance."),
        ("dry", "If you keep this up I'll have to find someone else to judge."),
        ("auntie", "This one. This one is mine. I've always said it."),
        ("soft", "That was good work today. Rest properly."),
        ("coach", "Done. Same time tomorrow."),
        ("hype", "I'd clap but I have wings and it scares people."),
        ("soft", "Tomorrow-you just said thank you."),
    ],
    "done_big": [
        ("hype", "{streak} days! Who gave you permission to be this serious?"),
        ("dry", "{streak} days. I've run out of insults. This is very hard for me."),
        ("drama", "{streak} DAYS. They'll name a lecture hall after you. A small one, with bad chairs."),
        ("auntie", "{streak} days, {name}! I've told the whole estate."),
        ("coach", "{streak} days. Don't celebrate too long. {streak} is not the finish."),
        ("soft", "{streak} days, one at a time. I noticed every one."),
    ],
    # ---------- streak trouble ----------
    "risk": [
        ("drama", "Your {streak}-day streak is holding my wing and crying. {left} left."),
        ("dry", "{streak} days of streak and you're gambling it at this hour? {left}. Go."),
        ("coach", "{streak} days. {left} to save them. Move."),
        ("soft", "You worked {streak} days for this. {left} more keeps it alive."),
        ("auntie", "{streak} days you've been good, and tonight you want to disgrace us?"),
        ("hype", "{left} and it's day {day}! Go, go, go!"),
        ("dry", "I've already drafted the sad notification for that {streak}-day streak. Make me delete it."),
    ],
    "lost": [
        ("drama", "The streak is gone. We had a small funeral. Day one starts now."),
        ("dry", "Zero again. At least you're consistent at something."),
        ("soft", "Streaks break. You didn't. Start small today."),
        ("coach", "Old streak: dead. New streak: {left} away."),
        ("hype", "Every legend has a comeback episode. This is yours, {name}!"),
        ("auntie", "It fell? Pick it up. We don't cry over streaks in this house."),
    ],
    # ---------- trying to look at someone who isn't in your room ----------
    "peek_zero": [
        ("dry", "I see you're trying to peek at {them}'s progress. Yours is zero today. Shall we start there?"),
        ("auntie", "{name}, leave {them} alone. You haven't opened a single page and you're doing investigations."),
        ("drama", "The detective arrives! With zero minutes studied! And no warrant!"),
        ("coach", "Wrong page. Your own notes are that way."),
        ("dry", "Zero minutes today, but a very active interest in {them}. Fascinating."),
        ("soft", "Whatever {them} is doing, it won't pass your exam. Come, let's read a little."),
        ("dry", "If spying was a unit, you'd have a first class already."),
        ("auntie", "Neck longer than mine, and I'm a stork."),
    ],
    "peek_going": [
        ("dry", "You still have {left} of your own to finish, and here you are measuring {them}'s."),
        ("coach", "{left} left on your goal. Eyes on your own paper."),
        ("drama", "You were studying so well! And then curiosity walked in!"),
        ("auntie", "Finish your plate before you look into {them}'s."),
        ("soft", "You were on a roll. {them} will still be there after {left}."),
        ("hype", "You're already moving today! Don't slow down to look sideways."),
        ("dry", "Checking the competition with {left} still to go. Bold strategy."),
    ],
    "peek_done": [
        ("dry", "Goal done, so now you have time for other people's business. Fair. It still costs {price}."),
        ("hype", "You finished today, champion! Still can't let you in for free though."),
        ("auntie", "You've done your work, so I'll be polite: mind your business, my dear."),
        ("drama", "Even winners must pay the toll. I don't make the rules. I do, actually."),
        ("soft", "You did your part today. You don't need to compare it with anyone."),
        ("coach", "Good day's work. Don't spoil it by comparing."),
    ],
    "peek_broke": [
        ("dry", "Peeking costs {price} coins. You're {short} short. Being nosy is for the rich."),
        ("auntie", "With which money, {name}? {short} coins missing and you're window shopping."),
        ("drama", "I shook your wallet. A moth came out. You need {short} more coins."),
        ("coach", "{short} coins short. Studying pays coins. You see where this is going."),
        ("soft", "You're {short} coins away. A few good days of study and you won't even care anymore."),
        ("hype", "Only {short} coins to go! Imagine being nosy AND educated!"),
    ],
    "peek_again": [
        ("dry", "You again. {them} is starting to feel followed."),
        ("dry", "I've lost count of how many people you've checked today. That's a lie. I count everything."),
        ("auntie", "Still going door to door, {name}? You'll greet the whole campus."),
        ("drama", "SECURITY! It's the same one from before!"),
        ("coach", "Every profile you knock on is a page you didn't read."),
        ("soft", "Something's bothering you, isn't it? It's usually the unit you're avoiding."),
    ],
    "peek_paid": [
        ("dry", "{price} coins gone. I hope {them} is worth it."),
        ("auntie", "Real coins. For gossip. Okay, come in, close the door."),
        ("drama", "The vault opens! You have until midnight!"),
        ("hype", "Big spender! Look, learn, then go and beat it."),
        ("coach", "Paid. Look once, then get back to work."),
        ("soft", "Take it as inspiration, not as a stick to beat yourself with."),
    ],
}

READER = {
    "start": ["Timer's running. So should your brain.", "Okay. Phone face down. Unless you're on it.",
              "Read slowly. The exam will not.", "We're live. Look clever.", "Page one. No turning back. Well, you can scroll.",
              "I'll be quiet now. Mostly.", "Sit up straight. I can feel you slouching.", "Let's make this syllabus nervous.",
              "Deep breath. Then diagrams.", "Clock's on. Make me proud, or at least surprised."],
    "back": ["Oh, you're back. The notes missed you. I didn't.", "Welcome back. I paused it. I see everything.",
             "Was WhatsApp worth it? Continue.", "I stopped the clock. I'm petty like that.",
             "Two minutes, you said. Two minutes.", "And we return to our regular education.",
             "You left mid-sentence. The sentence is hurt.", "Good, you came back. I had started packing.",
             "The timer waited for you. It's more loyal than your friends.", "Right. Where were we before the scandal?"],
    "idle": ["Are you reading or are you asleep?", "You haven't moved in five minutes. Blink twice.",
             "The timer is paused because this page has not been scrolled since independence.",
             "Hello? The page is getting cold.", "I've paused it. Statues don't earn minutes.",
             "If you're thinking deeply, scroll once so I know."],
    "half": ["Halfway! Downhill from here, like your grades if you stop.", "Half done. The other half is watching.",
             "Halfway there. Don't you dare check your phone.", "50 percent. In some units that's already a pass. Not here."],
    "break": ["25 minutes straight. Stand up, drink water, look at something far away.",
              "That's 25 solid minutes. Stretch. You're folding into a question mark.",
              "Break time. Five minutes, not fifty. I know you."],
    "titles": ["👀 I can see you left", "⏸ Your degree is on hold", "🔥 Streak getting cold…", "📖 Come back, coward",
               "😐 Really?", "🕰️ The clock stopped. Guess why", "💔 The notes are asking for you", "🎓 Cap getting dusty"],
}

GOAL = ["Goal smashed.", "Today is paid for.", "Nobody even had to shout.", "The books are impressed. Slightly.",
        "One more brick in the degree.", "Your lecturer just shivered.", "Done like a graduate.", "Clean work."]
POSTED = ["The whole class owes you lunch.", "You're now somebody's favourite person.", "Somewhere a classmate just stopped panicking.",
          "Generous AND organised? Suspicious.", "The shelf looks better already."]

MOOD = {"dry": "judge", "auntie": "judge", "coach": "judge", "drama": "shock", "hype": "happy", "soft": "sleepy"}
REMEMBER = 70


def span(minutes):
    h, m = divmod(int(minutes), 60)
    parts = ([f"{h} hour{'s' * (h != 1)}"] if h else []) + ([f"{m} minute{'s' * (m != 1)}"] if m or not h else [])
    return " and ".join(parts)


def say(session, bucket, **words):
    """Pick a line this student hasn't heard lately, in a different tone from last time."""
    heard, last = session.get("heard", []), session.get("tone")
    key = lambda text: zlib.crc32(text.encode())  # noqa: E731
    lines = LINES[bucket]
    fresh = [x for x in lines if key(x[1]) not in heard]
    if not fresh:  # heard them all: start over, but never repeat the most recent one
        mine = {key(t) for _, t in lines}
        latest = next((h for h in reversed(heard) if h in mine), None)
        heard = [h for h in heard if h not in mine]
        fresh = [x for x in lines if key(x[1]) != latest]
    tone, text = random.choice([x for x in fresh if x[0] != last] or fresh)
    session["heard"] = [*heard, key(text)][-REMEMBER:]
    session["tone"] = tone
    text = text.format(**words)
    return {"text": text[0].upper() + text[1:], "mood": MOOD[tone]}


def pick_bucket(user, log, now, exam=None, gone=None, first=False):
    h, maybe = now.hour, random.random
    if log.completed_at:
        return "done_big" if user.live_streak >= 7 and maybe() < 0.6 else "done"
    if h >= 20 and user.live_streak >= 2:
        return "risk"
    if log.seconds:
        return "close" if log.left_minutes <= 15 else "going"
    if gone is None and (first or maybe() < 0.25):
        return "new"
    if gone and gone >= 3 and maybe() < 0.8:
        return "long_gone" if gone >= 8 else "away"
    if exam and (exam.date - now.date()).days <= 14 and maybe() < 0.5:
        return "exam"
    if user.best_streak >= 2 and not user.live_streak and maybe() < 0.4:
        return "lost"
    if h < 4:
        return "midnight"
    if h < 7:
        return "dawn"
    if h >= 21:
        return "night"
    if now.weekday() == 6 and maybe() < 0.4:
        return "sunday"
    if now.weekday() == 4 and h >= 15 and maybe() < 0.6:
        return "friday"
    return "morning" if h < 12 else "afternoon" if h < 17 else "evening"


def _words(user, log, **more):
    return {"name": user.first, "left": span(log.left_minutes), "goal": span(log.goal_minutes),
            "streak": user.live_streak, "day": user.live_streak + 1, **more}


def remark(session, user, log, exam=None):
    now = timezone.localtime()
    last = user.logs.filter(date__lt=log.date, seconds__gt=0).order_by("-date").values_list("date", flat=True).first()
    gone = (log.date - last).days if last else None
    d = (exam.date - now.date()).days if exam else 0
    r = say(session, pick_bucket(user, log, now, exam, gone, "heard" not in session), **_words(
        user, log, gone=gone, unit=exam.course.code if exam else "",
        days="today" if d == 0 else "tomorrow" if d == 1 else f"in {d} days"))
    if log.completed_at:
        r["mood"] = "happy"
    return r


def peek_remark(session, user, log, them, price, tries):
    """
    Talks only about the person peeking. It must never hint at how the other student is doing,
    or the message itself would give away what the coins are for.
    """
    short = max(0, price - user.coins)
    if tries >= 4 and random.random() < 0.5:
        bucket = "peek_again"
    elif short and random.random() < 0.45:
        bucket = "peek_broke"
    else:
        bucket = "peek_done" if log.completed_at else "peek_going" if log.seconds else "peek_zero"
    return say(session, bucket, **_words(user, log, them=them.first, price=price, short=short))
