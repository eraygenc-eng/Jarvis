import asyncio
import sys

from core.live.console import open_console, read_lines
from core.live.session import LiveSession
from core.router import JarvisRouter


async def main():
    from core.llm.factory import create_llm

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    with open_console(debug="--debug" in sys.argv[1:]) as (prompt, emit):
        llm = create_llm()
        async with JarvisRouter(llm) as jarvis:
            session = LiveSession(jarvis, llm, emit)
            emit(
                "Hazırım. Ben çalışırken de yazabilirsin: 'iptal', 'bekle', "
                "'ne durumdasın' veya görevdeki bir değişiklik. Çıkmak için 'exit' yaz."
            )
            reader = asyncio.create_task(read_lines(prompt, session))
            try:
                await session.work()
            finally:
                reader.cancel()
                await asyncio.gather(reader, return_exceptions=True)
            emit("Goodbye...")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nJarvis: Goodbye...")
