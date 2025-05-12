import asyncio
import logging
import sqlite3
import pytz
import os  # <-- добавили эту строку
from datetime import datetime
from pathlib import Path
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardMarkup,
    KeyboardButton
)

API_TOKEN = os.getenv("TOKEN")  # <-- изменили эту строку
SECRET_PASSWORD = "1"
ADMIN_PASSWORD = "321"
TIME_ZONE = pytz.timezone("Europe/Minsk")
ACTIVE_COURIERS_FILE = 'active_couriers.txt'

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

bot = Bot(token=API_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

class Form(StatesGroup):
    role = State()
    courier_password = State()
    restaurant_password = State()
    admin_password = State()
    tariff = State()
    restaurant_name = State()
    time = State()
    packages = State()
    distance = State()
    add_to_existing = State()

conn = sqlite3.connect('restaurants.db', check_same_thread=False)
conn.execute('CREATE TABLE IF NOT EXISTS restaurants (user_id INTEGER PRIMARY KEY, name TEXT, tariff TEXT)')

pending_updates = {}

def file_operation(filename: str, mode: str, data=None):
    try:
        Path(filename).touch(exist_ok=True)
        with open(filename, mode, encoding='utf-8') as f:
            if mode == 'r':
                return f.read().strip()
            if mode == 'a':
                f.write(f"{data}\n")
            if mode == 'w':
                f.seek(0)
                f.truncate()
                f.write(str(data))
        return ''
    except Exception as e:
        logger.error(f"File error ({filename}): {e}")
        return ''

def get_couriers():
    try:
        return [int(line) for line in file_operation('courier_id.txt', 'r').splitlines() if line]
    except:
        return []

def get_active_couriers():
    try:
        return [int(line) for line in file_operation(ACTIVE_COURIERS_FILE, 'r').splitlines() if line]
    except:
        return []

def add_active_courier(courier_id: int):
    active = get_active_couriers()
    if courier_id not in active:
        active.append(courier_id)
        file_operation(ACTIVE_COURIERS_FILE, 'w', '\n'.join(map(str, active)))
        file_operation('courier_index.txt', 'w', 0)

def remove_active_courier(courier_id: int):
    active = get_active_couriers()
    if courier_id in active:
        active.remove(courier_id)
        file_operation(ACTIVE_COURIERS_FILE, 'w', '\n'.join(map(str, active)))
        file_operation('courier_index.txt', 'w', 0)

def next_courier():
    couriers = get_active_couriers()
    if not couriers:
        return None
    
    try:
        idx = int(file_operation('courier_index.txt', 'r') or 0)
        idx = idx % len(couriers)
    except ValueError:
        idx = 0
    
    current = couriers[idx]
    new_idx = (idx + 1) % len(couriers)
    file_operation('courier_index.txt', 'w', new_idx)
    
    return current

def order_id_generator():
    try:
        counter = int(file_operation('order_counter.txt', 'r') or 0)
    except ValueError:
        counter = 0
    counter += 1
    file_operation('order_counter.txt', 'w', counter)
    return f"Заказ #{counter}"

async def save_order(order_data: dict):
    try:
        current_time = datetime.now(TIME_ZONE)
        with open('orders.txt', 'a', encoding='utf-8') as f:
            f.write(
                f"{order_data['id']}|{order_data['user_id']}|{order_data['restaurant']}|"
                f"{order_data['time']}|{order_data['packages']}|{', '.join(order_data['distances'])}|"
                f"{order_data['price']}|pending|"
                f"{current_time.strftime('%Y-%m-%d')}|"
                f"{current_time.strftime('%H:%M:%S')}|None\n"
            )
    except Exception as e:
        logger.error(f"Order save error: {e}")

async def update_order_status(order_id: str, new_status: str, courier_id: int = None):
    try:
        with open('orders.txt', 'r+', encoding='utf-8') as f:
            lines = []
            for line in f:
                if line.startswith(f"{order_id}|"):
                    parts = line.strip().split('|')
                    while len(parts) < 11:
                        parts.append('None')
                    parts[7] = new_status
                    if courier_id:
                        parts[10] = str(courier_id)
                    line = '|'.join(parts) + '\n'
                lines.append(line)
            f.seek(0)
            f.writelines(lines)
            f.truncate()
    except Exception as e:
        logger.error(f"Order update error: {e}")

async def send_to_courier(order: dict, keyboard: InlineKeyboardMarkup):
    courier_id = next_courier()
    if courier_id:
        try:
            await bot.send_message(
                courier_id,
                f"?? Новый заказ {order['id']}!\n"
                f"?? {order['restaurant']}\n"
                f"? {order['time']}\n"
                f"?? {order['packages']} посылок\n"
                f"?? {', '.join(order['distances'])}",
                reply_markup=keyboard
            )
            return True
        except Exception as e:
            logger.error(f"Error sending to courier {courier_id}: {e}")
            return await redirect_order(order['id'])
    return False

async def redirect_order(order_id: str):
    order_data = None
    with open('orders.txt', 'r', encoding='utf-8') as f:
        for line in f:
            if line.startswith(f"{order_id}|"):
                parts = line.strip().split('|')
                order_data = {
                    'id': parts[0],
                    'restaurant': parts[2],
                    'time': parts[3],
                    'packages': parts[4],
                    'distances': parts[5].split(', '),
                    'price': parts[6]
                }
                break
    
    if not order_data:
        logger.error(f"Order {order_id} not found for redirect")
        return

    courier_id = next_courier()
    if courier_id:
        try:
            await bot.send_message(
                courier_id,
                f"?? Перенаправленный заказ {order_data['id']}!\n"
                f"?? {order_data['restaurant']}\n"
                f"? {order_data['time']}\n"
                f"?? {order_data['packages']} посылок\n"
                f"?? {', '.join(order_data['distances'])}",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                    InlineKeyboardButton(text="? Принять", callback_data=f"accept_{order_data['id']}"),
                    InlineKeyboardButton(text="? Отказаться", callback_data=f"decline_{order_data['id']}")
                ]])
            )
        except Exception as e:
            logger.error(f"Error sending to courier {courier_id}: {e}")
            return await redirect_order(order_id)
    else:
        await bot.send_message(file_operation('admin_id.txt', 'r'), f"?? Заказ {order_id} отклонен всеми!")

