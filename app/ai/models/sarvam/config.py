"""Sarvam model settings: model id, API key variable and list price."""

MODEL_ID = "sarvam-105b"
API_KEY_ENV = "SARVAM_API_KEY"
MODEL_ENV = "SARVAM_MODEL"
TOOL_MODEL_ENV = ""

# US dollars per one million tokens: Sarvam introductory price of ₹10 input and
# ₹25 output, converted at about 94 rupees to the dollar.
PRICE = {"input": 0.106, "output": 0.266}
