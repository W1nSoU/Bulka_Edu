from aiogram import Bot, Dispatcher
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
import asyncio
from bot.handlers import register_handlers
from bot.config import API_TOKEN, validate_config, DAYS_TOTAL, TIMEZONE
from database.schema import init_db
from database.managers import init_managers_db
from database.tokens import init_tokens_db
from database.hr import init_hr_db
from database.materials import init_materials_db # New import
from database.material_notifications import init_material_notifications_db
from database.shops import init_shops_db
from bot.state import load_all_progress, auto_open_blocks_scheduler
from bot.middleware import AccessMiddleware
from bot.services.reminders import (
    auto_reminder_loop,
    manager_daily_report_loop,
    send_daily_test_failure_report_to_manager
)
from bot.services.logger import setup_bot_logger, get_logger
from bot.services.health import token_cleanup_loop, health_monitor_loop
from bot.services.reports import auto_monthly_report_sender # New import
from bot.services.groq_ai import is_groq_configured, get_groq_status
from bot.services.openai_ai import is_openai_configured
from bot.services.semantic_search import build_and_reset_embeddings
from bot.services.test_error_monitoring_service import perform_monthly_reset_if_due, get_intern_incomplete_open_test_days, group_test_failures_by_manager
from apscheduler.schedulers.asyncio import AsyncIOScheduler # New import
from bot.services.survey_broadcaster import survey_reminder_worker
from database.attestation import init_attestation_db
from bot.services.attestation_worker import attestation_reminder_worker
from database.raffles import (
    init_raffles_db,
    check_and_complete_expired_raffles,
    cleanup_expired_raffle_media,
)
from database.instructions import init_instructions_db



# Валідація конфігурації перед стартом
validate_config()

logger = get_logger()


def print_banner():
    """Виводить красивий банер при старті."""
    banner = """
╔══════════════════════════════════════════════════════════════╗
║                                                              ║
║   🍞  BULKA BOT — Навчальна платформа для стажерів  🍞       ║
║                    Developed by WinSoU.                      ║
╚══════════════════════════════════════════════════════════════╝
    """
    print(banner)


def print_status(emoji: str, message: str, indent: int = 5):
    """Виводить статусне повідомлення з відступом."""
    print(" " * indent + f"{emoji} {message}")


async def daily_test_failure_notifier(bot: Bot):
    """
    Щоденна задача: знаходить стажерів з незавершеними тестами за відкриті дні
    і надсилає консолідований звіт їхнім керівникам.
    """
    logger.info("🔵 Running daily_test_failure_notifier...")
    try:
        incomplete_days = await get_intern_incomplete_open_test_days()
        grouped_failures = await group_test_failures_by_manager(incomplete_days)

        for manager_id, intern_failures in grouped_failures.items():
            await send_daily_test_failure_report_to_manager(bot, manager_id, intern_failures)
            logger.debug(f"Sent daily test failure report to manager {manager_id}")

    except Exception as exc:
        logger.error(f"daily_test_failure_notifier error: {exc}", exc_info=True, send_alert=True)
    logger.info("🔵 daily_test_failure_notifier finished.")


async def raffle_maintenance_loop():
    """
    Періодичне обслуговування розіграшів:
    - автоматично завершує розіграші, у яких минув дедлайн;
    - очищає медіафайли розіграшів, завершених понад 60 днів тому.
    """
    try:
        completed = await check_and_complete_expired_raffles()
        cleaned = await cleanup_expired_raffle_media(days=60)
        if completed or cleaned:
            logger.info(f"🎁 Raffle maintenance: completed={completed}, cleaned_media={cleaned}")
    except Exception as exc:
        logger.error(f"raffle_maintenance_loop error: {exc}", exc_info=True)


