"""The platform without the bot: a login and password from «Профил», limits on wrong passwords,
the admin taking a password away, and the platform working while the bot cannot reach Telegram."""

from __future__ import annotations

from tests.conftest import ADMIN
from tests.web_kit import STAFF
from web.auth import LoginGuard
from web.keys import BOT_STATE, LOGIN_GUARD

PASSWORD = "Kassa-2026!"


async def _set_password(client, login: str = "ali", password: str = PASSWORD, repeat: str | None = None):
    return await client.post("/account/password", {"login": login, "password": password,
                                                   "repeat": password if repeat is None else repeat})


async def _sign_in(client, login: str = "ali", password: str = PASSWORD, **headers):
    return await client.post("/login/password", {"login": login, "password": password}, csrf=False,
                             headers=headers or None)


async def test_a_password_set_in_the_profile_opens_the_platform_without_the_bot(admin):
    profile = await admin.get("/account")
    assert profile.status == 200 and profile.has("Логин ва пароль", 'autocomplete="new-password"')
    assert profile.field("login") == "ali"  # suggested from the name
    assert (await admin.get("/")).has('href="/account"')  # the «Профил» button in the top bar

    saved = await _set_password(admin, "Ali.Valiyev")
    assert saved.status == 302 and saved.location == "/account"
    again = await admin.get("/account")
    assert again.has("Пароль ўрнатилган", "ali.valiyev", "Паролни ўчириш")
    stored = await admin.scalar("SELECT password_hash FROM web_passwords")
    assert stored.startswith("scrypt$") and PASSWORD not in stored  # never kept as typed
    assert await admin.scalar("SELECT action FROM web_audit WHERE action = 'password'") == "password"

    await admin.post("/logout")
    assert (await admin.get("/")).location == "/login"
    sign_in = await admin.get("/login")
    assert sign_in.has('action="/login/password"', 'autocomplete="current-password"', "Telegram орқали кириш")

    inside = await _sign_in(admin, "ALI.valiyev ")  # the login is not case-sensitive
    assert inside.status == 302 and inside.location == "/"
    assert "hisob_session=" in inside.headers["Set-Cookie"]
    assert (await admin.get("/")).status == 200
    assert await admin.scalar("SELECT summary FROM web_audit WHERE action = 'login' ORDER BY id DESC LIMIT 1") == "пароль"


async def test_wrong_logins_and_passwords_get_the_same_answer(admin):
    assert (await _set_password(admin)).status == 302
    await admin.post("/logout")
    wrong = await _sign_in(admin, "ali", "Kassa-2027!")
    unknown = await _sign_in(admin, "nobody", PASSWORD)
    for page in (wrong, unknown):
        assert page.status == 401 and page.has("Логин ёки пароль нотўғри.")
        assert "hisob_session=" not in page.headers.get("Set-Cookie", "")
    assert wrong.field("login") == "ali"  # kept, so only the password is typed again
    assert (await _sign_in(admin, "", "")).status == 401


async def test_after_five_wrong_passwords_the_login_waits(admin):
    assert (await _set_password(admin)).status == 302
    await admin.post("/logout")
    for _ in range(LoginGuard.PER_LOGIN):
        assert (await _sign_in(admin, "ali", "Wrong-pass-1")).status == 401
    blocked = await _sign_in(admin)  # even the right password waits now
    assert blocked.status == 429 and blocked.has("15 дақиқадан кейин")
    assert (await admin.get("/")).location == "/login"


def test_the_guard_counts_logins_addresses_and_everything():
    guard = LoginGuard()
    for second in range(4):
        guard.failed("ali", "1.1.1.1", now=second)
    assert not guard.blocked("ali", "1.1.1.1", now=10)
    guard.succeeded("ali")  # a right password forgets the login's mistakes
    guard.failed("ali", "1.1.1.1", now=11)
    assert not guard.blocked("ali", "2.2.2.2", now=12)
    for second in range(LoginGuard.PER_ADDRESS):
        guard.failed(f"user{second}", "3.3.3.3", now=20)
    assert guard.blocked("someone", "3.3.3.3", now=21) and not guard.blocked("someone", "4.4.4.4", now=21)
    assert not guard.blocked("someone", "3.3.3.3", now=20 + LoginGuard.WINDOW)  # 15 minutes later
    for second in range(LoginGuard.IN_ALL):
        guard.failed(f"spray{second}", f"10.0.{second // 250}.{second % 250}", now=2000)
    assert guard.blocked("anyone", "5.5.5.5", now=2001)  # a flood pauses passwords for everybody


