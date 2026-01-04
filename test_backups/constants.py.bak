# constants.py
# This file will store CSS selectors and other constant values for scraping Threads.net.
# Selectors are highly dependent on the website's current HTML structure and may need frequent updates.
# ALWAYS VERIFY THESE SELECTORS AGAINST THE LIVE THREADS.NET WEBSITE USING BROWSER DEVELOPER TOOLS.

# --- General ---
THREADS_BASE_URL = "https://www.threads.net"

# --- Single Post Page Selectors ---

# ITEM_BLOCK_SELECTOR: Aims to get each "item" (the main post, OR a comment) in a thread.
# On a post page, the first element found by this selector should be the main post.
# Subsequent elements found by this selector should be comments.
ITEM_BLOCK_SELECTOR = "div[data-pressable-container='true']"

# The following selectors are meant to be used RELATIVE to an element found by ITEM_BLOCK_SELECTOR.
# (e.g., once you have an item_block, you'd search within it for these)

# TEXT_IN_ITEM_SELECTOR: For post text or comment text within an ITEM_BLOCK_SELECTOR.
# Will grab all such spans; Python code will need to join their text_content().
TEXT_IN_ITEM_SELECTOR = "span[dir='auto'] > span"

# IMAGE_IN_ITEM_SELECTOR: For single images AND grid-style multi-image posts within an ITEM_BLOCK_SELECTOR.
# Looks for all <img> tags inside <picture> elements. Works for both single images and grid/side-by-side layouts.
IMAGE_IN_ITEM_SELECTOR = "picture > img" 

# POST_IMAGE_IN_CAROUSEL_SELECTOR: For images in a true swipeable carousel within an ITEM_BLOCK_SELECTOR.
# This is a placeholder for true swipeable carousels if they use a different list-based structure.
POST_IMAGE_IN_CAROUSEL_SELECTOR = "ul li img[src]"

# LIKES_COUNT_CONTAINER_SELECTOR: Finds the button-like div containing the "Like" SVG icon.
LIKES_COUNT_CONTAINER_SELECTOR = "div[role='button']:has(svg[aria-label='Like'][role='img'])"
# LIKES_TEXT_RELATIVE_TO_CONTAINER: Relative to LIKES_COUNT_CONTAINER_SELECTOR, finds the span with the count.
LIKES_TEXT_RELATIVE_TO_CONTAINER = "span[dir='auto'] > span"

# REPOSTS_COUNT_CONTAINER_SELECTOR: Finds the button-like div containing the "Reposts" or "Quote" SVG icon.
REPOSTS_COUNT_CONTAINER_SELECTOR = "div[role='button']:has(svg[aria-label*='Reposts' i]), div[role='button']:has(svg[aria-label*='Quote' i])"
# REPOSTS_TEXT_RELATIVE_TO_CONTAINER: Relative to REPOSTS_COUNT_CONTAINER_SELECTOR, finds the span with the count.
REPOSTS_TEXT_RELATIVE_TO_CONTAINER = "span[dir='auto'] > span"

# --- Profile Page Selectors ---
# Selector for an individual post item/card on a profile page
# Trying multiple selectors that might work for profile post items
PROFILE_POST_ITEM_SELECTOR = "article, div[role='article'], div[data-pressable-container='true']"

# Selector for the permalink (<a> tag's href) *relative to* a PROFILE_POST_ITEM_SELECTOR
# This means you'd first find the item, then find this link within it
# Broadened to catch more possible post links
PROFILE_POST_PERMALINK_SELECTOR_IN_ITEM = "a[href*='/post/'], a[href*='?thread_id=']"

# Optional: Selector for an element indicating the end of the feed, if one exists reliably
# END_OF_FEED_INDICATOR_SELECTOR = "div:has-text('You've reached the end')"