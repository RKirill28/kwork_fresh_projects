import logging
import pathlib

from aiogram.types import ErrorEvent, Message, CallbackQuery, BufferedInputFile
from aiogram.filters import CommandStart, StateFilter
from aiogram.filters.exception import ExceptionTypeFilter
from aiogram import Bot, Router, F
from aiogram.fsm.context import FSMContext

from services.categories_parser_service import parse
from services.kwork_api_service import (
    IKworkApiService,
    KworkApiError,
)
from services.storage_service import (
    StorageServiceException,
    get_categories,
    get_parser_delay,
    save_categories,
    save_parser_delay,
)

from business.models.category import (
    TelegramCategory,
    TelegramSubCategory,
    TelegramAttr,
    CategoryData,
)

from business.parsing_service import ParserService
from business.models.project import ProjectData

from bot.texts import SETTINGS_MENU, WELCOME_MESS, MAIN_MENU, CHOICE_CATS_MENU
from bot.exception import TelegramBotException
from bot.states import Menu
from bot.keyboards import *
from bot.services.category_service import (
    build_category_data,
    set_selected_cats,
    change_selected,
    build_selected_cats_text,
)
from bot.services import state_service, message_service

from config import settings


router = Router()

logger = logging.getLogger(__name__)

parsed_categories = parse(settings.file_config.cats_path)
CATEGORIES_STATE_TYPE = (
    list[TelegramCategory] | list[TelegramSubCategory] | list[TelegramAttr] | None
)


@router.error(ExceptionTypeFilter(TelegramBotException))
async def error(event: ErrorEvent, bot: Bot):
    """Отлавливает ошибки типа TelegramBotException и логгирует их"""
    user_id = None
    if event.update.callback_query is not None:
        user_id = event.update.callback_query.from_user.id
        await event.update.callback_query.answer() # если до ошибки не обработал
    elif (
        event.update.message is not None and event.update.message.from_user is not None
    ):
        user_id = event.update.message.from_user.id

    if user_id:
        await bot.send_message(
            chat_id=user_id,
            text=f"Извини, произошла ошибка: {event.exception}. Попробуйте еще раз.",
        )
    logger.critical(event.exception)


async def on_new_project(cb: CallbackQuery, project: ProjectData) -> None:
    await cb.message.answer(
        message_service.build_project_message(project),
        reply_markup=project_link(project.id)
    )


@router.callback_query(F.data == 'start_parser')
async def start_parser(cb: CallbackQuery, state: FSMContext, api_service: IKworkApiService) -> None:
    categories = get_categories(cb.from_user.id)
    if not categories:
        await cb.answer(
            "Сначала выбери нужные категории для парсинга."
            "Перейди в Главное меню > Настройки парсера > Выбор категории.",
            show_alert=True,
        )
        return

    sleep = get_parser_delay(cb.from_user.id)
    new_project_callback = lambda project: on_new_project(cb, project)

    parse_service = ParserService(
        api_service,
        on_new_project=new_project_callback,
        sleep=sleep,
        user_id=cb.from_user.id,
    )
    task = await parse_service.start(categories)

    await state.update_data(parser=parse_service)
    await state.update_data(parser_state=True)
    await state.set_state(Menu.parsing)

    await cb.answer("👏 Теперь ты будешь получать новые проекты в этот чат!")
    await cb.message.edit_reply_markup(
        reply_markup=show_parser_menu(parse_service.get_state())
    )
    try:
        await task
    except KworkApiError as e:
        logger.error(f'Did not get request {e}')
        # raise TelegramBotException('Ошибка при попытке сделать запрос.')


@router.callback_query(F.data == 'stop_parser')
async def stop_parser(cb: CallbackQuery, state: FSMContext) -> None:
    parser: ParserService | None = await state.get_value('parser') 
    if not parser:
        logger.error('Did not get parser object!')
        raise TelegramBotException('Не удалось получить объект парсера при попытке остановить его.')
    
    await parser.stop()
    await state.update_data(parser_state=False)
    await state.set_state(Menu.menu)

    await cb.answer('Парсер успешно остановлен!')
    await cb.message.edit_reply_markup(
        reply_markup=show_parser_menu(False)
    )
     

