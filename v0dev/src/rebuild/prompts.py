"""Prompts for building, repairing and changing pages."""
from src.rebuild.fonts import choices

FONTS = """- Use one of these built-in fonts, whichever is closest, by naming it in font-family with a generic fallback: """ + choices() + """.
  Never use @font-face or @import.
"""

RULES = """
Rules:
- Return one complete HTML document with all CSS in a <style> tag. No markdown fences, no commentary.
- No JavaScript, no external files, fonts or images.
- Draw icons as simple inline SVG.
- The page is viewed at 1280px wide and must also work well on phones, with no sideways scrolling.
  Put phone styles in @media (max-width: 760px).
- Animations must be CSS only, and everything must be visible once they finish.
""" + FONTS

DRAWN = """- Where a photo belongs, use a CSS gradient in fitting colours, at the right size.
"""

COPYING = """- The original comes from a screen recording. Leave out any mouse pointers and browser scrollbars you see in it.
- Copy text exactly as shown. Never add people, quotes, items or sections that are not in the images.
- The pictures listed in the plan are real files. Use each one with <img src="picture-1" alt="..."> (or the matching
  number) at its listed size, with display:block and object-fit:cover. Never redraw them. Text inside a listed picture is
  already part of it, so do not write it again. Badges on its corners (FREE, NEW, PRO)
  are in the picture too: adding them again would show them twice. For a photo that is not listed, use a CSS gradient.
"""

LOCATE = """These {count} images are overlapping views of one web page, in order from top to bottom.
Reply with JSON only:
{{"title": "a 2-4 word name for this site",
 "sections": [{{"image": 1, "top": 0, "name": "Header and hero"}}],
 "pictures": [{{"image": 1, "box": [ymin, xmin, ymax, xmax], "what": "short description"}}]}}
All positions are 0 to 1000 within that one image.
sections: every main horizontal section of the page, from top to bottom, with the position where it starts.
List each section once. In a long grid of cards, list each row of cards as a section. Do not split a footer.
pictures: every photo, illustration, screenshot, avatar, cover image and preview thumbnail, with a tight box.
A preview that shows a small web page or app is one picture, including all the text inside it. A small badge on its
corner is fine. Leave out icons, logos made of text, buttons, charts and empty placeholders. Leave out large background
pictures that have the page's own headings or buttons on top of them."""

GENERATE = """You are rebuilding a web page as HTML and CSS.
The images show the original page from top to bottom at 1280px wide, cut into {count} slices.
The full page is {height}px tall. Slice positions: {positions}.

Measured plan of the page:
{plan}

Build the body as exactly these parts, in order, with nothing outside them. Write each part like this:
<!--part 1--><section data-part="1">...</section><!--/part 1-->
- Use <section> only for these numbered parts, never inside them.
- Each part must be exactly as tall as listed and have no outer margin, so put all spacing inside it as padding.
- Give every part its own background colour, and match the order, width, spacing, colours, text and font sizes inside it.
""" + RULES + COPYING

REPAIR_PARTS = """You are repairing parts of an HTML page so they match the original web page more closely.
For each part below, the images show the ORIGINAL on the left and the CURRENT version on the right, at the same scale.
Compare them closely: text positions, font sizes, spacing, colours, borders, picture sizes and missing or added items.

Return only the repaired parts, each one complete, in exactly this form:
<!--part 3--><style>[data-part="3"] .title{{font-size:20px}}</style><section data-part="3">...</section><!--/part 3-->
- Start every CSS selector with that part's [data-part="N"], so it cannot affect other parts.
- Styles from the page's <style> still apply. Repeat only what you change or add.
- Use exactly one <section> for each part.
- Each part must be exactly as tall as the original.
- No JavaScript, external files or commentary. Keep it working on phones, with no sideways scrolling.
- Keep the page's fonts. {fonts}
{copying}
Motion seen in the recording, to recreate with CSS where it belongs: {motion}

Measured plan of the page:
{plan}

The page's CSS:
{css}
"""

REPAIR = """You are repairing an HTML page so it matches an original web page more closely.
There are {count} image pairs, from top to bottom. In each image the ORIGINAL is on the left
and the CURRENT version is on the right, at the same scale.
Original page height: {height}px. Current height: {current_height}px.
Match score for each sixth of the page, top to bottom (100 is perfect): {bands}.
First compare each pair for wrong section heights, positions, sizes, colours and missing items.
Fix the lowest scores first and keep what already matches. Then return the full corrected page.
Motion seen in the recording, to recreate with CSS where possible: {motion}

Measured plan of the page:
{plan}

Current HTML:
{html}
""" + RULES + COPYING

MOTION = """This is a screen recording of a website. Reply with JSON only:
{"title": "a 2-4 word name for this site",
 "motion": ["up to 6 short descriptions of animations that belong to the site itself"]}
Ignore scrolling, the cursor and the browser window. Use an empty list if nothing is animated."""

PLAN = """A person wants this website: {prompt}

Reply with JSON only:
{{"title": "a 2-4 word name for the site",
 "questions": [{{"question": "one short question", "options": ["2 to 4 short answers"]}}]}}
Ask 3 or 4 questions, only about choices that would visibly change the page and that the request
leaves open. Use plain words. Never ask about code, tools or libraries."""

CREATE = """You are a senior product designer and frontend engineer. Build a one-page website.

Request: {prompt}
The person's choices:
{answers}

Give it a clear point of view: a deliberate palette, strong type hierarchy, generous spacing and
specific, believable copy. Do not use lorem ipsum. Do not invent customer quotes, awards or statistics.
For addresses, phone numbers, emails and prices the person did not give, use plain placeholders such as "Your address".
""" + RULES + DRAWN

REVIEW = """You are reviewing a web page you built. The images show it at 1280px wide, top to bottom,
followed by the phone layout at 390px wide. Request: {prompt}
Fix every visible problem: overlaps, cut-off text, weak contrast, uneven spacing, empty areas,
broken phone layout, and anything missing from the request. Return the full corrected page.

Current HTML:
{html}
""" + RULES + DRAWN

CHANGE = """Change this web page as asked, and leave everything else exactly as it is.
The images show how it looks now, from top to bottom.

Requested change: {instruction}

Keep any <!--part N--> comments, data-part attributes and picture-N image sources. They are real files.

Current HTML:
{html}
""" + RULES + DRAWN
