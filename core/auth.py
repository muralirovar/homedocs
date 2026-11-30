"""Login screen, first-run account setup and user management (Streamlit side).

Sign-in needs username + password + a 6-digit code from an authenticator app
(or a one-time recovery code). Rules live in core/users.py.
The screens follow Ledgerly: a centered column with a brand heading.
"""
from __future__ import annotations

import os
import time

from . import totp
from . import users as U

ISSUER = "Home Records"
SESSION_SECONDS = int(os.environ.get("SESSION_MINUTES", "30")) * 60


def auth_disabled() -> bool:
    return os.environ.get("AUTH_DISABLED", "0").strip().lower() in ("1", "true", "yes")


def current_user(st):
    return st.session_state.get("_user")


def sign_out(st, reason: str = "") -> None:
    for key in [k for k in st.session_state if k in ("_user", "_seen", "nav_choice") or k.startswith("enroll")]:
        del st.session_state[key]
    if reason:
        st.session_state["_notice"] = reason


def require_login(st, users: U.UserStore) -> bool:
    """True when the visitor is signed in; otherwise draws the right screen and returns False."""
    if auth_disabled():
        st.sidebar.warning("Login is switched off (AUTH_DISABLED=1). Anyone who can open this page can read your records.")
        return True
    if current_user(st):
        now = time.time()
        if now - st.session_state.get("_seen", now) > SESSION_SECONDS:
            sign_out(st, "You were signed out after a period of inactivity.")
            st.rerun()
        st.session_state["_seen"] = now
        return True
    if users.count() == 0:
        _first_run(st, users)
    else:
        _login_form(st, users)
    return False


def logout_button(st) -> None:
    if auth_disabled():
        return
    if st.sidebar.button("Sign out", key="sign_out"):
        sign_out(st)
        st.rerun()


# ------------------------------------------------------------------ layout
def _centered(st):
    _, middle, _ = st.columns([1, 1.3, 1])
    return middle


def _heading(st, text: str) -> None:
    st.markdown("### Home Records · Household records")
    st.markdown(f"**{text}**")


def _signed_in(st, name: str) -> None:
    st.session_state["_user"] = name
    st.session_state["_seen"] = time.time()
    st.session_state.pop("_notice", None)
    st.rerun()


# ------------------------------------------------------------------ sign in
def _login_form(st, users: U.UserStore) -> None:
    with _centered(st):
        _heading(st, "Sign in")
        if st.session_state.get("_notice"):
            st.info(st.session_state["_notice"])
        with st.form("login"):
            username = st.text_input("Username", autocomplete="username")
            password = st.text_input("Password", type="password", autocomplete="current-password")
            code = st.text_input("Authentication code", max_chars=12, autocomplete="one-time-code",
                                 help="The 6-digit code from your authenticator app. "
                                      "If you lost your phone, enter one of your recovery codes instead.")
            go = st.form_submit_button("Sign in", type="primary")
        if go:
            ok, message, name = users.authenticate(username, password, code)
            if ok:
                _signed_in(st, name)
            time.sleep(1)  # slows down guessing
            st.error(message)


# ------------------------------------------------------------------ enrollment (QR + verify)
def _qr_html(uri: str) -> str | None:
    try:
        import segno  # optional; without it the manual key is shown instead
        return f'<img src="{segno.make(uri, error="m").svg_data_uri(scale=6)}" width="200" alt="QR code">'
    except Exception:
        return None


def _enrollment(st, users: U.UserStore, pending: dict, state_key: str) -> bool:
    """Show the QR code / key / recovery codes and ask for a first code. True once the account is saved."""
    name, secret, codes = pending["username"], pending["secret"], pending["codes"]
    uri = totp.provisioning_uri(secret, name, ISSUER)
    st.subheader("Set up your authenticator app")
    st.write("1. Open Google Authenticator, Microsoft Authenticator, Authy, 1Password or similar and add a new account.")
    qr = _qr_html(uri)
    if qr:
        st.markdown(qr, unsafe_allow_html=True)
        st.write("2. Scan the QR code. Or choose *enter a setup key* and type this key:")
    else:
        st.write("2. Choose *enter a setup key* in the app and type this key (time-based):")
    st.code(totp.pretty_secret(secret))

    st.write("3. Save your **recovery codes** somewhere safe (not on this computer's only copy). "
             "Each works once if you lose your phone. They are shown only now.")
    st.code("\n".join(codes))
    st.download_button("Download recovery codes", f"Home Records recovery codes for {name}\n\n" + "\n".join(codes) + "\n",
                       file_name=f"home-records-recovery-{name}.txt", mime="text/plain", key=f"{state_key}_dl")

    with st.form(f"{state_key}_verify"):
        saved = st.checkbox("I saved my recovery codes")
        code = st.text_input("Code from the app", max_chars=6, help="Proves the app is set up correctly.")
        done = st.form_submit_button("Finish setup", type="primary")
    cancel = st.button("Cancel", key=f"{state_key}_cancel")
    if cancel:
        del st.session_state[state_key]
        st.rerun()
    if done:
        if not saved:
            st.error("Tick the box once your recovery codes are saved.")
        elif totp.verify(secret, code) is None:
            st.error("That code is not right. Check the phone's clock is automatic, then try the next code.")
        else:
            try:
                if pending["mode"] == "create":
                    users.create(name, pending["password_hash"], secret, codes, is_admin=pending["is_admin"])
                else:
                    users.reset_authenticator(name, secret, codes)
            except ValueError as exc:
                st.error(str(exc))
                return False
            del st.session_state[state_key]
            return True
    return False