def custom_asyncio_exception_handler(loop, context):
    """
    Глобальний обробник необроблених винятків в asyncio фонових задачах.
    """
    exception = context.get("exception")
    message = context.get("message", "Unhandled exception in asyncio task")
    future = context.get("future")
    task_name = getattr(future, "get_name", lambda: None)() if future else None

    extra_parts = []
    if task_name:
        extra_parts.append(f"Task: {task_name}")
    if "handle" in context:
        extra_parts.append(f"Handle: {context['handle']}")

    ctx_str = f"AsyncIO Task ({', '.join(extra_parts)})" if extra_parts else "AsyncIO Background Task"

    if exception:
        exc_tuple = (type(exception), exception, exception.__traceback__)
        logger.error(f"{message}: {exception}", exc_info=exc_tuple, extra={"tg_context": ctx_str})
    else:
        logger.error(f"AsyncIO Loop Error: {message}", extra={"tg_context": ctx_str})


async def start_bot():
    """Запуск бота з ініціалізацією БД та обробниками"""
    # Ініціалізуємо бота, диспетчер і планувальник всередині async контексту
    bot = Bot(token=API_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    scheduler = AsyncIOScheduler(timezone=TIMEZONE)

    loop = asyncio.get_running_loop()
    loop.set_exception_handler(custom_asyncio_exception_handler)

    print_banner()
    print_status("🚀", "Запуск бота...")
    print()
    
    # Налаштовуємо логер з ботом для Telegram алертів
    setup_bot_logger(bot)
    # Ініціалізуємо БД
    print_status("📦", "Ініціалізація баз даних...")
    await init_db()

    print_status("✅", "База користувачів")
    # await init_mentors_db()
    print_status("✅", "База менторів")
    await init_tokens_db()
    print_status("✅", "База токенів")
    await init_hr_db()
    print_status("✅", "База HR")
    await init_managers_db()
    print_status("✅", "База керівників")
    await init_materials_db() # New initialization call
    print_status("✅", "База матеріалів")
    await init_material_notifications_db()
    print_status("✅", "База сповіщень матеріалів")
    await init_attestation_db()
    print_status("✅", "База атестації")
    await init_shops_db()
    print_status("✅", "База магазинів")
    await init_raffles_db()
    await raffle_maintenance_loop()
    print_status("✅", "База розіграшів")
    await init_instructions_db()
    print_status("✅", "База інструкцій")
    await perform_monthly_reset_if_due()
    print_status("✅", "Перевірено та оновлено статистику помилок тестів (якщо потрібно)")
    await load_all_progress()
    print_status("✅", "Прогрес завантажено")
    print()
    
    # Підключаємо middleware
    dp.update.outer_middleware.register(AccessMiddleware())
    from bot.news_gate_middleware import NewsReactionGateMiddleware
    news_gate = NewsReactionGateMiddleware()
    dp.message.outer_middleware.register(news_gate)
    dp.callback_query.outer_middleware.register(news_gate)
    
    # Реєструємо обробники
    register_handlers(dp)
    print_status("⚙️", "Обробники зареєстровано")
    
    # Запускаємо фонові задачі та планувальник
    print_status("🔄", "Налаштування планувальника...")
    
    # Додаємо задачі
    scheduler.add_job(auto_open_blocks_scheduler, "cron", hour=23, minute=59, second=59, id="auto_open_blocks")
    print_status("  ✓", "Щоденне відкриття блоків (23:59:59)")
    
    scheduler.add_job(auto_reminder_loop, "interval", hours=1, args=(bot,), id="auto_reminder")
    print_status("  ✓", "Автонагадування (кожну годину)")
    
    scheduler.add_job(manager_daily_report_loop, "cron", hour=18, minute=0, args=(bot,), id="daily_report")
    print_status("  ✓", "Щоденний звіт керівникам (18:00)")
    
    scheduler.add_job(daily_test_failure_notifier, "cron", hour=10, minute=0, args=(bot,), id="test_failure_notifier")
    print_status("  ✓", "Звіт про незавершені тести (10:00)")
    
    scheduler.add_job(token_cleanup_loop, "interval", hours=1, id="token_cleanup")
    print_status("  ✓", "Очищення токенів (кожну годину)")
    
    scheduler.add_job(health_monitor_loop, "interval", minutes=5, args=(bot,), id="health_monitor")
    print_status("  ✓", "Моніторинг здоров'я (кожні 5 хвилин)")


    
    scheduler.add_job(auto_monthly_report_sender, "cron", day="last", hour=23, minute=0, args=(bot,), id="monthly_report_sender")
    print_status("  ✓", "Автоматичний місячний звіт (останній день місяця, 23:00)")

    from bot.services.news_excel import auto_weekly_news_report_sender
    scheduler.add_job(auto_weekly_news_report_sender, "cron", day_of_week="mon", hour=9, minute=0, args=(bot,), id="weekly_news_report")
    print_status("  ✓", "Тижневий звіт по всіх новинах (щопонеділка о 09:00)")

    scheduler.add_job(raffle_maintenance_loop, "interval", minutes=10, id="raffle_maintenance")
    print_status("  ✓", "Обслуговування розіграшів та 60-денне очищення (кожні 10 хв)")
    
    # Запускаємо scheduler
    scheduler.start()
    print_status("✅", "Планувальник запущено", indent=5)

    # Авто-відновлення незавершених хвильових розсилок змін матеріалів після рестарту
    try:
        from bot.services.wave_broadcaster import resume_pending_wave_broadcasts
        resumed_waves = await resume_pending_wave_broadcasts(bot)
        if resumed_waves:
            print_status("🌊", f"Відновлено незавершених хвильових розсилок: {resumed_waves}", indent=5)
    except Exception as wave_err:
        print_status("⚠️", f"Помилка відновлення хвильових розсилок: {wave_err}", indent=5)
    
    # Запускаємо фонові воркери
    background_tasks = [
        asyncio.create_task(build_and_reset_embeddings()),
        asyncio.create_task(survey_reminder_worker(bot)),
        asyncio.create_task(attestation_reminder_worker(bot))
    ]
    print_status("🧠", "Фонова синхронізація індексу бази знань запущена", indent=5)
    print_status("📝", "Фоновий воркер опитувань та нагадувань запущено", indent=5)
    print_status("🎓", "Фоновий воркер атестації запущено", indent=5)
    
    # Логуємо запущені задачі
    logger.info(f"Scheduler started with {len(scheduler.get_jobs())} jobs")
    for job in scheduler.get_jobs():
        logger.debug(f"Job scheduled: {job.id} - {job.trigger}")

    print()
    
    # Статус AI
    if is_openai_configured():
        print_status("🧠", "OpenAI GPT-4o-mini: налаштовано ✅")
    else:
        print_status("⚠️", "OpenAI GPT: не налаштовано (додай OPENAI_API_KEY в .env)")
    
    print_status("📚", f"Днів навчання: {DAYS_TOTAL}")
    print()
    
    # Фінальне повідомлення
    print("─" * 60)
    print_status("🍞", "Bulka Bot готовий до роботи!", indent=3)
    print("─" * 60)
    print()
    
    logger.info("🍞 Bulka Bot started successfully")
    
    # Запускаємо бота
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await dp.start_polling(
            bot,
            allowed_updates=["message", "callback_query"]
        )
    except KeyboardInterrupt:
        print("\n🛑 Бот зупинений вручну")
    except Exception as e:
        logger.critical(f"Bot polling error: {e}", send_alert=True)
        raise
    finally:
        for t in background_tasks:
            t.cancel()
        if scheduler.running:
            scheduler.shutdown(wait=False)
        await bot.session.close()
        print("💤 Сесія бота закрита")

if __name__ == "__main__":
    try:
        asyncio.run(start_bot())
    except KeyboardInterrupt:
        pass
