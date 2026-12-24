"""Gửi email và nhắc lịch uống thuốc / tái khám.

- ``Mailer``: gửi email qua SMTP (ví dụ Gmail). Chưa cấu hình SMTP thì chạy chế độ thử: nội dung
  email được in ra log của backend thay vì gửi đi, để vẫn thử được toàn bộ luồng.
- ``ReminderService``: chạy nền cùng backend, mỗi phút kiểm tra một lần:
    * Thuốc: tới giờ uống (trễ tối đa ``MED_GRACE``) thì gửi một email gom tất cả thuốc của mọi
      hồ sơ trong tài khoản cùng giờ đó.
    * Tái khám: một email lúc 8:00 ngày hôm trước và một email lúc 6:30 sáng ngày tái khám.
  Mỗi nhắc nhở có một khoá riêng lưu trong ``reminders_sent`` nên không bao giờ gửi trùng, kể cả
  khi khởi động lại. Backend tắt vào giờ nhắc thì nhắc nhở đó bị bỏ qua (không gửi bù quá muộn).
"""

from __future__ import annotations

import asyncio
import logging
import re
import smtplib
import ssl
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from email.message import EmailMessage
from email.utils import formataddr
from html import escape
from zoneinfo import ZoneInfo

from .auth import AuthStore
from .config import Settings
from .memory.store import MemoryStore

log = logging.getLogger("health-assistant.notify")

MED_GRACE = timedelta(minutes=30)  # quá giờ uống bao lâu thì thôi không nhắc nữa
FOLLOWUP_DAY_BEFORE = time(8, 0)
FOLLOWUP_SAME_DAY = time(6, 30)
FOLLOWUP_SAME_DAY_UNTIL = time(12, 0)
WEEKDAYS = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"]


def vn_date(d: date) -> str:
    return f"{WEEKDAYS[d.weekday()]}, {d.day:02d}/{d.month:02d}/{d.year}"


class MailError(Exception):
    """Lỗi gửi email, kèm lời giải thích tiếng Việt để hiện cho người dùng."""


def explain_smtp_error(e: Exception, host: str) -> str:
    if isinstance(e, smtplib.SMTPAuthenticationError):
        if "gmail" in host:
            return ("Gmail từ chối đăng nhập. SMTP_PASSWORD phải là Mật khẩu ứng dụng 16 ký tự "
                    "(tạo ở myaccount.google.com/apppasswords), không phải mật khẩu Gmail; "
                    "SMTP_USERNAME phải đúng địa chỉ Gmail đã tạo mật khẩu đó.")
        return "Máy chủ email từ chối đăng nhập: kiểm tra SMTP_USERNAME và SMTP_PASSWORD trong backend/.env."
    if isinstance(e, smtplib.SMTPRecipientsRefused):
        return "Địa chỉ email người nhận bị từ chối, bạn kiểm tra lại địa chỉ."
    if isinstance(e, smtplib.SMTPSenderRefused):
        return "Địa chỉ gửi bị từ chối: SMTP_FROM phải trùng tài khoản SMTP_USERNAME."
    if isinstance(e, smtplib.SMTPException):
        return f"Máy chủ email báo lỗi: {e}"
    if isinstance(e, (TimeoutError, OSError)):
        return (f"Không kết nối được tới {host}. Kiểm tra mạng, tường lửa / phần mềm diệt virus, "
                "hoặc SMTP_HOST / SMTP_PORT trong backend/.env.")
    return f"Lỗi không xác định khi gửi email: {e}"


@dataclass
class Mail:
    to: str
    subject: str
    body: str
    html: str = ""  # bản có định dạng; ứng dụng mail không hỗ trợ thì dùng body