@dp.message(CommandStart())
async def start(message: types.Message, state: FSMContext):
    couriers = get_couriers()
    if message.from_user.id in couriers:
        if message.from_user.id in get_active_couriers():
            markup = ReplyKeyboardMarkup(
                keyboard=[[KeyboardButton(text="Закрыть смену")]],
                resize_keyboard=True
            )
        else:
            markup = ReplyKeyboardMarkup(
                keyboard=[[KeyboardButton(text="Начать смену")]],
                resize_keyboard=True
            )
        await message.answer("?? Добро пожаловать назад!", reply_markup=markup)
        return
    
    await state.set_state(Form.role)
    await message.answer(
        "?? Добро пожаловать! Выберите тип регистрации:", 
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text=t)] for t in ["Регистрация курьера", "Регистрация заведения", "Администратор"]],
            resize_keyboard=True
        )
    )

@dp.message(Form.role)
async def process_role(message: types.Message, state: FSMContext):
    roles = {
        "Регистрация курьера": (Form.courier_password, "курьера"),
        "Регистрация заведения": (Form.restaurant_password, "заведения"), 
        "Администратор": (Form.admin_password, "администратора")
    }
    if message.text in roles:
        await state.set_state(roles[message.text][0])
        await message.answer(f"?? Введите пароль для {roles[message.text][1]}:", reply_markup=types.ReplyKeyboardRemove())
    else:
        await message.answer("? Пожалуйста, выберите вариант из меню")

