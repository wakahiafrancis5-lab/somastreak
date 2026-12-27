"""Korongo the marabou stork says these. Add your own lines: {name} {left} {streak} {goal} {days} {unit} work."""
import random

from django.utils import timezone

LINES = {
    # nothing studied yet today
    "dawn": [
        "It's still dark and you're here, {name}? Either discipline or an exam.",
        "The cocks haven't even started. I respect this.",
        "Early bird gets the degree. I would know, I'm a bird.",
    ],
    "morning": [
        "Hello {name}. That degree won't earn itself.",
        "Morning, {name}. Tea first, then page one. In that order. Quickly.",
        "New day, zero minutes. We've all got to start somewhere.",
        "{name}! You came by choice? Let me sit down.",
        "Your future employer just asked me how today is going. What do I say?",
    ],
    "afternoon": [
        "Half the day is gone and your timer says zero. Just observing.",
        "Lunch was lovely, I'm sure. Now, the notes.",
        "{name}, the semester is moving. You are not.",
        "I've been standing here since morning. I'm a stork, it's fine. But still.",
    ],
    "evening": [
        "The sun has set on your excuses, {name}.",
        "Supper can wait. Actually no, eat. Then come straight back.",
        "Evening shift! {left} to go and the day still counts.",
    ],
    "night": [
        "I thought you were going to laze around all day long. Anyway, let's save the semester.",
        "9pm and NOW you remember school. Sit down, {name}, we have work to do.",
        "Oh look who it is. {left} between you and a clean conscience.",
        "We don't talk about today. We just open the notes and move.",
    ],
    "midnight": [
        "{name}. It's past midnight. New day though, so technically you're early.",
        "Studying at this hour? Fine. But promise me you'll sleep.",
    ],
    # some progress
    "going": [
        "You started! That's the hard part. {left} to go.",
        "Don't look at your phone. Unless this is your phone. Then keep looking.",
        "{left} left. That's a couple of matatu rides.",
        "I'm not saying I'm proud. I'm saying keep going.",
        "Look at you, {name}, behaving like a whole graduate.",
    ],
    "close": [
        "{left} left! Quit now and I will tell your friends.",
        "So close I can smell the gown. {left}, {name}.",
        "{left}. You've waited longer for chips.",
    ],
    # finished
    "done": [
        "Goal done. Go outside. Touch grass. You've earned it.",
        "Today is paid in full, {name}. Day {streak}.",
        "You did it and nobody even had to shout.",
        "Finished! Your lecturer felt a disturbance.",
        "If you keep this up I'll have to find someone else to judge.",
    ],
    "risk": [
        "{streak} days of streak and you're gambling it at this hour? {left}. Go.",
        "Your {streak}-day streak is holding my wing and crying. {left} left.",
    ],
    "lost": [
        "The streak is gone. We had a small funeral. Day one starts now.",
        "Zero again. Every graduate has restarted something. Come on, {name}.",
    ],
    "exam": [
        "{unit} is in {days}. I'm not panicking. Are you panicking?",
        "{unit}, {days}. The past papers are right there, {name}.",
    ],
    "sunday": [
        "Sunday is for rest. After {left} of reading.",
        "It's Sunday, {name}. Pray, eat, revise.",
    ],
    "friday": [
        "It's Friday. They're going out. You're going up. {left} first.",
        "Friday plans? Yes: {left} with me, then you may leave.",
    ],
}

READER = {
    "start": ["Timer's running. So should your brain.", "Okay. Phone face down. Unless you're on it.",
              "Read slowly. The exam will not.", "We're live. Look clever."],
    "back": ["Oh, you're back. The notes missed you. I didn't.", "Welcome back. I paused it. I see everything.",
             "Was WhatsApp worth it? Continue.", "I stopped the clock. I'm petty like that."],
    "idle": ["Are you reading or are you asleep?", "You haven't moved in five minutes. Blink twice.",
             "The timer is paused because this page has not been scrolled since independence."],
    "half": ["Halfway! Downhill from here, like your grades if you stop."],
    "break": ["25 minutes straight. Stand up, drink water, look at something far away."],
    "titles": ["👀 I can see you left", "⏸ Your degree is on hold", "🔥 Streak getting cold…", "📖 Come back, coward"],
}


def span(minutes):
    h, m = divmod(int(minutes), 60)
    parts = ([f"{h} hour{'s' * (h != 1)}"] if h else []) + ([f"{m} minute{'s' * (m != 1)}"] if m or not h else [])
    return " and ".join(parts)


def pick_bucket(user, log, now, exam=None):
    h = now.hour
    if log.completed_at:
        return "done"
    if h >= 20 and user.live_streak >= 2:
        return "risk"
    if log.seconds:
        return "close" if log.left_minutes <= 15 else "going"
    if exam and (exam.date - now.date()).days <= 14 and random.random() < 0.5:
        return "exam"
    if user.best_streak and not user.live_streak and random.random() < 0.5:
        return "lost"
    if h < 4:
        return "midnight"
    if h < 7:
        return "dawn"
    if h >= 21:
        return "night"
    if now.weekday() == 6 and random.random() < 0.4:
        return "sunday"
    if now.weekday() == 4 and h >= 15 and random.random() < 0.6:
        return "friday"
    return "morning" if h < 12 else "afternoon" if h < 17 else "evening"


MOOD = {"done": "happy", "going": "happy", "close": "happy", "dawn": "sleepy", "midnight": "sleepy",
        "risk": "shock", "exam": "shock", "lost": "shock"}


def remark(user, log, exam=None):
    now = timezone.localtime()
    bucket = pick_bucket(user, log, now, exam)
    days = (exam.date - now.date()).days if exam else 0
    text = random.choice(LINES[bucket]).format(
        name=user.first, left=span(log.left_minutes), streak=user.live_streak, goal=span(log.goal_minutes),
        unit=exam.course.code if exam else "",
        days="today" if days == 0 else "tomorrow" if days == 1 else f"{days} days",
    ).replace("is in today", "is today").replace("is in tomorrow", "is tomorrow")
    return {"text": text, "mood": MOOD.get(bucket, "judge")}
