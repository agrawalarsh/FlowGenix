# Streamlit Cloud deploy notes for FlowGenix
#
# 1. Push this repo to GitHub (exclude .env and real secrets).
# 2. Go to https://share.streamlit.io → New app
# 3. Set:
#      Main file path: frontend/interactive_flow.py
#      Python version: 3.11+
# 4. In App settings → Secrets, paste from .streamlit/secrets.toml.example
#    (Azure keys optional if FLOWGENIX_CHAT_REQUIRE_LLM = "0")
# 5. Deploy → you get https://YOUR-APP.streamlit.app
#
# Default mode is in-process + sample_data (no separate FastAPI required).
# Large RDW folders are not required for the public demo.
