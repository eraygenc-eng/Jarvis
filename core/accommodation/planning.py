"""Parse complete Booking searches without changing the flight planner."""
import json
import re
from datetime import date

from core.llm.base import BaseLLM
from core.research.research_manager import extract_response_text
from core.research.source_planner import ResearchCategory, plan_source_selection

from .state import HotelState


async def extract_hotel_criteria_semantically(prompt: str, llm: BaseLLM, config: dict | None = None) -> dict:

    extraction_prompt = f"""
Extract the hotel search criteria from the user's request.

Return only valid JSON with these fields:

{{
    "city": string,
    "checkin": "YYYY-MM-DD",
    "checkout": "YYYY-MM-DD",
    "group_adults": integer,
    "no_rooms": integer
}}

Rules:
- Extract only explicitly provided information.
- Keep the city name in the user's language.
- Remove grammatical suffixes from city names.
- Never invent missing information.
- Return an empty JSON object if information is missing.
- Return an empty JSON object for budget restrictions,
  comparisons, price verification, additional filters,
  children, reservations or opening separate tabs.
- Do not include Markdown or explanations.

Request:
{prompt}
"""

    response = await llm.get_model().ainvoke(
        extraction_prompt,
        config=config
    )

    try:
        criteria = json.loads(
            extract_response_text(response.content).strip()
        )

        if not isinstance(criteria, dict):
            return {}

        if not isinstance(criteria.get("city"), str):
            return {}

        if not criteria["city"].strip():
            return {}

        checkin = date.fromisoformat(criteria["checkin"])
        checkout = date.fromisoformat(criteria["checkout"])

        if checkout <= checkin:
            return {}

        for key in ("group_adults", "no_rooms"):
            if type(criteria[key]) is not int or criteria[key] < 1:
                return {}

        return criteria

    except (ValueError, TypeError, KeyError):
        return {}


async def plan_listing(prompt: str, llm: BaseLLM, config: dict) -> HotelState | None:
    selection = plan_source_selection(prompt, category=ResearchCategory.HOTEL)
    if selection.needs_clarification or selection.sources != ["Booking"]:
        return None

    extra_request = re.search(
        r"fiyat|bütçe|karşılaştır|kıyasla|en (ucuz|iyi|uygun)|"
        r"sekme|rezervasyon|doğrula|çocuk|[₺€$]|"
        r"\b(tl|try|eur|usd|compare|budget|price|tabs?)\b",
        prompt,
        re.I
    )

    if extra_request:
        return None

    criteria = await extract_hotel_criteria_semantically(prompt, llm, config)
    if not criteria:
        return None

    return HotelState(
        query=prompt,
        category="hotel",
        planned_sources=["Booking"],
        criteria={"booking_list": criteria},
    )
