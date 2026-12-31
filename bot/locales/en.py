"""English."""

STRINGS: dict[str, str] = {
    # ------------------------------------------------------------------ common
    "welcome": (
        "Hello, <b>{name}</b>! 👋\n\n"
        "Welcome to <b>{brand}</b>!\n\n"
        "Here you can:\n"
        "🏨 request a hostel or a 6–12 month apartment in Istanbul,\n"
        "🚖 order an airport pickup or drop-off transfer,\n"
        "ℹ️ get useful tips about the city.\n\n"
        "Choose a section from the menu below 👇"
    ),
    "main_menu": "🏠 Main menu. Choose a section 👇",
    "menu_placeholder": "Choose a section 👇",
    "choose_lang": "🌐 Choose a language:",
    "lang_saved": "✅ Saved",
    "lang_changed": "✅ Language changed.",
    "cancelled": "❌ Cancelled. You are back in the main menu 👇",
    "use_menu": "Please use the menu below 👇",
    "unexpected_input": "⚠️ Please send the requested information or tap «❌ Cancel».",
    "send_text_please": "⚠️ Please send your answer as text.",
    "expired": "This button has expired. Please start again from the menu.",
    "error": "⚠️ An unexpected error occurred. Please try again a bit later.",
    "help": (
        "ℹ️ <b>How to use the bot</b>\n\n"
        "🏨 <b>Stays</b> — a hostel or a 6–12 month apartment: choose the type, the district and who it's for, "
        "and the admin will contact you\n"
        "🚖 <b>Transfer</b> — airport pickup and drop-off\n"
        "📋 <b>My orders</b> — booking status and cancellation\n"
        "ℹ️ <b>Useful info</b> — tips about Istanbul\n"
        "📞 <b>Contacts</b> — talk to a manager\n\n"
        "Commands: /start — main menu, /orders — my orders, /lang — language, /cancel — cancel"
    ),
    "not_admin": (
        "⛔ This button is for the bot's admins only.\n\n"
        "Your ID: {id} — send it to the bot owner to become an admin (ADMIN_IDS)."
    ),
    # ------------------------------------------------------------ reply buttons
    "btn_stays": "🏨 Stays",
    "btn_transfer": "🚖 Transfer",
    "btn_orders": "📋 My orders",
    "btn_info": "ℹ️ Useful info",
    "btn_contacts": "📞 Contacts",
    "btn_lang": "🌐 Language",
    "btn_admin": "⚙️ Admin panel",
    "btn_cancel": "❌ Cancel",
    "btn_skip": "➡️ Skip",
    "btn_share_phone": "📱 Share my number",
    "btn_share_location": "📍 Share my location",
    "btn_main_menu": "🏠 Main menu",
    # ----------------------------------------------------------- inline buttons
    "btn_back": "⬅️ Back",
    "btn_confirm": "✅ Confirm",
    "btn_book": "📅 Book now",
    "btn_photos": "🖼 All photos ({n})",
    "btn_map": "📍 Show on map",
    "btn_done": "✅ Done",
    "btn_yes_cancel": "✅ Yes, cancel it",
    "btn_no": "⬅️ No, go back",
    # ----------------------------------------------------------------- calendar
    "months": "January,February,March,April,May,June,July,August,September,October,November,December",
    "weekdays_short": "Mo,Tu,We,Th,Fr,Sa,Su",
    "weekdays": "Monday,Tuesday,Wednesday,Thursday,Friday,Saturday,Sunday",
    # ------------------------------------------- plural forms (separated by |)
    "pl_nights": "night|nights",
    "pl_people": "person|people",
    # ----------------------------------------------------------- property kinds
    "kind_hostel": "Hostel",
    "kind_apartment": "Apartment",
    "kinds_hostel": "Hostel",
    "kinds_apartment": "Apartment (6–12 months)",
    # -------------------------------------------------------------------- stays
    "stays_empty": "😔 There are no places in this section yet. If you have questions, message the admin 👇",
    "stays_choose_kind": "🏨 <b>Stays</b>\n\nWhat type of place are you looking for?",
    "stays_choose_district": "📍 Which district?",
    "district_other": "Other area",
    "btn_price": "💰 Ask the price",
    "price_request_sent": (
        "✅ Your request has been sent to the admin: <b>{name}</b>\n\n"
        "We'll reply here with the price soon. Any other questions? Just write here.\n\n"
        "When you're done, tap «🏠 Main menu»."
    ),
    "booking_off": "Booking in the bot is closed for now. Send a request in «🏨 Stays» — the admin will contact you.",
    "stays_choose_audience": "👥 Who is the place for?",
    "aud_student": "🎓 Student",
    "aud_family": "👨‍👩‍👧 Family",
    "aud_other": "✍️ Other",
    "ask_other_text": (
        "✍️ Write who the place is for and what you need.\n\n"
        "For example: «2 workers» or «tourist, for 1 week»."
    ),
    "other_text_saved": "✅ Got it: «{text}»",
    "bad_other_text": "⚠️ Please write 2 to 200 characters.",
    "stays_no_match": (
        "😔 There's no suitable place in this district yet.\n\n"
        "Send a request — the admin will find an option for you and reply here."
    ),
    "btn_request_place": "📩 Send a request",
    "lead_sent": (
        "📩 <b>Your request has been sent to the admin!</b>\n\n"
        "{kind} · 📍 {district}\n{audience}{dates}\n"
        "👨‍💼 The admin will contact you soon.\n{hint}"
    ),
    "lead_hint": "💬 Any questions? Write here and we'll pass them on to the admin.",
    "lead_hint_button": (
        "💬 Any questions? Write here. Or tap «✍️ Write to the admin» — a chat with the admin opens "
        "with your request already typed, just send it."
    ),
    # Plain text (not HTML): typed into the client's message field in the admin's chat.
    "lead_draft": (
        "Hello! I'm writing about my request in the bot: {kind}, {district} district, for: {audience}{dates}."
    ),
    "lead_draft_dates": ", from {check_in} to {check_out}",
    "lead_dates": "📅 <b>{check_in}</b> — <b>{check_out}</b> · {nights}",
    "btn_write_admin": "✍️ Write to the admin",
    "card_prices": "💰 <b>Prices (per night):</b>",
    "card_room_line": "• {name} — <b>{price}</b> (👤 {capacity})",
    "no_photos": "No photos have been added for this place yet",
    "no_location": "No location is set for this place",
    "not_available": "😔 This place is not available for booking right now",
    "choose_room": "🏨 <b>{name}</b>\n\nChoose a room or bed type:",
    "room_btn": "{name} — {price}",
    "stay_header": "🏨 <b>{prop}</b>\n🛏 {room}",
    "ask_check_in": "📅 Choose your <b>check-in date</b>:",
    "ask_check_out": "📅 Now choose your <b>check-out date</b>:",
    "ask_guests": "👥 How many guests?",
    "line_check_in": "✅ Check-in: <b>{date}</b>",
    "line_check_out": "✅ Check-out: <b>{date}</b> ({nights})",
    "line_guests": "✅ Guests: <b>{guests}</b>",
    "no_availability": (
        "😔 Unfortunately, there is nothing of this type available from {check_in} to {check_out}. "
        "Please try other dates."
    ),
    "no_availability_alert": "No availability for these dates 😔",
    "date_unavailable": "This date can't be selected",
    # ----------------------------------------------------------------- checkout
    "ask_name": "👤 Please type your first and last name (as in your passport):",
    "bad_name": "⚠️ The name must be 2 to 64 characters long. Please type it again:",
    "ask_phone": (
        "📞 Send your phone number: tap «📱 Share my number» or type it "
        "(e.g. +998 90 123 45 67 or +90 555 123 45 67)."
    ),
    "bad_phone": "⚠️ The number format looks wrong. Please use the international format, e.g. +998901234567",
    "ask_comment_stay": (
        "💬 Any comments or special requests? For example: arrival time, flight number, number of children.\n\n"
        "Type it or tap «➡️ Skip»."
    ),
    "ask_comment_transfer": (
        "💬 Any comments? For example: a child seat is needed, lots of luggage.\n\n"
        "Type it or tap «➡️ Skip»."
    ),
    "check_summary": "📝 Almost done! Please check the details 👇",
    "summary_stay_title": "📋 <b>Booking details</b>",
    "summary_transfer_title": "📋 <b>Transfer details</b>",
    "summary_question": "Is everything correct? Tap «✅ Confirm» to send your request.",
    "booking_created": (
        "✅ <b>Your booking request has been received!</b>\n"
        "Order number: <b>{code}</b>\n\n"
        "{details}\n\n"
        "🕓 Our manager will check availability and confirm shortly. "
        "You can follow the status in «📋 My orders»."
    ),
    "transfer_created": (
        "✅ <b>Your transfer request has been received!</b>\n"
        "Order number: <b>{code}</b>\n\n"
        "{details}\n\n"
        "🕓 Our manager will confirm it shortly. You can follow the status in «📋 My orders»."
    ),
    "booking_failed_unavailable": (
        "😔 Sorry, the last available place for your dates has just been taken. "
        "Please choose other dates or another place: «🏨 Stays»."
    ),
    # ------------------------------------------------------------------- labels
    "lbl_check_in": "📅 Check-in",
    "lbl_check_out": "📅 Check-out",
    "lbl_guests": "👥 Guests",
    "lbl_total": "💰 Total",
    "lbl_name": "👤 Name",
    "lbl_phone": "📞 Phone",
    "lbl_comment": "💬 Comment",
    "lbl_status": "📌 Status",
    "lbl_address": "📍 Address",
    "lbl_route": "🧭 Route",
    "lbl_date": "📅 Date",
    "lbl_time": "🕐 Time",
    "lbl_flight": "✈️ Flight",
    "lbl_vehicle": "🚘 Vehicle",
    "lbl_passengers": "👥 Passengers",
    "lbl_price": "💰 Price",
    "price_by_agreement": "by agreement",
    "units_note": "rooms/beds: {n}",
    # ----------------------------------------------------------------- statuses
    "st_pending": "🕓 Awaiting confirmation",
    "st_confirmed": "✅ Confirmed",
    "st_rejected": "🚫 Declined",
    "st_cancelled": "❌ Cancelled",
    "st_completed": "🏁 Completed",
    # ---------------------------------------------------- notifications to user
    "notify_booking_confirmed": (
        "✅ <b>Your booking is confirmed!</b> ({code})\n\n"
        "{details}\n\n"
        "We look forward to welcoming you! 🤗 If you have any questions, write to us via «📞 Contacts»."
    ),
    "notify_booking_rejected": (
        "😔 Your booking <b>{code}</b> could not be confirmed — there may be no places left for the selected dates.\n\n"
        "Please try other dates or another place, or contact a manager: «📞 Contacts»."
    ),
    "notify_booking_cancelled": (
        "❌ Your booking <b>{code}</b> has been cancelled.\n\n"
        "If you have any questions, please contact a manager: «📞 Contacts»."
    ),
    "notify_transfer_confirmed": (
        "✅ <b>Your transfer is confirmed!</b> ({code})\n\n"
        "{details}\n\n"
        "Have a safe trip! 🚖 If you have any questions, write to us via «📞 Contacts»."
    ),
    "notify_transfer_rejected": (
        "😔 Your transfer order <b>{code}</b> could not be confirmed.\n\n"
        "Please contact a manager: «📞 Contacts»."
    ),
    "notify_transfer_cancelled": (
        "❌ Your transfer order <b>{code}</b> has been cancelled.\n\n"
        "If you have any questions, please contact a manager: «📞 Contacts»."
    ),
    # ----------------------------------------------------------------- transfer
    "tr_title": "🚖 <b>Transfer</b>",
    "tr_intro": (
        "🚖 <b>Transfer service</b>\n\n"
        "Airport pickup, airport drop-off and rides around the city. "
        "Airport transfer prices are fixed in advance.\n\n"
        "Choose a direction:"
    ),
    "dir_arrival": "🛬 Airport pickup",
    "dir_departure": "🛫 Airport drop-off",
    "dir_city": "🗺 City ride / other route",
    "tr_ask_airport": "✈️ Which airport?",
    "tr_ask_vehicle": "🚘 Choose a vehicle type:",
    "veh_sedan": "Sedan",
    "veh_minivan": "Minivan",
    "veh_minibus": "Minibus",
    "veh_btn": "{emoji} {name} · 👤 up to {seats} · {price}",
    "tr_ask_date_arrival": "📅 On what date does your flight land?",
    "tr_ask_date_departure": "📅 On what date do you need to get to the airport?",
    "tr_ask_date_city": "📅 Choose the date of the ride:",
    "tr_ask_time_arrival": "🕐 Choose your landing time (Istanbul time) or type it, e.g. <code>14:30</code>",
    "tr_ask_time_departure": (
        "🕐 What time should we pick you up? Choose the hour or type it, e.g. <code>09:30</code>\n\n"
        "💡 For international flights, be at the airport at least 3 hours before departure."
    ),
    "tr_ask_time_city": "🕐 What time should we pick you up? Choose the hour or type it, e.g. <code>10:00</code>",
    "tr_ask_minute": "🕐 Choose the minutes:",
    "bad_time": "⚠️ Please type the time as HH:MM, e.g. 14:30",
    "time_in_past": "⚠️ This time has already passed. Please choose another one.",
    "tr_ask_flight": (
        "✈️ Type your flight number (e.g. TK 1234 or HY 271) — this helps us account for flight delays.\n\n"
        "If you don't know it yet, tap «➡️ Skip»."
    ),
    "tr_flight_saved": "✅ Flight: <b>{flight}</b>",
    "tr_flight_skipped": "✅ We will confirm the flight number later",
    "tr_ask_passengers": "👥 How many passengers? (this vehicle seats up to {seats} people)",
    "tr_bad_passengers": "⚠️ Please send a number from 1 to {seats}.",
    "tr_ask_address_arrival": (
        "🏨 Where should we take you? Type the hotel name or address, or send a 📍 location:"
    ),
    "tr_ask_address_departure": "📍 Where should we pick you up? Type the address or send a 📍 location:",
    "tr_ask_address_city": "🗺 Describe the route: from where to where? (e.g. Laleli → Taksim, for 3 hours)",
    "bad_address": "⚠️ Please type the address as text or send a location.",
    "line_passengers": "✅ Passengers: <b>{n}</b>",
    # ------------------------------------------------- admin: orders moderation
    "adm_new_booking": "🆕 <b>New booking {code}</b>",
    "adm_new_transfer": "🆕 <b>New transfer {code}</b>",
    "adm_booking_title": "🏨 <b>Booking {code}</b>",
    "adm_transfer_title": "🚖 <b>Transfer {code}</b>",
    "adm_client": "🙍 Client: {link}{username} · ID <code>{id}</code>",
    "adm_btn_confirm": "✅ Confirm",
    "adm_btn_reject": "🚫 Decline",
    "adm_btn_cancel": "❌ Cancel",
    "adm_processed": "<b>{status}</b> — {admin}",
    "adm_already": "This order has already been processed: {status}",
    "adm_not_found": "Order not found",
    "adm_done": "Done ✅",
    "adm_user_cancelled": "❌ <b>The client cancelled order {code}</b>",
    "adm_price_request": (
        "💰 <b>Price request</b>\n{emoji} {name} · 📍 {district}\n{audience}{client}\n\n"
        "<i>To answer, use «Reply» on this message.</i>"
    ),
    "adm_lead": (
        "📩 <b>New request #{id}</b>\n{kind} · 📍 {district}\n{audience}{dates}{client}\n\n"
        "<i>To answer, use «Reply» on this message, or tap the client's name and write to them directly.</i>"
    ),
    "adm_btn_edit_aud": "👥 For whom",
    "adm_choose_audience": "👥 Who is this place for? Tap to tick or untick.",
    "adm_audience_min": "At least one category must stay ticked",
    "adm_lookup_usage": "Usage: <code>/b 12</code> — booking, <code>/t 5</code> — transfer",
    # ------------------------------------------------------------------- orders
    "orders_empty": "📋 You have no orders yet.\n\nUse the menu to book a place 🏨 or order a transfer 🚖.",
    "orders_title": "📋 <b>Your orders</b>\n\nChoose an order to see the details:",
    "order_booking_title": "🏨 <b>Booking {code}</b>",
    "order_transfer_title": "🚖 <b>Transfer {code}</b>",
    "order_cancel_btn": "❌ Cancel order",
    "order_cancel_confirm": "❓ Do you really want to cancel order <b>{code}</b>?",
    "order_cancelled": "Order cancelled",
    "order_cannot_cancel": "This order can no longer be cancelled",
    # --------------------------------------------------------------------- info
    "info_title": "ℹ️ <b>Useful information about Istanbul</b>\n\nChoose a topic:",
    "info_btn_transport": "🚇 Public transport",
    "info_btn_airports": "✈️ Airports",
    "info_btn_money": "💱 Money and payments",
    "info_btn_sim": "📱 SIM card and internet",
    "info_btn_places": "🕌 Sights",
    "info_btn_emergency": "🆘 Emergencies",
    "info_transport": (
        "🚇 <b>Public transport</b>\n\n"
        "• <b>Istanbulkart</b> is a single transport card for the metro, trams, buses, Marmaray and ferries. "
        "You can buy and top it up at machines (Biletmatik) at stations. "
        "Several people can pay one after another with the same card.\n"
        "• <b>Tram T1</b> (Kabataş — Bağcılar) runs through Sultanahmet, Beyazıt, Laleli and Aksaray — "
        "the easiest way to get around the historic centre.\n"
        "• <b>Marmaray</b> connects the European and Asian sides through a tunnel under the Bosphorus.\n"
        "• <b>Taxi</b>: make sure the meter (taksimetre) is on, or use a taxi-hailing app."
    ),
    "info_airports": (
        "✈️ <b>Airports</b>\n\n"
        "• <b>Istanbul Airport (IST)</b> — on the European side, about 40–50 km from the historic centre. "
        "Served by the M11 metro line and Havaist buses.\n"
        "• <b>Sabiha Gökçen (SAW)</b> — on the Asian side, about 45–50 km from the historic centre. "
        "Served by the M4 metro line and Havabus buses.\n\n"
        "💡 Traffic can be heavy — leave for the airport early. "
        "The most convenient option is our 🚖 transfer service!"
    ),
    "info_money": (
        "💱 <b>Money and payments</b>\n\n"
        "• Turkey's currency is the <b>Turkish lira</b> (₺, TRY).\n"
        "• Exchange offices (<b>Döviz</b>) usually offer better rates than the airport.\n"
        "• Bank cards are accepted in most shops and restaurants, "
        "but carry some cash for bazaars and small shops.\n"
        "• Compare rates before exchanging money and ask for a receipt."
    ),
    "info_sim": (
        "📱 <b>SIM card and internet</b>\n\n"
        "• The main operators are <b>Turkcell</b>, <b>Vodafone</b> and <b>Türk Telekom</b>. "
        "Buy a SIM card at an official store with your passport.\n"
        "• A phone brought from abroad works with a Turkish SIM card only for a limited time (about 120 days), "
        "after which IMEI registration is required.\n"
        "• For a short trip, an eSIM or a roaming package is also convenient.\n"
        "• Many hostels, cafés and shopping malls offer free Wi-Fi."
    ),
    "info_places": (
        "🕌 <b>Sights</b>\n\n"
        "• <b>Hagia Sophia</b> (Ayasofya) and the <b>Blue Mosque</b> (Sultanahmet Camii) — on Sultanahmet Square\n"
        "• <b>Topkapı Palace</b> — the residence of the Ottoman sultans\n"
        "• <b>Basilica Cistern</b> (Yerebatan Sarnıcı)\n"
        "• <b>Grand Bazaar</b> (Kapalıçarşı) — closed on Sundays\n"
        "• <b>Spice Bazaar</b> (Mısır Çarşısı) — spices and sweets\n"
        "• <b>Süleymaniye Mosque</b> — a masterpiece by Mimar Sinan\n"
        "• <b>Galata Tower</b> and <b>İstiklal Avenue</b>\n"
        "• <b>Bosphorus cruise</b> — from the Eminönü pier\n\n"
        "🧕 When visiting a mosque, wear clothes that cover your shoulders and knees; women should cover their hair."
    ),
    "info_emergency": (
        "🆘 <b>Emergencies</b>\n\n"
        "• <b>112</b> — the single emergency number (ambulance, police, fire).\n"
        "• Keep a photo of your passport on your phone.\n"
        "• If you lose your documents, go to the nearest police station and contact your country's consulate.\n"
        "• If you have any problem, write to us — we'll help: «📞 Contacts»."
    ),
    # ----------------------------------------------------------------- contacts
    "contacts_title": "📞 <b>{brand} — contacts</b>",
    "contacts_phone": "📞 Phone: {value}",
    "contacts_telegram": "✈️ Telegram: {value}",
    "contacts_whatsapp": "💬 WhatsApp: {value}",
    "contacts_instagram": "📸 Instagram: {value}",
    "contacts_address": "📍 Address: {value}",
    "contacts_hours": "🕐 Working hours: {value}",
    "contacts_footer": "Have a question? Tap «💬 Message a manager» — we will reply right here in this chat.",
    "btn_write_manager": "💬 Message a manager",
    "btn_office_map": "📍 Office on the map",
    # ------------------------------------------------------------------ support
    "support_intro": (
        "💬 Type your question — you can send text, photos or voice messages. "
        "A manager will reply in this chat.\n\n"
        "When you are done, tap «🏠 Main menu»."
    ),
    "support_sent": "✅ Your message has been sent to a manager. We will reply here soon.",
    "support_header": (
        "📩 <b>Message from a client</b>\n{client}\n\n"
        "<i>To answer, use «Reply» on the client's message.</i>"
    ),
    "support_reply_header": "👨‍💼 <b>Manager's reply:</b>",
    "support_reply_sent": "✅ Reply sent to the client",
    "support_reply_failed": "⚠️ Could not deliver the reply: the client may have blocked the bot.",
    "support_unavailable": (
        "⚠️ The message could not be sent right now. Please contact us using the details in «📞 Contacts»."
    ),
    "support_not_admin": (
        "⚠️ The reply was not sent to the client: you are not in the bot's admin list.\n"
        "Your ID: <code>{id}</code> — the bot owner needs to add it to ADMIN_IDS."
    ),
    "support_anonymous": (
        "⚠️ The reply was not sent to the client: you post anonymously in this group, so the bot can't tell "
        "who you are. Turn off «Remain anonymous» in your admin rights in the group."
    ),
    # ------------------------------------------ admin: who answers a request
    "ticket_btn_take": "🙋 I'll answer",
    "ticket_taken": "🙋 <b>{admin}</b> is answering · {time}",
    "ticket_answered": "✅ <b>{admin}</b> answered · {time}",
    "ticket_waiting": "⏳ No one has answered yet",
    "ticket_took": "🙋 It's yours — please answer the client",
    "ticket_taken_alert": "{admin} is already answering this request ({time}).",
    "ticket_answered_alert": "{admin} has already answered this request ({time}).",
    # ----------------------------------------------------- admin group setup
    "adm_group_moved": (
        "ℹ️ Telegram turned this group into a supergroup and its ID changed: <code>{id}</code>\n\n"
        "The bot remembered it — orders and requests keep coming here. "
        "Please also set ADMIN_CHAT_ID in Railway to this number."
    ),
    "id_group_connected": "✅ This group is connected: orders and requests come here.",
    "id_group_hint": (
        "To get orders and requests in this group, put this number into ADMIN_CHAT_ID in Railway "
        "and restart the bot (Redeploy)."
    ),
    "id_admin": "✅ You are an admin of the bot.",
    "id_user_hint": "This is your Telegram ID. To make you an admin, the bot owner adds this number to ADMIN_IDS.",
    # -------------------------------------------------------------- admin panel
    "adm_title": "⚙️ <b>Admin panel</b>\n\nChoose a section:",
    "adm_btn_stats": "📈 Statistics",
    "adm_btn_pending": "🆕 New orders ({n})",
    "adm_btn_upcoming": "📅 Next 7 days",
    "adm_btn_props": "🏨 Properties",
    "adm_btn_prices": "🚖 Transfer prices",
    "adm_btn_broadcast": "📢 Broadcast",
    "adm_btn_leads": "📊 Requests (today +{n})",
    "adm_btn_panel": "💼 Accounting platform",
    # ------------------------------------------------------ admin: requests
    "adm_leads_title": "📊 <b>Requests</b> · {period}",
    "adm_leads_empty": "No requests in this period.",
    "adm_leads_total": "Total: <b>{n}</b>",
    "adm_leads_by_district": "<b>By district:</b>",
    "adm_leads_period_today": "Today",
    "adm_leads_period_7": "7 days",
    "adm_leads_period_30": "30 days",
    "adm_leads_period_all": "All time",
    "adm_btn_recent_leads": "🕓 Latest requests",
    "adm_recent_leads_title": "🕓 <b>Latest requests</b>",
    "adm_recent_leads_empty": "No requests yet.",
    "adm_lead_number": "#{id}",
    "adm_stats": (
        "📈 <b>Statistics</b>\n\n"
        "👥 Users: <b>{users}</b> (today +{users_today})\n\n"
        "🏨 Bookings: <b>{b_total}</b>\n"
        "🕓 {b_pending} · ✅ {b_confirmed} · 🚫 {b_rejected} · ❌ {b_cancelled}\n\n"
        "🚖 Transfers: <b>{t_total}</b>\n"
        "🕓 {t_pending} · ✅ {t_confirmed} · 🚫 {t_rejected} · ❌ {t_cancelled}\n\n"
        "💰 Confirmed revenue this month: <b>{revenue}</b>"
    ),
    "adm_no_pending": "✅ There are no unprocessed orders.",
    "adm_pending_title": "🆕 <b>Unprocessed orders</b>\n\nChoose an order:",
    "adm_upcoming_title": "📅 <b>Next 7 days</b>",
    "adm_upcoming_empty": "No check-ins, check-outs or transfers in the next 7 days.",
    "adm_up_checkin": "🛬 Check-in",
    "adm_up_checkout": "🛫 Check-out",
    # ---------------------------------------------------- admin: properties
    "adm_props_title": "🏨 <b>Properties</b>\n\n🟢 — active, 🔴 — disabled. Choose a property to edit:",
    "adm_props_empty": "🏨 No properties yet. Tap «➕ New property».",
    "adm_btn_new_prop": "➕ New property",
    "adm_prop_card": (
        "{emoji} <b>{name}</b> (ID {id})\n{status}\n\n"
        "<b>Type:</b> {kind}\n"
        "<b>District:</b> {district}\n"
        "<b>For:</b> {audience}\n"
        "<b>Address:</b> {address}\n"
        "<b>Location:</b> {location}\n"
        "<b>Photos:</b> {photos}\n"
        "<b>Description:</b> {desc_langs}"
    ),
    "adm_prop_rooms": "<b>Rooms:</b> {n}",
    "adm_prop_no_rooms": "⚠️ The property is hidden from clients until rooms are added.",
    "adm_active": "🟢 Active — visible to clients",
    "adm_inactive": "🔴 Disabled — hidden from clients",
    "adm_btn_edit_name": "✏️ Name",
    "adm_btn_edit_kind": "✏️ Type",
    "adm_btn_edit_district": "✏️ District",
    "adm_btn_edit_address": "✏️ Address",
    "adm_btn_edit_desc": "✏️ Description",
    "adm_btn_edit_photos": "🖼 Photos",
    "adm_btn_edit_loc": "📍 Location",
    "adm_btn_rooms": "🛏 Rooms ({n})",
    "adm_btn_disable": "🔴 Disable",
    "adm_btn_enable": "🟢 Enable",
    "adm_btn_delete": "🗑 Delete",
    "adm_btn_preview": "👁 Client view",
    "adm_btn_yes_delete": "🗑 Yes, delete",
    "adm_confirm_delete_prop": (
        "❓ Delete the property «{name}»? This can't be undone (existing bookings are kept)."
    ),
    "adm_deleted": "🗑 Deleted",
    "adm_missing": "⚠️ Not found — it may have been deleted.",
    "adm_ask_value": "✏️ Type the new value.\n\nCurrent value: <code>{current}</code>",
    "adm_ask_text_lang": (
        "✏️ Type the text in {lang} (up to {max} characters). Send «-» to delete it.\n\n"
        "Current text:\n<code>{current}</code>"
    ),
    "adm_choose_lang": (
        "🌐 Which language version do you want to edit?\n\n"
        "💡 If no Uzbek (Latin) text is set, the Cyrillic text is converted to Latin automatically."
    ),
    "adm_choose_kind": "Choose the property type:",
    "adm_saved": "✅ Saved",
    "adm_bad_value": "⚠️ Invalid value. Please try again.",
    "adm_too_long": "⚠️ The text length is not allowed ({len}/{max}). Please fix it and send again.",
    "adm_ask_photos": (
        "🖼 Send photos of the property (up to {max}, an album works too).\n\n"
        "Old photos will be replaced with the new ones. When you're done, tap «✅ Done»."
    ),
    "adm_photo_added": "✅ Photo added ({n}/{max})",
    "adm_photos_receiving": "📸 Receiving photos... When you're done, tap «✅ Done».",
    "adm_photos_limit": "⚠️ You can add up to {max} photos.",
    "adm_photos_saved": "✅ Photos saved: {n}",
    "adm_photos_unchanged": "Photos unchanged",
    "adm_photos_cleared": "🗑 Photos deleted",
    "adm_send_photo": "⚠️ Please send the image as a photo, not as a file.",
    "adm_btn_clear_photos": "🗑 Delete all photos",
    "adm_ask_location": (
        "📍 Send the property location: 📎 → «Location» → pick the point on the map.\n\n"
        "Or type coordinates, e.g. <code>41.0094, 28.9561</code>"
    ),
    "adm_bad_location": (
        "⚠️ Couldn't read the location. Send a point on the map or coordinates like «41.0094, 28.9561»."
    ),
    "adm_location_saved": "✅ Location saved",
    "adm_location_cleared": "🗑 Location deleted",
    "adm_location_skipped": "➡️ You can add the location later",
    "adm_btn_clear_location": "🗑 Delete location",
    "adm_btn_skip": "➡️ Skip",
    "adm_new_prop_name": "1️⃣ Type the property name (e.g. Hedef Hostel Laleli):",
    "adm_new_prop_district": (
        "2️⃣ Type the district or pick one below (e.g. Laleli).\n\n"
        "Clients browse places by district, so always spell the same district the same way."
    ),
    "adm_new_prop_address": "3️⃣ Type the full address:",
    "adm_new_prop_desc": (
        "4️⃣ Type the text about the place — clients will see it on the card: conditions, rules, "
        "distance to the metro or tram, etc. (up to {max} characters).\n\n"
        "You can add translations later via «✏️ Description»."
    ),
    "adm_prop_created": (
        "✅ Property created! Now add room or bed types — without them the property is hidden from clients."
    ),
    "adm_prop_ready": "✅ The property is created!",
    "adm_btn_add_room": "➕ Add room",
    "adm_rooms_title": "🛏 <b>{name}</b> — rooms\n\nPrices are per night. «×» is the number of such rooms or beds.",
    "adm_rooms_empty": "No rooms yet.",
    "adm_room_card": (
        "🛏 <b>{name}</b> (ID {id})\n{status}\n\n"
        "<b>Price:</b> {price} / night\n"
        "<b>Capacity:</b> {capacity} people (per room or bed)\n"
        "<b>Quantity:</b> {quantity}\n"
        "<b>Name (languages):</b> {name_langs}"
    ),
    "adm_btn_edit_price": "✏️ Price",
    "adm_btn_edit_capacity": "✏️ Capacity",
    "adm_btn_edit_quantity": "✏️ Quantity",
    "adm_confirm_delete_room": "❓ Delete the room «{name}»? (existing bookings are kept)",
    "adm_new_room_name": "1️⃣ Type the room or bed name (e.g. «Bed in a 6-bed dorm» or «Double room»):",
    "adm_new_room_capacity": "2️⃣ How many people fit in 1 room (or bed)? Type a number (for a dorm bed — 1):",
    "adm_new_room_price": "3️⃣ Type the price per night ({currency}), e.g. 25",
    "adm_new_room_quantity": "4️⃣ How many such rooms or beds are there? (e.g. for a 6-bed dorm — 6)",
    "adm_room_created": "✅ Room added!",
    "adm_ask_number": "✏️ Type the new value as a number.\n\nCurrent value: <code>{current}</code>",
    # --------------------------------------------------- admin: transfer prices
    "adm_prices_title": "🚖 <b>Transfer prices</b>\n\nChoose a line to change its price:",
    "adm_price_btn": "{emoji} {vehicle} · {airport} — {price}",
    "adm_ask_price": (
        "✏️ Type the new price for {vehicle} · {airport} ({currency}).\n\nCurrent price: <code>{current}</code>"
    ),
    # --------------------------------------------------------- admin: broadcast
    "adm_bc_ask": "📢 Send the message to broadcast to all users (text, photo, video — any format):",
    "adm_bc_confirm": "☝️ Send this message to <b>{n}</b> users?",
    "adm_btn_send": "📤 Send",
    "adm_bc_started": "📤 Broadcast started... I'll let you know when it's finished.",
    "adm_bc_done": "✅ Broadcast finished.\n\nDelivered: <b>{ok}</b>\nNot delivered: <b>{fail}</b>",
    "adm_bc_cancelled": "❌ Broadcast cancelled",
    # ------------------------------------------------ accounting platform (/panel)
    "btn_open_panel": "💼 Open the platform",
    "panel_link": (
        "💼 <b>Accounting platform</b>\n\n"
        "Tap the button to sign in. The link works for {minutes} minutes and opens only once.\n\n"
        "⚠️ Don't share this link."
    ),
    "panel_no_access": (
        "🔒 You don't have access to the accounting platform.\n\n"
        "Send your Telegram ID to an admin: <code>{id}</code>\n"
        "An admin can add you in the platform settings."
    ),
    "panel_disabled": "⚠️ The accounting platform is not running right now.",
    "panel_no_url": (
        "⚠️ The platform address is not set up yet.\n\n"
        "On Railway: Settings → Networking → <b>Generate Domain</b>, then restart the bot. "
        "On another server, set the WEB_BASE_URL variable."
    ),
    # sign-in asked from the installed app
    "panel_app_ask": (
        "💼 <b>Sign-in to the accounting app</b>\n\n"
        "📱 Device: {device}\n"
        "🕐 Time: {time}\n\n"
        "If this is you, press «✅ Confirm».\n"
        "⚠️ If someone else sent you this link, don't press it!"
    ),
    "btn_app_login_yes": "✅ Confirm",
    "btn_app_login_no": "✖️ Cancel",
    "panel_app_done": "✅ Confirmed. Go back to the app — it opens by itself.",
    "panel_app_refused": "✖️ Sign-in cancelled.",
    "panel_app_gone": "⌛️ This sign-in request has expired. Press the Telegram sign-in button in the app again.",
    # the platform's own address on Cloudflare (CLOUDFLARE_API_TOKEN)
    "panel_password_set": "🔐 A login and password were set for you on the accounting platform. If this wasn't you, tell an admin right away.",
    "panel_password_cleared": "🔐 Your password on the accounting platform was removed. Sign in through Telegram from now on.",
    "cf_ready": (
        "📲 <b>The accounting app is ready</b>\n\n"
        "Address: {url}\n\n"
        "Open it on the phone and install it: on an iPhone, Safari «Share» → «Add to Home Screen»; "
        "on Android, the «Install» button. Sign in with the Telegram button."
    ),
    "btn_cf_open": "📲 Open the app",
    "cf_failed": (
        "⚠️ The accounting platform could not be connected to Cloudflare:\n<code>{error}</code>\n\n"
        "Check CLOUDFLARE_API_TOKEN in Railway → Variables and that it has the «Edit Cloudflare Workers» "
        "permissions. The platform keeps working at its own address."
    ),
    # ----------------------------------------------------------------- commands
    "cmd_start": "Main menu",
    "cmd_orders": "My orders",
    "cmd_lang": "Change language",
    "cmd_help": "Help",
    "cmd_admin": "Admin panel",
    "cmd_panel": "Accounting platform",
    # ------------------------------------------ bot profile (plain text, no HTML)
    "bot_description": (
        "🇹🇷 Stays and transfers in Istanbul.\n\n"
        "🏨 Hostels and 6–12 month apartments\n"
        "🚖 Airport pickup and drop-off\n"
        "ℹ️ Useful tips about the city\n"
        "💬 Talk to a manager directly\n\n"
        "Tap the button below to start 👇"
    ),
    "bot_short_description": "Hostels, 6–12 month apartments and airport transfers in Istanbul 🏨🚖",
    # ------------------------------------------------------- whole houses (Mini App)
    "pl_months": "month|months",
    "whole_house": "entire house",
    "time_from": "from {time}",
    "time_until": "until {time}",
    "house_block": "🔒 Dates closed (admin)",
    "src_app": "📱 Via the Mini App",
    "src_admin": "🧑‍💼 Added by an admin",
    "lbl_admin_note": "📝 Admin note",
    "lbl_arrived_at": "🛬 Checked in: {time}",
    "lbl_left_at": "🏁 Checked out: {time}",
    "lbl_reason": "Reason",
    "st_staying": "🏠 Staying",
    "adm_block_title": "🔒 <b>Closed dates {code}</b>",
    "adm_btn_arrived": "🛬 Checked in",
    "adm_btn_left": "🏁 Checked out",
    "adm_btn_left_yes": "✅ Yes, left today",
    "adm_left_early": (
        "The guests were to stay until {date}. Mark that they left today? "
        "The house becomes free for others from today."
    ),
    "adm_too_early": "The check-in day has not come yet: {date}.",
    "act_confirmed": "✅ Confirmed",
    "act_rejected": "🚫 Declined",
    "act_cancelled": "❌ Cancelled",
    "act_arrived": "🛬 Checked in",
    "act_left": "🏁 Checked out",
    "act_moved": "🗓 Dates changed",
    "act_client_cancelled": "❌ Cancelled by the client",
    "err_already_arrived": "The guests are already checked in — it can't be cancelled now.",
    "err_not_confirmed": "Confirm the booking first.",
    "err_already_left": "The guests are already checked out.",
    "err_taken": "The house is taken on these dates.",
    "err_bad_action": "This action is not available.",
    "address_by_admin": "the admin will send the address",
    "btn_open_app": "📱 Open the app",
    "btn_open_order": "📱 Booking in the app",
    "btn_open_orders": "📱 My orders",
    "btn_open_admin": "📱 Admin section",
    "btn_other_houses": "🏠 Other free houses",
    "btn_other_apartments": "🏢 Other apartments",
    "btn_route": "🧭 Get directions",
    "house_confirmed": (
        "✅ <b>Booking {code} is confirmed!</b>\n\n"
        "{details}\n\n"
        "🕑 Check-in: from {time}\n"
        "📍 Address: {address}\n\n"
        "When you are on your way or have a question, write here — we will meet you 🤝"
    ),
    "house_rejected": (
        "😔 Sorry, we could not confirm booking <b>{code}</b>.{reason}\n\n"
        "Have a look at other free houses for these dates 👇"
    ),
    "house_cancelled": "❌ Booking <b>{code}</b> is cancelled.{reason}\n\nIf you have questions, write here.",
    "house_moved": "🗓 The dates of booking <b>{code}</b> have changed:\n\n{details}",
    "house_left": "🙏 Thank you for choosing us! <b>{brand}</b> will be glad to host you again.",
    "house_reminder": (
        "⏰ <b>Check-in is tomorrow!</b>\n\n"
        "🏠 {name}\n"
        "📅 {date} · from {time}\n"
        "📍 Address: {address}\n\n"
        "Let us know roughly when you will arrive, and we will meet you."
    ),
    "adm_request_new": "🆕 <b>Apartment request {code}</b>",
    "adm_request_title": "🏢 <b>Apartment request {code}</b>",
    "adm_request_cancelled": "❌ <b>The client cancelled request {code}</b> · {name}",
    "req_price_line": "💵 {price} / month",
    "req_move_in": "📅 Move-in: <b>{date}</b>",
    "req_months": "⏳ Term: <b>{months}</b>",
    "rq_new": "🆕 New",
    "rq_confirmed": "✅ Confirmed",
    "rq_rejected": "🚫 Declined",
    "rq_cancelled": "❌ Cancelled",
    "req_confirmed": (
        "✅ <b>{code}</b> — your request for the apartment «{name}» is confirmed!{reason}\n\n"
        "The manager will contact you as agreed. Questions? Write here."
    ),
    "req_rejected": (
        "😔 <b>{code}</b> — we could not confirm your request for the apartment «{name}».{reason}\n\n"
        "Have a look at other apartments 👇"
    ),
    "digest_title": "📋 <b>Today's plan · {date}</b>",
    "digest_line": "• {house} — {name}, {phone} · 👥 {guests}",
    "digest_arrivals": "🛬 <b>Check-ins: {n}</b>",
    "digest_departures": "🏁 <b>Check-outs: {n}</b>",
    "digest_staying": "🏠 Staying now: <b>{n}</b>",
    "digest_late_arrivals": "⚠️ <b>Check-in not marked: {n}</b>",
    "digest_late_departures": "⚠️ <b>Check-out not marked: {n}</b>",
    "digest_pending": "🕓 Bookings waiting for confirmation: <b>{n}</b>",
    "digest_requests": "🏢 New apartment requests: <b>{n}</b>",
    "adm_channel_new": (
        "📣 <b>New posts taken from the channel: {n}</b>\n"
        "🏠 Houses: {houses} · 🏢 Apartments: {flats}\n\n"
        "Clients do not see them yet. Check them in the app and show them."
    ),
    "btn_channel_review": "📣 From the channel",
    "miniapp_welcome": "📱 Houses, apartments and transfers can now be viewed and booked in the app 👇",
    "miniapp_admin_hint": (
        "📱 <b>Mini App (test)</b>\n\n"
        "For now only admins see it. When you have added and checked the houses, turn on "
        "«Open to everyone» in the app's «Settings»."
    ),
    "contact_saved": "✅ Your number is saved: {phone}",
}
