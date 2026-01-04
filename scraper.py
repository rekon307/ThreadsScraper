import logging
import sys
import json
import os
from datetime import datetime, timezone
from playwright.sync_api import sync_playwright, TimeoutError
from utils import load_config, setup_logger, polite_wait, save_data_to_json, retry_on_exception
import constants
from post_utils import scrape_single_post_data
from profile_utils import get_all_post_urls_from_profile
import configparser

CONFIG_FILE_PATH = 'config.ini'  # Define once

def _navigate_with_retry(page, url, config, logger):
    """
    Navigate to a URL with retry functionality.
    
    Args:
        page: Playwright page object.
        url (str): URL to navigate to.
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
        logger.debug(f"Navigating to {url} (attempt via retry decorator)...")
        page.goto(url, wait_until='networkidle', timeout=60000)
        logger.info(f"Successfully navigated to {url}.")
    
    _navigate()

if __name__ == "__main__":
    try:
        # Load configuration
        try:
            config = load_config(CONFIG_FILE_PATH)
        except FileNotFoundError as e:
            print(f"FATAL: Config file '{CONFIG_FILE_PATH}' not found. Exiting. Details: {e}", file=sys.stderr)
            sys.exit(1)
        except configparser.Error as e:
            print(f"FATAL: Invalid config file. Details: {e}", file=sys.stderr)
            sys.exit(1)
        except PermissionError as e:
            print(f"FATAL: Permission denied when accessing config file. Details: {e}", file=sys.stderr)
            sys.exit(1)
        except Exception as e:
            print(f"FATAL: Unexpected error loading config: {e}", file=sys.stderr)
            sys.exit(1)
        
        # Initialize logger with the log file path from config
        try:
            logger = setup_logger(log_file_path_str=config.get('General', 'log_file'))
        except configparser.NoSectionError:
            print(f"FATAL: Missing 'General' section in config file", file=sys.stderr)
            sys.exit(1)
        except configparser.NoOptionError:
            print(f"FATAL: Missing 'log_file' option in 'General' section of config file", file=sys.stderr)
            sys.exit(1)
        except Exception as e:
            print(f"FATAL: Failed to set up logger: {e}", file=sys.stderr)
            sys.exit(1)
        
        logger.info("Logger initialized. Scraper starting...")
        
        # Define nested function for loading and injecting cookies
        def _load_and_inject_cookies(browser_context, cookie_file_path_str):
            logger.info(f"Attempting to load cookies from: {cookie_file_path_str}")
            try:
                with open(cookie_file_path_str, 'r') as f:
                    try:
                        cookies_data = json.load(f)
                    except json.JSONDecodeError as json_err:
                        logger.error(f"Error decoding JSON from cookie file: {cookie_file_path_str}. Details: {json_err}")
                        return False
                
                if not isinstance(cookies_data, list):
                    logger.error(f"Invalid cookie file format: expected JSON array, got {type(cookies_data)}. Cookie file should contain a list of cookie objects.")
                    return False
                
                try:
                    browser_context.add_cookies(cookies_data)
                    logger.info("Successfully loaded and injected cookies.")
                    return True
                except Exception as cookie_inject_err:
                    logger.error(f"Error injecting cookies into browser context: {cookie_inject_err}")
                    return False
                    
            except FileNotFoundError:
                logger.critical(f"Cookie file not found: {cookie_file_path_str}. This is required for authenticated access to Threads.")
                return False
            except PermissionError as perm_err:
                logger.critical(f"Permission denied when accessing cookie file: {cookie_file_path_str}. Details: {perm_err}")
                return False
            except Exception as e:
                logger.critical(f"Unexpected error loading cookies: {e}", exc_info=True)
                return False
        
        # Initialize Playwright
        with sync_playwright() as p:
            # Get headless mode from config
            try:
                headless_opt = config.getboolean('General', 'headless_browser', fallback=True)
                logger.info(f"Launching browser (headless={headless_opt})...")
            except ValueError as e:
                logger.warning(f"Invalid value for 'headless_browser' in config. Using default (True). Error: {e}")
                headless_opt = True
            
            # Launch browser
            try:
                browser = p.chromium.launch(headless=headless_opt, args=['--no-sandbox', '--disable-setuid-sandbox'])
            except Exception as browser_e:
                logger.critical(f"Failed to launch browser: {browser_e}", exc_info=True)
                sys.exit(1)
            
            # Set user agent
            user_agent_str = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
            try:
                context = browser.new_context(user_agent=user_agent_str)
            except Exception as context_e:
                logger.critical(f"Failed to create browser context: {context_e}", exc_info=True)
                browser.close()
                sys.exit(1)
            
            # Load and inject cookies
            try:
                cookie_file_path = config.get('General', 'cookie_file_path')
            except (configparser.NoSectionError, configparser.NoOptionError) as config_e:
                logger.critical(f"Missing cookie_file_path configuration: {config_e}")
                browser.close()
                sys.exit(1)
                
            cookies_loaded_successfully = _load_and_inject_cookies(context, cookie_file_path)
            
            if not cookies_loaded_successfully:
                logger.critical("Failed to load cookies. Scraping cannot proceed authentically.")
                browser.close()
                sys.exit(1)
            
            # Create a new page
            try:
                page = context.new_page()
            except Exception as page_e:
                logger.critical(f"Failed to create new page: {page_e}", exc_info=True)
                browser.close()
                sys.exit(1)
            
            # Navigate to Threads base URL
            logger.info(f"Navigating to Threads base URL: {constants.THREADS_BASE_URL}")
            try:
                _navigate_with_retry(page, constants.THREADS_BASE_URL, config, logger)
            except Exception as e:
                logger.critical(f"Navigation to Threads base URL failed after all retries: {e}", exc_info=True)
                browser.close()
                sys.exit(1)
            
            # Wait politely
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
            
            logger.info("Attempting to find and click 'Allow all cookies' button...")
            # Attempt to click "Allow all cookies" button if present
            try:
                # More robust selector using get_by_role and text
                allow_button = page.get_by_role('button', name='Allow all cookies').first
                
                if allow_button.is_visible():
                    logger.info("Cookie consent dialog found. Clicking 'Allow all cookies'.")
                    allow_button.click()
                    page.wait_for_timeout(3000) # wait for 3 seconds for dialog to close
                    logger.info("'Allow all cookies' button clicked and dialog should be closed.")
                else:
                    logger.info("'Allow all cookies' button found but not visible.")
            except Exception as e:
                # This will catch errors if the button is not found by get_by_role (e.g., TimeoutError from Playwright if element doesn't appear)
                logger.info(f"'Allow all cookies' button not found or could not be interacted with: {e}")
            
            # Take a screenshot to confirm we're logged in
            try:
                screenshot_path = 'debug_homepage_after_cookies.png'
                page.screenshot(path=screenshot_path)
                logger.info(f"Screenshot saved to {screenshot_path}")
            except Exception as screenshot_e:
                logger.warning(f"Failed to take screenshot: {screenshot_e}")
            
            logger.info("Initial browser setup and navigation test complete.")
            
            # Start main scraping process
            logger.info("Starting main scraping process...")
            
            # Get target usernames from config
            try:
                target_usernames_str = config.get('General', 'target_usernames')
                if not target_usernames_str:
                    logger.error("No target usernames found in config.ini. Exiting.")
                    browser.close()
                    sys.exit(1)
            except (configparser.NoSectionError, configparser.NoOptionError) as config_e:
                logger.critical(f"Missing target_usernames configuration: {config_e}")
                browser.close()
                sys.exit(1)
            
            # Split the comma-separated usernames into a list
            usernames_list = [name.strip() for name in target_usernames_str.split(',') if name.strip()]
            if not usernames_list:
                logger.error("No valid usernames found after parsing target_usernames. Exiting.")
                browser.close()
                sys.exit(1)
                
            logger.info(f"Found {len(usernames_list)} usernames to process: {', '.join(usernames_list)}")
            
            # Get output directory from config
            try:
                output_dir = config.get('General', 'output_directory')
            except (configparser.NoSectionError, configparser.NoOptionError) as config_e:
                logger.warning(f"Missing output_directory configuration: {config_e}. Using default './output_data'")
                output_dir = './output_data'
            
            # Make sure output directory exists
            try:
                os.makedirs(output_dir, exist_ok=True)
            except PermissionError as perm_e:
                logger.critical(f"Permission denied when creating output directory {output_dir}: {perm_e}")
                browser.close()
                sys.exit(1)
            except OSError as os_e:
                logger.critical(f"OS error when creating output directory {output_dir}: {os_e}")
                browser.close()
                sys.exit(1)
            
            # Loop through each username and process it
            for current_username in usernames_list:
                logger.info(f"--- Starting scrape for user: {current_username} ---")
                
                # Construct profile URL
                profile_url = f"{constants.THREADS_BASE_URL}/@{current_username}"
                
                # Get all post URLs for this user
                try:
                    post_urls_for_user = get_all_post_urls_from_profile(page, profile_url, config, logger, constants)
                    
                    if not post_urls_for_user:
                        logger.warning(f"No post URLs found for user {current_username}. This could mean the user doesn't exist, has no posts, or there was an error. Skipping to next user.")
                        continue
                        
                    logger.info(f"Found {len(post_urls_for_user)} post URLs for {current_username}. Starting individual post scraping...")
                except Exception as profile_e:
                    logger.error(f"Error scraping profile for user {current_username}: {profile_e}", exc_info=True)
                    logger.info(f"Skipping user {current_username} due to profile scraping error")
                    continue
                
                # Initialize list to store all posts data
                user_all_posts_data_list = []
                
                # Process each post URL
                for idx, p_url in enumerate(post_urls_for_user):
                    try:
                        logger.info(f"Scraping post {idx + 1}/{len(post_urls_for_user)} for {current_username}: {p_url}")
                        
                        # Scrape data for this post
                        single_post_data = scrape_single_post_data(page, p_url, config, logger, constants)
                        
                        if single_post_data:
                            user_all_posts_data_list.append(single_post_data)
                        else:
                            logger.warning(f"Failed to scrape data for post {p_url}. It will be skipped.")
                    except Exception as post_e:
                        logger.error(f"Unexpected error scraping post {p_url} for user {current_username}: {post_e}", exc_info=True)
                        logger.info(f"Skipping post {p_url} due to error and continuing with next post")
                        continue
                    
                    # Wait between posts if not the last one
                    if idx < len(post_urls_for_user) - 1:
                        try:
                            post_min = config.getfloat('ScrapingDelays', 'post_min')
                            post_max = config.getfloat('ScrapingDelays', 'post_max')
                        except (configparser.NoSectionError, configparser.NoOptionError, ValueError) as e:
                            logger.warning(f"Error getting post delay config: {e}. Using default values.")
                            post_min = 5.0
                            post_max = 10.0
                            
                        polite_wait(post_min, post_max, logger)
                
                # Save the collected posts data for this user
                if user_all_posts_data_list:
                    # Add timestamp and username to the output data
                    scrape_iso_timestamp = datetime.now(timezone.utc).isoformat()
                    
                    final_output_data_for_user = {
                        "scraped_username": current_username,
                        "scrape_timestamp": scrape_iso_timestamp,
                        "posts": user_all_posts_data_list
                    }
                    
                    # Save the data to JSON file
                    result = save_data_to_json(final_output_data_for_user, current_username, output_dir, logger, config)
                    if result is None:
                        logger.error(f"Failed to save data for user {current_username}. Check previous errors for details.")
                else:
                    logger.warning(f"No data collected for user {current_username} after attempting to scrape {len(post_urls_for_user)} posts.")
                
                logger.info(f"--- Finished scrape for user: {current_username} ---")
            
            logger.info("All specified users processed. Scraper shutting down.")
            
            # Close the browser
            browser.close()
        
        logger.info("Scraper finished successfully.")
    except Exception as e:
        # If logger is set up by this point, use it. Otherwise, print
        if 'logger' in locals():
            logger.critical(f"An unexpected critical error occurred: {e}", exc_info=True)
        else:
            print(f"FATAL: An unexpected critical error occurred: {e}", file=sys.stderr)
        sys.exit(1)
