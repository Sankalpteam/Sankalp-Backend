"""Gemini model settings: model id, API key variable and list price."""

MODEL_ID = "gemma-4-26b-a4b-it"
API_KEY_ENV = "GEMINI_API_KEY"
MODEL_ENV = "GEMINI_MODEL"
TOOL_MODEL_ENV = "GEMINI_TOOL_MODEL"

# US dollars per one million tokens: Google list price for Gemma 4 26B A4B IT.
PRICE = {"input": 0.15, "output": 0.60}
