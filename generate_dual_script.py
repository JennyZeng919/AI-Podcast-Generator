import os, sys, json
os.environ["GOOGLE_API_KEY"] = "AIzaSyB4Adc0uB0nqGmFAYmqteGpU2zg4SVaQp8"  # ⚠️ 改成你的key

import google.generativeai as genai
DEFAULT_WPM = 160

BASE_PROMPT = """
You are creating a friendly podcast conversation between two AI hosts named Alex and Jamie.
Turn the following news articles into a natural, realistic conversation where Alex and Jamie discuss each story.
They should sound casual but informative — like radio hosts chatting on a morning show.
Rules:
- Use ONLY the given article content (no outside info).
- Alternate speakers clearly:
  Alex: ...
  Jamie: ...
- Make transitions with [Transition to next story...]
- End with Alex asking: "What do you think?"
Now, here are the news articles to discuss:
{articles_block}
"""

def load_articles(path="./articles.json"):
    if not os.path.exists(path):
        print("[error] not found:", path)
        return []
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    arts = [a for a in data.get("articles", []) if (a.get("text") or "").strip()]
    print("[debug] loaded", len(arts), "articles")
    return arts

def build_articles_block(articles):
    blocks = []
    for i, a in enumerate(articles, 1):
        blocks.append(f"=== ARTICLE {i} ===\\nTitle: {a.get('title','')}\\nBODY:\\n{a['text']}\\n")
    return "\\n\\n".join(blocks)

def main():
    print("[debug] running in:", os.getcwd())
    if len(sys.argv) < 2:
        print("Usage: python3 generate_dual_script.py <minutes>")
        sys.exit(1)
    minutes = int(sys.argv[1])

    api_key = os.getenv("GOOGLE_API_KEY")
    print("[debug] has API_KEY?", bool(api_key))
    if not api_key:
        print("[error] missing API Key"); sys.exit(1)

    genai.configure(api_key=api_key)
    model = genai.GenerativeModel("gemini-2.5-flash")

    arts = load_articles()
    if not arts:
        print("[error] no articles in articles.json"); sys.exit(1)

    prompt = BASE_PROMPT.format(articles_block=build_articles_block(arts))
    print("[debug] sending prompt...")
    resp = model.generate_content(prompt)
    text = getattr(resp, "text", "")
    if not text.strip():
        print("[error] empty response"); sys.exit(1)

    out_path = f"podcast_{minutes}min.txt"
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(text.strip())
    print("[ok] saved:", out_path)

if __name__ == "__main__":
    main()
