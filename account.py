"""Two-step login, email password reset, payment and chat links."""
import base64, hashlib, hmac, secrets, smtplib, ssl, struct, time
from email.message import EmailMessage

import streamlit as st
from sqlalchemy import Float, Integer, String, select
from sqlalchemy.orm import Mapped, mapped_column

import database as db
from security import hash_password, verify_password


class TwoFactor(db.Base):
    __tablename__ = "two_factor"
    user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    secret: Mapped[str] = mapped_column(String(64))
    recovery_hash: Mapped[str] = mapped_column(String(300))
    last_step: Mapped[int] = mapped_column(Integer, default=0)
    fails: Mapped[int] = mapped_column(Integer, default=0)
    blocked_until: Mapped[float] = mapped_column(Float, default=0.0)


class ResetCode(db.Base):
    __tablename__ = "reset_codes"
    email: Mapped[str] = mapped_column(String(254), primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    issued: Mapped[float] = mapped_column(Float)
    tries: Mapped[int] = mapped_column(Integer, default=0)


def totp(secret: str, step: int) -> str:
    digest = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    pos = digest[-1] & 15
    return f"{(struct.unpack('>I', digest[pos:pos + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def matching_step(secret: str, code: str, after: int = 0) -> int:
    now = int(time.time() // 30)
    for step in (now - 1, now, now + 1):
        if step > after and hmac.compare_digest(totp(secret, step).encode(), code.strip().encode()):
            return step
    return 0


def has_2fa(user_id: str) -> bool:
    with db.session_factory()() as s:
        return s.get(TwoFactor, user_id) is not None


def check_second_step(user_id: str, code: str) -> bool:
    with db.session_factory()() as s:
        row = s.get(TwoFactor, user_id)
        if not row or row.blocked_until > time.time():
            return False
        step = matching_step(row.secret, code, row.last_step)
        recovered = not step and len(code.strip()) > 6 and verify_password(code.strip(), row.recovery_hash)
        if step:
            row.last_step, row.fails = step, 0
        elif recovered:
            s.delete(row)
        else:
            row.fails += 1
            if row.fails >= 5:
                row.fails, row.blocked_until = 0, time.time() + 300
        s.commit()
        return bool(step or recovered)


def render_second_step():
    pending = st.session_state["qs_pending"]
    st.subheader("Two-step verification")
    with st.form("otp"):
        code = st.text_input("6-digit code or recovery code", type="password")
        ok = st.form_submit_button("Verify")
    if ok:
        if check_second_step(pending["user_id"], code):
            st.session_state["qs_user"] = st.session_state.pop("qs_pending")
            st.session_state["qs_login_time"] = time.time()
            st.rerun()
        st.error("Code not accepted. After 5 wrong codes, wait 5 minutes.")
    if st.button("Cancel sign in"):
        st.session_state.pop("qs_pending", None)
        st.rerun()


def render_2fa_settings(user: dict):
    st.markdown("**Two-step verification**")
    if has_2fa(user["user_id"]):
        st.success("Two-step verification is on.")
        return
    secret = st.session_state.setdefault("qs_setup", base64.b32encode(secrets.token_bytes(20)).decode())
    recovery = st.session_state.setdefault("qs_recovery", secrets.token_urlsafe(12))
    st.caption("In an authenticator app choose 'Enter a setup key' (time based), then type this key:")
    st.code(secret)
    st.caption("Save this one-time recovery code somewhere safe before turning it on:")
    st.code(recovery)
    with st.form("enable_2fa"):
        code = st.text_input("Code from the app")
        ok = st.form_submit_button("Turn on")
    if ok:
        step = matching_step(secret, code)
        if not step:
            st.error("Wrong code. Check that your phone time is automatic.")
            return
        with db.session_factory()() as s:
            s.add(TwoFactor(user_id=user["user_id"], secret=secret, recovery_hash=hash_password(recovery), last_step=step, fails=0, blocked_until=0.0))
            s.commit()
        st.session_state.pop("qs_setup", None)
        st.session_state.pop("qs_recovery", None)
        st.rerun()


def send_reset(email: str, get) -> None:
    with db.session_factory()() as s:
        if not s.scalar(select(db.User).where(db.User.email == email)):
            return
        row = s.get(ResetCode, email)
        if row and time.time() - row.issued < 120:
            return
        code = secrets.token_urlsafe(9)
        msg = EmailMessage()
        msg["Subject"], msg["To"] = "Your password reset code", email
        msg["From"] = get("QS_SMTP_FROM") or get("QS_SMTP_USER")
        msg.set_content(f"Your QualitySignal reset code is: {code}\nIt expires in 15 minutes.")
        with smtplib.SMTP(get("QS_SMTP_HOST"), int(get("QS_SMTP_PORT") or 587), timeout=20) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            smtp.login(get("QS_SMTP_USER"), get("QS_SMTP_PASSWORD"))
            smtp.send_message(msg)
        s.merge(ResetCode(email=email, code_hash=hashlib.sha256(code.encode()).hexdigest(), issued=time.time(), tries=0))
        s.commit()


def reset_password(email: str, code: str, new: str) -> bool:
    new_hash = hash_password(new)
    with db.session_factory()() as s:
        row = s.get(ResetCode, email)
        if not row or time.time() - row.issued > 900 or row.tries >= 5:
            return False
        if not hmac.compare_digest(row.code_hash, hashlib.sha256(code.strip().encode()).hexdigest()):
            row.tries += 1
            s.commit()
            return False
        user = s.scalar(select(db.User).where(db.User.email == email))
        if not user:
            return False
        user.password_hash = new_hash
        s.delete(row)
        throttle = s.get(db.LoginThrottle, email)
        if throttle:
            s.delete(throttle)
        s.commit()
        return True


def render_reset(get):
    if not get("QS_SMTP_HOST"):
        return
    with st.expander("Forgot password?"):
        email = st.text_input("Account email", key="reset_email").strip().lower()
        if st.button("Send reset code") and email:
            try:
                send_reset(email, get)
                st.info("If that account exists, a code has been sent.")
            except Exception:
                st.error("Email could not be sent. Contact your administrator.")
        code = st.text_input("Reset code", key="reset_code")
        new = st.text_input("New password", type="password", key="reset_new")
        if st.button("Set new password"):
            try:
                if reset_password(email, code, new):
                    st.success("Password changed. Sign in now.")
                else:
                    st.error("Code is wrong or expired.")
            except ValueError as exc:
                st.error(str(exc))


def render_links(get):
    pay = get("QS_PAYMENT_URL")
    if pay.startswith("https://"):
        st.link_button("Pay for your plan", pay)
    number = "".join(c for c in get("QS_WHATSAPP") if c.isdigit())
    if number:
        st.link_button("Chat with us on WhatsApp", f"https://wa.me/{number}")
