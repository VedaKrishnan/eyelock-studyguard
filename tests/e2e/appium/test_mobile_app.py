"""
Appium UiAutomator2 E2E test suite & Android package verification for EyeLock StudyGuard.

- Contract verification always runs (validates Expo config, AndroidManifest, mipmap adaptive icons,
  and built APK structure when present).
- Live UiAutomator2 device/emulator tests run when RUN_APPIUM_LIVE=1 (e.g. GitHub Actions android-emulator
  CI or local physical device/emulator with Appium 2 server running).
"""
from __future__ import annotations

import json
import os
import zipfile
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parents[3]
MOBILE_DIR = ROOT_DIR / "mobile"
DEFAULT_APK_PATH = MOBILE_DIR / "android" / "app" / "build" / "outputs" / "apk" / "release" / "app-release.apk"
DEBUG_APK_PATH = MOBILE_DIR / "android" / "app" / "build" / "outputs" / "apk" / "debug" / "app-debug.apk"
RUN_LIVE = os.environ.get("RUN_APPIUM_LIVE", "0") == "1"


def test_mobile_app_config_and_android_icons_contract():
    app_json = json.loads((MOBILE_DIR / "app.json").read_text(encoding="utf-8"))
    expo = app_json["expo"]
    assert expo["name"] == "EyeLock StudyGuard"
    assert expo["android"]["package"] == "com.eyelock.studyguard"
    assert expo["icon"] == "./assets/icon.png"
    assert (MOBILE_DIR / "assets" / "icon.png").exists()
    assert (MOBILE_DIR / "assets" / "adaptive-icon.png").exists()

    res_dir = MOBILE_DIR / "android" / "app" / "src" / "main" / "res"
    assert (res_dir / "mipmap-anydpi-v26" / "ic_launcher.xml").exists()
    assert (res_dir / "mipmap-anydpi-v26" / "ic_launcher_round.xml").exists()
    for density in ("mdpi", "hdpi", "xhdpi", "xxhdpi", "xxxhdpi"):
        assert (res_dir / f"mipmap-{density}" / "ic_launcher.png").exists()
        assert (res_dir / f"mipmap-{density}" / "ic_launcher_round.png").exists()
        assert (res_dir / f"mipmap-{density}" / "ic_launcher_foreground.png").exists()


def test_built_apk_package_when_present():
    apk = Path(os.environ.get("EYELOCK_APK_PATH", "")) if os.environ.get("EYELOCK_APK_PATH") else (
        DEFAULT_APK_PATH if DEFAULT_APK_PATH.exists() else DEBUG_APK_PATH
    )
    if not apk.exists():
        pytest.skip("No compiled APK present at this stage; full APK inspection runs after Gradle build.")

    with zipfile.ZipFile(apk, "r") as zf:
        names = set(zf.namelist())
    assert "AndroidManifest.xml" in names
    assert "assets/index.android.bundle" in names
    assert "assets/face_landmarker.task" in names


@pytest.mark.skipif(not RUN_LIVE, reason="Set RUN_APPIUM_LIVE=1 with Appium server + Android device/emulator to execute live UI tests.")
def test_appium_live_android_navigation():
    from appium import webdriver
    from appium.options.android import UiAutomator2Options
    from appium.webdriver.common.appiumby import AppiumBy
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.support.ui import WebDriverWait

    apk_path = Path(os.environ.get("EYELOCK_APK_PATH") or (DEBUG_APK_PATH if DEBUG_APK_PATH.exists() else DEFAULT_APK_PATH))
    assert apk_path.exists(), f"APK not found at {apk_path}"

    options = UiAutomator2Options()
    options.platform_name = "Android"
    options.automation_name = "UiAutomator2"
    options.device_name = os.environ.get("ANDROID_DEVICE_NAME", "Android Emulator")
    options.app = str(apk_path)
    options.app_package = "com.eyelock.studyguard"
    options.app_activity = ".MainActivity"
    options.auto_grant_permissions = True
    options.new_command_timeout = 120

    appium_url = os.environ.get("APPIUM_SERVER_URL", "http://127.0.0.1:4723")
    report_dir = ROOT_DIR / "reports" / "appium"
    report_dir.mkdir(parents=True, exist_ok=True)

    driver = webdriver.Remote(appium_url, options=options)
    wait = WebDriverWait(driver, 25)
    try:
        # RoleSelectScreen check
        wait.until(
            EC.presence_of_element_located(
                (AppiumBy.XPATH, "//*[contains(@text, 'EyeLock StudyGuard')]")
            )
        )
        driver.save_screenshot(str(report_dir / "role_select.png"))

        # Navigate into Student Auth
        student_btn = wait.until(
            EC.element_to_be_clickable(
                (AppiumBy.XPATH, "//*[contains(@text, 'Continue as Student')]")
            )
        )
        student_btn.click()
        wait.until(
            EC.presence_of_element_located(
                (AppiumBy.XPATH, "//*[contains(@text, 'Student Portal') or contains(@text, 'Create Account')]")
            )
        )
        driver.save_screenshot(str(report_dir / "student_auth.png"))

        # Navigate back & verify Parent Auth
        driver.back()
        parent_btn = wait.until(
            EC.element_to_be_clickable(
                (AppiumBy.XPATH, "//*[contains(@text, 'Continue as Parent')]")
            )
        )
        parent_btn.click()
        wait.until(
            EC.presence_of_element_located(
                (AppiumBy.XPATH, "//*[contains(@text, 'Parent Portal') or contains(@text, 'Parent Login')]")
            )
        )
        driver.save_screenshot(str(report_dir / "parent_auth.png"))
    finally:
        driver.quit()
