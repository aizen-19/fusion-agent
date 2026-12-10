from __future__ import annotations

from pathlib import Path

import fusion_agent.web.app as web_app
from fusion_agent.agent.prompt import SYSTEM_PROMPT
from fusion_agent.tools import default_registry

STATIC = Path(web_app.__file__).parent / "static"


def test_prompt_tells_the_model_what_it_can_do_and_that_it_cannot_see_others() -> None:
    text = " ".join(SYSTEM_PROMPT.split())
    assert "If asked what you can do" in text and "anyone else's data" in text


def test_every_read_tool_is_mentioned_in_plain_words_in_the_prompt() -> None:
    # If a tool is added without telling the model how to describe it, this fails.
    text = " ".join(SYSTEM_PROMPT.lower().split())
    for phrase in ("credits", "completed courses", "cgpa", "spi", "registered", "profile", "notifications",
                   "pre-registration", "drop", "add", "replacement", "calendar", "target", "graduat", "deadline", "swayam", "digest"):
        assert phrase in text
    assert len(default_registry().names()) == 19


def test_example_questions_exist_and_the_page_still_has_no_inline_script() -> None:
    js = (STATIC / "chat.js").read_text()
    html = (STATIC / "index.html").read_text()
    assert "What can you help me with?" in js and 'id="chips"' in html
    assert "<script>" not in html and "innerHTML" not in js and "onclick" not in html
