# Kaagapay design guide
For anyone (person or AI) changing a screen. Owner decisions in CLAUDE.md sections 8C, 17, 22, 28, 36 and 37 win over any design skill.

- **Purpose:** daily work tool for about 200 hospital staff. Clear and quick beats striking.
- **Colours:** Royal Blue #173D72 (main), Gold #E5B83F (accent, never text on white), Red #C9363E (errors, returned, urgent only). Use the variables in `static/css/app.css`; a new colour needs a light and a dark value.
- **Status:** pending amber, approved green, returned or disapproved red. Always write the word too.
- **Type:** Inter on work screens. Montserrat only on the login, help and Home headline.
- **Motion:** CLAUDE.md section 36. Pages, tables and charts do not animate.
- **Must pass:** text contrast 4.5:1 in light and dark, keyboard use, no sideways page scrolling at 390 px.
- **Do not change without the owner:** palette, fonts, login card, printed forms, menu order, welcome messages.
- **Not wanted:** landing-page layouts, decorative animation, new fonts or libraries, anything loaded from the internet.
