import asyncio
import json
import re
from dataclasses import dataclass

DOM_PROBE_JS = """
() => {
    const key = Symbol.for("jarvis.domWatch.v1");

    if (!window[key]) {
        const pageId = performance.timeOrigin + "-" + Math.random();
        let version = 0;

        const observer = new MutationObserver(() => version++);

        observer.observe(document, {
            subtree: true,
            childList: true,
            characterData: true,
            attributes: true
        });

        window[key] = () => ({ pageId, version });
    }

    return window[key]();
}
"""


@dataclass(frozen=True)
class DomState:
    page_id: str
    version: int


async def read_dom_state(session) -> DomState | None:
    if session is None:
        return None

    try:
        result = await asyncio.wait_for(
            session.call_tool(
                "browser_evaluate",
                arguments={"function": DOM_PROBE_JS.strip()},
            ),
            timeout=3,
        )
    except Exception as exc:
        print(f"[DomWatch] Sayaç okunamadı ({type(exc).__name__})")
        return None

    if result.isError:
        return None

    text = "\n".join(
        b.text for b in result.content if b.type == "text"
    )

    header = re.search(
        r"(?im)^### (?:Result|Evaluation result)[ \t]*\r?$",
        text
    )

    body = text[header.end():] if header else text

    try:
        data, _ = json.JSONDecoder().raw_decode(body.lstrip())
    except ValueError:
        return None

    if not isinstance(data, dict):
        return None

    page_id = data.get("pageId")
    version = data.get("version")

    if not isinstance(page_id, str) or not page_id.strip():
        return None

    if type(version) is not int or version < 0:
        return None

    return DomState(page_id, version)


def compare_dom_states(previous: DomState | None, current: DomState | None) -> str:

    if previous is None or current is None:
        return "unknown"

    if previous.page_id != current.page_id:
        return "page_changed"

    if previous.version != current.version:
        return "dom_changed"

    return "unchanged"