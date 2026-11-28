"""Chat with the agent in your terminal, no WhatsApp needed.  Usage: python cli.py"""
import asyncio

from app import agent, store


async def main():
    store.init_db()
    user = "910000000000"
    print("Chatting as test customer. Type 'quit' to exit, 'leads' to see saved leads.\n")

    async def owner(msg):
        print(f"\n[OWNER ALERT]\n{msg}\n")

    while True:
        text = input("You: ").strip()
        if text.lower() in {"quit", "exit"}:
            break
        if text.lower() == "leads":
            print(store.dump_json())
            continue
        if text:
            print("Bot:", await agent.respond(user, text, send_owner=owner), "\n")


if __name__ == "__main__":
    asyncio.run(main())