@dp.message(Form.courier_password)
async def courier_auth(message: types.Message, state: FSMContext):
    if message.text == SECRET_PASSWORD:
        couriers = get_couriers()
        if message.from_user.id not in couriers:
            file_operation('courier_id.txt', 'a', message.from_user.id)
            reply_markup = ReplyKeyboardMarkup(
                keyboard=[[KeyboardButton(text="Начать смену")]],
                resize_keyboard=True
            )
            await message.answer("? Вы зарегистрированы как курьер!", reply_markup=reply_markup)
        else:
            reply_markup = ReplyKeyboardMarkup(
                keyboard=[[KeyboardButton(text="Начать смену")]],
                resize_keyboard=True
            )
            await message.answer("?? Вы уже зарегистрированы!", reply_markup=reply_markup)
    else:
        await message.answer("? Неверный пароль!")
    await state.clear()

@dp.message(Form.admin_password)
async def admin_auth(message: types.Message, state: FSMContext):
    if message.text == ADMIN_PASSWORD:
        file_operation('admin_id.txt', 'w', message.from_user.id)
        await message.answer(
            "? Вы авторизованы как администратор!", 
            reply_markup=ReplyKeyboardMarkup(
                keyboard=[[KeyboardButton(text="ПОЛУЧИТЬ ОТЧЁТ")]],
                resize_keyboard=True
            )
        )
    else:
        await message.answer("? Неверный пароль!")
    await state.clear()

@dp.message(Form.restaurant_password)
async def restaurant_auth(message: types.Message, state: FSMContext):
    if message.text == SECRET_PASSWORD:
        await state.set_state(Form.tariff)
        await message.answer(
            "?? Выберите тариф для вашего заведения:",
            reply_markup=ReplyKeyboardMarkup(
                keyboard=[
                    [KeyboardButton(text="5/5"), KeyboardButton(text="5/6")],
                    [KeyboardButton(text="6/6"), KeyboardButton(text="6/7")],
                    [KeyboardButton(text="7/7"), KeyboardButton(text="7/8")]
                ],
                resize_keyboard=True
            )
        )
    else:
        await message.answer("? Неверный пароль!")
        await state.clear()

@dp.message(Form.tariff)
async def set_tariff(message: types.Message, state: FSMContext):
    valid_tariffs = ["5/5", "5/6", "6/6", "6/7", "7/7", "7/8"]
    if message.text not in valid_tariffs:
        await message.answer("? Выберите предложенный тариф!")
        return
    
    await state.update_data(tariff=message.text)
    await state.set_state(Form.restaurant_name)
    await message.answer("?? Введите название вашего заведения:", reply_markup=types.ReplyKeyboardRemove())

@dp.message(Form.restaurant_name)
async def set_restaurant(message: types.Message, state: FSMContext):
    data = await state.get_data()
    tariff = data.get('tariff', '7/8')
    conn.execute('INSERT OR REPLACE INTO restaurants VALUES (?, ?, ?)', 
                (message.from_user.id, message.text, tariff))
    conn.commit()
    await state.clear()
    await message.answer(f"? Регистрация завершена! Ваше заведение: {message.text}")
    await show_restaurant_menu(message.from_user.id)

async def show_restaurant_menu(user_id: int):
    await bot.send_message(
        user_id,
        "Выберите действие:",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text="Создать новый заказ")],
                [KeyboardButton(text="Получить отчёт")]
            ],
            resize_keyboard=True
        )
    )

def get_restaurant_tariff(user_id: int):
    try:
        row = conn.execute('SELECT tariff FROM restaurants WHERE user_id=?', (user_id,)).fetchone()
        return row[0] if row else '7/8'
    except:
        return '7/8'

async def create_order_flow(message: types.Message, state: FSMContext, main_order_id: str = None):
    if main_order_id:
        await state.update_data(main_order_id=main_order_id)
    
    await state.set_state(Form.time)
    await message.answer(
        "? Выберите время:", 
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text=t) for t in ["15 мин", "20 мин", "30 мин", "45 мин", "1 час", "1.5 часа", "2 часа"]]
            ],
            resize_keyboard=True
        )
    )