async def test_password_rules(admin):
    cases = [
        ({"login": "al"}, "Логин 3–32 белги"),
        ({"login": "али"}, "Логин 3–32 белги"),
        ({"password": "Ab1!"}, "камида 8 белги"),
        ({"password": "12345678"}, "жуда осон"),
        ({"password": "Ali2026!"}, "жуда осон"),  # the login and a few characters
        ({"password": "aaaaaaaa"}, "жуда осон"),
        ({"repeat": "Kassa-2026?"}, "бир хил эмас"),
    ]
    for change, error in cases:
        values = {"login": "ali", "password": PASSWORD, **change}
        page = await _set_password(admin, values["login"], values["password"], change.get("repeat"))
        assert page.status == 400 and any(error in text for text in page.error_texts()), (change, page.error_texts())
    assert await admin.scalar("SELECT COUNT(*) FROM web_passwords") == 0
    # a short login inside a longer password is fine
    assert (await _set_password(admin, "ali", "Malika-2026")).status == 302


async def test_a_login_belongs_to_one_person(admin):
    assert (await _set_password(admin, "hisob")).status == 302
    await admin.add_staff()
    await admin.login(STAFF, "Vali")
    taken = await _set_password(admin, "hisob", "Sabr-qilamiz-9")
    assert taken.status == 400 and "Бу логин банд. Бошқасини танланг." in taken.error_texts()
    assert (await _set_password(admin, "vali", "Sabr-qilamiz-9")).status == 302
    # a new password replaces the old one
    assert (await _set_password(admin, "vali", "Yangi-parol-7")).status == 302
    await admin.post("/logout")
    assert (await _sign_in(admin, "vali", "Sabr-qilamiz-9")).status == 401
    assert (await _sign_in(admin, "vali", "Yangi-parol-7")).status == 302


async def test_the_admin_can_take_a_password_away(admin):
    await admin.add_staff()
    await admin.login(STAFF, "Vali")
    assert (await _set_password(admin, "vali", "Sabr-qilamiz-9")).status == 302
    assert (await admin.post("/settings/users/2/password/delete")).status == 403  # staff cannot

    await admin.login(ADMIN, "Ali")
    users = await admin.get("/settings/users")
    assert users.has("логин: vali", "Паролини ўчириш")
    staff_id = await admin.scalar("SELECT id FROM web_users WHERE telegram_id = ?", (STAFF,))
    done = await admin.post(f"/settings/users/{staff_id}/password/delete")
    assert done.status == 302 and done.location == "/settings/users"
    assert await admin.scalar("SELECT COUNT(*) FROM web_passwords") == 0
    await admin.post("/logout")
    assert (await _sign_in(admin, "vali", "Sabr-qilamiz-9")).status == 401


async def test_people_can_remove_their_own_password(admin):
    assert (await _set_password(admin)).status == 302
    removed = await admin.post("/account/password/delete")
    assert removed.status == 302 and await admin.scalar("SELECT COUNT(*) FROM web_passwords") == 0
    assert (await admin.get("/account")).has("Паролни сақлаш")


async def test_a_switched_off_person_cannot_use_the_password(admin):
    await admin.add_staff()
    await admin.login(STAFF, "Vali")
    assert (await _set_password(admin, "vali", "Sabr-qilamiz-9")).status == 302
    await admin.login(ADMIN, "Ali")
    staff_id = await admin.scalar("SELECT id FROM web_users WHERE telegram_id = ?", (STAFF,))
    await admin.post(f"/settings/users/{staff_id}", {"is_active": "0"})
    await admin.post("/logout")
    assert (await _sign_in(admin, "vali", "Sabr-qilamiz-9")).status == 401


async def test_password_sign_in_from_another_site_is_refused(admin):
    assert (await _set_password(admin)).status == 302
    await admin.post("/logout")
    assert (await _sign_in(admin, Origin="https://evil.example")).status == 403


async def test_the_platform_works_while_the_bot_cannot(admin):
    state = admin.client.app[BOT_STATE]
    state.username, state.problem = "", "token"  # Telegram refused BOT_TOKEN
    home = await admin.get("/")
    assert home.has("Бот ишламаяпти", "BOT_TOKEN")
    assert (await _set_password(admin)).status == 302
    await admin.post("/logout")
    sign_in = await admin.get("/login")
    assert sign_in.has('action="/login/password"') and not sign_in.has("Telegram орқали кириш")
    assert (await admin.post("/login/app", csrf=False)).status == 503
    assert (await _sign_in(admin)).status == 302

    state.problem = "network"
    assert (await admin.get("/")).has("ўзи қайта уриняпти")
    state.problem = ""
    assert not (await admin.get("/")).has("Бот ишламаяпти", "ўзи қайта уриняпти")
    assert isinstance(admin.client.app[LOGIN_GUARD], LoginGuard)


async def test_only_admins_see_the_bot_warning(admin):
    admin.client.app[BOT_STATE].problem = "token"
    await admin.add_staff()
    await admin.login(STAFF, "Vali")
    assert not (await admin.get("/")).has("Бот ишламаяпти")
