import smtplib, os
from email.message import EmailMessage

msg = EmailMessage()
msg["From"] = "Jane via Ezina Website <chitta@ezina.ai>"            # must be your Zoho address or alias
msg["To"] = "chitta@ezina.ai"
msg["Reply-To"] = "visitor@gmail.com"
msg["Subject"] = "[Ezina website] New enquiry"
msg.set_content("test message")

with smtplib.SMTP_SSL("smtp.zoho.in", 465) as s:   # use your region's server
    s.login(os.environ["ZOHO_SMTP_USER"], os.environ["ZOHO_SMTP_APP_PASSWORD"])
    s.send_message(msg)