@dp.message(Form.time)
async def set_time(message: types.Message, state: FSMContext):
    if message.text in ["15 мин", "20 мин", "30 мин", "45 мин", "1 час", "1.5 часа", "2 часа"]:
        await state.update_data(time=message.text)
        await state.set_state(Form.packages)
        await message.answer(
            "?? Количество посылок (1-5):", 
            reply_markup=ReplyKeyboardMarkup(
                keyboard=[[KeyboardButton(text=str(i)) for i in range(1,6)]],
                resize_keyboard=True
            )
        )

@dp.message(Form.packages)
async def set_packages(message: types.Message, state: FSMContext):
    if message.text.isdigit() and 1 <= int(message.text) <=5:
        await state.update_data(packages=int(message.text), current_package=1, distances=[])
        await ask_distance(message)
        await state.set_state(Form.distance)

async def ask_distance(message: types.Message):
    await message.answer(
        "?? Укажите расстояние:", 
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="Ближнее"), KeyboardButton(text="Дальнее")]],
            resize_keyboard=True
        )
    )

@dp.message(Form.distance)
async def process_distance(message: types.Message, state: FSMContext):
    data = await state.get_data()
    
    if 'distances' not in data:
        data['distances'] = []
    
    data['distances'].append(message.text)
    
    if data['current_package'] < data['packages']:
        await state.update_data(current_package=data['current_package']+1)
        await ask_distance(message)
        return
    
    if 'main_order_id' in data:
        main_order_id = data['main_order_id']
        await update_existing_order(main_order_id, message.from_user.id, data)
        
        await message.answer(
            "? Дополнительные посылки добавлены!",
            reply_markup=ReplyKeyboardMarkup(
                keyboard=[
                    [KeyboardButton(text="Добавить к этому заказу")],
                    [KeyboardButton(text="Создать новый заказ")],
                    [KeyboardButton(text="Получить отчёт")]
                ],
                resize_keyboard=True
            )
        )
        await state.clear()
        return
    
    tariff = get_restaurant_tariff(message.from_user.id)
    near_price, far_price = map(int, tariff.split('/'))
    PRICES = {"Ближнее": near_price, "Дальнее": far_price}
    
    order = {
        'id': order_id_generator(),
        'user_id': message.from_user.id,
        'restaurant': conn.execute('SELECT name FROM restaurants WHERE user_id=?', (message.from_user.id,)).fetchone()[0],
        'time': data['time'],
        'packages': data['packages'],
        'distances': data['distances'],
        'price': sum(PRICES[d] for d in data['distances'])
    }
    
    await save_order(order)
    asyncio.create_task(remind_courier(order['id']))
    
    if await send_to_courier(order, InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="? Принять", callback_data=f"accept_{order['id']}"),
        InlineKeyboardButton(text="? Отказаться", callback_data=f"decline_{order['id']}")
    ]])):
        await message.answer(
            f"? Основной заказ {order['id']} создан!",
            reply_markup=ReplyKeyboardMarkup(
                keyboard=[
                    [KeyboardButton(text="Добавить к этому заказу")],
                    [KeyboardButton(text="Создать новый заказ")],
                    [KeyboardButton(text="Получить отчёт")]
                ],
                resize_keyboard=True
            )
        )
    else:
        await message.answer("?? Нет курьеров!")
    
    await state.clear()

@dp.message(lambda message: message.text == "Добавить к этому заказу")
async def add_to_existing_order(message: types.Message, state: FSMContext):
    last_order = get_last_order_for_restaurant(message.from_user.id)
    if last_order:
        await state.update_data(
            main_order_id=last_order['id'],
            user_id=message.from_user.id
        )
        await state.set_state(Form.packages)
        await message.answer(
            "?? Введите количество дополнительных посылок:",
            reply_markup=ReplyKeyboardMarkup(
                keyboard=[[KeyboardButton(text=str(i)) for i in range(1,6)]],
                resize_keyboard=True
            )
        )
    else:
        await message.answer("?? Нет активных заказов для добавления!")