class Mailer:
    def __init__(self, settings: Settings):
        self.s = settings
        self.outbox: list[Mail] = []  # 50 thư gần nhất (để kiểm thử / xem ở chế độ thử)

    @property
    def configured(self) -> bool:
        return bool(self.s.smtp_username.strip() and self.s.smtp_password.strip())

    def _password(self) -> str:
        pw = self.s.smtp_password.strip()
        # Google hiển thị mật khẩu ứng dụng dạng "abcd efgh ijkl mnop"; bỏ khoảng trắng cho chắc
        return pw.replace(" ", "") if "gmail" in self.s.smtp_host else pw

    def _send_smtp(self, mail: Mail) -> None:
        sender = (self.s.smtp_from or self.s.smtp_username).strip()
        msg = EmailMessage()
        msg["From"] = formataddr((self.s.smtp_from_name, sender))
        msg["To"] = mail.to
        msg["Subject"] = mail.subject
        msg.set_content(mail.body)
        if mail.html:
            msg.add_alternative(mail.html, subtype="html")
        context = ssl.create_default_context()
        if self.s.smtp_port == 465:
            with smtplib.SMTP_SSL(self.s.smtp_host, self.s.smtp_port, context=context, timeout=30) as smtp:
                smtp.login(self.s.smtp_username.strip(), self._password())
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(self.s.smtp_host, self.s.smtp_port, timeout=30) as smtp:
                smtp.starttls(context=context)
                smtp.login(self.s.smtp_username.strip(), self._password())
                smtp.send_message(msg)

    async def send(self, to: str, subject: str, body: str, html: str = "") -> None:
        """Gửi email; lỗi được ném ra dưới dạng MailError kèm lời giải thích tiếng Việt."""
        mail = Mail(to, subject, body, html)
        self.outbox.append(mail)
        del self.outbox[:-50]
        if not self.configured:
            log.warning("[CHẾ ĐỘ THỬ - chưa cấu hình SMTP, email không được gửi]\nTới: %s\nTiêu đề: %s\n%s",
                        to, subject, body)
            return
        try:
            await asyncio.to_thread(self._send_smtp, mail)
        except Exception as e:
            log.error("Gửi email tới %s thất bại: %r", mail.to, e)
            raise MailError(explain_smtp_error(e, self.s.smtp_host)) from e
        log.info("Đã gửi email '%s'", re.sub(r"\d{6}", "******", subject))  # không ghi mã OTP vào log


def otp_mail(username: str, code: str, minutes: int) -> tuple[str, str, str]:
    """Email chứa mã OTP xác minh địa chỉ: (tiêu đề, bản chữ thường, bản HTML)."""
    warn = "Không đưa mã này cho bất kỳ ai. Nếu bạn không yêu cầu, hãy bỏ qua email này."
    body = (f"Xin chào {username},\n\nMã OTP xác minh email của bạn trong OCEAN là: {code}\n"
            f"Mã có hiệu lực trong {minutes} phút.\n\n{warn}")
    html = f"""<div style="font-family:Arial,sans-serif;max-width:480px;margin:0 auto;padding:24px;color:#0b2a4a">
<h2 style="margin:0 0 16px;color:#1668b0">OCEAN</h2>
<p>Xin chào {escape(username)},</p>
<p>Mã OTP xác minh email của bạn là:</p>
<p style="font-size:34px;font-weight:bold;letter-spacing:8px;text-align:center;background:#eaf3fb;border-radius:10px;padding:16px;margin:16px 0">{code}</p>
<p>Mã có hiệu lực trong <b>{minutes} phút</b>.</p>
<p style="color:#5b6b7c;font-size:13px">{warn}</p>
</div>"""
    return f"Mã OTP xác minh email: {code}", body, html