@router.callback_query(Menu.parsing)
async def parsing_alert(cb: CallbackQuery):
    await cb.answer(
        "🫷Во время работы парсера нельзя ничего настраивать!"
        " Выключить парсер можно в главном меню.",
        show_alert=True,
    )


@router.message(CommandStart())
async def start(mess: Message) -> None:
    await mess.answer(
        WELCOME_MESS.format(name=mess.from_user.first_name),
        reply_markup=show_main_menu(),
    )


@router.message(F.text.contains("Главное меню"))
async def show_menu(mess: Message, state: FSMContext) -> None:
    user_cats = get_categories(mess.from_user.id)
    cats = set_selected_cats(parsed_categories, user_cats)

    await state.update_data(main_cats=cats, res=set(user_cats))

    await state_service.init_menu_state(state)
    parser_state = await state_service.get_parser_state(state)
    if parser_state is None:
        logger.error('Did not get parser state!')
        raise TelegramBotException('Не смог получить состояние парсера.')

    await mess.answer(text=MAIN_MENU, reply_markup=show_parser_menu(parser_state))


@router.callback_query(F.data == "back_to_menu")
async def back_to_menu(cb: CallbackQuery, state: FSMContext):
    await cb.answer()

    parser_state = await state_service.get_parser_state(state)
    await cb.message.edit_text(MAIN_MENU, reply_markup=show_parser_menu(parser_state))


@router.callback_query(F.data == "back_to_settings")
async def back_to_settings(cb: CallbackQuery, state: FSMContext):
    await cb.answer()

    await cb.message.edit_text(SETTINGS_MENU, reply_markup=show_settings_parser_menu())
    await state.set_state(Menu.settings)


@router.callback_query(F.data == "settings")
async def show_settings_menu(cb: CallbackQuery, state: FSMContext):
    await cb.answer()

    await cb.message.edit_text(SETTINGS_MENU, reply_markup=show_settings_parser_menu())
    await state.set_state(Menu.settings)


@router.callback_query(F.data == "set_time_parse")
async def set_parsing_delay(cb: CallbackQuery, state: FSMContext):
    delay = get_parser_delay(cb.from_user.id)
    await cb.message.answer(
        f"Сейчас установлено: {delay} секунд.\n"
        "Введи как часто нужно првоерять биржу, в секундах, просто число:"
    )
    await cb.answer()
    await state.set_state(Menu.set_delay)


@router.message(Menu.set_delay)
async def input_parsing_delay(mess: Message, state: FSMContext):
    if not mess.text.isdigit() or mess.text is None:
        await mess.answer("Это не число! Попробуй еще раз.")
        return
    number = int(mess.text)
    save_parser_delay(number, mess.from_user.id)

    await mess.answer("✅ Успешно сохранил!")
    await mess.answer(SETTINGS_MENU, reply_markup=show_settings_parser_menu())
    await state.set_state(Menu.settings)


@router.callback_query(Menu.settings, F.data == "choice_category")
async def choose_cat_menu(cb: CallbackQuery, state: FSMContext):
    await cb.answer()

    user_cats = get_categories(cb.from_user.id)
    cats = set_selected_cats(parsed_categories, user_cats)

    await state.update_data(main_cats=cats, res=set(user_cats))

    await cb.message.edit_text(
        text=CHOICE_CATS_MENU.format(
            selected_cats_text=build_selected_cats_text(parsed_categories)
        ),
        reply_markup=get_category_menu(parsed_categories),
    )
    await state.set_state(Menu.choose_main_cat)


@router.callback_query(
    StateFilter(Menu.choose_main_cat, Menu.choose_sub_cat, Menu.choose_attr),
    F.data.contains("select"),
)
async def select_cat(cb: CallbackQuery, state: FSMContext):
    await cb.answer()

    id = int(cb.data.split(":")[-1])

    cats_key = await state_service.get_key_by_state(state)
    cats: CATEGORIES_STATE_TYPE = await state.get_value(cats_key)
    if cats is None:
        raise TelegramBotException(f"Нету {cats_key}")

    cats = change_selected(cats, id)
    await state.update_data({cats_key: cats})

    res: set[CategoryData] | None = await state.get_value("res")
    if res is None:
        logger.error('Did not get set[CategoryData]')
        raise TelegramBotException('Не смог получить set[CategoryData].')

    category_data = await build_category_data(state, id)

    if category_data in res:
        res.remove(category_data)
    else:
        res.add(category_data)

    await state.update_data(res=res)

    await cb.message.edit_reply_markup(reply_markup=get_category_menu(cats))