@dp.message(lambda message: message.text == "Создать новый заказ")
async def create_new_order_handler(message: types.Message, state: FSMContext):
    restaurant = conn.execute('SELECT name FROM restaurants WHERE user_id=?', 
                             (message.from_user.id,)).fetchone()
    if not restaurant:
        await message.answer("? Сначала зарегистрируйте заведение!")
        return
    await create_order_flow(message, state)

@dp.message(lambda message: message.text == "Получить отчёт")
async def send_restaurant_report(message: types.Message):
    try:
        user_id = message.from_user.id
        restaurant = conn.execute('SELECT name FROM restaurants WHERE user_id=?', 
                                 (user_id,)).fetchone()
        if not restaurant:
            await message.answer("? Вы не зарегистрированы как заведение!")
            return
        
        report = await generate_restaurant_report(user_id)
        await message.answer(report)
        await show_restaurant_menu(user_id)
        
    except Exception as e:
        logger.error(f"Restaurant report error: {e}")
        await message.answer("? Ошибка формирования отчёта")

async def update_existing_order(order_id: str, user_id: int, data: dict):
    try:
        tariff = get_restaurant_tariff(user_id)
        near_price, far_price = map(int, tariff.split('/'))
        PRICES = {"Ближнее": near_price, "Дальнее": far_price}
        
        pending_updates[order_id] = {
            'added_packages': data['packages'],
            'added_distances': data['distances'],
            'added_price': sum(PRICES[d] for d in data['distances'])
        }
        
        courier_id = get_courier_for_order(order_id)
        if courier_id:
            await bot.send_message(
                courier_id,
                f"?? К заказу {order_id} добавлено:\n"
                f"Посылки: {data['packages']}\n"
                f"Расстояния: {', '.join(data['distances'])}",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                    InlineKeyboardButton(text="? Подтвердить", callback_data=f"confirm_{order_id}"),
                    InlineKeyboardButton(text="? Отменить", callback_data=f"cancel_{order_id}")
                ]])
            )
    except Exception as e:
        logger.error(f"Error in update_existing_order: {e}")

@dp.callback_query(lambda c: c.data.startswith(('confirm_', 'cancel_')))
async def handle_additional_packages(callback: types.CallbackQuery):
    action, order_id = callback.data.split('_', 1)
    
    if order_id not in pending_updates:
        await callback.answer("?? Изменения уже обработаны")
        return
    
    update_data = pending_updates.pop(order_id)
    
    try:
        with open('orders.txt', 'r', encoding='utf-8') as f:
            parts = None
            for line in f:
                if line.startswith(f"{order_id}|"):
                    parts = line.strip().split('|')
                    break
            
            if not parts:
                raise Exception("Order not found")
            
            restaurant_id = int(parts[1])

        if action == 'confirm':
            new_packages = int(parts[4]) + update_data['added_packages']
            new_distances = parts[5] + ', ' + ', '.join(update_data['added_distances'])
            new_price = int(parts[6]) + update_data['added_price']
            
            with open('orders.txt', 'r+', encoding='utf-8') as f:
                lines = []
                for line in f:
                    if line.startswith(f"{order_id}|"):
                        new_line = (
                            f"{parts[0]}|{parts[1]}|{parts[2]}|{parts[3]}|"
                            f"{new_packages}|{new_distances}|{new_price}|"
                            f"{parts[7]}|{parts[8]}|{parts[9]}|{parts[10]}"
                        )
                        lines.append(new_line + '\n')
                    else:
                        lines.append(line)
                f.seek(0)
                f.writelines(lines)
                f.truncate()
            
            await callback.answer("Дополнительные посылки подтверждены!")
            await bot.send_message(
                restaurant_id,
                f"? Курьер подтвердил добавление к заказу {order_id}"
            )
        else:
            await callback.answer("Дополнительные посылки отменены!")
            await bot.send_message(
                restaurant_id,
                f"? Курьер отклонил добавление к заказу {order_id}"
            )
        
        await callback.message.delete()
    except Exception as e:
        logger.error(f"Error processing additional packages: {e}")
        await callback.answer("?? Произошла ошибка при обработке запроса")

