import asyncio
import sys
import time

from core.router import HotelWorkflowError, JarvisRouter


async def main():
    from core.llm.factory import create_llm

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    async with JarvisRouter(create_llm()) as jarvis:
        print("Jarvis is ready. Type 'exit' to quit.")
        while True:
            try:
                prompt = input("You: ")
            except EOFError:
                break
            if prompt.strip().lower() == "exit":
                print("Jarvis: Goodbye...")
                break
            if not prompt.strip():
                continue
            start_time = time.perf_counter()
            try:
                response = await jarvis.run(prompt)
            except HotelWorkflowError as exc:
                print(f"[Hotel] {type(exc.__cause__).__name__}: {exc}", file=sys.stderr)
                print("Jarvis: Otel işlemi tamamlanamadı. Diğer oturumlar açık kalıyor.")
                continue
            except Exception as exc:
                # One failed request must not end the whole session.
                print(f"[Error] {type(exc).__name__}: {exc}", file=sys.stderr)
                print("Jarvis: Bir hata oluştu, bu isteği tamamlayamadım. Yeni bir istek yazabilirsin.")
                continue
            print(f"Jarvis: {response}")
            print(f"[Timing] Total: {time.perf_counter() - start_time:.2f} seconds")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nJarvis: Goodbye...")
