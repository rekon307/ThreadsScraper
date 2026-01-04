from playwright.sync_api import Page, TimeoutError
from configparser import ConfigParser
import logging
import time
from utils import polite_wait, retry_on_exception
import configparser

def _navigate_to_profile_with_retry(page: Page, url: str, config: ConfigParser, logger: logging.Logger):
    """
    Navigate to a profile URL with retry functionality.
    
    Args:
        page (Page): Playwright page object.
        url (str): Profile URL to navigate to.
        config (ConfigParser): Configuration object.
        logger (logging.Logger): Logger instance.
    """
    max_attempts = config.getint('Retries', 'max_attempts', fallback=3)
    retry_delay = config.getfloat('Retries', 'retry_delay_seconds', fallback=5)
    
    @retry_on_exception(
        max_attempts_cfg=max_attempts,
        delay_seconds_cfg=retry_delay,
        logger_instance=logger,
        exceptions_to_catch_cfg=(TimeoutError, Exception)
    )
    def _navigate():
        logger.debug(f"Navigating to profile {url} (attempt via retry decorator)...")
        page.goto(url, wait_until='networkidle', timeout=60000)
        logger.info(f"Successfully navigated to profile {url}.")
    
    _navigate()

def get_all_post_urls_from_profile(page: Page, profile_url: str, config: ConfigParser, logger: logging.Logger, constants) -> list[str]:
    """
    Scroll through a Threads profile page to collect all post URLs.
    
    Args:
        page (Page): Playwright page object
        profile_url (str): Full URL of the profile to scrape
        config (ConfigParser): Configuration object
        logger (logging.Logger): Logger instance
        constants: Module containing CSS selectors and other constants
        
    Returns:
        list[str]: List of post URLs found on the profile
    """
    # Validate inputs
    if not profile_url or not isinstance(profile_url, str):
        logger.error("Invalid profile URL provided: must be a non-empty string")
        return []
        
    if "threads.net" not in profile_url:
        logger.error(f"Invalid profile URL: {profile_url}. URL must be a Threads.net URL.")
        return []
        
    if not constants:
        logger.error("Constants module not provided")
        return []
        
    logger.info(f"Navigating to profile URL: {profile_url}")
    
    # Verify required selectors exist
    try:
        profile_selector = constants.PROFILE_POST_ITEM_SELECTOR
        permalink_selector = constants.PROFILE_POST_PERMALINK_SELECTOR_IN_ITEM
        logger.info(f"Using post item selector: {profile_selector}")
        logger.info(f"Using permalink selector: {permalink_selector}")
    except AttributeError as attr_e:
        logger.error(f"Required selectors not found in constants module: {attr_e}")
        return []
    
    # Navigate to the profile URL with retry
    try:
        _navigate_to_profile_with_retry(page, profile_url, config, logger)
    except TimeoutError as timeout_e:
        logger.error(f"Timeout navigating to profile URL: {profile_url}. Error: {timeout_e}")
        return []
    except Exception as e:
        logger.error(f"Navigation to profile URL failed after all retries: {profile_url}. Error: {e}", exc_info=True)
        return []
    
    # Wait after navigation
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
        
    polite_wait(action_min, action_max, logger)
    
    # Save screenshot of initial profile page
    try:
        screenshot_path = f"debug_profile_{profile_url.split('@')[-1].replace('/', '_')}.png"
        page.screenshot(path=screenshot_path)
        logger.info(f"Profile page screenshot saved to {screenshot_path}")
    except Exception as screenshot_e:
        logger.warning(f"Failed to take profile page screenshot: {screenshot_e}")
    
    # Take a sample of HTML to debug selectors
    try:
        html_snippet = page.content()
        logger.info(f"Page HTML snippet (first 500 chars): {html_snippet[:500]}")
    except Exception as html_e:
        logger.warning(f"Failed to get page HTML: {html_e}")
    
    # Initialize set to avoid duplicates
    collected_post_urls = set()
    
    # Get scroll parameters from config or use defaults
    try:
        max_scroll_attempts = config.getint('ScrapingLimits', 'max_profile_scroll_iterations', fallback=100)
        stable_scroll_threshold = config.getint('ScrapingLimits', 'max_scroll_stabilization_attempts', fallback=3)
    except (configparser.NoSectionError, configparser.NoOptionError, ValueError) as e:
        logger.warning(f"Error loading scroll parameters from config: {e}. Using defaults.")
        max_scroll_attempts = 100
        stable_scroll_threshold = 3
    
    # Check if there's a specific message indicating the profile doesn't exist
    try:
        if page.get_by_text("This page isn't available").is_visible():
            logger.error(f"Profile {profile_url} doesn't exist or isn't available")
            return []
            
        if page.get_by_text("Sorry, this page isn't available").is_visible():
            logger.error(f"Profile {profile_url} doesn't exist or isn't available")
            return []
    except Exception:
        # It's ok if this check fails, we'll continue with the scraping attempt
        pass
    
    stable_scroll_attempts = 0
    logger.info(f"Starting infinite scroll to collect all post URLs from {profile_url}...")
    
    # Infinite scroll loop
    for scroll_attempt in range(1, max_scroll_attempts + 1):
        logger.debug(f"Scroll attempt {scroll_attempt}/{max_scroll_attempts}")
        
        # Get current scroll height
        try:
            last_height = page.evaluate("document.documentElement.scrollHeight")
        except Exception as height_e:
            logger.warning(f"Error getting scroll height: {height_e}")
            last_height = 0
        
        # Find all post items currently visible
        try:
            # Try a more general selector first to see if we can find posts
            all_articles = page.query_selector_all("article")
            logger.info(f"Found {len(all_articles)} article elements")
            
            # Now try our specific selector
            post_items = page.query_selector_all(constants.PROFILE_POST_ITEM_SELECTOR)
            logger.info(f"Found {len(post_items)} post items in current view")
            
            # If we have no post items by the specific selector but we do have articles, perhaps adjust the selector
            if len(post_items) == 0 and len(all_articles) > 0:
                logger.warning(f"No post items found with specific selector '{constants.PROFILE_POST_ITEM_SELECTOR}', but {len(all_articles)} articles exist - selector may need updating")
                
                # Try to inspect the first article
                if len(all_articles) > 0:
                    try:
                        sample_article = all_articles[0]
                        article_html = sample_article.inner_html()
                        logger.info(f"Sample article HTML (first 300 chars): {article_html[:300]}")
                        
                        # See if we can find any links in this article
                        article_links = sample_article.query_selector_all("a")
                        logger.info(f"Found {len(article_links)} links in sample article")
                        
                        for link in article_links:
                            try:
                                href = link.get_attribute('href')
                                logger.info(f"Link href: {href}")
                                
                                # If it looks like a post link and not some other navigation
                                if href and '/post/' in href:
                                    # Construct absolute URL if relative
                                    if href.startswith('/'):
                                        post_url = f"{constants.THREADS_BASE_URL}{href}"
                                    else:
                                        post_url = href
                                        
                                    logger.info(f"Found post URL using alternative method: {post_url}")
                                    collected_post_urls.add(post_url)
                            except Exception as link_e:
                                logger.debug(f"Error processing link in article: {link_e}")
                    except Exception as article_e:
                        logger.warning(f"Error inspecting article for alternative link extraction: {article_e}")
            
            # Extract URLs from each post item using the original method
            for i, item in enumerate(post_items):
                try:
                    link_el = item.query_selector(constants.PROFILE_POST_PERMALINK_SELECTOR_IN_ITEM)
                    
                    if link_el:
                        href = link_el.get_attribute('href')
                        logger.info(f"Found href: {href}")
                        
                        # Construct absolute URL if relative
                        if href and href.startswith('/'):
                            post_url = f"{constants.THREADS_BASE_URL}{href}"
                        else:
                            post_url = href
                            
                        # Add to set if valid and not already collected
                        if post_url and post_url not in collected_post_urls:
                            collected_post_urls.add(post_url)
                            logger.info(f"Collected new post URL: {post_url}")
                    else:
                        logger.warning(f"No link found in post item {i+1} using selector: {constants.PROFILE_POST_PERMALINK_SELECTOR_IN_ITEM}")
                        try:
                            # Try to get HTML of the item to debug
                            item_html = item.inner_html()
                            logger.info(f"Post item HTML (first 300 chars): {item_html[:300]}")
                            
                            # Try a more aggressive approach: look for any link in this item that has 'post' in the href
                            any_links = item.query_selector_all("a")
                            logger.debug(f"Found {len(any_links)} links in post item {i+1}")
                            
                            for link in any_links:
                                href = link.get_attribute('href')
                                if href and '/post/' in href:
                                    if href.startswith('/'):
                                        post_url = f"{constants.THREADS_BASE_URL}{href}"
                                    else:
                                        post_url = href
                                        
                                    logger.info(f"Found post URL using fallback link search: {post_url}")
                                    collected_post_urls.add(post_url)
                                    break
                        except Exception as debug_e:
                            logger.debug(f"Error during debug HTML extraction for item {i+1}: {debug_e}")
                except AttributeError as attr_e:
                    logger.warning(f"AttributeError extracting URL from post item {i+1}: {attr_e} - Element may have unexpected structure")
                except Exception as item_e:
                    logger.warning(f"Error extracting URL from post item {i+1}: {item_e}")
                    continue
        except Exception as e:
            logger.warning(f"Error finding post items on {profile_url}: {e}")
        
        # Log current progress
        current_count = len(collected_post_urls)
        logger.info(f"Collected {current_count} unique post URLs so far from {profile_url}")
        
        # Scroll to the bottom of the page
        try:
            page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
        except Exception as scroll_e:
            logger.warning(f"Error during scroll operation: {scroll_e}")
            # If we can't scroll, we should stop the loop
            logger.error("Cannot scroll, stopping profile scraping")
            break
        
        # Wait after scroll
        try:
            scroll_min = config.getfloat('ScrapingDelays', 'scroll_min')
            scroll_max = config.getfloat('ScrapingDelays', 'scroll_max')
        except (configparser.NoSectionError, configparser.NoOptionError, ValueError) as e:
            logger.warning(f"Error getting scroll delay config: {e}. Using default values.")
            scroll_min = 1.5
            scroll_max = 3.0
            
        polite_wait(scroll_min, scroll_max, logger)
        
        # Additional wait for content to load (crucial for infinite scroll)
        try:
            post_scroll_wait_ms = config.getint('ScrapingLimits', 'post_scroll_wait_ms', fallback=1000)
            page.wait_for_timeout(post_scroll_wait_ms)
        except Exception as timeout_e:
            logger.warning(f"Error during page timeout: {timeout_e}")
            # Default wait if timeout fails
            time.sleep(1)
        
        # Get new scroll height
        try:
            new_height = page.evaluate("document.documentElement.scrollHeight")
            logger.debug(f"Scroll heights for {profile_url}: before={last_height}, after={new_height}")
            
            # Check if scroll height changed
            if new_height == last_height:
                stable_scroll_attempts += 1
                logger.debug(f"No change in scroll height for {profile_url}. Stable attempt {stable_scroll_attempts}/{stable_scroll_threshold}")
                
                # If we've reached the stable scroll threshold, assume we've hit the end
                if stable_scroll_attempts >= stable_scroll_threshold:
                    logger.info(f"Scroll height remained stable for {stable_scroll_threshold} attempts on {profile_url}. Assuming end of feed.")
                    break
            else:
                # Reset stable scroll counter if height changed
                stable_scroll_attempts = 0
        except Exception as height_check_e:
            logger.warning(f"Error checking scroll height: {height_check_e}")
            # If we can't check the scroll height, increment the stable count as a safety measure
            stable_scroll_attempts += 1
        
        # Check if we've reached the safety limit
        if scroll_attempt >= max_scroll_attempts:
            logger.warning(f"Reached maximum scroll attempts ({max_scroll_attempts}) for {profile_url}. Stopping.")
            break
    
    # Convert set to list for return
    post_urls_list = list(collected_post_urls)
    
    if post_urls_list:
        logger.info(f"Finished scrolling profile {profile_url}. Total unique post URLs collected: {len(post_urls_list)}")
    else:
        logger.warning(f"No post URLs found for profile {profile_url} after scrolling. This user might not have any posts, or there was an error with the selectors.")
        
    return post_urls_list