@dp.callback_query(lambda c: c.data.startswith('accept_'))
async def handle_order_accept(callback: types.CallbackQuery):
    order_id = callback.data.split('_', 1)[1]
    courier_id = callback.from_user.id
    await update_order_status(order_id, 'accepted', courier_id)
    
    try:
        with open('orders.txt', 'r', encoding='utf-8') as f:
            for line in f:
                if line.startswith(f"{order_id}|"):
                    parts = line.strip().split('|')
                    restaurant_id = int(parts[1])
                    break
        
        await bot.send_message(
            restaurant_id,
            f"? Заказ {order_id} принят курьером @{callback.from_user.username}"
        )
        
        await callback.message.edit_reply_markup(
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="? Заказ доставлен", callback_data=f"delivered_{order_id}")
            ]])
        )
        await callback.answer(f"Вы приняли заказ {order_id}")
    except Exception as e:
        logger.error(f"Error updating message: {e}")
        await callback.answer("Ошибка обновления статуса")

@dp.callback_query(lambda c: c.data.startswith('decline_'))
async def handle_order_decline(callback: types.CallbackQuery):
    order_id = callback.data.split('_', 1)[1]
    await update_order_status(order_id, 'declined')
    await callback.message.delete()
    await callback.answer(f"Заказ {order_id} отклонен")
    await redirect_order(order_id)

@dp.callback_query(lambda c: c.data.startswith('delivered_'))
async def handle_delivery_confirmation(callback: types.CallbackQuery):
    order_id = callback.data.split('_', 1)[1]
    await update_order_status(order_id, 'delivered')
    
    try:
        with open('orders.txt', 'r', encoding='utf-8') as f:
            for line in f:
                if line.startswith(f"{order_id}|"):
                    parts = line.strip().split('|')
                    restaurant_id = int(parts[1])
                    break
        
        await bot.send_message(
            restaurant_id,
            f"?? Заказ {order_id} был доставлен!"
        )
        
        await callback.message.delete()
        await callback.answer(f"Заказ {order_id} отмечен как доставленный")
    except Exception as e:
        logger.error(f"Delivery confirmation error: {e}")
        await callback.answer("Ошибка обновления статуса")

def get_last_order_for_restaurant(user_id: int):
    try:
        with open('orders.txt', 'r', encoding='utf-8') as f:
            lines = f.readlines()
            for line in reversed(lines):
                parts = line.strip().split('|')
                if int(parts[1]) == user_id and parts[7] == 'accepted':
                    return {'id': parts[0], 'courier_id': parts[10]}
    except:
        return None

def get_courier_for_order(order_id: str):
    try:
        with open('orders.txt', 'r', encoding='utf-8') as f:
            for line in f:
                if line.startswith(f"{order_id}|"):
                    parts = line.strip().split('|')
                    return int(parts[10]) if parts[10] != 'None' else None
    except:
        return None

async def check_order_status(order_id: str) -> str:
    with open('orders.txt', 'r', encoding='utf-8') as f:
        for line in f:
            if line.startswith(f"{order_id}|"):
                parts = line.strip().split('|')
                return parts[7]
    return 'not_found'

async def remind_courier(order_id: str):
    await asyncio.sleep(9999)
    if await check_order_status(order_id) == 'pending':
        await redirect_order(order_id)
        if admin_id := file_operation('admin_id.txt', 'r'):
            await bot.send_message(
                admin_id,
                f"?? Заказ {order_id} не был принят вовремя! Перенаправлен следующему курьеру."
            )

