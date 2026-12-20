Create a small accessible HTML intake page. GET /en renders a document with lang=en, title and sole H1 "Intake",
viewport width=device-width, a visible label "Display name" for an input, and a form method post targeting /intake.
GET /zh renders lang=zh-CN, title and sole H1 "登记", with label "显示名" and the same form.
Extra URL query parameters do not change the document. Use a Python HTTP entrypoint and text/html UTF-8.
