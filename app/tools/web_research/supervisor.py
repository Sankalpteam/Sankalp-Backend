import json

from app.tools.web_research.supervisor import web_fetch_page

def web_fetch_page(url: str, extract_main_text: bool = True) -> dict:
    import requests
    resp = requests.get(url, timeout=30)
    resp.raise_for_status()
    text = resp.text
    if extract_main_text:
        # naive extraction
        start = text.find("<main")
        if start != -1:
            end = text.find("</main", start)
            if end != -1:
                text = text[start:end+7]
        # strip tags
        import re
        text = re.sub(r"<[^>]+>", " ", text)
    return {"title": "", "text": text[:2000]}
