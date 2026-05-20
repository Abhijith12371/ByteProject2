import os
from openai import OpenAI
from dotenv import load_dotenv

load_dotenv()

try:
    client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": "Say 'API is working'"}],
        max_tokens=10
    )
    print("SUCCESS:")
    print(response.choices[0].message.content.strip())
except Exception as e:
    print("FAILED:")
    print(str(e))
