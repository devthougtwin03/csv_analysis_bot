import os
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()
key = os.getenv("GEMINI_API_KEY")
print("key loaded:", bool(key), "| placeholder:", key == "your_key_here")

client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=30000))
r = client.models.generate_content(model="gemini-3.5-flash-lite", contents="Say hi in 3 words")
print(r.text)
