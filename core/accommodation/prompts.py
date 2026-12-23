"""Instructions for Booking listing and follow-up turns."""


def listing_prompt(query: str) -> str:
    return (
        f"Request: {query}\n"
        "Start Booking if pending. "
        "If a sign-in popup blocks the form, close it and recheck the field. "
        "Keep an already selected matching destination. Otherwise, for city "
        "searches, use browser_type once with slowly=true and submit=false. "
        "Prefer the English city name when unambiguous. "
        "Check the automatic snapshot and accept localized city names. "
        "If no matching city appears, leave the field intact and call "
        "browser_wait_for(time=1), then browser_snapshot(mode='interactive', "
        "focus='destination suggestions'). Only if still unmatched, "
        "replace the text once with an alternate spelling. Do not append "
        "to existing text or keep clearing and retyping. "
        "For a city-wide search, select the city itself from the "
        "destination suggestions. Avoid districts, city centers, "
        "stations and landmarks unless explicitly requested. "
        "If the results show a district instead of the requested "
        "city, correct the destination in the search form and "
        "search again. Do not submit the results page as an offer. "
        "Apply the requested destination, dates, "
        "adults and rooms. "
        "Show the search results and take a fresh snapshot. "
        "Keep the results tab open. "
        "Do not open individual hotel details, "
        "rank offers or verify prices."
    )


TAB_PROMPT = (
    "\nGüncel snapshot al. "
    "Uygun otel başlıklarına sırayla Ctrl+tıkla. "
    "Sistem her tıklamadan sonra yeni sekmeyi doğrular. "
    "Başarısız tıklamada güncel snapshot alıp "
    "en fazla bir kez daha dene. "
    "Yalnızca doğrulanan yeni otelleri bildir. "
    "Arama sonuçlarını açık bırak ve hedefe ulaşınca dur."
)
