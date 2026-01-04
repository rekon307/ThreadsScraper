from playwright.sync_api import Page, ElementHandle, TimeoutError
from configparser import ConfigParser
import logging
import utils
import constants
import time
import configparser

def _navigate_to_url_with_retry(page: Page, url: str, config: ConfigParser, logger: logging.Logger):
    """
    Navigate to a URL with retry functionality.
    
    Args:
        page (Page): Playwright page object.
        url (str): URL to navigate to.
        config (ConfigParser): Configuration object.
        logger (logging.Logger): Logger instance.
    """
    max_attempts = config.getint('Retries', 'max_attempts', fallback=3)
    retry_delay = config.getfloat('Retries', 'retry_delay_seconds', fallback=5)
    
    @utils.retry_on_exception(
        max_attempts_cfg=max_attempts,
        delay_seconds_cfg=retry_delay,
        logger_instance=logger,
        exceptions_to_catch_cfg=(TimeoutError, Exception)
    )
    def _navigate():
        logger.debug(f"Navigating to {url} (attempt via retry decorator)...")
        page.goto(url, wait_until='networkidle', timeout=60000)
        logger.info(f"Successfully navigated to {url}.")
    
    _navigate()

def scrape_single_post_data(page: Page, post_url: str, config: ConfigParser, logger: logging.Logger, constants_module) -> dict | None:
    """
    Scrape data from a single Threads post URL.
    
    Args:
        page (Page): Playwright page object.
        post_url (str): URL of the post to scrape.
        config (ConfigParser): Configuration object.
        logger (logging.Logger): Logger instance.
        constants_module: Module containing CSS selectors and other constants.
                        Defaults to the imported constants module if None.
        
    Returns:
        dict | None: Dictionary containing post data, or None if scraping failed.
    """
    # Use imported constants module if none provided
    if constants_module is None:
        logger.warning("No constants module provided, using default imported constants")
        constants_module = constants
    
    logger.info(f"Navigating to post URL: {post_url}")
    
    # Validate post URL
    if not post_url or not isinstance(post_url, str):
        logger.error(f"Invalid post URL: {post_url}. URL must be a non-empty string.")
        return None
        
    if "threads.net" not in post_url:
        logger.error(f"Invalid post URL: {post_url}. URL must be a Threads.net URL.")
        return None
    
    # Navigate to the post URL with retry
    try:
        _navigate_to_url_with_retry(page, post_url, config, logger)
    except TimeoutError as e:
        logger.error(f"Timeout navigating to post URL: {post_url}. Error: {e}")
        return None
    except Exception as e:
        logger.error(f"Navigation to post URL failed after all retries: {post_url}. Error: {e}", exc_info=True)
        return None
    
    # Wait politely after navigation
    try:
        action_min = config.getfloat('ScrapingDelays', 'action_min')
        action_max = config.getfloat('ScrapingDelays', 'action_max')
    except (configparser.NoSectionError, configparser.NoOptionError) as config_e:
        logger.warning(f"Missing configuration for action delays: {config_e}. Using defaults.")
        action_min = 2.5
        action_max = 5.0
    except ValueError as val_e:
        logger.warning(f"Invalid value for action delays: {val_e}. Using defaults.")
        action_min = 2.5
        action_max = 5.0
        
    utils.polite_wait(action_min, action_max, logger)
    
    # Initialize post data structure
    post_data = {
        "post_url": post_url,
        "text": "",
        "image_urls": [],
        "likes": 0,
        "reposts": 0,
        "comment_texts": []
    }
    
    # Identify the main post block
    logger.debug("Identifying main post block...")
    try:
        all_item_blocks = page.query_selector_all(constants_module.ITEM_BLOCK_SELECTOR)
        
        if not all_item_blocks:
            logger.error(f"No item blocks found on {post_url}. Page structure may have changed or selector {constants_module.ITEM_BLOCK_SELECTOR} is no longer valid.")
            # Take a diagnostic screenshot to help debug selector issues
            try:
                debug_filename = f"debug_no_item_blocks_{post_url.split('/')[-1]}.png"
                page.screenshot(path=debug_filename)
                logger.info(f"Saved diagnostic screenshot to {debug_filename}")
            except Exception as screenshot_e:
                logger.warning(f"Failed to take diagnostic screenshot: {screenshot_e}")
            return None
        
        main_post_block = all_item_blocks[0]  # The first item block is the main post
    except Exception as e:
        logger.error(f"Error identifying main post block on {post_url}: {e}", exc_info=True)
        return None
    
    # Extract post text
    logger.debug("Extracting post text...")
    try:
        text_elements = main_post_block.query_selector_all(constants_module.TEXT_IN_ITEM_SELECTOR)
        if text_elements:
            post_data["text"] = " ".join([el.text_content().strip() for el in text_elements if el.text_content()]).strip()
            logger.info(f"Extracted post text: {post_data['text'][:100]}...")
        else:
            logger.warning(f"No text elements found in main post block on {post_url}. The post might be media-only or selector {constants_module.TEXT_IN_ITEM_SELECTOR} is no longer valid.")
    except AttributeError as e:
        logger.error(f"AttributeError extracting post text on {post_url}: {e} - Text elements may have unexpected structure")
    except Exception as e:
        logger.error(f"Error extracting post text on {post_url}: {e}")
    
    # Extract image URLs from main_post_block
    logger.debug("Extracting image URLs...")
    post_data["image_urls"] = []  # Initialize
    try:
        # Using IMAGE_IN_ITEM_SELECTOR (e.g., "picture > img")
        # This selector should capture single images or all images in a grid/side-by-side layout
        image_elements = main_post_block.query_selector_all(constants_module.IMAGE_IN_ITEM_SELECTOR)
        logger.debug(f"Found {len(image_elements)} elements matching IMAGE_IN_ITEM_SELECTOR ('{constants_module.IMAGE_IN_ITEM_SELECTOR}').")
        
        if image_elements:
            extracted_urls_for_post = set()  # Use a set to avoid duplicates
            for i, img_el in enumerate(image_elements):
                try:
                    src = img_el.get_attribute('src')
                    if src and src.startswith('http'):
                        extracted_urls_for_post.add(src)
                    else:
                        logger.debug(f"Image element {i+1} has invalid or missing src attribute: {src}")
                except AttributeError as e:
                    logger.warning(f"AttributeError getting src from image element {i+1}: {e}")
                except Exception as e:
                    logger.warning(f"Error processing image element {i+1}: {e}")
            
            if extracted_urls_for_post:
                post_data["image_urls"] = list(extracted_urls_for_post)
                logger.info(f"Found {len(post_data['image_urls'])} image(s) using IMAGE_IN_ITEM_SELECTOR.")

        # Final logging for images
        if post_data["image_urls"]:
            logger.info(f"Final image URLs extracted for {post_url}: {post_data['image_urls']}")
        else:
            logger.info(f"No image URLs found for post: {post_url} - This may be expected for text-only posts")

    except AttributeError as e:
        logger.error(f"AttributeError extracting image URLs for {post_url}: {e} - Image elements may have unexpected structure")
    except Exception as e_img:
        logger.error(f"Error extracting image URLs for {post_url}: {e_img}", exc_info=True)
    
    # Helper function to extract like/repost counts
    def _extract_count(item_block: ElementHandle, container_selector_str: str, text_relative_selector_str: str, entity_name: str) -> int:
        logger.debug(f"Extracting {entity_name} count...")
        try:
            count_container = item_block.query_selector(container_selector_str)
            if count_container:
                text_el = count_container.query_selector(text_relative_selector_str)
                if text_el:
                    text = text_el.text_content().strip()
                    # Handle "k" (thousands) and "m" (millions) suffixes
                    cleaned_text = text.replace(",", "")
                    if "k" in cleaned_text.lower():
                        count = int(float(cleaned_text.lower().replace("k", "")) * 1000)
                    elif "m" in cleaned_text.lower():
                        count = int(float(cleaned_text.lower().replace("m", "")) * 1000000)
                    else:
                        count = int(cleaned_text)
                    logger.info(f"{entity_name.capitalize()} count for {post_url}: {count}")
                    return count
                else:
                    logger.debug(f"No text element found in {entity_name} container using selector {text_relative_selector_str}")
            else:
                logger.debug(f"No {entity_name} container found using selector {container_selector_str}")
        except ValueError as e:
            logger.warning(f"Error converting {entity_name} count to number for {post_url}: {e}")
        except AttributeError as e:
            logger.warning(f"Error accessing {entity_name} element attributes for {post_url}: {e}")
        except Exception as e:
            logger.warning(f"Unexpected error extracting {entity_name} count for {post_url}: {e}")
        
        logger.warning(f"{entity_name.capitalize()} count not found or invalid format for {post_url}. Will use default value of 0.")
        return 0
    
    # Extract likes and reposts
    post_data["likes"] = _extract_count(
        main_post_block, 
        constants_module.LIKES_COUNT_CONTAINER_SELECTOR, 
        constants_module.LIKES_TEXT_RELATIVE_TO_CONTAINER, 
        "likes"
    )
    
    post_data["reposts"] = _extract_count(
        main_post_block, 
        constants_module.REPOSTS_COUNT_CONTAINER_SELECTOR, 
        constants_module.REPOSTS_TEXT_RELATIVE_TO_CONTAINER, 
        "reposts"
    )
    
    # Extract comments
    logger.debug("Extracting comments...")
    try:
        # Get the maximum number of comments to scrape from config (with fallback to 100)
        try:
            MAX_COMMENTS_TO_SCRAPE = config.getint('ScrapingLimits', 'max_comments_per_post', fallback=100)
        except (configparser.NoSectionError, configparser.NoOptionError) as config_e:
            logger.warning(f"Missing configuration for max_comments_per_post: {config_e}. Using default of 100.")
            MAX_COMMENTS_TO_SCRAPE = 100
        except ValueError as val_e:
            logger.warning(f"Invalid value for max_comments_per_post: {val_e}. Using default of 100.")
            MAX_COMMENTS_TO_SCRAPE = 100
            
        logger.info(f"Comment scraping limit set to {MAX_COMMENTS_TO_SCRAPE} for {post_url}")
        
        # Implement a more aggressive scroll-to-load strategy for comments
        logger.info("Starting aggressive scrolling strategy to load comments...")
        
        # Variables to track scrolling progress
        max_scroll_attempts = 100  # Very high to ensure we can load enough comments
        current_comment_count = 0
        no_new_comments_streak = 0
        max_no_new_streak = 5  # Allow more consecutive failures before giving up
        
        # Keep track of comment blocks we've seen to avoid duplicates
        processed_comment_texts = set()
        
        for scroll_attempt in range(1, max_scroll_attempts + 1):
            logger.debug(f"Scroll attempt {scroll_attempt}/{max_scroll_attempts}")
            
            # Get current comments
            try:
                current_items = page.query_selector_all(constants_module.ITEM_BLOCK_SELECTOR)
                current_comment_blocks = current_items[1:] if len(current_items) > 1 else []
                
                # Log current state
                logger.debug(f"Currently seeing {len(current_comment_blocks)} comment blocks")
                
                # Check if we've reached our target
                if len(current_comment_blocks) >= MAX_COMMENTS_TO_SCRAPE:
                    logger.info(f"Reached target of {MAX_COMMENTS_TO_SCRAPE} comments for {post_url}. Stopping scroll loop.")
                    break
                    
                # Multiple scroll actions per attempt for more aggressive scrolling
                for _ in range(3):  # Do 3 consecutive scrolls quickly
                    # Scroll to bottom
                    try:
                        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    except Exception as scroll_e:
                        logger.warning(f"Error during scroll operation: {scroll_e}")
                    # Brief pause between rapid scrolls
                    time.sleep(0.3)
                
                # Wait for content to load after multiple scrolls
                try:
                    scroll_min = config.getfloat('ScrapingDelays', 'scroll_min')
                    scroll_max = config.getfloat('ScrapingDelays', 'scroll_max')
                except (configparser.NoSectionError, configparser.NoOptionError, ValueError) as e:
                    logger.warning(f"Error getting scroll delay config: {e}. Using default values.")
                    scroll_min = 1.5
                    scroll_max = 3.0
                    
                utils.polite_wait(scroll_min, scroll_max, logger)
                
                # Additional wait to ensure comments load
                try:
                    page.wait_for_timeout(3000)
                except Exception as timeout_e:
                    logger.warning(f"Error during page timeout: {timeout_e}")
                
                # Check if new comments loaded
                new_items = page.query_selector_all(constants_module.ITEM_BLOCK_SELECTOR)
                new_comment_blocks = new_items[1:] if len(new_items) > 1 else []
                
                # Determine if we've made progress
                if len(new_comment_blocks) > len(current_comment_blocks):
                    new_comments_count = len(new_comment_blocks) - len(current_comment_blocks)
                    logger.debug(f"Loaded {new_comments_count} new comments for {post_url}. Total: {len(new_comment_blocks)}")
                    no_new_comments_streak = 0
                    
                    # Try clicking any "View replies" or "Load more comments" buttons
                    try:
                        view_more_buttons = page.query_selector_all("div[role='button']:has-text('View more')")
                        if view_more_buttons:
                            logger.debug(f"Found {len(view_more_buttons)} 'View more' buttons, attempting to click")
                            for button in view_more_buttons[:min(5, len(view_more_buttons))]:  # Limit to 5 buttons per scroll
                                try:
                                    button.click()
                                    time.sleep(0.5)  # Short delay after each click
                                except Exception as click_e:
                                    logger.debug(f"Failed to click a 'View more' button: {click_e}")
                    except Exception as button_e:
                        logger.debug(f"Error trying to find or click 'View more' buttons: {button_e}")
                else:
                    no_new_comments_streak += 1
                    logger.debug(f"No new comments loaded for {post_url}. Streak: {no_new_comments_streak}/{max_no_new_streak}")
                    
                    if no_new_comments_streak >= max_no_new_streak:
                        logger.info(f"No new comments after {max_no_new_streak} attempts for {post_url}. Stopping scroll loop.")
                        break
            except Exception as scroll_loop_e:
                logger.error(f"Error during comment scroll loop at attempt {scroll_attempt} for {post_url}: {scroll_loop_e}")
                break
        
        # Once scrolling is done, extract all available comments up to our limit
        try:
            final_items = page.query_selector_all(constants_module.ITEM_BLOCK_SELECTOR)
            logger.info(f"After scrolling, found a total of {len(final_items) - 1} comment blocks for {post_url}")
            
            # Extract comments from all blocks beyond the first (which is the main post)
            if len(final_items) > 1:
                comment_blocks = final_items[1:MAX_COMMENTS_TO_SCRAPE + 1]  # +1 because we're slicing from 1, not 0
                
                for i, comment_block in enumerate(comment_blocks):
                    try:
                        # Find text elements within the comment block
                        comment_text_elements = comment_block.query_selector_all(constants_module.TEXT_IN_ITEM_SELECTOR)
                        comment_text = " ".join([el.text_content().strip() for el in comment_text_elements if el.text_content()]).strip()
                        
                        if comment_text and comment_text not in processed_comment_texts:
                            post_data["comment_texts"].append(comment_text)
                            processed_comment_texts.add(comment_text)
                            
                            # Log every 10 comments
                            if len(post_data["comment_texts"]) % 10 == 0:
                                logger.debug(f"Extracted {len(post_data['comment_texts'])} comments so far for {post_url}")
                    except AttributeError as attr_e:
                        logger.debug(f"AttributeError extracting comment text from block {i} for {post_url}: {attr_e}")
                    except Exception as comment_e:
                        logger.debug(f"Error extracting comment text from block {i} for {post_url}: {comment_e}")
            
            logger.info(f"Successfully extracted {len(post_data['comment_texts'])} unique comment texts for {post_url} (limit was {MAX_COMMENTS_TO_SCRAPE}).")
        except Exception as extract_e:
            logger.error(f"Error extracting comment texts after scrolling for {post_url}: {extract_e}")
    except Exception as e:
        logger.error(f"Error in comment extraction process for {post_url}: {e}", exc_info=True)
    
    logger.info(f"Finished scraping post: {post_url}")
    return post_data
