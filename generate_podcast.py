# pip install google-generativeai
# 用法示例：python generate_podcast.py 10   # 期望 10 分钟播客
import os
import json
import sys
import re
from datetime import datetime
import google.generativeai as genai

os.environ["GOOGLE_API_KEY"] = "AIzaSyB4Adc0uB0nqGmFAYmqteGpU2zg4SVaQp8"

# 期望的语速范围：140–160 WPM（题主要求）
DEFAULT_WPM = 160

# 你的“播客合成”提示词 —— 我把变量/日期等做了少量模板化
BASE_PROMPT = """You are a professional editor who merges multiple articles into one coherent podcast script for commuters.
Follow these hard rules strictly:
- Use ONLY the provided article bodies (no author names, no dates, no outside info, no hallucinations).
- Target reading length: about {target_words} words (computed from {minutes} minutes at {wpm} wpm).
- Language: English only.
- Mark transition sentences between articles with full-width brackets like this: 【 ... 】.
- Add light keyword highlights by bolding important terms (e.g., **AI adoption**, **inflation**, **quantum**).
- Do NOT include headings or bullet points in the final output; produce continuous paragraphs only.

Podcast structure requirements:
Intro:
- Start with a warm greeting in English with a fixed pattern: "good morning，Today is{today_en}，This is your host, Podi".
- Include one short question hook for each article, then say in English that Podi will answer them and “let’s begin”.

Main stories (for each article):
- Start with a one-sentence takeaway (bottom line).
- Then organically explain 2–3 key facts and why they matter in a spoken, conversational style (don't label them explicitly).
- Use smooth transitions between articles and wrap each transition with 【】.

Outro (max 2 sentences):
- Invite a quick listener interaction (poll-style or feedback).
- Keep it concise and punchy.

If you cannot meet the “no hallucination” requirement (using only provided article bodies), say you cannot do it.

Now here are the raw article bodies. Use them verbatim as the only factual source:

{articles_block}
"""

def load_articles(path="/Users/vgtbdgxt/Pod/articles.json"):
    with open(path, "r", encoding="utf-8") as f:
        payload = json.load(f)
    arts = []
    for a in payload.get("articles", []):
        text = (a.get("text") or "").strip()
        if text:
            arts.append({"title": a.get("title", ""), "text": text, "url": a.get("url", "")})
    return arts

def build_articles_block(articles):
    blocks = []
    for i, a in enumerate(articles, 1):
        blocks.append(f"=== ARTICLE {i} ===\nTitle: {a['title']}\nBODY:\n{a['text']}\n")
    return "\n".join(blocks)


# ========== 后处理函数：自动插入停顿 + 重读符号 ==========
def insert_pause_between_paragraphs(text, pause_tag="[medium pause]"):
    """在段落之间插入停顿标签"""
    # 把\r\n统一为\n
    text = re.sub(r"\r\n?", "\n", text)
    # 按空行分段
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if len(paragraphs) <= 1:
        return text.strip()
    # 段落间插入停顿
    return f"\n\n{pause_tag}\n\n".join(paragraphs)

def convert_bold_to_emphasis(text):
    """将 **词** 转成 «词»"""
    return re.sub(r"\*\*(.+?)\*\*", lambda m: f"«{m.group(1).strip()}»", text)
# ========================================================


def main():
    if len(sys.argv) < 2:
        print("Usage: python generate_podcast.py <minutes> [wpm]")
        print("Example: python generate_podcast.py 10 150")
        sys.exit(1)

    minutes = int(sys.argv[1])
    wpm = int(sys.argv[2]) if len(sys.argv) >= 3 else DEFAULT_WPM
    target_words = minutes * wpm

    articles = load_articles()
    if not articles:
        print("No articles found in articles.json. Run scrape_articles.py first.")
        sys.exit(1)

    today_en = datetime.now().strftime("%A, %B %d, %Y")

    prompt = BASE_PROMPT.format(
        target_words=target_words,
        minutes=minutes,
        wpm=wpm,
        today_en=today_en,
        articles_block=build_articles_block(articles)
    )

    api_key = os.getenv("GOOGLE_API_KEY")
    if not api_key:
        print("Missing GOOGLE_API_KEY environment variable.")
        sys.exit(1)

    genai.configure(api_key=api_key)
    model = genai.GenerativeModel(model_name="gemini-2.5-flash")
    resp = model.generate_content(prompt)

    if resp and getattr(resp, "text", None):
        raw_script = resp.text.strip()

        # ✅ 新增后处理
        with_pauses = insert_pause_between_paragraphs(raw_script, pause_tag="[medium pause]")
        final_script = convert_bold_to_emphasis(with_pauses)

        out_path = f"podcast_{minutes}min.txt"
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(final_script)
        print(f"Podcast script saved to {out_path}")
    else:
        print("No response text from Gemini. Check your API key/quota or try fewer/cleaner articles.")


if __name__ == "__main__":
    main()