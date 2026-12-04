# QORGAU AI — AI for Safe School

Teacher-reviewed school safety demonstration prototype.

## Run locally

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Streamlit Community Cloud secrets

Add secrets in the app settings (do not commit a secrets file):

```toml
QORGAU_TELEGRAM_BOT_TOKEN = "your_bot_token"
QORGAU_TELEGRAM_CHAT_ID = "teacher_chat_id"
OPENAI_API_KEY = "your_openai_api_key"
```

The app provides motion-change alerts for teacher review; these are not proof of bullying, violence, identity, or intent. Use only consented demo footage and follow school privacy rules.