@dp.message(lambda message: message.text == "ПОЛУЧИТЬ ОТЧЁТ")
async def send_report(message: types.Message):
    try:
        admin_id = file_operation('admin_id.txt', 'r')
        if not admin_id.isdigit():
            return await message.answer("? Администратор не авторизован!")       
        if str(message.from_user.id) != admin_id:
            return await message.answer("? Вы не администратор!")        
        report = await generate_report()
        await bot.send_message(
            chat_id=message.from_user.id,
            text=report
        )
    except Exception as e:
        logger.error(f"Report error: {e}")
        await message.answer("? Ошибка формирования отчёта")

async def generate_restaurant_report(user_id: int):
    try:
        report_data = {
            'packages': 0,
            'price': 0,
            'accepted': 0,
            'declined': 0,
            'pending': 0,
            'delivered': 0
        }
        
        today = datetime.now(TIME_ZONE).strftime("%Y-%m-%d")
        restaurant_name = conn.execute('SELECT name FROM restaurants WHERE user_id=?', 
                                      (user_id,)).fetchone()[0]
        
        with open('orders.txt', 'r', encoding='utf-8') as f:
            for line in f:
                parts = line.strip().split('|')
                if len(parts) < 11:
                    continue
                if int(parts[1]) == user_id and parts[8] == today:
                    packages = int(parts[4]) if parts[4].isdigit() else 0
                    price = int(parts[6]) if parts[6].isdigit() else 0
                    status = parts[7]
                    
                    report_data['packages'] += packages
                    report_data['price'] += price
                    report_data[status] += packages
        
        report_text = (
            f"?? Отчёт заведения {restaurant_name} за {datetime.now(TIME_ZONE).strftime('%d.%m.%Y')}:\n\n"
            f"• Всего посылок: {report_data['packages']}\n"
            f"• Общая сумма: {report_data['price']} руб.\n"
            f"• Принято курьерами: {report_data['accepted']}\n"
            f"• Отклонено курьерами: {report_data['declined']}\n"
            f"• Ожидает принятия: {report_data['pending']}\n"
            f"• Успешно доставлено: {report_data['delivered']}\n"
        )
        
        return report_text if report_data['packages'] > 0 else "?? За сегодня посылок не было"
    
    except Exception as e:
        logger.error(f"Restaurant report generation error: {e}")
        return "Не удалось сформировать отчёт"