@router.callback_query(F.data == "back_cat")
async def back_cat(cb: CallbackQuery, state: FSMContext):
    await cb.answer()

    curr_state = await state.get_state()
    reply_markup = None
    text = None
    if curr_state == Menu.choose_main_cat:
        text = SETTINGS_MENU
        reply_markup = show_settings_parser_menu()
        await state.set_state(Menu.settings)
    elif curr_state == Menu.choose_sub_cat:
        text = CHOICE_CATS_MENU.format(
            selected_cats_text=build_selected_cats_text(parsed_categories)
        )
        reply_markup = get_category_menu(parsed_categories)
        await state.set_state(Menu.choose_main_cat)
    elif curr_state == Menu.choose_attr:
        sub_cats = await state_service.get_sub_cats(state)

        text = CHOICE_CATS_MENU.format(
            selected_cats_text=build_selected_cats_text(parsed_categories)
        )
        reply_markup = get_category_menu(sub_cats)
        await state.set_state(Menu.choose_sub_cat)
    else:
        logger.error('Did not move back, do not know state!')
        raise TelegramBotException("Не перешел назад, не знаю состояния!")
    await cb.message.edit_text(text, reply_markup=reply_markup)


@router.callback_query(
    F.data == "save",
    StateFilter(Menu.choose_main_cat, Menu.choose_sub_cat, Menu.choose_attr),
)
async def save(cb: CallbackQuery, state: FSMContext):
    res: set[CategoryData] | None = await state.get_value("res")
    if res is None:
        await cb.answer("❌ Нечего сохранять!", show_alert=True)
        return

    try:
        save_categories(cb.from_user.id, res)
    except StorageServiceException as e:
        logger.error(f'Did not save cats by error: {e}')
        raise TelegramBotException('Неудалось сохранить выбранные вами категории :(')

    await cb.message.edit_text(MAIN_MENU, reply_markup=show_parser_menu(False))
    await state.set_state(Menu.menu)
    await cb.answer("✅ Успешно сохранил!")


@router.callback_query(Menu.choose_main_cat, F.data.as_("id"))
async def choose_sub_cat(cb: CallbackQuery, state: FSMContext, id: str):
    await cb.answer()
    id = int(id)  # pyright: ignore

    cats = None
    for cat in parsed_categories:
        if cat.id == id:
            cats = cat.sub_categories
            break
    if cats is None:
        logger.error('Did not get cats!')
        raise TelegramBotException('Почему то не получил категории!')

    await state.update_data(sub_cats=cats)

    await cb.message.edit_reply_markup(reply_markup=get_category_menu(cats))
    await state.set_state(Menu.choose_sub_cat)


@router.callback_query(Menu.choose_sub_cat, F.data.as_("id"))
async def choose_attr(cb: CallbackQuery, state: FSMContext, id: str):
    id = int(id)  # pyright: ignore

    await state.update_data(sub_cat_id=id)

    sub_cats_from_state: list[TelegramSubCategory] | None = await state.get_value(
        "sub_cats"
    )
    if sub_cats_from_state is None:
        logger.error('Did not get sub_cats_from_state!')
        raise TelegramBotException('Не смог получить некоторые данные для работы приложения!')

    attrs = None
    for sub_cat in sub_cats_from_state:
        if sub_cat.id == id:
            attrs = sub_cat.attrs  # может быть пустым списком
            break

    if not attrs:
        await cb.answer("Нету атрибутов :(")
        return

    await state.update_data(attrs=attrs)

    await cb.message.edit_reply_markup(reply_markup=get_category_menu(attrs))
    await state.set_state(Menu.choose_attr)


@router.message(F.text.contains("Об авторе бота"))
async def about_author(mess: Message) -> None:
    with open('/home/roca/kwork_fresh_wants/src/bot/images/ооаоаа.jpeg', 'rb') as f:
        buff = BufferedInputFile(f.read(), 'ooaoaa')
    await mess.answer_photo(buff)