class ReminderService:
    def __init__(self, settings: Settings, memory: MemoryStore, auth: AuthStore, mailer: Mailer):
        self.s = settings
        self.memory = memory
        self.auth = auth
        self.mailer = mailer
        self.tz = ZoneInfo(settings.timezone)
        self._task: asyncio.Task | None = None

    def now(self) -> datetime:
        return datetime.now(self.tz)

    # ------------------------------------------------------------ vòng lặp nền
    def start(self) -> None:
        if self.s.reminders_enabled and self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:  # một lần lỗi (mạng, SMTP...) không được làm dừng bộ nhắc
                log.exception("Lỗi khi gửi nhắc lịch")
            await asyncio.sleep(60 - self.now().second + 1)  # chạy đầu mỗi phút

    # ------------------------------------------------------------- một lượt
    async def tick(self, now: datetime | None = None) -> int:
        """Gửi các nhắc nhở tới hạn tại thời điểm ``now``. Trả về số email đã gửi."""
        now = (now or self.now()).astimezone(self.tz)
        targets = self.auth.notify_targets()
        if not targets:
            return 0
        meds, visits = self.memory.care_items(now.date())
        sent = 0

        # Thuốc: gom theo (tài khoản, giờ uống)
        groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
        for m in meds:
            t = targets.get(m["account_id"])
            if not t or not t["notify_meds"]:
                continue
            for hhmm in m["times"]:
                due = datetime.combine(now.date(), time.fromisoformat(hhmm), self.tz)
                key = f"med:{m['id']}:{now.date().isoformat()}:{hhmm}"
                if due <= now < due + MED_GRACE and not self.memory.reminder_sent(key):
                    groups[(m["account_id"], hhmm)].append({**m, "key": key})
        for (account_id, hhmm), items in sorted(groups.items()):
            if await self._deliver(targets[account_id]["email"], *self._med_mail(hhmm, items),
                                   [i["key"] for i in items]):
                sent += 1

        # Tái khám
        for v in visits:
            t = targets.get(v["account_id"])
            if not t or not t["notify_followups"]:
                continue
            fu = date.fromisoformat(v["followup_date"])
            t_now = now.timetz().replace(tzinfo=None)
            if fu - timedelta(days=1) == now.date() and t_now >= FOLLOWUP_DAY_BEFORE:
                kind = "truoc"
            elif fu == now.date() and FOLLOWUP_SAME_DAY <= t_now < FOLLOWUP_SAME_DAY_UNTIL:
                kind = "trong-ngay"
            else:
                continue
            key = f"followup:{v['id']}:{v['followup_date']}:{kind}"
            if self.memory.reminder_sent(key):
                continue
            if await self._deliver(t["email"], *self._followup_mail(v, kind), [key]):
                sent += 1
        return sent

    async def _deliver(self, to: str, subject: str, body: str, keys: list[str]) -> bool:
        try:
            await self.mailer.send(to, subject, body)
        except Exception as e:
            log.error("Không gửi được email nhắc lịch tới %s: %s", to, e)
            return False  # chưa đánh dấu -> phút sau thử lại (trong thời gian cho phép)
        self.memory.mark_reminders_sent(keys)
        return True

    # ------------------------------------------------------------ nội dung
    def _footer(self) -> str:
        # Địa chỉ localhost chỉ mở được trên máy chạy web nên không đưa vào email
        link = "" if "localhost" in self.s.app_url else f"Xem sổ khám bệnh: {self.s.app_url}\n"
        return (
            f"\n\n{link}"
            "Bạn nhận email này vì đã bật nhắc lịch trong OCEAN. "
            "Có thể tắt trong mục \"Nhắc lịch & email\" của ứng dụng.\n"
            "Lưu ý: luôn dùng thuốc theo đúng chỉ định của bác sĩ."
        )

    def _med_mail(self, hhmm: str, items: list[dict]) -> tuple[str, str]:
        by_patient: dict[str, list[dict]] = defaultdict(list)
        for m in items:
            by_patient[m["patient_name"]].append(m)
        names = ", ".join(by_patient)
        lines = [f"Đã đến giờ uống thuốc ({hhmm}).", ""]
        for name, ms in by_patient.items():
            lines.append(f"• {name}:")
            for m in ms:
                desc = m["name"] or "Thuốc theo đơn"
                extra = ", ".join(x for x in (m["dose"], m["meal"], m["note"]) if x)
                lines.append(f"   - {desc}" + (f" ({extra})" if extra else ""))
        return f"Nhắc uống thuốc {hhmm} - {names}", "\n".join(lines) + self._footer()

    def _followup_mail(self, v: dict, kind: str) -> tuple[str, str]:
        fu = date.fromisoformat(v["followup_date"])
        when = vn_date(fu) + (f" lúc {v['followup_time']}" if v["followup_time"] else "")
        head = "Ngày mai" if kind == "truoc" else "Hôm nay"
        lines = [f"{head} {v['patient_name']} có lịch tái khám: {when}."]
        if v["place"]:
            lines.append(f"Nơi khám: {v['place']}")
        if v["reason"]:
            lines.append(f"Lần khám trước ({date.fromisoformat(v['visit_date']).strftime('%d/%m/%Y')}): {v['reason']}")
        lines.append("\nNhớ mang theo sổ khám bệnh, đơn thuốc cũ và các kết quả xét nghiệm (nếu có).")
        subject = f"{head} tái khám - {v['patient_name']} ({fu.strftime('%d/%m')})"
        return subject, "\n".join(lines) + self._footer()