def _new_pending(users, username, password, is_admin, mode="create", existing_hash=None) -> dict:
    return {"mode": mode, "username": username, "secret": totp.new_secret(), "codes": U.new_recovery_codes(),
            "password_hash": existing_hash or (U.hash_password(password) if password else ""), "is_admin": is_admin}


def _create_form(st, users, state_key: str, is_admin: bool, title: str) -> None:
    with st.form(f"{state_key}_new"):
        st.subheader(title)
        username = st.text_input("Username")
        password = st.text_input("Password", type="password", help=f"At least {U.MIN_PASSWORD} characters.")
        again = st.text_input("Repeat password", type="password")
        go = st.form_submit_button("Continue", type="primary")
    if not go:
        return
    problem = U.check_username(username) or (None if password == again else "The passwords do not match.") \
        or U.check_new_password(password, username)
    if not problem and users.exists(username):
        problem = "That username already exists."
    if problem:
        st.error(problem)
        return
    st.session_state[state_key] = _new_pending(users, username, password, is_admin)
    st.rerun()


def _first_run(st, users: U.UserStore) -> None:
    key = "enroll_first"
    with _centered(st):
        _heading(st, "Create the administrator account")
        st.caption("This is the first time the app is opened. The administrator can add other people. "
                   "You will need an authenticator app on your phone.")
        pending = st.session_state.get(key)
        if pending is None:
            _create_form(st, users, key, is_admin=True, title="Your account")
        elif _enrollment(st, users, pending, key):
            _signed_in(st, pending["username"])


# ------------------------------------------------------------------ user management (Accounts page)
def user_management(st, users: U.UserStore) -> None:
    me = current_user(st)
    if auth_disabled():
        st.info("Login is switched off, so accounts are not used.")
        return

    # change my password
    with st.expander("Change my password"):
        with st.form("chpw"):
            old = st.text_input("Current password", type="password")
            new = st.text_input("New password", type="password")
            again = st.text_input("Repeat new password", type="password")
            go = st.form_submit_button("Change password", type="primary")
        if go:
            error = None if new == again else "The passwords do not match."
            error = error or users.change_password(me, old, new)
            st.error(error) if error else st.success("Password changed.")

    if not users.is_admin(me):
        st.caption("Only an administrator can add or remove accounts.")
        return

    st.dataframe([{"Username": u["username"], "Role": "Administrator" if u["is_admin"] else "User",
                   "Created": u["created_at"], "Locked": "yes" if u["locked_until"] > time.time() else ""}
                  for u in users.list()], hide_index=True, width="stretch")

    # add a person (spouse, child ...)
    add_key = "enroll_add"
    with st.expander("Add a person"):
        pending = st.session_state.get(add_key)
        if pending is None:
            _create_form(st, users, add_key, is_admin=False, title="New account")
        elif _enrollment(st, users, pending, add_key):
            st.success(f"Account '{pending['username']}' created.")

    # reset someone's authenticator (new phone)
    reset_key = "enroll_reset"
    with st.expander("Reset an authenticator (new phone)"):
        pending = st.session_state.get(reset_key)
        if pending is None:
            target = st.selectbox("Account", [u["username"] for u in users.list()], key="reset_target")
            if st.button("Generate a new authenticator for this account"):
                st.session_state[reset_key] = _new_pending(users, target, "", False, mode="reset")
                st.rerun()
        elif _enrollment(st, users, pending, reset_key):
            st.success(f"New authenticator saved for '{pending['username']}'.")

    # remove
    with st.expander("Remove an account"):
        others = [u["username"] for u in users.list() if u["username"].lower() != me.lower()]
        if not others:
            st.caption("There are no other accounts.")
        else:
            victim = st.selectbox("Account", others, key="del_target")
            sure = st.checkbox("Yes, remove it", key="del_sure")
            if st.button("Remove account", disabled=not sure):
                try:
                    users.delete(victim)
                    st.success(f"Removed '{victim}'.")
                except ValueError as exc:
                    st.error(str(exc))