async def generate_report():
    try:
        report_data = {
            'total': {'packages': 0, 'price': 0, 'accepted': 0, 'declined': 0, 'pending': 0, 'delivered': 0},
            'restaurants': {},
            'couriers': {}
        }       
        today = datetime.now(TIME_ZONE).strftime("%Y-%m-%d")
        today_orders = []       
        with open('orders.txt', 'r', encoding='utf-8') as f:
            for line in f:
                parts = line.strip().split('|')
                if len(parts) < 11:
                    continue
                if parts[8] == today:
                    today_orders.append(parts)      
        for parts in today_orders:
            restaurant = parts[2]
            status = parts[7]
            packages = int(parts[4]) if parts[4].isdigit() else 0
            price = int(parts[6]) if parts[6].isdigit() else 0
            courier_id = parts[10] if parts[10] != 'None' else None           
            report_data['total']['packages'] += packages
            report_data['total']['price'] += price
            report_data['total'][status] += packages          
            if restaurant not in report_data['restaurants']:
                report_data['restaurants'][restaurant] = {
                    'packages': 0, 'price': 0, 'accepted': 0, 'declined': 0, 'pending': 0, 'delivered': 0
                }
            report_data['restaurants'][restaurant]['packages'] += packages
            report_data['restaurants'][restaurant]['price'] += price
            report_data['restaurants'][restaurant][status] += packages           
            if status in ['accepted', 'delivered'] and courier_id:
                if courier_id not in report_data['couriers']:
                    report_data['couriers'][courier_id] = {
                        'packages': 0, 'price': 0, 'delivered': 0
                    }
                report_data['couriers'][courier_id]['packages'] += packages
                report_data['couriers'][courier_id]['price'] += price
                if status == 'delivered':
                    report_data['couriers'][courier_id]['delivered'] += packages
      
        report_text = f"?? Ежедневный отчёт за {datetime.now(TIME_ZONE).strftime('%d.%m.%Y')}:\n\n"
        report_text += "?? ОБЩАЯ СТАТИСТИКА:\n"
        report_text += f"• Всего посылок: {report_data['total']['packages']}\n"
        report_text += f"• Общая сумма: {report_data['total']['price']} руб.\n"
        report_text += f"• Принято: {report_data['total']['accepted']}\n"
        report_text += f"• Отклонено: {report_data['total']['declined']}\n"
        report_text += f"• В ожидании: {report_data['total']['pending']}\n"
        report_text += f"• Доставлено: {report_data['total']['delivered']}\n"
        report_text += f"?? Активные курьеры: {len(get_active_couriers())}\n\n"        
        report_text += "?? СТАТИСТИКА ПО ЗАВЕДЕНИЯМ:\n"
        for restaurant, data in report_data['restaurants'].items():
            report_text += (
                f"?? {restaurant}:\n"
                f"   > Посылок: {data['packages']}\n"
                f"   > Сумма: {data['price']} руб.\n"
                f"   > Принято: {data['accepted']}\n"
                f"   > Отклонено: {data['declined']}\n"
                f"   > В ожидании: {data['pending']}\n"
                f"   > Доставлено: {data['delivered']}\n\n"
            )       
        report_text += "?? СТАТИСТИКА ПО КУРЬЕРАМ:\n"
        for courier_id, data in report_data['couriers'].items():
            report_text += (
                f"?? Курьер {courier_id}:\n"
                f"   > Всего посылок: {data['packages']}\n"
                f"   > Заработано: {data['price']} руб.\n"
                f"   > Доставлено: {data['delivered']}\n\n"
            )      
        return report_text if report_data['total']['packages'] > 0 else "?? За сегодня посылок не было"
    except Exception as e:
        logger.error(f"Report generation error: {e}")
        return "Не удалось сформировать полный отчёт"

async def schedule_cleanup():
    while True:
        now = datetime.now(TIME_ZONE)
        if now.hour == 23 and now.minute == 59:
            with open('orders.txt', 'w') as f:
                f.truncate()
            logger.info("Daily orders cleanup performed")
        await asyncio.sleep(60)

@dp.message(lambda message: message.text == "Начать смену")
async def start_shift(message: types.Message):
    add_active_courier(message.from_user.id)
    await message.answer(
        "?? Смена начата! Теперь вы будете получать заказы.",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="Закрыть смену")]],
            resize_keyboard=True
        )
    )

@dp.message(lambda message: message.text == "Закрыть смену")
async def end_shift(message: types.Message):
    remove_active_courier(message.from_user.id)
    await message.answer(
        "?? Смена закрыта! Заказы больше не будут поступать.",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="Начать смену")]],
            resize_keyboard=True
        )
    )

@dp.message()
async def handle_unprocessed(message: types.Message):
    await message.answer("?? Пожалуйста, используйте кнопки меню для взаимодействия с ботом")

async def on_startup():
    asyncio.create_task(schedule_cleanup())

if __name__ == '__main__':
    required_files = [
        'admin_id.txt', 'courier_id.txt', 'orders.txt',
        'courier_index.txt', 'order_counter.txt', ACTIVE_COURIERS_FILE,
        'order_history.txt'
    ]
    for file in required_files:
        Path(file).touch(exist_ok=True)
    
    dp.startup.register(on_startup)
    dp.run_polling(bot)