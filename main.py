import asyncio
from config import PHONE, BOT_TOKEN


async def main() -> None:
    # These imports construct Telethon clients, which need a running loop on 3.14+.
    from clients import user_client, bot_client
    import bot
    import forwarder

    await user_client.start(phone=PHONE)
    await bot_client.start(bot_token=BOT_TOKEN)

    me = await user_client.get_me()
    print(f"✅ Userbot    : {me.first_name} (@{me.username})  id={me.id}")

    bot_me = await bot_client.get_me()
    print(f"✅ Bot        : @{bot_me.username}")

    bot.register_all(admin_id=me.id)
    forwarder.register()

    print(f"\nReady — open @{bot_me.username} on Telegram and tap /start.\n")

    await asyncio.gather(
        user_client.run_until_disconnected(),
        bot_client.run_until_disconnected(),
    )


if __name__ == "__main__":
    asyncio.run(main())
