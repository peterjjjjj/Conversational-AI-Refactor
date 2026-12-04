import os

from fastapi import FastAPI

app_name = os.getenv("CHATBOT_APP_NAME", "Personal Voice Chatbot")
app = FastAPI(title=app_name)


@app.get("/health")
def health():
    return {"status": "ok"}
