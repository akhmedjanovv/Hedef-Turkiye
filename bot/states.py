"""FSM states of multi-step dialogs."""

from aiogram.fsm.state import State, StatesGroup


class StayStates(StatesGroup):
    other_text = State()  # «✍️ Бошқа»: the client writes who the place is for
    check_in = State()
    check_out = State()
    guests = State()


class TransferStates(StatesGroup):
    direction = State()
    airport = State()
    vehicle = State()
    date = State()
    hour = State()
    minute = State()
    flight = State()
    passengers = State()
    address = State()


class ContactStates(StatesGroup):
    """Shared final steps of bookings and transfers."""

    name = State()
    phone = State()
    comment = State()
    confirm = State()


class SupportStates(StatesGroup):
    chatting = State()


class AdminStates(StatesGroup):
    edit_value = State()
    edit_price = State()
    photos = State()
    location = State()
    broadcast = State()
    broadcast_confirm = State()
    hostel_time = State()  # 🕑 the hostel check-in or check-out time


class NewPropertyStates(StatesGroup):
    name = State()
    district = State()
    address = State()
    description = State()


class NewRoomStates(StatesGroup):
    name = State()
    capacity = State()
    price = State()
    quantity = State()
