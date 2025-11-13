# generate_dual_dialogue.py
# 用法：python3 generate_dual_dialogue.py 5
# 参数 5 = 目标分钟数（控制大致长度）

import os, sys, json
from datetime import datetime
import google.generativeai as genai

API_KEY = os.getenv("GOOGLE_API_KEY") or "AIzaSyB4Adc0uB0nqGmFAYmqteGpU2zg4SVaQp8"
MODEL   = "gemini-2.5-flash"

TEMPLATE = """You are producing a two-host podcast script with minimal back-and-forth.
Rules:
- Host A (Alex): delivers the straight news summary in 1 concise paragraph.
- Host B (Jamie): follows with: "Based on this news, let's dive in a little bit ..." and gives 1 concise paragraph of analysis (context, implications, what to watch). No chit-chat.
- Use only the provided article bodies; no external facts.
- English only. No headings. Format strictly as:
Alex: ...
Jamie: ...
(then next story)
Target length: about {target_words} words total.
Date: {today}

Articles:
{articles_block}
"""

def load_articles(path="articles.json"):
    with open(path, "r", encoding="utf-8") as f:
        payload = json.load(f)
    arts = []
    for a in payload.get("articles", []):
        t = (a.get("text") or "").strip()
        if t:
            arts.append({"title": a.get("title",""), "text": t})
    return arts

def build_block(arts):
    out = []
    for i,a in enumerate(arts,1):
        out.append(f"=== ARTICLE {i} ===\nTitle: {a['title']}\nBODY:\n{a['text']}\n")
    return "\n".join(out)

def main():
    if len(sys.argv) < 2:
        print("Usage: python3 generate_dual_dialogue.py <minutes>")
        sys.exit(1)
    minutes = int(sys.argv[1])
    wpm = 160
    target_words = minutes * wpm

    arts = load_articles()
    if not arts:
        print("No articles found in articles.json")
        sys.exit(1)

    prompt = TEMPLATE.format(
        target_words=target_words,
        today=datetime.now().strftime("%A, %B %d, %Y"),
        articles_block=build_block(arts)
    )

    if not API_KEY.startswith("AIza"):
        print("Missing GOOGLE_API_KEY")
        sys.exit(1)

    genai.configure(api_key=API_KEY)
    model = genai.GenerativeModel(model_name=MODEL)
    resp = model.generate_content(prompt)
    text = resp.text.strip() if getattr(resp, "text", None) else ""
    if not text:
        print("No text returned")
        sys.exit(1)

    with open("podcast_5min.txt", "w", encoding="utf-8") as f:
        f.write(text)
    print("[OK] Saved podcast_5min.txt (dual-host format). Now run:")
    print("python3 dual_tts.py podcast_5min.txt out_dual.wav leda zephyr")

if __name__ == "__main__":
    main()
